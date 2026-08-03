from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException

from app.config import settings
from app.models import ScrapedProduct
from app.schemas import (
    BatchScrapeRequest,
    BatchScrapeResponse,
    HealthResponse,
    PriceOut,
    ScrapeRequest,
    ScrapeResult,
    ScrapeStatus,
)
from app.scrapers.generic import GenericScraper, close_browser, is_browser_connected
from app.url_safety import is_safe_url

log = logging.getLogger(__name__)

scraper = GenericScraper()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_browser()


app = FastAPI(title="vo-ss-scrapper", lifespan=lifespan)


async def require_auth(authorization: str | None = Header(default=None)) -> None:
    expected = f"Bearer {settings.SCRAPER_AUTH_TOKEN}"
    if not settings.SCRAPER_AUTH_TOKEN or authorization != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing bearer token")


def _to_result(url: str, product: ScrapedProduct) -> ScrapeResult:
    if product.price is None:
        return ScrapeResult(
            url=url,
            status=ScrapeStatus.ERROR,
            shop_name=product.shop_name,
            product_name=product.product_name,
            price=None,
            availability=product.availability.value,
            error_message="No price found",
        )
    return ScrapeResult(
        url=url,
        status=ScrapeStatus.OK,
        shop_name=product.shop_name,
        product_name=product.product_name,
        price=PriceOut(amount=str(product.price.amount), currency=product.price.currency),
        availability=product.availability.value,
    )


async def _scrape_one(url: str) -> ScrapeResult:
    if not is_safe_url(url):
        return ScrapeResult(url=url, status=ScrapeStatus.ERROR, error_message="Unsafe or invalid URL")
    try:
        product = await scraper.scrape(url)
    except Exception as exc:
        log.warning("scrape_failed: %s", exc, extra={"action": "scrape_failed", "url": url})
        return ScrapeResult(url=url, status=ScrapeStatus.ERROR, error_message=str(exc))
    return _to_result(url, product)


@app.post("/scrape", response_model=ScrapeResult, dependencies=[Depends(require_auth)])
async def scrape(request: ScrapeRequest) -> ScrapeResult:
    return await _scrape_one(request.url)


@app.post("/scrape/batch", response_model=BatchScrapeResponse, dependencies=[Depends(require_auth)])
async def scrape_batch(request: BatchScrapeRequest) -> BatchScrapeResponse:
    sem = asyncio.Semaphore(settings.SCRAPE_CONCURRENCY)

    async def _bounded(url: str) -> ScrapeResult:
        async with sem:
            return await _scrape_one(url)

    results = await asyncio.gather(*[_bounded(url) for url in request.urls])
    return BatchScrapeResponse(results=list(results))


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", browser_connected=is_browser_connected())
