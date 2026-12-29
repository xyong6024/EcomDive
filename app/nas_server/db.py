"""
NAS Central Server — SQLite (WAL mode) Database Layer.
Stores:
- llm_models: Boss-configured Chat & Image models + API keys (NEVER sent to ops client!)
- price_sheets: Monthly uploaded cost sheets (报价计算/核算表)
- lingxing_config & warehouse_stock: Lingxing ERP API settings & synced 3PL stock/aging
- tasks: Today's actionable tasks (pending / accepted / in_progress / done / declined)
- reminders: Future-dated scheduled reminders (separate from today's tasks!)
- experiences: Distilled high-value reusable operational rules (per platform/global)
- scan_runs: Daily inspection logs per operator & store
- token_usage: Per-operator / per-model API usage tracking
"""

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(os.environ.get("NAS_DATA_DIR") or (Path(__file__).parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "nas_hub.db"


def get_conn():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS llm_models (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        model_type TEXT NOT NULL,       -- 'chat' | 'image' | 'vision_fast'
        provider TEXT NOT NULL,         -- 'gemini' | 'openai_compat'
        model_id TEXT NOT NULL,         -- e.g. 'gemini-2.5-pro', 'gemini-2.5-flash', 'gemini-2.5-flash-image'
        base_url TEXT DEFAULT '',
        api_key TEXT DEFAULT '',
        enabled INTEGER DEFAULT 1,
        is_default INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operator TEXT NOT NULL,
        platform TEXT NOT NULL,         -- SHEIN / Temu / Cdiscount / Amazon / etc.
        store_name TEXT NOT NULL,
        priority TEXT DEFAULT 'P1',     -- P0 / P1 / P2
        title TEXT NOT NULL,
        mechanism TEXT DEFAULT '',      -- 5-element: 精确手段
        rule_redline TEXT DEFAULT '',   -- 5-element: 平台规则与副作用红线
        exec_window TEXT DEFAULT '',    -- 5-element: 精确操作与生效窗口
        backend_path TEXT DEFAULT '',   -- 5-element: 后台路径与参数
        acceptance TEXT DEFAULT '',     -- 5-element: 量化验收与止损切换
        attachments_json TEXT DEFAULT '[]',
        source TEXT DEFAULT 'ai_scan',  -- 'ai_scan' | 'ops_manual' | 'boss_assign'
        status TEXT DEFAULT 'pending',  -- 'pending' | 'accepted' | 'in_progress' | 'done' | 'declined'
        decline_reason TEXT DEFAULT '',
        due_date TEXT DEFAULT '',       -- YYYY-MM-DD
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operator TEXT NOT NULL,
        platform TEXT NOT NULL,
        store_name TEXT NOT NULL,
        title TEXT NOT NULL,
        detail TEXT DEFAULT '',
        remind_at TEXT NOT NULL,        -- YYYY-MM-DD HH:MM
        status TEXT DEFAULT 'scheduled',-- 'scheduled' | 'triggered' | 'converted_to_task' | 'dismissed'
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS experiences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT NOT NULL,         -- 'ALL' | 'SHEIN' | 'Temu' | 'Cdiscount' ...
        category TEXT DEFAULT 'general',-- 'pricing' | 'inventory' | 'promo' | 'fulfillment' | 'seo'
        rule_text TEXT NOT NULL,
        source_operator TEXT DEFAULT '',
        approved INTEGER DEFAULT 1,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS scan_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operator TEXT NOT NULL,
        platform TEXT NOT NULL,
        store_name TEXT NOT NULL,
        status TEXT DEFAULT 'running',  -- 'running' | 'completed' | 'failed'
        summary TEXT DEFAULT '',
        report_md TEXT DEFAULT '',
        started_at TEXT DEFAULT CURRENT_TIMESTAMP,
        finished_at TEXT DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS price_sheets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        sku_count INTEGER DEFAULT 0,
        note TEXT DEFAULT '',
        uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS knowledge_docs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'cost_sheet', -- cost_sheet | warehouse_3pl | platform_rules | competitor_seo | other_docs
        platforms_json TEXT NOT NULL DEFAULT '["ALL"]', -- ["ALL"] or ["SHEIN","Temu",...]
        item_count INTEGER DEFAULT 0,
        summary TEXT DEFAULT '',
        note TEXT DEFAULT '',
        enabled INTEGER DEFAULT 1,
        uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS platforms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,       -- e.g. 'SHEIN', 'Temu', 'Amazon'
        label TEXT NOT NULL,             -- display name
        fulfillment_type TEXT DEFAULT '3pl', -- '3pl' | 'official' | 'hybrid'
        enabled INTEGER DEFAULT 1,
        sort_order INTEGER DEFAULT 100,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS terminals (
        device_id TEXT PRIMARY KEY,
        hostname TEXT DEFAULT '',
        operator_name TEXT NOT NULL,
        current_platform TEXT DEFAULT 'SHEIN',
        store_name TEXT DEFAULT '',
        last_seen TEXT DEFAULT CURRENT_TIMESTAMP,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS token_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operator TEXT NOT NULL,
        model_name TEXT NOT NULL,
        model_type TEXT NOT NULL,
        prompt_tokens INTEGER DEFAULT 0,
        output_tokens INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # ---- Lightweight schema migrations (safe to re-run) ----
    def _add_col(table, col, ddl):
        cols = [r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()]
        if col not in cols:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    _add_col("tasks", "result_note", "TEXT DEFAULT ''")
    _add_col("tasks", "completed_at", "TEXT DEFAULT ''")
    _add_col("tasks", "scan_id", "INTEGER DEFAULT 0")
    _add_col("scan_runs", "steps_json", "TEXT DEFAULT '[]'")
    _add_col("scan_runs", "added_tasks", "INTEGER DEFAULT 0")
    _add_col("scan_runs", "added_reminders", "INTEGER DEFAULT 0")
    _add_col("scan_runs", "model_name", "TEXT DEFAULT ''")
    _add_col("scan_runs", "launch_mode", "TEXT DEFAULT ''")
    _add_col("scan_runs", "route_json", "TEXT DEFAULT '[]'")
    _add_col("scan_runs", "short_chain_json", "TEXT DEFAULT '{}'")
    _add_col("platforms", "commission_rate", "REAL DEFAULT 0.08")
    _add_col("platforms", "subsidy_threshold", "REAL DEFAULT 0")
    _add_col("platforms", "subsidy_amount", "REAL DEFAULT 0")
    _add_col("platforms", "rule_note", "TEXT DEFAULT ''")
    _add_col("platforms", "login_url", "TEXT DEFAULT ''")
    _add_col("platforms", "patrol_modules", "TEXT DEFAULT ''")
    _add_col("platforms", "platform_prompt", "TEXT DEFAULT ''")
    _add_col("platforms", "read_only", "INTEGER NOT NULL DEFAULT 1")
    # Seed sensible default patrol modules for SHEIN only when blank (never overwrite user edits)
    cur.execute(
        "UPDATE platforms SET patrol_modules=? WHERE UPPER(code)='SHEIN' AND (patrol_modules IS NULL OR TRIM(patrol_modules)='')",
        ("店铺流量,商品流量,活动,广告,前台关键词,竞品,履约,财务,合规,综合诊断",),
    )
    _add_col("experiences", "status_note", "TEXT DEFAULT ''")
    _add_col("experiences", "exp_kind", "TEXT DEFAULT 'soft'")          # 'hard' (@经验 / 老板录入) | 'soft' (聊天自动提炼)
    _add_col("experiences", "scope", "TEXT DEFAULT 'company'")          # 'company' (全员共享) | 'personal' (仅本人)
    _add_col("experiences", "rule_type", "TEXT DEFAULT 'rule'")         # 'rule' (平台红线) | 'anti_pattern' (避坑反例) | 'playbook' (个人手法)
    _add_col("experiences", "conflict_note", "TEXT DEFAULT ''")         # 非空 = 与已有经验疑似冲突
    _add_col("experiences", "deleted", "INTEGER DEFAULT 0")             # 软删除回收站 (0=正常, 1=回收站)
    _add_col("llm_models", "price_input_per_1m", "REAL DEFAULT 0")
    _add_col("llm_models", "price_output_per_1m", "REAL DEFAULT 0")
    _add_col("token_usage", "cost_est", "REAL DEFAULT 0")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS patrol_targets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT DEFAULT '',
        operator TEXT DEFAULT '',
        name TEXT NOT NULL,
        platform TEXT NOT NULL,
        launch_mode TEXT DEFAULT 'browser',   -- browser | ziniao | vps
        incognito INTEGER DEFAULT 0,          -- for browser mode
        custom_url TEXT DEFAULT '',           -- optional override of platform login_url
        ziniao_keyword TEXT DEFAULT '',       -- exact account/server keyword inside ZiNiao
        vps_tool TEXT DEFAULT 'mstsc',        -- mstsc | sunlogin | todesk | other
        vps_target TEXT DEFAULT '',           -- remote desktop window title / device keyword
        in_plan INTEGER DEFAULT 1,            -- operator decides whether store joins local patrol plan
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)
    _add_col("patrol_targets", "memory_json", "TEXT DEFAULT '{}'")
    _add_col("patrol_targets", "temu_mode", "TEXT DEFAULT ''")
    _add_col("patrol_targets", "temu_regions", "TEXT DEFAULT ''")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor TEXT DEFAULT 'boss',
        action TEXT NOT NULL,
        target TEXT DEFAULT '',
        detail TEXT DEFAULT '',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Seed default platforms master list if empty
    if cur.execute("SELECT COUNT(*) FROM platforms").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO platforms (code, label, fulfillment_type, enabled, sort_order) VALUES (?, ?, ?, 1, ?)",
            [
                ("SHEIN", "SHEIN", "3pl", 10),
                ("Temu", "Temu", "3pl", 20),
                ("Amazon", "Amazon", "official", 30),
                ("Walmart", "Walmart", "official", 40),
                ("Cdiscount", "Cdiscount", "official", 50),
                ("eBay", "eBay", "3pl", 60),
                ("TikTok", "TikTok", "hybrid", 70),
                ("AliExpress", "AliExpress", "3pl", 80),
                ("Wayfair", "Wayfair", "official", 90),
                ("Shopify", "Shopify", "3pl", 100),
            ],
        )

    # One-time seeding of editable platform economics rules (previously hard-coded in code)
    if not cur.execute("SELECT value FROM settings WHERE key='platform_rules_seeded'").fetchone():
        seed_rules = {
            "SHEIN": (0.10, 30.0, 2.99, "美区半托管 <$30 买家运费补贴"),
            "Temu": (0.0, 30.0, 2.99, "美区半托管 <$30 运费补贴（佣金以核价为准）"),
            "Cdiscount": (0.15, 0.0, 0.0, "注意30天 Omnibus 最低参考价，降价优先走活动折扣"),
            "Amazon": (0.15, 0.0, 0.0, ""),
            "Walmart": (0.15, 0.0, 0.0, ""),
            "eBay": (0.15, 0.0, 0.0, ""),
            "TikTok": (0.15, 0.0, 0.0, ""),
            "Wayfair": (0.15, 0.0, 0.0, ""),
        }
        for code, (rate, thr, amt, note) in seed_rules.items():
            cur.execute(
                "UPDATE platforms SET commission_rate=?, subsidy_threshold=?, subsidy_amount=?, rule_note=? WHERE code=?",
                (rate, thr, amt, note, code),
            )
        cur.execute("INSERT INTO settings (key, value) VALUES ('platform_rules_seeded', '1')")

    if not cur.execute("SELECT value FROM settings WHERE key='platform_prompt_seeded'").fetchone():
        cur.execute(
            "UPDATE platforms SET platform_prompt=? WHERE UPPER(code)='TEMU' AND COALESCE(platform_prompt, '')=''",
            (
                "区域配置限定经营数据的归属。允许通过全球管理页面查询所选区域的商品；"
                "进入所选站点或「全球」公共商品/消息管理页弹出免密授权时（仅共享账号ID和店铺名称），"
                "勾选协议并直接点击「确认授权并前往」（填 writes_data=false）；未选独立站点（如未选欧区时的欧区）授权弹窗直接关闭。"
                "结合站点筛选条件和结果明细核实归属，未区分站点的汇总不可归入单一区域。",
            ),
        )
        cur.execute("INSERT INTO settings (key, value) VALUES ('platform_prompt_seeded', '1')")

    # Clarify misleading default model names (chat = main brain; vision_fast = eyes)
    for old, new in [
        ("Gemini 2.5 Pro (大脑深度分析)", "Gemini 2.5 Pro (深度巡检·大脑)"),
        ("Gemini 2.5 Flash (快速对话/手眼)", "Gemini 2.5 Flash (日常快聊·省钱)"),
        ("Gemini 2.5 Flash Vision (物理手眼)", "Gemini 2.5 Flash Vision (眼睛·看屏点鼠标)"),
        ("Nano Banana (主图/卖点图生成)", "Nano Banana (画手·主图/卖点图)"),
    ]:
        cur.execute("UPDATE llm_models SET name=? WHERE name=?", (new, old))

    # Seed default models if empty
    if cur.execute("SELECT COUNT(*) FROM llm_models").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO llm_models (name, model_type, provider, model_id, base_url, api_key, enabled, is_default) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("Gemini 3.5 Flash Lite (主模型·秒回)", "chat", "gemini", "gemini-3.5-flash-lite", "", "", 1, 1),
                ("Gemini Flash Lite Latest (快聊·省钱)", "chat", "gemini", "gemini-flash-lite-latest", "", "", 1, 0),
                ("Gemini Flash Lite Vision (眼睛·看屏)", "vision_fast", "gemini", "gemini-flash-lite-latest", "", "", 1, 1),
                ("Nano Banana (画手·主图/卖点图)", "image", "gemini", "gemini-nano-banana-2.1", "", "", 1, 1),
            ],
        )

    # Seed distilled experiences from our live Cdiscount / eBay / SHEIN sessions
    if cur.execute("SELECT COUNT(*) FROM experiences").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO experiences (platform, category, rule_text, source_operator, approved) VALUES (?, ?, ?, ?, 1)",
            [
                ("ALL", "inventory", "三方海外仓（SHEIN半托管/Temu半托管/eBay/独立站）平台后台标的库存数仅为保权重虚标，只代表有货/无货，真实库存与库龄一律以领星ERP三方仓库存表为准；仅官方仓（FBA/WFS/FBC/SFS/FBT）为实际库存。", "老板规范"),
                ("SHEIN", "pricing", "SHEIN美国半托管售价低于$30时平台提供$2.99美区运费补贴（实到手 = 供货价 - 活动优惠 - 履约面单费 + $2.99补贴），定价卡$29.99可吃满补贴；调价优先用「限时折扣-半托管US」不污染基础供货价。", "实测沉淀"),
                ("SHEIN", "promo", "SHEIN半托管活动生效期间新增SKU不参与活动，且活动价可叠加平台其他活动；开启「活动托管」前必须先在「价格风险管理」按在库成本+面单-补贴设好单件结算预警红线。", "实测沉淀"),
                ("Temu", "pricing", "Temu半托管核价与大促价受历史最低价约束，降价前先核对三方海外仓真实尾程与活动门槛，避免误改日常底价导致后续大促被迫亏本让利。", "老板规范"),
                ("Cdiscount", "promo", "Cdiscount Soldes大促须提前72小时在「Produits > Gestion du catalogue > Opérations Commerciales」配置，严禁大促前涨价且不可叠加其他促销（non cumulable），不动Prix de vente原价可保护30天Omnibus参考价。", "实测沉淀"),
            ],
        )

    # Seed sample tasks & reminders from our SHEIN deep dive so the dashboard looks immediately alive & verifiable
    if cur.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0:
        today = datetime.now().strftime("%Y-%m-%d")
        cur.executemany(
            """INSERT INTO tasks (operator, platform, store_name, priority, title, mechanism, rule_redline, exec_window, backend_path, acceptance, attachments_json, source, status, due_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    "小王(SHEIN/Temu)", "SHEIN", "STORE-US-01 (US半托管)", "P0",
                    "清零1单待揽收超时+3单待核验退货，并补齐2027冬促剩余3款",
                    "今日补录尾程扫描+核验退货；对2个VIP售罄款核查领星美仓真实库存拨货，并用现货兄弟色承接流量",
                    "12/19美国履约超时新规防扣分；SHEIN活动生效后新增SKU不参与活动",
                    "今日内清零履约；12/25 17:59(北京时间)前完成冬促补报",
                    "订单 > 待揽收超时；营销 > 营销活动报名 > 63926",
                    "超时单=0；冬促报满27/27；保住DSR 5分+3天VIP账期",
                    "[]", "ai_scan", "pending", today,
                ),
                (
                    "小王(SHEIN/Temu)", "SHEIN", "STORE-US-01 (US半托管)", "P0",
                    "替换400LB手推车与粉色3层抽屉车高点击主图+卡$29.99吃$2.99运费补贴",
                    "上传Nano Banana已生成成品主图与成品标题；SPKBHTBK走「限时折扣-半托管US」卡$29.99（不动原供货价）",
                    "严禁采纳平台-20%($27.19)亏本建议；走限时折扣不污染基础供货价",
                    "12/27前换图改标题；12/28-01/10跑14天测转化",
                    "商品 > 商品列表 > 编辑；营销 > 营销工具 > 限时折扣-半托管US",
                    "SPKBHTBK周销从1单升至>=10单；粉色3层车曝光回升至>=9万/30天",
                    json.dumps([
                        "D:\\Project\\运营\\runs\\shein_deep_dive\\assets\\SPKBHTBK_400LB_HandTruck_Main_Ready.jpg",
                        "D:\\Project\\运营\\runs\\shein_deep_dive\\assets\\REUC302PKD_3Tier_DrawerCart_Pink_Main_Ready.jpg"
                    ], ensure_ascii=False),
                    "ai_scan", "pending", today,
                ),
                (
                    "小王(SHEIN/Temu)", "SHEIN", "STORE-US-01 (US半托管)", "P1",
                    "全店配置「价格风险管理」单件结算预警红线，防止活动叠加穿底",
                    "按「在库成本+预估面单-$2.99补贴」批量设结算底线（3层车$11.00/4层超薄$9.50/手推车$29.50）",
                    "必须先设红线再开「活动托管」，防止叠加平台券亏损",
                    "12/28前完成全店配置",
                    "营销 > 价格风险管理 > 设置预警红线",
                    "全店100%在售现货SKU覆盖结算红线",
                    "[]", "ai_scan", "pending", today,
                ),
            ],
        )

    if cur.execute("SELECT COUNT(*) FROM reminders").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO reminders (operator, platform, store_name, title, detail, remind_at, status) VALUES (?, ?, ?, ?, ?, ?, 'scheduled')",
            [
                ("小王(SHEIN/Temu)", "SHEIN", "STORE-US-01 (US半托管)", "2027冬促(63926)报名最终截止提醒", "洛杉矶时间12/25 01:59（北京时间17:59）截单，复核27/27全部审核通过。", "2026-12-25 14:00"),
                ("小王(SHEIN/Temu)", "SHEIN", "STORE-US-01 (US半托管)", "手推车$29.99限时折扣14天复盘验收", "检查周销是否>=10单，若仍<5单则停止SHEIN让利转Amazon/Walmart清仓。", "2027-01-10 09:30"),
            ],
        )

    conn.commit()
    conn.close()


# ==================== Settings helpers (key/value in `settings` table) ====================
SETTING_DEFAULTS = {
    "scan_max_steps": 25,        # max hand-eye steps per inspection
    "scan_max_minutes": 20,      # hard time limit per inspection
    "exp_require_review": 0,     # 1 = distilled experiences wait for boss approval
    "terminal_code": "",         # access code required by operator terminals (empty = open)
}


def get_setting(key: str, default=None):
    conn = get_conn()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    conn.close()
    if row is None:
        return SETTING_DEFAULTS.get(key, default) if default is None else default
    try:
        return json.loads(row["value"])
    except Exception:
        return row["value"]


def set_setting(key: str, value):
    conn = get_conn()
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP",
        (key, json.dumps(value, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def log_audit(action: str, target: str = "", detail: str = "", actor: str = "boss"):
    try:
        conn = get_conn()
        conn.execute(
            "INSERT INTO audit_logs (actor, action, target, detail) VALUES (?, ?, ?, ?)",
            (actor, action, target, detail[:500]),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass
