"""
Company NAS Central Server (FastAPI + SQLite + Boss Web Console).
Run locally or inside Docker on Synology/QNAP/FnOS NAS at port 8088.
"""

import hashlib
import hmac
import json
import re
import secrets
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Literal, Optional

import openpyxl
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from cost_calculator import (
    DOC_CATEGORIES,
    build_inspection_context,
    calculate_platform_margin,
    get_doc_schema,
    inspect_uploaded_file,
    query_doc_data,
    read_doc_text,
)
from db import DATA_DIR, DB_PATH, SETTING_DEFAULTS, get_conn, get_setting, init_db, log_audit, set_setting
from lingxing_sync import get_cached_warehouse_stock, get_lingxing_config, save_lingxing_config, sync_lingxing_warehouse_stock
from llm_gateway import ASSETS_DIR, call_chat_llm, call_image_llm, distill_experience_from_feedback, save_hard_experience

init_db()

app = FastAPI(title="跨境店铺 AI 巡检 NAS 中控台", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
PRICE_DIR = DATA_DIR / "price_sheets"
PRICE_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR = DATA_DIR / "knowledge_docs"
DOCS_DIR.mkdir(parents=True, exist_ok=True)

# Generated assets served behind /api/assets/{fname} (requires boss session OR valid terminal access code)
@app.get("/api/assets/{fname}")
def serve_generated_asset(fname: str):
    if "/" in fname or "\\" in fname or ".." in fname:
        raise HTTPException(400, "Invalid filename")
    p = (ASSETS_DIR / fname).resolve()
    if not str(p).startswith(str(ASSETS_DIR.resolve())) or not p.exists():
        raise HTTPException(404, "Asset not found")
    return FileResponse(str(p))


@app.get("/", response_class=HTMLResponse)
def boss_console():
    return (STATIC_DIR / "boss_console.html").read_text(encoding="utf-8")


# ==================== Auth: Boss password (cookie session) + Terminal access code ====================
SESSION_TTL = 7 * 86400

# Endpoints that operator terminals may call (everything else under /api requires the boss session).
_TERMINAL_OPEN = [
    ("GET", r"^/api/health$"),
    ("POST", r"^/api/terminals/heartbeat$"),
    ("GET", r"^/api/models$"),
    ("GET", r"^/api/platforms$"),
    ("GET|POST", r"^/api/tasks$"),
    ("PATCH", r"^/api/tasks/\d+$"),
    ("GET|POST", r"^/api/reminders$"),
    ("POST|PATCH", r"^/api/reminders/\d+(/convert)?$"),
    ("POST", r"^/api/llm/(chat|image)$"),
    ("GET", r"^/api/inspection/context$"),
    ("POST", r"^/api/inspection/(margin|commit)$"),
    ("POST", r"^/api/scans$"),
    ("POST", r"^/api/scans/\d+/finish$"),
    ("POST", r"^/api/scans/\d+/frame$"),
    ("POST", r"^/api/scans/\d+/route$"),
    ("GET|POST", r"^/api/targets$"),
    ("PATCH|DELETE", r"^/api/targets/\d+$"),
    ("POST", r"^/api/targets/\d+/memory$"),
    ("POST", r"^/api/deliverables/csv$"),
    ("POST", r"^/api/docs/query$"),
    ("GET", r"^/api/experiences/mine$"),
    ("POST", r"^/api/experiences/hard$"),
    ("DELETE", r"^/api/experiences/mine/\d+$"),
    ("GET", r"^/api/assets/[^/]+$"),
]


def _secret() -> str:
    s = get_setting("session_secret", "")
    if not s:
        s = secrets.token_hex(32)
        set_setting("session_secret", s)
    return s


def _pw_hash(pw: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), 150000).hex()


def _auth_conf():
    return get_setting("boss_auth", None)


def _make_token() -> str:
    ts = str(int(time.time()))
    sig = hmac.new(_secret().encode(), ts.encode(), "sha256").hexdigest()
    return f"{ts}.{sig}"


def _valid_token(tok: str) -> bool:
    try:
        ts, sig = (tok or "").split(".", 1)
        good = hmac.new(_secret().encode(), ts.encode(), "sha256").hexdigest()
        return hmac.compare_digest(sig, good) and (time.time() - int(ts)) < SESSION_TTL
    except Exception:
        return False


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/") or request.method == "OPTIONS" or path.startswith("/api/auth/"):
        return await call_next(request)
    if _auth_conf() is None:  # password not yet set -> open until the boss completes first-run setup
        return await call_next(request)
    if _valid_token(request.cookies.get("boss_session", "")):
        return await call_next(request)
    for methods, pattern in _TERMINAL_OPEN:
        if request.method in methods.split("|") and re.match(pattern, path):
            code = str(get_setting("terminal_code", "") or "")
            if not code or hmac.compare_digest(request.headers.get("x-access-code", ""), code):
                return await call_next(request)
            return JSONResponse({"detail": "终端接入码不正确，请向老板获取"}, status_code=403)
    return JSONResponse({"detail": "未登录或登录已过期"}, status_code=401)


class PwBody(BaseModel):
    password: str


class PwChange(BaseModel):
    old_password: str
    new_password: str


def _issue_cookie(resp: Response):
    resp.set_cookie("boss_session", _make_token(), httponly=True, samesite="lax", max_age=SESSION_TTL)


@app.get("/api/auth/status")
def auth_status(request: Request):
    conf = _auth_conf()
    return {
        "configured": conf is not None,
        "logged_in": conf is None or _valid_token(request.cookies.get("boss_session", "")),
    }


@app.post("/api/auth/setup")
def auth_setup(body: PwBody, response: Response):
    if _auth_conf() is not None:
        raise HTTPException(403, "密码已设置，请直接登录")
    if len(body.password) < 6:
        raise HTTPException(400, "密码至少 6 位")
    salt = secrets.token_hex(16)
    set_setting("boss_auth", {"salt": salt, "hash": _pw_hash(body.password, salt)})
    _issue_cookie(response)
    return {"ok": True}


@app.post("/api/auth/login")
def auth_login(body: PwBody, response: Response):
    conf = _auth_conf()
    if conf is None:
        raise HTTPException(400, "尚未设置老板密码")
    if not hmac.compare_digest(_pw_hash(body.password, conf["salt"]), conf["hash"]):
        time.sleep(0.8)  # slow down brute force
        raise HTTPException(401, "密码错误")
    _issue_cookie(response)
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie("boss_session")
    return {"ok": True}


@app.post("/api/auth/change")
def auth_change(body: PwChange, request: Request, response: Response):
    conf = _auth_conf()
    if conf is None or not _valid_token(request.cookies.get("boss_session", "")):
        raise HTTPException(401, "未登录")
    if not hmac.compare_digest(_pw_hash(body.old_password, conf["salt"]), conf["hash"]):
        raise HTTPException(400, "原密码错误")
    if len(body.new_password) < 6:
        raise HTTPException(400, "新密码至少 6 位")
    salt = secrets.token_hex(16)
    set_setting("boss_auth", {"salt": salt, "hash": _pw_hash(body.new_password, salt)})
    set_setting("session_secret", secrets.token_hex(32))  # invalidate all old sessions
    _issue_cookie(response)
    log_audit("change_password", "boss_auth", "密码已更新并使旧会话失效")
    return {"ok": True}


@app.get("/api/audit")
def list_audit_logs(limit: int = 80):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (max(1, min(300, limit)),)).fetchall()
    conn.close()
    return {"logs": [dict(r) for r in rows]}


@app.get("/api/backup/db")
def backup_database():
    if not DB_PATH.exists():
        raise HTTPException(404, "Database not found")
    import shutil as _sh
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bk_dir = DATA_DIR / "backups"
    bk_dir.mkdir(parents=True, exist_ok=True)
    bk_path = bk_dir / f"nas_hub_{ts}.db"
    _sh.copy2(str(DB_PATH), str(bk_path))
    log_audit("backup_db", bk_path.name, "导出数据库备份")
    return FileResponse(str(bk_path), filename=bk_path.name)


# ==================== Global Settings (boss only) ====================
class SettingsBody(BaseModel):
    scan_max_steps: Optional[int] = None
    scan_max_minutes: Optional[int] = None
    exp_require_review: Optional[int] = None
    terminal_code: Optional[str] = None


@app.get("/api/settings")
def get_settings():
    return {k: get_setting(k, SETTING_DEFAULTS[k]) for k in SETTING_DEFAULTS}


