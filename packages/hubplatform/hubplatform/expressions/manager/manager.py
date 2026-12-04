from __future__ import annotations


__all__ = [
    'ExpressionsManager',
    'EvaluationResult',
]

from typing import TYPE_CHECKING, Any
from dataclasses import dataclass
from collections.abc import Mapping, Callable, Iterable, Sequence

from eventry.asyncio import Event
from eventry.asyncio.handler_manager.base import HandlerManagerAnyType

from .docs import ExpressionsDocsManager
from ..when import When, Always
from ..syntax import Call, StringWithCalls, call_decoder
from ..traits import Trait, TraitsContainer
from .envelope import ExpressionEnvelope
from ..fragments import Fragment, EvaluatedPart, fragment_to_text
from ..definition import (
    Expression,
    ExpressionCallResult,
    ExpressionDefinition,
    extract_expression_definition,
)
from ..exceptions import (
    ExpressionError,
    UnknownExpressionError,
    AmbiguousExpressionError,
    ExpressionExecutionError,
)
from .routing.config import TRAITS_KEY
from .routing.router import ExpressionsManagerRouter
from .routing.dispatcher import ExpressionsManagerDispatcher


if TYPE_CHECKING:
    from eventry.asyncio.callable_wrappers import Handler


type Requirements = frozenset[type[Trait]]


def _minimal(requirements: Iterable[type[Trait]]) -> Requirements:
    """Drops required types implied by other required types (their base classes)."""
    requirements = frozenset(requirements)
    return frozenset(
        i for i in requirements if not any(j is not i and issubclass(j, i) for j in requirements)
    )


def _is_satisfied(requirements: Requirements, trait_types: Iterable[type[Trait]]) -> bool:
    """``True`` if, for every required type, there is a trait of that type or of a subclass."""
    trait_types = tuple(trait_types)
    return all(any(issubclass(i, required) for i in trait_types) for required in requirements)


def _covers(a: Requirements, b: Requirements) -> bool:
    """``True`` if every type of ``b`` is the same as or a base class of some type of ``a``."""
    return all(any(issubclass(mine, theirs) for mine in a) for theirs in b)


def _is_more_specific(a: Requirements, b: Requirements) -> bool:
    """``True`` if ``a`` requires subclasses of ``b``'s types, more types, or both."""
    return _covers(a, b) and not _covers(b, a)


@dataclass(frozen=True)
class EvaluationResult:
    parts: Sequence[EvaluatedPart]
    decoded: StringWithCalls
    errors: Sequence[ExpressionError] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, 'errors', tuple(self.errors))

        parts: list[EvaluatedPart] = []
        for part in self.parts:
            if isinstance(part, Fragment):
                parts.append(part)
            elif not isinstance(part, str):
                raise TypeError(
                    f'Evaluation result parts must be strings or fragments, '
                    f'not {type(part).__name__}.'
                )
            elif not part:
                continue
            elif parts and isinstance(parts[-1], str):
                parts[-1] += part
            else:
                parts.append(part)
        object.__setattr__(self, 'parts', tuple(parts))

    @property
    def has_fragments(self) -> bool:
        return any(isinstance(i, Fragment) for i in self.parts)

    @property
    def text(self) -> str:
        """The result as text: fragments are replaced with their text fallbacks."""
        return ''.join(fragment_to_text(i) for i in self.parts)

    def __str__(self) -> str:
        return self.text


