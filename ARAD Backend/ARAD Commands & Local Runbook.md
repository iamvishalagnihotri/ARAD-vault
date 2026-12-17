---
title: ARAD Commands & Local Runbook
project: ARAD-Control-Plane-Rework
owner: Vishal Agnihotri
updated: 2026-12-11
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - commands
  - runbook
  - local-dev
---

# ARAD Commands & Local Runbook

> [!info] Living Command Reference
> Keep this file updated across every stage as new services are added (`Stage 3` Redis + `APP_TYPE=bff`, `Stage 5` OpenFGA `fga model test`, `Stage 6` Postgres + Docker Compose + MCP).

---

## 1. Local Dev Setup, DB Migrate & Seed (`Stage 2 / B1`)

Run from `C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api`:

```powershell
# 1. Verify resolved non-secret settings (expects: api local dev sqlite:///./arad.db)
uv run python -c "from core.settings import get_settings as g; s=g(); print(s.APP_TYPE, s.env, s.auth_mode, s.database_url)"

# 2. Check Alembic head (expects: c90c9cb37b2a (head)) and apply migrations
uv run alembic heads
uv run alembic upgrade head

# 3. Seed local dev users (and optional demo apps/cost)
uv run python ..\scripts\seed_users.py
# Optional demo apps & cost:
# uv run python ..\scripts\seed_apps.py
# uv run python ..\scripts\seed_cost.py
```

---

## 2. Start Backend & Frontend Locally

### Backend (`api/` — Port `8000`)
```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"
uv run uvicorn main:app --port 8000
# With auto-reload during coding:
# uv run uvicorn main:app --reload --port 8000
```

### Frontend (`web/` — Port `5173`)
```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\web"
# First time only (if node_modules is missing):
# npm ci
npm run dev
```

Open **`http://localhost:5173`** in your browser.

---

## 3. Live Endpoint Smoke Checks (`curl.exe`)

Run in a separate PowerShell window while `uvicorn` and `vite` are running:

```powershell
# Health check -> {"status":"ok"}
curl.exe http://127.0.0.1:8000/v1/health

# Protected route without login -> 401 application/problem+json (RFC 9457 + correlation_id)
curl.exe -i http://127.0.0.1:8000/v1/inventory/apps

# Local dev-login user list
curl.exe http://127.0.0.1:8000/api/auth/users

# Verify Vite proxy forwards /v1/* -> :8000
curl.exe http://localhost:5173/v1/health
```

---

## 4. Quality Gates & Contract Lock

### Backend (`api/`)
```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"

# Lint & formatting
uv run ruff check .
uv run ruff format --check .

# Full test suite (542 passed, 6 skipped)
uv run pytest -ra

# Lock OpenAPI snapshot after intentional /v1/* schema changes
$env:UPDATE_SNAPSHOT="1"; uv run pytest tests/test_contract.py; Remove-Item Env:UPDATE_SNAPSHOT

# Alembic migration head check
uv run alembic heads
```

### Frontend & E2E (`web/`)
```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\web"

# TypeScript + Vite production build
npm run build

# Playwright E2E (requires Chrome or `npx playwright install chromium` once)
npx playwright test
```

---

## 5. Safe Git Branch Sync & Merge Playbook

When pulling a teammate's branch (e.g., `origin/dev-bhuvan`) into `dev-vishal`:

```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework"

# 1. Fetch remote refs without modifying any local branch
git fetch --all --prune

# 2. Preview commits and files coming in
git log dev-vishal..origin/dev-bhuvan --stat -n 10

# 3. Dry-run merge in memory (exit 0 = zero conflicts)
git merge-tree --write-tree dev-vishal origin/dev-bhuvan

# 4. Merge cleanly into your current branch
git merge origin/dev-bhuvan --no-edit

# 5. Re-run quality gates before coding further
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"
uv run ruff check .; uv run ruff format --check .; uv run pytest -ra
```

---

## 6. Stage 3 (`BFF`, Redis & Okta PKCE) — Step-by-Step Browser & Redis Verification

> [!note] Why Test BFF Directly on `:8001` at Stage `3C` (`83f8327`)
> At commit `83f8327` (`Stage 3C`), `web/` (`F1`) still proxies `/api` to `:8000` and hasn't been wired to `/auth/*` yet — so you open the **BFF directly on `http://localhost:8001`** in Chrome to inspect the full Stage 3 flow (`BFF` → `Okta` → `Redis` → `API :8000`).

### Step 1 — Start Redis (Docker)

```powershell
docker run -d --name arad-redis -p 6379:6379 redis:7-alpine
docker exec arad-redis redis-cli ping
# Expected: PONG
```

### Step 2 — Start the API Pod (`APP_TYPE=api` on `:8000`)

Open **Terminal 1**:

