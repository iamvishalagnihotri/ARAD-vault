---
title: Stage 03 - BFF Pod, Redis Session & Okta PKCE
stage_number: 3
sub_stages_completed:
  - 3A
  - 3B
  - 3C
sub_stages_remaining: []
branch: dev-vishal
rework_items:
  - B2 (Part 1)
  - D8
status: done
date: 2026-12-14
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - stage-3
  - b2
  - bff
  - okta
  - redis
---

# Stage 03 — BFF Pod, Redis Session & Okta PKCE (`B2` Part 1)

> [!info] Stage Snapshot
> - **Master Map:** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]] · **Previous:** [[Stage 02 - Domain Migration & v1 OpenAPI Lock]] (`done`)
> - **Branch:** `dev-vishal` (includes `origin/dev-bhuvan` fast-forward: `P1` Okta Terraform + `P2` Docker/Compose)
> - **Progress:** **Stage 3 Done (`3A`, `3B`, `3C`)** · **Next:** **Stage 4** (`4A`–`4C` API Pod Okta JWT Validation, Gate 1 `require_scope` & BFF CSRF Protection)

> [!summary]- Previous Stage Recap — Stage 02: Domain Migration & `/v1` OpenAPI Lock (`done`)
> Stage 02 dismantled the legacy `api/app/` monolith and migrated every business capability into HOV's clean domain layout (`/v1/<domain>/*`), locking OpenAPI contracts (`41` routes) and verifying local end-to-end boot (`uvicorn main:app` + Vite `5173`):
>
> | Domain / Layer Migrated | Target Package | Key Outcome |
> |---|---|---|
> | **Shared Services & MCP** | `api/services/` (`audit`, `seed`, `queries`, `github`, `fetch`, `scanners/*`, `mcp/server.py`, temp `auth/*`) | Zero cross-domain circular imports; `B10` MCP folder ready |
> | **5 Control-Plane Domains** | `api/api/{inventory,scanning,governance,cost,portfolio}/` (`controller`, `service`, `models`, `schema`) | All `34` domain routes on `/v1/*` with typed Pydantic `response_model`s for `F2` codegen |
> | **Aggregator & Local Boot** | `api/api/control_plane/app.py`, `api/main.py`, `core/telemetry.py` | Fixed `ProxyMeterProvider` `AttributeError`, hardened `main.__getattr__`, deleted `api/app/` completely |
> | **Tests, Snapshot & Web** | `api/tests/*`, `openapi.snapshot.json`, `web/vite.config.ts`, `web/src/*` | **`542 passed, 6 skipped`**, Ruff clean (`84` files), Alembic `c90c9cb37b2a`, `npm run build` green |
>
> ```mermaid
> flowchart LR
>     WEB["web/src + Vite<br/>/v1/* + temp /api/auth/*"] --> MAIN["main.py (APP_TYPE=api)<br/>hardened __getattr__"]
>     MAIN --> CP["api/control_plane/app.py<br/>5 typed /v1 domains + /v1/health"]
>     CP --> SVC["api/services/<br/>github · fetch · scanners · audit · mcp"]
> ```

---

## Part I — Stage Architecture, Notes & Verification

### Sub-Stage `3A` — Async Redis Cache & Signed BFF Session Middleware (`done`)

Built the Redis cache client (with safe `NoopAsyncClient` fallback when Redis is disabled) and the signed HTTP-only `bff.sid` session middleware so browser cookies never carry OIDC/Okta tokens:

```text
api/
├── pyproject.toml                       # Added fakeredis[lua]>=2.26.0 (dev) for offline Redis/Lua testing
├── core/settings.py                     # Extended RedisSettings (timeouts, pool); added BFFSettings + get_bff_settings()
├── services/cache/
│   ├── __init__.py                      # Exports cache_keys, get_cache_keys, get_async_client, get_sync_client, Noop*
│   ├── keys.py                          # KeyBuilder("{namespace}:{service}:{*parts}") rejecting empty/None segments
│   └── client.py                        # Process-wide sync/async Redis pools + NoopAsyncClient (nx=True returns False)
├── bff/
│   ├── redis_client.py                  # get_redis() adapter sharing services.cache async pool
│   └── session.py                       # BFFSessionMiddleware: TimestampSigner bff.sid, HttpOnly, SameSite=Lax, Secure in non-local
└── tests/bff/
    └── test_session_and_cache.py        # 3 unit/integration tests backed by fakeredis.aioredis
```

#### `3A` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area                                                                                                                                              | Before (Old ARAD)                                                                                   | HOV Reference (`hov-apis`)                                                                       | After (New ARAD)                                                                                                                    | Why This Benefits ARAD                                                                                                                                                                           |
| ------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Session Store** <span class="src-ref" title="api/bff/session.py :: BFFSessionMiddleware, SessionData">&lt;/&gt;</span>                          | Starlette `SessionMiddleware` storing claims directly in an unsigned/client cookie (`arad_session`) | `bff/session.py` (`BFFSessionMiddleware` + `itsdangerous.TimestampSigner` `bff.sid` + Redis TTL) | `api/bff/session.py` storing only a signed random `session_id` in `bff.sid` and full session JSON in Redis                          | Keeps tokens & claims completely off the browser (`D8`), supports server-side `destroy()`, and enforces a fixed 8h session from login (Redis `EXPIRE` keeps Redis in step with cookie `max_age`) |
| **Redis Client & Keys** <span class="src-ref" title="api/services/cache/client.py :: get_async_client() & keys.py :: KeyBuilder">&lt;/&gt;</span> | None (no caching or shared session store)                                                           | `services/cache/{client,keys}.py` + `bff/redis_client.py` with `Noop` fallbacks                  | `api/services/cache/{client,keys}.py` + `api/bff/redis_client.py` (`KeyBuilder`, `NoopAsyncClient` where `nx=True` returns `False`) | One shared Redis connection pool for BFF sessions, refresh locks (`3B`), and OpenFGA caching (`Stage 5`); safe to import without Redis running                                                   |
| **BFF Configuration** <span class="src-ref" title="api/core/settings.py :: BFFSettings, get_bff_settings()">&lt;/&gt;</span>                      | Monolith `Settings` mixed frontend/OIDC/DB together                                                 | Separate `BFFSettings` (`SESSION_MAX_AGE`, `OKTA_REDIRECT_URI`, `API_UPSTREAM_URL`)              | `BFFSettings` + `get_bff_settings()` in `core/settings.py`                                                                          | Lets `APP_TYPE=bff` run cleanly in its own pod with dedicated cookie/Okta/upstream settings                                                                                                      |

#### `3A` Verification Results
- **Dependencies (`api/`):** `uv sync` → resolved `87` packages (`fakeredis==2.41.0`, `lupa==2.8`).
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`91 files already formatted`**.
- **Stage 3A + Core Tests (`api/`):** `uv run pytest tests/bff/ tests/test_core.py -v` → **`9 passed in 2.34s`** (verified `KeyBuilder` validation, `NoopAsyncClient` `nx=True` lock semantics, `HttpOnly`/`SameSite=Lax` `bff.sid` roundtrip, tamper rejection, and `session.destroy()`).

---

### Sub-Stage `3B` — Okta OIDC Discovery, PKCE `S256` & Redis Refresh Lock (`done`)

Implemented `api/bff/service.py` covering Okta OIDC discovery, `S256` PKCE, open-redirect protection, role-tiered scope requests, and Redis-coordinated single-flight refresh with Lua lock release:

```text
api/
├── core/settings.py                     # Added TOKEN_TTL_SECONDS=3600 to BFFSettings
├── bff/service.py                       # OIDC discovery, generate_pkce(), sanitize_return_to(), scopes_for_role(),
│                                        # store_token() (TTL=SESSION_MAX_AGE), get_valid_access_token() (SET NX EX 10 + Lua unlock),
│                                        # revoke_refresh_token(), build_logout_url()
└── tests/bff/test_token_refresh.py      # 4 async tests verifying S256 PKCE, open-redirect blocks, scopes, concurrent refresh lock & 400/401 delete
```

#### `3B` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **OIDC & PKCE** <span class="src-ref" title="api/bff/service.py :: initialize_oidc(), generate_pkce(), build_logout_url()">&lt;/&gt;</span> | Authlib Cognito `OAuth` inside `app/routes/auth.py` with no refresh flow or PKCE state cleanup | `bff/service.py` (`initialize_oidc`, `generate_pkce`, `exchange_code_for_tokens`, `revoke_refresh_token`, `build_logout_url`) | `api/bff/service.py` targeting `CommonSettings.OKTA_ISSUER` with `S256` PKCE & `id_token_hint` logout | Clean Okta OIDC lifecycle without Cognito hosted-UI workarounds |
| **Token Refresh Lock** <span class="src-ref" title="api/bff/service.py :: get_valid_access_token(), _await_peer_refresh(), _RELEASE_LOCK_LUA">&lt;/&gt;</span> | None (sessions held email claim only) | Redis `SET NX EX 10` lock + `_await_peer_refresh()` + `_RELEASE_LOCK_LUA` + `TTL=SESSION_MAX_AGE` | Exact `SET NX EX 10` + `_RELEASE_LOCK_LUA` port in `api/bff/service.py` | Prevents parallel dashboard requests from double-spending rotating Okta refresh tokens and logging users out mid-session |
| **Open-Redirect & Scopes** <span class="src-ref" title="api/bff/service.py :: sanitize_return_to(), scopes_for_role()">&lt;/&gt;</span> | Requested fixed `openid email profile` | `_sanitize_return_to()` + tiered BFF scope builder | `sanitize_return_to()` (`//evil.com` → `/`) + `scopes_for_role()` aligned to ARAD's `16` Okta scopes | Blocks open redirects on login and requests only role-appropriate scopes (`developer`/`leadership`/`platform_admin`) |

