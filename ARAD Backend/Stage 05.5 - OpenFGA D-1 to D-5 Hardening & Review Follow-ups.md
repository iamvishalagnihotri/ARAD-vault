---
title: Stage 05.5 - OpenFGA D-1 to D-5 Hardening & Review Follow-ups
project: ARAD-Control-Plane-Rework
branch: feat/fga-d1-d5-model
status: in_progress
linked_plan: "[[ARAD Backend Reconstruction Plan (HOV Alignment — Week 2 Onward)]]"
linked_decisions: "[[Vishal - Decisions and Work Plan (21 Dec 2026)]]"
tags:
  - arad
  - stage-5-5
  - openfga
  - rebac
---

# Stage 05.5 — OpenFGA `D-1`–`D-5` Hardening & Review Follow-ups

> [!info] Scope & Branch Protocol
> - **Branch:** `feat/fga-d1-d5-model` off `dev-vishal` (`2dbfc0e`). Merge into `dev-vishal` **only after approval**; open a PR into `dev` once Steps 1–4 pass on real OpenFGA.
> - **Source:** [[Vishal - Decisions and Work Plan (21 Dec 2026)]] (from Nawaz).
> - **Workflow:** Strictly 2 turns per step — **Turn 1** (analysis + monitor preview, zero edits) → **Turn 2** (implementation + tests + monitor verification + log).

---

## Part I — Progress Tracker

| Step | Scope | Status | Verification |
| :-: | :--- | :--- | :--- |
| **1** | Rule book (`fga/model/*`) + `scripts/seed_fga.py` (`D-1`, `D-2`, `D-4`, `D-5`: drop `F6`, add `F14`/`F15`, `platform.viewer`, `user.manager`) | `done` *(Docker `fga model test` pending Docker start)* | `9 passed` (`test_seed_fga.py` + `test_fga_client.py`), `ruff check` clean |
| **2** | **Issues 1 & 3** (`ConflictOptions` IGNORE on duplicate/missing; `register_app`, `transfer_owner`, `sync_repos` write OpenFGA before DB commit + rollback/compensate) | `done` | `43 passed`, `ruff check` clean, `110 files already formatted` |
| **3** | **Issue 4** (remove `_ensure_local_fga_seeded`, strict in-memory backend, `build_desired_tuples` test helper, real-OpenFGA CI test) | `next` | — |
| **4** | **Issue 2** (login tuple sync on Okta + dev login, fail closed) | `pending` | — |
| **5** | **Issue 5 & `D-3`** (Gate 2 on remaining routes, replace role checks, admin alert via OpenFGA, remove `require_role`) | `pending` | — |

---

## Part II — Interactive Prompt & Response Log

### Step 1 — Rule Book & Loader (`D-1`, `D-2`, `D-4`, `D-5`)

**Step 1 · Turn 1** · `2026-12-21 17:50`

> [!quote] Prompt
> Analyse `fga/model/{fga.mod,platform.fga,bizunit.fga,arad_app.fga,core.fga.yaml}`, `api/services/auth/fga/constants.py`, `scripts/seed_fga.py`, and `api/tests/scripts/test_seed_fga.py` against `D-1`, `D-2`, `D-4`, and `D-5` from Nawaz's 21 Dec plan. List exact gaps, state the choice on `bizunit.manager`, outline the verification plan across `fga model test`, `arad-live-monitor`, and OpenFGA Playground, and wait for approval before editing.

