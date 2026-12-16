---
title: Concept 05 - Machine login (M2M)
concept_number: 5
part: A
day: Day 1 - Wed 2 Dec
status: passed
arad_tasks:
  - B10
  - B2
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 05 — Machine login (M2M)

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part A (Day 1 - Wed 2 Dec)**
> **Previous:** [[Concept 04 - The BFF session]] · **Next:** [[Concept 06 - The token check in every API pod]]
>
> **By the end of Concept 5, you can:**
> 1. Explain the OAuth 2.0 **`client_credentials` flow** and when a machine uses it instead of a human BFF login.
> 2. Distinguish a **human JWT (`webflow`)** from a **machine JWT (`m2m`)**: the `uid` claim is present & non-null for humans, and **absent (or null)** for M2M.
> 3. Explain how **Backstage** calls the Accounts API (an Okta service client `hov-api-backstage-<env>` attached to `hov-api-accounts-readonly` granting `accounts:read`).
> 4. Explain why **M2M scopes come strictly from the client's Okta access policy** (no OpenFGA per-account check is made for M2M tokens at runtime).

---

## Step 1 — Plain-English Explanation & Visual Map

Not every caller is a human in a browser. Lambdas (like `ri-lambda`, `es-ingestion-lambda`), partner tools (like **Backstage**), and CI pipelines have no browser and no Maria typing a password. They use the OAuth 2.0 **`client_credentials`** flow (**M2M — Machine-to-Machine**):

1. **Credentials from Secrets Manager:** Each M2M service has its own Okta `service` app (provisioned by Terraform) whose `CLIENT_ID`, `CLIENT_SECRET`, `ISSUER_URL`, and `TOKEN_URL` live in AWS Secrets Manager at `/hov/api/v1/<key>`.
2. **Direct Token Request (`POST <issuer>/v1/token`):** The service sends HTTP Basic auth (`-u CLIENT_ID:CLIENT_SECRET`) + `grant_type=client_credentials&scope=...`. There is **no** browser redirect, **no** PKCE, **no** BFF, and **no** `refresh_token` — the machine caches the token until shortly before `expires_in` (~1h) and requests a fresh one.
3. **Least-Privilege by Okta Policy (Not OpenFGA):** Okta checks the client's **access policy profile** (e.g., Backstage → `hov-api-accounts-readonly` → `["accounts:read"]`). If Backstage asks for `accounts:write`, Okta rejects it with `invalid_scope`.
4. **How API Pods Tell Humans vs Machines Apart (`uid` claim):**
   - **Human (`webflow`):** JWT carries `uid` (present and non-null). API pod checks **both** Gate 1 (scope) and Gate 2 (OpenFGA account access).
   - **Machine (`m2m`):** JWT has **no `uid`** (`sub` is the client ID). API pod skips OpenFGA account lookup (`resolve_scope` returns unrestricted accounts), so **the Okta policy's scopes are the M2M client's entire boundary** (plus M2M-only / human-only endpoint guards).

```mermaid
sequenceDiagram
    autonumber
    participant M2M as "M2M Client (e.g. Backstage / Lambda / CI)"
    participant SM as "AWS Secrets Manager (/hov/api/v1/backstage)"
    participant OKTA as "Okta Auth Server (/v1/token)"
    participant API as "HOV Accounts API (/v1/accounts)"

    M2M->>SM: Read CLIENT_ID, CLIENT_SECRET, TOKEN_URL
    M2M->>OKTA: POST /v1/token (Basic Auth, grant_type=client_credentials, scope=accounts:read)
    Note over OKTA: Checks client's access policy profile<br/>(hov-api-accounts-readonly → only accounts:read)
    OKTA-->>M2M: Access Token JWT (NO uid claim, NO refresh_token, scp=["accounts:read"])
    M2M->>API: GET /v1/accounts?limit=5 (Authorization: Bearer JWT)
    Note over API: jwt_validator._detect_flow: uid is None → "m2m"<br/>Gate 1: require_scope(["accounts:read"]) PASS<br/>Gate 2: M2M skips OpenFGA account restriction
    API-->>M2M: 200 OK (paginated accounts)

```

