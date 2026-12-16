---
title: Concept 01 - The map
concept_number: 1
part: A
day: Day 1 - Wed 2 Dec
status: passed
arad_tasks:
  - B1
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 01 — The map

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part A (Day 1 - Wed 2 Dec)**
> **Previous:** — · **Next:** [[Concept 02 - Okta as HOV sets it up]]
> **Part A Goal:** Answer *"Who is Maria?"* before Part B asks *"What may Maria do?"*
>
> **By the end of Concept 1, you can:**
> 1. Name all main Nexus HOV runtime parts: SPA (`CloudFront/S3`), `Route 53`, `AWS WAF`, internal `ALB`, `BFF` pod, `API` pods (`Core` + `Support` + `AI Chat` + `MCP`), `Okta`, `Redis`, `OpenFGA` (+ `Postgres`), and `DynamoDB`.
> 2. Explain how **one codebase / one Docker image** runs many independent APIs via `APP_TYPE`, and what `/v1/<app>` means.
> 3. Clearly separate which components handle **Authentication** (identity) vs **Authorization** (permissions) vs transport/data.

---

## Step 1 — Plain-English Explanation & Visual Map

When Maria, a Verisk engineer, types `nexus.hov.verisk.com` into her browser:
1. **DNS & Edge:** **Route 53** resolves `nexus.hov.verisk.com` / `api.hov.verisk.com`, **AWS WAF** filters traffic, and **CloudFront** serves the static **React + shadcn** Single-Page App (**SPA**) from **Amazon S3**.
2. **Sign-in & Session (BFF):** The SPA never holds OAuth tokens. API calls go via HTTPS through an internal **ALB** (`hov-eks-alb`, HTTPS 443) to the **BFF pod** (`APP_TYPE=bff`), carrying only an HttpOnly `bff.sid` session cookie. The BFF talks to **Okta** (`verisk.okta.com`) to authenticate Maria and stores her tokens in **Redis**.
3. **API Calls (Single Image, Many `APP_TYPE`s):** The BFF attaches `Authorization: Bearer <JWT>` and forwards the request inside EKS (`hov-eks-cluster`, namespace `hov-api`) to the right domain **API pod** (for example, `APP_TYPE=accounts`, serving `/v1/accounts/...`).
4. **In-Pod Verification & Data:** Every API pod runs the same central middleware (`FGAAuthMiddleware`): it verifies the Okta JWT signature (RS256 via JWKS), checks route scopes (**Gate 1**), asks **OpenFGA** (backed by its own **PostgreSQL** store) which AWS accounts Maria may access (**Gate 2**), and reads/writes **DynamoDB**.

```mermaid
flowchart LR
    U["Users (Maria)"] -->|HTTPS| R53["Route 53"]
    R53 --> WAF["AWS WAF"]
    WAF --> CF["CloudFront CDN -> S3"]
    CF -->|serves static files| SPA["React + shadcn SPA"]

    SPA -->|"bff.sid cookie (no tokens)"| ALB["Internal ALB (HTTPS 443)"]
    SPA <-->|"OIDC Auth Code + PKCE redirect"| OKTA["Okta SSO (verisk.okta.com)"]

    ALB --> BFF["BFF Pod (APP_TYPE=bff)"]
    BFF <-->|"Code exchange / refresh / logout"| OKTA
    BFF <-->|"Session & OAuth tokens"| REDIS[("Redis")]

    BFF -->|"Authorization: Bearer JWT (httpx)"| API["API Pod (APP_TYPE=accounts, /v1/accounts/...)"]
    M2M["M2M Clients (Lambda / CI / Backstage)"] -->|"Bearer JWT (client_credentials)"| ALB

    subgraph EKS["Amazon EKS (hov-eks-cluster · ns hov-api)"]
        BFF
        API
        MCP["11 FastMCP Servers + AI Chat (ADK/Claude)"]
    end

    API -->|"1. Verify RS256 + JWKS"| OKTA
    API -->|"2. Gate 2 account checks / list-objects"| FGA["OpenFGA"]
    FGA <--> PG[("PostgreSQL (FGA Store)")]
    API <-->|"Cache-aside"| REDIS
    API <-->|"Flags"| FLAGS["OpenFeature -> AppConfig"]
    API -->|"Traces / Logs"| OTEL["OTel -> CloudWatch & X-Ray"]
    API <-->|"Domain data"| DDB[("DynamoDB")]
```

