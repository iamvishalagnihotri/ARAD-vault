---
title: ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)
project: ARAD-Control-Plane-Rework
reference_repo: hov-apis/src/backend
owner: Vishal Agnihotri
updated: 2026-12-21
branch_strategy: "Separate feature branch per task; merge into dev-vishal only after approval"
linked_overview: "[[Nexus HOV End-to-End Lab — Overview]]"
linked_decisions: "[[Vishal - Decisions and Work Plan (21 Dec 2026)]]"
tags:
  - arad
  - reconstruction-plan
  - hov-alignment
  - backend
  - openfga
---

# ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)

> [!info] Context, Ownership & Linked Vault Documents
> - **Source of Truth (21 Dec 2026):** Integrated with **[[Vishal - Decisions and Work Plan (21 Dec 2026)]]** (from Nawaz). Read both documents together when executing Steps 1–8 below.
> - **Branch & PR Rule:** Create a separate feature branch per task; merge into `dev-vishal` **only after approval**. Open a PR into `dev` once **Steps 1–4** pass against the real OpenFGA Compose service.
> - **Reference Codebase (`HOV`):** `c:\sasivan\Project\ARAD\hov-apis\src\backend` *(read-only reference)*
> - **Target Codebase (`ARAD`):** `c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework` (`dev-vishal` at `a1136b7`)
> - **Completed Stage Logs:** [[Stage 00 - Pre-Flight & B1 Freeze Lock]] · [[Stage 01 - Core Infrastructure & APP_TYPE]] · [[Stage 02 - Domain Migration & v1 OpenAPI Lock]] · [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]] · [[Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF]] · [[Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync]]
> - **Review Logs:** [[B2 Review - Decisions for Vishal (Stages 3–4)]] · [[Local Running Bug]] · [[Review Follow-up - X1, OpenFGA & BFF Compat]] · [[Vishal - Decisions and Work Plan (21 Dec 2026)]]
> - **Commands & Local Runbook:** [[ARAD Commands & Local Runbook]]

---

## Master Stage & Sub-Stage Map

| Stage | Sub-Stages | Dedicated Vault Log | Branch (`off dev-vishal`) | Track & `REWORK.md` IDs | Status | Core Gate / ARAD Ideology Check |
| ----: | ---------- | -------------------------------------------------------- | -------------------------------------------------------------------- | -------------------------------------------------------- | ----------- | ----------------------------------------------------------------------------------------------------------- |
| **0** | `0A`–`0B` | [[Stage 00 - Pre-Flight & B1 Freeze Lock]] | `dev` (`.gitignore` tidy) | `D12` freeze prep | `done` | `536 passed, 6 skipped`, Ruff clean, `1` Alembic head, `224` `/api` refs mapped |
| **1** | `1A`–`1D` | [[Stage 01 - Core Infrastructure & APP_TYPE]] | `feat/b1-backend-restructure` | **Nawaz + Vishal:** `B1` Part 1 (`D10`) | `done` | `core/` skeleton, `Settings(_env_file=None)`, `APP_TYPE`, universal RFC 9457, `create_app` DI preserved |
| **2** | `2A`–`2D` | [[Stage 02 - Domain Migration & v1 OpenAPI Lock]] | `dev-vishal` | **Vishal + Nawaz:** `B1` Part 2 (`F2`/`P2` unblock) | `done` | All 5 domains on `/v1`, typed `models.py`, updated `openapi.snapshot.json`, `536+` tests & E2E green |
| **3** | `3A`–`3C` | [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]] | `dev-vishal` | **Vishal:** `B2` Part 1 (`D8`) | `done` | Zero tokens in browser JS; Redis `SET NX` refresh lock + Lua unlock; `/auth/me` + `AUTH_MODE=dev` gated |
| **4** | `4A`–`4C` | [[Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF]] | `dev-vishal` | **Vishal:** `B2` Part 2 + `B12` | `done` | `RS256` JWKS verification (`401`/`503`); `require_scope` on all `/v1/*`; CSRF header returns `403`; `566 passed` |
| **5** | `5A`–`5D` | [[Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync]] | `dev-vishal` (`feat/p2-openfga` merged `9b7b098`) | **Vishal + Bhuvan:** `B3`, `B4` inv, `B9`, `P2` OpenFGA | `done` | Real OpenFGA SDK in Compose (`"OpenFGA SDK client initialized"`), `32` tuples seeded, `598 passed`, Ruff clean |
| **5.5** | `Step 1`–`5` | [[Vishal - Decisions and Work Plan (21 Dec 2026)]] | `feat/fga-d1-d5-model` → separate branches per step | **Vishal:** `D-1`–`D-5`, Issues 1–5, `D-3` (Nawaz `B3` review) | `next` | `user.manager` read-only, `platform.viewer`, `on_duplicate`/`on_missing`, OpenFGA-before-DB, remove `_ensure_local_fga_seeded`, login tuple sync, Gate 2 leftovers; PR to `dev` after Steps 1–4 |
| **6** | `6A`–`6D` | [[Stage 06 - Postgres, Snyk, MCP & Compose Integration]] | `feat/b5-postgres` · `feat/b6-snyk` · `feat/b10-mcp` · `feat/b11-rw` | **Vishal (taken over):** `B5`, `B10`, `B6` · **Nawaz:** `B4` gov, `B11` (`D7`) · **Bhuvan:** `P3`–`P4` | `not_started` | `alembic upgrade head` + full pytest on Postgres CI; Okta M2M HTTP MCP; Snyk adapter with recorded JSON; `P3` K8s |
| **7** | `7A`–`7B` | [[Stage 07 - Sprint 1 Backstage & AWS Cost Explorer]] | `feat/b7-backstage-catalog` · `feat/b8-cost-explorer` | **Vishal:** `B7`, `B8` (`D1`, `D4`, `D13`) | `not_started` | Live Backstage catalog (`register_app` + `catalog_ref`) & `arad-app` Cost Explorer (`P6`) behind fallbacks |

---

## 1. Completed Foundation (`dev-vishal` at `a1136b7`)

- **Core, `/v1/*` Domains & Contract Lock (`B1`):** All 5 domains (`inventory`, `scanning`, `governance`, `cost`, `portfolio`) run under `/v1/*` with `APP_TYPE=api|bff`, RFC 9457 errors, and typed Pydantic models.
- **BFF, Okta PKCE, Redis & CSRF (`B2`, `B12`, `X1`, `X3`):** Browser tokens isolated in Redis with `SET NX` refresh locking + Lua unlock; `X-CSRF-Token` enforced; `origin/feat/x1-frontend-bff` merged; redundant `/api/*` `compat_router` removed.
- **Real OpenFGA in Compose (`P2`, `feat/p2-openfga`):** `openfga-postgres`, `openfga-migrate`, `openfga` (`v1.15.1`, `:8080` API + `:3000/playground`), `scripts/fga_bootstrap.sh`, and `scripts/seed_fga.py` are merged and verified live (`"OpenFGA SDK client initialized"`, `32` starting tuples seeded, `598 passed, 6 skipped`, Ruff clean).

---

## 2. Active OpenFGA Decisions (`D-1`–`D-5`)

Full detail in [[Vishal - Decisions and Work Plan (21 Dec 2026)]]:

- **`D-1` — Manager Scope (Read Team, Write Own):**
  - Managers can **read** apps they own, sponsor, or that are owned by their **direct reports** (`user.manager` + `manager from owner` — read-only, never in write rules).
  - Managers can **change** (scan, promote, edit cost) only apps they **own or sponsor**.
  - Remove `manager from parent_bizunit` from `arad_app.can_read`, `can_write`, and `can_update_cost`.
  - Update `fga/model/core.fga.yaml` to assert: manager can read direct report's app, cannot write it, and cannot read another team's app in the same business unit.
  - Note in the PR whether `bizunit.manager` is removed or kept unused with a comment.
- **`D-2` — Drop Implicit Manager-as-Sponsor:** Only the explicit sponsor named at Register (or approved transfer) gets `sponsor` write access.
- **`D-3` — Cost Notifications:** Keep `/v1/cost/notifications` and `/{id}/read` filtered to the caller's own notifications (documented as deliberate). Update admin alert (`api/cost/notifications.py:88`) to list `admin` of `platform:arad` from OpenFGA instead of `users.role`.
- **`D-4` — Starting Facts (`scripts/seed_fga.py`):** Keep `F1`–`F5`, `F7`–`F13`. **Drop `F6`** (`bizunit.manager`). Add **`F14`** (`user:<manager>` is `manager` of `user:<person>`) and **`F15`** (each `data_owner` is `viewer` of `platform:arad`). Never load "every data owner sponsors every app" or "owner's manager is a sponsor". Bhuvan runs `seed_fga.py --dry-run` before EKS.
- **`D-5` — Data Owner Read-Only Portfolio View:** Add `viewer` relation on `platform`, included in `arad_app.can_read` only (not `can_read_audit`). Leadership stays `reader` (portfolio + audit).