> [!abstract] 1-Line Jargon Glossary
> - **`client_credentials`:** OAuth 2.0 grant where an application authenticates directly with `client_id` + `client_secret` (no human user involved).
> - **M2M (Machine-to-Machine):** Non-human caller (Lambda, Backstage, CI, MCP server) calling APIs directly with a Bearer JWT rather than through the BFF.
> - **`uid` claim:** Okta user-ID claim present in human (`webflow`) access tokens and absent in M2M tokens — HOV's switch between OpenFGA-scoped and scope-only authz.
> - **`cid` claim:** Okta Client ID claim identifying which OAuth app minted the token (for M2M, `sub` equals `cid`).
> - **M2M Parity (ADR-004):** Policy that M2M service roles (`platform_app_reader` / `platform_app_writer`) in the FGA model should cover every resource type uniformly rather than forcing scripts to impersonate human admins.

---

## Step 2 — HOV's Code & Docs (`file:line`)

### 2.1 Principals & `uid` Flow Detection
> [!example] `src/backend/services/auth/jwt_validator.py:62-70` & `docs/reference/authentication.md:40-56`
> ```python
> def _detect_flow(payload: dict) -> str:
>     uid = payload.get("uid")
>     if uid is not None:
>         return "webflow"
>     return "m2m"
> ```
> - `authentication.md:42`: *"The token's `uid` claim decides the flow: present and non-null means `webflow` (a human signed in via Okta), absent means `m2m` (client credentials). The subject (`sub`) is the principal id used for OpenFGA lookups and audit."*
> - `authentication.md:46`: *"M2M application — Token without `uid` — Unrestricted: no OpenFGA lookup is made for M2M tokens — Enforced; scopes come only from the Okta access policy of the client."*

### 2.2 Backstage M2M Client in Terraform (`infra/terraform/locals.tf:91-94, 191-195`)
```hcl
"hov-api-accounts-readonly" = {
  description = "HOV API Clients that can read accounts only. Managed by HOV-API Terraform. Do not edit manually."
  scopes      = ["accounts:read"]
}
...
backstage = {
  # Used by Backstage Team
  description   = "HOV API Backstage Client"
  access_policy = "hov-api-accounts-readonly"
}
```
- `hov_api_clients.tf:12-22, 72-118`: Turns `backstage` into Okta service app `hov-api-backstage-<env>`, attaches it to the `hov-api-accounts-readonly` Okta policy (`scope_whitelist = ["accounts:read"]`), and writes credentials to AWS Secrets Manager `/hov/api/v1/backstage`.

### 2.3 Getting & Caching M2M Tokens (`docs/reference/getting-started.md:12-150`)
- **`getting-started.md:67-93`:** Shows fetching `/hov/api/v1/m2mtest` from Secrets Manager, `POST`ing `grant_type=client_credentials&scope=accounts:read uhe:read` to `$ISSUER/v1/token`, caching until shortly before `expires_in` (~1h, because Okta rate-limits `/v1/token`), and handling `429`/`503` retries with `Retry-After` (`HovClient` at `:115-150`).
- **Rule (`:87-88`):** Request only the scopes the call needs; asking for a scope outside the client's Okta policy fails **at Okta** with `invalid_scope` (never reaches the API).

### 2.4 Why ADR-004 (`docs/decisions/adrs/004-m2m-parity.md`) Matters
- **Context (`:22-36`):** Originally `routine`, `subscription`, and `user_preference` excluded M2M roles in the OpenFGA model, which forced CI/maintenance jobs to either impersonate human admins or write straight to DynamoDB. **ADR-004** reversed that: `platform_app_writer` and `platform_app_reader` get uniform parity across FGA types so M2M tooling uses its own auditable identity.
- **Note the real-world nuance (`authentication.md:55`):** Even though those FGA relations exist in `.fga` files (tested in `core.fga.yaml`), at runtime `resolve_scope` treats every M2M token as unrestricted across accounts without calling OpenFGA — making Okta's access policy scopes the true M2M security boundary!

---

## Step 3 — Hands-On Exercise: Decode & Diff Sample Human vs M2M JWTs

