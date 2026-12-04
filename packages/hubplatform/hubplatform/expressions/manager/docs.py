from __future__ import annotations


__all__ = [
    'ExpressionDocsEntry',
    'ExpressionsDocsManager',
    'parse_category_path',
]

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping, Iterable

from ..docs import ExpressionDocs
from ..when import When, Always
from ..traits import Trait
from .category import (
    CategoryPath,
    ExpressionsCategoryInfo,
    ExpressionsCategoryNode,
    normalize_category_path,
)


type _Requirements = frozenset[type[Trait]]


def parse_category_path(path: str | Iterable[str]) -> CategoryPath:
    """Turns ``'math.rounding'`` (or ``('math', 'rounding')``) into a category path."""
    parts = path.split('.') if isinstance(path, str) else tuple(path)
    return normalize_category_path(parts)


def _normalize_whens(when: type[When] | Iterable[type[When]]) -> tuple[type[When], ...]:
    whens = (when,) if isinstance(when, type) else tuple(when)
    if not whens:
        raise ValueError('At least one `When` must be given.')
    for i in whens:
        if not isinstance(i, type) or not issubclass(i, When) or i is When:
            raise TypeError(f'{i!r} is not a subclass of `When`.')
    return whens


@dataclass(frozen=True)
class ExpressionDocsEntry:
    """Documentation of one registration of an expression."""

    call_key: str
    requirements: _Requirements
    """Requirements of the registration. Together with ``call_key`` they identify it."""
    docs: ExpressionDocs
    whens: tuple[type[When], ...]
    """Situations in which the expression is shown."""
    category: CategoryPath | None = None


class ExpressionsDocsManager:
    """Documentation of expressions for the UI: their docs, situations (``When``) and categories.

    It does not affect evaluation. ``ExpressionsManager`` fills it when expressions are
    registered.
    """

    def __init__(self) -> None:
        self._entries: dict[str, dict[_Requirements, ExpressionDocsEntry]] = {}
        self._categories: dict[CategoryPath, ExpressionsCategoryInfo] = {}

    # ------------------------------------------------------------------ registration

    @staticmethod
    def make_entry(
        call_key: str,
        requirements: _Requirements,
        docs: ExpressionDocs,
        when: type[When] | Iterable[type[When]] = Always,
        category: str | Iterable[str] | None = None,
    ) -> ExpressionDocsEntry:
        """Validates the arguments and creates an entry without registering it."""
        return ExpressionDocsEntry(
            call_key=call_key,
            requirements=requirements,
            docs=docs,
            whens=_normalize_whens(when),
            category=None if category is None else parse_category_path(category),
        )

    def add_entry(self, entry: ExpressionDocsEntry) -> None:
        registered = self._entries.setdefault(entry.call_key, {})
        if entry.requirements in registered:
            raise ValueError(
                f'Docs of expression {entry.call_key!r} with these requirements are already '
                f'registered.'
            )
        registered[entry.requirements] = entry

    def add_category(self, path: str | Iterable[str], name: str, description: str) -> None:
        """Registers the name and description of a category, e.g. ``'math.rounding'``.

        Categories that are used but not registered still appear in the tree, under their IDs.
        """
        category_path = parse_category_path(path)
        if category_path in self._categories:
            raise ValueError(f'Category {".".join(category_path)!r} is already registered.')
        self._categories[category_path] = ExpressionsCategoryInfo(
            name=name, description=description
        )

    # ------------------------------------------------------------------ lookup

    @property
    def categories(self) -> Mapping[CategoryPath, ExpressionsCategoryInfo]:
        return MappingProxyType(self._categories)

    @property
    def call_keys(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def get_entries(self, call_key: str) -> tuple[ExpressionDocsEntry, ...]:
        """Docs of every registration of ``call_key``."""
        return tuple(self._entries.get(call_key, {}).values())

    def get_page(self, when: type[When] | str) -> dict[str, ExpressionDocsEntry]:
        """Expressions shown for a situation, by call key.

        An entry is shown if one of its whens is the situation or a situation it inherits from
        (see ``When.chain``). If several registrations of a call key are shown, the one whose
        when comes first in the chain wins, so ``FunPay``'s docs of ``$order_id`` win over
        ``Order``'s on ``FunPayOrder`` if ``FunPay`` comes first in its bases. Equally close
        entries are resolved by registration order.

        Raises ``KeyError`` for an unknown situation ID.
        """
        if isinstance(when, str):
            when_cls = When.get(when)
            if when_cls is None:
                raise KeyError(f'There is no `When` with ID {when!r}.')
            when = when_cls

        chain = when.chain()
        result: dict[str, ExpressionDocsEntry] = {}
        for call_key, entries in self._entries.items():
            best: tuple[int, ExpressionDocsEntry] | None = None
            for entry in entries.values():
                positions = [chain.index(i) for i in entry.whens if i in chain]
                if positions and (best is None or min(positions) < best[0]):
                    best = (min(positions), entry)
            if best is not None:
                result[call_key] = best[1]
        return result

    def build_category_tree(
        self, entries: Iterable[ExpressionDocsEntry]
    ) -> ExpressionsCategoryNode:
        """The category tree of ``entries``: every category they use and the registered
        categories above them. Use ``ExpressionsCategoryNode.subcategory_chains`` to skip empty
        branches when showing it."""
        used = {i.category for i in entries if i.category is not None}
        paths = sorted({path[:n] for path in used for n in range(1, len(path) + 1)})

        root = ExpressionsCategoryNode()
        for path in paths:
            curr = root
            for n, category_id in enumerate(path, 1):
                if category_id not in curr.subcategories:
                    curr._add_subcategory(
                        ExpressionsCategoryNode(category_id, self._categories.get(path[:n]))
                    )
                curr = curr.subcategories[category_id]
        return root

    # ------------------------------------------------------------------ merging

    def _merged(
        self, others: Iterable[ExpressionsDocsManager], skip_existing: bool
    ) -> tuple[
        dict[str, dict[_Requirements, ExpressionDocsEntry]],
        dict[CategoryPath, ExpressionsCategoryInfo],
    ]:
        """The state after merging ``others``, without applying it. Entries whose registration
        already exists are kept as they are (the expressions manager checks those conflicts).

        :raises RuntimeError: A category registered with a different name or description (with
            ``skip_existing=False``).
        """
        entries = {k: v.copy() for k, v in self._entries.items()}
        categories = self._categories.copy()

        for other in others:
            for call_key, registered in other._entries.items():
                own = entries.setdefault(call_key, {})
                for requirements, entry in registered.items():
                    own.setdefault(requirements, entry)

            for path, info in other._categories.items():
                if path not in categories:
                    categories[path] = info
                elif categories[path] != info and not skip_existing:
                    raise RuntimeError(f'Category {".".join(path)!r} is already registered.')

        return entries, categories

    def _apply(
        self,
        state: tuple[
            dict[str, dict[_Requirements, ExpressionDocsEntry]],
            dict[CategoryPath, ExpressionsCategoryInfo],
        ],
    ) -> None:
        self._entries, self._categories = state
