---
title: Nexus HOV End-to-End Lab — Overview
learner: Vishal Agnihotri
branch: vishal/lab-session
score_file: lab/scores/vishal.md
arad_repo: c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework
hov_repo: c:\sasivan\Project\ARAD\hov-apis
concepts: 1-13
status: completed
summary_score: 55/65 across all 13 concepts passed
tags:
  - arad
  - hov-lab
  - nexus
  - overview
---
	
# Nexus HOV End-to-End Lab — Overview

> [!info] Workspace & Progress Summary (Vishal Agnihotri · Branch `vishal/lab-session`)
> - **Score Summary:** **55/65** across all **13 passed** concepts (`5×5/5`, `6×4/5`, `2×3/5`, zero skipped, zero failed) — synced with `lab/scores/vishal.md`.
> - **Reference Codebase (HOV):** `c:\sasivan\Project\ARAD\hov-apis`
> - **Target Codebase (ARAD):** `c:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework`
> - **System Architecture Diagram:** `c:\sasivan\Project\ARAD\Nexus\Nexus_HOV_System_Architecture_v26.html`
> - **Backend Reconstruction Plan (Week 2+):** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]

---

## Master Progress Table (Concepts 1–13)

|   # |   Day / Part   | Concept Page                                                                        | Quiz Status | Score | Attempts | ARAD Rework Mapping                                                  |
| --: | :------------: | ----------------------------------------------------------------------------------- | ----------- | ----: | -------: | -------------------------------------------------------------------- |
|   1 | Day 1 · Part A | [[Concept 01 - The map\|The map]]                                                   | `passed`    | `4/5` |        1 | `B1` (layout, `APP_TYPE`, `/v1`)                                     |
|   2 | Day 1 · Part A | [[Concept 02 - Okta as HOV sets it up\|Okta as HOV sets it up]]                     | `passed`    | `5/5` |        1 | `P1` (Okta org/Terraform; context for `B2`, `B9`, `B10`)             |
|   3 | Day 1 · Part A | [[Concept 03 - Human login through the BFF\|Human login through the BFF]]           | `passed`    | `4/5` |        1 | `B2` (PKCE login via BFF)                                            |
|   4 | Day 1 · Part A | [[Concept 04 - The BFF session\|The BFF session]]                                   | `passed`    | `5/5` |        1 | `B2` (Redis token store, refresh lock, logout), `B12`, `P2`          |
|   5 | Day 1 · Part A | [[Concept 05 - Machine login (M2M)\|Machine login (M2M)]]                           | `passed`    | `5/5` |        1 | `B10` (M2M clients: MCP, Backstage, CI), `B2`                        |
|   6 | Day 2 · Part B | [[Concept 06 - The token check in every API pod\|The token check in every API pod]] | `passed`    | `4/5` |        1 | `B1`, `B2` (JWT validation & middleware)                             |
|   7 | Day 2 · Part B | [[Concept 07 - OpenFGA\|OpenFGA]]                                                   | `passed`    | `4/5` |        1 | `B3`, `B4` (FGA model & tuple wiring)                                |
|   8 | Day 2 · Part B | [[Concept 08 - The two-gate model\|The two-gate model]]                             | `passed`    | `4/5` |        1 | `B4` (scope gate + FGA gate)                                         |
|   9 | Day 2 · Part B | [[Concept 09 - Giving and removing access\|Giving and removing access]]             | `passed`    | `3/5` |        1 | `B4` (tuple writes on register/claim/transfer)                       |
|  10 | Day 3 · Part C | [[Concept 10 - Controller, service, data\|Controller → service → data]]             | `passed`    | `5/5` |        1 | `B1` (per-domain layout; ARAD keeps Postgres)                        |
|  11 | Day 3 · Part C | [[Concept 11 - The frontend\|The frontend]]                                         | `passed`    | `4/5` |        1 | `F1`, `F2`, `F3`, `F6` (shadcn, TanStack, Redux) + `B1`/`B2` handoff |
|  12 | Day 3 · Part C | [[Concept 12 - Cross-cutting concerns\|Cross-cutting concerns]]                     | `passed`    | `3/5` |        1 | Audit in Postgres + `B1` (`errors`, `telemetry`, `middleware`)       |
|  13 | Day 3 · Part C | [[Concept 13 - Shipping it\|Shipping it]]                                           | `passed`    | `5/5` |        1 | `P2`, `P3`, `P4` (`APP_TYPE` image, Kustomize, CI; needs `B1`)       |