#### `3B` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`93 files already formatted`**.
- **Stage 3A–3B + Core Tests (`api/`):** `uv run pytest tests/bff/ tests/test_core.py -v` → **`13 passed in 2.26s`** (including concurrent `asyncio.gather` refresh with `fakeredis[lua]` calling `refresh_access_token` **exactly once** and releasing the Lua lock, plus `400/401` token deletion).

---

### Sub-Stage `3C` — BFF Routes, Reverse Proxy & `APP_TYPE=bff` Pod Wiring (`done`)

Completed `api/bff/models.py`, `api/bff/controller.py`, and full `APP_TYPE=bff` runtime wiring (`core/middleware.py` + `main.py`):

```text
api/
├── bff/
│   ├── models.py                # SessionUser (extra="forbid"), MeResponse (no tokens), LogoutResponse, HealthResponse, DevLoginRequest
│   └── controller.py            # /health, /auth/login, /auth/callback, /auth/me, /auth/logout, dev-gated /auth/{users,dev-login}, /v1/{path:path} proxy
├── core/middleware.py           # Mounts BFFSessionMiddleware innermost when app_config.app_name == "bff"
├── main.py                      # Lifespan runs initialize_oidc() on startup when APP_TYPE == "bff" and OKTA_ISSUER is set
└── tests/
    ├── test_core.py             # Updated APP_TYPE=bff /health assertion to {"status": "ok"}
    └── bff/test_controller.py   # 3 integration tests: PKCE login->callback->me->logout, AUTH_MODE=dev gating, proxy header scrubbing + Bearer injection
```

#### `3C` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **Auth Endpoints (`/auth/*`)** <span class="src-ref" title="api/bff/controller.py :: login(), callback(), me(), logout() & models.py :: MeResponse">&lt;/&gt;</span> | Auth routes lived inside the API pod (`/api/auth/*`, `/api/me`) sharing `SessionMiddleware` | Dedicated `APP_TYPE=bff` pod serving `/health`, `/auth/{login,callback,me,logout}`, and `/v1/*` proxy | `api/bff/{models,controller}.py` wired via `core/app_registry.py` (`APP_TYPE=bff`) with `BFFSessionMiddleware` | Keeps browser cookies same-origin and separates user OIDC sessions from stateless API pods |
| **Two-Step Login & Scope Top-Up** <span class="src-ref" title="api/bff/service.py :: _LOGIN_SCOPES, scopes_for_role() & api/bff/controller.py :: callback()">&lt;/&gt;</span> | Single-step `/api/auth/login` | Round 1 asks `openid profile email offline_access`; OpenFGA resolves role, then silent `prompt=none` top-up | Round 1 asks `openid profile email offline_access groups` (**temporary** `groups` until B3/B4 OpenFGA); callback maps role, then silent `prompt=none` top-up grants `arad.*` scopes (falling back to visible `/auth/login` if top-up fails) | Prevents issuing `arad.*` scopes to unmapped users before role verification |
| **Upstream `/v1/*` Proxy** <span class="src-ref" title="api/bff/controller.py :: proxy_api(), _PROXY_DROPPED_HEADERS">&lt;/&gt;</span> | Frontend called API pod directly with session cookie | `_proxy_request()` strips `_PROXY_DROPPED_HEADERS` (`cookie`, `x-user-id`, `x-forwarded-*`) and injects `Bearer` JWT | `proxy_api()` strips spoofed headers, forwards client IP + `x-correlation-id`, and attaches Redis-backed Okta `Bearer` token | Prevents header-spoofing and keeps JWTs invisible to browser JavaScript |
| **Local Dev Fallback (`D1`)** <span class="src-ref" title="api/bff/controller.py :: _require_dev_mode(), dev_users(), dev_login()">&lt;/&gt;</span> | Always mounted `/api/auth/{users,dev-login}` when `AUTH_MODE=dev` | N/A | `/auth/users` and `/auth/dev-login` return **`404`** unless `auth_mode == "dev" and env == "local"` | Allows offline dev/E2E testing without Okta while failing closed in QA/Prod |

#### `3C` & Full Stage 3 Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`96 files already formatted`**.
- **Stage 3 BFF + Core Suite (`api/`):** `uv run pytest tests/bff/ tests/test_core.py -v` → **`16 passed in 1.96s`**.
- **Full Regression Suite (`api/`):** `uv run pytest -ra` → **`552 passed, 6 skipped, 1 warning in 59.78s`**.

