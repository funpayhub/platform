from __future__ import annotations


__all__ = ['Trait', 'TraitsContainer']


class Trait:
    pass


class TraitsContainer:
    def __init__(self, *traits):
        self._traits = frozenset(traits)

    def __getitem__[T: Trait](self, val: type[T]) -> T:
        ...

    def get_all_candidates[T: Trait](self, trait_type: type[T]) -> tuple[T, ...]:
        pass

    @property
    def traits(self) -> frozenset[Trait]:
        return self._traits