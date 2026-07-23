# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Tests
pytest                                          # run all tests
pytest tests/unit/test_price_diff.py           # run a single test file
pytest tests/unit/test_db_items.py -k "create" # run matching tests

# Build & local invoke (requires BOT_TOKEN and WEBHOOK_SECRET_TOKEN in env)
make build          # sam build
make local-bot      # build + sam local invoke BotHandler -e events/telegram_message.json
make local-monitor  # build + sam local invoke DailyMonitor -e events/eventbridge_event.json

# Deploy
make deploy         # sam build + sam deploy --guided
```

## Architecture

Two AWS Lambda functions driven by a SAM template ([template.yaml](template.yaml)):

- **BotHandler** — zip package, 256 MB, 30s timeout. Receives Telegram webhook POSTs via API Gateway HTTP API. Validates the `X-Telegram-Bot-Api-Secret-Token` header before processing any update.
- **DailyMonitor** — Docker image (ECR), 1024 MB, 5-min timeout. Triggered by EventBridge Scheduler at 05:00 UTC daily. Also invoked asynchronously (`InvocationType='Event'`) by BotHandler for `/check_now`. Accepts an optional `item_id` in the event payload to limit scraping to one item.

### DynamoDB tables (prefixed by stack name)

| Table | PK | SK | Notes |
|---|---|---|---|
| `users` | `telegram_user_id` | — | GSI on `username` for future `/share` |
| `items` | `telegram_user_id` | `item_id` (ULID) | GSI `GSI1-item_id` lets DailyMonitor resolve owner |
| `monitorings` | `item_id` | `shop_id` (ULID) | Stores per-shop price + availability; GSI on `telegram_user_id` |
| `shops` | `domain` | — | Registry mapping domain → stable `shop_id`; deduplicated by domain |
| `conversation_state` | `telegram_user_id` | — | 30-min TTL; `context` stored as JSON string |

Prices are stored as `{"amount": "<Decimal as string>", "currency": "<ISO 4217>"}` — never use `float` anywhere in the price pipeline.

### Bot handler flow ([src/bot_handler/](src/bot_handler/))

`handler.py` wires aiogram v3 routers and a single outer middleware:

- **`UserUpsertMiddleware`** ([middleware.py](src/bot_handler/middleware.py)) — runs on every incoming update; upserts `users` table with current `username`/`first_name`/`last_seen_at`.
- **Routers** in `commands/` handle `/start`, `/cancel`, `/my_monitorings`, `/check_now`.
- **Routers** in `conversations/` implement multi-step FSM flows: `create_monitoring`, `add_shop`, `rename_item`, `delete_shop`, `delete_monitoring`.

FSM state is stored in DynamoDB `conversation_state`. `ConversationStep` enum and `ConversationState` model live in [src/shared/models.py](src/shared/models.py). `/start` and `/cancel` always reset state to IDLE regardless of current step.

### Daily monitor flow ([src/daily_monitor/](src/daily_monitor/))

`handler.py` → `run_monitor()`:
1. Load all monitorings (or one item's monitorings if `item_id` provided)
2. Run `asyncio.gather` over all shops with `asyncio.Semaphore(SCRAPE_CONCURRENCY)` (default 10)
3. For each shop: scrape → `diff_price()` → update DynamoDB if changed → send Telegram notification

**Scraper** ([src/daily_monitor/scrapers/](src/daily_monitor/scrapers/)): two-pass hybrid in `GenericScraper`:
1. httpx fast path (with `tenacity` retries, exponential backoff)
2. Playwright fallback if httpx returns a challenge page or no price

Sites in `PLAYWRIGHT_REQUIRED` (`rozetka.com.ua`, `kronas.com.ua`, `foxtrot.com.ua`, `mega-mattress.com`) skip the httpx pass. Price extraction chain (both passes): site-specific CSS selector → OG meta → `itemprop="price"` → JSON-LD → analytics datalayer script.

**Price diff** ([src/daily_monitor/price_diff.py](src/daily_monitor/price_diff.py)): returns a `PriceChangeEvent` with `ChangeType` — `PRICE_UP`, `PRICE_DOWN`, `OUT_OF_STOCK`, `BACK_IN_STOCK`, or `NO_CHANGE`. Cross-currency comparisons always return `NO_CHANGE`.

### Shared layer ([src/shared/](src/shared/))

- `db.py` — all DynamoDB access; table name resolved via `DYNAMODB_TABLE_PREFIX` env var
- `models.py` — Pydantic models (`User`, `Item`, `Monitoring`, `ConversationState`, `Price`)
- `config.py` — `pydantic_settings` `Settings` reading from env; key vars: `BOT_TOKEN`, `WEBHOOK_SECRET_TOKEN`, `DYNAMODB_ENDPOINT` (for local moto tests), `SCRAPE_CONCURRENCY`, `MANUAL_CHECK_COOLDOWN_MINUTES`
- `telegram_client.py` — thin async wrapper around Telegram Bot API

### Testing

Unit tests use `moto` to mock DynamoDB in-process (no real AWS needed) and `pytest-asyncio` with `asyncio_mode = auto` for async tests. HTML fixtures for scraper tests live in [tests/fixtures/](tests/fixtures/). Integration tests in [tests/integration/](tests/integration/) require a live AWS dev stack and are not run in CI.

### Local development

Set `DYNAMODB_ENDPOINT=http://localhost:8000` and `DYNAMODB_TABLE_PREFIX=local` in `.env` to point at a local DynamoDB instance. See [local/docker-compose.yml](local/docker-compose.yml). `local/scripts/create_tables.py` provisions the tables locally.
