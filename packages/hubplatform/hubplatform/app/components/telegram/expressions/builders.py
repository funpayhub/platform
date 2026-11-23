from __future__ import annotations

from typing import Literal, Annotated
from collections.abc import Mapping, Iterable

from eventry.asyncio.config import FromContext

from hubplatform.i18n import I18nString, I18nMultiString
from hubplatform.telegram.ui import (
    MenuSpec,
    UIRegistry,
    MenuContext,
    MenuBuildContext,
    MenuBuildingSpec,
    KeyboardBlockSpec,
)
from hubplatform.expressions.docs import ArgDocs
from hubplatform.expressions.places import ExpressionsPlace
from hubplatform.expressions.manager import ExpressionEnvelope, ExpressionsManager
from hubplatform.expressions.manager.scope import group_by_category
from hubplatform.expressions.manager.category import CategoryPath, ExpressionsCategoryNode
from hubplatform.app.components.telegram.menu_ids import MenuIDs
from hubplatform.app.components.telegram.ui.callbacks import OpenMenu
from hubplatform.app.components.telegram.ui.finalizers import StripAndNavigationFinalizer


expressions_ui_registry = UIRegistry()

CATEGORY_EMOJI = '📁'
PLACE_EMOJI = '📍'
MAY_WORK_EMOJI = '⚠️'

MENU_TITLE = I18nString('telegram-ui-expressions-menu_title', 'Выражения')
MENU_DESCRIPTION = I18nString(
    'telegram-ui-expressions-desc',
    'Выражения позволяют автоматически подставлять нужные данные в тексты, которые '
    'отправляются пользователям, например в сообщения и ответы на заказы и отзывы',
)
PLACES_HINT = I18nString(
    'telegram-ui-expressions-places_hint',
    'Выберите, где используется текст, и в списке останутся только подходящие выражения',
)
PLACE_LABEL = I18nString('telegram-ui-expressions-place_label', 'Где используется')
PLACE_NOT_FOUND = I18nString(
    'telegram-ui-expressions-place_not_found', 'Это место больше не существует'
)
MAY_WORK_HINT = I18nString(
    'telegram-ui-expressions-may_work_hint',
    f'{MAY_WORK_EMOJI} отмечены выражения, которые здесь работают не всегда',
)
CATEGORY_LABEL = I18nString('telegram-ui-expressions-category_label', 'Категория')
UNCATEGORIZED_BUTTON = I18nString('telegram-ui-expressions-uncategorized_btn', 'Без категории')
SHOW_ALL_BUTTON = I18nString('telegram-ui-expressions-show_all_btn', 'Показать все')
NO_EXPRESSIONS = I18nString('telegram-ui-expressions-no_expressions', 'Здесь нет выражений')
EXPRESSION_NOT_FOUND = I18nString(
    'telegram-ui-expressions-expression_not_found', 'Это выражение больше не существует'
)
NOT_AVAILABLE_HERE = I18nString(
    'telegram-ui-expressions-not_available_here', 'Здесь это выражение не работает'
)
EXPRESSION_TITLE = I18nString('telegram-ui-expressions-expression_title', 'Выражение')
WORKS_IN = I18nString('telegram-ui-expressions-works_in', 'Работает в')
WORKS_SOMETIMES_IN = I18nString('telegram-ui-expressions-works_sometimes_in', 'Работает не всегда')
WORKS_EVERYWHERE = I18nString(
    'telegram-ui-expressions-works_everywhere', 'Работает в любом тексте'
)
MAY_WORK_HERE = I18nString(
    'telegram-ui-expressions-may_work_here', 'Здесь это выражение работает не всегда'
)
COPY_BUTTON = I18nString('telegram-ui-expressions-copy_btn', 'Копировать')
PARAMETERS = I18nString('telegram-ui-expressions-parameters', 'Параметры')

