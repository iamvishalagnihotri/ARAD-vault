# Vishal: decisions and work plan (21 Dec 2026)

From: Nawaz. Branch: `dev-vishal` at `a1136b7` (Bhuvan's `feat/p2-openfga` merged, so the real OpenFGA now runs in compose).

This note records four decisions on OpenFGA permissions, the backend items you are taking over from me, and the order to work in. The rule-book (`fga/model/`) and loader (`scripts/seed_fga.py`) changes below are yours to make; I review them as part of B3.

---

## 1. Decisions

### D-1. Managers keep the demo's behaviour: see their team's apps, change only their own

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

### D-2. Drop "the owner's manager is a sponsor"

Only the sponsor named at Register (or changed through an approved transfer) is a sponsor. The pretend version's rule (`_ensure_local_fga_seeded`, lines 116–119) gave write rights nobody chose. Under D-1 the owner's manager gets **read** through `manager from owner` instead.

### D-3. Cost notifications are yours

The unassigned piece of B4:
- `/v1/cost/notifications` and `/v1/cost/notifications/{id}/read`: a "your own notifications only" filter is enough. Record it in the code as deliberate (no gate 2 check needed).
- "Alert every platform admin" (`api/cost/notifications.py:88`) reads `users.role`. Ask OpenFGA instead: list users who are `admin` of `platform:arad`.

### D-4. Starting permissions list: approved, with a dry-run check

The loader's list is approved with these changes from D-1 and D-2:

| Fact | Change |
|---|---|
| F1–F5, F7–F13 | Keep as they are |
| F6 (manager of business unit) | **Drop**: no rule uses it after D-1 |
| **F14 (new)** | For each active user with a manager: `user:<manager>` is `manager` of `user:<person>` |
| **F15 (new, see D-5)** | Each data owner is `viewer` of `platform:arad` |
| Never load | "every data owner sponsors every app"; "the owner's manager is a sponsor" |

Before the list is loaded anywhere shared (EKS), Bhuvan runs `seed_fga.py --dry-run` on the real data and sends me the output to sign off.

### D-5. Data owners keep the demo's read-only portfolio view (follows from D-1)

In the demo, data owners see the whole portfolio. In OpenFGA today they get nothing beyond their systems, so Dana would see an empty inventory. Add a `viewer` relation on `platform`, included in `arad_app.can_read` only. Not in `can_read_audit`: data owners don't see the audit log, as now. Leadership stays `reader` (portfolio + audit).

---

## 2. The five backend issues to fix

All five were hidden by the in-memory version. Test each against the real OpenFGA from compose.

### Issue 1: registering an app fails with 503 (duplicate facts)
- The real OpenFGA rejects a whole write if any fact already exists, or if a delete targets a missing fact. The in-memory version uses a set and never complains.
- `register_app` re-writes facts that already exist from `sync_repos` and the loader: platform→app (F7) and platform→bizunit (F4).
- **Fix:**
  - write with `on_duplicate: ignore` / `on_missing: ignore` (OpenFGA v1.10+; we run v1.15.1; check that our `openfga-sdk` exposes it), or read first and write only what's missing;
  - register writes only owner, sponsor and parent_bizunit, and deletes `discovered_viewer`;
  - same treatment for claim and transfer.

### Issue 2: people who arrive or change after the load get no permissions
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

### Issue 3: the database is saved before OpenFGA
- `sync_repos` (commit line 59, write line 70), `register_app` (197 / 200), `transfer_owner` (219 / 222): if the OpenFGA write fails, the database change stays. The app then has no owner fact, and a retry says "already registered".
- **Fix:**
  - for register, claim and transfer, write OpenFGA first, then commit; if the commit fails, delete the facts just written;
  - make `seed_fga.py` runnable as a repair job (scheduled or admin-triggered).
- **Test:** force an OpenFGA failure, check that the database is unchanged and a retry works.

### Issue 4: the in-memory version still copies `users.role` on every request
- `_ensure_local_fga_seeded` (`api/inventory/service.py:74-128`) is called from about 10 places in cost and governance. It turns the OpenFGA check back into a role check, makes every data owner a sponsor of every app, and reaches into `client._memory._tuples`.
- **Fix:**
  1. Delete the helper and all its calls.
  2. Keep the in-memory backend only as a test double, and make it **reject duplicates and missing deletes like the real server**.
  3. Tests write their facts through the same builder as the loader (`build_desired_tuples` in `scripts/seed_fga.py`): one source of truth for tests, local and EKS.
  4. Add a small CI test set against the real OpenFGA (the compose service).
  5. Local default is the real OpenFGA via compose; document `ENV=local` without a store as tests-only.

### Issue 5: your half of B4's leftovers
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

1. **Rule book + loader** for D-1, D-2, D-4 and D-5, with model tests (`fga model test`). Small; send it to me for B3 review first, because everything else builds on it.
2. **Issues 1 and 3** (writes that never trip, OpenFGA before the database).
3. **Issue 4** (remove the copying helper; tests use the shared builder; real-OpenFGA CI set).
4. **Issue 2** (login sync, including F14 and the role facts).
5. **Issue 5** and **D-3** (gate 2 on the remaining routes, role lookups → OpenFGA).
6. **B5** (Postgres test run + CI job).
7. **B10** (MCP machine login).
8. **B6**, **B7**, **B8**.

Open a PR into `dev` once steps 1–4 pass on the real OpenFGA. CI only runs on pull requests, so earlier PRs give earlier feedback.

## 5. Please confirm
- That you've read the decisions, and any objection to D-1 or D-5.
- Whether the SDK supports `on_duplicate` / `on_missing` (issue 1).
- Your ETA for step 1 (the rule book).
