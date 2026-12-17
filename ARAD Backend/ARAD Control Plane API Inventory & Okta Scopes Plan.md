# ARAD Control Plane — Complete API Inventory & Okta Scopes Plan

> [!info] Manager Action Item
> **Request:** *"Vishal, while you rewire the control plane code to Nexus standards, please make a note of all APIs written in the control plane demo — we'll have to create scopes for each of them."*
>
> **Status:** Complete audit of all **41 endpoints** in `ARAD-Control-Plane-Rework/api` mapped to **16 Nexus/HOV-standard `<domain>:<action>` Okta scopes**, aligned with `REWORK.md` (`B1`–`B10`, `P1`) and `hov-apis/infra/terraform/locals.tf`.

---
### **Summary of What We Found (All 41 Demo Routes Audited)**

1. **7 Non-API-Scope Routes (Stay Public or BFF OIDC Session):**
    
    - **1 Public Health Probe:** `GET /api/health` -> becomes `GET /v1/health` (`api`) and `GET /health` (`bff`) — no scope required.
    - **6 BFF Auth & Session Routes:** `/api/auth/login`, `/api/auth/callback`, `/api/auth/logout`, `/api/me`, plus local-dev-only `/api/auth/dev-login` and `/api/auth/users` -> handled on the **BFF pod** via Okta Authorization Code + PKCE (`openid profile email offline_access`) and Redis HTTP-only sessions.
2. **34 Domain Control Plane APIs -> Mapped to 16 Nexus-Standard `<domain>:<action>` Okta Scopes:** Following HOV's Terraform/Okta convention (locals.tf), instead of creating 34–41 hyper-granular per-URL scopes (which bloat JWT `scp` claims and duplicate row-level authorization), we use **two clean gates**:
    
    - **Gate 1 (`require_scope` — Okta JWT):** Coarse capability check per domain (`:read`, `:write`, `:admin`).
    - **Gate 2 (OpenFGA — ReBAC):** Fine-grained ownership/assignment check (`owner`, `sponsor_manager`, `assigned_to`, `platform:admin`, `platform:auditor`) on each `arad_app:{id}` or `promotion:{id}`.

| Domain Router                                        | Endpoints | Proposed Okta Scopes                                                                                         |
| ---------------------------------------------------- | --------: | ------------------------------------------------------------------------------------------------------------ |
| Inventory & Tiering (`inventory_router`)             |         9 | `arad.inventory:read`, `arad.inventory:write`, `arad.inventory:admin`                                                       |
| Scanning & Dependencies (`scanning_router`)          |         5 | `arad.scanning:read`, `arad.scanning:write`, `arad.scanning:admin`                                                          |
| Governance, Promotions & Audit (`governance_router`) |         8 | `arad.governance:read`, `arad.governance:write`, `arad.governance:admin`, `arad.audit:read` (plus `arad.scanning:write` on `/rescan`) |
| Cost & Notifications (`cost_router`)                 |         8 | `arad.cost:read`, `arad.cost:write`, `arad.cost:admin`, `arad.notifications:read`, `arad.notifications:write`                         |
| Portfolio & Policies (`portfolio_router`)            |         4 | `arad.portfolio:read` (policies additionally gated by Gate 2 `platform:auditor`)                                  |
3. **Why This Helps Immediately (M2M, BFF Tiers & Zero Drift):**

	- **B10 MCP Server & Workers:** Lets Bhuvan provision `arad-mcp-ro` (`*:read` only) and `arad-mcp-rw` (`:read` + safe `:write`, explicitly excluding `arad.governance:write` approvals and all `:admin` break-glass scopes), plus narrow `arad-scanner-worker` and `arad-cost-worker` M2M profiles.
	- **Role-Tiered Human Login (BFF):** The BFF only requests `:admin` / `arad.audit:read` scopes when the user's Okta group matches (`platform_admin` / `leadership`).
	- **Anti-Drift Guardrail (Lesson from HOV):** In authentication.md, HOV accumulated unused/undocumented scopes between Terraform and Python. The new note includes an actionable **11-task checklist** across **Bhuvan (`P1`)**, **Vishal (`Stage 3–5`)**, and **Nawaz (`B3`/`B4`/`B10`)**, including a `test_scope_coverage.py` CI check so every `/v1/*` route and Terraform scope stay in sync.
## 1. Executive Summary 

We audited all **41 FastAPI routes** currently registered in `ARAD-Control-Plane-Rework/api`:

