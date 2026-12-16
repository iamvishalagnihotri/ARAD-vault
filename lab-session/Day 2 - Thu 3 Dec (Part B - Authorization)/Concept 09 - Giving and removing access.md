---
title: Concept 09 - Giving and removing access
concept_number: 9
part: B
day: Day 2 - Thu 3 Dec
status: passed
arad_tasks:
  - B4
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 09 — Giving and removing access

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part B (Day 2 - Thu 3 Dec)**
> **Previous:** [[Concept 08 - The two-gate model]] · **Next:** [[Concept 10 - Controller, service, data]]
>
> **By the end of Concept 9, you can:**
> 1. Trace how **grant**, **batch grant**, and **revoke** write/delete OpenFGA tuples (enforcing a single effective role per user per account).
> 2. Explain how **ADR-038** provisions/removes the coarse **Okta Nexus portal group** (`ensure_member` fail-closed on grant; `remove_member` best-effort on offboard; untouched on single-account revoke).
> 3. Explain **offboarding (`ADR-007` + `offboard_user`)**: what is cleaned up in OpenFGA, Okta, and app data (`recipients[]`, `user_preference`), and what is **deliberately preserved** (`audit.actor` tuples).
> 4. Identify where every grant, revoke, and offboard is **audited** (`emit_audit_event`).

---

## Step 1 — Plain-English Explanation & Visual Map

In Concept 7–8 we saw how API pods read OpenFGA tuples. **Concept 9** shows how those tuples are **created and removed** through `api/usermanagement/` (mounted under `APP_TYPE=lifecycle`):

1. **Identity Boundary (`identity.py`):** The HTTP API accepts short i-numbers (`I1000801`), while OpenFGA and Okta use canonical lowercase-domain emails (`I1000801@verisk.com`). `to_principal` converts at the boundary.
2. **Granting Access (`_grant_account_access`, ADR-038):**
   - **Step A (Coarse Okta Login Gate, fail-closed):** Calls `OktaGroupClient.ensure_member(principal)` to add the user to the Nexus portal Okta group (`PUT /api/v1/groups/{id}/users/{okta_uid}`). If Okta fails, the user is marked `failed` and **no FGA tuple is written** — preventing a confusing *"granted in FGA, locked out of Okta"* state.
   - **Step B (OpenFGA Tuple Write + Single-Role Promotion):**
     - Granting `member` writes `(user:<principal>, account_member, account:<id>)` (unless already `account_admin` → returns `already_admin` without downgrading!).
     - Granting `admin` writes `(user:<principal>, account_admin, account:<id>)`, and if they were previously a `member`, **deletes** their old `account_member` tuple (`promoted`).
     - Both invalidate FGA caches immediately.
3. **Revoking One Account (`DELETE /accounts/{id}/users/{user_id}`):** Deletes only that FGA tuple (`revoke_account_member` or `revoke_account_admin`). It does **not** touch the Okta portal group, because the user may still belong to other AWS accounts.
4. **Full Offboarding (`POST /users/{user_id}:offboard`, ADR-007 + ADR-038):**
   - **FGA first (must succeed, else `503`):** `fga.offboard_user` deletes all `account_admin`, `account_member`, `bugi` (`assigned_owner`/`assigned_editor`), and `platform:root` (`admin`/`infra_admin`/`reader`) tuples.
   - **Okta second (best-effort):** `OktaGroupClient.remove_member` removes them from the Nexus portal group.
   - **Background event (`user.offboarded`, ADR-007):** Downstream cleanup scrubs `routine`/`subscription` tuples, DynamoDB `recipients[]` arrays, and `user_preference` rows — while **explicitly preserving `audit.actor` tuples** so historical audit records stay intact!
5. **Audit Trail:** Every mutation calls `emit_audit_event` (`hov.lifecycle.access.granted`, `hov.lifecycle.access.revoked`, `hov.lifecycle.user.offboarded`) → EventBridge → SQS → DynamoDB.

