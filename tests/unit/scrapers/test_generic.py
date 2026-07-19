from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from daily_monitor.scrapers.base import ScrapedProduct
from daily_monitor.scrapers.generic import PLAYWRIGHT_REQUIRED, GenericScraper
from shared.models import AvailabilityStatus, Price

_HTML_WITH_PRICE = """
<html>
<head>
  <meta property="product:price:amount" content="1999.00" />
  <title>Shop Product</title>
</head>
<body><h1>My Test Product</h1></body>
</html>
"""

_CHALLENGE_HTML = (
    "<html><head><title>Just a moment...</title></head>"
    "<body>challenge</body></html>"
)


def _mock_http_client(response_text: str, status: int = 200):
    """Return a mocked httpx.AsyncClient context manager that yields the given response."""
    mock_resp = MagicMock()
    mock_resp.text = response_text
    mock_resp.status_code = status
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    return mock_client


class TestGenericScraper:
    async def test_httpx_success_returns_product(self):
        """Non-PLAYWRIGHT_REQUIRED domain with a valid response → product returned without Playwright."""
        scraper = GenericScraper()
        mock_client = _mock_http_client(_HTML_WITH_PRICE)

        with patch("httpx.AsyncClient", return_value=mock_client):
            with patch.object(scraper, "_try_playwright", new_callable=AsyncMock) as mock_pw:
                result = await scraper.scrape("https://testshop.example.com/product/1")

        assert result.price is not None
        assert result.price.amount == Decimal("1999.00")
        assert result.product_name == "My Test Product"
        mock_pw.assert_not_called()

    async def test_challenge_page_falls_through_to_playwright(self):
        """httpx returns a Cloudflare challenge page → _try_playwright is called."""
        scraper = GenericScraper()
        mock_client = _mock_http_client(_CHALLENGE_HTML)
        playwright_result = ScrapedProduct(
            shop_name="Testshop",
            product_name="Product",
            price=Price(amount="999", currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )

        with patch("httpx.AsyncClient", return_value=mock_client):
            with patch.object(
                scraper, "_try_playwright", new_callable=AsyncMock, return_value=playwright_result
            ) as mock_pw:
                result = await scraper.scrape("https://testshop.example.com/product/1")

        mock_pw.assert_called_once()
        assert result is playwright_result

    async def test_httpx_error_falls_through_to_playwright(self):
        """httpx raises an exception → _try_playwright is called as fallback."""
        import httpx

        scraper = GenericScraper()
        playwright_result = ScrapedProduct(
            shop_name="Testshop",
            product_name="Product",
            price=Price(amount="500", currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.ConnectError("connection refused"))
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient", return_value=mock_client):
            with patch.object(
                scraper, "_try_playwright", new_callable=AsyncMock, return_value=playwright_result
            ) as mock_pw:
                result = await scraper.scrape("https://testshop.example.com/product/1")

        mock_pw.assert_called_once()
        assert result is playwright_result

    async def test_playwright_required_domain_skips_httpx(self):
        """Domains in PLAYWRIGHT_REQUIRED skip the httpx pass entirely."""
        scraper = GenericScraper()
        playwright_result = ScrapedProduct(
            shop_name="Rozetka",
            product_name="Gaming Chair",
            price=Price(amount="27577", currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )

        with patch("httpx.AsyncClient") as mock_client_cls:
            with patch.object(
                scraper, "_try_playwright", new_callable=AsyncMock, return_value=playwright_result
            ) as mock_pw:
                result = await scraper.scrape("https://rozetka.com.ua/product/123")

        mock_client_cls.assert_not_called()
        mock_pw.assert_called_once()
        assert result is playwright_result

    def test_playwright_required_contains_expected_domains(self):
        assert "rozetka.com.ua" in PLAYWRIGHT_REQUIRED
        assert "kronas.com.ua" in PLAYWRIGHT_REQUIRED
        assert "foxtrot.com.ua" in PLAYWRIGHT_REQUIRED
