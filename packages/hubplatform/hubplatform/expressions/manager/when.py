"""Situations ("when") in which expressions are used, for documentation and UI only.

Situations form a directed acyclic graph: like categories, but a situation can have several
parents, one per axis (event kind, marketplace, ...)::

    registry = ExpressionsWhenRegistry()
    registry.add('order', ExpressionsWhenInfo('Заказ', '...'))
    registry.add('funpay', ExpressionsWhenInfo('FunPay', '...'))
    registry.add(
        'funpay.order', ExpressionsWhenInfo('Заказ FunPay', '...'), parents=('funpay', 'order')
    )

    graph = registry.build()
    [i.id for i in graph['funpay.order'].chain]  # ['funpay.order', 'funpay', 'order', 'always']

Expressions documented for a situation are shown for it and for every situation that has it in its
chain. Every situation descends from the root situation ``always``.

Situations never affect evaluation: what an expression can do at runtime depends only on its
required traits.
"""

from __future__ import annotations


__all__ = [
    'ALWAYS_WHEN_ID',
    'ExpressionsWhenInfo',
    'ExpressionsWhenDefinition',
    'ExpressionsWhenNode',
    'ExpressionsWhenGraph',
    'ExpressionsWhenRegistry',
    'ExpressionsWhenGraphError',
]

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping, Iterator, Sequence, Generator

from hubplatform.i18n import I18nString


ALWAYS_WHEN_ID = 'always'
"""ID of the root situation: any text, with or without an event."""


@dataclass(frozen=True)
class ExpressionsWhenInfo:
    name: str
    description: str


DEFAULT_ALWAYS_INFO = ExpressionsWhenInfo(
    name=I18nString('hubplatform.expressions.when.always:name', 'Всегда'),
    description=I18nString(
        'hubplatform.expressions.when.always:description',
        'Выражения, которые работают в любом тексте',
    ),
)


@dataclass(frozen=True)
class ExpressionsWhenDefinition:
    """A registered situation, before the graph is built."""

    id: str
    info: ExpressionsWhenInfo
    parents: tuple[str, ...]
    """IDs of the parent situations, in order. The order decides which parent's documentation
    wins when both document the same expression (see ``ExpressionsWhenNode.chain``)."""