> [!abstract] 1-Line Jargon Glossary
> - **SPA (Single-Page App):** Static React bundle loaded from S3/CloudFront; route guards are UX-only, never security enforcement.
> - **Route 53 & AWS WAF:** DNS routing (`*.hov.verisk.com`) and edge firewall in front of CloudFront.
> - **Internal ALB (`hov-eks-alb`):** L7 load balancer terminating HTTPS (443) and routing paths to EKS pods.
> - **BFF (Backend-for-Frontend):** Dedicated FastAPI pod (`APP_TYPE=bff`) that handles OIDC login and keeps JWTs out of the browser.
> - **`APP_TYPE`:** Startup env var selecting which single app from `APP_CONFIGS` a container runs (`accounts`, `uhe`, `bff`, etc.).
> - **`/v1/<app>`:** Versioned URL prefix mounted per domain API (e.g., `/v1/accounts/...`, `/v1/gi/...`, `/v1/es/...`).
> - **OpenFGA:** Relationship-based authorization (ReBAC) engine backed by PostgreSQL that decides account-level access.

---

## Step 2 — HOV's Code & Architecture Reference (`file:line`)

### 2.1 Architecture Diagram (`Nexus/Nexus_HOV_System_Architecture_v26.html`)
We inspected `Nexus_HOV_System_Architecture_v26.html` directly (`1,286` lines):
- **At a Glance (`:608-625`):** Region `us-east-1`, cluster `hov-eks-cluster · ns hov-api`, **11 Core APIs**, **7 Support APIs**, **11 MCP (+1 aggregator)**, **1 AI Chat Service**; CDN `CloudFront -> S3`; LB `internal ALB hov-eks-alb (HTTPS 443)`; IaC `CloudFormation + Kustomize + Terraform`.
- **Cross-Cutting Capabilities (`:628-639`):** Wired centrally in `core/middle ware.py` and `core/telemetry.py` and inherited by every FastAPI service:
  - AuthN: `Okta OIDC -> PyJWT RS256 + JWKS`
  - AuthZ: `OpenFGA (ReBAC) + scope checks`
  - Multi-tenancy: `OpenFGA account scoping -> user_access`
  - Caching: `Redis cache-aside` · Resilience: `Exp. backoff + Noop fallback (Redis, FGA)`
  - Observability: `OTel -> OTLP -> ADOT -> AWS X-Ray` · Flags: `OpenFeature + AWS AppConfig`
- **Request Flow Panel (`:644-665`):**
  1. SPA loads from CloudFront / S3 *(static only)*
  2. `axios bff.hov.verisk.com -> ALB -> BFF`
  3. BFF: Redis session, injects Bearer token
  4. BFF → backend via `httpx`
  5. `FGAAuthMiddleware`: JWT RS256 / Okta JWKS
  6. `require_scope` + DynamoDB (`boto3 / IRSA`)
  7. Response streams back through BFF *(note: BFF-mediated auth, not SPA→Okta direct!)*
- **Core vs Support vs Platform (`:740-1114`):**
  - **Core APIs (11, each with MCP badge):** Accounts, PHD, SHD, RI, GI, BUGI, CI, Reports, Routines, BizUnit, Extended Support.
  - **Support APIs (7):** Subscription, Notification (dispatches Email / Teams / Web Push), Users, Audit, Employees, Metadata, Lifecycle.
  - **Platform Services:** OpenFGA → PostgreSQL (`FGA Store`), Redis (`Cache · Vector Store`), OpenFeature → AWS AppConfig, OpenTelemetry → CloudWatch & AWS X-Ray.
  - **Data Stores:** DynamoDB (`All APIs Backend`), Amazon S3 (`Report Artifacts`), OpenSearch (`CloudInsight Data`).

### 2.2 Backend Entrypoint & `APP_TYPE` Registry

> [!example] `hov-apis/README.md:3-55` — Single Codebase, Multiple Deployments
> *"Multi-application FastAPI service for the HOV platform — one codebase that serves many independent APIs, secured by Okta JWT + OpenFGA fine-grained authorization. Each deployment runs a single API selected by the `APP_TYPE` environment variable."*
> Layout under `src/backend/`: `api/` (per-feature `controller.py` / `service.py` / `models.py`), `bff/`, `core/`, `services/`, `tests/`, `main.py`, `pyproject.toml`.