| Category                      |  Count | Current Prefix                | Target Location                                           | Okta Scopes Needed?                                                                                                                     |
| ----------------------------- | -----: | ----------------------------- | --------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| **Health Probe**              |  **1** | `GET /api/health`             | `GET /v1/health` (`api`) + `GET /health` (`bff`)          | **No** (public liveness/readiness probe)                                                                                                |
| **Auth & Session (BFF)**      |  **6** | `/api/auth/*`, `/api/me`      | `bff` pod (`/auth/*`, `/me`; dev routes disabled in prod) | **No API scopes** — uses Okta OIDC Authorization Code + PKCE (`openid profile email offline_access`) and Redis HTTP-only session cookie |
| **Domain Control Plane APIs** | **34** | `/api/*` across 8 route files | `api` pod (`/v1/<domain>/*` across 5 domain routers)      | **Yes — 16 custom Okta scopes** using `<domain>:<action>`                                                                               |
| **Total**                     | **41** |                               |                                                           | **16 custom scopes + 4 standard OIDC scopes**                                                                                           |

### Why 16 `<domain>:<action>` Scopes Instead of 41 Endpoint-Specific Scopes?

Following the Nexus / HOV two-gate security architecture (`hov-apis/infra/terraform/locals.tf` + `docs/reference/authentication.md`):

1. **Gate 1 — Okta Scope (`require_scope`):** Enforces *domain capability* at the token level (e.g., can this human session or M2M client read inventory, write scans, or perform admin overrides?).
2. **Gate 2 — OpenFGA + Handler Checks:** Enforces *resource & relationship ownership* (e.g., is `user:vishal` the `owner` or `sponsor_manager` of `arad_app:42`, or assigned to `approval:17`?).
3. **Avoids JWT Bloat & Drift:** Putting 35–41 individual per-URL scopes into Okta bloats every JWT `scp` claim, makes Terraform `access_policy_profiles` hard to manage, and duplicates what OpenFGA already handles. Grouping into **16 `<domain>:<action>` scopes** gives least-privilege separation across **Read**, **Write**, and **Admin** operations — and lets our future **MCP Server (`B10`)** and **CI/Scanner M2M clients** request narrow read-only or ingest-only tokens.

---

## 2. Complete 41-Endpoint Master Inventory & Scope Mapping

> [!note] Verification Source
> Every route, HTTP method, handler function, and current dependency below was extracted directly from `ARAD-Control-Plane-Rework/api/app/main.py` and `ARAD-Control-Plane-Rework/api/app/routes/*.py`.

### 2.1 Public & BFF Session Routes (7 Endpoints — No Custom API Scope)

| # | Method | Current Demo Path | Handler | Current Auth Guard | Target Pod & Path | Auth Mechanism |
|---:|---|---|---|---|---|---|
| 1 | `GET` | `/api/health` | `app.main:health` | Public (`None`) | `api`: `GET /v1/health`<br>`bff`: `GET /health` | Public health check (unauthenticated) |
| 2 | `GET` | `/api/auth/login` | `routes.auth:login` | Public (`None`) | `bff`: `GET /auth/login` | Initiates Okta OIDC Auth Code + PKCE |
| 3 | `GET` | `/api/auth/callback` | `routes.auth:callback` | Public (`None`) | `bff`: `GET /auth/callback` | Exchanges Okta code -> stores tokens in Redis session |
| 4 | `POST` | `/api/auth/logout` | `routes.auth:logout` | Session cookie | `bff`: `POST /auth/logout` | Clears Redis session + Okta revocation |
| 5 | `GET` | `/api/me` | `routes.auth:me` | `current_user` | `bff`: `GET /auth/me` (or `/me`) | Reads Redis session (`oidc: session_id`) |
| 6 | `POST` | `/api/auth/dev-login` | `routes.auth:dev_login` | Dev-only | *Keep only when `AUTH_MODE=dev`* (blocked in prod) | Local dev impersonation (removed/gated in `B2`) |
| 7 | `GET` | `/api/auth/users` | `routes.auth:dev_users` | Dev-only | *Keep only when `AUTH_MODE=dev`* (blocked in prod) | Lists seeded personas for local dev login |

---

### 2.2 Domain Control Plane APIs (34 Endpoints — 16 Custom Okta Scopes)

