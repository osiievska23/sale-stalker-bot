from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from shared.models import AvailabilityStatus, Monitoring, Price
from daily_monitor.scrapers.base import ScrapedProduct


class ChangeType(Enum):
    NO_CHANGE = "NO_CHANGE"
    PRICE_UP = "PRICE_UP"
    PRICE_DOWN = "PRICE_DOWN"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    BACK_IN_STOCK = "BACK_IN_STOCK"


@dataclass
class PriceChangeEvent:
    change_type: ChangeType
    old_price: Price | None
    new_price: Price | None
    shop: Monitoring


def diff_price(old: Monitoring, new: ScrapedProduct) -> PriceChangeEvent:
    def make(change_type: ChangeType) -> PriceChangeEvent:
        return PriceChangeEvent(
            change_type=change_type,
            old_price=old.current_price,
            new_price=new.price,
            shop=old,
        )

    was_in_stock = old.availability_status == AvailabilityStatus.IN_STOCK
    now_in_stock = new.availability == AvailabilityStatus.IN_STOCK
    now_out_of_stock = new.availability == AvailabilityStatus.OUT_OF_STOCK

    if not was_in_stock and now_in_stock:
        return make(ChangeType.BACK_IN_STOCK)
    if was_in_stock and now_out_of_stock:
        return make(ChangeType.OUT_OF_STOCK)

    old_price = old.current_price
    new_price = new.price

    if old_price is None or new_price is None:
        return make(ChangeType.NO_CHANGE)
    if old_price.currency != new_price.currency:
        return make(ChangeType.NO_CHANGE)
    if new_price.amount > old_price.amount:
        return make(ChangeType.PRICE_UP)
    if new_price.amount < old_price.amount:
        return make(ChangeType.PRICE_DOWN)

    return make(ChangeType.NO_CHANGE)
