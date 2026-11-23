from __future__ import annotations

from typing import Any

import pytest
from hubplatform.expressions.docs import ExpressionDocs
from hubplatform.expressions.traits import Trait, TraitsView, TraitsContainer
from hubplatform.expressions.manager import ExpressionsManager
from hubplatform.expressions.definition import expression
from hubplatform.expressions.exceptions import (
    UndeclaredTraitError,
    UnknownExpressionError,
    AmbiguousExpressionError,
    ExpressionExecutionError,
    ExpressionsConfigurationError,
)
from hubplatform.expressions.requirement import Requirement


DOCS = ExpressionDocs(name='test', overview='test')


class OrderTrait(Trait, name='order', description='order'):
    order_id: str = '1'


class FunPayOrderTrait(OrderTrait, name='funpay order', description='funpay order'):
    pass


class FunPayStarsOrderTrait(FunPayOrderTrait, name='stars order', description='stars order'):
    pass


class G2GOrderTrait(OrderTrait, name='g2g order', description='g2g order'):
    pass


class ReviewTrait(Trait, name='review', description='review'):
    text: str = 'nice'


class InitiatorTrait(Trait, name='initiator', description='initiator'):
    username: str = 'bob'


def returns(value: str, requires: Any = ()) -> Any:
    @expression(docs=DOCS, requires=requires)
    async def inner(traits: TraitsContainer) -> str:
        return value

    return inner


async def evaluate(manager: ExpressionsManager, text: str, *traits: Trait) -> str:
    return (await manager.evaluate(text, traits=TraitsContainer(*traits))).text


class TestTrait:
    def test_name_and_description_are_required(self) -> None:
        with pytest.raises(ValueError):

            class NoName(Trait, description='d'):
                pass

        with pytest.raises(ValueError):

            class NoDescription(Trait, name='n'):
                pass

    def test_name_and_description_are_stored(self) -> None:
        assert OrderTrait.name == 'order'
        assert FunPayOrderTrait.description == 'funpay order'


class TestContainer:
    def test_getitem_prefers_exact_type(self) -> None:
        stars, funpay = FunPayStarsOrderTrait(), FunPayOrderTrait()
        container = TraitsContainer(stars, funpay)
        assert container[FunPayOrderTrait] is funpay

    def test_getitem_returns_closest_subclass(self) -> None:
        stars, funpay = FunPayStarsOrderTrait(), FunPayOrderTrait()
        container = TraitsContainer(stars, funpay)
        assert container[OrderTrait] is funpay

    def test_getitem_returns_first_of_equally_close(self) -> None:
        funpay, g2g = FunPayOrderTrait(), G2GOrderTrait()
        assert TraitsContainer(funpay, g2g)[OrderTrait] is funpay
        assert TraitsContainer(g2g, funpay)[OrderTrait] is g2g

    def test_get_returns_all_candidates(self) -> None:
        stars, review, funpay = FunPayStarsOrderTrait(), ReviewTrait(), FunPayOrderTrait()
        container = TraitsContainer(stars, review, funpay)
        assert container.get(OrderTrait) == (stars, funpay)
        assert container.get(FunPayStarsOrderTrait) == (stars,)
        assert container.get(InitiatorTrait) == ()

    def test_missing_trait(self) -> None:
        container = TraitsContainer(OrderTrait())
        with pytest.raises(KeyError):
            container[ReviewTrait]
        assert ReviewTrait not in container
        assert OrderTrait in container

    def test_shape(self) -> None:
        container = TraitsContainer(FunPayOrderTrait(), InitiatorTrait(), InitiatorTrait())
        expected: set[type[Trait]] = {FunPayOrderTrait, InitiatorTrait}
        assert container.shape == expected
        assert len(container) == 3
        assert TraitsContainer().shape == frozenset()

    def test_rejects_non_traits(self) -> None:
        with pytest.raises(TypeError):
            TraitsContainer('not a trait')  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            TraitsContainer().get(int)  # type: ignore[type-var]

    def test_view_answers_only_for_declared_traits(self) -> None:
        funpay, initiator = FunPayOrderTrait(), InitiatorTrait()
        view = TraitsContainer(funpay, initiator, ReviewTrait()).view([FunPayOrderTrait])

        assert isinstance(view, TraitsView)
        assert view[FunPayOrderTrait] is funpay
        assert view[OrderTrait] is funpay
        assert view.traits == (funpay,)
        assert InitiatorTrait not in view
        with pytest.raises(UndeclaredTraitError):
            view[InitiatorTrait]
        with pytest.raises(UndeclaredTraitError):
            view.get(ReviewTrait)

    def test_view_of_base_type_does_not_allow_subclasses(self) -> None:
        view = TraitsContainer(FunPayOrderTrait()).view([OrderTrait])
        assert isinstance(view[OrderTrait], FunPayOrderTrait)
        with pytest.raises(UndeclaredTraitError):
            view[FunPayOrderTrait]