#### A. Inventory & Tiering Domain (`inventory_router` -> `arad.inventory:read`, `arad.inventory:write`, `arad.inventory:admin`)

| # | Method | Current Demo Path | Handler | Current Auth Guard | Target `/v1/` Path | Okta Scope (`Gate 1`) | Resource / Relationship Guard (`Gate 2`) |
|---:|---|---|---|---|---|---|---|
| 8 | `GET` | `/api/apps` | `routes.apps:list_apps` | `current_user` + `visible_apps` | `GET /v1/inventory/apps` | `arad.inventory:read` | OpenFGA `can_view` / `list_objects(arad_app)` |
| 9 | `GET` | `/api/apps/unclaimed` | `routes.apps:list_unclaimed` | `current_user` | `GET /v1/inventory/apps/unclaimed` | `arad.inventory:read` | Authenticated user (read unclaimed catalog) |
| 10 | `GET` | `/api/apps/{app_id}` | `routes.apps:get_app` | `current_user` + `can_view` | `GET /v1/inventory/apps/{app_id}` | `arad.inventory:read` | OpenFGA `viewer` on `arad_app:{app_id}` |
| 11 | `GET` | `/api/managers` | `routes.apps:list_managers` | `current_user` | `GET /v1/inventory/managers` | `arad.inventory:read` | Authenticated user (directory lookup for registration) |
| 12 | `GET` | `/api/apps/{app_id}/tier` | `routes.tiers:tier` | `current_user` + `can_view` | `GET /v1/governance/apps/{app_id}/tier` | `arad.governance:read` | OpenFGA `viewer` on `arad_app:{app_id}` |
| 13 | `POST` | `/api/apps/{app_id}/register` | `routes.apps:register` | `require_role(developer, manager, platform_admin)` | `POST /v1/inventory/apps/{app_id}/register` | `arad.inventory:write` | `platform:member` (or admin) claiming unclaimed app |
| 14 | `POST` | `/api/admin/sync` | `routes.apps:sync` | `require_role(platform_admin)` | `POST /v1/inventory/admin/sync` | `arad.inventory:admin` | OpenFGA `platform:admin` (or M2M sync job) |
| 15 | `POST` | `/api/admin/retier` | `routes.tiers:retier` | `require_role(platform_admin)` | `POST /v1/governance/admin/retier` | `arad.governance:admin` | OpenFGA `platform:admin` |
| 16 | `GET` | `/api/admin/ping` | `routes.admin:ping` | `require_role(platform_admin)` | `GET /v1/portfolio/admin/ping` | `arad.inventory:admin` | OpenFGA `platform:admin` |

#### B. Scanning & Dependencies Domain (`scanning_router` -> `arad.scanning:read`, `arad.scanning:write`, `arad.scanning:admin`)

| # | Method | Current Demo Path | Handler | Current Auth Guard | Target `/v1/` Path | Okta Scope (`Gate 1`) | Resource / Relationship Guard (`Gate 2`) |
|---:|---|---|---|---|---|---|---|
| 17 | `GET` | `/api/apps/{app_id}/dependencies` | `routes.scans:dependencies` | `current_user` + `can_view` | `GET /v1/scanning/apps/{app_id}/dependencies` | `arad.scanning:read` | OpenFGA `viewer` on `arad_app:{app_id}` |
| 18 | `GET` | `/api/apps/{app_id}/findings` | `routes.scans:findings` | `current_user` + `can_view` | `GET /v1/scanning/apps/{app_id}/findings` | `arad.scanning:read` | OpenFGA `viewer` on `arad_app:{app_id}` |
| 19 | `GET` | `/api/apps/{app_id}/scans` | `routes.scans:scans` | `current_user` + `can_view` | `GET /v1/scanning/apps/{app_id}/scans` | `arad.scanning:read` | OpenFGA `viewer` on `arad_app:{app_id}` |
| 20 | `POST` | `/api/apps/{app_id}/scan` | `routes.scans:scan_now` | `current_user` + `(admin \| owner \| sponsor)` | `POST /v1/scanning/apps/{app_id}/scan` | `arad.scanning:write` | OpenFGA `editor` / `owner` / `sponsor_manager` on `arad_app:{app_id}` |
| 21 | `POST` | `/api/admin/poll` | `routes.scans:poll` | `require_role(platform_admin)` | `POST /v1/scanning/admin/poll` | `arad.scanning:admin` | OpenFGA `platform:admin` (or M2M poll worker) |

