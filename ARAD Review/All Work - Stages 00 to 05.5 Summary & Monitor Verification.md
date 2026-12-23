---
title: All Work - Stages 00 to 05.5 Summary & Monitor Verification
project: ARAD-Control-Plane-Rework
updated: 2026-12-22
branch: feat/fga-d1-d5-model
base_branch: dev-vishal (2dbfc0e)
monitor_url: http://127.0.0.1:5175
tags:
  - arad
  - summary
  - monitor
  - verification
---

# All Work — Stages `00` to `05.5` & Monitor Verification

> [!info] Purpose
> Single overview of every stage built from scratch, with a **2-line feature description** and **how to verify it in `arad-live-monitor` (`http://127.0.0.1:5175`)**. Detailed decisions and review notes live in [[Vishal - Decisions and Work Plan (21 Dec 2026)]] and [[B2 Review - Decisions for Vishal (Stages 3–4)]].

---

## Services & Monitor Quick-Reference

| Service | URL / Port | Role |
| :--- | :--- | :--- |
| **ARAD Web SPA** | `http://localhost:5173` | Real React frontend (actions, tabs, login) |
| **ARAD BFF (`APP_TYPE=bff`)** | `http://localhost:8000` | Okta PKCE, Redis sessions, CSRF, `/v1/*` proxy |
| **ARAD API (`APP_TYPE=api`)** | `http://localhost:8001` *(or `:8000` in compose)* | Control-plane `/v1/*` API, JWT, Gate 1, OpenFGA Gate 2 |
| **OpenFGA + Playground** | `:8080` / `http://localhost:3000/playground` | Real ReBAC authorization engine (`compose`) |
| **Redis Session Store** | `127.0.0.1:6379` | BFF sessions, refresh locks, OpenFGA check cache |
| **ARAD Live Monitor** | `http://127.0.0.1:5175` | Passive live watcher (`MODE: DEV` / `OKTA` toggle, `#boxTerm`, exclusive last-click glow) |

### Necessary URLs

| Purpose | URL | Notes |
| :--- | :--- | :--- |
| **ARAD Web App (SPA)** | `http://localhost:5173` | Main React frontend (login, Inventory, Scanning, Governance, Cost, Portfolio) |
| **ARAD Live Monitor** | `http://127.0.0.1:5175` | `Home`, `Live Preview`, `Database & Redis`, `Stage 1–5`, `DEV` / `OKTA` toggle |
| **BFF Health** | `http://localhost:8000/health` | `APP_TYPE=bff` liveness |
| **BFF Okta Login** | `http://localhost:8000/auth/login` | Starts PKCE `S256` flow |
| **BFF Okta Callback** | `http://localhost:8000/auth/callback` | New redirect URI after `C3` *(legacy `/api/auth/callback` removed)* |
| **BFF Session Info** | `http://localhost:8000/auth/me` | Current user, role, and scopes (never exposes tokens) |
| **BFF Dev Login (local only)** | `http://localhost:8000/auth/dev-login` | `POST` with `X-CSRF-Token` (`ENV=local` + `AUTH_MODE=dev` only) |
| **BFF Proxy `/v1/*`** | `http://localhost:8000/v1/...` | Injects Bearer JWT and forwards to API pod |
| **API Health** | `http://localhost:8001/v1/health` | `APP_TYPE=api` liveness *(port `:8000` when run standalone)* |
| **API OpenAPI Docs** | `http://localhost:8001/docs` | Interactive Swagger UI for `/v1/*` routes |
| **OpenFGA API** | `http://localhost:8080` | Compose OpenFGA server (`check`, `write`, `read`, `list_objects`) |
| **OpenFGA Playground** | `http://localhost:3000/playground` | Visual model & tuple explorer |
| **E2E Test Server** | `http://127.0.0.1:8010` | Playwright-only server (`/__e2e/reset`, `/__e2e/poll`, `/__e2e/statuses`) |
| **Redis** | `redis://127.0.0.1:6379/0` | BFF sessions, refresh locks, OpenFGA check cache |
| **GitHub Feature Branch** | `https://github.com/DataGrokrAnalytics/ARAD-Control-Plane-Rework/tree/feat/fga-d1-d5-model` | Active branch for B3 review (`7547f07`) |

---

## Stage-by-Stage Overview