> [!example] `hov-apis/src/backend/main.py:35-67, 125-158, 190-207` — Application Bootstrap & Lifespan
> ```python
> def initialize_application():
>     configure_logging(settings.common.LOG_LEVEL, settings.common.LOG_HEALTH_CHECKS)
>     app_config = get_app_config(settings.APP_TYPE)   # main.py:45 — validates APP_TYPE
>
>     @asynccontextmanager
>     async def lifespan(_app: FastAPI):
>         if settings.APP_TYPE == "bff":               # main.py:52-56 — BFF-only OIDC discovery
>             from bff.service import initialize_oidc
>             await initialize_oidc()
>         await fga.startup()                          # main.py:58 — FGA connection pool
>         if settings.APP_TYPE == "flags":             # main.py:61-66
>             ...
>         if settings.APP_TYPE == "chat":              # main.py:68-76
>             ...
>         if settings.APP_TYPE == "accounts":          # main.py:79-82
>             ...
>         if settings.APP_TYPE == "notifications":     # main.py:85-93
>             ...
>         yield
>         # clean shutdown of sweeper, warmer, chat runner, eventloop probe, fga.close()
> ```
> Then `initialize_application()` wires `setup_telemetry(app)` (`:136`), `register_exception_handlers(app)` (`:141`), `setup_middlewares(app, app_config)` (`:145`), `register_routes(app)` (`:148`), `install_openapi(app, app_config, bearer=settings.APP_TYPE != "bff")` (`:151`), and `setup_docs_endpoints(app, app_config)` (`:155`), which serves authenticated Swagger at `/v1/{app_type}/docs` (`:190-194`).

> [!example] `hov-apis/src/backend/core/app_registry.py:6-235` — `APP_CONFIGS` & Dynamic Router Import
> - `AppConfig` dataclass (`:6-19`) defines `app_name`, `health_endpoint`, `route_module`, `health_router_name`, and `router_names` (defaults to `["router"]`).
> - `APP_CONFIGS` (`:23-209`) registers all **16** runnable `APP_TYPE`s.
> - `lifecycle` (`:42-81`) consolidates `lifecycle`, `usermgmt`, and `preferences` into one deployment via `api.lifecycle.app` so one `/v1/lifecycle` ingress rule covers them — **a blueprint for ARAD's initial aggregator pod**.
> - `get_app_config(app_type)` (`:212-216`) raises `ValueError` if `APP_TYPE` is unknown (caught in `main.py:160-162` → `SystemExit`).
> - `import_routers(app_config)` (`:219-235`) uses `importlib.import_module(...)` so a pod only imports routers for its own `APP_TYPE`.

