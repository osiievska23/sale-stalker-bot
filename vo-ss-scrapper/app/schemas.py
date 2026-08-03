from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class PriceOut(BaseModel):
    amount: str
    currency: str


class ScrapeStatus(str, Enum):
    OK = "OK"
    ERROR = "ERROR"


class ScrapeRequest(BaseModel):
    url: str


class ScrapeResult(BaseModel):
    url: str
    status: ScrapeStatus
    shop_name: str | None = None
    product_name: str | None = None
    price: PriceOut | None = None
    availability: str = "UNKNOWN"
    error_message: str | None = None


class BatchScrapeRequest(BaseModel):
    urls: list[str]


class BatchScrapeResponse(BaseModel):
    results: list[ScrapeResult]


class HealthResponse(BaseModel):
    status: str
    browser_connected: bool
