---
title: Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF
stage_number: 4
sub_stages_completed:
  - 4A
  - 4B
  - 4C
sub_stages_remaining: []
branch: dev-vishal
rework_items:
  - B2 (Part 2)
  - B12
status: done
date: 2026-12-15
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - stage-4
  - b2
  - b12
  - jwt
  - scopes
  - csrf
---

# Stage 04 — API Pod JWT Verification, Scopes (`Gate 1`) & CSRF (`B2` Part 2 + `B12`)

> [!info] Stage Snapshot
> - **Master Map:** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]] · **Previous:** [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]] (`done`)
> - **Branch:** `dev-vishal`
> - **Progress:** **Sub-Stages `4A`, `4B`, `4C` Done** · **Next:** [[Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync]] (`B3`, `B4`, `B9`)

> [!summary]- Previous Stage Recap — Stage 03: BFF Pod, Redis Session & Okta PKCE (`done`)
> Stage 03 separated browser authentication and token storage out of the API pod into a dedicated **`APP_TYPE=bff`** service backed by Redis, keeping OAuth tokens 100% invisible to browser JavaScript (`552 passed, 6 skipped`, Ruff clean across `96` files):
>
> | Layer Built in `Stage 03` | Key Modules | Why It Matters Going Into `Stage 04` |
> |---|---|---|
> | **Redis Cache & Keys** | `services/cache/{client,keys}.py`, `bff/redis_client.py` | Shared async Redis pool + `NoopAsyncClient` (`nx=True -> False`) and validated `{env}:{svc}:...` keys |
> | **Signed BFF Session** | `bff/session.py` (`BFFSessionMiddleware`) | Stores only signed `bff.sid` (`HttpOnly`, `SameSite=Lax`, `Secure` outside local) in browser cookies |
> | **Okta PKCE & Refresh Lock** | `bff/service.py` | `S256` PKCE, `sanitize_return_to`, role-tiered scopes, `SET NX EX 10` single-flight refresh + Lua unlock |
> | **BFF Routes & Proxy** | `bff/{models,controller}.py`, `main.py` | `/health`, `/auth/*` (+ silent `prompt=none` scope top-up), dev-gated `dev-login`, `/v1/*` proxy injecting `Bearer` JWT |
>
> ```mermaid
> flowchart LR
>     SP["Browser SPA"] -->|"bff.sid cookie only"| BFF["APP_TYPE=bff<br/>PKCE · Redis · /v1/* proxy"]
>     BFF -->|"Authorization: Bearer JWT"| API["APP_TYPE=api (Stage 4)<br/>JWTValidator -> require_scope"]
> ```

---

## Part I — Stage Architecture, Notes & Verification

### Sub-Stage `4A` — In-Process RS256 JWT Validation & `FGAAuthMiddleware` (`done`)

Built in-process Okta RS256 JWKS verification and wired `FGAAuthMiddleware` into `APP_TYPE=api` so the API pod validates `Bearer` tokens emitted by either the BFF (`webflow`) or M2M clients (`m2m`) in ~1–3 ms without calling Okta per request:

```text
api/
├── services/auth/
│   ├── jwt_validator.py              # PyJWKClient (1h JWKS cache via asyncio.to_thread), RS256 only, aud/iss/exp check, uid->webflow vs m2m
│   ├── fga_auth_middleware.py        # Health & OPTIONS bypass, local-only DISABLE_AUTH, 401 RFC 9457, 503 + Retry-After: 1, sets user_access
│   └── deps.py                       # current_user() reads request.state.user_access first (falls back to dev session until 4C cutover)
├── core/middleware.py                # Attaches FGAAuthMiddleware innermost on APP_TYPE=api when OKTA_JWKS_URI is configured
└── tests/shared/
    └── test_jwt_validator.py         # RS256 ephemeral RSA key tests: webflow/m2m flow, expired/wrong-aud 401, missing sub 401, 503 Retry-After
```

