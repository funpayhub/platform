from __future__ import annotations


__all__ = ['Trait', 'TraitsContainer']

from collections.abc import Iterator


class Trait:
    """Traits base class.

    Traits are small pieces of data that will be passed to an expression callable
    inside :class:`TraitsContainer`.
    """
    pass


class TraitsContainer:
    def __init__(self, *traits):
        self._traits = frozenset(traits)

    def __getitem__[T: Trait](self, trait_type: type[T]) -> T:
        candidates = self.get_all_candidates(trait_type)
        if not candidates:
            raise KeyError(f'There is no {trait_type.__qualname__} in the container.')
        return min(candidates, key=lambda i: type(i).__mro__.index(trait_type))

    def get_all_candidates[T: Trait](self, trait_type: type[T]) -> tuple[T, ...]:
        if not isinstance(trait_type, type) or not issubclass(trait_type, Trait):
            raise TypeError(f'{trait_type!r} is not a subclass of `Trait`.')

        return tuple(i for i in self._traits if isinstance(i, trait_type))

    @property
    def traits(self) -> frozenset[Trait]:
        return self._traits

    def __contains__(self, trait_type: type[Trait]) -> bool:
        if not isinstance(trait_type, type) or not issubclass(trait_type, Trait):
            return False

        return bool(self.get_all_candidates(trait_type))

    def __iter__(self) -> Iterator[Trait]:
        return iter(self._traits)

    def __len__(self) -> int:
        return len(self._traits)
