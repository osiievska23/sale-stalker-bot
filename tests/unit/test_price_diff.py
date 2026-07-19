from decimal import Decimal

from shared.models import AvailabilityStatus, Monitoring, Price
from daily_monitor.scrapers.base import ScrapedProduct
from daily_monitor.price_diff import ChangeType, diff_price


def make_monitoring(
    price: Price | None = None,
    availability: AvailabilityStatus = AvailabilityStatus.IN_STOCK,
    shop_name: str = "TestShop",
) -> Monitoring:
    return Monitoring(
        shop_id="s1",
        item_id="i1",
        telegram_user_id="u1",
        shop_name=shop_name,
        product_url="https://example.com/product",
        current_price=price,
        availability_status=availability,
    )


def make_scraped(
    price: Price | None = None,
    availability: AvailabilityStatus = AvailabilityStatus.IN_STOCK,
) -> ScrapedProduct:
    return ScrapedProduct(
        shop_name="TestShop",
        product_name="Test Product",
        price=price,
        availability=availability,
    )


class TestDiffPrice:
    def test_same_price_no_change(self):
        old = make_monitoring(Price(amount="100", currency="UAH"))
        new = make_scraped(Price(amount="100", currency="UAH"))
        assert diff_price(old, new).change_type == ChangeType.NO_CHANGE

    def test_price_dropped_decimal_exact(self):
        old = make_monitoring(Price(amount="1000", currency="UAH"))
        new = make_scraped(Price(amount="900", currency="UAH"))
        event = diff_price(old, new)
        assert event.change_type == ChangeType.PRICE_DOWN
        assert event.old_price.amount == Decimal("1000")
        assert event.new_price.amount == Decimal("900")

    def test_price_raised(self):
        old = make_monitoring(Price(amount="900", currency="UAH"))
        new = make_scraped(Price(amount="1000", currency="UAH"))
        event = diff_price(old, new)
        assert event.change_type == ChangeType.PRICE_UP
        assert event.old_price.amount == Decimal("900")
        assert event.new_price.amount == Decimal("1000")

    def test_in_stock_to_out_of_stock(self):
        old = make_monitoring(
            Price(amount="500", currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )
        new = make_scraped(
            Price(amount="500", currency="UAH"),
            availability=AvailabilityStatus.OUT_OF_STOCK,
        )
        assert diff_price(old, new).change_type == ChangeType.OUT_OF_STOCK

    def test_out_of_stock_to_in_stock(self):
        old = make_monitoring(
            Price(amount="500", currency="UAH"),
            availability=AvailabilityStatus.OUT_OF_STOCK,
        )
        new = make_scraped(
            Price(amount="500", currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )
        assert diff_price(old, new).change_type == ChangeType.BACK_IN_STOCK

    def test_currency_mismatch_no_change(self):
        old = make_monitoring(Price(amount="100", currency="UAH"))
        new = make_scraped(Price(amount="50", currency="USD"))
        assert diff_price(old, new).change_type == ChangeType.NO_CHANGE

    def test_old_price_none_no_change(self):
        old = make_monitoring(price=None)
        new = make_scraped(Price(amount="100", currency="UAH"))
        assert diff_price(old, new).change_type == ChangeType.NO_CHANGE

    def test_new_price_none_no_change(self):
        old = make_monitoring(Price(amount="100", currency="UAH"))
        new = make_scraped(price=None)
        assert diff_price(old, new).change_type == ChangeType.NO_CHANGE

    def test_both_prices_none_no_change(self):
        old = make_monitoring(price=None)
        new = make_scraped(price=None)
        assert diff_price(old, new).change_type == ChangeType.NO_CHANGE

    def test_decimal_01_plus_02_no_false_alert(self):
        # float 0.1 + 0.2 == 0.30000000000000004, which would fire PRICE_UP vs 0.3.
        # Decimal arithmetic is exact: Decimal("0.1") + Decimal("0.2") == Decimal("0.3").
        old = make_monitoring(Price(amount="0.3", currency="UAH"))
        computed = Decimal("0.1") + Decimal("0.2")  # Decimal("0.3") exactly
        new = make_scraped(Price(amount=str(computed), currency="UAH"))
        assert diff_price(old, new).change_type == ChangeType.NO_CHANGE

    def test_event_carries_shop_reference(self):
        monitoring = make_monitoring(Price(amount="100", currency="UAH"), shop_name="Rozetka")
        event = diff_price(monitoring, make_scraped(Price(amount="90", currency="UAH")))
        assert event.shop is monitoring
