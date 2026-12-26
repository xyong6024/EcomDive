"""
Autonomous First-Principles Physical-Mouse Store Inspection Engine (Phase 2).
- Phase A: Hydrates live context from NAS (monthly cost sheet + Lingxing 3PL real stock/aging + shared experiences).
- Phase B: Fast Vision Hand-Eye Loop (1280px JPEG ~90KB -> NAS vision_fast model -> Win32 physical_agent SendInput).
           STRICT READ-ONLY inside platforms; pops borderless yellow/black human-handoff sticker on login/CAPTCHA.
- Phase C: Pro Brain GM-level Strategic Synthesis -> structured Today's Tasks vs. Future Reminders + Nano Banana auto image gen.
- Phase D: Atomic commit to NAS (/api/inspection/commit) so tasks appear instantly on both Ops Drawer & Boss Console.
"""

import base64
import hashlib
import io
import json
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx
from PIL import Image, ImageChops, ImageGrab, ImageStat

ZINIAO_PLATFORMS = {"AMAZON", "WALMART", "TIKTOK", "WAYFAIR", "EBAY"}
SEARCH_ALLOW_WORDS = ("搜", "查", "筛选", "关键词", "search", "filter", "query", "help", "sku", "订单号")
SEARCH_DENY_WORDS = ("价", "库存", "金额", "数量", "密码", "折扣", "标题", "描述", "备注", "price", "stock", "qty", "password", "discount", "title")

# Reuse root physical_agent.py (works both in dev repo and PyInstaller bundle)
if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys._MEIPASS)
else:
    ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import physical_agent  # noqa: E402

FORBIDDEN_WRITE_KEYWORDS = (
    "保存", "发布", "提交", "上传", "删除", "下架", "确认修改", "改价", "报名提交", "同意扣款",
    "确认提交", "立即发布", "确认删除", "批量修改", "修改价格", "开启托管", "关闭店铺", "提现", "转账",
    "save", "publish", "submit", "upload", "delete", "remove", "confirm", "apply changes", "checkout", "pay now",
)

PLATFORM_PRINCIPLES = {
    "SHEIN": (
        "【SHEIN 美区半托管自由探索线索（非死板 SOP，请根据你看到的真实异常自主决定先查哪）】\n"
        "- 关注线索：官方活动/大促日历与报名锁价规则、履约/待揽收/退货风险、SPU分级(D1/C2/C1)流量断崖、"
        "结算收入明细（重点核对美区 <$30 订单 $2.99 运费补贴与 GOFO 面单）、前台头部竞品主图与 $29.99 卡位；\n"
        "- 遇到不确定的活动叠加或定价规则，可主动点开平台帮助中心搜索规则文档；\n"
        "- 三方海外仓后台标示的库存多为保权重虚标，真实库存/库龄一律以领星 ERP 预警为准。"
    ),
    "TEMU": (
        "【Temu 半托管自由探索线索（非死板 SOP，请根据你看到的真实异常自主决定先查哪）】\n"
        "- 关注线索：官方活动/秒杀日历与历史最低价校验、履约/轨迹/延迟发货红线、核价预警与流量掉量款、"
        "财务结算与 <$30 运费补贴、前台同款竞品比价与主图卖点；\n"
        "- 遇到不确定的核价或活动规则，可主动点开平台帮助中心查证；\n"
        "- 三方海外仓后台库存多为共享虚标，真实库存/库龄一律以领星 ERP 预警为准。"
    ),
}

DEFAULT_PRINCIPLES = (
    "【跨境店铺第一性原理探索线索（非死板 SOP，请像顶级操盘手一样顺藤摸瓜）】\n"
    "- 你拥有完全自主决策权：看到任何异常（销量骤降、积压滞销、评分预警、费用异常），自行决定下一步先看官方促销日历、"
    "去帮助中心查清平台定价/活动红线、进财务流水核实补贴/佣金，还是打开无痕前台看真实竞品；\n"
    "- 永远顺着“根因”深挖，不要机械点菜单。"
)


def _list_visible_windows() -> List[Dict[str, Any]]:
    """Enumerate visible top-level desktop windows (title + hwnd) via pure Win32."""
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    results: List[Dict[str, Any]] = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lp):
        if not u32.IsWindowVisible(hwnd):
            return True
        length = u32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and not any(skip in title.lower() for skip in ("storecopilot", "program manager", "windows input experience", "nvidia geforce", "shadowedge")):
            results.append({"hwnd": int(hwnd), "title": title})
        return True

    u32.EnumWindows(EnumProc(_cb), 0)
    return results


def _activate_hwnd(hwnd: int) -> bool:
    """Restore (if minimized), bring to foreground, and maximize cleanly."""
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        h = wintypes.HWND(int(hwnd))
        if u32.IsIconic(h):
            u32.ShowWindow(h, 9)  # SW_RESTORE
        # Brief thread-input attach trick so Windows reliably grants foreground focus
        cur_tid = k32.GetCurrentThreadId()
        fg = u32.GetForegroundWindow()
        fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur_tid:
            u32.AttachThreadInput(fg_tid, cur_tid, True)
        u32.ShowWindow(h, 3)  # SW_MAXIMIZE
        u32.SetForegroundWindow(h)
        u32.BringWindowToTop(h)
        if fg_tid and fg_tid != cur_tid:
            u32.AttachThreadInput(fg_tid, cur_tid, False)
        return True
    except Exception:
        return False


def _focus_target_window(platform: str, keyword: str = "") -> Optional[str]:
    """Find and bring the best matching seller/browser window to the foreground."""
    wins = _list_visible_windows()
    if not wins:
        return None
    plat_low = (platform or "").lower()
    kw_low = (keyword or "").lower().strip()
    is_ziniao = (platform or "").upper() in ZINIAO_PLATFORMS
    alias_map = {
        "shein": ("shein", "geiwohuo", "sbn", "seller", "商家"),
        "temu": ("temu", "seller", "卖家"),
        "amazon": ("amazon", "seller central", "紫鸟", "superbrowser", "ziniao"),
        "walmart": ("walmart", "seller", "紫鸟", "superbrowser", "ziniao"),
        "ebay": ("ebay", "seller", "紫鸟", "superbrowser", "ziniao"),
        "tiktok": ("tiktok", "seller", "紫鸟", "superbrowser", "ziniao"),
        "wayfair": ("wayfair", "partner", "紫鸟", "superbrowser", "ziniao"),
        "cdiscount": ("cdiscount", "seller", "octopia"),
        "aliexpress": ("aliexpress", "速卖通", "seller"),
        "shopify": ("shopify", "admin"),
    }
    aliases = alias_map.get(plat_low, (plat_low,)) if plat_low else ()

    best = None
    best_score = 0
    for w in wins:
        tl = w["title"].lower()
        # Avoid clicking back into our own IDE/chat app, ShadowEdge, or our own NAS Boss Console tab!
        if any(
            b in tl
            for b in (
                "antigravity", "visual studio code", "cursor", "powershell", "cmd.exe", "shadowedge",
                "nas 老板中控台", "跨境店铺 ai 巡检", "127.0.0.1:8088", "localhost:8088",
            )
        ):
            continue
        score = 0
        if kw_low and kw_low in tl:
            score += 100
        if any(a and a in tl for a in aliases):
            score += 50
        if is_ziniao and any(z in tl for z in ("紫鸟", "ziniao", "superbrowser")):
            score += 35
        # Only add small browser tie-breaker when platform/keyword ALREADY matched (never hijack unrelated tabs like Douyin!)
        if score > 0 and any(br in tl for br in ("google chrome", "microsoft edge", "mozilla firefox", "紫鸟", "superbrowser")):
            score += 15
        if score > best_score:
            best_score = score
            best = w

    if best and best_score >= 35:
        if _activate_hwnd(best["hwnd"]):
            time.sleep(0.6)
            return best["title"]
    return None


def _find_chrome_exe() -> Optional[str]:
    """Locate Chrome across system, per-user LOCALAPPDATA, PATH, and Windows Registry App Paths."""
    import os
    import shutil

    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe"),
    ]
    for exe in candidates:
        if exe and Path(exe).exists():
            return exe
    found = shutil.which("chrome") or shutil.which("chrome.exe")
    if found:
        return found
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val and Path(val).exists():
                        return str(val)
            except OSError:
                pass
    except Exception:
        pass
    return None


def _find_edge_exe() -> Optional[str]:
    import os
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for exe in candidates:
        if exe and Path(exe).exists():
            return exe
    return None


