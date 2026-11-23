"""Trait providers: handlers that turn an event into traits.

A provider is an eventry handler registered on a ``TraitsRouter``. It declares the event type it
handles, the trait type it produces and the trait types it needs from other providers::

    router = TraitsRouter('loyalty')


    @router.provider(OrderEvent, provides=LoyaltyTrait, requires=InitiatorTrait, optional=True)
    async def loyalty(traits: TraitsContainer, loyalty_db: LoyaltyDB) -> LoyaltyTrait | None:
        return await loyalty_db.get(traits[InitiatorTrait].initiator_id)


    expressions_manager.traits_router.attach_router(router)

Arguments are injected by name, as in any eventry handler: ``event``, ``traits`` (a view of the
traits collected so far that answers only for ``requires``) and anything from the manager context.

The declarations are what the documentation UI and ``ExpressionsManager.freeze()`` work with:
they tell, without any event, which traits a text evaluated with an event will have.
"""

from __future__ import annotations


__all__ = [
    'TraitProvider',
    'TraitsRouter',
    'collect_traits',
    'static_shapes',
]

from typing import TYPE_CHECKING, Any
from dataclasses import field, dataclass
from collections.abc import Callable, Iterable, Sequence, MutableMapping

from eventry.asyncio import (
    Event,
    Filter,
    Router as EventryRouter,
    Context,
    Dispatcher,
    FromContext,
    RouterConfig,
    DispatchingConfig,
    MiddlewareStorage,
    DispatchingContext,
    DefaultHandlerManager,
    convert_filters,
)

from hubplatform.logging.loggers import expressions as _logger

from .traits import Trait, TraitsContainer
from .requirement import Requirement, RequirementLike


if TYPE_CHECKING:
    from eventry.asyncio.callable_wrappers import Handler


TRAITS_KEY = 'traits'
"""Name of the argument that receives the traits collected so far."""

_STATE_KEY = '__hubplatform_traits_collection__'


@dataclass(frozen=True, eq=False)
class TraitProvider:
    """Static description of a trait provider."""

    event_type: type[Event]
    """The provider runs for events of this type and of its subclasses."""
    provides: type[Trait]
    """The trait type the provider returns. Instances of its subclasses are allowed."""
    requirement: Requirement
    """Trait types the provider needs. It runs after other providers produced them."""
    optional: bool
    """``True`` if the provider may produce nothing: it was declared optional or has a filter."""
    router: TraitsRouter
    handler: Handler[Any] = field(repr=False)

    @property
    def name(self) -> str:
        return f'{self.router.full_name}:{self.handler.name}'

    @property
    def is_optional(self) -> bool:
        """``True`` if the provider is optional itself or a router above it has a filter."""
        return self.optional or any(i.filter is not None for i in self.router.chain_to_root())


class _ProviderFilter(Filter):
    """Runs a provider once per collection, after the traits it requires are collected.

    Gives the provider a view of the collected traits, then applies the provider's own filter.
    """

    def __init__(self, user_filter: Filter | None) -> None:
        super().__init__()
        self._user_filter = user_filter
        self.provider: TraitProvider | None = None

    async def execute(self, args: Any, data: MutableMapping[str, Any]) -> bool:
        state: _CollectionState | None = data.get(_STATE_KEY)
        provider = self.provider
        if state is None or provider is None or provider in state.done:
            return False
        if not provider.requirement.is_satisfied_by(type(i) for i in state.traits):
            return False

        state.done.add(provider)
        state.ran_in_round += 1
        data[TRAITS_KEY] = TraitsContainer(*state.traits).view(provider.requirement.traits)
        if self._user_filter is None:
            return True
        return await self._user_filter.execute(args, data)


