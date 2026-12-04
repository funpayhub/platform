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
from hubplatform.expressions.when import When, Always
from hubplatform.expressions.manager import ExpressionsManager, ExpressionDocsEntry
from hubplatform.expressions.manager.category import CategoryPath, ExpressionsCategoryNode
from hubplatform.app.components.telegram.menu_ids import MenuIDs
from hubplatform.app.components.telegram.ui.callbacks import OpenMenu
from hubplatform.app.components.telegram.ui.finalizers import StripAndNavigationFinalizer


expressions_ui_registry = UIRegistry()

CATEGORY_EMOJI = '📁'
WHEN_EMOJI = '🕑'

MENU_TITLE = I18nString('telegram-ui-expressions-menu_title', 'Выражения')
MENU_DESCRIPTION = I18nString(
    'telegram-ui-expressions-desc',
    'Выражения позволяют автоматически подставлять нужные данные в тексты, которые '
    'отправляются пользователям, например в сообщения и ответы на заказы и отзывы',
)
WHENS_HINT = I18nString(
    'telegram-ui-expressions-whens_hint',
    'Выберите, когда используется текст, и в списке появятся выражения для этого случая',
)
WHEN_LABEL = I18nString('telegram-ui-expressions-when_label', 'Когда')
WHEN_NOT_FOUND = I18nString(
    'telegram-ui-expressions-when_not_found', 'Этот случай больше не существует'
)
CATEGORY_LABEL = I18nString('telegram-ui-expressions-category_label', 'Категория')
UNCATEGORIZED_BUTTON = I18nString('telegram-ui-expressions-uncategorized_btn', 'Без категории')
SHOW_ALL_BUTTON = I18nString('telegram-ui-expressions-show_all_btn', 'Показать все')
NO_EXPRESSIONS = I18nString('telegram-ui-expressions-no_expressions', 'Здесь нет выражений')
EXPRESSION_NOT_FOUND = I18nString(
    'telegram-ui-expressions-expression_not_found', 'Это выражение больше не существует'
)
NOT_AVAILABLE_HERE = I18nString(
    'telegram-ui-expressions-not_available_here', 'Здесь это выражение не используется'
)
EXPRESSION_TITLE = I18nString('telegram-ui-expressions-expression_title', 'Выражение')
SHOWN_FOR = I18nString('telegram-ui-expressions-shown_for', 'Используется')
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
type _ByCategory = Mapping[CategoryPath | None, Mapping[str, ExpressionDocsEntry]]


class ExpressionsListMenuContext(MenuContext):
    when: str = Always.id
    """ID of the situation (``When``) to show expressions for."""

    category: tuple[str, ...] = ()
    """Path of the category to open. The empty path is the top level."""

    view: _View = 'browse'
    """`browse` shows child situations, subcategories and the expressions of the category,
    `all` shows every expression of the category and its subcategories as a flat list,
    `uncategorized` shows expressions without a category."""


class ExpressionDocsMenuContext(MenuContext):
    when: str = Always.id
    """ID of the situation the expression was opened from."""

    call_key: str


def open_expressions_list(when_id: str = Always.id, *, new_message: bool = False) -> OpenMenu:
    """Callback data that opens the expressions of a situation."""
    return OpenMenu(
        menu_id=MenuIDs.expressions.expressions_list_menu,
        context=ExpressionsListMenuContext(when=when_id).dump(),
        new_message=new_message,
    )


def _open_list(when_id: str, category: CategoryPath = (), view: _View = 'browse') -> OpenMenu:
    return OpenMenu(
        menu_id=MenuIDs.expressions.expressions_list_menu,
        context=ExpressionsListMenuContext(when=when_id, category=category, view=view).dump(),
    )


def _group_by_category(
    page: Mapping[str, ExpressionDocsEntry],
) -> dict[CategoryPath | None, dict[str, ExpressionDocsEntry]]:
    result: dict[CategoryPath | None, dict[str, ExpressionDocsEntry]] = {}
    for call_key, entry in page.items():
        result.setdefault(entry.category, {})[call_key] = entry
    return result


def _find_category(
    root: ExpressionsCategoryNode, path: CategoryPath
) -> ExpressionsCategoryNode | None:
    node = root
    for category_id in path:
        subcategories = node.subcategories
        if category_id not in subcategories:
            return None
        node = subcategories[category_id]
    return node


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


def _subtree(node: ExpressionsCategoryNode, by_category: _ByCategory) -> list[ExpressionDocsEntry]:
    """Expressions of a category and its subcategories. For the root it is every expression."""
    result = [j for i in node.chain_to_tails for j in by_category.get(i.path, {}).values()]
    if node.is_root:
        result += by_category.get(None, {}).values()
    return result


