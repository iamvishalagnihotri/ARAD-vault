---
title: Stage 01 - Core Infrastructure & APP_TYPE
stage_number: 1
sub_stages_completed:
  - 1A
  - 1B
  - 1C
  - 1D
sub_stages_remaining: []
branch: feat/b1-backend-restructure
rework_items:
  - B1 (Part 1)
  - D10
  - D12
status: done
date: 2026-12-09
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - stage-1
  - b1
  - core
---

# Stage 01 — Core Infrastructure & `APP_TYPE` (`B1` Part 1)

> [!info] Stage Snapshot
> - **Master Map:** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]] · **Previous:** [[Stage 00 - Pre-Flight & B1 Freeze Lock]] (`done`)
> - **Branch:** `feat/b1-backend-restructure` (branched off `dev` `b9bd151`)
> - **Progress:** **Stage 1 Done (`1A`, `1B`, `1C`, `1D`)** · **Next:** **Stage 2** (`2A`–`2D` Domain Migration & `/v1/*` OpenAPI Lock)

> [!summary]- Previous Stage Recap — Stage 00: Pre-Flight & `B1` Freeze Lock (`done`)
> Before touching any code, Stage 00 established a clean, measurable safety net across both backend and frontend so every refactor in `B1` could be verified against an exact baseline:
>
> | Pillar | What Was Locked In |
> |---|---|
> | **Repo & Hygiene** | Added `lab/scores/vishal.md` to `.gitignore` and verified `api/.venv` + Ruff + Alembic head (`c90c9cb37b2a`) |
> | **Baseline Tests** | Confirmed **`536 passed, 6 skipped`** across all existing unit, contract, and integration suites |
> | **Route & Ref Audit** | Mapped all **`41` `/api/*` OpenAPI endpoints**, **`167` test references**, and **`57` web/Playwright references** (`vite.config.ts`, `playwright.config.ts`, `web/src/*`) |
>
> ```mermaid
> flowchart LR
>     B["Clean Baseline<br/>536 passed · Ruff 0 · 1 Alembic head"] --> A["Route & Ref Audit<br/>41 endpoints · 167 tests · 57 web refs"] --> R["Ready for Stage 1<br/>core/ + APP_TYPE"]
> ```

---

## Part I — Stage Architecture, Notes & Verification

### Final Stage 1 Skeleton & File Tree (`api/`)

```text
api/
├── pyproject.toml              # Hatchling build config packaging core, bff, api, services + HOV deps (openfga-sdk, redis, pyjwt, otel)
├── main.py                     # APP_TYPE-aware create_app() entrypoint preserving test DI, lazy ASGI app, and Stage 2 route auto-switch
├── core/                       # Shared platform kernel (mirrors hov-apis/src/backend/core/)
│   ├── __init__.py             # Marks core/ as a Python package
│   ├── settings.py             # CommonSettings (Okta/OpenFGA/OTel/proxy CIDRs), RedisSettings, and Settings(APP_TYPE="api"|"bff", _env_file=None)
│   ├── db.py                   # SQLAlchemy DeclarativeBase, make_engine(), and get_db() session dependency
│   ├── models.py               # Canonical 9 StrEnums, 12 ORM tables, and append-only AuditLog SQLAlchemy event listeners
│   ├── app_registry.py         # AppConfig & APP_CONFIGS registry mapping "api" (/v1/health + 5 domain routers) and "bff" (/health)
│   ├── router.py               # register_routes(app, app_type) dynamically importing health + domain routers from APP_CONFIGS
│   ├── errors.py               # Domain HTTP exceptions + universal RFC 9457 application/problem+json handlers with correlation_id
│   ├── list_helpers.py         # Shared ListParams, PaginatedResponse[T], and paginate_query() SQLAlchemy pagination helper
│   ├── middleware.py           # CORS, ProxyHeaders (TRUSTED_PROXY_CIDRS), RequestTracking (x-correlation-id/x-request-id), RetryAfter stripping
│   ├── app_logging.py          # UTC JSONFormatter, HealthCheckFilter, and CredentialRedactionFilter (scrubs tokens, JWTs, DB passwords)
│   ├── telemetry.py            # Idempotent OTel TracerProvider/MeterProvider setup + query-credential span redaction hook
│   └── openapi.py              # OpenAPI enrichment injecting BearerAuth JWT scheme, tag descriptions, and x-required-scopes
├── bff/
│   └── __init__.py             # Placeholder package for Stage 3–4 BFF (Okta PKCE, Redis session store, CSRF, /v1/* proxy)
├── api/
│   └── __init__.py             # Placeholder package for Stage 2 control-plane domain routers under /v1/*
├── services/
│   └── __init__.py             # Placeholder package for Stage 2 domain services, scanners, and Stage 5 OpenFGA client
├── migrations/
│   └── env.py                  # Alembic migration environment updated to import Base/models from core.db & core.models
├── app/                        # Temporary Stage 1–2 compatibility shims keeping 536 existing /api/* tests green until Stage 2 cutover
│   ├── config.py               # Re-exports Settings/get_settings from core.settings
│   ├── db.py                   # Re-exports Base/make_engine/get_db from core.db
│   └── models/tables.py        # Re-exports all enums and ORM tables from core.models
└── tests/
    └── test_core.py            # 6 unit/integration tests verifying settings, registry, RFC 9457, pagination, redaction, and create_app()
```

