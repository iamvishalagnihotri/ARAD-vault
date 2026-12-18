# Local Running Bug & End-to-End Integration Log (`DEV` + `OKTA` + `OpenFGA`)

> **Branch (`ARAD-Control-Plane-Rework`):** `dev-vishal` (`cb2710f`)
> **Monitor (`ARAD vault`):** `main` (`1cfa161`)
> **Scope:** Full chronological record of bringing up ARAD locally from Bhuvan's Okta Terraform (`P1`) & Compose (`P2`) branches through Stage 5 OpenFGA, OIDC login debugging, frontend BFF merge (`X1`/`X3`), and Live Monitor tooling.

---

## 1. Chronological Journey & Issues Resolved

### Phase A — Getting Okta Terraform (`P1`) & Compose (`P2`) from Bhuvan
1. **Missing Local Okta Credentials:** Initial `/auth/login` attempts returned `500 Internal Server Error` because `OKTA_ISSUER`, `OKTA_JWKS_URI`, `OKTA_CLIENT_ID`, and `EXPECTED_AUDIENCE` were not set locally, and `terraform` CLI was not installed in PowerShell (`The term 'terraform' is not recognized`).
   - **Resolution:** Extracted Okta settings from Bhuvan's `.env` / Terraform outputs (`integrator-9490279.okta.com/oauth2/aus1asaxcasjcHVS6698`, `client_id: 0oa1av7ev1vE8cOGD698`, `EXPECTED_AUDIENCE=api://arad`) into git-ignored `arad-live-monitor/.env` (`8ca699e` updated `.gitignore` so `.okta/`, `.terraform/`, `.env`, `.logs/` stay untracked).
2. **Terraform / Okta Callback & Scope Alignment (`P1` + `P2` merges):**
   - Merged `origin/feat/p1-okta-bff-callback` (`c1eb806`, `9bf682b` via `c30d036`) adding `http://localhost:8000/auth/callback` and `http://localhost:8000/api/auth/callback` to Okta `redirect_uris`, plus the 5 missing R4 `arad.*` scopes.
   - Merged `origin/feat/p2-compose-full` (`27c0903` via `0ce130b`) bringing Postgres/Redis/BFF Compose wiring and Alembic on Postgres (`B5`).

### Phase B — Stage 5 OpenFGA (`B3`, `B4`, `B9`, `X3`) Deep Audit Fixes
- **`6dba00b`:** Implemented OpenFGA model (`fga/model/*.fga`), Gate 2 FGA wiring (`B4`), and Okta manager sync (`B9`).
- **`27982ab` / `8ad2429` / `b3a57a3` / `05cee79` / `b3face0`:** Fixed thread-safe FGA event-loop dispatch, removed remaining `Role` checks in governance, added M2M `application:` principal type (`B10`), fixed post-commit N+1 lazy-load in `sync_repos`, routed scan/rescan via OpenFGA `can_write`, and disposed `B9` sync engine cleanly.
- **`86aa3e3` & `1aeed89`:** Added `business_unit` and `manager_email` on `SessionUser` (`/auth/me` and `dev-login`, `X3`), closed 8 deep-audit defects (`503` handler, `N1` casing, FGA parity, indirect userset cache flush, PKCE clear).
- **Verified OpenFGA Suite:** `uv run pytest tests/shared/test_fga_client.py -v` → **`8 passed`**; full `api/` suite → **`597 passed, 6 skipped`**, `ruff check` & `ruff format --check` → **`0` issues**.

### Phase C — Local Running Bugs After `OKTA` Sign-In & Connection Fixes

