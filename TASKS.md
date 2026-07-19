# Task Decomposition — Price Monitoring Telegram Bot

## Rules
- Every non-test task produces something runnable/interactive.
- Tests are a separate task following the implementation task.
- Local testing code lives in the `local/` package. It imports the same `src/` modules that Lambda handlers use — no parallel implementations.
- TMP bot commands are added to `local/runner.py` for immediate interactivity and removed once the real feature replaces them.
- Local DynamoDB: Docker Compose with `amazon/dynamodb-local`. Tables created via `local/scripts/create_tables.py`.
- Local bot: aiogram in polling mode (`local/runner.py`), same handlers as Lambda webhook mode.
- Write important things to the CLAUDE.md
- Read PLAN.md and IDEA.md to remember prject goal and ideas
- Always ask questions if there are any

---

## Phase 0 — Foundation

### T1: Scraping Viability Verification
**Goal:** Confirm that Rozetka and Epicentr serve price, product name, and stock status in static HTML (no JS needed). Determines which CSS selectors to use and whether `httpx` alone is sufficient.

**Deliverables:**
- `local/scripts/verify_scraping.py` — takes a URL as CLI arg, fetches with `httpx`, prints relevant HTML sections (title, price, availability). No parsing, raw output only.

**How to test:** `python local/scripts/verify_scraping.py "https://rozetka.com.ua/..."` — inspect raw HTML output, confirm price/name/stock visible. Repeat for Epicentr.

**Note:** CSS selectors from PLAN.md are a starting point. Adjust after seeing real HTML. If JS-rendered, evaluate browser API before proceeding to T8.

---

### T2: Project Scaffold
**Goal:** Establish the directory structure, tooling config, and SAM skeleton so all subsequent tasks have a place to land.

**Deliverables:**
- Full directory tree per PLAN.md (`src/bot_handler/`, `src/daily_monitor/`, `src/shared/`, `local/`, `tests/`, `layers/`)
- `pytest.ini` (`asyncio_mode = auto`, testpaths = tests)
- `requirements.txt` files (top-level + per-lambda + layer)
- `template.yaml` skeleton (placeholder resources only, no real IAM/DynamoDB yet)
- `.gitignore`, `.env.example`
- `local/__init__.py`, `local/scripts/__init__.py`

**How to test:** `pytest` runs and exits 0 (no tests yet). All `src/` packages importable.

---

### T3: Shared Models + Config
**Goal:** Define the core data types and settings that every other module depends on.

**Deliverables:**
- `src/shared/models.py`: `AvailabilityStatus` (enum), `ConversationStep` (enum, all 10 values from PLAN.md), `Price` (Decimal amount + currency string), `User`, `Item`, `Shop`, `ConversationState` — all Pydantic v2 models
- `src/shared/config.py`: `Settings` (pydantic-settings) reading `BOT_TOKEN`, `WEBHOOK_SECRET_TOKEN`, `DYNAMODB_ENDPOINT` (optional, for local override), `DYNAMODB_TABLE_PREFIX` (optional), `SCRAPE_CONCURRENCY` (default 10), `MANUAL_CHECK_COOLDOWN_MINUTES` (default 10), `AWS_LAMBDA_FUNCTION_NAME` (auto-set by Lambda, used for audit fields)

**How to test:** `python -c "from shared.models import Item, ConversationStep; print(list(ConversationStep))"` — prints all FSM states.

---

### T4: Tests — Shared Models + Config
**Deliverables:**
- `tests/unit/test_models.py`: validate Pydantic models; verify `Price.amount` stays `Decimal` through serialisation/deserialisation; test `ConversationStep` enum values match PLAN.md spec; test `AvailabilityStatus` values
- `tests/unit/test_config.py`: verify defaults load when env vars absent; verify local endpoint override via `DYNAMODB_ENDPOINT`

---

### T5: Local Dev Infrastructure
**Goal:** One command to start a full local stack (DynamoDB + all 4 tables). The bot polling runner skeleton is also established here.