@app.post("/api/settings")
def save_settings(body: SettingsBody):
    data = body.model_dump(exclude_none=True)
    if "scan_max_steps" in data:
        data["scan_max_steps"] = max(3, min(500, data["scan_max_steps"]))
    if "scan_max_minutes" in data:
        data["scan_max_minutes"] = max(2, min(120, data["scan_max_minutes"]))
    for k, v in data.items():
        set_setting(k, v)
    return {"ok": True, "settings": {k: get_setting(k, SETTING_DEFAULTS[k]) for k in SETTING_DEFAULTS}}


@app.get("/api/health")
def health():
    return {"ok": True, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


# ==================== 0. System Settings: Platforms Master List & Terminal/Operator Binding ====================
class PlatformCreate(BaseModel):
    code: str
    label: str = ""
    fulfillment_type: str = "3pl"  # 3pl | official | hybrid
    commission_rate: float = 0.08
    subsidy_threshold: float = 0.0
    subsidy_amount: float = 0.0
    rule_note: str = ""
    login_url: str = ""
    patrol_modules: str = ""
    platform_prompt: str = ""
    read_only: bool = True


class PlatformPatch(BaseModel):
    label: Optional[str] = None
    fulfillment_type: Optional[str] = None
    enabled: Optional[int] = None
    commission_rate: Optional[float] = None
    subsidy_threshold: Optional[float] = None
    subsidy_amount: Optional[float] = None
    rule_note: Optional[str] = None
    login_url: Optional[str] = None
    patrol_modules: Optional[str] = None
    platform_prompt: Optional[str] = None
    read_only: Optional[bool] = None


@app.get("/api/platforms")
def list_platforms(only_enabled: bool = False):
    conn = get_conn()
    q = "SELECT * FROM platforms" + (" WHERE enabled=1" if only_enabled else "") + " ORDER BY sort_order ASC, id ASC"
    rows = conn.execute(q).fetchall()
    conn.close()
    return {"platforms": [dict(r) for r in rows]}


@app.post("/api/platforms")
def create_platform(p: PlatformCreate):
    code = p.code.strip()
    if not code:
        raise HTTPException(400, "Platform code required")
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO platforms (code, label, fulfillment_type, enabled, commission_rate, subsidy_threshold, subsidy_amount, rule_note, login_url, patrol_modules, platform_prompt, read_only) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
            (code, (p.label or code).strip(), p.fulfillment_type, p.commission_rate, p.subsidy_threshold, p.subsidy_amount, p.rule_note, (p.login_url or "").strip(), (p.patrol_modules or "").strip(), p.platform_prompt.strip(), p.read_only),
        )
        conn.commit()
    except Exception:
        conn.close()
        raise HTTPException(400, f"平台 {code} 已存在")
    conn.close()
    return {"ok": True}


