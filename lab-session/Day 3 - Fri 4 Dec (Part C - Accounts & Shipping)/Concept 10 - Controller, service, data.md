---
title: Concept 10 - Controller, service, data
concept_number: 10
part: C
day: Day 3 - Fri 4 Dec
status: passed
arad_tasks:
  - B1
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 10 — Controller → service → data

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part C (Day 3 - Fri 4 Dec)**
> **Previous:** [[Concept 09 - Giving and removing access]] · **Next:** [[Concept 11 - The frontend]]
> **Part C Goal:** Trace how Maria's `GET /v1/accounts` request actually loads, filters, caches, and paginates data — then renders in the browser.
>
> **By the end of Concept 10, you can:**
> 1. Explain HOV's per-domain 4-file layout: `controller.py` (routes/seams), `service.py` (business logic & DB access), `models.py` (Pydantic), `schema.py` (storage / list-contract metadata), plus `schemas/dynamodb/`.
> 2. Trace **`GET /v1/accounts`** end-to-end through `create_resource_router` (`parse → params_hook → pre_dispatch → fetch → envelope → post_shape`), including where **Gate 2** filters accessible accounts.
> 3. Explain how **DynamoDB**, the **schema registry (`schemas/dynamodb/registry.json`)**, and **`AccountsDetailCache` (Redis MGET)** fit together without leaking request-specific data.

---

## Step 1 — Plain-English Explanation & Visual Map

Every domain folder under `src/backend/api/<domain>/` follows one clean separation of duties:
- **`controller.py`:** HTTP routes, Gate 1 (`require_scope`), Gate 2 scoping, request validation, and mapping service results to HTTP responses. For list endpoints, it plugs into `core/resource_router.py` via four seams (`params_hook`, `pre_dispatch`, `fetch`, `post_shape`).
- **`service.py`:** Pure domain logic, DynamoDB queries/scans, Redis cache coordination, and external resolvers (`AccountsQueryService`).
- **`models.py`:** Pydantic request/response and storage item models (e.g. `AwsAccount`, `AccountsQueryParams`).
- **`schema.py`:** Resource list-contract declarations (`IDENTITY`, `FINGERPRINT_FIELDS`, `CAPABILITIES`, `PAGINATION`, `COUNTING`) driving `/v1/accounts/schema`.
- **`schemas/dynamodb/`:** Central DynamoDB schema registry (`registry.json`, physical table snapshots, and generated item schemas exported from Pydantic models).

When Maria opens the Accounts page (`GET /v1/accounts`):
1. `FGAAuthMiddleware` validates her JWT and populates `user_access["account_ids"]`.
2. `create_resource_router` checks **Gate 1 (`accounts:read`)** and parses query params (`limit`, `sort`, `filter_ops`, `next_token`).
3. **`_accounts_params_hook`** sets defaults (`account_status=ACTIVE`, `provider=aws`) and enforces **Gate 2** by injecting `params["account_id"] = get_accessible_account_ids(request)` (unless `"*"`).
4. **`_fetch_accounts` → `service.get_accounts`**:
   - If Maria has `[]` (0 accounts), it **short-circuits immediately** to `0` results (never falling through to an unrestricted scan!).
   - On the plain no-filter hot path, **`AccountsDetailCache`** fetches all accessible accounts in **one Redis `MGET`**, falling back to DynamoDB only for misses and warming the cache (`1h` TTL, without `_links`).
   - On filtered/sorted/paginated calls, it queries DynamoDB via `get_multiple_accounts` (for scoped users) or `get_all_accounts` (GSI query / scan for unrestricted callers), or materializes up to 3,000 candidates for in-app sort/operator-filter via `core/list_query.py`.
5. **`_accounts_post_shape`** runs *after* fetch/cache/sort to enrich optional expansions (like `access_approvers`) without poisoning the shared Redis cache!

```mermaid
flowchart LR
    REQ["GET /v1/accounts?...<br/>(Gate 1: require_scope accounts:read)"] --> PARSE["resource_router._parse_list_params<br/>(core/list_query.py)"]
    PARSE --> HOOK["_accounts_params_hook<br/>Defaults: ACTIVE + aws<br/>GATE 2: params['account_id'] = get_accessible_account_ids()"]
    HOOK --> PRE{"_accounts_pre_dispatch<br/>?regions_only or ?group_by?"}
    PRE -->|"Yes"| PRE_OUT["RegionsResponse / GroupByResponse"]
    PRE -->|"No"| FETCH["_fetch_accounts -> service.get_accounts / candidates"]
    FETCH -->|"account_id == []"| EMPTY["Short-circuit: 0 accounts (200)"]
    FETCH -->|"Plain no-filter hot path"| CACHE["Redis AccountsDetailCache<br/>(single MGET: accounts:detail:{id})"]
    CACHE -->|"Cache misses"| DDB[("DynamoDB<br/>HOV-BU-Account-Attributes")]
    FETCH -->|"Filtered / Materialized"| DDB
    CACHE --> SHAPE["_accounts_post_shape<br/>(expand access_approvers + project + _links)"]
    DDB --> SHAPE
```

