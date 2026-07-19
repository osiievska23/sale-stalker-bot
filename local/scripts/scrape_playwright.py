#!/usr/bin/env python3
"""
Two-pass scraper: httpx (fast, ~2s) -> Playwright (fallback, ~20s).

Pass 1 - httpx: no JS execution, static HTML only.
Pass 2 - Playwright: headless Chromium, full JS, bypasses Cloudflare and JS PoW.

Price extraction chain (same for both passes):
  1. CSS selector  (price_selector)
  2. OG meta       product:price:amount
  3. itemprop      [itemprop="price"]
  4. JSON-LD       "price" field

At the end prints a summary table so each site's required scraping method
is clearly documented -- use it to configure production scrapers.

Usage:
    python local/scripts/scrape_playwright.py              # all TEST_URLS
    python local/scripts/scrape_playwright.py "https://..."  # ad-hoc URL
"""

import sys
import re
import asyncio
import httpx
from playwright.async_api import async_playwright, Page, TimeoutError as PlaywrightTimeout

TEST_URLS = [
    # --- Validated in T1 PoC ---
    {
        "label": "Rozetka",
        "url": "https://bt.rozetka.com.ua/ua/lg-gc-b509ettm/p583982287/",
        # Real H1 class is "d-inline h4" -- PLAN.md had wrong selector "h1.product__title"
        "price_selector": ".product-price__big",
        "price_meta": None,
        "name_selector": "h1",
        "stock_selector": "[class*=status]",
    },
    {
        "label": "Mega Mattress",
        "url": "https://mega-mattress.com/rokas-rokas-140x190sm/",
        # Price is not rendered in DOM -- only in Open Graph meta tag
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1.product-title",
        "stock_selector": ".out-of-stock",
    },
    # --- New sites ---
    {
        "label": "Meblevysvit",
        "url": "https://meblevysvit.com.ua/wireli-kutova-sistema-tipu-magichnii-kut-povnii-visuv-plavne-zakrivannia-hrom-seriia-komfort",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Hafele Shop",
        "url": "https://hafeleshop.com.ua/shop/product/polnyi-komplekt-povorotno-vydvizhnoi-mehanizm-dlia-uglovyh-shkafov-antratsit-dereviannaia-polka-pravyi",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Kronas",
        "url": "https://kronas.com.ua/ua/furnitura-270/kuhonnye-komplektuyushhie-450/sistemy-organizacii-uglovogo-prostranstva-167/racionalnye-ugly-498/racionalnyj-ugol-pravyj-8405",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Comfy",
        "url": "https://comfy.ua/ua/vytjazhka-vstraivaemaja-hansa-omp6553bgh.html",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Foxtrot",
        "url": "https://www.foxtrot.com.ua/uk/shop/posudomoechnaya_mashina_ventolux_dw_6012_4m_na_fs_dw_6012_4m_na_fs.html",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Agromat",
        "url": "https://www.agromat.ua/plitka-abk-0005051-eco-chic-avana-ret_s471693/",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Epicentrk",
        "url": "https://epicentrk.ua/ua/shop/laminat-vinilovyi-spc-floornity-4v-dub-zaporizkyi-33-4-mm-cle-22354.html",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Laterem",
        # Tracking params stripped
        "url": "https://laterem.ua/ua/product/umyvaljnik_podvesnoj_waterstone_iz_keramogranita_so_shtelevym_slivom_120x55x16-stonesink_model10/",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Oboi",
        "url": "https://oboi.com.ua/ua-tovar-42578/",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
    {
        "label": "Foxtrot Samsung",
        "url": "https://www.foxtrot.com.ua/uk/shop/stiralniye-mashiniy-samsung-ww80fg5l32aele.html",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    },
]

HTTPX_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# ── Challenge detection ──────────────────────────────────────────────────────────


def _is_challenge_static(html: str) -> str | None:
    """Detect anti-bot challenge from raw static HTML (no JS execution)."""
    lower = html.lower()
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = (title_m.group(1) if title_m else "").strip().lower()
    if ("just a moment" in title or "just a moment" in lower[:3000]) and len(html) < 50_000:
        return "Cloudflare"
    if len(html) < 15_000 and "challenge" in lower:
        return "JS challenge"
    return None


def _is_challenge_browser(html: str, body_text: str) -> str | None:
    """Detect anti-bot challenge from Playwright page (has visible body text)."""
    if "just a moment" in body_text.lower() and len(html) < 30_000:
        return "Cloudflare"
    if "challenge_passed" in html and len(html) < 10_000:
        return "JS PoW"
    return None


# ── Static HTML extraction (httpx pass) ─────────────────────────────────────────


def _clean_price(price: str | None) -> str | None:
    """Strip trailing commas (JSON field separators) and whitespace from price strings."""
    if not price:
        return None
    return price.strip().rstrip(",")


def _static_price(html: str, target: dict) -> tuple[str, str] | tuple[None, None]:
    """Extract price from raw HTML using regex. Returns (price, method) or (None, None)."""
    # 1. CSS selector class -- rough regex match (no DOM parser)
    sel = target.get("price_selector")
    if sel and sel.startswith("."):
        cls = re.escape(sel.lstrip("."))
        m = re.search(
            "class=\"[^\"]*" + cls + "[^\"]*\"[^>]*>\\s*([0-9][0-9\\s\\xa0,. ]+)",
            html, re.I,
        )
        if m:
            return _clean_price(m.group(1)), "css"

    # 2. OG meta product:price:amount
    meta_prop = re.escape(target.get("price_meta") or "product:price:amount")
    m = re.search(
        "<meta[^>]+property=[\"']" + meta_prop + "[\"'][^>]+content=[\"']([^\"']+)",
        html, re.I,
    ) or re.search(
        "content=[\"']([^\"']+)[\"'][^>]+property=[\"']" + meta_prop + "[\"']",
        html, re.I,
    )
    if m:
        return _clean_price(m.group(1)), "og-meta"

    # 3. itemprop="price" -- strip <s>...</s> blocks first so crossed-out
    #    "StrikethroughPrice" markup (e.g. Epicentrk old price) is not picked up.
    html_no_s = re.sub(r"<s\b[^>]*>.*?</s>", "", html, flags=re.S | re.I)
    m = re.search(r"itemprop=[\"']price[\"'][^>]+content=[\"']([^\"']+)", html_no_s, re.I) or \
        re.search(r"content=[\"']([^\"']+)[\"'][^>]*itemprop=[\"']price[\"']", html_no_s, re.I)
    if m:
        return _clean_price(m.group(1)), "itemprop"

    # 4. JSON-LD -- commas excluded from capture (they are JSON field separators)
    for block in re.findall(
        r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        html, re.I | re.S,
    ):
        mm = re.search(r'"price"\s*:\s*"?([0-9][0-9\s. ]*)"?', block)
        if mm:
            return _clean_price(mm.group(1)), "json-ld"

    # 5. Analytics datalayer / inline script (e.g. dataLayer.push with "price":"12733.99")
    m = re.search(r'"price"\s*:\s*"([0-9][0-9.]*)"', html)
    if m:
        return _clean_price(m.group(1)), "datalayer"

    return None, None


def _static_name(html: str) -> str | None:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if m:
        text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        return text or None
    return None


# ── Playwright extraction helpers ────────────────────────────────────────────────


async def _try_selector(page: Page, selector: str | None) -> str | None:
    if not selector:
        return None
    try:
        el = await page.query_selector(selector)
        if el:
            return (await el.inner_text()).strip() or None
    except Exception:
        pass
    return None


async def _try_meta_price(page: Page, property_name: str | None) -> str | None:
    if not property_name:
        return None
    try:
        el = await page.query_selector(f"meta[property='{property_name}']")
        if el:
            return _clean_price(await el.get_attribute("content"))
    except Exception:
        pass
    return None


async def _try_itemprop_price(page: Page) -> str | None:
    # Skip elements inside <s> (StrikethroughPrice) — take the first non-crossed-out price.
    try:
        result = await page.evaluate("""
            () => {
                for (const el of document.querySelectorAll("[itemprop='price']")) {
                    if (!el.closest('s')) {
                        return el.getAttribute('content') || el.innerText.trim() || null;
                    }
                }
                return null;
            }
        """)
        return _clean_price(result) if result else None
    except Exception:
        pass
    return None


async def _try_json_ld_price(page: Page) -> str | None:
    try:
        blocks = await page.eval_on_selector_all(
            "script[type='application/ld+json']",
            "els => els.map(e => e.textContent)",
        )
        for block in blocks:
            # commas excluded from capture -- they are JSON field separators
            m = re.search(r'"price"\s*:\s*"?([0-9][0-9\s. ]*)"?', block or "")
            if m:
                return _clean_price(m.group(1))
    except Exception:
        pass
    return None


async def _try_datalayer_price(page: Page) -> str | None:
    """Analytics datalayer / inline script e.g. dataLayer.push({...'price':'12733.99'...})."""
    try:
        html = await page.content()
        m = re.search(r'"price"\s*:\s*"([0-9][0-9.]*)"', html)
        if m:
            return _clean_price(m.group(1))
    except Exception:
        pass
    return None


async def _browser_extract_price(page: Page, target: dict) -> tuple[str, str] | tuple[None, None]:
    """Try all price extraction methods in order. Returns (price, method) or (None, None)."""
    v = await _try_selector(page, target.get("price_selector"))
    if v:
        return _clean_price(v), "css"
    v = await _try_meta_price(page, target.get("price_meta"))
    if v:
        return v, "og-meta"
    v = await _try_itemprop_price(page)
    if v:
        return v, "itemprop"
    v = await _try_json_ld_price(page)
    if v:
        return v, "json-ld"
    v = await _try_datalayer_price(page)
    if v:
        return v, "datalayer"
    return None, None


# ── Two-pass scrape ───────────────────────────────────────────────────────────────


async def scrape(target: dict) -> dict:
    """
    Returns a result dict:
      label, url, method, challenge, price, price_via, name, note
    """
    label = target["label"]
    url = target["url"]

    print(f"\n{'─' * 60}")
    print(f"  {label}  |  {url}")
    print(f"{'─' * 60}")

    result = {
        "label": label,
        "url": url,
        "method": "—",
        "challenge": None,
        "price": None,
        "price_via": None,
        "name": None,
        "note": "",
    }

    # ── Pass 1: httpx ────────────────────────────────────────────────────────────
    print("  [1/2] httpx (static HTML)...", end=" ", flush=True)
    try:
        async with httpx.AsyncClient(
            headers=HTTPX_HEADERS, follow_redirects=True, timeout=20,
        ) as client:
            resp = await client.get(url)
        html = resp.text
        status = resp.status_code
        print(f"HTTP {status}, {len(html)} chars")

        challenge = _is_challenge_static(html)
        if challenge:
            print(f"      -> BLOCKED -- {challenge} challenge detected in static HTML")
            result["challenge"] = challenge
        else:
            price, via = _static_price(html, target)
            name = _static_name(html)
            if price:
                result.update(method="httpx", price=price, price_via=via, name=name)
                print(f"      -> SUCCESS -- price={price!r} via {via}")
                print(f"         name={name!r}")
                return result
            else:
                print("      -> no price in static HTML (likely JS-rendered) -> trying Playwright")
                result["note"] = "price JS-rendered"

    except Exception as e:
        print(f"ERROR -- {e}")
        result["note"] = f"httpx error: {e}"

    # ── Pass 2: Playwright ────────────────────────────────────────────────────────
    print("  [2/2] Playwright (headless Chromium)...", end=" ", flush=True)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
                locale="uk-UA",
                viewport={"width": 1280, "height": 800},
            )
            page = await context.new_page()

            try:
                resp = await page.goto(url, wait_until="networkidle", timeout=60_000)
                pw_status = resp.status if resp else "?"
            except PlaywrightTimeout:
                pw_status = "timeout"

            html = await page.content()
            title = await page.title()
            body_text = await page.inner_text("body")
            print(f"HTTP {pw_status}, {len(html)} chars, title={title!r}")

            challenge = _is_challenge_browser(html, body_text)
            if challenge:
                print(f"      -> BLOCKED -- {challenge} challenge not bypassed")
                result["challenge"] = challenge
                result["method"] = "playwright-blocked"
            else:
                price, via = await _browser_extract_price(page, target)
                name = await _try_selector(page, target.get("name_selector")) or _static_name(html)
                stock_text = await _try_selector(page, target.get("stock_selector"))

                if price:
                    result.update(method="playwright", price=price, price_via=via, name=name)
                    availability = "OUT OF STOCK" if stock_text else "IN STOCK"
                    print(f"      -> SUCCESS -- price={price!r} via {via}, {availability}")
                    print(f"         name={name!r}")
                    if stock_text:
                        print(f"         stock text: {stock_text!r}")
                else:
                    result["method"] = "playwright-no-price"
                    result["name"] = name
                    print("      -> PARTIAL -- page loaded but no price selector matched")
                    print(f"         name={name!r}")

            await browser.close()

    except Exception as e:
        print(f"ERROR -- {e}")
        result["note"] = (result["note"] + f"; playwright error: {e}").lstrip("; ")

    return result


