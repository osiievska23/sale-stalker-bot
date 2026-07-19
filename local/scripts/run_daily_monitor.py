#!/usr/bin/env python3
"""
Run the daily price monitor locally.

Usage:
    python local/scripts/run_daily_monitor.py            # all monitorings
    python local/scripts/run_daily_monitor.py <item_id>  # single item
"""
import asyncio
import logging
import os
import sys

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env.local"))

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

from daily_monitor.handler import run_monitor


def main() -> None:
    item_id = sys.argv[1] if len(sys.argv) > 1 else None
    print(f"Monitoring {'item ' + item_id if item_id else 'all items'} ...")

    stats = asyncio.run(run_monitor(item_id))
    print(
        f"Done: {stats.shops_checked} shops checked, "
        f"{stats.price_changes_detected} price changes, "
        f"{stats.scrape_errors} scrape errors"
    )


if __name__ == "__main__":
    main()
