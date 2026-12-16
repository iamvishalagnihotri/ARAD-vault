---
title: Concept 07 - OpenFGA
concept_number: 7
part: B
day: Day 2 - Thu 3 Dec
status: passed
arad_tasks:
  - B3
  - B4
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 07 — OpenFGA

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part B (Day 2 - Thu 3 Dec)**
> **Previous:** [[Concept 06 - The token check in every API pod]] · **Next:** [[Concept 08 - The two-gate model]]
>
> **By the end of Concept 7, you can:**
> 1. Explain **relationship-based access control (ReBAC)**: **types**, **relations**, and **tuples** (`user:maria`, `account_member`, `account:123`).
> 2. Read a `.fga` model: **directly assignable** (`[user]`), **union (`or`)**, and **tuple-to-userset inheritance (`X from parent`)**.
> 3. Contrast **`check`** (*"may Maria read account 123?"* → bool) vs **`list_objects`** (*"which accounts may Maria read?"* → list of IDs).
> 4. Explain where OpenFGA stores tuples in **dev** (in-cluster Postgres) vs **prod** (external RDS Postgres).
> 5. Explain **ADR-002**: why always-true resources (`shd`, `gi`) and application data (`recipients[]`) are deliberately **excluded** from FGA.

---

## Step 1 — Plain-English Explanation & Visual Map

Instead of stuffing static role names into a database or JWT, **OpenFGA** (modeled after Google Zanzibar) stores a **graph of relationships** as 3-part **tuples**: `(user, relation, object)` — for example:
`("user:maria", "account_member", "account:123")`.