### 1. Plain-English Overview (Sub-Stage `1A`)

**Sub-Stage `1A`** lays down the shared foundation (`pyproject.toml`, `core/settings.py`, `core/db.py`, `core/models.py`) so ARAD matches HOV's `core/` layout without breaking any existing routes or tests while we migrate incrementally:
1. **Packages & Dependencies (`pyproject.toml`):** Switched to `hatchling` wheel packaging for `core`, `bff`, `api`, and `services`, adding HOV's core dependencies (`openfga-sdk`, `redis`, `pyjwt[crypto]`, `opentelemetry-*`) while keeping ARAD's PostgreSQL/SQLAlchemy/Alembic stack intact.
2. **Modular Settings (`core/settings.py`):** Introduced HOV's grouped settings (`CommonSettings`, `RedisSettings`, `Settings` with `APP_TYPE: Literal["api", "bff"] = "api"` and strict `TRUSTED_PROXY_CIDRS` validation rejecting `'*'`), while keeping `_env_file=None` and existing ARAD field names working seamlessly for tests.
3. **Canonical DB & ORM Relocation (`core/db.py`, `core/models.py`, `migrations/env.py`):** Moved SQLAlchemy `Base`, `make_engine`, `get_db`, all 12 ORM tables, 9 `StrEnum`s, and the append-only `AuditLog` event listeners into `core/`, pointed Alembic `migrations/env.py` to `core.*`, and left thin temporary re-exports in `app/` (`db.py`, `config.py`, `models/tables.py`) until Stage 2 deletes `app/`.

```mermaid
flowchart LR
    ENV["Env / .env / Test DI (_env_file=None)"] --> SET["core/settings.py<br/>APP_TYPE · CommonSettings · RedisSettings"]
    SET --> DB["core/db.py<br/>Base · make_engine · get_db"]
    DB --> MOD["core/models.py<br/>12 ORM Tables · 9 Enums · AuditLog hooks"]
    MOD --> MIG["migrations/env.py (Alembic)"]
    SET -.->|"temp shim (removed in 2D)"| APP_SHIM["app/{config,db,models}.py -> 536 tests green"]
```

---

### 2. Detailed Engineering Notes & Changes (`1A`)