*(These are **sample/unsigned fake JWTs** shaped exactly like HOV's Okta tokens for local decoding practice.)*

### 3.1 Sample Tokens
- **`HUMAN_JWT` (`webflow`):**
  ```text
  eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6InNhbXBsZS1rZXktMSJ9.eyJzdWIiOiJJMzU1ODJAdmVyaXNrLmNvbSIsInVpZCI6IjAwdTEyMzQ1Njc4OWFiY2RlZiIsImlzcyI6Imh0dHBzOi8vdmVyaXNrLm9rdGFwcmV2aWV3LmNvbS9vYXV0aDIvYXVzMTIzZGV2IiwiYXVkIjoiYXBpOi8vZGVmYXVsdCIsImNpZCI6IjBvYV9uZXh1c19wb3J0YWxfZGV2Iiwic2NwIjpbIm9wZW5pZCIsInByb2ZpbGUiLCJlbWFpbCIsIm9mZmxpbmVfYWNjZXNzIiwiYWNjb3VudHM6cmVhZCIsInVoZTpyZWFkIl0sImlhdCI6MTc5NjYwMDAwMCwiZXhwIjoxNzk2NjAzNjAwfQ.FAKE_SIG
  ```
- **`M2M_JWT` (`m2m` — e.g. `backstage`):**
  ```text
  eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6InNhbXBsZS1rZXktMSJ9.eyJzdWIiOiIwb2FfYmFja3N0YWdlX20ybV9kZXYiLCJpc3MiOiJodHRwczovL3Zlcmlzay5va3RhcHJldmlldy5jb20vb2F1dGgyL2F1czEyM2RldiIsImF1ZCI6ImFwaTovL2RlZmF1bHQiLCJjaWQiOiIwb2FfYmFja3N0YWdlX20ybV9kZXYiLCJzY3AiOlsiYWNjb3VudHM6cmVhZCJdLCJpYXQiOjE3OTY2MDAwMDAsImV4cCI6MTc5NjYwMzYwMH0.FAKE_SIG
  ```

### 3.2 PowerShell Command to Decode Both with Python `base64`
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
$HUMAN = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6InNhbXBsZS1rZXktMSJ9.eyJzdWIiOiJJMzU1ODJAdmVyaXNrLmNvbSIsInVpZCI6IjAwdTEyMzQ1Njc4OWFiY2RlZiIsImlzcyI6Imh0dHBzOi8vdmVyaXNrLm9rdGFwcmV2aWV3LmNvbS9vYXV0aDIvYXVzMTIzZGV2IiwiYXVkIjoiYXBpOi8vZGVmYXVsdCIsImNpZCI6IjBvYV9uZXh1c19wb3J0YWxfZGV2Iiwic2NwIjpbIm9wZW5pZCIsInByb2ZpbGUiLCJlbWFpbCIsIm9mZmxpbmVfYWNjZXNzIiwiYWNjb3VudHM6cmVhZCIsInVoZTpyZWFkIl0sImlhdCI6MTc5NjYwMDAwMCwiZXhwIjoxNzk2NjAzNjAwfQ.FAKE_SIG"
$M2M   = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6InNhbXBsZS1rZXktMSJ9.eyJzdWIiOiIwb2FfYmFja3N0YWdlX20ybV9kZXYiLCJpc3MiOiJodHRwczovL3Zlcmlzay5va3RhcHJldmlldy5jb20vb2F1dGgyL2F1czEyM2RldiIsImF1ZCI6ImFwaTovL2RlZmF1bHQiLCJjaWQiOiIwb2FfYmFja3N0YWdlX20ybV9kZXYiLCJzY3AiOlsiYWNjb3VudHM6cmVhZCJdLCJpYXQiOjE3OTY2MDAwMDAsImV4cCI6MTc5NjYwMzYwMH0.FAKE_SIG"
uv run python -c "from bff.service import decode_jwt_claims; import json; print('HUMAN:', json.dumps(decode_jwt_claims('$HUMAN'), indent=2)); print('M2M:', json.dumps(decode_jwt_claims('$M2M'), indent=2))"
```

### 3.3 Every Claim Difference Between Human (`webflow`) and M2M (`m2m`)
| Claim | Human (`webflow`) | M2M (`m2m`) | Why It Differs |
|---|---|---|---|
| **`uid`** | **Present & non-null** (e.g. `"00u123456789abcdef"`) | **Absent** (or `null`) | `jwt_validator._detect_flow` checks `uid is not None` to classify `"webflow"` vs `"m2m"` |
| **`sub`** | Human principal ID (`"I35582@verisk.com"`) | Okta `client_id` (`"0oa_backstage_m2m_dev"`, matches `cid`) | Used for OpenFGA lookups (humans) and audit `actor_id` |
| **`cid`** | Portal SPA client ID (`"0oa_nexus_portal_dev"`) | M2M service app client ID (`"0oa_backstage_m2m_dev"`) | Identifies which Okta OAuth app requested the token |
| **`scp`** | Includes OIDC scopes (`openid`, `profile`, `email`, `offline_access`) + role-tiered API scopes | Only API scopes allowed by the client's Okta policy (e.g. `["accounts:read"]`); no `offline_access` | M2M has no user identity/profile and never uses refresh tokens |
| **`iss`, `aud`, `iat`, `exp`** | Same structure (`iss` + `aud` validated by every API pod) | Same structure (`iss` + `aud` validated by every API pod) | Both are minted by the same Okta authorization server |

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Guardrails on M2M Tokens
> 1. **If M2M skips OpenFGA account lookup, what stops Backstage from calling `POST /v1/uhe/events` or deleting accounts?**
>    Two layers: (a) Okta access policy only grants `accounts:read` to `backstage`, so Okta refuses any other scope; (b) sensitive ingestion endpoints (`POST /v1/uhe/events`, `POST /v1/ri/reservations`, `POST /v1/es/resources`) add `validate_write_is_machine_only`, while human-only actions (`PATCH /v1/accounts/{id}` with `access_approvers`) enforce `validate_write_is_human_only` (`authentication.md:177-193`) — even platform admins cannot bypass principal-kind checks!
> 2. **What about `uid: null` (`test_jwt_validator.py:10`)?**
>    `jwt_validator._detect_flow` explicitly checks `if uid is not None:` — so a JSON payload with `"uid": null` is treated as **`"m2m"`**, not `"webflow"`.


### 4.1 Self-Contained Background Primer (Decoded JWT Payloads & HTTP Basic M2M Exchange)

- **Side-by-Side Decoded JWT Payloads (Exactly What HOV's Pods Inspect):**
  - **Human (`webflow`) Payload:**
    ```json
    {
      "sub": "I35582@verisk.com",
      "uid": "00u123456789abcdef",
      "iss": "https://verisk.oktapreview.com/oauth2/aus123dev",
      "aud": "api://default",
      "cid": "0oa_nexus_portal_dev",
      "scp": ["openid", "profile", "email", "offline_access", "accounts:read", "uhe:read"]
    }
    ```
  - **Machine (`m2m`) Payload (`backstage`):**
    ```json
    {
      "sub": "0oa_backstage_m2m_dev",
      "iss": "https://verisk.oktapreview.com/oauth2/aus123dev",
      "aud": "api://default",
      "cid": "0oa_backstage_m2m_dev",
      "scp": ["accounts:read"]
    }
    ```
- **How `client_credentials` Works Over HTTP:** Unlike human PKCE, an M2M service sends one direct server-to-server `POST $ISSUER/v1/token` with header `Authorization: Basic BASE64(client_id:client_secret)` and form body `grant_type=client_credentials&scope=accounts:read`. There is no user login screen and **no `refresh_token`** — when the ~1h access token expires, the client repeats `/v1/token` (and caches the token in memory so Okta isn't rate-limited!).
- **Why Missing `uid` Signals Machine Traffic:** Because Okta creates human tokens from an Okta user record (`uid` populated) and M2M tokens solely from an OAuth app (`uid` omitted/`None`), checking `payload.get("uid") is not None` cleanly splits `webflow` (OpenFGA account checks apply) from `m2m` (Okta policy `scp` + M2M-only guards apply).

---

## Step 5 — Concept 05 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/services/auth/jwt_validator.py:66-70`, how does an HOV API pod tell a human token from an M2M token?**
   - A) It checks whether `aud` equals `api://m2m`
   - B) It inspects `payload.get("uid")`: present and non-null means `"webflow"`, absent or `None` means `"m2m"`
   - C) It queries OpenFGA for the `cid` claim
   - D) It checks whether `scp` contains `"openid"`