| # | Symptom / Error | Root Cause | Fix Applied |
| :- | :--- | :--- | :--- |
| 1 | **`404 {"detail":"Not Found"}` on `http://localhost:5173/api/me` after Okta callback** | `web/` called `/api/me` & `/api/auth/*` via Vite `/api` proxy (`:8000`), while `APP_TYPE=bff` only mounted `/auth/*` (no `/api` prefix). | Added `compat_router` (`/api/me`, `/api/auth/*`) in `api/bff/controller.py` & `api/core/app_registry.py` (`2c41d05`). |
| 2 | **`403 Missing required CSRF header (X-CSRF-Token)` on SPA `POST`s in `OKTA` mode** | `BFFCSRFMiddleware` requires `X-CSRF-Token` / `X-Requested-With` on all state-changing BFF requests, but `web/src/api.ts` `postJson()` didn't send it. | Added `'X-CSRF-Token': '1'` header to `postJson()` in `web/src/api.ts` (`2c41d05`). |
| 3 | **`500 Internal Server Error` on `GET /api/auth/users` in `OKTA` mode** | `compat_dev_users(request)` passed `request` into `dev_users()` (0 args), raising `TypeError` instead of `404` when `AUTH_MODE=oidc`. | Fixed `compat_dev_users()`, `compat_dev_login(body, request)`, and `compat_callback(...)` signatures in `api/bff/controller.py`. |
| 4 | **`400 {"error":"Invalid OAuth state — please try logging in again"}` on Okta callback** | Opening `http://127.0.0.1:5173` set `bff.sid` cookie on `127.0.0.1`, while Okta redirected to `http://localhost:8000/auth/callback` (`localhost`). Browsers do not share cookies across `127.0.0.1` vs `localhost`. Also Vite bound `--host 127.0.0.1` instead of `localhost`. | Normalized `127.0.0.1` sign-in href to `http://localhost:5173/...` in `web/src/pages/Login.tsx` and ran Vite with `--host localhost --port 5173`. |
| 5 | **Frontend BFF Cutover (`origin/feat/x1-frontend-bff`)** | New frontend branch migrated `web/` to `/auth/*`, `/auth/me`, `sameEmail()`, `logout_url`, and Vite `/auth` proxy (`:8000`). | Merged `origin/feat/x1-frontend-bff` into `dev-vishal` (`cb2710f`), resolving the single conflict in `web/src/pages/Login.tsx` while preserving the `127.0.0.1 → localhost` guard. |
| 6 | **Live Monitor (`arad-live-monitor`) Bugs (`DEV`/`OKTA` toggle, `null` user, `STANDBY` SPA, LRU terminal)** | 1. `live_preview()` picked `sessions[0]` (stale PKCE/dev keys) and startup `DEV` settings.<br>2. `_probe_get("http://127.0.0.1:5173")` missed Vite bound to `localhost:5173`.<br>3. `Live Terminal` mixed multiple files out of order. | 1. Added header `MODE: DEV` / `MODE: OKTA` toggle (`4d866f5`) + startup port auto-detect.<br>2. Sorted authenticated sessions by `expires_at`, extracted `email`/`business_unit`/`manager_email`, and read active `.env` + `_AUTH_MODE`.<br>3. Probed `localhost:5173` fallback (`0ccb5d6`).<br>4. Added incremental `OrderedDict` LRU (`_MAX_TERMINAL_LRU = 80`) terminal feed in `#boxTerm` (`055428b`, `1cfa161`) + `4-Col`/`2x2`/`Wide Term` presets + `DEV`/`OIDC` tab separation (`30feb06`, `2a4ce11`). |

---

## 2. Explicit List of Files Changed Outside `api/`

### In `ARAD-Control-Plane-Rework` (`git diff --name-status origin/dev..HEAD -- ":(exclude)api/"`)
| Status | File Path | Purpose |
| :- | :--- | :--- |
| `M` | `.env.example` | Updated local/OIDC/OpenFGA environment template |
| `M` | `.github/workflows/ci.yml` | CI workflow updates for FGA/test checks |
| `M` | `docker-compose.yml` | Full local stack (`api`, `bff`, `postgres`, `redis`, `openfga`, `web`) |
| `A` | `fga/model/arad_app.fga` | OpenFGA application authorization model (Stage 5 `B3`) |
| `A` | `fga/model/bizunit.fga` | OpenFGA business unit relation model |
| `A` | `fga/model/core.fga.yaml` | OpenFGA model test assertions |
| `A` | `fga/model/fga.mod` | OpenFGA module manifest |
| `A` | `fga/model/platform.fga` | OpenFGA platform admin / leadership relations |
| `A` | `fga/model/promotion.fga` | OpenFGA promotion request approval relations |
| `A` | `fga/model/system.fga` | OpenFGA M2M `application:` system principal relations (`B10`) |
| `M` | `infra/terraform/okta/locals.tf` | Okta callback `redirect_uris` (`localhost:8000/auth/callback`) & R4 `arad.*` scopes (`P1`) |
| `M` | `web/nginx.conf` | Nginx proxy config for BFF/API routing (`P2`) |
| `M` | `web/src/App.tsx` | Loads current user via BFF `/auth/me` (`X1`/`X3`) |
| `M` | `web/src/api.ts` | BFF `Me` mapper, `sameEmail()`, `X-CSRF-Token` header, `logout_url` |
| `M` | `web/src/pages/AppDetail.tsx` | Case-insensitive `sameEmail()` ownership checks |
| `M` | `web/src/pages/Login.tsx` | `/auth/users`, `/auth/dev-login`, `/auth/login` + `127.0.0.1 → localhost` guard |
| `M` | `web/vite.config.ts` | Proxies `/auth` and `/v1` to `BFF_URL` (`http://localhost:8000`) |

