---
title: ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)
project: ARAD-Control-Plane-Rework
reference_repo: hov-apis/src/backend
owner: Vishal Agnihotri (executing both Vishal & Nawaz backend tracks; coordinating with Aneesh FE & Bhuvan Infra)
created: 2026-12-08
branch_strategy: "Short sub-stage/stage branches off dev (never push directly to main)"
linked_overview: "[[Nexus HOV End-to-End Lab — Overview]]"
tags:
  - arad
  - reconstruction-plan
  - hov-alignment
  - backend
  - vishal-and-nawaz
---
	********
# ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)

> [!info] Context, Ownership & Vault Role
> - **Vault Role:** **Master Map & Blueprint** inside `ARAD Backend/`. Each Stage (`00`–`07`) gets its own dedicated two-part working log (`Stage 0N - <Title>.md`) created when executed.
> - **Backend Execution Scope (You = Vishal + Nawaz tracks):**
>   - **Vishal Track:** `B1` (domain moves), `B2` (BFF + Okta + JWT), `B4` (inventory FGA tuples + `visible_apps` replacement), `B7` (Backstage), `B8` (Cost Explorer), `B9` (Okta manager sync), `B12` (BFF CSRF)
>   - **Nawaz Track:** `B1` (`core/` skeleton), `B3` (OpenFGA model + `.fga.yaml` tests), `B4` (governance/portfolio FGA checks), `B5` (Postgres + Alembic), `B6` (Snyk scanner), `B10` (HTTP M2M MCP), `B11` (read→write approval fix)
> - **Reference Codebase (`HOV`):** `c:\sasivan\Project\ARAD\hov-apis\src\backend` *(read-only reference)*
> - **Target Codebase (`ARAD`):** `c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api`
> - **Target Identity Provider is Okta (`D8`, `P1`):** ARAD's target architecture uses **Okta** (`OKTA_ISSUER`, `OKTA_JWKS_URI`, `EXPECTED_AUDIENCE`, `groups` claim, PKCE via BFF + Redis tokens, `client_credentials` M2M). Per `REWORK.md:57` & `D12`, existing Cognito cookie/Authlib fields (`oidc_groups_claim="cognito:groups"`, `oidc_hosted_ui`) remain **strictly as temporary Stage 1–2 (`B1`) fallbacks** and are removed in Stage 3–4 (`B2`).
> - **Companion Lab Notes:** [[Nexus HOV End-to-End Lab — Overview]]
> - **Okta Scopes & API Inventory (`P1` / `Stage 4B`):** [[ARAD Control Plane API Inventory & Okta Scopes Plan]]
> - **Commands & Local Runbook:** [[ARAD Commands & Local Runbook]]

---

## Master Stage & Sub-Stage Map

| Stage | Sub-Stages | Dedicated Vault Log                                      | Branch (`off dev`)                                                   | Track & `REWORK.md` IDs                                  | Status                    | Core Gate / ARAD Ideology Check                                                                             |
| ----: | ---------- | -------------------------------------------------------- | -------------------------------------------------------------------- | -------------------------------------------------------- | ------------------------- | ----------------------------------------------------------------------------------------------------------- |
| **0** | `0A`–`0B`  | [[Stage 00 - Pre-Flight & B1 Freeze Lock]]               | `dev` (`.gitignore` tidy)                                            | `D12` freeze prep                                        | `done`                    | `536 passed, 6 skipped`, Ruff clean, `1` Alembic head, `224` `/api` refs mapped                             |
| **1** | `1A`–`1D`  | [[Stage 01 - Core Infrastructure & APP_TYPE]]            | `feat/b1-backend-restructure`                                        | **Nawaz + Vishal:** `B1` Part 1 (`D10`)                   | `done`                    | `core/` skeleton, `Settings(_env_file=None)`, `APP_TYPE`, universal RFC 9457, `create_app` DI preserved     |
| **2** | `2A`–`2D`  | [[Stage 02 - Domain Migration & v1 OpenAPI Lock]]        | `dev-vishal`                                                         | **Vishal + Nawaz:** `B1` Part 2 (`F2`/`P2` unblock)       | `done`                    | All 5 domains on `/v1`, typed `models.py`, updated `openapi.snapshot.json`, `536+` tests & E2E green        |
| **3** | `3A`–`3C`  | [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]]        | `dev-vishal`                                                         | **Vishal:** `B2` Part 1 (`D8`)                           | `done`                    | Zero tokens in browser JS; Redis `SET NX` refresh lock + Lua unlock; `/auth/me` + `AUTH_MODE=dev` gated     |
| **4** | `4A`–`4C`  | [[Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF]]         | `dev-vishal`                                                         | **Vishal:** `B2` Part 2 + `B12`                          | `done`                    | `RS256` JWKS verification (`401`/`503`); `require_scope` on all `/v1/*`; CSRF header returns `403`; `566 passed` |
| **5** | `5A`–`5D`  | [[Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync]]   | `feat/b3-openfga-model` → `feat/b4-openfga-wiring`                   | **Nawaz (`B3`, `B4` gov) + Vishal (`B4` inv, `B9`)**      | `not_started`             | `fga model test` passes; zero Python `Role` checks left; `[]` short-circuit; atomic transfer + manager sync |
| **6** | `6A`–`6D`  | [[Stage 06 - Postgres, Snyk, MCP & Compose Integration]] | `feat/b5-postgres` · `feat/b6-snyk` · `feat/b10-mcp` · `feat/b11-rw` | **Nawaz (`B5`, `B6`, `B10`, `B11`) + Bhuvan (`P2`–`P4`)** | `not_started`             | `alembic upgrade head` on Postgres; Snyk blocking PR; HTTP M2M MCP; full Compose stack green                |
| **7** | `7A`–`7B`  | [[Stage 07 - Sprint 1 Backstage & AWS Cost Explorer]]    | `feat/b7-backstage-catalog` · `feat/b8-cost-explorer`                | **Vishal:** `B7`, `B8` (`D1`, `D4`, `D13`)               | `not_started`             | Live catalog & `arad-app` Cost Explorer behind fallbacks + recorded fixtures                                |

---

## Stage-by-Stage Working Protocol & Two-Part Log Standard

