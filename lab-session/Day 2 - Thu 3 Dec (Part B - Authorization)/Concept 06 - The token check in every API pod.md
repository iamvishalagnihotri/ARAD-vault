---
title: Concept 06 - The token check in every API pod
concept_number: 6
part: B
day: Day 2 - Thu 3 Dec
status: passed
arad_tasks:
  - B1
  - B2
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 06 — The token check in every API pod

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part B (Day 2 - Thu 3 Dec)**
> **Previous:** [[Concept 05 - Machine login (M2M)]] · **Next:** [[Concept 07 - OpenFGA]]
> **Part B Goal:** Answer *"What may Maria do?"* starting at the API pod's front door.
>
> **By the end of Concept 6, you can:**
> 1. Name the exact **middleware execution order** in an API pod, and explain why Starlette runs middlewares in reverse registration order.
> 2. Explain **in-process JWT validation**: `RS256` signature with keys from Okta **JWKS** (cached 1h), then `iss`, `aud`, and `exp`.
> 3. Explain how the principal (**`webflow`** vs **`m2m`**, and `sub` / `scp`) is resolved and attached to `request.state`.
> 4. Distinguish **`401` vs `403` vs `503`** in HOV (and why OpenFGA outage returns `503` with `Retry-After: 1`, never `401` or `200`).

---

## Step 1 — Plain-English Explanation & Visual Map

In Part A, either the BFF (for Maria) or an M2M client got an Okta access token and sent `Authorization: Bearer <JWT>` to an API pod. Now we step **inside the API pod**. Every API pod (regardless of `APP_TYPE`) runs the **same** middleware stack built by `setup_middlewares` (`core/middleware.py`):

1. **Middleware Stack (Remember: Last Added = Runs First!):**
   Starlette's `app.add_middleware()` wraps the app from inside out. So in `_setup_api_middlewares` (`core/middleware.py:124-171`), `FGAAuthMiddleware` is added *first* so it runs *after* outer transport/hygiene layers:
   `OTel` → `ServerError` → `CORS` → `ProxyHeaders` → `RequestTracking` (`X-Correlation-ID` / `X-Request-ID`) → `RetryAfterHeader` → `RouteAwareSlowAPI` (default IP rate limit) → **`FGAAuthMiddleware`** → `ExceptionMiddleware` → **Router** (`require_scope` + endpoint).
2. **Inside `FGAAuthMiddleware.dispatch` (`fga_auth_middleware.py:72-220`):**
   - **Skip** exact `health_endpoint` and `OPTIONS` preflights.
   - **Local-only escape hatch:** if `DISABLE_AUTH=true`, inject a `dev-bypass` platform-admin context and log a `WARNING`.
   - **Validate JWT in-process (`jwt_validator.py`):** Fetch Okta's public signing key via `PyJWKClient` (cached **1 hour**), verify **`RS256`** signature (rejecting `HS256`/`none`), and verify **`aud == EXPECTED_AUDIENCE`**, **`iss == OKTA_ISSUER`**, and **`exp`** (not expired), plus **`sub`** non-empty.
   - **Classify principal & resolve FGA scope:** Presence of non-null **`uid`** → `"webflow"` (calls OpenFGA `fga.resolve_scope` to fetch accessible/admin accounts); absent/`null` `uid` → `"m2m"` (skips OpenFGA account restriction).