| File Changed / Created                                                                                     | Action          | Key Details & Why                                                                                                                                                                                                                                                                                                                                                 |
| ---------------------------------------------------------------------------------------------------------- | --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`api/pyproject.toml`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/pyproject.toml)       | Modified        | Added `hatchling` build backend (`packages = ["core", "bff", "api", "services"]`), `openfga-sdk>=0.9.0`, `redis>=5.0`, `pyjwt[crypto]>=2.10.0`, and `opentelemetry-*`; preserved `pythonpath = ["."]` and Ruff `line-length = 100`.                                                                                                                               |
| [`api/core/settings.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/settings.py)   | Created         | Grouped `CommonSettings` (`OKTA_ISSUER`, `OKTA_JWKS_URI`, `EXPECTED_AUDIENCE`, `TRUSTED_PROXY_CIDRS` rejecting `'*'`, `OPENFGA_*`, `OTEL_*`, `DISABLE_AUTH`) + `RedisSettings` + `Settings` (`APP_TYPE = "api"`). Marks legacy Cognito fields explicitly as temporary Stage 1–2 (`B1`) fallbacks removed in Stage 3–4 (`B2`), and keeps `_env_file=None` working. |
| [`api/core/db.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/db.py)               | Created         | Canonical `Base`, `make_engine` (SQLite `StaticPool` for `:memory:` tests, standard engine for Postgres), and `get_db`.                                                                                                                                                                                                                                           |
| [`api/core/models.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/models.py)       | Created         | Canonical home for all 9 `StrEnum`s, 12 ORM tables (`User`, `Application`, `Scan`, `Dependency`, `Finding`, `FindingException`, `PromotionRequest`, `Approval`, `CostDaily`, `CostAnomaly`, `Notification`, `AuditLog`), and append-only `before_update`/`before_delete` hooks.                                                                                   |
| [`api/migrations/env.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/migrations/env.py) | Modified        | Switched imports from `app.*` to `core.models`, `core.db.Base`, and `core.settings.get_settings`.                                                                                                                                                                                                                                                                 |
| `api/{core,bff,api,services}/__init__.py`                                                                  | Created         | Empty package initializers so `hatchling` builds editable wheel cleanly during `uv sync`.                                                                                                                                                                                                                                                                         |
| `api/app/{config,db,models/tables,models/__init__}.py`                                                     | Temporary Shims | Thin re-exports from `core.*` so existing routes/tests stay 100% green through Sub-Stages `1A`–`1D` until Stage `2D` removes `app/`.                                                                                                                                                                                                                              |

#### `1A` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference State | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **Package Layout** <span class="src-ref" title="api/pyproject.toml :: [tool.hatch.build.targets.wheel]">&lt;/&gt;</span> | Flat `app/` folder without wheel build config (`pyproject.toml` listed runtime deps only) | `hatchling` wheel packaging `["core", "bff", "api", "services"]` (`hov-apis/src/backend/pyproject.toml`) | `api/pyproject.toml` using `hatchling` for `["core", "bff", "api", "services"]` + `openfga-sdk`, `redis`, `pyjwt`, `opentelemetry-*` | Clean top-level imports (`core.*`, `bff.*`, `api.*`, `services.*`) ready for multi-stage Docker builds (`P2`) and domain isolation |
| **Configuration** <span class="src-ref" title="api/core/settings.py :: CommonSettings, RedisSettings, Settings">&lt;/&gt;</span> | Single flat `Settings` (`app/config.py`) focused on Cognito + SQLite with no `APP_TYPE` or proxy CIDR guard | Modular `CommonSettings`, `RedisSettings`, `Settings(APP_TYPE=...)` with strict `TRUSTED_PROXY_CIDRS` validation (`core/settings.py`) | `api/core/settings.py` with `CommonSettings` (Okta/OpenFGA/OTel/proxy CIDRs), `RedisSettings`, and `Settings(APP_TYPE="api"\|"bff", _env_file=None)` | One image runs both `api` and `bff` pods (`D10`), rejects unsafe `TRUSTED_PROXY_CIDRS='*'`, and stays offline-testable (`_env_file=None`) |
| **DB & ORM** <span class="src-ref" title="api/core/db.py :: Base, make_engine(), get_db() & core/models.py :: AuditLog hooks">&lt;/&gt;</span> | `app/db.py` & `app/models/tables.py` coupled under `app/`, Alembic importing `app.*` | HOV uses DynamoDB (`schemas/dynamodb/`), whereas ARAD keeps Postgres + SQLAlchemy + Alembic (`D9`) | `api/core/db.py` + `api/core/models.py` (12 Postgres/SQLAlchemy tables, 9 enums, `AuditLog` hooks) + Alembic `migrations/env.py` | Standardizes shared DB infrastructure under `core/` while preserving Postgres ACID transactions & all 12 ORM tables |

---

