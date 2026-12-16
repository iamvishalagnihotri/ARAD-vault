---
title: Concept 11 - The frontend
concept_number: 11
part: C
day: Day 3 - Fri 4 Dec
status: passed
arad_tasks:
  - F1
  - F2
  - F3
  - F6
  - B1
  - B2
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 11 — The frontend

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part C (Day 3 - Fri 4 Dec)**
> **Previous:** [[Concept 10 - Controller, service, data]] · **Next:** [[Concept 12 - Cross-cutting concerns]]
>
> **By the end of Concept 11, you can:**
> 1. Explain how the **React SPA knows who Maria is** (`GET /auth/me` via `bffAuthClient`, zero tokens in JS) and how `RequireAuthAndRole` / `FeatureRoute` guard routes (**UX only**; the backend API enforces security!).
> 2. Contrast **TanStack Query** (server data, caching, refetching via `src/features/<feature>/api/`) vs **Redux Toolkit slices** (shared UI/session state, plus legacy slices migrating to Query).
> 3. Explain how **shadcn primitives (`src/ui/primitives/`)**, **composite patterns (`src/ui/patterns/`)**, **TanStack Table (`DataTable`)**, and **TanStack Form (`useAppForm` + `Form*`)** compose together.

---

## Step 1 — Plain-English Explanation & Visual Map

HOV's frontend (`src/frontend/`) is a strict TypeScript **React 19 + Vite** SPA built to keep tokens completely out of browser JavaScript:

1. **How the SPA Knows Who You Are (No Tokens in JS!):**
   - `BffAuthProvider` (`useBffAuth.tsx`) calls `GET /auth/me` through `bffAuthClient` (`shared/config/axios.ts`), sending only the `bff.sid` cookie (relative URLs `/auth/*`, `/api/*` so Vite proxy in dev or CloudFront in prod stays same-origin).
   - `authFromMe()` stores user claims (`sub`, `email`, `name`, `groups`), `role`, `account_roles`, and `is_infra_admin` — with **`accessToken: null`**!
   - `RequireAuthAndRole` checks `authState.isAuthenticated` and `allowedRoles` (rendering `<Forbidden />` in-place on role mismatch). **This is UX only** — an attacker editing JS in DevTools still hits Gate 1 + Gate 2 in the API pods.
2. **TanStack Query vs Redux Toolkit (ADR-021):**
   - **TanStack Query (`src/features/<feature>/api/`):** Owns **server data** (auto-caching, `staleTime`, background refetch). On the Accounts page, `useAccountStats` fetches `/accounts/stats`, `useAccountsSchema` fetches `/accounts/schema`, plus `useAccountRoles` & `useAccountWiz`.
   - **Redux Toolkit (`src/shared/store/`):** Owns shared client/session state (`userInfoSlice`, `flagsSlice`, `bannersSlice`, `notificationsSlice`, `preferencesSlice`), **plus legacy server-data slices** (`accountsSlice`, `giSlice`, `bugiSlice`) that predate TanStack Query and are gradually migrating (`AGENTS.md:67`). Note: `AccountManagement.tsx` uses *both* — TanStack Query for stats/schema/roles/wiz, and `accountsSlice` (`fetchAccountsPage`) for the paginated table rows!
3. **UI Stack (`ui/primitives/` → `ui/patterns/` → `features/`):**
   - **`src/ui/primitives/`:** Low-level Radix/shadcn building blocks (`table.tsx`, `button.tsx`, `input.tsx`, `field.tsx`, `skeleton.tsx`, `tabs.tsx`, etc.).
   - **`src/ui/patterns/`:** Reusable composite widgets like **`DataTable`** (wrapping `@tanstack/react-table` + `ui/primitives/table.tsx` with sorting, grouping, column visibility, pagination, resizing, row expansion) and **`FormInput`/`FormSelect`/`FormDatePicker`** (wrapping **TanStack Form** via `useAppForm`).