def _by_call_key(entries: Iterable[ExpressionDocsEntry]) -> list[ExpressionDocsEntry]:
    return sorted(entries, key=lambda i: i.call_key)


def _added(
    child: Mapping[str, ExpressionDocsEntry], page: Mapping[str, ExpressionDocsEntry]
) -> int:
    """How many expressions a child situation shows that its parent does not show, or shows
    with other docs."""
    return sum(1 for k, v in child.items() if page.get(k) is not v)


@expressions_ui_registry.add_menu_builder(
    menu_id=MenuIDs.expressions.expressions_list_menu,
    context_type=ExpressionsListMenuContext,
)
async def build_expressions_list_menu(
    ctx: MenuBuildContext[ExpressionsListMenuContext],
    expr: Annotated[ExpressionsManager, FromContext('expressions_manager')],
) -> MenuBuildingSpec:
    menu_spec = MenuSpec(header_text=I18nMultiString('<h2>', MENU_TITLE, '</h2>'))

    when = When.get(ctx.context.when)
    if when is None:
        menu_spec.body_text = WHEN_NOT_FOUND
        return MenuBuildingSpec(menu=menu_spec, finalizer=StripAndNavigationFinalizer())

    category = ctx.context.category
    view = ctx.context.view
    page = expr.docs.get_page(when)
    by_category = _group_by_category(page)
    tree = expr.docs.build_category_tree(page.values())
    node = _find_category(tree, category)

    menu_spec.header_text += _info_block(WHEN_EMOJI, WHEN_LABEL, when.name, when.desc)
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
        if not category:
            children = when.children()
            if when is Always:
                menu_spec.body_text += I18nMultiString('<p>', MENU_DESCRIPTION, '</p>')
            if children:
                menu_spec.body_text += I18nMultiString('<p><i>', WHENS_HINT, '</i></p>')
            for child in children:
                added = _added(expr.docs.get_page(child), page)
                menu_spec.header_keyboard.append(
                    KeyboardBlockSpec.callback_button(
                        block_id=f'open_when:{child.id}',
                        text=I18nMultiString(
                            f'{WHEN_EMOJI} ', child.name, f' (+{added})' if added else ''
                        ),
                        callback_data=_open_list(child.id),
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
                    callback_data=_open_list(when.id, chain[-1].path),
                )
            )

        if not category and uncategorized and chains:
            menu_spec.header_keyboard.append(
                KeyboardBlockSpec.callback_button(
                    block_id='open_uncategorized',
                    text=I18nMultiString(
                        f'{CATEGORY_EMOJI} ', UNCATEGORIZED_BUTTON, f' ({len(uncategorized)})'
                    ),
                    callback_data=_open_list(when.id, view='uncategorized'),
                )
            )

        if len(subtree) > len(shown):
            menu_spec.footer_keyboard.append(
                KeyboardBlockSpec.callback_button(
                    block_id='show_all',
                    text=I18nMultiString(SHOW_ALL_BUTTON, f' ({len(subtree)})'),
                    callback_data=_open_list(when.id, category, view='all'),
                    style='success',
                )
            )

    for entry in shown:
        menu_spec.main_keyboard.append(
            KeyboardBlockSpec.callback_button(
                block_id=f'open_expression_docs:{entry.call_key}',
                text=I18nMultiString(entry.docs.name, f' (${entry.call_key})'),
                callback_data=OpenMenu(
                    menu_id=MenuIDs.expressions.expression_docs_menu,
                    context=ExpressionDocsMenuContext(
                        when=when.id, call_key=entry.call_key
                    ).dump(),
                ),
            )
        )

    if not shown and not chains and not menu_spec.header_keyboard:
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

        when = When.get(ctx.context.when)
        entry = expr.docs.get_page(when).get(call_key) if when is not None else None
        if entry is None:
            exists = bool(expr.docs.get_entries(call_key))
            menu_spec.body_text = NOT_AVAILABLE_HERE if exists else EXPRESSION_NOT_FOUND
            return MenuBuildingSpec(menu=menu_spec, finalizer=StripAndNavigationFinalizer())

        if entry.category is not None:
            tree = expr.docs.build_category_tree([entry])
            node = _find_category(tree, entry.category)
            if node is not None:
                menu_spec.header_text += _category_info_block(node)
        menu_spec.header_text += I18nMultiString(
            '<p><i>',
            SHOWN_FOR,
            ': ',
            I18nMultiString(*(i.name for i in entry.whens), separator=', '),
            '</i></p>',
        )

        docs = entry.docs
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
