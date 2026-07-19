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
    └── Lambda: bot-handler (zip)  ← Telegram webhook receiver + FSM
            └── DynamoDB           ← all state
EventBridge Scheduler (cron 0 5 * * *)
    └── Lambda: daily-monitor (zip)  ← httpx scrape loop
            └── DynamoDB             ← read items/shops, write updated prices
            └── Telegram API         ← send notifications on change
SSM Parameter Store                ← bot token, webhook secret
CloudWatch Logs + Alarms           ← ops visibility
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

### 4. Scraper Architecture — httpx + selectolax with Per-Shop Scrapers

**Lightweight, static-HTML-first approach** using `httpx` (async HTTP) + `selectolax` (fast HTML parser).

No browser binary needed — `daily_monitor` packages as a standard zip Lambda alongside `bot_handler`.

**Static scraping viability — must verify before committing:**  
Before finalising this approach, manually test Rozetka and Epicentr with a plain HTTP GET (no browser, no JavaScript). Many Ukrainian e-commerce sites serve product data via JavaScript hydration, which means `httpx` would receive a shell HTML page with no price or availability data. The `GenericScraper` JSON-LD fallback will also fail if the JSON-LD is injected by JavaScript rather than server-rendered.

Verification approach:
- Fetch a Rozetka and Epicentr product URL with `curl` (or `httpx` in a local script) and inspect the raw HTML
- Confirm that price, product name, and stock status are present in the static response
- If absent: evaluate a managed browser API (e.g. Scrapingbee, BrightData) or Playwright in a Lambda Docker container image as an alternative before implementation begins

If static scraping works for the initial target shops, proceed as designed. If not, the scraper interface (`BaseScraper.scrape()` → `ScrapedProduct`) stays the same — only the fetch mechanism changes.

**Concurrent scraping:**  
`daily_monitor` scrapes all shops concurrently, not sequentially. A semaphore limits the number of in-flight requests to avoid overwhelming shops or hitting Lambda network limits. The concurrency limit is configurable via Lambda environment variable `SCRAPE_CONCURRENCY` (default: `10`).

Sequential baseline (no concurrency): 150 shops × 5s = ~12.5 min — dangerously close to the 15-min Lambda limit.  
With concurrency 10: same 150 shops → ~1.5 min. The timeout budget is no longer a concern at this scale.

All scrape results (including exceptions) are collected before any DynamoDB writes or notifications are sent. A failed individual scrape is logged and treated as `availability = UNKNOWN` for that run — it does not abort the batch.

**Retry logic:**  
All HTTP requests in scrapers use `tenacity` for declarative retry with exponential backoff. Configuration: 3 attempts, backoff 1s → 2s → 4s, retry only on transient errors (connection error, 429, 503). A 403 response is not retried — it indicates bot detection and logging it as a warning is more useful than burning retries.

**Key dependencies** (daily_monitor only):
- `httpx[http2]` — async HTTP client
- `selectolax` — fast Lexbor-based HTML parser
- `price-parser` (by Zyte) — normalises price strings to `Price(amount, currency)`
- `tenacity` — retry logic with exponential backoff

**Scraper module layout** (`daily_monitor/scrapers/`):

```
daily_monitor/scrapers/
  __init__.py     ← ScraperFactory: maps domain → scraper class
  base.py         ← BaseScraper + ScrapedProduct dataclass + shared fetch logic
  rozetka.py      ← CSS selectors for rozetka.com.ua
  epicentrk.py    ← CSS selectors for epicentrk.ua
  generic.py      ← JSON-LD + price-parser fallback for unknown shops
```

**`ScrapedProduct` dataclass** (in `base.py`):
```python
@dataclass
class ScrapedProduct:
    shop_name: str
    product_name: str | None
    price: Price | None           # Price(amount, currency) from price-parser
    availability: AvailabilityStatus
```