```mermaid
flowchart LR
    SPA["React 19 SPA<br/>(strict TS, Tailwind v4)"] -->|"GET /auth/me (cookie bff.sid)"| BFF["BFF Pod"]
    BFF -->|"claims, role, account_roles (accessToken: null)"| AUTH["BffAuthProvider + userInfoSlice"]
    AUTH --> GUARD["RequireAuthAndRole (UX only!)<br/>+ FeatureRoute (flagsSlice)"]
    GUARD --> PAGE["AccountManagement.tsx"]
    PAGE -->|"Server data (new): stats, schema, roles"| TQ["TanStack Query<br/>features/accounts/api/"]
    PAGE -->|"Server data (legacy): list rows"| RDX["Redux Toolkit<br/>accountsSlice (fetchAccountsPage)"]
    PAGE -->|"Shared UI/session state"| UI_RDX["Redux: userInfo, flags, banners, notifications, prefs"]
    PAGE -->|"Renders table"| DT["ui/patterns/DataTable<br/>(TanStack Table + ui/primitives/table)"]
    PAGE -->|"Create / Edit modals"| TF["TanStack Form<br/>(useAppForm + ui/patterns/form/)"]
```

> [!abstract] 1-Line Jargon Glossary
> - **`RequireAuthAndRole`:** React Router wrapper that redirects unauthenticated users or renders `<Forbidden />` for disallowed roles — **UX guard only** (API enforces real authz).
> - **TanStack Query:** Async server-state manager (`useQuery` hooks in `features/*/api/`) handling caching, `staleTime`, and refetching.
> - **Redux Toolkit (`makeStore`):** Central client store (`useAppSelector` / `useAppDispatch`) for shared UI/session state (and legacy data slices during migration).
> - **`ui/primitives/` vs `ui/patterns/`:** Atomic shadcn/Radix components (`button`, `table`, `field`) vs HOV-specific composites (`DataTable`, `StatusBadge`, `FormInput`).
> - **TanStack Table & TanStack Form:** Headless table state engine (`useReactTable` inside `DataTable.tsx`) and headless form state/validation engine (`useAppForm` + `Form*` fields).

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Auth Context & Route Guards (`useBffAuth.tsx`, `RequireAuthAndRole.tsx`, `RouterComp.tsx`)
- **`src/shared/hooks/useBffAuth.tsx:15-75`:** Calls `GET /auth/me` via `bffAuthClient` (`shared/config/axios.ts:24-35`, empty base URL so Vite proxy in dev and CloudFront in prod keep `bff.sid` same-origin). Notice `accessToken: null` (`:44, 73`).
- **`src/app/RequireAuthAndRole.tsx:16-49`:**
  - Pending → `<Spinner />` (`:24-35`).
  - Not authenticated → `<Navigate to="/" state={{ from: location }} replace />` (`:37-39`).
  - Role check → `if (allowedRoles && (role === null || !allowedRoles.includes(role))) return <Forbidden />` (`:44-46`) — fails closed on UI navigation.
- **`src/app/RouterComp.tsx:17-31, 36-143`:**
  - `FeatureRoute` gates routes on `state.flags.values[flag]` (failing closed to `<Navigate to="/" />` if disabled).
  - Pages like `Accounts` (`:58-61`) are `lazy(...)`-loaded with `<AccountManagementSkeleton />` Suspense fallbacks (`AGENTS.md:66`).

### 2.2 State Boundaries: TanStack Query vs Redux (`AGENTS.md`, `features/accounts/`, `shared/store/`)
- **`src/frontend/AGENTS.md:67`:** *"server data → TanStack Query hooks in `src/features/<feature>/api/` ... legacy server data still in Redux slices (`src/shared/store/feature/`) until each feature migrates; genuine shared client/UI state → Redux; UI-only state → local `useState`."*
- **TanStack Query in Accounts (`src/features/accounts/api/useAccountStats.ts:12-29`):**
  ```ts
  export function useAccountStats() {
    const query = useQuery({
      queryKey: accountStatsKeys.all,
      queryFn: async () => {
        const response = await mainClient.get("/accounts/stats", { params: { provider: "all" } });
        return accountStatsSchema.parse(response.data);
      },
      staleTime: 5 * 60_000,
    });
    ...
  ```
  *(Alongside `useAccountsSchema`, `useAccountRoles`, `useAccountWiz` in `features/accounts/api/`.)*
