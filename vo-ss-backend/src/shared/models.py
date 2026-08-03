from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, field_validator


class AvailabilityStatus(str, Enum):
    IN_STOCK = "IN_STOCK"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    UNKNOWN = "UNKNOWN"


class ConversationStep(str, Enum):
    IDLE = "IDLE"
    AWAITING_ITEM_NAME = "AWAITING_ITEM_NAME"
    AWAITING_SHOP_URLS = "AWAITING_SHOP_URLS"
    AWAITING_EXISTING_ITEM_ACTION = "AWAITING_EXISTING_ITEM_ACTION"
    CONFIRMING_CREATE = "CONFIRMING_CREATE"
    AWAITING_NEW_SHOP_URL = "AWAITING_NEW_SHOP_URL"
    CONFIRMING_ADD_SHOP = "CONFIRMING_ADD_SHOP"
    CONFIRMING_DELETE_SHOP = "CONFIRMING_DELETE_SHOP"
    AWAITING_NEW_NAME = "AWAITING_NEW_NAME"
    CONFIRMING_RENAME = "CONFIRMING_RENAME"
    CONFIRMING_DELETE_MONITORING = "CONFIRMING_DELETE_MONITORING"


class Price(BaseModel):
    amount: Decimal
    currency: str

    @field_validator("amount", mode="before")
    @classmethod
    def coerce_decimal(cls, v: Any) -> Decimal:
        return Decimal(str(v))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Price):
            return False
        return self.amount == other.amount and self.currency == other.currency


class User(BaseModel):
    telegram_user_id: str
    username: str | None = None
    first_name: str | None = None
    registered_at: datetime | None = None
    last_seen_at: datetime | None = None


class Item(BaseModel):
    item_id: str
    telegram_user_id: str
    name: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str | None = None
    updated_by: str | None = None
    last_manual_check_at: datetime | None = None


class Monitoring(BaseModel):
    shop_id: str
    item_id: str
    telegram_user_id: str
    shop_name: str
    product_url: str
    current_price: Price | None = None
    availability_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str | None = None
    updated_by: str | None = None


class PriceHistoryEntry(BaseModel):
    item_id: str
    checked_at_shop_id: str          # "{ISO_timestamp}#{shop_id}"
    shop_id: str
    shop_name: str
    change_type: str                 # "PRICE_DOWN", "PRICE_UP", "OUT_OF_STOCK", "BACK_IN_STOCK"
    old_price: Price | None = None
    new_price: Price | None = None
    availability_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN


class ConversationState(BaseModel):
    telegram_user_id: str
    step: ConversationStep = ConversationStep.IDLE
    context: dict[str, Any] = {}
    ttl: int | None = None
