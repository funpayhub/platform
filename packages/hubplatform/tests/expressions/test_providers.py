from __future__ import annotations

from typing import Any

import pytest
from eventry.asyncio import Event
from hubplatform.expressions.docs import ExpressionDocs
from hubplatform.expressions.places import ExpressionsPlace
from hubplatform.expressions.traits import Trait, TraitsView, TraitsContainer
from hubplatform.expressions.manager import ExpressionsManager
from hubplatform.expressions.providers import TraitsRouter, static_shapes
from hubplatform.expressions.definition import expression
from hubplatform.expressions.exceptions import ExpressionsConfigurationError


DOCS = ExpressionDocs(name='test', overview='test')


class MarketplaceEvent(Event, event_name='test:marketplace'):
    pass


class OrderEvent(MarketplaceEvent, event_name='test:order'):
    def __init__(self, order_id: str = '1', buyer: str = 'bob', stars: bool = False) -> None:
        super().__init__()
        self.order_id = order_id
        self.buyer = buyer
        self.stars = stars


class ReviewEvent(MarketplaceEvent, event_name='test:review'):
    pass


class OrderTrait(Trait, name='order', description='order'):
    order_id: str


class StarsOrderTrait(OrderTrait, name='stars order', description='stars order'):
    pass


class InitiatorTrait(Trait, name='initiator', description='initiator'):
    username: str


class LoyaltyTrait(Trait, name='loyalty', description='loyalty'):
    points: int


class AccountTrait(Trait, name='account', description='account'):
    pass


class ReviewTrait(Trait, name='review', description='review'):
    pass


def returns(value: str, requires: Any = ()) -> Any:
    @expression(docs=DOCS, requires=requires)
    async def inner(traits: TraitsContainer) -> str:
        return value

    return inner


def make_manager() -> tuple[ExpressionsManager, TraitsRouter]:
    manager = ExpressionsManager({'points_db': {'bob': 42}})
    router = TraitsRouter('marketplace')
    manager.traits_router.attach_router(router)

    @router.provider(OrderEvent, provides=OrderTrait)
    async def order(event: OrderEvent) -> OrderTrait:
        cls = StarsOrderTrait if event.stars else OrderTrait
        return cls(order_id=event.order_id)

    @router.provider(OrderEvent, provides=InitiatorTrait)
    async def initiator(event: OrderEvent) -> InitiatorTrait:
        return InitiatorTrait(username=event.buyer)

    @router.provider(MarketplaceEvent, provides=AccountTrait)
    async def account() -> AccountTrait:
        return AccountTrait()

    @router.provider(ReviewEvent, provides=ReviewTrait)
    async def review() -> ReviewTrait:
        return ReviewTrait()

    return manager, router


class TestCollection:
    @pytest.mark.asyncio
    async def test_collects_traits_of_event_and_base_events(self) -> None:
        manager, _ = make_manager()
        manager.freeze()

        traits = await manager.collect_traits(OrderEvent(order_id='5'))
        assert traits.shape == {OrderTrait, InitiatorTrait, AccountTrait}
        assert traits[OrderTrait].order_id == '5'

        traits = await manager.collect_traits(ReviewEvent())
        assert traits.shape == {ReviewTrait, AccountTrait}

    @pytest.mark.asyncio
    async def test_provider_runs_after_its_requirements_whatever_router(self) -> None:
        manager, _ = make_manager()
        plugin = TraitsRouter('plugin')
        manager.traits_router.attach_router(plugin)
        received: list[TraitsContainer] = []

        @plugin.provider(OrderEvent, provides=LoyaltyTrait, requires=InitiatorTrait)
        async def loyalty(traits: TraitsContainer, points_db: dict[str, int]) -> LoyaltyTrait:
            received.append(traits)
            return LoyaltyTrait(points=points_db[traits[InitiatorTrait].username])

        @plugin.provider(OrderEvent, provides=ReviewTrait, requires=LoyaltyTrait)
        async def chained(traits: TraitsContainer) -> ReviewTrait:
            return ReviewTrait()

        manager.freeze()
        traits = await manager.collect_traits(OrderEvent())
        assert traits[LoyaltyTrait].points == 42
        assert ReviewTrait in traits
        assert isinstance(received[0], TraitsView)
        assert OrderTrait not in received[0]

    @pytest.mark.asyncio
    async def test_provider_with_missing_requirement_does_not_run(self) -> None:
        manager, router = make_manager()
        calls: list[str] = []

        @router.provider(ReviewEvent, provides=LoyaltyTrait, requires=InitiatorTrait)
        async def loyalty() -> LoyaltyTrait:
            calls.append('called')
            return LoyaltyTrait(points=1)

        manager.freeze()
        await manager.collect_traits(ReviewEvent())
        assert calls == []

    @pytest.mark.asyncio
    async def test_filter_and_none(self) -> None:
        manager, router = make_manager()

        @router.provider(OrderEvent, provides=LoyaltyTrait, filter=lambda event: event.stars)
        async def loyalty() -> LoyaltyTrait:
            return LoyaltyTrait(points=1)

        @router.provider(OrderEvent, provides=ReviewTrait, optional=True)
        async def nothing() -> None:
            return None

        manager.freeze()
        assert LoyaltyTrait not in await manager.collect_traits(OrderEvent(stars=False))
        traits = await manager.collect_traits(OrderEvent(stars=True))
        assert LoyaltyTrait in traits
        assert ReviewTrait not in traits

    @pytest.mark.asyncio
    async def test_failing_and_wrong_providers_are_skipped(self) -> None:
        manager, router = make_manager()

        @router.provider(OrderEvent, provides=LoyaltyTrait)
        async def failing() -> LoyaltyTrait:
            raise RuntimeError('boom')

        @router.provider(OrderEvent, provides=ReviewTrait)
        async def wrong() -> Any:
            return LoyaltyTrait(points=1)

        manager.freeze()
        traits = await manager.collect_traits(OrderEvent())
        assert traits.shape == {OrderTrait, InitiatorTrait, AccountTrait}

    @pytest.mark.asyncio
    async def test_evaluate_with_event(self) -> None:
        manager, _ = make_manager()
        manager.add_expression(returns('order', OrderTrait), 'order_id')
        manager.freeze()
        assert (await manager.evaluate('$order_id', OrderEvent())).text == 'order'

    def test_provider_checks_arguments(self) -> None:
        router = TraitsRouter()
        with pytest.raises(TypeError):
            router.provider(int, provides=OrderTrait)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            router.provider(OrderEvent, provides=Trait)


