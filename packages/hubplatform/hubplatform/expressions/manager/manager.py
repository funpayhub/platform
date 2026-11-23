from __future__ import annotations


__all__ = [
    'ExpressionsManager',
    'EvaluationResult',
]

from typing import Any
from dataclasses import dataclass
from types import MappingProxyType
from itertools import combinations
from collections.abc import Mapping, Callable, Iterable, Sequence

from eventry.asyncio import Event

from hubplatform.logging.loggers import expressions as _logger

from .scope import ExpressionsScope
from ..places import ExpressionsPlace, PlaceExpressions
from ..syntax import Call, StringWithCalls, call_decoder
from ..traits import Trait, TraitsContainer
from .category import (
    CategoryPath,
    ExpressionsCategoryInfo,
    ExpressionsCategoryNode,
    normalize_category_path,
)
from .envelope import ExpressionEnvelope
from ..fragments import Fragment, EvaluatedPart, fragment_to_text
from ..providers import TraitsRouter, TraitProvider, static_shapes, collect_traits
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
    ExpressionsConfigurationError,
)
from ..requirement import Requirement


@dataclass(frozen=True)
class EvaluationResult:
    parts: Sequence[EvaluatedPart]
    """
    Text and fragments in text order. Neighbouring text is merged into one string
    and empty strings are dropped, so two strings never follow each other.
    Always stored as a tuple, whatever sequence is passed.
    """
    decoded: StringWithCalls
    errors: Sequence[ExpressionError] = ()
    """Errors of failed calls (only with ``ignore_errors=True``). Always stored as a tuple."""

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


def _names(types: Iterable[type[Trait]]) -> str:
    return ', '.join(sorted(i.__qualname__ for i in types)) or 'no traits'


