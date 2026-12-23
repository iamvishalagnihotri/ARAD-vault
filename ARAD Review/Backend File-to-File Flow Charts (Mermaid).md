---
title: ARAD Backend File-to-File Flow Charts
date: 2026-12-23
branch: feat/fga-d1-d5-model (origin/dev 4cd7c0c)
tags:
  - arad
  - flows
  - mermaid
  - walkthrough
---

# ARAD Backend File-to-File Flow Charts

> [!info] Format
> Each flow is a Mermaid `flowchart TD` diagram showing each file connected by arrows down to the next file, with **`(in: ... | out: ...)`** inside the same box. Every protected `/v1/*` domain flow (Sections 7–11) passes through **Section 6 (Shared Security Spine)** first.
****
---
| Service | URL | Status |
| --- | --- | --- |
| ARAD Web SPA | http://localhost:5173 | `200` |
| ARAD Live Monitor | http://127.0.0.1:5175 | `200` |
| ARAD BFF (`APP_TYPE=bff`) | http://localhost:8000/health | `200` |
| ARAD API (`APP_TYPE=api`) | http://127.0.0.1:8001/v1/health | `200` |
| OpenFGA API | http://127.0.0.1:8080/healthz | `200` |
| OpenFGA Playground | http://localhost:3000/playground | `200` |
| Redis | `127.0.0.1:6379` | Up (`arad-redis`) |
## 1. Okta Login (PKCE `S256` + Two-Step Scope Top-Up)

```mermaid
flowchart TD
  A["api/bff/controller.py :: login (in: GET /auth/login | out: 302 Okta + pkce)"]
  B["api/bff/service.py :: generate_pkce, build_authorization_url (in: _LOGIN_SCOPES, state | out: Okta URL + S256 challenge)"]
  C["api/bff/controller.py :: callback -> _handle_callback (in: code, state | out: verified PKCE or 400)"]
  D["api/bff/service.py :: exchange_code_for_tokens (in: code, code_verifier | out: access, id, refresh tokens)"]
  E["api/services/auth/roles.py :: role_from_groups (in: ID token groups | out: Role or 403)"]
  F["api/bff/controller.py :: _sync_okta_user (in: email, name, role, mgr, dept | out: User row + audit login or 403)"]
  G["api/services/auth/fga/client.py :: sync_user_tuples (in: email, role, BU, mgr | out: OpenFGA tuples or 503)"]
  H["api/bff/service.py :: scopes_for_role (in: role | out: role scopes or prompt=none top-up)"]
  I["api/bff/service.py :: store_token + api/bff/session.py (in: sid, tokens, user | out: Redis + bff.sid + 302 SPA)"]
  A --> B --> C --> D --> E --> F --> G --> H --> I
```

---

## 2. Local Dev Login (`ENV=local` + `AUTH_MODE=dev` only)

```mermaid
flowchart TD
  A["api/bff/controller.py :: dev_login (in: POST /auth/dev-login email + CSRF | out: active User or 404/401)"]
  B["api/bff/service.py :: scopes_for_role (in: user.role | out: role scopes)"]
  C["api/bff/service.py :: mint_dev_access_token (in: email, scopes, role | out: HS256 dev JWT)"]
  D["api/services/auth/fga/client.py :: sync_user_tuples (in: email, role, BU, mgr | out: OpenFGA tuples or 503)"]
  E["api/bff/service.py :: store_token + api/bff/session.py (in: sid, JWT, user | out: Redis + bff.sid + MeResponse)"]
  A --> B --> C --> D --> E
```

---

## 3. Who Am I (`GET /auth/me`)

```mermaid
flowchart TD
  A["api/bff/session.py :: BFFSessionMiddleware (in: Cookie bff.sid | out: session_id + session)"]
  B["api/bff/controller.py :: me (in: session | out: 401 or call get_token)"]
  C["api/bff/service.py :: get_token (in: session_id | out: token dict or None)"]
  D["api/bff/models.py :: MeResponse (in: user, role, scopes, expired | out: safe JSON 200)"]
  A --> B --> C --> D
```

---

## 4. Auto Token Refresh (inside `/v1/*` proxy)

```mermaid
flowchart TD
  A["api/bff/controller.py :: proxy_api (in: session_id | out: call get_valid_access_token)"]
  B["api/bff/service.py :: get_valid_access_token (in: session_id | out: fresh token or Redis lock)"]
  C["Okta /v1/token (in: refresh_token | out: rotated tokens or delete + 401)"]
  D["api/bff/service.py :: store_token (in: new tokens | out: updated Redis + access_token)"]
  A --> B --> C --> D
```