---

## 3. Active Work Order (Steps 1–8)

1. **Step 1 — Rule Book + Loader (`D-1`, `D-2`, `D-4`, `D-5`):**
   - Update `fga/model/*.fga`, `fga/model/core.fga.yaml` (`fga model test`), and `scripts/seed_fga.py` (`F6` dropped, `F14` & `F15` added).
   - Send to Nawaz for **`B3` review** before building Steps 2–4 on top of it.
2. **Step 2 — Issues 1 & 3 (Idempotent Writes & OpenFGA-Before-DB):**
   - **Issue 1:** Use `on_duplicate="ignore"` and `on_missing="ignore"` *(verified supported in `openfga-sdk 0.11.0`)*; `register_app` writes only `owner`, `sponsor`, `parent_bizunit` and deletes `discovered_viewer` (same pattern for `claim` and `transfer`).
   - **Issue 3:** For `register`, `claim`, and `transfer`, write OpenFGA **before** DB commit; if DB commit fails, delete just-written facts. Keep `seed_fga.py` runnable as a repair job. Add failure-injection test.
3. **Step 3 — Issue 4 (Remove `_ensure_local_fga_seeded`):**
   - Delete `_ensure_local_fga_seeded` (`api/inventory/service.py:74-128`) and all callers.
   - Make `InMemoryFGABackend` reject duplicate writes and missing deletes like real OpenFGA.
   - Seed tests using `build_desired_tuples` (`scripts/seed_fga.py`) as the single source of truth.
   - Add a small CI test set running against the real OpenFGA Compose service.
4. **Step 4 — Issue 2 (Login Tuple Sync):**
   - In `_sync_okta_user` (and dev login), reconcile the user's OpenFGA tuples on every login (add missing, remove stale): `platform:arad#member` (active), `admin` (`platform_admin`), `reader` (`leadership`), `viewer` (`data_owner`), `bizunit:<unit>#member`, and `user:<person>#manager` (`F14`).
   - Fail closed (refuse login) if OpenFGA is unreachable.
5. **Step 5 — Issue 5 & `D-3` (Remaining B4 Leftovers):**
   - Add Gate 2 (`platform:arad#member`) on `/v1/inventory/apps/unclaimed` and `/v1/inventory/managers`.
   - Replace role lookups with OpenFGA for sponsor-must-be-manager (`inventory/service.py:188`), managers list (`inventory/controller.py:132`), and admin alert (`cost/notifications.py:88`).
   - Delete unused `require_role` (`services/auth/deps.py:32`).
   - *PR checkpoint: open a PR into `dev` once Steps 1–4 pass on real OpenFGA.*
6. **Step 6 — `B5` (Postgres Test Suite + CI):**
   - Run the full test suite against Compose's `postgres`, fix any SQLite-only issues, verify `alembic upgrade head`, and add a Postgres CI job.
7. **Step 7 — `B10` (MCP Machine Login):**
   - Okta `client_credentials` token with `application` principal in OpenFGA (client secret in AWS Secrets Manager `arad/dev/okta/clients/mcp-server`).
8. **Step 8 — `B6`, `B7`, `B8`:**
   - **`B6` (Snyk):** `SnykScanner` (Open Source + Code) behind `Scanner` ABC with recorded JSON fixtures; keep Trivy/Semgrep fallbacks.
   - **`B7` (Backstage):** `api/services/backstage.py`, `backstage_url`/`backstage_token`, `sync_repos` calling `register_app` with `actor="backstage-sync"`, Alembic `catalog_ref`, remove `PLAN` from `scripts/seed_apps.py`.
   - **`B8` (Cost Explorer):** Daily `arad-app` tag adapter (`boto3`), synthetic fallback for tests/offline *(waits on Bhuvan's `P6`)*.

---

## 4. Team Ownership Summary

| Owner | Scope |
| :--- | :--- |
| **Vishal** | Steps 1–5 (`D-1`–`D-5`, Issues 1–5), **`B5`**, **`B10`**, **`B6`**, **`B7`**, **`B8`** |
| **Nawaz** | **`B3`** rule-book review, **`B4` governance half** (approver tuples, `can_decide`, exceptions, portfolio/audit reads); **`B11`** waits on manager (`D7`) |
| **Bhuvan** | **`seed_fga.py --dry-run`** before EKS, **`P3`** (`feat/p3-k8s-full`), **`P4`**, **`P6`**–**`P9`** |
| **Aneesh** | **`F1`**, **`F2`**, **`F6`**, **`F3`**, **`F4`**, **`F5`** |
