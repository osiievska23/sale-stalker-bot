from shared.models import Monitoring, Price
from daily_monitor.price_diff import ChangeType, PriceChangeEvent
from daily_monitor.notifier import format_notification


def make_monitoring(shop_name: str = "Rozetka") -> Monitoring:
    return Monitoring(
        shop_id="s1",
        item_id="i1",
        telegram_user_id="u1",
        shop_name=shop_name,
        product_url="https://rozetka.com.ua/product",
    )


def make_event(
    change_type: ChangeType,
    old_price: Price | None = None,
    new_price: Price | None = None,
    shop_name: str = "Rozetka",
) -> PriceChangeEvent:
    return PriceChangeEvent(
        change_type=change_type,
        old_price=old_price,
        new_price=new_price,
        shop=make_monitoring(shop_name),
    )


class TestFormatNotification:
    def test_price_down_contains_emoji_item_shop_prices_diff(self):
        event = make_event(
            ChangeType.PRICE_DOWN,
            old_price=Price(amount="1000", currency="UAH"),
            new_price=Price(amount="800", currency="UAH"),
        )
        msg = format_notification(event, "PlayStation 5")
        assert "📉" in msg
        assert "PlayStation 5" in msg
        assert "Rozetka" in msg
        assert "1000" in msg
        assert "800" in msg
        assert "200" in msg  # diff = 1000 - 800

    def test_price_up_contains_emoji_item_shop_prices_diff(self):
        event = make_event(
            ChangeType.PRICE_UP,
            old_price=Price(amount="800", currency="UAH"),
            new_price=Price(amount="1000", currency="UAH"),
        )
        msg = format_notification(event, "PlayStation 5")
        assert "📈" in msg
        assert "PlayStation 5" in msg
        assert "Rozetka" in msg
        assert "800" in msg
        assert "1000" in msg
        assert "200" in msg  # diff = 1000 - 800

    def test_out_of_stock_contains_emoji_item_shop(self):
        event = make_event(ChangeType.OUT_OF_STOCK)
        msg = format_notification(event, "PlayStation 5")
        assert "❌" in msg
        assert "PlayStation 5" in msg
        assert "Rozetka" in msg
        assert "out of stock" in msg.lower()

    def test_back_in_stock_contains_emoji_item_shop(self):
        event = make_event(ChangeType.BACK_IN_STOCK)
        msg = format_notification(event, "PlayStation 5")
        assert "✅" in msg
        assert "PlayStation 5" in msg
        assert "Rozetka" in msg
        assert "back in stock" in msg.lower()

    def test_no_change_returns_empty_string(self):
        event = make_event(ChangeType.NO_CHANGE)
        assert format_notification(event, "PlayStation 5") == ""

    def test_shop_name_appears_in_price_down(self):
        event = make_event(
            ChangeType.PRICE_DOWN,
            old_price=Price(amount="500", currency="UAH"),
            new_price=Price(amount="450", currency="UAH"),
            shop_name="Comfy",
        )
        msg = format_notification(event, "Headphones")
        assert "Comfy" in msg

    def test_item_name_appears_in_out_of_stock(self):
        event = make_event(ChangeType.OUT_OF_STOCK, shop_name="Epicentr")
        assert "Nintendo Switch" in format_notification(event, "Nintendo Switch")
