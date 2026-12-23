---
title: Tomorrow 12 PM Walkthrough — Vishal Backend Speaker Draft
date: 2026-12-23
branch: feat/fga-d1-d5-model (1a9b5aa)
base_branch: dev-vishal (2dbfc0e)
monitor_url: http://127.0.0.1:5175
tags:
  - arad
  - discussion
  - walkthrough
  - backend
  - openfga
---


> [!tip]  Call
> - Keep **two windows side-by-side**:
>   - **Window A (Real App):** [http://localhost:5173](http://localhost:5173)
>   - **Window B (Live Monitor):** [http://127.0.0.1:5175](http://127.0.0.1:5175) → **`Live Preview`** tab
>   - **Window C (Optional OpenFGA UI):** [http://localhost:3000/playground](http://localhost:3000/playground) *(Store `01MABV3NTB80AN69MRZE8S6M37`, Model `01MAEKRR2PTH2PS4H8FMT4XKVW`)*
> - Narrate each section below while clicking the matching box in **`Live Preview`** so **Bhuvan** and **Aneesh** see the live JSON state, JWT claims, Redis session, OpenFGA tuples, and `#boxTerm` requests.

---

## 0. Call Flow & Handoffs

1. **Bhuvan** — Okta setup (users, groups, auth server, scopes, policies, human vs M2M login), why BFF/Redis/OpenFGA exist, Terraform (Okta + AWS EKS/RDS/Redis/S3/Secrets Manager/VPC/ALB/NAT/SNS), and how `APP_TYPE` selects pods.
2. **Vishal (You)** — All APIs, API standards, who can access what, **Groups → Role → Scope → OpenFGA** mapping, **one live end-to-end request flow**, every feature, and Stage `5` / `5.5` hardening.
3. **Aneesh** — Questions & alignment on backend contracts (`/auth/me`, CSRF header, `/v1/*` routes, error shape) so frontend changes are effortless.

---

## 0.5. Monitor Reference Map (`http://127.0.0.1:5175`)

Use this cheat sheet during the call to jump straight to the right box in **`arad-live-monitor`**:

| Tab / Area | What to Click | Exact Box / ID | What It Shows Live |
| :--- | :--- | :--- | :--- |
| **`Home`** | Row 1 (Auth) | `Sign In` · `GET /auth/me` · `Website (:5173)` · `Logout` | Starts session, reads `/auth/me`, opens SPA, clears Redis |
| **`Home`** | Row 2 (Domains) | `Inventory` · `Scanning` · `Governance` · `Cost` · `Portfolio` | Calls `/v1/*` domain routes and expands Level 3 action buttons |
| **`Home`** | Row 3 (Checks & Team) | `Stage 5.5` · `Review Verify` · `OpenFGA :8080` · `Playground :3000` · `K8s / Terraform` · `Backstage` · `Branches` | Live Stage `5.5` flags, `real OpenFGA SDK`, `C3` `404`, `38` tuples, `15` team branches |
| **`Live Preview`** | Auth & Stores | `lp-user` · `lp-spa` · `lp-edge` · `lp-bff` · `lp-okta` · `lp-redis` · `lp-otel` | Passkey status, SPA `:5173`, `401`/`403` history, BFF `:8000`, Okta PKCE, Redis session/JWT claims, OTel spans |
| **`Live Preview`** | `Gate 1/2` Row | `lp-jwt` · `lp-fga` · `lp-fga-srv` · `lp-fga-pg` | Active token scopes, Gate 2 checks, OpenFGA `:8080` (`01MAEKRR2PTH2PS4H8FMT4XKVW`), Playground `:3000` |
| **`Live Preview`** | `/v1/*` Row | `lp-inv` · `lp-scan` · `lp-gov` · `lp-cost` · `lp-port` | Exclusive glow on last click + DB counts + recent `/v1/*` requests |
| **`Live Preview`** | `Data / Infra` Row | `lp-db` · `lp-k8s` · `lp-bs` · `lp-branches` | `arad.db` counts, Bhuvan's K8s/Terraform (`locals.tf` check), Nawaz's Backstage/repos, all `origin/*` branches |
| **`Live Preview`** | Live Terminal | `#boxTerm` | Real-time LRU feed of every HTTP request (`[service] METHOD /path -> status`) |
| **`Database & Redis`** | Table Buttons | `users`, `applications`, `scans`, `findings`, `promotion_requests`, `cost_daily`, `audit_log` | Live rows in `arad.db` and keys in Redis `:6379` |
| **`Stage 1` / `Stage 4`** | Security Buttons | `API /v1/health` · `RFC 9457 Error` · `API 401 (No JWT)` · `CSRF 403` | Proves `200`, `problem+json`, `401`, and `403` live |

---

## 1. Quick

**What to say:**
> "Our backend runs as **one codebase** deployed in two modes using `APP_TYPE`:
> - **`APP_TYPE=bff` (`:8000`)** — handles browser login (Okta PKCE), holds tokens safely in **Redis**, gives the browser only a signed `bff.sid` cookie, enforces CSRF, and proxies `/v1/*` to the API with a Bearer JWT.
> - **`APP_TYPE=api` (`:8001`)** — never stores cookies or sessions. It checks **every** `/v1/*` request through **two gates**:
>   - **Gate 1 (JWT + Scopes):** *Is this token valid, and does it have the right `arad.*` scope?*
>   - **Gate 2 (OpenFGA ReBAC):** *Is this specific user allowed to do this action on this specific app/resource?*"

**Monitor cue:** Point at **`Live Preview`** left-to-right: `Engineer + Passkey` → `React SPA (:5173)` → `Edge Guard` → `ARAD BFF (:8000)` → `JWT + Gate 1` → `OpenFGA Gate 2` → `/v1/*` domain APIs → `SQLite / PG`.


---
![[Pasted image 20261223152940.jpg]]
## 2. API Standards We Follow

- **Versioned URLs:** All business endpoints live under **`/v1/<domain>/*`** (`inventory`, `scanning`, `governance`, `cost`, `portfolio`). Auth endpoints live **only** on the BFF (`/auth/*`). Legacy API-pod login (`auth_compat.py`) was deleted in **`C3` (`1a9b5aa`)**.
- **Contract-Locked OpenAPI:** `api/tests/openapi.snapshot.json` snapshots every route and response model. CI fails if an API shape changes unintentionally.
- **RFC `9457` `problem+json` Errors:** Auth/proxy/validation/OpenFGA errors return standard JSON (`type`, `title`, `status`, `detail`) instead of raw 500s.
- **Strict Security Defaults:**
  - `ENV` defaults to **`"dev"`** (not `"local"`). `AUTH_MODE=dev`, `DISABLE_AUTH=true`, localhost CORS, and in-memory OpenFGA are **only** allowed when `ENV=local`.
  - **CSRF (`BFFCSRFMiddleware`):** every mutating request (`POST`/`PUT`/`PATCH`/`DELETE`) requires `X-CSRF-Token` or `X-Requested-With`.
  - **Path Traversal Guard (`C3`):** BFF proxy blocks any `/v1/..` escape with `404` and strips upstream `Set-Cookie`.
  - **Fail Closed:** If OpenFGA is down, API checks **and** login return **`503`** (`Retry-After: 1`) instead of letting traffic through.
- **Observability:** Structured JSON logs + OpenTelemetry spans (`OTel & Audit` box) + `audit_log` rows for logins, registrations, scans, decisions, exceptions, and exports.

**Show in Monitor (`http://127.0.0.1:5175`):**
- **`Stage 1` tab** → click **`API /v1/health`** (`200 ok`) and **`RFC 9457 Error`** (`application/problem+json`).
- **`Stage 4` tab** → click **`API 401 (No JWT)`** and **`CSRF 403`**.
- **`Home` tab** → Row 3 → click **`Stage 5.5`** (`c3_auth_compat_deleted: true`, `safe_env_default_not_local: true`, `openfga_api_token_in_settings: true`, `require_role_removed: true`) and **`Review Verify`** (`compat_routes_removed: true`, `fga: real OpenFGA SDK`).
- **`Live Preview` tab** → click **`OTel & Audit` (`lp-otel`)** and **`Edge Guard` (`lp-edge`)** to show captured spans and `401`/`403` history.

---

## 3. Complete API Catalog

### A. BFF Auth & Proxy Routes (`APP_TYPE=bff` · `:8000`)

| Method | Path | Purpose | Auth / Notes |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Liveness check | Public |
| `GET` | `/auth/login` | Start Okta PKCE `S256` login | Public (round 1 asks `openid profile email offline_access groups`) |
| `GET` | `/auth/callback` | Exchange code, upsert user, sync OpenFGA tuples, silent `prompt=none` scope top-up | Public (fails closed `503` if OpenFGA is down; `403` if no ARAD role or inactive) |
| `GET` | `/auth/me` | Return current user, role, scopes, `business_unit`, `manager_email` | Session cookie `bff.sid` (never exposes tokens) |
| `POST` | `/auth/logout` | Revoke refresh token, delete Redis keys, clear cookie | `X-CSRF-Token` required |
| `GET` | `/auth/users` | List demo users | `ENV=local` + `AUTH_MODE=dev` only (`404` in OIDC) |
| `POST` | `/auth/dev-login` | Local sign-in minting a real signed dev JWT + syncing OpenFGA tuples | `ENV=local` + `AUTH_MODE=dev` + `X-CSRF-Token` |
| `ANY` | `/v1/{path:path}` | Proxy to API pod with Bearer JWT (blocks `..`, strips `Set-Cookie`) | Requires valid session; returns `502`/`504` on API outage |

### B. Control-Plane API Routes (`APP_TYPE=api` · `:8001` · **33 routes**)

*(Every route below except `/v1/health` requires a valid Bearer JWT + its Gate 1 `arad.*` scope. Gate 2 checks run via OpenFGA.)*

#### Inventory (`/v1/inventory`)
| Method | Path | Scope (Gate 1) | Purpose & Gate 2 Check |
| :--- | :--- | :--- | :--- |
| `GET` | `/v1/inventory/apps` | `arad.inventory:read` | List apps visible to caller (`admin`/`reader`/`viewer` see all registered; others via `list_objects(can_read)`) |
| `GET` | `/v1/inventory/apps/unclaimed` | `arad.inventory:read` | List discovered (unclaimed) repos (`platform:arad#member`) |
| `GET` | `/v1/inventory/apps/{app_id}` | `arad.inventory:read` | Single app detail (`can_read`, or discovered) |
| `POST` | `/v1/inventory/apps/{app_id}/register` | `arad.inventory:write` | Claim/register app (`can_register`; OpenFGA write **before** DB commit) |
| `GET` | `/v1/inventory/managers` | `arad.inventory:read` | Register dropdown directory (`platform:arad#member`) |
| `POST` | `/v1/inventory/admin/sync` | `arad.inventory:admin` | Discover GitHub repos by topic (`platform:arad#admin`) |

#### Scanning (`/v1/scanning`)
| Method | Path | Scope (Gate 1) | Purpose & Gate 2 Check |
| :--- | :--- | :--- | :--- |
| `GET` | `/v1/scanning/apps/{app_id}/dependencies` | `arad.scanning:read` | Detected libraries & connected systems (`can_read`) |
| `GET` | `/v1/scanning/apps/{app_id}/findings` | `arad.scanning:read` | Vulnerabilities for an app (`can_read`) |
| `GET` | `/v1/scanning/apps/{app_id}/scans` | `arad.scanning:read` | Scan run history (`can_read`) |
| `POST` | `/v1/scanning/apps/{app_id}/scan` | `arad.scanning:write` | Queue manual scan (`can_write`: owner, sponsor, or admin) |
| `POST` | `/v1/scanning/admin/poll` | `arad.scanning:admin` | Poll all apps & PRs for new commits (`platform:arad#admin`) |

#### Governance (`/v1/governance`)
| Method | Path | Scope (Gate 1) | Purpose & Gate 2 Check |
| :--- | :--- | :--- | :--- |
| `GET` | `/v1/governance/apps/{app_id}/tier` | `arad.governance:read` | Tier 1/2/3 score, reasons & required approvals (`can_read`) |
| `POST` | `/v1/governance/admin/retier` | `arad.governance:admin` | Re-run tiering across all apps (`platform:arad#admin`) |
| `GET` | `/v1/governance/requests` | `arad.governance:read` | Promotion requests visible to caller |
| `GET` | `/v1/governance/requests/{request_id}` | `arad.governance:read` | Full promotion detail (gate state, findings, approvals) |
| `GET` | `/v1/governance/approvals` | `arad.governance:read` | Caller's approval inbox (admins also see unowned) |
| `POST` | `/v1/governance/approvals/{approval_id}/decision` | `arad.governance:write` | Approve/reject requirement (`can_decide`) |
| `POST` | `/v1/governance/findings/{finding_id}/exceptions` | `arad.governance:admin` | Grant time-boxed exception (`can_grant_exception`) |
| `POST` | `/v1/governance/exceptions/{exception_id}/revoke` | `arad.governance:admin` | Revoke active exception (`can_grant_exception`) |
| `POST` | `/v1/governance/requests/{request_id}/rescan` | `arad.scanning:write` | Re-scan promotion PR head (`can_write`) |

#### Cost (`/v1/cost`)
| Method | Path | Scope (Gate 1) | Purpose & Gate 2 Check |
| :--- | :--- | :--- | :--- |
| `GET` | `/v1/cost/showback` | `arad.cost:read` | Spend totals across visible apps (`visible_apps`) |
| `GET` | `/v1/cost/showback.csv` | `arad.cost:read` | Export showback CSV (audited) |
| `GET` | `/v1/cost/anomalies` | `arad.cost:read` | Cost spikes on visible apps |
| `POST` | `/v1/cost/anomalies/{anomaly_id}` | `arad.cost:write` | Update status/note (`can_update_cost`: owner, sponsor, admin) |
| `GET` | `/v1/cost/apps/{app_id}` | `arad.cost:read` | 60-day cost series & spikes for one app (`can_read`) |
| `POST` | `/v1/cost/admin/detect` | `arad.cost:admin` | Run anomaly detector now (`platform:arad#admin`) |
| `GET` | `/v1/cost/notifications` | `arad.notifications:read` | Caller's own notifications only (`D-3`, deliberate) |
| `POST` | `/v1/cost/notifications/{notification_id}/read` | `arad.notifications:write` | Mark own notification read (`D-3`, deliberate) |

#### Portfolio (`/v1/portfolio`)
| Method | Path | Scope (Gate 1) | Purpose & Gate 2 Check |
| :--- | :--- | :--- | :--- |
| `GET` | `/v1/portfolio/security/findings` | `arad.portfolio:read` | Portfolio-wide findings across visible apps |
| `GET` | `/v1/portfolio/security/findings.csv` | `arad.portfolio:read` | Export findings CSV |
| `GET` | `/v1/portfolio/policies` | `arad.portfolio:read` | Active tier/system/notification rules (`can_read_audit`) |
| `GET` | `/v1/portfolio/audit` | `arad.audit:read` | Paginated audit log (`can_read_audit`: admin or leadership only) |
| `GET` | `/v1/portfolio/admin/ping` | `arad.inventory:admin` | Admin probe (`platform:arad#admin`) |

*(Plus `GET /v1/health` — public liveness check.)*

**Show in Monitor (`http://127.0.0.1:5175`):**
- **`Home` tab → Row 1:** click **`Sign In`** → **`GET /auth/me`** → **`Logout`** (demonstrates BFF `/auth/*`).
- **`Home` tab → Row 2:** click **`Inventory`**, **`Scanning`**, **`Governance`**, **`Cost`**, **`Portfolio`** — each expands its Level 3 action buttons matching the `/v1/*` table above.
- **`Live Preview` tab → `/v1/*` row:** click **`lp-inv`**, **`lp-scan`**, **`lp-gov`**, **`lp-cost`**, **`lp-port`** — only the box hit by the last click glows, and `#boxTerm` prints the exact `METHOD /v1/... -> STATUS` line.

---

## 4. Groups → Role → Scopes → OpenFGA Mapping

> [!important] Key Mental Model for Aneesh & Bhuvan
> - **Okta groups decide your `arad.*` scopes** inside the BFF (`bff/service.py`). Every user must be in `ARAD-Dev-Control-Plane` **and** at least one role group below (no group = **`403 No ARAD role assigned`**).
> - **OpenFGA decides which specific apps/resources you can see or edit** (`fga/model/*.fga`).

| Okta Group | Internal Role | Scopes Granted (Gate 1) | OpenFGA Fact (Gate 2) | Can Do |
| :--- | :--- | :--- | :--- | :--- |
| `ARAD-Platform-Admin` | `platform_admin` | Login + Read + Write + **All Admin** (`inventory/scanning/governance/cost:admin`, `audit:read`) | `admin` on `platform:arad` | Everything: full portfolio, audit log, sync, poll, retier, exceptions, admin alerts |
| `ARAD-Leadership` | `leadership` | Login + Read + `arad.audit:read` *(no write)* | `reader` on `platform:arad` | Read-only across entire portfolio + audit log + policies |
| `ARAD-Data-Owner` | `data_owner` | Login + Read + `arad.governance:write` *(no audit)* | `viewer` on `platform:arad` (`D-5`) + `owner` on `system:*` | Read-only entire portfolio (no audit log) + approve promotions for own systems |
| `ARAD-Manager` | `manager` | Login + Read + Write *(no admin/audit)* | `member` on `platform:arad` + `manager` on direct reports (`F14`, `D-1`) | **See** own, sponsored, and direct reports' apps; **change** only apps they own or sponsor |
| `ARAD-Developer` | `developer` | Login + Read + Write *(no admin/audit)* | `member` on `platform:arad` + `owner` on own apps | See unclaimed apps + own apps; register, scan, and update cost on own apps |

*(M2M `mcp-server` client uses `application:<client_id>` as `reader` on `platform:arad` with read-only scopes — tracked under `B10`.)*

**Show in Monitor (`http://127.0.0.1:5175`):**
- **`Live Preview` → `JWT + Gate 1` (`lp-jwt`):** shows the signed-in user's exact `scp` / `active_token_scopes` list.
- **`Live Preview` → `Redis` (`lp-redis`):** shows `role`, `groups`, `business_unit`, `manager_email`, and decoded JWT claims (`sub`, `scp`, `aud`, `iss`).
- **`Live Preview` → `OpenFGA Gate 2` (`lp-fga`) & `OpenFGA :8080` (`lp-fga-srv`):** shows live model ID `01MAEKRR2PTH2PS4H8FMT4XKVW` and `38` tuples (click **`Playground :3000`** / `lp-fga-pg` to run live `user.manager` and `platform.viewer` checks).

---

## 5. Live End-to-End Request Flow (Demo Script for the Call)

Walk through **one request** live with Window A (`:5173`) and Window B (`:5175` `Live Preview`):

1. **Login (`Okta PKCE → BFF → Redis → OpenFGA`):**
   - Sign in on [http://localhost:5173](http://localhost:5173).
   - Explain: *"`/auth/login` sends PKCE `S256` with `openid profile email offline_access groups`. Okta calls `/auth/callback` (`http://localhost:8000/auth/callback`). BFF maps Okta groups → role, upserts the `users` row (with `department` & `manager_id`), **syncs OpenFGA tuples** (`Issue 2` — fails closed `503` if OpenFGA is down), does a silent `prompt=none` scope top-up, stores tokens in **Redis**, and returns an `HttpOnly` signed `bff.sid` cookie."*
   - **Click in Monitor:** **`Okta OIDC` (`lp-okta`)**, **`Redis` (`lp-redis`)** *(show `vishal.agnihotri@datagrokr.co`, `role`, `scopes`, `business_unit`, `manager_email`, TTL `~28800`)*, and **`OpenFGA Gate 2` (`lp-fga`)**.
2. **Who Am I (`GET /auth/me`):**
   - Frontend loads `/auth/me` (never sees the JWT).
   - **Say:** *"Aneesh, this is the single endpoint the UI uses for current user, role, scopes, BU, and manager."*
3. **Domain Read (`GET /v1/inventory/apps`):**
   - Open **Inventory** on `:5173`.
   - Trace the exact hop in Monitor: `React SPA` → `Edge Guard` → `ARAD BFF` *(reads access token from Redis, injects `Authorization: Bearer <jwt>`)* → `JWT + Gate 1` *(validates RS256 signature, `iss`, `aud`, `exp`, `arad.inventory:read`)* → `OpenFGA Gate 2` *(checks `platform:arad` / `list_objects(can_read)`)* → `Inventory` → `SQLite / PG`.
   - **Click in Monitor:** **`Inventory` (`lp-inv`)**, **`JWT + Gate 1` (`lp-jwt`)**, and point at **`#boxTerm`**.
4. **Domain Write (`POST /v1/inventory/apps/{id}/register`) — Mention Stage `5.5` Fixes:**
   - *"For writes, `X-CSRF-Token` is checked by BFF, then `can_register` in OpenFGA. In Stage `5.5`, we write OpenFGA tuples **before** `db.commit()` (`Issue 3`) with `ConflictOptions(IGNORE)` (`Issue 1`) — so if OpenFGA fails, the DB rolls back cleanly."*
5. **Security / Failure Proof (30 seconds):**
   - Mention that unauthenticated `/v1/*` → **`401`**, missing `X-CSRF-Token` on POST → **`403`**, legacy `/api/auth/users` → **`401`** (`C3` deleted `auth_compat.py`), and stopping OpenFGA → **`503`** (fail closed).

---

## 6. Features Summary (Plain English)

- **Inventory:** Discovers GitHub repos by topic (`arad-app`) as *unclaimed*, lets devs/admins claim & register them with an owner, sponsor, BU, and audience size, and detects orphaned apps when an owner leaves.
- **Scanning:** Clones repos temporarily, runs scanners (Trivy/Semgrep, Snyk planned in `B6`), records dependencies, connected systems, and findings.
- **Governance:** Auto-assigns **Tier 1/2/3** from audience size & connected systems, tracks promotion PR requests, routes approvals to sponsor manager + system data owners, supports time-boxed admin exceptions, and publishes pass/block gate status.
- **Cost:** Computes showback totals + CSV export, detects spend spikes using a robust median/MAD detector, and notifies owners/sponsors + **OpenFGA-resolved platform admins** (`D-3`).
- **Portfolio:** Unified security findings across visible apps, active policies snapshot, and admin/leadership-only paginated audit log.

**Show in Monitor (`http://127.0.0.1:5175`):**
- **`Database & Redis` tab:** click **`users`**, **`applications`**, **`scans`**, **`findings`**, **`promotion_requests`**, **`cost_daily`**, and **`audit_log`** to prove live persistence behind each domain.
- **`Home` → Row 3 → `OpenFGA :8080`**, **`K8s / Terraform`**, **`Backstage`**, and **`Branches`** to connect backend work with Bhuvan's and Nawaz's work live.

---

## 7. Quick Alignment Notes for Aneesh (Frontend)

- **Always call `/auth/*` and `/v1/*` through the BFF** — never call `/api/auth/*` or `:8001` directly.
- **Always send `X-CSRF-Token: 1`** on every `POST`/`PUT`/`PATCH`/`DELETE`.
- **Use `GET /auth/me`** for session/role/scopes/BU/manager (`X3`).
- **Handle `401` → redirect to `/auth/login`, `403` → forbidden UI, `503` → temporary authz outage banner**.
- **Logout** calls `POST /auth/logout` and follows the returned `logout_url`.

---

## 8. What's Done vs What's Next (Close of Call)

- **Done & Pushed:**
  - `origin/feat/fga-d1-d5-model` at **`1a9b5aa`** (all 6 commits: `7547f07` Step 1 rule book + loader, `5df26ad` Issues 1 & 3, `c4bea57` Issue 4, `61ca8c7` Issue 2, `ae913b2` Issue 5 & `D-3`, `1a9b5aa` `OPENFGA_API_TOKEN` + `C3` + safe `env="dev"` + `/__e2e/*`).
  - Real OpenFGA model test: **`8/8` tests · `55/55` checks · `3/3` list_objects passing**; live Docker store upgraded to **`01MAEKRR2PTH2PS4H8FMT4XKVW`**.
  - **Show in Monitor:** click **`Home` → `Stage 5.5`**, **`Review Verify`**, and **`Branches`** (`lp-branches`) to display all 6 flags green and all 15 `origin/*` branches live.
- **Open Actions After the Call:**
  1. **Nawaz:** B3 review of `7547f07` → PR `feat/fga-d1-d5-model` → `dev` *(or `dev-vishal`)*.
  2. **Bhuvan:** run `seed_fga.py --dry-run` on real EKS data for Nawaz's sign-off; remove `/api/auth/callback` from `infra/terraform/okta/locals.tf` after `C3` merges; provide Secrets Manager entry for **`B10`**.
  3. **Vishal (next branches off `dev-vishal`):** **`B5`** (Postgres tests + CI) · **`B6`** (Snyk) · **`B10`** (MCP M2M) · **`B7`** *(needs `BACKSTAGE_TOKEN`)* · **`B8`** *(needs `P6`)*.
