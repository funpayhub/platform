from __future__ import annotations


__all__ = [
    'ExpressionsManager',
    'EvaluationResult',
]

from typing import Any, TypeAlias
from dataclasses import dataclass
from types import MappingProxyType
from itertools import chain
from collections.abc import Mapping, Callable, Sequence

from eventry.asyncio import HandlerManager

from .scope import ExpressionsScope
from ..syntax import Call, StringWithCalls, call_decoder
from .category import (
    CategoryPath,
    ExpressionsCategoryInfo,
    ExpressionsCategoryNode,
    normalize_category_path,
)
from .envelope import ExpressionEnvelope
from ..fragments import Fragment, EvaluatedPart, fragment_to_text
from ..definition import (
    Expression,
    ExpressionCallResult,
    ExpressionDefinition,
    extract_expression_definition,
)
from ..exceptions import ExpressionError, ExpressionExecutionError
from ..call_context import ExpressionContext
from .routing.router import ExpressionsManagerRouter
from .routing.dispatcher import ExpressionsManagerDispatcher


_ContextTree: TypeAlias = dict[type[ExpressionContext], '_ContextTree']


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


class ExpressionsManager:
    def __init__(self, context: Mapping[str, Any]) -> None:
        self._expressions: dict[type[ExpressionContext], dict[str, ExpressionEnvelope]] = {}
        self._categories: dict[CategoryPath, ExpressionsCategoryInfo] = {}

        self._context_type_to_id: dict[type[ExpressionContext], str] = {}
        self._id_to_context_type: dict[str, type[ExpressionContext]] = {}

        self._categories_tree: ExpressionsCategoryNode = ExpressionsCategoryNode()
        self._scope_tree: ExpressionsScope = ExpressionsScope(ExpressionContext)

        self._router = ExpressionsManagerRouter(name='hubplatform_expressions.root')
        self._dispatcher = ExpressionsManagerDispatcher()

        self._frozen = False
        self._context = context

    @property
    def traits_provider(self) -> HandlerManager:
        return self._router.trait

    @property
    def frozen(self) -> bool:
        return self._frozen

    def get(self, context: type[ExpressionContext]) -> ExpressionsScope:
        self._check_frozen()
        curr = self._scope_tree
        for i in context.get_available_context_types()[1:]:
            if i not in curr.subscopes:
                raise ValueError(
                    f'{context.__module__}.{context.__qualname__} does not exist in scopes tree.'
                )
            curr = curr.subscopes[i]
        return curr

    def get_by_id(self, context_id: str) -> ExpressionsScope:
        self._check_frozen()
        if context_id not in self._id_to_context_type:
            raise KeyError(f'Context ID {context_id!r} is not registered.')
        return self.get(self._id_to_context_type[context_id])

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

    def add_context(self, context_type: type[ExpressionContext], id: str) -> None:
        self._check_not_frozen()
        if context_type in self._context_type_to_id:
            raise ValueError(
                f"Context type '{context_type.__module__}.{context_type.__qualname__}' "
                f'already registered under ID {self._context_type_to_id[context_type]!r}.'
            )

        if id in self._id_to_context_type:
            ctx_type = self._id_to_context_type[id]
            raise ValueError(
                f'ID {id!r} is already acquired by '
                f"'{ctx_type.__module__}.{ctx_type.__qualname__}'."
            )

        self._context_type_to_id[context_type] = id
        self._id_to_context_type[id] = context_type

    def add_expression(
        self,
        expression: Expression | ExpressionDefinition,
        context_type: type[ExpressionContext],
        call_key: str,
        category: Sequence[str] | None = None,
    ) -> None:
        self._check_not_frozen()
        category_path = None if category is None else normalize_category_path(category)

        expression = (
            expression
            if isinstance(expression, ExpressionDefinition)
            else extract_expression_definition(expression)
        )
        if not isinstance(context_type, type) or not issubclass(context_type, ExpressionContext):
            raise TypeError('`context_type` must be a subclass of `ExpressionContext`.')

        if context_type not in self._expressions:
            self._expressions[context_type] = {}

        if call_key in self._expressions[context_type]:
            raise ValueError(
                f'Call key {call_key!r} already registered in {context_type.__qualname__} context.'
            )

        self._expressions[context_type][call_key] = ExpressionEnvelope(
            call_key=call_key, category=category_path, expression=expression
        )

    def register[T: Expression | ExpressionDefinition](
        self,
        *,
        context_type: type[ExpressionContext],
        call_key: str,
        category: Sequence[str] | None = None,
    ) -> Callable[[T], T]:
        def inner(expr: T) -> T:
            self.add_expression(
                expression=expr,
                context_type=context_type,
                call_key=call_key,
                category=category,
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

    def freeze(self) -> None:
        if self._frozen:
            return

        self._check_all_context_types_are_registered()
        self._scope_tree = self._build_scopes_tree()
        self._categories_tree = self._build_categories_tree()
        self._frozen = True

    async def evaluate(
        self,
        string: str,
        context: ExpressionContext,
        ignore_errors: bool = False,
    ) -> EvaluationResult:
        """Evaluates ``string`` and returns it as a sequence of text and fragments.

        Each top-level call is executed once. Its result is rendered with the expression's renderer
        (or ``str()``); a ``Fragment`` returned by the expression or by its renderer is kept as an
        object. The code that sends the result decides how to send each fragment. Where only text
        can be used, take ``result.text``: it replaces fragments with their text fallbacks.

        With ``ignore_errors=True``, a failed call is dropped from the result and its error is
        added to ``errors``. Otherwise the first error is raised.
        """
        decoded = call_decoder.extract_calls(string)
        parts: list[EvaluatedPart] = []
        errors: list[ExpressionError] = []

        for i in decoded.decoded:
            if isinstance(i, str):
                parts.append(i)
                continue

            try:
                part = await self._evaluate_call(i, context)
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

    async def _evaluate_call(self, call: Call, ctx: ExpressionContext) -> EvaluatedPart:
        """Executes ``call`` once and renders its result into text or a fragment."""
        result = await self.execute_call(call, ctx)
        try:
            return await result.render(self._context)
        except Exception as e:
            raise ExpressionExecutionError(
                expression_id=call.name,
                message=f'An error occurred while rendering the result of {call.name!r}.',
            ) from e

    async def execute_call(self, call: Call, ctx: ExpressionContext) -> ExpressionCallResult:
        scope = self.get(type(ctx))
        expr = scope.available_expressions.get(call.name)
        if expr is None:
            raise ExpressionExecutionError(
                expression_id=call.name,
                message=f'Formatter {call.name!r} does not exist in manager.',
            )

        args = [await self.resolve_value(arg, ctx) for arg in call.args]
        kwargs = {key: await self.resolve_value(value, ctx) for key, value in call.kwargs.items()}

        try:
            return await expr.expression.execute(args, kwargs, ctx, self._context)
        except Exception as e:
            raise ExpressionExecutionError(
                expression_id=call.name,
                message=f'An error occurred while executing {call.name!r}.',
            ) from e

    async def resolve_value(self, value: Any, context: ExpressionContext) -> Any:
        if isinstance(value, Call):
            return (await self.execute_call(value, context)).value

        if isinstance(value, tuple):
            return tuple([await self.resolve_value(item, context) for item in value])

        if isinstance(value, frozendict):
            return frozendict(
                {key: await self.resolve_value(item, context) for key, item in value.items()}
            )

        return value

    def _check_not_frozen(self) -> None:
        if self._frozen:
            raise RuntimeError("Operation available only when expressions manager isn't frozen.")

    def _check_frozen(self) -> None:
        if not self._frozen:
            raise RuntimeError('Operation available only when expressions manager is frozen.')

    def _build_context_tree(self) -> _ContextTree:
        result: _ContextTree = {ExpressionContext: {}}
        for context_type in chain(self._expressions, self._context_type_to_id):
            curr = result
            for curr_context_type in context_type.get_available_context_types():
                if curr_context_type not in curr:
                    curr[curr_context_type] = {}
                curr = curr[curr_context_type]
        return result

    def _build_categories_tree(self) -> ExpressionsCategoryNode:
        used = {
            i.category
            for exprs in self._expressions.values()
            for i in exprs.values()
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

    def _check_all_context_types_are_registered(self) -> None:
        for context_type in self._expressions:
            if context_type not in self._context_type_to_id:
                raise RuntimeError(
                    f'Context type {context_type.__module__}.{context_type.__qualname__} '
                    f'has bound expressions, but it is not registered.'
                )

    def _build_scopes_tree(
        self, tree: _ContextTree | None = None, attach_to: ExpressionsScope | None = None
    ) -> ExpressionsScope:
        tree = self._build_context_tree()[ExpressionContext] if tree is None else tree
        if attach_to is None:
            attach_to = ExpressionsScope(
                ExpressionContext, self._context_type_to_id.get(ExpressionContext)
            )
            expressions = self._expressions.get(ExpressionContext, {})
            attach_to._add_expressions(expressions.values())

        for context_type in tree:
            subscope = ExpressionsScope(context_type, self._context_type_to_id.get(context_type))
            expressions = self._expressions.get(context_type, {})
            subscope._add_expressions(expressions.values())
            attach_to._add_subscope(self._build_scopes_tree(tree[context_type], subscope))
        return attach_to

    def _copy(self) -> ExpressionsManager:
        manager = ExpressionsManager({})
        manager._expressions = {k: v.copy() for k, v in self._expressions.items()}
        manager._categories = self._categories.copy()
        manager._context_type_to_id = self._context_type_to_id.copy()
        manager._id_to_context_type = self._id_to_context_type.copy()
        return manager

    def _merge_single(self, manager: ExpressionsManager, skip_existing: bool = True) -> None:
        self._check_not_frozen()
        if not skip_existing:
            for ctx_type in manager._expressions:
                self_exprs = self._expressions.get(ctx_type, {})
                if col := self_exprs.keys() & manager._expressions[ctx_type].keys():
                    raise RuntimeError(f'Expressions {col!r} already registered.')

            if col2 := self._categories.keys() & manager._categories.keys():
                raise RuntimeError(f'Categories {col2!r} already registered.')

            if col3 := self._context_type_to_id.keys() & manager._context_type_to_id.keys():
                raise RuntimeError(f'Context types {col3!r} already registered.')

            if col4 := self._id_to_context_type.keys() & manager._id_to_context_type.keys():
                raise RuntimeError(f'Context type IDs {col4} already registered.')

        for ctx_type in manager._expressions:
            if ctx_type not in self._expressions:
                self._expressions[ctx_type] = {}

            self._expressions[ctx_type] |= {
                k: v
                for k, v in manager._expressions[ctx_type].items()
                if k not in self._expressions[ctx_type]
            }
        self._categories |= {
            k: v for k, v in manager._categories.items() if k not in self._categories
        }

        id_to_merge = {k for k in manager._id_to_context_type if k not in self._id_to_context_type}
        context_types_to_merge = {
            k: v
            for k, v in manager._context_type_to_id.items()
            if k not in self._context_type_to_id and v in id_to_merge
        }
        self._context_type_to_id |= context_types_to_merge
        self._id_to_context_type |= {v: k for k, v in context_types_to_merge.items()}

    def _replace_with(self, manager: ExpressionsManager) -> None:
        self._check_not_frozen()
        self._expressions = manager._expressions
        self._categories = manager._categories
        self._context_type_to_id = manager._context_type_to_id
        self._id_to_context_type = manager._id_to_context_type

    def merge_from(self, *managers: ExpressionsManager, skip_existing: bool = True) -> None:
        self._check_not_frozen()
        if not managers:
            return

        candidate = self._copy()
        for manager in managers:
            candidate._merge_single(manager, skip_existing=skip_existing)

        self._replace_with(candidate)