**Deliverables:**
- `local/docker-compose.yml` — `amazon/dynamodb-local:latest`, port 8000, named volume
- `local/scripts/create_tables.py` — creates `users`, `items`, `shops`, `conversation_state` tables with correct keys, GSIs, and TTL on `conversation_state`. Idempotent (skips if already exists). Reads endpoint from `DYNAMODB_ENDPOINT` env var.
- `local/.env.local.example` — template with `BOT_TOKEN=`, `DYNAMODB_ENDPOINT=http://localhost:8000`, `AWS_DEFAULT_REGION=us-east-1`, `AWS_ACCESS_KEY_ID=local`, `AWS_SECRET_ACCESS_KEY=local`
- `local/runner.py` — minimal skeleton: loads `.env.local`, imports bot_handler app (not yet created), placeholder `main()`. Will grow with each bot task.

**How to test:**
```bash
docker compose -f local/docker-compose.yml up -d
DYNAMODB_ENDPOINT=http://localhost:8000 python local/scripts/create_tables.py
# Should print "Created table: users" × 4
```

---

## Phase 1 — Scrapers

### T6: BaseScraper + ScrapedProduct + SSRF Protection
**Goal:** Foundation for all scrapers. Shared fetch logic with retry, the result type, and security guard.

**Deliverables:**
- `src/daily_monitor/scrapers/base.py`:
  - `ScrapedProduct` dataclass: `shop_name`, `product_name`, `price: Price | None`, `availability: AvailabilityStatus`
  - `is_safe_url(url: str) -> bool` — rejects non-http(s), RFC-1918, loopback, link-local (see PLAN.md Security §2)
  - `BaseScraper` — `async fetch(url) -> str` with `tenacity` retry (3 attempts, 1s→2s→4s backoff, retry on 429/503/connection error; log warning on 403, do not retry)

**How to test:** `python -c "from daily_monitor.scrapers.base import is_safe_url; print(is_safe_url('http://192.168.1.1'))"` → `False`

---

### T7: Tests — BaseScraper + SSRF
**Deliverables:**
- `tests/unit/scrapers/test_base.py`:
  - `is_safe_url`: private IP, loopback (127.0.0.1), link-local (169.254.x.x), non-http scheme, valid public URL
  - `BaseScraper.fetch`: 200 success (MockTransport), 403 logs warning + raises, 429 triggers retry, connection error triggers retry, exhausted retries raises

---

### T8: RozetkaScraper + TMP Bot Command
**Goal:** First working scraper + first interactive test via local bot.

**Deliverables:**
- `src/daily_monitor/scrapers/rozetka.py`: `RozetkaScraper(BaseScraper)` — CSS selectors for price, name, stock status (update selectors based on T1 findings)
- `src/daily_monitor/scrapers/__init__.py`: `ScraperFactory` with Rozetka entry + `get_scraper(url) -> BaseScraper`
- `local/runner.py` updated: TMP command `/scrape <url>` — calls `is_safe_url`, calls `get_scraper(url).scrape(url)`, returns formatted price + availability to user

**How to test:** Start local bot (`python local/runner.py`). Send `/scrape https://rozetka.com.ua/<product>`. Bot replies with price and availability.

---

### T9: HTML Fixtures + Tests — RozetkaScraper
**Deliverables:**
- `tests/fixtures/rozetka_in_stock.html` — real captured HTML of an in-stock Rozetka product page
- `tests/fixtures/rozetka_out_of_stock.html` — out-of-stock variant
- `tests/fixtures/rozetka_missing_price.html` — page where price node absent
- `tests/unit/scrapers/test_rozetka.py`: test all three fixtures via `httpx.MockTransport`; assert correct `ScrapedProduct` fields (including `Decimal` amount type)

---

### T10: EpicentrkScraper
**Deliverables:**
- `src/daily_monitor/scrapers/epicentrk.py`: `EpicentrkScraper(BaseScraper)` — CSS selectors for Epicentr (update from T1 findings)
- `src/daily_monitor/scrapers/__init__.py`: add Epicentr entry to `REGISTRY`

**How to test:** Local bot `/scrape https://epicentrk.ua/<product>` → price and availability.

---

### T11: HTML Fixtures + Tests — EpicentrkScraper
**Deliverables:**
- `tests/fixtures/epicentrk_in_stock.html`, `tests/fixtures/epicentrk_out_of_stock.html`
- `tests/unit/scrapers/test_epicentrk.py`: same pattern as T9

---

### T12: GenericScraper (JSON-LD + price-parser fallback)
**Deliverables:**
- `src/daily_monitor/scrapers/generic.py`: `GenericScraper(BaseScraper)`
  - Stage 1: extract `<script type="application/ld+json">` with `schema.org/Product` — parse name, price, availability using the `SCHEMA_AVAILABILITY` map from PLAN.md
  - Stage 2 (fallback): `price-parser` on full page text, `<title>` as product name