class ExpressionsWhenGraphError(ValueError):
    """The registered situations cannot form a graph. ``problems`` lists every problem found."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__('\n'.join(['Situations are configured incorrectly:', *self.problems]))


class ExpressionsWhenNode:
    """A situation in a built graph."""

    def __init__(self, when_id: str, info: ExpressionsWhenInfo) -> None:
        self._id = when_id
        self._info = info
        self._parents: list[ExpressionsWhenNode] = []
        self._children: list[ExpressionsWhenNode] = []
        self._chain: tuple[ExpressionsWhenNode, ...] = ()

    @property
    def id(self) -> str:
        return self._id

    @property
    def info(self) -> ExpressionsWhenInfo:
        return self._info

    @property
    def parents(self) -> tuple[ExpressionsWhenNode, ...]:
        """Direct parents, in the order they were declared."""
        return tuple(self._parents)

    @property
    def children(self) -> tuple[ExpressionsWhenNode, ...]:
        """Direct children, in the order they were registered."""
        return tuple(self._children)

    @property
    def is_root(self) -> bool:
        return not self._parents

    @property
    def chain(self) -> tuple[ExpressionsWhenNode, ...]:
        """This situation and all its ancestors, most specific first, ending with ``always``.

        It is the C3 linearization of the graph, as Python computes the MRO of classes: every
        situation comes before its parents, and parents keep their declared order.
        """
        return self._chain

    def is_a(self, other: ExpressionsWhenNode) -> bool:
        """``True`` if ``other`` is this situation or one of its ancestors."""
        return other in self._chain

    @property
    def descendants(self) -> Generator[ExpressionsWhenNode, None, None]:
        """Every situation below this one, each once, without this one."""
        seen: set[str] = set()
        stack = list(reversed(self._children))
        while stack:
            node = stack.pop()
            if node._id in seen:
                continue
            seen.add(node._id)
            yield node
            stack.extend(reversed(node._children))

    def __repr__(self) -> str:
        return f'<ExpressionsWhenNode {self._id!r}>'


class ExpressionsWhenGraph(Mapping[str, ExpressionsWhenNode]):
    """Built situations by ID, in registration order, starting with ``always``."""

    def __init__(self, nodes: Mapping[str, ExpressionsWhenNode]) -> None:
        self._nodes = MappingProxyType(dict(nodes))

    @property
    def root(self) -> ExpressionsWhenNode:
        return self._nodes[ALWAYS_WHEN_ID]

    def __getitem__(self, when_id: str) -> ExpressionsWhenNode:
        return self._nodes[when_id]

    def __iter__(self) -> Iterator[str]:
        return iter(self._nodes)

    def __len__(self) -> int:
        return len(self._nodes)


class ExpressionsWhenRegistry:
    """Collects situations and builds their graph.

    Situations can be registered in any order, even before their parents; the graph is built
    and checked by ``build()``.
    """

    def __init__(self, always_info: ExpressionsWhenInfo = DEFAULT_ALWAYS_INFO) -> None:
        self._definitions: dict[str, ExpressionsWhenDefinition] = {
            ALWAYS_WHEN_ID: ExpressionsWhenDefinition(ALWAYS_WHEN_ID, always_info, ()),
        }

    @property
    def definitions(self) -> Mapping[str, ExpressionsWhenDefinition]:
        return MappingProxyType(self._definitions)

    def add(
        self,
        when_id: str,
        info: ExpressionsWhenInfo,
        parents: Sequence[str] = (ALWAYS_WHEN_ID,),
    ) -> None:
        """Registers a situation.

        :param parents: IDs of the parent situations. Defaults to ``always``. They do not have to
            be registered yet.
        """
        if not isinstance(when_id, str) or not when_id:
            raise ValueError('Situation ID must be a non-empty string.')
        if when_id in self._definitions:
            raise ValueError(f'Situation {when_id!r} is already registered.')
        if not isinstance(info, ExpressionsWhenInfo):
            raise TypeError(f'`info` must be an `ExpressionsWhenInfo`, not {type(info)!r}.')

        parents = tuple(parents)
        if not parents:
            raise ValueError(f'Situation {when_id!r} must have at least one parent.')
        if len(set(parents)) != len(parents):
            raise ValueError(f'Situation {when_id!r} lists a parent more than once.')
        if when_id in parents:
            raise ValueError(f'Situation {when_id!r} cannot be its own parent.')

        self._definitions[when_id] = ExpressionsWhenDefinition(when_id, info, parents)

    def build(self) -> ExpressionsWhenGraph:
        """Builds the graph of the registered situations.

        :raises ExpressionsWhenGraphError: With every problem found: an unknown parent, a cycle,
            or parents in an order that cannot be linearized.
        """
        problems: list[str] = []
        for definition in self._definitions.values():
            for parent in definition.parents:
                if parent not in self._definitions:
                    problems.append(
                        f'Situation {definition.id!r} has an unknown parent {parent!r}.'
                    )
        if problems:
            raise ExpressionsWhenGraphError(problems)

        problems.extend(self._find_cycles())
        if problems:
            raise ExpressionsWhenGraphError(problems)

        nodes = {i.id: ExpressionsWhenNode(i.id, i.info) for i in self._definitions.values()}
        for definition in self._definitions.values():
            node = nodes[definition.id]
            for parent_id in definition.parents:
                parent_node = nodes[parent_id]
                node._parents.append(parent_node)
                parent_node._children.append(node)

        chains: dict[str, tuple[ExpressionsWhenNode, ...]] = {}
        for node in nodes.values():
            try:
                node._chain = self._linearize(node, chains)
            except ExpressionsWhenGraphError as error:
                problems.extend(i for i in error.problems if i not in problems)
        if problems:
            raise ExpressionsWhenGraphError(problems)

        return ExpressionsWhenGraph(nodes)

    def _find_cycles(self) -> list[str]:
        """Finds cycles with a depth-first search over parent links."""
        problems: list[str] = []
        state: dict[str, int] = {}  # 1: being visited, 2: done
        path: list[str] = []

        def visit(when_id: str) -> None:
            state[when_id] = 1
            path.append(when_id)
            for parent in self._definitions[when_id].parents:
                if state.get(parent) == 1:
                    cycle = [*path[path.index(parent) :], parent]
                    problems.append(f'Situations form a cycle: {" -> ".join(cycle)}.')
                elif parent not in state:
                    visit(parent)
            path.pop()
            state[when_id] = 2

        for when_id in self._definitions:
            if when_id not in state:
                visit(when_id)
        return problems

    @staticmethod
    def _linearize(
        node: ExpressionsWhenNode,
        chains: dict[str, tuple[ExpressionsWhenNode, ...]],
    ) -> tuple[ExpressionsWhenNode, ...]:
        """C3 linearization of ``node``, memoized in ``chains``."""
        if node.id in chains:
            return chains[node.id]

        sequences = [list(ExpressionsWhenRegistry._linearize(i, chains)) for i in node._parents]
        sequences.append(list(node._parents))
        result = [node]

        while any(sequences):
            sequences = [i for i in sequences if i]
            for sequence in sequences:
                head = sequence[0]
                if not any(head in other[1:] for other in sequences):
                    break
            else:
                parents = ', '.join(repr(i.id) for i in node._parents)
                raise ExpressionsWhenGraphError(
                    [
                        f'Situation {node.id!r} has parents ({parents}) in an order that '
                        f'conflicts with the order of their own parents.'
                    ]
                )
            result.append(head)
            for sequence in sequences:
                if sequence[0] is head:
                    del sequence[0]

        chains[node.id] = tuple(result)
        return chains[node.id]
