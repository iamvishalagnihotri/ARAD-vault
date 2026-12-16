---
title: Concept 13 - Shipping it
concept_number: 13
part: C
day: Day 3 - Fri 4 Dec
status: passed
arad_tasks:
  - P2
  - P3
  - P4
  - B1
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 13 — Shipping it

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part C (Day 3 - Fri 4 Dec)**
> **Previous:** [[Concept 12 - Cross-cutting concerns]] · **Next:** —
>
> **By the end of Concept 13, you can:**
> 1. Explain how **one multi-stage `Dockerfile`** builds 4 runtime targets (`runtime-api`, `runtime-chat`, `runtime-mcp`, `runtime-renderer`) and serves all API domains + BFF from a single image switched by `APP_TYPE`.
> 2. Trace **Kustomize (`base` → `overlays/{dev,qa,prod}`) + Flux GitOps** (`GitRepository`, `Kustomization`, `ImageRepository`/`ImagePolicy`/`ImageUpdateAutomation`) from merged PR → Dev → QA → Prod.
> 3. Explain **CI/CD workflows** (`pr-docker-build.yml`, `pr-frontend-quality.yml` + `-skip.yml` companion pattern, `release.yml`, `promote.yml`, `okta-terraform.yml`).
> 4. Place **MCP (`services/mcp/main.py`)** in the architecture (FastMCP Streamable HTTP JSON server, port `8000`, `chat` namespace, same Gate 1 Okta scope + Gate 2 OpenFGA model).

---

## Step 1 — Plain-English Explanation & Visual Map

HOV ships 16 backend services, 1 frontend SPA, 1 email-renderer sidecar, and 1 MCP server without duplicating Dockerfiles or Kubernetes repos:

1. **One Multi-Stage `Dockerfile` (`src/backend/Dockerfile`):**
   - A shared `base` (`python:3.12-slim` + `uv` + `pyproject.toml`/`uv.lock`) splits into 3 dependency stages (`deps-api`, `deps-chat --extra chat`, `deps-mcp --extra mcp`) and 4 `--target` runtime stages:
     - `runtime-api`: Port `80`, runs `uvicorn main:app` (`APP_TYPE` injected at deploy time — one image powers `accounts`, `bff`, `flags`, `audit`, `uhe`, etc.!).
     - `runtime-chat`: Copies synced embeddings, sets `APP_TYPE=chat`, port `80`.
     - `runtime-mcp`: Runs standalone `python services/mcp/main.py`, port `8000`.
     - `runtime-renderer`: `node:20-bookworm-slim` sidecar (`server.mjs`, port `8081`) inside the `notifications` pod so Python images stay Node-free.
   - Secrets (`REDIS_URL`, Okta credentials) are never baked into images — Kubernetes injects them via Secrets Store CSI (`SecretProviderClass`) + `secretKeyRef`.