- `src/daily_monitor/scrapers/__init__.py`: `GenericScraper` as default fallback in `get_scraper()`

**How to test:** Local bot `/scrape <any_shop_with_json_ld>` → returns price via JSON-LD path.

---

### T13: HTML Fixtures + Tests — GenericScraper
**Deliverables:**
- `tests/fixtures/generic_json_ld.html` — page with valid schema.org Product JSON-LD
- `tests/fixtures/generic_price_parser.html` — page with no JSON-LD, only readable price text
- `tests/fixtures/generic_no_price.html` — page where neither path extracts a price
- `tests/unit/scrapers/test_generic.py`: test JSON-LD path, price-parser fallback, no-price case (`price=None`, `availability=UNKNOWN`)

---

## Phase 2 — DynamoDB Repositories

### T14: DynamoDB Client + User Repository
**Deliverables:**
- `src/shared/db.py`:
  - `get_dynamodb_resource()` — returns `boto3.resource('dynamodb')` with endpoint override if `DYNAMODB_ENDPOINT` is set; Decimal-safe type serializer
  - `upsert_user(user: User) -> None` — `update_item` with `SET username, first_name, last_seen_at, registered_at = if_not_exists(...)`
  - `get_user(telegram_user_id: str) -> User | None`

**How to test:** With local DynamoDB running:
```bash
python -c "from shared.db import upsert_user; from shared.models import User; ..."
```
User appears in local DynamoDB table.

---

### T15: Tests — User Repository
**Deliverables:**
- `tests/unit/test_db_users.py` using `moto`:
  - `upsert_user` creates record on first call
  - `upsert_user` updates `last_seen_at` and `username` on subsequent calls but preserves `registered_at`
  - `get_user` returns `None` for non-existent user
  - `get_user` returns correct `User` model

---

### T16: Item Repository
**Deliverables:**
- `src/shared/db.py` additions:
  - `create_item(item: Item) -> None`
  - `get_items_for_user(telegram_user_id: str) -> list[Item]`
  - `get_item(telegram_user_id: str, item_id: str) -> Item | None`
  - `update_item(item: Item) -> None`
  - `delete_item(telegram_user_id: str, item_id: str) -> None`

**How to test:** Create item via Python REPL against local DynamoDB, verify with `aws dynamodb scan`.

---

### T17: Tests — Item Repository
**Deliverables:**
- `tests/unit/test_db_items.py` (moto): CRUD operations, `get_items_for_user` returns only the requesting user's items, delete is idempotent

---

### T18: Shop Repository
**Deliverables:**
- `src/shared/db.py` additions:
  - `create_shop(shop: Shop) -> None`
  - `get_shops_for_item(item_id: str) -> list[Shop]`
  - `get_all_shops_for_user(telegram_user_id: str) -> list[tuple[str, str, str]]` — returns `(item_id, item_name, product_url)` for URL dedup check
  - `update_shop(shop: Shop) -> None`
  - `delete_shop(item_id: str, shop_id: str) -> None`

**How to test:** Create shop via REPL, verify with scan. Check URL dedup helper returns correct tuples.

---

### T19: Tests — Shop Repository
**Deliverables:**
- `tests/unit/test_db_shops.py` (moto): CRUD, `get_all_shops_for_user` returns correct tuples across multiple items, price stored as Decimal string (not float)

---

### T20: ConversationState Repository
**Deliverables:**
- `src/shared/db.py` additions:
  - `get_state(telegram_user_id: str) -> ConversationState | None`
  - `put_state(state: ConversationState) -> None` — sets TTL = now + 1800 seconds
  - `delete_state(telegram_user_id: str) -> None`

**How to test:** Put state, get state, verify TTL attribute present.

---

### T21: Tests — ConversationState Repository
**Deliverables:**
- `tests/unit/test_db_conversation.py` (moto): put/get/delete cycle; verify TTL is set correctly; verify `context` is stored/retrieved as JSON string

---

## Phase 3 — Bot Handler Foundation

### T22: aiogram App + User Middleware + /start + /cancel
**Goal:** Working local bot that upserts users on every message and responds to basic commands.