When working on any **Stage N** (or sub-stage **NA**):
1. **Branch cleanly from updated `dev`:** Checkout `dev` → pull latest → create that Stage's feature branch (PR back into `dev`, merge, delete branch; never push directly to `main`, never open two `models/`/`migrations/` PRs simultaneously).
2. **Work Sub-Stage by Sub-Stage (`NA` → `NB` → `NC`):** Keep each sub-stage small enough to compile, lint (`ruff`), and test (`pytest`) before advancing — preventing multi-file cascading errors.
3. **Two-Part Visual Layout Standard Inside Every `Stage 0N - <Title>.md`:**
   - **Top (`Part I — Stage Architecture, Notes & Verification`):** Created/updated upfront when starting the Stage:
     - Compact metadata banner (`> [!info]`) + **Plain-English Summary**
     - **Sub-Stage Breakdown, File Mapping & Design Reasoning** (always including a **`Before (Old ARAD) vs HOV Reference vs Why Beneficial`** comparison table, Mermaid diagrams, and pitfalls)
     - **Verification Commands & Observed Outputs** (`ruff`, `pytest`, Alembic, OpenAPI checks)
     - **ARAD Ideology & Decision Compliance Checklist** (`D1`–`D16`, fail-closed defaults, zero edits in `hov-apis`)
     - **Handoff & PR Notes**
   - **Bottom (`Part II — Interactive Prompt & Response Log`, separated by `---`):**
     - Uses **normal readable body typography** inside sleek Obsidian callouts — **never giant `###` headings for prompt text**:
       - `**Entry N** · YYYY-MM-DD HH:MM`
       - `> [!quote] Prompt`
       - `> [!abstract]- Response & Details` (collapsible cleanly; tables inside callouts always have blank `>` lines above & below!)
     - **Living Sync Rule:** Whenever a later prompt refines an answer, plan detail, or file list, both the new Part II entry **and** affected Part I sections / earlier Part II responses (plus this Master Map) are updated in-place so nothing ever goes stale.

---

## Executive Summary & Architecture Flow

ARAD currently runs as a single-process cookie-session monolith (`api/app/main.py`) using SQLite (`arad.db`), Cognito Authlib sessions, untyped JSON route returns under `/api/*`, and Python `Role` checks (`registry.visible_apps`, `require_role`).

