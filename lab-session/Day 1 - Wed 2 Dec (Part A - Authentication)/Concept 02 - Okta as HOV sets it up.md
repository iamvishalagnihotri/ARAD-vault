---
title: Concept 02 - Okta as HOV sets it up
concept_number: 2
part: A
day: Day 1 - Wed 2 Dec
status: passed
arad_tasks:
  - P1
  - B2
  - B9
  - B10
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 02 — Okta as HOV sets it up

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part A (Day 1 - Wed 2 Dec)**
> **Previous:** [[Concept 01 - The map]] · **Next:** [[Concept 03 - Human login through the BFF]]
>
> **By the end of Concept 2, you can:**
> 1. Explain an **Okta org**, an **authorization server**, **issuer (`iss`)** and **audience (`aud`)**, and why dev/QA use `verisk.oktapreview.com` while prod uses `verisk.okta.com`.
> 2. Explain **scopes**, the **scope catalogue**, and **access policy profiles** (controlling which client may request which scopes).
> 3. Explain the **Nexus portal group** as the coarse *"may you sign in at all?"* authentication gate (**ADR-038**).
> 4. Explain why all Okta clients, scopes, and policies live in **Terraform** and must never be edited by hand.

---

## Step 1 — Plain-English Explanation & Visual Map

Before Maria or a background Lambda can call any HOV API, **Okta** must decide *whether* they are allowed to get a token and *which scopes* that token may carry.