> [!example] `hov-apis/src/backend/core/router.py:10-23` & `docs/reference/authentication.md:11-39`
> - `register_routes(app)` fetches `app_config = get_app_config(settings.APP_TYPE)` and calls `app.include_router(health_router)` plus every router in `routers`.
> - `authentication.md:32-39` maps failure codes cleanly: JWT validation failure → `401`, missing `sub` → `401`, OpenFGA down → `503` (fail closed!), missing scope or account access → `403`.

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Commands to Run in PowerShell
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run python -c "from core.app_registry import APP_CONFIGS; [print(f'{k:18} -> {v.health_endpoint:24} ({v.route_module})') for k, v in APP_CONFIGS.items()]"
```

### 3.2 Actual Observed Output (All 16 `APP_TYPE`s)
| # | `APP_TYPE` | `health_endpoint` | `route_module` | Pattern Note |
|---:|---|---|---|---|
| 1 | `accounts` | `/v1/accounts/health` | `api.accounts.controller` | Multi-router (`7` routers) |
| 2 | `lifecycle` | `/v1/lifecycle/health` | `api.lifecycle.app` | Aggregator (`14` routers incl. `usermgmt`, `preferences`) |
| 3 | `uhe` | `/v1/uhe/health` | `api.uhe.controller` | Standard `/v1/<app>` |
| 4 | `gi` | `/v1/gi/health` | `api.gi.controller` | Standard `/v1/<app>` |
| 5 | `bugi` | `/v1/bugi/health` | `api.bugi.controller` | Standard `/v1/<app>` |
| 6 | `baseami` | `/v1/baseami/health` | `api.baseami.controller` | Standard `/v1/<app>` |
| 7 | `ri` | `/v1/ri/health` | `api.ri.controller` | Standard `/v1/<app>` |
| 8 | `extended_support` | **`/v1/es/health`** | `api.extended_support.controller` | **Exception 1:** uses short prefix `/v1/es` |
| 9 | `chat` | `/v1/chat/health` | `api.chat.controller` | Standard `/v1/<app>` |
| 10 | `audit` | `/v1/audit/health` | `services.audit.controller` | Hosted from `services/` |
| 11 | `subscriptions` | `/v1/subscriptions/health` | `api.subscriptions.controller` | Standard `/v1/<app>` |
| 12 | `notifications` | `/v1/notifications/health` | `services.notifications.controller` | Hosted from `services/` |
| 13 | `routines` | `/v1/routines/health` | `api.routines.controller` | Standard `/v1/<app>` |
| 14 | `flags` | `/v1/flags/health` | `services.flags.controller` | Hosted from `services/` |
| 15 | `bff` | **`/health`** | `bff.controller` | **Exception 2:** root `/health` (no `/v1/bff`) |
| 16 | `ei` | `/v1/ei/health` | `services.ei.controller` | Hosted from `services/` |

### 3.3 Architecture Component Marking (Authentication vs Authorization)

| Component (from `Nexus_HOV_System_Architecture_v26.html`) | Authentication (Sign-In / Who?) | Authorization (Permissions / What?) | Notes |
|---|---|---|---|
| **Route 53 / AWS WAF / CloudFront / S3** | — | — | DNS, edge firewall, CDN & static SPA hosting |
| **React + shadcn SPA** | UX login redirect only | UX route hiding only | Never holds tokens (`bff.sid` cookie only); API enforces security |
| **Internal ALB (`hov-eks-alb`)** | — | — | HTTPS (443) termination & path routing |
| **Okta SSO (`verisk.okta.com`)** | **YES** (primary IdP) | Partial (M2M scopes via access policies) | Issues RS256 JWTs, exposes JWKS; human tiering lives in OpenFGA, not Okta |
| **BFF Pod (`APP_TYPE=bff`)** | **YES** | — | Runs Auth Code + PKCE, sets `bff.sid`, refreshes tokens, injects `Bearer` |
| **Redis** | **YES** (BFF token store) | Indirect (caches FGA results) | Stores server-side tokens for BFF; caches FGA & account details |
| **API Pods (`FGAAuthMiddleware`)** | **YES** (`jwt_validator.py`) | **YES** (Gate 1 `require_scope` + Gate 2 `validate_account_scope`) | Validates JWT RS256/iss/aud/exp/sub, then enforces both gates |
| **OpenFGA + PostgreSQL (FGA Store)** | — | **YES** (Gate 2 ReBAC authority) | Stores tuples (`account_member`, `account_admin`, `platform#admin`, etc.) |
| **DynamoDB / S3 Artifacts / OpenSearch** | — | — | Domain data stores; API pods filter queries using Gate 2 results |

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Key Subtle Details Discovered
> 1. **Why is `bff` different in `install_openapi` (`main.py:151`)?**
>    `install_openapi(app, app_config, bearer=settings.APP_TYPE != "bff")` turns OFF Bearer OpenAPI security on the BFF because browsers talk to the BFF using the `bff.sid` cookie, while domain APIs expect `Authorization: Bearer <JWT>`.
> 2. **FastAPI Router Ordering Trap (`app_registry.py:58-80`):**
>    In `lifecycle`, literal routes (`users_router`, `preferences_health_router`) MUST come before parameterized routes (`usermgmt_router` `/{user_id}`, `preferences_router` `/{user_id}`). Otherwise `GET /v1/preferences/health` gets swallowed as `user_id="health"`. Watch out for this when bundling ARAD's 5 domains in `B1`!
> 3. **Why does `Nexus_HOV_System_Architecture_v26.html` show 11 Core + 7 Support = 18 APIs while `APP_CONFIGS` has 16 keys?**
>    Because `lifecycle` aggregates `usermgmt` (`Users API`), `preferences`, and `lifecycle` into one `APP_TYPE`, and some logical capabilities shown on the diagram (`PHD` + `SHD` = `uhe`, `Reports`/`CI`/`BizUnit`/`Metadata`) are sub-routers or logical surfaces inside `accounts` / `uhe` / `gi`.



