from __future__ import annotations


__all__ = [
    'Trait',
    'TraitsContainer',
    'TraitsView',
]

from typing import Any, ClassVar
from collections.abc import Iterable, Iterator

from pydantic import BaseModel

from .exceptions import UndeclaredTraitError


class Trait(BaseModel):
    """A small piece of data that a text is evaluated with: an order, a message, a user, ...

    Every subclass has a name and a description::

        class OrderTrait(Trait, name='Заказ', description='...'):
            order_id: str

    A trait inherits from another trait only for a real "is a" relationship: a FunPay order
    is an order, so ``FunPayOrderTrait(OrderTrait)``. A trait never inherits from another one
    just to share fields; data about another entity (for example, the user who made the order)
    is a separate trait.
    """

    name: ClassVar[str]
    description: ClassVar[str]

    def __init_subclass__(
        cls, name: str | None = None, description: str | None = None, **kwargs: Any
    ) -> None:
        super().__init_subclass__(**kwargs)
        if name is None:
            raise ValueError(f'Trait name is not specified for {cls.__qualname__}.')
        if description is None:
            raise ValueError(f'Trait description is not specified for {cls.__qualname__}.')

        cls.name = name
        cls.description = description


def _check_trait_type(trait_type: object) -> None:
    if not isinstance(trait_type, type) or not issubclass(trait_type, Trait):
        raise TypeError(f'{trait_type!r} is not a subclass of `Trait`.')


class TraitsContainer:
    """The traits a text is evaluated with.

    - ``container[T]`` returns the trait of type ``T``. If there is none, it returns the closest
      subclass of ``T``: the trait whose type has ``T`` nearest in its MRO. If several traits are
      equally close, the first one wins. Raises ``KeyError`` if there is no trait of type ``T`` or
      of its subclasses.
    - ``container.get(T)`` returns every trait of type ``T`` or of its subclasses, in order.
    """

    __slots__ = ('_traits',)

    def __init__(self, *traits: Trait) -> None:
        for trait in traits:
            if not isinstance(trait, Trait):
                raise TypeError(f'A trait must be an instance of `Trait`, not {trait!r}.')
        self._traits: tuple[Trait, ...] = traits

    @property
    def traits(self) -> tuple[Trait, ...]:
        """Every trait in the container, in order."""
        return self._traits

    @property
    def shape(self) -> frozenset[type[Trait]]:
        """Types of the traits in the container. Expressions are resolved by the shape."""
        return frozenset(type(i) for i in self._traits)

    def _check_access(self, trait_type: type[Trait]) -> None:
        _check_trait_type(trait_type)

    def __getitem__[T: Trait](self, trait_type: type[T]) -> T:
        candidates = self.get(trait_type)
        if not candidates:
            raise KeyError(f'There is no {trait_type.__qualname__} in the container.')
        return min(candidates, key=lambda i: type(i).__mro__.index(trait_type))

    def get[T: Trait](self, trait_type: type[T]) -> tuple[T, ...]:
        """Every trait of type ``trait_type`` or of its subclasses, in order."""
        self._check_access(trait_type)
        return tuple(i for i in self._traits if isinstance(i, trait_type))

    def __contains__(self, trait_type: object) -> bool:
        if not isinstance(trait_type, type) or not issubclass(trait_type, Trait):
            return False
        try:
            return bool(self.get(trait_type))
        except UndeclaredTraitError:
            return False

    def __iter__(self) -> Iterator[Trait]:
        return iter(self._traits)

    def __len__(self) -> int:
        return len(self._traits)

    def view(self, declared: Iterable[type[Trait]]) -> TraitsView:
        """A view of this container that answers only for ``declared`` trait types."""
        return TraitsView(self, declared)

    def __repr__(self) -> str:
        return f'{type(self).__name__}({", ".join(map(repr, self._traits))})'


class TraitsView(TraitsContainer):
    """A container that answers only for the trait types an expression or a provider declared.

    It holds the traits of the original container that are instances of a declared type. Asking
    for a type ``T`` is allowed if a declared type is ``T`` or a subclass of ``T``; asking for any
    other type raises ``UndeclaredTraitError``. So code cannot depend on a trait it did not
    declare, and the documentation UI can tell where it works.
    """

    __slots__ = ('_declared',)

    def __init__(self, container: TraitsContainer, declared: Iterable[type[Trait]]) -> None:
        self._declared = tuple(declared)
        for trait_type in self._declared:
            _check_trait_type(trait_type)
        super().__init__(*(i for i in container.traits if isinstance(i, self._declared)))

    @property
    def declared(self) -> tuple[type[Trait], ...]:
        return self._declared

    def _check_access(self, trait_type: type[Trait]) -> None:
        super()._check_access(trait_type)
        if not any(issubclass(i, trait_type) for i in self._declared):
            raise UndeclaredTraitError(trait_type, self._declared)
