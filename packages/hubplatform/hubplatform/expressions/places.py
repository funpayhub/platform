"""Places: where texts with expressions are used, for example "review reply".

A place is a user-facing name for one or more event types that texts of the place are evaluated
with. The documentation UI shows expressions by place, and a text parameter links to its place::

    StringParameter(..., metadata={EXPRESSIONS_PLACE_KEY: 'funpay:review_reply'})
"""

from __future__ import annotations


__all__ = [
    'EXPRESSIONS_PLACE_KEY',
    'ANY_TEXT_PLACE_ID',
    'ExpressionsPlace',
    'PlaceExpressions',
]

from typing import TYPE_CHECKING
from dataclasses import field, dataclass
from collections.abc import Mapping

from eventry.asyncio import Event


if TYPE_CHECKING:
    from .manager.envelope import ExpressionEnvelope


EXPRESSIONS_PLACE_KEY = 'hubplatform.expressions.place'
"""Key in the metadata of a text parameter with the ID of the place the text is used in."""

ANY_TEXT_PLACE_ID = 'any_text'
"""ID of the built-in place of texts that are evaluated without an event."""


@dataclass(frozen=True)
class ExpressionsPlace:
    id: str
    name: str
    description: str
    event_types: tuple[type[Event], ...] = ()
    """Event types texts of this place are evaluated with. If there are several, an expression
    works in the place only if it works for every one of them. No event types means texts of the
    place are evaluated without an event."""

    def __post_init__(self) -> None:
        object.__setattr__(self, 'event_types', tuple(self.event_types))
        for event_type in self.event_types:
            if not isinstance(event_type, type) or not issubclass(event_type, Event):
                raise TypeError(
                    f'Place event types must be subclasses of eventry `Event`, not {event_type!r}.'
                )


@dataclass(frozen=True)
class PlaceExpressions:
    """Expressions of one place, computed by ``ExpressionsManager`` at freeze."""

    place: ExpressionsPlace
    works: Mapping[str, ExpressionEnvelope] = field(default_factory=dict)
    """Expressions that always work in the place, by call key."""
    may_work: Mapping[str, ExpressionEnvelope] = field(default_factory=dict)
    """Expressions that work only if optional traits are there (for example, a provider with a
    filter produced its trait), by call key."""

    @property
    def all(self) -> dict[str, ExpressionEnvelope]:
        return {**self.works, **self.may_work}
