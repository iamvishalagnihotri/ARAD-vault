---
title: Stage 02 - Domain Migration & v1 OpenAPI Lock
stage_number: 2
sub_stages_completed:
  - 2A
  - 2B
  - 2C
  - 2D
sub_stages_remaining: []
branch: dev-vishal
rework_items:
  - B1 (Part 2)
  - F2/P2 Unblock
status: done
date: 2026-12-10
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - stage-2
  - b1
  - v1-migration
---

# Stage 02 — Domain Migration & `/v1` OpenAPI Lock (`B1` Part 2)

> [!info] Stage Snapshot
> - **Master Map:** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]] · **Previous:** [[Stage 00 - Pre-Flight & B1 Freeze Lock]] (`done`) · [[Stage 01 - Core Infrastructure & APP_TYPE]] (`done`)
> - **Branch:** `dev-vishal` (Stage 1 foundation carried forward; PR → `dev` when `2D` passes)
> - **Progress:** **Stage 2 Done (`2A`, `2B`, `2C`, `2D`)** · **Next:** **Stage 3** (`3A`–`3C` BFF Pod, Redis Session & Okta PKCE)

> [!summary]- Previous Stage Recap — Stage 01: Core Infrastructure & `APP_TYPE` (`done`)
> Stage 01 replaced ARAD's monolith wiring with HOV's shared `core/` platform kernel so one codebase can boot cleanly as either **`APP_TYPE=api`** (control plane) or **`APP_TYPE=bff`** (browser session proxy), while keeping every existing `/api/*` test green (`542 passed, 6 skipped`, Ruff clean across `77` files):
>
> | Layer Built in `Stage 01` | Key Modules | Why It Matters Going Into `Stage 02` |
> |---|---|---|
> | **Packaging & Settings** | `pyproject.toml` (`hatchling`), `core/settings.py` | Cleanly packages `core`, `bff`, `api`, `services`; adds Okta/OpenFGA/OTel config, rejects `TRUSTED_PROXY_CIDRS="*"`, and keeps `_env_file=None` offline tests fast |
> | **Canonical DB & ORM** | `core/db.py`, `core/models.py`, `migrations/env.py` | Moves all `12` ORM tables, `9` enums, and append-only `AuditLog` hooks out of `app/` with Alembic synced at `c90c9cb37b2a` |
> | **Routing & Contracts** | `core/app_registry.py`, `core/router.py`, `core/errors.py`, `core/list_helpers.py` | Dynamic `APP_TYPE` router loading, universal RFC 9457 `application/problem+json` errors with `correlation_id`, and lean SQL `paginate_query` |
> | **Observability & Boot** | `core/middleware.py`, `core/app_logging.py`, `core/telemetry.py`, `core/openapi.py`, `main.py` | Adds `x-correlation-id`/`x-request-id`, JSON credential-redacting logs, OTel spans, `BearerAuth` OpenAPI enrichment, and DI-safe `create_app()` |
>
> ```mermaid
> flowchart LR
>     SET["core/settings.py<br/>APP_TYPE = api or bff"] --> MAIN["main.py<br/>create_app preserves test DI"]
>     MAIN --> OBS["middleware + JSON logging + OTel + RFC 9457"]
>     MAIN --> REG["core/app_registry.py + router.py<br/>ready to mount 5 /v1 domains"]
>     CORE_DB["core/db.py + core/models.py<br/>12 ORM tables + Alembic"] --> MAIN
> ```

---

## Part I — Stage Architecture, Notes & Verification

### Sub-Stage `2A` — Shared Services, Integrations, Scanners & MCP Relocation (`done`)

Moved all cross-domain helpers out of `api/app/` into `api/services/`, matching HOV's package separation (`core/` = platform primitives, `services/` = shared adapters/integrations/MCP, `api/` = domain HTTP routers):

```text
api/
├── main.py                     # Updated imports to services.fetch, services.github, services.scanners.*
├── pyproject.toml              # Added E501 ignore for services/mcp/server.py tool descriptions
└── services/
    ├── audit.py                # Moved from app/services/audit.py (uses core.models)
    ├── seed.py                 # Moved from app/services/seed.py (uses core.models)
    ├── queries.py              # Moved from app/services/queries.py (uses core.models)
    ├── github.py               # Moved from app/integrations/github.py
    ├── fetch.py                # Moved from app/integrations/fetch.py
    ├── scanners/
    │   ├── __init__.py         # Moved from app/scanners/__init__.py
    │   ├── base.py             # Moved from app/scanners/base.py
    │   ├── semgrep.py          # Moved from app/scanners/semgrep.py
    │   └── trivy.py            # Moved from app/scanners/trivy.py
    └── mcp/
        ├── __init__.py         # New MCP package marker (prepares for B10 HTTP M2M server)
        └── server.py           # Moved from app/mcp_server.py (uses core.settings, core.db, services.queries)
```