def _launch_vps_target(vps_tool: str = "mstsc", vps_target: str = "", local_path: str = "") -> Optional[str]:
    """Launch a local remote-desktop client or .rdp/.lnk shortcut for VPS inspection."""
    import os
    lp = (local_path or "").strip()
    if lp and Path(lp).exists():
        try:
            os.startfile(lp)
            return f"已启动本地远程快捷方式：{Path(lp).name}"
        except Exception:
            pass
    tool = (vps_tool or "mstsc").lower().strip()
    if tool == "mstsc":
        cmd = ["mstsc.exe"]
        if vps_target and "." in vps_target:
            cmd.append(f"/v:{vps_target.strip()}")
        try:
            subprocess.Popen(cmd)
            return "已启动 Windows 远程桌面 (mstsc)"
        except Exception:
            pass
    elif tool in ("sunlogin", "向日葵"):
        for p in (
            r"C:\Program Files\Oray\SunLogin\SunloginClient\SunloginClient.exe",
            r"C:\Program Files (x86)\Oray\SunLogin\SunloginClient\SunloginClient.exe",
        ):
            if Path(p).exists():
                subprocess.Popen([p])
                return "已启动向日葵远程控制"
    elif tool == "todesk":
        for p in (
            r"C:\Program Files\ToDesk\ToDesk.exe",
            r"C:\Program Files (x86)\ToDesk\ToDesk.exe",
        ):
            if Path(p).exists():
                subprocess.Popen([p])
                return "已启动 ToDesk"
    return None


def _open_url_normal(url: str):
    """Open a regular browser window/tab (reuses normal Chrome/Edge login sessions)."""
    if not url or not url.startswith(("http://", "https://")):
        return
    exe = _find_chrome_exe()
    if exe:
        subprocess.Popen([exe, "--new-window", url])
        return
    subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)


SAFE_HOTKEYS = {
    "esc", "escape", "ctrl+t", "ctrl+tab", "ctrl+shift+tab", "alt+tab",
    "alt+left", "alt+right", "pgdn", "pgup", "pagedown", "pageup", "f5", "ctrl+r", "ctrl+l",
}


def _read_latest_download(since_ts: float, max_rows: int = 35) -> str:
    """Read the newest exported .csv/.xlsx/.xls file in Windows Downloads folder (0 visual steps!)."""
    import csv
    dl_dir = Path.home() / "Downloads"
    if not dl_dir.exists():
        return "（未找到 Downloads 下载目录）"
    cutoff = max(since_ts - 60.0, time.time() - 600.0)
    cands = []
    for f in dl_dir.iterdir():
        if not f.is_file():
            continue
        suf = f.suffix.lower()
        if suf not in (".csv", ".xlsx", ".xls"):
            continue
        try:
            mt = f.stat().st_mtime
            if mt >= cutoff:
                cands.append((mt, f))
        except Exception:
            pass
    if not cands:
        return "（下载目录中暂未发现刚导出的 CSV/Excel 文件，可能仍在下载中或尚未点击确认导出）"
    cands.sort(key=lambda x: x[0], reverse=True)
    target_f = cands[0][1]
    try:
        rows_out = []
        headers = []
        if target_f.suffix.lower() == ".csv":
            txt = ""
            for enc in ("utf-8-sig", "utf-8", "gb18030"):
                try:
                    txt = target_f.read_text(encoding=enc)
                    break
                except Exception:
                    continue
            reader = list(csv.reader(io.StringIO(txt)))
            if reader:
                headers = [str(c).strip() for c in reader[0]]
                for row in reader[1 : max_rows + 1]:
                    if any(str(x).strip() for x in row):
                        rows_out.append(" | ".join(str(x).strip()[:40] for x in row[:14]))
        else:
            import openpyxl
            wb = openpyxl.load_workbook(target_f, read_only=True, data_only=True)
            ws = wb.active
            it = ws.iter_rows(values_only=True)
            first = next(it, None)
            if first:
                headers = [str(c).strip() if c is not None else "" for c in first]
            for idx, row in enumerate(it):
                if idx >= max_rows:
                    break
                if any(v is not None and str(v).strip() for v in row):
                    rows_out.append(" | ".join((str(v).strip()[:40] if v is not None else "") for v in row[:14]))
            wb.close()
        total_hint = f"前 {len(rows_out)} 行"
        return (
            f"已解析最新导出文件「{target_f.name}」（{total_hint}）\n"
            f"列名: {', '.join(headers[:16])}\n"
            + "\n".join(rows_out)
        )[:3800]
    except Exception as e:
        return f"读取导出文件「{target_f.name}」失败：{e}"


def _open_incognito_url(url: str):
    """Open a clean Chrome Incognito (or Edge InPrivate) window."""
    if not url or not url.startswith(("http://", "https://")):
        return
    chrome = _find_chrome_exe()
    if chrome:
        subprocess.Popen([chrome, "--incognito", "--new-window", url])
        return
    edge = _find_edge_exe()
    if edge:
        subprocess.Popen([edge, "--inprivate", "--new-window", url])
        return
    subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)


def _grab_tiny_luma(size=(160, 90)) -> Image.Image:
    """Fast ~1-2ms grayscale thumbnail for local frame-stability / diff checks (zero LLM cost)."""
    return ImageGrab.grab().convert("L").resize(size, Image.Resampling.BILINEAR)


def _mean_frame_diff(a: Image.Image, b: Image.Image) -> float:
    """Mean absolute pixel delta (0-255) between two tiny grayscale frames."""
    diff = ImageChops.difference(a, b)
    stat = ImageStat.Stat(diff)
    return float(stat.mean[0]) if stat.mean else 0.0


def _wait_for_screen_settle(
    min_wait: float = 0.35,
    max_wait: float = 3.2,
    poll_interval: float = 0.22,
    stable_threshold: float = 1.6,
    stable_needed: int = 2,
    stop_check: Optional[Callable[[], bool]] = None,
) -> float:
    """
    Wait just long enough for the page to finish updating after a click/scroll/search:
    - Exits immediately once the screen stops changing for `stable_needed` consecutive checks.
    - Caps at `max_wait` if a video/spinner keeps animating.
    - Reacts immediately to `stop_check()` so emergency stop never lags.
    """
    t0 = time.time()
    deadline = t0 + max_wait
    while time.time() - t0 < min_wait:
        if stop_check and stop_check():
            return time.time() - t0
        time.sleep(min(0.12, min_wait))
    try:
        prev = _grab_tiny_luma()
    except Exception:
        time.sleep(max(0.2, min(1.2, max_wait - (time.time() - t0))))
        return time.time() - t0

    stable_hits = 0
    while time.time() < deadline:
        if stop_check and stop_check():
            break
        time.sleep(poll_interval)
        try:
            cur = _grab_tiny_luma()
            delta = _mean_frame_diff(prev, cur)
            prev = cur
        except Exception:
            break
        if delta < stable_threshold:
            stable_hits += 1
            if stable_hits >= stable_needed:
                break
        else:
            stable_hits = 0
    return time.time() - t0


def capture_compressed_jpeg_b64(max_width: int = 1280, quality: int = 70):
    """Capture screen and downscale to 1280px JPEG (~80-120KB) + return scale ratio back to real screen."""
    img = ImageGrab.grab().convert("RGB")
    orig_w, orig_h = img.size
    if orig_w > max_width:
        scale = orig_w / float(max_width)
        new_h = int(round(orig_h / scale))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)
    else:
        scale = 1.0
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return b64, scale, (orig_w, orig_h), img.size


def _extract_json_block(text: str) -> Optional[dict]:
    if not text:
        return None
    s = text.strip()
    start = s.find("{")
    end = s.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            return json.loads(s[start:end])
        except Exception:
            return None
    return None


def _is_forbidden_write(reason: str, target_label: str = "") -> bool:
    """Strictly check the ACTUAL target button/menu label — NOT reason prose where AI writes '严禁点击改价'."""
    label = (target_label or "").strip().lower()
    if label:
        return any(k in label for k in FORBIDDEN_WRITE_KEYWORDS)
    # Only fall back to reason when target_label is completely empty
    r_low = (reason or "").lower()
    return any(k in r_low for k in FORBIDDEN_WRITE_KEYWORDS)


def _auth_headers(access_code: str = "") -> Dict[str, str]:
    return {"X-Access-Code": access_code} if access_code else {}


