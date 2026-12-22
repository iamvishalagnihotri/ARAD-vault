
From: Nawaz. Branch: `dev-vishal` at `a1136b7` (Bhuvan's `feat/p2-openfga` merged, so the real OpenFGA now runs in compose).

This note records four decisions on OpenFGA permissions, the backend items you are taking over from me, and the order to work in. The rule-book (`fga/model/`) and loader (`scripts/seed_fga.py`) changes below are yours to make; I review them as part of B3.

---

## 1. Decisions

### D-1. Managers keep the demo's behaviour: see their team's apps, change only their own (done)

**Rule:** a manager can
- **see** apps they own, apps they sponsor, and apps owned by their **direct reports**;
- **change** (scan, request promotion, edit cost limits) only apps they **own or sponsor**.

This is exactly what the role-based demo does today (`main`: `visible_apps` in `api/inventory/service.py`, `_can_update` in `api/cost/controller.py`). Business units do **not** widen a manager's reach. Portfolio and Cost totals for a manager are their team's apps, as now.

**What changes in the rule book:**
- Remove `manager from parent_bizunit` from `arad_app.can_read`, `can_write` and `can_update_cost`.
- Model the reporting line on the person, not the app, so it needs no per-app facts and no work on transfer:
  ```
  type user
    relations
      define manager: [user]          # "raj is manager of user:aneesh"

  type arad_app
    relations
      ...
      define can_read: owner or sponsor or manager from owner or admin from platform
                       or reader from platform or viewer from platform or discovered_viewer
      define can_write: owner or sponsor or admin from platform
      define can_update_cost: owner or sponsor or admin from platform
  ```
  `manager from owner` gives **read only**. It never appears in a write rule.
- `bizunit.manager` is no longer used by any rule. Remove it, or leave it unused with a comment. Your choice; say which in the PR.
- Update `fga/model/core.fga.yaml`: a manager can read a direct report's app, cannot write it, and cannot read another team's app in the same business unit.

**Completed (2026-12-22 · `7547f07`):**
- `fga/model/platform.fga`: added `define manager: [user]` on `type user`.
- `fga/model/bizunit.fga`: **removed** unused `define manager: [user]` (noted for Nawaz's B3 review).
- `fga/model/arad_app.fga`: removed `manager from parent_bizunit` from `can_read`, `can_write`, and `can_update_cost`; added `manager from owner` to `can_read` only.
- `fga/model/core.fga.yaml`: replaced `bizunit.manager` tuples with `user.manager` (`F14`) and added direct-report read-only vs same-BU isolation assertions (`fga model test` pending Docker start).

### D-2. Drop "the owner's manager is a sponsor" (done)

Only the sponsor named at Register (or changed through an approved transfer) is a sponsor. The pretend version's rule (`_ensure_local_fga_seeded`, lines 116–119) gave write rights nobody chose. Under D-1 the owner's manager gets **read** through `manager from owner` instead.

**Completed (2026-12-22 · `c4bea57`):** deleted `_ensure_local_fga_seeded` and all 19 calls across 7 files; owner's manager now gets read-only access strictly via `manager from owner`.

### D-3. Cost notifications are yours (done)

The unassigned piece of B4:
- `/v1/cost/notifications` and `/v1/cost/notifications/{id}/read`: a "your own notifications only" filter is enough. Record it in the code as deliberate (no gate 2 check needed).
- "Alert every platform admin" (`api/cost/notifications.py:88`) reads `users.role`. Ask OpenFGA instead: list users who are `admin` of `platform:arad`.

**Completed (2026-12-22 · `ae913b2`):**
- `api/api/cost/controller.py`: documented `/v1/cost/notifications` and `/{id}/read` as deliberate "own notifications only" filters (no Gate 2 check needed).
- `api/api/cost/notifications.py`: `recipients_for()` now queries OpenFGA (`read_tuples(relation=REL_ADMIN, obj=PLATFORM_OBJECT)`) instead of `User.role == Role.platform_admin`.

### D-4. Starting permissions list: approved, with a dry-run check (done — EKS dry-run pending Bhuvan)

The loader's list is approved with these changes from D-1 and D-2:

| Fact | Change |
|---|---|
| F1–F5, F7–F13 | Keep as they are |
| F6 (manager of business unit) | **Drop**: no rule uses it after D-1 |
| **F14 (new)** | For each active user with a manager: `user:<manager>` is `manager` of `user:<person>` |
| **F15 (new, see D-5)** | Each data owner is `viewer` of `platform:arad` |
| Never load | "every data owner sponsors every app"; "the owner's manager is a sponsor" |

Before the list is loaded anywhere shared (EKS), Bhuvan runs `seed_fga.py --dry-run` on the real data and sends me the output to sign off.

**Completed (2026-12-22 · `7547f07`):**
- `scripts/seed_fga.py`: dropped `F6`, added `F14` (`user:<manager> manager user:<person>` for active user + active manager), and added `F15` (`user:<data_owner> viewer platform:arad`).
- `api/tests/scripts/test_seed_fga.py`: verified `F14`/`F15` present, `F6` absent, and zero data-owner `sponsor` tuples (`1 passed`, Ruff clean).
- *Remaining (Bhuvan):* run `seed_fga.py --dry-run` on real EKS data and send output to Nawaz for sign-off before loading.

### D-5. Data owners keep the demo's read-only portfolio view (follows from D-1) (done)

In the demo, data owners see the whole portfolio. In OpenFGA today they get nothing beyond their systems, so Dana would see an empty inventory. Add a `viewer` relation on `platform`, included in `arad_app.can_read` only. Not in `can_read_audit`: data owners don't see the audit log, as now. Leadership stays `reader` (portfolio + audit).

**Completed (2026-12-22 · `7547f07`, `c4bea57`):**
- `fga/model/platform.fga` & `fga/model/arad_app.fga`: added `define viewer: [user]` on `platform`, included in `arad_app.can_read` only (excluded from `can_read_audit`).
- `api/services/auth/fga/constants.py` & `__init__.py`: added and exported `REL_VIEWER = "viewer"`.
- `api/api/inventory/service.py`: `visible_apps()` now grants full non-discovered portfolio visibility to `REL_VIEWER`.
- `fga/model/core.fga.yaml`: added Dana `viewer` assertions (`can_read: true`, `can_write: false`, `can_read_audit: false`).

---

## 2. The five backend issues to fix

All five were hidden by the in-memory version. Test each against the real OpenFGA from compose.

### Issue 1: registering an app fails with 503 (duplicate facts) (done)
- The real OpenFGA rejects a whole write if any fact already exists, or if a delete targets a missing fact. The in-memory version uses a set and never complains.
- `register_app` re-writes facts that already exist from `sync_repos` and the loader: platform→app (F7) and platform→bizunit (F4).
- **Fix:**
  - write with `on_duplicate: ignore` / `on_missing: ignore` (OpenFGA v1.10+; we run v1.15.1; check that our `openfga-sdk` exposes it), or read first and write only what's missing;
  - register writes only owner, sponsor and parent_bizunit, and deletes `discovered_viewer`;
  - same treatment for claim and transfer.

**Completed (2026-12-22 · `5df26ad`):**
- Confirmed `openfga-sdk==0.11.0` supports `ConflictOptions(on_duplicate_writes=IGNORE, on_missing_deletes=IGNORE)`.
- `api/services/auth/fga/client.py`: `write_tuples()` passes `options={"conflict": conflict}` with `IGNORE` for duplicates and missing deletes.
- `api/api/inventory/service.py`: `register_app()` writes only `owner`, `sponsor`, and `parent_bizunit` (+ deletes `discovered_viewer`); stopped re-writing `F7` and `F4`.
- Verified via `test_write_tuples_passes_ignore_conflict_options` in `api/tests/shared/test_fga_client.py`.

### Issue 2: people who arrive or change after the load get no permissions (done)
- `_sync_okta_user` (`bff/controller.py:108-152`) updates `users` but writes no OpenFGA facts. A removed admin keeps admin in OpenFGA.
- **Fix:** at every login (Okta and dev login), after the `users` row is saved, bring this person's facts up to date. **Add** what's missing and **remove** what's no longer true:

  | Fact | Exists when |
  |---|---|
  | `member` of `platform:arad` | user is active |
  | `admin` of `platform:arad` | role is `platform_admin` |
  | `reader` of `platform:arad` | role is `leadership` |
  | `viewer` of `platform:arad` | role is `data_owner` (D-5) |
  | `member` of `bizunit:<unit>` | user has a business unit |
  | `manager` of `user:<person>` | written on the **person's** login, from their Okta manager (B9) (F14) |

- If OpenFGA is down at login, refuse the login (fail closed, as HOV does).
- Off-boarding (people who never log in again) is later, not now.

**Completed (2026-12-22 · `61ca8c7`):**
- `api/services/auth/fga/client.py`: added `InMemoryFGABackend.read()` (supports `bizunit:` prefix), `FGAClient.read_tuples()`, and `FGAClient.sync_user_tuples()`.
- `api/bff/controller.py`: wired `await get_fga_client().sync_user_tuples(...)` into `_handle_callback()` and `dev_login()`, failing closed with `503` (+ `Retry-After: 1` and destroying session/tokens on Okta callback). Updated `_problem()` to accept `headers=`.
- `api/tests/shared/test_fga_client.py`: added `test_sync_user_tuples_adds_updates_and_removes_stale_facts` and `test_dev_login_fails_closed_503_when_openfga_unavailable` (`49 passed`, Ruff clean).

### Issue 3: the database is saved before OpenFGA (done)
- `sync_repos` (commit line 59, write line 70), `register_app` (197 / 200), `transfer_owner` (219 / 222): if the OpenFGA write fails, the database change stays. The app then has no owner fact, and a retry says "already registered".
- **Fix:**
  - for register, claim and transfer, write OpenFGA first, then commit; if the commit fails, delete the facts just written;
  - make `seed_fga.py` runnable as a repair job (scheduled or admin-triggered).
- **Test:** force an OpenFGA failure, check that the database is unchanged and a retry works.

**Completed (2026-12-22 · `5df26ad`):**
- `api/api/inventory/service.py`: `sync_repos()`, `register_app()`, and `transfer_owner()` write OpenFGA **before** `db.commit()`, call `db.rollback()` on OpenFGA failure, and compensate tuples on DB commit failure.
- Verified via `test_register_and_transfer_roll_back_db_when_openfga_fails` in `api/tests/shared/test_fga_client.py`.

### Issue 4: the in-memory version still copies `users.role` on every request (done)
- `_ensure_local_fga_seeded` (`api/inventory/service.py:74-128`) is called from about 10 places in cost and governance. It turns the OpenFGA check back into a role check, makes every data owner a sponsor of every app, and reaches into `client._memory._tuples`.
- **Fix:**
  1. Delete the helper and all its calls.
  2. Keep the in-memory backend only as a test double, and make it **reject duplicates and missing deletes like the real server**.
  3. Tests write their facts through the same builder as the loader (`build_desired_tuples` in `scripts/seed_fga.py`): one source of truth for tests, local and EKS.
  4. Add a small CI test set against the real OpenFGA (the compose service).
  5. Local default is the real OpenFGA via compose; document `ENV=local` without a store as tests-only.

**Completed (2026-12-22 · `c4bea57`):**
- Deleted `_ensure_local_fga_seeded` and all **19 calls across 7 files** (`inventory/service.py`, `inventory/controller.py`, `cost/controller.py`, `governance/controller.py`, `governance/service.py`, `portfolio/controller.py`, `scanning/controller.py`).
- `api/services/auth/fga/client.py`: `InMemoryFGABackend.write()` raises `FGAUnavailableError` on duplicate writes and missing deletes unless `ignore_conflicts=True`; `check()` enforces `D-1` (`manager from owner`) and `D-5` (`viewer from platform`).
- `api/tests/conftest.py`: added `seed_local_fga(db)` using `scripts/seed_fga.py:build_desired_tuples()` and wired it into `app`, `env`, `test_cost.py`, `test_registry.py`, `test_scanning.py`, `test_tiering.py`, and `test_fga_client.py`.
- Added `test_in_memory_fga_rejects_duplicate_and_missing_delete`; `.github/workflows/ci.yml` already runs `fga-model-test` and `fga-seed-smoke` against real OpenFGA.

### Issue 5: your half of B4's leftovers (done)
REWORK B4 done-when: "No role checks left in Python; every protected route has a scope and an FGA check".
- **Add gate 2:**
  - `/v1/inventory/apps/unclaimed`: platform `member`;
  - `/v1/inventory/managers`: platform `member`.
- **Replace role lookups with OpenFGA:**
  - the sponsor-must-be-a-manager check (`inventory/service.py:188`);
  - the managers list (`inventory/controller.py:132`): list users who are `manager` of anyone (F14), or keep `users.role` for the dropdown only, with a comment, if listing is awkward; say which;
  - the admin alert (D-3).
- Delete `require_role` (`services/auth/deps.py:32`) once nothing uses it.
- Okta group → scopes in `bff/service.py` stays: that's gate 1, as in HOV.
- **Not yours:** approvals, decisions, exceptions, portfolio and audit reads (the governance half). Nawaz does those.

**Completed (2026-12-22 · `ae913b2`):**
- `api/api/inventory/controller.py`: added Gate 2 `sync_check(user.email, REL_MEMBER, PLATFORM_OBJECT)` on `GET /v1/inventory/apps/unclaimed` and `GET /v1/inventory/managers`.
- `api/api/inventory/controller.py` & `service.py`: deliberately kept `users.role == Role.manager` directory check with explicit comment (so newly promoted managers with 0 direct reports still appear in the Register dropdown / sponsor validation).
- `api/api/cost/notifications.py`: admin alerts resolved from OpenFGA (`D-3`).
- `api/services/auth/deps.py`: deleted unused `require_role` (+ `Callable`, `Role`). Verified `126 passed`, `ruff check` & `format` clean.

---

## 3. Items you take over from Nawaz

| Item | What | Done when (REWORK) |
|---|---|---|
| **B5** | Run the whole test suite against Postgres (compose's `postgres`) and fix what fails. SQLite stays for fast unit tests | `alembic upgrade head` runs clean on Postgres; tests pass on Postgres. Add a CI job |
| **B10** | MCP server machine login: Okta client-credentials token, `application` principal in OpenFGA (`platform.reader` already allows `application`). Bhuvan's Terraform puts the client secret in AWS Secrets Manager (`arad/dev/okta/clients/mcp-server`) | The MCP server calls the API with a client-credentials token |
| **B6** | Snyk adapter behind the existing `Scanner` interface (Open Source + Code); recorded JSON fixtures in tests; Trivy/Semgrep stay as fallback | A seeded critical Snyk finding blocks the gate |

Nawaz keeps:
- **B3**, reviewing the rule book, including your D-1/D-5 changes;
- **the B4 governance half:**
  - approver facts written when a promotion request is created;
  - decisions through `can_decide`;
  - exceptions;
  - portfolio and audit reads.

**B11** waits on the manager's answer (D7).

Your own items stay: **B7** (Backstage ownership) and **B8** (Cost Explorer).

---

## 4. Order of work

Open a PR into `dev` once steps 1–4 pass on the real OpenFGA. CI only runs on pull requests, so earlier PRs give earlier feedback.

| # | Step | Branch | Owner | Status | Approval / Blocker |
| :-: | :--- | :--- | :--- | :--- | :--- |
| **1** | **Rule book + loader** (`D-1`, `D-2`, `D-4`, `D-5`) | `feat/fga-d1-d5-model` (`7547f07`, pushed) | **Vishal** · **Nawaz** (B3) · **Bhuvan** (EKS dry-run) | `done` | **Nawaz B3 review** (unlocks Bhuvan's `--dry-run` on EKS) |
| **2** | **Issues 1 & 3** (`ConflictOptions` + OpenFGA before DB) | `feat/fga-d1-d5-model` (`5df26ad`, pushed) | **Vishal** | `done` | None |
| **3** | **Issue 4** (remove `_ensure_local_fga_seeded`, strict test double, `seed_local_fga`) | `feat/fga-d1-d5-model` (`c4bea57`, pushed) | **Vishal** | `done` | None |
| **4** | **Issue 2** (login tuple sync + fail closed) | `feat/fga-d1-d5-model` (`61ca8c7`, local) | **Vishal** | `done` | Open PR → `dev` after real OpenFGA check |
| **5** | **Issue 5 & `D-3`** (Gate 2, role lookups → OpenFGA, delete `require_role`) | `feat/fga-d1-d5-model` (`ae913b2`, local) | **Vishal** | `done` | None |
| **6** | **Nawaz follow-ups** (`OPENFGA_API_TOKEN`, `C3` delete `auth_compat.py`, safe `ENV=dev` default, Playwright `/__e2e/*`) | `feat/fga-d1-d5-model` (`1a9b5aa`, local) | **Vishal** · **Bhuvan** (`locals.tf` after `C3`) | `done` | Ping Bhuvan after merge to drop `/api/auth/callback` from Terraform |
| **7** | **B5** (Postgres test run + CI job) | new branch off `dev-vishal` | **Vishal** | `next` | None |
| **8** | **B10** (MCP machine login) | new branch off `dev-vishal` | **Vishal** · **Bhuvan** (Secrets Manager) | `pending` | Live test needs Bhuvan's secret |
| **9** | **B6** (Snyk) → **B7** (Backstage) → **B8** (Cost Explorer) | new branch off `dev-vishal` | **Vishal** | `pending` | **B7:** `BACKSTAGE_TOKEN` · **B8:** `P6` |

## 5. Please confirm
- That you've read the decisions, and any objection to D-1 or D-5. *(Read; no objections — `bizunit.manager` removed cleanly.)*
- Whether the SDK supports `on_duplicate` / `on_missing` (issue 1). *(Yes — `openfga-sdk==0.11.0` supports `ConflictOptions` with `IGNORE`.)*
- Your ETA for step 1 (the rule book). *(Done and pushed on `origin/feat/fga-d1-d5-model` at `7547f07` for B3 review.)*

---

## 6. Prompt & Review Log

> [!note] Pattern
> Following [[Stage 03 - BFF Pod, Redis Session & Okta PKCE]]'s collapsible `> [!quote] Prompt` + `> [!abstract]- Response (Full Details)` pattern, preserving full Turn 1 / Turn 2 analysis, monitor checks, and verification outcomes for every step.

### `Step 1` — Rule Book & Loader (`D-1`, `D-2`, `D-4`, `D-5`) (`done` · `7547f07`)

#### Turn 1 · Analysis & Monitor Preview
> [!quote] Prompt
> Analyse `fga/model/{fga.mod,platform.fga,bizunit.fga,arad_app.fga,core.fga.yaml}`, `api/services/auth/fga/constants.py`, `scripts/seed_fga.py`, and `api/tests/scripts/test_seed_fga.py` against `D-1`, `D-2`, `D-4`, and `D-5` from Nawaz's 21 Dec plan. List exact gaps, state the choice on `bizunit.manager`, outline verification across `fga model test`, `arad-live-monitor`, and OpenFGA Playground, and wait for approval before editing.

> [!abstract]- Response (Full Details)
> **1. Gaps Found:**
> - `fga/model/platform.fga`: missing `define manager: [user]` on `type user` (`D-1`) and `define viewer: [user]` on `type platform` (`D-5`).
> - `fga/model/arad_app.fga`: `manager from parent_bizunit` still granted `can_read`, `can_write`, and `can_update_cost`; missing `manager from owner` and `viewer from platform` on `can_read`.
> - `fga/model/bizunit.fga`: unused `define manager: [user]`. Chose to **remove** it cleanly (noted for Nawaz's `B3` review).
> - `api/services/auth/fga/constants.py`: missing `REL_VIEWER = "viewer"`.
> - `scripts/seed_fga.py`: still emitted `F6` (`bizunit.manager`) and lacked `F14` (`user.manager`) and `F15` (`data_owner` → `platform.viewer`).
> - `fga/model/core.fga.yaml` & `api/tests/scripts/test_seed_fga.py`: still tested `bizunit.manager` instead of direct-report read-only access, same-BU isolation, and data-owner `viewer` (no audit).
>
> **2. How to Verify in `arad-live-monitor` (`http://127.0.0.1:5175`) & Playground:**
> - `Home` → `Review Verify` (`openfga_runtime.mode`) and `Live Preview` → `OpenFGA Gate 2` (`lp-fga`); OpenFGA Playground at `http://localhost:3000/playground`.

#### Turn 2 · Implementation, Verification & Commit (`7547f07`)
> [!quote] Prompt
> Re-apply and commit the approved `D-1`, `D-2`, `D-4`, and `D-5` changes on `feat/fga-d1-d5-model` without touching `dev-vishal`. Verify with `test_seed_fga.py` and Ruff (plus `fga model test` when Docker is running).

> [!abstract]- Response (Full Details)
> **Changes Applied (`7547f07`, pushed to `origin/feat/fga-d1-d5-model`):**
> 1. `fga/model/platform.fga`: added `define manager: [user]` on `type user` and `define viewer: [user]` on `type platform`.
> 2. `fga/model/bizunit.fga`: removed unused `define manager: [user]`.
> 3. `fga/model/arad_app.fga`: removed `manager from parent_bizunit` from `can_read`, `can_write`, `can_update_cost`; added `manager from owner` and `viewer from platform` to `can_read` only (excluded from `can_read_audit`).
> 4. `api/services/auth/fga/constants.py`: added `REL_VIEWER = "viewer"`.
> 5. `scripts/seed_fga.py`: dropped `F6`, added `F14` (`user:<manager> manager user:<person>` for active user + active manager) and `F15` (`user:<data_owner> viewer platform:arad`).
> 6. `fga/model/core.fga.yaml` & `api/tests/scripts/test_seed_fga.py`: updated for direct-report read-only, same-BU isolation, and data-owner `viewer`.
>
> **Gates:**
> - `uv run pytest tests/scripts/test_seed_fga.py -v` → **`1 passed`**
> - `uv run ruff check .` → **`All checks passed!`** (and `ruff format tests/scripts/test_seed_fga.py` applied before amending commit `7547f07`).
> - *Pending:* `fga model test` once Docker Desktop is started.

---

### `Step 2` — Idempotent Writes & OpenFGA-Before-DB (`Issues 1 & 3`) (`done` · `5df26ad`)

#### Turn 1 · Analysis & Monitor Preview
> [!quote] Prompt
> Perform a read-only audit of `api/services/auth/fga/client.py` (`write_tuples`) and `api/api/inventory/service.py` (`sync_repos`, `register_app`, `transfer_owner`) for Issues 1 and 3: duplicate/missing tuple `503` failures on real OpenFGA v1.15.1 and DB-before-OpenFGA commit ordering. Specify how to verify in `arad-live-monitor` and wait for approval before editing.

> [!abstract]- Response (Full Details)
> **1. Code Findings:**
> - `FGAClient.write_tuples()` lacked `on_duplicate` / `on_missing` conflict options, so real OpenFGA rejected the entire write on duplicate writes or missing deletes.
> - `register_app()` re-wrote existing `F7` (`platform→app`) and `F4` (`platform→bizunit`) tuples.
> - `db.commit()` ran **before** `sync_write_tuples()` in `sync_repos`, `register_app`, and `transfer_owner`, leaving orphan DB state when OpenFGA failed.
>
> **2. How to Verify in `arad-live-monitor`:**
> - `Live Preview` (`lp-fga → lp-inv → lp-db`), `#boxTerm` showing `POST /v1/inventory/apps/<id>/register -> 200`, and `Database & Redis` → `DB: applications` staying `discovered` on forced `503`.

#### Turn 2 · Implementation, Verification & Commit (`5df26ad`)
> [!quote] Prompt
> Implement the approved Issues 1 and 3 fixes on `feat/fga-d1-d5-model`: configure `ConflictOptions` (`IGNORE`), restrict `register_app()` writes to `owner`/`sponsor`/`parent_bizunit` (+ delete `discovered_viewer`), move OpenFGA writes ahead of `db.commit()` with rollback/compensation, add unit + failure-injection tests, and run pytest and Ruff.

> [!abstract]- Response (Full Details)
> **Changes Applied (`5df26ad`, pushed to `origin/feat/fga-d1-d5-model`):**
> 1. `api/services/auth/fga/client.py`: passed `ConflictOptions(on_duplicate_writes=IGNORE, on_missing_deletes=IGNORE)` via `options={"conflict": conflict}` (verified supported in `openfga-sdk==0.11.0`).
> 2. `api/api/inventory/service.py`: `register_app()` writes only `owner`, `sponsor`, and `parent_bizunit` (+ deletes `discovered_viewer`). `sync_repos`, `register_app`, and `transfer_owner` write OpenFGA **before** `db.commit()`, call `db.rollback()` on OpenFGA failure, and compensate tuples on DB commit failure.
> 3. `api/tests/shared/test_fga_client.py`: added `test_write_tuples_passes_ignore_conflict_options` and `test_register_and_transfer_roll_back_db_when_openfga_fails`.
>
> **Gates:** `uv run pytest tests/shared/test_fga_client.py tests/scripts/test_seed_fga.py tests/test_registry.py -v` → **`43 passed in 3.02s`**; `uv run ruff check .` → **`All checks passed!`**; `uv run ruff format --check .` → **`110 files already formatted`**.

---

### `Step 3` — Remove `_ensure_local_fga_seeded` & Strict Test Double (`Issue 4`) (`done` · `c4bea57`)

#### Turn 1 · Analysis & Monitor Preview
> [!quote] Prompt
> Perform a read-only audit for Issue 4: locate `_ensure_local_fga_seeded` and every caller across `api/`, inspect `InMemoryFGABackend` conflict handling, check how tests seed tuples via `build_desired_tuples`, and review `.github/workflows/ci.yml` for real-OpenFGA CI coverage. Include `arad-live-monitor` verification steps and wait for approval before editing.

> [!abstract]- Response (Full Details)
> **1. Code Findings:**
> - `_ensure_local_fga_seeded` (`api/api/inventory/service.py:84`) was called in **19 places across 7 files**: `inventory/service.py` (143, 179), `inventory/controller.py` (89, 147), `cost/controller.py` (86, 228), `governance/controller.py` (146, 274, 340, 375, 428), `governance/service.py` (108, 145, 252), `portfolio/controller.py` (145, 170, 205), and `scanning/controller.py` (152, 177).
> - `InMemoryFGABackend.write()` used `set.add()` / `set.discard()`, silently ignoring duplicates/missing deletes, and still evaluated `manager from parent_bizunit`.
> - `.github/workflows/ci.yml` already runs `fga-model-test` (`openfga/cli:v0.9.0 model test`) and `fga-seed-smoke` (starts OpenFGA + `fga_bootstrap.sh` + `seed_fga.py` twice + 4 query checks).
>
> **2. How to Verify in `arad-live-monitor`:**
> - `Home` → `Review Verify` (`openfga_runtime.mode` reports real OpenFGA SDK); `Live Preview` → `lp-fga` & `lp-inv` confirming only loaded tuples grant visibility.

#### Turn 2 · Implementation, Verification & Commit (`c4bea57`)
> [!quote] Prompt
> Implement the approved Issue 4 changes on `feat/fga-d1-d5-model`: delete `_ensure_local_fga_seeded` and all 19 calls, enforce strict duplicate-write and missing-delete errors in `InMemoryFGABackend` by default, align `check()` with `D-1`/`D-5`, add `seed_local_fga(db)` using `build_desired_tuples()`, update test fixtures, verify with pytest and Ruff, and commit separately.

> [!abstract]- Response (Full Details)
> **Changes Applied (`c4bea57`, pushed to `origin/feat/fga-d1-d5-model`):**
> 1. Deleted `_ensure_local_fga_seeded` and all 19 calls across 7 files; exported `REL_VIEWER` in `services/auth/fga/__init__.py` and checked it in `visible_apps()`.
> 2. `api/services/auth/fga/client.py`: `InMemoryFGABackend.write()` raises `FGAUnavailableError` on duplicate writes and missing deletes unless `ignore_conflicts=True`; `check()` evaluates `manager from owner` (`D-1`) and `viewer from platform` (`D-5`).
> 3. `api/tests/conftest.py`: added `seed_local_fga(db)` calling `scripts/seed_fga.py:build_desired_tuples()`; wired into `app`, `env`, `test_cost.py`, `test_registry.py`, `test_scanning.py`, `test_tiering.py`, and `test_fga_client.py` (fixed raw DB mutations in `test_inventory_is_role_filtered` and `test_scan_on_registration`).
> 4. Added `test_in_memory_fga_rejects_duplicate_and_missing_delete`.
>
> **Gates:** affected suites pass (`test_cost.py`, `test_registry.py`, `test_scanning.py`, `test_tiering.py`, `test_fga_client.py`); `uv run ruff check .` → **`All checks passed!`**; `uv run ruff format --check .` → **`110 files already formatted`**.

---

### `Step 4` — Login Tuple Sync & Fail Closed (`Issue 2`) (`done` · `61ca8c7`)

#### Turn 1 · Analysis & Monitor Preview
> [!quote] Prompt
> Perform a read-only audit for Step 4 (`Issue 2`: login tuple sync on Okta and dev login, fail closed) on `feat/fga-d1-d5-model`: inspect `_sync_okta_user()`, `_handle_callback()`, and `dev_login()` in `api/bff/controller.py` and `FGAClient` in `api/services/auth/fga/client.py`, list the exact facts matrix and planned Turn 2 changes, include `arad-live-monitor` verification steps, and wait for approval before editing.

> [!abstract]- Response (Full Details)
> **1. Code Findings:**
> - `_sync_okta_user()` & `_handle_callback()` (`api/bff/controller.py:108-320`) updated `users` and wrote the `login` audit row, **but wrote zero OpenFGA tuples**. Demoted admins kept `admin` on `platform:arad`.
> - `dev_login()` (`api/bff/controller.py:440-499`) minted a signed dev JWT **without syncing OpenFGA tuples**.
> - `FGAClient` (`api/services/auth/fga/client.py`) had no `read_tuples()` helper to discover stale tuples to delete on role, BU, or manager changes.
>
> **2. Login Matrix (`D-1`–`D-5`):**
> - `member` on `platform:arad` (`user.active`), `admin` (`platform_admin`), `reader` (`leadership`), `viewer` (`data_owner`, `D-5`), `member` on `bizunit:<unit>` (+ `F4`), `manager` on `user:<person>` (`F14`, `D-1`).
>
> **3. How to Verify in `arad-live-monitor`:**
> - `Live Preview` → `Okta OIDC` (`lp-okta`) & `OpenFGA Gate 2` (`lp-fga`): verify `/auth/dev-login` or `/auth/callback` updates tuples; stop `openfga` to confirm fail-closed `503` and no new Redis session.

#### Turn 2 · Implementation, Verification & Commit (`61ca8c7`)
> [!quote] Prompt
> Implement the approved Step 4 (`Issue 2`) changes on `feat/fga-d1-d5-model`: add `read_tuples()` and `sync_user_tuples()` in `api/services/auth/fga/client.py`, wire login tuple sync into both `_handle_callback()` and `dev_login()` failing closed with `503` on `FGAUnavailableError`, add unit tests for add/demote/swap and fail-closed `503`, run pytest and Ruff, and commit separately.

> [!abstract]- Response (Full Details)
> **Changes Applied (`61ca8c7`, local on `feat/fga-d1-d5-model`):**
> 1. `api/services/auth/fga/client.py`: added `InMemoryFGABackend.read()` (with `bizunit:` prefix support), `FGAClient.read_tuples()`, and `FGAClient.sync_user_tuples()`.
> 2. `api/bff/controller.py`: wired `await get_fga_client().sync_user_tuples(...)` into both `_handle_callback()` and `dev_login()`, failing closed with `503` (+ `Retry-After: 1` and destroying pre-login session/tokens on Okta callback). Updated `_problem()` to accept `headers=`.
> 3. `api/tests/shared/test_fga_client.py`: added `test_sync_user_tuples_adds_updates_and_removes_stale_facts` and `test_dev_login_fails_closed_503_when_openfga_unavailable`.
>
> **Gates:** `uv run pytest tests/bff/ tests/shared/test_fga_client.py -v` → **`49 passed, 1 warning in 5.90s`**; `uv run ruff check .` → **`All checks passed!`**; `uv run ruff format --check .` → **`110 files already formatted`**.

---

### `Step 5` — Remaining Gate 2 & Role Lookups (`Issue 5` & `D-3`) (`done` · `ae913b2`)

#### Turn 1 · Analysis & Monitor Preview
> [!quote] Prompt
> Perform a read-only audit for Step 5 (`Issue 5` & `D-3`): missing Gate 2 checks on `/v1/inventory/apps/unclaimed` and `/v1/inventory/managers`, remaining Python role lookups (`inventory/service.py`, `inventory/controller.py`, `cost/notifications.py`), unused `require_role` in `services/auth/deps.py`, and `arad-live-monitor` verification plan. Wait for approval before editing.

> [!abstract]- Response (Full Details)
> **1. Code Findings:**
> - `GET /v1/inventory/apps/unclaimed` & `GET /v1/inventory/managers` (`api/api/inventory/controller.py:54,132`) lacked `sync_check(user.email, REL_MEMBER, PLATFORM_OBJECT)`.
> - `register_app()` (`api/api/inventory/service.py`) checked `sponsor.role != Role.manager` and `list_managers()` (`inventory/controller.py:132`) filtered `User.role == Role.manager`.
> - `recipients_for()` (`api/api/cost/notifications.py:88`) queried `User.role == Role.platform_admin` instead of OpenFGA.
> - `require_role` (`api/services/auth/deps.py:32`) had zero callers across `api/`.
>
> **2. How to Verify in `arad-live-monitor`:**
> - `Live Preview` → `OpenFGA Gate 2` (`lp-fga`), `Inventory` (`lp-inv`), and `Cost` (`lp-cost`).

#### Turn 2 · Implementation, Verification & Commit (`ae913b2`)
> [!quote] Prompt
> Implement all remaining non-blocked items: execute Step 5 (`Issue 5` & `D-3`) on `feat/fga-d1-d5-model`, verify with pytest and Ruff, and commit separately.

> [!abstract]- Response (Full Details)
> **Changes Applied (`ae913b2`, local on `feat/fga-d1-d5-model`):**
> 1. `api/api/inventory/controller.py`: added Gate 2 `REL_MEMBER` check on `/v1/inventory/apps/unclaimed` and `/v1/inventory/managers`; kept `users.role == Role.manager` directory query with explicit comment (new managers with 0 direct reports have no `F14` tuple).
> 2. `api/api/inventory/service.py`: documented `sponsor.role != Role.manager` directory check.
> 3. `api/api/cost/controller.py`: documented `/notifications` and `/{id}/read` as deliberate self-only filters (`D-3`).
> 4. `api/api/cost/notifications.py`: resolved `platform_admin` recipients from OpenFGA via `_run_sync(get_fga_client().read_tuples(relation=REL_ADMIN, obj=PLATFORM_OBJECT))`.
> 5. `api/services/auth/deps.py`: deleted unused `require_role` (+ `Callable`, `Role`).
>
> **Gates:** `uv run pytest tests/test_cost.py tests/test_registry.py tests/shared/test_fga_client.py -q` → **`126 passed, 1 warning in 8.83s`**; `uv run ruff check .` → **`All checks passed!`**; `uv run ruff format --check .` → **`110 files already formatted`**.

---

### `Item #6` — Nawaz Follow-Ups (`OPENFGA_API_TOKEN`, `C3`, Safe `ENV`, `/__e2e/*`) (`done` · `1a9b5aa`)

#### Turn 1 · Analysis & Monitor Preview
> [!quote] Prompt
> Perform a read-only audit of Nawaz's 4 follow-up items (`OPENFGA_API_TOKEN`, `C3` delete `auth_compat.py`, safe `ENV` default, and Playwright `/__e2e/*` exemption) on `feat/fga-d1-d5-model`, include `arad-live-monitor` verification, and wait for approval before editing.

> [!abstract]- Response (Full Details)
> **1. Code Findings:**
> - `CommonSettings` (`core/settings.py:29-33`) lacked `OPENFGA_API_TOKEN`; `FGAClient.startup()` (`client.py:204-216`) built `ClientConfiguration` without `credentials`.
> - Legacy `api/api/control_plane/auth_compat.py` was still mounted in `app.py` & `core/app_registry.py`; `fga_auth_middleware.py:46` still skipped `/api/auth/`; `settings.py:84` defaulted `oidc_redirect_uri` to `/api/auth/callback`.
> - `settings.py:75` defaulted `env: str = "local"` (enabling `DISABLE_AUTH`, `AUTH_MODE=dev`, and in-memory OpenFGA shortcuts).
> - `tests/e2e_server.py` mounted `/__e2e/*` on `app` behind `FGAAuthMiddleware`, causing `401` on `/__e2e/reset`.

#### Turn 2 · Implementation, Verification & Commit (`1a9b5aa`)
> [!quote] Prompt
> Implement all 4 approved follow-up items on `feat/fga-d1-d5-model`, update affected tests and OpenAPI snapshot, verify with pytest and Ruff, and commit separately.

> [!abstract]- Response (Full Details)
> **Changes Applied (`1a9b5aa`, local on `feat/fga-d1-d5-model`):**
> 1. `api/core/settings.py`: added `OPENFGA_API_TOKEN: str = Field(default="")`, changed default `env: str = "dev"`, changed default `oidc_redirect_uri` to `http://localhost:8000/auth/callback`.
> 2. `api/services/auth/fga/client.py`: passed `Credentials(method="api_token", ...)` when `OPENFGA_API_TOKEN` is non-empty.
> 3. Deleted `api/api/control_plane/auth_compat.py`; removed `auth_router` from `app.py` and `core/app_registry.py`; removed `/api/auth/` skip in `services/auth/fga_auth_middleware.py`.
> 4. `api/tests/e2e_server.py`: added E2E-only ASGI dispatcher `_dispatch_e2e_or_api` exempting `/__e2e/*` strictly inside `tests/e2e_server.py`, and called `seed_local_fga(db)` in `build_world()`.
> 5. Updated `tests/test_core.py`, `tests/shared/test_scope_validator.py` (explicit `env="local"`), `tests/test_contract.py` (removed deleted `/api/auth/*` from `PUBLIC`), and regenerated `tests/openapi.snapshot.json`.
>
> **Gates:** `uv run pytest tests/test_core.py tests/test_contract.py tests/shared/ tests/bff/ -q` → **`103 passed, 1 skipped, 1 warning in 7.07s`**; `ruff check` & `format` clean.
> **Follow-up:** notify **Bhuvan** after merge to remove `http://localhost:8000/api/auth/callback` from `infra/terraform/okta/locals.tf`.
