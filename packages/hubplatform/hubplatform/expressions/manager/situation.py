from __future__ import annotations


__all__ = [
    'SituationInfo',
]

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping
from typing import Sequence


@dataclass(frozen=True)
class SituationInfo:
    name: str
    description: str


class SituationNode:
    def __init__(
        self,
        id: str,
        info: SituationInfo,
    ) -> None:
        self._id = id
        self._info = info
        self._parents: dict[str, SituationNode] = {}
        self._children: dict[str, SituationNode] = {}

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


class SituationsGraph:
    def __init__(self) -> None:
        self._root_node = SituationNode(
            id='hubplatform.always',
            info=SituationInfo(
                name='Всегда', description='Выражения, которые доступны в любой момент.'
            ),
        )

        self._nodes: dict[str, SituationNode] = {}

    def create_node(
        self,
        node_id: str,
        info: SituationInfo | None = None,
        parents: tuple[str, ...] = (),
    ) -> SituationNode: ...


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