> [!abstract] 1-Line Jargon Glossary
> - **`create_resource_router` (`core/resource_router.py`):** Shared factory generating `GET`, `HEAD`, and `/schema` routes with consistent parsing, sorting, filtering, and pagination (`parse → params_hook → pre_dispatch → fetch → envelope → post_shape`).
> - **`core/list_query.py`:** Pure, FastAPI-free helpers for `sort`, `filter_ops` (`ne`, `in`, `gte`, `lte`, `between`, `contains`), `expand`, and fingerprinted cursor tokens.
> - **`AccountsDetailCache` (`detail_cache.py`):** Per-account Redis cache (`accounts:detail:{id}`, 1h TTL; `accounts:all_ids:{provider}`, 5m TTL) used on the no-filter `GET /v1/accounts` hot path.
> - **Materialize-then-sort:** Fetching up to the `ceiling` (3,000 accounts) so in-app sorting and operator filters work even when DynamoDB lacks an index for that field.
> - **`schemas/dynamodb/`:** Registry (`registry.json`) + snapshots keeping Pydantic models and live DynamoDB tables in sync.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Controller & Resource Router Seams (`api/accounts/controller.py` & `core/resource_router.py`)
- **`_accounts_params_hook` (`controller.py:80-133`):**
  - Parses `?tag=key:val`, sets `ACTIVE` + `aws` defaults (`:119-126`).
  - **Gate 2 list scoping (`:128-131`):**
    ```python
    accessible_accounts = get_accessible_account_ids(request)
    if accessible_accounts != "*":
        params["account_id"] = accessible_accounts
    ```
- **`_accounts_pre_dispatch` (`controller.py:136-166`):** Handles `?regions_only=true` and `?group_by=...` (honouring `HEAD` vs `GET`), using the already Gate-2-scoped `params` (`resource_router.py:1181-1196`).
- **`_fetch_accounts` (`controller.py:169-216`):** Branches on `MATERIALIZE_PARAM` (`service.get_accounts_candidates`), `COUNT_ONLY_PARAM` (`HEAD` count), or store-paged (`service.get_accounts`).
- **`_accounts_post_shape` (`controller.py:219-270`):** Runs *after* fetch & envelope construction (structural invariant 1 in `resource_router.py:18-20`) so merging ServiceNow `access_approvers` cannot mutate dicts stored in `AccountsDetailCache`!
- **`router = create_resource_router(ResourceConfig(...))` (`controller.py:298-332`):** Wires `Scopes(read="accounts:read", write="accounts:write")`, `ProblemJson()`, `Materialized(ceiling=3000, ...)` from `accounts_schema`.

### 2.2 Service, Empty-List Guard & DynamoDB (`api/accounts/service.py`)
- **`get_accounts` (`service.py:3376-3415`):**
  - Guards against wiring bugs if `sort_specs`/`filter_ops` ever leak here (`:3388-3395`).
  - **Critical Gate 2 empty-list guard (`:3402-3406`):** Explicitly checks `if isinstance(account_id, list): if not account_id: return {"count": 0, "accounts": []}, 200` — because `[]` is falsy in Python and would otherwise fall through to unrestricted `get_all_accounts()`!
  - Routes `list` + `_is_no_filter_request` → `_get_no_filter_accounts_with_cache(account_id, ...)` (`:3408-3409`), otherwise `retriever.get_multiple_accounts` (`:3410`).
  - Routes `"*"` (`account_id is None`) + `_is_no_filter_request` → `_get_no_filter_accounts_with_cache(None, ...)` (`:3413-3414`), otherwise `retriever.get_all_accounts` (`:3415`) using DynamoDB GSI query or `accounts_table.scan` (`:289`).

### 2.3 Redis Detail Cache & DynamoDB Schema Registry
- **`api/accounts/detail_cache.py:1-160`:**
  - Keys: `{ns}:accounts:detail:{account_id}` (`1h` TTL, enriched dict *without* `_links`) and `{ns}:accounts:all_ids:{provider}` (`5 min` TTL).
  - Uses native Redis **`MGET`** (`:134-151`) so 350+ accounts take **1 Redis round-trip**; swallows `redis.RedisError` (`:152-157`) so Redis outages fail open to DynamoDB!
  - Mutating operations call `invalidate_account()` so stale records aren't served.
