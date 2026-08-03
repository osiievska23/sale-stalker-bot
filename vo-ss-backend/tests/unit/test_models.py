from decimal import Decimal
from datetime import datetime

import pytest

from shared.models import (
    AvailabilityStatus,
    ConversationState,
    ConversationStep,
    Item,
    Monitoring,
    Price,
    User,
)


class TestAvailabilityStatus:
    def test_values(self):
        assert {s.value for s in AvailabilityStatus} == {"IN_STOCK", "OUT_OF_STOCK", "UNKNOWN"}

    def test_is_str_enum(self):
        assert AvailabilityStatus.IN_STOCK == "IN_STOCK"
        assert AvailabilityStatus.OUT_OF_STOCK == "OUT_OF_STOCK"
        assert AvailabilityStatus.UNKNOWN == "UNKNOWN"


class TestConversationStep:
    EXPECTED = {
        "IDLE",
        "AWAITING_ITEM_NAME",
        "AWAITING_SHOP_URLS",
        "AWAITING_EXISTING_ITEM_ACTION",
        "CONFIRMING_CREATE",
        "AWAITING_NEW_SHOP_URL",
        "CONFIRMING_ADD_SHOP",
        "CONFIRMING_DELETE_SHOP",
        "AWAITING_NEW_NAME",
        "CONFIRMING_RENAME",
        "CONFIRMING_DELETE_MONITORING",
    }

    def test_all_steps_present(self):
        assert {s.value for s in ConversationStep} == self.EXPECTED

    def test_count(self):
        assert len(list(ConversationStep)) == 11

    def test_is_str_enum(self):
        assert ConversationStep.IDLE == "IDLE"


class TestPrice:
    def test_amount_coerced_to_decimal_from_float(self):
        p = Price(amount=100.5, currency="UAH")
        assert isinstance(p.amount, Decimal)

    def test_amount_coerced_to_decimal_from_string(self):
        p = Price(amount="1234.56", currency="UAH")
        assert isinstance(p.amount, Decimal)
        assert p.amount == Decimal("1234.56")

    def test_amount_coerced_to_decimal_from_int(self):
        p = Price(amount=500, currency="UAH")
        assert isinstance(p.amount, Decimal)
        assert p.amount == Decimal("500")

    def test_serialization_preserves_decimal(self):
        p = Price(amount="999.99", currency="UAH")
        p2 = Price(**p.model_dump())
        assert isinstance(p2.amount, Decimal)
        assert p2.amount == Decimal("999.99")

    def test_no_float_precision_trap(self):
        # 0.1 + 0.2 in floats ≠ 0.3; Decimal keeps it exact
        p1 = Price(amount="0.1", currency="UAH")
        p2 = Price(amount="0.2", currency="UAH")
        assert p1.amount + p2.amount == Decimal("0.3")

    def test_equality_same(self):
        assert Price(amount="100", currency="UAH") == Price(amount="100", currency="UAH")

    def test_inequality_different_amount(self):
        assert Price(amount="100", currency="UAH") != Price(amount="200", currency="UAH")

    def test_inequality_different_currency(self):
        assert Price(amount="100", currency="UAH") != Price(amount="100", currency="USD")

    def test_inequality_non_price_type(self):
        p = Price(amount="100", currency="UAH")
        assert p != 100
        assert p != "100"


class TestUser:
    def test_required_field_only(self):
        u = User(telegram_user_id="123")
        assert u.telegram_user_id == "123"
        assert u.username is None
        assert u.first_name is None
        assert u.registered_at is None
        assert u.last_seen_at is None

    def test_all_fields(self):
        now = datetime.now()
        u = User(
            telegram_user_id="123",
            username="testuser",
            first_name="Test",
            registered_at=now,
            last_seen_at=now,
        )
        assert u.username == "testuser"
        assert u.registered_at == now


class TestItem:
    def test_required_fields(self):
        item = Item(item_id="i1", telegram_user_id="u1", name="PlayStation 5")
        assert item.item_id == "i1"
        assert item.telegram_user_id == "u1"
        assert item.name == "PlayStation 5"
        assert item.last_manual_check_at is None
        assert item.created_at is None


class TestMonitoring:
    def test_defaults(self):
        monitoring = Monitoring(
            shop_id="s1",
            item_id="i1",
            telegram_user_id="u1",
            shop_name="Rozetka",
            product_url="https://rozetka.com.ua/test",
        )
        assert monitoring.availability_status == AvailabilityStatus.UNKNOWN
        assert monitoring.current_price is None

    def test_with_price_and_status(self):
        monitoring = Monitoring(
            shop_id="s1",
            item_id="i1",
            telegram_user_id="u1",
            shop_name="Rozetka",
            product_url="https://rozetka.com.ua/test",
            current_price=Price(amount="1000", currency="UAH"),
            availability_status=AvailabilityStatus.IN_STOCK,
        )
        assert isinstance(monitoring.current_price.amount, Decimal)
        assert monitoring.current_price.amount == Decimal("1000")
        assert monitoring.availability_status == AvailabilityStatus.IN_STOCK


class TestConversationState:
    def test_defaults(self):
        state = ConversationState(telegram_user_id="123")
        assert state.step == ConversationStep.IDLE
        assert state.context == {}
        assert state.ttl is None

    def test_custom_step_and_context(self):
        state = ConversationState(
            telegram_user_id="123",
            step=ConversationStep.AWAITING_SHOP_URLS,
            context={"item_name": "PlayStation 5"},
            ttl=1800,
        )
        assert state.step == ConversationStep.AWAITING_SHOP_URLS
        assert state.context["item_name"] == "PlayStation 5"
        assert state.ttl == 1800
