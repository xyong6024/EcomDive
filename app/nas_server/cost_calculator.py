"""
Dynamic Resource Library Parser, Multi-Sheet Schema Inspector, Filter/Query Engine & Margin Calculator.
- Zero fixed column assumptions & zero hardcoded SKU truncation!
- Parses ALL sheets of Excel (.xlsx/.xls), CSV (.csv), text (.md/.txt/.json), Word (.docx via stdlib XML), and PDF (optional pypdf).
- Gives AI the full catalog/schemas so IT decides which sheet, SKU, or filter condition to query via /api/docs/query.
"""

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl

from db import get_conn, get_setting
from lingxing_sync import get_cached_warehouse_stock, get_lingxing_config


DOC_CATEGORIES = {
    "cost_sheet": "月度成本底表",
    "warehouse_3pl": "三方海外仓库存/库龄表",
    "platform_rules": "平台规则与促销政策",
    "competitor_seo": "竞品对标与SEO词库",
    "other_docs": "其他运营资料",
}

_TABLE_EXTS = (".xlsx", ".xls", ".csv")
_TEXT_EXTS = (".md", ".txt", ".json")


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("$", "").replace("€", "").replace("¥", "").replace("￥", "").replace("%", "")
    try:
        return float(s)
    except Exception:
        return None


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return f"{v:.4f}".rstrip("0").rstrip(".")
    return str(v).strip()


def _detect_header_idx(rows: List[tuple]) -> int:
    """Pick the most likely header row among the first 10 rows (prefers rows containing key business words)."""
    key_words = ("sku", "货号", "编码", "品名", "型号", "名称", "asin", "cost", "成本", "报价", "库存", "库龄", "usd", "qty")
    best_idx = 0
    best_score = -1
    for idx, r in enumerate(rows[:10]):
        vals = [_cell_str(c) for c in r if c is not None and _cell_str(c)]
        if len(vals) < 2:
            continue
        low = " ".join(vals).lower()
        hits = sum(1 for k in key_words if k in low)
        text_ratio = sum(1 for v in vals if _to_float(v) is None) / len(vals)
        score = hits * 3 + len(vals) * 0.2 + text_ratio * 2
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _read_docx_text(fp: Path, max_chars: int = 8000) -> str:
    try:
        with zipfile.ZipFile(fp, "r") as z:
            xml_bytes = z.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paras = []
        for p in root.findall(".//w:p", ns):
            texts = [t.text for t in p.findall(".//w:t", ns) if t.text]
            if texts:
                paras.append("".join(texts))
        return "\n".join(paras)[:max_chars]
    except Exception as e:
        return f"[DOCX读取失败: {e}]"


def _read_pdf_text(fp: Path, max_chars: int = 8000) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(fp))
        parts = []
        for page in reader.pages[:15]:
            txt = page.extract_text() or ""
            if txt.strip():
                parts.append(txt.strip())
            if sum(len(x) for x in parts) >= max_chars:
                break
        return "\n\n".join(parts)[:max_chars] or "[PDF未提取到文字（可能是扫描件）]"
    except ImportError:
        return "[未安装 pypdf，暂无法自动提取 PDF 正文（安装 pypdf 或转为 .md/.txt/.docx 即可直读）]"
    except Exception as e:
        return f"[PDF读取失败: {e}]"


def read_doc_text(fp: Path, max_chars: int = 6000) -> str:
    stat = fp.stat()
    return _cached_doc_text(fp, max_chars, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=64)
def _cached_doc_text(fp: Path, max_chars: int, mtime_ns: int, size: int) -> str:
    ext = fp.suffix.lower()
    if ext in _TEXT_EXTS:
        return fp.read_text(encoding="utf-8", errors="ignore")[:max_chars]
    if ext == ".docx":
        return _read_docx_text(fp, max_chars)
    if ext == ".pdf":
        return _read_pdf_text(fp, max_chars)
    return ""


