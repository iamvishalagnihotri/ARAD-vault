---
title: Concept 04 - The BFF session
concept_number: 4
part: A
day: Day 1 - Wed 2 Dec
status: passed
arad_tasks:
  - B2
  - B12
  - P2
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 04 — The BFF session

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part A (Day 1 - Wed 2 Dec)**
> **Previous:** [[Concept 03 - Human login through the BFF]] · **Next:** [[Concept 05 - Machine login (M2M)]]
>
> **By the end of Concept 4, you can:**
> 1. Explain the **`bff.sid` cookie**: what it holds (only a signed random session ID) and what it **never** holds (no OAuth tokens).
> 2. Explain the **Redis token store**, key TTL rules, and why tokens stay server-side.
> 3. Explain **silent refresh**, and why a **distributed Redis lock** is essential when multiple BFF pods or concurrent SPA requests share one session with **rotating refresh tokens**.
> 4. Explain how the BFF **proxies requests** to API pods with `Authorization: Bearer` (and strips untrusted browser headers).
> 5. Explain **logout**: deleting Redis session & token keys, revoking the refresh token at Okta, and redirecting to Okta's `end_session_endpoint` with `id_token_hint`.

---

## Step 1 — Plain-English Explanation & Visual Map

Once Maria finishes signing in (Concept 3), her browser holds **one thing**: a signed, `HttpOnly`, `SameSite=Lax` cookie named **`bff.sid`**. Inside `bff.sid` is *only* a random session ID (`session_id` + HMAC timestamp signature) — **no JWTs, no refresh tokens, no secrets**.

All real state lives in **Redis** under two separate keys for each `session_id`:
- **`bff:session:<session_id>`** — Maria's profile metadata (`user_id`, `fga_uid`, `email`, `user_role`, `frontend_origin`), sliding TTL = `SESSION_MAX_AGE` (8 hours default).
- **`bff:token:<session_id>`** — Maria's `access_token`, `refresh_token`, `id_token`, `expires_at`, and `scopes`. Crucially, when a `refresh_token` is present, its Redis TTL is `SESSION_MAX_AGE` (8h), **not** the access token's shorter TTL (~1h) — otherwise Redis would evict the refresh token right before you need it!

When Maria's SPA calls `/api/accounts`:
1. **`BFFSessionMiddleware`** unsigns `bff.sid` and loads her session from Redis.
2. **`get_valid_access_token`** checks whether `access_token` has >120s left (`_REFRESH_SKEW_S`). If it is near expiry or expired, **one** worker takes a Redis lock (`SET ... NX EX 10`), refreshes at Okta, stores the rotated token set in Redis, and releases the lock via a safe Lua compare-and-delete script. Concurrent requests keep using the still-valid token or poll briefly (`_await_peer_refresh`).
3. **`_proxy_request`** strips untrusted browser headers (`cookie`, `x-user-id`, `x-forwarded-*`), injects `Authorization: Bearer <access_token>`, and forwards to the backend API pod via `httpx`.
4. **`POST /auth/logout`** deletes the Redis token + session, clears the `bff.sid` cookie, revokes the `refresh_token` at Okta (RFC 7009), and returns Okta's `end_session_endpoint` URL with `id_token_hint` so Okta's own SSO cookie is cleared too.

```mermaid
flowchart LR
    B["Browser SPA<br/>(cookie: bff.sid = signed session_id ONLY)"] -->|"Cookie: bff.sid"| MW["BFFSessionMiddleware"]
    MW <-->|"nexus:env:bff:session:&lt;sid&gt;"| R[("Redis")]
    MW --> PROXY["Proxy (/api/* -> _proxy_request)"]
    PROXY -->|"get_valid_access_token()"| TOK{"access_token<br/>&gt; 120s left?"}
    TOK -->|"Yes"| FWD["Strip cookie/x-user-id<br/>Add Authorization: Bearer"]
    TOK -->|"No (near expiry)"| LOCK["Redis Lock: SET NX EX 10<br/>(bff:token-refresh-lock:&lt;sid&gt;)"]
    LOCK -->|"Winner"| OKTA["Okta /v1/token (refresh_token)<br/>Rotated AT + RT -> Redis"]
    LOCK -->|"Peer / Concurrent"| WAIT["_await_peer_refresh()<br/>(use valid token or poll 5s)"]
    OKTA --> FWD
    WAIT --> FWD
    FWD -->|"httpx -> /v1/*"| API["Backend API Pod"]
```

