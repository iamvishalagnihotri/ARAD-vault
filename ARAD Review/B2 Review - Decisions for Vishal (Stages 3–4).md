---
title: B2 Review - Decisions for Vishal (Stages 3–4)
reviewer: Nawaz
branch_reviewed: dev-vishal
commit_reviewed: 0e05429
review_dates: 2026-12-16 to 2026-12-17
stages_covered:
  - Stage 3 (3A–3C)
  - Stage 4 (4A–4C)
status: pending_triage
tags:
  - arad
  - review
  - b2
  - b12
  - stage-3
  - stage-4
---

# B2 review: decisions for Vishal

**Reviewer:** Nawaz · **Branch reviewed:** `dev-vishal` at `0e05429` · **Review dates:** 16–17 Dec 2026

> [!important] Read this first: check against your current progress before changing anything
> This review covers `dev-vishal` **as of commit `0e05429`** (Stages 3–4). On 17 Dec, `origin/dev-vishal` had no newer commits.
> You may since have moved on to Stage 5+ (OpenFGA, B3/B4, and so on), and some items here may already be fixed, changed or out of date.
> **Before making any change below:**
> 1. Compare each item with your latest code. The line numbers refer to `0e05429`.
> 2. Mark each item **already done**, **still needed** or **no longer applies (why)**.
> 3. Share that status with Nawaz. Then carry on with the items still needed.
>
> Several items are written to be done together, or after OpenFGA lands: R6/C5/A1, R9/G1, C3/A4, and R7's temporary `groups` scope. If Stage 5 is already in progress, fold them into that work rather than redoing it.

## Summary

**Verdict:** the Stage 3–4 code is solid and close to HOV. The full suite gives 566 passed and 6 skipped, and ruff is clean.
The gaps are mostly ones that appear only with **real Okta tokens**, because the tests use made-up ones. Login as written will not work end to end until R4, R6 and R8 are done.

| Priority | Items | What they fix |
|---|---|---|
| **Blocks a working Okta login** | R4, R6, R8, R9 | Scope names don't match Okta; groups are never requested; Okta users aren't in the `users` table; dev login sends a non-JWT |
| **Security** | C3, C4, X2, G1, R3 (analysis only) | Proxy can leave `/v1`; upstream cookies pass through; localhost trusted in prod; local dev skips Gate 1; session ID not renewed at login |
| **Reliability and correct errors** | R1 (+ PING), C1, C2, A2, A3 | BFF without Redis; raw 500s; API pod running without its JWT settings; Okta outage shown as "logged out" |
| **Match HOV / tidy up** | R2, R5, R7, A1, A4, C5, G2, G3, 3A and 3C small notes | Docs wording, two-step login, dead admin bypass, test fakes, `data_owner` scopes, scope-per-domain |

**Owners:** every item is **Vishal's**, except **X1 (frontend switch to the BFF), which Nawaz owns**.

**Still to do after the fixes:** a real Okta login run end to end (see `B2_LOGIN_FLOW_EXAMPLE.md`). Confirm that the access token's `sub` is the user's email (R8 depends on it).
**Dependency:** Bhuvan's P2 (Redis and the BFF service in `docker-compose.yml`) is needed for R1 and the live login.

---

## Stage 3A: Redis cache and signed session cookie

**Overall:** correct. The browser holds only a signed random session ID (`bff.sid`), and session data
lives in Redis. `bff/session.py` matches HOV's `src/backend/bff/session.py` almost line for line.
The 9 tests pass and lint is clean.

### R1. Refuse to start the BFF without Redis (accepted; to do)

**Problem.** `REDIS_ENABLED` defaults to `false` (`core/settings.py`, `RedisSettings`). With it off,
`services/cache/client.py` hands out `NoopAsyncClient`. Its `setex` answers "saved" and its `get`
always answers "nothing". So login appears to work, and the next request has no session. The
user loops back to the login page and no error is shown.

**How HOV handles it.** Same Noop code, but its default is `enabled=True`, and each environment's
Kubernetes file sets `REDIS_URL` (from a secret), `REDIS_NAMESPACE=nexus:<env>` and
`REDIS_ENABLED=true`. HOV has no startup check; it relies on the deployment settings being right.

**Change.** Add one rule to the existing startup validator `Settings._check_auth_mode` in
`core/settings.py`. That's where the other "refuse to start" rules live (`AUTH_MODE=dev` outside
local, for example):

```python
if self.APP_TYPE == "bff" and not (self.redis.ENABLED and self.redis.URL):
    raise ValueError("APP_TYPE=bff needs Redis: set REDIS_ENABLED=true and REDIS_URL")
```

- The `api` pod is unaffected; it doesn't need Redis until OpenFGA caching (Stage 5).
- Tests that build a BFF `Settings` must set a Redis URL. They already swap in `fakeredis`, so the
  URL is only there to pass the check.
- Add a test: `Settings(APP_TYPE="bff", _env_file=None)` with no Redis raises.
- **Also to do (accepted):** the check above catches "Redis switched off", but not "Redis switched
  on but unreachable". In the BFF `lifespan` in `main.py`, `PING` Redis and fail startup with a
  clear message if it doesn't answer. HOV's ADR-001 planned this ping, but HOV's `main.py` doesn't
  do it today.

**Depends on P2 (Bhuvan).** REWORK.md P2 lists Redis in compose. Today `docker-compose.yml` has only
`api` and `web`, so Redis (and a `bff` service) still have to be added there.

