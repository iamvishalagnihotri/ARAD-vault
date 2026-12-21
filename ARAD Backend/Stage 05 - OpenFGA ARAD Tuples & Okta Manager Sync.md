---
title: Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync
stage_number: 5
sub_stages_completed:
  - 5A
  - 5B
  - 5C
  - 5D
sub_stages_remaining: []
branch: dev-vishal
rework_items:
  - B3
  - B4
  - B9
status: done
date: 2026-12-18
master_map: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
tags:
  - arad
  - stage-5
  - b3
  - b4
  - b9
  - openfga
  - gate-2
---

# Stage 05 — OpenFGA Model (`B3`), Gate 2 Tuple Wiring (`B4`) & Okta Manager Sync (`B9`)

> [!info] Stage Snapshot
> - **Master Map:** [[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]] · **Previous:** [[Stage 04 - API Pod JWT, Gate 1 Scopes & CSRF]] (`done`)
> - **Branch:** `dev-vishal` (`6dba00b`, `27982ab`)
> - **Progress:** **Sub-Stages `5A`, `5B`, `5C`, `5D` Done** · **Next:** Stage 6 (`B5` Postgres, `B6` Snyk, `B10` HTTP MCP, `B11` Read→Write, `P2`–`P4` Compose/K8s)

> [!summary]- Previous Stage Recap — Stage 04: API Pod JWT, Gate 1 Scopes & CSRF (`done`)
> Stage 04 added stateless `RS256` JWKS verification (`JWTValidator` + `FGAAuthMiddleware`), `require_scope` across all `34` `/v1/*` routes (`16` `arad.*` scopes), `B12` CSRF header checks in the BFF, and all `B2 Review` hardening fixes (`A1`–`A3`, `G1`–`G3`, `X2`), leaving Gate 2 (`OpenFGA`) as the next layer (`584 passed, 6 skipped`).
>
> ```mermaid
> flowchart LR
>     BFF["APP_TYPE=bff :8001<br/>PKCE · Redis · B12 CSRF"] -->|"Bearer RS256 JWT"| MW["FGAAuthMiddleware<br/>JWTValidator (4A) + OpenFGA resolve_scope (5B)"]
>     MW -->|"Gate 1: require_scope (4B)"| G2["Gate 2: OpenFGA (Stage 5)<br/>check / list_objects"]
> ```

---

## Part I — Stage Architecture, Notes & Verification

### Sub-Stage `5A` — Modular OpenFGA Model & `fga model test` Suite (`B3` · `done`)