> [!note] Why `sys.modules[__name__]` Shims Were Used in `app/` During `2A`
> Plain `from services.X import *` creates a separate module object for `app.X`, which breaks `monkeypatch.setattr(mcp_server, ...)` and `monkeypatch.setattr(queries, ...)` in `tests/test_mcp.py`. Aliasing `sys.modules[__name__] = services.<mod>` inside the temporary `app/` shims guarantees zero split-brain monkeypatching until `2B`–`2D` delete `app/` completely.

#### `2A` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)


| Area                           | Before (Old ARAD)                                                                             | HOV Reference (`hov-apis`)                                            | After (New ARAD)                                                                                                                      | Why This Change Is Beneficial                                                                                                            |
| ------------------------------ | --------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| **Shared Adapters & Scanners** <span class="src-ref" title="api/services/audit.py, api/services/scanners/">&lt;/&gt;</span> | Split across `app/integrations/`, `app/scanners/`, and `app/services/{audit,seed,queries}.py` | Unified under `services/` (`services/cache/`, `services/auth/`, etc.) | `api/services/{audit,seed,queries,github,fetch}.py` + `api/services/scanners/*` (with `sys.modules` shims in `app/` during `2A`–`2C`) | Prevents circular imports when all 5 `/v1/*` domains share `audit`, `github`, `fetch`, and `scanners`                                    |
| **MCP Server Layout** <span class="src-ref" title="api/services/mcp/server.py :: mcp">&lt;/&gt;</span>          | Single root file `app/mcp_server.py`                                                          | Dedicated service folder under `services/`                            | `api/services/mcp/server.py` (`services/mcp/__init__.py`)                                                                             | Prepares cleanly for Nawaz's `B10` (HTTP M2M MCP server + Okta `client_credentials` token client) in Stage 6 without touching core routes |


#### `2A` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`88 files already formatted`**.
- **Targeted Tests (`tests/test_mcp.py`, `tests/test_scanners.py`, `tests/test_core.py`):** **`79 passed in 15.16s`**.

---

### Sub-Stage `2B` — Inventory, Scanning & Governance Domains under `/v1/*` (`done`)

Migrated the first three core domains into HOV's 4-file domain layout (`controller.py`, `service.py`, `models.py`, `schema.py`) under `/v1/<domain>/*` with **explicit Pydantic `response_model`s** on every route (`20` routes total, unblocking `F2` `openapi-typescript` codegen):

```text
api/api/
├── inventory/                   # /v1/inventory/* (6 routes)
│   ├── __init__.py              # Package docstring only (avoids service->controller import cycles)
│   ├── models.py                # PersonSummary, PersonDetail, RegisterRequest, AppSummaryResponse, SyncResponse
│   ├── schema.py                # Re-exports Application, Lifecycle, Role, User from core.models
│   ├── service.py               # Moved from app/services/registry.py (sync_repos, visible_apps, can_view, register_app)
│   └── controller.py            # /apps, /apps/unclaimed (before /{app_id}), /apps/{id}, /register, /managers, /admin/sync
├── scanning/                    # /v1/scanning/* (5 routes)
│   ├── __init__.py              # Package docstring only
│   ├── discovery.py             # Moved from app/services/discovery.py (YAML/AST/TOML dependency rules)
│   ├── models.py                # DependencyItem, FindingItem, ScanItem, ScanQueuedResponse, PollResponse
│   ├── schema.py                # Re-exports Application, Dependency, Finding, FindingStatus, Lifecycle, Role, Scan, User
│   ├── service.py               # Moved from app/services/scanning.py (scan_app, poll_once, has_running_scan)
│   └── controller.py            # /apps/{id}/dependencies, /findings, /scans, /scan (202), /admin/poll + queue_scan
└── governance/                  # /v1/governance/* (9 routes)
    ├── __init__.py              # Package docstring only
    ├── tiering.py               # Moved from app/services/tiering.py (tier_view, assign_tier, load_tier_config)
    ├── models.py                # TierViewResponse, PromotionSummaryResponse, PromotionDetailResponse, ApprovalQueueItem, etc.
    ├── schema.py                # Re-exports Application, Approval, Decision, Finding, FindingException, PromotionRequest, etc.
    ├── service.py               # Moved from app/services/promotions.py (gate evaluation, approvals, exceptions, PR polling)
    └── controller.py            # /apps/{id}/tier, /admin/retier, /requests, /requests/{id}, /rescan, /approvals, /decision, /exceptions
```