3. **Why `401` vs `403` vs `503`:**
   - **`401 Authentication failed`:** Missing/malformed `Bearer` header, bad signature, expired token, wrong `iss`/`aud`, missing `sub`, or JWKS unreachable. *(Client should get a new token once.)*
   - **`503 Service unavailable` (`Retry-After: 1`):** JWT was **valid**, but **OpenFGA is down**. HOV fails closed and returns `503` (NOT `401`!) so clients don't waste effort refreshing a perfectly good Okta token.
   - **`403 Forbidden`:** Returned *later* in the Router/handler when the caller is authenticated (`401` passed) and OpenFGA answered (`503` didn't happen), but the caller lacks the required **scope** (Gate 1) or **account permission** (Gate 2).

```mermaid
flowchart TD
    REQ["Incoming Request -> API Pod"] --> OUTER["Outer Middlewares:<br/>OTel -> ServerError -> CORS -> ProxyHeaders -> RequestTracking -> RetryAfter -> SlowAPI"]
    OUTER --> FGA{"FGAAuthMiddleware.dispatch()"}
    FGA -->|"path == health_endpoint or OPTIONS"| ROUTER["Router / Endpoint"]
    FGA -->|"DISABLE_AUTH=true (dev ONLY!)"| BYPASS["Inject dev-bypass platform_admin<br/>(WARNING logged)"] --> ROUTER
    FGA -->|"Missing / bad Bearer header"| E401["401 Authentication failed"]
    FGA -->|"PyJWT RS256 + JWKS + iss/aud/exp + sub"| JWT_OK{"Valid JWT?"}
    JWT_OK -->|"Invalid / expired / bad JWKS"| E401
    JWT_OK -->|"Valid: uid present -> webflow; else m2m"| RES["fga.resolve_scope(uid, flow)"]
    RES -->|"FGAError (OpenFGA unreachable)"| E503["503 Service unavailable + Retry-After: 1"]
    RES -->|"OK -> set request.state.token_data & user_access"| ROUTER
    ROUTER -->|"Gate 1 require_scope / Gate 2 fails"| E403["403 Forbidden"]
    ROUTER -->|"All pass"| OK["2xx Handler Response"]
```

> [!abstract] 1-Line Jargon Glossary
> - **JWKS (JSON Web Key Set):** Okta's public-key endpoint (`OKTA_JWKS_URI`) used by `PyJWKClient` to verify `RS256` token signatures locally without calling Okta on every request.
> - **`RS256`:** Asymmetric RSA + SHA-256 JWT signing algorithm — Okta signs with its private key; API pods verify with Okta's public JWKS keys.
> - **`iss` & `aud`:** Expected issuer (`OKTA_ISSUER`) and audience (`EXPECTED_AUDIENCE`) checked to block tokens minted for other apps or environments.
> - **`request.state.user_access`:** Normalized auth dictionary (`uid`, `flow`, `account_ids`, `admin_account_ids`, `is_platform_admin`, `is_platform_app`, `is_infra_admin`, `is_read_unrestricted`, `scopes`) built once per request by `FGAAuthMiddleware`.
> - **Fail Closed (`503`):** Refusing access when OpenFGA is unreachable rather than letting callers through.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Middleware Registration & Execution Order (`src/backend/core/middleware.py` & `docs/reference/request-pipeline.md`)
- **`setup_middlewares` (`middleware.py:114-121`):** Switches on `settings.APP_TYPE == "bff"` vs all API pods (`_setup_api_middlewares` at `:124-171`).
- **Registration order in `_setup_api_middlewares` (`:128-171`):**
  1. `FGAAuthMiddleware` (`:129`, registered first → runs innermost, right before `ExceptionMiddleware` & Router)
  2. `RouteAwareSlowAPIMiddleware` (`:135`, runs *before* `FGAAuthMiddleware` on the way in, applying `RATE_LIMIT_PER_SECOND` per IP)
  3. `RetryAfterHeaderMiddleware` (`:139`, strips `Retry-After` on anything except `429`/`503`)
  4. `RequestTrackingMiddleware` (`:142`, sets/propagates `x-correlation-id` and generates `x-request-id`)
  5. `ProxyHeadersMiddleware` (`:146`, trusts `X-Forwarded-For` / `X-Forwarded-Proto` only from `TRUSTED_PROXY_CIDRS`)
  6. `CORSMiddleware` (`:149-171`, registered last → runs outermost among app middlewares, under `ServerErrorMiddleware` and `OpenTelemetryMiddleware`, per `request-pipeline.md:50-65`).

### 2.2 In-Process JWT Validation (`src/backend/services/auth/jwt_validator.py:34-70`)
```python
class JWTValidator:
    def __init__(self) -> None:
        self._jwks_client = PyJWKClient(
            settings.common.OKTA_JWKS_URI,
            cache_keys=True,
            lifespan=3600,
        )

    async def validate(self, token: str) -> ValidatedToken:
        signing_key = await asyncio.to_thread(self._jwks_client.get_signing_key_from_jwt, token)
        payload: dict = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.common.EXPECTED_AUDIENCE,
            issuer=settings.common.OKTA_ISSUER,
        )
        flow = _detect_flow(payload)  # "webflow" if uid is not None else "m2m"
        return ValidatedToken(payload=payload, flow=flow)
```
- **Settings defaults (`core/settings.py:793-795, 853`):**
  - `OKTA_ISSUER = "https://verisk.oktapreview.com/oauth2/aus2byuia06BJYmgW0h8"`
  - `OKTA_JWKS_URI = "https://verisk.oktapreview.com/oauth2/aus2byuia06BJYmgW0h8/v1/keys"`
  - `EXPECTED_AUDIENCE = "api://default"`
  - `DISABLE_AUTH = False`

### 2.3 `FGAAuthMiddleware.dispatch` (`src/backend/services/auth/fga_auth_middleware.py:72-242`)
1. Bypass `self.health_endpoint` (`:82-83`) and `OPTIONS` (`:86-87`).
2. `DISABLE_AUTH` (`:90-106`): logs `WARNING` and sets `uid="dev-bypass"`, `flow="webflow"`, `is_platform_admin=True`, `scopes=[]`.
3. Extract `Authorization: Bearer <token>` (`:109-117`) → `401` if missing/malformed.
4. `await get_jwt_validator().validate(raw_token)` (`:122`) → `401` on `JWTValidationError` (`:128`) or JWKS service error (`:134`).
5. Require `sub` (`:141-144`) → `401` `"Token missing subject claim"`. Parse `scp` whether list or space-separated string (`:147-150`).
6. Call `await fga.resolve_scope(uid=uid, flow=flow)` (`:167-170`). On `FGAError` → `503` with `Retry-After: 1` (`:199-204, 234-242`).
7. Set `request.state.token_data` and `request.state.user_access` (`:207-218`).

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Unit Tests Run
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/shared/auth/test_jwt_validator.py -v
```
- **Observed Result:** **`10 passed in 1.25s`** (covers valid webflow, valid m2m, `uid=None` → `m2m`, expired token, wrong `aud`, wrong `iss`, bad signature).

### 3.2 Local Run with `DISABLE_AUTH=true` (`getting-started.md` §7)
To run an API locally in PowerShell with `DISABLE_AUTH=true`:
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
$env:ENVIRONMENT="dev"; $env:APP_TYPE="gi"; $env:DISABLE_AUTH="true"
uv run uvicorn main:app --reload --host localhost --port 8000
# Then open http://localhost:8000/v1/gi/docs
```
*(We verified in-process via `TestClient`:)*
- **`APP_TYPE=gi` (`DISABLE_AUTH=true`):**
  - `GET /v1/gi/docs` → **`200 OK`** (Swagger UI HTML). Logs showed:
    - `WARNING Auth: DISABLE_AUTH is True — bypassing authentication`
    - `Scope validation passed (platform admin bypass)` (`uid="dev-bypass"`)
  - `GET /v1/gi/health` → **`503 Service Unavailable`** (skips auth, then fails on DynamoDB `DescribeTable("HOV-GI-AMI-Cache")` because we have no Verisk AWS tables locally — confirming `HOV_LAB.md`'s note).
- **Interesting quirk found on `APP_TYPE=accounts`:**
  - `GET /v1/accounts/docs` hit `get_single_account` (`api/accounts/controller.py:1207`) because `accounts` registers `/v1/accounts/{account_id}` before `setup_docs_endpoints` adds `/v1/accounts/docs`! So `gi` (or `main.app.openapi()` export) works cleanly without hitting DynamoDB.

### 3.3 What `DISABLE_AUTH=true` Skips & Why It Must NEVER Reach Production
- **What it skips (`fga_auth_middleware.py:90-106`):**
  1. Extracting and validating the `Bearer` JWT (`RS256`, `iss`, `aud`, `exp`, `sub`)
  2. Calling OpenFGA (`fga.resolve_scope`)
  3. Injects `uid="dev-bypass"`, `is_platform_admin=True` — which also bypasses **both** `require_scope` (Gate 1) and `validate_account_scope` (Gate 2) for every route! (Notice: `scopes=[]` and `is_platform_app=False`, so M2M-only writes and identity-reading routes like `/v1/preferences/*` still fail, per `getting-started.md:194-195`.)
- **Why never in prod:** Any unauthenticated HTTP request to the pod immediately gains full platform-admin read/write access across every tenant account!

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Implementation Details
> 1. **Why is `asyncio.to_thread(...)` used around `get_signing_key_from_jwt` (`jwt_validator.py:49`)?**
>    PyJWT's `PyJWKClient` uses blocking `urllib` under the hood to fetch JWKS keys on cache miss/refresh (every 1h). Running it in a worker thread stops it from blocking FastAPI's asyncio event loop!
> 2. **Why `RouteAwareSlowAPIMiddleware` runs *before* `FGAAuthMiddleware`:**
>    Rate limiting sits *outside* JWT/FGA checks (`middleware.py:129-135`, `request-pipeline.md:143`) so an unauthenticated flood of garbage tokens gets `429`'d before burning CPU on RSA verification or hitting OpenFGA.


### 4.1 Self-Contained Background Primer (ASGI Middleware Onion, RS256 Crypto & Status Codes)

- **Why Starlette Middleware Runs Inside-Out on Registration:** Calling `app.add_middleware(A)` then `app.add_middleware(B)` wraps `app` like an onion: `B(A(router))`. Therefore the *last* registered middleware runs *first* on incoming requests (CORS preflight + Rate Limit stop junk early before JWT/RSA math executes!) and *last* on outgoing responses.
- **How `RS256` JWKS Verification Works Offline:**
  1. Okta holds a **private RSA key** to sign JWTs (`alg="RS256"`).
  2. Every HOV pod downloads Okta's **public RSA keys** once per hour (`PyJWKClient(..., lifespan=3600)`) from `OKTA_JWKS_URI`.
  3. On each API request, `jwt.decode(..., algorithms=["RS256"])` verifies the mathematical RSA signature locally in ~1–3 ms (`0` Okta network calls!). Hardcoding `algorithms=["RS256"]` blocks classic JWT confusion attacks (`alg="none"` or tricking an RSA public key into an `HS256` HMAC secret).
- **Clear API Contract for Clients (`401` vs `403` vs `503`):**
  - **`401 Unauthorized`:** *Identity failed* — missing/expired/tampered JWT. Client action: re-authenticate or refresh token once.
  - **`403 Forbidden`:** *Authenticated, but denied permission* — missing scope (Gate 1) or lacking account relation in OpenFGA (Gate 2). Retrying the same token won't help.
  - **`503 Service Unavailable` + `Retry-After: 1`:** *Identity succeeded, downstream dependency unavailable* — OpenFGA is unreachable, so HOV fails closed without falsely blaming Maria's token as `401`.

---

## Step 5 — Concept 06 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/core/middleware.py` (`_setup_api_middlewares`), `FGAAuthMiddleware` is registered first via `app.add_middleware(...)` before `RouteAwareSlowAPIMiddleware`, `RequestTrackingMiddleware`, and `CORSMiddleware`. In what order do they execute on an incoming request?**
   - A) `FGAAuthMiddleware` runs first, before `CORSMiddleware` and `SlowAPI`
   - B) `CORSMiddleware` → `ProxyHeaders` → `RequestTracking` → `SlowAPI` → `FGAAuthMiddleware` (last added runs outermost)
   - C) All middlewares execute concurrently in `asyncio.gather`
   - D) Middleware order is alphabetical by class name

