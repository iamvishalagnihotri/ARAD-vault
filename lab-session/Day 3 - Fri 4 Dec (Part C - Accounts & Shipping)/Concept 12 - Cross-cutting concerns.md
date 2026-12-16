---
title: Concept 12 - Cross-cutting concerns
concept_number: 12
part: C
day: Day 3 - Fri 4 Dec
status: passed
arad_tasks:
  - B1
  - D10
overview: "[[Nexus HOV End-to-End Lab — Overview]]"

---

# Concept 12 — Cross-cutting concerns

> [!info] Navigation & Learning Objectives
> **Overview:** [[Nexus HOV End-to-End Lab — Overview|Nexus HOV Lab Overview]] · **Part C (Day 3 - Fri 4 Dec)**
> **Previous:** [[Concept 11 - The frontend]] · **Next:** [[Concept 13 - Shipping it]]
>
> **By the end of Concept 12, you can:**
> 1. Trace the **Audit pipeline** (`emit_audit_event()` → EventBridge → SQS → Lambda → DynamoDB) — including fire-and-forget semantics, `I`-number actor normalization, and `"audit"` vs `"activity"` categories.
> 2. Explain **Feature Flags (`OpenFeature` + AWS AppConfig)**: why the backend (`is_feature_enabled`) and frontend (`GET /v1/flags`) have two separate freeform readers, plus `OTelHook` & `ErrorRescueHook`.
> 3. Trace **Observability & Correlation (`telemetry.py` + `RequestTrackingMiddleware`)**: how logs (`JSONFormatter`), traces (`FastAPIInstrumentor` → X-Ray), metrics (`AMP`), and `x-correlation-id`/`x-request-id` flow — and where gaps exist.
> 4. Explain **RFC 9457 `application/problem+json` error handling (`exceptions.py`)**, registry gating (`problem_json_prefixes()`), and validation input redaction.

---

## Step 1 — Plain-English Explanation & Visual Map

Every HOV backend pod shares four cross-cutting pillars in `services/` and `core/`:

1. **Audit Event Pipeline (`services/audit/` + Lambda):**
   - Controllers call `await emit_audit_event(...)` **on mutations only** (creates, updates, deletes, member changes, logins/logouts — **never** on normal `GET` reads).
   - It is strictly **fire-and-forget** (`try/except Exception` swallows failures so audit outages never break user requests).
   - Pipeline: `emit_audit_event()` → **EventBridge** (`source="hov-api-audit"`) → **SQS** (`hov-audit-event-queue`, `maxReceiveCount=3` + DLQ alarm) → **Lambda** (`audit-event-processor`, stdlib+boto3, batch 250) → **DynamoDB** (PK=`event_id`, idempotent writes, 365-day TTL).
