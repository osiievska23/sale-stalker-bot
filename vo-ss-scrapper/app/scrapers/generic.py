from __future__ import annotations

import gc
import logging
import re
from urllib.parse import urlparse

log = logging.getLogger(__name__)

import httpx
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception

from app.models import AvailabilityStatus, Price

from .base import (
    HTTPX_HEADERS,
    SCHEMA_AVAILABILITY,
    ScrapedProduct,
    clean,
    extract_availability_static,
    extract_name_static,
    extract_price_static,
    is_challenge_page,
    parse_price,
)

# Domains that are known to block httpx — skip the fast pass entirely.
PLAYWRIGHT_REQUIRED = frozenset({
    "bt.rozetka.com.ua",
    "rozetka.com.ua",
    "kronas.com.ua",
    "www.foxtrot.com.ua",
    "foxtrot.com.ua",
    "mega-mattress.com",
})

# Site-specific CSS price selectors for the Playwright pass.
# Only needed when the generic extraction chain (OG meta / itemprop / JSON-LD / datalayer)
# is insufficient for a site.
SITE_SELECTORS: dict[str, str] = {
    "bt.rozetka.com.ua": ".product-price__big",
    "rozetka.com.ua": ".product-price__big",
}

_browser: Browser | None = None
_playwright = None


def is_browser_connected() -> bool:
    return _browser is not None and _browser.is_connected()


async def _get_browser() -> Browser:
    global _browser, _playwright
    if _browser is None or not _browser.is_connected():
        _playwright = await async_playwright().__aenter__()
        _browser = await _playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
    return _browser


async def close_browser() -> None:
    global _browser, _playwright
    if _browser is not None:
        await _browser.close()
        _browser = None
    if _playwright is not None:
        await _playwright.stop()
        _playwright = None
        # Playwright stops its Node.js subprocess via asyncio, which schedules
        # transport cleanup with call_soon(). Give the loop a chance to drain
        # those callbacks, then force-GC any remaining transport objects while
        # the loop is still open so their __del__ doesn't fire on a closed loop.
        import asyncio
        await asyncio.sleep(0.25)
        gc.collect()
        await asyncio.sleep(0)