### 3. Verification Commands & Observed Outputs (`1A`)

| Check | Command (`api/`) | Status | Exact Output |
|---|---|---|---|
| **Package Lock & Sync** | `uv sync` | Pass (`0`) | Resolved `84` packages, built `api==0.1.0`, installed `29` packages (`openfga-sdk==0.11.0`, `redis==8.2.0`, `opentelemetry-*`) |
| **Alembic Head** | `uv run alembic heads` | Pass (`0`) | `c90c9cb37b2a (head)` |
| **Pytest Suite** | `uv run pytest -q` | Pass (`0`) | **`536 passed, 6 skipped, 1 warning in 54.67s`** |
| **Ruff Lint & Format** | `uv run ruff check .` & `ruff format --check .` | Pass (`0`) | Verified after fixing 1 `E501` docstring line in `core/settings.py` |

---

### 4. Sub-Stage `1B` — App Registry, Dynamic Router, Universal RFC 9457 Errors & List Helpers

#### `1B` Files Created
| File | Action | Purpose & Key Implementation Details |
|---|---|---|
| [`api/core/app_registry.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/app_registry.py) | Created | `AppConfig`, `APP_CONFIGS` (`"api"` → `/v1/health` aggregator across 5 domain routers; `"bff"` → `/health`), `get_app_config`, `import_routers`. |
| [`api/core/router.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/router.py) | Created | `register_routes(app, app_type=...)` dynamically importing and mounting health + domain routers cleanly. |
| [`api/core/errors.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/errors.py) | Created | `BadRequestError`, `ForbiddenError`, `ResourceNotFoundError`, `ResourceConflictError`, `PreconditionFailedError`, `ValidationError`, `ServiceError` + universal RFC 9457 `application/problem+json` handlers (`_truncated_input` at 200 chars, Python 3.11+ `ExceptionGroup` unwrapping, Pydantic error value scrubbing, `correlation_id` attachment). |
| [`api/core/list_helpers.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/core/list_helpers.py) | Created | `ListParams`, PEP 695 `PaginatedResponse[T]`, and SQLAlchemy `paginate_query(query, limit, offset)`. |

#### `1B` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference State | After (New ARAD) | Why This Benefits ARAD |
|---|---|---|---|---|
| **App Routing Boot** <span class="src-ref" title="api/core/app_registry.py :: APP_CONFIGS, get_app_config() & core/router.py :: register_routes()">&lt;/&gt;</span> | Hardcoded `app.include_router(...)` calls inside `app/main.py` for one monolith | `core/app_registry.py` + `core/router.py` dynamically loading routers by `APP_TYPE` (`APP_CONFIGS`) | `api/core/app_registry.py` (`"api"` -> `/v1/health` + 5 routers; `"bff"` -> `/health`) + `api/core/router.py` | One container image cleanly runs `api` (aggregator) and `bff` pods (`D10`), and lets any domain split into its own pod later via K8s env only |
| **Error Format** <span class="src-ref" title="api/core/errors.py :: register_exception_handlers(), ResourceNotFoundError, _truncated_input()">&lt;/&gt;</span> | FastAPI default `{"detail": "..."}` with no uniform exception hierarchy or `correlation_id` | `core/exceptions.py` emitting RFC 9457 `application/problem+json` (gated via `_PROBLEM_JSON_PREFIXES` for legacy migration) | `api/core/errors.py` emitting universal RFC 9457 `application/problem+json` everywhere (with `correlation_id` + 200-char input scrubbing) | ARAD gets **universal RFC 9457** across all `/v1/*` routes from day one (no legacy prefix bridge) and stays compatible with `web/src/api.ts`'s `body.detail` reader |
| **List & Pagination** <span class="src-ref" title="api/core/list_helpers.py :: ListParams, PaginatedResponse[T], paginate_query()">&lt;/&gt;</span> | Ad-hoc per-route SQLAlchemy `.all()` calls | `core/resource_router.py` (`1,342` lines) + `list_query.py` workaround for DynamoDB | `api/core/list_helpers.py` (`ListParams`, `PaginatedResponse[T]`, `paginate_query`) | ARAD skips 1,300+ lines of NoSQL workarounds and uses a clean 25-line SQL helper backed by Postgres |