Think of Okta as a building with three security layers:
1. **Okta Org (the building):** Verisk maintains two separate Okta organizations:
   - `verisk.oktapreview.com` (Okta's sandbox/preview org) for **Dev and QA** — so test users, test clients, and experiments never touch production identities.
   - `verisk.okta.com` for **Prod** — isolated live Verisk workforce identities.
2. **Authorization Server (the badge desk):** Inside each org, HOV uses a custom authorization server named `Verisk Cloud Services (Dev|QA|Prod)`. It stamps two critical claims onto every JWT access token:
   - **`iss` (Issuer):** The auth server URL that minted the token (e.g., `https://verisk.oktapreview.com/oauth2/<id>`).
   - **`aud` (Audience):** Who the token is intended for — `api://default` in Dev/QA and `api://veriskcloudservices` in Prod. Every API pod rejects tokens whose `iss` or `aud` doesn't match its environment.
3. **Clients, Groups & Access Policies (who gets which badge):**
   - **Humans (`Nexus HOV Portal` browser app):** Must belong to the environment's **Nexus portal group** (`HOV-Dev-Nexus-Portal`, `HOV-QA-Nexus-Portal`, or `HOV-Nexus` in Prod). That group is a coarse **on/off login gate** (ADR-038). Once inside, Okta allows the portal app to request all HOV scopes — because for humans, **OpenFGA** (not Okta) decides per-account permissions.
   - **Machines / M2M (`hov-api-<key>-<env>` service apps):** No user group; instead each M2M app is attached to an **access policy profile** (like `hov-api-accounts-readonly` → `["accounts:read"]`). Asking Okta for a scope outside your profile fails immediately at `/v1/token` with `invalid_scope`.
   - **Everything is Terraform-managed:** Creating or editing clients manually in the Okta UI causes configuration drift (overwritten on next `terraform apply`) and bypasses secret provisioning in AWS Secrets Manager.

```mermaid
flowchart TB
    subgraph ORG["Okta Org (Dev/QA: verisk.oktapreview.com · Prod: verisk.okta.com)"]
        AS["Custom Auth Server: Verisk Cloud Services (Dev/QA/Prod)<br/>iss = https://.../oauth2/&lt;id&gt; · aud = api://default (dev/qa) | api://veriskcloudservices (prod)"]
        SC["Scopes Catalogue (local.scopes + system_scopes + servicenow)"]
        AS --> SC

        subgraph HUMAN["Human Gate (Nexus HOV Portal — browser + PKCE)"]
            GRP["group_whitelist: HOV-Dev-Nexus-Portal / HOV-QA-Nexus-Portal / HOV-Nexus"]
            HPOL["Policy: nexus-hov-portal -> scope_whitelist = all_scope_names"]
            GRP --> HPOL
        end

        subgraph M2M["Machine Gate (M2M service apps — client_credentials)"]
            MPOL["Policy per profile (e.g. hov-api-accounts-readonly)"]
            MRULE["scope_whitelist = ['accounts:read'] (least privilege!)"]
            MPOL --> MRULE
        end

        AS --> HUMAN
        AS --> M2M
    end

    TF["Terraform (infra/terraform/hov_api_clients.tf + locals.tf)"] -->|"Manages scopes, apps, policies & rules"| ORG
    TF -->|"Writes CLIENT_ID, CLIENT_SECRET, ISSUER_URL, TOKEN_URL"| SM["AWS Secrets Manager (/hov/api/v1/&lt;key&gt;)"]
```

> [!abstract] 1-Line Jargon Glossary
> - **Okta Org:** The top-level tenant (`verisk.oktapreview.com` for dev/QA, `verisk.okta.com` for prod) holding users, groups, and apps.
> - **Authorization Server:** The OAuth2/OIDC engine inside an Okta org that defines scopes, policies, and mints JWTs.
> - **Issuer (`iss`):** URL identifying the exact authorization server that signed the JWT.
> - **Audience (`aud`):** Target resource identifier the JWT is valid for (`api://default` in dev/QA; `api://veriskcloudservices` in prod).
> - **Scope (`scp`):** Action-level capability string (e.g. `accounts:read`, `uhe:write`) requested in a token and checked at Gate 1.
> - **Access Policy / Rule:** Okta rule binding a client (and optionally a user group + grant type) to the exact scopes it is allowed to mint.
> - **Nexus Portal Group:** The single Okta group (`HOV-*-Nexus-Portal` / `HOV-Nexus`) controlling whether a human can log into Nexus at all.

---

## Step 2 — HOV's Code & Docs (`file:line`)

### 2.1 Environments, Auth Server & Never-Edit-Manually Note
> [!example] `infra/terraform/config/environments.yaml:1-37` & `infra/terraform/providers.tf:18-43`
> - `dev` & `qa` use `org_name = "verisk"`, `base_url = "oktapreview.com"`; `prod` uses `base_url = "okta.com"`.
> - `providers.tf:41-43` looks up `data "okta_auth_server" "vcs" { name = local.auth_server_name }` where `locals.tf:3,5` builds `"Verisk Cloud Services (Dev|QA|Prod)"`.
> - `locals.tf:8`: `tf_client_admin_note = "Managed by HOV-API Terraform — https://github.com/Verisk-HOV/hov-apis/tree/main/infra/terraform. Do not edit manually."`

### 2.2 Portal Envs, Policy Profiles, M2M Clients & Scope Catalogue (`infra/terraform/locals.tf`)
- **Portal Redirects & Coarse Gate Groups (`locals.tf:17-60`):**
  - `dev` → `okta_group_name = "HOV-Dev-Nexus-Portal"` (`:31`), callbacks include `localhost:3000`, Postman, `bff-dev.hov.verisk.com/auth/callback`
  - `qa` → `okta_group_name = "HOV-QA-Nexus-Portal"` (`:46`)
  - `prod` → `okta_group_name = "HOV-Nexus"` (`:58`)
- **Access Policy Profiles (`locals.tf:86-133`):** Reusable scope bundles, e.g.:
  ```hcl
  "hov-api-accounts-readonly" = {
    description = "HOV API Clients that can read accounts only. Managed by HOV-API Terraform. Do not edit manually."
    scopes      = ["accounts:read"]
  }
  ```
- **M2M Clients Map (`locals.tf:139-206`):** Maps client keys to descriptions and a profile key (e.g., `backstage` at `:191-195` uses `"hov-api-accounts-readonly"`, `es-ingestion-lambda` at `:140-145` uses `"hov-api-es-write"`).
- **Reverse Map `clients_by_profile` (`locals.tf:209-213`):** Groups clients by profile and skips empty profiles so Terraform doesn't create orphaned Okta policies.
- **Scopes (`locals.tf:216-289`):**
  - `local.scopes` (`:216-263`): 47 custom HOV scopes (`accounts:read`, `lifecycle:write`, `uhe:write`, etc.).
  - `local.servicenow_orion_scopes` (`:267-271`): 3 ServiceNow scopes (`vcs.servicenow.*`) managed externally, included only in policies.
  - `local.system_scopes` (`:276-284`): 7 OIDC scopes (`openid`, `profile`, `email`, `address`, `phone`, `offline_access`, `device_sso`) — **not** created with `okta_auth_server_scope` because Okta pre-defines them.
  - `local.all_scope_names` (`:288`): `concat(keys(local.scopes), local.system_scopes, local.servicenow_orion_scopes)`.

### 2.3 Terraform Resources (`infra/terraform/hov_api_clients.tf`)
- `okta_auth_server_scope.scopes` (`:2-9`): Attaches `local.scopes` to `data.okta_auth_server.vcs.id`.
- `okta_app_oauth.apis` (`:12-22`): Creates one `type = "service"` Okta app per `local.apis` entry with `grant_types = ["client_credentials"]` and `token_endpoint_auth_method = "client_secret_basic"`.
- `aws_cloudformation_stack.secrets` (`:25-69`) + `aws_secretsmanager_secret_version.apis` (`:105-118`): Automatically creates `/hov/api/v1/<key>` Secrets Manager secrets populated with `CLIENT_ID`, `CLIENT_SECRET`, `ISSUER_URL`, `TOKEN_URL`.
- `okta_auth_server_policy.apis` & `okta_auth_server_policy_rule.apis` (`:72-102`): Creates 1 Okta policy + rule per active profile, pinning `client_whitelist` and `scope_whitelist` (`ignore_changes = [priority]` because Okta renumbers priorities).
- `m2mtest` (`:122-173`): Created **only when `local.is_nonprod`** (`dev`/`qa`), granted `local.all_scope_names`.
- `okta_app_oauth.nexus_portal` (`:182-205`): `type = "browser"`, `pkce_required = true`, `token_endpoint_auth_method = "none"`, `refresh_token_rotation = "ROTATE"`, `refresh_token_leeway = 30`, `wildcard_redirect = "DISABLED"`.
- `okta_auth_server_policy_rule.nexus_portal` (`:219-233`):
  ```hcl
  grant_type_whitelist         = ["authorization_code"]
  group_whitelist              = [data.okta_group.nexus_portal.id]
  scope_whitelist              = local.all_scope_names
  refresh_token_window_minutes = 480   # 8h idle window matching BFF SESSION_MAX_AGE
  ```

### 2.4 Docs & ADR-038
- **`docs/reference/getting-started.md:29-93`:** Explains never editing Okta by hand (drift on next apply), the 3-step M2M provisioning flow, `verisk.oktapreview.com` (`api://default`) vs `verisk.okta.com` (`api://veriskcloudservices`), and `invalid_scope` rejection at Okta when requesting a disallowed scope.
- **`docs/reference/authentication.md:115, 119-175`:** Documents the **41 enforced scopes** (plus scopes defined in Okta Terraform but not enforced like `accounts:admin`, `accounts:search`, `groups`, and two EI scopes enforced in code but missing from `locals.tf`!).
- **`docs/decisions/adrs/038-okta-nexus-group-provisioning.md:18-62`:** Explains the two layers — coarse Okta group (`HOV-QA-Nexus-Portal` = *"may you log in at all?"*) vs fine-grained OpenFGA tuples (*"which accounts may you touch?"*), and why ADR-038 automates adding/removing users in that Okta group during grant/offboard.

---

## Step 3 — Hands-On Exercise & Verified Findings

From `HOV_LAB.md`, find these three things in `hov-apis`:

### 3.1 Verification Command (Optional PowerShell Check)
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis"
Select-String -Path "infra\terraform\hov_api_clients.tf" -Pattern "scope_whitelist|group_whitelist"
Select-String -Path "infra\terraform\locals.tf" -Pattern "okta_group_name|hov-api-accounts-readonly|all_scope_names"
```

### 3.2 Answers Found Directly in HOV's Files
1. **What scopes may the Nexus portal app request?**
   - `hov_api_clients.tf:226` sets `scope_whitelist = local.all_scope_names`.
   - `locals.tf:288` defines `all_scope_names = concat(keys(local.scopes), local.system_scopes, local.servicenow_orion_scopes)` — i.e., **all 47 custom HOV scopes** in `local.scopes` + **7 native OIDC `system_scopes`** (`openid`, `profile`, `email`, `address`, `phone`, `offline_access`, `device_sso`) + **3 `servicenow_orion_scopes`** (`vcs.servicenow.*`).
   - *Why?* Okta does not tier scopes per human user; OpenFGA (Gate 2) enforces real per-account permissions for humans (`authentication.md:115`).

2. **Which Okta group must a user be in to sign in to Nexus?**
   - Enforced by `group_whitelist = [data.okta_group.nexus_portal.id]` (`hov_api_clients.tf:225`):
     - **Dev:** `HOV-Dev-Nexus-Portal` (`locals.tf:31`)
     - **QA:** `HOV-QA-Nexus-Portal` (`locals.tf:46`, ID `00g2g4ue2cuJcgdTu0h8` in `ADR-038:25`)
     - **Prod:** `HOV-Nexus` (`locals.tf:58`)

3. **What Terraform change is needed to give a new M2M client `accounts:read`?**
   - The profile `"hov-api-accounts-readonly"` **already exists** in `locals.tf:91-94` (`scopes = ["accounts:read"]`).
   - So you add **one entry** to `local.apis` in `infra/terraform/locals.tf` (just like `backstage` at `:191-195`):
     ```hcl
     my-client = {
       description   = "HOV API My Client"
       access_policy = "hov-api-accounts-readonly"
     }
     ```
   - Terraform automatically creates the Okta service app (`hov-api-my-client-<env>`), adds it to the `hov-api-accounts-readonly` Okta policy `client_whitelist`, and provisions AWS Secrets Manager secret `/hov/api/v1/my-client`.

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Details & Gotchas in HOV's Okta Setup
> 1. **Why is `nexus_portal` in Terraform configured as `type = "browser"` with `token_endpoint_auth_method = "none"` and `pkce_required = true`, even though the BFF runs on the server?**
>    Originally the SPA talked directly to Okta (`redirect_uris` still list `/login/callback` alongside `/auth/callback`), and when HOV moved login into the BFF, it kept the public PKCE Okta client (so there's no client secret on the portal app, and `refresh_token_rotation = "ROTATE"` is enabled). Notice in `ARAD`, Cognito used a confidential client (`generate_secret = true`) — Bhuvan (`P1`) and Vishal (`B2`) should align on whether ARAD's Okta portal client is PKCE public (`none`) or confidential!
> 2. **Notice `locals.tf` vs `authentication.md` drift:**
>    `authentication.md:173` points out that `employee_index:read` and `hov.users:read` are enforced in Python backend code, yet are **missing** from `local.scopes` in `infra/terraform/locals.tf`! Meanwhile 7 scopes (`accounts:admin`, `accounts:search`, `audit:admin`, `bugi:admin`, `uhe:admin`, `baseami:search`, `groups`) are in Okta Terraform but never checked by any backend route. Lesson for ARAD: keep Terraform `scopes` and FastAPI `require_scope(...)` strictly in sync!



### 4.1 Self-Contained Background Primer (OAuth 2.0, OIDC, JWTs & Terraform)

- **OAuth 2.0 vs OpenID Connect (OIDC) vs Okta:**
  - **OAuth 2.0** is an *authorization* framework for issuing scoped **Access Tokens** (`access_token`).
  - **OIDC** layers user *authentication* (identity) on top of OAuth 2.0, adding the `openid` scope and an **`id_token`** carrying who signed in (`email`, `name`, `sub`).
  - **Okta Org vs Authorization Server:** One Okta org (`verisk.oktapreview.com` for Dev/QA, `verisk.okta.com` for Prod) can host multiple Authorization Servers. Each server defines its own **`iss` (Issuer URL)**, **`aud` (Audience string)**, custom scopes, and signing keys (`JWKS`).
- **JWT (`Header.Payload.Signature`) Structure:** Three Base64URL strings joined by `.`:
  - **Header:** `{"alg": "RS256", "kid": "..."}` — declares RSA SHA-256 signing and which public key ID (`kid`) verifies it.
  - **Payload (Claims):** JSON map containing `iss`, `aud`, `sub` (subject), `exp` (expiry epoch), `scp` (granted scopes), `uid` (human user ID, absent on M2M tokens). Base64URL is *encoding, not encryption* — anyone holding a JWT can read its claims, while only Okta's private key can forge a valid signature.
  - **Why Prod `aud` ≠ Dev/QA `aud`:** Checking `iss` + `aud` inside every pod stops a Dev token from ever being accepted by Prod pods.
- **How Terraform (`locals.tf` + `data` + `resource`) Works:** `data` blocks *look up* existing Okta objects (like `data.okta_auth_server.vcs`), `locals` declare reusable DRY maps (`local.scopes`, `local.access_policy_profiles`, `local.apis`), and `resource` blocks create/sync Okta apps, policies, and AWS Secrets Manager secrets declaratively so manual Okta UI clicks can never cause untracked drift.

---

## Step 5 — Concept 02 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `docs/reference/getting-started.md` §3 and `infra/terraform/config/environments.yaml`, why do HOV's dev and QA environments use `verisk.oktapreview.com` with audience `api://default`, while prod uses `verisk.okta.com` with `api://veriskcloudservices`?**
   - A) `oktapreview.com` is only for M2M clients and does not support human logins
   - B) Dev and QA share Okta's non-prod preview org (`oktapreview.com`) so testing never affects the live production org (`okta.com`), and each API pod checks `OKTA_ISSUER` and `EXPECTED_AUDIENCE` so tokens from one environment cannot be replayed in another
   - C) `api://default` means authentication is disabled in dev and QA
   - D) Prod does not use an Okta authorization server

2. **According to `infra/terraform/hov_api_clients.tf` (`:219-226`) and `infra/terraform/locals.tf` (`:288`), which scopes is the `Nexus HOV Portal` app allowed to request from Okta?**
   - A) Only `openid`, `profile`, `email`
   - B) Only `accounts:read` and `flags:read`
   - C) `local.all_scope_names` (all custom HOV scopes in `local.scopes`, plus native `system_scopes` and `servicenow_orion_scopes`)
   - D) Only scopes matching the user's OpenFGA role, tiered by Okta

3. **What is the role of the Okta group (`HOV-Dev-Nexus-Portal` / `HOV-QA-Nexus-Portal` / `HOV-Nexus`) in `hov_api_clients.tf:225` and ADR-038?**
   - A) It grants platform admin privileges across all AWS accounts
   - B) It acts as a coarse authentication gate controlling whether a human user is allowed to sign in to the Nexus portal at all
   - C) It assigns read vs write permissions per AWS account
   - D) It is used exclusively by M2M Lambdas like `ri-lambda`

4. **Suppose a new M2M consumer only needs `accounts:read`. Looking at `infra/terraform/locals.tf` (`:91-94, 139-206`), what is the minimal Terraform change required?**
   - A) Create the app manually in the Okta Admin Console and add its secret to `.env`
   - B) Add a new `okta_auth_server_scope` and a new entry in `local.access_policy_profiles`
   - C) Add one entry to `local.apis` referencing the existing `"hov-api-accounts-readonly"` profile
   - D) Add the client to `local.nexus_portal_envs`