> [!abstract] 1-Line Jargon Glossary
> - **`bff.sid`:** Signed (`TimestampSigner`) `HttpOnly`, `SameSite=Lax` cookie holding only a random session ID (no tokens).
> - **Redis Token Store:** Server-side Redis JSON record (`nexus:<env>:bff:token:<sid>`) holding `access_token`, `refresh_token`, `id_token`, `expires_at`, and `scopes`.
> - **Refresh Token Rotation:** Okta invalidates the old `refresh_token` on use and issues a new one (`rt-1` → `rt-2`); reusing `rt-1` triggers rejection.
> - **Redis NX Lock:** Atomic `SET key val NX EX 10` ensuring only one BFF pod/request calls Okta to refresh a given session at a time.
> - **WebSocket Ticket (`ws-ticket`):** Short-lived (30s) one-time Redis token issued by `/auth/ws-ticket` because WS handshakes don't run HTTP session middleware cleanly across origins/proxies.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Signed Cookie & Sliding Session Middleware (`src/backend/bff/session.py`)
- **`SESSION_COOKIE = "bff.sid"` (`session.py:20`):** Redis key `_sess_key(sid)` = `cache_keys.build("bff", "session", sid)` (`:23-24`).
- **`BFFSessionMiddleware` (`session.py:80-144`):**
  - Uses `itsdangerous.TimestampSigner(SESSION_SECRET, sep=".")` (`:83`) to sign/unsign the `session_id` with `max_age=SESSION_MAX_AGE` (`:102`). Never trusts an unsigned or expired cookie (`:103-105`).
  - `_persist_session`:
    - If `session._is_destroy` → deletes Redis session key & clears cookie (`:122-126`).
    - If unmodified but has data → fires `asyncio.create_task(redis.expire(...))` to slide the 8h TTL without adding latency (`:128-133`).
    - If modified → writes JSON to Redis with `SESSION_MAX_AGE` and sets the cookie (`:138-144`).
- **`_set_cookie` (`session.py:147-163`):** `httponly=True`, `secure=True` outside `("dev", "development", "local")`, `samesite="lax"`, `path="/"`.

### 2.2 Shared Redis Client (`src/backend/bff/redis_client.py:1-16`)
- `get_redis()` delegates to `services.cache.client.get_async_client(settings.redis)` so BFF shares the same async connection pool, exponential backoff, and `NoopAsyncClient` fallback as the rest of HOV.