1. **The Model (`.fga` files):** Declares **types** (nouns like `platform`, `account`, `phd`, `subscription`) and **relations** (verbs).
   - **Directly assignable** relations have `[...]` (e.g., `define account_admin: [user]`). Only these accept written tuples!
   - **Computed** relations use **`or`** (union: `account_member: [user] or account_admin`, meaning every `account_admin` is automatically an `account_member`) and **`X from parent`** (inheritance: `phd` inherits `can_read from parent_account`, so Maria's `account_member` on `account:123` lets her read `phd:phd-1` without writing a tuple per PHD event!).
2. **Two Core Queries:**
   - **`check(user, relation, object)`** → Boolean (`True`/`False`). *"May Maria write to `account:123`?"*
   - **`list_objects(user, relation, object_type)`** → List of object IDs (`["account:123", ...]`). *"Which accounts is Maria a member of?"* (`FGA.resolve_scope` uses `list_objects` once per request/cache TTL so list endpoints can filter results in one shot.)
3. **Storage (Dev vs Prod):** OpenFGA runs as a stateless server backed by **PostgreSQL** (`OPENFGA_DATASTORE_ENGINE=postgres`). In **dev**, Postgres runs as a pod in the cluster (`openfga-data/postgres.yaml`); in **QA/prod**, it points to an external **AWS RDS Postgres** instance.
4. **What NOT to Model (ADR-002):** Never put checks in FGA that are *always true* (like `shd` and `gi`, which any authenticated user may read) or *plain app data* (like `subscription.recipients[]`, which lives in DynamoDB).

```mermaid
flowchart TB
    P["platform:root<br/>direct: admin, infra_admin, reader, platform_app_reader, platform_app_writer"]
    P -->|"parent_platform"| A["account:123<br/>direct: account_admin, account_member<br/>computed: can_read = account_member or platform_admin or ...<br/>computed: can_write = account_admin or platform_admin or platform_app_writer"]
    A -->|"parent_account"| PHD["phd:phd-1<br/>can_read = can_read from parent_account<br/>can_write = app_writer from parent_account (M2M only)"]
    A -->|"parent_account"| RI["ri:ri-1 / extended_support / gi_preference / vpc"]
    P -->|"parent_platform"| SUB["subscription / routine / bugi / audit<br/>(assignee-managed: assigned_owner, assigned_editor)"]
    SUB -->|"parent_routine"| REP["report:rep-1<br/>can_read = can_read from parent_routine"]
```

> [!abstract] 1-Line Jargon Glossary
> - **Tuple:** A 3-part fact stored in OpenFGA: `(user, relation, object)`, e.g. `(user:alice, account_member, account:ist-prod)`.
> - **Directly Assignable Relation:** A relation with `[type]` brackets (e.g., `[user]`, `[application]`); app code may ONLY write tuples for these.
> - **Computed Relation:** A derived rule using `or` or `X from parent`; never written as a tuple directly.
> - **`X from parent`:** Tuple-to-userset inheritance — delegates a permission check up to the parent object (`parent_account`, `parent_platform`, `parent_routine`).
> - **`check` vs `list_objects`:** `check` answers Yes/No for one object; `list_objects` returns every object of a type the user has a relation to.

---

## Step 2 — HOV's Code & Docs (`file:line`)

### 2.1 The Model (`fga/model/*.fga` & `fga/model/fga.mod`)
- **`fga/model/fga.mod:1-18`:** Schema `'1.2'` listing all `.fga` modules in load order (`core.fga`, `platform.fga`, `account.fga`, `phd.fga`, `extended_support.fga`, `ri.fga`, `gi_preference.fga`, `vpc.fga`, `bizunit.fga`, `bugi.fga`, `routine.fga`, `user_preference.fga`, `audit.fga` — note `shd` and `gi` were removed per ADR-002).
- **`fga/model/platform.fga:5-22`:**
  ```openfga
  type platform
      relations
        define admin: [user]
        define infra_admin: [user]
        define reader: [user]
        define platform_app_reader: [application]
        define platform_app_writer: [application]
  ```
- **`fga/model/account.fga:6-31`:**
  ```openfga
  type account
      relations
        define parent_platform: [platform]
        define account_admin: [user]
        define account_member: [user] or account_admin
        define platform_admin: admin from parent_platform
        define platform_app_reader: platform_app_reader from parent_platform
        define platform_app_writer: platform_app_writer from parent_platform
        define can_read: account_member or platform_admin or platform_app_reader or platform_app_writer
        define can_write: account_admin or platform_admin or platform_app_writer
        define app_writer: platform_app_writer
  ```
- **`fga/model/core.fga:3-65`:** Defines `type user`, `type application`, `type subscription` (noting at `:16-26` that `recipients[]` live in DynamoDB, NOT FGA), and `type report` (`can_read: can_read from parent_routine`).
- **`fga/model/core.fga.yaml:1-824`:** Executable spec with seed tuples (`:4-120`) and `check` / `list_objects` assertions tested by `fga model test`.

### 2.2 Python Client (`src/backend/services/auth/fga/client.py`)
- **`FGA.check` (`client.py:253-285`):** Calls `OpenFgaClient.check(ClientCheckRequest(user, relation, object))` with exponential retry and `FGAConnectionError` / `FGACheckError` mapping.
- **`FGA.list_objects` (`client.py:287-351`):** Calls `OpenFgaClient.list_objects(ClientListObjectsRequest(user, relation, type, contextual_tuples))`.
- **`get_accessible_account_ids` (`:720-731`) & `get_admin_account_ids` (`:733-754`):** Query `list_objects(user_str(uid), "account_member", "account")` and `list_objects(..., "account_admin", "account")`, caching each under `fga:account_ids:{uid}` / `fga:admin_ids:{uid}` with TTL `_cache_ttl` (`OPENFGA_CACHE_TTL_SECONDS`).
- **`resolve_scope` (`:783-843`):**
  - If `flow == "m2m"` → returns `PrincipalScope(unrestricted=True)` without calling FGA (`:801-806`).
  - If `flow == "webflow"` → runs 5 checks in parallel via `asyncio.gather` (`is_platform_admin`, `get_accessible_account_ids`, `get_admin_account_ids`, `is_infra_admin`, `is_platform_reader`, `:812-818`). If `is_admin`, returns `PrincipalScope(unrestricted=True)` (`:820-825`).
- **`link_account` (`:849-860`):** Writes `(platform:root, parent_platform, account:{id})` before any member/admin tuples can resolve.

### 2.3 Dev vs Prod Postgres & ADR-002 Exclusions
- **Dev (`infra/kubernetes/overlays/dev/openfga-data/openfga-deployment.yaml:69-81` + `postgres.yaml`):** `OPENFGA_DATASTORE_ENGINE=postgres`, `OPENFGA_AUTHN_METHOD=none`, `OPENFGA_PLAYGROUND_ENABLED=true`, backed by an in-cluster Postgres pod.
- **Prod (`infra/kubernetes/overlays/prod/kustomization.yaml:26-34`):** Explicitly excludes `openfga-data/postgres.yaml` and one-time bootstrap/migrate jobs — prod (and QA) connect `OPENFGA_DATASTORE_URI` to an **external RDS Postgres** database (and use `preshared` auth).
- **ADR-002 (`docs/decisions/adrs/002-fga-modeling-exclusions.md:27-88`):** Rule: *"If an FGA check is structurally always-true OR if the relation just stores data the application could read directly, do not model it in FGA."* Removed `shd`/`gi` (`[user:*]`) and excluded `subscription` `recipient`/`notified` relations.

---

## Step 3 — Hands-On Exercise (All Required Commands)

> [!warning] Prerequisite Reminder (`fga` CLI)
> In Pre-lab Setup, `fga` was not installed yet on Windows. Install `fga.exe` from [openfga/cli releases](https://github.com/openfga/cli/releases) onto your `PATH` before running these commands (Docker `29.9.2` is already installed).

### 3.1 Validate & Run HOV's `.fga` Model Tests
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\fga\model"
fga model validate --file fga.mod
fga model test --tests core.fga.yaml
```

### 3.2 Run Local OpenFGA in Docker, Write a Tuple, and Run `check` (`true` & `false`)
```powershell
# 1. Start OpenFGA in Docker (Playground also on http://localhost:3000/playground)
docker run -d --name hov-openfga -p 8080:8080 -p 8081:8081 -p 3000:3000 openfga/openfga run

# 2. Create a store & capture STORE_ID
$STORE_ID = (fga store create --name hov-lab --api-url http://localhost:8080 | ConvertFrom-Json).store.id

# 3. Write HOV's model
Set-Location "c:\sasivan\Project\ARAD\hov-apis\fga\model"
fga model write --store-id $STORE_ID --file fga.mod --api-url http://localhost:8080

# 4. Write parent_platform + one account_member tuple for Maria
fga tuple write --store-id $STORE_ID --api-url http://localhost:8080 platform:root parent_platform account:123
fga tuple write --store-id $STORE_ID --api-url http://localhost:8080 user:maria account_member account:123

# 5. Check TRUE (member can read) vs FALSE (member cannot write!)
fga query check --store-id $STORE_ID --api-url http://localhost:8080 user:maria can_read account:123
fga query check --store-id $STORE_ID --api-url http://localhost:8080 user:maria can_write account:123

# 6. Cleanup Docker container when finished
docker rm -f hov-openfga
```
*(Notice why `can_read` returns `{"allowed":true}` while `can_write` returns `{"allowed":false}`: `account_member` feeds `can_read`, whereas `can_write` requires `account_admin`, `platform_admin`, or `platform_app_writer`!)*

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Design Points in HOV's FGA Model
> 1. **Why is `parent_platform` required on every `account:{id}` (`client.py:850-859`)?**
>    Without `(platform:root, parent_platform, account:123)`, `platform:root#admin` cannot traverse `admin from parent_platform` down to `account:123`! Note in `client.py:783-825`, HOV's runtime `resolve_scope` shortcuts this by checking `is_platform_admin(uid)` directly on `platform:root` too.
> 2. **Why does `OpenFGA` say "never write `can_read` tuples"?**
>    `can_read` has no `[user]` type restriction — it is a computed union (`openfga.md:68-70`). You write structural tuples (`parent_platform`) and direct assignments (`account_member`, `account_admin`), and OpenFGA computes `can_read` / `can_write` at query time.


### 4.1 Self-Contained Background Primer (RBAC vs ReBAC & OpenFGA Graph Logic)

- **Why Traditional RBAC Breaks & Why ReBAC (`OpenFGA`) Solves It:**
  - Simple **RBAC** (`role = "account_admin"`) cannot answer *"Alice is admin of AWS Account 111, read-only member of Account 222, and blocked from Account 333"* cleanly without dozens of exploding role names or brittle SQL joins replicated in every microservice.
  - **OpenFGA (Google Zanzibar ReBAC):** Centralizes relationship triples **`(user, relation, object)`** in one authorization service backed by Postgres. App services ask *"can `user:maria` `can_write` `account:111`?"* without duplicating inheritance logic.
- **Reading `.fga` Schema Syntax in 30 Seconds:**
  - `define account_admin: [user]` → Brackets `[...]` allow **direct tuples** to be written (`(user:alice, account_admin, account:111)`).
  - `define account_member: [user] or account_admin` → **Union (`or`)** computes membership automatically: admins inherit member permissions with zero extra tuple!
  - `define can_read: can_read from parent_account` → **Tuple-to-Userset (`X from parent`)** walks edges upward. Example trace for `user:maria` reading `phd:ev-99`:
    1. `(user:maria, account_member, account:123)` + `(account:123, parent_account, phd:ev-99)` exist in OpenFGA.
    2. `phd:ev-99#can_read` follows `parent_account` → `account:123#can_read` → checks `account_member` → **`allowed: true`**!
- **Why `check` vs `list_objects` Both Exist:** Use **`check`** when protecting a single-item route (`PATCH /v1/accounts/123` → *"does Maria have `can_write` on `account:123`?"*). Use **`list_objects`** when serving a list route (`GET /v1/accounts` → *"return all `account:*` IDs where Maria is `account_member` so we filter the query upfront"*).

---

## Step 5 — Concept 07 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `fga/model/account.fga:10-11`, `define account_member: [user] or account_admin`. What does this mean if `user:bob` is granted `account_admin` on `account:123`?**
   - A) Bob must also be written a separate `account_member` tuple to read `account:123`
   - B) Bob is automatically an `account_member` (and therefore passes `can_read`) without needing a second tuple
   - C) Bob becomes `platform:root#admin`
   - D) Bob can only write, never read, `account:123`