2. **Kustomize + Flux GitOps (`infra/kubernetes/`):**
   - `overlays/{dev,qa,prod}/` define per-service Deployments + Services + Ingresses (e.g., `accounts-deployment.yaml` sets `APP_TYPE="accounts"`, `ENVIRONMENT="dev"`, `OPENFGA_API_URL`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `readinessProbe: /v1/accounts/health`). `qa`/`prod` overlays deliberately omit one-time FGA migration/bootstrap Jobs so Flux doesn't re-run them.
   - **Flux (`flux/{dev,qa,prod}/`)** reconciles continuously:
     - `gotk-sync.yaml` watches the env branch (`develop`, `release/qa`, or `release/prod` via GitHub App installation token).
     - `<env>-overlay-sync.yaml` reconciles `./infra/kubernetes/overlays/<env>` every `5m` *(currently `suspend: true` on `dev` so manual pins aren't clobbered; `prune: false` initially on `prod`)*.
     - `image-automation.yaml` (`ImageRepository` + `ImagePolicy` matching `<env>-<run_number>-<sha7>`) scans ECR every `5m` and rewrites `$imagepolicy`-marked lines back to git (`Setters` strategy).
3. **CI & Promotion (`docs/reference/ci-workflows.md` + `HEAD:.github/workflows/`):**
   - **PR Gates:** `pr-docker-build.yml` (`ruff check`, `ruff format --check`, `ty-regression-check.sh`, `pytest -q`, Postgres chat tests, Docker build), `pr-frontend-quality.yml` (required `Lint, Format & Build`), `pr-flags-guard.yml`, `docs-numbering-guard.yml`, `helpers-ci.yml`, plus org-level **Wiz** scanners. Path-filtered required checks use matching `*-skip.yml` workflows reporting the same job name so unrelated PRs never stall!
   - **Deploy & Promote:** Manual `develop-docker-build.yml` / `chat-api-docker-build.yml` / `mcp-docker-build.yml` push ECR images; `release.yml` cuts `vX.Y.Z` tags + deploys frontend `dev`; `promote.yml` enforces `dev → qa → prod` history via GitHub Deployments; `okta-terraform.yml` plans/applies Okta infra.
4. **MCP Server (`services/mcp/main.py` & `mcp.md`):**
   - Standalone FastMCP server (NOT an `APP_CONFIGS` app, skips `setup_telemetry`, `--extra mcp` deps only) deployed as `mcp:8000` in the `chat` namespace.
   - Exposes 9 read-only tools over `/mcp` (Streamable HTTP stateless JSON responses to avoid >512 KiB SSE truncation; caps `limit ≤ 100`) using the exact same Okta JWT (`TOOL_SCOPE_MAP`) + OpenFGA `accessible_accounts` (`ContextVar`) two-gate security.

```mermaid
flowchart LR
    PR["PR targeting main"] --> CI["pr-docker-build.yml<br/>(Ruff, ty regression, Pytest)<br/>+ pr-frontend-quality.yml + Wiz"]
    CI -->|"Merge to main / branch"| IMG["Docker Build Workflows<br/>--target runtime-api / chat / mcp / renderer"]
    IMG -->|"Push tagged <env>-<run>-<sha7>"| ECR["AWS ECR"]

    subgraph GitOps["Flux GitOps Loop (per env: dev / qa / prod)"]
        ECR -->|"5m scan: ImagePolicy<br/>(numeric run_number)"| IA["ImageUpdateAutomation<br/>(Setters -> git commit)"]
        IA --> OVL["infra/kubernetes/overlays/<env><br/>(accounts, bff, mcp, ... with APP_TYPE)"]
        OVL -->|"5m Kustomize reconcile"| EKS["EKS Namespace (hov-api / chat)"]
    end

    REL["release.yml (vX.Y.Z on main)"] --> DEV["Deploy dev"] -->|"GitHub Deployment gate"| QA["promote.yml -> QA"] --> PROD["promote.yml -> Prod"]
```

> [!abstract] 1-Line Jargon Glossary
> - **`--target runtime-api`:** Docker multi-stage build flag selecting which final image (`runtime-api`, `runtime-chat`, `runtime-mcp`, `runtime-renderer`) is produced from one `Dockerfile`.
> - **`*-skip.yml` companion:** Minimal GitHub Actions workflow triggered on `paths-ignore` that emits the same required check name as a 5s pass so PRs outside a path aren't blocked.
> - **Flux `ImageUpdateAutomation` (`$imagepolicy`):** GitOps controller scanning ECR for newer `<env>-<run_number>-<sha7>` tags, updating YAML image lines in git, and triggering Kustomize rollout.
> - **FastMCP (`runtime-mcp`):** Standalone read-only MCP tool server (`mcp:8000` in `chat` namespace) enforcing Okta scopes + OpenFGA account access over `/mcp` JSON-RPC.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Multi-Stage Dockerfile (`src/backend/Dockerfile`)
- **Lines 10–27:** Shared `base` (`python:3.12-slim` + `uv`) → `deps-api`, `deps-chat` (`--extra chat`), `deps-mcp` (`--extra mcp`).
- **Lines 29–43:** `runtime-api` copies `.venv`, `api/`, `bff/`, `core/`, `services/`, `main.py`, `.env.*` → `EXPOSE 80`, `CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "80"]`.
- **Lines 49–94:** `runtime-renderer` (`node:20-bookworm-slim`, port `8081`), `runtime-chat` (`APP_TYPE=chat`, port `80`), `runtime-mcp` (`EXPOSE 8000`, `CMD ["python", "services/mcp/main.py"]`).

### 2.2 Kustomize Overlays & Flux (`infra/kubernetes/`)
- **`base/deployment-template.yaml:28-43`:** Reference template (`APP_TYPE`, `TELEMETRY_EXPORTER`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `/health`).
- **`overlays/dev/accounts-deployment.yaml:19-120`:** ALB healthcheck `/v1/accounts/health`, ECR image `...:dev-pr-701-...`, `ENVIRONMENT="dev"`, `APP_TYPE="accounts"`, `OPENFGA_API_URL`, `REDIS_URL` via `secretKeyRef`, `secrets-store-nexus` CSI volume.
- **`overlays/dev/mcp-deployment.yaml:26-120`:** Lives in `namespace: chat`, port `8000`, `image: .../hov-mcp:mcp-dev-26-75c0b1f # {"$imagepolicy": "flux-system:hov-mcp-dev"}`, `/v1/mcp/health`.
- **`flux/dev/dev-overlay-sync.yaml:17-58` & `image-automation.yaml:131-189`:** Dev has `suspend: true` intentionally committed so manual pins aren't overwritten.
- **`flux/qa/` & `flux/prod/`:** `gotk-sync.yaml:24-28` tracks `release/qa` and `release/prod` using `github-app-flux-system` (GitHub App installation token, no PAT); `prod-overlay-sync.yaml:14-44` keeps `prune: false` for initial rollout and excludes one-time setup Jobs.

### 2.3 CI Workflows & MCP (`docs/reference/ci-workflows.md`, `services/mcp/main.py`)
- **`docs/reference/ci-workflows.md:7-38, 54-95, 115-128`:** `pr-docker-build.yml` (Ruff lint/format, `ty-regression-check.sh`, Pytest, Postgres chat tests, Docker build — skips automatically when base branch != `main`), `pr-frontend-quality.yml` + `-skip.yml`, `release.yml` + `promote.yml`, `okta-terraform.yml`, plus 6 org-level Wiz scanners.
- **`services/mcp/main.py:10-90` & `docs/reference/apis/mcp.md:10-91`:** Loads app settings independently (`ENVIRONMENT` defaults `qa`), uses FastMCP `JWTVerifier` + `TOOL_SCOPE_MAP` + OpenFGA `user_access_context` (`ContextVar`), serves 9 read-only tools via stateless Streamable HTTP JSON (`/mcp`).

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Verified Local Checks (Workflows, Kustomize Dry-Run, Dependency Isolation)
1. **Read `.github/workflows` even when `.github/` isn't checked out locally (`HOV_LAB.md:335-336`):**
   ```powershell
   Set-Location "c:\sasivan\Project\ARAD\hov-apis"
   git show HEAD:.github/workflows/promote.yml | Select-Object -First 15
   ```
   Verified `Promote Release` (`workflow_dispatch` inputs `version`, `target`).

2. **Render the complete Kustomize `dev` overlay locally:**
   ```powershell
   Set-Location "c:\sasivan\Project\ARAD\hov-apis"
   kubectl kustomize infra/kubernetes/overlays/dev | Select-String "^kind: " | Group-Object Line | Select-Object Name, Count
   ```
   Observed output (`Kustomize Version: v5.8.1`):
   - `21` Deployments, `22` Services, `7` ConfigMaps, `4` Ingresses, `3` SecretProviderClasses, `2` Jobs, `2` PVCs, `1` OpenTelemetryCollector, `1` ClusterRole, `1` ClusterRoleBinding — clean render with 0 errors!

3. **Verify Ruff lint & MCP dependency isolation in `src/backend`:**
   ```powershell
   Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
   uv run ruff check core/telemetry.py core/exceptions.py services/mcp/main.py
   uv run pytest tests/mcp -q
   ```
   Observed output:
   - `ruff check ...`: **`All checks passed!`**
   - `pytest tests/mcp -q`: `ModuleNotFoundError: No module named 'fastmcp'` — directly demonstrating why `Dockerfile` isolates `deps-api` (`uv sync`) from `deps-mcp` (`--extra mcp`)!

### 3.2 End-to-End Trace: Merged PR → Running Pod in Dev → QA → Prod (`HOV_LAB.md:338-339`)
1. **Feature PR → `main`:**
   - Touches `src/backend/**` → `pr-docker-build.yml` runs `Lint, Type Check & Test` (`ruff check`, `ruff format --check`, `.github/scripts/ty-regression-check.sh`, `uv run pytest -q`), `Chat tests (Postgres)`, and PR Docker build; non-touched frontend check passes instantly via `pr-frontend-quality-skip.yml`; org Wiz app runs 6 security scans.
2. **Merge → Dev ECR & Pod:**
   - Dispatch `develop-docker-build.yml` (`environment=dev`) → builds `src/backend/Dockerfile --target runtime-api` and pushes `...:dev-<run_number>-<sha7>` to Dev ECR (`063114128614`).
   - Either human updates `infra/kubernetes/overlays/dev/*-deployment.yaml` + `kubectl apply -k` (current mode while `flux/dev` has `suspend: true`) **or**, when unsuspended, Flux `ImageUpdateAutomation/hov-apis-dev` rewrites `$imagepolicy` lines → `Kustomization/dev-overlay` reconciles EKS pods running `APP_TYPE=<app>`.
   - *(For frontend/unified releases: `release.yml` tags `vX.Y.Z` on `main` → creates Release → dispatches `deploy-frontend.yml` for `dev`.)*
3. **Dev → QA → Prod Promotion:**
   - Sync code to `release/qa` → dispatch backend/chat/mcp build workflow (`environment=qa`) + Flux in QA (`gotk-sync.yaml` watching `release/qa` via GitHub App token, `ImageUpdateAutomation/hov-apis-qa` matching `^qa-(?P<num>[0-9]+)-.*$`, `qa-overlay-sync.yaml`) rolls out `overlays/qa` (`prune: true`).
   - Dispatch `promote.yml` (`version=vX.Y.Z`, `target=qa`) to gate on `dev`'s successful GitHub Deployment and deploy QA frontend; once QA is green, sync `release/prod`, build prod ECR tags, let `flux/prod` (`gotk-sync.yaml` watching `release/prod`, initially `prune: false`) roll out `overlays/prod`, and run `promote.yml` (`target=prod`).
   - **Okta changes:** Dispatched separately via `okta-terraform.yml` (`dev`/`qa` → Oktapreview; `prod` → Okta) over `infra/terraform/`.

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] CI & GitOps Gotchas from `ci-workflows.md` & `flux/`
> - **`gh pr checks` mixed-PR race (`ci-workflows.md:127`):** On PRs touching both frontend and backend files, BOTH `pr-frontend-quality.yml` and `pr-frontend-quality-skip.yml` trigger with the same check name `Lint, Format & Build`. The skip job finishes green in ~5s while the real 10-gate check is still running — always inspect `gh run list` before assuming CI passed!
> - **Don't lose your manual `dev` pin (`flux/dev/image-automation.yaml:144-150`):** `dev-overlay-sync.yaml` & `image-automation.yaml` keep `suspend: true` intentionally; dispatching `develop-docker-build.yml` with `deploy_to_k8s=yes` can re-attach `$imagepolicy` markers across overlays.
> - **Why `mcp` returns JSON, not SSE (`mcp.md:18`):** SSE in `httpx2` caps single events at 1 MiB, so `MCP_JSON_RESPONSE=true` returns single `application/json` bodies reliably for >512 KiB tool payloads.