### 4.1 Self-Contained Background Primer (Networking, FastAPI & Microservices)

- **Why 4 Edge Layers Exist Before Code Runs:**
  - **Route 53 (DNS):** Translates hostnames (`nexus.hov.verisk.com`) to AWS CloudFront / Load Balancer IPs.
  - **AWS WAF (Web Application Firewall):** Blocks OWASP attacks (SQL injection, XSS payloads, bot floods) *before* requests cost compute.
  - **CloudFront + S3:** Serves compiled static JS/CSS/HTML files (`index.html`, JS bundles) globally over HTTPS and proxies `/api/*` + `/auth/*` same-origin to the BFF.
  - **Internal ALB (Application Load Balancer):** Sits inside Verisk's private VPC (not public internet), terminates HTTPS TLS (port `443`), and routes traffic by host/path (`bff.hov.verisk.com` vs `api.hov.verisk.com/v1/<domain>`).
- **What Is `FastAPI lifespan`?** An async context manager passed to `FastAPI(lifespan=lifespan)` (`@asynccontextmanager`). Code **before `yield`** executes *once* at pod startup (opening HTTP/Redis/OpenFGA pools, fetching OIDC discovery docs); code **after `yield`** executes cleanly on `SIGTERM` pod shutdown.
- **Complete 16 `APP_TYPE` Keys in `APP_CONFIGS` (`app_registry.py`):** 14 standard `/v1/<key>/health` apps (`accounts`, `audit`, `baseami`, `bugi`, `chat`, `ei`, `flags`, `gi`, `lifecycle`, `notifications`, `ri`, `routines`, `subscriptions`, `uhe`) plus 2 path exceptions: **`bff`** → `/health` and **`extended_support`** → `/v1/es/health`.
- **Single Codebase, Many Pods (`APP_TYPE`):** Rather than maintaining 16 separate Git repos, Kubernetes passes `env: APP_TYPE=accounts` into one shared Python container image. `main.py` checks `APP_TYPE` at startup and mounts *only* that domain's FastAPI routers, OpenAPI schema, and startup hooks.

---

## Step 5 — Concept 01 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/core/app_registry.py`, which two `APP_TYPE` entries do NOT follow `/v1/<app_key>/health` for their `health_endpoint`?**
   - A) `accounts` and `lifecycle`
   - B) `bff` and `extended_support`
   - C) `audit` and `flags`
   - D) `ei` and `chat`

2. **In `src/backend/main.py` (`lifespan`), which startup step runs ONLY when `settings.APP_TYPE == "bff"`?**
   - A) `await fga.startup()`
   - B) `setup_telemetry(app)`
   - C) `await initialize_oidc()`
   - D) `register_routes(app)`

3. **Looking at `Nexus_HOV_System_Architecture_v26.html` and `docs/reference/authentication.md`, which components make the *authorization* (permission) decision for a human user's request?**
   - A) CloudFront, AWS WAF, and S3
   - B) Okta JWKS and Redis session storage alone
   - C) `require_scope` (Gate 1) and `validate_account_scope` + OpenFGA/PostgreSQL (Gate 2) inside the API pod
   - D) DynamoDB and the internal ALB

4. **Why is the `lifecycle` entry in `src/backend/core/app_registry.py` (`:42-81`) directly relevant to ARAD's first deployment?**
   - A) It turns off all authentication middleware
   - B) It consolidates multiple domain routers (`usermgmt`, `preferences`, maintenance) into one `APP_TYPE` aggregator deployment via `api.lifecycle.app` without moving domain logic
   - C) It bypasses `FastAPI` and runs raw `uvicorn`
   - D) It connects directly to DynamoDB without `service.py`

5. **What happens if a pod starts with `APP_TYPE=not_a_real_app`?**
   - A) It defaults to `APP_TYPE=accounts`
   - B) It boots only `/health`
   - C) `get_app_config` (`app_registry.py:214-215`) raises `ValueError` and `initialize_application` (`main.py:160-162`) exits with `SystemExit`
   - D) It mounts all 16 `APP_CONFIGS` at once

