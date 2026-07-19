from decimal import Decimal
from unittest.mock import patch

import pytest

from daily_monitor.scrapers.base import (
    extract_availability_static,
    extract_name_static,
    extract_price_static,
    is_challenge_page,
    is_safe_url,
    parse_price,
)
from shared.models import AvailabilityStatus


class TestIsSafeUrl:
    def test_loopback_ip(self):
        assert is_safe_url("http://127.0.0.1/path") is False

    def test_private_ip_class_a(self):
        assert is_safe_url("http://10.0.0.1/path") is False

    def test_private_ip_class_c(self):
        assert is_safe_url("http://192.168.1.100/path") is False

    def test_link_local_ip(self):
        assert is_safe_url("http://169.254.1.1/path") is False

    def test_localhost_hostname(self):
        assert is_safe_url("http://localhost/path") is False

    def test_ftp_scheme_rejected(self):
        assert is_safe_url("ftp://example.com/path") is False

    def test_file_scheme_rejected(self):
        assert is_safe_url("file:///etc/passwd") is False

    def test_no_scheme_rejected(self):
        assert is_safe_url("example.com/path") is False

    def test_empty_string_rejected(self):
        assert is_safe_url("") is False

    def test_valid_public_https_url(self):
        # Mock DNS to avoid network calls in unit tests
        with patch(
            "daily_monitor.scrapers.base.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 0))],
        ):
            assert is_safe_url("https://example.com/product/123") is True

    def test_valid_public_http_url(self):
        with patch(
            "daily_monitor.scrapers.base.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 0))],
        ):
            assert is_safe_url("http://example.com/product") is True


class TestParsePriceFunction:
    def test_plain_number(self):
        p = parse_price("1234")
        assert p is not None
        assert p.amount == Decimal("1234")
        assert p.currency == "UAH"

    def test_decimal_price(self):
        p = parse_price("1234.56")
        assert p is not None
        assert p.amount == Decimal("1234.56")

    def test_price_with_spaces(self):
        p = parse_price("1 234 ₴")
        assert p is not None
        assert p.amount == Decimal("1234")

    def test_price_with_comma_decimal(self):
        p = parse_price("1 234,56")
        assert p is not None
        assert p.amount == Decimal("1234.56")

    def test_none_returns_none(self):
        assert parse_price(None) is None

    def test_empty_string_returns_none(self):
        assert parse_price("") is None

    def test_non_numeric_returns_none(self):
        assert parse_price("немає ціни") is None


class TestExtractPriceStatic:
    def test_og_meta_tag(self):
        html = '<meta property="product:price:amount" content="1999.00" />'
        p = extract_price_static(html)
        assert p is not None
        assert p.amount == Decimal("1999.00")

    def test_og_meta_tag_reversed_attribute_order(self):
        html = '<meta content="599" property="product:price:amount" />'
        p = extract_price_static(html)
        assert p is not None
        assert p.amount == Decimal("599")

    def test_itemprop_price_content_attr(self):
        html = '<span itemprop="price" content="850.00">850 грн</span>'
        p = extract_price_static(html)
        assert p is not None
        assert p.amount == Decimal("850.00")

    def test_json_ld_price(self):
        html = (
            '<script type="application/ld+json">'
            '{"@type": "Product", "name": "Test", "price": "3299"}'
            "</script>"
        )
        p = extract_price_static(html)
        assert p is not None
        assert p.amount == Decimal("3299")

    def test_datalayer_price(self):
        html = '<script>dataLayer.push({"event": "view", "price": "450.00"})</script>'
        p = extract_price_static(html)
        assert p is not None
        assert p.amount == Decimal("450.00")

    def test_strikethrough_price_excluded(self):
        # Old crossed-out price in <s> must not be returned; real price via itemprop wins.
        html = """
        <s class="old-price"><span itemprop="price" content="1980">1 980 грн</span></s>
        <span itemprop="price" content="990">990 грн</span>
        """
        p = extract_price_static(html)
        assert p is not None
        assert p.amount == Decimal("990"), (
            f"Strikethrough regression: expected 990 but got {p.amount}"
        )

    def test_no_price_returns_none(self):
        html = "<html><body><h1>Product</h1></body></html>"
        assert extract_price_static(html) is None

    def test_css_class_selector(self):
        html = '<span class="product-price__big">27 577 грн</span>'
        p = extract_price_static(html, css_class=".product-price__big")
        assert p is not None
        assert p.amount == Decimal("27577")


class TestExtractNameStatic:
    def test_h1_tag(self):
        html = "<html><body><h1>My Awesome Product</h1></body></html>"
        assert extract_name_static(html) == "My Awesome Product"

    def test_h1_with_inner_tags_stripped(self):
        html = "<h1><span>Product</span> Name</h1>"
        assert extract_name_static(html) == "Product Name"

    def test_no_h1_returns_none(self):
        html = "<html><body><h2>Not h1</h2></body></html>"
        assert extract_name_static(html) is None


class TestExtractAvailabilityStatic:
    def test_in_stock(self):
        html = (
            '<script type="application/ld+json">'
            '{"availability": "https://schema.org/InStock"}'
            "</script>"
        )
        assert extract_availability_static(html) == AvailabilityStatus.IN_STOCK

    def test_out_of_stock(self):
        html = (
            '<script type="application/ld+json">'
            '{"availability": "https://schema.org/OutOfStock"}'
            "</script>"
        )
        assert extract_availability_static(html) == AvailabilityStatus.OUT_OF_STOCK

    def test_preorder_counts_as_in_stock(self):
        html = (
            '<script type="application/ld+json">'
            '{"availability": "https://schema.org/PreOrder"}'
            "</script>"
        )
        assert extract_availability_static(html) == AvailabilityStatus.IN_STOCK

    def test_no_json_ld_returns_unknown(self):
        html = "<html><body><p>No structured data</p></body></html>"
        assert extract_availability_static(html) == AvailabilityStatus.UNKNOWN


class TestIsChallengePage:
    def test_cloudflare_challenge(self):
        html = "<html><head><title>Just a moment...</title></head><body>challenge</body></html>"
        assert is_challenge_page(html) is True

    def test_normal_page(self):
        html = "<html><head><title>Product Page</title></head><body>" + "x" * 20_000 + "</body></html>"
        assert is_challenge_page(html) is False

    def test_short_page_with_challenge_keyword(self):
        html = "<html><head><title>Security check</title></head><body>challenge verification</body></html>"
        assert is_challenge_page(html) is True