### 4.1 Self-Contained Background Primer (Multi-Stage Docker, Kustomize, Flux GitOps & MCP)

- **Why Multi-Stage Docker (`--target`) Beats Copy-Pasted Dockerfiles:** A single build context (`src/backend`) defines one `base` (`python:3.12-slim` + `uv`), three isolated lockfile sync stages (`deps-api`, `deps-chat`, `deps-mcp`), and minimal runtime images (`COPY --from=deps-api /app/.venv`). Result: `runtime-api` stays tiny and pure Python without shipping `fastmcp`, LangGraph/ADK ML weights, or Node.js (`runtime-renderer` isolates React-Email TSX compilation into its own Node sidecar container!).
- **Kustomize (`base` + `overlays`) & Flux GitOps Explained:**
  - **Kustomize:** Instead of templating YAML strings with Helm Go-templates, you compose plain Kubernetes YAML: shared defaults (`base/`) layered with environment-specific manifests (`overlays/dev`, `overlays/qa`, `overlays/prod`).
  - **Flux (Pull-Based GitOps):** Instead of CI runners holding EKS cluster-admin kubeconfigs to run `kubectl apply`, **Flux controllers run *inside* EKS**: `source-controller` pulls `release/qa` or `release/prod`, `image-reflector-controller` polls ECR for newer `<env>-<run>-<sha7>` tags, `image-automation-controller` commits updated `$imagepolicy` lines back to git, and `kustomize-controller` applies the overlay every 5 minutes.