class TestRequirement:
    def test_minimal_form(self) -> None:
        assert Requirement(FunPayOrderTrait, OrderTrait).traits == (FunPayOrderTrait,)
        assert Requirement(OrderTrait, OrderTrait).traits == (OrderTrait,)
        assert Requirement().is_empty

    def test_order_does_not_matter(self) -> None:
        a = Requirement(OrderTrait, InitiatorTrait)
        b = Requirement(InitiatorTrait, OrderTrait)
        assert a == b
        assert hash(a) == hash(b)

    def test_of(self) -> None:
        assert Requirement.of(OrderTrait) == Requirement(OrderTrait)
        assert Requirement.of([OrderTrait, ReviewTrait]) == Requirement(ReviewTrait, OrderTrait)
        assert Requirement.of(()) == Requirement()

    def test_rejects_non_traits(self) -> None:
        with pytest.raises(TypeError):
            Requirement(int)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            Requirement(Trait)

    def test_is_satisfied_by(self) -> None:
        requirement = Requirement(OrderTrait, InitiatorTrait)
        assert requirement.is_satisfied_by({FunPayOrderTrait, InitiatorTrait})
        assert not requirement.is_satisfied_by({FunPayOrderTrait})
        assert not Requirement(FunPayOrderTrait).is_satisfied_by({OrderTrait})
        assert Requirement().is_satisfied_by(set())

    def test_specificity(self) -> None:
        empty = Requirement()
        order = Requirement(OrderTrait)
        funpay = Requirement(FunPayOrderTrait)
        order_initiator = Requirement(OrderTrait, InitiatorTrait)
        review = Requirement(ReviewTrait)

        assert order.is_more_specific_than(empty)
        assert funpay.is_more_specific_than(order)
        assert order_initiator.is_more_specific_than(order)
        assert not order.is_more_specific_than(order)
        assert not order.is_more_specific_than(review)
        assert not funpay.is_more_specific_than(order_initiator)
        assert not order_initiator.is_more_specific_than(funpay)

    def test_union(self) -> None:
        union = Requirement(OrderTrait) | Requirement(FunPayOrderTrait, ReviewTrait)
        assert union == Requirement(FunPayOrderTrait, ReviewTrait)


