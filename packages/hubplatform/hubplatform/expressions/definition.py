from __future__ import annotations


__all__ = [
    'ExpressionDefinition',
    'ExpressionCallResult',
    'ExpressionRenderer',
    'Expression',
    'expression',
    'extract_expression_definition',
]

import inspect
import functools
from typing import Any, Protocol, Sequence, ParamSpec, runtime_checkable
from dataclasses import field, dataclass
from collections.abc import Set, Mapping, Callable, Awaitable

from eventry.asyncio.callable_wrappers import CallableWrapper

from .docs import ExpressionDocs
from .traits import Trait, TraitsContainer
from .fragments import Fragment, EvaluatedPart


_P = ParamSpec('_P')


@runtime_checkable
class ExpressionProto(Protocol[_P]):
    async def __call__(self, _c: Any, /, *_a: _P.args, **_kw: _P.kwargs) -> Any:
        pass


@runtime_checkable
class ExpressionWithRendererProto(ExpressionProto[_P], Protocol[_P]):
    async def render(self, _c: Any, _v: Any, /, *_a: _P.args, **_kw: _P.kwargs) -> str | Fragment:
        pass


type Expression = ExpressionProto[Any] | type[ExpressionProto[Any]]


@dataclass(frozen=True)
class ExpressionDefinition:
    call: Expression
    docs: ExpressionDocs
    requirements: Set[type[Trait]] = frozenset()
    _wrapped: CallableWrapper[str] = field(init=False)
    _wrapped_init: CallableWrapper[None] | None = field(init=False, default=None)
    _wrapped_renderer: CallableWrapper[str | Fragment] | None = field(init=False, default=None)
    _is_class: bool = field(init=False)

    def __post_init__(self) -> None:
        for trait_type in self.requirements:
            if not isinstance(trait_type, type) or not issubclass(trait_type, Trait):
                raise TypeError(
                    f'Expression requires {trait_type!r}, which is not a subclass of `Trait`.'
                )

        if not isinstance(self.docs, ExpressionDocs):
            raise TypeError(
                f'Expression docs must be an instance of `ExpressionDocs`, not {type(self.docs)}.'
            )
        if isinstance(self.call, type):
            object.__setattr__(self, '_is_class', True)
            object.__setattr__(self, '_wrapped', CallableWrapper(self.call.__call__))
            object.__setattr__(self, '_wrapped_init', CallableWrapper(self.call.__init__))
            if hasattr(self.call, 'render') and inspect.iscoroutinefunction(self.call.render):
                object.__setattr__(self, '_wrapped_renderer', CallableWrapper(self.call.render))
        else:
            object.__setattr__(self, '_is_class', False)
            object.__setattr__(self, '_wrapped', CallableWrapper(self.call))

        requirements = set(self.requirements)
        requirements = frozenset(
            cls
            for cls in requirements
            if not any(issubclass(other, cls) for other in requirements if other is not cls)
        )
        object.__setattr__(self, 'requirements', requirements)

    async def execute(
        self,
        args: Sequence[Any],
        kwargs: Mapping[str, Any],
        traits: TraitsContainer,
        di: Mapping[str, Any],
    ) -> ExpressionCallResult:
        instance: Any = None
        if self._is_class and self._wrapped_init is not None:
            instance = object.__new__(self.call)  # type: ignore[arg-type]
            call_args, call_kwargs = self._wrapped_init.collect_args(
                args=[instance, *args], kwargs=kwargs
            )
            self.call.__init__(*call_args, **call_kwargs)  # type: ignore[misc]
            value = await self._wrapped(args=[instance, traits], data=di, to_thread=False)
        else:
            value = await self._wrapped(
                args=[traits, *args], data={**kwargs, **di}, to_thread=False
            )

        renderer: ExpressionRenderer | None = None
        if self._wrapped_renderer is not None:
            renderer = functools.partial(self._call_renderer, self._wrapped_renderer, instance)
        return ExpressionCallResult(value=value, traits=traits, renderer=renderer)

    @staticmethod
    async def _call_renderer(
        wrapped_renderer: CallableWrapper[str | Fragment],
        instance: Any,
        traits: TraitsContainer,
        value: Any,
        di: Mapping[str, Any],
    ) -> Any:
        return await wrapped_renderer(args=[instance, traits, value], data=di, to_thread=False)

    def check_requirements(self, *traits: Trait) -> bool:
        trait_types = set(type(trait) for trait in traits)
        for req in self.requirements:
            for trait_type in trait_types:
                if issubclass(trait_type, req):
                    break
            else:
                return False
        return True


type ExpressionRenderer = Callable[[TraitsContainer, Any, Mapping[str, Any]], Awaitable[Any]]
"""
Renders the value of a call: ``renderer(traits, value, di)``.
Must return a string or a ``Fragment``.
"""


@dataclass(frozen=True, slots=True)
class ExpressionCallResult:
    """Raw result of one expression call, with the renderer of the expression that made it."""

    value: Any
    """The value returned by the expression."""

    traits: TraitsContainer
    """The traits the expression was called with. The value is rendered with them too."""

    renderer: ExpressionRenderer | None = None
    """The renderer of the expression, ``None`` if it has no renderer."""

    async def render(self, di: Mapping[str, Any]) -> EvaluatedPart:
        """Converts the value into a part of the evaluated string.

        - With a renderer, its result is used. It must be a string or a ``Fragment``.
        - Without a renderer, a ``Fragment`` is kept as-is and any other value is converted
          with ``str()``.
        """
        if self.renderer is None:
            if isinstance(self.value, Fragment):
                return self.value
            return str(self.value)

        rendered = await self.renderer(self.traits, self.value, di)
        if not isinstance(rendered, (str, Fragment)):
            raise TypeError(
                'Expression renderer must return a string or a `Fragment`, '
                f'not {type(rendered).__name__}.'
            )
        return rendered


def expression[T: Expression](
    *requires: type[Trait],
    docs: ExpressionDocs | None = None,
) -> Callable[[T], T]:
    def inner(expression_obj: T) -> T:
        definition = ExpressionDefinition(
            call=expression_obj,
            requirements=set(requires),
            docs=docs if docs is not None else ExpressionDocs(name='No docs', overview='No docs'),
        )
        setattr(expression_obj, '__hubplatform_expression_definition__', definition)
        return expression_obj

    return inner


def extract_expression_definition(obj: object) -> ExpressionDefinition:
    if isinstance(obj, ExpressionDefinition):
        return obj
    definition = getattr(obj, '__hubplatform_expression_definition__', None)
    if not isinstance(definition, ExpressionDefinition):
        raise ValueError(f'{obj} was not wrapped with `@expression` decorator.')
    return definition