def _domain(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def _shop_label(url: str) -> str:
    host = urlparse(url).hostname or url
    return host.removeprefix("www.").split(".")[0].capitalize()


def _should_retry(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 503)
    return isinstance(exc, (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError))


class GenericScraper:
    """
    Two-pass scraper:
      Pass 1 — httpx (fast, ~2s):  skipped for PLAYWRIGHT_REQUIRED domains
      Pass 2 — Playwright (~15-30s): used when httpx is blocked or returns no price

    Price extraction chain (same for both passes):
      1. Site-specific CSS selector  (SITE_SELECTORS lookup)
      2. OG meta  product:price:amount
      3. itemprop="price"  (excluding <s> strikethrough elements)
      4. JSON-LD  "price" field
      5. Analytics datalayer  "price" in any <script> tag
    """

    # ── httpx pass ────────────────────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=4),
        retry=retry_if_exception(_should_retry),
        reraise=True,
    )
    async def _fetch(self, url: str) -> str:
        async with httpx.AsyncClient(
            headers=HTTPX_HEADERS, follow_redirects=True, timeout=20,
        ) as client:
            resp = await client.get(url)
            if resp.status_code == 403:
                log.warning("httpx_403", extra={"action": "httpx_403", "url": url})
                resp.raise_for_status()
            resp.raise_for_status()
            return resp.text

    async def _try_httpx(self, url: str, css_class: str | None) -> ScrapedProduct | None:
        log.debug("httpx_pass", extra={"action": "httpx_pass", "url": url})
        try:
            html = await self._fetch(url)
        except Exception as exc:
            log.debug("httpx_failed: %s", exc, extra={"action": "httpx_failed", "url": url})
            return None

        if is_challenge_page(html):
            log.debug("challenge_page_detected", extra={"action": "challenge_page_detected", "url": url})
            return None

        price = extract_price_static(html, css_class)
        if not price:
            log.debug("httpx_no_price", extra={"action": "httpx_no_price", "url": url})
            return None

        log.info("httpx_scraped", extra={"action": "httpx_scraped", "url": url})
        return ScrapedProduct(
            shop_name=_shop_label(url),
            product_name=extract_name_static(html),
            price=price,
            availability=extract_availability_static(html),
        )

    # ── Playwright pass ───────────────────────────────────────────────────────

    async def _browser_price(self, page: Page, css_class: str | None) -> Price | None:
        # 1. Site-specific CSS
        if css_class:
            try:
                el = await page.query_selector(css_class)
                if el:
                    p = parse_price(clean(await el.inner_text()))
                    if p:
                        return p
            except Exception:
                pass

        # 2. OG meta
        try:
            el = await page.query_selector("meta[property='product:price:amount']")
            if el:
                p = parse_price(clean(await el.get_attribute("content")))
                if p:
                    return p
        except Exception:
            pass

        # 3. itemprop (skip <s> elements)
        try:
            raw = await page.evaluate("""
                () => {
                    for (const el of document.querySelectorAll("[itemprop='price']")) {
                        if (!el.closest('s')) {
                            return el.getAttribute('content') || el.innerText.trim() || null;
                        }
                    }
                    return null;
                }
            """)
            if raw:
                p = parse_price(clean(raw))
                if p:
                    return p
        except Exception:
            pass

        # 4. JSON-LD
        try:
            blocks = await page.eval_on_selector_all(
                "script[type='application/ld+json']",
                "els => els.map(e => e.textContent)",
            )
            for block in blocks:
                m = re.search(r'"price"\s*:\s*"?([0-9][0-9\s.,]*)"?', block or "")
                if m:
                    p = parse_price(clean(m.group(1)))
                    if p:
                        return p
        except Exception:
            pass

        # 5. Datalayer
        try:
            html = await page.content()
            m = re.search(r'"price"\s*:\s*"([0-9][0-9.]*)"', html)
            if m:
                p = parse_price(clean(m.group(1)))
                if p:
                    return p
        except Exception:
            pass

        return None

    async def _browser_availability(self, page: Page) -> AvailabilityStatus:
        try:
            blocks = await page.eval_on_selector_all(
                "script[type='application/ld+json']",
                "els => els.map(e => e.textContent)",
            )
            for block in blocks:
                m = re.search(r'"availability"\s*:\s*"([^"]+)"', block or "")
                if m:
                    return SCHEMA_AVAILABILITY.get(m.group(1).strip(), AvailabilityStatus.UNKNOWN)
        except Exception:
            pass
        return AvailabilityStatus.IN_STOCK

    async def _try_playwright(self, url: str, css_class: str | None) -> ScrapedProduct:
        log.info("playwright_pass", extra={"action": "playwright_pass", "url": url})
        shop = _shop_label(url)
        browser = await _get_browser()
        context: BrowserContext = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="uk-UA",
            viewport={"width": 1280, "height": 800},
        )
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="load", timeout=30_000)
            html = await page.content()

            if is_challenge_page(html):
                log.warning("playwright_challenge_page", extra={"action": "playwright_challenge_page", "url": url})
                return ScrapedProduct(shop_name=shop, product_name=None, price=None,
                                      availability=AvailabilityStatus.UNKNOWN)

            price = await self._browser_price(page, css_class)
            name = None
            try:
                el = await page.query_selector("h1")
                if el:
                    name = (await el.inner_text()).strip() or None
            except Exception:
                name = extract_name_static(html)

            availability = await self._browser_availability(page) if price else AvailabilityStatus.UNKNOWN

            if price:
                log.info("playwright_scraped", extra={"action": "playwright_scraped", "url": url})
            else:
                log.warning("playwright_no_price", extra={"action": "playwright_no_price", "url": url})

            return ScrapedProduct(shop_name=shop, product_name=name, price=price,
                                  availability=availability)
        finally:
            await context.close()

    # ── Public interface ──────────────────────────────────────────────────────

    async def scrape(self, url: str) -> ScrapedProduct:
        domain = _domain(url)
        css_class = SITE_SELECTORS.get(domain)

        if domain not in PLAYWRIGHT_REQUIRED:
            result = await self._try_httpx(url, css_class)
            if result:
                return result
            log.info("httpx_fallback_to_playwright", extra={"action": "httpx_fallback_to_playwright", "url": url})

        return await self._try_playwright(url, css_class)