2. **In `src/backend/services/auth/jwt_validator.py:49-56`, which checks are performed when validating a Bearer token?**
   - A) `HS256` shared secret + database lookup
   - B) `RS256` signature via Okta JWKS (cached 1h), `aud == EXPECTED_AUDIENCE`, `iss == OKTA_ISSUER`, and `exp`
   - C) Only base64-decoding the payload without signature verification
   - D) Calling Okta's `/v1/introspect` endpoint on every request

3. **If a caller sends a valid, unexpired Okta JWT, but OpenFGA is temporarily unreachable (`FGAError` in `fga_auth_middleware.py:199-204`), what HTTP status and header does HOV return?**
   - A) `200 OK` (fail open using JWT scopes only)
   - B) `401 Unauthorized` so the client refreshes its token
   - C) `503 Service unavailable` with `Retry-After: 1` (fail closed without blaming the token)
   - D) `403 Forbidden`

4. **Why does `fga_auth_middleware.py:147-150` check `isinstance(raw_scopes, str)` when reading the `scp` claim?**
   - A) Okta / OAuth issuers can encode `scp` either as a JSON list of strings or as a single space-separated string
   - B) `scp` is actually the user's encrypted password
   - C) M2M tokens always put `uid` inside `scp`
   - D) `scp` contains the CORS origin header