---

## Curriculum Map: Parts A, B & C (Links & Descriptions)

### Day 1 — Wed 2 Dec · Part A: Authentication (*"Who is Maria?"*)
Covers edge routing, single-image multi-pod architecture, Okta Terraform setup, BFF PKCE login, Redis session management, and M2M client credentials:

1. **[[Concept 01 - The map]]** (`passed` · `4/5`) — End-to-end Nexus HOV traffic path (`Route 53` → `AWS WAF` → `CloudFront/S3` → internal `ALB` → `BFF` → `EKS API pods`), how `APP_REGISTRY` / `APP_CONFIGS` launches 16 apps (`bff` `/health`, `extended_support` `/v1/es/health`, others `/v1/<app_key>/health`) from one image using `APP_TYPE`, and separating AuthN vs AuthZ vs data layers.
2. **[[Concept 02 - Okta as HOV sets it up]]** (`passed` · `5/5`) — Custom Okta Authorization Server (`aud = api://veriskcloudservices-<env>`), custom scopes (`accounts:read`, `uhe:write`, etc.), Okta groups pushed into JWT `groups` claim (`PlatformAdmins`, `InfraAdmins`, `HOV_DEV_Admin`, etc.), Terraform resource wiring in `infra/terraform/`, and PKCE vs M2M app registrations.
3. **[[Concept 03 - Human login through the BFF]]** (`passed` · `4/5`) — Complete `/auth/login` → Okta `/authorize` (`S256` PKCE + `state` + `nonce`) → `/auth/callback` → code exchange → `bff.sid` HttpOnly/SameSite=Lax cookie flow, plus `validate_return_to` open-redirect protection (`12 passed in 2.22s`).
4. **[[Concept 04 - The BFF session]]** (`passed` · `5/5`) — How the BFF stores Okta tokens encrypted/server-side in Redis (`nexus:dev:bff:token:{sid}` vs `session:{sid}`), distributes concurrent refresh safety via a Redis lock (`redis.set(..., nx=True, px=...)`), keeps zero tokens in browser JS, and handles `/auth/logout` (`20 passed in 1.99s`).
5. **[[Concept 05 - Machine login (M2M)]]** (`passed` · `5/5`) — How non-human callers (MCP, Backstage, CI scripts) authenticate directly with Okta `client_credentials` (no BFF, no cookies, `sub = <client_id>@clients`, `scp` scopes without human email/groups) and how API pods accept both human and M2M JWTs uniformly.

---

### Day 2 — Thu 3 Dec · Part B: Authorization (*"What may Maria do?"*)
Covers inside-the-pod security, OpenFGA relationship-based access control, two-gate enforcement, and live tuple lifecycle updates:

6. **[[Concept 06 - The token check in every API pod]]** (`passed` · `4/5`) — Starlette reverse middleware registration order (`OTel` → `ServerError` → `CORS` → `ProxyHeaders` → `RequestTracking` → `RetryAfterHeader` → `SlowAPI` → `FGAAuthMiddleware`), in-process `RS256` JWKS verification (`10 passed in 1.25s`), `webflow` vs `m2m` principal resolution, and `401` vs `403` vs `503` (`Retry-After: 1`) behavior.
7. **[[Concept 07 - OpenFGA]]** (`passed` · `4/5`) — OpenFGA ReBAC schema (`user`, `group`, `platform`, `account`, `pipeline`, `organization`, `app_config`), computed relations & tuple-to-userset traversal (`viewer` from `group#member` or `platform#admin`), Postgres store persistence, and ADR-002 rationale vs OPA (`fga` CLI + Docker commands documented).
8. **[[Concept 08 - The two-gate model]]** (`passed` · `4/5`) — Defense-in-depth enforcement: **Gate 1** (`require_scope(["..."])` route dependency checking token `scp` with `PlatformAdmin` bypass; `10 passed in 0.55s`) paired with **Gate 2** (`get_accessible_account_ids(request)` filtering queries/mutations by OpenFGA tuples or `*` unrestricted access).
9. **[[Concept 09 - Giving and removing access]]** (`passed` · `3/5`) — How platform admins grant/revoke access (`POST /v1/lifecycle/...` and BUGI member mutations): atomic Okta group + OpenFGA tuple updates, cache invalidation, and fail-closed compensation (`49 passed` in `test_okta_group_client.py`, `tests/usermgmt` green).