```mermaid
sequenceDiagram
    autonumber
    participant Admin as Platform / Account Admin
    participant LC as Lifecycle API (usermanagement/controller.py)
    participant Okta as OktaGroupClient (DPoP + Private-Key JWT)
    participant FGA as OpenFGA + Cache
    participant Audit as Audit Pipeline (EventBridge -> SQS -> DynamoDB)

    Admin->>LC: POST /v1/lifecycle/accounts/{acct}/users {role, users:[I1000801]}
    Note over LC: Gate 1: require_scope(["lifecycle:write"])<br/>Role check: _can_admin_account (admin role = platform admin only)
    LC->>LC: to_principal("I1000801") -> "I1000801@verisk.com"
    LC->>Okta: ensure_member(principal) [PUT group member — FAIL-CLOSED]
    alt Okta fails
        Okta-->>LC: OktaGroupError -> record failed, skip FGA write!
    else Okta 204 OK
        LC->>FGA: Write account_member or account_admin (+ delete old member if promoted)
        LC->>FGA: Invalidate user & audience caches
        LC->>Audit: emit_audit_event("hov.lifecycle.access.granted")
        LC-->>Admin: 200 / 207 BulkAccessGrantResponse
    end
```

> [!abstract] 1-Line Jargon Glossary
> - **`to_principal` / `to_inumber` (`identity.py`):** Boundary functions converting `I1000801` (API wire) ↔ `I1000801@verisk.com` (OpenFGA & Okta principal).
> - **Single Effective Role:** A user holds at most one direct tuple on an account (`account_member` OR `account_admin`); promoting deletes the old `account_member` tuple, and granting `member` to an `admin` refuses to downgrade (`already_admin`).
> - **`OktaGroupClient` (ADR-038):** Async OAuth2 client using private-key JWT + DPoP (RFC 9449) to manage `PUT`/`DELETE` membership on `OKTA_NEXUS_GROUP_ID`.
> - **`user.offboarded` (ADR-007):** EventBridge event triggering cleanup of FGA tuples, DynamoDB `recipients[]`, and `user_preference` rows while preserving `audit.actor`.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Grant, Batch Grant & Revoke (`src/backend/api/usermanagement/controller.py`)
- **`WRITE_SCOPES = ["lifecycle:write"]` (`:53`):** Gate 1 on `grant_account_access` (`:761`), `revoke_account_access` (`:829`), `batch_grant_access` (`:916`), and `offboard_user` (`:1376`).
- **`_can_admin_account` (`:72-82`):** Allows `is_platform_admin` or `account_id in admin_account_ids`. Granting/revoking `"admin"` requires `is_platform_admin` (`:779-780`, `:859-860`, `:927-928`).
- **`_grant_account_access` (`:85-144`):**
  - `to_principal(uid)` (`:103`).
  - `await service.get_okta_group_client().ensure_member(principal)` (`:113-117`) — fail-closed before FGA write!
  - `role == "admin"` (`:120-131`): calls `fga.assign_account_admin(principal, account_id)`, and if `was_member`, calls `fga.revoke_account_member(...)` (`promoted`).
  - `role == "member"` (`:132-140`): rejects if already admin (`already_admin`), skips if already member (`already_exists`), else calls `fga.assign_account_member(principal, account_id)`.
- **`_emit_grant_audit_event` (`:180-210`) & `_emit_revoke_audit_event` (`:213-235`):** Emit `hov.lifecycle.access.granted` (`:790`) and `hov.lifecycle.access.revoked` (`:886`) whenever at least one outcome succeeded or already existed.
- **`revoke_account_access` (`:839-899`):** Direct FGA tuple delete (`fga.revoke_account_member` / `fga.revoke_account_admin`); leaves Okta group untouched.