2. **In `fga/model/core.fga:62-65`, `type report` defines `define can_read: can_read from parent_routine`. What OpenFGA mechanism is this?**
   - A) Direct assignment (`[user]`)
   - B) Tuple-to-userset inheritance (`X from parent`), resolving permissions via the parent routine's `can_read`
   - C) Intersection (`and`)
   - D) Always-true universal read (`[user:*]`)

3. **When should you use `list_objects` vs `check` in `src/backend/services/auth/fga/client.py`?**
   - A) Use `check` to ask whether one specific `(user, relation, object)` is allowed (`bool`); use `list_objects` to retrieve all objects of a type (`list[str]`) that `user` has `relation` on (e.g., to filter list endpoints)
   - B) `list_objects` returns a boolean and `check` returns a list
   - C) `list_objects` writes tuples and `check` deletes tuples
   - D) Both are only used for M2M tokens

4. **How does HOV run OpenFGA's Postgres backing store in `infra/kubernetes/overlays/dev/openfga-data/` vs `infra/kubernetes/overlays/prod/kustomization.yaml`?**
   - A) SQLite in dev and DynamoDB in prod
   - B) In-cluster Postgres pod (`postgres.yaml`) in dev; external RDS Postgres (excluding `postgres.yaml` and one-time bootstrap jobs from Flux) in QA and prod
   - C) Redis in dev and Postgres in prod
   - D) In-memory datastore in both dev and prod

