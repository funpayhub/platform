"""Situations shared by every marketplace. Marketplace components combine them with their own
marketplace situation, for example ``class FunPayOrder(FunPay, Order)``."""

from __future__ import annotations


__all__ = [
    'Order',
    'Review',
    'Message',
]

from hubplatform.i18n import I18nString
from hubplatform.expressions.when import Always


class Order(Always):
    id = 'order'
    name = I18nString('hubplatform.expressions.when.order:name', 'Заказ')
    desc = I18nString(
        'hubplatform.expressions.when.order:desc',
        'Тексты о заказе, например ответ на новый заказ',
    )


class Review(Always):
    id = 'review'
    name = I18nString('hubplatform.expressions.when.review:name', 'Отзыв')
    desc = I18nString(
        'hubplatform.expressions.when.review:desc',
        'Тексты об отзыве, например ответ на новый отзыв',
    )


class Message(Always):
    id = 'message'
    name = I18nString('hubplatform.expressions.when.message:name', 'Сообщение')
    desc = I18nString(
        'hubplatform.expressions.when.message:desc',
        'Тексты в ответ на сообщение, например ответ на команду',
    )