#### C. Governance, Promotions & Audit Domain (`governance_router` -> `arad.governance:read`, `arad.governance:write`, `arad.governance:admin`, `arad.audit:read`)

| # | Method | Current Demo Path | Handler | Current Auth Guard | Target `/v1/` Path | Okta Scope (`Gate 1`) | Resource / Relationship Guard (`Gate 2`) |
|---:|---|---|---|---|---|---|---|
| 22 | `GET` | `/api/requests` | `routes.promotions:list_requests` | `current_user` + `(visible_apps \| assigned)` | `GET /v1/governance/requests` | `arad.governance:read` | OpenFGA `viewer` on `promotion` / `arad_app` |
| 23 | `GET` | `/api/requests/{request_id}` | `routes.promotions:request_detail` | `current_user` + `(can_view \| assigned)` | `GET /v1/governance/requests/{request_id}` | `arad.governance:read` | OpenFGA `viewer` on `promotion:{request_id}` |
| 24 | `GET` | `/api/approvals` | `routes.promotions:my_approvals` | `current_user` (`assigned_to_id == user.id`, admin also unowned) | `GET /v1/governance/approvals` | `arad.governance:read` | Self-assigned approvals (+ unowned for `platform:admin`) |
| 25 | `POST` | `/api/approvals/{approval_id}/decision` | `routes.promotions:decide` | `current_user` + `can_decide` | `POST /v1/governance/approvals/{approval_id}/decision` | `arad.governance:write` | OpenFGA `approver` on `promotion:{request_id}` / `assigned_to_id` |
| 26 | `POST` | `/api/requests/{request_id}/rescan` | `routes.promotions:rescan` | `current_user` + `(admin \| owner \| sponsor)` | `POST /v1/governance/requests/{request_id}/rescan` | `arad.scanning:write` | OpenFGA `editor` on `arad_app:{app_id}` |
| 27 | `POST` | `/api/findings/{finding_id}/exceptions` | `routes.promotions:grant_exception` | `require_role(platform_admin)` | `POST /v1/governance/findings/{finding_id}/exceptions` | `arad.governance:admin` | OpenFGA `platform:admin` |
| 28 | `POST` | `/api/exceptions/{exception_id}/revoke` | `routes.promotions:revoke_exception` | `require_role(platform_admin)` | `POST /v1/governance/exceptions/{exception_id}/revoke` | `arad.governance:admin` | OpenFGA `platform:admin` |
| 29 | `GET` | `/api/audit` | `routes.promotions:audit_log` | `require_role(platform_admin, leadership)` | `GET /v1/governance/audit` | `arad.audit:read` | OpenFGA `platform:auditor` (`platform_admin` / `leadership`) |

#### D. Cost & Notifications Domain (`cost_router` -> `arad.cost:read`, `arad.cost:write`, `arad.cost:admin`, `arad.notifications:read`, `arad.notifications:write`)

| # | Method | Current Demo Path | Handler | Current Auth Guard | Target `/v1/` Path | Okta Scope (`Gate 1`) | Resource / Relationship Guard (`Gate 2`) |
|---:|---|---|---|---|---|---|---|
| 30 | `GET` | `/api/cost/showback` | `routes.cost:showback` | `current_user` + `visible_apps` | `GET /v1/cost/showback` | `arad.cost:read` | OpenFGA `list_objects(arad_app)` |
| 31 | `GET` | `/api/cost/showback.csv` | `routes.cost:showback_csv` | `current_user` + `visible_apps` | `GET /v1/cost/showback.csv` | `arad.cost:read` | OpenFGA `list_objects(arad_app)` |
| 32 | `GET` | `/api/cost/anomalies` | `routes.cost:anomalies` | `current_user` + `visible_apps` | `GET /v1/cost/anomalies` | `arad.cost:read` | OpenFGA `list_objects(arad_app)` |
| 33 | `GET` | `/api/apps/{app_id}/cost` | `routes.cost:app_cost` | `current_user` + `can_view` | `GET /v1/cost/apps/{app_id}` | `arad.cost:read` | OpenFGA `viewer` on `arad_app:{app_id}` |
| 34 | `POST` | `/api/cost/anomalies/{anomaly_id}` | `routes.cost:update_anomaly` | `current_user` + `can_view` + `_can_update(owner/sponsor/admin)` | `POST /v1/cost/anomalies/{anomaly_id}` | `arad.cost:write` | OpenFGA `editor` on `arad_app:{app_id}` |
| 35 | `POST` | `/api/admin/cost/detect` | `routes.cost:detect` | `require_role(platform_admin)` | `POST /v1/cost/admin/detect` | `arad.cost:admin` | OpenFGA `platform:admin` (or M2M cost job) |
| 36 | `GET` | `/api/notifications` | `routes.cost:my_notifications` | `current_user` + `user_id == user.id` | `GET /v1/cost/notifications` *(or `/v1/notifications`)* | `arad.notifications:read` | Self-owned (`Notification.user_id == user.id`) |
| 37 | `POST` | `/api/notifications/{notification_id}/read` | `routes.cost:mark_read` | `current_user` + `user_id == user.id` | `POST /v1/cost/notifications/{notification_id}/read` | `arad.notifications:write` | Self-owned (`Notification.user_id == user.id`) |