- **How `*-skip.yml` Solves GitHub Branch Protection Deadlocks:** GitHub branch protection refuses merges until every listed required status check (`Lint, Format & Build`) reports `success`. Path-filtered workflows don't trigger on unrelated edits, leaving PRs stuck at `"Expected"` forever — so HOV runs a twin `*-skip.yml` on `paths-ignore` emitting a 5-second pass under that exact check name.
- **Where MCP Fits (`Model Context Protocol`):** FastMCP (`services/mcp/main.py`) exposes HOV domain queries cleanly as typed JSON-RPC tools (`fetch_accounts`, `fetch_health_events`, etc.) at `http://mcp.chat.svc.cluster.local:8000/mcp` so HOV's AI Chat agent invokes tools using the **user's forwarded Okta JWT** — inheriting the exact same Gate 1 scopes and Gate 2 OpenFGA boundaries.

---

## Step 5 — Concept 13 Quiz (5 MCQs, Pass ≥ 3/5)

1. **In `src/backend/Dockerfile`, how does HOV package 16 backend services, chat embeddings, the React-Email TSX renderer, and the FastMCP server cleanly?**
   - A) It maintains 18 completely unrelated Dockerfiles
   - B) It uses **one multi-stage `Dockerfile`** with shared dependency stages (`deps-api`, `deps-chat --extra chat`, `deps-mcp --extra mcp`) and 4 `--target` images (`runtime-api` switched at runtime by `APP_TYPE`, plus `runtime-chat`, `runtime-mcp`, and Node `runtime-renderer`)
   - C) It installs Node.js, React-Email, ADK, and FastMCP inside every API pod
   - D) It bakes `.env` secrets directly into a scratch binary
