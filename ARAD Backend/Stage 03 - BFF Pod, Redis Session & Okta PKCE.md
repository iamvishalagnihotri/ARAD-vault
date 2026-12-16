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

| Area                    | Before (Old ARAD)                                                                                   | HOV Reference (`hov-apis`)                                                                       | After (New ARAD)                                                                                                                    | Why This Benefits ARAD                                                                                                                         |
| ----------------------- | --------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| **Session Store** <span class="src-ref" title="api/bff/session.py :: BFFSessionMiddleware, SessionData">&lt;/&gt;</span> | Starlette `SessionMiddleware` storing claims directly in an unsigned/client cookie (`arad_session`) | `bff/session.py` (`BFFSessionMiddleware` + `itsdangerous.TimestampSigner` `bff.sid` + Redis TTL) | `api/bff/session.py` storing only a signed random `session_id` in `bff.sid` and full session JSON in Redis | Keeps tokens & claims completely off the browser (`D8`), supports server-side `destroy()`, and slides Redis TTL on activity |
| **Redis Client & Keys** <span class="src-ref" title="api/services/cache/client.py :: get_async_client() & keys.py :: KeyBuilder">&lt;/&gt;</span> | None (no caching or shared session store) | `services/cache/{client,keys}.py` + `bff/redis_client.py` with `Noop` fallbacks | `api/services/cache/{client,keys}.py` + `api/bff/redis_client.py` (`KeyBuilder`, `NoopAsyncClient` where `nx=True` returns `False`) | One shared Redis connection pool for BFF sessions, refresh locks (`3B`), and OpenFGA caching (`Stage 5`); safe to import without Redis running |
| **BFF Configuration** <span class="src-ref" title="api/core/settings.py :: BFFSettings, get_bff_settings()">&lt;/&gt;</span> | Monolith `Settings` mixed frontend/OIDC/DB together | Separate `BFFSettings` (`SESSION_MAX_AGE`, `OKTA_REDIRECT_URI`, `API_UPSTREAM_URL`) | `BFFSettings` + `get_bff_settings()` in `core/settings.py` | Lets `APP_TYPE=bff` run cleanly in its own pod with dedicated cookie/Okta/upstream settings |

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
| **Upstream `/v1/*` Proxy** <span class="src-ref" title="api/bff/controller.py :: proxy_api(), _PROXY_DROPPED_HEADERS">&lt;/&gt;</span> | Frontend called API pod directly with session cookie | `_proxy_request()` strips `_PROXY_DROPPED_HEADERS` (`cookie`, `x-user-id`, `x-forwarded-*`) and injects `Bearer` JWT | `proxy_api()` strips spoofed headers, forwards client IP + `x-correlation-id`, and attaches Redis-backed Okta `Bearer` token | Prevents header-spoofing and keeps JWTs invisible to browser JavaScript |
| **Local Dev Fallback (`D1`)** <span class="src-ref" title="api/bff/controller.py :: _require_dev_mode(), dev_users(), dev_login()">&lt;/&gt;</span> | Always mounted `/api/auth/{users,dev-login}` when `AUTH_MODE=dev` | N/A | `/auth/users` and `/auth/dev-login` return **`404`** unless `auth_mode == "dev" and env == "local"` | Allows offline dev/E2E testing without Okta while failing closed in QA/Prod |

#### `3C` & Full Stage 3 Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`96 files already formatted`**.
- **Stage 3 BFF + Core Suite (`api/`):** `uv run pytest tests/bff/ tests/test_core.py -v` → **`16 passed in 1.96s`**.
- **Full Regression Suite (`api/`):** `uv run pytest -ra` → **`552 passed, 6 skipped, 1 warning in 59.78s`**.

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-14 14:15`

> [!quote] Prompt
> `add this in cmd md and continue stage 3`

> [!abstract]- Response & Details
> - Added the **5-Step Safe Git Branch Sync & Merge Playbook** to `ARAD Commands & Local Runbook.md`.
> - Completed **Stage 3 · Sub-Stage `3A`**: added `BFFSettings` + `RedisSettings` pool/timeout fields in `core/settings.py`, created `services/cache/{__init__,keys,client}.py` and `bff/{redis_client,session}.py`, added `fakeredis[lua]` to `pyproject.toml`, and wrote `tests/bff/test_session_and_cache.py`.
> - Verified `uv sync` (`fakeredis==2.41.0`, `lupa==2.8`), `ruff check .` (`0`), `ruff format --check .` (`91 files already formatted`), and `pytest tests/bff/ tests/test_core.py -v` (`9 passed in 2.34s`).
> - Next up: **Sub-Stage `3B`** (`bff/service.py` — Okta OIDC discovery, PKCE `S256`, `_sanitize_return_to`, Redis `SET NX EX 10` refresh lock + Lua `_RELEASE_LOCK_LUA`, token revocation & logout URL).

**Entry 02** · `2026-12-14 15:27`

> [!quote] Prompt
> `continue` (Execute Sub-Stage `3B`).

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `3B`**: `api/bff/service.py` (`initialize_oidc`, `generate_pkce`, `build_authorization_url`, `exchange_code_for_tokens`, `refresh_access_token`, `revoke_refresh_token`, `build_logout_url`, `sanitize_return_to`, `scopes_for_role`, `store_token` with `SESSION_MAX_AGE` TTL, and `get_valid_access_token` with `SET NX EX 10` + `_await_peer_refresh` + Lua `_RELEASE_LOCK_LUA`).
> - Added `TOKEN_TTL_SECONDS` to `BFFSettings` (`core/settings.py`) and wrote `tests/bff/test_token_refresh.py` (`4` tests).
> - Verified `ruff check .` (`0`), `ruff format --check .` (`93 files already formatted`), and `pytest tests/bff/ tests/test_core.py -v` (**`13 passed in 2.26s`**).
> - Next up: **Sub-Stage `3C`** (`bff/models.py`, `bff/controller.py`, wiring `APP_TYPE=bff` in `core/app_registry.py`, `core/middleware.py`, and `main.py`, plus controller tests).

**Entry 03** · `2026-12-14 16:35`

> [!quote] Prompt
> `continue` (Execute Sub-Stage `3C` & complete Stage 3).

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
> | `arad:<env>:bff:session:<sid>` | `28800s` (`8h`, sliding via `expire`) | **During login:** `{"pkce": {"code_verifier", "state", "flow", "original_uri", "frontend_origin", "redirect_uri"}}`<br>**After login:** `{"user_id", "user": {"sub", "email", "name", "groups"}, "role", "scopes", "pkce": null}` | Stores UI session profile & PKCE state; browser cookie `bff.sid` only holds the HMAC-signed `sid` (`TimestampSigner`, `HttpOnly`, `SameSite=Lax`, **zero tokens**) |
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