#### `1B` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`71 files already formatted`**.
- **RFC 9457 & Registry Smoke Check:** `get_app_config("api").health_endpoint == "/v1/health"`, `get_app_config("bff").health_endpoint == "/health"`, unknown `APP_TYPE` raises `ValueError`, `ResourceNotFoundError` returns `404` `application/problem+json` (`{'type': 'about:blank', 'title': 'Not Found', 'status': 404, 'instance': '/boom', 'detail': 'App not found'}`).
- **Smoke Tests:** `uv run pytest tests/test_health.py tests/test_auth.py -q` → **`22 passed in 0.34s`**.

---

### Sub-Stage `1C` — Middleware, JSON Logging, Telemetry & OpenAPI (`done`)

Implemented HOV-aligned cross-cutting observability, request correlation, credential-safe logging, and OpenAPI enrichment in `api/core/`:

| File | Purpose | ARAD-Specific Adaptation vs HOV |
|---|---|---|
| `core/middleware.py` | `RequestTrackingMiddleware`, `RetryAfterHeaderMiddleware`, `add_proxy_headers_middleware`, `setup_middlewares` | Orders `CORS -> ProxyHeaders (TRUSTED_PROXY_CIDRS) -> RequestTracking (x-correlation-id / x-request-id) -> RetryAfter`; splits `api` vs `bff` CORS cleanly without importing future `FGAAuthMiddleware` / `BFFSessionMiddleware` yet; skips `slowapi` until rate-limiting is added |
| `core/app_logging.py` | `JSONFormatter`, `HealthCheckFilter`, `CredentialRedactionFilter`, `redact_query_credentials`, `redact_error_detail`, `configure_logging` | Structured UTC JSON logs; scrubs query credentials (`token=`, `code=`), `Authorization`/`Cookie` headers, `postgresql://user:pass@` URLs, and `eyJ...` JWTs from both messages and tracebacks; drops HOV's SES `CriticalEmailHandler` |
| `core/telemetry.py` | `setup_telemetry`, `redact_request_url_hook` | Configures OTel `TracerProvider` + `MeterProvider` (`console` / `otlp` / `none`), sets `service.name = f"arad-{APP_TYPE}-api"`, scrubs query credentials on HTTP spans, excludes health endpoints, and stays idempotent across `pytest` `create_app()` calls |
| `core/openapi.py` | `install_openapi` | Adds `BearerAuth` (`HTTPBearer` JWT) on `api` operations (`security: []` on `/health` and `bff`), maps `TAG_DESCRIPTIONS`, and exports `x-required-scopes` from `require_scope` dependencies |

#### `1C` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Change Is Beneficial |
|---|---|---|---|---|
| **Middleware & Proxy Trust** <span class="src-ref" title="api/core/middleware.py :: setup_middlewares(), RequestTrackingMiddleware, add_proxy_headers_middleware()">&lt;/&gt;</span> | Single `CORSMiddleware` + `SessionMiddleware` directly inside `app/main.py` | `core/middleware.py` with `ProxyHeadersMiddleware`, `RequestTrackingMiddleware`, `RetryAfterHeaderMiddleware`, and `APP_TYPE`-based stacks | `api/core/middleware.py` ordering `CORS -> ProxyHeaders (TRUSTED_PROXY_CIDRS) -> RequestTracking -> RetryAfter`, split by `api` vs `bff` | Every response carries `x-correlation-id` and `x-request-id` for tracing across `bff -> api -> OpenFGA`, and `ProxyHeadersMiddleware` resolves client IPs only from `TRUSTED_PROXY_CIDRS` |
| **Logging & Secret Safety** <span class="src-ref" title="api/core/app_logging.py :: JSONFormatter, CredentialRedactionFilter, redact_error_detail()">&lt;/&gt;</span> | Basic Python stdlib logging; raw exception tracebacks and query params could hit stdout | `core/app_logging.py` (`JSONFormatter` + `CredentialQueryFilter` + `redact_error_detail`) + SES critical emailer | `api/core/app_logging.py` (`JSONFormatter` + `HealthCheckFilter` + `CredentialRedactionFilter`), dropping SES emailer | Emits machine-parseable JSON logs while stripping OIDC codes, JWTs, DB passwords, and bearer headers — without HOV's SES dependency |
| **Telemetry (OTel)** <span class="src-ref" title="api/core/telemetry.py :: setup_telemetry(), redact_request_url_hook()">&lt;/&gt;</span> | None | `core/telemetry.py` using `OTEL_EXPORTER_OTLP_ENDPOINT` + `redact_request_url_hook` | `api/core/telemetry.py` (`console` / `otlp` / `none` exporters, idempotent per app, health excluded, query redaction hook) | Gives distributed traces & HTTP metrics (`arad-api-api` / `arad-bff-api`), scrubs query tokens on spans, and keeps unit tests fast (`none`) |
| **OpenAPI Spec** <span class="src-ref" title="api/core/openapi.py :: install_openapi(), _route_required_scopes()">&lt;/&gt;</span> | Default FastAPI schema with no `BearerAuth` scheme or scope metadata | `core/openapi.py` wrapping `app.openapi` with `BearerAuth` + `x-required-scopes` | `api/core/openapi.py` adding `BearerAuth` (`HTTPBearer`), `TAG_DESCRIPTIONS`, `security: []` on `/health`/`bff`, and `x-required-scopes` | Automatically documents Okta JWT auth and per-endpoint `require_scope` requirements (`Stage 4B`) straight from Python code |

