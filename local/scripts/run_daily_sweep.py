#!/usr/bin/env python3
"""
Run the daily sweep locally — scans all monitorings and hits the local scraper over HTTP,
same as the Sweep Lambda does in production.

Usage:
    python local/scripts/run_daily_sweep.py
"""
import asyncio
import logging
import os
import sys

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env.local"))

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "vo-ss-backend", "src"))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

from sweep.handler import run_sweep


def main() -> None:
    print("Running daily sweep against all monitorings ...")

    stats = asyncio.run(run_sweep())
    print(
        f"Done: {stats.shops_checked} shops checked, "
        f"{stats.price_changes_detected} price changes, "
        f"{stats.scrape_errors} scrape errors, "
        f"{stats.retries_enqueued} retries enqueued"
    )


if __name__ == "__main__":
    main()