> [!abstract]- Response & Details
> - Identified 6 gaps: missing `user.manager` and `platform.viewer` in `platform.fga`; `manager from parent_bizunit` still granting read/write/cost in `arad_app.fga`; unused `bizunit.manager` in `bizunit.fga`; missing `REL_VIEWER` in `constants.py`; `seed_fga.py` still emitting `F6` without `F14`/`F15`; outdated `core.fga.yaml` and `test_seed_fga.py`.
> - Chose to **remove** `bizunit.manager` from `bizunit.fga` cleanly (noted for Nawaz's `B3` review).

**Step 1 · Turn 2** · `2026-12-22 12:45`

> [!quote] Prompt
> Implement the approved `D-1`, `D-2`, `D-4`, and `D-5` changes on `feat/fga-d1-d5-model` without touching `dev-vishal`. Verify with `test_seed_fga.py`, `test_fga_client.py`, and Ruff (plus `fga model test` if Docker is running), and document how to inspect the new model and tuples in `arad-live-monitor` and OpenFGA Playground.

> [!abstract]- Response & Details
> - Updated `platform.fga`, `bizunit.fga`, `arad_app.fga`, `constants.py`, `scripts/seed_fga.py`, `core.fga.yaml`, and `api/tests/scripts/test_seed_fga.py`.
> - Verified: `uv run pytest tests/scripts/test_seed_fga.py tests/shared/test_fga_client.py -v` → **`9 passed in 0.44s`**; `uv run ruff check .` → **`All checks passed!`**; `fga model test` skipped because Docker Desktop was stopped (`DOCKER_STOPPED`).
> - Monitor check: `Home` → `Review Verify` (`openfga_runtime.mode`) and `Live Preview` → `OpenFGA Gate 2` (`lp-fga`); Playground at `http://localhost:3000/playground`.

---

### Step 2 — Idempotent Writes & OpenFGA-Before-DB (`Issues 1 & 3`)

**Step 2 · Turn 1** · `2026-12-22 12:49`

> [!quote] Prompt
> Perform a read-only audit of `api/services/auth/fga/client.py` (`write_tuples`) and `api/api/inventory/service.py` (`sync_repos`, `register_app`, `transfer_owner`) for Issues 1 and 3: duplicate/missing tuple `503` failures on real OpenFGA v1.15.1 and DB-before-OpenFGA commit ordering. Specify how to verify in `arad-live-monitor` and wait for approval before editing.

> [!abstract]- Response & Details
> - Found `write_tuples()` lacked `on_duplicate` / `on_missing` conflict options, and `register_app()` re-wrote existing `F7` (`platform→app`) and `F4` (`platform→bizunit`) tuples.
> - Found `db.commit()` ran **before** `sync_write_tuples()` in `sync_repos` (lines 59/70), `register_app` (197/200), and `transfer_owner` (219/222).
> - Monitor verification plan: `Live Preview` (`lp-fga → lp-inv → lp-db`), `#boxTerm` showing `POST /v1/inventory/apps/<id>/register -> 200`, and `Database & Redis` → `DB: applications` staying `discovered` on forced `503`.

**Step 2 · Turn 2** · `2026-12-22 12:51`

> [!quote] Prompt
> Implement the approved Issues 1 and 3 fixes on `feat/fga-d1-d5-model`: configure `ConflictOptions` (`IGNORE` for duplicates and missing deletes) in `FGAClient.write_tuples()`, restrict `register_app()` writes to `owner`/`sponsor`/`parent_bizunit` (+ delete `discovered_viewer`), move OpenFGA writes ahead of `db.commit()` with rollback/compensation in `sync_repos`, `register_app`, and `transfer_owner`, add unit + failure-injection tests, and run pytest and Ruff.

> [!abstract]- Response & Details
> - Updated `api/services/auth/fga/client.py` with `ConflictOptions(on_duplicate_writes=IGNORE, on_missing_deletes=IGNORE)`.
> - Updated `api/api/inventory/service.py` (`sync_repos`, `register_app`, `transfer_owner`) to write OpenFGA before `db.commit()`, rollback session on OpenFGA failure, and compensate tuples on DB commit failure.
> - Added `test_write_tuples_passes_ignore_conflict_options` and `test_register_and_transfer_roll_back_db_when_openfga_fails` to `api/tests/shared/test_fga_client.py`.
> - Verified: `uv run pytest tests/shared/test_fga_client.py tests/scripts/test_seed_fga.py tests/test_registry.py -v` → **`43 passed in 3.02s`**; `uv run ruff check .` → **`All checks passed!`**; `uv run ruff format --check .` → **`110 files already formatted`**.
