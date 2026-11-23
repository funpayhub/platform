from __future__ import annotations


__all__ = [
    'InitiatorTrait',
    'MessageTrait',
    'OrderTrait',
    'ReviewTrait',
    'ANY_TEXT_PLACE',
    'create_default_expressions_manager',
]

from typing import Any
from collections.abc import Mapping

from hubplatform.i18n import I18nString
from hubplatform.expressions.places import ANY_TEXT_PLACE_ID, ExpressionsPlace
from hubplatform.expressions.manager import ExpressionsManager

from .traits import (
    OrderTrait,
    ReviewTrait,
    MessageTrait,
    InitiatorTrait,
)
from .math_expressions import register_math_expressions
from .text_expressions import register_text_expressions
from .user_expressions import register_user_expressions
from .order_expressions import register_order_expressions
from .review_expressions import register_review_expressions
from .general_expressions import register_general_expressions
from .message_expressions import register_message_expressions


ANY_TEXT_PLACE = ExpressionsPlace(
    id=ANY_TEXT_PLACE_ID,
    name=I18nString('hubplatform.expressions.places.any_text:name', 'Любой текст'),
    description=I18nString(
        'hubplatform.expressions.places.any_text:description',
        'Тексты, которые не связаны ни с каким событием, например сообщения по расписанию',
    ),
)


def create_default_expressions_manager(
    context: Mapping[str, Any] | None = None,
) -> ExpressionsManager:
    manager = ExpressionsManager(context)
    manager.add_place(ANY_TEXT_PLACE)
    register_general_expressions(manager)
    register_math_expressions(manager)
    register_text_expressions(manager)
    register_user_expressions(manager)
    register_order_expressions(manager)
    register_review_expressions(manager)
    register_message_expressions(manager)
    return manager