PARAMETER_KINDS = {
    'normal': I18nString(
        'telegram-ui-expressions-parameter_kind-normal', 'По порядку или по имени'
    ),
    'positional_only': I18nString(
        'telegram-ui-expressions-parameter_kind-positional_only', 'Только по порядку'
    ),
    'keyword_only': I18nString(
        'telegram-ui-expressions-parameter_kind-kw_only', 'Только по имени'
    ),
}
PARAMS_TABLE_PROPERTY = I18nString('telegram-ui-expressions-params_table-property', 'Свойство')
PARAMS_TABLE_VALUE = I18nString('telegram-ui-expressions-params_table-value', 'Значение')
PARAMS_TABLE_NAME = I18nString('telegram-ui-expressions-params_table-name', 'Имя')
PARAMS_TABLE_IS_REQUIRED = I18nString(
    'telegram-ui-expressions-params_table-is_required', 'Обязательный'
)
PARAMS_TABLE_REQUIRED = I18nString('telegram-ui-expressions-params_table-required', 'Да')
PARAMS_TABLE_NOT_REQUIRED = I18nString('telegram-ui-expressions-params_table-not_required', 'Нет')
PARAMS_TABLE_KIND = I18nString('telegram-ui-expressions-params_table-kind', 'Как передавать')
PARAMS_TABLE_DEFAULT = I18nString('telegram-ui-expressions-params_table-default', 'По умолчанию')
PARAMS_TABLE_POSSIBLE_VALUES = I18nString(
    'telegram-ui-expressions-params_table-possible_values', 'Возможные значения'
)
POSSIBLE_VALUES_TABLE_VALUE = I18nString(
    'telegram-ui-expressions-possible_values_table-value', 'Значение'
)
POSSIBLE_VALUES_TABLE_DESC = I18nString(
    'telegram-ui-expressions-possible_values_table-desc', 'Описание'
)


type _View = Literal['browse', 'all', 'uncategorized']


class ExpressionsListMenuContext(MenuContext):
    place: str | None = None
    """ID of the place to show expressions for. ``None`` shows every expression."""

    category: tuple[str, ...] = ()
    """Path of the category to open. The empty path is the top level."""

    view: _View = 'browse'
    """`browse` shows places, subcategories and the expressions of the category,
    `all` shows every expression of the category and its subcategories as a flat list,
    `uncategorized` shows expressions without a category."""


class ExpressionDocsMenuContext(MenuContext):
    place: str | None = None
    """ID of the place the expression was opened from."""

    call_key: str


def open_expressions_list(place: str | None = None, *, new_message: bool = False) -> OpenMenu:
    """Callback data that opens the expressions list, for one place or for all expressions."""
    return OpenMenu(
        menu_id=MenuIDs.expressions.expressions_list_menu,
        context=ExpressionsListMenuContext(place=place).dump(),
        new_message=new_message,
    )


def _shown_expressions(
    manager: ExpressionsManager, place_id: str | None
) -> tuple[dict[str, ExpressionEnvelope], set[str]] | None:
    """Expressions to show and the call keys of those that work only sometimes.
    ``None`` if the place does not exist."""
    if place_id is None:
        return {i: manager.get_default_registration(i) for i in manager.call_keys}, set()
    try:
        place_expressions = manager.get_place_expressions(place_id)
    except KeyError:
        return None
    return place_expressions.all, set(place_expressions.may_work)


def _category_name(node: ExpressionsCategoryNode) -> str:
    if node.info is None:
        return node.id or ''
    return node.info.name


def _info_block(emoji: str, label: str, title: str, description: str | None) -> I18nMultiString:
    block = I18nMultiString('<p>', emoji, ' <b>', label, ':</b> ', title, '</p>')
    if description:
        block += I18nMultiString('<p><i>', description, '</i></p>')
    return block


def _category_info_block(node: ExpressionsCategoryNode) -> I18nMultiString:
    chain = reversed([i for i in node.chain_to_root if not i.is_root])
    return _info_block(
        CATEGORY_EMOJI,
        CATEGORY_LABEL,
        I18nMultiString(*(_category_name(i) for i in chain), separator=' › '),
        None if node.info is None else node.info.description,
    )


def _place_info_block(place: ExpressionsPlace) -> I18nMultiString:
    return _info_block(PLACE_EMOJI, PLACE_LABEL, place.name, place.description)


def _places_text(places: Iterable[ExpressionsPlace]) -> I18nMultiString:
    return I18nMultiString(*(i.name for i in places), separator=', ')


_ByCategory = Mapping[CategoryPath | None, Mapping[str, ExpressionEnvelope]]


def _subtree(node: ExpressionsCategoryNode, by_category: _ByCategory) -> list[ExpressionEnvelope]:
    """Expressions of a category and its subcategories. For the root it is every expression."""
    result = [j for i in node.chain_to_tails for j in by_category.get(i.path, {}).values()]
    if node.is_root:
        result += by_category.get(None, {}).values()
    return result


def _by_call_key(envelopes: Iterable[ExpressionEnvelope]) -> list[ExpressionEnvelope]:
    return sorted(envelopes, key=lambda i: i.call_key)


def _open_list(
    place: str | None,
    category: CategoryPath = (),
    view: _View = 'browse',
) -> OpenMenu:
    return OpenMenu(
        menu_id=MenuIDs.expressions.expressions_list_menu,
        context=ExpressionsListMenuContext(place=place, category=category, view=view).dump(),
    )