2. **In HOV's Flux setup (`infra/kubernetes/flux/`), why does `flux/dev` keep `suspend: true` on `dev-overlay` and `ImageUpdateAutomation` while `qa` and `prod` reconcile automatically from `release/qa` and `release/prod`?**
   - A) Flux doesn't support EKS `dev` clusters
   - B) So developers deploying manual `dev` branches/pins via `kubectl apply -k` don't get immediately overwritten by GitOps automation; QA and Prod enforce strict branch-based GitOps via a GitHub App token (and Prod starts with `prune: false` for safety)
   - C) Because `dev` doesn't use Kustomize overlays
   - D) Because `ImagePolicy` only works on Node images
3. **Why does HOV pair path-filtered PR gates (like `pr-frontend-quality.yml`) with a `-skip.yml` companion workflow?**
   - A) To disable linting on release branches
   - B) So unrelated PRs (e.g., backend-only changes) still emit the exact required branch-protection check name (`Lint, Format & Build`) as an instant pass instead of remaining stuck at "Expected" forever
   - C) To trigger Flux rollouts on every draft PR
   - D) To run Terraform `apply` automatically on docs edits
4. **In `HEAD:.github/workflows/promote.yml` + `docs/reference/ci-workflows.md`, how does `promote.yml` enforce safe promotion to `prod`?**
   - A) Anyone can force-deploy any commit hash to `prod` at any time
   - B) Its `gate` job queries GitHub Deployments history and fails closed unless `vX.Y.Z` (at the exact tag commit) already succeeded in the predecessor environment (`dev` before `qa`, `qa` before `prod`)
   - C) It reads DynamoDB `HOV-BU-Account-Attributes`
   - D) It deletes the git tag after deploying