2. **How does Backstage read account data from the HOV Accounts API (`infra/terraform/locals.tf:91-94, 191-195`)?**
   - A) A Backstage developer signs in manually via the BFF and shares their `bff.sid` cookie
   - B) Backstage uses an M2M Okta service app (`backstage`) attached to profile `"hov-api-accounts-readonly"`, which grants only `["accounts:read"]` via `client_credentials`
   - C) Backstage connects directly to HOV's DynamoDB table without Okta
   - D) Backstage uses `m2mtest` with all scopes

3. **Why do M2M scopes come strictly from the client's Okta access policy (unlike humans, whose real authority is OpenFGA)?**
   - A) Because M2M tokens do not support `Authorization: Bearer` headers
   - B) Because `resolve_scope` skips OpenFGA account restriction for M2M callers, making the client's Okta-issued scopes its primary access boundary
   - C) Because Okta cannot validate JWT signatures for M2M clients
   - D) Because M2M tokens always include `refresh_token`

4. **Why should an M2M caller cache its `client_credentials` access token until shortly before `expires_in` (`docs/reference/getting-started.md:89-90`)?**
   - A) Okta rate-limits the `/v1/token` endpoint, and `client_credentials` returns no `refresh_token` anyway
   - B) Tokens become invalid after a single HTTP GET request
   - C) Redis refuses to cache M2M tokens on the API pod
   - D) Okta rotates the `client_secret` on every `/v1/token` call

