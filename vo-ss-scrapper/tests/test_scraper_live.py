#!/usr/bin/env python3
"""
Live integration tests — one test per tracked URL.
Expected prices are pinned to values scraped on 2026-07-19.
Update the expected price when a real price change happens.

Run all:
    .venv/bin/pytest tests/test_scraper_live.py -v

Run one site:
    .venv/bin/pytest tests/test_scraper_live.py -v -k "rozetka"

Show scraper output (useful when debugging a failure):
    .venv/bin/pytest tests/test_scraper_live.py -v -s
"""

import asyncio
import re
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from local.scripts.scrape_playwright import scrape, TEST_URLS

_targets = {t["label"]: t for t in TEST_URLS}


def _run(coro):
    return asyncio.run(coro)


def _price(result: dict) -> float:
    """Assert price was found and return it as a float."""
    assert result["price"] is not None, (
        f"No price found — method={result['method']!r}, note={result['note']!r}"
    )
    return float(re.sub(r"[^\d.]", "", result["price"]))


# ── TEST_URLS sites ────────────────────────────────────────────────────────────

def test_rozetka():
    result = _run(scrape(_targets["Rozetka"]))
    assert _price(result) == 27577.0


def test_mega_mattress():
    result = _run(scrape(_targets["Mega Mattress"]))
    assert _price(result) == 22300.0


def test_meblevysvit():
    result = _run(scrape(_targets["Meblevysvit"]))
    assert _price(result) == 16585.0


def test_hafele_shop():
    result = _run(scrape(_targets["Hafele Shop"]))
    assert _price(result) == 12733.99


def test_kronas():
    result = _run(scrape(_targets["Kronas"]))
    assert _price(result) == 12719.45


def test_comfy():
    result = _run(scrape(_targets["Comfy"]))
    assert _price(result) == 6699.0


def test_foxtrot():
    result = _run(scrape(_targets["Foxtrot"]))
    assert _price(result) == 14299.0


def test_agromat():
    result = _run(scrape(_targets["Agromat"]))
    assert _price(result) == 2199.0


def test_epicentrk():
    result = _run(scrape(_targets["Epicentrk"]))
    assert _price(result) == 1125.10


def test_laterem():
    result = _run(scrape(_targets["Laterem"]))
    assert _price(result) == 55512.0


def test_oboi():
    result = _run(scrape(_targets["Oboi"]))
    assert _price(result) == 496.0


def test_foxtrot_samsung():
    result = _run(scrape(_targets["Foxtrot Samsung"]))
    assert _price(result) == 22999.0


# ── Extra URLs ─────────────────────────────────────────────────────────────────

def test_epicentrk_chandelier_discount():
    """Regression: must return the discounted price (990), not the strikethrough old price (1980)."""
    result = _run(scrape({
        "label": "Epicentrk chandelier",
        "url": "https://epicentrk.ua/ua/shop/liustra-stelova-sensio-pegasus-2x7-vt-e27-alg-3472-2l.html",
        "price_selector": None,
        "price_meta": "product:price:amount",
        "name_selector": "h1",
        "stock_selector": None,
    }))
    price = _price(result)
    assert price != 1980.0, "Regression: scraper returned the strikethrough price 1980 instead of discounted price"
    assert price == 990.0
