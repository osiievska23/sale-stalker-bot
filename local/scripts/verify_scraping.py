#!/usr/bin/env python3
"""
T1: Scraping Viability Verification

Usage:
    python local/scripts/verify_scraping.py "https://rozetka.com.ua/..."

Fetches the URL with httpx (no JS, static HTML only) and prints:
- Raw <title> tag
- All nodes that might contain price (common CSS class patterns)
- All nodes that might contain availability/stock status
- First 3000 chars of raw HTML for manual inspection

No parsing — raw output only. Goal: confirm price/name/stock are in static HTML.
"""

import sys
import re
import asyncio
import httpx

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Patterns to search for in raw HTML — no parser needed, just regex on raw text
PRICE_PATTERNS = [
    r'class="[^"]*price[^"]*"[^>]*>([^<]{1,100})',
    r'class="[^"]*Price[^"]*"[^>]*>([^<]{1,100})',
    r'itemprop="price"[^>]*(?:content="([^"]+)"|>([^<]{1,100}))',
    r'"price"\s*:\s*"?([0-9][0-9\s,.]+)"?',
    r'"Price"\s*:\s*"?([0-9][0-9\s,.]+)"?',
]

AVAILABILITY_PATTERNS = [
    r'class="[^"]*(?:availab|in-stock|out-of-stock|status)[^"]*"[^>]*>([^<]{1,200})',
    r'itemprop="availability"[^>]*(?:content="([^"]+)"|>([^<]{1,200}))',
    r'"availability"\s*:\s*"([^"]+)"',
    r'в наявності',
    r'немає в наявності',
    r'InStock',
    r'OutOfStock',
]

TITLE_PATTERN = re.compile(r'<title[^>]*>(.*?)</title>', re.IGNORECASE | re.DOTALL)
H1_PATTERN = re.compile(r'<h1[^>]*>(.*?)</h1>', re.IGNORECASE | re.DOTALL)


def _strip_tags(text: str) -> str:
    return re.sub(r'<[^>]+>', '', text).strip()


def _find_matches(html: str, patterns: list[str], label: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")
    found_any = False
    for pattern in patterns:
        for m in re.finditer(pattern, html, re.IGNORECASE):
            groups = [g for g in m.groups() if g] if m.groups() else [m.group(0)]
            for text in groups:
                cleaned = _strip_tags(text).strip()
                if cleaned:
                    print(f"  [{pattern[:40]}...]\n    -> {cleaned[:200]!r}")
                    found_any = True
    if not found_any:
        print("  (no matches found)")


async def verify(url: str) -> None:
    print(f"\nFetching: {url}")
    print(f"Headers: User-Agent + Accept-Language: uk-UA\n")

    async with httpx.AsyncClient(
        headers=HEADERS,
        follow_redirects=True,
        timeout=20,
    ) as client:
        response = await client.get(url)

    print(f"Status:        {response.status_code}")
    print(f"Final URL:     {response.url}")
    print(f"Content-Type:  {response.headers.get('content-type', 'unknown')}")
    print(f"HTML length:   {len(response.text)} chars")

    html = response.text

    # --- Title ---
    print(f"\n{'='*60}")
    print("  <title>")
    print(f"{'='*60}")
    m = TITLE_PATTERN.search(html)
    print(f"  {_strip_tags(m.group(1)).strip()!r}" if m else "  (no <title> found)")

    # --- H1 (product name) ---
    print(f"\n{'='*60}")
    print("  <h1> (product name)")
    print(f"{'='*60}")
    found_h1 = False
    for m in H1_PATTERN.finditer(html):
        text = _strip_tags(m.group(1)).strip()
        if text:
            print(f"  {text!r}")
            found_h1 = True
    if not found_h1:
        print("  (no <h1> found)")

    # --- Price ---
    _find_matches(html, PRICE_PATTERNS, "PRICE candidates")

    # --- Availability ---
    _find_matches(html, AVAILABILITY_PATTERNS, "AVAILABILITY candidates")

    # --- JSON-LD check ---
    print(f"\n{'='*60}")
    print("  JSON-LD (application/ld+json)")
    print(f"{'='*60}")
    json_ld_blocks = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if json_ld_blocks:
        for i, block in enumerate(json_ld_blocks, 1):
            snippet = block.strip()[:500]
            print(f"  Block {i}: {snippet!r}")
    else:
        print("  (no JSON-LD blocks found)")

    # --- Raw HTML snippet ---
    print(f"\n{'='*60}")
    print("  RAW HTML (first 3000 chars)")
    print(f"{'='*60}")
    print(html[:3000])
    print(f"\n{'='*60}")
    print("  RAW HTML (chars 3000–6000)")
    print(f"{'='*60}")
    print(html[3000:6000])


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python local/scripts/verify_scraping.py <URL>")
        print("Example: python local/scripts/verify_scraping.py \"https://rozetka.com.ua/...\"")
        sys.exit(1)

    url = sys.argv[1]
    asyncio.run(verify(url))


if __name__ == "__main__":
    main()
