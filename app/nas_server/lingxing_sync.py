"""
Lingxing ERP Open API Sync Adapter (runs inside NAS Central Server).
- Boss enters Lingxing appId / appSecret once in NAS Web Console.
- Pulls 3PL overseas warehouse real available stock + aging days.
- Caches latest snapshot in NAS SQLite settings/JSON so all ops .exe clients share one truth.
"""

import json
import time
from datetime import datetime
from pathlib import Path
import httpx

from db import DATA_DIR, get_conn

STOCK_CACHE_PATH = DATA_DIR / "lingxing_warehouse_stock.json"


DEFAULT_LX_PLATFORMS = ["SHEIN", "Temu", "eBay", "Shopify"]


def get_lingxing_config() -> dict:
    conn = get_conn()
    row = conn.execute("SELECT value FROM settings WHERE key='lingxing_config'").fetchone()
    conn.close()
    if not row:
        return {
            "app_id": "",
            "app_secret": "",
            "base_url": "https://openapi.lingxing.com",
            "platforms": list(DEFAULT_LX_PLATFORMS),
            "last_sync": "",
            "status": "not_configured",
        }
    cfg = json.loads(row["value"])
    if not cfg.get("platforms"):
        cfg["platforms"] = list(DEFAULT_LX_PLATFORMS)
    return cfg


def save_lingxing_config(app_id: str, app_secret: str, base_url: str = "https://openapi.lingxing.com", platforms=None):
    cfg = get_lingxing_config()
    cfg["app_id"] = app_id.strip()
    if app_secret.strip():
        cfg["app_secret"] = app_secret.strip()
    cfg["base_url"] = base_url.strip() or "https://openapi.lingxing.com"
    if isinstance(platforms, list) and platforms:
        cfg["platforms"] = platforms
    cfg["status"] = "configured" if (cfg["app_id"] and cfg["app_secret"]) else "not_configured"
    conn = get_conn()
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES ('lingxing_config', ?, CURRENT_TIMESTAMP) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP",
        (json.dumps(cfg, ensure_ascii=False),),
    )
    conn.commit()
    conn.close()
    return cfg


def sync_lingxing_warehouse_stock() -> dict:
    """
    Calls Lingxing Open API to obtain access_token and fetch 3PL overseas warehouse inventory.
    Returns summary dict; if not configured yet, returns clear guidance without failing.
    """
    cfg = get_lingxing_config()
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        return {"ok": False, "message": "尚未配置领星 ERP AppID / AppSecret，请在 NAS 中控台「领星 ERP API」中填写。"}

    try:
        base = cfg["base_url"].rstrip("/")
        with httpx.Client(timeout=20.0) as client:
            tok_resp = client.post(
                f"{base}/api/auth-server/oauth/access-token",
                data={"appId": cfg["app_id"], "appSecret": cfg["app_secret"]},
            )
            tok_data = tok_resp.json()
            access_token = (tok_data.get("data") or {}).get("access_token")
            if not access_token:
                return {"ok": False, "message": f"领星 Token 获取失败: {tok_data.get('msg') or tok_resp.text[:200]}"}

            # Standard Lingxing overseas warehouse inventory endpoint (v1/v2 compatible placeholder params)
            ts = str(int(time.time()))
            inv_resp = client.post(
                f"{base}/erp/sc/routing/inventory/storage/inventoryDetails",
                params={"access_token": access_token, "app_key": cfg["app_id"], "timestamp": ts},
                json={"offset": 0, "length": 500},
            )
            inv_data = inv_resp.json()
            items = inv_data.get("data") or []
            snapshot = {
                "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "count": len(items),
                "items": items,
            }
            STOCK_CACHE_PATH.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

            cfg["last_sync"] = snapshot["synced_at"]
            cfg["status"] = "connected"
            conn = get_conn()
            conn.execute(
                "UPDATE settings SET value=?, updated_at=CURRENT_TIMESTAMP WHERE key='lingxing_config'",
                (json.dumps(cfg, ensure_ascii=False),),
            )
            conn.commit()
            conn.close()
            return {"ok": True, "count": len(items), "synced_at": snapshot["synced_at"]}
    except Exception as e:
        return {"ok": False, "message": f"领星 API 同步异常: {e}"}


def get_cached_warehouse_stock() -> dict:
    if STOCK_CACHE_PATH.exists():
        return json.loads(STOCK_CACHE_PATH.read_text(encoding="utf-8"))
    return {"synced_at": "", "count": 0, "items": []}