- **`schemas/dynamodb/README.md:1-40`:** Documents `registry.json`, `physical/<Table>.json` (live `describe-table` snapshots checked in CI with `--mode check`), `items/generated/<Table>.json` (exported from Pydantic models like `api.accounts.models:AwsAccount`), and `items/handwritten/<Table>.json`.

---

## Step 3 — Hands-On Exercise: Line-by-Line Trace & Tests

### 3.1 Test Run Output
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/accounts -q
```
- **Observed Result:** Command exited with code `0` (`100%` passed, 0 failures; 1 skipped opt-in snapshot test in `test_list_wire_snapshot.py:526`).

### 3.2 `GET /v1/accounts` Line-by-Line Trace (Where Gate 2 Filters)
1. **Middleware (`FGAAuthMiddleware`):** Validates JWT → sets `request.state.user_access` (`account_ids`, `admin_account_ids`, flags).
2. **Gate 1 (`resource_router.py` + `controller.py:304`):** `require_scope(["accounts:read"])` passes.
3. **Query Parse (`resource_router.py:1188`):** `_parse_list_params` validates query params via `core/list_query.py`.
4. **Gate 2 Filter (`controller.py:128-131` inside `_accounts_params_hook`):** Calls `get_accessible_account_ids(request)`. If not `"*"`, writes `params["account_id"] = accessible_accounts`.
5. **Pre-dispatch (`controller.py:136-166`):** Short-circuits `?regions_only` or `?group_by` if present.
6. **Fetch (`controller.py:169-216` → `service.py:3376-3415`):**
   - If `params["account_id"] == []` → returns `0` accounts immediately (`service.py:3403-3406`).
   - If plain `ACTIVE` list → `_get_no_filter_accounts_with_cache` runs `AccountsDetailCache.mget_accounts` in Redis (`detail_cache.py:111`), fetching misses from DynamoDB `HOV-BU-Account-Attributes`.
   - Else → `retriever.get_multiple_accounts` (if `account_id` list) or `retriever.get_all_accounts` (GSI query / `accounts_table.scan` if unrestricted).
7. **Post-shape (`controller.py:219-270`):** Strips legacy approvers, merges ORION `access_approvers` if expanded, projects page, and returns envelope.

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Two Critical Engineering Lessons in Concept 10
> 1. **Never rely on truthiness (`if ids:`) for auth-scoped ID lists (`service.py:3398-3406`):**
>    `[]` (0 accessible accounts) and `None` (`"*"`, unrestricted admin) are BOTH falsy in Python! Always check `if isinstance(account_id, list):` first so an unauthorized user with `[]` never falls through to an unrestricted query.
> 2. **Cache *domain* data, NOT request-specific `_links` or per-request expansions (`detail_cache.py:13-15`, `controller.py:222-226`):**
>    `AccountsDetailCache` strips `_links` (host/proto varies per request) and runs ORION enrichment in `_accounts_post_shape` *after* reading from the cache.


### 4.1 Self-Contained Background Primer (DynamoDB Keys, GSIs, `MGET` & Cursor Pagination)

- **DynamoDB Query vs Scan (Why Access Patterns Matter):**
  - Unlike PostgreSQL (`SELECT * FROM accounts WHERE env='prod' ORDER BY name`), AWS DynamoDB has no ad-hoc cross-column SQL planner. Fast lookups require either **Partition Key lookup** (`GetItem` / `BatchGetItem`) or querying a pre-built **Global Secondary Index (GSI)**. A full **`Scan`** reads every item in the table and consumes heavy read capacity — acceptable only for small bounded admin tables or materialized candidates (`ceiling = 3,000`).
- **Why `AccountsDetailCache` Uses Single-Roundtrip Redis `MGET`:** Calling Redis `GET` in a `for` loop across 400 accounts incurs 400 sequential network round-trips (~200–400 ms). Redis **`MGET key1 key2 ... key400`** fetches all 400 JSON blobs in **1 network packet (< 5 ms)**, fetching *only* cache-miss keys from DynamoDB!
- **Why Request-Specific Fields (`_links`, `access_approvers`) Must Never Enter Shared Cache:** `_links.self` depends on the caller's request hostname (`dev` vs `prod` vs `localhost`), and `access_approvers` can depend on `?expand=`. Keeping `AccountsDetailCache` strictly domain-pure and enriching in **`_accounts_post_shape`** guarantees users never see another environment's URLs or stale in-memory mutations.
- **How Cursor Tokens (`next_token`) Work:** Instead of fragile `OFFSET 200` SQL queries (which duplicate/skip rows if items insert mid-scroll), HOV encodes the last-seen item bookmark + query fingerprint (hashing sorted `filter_ops`/`sort`) in Base64 — returning `400` if someone reuses a cursor on a different filter!

---

## Step 5 — Concept 10 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/api/accounts/controller.py` (`_accounts_params_hook`, `:128-131`), where does Gate 2 filter `GET /v1/accounts` to only the accounts Maria may see?**
   - A) Inside DynamoDB after scanning the whole table and filtering in the browser
   - B) In `_accounts_params_hook`, by calling `get_accessible_account_ids(request)` and setting `params["account_id"]` when the result is not `"*"`
   - C) Inside `post_shape` after building the pagination envelope
   - D) Inside `BFFSessionMiddleware`