### R2. The session is fixed at 8 hours, not "sliding" (accepted; doc and comment change only)

**What happens.** Each request extends the Redis entry's expiry (`redis.expire`). But the cookie's
signature carries the time it was signed, and `unsign(max_age=SESSION_MAX_AGE)` refuses it 8 hours
later. The cookie is only re-signed when the session *changes*, which happens at login. So every
user is signed out 8 hours after login, however active they are. A probe confirmed this:
with a 3-second session and a request every second, the session still ended at 3 seconds.

**How HOV handles it.** Identical code, with the comment "Slide TTL". HOV has the same fixed 8-hour
session.

**Decision.** Keep the behaviour, as HOV has it; a fixed working-day session is a sound choice.
Change the wording only:
- the comment in `bff/session.py` `_persist_session` (the `redis.expire` branch)
- the Stage 03 vault note, which says activity "slides the Redis TTL"

Both should say "fixed 8-hour session; the Redis TTL refresh only keeps Redis in step".

### R3. Session ID is not renewed at login (session fixation): done (analysis recorded & fixed)

**What happens.** `/auth/login` saves the PKCE data into the visitor's current session, so they get
session ID X. `/auth/callback` writes the user's identity into the **same** session X and stores
the tokens under X. No new ID is issued after login. Also, `_load_session` keeps a validly signed
ID even when its Redis entry is gone.

**Risk.** An attacker can't forge a `bff.sid`, because it's signed, but can get a real one by
starting a login. If they plant it in a victim's browser and the victim then logs in, the
attacker's cookie is logged in as the victim. Planting needs a foothold such as a sibling
subdomain under the same parent domain, or an XSS bug. That makes it unlikely but serious.
OWASP's standard advice is to issue a new session ID at login.

**How HOV handles it.** **HOV doesn't do this either.** Its login (`bff/controller.py` around line
164) and callback (around lines 293–304) reuse the same `session_id`.

**Decision.** Do a **detailed analysis** before deciding. Cover:
1. How likely planting is for ARAD's real deployment (domains, subdomains, cookie scope).
2. The change: in `/auth/callback`, create a new ID, copy the session data, store the tokens under
   the new ID, and delete the old Redis keys (session, token, refresh lock).
3. Its effect on the refresh lock and logout in 3B/3C.
4. Whether to raise it with the HOV team, since fixing it means departing from HOV.

No code change until that analysis is done and a decision is recorded here.

**Completed (2026-12-17) — Analysis & Decision:**
1. **Planting likelihood in ARAD's deployment:** `_set_cookie()` (`api/bff/session.py`) sets no `Domain=` attribute, so `bff.sid` is host-only (`HttpOnly; SameSite=Lax; Path=/`, `Secure` outside local) and HMAC-signed with `SESSION_SECRET`. Sibling subdomains cannot plant or read it; residual risk is same-origin XSS, shared-kiosk pre-login cookie replay, or future wildcard-domain misconfiguration.
2. **Implemented change:**
   - `api/bff/session.py`: `_load_session()` now returns `secrets.token_urlsafe(32), SessionData()` when `not raw` (rejecting ghost/logged-out cookies), and `rotate_session_id(request)` issues a new ID and deletes the old `bff:session:<old_id>`.
   - `api/bff/service.py`: `delete_token(session_id)` deletes both `_token_key(session_id)` and `_token_refresh_lock_key(session_id)`.
   - `api/bff/controller.py`: `_rotate_session(request)` runs on initial `/auth/callback` (`if not session.get("user_id")`) and on `/auth/dev-login`.
3. **Effect on 3B refresh lock & 3C logout:** Rotation is skipped during silent `prompt=none` `scope_topup` (`session.get("user_id")` already set), so concurrent Stage 3B `get_valid_access_token` locks (`ROTATE` refresh tokens) and Stage 3C `logout` revocation are unaffected.
4. **Raise with HOV team:** Yes — flag upstream to HOV as an OWASP A07 hardening improvement (`bff/controller.py` + `bff/session.py`).

**Verified:** `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -ra -q` (`569 passed, 6 skipped`), and live `arad-live-monitor` `r3_session_fixation` (`session_id_rotated: true`, `fixation_reproduced: false`).

### Smaller notes from 3A (not yet discussed)
- The default `SESSION_SECRET` is `change-me`, and nothing refuses it outside local. It could go in
  the same validator as R1.
- Redis key names are hard-coded to `arad:local:...` (`services/cache/__init__.py`, `cache_keys`).
  `get_cache_keys()` builds the per-environment name, but nothing uses it. HOV uses a namespace per
  environment (`nexus:dev`, `nexus:qa`) so environments sharing one Redis never collide.

---

## Stage 3B: Okta PKCE login and refresh lock

**Overall:** correct. PKCE, the open-redirect check, the Redis refresh lock with Lua release,
refresh-rejected handling and logout in `bff/service.py` match HOV's `src/backend/bff/service.py`
line for line (apart from comments and logging). The 4 tests pass.

### R4. Scope names: use the Okta Terraform format (done)

**Problem.** The live Okta auth server (from Terraform in `infra/terraform/okta/locals.tf`) defines
11 ARAD scopes named `arad.<domain>:<action>`, e.g. `arad.inventory:read`. The BFF
(`bff/service.py`, `_BASE_SCOPES`, `_WRITE_SCOPES`, `_ADMIN_SCOPES`) and every `require_scope(...)`
use 16 names without the prefix, e.g. `inventory:read`. Okta rejects a login that asks for a scope
it doesn't have, and the API would never match the token's scopes anyway.

