from __future__ import annotations

import httpx
from pydantic import BaseModel

from shared.config import get_scraper_auth_token, settings
from shared.models import AvailabilityStatus, Price


class ScraperUnavailableError(Exception):
    """Transport-level failure: connection error, timeout, or 5xx from the scraper."""


class ScrapeFailedError(Exception):
    """Scraper responded 200 with status=ERROR — deterministic, not retry-worthy."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ScrapedProduct(BaseModel):
    shop_name: str
    product_name: str | None = None
    price: Price | None = None
    availability: AvailabilityStatus = AvailabilityStatus.UNKNOWN


def _headers() -> dict:
    return {"Authorization": f"Bearer {get_scraper_auth_token()}"}


def result_to_scraped_product(result: dict) -> ScrapedProduct:
    price = None
    if result.get("price"):
        price = Price(amount=result["price"]["amount"], currency=result["price"]["currency"])
    return ScrapedProduct(
        shop_name=result.get("shop_name") or "",
        product_name=result.get("product_name"),
        price=price,
        availability=AvailabilityStatus(result.get("availability", "UNKNOWN")),
    )


async def scrape_url(url: str, *, timeout: float | None = None) -> ScrapedProduct:
    timeout = timeout if timeout is not None else settings.SCRAPER_HTTP_TIMEOUT_SECONDS
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{settings.SCRAPER_BASE_URL}/scrape",
                json={"url": url},
                headers=_headers(),
            )
            resp.raise_for_status()
            result = resp.json()
    except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError, httpx.RemoteProtocolError) as exc:
        raise ScraperUnavailableError(str(exc)) from exc

    if result.get("status") == "ERROR":
        raise ScrapeFailedError(result.get("error_message") or "Scrape failed")

    return result_to_scraped_product(result)


async def scrape_urls_batch(urls: list[str], *, timeout: float | None = None) -> list[dict]:
    timeout = timeout if timeout is not None else settings.SCRAPER_BATCH_HTTP_TIMEOUT_SECONDS
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{settings.SCRAPER_BASE_URL}/scrape/batch",
                json={"urls": urls},
                headers=_headers(),
            )
            resp.raise_for_status()
            return resp.json()["results"]
    except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError, httpx.RemoteProtocolError) as exc:
        raise ScraperUnavailableError(str(exc)) from exc
