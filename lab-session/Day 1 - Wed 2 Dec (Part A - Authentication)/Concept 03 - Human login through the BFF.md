---
title: Concept 03 - Human login through the BFF
concept_number: 3
part: A
day: Day 1 - Wed 2 Dec
status: passed
arad_tasks:
  - B2
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 03 — Human login through the BFF

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part A (Day 1 - Wed 2 Dec)**
> **Previous:** [[Concept 02 - Okta as HOV sets it up]] · **Next:** [[Concept 04 - The BFF session]]
>
> **By the end of Concept 3, you can:**
> 1. Walk through the **OIDC Authorization Code + PKCE** login flow step by step: redirect, sign-in at Okta, callback, code exchange, and silent scope top-up.
> 2. Explain **PKCE** (`code_verifier` and `code_challenge`), **`state`** (anti-CSRF for callbacks), and **`nonce`** (binds ID token to login), and identify where HOV creates, stores, and checks each (including the real fact that HOV omits `nonce`).
> 3. Explain **why the browser never receives an OAuth token**.
> 4. Explain how the BFF resolves the user's **strongest OpenFGA role** (`platform_admin` > `account_admin` > `member`) and tops up scopes accordingly.

---

## Step 1 — Plain-English Explanation & Visual Map

When Maria clicks **Sign in** in the Nexus SPA, the browser never talks to Okta's token endpoint and never sees an access token, refresh token, or ID token. Everything runs through the **BFF** (`APP_TYPE=bff`):

1. **Redirect (`GET /auth/login`):** The BFF generates a random secret **`code_verifier`**, hashes it into **`code_challenge`** (PKCE `S256`), generates a random **`state`** (anti-CSRF token), sanitizes `return_to` (open-redirect guard), saves them in Maria's **server-side session**, and redirects her browser (`302`) to Okta.
2. **Sign-in at Okta:** Maria authenticates at Okta (and Okta checks she is in the Nexus portal group from Concept 2). Okta remembers the `code_challenge` and redirects her browser back to `/auth/callback?code=...&state=...`.
3. **Callback & Code Exchange (`GET /auth/callback`):** The BFF verifies `state` matches what it saved in Maria's session (stopping forged callbacks). It then sends `code` + the secret **`code_verifier`** directly over HTTPS (server-to-server) to Okta's `/v1/token` endpoint. Okta hashes `code_verifier` to verify it matches `code_challenge` and returns `access_token`, `refresh_token`, and `id_token` to the BFF.
4. **Role Resolution & Scope Top-up:** The BFF stores the tokens in **Redis** (only sending Maria an HttpOnly `bff.sid` cookie), queries OpenFGA for Maria's strongest role (`platform_admin` > `account_admin` > `member`, plus `infra_admin`), and if her initial `BASE_SCOPES` token is missing any scopes for that tier, performs a second **silent redirect (`prompt=none`)** to Okta to mint a full-scope token.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser (SPA)
    participant BFF as BFF Pod (bff.hov.verisk.com)
    participant R as Redis (Session + Tokens)
    participant O as Okta Auth Server
    participant FGA as OpenFGA

    B->>BFF: GET /auth/login?return_to=/accounts
    Note over BFF: Sanitize return_to, create PKCE (verifier + S256 challenge) & state
    BFF->>R: Save pkce{code_verifier, state, original_uri, redirect_uri} in session
    BFF-->>B: 302 Redirect -> Okta /authorize (state, code_challenge, BASE_SCOPES)
    B->>O: User signs in (Nexus group checked)
    O-->>B: 302 Redirect -> /auth/callback?code=...&state=...
    B->>BFF: GET /auth/callback?code=...&state=...
    Note over BFF: Check state == session.pkce.state (400 if mismatch)
    BFF->>O: POST /v1/token (code + code_verifier + redirect_uri)
    O-->>BFF: access_token + refresh_token + id_token (tokens stay server-side!)
    BFF->>R: Store tokens in Redis + populate session identity
    BFF->>FGA: get_user_role(fga_uid) + is_infra_admin(fga_uid)
    FGA-->>BFF: Strongest role (platform_admin > account_admin > member)
    alt Missing scopes for role tier
        BFF-->>B: 302 Silent Re-auth (prompt=none, target_scopes, fresh PKCE/state)
        B->>O: Silent authorize -> callback -> store upgraded tokens
    end
    BFF-->>B: 302 Redirect -> frontend_origin + original_uri (bff.sid HttpOnly cookie only)
