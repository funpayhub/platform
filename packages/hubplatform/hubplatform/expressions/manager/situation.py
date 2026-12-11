from __future__ import annotations


__all__ = [
    'SituationInfo',
    'SituationNode',
    'SituationsGraph',
    'default_situation_info',
]

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping, Generator
from typing import Sequence


@dataclass(frozen=True)
class SituationInfo:
    name: str
    description: str



def default_situation_info(situation_id: str) -> SituationInfo:
    return SituationInfo(
        name=situation_id,
        description='',
    )


class SituationNode:
    def __init__(
        self,
        situation_id: str,
        info: SituationInfo | None = None,
    ) -> None:
        self._id = situation_id
        self._info = info if info is not None else default_situation_info(situation_id)
        self._parents: dict[str, SituationNode] = {}
        self._children: dict[str, SituationNode] = {}
        self._defined = info is not None
        self._linearization: tuple[SituationNode, ...] = (self, )

    @property
    def id(self) -> str:
        return self._id

    @property
    def info(self) -> SituationInfo:
        return self._info

    @property
    def parents(self) -> Mapping[str, SituationNode]:
        return MappingProxyType(self._parents)

    @property
    def children(self) -> Mapping[str, SituationNode]:
        return MappingProxyType(self._children)

    @property
    def defined(self) -> bool:
        return self._defined

    @property
    def descendants(self) -> Generator[SituationNode, None, None]:
        seen: set[str] = set()

        def walk(node: SituationNode) -> Generator[SituationNode, None, None]:
            for child in node._children.values():
                if child.id in seen:
                    continue
                seen.add(child.id)
                yield child
                yield from walk(child)

        yield from walk(self)

    @property
    def ancestors(self) -> Generator[SituationNode, None, None]:
        seen: set[str] = set()
        queue = list(self._parents.values())
        while queue:
            node = queue.pop(0)
            if node.id in seen:
                continue
            seen.add(node.id)
            yield node
            queue.extend(node._parents.values())

    @property
    def complete(self) -> bool:
        return self._defined and all(i._defined for i in self.ancestors)

    def _linearize(self) -> tuple[SituationNode, ...]:
        self._linearization = linearize_node(self)
        return self._linearization

    def _linearize_all(self) -> None:
        new: dict[SituationNode, tuple[SituationNode, ...]] = {}
        for i in (self, *self.descendants):
            try:
                new[i] = linearize_node(i)
            except TypeError:
                if i.complete:
                    raise
                new[i] = _provisional_linearization(i)

        for node, linearization in new.items():
            node._linearization = linearization

    @property
    def linearization(self) -> tuple[SituationNode, ...]:
        return self._linearization

    def attach_situation(self, situation_node: SituationNode) -> SituationNode:
        if situation_node is self or any(i is self for i in situation_node.descendants):
            raise RuntimeError(
                f'Situation {situation_node.id!r} cannot be added to itself or to one of '
                f'its descendants.'
            )

        if situation_node.id in self._children:
            raise RuntimeError(f'Situation {situation_node.id!r} already exists.')

        if self.id in situation_node.parents:
            raise RuntimeError(
                f'Situation {situation_node.id!r} already has a parent with id {self.id!r}.'
            )

        situation_node._parents[self.id] = self
        try:
            situation_node._linearize_all()
        except Exception as e:
            del situation_node._parents[self.id]
            raise e

        self._children[situation_node.id] = situation_node
        return situation_node


class SituationsGraph:
    def __init__(self) -> None:
        self._root_node = SituationNode(situation_id='hubplatform.always', info=SituationInfo(
            name='Всегда', description='Выражения, которые доступны в любой момент.'
        ))

        self._nodes: dict[str, SituationNode] = {self._root_node.id: self._root_node}

    def define_situation(
        self,
        situation_id: str,
        info: SituationInfo,
        parents: tuple[str, ...] = (),
    ) -> SituationNode:
        if not isinstance(info, SituationInfo):
            raise TypeError(
                f'Situation info must be an instance of `SituationInfo`, not {type(info)}.'
            )

        node = self._nodes.get(situation_id)
        if node is not None and node.defined:
            raise RuntimeError(f'Situation {situation_id!r} is already defined.')

        parents = parents or (self._root_node.id,)
        if len(set(parents)) != len(parents):
            raise ValueError(f'Situation {situation_id!r} lists a parent more than once.')
        if situation_id in parents:
            raise ValueError(f'Situation {situation_id!r} cannot be its own parent.')

        if node is not None:
            descendants = {i.id for i in node.descendants}
            for parent_id in parents:
                if parent_id in descendants:
                    raise RuntimeError(
                        f'Situation {situation_id!r} cannot be a child of its own '
                        f'descendant {parent_id!r}.'
                    )

        created = node is None
        if node is None:
            node = SituationNode(situation_id=situation_id)
        missing = [i for i in parents if i not in self._nodes]


        old_parents = dict(node._parents)
        touched = {
            self._root_node,
            *old_parents.values(),
            *(self._nodes[i] for i in parents if i in self._nodes),
        }
        old_children = {i: dict(i._children) for i in touched}

        self._nodes[situation_id] = node
        for parent_id in missing:
            self._create_placeholder(parent_id)

        for parent in old_parents.values():
            del parent._children[node.id]
        node._parents = {i: self._nodes[i] for i in parents}
        for parent in node._parents.values():
            parent._children[node.id] = node

        old_info = node._info
        node._info = info
        node._defined = True

        try:
            node._linearize_all()
        except Exception:
            for parent_id in missing:
                del self._nodes[parent_id]
            if created:
                del self._nodes[situation_id]
            node._info = old_info
            node._defined = False
            node._parents = old_parents
            for parent, children in old_children.items():
                parent._children = children
            raise

        return node

    def _create_placeholder(self, situation_id: str) -> SituationNode:
        node = SituationNode(situation_id=situation_id)
        node._parents[self._root_node.id] = self._root_node
        self._root_node._children[situation_id] = node
        node._linearize()
        self._nodes[situation_id] = node
        return node


def _provisional_linearization(node: SituationNode) -> tuple[SituationNode, ...]:
    """Order of a situation whose C3 linearization fails while some of its ancestors are
    undefined: the node, then its ancestors closest first, with parentless ones (the root) last.
    Only used until the situation is complete."""
    ancestors = list(node.ancestors)
    return (
        node,
        *(i for i in ancestors if i._parents),
        *(i for i in ancestors if not i._parents),
    )


# C3 algorithm implementation
def linearize_node(node: SituationNode) -> tuple[SituationNode, ...]:
    try:
        return (node, ) + merge_nodes(
            *(linearize_node(i) for i in node.parents.values()),
            tuple(node.parents.values())
        )
    except TypeError:
        raise TypeError(
            f'Cannot linearize node {node.id} with parents {", ".join(node.parents.keys())}'
        )


def merge_nodes(*nodes: Sequence[SituationNode]) -> tuple[SituationNode, ...]:
    lists = [list(l) for l in nodes]
    result = []

    while True:

        processed = False
        for l in lists:
            if not l:
                continue
            processed = True

            head = l[0]
            if not any(head in other[1:] for other in lists if other):
                break
        else:
            if not processed:
                break
            raise TypeError

        result.append(head)
        for l in lists:
            if l and l[0] is head:
                del l[0]

    return tuple(result)
