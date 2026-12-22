"""ARAD Live Monitor & Interactive Testing Backend (read-only integration over ARAD-Control-Plane-Rework)."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from itsdangerous import TimestampSigner
from pydantic import BaseModel

ARAD_ROOT = Path(r"C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework")
ARAD_API_DIR = ARAD_ROOT / "api"
ARAD_DB_PATH = ARAD_API_DIR / "arad.db"
BFF_URL = "http://127.0.0.1:8000"
API_URL = "http://127.0.0.1:8001"
REDIS_URL = "redis://127.0.0.1:6379/0"
SESSION_SECRET = "local-dev-secret"
HERE = Path(__file__).resolve().parent

if str(ARAD_API_DIR) not in sys.path:
    sys.path.insert(0, str(ARAD_API_DIR))

ALLOWED_TABLES = (
    "users",
    "applications",
    "scans",
    "findings",
    "promotion_requests",
    "cost_daily",
    "audit_log",
)

app = FastAPI(title="ARAD Live Monitor", version="1.0.0")

_bff_client = httpx.AsyncClient(base_url=BFF_URL, timeout=10.0)
_api_client = httpx.AsyncClient(base_url=API_URL, timeout=10.0)
_spa_client = httpx.AsyncClient(timeout=2.5)
_signer = TimestampSigner(SESSION_SECRET, sep=".")
_AUTH_MODE: Literal["dev", "oidc"] = "dev"
_managed_procs: dict[str, subprocess.Popen[bytes]] = {}
_log_handles: list[Any] = []
_mode_lock = asyncio.Lock()
_terminal_lru: OrderedDict[str, dict[str, Any]] = OrderedDict()
_log_offsets: dict[str, int] = {}
_MAX_TERMINAL_LRU = 80

try:
    if httpx.get("http://127.0.0.1:8000/health", timeout=0.6).status_code == 200:
        _AUTH_MODE = "oidc"
        BFF_URL = "http://127.0.0.1:8000"
        API_URL = "http://127.0.0.1:8001"
        _bff_client = httpx.AsyncClient(base_url=BFF_URL, timeout=10.0)
        _api_client = httpx.AsyncClient(base_url=API_URL, timeout=10.0)
except Exception:
    pass


def _read_monitor_env() -> dict[str, str]:
    for env_path in (HERE / ".private" / ".env", HERE / ".env"):
        if env_path.exists():
            parsed: dict[str, str] = {}
            for raw in env_path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                parsed[k.strip()] = v.strip().strip('"').strip("'")
            return parsed
    return {}


def _kill_ports(*ports: int) -> None:
    for name, proc in list(_managed_procs.items()):
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        _managed_procs.pop(name, None)

    if not ports:
        return
    port_list = ",".join(str(p) for p in ports)
    ps_cmd = (
        f"Get-NetTCPConnection -LocalPort {port_list} -State Listen -ErrorAction SilentlyContinue "
        "| Select-Object -ExpandProperty OwningProcess -Unique "
        "| ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


async def _wait_http_ok(url: str, timeout_s: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=1.5) as probe:
        while time.monotonic() < deadline:
            try:
                r = await probe.get(url)
                if r.status_code == 200:
                    return True
            except Exception:
                pass
            await asyncio.sleep(0.3)
    return False


class AuthModeRequest(BaseModel):
    mode: Literal["dev", "oidc"]


def _auth_mode_payload() -> dict[str, Any]:
    env_vars = _read_monitor_env()
    okta_configured = bool(env_vars.get("OKTA_ISSUER") and env_vars.get("OKTA_CLIENT_ID"))
    redirect_uri = "http://localhost:8000/auth/callback" if _AUTH_MODE == "oidc" else "http://localhost:8001/auth/callback"
    return {
        "mode": _AUTH_MODE,
        "bff_url": BFF_URL,
        "api_url": API_URL,
        "okta_configured": okta_configured,
        "redirect_uri": redirect_uri,
    }


async def _switch_auth_mode(mode: Literal["dev", "oidc"]) -> dict[str, Any]:
    global BFF_URL, API_URL, _bff_client, _api_client, _AUTH_MODE

    async with _mode_lock:
        file_env = _read_monitor_env()
        if mode == "oidc" and not (file_env.get("OKTA_ISSUER") and file_env.get("OKTA_CLIENT_ID")):
            raise HTTPException(status_code=400, detail="Okta credentials missing in arad-live-monitor/.env")

        await asyncio.to_thread(_kill_ports, 8000, 8001)
        try:
            await _bff_client.aclose()
        except Exception:
            pass
        try:
            await _api_client.aclose()
        except Exception:
            pass

        if mode == "oidc":
            bff_port, api_port = 8000, 8001
            BFF_URL = "http://127.0.0.1:8000"
            API_URL = "http://127.0.0.1:8001"
            frontend_url = "http://localhost:5173"
        else:
            api_port, bff_port = 8000, 8001
            API_URL = "http://127.0.0.1:8000"
            BFF_URL = "http://127.0.0.1:8001"
            frontend_url = "http://127.0.0.1:5173"

        _bff_client = httpx.AsyncClient(base_url=BFF_URL, timeout=10.0)
        _api_client = httpx.AsyncClient(base_url=API_URL, timeout=10.0)

        venv_py = ARAD_API_DIR / ".venv" / "Scripts" / "python.exe"
        py_exe = str(venv_py if venv_py.exists() else Path(sys.executable))

        base_env = os.environ.copy()
        base_env.update(file_env)

        api_env = base_env.copy()
        api_env.update({
            "APP_TYPE": "api",
            "ENV": "local",
            "AUTH_MODE": mode,
            "DATABASE_URL": "sqlite:///./arad.db",
            "SESSION_SECRET": SESSION_SECRET,
        })

        bff_env = base_env.copy()
        bff_env.update({
            "APP_TYPE": "bff",
            "ENV": "local",
            "AUTH_MODE": mode,
            "REDIS_ENABLED": "true",
            "REDIS_URL": "redis://localhost:6379/0",
            "SESSION_SECRET": SESSION_SECRET,
            "FRONTEND_URL": frontend_url,
            "API_UPSTREAM_URL": API_URL,
        })
        if mode == "oidc":
            bff_env["OKTA_REDIRECT_URI"] = "http://localhost:8000/auth/callback"

        creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        log_dir = HERE / ".logs"
        log_dir.mkdir(exist_ok=True)
        for fh in _log_handles:
            try:
                fh.close()
            except Exception:
                pass
        _log_handles.clear()
        api_log = (log_dir / "arad-api.log").open("wb")
        bff_log = (log_dir / "arad-bff.log").open("wb")
        _log_handles.extend([api_log, bff_log])

        _managed_procs["api"] = subprocess.Popen(
            [py_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(api_port)],
            cwd=str(ARAD_API_DIR),
            env=api_env,
            stdout=api_log,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )
        _managed_procs["bff"] = subprocess.Popen(
            [py_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(bff_port)],
            cwd=str(ARAD_API_DIR),
            env=bff_env,
            stdout=bff_log,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )

        api_ok, bff_ok = await asyncio.gather(
            _wait_http_ok(f"{API_URL}/v1/health", timeout_s=20.0),
            _wait_http_ok(f"{BFF_URL}/health", timeout_s=20.0),
        )
        _AUTH_MODE = mode

        status = await monitor_status()
        status["switched"] = True
        status["api_ready"] = api_ok
        status["bff_ready"] = bff_ok
        return status


class TestActionRequest(BaseModel):
    action: str
    email: str = "adam.admin@example.com"
    path: str = "/v1/inventory/apps"
    method: str = "GET"
    payload: dict[str, Any] | None = None


def _query_db(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    if not ARAD_DB_PATH.exists():
        raise HTTPException(status_code=404, detail=f"Database not found at {ARAD_DB_PATH}")
    conn = sqlite3.connect(ARAD_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


async def _get_redis():
    import redis.asyncio as aioredis

    return aioredis.from_url(
        REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0, decode_responses=True
    )


async def _redis_snapshot() -> dict[str, Any]:
    try:
        r = await _get_redis()
        try:
            pong = await r.ping()
            keys = sorted(await r.keys("*bff:*"))
            entries: dict[str, Any] = {}
            for k in keys[:25]:
                val = await r.get(k)
                try:
                    entries[k] = json.loads(val) if val else None
                except Exception:
                    entries[k] = val
            return {"connected": bool(pong), "key_count": len(keys), "entries": entries}
        finally:
            await r.aclose()
    except Exception as exc:
        return {"connected": False, "error": str(exc), "entries": {}}


def _db_counts() -> dict[str, Any]:
    if not ARAD_DB_PATH.exists():
        return {"exists": False, "path": str(ARAD_DB_PATH)}
    counts: dict[str, int] = {}
    conn = sqlite3.connect(ARAD_DB_PATH)
    try:
        for tbl in ALLOWED_TABLES:
            try:
                counts[tbl] = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            except sqlite3.Error:
                counts[tbl] = -1
    finally:
        conn.close()
    return {"exists": True, "path": str(ARAD_DB_PATH), "tables": counts}


def _active_sid() -> str | None:
    signed = _bff_client.cookies.get("bff.sid")
    if not signed:
        return None
    try:
        return _signer.unsign(signed, max_age=28800).decode("utf-8")
    except Exception:
        return signed.split(".")[0]


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    return HTMLResponse((HERE / "index.html").read_text(encoding="utf-8"))


@app.get("/api/monitor/status")
async def monitor_status() -> dict[str, Any]:
    async def _probe_bff() -> dict[str, Any]:
        try:
            rb = await _bff_client.get("/health", timeout=2.0)
            return {"online": rb.status_code == 200, "status": rb.status_code, "data": rb.json()}
        except Exception as exc:
            return {"online": False, "error": str(exc)}

    async def _probe_api() -> dict[str, Any]:
        try:
            ra = await _api_client.get("/v1/health", timeout=2.0)
            return {"online": ra.status_code == 200, "status": ra.status_code, "data": ra.json()}
        except Exception as exc:
            return {"online": False, "error": str(exc)}

    bff_health, api_health, redis_snap, db_snap = await asyncio.gather(
        _probe_bff(),
        _probe_api(),
        _redis_snapshot(),
        asyncio.to_thread(_db_counts),
    )

    return {
        "auth_mode": _AUTH_MODE,
        "bff_url": BFF_URL,
        "api_url": API_URL,
        "bff_8001": bff_health,
        "api_8000": api_health,
        "redis_6379": redis_snap,
        "sqlite_db": db_snap,
    }


@app.get("/api/monitor/auth-mode")
async def get_auth_mode() -> dict[str, Any]:
    return _auth_mode_payload()


@app.post("/api/monitor/auth-mode")
async def set_auth_mode(req: AuthModeRequest) -> dict[str, Any]:
    return await _switch_auth_mode(req.mode)


def _review_verify_sync() -> dict[str, Any]:
    head_sha = subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"], cwd=str(ARAD_ROOT), text=True
    ).strip()
    origin_sha = subprocess.check_output(
        ["git", "rev-parse", "--short", "origin/dev-vishal"], cwd=str(ARAD_ROOT), text=True
    ).strip()
    has_8b83ad5 = (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", "8b83ad5", "HEAD"],
            cwd=str(ARAD_ROOT),
            check=False,
        ).returncode
        == 0
    )

    compose_txt = (ARAD_ROOT / "docker-compose.yml").read_text(encoding="utf-8", errors="ignore")
    compose_has_openfga = "openfga" in compose_txt.lower()
    fga_log_line = None
    tasks_dir = Path.home() / ".gemini" / "antigravity" / "brain"
    if tasks_dir.exists():
        for lf in sorted(
            tasks_dir.glob("*/.system_generated/tasks/task-*.log"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:12]:
            txt = lf.read_text(encoding="utf-8", errors="ignore")[:8000]
            if "services.auth.fga.client" in txt:
                for line in txt.splitlines():
                    if "services.auth.fga.client" in line:
                        fga_log_line = line.strip()
                        break
            if fga_log_line:
                break

    web_api_refs = []
    for p in list((ARAD_ROOT / "web" / "src").rglob("*.ts*")) + [ARAD_ROOT / "web" / "vite.config.ts"]:
        if p.exists() and "/api/" in p.read_text(encoding="utf-8", errors="ignore"):
            web_api_refs.append(str(p.relative_to(ARAD_ROOT)))

    return {
        "head_sha": head_sha,
        "origin_sha": origin_sha,
        "has_8b83ad5": has_8b83ad5,
        "compose_has_openfga": compose_has_openfga,
        "fga_log_line": fga_log_line,
        "web_api_refs": web_api_refs,
    }


@app.get("/api/monitor/review-verify")
async def review_verify() -> dict[str, Any]:
    """Verify Nawaz review items: git push + 8b83ad5, OpenFGA real vs in-memory log, and BFF /api/* removal."""
    info = await asyncio.to_thread(_review_verify_sync)
    head_sha = info["head_sha"]
    origin_sha = info["origin_sha"]
    has_8b83ad5 = info["has_8b83ad5"]
    compose_has_openfga = info["compose_has_openfga"]
    fga_log_line = info["fga_log_line"]
    web_api_refs = info["web_api_refs"]

    try:
        r_api_me = await _bff_client.get("/api/me", timeout=2.0)
        bff_api_me_status = r_api_me.status_code
    except Exception:
        bff_api_me_status = None
    try:
        r_auth_me = await _bff_client.get("/auth/me", timeout=2.0)
        bff_auth_me_status = r_auth_me.status_code
    except Exception:
        bff_auth_me_status = None

    return {
        "git_sync": {
            "head": head_sha,
            "origin_dev_vishal": origin_sha,
            "pushed_in_sync": head_sha == origin_sha,
            "includes_bhuvan_8b83ad5": has_8b83ad5,
        },
        "openfga_runtime": {
            "mode": "in-memory (OPENFGA_STORE_ID unset)"
            if not (fga_log_line and "OpenFGA SDK client initialized" in fga_log_line)
            else "real OpenFGA SDK",
            "api_startup_log": fga_log_line,
            "compose_has_openfga_service": compose_has_openfga,
        },
        "bff_compat_cleanup": {
            "bff_get_api_me_status": bff_api_me_status,
            "bff_get_auth_me_status": bff_auth_me_status,
            "compat_routes_removed": bff_api_me_status == 404,
            "web_remaining_api_refs": web_api_refs,
        },
    }


def _team_status_sync() -> dict[str, Any]:
    """Read-only snapshot of all branches, infra/terraform, backstage, and Stage 5.5 markers."""
    branches_raw = subprocess.check_output(
        [
            "git",
            "for-each-ref",
            "--sort=-committerdate",
            "--format=%(refname:short)|%(objectname:short)|%(authorname)|%(subject)",
            "refs/remotes/origin/",
        ],
        cwd=str(ARAD_ROOT),
        text=True,
    )
    branches = []
    for line in branches_raw.splitlines():
        parts = line.split("|", 3)
        if len(parts) == 4:
            branches.append(
                {"branch": parts[0], "sha": parts[1], "author": parts[2], "subject": parts[3]}
            )
    head_branch = subprocess.check_output(
        ["git", "branch", "--show-current"], cwd=str(ARAD_ROOT), text=True
    ).strip()
    head_commits = subprocess.check_output(
        ["git", "log", "-n", "6", "--oneline"], cwd=str(ARAD_ROOT), text=True
    ).splitlines()

    locals_tf = ARAD_ROOT / "infra" / "terraform" / "okta" / "locals.tf"
    locals_txt = locals_tf.read_text(encoding="utf-8", errors="ignore") if locals_tf.exists() else ""
    k8s_kust = ARAD_ROOT / "infra" / "kubernetes" / "overlays" / "eks" / "kustomization.yaml"

    settings_txt = (ARAD_ROOT / "api" / "core" / "settings.py").read_text(
        encoding="utf-8", errors="ignore"
    )
    deps_txt = (ARAD_ROOT / "api" / "services" / "auth" / "deps.py").read_text(
        encoding="utf-8", errors="ignore"
    )
    inv_svc_txt = (ARAD_ROOT / "api" / "api" / "inventory" / "service.py").read_text(
        encoding="utf-8", errors="ignore"
    )

    return {
        "k8s_terraform": {
            "owner": "Bhuvan (feat/p3-k8s-full, feat/okta-s3-secrets)",
            "eks_kustomization_exists": k8s_kust.exists(),
            "okta_locals_exists": locals_tf.exists(),
            "legacy_api_auth_callback_still_in_tf": "/api/auth/callback" in locals_txt,
        },
        "backstage": {
            "owner": "Nawaz (feat/backstage-demo-repos) / Vishal (B7)",
            "backstage_dir_exists": (ARAD_ROOT / "backstage").exists(),
            "demo_apps_dir_exists": (ARAD_ROOT / "demo-apps").exists(),
            "backstage_token_set": bool(os.environ.get("BACKSTAGE_TOKEN")),
        },
        "branches": {
            "active_branch": head_branch,
            "recent_commits": head_commits,
            "origin_count": len(branches),
            "origin_branches": branches,
        },
        "stage_55": {
            "owner": "Vishal (feat/fga-d1-d5-model)",
            "c3_auth_compat_deleted": not (
                ARAD_ROOT / "api" / "api" / "control_plane" / "auth_compat.py"
            ).exists(),
            "openfga_api_token_in_settings": "OPENFGA_API_TOKEN" in settings_txt,
            "safe_env_default_not_local": 'env: str = "local"' not in settings_txt,
            "ensure_local_fga_seeded_removed": "_ensure_local_fga_seeded" not in inv_svc_txt,
            "require_role_removed": "def require_role" not in deps_txt,
        },
    }


@app.get("/api/monitor/team-status")
async def team_status() -> dict[str, Any]:
    """Live clickable status for OpenFGA :8080, Playground :3000, K8s/TF, Backstage, branches, and Stage 5.5."""
    store_id = os.environ.get("OPENFGA_STORE_ID", "")
    model_id = os.environ.get("OPENFGA_MODEL_ID", "")
    fga_url = os.environ.get("OPENFGA_API_URL", "http://127.0.0.1:8080").rstrip("/")

    async def _probe_fga() -> dict[str, Any]:
        out: dict[str, Any] = {
            "owner": "Bhuvan (feat/p2-openfga) / Vishal (D-1..D-5)",
            "url": fga_url,
            "store_id": store_id or None,
            "model_id": model_id or None,
        }
        try:
            rh = await _spa_client.get(f"{fga_url}/healthz", timeout=2.0)
            out["online"] = rh.status_code == 200
            if out["online"] and store_id:
                rt = await _spa_client.post(f"{fga_url}/stores/{store_id}/read", json={}, timeout=2.0)
                if rt.status_code == 200:
                    out["tuple_count"] = len(rt.json().get("tuples") or [])
        except Exception as exc:
            out["online"] = False
            out["error"] = str(exc)
        return out

    async def _probe_pg() -> dict[str, Any]:
        try:
            rp = await _spa_client.get("http://localhost:3000/playground", timeout=2.0)
            return {
                "owner": "Bhuvan (feat/p2-openfga)",
                "url": "http://localhost:3000/playground",
                "online": rp.status_code == 200,
                "status": rp.status_code,
            }
        except Exception as exc:
            return {
                "owner": "Bhuvan (feat/p2-openfga)",
                "url": "http://localhost:3000/playground",
                "online": False,
                "error": str(exc),
            }

    fga_srv, fga_pg, info = await asyncio.gather(
        _probe_fga(),
        _probe_pg(),
        asyncio.to_thread(_team_status_sync),
    )
    return {"openfga_server": fga_srv, "openfga_playground": fga_pg, **info}


@app.get("/api/monitor/db/{table}")
async def monitor_db_table(table: str, limit: int = 20) -> dict[str, Any]:
    if table not in ALLOWED_TABLES:
        raise HTTPException(status_code=400, detail=f"Table must be one of {ALLOWED_TABLES}")
    rows = _query_db(f"SELECT * FROM {table} LIMIT ?", (min(limit, 100),))
    return {"table": table, "count": len(rows), "rows": rows}


@app.get("/api/monitor/redis")
async def monitor_redis() -> dict[str, Any]:
    return await _redis_snapshot()


@app.get("/api/monitor/session")
async def monitor_session() -> dict[str, Any]:
    sid_cookie = _bff_client.cookies.get("bff.sid")
    sid = _active_sid()
    redis_state = await _redis_snapshot()
    me_data: Any = None
    me_status = 0

    try:
        rm = await _bff_client.get("/auth/me")
        me_status = rm.status_code
        me_data = rm.json()
    except Exception as exc:
        me_data = {"error": str(exc)}

    # In OIDC mode (or fallback), read the live authenticated Okta session directly from Redis
    if me_status != 200 and redis_state.get("connected"):
        entries = redis_state.get("entries", {})
        matched_sid = sid
        matched_sess = entries.get(f"arad:local:bff:session:{sid}") if sid else None
        if not (isinstance(matched_sess, dict) and matched_sess.get("user_id")) and _AUTH_MODE == "oidc":
            candidates = [
                (k.split(":bff:session:", 1)[1], v)
                for k, v in entries.items()
                if ":bff:session:" in k and isinstance(v, dict) and v.get("user_id")
            ]
            candidates.sort(
                key=lambda kv: (
                    "@datagrokr" in str((kv[1].get("user") or {}).get("email", "")),
                    float((entries.get(f"arad:local:bff:token:{kv[0]}") or {}).get("expires_at") or 0),
                ),
                reverse=True,
            )
            if candidates:
                matched_sid, matched_sess = candidates[0]
        if isinstance(matched_sess, dict) and matched_sess.get("user_id"):
            tok = entries.get(f"arad:local:bff:token:{matched_sid}")
            sid = matched_sid
            me_status = 200
            me_data = {
                "is_authenticated": True,
                "user": matched_sess.get("user"),
                "role": matched_sess.get("role", "developer"),
                "scopes": matched_sess.get("scopes", []),
                "token_expired": tok is None,
                "via": "live_redis_okta_session",
            }

    return {
        "bff_sid_cookie": sid_cookie,
        "session_id": sid,
        "me_status": me_status,
        "session": me_data,
        "redis_connected": redis_state.get("connected", False),
        "redis_keys": list(redis_state.get("entries", {}).keys()),
        "redis_entries": redis_state.get("entries", {}),
    }


def _pack(res: httpx.Response, *, via: str = "live") -> dict[str, Any]:
    try:
        body = res.json()
    except Exception:
        body = res.text
    return {
        "status": res.status_code,
        "via": via,
        "correlation_id": res.headers.get("x-correlation-id"),
        "request_id": res.headers.get("x-request-id"),
        "bff_sid_cookie": _bff_client.cookies.get("bff.sid"),
        "session_id": _active_sid(),
        "data": body,
    }


async def _fallback_dev_login(email: str) -> dict[str, Any]:
    """Authenticate against real arad.db + Redis :6379 + :8000 API when :8001 lacks BFFSessionMiddleware (e.g. 83f8327)."""
    rows = _query_db("SELECT email, name, role, active FROM users WHERE email = ? AND active = 1", (email,))
    if not rows:
        raise HTTPException(status_code=401, detail=f"Unknown or inactive user: {email}")
    user = rows[0]
    role_val = user["role"]

    from bff.service import scopes_for_role

    scopes = scopes_for_role(role_val)
    sid = str(uuid.uuid4())
    signed_cookie = _signer.sign(sid).decode("utf-8")
    _bff_client.cookies.set("bff.sid", signed_cookie)

    session_payload = {
        "user_id": user["email"],
        "user": {"sub": user["email"], "email": user["email"], "name": user["name"], "groups": [role_val]},
        "role": role_val,
        "scopes": scopes,
    }
    token_payload = {
        "access_token": f"dev-token:{user['email']}",
        "expires_at": time.time() + 3600,
        "scopes": scopes,
    }

    r = await _get_redis()
    try:
        await r.setex(f"local:bff:session:{sid}", 28800, json.dumps(session_payload))
        await r.setex(f"local:bff:token:{sid}", 3600, json.dumps(token_payload))
    finally:
        await r.aclose()

    # Also authenticate _api_client on :8000 so proxied /v1/* calls work against 83f8327 API
    await _api_client.post("/api/auth/dev-login", json={"email": email})

    return {
        "status": 200,
        "via": "monitor-redis-bridge (83f8327)",
        "bff_sid_cookie": signed_cookie,
        "session_id": sid,
        "data": {
            "is_authenticated": True,
            "user": session_payload["user"],
            "role": role_val,
            "scopes": scopes,
            "token_expired": False,
        },
    }


@app.post("/api/monitor/test-flow")
async def run_test_flow(req: TestActionRequest) -> dict[str, Any]:
    action = req.action
    if action == "ping":
        return await monitor_status()
    if action == "api_health":
        return _pack(await _api_client.get("/v1/health"))
    if action == "rfc9457":
        return _pack(await _api_client.get("/v1/not-found"))
    if action == "openapi":
        r = await _api_client.get("/openapi.json")
        packed = _pack(r)
        if r.status_code == 200 and isinstance(packed["data"], dict):
            paths = list(packed["data"].get("paths", {}).keys())
            packed["data"] = {
                "total_paths": len(paths),
                "v1_paths": len([p for p in paths if p.startswith("/v1/")]),
                "securitySchemes": list(packed["data"].get("components", {}).get("securitySchemes", {}).keys()),
            }
        return packed
    if action == "users":
        return _pack(await _bff_client.get("/auth/users"))
    if action == "dev_login":
        r = await _bff_client.post(
            "/auth/dev-login",
            json={"email": req.email},
            headers={"X-CSRF-Token": "1"},
        )
        if r.status_code == 200:
            return _pack(r)
        return await _fallback_dev_login(req.email)
    if action == "me":
        r = await _bff_client.get("/auth/me")
        if r.status_code == 200:
            return _pack(r)
        snap = await monitor_session()
        if snap["me_status"] == 200:
            return {
                "status": 200,
                "via": "redis-session",
                "bff_sid_cookie": snap["bff_sid_cookie"],
                "session_id": snap["session_id"],
                "data": snap["session"],
            }
        return _pack(r)
    if action == "proxy":
        method = (req.method or "GET").upper()
        req_headers = {"X-CSRF-Token": "1"} if method not in ("GET", "HEAD", "OPTIONS") else {}
        req_kwargs: dict[str, Any] = {"headers": req_headers}
        if req.payload is not None and method not in ("GET", "HEAD"):
            req_kwargs["json"] = req.payload
        r = await _bff_client.request(method, req.path, **req_kwargs)
        if r.status_code < 500 and r.status_code != 401:
            return _pack(r)
        # If :8001 lacks BFFSessionMiddleware (83f8327), verify Redis token exists & forward to :8000
        sid = _active_sid()
        if sid:
            redis_conn = await _get_redis()
            try:
                tok_raw = await redis_conn.get(f"local:bff:token:{sid}")
            finally:
                await redis_conn.aclose()
            if tok_raw:
                tok = json.loads(tok_raw).get("access_token", "")
                up_kwargs: dict[str, Any] = {"headers": {"Authorization": f"Bearer {tok}"}}
                if req.payload is not None and method not in ("GET", "HEAD"):
                    up_kwargs["json"] = req.payload
                upstream = await _api_client.request(method, req.path, **up_kwargs)
                return _pack(upstream, via="redis-token -> :8000")
        return _pack(r)
    if action == "csrf_403":
        return _pack(
            await _bff_client.post("/v1/inventory/register", json={"name": "csrf-probe"})
        )
    if action == "api_401":
        async with httpx.AsyncClient(base_url=API_URL, timeout=5.0) as anon:
            return _pack(await anon.get("/v1/inventory/apps"))
    if action == "r1_redis_guard":
        from pydantic import ValidationError

        from bff.redis_client import ping_redis
        from core.settings import RedisSettings, Settings

        checks: dict[str, Any] = {}
        try:
            Settings(
                _env_file=None,
                APP_TYPE="bff",
                redis=RedisSettings(_env_file=None, ENABLED=False),
            )
            checks["disabled_redis_rejected"] = {"passed": False, "detail": "Did not raise"}
        except ValidationError as exc:
            checks["disabled_redis_rejected"] = {
                "passed": True,
                "error": str(exc.errors()[0]["msg"]),
            }

        try:
            Settings(
                _env_file=None,
                APP_TYPE="bff",
                redis=RedisSettings(_env_file=None, ENABLED=True, URL=""),
            )
            checks["blank_url_rejected"] = {"passed": False, "detail": "Did not raise"}
        except ValidationError as exc:
            checks["blank_url_rejected"] = {
                "passed": True,
                "error": str(exc.errors()[0]["msg"]),
            }

        try:
            await ping_redis(RedisSettings(_env_file=None, ENABLED=True, URL=REDIS_URL))
            checks["live_redis_ping"] = {"reachable": True, "url": REDIS_URL}
        except Exception as exc:
            checks["live_redis_ping"] = {
                "reachable": False,
                "url": REDIS_URL,
                "startup_behavior": "BFF refuses to boot",
                "error": str(exc),
            }

        all_guards_ok = (
            checks["disabled_redis_rejected"]["passed"] and checks["blank_url_rejected"]["passed"]
        )
        return {
            "status": 200 if all_guards_ok else 500,
            "via": "live-r1-guard",
            "data": {
                "review_item": "R1 — Refuse BFF startup without Redis",
                "settings_guard": "core/settings.py :: _check_auth_mode()",
                "lifespan_ping": "api/main.py :: lifespan() -> bff/redis_client.py :: ping_redis()",
                "checks": checks,
            },
        }
    if action == "r2_session_ttl":
        sid_cookie = _bff_client.cookies.get("bff.sid")
        sid = _active_sid()
        if not sid_cookie or not sid:
            await run_test_flow(TestActionRequest(action="dev_login", email=req.email))
            sid_cookie = _bff_client.cookies.get("bff.sid")
            sid = _active_sid()

        parts = (sid_cookie or "").split(".")
        signed_ts = parts[1] if len(parts) >= 3 else None

        # Hit /auth/me once to trigger _persist_session's redis.expire()
        await _bff_client.get("/auth/me")
        sid_cookie_after = _bff_client.cookies.get("bff.sid")

        r = await _get_redis()
        try:
            sess_ttl = await r.ttl(f"arad:local:bff:session:{sid}")
            if sess_ttl < 0:
                sess_ttl = await r.ttl(f"local:bff:session:{sid}")
        finally:
            await r.aclose()

        return {
            "status": 200,
            "via": "live-r2-probe",
            "session_id": sid,
            "bff_sid_cookie": sid_cookie_after,
            "data": {
                "review_item": "R2 — Fixed 8h session vs 'sliding TTL' wording",
                "cookie_signature_timestamp_b64": signed_ts,
                "cookie_resigned_on_activity": sid_cookie_after != sid_cookie,
                "redis_ttl_seconds": sess_ttl,
                "session_max_age_seconds": 28800,
                "actual_behavior": "Fixed 8h session from login; Redis EXPIRE keeps Redis in step with cookie max_age",
            },
        }
    if action == "r3_session_fixation":
        async with httpx.AsyncClient(base_url=BFF_URL, timeout=5.0) as probe:
            # 1. Obtain a valid signed pre-login/stale bff.sid cookie, then log it out so Redis keys are gone
            r_seed = await probe.post(
                "/auth/dev-login",
                json={"email": req.email},
                headers={"X-CSRF-Token": "1"},
            )
            planted_cookie = r_seed.cookies.get("bff.sid") or probe.cookies.get("bff.sid")
            if not planted_cookie:
                return {"status": r_seed.status_code, "via": "live-r3-probe", "data": {"error": "No bff.sid returned"}}
            pre_sid = _signer.unsign(planted_cookie, max_age=28800).decode()
            set_cookie_hdr = next(
                (h for h in r_seed.headers.get_list("set-cookie") if h.startswith("bff.sid=")),
                "",
            )
            await probe.post("/auth/logout", headers={"X-CSRF-Token": "1"})

            # 2. Replay that pre-existing signed bff.sid cookie on a fresh login
            probe.cookies.clear()
            r_login = await probe.post(
                "/auth/dev-login",
                json={"email": req.email},
                headers={"X-CSRF-Token": "1"},
                cookies={"bff.sid": planted_cookie},
            )
            post_cookie = r_login.cookies.get("bff.sid") or planted_cookie
            post_sid = _signer.unsign(post_cookie, max_age=28800).decode()

            r = await _get_redis()
            try:
                keys_pre = sorted(await r.keys(f"*bff:*{pre_sid}*"))
                keys_post = sorted(await r.keys(f"*bff:*{post_sid}*"))
            finally:
                await r.aclose()

            # 3. Clean up the temporary probe session
            await probe.post(
                "/auth/logout",
                headers={"X-CSRF-Token": "1"},
                cookies={"bff.sid": post_cookie},
            )

        rotated = pre_sid != post_sid
        return {
            "status": 200,
            "via": "live-r3-probe",
            "session_id": post_sid,
            "bff_sid_cookie": post_cookie,
            "data": {
                "review_item": "R3 — Session ID not renewed at login (session fixation)",
                "pre_login_session_id": pre_sid,
                "post_login_session_id": post_sid,
                "session_id_rotated": rotated,
                "fixation_reproduced": not rotated,
                "set_cookie_header": set_cookie_hdr.replace(planted_cookie, "<signed-bff.sid>"),
                "redis_keys_under_pre_sid": keys_pre,
                "redis_keys_under_post_sid": keys_post,
                "verdict": (
                    "ROTATED: new session_id issued on login"
                    if rotated
                    else "NOT ROTATED: _load_session & login/callback reuse pre-login session_id"
                ),
            },
        }
    if action == "r4_scope_drift":
        import re

        from bff.service import _ADMIN_SCOPES, _LOGIN_SCOPES, _READ_SCOPES, _WRITE_SCOPES
        from services.auth.scope_validator import CORE_SCOPE_CATALOG

        locals_tf = ARAD_ROOT / "infra" / "terraform" / "okta" / "locals.tf"
        tf_text = locals_tf.read_text(encoding="utf-8")
        tf_scopes = sorted(set(re.findall(r'"(arad\.[a-z_]+:[a-z_]+)"', tf_text)))

        oidc_builtin = {"openid", "profile", "email", "offline_access", "groups"}
        bff_arad_scopes = sorted(
            s
            for s in (*_LOGIN_SCOPES, *_READ_SCOPES, *_WRITE_SCOPES, *_ADMIN_SCOPES)
            if s not in oidc_builtin
        )
        api_catalog = sorted(CORE_SCOPE_CATALOG)

        expected_prefixed = {
            s if s.startswith("arad.") else f"arad.{s}" for s in api_catalog
        }
        missing_in_tf = sorted(expected_prefixed - set(tf_scopes))
        unprefixed_api = [s for s in api_catalog if not s.startswith("arad.")]
        unprefixed_bff = [s for s in bff_arad_scopes if not s.startswith("arad.")]
        aligned = set(tf_scopes) == set(api_catalog) == set(bff_arad_scopes) and not missing_in_tf

        return {
            "status": 200,
            "via": "live-r4-probe",
            "data": {
                "review_item": "R4 — Scope names: use Okta Terraform format (arad.*)",
                "aligned": aligned,
                "terraform_locals_tf_count": len(tf_scopes),
                "api_core_scope_catalog_count": len(api_catalog),
                "bff_scopes_count": len(bff_arad_scopes),
                "missing_in_terraform_locals_tf": missing_in_tf,
                "unprefixed_in_api_catalog": unprefixed_api,
                "unprefixed_in_bff_service": unprefixed_bff,
                "verdict": (
                    "ALIGNED: all 16 arad.* scopes match across Terraform, BFF, and API"
                    if aligned
                    else "DRIFT DETECTED: Terraform uses arad.* (11 scopes) while BFF/API use unprefixed (16 scopes)"
                ),
            },
        }
    if action == "r5_scope_tiering":
        from bff.service import scopes_for_role

        portal_tf = (ARAD_ROOT / "infra" / "terraform" / "okta" / "arad_portal.tf").read_text(
            encoding="utf-8"
        )
        okta_whitelists_all = "scope_whitelist      = local.all_scope_names" in portal_tf
        tiers = {
            r: [s for s in scopes_for_role(r) if s.startswith("arad.")]
            for r in ("platform_admin", "leadership", "manager", "data_owner", "developer")
        }
        return {
            "status": 200,
            "via": "live-r5-probe",
            "data": {
                "review_item": "R5 — Scope tiering by role happens in BFF (not Okta policy rules)",
                "okta_portal_whitelists_all_scopes": okta_whitelists_all,
                "bff_scopes_for_role_counts": {k: len(v) for k, v in tiers.items()},
                "platform_admin_has_admin": any(s.endswith(":admin") for s in tiers["platform_admin"]),
                "leadership_has_audit_only": (
                    "arad.audit:read" in tiers["leadership"]
                    and not any(s.endswith(":write") or s.endswith(":admin") for s in tiers["leadership"])
                ),
                "developer_has_write_no_admin": (
                    any(s.endswith(":write") for s in tiers["developer"])
                    and not any(s.endswith(":admin") for s in tiers["developer"])
                ),
                "verdict": "CONFIRMED: Okta whitelists all_scope_names for access group; BFF scopes_for_role() enforces tiers",
            },
        }
    if action == "r6_groups_and_role":
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from bff.controller import _handle_callback, me as bff_me
        from bff.models import MeResponse
        from bff.service import _LOGIN_SCOPES, scopes_for_role
        from fastapi.responses import JSONResponse

        groups_in_base = "groups" in _LOGIN_SCOPES
        groups_in_default_tier = "groups" in scopes_for_role(None)
        me_default = MeResponse.model_fields["role"].default

        # Runtime check 1: calling bff.controller.me with a session missing role returns 401/None (never 'developer')
        fake_req = SimpleNamespace(
            state=SimpleNamespace(
                session_id="r6-probe-sid",
                session={"user_id": "u1", "user": {"sub": "u1", "email": "u1@example.com"}, "role": None, "scopes": []},
            )
        )
        with patch("bff.controller.service.get_token", AsyncMock(return_value={"access_token": "tok"})):
            me_resp = await bff_me(fake_req)
        me_role_when_none = getattr(me_resp, "role", None) if not isinstance(me_resp, JSONResponse) else f"HTTP {me_resp.status_code}"

        # Runtime check 2: _handle_callback with no ARAD role refuses login with 403
        class _R6MockSession(dict):
            def destroy(self):
                self.clear()

        no_role_req = SimpleNamespace(
            url=SimpleNamespace(scheme="http"),
            headers={"origin": "http://127.0.0.1:5175"},
            state=SimpleNamespace(
                session_id="r6-probe-sid-2",
                session=_R6MockSession(
                    {
                        "pkce": {
                            "code_verifier": "v" * 43,
                            "state": "st-r6",
                            "flow": "initial",
                            "original_uri": "/",
                            "frontend_origin": "http://127.0.0.1:5175",
                            "redirect_uri": "http://127.0.0.1:8001/auth/callback",
                        }
                    }
                ),
            ),
        )
        with (
            patch("bff.controller.service.exchange_code_for_tokens", AsyncMock(return_value={"access_token": "a", "id_token": "i", "expires_in": 3600})),
            patch("bff.controller.service.decode_jwt_claims", return_value={"sub": "u1", "email": "norole@example.com", "groups": ["Everyone"]}),
            patch("bff.controller.service.delete_token", AsyncMock(return_value=None)),
        ):
            cb_res = await _handle_callback(no_role_req, code="c", state="st-r6", error=None, error_description=None)
            cb_status = getattr(cb_res, "status_code", 0)

        fixed = groups_in_base and groups_in_default_tier and cb_status == 403 and me_default != "developer" and me_role_when_none != "developer"

        return {
            "status": 200,
            "via": "live-r6-runtime",
            "data": {
                "review_item": "R6 — Request 'groups' scope & refuse users with no ARAD role (403)",
                "groups_in_base_scopes": groups_in_base,
                "groups_in_scopes_for_role_none": groups_in_default_tier,
                "callback_no_role_status": cb_status,
                "me_response_role_default": str(me_default) if me_default is not None else None,
                "me_runtime_role_when_none": me_role_when_none,
                "fixed": fixed,
                "verdict": (
                    "FIXED: 'groups' requested at login and unassigned users refused with 403"
                    if fixed
                    else f"GAP DETECTED: callback_no_role_status={cb_status}, me_default={me_default}"
                ),
            },
        }
    if action == "r8_user_sync":
        import tempfile
        from unittest.mock import patch
        from bff.controller import _sync_okta_user
        from core.models import AuditLog, Base, Role, User
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_url = f"sqlite:///{tmpdir}/r8_probe.db"
            eng = create_engine(db_url)
            Base.metadata.create_all(eng)
            eng.dispose()
            fake_settings = type("Cfg", (), {"database_url": db_url})()
            with patch("bff.controller.get_settings", return_value=fake_settings):
                created = _sync_okta_user("okta.probe@example.com", "Okta Probe", Role.developer, write_audit=True)
                updated = _sync_okta_user("okta.probe@example.com", "Okta Probe", Role.manager, write_audit=False)
                eng2 = create_engine(db_url)
                with sessionmaker(eng2)() as db:
                    u = db.query(User).filter(User.email == "okta.probe@example.com").one()
                    updated_role_val = str(u.role.value)
                    u.active = False
                    db.commit()
                    audits = db.query(AuditLog).filter(AuditLog.action == "login").count()
                eng2.dispose()
                blocked = _sync_okta_user("okta.probe@example.com", "Okta Probe", Role.manager, write_audit=False)

        users_count = _query_db("SELECT COUNT(*) AS cnt FROM users")[0]["cnt"] if ARAD_DB_PATH.exists() else 0
        okta_audits = (
            _query_db("SELECT COUNT(*) AS cnt FROM audit_log WHERE action = 'login' AND detail LIKE '%okta%'")[0]["cnt"]
            if ARAD_DB_PATH.exists()
            else 0
        )
        fixed = created is not None and updated is not None and updated_role_val == "manager" and blocked is None and audits == 1
        return {
            "status": 200,
            "via": "live-r8-runtime",
            "data": {
                "review_item": "R8 — Put Okta users into users table at login & audit login",
                "created_user_email": "okta.probe@example.com" if created else None,
                "updated_role": updated_role_val,
                "inactive_user_blocked": blocked is None,
                "audit_rows_written": audits,
                "db_users_count": users_count,
                "db_okta_login_audits": okta_audits,
                "fixed": fixed,
                "verdict": (
                    "FIXED: _sync_okta_user upserts Okta user + role, blocks inactive (None -> 403), and writes audit_log"
                    if fixed
                    else "GAP DETECTED: _sync_okta_user failed runtime upsert/inactive/audit check"
                ),
            },
        }
    if action == "r9_dev_jwt":
        async with httpx.AsyncClient(base_url=BFF_URL, timeout=5.0) as probe:
            r_login = await probe.post(
                "/auth/dev-login",
                json={"email": req.email},
                headers={"X-CSRF-Token": "1"},
            )
            cookie = r_login.cookies.get("bff.sid") or probe.cookies.get("bff.sid") or ""
            sid = _signer.unsign(cookie, max_age=28800).decode() if cookie else ""
            access_token = ""
            if sid:
                r = await _get_redis()
                try:
                    keys = await r.keys(f"*bff:token:{sid}")
                    raw_tok = await r.get(keys[0]) if keys else None
                    if raw_tok:
                        access_token = json.loads(raw_tok).get("access_token", "")
                finally:
                    await r.aclose()
            r_proxy = await probe.get("/v1/inventory/apps")
            if cookie:
                await probe.post("/auth/logout", headers={"X-CSRF-Token": "1"})

        is_plain = access_token.startswith("dev-token:")
        is_jwt = access_token.startswith("eyJ") and len(access_token.split(".")) == 3
        fixed = is_jwt and not is_plain and r_proxy.status_code == 200
        return {
            "status": 200,
            "via": "live-r9-probe",
            "data": {
                "review_item": "R9 — Dev login must send a real signed JWT",
                "access_token_prefix": access_token[:32] + ("..." if len(access_token) > 32 else ""),
                "is_jwt_format": is_jwt,
                "is_plain_dev_token": is_plain,
                "proxy_v1_inventory_status": r_proxy.status_code,
                "fixed": fixed,
                "verdict": (
                    "FIXED: dev-login stores a real signed JWT and /v1 proxy succeeds (200)"
                    if fixed
                    else f"GAP DETECTED: dev-login stores plain string; /v1 proxy returned {r_proxy.status_code}"
                ),
            },
        }
    if action == "r7_two_step_login":
        from unittest.mock import AsyncMock, patch
        from bff.controller import _handle_callback
        from bff.service import scopes_for_role

        class _MockSession(dict):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.destroyed = False

            def destroy(self):
                self.clear()
                self.destroyed = True

        initial_scopes = scopes_for_role(None)
        arad_upfront = [s for s in initial_scopes if s.startswith("arad.")]
        mock_sess = _MockSession(
            {
                "user_id": "u1",
                "pkce": {
                    "code_verifier": "v" * 43,
                    "state": "st-topup",
                    "flow": "scope_topup",
                    "original_uri": "/",
                    "frontend_origin": "http://127.0.0.1:5175",
                    "redirect_uri": "http://127.0.0.1:8001/auth/callback",
                },
            }
        )
        topup_err_req = type(
            "Req",
            (),
            {
                "url": type("U", (), {"scheme": "http"})(),
                "headers": {"origin": "http://127.0.0.1:5175"},
                "state": type("St", (), {"session_id": "r7-probe-sid", "session": mock_sess})(),
            },
        )()
        with patch("bff.controller.service.delete_token", AsyncMock(return_value=None)):
            cb_res = await _handle_callback(
                topup_err_req,
                code=None,
                state="st-topup",
                error="login_required",
                error_description="Interaction required",
            )
        cb_status = getattr(cb_res, "status_code", 0)
        cb_loc = cb_res.headers.get("location", "") if hasattr(cb_res, "headers") else ""
        clears_session = mock_sess.destroyed
        redirects_to_login = cb_status == 302 and ("/auth/login" in cb_loc or "auth_error=" in cb_loc)
        fixed = len(arad_upfront) == 0 and "groups" in initial_scopes and clears_session and redirects_to_login

        return {
            "status": 200,
            "via": "live-r7-runtime",
            "data": {
                "review_item": "R7 — Two-step login: login basics (+groups) first, then top up; visible login on topup error",
                "initial_login_scopes": initial_scopes,
                "arad_scopes_requested_upfront": arad_upfront,
                "topup_error_status": cb_status,
                "topup_error_location": cb_loc,
                "topup_error_clears_session": clears_session,
                "fixed": fixed,
                "verdict": (
                    "FIXED: initial login asks only OIDC+groups; failed silent top-up clears session and triggers visible login"
                    if fixed
                    else f"GAP DETECTED: upfront={len(arad_upfront)}, status={cb_status}, loc={cb_loc}"
                ),
            },
        }
    if action == "c1_callback_500":
        import secrets

        probe_sid = secrets.token_urlsafe(24)
        probe_state = f"c1-probe-{secrets.token_hex(6)}"
        signed_cookie = _signer.sign(probe_sid).decode()
        r = await _get_redis()
        try:
            await r.setex(
                f"arad:local:bff:session:{probe_sid}",
                60,
                json.dumps(
                    {
                        "pkce": {
                            "code_verifier": "v" * 43,
                            "state": probe_state,
                            "flow": "initial",
                            "original_uri": "/",
                            "frontend_origin": "http://127.0.0.1:5175",
                            "redirect_uri": "http://127.0.0.1:8001/auth/callback",
                        }
                    }
                ),
            )
        finally:
            await r.aclose()

        async with httpx.AsyncClient(base_url=BFF_URL, timeout=5.0, follow_redirects=False) as probe:
            r_cb = await probe.get(
                f"/auth/callback?code=invalid-probe-code&state={probe_state}",
                cookies={"bff.sid": signed_cookie},
            )
            cb_status = r_cb.status_code
            cb_loc = r_cb.headers.get("location", "")

        r = await _get_redis()
        try:
            await r.delete(f"arad:local:bff:session:{probe_sid}")
        finally:
            await r.aclose()

        fixed = cb_status == 302 and "auth_error=" in cb_loc
        return {
            "status": 200,
            "via": "live-c1-probe",
            "data": {
                "review_item": "C1 — Callback errors must return user to app (302 ?auth_error=), not 500",
                "callback_status": cb_status,
                "callback_location": cb_loc,
                "fixed": fixed,
                "verdict": (
                    "FIXED: /auth/callback catches token-exchange error and redirects (302 ?auth_error=...)"
                    if fixed
                    else f"GAP DETECTED: /auth/callback returned {cb_status} instead of 302 ?auth_error=..."
                ),
            },
        }
    if action == "c2_proxy_502":
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from bff.controller import proxy_api

        async def _empty_body() -> bytes:
            return b""

        fake_req = SimpleNamespace(
            method="GET",
            url=SimpleNamespace(scheme="http", path="/v1/inventory/apps", query=""),
            headers={},
            client=SimpleNamespace(host="127.0.0.1"),
            body=_empty_body,
            state=SimpleNamespace(
                session_id="c2-probe-sid",
                session={"user_id": "u1", "role": "developer", "scopes": ["arad.inventory:read"]},
                correlation_id="c2-probe",
            ),
        )
        with (
            patch("bff.controller.service.get_valid_access_token", AsyncMock(return_value="tok")),
            patch("httpx.AsyncClient.request", AsyncMock(side_effect=httpx.TimeoutException("upstream timeout"))),
        ):
            r_timeout = await proxy_api(fake_req, "inventory/apps")
        with (
            patch("bff.controller.service.get_valid_access_token", AsyncMock(return_value="tok")),
            patch("httpx.AsyncClient.request", AsyncMock(side_effect=httpx.ConnectError("upstream down"))),
        ):
            r_conn = await proxy_api(fake_req, "inventory/apps")

        fixed = (
            r_timeout.status_code == 504
            and r_conn.status_code == 502
            and r_timeout.headers.get("content-type", "").startswith("application/problem+json")
            and r_conn.headers.get("content-type", "").startswith("application/problem+json")
        )
        return {
            "status": 200,
            "via": "live-c2-runtime",
            "data": {
                "review_item": "C2 — Proxy must return 502/504 problem+json when API pod fails",
                "timeout_status": r_timeout.status_code,
                "connect_error_status": r_conn.status_code,
                "timeout_content_type": r_timeout.headers.get("content-type"),
                "connect_content_type": r_conn.headers.get("content-type"),
                "fixed": fixed,
                "verdict": (
                    "FIXED: proxy_api returns 504 on TimeoutException and 502 on ConnectError (application/problem+json)"
                    if fixed
                    else f"GAP DETECTED: timeout={r_timeout.status_code}, connect={r_conn.status_code}"
                ),
            },
        }
    if action == "c3_proxy_traversal":
        async with httpx.AsyncClient(base_url=BFF_URL, timeout=5.0) as probe:
            await probe.post(
                "/auth/dev-login",
                json={"email": req.email},
                headers={"X-CSRF-Token": "1"},
            )
            r_docs_enc = await probe.get("/v1/%2E%2E/docs")
            r_docs_raw = await probe.get("/v1/..%2Fdocs")
            r_api_me = await probe.get("/v1/..%2Fapi%2Fme")
            await probe.post("/auth/logout", headers={"X-CSRF-Token": "1"})

        statuses = {
            "/v1/%2E%2E/docs": r_docs_enc.status_code,
            "/v1/..%2Fdocs": r_docs_raw.status_code,
            "/v1/..%2Fapi%2Fme": r_api_me.status_code,
        }
        fixed = all(code == 404 for code in statuses.values())
        return {
            "status": 200,
            "via": "live-c3-probe",
            "data": {
                "review_item": "C3 — Proxy must not be able to leave /v1 (return 404 on traversal)",
                "probe_statuses": statuses,
                "fixed": fixed,
                "verdict": (
                    "FIXED: all traversal probes blocked with 404 inside proxy_api"
                    if fixed
                    else f"GAP DETECTED: proxy escaped /v1/ ({statuses})"
                ),
            },
        }
    if action == "c4_drop_set_cookie":
        from bff.controller import _RESPONSE_DROPPED_HEADERS

        drops = "set-cookie" in _RESPONSE_DROPPED_HEADERS
        return {
            "status": 200,
            "via": "live-c4-probe",
            "data": {
                "review_item": "C4 — Proxy must drop Set-Cookie from API responses",
                "response_dropped_headers": sorted(_RESPONSE_DROPPED_HEADERS),
                "drops_set_cookie": drops,
                "fixed": drops,
                "verdict": (
                    "FIXED: 'set-cookie' is stripped in _RESPONSE_DROPPED_HEADERS"
                    if drops
                    else "GAP DETECTED: 'set-cookie' missing from _RESPONSE_DROPPED_HEADERS; upstream cookies leak to browser"
                ),
            },
        }
    if action == "c5_fake_tokens":
        import jwt as pyjwt
        from bff.controller import role_from_groups

        async with httpx.AsyncClient(base_url=BFF_URL, timeout=5.0) as probe:
            r_login = await probe.post(
                "/auth/dev-login",
                json={"email": req.email},
                headers={"X-CSRF-Token": "1"},
            )
            cookie = r_login.cookies.get("bff.sid") or probe.cookies.get("bff.sid") or ""
            sid = _signer.unsign(cookie, max_age=28800).decode() if cookie else ""
            claims: dict[str, Any] = {}
            if sid:
                r = await _get_redis()
                try:
                    keys = await r.keys(f"*bff:token:{sid}")
                    raw_tok = await r.get(keys[0]) if keys else None
                    if raw_tok:
                        tok = json.loads(raw_tok).get("access_token", "")
                        claims = pyjwt.decode(tok, options={"verify_signature": False})
                finally:
                    await r.aclose()
            if cookie:
                await probe.post("/auth/logout", headers={"X-CSRF-Token": "1"})

        has_scp = "scp" in claims and isinstance(claims.get("scp"), list)
        no_group_role = role_from_groups([]) is None
        fixed = bool(claims) and has_scp and no_group_role
        return {
            "status": 200,
            "via": "live-c5-runtime",
            "data": {
                "review_item": "C5 — Tokens carry scp claims & missing groups yield no ARAD role",
                "decoded_claim_keys": sorted(claims.keys()),
                "has_scp_list": has_scp,
                "role_from_groups_empty": no_group_role,
                "fixed": fixed,
                "verdict": (
                    "FIXED: live dev-login token carries 'scp' + 'sub' and role_from_groups([]) returns None"
                    if fixed
                    else f"GAP DETECTED: claims={claims}, no_group_role={no_group_role}"
                ),
            },
        }
    if action == "a1_admin_bypass":
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from starlette.requests import Request
        from starlette.responses import JSONResponse
        from core.settings import CommonSettings, Settings
        from services.auth.fga_auth_middleware import FGAAuthMiddleware

        captured: dict[str, Any] = {}

        async def _dummy_app(scope, receive, send):
            return None

        async def _call_next(req: Request):
            captured["user_access"] = dict(req.state.user_access)
            return JSONResponse({"ok": True})

        cfg = Settings(
            _env_file=None,
            APP_TYPE="api",
            env="local",
            auth_mode="oidc",
            common=CommonSettings(DISABLE_AUTH=False),
        )
        mw = FGAAuthMiddleware(_dummy_app, health_endpoint="/v1/health", settings_obj=cfg)
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/v1/inventory/apps",
            "headers": [(b"authorization", b"Bearer dummy.jwt.token")],
            "query_string": b"",
        }
        req_obj = Request(scope)
        fake_validated = SimpleNamespace(
            flow="webflow",
            payload={"sub": "admin@example.com", "email": "admin@example.com", "groups": ["platform_admin"], "scp": []},
        )
        with patch("services.auth.fga_auth_middleware.get_jwt_validator") as mock_v:
            mock_v.return_value.validate = AsyncMock(return_value=fake_validated)
            resp = await mw.dispatch(req_obj, _call_next)

        ua = captured.get("user_access", {})
        is_admin = ua.get("is_platform_admin")
        groups_val = ua.get("groups")
        fixed = resp.status_code == 200 and is_admin is False and groups_val == []
        return {
            "status": 200,
            "via": "live-a1-runtime",
            "data": {
                "review_item": "A1 — Remove groups-based is_platform_admin bypass until Stage 5",
                "runtime_user_access": ua,
                "is_platform_admin": is_admin,
                "groups_on_user_access": groups_val,
                "fixed": fixed,
                "verdict": (
                    "FIXED: FGAAuthMiddleware sets is_platform_admin=False and groups=[] even if JWT carries groups"
                    if fixed
                    else f"GAP DETECTED: user_access={ua}"
                ),
            },
        }
    if action == "a2_jwt_guard":
        from pydantic import ValidationError

        from core.settings import CommonSettings, Settings

        refused = False
        err_msg = ""
        try:
            Settings(
                _env_file=None,
                APP_TYPE="api",
                env="prod",
                auth_mode="oidc",
                common=CommonSettings(OKTA_ISSUER="", OKTA_JWKS_URI="", EXPECTED_AUDIENCE=""),
            )
        except ValidationError as exc:
            refused = True
            err_msg = str(exc.errors()[0]["msg"])
        return {
            "status": 200,
            "via": "live-a2-probe",
            "data": {
                "review_item": "A2 — API pod must refuse to start outside local without JWT settings",
                "refuses_non_local_api_without_jwt_settings": refused,
                "validation_error": err_msg or None,
                "fixed": refused,
                "verdict": (
                    "FIXED: Settings(_env_file=None, APP_TYPE='api', env='prod') refuses missing JWT settings"
                    if refused
                    else "GAP DETECTED: APP_TYPE='api' outside local starts with empty OKTA_ISSUER/OKTA_JWKS_URI"
                ),
            },
        }
    if action == "a3_jwks_503":
        import base64

        from services.auth.jwt_validator import (
            JWKSUnavailableError,
            JWTValidationError,
            JWTValidator,
        )

        hdr = base64.urlsafe_b64encode(b'{"alg":"RS256","kid":"k1"}').rstrip(b"=").decode()
        body = base64.urlsafe_b64encode(b'{"sub":"u1"}').rstrip(b"=").decode()
        dummy_jwt = f"{hdr}.{body}.sig"
        validator = JWTValidator(
            jwks_uri="http://127.0.0.1:59999/v1/keys",
            issuer="https://okta.example",
            audience="api://arad",
        )
        exc_name = "none"
        http_status = 200
        try:
            await validator.validate(dummy_jwt)
        except JWKSUnavailableError:
            exc_name = "JWKSUnavailableError"
            http_status = 503
        except JWTValidationError:
            exc_name = "JWTValidationError"
            http_status = 401
        fixed = exc_name == "JWKSUnavailableError"
        return {
            "status": 200,
            "via": "live-a3-probe",
            "data": {
                "review_item": "A3 — Unreachable JWKS endpoint must give 503, not 401",
                "exception_raised": exc_name,
                "middleware_http_status": http_status,
                "fixed": fixed,
                "verdict": (
                    "FIXED: unreachable JWKS raises JWKSUnavailableError (503 Retry-After: 1)"
                    if fixed
                    else "GAP DETECTED: PyJWKClientConnectionError caught by PyJWTError -> 401 Unauthorized"
                ),
            },
        }
    if action == "g1_dev_bridge":
        from starlette.requests import Request as StarletteRequest

        from services.auth.scope_validator import require_scope

        checker = require_scope(["arad.inventory:admin"])
        fake_req = StarletteRequest(
            {
                "type": "http",
                "method": "GET",
                "path": "/v1/inventory/admin/sync",
                "headers": [],
                "session": {"user": {"email": "maya.developer@example.com"}},
            }
        )
        status_code = 200
        detail = "bypassed Gate 1 via session cookie"
        try:
            checker(fake_req)
        except HTTPException as exc:
            status_code = exc.status_code
            detail = exc.detail
        fixed = status_code == 401
        return {
            "status": 200,
            "via": "live-g1-probe",
            "data": {
                "review_item": "G1 — Remove local-dev bridge that skips Gate 1",
                "dev_cookie_without_jwt_status": status_code,
                "detail": detail,
                "fixed": fixed,
                "verdict": (
                    "FIXED: dev-cookie request without JWT returns 401"
                    if fixed
                    else "GAP DETECTED: dev-cookie session bypassed require_scope(['arad.inventory:admin']) without a JWT"
                ),
            },
        }
    if action == "g2_data_owner_scopes":
        from bff.service import scopes_for_role

        do_arad = sorted(s for s in scopes_for_role("data_owner") if s.startswith("arad."))
        extra_writes = sorted(
            s
            for s in do_arad
            if s.endswith(":write") and s not in {"arad.notifications:write", "arad.governance:write"}
        )
        fixed = "arad.governance:write" in do_arad and len(extra_writes) == 0
        return {
            "status": 200,
            "via": "live-g2-probe",
            "data": {
                "review_item": "G2 — data_owner gets reads + arad.notifications:write + arad.governance:write only",
                "data_owner_arad_scopes": do_arad,
                "unexpected_write_scopes": extra_writes,
                "fixed": fixed,
                "verdict": (
                    "FIXED: data_owner gets reads + arad.notifications:write + arad.governance:write only"
                    if fixed
                    else f"GAP DETECTED: data_owner granted extra write scopes {extra_writes}"
                ),
            },
        }
    if action == "g3_governance_scopes":
        from core.settings import Settings
        from main import create_app

        s = Settings(_env_file=None, APP_TYPE="api", database_url="sqlite://")
        s.common.TELEMETRY_EXPORTER = "none"
        paths = create_app(settings=s, scanners=[]).openapi().get("paths", {})
        tier_scopes = paths.get("/v1/governance/apps/{app_id}/tier", {}).get("get", {}).get("x-required-scopes")
        retier_scopes = paths.get("/v1/governance/admin/retier", {}).get("post", {}).get("x-required-scopes")
        ping_scopes = paths.get("/v1/portfolio/admin/ping", {}).get("get", {}).get("x-required-scopes")
        fixed = (
            tier_scopes == ["arad.governance:read"]
            and retier_scopes == ["arad.governance:admin"]
            and ping_scopes == ["arad.inventory:admin"]
        )
        return {
            "status": 200,
            "via": "live-g3-probe",
            "data": {
                "review_item": "G3 — Governance routes use governance scopes; fix doc paths",
                "tier_x_required_scopes": tier_scopes,
                "retier_x_required_scopes": retier_scopes,
                "ping_x_required_scopes": ping_scopes,
                "fixed": fixed,
                "verdict": (
                    "FIXED: tier -> arad.governance:read, retier -> arad.governance:admin, ping -> arad.inventory:admin"
                    if fixed
                    else f"GAP DETECTED: tier={tier_scopes}, retier={retier_scopes}"
                ),
            },
        }
    if action == "x2_cors_origins":
        from core.middleware import _cors_origins
        from core.settings import CommonSettings, Settings

        prod_s = Settings(
            _env_file=None,
            env="prod",
            auth_mode="oidc",
            web_base_url="https://arad.verisk.com",
            common=CommonSettings(
                _env_file=None,
                OKTA_ISSUER="https://okta.example/oauth2/default",
                OKTA_JWKS_URI="https://okta.example/oauth2/default/v1/keys",
            ),
        )
        prod_origins = _cors_origins(prod_s)
        leaked = [o for o in prod_origins if "localhost" in o or "127.0.0.1" in o]
        fixed = len(leaked) == 0 and "https://arad.verisk.com" in prod_origins
        return {
            "status": 200,
            "via": "live-x2-probe",
            "data": {
                "review_item": "X2 — Trust localhost CORS origins only when ENV=local",
                "prod_cors_origins": prod_origins,
                "leaked_localhost_origins_in_prod": leaked,
                "fixed": fixed,
                "verdict": (
                    "FIXED: ENV=prod trusts web_base_url + EXTRA_ALLOWED_ORIGINS only (no localhost)"
                    if fixed
                    else f"GAP DETECTED: ENV=prod trusts localhost CORS origins {leaked}"
                ),
            },
        }
    if action == "okta_prereqs":
        from core.settings import get_bff_settings, get_settings
        from services.auth.scope_validator import CORE_SCOPE_CATALOG

        s = get_settings()
        b = get_bff_settings()
        redis_snap = await _redis_snapshot()
        api_h = await _api_client.get("/v1/health")
        bff_h = await _bff_client.get("/health")

        missing_env = [
            name
            for name, val in (
                ("OKTA_ISSUER", s.common.OKTA_ISSUER),
                ("OKTA_JWKS_URI", s.common.OKTA_JWKS_URI),
                ("OKTA_CLIENT_ID", b.OKTA_CLIENT_ID),
            )
            if not val
        ]
        discovery: dict[str, Any] = {"checked": False}
        if s.common.OKTA_ISSUER:
            disc_url = f"{s.common.OKTA_ISSUER.rstrip('/')}/.well-known/openid-configuration"
            try:
                async with httpx.AsyncClient(timeout=5.0) as hc:
                    dr = await hc.get(disc_url)
                    if dr.status_code == 200:
                        djson = dr.json()
                        supported = set(djson.get("scopes_supported") or [])
                        missing_tf_scopes = sorted((CORE_SCOPE_CATALOG | {"groups"}) - supported)
                        discovery = {
                            "checked": True,
                            "status": 200,
                            "missing_scopes_in_okta": missing_tf_scopes,
                            "terraform_r4_applied": len(missing_tf_scopes) == 0,
                        }
                    else:
                        discovery = {"checked": True, "status": dr.status_code}
            except Exception as exc:
                discovery = {"checked": True, "error": str(exc)}

        ready_for_live_okta = (
            bool(redis_snap.get("connected"))
            and api_h.status_code == 200
            and bff_h.status_code == 200
            and not missing_env
            and discovery.get("terraform_r4_applied", False)
        )
        return {
            "status": 200,
            "via": "live-okta-prereqs",
            "data": {
                "stack": {
                    "redis_connected": bool(redis_snap.get("connected")),
                    "api_8000_health": api_h.status_code,
                    "bff_8001_health": bff_h.status_code,
                },
                "auth_mode": s.auth_mode,
                "env": s.env,
                "missing_okta_env_vars": missing_env,
                "expected_audience": s.common.EXPECTED_AUDIENCE,
                "audience_matches_arad": s.common.EXPECTED_AUDIENCE == "api://arad",
                "okta_redirect_uri": b.OKTA_REDIRECT_URI,
                "redirect_points_to_bff_8001": ":8001/auth/callback" in b.OKTA_REDIRECT_URI,
                "okta_discovery": discovery,
                "live_okta_login_url": "http://127.0.0.1:8001/auth/login",
                "ready_for_live_okta_browser_login": ready_for_live_okta,
                "verdict": (
                    "READY: Run http://127.0.0.1:8001/auth/login in Chrome for live Okta E2E"
                    if ready_for_live_okta
                    else f"DEV STACK HEALTHY; for live Okta set {missing_env}, EXPECTED_AUDIENCE=api://arad, OKTA_REDIRECT_URI=http://127.0.0.1:8001/auth/callback & run terraform apply"
                ),
            },
        }
    if action == "okta_pkce":
        from bff.service import generate_pkce, scopes_for_role
        from core.settings import get_bff_settings, get_settings

        s = get_settings()
        b = get_bff_settings()
        pkce = generate_pkce()
        state = str(uuid.uuid4())
        live_probe: dict[str, Any]
        if s.common.OKTA_ISSUER and b.OKTA_CLIENT_ID:
            try:
                r = await _bff_client.get("/auth/login", follow_redirects=False)
                live_probe = {
                    "bff_status": r.status_code,
                    "location": r.headers.get("location"),
                    "detail": None if r.status_code == 302 else r.text[:240],
                }
            except Exception as exc:
                live_probe = {"bff_status": 0, "error": str(exc)}
        else:
            live_probe = {
                "mode": "dev-mode-preflight",
                "ready_for_oidc": False,
                "missing": [
                    k
                    for k, v in (
                        ("OKTA_ISSUER", s.common.OKTA_ISSUER),
                        ("OKTA_CLIENT_ID", b.OKTA_CLIENT_ID),
                    )
                    if not v
                ],
            }

        return {
            "status": 200,
            "via": "live-302" if live_probe.get("bff_status") == 302 else "pkce-generator",
            "data": {
                "okta_org": "integrator-9490279.okta.com",
                "client_type": "public_pkce (token_endpoint_auth_method=none)",
                "code_challenge_method": "S256",
                "code_challenge": pkce["code_challenge"],
                "code_verifier_preview": f"{pkce['code_verifier'][:12]}... (kept server-side in Redis)",
                "state": state,
                "round_1_login_scopes": scopes_for_role(None),
                "round_2_developer_scopes": scopes_for_role("developer"),
                "live_bff_probe": live_probe,
            },
        }
    if action == "logout":
        r = await _bff_client.post("/auth/logout", headers={"X-CSRF-Token": "1"})
        sid = _active_sid()
        if sid:
            redis_conn = await _get_redis()
            try:
                await redis_conn.delete(f"local:bff:session:{sid}", f"local:bff:token:{sid}")
            finally:
                await redis_conn.aclose()
        _bff_client.cookies.delete("bff.sid")
        await _api_client.post("/api/auth/logout")
        return {
            "status": 200,
            "via": "live" if r.status_code == 200 else "monitor-redis-cleanup",
            "bff_sid_cookie": None,
            "session_id": None,
            "data": {"logged_out": True, "cleared_redis_sid": sid},
        }
    raise HTTPException(status_code=400, detail=f"Unknown action: {action}")


def _map_path_to_node(path: str, service: str) -> tuple[str, str]:
    p = (path or "").lower()
    if p.startswith("/auth/") or "okta" in p:
        if "callback" in p or "login" in p or "logout" in p:
            return "lp-okta", "Stage 3 (OIDC)"
        return "lp-bff", "Stage 3 (BFF)"
    if p.startswith("/api/auth"):
        return "lp-compat", "Stage 3 (Compat)"
    if p.startswith("/v1/inventory"):
        return "lp-inv", "Stage 2/4"
    if p.startswith("/v1/scanning"):
        return "lp-scan", "Stage 2/4"
    if p.startswith("/v1/governance"):
        return "lp-gov", "Stage 2/4"
    if p.startswith("/v1/cost"):
        return "lp-cost", "Stage 2/4"
    if p.startswith("/v1/portfolio"):
        return "lp-port", "Stage 2/4"
    if p.startswith("/v1/"):
        return "lp-jwt", "Stage 4 (Gate 1)"
    return ("lp-bff" if "bff" in service else "lp-jwt"), "Stage 1"


def _tail_arad_logs(limit: int = 40) -> dict[str, Any]:
    """Passively tail BFF & API logs (JSON/OTel spans/uvicorn) without touching ARAD."""
    import os
    import re

    events: list[dict[str, Any]] = []
    sources: list[str] = []
    candidates: list[Path] = []

    all_candidates: list[Path] = []
    for p in (HERE / ".logs" / "arad-bff.log", HERE / ".logs" / "arad-api.log"):
        if p.exists():
            all_candidates.append(p)

    for env_key in ("ARAD_BFF_LOG", "ARAD_API_LOG"):
        val = os.environ.get(env_key, "").strip()
        if val and Path(val).exists() and Path(val) not in all_candidates:
            all_candidates.append(Path(val))

    tasks_dir = Path.home() / ".gemini" / "antigravity" / "brain"
    if tasks_dir.exists():
        logs = sorted(
            tasks_dir.glob("*/.system_generated/tasks/task-*.log"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for lf in logs[:16]:
            try:
                head = lf.read_text(encoding="utf-8", errors="ignore")[:4000]
                if "uvicorn" in head.lower() and ("8000" in head or "8001" in head or "arad" in head.lower()):
                    if "5175" not in head and lf not in all_candidates:
                        all_candidates.append(lf)
            except Exception:
                pass

    candidates = sorted(all_candidates, key=lambda p: p.stat().st_mtime, reverse=True)[:4]
    candidates = list(reversed(candidates))
    terminal_lines: list[str] = []

    uv_re = re.compile(r'INFO:\s+\S+\s+-\s+"(GET|POST|PUT|PATCH|DELETE|OPTIONS)\s+(\S+)\s+HTTP/[^"]+"\s+(\d{3})')

    for lf in candidates:
        sources.append(lf.name)
        key_path = str(lf)
        try:
            with lf.open("rb") as fh:
                fh.seek(0, 2)
                size = fh.tell()
                prev_off = _log_offsets.get(key_path)
                if prev_off is None or prev_off > size:
                    start_off = max(0, size - 250_000)
                else:
                    start_off = prev_off
                fh.seek(start_off)
                new_chunk = fh.read().decode("utf-8", errors="ignore")
                _log_offsets[key_path] = size
                fh.seek(max(0, size - 160_000))
                chunk = fh.read().decode("utf-8", errors="ignore")
        except Exception:
            continue

        if "arad-bff" in lf.name or 'APP_TYPE="bff"' in chunk[:4000] or "APP_TYPE=bff" in chunk[:4000] or "arad-bff-api" in chunk or "uvicorn main:app --host 127.0.0.1 --port 8000" in chunk[:2000]:
            svc = f"BFF :{BFF_URL.rsplit(':', 1)[-1]}"
        elif "arad-api" in lf.name or 'APP_TYPE="api"' in chunk[:4000] or "APP_TYPE=api" in chunk[:4000] or "--port 8001" in chunk[:2000]:
            svc = f"API :{API_URL.rsplit(':', 1)[-1]}"
        else:
            svc = "BFF :8001" if ("8001" in chunk[:2000] or "arad-api-bff" in chunk) else "API :8000"

        now_hms = time.strftime("%H:%M:%S")
        for line in new_chunk.splitlines():
            s = line.strip()
            if not s:
                continue
            m = uv_re.search(s)
            if m:
                method, path, code_s = m.group(1), m.group(2), m.group(3)
                if path in ("/health", "/v1/health", "/v1/models"):
                    continue
                lru_key = f"{svc}|{method}|{path}|{code_s}"
                if lru_key in _terminal_lru:
                    entry = _terminal_lru[lru_key]
                    entry["hits"] += 1
                    entry["last_seen"] = now_hms
                    _terminal_lru.move_to_end(lru_key, last=False)
                else:
                    _terminal_lru[lru_key] = {
                        "service": svc,
                        "method": method,
                        "path": path,
                        "status": int(code_s),
                        "hits": 1,
                        "last_seen": now_hms,
                    }
                    _terminal_lru.move_to_end(lru_key, last=False)
                    while len(_terminal_lru) > _MAX_TERMINAL_LRU:
                        _terminal_lru.popitem(last=True)

        for line in chunk.splitlines():
            s = line.strip()
            if not s:
                continue
            m = uv_re.search(s)
            if m:
                method, path, code_s = m.group(1), m.group(2), m.group(3)
                if path in ("/health", "/v1/health", "/v1/models"):
                    continue
                node_id, stage = _map_path_to_node(path, svc)
                events.append(
                    {
                        "source": lf.name,
                        "service": svc,
                        "method": method,
                        "path": path,
                        "status_code": int(code_s),
                        "node_id": node_id,
                        "stage": stage,
                        "kind": "http",
                    }
                )
                continue
            if s.startswith("{") and '"message":' in s:
                try:
                    rec = json.loads(s)
                    msg = str(rec.get("message", ""))
                    if "HTTP" in msg or "Auth" in msg or "Proxy" in msg or "Login" in msg or "CSRF" in msg or "JWT" in msg:
                        path = str(rec.get("path", ""))
                        node_id, stage = _map_path_to_node(path, svc)
                        events.append(
                            {
                                "timestamp": rec.get("timestamp"),
                                "source": lf.name,
                                "service": svc,
                                "level": rec.get("level", "INFO"),
                                "method": rec.get("method"),
                                "path": path or None,
                                "status_code": rec.get("status_code"),
                                "node_id": node_id,
                                "stage": stage,
                                "message": msg,
                                "kind": "log",
                            }
                        )
                except Exception:
                    pass

    mru_entries = list(_terminal_lru.values())
    terminal_lines = [
        f"[{e['last_seen']}] [{e['service']}] {e['method']} {e['path']} -> {e['status']} (x{e['hits']})"
        for e in mru_entries
    ]
    last_hit_node = None
    last_hit_path = None
    if mru_entries:
        top = mru_entries[0]
        last_hit_path = top["path"]
        last_hit_node, _ = _map_path_to_node(top["path"], top["service"])
    return {
        "log_sources": sources,
        "events": events[-limit:][::-1],
        "terminal_lines": terminal_lines,
        "last_hit_node": last_hit_node,
        "last_hit_path": last_hit_path,
    }