class ExpressionsManager:
    """Registers expressions, trait providers and places, resolves names and evaluates texts.

    - Each expression declares a ``Requirement``: the trait types it needs. Several expressions
      can be registered under one call key with different requirements; for a set of traits, the
      call key refers to the most specific expression whose requirement the traits satisfy.
      An expression that is more specific than another one with the same call key must be
      registered with ``override=True``, and ``override=True`` without a less specific
      expression to override is an error.
    - Trait providers (``traits_router``) turn an event into traits.
    - Places tell where texts are used and which events they are evaluated with. ``freeze()``
      computes the expressions of every place from the providers' declarations and fails if a
      call key is ambiguous in a place.

    Resolution is cached per shape (the set of trait types).
    """

    MAX_OPTIONAL_TRAITS_TO_CHECK = 10
    """``freeze()`` checks every combination of optional traits of a place event only if there
    are at most this many optional traits; otherwise it checks only none and all of them."""

    def __init__(self, context: Mapping[str, Any] | None = None) -> None:
        self._expressions: dict[str, dict[Requirement, ExpressionEnvelope]] = {}
        self._categories: dict[CategoryPath, ExpressionsCategoryInfo] = {}
        self._places: dict[str, ExpressionsPlace] = {}
        self._traits_router = TraitsRouter('expressions_traits')

        self._categories_tree: ExpressionsCategoryNode = ExpressionsCategoryNode()
        self._providers: tuple[TraitProvider, ...] = ()
        self._scopes: dict[frozenset[type[Trait]], ExpressionsScope] = {}
        self._place_expressions: dict[str, PlaceExpressions] = {}

        self._frozen = False
        self._context: Mapping[str, Any] = context if context is not None else {}

    @property
    def frozen(self) -> bool:
        return self._frozen

    @property
    def context(self) -> Mapping[str, Any]:
        """Data passed by argument name to trait providers and expression renderers."""
        return self._context

    def set_context(self, context: Mapping[str, Any]) -> None:
        self._context = context

    @property
    def traits_router(self) -> TraitsRouter:
        """The root router of trait providers. Attach routers of components and plugins to it."""
        return self._traits_router

    @property
    def providers(self) -> tuple[TraitProvider, ...]:
        """Every trait provider under ``traits_router``. Available after freezing."""
        self._check_frozen()
        return self._providers

    # ------------------------------------------------------------------ registration

    def add_place(self, place: ExpressionsPlace) -> None:
        self._check_not_frozen()
        if not isinstance(place, ExpressionsPlace):
            raise TypeError(f'`place` must be an `ExpressionsPlace`, not {type(place)!r}.')
        if place.id in self._places:
            raise ValueError(f'Place {place.id!r} is already registered.')
        self._places[place.id] = place

    @property
    def places(self) -> Mapping[str, ExpressionsPlace]:
        """Registered places by ID, in registration order."""
        return MappingProxyType(self._places)

    def add_expression(
        self,
        expression: Expression | ExpressionDefinition,
        call_key: str,
        category: Sequence[str] | None = None,
        override: bool = False,
    ) -> None:
        """Registers an expression. Its requirement comes from ``@expression(requires=...)``.

        :param override: The expression replaces a less specific expression with the same
            call key where both are available.
        """
        self._check_not_frozen()
        category_path = None if category is None else normalize_category_path(category)

        definition = (
            expression
            if isinstance(expression, ExpressionDefinition)
            else extract_expression_definition(expression)
        )

        registered = self._expressions.setdefault(call_key, {})
        if definition.requirement in registered:
            raise ValueError(
                f'Call key {call_key!r} already registered for {definition.requirement!r}.'
            )

        registered[definition.requirement] = ExpressionEnvelope(
            expression=definition,
            call_key=call_key,
            category=category_path,
            override=override,
        )

    def register[T: Expression | ExpressionDefinition](
        self,
        *,
        call_key: str,
        category: Sequence[str] | None = None,
        override: bool = False,
    ) -> Callable[[T], T]:
        def inner(expr: T) -> T:
            self.add_expression(
                expression=expr, call_key=call_key, category=category, override=override
            )
            return expr

        return inner

    def add_category(
        self, category_path: Sequence[str], category: ExpressionsCategoryInfo
    ) -> None:
        self._check_not_frozen()
        path = normalize_category_path(category_path)
        if path in self._categories:
            raise ValueError(f'Category {path!r} is already registered.')
        self._categories[path] = category

    # ------------------------------------------------------------------ lookup

    @property
    def call_keys(self) -> tuple[str, ...]:
        return tuple(self._expressions)

    def get_registrations(self, call_key: str) -> tuple[ExpressionEnvelope, ...]:
        """Every expression registered under ``call_key``, whatever its requirement."""
        return tuple(self._expressions.get(call_key, {}).values())

    def get_default_registration(self, call_key: str) -> ExpressionEnvelope:
        """The least specific expression registered under ``call_key``: the one that is not more
        specific than any other (the first one, if there are several). Raises ``KeyError``."""
        registered = list(self._expressions.get(call_key, {}).values())
        for envelope in registered:
            if not any(
                envelope.requirement.is_more_specific_than(i.requirement) for i in registered
            ):
                return envelope
        raise KeyError(f'There is no expression {call_key!r}.')

    @property
    def categories(self) -> Mapping[CategoryPath, ExpressionsCategoryInfo]:
        return MappingProxyType(self._categories)

    @property
    def categories_tree(self) -> ExpressionsCategoryNode:
        """Root of the categories tree. Available after freezing."""
        self._check_frozen()
        return self._categories_tree

    def get_category(self, category_path: Sequence[str] = ()) -> ExpressionsCategoryNode:
        """Finds a category node by its path. The empty path is the root.
        Raises `KeyError` if there is no such category."""
        self._check_frozen()
        curr = self._categories_tree
        for category_id in category_path:
            if category_id not in curr.subcategories:
                raise KeyError(f'Category {tuple(category_path)!r} does not exist.')
            curr = curr.subcategories[category_id]
        return curr

    def get_scope(self, traits: TraitsContainer | Iterable[type[Trait]]) -> ExpressionsScope:
        """Returns the expressions available for a container, or for traits of the given types.
        Results are cached by shape."""
        self._check_frozen()
        shape = traits.shape if isinstance(traits, TraitsContainer) else frozenset(traits)
        for trait_type in shape:
            if not isinstance(trait_type, type) or not issubclass(trait_type, Trait):
                raise TypeError(f'{trait_type!r} is not a subclass of `Trait`.')
        return self._get_scope(shape)

    def get_place_expressions(self, place_id: str) -> PlaceExpressions:
        """Expressions of a registered place. Raises ``KeyError`` if there is no such place."""
        self._check_frozen()
        return self._place_expressions[place_id]

    def get_expression_places(
        self, call_key: str
    ) -> tuple[tuple[ExpressionsPlace, ...], tuple[ExpressionsPlace, ...]]:
        """Places where ``call_key`` always works and places where it works only sometimes."""
        self._check_frozen()
        works = tuple(i.place for i in self._place_expressions.values() if call_key in i.works)
        may_work = tuple(
            i.place for i in self._place_expressions.values() if call_key in i.may_work
        )
        return works, may_work

    # ------------------------------------------------------------------ freeze

    def freeze(self) -> None:
        """Checks the registrations, computes the expressions of every place and locks the
        manager.

        Raises ``ExpressionsConfigurationError`` with every problem found: a wrong use of
        ``override`` or a call key that is ambiguous in a place. The manager stays unfrozen in
        that case.
        """
        if self._frozen:
            return

        self._scopes = {}
        providers = tuple(self._traits_router.all_providers())
        problems = self._check_overrides()
        place_expressions: dict[str, PlaceExpressions] = {}
        for place in self._places.values():
            expressions, place_problems = self._analyze_place(place, providers)
            place_expressions[place.id] = expressions
            problems.extend(i for i in place_problems if i not in problems)

        if problems:
            raise ExpressionsConfigurationError(problems)

        self._providers = providers
        self._place_expressions = place_expressions
        self._categories_tree = self._build_categories_tree()
        self._frozen = True

    # ------------------------------------------------------------------ evaluation

    async def collect_traits(self, event: Event) -> TraitsContainer:
        """Runs the trait providers for ``event`` and returns the collected traits."""
        self._check_frozen()
        return await collect_traits(
            self._traits_router, event, dict(self._context), providers=self._providers
        )

    async def evaluate(
        self,
        string: str,
        event: Event | None = None,
        *,
        traits: TraitsContainer | None = None,
        ignore_errors: bool = False,
    ) -> EvaluationResult:
        """Evaluates ``string`` and returns it as a sequence of text and fragments.

        The traits are collected from ``event`` by the trait providers, or taken from ``traits``.
        Without both, only expressions without requirements are available.

        Each top-level call is executed once. Its result is rendered with the expression's renderer
        (or ``str()``); a ``Fragment`` returned by the expression or by its renderer is kept as an
        object. The code that sends the result decides how to send each fragment. Where only text
        can be used, take ``result.text``: it replaces fragments with their text fallbacks.

        With ``ignore_errors=True``, a failed call is dropped from the result and its error is
        added to ``errors``. Otherwise the first error is raised.
        """
        if traits is None:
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
        """Executes ``call`` once and renders its result into text or a fragment."""
        result = await self.execute_call(call, traits)
        try:
            return await result.render(self._context)
        except Exception as e:
            raise ExpressionExecutionError(
                expression_id=call.name,
                message=f'An error occurred while rendering the result of {call.name!r}.',
            ) from e

    def resolve_call_key(self, call_key: str, traits: TraitsContainer) -> ExpressionEnvelope:
        """Returns the expression that ``call_key`` refers to for ``traits``.

        Raises ``UnknownExpressionError`` or ``AmbiguousExpressionError``.
        """
        scope = self.get_scope(traits)
        if call_key in scope.ambiguous:
            raise AmbiguousExpressionError(call_key, scope.ambiguous[call_key])
        envelope = scope.expressions.get(call_key)
        if envelope is None:
            raise UnknownExpressionError(call_key)
        return envelope

    async def execute_call(self, call: Call, traits: TraitsContainer) -> ExpressionCallResult:
        envelope = self.resolve_call_key(call.name, traits)

        args = [await self.resolve_value(arg, traits) for arg in call.args]
        kwargs = {
            key: await self.resolve_value(value, traits) for key, value in call.kwargs.items()
        }

        try:
            return await envelope.expression.execute(traits, args, kwargs, self._context)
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

    # ------------------------------------------------------------------ internals

    def _check_not_frozen(self) -> None:
        if self._frozen:
            raise RuntimeError("Operation available only when expressions manager isn't frozen.")

    def _check_frozen(self) -> None:
        if not self._frozen:
            raise RuntimeError('Operation available only when expressions manager is frozen.')

    def _get_scope(self, shape: frozenset[type[Trait]]) -> ExpressionsScope:
        scope = self._scopes.get(shape)
        if scope is None:
            scope = self._resolve(shape)
            self._scopes[shape] = scope
        return scope

    def _resolve(self, shape: frozenset[type[Trait]]) -> ExpressionsScope:
        """Picks the most specific expression for every call key available for ``shape``."""
        expressions: dict[str, ExpressionEnvelope] = {}
        ambiguous: dict[str, list[ExpressionEnvelope]] = {}
        for call_key, registered in self._expressions.items():
            candidates = [i for i in registered.values() if i.requirement.is_satisfied_by(shape)]
            most_specific = [
                i
                for i in candidates
                if not any(j.requirement.is_more_specific_than(i.requirement) for j in candidates)
            ]
            if len(most_specific) == 1:
                expressions[call_key] = most_specific[0]
            elif most_specific:
                ambiguous[call_key] = most_specific
        return ExpressionsScope(shape, expressions, ambiguous)

    def _check_overrides(self) -> list[str]:
        """Checks that ``override=True`` is used exactly where an expression is more specific
        than another expression with the same call key."""
        problems: list[str] = []
        for call_key, registered in self._expressions.items():
            for envelope in registered.values():
                overridden = [
                    i.requirement
                    for i in registered.values()
                    if envelope.requirement.is_more_specific_than(i.requirement)
                ]
                if overridden and not envelope.override:
                    problems.append(
                        f'${call_key} for {envelope.requirement!r} overrides ${call_key} for '
                        f'{", ".join(map(repr, overridden))}, but is not registered with '
                        f'`override=True`.'
                    )
                elif envelope.override and not overridden:
                    problems.append(
                        f'${call_key} for {envelope.requirement!r} is registered with '
                        f'`override=True`, but there is no less specific ${call_key} to override.'
                    )
        return problems

    def _possible_shapes(
        self,
        providers: Sequence[TraitProvider],
        event_type: type[Event],
        guaranteed: frozenset[type[Trait]],
        possible: frozenset[type[Trait]],
    ) -> list[frozenset[type[Trait]]]:
        """Shapes that texts evaluated with ``event_type`` can have: the guaranteed traits plus
        every combination of optional traits that providers can produce together."""
        optional = sorted(possible - guaranteed, key=lambda i: i.__qualname__)
        if len(optional) > self.MAX_OPTIONAL_TRAITS_TO_CHECK:
            _logger.manager.warning(
                'Event %s has %d optional traits; only shapes without and with all of them are '
                'checked for ambiguous expressions.',
                event_type.__qualname__,
                len(optional),
            )
            return [guaranteed, possible]

        matching = [i for i in providers if issubclass(event_type, i.event_type)]
        shapes = []
        for size in range(len(optional) + 1):
            for subset in combinations(optional, size):
                shape = guaranteed | frozenset(subset)
                feasible = all(
                    any(
                        i.provides is trait_type and i.requirement.is_satisfied_by(shape)
                        for i in matching
                    )
                    for trait_type in subset
                )
                if feasible:
                    shapes.append(shape)
        return shapes

    def _analyze_place(
        self, place: ExpressionsPlace, providers: Sequence[TraitProvider]
    ) -> tuple[PlaceExpressions, list[str]]:
        if not place.event_types:
            # Without traits only expressions without requirements are available, and there can
            # be only one of them per call key, so nothing can be ambiguous.
            return PlaceExpressions(place, works=self._get_scope(frozenset()).expressions), []

        problems: list[str] = []
        per_event: list[tuple[Mapping[str, ExpressionEnvelope], Mapping[str, ExpressionEnvelope]]]
        per_event = []
        for event_type in place.event_types:
            guaranteed, possible = static_shapes(providers, event_type)
            for shape in self._possible_shapes(providers, event_type, guaranteed, possible):
                for key, candidates in self._get_scope(shape).ambiguous.items():
                    problem = (
                        f'${key} is ambiguous in place {place.id!r} for {event_type.__qualname__} '
                        f'with traits ({_names(shape)}): it is registered for '
                        f'{", ".join(repr(i.requirement) for i in candidates)}. Register an '
                        f'override that requires the traits of all of them.'
                    )
                    if problem not in problems:
                        problems.append(problem)
            per_event.append(
                (self._get_scope(guaranteed).expressions, self._get_scope(possible).expressions)
            )

        works_keys = set.intersection(*(set(i[0]) for i in per_event))
        may_keys = set.union(*(set(i[1]) for i in per_event)) - works_keys
        works = {k: v for k, v in per_event[0][0].items() if k in works_keys}
        may_work: dict[str, ExpressionEnvelope] = {}
        for _, possible_expressions in per_event:
            for key, envelope in possible_expressions.items():
                if key in may_keys:
                    may_work.setdefault(key, envelope)
        return PlaceExpressions(place, works=works, may_work=may_work), problems

    def _build_categories_tree(self) -> ExpressionsCategoryNode:
        used = {
            i.category
            for registered in self._expressions.values()
            for i in registered.values()
            if i.category is not None
        }
        paths = [*self._categories, *sorted(used - self._categories.keys())]

        root = ExpressionsCategoryNode()
        for path in paths:
            curr = root
            for i, category_id in enumerate(path, 1):
                if category_id not in curr.subcategories:
                    curr._add_subcategory(
                        ExpressionsCategoryNode(category_id, self._categories.get(path[:i]))
                    )
                curr = curr.subcategories[category_id]
        return root

    def _copy(self) -> ExpressionsManager:
        manager = ExpressionsManager(self._context)
        manager._expressions = {k: v.copy() for k, v in self._expressions.items()}
        manager._categories = self._categories.copy()
        manager._places = self._places.copy()
        return manager

    def _merge_single(self, manager: ExpressionsManager, skip_existing: bool = True) -> None:
        self._check_not_frozen()
        if not skip_existing:
            for call_key, registered in manager._expressions.items():
                if col := self._expressions.get(call_key, {}).keys() & registered.keys():
                    requirements = ', '.join(map(repr, col))
                    raise RuntimeError(
                        f'Call key {call_key!r} already registered for {requirements}.'
                    )

            if col2 := self._categories.keys() & manager._categories.keys():
                raise RuntimeError(f'Categories {col2!r} already registered.')

            if col3 := self._places.keys() & manager._places.keys():
                raise RuntimeError(f'Places {col3!r} already registered.')

        for call_key, registered in manager._expressions.items():
            own = self._expressions.setdefault(call_key, {})
            own |= {k: v for k, v in registered.items() if k not in own}

        self._categories |= {
            k: v for k, v in manager._categories.items() if k not in self._categories
        }
        self._places |= {k: v for k, v in manager._places.items() if k not in self._places}

    def _replace_with(self, manager: ExpressionsManager) -> None:
        self._check_not_frozen()
        self._expressions = manager._expressions
        self._categories = manager._categories
        self._places = manager._places

    def merge_from(self, *managers: ExpressionsManager, skip_existing: bool = True) -> None:
        """Copies expressions, categories and places of ``managers``. Trait providers are not
        copied: attach their routers to ``traits_router`` instead."""
        self._check_not_frozen()
        if not managers:
            return

        candidate = self._copy()
        for manager in managers:
            candidate._merge_single(manager, skip_existing=skip_existing)

        self._replace_with(candidate)