@lru_cache(maxsize=32)
def _sheet_names(fp: Path, version: tuple) -> list:
    if fp.suffix.lower() == ".csv":
        return ["CSV"]
    wb = openpyxl.load_workbook(fp, data_only=True, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


@lru_cache(maxsize=32)
def _read_sheet_table(fp: Path, version: tuple, sheet_name: Optional[str] = None, max_rows: int = 5000) -> Dict[str, Any]:
    """Read a single Excel sheet or CSV into {sheet, headers, rows_dicts, total_rows}."""
    ext = fp.suffix.lower()
    raw_rows: List[tuple] = []
    used_sheet = sheet_name or "default"

    if ext == ".csv":
        with fp.open("r", encoding="utf-8-sig", errors="ignore") as f:
            reader = csv.reader(f)
            for i, r in enumerate(reader):
                raw_rows.append(tuple(r))
                if i >= max_rows:
                    break
        used_sheet = "CSV"
    else:
        wb = openpyxl.load_workbook(fp, data_only=True, read_only=True)
        try:
            used_sheet = sheet_name if (sheet_name and sheet_name in wb.sheetnames) else wb.sheetnames[0]
            ws = wb[used_sheet]
            for i, r in enumerate(ws.iter_rows(values_only=True)):
                raw_rows.append(r)
                if i >= max_rows:
                    break
        finally:
            wb.close()

    if not raw_rows:
        return {"sheet": used_sheet, "headers": [], "rows": [], "total_rows": 0}

    h_idx = _detect_header_idx(raw_rows)
    header_raw = raw_rows[h_idx]
    headers: List[str] = []
    seen = {}
    for ci, c in enumerate(header_raw):
        name = _cell_str(c) or f"列{ci+1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        headers.append(name)

    # Trim trailing completely empty columns
    last_non_empty = len(headers)
    while last_non_empty > 0 and headers[last_non_empty - 1].startswith("列"):
        col_i = last_non_empty - 1
        if all(col_i >= len(r) or r[col_i] is None or _cell_str(r[col_i]) == "" for r in raw_rows[h_idx + 1 : h_idx + 20]):
            last_non_empty -= 1
        else:
            break
    headers = headers[:last_non_empty]

    records: List[Dict[str, str]] = []
    for r in raw_rows[h_idx + 1 :]:
        if not r:
            continue
        rec = {}
        non_empty = False
        for ci, h in enumerate(headers):
            val = _cell_str(r[ci]) if ci < len(r) else ""
            if val:
                non_empty = True
            rec[h] = val
        if non_empty:
            records.append(rec)

    return {"sheet": used_sheet, "headers": headers, "rows": records, "total_rows": len(records)}


def get_doc_schema(fp: Path) -> Dict[str, Any]:
    """Return full schema of ALL non-empty sheets (or text excerpt) so AI decides how to query it."""
    if not fp.exists():
        return {"kind": "missing", "sheets": [], "total_rows": 0}
    ext = fp.suffix.lower()
    if ext == ".csv":
        stat = fp.stat()
        tbl = _read_sheet_table(fp, (stat.st_mtime_ns, stat.st_size), max_rows=3000)
        return {
            "kind": "table",
            "total_rows": tbl["total_rows"],
            "sheets": [{
                "name": "CSV",
                "rows": tbl["total_rows"],
                "headers": tbl["headers"][:40],
                "sample": tbl["rows"][:2],
            }],
        }
    if ext in (".xlsx", ".xls"):
        sheets_info = []
        total = 0
        try:
            wb = openpyxl.load_workbook(fp, data_only=True, read_only=True)
            names = list(wb.sheetnames)
            for sn in names[:20]:
                ws = wb[sn]
                raw = []
                row_cnt = 0
                for r in ws.iter_rows(values_only=True):
                    if r and any(c is not None and _cell_str(c) for c in r):
                        row_cnt += 1
                        if len(raw) < 12:
                            raw.append(r)
                if row_cnt <= 0:
                    continue
                h_idx = _detect_header_idx(raw)
                hdrs = [_cell_str(c) for c in (raw[h_idx] if h_idx < len(raw) else ())]
                # keep up to last non-empty header
                while hdrs and hdrs[-1] == "":
                    hdrs.pop()
                data_cnt = max(0, row_cnt - h_idx - 1)
                total += data_cnt
                sample = []
                for sr in raw[h_idx + 1 : h_idx + 3]:
                    sample.append({(hdrs[i] or f"列{i+1}"): _cell_str(sr[i]) if i < len(sr) else "" for i in range(min(len(hdrs), 20))})
                sheets_info.append({
                    "name": sn,
                    "rows": data_cnt,
                    "headers": [h or f"列{i+1}" for i, h in enumerate(hdrs[:35])],
                    "sample": sample,
                })
            wb.close()
        except Exception as e:
            return {"kind": "error", "error": str(e), "sheets": [], "total_rows": 0}
        return {"kind": "table", "total_rows": total, "sheets": sheets_info}

    txt = read_doc_text(fp, max_chars=2500)
    return {"kind": "text", "total_rows": len(txt.splitlines()), "excerpt": txt, "sheets": []}


def inspect_uploaded_file(fp: Path, category: str) -> Dict[str, Any]:
    """Auto-parse ANY uploaded file to extract real item_count & concise multi-sheet summary."""
    ext = fp.suffix.lower()
    if ext in _TABLE_EXTS:
        schema = get_doc_schema(fp)
        if schema.get("kind") == "error":
            return {"item_count": 0, "summary": f"表格解析提示：{schema.get('error')}"}
        sheet_names = [f"{s['name']}({s['rows']}行)" for s in schema["sheets"][:6]]
        more = f" 等{len(schema['sheets'])}个工作表" if len(schema["sheets"]) > 6 else ""
        return {
            "item_count": schema["total_rows"],
            "summary": f"{'CSV' if ext=='.csv' else 'Excel'} 表格（共 {schema['total_rows']} 行）：{', '.join(sheet_names)}{more}",
        }
    if ext in _TEXT_EXTS or ext in (".docx", ".pdf"):
        txt = read_doc_text(fp, max_chars=1000)
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        preview = " ".join(lines[:3])[:160]
        return {"item_count": len(lines), "summary": preview or f"{ext.upper().lstrip('.')} 文档"}
    size_kb = round(fp.stat().st_size / 1024.0, 1) if fp.exists() else 0
    return {"item_count": 1, "summary": f"{ext.upper().lstrip('.') or 'FILE'} 资料文件（{size_kb} KB）"}


def query_doc_data(
    doc: Dict[str, Any],
    sheet: Optional[str] = None,
    keyword: str = "",
    column: str = "",
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    sort_by: str = "",
    desc: bool = False,
    limit: int = 40,
    preload: bool = False,
) -> Dict[str, Any]:
    """Dynamically search/filter/sort ANY uploaded Excel/CSV (all sheets) or text doc."""
    fp = Path(doc["file_path"])
    if not fp.exists():
        return {"ok": False, "error": "文件不存在", "matches": []}

    ext = fp.suffix.lower()
    if ext not in _TABLE_EXTS:
        txt = read_doc_text(fp, max_chars=6000)
        if preload:
            return {"ok": True, "preloaded": doc["id"]}
        if keyword:
            keys = [k.strip().lower() for k in re.split(r"[,，;\s]+", keyword) if k.strip()]
            hit_lines = [ln for ln in txt.splitlines() if any(k in ln.lower() for k in keys)]
            return {"ok": True, "filename": doc["filename"], "kind": "text", "total_matches": len(hit_lines), "text": "\n".join(hit_lines[:limit])}
        return {"ok": True, "filename": doc["filename"], "kind": "text", "text": txt[:4000]}

    keys = [k.strip().lower() for k in re.split(r"[,，;|\s]+", keyword or "") if k.strip()]
    stat = fp.stat()
    version = (stat.st_mtime_ns, stat.st_size)
    all_names = _sheet_names(fp, version)
    if preload:
        for sn in all_names[:20]:
            _read_sheet_table(fp, version, sn)
        return {"ok": True, "preloaded": doc["id"]}
    sheets_to_scan = [sheet] if (sheet and sheet in all_names) else all_names[:12]

    matches: List[Dict[str, Any]] = []
    for sn in sheets_to_scan:
        tbl = _read_sheet_table(fp, version, sn)
        if not tbl["headers"]:
            continue
        for row in tbl["rows"]:
            if keys:
                joined = " ".join(row.values()).lower()
                if not any(k in joined for k in keys):
                    continue
            if column and (min_val is not None or max_val is not None):
                # fuzzy match column header name
                matched_col = next((h for h in tbl["headers"] if column.lower() in h.lower()), None)
                if not matched_col:
                    continue
                nv = _to_float(row.get(matched_col))
                if nv is None:
                    continue
                if min_val is not None and nv < min_val:
                    continue
                if max_val is not None and nv > max_val:
                    continue
            matches.append({"_sheet": tbl["sheet"], **row})

    if sort_by and matches:
        sample_keys = list(matches[0].keys())
        sort_col = next((h for h in sample_keys if sort_by.lower() in h.lower()), None)
        if sort_col:
            matches.sort(key=lambda r: (_to_float(r.get(sort_col)) is None, _to_float(r.get(sort_col)) or 0.0), reverse=desc)

    return {
        "ok": True,
        "doc_id": doc["id"],
        "filename": doc["filename"],
        "kind": "table",
        "sheets_scanned": sheets_to_scan,
        "total_matches": len(matches),
        "matches": matches[: max(1, min(100, limit))],
    }


def _platform_matches(platforms_json: str, target_platform: str) -> bool:
    try:
        plats = json.loads(platforms_json or '["ALL"]')
    except Exception:
        plats = ["ALL"]
    up = {str(p).upper() for p in plats}
    return "ALL" in up or target_platform.upper() in up


def get_platform_docs(platform: str) -> List[Dict[str, Any]]:
    """Return ONLY enabled NAS resource library docs applicable to this specific platform (ZERO cross-platform pollution!)."""
    conn = get_conn()
    rows = conn.execute("SELECT * FROM knowledge_docs WHERE enabled=1 ORDER BY id DESC").fetchall()
    conn.close()
    matched = []
    for r in rows:
        d = dict(r)
        if _platform_matches(d.get("platforms_json", '["ALL"]'), platform):
            d["platforms"] = json.loads(d.get("platforms_json") or '["ALL"]')
            d["category_label"] = DOC_CATEGORIES.get(d["category"], d["category"])
            fp = Path(d["file_path"])
            if d["category"] in ("platform_rules", "competitor_seo", "other_docs") and fp.exists():
                if fp.suffix.lower() in _TEXT_EXTS or fp.suffix.lower() in (".docx", ".pdf"):
                    d["content_excerpt"] = read_doc_text(fp, max_chars=2500)
            matched.append(d)
    return matched


def parse_latest_price_sheet(platform: str = "ALL") -> Dict[str, Any]:
    """Read summary info of the latest cost sheet (full rows are queried dynamically by AI via /api/docs/query)."""
    conn = get_conn()
    doc_rows = conn.execute(
        "SELECT * FROM knowledge_docs WHERE enabled=1 AND category='cost_sheet' ORDER BY id DESC"
    ).fetchall()
    row = None
    for dr in doc_rows:
        if _platform_matches(dr["platforms_json"], platform):
            row = dr
            break
    if not row:
        row = conn.execute("SELECT * FROM price_sheets ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    if not row:
        return {"loaded": False, "filename": "", "sku_count": 0, "sheets": []}
    fp = Path(row["file_path"])
    schema = get_doc_schema(fp) if fp.exists() else {"sheets": [], "total_rows": 0}
    return {
        "loaded": fp.exists(),
        "doc_id": dict(row).get("id"),
        "filename": row["filename"],
        "uploaded_at": row["uploaded_at"],
        "sku_count": schema.get("total_rows", 0),
        "sheets": schema.get("sheets", []),
    }


def get_platform_rule(platform: str) -> Dict[str, Any]:
    """Editable platform economics rule (commission + shipping subsidy + login_url + patrol_modules), maintained by the boss in Settings."""
    conn = get_conn()
    row = conn.execute(
        "SELECT commission_rate, subsidy_threshold, subsidy_amount, rule_note, COALESCE(login_url, '') AS login_url, COALESCE(patrol_modules, '') AS patrol_modules, platform_prompt, read_only FROM platforms WHERE UPPER(code)=UPPER(?)",
        (platform,),
    ).fetchone()
    conn.close()
    if not row:
        return {"commission_rate": 0.08, "subsidy_threshold": 0.0, "subsidy_amount": 0.0, "rule_note": "", "login_url": "", "patrol_modules": "", "platform_prompt": "", "read_only": True}
    return {
        "commission_rate": float(row["commission_rate"] or 0.0),
        "subsidy_threshold": float(row["subsidy_threshold"] or 0.0),
        "subsidy_amount": float(row["subsidy_amount"] or 0.0),
        "rule_note": row["rule_note"] or "",
        "login_url": (row["login_url"] or "").strip(),
        "patrol_modules": (row["patrol_modules"] or "").strip(),
        "platform_prompt": (row["platform_prompt"] or "").strip(),
        "read_only": row["read_only"] != 0,
    }


def calculate_platform_margin(
    platform: str,
    retail_price: float,
    landed_cost: float,
    last_mile_shipping: float,
    commission_rate: Optional[float] = None,
) -> Dict[str, Any]:
    """Deterministic unit economics calculator driven by editable platform config."""
    rule = get_platform_rule(platform)
    notes: List[str] = []

    comm = commission_rate if commission_rate is not None else rule["commission_rate"]
    subsidy = 0.0
    if rule["subsidy_amount"] > 0 and rule["subsidy_threshold"] > 0 and retail_price < rule["subsidy_threshold"]:
        subsidy = rule["subsidy_amount"]
        notes.append(f"{platform} 售价 <{rule['subsidy_threshold']:g} 触发买家运费补贴 +{rule['subsidy_amount']:g}")
    if rule["rule_note"]:
        notes.append(rule["rule_note"])

    platform_fee = round(retail_price * comm, 2)
    net_revenue = round(retail_price + subsidy - platform_fee, 2)
    total_cost = round(landed_cost + last_mile_shipping, 2)
    net_profit = round(net_revenue - total_cost, 2)
    margin_pct = round((net_profit / retail_price * 100.0), 1) if retail_price > 0 else 0.0

    return {
        "platform": platform,
        "retail_price": round(retail_price, 2),
        "shipping_subsidy": subsidy,
        "commission_fee": platform_fee,
        "landed_cost": round(landed_cost, 2),
        "last_mile_shipping": round(last_mile_shipping, 2),
        "net_profit": net_profit,
        "margin_pct": margin_pct,
        "profitable": net_profit > 0,
        "notes": notes,
    }


def build_inspection_context(platform: str, operator: str = "") -> Dict[str, Any]:
    """Aggregate live NAS truth + full multi-sheet resource catalog so AI decides what to query & analyze."""
    conn = get_conn()
    exp_rows = conn.execute(
        """SELECT platform, category, rule_text, scope, exp_kind, rule_type, source_operator
           FROM experiences
           WHERE approved=1 AND COALESCE(deleted,0)=0
             AND (platform='ALL' OR UPPER(platform)=UPPER(?))
             AND (COALESCE(scope,'company')='company' OR (? != '' AND source_operator=?))
           ORDER BY CASE WHEN COALESCE(scope,'company')='company' THEN 0 ELSE 1 END,
                    CASE WHEN COALESCE(exp_kind,'soft')='hard' THEN 0 ELSE 1 END,
                    id DESC
           LIMIT 35""",
        (platform, operator or "", operator or ""),
    ).fetchall()
    task_rows = conn.execute(
        "SELECT id, priority, title, status FROM tasks WHERE UPPER(platform)=UPPER(?) AND status IN ('pending','accepted','in_progress') ORDER BY id DESC LIMIT 20",
        (platform,),
    ).fetchall()
    exec_task_rows = conn.execute(
        """SELECT id, priority, title, mechanism, status, COALESCE(result_note,'') AS result_note,
                  COALESCE(due_date,'') AS due_date, COALESCE(completed_at,'') AS completed_at
           FROM tasks
           WHERE UPPER(platform)=UPPER(?) AND status IN ('accepted','in_progress','done')
           ORDER BY id DESC LIMIT 12""",
        (platform,),
    ).fetchall()
    rem_rows = conn.execute(
        "SELECT id, title, remind_at FROM reminders WHERE UPPER(platform)=UPPER(?) AND status='scheduled' ORDER BY remind_at ASC LIMIT 15",
        (platform,),
    ).fetchall()
    conn.close()

    price_data = parse_latest_price_sheet(platform=platform)
    matched_docs = get_platform_docs(platform)

    # Full schema catalog for EVERY matching doc (cost_sheet, warehouse_3pl, rules, seo, other)
    resource_catalog = []
    for d in matched_docs:
        fp = Path(d["file_path"])
        schema = get_doc_schema(fp)
        resource_catalog.append({
            "id": d["id"],
            "filename": d["filename"],
            "category": d["category"],
            "category_label": d["category_label"],
            "platforms": d["platforms"],
            "item_count": schema.get("total_rows", d["item_count"]),
            "kind": schema.get("kind"),
            "sheets": schema.get("sheets", []),
            "summary": d["summary"],
            "note": d["note"],
            "content_excerpt": d.get("content_excerpt", ""),
        })

    stock_data = get_cached_warehouse_stock()
    lx_cfg = get_lingxing_config()
    lx_plats = {str(p).upper() for p in (lx_cfg.get("platforms") or [])}
    lx_applicable = ("ALL" in lx_plats) or (platform.upper() in lx_plats)

    stock_items = (stock_data.get("items") or []) if lx_applicable else []
    aging_alerts = []
    low_stock_alerts = []
    for it in stock_items[:500]:
        sku = it.get("sku") or it.get("msku") or it.get("product_sku") or ""
        avail = int(it.get("product_valid_num") or it.get("available_num") or it.get("quantity") or 0)
        age = int(it.get("stock_age") or it.get("aging_days") or 0)
        if age >= 60 and avail > 0:
            aging_alerts.append({"sku": sku, "avail": avail, "aging_days": age})
        elif 0 < avail <= 15:
            low_stock_alerts.append({"sku": sku, "avail": avail, "aging_days": age})

    return {
        "platform": platform,
        "experiences": [dict(r) for r in exp_rows],
        "scan_limits": {
            "max_steps": int(get_setting("scan_max_steps", 25) or 25),
            "max_minutes": int(get_setting("scan_max_minutes", 20) or 20),
        },
        "platform_rule": get_platform_rule(platform),
        "open_tasks": [dict(r) for r in task_rows],
        "recent_executed_tasks": [dict(r) for r in exec_task_rows],
        "scheduled_reminders": [dict(r) for r in rem_rows],
        "resource_docs": resource_catalog,
        "price_sheet": price_data,
        "lingxing_3pl": {
            "applicable": lx_applicable,
            "configured_platforms": lx_cfg.get("platforms") or [],
            "synced_at": stock_data.get("synced_at", ""),
            "total_skus": stock_data.get("count", 0) if lx_applicable else 0,
            "aging_alerts_60d": aging_alerts[:20],
            "low_stock_alerts": low_stock_alerts[:20],
        },
    }