### Stage `00` — Pre-Flight & B1 Freeze Lock (`done`)
Established the repo baseline, frozen B1 domain contracts, and local environment prerequisites before HOV alignment.
Locked branch discipline (`dev-vishal` feature-branch workflow) and verified baseline test/lint tooling with Ruff and pytest.
- **Linked note:** [[Stage 00 - Pre-Flight & B1 Freeze Lock]]
- **Monitor verify:** Open `http://127.0.0.1:5175` header badges to confirm service reachability (`SPA`, `BFF`, `API`, `Redis`, `OpenFGA`).

### Stage `01` — Core Infrastructure & `APP_TYPE` (`done`)
Introduced HOV-aligned `APP_TYPE` switching (`api` vs `bff`), structured logging, OpenTelemetry plumbing, CORS controls, and RFC `9457` `problem+json` error handling.
Enforced startup config guards so `AUTH_MODE=dev`, `DISABLE_AUTH=true`, and localhost CORS are restricted to `ENV=local`.
- **Linked note:** [[Stage 01 - Core Infrastructure & APP_TYPE]]
- **Monitor verify:** **`Stage 1`** tab → click **`API /v1/health`** (`200 ok`) and **`RFC 9457 Error`** (`application/problem+json`); check **`Live Preview`** → **`ARAD BFF` (`lp-bff`)** and **`OTel & Audit` (`lp-otel`)** for captured HTTP/OTel events.

### Stage `02` — Domain Migration & `/v1` OpenAPI Lock (`done`)
Migrated all 5 control-plane domains (`inventory`, `scanning`, `governance`, `cost`, `portfolio`) under `/v1/<domain>/*` with clean Pydantic response models.
Locked the API surface with `api/tests/openapi.snapshot.json` and contract tests asserting every protected route returns `401` when unauthenticated.
- **Linked note:** [[Stage 02 - Domain Migration & v1 OpenAPI Lock]]
- **Monitor verify:** **`Home`** tab → **`2 · APP DOMAINS`** → click **`Inventory`**, **`Scanning`**, **`Governance`**, **`Cost`**, **`Portfolio`**; confirm **`Live Preview`** boxes **`lp-inv`**, **`lp-scan`**, **`lp-gov`**, **`lp-cost`**, **`lp-port`** glow exclusively on the last click and `#boxTerm` logs `/v1/*` calls.

### Stage `03` — BFF Pod, Redis Session & Okta PKCE (`done`)
Implemented the Browser BFF (`APP_TYPE=bff`) with signed `bff.sid` cookies, Redis-backed sessions/tokens, two-step Okta PKCE (`S256`) login, silent `prompt=none` scope top-up, and session rotation (`R1`–`R9`, `C1`–`C5`).
Added Okta user upsert (`_sync_okta_user`), fail-closed `403` for unmapped/inactive users, real signed local-dev JWTs (`R9`), `502`/`504` proxy handling, `/v1/` path-traversal blocking, and `Set-Cookie` stripping.
- **Linked note:** [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]]
- **Monitor verify:** Sign in via **`Home`** (`DEV` dropdown or `OKTA` login) → **`Live Preview`**: check **`Okta OIDC` (`lp-okta`)** (`auth_mode`, PKCE), **`Redis` (`lp-redis`)** (active session, scopes, TTL `~28800`), and **`SQLite / PG` (`lp-db`)** (`audit_log` `login` row). Click **`Logout`** and confirm Redis session clears (`active_browser_sessions: 0`).

### Stage `04` — API Pod JWT, Gate 1 Scopes & CSRF (`done`)
Mounted `FGAAuthMiddleware` on `APP_TYPE=api` with RS256 JWKS validation (plus local-dev HS256 strictly in `ENV=local` + `AUTH_MODE=dev`) and `require_scope()` Gate 1 enforcement across all `/v1/*` routes (`A1`–`A4`, `G1`–`G3`, `X2`).
Added `BFFCSRFMiddleware` requiring `X-CSRF-Token` or `X-Requested-With` on mutating requests and aligned `data_owner` / governance route scopes with Okta Terraform.
- **Linked note:** [[Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF]]
- **Monitor verify:** **`Stage 4`** tab → click **`API 401 (No JWT)`** and **`CSRF 403`**; check **`Live Preview`** → **`Edge Guard` (`lp-edge`)** (records `401`/`403`) and **`JWT + Gate 1` (`lp-jwt`)** (shows `active_token_scopes` matching the signed-in role).