5. **What happens if an M2M client with profile `"hov-api-accounts-readonly"` sends `scope=accounts:read accounts:write` in its `client_credentials` request to Okta (`getting-started.md:87-88`)?**
   - A) Okta issues a token with `accounts:write` anyway and the API pod blocks it
   - B) Okta rejects the token request with `invalid_scope`
   - C) Okta automatically upgrades the client's access policy profile
   - D) Okta strips `accounts:write` silently and creates a human `uid` claim

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **5/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:** None
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`P1`, `B2`, `B9`, `B10`)
- **`P1` (Bhuvan, Terraform Okta):** ARAD replaces [infra/terraform/cognito/main.tf](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/infra/terraform/cognito/main.tf) with an Okta Integrator org managed via the `okta` Terraform provider (`clients`, `scopes`, `groups` claim, test users). Following HOV:
  - Never create Okta apps by hand in the UI.
  - Define an explicit `local.scopes` catalogue (e.g., `inventory:read`, `inventory:write`, `scanning:read`, `governance:read`, `governance:write`, `cost:read`, `portfolio:read`) and per-client `access_policy_profiles` for `B10` (MCP server, Backstage, CI).
  - Use a coarse portal login group (like `ARAD-Portal`) for who may sign in, while **OpenFGA (`B3`/`B4`)** replaces Cognito's 5 static role groups (`developer`, `manager`, `data_owner`, `platform_admin`, `leadership`).