**Decision.** Keep the Terraform format: the `arad.` prefix.
**Reason:** if ARAD ever moves onto a shared Verisk Okta authorization server (for example
alongside Nexus HOV), unprefixed names like `inventory:read` could clash with another product's
scopes. The prefix makes every ARAD scope unambiguous.

**Vishal to do:**
1. Add the 5 scopes Terraform is missing to `local.scopes` in `infra/terraform/okta/locals.tf`, in
   the same format: `arad.inventory:admin`, `arad.scanning:admin`, `arad.cost:admin`,
   `arad.notifications:read`, `arad.notifications:write`. Coordinate the `terraform apply` with Nawaz.
2. Rename every scope in the BFF and in every `require_scope(...)` to the `arad.` form.
3. Keep the scope names in **one Python list** that both the BFF and `require_scope` import.
4. Add a test that reads `infra/terraform/okta/locals.tf` and fails if that list and Terraform
   disagree, so they can't drift apart again.
5. Update the "API Inventory & Okta Scopes Plan" vault note to the new names.

**Completed (2026-12-17):**
1. Added the 5 missing scopes (`arad.inventory:admin`, `arad.scanning:admin`, `arad.cost:admin`,
   `arad.notifications:read`, `arad.notifications:write`) to `local.scopes` in `infra/terraform/okta/locals.tf` *(coordinate `terraform apply` with Nawaz)*.
2. Centralized `BASE_ARAD_SCOPES`, `WRITE_ARAD_SCOPES`, `ADMIN_ARAD_SCOPES`, and `CORE_SCOPE_CATALOG`
   in `api/services/auth/scope_validator.py`; `api/bff/service.py` now imports them directly.
3. Renamed every `require_scope(...)` across the 5 domain controllers (`inventory`, `scanning`,
   `governance`, `cost`, `portfolio`), refreshed `api/tests/openapi.snapshot.json`, and updated
   tests + `ARAD Control Plane API Inventory & Okta Scopes Plan.md`.
4. Added `test_terraform_locals_matches_core_scope_catalog` in `api/tests/shared/test_scope_validator.py`.
5. Verified `ruff check`, `ruff format --check`, `570 passed, 6 skipped`, and `arad-live-monitor` `r4_scope_drift` (`aligned: true`).

### R5. Scope tiering by role happens in the BFF, as in HOV (done)

**Decision.** Okta lets any member of the ARAD access group request any ARAD scope (the policy rule
in `infra/terraform/okta/arad_portal.tf` whitelists all scopes, as today). The **BFF** decides
which scopes each role gets (`scopes_for_role`). This is HOV's structure; the Terraform comment
in `locals.tf` already says so. Gate 2 (OpenFGA) stays the per-app check.

**Vishal to do:** in the "API Inventory & Okta Scopes Plan" note, drop task T2's "Okta access
policy rules per group for `:admin` and `audit:read`" and say that tiering is done in the BFF.

**Completed (2026-12-17):** updated `ARAD Control Plane API Inventory & Okta Scopes Plan.md` (Section 4.1 & Task `T2`) to drop Okta per-group `:admin`/`arad.audit:read` policy rules and state that tiering is done in the BFF; verified live via `arad-live-monitor` `r5_scope_tiering`.

The end-to-end flow behind R6, R8 and R9 is in `B2_LOGIN_FLOW.md` (same folder).

### R6. Request `groups`; refuse users with no ARAD role (done)

**Problem.** Okta adds the user's `ARAD-*` groups to the ID token only when the `groups` scope is
requested (`infra/terraform/okta/arad_portal.tf`, `okta_auth_server_claim.groups`). The BFF never
requests it, so `groups` is empty. Then `bff/controller.py` (`callback`, `role_str = ... else
"developer"`) makes everyone "developer". The platform admin never gets admin scopes, and a
signed-in user with no ARAD role is let in.

**Decision.**
- **R6a.** Add `groups` to the scopes requested at login, as HOV does (`MEMBER_SCOPES` in HOV's
  `core/settings.py`).
- **R6b.** If the groups map to no ARAD role, **refuse the login** (403, "No ARAD role assigned"),
  as the old login did (`api/control_plane/auth_compat.py`). Remove the `"developer"` fallback,
  including the `role` default in `/auth/me`.
- Tests: an admin's groups give admin scopes after the top-up; the "outsider" test account
  (in the access group, no role group) gets 403.

**Completed (2026-12-17):**
- `api/bff/service.py`: added `"groups"` to `_BASE_SCOPES`.
- `api/bff/controller.py`: `callback()` now destroys pre-login session/tokens and returns `403` `{"detail": "No ARAD role assigned"}` when `role_from_groups(groups)` is `None`; `me()` uses `role=session.get("role")`.
- `api/bff/models.py`: changed `MeResponse.role` default from `"developer"` to `None`.
- `api/tests/bff/test_controller.py` & `test_csrf.py`: added `test_bff_login_requests_groups_and_refuses_no_arad_role_with_403` and updated test fixtures to pass `"groups": ["ARAD-Developer"]`; verified `arad-live-monitor` `r6_groups_and_role` (`fixed: true`).

### R8. Put Okta users into the `users` table at login (done)

