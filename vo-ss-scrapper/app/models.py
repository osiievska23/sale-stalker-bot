from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class AvailabilityStatus(str, Enum):
    IN_STOCK = "IN_STOCK"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    UNKNOWN = "UNKNOWN"


@dataclass
class Price:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            self.amount = Decimal(str(self.amount))


@dataclass
class ScrapedProduct:
    shop_name: str
    product_name: str | None
    price: Price | None
    availability: AvailabilityStatus
