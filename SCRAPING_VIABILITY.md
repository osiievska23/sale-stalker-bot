# T1: Scraping Viability — Findings

## Summary

Plain `httpx` (static HTML fetching, no JavaScript) is **blocked by anti-bot protection on every site tested**. This is a V1 blocker — the fetch mechanism must be decided before implementing any scraper (T6–T13).

---

## Sites Tested

### 1. Rozetka — `bt.rozetka.com.ua`

**URL tested:** `https://bt.rozetka.com.ua/ua/lg-gc-b509ettm/p583982287/`  
**Expected price:** 28 499 ₴  
**Result:** ❌ Blocked

**Protection type:** Cloudflare Managed Challenge  
**HTTP status:** 403  
**Response body:** 5 836 chars of Cloudflare JS challenge (`"Just a moment..."`)  
**Price in static HTML:** Not present  

The raw response is a Cloudflare orchestration page that requires a browser to solve a CAPTCHA-style challenge before the real page is served. `httpx` never receives product HTML.

---

### 2. Mega Mattress — `mega-mattress.com`

**URL tested:** `https://mega-mattress.com/rokas-rokas-140x190sm/`  
**Expected price:** 22 300 ₴  
**Result:** ❌ Blocked

**Protection type:** Custom JavaScript proof-of-work (PoW) challenge  
**HTTP status:** 200 (misleading)  
**Response body:** 518 chars — pure JS only:

```js
const start = performance.now();
const duration = 800 + Math.random() * 500;
let x = 0;
while (performance.now() - start < duration) {
    x = (x * 1664525 + 1013904223) & 0xffffffff;
}
document.cookie = "challenge_passed=" + defaultHash + "; max-age=1800; path=/; samesite=Lax";
location.reload();
```

The script burns CPU, sets a `challenge_passed` cookie, then reloads. Only after the reload does the server return actual HTML — which requires a real browser to execute.

---

## Impact on Architecture

The original PLAN.md assumption (PLAN.md §Design Issue #4):

> *"Before finalising this approach, manually test Rozetka and Epicentr with a plain HTTP GET. Many Ukrainian e-commerce sites serve product data via JavaScript hydration."*

**Confirmed: the assumption was correct. Both sites require JavaScript execution.**

This moves Backlog item B7 (*Playwright / managed browser fallback*) from a post-V1 concern to a **V1 blocker**. No scraper can be implemented until the fetch mechanism is resolved.

---

## Options

### Option A — Managed Browser API (Scrapingbee / BrightData / Zyte API)

A third-party service handles the browser, Cloudflare bypass, and PoW challenges. `BaseScraper.fetch()` replaces `httpx.get()` with an API call.

**Pros:**
- No infrastructure changes — Lambda stays as zip
- Handles Cloudflare, PoW, and JS rendering automatically
- No cold-start penalty

**Cons:**
- Cost per request (~$0.001–$0.01/request depending on provider)
- External service dependency — if it goes down, monitoring stops
- API key management

---

### Option B — Playwright in Lambda Docker Image

Run a headless Chromium inside the Lambda using Playwright. Lambda packaged as a Docker image instead of zip.

**Pros:**
- No external service dependency
- Full browser — handles any JS challenge

**Cons:**
- Image size ~400 MB (requires ECR)
- Cold start 3–5 s (Chromium startup)
- More complex packaging and SAM template
- Lambda memory must be raised (1–1.5 GB recommended for Playwright)

---

### Option C — Reverse-Engineer Site-Specific JSON APIs

Intercept the XHR/Fetch calls a real browser makes on a product page (via DevTools → Network tab) and call those JSON endpoints directly with `httpx`. Bypasses HTML scraping and anti-bot protection entirely for known shops.

**Pros:**
- No external service, no browser — `httpx` stays as-is
- JSON is more stable than CSS selectors
- Zero extra infrastructure

**Cons:**
- Requires manual reverse-engineering per shop
- APIs are undocumented and can change without notice
- May still require auth headers / session cookies from a real browser session
- Does not help `GenericScraper` for unknown shops

**Next step for this option:** Open DevTools on `rozetka.com.ua` product page → Network → XHR/Fetch → find the call returning price `28499`. Check if it requires cookies or auth headers.

---

## Recommendation

**Start with Option C (JSON API) for Rozetka** — it takes 5 minutes to check and, if it works, avoids all browser complexity for the primary target.

If Rozetka's API requires a live session cookie (common), fall back to **Option A (managed API)** as the pragmatic V1 choice: no infra change, predictable cost at the expected monitoring scale (tens to low hundreds of shops).

Option B (Playwright) is best deferred unless A proves too expensive at scale.

---

## Decision Needed

- [ ] Check Rozetka's internal JSON API (DevTools inspection)
- [ ] Choose fetch mechanism: A / B / C (or hybrid per shop type)
- [ ] Update `BaseScraper.fetch()` interface accordingly before T6
