"""Traits shared by every marketplace. Marketplace components produce them with trait providers
and may subclass them when a marketplace has more data (a FunPay order is an order)."""

from __future__ import annotations


__all__ = [
    'InitiatorTrait',
    'OrderTrait',
    'ReviewTrait',
    'MessageTrait',
]

from dataclasses import dataclass

from hubplatform.expressions.traits import Trait


@dataclass(frozen=True, eq=False)
class InitiatorTrait(Trait):
    """The user who did something: wrote a message, made an order, left a review."""

    initiator_id: str
    initiator_username: str


@dataclass(frozen=True, eq=False)
class OrderTrait(Trait):
    """An order on any marketplace."""

    order_id: str
    order_name: str
    order_amount: int


@dataclass(frozen=True, eq=False)
class ReviewTrait(Trait):
    """A review on any marketplace. The order it is about is a separate ``OrderTrait``."""

    review_rating: int
    review_text: str


@dataclass(frozen=True, eq=False)
class MessageTrait(Trait):
    """A message on any marketplace."""

    message_id: str
    message_text: str