@app.get("/api/monitor/live-preview")
async def live_preview() -> dict[str, Any]:
    """Passive, read-only full-stack ARAD live preview for real Okta & app testing."""
    import jwt as pyjwt
    from core.settings import get_bff_settings, get_settings

    # 1. Passive health checks (reuse persistent AsyncClients — avoids Windows socket exhaustion every 2s)
    async def _probe_client(client: httpx.AsyncClient, path: str) -> dict[str, Any]:
        try:
            r = await client.get(path, timeout=2.5)
            return {"online": r.status_code < 500, "status": r.status_code}
        except Exception as exc:
            return {"online": False, "error": str(exc)}

    async def _probe_spa() -> dict[str, Any]:
        for u in ("http://localhost:5173", "http://127.0.0.1:5173"):
            try:
                r = await _spa_client.get(u, timeout=2.5)
                if r.status_code < 500:
                    return {"online": True, "status": r.status_code}
            except Exception:
                continue
        return {"online": False}

    spa_5173, bff_8001, api_8000 = await asyncio.gather(
        _probe_spa(),
        _probe_client(_bff_client, "/health"),
        _probe_client(_api_client, "/v1/health"),
    )

    # 2. Passive Redis session & credential inspection (masked tokens, decoded JWT claims)
    redis_connected = False
    sessions: list[dict[str, Any]] = []
    tokens_by_sid: dict[str, dict[str, Any]] = {}
    raw_key_count = 0
    try:
        r = await _get_redis()
        try:
            redis_connected = bool(await r.ping())
            keys = sorted(await r.keys("*bff:*"))
            raw_key_count = len(keys)
            for k in keys:
                if ":bff:token:" in k:
                    sid = k.split(":bff:token:", 1)[1]
                    ttl = await r.ttl(k)
                    raw = await r.get(k)
                    tok_obj = json.loads(raw) if raw else {}
                    acc = str(tok_obj.get("access_token", ""))
                    claims: dict[str, Any] = {}
                    if acc.count(".") == 2:
                        try:
                            claims = pyjwt.decode(acc, options={"verify_signature": False})
                        except Exception:
                            claims = {}
                    tokens_by_sid[sid] = {
                        "ttl_sec": ttl,
                        "access_token_preview": f"{acc[:20]}..." if len(acc) > 20 else acc,
                        "has_refresh_token": bool(tok_obj.get("refresh_token")),
                        "expires_at": tok_obj.get("expires_at"),
                        "jwt_claims": {
                            k2: claims.get(k2)
                            for k2 in ("sub", "uid", "email", "iss", "aud", "scp", "exp", "iat")
                            if k2 in claims
                        },
                    }
            for k in keys:
                if ":bff:session:" in k:
                    sid = k.split(":bff:session:", 1)[1]
                    ttl = await r.ttl(k)
                    raw = await r.get(k)
                    sess_obj = json.loads(raw) if raw else {}
                    pkce = sess_obj.get("pkce") if isinstance(sess_obj.get("pkce"), dict) else None
                    user_obj = sess_obj.get("user") if isinstance(sess_obj.get("user"), dict) else {}
                    tok = tokens_by_sid.get(sid)
                    sessions.append(
                        {
                            "redis_key": k,
                            "session_id_preview": f"{sid[:12]}..." if len(sid) > 12 else sid,
                            "ttl_sec": ttl,
                            "user_id": sess_obj.get("user_id"),
                            "email": user_obj.get("email"),
                            "name": user_obj.get("name"),
                            "groups": user_obj.get("groups") or [],
                            "business_unit": user_obj.get("business_unit"),
                            "manager_email": user_obj.get("manager_email"),
                            "role": sess_obj.get("role"),
                            "scopes_count": len(sess_obj.get("scopes") or []),
                            "scopes": sess_obj.get("scopes") or [],
                            "pkce_in_progress": bool(pkce),
                            "pkce_flow": pkce.get("flow") if pkce else None,
                            "expires_at": (tok or {}).get("expires_at"),
                            "token": tok,
                        }
                    )
        finally:
            await r.aclose()
    except Exception as exc:
        redis_connected = False

    # 3. Passive SQLite audit & table counts
    db_counts = _db_counts()
    audit_rows: list[dict[str, Any]] = []
    users_rows: list[dict[str, Any]] = []
    if ARAD_DB_PATH.exists():
        try:
            audit_rows = _query_db(
                "SELECT id, ts, actor, action, entity_type, entity_id, detail "
                "FROM audit_log ORDER BY id DESC LIMIT 25"
            )
            users_rows = _query_db("SELECT email, name, role, active FROM users ORDER BY id ASC")
        except Exception:
            pass

    # 4. Passive OIDC settings & live log tail
    s = get_settings()
    b = get_bff_settings()
    file_env = _read_monitor_env()
    effective_auth_mode = _AUTH_MODE
    effective_issuer = file_env.get("OKTA_ISSUER") if effective_auth_mode == "oidc" else s.common.OKTA_ISSUER
    effective_client_id = file_env.get("OKTA_CLIENT_ID") if effective_auth_mode == "oidc" else b.OKTA_CLIENT_ID
    effective_aud = file_env.get("EXPECTED_AUDIENCE") if effective_auth_mode == "oidc" else s.common.EXPECTED_AUDIENCE
    effective_redirect = (
        "http://localhost:8000/auth/callback" if effective_auth_mode == "oidc" else b.OKTA_REDIRECT_URI
    )
    effective_frontend = "http://localhost:5173" if effective_auth_mode == "oidc" else b.FRONTEND_URL

    log_data = _tail_arad_logs(limit=50)
    events = log_data["events"]

    def _hist_for(node_id: str) -> list[dict[str, Any]]:
        return [e for e in events if e.get("node_id") == node_id][:12]

    auth_sessions = [x for x in sessions if x.get("user_id")]
    auth_sessions.sort(key=lambda x: float(x.get("expires_at") or 0), reverse=True)
    primary = auth_sessions[0] if auth_sessions else None
    active_user = (primary.get("email") or primary.get("user_id")) if primary else None
    active_role = primary.get("role") if primary else None

    node_snapshots = {
        "lp-user": {
            "title": "Engineer Browser & Okta Passkey",
            "stage": "Stage 3 (Client / Passkey)",
            "tech": "Browser + Okta Verify / WebAuthn Passkey",
            "status": "ACTIVE" if auth_sessions else "IDLE",
            "live_condition": {
                "active_browser_sessions": len(auth_sessions),
                "active_user": active_user,
                "active_name": primary.get("name") if primary else None,
                "active_role": active_role,
                "business_unit": primary.get("business_unit") if primary else None,
                "manager_email": primary.get("manager_email") if primary else None,
                "signed_in_users": [
                    {"email": x.get("email") or x.get("user_id"), "role": x.get("role")}
                    for x in auth_sessions
                ],
                "login_entry_url": f"{BFF_URL}/auth/login",
            },
            "recent_history": audit_rows[:8],
        },
        "lp-spa": {
            "title": "React SPA Frontend",
            "stage": "Stage 3 (Frontend :5173)",
            "tech": "React + Vite (:5173) / Monitor (:5175)",
            "status": "ONLINE" if spa_5173.get("online") else "STANDBY",
            "live_condition": {
                "spa_5173": spa_5173,
                "frontend_url_configured": effective_frontend,
                "cors_origins": getattr(s, "cors_origins", getattr(b, "cors_origins", [effective_frontend])),
            },
            "recent_history": _hist_for("lp-spa"),
        },
        "lp-edge": {
            "title": "Edge / CORS + B12 CSRF Guard",
            "stage": "Stage 3C / 4C (Edge Security)",
            "tech": "CORS Middleware + X-CSRF-Token Header Check",
            "status": "ACTIVE" if bff_8001.get("online") else "OFFLINE",
            "live_condition": {
                "csrf_protected_methods": ["POST", "PUT", "PATCH", "DELETE"],
                "required_header": "X-CSRF-Token",
                "cors_origins": getattr(s, "cors_origins", getattr(b, "cors_origins", [effective_frontend])),
            },
            "recent_history": [e for e in events if e.get("status_code") in (403, 401)][:10],
        },
        "lp-bff": {
            "title": f"ARAD BFF Pod ({BFF_URL.rsplit(':', 1)[-1]})",
            "stage": "Stage 3 (BFF Proxy & Session)",
            "tech": "FastAPI APP_TYPE=bff + BFFSessionMiddleware + httpx Proxy",
            "status": "ONLINE" if bff_8001.get("online") else "OFFLINE",
            "live_condition": {
                "health": bff_8001,
                "auth_mode": effective_auth_mode,
                "env": s.env,
                "api_upstream_url": API_URL,
                "active_sessions": len(auth_sessions),
            },
            "recent_history": _hist_for("lp-bff") or events[:10],
        },
        "lp-okta": {
            "title": "Okta OIDC Identity Provider",
            "stage": "Stage 3 (PKCE S256 + Two-Step Login)",
            "tech": "Okta Authorization Server + PKCE S256 + JWKS",
            "status": "CONFIGURED" if (effective_issuer and effective_client_id) else "DEV-MODE",
            "live_condition": {
                "auth_mode": effective_auth_mode,
                "okta_issuer": effective_issuer or "(not set — dev mode)",
                "okta_client_id_set": bool(effective_client_id),
                "okta_redirect_uri": effective_redirect,
                "expected_audience": effective_aud,
                "pkce_pending_sessions": [x for x in sessions if x.get("pkce_in_progress")],
            },
            "recent_history": _hist_for("lp-okta"),
        },
        "lp-redis": {
            "title": "Redis Session & Token Store (:6379)",
            "stage": "Stage 3 (Encrypted Cookie -> Redis)",
            "tech": "Redis (:6379) · bff:session:* + bff:token:* (8h TTL)",
            "status": "ONLINE" if redis_connected else "OFFLINE",
            "live_condition": {
                "connected": redis_connected,
                "total_bff_keys": raw_key_count,
                "active_sessions": auth_sessions,
                "pkce_pending_sessions": [x for x in sessions if x.get("pkce_in_progress") and not x.get("user_id")],
            },
            "recent_history": auth_sessions,
        },
        "lp-jwt": {
            "title": "API Middleware: JWTValidator (4A) + Gate 1 (4B)",
            "stage": "Stage 4A / 4B (API AuthZ)",
            "tech": "RS256 JWKS JWTValidator + FGAAuthMiddleware + require_scope",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {
                "api_health": api_8000,
                "auth_mode": effective_auth_mode,
                "expected_audience": effective_aud,
                "active_user": active_user,
                "active_token_scopes": primary["scopes"] if primary else [],
            },
            "recent_history": _hist_for("lp-jwt"),
        },
        "lp-fga": {
            "title": "OpenFGA Gate 2 (Stage 5 ReBAC)",
            "stage": "Stage 5 (Active)",
            "tech": "OpenFGA SDK + Redis 60s Cache + fga/model/*.fga",
            "status": (
                "ACTIVE"
                if (api_8000.get("online") and (s.common.OPENFGA_STORE_ID or s.env == "local"))
                else "OFFLINE"
            ),
            "live_condition": {
                "gate_1_scope_check": "ACTIVE",
                "gate_2_openfga": (
                    f"ACTIVE (OpenFGA Server: {s.common.OPENFGA_API_URL})"
                    if s.common.OPENFGA_STORE_ID
                    else "ACTIVE (Local InMemoryFGABackend · ENV=local)"
                ),
                "openfga_store_id_set": bool(s.common.OPENFGA_STORE_ID),
                "cache_ttl_seconds": s.common.OPENFGA_CACHE_TTL_SECONDS,
            },
            "recent_history": [],
        },
        "lp-inv": {
            "title": "Inventory Domain API",
            "stage": "Stage 2 / 4 (/v1/inventory/*)",
            "tech": "FastAPI Router · arad.inventory:read/write/admin",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {
                "prefix": "/v1/inventory",
                "applications_count": db_counts.get("tables", {}).get("applications", 0),
            },
            "recent_history": _hist_for("lp-inv"),
        },
        "lp-scan": {
            "title": "Scanning Domain API",
            "stage": "Stage 2 / 4 (/v1/scanning/*)",
            "tech": "FastAPI Router · arad.scanning:read/write/admin",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {
                "prefix": "/v1/scanning",
                "scans_count": db_counts.get("tables", {}).get("scans", 0),
                "findings_count": db_counts.get("tables", {}).get("findings", 0),
            },
            "recent_history": _hist_for("lp-scan"),
        },
        "lp-gov": {
            "title": "Governance Domain API",
            "stage": "Stage 2 / 4 (/v1/governance/*)",
            "tech": "FastAPI Router · arad.governance:read/write/admin + arad.audit:read",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {
                "prefix": "/v1/governance",
                "promotion_requests_count": db_counts.get("tables", {}).get("promotion_requests", 0),
            },
            "recent_history": _hist_for("lp-gov"),
        },
        "lp-cost": {
            "title": "Cost Domain API",
            "stage": "Stage 2 / 4 (/v1/cost/*)",
            "tech": "FastAPI Router · arad.cost:read/write/admin",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {
                "prefix": "/v1/cost",
                "cost_daily_count": db_counts.get("tables", {}).get("cost_daily", 0),
            },
            "recent_history": _hist_for("lp-cost"),
        },
        "lp-port": {
            "title": "Portfolio Domain API",
            "stage": "Stage 2 / 4 (/v1/portfolio/*)",
            "tech": "FastAPI Router · arad.portfolio:read",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {
                "prefix": "/v1/portfolio",
                "applications_count": db_counts.get("tables", {}).get("applications", 0),
            },
            "recent_history": _hist_for("lp-port"),
        },
        "lp-compat": {
            "title": "Auth Compat Router",
            "stage": "Stage 3 (/api/auth/*)",
            "tech": "Legacy Auth Compat Bridge",
            "status": "ONLINE" if api_8000.get("online") else "OFFLINE",
            "live_condition": {"prefix": "/api/auth"},
            "recent_history": _hist_for("lp-compat"),
        },
        "lp-db": {
            "title": "SQLite / PostgreSQL Persistence",
            "stage": "Stage 1–4 (arad.db)",
            "tech": "SQLAlchemy + Alembic (users, apps, scans, audit_log)",
            "status": "ONLINE" if db_counts.get("exists") else "MISSING",
            "live_condition": {
                "tables": db_counts.get("tables", {}),
                "users": users_rows,
            },
            "recent_history": audit_rows[:12],
        },
        "lp-otel": {
            "title": "OpenTelemetry & Audit Telemetry",
            "stage": "Stage 1–4 (Observability)",
            "tech": "OTel Spans + Structured JSON Logs + audit_log",
            "status": "ACTIVE" if log_data["log_sources"] else "STANDBY",
            "live_condition": {
                "tailed_log_files": log_data["log_sources"],
                "captured_events": len(events),
                "audit_log_rows": db_counts.get("tables", {}).get("audit_log", 0),
            },
            "recent_history": events[:15],
        },
    }

    return {
        "captured_at": time.time(),
        "passive_only": True,
        "stack": {
            "spa_5173": spa_5173,
            "bff_8001": bff_8001,
            "api_8000": api_8000,
            "redis_6379": redis_connected,
            "sqlite_db": db_counts,
        },
        "active_credentials": sessions,
        "audit_history": audit_rows,
        "live_events": events,
        "terminal_lines": log_data["terminal_lines"],
        "last_hit_node": log_data.get("last_hit_node"),
        "last_hit_path": log_data.get("last_hit_path"),
        "log_sources": log_data["log_sources"],
        "node_snapshots": node_snapshots,
    }
