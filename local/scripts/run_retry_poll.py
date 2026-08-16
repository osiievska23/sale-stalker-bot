#!/usr/bin/env python3
"""
Run the retry-queue poll locally — drains the SQS retry queue and retries
scrapes with backoff, same as the RetryConsumer Lambda does in production.

Usage:
    python local/scripts/run_retry_poll.py
"""
import asyncio
import logging
import os
import sys

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env.local"))

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "vo-ss-backend", "src"))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

from retry_consumer.handler import run_retry_poll


def main() -> None:
    print("Polling the retry queue ...")

    stats = asyncio.run(run_retry_poll())
    print(
        f"Done: {stats.processed} processed, {stats.resolved} resolved, "
        f"{stats.requeued_waiting} requeued (waiting), "
        f"{stats.requeued_after_failure} requeued (after failure), "
        f"{stats.dead_lettered} dead-lettered"
    )


if __name__ == "__main__":
    main()