### 2.2 `OktaGroupClient` & Identity Boundary (`service.py` & `identity.py`)
- **`identity.py:24-56`:** `to_principal("i1000801")` → `"I1000801@verisk.com"`.
- **`service.py:159-430` (`OktaGroupClient`):** Authenticates to Okta Management API using private-key JWT + ephemeral RSA-3072 **DPoP** proof (`_dpop_request`, `:339-378`, falling back cleanly to `Bearer` if Okta issues an unbound token). `ensure_member` (`:393-414`) resolves user ID (`GET /api/v1/users/{principal}`) and `PUT`s `/api/v1/groups/{group_id}/users/{user_id}` (`204` idempotent). `remove_member` (`:416-430+`) `DELETE`s it (and treats `404` as a no-op success).

### 2.3 Offboarding (`controller.py:1385-1450`, `fga/client.py:1239-1321`, `ADR-007`)
- **`offboard_user` (`controller.py:1385-1450`):**
  - Platform-admin only (`:1398-1399`).
  - `await fga.offboard_user(principal)` (`:1403`) — discovers `account_member`, `account_admin`, `bugi` (`assigned_owner`/`assigned_editor`), and `platform:root` (`admin`/`infra_admin`/`reader`) in parallel, deletes `pure_member_accounts` + `admin_objects` + platform tuples in a batch, and invalidates user + audience caches (`fga/client.py:1255-1311`).
  - `await service.get_okta_group_client().remove_member(principal)` (`:1413-1416`) — best-effort (logs on error, never blocks response).
  - Emits `hov.lifecycle.user.offboarded` audit (`:1420-1427`) AND dispatches background `user.offboarded` event (`:1431-1443`).
- **`ADR-007` (`docs/decisions/adrs/007-user-offboarding-event.md:51-65`):** Cleanup choreography covers FGA account/assignee tuples + DynamoDB `recipients[]` + `user_preference` rows, while **explicitly NOT scrubbing `audit.actor` tuples** or deleting shared `bugi`/`routine`/`subscription` resources.

---

## Step 3 — Hands-On Exercise, Trace & Test Results

### 3.1 Trace of One "Grant Account Access" Call (`POST /v1/lifecycle/accounts/123456789012/users` with `role="member"`, `users=["I1000801"]`)
1. **Route + Gate 1:** `grant_account_access` (`controller.py:753`) requires `lifecycle:write` (`:761`) and checks `_can_admin_account` (`:777-783`).
2. **Principal Conversion:** `to_principal("I1000801")` → `"I1000801@verisk.com"` (`controller.py:103`).
3. **Okta Group Change (ADR-038):** `OktaGroupClient.ensure_member("I1000801@verisk.com")` (`:113`) calls:
   - `GET /api/v1/users/I1000801@verisk.com` → Okta user ID
   - `PUT /api/v1/groups/{OKTA_NEXUS_GROUP_ID}/users/{okta_user_id}` (adds user to `HOV-*-Nexus-Portal` / `HOV-Nexus` if not already in it).
4. **OpenFGA Tuple Write:** If `role="member"` (and not already admin/member), `fga.assign_account_member` writes:
   - `(user:I1000801@verisk.com, account_member, account:123456789012)` (`fga/client.py:964-966`) and invalidates Redis cache (`_invalidate_user`, `_invalidate_audiences`).
   - *(If `role="admin"` and user was already `member`, writes `(user:I1000801@verisk.com, account_admin, account:123456789012)` AND deletes `(user:I1000801@verisk.com, account_member, account:123456789012)`.)*
5. **Audit + Web Notification:** Emits `hov.lifecycle.access.granted` (`controller.py:788-795`) and sends fail-soft web notification (`:796-801`).

