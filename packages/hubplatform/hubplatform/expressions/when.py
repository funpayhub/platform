"""Situations in which expressions are used, for documentation and UI only.

A ``When`` is a label: an ID, a name and a description. Situations form a graph by inheritance,
and a situation can have several parents, one per axis::

    class Order(Always):
        id = 'order'
        name = 'Заказ'
        desc = '...'


    class FunPay(Always):
        id = 'funpay'
        name = 'FunPay'
        desc = '...'


    class FunPayOrder(Order, FunPay):
        id = 'funpay.order'
        name = 'Заказ FunPay'
        desc = '...'

Expressions documented for ``Order`` are shown for every order situation, expressions documented
for ``FunPay`` for every FunPay situation, and ``FunPayOrder`` shows both. ``Always`` is shown
everywhere.

Whens never affect evaluation: what an expression can do at runtime depends only on its required
traits. Keeping the two consistent is the job of whoever registers the expression.
"""

from __future__ import annotations


__all__ = [
    'EXPRESSIONS_WHEN',
    'When',
    'Always',
]

from typing import Any, ClassVar
from types import MappingProxyType
from collections.abc import Mapping

from hubplatform.i18n import I18nString


EXPRESSIONS_WHEN = 'hubplatform.expressions.when'
"""Key in the metadata of a text parameter with the ID of the situation its text is used in.
The parameter's input menu then has a button that opens the expressions of that situation."""


class When:
    """Base class of all situations. Subclass ``Always`` (or one of its subclasses), not this."""

    id: ClassVar[str]
    name: ClassVar[str]
    desc: ClassVar[str]

    _registry: ClassVar[dict[str, type[When]]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for attr in ('id', 'name', 'desc'):
            if not isinstance(cls.__dict__.get(attr), str):
                raise TypeError(f'{cls.__qualname__} must define `{attr}` as a string.')

        if not cls.id:
            raise ValueError(f'{cls.__qualname__}.id must not be empty.')
        if cls.id in When._registry:
            other = When._registry[cls.id]
            raise ValueError(
                f'When ID {cls.id!r} of {cls.__module__}.{cls.__qualname__} is already used by '
                f'{other.__module__}.{other.__qualname__}.'
            )
        When._registry[cls.id] = cls

    @staticmethod
    def get(when_id: str) -> type[When] | None:
        """Returns the situation with the ID, ``None`` if there is none."""
        return When._registry.get(when_id)

    @staticmethod
    def all() -> Mapping[str, type[When]]:
        """Every situation by ID, in the order they were defined."""
        return MappingProxyType(When._registry)

    @classmethod
    def chain(cls) -> tuple[type[When], ...]:
        """This situation and every situation it inherits from, most specific first (its MRO),
        ending with ``Always``. Documentation for any of them is shown for this situation."""
        chain = [i for i in cls.__mro__ if isinstance(i, type) and issubclass(i, When)]
        chain = [i for i in chain if i is not When]
        if Always not in chain:
            chain.append(Always)
        return tuple(chain)

    @classmethod
    def children(cls) -> tuple[type[When], ...]:
        """Registered situations that inherit from this one directly."""
        return tuple(i for i in When._registry.values() if cls in i.__bases__)


class Always(When):
    """Any text, with or without an event. Documentation for it is shown everywhere."""

    id = 'always'
    name = I18nString('hubplatform.expressions.when.always:name', 'Всегда')
    desc = I18nString(
        'hubplatform.expressions.when.always:desc', 'Выражения, которые работают в любом тексте'
    )