#### E. Portfolio & Executive Policies Domain (`portfolio_router` -> `arad.portfolio:read`)

| # | Method | Current Demo Path | Handler | Current Auth Guard | Target `/v1/` Path | Okta Scope (`Gate 1`) | Resource / Relationship Guard (`Gate 2`) |
|---:|---|---|---|---|---|---|---|
| 38 | `GET` | `/api/portfolio` | `routes.portfolio:get_portfolio` | `current_user` + `visible_apps` | `GET /v1/portfolio` | `arad.portfolio:read` | OpenFGA `list_objects(arad_app)` |
| 39 | `GET` | `/api/security/findings` | `routes.portfolio:security_findings` | `current_user` + `visible_apps` | `GET /v1/portfolio/security/findings` | `arad.portfolio:read` | OpenFGA `list_objects(arad_app)` |
| 40 | `GET` | `/api/security/findings.csv` | `routes.portfolio:security_findings_csv` | `current_user` + `visible_apps` | `GET /v1/portfolio/security/findings.csv` | `arad.portfolio:read` | OpenFGA `list_objects(arad_app)` |
| 41 | `GET` | `/api/policies` | `routes.portfolio:get_policies` | `require_role(platform_admin, leadership)` | `GET /v1/portfolio/policies` | `arad.portfolio:read` | OpenFGA `platform:auditor` (`platform_admin` / `leadership`) |

> [!tip] Note on OpenAPI / Swagger Docs Endpoints (`Sub-Stage 1C`)
> Just like HOV (`docs/reference/authentication.md:169`), `GET /v1/api/docs` and `GET /v1/api/openapi.json` should be gated behind `require_scope("arad.inventory:read")` (or `api:read` if we expose docs only to authenticated users / admins) in production rather than left anonymous.

---

## 3. Proposed Okta Scope Catalog (`infra/terraform/locals.tf`)

This is the exact **16-scope catalog** to hand to **Bhuvan (`P1`)** for the Okta Authorization Server Terraform (`okta_auth_server_scope`):