```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"
$env:APP_TYPE="api"
$env:ENV="local"
$env:AUTH_MODE="dev"
$env:DATABASE_URL="sqlite:///./arad.db"
$env:SESSION_SECRET="local-dev-secret"

uv run alembic upgrade head
uv run python ..\scripts\seed_users.py
uv run python ..\scripts\seed_apps.py
uv run uvicorn main:app --port 8000
```

Quick check: `http://127.0.0.1:8000/v1/health` → `{"status":"ok"}`.

### Step 3 — Start the BFF Pod (`APP_TYPE=bff` on `:8001`, Zero File Changes)

Open **Terminal 2** (`AUTH_MODE=dev` gives you full end-to-end BFF session, Redis token storage, `/auth/me`, and `/v1/*` proxy verification with zero file or Okta credential edits):

```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"
$env:APP_TYPE="bff"
$env:ENV="local"
$env:AUTH_MODE="dev"
$env:REDIS_ENABLED="true"
$env:REDIS_URL="redis://localhost:6379/0"
$env:SESSION_SECRET="local-dev-secret"
$env:FRONTEND_URL="http://localhost:5173"
$env:API_UPSTREAM_URL="http://localhost:8000"

uv run uvicorn main:app --port 8001
```

> [!info] Real Okta (`integrator-9490279.okta.com`) Behavior Without Changing Files
> If you swap `$env:AUTH_MODE="oidc"` and export `OKTA_ISSUER` / `OKTA_CLIENT_ID` from `terraform -chdir=infra/terraform/okta output`, BFF will fetch `.well-known/openid-configuration` and `GET http://localhost:8001/auth/login` will generate the real **`302` PKCE `S256` redirect** in Chrome's Network tab. However, Okta itself will stop at two server-side checks until Terraform & `bff/service.py` are aligned:
> 1. `infra/terraform/okta/locals.tf` currently registers `http://localhost:8000/api/auth/callback` (not `http://localhost:8001/auth/callback`).
> 2. `infra/terraform/okta/locals.tf` whitelists `arad.inventory:read` etc. (`arad.*`), while `api/bff/service.py` requests `inventory:read` etc. (`invalid_scope`).

### Step 4 — Start the Interactive `arad-live-monitor` Project (`:5175`)

Open **Terminal 3** and run the standalone monitor project inside `ARAD vault/arad-live-monitor/` (integrates read-only with `:8001`, `:8000`, Redis `:6379`, and `arad.db` without editing `ARAD-Control-Plane-Rework`):

```powershell
uv --directory "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api" run uvicorn --app-dir "C:\sasivan\Project\ARAD\ARAD vault\arad-live-monitor" server:app --port 5175
```

Then open **`http://127.0.0.1:5175`** in Chrome.

### Step 5 — Verify Stages 1–4, Database & Redis in `arad-live-monitor` (`http://127.0.0.1:5175`)

1. **Tabs & Stage Flows (`All` · `Stage 1` · `Stage 2` · `Stage 3` · `Stage 4` · `Database & Redis`):**
   - Pick any stage tab to see that stage's test boxes and its interactive **`▶ Run`** / **`Clear`** flow row(s) (e.g., `Stage 3` includes both **Flow 3A · Dev Session Lifecycle** and **Flow 3B · Okta PKCE S256**).
   - Clicking any architecture tile or flow button animates **only** its active flow arrows on the diagram.
2. **3-Box Expandable Inspector Below (Drag Any of the 4 Corners or Click `⤢`):**
   - **Live Response:** Actual HTTP status, `correlation_id`, and JSON payload.
   - **Clicked Box State** *(appears when a box/step is clicked)*: Shows `selected_tab`, `box_or_step`, `http_status`, `via`, `session_id`, `bff_sid_present`, and `data_summary`.
   - **Live Session, Cookie ID & Redis State:** Auto-refreshes `bff_sid_cookie`, `session_id`, `role`, `scopes`, and live `local:bff:*` Redis keys.
3. **Optional Terminal Redis Check:**
   ```powershell
   docker exec arad-redis redis-cli KEYS "local:bff:*"
   docker exec arad-redis redis-cli GET "local:bff:token:<paste-uuid>"
   ```

### Stage 3 & Stage 4 Automated Tests
```powershell
Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"
uv run pytest tests/bff/ tests/shared/ -v
```

> [!tip] Returning to Latest `dev-vishal` After Inspecting `3C` (`83f8327`)
> ```powershell
> Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework"
> git checkout dev-vishal
> ```

---

## 7. Upcoming Stage Commands *(Added as Each Stage Completes)*
- **Stage 5 (`OpenFGA`):** `fga model test` for `.fga.yaml` authorization tuples.
- **Stage 6 (`Compose` + Postgres + MCP):** `docker compose up --build`, `alembic upgrade head` against Postgres.
