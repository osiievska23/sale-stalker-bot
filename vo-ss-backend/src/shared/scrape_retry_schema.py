from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel

from shared.models import AvailabilityStatus, Monitoring, Price

KAFKA_RETRY_TOPIC = "scrape-retry-requests"
KAFKA_DEAD_LETTER_TOPIC = "scrape-retry-dead-letter"
CONSUMER_GROUP_ID = "scrape-retry-consumer-v1"

# attempt_count -> minimum minutes elapsed since last_attempted_at before retrying again
BACKOFF_SCHEDULE_MINUTES = {1: 2, 2: 5, 3: 15, 4: 30}
BACKOFF_DEFAULT_MINUTES = 60


class ScrapeRetryMessage(BaseModel):
    message_version: int = 1
    item_id: str
    shop_id: str
    telegram_user_id: str
    item_name: str
    shop_name: str
    product_url: str
    previous_price: Price | None = None
    previous_availability_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    reason: Literal["manual_check", "add_shop", "create_monitoring", "daily_sweep"]
    attempt_count: int = 0
    first_enqueued_at: datetime
    last_attempted_at: datetime | None = None

    def kafka_key(self) -> str:
        return f"{self.item_id}#{self.shop_id}"

    def backoff_elapsed_minutes(self) -> int:
        return BACKOFF_SCHEDULE_MINUTES.get(self.attempt_count, BACKOFF_DEFAULT_MINUTES)

    @classmethod
    def from_monitoring(
        cls,
        monitoring: Monitoring,
        item_name: str,
        reason: Literal["manual_check", "add_shop", "create_monitoring", "daily_sweep"],
    ) -> "ScrapeRetryMessage":
        return cls(
            item_id=monitoring.item_id,
            shop_id=monitoring.shop_id,
            telegram_user_id=monitoring.telegram_user_id,
            item_name=item_name,
            shop_name=monitoring.shop_name,
            product_url=monitoring.product_url,
            previous_price=monitoring.current_price,
            previous_availability_status=monitoring.availability_status,
            reason=reason,
            first_enqueued_at=datetime.now(timezone.utc),
        )