class TestResolution:
    @pytest.mark.asyncio
    async def test_expression_receives_view(self) -> None:
        manager = ExpressionsManager()
        received: list[TraitsContainer] = []

        @manager.register(call_key='order_id')
        @expression(docs=DOCS, requires=OrderTrait)
        async def order_id(traits: TraitsContainer) -> str:
            received.append(traits)
            return traits[OrderTrait].order_id

        @manager.register(call_key='peek')
        @expression(docs=DOCS, requires=OrderTrait)
        async def peek(traits: TraitsContainer) -> str:
            return traits[InitiatorTrait].username

        manager.freeze()
        text = await evaluate(
            manager, '$order_id', FunPayOrderTrait(order_id='7'), InitiatorTrait()
        )
        assert text == '7'
        assert isinstance(received[0], TraitsView)
        assert InitiatorTrait not in received[0]

        with pytest.raises(ExpressionExecutionError) as exc_info:
            await evaluate(manager, '$peek', OrderTrait(), InitiatorTrait())
        assert isinstance(exc_info.value.__cause__, UndeclaredTraitError)

    @pytest.mark.asyncio
    async def test_availability(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('u'), 'upper')
        manager.add_expression(returns('order', OrderTrait), 'order_id')
        manager.add_expression(returns('fp', FunPayOrderTrait), 'order_link')
        manager.add_expression(returns('both', (OrderTrait, InitiatorTrait)), 'greeting')
        manager.freeze()

        assert (await manager.evaluate('$upper')).text == 'u'
        assert await evaluate(manager, '$order_id', G2GOrderTrait()) == 'order'
        assert await evaluate(manager, '$order_link', FunPayStarsOrderTrait()) == 'fp'
        assert await evaluate(manager, '$greeting', OrderTrait(), InitiatorTrait()) == 'both'

        for text, traits in [
            ('$order_id', ()),
            ('$order_link', (G2GOrderTrait(),)),
            ('$greeting', (OrderTrait(),)),
        ]:
            with pytest.raises(UnknownExpressionError):
                await evaluate(manager, text, *traits)

    @pytest.mark.asyncio
    async def test_subclass_override_wins(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('generic', OrderTrait), 'order_id')
        manager.add_expression(returns('fp', FunPayOrderTrait), 'order_id', override=True)
        manager.freeze()

        assert await evaluate(manager, '$order_id', FunPayOrderTrait()) == 'fp'
        assert await evaluate(manager, '$order_id', G2GOrderTrait()) == 'generic'

    @pytest.mark.asyncio
    async def test_superset_override_wins(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('order', OrderTrait), 'x')
        manager.add_expression(returns('both', (OrderTrait, InitiatorTrait)), 'x', override=True)
        manager.freeze()

        assert await evaluate(manager, '$x', OrderTrait()) == 'order'
        assert await evaluate(manager, '$x', OrderTrait(), InitiatorTrait()) == 'both'

    @pytest.mark.asyncio
    async def test_ambiguous_call_raises(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('order', OrderTrait), 'x')
        manager.add_expression(returns('review', ReviewTrait), 'x')
        manager.freeze()

        assert await evaluate(manager, '$x', OrderTrait()) == 'order'
        with pytest.raises(AmbiguousExpressionError) as exc_info:
            await evaluate(manager, '$x', OrderTrait(), ReviewTrait())
        assert {i.requirement for i in exc_info.value.candidates} == {
            Requirement(OrderTrait),
            Requirement(ReviewTrait),
        }

    def test_scope_is_cached_by_shape(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('order', OrderTrait), 'order_id')
        manager.freeze()

        scope = manager.get_scope(TraitsContainer(OrderTrait(), OrderTrait()))
        assert scope is manager.get_scope([OrderTrait])
        assert set(scope.expressions) == {'order_id'}

    def test_default_registration_is_least_specific(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('fp', FunPayOrderTrait), 'x', override=True)
        manager.add_expression(returns('generic', OrderTrait), 'x')
        assert manager.get_default_registration('x').requirement == Requirement(OrderTrait)
        with pytest.raises(KeyError):
            manager.get_default_registration('missing')


class TestConfiguration:
    def test_override_without_flag_is_an_error(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('generic', OrderTrait), 'x')
        manager.add_expression(returns('fp', FunPayOrderTrait), 'x')
        with pytest.raises(ExpressionsConfigurationError, match='override=True'):
            manager.freeze()
        assert not manager.frozen

    def test_override_flag_without_overridden_is_an_error(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('fp', FunPayOrderTrait), 'x', override=True)
        with pytest.raises(ExpressionsConfigurationError, match='no less specific'):
            manager.freeze()

    def test_same_requirement_twice_is_an_error(self) -> None:
        manager = ExpressionsManager()
        manager.add_expression(returns('a', (OrderTrait, ReviewTrait)), 'x')
        with pytest.raises(ValueError):
            manager.add_expression(returns('b', (ReviewTrait, OrderTrait)), 'x')

    def test_merge(self) -> None:
        a = ExpressionsManager()
        a.add_expression(returns('generic', OrderTrait), 'x')
        b = ExpressionsManager()
        b.add_expression(returns('fp', FunPayOrderTrait), 'x', override=True)

        manager = ExpressionsManager()
        manager.merge_from(a, b, skip_existing=False)
        assert {i.requirement for i in manager.get_registrations('x')} == {
            Requirement(OrderTrait),
            Requirement(FunPayOrderTrait),
        }

        conflicting = ExpressionsManager()
        conflicting.add_expression(returns('other', OrderTrait), 'x')
        with pytest.raises(RuntimeError):
            manager.merge_from(conflicting, skip_existing=False)
