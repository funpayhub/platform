from __future__ import annotations

from dataclasses import field, dataclass
from collections.abc import Set

from hubplatform.expressions.definition import ExpressionDefinition

from .category import CategoryPath


@dataclass(frozen=True)
class ExpressionEnvelope:
    expression: ExpressionDefinition
    call_key: str
    category: CategoryPath | None = None
    tags: Set[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        object.__setattr__(self, 'tags', frozenset(self.tags))