```

> [!abstract] 1-Line Jargon Glossary
> - **PKCE (Proof Key for Code Exchange):** Binds the login start (`code_challenge = SHA256(verifier)`) to the token exchange (`code_verifier`) so a stolen `code` is useless without the server's secret verifier.
> - **`state`:** Random per-login UUID stored in the BFF session and checked on callback to prevent login CSRF / forged callbacks.
> - **`nonce`:** Standard OIDC random value tying an `id_token` to the originating request to stop ID-token replay *(see Step 2 note on HOV!)*.
> - **`BASE_SCOPES`:** Minimal OIDC scopes (`openid profile email offline_access`) requested on the first login hop before the user's FGA role is known.
> - **Silent Re-auth (`prompt=none`):** Second background OIDC redirect using the active Okta session to mint role-specific scopes without prompting the user again.
> - **Open Redirect:** Vulnerability where an attacker passes `?return_to=https://evil.com` so the callback redirects the user off-site.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 OIDC Discovery, PKCE & Token Exchange (`src/backend/bff/service.py`)
- **`initialize_oidc()` (`service.py:73-89`):** Called once in `main.py:55` when `APP_TYPE == "bff"`. Fetches `{OKTA_ISSUER_URL}/.well-known/openid-configuration` and caches `_oidc_config` (`authorization_endpoint`, `token_endpoint`, `revocation_endpoint`, `end_session_endpoint`).
- **`generate_pkce()` (`service.py:124-128`):**
  ```python
  code_verifier = secrets.token_urlsafe(64)
  digest = hashlib.sha256(code_verifier.encode()).digest()
  code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
  return {"code_verifier": code_verifier, "code_challenge": code_challenge}
  ```
- **`build_authorization_url(...)` (`service.py:131-154`):** Builds the Okta `/authorize` URL with `response_type="code"`, `state`, `code_challenge`, `code_challenge_method="S256"`, `redirect_uri`, and optional `prompt` / `login_hint`.
- **`exchange_code_for_tokens(...)` (`service.py:157-171`):** Server-to-server `POST` to `oidc["token_endpoint"]` sending `grant_type="authorization_code"`, `code`, `redirect_uri`, `code_verifier`, and `client_secret` (if configured).
- **`decode_jwt_claims(token)` (`service.py:214-223`):** Base64-decodes the JWT payload without signature check because the BFF received the token directly over TLS from Okta's `token_endpoint`.

> [!warning] Crucial Real-Code Fact About `nonce` in HOV
> We searched all of `src/backend/bff/*.py` for `nonce`: **HOV's BFF does NOT generate, send, or verify `nonce`**. `build_authorization_url` (`service.py:140-149`) sends `state` and `code_challenge`, and `decode_jwt_claims` (`service.py:214-223`) only decodes the payload. Security relies on **HTTPS backchannel exchange + PKCE `code_verifier` + `state` check**. (In ARAD `B2`, if you use Authlib or keep HOV's custom client, know both the OIDC theory of `nonce` and that HOV omits it!)