**`BaseScraper`** (in `base.py`):
```python
class BaseScraper:
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    async def fetch(self, url: str) -> str:
        async with httpx.AsyncClient(headers=self.HEADERS, follow_redirects=True, timeout=15) as client:
            r = await client.get(url)
            r.raise_for_status()
            return r.text

    async def scrape(self, url: str) -> ScrapedProduct:
        raise NotImplementedError
```

**`ScraperFactory`** (in `__init__.py`):
```python
REGISTRY: dict[str, type[BaseScraper]] = {
    "rozetka.com.ua": RozetkaScraper,
    "epicentrk.ua":   EpicentrkScraper,
}

def get_scraper(url: str) -> BaseScraper:
    domain = urlparse(url).netloc.removeprefix("www.")
    return REGISTRY.get(domain, GenericScraper)()
```

**`RozetkaScraper`** (rozetka.py) — targets Rozetka's stable CSS classes:
```python
class RozetkaScraper(BaseScraper):
    SHOP_NAME = "Rozetka"

    async def scrape(self, url: str) -> ScrapedProduct:
        html = await self.fetch(url)
        tree = HTMLParser(html)
        name_node  = tree.css_first("h1.product__title")
        price_node = tree.css_first(".product-price__big")
        stock_node = tree.css_first(".product-status--not-available")

        price = parse_price(price_node.text(strip=True)) if price_node else None
        availability = (
            AvailabilityStatus.OUT_OF_STOCK if stock_node
            else AvailabilityStatus.IN_STOCK if price else AvailabilityStatus.UNKNOWN
        )
        return ScrapedProduct(
            shop_name=self.SHOP_NAME,
            product_name=name_node.text(strip=True) if name_node else None,
            price=price,
            availability=availability,
        )
```

**`EpicentrkScraper`** (epicentrk.py) — same pattern, different selectors:
```python
class EpicentrkScraper(BaseScraper):
    SHOP_NAME = "Epicentr"

    async def scrape(self, url: str) -> ScrapedProduct:
        html = await self.fetch(url)
        tree = HTMLParser(html)
        name_node  = tree.css_first("h1.p-view__heading")
        price_node = tree.css_first(".p-price__main")
        stock_text = tree.css_first(".p-view__status")

        price = parse_price(price_node.text(strip=True)) if price_node else None
        in_stock = stock_text and "в наявності" in stock_text.text(strip=True).lower()
        availability = (
            AvailabilityStatus.IN_STOCK if in_stock
            else AvailabilityStatus.OUT_OF_STOCK if stock_text
            else AvailabilityStatus.UNKNOWN
        )
        return ScrapedProduct(
            shop_name=self.SHOP_NAME,
            product_name=name_node.text(strip=True) if name_node else None,
            price=price,
            availability=availability,
        )
```

**`GenericScraper`** (generic.py) — JSON-LD first, price-parser fallback:
```python
class GenericScraper(BaseScraper):
    async def scrape(self, url: str) -> ScrapedProduct:
        html = await self.fetch(url)
        # 1. Try JSON-LD (schema.org Product/Offer)
        product = extract_json_ld(html, url)
        if product:
            return product
        # 2. Fallback: price-parser on full page text, <title> as name
        return extract_price_parser_fallback(html, url)
```

**Availability mapping** from schema.org (used by `GenericScraper`):
```python
SCHEMA_AVAILABILITY = {
    "https://schema.org/InStock":       AvailabilityStatus.IN_STOCK,
    "https://schema.org/OutOfStock":    AvailabilityStatus.OUT_OF_STOCK,
    "https://schema.org/PreOrder":      AvailabilityStatus.IN_STOCK,
    "https://schema.org/Discontinued":  AvailabilityStatus.OUT_OF_STOCK,
}
```

**Anti-blocking notes:**
- Realistic `User-Agent` and `Accept-Language` headers on every request (Ukrainian locale for UA shops)
- `httpx` retries with exponential backoff (2 attempts, 1s → 2s)
- If a shop returns 403/429: log warning, set `availability = UNKNOWN`, skip price comparison for that run