> [!warning] Circular Import Lesson Caught in `2B`
> Importing `router` inside `api/<domain>/__init__.py` caused a circular `ImportError` (`governance.service -> scanning.service -> scanning.__init__ -> scanning.controller -> inventory.service -> inventory.__init__ -> inventory.controller -> queue_scan`). Keeping domain `__init__.py` files free of controller imports (and importing `api.<domain>.controller` explicitly in `api/control_plane/app.py`) cleanly decouples cross-domain service calls.

#### `2B` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area                       | Before (Old ARAD)                                                                       | HOV Reference (`hov-apis`)                                                             | After (New ARAD)                                                                                                           | Why This Change Is Beneficial                                                                                                                       |
| -------------------------- | --------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Route & Service Layout** <span class="src-ref" title="api/api/{inventory,scanning,governance}/{controller,service,models,schema}.py">&lt;/&gt;</span> | Flat `app/routes/{apps,scans,tiers,promotions}.py` + `app/services/*.py` under `/api/*` | Per-domain `api/<domain>/{controller,service,models,schema}.py` under `/v1/<domain>/*` | `api/inventory/`, `api/scanning/`, `api/governance/` in HOV's 4-file layout (`20` `/v1/*` routes) with empty `__init__.py` | Cleanly separates HTTP handlers, business logic, and schemas; each domain can later split into its own K8s pod via `APP_TYPE` without code rewrites |
| **Response Typing** <span class="src-ref" title="api/api/*/models.py :: AppSummaryResponse, FindingItem, PromotionDetailResponse">&lt;/&gt;</span>        | Untyped Python `dict`/`list` returns (`def list_apps(...) -> list[dict]`)               | Explicit Pydantic `response_model=` on every route                                     | Typed Pydantic `models.py` (`AppSummaryResponse`, `FindingItem`, `PromotionDetailResponse`, etc.) on all `20` routes       | Generates strongly typed OpenAPI schemas for Aneesh's `F2` (`openapi-typescript`) instead of `unknown`                                              |
| **Route Ordering** <span class="src-ref" title="api/api/inventory/controller.py :: /apps/unclaimed before /apps/{app_id}">&lt;/&gt;</span>         | Mixed together in `app/main.py`                                                         | Literal routes placed before `{id}` catch-alls (`HOV/api/lifecycle/app.py`)            | `/v1/inventory/apps/unclaimed` registered before `/v1/inventory/apps/{app_id}` in `api/inventory/controller.py`            | Guarantees literal paths can never be shadowed by `{app_id}` catch-alls                                                                             |

#### `2B` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`105 files already formatted`**.
- **2B OpenAPI Smoke Check:** Mounted `inventory`, `scanning`, `governance` routers → verified **`20` `/v1/*` paths** generated cleanly (`2B OPENAPI OK`).
- **Targeted Tests (`8` suites: `registry`, `discovery`, `scanning`, `tiering`, `promotions`, `promotion_routes`, `mcp`, `core`):** **`336 passed in 39.82s`**.

---

### Sub-Stage `2C` — Cost, Portfolio & Aggregator (`api/control_plane/app.py`) (`done`)

Migrated the remaining two domains (`cost` and `portfolio` + `audit` + `admin/ping`) into HOV's 4-file domain layout under `/v1/*` and wired the thin `api/control_plane/app.py` aggregator:

