# Telegram Price Monitoring Bot — Architecture Analysis & Recommendations

## Context

Greenfield project. Directory `price-monitoring-bot-v1` is empty.  
Goal: production-ready serverless Telegram bot on AWS that periodically checks shop prices,
detects changes, and notifies users. Before writing any code, the following stack choices,
security issues, and design decisions must be resolved.

---

## Recommended Technology Stack

### Runtime & Libraries

| Layer | Choice | Rationale |
|---|---|---|
| Language | Python 3.12 | Best Lambda support, rich scraping ecosystem |
| Telegram | `aiogram` v3 | Webhook-native by design, proper middleware/router system, async-first from the ground up; better fit than PTB for stateless Lambda (see Design Issue #1) |
| HTTP client | `httpx` (async) | Modern async HTTP, connection pooling, better than `requests` in Lambda |
| HTML parsing | `selectolax` | Fast Lexbor-based parser; much lighter than BS4, ideal for Lambda zip |
| Price parsing | `price-parser` (Zyte) | Normalises `"$499.99"`, `"£415"` → `Price(amount, currency)` — returns `Decimal`, never `float` |
| Data validation | `pydantic` v2 | Model validation, settings management |
| IaC | AWS SAM | Native Lambda tooling, local invoke, simpler than Terraform for Lambda-heavy projects |
| Packaging | AWS Lambda Layers (shared deps) | Keeps each function zip small |
| Observability | `aws-lambda-powertools` | Structured logging, X-Ray tracing, CloudWatch EMF metrics — zero boilerplate |
| Retry logic | `tenacity` | Declarative retry with exponential backoff; replaces manual retry loops in scrapers |
| ID generation | `python-ulid` | Spec-compliant ULID generation; maintained, lightweight |
| Testing — AWS mocks | `moto` | In-process AWS service mocks (DynamoDB, Lambda); no real AWS account needed in CI |
| Testing — async | `pytest-asyncio` | Async test function support; required for testing `httpx`/async scraper code |

### AWS Services

```
API Gateway v2 (HTTP API)
    └── Lambda: bot-handler (zip, ~8MB)        ← Telegram webhook receiver + FSM
            └── DynamoDB                       ← all state
EventBridge Scheduler (cron 0 5 * * *)
    └── Lambda: daily-monitor (Docker image)   ← two-pass scrape loop (httpx → Playwright)
            └── DynamoDB                       ← read items/shops, write updated prices
            └── Telegram API                   ← send notifications on change
ECR                                            ← daily-monitor Docker image (~400MB)
SSM Parameter Store                            ← bot token, webhook secret
CloudWatch Logs + Alarms                       ← ops visibility
```

### Why no SQS?

Daily batch job — correctness over throughput. A single concurrent Lambda is sufficient:
- Timeout budget: 15 min → with concurrent scraping (~10 parallel requests), ~900+ shop URLs are feasible
- Zero queue infrastructure to manage
- Failures visible directly in CloudWatch Logs via structured logging (Lambda Powertools)
- If scale grows later, async Lambda invocation can be added without changing bot-handler

---

## Open Security Issues (Must Decide Before Coding)

### 1. Telegram Webhook Authentication
**Risk**: Any actor that knows your API Gateway URL can POST fake updates.  
**Fix**: Set a `secret_token` when registering the webhook with Telegram. Validate the
`X-Telegram-Bot-Api-Secret-Token` header in every Lambda invocation before processing.  
**V1 approach**: Pass as a Lambda environment variable (`WEBHOOK_SECRET_TOKEN`). Never log it.  
**Backlog**: Migrate to SSM Parameter Store SecureString (see Backlog section).

### 2. SSRF via User-Submitted URLs
**Risk**: User sends `http://169.254.169.254/latest/meta-data/` — Lambda/Playwright fetches it and leaks cloud credentials.  
**V1 approach**: Pre-resolve the hostname via `socket.getaddrinfo()` **before** launching Playwright. Reject if any resolved IP is RFC-1918 or link-local:
```python
import socket, ipaddress
from urllib.parse import urlparse

def is_safe_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    for _, _, _, _, addr in socket.getaddrinfo(parsed.hostname, None):
        ip = ipaddress.ip_address(addr[0])
        if ip.is_private or ip.is_link_local or ip.is_loopback:
            return False
    return True
```
Called in `scraper.py` before `page.goto()`. If `False`, return `ScrapedProduct(availability=UNKNOWN)` and log a warning.  
**Backlog**: Add closed domain allowlist (see Backlog item B4).

### 3. Bot Token & Secret Storage
**Risk**: Committing tokens to git or printing them in logs leaks credentials permanently.  
**V1 approach**: Both `BOT_TOKEN` and `WEBHOOK_SECRET_TOKEN` passed as Lambda environment
variables via SAM `template.yaml`. Values sourced from a local `.env` file (git-ignored) at
deploy time — never hard-coded in source.  
**Backlog**: Migrate both to SSM Parameter Store SecureString (see Backlog section).

### 4. IAM Least Privilege + Audit Fields
Each Lambda has a separate IAM execution role scoped to only what it touches:
- `bot-handler`: DynamoDB read/write on all four tables + `lambda:InvokeFunction` on `daily-monitor` ARN only
- `daily-monitor`: DynamoDB read/write on `users`, `items`, and `shops` tables only (no access to `conversation_state`)

**Risk if ignored**: A compromised Lambda can pivot to other AWS resources.

**Audit fields** — added to `items` and `shops` to record which Lambda wrote each record:

| Field | Set by | Value |
|---|---|---|
| `created_by` | Lambda that creates the record | `"bot-handler"` |
| `updated_by` | Lambda that last modified the record | `"bot-handler"` or `"daily-monitor"` |

Both values are sourced from the `AWS_LAMBDA_FUNCTION_NAME` environment variable, which AWS sets automatically on every Lambda invocation — no manual configuration needed. This makes audit fields self-maintaining: renaming a Lambda function automatically updates what gets written.

`updated_by` is most operationally useful on `shops`, since both Lambdas write to it:
- `bot-handler` creates the shop record and sets initial price
- `daily-monitor` updates `current_price`, `availability_status`, and `updated_at` on each monitoring run

These fields complement IAM: IAM *prevents* unauthorized writes; audit fields *record* which authorized actor made a change, useful when debugging unexpected price updates or availability flips.

### 5. User Identity & Future Sharing Feature
The original spec put `user_phone` on `Item` as a hook for a future "share monitoring with other users" feature. This has been redesigned:

**Resolution**: `user_phone` is removed from `Item`. A separate `users` table is added, populated automatically on first bot interaction. Sharing will work by @username lookup.

**New table: `users`**
```
Table: users
  PK: telegram_user_id  (string)
  Attributes: username (string, optional — not all Telegram users have one),
              first_name, registered_at, last_seen_at
  GSI: GSI-username-PK=username  ← enables /share @username lookup
```

**Write strategy — upsert on every interaction:**  
Every time the bot receives any message or callback from a user, it upserts the `users` record using DynamoDB `update_item` with:
```
SET username = :username,
    first_name = :first_name,
    last_seen_at = :now,
    registered_at = if_not_exists(registered_at, :now)
```
This keeps `username` and `first_name` current (users can rename themselves in Telegram at any time) while preserving the original `registered_at` timestamp.

**Sharing flow (future feature, data model ready now)**:
1. User A runs `/share` on a monitoring, enters `@username` of recipient
2. Bot queries `users` GSI by username → resolves `telegram_user_id` of User B
3. If User B exists in table: copy monitoring to User B's account, notify User B
4. If not found: reply "User @xyz hasn't started this bot yet — ask them to send /start first"

**Important constraint**: Telegram bots cannot search users by username via the API. The `users` table is populated only when a user sends any message to the bot. User B must have interacted with the bot at least once for sharing to work.

**V1 scope**: The `users` table is upserted on every bot interaction, but no sharing commands are implemented yet. This makes the sharing feature a zero-migration backlog item.

### 6. Rate Limiting / Abuse Prevention
A user spamming `/check_now` would trigger a Lambda scrape per invocation.  
**Fix**: Store `last_manual_check_at` (ISO-8601 UTC timestamp) on each `Item` record in DynamoDB.
Before running a manual check, compare `now - last_manual_check_at` against the configured cooldown.

**Cooldown is configurable** via Lambda environment variable `MANUAL_CHECK_COOLDOWN_MINUTES`.  
Default: `10` minutes. Bot reads this at startup via `config.py`.

If the cooldown has not elapsed, the bot replies:
> "Please wait X more minutes before checking this item again."

`last_manual_check_at` is updated on the `items` table by `bot-handler` after each successful
`/check_now` invocation (not by `daily-monitor`, which runs automatically).

---

## Open Design Issues (Must Decide Before Coding)

### 1. Conversation State FSM

**Why aiogram v3 over python-telegram-bot:**  
`python-telegram-bot`'s `ConversationHandler` manages FSM state in-memory, which assumes a long-running process. Lambda is stateless — every invocation is cold to the previous one. PTB's ConversationHandler is therefore useless here, and you would carry its weight without using its main feature.

`aiogram v3` is a better fit for three reasons:
- **Webhook-native**: designed around single-request processing, no background runner assumed.
- **Middleware system**: a single outer middleware can upsert the `users` table on every incoming Update — one place, zero repetition across handlers.
- **Router system**: handlers are organised into `Router` objects (one per feature: `create_monitoring`, `manage_monitoring`, etc.) and composed in `handler.py`. This maps cleanly to the `conversations/` module structure and keeps each flow self-contained.

Since the FSM state must survive across Lambda invocations regardless of library choice, a custom DynamoDB-backed FSM is required. aiogram v3 does not fight this; PTB would.

Multi-step bot flows require remembering where each user is in the conversation **across Lambda invocations** (Lambda is stateless). Storage: DynamoDB `conversation_state` table with 30-minute TTL.

**Schema per record:**
```
PK: telegram_user_id
step: ConversationStep (enum string)
context: JSON string  ← temporary data for the current flow
ttl: epoch seconds    ← DynamoDB auto-deletes after 30 min of inactivity
```

**All FSM states (`ConversationStep` enum):**

```python
class ConversationStep(str, Enum):
    IDLE                           = "IDLE"
    AWAITING_ITEM_NAME             = "AWAITING_ITEM_NAME"
    AWAITING_SHOP_URLS             = "AWAITING_SHOP_URLS"
    AWAITING_EXISTING_ITEM_ACTION  = "AWAITING_EXISTING_ITEM_ACTION"
    CONFIRMING_CREATE              = "CONFIRMING_CREATE"
    AWAITING_NEW_SHOP_URL          = "AWAITING_NEW_SHOP_URL"
    CONFIRMING_ADD_SHOP            = "CONFIRMING_ADD_SHOP"
    CONFIRMING_DELETE_SHOP         = "CONFIRMING_DELETE_SHOP"
    AWAITING_NEW_NAME              = "AWAITING_NEW_NAME"
    CONFIRMING_RENAME              = "CONFIRMING_RENAME"
    CONFIRMING_DELETE_MONITORING   = "CONFIRMING_DELETE_MONITORING"
```

**Flow 1 — Create monitoring (Scenario 1: name first)**
```
IDLE
  → user types item name (plain text, not a URL)
AWAITING_SHOP_URLS   context: {item_name}
  → user sends one or more URLs
CONFIRMING_CREATE    context: {item_name, urls: [...]}
  → user taps ✅ Confirm
    → create Item + Shops in DB → IDLE
  → user taps ❌ Cancel → IDLE
```

**Flow 2 — Create monitoring (Scenario 2: URL first)**
```
IDLE
  → user sends a URL (detected by URL regex)
  → bot scrapes URL → gets product name
  → if URL already tracked as a shop:
      → reply "Already monitoring this URL" → IDLE
  → if product name matches an existing item (user's items only):
AWAITING_EXISTING_ITEM_ACTION   context: {url, scraped_name, candidate_item_ids: [...]}
      → user taps "Add to existing monitoring"  → AWAITING_NEW_SHOP_URL (flow 3)
      → user taps "Create new monitoring"
CONFIRMING_CREATE   context: {item_name: scraped_name, urls: [url]}
        → user confirms → create → IDLE
  → if no match found:
CONFIRMING_CREATE   context: {item_name: scraped_name, urls: [url]}
      → user confirms → create → IDLE
```

**Flow 3 — Add shop to existing monitoring**
```
(triggered from /my_monitorings → select item → "Add Shop" button)
AWAITING_NEW_SHOP_URL   context: {item_id}
  → user sends URL
  → bot scrapes URL
CONFIRMING_ADD_SHOP   context: {item_id, url, shop_name (display label), scraped_price, scraped_availability}
  → user taps ✅ Confirm → create Shop record (new ULID shop_id) → IDLE
  → user taps ❌ Cancel → IDLE
```

**Flow 4 — Delete shop**
```
(triggered from item view → "Delete Shop" → inline list of shops)
CONFIRMING_DELETE_SHOP   context: {item_id, shop_id, shop_name (for display)}
  → user taps ✅ Yes, delete → delete Shop by PK=item_id SK=shop_id → IDLE
  → user taps ❌ Cancel → IDLE
```

**Flow 5 — Rename item**
```
(triggered from item view → "Rename Item")
AWAITING_NEW_NAME   context: {item_id, old_name}
  → user types new name
CONFIRMING_RENAME   context: {item_id, new_name}
  → user taps ✅ Confirm → update Item.name → IDLE
  → user taps ❌ Cancel → IDLE
```

**Flow 6 — Delete monitoring**
```
(triggered from item view → "Delete Monitoring")
CONFIRMING_DELETE_MONITORING   context: {item_id, item_name}
  → user taps ✅ Yes, delete → delete Item + all its Shops → IDLE
  → user taps ❌ Cancel → IDLE
```

**Flow 7 — Manual check (`/check_now`)**
```
No persistent FSM state needed.
Bot reads item_id from callback_data or /check_now inline keyboard selection.

1. bot_handler checks last_manual_check_at vs cooldown:
   → if cooldown active: reply "Please wait X more minutes." → done

2. bot_handler updates last_manual_check_at = now on the item record in DynamoDB

3. bot_handler invokes daily_monitor Lambda ASYNC (InvocationType='Event')
   with payload: {"mode": "manual", "item_id": "01J2...", "telegram_user_id": "123456"}

4. bot_handler replies immediately: "⏳ Checking [item name]... I'll notify you when done."

5. daily_monitor receives the event, scrapes all shops for that item,
   updates DynamoDB, sends Telegram notification(s) directly to the user.
   If no changes: sends "✅ No changes detected for [item name]."
```
`bot_handler` IAM role gains `lambda:InvokeFunction` permission on `daily_monitor` ARN only.

**Global escape hatch**: Any `/cancel` command or `/start` command resets state to `IDLE`
regardless of current step. Stale states auto-expire via DynamoDB TTL after 30 minutes.

### 2. DynamoDB Table Schema
Single-table design vs multi-table. For this domain, single-table is overkill;
three focused tables are cleaner and easier to query:

```
Table: users
  PK: telegram_user_id  (string)
  Attributes: username (optional), first_name, registered_at
  GSI: GSI-username → PK=username  ← for future /share @username lookup

Table: items
  PK: telegram_user_id  (string)
  SK: item_id           (string, ULID)
  Attributes: name, created_at, updated_at, created_by, updated_by,
              last_manual_check_at (ISO-8601 UTC, optional — set on first /check_now)

Table: shops
  PK: item_id           (string)
  SK: shop_id           (string, ULID)
  Attributes: shop_name, product_url, current_price (map: {amount, currency}),
              availability_status, created_at, updated_at, created_by, updated_by
  Note: URL deduplication done in code — before inserting, query all shops for item_id
        and reject if any existing record has the same product_url

Table: conversation_state
  PK: telegram_user_id  (string)    ← partition key only
  Attributes: step, context (JSON string), ttl (epoch seconds)

GSI on items: GSI1-PK=item_id  ← needed by daily-monitor to resolve item name/owner from item_id
```

**Total: 4 tables** — `users`, `items`, `shops`, `conversation_state`.

### 3. Telegram Callback Data Size Limit
Inline keyboard `callback_data` is limited to **64 bytes**.  
UUIDs are 36 bytes; if you embed item_id + action, you're near the limit.

**Fix**: Use ULIDs (26 chars) as IDs. Encode callback as `ACT:ITEMID` — e.g., `VIEW:01J2...`
(31 bytes), leaving room for action prefixes.

### 4. Scraper Architecture — Two-Pass Hybrid (httpx → Playwright)

**Verified scraping requirements** (from T1 httpx probe + T2 Playwright PoC, 10 sites tested):

| Site | httpx result | Playwright | Price via | Anti-bot |
|---|---|---|---|---|
| Rozetka | 403 blocked | ✓ required | CSS `.product-price__big` | Cloudflare |
| Mega Mattress | 518-byte stub | ✓ required | OG meta `product:price:amount` | custom JS PoW |
| Kronas | 403 blocked | ✓ required | `itemprop="price"` | Cloudflare |
| Foxtrot | 200, price JS-rendered | ✓ required | JSON-LD | price not in static HTML |
| Meblevysvit | ✓ works | — | JSON-LD | none |
| Hafele Shop | ✓ works | — | analytics datalayer script | none |
| Comfy | ✓ works | — | JSON-LD | none |
| Agromat | ✓ works | — | JSON-LD | none |
| Epicentrk | ✓ works | — | `itemprop="price"` | none |
| Laterem | ✓ works | — | JSON-LD | none |

**Result: 6 sites work with fast httpx; 4 require Playwright headless Chromium.**  
Standard Playwright (no stealth plugins) successfully bypasses both Cloudflare Managed Challenge and the custom JS proof-of-work on all tested sites.

**Architecture: try httpx first, escalate to Playwright only when needed.**

Sites known to block httpx are pre-configured in `PLAYWRIGHT_REQUIRED` to skip the fast path. For all other sites, httpx runs first; if it returns a challenge page or no price, Playwright is used automatically.

**Price extraction chain** (applied by both httpx and Playwright passes, in order):
1. CSS selector (site-specific, if configured)
2. OG meta `product:price:amount`
3. `[itemprop="price"]` attribute — common on WooCommerce, OpenCart, Bitrix
4. JSON-LD `"price"` field in `<script type="application/ld+json">`
5. Analytics datalayer: `"price":"…"` in any `<script>` tag (covers Hafele-style sites)

**Lambda packaging:**
Since `daily_monitor` now needs Playwright + Chromium (~300MB), it must package as a **Docker image** Lambda. `bot_handler` stays as a zip Lambda — no browser needed.

- `bot_handler`: `PackageType: Zip`, shared Lambda Layer, ~8MB
- `daily_monitor`: `PackageType: Image`, ECR-hosted, ~400MB, `MemorySize: 1024`

**Playwright in Lambda (Docker):**
```dockerfile
FROM public.ecr.aws/lambda/python:3.12
RUN pip install playwright httpx price-parser tenacity aws-lambda-powertools python-ulid pydantic
RUN playwright install chromium
RUN playwright install-deps chromium
COPY . ${LAMBDA_TASK_ROOT}
CMD ["handler.lambda_handler"]
```
Launch arg required in Lambda: `--no-sandbox` (no user namespace in Lambda runtime).

**Pre-configured Playwright domains** (skip httpx, go straight to browser):
```python
PLAYWRIGHT_REQUIRED = {
    "bt.rozetka.com.ua", "rozetka.com.ua",
    "kronas.com.ua",
    "www.foxtrot.com.ua", "foxtrot.com.ua",
    "mega-mattress.com",
}
```

**Concurrent scraping:**
- httpx sites: `asyncio.gather` with `asyncio.Semaphore(SCRAPE_CONCURRENCY)` — cheap and parallel
- Playwright sites: share a **single browser instance** per Lambda invocation; one `BrowserContext` per URL isolates cookies and state between sites
- Sequential baseline: 150 shops × 5s = ~12.5 min; with concurrency 10 → ~1.5 min; well within 5-min timeout

All scrape results (including failures) are collected before any DynamoDB writes or notifications are sent. A failed individual scrape is logged and treated as `availability = UNKNOWN` for that run — it does not abort the batch.

**Retry logic:**
- httpx path: `tenacity` 3 attempts, backoff 1s → 2s → 4s; 403 not retried (logged as warning)
- Playwright path: no retry — Playwright handles network retries internally; 60s `goto` timeout

**Key dependencies** (`daily_monitor` only):
- `playwright` — headless Chromium for JS-protected sites
- `httpx[http2]` — async static HTML fast path
- `price-parser` (Zyte) — normalises price strings to `Price(amount, currency)`
- `tenacity` — exponential backoff on httpx path

Note: `selectolax` removed — CSS selectors applied via Playwright's DOM API; regex covers the httpx extraction chain without a separate parser.

**Scraper module layout** (`daily_monitor/scrapers/`):

```
daily_monitor/scrapers/
  __init__.py           ← ScraperFactory: domain → scraper + two-pass dispatch logic
  base.py               ← BaseScraper, ScrapedProduct dataclass, extraction chain helpers
  httpx_scraper.py      ← httpx fast path (challenge detection + full extraction chain)
  playwright_scraper.py ← Playwright slow path (shared browser, same extraction chain)
  rozetka.py            ← Rozetka-specific selectors (extends PlaywrightScraper)
  generic.py            ← two-pass GenericScraper for unknown shops
```

**`ScrapedProduct` dataclass** (in `base.py` — unchanged):
```python
@dataclass
class ScrapedProduct:
    shop_name: str
    product_name: str | None
    price: Price | None           # Price(amount, currency) from price-parser
    availability: AvailabilityStatus
```

**`ScraperFactory`** (in `__init__.py`):
```python
PLAYWRIGHT_REQUIRED = {
    "bt.rozetka.com.ua", "rozetka.com.ua",
    "kronas.com.ua",
    "www.foxtrot.com.ua", "foxtrot.com.ua",
    "mega-mattress.com",
}

REGISTRY: dict[str, type[BaseScraper]] = {
    "bt.rozetka.com.ua": RozetkaScraper,   # Playwright, CSS selectors
    "rozetka.com.ua":    RozetkaScraper,
}

def get_scraper(url: str) -> BaseScraper:
    domain = urlparse(url).netloc.removeprefix("www.")
    cls = REGISTRY.get(domain, GenericScraper)
    return cls()
```

**`RozetkaScraper`** — verified selectors from T2 testing (corrects PLAN.md original):
```python
class RozetkaScraper(PlaywrightScraper):
    SHOP_NAME = "Rozetka"
    # NOTE: "h1.product__title" is WRONG — actual H1 class is "d-inline h4", use plain h1
    NAME_SELECTOR  = "h1"
    PRICE_SELECTOR = ".product-price__big"
    STOCK_SELECTOR = "[class*=status]"   # catches "Товар закінчився" (product ended)
```

**`GenericScraper`** — two-pass with full extraction chain:
```python
class GenericScraper(BaseScraper):
    async def scrape(self, url: str) -> ScrapedProduct:
        # Pass 1: httpx (fast, ~2s) — skipped for PLAYWRIGHT_REQUIRED domains
        result = await self._try_httpx(url)
        if result:
            return result
        # Pass 2: Playwright fallback (~15-30s)
        return await self._try_playwright(url)
```

**Availability mapping** from schema.org (used by `GenericScraper`):
```python
SCHEMA_AVAILABILITY = {
    "https://schema.org/InStock":      AvailabilityStatus.IN_STOCK,
    "https://schema.org/OutOfStock":   AvailabilityStatus.OUT_OF_STOCK,
    "https://schema.org/PreOrder":     AvailabilityStatus.IN_STOCK,
    "https://schema.org/Discontinued": AvailabilityStatus.OUT_OF_STOCK,
}
```

### 5. user_phone vs telegram_user_id Inconsistency
The spec lists `user_phone` as a field on `Item` but the authorization model uses `telegram_user_id`.
Telegram bots do not receive a user's phone number unless the user explicitly shares it via
a `KeyboardButton(request_contact=True)`.

**Options**:
1. Remove `user_phone` entirely; use only `telegram_user_id` (recommended)
2. Optionally collect phone for SMS fallback notifications (requires extra flow + Twilio/SNS)

### 6. Currency Handling

**Storage format** (DynamoDB map attribute on each `shops` record):
```json
"current_price": {"amount": "499.99", "currency": "USD"}
```
`currency` is an ISO 4217 code (USD, EUR, GBP, JPY, …). `amount` is stored as a DynamoDB **String** representing a `Decimal` value — never a native DynamoDB Number, because DynamoDB Number uses floating-point internally and will silently corrupt values like `499.99`.

**Why `Decimal`, not `float`:**  
`float` cannot represent most decimal fractions exactly. For example, `0.1 + 0.2` evaluates to `0.30000000000000004` in Python, which would produce false price-change alerts on every monitoring run. `price-parser` already returns `Decimal` — preserve that type through the entire pipeline: parse → compare → store. Never cast to `float` at any stage.

**Parsing flow** (inside each scraper):
1. Scraper extracts raw price string from HTML: e.g., `"$499.99"`, `"£415"`, `"€459,00"`
2. `price-parser` converts the raw string to `Price(amount: Decimal, currency: str)`
3. `amount` is kept as `Decimal` through all comparisons and stored as a string in DynamoDB
4. If parsing fails (returns `None`): set `availability_status = UNKNOWN`, skip price comparison for this run

**Comparison logic** (in `daily_monitor/handler.py`):
- Both `old.amount` and `new.amount` are `Decimal` — comparison is exact, no rounding artefacts
- If currencies differ → treat as incomparable, no alert
- If either side is `None` → skip comparison

Comparison is **per-shop only** — no cross-shop or cross-currency diffing.

**Notification display**: always show the raw currency symbol + amount as formatted by the scraper (e.g., `$499.99`) so users see what the shop actually shows, not a converted value.

### 7. Item Deduplication (Scenario 2)
When a user sends a URL, the bot detects duplicates in two stages:

**Stage 1 — URL-level (shop dedup):**
Query all `shops` for all of the user's `items`. If any shop already has `product_url == submitted_url`: reply "You're already monitoring this URL" → IDLE. This is an exact string match (normalized: strip trailing slash, lowercase scheme+host).

**Stage 2 — Item-level grouping:**
If the URL is new, scrape it to get the product name, then show the user their existing items as an inline keyboard. Let the user pick: "Add this shop to [existing item]" or "Create new monitoring". No fuzzy name matching — the user decides.

Implementation: `db.get_all_shops_for_user(telegram_user_id)` → joins `items` (by user) + `shops` (by item_id via GSI). Returns list of `(item_id, item_name, product_url)` tuples for comparison.

### 8. Daily Monitor Lambda Timeout Budget
Lambda maximum is 15 minutes. With concurrent scraping (semaphore-limited), the effective throughput increases dramatically versus a sequential loop.  
**Safe capacity**: with concurrency 10 and ~1s average per URL, ~900 URLs comfortably fit within a 5-minute timeout.  
**Config**: Set `Timeout: 300` (5 min) on daily-monitor Lambda in SAM template; raise only if user base grows large. Set `SCRAPE_CONCURRENCY: 10` as Lambda environment variable (tunable without redeployment).  
**Monitoring**: CloudWatch alarm on `Duration` metric (via Lambda Powertools metrics) if approaching 80% of timeout budget.

### 9. Deployment & Secrets Bootstrap
Secrets (`BOT_TOKEN`, `WEBHOOK_SECRET_TOKEN`) are injected as Lambda environment variables at
deploy time. SAM reads them from a local `samconfig.toml` or `--parameter-overrides` flag
sourced from a git-ignored `.env` file. No runtime secret fetching — zero cold-start penalty.

### 10. Observability — AWS Lambda Powertools

Both Lambdas use `aws-lambda-powertools` as the observability layer. This replaces manual `logging`, `boto3` metrics calls, and any hand-rolled tracing setup.

**Structured logging:**  
All log output is JSON, emitted via the Powertools `Logger`. Every log line automatically includes `function_name`, `cold_start`, `request_id`, and any fields injected via the `inject_lambda_context` decorator. In CloudWatch Logs Insights, this means structured queries instead of grepping raw text.

Log levels:
- `INFO` — normal operation (item checked, no changes)
- `WARNING` — recoverable issues (403 from shop, price parse failed, scrape returned UNKNOWN)
- `ERROR` — unexpected exceptions that abort processing for an item

**X-Ray tracing:**  
The `Tracer` decorator wraps Lambda handlers and key internal functions. Produces service maps in AWS X-Ray showing time spent in DynamoDB, HTTP scrape calls, and Telegram API calls. No manual segment management required.

**Custom CloudWatch metrics (EMF):**  
The `Metrics` utility emits custom metrics at zero cost via Embedded Metric Format (structured log lines CloudWatch interprets as metric data points). Metrics to emit:
- `shops_checked` — total shop URLs processed per daily run
- `price_changes_detected` — number of price changes found
- `scrape_errors` — number of failed scrapes (403, timeout, parse failure)
- `notifications_sent` — Telegram messages sent per run

These metrics feed the CloudWatch alarm on daily-monitor Duration and give operational visibility without a paid metrics backend.

### 11. Testing Strategy

**Unit tests** (`tests/unit/`):
- Scrapers: each scraper class tested against saved HTML fixtures (real HTML snapshots of target shop product pages). Fixtures committed to the repo. Tests verify correct extraction of price, product name, and availability status, including edge cases (out-of-stock, missing price, malformed HTML).
- Price diff logic: test all branches of the comparison function — same price, price up, price down, currency mismatch, missing price on either side.
- Notification templates: test formatted message output for each notification type.
- FSM transitions: test that each conversation step produces the correct next state and context.

**AWS service mocking — `moto`:**  
All DynamoDB interactions are tested using `moto`, which intercepts `boto3` calls in-process and emulates AWS behaviour without any real AWS account. Tests create tables via `moto`, run the actual `db.py` functions against them, and assert on the resulting DynamoDB state. No patching of individual `boto3` calls — the real code path runs end-to-end against the mock.

**Async test support — `pytest-asyncio`:**  
All scraper functions and the daily-monitor handler are `async`. Tests use `pytest-asyncio` with `asyncio_mode = "auto"` in `pytest.ini` so async test functions run without boilerplate. `httpx`'s built-in `MockTransport` is used to feed canned HTTP responses to scraper tests without network I/O.

**Integration tests** (`tests/integration/`):
- Deploy to a `dev` SAM stack and run end-to-end: create an item via the bot, trigger `/check_now`, verify DynamoDB records updated and Telegram notification received.
- Not run in CI by default (require AWS credentials and a live bot token); run manually before each release.

**Test toolchain:**
- `pytest` — test runner
- `pytest-asyncio` — async test support
- `moto` — AWS service mocks (DynamoDB)
- `httpx` MockTransport — HTTP response mocking for scrapers
- HTML fixtures in `tests/fixtures/` — one `.html` file per shop per scenario (in-stock, out-of-stock, missing price)

---

## Proposed Project Directory Structure

```
price-monitoring-bot-v1/
├── template.yaml                   ← AWS SAM template (all Lambda + infra)
├── Makefile                        ← deploy, test, invoke-local targets
├── requirements.txt                ← shared top-level deps for reference
├── pytest.ini                      ← asyncio_mode = "auto", testpaths
│
├── layers/
│   └── common/                     ← Lambda Layer: shared libs for bot_handler
│       └── requirements.txt        ← httpx, pydantic, aws-lambda-powertools,
│                                      tenacity, python-ulid
│
├── src/
│   ├── bot_handler/                ← Lambda zip: webhook receiver + FSM
│   │   ├── handler.py
│   │   ├── commands/               ← /start, /my_monitorings, /check_now
│   │   ├── conversations/          ← FSM steps (create, add_shop, rename, delete)
│   │   └── requirements.txt
│   │
│   ├── daily_monitor/              ← Lambda Docker image: two-pass scrape loop
│   │   ├── Dockerfile              ← python:3.12 + playwright install chromium
│   │   ├── handler.py              ← loads all items/shops, runs concurrent scrape, notifies
│   │   ├── notifier.py             ← Telegram message templates
│   │   ├── requirements.txt        ← playwright, httpx, price-parser, tenacity, etc.
│   │   └── scrapers/
│   │       ├── __init__.py         ← ScraperFactory (domain → scraper + two-pass dispatch)
│   │       ├── base.py             ← BaseScraper, ScrapedProduct, extraction chain helpers
│   │       ├── httpx_scraper.py    ← httpx fast path (challenge detect + extraction chain)
│   │       ├── playwright_scraper.py ← Playwright slow path (shared browser instance)
│   │       ├── rozetka.py          ← RozetkaScraper: h1, .product-price__big, [class*=status]
│   │       └── generic.py          ← GenericScraper: two-pass, full extraction chain
│   │
│   └── shared/                     ← shared code (imported by all Lambdas via Layer)
│       ├── db.py                   ← DynamoDB client + table wrappers (Decimal-safe serialisation)
│       ├── models.py               ← Pydantic models (Item, Shop, ConversationState); Price uses Decimal
│       ├── config.py               ← Settings from env vars (BOT_TOKEN, SCRAPE_CONCURRENCY, etc.)
│       └── telegram_client.py      ← Thin wrapper for Telegram Bot API calls
│
├── local/
│   └── scripts/
│       ├── verify_scraping.py      ← T1: httpx probe (completed — identified blocked sites)
│       └── scrape_playwright.py    ← T2: two-pass PoC (completed — 10/10 sites verified)
│
└── tests/
    ├── fixtures/                   ← saved HTML snapshots for scraper unit tests
    │   ├── rozetka_in_stock.html
    │   ├── rozetka_out_of_stock.html
    │   ├── epicentrk_in_stock.html
    │   └── generic_json_ld.html
    ├── unit/
    │   ├── scrapers/               ← unit tests per scraper against HTML fixtures
    │   ├── test_price_diff.py      ← price comparison logic, Decimal edge cases
    │   ├── test_fsm.py             ← FSM state transitions
    │   └── test_notifications.py   ← notification message formatting
    └── integration/                ← requires live AWS dev stack; not run in CI
```

---

## Decisions — RESOLVED

| # | Decision | Resolution |
|---|---|---|
| 1 | User identity & sharing | `user_phone` removed from `Item`; new `users` table stores `username` for future @username-based sharing; populated on every bot interaction |
| 2 | Scraper architecture | Two-pass hybrid: httpx fast path → Playwright fallback. 6/10 tested sites work with httpx (JSON-LD, itemprop, datalayer extraction); 4 require Playwright (Rozetka/Kronas: Cloudflare, Mega Mattress: JS PoW, Foxtrot: JS-rendered price). `daily_monitor` packages as Docker image (Playwright + Chromium, ~400MB); `bot_handler` stays zip. `selectolax` removed — extraction chain uses regex for httpx path and Playwright DOM API for browser path. |
| 3 | URL allowlist | Open (any URL accepted); block RFC-1918 + link-local IPs before request as SSRF mitigation |
| 4 | IaC tool | AWS SAM |
| 5 | DynamoDB design | Multi-table (4 tables: `users`, `items`, `shops`, `conversation_state`) |
| 6 | Price storage format | Structured `{"amount": "499.99" (Decimal as string), "currency": "USD"}` — `Decimal` throughout; never `float`; compare per-shop only |
| 7 | Conversation state storage | DynamoDB with TTL (30-minute session expiry) |
| 8 | Fan-out mechanism | No SQS — single concurrent Lambda loop (daily-monitor) with asyncio semaphore (default concurrency 10), timeout 5 min |
| 9 | Scraper concurrency | `asyncio.gather` with `asyncio.Semaphore(SCRAPE_CONCURRENCY)` — configurable via env var; reduces daily-monitor runtime from ~12 min to ~1.5 min for 150 shops |
| 10 | Retry logic | `tenacity` — declarative exponential backoff on transient HTTP errors; 403 not retried (logged as warning) |
| 11 | Observability | `aws-lambda-powertools` — structured JSON logging, X-Ray tracing, CloudWatch EMF metrics on both Lambdas |
| 12 | ID generation | `python-ulid` — ULID for all entity IDs (26 chars, URL-safe, sortable) |
| 13 | Testing — AWS mocks | `moto` — in-process DynamoDB emulation; no real AWS required in unit tests |
| 14 | Testing — async | `pytest-asyncio` with `asyncio_mode = "auto"` |
| 15 | Telegram library | `aiogram` v3 — webhook-native, middleware/router system, async-first; PTB's `ConversationHandler` is in-memory and useless in stateless Lambda, so PTB's main advantage over aiogram disappears |

---

## Backlog (post-V1 improvements)

| # | Task | Why deferred |
|---|---|---|
| B1 | Migrate `BOT_TOKEN` and `WEBHOOK_SECRET_TOKEN` to SSM Parameter Store SecureString | V1 uses env vars for simplicity; SSM adds KMS encryption, IAM audit trail, and rotation support without redeployment |
| B2 | Add CloudWatch alarm on `daily-monitor` Duration (alert at 80% of timeout budget) | Lambda Powertools EMF metrics are wired in V1; alarm threshold can be added once baseline Duration is known from real runs |
| B3 | ~~Rate-limit `/check_now`~~ — moved to V1 | Implemented via `last_manual_check_at` on `items` + `MANUAL_CHECK_COOLDOWN_MINUTES` env var (default 10) |
| B4 | Add closed domain allowlist for user-submitted URLs (reject non-shop domains) | V1 uses open URLs with IP range blocking as a lightweight SSRF mitigation |
| B5 | Implement `/share @username` command to copy a monitoring to another user | `users` table and GSI already in place in V1; just needs the bot command and copy logic |
| B6 | Price history table | Track all price changes over time per shop. Schema: `price_history` table, PK=`shop_id`, SK=`recorded_at` (ISO-8601), attributes: `amount` (Decimal string), `currency`. Written by `daily_monitor` on every detected price change (zero extra scraping cost). Enables future `/history` command to show price trend. Deferred because V1 focuses on change detection and notification; history is a read-only reporting feature with no impact on core logic. |
| ~~B7~~ | ~~Playwright / managed browser fallback for JS-rendered shops~~ | **Promoted to V1** — T1/T2 testing confirmed 4/10 sites block httpx. Playwright in Docker is now the production scraping approach for those sites (see Design Issue #4). |

---

## Verification Plan

Once implementation begins, each phase is verified by:

1. **Static scraping viability check** ✅ DONE — `local/scripts/verify_scraping.py` (httpx) and `local/scripts/scrape_playwright.py` (two-pass) tested 10 sites. Result: 6 work with httpx, 4 need Playwright. Scraper approach confirmed and documented in Design Issue #4.
2. **Unit tests**: `pytest tests/unit/` — scrapers against HTML fixtures, price diff logic (Decimal edge cases), FSM transitions, notification templates. Run with `moto` for DynamoDB and `httpx` MockTransport for HTTP — no real AWS or network required.
3. **Local bot invoke**: `sam local invoke BotHandler -e events/telegram_message.json`
4. **Local monitor invoke**: `sam local invoke DailyMonitor -e events/eventbridge_event.json`
5. **Integration test**: Deploy to `dev` stack, send test messages to bot, verify DynamoDB records updated, confirm structured logs appear in CloudWatch Logs Insights
6. **End-to-end**: Add a real product URL, trigger `/check_now`, verify Telegram notification received
7. **Nightly test**: Manually invoke `DailyMonitor` in AWS console, confirm CloudWatch EMF metrics emitted (`shops_checked`, `price_changes_detected`)