- **Redux Slices (`src/shared/store/index.ts:17-30`):**
  - `userInfoSlice.ts:76-101`: `setAuth` / `clearAuth` storing `authState` (`accessToken: null`) and `user` (`OktaClaims`) plus `suggestUsers` thunk.
  - `accountsSlice.ts:1-120+`: `fetchAccountsPage` thunk hitting `mainClient` (`/v1/accounts`) with per-provider lanes (`aws`, `gcp`, `azure`), pagination cursors, and local cache (`accounts_list_v4`).
  - Also shared UI/platform slices: `flags`, `banners`, `notifications`, `preferences`.

### 2.3 Primitives, `DataTable`, and TanStack Form (`AccountManagement.tsx`, `ui/patterns/`)
- **`src/features/accounts/AccountManagement.tsx:5, 377, 537, 1684`:**
  - Reads `useAccountsSchema()` (`:377`), `useAccountStats()` (`:537`), and dispatches/calls `fetchAccountsPage` (`:306, 316`).
  - Renders `<DataTable<Account> ... />` (`:1684`), which wraps `@tanstack/react-table` (`ui/patterns/DataTable.tsx:10-28`) over shadcn `Table`/`TableBody`/`TableCell`/`TableHeader`/`TableRow` (`ui/primitives/table.tsx`).
- **Forms (`NewAccount.tsx:9,316`, `EditAccount.tsx:35,411`, `ui/patterns/form/`):** Use `useAppForm` (TanStack Form) + `FormInput`, `FormSelect`, `FormDatePicker`, `FormSearchableSelect`, etc., built on `ui/primitives/field.tsx` and `input.tsx`.

---

## Step 3 — Hands-On Exercise, Commands & Findings