---

## 5. Logout (`POST /auth/logout`)

```mermaid
flowchart TD
  A["api/bff/csrf.py :: BFFCSRFMiddleware (in: POST /auth/logout + CSRF | out: pass or 403)"]
  B["api/bff/controller.py :: logout (in: session_id, bff.sid | out: token_data from Redis)"]
  C["api/bff/service.py :: revoke_refresh_token (in: refresh_token | out: Okta /v1/revoke 200)"]
  D["api/bff/service.py :: delete_token + session.destroy (in: session_id | out: Redis cleared + cookie cleared)"]
  E["api/bff/service.py :: build_logout_url (in: id_token, return URL | out: LogoutResponse 200)"]
  A --> B --> C --> D --> E
```

---

## 6. Shared `/v1/*` Security Spine *(runs before Sections 7–11)*

```mermaid
flowchart TD
  A["api/bff/csrf.py :: BFFCSRFMiddleware (in: mutating headers | out: pass or 403)"]
  B["api/bff/session.py :: BFFSessionMiddleware (in: Cookie bff.sid | out: session_id + Redis session)"]
  C["api/bff/controller.py :: proxy_api (in: /v1/path + session | out: Bearer JWT to :8001, blocks .., strips Set-Cookie)"]
  D["api/services/auth/fga_auth_middleware.py :: dispatch (in: Bearer JWT | out: user_access or 401/503)"]
  E["api/services/auth/jwt_validator.py :: validate (in: raw JWT | out: ValidatedToken or 401)"]
  F["api/services/auth/fga/client.py :: resolve_scope (in: email | out: is_platform_admin/reader or 503)"]
  G["api/services/auth/scope_validator.py :: require_scope (in: scopes, required | out: Gate 1 pass or 403)"]
  H["api/services/auth/deps.py :: current_user (in: email | out: active User row or 401)"]
  A --> B --> C --> D --> E --> F --> G --> H
```

---

## 7. Inventory (`/v1/inventory/*`)

```mermaid
flowchart TD
  S1["api/api/inventory/controller.py :: sync (in: user, github | out: admin check or 403)"]
  S2["api/api/inventory/service.py :: sync_repos (in: db, github, owner, topic | out: FGA F7/F8 before commit -> SyncResult)"]
  S1 --> S2

  L1["api/api/inventory/controller.py :: list_apps (in: user, db | out: AppSummaryResponse list)"]
  L2["api/api/inventory/service.py :: visible_apps (in: db, user | out: admin/reader/viewer all or list_objects can_read)"]
  L1 --> L2

  R1["api/api/inventory/controller.py :: register (in: app_id, RegisterRequest, user | out: can_register or 403)"]
  R2["api/api/inventory/service.py :: register_app (in: app, owner, sponsor, BU, audience | out: FGA write before commit -> Application)"]
  R3["api/api/governance/tiering.py :: recompute + scanning.queue_scan + audit (in: app | out: tier, queued scan, audit row)"]
  R1 --> R2 --> R3
```

---

## 8. Scanning (`/v1/scanning/*`)

```mermaid
flowchart TD
  A["api/api/scanning/controller.py :: scan_now / poll (in: app_id, user | out: can_write/admin -> 202/200)"]
  B["api/api/scanning/service.py :: scan_app / poll_once (in: db, app_id, fetcher, scanners | out: invokes scan)"]
  C["api/services/fetch.py (in: repo, dest, ref | out: temp checkout + sha)"]
  D["api/services/scanners/* Trivy/Semgrep/Snyk (in: checkout path | out: ScanFinding list)"]
  E["api/core/models.py Scan/Dependency/Finding + audit.py (in: findings | out: saved rows + audit)"]
  A --> B --> C --> D --> E
```

---

## 9. Governance (`/v1/governance/*`)