5. **What problem did ADR-004 (`docs/decisions/adrs/004-m2m-parity.md`) solve in HOV's authorization design?**
   - A) It removed all M2M tokens in favor of browser cookies
   - B) It established M2M parity (`platform_app_reader` / `platform_app_writer`) across FGA resource types so automation/CI stops impersonating human admins or bypassing the API
   - C) It enabled `DISABLE_AUTH=true` in production
   - D) It allowed human users to share `client_credentials` secrets

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **5/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:** None
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Item `B10`, plus `B7` & `B1`)
- **Current ARAD MCP (`api/app/mcp_server.py:1-60` & `docs/ASSUMPTIONS.md:78-88`):**
  - Runs **stdio locally only**, taking `MCP_USER_EMAIL` from the environment with **no network transport and no authentication** (`ASSUMPTIONS.md:82-83`: *"Whoever starts the process chooses the user. A shared server would need identity (for example OIDC) before it is safe."*).
- **Target ARAD (`REWORK.md:136, 220` — `B10`, Nawaz in Sprint 1):**
  - The **ARAD MCP server, Backstage, and CI** will call ARAD API pods directly over HTTP using Okta **`client_credentials` M2M tokens** (no `uid` claim, scoped by Okta access policy in `P1`, validated by the API pod's JWT + `require_scope` middleware in `B2`/`B4`).
- **Heads-up for Vishal (`B2`, `B4`, `B7`):**
  - In **`B2`** (JWT validation in API pods), make sure your JWT validator detects `uid` → `"webflow"` vs `"m2m"`, so `B10` (M2M clients) works seamlessly on the same API pods!
  - Note the distinction: in **`B7` (Vishal, Backstage adapter)**, *ARAD* reads Backstage's catalog (`D4`), whereas if *Backstage* (or CI / MCP) reads *ARAD's* APIs, it uses an M2M client (`B10`).

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` Updates Identified After Concept 5
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L114-L146):**
>    - Lines 114–146 document `api/app/mcp_server.py` as stdio-only via `MCP_USER_EMAIL` with no authentication. Schedule update in Sprint 1 (`B10`) when MCP moves into `services/mcp` and calls the API with M2M `client_credentials` tokens.
> 2. **[`docs/ASSUMPTIONS.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/docs/ASSUMPTIONS.md#L78-L88):**
>    - Lines 82–83 explicitly note *"Stdio and local only... A shared server would need identity (for example OIDC) before it is safe."* Update once `B10` implements M2M OIDC client credentials for MCP + CI + Backstage.
> 3. **Nawaz Sync Question (`B10` vs `B4`):**
>    - In HOV, M2M tokens bypass OpenFGA per-account scoping (`unrestricted`, scope-only). Confirm with Nawaz whether ARAD's M2M clients (`MCP`, `CI`, `Backstage`) should be scope-only like HOV or bound to an FGA relation (and note `REWORK.md:175` renames HOV's `application` type or keeps `arad_app` distinct from M2M clients).