**Problem.** The API pod looks up the caller by email in the `users` table (`services/auth/deps.py`,
`current_user`) and takes the role from there, for `require_role` and `visible_apps`. The new BFF
login never writes to that table, and the seeded users are `@example.com`, so every real Okta user
gets 401. There are also two sources of a role (the BFF session from Okta groups, and the database
in the API) with nothing keeping them in step.

**Decision.** Option (a): in `/auth/callback`, after mapping the role (R6), the BFF **creates or
updates** the user (email, name, role from Okta groups; `active` respected, inactive gets 403),
exactly as the old `auth_compat.py` callback did. The BFF already opens the database for dev login.
Write an audit row (`login`, method `okta`). The database stays the single role source for the API
until OpenFGA (B3/B4) replaces role checks.
- Re-seeding demo data with the Okta emails (the planned person-to-Okta mapping) is still
  useful for demo data, but it doesn't replace this.
- Tests: first login creates the user with the mapped role; a changed Okta group updates the role
  on the next login; an inactive user gets 403.

**Completed (2026-12-17):**
- `api/bff/controller.py`: added `_sync_okta_user(email, name, role, write_audit=...)` called from `callback()` to upsert `User` (`email`, `name`, `role`), block `not user.active` with `403` `{"detail": "Account is inactive"}` (destroying pre-login session/tokens), and write `audit.log(db, user.email, "login", "user", user.id, {"method": "okta"})` on initial login.
- `api/tests/bff/test_controller.py`: added isolated per-test SQLite DB initialization in `_bff_test_app` plus `test_bff_callback_upserts_user_updates_role_audits_and_blocks_inactive`; verified `arad-live-monitor` `r8_user_sync` (`fixed: true`).

### R9. Dev login must send a real signed JWT (done; API proxy awaits A2/G1 middleware mount)

**Problem.** `/auth/dev-login` stores the access token as the plain string `dev-token:<email>`. The
API pod accepts only signed JWTs (`services/auth/fga_auth_middleware.py`), and nothing accepts
`dev-token:`, so every API call through the BFF gets 401 in dev mode.

**Decision.** Dev login **signs a real JWT with a local dev key** (the same claims shape as an Okta
access token: `sub` = email, `scp` = `scopes_for_role(role)`, `iss`, `aud`, `exp`). The API pod
trusts that key **only when `ENV=local` and `AUTH_MODE=dev`**, using the existing startup validator
so it can't be switched on anywhere else. Dev mode then runs the same token checks as production.
The 4C test change to RS256 test tokens may already provide most of this; reuse it.

**Completed (2026-12-17):**
- `api/services/auth/jwt_validator.py`: added `LOCAL_DEV_ISSUER`, `LOCAL_DEV_AUDIENCE`, `dev_jwt_signing_key()`, and `HS256` local-dev validation in `JWTValidator` strictly gated to `env == "local" and auth_mode == "dev"` when `OKTA_JWKS_URI` is unset.
- `api/bff/service.py` & `api/bff/controller.py`: added `mint_dev_access_token(email, scopes, role)` (`sub`, `uid`, `email`, `scp`, `groups`, `iss`, `aud`, `iat`, `exp`) and replaced `f"dev-token:{email}"` in `dev_login()`.
- `api/tests/bff/test_controller.py` & `api/tests/shared/test_jwt_validator.py`: added `test_bff_dev_login_mints_signed_jwt_accepted_by_api_validator` and `test_jwt_validator_refuses_dev_key_outside_local_dev` (`574 passed, 6 skipped`).
- **Live monitor (`r9_dev_jwt`):** confirmed `is_jwt_format: true` (`eyJ...`) and `is_plain_dev_token: false`; live `:8000` `/v1/inventory/apps` still returns `401 Missing authentication context` until `A2`/`G1` mounts `FGAAuthMiddleware` when `OKTA_JWKS_URI` is empty (`core/middleware.py:80`).

### R7. Two-step login as in HOV: ask for login basics first, then top up to the role's scopes (done)

