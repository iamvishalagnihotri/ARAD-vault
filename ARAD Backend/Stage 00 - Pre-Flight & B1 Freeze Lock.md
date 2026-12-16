---
title: Stage 00 - Pre-Flight & B1 Freeze Lock
stage_number: 0
branch: dev (pre-branch baseline)
rework_items:
  - D5
  - D12
  - B1
status: done
date: 2026-12-08
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - stage-0
  - baseline
  - b1-freeze
---

# Stage 00 — Pre-Flight & `B1` Freeze Lock

> [!info] Stage Snapshot
> - **Master Map:** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]] · **Next:** [[Stage 01 - Core Infrastructure & APP_TYPE]] (`feat/b1-backend-restructure`)
> - **Status:** `done` (`2026-12-08`) · **Repo Head:** `dev` at `b9bd151` (`chore: ignore .vscode`)
> - **Working Tree Change:** Added `lab/scores/vishal.md` to `.gitignore` (`git status --short` → `M .gitignore` only; zero application code touched)

---

## Part I — Stage Architecture, Notes & Verification

### 1. Plain-English Overview (What Stage 0 Accomplished)

Before moving ARAD's folders, routes, and auth layer onto HOV's structure (`B1`–`B12`), Stage 0 establishes an empirical starting baseline across code, database migrations, and CI contracts:
1. **Verified Green Baseline:** All `536` existing API tests (plus `6` public-route contract skips), `ruff` lint & formatting (`60` Python files), and `1` single Alembic database head passed cleanly. Any future test failure in Stage 1–2 will therefore point strictly to our refactor.
2. **Complete `/api` Refactor Map:** Audited every reference to the old `/api/...` route prefix across both `api/` and `web/`. We now know all **`41` OpenAPI operations**, **`11` backend test files (`167` hits)**, and **`15` frontend/Playwright files (`57` hits)** impacted by switching to `/v1/<domain>/...`.
3. **Clean Workspace:** Ignored `lab/scores/vishal.md` in `.gitignore` (`git check-ignore -v` verified) so SCM status stays noise-free ahead of `feat/b1-backend-restructure`.

```mermaid
flowchart LR
    GIT["ARAD Repo Baseline<br/>dev @ b9bd151 · .gitignore updated"] --> API["api/ Quality Gates<br/>ruff: 0 issues · pytest: 536 pass / 6 skip · alembic: 1 head"]
    API --> SPEC["OpenAPI Contract<br/>41 paths / 41 ops under /api"]
    SPEC --> IMPACT["Stage 1-2 Refactor Scope"]
    IMPACT --> T1["api/tests/ (11 files, 167 /api refs)"]
    IMPACT --> T2["web/ + E2E (15 files, 57 /api refs<br/>vite.config.ts & playwright.config.ts)"]
```

---

### 2. Technical Audit & Refactor Surface Mapped

#### 2.1 Repository, Environment & Git State
- **Branches (`ARAD-Control-Plane-Rework`):** `dev` at `b9bd151` (`[origin/dev]`), `main` at `a701b44` (`[origin/main]`).
- **`.gitignore` update (`.gitignore:14`):** Appended `lab/scores/vishal.md` so untracked lab notes stay hidden in Git/VS Code (`git status --short` shows only `M .gitignore`).
- **Python Environment:** Built `api/.venv` cleanly via `uv sync` (`54` packages on Python `3.13.15`; gitignored).
- **Documentation Sync Finding:** `OPEN_QUESTIONS_FOR_MANAGER.md` (referenced in `REWORK.md:5, 270`) is absent on `origin/dev` — clarify/track across Vishal + Nawaz backend tracks.