5. **According to ADR-002 (`docs/decisions/adrs/002-fga-modeling-exclusions.md`), why were `shd`, `gi`, and subscription `recipients[]` excluded from HOV's OpenFGA model?**
   - A) OpenFGA does not support strings longer than 10 characters
   - B) Always-true checks (`[user:*]`) and plain application data (`recipients[]`) add FGA latency and tuple bloat without making real authorization decisions
   - C) `shd` and `gi` have no authentication middleware
   - D) DynamoDB cannot store subscription records

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **4/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `7.3`: When should you use `list_objects` vs `check` in `src/backend/services/auth/fga/client.py`?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Items `B3`, `B4`, `P2`)
- **Today in ARAD (`api/app/services/registry.py:39-54` & `api/app/auth/roles.py`):**
  - Roles (`developer`, `manager`, `data_owner`, `platform_admin`, `leadership`) come from static Cognito groups, and visibility is hardcoded in Python SQLAlchemy (`visible_apps` checks `user.role == Role.developer` / `Role.manager`).
- **Target ARAD (`B3` Nawaz + `B4` Vishal & Nawaz, `REWORK.md:166-177, 213-214`):**
  ```openfga
  type platform   admin (platform_admin), reader (leadership)
  type bizunit    manager, member
  type arad_app   owner, sponsor, parent_bizunit
                  can_read, can_register, can_request_promotion, can_grant_exception (admin only)
  type system     owner                  -> can_approve (system-owner approvals)
  type promotion  parent_app, approver   -> can_decide
  ```
  - **Why `arad_app` (`REWORK.md:175`):** Avoids clashing with `type application` (which means M2M client in HOV).
  - **Vishal's `B4` half:** Replace `visible_apps` (`registry.py:39-54`) with OpenFGA `list_objects(..., "can_read", "arad_app")` / `FGA.resolve_scope`, and write `owner`/`sponsor`/`parent_bizunit` tuples on register, claim, and transfer!
  - **ADR-002 lesson for ARAD:** Don't put `tier_rules`, finding severities, or notification delivery lists inside OpenFGA — keep policy/data in Postgres/YAML and only genuine access relationships in OpenFGA!

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` Updates & Notes After Concept 7
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L27-L35) & [`docs/ASSUMPTIONS.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/docs/ASSUMPTIONS.md#L45-L46):**
>    - `ASSUMPTIONS.md:45-46` states *"Visibility: developers see their own apps, managers their team's and sponsored apps, everyone else sees all."* Once `B3`/`B4` land, update `README.md` and `ASSUMPTIONS.md` to document **OpenFGA (`platform`, `bizunit`, `arad_app`, `system`, `promotion`)** as the authorization engine (with Postgres as its datastore in `P2`).
> 2. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L168-L177) (`B3` / `B4` Watch-Out for Nawaz Sync):**
>    - In today's `visible_apps` (`registry.py:45-50`), a manager sees apps owned by people in their reporting tree (`User.manager_id == user.id`) **OR** apps they sponsor (`sponsor_manager_id`). In `REWORK.md:169-170`, `bizunit` has `manager, member` and `arad_app` has `owner, sponsor, parent_bizunit` — confirm with Nawaz in `B3` whether manager visibility flows via `bizunit#manager` (`parent_bizunit`), `sponsor`, or an `owner`→`manager` tuple from `B9`!