**What we found:**
- HOV's first Okta request asks only for `openid profile email offline_access`.
- After login, HOV looks the role up (in OpenFGA) and silently tops up to that role's scopes with `prompt=none` (HOV `bff/controller.py:312-376`, `bff/service.py:589`).
- Our `scopes_for_role(None)` ([bff/service.py:35-113](api/bff/service.py#L35-L113)) asks for all the `:read` scopes and `notifications:write` up front. So a user is given ARAD scopes **before** their role is known, including a user that R6 will then refuse.

**Why HOV can leave out `groups` and we can't (yet):**
- HOV gets the role from **OpenFGA**, using the user ID from the access token.
- ARAD has no OpenFGA until B3/B4, so our role comes from **Okta groups** (`services/auth/roles.py`). Without `groups` in the first request, the callback cannot work out a role, and R6 would refuse everyone.

**Decision:** follow HOV's two-step flow, with two ARAD deviations.
1. The first request is `openid profile email offline_access groups`. **Temporary:** when OpenFGA takes over role lookup (B3/B4), remove `groups` from the first request, so it matches HOV exactly.
2. **If the silent top-up fails** (`login_required`, `interaction_required` or `consent_required`), send the user through a normal, visible Okta login. Don't keep the session, as today's code ([bff/controller.py:140-149](api/bff/controller.py#L140-L149)) and HOV both do. After this change the first-round token has no ARAD scopes, so a kept session would look logged in but every call would get 403.

**To do (Vishal), best in the same change as R4 and R6:**
- [x] `bff/service.py`:
  - split `_BASE_SCOPES` into a login list (the 5 scopes above) and per-role lists that include the `arad.*:read` scopes and `arad.notifications:write`;
  - `scopes_for_role(None)` returns only the login list.
- [x] `/auth/login` and the callback's top-up code need no change: the callback already tops up when the role's scopes are missing, so it will now do so for every role.
- [x] Change the top-up failure branch to start a full login (about 5 lines).
- [x] Tests:
  - update the fake Okta grants in `tests/bff/test_controller.py` and `tests/conftest.py`;
  - add a test that a developer is topped up;
  - add a test that a user with no ARAD role is refused before any top-up;
  - add a test that a failed top-up leads to a full login.
- [x] Vault Stage 3 note: describe the two-step login and the temporary `groups` deviation.

**Completed (2026-12-17):**
- `api/bff/service.py`: split `_BASE_SCOPES` into `_LOGIN_SCOPES = ("openid", "profile", "email", "offline_access", "groups")` (temporary `"groups"` until B3/B4 OpenFGA) and `_READ_SCOPES = BASE_ARAD_SCOPES`; `scopes_for_role(None)` returns only `_LOGIN_SCOPES`.
- `api/bff/controller.py`: `callback()`'s `scope_topup` error branch (`login_required`, `interaction_required`, `consent_required`) now clears tokens/session (`delete_token` + `session.destroy()`) and redirects (`302`) to `/auth/login?return_to=...` for a visible login instead of keeping an empty-ARAD-scope session.
- `api/tests/bff/test_controller.py`: updated `test_bff_silent_prompt_none_scope_topup_and_fallback` to verify redirect to `/auth/login?return_to=/portfolio` + `401` on `/auth/me`, and added `test_bff_two_step_login_requests_login_basics_and_tops_up_developer`.
- Updated `Stage 03 - BFF Pod, Redis Session & Okta PKCE.md` (`3C` two-step login note + `## Review` -> `### R7`) and verified `arad-live-monitor` `r7_two_step_login` (`fixed: true`).

**Effort:** about half a day including tests.
**Cost:** one extra invisible redirect on every login.

---

## Stage 3C: BFF routes and the `/v1` proxy

**Overall:** the structure follows HOV: `/auth/login`, `/auth/callback`, `/auth/me`, `/auth/logout`, dev-only routes, and the `/v1/*` proxy.
- **Full suite on `dev-vishal`:** 566 passed, 6 skipped. Ruff is clean. This matches the vault note.
- **Correct:**
  - open-redirect protection (return path is sanitised; frontend origin comes from an allow-list);
  - the proxy strips `cookie`, `x-user-id`, browser `authorization` and `x-forwarded-*`;
  - `/auth/me` exposes no tokens;
  - logout revokes the refresh token;
  - dev routes return 404 unless `ENV=local` and `AUTH_MODE=dev`.
- **Confirmed by probe:** the session ID is the same before and after login (see R3).

### C1. Callback errors must return the user to the app, not a 500 (done)
- **Found:** if Okta's token exchange fails, `/auth/callback` ([bff/controller.py:125-238](api/bff/controller.py#L125-L238)) returns a raw `500 Internal Server Error`.
- **HOV:** wraps the whole callback in `try/except` and redirects to `<frontend>?auth_error=Authentication failed — please try again` (HOV `bff/controller.py:385-390`).
- [x] Copy HOV's wrapper, logging the error.
- [x] Add a test: token exchange raises, so the response is a 302 with `auth_error`.

**Completed (2026-12-17):**
- `api/bff/controller.py`: wrapped `callback()` around `_handle_callback()` with `try/except Exception as exc:`, logging via `logger.exception(...)`, clearing `pkce`, and returning `302` to `{origin}?auth_error=Authentication%20failed%20%E2%80%94%20please%20try%20again`.
- `api/tests/bff/test_controller.py`: added `test_bff_callback_redirects_with_auth_error_when_exchange_fails`; verified `arad-live-monitor` `c1_callback_500` (`callback_status: 302`, `fixed: true`).

### C2. Proxy must return 502/504 when the API pod fails (done)
- **Found:** if the API pod is unreachable, `proxy_api` ([bff/controller.py:327-367](api/bff/controller.py#L327-L367)) returns a 500.
- **HOV:** returns **504** on `httpx.TimeoutException` and **502** on any other error (HOV `bff/controller.py:654-659`).
- [x] Copy HOV's two `except` blocks.
- [x] Use the problem+json shape we use everywhere else.
- [x] Add tests: connection refused gives 502; a timeout gives 504.

**Completed (2026-12-17):**
- `api/bff/controller.py`: extracted `_problem()` (`application/problem+json`) and wrapped `get_main_api_client().request(...)` in `proxy_api()` with `except httpx.TimeoutException` -> `504` (`Gateway Timeout`) and `except httpx.RequestError` -> `502` (`Bad Gateway`).
- `api/tests/bff/test_controller.py`: added `test_bff_proxy_returns_502_on_connect_error_and_504_on_timeout`; verified `arad-live-monitor` `c2_proxy_502` (`fixed: true`).

### C3. Proxy must not be able to leave `/v1` (proxy guard done; `auth_compat.py` deletion stays for BFF cutover / A4)
- **Found:** a logged-in browser requesting `/v1/..%2Fapi%2Fme` reaches the API pod's **`/api/me`**. `/v1/%2E%2E/docs` reached `/docs` the same way.
  - **Cause:** FastAPI decodes `%2F`, the proxy builds `/v1/../api/me`, and httpx resolves the `..`.
  - **Why it matters:** the API pod still serves the old login routes (`api/control_plane/auth_compat.py`: `/api/auth/*`, `/api/me`).
  - HOV builds the path the same way, so it very likely has the same gap (not tested against HOV).
- [x] After building `target_path`, return 404 if any path segment is `..` or `.`, or if the resolved path does not start with `/v1/`.
- [x] Add tests for the three probe paths above.
- [ ] When the BFF goes live, delete `auth_compat.py` and the API pod's `SessionMiddleware` (already intended by the plan).

**Completed (2026-12-17):**
- `api/bff/controller.py`: `proxy_api()` now inspects `unquote(path)` + raw path segments and `posixpath.normpath(f"/v1/{decoded_path}")`, returning `404` if any segment is `"."` or `".."` or if the resolved path does not start with `"/v1/"`.
- `api/tests/bff/test_controller.py`: added parametrized `test_bff_proxy_blocks_path_traversal_leaving_v1` for `/v1/..%2Fapi%2Fme`, `/v1/%2E%2E/docs`, and `/v1/..%2Fdocs`; verified `arad-live-monitor` `c3_proxy_traversal` (all `404`, `fixed: true`). *(Legacy `auth_compat.py` removal remains tracked for BFF cutover / A4.)*

### C4. Proxy must drop `Set-Cookie` from API responses (done)
- **Found:** a `Set-Cookie` header from the API pod is passed through to the browser. The API pod still runs the old cookie login (`arad_session`). The browser should only ever hold `bff.sid`. HOV also passes all headers through.
- [x] Add `set-cookie` to `_RESPONSE_DROPPED_HEADERS`.
- [x] Add a test.

**Completed (2026-12-17):**
- `api/bff/controller.py`: added `"set-cookie"` to `_RESPONSE_DROPPED_HEADERS`.
- `api/tests/bff/test_controller.py`: added `test_bff_proxy_drops_upstream_set_cookie_header`; verified `arad-live-monitor` `c4_drop_set_cookie` (`drops_set_cookie: true`, `fixed: true`).

### C5. Test fakes must look like real Okta tokens (done)
- **Found:** the fake access tokens in `tests/bff/test_controller.py` include `groups`, but real Okta puts groups only in the ID token. The proxy test logs in a user with **no groups**, who becomes `developer` with 15 scopes, and treats that as success. So the tests hide break 2.
- [x] Remove `groups` from fake access tokens.
- [x] Add a test that a user with no ARAD group is refused (403), as part of R6.

**Completed (2026-12-17):**
- `api/tests/bff/test_controller.py`: removed `"groups"` from the fake `access_token` in `test_bff_pkce_login_callback_me_and_logout` (keeping `"groups"` only in `id_token`; the 403 no-group test was added in R6); verified `ruff`, `31 passed` in `tests/bff/`, and `arad-live-monitor` `c5_fake_tokens` (`fixed: true`).

### Smaller note from 3C
- `/auth/users` and `/auth/dev-login` call `make_engine()` on every request, which creates a new connection pool each time ([bff/controller.py:280, 291](api/bff/controller.py#L280)). This is local-only, but should reuse a single engine.

---

## Stage 4A: JWT validation in the API pod

**Overall:** `services/auth/jwt_validator.py` matches HOV's `jwt_validator.py` in every part that matters.
- RS256 only.
- Signature, `iss`, `aud` and `exp` are checked in one `jwt.decode` call.
- Keys come from JWKS, cached for 1 hour.
- Webflow vs M2M is told apart by `uid`.

Stricter than HOV: `DISABLE_AUTH` is honoured only when `ENV=local`.

Tests: `tests/shared/test_jwt_validator.py`, 2 passed.

Not yet tested: a real Okta access token. When we run one, confirm that the token's `sub` is the user's email, because R8's lookup in the `users` table depends on it.

### A1. Remove the groups-based platform-admin bypass until Stage 5 (done)
- **Found:** `is_platform_admin` is taken from `groups` in the **access token** ([services/auth/fga_auth_middleware.py:124-132](api/services/auth/fga_auth_middleware.py#L124-L132)).
- Our Okta groups claim is an IDENTITY claim (ID token only), so with real tokens the flag is **always false**.
- Tests pass only because their fake access tokens contain `groups`.
- HOV takes this flag from OpenFGA.
- **Impact:** small. Under R5 and R7, admins get every scope from the BFF anyway.
- [x] Remove the groups-based `is_platform_admin`. Admins pass Gate 1 on scopes alone.
- [ ] Stage 5 adds HOV's OpenFGA-based flag.
- [x] Remove `groups` from the fake access tokens in `tests/shared/test_jwt_validator.py` and `tests/conftest.py` (same idea as C5).

**Completed (2026-12-17):**
- `api/services/auth/fga_auth_middleware.py`: removed `OKTA_GROUP_TO_ROLE` / `normalized_groups` lookup and set `"is_platform_admin": False` and `"groups": []` until Stage 5 (OpenFGA).
- `api/tests/conftest.py` & `api/tests/shared/test_jwt_validator.py`: removed `"groups"` from `make_test_jwt()` and fake access token claims, updating `test_jwt_validator.py` to assert `is_platform_admin is False`; verified `arad-live-monitor` `a1_admin_bypass` (`fixed: true`).

### A2. The API pod must refuse to start without its JWT settings (validator done; unconditional mount awaits C3/A4)
- **Found:** `FGAAuthMiddleware` is only mounted when `OKTA_JWKS_URI` is set ([core/middleware.py:80](api/core/middleware.py#L80)), and that setting defaults to empty. HOV always mounts it.
- Without the middleware, routes fall back to the old cookie session. That fails closed behind the BFF, but the misconfiguration goes unnoticed.
- `EXPECTED_AUDIENCE` defaults to `api://default`. Our Okta server issues `api://arad`.
- [x] Add a rule to the `Settings` validator: when `APP_TYPE=api` and `ENV!=local`, require `OKTA_ISSUER`, `OKTA_JWKS_URI` and `EXPECTED_AUDIENCE`, else refuse to start. This is the same pattern as R1.
- [ ] Once the old login is removed (C3), mount `FGAAuthMiddleware` unconditionally for the API pod, as HOV does.

**Completed (2026-12-17):**
- `api/core/settings.py`: added startup rule in `Settings._check_auth_mode` requiring `OKTA_ISSUER`, `OKTA_JWKS_URI`, and `EXPECTED_AUDIENCE` when `APP_TYPE == "api"` and `env != "local"`.
- `api/tests/test_core.py`: added `test_api_requires_jwt_settings_outside_local`; updated non-local `APP_TYPE=api` test fixtures in `tests/shared/test_jwt_validator.py` and `tests/test_auth.py`; verified `arad-live-monitor` `a2_jwt_guard` (`fixed: true`). *(Unconditional `FGAAuthMiddleware` mount remains for `auth_compat.py` removal under C3/A4.)*

### A3. An unreachable JWKS endpoint must give 503, not 401 (done)
- **Found (probe):** with the JWKS URL unreachable, `validate()` raised `JWTValidationError`, which became **401**.
- **Cause:** `PyJWKClientConnectionError` is a subclass of `PyJWTError`, so the first `except` at [services/auth/jwt_validator.py:56](api/services/auth/jwt_validator.py#L56) catches it.
- The existing 503 test raises `JWKSUnavailableError` directly, so it never exercises this path.
- **Why it matters:** a 401 tells the frontend the user is logged out, so an Okta outage sends people to the login page instead of saying "retry".
- [x] Catch `jwt.PyJWKClientConnectionError` before `PyJWTError` and raise `JWKSUnavailableError`.
- [x] Change the test to use an unreachable JWKS URL rather than raising the error directly.

**Completed (2026-12-17):**
- `api/services/auth/jwt_validator.py`: caught `jwt.PyJWKClientConnectionError` before `PyJWTError` and raised `JWKSUnavailableError`.
- `api/tests/shared/test_jwt_validator.py`: updated `503` test to construct `JWTValidator(jwks_uri="http://127.0.0.1:59999/v1/keys", ...)` so it exercises the real `PyJWKClientConnectionError` -> `503` path; verified `ruff`, `tests/shared/` (`7 passed`), and `arad-live-monitor` `a3_jwks_503` (`fixed: true`).

### A4. Remove the `/api/auth/` bypass in the auth middleware (accepted; do with C3)
- **Found:** `FGAAuthMiddleware` skips every path starting with `/api/auth/` ([services/auth/fga_auth_middleware.py:47](api/services/auth/fga_auth_middleware.py#L47)), for the old login routes.
- [ ] Remove it when `auth_compat.py` is deleted (C3). Only the health check and CORS preflight should be exempt, as in HOV.

---

## Stage 4B: Gate 1 `require_scope` on every route

**Overall:** all 34 domain routes under `/v1` declare a scope. `test_every_v1_route_declares_valid_scope_and_openapi_exports_them` enforces this.
- An unknown scope name fails at import.
- Scopes are exported to OpenAPI as `x-required-scopes`.
- The per-route scopes match Vishal's scope doc.
- Semantics match HOV's `require_scope`: any one listed scope is enough.
- The old `require_role` checks still run after Gate 1. That is deliberate until OpenFGA (Stage 5).

Tests: `tests/shared/test_scope_validator.py`, 3 passed.

Still applies: R4 (rename the catalog to `arad.*`) and A1 (the admin bypass depends on groups).

### G1. Remove the local-dev bridge that skips Gate 1 (done)
- **Found:** when there is no `user_access` and a dev cookie session exists (`AUTH_MODE=dev`, `ENV=local`), `require_scope` returns success **without checking any scope** ([services/auth/scope_validator.py:49-57](api/services/auth/scope_validator.py#L49-L57)).
- The comment says it is temporary until 4C cuts the tests to JWT. That has happened, but the bridge remains.
- **Effect:** local dev never exercises Gate 1. For example, leadership can POST to `cost:write` routes locally but not in production.
- [x] Delete the bridge once dev login sends a real signed JWT (R9).
- [x] Add a test: a dev-cookie request without a token gets 401.

**Completed (2026-12-17):**
- `api/services/auth/scope_validator.py`: deleted the temporary Stage 4B dev-cookie bridge and unused `get_settings` import so missing `user_access` always raises `401`.
- `api/core/middleware.py`: mounted `FGAAuthMiddleware` when `cfg.common.OKTA_JWKS_URI or (cfg.env == "local" and cfg.auth_mode == "dev")` so local-dev `:8000` validates R9's signed dev JWTs and rejects cookie-only `/v1/*` requests with `401`.
- `api/tests/shared/test_scope_validator.py`: added `test_dev_cookie_without_jwt_gets_401`; verified `arad-live-monitor` `g1_dev_bridge` (`401`, `fixed: true`) and `r9_dev_jwt` (`proxy_v1_inventory_status: 200`, `fixed: true`).

### G2. `data_owner` gets reads plus `governance:write` only (done)
- **Found:** `scopes_for_role` gives `data_owner` every write scope (inventory, scanning, governance, cost) ([bff/service.py:111-112](api/bff/service.py#L111-L112)). The scope doc does not list `data_owner`.
- Data owners approve promotions (approvals inbox: manager, data owner, admin), which needs only `governance:write` on top of reads.
- [x] `data_owner` gets all `arad.*:read` scopes, `arad.notifications:write` and `arad.governance:write`.
- [x] Add `data_owner` to the "Granted To" column in the scope doc.
- [x] Add a test.

**Completed (2026-12-17):**
- `api/bff/service.py`: gave `Role.data_owner.value` its own branch returning `[*_LOGIN_SCOPES, *_READ_SCOPES, "arad.governance:write"]` (keeping `developer` and `manager` on `*_WRITE_SCOPES`).
- `ARAD Control Plane API Inventory & Okta Scopes Plan.md`: added `data_owner` to `"Granted To (Human Tiers)"` and Section 4.1.
- `api/tests/bff/test_token_refresh.py`: expanded `test_role_tiered_scopes` to assert `data_owner` permissions; verified `ruff`, `tests/bff/` (`31 passed`), and `arad-live-monitor` `g2_data_owner_scopes` (`fixed: true`).

### G3. Governance routes use governance scopes; fix doc paths (done)
- **Found:** three routes check `inventory:*` although they no longer live under inventory. The scope doc still lists them under `/v1/inventory/...`, so the routes moved in B1 but the scopes and doc did not follow.
  - `GET /v1/governance/apps/{app_id}/tier` checks `inventory:read`.
  - `POST /v1/governance/admin/retier` checks `inventory:admin`.
  - `GET /v1/portfolio/admin/ping` checks `inventory:admin`.
- [x] tier → `arad.governance:read`.
- [x] retier → `arad.governance:admin`.
- [x] ping: keep `inventory:admin` or remove the route if it is only a test.
- [x] Correct the paths in the scope doc (rows 12, 15 and 16).

**Completed (2026-12-17):**
- `api/api/governance/controller.py`: updated `/apps/{app_id}/tier` to `require_scope(["arad.governance:read"])` and `/admin/retier` to `require_scope(["arad.governance:admin"])`; kept `/v1/portfolio/admin/ping` on `arad.inventory:admin`.
- `api/tests/openapi.snapshot.json`: refreshed via `UPDATE_SNAPSHOT=1 uv run pytest tests/test_contract.py` (`46 passed, 6 skipped` in `tests/shared/ tests/test_contract.py`).
- `ARAD Control Plane API Inventory & Okta Scopes Plan.md`: updated rows 12, 15, and 16 target paths and scopes; verified `arad-live-monitor` `g3_governance_scopes` (`fixed: true`).

---

## Stage 4C: CSRF custom-header check (B12)

**Overall:** correct, and an ARAD addition that REWORK.md asks for. HOV has no CSRF middleware and relies on SameSite only.
- `BFFCSRFMiddleware` ([bff/csrf.py](api/bff/csrf.py)) returns 403 problem+json on POST, PUT, PATCH or DELETE that lack `X-CSRF-Token` or `X-Requested-With`. GET, HEAD and OPTIONS are exempt.
- No GET route changes state.
- Probe: a CORS preflight from `https://evil.example` asking to send `X-CSRF-Token` is refused (400).

Tests: `tests/bff/test_csrf.py`, 8 passed.

### X1. Frontend switch to the BFF (accepted; **owner: Nawaz**, not Vishal)
- **Found:**
  - `web/src/api.ts` `postJson` sends no `X-CSRF-Token`, so every write gets 403 once the BFF is live.
  - The frontend still calls `/api/auth/*` and `/api/me`.
  - Logout must follow the `logout_url` that the BFF returns.
  - `/auth/me` has a different shape (`user`, `role`, `scopes`).
- This work is not in REWORK.md's F1–F6.
- For Vishal: **no action**. Just keep the BFF contract (`/auth/login`, `/auth/me`, `/auth/logout` → `logout_url`, the CSRF header name) stable, or tell Nawaz if it changes.

### X2. Trust `localhost` CORS origins only when `ENV=local` (done)
- **Found (probe):** with `ENV=prod`, a preflight from `http://localhost:5173` is allowed. `_cors_origins` ([core/middleware.py:51-60](api/core/middleware.py#L51-L60)) always includes the localhost entries.
- [x] Add the localhost and 127.0.0.1 origins only when `ENV=local`. Other environments get `web_base_url` and `EXTRA_ALLOWED_ORIGINS` only.
- [x] Add a test.

**Completed (2026-12-17):**
- `api/core/middleware.py`: updated `_cors_origins()` to add `localhost`/`127.0.0.1` entries only when `settings_obj.env == "local"`, and include `settings_obj.web_base_url` + `get_bff_settings().EXTRA_ALLOWED_ORIGINS` across all environments.
- `api/tests/test_core.py`: added `test_cors_origins_trusts_localhost_only_in_local_env`; verified `arad-live-monitor` `x2_cors_origins` (`fixed: true`).