### Stage `05` — OpenFGA ARAD Tuples & Okta Manager Sync (`done`)
Added the OpenFGA ReBAC authorization model (`fga/model/*.fga`), SDK client with Redis check caching and fail-closed `503` handling, `scripts/seed_fga.py` loader, and `B9` Okta `manager`/`department` sync.
Replaced Python admin/visibility checks in inventory, scanning, governance, cost, and portfolio with OpenFGA Gate 2 checks (`sync_check` / `sync_list_objects`).
- **Linked note:** [[Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync]]
- **Monitor verify:** **`Home`** → **`Review Verify`** (`openfga_runtime.mode` shows SDK vs memory) and **`Live Preview`** → **`OpenFGA Gate 2` (`lp-fga`)**; open **Inventory** / **Cost** in `:5173` and verify `#boxTerm` + `lp-fga` reflect tuple-filtered visibility.

### Stage `05.5` — OpenFGA `D-1`–`D-5` Hardening & Review Follow-Ups (`code done` · branch `feat/fga-d1-d5-model`)
Implemented Nawaz's 21 Dec OpenFGA decisions (`D-1`–`D-5`), all 5 backend issues (`Issues 1`–`5`), and the 4 follow-ups (`OPENFGA_API_TOKEN`, `C3` deleted `auth_compat.py`, safe `env="dev"` default, Playwright `/__e2e/*` isolation).
Removed `_ensure_local_fga_seeded`, enforced strict duplicate/missing conflict checks in `InMemoryFGABackend`, added `ConflictOptions(IGNORE)` + OpenFGA-before-DB writes, login tuple sync (fail-closed `503`), Gate 2 on `/unclaimed` & `/managers`, OpenFGA admin alerts, and deleted `require_role`.
- **Linked note:** [[Vishal - Decisions and Work Plan (21 Dec 2026)]]
- **Commits on `feat/fga-d1-d5-model`:** `7547f07` *(Step 1, pushed — awaiting B3 review)* · `5df26ad` *(Issues 1 & 3, pushed)* · `c4bea57` *(Issue 4, pushed)* · `61ca8c7` *(Issue 2, local)* · `ae913b2` *(Issue 5 & `D-3`, local)* · `1a9b5aa` *(follow-ups, local)*.
- **Monitor verify:** *(Once Docker Desktop is running with `arad-redis` + `openfga`)*
  - **`Home` → `Review Verify`:** confirm `openfga_runtime.mode` is real SDK (with empty `OPENFGA_API_TOKEN` locally) and legacy `/api/auth/*` routes return `404`.
  - **`Live Preview` → `OpenFGA Gate 2` (`lp-fga`) & `Edge Guard` (`lp-edge`):** verify login updates tuples (`#boxTerm` shows `/auth/dev-login` or `/auth/callback`), stopping `openfga` returns `503` (no new Redis session), and `/v1/inventory/apps/unclaimed` / `/managers` require `platform:arad#member`.
  - **Register / Transfer failure check:** forced OpenFGA `503` leaves **`Database & Redis` → `DB: applications`** unchanged (`discovered` / old owner).

---

## Remaining / Pending Work

| Item | Status | Notes / Dependency |
| :--- | :--- | :--- |
| **B3 review (`7547f07`)** | `awaiting Nawaz` | Unlocks **Bhuvan's** `seed_fga.py --dry-run` on EKS before loading |
| **Real OpenFGA check + PR → `dev`** | `pending Docker` | Start Docker Desktop, run `fga model test`, verify Steps 1–5 live, open PR |
| **Terraform cleanup after `C3` (`1a9b5aa`)** | `ping Bhuvan` | Remove `http://localhost:8000/api/auth/callback` from `infra/terraform/okta/locals.tf` |
| **B5** — Postgres test suite + CI job | `pending` | New branch off `dev-vishal` |
| **B10** — MCP M2M (`application` principal) | `pending` | Live test needs Bhuvan's AWS Secrets Manager secret (`arad/dev/okta/clients/mcp-server`) |
| **B6** — Snyk adapter | `pending` | New branch off `dev-vishal` |
| **B7** — Backstage ownership | `blocked` | Needs `BACKSTAGE_TOKEN` |
| **B8** — Cost Explorer | `blocked` | Needs `P6` |