### 3.1 Run the Frontend Test Suite (`HOV_LAB.md`)
*(Note: `hov-apis\src\frontend\node_modules` is not installed yet — run `npm install` first in PowerShell, ~695 MB; also note CI's full 11-gate list in `AGENTS.md:32-44`.)*
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\frontend"
npm install
npm test
```
*(In Vitest interactive mode, press `q` to quit, or run `npx vitest run src/features/accounts` for a non-watch run.)*

### 3.2 Accounts Page Trace Answers (from HOV's Code)
1. **Which TanStack Query hooks fetch data on the Accounts page?**
   - `useAccountStats()` (`features/accounts/api/useAccountStats.ts`) → `/accounts/stats`
   - `useAccountsSchema()` (`features/accounts/api/useAccountsSchema.ts`) → `/accounts/schema`
   - Plus `useAccountRoles` & `useAccountWiz` in `features/accounts/api/`.
   - *(While the main paginated account rows in `AccountManagement.tsx:306, 316` still go through the legacy `fetchAccountsPage` helper in `accountsSlice.ts` until migrated per `AGENTS.md:67`!)*
2. **What goes into Redux?**
   - `userInfoSlice` (`authState` with `accessToken: null`, `user: OktaClaims`, `isAuthenticated`), `flags`, `banners`, `notifications`, `preferences`, plus legacy server slices like `accounts` (`accountsSlice.ts` rows, lanes, `next_token`).
3. **Which pattern & primitive draw the Accounts table?**
   - Pattern: `<DataTable<Account>>` (`src/ui/patterns/DataTable.tsx`, powered by `@tanstack/react-table`, `AccountManagement.tsx:1684`).
   - Primitives: `Table`, `TableHeader`, `TableBody`, `TableRow`, `TableCell` from `src/ui/primitives/table.tsx` (alongside `Button`, `Skeleton`, `Spinner`, `Checkbox`).

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Important Architecture Note for ARAD (`AGENTS.md:62, 67`)
> - **Why relative axios URLs (`BFF_BASE_URL = ""`) in `shared/config/axios.ts:24-26`?**
>   Because `bff.sid` is `SameSite=Lax` and `HttpOnly`. In dev, Vite proxies `/api`, `/auth`, `/ws` to `http://localhost:3001`; in prod, CloudFront serves the SPA and proxies `/api`/`/auth` to the internal BFF under the **exact same origin**. Hardcoding an internal BFF URL would break cookies cross-origin!
> - **No `console.log`, no raw `fetch`, no `localStorage` tokens** (`AGENTS.md:62, 72-73`).


### 4.1 Self-Contained Background Primer (Same-Origin BFF Proxy, Query vs Redux & Headless UI)

- **Why Relative URLs (`/auth/me`, `/api/accounts`) Keep Cookies Working Without CORS Pain:** Because `bff.sid` is marked `HttpOnly` + `SameSite=Lax`, calling `https://api-other-domain.com` directly from `http://localhost:5173` causes browsers to withhold cookies or require complex cross-site `SameSite=None` headers. Instead, `shared/config/axios.ts` sets `BFF_BASE_URL = ""` so:
  - In **local dev**, Vite's dev server intercepts `/api/*` and `/auth/*` on `localhost` and proxies them to the BFF (`localhost:3001`).
  - In **prod**, CloudFront routes `/api/*` and `/auth/*` on `nexus.hov.verisk.com` directly to the internal ALB/BFF under the **exact same origin**.
- **TanStack Query vs Redux Toolkit (Clear Mental Model):**
  - **TanStack Query (`useQuery`):** Designed for **asynchronous server state** (API caches keyed by `['accounts', 'stats']`, automatic deduplication, `staleTime` freshness windows, loading/error flags, and Zod runtime response parsing via `accountStatsSchema.parse(...)`).
  - **Redux Toolkit (`createSlice`):** Designed for **synchronous client/session state** shared across unrelated screens (`userInfoSlice` holding claims, global feature `flags`, `banners`, `notifications`, `preferences`). HOV's `accountsSlice` only persists as a legacy artifact while migrating tables into Query.
- **Headless UI Libraries + shadcn/Tailwind Explained:** `@tanstack/react-table` and `@tanstack/react-form` handle **behavior only** (sorting columns, pagination state, validation rules) without emitting HTML/CSS. HOV styles them with **Tailwind CSS v4** and **Radix/shadcn** accessible primitives (`src/ui/primitives/`), wrapped into reusable HOV composites (`src/ui/patterns/DataTable.tsx`, `FormInput`).

---

## Step 5 — Concept 11 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/frontend/src/shared/hooks/useBffAuth.tsx`, how does the React SPA know who Maria is and what her role is?**
   - A) It reads the `access_token` directly from `localStorage` and decodes the RS256 JWT
   - B) It calls `GET /auth/me` via `bffAuthClient` (sending the `bff.sid` cookie) and stores claims + `role` + `account_roles` with `accessToken: null`
   - C) It reads the `bff.sid` cookie string in JavaScript via `document.cookie`
   - D) It calls Okta `/v1/userinfo` directly with `client_secret`

2. **What happens if a user alters JavaScript state to bypass `RequireAuthAndRole` (`src/app/RequireAuthAndRole.tsx`) and navigate to an admin page?**
   - A) They gain full platform-admin write access in DynamoDB
   - B) Route guards are UX only — the backend API pods still reject their requests with `403` at Gate 1 (`require_scope`) and Gate 2 (`OpenFGA`)
   - C) `BFFSessionMiddleware` upgrades their session role
   - D) Vite stops serving static bundles

3. **According to `src/frontend/AGENTS.md:67`, how should server data vs shared UI state be split in HOV (and ARAD)?**
   - A) Put everything in `localStorage`
   - B) New server data belongs in **TanStack Query** hooks (`features/<feature>/api/`), while **Redux Toolkit** holds shared client/UI/session state (with legacy server slices like `accountsSlice` migrating over to Query)
   - C) Put server responses in `ThemeContext`
   - D) Use raw `fetch` + `useState` on every page