#### `4A` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **API Auth Mechanism** <span class="src-ref" title="api/services/auth/jwt_validator.py :: JWTValidator.validate() & fga_auth_middleware.py :: FGAAuthMiddleware">&lt;/&gt;</span> | Stateful `arad_session` cookie read directly on every API route (`deps.py`) | Stateless `FGAAuthMiddleware` + `JWTValidator` verifying Okta `RS256` JWKS in-process | `services/auth/{jwt_validator,fga_auth_middleware}.py` verifying `RS256` JWKS (`asyncio.to_thread`, `1h` cache) | Enables stateless `api` pods (`D10`), supports M2M tokens (`B10` MCP), and keeps `dev` tests green until `4C` |
| **Flow Detection** <span class="src-ref" title="api/services/auth/jwt_validator.py :: _detect_flow()">&lt;/&gt;</span> | Human cookie sessions only (no M2M principal distinction) | `uid is not None` → `"webflow"`, else `"m2m"` | `_detect_flow()` sets `is_platform_app = (flow == "m2m")` and `is_platform_admin` (`ARAD-Platform-Admin`) | Prepares cleanly for `require_scope` (`4B`) and OpenFGA principal routing (`Stage 5`) |
| **Upstream Errors** <span class="src-ref" title="api/services/auth/fga_auth_middleware.py :: _problem() · 401 vs 503 Retry-After: 1">&lt;/&gt;</span> | HTTP `401` only (`detail="Not authenticated"`) | `401` on bad/missing JWT; `503 + Retry-After: 1` when JWKS/FGA unreachable | RFC 9457 `application/problem+json` `401` (with `correlation_id`) + `503 Retry-After: 1` on `JWKSUnavailableError` / `FGAUnavailableError` | Prevents transient Okta/FGA hiccups from looking like logged-out `401`s to callers |

#### `4A` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`100 files already formatted`**.
- **Stage 4A + Stage 3 + Core Tests (`api/`):** `uv run pytest tests/shared/ tests/bff/ tests/test_core.py -v` → **`19 passed in 3.51s`**.

---

### Sub-Stage `4B` — Gate 1 Scopes (`require_scope`) Across All 5 `/v1/*` Domains (`done`)

Implemented `services/auth/scope_validator.py` with ARAD's canonical **16-scope catalog** (`CORE_SCOPE_CATALOG`), attached `Depends(require_scope([...]))` to all **34 domain routes** across `inventory`, `scanning`, `governance`, `cost`, and `portfolio`, and updated `core/openapi.py` (`iter_route_contexts`) so every operation exports `x-required-scopes`:

```text
api/
├── pyproject.toml                        # Added services.auth.scope_validator.require_scope to ruff extend-immutable-calls
├── services/auth/scope_validator.py      # CORE_SCOPE_CATALOG (16 scopes), require_scope(), validate_write_is_{machine,human}_only()
├── core/openapi.py                       # Fixed iter_route_contexts(app.routes) traversal so included routers emit x-required-scopes
├── api/{inventory,scanning,governance,cost,portfolio}/controller.py
│                                         # Attached Depends(require_scope([...])) to all 34 /v1/* routes
└── tests/
    ├── openapi.snapshot.json             # Regenerated with x-required-scopes on all 34 /v1/* operations
    └── shared/test_scope_validator.py    # 3 tests: 401/403 enforcement, M2M non-bypass, unknown scope rejection, 100% /v1 coverage
```

#### `4B` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **Gate 1 Scopes** <span class="src-ref" title="api/services/auth/scope_validator.py :: CORE_SCOPE_CATALOG, require_scope(), validate_write_is_*()">&lt;/&gt;</span> | Role checks only (`require_role(Role.*)`); zero OAuth `scp` checks | `require_scope` checking JWT `scp` claim + `.required_scopes` metadata + M2M strictness | `services/auth/scope_validator.py` (`16` `<domain>:<action>` scopes, M2M never gets admin bypass) | Enables least-privilege Okta tokens for `B10` MCP & workers without 41-scope JWT bloat |
| **OpenAPI & Anti-Drift** <span class="src-ref" title="api/core/openapi.py :: iter_route_contexts() & tests/shared/test_scope_validator.py">&lt;/&gt;</span> | No `x-required-scopes` metadata; manual docs only | `core/openapi.py` reads `.required_scopes` (though HOV suffered Terraform-vs-Python scope drift) | `core/openapi.py` (`iter_route_contexts`) + `test_scope_validator.py` asserting 100% `/v1/*` coverage against `CORE_SCOPE_CATALOG` | Guarantees zero undocumented or unguarded `/v1/*` routes and exports exact scopes for docs/codegen |

#### `4B` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`102 files already formatted`**.
- **Contract Snapshot (`tests/test_contract.py`):** **`38 passed, 6 skipped`** (`openapi.snapshot.json` updated with `x-required-scopes`).
- **Stage 4A–4B + BFF + Core + Contract Tests (`api/`):** **`60 passed, 6 skipped in 4.29s`**.

---

### Sub-Stage `4C` — `B12` BFF CSRF Protection, Middleware Ordering & RSA JWT Test Cutover (`done`)