> [!tip] Interactive Live Monitor (`Stage 3` Tab — Flows `3A` & `3B`) <span class="src-ref" title="ARAD vault/arad-live-monitor/server.py :: dev_login, okta_pkce, monitor_session(), monitor_redis()">&lt;/&gt;</span>
> In `arad-live-monitor` (`http://127.0.0.1:5175`), run **Flow 3A · Dev Session Lifecycle** (`Ping Stack` → `Users` → `Dev Login` → `/auth/me` → `/v1/inventory` → `Redis` → `Logout`) and **Flow 3B · Okta PKCE S256** while watching live `session_id`, `bff.sid`, and `local:bff:*` Redis keys in the expandable 3-box inspector.

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-14 14:15`

> [!quote] Prompt
> Document the 5-step safe Git branch sync & merge playbook in `ARAD Commands & Local Runbook.md`, then execute **Stage 3 · Sub-Stage `3A`**: add `BFFSettings` and `RedisSettings` in `core/settings.py`, implement `services/cache/` and `bff/{redis_client,session}.py`, and add session/cache unit tests.

> [!abstract]- Response & Details
> - Added the **5-Step Safe Git Branch Sync & Merge Playbook** to `ARAD Commands & Local Runbook.md`.
> - Completed **Stage 3 · Sub-Stage `3A`**: added `BFFSettings` + `RedisSettings` pool/timeout fields in `core/settings.py`, created `services/cache/{__init__,keys,client}.py` and `bff/{redis_client,session}.py`, added `fakeredis[lua]` to `pyproject.toml`, and wrote `tests/bff/test_session_and_cache.py`.
> - Verified `uv sync` (`fakeredis==2.41.0`, `lupa==2.8`), `ruff check .` (`0`), `ruff format --check .` (`91 files already formatted`), and `pytest tests/bff/ tests/test_core.py -v` (`9 passed in 2.34s`).
> - Next up: **Sub-Stage `3B`** (`bff/service.py` — Okta OIDC discovery, PKCE `S256`, `_sanitize_return_to`, Redis `SET NX EX 10` refresh lock + Lua `_RELEASE_LOCK_LUA`, token revocation & logout URL).

**Entry 02** · `2026-12-14 15:27`

> [!quote] Prompt
> Execute **Sub-Stage `3B`**: implement `api/bff/service.py` with Okta OIDC discovery, PKCE `S256`, `sanitize_return_to`, Redis `SET NX EX 10` refresh locking with Lua release (`_RELEASE_LOCK_LUA`), token revocation, and logout URL generation. Add refresh lock tests.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `3B`**: `api/bff/service.py` (`initialize_oidc`, `generate_pkce`, `build_authorization_url`, `exchange_code_for_tokens`, `refresh_access_token`, `revoke_refresh_token`, `build_logout_url`, `sanitize_return_to`, `scopes_for_role`, `store_token` with `SESSION_MAX_AGE` TTL, and `get_valid_access_token` with `SET NX EX 10` + `_await_peer_refresh` + Lua `_RELEASE_LOCK_LUA`).
> - Added `TOKEN_TTL_SECONDS` to `BFFSettings` (`core/settings.py`) and wrote `tests/bff/test_token_refresh.py` (`4` tests).
> - Verified `ruff check .` (`0`), `ruff format --check .` (`93 files already formatted`), and `pytest tests/bff/ tests/test_core.py -v` (**`13 passed in 2.26s`**).
> - Next up: **Sub-Stage `3C`** (`bff/models.py`, `bff/controller.py`, wiring `APP_TYPE=bff` in `core/app_registry.py`, `core/middleware.py`, and `main.py`, plus controller tests).

**Entry 03** · `2026-12-14 16:35`

> [!quote] Prompt
> Execute **Sub-Stage `3C`** to complete **Stage 3**: implement `api/bff/models.py` and `api/bff/controller.py` (`/health`, `/auth/*`, `/v1/*` reverse proxy), wire `APP_TYPE=bff` in `core/app_registry.py`, `core/middleware.py`, and `main.py`, and run the full test suite.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `3C`**: `api/bff/models.py`, `api/bff/controller.py` (`/health`, `/auth/{login,callback,me,logout}`, dev-gated `/auth/{users,dev-login}`, `/v1/{path:path}` reverse proxy with `_PROXY_DROPPED_HEADERS`), wired `BFFSessionMiddleware` in `core/middleware.py` and `initialize_oidc()` in `main.py` lifespan, updated `tests/test_core.py`, and wrote `tests/bff/test_controller.py`.
> - Verified `ruff check .` (`0`), `ruff format --check .` (`96 files already formatted`), `pytest tests/bff/ tests/test_core.py -v` (**`16 passed in 1.96s`**), and full `pytest -ra` (**`552 passed, 6 skipped in 59.78s`**).
> - **Stage 3 (`3A`–`3C`) is complete.** Next up: **Stage 4 (`4A`–`4C`) — API Pod Okta JWT Validation, Gate 1 `require_scope` & BFF CSRF (`B2` Part 2 + `B12`)**.

**Entry 04** · `2026-12-14 17:26`

> [!quote] Prompt
> Final verification of Stage 3 implementation against `ARAD Backend Reconstruction Plan` (`100%` completeness check).

> [!abstract]- Response & Details
> - Audited every Stage 3 checklist item (`3A`–`3C`) against `ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward).md:245-273`.
> - Caught and closed the 1 missing hook: added the **silent `prompt=none` scope top-up** flow (`flow="scope_topup"` + graceful `login_required`/`interaction_required`/`consent_required` fallback) inside `api/bff/controller.py` and added `test_bff_silent_prompt_none_scope_topup_and_fallback` in `tests/bff/test_controller.py`.
> - Verified `uv run ruff check .` (`All checks passed!`), `uv run ruff format --check .` (`96 files already formatted`), and `uv run pytest tests/bff/ -v` (**`11 passed in 0.88s`**). Stage 3 is **100% aligned**.

**Entry 05** · `2026-12-15 14:40`

> [!quote] Prompt
> Log in Stage 3: what details are cached in Redis from our side, in what format, and how the BFF handles the Okta workflow and payloads.

> [!abstract]- Response & Details
> ### 1. What ARAD Caches in Redis (Keys, Formats & TTLs)
>
> All keys are built via `KeyBuilder` (`services/cache/keys.py` -> `arad:<env>:bff:<kind>:<session_id>`) and stored as UTF-8 JSON bytes (`decode_responses=False`):
>
> | Redis Key | TTL | Exact JSON / Value Format | Purpose |
> |---|---|---|---|
> | `arad:<env>:bff:session:<sid>` | `28800s` (`8h` fixed from login; `expire` keeps Redis in step with cookie `max_age`) | **During login:** `{"pkce": {"code_verifier", "state", "flow", "original_uri", "frontend_origin", "redirect_uri"}}`<br>**After login:** `{"user_id", "user": {"sub", "email", "name", "groups"}, "role", "scopes", "pkce": null}` | Stores UI session profile & PKCE state; browser cookie `bff.sid` only holds the HMAC-signed `sid` (`TimestampSigner`, `HttpOnly`, `SameSite=Lax`, **zero tokens**) |
> | `arad:<env>:bff:token:<sid>` | `28800s` if `refresh_token` present, else `max(expires_at - now, 60)` | `{"access_token", "refresh_token", "id_token", "expires_at", "scopes"}` | Keeps Okta JWTs + rotating refresh token isolated on the server (`8h` TTL prevents refresh token eviction when the short access token expires) |
> | `arad:<env>:bff:token-refresh-lock:<sid>` | `10s` (`SET NX EX 10`) | `<16-byte random lock_value>` | Coordinates concurrent `/v1/*` requests; released atomically via `_RELEASE_LOCK_LUA` so only **one** worker exchanges Okta's single-use refresh token |
>
> ### 2. What Okta Sends & How the BFF Handles Each Step
>
> ```mermaid
> sequenceDiagram
>     participant B as Browser (bff.sid cookie)
>     participant BFF as BFF Pod (APP_TYPE=bff)
>     participant R as Redis
>     participant O as Okta Authorization Server
>
>     BFF->>O: Startup: GET /.well-known/openid-configuration
>     O-->>BFF: JSON {authorization_endpoint, token_endpoint, revocation_endpoint, end_session_endpoint}
>
>     B->>BFF: GET /auth/login?return_to=/portfolio
>     BFF->>R: Save pkce (code_verifier, state, original_uri)
>     BFF-->>B: 302 Redirect -> authorization_endpoint (code, S256 code_challenge, base scopes)
>
>     O-->>B: 302 -> /auth/callback?code=...&state=...
>     B->>BFF: GET /auth/callback?code=...&state=...
>     BFF->>O: POST token_endpoint (form: grant_type=authorization_code + code_verifier)
>     O-->>BFF: JSON {access_token, refresh_token, id_token, expires_in, scope}
>     BFF->>BFF: Decode claims (sub, email, name, groups) -> map ARAD-* group to role
>     BFF->>R: Store bff:token:<sid> + bff:session:<sid>
>     Note over BFF,O: If role needs higher scopes, silent prompt=none pass tops up token
>     BFF-->>B: 302 Redirect -> FRONTEND_URL + original_uri
>
>     B->>BFF: GET /v1/inventory/apps (bff.sid cookie)
>     BFF->>R: Load token (if <120s left: SET NX EX 10 -> POST refresh_token -> Lua unlock)
>     BFF->>BFF: Strip cookie, x-user-id, x-forwarded-* -> inject Authorization: Bearer <access_token>
> ```
>
> 1. **Discovery (`initialize_oidc`):** <span class="src-ref" title="api/bff/service.py :: initialize_oidc() & api/main.py :: lifespan()">&lt;/&gt;</span> Fetches `.well-known/openid-configuration` JSON once at startup.
> 2. **Code Exchange (`/auth/callback`):** <span class="src-ref" title="api/bff/controller.py :: callback() & api/bff/service.py :: exchange_code_for_tokens()">&lt;/&gt;</span> Validates `pkce.state == state` (CSRF check), `POST`s `application/x-www-form-urlencoded` (`grant_type=authorization_code` + `code_verifier`) to Okta `token_endpoint`, and parses Okta's JSON `{access_token, refresh_token, id_token, expires_in, scope}`.
> 3. **Claims & Role Mapping:** <span class="src-ref" title="api/bff/service.py :: decode_jwt_claims() & services/auth/roles.py :: role_from_groups()">&lt;/&gt;</span> Extracts `sub`, `email`, `name`, and `groups` from `id_token`/`access_token` payloads and maps `ARAD-*` Okta groups via `OKTA_GROUP_TO_ROLE`.
> 4. **Silent Refresh (`/v1/*` proxy):** <span class="src-ref" title="api/bff/service.py :: get_valid_access_token(), refresh_session_token(), _RELEASE_LOCK_LUA">&lt;/&gt;</span> Within `120s` of expiry (`_REFRESH_SKEW_S`), acquires the Redis `NX` lock, `POST`s `grant_type=refresh_token` to Okta, stores the **rotated** `refresh_token`, and releases the lock via Lua. If Okta returns `400`/`401`, BFF deletes the Redis token record and returns `401` so the user re-authenticates.
> 5. **Logout (`POST /auth/logout`):** <span class="src-ref" title="api/bff/controller.py :: logout() & api/bff/service.py :: revoke_refresh_token(), build_logout_url()">&lt;/&gt;</span> `POST`s `token_type_hint=refresh_token` to Okta's `revocation_endpoint`, deletes `bff:token:<sid>` & `bff:session:<sid>`, clears `bff.sid`, and returns `end_session_endpoint?id_token_hint=...&post_logout_redirect_uri=...`.
>

---

## Review

> [!note] Source Review Note
> Tracking [[B2 Review - Decisions for Vishal (Stages 3–4)]] (`dev-vishal` review by Nawaz) item by item, keeping full analysis, live monitor checks, and verbatim outcomes under each `R<N>` heading.

### `R1` — Refuse to Start the BFF Without Redis (`done`)

#### Turn 1 · Analysis & Monitor Recognition
> [!quote] Prompt
> Analyze **R1** (refusing to start BFF without Redis) on `dev-vishal`, explain the failure mode in code and how to recognize it in `arad-live-monitor`, and provide the recommended solution.

> [!abstract]- Response (Full Details)
> **Triage Status vs `dev-vishal` (`0e05429`):** **Still needed.** Neither the `Settings` validator nor the BFF `lifespan` `PING` check exists yet.
>
> **1. Problem Analysis (What Happens in Code Today):**
> - **Default Off (`core/settings.py:60-61`):** `RedisSettings` defaults to `ENABLED = False` and `URL = ""`.
> - **Silent Fake Client (`services/cache/client.py:124-127`):** When `not s.ENABLED or not s.URL`, `get_async_client()` returns **`NoopAsyncClient`**: `setex()` returns `True`, `get()` always returns `None`, `ping()` returns `True`.
> - **Failure Mode:** With misconfigured env, BFF starts cleanly (`GET /health -> 200`), login appears to succeed (`setex -> True`), and `/auth/me` or `/v1/*` gets **`401 Unauthorized`** forever. When Redis is down with `REDIS_ENABLED=true`, BFF boots and accepts traffic before failing on the first login with `500`/`TimeoutError`.
>
> **2. How to Recognize It Manually Today:**
> - **In `arad-live-monitor` (`http://127.0.0.1:5175`):** Header shows **`BFF :8001 ON`** (green) while **`REDIS :6379 OFF`** (red). Without `REDIS_ENABLED=true`, `Dev Login` appears to run while **Live Session, Cookie ID & Redis State** stays at `key_count: 0` (`401` loop).
> - **In Code / Terminal:** `Settings(APP_TYPE="bff", _env_file=None)` succeeds with `redis.ENABLED=False, redis.URL=''` instead of raising `ValueError`.
>
> **3. Recommended Solution:**
> - **Config Validator + Startup `PING`:** Add `if self.APP_TYPE == "bff" and not (self.redis.ENABLED and self.redis.URL): raise ValueError(...)` to `Settings._check_auth_mode()` (`core/settings.py`), add `ping_redis()` in `bff/redis_client.py` called during BFF `lifespan` in `api/main.py`, and add unit tests in `tests/test_core.py` & `tests/bff/test_controller.py`.

#### Turn 2 · Implementation, Verification & Monitor Check
> [!quote] Prompt
> Approve and implement the recommended **R1** solution on `dev-vishal`, update `arad-live-monitor` with an interactive R1 check, verify all tests pass, and show how to check R1 in the monitor.

> [!abstract]- Response (Full Details)
> **Changes Applied:**
> 1. `api/core/settings.py` <span class="src-ref" title="api/core/settings.py :: Settings._check_auth_mode()">&lt;/&gt;</span>: refuses `APP_TYPE=bff` unless `REDIS_ENABLED=true` and `REDIS_URL` is non-empty (`ValidationError`).
> 2. `api/bff/redis_client.py` & `api/main.py` <span class="src-ref" title="api/bff/redis_client.py :: ping_redis() & api/main.py :: lifespan()">&lt;/&gt;</span>: added `ping_redis()` and wired `await ping_redis(cfg.redis)` into BFF `lifespan` so unreachable Redis aborts boot cleanly.
> 3. `api/tests/test_core.py` & `api/tests/bff/test_controller.py`: added `test_bff_requires_redis_enabled_and_reachable` (covering `ENABLED=False`, blank `URL`, and unreachable `PING`).
> 4. `arad-live-monitor` (`server.py` + `index.html`): added **`R1: Redis Guard`** button & `0. R1 Redis Guard` step under `Stage 3`.
>
> **Gates (`api/`):**
> - `uv run ruff check .` → **`All checks passed!`**
> - `uv run ruff format --check .` → **`104 files already formatted`**
> - `uv run pytest -ra` → **`567 passed, 6 skipped, 1 warning in 54.24s`**
> - Live negative check: booting `uvicorn main:app --port 8001` with `REDIS_URL=redis://127.0.0.1:6399/0` exited with `Application startup failed` (`Timeout connecting to server`); with `redis://localhost:6379/0`, logged `"BFF: Redis startup PING complete"`.
>
> **How to Check in `arad-live-monitor`:** Open `http://127.0.0.1:5175` → **`Stage 3`** → **`R1: Redis Guard`**: confirms `disabled_redis_rejected.passed: true`, `blank_url_rejected.passed: true`, and `live_redis_ping.reachable: true`.

#### Turn 3 · Runtime Check After Stopping Docker
> [!quote] Prompt
> Verify why the already-running `:8001` BFF remained online after closing Docker, and confirm restarting BFF with Docker stopped fails startup cleanly.

> [!abstract]- Response (Full Details)
> 1. **Why old BFF stayed running:** `R1` is a **startup check** (`_check_auth_mode` + `lifespan` `ping_redis`), so an already-booted process stays bound until restarted (while session requests fail with `500 Timeout connecting to server`).
> 2. **Verified restart with Docker closed:** Stopped `:8001` (`PID 552`) and restarted `uvicorn main:app --port 8001` while Docker/Redis was down → exited immediately with exit code `1` (`RuntimeError: BFF Redis startup PING failed: Timeout connecting to server` · `Application startup failed. Exiting.`).

---

### `R2` — Session Is Fixed at 8 Hours, Not "Sliding" (`done`)

#### Turn 1 · Analysis & Monitor Recognition
> [!quote] Prompt
> Restart the live stack, add an interactive **R2** check in `arad-live-monitor` to demonstrate the fixed 8h session vs "sliding TTL" wording mismatch, and propose the best fix.

> [!abstract]- Response (Full Details)
> **Triage Status vs `dev-vishal` (`0e05429`):** **Still needed** *(comment + vault doc wording only; keep runtime behavior).*
>
> **1. Problem Analysis:**
> - In `api/bff/session.py` <span class="src-ref" title="api/bff/session.py :: BFFSessionMiddleware._persist_session(), _load_session(), _set_cookie()">&lt;/&gt;</span>:
>   - `_persist_session()` runs `redis.expire(key, 28800)` on unmodified requests (`lines 134–139`), refreshing **Redis** TTL.
>   - However, `bff.sid` is only signed **once** when modified (`_set_cookie()` at login, `line 149`), and `_load_session()` calls `self._signer.unsign(raw_cookie, max_age=28800)` (`line 107`).
>   - Because `bff.sid` is never re-signed on read requests, `unsign()` rejects the cookie **8 hours after login** regardless of Redis's refreshed TTL — matching HOV's fixed 8-hour working-day session.
> - **Documentation mismatch:** `Stage 03` table (`Session Store`) and `Entry 05` inaccurately stated `"slides Redis TTL on activity"` / `"sliding via expire"`.
>
> **2. How to Recognize It Manually in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Click **`Stage 3`** → **`R2: Session TTL`**:
>   - `redis_ttl_seconds`: `28800` (refreshed on `GET /auth/me`)
>   - `cookie_signature_timestamp_b64`: unchanged (`cookie_resigned_on_activity: false`) → cookie still expires 8h from login.
>   - *(Also updated `server.py` Redis scanner to `*bff:*` so real `arad:local:bff:session:*` and `arad:local:bff:token:*` keys appear live.)*
>
> **3. Recommended Solution:**
> - Keep HOV's fixed 8h session behavior and update only the comment in `api/bff/session.py` and wording in `Stage 03 - BFF Pod, Redis Session & Okta PKCE.md`.

#### Turn 2 · Code Clarification (`last click` vs `login`)
> [!quote] Prompt
> Clarify directly in code terms: does the user's 8-hour session actually run from the last click without edits, or from login?

> [!abstract]- Response (Full Details)
> - In `api/bff/session.py`, `_persist_session` refreshes Redis (`redis.expire(key, 28800)`) on every request, **but `_set_cookie()` only re-signs `bff.sid` when session data changes (at login)**.
> - Because `_load_session()` runs `self._signer.unsign(raw_cookie, max_age=28800)`, **`unsign()` rejects `bff.sid` 8 hours after login** (even if the user clicks every minute).
> - **No — the opposite:** Redis resets 8h from the last click, **but** the browser cookie expires 8 hours from **login** (fixed session from login, not from last click).

#### Turn 3 · Approval & Execution (`R2`)
> [!quote] Prompt
> Approve **R2**, apply the comment and vault documentation fixes, and record all review chats under `## Review` grouped by each `R<N>` heading without summarizing away details.

> [!abstract]- Response (Full Details)
> - Updated `api/bff/session.py` <span class="src-ref" title="api/bff/session.py :: BFFSessionMiddleware._persist_session()">&lt;/&gt;</span> (`line 136`) with `# Fixed 8h session (cookie max_age runs from login); expire keeps Redis in step.`
> - Updated `Stage 03 - BFF Pod, Redis Session & Okta PKCE.md` (`Session Store` table row & `Entry 05`) to reflect fixed 8h session from login + Redis `EXPIRE` keeping Redis in step.
> - Verified `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), and `uv run pytest tests/bff/ -q` (**`19 passed`**).

### `R3` — Session ID Is Not Renewed at Login (Session Fixation) (`done`)

#### Turn 1 · 4-Part Analysis & Live Monitor Probe
> [!quote] Prompt
> Analyze **R3** (`Session ID is not renewed at login`) across all 4 required dimensions against `dev-vishal` and `hov-apis`, add a live check in `arad-live-monitor`, and propose the single best solution.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - **Ghost session preservation (`api/bff/session.py`):** `_load_session()` (`lines 100–122`) verifies the `TimestampSigner` signature on `bff.sid`, reads `redis.get(_sess_key(session_id))`, and on a cache miss returns `return session_id, SessionData()` (`line 116`) — reusing the same `session_id` even if its Redis key was deleted on `POST /auth/logout` or never existed.
> - **No rotation at login (`api/bff/controller.py`):** `/auth/login` saves `pkce` under the pre-login `session_id`; `/auth/callback` (`lines 133–238`) stores tokens (`service.store_token(session_id, ...)`) and user claims (`session.update({...})`) under that **same** pre-login `session_id`; `/auth/dev-login` (`lines 288–324`) does the same.
>
> **2. Required 4-Part Analysis:**
> 1. **Cookie planting likelihood in ARAD's deployment:** `_set_cookie()` (`api/bff/session.py` `lines 153–164`) sets no `domain=` parameter (`bff.sid` is host-only: `HttpOnly; Max-Age=28800; Path=/; SameSite=lax`, plus `Secure` outside `dev`/`development`/`local`) and signs cookies with `SESSION_SECRET`. Sibling subdomains cannot read or plant `bff.sid`; remaining risk is same-origin XSS, shared-kiosk pre-login cookie replay, or future wildcard-domain misconfiguration.
> 2. **Rotation mechanics:** Rotate on initial login (new `secrets.token_urlsafe(32)`, delete old `session`, `token`, and `token-refresh-lock` keys, set `request.state.session_id = new_id`) and reject ghost cookies in `_load_session()` when `not raw`.
> 3. **Effect on Stage 3B refresh lock & Stage 3C logout:** Initial login has no active refresh tokens or concurrent `/v1/*` requests, so rotation is safe. However, rotating during silent `prompt=none` `scope_topup` (`session.get("user_id")` already set) would race concurrent `get_valid_access_token()` locks (`api/bff/service.py` `lines 351–385`, with Okta `refresh_token_rotation = "ROTATE"` in `infra/terraform/okta/arad_portal.tf`), break peer polling, and cause concurrent tab `/auth/logout` calls (`controller.py` `lines 257–274`) to miss `refresh_token` revocation. Rotation must therefore skip `scope_topup`.
> 4. **`hov-apis` comparison & upstream escalation:** `hov-apis` (`src/backend/bff/controller.py` and `session.py`) has the exact same behavior (preserves `session_id` on Redis miss and reuses pre-login `session_id` on callback). Yes — raise this OWASP A07 finding with the HOV team.
>
> **3. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r3_session_fixation` probe to `arad-live-monitor/server.py` and **`R3: Session Fixation`** button + **`0c. R3 Fixation`** flow step in `index.html`.
> - Live probe output before fix (`:8001`): `pre_login_session_id == post_login_session_id`, `"session_id_rotated": false`, `"fixation_reproduced": true`, `"set_cookie_header": "bff.sid=<signed-bff.sid>; HttpOnly; Max-Age=28800; Path=/; SameSite=lax"`, `"verdict": "NOT ROTATED: _load_session & login/callback reuse pre-login session_id"`.
>
> **4. Single Best Recommended Solution:**
> - Rotate `session_id` on initial authentication (`callback` when `not session.get("user_id")`, plus `dev_login`) and reject ghost cookies in `_load_session()` when `not raw`, while keeping `session_id` stable on silent `scope_topup`; record the 4-part decision in `B2 Review` and raise upstream with HOV.

#### Turn 2 · Session ID Lifecycle Clarification
> [!quote] Prompt
> Give a minimal one-line explanation of when `session_id` is preserved, renewed, changed (rotated), or dropped.

> [!abstract]- Response (Full Details)
> - **Preserved:** Kept as-is on all normal authenticated requests (`/auth/me`, `/v1/*`), and (with R3 fix) during mid-session `scope_topup` (`user_id` already set) so concurrent Stage 3B refresh locks and active tabs do not break.
> - **Renewed:** Now, Redis TTL is refreshed to `8h` (`redis.expire`) under the **same** `session_id` on activity (cookie signature stays fixed from login); with the R3 fix, a **new** `session_id` is also generated whenever a signed cookie has no Redis entry (`not raw`).
> - **Changed (rotated):** Now, **never** rotated at login; with the R3 fix, rotated to a fresh `secrets.token_urlsafe(32)` on initial `/auth/callback` (`not session.get("user_id")`) and `/auth/dev-login`, deleting the old `session`, `token`, and `token_lock` Redis keys.
> - **Dropped:** Deleted on `POST /auth/logout` (`session.destroy()` + `delete_token()` + cleared `bff.sid` cookie) or rejected on missing/tampered/`>8h`-expired `bff.sid` signature (`TimestampSigner.unsign` failure).

#### Turn 3 · Approval, Implementation & Verification (`R3`)
> [!quote] Prompt
> Approve **R3** Turn 2: implement the session rotation fix, add tests, verify in `arad-live-monitor`, and record the decision in `B2 Review` and `Stage 03`.

> [!abstract]- Response (Full Details)
> - **Code Changes (`dev-vishal`):**
>   - `api/bff/session.py` <span class="src-ref" title="api/bff/session.py :: _load_session(), rotate_session_id()">&lt;/&gt;</span>: `_load_session()` now returns `secrets.token_urlsafe(32), SessionData()` when `not raw`; added `rotate_session_id(request)` to issue a new ID, delete `_sess_key(old_id)`, update `request.state.session_id`, and mark modified.
>   - `api/bff/service.py` <span class="src-ref" title="api/bff/service.py :: delete_token()">&lt;/&gt;</span>: `delete_token(session_id)` now deletes both `_token_key(session_id)` and `_token_refresh_lock_key(session_id)`.
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: _rotate_session(), callback(), dev_login()">&lt;/&gt;</span>: added `_rotate_session(request)` and called it in `callback()` (`if not session.get("user_id"):`, skipping `scope_topup`) and `dev_login()`.
> - **Tests Added:**
>   - `api/tests/bff/test_session_and_cache.py`: `test_bff_session_middleware_rotates_missing_redis_cookie`.
>   - `api/tests/bff/test_controller.py`: `test_bff_callback_rotates_session_on_initial_login_and_preserves_on_scope_topup`.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest tests/bff/ -q` (**`21 passed`**), and full `uv run pytest -ra -q` (**`569 passed, 6 skipped`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted BFF (`:8001`) and ran `R3: Session Fixation` -> `"session_id_rotated": true`, `"fixation_reproduced": false`, `"redis_keys_under_pre_sid": []`, `"redis_keys_under_post_sid": ["arad:local:bff:session:...", "arad:local:bff:token:..."]`, `"verdict": "ROTATED: new session_id issued on login"`.
> - **Vault Records:** Recorded the 4-part analysis decision & fixed status in `ARAD vault/ARAD Review/B2 Review - Decisions for Vishal (Stages 3–4).md` and logged `### R3` under `## Review` in `Stage 03`.

### `R4` — Scope Names: Use the Okta Terraform Format (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **R4** (`Scope names: use the Okta Terraform format`): analyze the drift between Terraform, BFF, and API, add a live monitor check, and propose the single best solution.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal` vs. Terraform):**
> - **Terraform (`infra/terraform/okta/locals.tf` `lines 66–79`):** defines **11** ARAD scopes (`arad.inventory:read`, `arad.inventory:write`, `arad.scanning:read`, `arad.scanning:write`, `arad.governance:read`, `arad.governance:write`, `arad.governance:admin`, `arad.cost:read`, `arad.cost:write`, `arad.portfolio:read`, `arad.audit:read`) plus `"groups"`, missing 5 scopes (`arad.inventory:admin`, `arad.scanning:admin`, `arad.cost:admin`, `arad.notifications:read`, `arad.notifications:write`).
> - **BFF (`api/bff/service.py` `lines 35–60, 105–114`):** duplicates **16 unprefixed** scopes (`_BASE_SCOPES`, `_WRITE_SCOPES`, `_ADMIN_SCOPES`).
> - **API (`api/services/auth/scope_validator.py` `lines 16–35` + 5 domain controllers):** `CORE_SCOPE_CATALOG` and all `require_scope([...])` calls also use the **16 unprefixed** names.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r4_scope_drift` probe to `arad-live-monitor/server.py` and **`R4: Scope Drift`** button + **`0d. R4 Scopes`** step in `index.html`.
> - Live probe output before fix: `"aligned": false`, `"terraform_locals_tf_count": 11`, `"api_core_scope_catalog_count": 16`, `"bff_scopes_count": 16`, `"missing_in_terraform_locals_tf": ["arad.cost:admin", "arad.inventory:admin", "arad.notifications:read", "arad.notifications:write", "arad.scanning:admin"]`, `"verdict": "DRIFT DETECTED: Terraform uses arad.* (11 scopes) while BFF/API use unprefixed (16 scopes)"`.
>
> **3. Single Best Recommended Solution:**
> - Add the 5 missing `arad.*` scopes to `infra/terraform/okta/locals.tf`; centralize `BASE_ARAD_SCOPES`, `WRITE_ARAD_SCOPES`, `ADMIN_ARAD_SCOPES`, and `CORE_SCOPE_CATALOG` in `api/services/auth/scope_validator.py` and import them in `api/bff/service.py`; update all `require_scope(...)` calls, `openapi.snapshot.json`, tests, and `ARAD Control Plane API Inventory & Okta Scopes Plan.md`; add a Terraform-vs-Python anti-drift test.

#### Turn 2 · Approval, Implementation & Verification (`R4`)
> [!quote] Prompt
> Approve **R4** Turn 2: align Terraform, BFF, API, OpenAPI snapshot, and vault notes, add the anti-drift test, and verify in `arad-live-monitor`.

> [!abstract]- Response (Full Details)
> - **Code & Infra Changes (`dev-vishal`):**
>   - `infra/terraform/okta/locals.tf` <span class="src-ref" title="infra/terraform/okta/locals.tf :: local.scopes">&lt;/&gt;</span>: added `arad.inventory:admin`, `arad.scanning:admin`, `arad.cost:admin`, `arad.notifications:read`, `arad.notifications:write` (`16` ARAD scopes total; coordinate `terraform apply` with Nawaz).
>   - `api/services/auth/scope_validator.py` <span class="src-ref" title="services/auth/scope_validator.py :: BASE_ARAD_SCOPES, WRITE_ARAD_SCOPES, ADMIN_ARAD_SCOPES, CORE_SCOPE_CATALOG">&lt;/&gt;</span>: centralized all 16 `arad.*` scopes in `BASE_ARAD_SCOPES`, `WRITE_ARAD_SCOPES`, `ADMIN_ARAD_SCOPES`, and `CORE_SCOPE_CATALOG`.
>   - `api/bff/service.py` <span class="src-ref" title="api/bff/service.py :: _BASE_SCOPES, _WRITE_SCOPES, _ADMIN_SCOPES, scopes_for_role()">&lt;/&gt;</span>: imports the shared scope tuples from `scope_validator` and uses `"arad.audit:read"`.
>   - Updated `require_scope([...])` across all 5 controllers (`inventory`, `scanning`, `governance`, `cost`, `portfolio`), refreshed `api/tests/openapi.snapshot.json`, updated 4 test files, and added `test_terraform_locals_matches_core_scope_catalog` in `api/tests/shared/test_scope_validator.py`.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest -ra -q` (**`570 passed, 6 skipped`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8000`, `:8001`, and `:5175` and ran `R4: Scope Drift` -> `"aligned": true`, `"terraform_locals_tf_count": 16`, `"api_core_scope_catalog_count": 16`, `"bff_scopes_count": 16`, `"missing_in_terraform_locals_tf": []`, `"unprefixed_in_api_catalog": []`, `"unprefixed_in_bff_service": []`, `"verdict": "ALIGNED: all 16 arad.* scopes match across Terraform, BFF, and API"`.
> - **Vault Records:** Updated `ARAD Control Plane API Inventory & Okta Scopes Plan.md` to `arad.*`, marked `R4` done in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### R4` under `## Review` in `Stage 03`.

### `R5` — Scope Tiering by Role Happens in the BFF, as in HOV (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **R5** (`Scope tiering by role happens in the BFF`): verify Terraform and BFF behavior against `ARAD Control Plane API Inventory & Okta Scopes Plan.md`, add a live monitor check, and propose the single best solution.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (Code & Terraform vs. Docs):**
> - **Actual Terraform & BFF behavior (already matches HOV):** `infra/terraform/okta/arad_portal.tf` (`lines 58–74`) defines one `okta_auth_server_policy_rule.portal` whitelisting `group_whitelist = [data.okta_group.access.id]` and `scope_whitelist = local.all_scope_names`; `infra/terraform/okta/locals.tf` (`lines 64–65`) notes *"Which role gets which scope is decided in the BFF (as HOV does), not here."* `api/bff/service.py :: scopes_for_role()` (`lines 104–113`) enforces the 3 tiers (`platform_admin`: 16, `leadership`: 8, `developer`/`manager`/`data_owner`: 11), while Gate 2 (OpenFGA) handles per-app checks.
> - **Outdated Vault documentation (`ARAD Control Plane API Inventory & Okta Scopes Plan.md`):** Section 4.1 (`line 175`) and Task `T2` (`line 208`) still claimed Okta Authorization Server Policy rules enforced `:admin` and `arad.audit:read` per group.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r5_scope_tiering` probe to `arad-live-monitor/server.py` and **`R5: Scope Tiering`** button + **`0e. R5 Tiering`** step in `index.html`.
> - Live probe output: `"okta_portal_whitelists_all_scopes": true`, `"bff_scopes_for_role_counts": {"platform_admin": 16, "leadership": 8, "manager": 11, "data_owner": 11, "developer": 11}`, `"platform_admin_has_admin": true`, `"developer_has_write_no_admin": true`, `"verdict": "CONFIRMED: Okta whitelists all_scope_names for access group; BFF scopes_for_role() enforces tiers"`.
>
> **3. Single Best Recommended Solution:**
> - Keep Terraform and BFF code untouched; update `ARAD Control Plane API Inventory & Okta Scopes Plan.md` (Section 4.1 + Task `T2`) to state that Okta whitelists all ARAD scopes for the access group and role-based tiering is performed in the BFF (`scopes_for_role`), with Gate 2 (OpenFGA) handling per-app authorization.

#### Turn 2 · Approval, Doc Update & Commit (`R5`)
> [!quote] Prompt
> Approve **R5** Turn 2: stick strictly to the review and Scopes Plan markdown updates, log in `Stage 03`, and commit `R5`.

> [!abstract]- Response (Full Details)
> - **Docs Updated:**
>   - `ARAD Control Plane API Inventory & Okta Scopes Plan.md`: updated Section 4.1 (`line 175`) and Task `T2` (`line 208`) to drop per-group Okta `:admin`/`arad.audit:read` policy rules and document BFF `scopes_for_role` tiering + Gate 2 (OpenFGA).
>   - `ARAD Review/B2 Review - Decisions for Vishal (Stages 3–4).md`: marked `R5` done.
>   - `Stage 03 - BFF Pod, Redis Session & Okta PKCE.md`: logged `### R5` under `## Review`.
> - **Repo State:** No code/Terraform edits in `ARAD-Control-Plane-Rework` (`dev-vishal` remains clean); committed `R5` in `ARAD vault`.

### `R6` — Request `groups`; Refuse Users with No ARAD Role (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **R6** (`Request groups; refuse users with no ARAD role`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - **R6a (`api/bff/service.py` `lines 40–47`):** `_BASE_SCOPES` omitted `"groups"`, so `/auth/login` never requested `"groups"` and Okta's `okta_auth_server_claim.groups` never emitted `ARAD-*` groups into the ID token.
> - **R6b (`api/bff/controller.py` `lines 176–177, 264` & `api/bff/models.py` `line 20`):** `callback()` fell back to `"developer"` when `role_from_groups(groups)` returned `None`, `me()` defaulted `session.get("role", "developer")`, and `MeResponse.role` defaulted to `"developer"`.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r6_groups_and_role` probe to `arad-live-monitor/server.py` and **`R6: Groups & 403`** button + **`0f. R6 Groups/403`** step in `index.html`.
> - Live probe output before fix: `"groups_in_base_scopes": false`, `"groups_in_scopes_for_role_none": false`, `"controller_has_developer_fallback": true`, `"me_response_role_default": "developer"`, `"fixed": false`, `"verdict": "GAP DETECTED: 'groups' not requested in _BASE_SCOPES and callback/me fall back to 'developer'"`.
>
> **3. Single Best Recommended Solution:**
> - Add `"groups"` to `_BASE_SCOPES` in `api/bff/service.py`; in `callback()`, when `mapped_role is None`, delete pre-login tokens/session and return `403` `{"detail": "No ARAD role assigned"}`; remove `"developer"` defaults from `me()` and `MeResponse.role`.

#### Turn 2 · Approval, Implementation & Verification (`R6`)
> [!quote] Prompt
> Approve **R6** Turn 2: implement the `"groups"` scope and `403` guard, update tests, verify in `arad-live-monitor`, log in `Stage 03` & `B2 Review`, and commit **R6**.

> [!abstract]- Response (Full Details)
> - **Code Changes (`dev-vishal`):**
>   - `api/bff/service.py` <span class="src-ref" title="api/bff/service.py :: _BASE_SCOPES">&lt;/&gt;</span>: added `"groups"` to `_BASE_SCOPES`.
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: callback(), me()">&lt;/&gt;</span>: `callback()` now calls `await service.delete_token(session_id)`, `session.destroy()`, and returns `JSONResponse(status_code=403, content={"detail": "No ARAD role assigned"})` when `mapped_role is None`; `me()` passes `role=session.get("role")`.
>   - `api/bff/models.py` <span class="src-ref" title="api/bff/models.py :: MeResponse">&lt;/&gt;</span>: changed `MeResponse.role` default from `"developer"` to `None`.
> - **Tests Updated & Added:**
>   - `api/tests/bff/test_controller.py`: added `test_bff_login_requests_groups_and_refuses_no_arad_role_with_403`; updated `test_bff_proxy_strips_spoofed_headers_and_injects_bearer` mock `id_token` to include `"groups": ["ARAD-Developer"]`.
>   - `api/tests/bff/test_csrf.py`: updated `_login_bff_client` mock `id_token` to include `"groups": ["ARAD-Developer"]`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` & `:5175` and ran `R6: Groups & 403` -> `"groups_in_base_scopes": true`, `"groups_in_scopes_for_role_none": true`, `"controller_has_developer_fallback": false`, `"me_response_role_default": null`, `"fixed": true`, `"verdict": "FIXED: 'groups' requested at login and unassigned users refused with 403"`.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest -ra -q` (**`571 passed, 6 skipped`**).
> - **Vault Records:** Appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md` (preserving all original text) and logged `### R6` under `## Review` in `Stage 03`.

### `R8` — Put Okta Users into the `users` Table at Login (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **R8** (`Put Okta users into the users table at login`): inspect `dev-vishal` (`bff/controller.py`, `auth_compat.py`, `services/auth/deps.py`), add a live monitor check, and propose the single best solution.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/services/auth/deps.py :: current_user()` (`lines 12–19`) looks up the caller by `email` in the `users` table and raises `401 Unknown or inactive user` when absent or inactive.
> - `api/bff/controller.py :: callback()` (`lines 173–213`) only wrote to Redis and never upserted `User` or wrote `audit_log` (unlike legacy `api/api/control_plane/auth_compat.py` `lines 50–59`), causing real Okta users to fail with `401`, stale DB roles on Okta group changes, and missing `active` checks.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r8_user_sync` probe to `arad-live-monitor/server.py` and **`R8: Okta User Sync`** button + **`0g. R8 User Sync`** step in `index.html`.
> - Live probe output before fix: `"callback_upserts_user": false`, `"callback_checks_user_active": false`, `"callback_writes_okta_audit": false`, `"fixed": false`, `"verdict": "GAP DETECTED: BFF /auth/callback never upserts Okta users into users table; real Okta users get 401 on API"`.
>
> **3. Single Best Recommended Solution:**
> - Add `_sync_okta_user(email, name, role, write_audit=...)` in `api/bff/controller.py` called from `callback()` to upsert `User` (`email`, `name`, `role`), block `not user.active` with `403` `{"detail": "Account is inactive"}` before persisting Redis tokens/session, and write `audit.log(db, user.email, "login", "user", user.id, {"method": "okta"})` on initial login.

#### Turn 2 · Approval, Implementation & Verification (`R8`)
> [!quote] Prompt
> Approve **R8** Turn 2: implement Okta user upsert, active check, and audit logging, add tests, verify in `arad-live-monitor`, log in `B2 Review` & `Stage 03`, and commit **R8**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: _sync_okta_user(), callback()">&lt;/&gt;</span>: added `_sync_okta_user()` and invoked it inside `callback()` (rejecting missing email or `not user.active` with `403` and destroying pre-login session/tokens, while skipping duplicate audit rows on silent `scope_topup`).
>   - `api/tests/bff/test_controller.py`: initialized isolated per-test SQLite DB in `_bff_test_app` and added `test_bff_callback_upserts_user_updates_role_audits_and_blocks_inactive`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` & `:5175` and ran `R8: Okta User Sync` -> `"callback_upserts_user": true`, `"callback_checks_user_active": true`, `"callback_writes_okta_audit": true`, `"fixed": true`, `"verdict": "FIXED: BFF /auth/callback upserts Okta user + role, blocks inactive (403), and writes audit_log"`.
> - **Vault Records:** Appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md` (preserving all original text) and logged `### R8` under `## Review` in `Stage 03`.

### `R9` — Dev Login Must Send a Real Signed JWT (`done`; proxy awaits `A2`/`G1`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **R9** (`Dev login must send a real signed JWT`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/bff/controller.py :: dev_login()` (`lines 370–377`) stored `"access_token": f"dev-token:{email}"` instead of a signed JWT.
> - `api/services/auth/jwt_validator.py` & `fga_auth_middleware.py` require a signed JWT carrying `sub`, `uid`, `email`, `scp`, `groups`, `iss`, `aud`, `exp`, causing `/v1/*` proxy calls to fail in local dev mode.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r9_dev_jwt` probe to `arad-live-monitor/server.py` and **`R9: Dev JWT`** button + **`0h. R9 Dev JWT`** step in `index.html`.
> - Live probe output before fix: `"access_token_prefix": "dev-token:adam.admin@example.com"`, `"is_plain_dev_token": true`, `"proxy_v1_inventory_status": 401`, `"fixed": false`.
>
> **3. Single Best Recommended Solution:**
> - Mint an `HS256` JWT in `dev_login()` via `mint_dev_access_token()` using a SHA-256 key derived from `SESSION_SECRET`, and validate it in `JWTValidator` strictly when `ENV=local` and `AUTH_MODE=dev` (refusing outside `local`/`dev`).

#### Turn 2 · Approval, Implementation & Verification (`R9`)
> [!quote] Prompt
> Approve **R9** Turn 2: implement local-dev JWT minting and validation, add tests, verify in `arad-live-monitor`, log in `B2 Review` & `Stage 03`, and commit **R9**.

> [!abstract]- Response (Full Details)
> - **Code Changes (`dev-vishal`):**
>   - `api/services/auth/jwt_validator.py` <span class="src-ref" title="api/services/auth/jwt_validator.py :: JWTValidator, dev_jwt_signing_key()">&lt;/&gt;</span>: added `LOCAL_DEV_ISSUER`, `LOCAL_DEV_AUDIENCE`, `dev_jwt_signing_key()`, and `HS256` validation strictly when `env == "local" and auth_mode == "dev"` and `OKTA_JWKS_URI` is unset.
>   - `api/bff/service.py` & `api/bff/controller.py` <span class="src-ref" title="api/bff/service.py :: mint_dev_access_token(), api/bff/controller.py :: dev_login()">&lt;/&gt;</span>: added `mint_dev_access_token()` and updated `dev_login()` to store the signed JWT.
> - **Tests Added:** `test_bff_dev_login_mints_signed_jwt_accepted_by_api_validator` (`tests/bff/test_controller.py`) and `test_jwt_validator_refuses_dev_key_outside_local_dev` (`tests/shared/test_jwt_validator.py`).
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest -ra -q` (**`574 passed, 6 skipped`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8000`, `:8001`, & `:5175` and ran `R9: Dev JWT` -> `"access_token_prefix": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpX..."`, `"is_jwt_format": true`, `"is_plain_dev_token": false`; live `/v1/inventory/apps` on `:8000` still returned `401 Missing authentication context` because `FGAAuthMiddleware` is gated on `OKTA_JWKS_URI` in `core/middleware.py:80` (tracked under **A2 / G1**).
> - **Vault Records:** Appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md` (preserving all original text) and logged `### R9` under `## Review` in `Stage 03`.

### `R7` — Two-Step Login as in HOV (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **R7** (`Two-step login as in HOV`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution strictly matching `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal` vs. `B2 Review`):**
> - `api/bff/service.py` (`lines 46–108`): `scopes_for_role(None)` returned `_BASE_SCOPES`, requesting 7 `arad.*` scopes up front before the user's role was known.
> - `api/bff/controller.py` (`lines 179–186`): on `scope_topup` errors (`login_required`, `interaction_required`, `consent_required`), `callback()` kept the round-1 session and redirected to `{origin}{original_uri}` (which would leave zero `arad.*` scopes once round 1 only requests login basics).
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `r7_two_step_login` probe to `arad-live-monitor/server.py` and **`R7: 2-Step Login`** button + **`0i. R7 2-Step`** step in `index.html`.
> - Live probe output before fix: `"arad_scopes_requested_upfront"` had 7 `arad.*` scopes, `"fixed": false`, `"verdict": "GAP DETECTED: initial login asks 7 arad.* scopes upfront & topup failure keeps session"`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Split `_BASE_SCOPES` into `_LOGIN_SCOPES = ("openid", "profile", "email", "offline_access", "groups")` (temporary `"groups"` until B3/B4 OpenFGA) and `_READ_SCOPES = BASE_ARAD_SCOPES`; `scopes_for_role(None)` returns `list(_LOGIN_SCOPES)`.
> - Change `scope_topup` failure branch in `callback()` to clear tokens/session (`delete_token` + `session.destroy()`) and redirect to `/auth/login?return_to=...` for a visible Okta login.

#### Turn 2 · Approval, Implementation & Verification (`R7`)
> [!quote] Prompt
> Approve **R7** Turn 2: implement two-step login and top-up failure re-login, update tests, verify in `arad-live-monitor`, update `Stage 03` + `B2 Review`, and commit **R7**.

> [!abstract]- Response (Full Details)
> - **Code Changes (`dev-vishal`):**
>   - `api/bff/service.py` <span class="src-ref" title="api/bff/service.py :: _LOGIN_SCOPES, _READ_SCOPES, scopes_for_role()">&lt;/&gt;</span>: split `_BASE_SCOPES` into `_LOGIN_SCOPES` (5 scopes) and `_READ_SCOPES`; `scopes_for_role(None)` returns `list(_LOGIN_SCOPES)`.
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: callback()">&lt;/&gt;</span>: `scope_topup` failure (`login_required`, `interaction_required`, `consent_required`) now clears tokens/session and redirects (`302`) to `/auth/login?return_to={original_uri}`.
>   - Updated `arad-live-monitor/server.py` (`r4_scope_drift`, `r6_groups_and_role`, `r7_two_step_login`) for `_LOGIN_SCOPES` / `_READ_SCOPES`.
> - **Tests Updated & Added (`api/tests/bff/test_controller.py`):** updated `test_bff_silent_prompt_none_scope_topup_and_fallback` and added `test_bff_two_step_login_requests_login_basics_and_tops_up_developer`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` & `:5175` and ran `R7: 2-Step Login` -> `"initial_login_scopes": ["openid","profile","email","offline_access","groups"]`, `"arad_scopes_requested_upfront": []`, `"topup_error_keeps_session": false`, `"fixed": true`, `"verdict": "FIXED: initial login asks only OIDC+groups; failed silent top-up triggers visible login"`.
> - **Vault Records:** Updated `Stage 03` (`3C` Two-Step Login row + `### R7`) and appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`.

### `C1` — Callback Errors Must Return the User to the App, Not a 500 (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **C1** (`Callback errors must return the user to the app, not a 500`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal` vs. HOV):**
> - `api/bff/controller.py :: callback()` had no outer `try/except`, so any token-exchange or downstream failure surfaced as an unhandled `500 Internal Server Error` (unlike HOV `bff/controller.py:385–390`).
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `c1_callback_500` probe to `arad-live-monitor/server.py` and **`C1: Callback 500`** button + **`0j. C1 Callback`** step in `index.html`.
> - Live probe output before fix: `"callback_status": 500`, `"callback_location": ""`, `"fixed": false`, `"verdict": "GAP DETECTED: /auth/callback returned 500 instead of 302 ?auth_error=..."`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Wrap `callback()` in `try/except Exception as exc:`, log the error, clear `pkce`, and return `RedirectResponse(url=f"{origin}?auth_error={quote('Authentication failed — please try again')}", status_code=302)`.

#### Turn 2 · Approval, Implementation & Verification (`C1`)
> [!quote] Prompt
> Approve **C1** Turn 2: implement the callback `try/except` redirect, add test, verify in `arad-live-monitor`, log in `B2 Review` & `Stage 03`, and commit **C1**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: callback(), _handle_callback()">&lt;/&gt;</span>: wrapped `callback()` around `_handle_callback()` with `try/except Exception as exc:`, logging via `logger.exception(...)`, clearing `pkce`, and redirecting (`302`) to `{origin}?auth_error=Authentication%20failed%20%E2%80%94%20please%20try%20again`.
>   - `api/tests/bff/test_controller.py`: added `test_bff_callback_redirects_with_auth_error_when_exchange_fails`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` and ran `C1: Callback 500` -> `"callback_status": 302`, `"callback_location": "http://127.0.0.1:5175?auth_error=Authentication%20failed%20%E2%80%94%20please%20try%20again"`, `"fixed": true`, `"verdict": "FIXED: /auth/callback catches token-exchange error and redirects (302 ?auth_error=...)"`.
> - **Vault Records:** Appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md` (preserving all original text) and logged `### C1` under `## Review` in `Stage 03`.

### `C2` — Proxy Must Return 502/504 When the API Pod Fails (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **C2** (`Proxy must return 502/504 when the API pod fails`), and going forward check off `- [x]` checkboxes in `B2 Review` with `**Completed:**` below them.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal` vs. HOV):**
> - `api/bff/controller.py :: proxy_api()` (`lines 450–456`) had no `try/except` around `service.get_main_api_client().request(...)`, so `httpx.TimeoutException` or `httpx.RequestError` caused a raw `500` instead of HOV's `504` / `502` (`bff/controller.py:654–659`).
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `c2_proxy_502` probe to `arad-live-monitor/server.py` and **`C2: Proxy 502/504`** button + **`0k. C2 Proxy 502`** step in `index.html`.
> - Live probe output before fix: `"handles_timeout_504": false`, `"handles_upstream_error_502": false`, `"uses_problem_json": false`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Extract `_problem()` (`application/problem+json`) in `api/bff/controller.py` and wrap `get_main_api_client().request(...)` with `except httpx.TimeoutException` (`504`) and `except httpx.RequestError` (`502`); add tests for connection refused (`502`) and timeout (`504`).

#### Turn 2 · Approval, Implementation & Verification (`C2`)
> [!quote] Prompt
> Approve **C2** Turn 2: implement 502/504 `problem+json` handling, add tests, verify in `arad-live-monitor`, check off `R7`/`C1`/`C2` checkboxes in `B2 Review`, log in `Stage 03`, and commit **C2**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: _problem(), proxy_api()">&lt;/&gt;</span>: extracted `_problem()` and wrapped `proxy_api()` upstream calls with `httpx.TimeoutException` -> `504` and `httpx.RequestError` -> `502` (`application/problem+json`).
>   - `api/tests/bff/test_controller.py`: added `test_bff_proxy_returns_502_on_connect_error_and_504_on_timeout`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` and ran `C2: Proxy 502/504` -> `"handles_timeout_504": true`, `"handles_upstream_error_502": true`, `"uses_problem_json": true`, `"fixed": true`, `"verdict": "FIXED: proxy_api returns 504 on TimeoutException and 502 on upstream errors (problem+json)"`.
> - **Vault Records:** Checked off `- [x]` checkboxes for `R7`, `C1`, and `C2` + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### C2` under `## Review` in `Stage 03`.

### `C3` — Proxy Must Not Be Able to Leave `/v1` (`done`; `auth_compat.py` deletion stays for cutover)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **C3** (`Proxy must not be able to leave /v1`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/bff/controller.py :: proxy_api()` (`lines 438–440`) built `target_path = f"/v1/{path}"` directly without checking dot segments or normalized paths, allowing `%2E%2E` / `..%2F` to escape `/v1/` on `:8000`.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `c3_proxy_traversal` probe to `arad-live-monitor/server.py` and **`C3: Path Traversal`** button + **`0l. C3 Traversal`** step in `index.html`.
> - Live probe output before fix against `:8001` → `:8000`: `{"/v1/%2E%2E/docs": 200, "/v1/..%2Fdocs": 200, "/v1/..%2Fapi%2Fme": 401}`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Check decoded path segments and `posixpath.normpath` in `proxy_api()`, returning `404` if any segment is `"."` or `".."` or if the resolved path does not start with `"/v1/"`; add tests for all three probe paths.

#### Turn 2 · Approval, Implementation & Verification (`C3`)
> [!quote] Prompt
> Approve **C3** Turn 2: implement the `/v1/` path traversal guard, add tests, verify in `arad-live-monitor`, check off `C3` boxes in `B2 Review`, log in `Stage 03`, and commit **C3**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: proxy_api()">&lt;/&gt;</span>: added `unquote(path)` + `posixpath.normpath` guard returning `404` on `.` / `..` segments or paths escaping `/v1/`.
>   - `api/tests/bff/test_controller.py`: added parametrized `test_bff_proxy_blocks_path_traversal_leaving_v1` for `/v1/..%2Fapi%2Fme`, `/v1/%2E%2E/docs`, and `/v1/..%2Fdocs`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` and ran `C3: Path Traversal` -> `{"/v1/%2E%2E/docs": 404, "/v1/..%2Fdocs": 404, "/v1/..%2Fapi%2Fme": 404}`, `"fixed": true`, `"verdict": "FIXED: all traversal probes blocked with 404 inside proxy_api"`.
> - **Vault Records:** Checked off `C3` proxy checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### C3` under `## Review` in `Stage 03`.

### `C4` — Proxy Must Drop `Set-Cookie` from API Responses (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **C4** (`Proxy must drop Set-Cookie from API responses`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/bff/controller.py` (`line 45`): `_RESPONSE_DROPPED_HEADERS = frozenset({"transfer-encoding", "connection", "content-encoding"})` did not strip `set-cookie`, allowing upstream `Set-Cookie` headers from `:8000` to reach the browser.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `c4_drop_set_cookie` probe to `arad-live-monitor/server.py` and **`C4: Drop Set-Cookie`** button + **`0m. C4 Set-Cookie`** step in `index.html`.
> - Live probe output before fix: `"response_dropped_headers": ["connection", "content-encoding", "transfer-encoding"]`, `"drops_set_cookie": false`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Add `"set-cookie"` to `_RESPONSE_DROPPED_HEADERS` in `api/bff/controller.py` and add a test verifying upstream `Set-Cookie` headers are stripped.

#### Turn 2 · Approval, Implementation & Verification (`C4`)
> [!quote] Prompt
> Approve **C4** Turn 2: add `"set-cookie"` to `_RESPONSE_DROPPED_HEADERS`, add test, verify in `arad-live-monitor`, check off `C4` boxes in `B2 Review`, log in `Stage 03`, and commit **C4**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/bff/controller.py` <span class="src-ref" title="api/bff/controller.py :: _RESPONSE_DROPPED_HEADERS">&lt;/&gt;</span>: added `"set-cookie"` to `_RESPONSE_DROPPED_HEADERS`.
>   - `api/tests/bff/test_controller.py`: added `test_bff_proxy_drops_upstream_set_cookie_header`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` & `:5175` and ran `C4: Drop Set-Cookie` -> `"response_dropped_headers": ["connection", "content-encoding", "set-cookie", "transfer-encoding"]`, `"drops_set_cookie": true`, `"fixed": true`, `"verdict": "FIXED: 'set-cookie' is stripped in _RESPONSE_DROPPED_HEADERS"`.
> - **Vault Records:** Checked off `C4` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### C4` under `## Review` in `Stage 03`.

### `C5` — Test Fakes Must Look Like Real Okta Tokens (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **C5** (`Test fakes must look like real Okta tokens`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/tests/bff/test_controller.py` (`line 81`): `test_bff_pkce_login_callback_me_and_logout` still included `"groups"` inside the fake `access_token` (`_make_jwt({"sub": "u-1", "groups": ["ARAD-Platform-Admin"]})`), whereas real Okta emits `groups` only in `id_token`. (The `403` no-group test was already added in **R6**.)
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `c5_fake_tokens` probe to `arad-live-monitor/server.py` and **`C5: Fake Tokens`** button + **`0n. C5 Fake Tokens`** step in `index.html`.
> - Live probe output before fix: `"fake_access_tokens_with_groups": ["line 81: ..."]`, `"has_403_no_group_test": true`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Remove `"groups"` from the fake `access_token` in `api/tests/bff/test_controller.py` (`line 81`) so `groups` lives only on `id_token`.

#### Turn 2 · Approval, Implementation & Verification (`C5`)
> [!quote] Prompt
> Approve **C5** Turn 2: remove `"groups"` from fake `access_token`, verify tests & `arad-live-monitor`, check off `C5` boxes in `B2 Review`, log in `Stage 03`, and commit **C5**.

> [!abstract]- Response (Full Details)
> - **Test Change (`dev-vishal`):** `api/tests/bff/test_controller.py` (`line 81`) updated to `"access_token": _make_jwt({"sub": "u-1"})`.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest tests/bff/ -q` (**`31 passed`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** `C5: Fake Tokens` -> `"fake_access_tokens_with_groups": []`, `"has_403_no_group_test": true`, `"fixed": true`, `"verdict": "FIXED: no fake access_token contains groups & 403 no-group test present"`.
> - **Vault Records:** Checked off `C5` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### C5` under `## Review` in `Stage 03`.