**Deliverables:**
- `src/bot_handler/handler.py`: aiogram `Dispatcher`, main `Router`, middleware registration, `/start` handler (greeting + FSM reset to IDLE), `/cancel` handler (FSM reset to IDLE + confirmation message)
- `src/bot_handler/middleware.py`: `UserUpsertMiddleware` — calls `upsert_user()` on every incoming Update before the handler runs
- `local/runner.py` updated: imports and starts the aiogram app in polling mode (replaces skeleton from T5)

**How to test:** Start local bot. Send `/start` → greeting message. Check `users` table in local DynamoDB → user record created with correct fields.

---

### T23: Tests — Middleware + /start + /cancel
**Deliverables:**
- `tests/unit/test_middleware.py`: middleware calls `upsert_user` exactly once per Update; mock DynamoDB (moto)
- `tests/unit/test_bot_commands.py`: `/start` returns greeting; `/cancel` from any FSM step returns to IDLE and sends confirmation; mock FSM state

---

## Phase 4 — Create Monitoring Flow

### T24: Create Monitoring — Scenario 1 (name first)
**Goal:** Full flow: user types item name → provides URL(s) → confirms → Item + Shop created in DB.

**Deliverables:**
- `src/bot_handler/conversations/create_monitoring.py`:
  - Text input in IDLE (not URL) → save item name → `AWAITING_SHOP_URLS`
  - URL(s) in AWAITING_SHOP_URLS → scrape each → `CONFIRMING_CREATE` with preview (name, price, shop count)
  - ✅ Confirm → `create_item()` + `create_shop()` for each URL → delete FSM state → IDLE → success message
  - ❌ Cancel → delete FSM state → IDLE

**How to test:** Local bot: type `"PlayStation 5"`, provide Rozetka URL, confirm. Check `items` and `shops` tables in local DynamoDB.

---

### T25: Tests — Create Monitoring Scenario 1
**Deliverables:**
- `tests/unit/conversations/test_create_s1.py` (moto + httpx MockTransport):
  - Plain text → FSM transitions to `AWAITING_SHOP_URLS` with correct context
  - URL in AWAITING_SHOP_URLS → scrape called, transitions to `CONFIRMING_CREATE`
  - Confirm → Item and Shop records in DynamoDB, FSM state deleted
  - Cancel → no records written, FSM state deleted

---

### T26: Create Monitoring — Scenario 2 (URL first)
**Goal:** URL sent to idle bot → auto-detect, dedup check, merge into existing or create new.

**Deliverables:**
- `src/bot_handler/conversations/create_monitoring.py` additions:
  - URL input in IDLE → `is_safe_url` check → scrape → check `get_all_shops_for_user()` for exact URL match
  - If URL already tracked: reply "Already monitoring this URL" → IDLE
  - If URL new: check for matching item names → show inline keyboard (add to existing / create new) → `AWAITING_EXISTING_ITEM_ACTION`
  - If no existing match: go directly to `CONFIRMING_CREATE`
- `local/runner.py`: **remove** TMP `/scrape` command (real flow now handles URL input)

**How to test:** Local bot: paste a Rozetka URL → bot scrapes and asks to create/merge. Test duplicate URL: paste same URL again → "Already monitoring".

---

### T27: Tests — Create Monitoring Scenario 2
**Deliverables:**
- `tests/unit/conversations/test_create_s2.py` (moto + MockTransport):
  - URL already in shops → correct reply, no FSM transition
  - URL new, no existing items → goes to `CONFIRMING_CREATE`
  - URL new, existing item with matching name → shows `AWAITING_EXISTING_ITEM_ACTION` keyboard

---

## Phase 5 — View + Manage Monitorings

### T28: /my_monitorings + Item Detail View
**Goal:** User can list all monitorings and view one in detail with action buttons.

**Deliverables:**
- `src/bot_handler/commands/my_monitorings.py`:
  - `/my_monitorings` → inline keyboard, one button per item, callback_data = `VIEW:{item_id}` (≤ 31 bytes)
  - `VIEW:{item_id}` callback → show item name, each shop (name, price, availability, last updated), action buttons: [Add Shop] [Delete Shop] [Rename] [Check Now] [Delete Monitoring]

**How to test:** Local bot: create a monitoring via T24 flow, then `/my_monitorings` → tap item → see detail with prices.

---

### T29: Tests — /my_monitorings + Item View
**Deliverables:**
- `tests/unit/test_my_monitorings.py` (moto):
  - Empty list → "No monitorings yet" message
  - Items present → keyboard buttons contain correct callback_data
  - VIEW callback → message contains item name, shop name, price
  - callback_data fits within 64-byte Telegram limit