#### `1C` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`75 files already formatted`**.
- **Smoke Test (`middleware` + `app_logging` + `telemetry` + `openapi`):** Verified query/JWT/DB-URL redaction, `x-correlation-id` echo & `x-request-id` generation, `BearerAuth` OpenAPI injection (`security: []` on `/v1/health`, `[{"BearerAuth": []}]` on `/v1/inventory/apps`) → **`1C SMOKE OK`**.
- **Existing Tests:** `uv run pytest tests/test_health.py tests/test_auth.py -q` → **`22 passed in 0.33s`**.

---

### Sub-Stage `1D` — `main.py` `APP_TYPE` Bootstrap & Stage 1 Core Tests (`done`)

Implemented `api/main.py` and `api/tests/test_core.py` to complete the `core/` foundation without breaking any existing `/api/*` tests or `app/main.py` during the transition to Stage 2:

| File | Purpose | ARAD-Specific Adaptation vs HOV |
|---|---|---|
| `api/main.py` | `create_app(settings=..., github=..., fetcher=..., scanners=...)`, lazy `__getattr__("app")` | Preserves ARAD's exact dependency-injection `create_app(...)` signature for tests/E2E (`conftest.py`, `e2e_server.py`), configures logging + RFC 9457 + middleware + telemetry + OpenAPI, guards `_register_stage_routes` cleanly with `try/except ModuleNotFoundError` until Stage 2 creates `api/control_plane/`, and skips `SessionMiddleware` on `APP_TYPE=api` |
| `api/tests/test_core.py` | 6 unit/integration tests for Stage 1 `core/` | Covers `Settings(_env_file=None)` & `TRUSTED_PROXY_CIDRS='*'` validation, `APP_CONFIGS`, universal RFC 9457 (`404`, `409`, `422`), `PaginatedResponse` + `paginate_query`, credential redaction helpers, and `main.create_app()` in both `api` and `bff` modes |

#### `1D` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Change Is Beneficial |
|---|---|---|---|---|
| **App Bootstrap (`main.py`)** <span class="src-ref" title="api/main.py :: create_app(), _register_stage_routes(), __getattr__()">&lt;/&gt;</span> | Single `app/main.py` instantiating `app = create_app()` at import time with Cognito `SessionMiddleware` and hardcoded `/api/*` routers | `main.py` booting `logging -> app_registry -> exceptions -> middleware -> telemetry -> router -> openapi` by `APP_TYPE`, exposing lazy ASGI `app` | `api/main.py` keeping ARAD's `create_app(settings, github, fetcher, scanners)` DI + lazy `__getattr__("app")` + Stage 2 route auto-switch | Lets one codebase run `APP_TYPE=api` or `APP_TYPE=bff` (`D10`), keeps ARAD's zero-mocking DI, and avoids accidental `.env`/DB startup on import |
| **Core Regression Suite** <span class="src-ref" title="api/tests/test_core.py :: 6 core infrastructure unit/integration tests">&lt;/&gt;</span> | No unit tests for `core/` primitives (`APP_TYPE`, RFC 9457, `paginate_query`, redaction) | Separate core & contract tests in `hov-apis` | `api/tests/test_core.py` (`6` tests covering settings, registry, RFC 9457, pagination, redaction, `create_app` in both modes) | Locks down all Stage 1 invariants (`542` passing tests total) before Stage 2 moves route/service modules into `api/` + `services/` |

