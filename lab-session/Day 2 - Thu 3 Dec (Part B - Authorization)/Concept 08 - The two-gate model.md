---
title: Concept 08 - The two-gate model
concept_number: 8
part: B
day: Day 2 - Thu 3 Dec
status: passed
arad_tasks:
  - B4
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 08 — The two-gate model

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part B (Day 2 - Thu 3 Dec)**
> **Previous:** [[Concept 07 - OpenFGA]] · **Next:** [[Concept 09 - Giving and removing access]]
>
> **By the end of Concept 8, you can:**
> 1. Explain **Gate 1 (`require_scope`)**: how it checks JWT `scp` and passes if the token has **any** listed scope.
> 2. Explain **Gate 2 (`validate_account_scope` / `validate_account_access`)** and the **exact order** of its 5 rules.
> 3. Contrast **platform admin** (bypasses both gates), **platform reader** (read-only across all accounts, ADR-028), and **infra admin** (read all accounts + write parity ONLY on bizunit/VPC, ADR-028).
> 4. Explain **machine-only** and **human-only** write guards.
> 5. Explain the **FGA cache TTL** (`OPENFGA_CACHE_TTL_SECONDS = 60`s) and revocation lag.
> 6. Explain why **OpenFGA (Gate 2)** — not Okta — is the real authority for humans.

---

## Step 1 — Plain-English Explanation & Visual Map

Every protected endpoint in HOV passes **two independent gates** after `FGAAuthMiddleware` has validated the JWT and resolved `request.state.user_access`:

1. **Gate 1 — Route Scope (`Depends(require_scope([...]))`):**
   *"Does this JWT carry a capability scope for this type of operation?"*
   - Passes if the token contains **any one** scope from the list (OR logic, e.g., `["lifecycle:read", "lifecycle:write"]`).
   - **Only** `is_platform_admin` bypasses Gate 1. **M2M apps do NOT bypass Gate 1** — an M2M token without the required scope gets `403`.
2. **Gate 2 — Account / Resource Access (`validate_account_scope` or `validate_account_access` or list filtering):**
   *"May this specific principal touch this specific AWS account?"*
   - Rules run in strict order inside `validate_account_scope(request, account_id, required_scope)`:
     1. **`is_platform_admin`** → **passes immediately** (bypasses both scope and FGA checks).
     2. **Token carries exact `required_scope`** → else `403 Missing required scope: <SCOPE>` (checked for *everyone* else, including M2M!).
     3. **`is_platform_app` (M2M)** → **passes immediately** (no FGA account lookup).
     4. **If `required_scope.endswith(":write")`** → `account_id` must be in `admin_account_ids` (`account_admin`), else `403 Write access denied`.
     5. **Read scope** → `account_id` must be in `account_ids | admin_account_ids`, OR caller is `is_read_unrestricted` (platform `reader`) or `is_infra_admin` (ADR-028), else `403`.
3. **Why OpenFGA is the real authority for humans:** In Concept 2, we saw Okta's `nexus-hov-portal` policy whitelists *all* HOV scopes (`local.all_scope_names`), and the BFF requests role-tiered scopes based on OpenFGA. Okta does not know which specific AWS accounts Maria owns — **OpenFGA does**.
4. **Principal-kind guards & Cache TTL:** Even with valid scopes (or platform admin!), M2M-only endpoints (`POST /v1/uhe/events`) reject humans and human-only edits (`access_approvers`) reject M2M (`validate_write_is_machine_only` / `validate_write_is_human_only`). And FGA lookups are cached for `OPENFGA_CACHE_TTL_SECONDS` (**60s**), meaning a newly revoked user keeps cached access for up to 60s (unless explicitly invalidated).

```mermaid
flowchart TD
    REQ["Authenticated Request<br/>(request.state.user_access ready)"] --> G1{"Gate 1: require_scope([...])<br/>is_platform_admin OR any listed scope?"}
    G1 -->|"No (including M2M missing scope)"| F403_1["403 Missing required scope(s)"]
    G1 -->|"Yes"| KIND{"Principal-kind guard?<br/>(if route is M2M-only or human-only)"}
    KIND -->|"Wrong principal kind"| F403_2["403 Restricted to M2M / human only"]
    KIND -->|"OK"| G2{"Gate 2: validate_account_scope(req, acct, scope)"}
    G2 -->|"1. is_platform_admin"| PASS["Allowed (2xx)"]
    G2 -->|"2. scope not in token"| F403_3["403 Missing required scope"]
    G2 -->|"3. is_platform_app (M2M)"| PASS
    G2 -->|"4. :write -> acct in admin_account_ids?"| WCHK{"Admin on acct?"}
    WCHK -->|"Yes"| PASS
    WCHK -->|"No"| F403_4["403 Write access denied"]
    G2 -->|"5. read -> acct in readable OR reader/infra_admin?"| RCHK{"Readable / Reader / Infra?"}
    RCHK -->|"Yes"| PASS
    RCHK -->|"No"| F403_5["403 Insufficient permissions"]
```