4. **On `AccountManagement.tsx` (`:377, 537, 1684`), which libraries/components power the summary stats cards and the main accounts table?**
   - A) Hand-written CSS tables and `useState` only
   - B) `useAccountStats` / `useAccountsSchema` (**TanStack Query**) for stats/schema, `accountsSlice` (`fetchAccountsPage`) for rows, and `<DataTable>` (`ui/patterns/DataTable.tsx` on **TanStack Table** + `ui/primitives/table.tsx`) to draw the table
   - C) Raw HTML `<table>` without shadcn
   - D) `FormInput` draws the accounts table

5. **Why does `src/shared/config/axios.ts:24-26` leave `BFF_BASE_URL = ""` (empty string) in both dev and prod?**
   - A) Axios throws an error if a URL starts with `https://`
   - B) So requests stay relative (`/auth/...`, `/api/...`) — routed same-origin through Vite's proxy in dev and CloudFront in prod so the `bff.sid` cookie always flows reliably
   - C) Because `process.env.VITE_BFF_BASE_URL` overrides it at runtime
   - D) To bypass CORS completely by using FTP

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **4/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `11.3`: According to `src/frontend/AGENTS.md:67`, how should server data vs shared UI state be split in HOV (and ARAD)?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Items `F1`, `F2`, `F3`, `F6` + Backend `B1`/`B2`)
- **Today in ARAD (`web/package.json` & `REWORK.md:115-128`):**
  - ARAD's frontend has only `react`, `react-dom`, `react-router-dom` with `fetch` + `useState`, hand-written CSS, hand-written `api.ts` types, and no TanStack Query/Table/Form, no shadcn/Tailwind, and no Redux Toolkit.
- **Target ARAD (`F1`, `F2`, `F6`, `F3` — Aneesh, `REWORK.md:224-233`):**
  - **`F1`:** Tailwind + shadcn (`src/ui/`) + `DataTable` on TanStack Table + `GateStatus` + `/dev/gate-states`.
  - **`F2`:** TanStack Query + TypeScript client generated from FastAPI's OpenAPI (`openapi-typescript`) — **zero hand-written API types**.
  - **`F6`:** Redux Toolkit store (`userInfoSlice`, `bannersSlice`, `notificationsSlice`, `preferencesSlice`) — clean split from day one without HOV's legacy server-data `accountsSlice` baggage!
  - **`F3`:** Port the 10 screens using TanStack Form for Register, Exception, and Approve/Reject forms.
- **How Vishal's Backend (`B1`, `B2`, `B12`) Connects to Aneesh's Frontend:**
  1. **`B2` `/auth/me` contract:** Return the exact shape `useBffAuth` + `userInfoSlice` expect (`is_authenticated`, `user`, `role`, `is_infra_admin` / FGA permissions) — **no tokens**!
  2. **`B1` OpenAPI snapshot (`F2` dependency!):** `F2` generates TypeScript types from OpenAPI (`openapi-typescript`), and `REWORK.md:211` makes Vishal+Nawaz's `B1` responsible for updating `api/tests/openapi.snapshot.json` under `/v1/<domain>/...` — `F2` is blocked on `B1`!
  3. **`B12` CSRF header:** Coordinate with Aneesh so `shared/config/axios.ts` attaches the custom CSRF header on mutating calls.

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` Updates & Notes After Concept 11
> 1. **[`CLAUDE.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/CLAUDE.md#L2,L5):**
>    - Update Line 2 (*"React and TypeScript with CSS/HTML"*) → **Tailwind + shadcn/ui + TanStack Query/Table/Form + Redux Toolkit** (`D11`), and Line 5 (`/api/v1` → `/v1` if canonical).
> 2. **[`web/README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/web/README.md) & [`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md#L160+):**
>    - Update once `F1`–`F6` land to document the new `src/ui/` + `features/` + `shared/store/` + OpenAPI codegen workflow.
> 3. **Backend↔Frontend Handoff (`B1` → `F2`, `B2` → `F6`):**
>    - Ensure `B1` keeps clean Pydantic `response_model`s on every `/v1/<domain>/...` endpoint so `openapi-typescript` (`F2`) generates accurate types without `any`.
