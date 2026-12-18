# Review Follow-up — X1 Merge, OpenFGA Runtime, Compose `8b83ad5`, and BFF `/api/*` Cleanup

> **Reviewer Questions (Nawaz):**
> 1. Push `dev-vishal` (`cb2710f`+) to GitHub (`origin/dev-vishal` was at `2c41d05`).
> 2. Did the API log say `"OpenFGA SDK client initialized"` (real server) or `"local in-memory mode"`? If real, how were store, model, and starting facts loaded?
> 3. Include Bhuvan's `8b83ad5` (`fix(compose): pass Postgres DATABASE_URL to bff service`).
> 4. Can the `/api/*` copy routes (`compat_router`) in the BFF be removed now that `X1` is merged?

---

## Point-by-Point Analysis & Actions Taken

### 1. Push `dev-vishal` to GitHub (`done`)
- **Finding:** `cb2710f` (`Merge origin/feat/x1-frontend-bff into dev-vishal`) had only been committed locally while `origin/dev-vishal` was still at `2c41d05`.
- **Action:** Pushed `dev-vishal` to `origin/dev-vishal` at **`ba35e1f`** (`HEAD == origin/dev-vishal`, verified in monitor via `Review Verify`).

---

### 2. OpenFGA Runtime Mode (`in-memory` vs Real Server)
- **Honest Answer:** When run locally (`ENV=local`, `OPENFGA_STORE_ID` unset), the API logged **local in-memory mode**, **not** a real OpenFGA server:
  ```json
  {"timestamp": "2026-12-18T13:18:34.413770+00:00", "level": "INFO", "logger": "services.auth.fga.client", "message": "OpenFGA running in local in-memory mode (OPENFGA_STORE_ID unset)"}
  {"timestamp": "2026-12-18T13:18:34.413901+00:00", "level": "INFO", "logger": "main", "message": "API: OpenFGA client startup complete"}
  ```
- **Why:**
  - `api/services/auth/fga/client.py` initializes `OpenFgaClient` (`"OpenFGA SDK client initialized"`) only when `OPENFGA_STORE_ID` is non-empty; otherwise it falls back to `InMemoryFGABackend`.
  - `docker-compose.yml` does **not** define an `openfga` service yet (`compose_has_openfga_service: false`), and there is no store-creation / model-upload / tuple-seeding bootstrap script in `ARAD-Control-Plane-Rework` yet.
- **What Is Needed for Real OpenFGA in Compose (`P2` / `B3` follow-up):**
  1. Add `openfga` (+ `openfga-migrate`) service to `docker-compose.yml`.
  2. Add a bootstrap step/script that creates the OpenFGA store, uploads `fga/model/fga.mod` + `*.fga`, seeds initial `platform:arad` tuples, and passes `OPENFGA_API_URL` + `OPENFGA_STORE_ID` to `api`.

---

### 3. Include Bhuvan's `8b83ad5` (`done`)
- **Finding:** `origin/feat/p2-compose-full` added `8b83ad5` (`fix(compose): pass Postgres DATABASE_URL to bff service`), adding `DATABASE_URL: postgresql+psycopg://arad:${POSTGRES_PASSWORD}@postgres:5432/arad` to the `bff` service in `docker-compose.yml`.
- **Action:** Merged `origin/feat/p2-compose-full` (`8b83ad5`) cleanly into `dev-vishal` with zero conflicts (`includes_bhuvan_8b83ad5: true`).

---

### 4. Remove `/api/*` Copy Routes (`compat_router`) in the BFF (`done`)
- **Finding:** After merging `origin/feat/x1-frontend-bff`, `web/src/**` and `web/vite.config.ts` have **zero `/api/` references** (`web_remaining_api_refs: []`); the frontend exclusively uses `/auth/*` and `/v1/*`.
- **Action:** Removed `compat_router` (`/api/me`, `/api/auth/*`) from `api/bff/controller.py` and `api/core/app_registry.py` (`ba35e1f`).
- **Verification:**
  - `uv run pytest tests/bff -q` → **`36 passed`**
  - `uv run ruff check .` → **`All checks passed!`**
  - `uv run ruff format --check .` → **`109 files already formatted`**
  - Live `BFF :8000`: `GET /api/me` → **`404`** (`compat_routes_removed: true`), `GET /auth/me` → **`401`** (expected when unauthenticated).

---

## Live Monitor Verification (`http://127.0.0.1:5175` → `Home` → `Review Verify`)

Added **`GET /api/monitor/review-verify`** in `arad-live-monitor/server.py` and the **`Review Verify`** button in `Home` (`1 · LOGIN SCREEN`):

```json
{
  "git_sync": {
    "head": "ba35e1f",
    "origin_dev_vishal": "ba35e1f",
    "pushed_in_sync": true,
    "includes_bhuvan_8b83ad5": true
  },
  "openfga_runtime": {
    "mode": "in-memory (OPENFGA_STORE_ID unset)",
    "api_startup_log": "{\"timestamp\": \"2026-12-18T13:18:34.413770+00:00\", \"level\": \"INFO\", \"logger\": \"services.auth.fga.client\", \"message\": \"OpenFGA running in local in-memory mode (OPENFGA_STORE_ID unset)\"}",
    "compose_has_openfga_service": false
  },
  "bff_compat_cleanup": {
    "bff_get_api_me_status": 404,
    "bff_get_auth_me_status": 401,
    "compat_routes_removed": true,
    "web_remaining_api_refs": []
  }
}
```