class TraitsRouter(EventryRouter[Any]):
    """An eventry router of trait providers. Attach routers of components and plugins to
    ``ExpressionsManager.traits_router``."""

    def __init__(self, name: str = '') -> None:
        super().__init__(
            name=name,
            config=RouterConfig(
                outer_mdw_args=(FromContext('next_call'), Context),
                inner_mdw_args=(FromContext('next_call'), Context),
            ),
        )
        self.middleware['router.outer'] = MiddlewareStorage()
        self.middleware['router.inner'] = MiddlewareStorage()
        self._providers: list[TraitProvider] = []

    @property
    def providers(self) -> tuple[TraitProvider, ...]:
        """Providers registered on this router, not on its subrouters."""
        return tuple(self._providers)

    def all_providers(self) -> list[TraitProvider]:
        """Providers of this router and of every ``TraitsRouter`` below it."""
        return [
            j for i in self.chain_to_tails() if isinstance(i, TraitsRouter) for j in i._providers
        ]

    def _get_manager(self, event_type: type[Event]) -> DefaultHandlerManager:
        name = f'providers:{event_type.__module__}.{event_type.__qualname__}'
        manager = self.handler_managers.get(name)
        if manager is None:
            manager = self.add_handler_manager(
                DefaultHandlerManager(name, lambda event: isinstance(event, event_type))
            )
        return manager  # type: ignore[return-value]

    def provider[F: Callable[..., Any]](
        self,
        event_type: type[Event],
        *,
        provides: type[Trait],
        requires: RequirementLike = (),
        optional: bool = False,
        filter: Callable[..., Any] | Filter | None = None,
        name: str | None = None,
    ) -> Callable[[F], F]:
        """Registers a trait provider.

        :param event_type: The provider runs for events of this type and of its subclasses.
        :param provides: The trait type the provider returns.
        :param requires: Trait types the provider needs from other providers.
        :param optional: The provider may return ``None``. A provider with a ``filter`` is always
            optional, because the filter cannot be checked without an event.
        :param filter: An eventry filter. It runs after the required traits are collected and
            can take the ``traits`` argument.
        :param name: Handler name. Defaults to the function name.
        """
        if not isinstance(event_type, type) or not issubclass(event_type, Event):
            raise TypeError(
                f'`event_type` must be a subclass of eventry `Event`, not {event_type!r}.'
            )
        if not isinstance(provides, type) or not issubclass(provides, Trait) or provides is Trait:
            raise TypeError(f'`provides` must be a subclass of `Trait`, not {provides!r}.')
        requirement = Requirement.of(requires)
        user_filter = convert_filters([filter])[0] if filter is not None else None

        def inner(func: F) -> F:
            manager = self._get_manager(event_type)
            provider_filter = _ProviderFilter(user_filter)
            manager(provider_filter, name=name)(func)
            handler = list(manager.handlers.values())[-1]
            provider = TraitProvider(
                event_type=event_type,
                provides=provides,
                requirement=requirement,
                optional=optional or user_filter is not None,
                router=self,
                handler=handler,
            )
            provider_filter.provider = provider
            self._providers.append(provider)
            return func

        return inner


@dataclass(eq=False)
class _CollectionState:
    providers: dict[Handler[Any], TraitProvider]
    traits: list[Trait] = field(default_factory=list)
    done: set[TraitProvider] = field(default_factory=set)
    ran_in_round: int = 0


async def _on_handler(ctx: DispatchingContext, result: Any) -> None:
    state: _CollectionState = ctx[_STATE_KEY]
    provider = state.providers.get(ctx.handler) if ctx.handler is not None else None
    if provider is None:
        return

    if result is None:
        if not provider.is_optional:
            _logger.manager.warning(
                'Trait provider %s returned None, but it is not optional.', provider.name
            )
        return

    if not isinstance(result, provider.provides):
        _logger.manager.error(
            'Trait provider %s returned %r, but it provides %s. The result is ignored.',
            provider.name,
            result,
            provider.provides.__qualname__,
        )
        return
    state.traits.append(result)


async def _on_error(ctx: DispatchingContext, error: Exception) -> None:
    name = ctx.handler.name if ctx.handler is not None else ctx.router.full_name
    _logger.manager.error(
        'An error occurred in trait provider %s for event %r.', name, ctx.event, exc_info=error
    )


_CONFIG = DispatchingConfig(on_handler=_on_handler, on_error=_on_error)


async def collect_traits(
    router: TraitsRouter,
    event: Event,
    context: MutableMapping[str, Any] | None = None,
    providers: Iterable[TraitProvider] | None = None,
) -> TraitsContainer:
    """Runs the providers of ``router`` for ``event`` and returns the collected traits.

    Providers run in rounds: in every round, each provider whose required traits are already
    collected runs once. Collection stops when a round runs no providers, so a provider runs as
    soon as the traits it needs exist, whatever router it is registered on. A provider that raises
    is logged and skipped.

    :param context: Data available to providers by argument name (for example, the app context).
    :param providers: All providers under ``router``. Computed if not passed.
    """
    providers = router.all_providers() if providers is None else list(providers)
    state = _CollectionState(providers={i.handler: i for i in providers})
    dispatcher = Dispatcher(router=router, event_context=context or {}, config=_CONFIG)

    for _ in range(len(providers) + 1):
        state.ran_in_round = 0
        await dispatcher.propagate_event(event, additional_context={_STATE_KEY: state})
        if not state.ran_in_round:
            break

    return TraitsContainer(*state.traits)


def static_shapes(
    providers: Sequence[TraitProvider], event_type: type[Event]
) -> tuple[frozenset[type[Trait]], frozenset[type[Trait]]]:
    """Trait types that texts evaluated with an event of ``event_type`` will have.

    Returns the guaranteed shape (produced by providers that always produce their trait and whose
    requirements are guaranteed) and the possible shape (produced by any provider whose
    requirements are possible). Only declared types are known: a provider may return a subclass.
    """
    matching = [i for i in providers if issubclass(event_type, i.event_type)]

    def closure(candidates: list[TraitProvider]) -> frozenset[type[Trait]]:
        shape: set[type[Trait]] = set()
        pending = list(candidates)
        changed = True
        while changed:
            changed = False
            for provider in list(pending):
                if provider.requirement.is_satisfied_by(shape):
                    shape.add(provider.provides)
                    pending.remove(provider)
                    changed = True
        return frozenset(shape)

    guaranteed = closure([i for i in matching if not i.is_optional])
    possible = closure(matching)
    return guaranteed, possible