```text
api/api/
├── cost/                        # /v1/cost/* (8 routes)
│   ├── __init__.py              # Package docstring only
│   ├── notifications.py         # Moved from app/services/notifications.py
│   ├── models.py                # AnomalyUpdate, AnomalyItem, ShowbackResponse, AppCostResponse, DetectResponse, NotificationItem, OkResponse
│   ├── schema.py                # Re-exports AnomalyStatus, Application, CostAnomaly, Notification, Role, User
│   ├── service.py               # Moved from app/services/cost.py (showback, CSV export, MAD anomaly detection)
│   └── controller.py            # /showback, /showback.csv, /anomalies, /anomalies/{id}, /apps/{id}, /admin/detect, /notifications, /notifications/{id}/read
├── portfolio/                   # /v1/portfolio/* (6 routes)
│   ├── __init__.py              # Package docstring only
│   ├── models.py                # PortfolioSummaryResponse, SecurityFindingsResponse, PoliciesResponse, AuditLogPageResponse, PingResponse
│   ├── schema.py                # Re-exports AuditLog, Role, User
│   ├── service.py               # Moved from app/services/portfolio.py
│   └── controller.py            # "", /security/findings, /security/findings.csv, /policies, /audit, /admin/ping
└── control_plane/
    ├── __init__.py              # Aggregator package marker
    └── app.py                   # Exports health_router (/v1/health) + all 5 /v1/* domain routers + temporary auth_router until Stage 3 (B2)
```

#### `2C` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area                         | Before (Old ARAD)                                                                    | HOV Reference (`hov-apis`)                                                             | After (New ARAD)                                                                                                                                                  | Why This Change Is Beneficial                                                                                                  |
| ---------------------------- | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| **Cost & Portfolio APIs** <span class="src-ref" title="api/api/{cost,portfolio}/{controller,service,models,schema}.py">&lt;/&gt;</span>    | `app/routes/{cost,portfolio,admin}.py` + `/audit` inside `promotions.py` on `/api/*` | Per-domain `api/<domain>/{controller,service,models,schema}.py` under `/v1/<domain>/*` | `api/cost/` (`8` routes on `/v1/cost/*`) and `api/portfolio/` (`6` routes on `/v1/portfolio/*`) with typed `models.py`                                            | Cleanly separates FinOps/notifications from executive portfolio/audit/policy views and gives `F2` typed OpenAPI models         |
| **Control-Plane Aggregator** <span class="src-ref" title="api/api/control_plane/app.py :: health_router, domain routers">&lt;/&gt;</span> | `app/main.py` manually importing all 8 route modules                                 | `api/lifecycle/app.py` re-exporting ordered domain routers + health probe              | `api/control_plane/app.py` exporting `health_router`, all 5 `/v1/*` domain routers, and temporary `auth_router` (`main.py` mounts `SessionMiddleware` until `B2`) | `main.create_app()` now serves all **41 OpenAPI paths** (`34` `/v1/*` + `/v1/health` + `6` temp auth) through `core/router.py` |

#### `2C` Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`118 files already formatted`**.
- **Aggregator OpenAPI Smoke Check (`main.create_app(APP_TYPE="api")`):** Verified **`TOTAL_PATHS: 41`** (`2C AGGREGATOR OPENAPI OK`).
- **Targeted Tests (`test_cost.py`, `test_portfolio.py`, `test_core.py`):** **`132 passed in 12.54s`**.

---

### Sub-Stage `2D` — Tests, OpenAPI Snapshot & Web/Vite Cutover to `/v1/*` (`done`)

Cut over all API test fixtures, contract snapshots, and frontend Vite/fetch routes from `/api/*` to `/v1/*` (keeping `/api/auth/*` & `/api/me` on `auth_router` until Stage 3 `B2` replaces them with BFF `/auth/*`):

- **Backend Tests & Contract (`api/tests/`):**
  - Switched `conftest.py`, `e2e_server.py`, `test_contract.py`, and all `11` domain test suites from `app.main` / `app.services` to `main.create_app`, `core.*`, `api.*`, and `services.*`.
  - Updated `PUBLIC` in `test_contract.py` (`("GET", "/v1/health")`), `_routes()` (`path.startswith("/v1") or path.startswith("/api")`), and regenerated `api/tests/openapi.snapshot.json` (`UPDATE_SNAPSHOT=1`).
  - Fixed typed `models.py` mismatches caught by FastAPI `response_model` validation (`tier: int | None` in `inventory/models.py` & `governance/models.py`, `RetierResponse.tiers: dict[int, Any]`, `DependencyItem.confidence: float` & `evidence: Any`) and aligned `register` + `tier`/`retier` HTTP behavior identically with `D12`.