# ── Summary table ─────────────────────────────────────────────────────────────────


def _print_summary(results: list[dict]) -> None:
    print(f"\n\n{'=' * 76}")
    print("  RESULTS SUMMARY")
    print(f"{'=' * 76}")
    print(f"  {'Site':<16} {'Method':<22} {'via':<10} {'Price':<20} {'Note'}")
    print(f"  {'─'*16} {'─'*22} {'─'*10} {'─'*20} {'─'*16}")
    for r in results:
        ok = "+" if r["price"] else "x"
        price_str = (r["price"] or "—")[:18]
        via_str = r["price_via"] or "—"
        method_str = r["method"]
        if r["challenge"] and "blocked" not in method_str:
            method_str += f"[{r['challenge']}]"
        note = r["note"][:28] if r["note"] else ""
        print(f"  {ok} {r['label']:<15} {method_str:<22} {via_str:<10} {price_str:<20} {note}")
    print(f"{'=' * 76}")

    httpx_sites = [r["label"] for r in results if r["method"] == "httpx"]
    pw_sites = [r["label"] for r in results if r["method"] == "playwright"]
    no_price = [r["label"] for r in results if not r["price"]]

    if httpx_sites:
        print(f"\n  httpx (fast path):   {', '.join(httpx_sites)}")
    if pw_sites:
        print(f"  Playwright required: {', '.join(pw_sites)}")
    if no_price:
        print(f"  No price found:      {', '.join(no_price)}")
    print()


# ── Entry point ───────────────────────────────────────────────────────────────────


async def main(urls: list[str] | None = None) -> None:
    targets = TEST_URLS
    if urls:
        targets = [
            {
                "label": re.sub(r"https?://(?:www\.)?([^/]+).*", r"\1", u),
                "url": u,
                "price_selector": None,
                "price_meta": "product:price:amount",
                "name_selector": "h1",
                "stock_selector": None,
            }
            for u in urls
        ]

    results = []
    for target in targets:
        results.append(await scrape(target))

    _print_summary(results)


if __name__ == "__main__":
    cli_urls = sys.argv[1:] if len(sys.argv) > 1 else None
    asyncio.run(main(cli_urls))