class ExpressionsManager:
    def __init__(self, context: Mapping[str, Any]) -> None:
        self._expressions: dict[str, dict[Requirements, ExpressionEnvelope]] = {}
        self._context = context
        self._router = ExpressionsManagerRouter(name='hubplatform_expressions.root')
        self._dispatcher = ExpressionsManagerDispatcher(router=self._router, event_context=context)
        self._docs = ExpressionsDocsManager()

    @property
    def traits_provider(self) -> HandlerManagerAnyType:
        return self._router.trait

    @property
    def docs(self) -> ExpressionsDocsManager:
        """Documentation of the registered expressions for the UI: their docs, situations
        (``When``) and categories. It does not affect evaluation."""
        return self._docs

    @property
    def call_keys(self) -> tuple[str, ...]:
        return tuple(self._expressions)

    def get_registrations(self, call_key: str) -> tuple[ExpressionEnvelope, ...]:
        """Every expression registered under ``call_key``, whatever its requirements."""
        return tuple(self._expressions.get(call_key, {}).values())

    def add_expression(
        self,
        expression: Expression | ExpressionDefinition,
        call_key: str,
        when: type[When] | Iterable[type[When]] = Always,
        category: str | Iterable[str] | None = None,
    ) -> None:
        """Registers an expression and its documentation.

        :param when: Situations in which the UI shows the expression. Documentation only: it does
            not affect evaluation, so it must match the expression's required traits.
        :param category: Category in the UI, e.g. ``'math.rounding'``.
        """
        definition = extract_expression_definition(expression)
        requirements = _minimal(definition.requirements)
        docs_entry = self._docs.make_entry(
            call_key=call_key,
            requirements=requirements,
            docs=definition.docs,
            when=when,
            category=category,
        )

        registered = self._expressions.get(call_key, {})
        if requirements in registered:
            raise ValueError(
                f'Expression {call_key!r} with requirements '
                f'({self._names(requirements)}) is already registered.'
            )

        self._docs.add_entry(docs_entry)
        self._expressions.setdefault(call_key, {})[requirements] = ExpressionEnvelope(
            expression=definition,
            call_key=call_key,
        )

    def register[T: Expression | ExpressionDefinition](
        self,
        *,
        call_key: str,
        when: type[When] | Iterable[type[When]] = Always,
        category: str | Iterable[str] | None = None,
    ) -> Callable[[T], T]:
        def inner(expr: T) -> T:
            self.add_expression(expression=expr, call_key=call_key, when=when, category=category)
            return expr

        return inner

    def select_expression(self, call_key: str, traits: TraitsContainer) -> ExpressionEnvelope:
        trait_types = traits.trait_types
        candidates = {
            requirements: envelope
            for requirements, envelope in self._expressions.get(call_key, {}).items()
            if _is_satisfied(requirements, trait_types)
        }
        most_specific = [
            envelope
            for requirements, envelope in candidates.items()
            if not any(_is_more_specific(other, requirements) for other in candidates)
        ]

        if not most_specific:
            raise UnknownExpressionError(call_key)
        if len(most_specific) > 1:
            raise AmbiguousExpressionError(call_key, most_specific)
        return most_specific[0]

    async def collect_traits(self, event: Event) -> TraitsContainer:
        result = await self._dispatcher.propagate_event(
            event, additional_context={TRAITS_KEY: set()}
        )
        return TraitsContainer(*result.get(TRAITS_KEY, set()))

    async def evaluate(
        self,
        string: str,
        event: Event | None = None,
        ignore_errors: bool = False,
    ) -> EvaluationResult:
        traits = await self.collect_traits(event) if event is not None else TraitsContainer()

        decoded = call_decoder.extract_calls(string)
        parts: list[EvaluatedPart] = []
        errors: list[ExpressionError] = []

        for i in decoded.decoded:
            if isinstance(i, str):
                parts.append(i)
                continue

            try:
                part = await self._evaluate_call(i, traits)
            except Exception as err:
                if not isinstance(err, ExpressionExecutionError):
                    new_e = ExpressionExecutionError(expression_id=i.name)
                    new_e.__cause__ = err
                    err = new_e
                if ignore_errors:
                    errors.append(err)
                    continue
                raise err
            parts.append(part)

        return EvaluationResult(parts=parts, errors=errors, decoded=decoded)

    async def _evaluate_call(self, call: Call, traits: TraitsContainer) -> EvaluatedPart:
        result = await self.execute_call(call, traits)
        try:
            return await result.render(self._context)
        except Exception as e:
            raise ExpressionExecutionError(
                expression_id=call.name,
                message=f'An error occurred while rendering the result of {call.name!r}.',
            ) from e

    async def execute_call(self, call: Call, traits: TraitsContainer) -> ExpressionCallResult:
        envelope = self.select_expression(call.name, traits)

        args = [await self.resolve_value(arg, traits) for arg in call.args]
        kwargs = {
            key: await self.resolve_value(value, traits) for key, value in call.kwargs.items()
        }

        try:
            return await envelope.expression.execute(args, kwargs, traits, self._context)
        except Exception as e:
            raise ExpressionExecutionError(
                expression_id=call.name,
                message=f'An error occurred while executing {call.name!r}.',
            ) from e

    async def resolve_value(self, value: Any, traits: TraitsContainer) -> Any:
        if isinstance(value, Call):
            return (await self.execute_call(value, traits)).value

        if isinstance(value, tuple):
            return tuple([await self.resolve_value(item, traits) for item in value])

        if isinstance(value, frozendict):
            return frozendict(
                {key: await self.resolve_value(item, traits) for key, item in value.items()}
            )

        return value

    def merge_from(self, *managers: ExpressionsManager, skip_existing: bool = True) -> None:
        expressions = {k: v.copy() for k, v in self._expressions.items()}
        handlers = dict(self.traits_provider.handlers)
        new_handlers: list[Handler[Any]] = []

        for manager in managers:
            if manager is self:
                raise RuntimeError('A manager cannot be merged into itself.')

            for call_key, registered in manager._expressions.items():
                own = expressions.setdefault(call_key, {})
                for requirements, envelope in registered.items():
                    if requirements not in own:
                        own[requirements] = envelope
                    elif own[requirements] is not envelope and not skip_existing:
                        raise RuntimeError(
                            f'Expression {call_key!r} with requirements '
                            f'({self._names(requirements)}) is already registered.'
                        )

            for name, handler in manager.traits_provider.handlers.items():
                if name not in handlers:
                    handlers[name] = handler
                    new_handlers.append(handler)
                elif handlers[name] is not handler and not skip_existing:
                    raise RuntimeError(f'Trait provider {name!r} is already registered.')

        docs_state = self._docs._merged((i._docs for i in managers), skip_existing=skip_existing)

        for handler in new_handlers:
            self.traits_provider._register_handler(handler)
        self._expressions = expressions
        self._docs._apply(docs_state)

    @staticmethod
    def _names(requirements: Requirements) -> str:
        return ', '.join(sorted(i.__qualname__ for i in requirements)) or 'nothing'