> [!abstract] 1-Line Jargon Glossary
> - **Gate 1 (`require_scope`):** Route-level FastAPI dependency verifying the JWT's `scp` includes at least one listed scope (bypassed only by platform admin).
> - **Gate 2 (`validate_account_scope`):** Handler-level check verifying the principal has read (`account_member`) or write (`account_admin`) access to the target `account_id`.
> - **Platform Admin (`platform:root#admin`):** Bypass-all superuser across Gate 1 and Gate 2 (except M2M-only / human-only principal-kind rules!).
> - **Platform Reader (`platform:root#reader`, ADR-028):** Read-only access across all accounts (`is_read_unrestricted`), never grants write.
> - **Infra Admin (`platform:root#infra_admin`, ADR-028):** Unrestricted read across all accounts + write parity ONLY at the 6 `bizunit`/`vpc` write sites (and `access_approvers`).
> - **FGA Cache TTL (`OPENFGA_CACHE_TTL_SECONDS`):** Default `60` seconds (`core/settings.py:849`); caps how long a revoked relation stays effective before cache expiry.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 `scope_validator.py` (`src/backend/services/auth/scope_validator.py`)
- **`require_scope(required_scopes)` (`:31-104`):**
  - Normalizes `str` or `list[str]` (`:51`). Missing `user_access` → `401` (`:60-68`).
  - `if user_access.get("is_platform_admin"): return user_access` (`:71-76`) — only platform admin bypasses; M2M apps still checked (`test_scope_validator.py:102`).
  - Passes if `any(s in token_scopes for s in scopes_to_check)` (`:79`), else `403` (`:97-100`).
  - Attaches `.required_scopes` on the function (`:103`) so `core.openapi` publishes required scopes in Swagger/OpenAPI!
- **`validate_write_is_machine_only` (`:107-137`) & `validate_write_is_human_only` (`:140-170`):**
  - Check `user_access.get("is_platform_app")` (`:123` vs `:156`). Notice neither checks `is_platform_admin` (`authentication.md:191`)!
- **`validate_account_scope(request, account_id, required_scope)` (`:173-284`):**
  1. Missing `user_access` → `401` (`:202-206`).
  2. `if user_access.get("is_platform_admin"): return` (`:211-216`).
  3. `if required_scope not in token_scopes:` → `403` (`:220-233`).
  4. `if user_access.get("is_platform_app"): return` (`:237-242`).
  5. `if required_scope.endswith(":write"):` require `account_id in admin_account_ids` (`:248-261`); else allow if `account_id in (account_ids | admin_account_ids)` or `is_read_unrestricted` or `is_infra_admin` (`:267-279`).

### 2.2 `account_validator.py` & `ADR-005` / `ADR-028` / Cache TTL
- **`src/backend/services/auth/account_validator.py:42-118`:** `validate_account_access(request, account_id)` (no scope arg) passes `is_platform_admin`, `is_platform_app`, `is_read_unrestricted`, `is_infra_admin`, or `account_id in (account_ids | admin_account_ids)`. Also provides `get_accessible_account_ids(request)` returning `"*"` or `list[str]`.
- **`docs/decisions/adrs/005-list-endpoint-authorization-scope.md:97-125`:** List endpoints authorize at the highest enclosing scope (`Strategy B`: query DynamoDB GSI by accessible parent IDs) when `can_read` is parent-derived; only use per-leaf `ListObjects` (`Strategy A`) when a type has direct leaf grants (like `audit.actor` or post-ADR-006 assignee-only `bugi`/`routine`/`subscription`).
- **`docs/decisions/adrs/028-infra-admin-platform-reader-roles.md:25-115`:** Explains why `reader` (`is_read_unrestricted`) and `infra_admin` exist (avoiding granting full `platform:root#admin` just to edit VPC/BizUnit or read across accounts) and why the 2026-08-14 amendment gave `infra_admin` unrestricted read too without touching `:write`.
- **`src/backend/core/settings.py:849-851`:** `OPENFGA_CACHE_TTL_SECONDS: int = Field(default=60, ...)` — *"Bounds revocation lag."*

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Existing Test Suite Run
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/shared/auth/test_scope_validator.py -v
```
- **Observed Result:** **`10 passed in 0.55s`**.

### 3.2 Your Custom Test Exercise (Do & Discard!)
Per `HOV_LAB.md`, test these 3 cases against `validate_account_scope` yourself:
1. Member reading (`account_ids=["123"]`, `scopes=["accounts:read"]`) → **allowed**
2. Member writing (`account_ids=["123"]`, `admin_account_ids=[]`, `scopes=["accounts:write"]`) → **403**
3. Platform admin writing (`is_platform_admin=True`, `scopes=[]`) → **allowed**

You can run it cleanly without leaving dirt in `hov-apis` (or temporarily add to `tests/shared/auth/test_scope_validator.py`, run `pytest`, and then revert!):
```powershell
# Quick one-liner test (leaves hov-apis clean automatically)
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run python -c "
from unittest.mock import Mock
from fastapi import HTTPException
from services.auth.scope_validator import validate_account_scope