Implemented `B12` custom-header CSRF enforcement on all state-changing `APP_TYPE=bff` requests, fixed Starlette middleware registration order in `core/middleware.py` so `RequestTrackingMiddleware` populates `request.state.correlation_id` before `BFFCSRFMiddleware` / `BFFSessionMiddleware` / `FGAAuthMiddleware` execute, and cut over `tests/conftest.py`, `tests/test_contract.py`, and all domain test suites (`cost`, `portfolio`, `promotion_routes`, `registry`, `scanning`, `tiering`) to in-process ephemeral `RS256` JWTs verified by `FGAAuthMiddleware`:

```text
api/
├── bff/csrf.py                           # BFFCSRFMiddleware: requires X-CSRF-Token or X-Requested-With on POST/PUT/PATCH/DELETE -> 403 RFC 9457
├── core/middleware.py                    # Fixed reverse-stack ordering: BFFSession/BFFCSRF/FGAAuth innermost inside RequestTrackingMiddleware
├── services/auth/fga_auth_middleware.py  # Bypass temporary /api/auth/* compat endpoints alongside health & OPTIONS
└── tests/
    ├── conftest.py                       # Session ephemeral RS256 keypair, make_test_jwt(), apply_test_jwt_settings(), login_as(), autouse JWKS mock
    ├── test_contract.py                  # make_app() enables FGAAuthMiddleware; all 34 /v1/* + /api/me return 401 without Bearer JWT
    ├── bff/test_csrf.py                  # 8 tests: 403 RFC 9457 on POST/PUT/PATCH/DELETE, /auth/logout & /auth/dev-login, X-CSRF-Token/X-Requested-With pass, safe methods
    ├── bff/test_controller.py            # Added X-CSRF-Token on mutating logout & dev-login calls
    └── test_{auth,cost,portfolio,promotion_routes,registry,scanning,tiering}.py
                                          # Cut over domain test suites to RS256 Bearer JWTs via apply_test_jwt_settings() & login_as()
```

#### `4C` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **BFF CSRF (`B12`)** <span class="src-ref" title="api/bff/csrf.py :: BFFCSRFMiddleware, _has_csrf_header(), _csrf_forbidden()">&lt;/&gt;</span> | `SameSite=Lax` cookie only; no custom-header check on mutating requests | Custom-header CSRF defense paired with `HttpOnly` session cookie | `BFFCSRFMiddleware` enforces `X-CSRF-Token` (or `X-Requested-With`) on all `POST`/`PUT`/`PATCH`/`DELETE` routes → `403` RFC 9457 with `correlation_id` | Blocks cross-site form/fetch forgery on `/auth/logout` and `/v1/*` proxy; Aneesh's `axios.ts` sends `X-CSRF-Token: 1` |
| **Middleware Ordering** <span class="src-ref" title="api/core/middleware.py :: setup_middlewares()">&lt;/&gt;</span> | `BFFSession` / `FGAAuth` added after `RequestTracking`, running *outside* `correlation_id` setup | `CORS -> ProxyHeaders -> RequestTracking -> RetryAfter -> Auth` | Auth/CSRF middlewares added *first* (innermost) so `RequestTrackingMiddleware` sets `correlation_id` before any `401`/`403` early return | Guarantees every `401`/`403` RFC 9457 body includes `correlation_id` for log tracing |
| **Test Auth (`conftest.py`)** <span class="src-ref" title="api/tests/conftest.py :: make_test_jwt(), apply_test_jwt_settings(), login_as(), _mock_test_jwks">&lt;/&gt;</span> | Cookie-only `/api/auth/dev-login` across `conftest.py` and 6 domain test files | Ephemeral in-process `RS256` keypair + monkeypatched `JWKS` in pytest | `conftest.py` mints signed `RS256` JWTs (`scp` + Okta `groups`) and runs `FGAAuthMiddleware` + `require_scope` across all `566` tests | Every domain & contract test now exercises real `RS256` JWT + Gate 1 scope enforcement with zero network calls |

#### `4C` & Full Stage 4 Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`104 files already formatted`**.
- **Full Backend Suite (`api/`):** `uv run pytest -ra` → **`566 passed, 6 skipped, 1 warning in 73.87s (0:01:13)`** (6 skipped = the 6 explicitly `PUBLIC` routes in `tests/test_contract.py`).