```mermaid
flowchart TD
  T1["api/api/governance/controller.py :: tier / retier (in: app_id, user | out: can_read/admin check)"]
  T2["api/api/governance/tiering.py :: tier_view / retier_all (in: app, YAML rules | out: tier 1/2/3 + approvals)"]
  T1 --> T2

  D1["api/api/governance/controller.py :: decide (in: approval_id, DecisionBody, user | out: call decide_approval)"]
  D2["api/api/governance/service.py :: decide_approval, can_decide (in: approval, user, decision | out: Approval + audit)"]
  D3["api/api/governance/controller.py :: _publish (in: req | out: evaluate_gate_safe -> GitHub status)"]
  D1 --> D2 --> D3

  E1["api/api/governance/controller.py :: grant/revoke_exception (in: id, reason, days, user | out: can_grant_exception or 403)"]
  E2["api/api/governance/service.py :: grant/revoke_exception, reevaluate_app (in: finding/exc, admin | out: Exception + refreshed gate)"]
  E1 --> E2
```

---

## 10. Cost (`/v1/cost/*`)

```mermaid
flowchart TD
  SH1["api/api/cost/controller.py :: showback / showback_csv (in: days, user | out: call visible_apps)"]
  SH2["api/api/cost/service.py :: showback / showback_csv (in: visible_apps, window, cfg | out: JSON/CSV + audit)"]
  SH1 --> SH2

  DT1["api/api/cost/controller.py :: detect (in: user | out: admin check or 403)"]
  DT2["api/api/cost/service.py :: run_detection (in: cost_daily, MAD cfg | out: CostAnomaly rows)"]
  DT3["api/api/cost/notifications.py :: recipients_for, notify (in: app, rule | out: OpenFGA admin tuples -> Notification rows)"]
  DT1 --> DT2 --> DT3

  UP["api/api/cost/controller.py :: update_anomaly (in: id, status, note, user | out: can_update_cost -> AnomalyItem)"]
  NT["api/api/cost/controller.py :: my_notifications / mark_read (in: user, id | out: user_id == user.id rows)"]
```

---

## 11. Portfolio (`/v1/portfolio/*`)

```mermaid
flowchart TD
  A["api/api/portfolio/controller.py :: security_findings / csv (in: user, filters | out: visible_apps JSON/CSV)"]
  B["api/api/portfolio/controller.py :: get_policies (in: user | out: can_read_audit -> YAML rules)"]
  C["api/api/portfolio/controller.py :: audit_log (in: filters, limit, offset | out: can_read_audit -> AuditLogPageResponse)"]
  D["api/api/portfolio/controller.py :: ping (in: user | out: admin -> ok true)"]
```

---

## 12. Errors & App Startup

```mermaid
flowchart TD
  E["api/core/errors.py :: register_exception_handlers (in: HTTP/FGA/Exception | out: RFC 9457 problem+json 401/403/502/503/504)"]
  M["api/main.py :: create_app, lifespan (in: core/settings.py env=dev | out: bff/api routers + ping_redis / fga startup)"]
```

---

## 13. Major Backend Building Blocks

| Pillar | Key Files | Why It Exists (Role in Flow) |
| :--- | :--- | :--- |
| **1. App Entry & Core** | `api/main.py`, `api/core/` (`settings.py`, `middleware.py`, `errors.py`, `models.py`) | Boots the app in `bff` or `api` mode (`APP_TYPE`), validates config (`ENV`), serves RFC `9457` errors, and owns the DB schema. |
| **2. BFF (Browser Auth & Proxy)** | `api/bff/` (`controller.py`, `service.py`, `session.py`, `csrf.py`) | Handles Okta PKCE login, stores tokens in Redis behind a signed `bff.sid` cookie, blocks CSRF, and proxies `/v1/*` with a Bearer JWT. |
| **3. Gate 1 (JWT + Scopes)** | `api/services/auth/` (`fga_auth_middleware.py`, `jwt_validator.py`, `scope_validator.py`, `roles.py`) | Validates every JWT signature/claims and enforces the 16 Okta `arad.*` scopes before any domain handler runs. |
| **4. Gate 2 (OpenFGA ReBAC)** | `api/services/auth/fga/` (`client.py`, `constants.py`) + `fga/model/` | Decides fine-grained per-app/per-user permissions (`can_read`, `can_write`, `admin`, `D-1`–`D-5`) and syncs user facts at login. |
| **5. 5 Core Domains (`/v1/*`)** | `api/api/{inventory,scanning,governance,cost,portfolio}/` | The business logic: repo discovery & registration, vulnerability scanning, Tier 1/2/3 PR gates, cost showback/alerts, and portfolio/audit. |
| **6. Integrations & Ops** | `api/services/` (`github.py`, `fetch.py`, `scanners/`, `audit.py`) + `config/` + `scripts/` | Talks to GitHub/scanners, loads YAML rules, writes audit logs, and bootstraps/seeds OpenFGA. |