### 2.2 Login, Open-Redirect Guard & Callback (`src/backend/bff/controller.py`)
- **Origin & Callback Allowlist (`controller.py:63-108`):** `_detect_frontend_origin` validates `Origin`/`Referer` against `FRONTEND_URL` + `EXTRA_ALLOWED_ORIGINS`. `_callback_url_for` uses `http://localhost:<port>/auth/callback` for local Vite dev (because `SameSite=Lax` cookies wouldn't flow cross-site to `bff-qa`) and `BFF_CALLBACK_URL` in deployed envs.
- **`_sanitize_return_to(return_to)` (`controller.py:114-123`):**
  ```python
  if not return_to.startswith("/") or return_to.startswith(("//", "/\\")):
      return "/"
  return return_to
  ```
- **`GET /auth/login` (`controller.py:142-185`):**
  - Sanitizes `return_to` (`:144`), creates `pkce` (`:145`) and `state = str(uuid.uuid4())` (`:146`).
  - Stores `code_verifier`, `state`, `flow="initial"`, `original_uri`, `frontend_origin`, and exact `redirect_uri` inside `request.state.session["pkce"]` (`:164-175`).
  - Redirects to Okta with `BASE_SCOPES` (`["openid", "profile", "email", "offline_access"]` per `core/settings.py:528`).
- **`GET /auth/callback` (`controller.py:190-390`):**
  - Checks `pkce` and `pkce.get("state") != state` → returns **`400`** *"Invalid OAuth state"* (`:222-228`).
  - Exchanges `code` + `pkce["code_verifier"]` + exact `callback_url` (`:236-238`).
  - Reads `fga_uid` from `access_token` `sub` (`:249`) and display identity (`email`, `name`, `groups`, Okta UID `sub`) from `id_token` (`:243-251`).
  - Stores token set in Redis via `service.store_token(session_id, token_data)` (`:304`), populates session, emits `hov.auth.login` audit event (`:323-330`).
  - Evaluates `user_role = await service.get_user_role(fga_uid, groups)` (`:314`) and `target_scopes = service.get_scopes_for_role(user_role, is_infra_admin)` (`:331`).
  - If `missing_scopes` is non-empty (`:332-376`), triggers **silent re-auth** (`flow="reauth"`, `prompt="none"`, `login_hint=email`, fresh PKCE + `state`)!

### 2.3 Strongest Role & Scope Tier Mapping (`src/backend/bff/service.py:470-614`)
- `_resolve_user_permissions` (`:529-541`) runs 4 FGA checks in parallel (`is_platform_admin`, `get_accessible_account_ids`, `get_admin_account_ids`, `is_infra_admin`) and picks the **strongest** tier:
  1. `platform_admin` (`is_admin` true) → `PLATFORM_ADMIN_SCOPES`
  2. `account_admin` (`admin_ids` non-empty) → `ACCOUNT_ADMIN_SCOPES`
  3. `member` (otherwise) → `MEMBER_SCOPES`
  - Plus if `is_infra_admin`, `get_scopes_for_role` (`:609-611`) unions `INFRA_ADMIN_EXTRA_SCOPES`.
  - If OpenFGA is unconfigured or down, `_fallback_role_from_groups` (`:457-467`) falls back to Okta group keywords (`_ADMIN_GROUP_KEYWORDS`, `"account"`).

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Commands
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/bff -q
uv run pytest tests/bff/test_controller_login_return_to.py -v
```
- **Observed Result:** `tests/bff -q` passed (`100%`), and `tests/bff/test_controller_login_return_to.py` passed **`12 passed in 2.22s`**.

### 3.2 Exact Lifecycle Table (Create → Store During Redirect → Check on Callback)
| Parameter | Created at (`file:line`) | Stored during redirect (`file:line`) | Checked on callback (`file:line`) |
|---|---|---|---|
| **PKCE `code_verifier` & `code_challenge`** | `bff/controller.py:145` → `bff/service.py:124-128` (`secrets.token_urlsafe(64)` + SHA-256 `S256`) | `request.state.session["pkce"]["code_verifier"]` (`bff/controller.py:164-175`, backed by Redis session) | Sent by BFF to Okta `/v1/token` (`bff/controller.py:236-238`, `bff/service.py:165`); **Okta** hashes and verifies against `code_challenge` |
| **`state`** | `bff/controller.py:146` (`str(uuid.uuid4())`) | `request.state.session["pkce"]["state"]` (`bff/controller.py:168`) | `bff/controller.py:223` (`if not pkce or pkce.get("state") != state:` → `400`) |
| **`nonce`** | **Not created in HOV** | **Not stored in HOV** | **Not checked in HOV** (`decode_jwt_claims` at `bff/service.py:214-223` only base64-decodes; relies on PKCE + direct TLS token exchange) |

### 3.3 `tests/bff/test_controller_login_return_to.py` Case Explained
- **`test_non_relative_values_coerce_to_root` (`:26-39`):** Tests inputs like `"https://evil.com"`, `"//evil.com"` (protocol-relative URL), `"/\\evil.com"` (backslash confusion in browsers), `"javascript:alert(1)"`, `"accounts"`, and `""`. All coerce to `"/"` because `callback` redirects to `frontend_origin + original_uri` (`bff/controller.py:383`) — without this sanitizer, `/auth/login?return_to=//evil.com` would turn into an open redirect to `evil.com` right after Okta sign-in!

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Implementation Details
> 1. **Two different `sub` claims (`controller.py:243-251`):**
>    In HOV, the **`id_token`** carries Okta's internal UID as `sub` plus display claims (`email`, `name`, `groups`), while the **`access_token`** carries the FGA-registered subject (`fga_uid`, e.g. `I35582@verisk.com`) as `sub`. That's why `controller.py:249-251` carefully separates `fga_uid = at_claims.get("sub") ...` from `session_uid = id_claims.get("sub")`.
> 2. **Why does silent re-auth return cleanly if Okta replies `login_required` (`controller.py:209-215`)?**
>    If `prompt=none` fails (`login_required` / `interaction_required` / `consent_required`) **and** `reauth_state["initial_token_stored"]` is already true, Maria still has her initial token in Redis, so the BFF clears `pkce`/`reauth_state` and redirects her into the app instead of trapping her in a login loop!


### 4.1 Self-Contained Background Primer (PKCE, `state`, Open Redirects & `prompt=none`)

- **Why PKCE (`S256`) Prevents Authorization Code Interception:** When the browser returns from Okta with `?code=ABC`, an attacker who snoops that short-lived `code` still cannot exchange it at `/v1/token` because Okta computes `BASE64URL(SHA256(code_verifier))` and requires it to equal the `code_challenge` submitted when login started. Only the BFF possesses `code_verifier` (stored privately in Redis).
- **Why `state` Stops Login CSRF:** Suppose an attacker tricking Maria clicks `https://bff.../auth/callback?code=ATTACKER_CODE&state=FAKE`. Before trusting `code`, the BFF confirms `state == session["pkce"]["state"]`. Without an exact per-browser-session match, Maria could silently be logged into the attacker's account!
- **Why Open Redirect Sanitization Matters (`validate_return_to`):** A naive redirect `Location: {frontend_origin}{return_to}` turns dangerous if `return_to` is `"//evil.com"` (browsers interpret protocol-relative `//evil.com` as `https://evil.com`) or `"/\\evil.com"` (normalized by browsers to `//evil.com`). Coercing anything not starting with a single `/` (and not starting with `//` or `/\`) to `"/"` neutralizes phishing redirects.
- **How Silent Re-auth (`prompt=none`) Upgrades Scopes Invisibly:** Initial sign-in only asks for `BASE_SCOPES` because the BFF doesn't know Maria's OpenFGA role yet. After storing her initial token and discovering she is a `platform_admin`, the BFF sends a quick browser redirect to Okta with `prompt=none` — because Maria already has an active Okta SSO cookie, Okta immediately returns a fresh `code` with full admin scopes *without* showing a login screen again.

---

## Step 5 — Concept 03 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/bff/controller.py`, where are `state` and the PKCE `code_verifier` stored while the browser is away at Okta signing in?**
   - A) In query parameters of the browser URL
   - B) In `localStorage` on the React SPA
   - C) In the server-side session under `request.state.session["pkce"]`
   - D) Inside the `id_token` returned by `/auth/login`