@app.patch("/api/platforms/{pid}")
def patch_platform(pid: int, body: PlatformPatch):
    conn = get_conn()
    row = conn.execute("SELECT * FROM platforms WHERE id=?", (pid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Platform not found")
    def _pick(new, old):
        return new if new is not None else old

    conn.execute(
        "UPDATE platforms SET label=?, fulfillment_type=?, enabled=?, commission_rate=?, subsidy_threshold=?, subsidy_amount=?, rule_note=?, login_url=?, patrol_modules=?, platform_prompt=?, read_only=COALESCE(?, read_only) WHERE id=?",
        (
            _pick(body.label, row["label"]),
            _pick(body.fulfillment_type, row["fulfillment_type"]),
            _pick(body.enabled, row["enabled"]),
            _pick(body.commission_rate, row["commission_rate"]),
            _pick(body.subsidy_threshold, row["subsidy_threshold"]),
            _pick(body.subsidy_amount, row["subsidy_amount"]),
            _pick(body.rule_note, row["rule_note"]),
            (_pick(body.login_url, row["login_url"]) or "").strip(),
            (_pick(body.patrol_modules, row["patrol_modules"] if "patrol_modules" in row.keys() else "") or "").strip(),
            (_pick(body.platform_prompt, row["platform_prompt"]) or "").strip(),
            body.read_only,
            pid,
        ),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/platforms/{pid}")
def delete_platform(pid: int):
    conn = get_conn()
    conn.execute("DELETE FROM platforms WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    return {"ok": True}


class TerminalHeartbeat(BaseModel):
    device_id: str
    hostname: str = ""
    operator_name: str
    current_platform: str = "SHEIN"
    store_name: str = ""


class TerminalBindPatch(BaseModel):
    operator_name: str
    store_name: Optional[str] = None


@app.post("/api/terminals/heartbeat")
def terminal_heartbeat(hb: TerminalHeartbeat):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    existing = conn.execute("SELECT * FROM terminals WHERE device_id=?", (hb.device_id,)).fetchone()
    if existing:
        # Boss-side binding on NAS takes precedence if boss renamed the operator!
        bound_op = existing["operator_name"]
        conn.execute(
            "UPDATE terminals SET hostname=?, current_platform=?, store_name=?, last_seen=? WHERE device_id=?",
            (hb.hostname, hb.current_platform, hb.store_name or existing["store_name"], now, hb.device_id),
        )
    else:
        bound_op = hb.operator_name.strip() or f"终端-{hb.hostname or hb.device_id[:6]}"
        conn.execute(
            "INSERT INTO terminals (device_id, hostname, operator_name, current_platform, store_name, last_seen) VALUES (?, ?, ?, ?, ?, ?)",
            (hb.device_id, hb.hostname, bound_op, hb.current_platform, hb.store_name, now),
        )
    conn.commit()
    plats = [dict(r) for r in conn.execute("SELECT code, label, fulfillment_type FROM platforms WHERE enabled=1 ORDER BY sort_order ASC, id ASC").fetchall()]
    conn.close()
    return {"ok": True, "bound_operator": bound_op, "platforms": plats}


@app.get("/api/terminals")
def list_terminals():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM terminals ORDER BY last_seen DESC").fetchall()
    # Also collect distinct operator names from tasks so boss dropdown never misses anyone
    task_ops = [r["operator"] for r in conn.execute("SELECT DISTINCT operator FROM tasks").fetchall()]
    conn.close()
    now = datetime.now()
    out = []
    op_names = set(task_ops)
    for r in rows:
        d = dict(r)
        op_names.add(d["operator_name"])
        try:
            dt = datetime.strptime(d["last_seen"], "%Y-%m-%d %H:%M:%S")
            d["online"] = (now - dt).total_seconds() <= 60
        except Exception:
            d["online"] = False
        out.append(d)
    return {"terminals": out, "operators": sorted(op_names)}


@app.patch("/api/terminals/{device_id}")
def rebind_terminal(device_id: str, body: TerminalBindPatch):
    conn = get_conn()
    row = conn.execute("SELECT * FROM terminals WHERE device_id=?", (device_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Terminal not found")
    new_name = body.operator_name.strip()
    old_name = row["operator_name"]
    conn.execute(
        "UPDATE terminals SET operator_name=?, store_name=? WHERE device_id=?",
        (new_name, body.store_name if body.store_name is not None else row["store_name"], device_id),
    )
    # Re-assign history so renamed operators never leave orphaned tasks / reminders behind
    moved_tasks = moved_rems = 0
    if new_name and new_name != old_name:
        moved_tasks = conn.execute("UPDATE tasks SET operator=? WHERE operator=?", (new_name, old_name)).rowcount
        moved_rems = conn.execute("UPDATE reminders SET operator=? WHERE operator=?", (new_name, old_name)).rowcount
    conn.commit()
    conn.close()
    return {"ok": True, "moved_tasks": moved_tasks, "moved_reminders": moved_rems}


@app.delete("/api/terminals/{device_id}")
def delete_terminal(device_id: str):
    conn = get_conn()
    conn.execute("DELETE FROM terminals WHERE device_id=?", (device_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ==================== 1. Model Registry (Boss configures, Ops selects without keys) ====================
class ModelCreate(BaseModel):
    name: str
    model_type: str  # chat | image | vision_fast
    provider: str    # gemini | openai_compat
    model_id: str
    base_url: str = ""
    api_key: str = ""
    enabled: int = 1
    is_default: int = 0
    price_input_per_1m: float = 0.0
    price_output_per_1m: float = 0.0


@app.get("/api/models")
def list_models(request: Request, include_masked_key: bool = False):
    # Masked key hints are for the logged-in boss only (terminals never see any part of a key)
    if include_masked_key and _auth_conf() is not None and not _valid_token(request.cookies.get("boss_session", "")):
        include_masked_key = False
    conn = get_conn()
    rows = conn.execute("SELECT * FROM llm_models ORDER BY model_type, is_default DESC, id ASC").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        has_key = bool(d.get("api_key"))
        if include_masked_key:
            k = d.get("api_key") or ""
            d["api_key_masked"] = (k[:4] + "****" + k[-4:]) if len(k) > 8 else ("已配置" if k else "未配置")
        d.pop("api_key", None)
        d["has_key"] = has_key
        out.append(d)
    return {"models": out}


@app.post("/api/models")
def upsert_model(m: ModelCreate, model_id_db: Optional[int] = None):
    conn = get_conn()
    cur = conn.cursor()
    if model_id_db:
        if m.api_key.strip():
            cur.execute(
                "UPDATE llm_models SET name=?, model_type=?, provider=?, model_id=?, base_url=?, api_key=?, enabled=?, is_default=? WHERE id=?",
                (m.name, m.model_type, m.provider, m.model_id, m.base_url, m.api_key.strip(), m.enabled, m.is_default, model_id_db),
            )
        else:
            cur.execute(
                "UPDATE llm_models SET name=?, model_type=?, provider=?, model_id=?, base_url=?, enabled=?, is_default=? WHERE id=?",
                (m.name, m.model_type, m.provider, m.model_id, m.base_url, m.enabled, m.is_default, model_id_db),
            )
    else:
        cur.execute(
            "INSERT INTO llm_models (name, model_type, provider, model_id, base_url, api_key, enabled, is_default, price_input_per_1m, price_output_per_1m) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (m.name, m.model_type, m.provider, m.model_id, m.base_url, m.api_key.strip(), m.enabled, m.is_default, m.price_input_per_1m, m.price_output_per_1m),
        )
    conn.commit()
    conn.close()
    log_audit("upsert_model", m.name, f"{m.model_type} / {m.provider} / {m.model_id}")
    return {"ok": True}


class ModelKeyUpdate(BaseModel):
    name: Optional[str] = None
    model_type: Optional[str] = None
    provider: Optional[str] = None
    model_id: Optional[str] = None
    api_key: str = ""
    base_url: Optional[str] = None
    enabled: Optional[int] = None
    price_input_per_1m: Optional[float] = None
    price_output_per_1m: Optional[float] = None


@app.patch("/api/models/{mid}")
def patch_model_key(mid: int, body: ModelKeyUpdate):
    conn = get_conn()
    row = conn.execute("SELECT * FROM llm_models WHERE id=?", (mid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Model not found")
    conn.execute(
        "UPDATE llm_models SET name=?, model_type=?, provider=?, model_id=?, api_key=?, base_url=?, enabled=?, price_input_per_1m=?, price_output_per_1m=? WHERE id=?",
        (
            body.name.strip() if body.name else row["name"],
            body.model_type if body.model_type else row["model_type"],
            body.provider if body.provider else row["provider"],
            body.model_id.strip() if body.model_id else row["model_id"],
            body.api_key.strip() if body.api_key.strip() else row["api_key"],
            body.base_url.strip() if body.base_url is not None else row["base_url"],
            body.enabled if body.enabled is not None else row["enabled"],
            body.price_input_per_1m if body.price_input_per_1m is not None else (row["price_input_per_1m"] or 0),
            body.price_output_per_1m if body.price_output_per_1m is not None else (row["price_output_per_1m"] or 0),
            mid,
        ),
    )
    conn.commit()
    conn.close()
    log_audit("update_model", body.name or row["name"], "更新配置" + ("（含新Key）" if body.api_key.strip() else ""))
    return {"ok": True}


@app.delete("/api/models/{mid}")
def delete_model(mid: int):
    conn = get_conn()
    row = conn.execute("SELECT name FROM llm_models WHERE id=?", (mid,)).fetchone()
    conn.execute("DELETE FROM llm_models WHERE id=?", (mid,))
    conn.commit()
    conn.close()
    if row:
        log_audit("delete_model", row["name"], f"id={mid}")
    return {"ok": True}


@app.post("/api/models/{mid}/test")
def test_model_connectivity(mid: int):
    """One-click connectivity test using the saved API key on NAS."""
    conn = get_conn()
    row = conn.execute("SELECT * FROM llm_models WHERE id=?", (mid,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Model not found")
    cfg = dict(row)
    if not cfg.get("api_key"):
        return {"ok": False, "error": "尚未填入 API Key"}
    t0 = time.time()
    try:
        if cfg["model_type"] == "image":
            res = call_image_llm("system_test", "A clean minimal white circle icon on light background", mid)
            ms = int((time.time() - t0) * 1000)
            return {"ok": bool(res.get("ok")), "latency_ms": ms, "detail": res.get("url") or res.get("error", "")}
        res = call_chat_llm(
            "system_test", "ALL",
            [{"role": "user", "content": "请仅回复两个字：连通"}],
            model_db_id=mid, model_type=cfg["model_type"],
            custom_system_prompt="你是连通性测试助手，请简短回复。",
        )
        ms = int((time.time() - t0) * 1000)
        return {"ok": bool(res.get("ok")), "latency_ms": ms, "detail": (res.get("reply") or "")[:120]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


class ModelDiscoverReq(BaseModel):
    provider: str = "openai_compat"
    base_url: str = ""
    api_key: str = ""
    model_db_id: Optional[int] = None


@app.post("/api/models/discover")
def discover_remote_models(req: ModelDiscoverReq):
    """Fetch available Model IDs from the remote official/relay server (Gemini or OpenAI-compat)."""
    import httpx

    api_key = (req.api_key or "").strip()
    base_url = (req.base_url or "").strip().rstrip("/")
    if not api_key and req.model_db_id:
        conn = get_conn()
        row = conn.execute("SELECT api_key, base_url FROM llm_models WHERE id=?", (req.model_db_id,)).fetchone()
        conn.close()
        if row:
            api_key = row["api_key"] or ""
            if not base_url:
                base_url = (row["base_url"] or "").rstrip("/")

    if not api_key:
        return {"ok": False, "models": [], "error": "请先填入 API Key 再拉取模型列表"}

    try:
        with httpx.Client(timeout=20.0) as client:
            if req.provider == "gemini":
                root = base_url or "https://generativelanguage.googleapis.com"
                url = f"{root}/v1beta/models" if "/v1" not in root else f"{root}/models"
                r = client.get(url, params={"key": api_key})
                if r.status_code != 200:
                    return {"ok": False, "models": [], "error": f"HTTP {r.status_code}: {r.text[:180]}"}
                raw = r.json().get("models") or []
                ids = sorted({(m.get("name") or "").replace("models/", "") for m in raw if m.get("name")})
                return {"ok": True, "models": ids}
            else:
                if not base_url:
                    base_url = "https://api.openai.com/v1"
                url = f"{base_url}/models" if base_url.endswith("/v1") or "/v1" in base_url else f"{base_url}/v1/models"
                r = client.get(url, headers={"Authorization": f"Bearer {api_key}"})
                if r.status_code != 200:
                    # Fallback directly to {base_url}/models
                    r2 = client.get(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"})
                    if r2.status_code != 200:
                        return {"ok": False, "models": [], "error": f"HTTP {r.status_code}: {r.text[:180]}"}
                    r = r2
                data = r.json().get("data") or []
                ids = sorted({m.get("id") for m in data if isinstance(m, dict) and m.get("id")})
                return {"ok": True, "models": ids}
    except Exception as e:
        return {"ok": False, "models": [], "error": f"拉取失败：{e}"}


# ==================== 2. Tasks (Today's Actionable Tasks) ====================
class TaskCreate(BaseModel):
    operator: str
    platform: str
    store_name: str = ""
    priority: str = "P1"
    title: str
    mechanism: str = ""
    rule_redline: str = ""
    exec_window: str = ""
    backend_path: str = ""
    acceptance: str = ""
    attachments: List[str] = []
    source: str = "ops_manual"
    due_date: str = ""


class TaskStatusUpdate(BaseModel):
    status: str  # pending | accepted | in_progress | done | declined
    decline_reason: str = ""
    result_note: str = ""


@app.get("/api/tasks")
def list_tasks(operator: Optional[str] = None, platform: Optional[str] = None, status: Optional[str] = None, scan_id: Optional[int] = None):
    conn = get_conn()
    q = "SELECT * FROM tasks WHERE 1=1"
    params = []
    if operator:
        q += " AND operator=?"
        params.append(operator)
    if platform:
        q += " AND UPPER(platform)=UPPER(?)"
        params.append(platform)
    if status:
        q += " AND status=?"
        params.append(status)
    if scan_id:
        q += " AND scan_id=?"
        params.append(int(scan_id))
    q += " ORDER BY CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 ELSE 2 END, id DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["attachments"] = json.loads(d.pop("attachments_json", "[]") or "[]")
        except Exception:
            d["attachments"] = []
        out.append(d)
    return {"tasks": out}


@app.post("/api/tasks")
def create_task(t: TaskCreate):
    due = t.due_date or datetime.now().strftime("%Y-%m-%d")
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO tasks (operator, platform, store_name, priority, title, mechanism, rule_redline,
           exec_window, backend_path, acceptance, attachments_json, source, status, due_date)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
        (
            t.operator, t.platform, t.store_name, t.priority, t.title, t.mechanism,
            t.rule_redline, t.exec_window, t.backend_path, t.acceptance,
            json.dumps(t.attachments, ensure_ascii=False), t.source, due,
        ),
    )
    tid = cur.lastrowid
    conn.commit()
    conn.close()
    return {"ok": True, "id": tid}


@app.patch("/api/tasks/{tid}")
def update_task_status(tid: int, body: TaskStatusUpdate):
    conn = get_conn()
    row = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Task not found")
    conn.execute(
        """UPDATE tasks SET status=?, decline_reason=?,
           result_note=CASE WHEN ? != '' THEN ? ELSE result_note END,
           completed_at=CASE WHEN ?='done' THEN CURRENT_TIMESTAMP ELSE completed_at END,
           updated_at=CURRENT_TIMESTAMP WHERE id=?""",
        (body.status, body.decline_reason, body.result_note, body.result_note, body.status, tid),
    )
    conn.commit()
    conn.close()

    # If declined with a reason, automatically run the Experience Distiller!
    distilled = None
    if body.status == "declined" and body.decline_reason.strip():
        distilled = distill_experience_from_feedback(row["operator"], row["platform"], body.decline_reason)

    return {"ok": True, "distilled_experience": distilled}


class BossTaskReview(BaseModel):
    action: str  # override | approve_decline
    boss_note: str = ""


@app.post("/api/tasks/{tid}/boss-review")
def boss_review_task(tid: int, body: BossTaskReview):
    conn = get_conn()
    row = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Task not found")
    if body.action == "override":
        new_note = f"[老板驳回拒绝：{body.boss_note}] " if body.boss_note.strip() else "[老板驳回拒绝，要求继续执行] "
        mech = new_note + (row["mechanism"] or "")
        conn.execute(
            "UPDATE tasks SET status='accepted', mechanism=?, decline_reason='', updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (mech, tid),
        )
    else:
        conn.execute(
            "UPDATE tasks SET status='archived', updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (tid,),
        )
    conn.commit()
    conn.close()
    log_audit("boss_review", f"#{tid}", f"{body.action}: {body.boss_note or row['title']}")
    return {"ok": True}


class TaskEditBody(BaseModel):
    operator: Optional[str] = None
    platform: Optional[str] = None
    store_name: Optional[str] = None
    priority: Optional[str] = None
    title: Optional[str] = None
    mechanism: Optional[str] = None
    rule_redline: Optional[str] = None
    exec_window: Optional[str] = None
    backend_path: Optional[str] = None
    acceptance: Optional[str] = None
    due_date: Optional[str] = None


@app.patch("/api/tasks/{tid}/edit")
def edit_task(tid: int, body: TaskEditBody):
    conn = get_conn()
    row = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Task not found")
    d = body.model_dump(exclude_none=True)
    if d:
        sets = ", ".join(f"{k}=?" for k in d)
        conn.execute(f"UPDATE tasks SET {sets}, updated_at=CURRENT_TIMESTAMP WHERE id=?", [*d.values(), tid])
        conn.commit()
    conn.close()
    log_audit("edit_task", f"#{tid}", d.get("title") or row["title"])
    return {"ok": True}


@app.delete("/api/tasks")
def clear_all_tasks():
    conn = get_conn()
    cnt = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    conn.execute("DELETE FROM tasks")
    conn.commit()
    conn.close()
    log_audit("clear_all_tasks", "tasks", f"清空全部任务共 {cnt} 条")
    return {"ok": True, "deleted": cnt}


@app.delete("/api/tasks/{tid}")
def delete_task(tid: int):
    conn = get_conn()
    row = conn.execute("SELECT title FROM tasks WHERE id=?", (tid,)).fetchone()
    conn.execute("DELETE FROM tasks WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    if row:
        log_audit("delete_task", f"#{tid}", row["title"])
    return {"ok": True}


@app.delete("/api/reminders/{rid}")
def delete_reminder(rid: int):
    conn = get_conn()
    conn.execute("DELETE FROM reminders WHERE id=?", (rid,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/attachment")
def preview_attachment(path: str):
    """Safely serve local generated asset images for Boss Console lightbox preview."""
    p = Path(path).resolve()
    allowed_roots = [
        (Path(__file__).resolve().parents[2] / "runs").resolve(),
        ASSETS_DIR.resolve(),
    ]
    if not p.exists() or not any(str(p).startswith(str(root)) for root in allowed_roots):
        raise HTTPException(404, "Attachment not found or outside allowed asset directories")
    return FileResponse(str(p))


# ==================== 3. Scheduled Reminders (Future Dates — separate from Today's Tasks!) ====================
class ReminderCreate(BaseModel):
    operator: str
    platform: str
    store_name: str = ""
    title: str
    detail: str = ""
    remind_at: str  # YYYY-MM-DD HH:MM


@app.get("/api/reminders")
def list_reminders(operator: Optional[str] = None):
    conn = get_conn()
    if operator:
        rows = conn.execute("SELECT * FROM reminders WHERE operator=? ORDER BY remind_at ASC", (operator,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM reminders ORDER BY remind_at ASC").fetchall()
    conn.close()
    return {"reminders": [dict(r) for r in rows]}


@app.post("/api/reminders")
def create_reminder(r: ReminderCreate):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO reminders (operator, platform, store_name, title, detail, remind_at, status) VALUES (?, ?, ?, ?, ?, ?, 'scheduled')",
        (r.operator, r.platform, r.store_name, r.title, r.detail, r.remind_at),
    )
    rid = cur.lastrowid
    conn.commit()
    conn.close()
    return {"ok": True, "id": rid}


@app.post("/api/reminders/{rid}/convert")
def convert_reminder_to_task(rid: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM reminders WHERE id=?", (rid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Reminder not found")
    today = datetime.now().strftime("%Y-%m-%d")
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO tasks (operator, platform, store_name, priority, title, mechanism, source, status, due_date)
           VALUES (?, ?, ?, 'P1', ?, ?, 'reminder', 'accepted', ?)""",
        (row["operator"], row["platform"], row["store_name"], row["title"], row["detail"], today),
    )
    tid = cur.lastrowid
    cur.execute("UPDATE reminders SET status='converted_to_task' WHERE id=?", (rid,))
    conn.commit()
    conn.close()
    return {"ok": True, "task_id": tid}


# ==================== 4. Chat Proxy + Smart Experience Distiller ====================
class ChatRequest(BaseModel):
    operator: str
    platform: str = "SHEIN"
    model_db_id: Optional[int] = None
    model_type: str = "chat"  # chat | vision_fast
    messages: List[dict]
    image_b64: Optional[str] = None
    custom_system_prompt: Optional[str] = None
    distill_feedback: bool = True
    reasoning_effort: Optional[str] = None


@app.post("/api/llm/chat")
def proxy_chat(req: ChatRequest):
    res = call_chat_llm(
        req.operator,
        req.platform,
        req.messages,
        req.model_db_id,
        req.image_b64,
        model_type=req.model_type,
        custom_system_prompt=req.custom_system_prompt,
        reasoning_effort=req.reasoning_effort,
    )
    distilled = None
    if req.distill_feedback and req.messages:
        last_user = next((m["content"] for m in reversed(req.messages) if m.get("role") == "user"), "")
        if not last_user.strip().startswith(("@经验", "@硬经验")):
            distilled = distill_experience_from_feedback(req.operator, req.platform, last_user)
    res["distilled_experience"] = distilled
    return res


# ==================== 4B. Autonomous Inspection Context, Margin Calc & Atomic Commit ====================
@app.get("/api/inspection/context")
def inspection_context(platform: str = "SHEIN", operator: str = "", target_id: Optional[int] = None):
    ctx = build_inspection_context(platform, operator)
    mem = {}
    if target_id:
        conn = get_conn()
        row = conn.execute("SELECT memory_json, temu_mode, temu_regions FROM patrol_targets WHERE id=?", (int(target_id),)).fetchone()
        conn.close()
        if row and platform.upper() == "TEMU":
            ctx["temu_mode"] = row["temu_mode"] or ""
            ctx["temu_regions"] = list(filter(None, (row["temu_regions"] or "").split(",")))
        if row and row["memory_json"]:
            try:
                mem = json.loads(row["memory_json"]) or {}
            except Exception:
                mem = {}
    ctx["store_memory"] = mem
    return ctx


class MarginCalcReq(BaseModel):
    platform: str
    retail_price: float
    landed_cost: float
    last_mile_shipping: float
    commission_rate: Optional[float] = None


@app.post("/api/inspection/margin")
def inspection_margin(req: MarginCalcReq):
    return calculate_platform_margin(
        req.platform, req.retail_price, req.landed_cost, req.last_mile_shipping, req.commission_rate
    )


class InspectionCommitReq(BaseModel):
    operator: str
    platform: str
    store_name: str
    scan_id: int = 0
    tasks: List[dict] = []
    reminders: List[dict] = []


@app.post("/api/inspection/commit")
def inspection_commit(req: InspectionCommitReq):
    """Atomically save AI-generated today's tasks & future reminders to NAS (with title deduplication)."""
    today = datetime.now().strftime("%Y-%m-%d")
    conn = get_conn()
    cur = conn.cursor()

    existing_task_titles = {
        r["title"].strip()
        for r in cur.execute(
            "SELECT title FROM tasks WHERE operator=? AND UPPER(platform)=UPPER(?) AND status IN ('pending','accepted','in_progress')",
            (req.operator, req.platform),
        ).fetchall()
    }
    existing_rem_titles = {
        r["title"].strip()
        for r in cur.execute(
            "SELECT title FROM reminders WHERE operator=? AND UPPER(platform)=UPPER(?) AND status='scheduled'",
            (req.operator, req.platform),
        ).fetchall()
    }

    added_tasks = 0
    for t in req.tasks:
        title = (t.get("title") or "").strip()
        if not title or title in existing_task_titles:
            continue
        cur.execute(
            """INSERT INTO tasks (operator, platform, store_name, priority, title, mechanism, rule_redline,
               exec_window, backend_path, acceptance, attachments_json, source, status, due_date, scan_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai_inspect', 'pending', ?, ?)""",
            (
                req.operator,
                req.platform,
                req.store_name,
                t.get("priority", "P1"),
                title,
                t.get("mechanism", ""),
                t.get("rule_redline", ""),
                t.get("exec_window", ""),
                t.get("backend_path", ""),
                t.get("acceptance", ""),
                json.dumps(t.get("attachments") or [], ensure_ascii=False),
                today,
                int(req.scan_id or 0),
            ),
        )
        existing_task_titles.add(title)
        added_tasks += 1

    added_reminders = 0
    for r in req.reminders:
        title = (r.get("title") or "").strip()
        if not title or title in existing_rem_titles:
            continue
        cur.execute(
            "INSERT INTO reminders (operator, platform, store_name, title, detail, remind_at, status) VALUES (?, ?, ?, ?, ?, ?, 'scheduled')",
            (
                req.operator,
                req.platform,
                req.store_name,
                title,
                r.get("detail", ""),
                r.get("remind_at") or f"{today} 10:00",
            ),
        )
        existing_rem_titles.add(title)
        added_reminders += 1

    conn.commit()
    conn.close()
    return {"ok": True, "added_tasks": added_tasks, "added_reminders": added_reminders}


class ImageGenRequest(BaseModel):
    operator: str
    prompt: str
    model_db_id: Optional[int] = None


@app.post("/api/llm/image")
def proxy_image(req: ImageGenRequest):
    return call_image_llm(req.operator, req.prompt, req.model_db_id)


# ==================== 5. Experience Knowledge Base (Hard @经验 + Soft Auto-Distilled + Company/Personal Scope + Recycle Bin) ====================
class ExpCreate(BaseModel):
    platform: str = "ALL"
    category: str = "general"
    rule_text: str
    source_operator: str = "老板"
    exp_kind: str = "hard"          # hard | soft
    scope: str = "company"          # company | personal
    rule_type: str = "rule"         # rule | anti_pattern | playbook


class HardExpReq(BaseModel):
    operator: str
    platform: str = "ALL"
    rule_text: str
    rule_type: str = "rule"


class ExpPatch(BaseModel):
    approved: Optional[int] = None
    scope: Optional[str] = None
    rule_type: Optional[str] = None
    rule_text: Optional[str] = None
    platform: Optional[str] = None
    conflict_note: Optional[str] = None
    deleted: Optional[int] = None


@app.get("/api/experiences")
def list_experiences(include_deleted: int = 0):
    conn = get_conn()
    q = "SELECT * FROM experiences" + ("" if include_deleted else " WHERE COALESCE(deleted,0)=0") + " ORDER BY id DESC"
    rows = conn.execute(q).fetchall()
    trash_cnt = conn.execute("SELECT COUNT(*) FROM experiences WHERE COALESCE(deleted,0)=1").fetchone()[0]
    conn.close()
    return {"experiences": [dict(r) for r in rows], "trash_count": trash_cnt}


@app.get("/api/experiences/mine")
def list_my_experiences(operator: str, platform: Optional[str] = None):
    """Operator terminal view: own personal experiences (deletable) + company shared rules (read-only)."""
    conn = get_conn()
    params = [operator]
    q = """SELECT * FROM experiences
           WHERE COALESCE(deleted,0)=0 AND approved=1
             AND (COALESCE(scope,'company')='company' OR source_operator=?)"""
    if platform:
        q += " AND (platform='ALL' OR UPPER(platform)=UPPER(?))"
        params.append(platform)
    q += " ORDER BY CASE WHEN COALESCE(scope,'company')='personal' THEN 0 ELSE 1 END, id DESC LIMIT 80"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return {"experiences": [dict(r) for r in rows]}


@app.post("/api/experiences/hard")
def add_hard_experience_from_ops(req: HardExpReq):
    """Direct @经验 hard rule from operator chat — zero LLM judgment, saved immediately to personal scope."""
    res = save_hard_experience(req.operator, req.platform, req.rule_text, scope="personal", rule_type=req.rule_type)
    return {"ok": True, "experience": res}


@app.delete("/api/experiences/mine/{eid}")
def delete_my_experience(eid: int, operator: str):
    """Allow an operator to soft-delete ONLY their own personal experience (never company rules or others')."""
    conn = get_conn()
    row = conn.execute("SELECT * FROM experiences WHERE id=?", (eid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Experience not found")
    if (row["scope"] or "company") != "personal" or row["source_operator"] != operator:
        conn.close()
        raise HTTPException(403, "只能删除自己的个人经验，公司共享规范请由老板维护")
    conn.execute("UPDATE experiences SET deleted=1 WHERE id=?", (eid,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/experiences")
def add_experience(e: ExpCreate):
    res = save_hard_experience(
        e.source_operator or "老板",
        e.platform,
        e.rule_text,
        scope=e.scope if e.scope in ("company", "personal") else "company",
        rule_type=e.rule_type if e.rule_type in ("rule", "anti_pattern", "playbook") else "rule",
        category=e.category,
    )
    log_audit("add_experience", f"#{res.get('id')}", f"[{e.scope}/{e.rule_type}] {e.rule_text[:60]}")
    return {"ok": True, "id": res.get("id"), "experience": res}


@app.delete("/api/experiences/{eid}")
def delete_experience(eid: int, permanent: int = 0):
    conn = get_conn()
    row = conn.execute("SELECT rule_text FROM experiences WHERE id=?", (eid,)).fetchone()
    if permanent:
        conn.execute("DELETE FROM experiences WHERE id=?", (eid,))
        action = "purge_experience"
    else:
        conn.execute("UPDATE experiences SET deleted=1 WHERE id=?", (eid,))
        action = "trash_experience"
    conn.commit()
    conn.close()
    if row:
        log_audit(action, f"#{eid}", row["rule_text"][:60])
    return {"ok": True}


@app.patch("/api/experiences/{eid}")
def patch_experience(eid: int, body: ExpPatch):
    conn = get_conn()
    row = conn.execute("SELECT * FROM experiences WHERE id=?", (eid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Experience not found")
    d = body.model_dump(exclude_none=True)
    if d:
        sets = ", ".join(f"{k}=?" for k in d)
        conn.execute(f"UPDATE experiences SET {sets} WHERE id=?", [*d.values(), eid])
        conn.commit()
        log_audit("patch_experience", f"#{eid}", json.dumps(d, ensure_ascii=False)[:100])
    conn.close()
    return {"ok": True}


# ==================== 5B. Reminder lifecycle + Inspection Scan Archive ====================
class ReminderPatch(BaseModel):
    status: str  # triggered | dismissed | scheduled


@app.patch("/api/reminders/{rid}")
def patch_reminder(rid: int, body: ReminderPatch):
    if body.status not in ("triggered", "dismissed", "scheduled"):
        raise HTTPException(400, "invalid status")
    conn = get_conn()
    conn.execute("UPDATE reminders SET status=? WHERE id=?", (body.status, rid))
    conn.commit()
    conn.close()
    return {"ok": True}


class ScanStart(BaseModel):
    operator: str
    platform: str
    store_name: str = ""
    model_name: str = ""
    launch_mode: str = ""


class ScanFinish(BaseModel):
    status: str = "completed"  # completed | stopped | failed
    store_name: str = ""
    summary: str = ""
    report_md: str = ""
    steps: List[dict] = []
    added_tasks: int = 0
    added_reminders: int = 0


@app.post("/api/scans")
def scan_start(body: ScanStart):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO scan_runs (operator, platform, store_name, status, model_name, launch_mode) VALUES (?, ?, ?, 'running', ?, ?)",
        (body.operator, body.platform, body.store_name, body.model_name, body.launch_mode),
    )
    sid = cur.lastrowid
    conn.commit()
    conn.close()
    return {"ok": True, "id": sid}


@app.post("/api/scans/{sid}/finish")
def scan_finish(sid: int, body: ScanFinish):
    conn = get_conn()
    conn.execute(
        """UPDATE scan_runs SET status=?,
           store_name=CASE WHEN ? != '' THEN ? ELSE store_name END,
           summary=?, report_md=?, steps_json=?, added_tasks=?, added_reminders=?,
           finished_at=? WHERE id=?""",
        (
            body.status, body.store_name, body.store_name,
            body.summary, body.report_md, json.dumps(body.steps, ensure_ascii=False),
            body.added_tasks, body.added_reminders, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), sid,
        ),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


class CsvDeliverableReq(BaseModel):
    filename: str = "upload_draft.csv"
    headers: List[str] = []
    rows: List[List[str]] = []


@app.post("/api/deliverables/csv")
def create_csv_deliverable(req: CsvDeliverableReq):
    """Save an AI-generated ready-to-upload CSV deliverable (UTF-8 BOM for Excel) into protected assets."""
    import csv
    safe_base = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fa5]", "_", Path(req.filename).stem)[:40] or "draft"
    fname = f"csv_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_base}.csv"
    out = ASSETS_DIR / fname
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        if req.headers:
            w.writerow(req.headers)
        for r in req.rows:
            w.writerow([str(c) for c in r])
    return {"ok": True, "filename": fname, "url": f"/api/assets/{fname}"}


class ScanFrameReq(BaseModel):
    step: int = 0
    image_b64: str


@app.post("/api/scans/{sid}/frame")
def save_scan_frame(sid: int, req: ScanFrameReq):
    """Save a compact JPEG keyframe thumbnail for Boss Console scan replay."""
    import base64
    if not req.image_b64:
        return {"ok": False}
    fname = f"scan_{sid}_step_{req.step}_{int(time.time())}.jpg"
    out = ASSETS_DIR / fname
    try:
        out.write_bytes(base64.b64decode(req.image_b64))
        return {"ok": True, "url": f"/api/assets/{fname}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


class ScanRouteReq(BaseModel):
    route: List[dict] = []
    short_chain: Optional[dict] = None


@app.post("/api/scans/{sid}/route")
def save_scan_route(sid: int, req: ScanRouteReq):
    """Incrementally cache daily inspection route draft nodes (working scratchpad, NOT global CoT)."""
    try:
        payload = json.dumps(req.route[-500:], ensure_ascii=False)
        state = json.dumps(req.short_chain, ensure_ascii=False) if req.short_chain is not None else None
        conn = get_conn()
        conn.execute(
            "UPDATE scan_runs SET route_json=?, short_chain_json=COALESCE(?, short_chain_json) WHERE id=?",
            (payload, state, sid),
        )
        conn.commit()
        conn.close()
        return {"ok": True, "count": len(req.route)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.delete("/api/scans/{sid}")
def scan_delete(sid: int):
    conn = get_conn()
    conn.execute("DELETE FROM scan_runs WHERE id=?", (sid,))
    conn.commit()
    conn.close()
    log_audit("delete_scan", f"#{sid}", "删除巡检日报记录")
    return {"ok": True}


@app.get("/api/scans")
def scan_list(operator: Optional[str] = None, platform: Optional[str] = None, limit: int = 60):
    conn = get_conn()
    conn.execute("UPDATE scan_runs SET status='interrupted' WHERE status='running' AND started_at < datetime('now','-90 minutes')")
    conn.commit()
    q = "SELECT id, operator, platform, store_name, status, summary, added_tasks, added_reminders, model_name, started_at, finished_at FROM scan_runs WHERE 1=1"
    params = []
    if operator:
        q += " AND operator=?"
        params.append(operator)
    if platform:
        q += " AND UPPER(platform)=UPPER(?)"
        params.append(platform)
    q += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(200, limit)))
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return {"scans": [dict(r) for r in rows]}


@app.get("/api/scans/{sid}")
def scan_detail(sid: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM scan_runs WHERE id=?", (sid,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Scan not found")
    d = dict(row)
    try:
        d["steps"] = json.loads(d.pop("steps_json", "[]") or "[]")
    except Exception:
        d["steps"] = []
    try:
        d["short_chain"] = json.loads(d.pop("short_chain_json", "{}") or "{}")
    except Exception:
        d["short_chain"] = {}
    return d


@app.post("/api/models/{mid}/default")
def set_default_model(mid: int):
    conn = get_conn()
    row = conn.execute("SELECT model_type FROM llm_models WHERE id=?", (mid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Model not found")
    conn.execute("UPDATE llm_models SET is_default=0 WHERE model_type=?", (row["model_type"],))
    conn.execute("UPDATE llm_models SET is_default=1 WHERE id=?", (mid,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ==================== 6. NAS Resource Library (Categorized + Platform-Scoped) & Lingxing ERP ====================
@app.get("/api/docs")
def list_docs(category: Optional[str] = None, platform: Optional[str] = None):
    conn = get_conn()
    # Auto-migrate any legacy price_sheets into knowledge_docs once
    if conn.execute("SELECT COUNT(*) FROM knowledge_docs").fetchone()[0] == 0:
        old_ps = conn.execute("SELECT * FROM price_sheets ORDER BY id DESC LIMIT 1").fetchone()
        if old_ps and Path(old_ps["file_path"]).exists():
            conn.execute(
                """INSERT INTO knowledge_docs (filename, file_path, category, platforms_json, item_count, summary, note, enabled, uploaded_at)
                   VALUES (?, ?, 'cost_sheet', '["ALL"]', ?, ?, ?, 1, ?)""",
                (old_ps["filename"], old_ps["file_path"], old_ps["sku_count"], f"月度成本底表（{old_ps['sku_count']} SKU）", old_ps["note"], old_ps["uploaded_at"]),
            )
            conn.commit()
    rows = conn.execute("SELECT * FROM knowledge_docs ORDER BY id DESC").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        plats = json.loads(d.get("platforms_json") or '["ALL"]')
        if category and d["category"] != category:
            continue
        if platform and ("ALL" not in plats and platform.upper() not in [p.upper() for p in plats]):
            continue
        d["platforms"] = plats
        d["category_label"] = DOC_CATEGORIES.get(d["category"], d["category"])
        out.append(d)
    return {"docs": out, "categories": DOC_CATEGORIES}


@app.post("/api/docs/upload")
async def upload_doc(
    file: UploadFile = File(...),
    category: str = Form("cost_sheet"),
    platforms: str = Form('["ALL"]'),
    note: str = Form(""),
):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_cat = category if category in DOC_CATEGORIES else "other_docs"
    dest = DOCS_DIR / f"{ts}_{file.filename}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        plat_list = json.loads(platforms)
        if not isinstance(plat_list, list) or not plat_list:
            plat_list = ["ALL"]
    except Exception:
        plat_list = ["ALL"]

    meta = inspect_uploaded_file(dest, safe_cat)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO knowledge_docs (filename, file_path, category, platforms_json, item_count, summary, note, enabled)
           VALUES (?, ?, ?, ?, ?, ?, ?, 1)""",
        (file.filename, str(dest), safe_cat, json.dumps(plat_list, ensure_ascii=False), meta["item_count"], meta["summary"], note),
    )
    did = cur.lastrowid
    conn.commit()
    conn.close()
    return {"ok": True, "id": did, "filename": file.filename, "item_count": meta["item_count"], "summary": meta["summary"]}


class DocPatch(BaseModel):
    enabled: Optional[int] = None
    category: Optional[str] = None
    platforms: Optional[List[str]] = None
    note: Optional[str] = None


@app.patch("/api/docs/{did}")
def patch_doc(did: int, body: DocPatch):
    conn = get_conn()
    row = conn.execute("SELECT * FROM knowledge_docs WHERE id=?", (did,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Doc not found")
    new_en = body.enabled if body.enabled is not None else row["enabled"]
    new_cat = body.category if body.category in DOC_CATEGORIES else row["category"]
    new_plats = json.dumps(body.platforms, ensure_ascii=False) if body.platforms else row["platforms_json"]
    new_note = body.note if body.note is not None else row["note"]
    conn.execute(
        "UPDATE knowledge_docs SET enabled=?, category=?, platforms_json=?, note=? WHERE id=?",
        (new_en, new_cat, new_plats, new_note, did),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/docs/{did}/download")
def download_doc(did: int):
    conn = get_conn()
    row = conn.execute("SELECT filename, file_path FROM knowledge_docs WHERE id=?", (did,)).fetchone()
    conn.close()
    if not row or not Path(row["file_path"]).exists():
        raise HTTPException(404, "File not found")
    return FileResponse(row["file_path"], filename=row["filename"])


@app.get("/api/docs/{did}/preview")
def preview_doc(did: int, sheet: Optional[str] = None, limit: int = 40):
    conn = get_conn()
    row = conn.execute("SELECT * FROM knowledge_docs WHERE id=?", (did,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Doc not found")
    d = dict(row)
    fp = Path(d["file_path"])
    schema = get_doc_schema(fp)
    if schema.get("kind") == "table":
        qres = query_doc_data(d, sheet=sheet, limit=limit)
        return {"ok": True, "kind": "table", "filename": d["filename"], "schema": schema, "data": qres}
    return {"ok": True, "kind": "text", "filename": d["filename"], "text": read_doc_text(fp, max_chars=8000)}


class DocQueryReq(BaseModel):
    preload: bool = False
    doc_id: Optional[int] = None
    platform: str = "ALL"
    category: Optional[str] = None
    sheet: Optional[str] = None
    keyword: str = ""
    column: str = ""
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    sort_by: str = ""
    desc: bool = False
    limit: int = 40


@app.post("/api/docs/query")
def api_query_docs(req: DocQueryReq):
    """Dynamic multi-sheet query/filter API so AI decides what rows, SKUs, or aging conditions to pull."""
    if req.preload and not req.doc_id:
        raise HTTPException(400, "请指定需要加载的资料")
    conn = get_conn()
    if req.doc_id:
        rows = conn.execute("SELECT * FROM knowledge_docs WHERE id=? AND enabled=1", (req.doc_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM knowledge_docs WHERE enabled=1 ORDER BY id DESC").fetchall()
    conn.close()

    results = []
    for r in rows:
        d = dict(r)
        if req.category and d["category"] != req.category:
            continue
        try:
            plats = json.loads(d.get("platforms_json") or '["ALL"]')
        except Exception:
            plats = ["ALL"]
        up = {str(p).upper() for p in plats}
        if (req.preload or not req.doc_id) and req.platform.upper() != "ALL" and "ALL" not in up and req.platform.upper() not in up:
            continue
        if req.preload:
            try:
                return query_doc_data(d, preload=True)
            except Exception as e:
                return {"ok": False, "error": str(e)}
        qr = query_doc_data(
            d, sheet=req.sheet, keyword=req.keyword, column=req.column,
            min_val=req.min_val, max_val=req.max_val, sort_by=req.sort_by,
            desc=req.desc, limit=req.limit,
        )
        if qr.get("ok") and (qr.get("total_matches", 0) > 0 or qr.get("text") or req.doc_id):
            results.append(qr)
    if req.preload:
        return {"ok": False, "error": "资料已停用或不适用于当前平台"}
    return {"ok": True, "results": results}


@app.delete("/api/docs/{did}")
def delete_doc(did: int):
    conn = get_conn()
    row = conn.execute("SELECT filename, file_path FROM knowledge_docs WHERE id=?", (did,)).fetchone()
    conn.execute("DELETE FROM knowledge_docs WHERE id=?", (did,))
    conn.commit()
    conn.close()
    if row:
        log_audit("delete_doc", row["filename"], f"id={did}")
    if row and Path(row["file_path"]).exists():
        try:
            Path(row["file_path"]).unlink()
        except Exception:
            pass
    return {"ok": True}


@app.post("/api/price-sheet/upload")
async def upload_price_sheet(file: UploadFile = File(...), note: str = Form("")):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = PRICE_DIR / f"{ts}_{file.filename}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    sku_count = 0
    try:
        wb = openpyxl.load_workbook(dest, data_only=True, read_only=True)
        ws = wb["核算表"] if "核算表" in wb.sheetnames else wb.active
        for row in list(ws.iter_rows(values_only=True))[2:]:
            if row and row[0]:
                sku_count += 1
    except Exception:
        pass

    conn = get_conn()
    conn.execute(
        "INSERT INTO price_sheets (filename, file_path, sku_count, note) VALUES (?, ?, ?, ?)",
        (file.filename, str(dest), sku_count, note),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "filename": file.filename, "sku_count": sku_count}


@app.get("/api/price-sheet/latest")
def get_latest_price_sheet():
    conn = get_conn()
    row = conn.execute("SELECT * FROM price_sheets ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return {"latest": dict(row) if row else None}


class LingxingCfgBody(BaseModel):
    app_id: str
    app_secret: str = ""
    base_url: str = "https://openapi.lingxing.com"
    platforms: Optional[List[str]] = None


@app.get("/api/lingxing/status")
def lingxing_status():
    cfg = get_lingxing_config()
    cache = get_cached_warehouse_stock()
    safe_cfg = {k: v for k, v in cfg.items() if k != "app_secret"}
    safe_cfg["has_secret"] = bool(cfg.get("app_secret"))
    return {"config": safe_cfg, "cached_sku_count": cache.get("count", 0), "synced_at": cache.get("synced_at", "")}


@app.post("/api/lingxing/config")
def set_lingxing_config(body: LingxingCfgBody):
    cfg = save_lingxing_config(body.app_id, body.app_secret, body.base_url, body.platforms)
    return {"ok": True, "status": cfg["status"], "platforms": cfg.get("platforms", [])}


@app.post("/api/lingxing/sync")
def trigger_lingxing_sync():
    return sync_lingxing_warehouse_stock()


# ==================== 7. Boss Overview Metrics & Team Progress Cards ====================
@app.get("/api/boss/summary")
def boss_summary(date_range: str = "all"):
    conn = get_conn()
    all_tasks = [dict(r) for r in conn.execute("SELECT * FROM tasks").fetchall()]
    terms = [dict(r) for r in conn.execute("SELECT * FROM terminals").fetchall()]
    reminders = [dict(r) for r in conn.execute("SELECT * FROM reminders WHERE status='scheduled'").fetchall()]
    exps = conn.execute("SELECT COUNT(*) FROM experiences WHERE approved=1 AND COALESCE(deleted,0)=0").fetchone()[0]
    exp_pending = conn.execute("SELECT COUNT(*) FROM experiences WHERE approved=0 AND COALESCE(deleted,0)=0").fetchone()[0]
    today_scans = [
        dict(r) for r in conn.execute(
            "SELECT operator, platform, store_name, status FROM scan_runs WHERE substr(started_at,1,10)=? OR substr(finished_at,1,10)=?",
            (datetime.now().strftime("%Y-%m-%d"), datetime.now().strftime("%Y-%m-%d")),
        ).fetchall()
    ]
    usage_rows = conn.execute(
        "SELECT operator, model_type, SUM(prompt_tokens + output_tokens) as total_tokens, SUM(cost_est) as total_cost, COUNT(*) as calls FROM token_usage GROUP BY operator, model_type"
    ).fetchall()
    conn.close()

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    yest_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    week_str = (now - timedelta(days=6)).strftime("%Y-%m-%d")

    def match_range(t):
        d = (t.get("due_date") or (t.get("created_at") or "")[:10])
        if date_range == "today":
            return d == today_str
        if date_range == "yesterday":
            return d == yest_str
        if date_range == "7d":
            return d >= week_str
        return True

    tasks = [t for t in all_tasks if match_range(t) and t.get("status") != "archived"]

    # Map live online status per operator from terminals
    online_map = {}
    for tm in terms:
        op = tm["operator_name"]
        try:
            dt = datetime.strptime(tm["last_seen"], "%Y-%m-%d %H:%M:%S")
            is_on = (now - dt).total_seconds() <= 60
        except Exception:
            is_on = False
        online_map[op] = online_map.get(op, False) or is_on

    by_op = {}
    def _new_op(op_name):
        return {
            "operator": op_name, "online": online_map.get(op_name, False), "platforms": set(),
            "pending": 0, "accepted": 0, "done": 0, "declined": 0, "p0_open": 0,
            "total": 0, "has_ai_scan_today": False, "stores_map": {},
        }

    for op in online_map:
        by_op[op] = _new_op(op)

    # Mark true daily scan status directly from scan_runs (even if store was healthy and created 0 tasks!)
    for sr in today_scans:
        op = sr["operator"]
        card = by_op.setdefault(op, _new_op(op))
        if sr.get("platform"):
            card["platforms"].add(sr["platform"])
        if sr.get("status") == "completed":
            card["has_ai_scan_today"] = True
            sname = (sr.get("store_name") or "").strip() or "未识别店铺"
            plat = (sr.get("platform") or "").strip()
            skey = (plat.upper(), sname)
            st_obj = card["stores_map"].setdefault(skey, {"store": sname, "platform": plat, "scanned_today": False, "tasks": 0, "p0_open": 0})
            st_obj["scanned_today"] = True

    for t in tasks:
        op = t["operator"]
        card = by_op.setdefault(op, _new_op(op))
        card["total"] += 1
        if t.get("platform"):
            card["platforms"].add(t["platform"])
        st = t["status"]
        if st in ("accepted", "in_progress"):
            card["accepted"] += 1
        elif st in card:
            card[st] += 1
        if t.get("priority") == "P0" and st in ("pending", "accepted", "in_progress"):
            card["p0_open"] += 1
        if t.get("source") in ("ai_scan", "ai_inspect") and (t.get("due_date") == today_str or (t.get("created_at") or "")[:10] == today_str):
            card["has_ai_scan_today"] = True
        sname = (t.get("store_name") or "").strip()
        if sname:
            plat = (t.get("platform") or "").strip()
            skey = (plat.upper(), sname)
            st_obj = card["stores_map"].setdefault(skey, {"store": sname, "platform": plat, "scanned_today": False, "tasks": 0, "p0_open": 0})
            st_obj["tasks"] += 1
            if t.get("priority") == "P0" and st in ("pending", "accepted", "in_progress"):
                st_obj["p0_open"] += 1

    op_cards = []
    for c in by_op.values():
        c["platforms"] = sorted(c["platforms"])
        c["completion_pct"] = int(round(c["done"] * 100 / c["total"])) if c["total"] else 0
        c["stores"] = sorted(c.pop("stores_map").values(), key=lambda x: (-int(x["scanned_today"]), -x["p0_open"], x["platform"], x["store"]))
        op_cards.append(c)
    op_cards.sort(key=lambda x: (-x["p0_open"], -x["declined"], -x["pending"], x["operator"]))

    p0_open_total = sum(1 for t in tasks if t.get("priority") == "P0" and t["status"] in ("pending", "accepted", "in_progress"))
    declined_total = sum(1 for t in tasks if t["status"] == "declined")

    return {
        "date_range": date_range,
        "today": today_str,
        "yesterday": yest_str,
        "week_start": week_str,
        "total_tasks": len(tasks),
        "pending": sum(1 for t in tasks if t["status"] == "pending"),
        "accepted": sum(1 for t in tasks if t["status"] in ("accepted", "in_progress")),
        "done": sum(1 for t in tasks if t["status"] == "done"),
        "declined": declined_total,
        "p0_open": p0_open_total,
        "scheduled_reminders": len(reminders),
        "experience_count": exps,
        "exp_pending": exp_pending,
        "operator_cards": op_cards,
        "token_usage": [dict(u) for u in usage_rows],
    }


# ── Patrol Targets (Stores & per-store launch environments; local plan opt-in) ──
TemuMode = Literal["", "全托管", "半托管"]
TemuRegion = Literal["全球", "欧区", "美区"]


def _target_dict(row):
    target = dict(row)
    target["temu_regions"] = list(filter(None, (target.get("temu_regions") or "").split(",")))
    return target


class PatrolTargetCreate(BaseModel):
    device_id: str = ""
    operator: str = ""
    name: str
    platform: str
    launch_mode: str = "browser"  # browser | ziniao | vps
    incognito: int = 0
    custom_url: str = ""
    ziniao_keyword: str = ""
    vps_tool: str = "mstsc"
    vps_target: str = ""
    in_plan: int = 1
    temu_mode: TemuMode = ""
    temu_regions: List[TemuRegion] = []


class PatrolTargetPatch(BaseModel):
    name: Optional[str] = None
    platform: Optional[str] = None
    launch_mode: Optional[str] = None
    incognito: Optional[int] = None
    custom_url: Optional[str] = None
    ziniao_keyword: Optional[str] = None
    vps_tool: Optional[str] = None
    vps_target: Optional[str] = None
    in_plan: Optional[int] = None
    temu_mode: Optional[TemuMode] = None
    temu_regions: Optional[List[TemuRegion]] = None


@app.get("/api/targets")
def list_targets(device_id: Optional[str] = None, operator: Optional[str] = None):
    conn = get_conn()
    sql = "SELECT * FROM patrol_targets WHERE 1=1"
    params = []
    if device_id:
        sql += " AND device_id=?"
        params.append(device_id)
    elif operator:
        sql += " AND operator=?"
        params.append(operator)
    sql += " ORDER BY sort_order ASC, id ASC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return {"targets": [_target_dict(r) for r in rows]}


@app.post("/api/targets")
def create_target(body: PatrolTargetCreate):
    name = (body.name or "").strip()
    plat = (body.platform or "").strip()
    if not name or not plat:
        raise HTTPException(400, "店铺名称和所属平台不能为空")
    mode = body.launch_mode if body.launch_mode in ("browser", "ziniao", "vps") else "browser"
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO patrol_targets
           (device_id, operator, name, platform, launch_mode, incognito, custom_url, ziniao_keyword, vps_tool, vps_target, in_plan, temu_mode, temu_regions)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            body.device_id.strip(), body.operator.strip(), name, plat, mode,
            1 if body.incognito else 0, (body.custom_url or "").strip(),
            (body.ziniao_keyword or "").strip(), (body.vps_tool or "mstsc").strip(),
            (body.vps_target or "").strip(), 1 if body.in_plan else 0,
            body.temu_mode if plat.upper() == "TEMU" else "",
            ",".join(dict.fromkeys(body.temu_regions)) if plat.upper() == "TEMU" else "",
        ),
    )
    tid = cur.lastrowid
    row = conn.execute("SELECT * FROM patrol_targets WHERE id=?", (tid,)).fetchone()
    conn.commit()
    conn.close()
    return {"ok": True, "target": _target_dict(row)}


@app.patch("/api/targets/{tid}")
def patch_target(tid: int, body: PatrolTargetPatch):
    conn = get_conn()
    row = conn.execute("SELECT * FROM patrol_targets WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Target not found")

    def _p(new, old):
        return new if new is not None else old

    plat = (_p(body.platform, row["platform"]) or "").strip()
    regions = row["temu_regions"] if body.temu_regions is None else ",".join(dict.fromkeys(body.temu_regions))
    mode = _p(body.launch_mode, row["launch_mode"])
    if mode not in ("browser", "ziniao", "vps"):
        mode = "browser"
    conn.execute(
        """UPDATE patrol_targets
           SET name=?, platform=?, launch_mode=?, incognito=?, custom_url=?,
               ziniao_keyword=?, vps_tool=?, vps_target=?, in_plan=?,
               temu_mode=?, temu_regions=?, updated_at=CURRENT_TIMESTAMP
           WHERE id=?""",
        (
            (_p(body.name, row["name"]) or "").strip(),
            plat,
            mode,
            1 if _p(body.incognito, row["incognito"]) else 0,
            (_p(body.custom_url, row["custom_url"]) or "").strip(),
            (_p(body.ziniao_keyword, row["ziniao_keyword"]) or "").strip(),
            (_p(body.vps_tool, row["vps_tool"]) or "mstsc").strip(),
            (_p(body.vps_target, row["vps_target"]) or "").strip(),
            1 if _p(body.in_plan, row["in_plan"]) else 0,
            _p(body.temu_mode, row["temu_mode"]) if plat.upper() == "TEMU" else "",
            regions if plat.upper() == "TEMU" else "",
            tid,
        ),
    )
    updated = conn.execute("SELECT * FROM patrol_targets WHERE id=?", (tid,)).fetchone()
    conn.commit()
    conn.close()
    return {"ok": True, "target": _target_dict(updated)}


class TargetMemoryUpdate(BaseModel):
    memory: dict


@app.post("/api/targets/{tid}/memory")
def update_target_memory(tid: int, body: TargetMemoryUpdate):
    """Persist continuous L1/L2/L3 store operational memory (identity, snapshot, active reasoning cases)."""
    conn = get_conn()
    row = conn.execute("SELECT id FROM patrol_targets WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Target not found")
    mem_str = json.dumps(body.memory or {}, ensure_ascii=False)
    conn.execute(
        "UPDATE patrol_targets SET memory_json=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
        (mem_str, tid),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/targets/{tid}")
def delete_target(tid: int):
    conn = get_conn()
    conn.execute("DELETE FROM patrol_targets WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8088, reload=False)