---

### Day 3 — Fri 4 Dec · Part C: Accounts Page, Cross-Cutting & Shipping
Covers a real API slice end-to-end, React 19 UI architecture, cross-cutting observability/flags/audit/errors, and containerized CI/GitOps delivery:

10. **[[Concept 10 - Controller, service, data]]** (`passed` · `5/5`) — Domain 4-file layout (`controller.py`, `service.py`, `models.py`, `schema.py`) + `schemas/dynamodb/registry.json`, tracing `GET /v1/accounts` through `create_resource_router` (`parse → params_hook → pre_dispatch → fetch → envelope → post_shape`), Gate 2 `account_id` injection, and Redis `MGET` `AccountsDetailCache` (`tests/accounts` green).
11. **[[Concept 11 - The frontend]]** (`passed` · `4/5`) — React 19 + Vite + Tailwind v4 SPA: `BffAuthProvider` (`GET /auth/me` via same-origin relative axios `BFF_BASE_URL = ""`, `accessToken: null`), `RequireAuthAndRole` & `FeatureRoute` (UX guards only), **TanStack Query** (`useAccountStats`, `useAccountsSchema`) vs **Redux Toolkit** (`userInfoSlice`, `flags`, plus legacy `accountsSlice`), and `ui/patterns/DataTable` (TanStack Table + shadcn primitives) + TanStack Form (`useAppForm`).
12. **[[Concept 12 - Cross-cutting concerns]]** (`passed` · `3/5`) — Fire-and-forget audit pipeline (`emit_audit_event()` → EventBridge → SQS+DLQ → Lambda → DynamoDB 365d TTL; mutations only, `I99475` actor normalization), OpenFeature + AppConfig (`is_feature_enabled()` vs `GET /v1/flags`), `RequestTrackingMiddleware` + OTel (`FastAPIInstrumentor` → X-Ray & AMP), and universal RFC 9457 `application/problem+json` error envelopes (`179 passed in 2.03s`).
13. **[[Concept 13 - Shipping it]]** (`passed` · `5/5`) — Single multi-stage `Dockerfile` (`deps-api`, `deps-chat`, `deps-mcp`, plus 4 `--target` runtime images switched by `APP_TYPE`), Kustomize (`base/` → `overlays/{dev,qa,prod}`, rendered cleanly via `kubectl kustomize`), Flux GitOps (`gotk-sync`, `ImagePolicy`, `suspend: true` in dev, `prune: false` initially in prod), CI + `-skip.yml` companion workflows + `promote.yml`, and FastMCP (`runtime-mcp`, port `8000`).

---

## Pre-Lab Environment & Verification Summary