### In `ARAD vault` (`arad-live-monitor` sidecar — zero production ARAD dependencies)
- `ARAD vault/arad-live-monitor/server.py` — `DEV`/`OKTA` mode switcher, startup port auto-detect, `Live Preview` session/Okta snapshot, `_probe_spa()`, incremental LRU log tailer.
- `ARAD vault/arad-live-monitor/index.html` — `MODE: DEV`/`OKTA` toggle, `DEV`/`OIDC` tab separation, dynamic `Live Preview` flow arrows & box glow, `#boxTerm` relative window + `4-Col`/`2x2`/`Wide Term`/`Compact` presets, `Database & Redis` (all 7 tables).
- `ARAD vault/.gitignore` — Ignores `.okta/`, `.terraform/`, `arad-live-monitor/.env`, `arad-live-monitor/.logs/`, `__pycache__/`.

---

## 3. Captured Verification & Runtime Logs

### A. Initial OIDC Callback Failure (Before `localhost` Cookie Fix)
```text
INFO:     127.0.0.1:53900 - "GET /api/auth/login HTTP/1.1" 302 Found
INFO:     127.0.0.1:57277 - "GET /auth/callback?code=AXDnQYUr...&state=4a6a3e9e-cedb-4b33-8758-2029fe58e51d HTTP/1.1" 400 Bad Request
Response: {"error":"Invalid OAuth state — please try logging in again"}
```

### B. Post-Fix Live OIDC + Stage 3 / 4 / 5 + OpenFGA Verification (`BFF :8000`, `API :8001`, `Web :5173`)
```text
Active Redis sid found: True
Stage 3 GET /api/me: {'id': 0, 'email': 'vishal.agnihotri@datagrokr.co', 'name': 'vishal agnihotri', 'role': 'manager', 'business_unit': 'Pricing', 'manager': {'id': 0, 'name': 'nawaz.s+arad-leader@datagrokr.co', 'email': 'nawaz.s+arad-leader@datagrokr.co'}}
Stage 4 GET /v1/portfolio (no cookie): 401
Stage 4 POST no CSRF: 403
Stage 5 GET /v1/portfolio: 200
Stage 5 GET /v1/governance/approvals: 200
Stage 5 POST /v1/inventory/admin/sync (non-admin -> 403): 403
```

### C. Automated Backend & Frontend Checks
```text
uv run pytest -q
-> 597 passed, 6 skipped, 1 warning in 149.32s

uv run pytest tests/shared/test_fga_client.py -v
-> 8 passed, 1 warning in 1.02s

uv run ruff check .
-> All checks passed!

uv run ruff format --check .
-> 109 files already formatted

npm run build (web/)
-> ✓ built in 1.83s
```

### D. Live Monitor LRU Terminal Feed Snapshot (`http://127.0.0.1:5175`)
```text
[17:06:44] [BFF :8001] GET /v1/portfolio/security/findings?status=excepted -> 200 (x1)
[17:06:44] [BFF :8001] GET /v1/portfolio/security/findings?status=open -> 200 (x2)
[17:06:44] [BFF :8001] GET /v1/inventory/apps -> 200 (x6)
[17:06:44] [BFF :8001] GET /v1/governance/approvals -> 200 (x7)
[17:06:44] [BFF :8001] GET /v1/inventory/apps/unclaimed -> 200 (x4)
[17:06:44] [BFF :8000] GET /v1/models -> 401 (x13)
[17:06:44] [BFF :8000] GET /v1/portfolio/security/findings?status=excepted -> 200 (x1)
[17:06:44] [BFF :8000] GET /v1/portfolio/security/findings?status=open -> 200 (x2)
[17:06:44] [BFF :8000] GET /v1/inventory/apps -> 200 (x2)
[17:06:44] [BFF :8000] GET /v1/governance/approvals -> 200 (x1)
```