2. **Feature Flags (`services/flags/` + OpenFeature + AppConfig):**
   - Two independent freeform config readers from AWS AppConfig (or `InMemoryProvider` locally):
     - **Backend runtime gates:** `is_feature_enabled(key, default=False)` uses the **OpenFeature SDK** (`get_flag_client()`) + `OTelHook` (stamps `flag.key`/`flag.value` on active spans) + `ErrorRescueHook` (logs warning & returns call-site `default` on failure).
     - **Frontend UI config:** `GET /v1/flags` (`require_scope(["flags:read"])`) calls `get_config()` and returns `{modules, features}` (all 22 modules + 7 features seeded `enabled: True` in local `IN_MEMORY` mode so the dev UI doesn't blank out!).
3. **Observability & Correlation (`core/telemetry.py` + `core/middleware.py`):**
   - `RequestTrackingMiddleware` sets `request.state.correlation_id` (preserves inbound `x-correlation-id` or makes a UUID4) and **always generates a fresh** `request.state.request_id` (ignores inbound `x-request-id`), echoing both in response headers.
   - **Logs:** `JSONFormatter` writes 1-line JSON to stdout → ADOT Collector `filelog` → CloudWatch Logs. *Important quirk:* no contextvar stamps `correlation_id`/`trace_id`/`user_id` automatically onto logs; only explicit `extra={...}` sites get them. `CredentialQueryFilter` redacts `?token=`, `?code=`, etc.
   - **Traces & Metrics:** `setup_telemetry(app)` (called by every app except `mcp`) wires `FastAPIInstrumentor` (with `redact_request_url_hook` + excluding health endpoints) → OTLP gRPC `:4317` → ADOT Collector → AWS X-Ray (traces) & Amazon Managed Prometheus (15s metrics) → Grafana.
4. **Uniform Error Responses (`core/exceptions.py`):**
   - `register_exception_handlers(app)` wires 4 handlers (`RequestValidationError` 422, `HTTPException`, `RateLimitExceeded` 429, and `Exception` 500).
   - Routes registered under `resource_registry.problem_json_prefixes()` receive **RFC 9457 `application/problem+json`** (`type`, `title`, `status`, `instance`, `detail`, `correlation_id`); unmigrated sibling paths still return `{error, details}`. Sensitive validation inputs (> 200 chars or inner Pydantic `input_value`s) are redacted/stripped from logs and responses.

```mermaid
flowchart LR
    REQ["HTTP Request<br/>(+ optional x-correlation-id)"] --> RTM["RequestTrackingMiddleware<br/>sets correlation_id & fresh request_id"]
    RTM --> API["API Controller / Handler"]

    API -->|"Writes only: emit_audit_event()"| EB["EventBridge (hov-api-audit)"] --> SQS["SQS + DLQ"] --> LMB["Audit Lambda"] --> DDB["DynamoDB Audit (365d TTL)"]
    API -->|"Backend gate: is_feature_enabled()"| OF["OpenFeature SDK<br/>(+ OTelHook / ErrorRescueHook)"] --> AC["AppConfig / InMemory"]
    API -->|"UI config: GET /v1/flags"| FG["get_config() -> {modules, features}"]

    API -->|"stdout JSON (CredentialQueryFilter)"| ADOT["ADOT Collector (:4317 + filelog)"]
    API -->|"OTLP gRPC traces & 15s metrics"| ADOT
    ADOT --> CW["CloudWatch Logs"]
    ADOT --> XR["AWS X-Ray"]
    ADOT --> AMP["Managed Prometheus -> Grafana"]

    API -->|"4xx/422/429/500 exception"| EXC["core/exceptions.py<br/>(_use_problem_json -> RFC 9457 + correlation_id)"]
```

> [!abstract] 1-Line Jargon Glossary
> - **Fire-and-forget audit:** `emit_audit_event` catches and logs any EventBridge error so an audit outage never fails an API call.
> - **Actor ID normalization:** Human `i99475@verisk.com` becomes uppercase `I99475`; M2M `0oaXXX@clients` is kept verbatim (`actor_type="service"`).
> - **OpenFeature:** Vendor-neutral feature-flag SDK decoupling call sites (`is_feature_enabled`) from AppConfig/in-memory providers via hooks (`OTelHook`, `ErrorRescueHook`).
> - **`problem+json` (RFC 9457):** Standard HTTP error envelope (`type`, `title`, `status`, `detail`, `instance`, plus HOV `correlation_id`).
> - **ADOT Collector:** AWS Distro for OpenTelemetry DaemonSet scraping pod stdout logs + receiving OTLP traces/metrics on `:4317`.

---

## Step 2 — HOV's Code (`file:line`)

### 2.1 Audit Client & Categories (`services/audit/client.py`, `constants.py`)
- **`services/audit/client.py:19-40`:** `get_actor_type` returns `"service"` when `flow == "m2m"` else `"human"`. `normalize_human_actor_id` strips `@domain` and uppercases `i`-numbers (`i99475@verisk.com` → `I99475`).
- **`services/audit/client.py:43-91`:** `emit_audit_event()` builds `event_id = f"evt-{uuid.uuid4()}"`, millisecond timestamp, `event_category = determine_event_category(event_type)`, reuses `request.state.correlation_id` (hyphens stripped) as `trace_id`, sends via `get_eventbridge_handler().handle(..., source="hov-api-audit")`, and swallows all exceptions (`:87-91`).
- **`services/audit/constants.py:6-40`:** `AUDIT_EVENT_TYPES` enumerates the 26 state-changing events (`"audit"`); anything else (e.g. `hov.auth.login`, `hov.auth.logout` per `audit-pipeline.md:67`) becomes `"activity"`.
- **Example in Accounts (`api/accounts/controller.py:492-499`):** `POST /v1/accounts` awaits `emit_audit_event(event_type="hov.accounts.created", ...)` only on success.

### 2.2 Feature Flags (`services/flags/client.py`, `controller.py`, `hooks.py`, `keys.py`)
- **`services/flags/client.py:27-72`:** Separate `_IN_MEMORY_FLAGS` (backend gating, defaults `off`: `Flag.RI_EXAMPLE_FEATURE = "ri-example-feature"` from `keys.py:13`) and `_DEV_FRONTEND_CONFIG` (22 `_DEV_FRONTEND_MODULE_KEYS` + 7 `_DEV_FRONTEND_FEATURE_KEYS` enabled locally).
- **`services/flags/client.py:118-135`:** `get_flag_client()` configures provider + `[OTelHook(), ErrorRescueHook()]`; `is_feature_enabled(key, default=False)` evaluates fail-closed.
- **`services/flags/hooks.py:18-40`:** `OTelHook.finally_after` stamps `flag.key`, `flag.value`, `flag.reason`, `flag.variant` onto `trace.get_current_span()`; `ErrorRescueHook.error` logs a structured warning when falling back to `default`.
- **`services/flags/controller.py:27-57`:** `GET /v1/flags` (`require_scope(["flags:read"])`) returns `{modules, features}` from `get_config()`.

### 2.3 Observability, Middleware & Exceptions (`telemetry.py`, `middleware.py`, `exceptions.py`)
- **`core/middleware.py:73-96`:** `RequestTrackingMiddleware` keeps inbound `x-correlation-id` (or UUID4), always generates a fresh `x-request-id` UUID4, sets `request.state.correlation_id` & `request.state.request_id`, and writes both response headers. *(Caveat per `observability.md:186-190`: Starlette `ServerErrorMiddleware` sits outside `RequestTrackingMiddleware`, so unhandled 500s lack response tracking headers — though `correlation_id` still appears inside `_problem_response` body & logs!)*
- **`core/telemetry.py:13-17, 174-301`:** Sets `OTEL_SEMCONV_STABILITY_OPT_IN="http/dup"` and `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS="false"`. `setup_telemetry(app)` attaches `BatchSpanProcessor` (wrapped in `ErrorTextScrubbingSpanExporter` when `APP_TYPE == "chat"`), 15s `PeriodicExportingMetricReader`, and `FastAPIInstrumentor` (with `redact_request_url_hook` and `excluded_urls = app_config.health_endpoint`).
- **`docs/reference/observability.md:198, 209`:** `mcp` never calls `setup_telemetry`; API pods only run `FastAPIInstrumentor` (no `httpx`/`boto3`/`redis` child spans, so BFF and API traces are separate unless linked by `x-correlation-id`).
- **`core/exceptions.py:160-222, 244-317, 379-454`:**
  - `_use_problem_json(request)` checks `request.url.path.startswith(problem_json_prefixes())` (`:182`).
  - `_problem_response` emits `application/problem+json` with `type: "about:blank"`, `title`, `status`, `instance`, `detail`, `correlation_id`, and extensions.
  - `validation_exception_handler` truncates inputs > 200 chars (`VALIDATION_INPUT_MAX_CHARS = 200`); `generic_exception_handler` unwraps `ExceptionGroup` and uses `_validation_errors_in` / `_located_errors` so internal Pydantic `input_value` secrets never reach logs.

---

## Step 3 — Hands-On Exercise, Commands & Results

### 3.1 Cross-Cutting Unit Suites Run (`audit` + `flags` + `telemetry`)
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run pytest tests/audit tests/flags tests/shared/test_telemetry.py -ra
```
Observed output:
```text
........................................................................ [ 40%]
........................................................................ [ 80%]
...................................                                      [100%]
... StarletteDeprecationWarning ...
179 passed, 1 warning in 2.03s
```

### 3.2 Local OpenFeature + Frontend Config Check
```powershell
Set-Location "c:\sasivan\Project\ARAD\hov-apis\src\backend"
uv run python -c "from services.flags.client import is_feature_enabled, get_config; print('ri-example-feature:', is_feature_enabled('ri-example-feature')); print('frontend keys:', sorted(get_config().keys()), 'modules:', len(get_config().get('modules', {})))"
```
Observed output:
```text
ri-example-feature: False
frontend keys: ['features', 'modules'] modules: 22
```

### 3.3 Maria's `GET /v1/accounts` Audit & Telemetry Trace (`HOV_LAB.md:319`)
Tracing what happens when **Maria (`i99475@verisk.com`)** calls **`GET /v1/accounts`**:
1. **Audit event emitted?** **No!** Read operations (`GET /v1/accounts`) do not call `emit_audit_event`. Only state-changing mutations (e.g., `POST /v1/accounts` → `hov.accounts.created` at `api/accounts/controller.py:492`) emit audit events.
   *(If Maria instead created/updated an account, `get_actor_id(request)` would normalize `i99475@verisk.com` → **`I99475`**, `actor_type="human"`, `event_category="audit"`.)*
2. **Correlation & headers:** `RequestTrackingMiddleware` assigns `request.state.correlation_id` (echoing inbound `x-correlation-id` or generating UUID4) and always generates a new `request.state.request_id` UUID4, returning both on the response.
3. **Logs & OTel:** `JSONFormatter` emits `Auth: request started`, `Auth: JWT validated`, `Auth: FGA scope resolved`, and `Scope validation passed` to stdout (without automatic `correlation_id` unless passed in `extra=`). `FastAPIInstrumentor` records a `GET /v1/accounts` SERVER span exported via OTLP gRPC `:4317` (or console locally).

---

## Step 4 — Follow-Ups & Deep-Dive Notes

> [!tip] Subtle Production Edge Cases Worth Remembering
> 1. **`LOG_LEVEL=DEBUG` breaks Grafana JSON parsing (`observability.md:66-68`):** Swaps `console` JSON handler to plain-text `console_debug`. Never enable `DEBUG` in deployed envs expecting structured Queries.
> 2. **Unhandled 500s miss response headers (`observability.md:186-190`):** Starlette's `ServerErrorMiddleware` sits outside `RequestTrackingMiddleware` and CORS, so 500 responses lack `x-correlation-id`/`x-request-id` HTTP headers (keep using the `correlation_id` inside `application/problem+json` and the `Unexpected server error` log!).
> 3. **`mcp` pod has no OTel (`observability.md:198`):** `setup_telemetry(app)` is skipped for `APP_TYPE=mcp`.
> 4. **Rate-limit handler must be sync `def` (`core/exceptions.py:319-325`):** `slowapi` middleware replaces async handlers with its own hardcoded JSON body, so `rate_limit_exceeded_handler` is intentionally synchronous.


### 4.1 Self-Contained Background Primer (Async Audit EDA, OpenFeature, OTel & RFC 9457)

- **Why Audit Uses `EventBridge → SQS → Lambda → DynamoDB` Instead of Direct DB Writes in Controllers:**
  1. **Zero Request Latency Penalty / Resilience:** API handlers publish a lightweight event and swallow exceptions (`fire-and-forget`), so an audit downstream blip never breaks `POST /v1/accounts`.
  2. **Backpressure Protection:** SQS buffers spikes (`batch size 250` or `30s`), keeping **`VisibilityTimeout` (300s) > `Lambda timeout` (120s)** so a running Lambda never gets prematurely redelivered mid-batch.
  3. **Dead-Letter Queue (DLQ) & Idempotency:** Failed records retry `maxReceiveCount=3` times before entering `hov-audit-event-dlq` (triggering a CloudWatch Alarm → SNS email). Using client-generated `event_id` (`evt-<uuid4>`) as DynamoDB's primary key makes duplicate SQS deliveries safely idempotent.
- **OpenFeature Mental Model:** OpenFeature provides a vendor-neutral evaluation call (`client.get_boolean_value(key, default)`) decoupled from storage (`InMemoryProvider` locally vs `AppConfigFreeformProvider` in AWS). Hooks (`OTelHook`, `ErrorRescueHook`) run around every flag check to attach `flag.key`/`flag.value` to traces and log rescue warnings while always failing closed to `default`.
- **Example RFC 9457 `application/problem+json` Error Response Emitted by `core/exceptions.py`:**
  ```json
  {
    "type": "about:blank",
    "title": "Forbidden",
    "status": 403,
    "instance": "/v1/accounts/123456789012",
    "detail": "Write access denied for account 123456789012",
    "correlation_id": "9f21a3b4-7c89-4e12-8abc-112233445566"
  }
  ```

---

## Step 5 — Concept 12 Quiz (5 MCQs, Pass ≥ 3/5)

1. **When Maria (`i99475@verisk.com`) calls `GET /v1/accounts`, what audit event does HOV emit to EventBridge?**
   - A) `hov.accounts.read` with `event_category = "audit"`
   - B) **None** — read endpoints (`GET /v1/accounts`) do not emit audit events; only state-changing mutations (like `POST /v1/accounts` → `hov.accounts.created`) and auth login/logout emit events
   - C) `hov.accounts.listed` synchronously written to DynamoDB before returning `200 OK`
   - D) A `CRITICAL` email via `CriticalEmailHandler`
2. **If EventBridge is temporarily unreachable when `emit_audit_event()` runs during `POST /v1/accounts`, what happens to the user's API response?**
   - A) The controller rolls back DynamoDB and raises `503 Service Unavailable`
   - B) The API call retries SQS synchronously for 5 minutes
   - C) The exception is caught, logged (`"Failed to emit audit event — swallowed"`), and the API still returns `201 Created` (fire-and-forget)
   - D) `FGAAuthMiddleware` revokes the caller's session
3. **What happens if `RequestTrackingMiddleware` receives both `x-correlation-id: corr-1` and `x-request-id: req-old` from an upstream caller?**
   - A) It preserves both `corr-1` and `req-old`
   - B) It preserves `x-correlation-id: corr-1` (propagated traceability), **ignores `req-old`**, and always generates a fresh UUID4 for `request.state.request_id` / `x-request-id`
   - C) It drops both and sets empty headers
   - D) It copies `x-request-id` into `trace_id` inside Okta
4. **Why does `services/flags/client.py` maintain *two* separate mechanisms (`is_feature_enabled()` via OpenFeature SDK vs `get_config()` for `GET /v1/flags`)?**
   - A) AppConfig blocks Python HTTP clients
   - B) `get_flag_client()` / `is_feature_enabled()` evaluates backend Boolean flags through OpenFeature (fail-closed + `OTelHook`/`ErrorRescueHook`), while `get_config()` returns the raw `{modules, features}` JSON to the frontend SPA (seeded all-enabled in local `IN_MEMORY` mode so UI nav doesn't vanish)
   - C) OpenFeature only works inside AWS Lambda
   - D) `get_config()` queries OpenFGA tuples directly
5. **In `core/exceptions.py`, how does a route opt into RFC 9457 `application/problem+json` responses?**
   - A) By setting `Accept: text/plain`
   - B) By raising `ValueError` instead of `HTTPException`
   - C) Via `resource_registry.problem_json_prefixes()` — `_use_problem_json(request)` checks `request.url.path.startswith(problem_json_prefixes())`, letting migrated resources emit `problem+json` while legacy siblings keep `{error, details}`
   - D) By enabling `TELEMETRY_EXPORTER=console`

---

## Step 6 — Score & Progress Record

- **Quiz Status:** `passed` — **3/5** (Attempt 1, `2026-12-07`)
- **Missed Questions:**
  - `12.1`: When Maria (`i99475@verisk.com`) calls `GET /v1/accounts`, what audit event does HOV emit to EventBridge?
  - `12.4`: Why does `services/flags/client.py` maintain *two* separate mechanisms (`is_feature_enabled()` via OpenFeature SDK vs `get_config()` for `GET /v1/flags`)?
- **Repo Score File (`lab/scores/vishal.md`):** Recorded.

---

## Step 7 — ARAD Rework Mapping & Project `.md` Analysis

### 7.1 Direct Connection to ARAD (`REWORK.md` Item `B1` + Decision `D10`)
- **Today in ARAD (`api/app/services/audit.py` & `api/app/main.py`):**
  - **Audit:** `audit.log(db, actor, action, entity_type, entity_id, detail)` (`services/audit.py:6-23`) synchronously writes and commits to SQLite/Postgres `AuditLog` (`tables.py:251-269`, append-only protected by SQLAlchemy `before_update`/`before_delete` hooks rejecting mutations with `RuntimeError("audit_log is append-only")`). Reads sit on `GET /api/audit` (`routers/promotions.py:341-359`).
  - **Missing vs HOV:** No `RequestTrackingMiddleware` (`x-correlation-id`/`x-request-id`), no RFC 9457 `application/problem+json` handler (`core/exceptions.py`), no OpenFeature flags, and no `setup_telemetry(app)`.
- **Target ARAD (`REWORK.md:149, 156-157, 194` — `B1` skeleton, Vishal + Nawaz):**
  - `api/app/core/` explicitly lists `settings, middleware, router, openapi, telemetry, errors, list helpers, db` and `api/app/services/` holds `audit writer`.
  - **Important architectural distinction vs HOV:** ARAD stores audit records directly in its transactional Postgres `audit_log` table (simple, zero extra SQS+Lambda+DynamoDB pipeline needed at ARAD's scale) while still adopting HOV's clean **shared `services/audit` writer boundary**, **`RequestTrackingMiddleware` correlation IDs**, **RFC 9457 `problem+json` (`core/errors.py`)**, and **`core/telemetry.py` OTel setup** (`D10`).
  - Unlike HOV (which needed `problem_json_prefixes()` to bridge unmigrated legacy endpoints returning `{error, details}`), ARAD's `B1` API rework can make **RFC 9457 `problem+json` universal across all `/v1/*` routes from day one**!

### 7.2 Project `.md` Files in `ARAD-Control-Plane-Rework` — What Needs to Change & Sync
> [!warning] Actionable `.md` Updates & Questions After Concept 12
> 1. **[`REWORK.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/REWORK.md#L149-L157) (`B1` scope clarity):**
>    - Clarify during `B1` (with Nawaz) that:
>      - `core/errors.py` will return universal **RFC 9457 `application/problem+json`** (with `correlation_id`) on every `/v1/*` route (no legacy `{error, details}` fallback needed).
>      - `core/telemetry.py` & `core/middleware.py` establish `x-correlation-id`/`x-request-id` + OTel spans early, while AWS AppConfig / OpenFeature feature flags stay deferred unless required by Nexus merge (`8.1`).
> 2. **[`README.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/README.md) & [`PLAN.md`](file:///c:/sasivan/Project/ARAD/ARAD-Control-Plane-Rework/PLAN.md):**
>    - Document the new `core/` cross-cutting modules (`middleware`, `errors`, `telemetry`) and standardized `services/audit` actor conventions once `B1` lands.