---

### T30: Add Shop Flow
**Deliverables:**
- `src/bot_handler/conversations/add_shop.py`:
  - "Add Shop" button → save item_id → `AWAITING_NEW_SHOP_URL`
  - URL input → `is_safe_url` → scrape → `CONFIRMING_ADD_SHOP` (show shop name, price, availability)
  - ✅ Confirm → `create_shop()` → IDLE
  - ❌ Cancel → IDLE

**How to test:** Local bot: view an existing item, tap Add Shop, provide a new shop URL, confirm. Verify new shop in DynamoDB.

---

### T31: Tests — Add Shop Flow
**Deliverables:**
- `tests/unit/conversations/test_add_shop.py` (moto + MockTransport): FSM transitions, shop record created on confirm, no record on cancel

---

### T32: Delete Shop Flow
**Deliverables:**
- `src/bot_handler/conversations/delete_shop.py`:
  - "Delete Shop" button → show list of shops as inline keyboard → `CONFIRMING_DELETE_SHOP` with context: `{item_id, shop_id, shop_name}`
  - ✅ Yes → `delete_shop()` → IDLE
  - ❌ Cancel → IDLE

**How to test:** Local bot: item with 2 shops → delete one → confirm one shop remains in DynamoDB.

---

### T33: Tests — Delete Shop Flow
**Deliverables:**
- `tests/unit/conversations/test_delete_shop.py` (moto): confirm deletes correct shop, cancel leaves both shops intact

---

### T34: Rename Item Flow
**Deliverables:**
- `src/bot_handler/conversations/rename_item.py`:
  - "Rename" button → `AWAITING_NEW_NAME` with context: `{item_id, old_name}`
  - Text input → `CONFIRMING_RENAME`
  - ✅ Confirm → `update_item(name=new_name)` → IDLE
  - ❌ Cancel → IDLE

**How to test:** Local bot: rename item, verify updated name in DynamoDB and in `/my_monitorings` list.

---

### T35: Tests — Rename Item Flow
**Deliverables:**
- `tests/unit/conversations/test_rename_item.py` (moto): item name updated on confirm; old name preserved on cancel

---

### T36: Delete Monitoring Flow
**Deliverables:**
- `src/bot_handler/conversations/delete_monitoring.py`:
  - "Delete Monitoring" → `CONFIRMING_DELETE_MONITORING` with context: `{item_id, item_name}`
  - ✅ Yes → `delete_item()` + `delete_shop()` for all shops → IDLE
  - ❌ Cancel → IDLE

**How to test:** Local bot: create item with 2 shops, delete monitoring, verify item + both shops gone from DynamoDB.

---

### T37: Tests — Delete Monitoring Flow
**Deliverables:**
- `tests/unit/conversations/test_delete_monitoring.py` (moto): all shops deleted on confirm; all records intact on cancel

---

## Phase 6 — Price Monitoring Engine

### T38: Price Diff Logic + Notification Templates
**Deliverables:**
- `src/daily_monitor/price_diff.py`:
  - `PriceChangeEvent` dataclass: `change_type` (enum: NO_CHANGE, PRICE_UP, PRICE_DOWN, OUT_OF_STOCK, BACK_IN_STOCK), `old_price`, `new_price`, `shop`
  - `diff_price(old: Shop, new: ScrapedProduct) -> PriceChangeEvent` — Decimal comparison, currency-mismatch guard, None guards
- `src/daily_monitor/notifier.py`:
  - `format_notification(event: PriceChangeEvent, item_name: str) -> str` — templates from PLAN.md (price change with diff, out of stock, back in stock)
  - `send_notification(telegram_user_id: str, text: str) -> None` — calls Telegram Bot API `sendMessage`
- `src/shared/telegram_client.py`: thin async `httpx` wrapper around Telegram Bot API (sendMessage only for now)

**How to test:** `python -c "from daily_monitor.price_diff import diff_price; ..."` with test values. And: manually call `send_notification(your_user_id, 'test')` to verify Telegram delivery.

---

### T39: Tests — Price Diff + Notifications
**Deliverables:**
- `tests/unit/test_price_diff.py`:
  - Same price → `NO_CHANGE`
  - Price dropped (Decimal exact) → `PRICE_DOWN` with correct amounts
  - Price raised → `PRICE_UP`
  - In stock → out of stock → `OUT_OF_STOCK`
  - Out of stock → in stock → `BACK_IN_STOCK`
  - Currency mismatch → `NO_CHANGE` (incomparable)
  - Either side `None` price → `NO_CHANGE`
  - `0.1 + 0.2` Decimal case: no false alert