#### 2.2 Complete `/api` Surface Impacted by Stage 1–2 (`B1`)
| Surface | Exact Scope Count | Specific Files / Details | Stage 1–2 Action Required |
|---|---:|---|---|
| **OpenAPI Snapshot** <span class="src-ref" title="api/tests/openapi.snapshot.json :: OpenAPI 3.1 contract">&lt;/&gt;</span> | `41` paths / `41` ops | `api/tests/openapi.snapshot.json` (`41/41` `/api`-prefixed) | Migrate to `/v1/<domain>/...`, add Pydantic `response_model`s, regenerate snapshot (`UPDATE_SNAPSHOT=1`) |
| **API Pytest Suite** <span class="src-ref" title="api/tests/test_contract.py :: test_openapi_snapshot(), PUBLIC_PATHS">&lt;/&gt;</span> | `167` hits (`11` files) | `test_promotion_routes.py` (`39`), `test_cost.py` (`37`), `test_portfolio.py` (`21`), `test_registry.py` (`18`), `test_scanning.py` (`16`), `test_auth.py` (`13`), `test_tiering.py` (`10`), `test_contract.py` (`7`), `test_discovery.py` (`5`), `conftest.py` (`1`), `test_health.py` (`1`) | Update test URLs + `test_contract.py` `PUBLIC` set and `/v1` prefix check |
| **Playwright & Web Proxy** <span class="src-ref" title="web/vite.config.ts :: server.proxy; web/playwright.config.ts :: webServer.url">&lt;/&gt;</span> | `57` hits (`15` files) | `web/playwright.config.ts` (health polls `${API}/api/health`), `web/vite.config.ts` (`proxy: {'/api': ...}`), plus `54` calls across `web/src/*` (`api.ts`, `App.tsx`, `AppDetail.tsx`, etc.) | Sync Vite proxy & `/v1` URLs (coordinated with Aneesh) so CI's `e2e` job stays green on the `B1` PR! |

> [!tip] Error Shape Compatibility Note (`web/src/api.ts:49-53`)
> Current `web/src/api.ts` extracts server error messages via `body.detail`. Because HOV's RFC 9457 `application/problem+json` response (`{"type", "title", "status", "detail", "instance", "correlation_id"}`) also populates `"detail"`, migrating `core/errors.py` to RFC 9457 stays naturally compatible with the existing UI!

---

### 3. Verification Commands & Observed Baseline Results

Executed after updating `.gitignore`:

| Check | Command (`api/`) | Status | Exact Observed Output |
|---|---|---|---|
| **Ignore Rule** | `git check-ignore -v lab/scores/vishal.md` | Pass | `.gitignore:14:lab/scores/vishal.md` |
| **Working Tree** | `git status --short` | Pass | `M .gitignore` |
| **Ruff Lint** | `uv run ruff check .` | Pass | `All checks passed!` |
| **Ruff Format** | `uv run ruff format --check .` | Pass | `60 files already formatted` |
| **Pytest Suite** | `uv run pytest -ra` | Pass | `collected 542 items` → **`536 passed, 6 skipped in 94.13s`** (`SKIPPED [6] tests\test_contract.py:76: explicitly public`) |
| **Alembic Head** | `uv run alembic heads` | Pass | `c90c9cb37b2a (head)` |

---

### 4. ARAD Ideology & Decision Compliance Checklist

| Rule / Decision | Status | Verification Evidence |
|---|---|---|
| **Never push directly to `main` (`D5`)** | Compliant | Working from `dev` (`b9bd151`); Stage 1–2 branch `feat/b1-backend-restructure` PRs target `dev` |
| **Single Alembic head (`REWORK.md:52`)** | Compliant | Single head `c90c9cb37b2a (head)` |
| **Backend freeze prep (`D12`)** | Verified | Full `/api` surface across `api/` and `web/` + CI `e2e` Playwright coupling documented before code moves |
| **`hov-apis` read-only reference** | Verified | Zero application code changes made in `hov-apis` or `ARAD-Control-Plane-Rework/api` |

---