2. **Why does `service.get_accounts` (`api/accounts/service.py:3398-3406`) explicitly check `if isinstance(account_id, list): if not account_id: return {"count": 0, "accounts": []}, 200`?**
   - A) Because `[]` is falsy in Python, so `if account_id:` would accidentally fall through to the unrestricted `get_all_accounts()` path for a user with zero accessible accounts
   - B) Because DynamoDB crashes on empty strings
   - C) To force a full table scan on empty lists
   - D) Because `account_id` is always a boolean

3. **In `api/accounts/detail_cache.py`, when is `AccountsDetailCache` (`accounts:detail:{id}` via Redis `MGET`) used, and what does it deliberately omit?**
   - A) Used on every `?sort=` and `?filter_ops=` query; omits `account_name`
   - B) Used only on the default no-filter `GET /v1/accounts` (`account_status=ACTIVE`, no extra filters); omits request-specific `_links` (and ORION approvers added later in `post_shape`)
   - C) Used only for `POST :batchGet`; stores `bff.sid` cookies
   - D) Used as the primary database instead of DynamoDB

4. **Why does `core/resource_router.py` (`:18-20`) enforce as a structural invariant that `post_shape` ALWAYS runs after `fetch`?**
   - A) So `post_shape` can inject Gate 2 filters before hitting DynamoDB
   - B) So request-time enrichment (`access_approvers`) and projection happen *after* sorting and *cannot* leak into the shared 1h `AccountsDetailCache`
   - C) Because FastAPI requires async functions to run last
   - D) To skip pagination token generation

5. **What is the purpose of `src/backend/schemas/dynamodb/` (`README.md` + `registry.json`)?**
   - A) It stores user passwords for `AUTH_MODE=dev`
   - B) It acts as the single source of truth mapping logical DynamoDB tables to env keys, Pydantic models (generated item schemas), and live `describe-table` snapshots checked against drift
   - C) It replaces OpenFGA tuples for `accounts`
   - D) It is an Alembic migration directory for SQLite

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **5/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:** None
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Item `B1` + Decision `D9`)
- **Per-domain 4-file layout (`REWORK.md:151-156, 211`):**
  - Today ARAD splits layers globally (`api/app/routes/`, `api/app/services/`, `api/app/models/tables.py`).
  - In **`B1`**, Vishal reorganizes all 5 domains (`inventory`, `scanning`, `governance`, `cost`, `portfolio`) into `api/api/<domain>/{controller.py, service.py, models.py, schema.py}`.
- **Key storage difference (`D9`, `HOV_LAB.md:289`):**
  - HOV uses **DynamoDB** + `schemas/dynamodb/` + in-app materialization (`3,000` cap) + `AccountsDetailCache` in Redis.
  - ARAD keeps **PostgreSQL + SQLAlchemy + Alembic** (`B5` Nawaz), so filtering, sorting, and pagination happen natively in SQL `WHERE` / `ORDER BY` / `LIMIT` — and Gate 2 (`B4`) applies `Application.id.in_(accessible_app_ids)` (making sure `accessible_app_ids == []` short-circuits cleanly to `[]`, just like HOV's `service.py:3403`!).

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` & Code Notes After Concept 10
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L160+) & [`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L151-L156):**
>    - Update `README.md`'s repository layout section once `B1` moves `api/app/{routes,services,models}` into `api/api/<domain>/{controller.py,service.py,models.py,schema.py}` and `api/core/` + `api/services/`.
> 2. **ARAD `B1` / `B4` Implementation Reminder:**
>    - Copy HOV's explicit `if isinstance(accessible_ids, list): if not accessible_ids: return []` guard in every list endpoint (`inventory`, `scanning`, `cost`, `portfolio`) so an empty OpenFGA result never accidentally becomes an unrestricted SQL query!
>    - Notice ARAD does not need `schemas/dynamodb/` — instead, `REWORK.md:52-53` keeps the **one-Alembic-migration-PR-at-a-time** rule for Postgres `schema.py` / `migrations/`.
