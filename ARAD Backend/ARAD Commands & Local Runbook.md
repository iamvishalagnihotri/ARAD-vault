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

## 6. Upcoming Stage Commands *(Added as Each Stage Completes)*
- **Stage 3 (`BFF` + Redis + Okta PKCE — `done`):**
  ```powershell
  Set-Location "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api"
  $env:APP_TYPE="bff"; uv run uvicorn main:app --port 8001
  uv run pytest tests/bff/ -v
  ```
- **Stage 5 (`OpenFGA`):** `fga model test` for `.fga.yaml` authorization tuples.
- **Stage 6 (`Compose` + Postgres + MCP):** `docker compose up --build`, `alembic upgrade head` against Postgres.