> [!tip] Interactive Live Monitor (`Stage 4` Tab) <span class="src-ref" title="ARAD vault/arad-live-monitor/server.py :: api_401, csrf_403, proxy">&lt;/&gt;</span>
> In `arad-live-monitor` (`http://127.0.0.1:5175`), run the **`Stage 4`** flow (`API 401 (No JWT)` → `CSRF 403 (No Header)` → `Dev Login` → `Proxy /v1/portfolio (200)` → `Logout`) to verify `FGAAuthMiddleware` and `B12` CSRF enforcement live.

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-15 12:28`

> [!quote] Prompt
> Begin **Stage 4 · Sub-Stage `4A`**: implement `services/auth/jwt_validator.py` (`RS256` JWKS validation with 1h cache) and `services/auth/fga_auth_middleware.py` (`401` RFC 9457 / `503 Retry-After`), wire `current_user` and `core/middleware.py`, and add JWT validator tests.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `4A`**: `services/auth/jwt_validator.py` (`PyJWKClient` 1h cache via `asyncio.to_thread`, `RS256` only, `aud`/`iss`/`exp` validation, `uid` `"webflow"` vs `"m2m"` detection), `services/auth/fga_auth_middleware.py` (`401` RFC 9457 + `503 Retry-After: 1` + local-only `DISABLE_AUTH`), updated `services/auth/deps.py` (`current_user` reads `request.state.user_access`) & `core/middleware.py`, and added `tests/shared/test_jwt_validator.py`.
> - Verified `ruff check .` (`0`), `ruff format --check .` (`100 files already formatted`), and `pytest tests/shared/ tests/bff/ tests/test_core.py -v` (**`19 passed in 3.51s`**).
> - Next up: **Sub-Stage `4B`** (`services/auth/scope_validator.py` `require_scope` across all 5 `/v1/*` domains + `test_scope_coverage.py` + `core/openapi.py` `x-required-scopes` verification).

**Entry 02** · `2026-12-15 14:28`

> [!quote] Prompt
> Execute **Sub-Stage `4B`**: implement `services/auth/scope_validator.py` (`CORE_SCOPE_CATALOG` with 16 Okta scopes and `require_scope()`), attach scope guards across all 34 `/v1/*` routes, update `core/openapi.py` `x-required-scopes` generation, and regenerate `openapi.snapshot.json`.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `4B`**: `services/auth/scope_validator.py` (`CORE_SCOPE_CATALOG` with `16` Okta scopes, `require_scope()`, `validate_write_is_machine_only`, `validate_write_is_human_only`), attached `require_scope` to all `34` `/v1/*` routes across `inventory`, `scanning`, `governance`, `cost`, and `portfolio`, updated `pyproject.toml`, and added `tests/shared/test_scope_validator.py`.
> - Fixed `core/openapi.py` to traverse `iter_route_contexts(app.routes)` (FastAPI 0.141+ nests included routers) so `x-required-scopes` renders on all `34` `/v1/*` operations; regenerated `openapi.snapshot.json`.
> - Verified `ruff check .` (`0`), `ruff format --check .` (`102 files already formatted`), and `pytest tests/shared/ tests/bff/ tests/test_core.py tests/test_contract.py -q` (**`60 passed, 6 skipped in 4.29s`**).
> - Next up: **Sub-Stage `4C`** (`B12` BFF CSRF header validation, RSA JWT `conftest.py` cutover, and full `pytest -ra` gate).

**Entry 03** · `2026-12-15 15:58`

> [!quote] Prompt
> Execute **Sub-Stage `4C`** to complete **Stage 4**: implement `BFFCSRFMiddleware` (`bff/csrf.py`) for `B12` custom-header protection, fix middleware ordering in `core/middleware.py`, cut over test fixtures to ephemeral `RS256` JWTs, and run the full `pytest` + Ruff gates.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `4C` (`B12` + RSA JWT Test Cutover)**:
>   - Created `api/bff/csrf.py` (`BFFCSRFMiddleware`) requiring `X-CSRF-Token` (or `X-Requested-With`) on all state-changing BFF requests (`POST`, `PUT`, `PATCH`, `DELETE`), returning RFC 9457 `403 Forbidden` with `correlation_id`.
>   - Fixed middleware stack registration order in `api/core/middleware.py` so `BFFCSRFMiddleware`, `BFFSessionMiddleware`, and `FGAAuthMiddleware` run *inside* `RequestTrackingMiddleware`.
>   - Updated `api/services/auth/fga_auth_middleware.py` to bypass temporary `/api/auth/` compat routes until Stage 5/6 removes `auth_compat.py`.
>   - Cut over `api/tests/conftest.py`, `api/tests/test_contract.py`, and `test_{auth,cost,portfolio,promotion_routes,registry,scanning,tiering}.py` to ephemeral in-process `RS256` JWTs (`make_test_jwt`, `apply_test_jwt_settings`, `login_as`, `_mock_test_jwks`), and added `api/tests/bff/test_csrf.py` (`8` tests).
> - Verified `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), and `uv run pytest -ra` (**`566 passed, 6 skipped in 73.87s`**).
> - Stage 4 (`4A`–`4C`) is now **100% complete**. Next up: **Stage 5** (`B3`, `B4`, `B9` — OpenFGA model, ARAD tuple wiring, and Okta manager sync).

---

## Review

### `A1` — Remove the Groups-Based Platform-Admin Bypass Until Stage 5 (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **A1** (`Remove the groups-based platform-admin bypass until Stage 5`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/services/auth/fga_auth_middleware.py` (`lines 124–136`) derived `is_platform_admin` from `payload.get("groups")` in the access token (always empty with real Okta tokens, where `groups` is ID-token-only).
> - `api/tests/conftest.py :: make_test_jwt()` (`lines 42–64`) and `api/tests/shared/test_jwt_validator.py` (`line 154`) injected `"groups"` into fake access tokens.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `a1_admin_bypass` probe to `arad-live-monitor/server.py` and **`A1: Admin Bypass`** button + **`6. A1 Admin Bypass`** step under Stage 4 in `index.html`.
> - Live probe output before fix: `"fga_middleware_uses_groups_bypass": true`, `"conftest_make_test_jwt_has_groups": true`, `"test_jwt_validator_has_groups": true`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Remove `normalized_groups` / `OKTA_GROUP_TO_ROLE` from `fga_auth_middleware.py` and set `"is_platform_admin": False` until Stage 5 (OpenFGA), letting admins pass Gate 1 on `:admin` scopes alone; remove `"groups"` from fake access tokens in `tests/conftest.py` and `tests/shared/test_jwt_validator.py`.

#### Turn 2 · Approval, Implementation & Verification (`A1`)
> [!quote] Prompt
> Approve **A1** Turn 2: remove groups-based `is_platform_admin` and fake access-token `groups`, verify tests & `arad-live-monitor`, check off `A1` boxes in `B2 Review`, log in `Stage 04`, and commit **A1**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/services/auth/fga_auth_middleware.py` <span class="src-ref" title="api/services/auth/fga_auth_middleware.py :: FGAAuthMiddleware.dispatch()">&lt;/&gt;</span>: removed `OKTA_GROUP_TO_ROLE` / `normalized_groups`; set `"is_platform_admin": False` and `"groups": []` until Stage 5.
>   - `api/tests/conftest.py` & `api/tests/shared/test_jwt_validator.py`: removed `"groups"` from `make_test_jwt()` and fake access token claims, asserting `is_platform_admin is False`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** `A1: Admin Bypass` -> `"fga_middleware_uses_groups_bypass": false`, `"conftest_make_test_jwt_has_groups": false`, `"test_jwt_validator_has_groups": false`, `"fixed": true`, `"verdict": "FIXED: groups-based is_platform_admin removed; admins pass Gate 1 on scopes alone"`.
> - **Vault Records:** Checked off `A1` checkboxes (`- [x]`, keeping Stage 5 OpenFGA item open) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### A1` under `## Review` in `Stage 04`.

### `A2` — API Pod Must Refuse to Start Without Its JWT Settings (`done`; unconditional mount awaits `C3`/`A4`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **A2** (`API pod must refuse to start without its JWT settings`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/core/settings.py :: _check_auth_mode()` (`lines 100–110`) did not require `OKTA_ISSUER`, `OKTA_JWKS_URI`, or `EXPECTED_AUDIENCE` when `APP_TYPE=api` and `env != "local"`, allowing a misconfigured API pod to start without `FGAAuthMiddleware`.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `a2_jwt_guard` probe to `arad-live-monitor/server.py` and **`A2: JWT Guard`** button + **`7. A2 JWT Guard`** step under Stage 4 in `index.html`.
> - Live probe output before fix: `"refuses_non_local_api_without_jwt_settings": false`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Add the startup validator rule in `Settings._check_auth_mode()` requiring `OKTA_ISSUER`, `OKTA_JWKS_URI`, and `EXPECTED_AUDIENCE` for `APP_TYPE=api` when `env != "local"`, and add a test in `tests/test_core.py`. *(Keep unconditional `FGAAuthMiddleware` mount for `auth_compat.py` removal under C3/A4.)*

#### Turn 2 · Approval, Implementation & Verification (`A2`)
> [!quote] Prompt
> Approve **A2** Turn 2: add the non-local API JWT startup guard, add test, verify in `arad-live-monitor`, check off `A2` validator box in `B2 Review`, log in `Stage 04`, and commit **A2**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/core/settings.py` <span class="src-ref" title="api/core/settings.py :: Settings._check_auth_mode()">&lt;/&gt;</span>: added non-local `APP_TYPE == "api"` check requiring `OKTA_ISSUER`, `OKTA_JWKS_URI`, and `EXPECTED_AUDIENCE`.
>   - `api/tests/test_core.py`: added `test_api_requires_jwt_settings_outside_local`; updated non-local `APP_TYPE=api` fixtures in `tests/shared/test_jwt_validator.py` and `tests/test_auth.py`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:5175` and ran `A2: JWT Guard` -> `"refuses_non_local_api_without_jwt_settings": true`, `"validation_error": "Value error, APP_TYPE=api outside local env needs JWT settings: set OKTA_ISSUER, OKTA_JWKS_URI, and EXPECTED_AUDIENCE"`, `"fixed": true`.
> - **Vault Records:** Checked off `A2` validator checkbox (`- [x]`, keeping unconditional mount open for C3/A4) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### A2` under `## Review` in `Stage 04`.

### `A3` — Unreachable JWKS Endpoint Must Give 503, Not 401 (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **A3** (`Unreachable JWKS endpoint must give 503, not 401`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/services/auth/jwt_validator.py` (`lines 88–93`): `PyJWKClientConnectionError` is a subclass of `PyJWTError`, so `except PyJWTError` caught JWKS outages and raised `JWTValidationError` (`401`) instead of `JWKSUnavailableError` (`503`).
> - `api/tests/shared/test_jwt_validator.py` mocked `JWTValidator.validate` directly instead of testing against an unreachable JWKS URL.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `a3_jwks_503` probe to `arad-live-monitor/server.py` and **`A3: JWKS 503`** button + **`8. A3 JWKS 503`** step under Stage 4 in `index.html`.
> - Live probe output before fix: `"exception_raised": "JWTValidationError"`, `"middleware_http_status": 401`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Catch `jwt.PyJWKClientConnectionError` before `PyJWTError` in `JWTValidator.validate()` and raise `JWKSUnavailableError`; update the `503` test to point at an unreachable JWKS URL (`http://127.0.0.1:59999/v1/keys`).

#### Turn 2 · Approval, Implementation & Verification (`A3`)
> [!quote] Prompt
> Approve **A3** Turn 2: catch `PyJWKClientConnectionError` before `PyJWTError`, update test, verify in `arad-live-monitor`, check off `A3` boxes in `B2 Review`, log in `Stage 04`, and commit **A3**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/services/auth/jwt_validator.py` <span class="src-ref" title="api/services/auth/jwt_validator.py :: JWTValidator.validate()">&lt;/&gt;</span>: caught `jwt.PyJWKClientConnectionError` before `PyJWTError` and raised `JWKSUnavailableError`.
>   - `api/tests/shared/test_jwt_validator.py`: replaced direct exception mock with `JWTValidator(jwks_uri="http://127.0.0.1:59999/v1/keys", ...)`.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest tests/shared/ -q` (**`7 passed`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:5175` and ran `A3: JWKS 503` -> `"exception_raised": "JWKSUnavailableError"`, `"middleware_http_status": 503`, `"fixed": true`, `"verdict": "FIXED: unreachable JWKS raises JWKSUnavailableError (503 Retry-After: 1)"`.
> - **Vault Records:** Checked off `A3` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### A3` under `## Review` in `Stage 04`.

### `G1` — Remove the Local-Dev Bridge That Skips Gate 1 (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **G1** (`Remove the local-dev bridge that skips Gate 1`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/services/auth/scope_validator.py` (`lines 55–62`) still had the temporary Stage 4B dev-cookie bridge (`if cfg.auth_mode == "dev" and cfg.env == "local" and request.scope.get("session", {}).get("user"):`), allowing cookie-only local-dev requests to bypass `require_scope()` without a JWT.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `g1_dev_bridge` probe to `arad-live-monitor/server.py` and **`G1: Dev Bridge`** button + **`9. G1 Dev Bridge`** step under Stage 4 in `index.html`.
> - Live probe output before fix: `"dev_cookie_without_jwt_status": 200`, `"detail": "bypassed Gate 1 via session cookie"`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Delete the dev-cookie bridge in `services/auth/scope_validator.py`, mount `FGAAuthMiddleware` in `core/middleware.py` when `cfg.common.OKTA_JWKS_URI or (cfg.env == "local" and cfg.auth_mode == "dev")`, and add a test verifying a dev-cookie request without a JWT returns `401`.

#### Turn 2 · Approval, Implementation & Verification (`G1`)
> [!quote] Prompt
> Approve **G1** Turn 2: remove the dev-cookie Gate 1 bridge, wire local-dev `FGAAuthMiddleware`, add test, verify `G1` & `R9` live in `arad-live-monitor`, check off `G1` boxes in `B2 Review`, log in `Stage 04`, and commit **G1**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/services/auth/scope_validator.py` <span class="src-ref" title="api/services/auth/scope_validator.py :: require_scope()">&lt;/&gt;</span>: deleted temporary Stage 4B dev-cookie bridge and unused `get_settings` import.
>   - `api/core/middleware.py` <span class="src-ref" title="api/core/middleware.py :: setup_middlewares()">&lt;/&gt;</span>: mounted `FGAAuthMiddleware` when `cfg.common.OKTA_JWKS_URI or (cfg.env == "local" and cfg.auth_mode == "dev")`.
>   - `api/tests/shared/test_scope_validator.py`: added `test_dev_cookie_without_jwt_gets_401`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8000` & `:5175` and verified:
>   - `G1: Dev Bridge` -> `"dev_cookie_without_jwt_status": 401`, `"detail": "Missing authentication context"`, `"fixed": true`.
>   - `R9: Dev JWT` -> `"proxy_v1_inventory_status": 200`, `"fixed": true` (full `:8001` → `:8000` local dev-JWT path now succeeds!).
> - **Vault Records:** Checked off `G1` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### G1` under `## Review` in `Stage 04`.

### `G2` — `data_owner` Gets Reads Plus `governance:write` Only (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **G2** (`data_owner gets reads plus governance:write only`): inspect `dev-vishal` and `Scopes Plan`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal` & Docs):**
> - `api/bff/service.py :: scopes_for_role()` (`lines 107–108`) gave `Role.data_owner` all 4 write scopes (`*_WRITE_SCOPES`), and `ARAD Control Plane API Inventory & Okta Scopes Plan.md` omitted `data_owner` from `"Granted To (Human Tiers)"`.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `g2_data_owner_scopes` probe to `arad-live-monitor/server.py` and **`G2: data_owner`** button + **`10. G2 data_owner`** step under Stage 4 in `index.html`.
> - Live probe output before fix: `"unexpected_write_scopes": ["arad.cost:write", "arad.inventory:write", "arad.scanning:write"]`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Give `Role.data_owner.value` its own branch returning `[*_LOGIN_SCOPES, *_READ_SCOPES, "arad.governance:write"]`, add `data_owner` to `"Granted To"` in `Scopes Plan`, and test `Role.data_owner` in `tests/bff/test_token_refresh.py`.

#### Turn 2 · Approval, Implementation & Verification (`G2`)
> [!quote] Prompt
> Approve **G2** Turn 2: restrict `data_owner` scopes, update `Scopes Plan` and tests, verify in `arad-live-monitor`, check off `G2` boxes in `B2 Review`, log in `Stage 04`, and commit **G2**.

> [!abstract]- Response (Full Details)
> - **Code & Doc Changes:**
>   - `api/bff/service.py` <span class="src-ref" title="api/bff/service.py :: scopes_for_role()">&lt;/&gt;</span>: `Role.data_owner.value` returns `[*_LOGIN_SCOPES, *_READ_SCOPES, "arad.governance:write"]`.
>   - `api/tests/bff/test_token_refresh.py`: expanded `test_role_tiered_scopes` for `Role.data_owner`.
>   - `ARAD Control Plane API Inventory & Okta Scopes Plan.md`: added `data_owner` to `"Granted To (Human Tiers)"` and Section 4.1.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest tests/bff/ -q` (**`31 passed`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` & `:5175` and ran `G2: data_owner` -> `"unexpected_write_scopes": []`, `"fixed": true`, `"verdict": "FIXED: data_owner gets reads + arad.notifications:write + arad.governance:write only"`.
> - **Vault Records:** Checked off `G2` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### G2` under `## Review` in `Stage 04`.

### `G3` — Governance Routes Use Governance Scopes; Fix Doc Paths (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **G3** (`Governance routes use governance scopes; fix doc paths`): inspect `dev-vishal` and `Scopes Plan`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal` & Docs):**
> - `api/api/governance/controller.py` (`lines 105, 132`): `GET /v1/governance/apps/{app_id}/tier` checked `arad.inventory:read` and `POST /v1/governance/admin/retier` checked `arad.inventory:admin`. `portfolio/controller.py` (`line 194`) `GET /v1/portfolio/admin/ping` checked `arad.inventory:admin`.
> - `ARAD Control Plane API Inventory & Okta Scopes Plan.md` (rows 12, 15, 16) still listed `/v1/inventory/...` target paths.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `g3_governance_scopes` probe to `arad-live-monitor/server.py` and **`G3: Gov Scopes`** button + **`11. G3 Gov Scopes`** step under Stage 4 in `index.html`.
> - Live probe output before fix: `"tier_x_required_scopes": ["arad.inventory:read"]`, `"retier_x_required_scopes": ["arad.inventory:admin"]`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Update `tier` to `arad.governance:read` and `retier` to `arad.governance:admin` (keep `ping` on `arad.inventory:admin`), refresh `openapi.snapshot.json`, and fix rows 12, 15, and 16 in `Scopes Plan`.

#### Turn 2 · Approval, Implementation & Verification (`G3`)
> [!quote] Prompt
> Approve **G3** Turn 2: update governance scopes, refresh OpenAPI snapshot, fix `Scopes Plan` rows 12/15/16, verify in `arad-live-monitor`, check off `G3` boxes in `B2 Review`, log in `Stage 04`, and commit **G3**.

> [!abstract]- Response (Full Details)
> - **Code & Doc Changes:**
>   - `api/api/governance/controller.py` <span class="src-ref" title="api/api/governance/controller.py :: tier(), retier()">&lt;/&gt;</span>: updated `tier` to `arad.governance:read` and `retier` to `arad.governance:admin`.
>   - `api/tests/openapi.snapshot.json`: refreshed via `UPDATE_SNAPSHOT=1 uv run pytest tests/test_contract.py`.
>   - `ARAD Control Plane API Inventory & Okta Scopes Plan.md`: fixed rows 12, 15, and 16 target paths and scopes.
> - **Quality Gates:** `uv run ruff check .` (**`All checks passed!`**), `uv run ruff format --check .` (**`104 files already formatted`**), `uv run pytest tests/shared/ tests/test_contract.py -q` (**`46 passed, 6 skipped`**).
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8000` & `:5175` and ran `G3: Gov Scopes` -> `"tier_x_required_scopes": ["arad.governance:read"]`, `"retier_x_required_scopes": ["arad.governance:admin"]`, `"ping_x_required_scopes": ["arad.inventory:admin"]`, `"fixed": true`.
> - **Vault Records:** Checked off `G3` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### G3` under `## Review` in `Stage 04`.

### `X2` — Trust `localhost` CORS Origins Only When `ENV=local` (`done`)

#### Turn 1 · Analysis, Live Monitor Probe & Recommended Solution
> [!quote] Prompt
> Continue to **X2** (`Trust localhost CORS origins only when ENV=local`): inspect `dev-vishal`, add a live monitor check, and propose the single best solution per `B2 Review`.

> [!abstract]- Response (Full Details)
> **1. Problem Analysis (`dev-vishal`):**
> - `api/core/middleware.py :: _cors_origins()` (`lines 51–60`) unconditionally included all 4 `localhost`/`127.0.0.1` entries even when `ENV=prod` and omitted `EXTRA_ALLOWED_ORIGINS`.
>
> **2. How to Verify Live in `arad-live-monitor` (`http://127.0.0.1:5175`):**
> - Added `x2_cors_origins` probe to `arad-live-monitor/server.py` and **`X2: Prod CORS`** button + **`12. X2 Prod CORS`** step under Stage 4 in `index.html`.
> - Live probe output before fix for `ENV=prod`: `"leaked_localhost_origins_in_prod": ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"]`, `"fixed": false`.
>
> **3. Single Best Recommended Solution (per `B2 Review`):**
> - Restrict `localhost`/`127.0.0.1` entries in `_cors_origins()` to `settings_obj.env == "local"` and include `web_base_url` + `get_bff_settings().EXTRA_ALLOWED_ORIGINS`; add a preflight test in `tests/test_core.py`.

#### Turn 2 · Approval, Implementation & Verification (`X2`)
> [!quote] Prompt
> Approve **X2** Turn 2: restrict `localhost` CORS origins to `ENV=local`, add preflight test, verify in `arad-live-monitor`, check off `X2` boxes in `B2 Review`, log in `Stage 04`, and commit **X2**.

> [!abstract]- Response (Full Details)
> - **Code & Test Changes (`dev-vishal`):**
>   - `api/core/middleware.py` <span class="src-ref" title="api/core/middleware.py :: _cors_origins()">&lt;/&gt;</span>: added `localhost`/`127.0.0.1` entries only when `settings_obj.env == "local"`, and included `web_base_url` + `get_bff_settings().EXTRA_ALLOWED_ORIGINS`.
>   - `api/tests/test_core.py`: added `test_cors_origins_trusts_localhost_only_in_local_env`.
> - **Live Monitor Verification (`http://127.0.0.1:5175`):** Restarted `:8001` & `:5175` and ran `X2: Prod CORS` -> `"prod_cors_origins": ["https://arad.verisk.com"]`, `"leaked_localhost_origins_in_prod": []`, `"fixed": true`, `"verdict": "FIXED: ENV=prod trusts web_base_url + EXTRA_ALLOWED_ORIGINS only (no localhost)"`.
> - **Vault Records:** Checked off `X2` checkboxes (`- [x]`) + appended `**Completed (2026-12-17):**` in `B2 Review - Decisions for Vishal (Stages 3–4).md`, and logged `### X2` under `## Review` in `Stage 04`.