@expressions_ui_registry.add_menu_builder(
    menu_id=MenuIDs.expressions.expressions_list_menu,
    context_type=ExpressionsListMenuContext,
)
async def build_expressions_list_menu(
    ctx: MenuBuildContext[ExpressionsListMenuContext],
    expr: Annotated[ExpressionsManager, FromContext('expressions_manager')],
) -> MenuBuildingSpec:
    menu_spec = MenuSpec(header_text=I18nMultiString('<h2>', MENU_TITLE, '</h2>'))
    place_id = ctx.context.place
    category = ctx.context.category
    view = ctx.context.view

    shown_expressions = _shown_expressions(expr, place_id)
    if shown_expressions is None:
        menu_spec.body_text = PLACE_NOT_FOUND
        return MenuBuildingSpec(menu=menu_spec, finalizer=StripAndNavigationFinalizer())
    expressions, may_work = shown_expressions
    by_category = group_by_category(expressions)

    try:
        node: ExpressionsCategoryNode | None = expr.get_category(category)
    except KeyError:
        node = None

    if place_id is not None:
        menu_spec.header_text += _place_info_block(expr.places[place_id])
    if node is not None and category:
        menu_spec.header_text += _category_info_block(node)

    chains = node.subcategory_chains(by_category) if node is not None else []
    uncategorized = _by_call_key(by_category.get(None, {}).values())
    subtree = _by_call_key(_subtree(node, by_category)) if node is not None else []
    if view == 'all':
        shown = subtree
    elif view == 'uncategorized':
        shown = uncategorized
    elif category:
        shown = _by_call_key(by_category.get(category, {}).values())
    else:
        shown = [] if chains else uncategorized

    if view == 'browse':
        if not category and place_id is None:
            menu_spec.body_text += I18nMultiString(
                '<p>', MENU_DESCRIPTION, '</p><p><i>', PLACES_HINT, '</i></p>'
            )
            for place in expr.places.values():
                count = len(expr.get_place_expressions(place.id).all)
                menu_spec.header_keyboard.append(
                    KeyboardBlockSpec.callback_button(
                        block_id=f'open_place:{place.id}',
                        text=I18nMultiString(f'{PLACE_EMOJI} ', place.name, f' ({count})'),
                        callback_data=_open_list(place.id),
                    )
                )

        for chain in chains:
            name = I18nMultiString(*(_category_name(i) for i in chain), separator=' › ')
            menu_spec.header_keyboard.append(
                KeyboardBlockSpec.callback_button(
                    block_id=f'open_category:{".".join(chain[-1].path)}',
                    text=I18nMultiString(
                        f'{CATEGORY_EMOJI} ', name, f' ({len(_subtree(chain[0], by_category))})'
                    ),
                    callback_data=_open_list(place_id, chain[-1].path),
                )
            )

        if not category and uncategorized and chains:
            menu_spec.header_keyboard.append(
                KeyboardBlockSpec.callback_button(
                    block_id='open_uncategorized',
                    text=I18nMultiString(
                        f'{CATEGORY_EMOJI} ', UNCATEGORIZED_BUTTON, f' ({len(uncategorized)})'
                    ),
                    callback_data=_open_list(place_id, view='uncategorized'),
                )
            )

        if len(subtree) > len(shown):
            menu_spec.footer_keyboard.append(
                KeyboardBlockSpec.callback_button(
                    block_id='show_all',
                    text=I18nMultiString(SHOW_ALL_BUTTON, f' ({len(subtree)})'),
                    callback_data=_open_list(place_id, category, view='all'),
                    style='success',
                )
            )

    for envelope in shown:
        maybe = envelope.call_key in may_work
        menu_spec.main_keyboard.append(
            KeyboardBlockSpec.callback_button(
                block_id=f'open_expression_docs:{envelope.call_key}',
                text=I18nMultiString(
                    f'{MAY_WORK_EMOJI} ' if maybe else '',
                    envelope.expression.docs.name,
                    f' (${envelope.call_key})',
                ),
                callback_data=OpenMenu(
                    menu_id=MenuIDs.expressions.expression_docs_menu,
                    context=ExpressionDocsMenuContext(
                        place=place_id, call_key=envelope.call_key
                    ).dump(),
                ),
            )
        )

    if any(i.call_key in may_work for i in shown):
        menu_spec.body_text += I18nMultiString('<p><i>', MAY_WORK_HINT, '</i></p>')

    if not shown and not chains:
        menu_spec.body_text += I18nMultiString('<p>', NO_EXPRESSIONS, '</p>')

    return MenuBuildingSpec(menu=menu_spec, finalizer=StripAndNavigationFinalizer())


