from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app
from app.models import AvailabilityStatus, Price, ScrapedProduct

AUTH_HEADERS = {"Authorization": "Bearer test-token"}


@pytest.fixture(autouse=True)
def _auth_token(monkeypatch):
    monkeypatch.setattr(settings, "SCRAPER_AUTH_TOKEN", "test-token")


async def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class TestScrapeEndpoint:
    async def test_missing_auth_returns_401(self):
        async with await _client() as client:
            resp = await client.post("/scrape", json={"url": "https://example.com/p"})
        assert resp.status_code == 401

    async def test_wrong_token_returns_401(self):
        async with await _client() as client:
            resp = await client.post(
                "/scrape", json={"url": "https://example.com/p"},
                headers={"Authorization": "Bearer wrong"},
            )
        assert resp.status_code == 401

    async def test_successful_scrape_returns_ok(self):
        product = ScrapedProduct(
            shop_name="Example",
            product_name="Widget",
            price=Price(amount=Decimal("199.99"), currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )
        with patch("app.main.scraper.scrape", new=AsyncMock(return_value=product)):
            async with await _client() as client:
                resp = await client.post(
                    "/scrape", json={"url": "https://example.com/p"}, headers=AUTH_HEADERS,
                )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "OK"
        assert body["price"] == {"amount": "199.99", "currency": "UAH"}
        assert body["shop_name"] == "Example"

    async def test_no_price_found_returns_error_status_with_200(self):
        product = ScrapedProduct(
            shop_name="Example", product_name=None, price=None,
            availability=AvailabilityStatus.UNKNOWN,
        )
        with patch("app.main.scraper.scrape", new=AsyncMock(return_value=product)):
            async with await _client() as client:
                resp = await client.post(
                    "/scrape", json={"url": "https://example.com/p"}, headers=AUTH_HEADERS,
                )
        assert resp.status_code == 200
        assert resp.json()["status"] == "ERROR"

    async def test_unsafe_url_returns_error_status(self):
        async with await _client() as client:
            resp = await client.post(
                "/scrape", json={"url": "http://127.0.0.1/p"}, headers=AUTH_HEADERS,
            )
        assert resp.status_code == 200
        assert resp.json()["status"] == "ERROR"

    async def test_scraper_exception_returns_error_status(self):
        with patch("app.main.scraper.scrape", new=AsyncMock(side_effect=RuntimeError("boom"))):
            async with await _client() as client:
                resp = await client.post(
                    "/scrape", json={"url": "https://example.com/p"}, headers=AUTH_HEADERS,
                )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ERROR"
        assert "boom" in body["error_message"]


class TestBatchScrapeEndpoint:
    async def test_mixed_results_one_failure_does_not_fail_batch(self):
        good = ScrapedProduct(
            shop_name="Good", product_name="A",
            price=Price(amount=Decimal("10"), currency="UAH"),
            availability=AvailabilityStatus.IN_STOCK,
        )

        async def _scrape(url: str):
            if "bad" in url:
                raise RuntimeError("scrape failed")
            return good

        with patch("app.main.scraper.scrape", new=AsyncMock(side_effect=_scrape)):
            async with await _client() as client:
                resp = await client.post(
                    "/scrape/batch",
                    json={"urls": ["https://example.com/good", "https://example.com/bad"]},
                    headers=AUTH_HEADERS,
                )
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert results[0]["status"] == "OK"
        assert results[1]["status"] == "ERROR"


class TestHealthEndpoint:
    async def test_health_no_auth_required(self):
        async with await _client() as client:
            resp = await client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