def req(access):
    r = Mock(); r.url.path = '/v1/accounts/123'; r.state = Mock(user_access=access); return r

# 1. Member reading -> allowed
validate_account_scope(req({'uid':'maria','scopes':['accounts:read'],'account_ids':['123'],'admin_account_ids':[]}), '123', 'accounts:read')
print('1. member read: ALLOWED')

# 2. Member writing -> 403
try:
    validate_account_scope(req({'uid':'maria','scopes':['accounts:write'],'account_ids':['123'],'admin_account_ids':[]}), '123', 'accounts:write')
except HTTPException as e:
    assert e.status_code == 403
    print('2. member write:', e.status_code, e.detail)

# 3. Platform admin writing -> allowed
validate_account_scope(req({'uid':'pat','is_platform_admin':True,'scopes':[]}), '123', 'accounts:write')
print('3. platform admin write: ALLOWED')
"
```

> [!warning] Keep `<HOV_REPO>` Clean!
> If you temporarily edit `tests/shared/auth/test_scope_validator.py` to run it via `pytest`, **remember to delete the temporary test afterwards** (`git checkout -- tests/shared/auth/test_scope_validator.py`) so `hov-apis` has zero uncommitted changes!

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Edge Cases to Remember
> 1. **Wait — why does `validate_account_scope` check `required_scope not in token_scopes` even though `require_scope` already ran?**
>    Two reasons: (a) a route might use `require_scope(["accounts:read", "accounts:write"])` (OR match), while the handler enforces the specific scope needed for a sub-branch; (b) `validate_account_scope` checks exact string match (`required_scope`), whereas `require_scope` checks a list (any-one match).
> 2. **What if `scope` does NOT end with `:write` (e.g., `networks:delete`)?**
>    Look carefully at `scope_validator.py:248`! `validate_account_scope` branches on `if required_scope.endswith(":write"):` — so for a `:delete` endpoint, the controller must either use a `:write`-suffixed scope or explicitly check `admin_account_ids` (`validate_account_scope` alone wouldn't hit the `:write` branch for `networks:delete`!).


### 4.1 Self-Contained Background Primer (Complete Two-Gate Truth Table)

Use this matrix to predict the exact result of **any** `(caller, endpoint, target account)` combination without reading Python source:

| Caller Principal | Gate 1 (`require_scope`) | Principal-Kind Guard | Gate 2 (`validate_account_scope` `:read` vs `:write`) |
|---|---|---|---|
| **Platform Admin** (`platform:root#admin`) | **Bypassed** (allowed even if token lacks scope) | Still enforced on M2M-only / Human-only routes! | **Bypassed** (`2xx` read & write on any account) |
| **Account Admin** (`account_admin` on `123`) | Token `scp` must include route scope (`403` if missing) | Must match human (`webflow`) | Read on `123`: **Pass** · Write on `123`: **Pass** · Anything on `999`: **`403`** |
| **Account Member** (`account_member` on `123`) | Token `scp` must include route scope | Must match human (`webflow`) | Read on `123`: **Pass** · Write on `123`: **`403`** *(unless write is M2M/admin)* |
| **Platform Reader** (`platform:root#reader`) | Token `scp` must include route scope | Must match human (`webflow`) | Read on **all** accounts (`*`): **Pass** · `:write`: **`403`** |
| **Infra Admin** (`platform:root#infra_admin`) | Token `scp` must include route scope | Must match human (`webflow`) | Read on **all** accounts (`*`): **Pass** · Network/BizUnit writes: **Pass** · Other writes: **`403`** |
| **M2M Service App** (no `uid` claim) | **Checked strictly!** Token `scp` must match Okta policy (`403` if missing) | Passes `machine_only`, blocked on `human_only` | **Skips OpenFGA account restriction** once exact `required_scope` passes |

---

## Step 5 — Concept 08 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/services/auth/scope_validator.py:78-79`, if a route uses `Depends(require_scope(["lifecycle:read", "lifecycle:write"]))`, what must a non-platform-admin caller's token contain to pass Gate 1?**
   - A) Both `lifecycle:read` AND `lifecycle:write`
   - B) At least **any one** of `lifecycle:read` or `lifecycle:write`
   - C) Neither, if the caller is an M2M app
   - D) `platform:admin` in `scp`