2. **What does `GET /auth/callback` (`bff/controller.py:222-228`) do if the `state` query parameter does not match `session["pkce"]["state"]`?**
   - A) Silently starts a new login with `prompt=none`
   - B) Returns HTTP `400` (`Invalid OAuth state`) to block possible CSRF / forged callbacks
   - C) Falls back to `decode_jwt_claims` without exchanging the code
   - D) Logs a warning and redirects to `return_to` anyway

3. **Why does HOV's `tests/bff/test_controller_login_return_to.py` verify that `"//evil.com"` and `"/\\evil.com"` coerce to `"/"`?**
   - A) Because `return_to` is stored as `original_uri` and concatenated onto `frontend_origin` on callback, so non-relative paths would create an open-redirect vulnerability
   - B) Because Okta rejects relative paths in `redirect_uri`
   - C) Because Redis keys cannot contain slashes
   - D) Because `return_to` is passed as an OpenFGA tuple object

4. **Why does the BFF never send the `access_token` or `refresh_token` back to the browser?**
   - A) Browsers cannot parse JSON payloads from `/v1/token`
   - B) Keeping tokens server-side in Redis behind an HttpOnly `bff.sid` cookie prevents XSS or browser storage from stealing OAuth tokens
   - C) Okta forbids BFF servers from reading `access_token` claims
   - D) FastAPI `RedirectResponse` strips HTTP-only headers