| # | Scope Name | Display Name | Description (for Okta Terraform) | Granted To (Human Tiers) | Granted To (M2M Profiles) |
|---:|---|---|---|---|---|
| 1 | `arad.inventory:read` | Read ARAD Inventory | Read registered/unclaimed applications, managers, and tier classifications | All signed-in users (`developer`, `manager`, `data_owner`, `leadership`, `platform_admin`) | `arad-mcp-ro`, `arad-mcp-rw`, `arad-sync-worker` |
| 2 | `arad.inventory:write` | Write ARAD Inventory | Register/claim applications in the ARAD catalog | `developer`, `manager`, `platform_admin` | `arad-mcp-rw` *(optional)* |
| 3 | `arad.inventory:admin` | Administer ARAD Inventory | Trigger GitHub org sync, bulk tier recomputation, and admin diagnostics | `platform_admin` only | `arad-sync-worker` |
| 4 | `arad.scanning:read` | Read ARAD Scans | Read application dependencies, vulnerability findings, and scan history | All signed-in users | `arad-mcp-ro`, `arad-mcp-rw`, `arad-scanner-worker` |
| 5 | `arad.scanning:write` | Trigger ARAD Scans | Trigger on-demand app scans and promotion PR rescans | `developer`, `manager`, `platform_admin` | `arad-mcp-rw`, `arad-scanner-worker` |
| 6 | `arad.scanning:admin` | Administer ARAD Scanning | Trigger platform-wide GitHub commit polling and bulk rescans | `platform_admin` only | `arad-scanner-worker` |
| 7 | `arad.governance:read` | Read ARAD Governance | Read promotion requests, gate status, and approval queues | All signed-in users | `arad-mcp-ro`, `arad-mcp-rw` |
| 8 | `arad.governance:write` | Decide ARAD Approvals | Approve or reject promotion gate approvals assigned to the caller | `developer` (system owners), `manager`, `data_owner`, `platform_admin` | *(Human only — recommended)* |
| 9 | `arad.governance:admin` | Administer ARAD Exceptions | Grant and revoke time-boxed finding exceptions | `platform_admin` only | *(Human only — break-glass audit)* |
| 10 | `arad.audit:read` | Read ARAD Audit Log | Read immutable audit trail of control plane events | `leadership`, `platform_admin` | `arad-mcp-ro` *(if compliance user)* |
| 11 | `arad.cost:read` | Read ARAD Cost & Showback | Read showback summaries, CSV exports, anomalies, and app cost series | All signed-in users | `arad-mcp-ro`, `arad-mcp-rw`, `arad-cost-worker` |
| 12 | `arad.cost:write` | Update ARAD Cost Anomalies | Acknowledge or resolve cost anomalies and add investigation notes | `developer`, `manager`, `platform_admin` | `arad-mcp-rw` |
| 13 | `arad.cost:admin` | Run ARAD Cost Detection | Trigger cost anomaly detection runs across the portfolio | `platform_admin` only | `arad-cost-worker` |
| 14 | `arad.notifications:read` | Read ARAD Notifications | Read the authenticated user's notification inbox | All signed-in users | *(Human only)* |
| 15 | `arad.notifications:write` | Update ARAD Notifications | Mark personal notifications as read | All signed-in users | `arad-sync-worker` *(future push)* |
| 16 | `arad.portfolio:read` | Read ARAD Portfolio | Read cross-app portfolio rollups, security findings exports, and policy metadata | All signed-in users *(policies filtered by Gate 2)* | `arad-mcp-ro`, `arad-mcp-rw` |

---

## 4. How BFF Role-Tiered Scopes & M2M Profiles Work

### 4.1 Human Web Login (`BFF` Pod — Stage 3 / `B2`)
Instead of asking Okta for all 16 scopes for every browser user, the **BFF (`bff`)** dynamically computes the requested `scope` list at login based on the user's Okta group/role claim (just like HOV's `bff` scope tiers in `core/settings.py`):

- **Base (`leadership` / `viewer`):**
  `openid profile email offline_access arad.inventory:read arad.scanning:read arad.governance:read arad.cost:read arad.portfolio:read arad.notifications:read arad.notifications:write` *(+ `arad.audit:read` for `leadership`)*
- **Data Owner (`data_owner`):**
  Base scopes + `arad.governance:write` *(promotion approvals only)*
- **Standard (`developer` & `manager`):**
  Base scopes + `arad.inventory:write arad.scanning:write arad.governance:write arad.cost:write`
- **Admin (`platform_admin`):**
  All 16 scopes (`+ arad.inventory:admin arad.scanning:admin arad.governance:admin arad.cost:admin arad.audit:read`)

Okta's Authorization Server Policy (`infra/terraform/okta/arad_portal.tf`) whitelists all ARAD scopes for members of the `ARAD-Dev-Control-Plane` access group; **role-based scope tiering is enforced in the BFF (`bff/service.py :: scopes_for_role`)**, matching HOV's structure, while fine-grained per-app checks stay in Gate 2 (OpenFGA).

### 4.2 M2M Access Policy Profiles (`B10` MCP & Background Workers)
In `infra/terraform/locals.tf`, define explicit `access_policy_profiles`:

1. **`arad-mcp-ro` (Read-Only AI / MCP Client — `B10`):**
   `["arad.inventory:read", "arad.scanning:read", "arad.governance:read", "arad.cost:read", "arad.portfolio:read"]`
   *Never gets `:write` or `:admin` scopes.*
2. **`arad-mcp-rw` (Interactive Operator MCP Client — `B10`):**
   `arad-mcp-ro` + `["arad.inventory:write", "arad.scanning:write", "arad.cost:write"]` *(excludes `arad.governance:write` approvals & all `:admin` break-glass scopes so an AI agent cannot self-approve a prod promotion or grant itself a security exception)*.