### 5. Pre-Stage 1 Sync Points (Vishal + Nawaz Tracks)
1. Start Stage 1 (`1A`–`1D`: Nawaz's `core/` skeleton + Vishal's bootstrap) directly on `feat/b1-backend-restructure` off `dev` (commit `.gitignore` cleanly too).
2. During the `B1` `/api` → `/v1` switch (Sub-Stage `2D`), sync `web/vite.config.ts` + `web/playwright.config.ts` + `web/src/*` fetch prefixes to `/v1/...` (coordinated with Aneesh) so `.github/workflows/ci.yml`'s `e2e` Playwright job stays 100% green.
3. Say **`start stage 1`** (or **`start stage 1A`**) when ready to build `core/` + `APP_TYPE`!

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-08 16:07`

> [!quote] Prompt
> Give simple Stage 0 explanation.

> [!abstract]- Response & Summary
> Stage 0 is a **pre-renovation health check** before reorganizing ARAD's backend in Stage 1–2 (`B1`), with zero app code edits:
> 1. **Proved everything works today:** `536` API tests passed (`6` intentional public-route skips), `ruff` passed across `60` files, and Alembic has `1` clean head (`c90c9cb37b2a`).
> 2. **Mapped every old `/api/...` reference:** Found `41` OpenAPI endpoints, `11` API test files (`167` hits), and `15` frontend/Playwright files (`57` hits, including `web/vite.config.ts` and `web/playwright.config.ts`) so CI's Playwright job doesn't break by surprise in Stage 2.
> 3. **Tidied Git status:** Added `lab/scores/vishal.md` to `.gitignore` so only real project changes show up.

**Entry 02** · `2026-12-08 16:11`

> [!quote] Prompt
> Explain how those tests and `/api` endpoints are actually utilized in ARAD (since HOV uses several different mechanisms that ARAD doesn't need), and keep the Obsidian log response rich and structured (matching chat smartly inside the collapsible block).

> [!abstract]- Response & Details
> **1. How ARAD's `/api/*` Endpoints Are Utilized Today:**
> - **Browser SPA (`web/src/*` → `web/vite.config.ts`):** All React pages call `/api/*` directly via `getJson` / `postJson` (`web/src/api.ts`) through Vite's `/api` proxy (`/api/me`, `/api/auth/*`, `/api/apps*`, `/api/cost/*`, `/api/portfolio`, `/api/requests*`, `/api/approvals*`, `/api/audit`).
> - **Playwright E2E (`web/playwright.config.ts` → `api/tests/e2e_server.py`):** Launches a fake-GitHub throwaway API on port `8010` + Vite on `5180`, health-polls `/api/health`, and drives real browser clicks through registration, scanning, exceptions, and approvals.
> - **OpenAPI Contract Guard (`api/tests/test_contract.py`):** Generates `create_app().openapi()` (`41` endpoints) and asserts: (a) exact match against `openapi.snapshot.json`, (b) every endpoint declares `200`/`201`/`202`, (c) every non-`PUBLIC` route returns `401` unauthenticated (`6` skipped public routes), and (d) no stale `PUBLIC` paths.
>
> **2. How ARAD's 13 Pytest Modules Work (`536 passed, 6 skipped`):**
> - Every test boots `create_app(settings, github=FakeGitHub(), fetcher=FakeFetcher(), scanners=[FakeScanner()])` on **in-memory SQLite (`sqlite://` + `StaticPool`)** and local `config/*.yaml` — zero AWS, zero Redis, zero Okta:
>   - `test_auth.py`, `test_health.py`, `test_contract.py`: Auth modes, append-only `AuditLog`, `/api/health`, OpenAPI snapshot + `401` guard.
>   - `test_registry.py`, `test_discovery.py`, `test_scanners.py`, `test_scanning.py`: GitHub topic sync (`FakeGitHub`), Python/JS AST dependency discovery, Trivy/Semgrep parsers, scan persistence.
>   - `test_tiering.py`, `test_promotions.py`, `test_promotion_routes.py`: YAML tier rules, PR promotion gate, system-owner approvals, 90-day exceptions.
>   - `test_cost.py`, `test_portfolio.py`, `test_mcp.py`: Showback, MAD cost anomalies, CSV exports, portfolio metrics, stdio `MCPServer`.
>
> **3. What HOV Uses That ARAD Deliberately Skips (and Why):**
>
> | HOV Mechanism | Why HOV Uses It | Why ARAD Skips It |
> | --- | --- | --- |
> | `DynamoDB` + `schemas/dynamodb/` | HOV stores account/event docs in NoSQL | ARAD uses **PostgreSQL + SQLAlchemy + Alembic** (`D9`, `B5`) |
> | `core/resource_router.py` (`1,342` lines) & `list_query.py` | Workaround for DynamoDB lacking SQL `JOIN`/`ORDER BY` (3,000-row materialize + cursor tokens) | Postgres SQL handles `WHERE`/`ORDER BY`/`LIMIT`/`OFFSET` natively |
> | `EventBridge → SQS → Lambda` audit | Cross-pod async ingestion into DynamoDB | ARAD uses synchronous transactional append-only `AuditLog` in Postgres |
> | `AppConfig` + `OpenFeature` flags, `ServiceNow`, `ADK Chat`, Node `TSX` renderer | HOV-specific enterprise services | Out of ARAD's control-plane scope (`B1`–`B12`) |
>
> - **What ARAD *Does* Adopt from HOV:** `core/` (`APP_TYPE`, RFC 9457 `errors.py`, `middleware.py`, `telemetry.py`), `bff/` (Okta PKCE + Redis session + `NX` refresh lock), `services/auth/` (`RS256` JWT + Gate 1 scopes + Gate 2 OpenFGA), and `services/mcp/` HTTP FastMCP.