- **`B2` (Vishal, BFF + Okta):** Your BFF will point to the Okta issuer/client provisioned by `P1`, validating `OKTA_ISSUER` and `EXPECTED_AUDIENCE` in API pods.
- **`B9` (Vishal, Manager from Okta profile):** Instead of `scripts/seed_users.py` hardcoding `manager_id`, the Okta profile holds the user's manager attribute read at sign-in.

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change

> [!warning] Actionable `.md` & Sync Items After Concept 2
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L18,L81) & [`PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/PLAN.md#L43,L86,L149):**
>    - Still state *"Okta is AWS Cognito"*, `infra/terraform/cognito/`, and `cognito:groups` role mapping. Update once `P1` + `B2` replace Cognito with `infra/terraform/okta/` (keeping Cognito only as a documented fallback until Okta works, per `REWORK.md:58`).
> 2. **[`docs/ASSUMPTIONS.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/docs/ASSUMPTIONS.md#L49,L55):**
>    - Line 49 (*"manager links are seeded"*) and Line 55 (*"Cognito stands in for Okta"*) become outdated as `P1`, `B2`, and `B9` land — update them to reflect Okta Integrator + profile manager attribute.
> 3. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L212,L219,L237,L273) — Alignment Check for Bhuvan & Nawaz:**
>    - **Client auth type (`P1` vs `B2`):** HOV's `nexus_portal` Okta client (`hov_api_clients.tf:184-191`) uses `type = "browser"` + `pkce_required = true` + `token_endpoint_auth_method = "none"` (no client secret), whereas ARAD's current Cognito client (`cognito/main.tf:54`) uses `generate_secret = true` (confidential client + PKCE). Confirm with Bhuvan & Nawaz which `P1` uses so `B2` (`bff/`) matches!
>    - **Manager Okta claim name (`B9`, `REWORK.md:273`):** `REWORK.md:273` flags *4.1/4.2 Okta groups and the manager attribute* as waiting on the manager. Ensure `P1` includes that custom claim/attribute in the Okta Integrator org so `B9` can read it at sign-in.
>    - **Scope catalogue sync (`B2` + `B10`):** Keep the custom scopes in Terraform (`P1`) strictly matched to FastAPI `require_scope(...)` in `B2`/`B10` (avoiding HOV's minor drift where `ei` scopes were missing from `locals.tf`).