5. **What does setting `DISABLE_AUTH=true` do in `fga_auth_middleware.py:90-106`, and why is it strictly dev-only?**
   - A) It disables HTTPS redirect only
   - B) It skips JWT validation and OpenFGA completely and injects `uid="dev-bypass"` with `is_platform_admin=True`, granting unauthenticated callers full admin access across accounts
   - C) It sets `rate_limiter` to 0 requests/sec
   - D) It switches Okta from `oktapreview.com` to `okta.com`

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **4/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `6.4`: Why does `fga_auth_middleware.py:147-150` check `isinstance(raw_scopes, str)` when reading the `scp` claim?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Items `B1` and `B2`)
- **Today in ARAD (`api/app/main.py` & `api/app/auth/deps.py`):**
  - ARAD's API does **not** validate Bearer JWTs at all — it trusts the `arad_session` cookie directly via `SessionMiddleware` and looks up `User` by email in SQLite/Postgres.
  - And ARAD's `AUTH_MODE=dev` (`PLAN.md:151`) has an explicit safety guard: *refuses to start unless `ENV=local`*.
- **Target ARAD (`B1` + `B2`):**
  - `B1` (Nawaz `core/` + Vishal domain moves): Sets up `core/middleware.py`, `core/exceptions.py`, `core/settings.py`, `RequestTrackingMiddleware`, `CORSMiddleware`.
  - `B2` (Vishal): Adds **`jwt_validator.py`** (`PyJWT` + `PyJWKClient` caching Okta JWKS, `RS256`, `OKTA_ISSUER`, `EXPECTED_AUDIENCE`, `_detect_flow` on `uid`) and **`fga_auth_middleware.py`** (`FGAAuthMiddleware` returning `401` on invalid JWT, `503 + Retry-After: 1` on FGA outage, bypassing only `/v1/.../health` and `OPTIONS`).
  - Keep ARAD's fail-fast startup guard (like `REWORK.md:98` / `PLAN.md:151`): if `DISABLE_AUTH=true` is ever set outside `local`/`dev`, refuse to boot!

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` Updates & Notes After Concept 6
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L68-L77):**
>    - Currently documents `AUTH_MODE=dev` with the seeded user-picker login page in the monolith. Once `B2` splits BFF + API pods and adds JWT validation (`FGAAuthMiddleware`), document how local dev runs (either BFF + Okta Integrator / `AUTH_MODE=dev` on BFF, or `DISABLE_AUTH=true` strictly guarded to `ENV=local` on API pods).
> 2. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L149,L157,L212) (`B1` / `B2`):**
>    - Ensure `B1`'s `core/middleware.py` copies HOV's registration order (so `FGAAuthMiddleware` sits inside CORS, ProxyHeaders, RequestTracking, and SlowAPI), and ensure `setup_docs_endpoints` (`main.py:190`) doesn't collide with `/{id}` catch-all routes (the `/v1/accounts/docs` trap we observed in Step 3!).
