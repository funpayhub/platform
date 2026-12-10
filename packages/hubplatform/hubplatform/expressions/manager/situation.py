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


class SituationsGraph:
    def __init__(self) -> None:
        self._root_node = SituationNode(situation_id='hubplatform.always', info=SituationInfo(
            name='Всегда', description='Выражения, которые доступны в любой момент.'
        ))

        self._nodes: dict[str, SituationNode] = {}

    def create_situation(
        self,
        situation_id: str,
        info: SituationInfo,
        parents: tuple[str, ...] = (),
    ) -> SituationNode:
        if situation_id in self._nodes:
            raise RuntimeError(f'Situation {situation_id!r} already exists.')

        if situation_id in parents:
            raise ValueError(f'Situation cannot be more specific situation of itself.')

        for i in parents:
            if i not in self._nodes:
                self._nodes[i] = SituationNode(situation_id=i)

        self._nodes[situation_id] = SituationNode(situation_id=situation_id, info=info)
        return self._nodes[situation_id]

    def define_situation(
        self,
        situation_id: str,
        info: SituationInfo | None = None,
        parents: tuple[str, ...] = (),
    ) -> None:
        if situation_id in self._nodes and self._nodes[situation_id].defined:
            raise RuntimeError(f'Situation {situation_id!r} already defined.')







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