5. **How does `bff/controller.py` + `bff/service.py` ensure a newly signed-in human gets scopes matching their strongest role (`platform_admin` > `account_admin` > `member`)?**
   - A) Okta reads OpenFGA directly during `/authorize`
   - B) `/auth/login` requests `BASE_SCOPES`, `/auth/callback` resolves the strongest role in OpenFGA (`_resolve_user_permissions`) and maps it via `get_scopes_for_role`, and if any target scopes are missing it runs a silent re-auth (`prompt="none"`)
   - C) The React SPA computes the role in JavaScript and posts it to `/auth/callback`
   - D) `/auth/login` always prompts the user twice interactively

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **4/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `3.3`: Why does HOV's `tests/bff/test_controller_login_return_to.py` verify that `"//evil.com"` and `"/\evil.com"` coerce to `"/"`?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Item `B2` — Owned by Vishal!)
Look at how ARAD works **today** ([`api/app/routes/auth.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/app/routes/auth.py#L21-L100) & [`api/app/main.py`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/api/app/main.py#L69-L88)):
- Today, ARAD uses Starlette's `SessionMiddleware` inside the monolith, calls Authlib `oidc.authorize_redirect` / `authorize_access_token` with `code_challenge_method="S256"`, maps `cognito:groups` → 1 of 5 DB roles, writes `request.session["user"] = {"email": ..., "sub": ...}`, and **throws away the OIDC tokens** (`auth.py:23`).
- In **`B2` (your L-sized Week 3 task)**:
  1. Move login/callback/logout out of `api/app/routes/auth.py` into **`api/bff/`** (`APP_TYPE=bff`).
  2. Keep tokens server-side in **Redis** instead of throwing them away (covered in depth in Concept 4).
  3. Add `_sanitize_return_to` + `Origin`/`Referer` allowlist (`_detect_frontend_origin`) like HOV's `bff/controller.py:63-123` — currently ARAD hardcodes `RedirectResponse(settings.web_base_url)` (`auth.py:60`).
  4. Resolve role/access via **OpenFGA** instead of Cognito groups (`role_from_groups` at `auth.py:47` goes away in `B2`/`B4`).
  5. Note: ARAD's `AUTH_MODE=dev` local-only switcher (`auth.py:63-80`) can remain strictly gated by `ENV=local` as a developer convenience if needed during transition (`REWORK.md:58` fallback rule).

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` & Design Notes After Concept 3
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L27-L28,L70) & [`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L80-L82):**
>    - `REWORK.md:80-82` accurately describes today's demo (*"tokens are thrown away after sign-in, and the cookie holds only the email"*). Once `B2` ships, update `README.md:28` (*"signed session cookie; tokens never reach the browser"*) and `README.md:70` (`AUTH_MODE=dev` docs) to describe `bff.sid` + Redis token store + Okta PKCE + whether `AUTH_MODE=dev` still applies in `bff/`.
> 2. **[`PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/PLAN.md#L146-L152):**
>    - Line 146 explicitly says *"Store only claims (sub, email, groups) in a signed HttpOnly session cookie, not tokens."* That was Phase 1 of the demo; `B2` supersedes it with server-side Redis tokens forwarded as `Authorization: Bearer` to ARAD API pods.
> 3. **Design Questions to Confirm with Nawaz (`B2`):**
>    - Does ARAD `B2` need HOV's **two-hop silent re-auth (`prompt=none`)** scope top-up, or since ARAD has one coarse portal scope set (or fewer roles), can `/auth/login` request the full ARAD scope set on the first hop?
>    - Will ARAD `B2` keep Authlib (which handles `nonce` automatically) or adopt HOV's direct `httpx` PKCE implementation (`bff/service.py:124-171`)?