- **Frontend & E2E Config (`web/`):**
  - Updated `web/vite.config.ts` to proxy both `/api` (temp auth) and `/v1` (domain APIs) to `API_URL`.
  - Updated `web/playwright.config.ts` (`${API}/v1/health`) and all `12` `web/src/**/*.ts(x)` files to call `/v1/{inventory,scanning,governance,cost,portfolio}/*`.

#### `2D` Architecture Shift: Before (Old ARAD) vs HOV Reference vs After (New ARAD)

| Area | Before (Old ARAD) | HOV Reference (`hov-apis`) | After (New ARAD) | Why This Change Is Beneficial |
|---|---|---|---|---|
| **API Contract & Snapshot** <span class="src-ref" title="api/tests/openapi.snapshot.json, api/tests/test_contract.py">&lt;/&gt;</span> | `openapi.snapshot.json` locked on `/api/*` with untyped dict responses | Typed `/v1/*` OpenAPI specs exported per `APP_TYPE` (`core/openapi.py`) | `api/tests/openapi.snapshot.json` locked on `/v1/*` with `BearerAuth` + typed Pydantic models | Unblocks Aneesh's `F2` (`openapi-typescript` codegen) and Bhuvan's `P2` ingress routing |
| **Test & Frontend Wiring** <span class="src-ref" title="api/tests/conftest.py :: create_app(); web/vite.config.ts; web/playwright.config.ts">&lt;/&gt;</span> | All `11` pytest files & `12` `web/src` pages hardcoded to `/api/*` & `app.main` | Tests & frontend target `/v1/*` behind Vite/CloudFront proxy | `tests/*`, `e2e_server.py`, `vite.config.ts`, `playwright.config.ts`, and `web/src/*` all on `/v1/*` (`main.create_app`) | Full regression (`542 passed`) + TypeScript build (`tsc -b && vite build`) verify zero broken routes |

#### `2D` & Full Stage 2 Verification Results
- **Ruff Lint & Format (`api/`):** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`118 files already formatted`**.
- **Contract Snapshot (`api/tests/test_contract.py`):** **`38 passed, 6 skipped`** (6 intentionally public routes: `/v1/health` + 5 `/api/auth/*`).
- **Full Backend Suite (`api/`):** `uv run pytest -ra` → **`542 passed, 6 skipped, 1 warning in 64.57s`**.
- **Frontend TypeScript + Vite Build (`web/`):** `npm ci` (`0` vulnerabilities) + `npm run build` (`tsc -b && vite build`) → **`✓ built in 597ms`**.
- **Playwright E2E (`web/`):** `e2e_server` (`main.py` `/v1/*`) + Vite dev server both booted cleanly; browser launch failed locally only because neither Chrome nor Playwright Chromium binary is installed on this host (`npx playwright install` not run).

---

### Final Stage 2 Cleanup — Legacy `api/app/` Removal & Entrypoint Cutover (`done`)

- **Migrated Remaining Auth Compat:** Moved `app/auth/{__init__,deps,roles}.py` → `api/services/auth/` and `app/routes/auth.py` → `api/api/control_plane/auth_compat.py` (temporary `D12` compat until Stage 3 `B2` replaces it with `bff/`).
- **Cleaned All Entrypoints & Scripts:** Updated `Makefile` (`uvicorn main:app`), `pyproject.toml` (`services.auth.deps.require_role`), `main.py`, all `5` domain `controller.py` files, `tests/test_auth.py`, `tests/test_portfolio.py`, `tests/test_mcp.py`, and all `5` CLI scripts in `scripts/{poll,scan_apps,seed_apps,seed_cost,seed_users}.py`.
- **Deleted Legacy Directory:** Removed `api/app/` completely (`0` remaining `from app.` / `import app.` references in code).
- **Post-Cleanup Quality Gates:** `uv run ruff check .` → **`All checks passed!`** · `uv run ruff format --check .` → **`84 files already formatted`** · `uv run alembic heads` → **`c90c9cb37b2a (head)`** · `uv run pytest tests/test_contract.py -q` → **`38 passed, 6 skipped`** · Full `uv run pytest -ra` → **`542 passed, 6 skipped, 1 warning in 57.56s`**.