### 3.2 Test Run Output
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/usermgmt -q
```
- **Observed Result:** Command exited with code `0` (`100%` passed, 0 failures; 1 skipped opt-in snapshot test in `test_list_wire_snapshot.py:346`). Covers `tests/usermgmt/test_okta_group_client.py` (private-key JWT, DPoP nonce round-trips, `Bearer` fallback, `ensure_member`/`remove_member`).

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Two Smart Reliability Patterns in Concept 9
> 1. **Fail-closed on Grant vs Best-effort on Offboard (`ADR-038`):**
>    - On **grant**, Okta runs *before* OpenFGA and aborts that user if Okta fails (having FGA access without being able to log in is a silent broken state).
>    - On **offboard**, OpenFGA runs *first* and **must** succeed (`503` otherwise); Okta runs *second* as best-effort (even if Okta removal fails temporarily, zero FGA tuples means zero API access!).
> 2. **Why `offboard_user` subtracts `admin_objects` from `member_objects` (`fga/client.py:1285-1289`):**
>    Because `account_member = [user] or account_admin` in `account.fga`, `list_objects(..., "account_member", "account")` ALSO returns accounts where the user only has an `account_admin` tuple! Trying to delete a nonexistent `account_member` tuple would fail in OpenFGA, so `pure_member_accounts` filters out `admin_objects`.


### 4.1 Self-Contained Background Primer (DPoP, Private-Key JWT & Audit Compliance)

- **Why `OktaGroupClient` Uses Private-Key JWT + DPoP (`RFC 9449`) Instead of a Static API Key:**
  - Static Okta SSWS API tokens grant god-mode access across the org and risk catastrophic leaks.
  - Instead, HOV's backend signs a short-lived **Private-Key JWT** assertion to Okta's Management API *and* wraps requests with **DPoP (Demonstrating Proof-of-Possession)**: on every HTTP call, the client signs a tiny ephemeral proof JWT (using an in-memory RSA-3072 key) binding the HTTP method + URL (`PUT /api/v1/groups/...`) so even an intercepted access token cannot be replayed elsewhere!
- **Understanding `207 Multi-Status` on Bulk Access Grants:** A request granting access to `[I1001, I1002, I9999]` may succeed for two users and fail Okta validation for one nonexistent user. Failing closed **per user** isolates errors (`outcome.granted` / `already_exists` / `promoted` vs `outcome.failed`) rather than leaving partial *"FGA allowed, Okta locked out"* states.
- **Why Offboarding Keeps `audit.actor` Tuples Forever (`ADR-007`):** Security auditors must always be able to ask *"Who modified `account:123` on March 4?"* even years after Maria leaves Verisk. Deleting her live access tuples (`account_member`, `account_admin`, `platform:root#admin`) removes 100% of active permissions, while preserving immutable audit history and shared pipeline/routine resources.

---

## Step 5 — Concept 09 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `api/usermanagement/controller.py:120-135` (`_grant_account_access`), what happens when you grant `"member"` to a user who already holds `"admin"` on that account, vs granting `"admin"` to an existing `"member"`?**
   - A) Granting `"member"` downgrades them to member; granting `"admin"` fails with `409`
   - B) Granting `"member"` to an admin is rejected (`already_admin`, never silently downgraded); granting `"admin"` to a member writes `account_admin` and deletes the old `account_member` tuple (`promoted`)
   - C) Both tuples are kept simultaneously in OpenFGA
   - D) Both are ignored as `already_exists`

2. **Under ADR-038, what happens if `OktaGroupClient.ensure_member` fails during `grant_account_access` (`controller.py:113-117`)?**
   - A) The FGA tuple is still written and Okta is retried in the background
   - B) The call fails closed for that user: the user is recorded in `outcome.failed` and the OpenFGA tuple is NOT written
   - C) The user is automatically offboarded
   - D) `account_admin` is granted instead

3. **Why does `revoke_account_access` (`DELETE /accounts/{id}/users/{user_id}`, `controller.py:839-899`) NOT remove the user from the Okta Nexus portal group?**
   - A) `OktaGroupClient` has no `remove_member` method
   - B) Losing access to one account does not mean the user lost access to *all* accounts; only full offboarding removes the coarse Okta Nexus-login gate
   - C) Single-account revoke only deletes the Okta user completely
   - D) OpenFGA automatically calls Okta on tuple delete