- **Verified CLIs:** `uv` (`0.12.7`), `node` (`v24.19.0`), `docker` (`29.9.2`), `kubectl` (`v1.36.1`), `Kustomize` (`v5.8.1`), `ruff` (`0.14.14`), `ty` (`0.0.43`).
- **Pending Local Install (Optional):** `fga` CLI (Concept 7 local model tests); `hov-apis/src/frontend/node_modules` left uninstalled (`~695 MB`).
- **Verified Local Runs:**
  - `tests/bff` (`100%`), `test_controller_login_return_to.py` (`12 passed`), `test_token_refresh.py` + `test_controller_logout.py` (`20 passed`)
  - `test_jwt_validator.py` (`10 passed`), `test_scope_validator.py` (`10 passed`)
  - `tests/usermgmt` (`100%`, 1 skipped snapshot), `test_okta_group_client.py` (`49 passed`), `tests/accounts` (`100%`, 1 skipped snapshot)
  - `tests/audit` + `tests/flags` + `tests/shared/test_telemetry.py` (`179 passed, 1 warning in 2.03s`)
  - `kubectl kustomize infra/kubernetes/overlays/dev`: cleanly rendered `21` Deployments, `22` Services, `7` ConfigMaps, `4` Ingresses, `3` SecretProviderClasses, `2` Jobs, `2` PVCs.
  - `uv run ruff check core/telemetry.py core/exceptions.py services/mcp/main.py`: `All checks passed!`

---

## ARAD Rework Action Matrix & Documentation Drift

### Vishal's Key Ownership & Cross-Team Dependencies (`REWORK.md`)
| Item | Summary & Lab Connection | Key Dependencies |
|---|---|---|
| **`B1`** | Restructure backend into `core/`, `api/<domain>/`, `services/`, `APP_TYPE`, `/v1/<domain>/...`, `openapi.snapshot.json`, universal RFC 9457 `problem+json` | With Nawaz; **unblocks Aneesh (`F2` OpenAPI codegen) & Bhuvan (`P2` Compose/Dockerfile)** |
| **`B2`** | BFF pod + Okta PKCE + Redis session store/refresh lock + `/auth/me` (`accessToken: null`) | Builds on Concepts 2–6; feeds Aneesh (`F6` `userInfoSlice`) |
| **`B4`** | OpenFGA tuple writes on app register, claim & transfer; replace `visible_apps` | Inventory half (Vishal) + Governance half (Nawaz) |
| **`B7` / `B8` / `B9`** | Backstage adapter (`B7`), AWS Cost Explorer (`B8`), Okta groups/manager sync (`B9`) | `B7`/`B8` Sprint 1; `B9` Week 4 |
| **`B12`** | Security hardening (CORS allowlist, custom CSRF header, trusted proxies) | Coordinate CSRF header with Aneesh (`axios.ts`) |

### `ARAD-Control-Plane-Rework` `.md` Files Needing Updates During Rework
1. **`CLAUDE.md`:** Update Cognito auth refs → Okta + BFF + OpenFGA; update React+CSS → Tailwind + shadcn/ui + TanStack Query/Table/Form + Redux Toolkit (`D11`); update `/api/v1` → `/v1`.
2. **`README.md` & `PLAN.md`:** Update local setup (`docker compose up` via `P2`, Okta Terraform via `P1` instead of Cognito Terraform), layout (`core/`, `api/<domain>/`, `services/`), and `P4` CI checks (`fga model test`, Snyk, `ty`).
3. **`docs/ASSUMPTIONS.md` & `REWORK.md`:** Mark resolved Cognito/SQLite assumptions once `B1`/`B2`/`P1` land; locate/clarify missing **`OPEN_QUESTIONS_FOR_MANAGER.md`** (`REWORK.md:5, 270`); document universal RFC 9457 `application/problem+json` in `B1`.

---

## End-of-Lab Checklist
- [x] Walkthrough of Concepts 1–13 completed with hands-on checks, self-contained primers, and ARAD analysis
- [x] Quizzes recorded in Obsidian & `lab/scores/vishal.md` (**55/65** across all **13** concepts passed)
- [x] Review missed questions: `1.1`, `3.3`, `6.4`, `7.3`, `8.5`, `9.3`, `9.4`, `11.3`, `12.1`, `12.4`
- [ ] **Week 1 Afternoon Task (`REWORK.md:252`):** Create Snyk account & run Snyk on all 4 apps in `demo-apps/`
- [ ] Prepare 15-min Friday recap covering `B1`, `B2`, `B4` (inventory), `B7`, `B8`, `B9`, `B12`
- [ ] Commit **only** `lab/scores/vishal.md` on branch `vishal/lab-session`, push, and open a PR into **`dev`** (never `main`)