> [!success]- Self-Check Study Reference (Expand only after answering!)
> 1. **B** (`bff` → `/health`, `extended_support` → `/v1/es/health`)
> 2. **C** (`main.py:52-56`: `if settings.APP_TYPE == "bff": ... await initialize_oidc()`)
> 3. **C** (`FGAAuthMiddleware` + Gate 1 `require_scope` + Gate 2 `validate_account_scope` backed by OpenFGA/PostgreSQL)
> 4. **B** (`REWORK.md:161-162` explicitly copies HOV's `lifecycle` aggregator pattern for ARAD's single API pod + `bff` pod)
> 5. **C** (`app_registry.py:214-215` raises `ValueError`; `main.py:160-162` logs critical and raises `SystemExit`)

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **4/5** (Attempt 1, `2026-12-07`)
- **Answers Submitted:** `1:A, 2:C, 3:C, 4:B, 5:C`
- **Missed Questions:**
  - `1.1`: Which two `APP_TYPE` entries do not use `/v1/<app_key>/health` (answered **A** `accounts` and `lifecycle`; correct **B** `bff` → `/health` and `extended_support` → `/v1/es/health`).
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct ARAD Code Mapping (`REWORK.md` Item `B1`)
| Aspect | Current ARAD (`api/app/main.py`) | Target ARAD (`REWORK.md:145-164`) |
|---|---|---|
| Process split | Single FastAPI monolith (`SessionMiddleware` + routes + OIDC together) | **2 pods:** `APP_TYPE=bff` (`api/bff/`) + 1 aggregator API pod (`api/api/*`) |
| Package layout | `api/app/{auth,models,routes,services,scanners,integrations}` | `api/{main.py,core/,bff/,api/<domain>/,services/}` |
| Route prefix | `/api/...` (`apps`, `promotions`, `tiers`, etc.) | `/v1/<domain>/...` (`inventory`, `scanning`, `governance`, `cost`, `portfolio`) |
| Per-domain files | Separate `routes/` vs `services/` vs `models/tables.py` | Co-located `api/<domain>/{controller.py,service.py,models.py,schema.py}` |
| Data store | SQLite locally / Postgres optional | **Postgres** (kept instead of HOV's DynamoDB, `D9`), plus **Redis** + **OpenFGA** |

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — Exact Changes Needed

> [!warning] Actionable `.md` Updates Identified After Concept 1
> 1. **[`CLAUDE.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/CLAUDE.md#L2-L5):**
>    - **Line 5** says *"versioned routes (`/api/v1`)"* → update during `B1` to **`/v1/<domain>/...`** to match `REWORK.md:160` and HOV.
>    - **Line 2** says *"React and TypeScript with CSS/HTML; build from a pattern library"* → update to **`shadcn/ui` + Tailwind + TanStack Query/Table/Form + Redux Toolkit** per `REWORK.md` Decision `D11`.
> 2. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L24-L35):**
>    - **Lines 26–35 & Repository layout (`:160+`)** still diagram the single-process `FastAPI backend (the BFF) -> SQLite` and `api/app/` layout, Cognito, Trivy/Semgrep, and GitHub topic `arad-app` → update when `B1`/`B2`/`B3` land to document the 2-pod (`bff` + API) HOV layout, `APP_TYPE`, `/v1`, Redis, and OpenFGA.
> 3. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L121):**
>    - **Line 121** in the gap table writes `/api/v1` while **lines 160 & 211** write `/v1/<domain>/...` and `/v1` → confirm with Nawaz and fix line 121 so there is no prefix confusion during `B1`.
>    - **Line 5 & Line 270** reference `OPEN_QUESTIONS_FOR_MANAGER.md`, which is **missing** from the repo on branch `vishal/lab-session` → raise in Nawaz sync.
> 4. **[`PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/PLAN.md#L63-L89) & [`docs/ARAD_Control_Plane_Demo_PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/docs/ARAD_Control_Plane_Demo_PLAN.md#L63-L89):**
>    - Both describe the original Phase 0–8 demo architecture (`api/app/`, Cognito, SQLite). Add a short status banner at the top marking them as the **pre-rework demo plan superseded by `REWORK.md`**.
> 5. **[`docs/ASSUMPTIONS.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/docs/ASSUMPTIONS.md#L55-L58):**
>    - Line 55 still states *"Cognito stands in for Okta"* and omits OpenFGA/Redis/BFF separation → schedule updates as `B2`, `B3`, `B6`, `B7`, `B8` replace the demo stand-ins.