4. **During full offboarding (`offboard_user` at `controller.py:1402-1443` & `ADR-007`), which tuples/records are DELIBERATELY NOT deleted?**
   - A) `account_member` and `account_admin` tuples
   - B) `platform:root` `admin` / `infra_admin` / `reader` tuples
   - C) `audit.actor` tuples (and the underlying `bugi`/`routine`/`subscription` resources themselves)
   - D) `user_preference` rows in DynamoDB

5. **Where are grant, revoke, and offboard actions recorded for compliance auditing (`controller.py:788, 885, 1420`)?**
   - A) Only in local `print()` stdout logs
   - B) In OpenFGA's `audit.actor` table exclusively
   - C) Via `emit_audit_event` (`hov.lifecycle.access.granted`, `.revoked`, `hov.lifecycle.user.offboarded`) to the EventBridge → SQS → DynamoDB audit pipeline
   - D) Inside the user's `bff.sid` Redis session key

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **3/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `9.3`: Why does `revoke_account_access` (`DELETE /accounts/{id}/users/{user_id}`, `controller.py:839-899`) NOT remove the user from the Okta Nexus portal group?
  - `9.4`: During full offboarding (`offboard_user` at `controller.py:1402-1443` & `ADR-007`), which tuples/records are DELIBERATELY NOT deleted?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Item `B4` — Vishal's Inventory Ownership!)
Look at `REWORK.md:214` and `HOV_LAB.md:266`:
- **Today in ARAD (`api/app/services/registry.py:72-95`):**
  - `register_app(db, app, owner=..., sponsor=..., ...)` only sets `app.owner_id`, `app.sponsor_manager_id`, `app.business_unit` in SQLite/Postgres and commits. No FGA tuples are written, and claiming/transferring ownership has no FGA sync.
- **Target ARAD (`B4` — Vishal):**
  - On **register**, **claim**, and **transfer** of an app (`arad_app:<id>`):
    1. Write OpenFGA tuples: `(user:<owner>, owner, arad_app:<id>)`, `(user:<sponsor>, sponsor, arad_app:<id>)`, and `(bizunit:<bu>, parent_bizunit, arad_app:<id>)`.
    2. On **transfer** (just like HOV's `promoted` member→admin swap!), **delete** the previous owner's `owner` tuple when writing the new owner's `owner` tuple, and **invalidate FGA caches** immediately so the new owner sees the app right away (`visible_apps` replacement!).
    3. Emit structured **audit** rows in ARAD's Postgres `audit_log` (just as HOV emits `hov.lifecycle.access.*`).
  - Also note `B4` offboarding / inactive user handling: in ARAD, inactive owners trigger **orphan detection** (`app.orphaned`) — unlike HOV where `offboard_user` wipes tuples and emits `resource.ownerless`, ARAD keeps the app visible as **orphaned** for managers/admins to re-claim!

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` & Sync Notes After Concept 9
> 1. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L214,L219) (`B4` + `P1`):**
>    - Check with Bhuvan/Nawaz whether ARAD needs an Okta coarse portal group write (`ADR-038`) or whether all test/team users in the Okta Integrator org (`P1`) are already in the ARAD portal group via Terraform — so you know if `B4` writes FGA tuples only or also calls Okta!
>    - Confirm with Nawaz how **inactive/offboarded owners** behave in `B4` vs ARAD's orphan-detection rule (`PLAN.md:158`): when an owner becomes inactive, do we delete their `owner` FGA tuple (while keeping `app.owner_id` / `orphaned=True` in Postgres so admins/managers can claim/transfer it)?
> 2. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L29,L100+):**
>    - Once `B4` lands, document that registering, claiming, and transferring apps writes/updates OpenFGA `owner`/`sponsor`/`parent_bizunit` tuples alongside Postgres + `audit_log`.
