from __future__ import annotations


__all__ = [
    'SituationInfo',
]

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping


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