5. **How does the MCP server (`services/mcp/main.py`, `runtime-mcp`) authenticate callers and restrict account data?**
   - A) It runs unauthenticated on port `80` inside the BFF container
   - B) It bypasses OpenFGA and returns all accounts to any LLM
   - C) It runs on port `8000` (`chat` namespace), validates the forwarded Okta JWT + `TOOL_SCOPE_MAP` scope, resolves `accessible_accounts` via OpenFGA into a per-call `ContextVar`, and serves 9 read-only tools over `/mcp`
   - D) It lets the React SPA hold an M2M `client_secret` in `localStorage`

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **5/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:** None
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Items `P2`, `P3`, `P4`, and `B1`)
- **Today in ARAD ([`.github/workflows/ci.yml`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/.github/workflows/ci.yml) & `infra/terraform/cognito/`):**
  - CI runs 4 jobs: `api` (`ruff check`, `ruff format --check`, `pytest`), `web` (`npm run lint`, `npm run build`), `e2e` (Playwright), and `trivy` (`vuln,secret`, excluding `demo-apps/`).
  - Currently **no Dockerfile**, **no Compose stack**, **no Kustomize manifests**, **no Snyk CI job**, and **no `fga model test` CI job**.
- **Target ARAD (`P2`, `P3`, `P4`, `REWORK.md:238-244` — Bhuvan, plus your `B1` dependency!):**
  - **`P2` (needs Vishal + Nawaz's `B1`!):** One multi-service Docker image switched by `APP_TYPE` + Docker Compose running `postgres`, `redis`, `openfga` (+ its Postgres), `api`, `bff`, and `web`.
  - **`P3`:** Local Kubernetes (`kind` or `k3d`) with Kustomize `base` + `overlays/local` (mirroring HOV's `infra/kubernetes/` layout without needing EKS/Flux yet).
  - **`P4` (needs `P2` + Nawaz's `B3`):** Extend `.github/workflows/ci.yml` with Docker build, Snyk scan job, and `fga model test` job (`B3`'s `.fga.yaml` assertions).
  - **Your Week 2 handoff (`B1` → `P2`):** Bhuvan cannot build the unified `APP_TYPE` Dockerfile and Compose stack (`P2`) cleanly until `B1` lands the `main.py` / `APP_TYPE` entrypoint and `core/settings.py` env contract!

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change
> [!warning] Actionable `.md` Updates & End-of-Lab Checklist After Concept 13
> 1. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md) & [`PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/PLAN.md):**
>    - Once `P1`–`P4` & `B1` land, update dev quick-start instructions from local SQLite + bare Vite/uvicorn + Cognito Terraform (`infra/terraform/cognito/`) to Okta (`P1`) + `docker compose up` (`P2`) + Kustomize `overlays/local` (`P3`).
> 2. **CI Documentation (`.github/workflows/ci.yml` → `README.md`/`REWORK.md`):**
>    - Document the new `P4` CI gates (Docker build, Snyk scan keeping `demo-apps/` intentional-vuln carveout documented, `fga model test`, and `ty` checks).
> 3. **Final Lab Reminders (`REWORK.md:252` & `lab/HOV_LAB.md:25-32`):**
>    - **All 13 Concepts Covered!** Reply with your quiz answers for **Concepts 2–13** (or `skip quiz` for any you want skipped) so `lab/scores/vishal.md` and Obsidian can be finalized together.
>    - **Week 1 Afternoon Task (`REWORK.md:252`):** Verify your **Snyk account** and run **Snyk against the 4 apps in `demo-apps/`**.
>    - **15-min Friday Recap Prep (`HOV_LAB.md:369`):** Summarize `B1` (`core/`, `api/<domain>/`, `APP_TYPE`), `B2` (BFF + Okta PKCE + Redis session), `B4` (inventory FGA tuple writes), `B9`, `B12`, and Week 2 Sprint planning!