> [!tip] Interactive Live Monitor (`Stage 2` & `Database & Redis` Tabs) <span class="src-ref" title="ARAD vault/arad-live-monitor/server.py :: openapi, proxy, monitor_db_table()">&lt;/&gt;</span>
> In `arad-live-monitor` (`http://127.0.0.1:5175`), run the **`Stage 2`** tab to inspect `/openapi.json` (`41` paths, `35` `/v1/*`) and sweep all 5 domain routers, plus **`Database & Redis`** to query live `arad.db` tables (`users`, `applications`, `audit_log`).

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-10 11:55`

> [!quote] Prompt
> Begin **Stage 2** with a Stage 1 summary at the top, and execute **Sub-Stage `2A`**: relocate `audit`, `seed`, `queries`, `github`, `fetch`, `scanners/`, and `mcp_server` into `api/services/` with backward-compatible shims in `app/` for existing tests.

> [!abstract]- Response & Details
> - Completed **Sub-Stage `2A`**: relocated `audit.py`, `seed.py`, `queries.py`, `github.py`, `fetch.py`, `scanners/{__init__,base,semgrep,trivy}.py`, and `mcp_server.py` → `services/mcp/server.py` into `api/services/`.
> - Updated `pyproject.toml` (`E501` ignore on `services/mcp/server.py`) and `main.py` imports, and used `sys.modules[__name__]` aliasing in temporary `app/` shims so `monkeypatch` in `tests/test_mcp.py` stayed 100% compatible.
> - Verified `ruff check .` (`0`), `ruff format --check .` (`88 files already formatted`), and `pytest tests/test_mcp.py tests/test_scanners.py tests/test_core.py -q` (`79 passed in 15.16s`).
> - Next up: **Sub-Stage `2B`** (`api/inventory/`, `api/scanning/`, `api/governance/` under `/v1/*` with typed `models.py`).

**Entry 02** · `2026-12-10 14:05`

> [!quote] Prompt
> Execute **Sub-Stage `2B`**: migrate `inventory`, `scanning`, and `governance` domain packages into `api/<domain>/` (`controller.py`, `service.py`, `models.py`, `schema.py`) under `/v1/*` with explicit Pydantic `response_model` definitions. Verify OpenAPI generation and domain test suites.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `2B`**: created `api/inventory/`, `api/scanning/`, and `api/governance/` in HOV's `controller.py`, `service.py`, `models.py`, `schema.py` layout (`20` `/v1/*` routes with explicit Pydantic `response_model`s), updated `services/queries.py`, and aliased the 5 `app/services/` shims.
> - Caught and resolved a cross-domain circular import by keeping domain `__init__.py` files free of `controller` imports.
> - Verified `ruff check .` (`All checks passed!`), `ruff format --check .` (`105 files already formatted`), OpenAPI `20` `/v1/*` routes (`2B OPENAPI OK`), and `336 passed in 39.82s` across 8 pytest suites.
> - Next up: **Sub-Stage `2C`** (`api/cost/`, `api/portfolio/`, `api/control_plane/app.py` aggregator + temporary `/v1/auth` compat, and removing old `app/` once migrated).

**Entry 03** · `2026-12-11 14:35`

> [!quote] Prompt
> Execute **Sub-Stage `2C`**: migrate `cost` and `portfolio` into `api/<domain>/`, create `api/control_plane/app.py` aggregator with `/v1/health`, and verify the full `41`-endpoint `/v1/*` OpenAPI spec.

> [!abstract]- Response & Details
> - Implemented **Sub-Stage `2C`**: created `api/cost/`, `api/portfolio/`, and `api/control_plane/app.py` (`14` more typed `/v1/*` routes + `/v1/health`), updated `core/app_registry.py` and `main.py` (temporary `SessionMiddleware` hook for `auth_router` until `B2`), and aliased the remaining 3 `app/services/` shims.
> - Updated 2 assertions in `tests/test_core.py` (`router_names` superset + `/v1/health` JSON body `{"status": "ok"}`).
> - Verified `ruff check .` (`All checks passed!`), `ruff format --check .` (`118 files already formatted`), full `main.create_app()` OpenAPI spec (`TOTAL_PATHS: 41`), and `132 passed in 12.54s` across `test_cost`, `test_portfolio`, `test_core`.
> - Next up: **Sub-Stage `2D`** (Cut over `tests/`, `conftest.py`, `e2e_server.py`, `openapi.snapshot.json`, and `web/` to `/v1/*` + remove legacy `app/` routes/services).

**Entry 04** · `2026-12-11 14:46`

> [!quote] Prompt
> Execute **Sub-Stage `2D`** to complete **Stage 2**: cut over `tests/`, `conftest.py`, `e2e_server.py`, `openapi.snapshot.json`, `web/vite.config.ts`, `web/playwright.config.ts`, and `web/src/` to `/v1/*` + `main.create_app()`. Run full `pytest`, Ruff, and `web` build checks.

> [!abstract]- Response & Details
> - Completed **Sub-Stage `2D`**: cut over `conftest.py`, `e2e_server.py`, `test_contract.py` + `openapi.snapshot.json`, all `11` domain test files, `web/vite.config.ts`, `web/playwright.config.ts`, and `12` `web/src/` files to `/v1/*` + `main.create_app()`.
> - Fixed typed `response_model` mismatches (`tier: int`, `RetierResponse.tiers: dict[int, Any]`, `DependencyItem.confidence: float`, `evidence: Any`) and aligned `register` + `tier`/`retier` behavior with `D12`.
> - Verified `ruff check .` (`0`), `ruff format --check .` (`118 files already formatted`), full `pytest -ra` (**`542 passed, 6 skipped in 64.57s`**), and `npm run build` (`tsc -b && vite build` in `597ms`). `e2e_server` + Vite booted cleanly (`npx playwright test` needs local browser binary `npx playwright install`).
> - **Stage 2 (`2A`–`2D`) is complete.** Next up: **Stage 3 (`3A`–`3C`) — BFF Pod, Redis Session & Okta PKCE (`B2` Part 1)**.

**Entry 05** · `2026-12-11 15:35`

> [!quote] Prompt
> Complete remaining **Stage 2 (`B1` Part 2)** cleanup: relocate `app/auth/*` and `app/routes/auth.py` into `services/auth/` and `api/control_plane/auth_compat.py`, delete legacy `api/app/` completely, update `Makefile` and `scripts/*.py`, and run all quality gates.

> [!abstract]- Response & Details
> - Relocated `app/auth/*` → `api/services/auth/{__init__,deps,roles}.py` and `app/routes/auth.py` → `api/api/control_plane/auth_compat.py`, updated `Makefile` (`uvicorn main:app`), `pyproject.toml`, `main.py`, all `5` domain controllers, `tests/{test_auth,test_portfolio,test_mcp}.py`, and all `5` `scripts/*.py` files.
> - Deleted `api/app/` completely (`0` remaining `from app` / `import app` references across `api/`, `scripts/`, and `Makefile`).
> - Verified `ruff check .` (`0`), `ruff format --check .` (`84 files already formatted`), `alembic heads` (`c90c9cb37b2a`), `test_contract.py` (`38 passed, 6 skipped` on `41` OpenAPI paths), and full `pytest -ra` (**`542 passed, 6 skipped in 57.56s`**).

**Entry 06 — Bug fix — local boot** · `2026-12-11 17:00`

> [!quote] Prompt
> Diagnose and fix `uv run uvicorn main:app --port 8000` failing with `Attribute "app" not found in module "main"` + harden `main.__getattr__`, verify all gates, and boot both `uvicorn` + `vite` locally.

> [!abstract]- Response & Details
> - **Root Cause:** `api/core/telemetry.py:100` checked `isinstance(metrics.get_meter_provider(), metrics.ProxyMeterProvider)`, which raised `AttributeError: module 'opentelemetry.metrics' has no attribute 'ProxyMeterProvider'` whenever `TELEMETRY_EXPORTER != "none"` (masked by PEP 562 `__getattr__` in `main.py` as `Attribute "app" not found`).
> - **Fixes:**
>   - `api/core/telemetry.py`: switched both provider guards to `not isinstance(trace.get_tracer_provider(), TracerProvider)` and `not isinstance(metrics.get_meter_provider(), MeterProvider)`.
>   - `api/main.py`: hardened `__getattr__("app")` to catch internal `AttributeError` and re-raise as `RuntimeError(...) from exc` (never swallowed by PEP 562), and cached `globals()["app"] = built`.
> - **Verification:** `ruff check .` (`0`), `ruff format --check .` (`84 files already formatted`), `alembic heads` (`c90c9cb37b2a (head)`), `pytest -ra` (**`542 passed, 6 skipped in 39.15s`**), `seed_users.py` (`Seeded 8 users`), live `uvicorn main:app --port 8000` + `vite` (`localhost:5173`) both running and verified via `curl.exe`.