class TestStaticShapes:
    def test_guaranteed_and_possible(self) -> None:
        manager, router = make_manager()

        @router.provider(OrderEvent, provides=LoyaltyTrait, requires=InitiatorTrait, optional=True)
        async def loyalty() -> None:
            return None

        @router.provider(OrderEvent, provides=ReviewTrait, requires=LoyaltyTrait)
        async def depends_on_optional() -> ReviewTrait:
            return ReviewTrait()

        guaranteed, possible = static_shapes(manager.traits_router.all_providers(), OrderEvent)
        assert guaranteed == {OrderTrait, InitiatorTrait, AccountTrait}
        assert possible == guaranteed | {LoyaltyTrait, ReviewTrait}

    def test_router_filter_makes_providers_optional(self) -> None:
        manager, _ = make_manager()
        filtered = TraitsRouter('filtered')
        filtered.set_filter(lambda: True)
        manager.traits_router.attach_router(filtered)

        @filtered.provider(OrderEvent, provides=LoyaltyTrait)
        async def loyalty() -> LoyaltyTrait:
            return LoyaltyTrait(points=1)

        guaranteed, possible = static_shapes(manager.traits_router.all_providers(), OrderEvent)
        assert LoyaltyTrait not in guaranteed
        assert LoyaltyTrait in possible


class TestPlaces:
    def test_place_expressions(self) -> None:
        manager, router = make_manager()

        @router.provider(OrderEvent, provides=LoyaltyTrait, optional=True)
        async def loyalty() -> None:
            return None

        manager.add_expression(returns('u'), 'upper')
        manager.add_expression(returns('order', OrderTrait), 'order_id')
        manager.add_expression(returns('points', LoyaltyTrait), 'points')
        manager.add_expression(returns('stars', StarsOrderTrait), 'stars')
        manager.add_expression(returns('review', ReviewTrait), 'review')
        manager.add_place(
            ExpressionsPlace(id='order', name='n', description='d', event_types=(OrderEvent,))
        )
        manager.add_place(
            ExpressionsPlace(
                id='both', name='n', description='d', event_types=(OrderEvent, ReviewEvent)
            )
        )
        manager.add_place(ExpressionsPlace(id='any', name='n', description='d'))
        manager.freeze()

        order = manager.get_place_expressions('order')
        assert set(order.works) == {'upper', 'order_id'}
        assert set(order.may_work) == {'points'}

        both = manager.get_place_expressions('both')
        assert set(both.works) == {'upper'}
        assert set(both.may_work) == {'order_id', 'points', 'review'}

        assert set(manager.get_place_expressions('any').works) == {'upper'}

        works, may_work = manager.get_expression_places('points')
        assert works == ()
        assert [i.id for i in may_work] == ['order', 'both']

    def test_ambiguity_in_place_is_an_error(self) -> None:
        manager, _ = make_manager()
        manager.add_expression(returns('order', OrderTrait), 'x')
        manager.add_expression(returns('user', InitiatorTrait), 'x')
        manager.add_place(
            ExpressionsPlace(id='order', name='n', description='d', event_types=(OrderEvent,))
        )
        with pytest.raises(ExpressionsConfigurationError, match="place 'order'"):
            manager.freeze()

    def test_ambiguity_with_optional_traits_is_an_error(self) -> None:
        manager, router = make_manager()

        @router.provider(OrderEvent, provides=LoyaltyTrait, optional=True)
        async def loyalty() -> None:
            return None

        manager.add_expression(returns('order', OrderTrait), 'x')
        manager.add_expression(returns('loyalty', LoyaltyTrait), 'x')
        manager.add_place(
            ExpressionsPlace(id='order', name='n', description='d', event_types=(OrderEvent,))
        )
        with pytest.raises(ExpressionsConfigurationError, match='LoyaltyTrait'):
            manager.freeze()

    def test_ambiguity_outside_places_is_not_checked(self) -> None:
        manager, _ = make_manager()
        manager.add_expression(returns('order', OrderTrait), 'x')
        manager.add_expression(returns('user', InitiatorTrait), 'x')
        manager.freeze()

    def test_duplicate_place(self) -> None:
        manager = ExpressionsManager()
        manager.add_place(ExpressionsPlace(id='p', name='n', description='d'))
        with pytest.raises(ValueError):
            manager.add_place(ExpressionsPlace(id='p', name='n', description='d'))

    def test_place_checks_event_types(self) -> None:
        with pytest.raises(TypeError):
            ExpressionsPlace(id='p', name='n', description='d', event_types=(int,))  # type: ignore[arg-type]