### 2.3 Token Store, Refresh Lock, Logout & WS Tickets (`src/backend/bff/service.py`)
- **`store_token` (`service.py:229-244`):**
  - If `refresh_token` is present → TTL = `SESSION_MAX_AGE` (so the refresh token isn't evicted when `access_token` expires!). Otherwise TTL = `max(int(expires_at - time.time()), 60)` (`:236-240`).
- **`refresh_session_token` (`service.py:297-327`):** Calls Okta (`refresh_access_token`). On `400`/`401` from Okta, deletes the dead token and raises `RefreshRejectedError` (`:306-310`). Stores the rotated `access_token` + new `refresh_token` (`:313-322`).
- **`get_valid_access_token` (`service.py:330-377`):**
  - Constants (`:273-279`): `_REFRESH_SKEW_S = 120` (refresh 2 min before expiry), `_EXPIRY_GUARD_S = 30`, `_REFRESH_LOCK_TTL_S = 10`, `_REFRESH_WAIT_S = 5.0`.
  - Fast path (`:340-341`): If `_is_usable(token_data, _REFRESH_SKEW_S)`, returns `access_token` immediately.
  - Lock acquisition (`:346-349`): `await redis.set(lock_key, lock_value, nx=True, ex=_REFRESH_LOCK_TTL_S)`. Losers call `_await_peer_refresh`.
  - Winner double-check (`:353-357`): Re-reads Redis in case a peer *just* finished before we acquired the lock!
  - Safe unlock (`:374-375`): Executes Lua `_RELEASE_LOCK_LUA` (`"if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"`) so a slow worker can never delete a newer owner's lock after TTL expiry!
- **`_await_peer_refresh` (`service.py:380-401`):**
  - If the old token still has >30s left (`_EXPIRY_GUARD_S`), returns it immediately instead of blocking (`:382-383`)!
  - Otherwise polls every `0.1s` up to `5.0s` (`:390-400`) until the peer writes a new `expires_at` (or deletes the token on rejection).
- **`revoke_refresh_token` (`service.py:189-203`):** POSTs `token_type_hint="refresh_token"` to Okta's `revocation_endpoint` (RFC 7009).
- **`build_logout_url` (`service.py:206-211`):** Builds `{end_session_endpoint}?id_token_hint=<id_token>&post_logout_redirect_uri=<origin>`.
- **`issue_ws_ticket` & `consume_ws_ticket` (`service.py:404-420`):** Stores a 30s one-time ticket (`bff:ws-ticket:<ticket>` → `session_id`) and atomically reads+deletes via a Redis pipeline.

### 2.4 Proxy Forwarding & Logout Controller (`src/backend/bff/controller.py`)
- **`POST /auth/logout` (`controller.py:464-504`):**
  1. Reads `frontend_origin` *before* `session.destroy()` clears it (`:471`).
  2. Deletes Redis token (`:477`), destroys session + clears cookie (`:478`), emits `hov.auth.logout` audit (`:481-488`).
  3. Best-effort revokes `refresh_token` at Okta (`:490-494`; even if Okta revocation errors, logout proceeds!).
  4. Builds Okta `end_session_endpoint` URL using `id_token_hint` (`:496-498`) and returns `LogoutResponse(logout_url=...)`.
- **`_proxy_request` (`controller.py:573-653`):**
  - Drops untrusted headers in `_PROXY_DROPPED_HEADERS` (`host`, `cookie`, `x-forwarded-*`, `x-real-ip`, `forwarded`, `x-user-id`, `user-id`) (`:573-586`) so browsers cannot spoof identity or client IPs!
  - Re-asserts resolved client IP & scheme, sets `headers["authorization"] = f"Bearer {access_token}"` (`:613`), and forwards to `/v1/{path}` via `httpx`.
- **`proxy_chat_api` & `proxy_main_api` (`controller.py:679-721`):** Both call `get_valid_access_token(session_id)`, return `401 TOKEN_EXPIRED` if `None`, and delegate to `_proxy_request`.

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Commands Run
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/bff/test_token_refresh.py tests/bff/test_controller_logout.py -v
uv run python -c "from bff.service import _token_key; from bff.session import _sess_key; print('token key:', _token_key('abc123')); print('sess  key:', _sess_key('abc123'))"
```

### 3.2 Observed Output
- **Tests:** **`20 passed, 7 warnings in 1.99s`** (`16` in `test_token_refresh.py`, `4` in `test_controller_logout.py`).
- **Redis Key Shapes:**
  - Token key (`_token_key('abc123')`): `nexus:dev:bff:token:abc123`
  - Session key (`_sess_key('abc123')`): `nexus:dev:bff:session:abc123`
  - *(Optional Docker check if you want to test live Redis locally: `docker run -d --name hov-redis -p 6379:6379 redis:7-alpine`, then inspect keys with `docker exec -it hov-redis redis-cli KEYS "*"` and stop it with `docker rm -f hov-redis` when done.)*

### 3.3 Why Two Pods Refreshing Simultaneously Break Without a Lock
Look at `hov_api_clients.tf:194` (`refresh_token_rotation = "ROTATE"`) + `test_token_refresh.py:121-128`:
1. Suppose `Pod A` and `Pod B` both read `rt-1` from Redis at the same millisecond when the access token is near expiry.
2. **Without a lock:** `Pod A` calls Okta with `rt-1` → Okta rotates it to `rt-2` and **invalidates `rt-1`**. Milliseconds later `Pod B` calls Okta with the now-stale `rt-1` → Okta detects refresh-token reuse / invalid grant, rejects `Pod B` with `400/401` (`RefreshRejectedError`), and `Pod B` deletes the session token from Redis (`service.py:308`) — **logging Maria out mid-session!**
3. **With the Redis NX lock (`service.py:348-375`):** Only `Pod A` acquires `nexus:<env>:bff:token-refresh-lock:<sid>` and calls Okta once (`assert okta.await_count == 1` in `test_token_refresh.py:128`). `Pod B` either keeps using the still-valid token (`>30s` left) or waits via `_await_peer_refresh` until `Pod A` stores `at-new` + `rt-2`.

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Two Easy-to-Miss Subtle Details
> 1. **Why Lua for lock release (`_RELEASE_LOCK_LUA`, `service.py:279`)?**
>    If `Pod A` paused (GC/network stall) for >10s, its lock TTL expired and `Pod B` took the lock with a new `lock_value`. If `Pod A` blindly ran `redis.delete(lock_key)` in `finally:`, it would delete `Pod B`'s lock! Checking `redis.call('get', KEYS[1]) == ARGV[1]` atomically in Lua prevents accidental unlock.
> 2. **Why `_PROXY_DROPPED_HEADERS` drops `x-user-id` and `cookie` (`controller.py:573-586`)?**
>    Forwarding `cookie` to backend APIs leaks the `bff.sid` session cookie unnecessarily, and dropping `x-user-id` / `x-forwarded-*` guarantees an attacker can never inject spoofed forwarding or identity headers past the BFF.


### 4.1 Self-Contained Background Primer (Cookies, HMAC Signing, Redis Locking & Rotation)

- **Browser Cookie Security Flags Explained:**
  - **`HttpOnly=True`:** Blocks `document.cookie` in JavaScript completely — even an XSS script injected into the SPA *cannot* read `bff.sid`.
  - **`SameSite=Lax`:** Browser sends the cookie on normal same-origin requests (`fetch`/`axios` to `/api/*` & `/auth/*`) and top-level link clicks, while withholding it on cross-site `POST` forms (CSRF protection).
  - **`Secure=True`:** Transmits the cookie exclusively over HTTPS in deployed environments (`qa`/`prod`; disabled only on local `http://localhost`).
- **How `itsdangerous.TimestampSigner` Works:** `bff.sid` holds `<session_id>.<timestamp>.<hmac_signature>`. Any client editing even one character fails HMAC verification immediately (`SESSION_SECRET`). Unlike encryption, signing proves authenticity without needing to store secrets inside the cookie itself.
- **Refresh Token Rotation & Why Distributed Locks Are Mandatory:** In OAuth rotation mode, exchanging `rt-1` yields `(at-2, rt-2)` and *permanently invalidates `rt-1`*. If an SPA dashboard fires 5 parallel `/api/*` requests when the token is near expiry, two BFF pods without a lock would both send `rt-1`; the second loses to Okta (`400/401`), panics, and deletes the user's session! Redis `SET lock_key val NX EX 10` (`NX` = *set only if not exists*) atomically picks exactly **one** winner, while Lua compare-and-delete (`if GET == val then DEL`) ensures a stalled pod never deletes another pod's newer lock.
- **Why `BFF` Strips Incoming Browser Headers (`_PROXY_DROPPED_HEADERS`):** Never trust client-supplied `x-user-id`, `x-forwarded-*`, or `cookie` downstream — an attacker could send fake identity headers in DevTools; the BFF replaces them cleanly with `Authorization: Bearer <verified_access_token>`.

---

## Step 5 — Concept 04 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/bff/session.py`, what is stored inside the browser's `bff.sid` cookie?**
   - A) The encrypted `access_token` and `refresh_token`
   - B) Only the signed `session_id` (signed with `TimestampSigner`), while session data and tokens remain in Redis
   - C) The user's OpenFGA tuple list
   - D) The raw `id_token` JWT payload

2. **In `src/backend/bff/service.py:229-244` (`store_token`) and `tests/bff/test_token_refresh.py:79-83`, what TTL is used when `token_data` contains a `refresh_token`?**
   - A) The `access_token`'s `expires_in` minus 120 seconds
   - B) 60 seconds fixed
   - C) `SESSION_MAX_AGE` (so the refresh token outlives the access token and isn't evicted before refresh)
   - D) No TTL (stored forever)

3. **What goes wrong if two BFF pods call Okta `/v1/token` concurrently with the same `refresh_token` (`rt-1`) without a Redis lock?**
   - A) Okta returns the exact same `rt-1` to both pods
   - B) Because Okta rotates refresh tokens (`ROTATE`), the first pod invalidates `rt-1`; the second pod's `rt-1` fails with 400/401, triggering `RefreshRejectedError` and deleting the user's Redis token
   - C) Redis automatically merges both HTTP responses
   - D) The browser receives two `bff.sid` cookies and ignores both

4. **Why does `_proxy_request` (`bff/controller.py:573-615`) strip `cookie`, `x-user-id`, and `x-forwarded-*` before adding `Authorization: Bearer <access_token>`?**
   - A) `httpx` crashes if those headers are present
   - B) To prevent the `bff.sid` cookie from leaking to backend services and stop browsers from spoofing IP or identity headers
   - C) Because FastAPI rejects requests with more than 5 headers
   - D) Because Okta requires `x-user-id` to be omitted from `/authorize`

5. **In `POST /auth/logout` (`bff/controller.py:464-504` & `tests/bff/test_controller_logout.py:67-77`), what happens if `revoke_refresh_token` raises an exception because Okta's revocation endpoint is unreachable?**
   - A) Logout aborts with HTTP 500 and leaves the Redis token intact
   - B) The Redis token and session are already deleted/destroyed, a warning is logged, and the BFF still returns Okta's `end_session_endpoint` URL
   - C) The BFF retries revocation infinitely
   - D) The user's cookie `max_age` is extended by 8 hours

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **5/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:** None
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Items `B2`, `B12`, `P2`)
- **`B2` (Vishal — BFF + Redis token store + refresh lock + logout):**
  - Replace `api/app/main.py:69-75` (`starlette.middleware.sessions.SessionMiddleware` storing `{"email", "sub"}` in the cookie) with a dedicated **`api/bff/`** tier (`APP_TYPE=bff`) using:
    1. Signed HttpOnly `bff.sid` cookie + Redis session store (`arad:<env>:bff:session:<sid>`)
    2. Redis token store (`arad:<env>:bff:token:<sid>`) with `SESSION_MAX_AGE` TTL when `refresh_token` exists
    3. `get_valid_access_token` with `SET NX EX` lock + Lua unlock + `_await_peer_refresh`
    4. `httpx` proxy stripping untrusted headers and attaching `Authorization: Bearer <access_token>` to `/v1/...`
    5. `POST /auth/logout` clearing Redis, revoking refresh token, and returning Okta `end_session_endpoint` with `id_token_hint` (upgrading ARAD's current `auth.py:98-99` Cognito `/logout` URL).
- **`B12` (Vishal — CSRF custom-header check in BFF, `REWORK.md:123, 222`):**
  - Notice HOV's `bff.sid` relies on `SameSite=Lax` (`session.py:157-161`). ARAD's `CLAUDE.md:3` and `REWORK.md:123, 222` go **one step further**: state-changing calls (`POST`, `PUT`, `PATCH`, `DELETE`) through the BFF must require a custom header (e.g. `X-Requested-With` or `X-CSRF-Token`) and return **`403`** when missing!
- **`P2` (Bhuvan — Compose):** Adds Redis container alongside Postgres, OpenFGA, API, BFF, and web.

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` & Design Notes After Concept 4
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L27-L28):** Currently says `FastAPI backend (the BFF) -> SQLite` without Redis. Update after `B2`/`P2` to show **Redis** backing `bff.sid` sessions and tokens.
> 2. **[`PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/PLAN.md#L146):** Phase 1 says *"Store only claims (sub, email, groups) in a signed HttpOnly session cookie, not tokens"* — superseded by `B2` (Redis token store).
> 3. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L123,L222) (`B12` + `B2`):**
>    - Verify with Aneesh (`F2`/`F3`) the exact custom CSRF header name (e.g., `X-Requested-With: XMLHttpRequest` or `X-ARAD-CSRF`) that the frontend client attaches and `B12` enforces on state-changing BFF requests (including `/auth/logout`!).
>    - Note: In `bff/service.py:240` of HOV, `redis.setex` emits a `DeprecationWarning` in modern `redis-py`; in ARAD's `B2`, use `await redis.set(key, value, ex=ttl)` from day one so tests stay warning-free!