3. **`arad-scanner-worker` (Background Poll/Scan M2M):**
   `["arad.inventory:read", "arad.scanning:read", "arad.scanning:write", "arad.scanning:admin"]`
4. **`arad-cost-worker` (Background Cost Ingestion/Detect M2M):**
   `["arad.inventory:read", "arad.cost:read", "arad.cost:admin"]`

---

## 5. Lessons Learned from HOV (Avoiding Scope Drift)

In `hov-apis/docs/reference/authentication.md:173`, HOV ran into **scope drift**:
- Several scopes existed in Terraform (`accounts:admin`, `arad.audit:admin`, etc.) that no Python route enforced.
- Two scopes enforced in Python (`employee_index:read`, `hov.users:read`) were missing from `infra/terraform/locals.tf`!

**ARAD Rule:** Add a single `CORE_SCOPE_CATALOG` constant in `core/security.py` (or `core/scopes.py`) and a pytest test (`tests/test_scope_coverage.py`) that asserts:
1. Every `/v1/*` route in `APP_TYPE=api` (except `/v1/health`) declares a `require_scope(...)` dependency.
2. Every scope referenced by any FastAPI route exists in `CORE_SCOPE_CATALOG` (zero typos / zero undefined Okta scopes).

---

## 6. Complete Actionable Task List

### Owner: Bhuvan (`P1` — Infra / Okta Terraform)
- [ ] **T1:** Register the **16 custom scopes** above in the Okta Authorization Server Terraform (`okta_auth_server_scope` via `local.scopes` in `infra/terraform/locals.tf`).
- [x] **T2:** Create Okta role groups (`ARAD-Platform-Admin`, `ARAD-Leadership`, `ARAD-Data-Owner`, `ARAD-Manager`, `ARAD-Developer`) plus the `ARAD-Dev-Control-Plane` access group; Okta's portal policy rule whitelists all ARAD scopes for the access group, and **role-based scope tiering (`:write`, `:admin`, `arad.audit:read`) is performed in the BFF (`scopes_for_role`)** rather than separate Okta policy rules per group.
- [ ] **T3:** Create the **BFF Web OIDC Client** (`Authorization Code + PKCE`, `BFF_CLIENT_ID`, `BFF_CLIENT_SECRET`, redirect URI `https://<host>/api/auth/callback`).
- [ ] **T4:** Create **M2M `access_policy_profiles` & Okta clients** for `arad-mcp-ro`, `arad-mcp-rw`, `arad-scanner-worker`, and `arad-cost-worker`.

### Owner: Vishal (`Stage 3–5` — BFF & Core Auth Rewire)
- [ ] **T5 (`Stage 2 / 4A`):** Define `SCOPES` catalog + `require_scope(...)` FastAPI dependency in `api/core/security.py` (supporting dual validation: JWT `scp` claim + BFF-forwarded token).
- [ ] **T6 (`Stage 3 — BFF`):** Implement dynamic role-tiered `scope` selection in `bff/` login URL builder (`openid profile email offline_access` + role-appropriate `<domain>:<action>` scopes) and store tokens in Redis session.
- [ ] **T7 (`Stage 4B`):** Attach `Depends(require_scope("<domain>:<action>"))` to all **34 `/v1/*` routes** across `inventory_router`, `scanning_router`, `governance_router`, `cost_router`, and `portfolio_router` while migrating them from `/api/*` to `/v1/<domain>/*`.
- [ ] **T8 (`Stage 4B`):** Gate `/v1/api/docs` and `/v1/api/openapi.json` behind authenticated scope check in non-dev environments.

### Owner: Nawaz (`B3` / `B4` / `B10` — OpenFGA, Governance & MCP)
- [ ] **T9 (`B3 / B4`):** Pair Gate 1 (`require_scope`) with Gate 2 (`OpenFGA` checks) on every object-level route (`arad_app:{id}`, `promotion:{id}`, `platform:auditor`, `platform:admin`) so scopes never bypass per-app ownership.
- [ ] **T10 (`B10` — MCP Server):** Wire the ARAD MCP server to use `arad-mcp-ro` / `arad-mcp-rw` Okta M2M credentials (explicitly excluding `arad.governance:write` and all `:admin` scopes).
- [ ] **T11 (QA / CI Guardrail):** Add `api/tests/test_scope_coverage.py` to assert 100% of `/v1/*` routes (excluding `/v1/health`) enforce a registered scope from the catalog, preventing HOV-style Terraform-vs-Python drift.
