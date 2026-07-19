from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlparse

from shared.models import AvailabilityStatus, Price


@dataclass
class ScrapedProduct:
    shop_name: str
    product_name: str | None
    price: Price | None
    availability: AvailabilityStatus


def is_safe_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        if not parsed.hostname:
            return False
        for _, _, _, _, addr in socket.getaddrinfo(parsed.hostname, None):
            ip = ipaddress.ip_address(addr[0])
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                return False
        return True
    except Exception:
        return False


SCHEMA_AVAILABILITY: dict[str, AvailabilityStatus] = {
    "https://schema.org/InStock": AvailabilityStatus.IN_STOCK,
    "https://schema.org/OutOfStock": AvailabilityStatus.OUT_OF_STOCK,
    "https://schema.org/PreOrder": AvailabilityStatus.IN_STOCK,
    "https://schema.org/Discontinued": AvailabilityStatus.OUT_OF_STOCK,
}

HTTPX_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def clean(value: str | None) -> str | None:
    if not value:
        return None
    return value.strip().rstrip(",") or None


def parse_price(raw: str | None) -> Price | None:
    if not raw:
        return None
    cleaned = re.sub(r"[\s\xa0]", "", raw).replace(",", ".")
    m = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not m:
        return None
    try:
        return Price(amount=Decimal(m.group()), currency="UAH")
    except Exception:
        return None


def is_challenge_page(html: str) -> bool:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = (title_m.group(1) if title_m else "").strip().lower()
    if "just a moment" in title and len(html) < 50_000:
        return True
    if len(html) < 15_000 and "challenge" in html.lower():
        return True
    return False


def extract_price_static(html: str, css_class: str | None = None) -> Price | None:
    """
    Extraction chain for static HTML (same order used by both passes):
      1. CSS class match via regex (if css_class provided)
      2. OG meta  product:price:amount
      3. itemprop="price"  (excluding <s> strikethrough)
      4. JSON-LD  "price" field
      5. Analytics datalayer  "price" in any script tag
    """
    # 1. CSS class rough-match
    if css_class:
        cls = re.escape(css_class.lstrip("."))
        m = re.search(
            r'class="[^"]*' + cls + r'[^"]*"[^>]*>\s*([0-9][0-9\s\xa0,.]*)',
            html, re.I,
        )
        if m:
            p = parse_price(clean(m.group(1)))
            if p:
                return p

    # 2. OG meta
    m = re.search(
        r"<meta[^>]+property=[\"']product:price:amount[\"'][^>]+content=[\"']([^\"']+)",
        html, re.I,
    ) or re.search(
        r"content=[\"']([^\"']+)[\"'][^>]+property=[\"']product:price:amount[\"']",
        html, re.I,
    )
    if m:
        p = parse_price(clean(m.group(1)))
        if p:
            return p

    # 3. itemprop="price" — strip <s>…</s> to avoid crossed-out old prices
    html_no_s = re.sub(r"<s\b[^>]*>.*?</s>", "", html, flags=re.S | re.I)
    m = re.search(r'itemprop=["\']price["\'][^>]+content=["\']([^"\']+)', html_no_s, re.I) or \
        re.search(r'content=["\']([^"\']+)["\'][^>]*itemprop=["\']price["\']', html_no_s, re.I)
    if m:
        p = parse_price(clean(m.group(1)))
        if p:
            return p

    # 4. JSON-LD
    for block in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html, re.I | re.S,
    ):
        mm = re.search(r'"price"\s*:\s*"?([0-9][0-9\s.,]*)"?', block)
        if mm:
            p = parse_price(clean(mm.group(1)))
            if p:
                return p

    # 5. Datalayer
    m = re.search(r'"price"\s*:\s*"([0-9][0-9.]*)"', html)
    if m:
        p = parse_price(clean(m.group(1)))
        if p:
            return p

    return None


def extract_name_static(html: str) -> str | None:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if m:
        text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        return text or None
    return None


def extract_availability_static(html: str) -> AvailabilityStatus:
    for block in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html, re.I | re.S,
    ):
        m = re.search(r'"availability"\s*:\s*"([^"]+)"', block)
        if m:
            return SCHEMA_AVAILABILITY.get(m.group(1).strip(), AvailabilityStatus.UNKNOWN)
    return AvailabilityStatus.UNKNOWN