@expressions_ui_registry.add_menu_builder(
    menu_id=MenuIDs.expressions.expression_docs_menu,
    context_type=ExpressionDocsMenuContext,
)
class ExpressionDocsMenuBuilder:
    async def __call__(
        self,
        ctx: MenuBuildContext[ExpressionDocsMenuContext],
        expr: Annotated[ExpressionsManager, FromContext('expressions_manager')],
    ) -> MenuBuildingSpec:
        call_key = ctx.context.call_key
        menu_spec = MenuSpec(
            header_text=I18nMultiString(
                '<h2>', EXPRESSION_TITLE, f' <code>${call_key}</code></h2>'
            )
        )

        shown_expressions = _shown_expressions(expr, ctx.context.place)
        envelope = shown_expressions[0].get(call_key) if shown_expressions is not None else None
        if shown_expressions is None or envelope is None:
            exists = bool(expr.get_registrations(call_key))
            menu_spec.body_text = NOT_AVAILABLE_HERE if exists else EXPRESSION_NOT_FOUND
            return MenuBuildingSpec(menu=menu_spec, finalizer=StripAndNavigationFinalizer())

        if envelope.category is not None:
            menu_spec.header_text += _category_info_block(expr.get_category(envelope.category))
        menu_spec.header_text += self.build_places_block(expr, call_key)
        if call_key in shown_expressions[1]:
            menu_spec.header_text += I18nMultiString(
                '<p>', MAY_WORK_EMOJI, ' <i>', MAY_WORK_HERE, '</i></p>'
            )

        docs = envelope.expression.docs
        menu_spec.body_text = docs.overview
        if docs.arg_docs:
            menu_spec.body_text += I18nMultiString('<hr /><h3>', PARAMETERS, '</h3>')
            for arg in docs.arg_docs.values():
                menu_spec.body_text += self.build_arg_doc(arg)

        menu_spec.footer_keyboard.append(
            KeyboardBlockSpec.copy_text_button(
                block_id='copy_call',
                text=I18nMultiString(COPY_BUTTON, f' ${call_key}'),
                copy_text=f'${call_key}',
                style='success',
            )
        )
        return MenuBuildingSpec(menu=menu_spec, finalizer=StripAndNavigationFinalizer())

    def build_places_block(self, manager: ExpressionsManager, call_key: str) -> I18nMultiString:
        """Where the expression works: "in any text", or lists of places."""
        if any(i.requirement.is_empty for i in manager.get_registrations(call_key)):
            return I18nMultiString('<p><i>', WORKS_EVERYWHERE, '</i></p>')

        works, may_work = manager.get_expression_places(call_key)
        result = I18nMultiString()
        if works:
            result += I18nMultiString('<p><b>', WORKS_IN, ':</b> ', _places_text(works), '</p>')
        if may_work:
            result += I18nMultiString(
                '<p><b>', WORKS_SOMETIMES_IN, ':</b> ', _places_text(may_work), '</p>'
            )
        return result

    def build_arg_doc(self, arg_doc: ArgDocs) -> I18nMultiString:
        rows = [
            (PARAMS_TABLE_NAME, f'<code>{arg_doc.key}</code>'),
            (
                PARAMS_TABLE_IS_REQUIRED,
                PARAMS_TABLE_NOT_REQUIRED
                if arg_doc.default is not None
                else PARAMS_TABLE_REQUIRED,
            ),
            (PARAMS_TABLE_KIND, PARAMETER_KINDS.get(arg_doc.kind, arg_doc.kind)),
        ]
        if isinstance(arg_doc.possible_values, str):
            rows.append((PARAMS_TABLE_POSSIBLE_VALUES, arg_doc.possible_values))
        if arg_doc.default is not None:
            rows.append((PARAMS_TABLE_DEFAULT, f'<code>{arg_doc.default}</code>'))

        result = I18nMultiString(
            '<details><summary>',
            arg_doc.name,
            f' (<code>{arg_doc.key}</code>)</summary><i>',
            arg_doc.overview,
            '</i>\n<table bordered striped><tr><th align="center">',
            PARAMS_TABLE_PROPERTY,
            '</th><th align="center">',
            PARAMS_TABLE_VALUE,
            '</th></tr>',
        )
        for label, value in rows:
            result += I18nMultiString('<tr><td>', label, '</td><td>', value, '</td></tr>')
        result += '</table>'

        if isinstance(arg_doc.possible_values, Mapping):
            result += I18nMultiString(
                '<hr /><h4>',
                PARAMS_TABLE_POSSIBLE_VALUES,
                '</h4><table bordered striped><tr><th align="center">',
                POSSIBLE_VALUES_TABLE_VALUE,
                '</th><th align="center">',
                POSSIBLE_VALUES_TABLE_DESC,
                '</th></tr>',
            )
            for key, desc in arg_doc.possible_values.items():
                result += I18nMultiString(
                    f'<tr><td><code>{key}</code></td><td>', desc, '</td></tr>'
                )
            result += '</table>'

        return result + '</details>'