Created the modular OpenFGA `1.2` authorization model under `fga/model/` (using `arad_app` to avoid colliding with HOV's `application` M2M type):

```text
fga/model/
├── fga.mod            # schema: "1.2" modular manifest
├── platform.fga       # type user; type platform (admin, reader, member, can_read_audit, can_grant_exception)
├── bizunit.fga        # type bizunit (platform, manager, member)
├── system.fga         # type system (platform, owner, can_approve)
├── arad_app.fga       # type arad_app (platform, parent_bizunit, owner, sponsor, discovered_viewer; can_read/write/register/...)
├── promotion.fga      # type promotion (platform, parent_app, approver; can_read, can_decide)
└── core.fga.yaml      # 6 test suites: 36 check assertions + 3 list_objects assertions across all 5 roles
```

- **Verified via `fga.exe v0.9.0`:**
  - `fga model validate --file fga.mod` → `{"is_valid": true, "size_kb": 1.85}`
  - `fga model test --tests core.fga.yaml` → **`Tests 6/6 passing` · `Checks 36/36 passing` · `ListObjects 3/3 passing`**

---

### Sub-Stage `5B` — OpenFGA SDK Client, Redis Cache & Middleware (`done`)

Implemented `api/services/auth/fga/` (`__init__.py`, `constants.py`, `exceptions.py`, `client.py`):
- **Canonical Identifiers:** `to_fga_user(email)` (lowercased), `to_fga_bizunit(name)`, `to_fga_app(id)`, `to_fga_system(name)`, `to_fga_promotion(id)` — eliminates mixed-case principal mismatches.
- **SDK + Local In-Memory Evaluator + Redis Cache:** Uses `openfga-sdk` (`OpenFgaClient`) when `OPENFGA_STORE_ID` is set; uses deterministic `InMemoryFGABackend` when `OPENFGA_STORE_ID == ""` in `ENV=local`; fails closed (`FGAUnavailableError` → `503 Retry-After: 1`) outside `ENV=local` or when OpenFGA is unreachable. Caches checks/lists in Redis (`OPENFGA_CACHE_TTL_SECONDS = 60`) and invalidates user keys on tuple writes/deletes.
- **Lifespan & Middleware:** Wired `get_fga_client().startup()` / `close()` into `api/main.py` and `resolve_scope()` into `FGAAuthMiddleware` (`services/auth/fga_auth_middleware.py`) to populate `is_platform_admin` and `is_leadership` from OpenFGA (never from JWT `groups`).

---

### Sub-Stage `5C` — Inventory `B4` Wiring & Tuple Lifecycle (`done`)

- Replaced Python role filtering in `api/inventory/service.py` (`visible_apps`, `can_view`) with OpenFGA `check` / `list_objects` (`platform:arad` `admin`/`reader` unrestricted `"*"`, explicit `if not app_ids: return []` empty-list guard).
- Wired tuple writes/deletes on `sync_repos` (`discovered_viewer`), `register_app` (`owner`, `sponsor`, `parent_bizunit`, and deletes `discovered_viewer`), and `transfer_owner` (atomically deletes old `owner` tuple and writes new `owner` tuple).
- Removed `require_role` from `api/inventory/controller.py` (`register`, `admin/sync`).

---

### Sub-Stage `5D` — Governance/Cost/Scanning/Portfolio `B4` & `B9` Manager Sync (`done`)

- Replaced remaining route/service `Role` / `require_role` / `_can_update` / `can_decide` checks across:
  - `api/scanning/controller.py` (`poll`, `trigger_scan`)
  - `api/cost/controller.py` (`_can_update`, `detect`)
  - `api/portfolio/controller.py` (`get_policies`, `audit_log`, `ping`)
  - `api/governance/controller.py` & `service.py` (`retier`, `grant_exception`, `revoke_exception`, `my_approvals`, `rescan`, `can_decide`)
- **Okta Manager & Business Unit Sync (`B9`):** Updated `_sync_okta_user` in `api/bff/controller.py` to resolve Okta's `manager_id` / `manager` email claim to `User.manager_id` (FK) and `department` claim to `User.business_unit`.
- **Tests Added:** `api/tests/shared/test_fga_client.py` (canonical normalization, empty `list_objects` guard, `transfer_owner` tuple removal, `FGAAuthMiddleware` OpenFGA admin + `503` fail-closed, `B9` manager/department sync).

---

### Final Deep Cross-Stage Audit (`Stage 1` → `Stage 5`) & Fixes Applied

| Stage | Audit Check | Problem Found | Fix Applied |
|---|---|---|---|
| **Stage 1** | Startup & config guards | Verified `A2` refuses non-local API without JWT settings; `FGAClient.startup()` refuses non-local API without `OPENFGA_STORE_ID` | Verified clean (no change needed) |
| **Stage 2** | OpenAPI `/v1/*` contract snapshot | Verified Stage 5 Gate 2 changes preserve all 34 `/v1/*` routes and `x-required-scopes` | `test_contract.py` passing |
| **Stage 3** | BFF PKCE, session TTL, fixation, `B9` sync | Verified `R1`–`R9`, `C1`–`C4`, and `_sync_okta_user` backward-compat with `manager_email`/`department` | Verified clean (`200` on live probes) |
| **Stage 4** | JWT, Gate 1 scopes, `A1`–`A3`, `G1`–`G3`, `X2` | `FGAAuthMiddleware` now resolves `is_platform_admin` via OpenFGA (no JWT `groups` bypass) | Verified clean (`test_jwt_validator.py` + `test_fga_client.py`) |
| **Stage 5** | `_run_sync` cross-loop async dispatch (`services/auth/fga/client.py`) | `startup()` bound `self._sdk_client` & `self._redis` to Uvicorn's main event loop, while sync routes called `asyncio.run()` in a worker-thread loop | Captured `self._loop` in `startup()` and dispatched via `asyncio.run_coroutine_threadsafe(coro, client._loop).result()` (`27982ab`) |
| **Stage 5** | Remaining Python `Role` checks in `api/governance/service.py` | `grant_exception` and `revoke_exception` still checked `admin.role != Role.platform_admin` | Replaced with `sync_check(admin.email, PERM_CAN_GRANT_EXCEPTION, PLATFORM_OBJECT)` and removed unused `Role` import (`27982ab`) |
| **Monitor** | `Live Preview` `lp-fga` node (`arad-live-monitor`) | `lp-fga` still displayed `Stage 5 (Planned)` / `PLANNED` | Updated `server.py` & `index.html` to reflect live Stage 5 Gate 2 state (`InMemoryFGABackend` in `ENV=local` / OpenFGA server when configured) |

#### Verification Summary
- **`fga model validate` & `fga model test`:** `is_valid: true` · `6/6` tests, `36/36` checks, `3/3` list_objects passing.
- **`uv run pytest -q`:** **`589 passed, 6 skipped`** (`exit 0`).
- **`uv run ruff check .` & `uv run ruff format --check .`:** `All checks passed!`, `109 files already formatted` (`exit 0`).

---

## Part II — Interactive Prompt & Response Log

**Entry 01** · `2026-12-17 19:10`

> [!quote] Prompt
> Perform a pre-implementation architecture audit for **Stage 5 (OpenFGA `B3`/`B4` & Okta Manager Sync `B9`)** against `REWORK.md`, `ARAD Backend Reconstruction Plan`, `B2 Review`, and the Okta configuration spec. Identify all edge cases upfront (subject canonicalization, empty `list_objects` behavior, `discovered` app visibility, atomic owner transfer, fail-closed `503` handling, `B9` manager FK resolution, and residual `Role` checks) and define a `5A`–`5D` execution plan.

> [!abstract]- Response & Details
> - Audited `REWORK.md`, Reconstruction Plan, `B2 Review`, Nawaz's Okta PDF, and live API files.
> - Identified 7 upfront edge cases (email vs `uid` canonicalization, empty `list_objects` `[]` guard, `discovered` app visibility, atomic `transfer` tuple swap, fail-closed `503`, `B9` email→FK lookup, and all remaining `Role` checks) and finalized the `5A`–`5D` plan.

**Entry 02** · `2026-12-17 20:15`

> [!quote] Prompt
> Execute **Stage 5 (`5A` → `5D`)**: implement the OpenFGA authorization model (`fga/model/*`), Gate 2 `FGAClient` + `InMemoryFGABackend` + middleware wiring (`services/auth/fga/*`), domain `B4` authorization across `inventory`, `scanning`, `cost`, `portfolio`, and `governance`, and Okta manager/department sync (`B9` in `bff/controller.py`). Verify all tests pass and commit.

> [!abstract]- Response & Details
> - Implemented `fga/model/*` (`5A`), `services/auth/fga/*` + `FGAAuthMiddleware` + `main.py` (`5B`), `inventory` `B4` wiring (`5C`), and `scanning`/`cost`/`portfolio`/`governance` `B4` + `bff/controller.py` `B9` (`5D`).
> - Verified `589 passed, 6 skipped` and committed `6dba00b`.

**Entry 03** · `2026-12-17 21:20`

> [!quote] Prompt
> Run a deep post-implementation audit over **Stage 5**: inspect `api/api/` for any remaining `.role` or `require_role` checks, verify async/sync OpenFGA client execution across FastAPI worker threads, resolve any integration defects, re-run the test suite, and record findings in the Stage 05 log.

> [!abstract]- Response & Details
> - Audited `api/api/` for `.role` / `require_role`, caught and fixed the `_run_sync` cross-loop dispatch bug (`client._loop` + `run_coroutine_threadsafe`) and the remaining `admin.role` checks in `governance/service.py`.
> - Re-verified `589 passed, 6 skipped` and committed `27982ab`.

**Entry 04** · `2026-12-17 22:45`

> [!quote] Prompt
> Create `Stage 05 - OpenFGA ARAD Tuples & Okta Manager Sync.md` following the vault's Stage 01–04 structure, run a cross-stage audit across Stages 1–5 (including `X3` `/auth/me` profile claims and `M2M` `application:` principals), update `arad-live-monitor` `lp-fga` to live Stage 5 status, and commit.

> [!abstract]- Response & Details
> - Ran cross-stage audit (`Stage 1` → `Stage 5`), closed `M2M` (`B10`), `X3` (`business_unit` + `manager_email`), and 8 deep-audit defects (`1aeed89`).
> - Updated `arad-live-monitor` `lp-fga` from `PLANNED` to live Stage 5 Gate 2 status, and recorded this Stage 05 log.

**Entry 05** · `2026-12-21 13:46`

> [!quote] Prompt
> Analyse `origin/feat/p2-openfga` for Docker + OpenFGA completeness and merge conflicts against `dev-vishal`. After approval, merge it into `dev-vishal` without altering upstream branch logic, and verify the local OpenFGA stack end-to-end inside `arad-live-monitor`.

> [!abstract]- Response & Details
> - Merged `origin/feat/p2-openfga` (`62385e8`) cleanly into `dev-vishal` (`9b7b098`, `8` files changed, `0` conflicts): added `openfga-postgres`, `openfga-migrate`, `openfga` (`v1.15.1`, `:8080` API + `:3000/playground`), `scripts/fga_bootstrap.sh`, `scripts/seed_fga.py`, and `api/tests/scripts/test_seed_fga.py`.
> - Started OpenFGA + Postgres via Docker Compose, bootstrapped store (`01MABV3NTB80AN69MRZE8S6M37`) and modular model (`01MABV3QQ7GQA966EW1G7061MJ`) with `openfga/cli:v0.9.0`, and seeded **`32` starting tuples** (`facts_found=32 already_there=0 written=32 extra=0`).
> - Verified in `arad-live-monitor` (`Review Verify` + `Live Preview` → `lp-fga`): **`mode: "real OpenFGA SDK"`**, API log **`"OpenFGA SDK client initialized"`**, `compose_has_openfga_service: true`, `openfga_store_id_set: true`.

**Entry 06** · `2026-12-21 14:55`

> [!quote] Prompt
> Diagnose why `http://localhost:8000/auth/login` returned Python `http.server` `404` while `http://127.0.0.1:8000/auth/login` returned `302` to Okta, resolve the port conflict without modifying merged branch code, and verify all ARAD, OpenFGA, and Monitor links.

> [!abstract]- Response & Details
> - Root cause: external `python.exe -m http.server 8000` (`PID 24532`, parent `pwsh.exe` `PID 23796`) was occupying IPv6 `[::]:8000`, shadowing `ARAD BFF` (`127.0.0.1:8000`) and Vite's `/auth` proxy.
> - Terminated `PID 23796`/`24532` and verified all links live: `:5173/` (`200`), `:5173/auth/login` (`302`), `:8000/health` (`200`), `:8000/auth/login` (`302`), `:8001/v1/health` (`200`), `:8080/healthz` (`200`), `:3000/playground` (`200`), and `:5175` monitor endpoints (`200`).

**Entry 07** · `2026-12-21 15:25`

> [!quote] Prompt
> Fix the remaining Ruff `I001` import ordering issue in `api/tests/scripts/test_seed_fga.py`, run full `api/` pytest, Ruff lint/format, `web/` build, and live service/monitor verification, then push both `dev-vishal` and `ARAD vault`.

> [!abstract]- Response & Details
> - Fixed `I001` in `api/tests/scripts/test_seed_fga.py` (`ruff check --fix`).
> - Full verification gates:
>   - `uv run ruff check .` → **`All checks passed!`**
>   - `uv run ruff format --check .` → **`110 files already formatted`**
>   - `uv run pytest -q` → **`598 passed, 6 skipped`**
>   - `npm run build` (`web/`) → **`✓ built in 880ms`**
>   - Live verification across all **14** endpoints (`:5173`, `:8000`, `:8001`, `:8080`, `:3000/playground`, `:5175`) → **`[OK]`** (`real OpenFGA SDK`, `Compose has OpenFGA: True`, `Compat removed: True`).
> - Added circular refresh button (`#homeRefreshBtn`, `fb1bf06`) to the Monitor Home panel right.