- `tests/unit/test_notifications.py`: formatted message strings for each change type match expected templates

---

### T40: Daily Monitor Handler + Local Runner Script
**Goal:** Full monitoring run works locally end-to-end.

**Deliverables:**
- `src/daily_monitor/handler.py`:
  - `run_monitor(item_id: str | None = None)` — if `item_id` given: monitor only that item; otherwise: all items/shops
  - Concurrent scraping via `asyncio.gather` + `asyncio.Semaphore(SCRAPE_CONCURRENCY)`
  - Per shop: scrape → `diff_price` → if changed: `update_shop()` + `send_notification()`
  - Failed scrape: log warning, set `availability=UNKNOWN`, continue batch (do not abort)
  - Lambda entry: `lambda_handler(event, context)` — parses `event` for optional `item_id`
- `local/scripts/run_daily_monitor.py` — loads `.env.local`, calls `run_monitor()` directly

**How to test:**
1. Create a monitoring via local bot
2. Temporarily lower the stored price in DynamoDB to force a diff
3. `python local/scripts/run_daily_monitor.py`
4. Receive Telegram notification about price change

---

### T41: Tests — Daily Monitor Handler
**Deliverables:**
- `tests/unit/test_daily_monitor.py` (moto + httpx MockTransport):
  - Price changed → `update_shop()` called, notification sent
  - No change → no update, no notification
  - Scrape failure → logged, other items continue processing
  - `item_id` filter → only that item processed
  - `shops_checked`, `price_changes_detected`, `scrape_errors` counters correct

---

## Phase 7 — /check_now + Lambda Wiring

### T42: /check_now Flow
**Goal:** User-triggered manual check with cooldown protection.

**Deliverables:**
- `src/bot_handler/commands/check_now.py`:
  - "Check Now" button → read `last_manual_check_at` from item record → compare with `MANUAL_CHECK_COOLDOWN_MINUTES`
  - If cooldown active: reply "Please wait X more minutes before checking this item again."
  - If ok: set `last_manual_check_at = now` on item → reply "⏳ Checking [item name]... I'll notify you when done."
  - Invoke daily monitor:
    - Local: call `run_monitor(item_id=item_id)` directly in background task
    - Lambda: `lambda:InvokeFunction` async call with `{"mode": "manual", "item_id": ..., "telegram_user_id": ...}`

**How to test:** Local bot: trigger Check Now → immediate "checking" reply → Telegram notification arrives. Trigger again within 10 min → cooldown message.

---

### T43: Tests — /check_now
**Deliverables:**
- `tests/unit/test_check_now.py` (moto):
  - Cooldown active → correct message, `last_manual_check_at` not updated, monitor not invoked
  - Cooldown elapsed → "checking" reply, `last_manual_check_at` updated, monitor invoked

---

### T44: Lambda Webhook Handler + Secret Token Validation
**Goal:** `bot_handler` Lambda entry point works with real API Gateway events.

**Deliverables:**
- `src/bot_handler/handler.py` updated:
  - `lambda_handler(event, context)` — extracts body + headers from API Gateway v2 event format
  - Validates `X-Telegram-Bot-Api-Secret-Token` header against `WEBHOOK_SECRET_TOKEN` env var; returns 401 if missing/wrong (never log the token value)
  - Feeds validated JSON body to aiogram Dispatcher as a Telegram Update
  - Returns `{"statusCode": 200}` on success
- `events/telegram_message.json` — sample API Gateway event for `sam local invoke`
- `events/eventbridge_event.json` — sample EventBridge cron event for daily-monitor

**How to test:** `sam local invoke BotHandler -e events/telegram_message.json` → logs show correct handler execution. Test with wrong secret token → 401 returned.

---

### T45: SAM Template + Lambda Packaging
**Goal:** Complete infrastructure definition. Both Lambdas build and invoke locally.