The reconstruction realigns ARAD onto **HOV's proven architecture** (`core/`, `bff/`, `api/<domain>/`, `services/`, `APP_TYPE`, `/v1/<domain>/*`, Gate 1 scopes + Gate 2 OpenFGA) while **preserving ARAD's PostgreSQL + SQLAlchemy + Alembic core** (skipping HOV's DynamoDB, EventBridge/Lambda audit, and AppConfig).

```mermaid
flowchart LR
    S0["Stage 0: Baseline & Freeze Lock"] --> S1["Stage 1 (1A-1D · B1 Part 1):<br/>Nawaz core/ + APP_TYPE + Aggregator"]
    S1 --> S2["Stage 2 (2A-2D · B1 Part 2):<br/>Vishal+Nawaz 5 Domains -> /v1 + Models<br/>(Unblocks F2 & P2!)"]
    S2 --> S3["Stage 3 (3A-3C · B2 Part 1):<br/>Vishal bff/ + Redis + Okta PKCE"]
    S3 --> S4["Stage 4 (4A-4C · B2 Part 2 + B12):<br/>Vishal API JWT + Scopes + CSRF"]
    S4 --> S5["Stage 5 (5A-5D · B3, B4, B9):<br/>Nawaz FGA Model/Gov + Vishal FGA Inv/Manager"]
    S2 --> S6["Stage 6 (6A-6D · B5, B6, B10, B11):<br/>Nawaz Postgres, Snyk, MCP, R->W Fix + Bhuvan P2-P4"]
    S5 --> S6
    S6 --> S7["Stage 7 (7A-7B · Sprint 1):<br/>Vishal B7 Backstage + B8 Cost Explorer"]
```

---

## Target Reconstructed ARAD Backend File Structure (`api/`)

```text
ARAD-Control-Plane-Rework/api/
├── main.py                      # Single APP_TYPE entrypoint (create_app DI factory + lifespan)
├── pyproject.toml               # hatchling packages (core, bff, api, services) + openfga-sdk, redis, pyjwt, otel
├── alembic.ini & migrations/    # Postgres Alembic schema migrations (B5 - Nawaz)
├── core/                        # (B1 Part 1 - Nawaz core skeleton)
│   ├── settings.py              # Modular BaseSettings (Common, DB, Redis, Auth, GitHub, Scanner; supports _env_file=None)
│   ├── db.py                    # SQLAlchemy engine + sessionmaker + get_db
│   ├── models.py                # All 12 ORM tables + 9 StrEnums + append-only AuditLog listeners
│   ├── app_registry.py          # APP_CONFIGS ("bff" -> /health, "api" -> /v1/health)
│   ├── router.py                # Dynamic router registration from AppConfig
│   ├── middleware.py            # RequestTracking, ProxyHeaders, CORSMiddleware, FGAAuth / BFFSession + B12 CSRF
│   ├── errors.py                # Custom HTTP exceptions + universal RFC 9457 application/problem+json
│   ├── openapi.py               # BearerAuth + x-required-scopes enrichment for F2 codegen
│   ├── app_logging.py           # JSONFormatter + CredentialQueryFilter + HealthCheckFilter
│   ├── telemetry.py             # OTel FastAPIInstrumentor + URL credential redaction
│   └── list_helpers.py          # Shared SQL pagination/sort query helpers
├── bff/                         # APP_TYPE=bff (B2 + B12 - Vishal)
│   ├── controller.py            # /health, /auth/login, /auth/callback, /auth/me, /auth/logout, /v1/* proxy (+ dev-login if AUTH_MODE=dev)
│   ├── service.py               # OIDC discovery, PKCE S256, Redis token store + SET NX refresh lock + Lua unlock, B9 manager sync
│   ├── session.py               # BFFSessionMiddleware (HMAC signed HttpOnly SameSite=Lax bff.sid)
│   ├── models.py                # MeResponse, LogoutResponse (no tokens exposed)
│   └── redis_client.py          # Async Redis client adapter
├── api/                         # (B1 Part 2 - Vishal + Nawaz domain moves)
│   ├── control_plane/app.py     # Thin aggregator exporting ordered domain routers + /v1/health (HOV lifecycle/app.py pattern)
│   ├── inventory/               # /v1/inventory/* — controller.py, service.py, models.py, schema.py (B1, B4 Vishal, B7 Vishal)
│   ├── scanning/                # /v1/scanning/*  — controller.py, service.py, poller.py, models.py, schema.py (B1, B6 Nawaz)
│   ├── governance/              # /v1/governance/* — controller.py, service.py, models.py, schema.py (B1, B4 Nawaz, B11 Nawaz)
│   ├── cost/                    # /v1/cost/*      — controller.py, service.py, models.py, schema.py (B1, B8 Vishal)
│   └── portfolio/               # /v1/portfolio/* — controller.py, service.py, models.py, schema.py (B1, B4 Nawaz)
├── services/
│   ├── auth/                    # jwt_validator.py, fga_auth_middleware.py, scope_validator.py, fga/{client,constants,exceptions}.py
│   ├── cache/                   # client.py (async Redis + NoopAsyncClient fallback), keys.py
│   ├── audit.py                 # Transactional append-only AuditLog writer + actor normalization
│   ├── seed.py                  # Local dev/test DB seeders
│   ├── github.py & fetch.py     # GitHub REST + Git clone adapters
│   ├── scanners/                # base.py, trivy.py, semgrep.py, snyk.py (B6 Nawaz)
│   ├── backstage.py             # Backstage Catalog reader (B7 Vishal)
│   ├── aws_cost.py              # AWS Cost Explorer arad-app adapter (B8 Vishal)
│   └── mcp/                     # FastMCP HTTP server + M2M client credentials (B10 Nawaz)
└── tests/                       # Domain unit/integration suites + test_bff + test_jwt/scope/fga + test_contract.py (openapi.snapshot.json)
```

---

## Day-by-Day Execution Schedule (Both Tracks: Vishal + Nawaz)

| Day Window | Stages / Sub-Stages | Track Ownership (All Executed Step-by-Step) | Key Milestone / Unblock |
|---|---|---|---|
| **Day 1 (Tue 8 Dec)** | **Stage 0 (`done`) + Stage 1 (`1A`–`1D`)** | **Nawaz (`core/` skeleton)** + **Vishal (config/bootstrap)** | `B1` freeze active; `pyproject.toml`, `core/`, `main.py` (`APP_TYPE`), `api/control_plane/app.py` wired |
| **Days 2–3 (Wed 9 – Thu 10 Dec)** | **Stage 2 (`2A`–`2D`)** | **Vishal + Nawaz** (5 domain moves + `/v1` lock) | Typed `models.py` on all 5 domains, `openapi.snapshot.json` + Playwright/Vite `/v1` green — **Unblocks Aneesh (`F2`) & Bhuvan (`P2`)** |
| **Days 4–5 (Fri 11 – Mon 14 Dec)** | **Stage 3 (`3A`–`3C`)** | **Vishal (`bff/` + `services/cache/`)** | Port HOV `bff/` (PKCE, Redis `token:{sid}` + `NX` lock, `/auth/me`, `/auth/logout`, `AUTH_MODE=dev` guard) |
| **Days 6–8 (Tue 15 – Thu 17 Dec)** | **Stage 4 (`4A`–`4C`)** | **Vishal (`JWT` + `Gate 1` + `B12` CSRF)** | `RS256` JWKS verification, `require_scope` on all routes, BFF CSRF check |
| **Week 4 (Mon 21 – Thu 24 Dec)** | **Stage 5 (`5A`–`5D`)** | **Nawaz (`B3` model, `B4` gov/port)** + **Vishal (`B4` inv, `B9`)** | `fga model test` green; OpenFGA replaces `visible_apps` & `Role` checks; tuple transfers + Okta manager sync |
| **Week 5 (28 Dec – 1 Jan)** | **Stage 6 (`6A`–`6D`)** | **Nawaz (`B5` Postgres, `B6` Snyk, `B10` MCP, `B11` R→W)** + **Bhuvan (`P2`–`P4`)** | Full Compose stack, Alembic on Postgres, Snyk blocking PR, M2M HTTP MCP |
| **Sprint 1 (Jan 2027)** | **Stage 7 (`7A`–`7B`)** | **Vishal (`B7` Backstage, `B8` Cost Explorer)** | Live Backstage catalog + AWS `arad-app` Cost Explorer with fallbacks |

---

## Stage 0 — Pre-Flight & `B1` Freeze Lock (`0A`–`0B`)
> [!note] Dedicated Stage Log: [[Stage 00 - Pre-Flight & B1 Freeze Lock]] · **Status:** `done` · **Branch:** `dev` baseline (`b9bd151`)

### Sub-Stages
- **Sub-Stage `0A` — Environment & Repo Baseline:** Ignore `lab/scores/vishal.md` in `.gitignore`; build `api/.venv`; run `ruff check`, `ruff format --check`, `pytest -ra` (`536 passed, 6 skipped`), `alembic heads` (`c90c9cb37b2a`).
- **Sub-Stage `0B` — `/api` & `web/` Impact Audit:** Map all `41` OpenAPI paths (`openapi.snapshot.json`), `11` API test files (`167` `/api` refs), and `15` web/Playwright files (`57` `/api` refs including `vite.config.ts` & `playwright.config.ts`).

---

## Stage 1 — Core Infrastructure & `APP_TYPE` Entrypoint (`B1` Part 1 · `1A`–`1D`)
> [!note] Dedicated Stage Log: [[Stage 01 - Core Infrastructure & APP_TYPE]] · **Branch:** `feat/b1-backend-restructure` (off `dev`) · **Track:** Nawaz (`core/`) + Vishal (config/bootstrap)

### Sub-Stage Breakdown & Exact File Checklist

1. **Sub-Stage `1A` — Packaging, Settings, DB & ORM Core:**
   - `api/pyproject.toml`: Keep `alembic`, `sqlalchemy`, `pydantic-settings`, `mcp`; add `hatchling` (`packages = ["core", "bff", "api", "services"]`), `openfga-sdk`, `redis`, `pyjwt[crypto]`, `opentelemetry-*`, `ruff` rules.
   - `api/core/settings.py`: Modular `CommonSettings` (`OKTA_ISSUER`, `OKTA_JWKS_URI`, `EXPECTED_AUDIENCE`, `OPENFGA_*`, `OTEL_*`, `TRUSTED_PROXY_CIDRS` validator), `RedisSettings`, `Settings(APP_TYPE=...)` supporting **`_env_file=None`**, with existing Cognito fields clearly marked as temporary Stage 1–2 (`B1`) fallbacks until Stage 3 (`B2`) cuts over to Okta!
   - `api/core/db.py` & `api/core/models.py`: Relocate `app/db.py` and `app/models/tables.py` (all 12 ORM tables + 9 enums + `AuditLog` append-only SQLAlchemy hooks). Update `migrations/env.py` cleanly so `alembic heads` works with zero drift.

2. **Sub-Stage `1B` — App Registry, Dynamic Router, Universal RFC 9457 Errors & List Helpers:**
   - `api/core/app_registry.py` + `api/core/router.py`: Port `AppConfig`, `APP_CONFIGS` (`"bff"` → `/health`; `"api"` → `/v1/health`), `get_app_config`, `import_routers`, `register_routes`.
   - `api/core/errors.py`: Port HOV `core/exceptions.py` (`BadRequestError`, `ForbiddenError`, `ResourceNotFoundError`, `ResourceConflictError`, `ValidationError`) emitting **RFC 9457 `application/problem+json`** (with `correlation_id`) universally on every `/v1/*` route (drop HOV's `_PROBLEM_JSON_PREFIXES` legacy bridge). Note `web/src/api.ts:52` already reads `body.detail`, matching RFC 9457!
   - `api/core/list_helpers.py`: Lightweight SQL pagination/sort Pydantic params (`limit`, `offset`, `sort`) instead of HOV's 1,342-line DynamoDB `resource_router.py`.

3. **Sub-Stage `1C` — Middleware, Logging, Telemetry & OpenAPI:**
   - `api/core/middleware.py`: Starlette reverse registration (`RequestTrackingMiddleware`, `ProxyHeadersMiddleware` rejecting `*`, `CORSMiddleware`) + temporary hook mounting ARAD's current `SessionMiddleware` until Stage 3 (`D12` zero auth change in `B1`!).
   - `api/core/app_logging.py` & `api/core/telemetry.py`: Port `JSONFormatter`, `CredentialQueryFilter`, `HealthCheckFilter`, `setup_telemetry(app)` (console exporter locally, OTLP in containers; skip HOV's ADK Chat scrubber).
   - `api/core/openapi.py`: Simplified HOV `openapi.py` tagging authenticated `/v1/*` specs cleanly for Aneesh's `F2` (`openapi-typescript`).

4. **Sub-Stage `1D` — `APP_TYPE` Entrypoint & Aggregator Module:**
   - `api/main.py`: Preserve ARAD's **`create_app(settings=None, github=None, fetcher=None, scanners=None)`** DI factory while switching on `settings.APP_TYPE` (`"api"` vs `"bff"` stub) and registering `APP_TYPE=api` background poller **only** when `APP_TYPE == "api"` and `scan_poll_seconds > 0` (`REWORK.md:163`).
   - `api/api/control_plane/app.py`: Modeled on `HOV/api/lifecycle/app.py` — thin aggregator re-exporting domain routers + `/v1/health`.

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Why split `1A`–`1D`:** Changing `pyproject.toml`, `Settings`, `models`, `errors`, and `main.py` in one blind edit causes circular imports and breaks `alembic`/`conftest.py`. Testing `1A` (`uv sync` + `alembic heads`) before `1B`–`1D` isolates import issues immediately.
- **Improvement:** Unlocks HOV's multi-pod `APP_TYPE` architecture (`D10`) and universal RFC 9457 observability without sacrificing ARAD's fast SQLite test DI.
- **Risks:** Forgetting `migrations/env.py` when moving `tables.py` → `core/models.py` breaks Alembic; forcing `.env.dev` on disk breaks `test_contract.py`.

### AI Prompt — Stage 1 (`1A` → `1D`)
```text
Execute Stage 1 (B1 Part 1: core infrastructure & APP_TYPE skeleton, Sub-Stages 1A–1D) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api on branch `feat/b1-backend-restructure`, modeling on c:\sasivan\Project\ARAD\hov-apis\src\backend\core (read-only reference — never modify hov-apis).

Work step-by-step through Sub-Stages 1A–1D, verifying each before advancing:
- 1A: Update `pyproject.toml` (hatchling packages: `core`, `bff`, `api`, `services` + `openfga-sdk`, `redis`, `pyjwt[crypto]`, `opentelemetry-*`), build `core/settings.py` (supporting `_env_file=None`!), move `app/db.py` -> `core/db.py`, `app/models/tables.py` -> `core/models.py`, update `migrations/env.py`, and verify `uv sync` + `uv run alembic heads`.
- 1B: Build `core/{app_registry.py, router.py, errors.py, list_helpers.py}` with universal RFC 9457 `application/problem+json` (correlation_id included; no legacy prefix bridge).
- 1C: Build `core/{middleware.py, app_logging.py, telemetry.py, openapi.py}` (keep temporary SessionMiddleware hook so D12 zero-auth-behavior-change holds until Stage 3).
- 1D: Build `main.py` (`create_app(settings=..., github=..., fetcher=..., scanners=...)` switching on `APP_TYPE`, poller guarded to `APP_TYPE == "api"`) and `api/control_plane/app.py` skeleton.
Run `uv run ruff check .` and verify `create_app()` boots cleanly.
Log all work, design notes, file changes, outputs, and ARAD Ideology checks into `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 01 - Core Infrastructure & APP_TYPE.md` (two-part UI layout) and update the Master Map.
```

---

## Stage 2 — Migrate All 5 Domains to `/v1` + Typed Models + Contract Lock (`B1` Part 2 · `2A`–`2D`)
> [!note] Dedicated Stage Log: [[Stage 02 - Domain Migration & v1 OpenAPI Lock]] · **Branch:** `feat/b1-backend-restructure` (PR → `dev` when `2D` passes) · **Track:** Vishal + Nawaz (`B1` finish)

### Sub-Stage Breakdown & Domain Mapping

1. **Sub-Stage `2A` — Shared Services Relocation:**
   - Move `app/services/{audit.py, seed.py}`, `app/integrations/{github.py, fetch.py}`, `app/scanners/*`, and `app/mcp_server.py` into `api/services/` cleanly, preserving all public symbols.

2. **Sub-Stage `2B` — Core Inventory, Scanning & Governance Domains (`controller.py`, `service.py`, `models.py`, `schema.py`):**
   - `api/inventory/` (`/v1/inventory`): `apps`, `apps/unclaimed`, `apps/{id}`, `apps/{id}/register`, `managers`, `sync` (from `routes/apps.py` + `services/registry.py`).
   - `api/scanning/` (`/v1/scanning`): `apps/{id}/dependencies`, `findings`, `scans`, `scan`, `poll` + `poller.py` (from `routes/scans.py` + `services/{scanning,discovery}.py`).
   - `api/governance/` (`/v1/governance`): `apps/{id}/tier`, `retier`, `requests`, `requests/{id}`, `requests/{id}/rescan`, `approvals`, `approvals/{id}/decision`, `findings/{id}/exceptions`, `exceptions/{id}/revoke` (from `routes/{tiers,promotions}.py` excluding `/audit`).
   - Define **explicit Pydantic `response_model`s** in each domain's `models.py` (unblocks Aneesh `F2` `openapi-typescript`!).

3. **Sub-Stage `2C` — Cost, Portfolio & Aggregator Route-Order Lock:**
   - `api/cost/` (`/v1/cost`): `showback`, `showback.csv`, `anomalies`, `anomalies/{id}`, `apps/{id}/cost`, `detect`, `notifications`, `notifications/{id}/read` (from `routes/cost.py` + `services/{cost,notifications}.py`).
   - `api/portfolio/` (`/v1/portfolio`): `summary`, `security/findings`, `security/findings.csv`, `policies`, `audit`, `admin/ping` (from `routes/{portfolio,admin}.py` + `/audit`).
   - Wire all 5 domain routers inside `api/control_plane/app.py` (and temporary `/v1/auth/*` compat router until Stage 3), verifying **literal paths precede `{id}` catch-alls** (`HOV/api/lifecycle/app.py` lesson: `/apps/unclaimed` before `/apps/{app_id}`)! Delete empty `app/` folder cleanly once imports migrate.

4. **Sub-Stage `2D` — Tests, OpenAPI Snapshot & Playwright E2E Green Lock:**
   - Update all `11` pytest modules (`167` `/api` refs), `conftest.py`, `e2e_server.py`, and `test_contract.py` (`if path.startswith("/v1"):` + updated `PUBLIC` set).
   - Regenerate `api/tests/openapi.snapshot.json` (`UPDATE_SNAPSHOT=1 uv run pytest tests/test_contract.py`).
   - Sync `web/vite.config.ts` (`'/v1'` proxy), `web/playwright.config.ts` (`${API}/v1/health`), and `web/src/*` fetch prefixes (or clean transition) so CI's Playwright `e2e` job passes `100%` on the `B1` PR!

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Why typed `models.py` matter now:** Current ARAD routes return raw Python `dict`/`list`. Without Pydantic `response_model=`, `F2`'s `openapi-typescript` generates `unknown` types.
- **Error-minimization rule:** Keep HTTP behavior and DB queries identical (`D12`) — zero business-logic edits during file moves.
- **Risks:** Missing even 1 `/api` URL in `web/src/` or `playwright.config.ts` will fail CI's `e2e` job even if `api/` pytest passes!

### AI Prompt — Stage 2 (`2A` → `2D`)
```text
Execute Stage 2 (B1 Part 2: 5 domains -> /v1, typed models & contract lock, Sub-Stages 2A–2D) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework on branch `feat/b1-backend-restructure`:

- 2A: Relocate `app/services/{audit,seed}.py`, `app/integrations/`, `app/scanners/`, `app/mcp_server.py` to `api/services/`.
- 2B–2C: Move all 5 domains (`inventory`, `scanning`, `governance`, `cost`, `portfolio`) into HOV's 4-file layout (`controller.py`, `service.py`, `models.py`, `schema.py`) under `/v1/<domain>/...` with explicit Pydantic `response_model`s on every route (for F2 codegen). Register routers in `api/control_plane/app.py` with literal paths before `{id}` params, keeping temporary auth compat routes until Stage 3 (`D12`: zero behavior change). Remove old `api/app/` once migrated.
- 2D: Update `api/tests/` (`conftest.py`, `e2e_server.py`, all 13 test files), `test_contract.py` (`/v1` + `PUBLIC`), regenerate `openapi.snapshot.json` (`UPDATE_SNAPSHOT=1`), and update `web/vite.config.ts`, `web/playwright.config.ts`, and `web/src/*` `/api` paths to `/v1` so both pytest and Playwright E2E pass.
Verify `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -ra`, and Playwright E2E pass 100%.
Maintain `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 02 - Domain Migration & v1 OpenAPI Lock.md` (two-part layout) and update the Master Map.
```

---

## Stage 3 — BFF Pod, Redis Token Store & Okta PKCE (`B2` Part 1 · `3A`–`3C`)
> [!note] Dedicated Stage Log: [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]] · **Branch:** `feat/b2-bff-okta-auth` (off `dev`) · **Track:** Vishal (`B2` Part 1)

### Sub-Stage Breakdown
1. **Sub-Stage `3A` — Async Redis Cache & Signed Session Middleware (`bff/session.py`):**
   - Port `HOV/services/cache/{client.py, keys.py}` (`NoopAsyncClient` + `fakeredis` test compatibility) and `bff/redis_client.py`.
   - Port `bff/session.py` (`BFFSessionMiddleware`, `SESSION_COOKIE = "bff.sid"`, `itsdangerous.TimestampSigner`, sliding Redis `expire`, `HttpOnly`, `SameSite=Lax`, `Secure` outside local).
2. **Sub-Stage `3B` — Okta OIDC Discovery, PKCE `S256`, Redis Refresh Lock & Logout (`bff/service.py`):**
   - Port `initialize_oidc()`, `generate_pkce()`, `exchange_code_for_tokens()`, `_sanitize_return_to()` (`//evil.com` & `/\evil.com` → `/`), using **Okta** (`OKTA_ISSUER`, Okta `groups` claim — replacing Stage 1–2's temporary `cognito:groups` & `oidc_hosted_ui` fallbacks!).
   - Port `store_token()` (TTL = `SESSION_MAX_AGE` when `refresh_token` present!), `get_valid_access_token()` (**Redis `SET NX EX 10`** lock + `_await_peer_refresh()` + **Lua `_RELEASE_LOCK_LUA`**), `revoke_refresh_token()`, `build_logout_url()` (`id_token_hint`).
3. **Sub-Stage `3C` — BFF Routes, Reverse Proxy & Unit Tests (`bff/models.py`, `bff/controller.py`):**
   - Port `/health`, `/auth/login`, `/auth/callback` (plus silent `prompt=none` scope top-up hook), `/auth/me` (`MeResponse`: zero tokens returned!), `/auth/logout`, `/v1/{path:path}` reverse proxy (`_PROXY_DROPPED_HEADERS` stripping `cookie`, `x-user-id`, `x-forwarded-*`).
   - Keep `/auth/dev-login` + `/auth/users` strictly gated behind `AUTH_MODE=dev and ENV=local` (`REWORK.md` fallback rule `D1`).
   - Add `tests/bff/{test_controller_login_return_to, test_token_refresh, test_controller_logout}.py` using `fakeredis` + mocked Okta.

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Why Redis NX Lock + Lua Unlock is non-negotiable:** Okta uses `ROTATE` refresh tokens (`rt-1` invalidated on first use). Without an atomic lock, concurrent dashboard requests trigger duplicate refresh calls, causing Okta `400/401` rejection and mid-session logouts.
- **Same-origin cookie rule:** Both `/auth` and `/v1` must flow through Vite/CloudFront same-origin proxy (`BFF_BASE_URL = ""` in frontend `axios.ts`) so `SameSite=Lax` `bff.sid` attaches cleanly.

### AI Prompt — Stage 3 (`3A` → `3C`)
```text
Execute Stage 3 (B2 Part 1: BFF pod, Redis session/refresh lock & Okta PKCE, Sub-Stages 3A–3C) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api on branch `feat/b2-bff-okta-auth`, porting HOV's `services/cache/` and `bff/` from c:\sasivan\Project\ARAD\hov-apis\src\backend (read-only):

- 3A: Port `services/cache/{client.py, keys.py}` (`NoopAsyncClient` fallback), `bff/redis_client.py`, and `bff/session.py` (`BFFSessionMiddleware`, `bff.sid` signed HttpOnly SameSite=Lax cookie).
- 3B: Port `bff/service.py` (OIDC discovery, PKCE `S256`, `_sanitize_return_to`, `store_token` with 8h RT TTL, `get_valid_access_token` with `SET NX EX 10` + `_await_peer_refresh` + Lua `_RELEASE_LOCK_LUA`, RFC 7009 revocation, `id_token_hint` logout).
- 3C: Implement `bff/models.py` (`MeResponse` matching HOV `useBffAuth` — zero tokens!) and `bff/controller.py` (`/health`, `/auth/*`, `/v1/{path:path}` proxy stripping untrusted headers, plus `AUTH_MODE=dev` + `ENV=local` gated dev-login fallback). Wire `APP_TYPE=bff` in `main.py` lifespan & `core/middleware.py`.
Add `tests/bff/` tests (`fakeredis` + mocked Okta) and run `uv run ruff check .` and `uv run pytest tests/bff -v`.
Maintain `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 03 - BFF Pod, Redis Session & Okta PKCE.md` (two-part layout) and update the Master Map.
```

---

## Stage 4 — API Pod JWT Verification, Scopes (`Gate 1`) & CSRF (`B2` Part 2 + `B12` · `4A`–`4C`)
> [!note] Dedicated Stage Log: [[Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF]] · **Branch:** `feat/b2-bff-okta-auth` + `feat/b12-bff-csrf` · **Track:** Vishal (`B2` API + `B12`)

### Sub-Stage Breakdown
1. **Sub-Stage `4A` — In-Process JWT Validation & Auth Middleware:**
   - Port `services/auth/jwt_validator.py` (`PyJWKClient` 1h cache via `asyncio.to_thread`, `RS256` only, checking `iss`, `aud`, `exp`, classifying `uid is not None` → `"webflow"` vs `"m2m"`).
   - Port `services/auth/fga_auth_middleware.py` into `core/middleware.py` for `APP_TYPE == "api"` (`health_endpoint` + `OPTIONS` skip, `401` on invalid/missing JWT or missing `sub`, `503 + Retry-After: 1` on FGA failure, local-only `DISABLE_AUTH` strictly blocked outside `ENV=local`). Map resolved `sub`/email to Postgres `User` cleanly.
2. **Sub-Stage `4B` — Gate 1 Scopes (`require_scope`) Across All 5 Domains:**
   - Port `services/auth/scope_validator.py` (`require_scope` publishing `.required_scopes`, `PlatformAdmin` bypass; **M2M checked strictly**; `validate_write_is_machine_only` / `human_only`).
   - Attach `Depends(require_scope([...]))` across all routes in `inventory`, `scanning`, `governance`, `cost`, `portfolio`, and verify `core/openapi.py` outputs `BearerAuth` + `x-required-scopes`.
3. **Sub-Stage `4C` — `B12` CSRF Protection & Contract Test Update:**
   - Add custom CSRF header validation middleware/dependency in `bff/` for mutating requests (`POST`, `PUT`, `PATCH`, `DELETE` under `/auth/logout` and `/v1/*` proxy), returning `403` when missing; document header name for Aneesh's `axios.ts`.
   - Update `tests/conftest.py` (RSA/JWT test helper), `tests/test_contract.py` (every non-public `/v1/*` route enforces `401` without Bearer JWT), and add `tests/shared/{test_jwt_validator, test_scope_validator}.py` + BFF CSRF tests.

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Why `PyJWKClient` + `asyncio.to_thread`:** Verifies `RS256` locally in ~1–3 ms without blocking the asyncio event loop or calling Okta per API call, enabling M2M tokens (`B10`) and human BFF tokens to share one auth gate.
- **Risk:** Ensure `test_contract.py` + domain tests (`test_registry.py`, etc.) use a clean test JWT/middleware fixture so zero-network CI pytest stays fast (`<60s`).

### AI Prompt — Stage 4 (`4A` → `4C`)
```text
Execute Stage 4 (B2 Part 2 API JWT + Gate 1 scopes & B12 CSRF, Sub-Stages 4A–4C) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api:

- 4A: Port `services/auth/{jwt_validator.py, fga_auth_middleware.py}` (`RS256` JWKS 1h cache, `uid` webflow/m2m detection, `401` vs `503 + Retry-After: 1`) into `core/middleware.py` for `APP_TYPE=api`, replacing cookie-based `current_user` lookups cleanly.
- 4B: Port `services/auth/scope_validator.py` (`require_scope` + `.required_scopes`) and attach route scopes across all 5 `/v1` domains + verify `core/openapi.py` `BearerAuth`.
- 4C: Implement **B12** custom CSRF header check on mutating BFF routes (`403` if missing; document header for Aneesh's `axios.ts`). Add `test_jwt_validator.py`, `test_scope_validator.py`, BFF CSRF tests, and update `conftest.py` + `test_contract.py` (`401` on all non-public `/v1/*` routes).
Run `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest -ra`.
Document in `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF.md` (two-part layout) and update the Master Map.
```

---

## Stage 5 — OpenFGA Model, Tuple Wiring (`B3`, `B4`) & Okta Manager Sync (`B9` · `5A`–`5D`)
> [!note] Dedicated Stage Log: [[Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync]] · **Branches:** `feat/b3-openfga-model` → `feat/b4-openfga-wiring` & `feat/b9-okta-manager-sync` · **Track:** Nawaz (`B3`, `B4` gov/port) + Vishal (`B4` inv, `B9`)

### Sub-Stage Breakdown
1. **Sub-Stage `5A` — ARAD OpenFGA Model & Assertions (`B3` · Nawaz Track):**
   - Author `fga/model/fga.mod` + `.fga` modules (`platform`, `bizunit`, `arad_app`, `system`, `promotion` — naming `arad_app` to avoid HOV's M2M `application` type!) + `fga/model/core.fga.yaml` covering all 5 roles (`platform_admin`, `leadership`, `data_owner`, `manager`, `developer`) allowed & denied cases.
   - Verify with `fga model validate --file fga.mod` and `fga model test --tests core.fga.yaml`.
2. **Sub-Stage `5B` — OpenFGA SDK Client & Middleware Resolution (`services/auth/fga/`):**
   - Port `HOV/services/auth/fga/{client.py, constants.py, exceptions.py}` adapted to ARAD types (`arad_app`, `bizunit`, `system`, `promotion`, `platform`), Redis permission cache (`60s` TTL), `fga.startup()` / `fga.close()` in `main.py` lifespan, and `FGAAuthMiddleware` calling `fga.resolve_scope(...)`.
3. **Sub-Stage `5C` — Inventory `B4` Wiring & Tuple Lifecycle (`Vishal Track`):**
   - Replace `registry.visible_apps` & `registry.can_view` with OpenFGA `list_objects(..., "can_read", "arad_app")` / `check(...)` (`platform_admin`/`leadership` `"*"` unrestricted).
   - **Critical Empty-List Guard (`HOV service.py:3402-3406`):** Check `if isinstance(app_ids, list): if not app_ids: return []` before querying SQLAlchemy (never treat falsy `[]` as unrestricted `"*"`!).
   - On **`register_app`**, **`claim`**, **`transfer`**: write `(user:<owner>, owner, arad_app:<id>)`, `(user:<sponsor>, sponsor, arad_app:<id>)`, `(bizunit:<bu>, parent_bizunit, arad_app:<id>)`; on transfer, delete previous `owner` tuple atomically; invalidate user FGA caches; log `AuditLog`.
4. **Sub-Stage `5D` — Governance/Portfolio `B4` (`Nawaz Track`) & Okta Manager Sync (`B9` · `Vishal Track`):**
   - Replace `cost._can_update`, `promotions.can_decide`, `require_role(...)` across `governance`, `cost`, `scanning`, `portfolio` (including `/audit` reads) with Gate 2 OpenFGA checks (`can_approve`, `can_decide`, `can_grant_exception`).
   - Implement **`B9`**: in `bff/service.py` / sign-in sync, extract Okta `manager` profile attribute and update `User.manager_id` in Postgres cleanly (zero seed dependency).

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Why sub-stage `5A` before `5B`–`5D`:** Locking `B3`'s `.fga` + `.fga.yaml` model tests first guarantees every relation name (`can_read`, `can_register`, `can_request_promotion`, `can_grant_exception`, `can_approve`, `can_decide`) is verified before Python tuple writes rely on them.
- **Risks:** Case sensitivity in principals (`user:Alice@...` vs `user:alice@...`) causes silent `403`s — enforce one canonical `to_fga_user(email)` helper across middleware, `B4` writes, and `B3` tests.

### AI Prompt — Stage 5 (`5A` → `5D`)
```text
Execute Stage 5 (REWORK.md B3 + B4 + B9 across Nawaz & Vishal tracks, Sub-Stages 5A–5D) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework:

- 5A (B3 - Nawaz): Create `fga/model/fga.mod`, `.fga` schema files (`platform`, `bizunit`, `arad_app`, `system`, `promotion`), and `core.fga.yaml` test assertions; verify `fga model validate` & `fga model test` pass 100%.
- 5B: Port `api/services/auth/fga/{client.py, constants.py, exceptions.py}` + Redis cache (`60s` TTL) + canonical `to_fga_user()` helper; wire `fga.startup()`/`fga.close()` into `main.py` and `resolve_scope` into `FGAAuthMiddleware`.
- 5C (B4 Inventory - Vishal): Replace `registry.visible_apps` & `can_view` with OpenFGA `list_objects`/`check` (explicitly short-circuit `app_ids == []` -> `[]`!). Write `owner`/`sponsor`/`parent_bizunit` tuples on register/claim/transfer, atomically delete prior `owner` tuple on transfer, invalidate FGA caches, and log to `AuditLog`.
- 5D (B4 Governance/Portfolio - Nawaz + B9 Manager Sync - Vishal): Replace remaining Python `Role` checks in `governance`, `cost`, `scanning`, `portfolio` with Gate 2 FGA checks; extract Okta `manager` at login (`bff/service.py`) to update `User.manager_id` in Postgres (`B9`).
Verify zero `Role` checks remain in route/service code, add comprehensive tests, and run `uv run ruff check .` + `uv run pytest -ra`.
Document in `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync.md` (two-part layout) and update the Master Map.
```

---

## Stage 6 — Postgres, Snyk, HTTP MCP, Approval Fix & Compose Integration (`B5`, `B6`, `B10`, `B11`, `P2`–`P4` · `6A`–`6D`)
> [!note] Dedicated Stage Log: [[Stage 06 - Postgres, Snyk, MCP & Compose Integration]] · **Branches:** Short feature branches off `dev` per item (`feat/b5-postgres`, `feat/b6-snyk`, `feat/b10-mcp`, `feat/b11-rw`) · **Track:** Nawaz (`B5`, `B6`, `B10`, `B11`) + Bhuvan (`P2`–`P4`)

### Sub-Stage Breakdown
1. **Sub-Stage `6A` — PostgreSQL Migration & Alembic Verification (`B5` · Nawaz Track):**
   - Verify all 12 ORM tables (`core/models.py`) and Alembic migrations (`migrations/versions/*`) run cleanly against PostgreSQL 16 (`alembic upgrade head`, fixing any SQLite-only types/assumptions), keeping `sqlite://` strictly for fast unit tests.
2. **Sub-Stage `6B` — Snyk Scanner Adapter (`B6` · Nawaz Track):**
   - Implement `services/scanners/snyk.py` (`SnykScanner` covering Open Source + Code) behind `Scanner` ABC (`services/scanners/base.py`), preserving `TrivyScanner` / `SemgrepScanner` fallbacks (`D1`) and adding recorded Snyk JSON fixture tests.
3. **Sub-Stage `6C` — HTTP M2M MCP (`B10`) & Read→Write Approval Fix (`B11` · Nawaz Track):**
   - `B10`: Refactor `services/mcp/` from stdio single-user `MCP_USER_EMAIL` (`app/mcp_server.py`) into FastMCP Streamable HTTP (`HOV/services/mcp/main.py` pattern) authenticating with Okta `client_credentials` M2M token (`scp` + OpenFGA `ContextVar`).
   - `B11` *(once Manager decision D7 confirms)*: Record system **plus** access level (`read` vs `write`) per `Approval`, resetting that system's approval automatically when an approved read dependency changes to `write`.
4. **Sub-Stage `6D` — Full Stack Compose & CI Gate Check (`P2`–`P4` Sync with Bhuvan):**
   - Verify single multi-stage `Dockerfile` (`APP_TYPE=api` & `APP_TYPE=bff`), Compose stack (`postgres`, `redis`, `openfga` + its Postgres, `api`, `bff`, `web`), and CI (`ruff`, `pytest`, `fga model test`, Snyk, Docker build, Playwright E2E) all run green end-to-end.

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Why keep `B5`, `B6`, `B10`, `B11` on separate short PRs:** Keeps Alembic schema edits isolated (`REWORK.md:52`: only one `models/`/`migrations/` PR open at once!) and lets CI verify each adapter independently.

### AI Prompt — Stage 6 (`6A` → `6D`)
```text
Execute Stage 6 (Nawaz track B5, B6, B10, B11 + P2–P4 Compose integration, Sub-Stages 6A–6D) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework (using separate short branches off dev when modifying models/migrations):

- 6A (B5 Postgres): Verify `core/db.py` + `migrations/` run cleanly on PostgreSQL 16 (`alembic upgrade head`), keeping `sqlite://` for fast unit tests only.
- 6B (B6 Snyk): Implement `services/scanners/snyk.py` (Open Source + Code) behind `Scanner` ABC with Trivy/Semgrep fallbacks (`D1`) and recorded JSON fixture tests (`tests/test_scanners.py`).
- 6C (B10 MCP & B11 Read->Write): Evolve `services/mcp/` to HTTP FastMCP using Okta M2M `client_credentials` (`TOOL_SCOPE_MAP` + OpenFGA scoping); if D7 approved, add system+access tracking in `governance` so `read -> write` invalidates prior approval (`B11`).
- 6D (Integration): Verify single `APP_TYPE` container boots `bff` (`/health`) and `api` (`/v1/health`, single poller) cleanly with Compose (`postgres`, `redis`, `openfga`, `api`, `bff`, `web`) and CI checks (`pytest`, `fga model test`, Snyk).
Document all steps and verification proof in `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 06 - Postgres, Snyk, MCP & Compose Integration.md` (two-part layout) and update the Master Map.
```

---

## Stage 7 — Sprint 1 Domain Adapters (`B7` Backstage & `B8` AWS Cost Explorer · `7A`–`7B`)
> [!note] Dedicated Stage Log: [[Stage 07 - Sprint 1 Backstage & AWS Cost Explorer]] · **Branches:** `feat/b7-backstage-catalog` & `feat/b8-cost-explorer` · **Track:** Vishal (`B7`, `B8`)

### Sub-Stage Breakdown
1. **Sub-Stage `7A` — Backstage Catalog Reader (`B7` · Vishal Track):**
   - Build `api/services/backstage.py` (`CatalogProvider` interface reading read-only `catalog-info.yaml` entities per `D4`: `name`, `owner`, `system`, repo location, `backstage_url`).
   - Keep `github.py` topic discovery (`github_topic="arad-app"`) as clean fallback when Backstage is unconfigured/unreachable (`D1`), and expose `backstage_url` on `inventory` `AppResponse` for Aneesh's `F5`.
2. **Sub-Stage `7B` — AWS Cost Explorer Adapter (`B8` · Vishal Track):**
   - Build `api/services/aws_cost.py` querying `ce:GetCostAndUsage` (`Granularity="DAILY"`, tag `arad-app` matching Bhuvan's `P6`) via `boto3`, normalizing rows into `CostDaily` so MAD anomaly detection (`api/cost/service.py`) runs unchanged.
   - Retain synthetic `generate_rows` purely for tests/unconfigured AWS mode, and guard against duplicate daily billing pulls (Cost Explorer API bills `$0.01/request`).

### Detailed Analysis Notes (Reasons · Improvements · Risks)
- **Reasons:** Replaces GitHub-topic guessing and synthetic spend with real Backstage catalog ownership (`D4`) and real AWS Free-Tier tagged spend (`P6`), tested offline via recorded JSON fixtures.

### AI Prompt — Stage 7 (`7A` → `7B`)
```text
Execute Stage 7 (Sprint 1: B7 Backstage & B8 AWS Cost Explorer, Sub-Stages 7A–7B) in c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api:

- 7A (B7 Backstage): Implement `services/backstage.py` (`httpx` read-only `CatalogProvider` per D4), keep `github.py` topic scan as clean fallback (`D1`), and expose `backstage_url` on `inventory` `AppResponse` (for F5).
- 7B (B8 Cost Explorer): Implement `services/aws_cost.py` (`boto3` `ce:GetCostAndUsage`, `DAILY`, tag `arad-app`) writing `CostDaily` rows cleanly without duplicate pulls; keep synthetic `generate_rows` for tests/offline mode.
Add recorded JSON fixture tests (`tests/test_backstage.py`, `tests/test_aws_cost.py`) with zero live network calls, then run `uv run ruff check .` and `uv run pytest -ra`.
Document in `c:\sasivan\Project\ARAD\ARAD vault\ARAD Backend\Stage 07 - Sprint 1 Backstage & AWS Cost Explorer.md` (two-part layout) and update the Master Map.
```