def _fetch_nas_context(client: httpx.Client, nas_url: str, platform: str, operator: str, headers: Dict[str, str], target_id: Optional[int] = None) -> Dict[str, Any]:
    try:
        params: Dict[str, Any] = {"platform": platform, "operator": operator}
        if target_id:
            params["target_id"] = int(target_id)
        r = client.get(
            f"{nas_url.rstrip('/')}/api/inspection/context",
            params=params,
            headers=headers,
            timeout=15.0,
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return {"experiences": [], "open_tasks": [], "scheduled_reminders": [], "price_sheet": {}, "lingxing_3pl": {}, "scan_limits": {}, "store_memory": {}}


def _format_store_memory(mem: Dict[str, Any]) -> str:
    """Format L1 identity + L2 last snapshot + L3 active reasoning cases cleanly for AI continuity."""
    if not isinstance(mem, dict) or not mem:
        return "（本店铺尚无历史记忆，本次为首次建立 L1 身份、L2 首页快照与 L3 运营议题推演本）"
    lines = []
    ident = mem.get("identity")
    if ident:
        lines.append(f"• [L1 静态身份] {json.dumps(ident, ensure_ascii=False) if isinstance(ident, dict) else ident}")
    snap = mem.get("last_snapshot")
    if snap:
        lines.append(f"• [L2 上次首页与状态快照（用于增量对比，如发现下架/驳回/待单数变化立即深查）] {json.dumps(snap, ensure_ascii=False) if isinstance(snap, dict) else snap}")
    nf = (mem.get("next_focus") or "").strip()
    if nf:
        lines.append(f"• [L3 交接班优先深挖方向] {nf}")
    cases = mem.get("active_cases") or []
    if cases:
        lines.append("• [L3 进行中的运营议题推演本（每天巡检都要追踪今日切片趋势：提前起量就推进、明显恶化就回滚止损、平稳则追加切片不瞎折腾）]")
        for c in cases[:8]:
            if isinstance(c, dict):
                lines.append("  - " + json.dumps(c, ensure_ascii=False)[:420])
            else:
                lines.append(f"  - {str(c)[:300]}")
    return "\n".join(lines) if lines else "（尚无历史记忆）"


def _format_resource_catalog(docs: List[Dict[str, Any]]) -> str:
    """Compact schema catalog of ALL matching NAS docs (every sheet + real column names + row count + sample)."""
    if not docs:
        return "（当前平台资料库暂无启用文件）"
    lines = []
    for d in docs:
        lines.append(f"- doc_id={d['id']} | [{d.get('category_label')}] {d['filename']} (共 {d.get('item_count', 0)} 行)")
        if d.get("note"):
            lines.append(f"  备注: {d['note']}")
        for sh in (d.get("sheets") or [])[:10]:
            hdrs = ", ".join(sh.get("headers") or [])[:180]
            lines.append(f"  工作表「{sh['name']}」({sh['rows']}行) 列: {hdrs}")
        if d.get("content_excerpt"):
            lines.append(f"  正文摘要: {d['content_excerpt'][:260].replace(chr(10), ' ')}")
    return "\n".join(lines)


def _auto_lookup_mentioned_skus(client: httpx.Client, base: str, headers: Dict[str, str], platform: str, text: str) -> List[Dict[str, Any]]:
    """Safety net: extract SKU-like codes seen during browsing and pull matching rows across ALL cost/3PL sheets."""
    import re
    candidates = re.findall(r"\b(?=[A-Z0-9_-]{5,20}\b)(?=.*[A-Z])(?=.*\d)[A-Z0-9_-]+\b", text.upper())
    uniq = []
    for c in candidates:
        if c not in uniq and not c.startswith(("HTTP", "STEP", "YYYY", "GSU1", "UTF")):
            uniq.append(c)
        if len(uniq) >= 12:
            break
    if not uniq:
        return []
    try:
        r = client.post(
            f"{base}/api/docs/query",
            headers=headers,
            json={"platform": platform, "keyword": ",".join(uniq), "limit": 30},
            timeout=15.0,
        )
        if r.status_code == 200:
            return r.json().get("results") or []
    except Exception:
        pass
    return []


def _is_safe_search_input(reason: str, target_label: str = "") -> bool:
    combined = f"{reason} {target_label}".lower()
    if any(k in combined for k in SEARCH_DENY_WORDS):
        return False
    return any(k in combined for k in SEARCH_ALLOW_WORDS) or not target_label.strip()


def run_quick_scan(
    nas_url: str,
    operator: str,
    platform: str,
    store_name: str = "",
    chat_model_id: Optional[int] = None,
    max_steps: Optional[int] = None,
    max_minutes: Optional[int] = None,
    access_code: str = "",
    stop_event: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[str, int, int], None]] = None,
    model_name: str = "",
    before_capture: Optional[Callable[[], None]] = None,
    after_capture: Optional[Callable[[], None]] = None,
    prefer_incognito: bool = False,
    target: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Full Autonomous Physical-Mouse Read-Only Inspection Loop:
    - Auto-detects the real store name directly from the seller backend screenshot (no manual store setup!).
    - Exposes ALL matching NAS resource docs & sheet schemas so AI decides what to query via action='query_doc'.
    - Logs every step, safety block, and diagnosis to NAS (/api/scans).
    """
    cur_step = 0
    total_steps = max_steps or 25

    def emit(msg: str, step: Optional[int] = None, total: Optional[int] = None):
        nonlocal cur_step, total_steps
        if step is not None:
            cur_step = step
        if total is not None:
            total_steps = total
        if on_progress:
            try:
                on_progress(msg, cur_step, total_steps)
            except TypeError:
                on_progress(msg)

    def should_stop() -> bool:
        return bool(stop_event is not None and stop_event.is_set())

    base = nas_url.rstrip("/")
    headers = _auth_headers(access_code)
    tgt = dict(target) if isinstance(target, dict) else {}
    launch_mode = (tgt.get("launch_mode") or "").strip().lower()
    if launch_mode not in ("browser", "ziniao", "vps"):
        launch_mode = "ziniao" if platform.upper() in ZINIAO_PLATFORMS else "browser"
    if tgt:
        prefer_incognito = bool(tgt.get("incognito"))
    ziniao_kw = (tgt.get("ziniao_keyword") or "").strip()
    vps_tool = (tgt.get("vps_tool") or "mstsc").strip()
    vps_target = (tgt.get("vps_target") or "").strip()
    local_rdp_path = (tgt.get("local_rdp_path") or "").strip()
    custom_url = (tgt.get("custom_url") or "").strip()
    principles = PLATFORM_PRINCIPLES.get(platform.upper(), DEFAULT_PRINCIPLES)
    observations: List[str] = []
    queried_docs_results: List[Dict[str, Any]] = []
    steps_log: List[Dict[str, Any]] = []
    detected_store = (store_name or tgt.get("name") or "").strip()
    scan_id: Optional[int] = None
    scan_status = "failed"
    final_summary = ""
    added_t = 0
    added_r = 0
    started_ts = time.time()

    def _finish_scan(client: httpx.Client):
        if not scan_id:
            return
        try:
            client.post(
                f"{base}/api/scans/{scan_id}/finish",
                headers=headers,
                json={
                    "status": scan_status,
                    "store_name": detected_store,
                    "summary": final_summary,
                    "report_md": "\n".join(observations),
                    "steps": steps_log,
                    "added_tasks": added_t,
                    "added_reminders": added_r,
                },
                timeout=15.0,
            )
        except Exception:
            pass

    try:
        with httpx.Client(timeout=75.0, trust_env=False) as client:
            # ── Phase A: Hydrate live NAS truth + editable limits + dynamic resource catalog ──
            emit(f"正在连接 NAS 同步 {platform} 经验库、资料库表结构与巡检上限...", 0, total_steps)
            target_id = tgt.get("id")
            ctx = _fetch_nas_context(client, base, platform, operator, headers, target_id=target_id)
            store_memory = ctx.get("store_memory") or {}
            memory_block = _format_store_memory(store_memory)
            recent_exec = ctx.get("recent_executed_tasks") or []
            exec_audit_block = "\n".join(
                f"- [#{t['id']} {t.get('status')}] {t.get('title')} | 要求:{(t.get('mechanism') or '')[:90]}"
                + (f" | 运营备注:{t['result_note'][:90]}" if t.get("result_note") else " | （运营未留备注）")
                + (f" | 完成于:{t['completed_at']}" if t.get("completed_at") else f" | 日期:{t.get('due_date','')}")
                for t in recent_exec[:10]
            ) or "（近期无已接单/已完成待核验任务）"
            limits = ctx.get("scan_limits") or {}
            total_steps = int(max_steps or limits.get("max_steps") or 25)
            time_budget_min = int(max_minutes or limits.get("max_minutes") or 20)
            deadline_ts = started_ts + time_budget_min * 60

            try:
                sr = client.post(
                    f"{base}/api/scans",
                    headers=headers,
                    json={
                        "operator": operator,
                        "platform": platform,
                        "store_name": detected_store or "待自动识别",
                        "model_name": model_name,
                        "launch_mode": launch_mode,
                    },
                    timeout=10.0,
                )
                if sr.status_code == 200:
                    scan_id = sr.json().get("id")
                elif sr.status_code == 403:
                    return {"ok": False, "auth_error": True, "reply": "终端接入码不正确或未填写，请点击设置填入老板给的接入码。"}
            except Exception:
                pass

            exps = ctx.get("experiences") or []
            exp_cnt = len(exps)
            ps_info = ctx.get("price_sheet") or {}
            resource_docs = ctx.get("resource_docs") or []
            catalog_text = _format_resource_catalog(resource_docs)
            lx_info = ctx.get("lingxing_3pl") or {}
            plat_rule = ctx.get("platform_rule") or {}
            aging_alerts = lx_info.get("aging_alerts_60d") or []
            low_alerts = lx_info.get("low_stock_alerts") or []

            exp_block = "\n".join(
                f"- [{e.get('platform')}/{e.get('category')}] {e.get('rule_text')}" for e in exps
            ) or "（暂无沉淀经验）"

            plat_login_url = (plat_rule.get("login_url") or "").strip() if plat_rule else ""
            login_url = custom_url or plat_login_url
            login_url_line = (
                f"【当前目标/平台已配置后台地址（优先直达，省去搜索步数）】{login_url}\n"
                f"如果当前桌面未看到该卖家后台窗口，请直接用 action='open_url' 打开上述地址（无需先去搜索引擎搜入口）；仅当该地址无法访问时再自行搜索替代入口。"
                if (login_url and launch_mode == "browser")
                else ""
            )

            rule_line = ""
            if plat_rule:
                rule_line = (
                    f"【当前平台可配置经济规则】佣金率 {float(plat_rule.get('commission_rate', 0))*100:.1f}%"
                    + (
                        f" | 售价 <{plat_rule['subsidy_threshold']:g} 补贴 +{plat_rule['subsidy_amount']:g}"
                        if float(plat_rule.get("subsidy_amount", 0) or 0) > 0 and float(plat_rule.get("subsidy_threshold", 0) or 0) > 0
                        else ""
                    )
                    + (f" | {plat_rule['rule_note']}" if plat_rule.get("rule_note") else "")
                )

            lx_brief_lines = []
            if aging_alerts:
                lx_brief_lines.append(
                    "积压预警(>60天): "
                    + ", ".join(f"{a['sku']}({a['avail']}件/{a['aging_days']}天)" for a in aging_alerts[:10])
                )
            if low_alerts:
                lx_brief_lines.append(
                    "断货预警(<=15件): "
                    + ", ".join(f"{a['sku']}({a['avail']}件)" for a in low_alerts[:10])
                )
            lx_brief = "\n".join(lx_brief_lines) if lx_brief_lines else "（暂无领星 3PL 异常预警，如需查库龄可主动 query_doc 查询下方三方仓资料表）"

            emit(
                f"就绪：经验 {exp_cnt} 条 | 资料库 {len(resource_docs)} 份（AI自主筛选）| 上限 {total_steps} 步 / {time_budget_min} 分钟",
                0,
                total_steps,
            )

            is_ziniao = launch_mode == "ziniao"
            is_vps = launch_mode == "vps"
            if is_ziniao:
                kw_hint = f"目标账号/服务器关键词为「{ziniao_kw}」，**严禁启动或操作其他账号/服务器**！" if ziniao_kw else ""
                browser_note = (
                    f"【紫鸟模式】当前店铺运行在紫鸟防关联浏览器内。{kw_hint}"
                    "如果该店铺窗口已打开请直接使用；未打开请在紫鸟客户端中找到对应账号启动。"
                    "切勿使用 open_url / open_incognito 打开本机普通 Chrome（IP/指纹会失真）！"
                )
            elif is_vps:
                vt_hint = f"（工具：{vps_tool}，目标窗口/设备：{vps_target or '请识别远程桌面窗口'}）"
                browser_note = (
                    f"【VPS 远程模式】当前店铺运行在远程桌面/云电脑内{vt_hint}。"
                    "如果远程窗口已连接请直接在远端画面里操作；"
                    "**严禁在本机使用 open_url / open_incognito 打开本地浏览器！**"
                )
            elif prefer_incognito:
                browser_note = "【本地无痕浏览器模式】如果目标后台窗口已打开请直接使用；未打开则使用无痕浏览器启动（open_incognito；调用 open_url 也会自动以无痕窗口启动）。"
            else:
                browser_note = "【本地常规浏览器模式】如果目标后台窗口已打开请直接使用；未打开则使用 action='open_url' 启动常规浏览器打开后台地址。"

            # ── Phase A.5: Smart attach-if-open, else launch per target mode ──
            if is_ziniao:
                focused_title = _focus_target_window(platform, ziniao_kw) if ziniao_kw else _focus_target_window(platform, "紫鸟")
                if focused_title:
                    emit(f"已切到紫鸟窗口：{focused_title[:28]}", 0, total_steps)
                    observations.append(f"[环境切窗:紫鸟] 已置顶「{focused_title}」")
                else:
                    fallback_z = _focus_target_window(platform, "紫鸟") or _focus_target_window(platform, "superbrowser")
                    if fallback_z:
                        emit(f"已切到紫鸟客户端：{fallback_z[:28]}", 0, total_steps)
                        observations.append(f"[环境切窗:紫鸟] 未直接看到目标店铺窗，已置顶紫鸟客户端「{fallback_z}」")
            elif is_vps:
                vps_aliases = [vps_target] if vps_target else []
                vps_aliases.extend({"sunlogin": ["向日葵", "sunlogin"], "todesk": ["todesk"], "mstsc": ["远程桌面", "remote desktop"]}.get(vps_tool.lower(), []))
                focused_title = None
                for alias in vps_aliases:
                    if alias:
                        focused_title = _focus_target_window(platform, alias)
                        if focused_title:
                            break
                if focused_title:
                    emit(f"已切到 VPS 窗口：{focused_title[:28]}", 0, total_steps)
                    observations.append(f"[环境切窗:VPS] 已置顶远程窗口「{focused_title}」")
                else:
                    launched = _launch_vps_target(vps_tool, vps_target, local_rdp_path)
                    if launched:
                        emit(launched, 0, total_steps)
                        observations.append(f"[环境启动:VPS] {launched}")
                        _wait_for_screen_settle(min_wait=1.0, max_wait=4.0, stop_check=should_stop)
            else:
                focused_title = _focus_target_window(platform)
                if focused_title:
                    emit(f"已切到目标窗口：{focused_title[:28]}", 0, total_steps)
                    observations.append(f"[环境切窗:浏览器] 已置顶「{focused_title}」")
                elif login_url:
                    if prefer_incognito:
                        emit(f"启动无痕浏览器直达：{login_url[:36]}", 0, total_steps)
                        _open_incognito_url(login_url)
                    else:
                        emit(f"启动浏览器直达：{login_url[:36]}", 0, total_steps)
                        _open_url_normal(login_url)
                    observations.append(f"[环境启动:浏览器] 未发现已开窗口，已直接打开 {login_url}（无痕={prefer_incognito}）")
                    _wait_for_screen_settle(min_wait=1.2, max_wait=4.8, stop_check=should_stop)

            # ── Phase B: Autonomous Hand-Eye Decision Loop (auto-detects store_name + can query ANY doc!) ──
            hand_eye_system = (
                f"你是公司跨境电商资深操盘手兼【自主视觉巡检大脑】（当前平台：{platform}）。\n"
                f"核心原则：由你自己思考并决定下一步去点哪个模块、查哪张资料表、要不要去帮助中心查规则、要不要看前台竞品，绝不机械走固定SOP！\n"
                f"如果当前截屏不是目标卖家后台（例如看到的是我们自己的「NAS 老板中控台」网页、聊天软件、桌面或其他无关标签页），严禁把它当成卖家后台读取里面的任务！请先点击浏览器顶部对应的【{platform} 卖家后台】标签页，或返回 action='focus_window' 并指定 window_keyword（如 SHEIN / 紫鸟 / Chrome）切到正确窗口。\n"
                f"重要：无需提前配置店铺名——请从当前卖家后台截图的左上角/右上角/店铺信息处【自动识别真实店铺名称】填入 store_name。\n"
                f"安全铁律：绝对只读！严禁点击或输入任何保存、发布、提交、上传、删除、下架、改价、改库存区域。\n"
                f"弹窗与加载策略：遇到通知弹窗、广告或新手引导遮罩时，优先直接点击「×」「跳过」「知道了」「下一步」或按 hotkey='esc' 关闭；遇到列表转圈/加载中时，优先观察或先查已加载区，**严禁拿 hotkey='f5' 连续刷新**（刷新会打断慢接口并让弹窗重复弹出，白白浪费步数）。\n"
                f"{browser_note}\n\n"
                f"{principles}\n"
                + (f"{rule_line}\n" if rule_line else "")
                + (f"{login_url_line}\n" if login_url_line else "")
                + f"\n【店铺连续记忆（L1身份 / L2昨日快照 / L3进行中运营议题推演本）】\n{memory_block}\n"
                + f"\n【近期已接单/声称已完成任务（巡检顺手核验后台真实状态是否落地）】\n{exec_audit_block}\n"
                + "连续巡检原则：先扫首页与 L2 快照做增量对比（只查新增异常，老数据没变化直接跳过），再追踪 L3 活跃议题的今日数据切片并顺手核验上方已接单/已完成任务是否真实生效，把主要步数留给 L3 交接班指定的深度模块！\n"
                + f"\n【团队共享经验库（{platform} + 通用，请带着这些经验决定去查什么）】\n{exp_block}\n\n"
                f"【NAS 资料库目录（所有成本表/三方仓表/规则文档，你可以随时用 action='query_doc' 自主筛选任意工作表/SKU/库龄条件）】\n{catalog_text}\n\n"
                f"【领星海外仓异常靶点】\n{lx_brief}\n\n"
                "每次收到一张桌面截图，请自主思考并只输出严格 JSON（注意：x、y 统一使用 0-1000 归一化比例坐标，左上角为 0,0，屏幕正中心为 500,500，右下角为 1000,1000！）：\n"
                "{\n"
                '  "store_name": "从截图识别到的真实店铺名称/ID（如看不到则留空）",\n'
                '  "current_goal": "你当前正在推进的阶段性目标（例如：排查履约超时单 → 核查高曝光低转化款 → 查结算运费补贴），每步更新",\n'
                '  "page_name": "当前页面名称",\n'
                '  "findings": "本页提取到的关键经营数据、异常指标或规则（纯展开菜单/加载中/关弹窗等无新数据时请留空字符串，不要写废话）",\n'
                '  "ledger_entries": ["可选：将本页新查实的SKU/模块指标写成1行无损紧凑卡片，如 SPKABS2021B|曝光2861|CTR5.49%|CVR0.64%|现价$13.99（可一次批量写本屏多个SKU，永久保留防重看）"],\n'
                '  "action": "click | search_input | scroll | hotkey | open_url | focus_window | query_doc | read_latest_download | calc_margin | open_incognito | wait_human | done",\n'
                '  "hotkey": "hotkey时使用，仅限安全导航键：esc | alt+left(后退) | alt+right(前进) | ctrl+tab | ctrl+shift+tab | alt+tab | ctrl+t | pgdn | pgup | f5",\n'
                '  "window_keyword": "focus_window时要切到前台的窗口关键词（必须从下方可见窗口列表里选真实存在的标题片段，如 SHEIN / Chrome / 紫鸟）",\n'
                '  "x": 整数(0-1000归一化坐标),\n'
                '  "y": 整数(0-1000归一化坐标),\n'
                '  "text": "search_input时要输入的只读搜索词（仅限帮助中心/前台搜索/后台SKU筛选框）",\n'
                '  "scroll_delta": -500,\n'
                '  "doc_query": {"doc_id": 可选整数, "sheet": "可选工作表名", "keyword": "SKU或关键词(逗号分隔)", "column": "可选筛选列名", "min_val": 可选数字, "max_val": 可选数字, "sort_by": "可选排序列", "desc": true, "limit": 25},\n'
                '  "margin_calc": {"retail_price": 数字, "landed_cost": 数字, "last_mile_shipping": 数字},\n'
                '  "url": "open_url(打开浏览器/卖家后台或搜索引擎URL) 或 open_incognito(无痕打开前台竞品/帮助文档URL) 时要打开的URL",\n'
                '  "target_label": "要点击的菜单/按钮文字",\n'
                '  "reason": "你为什么决定下一步这样做（体现操盘手思考链路）"\n'
                "}\n"
                "遇到登录页、密码、验证码或二次验证才返回 action='wait_human'；如果当前窗口或紫鸟账号列表里没找到目标卖家后台，请像真人一样自主解决：先用 action='hotkey'（如 ctrl+tab/alt+tab 看现有标签/窗口），没有就用 action='open_url' 打开浏览器；不知道后台地址或某个网页/搜索引擎打不开时，自己换当前网络可访问的搜索引擎或入口找到官方商家后台并点进去。只有真正卡在登录/密码/验证码才弹窗喊人。支持点后台「导出」后立刻用 action='read_latest_download' 本地读取刚下载的 Excel/CSV（不占视觉步数）；不能导出的流量指标请在列表页按异常排序一屏屏批量抄进 ledger_entries。需要精确算净利/补贴返回 action='calc_margin'；查完计划模块（订单履约、商品流量诊断、营销/活动、财务结算、前台竞品）后主动返回 action='done'。"
            )

            demo_mode_hit = False
            stopped_by_user = False
            prev_frame_hash = ""
            same_frame_streak = 0
            last_click_xy = None
            same_click_streak = 0
            visited_pages: List[str] = []
            audit_ledger: List[str] = []
            no_progress_streak = 0
            last_page_seen = ""
            current_goal = "先确认已在目标卖家后台并识别真实店铺名，再按异常线索逐一深挖关键模块（履约/流量诊断/价格与营销/结算）"
            step = 0
            tool_streak = 0
            reuse_last_capture = False
            img_b64 = ""
            scale = 1.0
            sw = sh = cw = ch = 0

            while step < total_steps or reuse_last_capture:
                if should_stop():
                    stopped_by_user = True
                    emit("已收到急停指令，正在停止并保存已采集数据...", step, total_steps)
                    break
                if time.time() >= deadline_ts:
                    observations.append(f"[时间上限] 已达 {time_budget_min} 分钟上限，停止翻页并汇总诊断")
                    emit(f"已达 {time_budget_min} 分钟上限，转入大脑汇总诊断...", step, total_steps)
                    break

                if not reuse_last_capture:
                    step += 1
                    tool_streak = 0
                    emit(f"截屏分析中（第 {step}/{total_steps} 步）...", step, total_steps)
                    if before_capture:
                        try:
                            before_capture()
                            time.sleep(0.06)
                        except Exception:
                            pass
                    try:
                        img_b64, scale, (sw, sh), (cw, ch) = capture_compressed_jpeg_b64()
                    finally:
                        if after_capture:
                            try:
                                after_capture()
                            except Exception:
                                pass

                    frame_hash = hashlib.md5(img_b64[:4000].encode("ascii", errors="ignore")).hexdigest()
                    if frame_hash == prev_frame_hash:
                        same_frame_streak += 1
                    else:
                        same_frame_streak = 0
                        prev_frame_hash = frame_hash
                else:
                    reuse_last_capture = False

                loop_hint = ""
                if same_frame_streak >= 2 or same_click_streak >= 2:
                    loop_hint = "\n⚠️【系统提醒】检测到连续多帧画面无变化或重复点击同一位置，可能被弹窗遮挡或无效点击，请改换菜单、滚动或先 done。"
                    if same_frame_streak >= 2:
                        try:
                            physical_agent.physical_hotkey(["esc"])
                            time.sleep(0.5)
                        except Exception:
                            pass

                visited_line = " → ".join(visited_pages[-20:]) if visited_pages else "（尚未访问任何页面）"
                ledger_text = "\n".join(f"- {x}" for x in audit_ledger[-50:]) if audit_ledger else "（尚无已记录账本项）"
                open_win_titles = [w["title"][:40] for w in _list_visible_windows()[:8]]
                step_prompt = (
                    f"第 {step}/{total_steps} 步巡检截屏（请用 0-1000 归一化比例坐标输出 x,y，正中心为 500,500）。"
                    f"{loop_hint}\n"
                    f"当前阶段性目标：{current_goal}\n"
                    f"当前桌面可见窗口：{', '.join(open_win_titles) or '未知'}\n"
                    f"已访问页面轨迹（避免重复回头）：{visited_line}\n"
                    f"【无损结构化已查账本（已记录的SKU/模块请勿重复查看）】\n{ledger_text}\n"
                    f"最近有效笔记：\n" + ("\n".join(observations[-8:]) if observations else "（刚开始巡检）")
                )
                # Use the user's selected main model (e.g. gpt-6.1-terra) for BOTH accuracy and speed on vision clicks
                # (live A/B proved gpt-6.1-terra avg 9.5s/step & accurate clicks vs haiku 14.1s/step & missed breadcrumbs).
                r = client.post(
                    f"{base}/api/llm/chat",
                    headers=headers,
                    json={
                        "operator": operator,
                        "platform": platform,
                        "model_db_id": chat_model_id,
                        "model_type": "chat" if chat_model_id else "vision_fast",
                        "messages": [{"role": "user", "content": step_prompt}],
                        "image_b64": img_b64,
                        "custom_system_prompt": hand_eye_system,
                        "distill_feedback": False,
                    },
                )
                if r.status_code == 403:
                    scan_status = "failed"
                    final_summary = "终端接入码校验失败"
                    _finish_scan(client)
                    return {"ok": False, "auth_error": True, "reply": "终端接入码不正确或未填写，请向老板获取。"}

                res = r.json()
                if res.get("demo_mode"):
                    demo_mode_hit = True
                    steps_log.append({
                        "n": step, "page": "自检", "action": "demo_mode",
                        "target": "", "reason": "NAS 尚未填入大模型 API Key",
                        "findings": f"经验 {exp_cnt} 条 / 价格单 {'已加载' if ps_info.get('loaded') else '未上传'}",
                        "ts": datetime.now().strftime("%H:%M:%S"),
                    })
                    break
                if not res.get("ok"):
                    scan_status = "failed"
                    final_summary = f"第 {step} 步模型调用失败：{res.get('reply')}"
                    _finish_scan(client)
                    return {"ok": False, "reply": final_summary, "scan_id": scan_id}

                parsed = _extract_json_block(res.get("reply", ""))
                if not parsed:
                    observations.append(f"[Step {step}] {res.get('reply', '')[:400]}")
                    steps_log.append({
                        "n": step, "page": f"Step {step}", "action": "parse_end",
                        "target": "", "reason": "模型未返回 JSON，结束采集转入总结",
                        "findings": res.get("reply", "")[:240],
                        "ts": datetime.now().strftime("%H:%M:%S"),
                    })
                    break

                page_name = parsed.get("page_name") or f"Step {step}"
                findings = parsed.get("findings") or ""
                action = (parsed.get("action") or "done").lower()
                reason = parsed.get("reason") or ""
                target_label = parsed.get("target_label") or ""
                seen_store = (parsed.get("store_name") or "").strip()
                if seen_store and (not detected_store or detected_store == "待自动识别"):
                    detected_store = seen_store
                    emit(f"已自动识别店铺：{detected_store}", step, total_steps)
                next_goal = (parsed.get("current_goal") or "").strip()
                if next_goal:
                    current_goal = next_goal[:140]

                # Append lossless structured ledger entries (never dropped, prevents re-checking SKUs)
                new_ledger_cnt = 0
                raw_ledger = parsed.get("ledger_entries") or []
                if isinstance(raw_ledger, list):
                    for le in raw_ledger:
                        s_le = str(le).strip()[:220]
                        if s_le and s_le not in audit_ledger:
                            audit_ledger.append(s_le)
                            new_ledger_cnt += 1

                # Filter pure navigation/menu-expand noise so observations stay crisp & token-lean
                _nav_only_labels = {"订单", "商品", "财务", "数据", "营销", "合规", "首页", "知道了", "关闭", "下一步"}
                is_pure_nav = (
                    not new_ledger_cnt
                    and (not findings.strip() or (target_label.strip() in _nav_only_labels and not any(ch.isdigit() for ch in findings)))
                )
                if findings and not is_pure_nav:
                    observations.append(f"[{page_name}] {findings}")
                if page_name and (not visited_pages or visited_pages[-1] != page_name) and page_name not in visited_pages:
                    visited_pages.append(page_name)

                # No-progress circuit breaker: 6 consecutive steps with same page, no new ledger, no tool read -> auto-finish
                if page_name == last_page_seen and new_ledger_cnt == 0 and action not in ("query_doc", "read_latest_download", "calc_margin", "wait_human", "done"):
                    no_progress_streak += 1
                else:
                    no_progress_streak = 0
                last_page_seen = page_name
                if no_progress_streak >= 6:
                    observations.append(f"[无进展熔断] 连续 {no_progress_streak} 步停留在「{page_name}」且无新账本记录，自动收工转入大脑诊断")
                    emit("连续多步无新进展，自动收工汇总...", step, total_steps)
                    break

                log_entry = {
                    "n": step, "page": page_name, "action": action,
                    "target": target_label or (parsed.get("url") or parsed.get("text") or ""),
                    "goal": current_goal[:140],
                    "reason": reason,
                    "findings": findings[:500],
                    "raw_reply": (res.get("reply") or "")[:1200],
                    "ts": datetime.now().strftime("%H:%M:%S"),
                }

                # Upload keyframe thumbnail for Boss Console scan replay (every action frame, capped at 15)
                if scan_id and len(steps_log) < 15 and action in ("click", "search_input", "done", "wait_human", "open_incognito"):
                    try:
                        fr = client.post(
                            f"{base}/api/scans/{scan_id}/frame",
                            headers=headers,
                            json={"step": step, "image_b64": img_b64},
                            timeout=8.0,
                        )
                        if fr.status_code == 200 and fr.json().get("url"):
                            log_entry["thumb_url"] = fr.json()["url"]
                    except Exception:
                        pass

                if action == "done":
                    steps_log.append(log_entry)
                    emit(f"信息采集完成（共 {step} 步），正在提交大脑做总经理级全局诊断...", step, total_steps)
                    break

                elif action == "wait_human":
                    steps_log.append(log_entry)
                    emit(f"需要运营配合：{reason}", step, total_steps)
                    h_res = physical_agent.wait_human_confirm(f"【{platform} 巡检需要配合】{reason or '请完成登录或验证码后点击下方按钮继续'}")
                    if h_res != "USER_CONFIRMED":
                        stopped_by_user = True
                        emit("运营选择暂缓，已停止巡检并保存进度", step, total_steps)
                        break
                    time.sleep(0.8)

                elif action == "click":
                    if _is_forbidden_write(reason, target_label):
                        log_entry["action"] = "blocked_write"
                        steps_log.append(log_entry)
                        observations.append(f"[安全拦截] 已拒绝只读红线外点击：{target_label} ({reason})")
                        emit(f"🛡️ 已拦截非只读操作：{target_label}", step, total_steps)
                        continue
                    rx = int(round(float(parsed.get("x", 0)) / 1000.0 * sw))
                    ry = int(round(float(parsed.get("y", 0)) / 1000.0 * sh))
                    if 0 < rx < sw and 0 < ry < sh:
                        if last_click_xy and abs(last_click_xy[0] - rx) < 18 and abs(last_click_xy[1] - ry) < 18:
                            same_click_streak += 1
                        else:
                            same_click_streak = 0
                            last_click_xy = (rx, ry)
                        if should_stop():
                            stopped_by_user = True
                            break
                        physical_agent.check_failsafe()
                        steps_log.append(log_entry)
                        emit(f"点击：{target_label or page_name}", step, total_steps)
                        physical_agent.physical_click(rx, ry)
                        _wait_for_screen_settle(min_wait=0.35, max_wait=3.2, stop_check=should_stop)
                    else:
                        log_entry["action"] = "skip_oob"
                        steps_log.append(log_entry)

                elif action == "search_input":
                    search_txt = (parsed.get("text") or "").strip()
                    if not search_txt or not _is_safe_search_input(reason, target_label):
                        log_entry["action"] = "blocked_write"
                        steps_log.append(log_entry)
                        observations.append(f"[安全拦截] 已拒绝非搜索框输入：{target_label} -> {search_txt}")
                        emit(f"🛡️ 已拦截非搜索框输入：{target_label}", step, total_steps)
                        continue
                    rx = int(round(float(parsed.get("x", 0)) / 1000.0 * sw))
                    ry = int(round(float(parsed.get("y", 0)) / 1000.0 * sh))
                    if 0 < rx < sw and 0 < ry < sh:
                        if should_stop():
                            stopped_by_user = True
                            break
                        physical_agent.check_failsafe()
                        steps_log.append(log_entry)
                        emit(f"只读搜索：{search_txt[:24]}", step, total_steps)
                        physical_agent.physical_click(rx, ry)
                        time.sleep(0.2)
                        physical_agent.physical_hotkey(["ctrl", "a"])
                        time.sleep(0.1)
                        physical_agent.physical_paste(search_txt, press_enter=True)
                        _wait_for_screen_settle(min_wait=0.45, max_wait=3.5, stop_check=should_stop)

                elif action == "calc_margin":
                    mc = parsed.get("margin_calc") or {}
                    steps_log.append(log_entry)
                    try:
                        mr = client.post(
                            f"{base}/api/inspection/margin",
                            headers=headers,
                            json={
                                "platform": platform,
                                "retail_price": float(mc.get("retail_price", 0)),
                                "landed_cost": float(mc.get("landed_cost", 0)),
                                "last_mile_shipping": float(mc.get("last_mile_shipping", 0)),
                            },
                            timeout=10.0,
                        ).json()
                        observations.append(f"[确定性利润核算] {json.dumps(mr, ensure_ascii=False)}")
                        emit(f"利润核算：售价{mr.get('retail_price')} → 净利{mr.get('net_profit')} ({mr.get('margin_pct')}%)", step, total_steps)
                    except Exception as me:
                        observations.append(f"[利润核算异常] {me}")
                    # Tool action doesn't change the screen — reuse cached frame without burning a visual step!
                    tool_streak += 1
                    if tool_streak <= 4:
                        reuse_last_capture = True

                elif action == "scroll":
                    if should_stop():
                        stopped_by_user = True
                        break
                    physical_agent.check_failsafe()
                    delta = int(parsed.get("scroll_delta") or -500)
                    steps_log.append(log_entry)
                    emit(f"浏览页面：{page_name}", step, total_steps)
                    physical_agent.physical_scroll("down" if delta < 0 else "up", notches=max(1, abs(delta) // 100))
                    _wait_for_screen_settle(min_wait=0.25, max_wait=1.8, stop_check=should_stop)

                elif action == "hotkey":
                    hk_raw = (parsed.get("hotkey") or parsed.get("text") or "").strip().lower().replace(" ", "")
                    if hk_raw in SAFE_HOTKEYS:
                        if should_stop():
                            stopped_by_user = True
                            break
                        physical_agent.check_failsafe()
                        keys = [k.strip() for k in hk_raw.split("+") if k.strip()]
                        steps_log.append(log_entry)
                        emit(f"快捷键：{hk_raw}", step, total_steps)
                        physical_agent.physical_hotkey(keys)
                        _wait_for_screen_settle(min_wait=0.35, max_wait=2.2, stop_check=should_stop)
                    else:
                        log_entry["action"] = "blocked_hotkey"
                        steps_log.append(log_entry)
                        observations.append(f"[安全拦截] 非导航快捷键已跳过：{hk_raw}")

                elif action == "open_url":
                    if is_ziniao or is_vps:
                        steps_log.append(log_entry)
                        observations.append(f"[环境隔离] 当前为 {'紫鸟' if is_ziniao else 'VPS'} 模式，已拦截本机浏览器打开，请在目标环境内操作。")
                        emit(f"已拦截本机浏览器（当前为 {'紫鸟' if is_ziniao else 'VPS'} 模式）", step, total_steps)
                        continue
                    url = (parsed.get("url") or "").strip()
                    if url:
                        steps_log.append(log_entry)
                        if prefer_incognito and not is_ziniao:
                            emit(f"打开无痕浏览器：{url[:45]}", step, total_steps)
                            _open_incognito_url(url)
                        else:
                            emit(f"打开浏览器：{url[:45]}", step, total_steps)
                            _open_url_normal(url)
                        _wait_for_screen_settle(min_wait=1.0, max_wait=4.8, stop_check=should_stop)

                elif action == "focus_window":
                    kw = (parsed.get("window_keyword") or parsed.get("target_label") or platform).strip()
                    steps_log.append(log_entry)
                    hit_title = _focus_target_window(platform, kw)
                    if hit_title:
                        observations.append(f"[智能切窗] 已切换到「{hit_title}」")
                        emit(f"切换窗口：{hit_title[:28]}", step, total_steps)
                    else:
                        observations.append(f"[智能切窗] 未找到匹配「{kw}」的窗口，请检查是否已打开浏览器或改用 wait_human")
                        emit(f"未找到窗口：{kw}", step, total_steps)

                elif action == "open_incognito":
                    if is_ziniao or is_vps:
                        steps_log.append(log_entry)
                        observations.append(f"[环境提示] {'紫鸟' if is_ziniao else 'VPS'} 模式已跳过本机普通 Chrome 无痕窗口，请在当前目标环境内查看。")
                        emit(f"{'紫鸟' if is_ziniao else 'VPS'} 模式跳过本机 Chrome 无痕", step, total_steps)
                        continue
                    url = (parsed.get("url") or "").strip()
                    if url:
                        steps_log.append(log_entry)
                        emit(f"开启无痕浏览器查验：{url[:45]}", step, total_steps)
                        _open_incognito_url(url)
                        _wait_for_screen_settle(min_wait=1.2, max_wait=5.0, stop_check=should_stop)

                elif action == "read_latest_download":
                    steps_log.append(log_entry)
                    emit("解析最新下载的导出报表...", step, total_steps)
                    dl_summary = _read_latest_download(started_ts, max_rows=40)
                    observations.append(f"[本地导出报表解析]\n{dl_summary}")
                    audit_ledger.append(f"导出报表: {dl_summary.splitlines()[0][:140]}")
                    tool_streak += 1
                    if tool_streak <= 4:
                        reuse_last_capture = True

                elif action == "query_doc":
                    dq = parsed.get("doc_query") or {}
                    dq["platform"] = platform
                    steps_log.append(log_entry)
                    emit(f"检索资料库：{dq.get('keyword') or dq.get('sheet') or dq.get('column') or '全表'}", step, total_steps)
                    try:
                        qr = client.post(f"{base}/api/docs/query", headers=headers, json=dq, timeout=15.0).json()
                        hits = qr.get("results") or []
                        if hits:
                            queried_docs_results.extend(hits)
                            snippet = json.dumps(hits, ensure_ascii=False)[:1800]
                            observations.append(f"[资料库查询:{dq.get('keyword') or dq.get('sheet') or ''}] {snippet}")
                        else:
                            observations.append(f"[资料库查询] 未命中条件 {dq}")
                    except Exception as qe:
                        observations.append(f"[资料库查询异常] {qe}")
                    # Tool action doesn't change the screen — reuse cached frame without burning a visual step!
                    tool_streak += 1
                    if tool_streak <= 4:
                        reuse_last_capture = True

            if stopped_by_user:
                scan_status = "stopped"
                final_summary = f"运营手动中止（已采集 {len(steps_log)} 步）。"
                _finish_scan(client)
                return {
                    "ok": True,
                    "stopped": True,
                    "scan_id": scan_id,
                    "reply": f"⏹ 巡检已中止（共执行 {len(steps_log)} 步），过程记录已存档至老板端「巡检日报」。",
                }

            if demo_mode_hit:
                scan_status = "completed"
                final_summary = (
                    f"演示模式上下文自检完成：经验 {exp_cnt} 条 | 资料库 {len(resource_docs)} 份（已建全工作表动态检索目录）| "
                    f"上限 {total_steps} 步 / {time_budget_min} 分钟 | "
                    f"价格单 {'已加载 ' + str(ps_info.get('filename')) + ' (' + str(ps_info.get('sku_count', 0)) + ' 行/' + str(len(ps_info.get('sheets') or [])) + '表)' if ps_info.get('loaded') else '未上传'} | "
                    f"领星 3PL {lx_info.get('total_skus', 0)} SKU（尚未在 NAS 填入 API Key）。"
                )
                _finish_scan(client)
                return {
                    "ok": True,
                    "demo_mode": True,
                    "scan_id": scan_id,
                    "reply": (
                        f"✅ 已完成 {platform} 巡检上下文自检（当前为演示模式，尚未在 NAS 填入大模型 API Key）：\n"
                        f"• 共享经验库：已加载 {exp_cnt} 条 {platform}/通用 规则\n"
                        f"• 资料库目录：{len(resource_docs)} 份文件（支持多工作表 AI 自主筛选查询）\n"
                        f"• 月度价格单：{'已加载 ' + str(ps_info.get('filename')) + ' (共 ' + str(ps_info.get('sku_count', 0)) + ' 行 / ' + str(len(ps_info.get('sheets') or [])) + ' 个工作表)' if ps_info.get('loaded') else '尚未上传'}\n"
                        f"• 巡检上限：{total_steps} 步 / {time_budget_min} 分钟 ｜ 店铺名将在真机巡检时自动从后台识别\n"
                        f"• 巡检存档：已写入老板端「巡检日报」#{scan_id or '-'}\n\n"
                        f"👉 老板在 NAS 中控台 →「模型网关与充值」填入 API Key 后，点「▶ 巡检」即刻启动！"
                    ),
                }

            # ── Phase C: Pro Brain GM-Level Strategic Synthesis ──
            if should_stop():
                scan_status = "stopped"
                final_summary = "采集后被手动中止。"
                _finish_scan(client)
                return {"ok": True, "stopped": True, "scan_id": scan_id, "reply": "⏹ 巡检已中止，采集笔记已存档。"}

            # Safety net: auto-query any SKU-like codes spotted during browsing across ALL cost/3PL sheets
            auto_sku_hits = _auto_lookup_mentioned_skus(client, base, headers, platform, "\n".join(observations))
            final_store_label = detected_store or "未识别店铺"

            emit(f"正在调用大脑诊断「{final_store_label}」并生成任务...", total_steps, total_steps)
            brain_prompt = (
                f"你现在是公司跨境电商资深操盘手大脑。请基于以下实时采集的【{platform} / {final_store_label}】巡检实况、"
                f"店铺连续记忆（L1/L2/L3 议题推演本）、NAS 资料库查询结果、平台经济规则与团队共享经验库，做【连贯、锋利、可直接落地的操盘决策】，并输出严格 JSON：\n\n"
                f"【店铺历史记忆（请呼应历史切片，不要失忆重想）】\n{memory_block}\n\n"
                f"【本次无损结构化巡检账本（共 {len(audit_ledger)} 项）】\n" + ("\n".join(f"- {x}" for x in audit_ledger) or "（无）") + "\n\n"
                f"【本次页面采集实况】\n" + ("\n".join(observations) or "（无新采集数据）") + "\n\n"
                + (f"{rule_line}\n\n" if rule_line else "")
                + f"【资料库目录（全工作表）】\n{catalog_text}\n\n"
                + f"【动态检索命中的成本/库龄/规则数据】\n{json.dumps({'ai_queried': queried_docs_results[-10:], 'auto_sku_matches': auto_sku_hits, 'lingxing_3pl': lx_info, 'existing_open_tasks': ctx.get('open_tasks', [])[:10], 'recent_executed_tasks': recent_exec[:10]}, ensure_ascii=False)[:15000]}\n\n"
                "【反废话、说人话与执行核验铁律（必须严格遵守）】\n"
                "1. 严禁输出「请人工导出查看 / 请核实后再决定 / 补齐流量漏斗」这类甩锅式空话任务！\n"
                "2. 【说人话与结论先行铁律】不死卡字数和句数，有价值的信息必须说透，但要像一线资深运营当面给同事派活——先说结论和动作，再附关键数字依据；彻底禁止官话、翻译腔、法务免责声明和代数公式推导（不要写「若…且…仅当…否则…」「尚不能据此归因」「在满足以下前提时」这类绕口套话）：\n"
                "   - executive_summary：直白说清今天核心变化、最值得处理的重点和为什么（不限句数，只讲干货）；\n"
                "   - title：直白点明「对哪个 SKU/模块 + 干什么」；\n"
                "   - mechanism：按 `1. / 2. / 3.` 分条写清具体动作与数字，让人一眼看懂先干啥、后干啥（不要揉成一整坨长段）；\n"
                "   - rule_redline：直白写清不能踩的坑和触发回滚的底线；\n"
                "   - acceptance：直白写清怎么算达标、不达标怎么撤。\n"
                "3. 对已有在库成本和库存的重点/高库龄 SKU，直接算出保本线，给具体定价/活动/换图/广告动作与回滚基线。\n"
                "4. 呼应 L3 进行中的议题（调价/换图/改文案/调广告通用）：不写死固定观察天数，每天评估今日切片趋势——提前达标就推进放量，明显恶化就按基线回滚并切下一轮方案，样本不足则追加今日切片继续观察；只有当议题目标达成并稳定、商品已清仓/永久下架、或策略正式放弃结案时，才将 status 标为 closed 终止该思维链。\n"
                "5. 三档执行落地核验（对照 recent_executed_tasks 与后台实况）：\n"
                "   - 🟡 有理偏差（如原定$9→$8，实改$8.5且运营备注说明了合理原因）：采纳运营判断，直接把实际值与理由合并写进 L3 议题切片，后续按新约束推演，不重复催改原值；\n"
                "   - 🟠 无说明偏差（原定$8，实改$8.5但运营未留理由）：如实记录并派一条轻核询确认是否刻意留余量，不武断指责；\n"
                "   - 🔴 接单超期或声称已完成但后台仍为原值未动：直接高亮预警上报并要求立即落地。\n\n"
                "严格输出 JSON 格式（不要输出多余解释）：\n"
                "{\n"
                '  "store_name": "如从实况识别出更准确的店铺名则填入，否则留空",\n'
                '  "executive_summary": "大白话核心诊断：今天关键变化 + 最该处理的重点与原因（不限句数，禁止官话套话）",\n'
                '  "today_tasks": [\n'
                "    {\n"
                '      "priority": "P0|P1|P2",\n'
                '      "title": "直白动作标题（不要与已有未完成任务重复）",\n'
                '      "mechanism": "1. 具体动作与数字\\n2. 具体动作与数字\\n3. ...（结论先行，分条清晰，禁止官话长段和公式推导）",\n'
                '      "rule_redline": "大白话红线与回滚底线",\n'
                '      "exec_window": "简短执行窗口",\n'
                '      "backend_path": "简短后台路径",\n'
                '      "acceptance": "大白话验收与止损线",\n'
                '      "image_prompt": "如需更换高点击主图，写英文生图Prompt，否则留空字符串",\n'
                '      "csv_deliverable": null 或 {"filename": "改价批量表.csv", "headers": ["SKU","现价","建议价"], "rows": [["SKU1","35","29.99"]]}\n'
                "    }\n"
                "  ],\n"
                '  "future_reminders": [\n'
                "    {\n"
                '      "title": "未来某天才能报的活动/复盘提醒（切勿混入今日任务）",\n'
                '      "detail": "到期执行细节",\n'
                '      "remind_at": "YYYY-MM-DD HH:MM"\n'
                "    }\n"
                "  ],\n"
                '  "updated_memory": {\n'
                '    "identity": {"backend_id": "如 STORE-US-01", "store_name": "店铺名", "mapping_note": "已确认的映射口径"},\n'
                '    "last_snapshot": {"date": "YYYY-MM-DD", "pending_orders": 0, "delisted": 0, "rejected": 0, "key_notes": "今日关键基线数字"},\n'
                '    "next_focus": "给下一次巡检的1-2句交接班重点（明确下次优先深挖哪个未看透的模块或追踪哪个议题）",\n'
                '    "active_cases": [\n'
                "      {\n"
                '        "subject": "SKU或广告组/议题名",\n'
                '        "hypothesis": "当前根因假设",\n'
                '        "baseline": "改动前基线（原价/原图/原竞价，用于回滚）",\n'
                '        "slices": ["YYYY-MM-DD: 动作或今日观察切片（最多保留最近5条切片）"],\n'
                '        "max_window_until": "YYYY-MM-DD",\n'
                '        "status": "tracking | validated | rollback_next | closed",\n'
                '        "if_pass": "提前或到期达标后的下一步",\n'
                '        "if_fail": "恶化或到期未达标时的回滚与下一轮替代假设"\n'
                "      }\n"
                "    ]\n"
                "  }\n"
                "}"
            )
            br = client.post(
                f"{base}/api/llm/chat",
                headers=headers,
                json={
                    "operator": operator,
                    "platform": platform,
                    "model_db_id": chat_model_id,
                    "model_type": "chat",
                    "messages": [{"role": "user", "content": brain_prompt}],
                    "distill_feedback": False,
                },
            )
            bres = br.json()
            plan = _extract_json_block(bres.get("reply", "")) or {}
            if (plan.get("store_name") or "").strip():
                detected_store = plan["store_name"].strip()
            today_tasks = plan.get("today_tasks") or []
            future_reminders = plan.get("future_reminders") or []
            summary = plan.get("executive_summary") or bres.get("reply", "巡检完成。")

            # ── Optional Last-Mile Deliverables: Nano Banana Main Images + Ready-to-Upload CSVs ──
            img_count = 0
            csv_count = 0
            for t in today_tasks:
                if should_stop():
                    break
                ip = (t.get("image_prompt") or "").strip()
                if ip and img_count < 2:  # cap at 2 auto-images per scan to control cost
                    emit(f"正在生成成品主图：{t.get('title', '')[:20]}...", total_steps, total_steps)
                    ir = client.post(
                        f"{base}/api/llm/image",
                        headers=headers,
                        json={"operator": operator, "prompt": ip},
                    ).json()
                    if ir.get("ok") and (ir.get("url") or ir.get("file_path")):
                        t.setdefault("attachments", []).append(ir.get("url") or ir.get("file_path"))
                        img_count += 1
                cd = t.get("csv_deliverable")
                if isinstance(cd, dict) and cd.get("rows"):
                    try:
                        cr = client.post(
                            f"{base}/api/deliverables/csv",
                            headers=headers,
                            json={
                                "filename": cd.get("filename") or "upload_draft.csv",
                                "headers": cd.get("headers") or [],
                                "rows": cd.get("rows") or [],
                            },
                            timeout=10.0,
                        ).json()
                        if cr.get("ok") and cr.get("url"):
                            t.setdefault("attachments", []).append(cr["url"])
                            csv_count += 1
                    except Exception:
                        pass

            # ── Persist updated continuous store memory (L1/L2/L3 active + archived cases for Neural CoT view) ──
            updated_mem = plan.get("updated_memory")
            if target_id and isinstance(updated_mem, dict) and updated_mem:
                try:
                    prev_archived = list(store_memory.get("archived_cases") or []) if isinstance(store_memory, dict) else []
                    new_active = []
                    now_str = datetime.now().strftime("%Y-%m-%d")
                    if isinstance(updated_mem.get("active_cases"), list):
                        seen_arch = {str(a.get("subject", "")).strip() for a in prev_archived if isinstance(a, dict)}
                        for c in updated_mem["active_cases"]:
                            if not isinstance(c, dict):
                                continue
                            st_low = str(c.get("status", "tracking")).lower()
                            if st_low in ("closed", "validated", "stopped", "stop_loss"):
                                c_copy = dict(c)
                                c_copy.setdefault("closed_at", now_str)
                                subj = str(c_copy.get("subject", "")).strip()
                                if subj and subj not in seen_arch:
                                    prev_archived.insert(0, c_copy)
                                    seen_arch.add(subj)
                            else:
                                new_active.append(c)
                        updated_mem["active_cases"] = new_active[:10]
                    # Keep archived history (up to 30) solely for Control Plane Neural CoT visualization (never injected into LLM prompt)
                    updated_mem["archived_cases"] = prev_archived[:30]
                    client.post(
                        f"{base}/api/targets/{target_id}/memory",
                        headers=headers,
                        json={"memory": updated_mem},
                        timeout=10.0,
                    )
                except Exception:
                    pass

            # ── Phase D: Atomic Commit to NAS ──
            commit_res = client.post(
                f"{base}/api/inspection/commit",
                headers=headers,
                json={
                    "operator": operator,
                    "platform": platform,
                    "store_name": detected_store or "未识别店铺",
                    "scan_id": int(scan_id or 0),
                    "tasks": today_tasks,
                    "reminders": future_reminders,
                },
            ).json()

            added_t = commit_res.get("added_tasks", 0)
            added_r = commit_res.get("added_reminders", 0)
            scan_status = "completed"
            final_summary = summary
            _finish_scan(client)

            final_msg = (
                f"🏁 【{platform} · {detected_store or '未识别店铺'} 巡检完成】（报告 #{scan_id or '-'}）\n"
                f"{summary}\n\n"
                f"📌 已同步至 NAS 老板端与左侧任务栏：新增今日任务 {added_t} 条、定时提醒 {added_r} 条"
                + (f"、Nano Banana 成品主图 {img_count} 张" if img_count else "")
                + (f"、可上传 CSV 表 {csv_count} 份" if csv_count else "")
                + "。\n请点击上方 ☑ 逐条验收（接受 / 拒绝）。"
            )
            return {
                "ok": True,
                "scan_id": scan_id,
                "reply": final_msg,
                "added_tasks": added_t,
                "added_reminders": added_r,
            }

    except physical_agent.FailsafeAbort as e:
        scan_status = "stopped"
        final_summary = f"鼠标移至左上角触发急停：{e}"
        try:
            with httpx.Client(timeout=10.0, trust_env=False) as c2:
                _finish_scan(c2)
        except Exception:
            pass
        return {"ok": True, "stopped": True, "scan_id": scan_id, "reply": f"⏹ 急停已触发（{e}），已采集 {len(steps_log)} 步已存档。"}
    except Exception as e:
        scan_status = "failed"
        final_summary = f"巡检异常：{e}"
        try:
            with httpx.Client(timeout=10.0, trust_env=False) as c2:
                _finish_scan(c2)
        except Exception:
            pass
        return {"ok": False, "scan_id": scan_id, "reply": f"巡检过程异常：{e}"}