2. **In `validate_account_scope(request, account_id, required_scope)` (`scope_validator.py:210-280`), what happens in order if an M2M client (`is_platform_app=True`) calls an endpoint with `required_scope="accounts:write"`, and its token only has `scp=["accounts:read"]`?**
   - A) Passes at step 3 because M2M apps bypass all scope and FGA checks
   - B) Rejected at step 2 with `403 Missing required scope: accounts:write` because the JWT scope check runs **before** the M2M FGA-bypass rule
   - C) Rejected at step 4 because the M2M client has no `account_admin` tuple in FGA
   - D) Returns `503 Service unavailable`

3. **Under ADR-028 (`docs/decisions/adrs/028-infra-admin-platform-reader-roles.md`), how do `platform_reader` (`reader`) and `infra_admin` differ?**
   - A) `platform_reader` can write to all accounts; `infra_admin` is read-only
   - B) Both bypass membership on **read** across all accounts, `platform_reader` has **no** write capability anywhere, and `infra_admin` gains write parity ONLY at `bizunit`/`vpc` (and access-approver) call sites
   - C) Both bypass Gate 1 `require_scope` completely
   - D) `infra_admin` bypasses M2M-only write checks

4. **Maria's `account_member` tuple for `account:123` is revoked in OpenFGA, yet for the next ~45 seconds her requests to read `account:123` still succeed. Why (`core/settings.py:849`)?**
   - A) Okta caches FGA tuples inside the `bff.sid` cookie
   - B) OpenFGA read results in `fga/client.py` are cached for `OPENFGA_CACHE_TTL_SECONDS` (`60` seconds default)
   - C) `require_scope` ignores OpenFGA revocations forever
   - D) DynamoDB takes 60 seconds to replicate deletes

5. **Why is OpenFGA (Gate 2) — and NOT Okta — the true authorization authority for human users in HOV (`docs/reference/authentication.md:115`)?**
   - A) Okta does not support JWT scopes for human users
   - B) Okta's `nexus-hov-portal` policy whitelists every HOV scope and doesn't know per-account relationships (`account_member` / `account_admin`), so OpenFGA determines which accounts and actions a human actually holds
   - C) Human tokens never pass through `require_scope`
   - D) OpenFGA validates the `RS256` JWT signature

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **4/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `8.5`: Why is OpenFGA (Gate 2) — and NOT Okta — the true authorization authority for human users in HOV (`docs/reference/authentication.md:115`)?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Item `B4`)
- **Today in ARAD (`api/app/auth/deps.py:20-28` & `api/app/routes/*.py`):**
  - Every protected route uses `Depends(require_role(Role.platform_admin, ...))` checking a single static role on the SQL `User` table, plus Python `if` visibility rules (`registry.visible_apps`).
- **Target ARAD (`B4`, Vishal + Nawaz — `REWORK.md:214`):**
  - Done criteria: *"No role checks left in Python; every protected route has a scope and an FGA check."*
  - **Example (`HOV_LAB.md:249`):** *"May Dana approve this promotion?"* becomes:
    - **Gate 1:** `Depends(require_scope(["governance:write"]))` (or `approvals:decide`) on the route, **plus**
    - **Gate 2:** OpenFGA check `check("user:dana", "can_decide", "promotion:<id>")` (or `can_approve` on `system:<id>`).
  - **Vishal's `B4` scope:** Apply `require_scope(...)` to `inventory` routes, replace `visible_apps` with OpenFGA `list_objects`, and write/update `arad_app` tuples on register, claim, and transfer (Concept 9!).

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` Updates & Notes After Concept 8
> 1. **[`CLAUDE.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/CLAUDE.md#L3,L5) & [`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L89):**
>    - `CLAUDE.md:3` says *"the API enforces roles"* and `README.md:89` maps the 5 static roles (`Developer`, `Manager`, `Data owner`, `Platform admin`, `Leadership`). Once `B4` removes `require_role` from Python, update them to describe **Two-Gate Authorization (OAuth scopes + OpenFGA relations)**.
> 2. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L168-L177) (`B4` Design Detail for Nawaz Sync):**
>    - Decide ARAD's exact `OPENFGA_CACHE_TTL_SECONDS` (e.g., 60s like HOV) AND confirm explicit cache invalidation on tuple mutations (grant/revoke/register/transfer/approval) so a user who just claimed an app sees it immediately instead of waiting 60s!
>    - Remember the `scope_validator.py:248` lesson: if ARAD has non-`:write` mutating scopes (like `:approve`, `:decide`, `:delete`), handle them explicitly rather than only checking `.endswith(":write")`!