**Lambda packaging — zip (both functions):**
`httpx + selectolax + price-parser` total ~8MB. Both `bot_handler` and `daily_monitor` package as standard zip Lambdas sharing a common Lambda Layer.

SAM `template.yaml` uses `PackageType: Zip` for both functions. No ECR or container image needed.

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
│   └── common/                     ← Lambda Layer: shared libs
│       └── requirements.txt        ← httpx, selectolax, price-parser, pydantic,
│                                      aws-lambda-powertools, tenacity, python-ulid
│
├── src/
│   ├── bot_handler/                ← Lambda zip: webhook receiver + FSM
│   │   ├── handler.py
│   │   ├── commands/               ← /start, /my_monitorings, /check_now
│   │   ├── conversations/          ← FSM steps (create, add_shop, rename, delete)
│   │   └── requirements.txt
│   │
│   ├── daily_monitor/              ← Lambda zip: concurrent scrape loop
│   │   ├── handler.py              ← loads all items/shops, runs concurrent scrape, notifies
│   │   ├── notifier.py             ← Telegram message templates
│   │   ├── requirements.txt
│   │   └── scrapers/
│   │       ├── __init__.py         ← ScraperFactory (domain → scraper class)
│   │       ├── base.py             ← BaseScraper, ScrapedProduct dataclass, shared fetch + tenacity retry
│   │       ├── rozetka.py          ← CSS selectors for rozetka.com.ua
│   │       ├── epicentrk.py        ← CSS selectors for epicentrk.ua
│   │       └── generic.py          ← JSON-LD + price-parser fallback for unknown shops
│   │
│   └── shared/                     ← shared code (imported by all Lambdas via Layer)
│       ├── db.py                   ← DynamoDB client + table wrappers (Decimal-safe serialisation)
│       ├── models.py               ← Pydantic models (Item, Shop, ConversationState); Price uses Decimal
│       ├── config.py               ← Settings from env vars (BOT_TOKEN, SCRAPE_CONCURRENCY, etc.)
│       └── telegram_client.py      ← Thin wrapper for Telegram Bot API calls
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
| 2 | Scraper architecture | `httpx + selectolax + price-parser`; per-shop scrapers (`rozetka.py`, `epicentrk.py`) + `generic.py` fallback (JSON-LD → price-parser); both Lambdas packaged as zip (no ECR/container needed); static scraping viability must be verified before implementation |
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
| B7 | Playwright / managed browser fallback for JS-rendered shops | If static scraping proves insufficient for target shops (verified in Design Issue #4), evaluate Scrapingbee or Playwright-in-Docker as a drop-in replacement for `BaseScraper.fetch()`. The `ScrapedProduct` interface stays unchanged. |

---

## Verification Plan

Once implementation begins, each phase is verified by:

1. **Static scraping viability check** (before any code): manually fetch Rozetka and Epicentr product URLs with `curl` and confirm price, name, and stock status are present in raw HTML. Unblock or redirect scraper approach before writing scraper code.
2. **Unit tests**: `pytest tests/unit/` — scrapers against HTML fixtures, price diff logic (Decimal edge cases), FSM transitions, notification templates. Run with `moto` for DynamoDB and `httpx` MockTransport for HTTP — no real AWS or network required.
3. **Local bot invoke**: `sam local invoke BotHandler -e events/telegram_message.json`
4. **Local monitor invoke**: `sam local invoke DailyMonitor -e events/eventbridge_event.json`
5. **Integration test**: Deploy to `dev` stack, send test messages to bot, verify DynamoDB records updated, confirm structured logs appear in CloudWatch Logs Insights
6. **End-to-end**: Add a real product URL, trigger `/check_now`, verify Telegram notification received
7. **Nightly test**: Manually invoke `DailyMonitor` in AWS console, confirm CloudWatch EMF metrics emitted (`shops_checked`, `price_changes_detected`)