#### `1D` & Full Stage 1 Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`77 files already formatted`**.
- **New Core Suite (`api/tests/test_core.py`):** `uv run pytest tests/test_core.py -v` → **`6 passed in 0.45s`**.
- **Full Regression Suite (`api/`):** `uv run pytest -ra` → **`542 passed, 6 skipped, 1 warning in 56.10s`** (exact same `6` intentionally public routes skipped in `tests/test_contract.py:76`).

> [!tip] Interactive Live Monitor (`Stage 1` Tab) <span class="src-ref" title="ARAD vault/arad-live-monitor/server.py :: api_health, rfc9457">&lt;/&gt;</span>
> Start `arad-live-monitor` on `http://127.0.0.1:5175` (see [[ARAD Commands & Local Runbook]]) and run the **`Stage 1`** tab to test live `:8000/v1/health` (`200`) and RFC 9457 `application/problem+json` `404` responses with `correlation_id`.

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-09 14:01`

> [!quote] Prompt
> Start Stage 1 — do one part at a time while explaining, keeping notes and logging.

> [!abstract]- Response & Details
> - Branched `feat/b1-backend-restructure` cleanly off `dev` (`b9bd151`).
> - Completed **Sub-Stage `1A`** (`pyproject.toml`, `core/settings.py`, `core/db.py`, `core/models.py`, `migrations/env.py`, package `__init__.py`s, and temporary `app/` shims).
> - Verified `uv sync` (`0`), `alembic heads` (`c90c9cb37b2a`), `pytest -q` (`536 passed, 6 skipped`), and `ruff check .` / `ruff format --check .` (`0`).
> - Ready for **Sub-Stage `1B`** (`core/app_registry.py`, `core/router.py`, `core/errors.py`, `core/list_helpers.py`) whenever you say continue!

**Entry 02** · `2026-12-09 14:20`

> [!quote] Prompt
> Execute **Sub-Stage `1B`**: implement `core/app_registry.py` (`APP_CONFIGS` for `api` and `bff`), `core/router.py` (`register_routes`), `core/errors.py` (RFC 9457 `application/problem+json` error handlers with `correlation_id`), and `core/list_helpers.py` (`PaginatedResponse[T]`). Verify Ruff and health/auth tests.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `1B`**: `core/app_registry.py` (`APP_CONFIGS` for `"api"` & `"bff"`), `core/router.py` (`register_routes`), `core/errors.py` (custom HTTP errors + universal RFC 9457 `application/problem+json` with `correlation_id` + input truncation/scrubbing), and `core/list_helpers.py` (`ListParams`, `PaginatedResponse[T]`, `paginate_query`).
> - Fixed 2 Ruff findings (`E501` description wrap in `app_registry.py` and Python 3.12 `UP046` generic syntax in `list_helpers.py`).
> - Verified `ruff check .` (`All checks passed!`), `ruff format --check .` (`71 files already formatted`), RFC 9457 + `get_app_config` smoke check, and `pytest tests/test_health.py tests/test_auth.py -q` (`22 passed in 0.34s`).
> - Next up: **Sub-Stage `1C`** (`core/middleware.py`, `core/app_logging.py`, `core/telemetry.py`, `core/openapi.py`).

**Entry 03** · `2026-12-09 15:25`

> [!quote] Prompt
> `log:` Where is `hatchling` in files and why is it used?

> [!abstract]- Response & Details
> - **Where it is:**
>   - `ARAD-Control-Plane-Rework/api/pyproject.toml` (lines `1–6`): `[build-system]` sets `requires = ["hatchling"]` and `build-backend = "hatchling.build"`, and `[tool.hatch.build.targets.wheel]` sets `packages = ["core", "bff", "api", "services"]`.
>   - Matches `hov-apis/src/backend/pyproject.toml` (lines `1–6`), which declares the exact same 4 top-level packages (`api`, `bff`, `core`, `services`) with `hatchling`.
> - **Why `hatchling` is used:**
>   1. **PEP 517 / PEP 621 modern build backend** used by `uv` (`uv sync`) to build and install the local `api` package cleanly into `.venv` in editable/wheel mode without needing legacy `setup.py` or `setup.cfg`.
>   2. **Multi-package flat-layout support (`packages = ["core", "bff", "api", "services"]`):** Because ARAD does not have a single `src/<pkg>` folder matching `name = "api"` (it has 4 sibling top-level packages: `core`, `bff`, `api`, `services`), `hatchling` needs that explicit `packages = [...]` list so `from core.settings import ...`, `from bff...`, `from api...`, and `from services...` all resolve reliably both inside Docker builds and in `uv run` without fragile `PYTHONPATH` hacks.

**Entry 04** · `2026-12-09 15:55`

> [!quote] Prompt
> Execute **Sub-Stage `1C`**: implement `core/middleware.py` (`RequestTrackingMiddleware`), `core/app_logging.py` (structured JSON logging), `core/telemetry.py` (OpenTelemetry tracing/metrics), and `core/openapi.py` (OpenAPI metadata & schema helpers). Verify formatting, lint, and smoke tests.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `1C`**: `core/middleware.py`, `core/app_logging.py`, `core/telemetry.py`, and `core/openapi.py`.
> - Caught and fixed `AppConfig.app_name` (instead of `.app_type`) in `middleware.py` & `openapi.py`, wrapped long regex line (`E501`) in `app_logging.py`, and formatted 2 files.
> - Verified `ruff check .` (`All checks passed!`), `ruff format --check .` (`75 files already formatted`), `1C SMOKE OK`, and `pytest tests/test_health.py tests/test_auth.py -q` (`22 passed in 0.33s`).
> - Next up: **Sub-Stage `1D`** (`api/main.py` `create_app()` entrypoint + `core/` unit tests).

**Entry 05** · `2026-12-09 16:02`

> [!quote] Prompt
> Execute **Sub-Stage `1D`** to complete **Stage 1**: wire `api/main.py` (`create_app()` with full DI preserved, lazy `__getattr__("app")`, and Stage 2 route auto-switch) and add `api/tests/test_core.py`. Run the full `pytest` and Ruff gates.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `1D`**: `api/main.py` (`create_app` with full DI preserved + lazy `__getattr__("app")` + Stage 2 route auto-switch) and `api/tests/test_core.py` (`6` tests).
> - Fixed `ModuleNotFoundError` in `_register_stage_routes` when `api.control_plane` does not exist yet (Stage 2), and aligned `test_core.py` with `paginate_query(query, limit, offset)` + `get_app_config` error text.
> - Verified `ruff check .` (`All checks passed!`), `ruff format --check .` (`77 files already formatted`), `pytest tests/test_core.py -v` (`6 passed`), and full `pytest -ra` (`542 passed, 6 skipped in 56.10s`).
> - **Stage 1 (`1A`–`1D`) is complete.** Next up: **Stage 2 (`2A`–`2D`) — Domain Migration & `/v1/*` OpenAPI Lock**.

**Entry 06** · `2026-12-09 17:52`

> [!quote] Prompt
> Provide the final look of the Stage 1 skeleton at the top of the `.md` as a file tree structure with a one-line description for each specific file.

> [!abstract]- Response & Details
> - Added the **Final Stage 1 Skeleton & File Tree (`api/`)** at the very top of Part I in `Stage 01 - Core Infrastructure & APP_TYPE.md`, covering every created/updated file (`pyproject.toml`, `main.py`, all 12 files in `core/`, placeholder packages `bff/`, `api/`, `services/`, `migrations/env.py`, temporary `app/` shims, and `tests/test_core.py`) with a one-line description for each.