**Deliverables:**
- `template.yaml` complete:
  - `BotHandler` Lambda: API Gateway v2 trigger, env vars, IAM role (DynamoDB read/write on all 4 tables + `lambda:InvokeFunction` on DailyMonitor ARN)
  - `DailyMonitor` Lambda: EventBridge cron (`0 5 * * *`), env vars, IAM role (DynamoDB read/write on `users`, `items`, `shops` — no access to `conversation_state`), timeout 300s
  - All 4 DynamoDB tables with correct keys, GSIs, TTL attribute
  - `CommonLayer` Lambda Layer with `layers/common/requirements.txt`
- `Makefile` targets: `make test`, `make local-bot`, `make local-monitor`, `make build`, `make deploy`

**How to test:**
```bash
sam build
sam local invoke BotHandler -e events/telegram_message.json
sam local invoke DailyMonitor -e events/eventbridge_event.json
```
Both return expected responses. `make test` runs full test suite green.

---

## Task Summary

| # | Task | Type | Testable Via |
|---|------|------|--------------|
| T1 | Scraping viability verification | Script | CLI script |
| T2 | Project scaffold | Setup | `pytest` runs |
| T3 | Shared models + config | Code | Python import |
| T4 | Tests — models + config | Tests | `pytest tests/unit/test_models.py` |
| T5 | Local dev infrastructure | Infra | Docker + create_tables.py |
| T6 | BaseScraper + SSRF | Code | Python import |
| T7 | Tests — BaseScraper + SSRF | Tests | `pytest tests/unit/scrapers/test_base.py` |
| T8 | RozetkaScraper + TMP `/scrape` command | Code | Local bot |
| T9 | Tests — RozetkaScraper | Tests | `pytest tests/unit/scrapers/test_rozetka.py` |
| T10 | EpicentrkScraper | Code | Local bot |
| T11 | Tests — EpicentrkScraper | Tests | `pytest tests/unit/scrapers/test_epicentrk.py` |
| T12 | GenericScraper | Code | Local bot |
| T13 | Tests — GenericScraper | Tests | `pytest tests/unit/scrapers/test_generic.py` |
| T14 | DynamoDB client + User repo | Code | Python REPL + local DB |
| T15 | Tests — User repo | Tests | `pytest tests/unit/test_db_users.py` |
| T16 | Item repo | Code | Python REPL |
| T17 | Tests — Item repo | Tests | `pytest tests/unit/test_db_items.py` |
| T18 | Shop repo | Code | Python REPL |
| T19 | Tests — Shop repo | Tests | `pytest tests/unit/test_db_shops.py` |
| T20 | ConversationState repo | Code | Python REPL |
| T21 | Tests — ConversationState repo | Tests | `pytest tests/unit/test_db_conversation.py` |
| T22 | aiogram app + middleware + /start + /cancel | Code | Local bot |
| T23 | Tests — middleware + /start + /cancel | Tests | `pytest tests/unit/test_middleware.py` |
| T24 | Create monitoring — Scenario 1 | Code | Local bot + DynamoDB |
| T25 | Tests — Create monitoring S1 | Tests | `pytest` |
| T26 | Create monitoring — Scenario 2 + remove TMP command | Code | Local bot |
| T27 | Tests — Create monitoring S2 | Tests | `pytest` |
| T28 | /my_monitorings + item view | Code | Local bot |
| T29 | Tests — /my_monitorings + item view | Tests | `pytest` |
| T30 | Add shop flow | Code | Local bot + DynamoDB |
| T31 | Tests — Add shop | Tests | `pytest` |
| T32 | Delete shop flow | Code | Local bot + DynamoDB |
| T33 | Tests — Delete shop | Tests | `pytest` |
| T34 | Rename item flow | Code | Local bot + DynamoDB |
| T35 | Tests — Rename item | Tests | `pytest` |
| T36 | Delete monitoring flow | Code | Local bot + DynamoDB |
| T37 | Tests — Delete monitoring | Tests | `pytest` |
| T38 | Price diff + notification templates | Code | Python REPL |
| T39 | Tests — price diff + notifications | Tests | `pytest` |
| T40 | Daily monitor handler + local runner script | Code | `run_daily_monitor.py` + Telegram |
| T41 | Tests — daily monitor handler | Tests | `pytest` |
| T42 | /check_now flow | Code | Local bot |
| T43 | Tests — /check_now | Tests | `pytest` |
| T44 | Lambda webhook handler + secret validation | Code | `sam local invoke` |
| T45 | SAM template + Lambda packaging | Infra | `sam build && sam local invoke` |

**Total: 45 tasks** (23 implementation, 21 tests, 1 infra setup)
