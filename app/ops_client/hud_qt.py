"""
StoreCopilot Single-Window True-Alpha Sci-Fi HUD (PyQt6).
- 100% SAME Windows DWM per-pixel alpha compositing as orb_thread.py (WA_TranslucentBackground)!
  ZERO WebView2, ZERO SetWindowRgn, ZERO dual-window backdrop sync, ZERO flicker, ZERO white/black patch!
- Fixed pre-allocated canvas: OS window NEVER resizes during open/close/tab-switch!
- Elastic "甩鼻涕" spring whip animations (QVariantAnimation + OutBack/InBack) launching straight
  out of the clicked ☑ Tasks or 💬 Chat icon and sucking right back in!
- Seamless single-QPainterPath glowing cyan neon rounded panels + breathing edge aura + soft drop shadow
  + integrated anti-aliased glowing pointer tail ("小尾巴").
- Keeps orb_thread.py (LOCKED glowing Orb), inspector_engine.py, physical_agent.py & NAS API 100% intact!
"""

import base64
import ctypes
import faulthandler
import io
import json
import math
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta
from pathlib import Path

_LOCAL_QT = Path(__file__).parent / "_qt"
if _LOCAL_QT.exists() and str(_LOCAL_QT) not in sys.path:
    sys.path.insert(0, str(_LOCAL_QT))

import httpx
from PIL import Image, ImageDraw, ImageFilter
from PyQt6.QtCore import (
    QBuffer,
    QDateTime,
    QEasingCurve,
    QIODevice,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from cot_panel_qt import LiveShortChainWindow, NeuralCotWindow
from inspector_engine import run_quick_scan
from orb_thread import TransparentOrbThread, render_orb_rgba

if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(sys._MEIPASS)
    APP_DIR = Path(sys.executable).parent
else:
    BUNDLE_DIR = Path(__file__).parent
    APP_DIR = Path(__file__).parent

CONFIG_PATH = APP_DIR / "config.json"
CHAT_HISTORY_PATH = APP_DIR / "chat_history.json"
DOWNLOADS_DIR = APP_DIR / "downloads"
_TEMPLATE_PATH = BUNDLE_DIR / "config.template.json"
if not CONFIG_PATH.exists():
    if _TEMPLATE_PATH.exists():
        CONFIG_PATH.write_text(_TEMPLATE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    elif (BUNDLE_DIR / "config.json").exists():
        CONFIG_PATH.write_text((BUNDLE_DIR / "config.json").read_text(encoding="utf-8"), encoding="utf-8")

DEFAULT_PLATFORMS = ["SHEIN", "Temu", "Amazon", "Walmart", "Cdiscount", "eBay", "TikTok", "AliExpress", "Wayfair", "Shopify"]

# Logical geometry (Qt6 handles Windows DPI scaling automatically — razor-sharp at 100/125/150/200%!)
PAD = 22
BAR_W = 900
BAR_H = 58
STRIP_H = 30
GAP_H = 14
DRAWER_W = 700
DRAWER_H_NORMAL = 330
DRAWER_H_TALL = 468
RADIUS = 12
TAIL_HALF_W = 10
TAIL_H = 9

WIN_W = BAR_W + PAD * 2
WIN_H = PAD + DRAWER_H_TALL + GAP_H + STRIP_H + BAR_H + PAD  # fixed! NEVER resizes!
BAR_Y = WIN_H - PAD - BAR_H
STRIP_Y = BAR_Y - STRIP_H


def load_config():
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        cfg = {
            "nas_url": "http://192.168.1.100:8088",
            "access_code": "",
            "operator": "",
            "platform": "SHEIN",
            "configured": False,
        }
    changed = False
    if not cfg.get("device_id"):
        cfg["device_id"] = uuid.uuid4().hex[:12]
        changed = True
    if not cfg.get("hostname"):
        cfg["hostname"] = socket.gethostname()
        changed = True
    if not cfg.get("cached_platforms"):
        cfg["cached_platforms"] = list(DEFAULT_PLATFORMS)
        changed = True
    if "configured" not in cfg:
        cfg["configured"] = bool((cfg.get("operator") or "").strip())
        changed = True
    if not cfg.get("stop_hotkey"):
        cfg["stop_hotkey"] = "Ctrl+Alt+S"
        changed = True
    if not cfg.get("monitor_hotkey"):
        cfg["monitor_hotkey"] = "Ctrl+Alt+M"
        changed = True
    if "exclude_from_capture" not in cfg:
        cfg["exclude_from_capture"] = True
        changed = True
    if "prefer_incognito" not in cfg:
        cfg["prefer_incognito"] = False
        changed = True
    if "cached_targets" not in cfg:
        cfg["cached_targets"] = []
        changed = True
    if "local_rdp_paths" not in cfg:
        cfg["local_rdp_paths"] = {}
        changed = True
    if changed:
        save_config(cfg)
    return cfg


# ── Pure Win32 Global Emergency-Stop Hotkey (zero extra deps, works even when browser has focus) ──
_MOD_ALT, _MOD_CTRL, _MOD_SHIFT, _MOD_WIN, _MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
_VK_SPECIAL = {
    "ESC": 0x1B, "ESCAPE": 0x1B, "PAUSE": 0x13, "SPACE": 0x20,
    "HOME": 0x24, "END": 0x23, "INSERT": 0x2D, "DELETE": 0x2E, "DEL": 0x2E,
}
for _fi in range(1, 13):
    _VK_SPECIAL[f"F{_fi}"] = 0x6F + _fi


def parse_hotkey_spec(spec: str):
    """Parse 'Ctrl+Alt+S' / 'F8' / 'Ctrl+Shift+Q' into (modifiers, vk_code) or None."""
    parts = [p.strip().upper() for p in (spec or "").replace(" ", "").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key_tok = ""
    for p in parts:
        if p in ("CTRL", "CONTROL"):
            mods |= _MOD_CTRL
        elif p == "ALT":
            mods |= _MOD_ALT
        elif p == "SHIFT":
            mods |= _MOD_SHIFT
        elif p in ("WIN", "META", "SUPER"):
            mods |= _MOD_WIN
        else:
            key_tok = p
    if not key_tok:
        return None
    if key_tok in _VK_SPECIAL:
        vk = _VK_SPECIAL[key_tok]
    elif len(key_tok) == 1 and ("A" <= key_tok <= "Z" or "0" <= key_tok <= "9"):
        vk = ord(key_tok)
    else:
        return None
    # Single F-keys / Pause / Esc are fine without modifiers; letters/digits need at least one modifier
    if not mods and len(key_tok) == 1:
        return None
    return (mods | _MOD_NOREPEAT, vk)


class GlobalHotkeyThread:
    """Dual kill-switch Win32 loop:
    1) Custom user hotkey via RegisterHotKey(WM_HOTKEY=0x0312).
    2) Hardcoded universal physical-Esc kill switch via WH_KEYBOARD_LL (ignores LLKHF_INJECTED=0x10
       so AI's own SendInput(Esc) popup-closer NEVER triggers emergency stop, and never conflicts with any app!).
    """

    def __init__(self, on_fire, on_esc=None, on_monitor=None):
        self._on_monitor = on_monitor
        self.monitor_ok = False
        self._on_fire = on_fire
        self._on_esc = on_esc or on_fire
        self._tid = 0
        self._thread = None
        self._spec = ""
        self._registered = False

    def start(self, spec: str, monitor_spec: str = "") -> bool:
        self.stop()
        parsed = parse_hotkey_spec(spec)
        ready = threading.Event()
        ok_box = [False]

        def _loop():
            import ctypes
            from ctypes import wintypes

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("vkCode", wintypes.DWORD),
                    ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t),
                ]

            u32 = ctypes.WinDLL("user32", use_last_error=True)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            u32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.HINSTANCE, wintypes.DWORD]
            u32.SetWindowsHookExW.restype = ctypes.c_void_p
            u32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            u32.CallNextHookEx.restype = ctypes.c_ssize_t
            u32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            u32.UnhookWindowsHookEx.restype = wintypes.BOOL

            self._tid = int(k32.GetCurrentThreadId())
            ok = False
            if parsed:
                mods, vk = parsed
                ok = bool(u32.RegisterHotKey(None, 1, mods, vk))
            ok_box[0] = ok
            self._registered = ok
            monitor = parse_hotkey_spec(monitor_spec)
            self.monitor_ok = bool(self._on_monitor and monitor and monitor[1] != 0x1B
                                   and monitor != parsed and u32.RegisterHotKey(None, 2, *monitor))

            # Universal hardcoded physical-Esc hook (always active, zero hotkey conflicts!)
            HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

            def _ll_kb(nCode, wParam, lParam):
                if nCode == 0 and wParam in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
                    kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    # VK_ESCAPE (0x1B) + physical human key only (ignore LLKHF_INJECTED = 0x10 from AI SendInput!)
                    if kb.vkCode == 0x1B and (kb.flags & 0x10) == 0:
                        try:
                            self._on_esc()
                        except Exception:
                            pass
                return u32.CallNextHookEx(None, nCode, wParam, lParam)

            cb_ref = HOOKPROC(_ll_kb)  # keep reference alive for duration of loop
            hhook = u32.SetWindowsHookExW(13, cb_ref, None, 0)  # WH_KEYBOARD_LL = 13
            ready.set()

            msg = wintypes.MSG()
            try:
                while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == 0x0312 and msg.wParam == 2 and self.monitor_ok:
                        try:
                            self._on_monitor()
                        except Exception:
                            pass
                    elif msg.message == 0x0312 and msg.wParam == 1:  # WM_HOTKEY
                        try:
                            self._on_fire()
                        except Exception:
                            pass
            finally:
                if hhook:
                    u32.UnhookWindowsHookEx(hhook)
                if self.monitor_ok:
                    u32.UnregisterHotKey(None, 2)
                    self.monitor_ok = False
                if ok:
                    u32.UnregisterHotKey(None, 1)
                self._registered = False

        self._spec = spec
        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()
        ready.wait(timeout=1.5)
        return ok_box[0]

    def stop(self):
        if self._tid:
            try:
                import ctypes
                ctypes.WinDLL("user32", use_last_error=True).PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._tid = 0
        self._thread = None
        self._registered = False


def save_config(cfg: dict):
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _pil_to_qpixmap(img: Image.Image) -> QPixmap:
    data = img.tobytes("raw", "RGBA")
    qi = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qi.copy())


def _render_panel_layers(w: int, h: int, pad: int, tail_cx: int = 0, dpr: float = 1.5):
    """Render two cached HiDPI QPixmaps for ONE panel (with optional seamless pointer tail!):
    1) base_pm: soft drop shadow + deep slate glass fill + crisp 1px cyan rim (static, razor-sharp)
    2) aura_pm: glowing cyan outer aura + top/bottom neon sheen (modulated by breathing sine wave!)
    """
    S = max(1.0, min(2.0, dpr))
    pw = int(round((w + pad * 2) * S))
    ph = int(round((h + pad * 2) * S))
    rad = int(round(RADIUS * S))
    px = int(round(pad * S))
    py = int(round(pad * S))
    rw = int(round(w * S))
    rh = int(round(h * S))

    def _draw_silhouette(draw: ImageDraw.ImageDraw, dx=0, dy=0, expand=0, fill=None, outline=None, width=1):
        x1, y1 = px + dx - expand, py + dy - expand
        x2, y2 = px + rw + dx + expand, py + rh + dy + expand
        draw.rounded_rectangle([x1, y1, x2, y2], radius=rad + expand, fill=fill, outline=outline, width=width)
        if tail_cx > 0:
            tw = int(round(TAIL_HALF_W * S))
            th = int(round(TAIL_H * S))
            cx = max(px + rad + tw + 4, min(px + rw - rad - tw - 4, px + int(round(tail_cx * S))))
            pts = [(cx - tw - expand, y2 - 1), (cx + tw + expand, y2 - 1), (cx, y2 + th + expand)]
            draw.polygon(pts, fill=fill, outline=outline)

    # ── Layer 1: Soft drop shadow (1/2-res Gaussian blur for silky speed) ──
    sh_lo = Image.new("RGBA", (max(1, pw // 2), max(1, ph // 2)), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_lo)
    dy_s = int(round(4 * S * 0.5))
    sd.rounded_rectangle(
        [px // 2, py // 2 + dy_s, (px + rw) // 2, (py + rh) // 2 + dy_s + 1],
        radius=max(2, rad // 2), fill=(0, 6, 14, 130),
    )
    if tail_cx > 0:
        tw = int(round(TAIL_HALF_W * S * 0.5))
        th = int(round(TAIL_H * S * 0.5))
        cx = max(px // 2 + rad // 2 + tw, min((px + rw) // 2 - rad // 2 - tw, (px + int(round(tail_cx * S))) // 2))
        y2 = (py + rh) // 2 + dy_s
        sd.polygon([(cx - tw, y2 - 1), (cx + tw, y2 - 1), (cx, y2 + th)], fill=(0, 6, 14, 110))
    shadow = sh_lo.filter(ImageFilter.GaussianBlur(radius=max(2, round(6.5 * S * 0.5, 1)))).resize((pw, ph), Image.Resampling.BILINEAR)

    # ── Layer 2: Slate glass fill + seamless border (single polygon union = 0px tail seam!) ──
    # Outer cyan rim first
    base = shadow.copy()
    fill_layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fill_layer)
    _draw_silhouette(fd, fill=(68, 210, 238, 175), expand=1)
    # Build vertical dark slate-navy gradient inside panel silhouette
    mask = Image.new("L", (pw, ph), 0)
    md = ImageDraw.Draw(mask)
    _draw_silhouette(md, fill=255, expand=0)
    grad = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    top_c = (29, 41, 53, 246)
    bot_c = (18, 27, 36, 248)
    for yy in range(py, min(ph, py + rh + int(round((TAIL_H + 2) * S)))):
        t = max(0.0, min(1.0, (yy - py) / max(1, rh)))
        c = (
            int(top_c[0] + (bot_c[0] - top_c[0]) * t),
            int(top_c[1] + (bot_c[1] - top_c[1]) * t),
            int(top_c[2] + (bot_c[2] - top_c[2]) * t),
            int(top_c[3] + (bot_c[3] - top_c[3]) * t),
        )
        gd.line([(px - 2, yy), (px + rw + 2, yy)], fill=c)
    fill_layer.paste(grad, (0, 0), mask)
    base = Image.alpha_composite(base, fill_layer)

    # Subtle inner glass top specular line
    sp = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    spd = ImageDraw.Draw(sp)
    ex = int(round(16 * S))
    spd.line([(px + ex, py + 1), (px + rw - ex, py + 1)], fill=(165, 240, 255, 135), width=max(1, int(round(1.0 * S))))
    base = Image.alpha_composite(base, sp)

    # ── Layer 3: Breathing cyan-teal outer aura (composited at oscillating opacity!) ──
    au_lo = Image.new("RGBA", (max(1, pw // 2), max(1, ph // 2)), (0, 0, 0, 0))
    ad = ImageDraw.Draw(au_lo)
    ad.rounded_rectangle(
        [px // 2 - 1, py // 2 - 1, (px + rw) // 2 + 1, (py + rh) // 2 + 1],
        radius=max(2, rad // 2 + 1), outline=(56, 214, 246, 175), width=max(1, int(round(2.5 * S * 0.5))),
    )
    ex_lo = int(round(18 * S * 0.5))
    ad.line([(px // 2 + ex_lo, py // 2), ((px + rw) // 2 - ex_lo, py // 2)], fill=(132, 238, 255, 225), width=max(1, int(round(2.4 * S * 0.5))))
    ad.line([(px // 2 + ex_lo, (py + rh) // 2), ((px + rw) // 2 - ex_lo, (py + rh) // 2)], fill=(56, 208, 242, 180), width=max(1, int(round(2.2 * S * 0.5))))
    if tail_cx > 0:
        tw = int(round(TAIL_HALF_W * S * 0.5))
        th = int(round(TAIL_H * S * 0.5))
        cx = max(px // 2 + rad // 2 + tw, min((px + rw) // 2 - rad // 2 - tw, (px + int(round(tail_cx * S))) // 2))
        y2 = (py + rh) // 2
        ad.line([(cx - tw, y2), (cx, y2 + th), (cx + tw, y2)], fill=(72, 224, 250, 215), width=max(1, int(round(2.2 * S * 0.5))))
    aura = au_lo.filter(ImageFilter.GaussianBlur(radius=max(2, round(5.5 * S * 0.5, 1)))).resize((pw, ph), Image.Resampling.BILINEAR)

    pm_base = _pil_to_qpixmap(base)
    pm_aura = _pil_to_qpixmap(aura)
    pm_base.setDevicePixelRatio(S)
    pm_aura.setDevicePixelRatio(S)
    return pm_base, pm_aura


def _make_svg_icon(svg_body: str, color: str = "#9ec4d8", size: int = 16) -> QIcon:
    """Crisp vector-rendered icon without external files."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if svg_body == "tasks":
        p.drawRoundedRect(QRectF(4, 4, 24, 24), 4, 4)
        p.drawPolyline(QPolygonF([QPointF(10, 16), QPointF(14.5, 20.5), QPointF(23, 11)]))
    elif svg_body == "chat":
        path = QPainterPath()
        path.addRoundedRect(QRectF(4, 5, 24, 17), 5, 5)
        p.drawPath(path)
        p.drawPolyline(QPolygonF([QPointF(10, 22), QPointF(7, 27), QPointF(15, 22)]))
    elif svg_body == "clip":
        # Sleek angled paperclip matching the reference screenshot
        p.translate(16, 16)
        p.rotate(-42)
        pen2 = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen2)
        path = QPainterPath()
        path.moveTo(-8, -2)
        path.lineTo(5, -2)
        path.arcTo(QRectF(2.5, -2, 5, 5), 90, -180)
        path.lineTo(-7, 3)
        path.arcTo(QRectF(-10.5, -4, 7, 7), 270, -180)
        path.lineTo(4, -4)
        p.drawPath(path)
    elif svg_body == "send":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        poly = QPolygonF([QPointF(4, 6), QPointF(28, 16), QPointF(4, 26), QPointF(9, 16)])
        p.drawPolygon(poly)
    elif svg_body == "pulse":
        p.drawPolyline(QPolygonF([
            QPointF(3, 16), QPointF(8, 16), QPointF(12, 6),
            QPointF(18, 26), QPointF(22, 16), QPointF(29, 16),
        ]))
    elif svg_body == "cot":
        pen_c = QPen(QColor(color), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen_c)
        # Organic curved neural connections from center hub to 3 outer neurons
        w1 = QPainterPath()
        w1.moveTo(16, 16); w1.cubicTo(12, 10, 9, 10, 7, 7)
        p.drawPath(w1)
        w2 = QPainterPath()
        w2.moveTo(16, 16); w2.cubicTo(21, 12, 23, 10, 26, 9)
        p.drawPath(w2)
        w3 = QPainterPath()
        w3.moveTo(16, 16); w3.cubicTo(14, 22, 19, 24, 21, 26)
        p.drawPath(w3)
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(16, 16), 4.0, 4.0)
        p.drawEllipse(QPointF(7, 7), 2.6, 2.6)
        p.drawEllipse(QPointF(26, 9), 3.0, 3.0)
        p.drawEllipse(QPointF(21, 26), 2.6, 2.6)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


def _fmt_md(text: str) -> str:
    """Safe HTML escaping + lightweight **bold** and `code` rendering for chat bubbles."""
    s = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = re.sub(r"`([^`\n]+)`", r'<code style="background:#0d161f;color:#7ee8fa;padding:1px 4px;border-radius:3px;">\1</code>', s)
    s = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", s)
    return s.replace("\n", "<br/>")


def _ensure_chevron_png() -> str:
    """Create a razor-sharp 2x chevron-down PNG for QComboBox drop arrows."""
    import tempfile
    p = Path(tempfile.gettempdir()) / "storecopilot_chevron_down.png"
    try:
        pm = QPixmap(20, 20)
        pm.fill(Qt.GlobalColor.transparent)
        pt = QPainter(pm)
        pt.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#8ea3b5"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        pt.setPen(pen)
        pt.drawPolyline(QPolygonF([QPointF(5, 7.5), QPointF(10, 12.5), QPointF(15, 7.5)]))
        pt.end()
        pm.save(str(p), "PNG")
    except Exception:
        pass
    return str(p).replace("\\", "/")


# ── Shared Sci-Fi Dark QSS ──
APP_QSS = """
QWidget {
    color: #eaf2f8;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 5px; margin: 2px 0; }
QScrollBar::handle:vertical { background: rgba(68, 208, 238, 0.30); border-radius: 2px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: rgba(68, 208, 238, 0.62); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QComboBox {
    background: rgba(16, 26, 35, 0.90); color: #dbe6ef;
    border: 1px solid rgba(78, 204, 230, 0.30); border-radius: 7px;
    padding: 4px 20px 4px 8px; font-size: 11px; font-weight: 600;
}
QComboBox:hover { border-color: rgba(78, 214, 242, 0.62); }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 18px; border: none; }
QComboBox::down-arrow { image: url(__CHEVRON__); width: 10px; height: 10px; margin-right: 4px; }
QComboBox QAbstractItemView {
    background: #141e27; color: #eaf2f8; border: 1px solid rgba(68, 208, 238, 0.55);
    selection-background-color: rgba(14, 116, 144, 0.55); outline: 0; padding: 3px;
}
QLineEdit, QPlainTextEdit, QDateTimeEdit {
    background: rgba(12, 18, 25, 0.85); color: #eaf2f8;
    border: 1px solid rgba(148, 178, 202, 0.22); border-radius: 7px;
    padding: 5px 9px; font-size: 12px;
    selection-background-color: rgba(56, 208, 240, 0.35);
}
QLineEdit:focus, QPlainTextEdit:focus, QDateTimeEdit:focus { border-color: rgba(56, 208, 240, 0.65); }
QPushButton#acceptBtn {
    background: rgba(16, 185, 129, 0.24); color: #6ee7b7;
    border: 1px solid rgba(52, 211, 153, 0.65); border-radius: 6px;
    padding: 3px 11px; font-size: 11px; font-weight: 600;
}
QPushButton#acceptBtn:hover { background: rgba(16, 185, 129, 0.38); border-color: #a7f3d0; }
QPushButton#declineBtn {
    background: rgba(190, 56, 70, 0.24); color: #fda4af;
    border: 1px solid rgba(248, 113, 113, 0.55); border-radius: 6px;
    padding: 3px 11px; font-size: 11px; font-weight: 600;
}
QPushButton#declineBtn:hover { background: rgba(220, 38, 38, 0.38); border-color: #fecaca; }
QPushButton#cyanBtn {
    background: rgba(20, 184, 224, 0.24); color: #7ee8fa;
    border: 1px solid rgba(56, 208, 240, 0.55); border-radius: 6px;
    padding: 3px 10px; font-size: 11px; font-weight: 600;
}
QPushButton#cyanBtn:hover { background: rgba(20, 184, 224, 0.38); }
QPushButton#ghostBtn {
    background: rgba(148, 178, 202, 0.10); color: #b7c8d6;
    border: 1px solid rgba(148, 178, 202, 0.20); border-radius: 5px;
    padding: 2px 7px; font-size: 11px;
}
QPushButton#ghostBtn:hover { color: #7ee8fa; border-color: rgba(56, 208, 240, 0.52); }
QPushButton#attBtn {
    background: rgba(250, 204, 21, 0.12); color: #fde047;
    border: 1px solid rgba(250, 204, 21, 0.38); border-radius: 5px;
    padding: 2px 7px; font-size: 11px;
}
QPushButton#attBtn:hover { background: rgba(250, 204, 21, 0.24); }
QPushButton#tabBtn {
    background: transparent; color: #8ea3b5; border: 1px solid transparent;
    border-radius: 6px; padding: 3px 9px; font-size: 11px; font-weight: 600;
}
QPushButton#tabBtn:checked {
    background: rgba(20, 108, 134, 0.30); color: #7ee8fa; border-color: rgba(56, 208, 240, 0.45);
}
QPushButton#filterPill {
    background: rgba(16, 25, 34, 0.55); color: #8ea3b5;
    border: 1px solid rgba(148, 178, 202, 0.18); border-radius: 10px;
    padding: 2px 10px; font-size: 11px;
}
QPushButton#filterPill:checked {
    background: rgba(14, 116, 144, 0.32); color: #7ee8fa; border-color: rgba(56, 208, 240, 0.48);
}
QPushButton#minBtn {
    background: transparent; color: #8ea3b5; border: 1px solid transparent;
    border-radius: 6px; padding: 2px 7px; font-size: 11px;
}
QPushButton#minBtn:hover { color: #eaf2f8; background: rgba(56, 208, 240, 0.10); border-color: rgba(56, 208, 240, 0.35); }
QFrame#taskCard {
    background: rgba(25, 37, 49, 0.78);
    border: 1px solid rgba(92, 198, 224, 0.18);
    border-radius: 9px;
}
QFrame#taskCard:hover { background: rgba(30, 44, 58, 0.90); border-color: rgba(78, 214, 242, 0.42); }
QFrame#taskCardDue {
    background: rgba(38, 36, 26, 0.85);
    border: 1px solid rgba(250, 204, 21, 0.58);
    border-radius: 9px;
}
QFrame#msgAi {
    background: rgba(24, 36, 48, 0.88);
    border: 1px solid rgba(92, 198, 224, 0.18);
    border-radius: 10px;
}
QFrame#msgUser {
    background: rgba(14, 134, 168, 0.30);
    border: 1px solid rgba(56, 208, 240, 0.46);
    border-radius: 10px;
}
QFrame#expNote {
    background: rgba(250, 204, 21, 0.10);
    border: 1px solid rgba(250, 204, 21, 0.35);
    border-radius: 6px;
}
"""


def _exclude_from_capture(widget_or_hwnd, exclude: bool = True) -> bool:
    """Windows 10 2004+ WDA_EXCLUDEFROMCAPTURE (0x11) vs WDA_NONE (0x00) for screen recording."""
    try:
        hwnd = int(widget_or_hwnd.winId()) if hasattr(widget_or_hwnd, "winId") else int(widget_or_hwnd)
        if not hwnd:
            return False
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.SetWindowDisplayAffinity.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.SetWindowDisplayAffinity.restype = ctypes.c_bool
        return bool(u.SetWindowDisplayAffinity(hwnd, 0x00000011 if exclude else 0x00000000))
    except Exception:
        return False


def _apply_click_through(widget) -> None:
    """Win32 WS_EX_TRANSPARENT | WS_EX_LAYERED: 100% click-through for both human & SendInput clicks."""
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        u = ctypes.WinDLL("user32", use_last_error=True)
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        get_fn = u.GetWindowLongPtrW if hasattr(u, "GetWindowLongPtrW") else u.GetWindowLongW
        set_fn = u.SetWindowLongPtrW if hasattr(u, "SetWindowLongPtrW") else u.SetWindowLongW
        ex = int(get_fn(ctypes.c_void_p(hwnd), GWL_EXSTYLE))
        set_fn(ctypes.c_void_p(hwnd), GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)
    except Exception:
        pass


class ScanCursorGlow(QWidget):
    """Highlight the live pointer hotspot without intercepting clicks or changing the system cursor."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("StoreCopilot Cursor")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(81, 81)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._follow_cursor)

    def start(self, exclude_from_capture: bool = True):
        _apply_click_through(self)
        if exclude_from_capture:
            if not _exclude_from_capture(self, True):
                return
        else:
            _exclude_from_capture(self, False)
        self._follow_cursor()
        self.show()
        self._timer.start(16)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _follow_cursor(self):
        pos = QCursor.pos() - self.rect().center()
        if self.pos() != pos:
            self.move(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QRectF(self.rect()).center()
        glow = QRadialGradient(center, 40)
        glow.setColorAt(0, QColor(0, 128, 255, 0))
        glow.setColorAt(0.35, QColor(0, 128, 255, 45))
        glow.setColorAt(0.55, QColor(0, 108, 255, 165))
        glow.setColorAt(0.75, QColor(0, 151, 255, 68))
        glow.setColorAt(1, QColor(0, 151, 255, 0))
        painter.fillRect(self.rect(), glow)
        painter.setPen(QPen(QColor("#0065ff"), 3))
        painter.drawEllipse(center, 22, 22)
        painter.setPen(QPen(QColor("#80eeff"), 1.5))
        painter.drawEllipse(center, 20, 20)


class MiniScanPill(QWidget):
    """Click-through corner status pill during inspection.
    - Passes ALL clicks (human & AI SendInput) straight through to pagination/buttons underneath.
    - Smoothly fades translucent when cursor hovers over it so humans can clearly see underneath.
    - Invisible to screenshots via WDA_EXCLUDEFROMCAPTURE.
    """

    def __init__(self, on_stop_cb):
        super().__init__()
        self._on_stop_cb = on_stop_cb
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(54)
        self.setMinimumWidth(290)
        self.setMaximumWidth(480)
        self._cur_opacity = 0.98
        self._target_opacity = 0.98

        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        card = QFrame()
        card.setStyleSheet(
            "QFrame#scanPill { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1a2a38,stop:1 #111c26);"
            "border: 1px solid rgba(68, 208, 238, 0.72); border-radius: 17px; }"
        )
        card.setObjectName("scanPill")
        from PyQt6.QtWidgets import QGraphicsDropShadowEffect
        sh = QGraphicsDropShadowEffect(card)
        sh.setBlurRadius(16)
        sh.setOffset(0, 3)
        sh.setColor(QColor(0, 8, 16, 170))
        card.setGraphicsEffect(sh)

        hl = QHBoxLayout(card)
        hl.setContentsMargins(13, 0, 10, 0)
        hl.setSpacing(8)
        self.dot = QLabel("●")
        self.dot.setStyleSheet("color:#38d2ee; font-size:10px; border:none; background:transparent;")
        hl.addWidget(self.dot)
        self.lbl = QLabel("正在启动巡检...")
        self.lbl.setStyleSheet("color:#d9f3fc; font-size:11.5px; font-weight:600; border:none; background:transparent;")
        hl.addWidget(self.lbl, 1)
        self.load_bar = QProgressBar()
        self.load_bar.setFixedSize(72, 6)
        self.load_bar.setTextVisible(False)
        self.load_bar.setStyleSheet(
            "QProgressBar { background:#314457; border:none; border-radius:3px; }"
            "QProgressBar::chunk { background:#38d2ee; border-radius:3px; }"
        )
        self.load_bar.hide()
        hl.addWidget(self.load_bar)
        self.stop_b = QLabel("Ctrl+Alt+S 急停")
        self.stop_b.setStyleSheet(
            "QLabel { background: rgba(190,56,70,0.28); color:#fda4af; border:1px solid rgba(248,113,113,0.58);"
            "border-radius:9px; padding:2px 8px; font-size:10.5px; font-weight:700; }"
        )
        self.monitor_lbl = QLabel()
        self.monitor_lbl.setStyleSheet("color:#7ee8fa; font-size:11px; border:none;")
        hl.addWidget(self.monitor_lbl)
        hl.addWidget(self.stop_b)
        outer.addWidget(card)

        self._pulse_on = True
        self._pt = QTimer(self)
        self._pt.timeout.connect(self._blink)
        self._pt.start(550)

        # Lightweight hover-fade timer (active only while pill is visible)
        self._hover_timer = QTimer(self)
        self._hover_timer.timeout.connect(self._tick_hover_fade)
        self._hover_timer.start(50)

    def _blink(self):
        if not self.isVisible():
            return
        self._pulse_on = not self._pulse_on
        self.dot.setStyleSheet(
            f"color:{'#38d2ee' if self._pulse_on else 'rgba(56,210,238,0.28)'}; font-size:10px; border:none; background:transparent;"
        )

    def _tick_hover_fade(self):
        if not self.isVisible():
            return
        pos = QCursor.pos()
        rect = self.frameGeometry().adjusted(-10, -10, 10, 10)
        self._target_opacity = 0.18 if rect.contains(pos) else 0.98
        diff = self._target_opacity - self._cur_opacity
        if abs(diff) > 0.01:
            # Smooth fast fade-out, gentle fade-in
            step = 0.40 if diff < 0 else 0.22
            self._cur_opacity += diff * step
            self.setWindowOpacity(self._cur_opacity)
        elif abs(self.windowOpacity() - self._target_opacity) > 0.01:
            self._cur_opacity = self._target_opacity
            self.setWindowOpacity(self._cur_opacity)

    def set_hotkey_label(self, spec: str):
        s = (spec or "").strip()
        self.stop_b.setText(f"Esc / {s} 急停" if (s and s.upper() != "ESC") else "Esc 急停")
        self.adjustSize()

    def set_text(self, s: str):
        short = s if len(s) <= 30 else (s[:29] + "…")
        self.lbl.setText(short)
        self.adjustSize()
        # Keep right edge anchored neatly while text width changes
        if self.isVisible():
            scr = QApplication.primaryScreen().availableGeometry()
            self.move(scr.right() - self.width() - 18, scr.bottom() - self.height() - 18)

    def show_bottom_right(self, exclude_from_capture: bool = True):
        scr = QApplication.primaryScreen().availableGeometry()
        self.adjustSize()
        self.move(scr.right() - self.width() - 18, scr.bottom() - self.height() - 18)
        self._cur_opacity = 0.98
        self._target_opacity = 0.98
        self.setWindowOpacity(self._cur_opacity)
        self.show()
        self.raise_()
        _exclude_from_capture(self, exclude_from_capture)
        _apply_click_through(self)


class DarkDialog(QDialog):
    """Frameless dark glowing in-app dialog (replaces native prompt/confirm/setup)."""

    def __init__(self, parent, title: str, hint: str = "", ok_text: str = "确定", allow_cancel: bool = True):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(410)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: #16222d; border: 1px solid rgba(68, 208, 238, 0.60); border-radius: 12px; }"
        )
        self.lay = QVBoxLayout(card)
        self.lay.setContentsMargins(16, 14, 16, 14)
        self.lay.setSpacing(9)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color:#7ee8fa; font-size:13px; font-weight:700; border:none; background:transparent;")
        t_lbl.setSizePolicy(t_lbl.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
        self.lay.addWidget(t_lbl)
        if hint:
            h_lbl = QLabel(hint)
            h_lbl.setWordWrap(True)
            h_lbl.setStyleSheet("color:#9ab0c2; font-size:11.5px; border:none; background:transparent;")
            h_lbl.setSizePolicy(h_lbl.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
            self.lay.addWidget(h_lbl)
        self.content_lay = QVBoxLayout()
        self.content_lay.setSpacing(7)
        self.content_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.lay.addLayout(self.content_lay)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        if allow_cancel:
            cbtn = QPushButton("取消")
            cbtn.setObjectName("minBtn")
            cbtn.clicked.connect(self.reject)
            btn_row.addWidget(cbtn)
        okbtn = QPushButton(ok_text)
        okbtn.setObjectName("cyanBtn")
        okbtn.clicked.connect(self.accept)
        btn_row.addWidget(okbtn)
        self.lay.addLayout(btn_row)
        outer.addWidget(card)


class _HudSignals(QWidget):
    orb_clicked = pyqtSignal(int, int)
    board_ready = pyqtSignal(list, list)
    models_ready = pyqtSignal(list, list)
    nas_synced = pyqtSignal(dict)
    chat_reply = pyqtSignal(dict)
    image_reply = pyqtSignal(dict)
    scan_progress = pyqtSignal(int, int, str)
    loading_progress = pyqtSignal(str, int, int)
    scan_finished = pyqtSignal(dict)
    toast_sig = pyqtSignal(str, int)
    auth_needed = pyqtSignal()
    decline_done = pyqtSignal(dict)
    hide_for_cap = pyqtSignal()
    show_after_cap = pyqtSignal()
    hard_exp_saved = pyqtSignal(dict)
    thumb_ready = pyqtSignal(str, str)  # (asset_key, local_file_path)
    my_exps_ready = pyqtSignal(list)
    alert_sig = pyqtSignal(str, str)
    hotkey_stop = pyqtSignal()
    hotkey_monitor = pyqtSignal()
    chain_updated = pyqtSignal(dict)
    targets_ready = pyqtSignal(list)


class StoreCopilotHud(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("StoreCopilot")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)
        self.setStyleSheet(APP_QSS.replace("__CHEVRON__", _ensure_chevron_png()))

        self.cfg = load_config()
        self._online = False
        self._auth_error = False
        self._asking_code = False

        self.state = "orb"        # 'orb' | 'bar' | 'drawer'
        self.drawer_mode = None   # 'tasks' | 'chat' | None
        self.task_subtab = "tasks"
        self.task_filter = "all"
        self.drawer_tall = False
        self.drawer_h = DRAWER_H_NORMAL
        self.strip_visible = False

        self.cached_tasks = []
        self.cached_rems = []
        self.chat_models = []
        self.img_models = []
        self.selected_img_model_id = self.cfg.get("last_img_model_id")
        self.chat_msgs = self._load_chat_history()
        self.pending_img_b64 = None
        self.pending_img_name = ""
        self._thumb_cache = {}  # asset_key -> QPixmap
        self._thumb_fetching = set()
        self.last_active_count = None
        self._last_task_status = {}  # tid -> status (detects boss override declined->accepted)
        self._cap_hidden_ev = threading.Event()
        self._exclude_ok = False
        self.scan_pill = MiniScanPill(self.stop_scan)
        self.cursor_glow = ScanCursorGlow()

        self._scan_running = False
        self._scan_stop = threading.Event()
        self._scan_msg = ""

        # Animation state (ALL rendered inside ONE paintEvent — 0 OS window resizes!)
        self._breath_phase = 0.0
        self._bar_anim_prog = 1.0      # 0 -> 1 liquid stretch out from both sides of ⚡ Orb
        self._bar_anim_active = False
        self._bar_anim_closing = False
        self._bar_snapshot = None
        self._orb_pm = None
        self._orb_badge_cached = -1
        self._drawer_anim_prog = 0.0   # 0 -> 1 elastic "甩鼻涕" whip from icon
        self._drawer_anim_active = False
        self._drawer_anim_closing = False
        self._drawer_snapshot = None
        self._tail_x = 105.0           # logical x inside capsule bar
        self._tail_target_x = 105.0
        self._drag_offset = None
        self._toast_text = ""
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._clear_toast)

        # Cached HiDPI glow/glass pixmaps
        self._pm_cache = {}
        self._dpr = max(1.0, float(self.devicePixelRatioF()))

        # Signals for thread-safe UI updates
        self.sig = _HudSignals()
        self.sig.orb_clicked.connect(self._on_orb_clicked)
        self.sig.board_ready.connect(self._on_board_ready)
        self.sig.models_ready.connect(self._on_models_ready)
        self.sig.nas_synced.connect(self._on_nas_synced)
        self.sig.chat_reply.connect(self._on_chat_reply)
        self.sig.image_reply.connect(self._on_image_reply)
        self.sig.scan_progress.connect(self._on_scan_progress)
        self.sig.loading_progress.connect(self._on_loading_progress)
        self.sig.scan_finished.connect(self._on_scan_finished)
        self.sig.toast_sig.connect(self.show_toast)
        self.sig.auth_needed.connect(self.prompt_access_code)
        self.sig.decline_done.connect(self._on_decline_done)
        self.sig.hide_for_cap.connect(self._do_hide_for_cap)
        self.sig.show_after_cap.connect(self._do_show_after_cap)
        self.sig.hard_exp_saved.connect(self._on_hard_exp_saved)
        self.sig.thumb_ready.connect(self._on_thumb_ready)
        self.sig.my_exps_ready.connect(self._show_my_exps_dialog)
        self.sig.alert_sig.connect(self._show_styled_alert)
        self.short_cot_win = None
        self._short_chain = {}
        self.sig.chain_updated.connect(self._on_short_chain)
        self.sig.hotkey_monitor.connect(self.toggle_short_chain_panel)
        self.sig.hotkey_stop.connect(self._on_hotkey_stop)
        self.sig.targets_ready.connect(self._on_targets_ready)
        self.cached_targets = list(self.cfg.get("cached_targets") or [])
        self._active_alerts = []
        self._hotkey_mgr = GlobalHotkeyThread(self._handle_hotkey_raw, self._handle_esc_raw, self.sig.hotkey_monitor.emit)
        self._apply_stop_hotkey(self.cfg.get("stop_hotkey") or "Ctrl+Alt+S", silent=True)

        self._build_ui()
        self._position_widgets()

        # Pre-warm pixmaps + Orb snapshot so VERY first click is 100% instant (<0.2ms paint)!
        self._get_panel_pms(BAR_W, BAR_H, 0)
        self._get_panel_pms(DRAWER_W, DRAWER_H_NORMAL, int(round(self._btn_center_x("tasks"))))
        self._get_panel_pms(DRAWER_W, DRAWER_H_NORMAL, int(round(self._btn_center_x("chat"))))
        self._get_orb_pixmap()

        # Serene ~30fps breathing cyan neon glow timer (only ticks while visible!)
        self._breath_timer = QTimer(self)
        self._breath_timer.timeout.connect(self._tick_breath)
        self._breath_timer.start(33)

        # Keep untouched locked Orb from orb_thread.py!
        self.cot_win = None
        self.orb = TransparentOrbThread(
            init_x=140,
            init_y=560,
            on_click_cb=lambda ox, oy: self.sig.orb_clicked.emit(ox, oy),
            exclude_from_capture=self._capture_excluded(),
        )
        self._setup_tray()
        self._exclude_ok = _exclude_from_capture(self, self._capture_excluded())

        # Background polling timers
        self._hb_timer = QTimer(self)
        self._hb_timer.timeout.connect(self._sync_nas_async)
        self._hb_timer.start(25000)

        self._board_timer = QTimer(self)
        self._board_timer.timeout.connect(self._fetch_board_async)
        self._board_timer.start(12000)

        # Initial sync / first-run setup
        if self.cfg.get("configured"):
            self._sync_nas_async()
            self._load_models_async()
            self._fetch_board_async()
        else:
            QTimer.singleShot(300, lambda: self._open_from_orb(140, 560, open_setup=True))

    # ── UI Construction ──
    def _build_ui(self):
        # 1. Bottom Capsule Bar Container (transparent bg — panel drawn in paintEvent!)
        self.bar_widget = QWidget(self)
        self.bar_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        bh = QHBoxLayout(self.bar_widget)
        bh.setContentsMargins(10, 0, 10, 0)
        bh.setSpacing(6)

        self.drag_lbl = QLabel("⠿")
        self.drag_lbl.setToolTip("按住拖动窗口")
        self.drag_lbl.setStyleSheet("color:#6c8397; font-size:15px; padding:4px 2px;")
        self.drag_lbl.setCursor(Qt.CursorShape.SizeAllCursor)
        bh.addWidget(self.drag_lbl)

        self.conn_dot = QPushButton()
        self.conn_dot.setFixedSize(9, 9)
        self.conn_dot.setCursor(Qt.CursorShape.PointingHandCursor)
        self.conn_dot.clicked.connect(lambda: self.open_setup_modal(False))
        self._refresh_conn_dot()
        bh.addWidget(self.conn_dot)

        self.logo_btn = QPushButton("⚡")
        self.logo_btn.setFixedSize(32, 32)
        self.logo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logo_btn.setToolTip("点击收回 Logo 悬浮球")
        self.logo_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #0891b2,stop:0.6 #2563eb,stop:1 #6d28d9);"
            "border: 1px solid rgba(125,236,255,0.68); border-radius: 9px; color:white; font-size:14px; font-weight:900; }"
            "QPushButton:hover { border-color: #a5f3fc; }"
        )
        self.logo_btn.clicked.connect(self.collapse_to_orb)
        bh.addWidget(self.logo_btn)

        self.btn_tasks = QPushButton()
        self.btn_tasks.setFixedSize(32, 32)
        self.btn_tasks.setCheckable(True)
        self.btn_tasks.setIcon(_make_svg_icon("tasks", "#9ec4d8", 16))
        self.btn_tasks.setIconSize(QSize(16, 16))
        self.btn_tasks.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tasks.setToolTip("展开/收起 任务与定时提醒")
        self._style_sq_btn(self.btn_tasks, False)
        self.btn_tasks.clicked.connect(lambda: self.toggle_drawer("tasks"))
        bh.addWidget(self.btn_tasks)

        # Red unread badge hugging btn_tasks top-right
        self.badge_lbl = QLabel("0", self.bar_widget)
        self.badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_lbl.setFixedHeight(15)
        self.badge_lbl.setMinimumWidth(15)
        self.badge_lbl.setStyleSheet(
            "background:#ef4444; color:white; font-size:9px; font-weight:800; border-radius:7px; padding:0 3px;"
        )
        self.badge_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.btn_chat = QPushButton()
        self.btn_chat.setFixedSize(32, 32)
        self.btn_chat.setCheckable(True)
        self.btn_chat.setIcon(_make_svg_icon("chat", "#9ec4d8", 16))
        self.btn_chat.setIconSize(QSize(16, 16))
        self.btn_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_chat.setToolTip("展开/收起 AI 对话与经验库")
        self._style_sq_btn(self.btn_chat, False)
        self.btn_chat.clicked.connect(lambda: self.toggle_drawer("chat"))
        bh.addWidget(self.btn_chat)

        self.btn_cot = QPushButton()
        self.btn_cot.setFixedSize(32, 32)
        self.btn_cot.setCheckable(True)
        self.btn_cot.setIcon(_make_svg_icon("cot", "#9ec4d8", 16))
        self.btn_cot.setIconSize(QSize(16, 16))
        self.btn_cot.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cot.setToolTip("打开/关闭 独立思维链神经网络面板")
        self._style_sq_btn(self.btn_cot, False)
        self.btn_cot.clicked.connect(self.toggle_cot_panel)
        bh.addWidget(self.btn_cot)

        self.plat_cb = QComboBox()
        self.plat_cb.setFixedWidth(166)
        self.plat_cb.setToolTip("选择店铺（或默认平台），末尾可管理店铺与启动环境（浏览器/紫鸟/VPS）")
        self._fill_platforms()
        self.plat_cb.currentIndexChanged.connect(self._on_target_combo_changed)
        bh.addWidget(self.plat_cb)

        self.mod_cb = QComboBox()
        self.mod_cb.setFixedWidth(152)
        self.mod_cb.addItem("● 默认主模型", None)
        self.mod_cb.currentIndexChanged.connect(self._on_chat_model_changed)
        bh.addWidget(self.mod_cb)

        div = QFrame()
        div.setFixedSize(1, 22)
        div.setStyleSheet("background: rgba(148,178,202,0.20); border:none;")
        bh.addWidget(div)

        self.bar_input = _PasteLineEdit(self._on_image_pasted)
        self.bar_input.setPlaceholderText("输入对话、@经验 直接入库、Ctrl+V 贴图，或「生成主图：...」")
        self.bar_input.setStyleSheet(
            "QLineEdit { background:transparent; border:none; color:#eaf2f8; font-size:12px; padding:4px 2px; }"
        )
        self.bar_input.returnPressed.connect(self.send_chat)
        bh.addWidget(self.bar_input, 1)

        self.clip_btn = QPushButton()
        self.clip_btn.setFixedSize(28, 28)
        self.clip_btn.setIcon(_make_svg_icon("clip", "#8ea3b5", 15))
        self.clip_btn.setIconSize(QSize(15, 15))
        self.clip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clip_btn.setToolTip("附加截图问 AI")
        self.clip_btn.setStyleSheet("QPushButton { background:transparent; border:none; border-radius:6px; } QPushButton:hover { background:rgba(56,208,240,0.12); }")
        self.clip_btn.clicked.connect(self._pick_chat_image)
        bh.addWidget(self.clip_btn)

        self.send_btn = QPushButton()
        self.send_btn.setFixedSize(28, 28)
        self.send_btn.setIcon(_make_svg_icon("send", "#18c8ec", 16))
        self.send_btn.setIconSize(QSize(16, 16))
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setToolTip("发送")
        self.send_btn.setStyleSheet("QPushButton { background:transparent; border:none; border-radius:6px; } QPushButton:hover { background:rgba(56,208,240,0.14); }")
        self.send_btn.clicked.connect(self.send_chat)
        bh.addWidget(self.send_btn)

        self.scan_btn = QPushButton("▶ 巡检")
        self.scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(14,165,210,0.36),stop:1 rgba(37,99,235,0.36));"
            "color:#7ee8fa; border:1px solid rgba(56,208,240,0.58); border-radius:7px; padding:5px 10px; font-size:11px; font-weight:700; }"
            "QPushButton:hover { background: rgba(14,165,210,0.52); }"
            "QPushButton:disabled { opacity:0.5; }"
        )
        self.scan_btn.clicked.connect(self.start_scan)
        bh.addWidget(self.scan_btn)

        self.stop_btn = QPushButton("■ 急停")
        self.stop_btn.setObjectName("declineBtn")
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.hide()
        self.stop_btn.clicked.connect(self.stop_scan)
        bh.addWidget(self.stop_btn)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(22, 22)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("退出程序")
        close_btn.setStyleSheet("QPushButton { background:transparent; border:none; color:#6c8397; font-size:13px; } QPushButton:hover { color:#fb7185; }")
        close_btn.clicked.connect(self.close_app)
        bh.addWidget(close_btn)

        # 2. Live Inspection Strip (sits right above capsule bar when scanning!)
        self.strip_widget = QWidget(self)
        self.strip_widget.setStyleSheet(
            "background: rgba(14, 72, 92, 0.90); border: 1px solid rgba(56, 208, 240, 0.45); border-radius: 8px;"
        )
        sh = QHBoxLayout(self.strip_widget)
        sh.setContentsMargins(12, 0, 8, 0)
        sh.setSpacing(8)
        dot_s = QLabel("●")
        dot_s.setStyleSheet("color:#38d2ee; font-size:10px; border:none; background:transparent;")
        sh.addWidget(dot_s)
        self.strip_lbl = QLabel("巡检中...")
        self.strip_lbl.setStyleSheet("color:#d4f3fc; font-size:11.5px; border:none; background:transparent;")
        sh.addWidget(self.strip_lbl, 1)
        strip_stop = QPushButton("■ 急停")
        strip_stop.setObjectName("declineBtn")
        strip_stop.clicked.connect(self.stop_scan)
        sh.addWidget(strip_stop)
        self.strip_widget.hide()

        # 3. Separated Floating Drawer Content (Tasks / Reminders / Chat)
        self.drawer_widget = QWidget(self)
        self.drawer_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        dl = QVBoxLayout(self.drawer_widget)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(0)

        # Header
        head = QFrame()
        head.setFixedHeight(40)
        head.setStyleSheet(
            "QFrame { background: rgba(28, 41, 54, 0.65); border-bottom: 1px solid rgba(148,178,202,0.16);"
            "border-top-left-radius: 11px; border-top-right-radius: 11px; }"
        )
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 0, 12, 0)
        hl.setSpacing(8)
        pulse_ico = QLabel()
        pulse_ico.setPixmap(_make_svg_icon("pulse", "#38d2ee", 16).pixmap(16, 16))
        pulse_ico.setStyleSheet("border:none; background:transparent;")
        hl.addWidget(pulse_ico)
        self.drawer_title_lbl = QLabel("Autonomous Agent Tasks")
        self.drawer_title_lbl.setStyleSheet("font-size:13px; font-weight:700; color:#f0f7fc; border:none; background:transparent;")
        hl.addWidget(self.drawer_title_lbl)
        self.active_pill = QLabel("0 待办")
        self.active_pill.setStyleSheet(
            "background: rgba(14,116,144,0.36); color:#7ee8fa; border:1px solid rgba(56,208,240,0.40);"
            "border-radius:10px; padding:1px 9px; font-size:10.5px; font-weight:600;"
        )
        hl.addWidget(self.active_pill)
        hl.addStretch()

        self.tabs_wrap = QWidget()
        self.tabs_wrap.setStyleSheet("background:transparent; border:none;")
        tl = QHBoxLayout(self.tabs_wrap)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(4)
        self.tab_tasks = QPushButton("今日任务")
        self.tab_tasks.setObjectName("tabBtn")
        self.tab_tasks.setCheckable(True)
        self.tab_tasks.setChecked(True)
        self.tab_tasks.clicked.connect(lambda: self._set_subtab("tasks"))
        self.tab_rems = QPushButton("定时提醒")
        self.tab_rems.setObjectName("tabBtn")
        self.tab_rems.setCheckable(True)
        self.tab_rems.clicked.connect(lambda: self._set_subtab("reminders"))
        tl.addWidget(self.tab_tasks)
        tl.addWidget(self.tab_rems)
        hl.addWidget(self.tabs_wrap)

        self.my_exp_btn = QPushButton("📚 经验")
        self.my_exp_btn.setObjectName("minBtn")
        self.my_exp_btn.setToolTip("查看/删除我的个人经验（输入 @经验 可直接写入硬经验）")
        self.my_exp_btn.hide()
        self.my_exp_btn.clicked.connect(self._open_my_exps)
        hl.addWidget(self.my_exp_btn)

        self.clear_chat_btn = QPushButton("清空")
        self.clear_chat_btn.setObjectName("minBtn")
        self.clear_chat_btn.hide()
        self.clear_chat_btn.clicked.connect(self._clear_chat)
        hl.addWidget(self.clear_chat_btn)

        self.tall_btn = QPushButton("高")
        self.tall_btn.setObjectName("minBtn")
        self.tall_btn.clicked.connect(self._toggle_tall)
        hl.addWidget(self.tall_btn)

        cfg_btn = QPushButton("⚙")
        cfg_btn.setObjectName("minBtn")
        cfg_btn.setToolTip("配置 NAS 地址 / 接入码 / 姓名")
        cfg_btn.clicked.connect(lambda: self.open_setup_modal(False))
        hl.addWidget(cfg_btn)

        min_btn = QPushButton("收起 [–]")
        min_btn.setObjectName("minBtn")
        min_btn.clicked.connect(self.collapse_drawer)
        hl.addWidget(min_btn)
        dl.addWidget(head)

        # Filter pills row (only on tasks tab)
        self.filter_wrap = QWidget()
        self.filter_wrap.setStyleSheet("background:transparent;")
        fl = QHBoxLayout(self.filter_wrap)
        fl.setContentsMargins(14, 6, 14, 2)
        fl.setSpacing(6)
        self.fp_btns = {}
        for key, label in [("all", "全部"), ("todo", "只看待办"), ("plat", "仅当前平台")]:
            b = QPushButton(label)
            b.setObjectName("filterPill")
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.clicked.connect(lambda _, k=key: self._set_filter(k))
            fl.addWidget(b)
            self.fp_btns[key] = b
        fl.addStretch()
        dl.addWidget(self.filter_wrap)

        # Scroll area body
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll_inner = QWidget()
        self.body_lay = QVBoxLayout(self.scroll_inner)
        self.body_lay.setContentsMargins(12, 7, 12, 8)
        self.body_lay.setSpacing(7)
        self.body_lay.addStretch()
        self.scroll.setWidget(self.scroll_inner)
        dl.addWidget(self.scroll, 1)

        # Footer
        self.foot = QFrame()
        self.foot.setFixedHeight(42)
        self.foot.setStyleSheet(
            "QFrame { background: rgba(14, 22, 30, 0.72); border-top: 1px solid rgba(148,178,202,0.16);"
            "border-bottom-left-radius: 11px; border-bottom-right-radius: 11px; }"
        )
        self.foot_lay = QHBoxLayout(self.foot)
        self.foot_lay.setContentsMargins(12, 0, 12, 0)
        self.foot_lay.setSpacing(8)
        dl.addWidget(self.foot)

        self.drawer_widget.hide()
        self.bar_widget.hide()

        # Subtle floating toast label
        self.toast_lbl = QLabel(self)
        self.toast_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast_lbl.setStyleSheet(
            "background: rgba(16, 26, 36, 0.96); color:#eaf2f8; border:1px solid rgba(68,208,238,0.65);"
            "border-radius:13px; padding:5px 14px; font-size:11.5px; font-weight:600;"
        )
        self.toast_lbl.hide()

    def _style_sq_btn(self, btn: QPushButton, active: bool):
        if active:
            btn.setStyleSheet(
                "QPushButton { background: rgba(14,116,144,0.38); border:1px solid rgba(78,218,246,0.82); border-radius:8px; }"
            )
        else:
            btn.setStyleSheet(
                "QPushButton { background: rgba(24,38,52,0.80); border:1px solid rgba(78,198,224,0.30); border-radius:8px; }"
                "QPushButton:hover { border-color: rgba(78,214,242,0.65); }"
            )

    def _position_widgets(self):
        self.bar_widget.setGeometry(PAD, BAR_Y, BAR_W, BAR_H)
        self._place_badge()
        self.strip_widget.setGeometry(PAD + 6, STRIP_Y - 2, BAR_W - 12, STRIP_H - 2)
        dy = self._drawer_top_y()
        self.drawer_widget.setGeometry(PAD, dy, DRAWER_W, self.drawer_h)

    def _place_badge(self):
        bx = self.btn_tasks.x() + self.btn_tasks.width() - 10
        by = max(2, self.btn_tasks.y() - 5)
        self.badge_lbl.adjustSize()
        self.badge_lbl.move(bx, by)
        self.badge_lbl.raise_()

    def _drawer_top_y(self) -> int:
        bar_top = STRIP_Y if self.strip_visible else BAR_Y
        return bar_top - GAP_H - self.drawer_h

    def _btn_center_x(self, mode: str) -> float:
        btn = self.btn_chat if mode == "chat" else self.btn_tasks
        if btn.width() > 0 and btn.x() > 0:
            return float(btn.x() + btn.width() / 2.0)
        return 144.0 if mode == "chat" else 105.0

    def _get_panel_pms(self, w: int, h: int, tail_x: int):
        dpr = max(1.0, float(self.devicePixelRatioF()))
        key = (w, h, int(tail_x), round(dpr, 2))
        cached = self._pm_cache.get(key)
        if cached is not None:
            return cached
        res = _render_panel_layers(w, h, PAD, tail_x, dpr=dpr)
        if len(self._pm_cache) > 16:
            self._pm_cache.pop(next(iter(self._pm_cache)))
        self._pm_cache[key] = res
        return res

    # ── Breathing Glow + Single-Pass Hardware-Smooth paintEvent ──
    def _tick_breath(self):
        if self.state == "orb" or not self.isVisible():
            return
        self._breath_phase += 0.065  # ~3.2s calm breathing pulse
        self.update()

    def paintEvent(self, event):
        if self.state == "orb":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        breath = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(self._breath_phase))

        # ── 1. Bottom Capsule Bar (Stage 1: Orb gently shrinks to exact icon size; Stage 2: stretches BOTH ways!) ──
        if self._bar_anim_active:
            u = max(0.0, self._bar_anim_prog)
            u_clamp = min(1.0, u)
            anchor_x = PAD + self._logo_center_x()
            anchor_y = BAR_Y + BAR_H / 2.0
            dpr = max(1.0, float(self.devicePixelRatioF()))
            orb_exact_sz = 96.0 / dpr          # EXACT pixel-for-pixel match with orb_thread.py (64.0 at 150% DPI!)
            icon_match_sz = 46.0               # matches 32px logo_btn inner square + orb's outer glow padding

            # Stage 2: capsule stretches out starting gently as Orb settles (0.20 -> 1.0)
            stretch_u = max(0.0, min(1.0, (u_clamp - 0.20) / 0.80))
            stretch_e = 1.0 - (1.0 - stretch_u) ** 3 if not self._bar_anim_closing else stretch_u ** 2 * (3.0 - 2.0 * stretch_u)

            half_icon = 20.0
            cur_left = anchor_x - half_icon - (anchor_x - half_icon - PAD) * stretch_e
            cur_right = anchor_x + half_icon + (PAD + BAR_W - (anchor_x + half_icon)) * stretch_e
            cur_left = max(PAD - 4.0, cur_left)
            cur_w = max(half_icon * 2.0, cur_right - cur_left)

            cur_h = BAR_H
            if stretch_e > 0.01:
                bar_base, bar_aura = self._get_panel_pms(BAR_W, BAR_H, 0)
                glow_rect = QRectF(cur_left, BAR_Y, cur_w, cur_h)
                dpr_pm = bar_base.devicePixelRatio()
                cap_log = PAD + RADIUS + 12
                full_h_log = BAR_H + PAD * 2
                cap_src = cap_log * dpr_pm
                mid_src_w = (BAR_W + PAD * 2 - 2 * cap_log) * dpr_pm
                src_h = full_h_log * dpr_pm
                dest_y = BAR_Y - PAD
                total_dest_w = cur_w + PAD * 2
                draw_cap = min(float(cap_log), total_dest_w / 2.0)
                mid_dest_w = max(0.0, total_dest_w - 2.0 * draw_cap)
                src_cap_used = draw_cap * dpr_pm

                def _draw_3slice(pm: QPixmap):
                    p.drawPixmap(QRectF(cur_left - PAD, dest_y, draw_cap, full_h_log), pm, QRectF(0, 0, src_cap_used, src_h))
                    if mid_dest_w > 0.5:
                        p.drawPixmap(QRectF(cur_left - PAD + draw_cap, dest_y, mid_dest_w, full_h_log), pm, QRectF(cap_src, 0, mid_src_w, src_h))
                    p.drawPixmap(QRectF(cur_left - PAD + total_dest_w - draw_cap, dest_y, draw_cap, full_h_log), pm, QRectF(pm.width() - src_cap_used, 0, src_cap_used, src_h))

                p.save()
                g_alpha = min(1.0, stretch_e * 1.45)
                p.setOpacity(g_alpha)
                _draw_3slice(bar_base)
                p.setOpacity(g_alpha * breath)
                _draw_3slice(bar_aura)
                p.restore()

                if self._bar_snapshot is not None:
                    p.save()
                    clip_path = QPainterPath()
                    clip_path.addRoundedRect(glow_rect.adjusted(2, 1, -2, -1), RADIUS - 1, RADIUS - 1)
                    p.setClipPath(clip_path)
                    p.setOpacity(min(1.0, stretch_e * 2.1))
                    p.drawPixmap(PAD, BAR_Y, self._bar_snapshot)
                    p.restore()

            # Stage 1: Orb gently shrinks from EXACT 96/dpr (0px jump!) -> icon_match_sz with smoothstep S-curve
            if self._orb_pm is not None:
                shrink_t = min(1.0, u_clamp / 0.36)
                shrink_e = shrink_t * shrink_t * (3.0 - 2.0 * shrink_t)  # zero sudden pop at frame 0!
                orb_draw_sz = orb_exact_sz + (icon_match_sz - orb_exact_sz) * shrink_e
                if u_clamp < 0.32:
                    orb_alpha = 1.0
                else:
                    orb_alpha = max(0.0, 1.0 - (u_clamp - 0.32) / 0.24)
                if orb_alpha > 0.01:
                    p.save()
                    p.setOpacity(orb_alpha)
                    target_r = QRectF(anchor_x - orb_draw_sz / 2.0, anchor_y - orb_draw_sz / 2.0, orb_draw_sz, orb_draw_sz)
                    p.drawPixmap(target_r, self._orb_pm, QRectF(0, 0, self._orb_pm.width(), self._orb_pm.height()))
                    p.restore()
        else:
            bar_base, bar_aura = self._get_panel_pms(BAR_W, BAR_H, 0)
            p.drawPixmap(0, BAR_Y - PAD, bar_base)
            p.setOpacity(breath)
            p.drawPixmap(0, BAR_Y - PAD, bar_aura)
            p.setOpacity(1.0)

        # ── 2. Separated Floating Drawer + Seamless Pointer Tail ("甩鼻涕" Elastic Launch!) ──
        if self._drawer_anim_active and self._drawer_snapshot is not None:
            # Elastic liquid whip curve anchored right above the clicked ☑ / 💬 icon!
            u = self._drawer_anim_prog
            tx = self._tail_x
            anchor_x = PAD + tx
            dy = self._drawer_top_y()
            anchor_y = dy + self.drawer_h + TAIL_H

            # Height shoots up fast, width blooms slightly after -> authentic "甩上去、从小到大" feel!
            u_raw = max(0.0, u)
            if self._drawer_anim_closing:
                # Suck right back into the icon cleanly
                sy = max(0.02, u_raw ** 0.85)
                sx = max(0.02, u_raw ** 1.15)
                skew = (1.0 - min(1.0, u_raw)) * 0.08 * (1.0 if tx < DRAWER_W / 2 else -1.0)
                alpha = max(0.0, min(1.0, u_raw * 1.6))
            else:
                # Elastic whip upward (u comes from OutBack, can overshoot ~1.07!)
                sy = max(0.04, u_raw)
                # Horizontal lags slightly behind vertical for stretchy jelly feel
                sx_base = 1.0 - (1.0 - min(1.0, u_raw * 0.92)) ** 2.4
                sx_over = max(0.0, (u_raw - 1.0) * 0.65)
                sx = max(0.06, sx_base + sx_over)
                decay = math.sin(min(1.0, u_raw) * math.pi)
                skew = decay * 0.075 * (1.0 if tx < DRAWER_W / 2 else -1.0)
                alpha = max(0.0, min(1.0, u_raw * 2.2))

            p.save()
            p.translate(anchor_x, anchor_y)
            p.shear(skew, 0.0)
            p.scale(sx, sy)
            p.translate(-anchor_x, -anchor_y)
            p.setOpacity(alpha)

            d_base, d_aura = self._get_panel_pms(DRAWER_W, self.drawer_h, int(round(tx)))
            p.drawPixmap(0, dy - PAD, d_base)
            p.setOpacity(alpha * breath)
            p.drawPixmap(0, dy - PAD, d_aura)
            p.setOpacity(alpha)
            p.drawPixmap(PAD, dy, self._drawer_snapshot)
            p.restore()

        elif self.state == "drawer":
            dy = self._drawer_top_y()
            d_base, d_aura = self._get_panel_pms(DRAWER_W, self.drawer_h, int(round(self._tail_x)))
            p.drawPixmap(0, dy - PAD, d_base)
            p.setOpacity(breath)
            p.drawPixmap(0, dy - PAD, d_aura)
            p.setOpacity(1.0)

    # ── Native Dragging (Single OS Window = 120Hz Zero-Lag!) ──
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            pos = e.position().toPoint()
            in_bar = self.bar_widget.geometry().contains(pos)
            in_head = self.drawer_widget.isVisible() and QRect(PAD, self._drawer_top_y(), DRAWER_W, 42).contains(pos)
            if in_bar or in_head:
                self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag_offset)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag_offset = None
        super().mouseReleaseEvent(e)

    def _logo_center_x(self) -> float:
        if self.logo_btn.width() > 0 and self.logo_btn.x() > 0:
            return float(self.logo_btn.x() + self.logo_btn.width() / 2.0)
        return 68.0

    def _get_orb_pixmap(self) -> QPixmap:
        badge = int(self.badge_lbl.text()) if self.badge_lbl.isVisible() and self.badge_lbl.text().isdigit() else 0
        if self._orb_pm is None or self._orb_badge_cached != badge:
            self._orb_badge_cached = badge
            img = render_orb_rgba(size=96, badge_count=badge, glow_phase=0.65)
            self._orb_pm = _pil_to_qpixmap(img)
        return self._orb_pm

    def _grab_bar_snapshot(self) -> QPixmap:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pm = QPixmap(QSize(BAR_W, BAR_H) * dpr)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        was_vis = self.bar_widget.isVisible()
        self.bar_widget.show()
        if self.bar_widget.layout():
            self.bar_widget.layout().activate()
        self._place_badge()
        self.bar_widget.render(pm, flags=QWidget.RenderFlag.DrawChildren)
        if not was_vis:
            self.bar_widget.hide()
        return pm

    # ── Orb ↔ Bar ↔ Drawer Whip Animations ──
    def _on_orb_clicked(self, ox: int, oy: int):
        self._open_from_orb(ox, oy, open_setup=not self.cfg.get("configured"))

    def _open_from_orb(self, ox: int, oy: int, open_setup: bool = False):
        if self._bar_anim_active or self.state != "orb":
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        orb_log_x = ox / dpr
        orb_log_y = oy / dpr
        orb_log_half = (96.0 / dpr) / 2.0
        orb_cx = orb_log_x + orb_log_half
        orb_cy = orb_log_y + orb_log_half

        self._drawer_anim_active = False
        self._drawer_anim_closing = False
        self._position_widgets()
        self._bar_snapshot = self._grab_bar_snapshot()
        self._get_orb_pixmap()

        logo_cx = PAD + self._logo_center_x()
        screen_obj = QApplication.screenAt(QPoint(int(round(orb_cx)), int(round(orb_cy)))) or QApplication.primaryScreen()
        scr = screen_obj.availableGeometry()
        min_wx = scr.left() + 8 - PAD
        max_wx = scr.right() - PAD - BAR_W - 8
        win_x = int(round(max(min_wx, min(orb_cx - logo_cx, max_wx))))
        min_wy = scr.top() + 8 - BAR_Y
        max_wy = scr.bottom() - BAR_Y - BAR_H - 8
        win_y = int(round(max(min_wy, min(orb_cy - (BAR_Y + BAR_H / 2.0), max_wy))))
        self.move(win_x, win_y)

        self.state = "bar"
        self.drawer_widget.hide()
        self.bar_widget.hide()
        self._bar_anim_active = True
        self._bar_anim_closing = False
        self._bar_anim_prog = 0.0
        self.show()
        self.raise_()
        if self._capture_excluded() and not self._exclude_ok:
            self._exclude_ok = _exclude_from_capture(self, True)
        elif not self._capture_excluded():
            _exclude_from_capture(self, False)
        # Paint frame 0 directly (NO re-entrant processEvents!), then hide Orb asynchronously via WM_WAKE (<1ms)
        self.repaint()
        if hasattr(self, "orb") and self.orb:
            self.orb.hide()

        anim = QVariantAnimation(self)
        anim.setDuration(420)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.Linear))  # per-stage curves handled inside paintEvent!

        def _upd(val):
            self._bar_anim_prog = float(val)
            self.update()

        def _done():
            self._bar_anim_active = False
            self._bar_anim_prog = 1.0
            self._bar_snapshot = None
            self.bar_widget.show()
            self._place_badge()
            if self.strip_visible:
                self.strip_widget.show()
            self.update()
            if open_setup:
                self.open_setup_modal(True)

        anim.valueChanged.connect(_upd)
        anim.finished.connect(_done)
        self._bar_anim = anim
        anim.start()

    def collapse_to_orb(self):
        if self.state == "drawer":
            self._collapse_drawer_then(self._do_collapse_to_orb)
        else:
            self._do_collapse_to_orb()

    def _do_collapse_to_orb(self):
        # Grab crisp snapshot of current bar BEFORE hiding live widgets so components retract smoothly inside!
        self._bar_snapshot = self._grab_bar_snapshot()
        self._get_orb_pixmap()
        self.strip_widget.hide()
        self.bar_widget.hide()
        self._bar_anim_active = True
        self._bar_anim_closing = True
        self._bar_anim_prog = 1.0

        anim = QVariantAnimation(self)
        anim.setDuration(340)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.Linear))  # exact symmetric reverse staging!

        def _upd(val):
            self._bar_anim_prog = float(val)
            self.update()

        def _done():
            self._bar_anim_active = False
            self._bar_snapshot = None
            dpr = max(1.0, float(self.devicePixelRatioF()))
            logo_cx = PAD + self._logo_center_x()
            orb_half = (96.0 / dpr) / 2.0
            ox = int(round((self.x() + logo_cx - orb_half) * dpr))
            oy = int(round((self.y() + BAR_Y + BAR_H / 2.0 - orb_half) * dpr))
            if self.orb:
                self.orb.show_at(ox, oy)
            self.state = "orb"
            self.hide()

        anim.valueChanged.connect(_upd)
        anim.finished.connect(_done)
        self._bar_anim = anim
        anim.start()

    def toggle_drawer(self, mode: str):
        if self.state == "drawer" and self.drawer_mode == mode:
            self.collapse_drawer()
            return
        self._update_mode_buttons(mode)
        target_tx = self._btn_center_x(mode)

        if self.state == "drawer":
            # Already open: smoothly glide tail + subtle elastic micro-hop while switching content!
            self.drawer_mode = mode
            self._render_drawer()
            self._animate_tail_to(target_tx)
            return

        # Closed -> Open: "甩鼻涕一样甩上去，从小到大！"
        # If capsule bar sits very near the top edge of the screen, gently ensure drawer fits on-screen
        scr = (QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()).availableGeometry()
        dt_global = self.y() + self._drawer_top_y()
        if dt_global < scr.top() + 8:
            self.move(self.x(), self.y() + (scr.top() + 8 - dt_global))

        self.drawer_mode = mode
        self._tail_x = target_tx
        self._tail_target_x = target_tx
        self._drawer_snapshot = None
        self._position_widgets()
        self._render_drawer()
        # Activate layouts directly (NO re-entrant QApplication.processEvents() inside Qt slot!)
        if self.scroll_inner.layout():
            self.scroll_inner.layout().activate()
        if self.drawer_widget.layout():
            self.drawer_widget.layout().activate()

        # Pre-warm pixmap and capture crisp snapshot of drawer content
        self._get_panel_pms(DRAWER_W, self.drawer_h, int(round(target_tx)))
        self._drawer_snapshot = self._grab_drawer_snapshot()
        self.drawer_widget.hide()

        self.state = "drawer"
        self._drawer_anim_active = True
        self._drawer_anim_closing = False
        self._drawer_anim_prog = 0.03

        anim = QVariantAnimation(self)
        anim.setDuration(320)
        anim.setStartValue(0.03)
        anim.setEndValue(1.0)
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(1.42)
        anim.setEasingCurve(curve)

        def _upd(val):
            self._drawer_anim_prog = float(val)
            self.update()

        def _done():
            self._drawer_anim_active = False
            self._drawer_anim_prog = 1.0
            self.drawer_widget.show()
            if self.drawer_mode == "chat":
                self._scroll_to_bottom()
            self.update()

        anim.valueChanged.connect(_upd)
        anim.finished.connect(_done)
        self._drawer_anim = anim
        anim.start()

    def collapse_drawer(self):
        self._collapse_drawer_then(None)

    def _collapse_drawer_then(self, after_cb):
        if self.state != "drawer":
            if after_cb:
                after_cb()
            return
        self._update_mode_buttons(None)
        self._drawer_snapshot = self._grab_drawer_snapshot()
        self.drawer_widget.hide()
        self._drawer_anim_active = True
        self._drawer_anim_closing = True
        self._drawer_anim_prog = 1.0

        anim = QVariantAnimation(self)
        anim.setDuration(220)
        anim.setStartValue(1.0)
        anim.setEndValue(0.02)
        curve = QEasingCurve(QEasingCurve.Type.InBack)
        curve.setOvershoot(1.15)
        anim.setEasingCurve(curve)

        def _upd(val):
            self._drawer_anim_prog = float(val)
            self.update()

        def _done():
            self._drawer_anim_active = False
            self._drawer_snapshot = None
            self.drawer_mode = None
            self.state = "bar"
            self.update()
            if after_cb:
                after_cb()

        anim.valueChanged.connect(_upd)
        anim.finished.connect(_done)
        self._drawer_anim = anim
        anim.start()

    def _animate_tail_to(self, target_tx: float):
        start_tx = self._tail_x
        self._tail_target_x = target_tx
        # Pre-warm end frame
        self._get_panel_pms(DRAWER_W, self.drawer_h, int(round(target_tx)))
        anim = QVariantAnimation(self)
        anim.setDuration(170)
        anim.setStartValue(start_tx)
        anim.setEndValue(target_tx)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _upd(val):
            self._tail_x = float(val)
            self.update()

        anim.valueChanged.connect(_upd)
        self._tail_anim = anim
        anim.start()

    def _grab_drawer_snapshot(self) -> QPixmap:
        pm = QPixmap(QSize(DRAWER_W, self.drawer_h) * self._dpr)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(self._dpr)
        was_vis = self.drawer_widget.isVisible()
        self.drawer_widget.show()
        self.drawer_widget.render(pm, flags=QWidget.RenderFlag.DrawChildren)
        if not was_vis:
            self.drawer_widget.hide()
        return pm

    def _update_mode_buttons(self, mode):
        self.btn_tasks.setChecked(mode == "tasks")
        self.btn_chat.setChecked(mode == "chat")
        self._style_sq_btn(self.btn_tasks, mode == "tasks")
        self._style_sq_btn(self.btn_chat, mode == "chat")
        self.btn_tasks.setIcon(_make_svg_icon("tasks", "#7ee8fa" if mode == "tasks" else "#9ec4d8", 16))
        self.btn_chat.setIcon(_make_svg_icon("chat", "#7ee8fa" if mode == "chat" else "#9ec4d8", 16))

    def _toggle_tall(self):
        self.drawer_tall = not self.drawer_tall
        self.tall_btn.setText("矮" if self.drawer_tall else "高")
        self.drawer_h = DRAWER_H_TALL if self.drawer_tall else DRAWER_H_NORMAL
        self._position_widgets()
        self.update()

    # ── Render Drawer Contents ──
    def _clear_layout_recursive(self, lay):
        if lay is None:
            return
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            else:
                sub = item.layout()
                if sub is not None:
                    self._clear_layout_recursive(sub)
                    sub.deleteLater()

    def _clear_body(self):
        self._clear_layout_recursive(self.body_lay)

    def _clear_foot(self):
        self._clear_layout_recursive(self.foot_lay)

    def _render_drawer(self):
        try:
            self._clear_body()
            self._clear_foot()

            if self.drawer_mode == "tasks":
                self.tabs_wrap.show()
                self.my_exp_btn.hide()
                self.clear_chat_btn.hide()
                self.filter_wrap.setVisible(self.task_subtab == "tasks")
                self.drawer_title_lbl.setText("Autonomous Agent Tasks")
                if self.task_subtab == "tasks":
                    self._render_tasks_list()
                else:
                    self._render_reminders_list()
            elif self.drawer_mode == "chat":
                self.tabs_wrap.hide()
                self.filter_wrap.hide()
                self.my_exp_btn.show()
                self.clear_chat_btn.show()
                self.drawer_title_lbl.setText(f"AI 助手 · {self.cfg.get('platform', 'SHEIN')}")
                self._render_chat_list()
        except Exception:
            try:
                with open(APP_DIR / "client_debug.log", "a", encoding="utf-8") as lf:
                    lf.write("[_render_drawer] " + traceback.format_exc() + "\n")
            except Exception:
                pass

    def _render_tasks_list(self):
        plat = (self.cfg.get("platform") or "").upper()
        shown = []
        for t in self.cached_tasks:
            if self.task_filter == "todo" and t.get("status") not in ("pending", "accepted", "in_progress"):
                continue
            if self.task_filter == "plat" and (t.get("platform") or "").upper() != plat:
                continue
            shown.append(t)

        if not shown:
            empty = QLabel("当前筛选暂无任务")
            empty.setStyleSheet("color:#8ea3b5; padding:16px;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.body_lay.addWidget(empty)
        else:
            prio_col = {"P0": "#fb7185", "P1": "#fbbf24", "P2": "#67e8f9"}
            for t in shown:
                card = QFrame()
                card.setObjectName("taskCard")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(11, 8, 11, 8)
                cl.setSpacing(4)

                top = QHBoxLayout()
                top.setSpacing(6)
                pc = prio_col.get(t.get("priority", "P1"), "#67e8f9")
                title = QLabel(f'<span style="color:{pc};font-weight:700;">[{t.get("priority","P1")}]</span> <b>{self._esc(t.get("title",""))}</b>')
                title.setWordWrap(True)
                title.setStyleSheet("font-size:12px; color:#ebf3f9; background:transparent; border:none;")
                top.addWidget(title, 1)

                st = t.get("status")
                tid = t["id"]
                if st == "pending":
                    b_acc = QPushButton("接受")
                    b_acc.setObjectName("acceptBtn")
                    b_acc.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_acc.clicked.connect(lambda _, i=tid: self._set_task_status(i, "accepted"))
                    b_dec = QPushButton("拒绝")
                    b_dec.setObjectName("declineBtn")
                    b_dec.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_dec.clicked.connect(lambda _, i=tid: self._decline_task(i))
                    top.addWidget(b_acc)
                    top.addWidget(b_dec)
                elif st in ("accepted", "in_progress"):
                    b_done = QPushButton("✓ 完成")
                    b_done.setObjectName("cyanBtn")
                    b_done.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_done.clicked.connect(lambda _, i=tid: self._complete_task(i))
                    top.addWidget(b_done)
                elif st == "done":
                    lbl_ok = QLabel("✅ 已完成")
                    lbl_ok.setStyleSheet("color:#6ee7b7; font-size:11px; font-weight:700; border:none; background:transparent;")
                    b_rev = QPushButton("14天复盘")
                    b_rev.setObjectName("ghostBtn")
                    b_rev.clicked.connect(lambda _, tt=t: self._review_14d(tt))
                    top.addWidget(lbl_ok)
                    top.addWidget(b_rev)
                elif st == "declined":
                    lbl_no = QLabel("已拒")
                    lbl_no.setStyleSheet("color:#fda4af; font-size:11px; border:none; background:transparent;")
                    top.addWidget(lbl_no)

                b_cp = QPushButton("复制")
                b_cp.setObjectName("ghostBtn")
                b_cp.clicked.connect(lambda _, tt=t: self._copy_task(tt))
                top.addWidget(b_cp)
                cl.addLayout(top)

                meta_lines = []
                if t.get("store_name"):
                    meta_lines.append(f'<span style="color:#7ee8fa;"><b>平台/店铺：</b>{self._esc(t.get("platform"))} · {self._esc(t.get("store_name"))}</span>')
                for k, label in [("mechanism", "手段"), ("rule_redline", "红线"), ("exec_window", "时间"), ("backend_path", "路径"), ("acceptance", "验收")]:
                    if t.get(k):
                        meta_lines.append(f'<b>{label}：</b>{self._esc(t.get(k))}')
                if t.get("result_note"):
                    meta_lines.append(f'<span style="color:#6ee7b7;"><b>完成说明：</b>{self._esc(t.get("result_note"))}</span>')
                if meta_lines:
                    ml = QLabel("<br/>".join(meta_lines))
                    ml.setWordWrap(True)
                    ml.setStyleSheet("color:#9cb0c1; font-size:11px; line-height:1.4; border:none; background:transparent;")
                    cl.addWidget(ml)

                atts = t.get("attachments") or []
                if atts:
                    ar = QHBoxLayout()
                    ar.setSpacing(6)
                    for idx, a in enumerate(atts):
                        is_csv = bool(re.search(r"\.csv($|\?)", str(a), re.I))
                        if not is_csv:
                            tbtn = self._make_thumb_widget(str(a), 54)
                            if tbtn is not None:
                                ar.addWidget(tbtn)
                        ba = QPushButton(f"{'📄 CSV表' if is_csv else '📎 成品图'}{idx+1}")
                        ba.setObjectName("attBtn")
                        ba.setCursor(Qt.CursorShape.PointingHandCursor)
                        ba.clicked.connect(lambda _, p=a: self._open_asset(p, select=False))
                        bd = QPushButton("📂 目录")
                        bd.setObjectName("ghostBtn")
                        bd.setCursor(Qt.CursorShape.PointingHandCursor)
                        bd.clicked.connect(lambda _, p=a: self._open_asset(p, select=True))
                        ar.addWidget(ba)
                        ar.addWidget(bd)
                    ar.addStretch()
                    cl.addLayout(ar)
                self.body_lay.addWidget(card)

        self.body_lay.addStretch()
        self.man_inp = QLineEdit()
        self.man_inp.setPlaceholderText("+ 人工补充今日任务（如：联系买手推3条链接）")
        self.man_inp.returnPressed.connect(self._add_manual_task)
        b_add = QPushButton("添加")
        b_add.setObjectName("cyanBtn")
        b_add.clicked.connect(self._add_manual_task)
        self.foot_lay.addWidget(self.man_inp, 1)
        self.foot_lay.addWidget(b_add)

    def _render_reminders_list(self):
        if not self.cached_rems:
            empty = QLabel("暂无定时提醒")
            empty.setStyleSheet("color:#8ea3b5; padding:16px;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.body_lay.addWidget(empty)
        else:
            for r in self.cached_rems:
                due = r.get("status") == "triggered"
                card = QFrame()
                card.setObjectName("taskCardDue" if due else "taskCard")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(11, 8, 11, 8)
                cl.setSpacing(3)
                top = QHBoxLayout()
                prefix = "🔔 [已到期] " if due else "⏰ "
                lbl = QLabel(f'<b>{prefix}{self._esc(r.get("remind_at",""))} · {self._esc(r.get("title",""))}</b>')
                lbl.setWordWrap(True)
                lbl.setStyleSheet("font-size:12px; color:#f0f7fc; border:none; background:transparent;")
                top.addWidget(lbl, 1)
                rid = r["id"]
                if r.get("status") in ("scheduled", "triggered"):
                    b_cv = QPushButton("转今日任务")
                    b_cv.setObjectName("acceptBtn")
                    b_cv.clicked.connect(lambda _, i=rid: self._convert_rem(i))
                    top.addWidget(b_cv)
                if due:
                    b_dm = QPushButton("知道了")
                    b_dm.setObjectName("ghostBtn")
                    b_dm.clicked.connect(lambda _, i=rid: self._dismiss_rem(i))
                    top.addWidget(b_dm)
                elif r.get("status") == "converted_to_task":
                    s_lbl = QLabel("已转")
                    s_lbl.setStyleSheet("color:#8ea3b5; font-size:11px; border:none; background:transparent;")
                    top.addWidget(s_lbl)
                cl.addLayout(top)
                if r.get("detail"):
                    det = QLabel(self._esc(r["detail"]))
                    det.setWordWrap(True)
                    det.setStyleSheet("color:#9cb0c1; font-size:11px; border:none; background:transparent;")
                    cl.addWidget(det)
                self.body_lay.addWidget(card)
        self.body_lay.addStretch()

        self.rem_inp = QLineEdit()
        self.rem_inp.setPlaceholderText("+ 新增未来定时提醒...")
        self.rem_inp.returnPressed.connect(self._add_manual_rem)
        b_add = QPushButton("设为提醒")
        b_add.setObjectName("acceptBtn")
        b_add.clicked.connect(self._add_manual_rem)
        self.foot_lay.addWidget(self.rem_inp, 1)
        self.foot_lay.addWidget(b_add)

    def _render_chat_list(self):
        for m in self.chat_msgs:
            is_user = m.get("role") == "user"
            row = QHBoxLayout()
            bubble = QFrame()
            bubble.setObjectName("msgUser" if is_user else "msgAi")
            bubble.setMaximumWidth(610)
            bl = QVBoxLayout(bubble)
            bl.setContentsMargins(10, 7, 10, 7)
            bl.setSpacing(5)
            txt = QLabel(_fmt_md(m.get("text", "")))
            txt.setWordWrap(True)
            txt.setMaximumWidth(560)
            txt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            txt.setStyleSheet("font-size:12px; color:#eaf2f8; border:none; background:transparent;")
            # Prevent short multi-char messages from squishing into overly narrow wrapped columns
            plain_len = len(str(m.get("text", "")).replace("\n", " "))
            if 18 <= plain_len <= 120:
                txt.setMinimumWidth(min(420, max(220, int(plain_len * 7.2))))
            bl.addWidget(txt)
            if m.get("imgUrl"):
                tbtn = self._make_thumb_widget(str(m["imgUrl"]), 116)
                if tbtn is not None:
                    bl.addWidget(tbtn, alignment=Qt.AlignmentFlag.AlignLeft)
                ir = QHBoxLayout()
                ba = QPushButton("📎 打开成品图")
                ba.setObjectName("attBtn")
                ba.clicked.connect(lambda _, p=m["imgUrl"]: self._open_asset(p, select=False))
                bd = QPushButton("📂 打开目录")
                bd.setObjectName("ghostBtn")
                bd.clicked.connect(lambda _, p=m["imgUrl"]: self._open_asset(p, select=True))
                ir.addWidget(ba)
                ir.addWidget(bd)
                ir.addStretch()
                bl.addLayout(ir)
            if m.get("exp"):
                ex_data = m["exp"]
                ex = QFrame()
                ex.setObjectName("expNote")
                el = QHBoxLayout(ex)
                el.setContentsMargins(7, 4, 7, 4)
                el.setSpacing(6)
                kind_lbl = "📌 硬经验已入个人库" if ex_data.get("exp_kind") == "hard" else "✨ 软经验已提炼"
                conf_s = f" ⚠️冲突：{ex_data['conflict_note']}" if ex_data.get("conflict_note") else ""
                e_lbl = QLabel(f'{kind_lbl}：[{self._esc(ex_data.get("platform",""))}] {self._esc(ex_data.get("rule_text",""))}{self._esc(conf_s)}')
                e_lbl.setWordWrap(True)
                e_lbl.setStyleSheet("color:#fde047; font-size:11px; border:none; background:transparent;")
                el.addWidget(e_lbl, 1)
                if ex_data.get("id") and (ex_data.get("scope") or "personal") == "personal" and not ex_data.get("_revoked"):
                    b_rev = QPushButton("✕ 撤销")
                    b_rev.setObjectName("ghostBtn")
                    b_rev.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_rev.clicked.connect(lambda _, eid=ex_data["id"], msg_ref=m: self._revoke_exp(eid, msg_ref))
                    el.addWidget(b_rev)
                bl.addWidget(ex)

            if is_user:
                row.addStretch()
                row.addWidget(bubble)
            else:
                row.addWidget(bubble)
                row.addStretch()
            self.body_lay.addLayout(row)
        self.body_lay.addStretch()

        lbl_img = QLabel("🎨 生图模型：")
        lbl_img.setStyleSheet("color:#8ea3b5; font-size:11px;")
        self.foot_lay.addWidget(lbl_img)
        img_cb = QComboBox()
        img_cb.setMinimumWidth(190)
        if self.img_models:
            for im in self.img_models:
                img_cb.addItem(im["name"], im["id"])
            idx = img_cb.findData(self.selected_img_model_id)
            if idx >= 0:
                img_cb.setCurrentIndex(idx)
        else:
            img_cb.addItem("未配置生图模型", None)
        img_cb.currentIndexChanged.connect(lambda _: self._on_img_model_changed(img_cb.currentData()))
        self.foot_lay.addWidget(img_cb)
        self.foot_lay.addStretch()
        QTimer.singleShot(20, self._scroll_to_bottom)

    def _scroll_to_bottom(self):
        sb = self.scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    # ── Actions / Helpers ──
    def _esc(self, s) -> str:
        return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

    def _headers(self):
        return {"X-Access-Code": self.cfg["access_code"]} if self.cfg.get("access_code") else {}

    def _set_subtab(self, sub: str):
        self.task_subtab = sub
        self.tab_tasks.setChecked(sub == "tasks")
        self.tab_rems.setChecked(sub == "reminders")
        self._render_drawer()

    def _set_filter(self, key: str):
        self.task_filter = key
        for k, b in self.fp_btns.items():
            b.setChecked(k == key)
        self._render_drawer()

    def _load_chat_history(self) -> list:
        default = [{"role": "ai", "text": "已连接 NAS（零本地 Key）。点「▶ 巡检」扫描当前店铺，输入 `@经验 内容` 可直接写入硬经验，或正常对话自动提炼软经验。"}]
        try:
            if CHAT_HISTORY_PATH.exists():
                data = json.loads(CHAT_HISTORY_PATH.read_text(encoding="utf-8"))
                if isinstance(data, list) and data:
                    return data[-40:]
        except Exception:
            pass
        return default

    def _save_chat_history(self):
        try:
            CHAT_HISTORY_PATH.write_text(json.dumps(self.chat_msgs[-40:], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _clear_chat(self):
        self.chat_msgs = [{"role": "ai", "text": f"已开启新对话（当前平台：{self.cfg.get('platform','SHEIN')}）。输入 `@经验 内容` 可直接写入硬经验。"}]
        self.pending_img_b64 = None
        self.pending_img_name = ""
        self._save_chat_history()
        self._render_drawer()

    def _make_thumb_widget(self, asset_key: str, box_size: int = 96):
        """Show cached rounded thumbnail immediately, or fetch asynchronously without blocking UI."""
        if asset_key in self._thumb_cache:
            pm = self._thumb_cache[asset_key]
            btn = QPushButton()
            btn.setFixedSize(box_size, box_size)
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(box_size - 4, box_size - 4))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip("点击查看大图")
            btn.setStyleSheet("QPushButton { background:#0e1720; border:1px solid rgba(78,204,230,0.40); border-radius:6px; padding:2px; } QPushButton:hover { border-color:#7ee8fa; }")
            btn.clicked.connect(lambda _, p=asset_key: self._open_asset(p, select=False))
            return btn
        if asset_key not in self._thumb_fetching:
            self._thumb_fetching.add(asset_key)

            def _fetch(k=asset_key):
                p = self._download_asset(k)
                if p and p.exists():
                    self.sig.thumb_ready.emit(k, str(p))

            threading.Thread(target=_fetch, daemon=True).start()
        return None

    def _on_thumb_ready(self, asset_key: str, local_path: str):
        pm = QPixmap(local_path)
        if not pm.isNull():
            self._thumb_cache[asset_key] = pm.scaled(120, 120, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if self.state == "drawer" and not self._drawer_anim_active and not self._bar_anim_active:
                self._render_drawer()

    def _revoke_exp(self, eid: int, msg_ref: dict):
        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    r = c.delete(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/experiences/mine/{eid}",
                        params={"operator": self.cfg["operator"]},
                        headers=self._headers(),
                    )
                if r.status_code == 200:
                    self.sig.toast_sig.emit("🗑️ 已撤销该条个人经验", 2500)
                else:
                    self.sig.toast_sig.emit("⚠️ 无法撤销（仅本人个人经验可撤销）", 2800)
            except Exception as e:
                self.sig.toast_sig.emit(f"⚠️ 撤销失败：{e}", 2800)

        if msg_ref and msg_ref.get("exp"):
            msg_ref["exp"]["_revoked"] = True
            msg_ref["exp"]["rule_text"] = "[已撤销] " + msg_ref["exp"].get("rule_text", "")
            self._save_chat_history()
            if self.state == "drawer" and self.drawer_mode == "chat":
                self._render_drawer()
        threading.Thread(target=_w, daemon=True).start()

    def _open_my_exps(self):
        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    r = c.get(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/experiences/mine",
                        params={"operator": self.cfg["operator"], "platform": self.cfg["platform"]},
                        headers=self._headers(),
                    )
                if r.status_code == 200:
                    self.sig.my_exps_ready.emit(r.json().get("experiences") or [])
            except Exception:
                self.sig.toast_sig.emit("⚠️ 拉取经验库失败", 2500)

        threading.Thread(target=_w, daemon=True).start()

    def _show_my_exps_dialog(self, exps: list):
        dlg = DarkDialog(
            self,
            f"📚 生效经验库 ({self.cfg.get('platform','SHEIN')})",
            "个人经验可直接删除；公司共享红线由老板维护。聊天框输入 `@经验 内容` 可直接写入硬经验。",
            ok_text="关闭",
            allow_cancel=False,
        )
        dlg.setFixedWidth(520)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFixedHeight(280)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(2, 2, 2, 2)
        bl.setSpacing(6)
        if not exps:
            bl.addWidget(QLabel("当前平台暂无生效经验"))
        for e in exps:
            row = QFrame()
            row.setObjectName("taskCard")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(9, 6, 9, 6)
            sc_tag = "🏢公司" if (e.get("scope") or "company") == "company" else "👤个人"
            kd_tag = "📌硬" if (e.get("exp_kind") or "soft") == "hard" else "✨软"
            lbl = QLabel(f"<b>[{sc_tag}·{kd_tag}·{self._esc(e.get('platform',''))}]</b> {self._esc(e.get('rule_text',''))}")
            lbl.setWordWrap(True)
            lbl.setStyleSheet("font-size:11.5px; color:#eaf2f8; border:none; background:transparent;")
            rl.addWidget(lbl, 1)
            if (e.get("scope") or "company") == "personal" and e.get("source_operator") == self.cfg.get("operator"):
                b_del = QPushButton("删除")
                b_del.setObjectName("declineBtn")
                def _rm(_, eid=e["id"], card=row):
                    card.hide()
                    self._revoke_exp(eid, {})
                b_del.clicked.connect(_rm)
                rl.addWidget(b_del)
            bl.addWidget(row)
        bl.addStretch()
        sc.setWidget(box)
        dlg.content_lay.addWidget(sc)
        dlg.exec()

    def _refresh_conn_dot(self):
        col = "#f43f5e" if self._auth_error else ("#22c55e" if self._online else "#64748b")
        self.conn_dot.setStyleSheet(f"QPushButton {{ background:{col}; border:none; border-radius:4px; }}")
        st = "已连接 NAS" if self._online else ("接入码错误" if self._auth_error else "未连接 NAS")
        self.conn_dot.setToolTip(f"{st} · {self.cfg.get('operator','')} · {self.cfg.get('nas_url','')}（点击配置）")

    def _mode_badge(self, t: dict) -> str:
        m = (t.get("launch_mode") or "browser").lower()
        if m == "ziniao":
            return "紫鸟"
        if m == "vps":
            return "VPS"
        return "无痕" if t.get("incognito") else "浏览器"

    def _active_target(self) -> dict:
        data = self.plat_cb.currentData() if hasattr(self, "plat_cb") else None
        if isinstance(data, dict) and data.get("kind") == "target":
            tid = data.get("id")
            for t in (self.cached_targets or []):
                if t.get("id") == tid:
                    merged = dict(t)
                    local_paths = self.cfg.get("local_rdp_paths") or {}
                    merged["local_rdp_path"] = local_paths.get(str(tid), "")
                    return merged
        return {}

    def _fill_platforms(self):
        plats = self.cfg.get("cached_platforms") or DEFAULT_PLATFORMS
        targets = self.cached_targets if hasattr(self, "cached_targets") else (self.cfg.get("cached_targets") or [])
        saved_tid = self.cfg.get("last_target_id")
        cur_plat = self.cfg.get("platform") or plats[0]

        self.plat_cb.blockSignals(True)
        self.plat_cb.clear()
        selected_idx = -1
        plan_targets = [t for t in targets if t.get("in_plan")]
        if targets:
            if plan_targets:
                self.plat_cb.addItem(f"🗓 按计划批量巡检 ({len(plan_targets)}店)", {"kind": "batch_plan"})
                if saved_tid == "batch_plan":
                    selected_idx = self.plat_cb.count() - 1
            for t in targets:
                badge = self._mode_badge(t)
                label = f"{t.get('name')} · {t.get('platform')} ({badge})"
                self.plat_cb.addItem(label, {"kind": "target", "id": t.get("id"), "platform": t.get("platform")})
                if saved_tid and t.get("id") == saved_tid:
                    selected_idx = self.plat_cb.count() - 1
        else:
            self.plat_cb.addItem("请先添加店铺...", {"kind": "manage"})
            selected_idx = 0
        self.plat_cb.insertSeparator(self.plat_cb.count())
        self.plat_cb.addItem("⚙ 管理店铺 / 巡检目标...", {"kind": "manage"})
        self.plat_cb.addItem("🗓 本地巡检计划...", {"kind": "plan"})
        if selected_idx >= 0:
            self.plat_cb.setCurrentIndex(selected_idx)
        elif self.plat_cb.count() > 0:
            self.plat_cb.setCurrentIndex(0)
        self.plat_cb.blockSignals(False)

    def _on_target_combo_changed(self, _idx: int):
        data = self.plat_cb.currentData()
        if not isinstance(data, dict):
            return
        if data.get("kind") == "manage":
            self._fill_platforms()
            self.open_targets_modal()
            return
        if data.get("kind") == "plan":
            self._fill_platforms()
            self.open_plan_modal()
            return
        if data.get("kind") == "batch_plan":
            self.cfg["last_target_id"] = "batch_plan"
            save_config(self.cfg)
            return
        new_plat = data.get("platform") or self.cfg.get("platform") or "SHEIN"
        if data.get("kind") == "target":
            self.cfg["last_target_id"] = data.get("id")
        else:
            self.cfg["last_target_id"] = None
        changed_plat = new_plat != self.cfg.get("platform")
        self.cfg["platform"] = new_plat
        save_config(self.cfg)
        if changed_plat:
            self._sync_nas_async()
            if self.drawer_mode == "chat":
                self._render_drawer()

    def _fetch_targets_async(self):
        if not self.cfg.get("configured"):
            return

        def _w():
            try:
                with httpx.Client(timeout=6.0, trust_env=False) as c:
                    r = c.get(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/targets",
                        params={"device_id": self.cfg["device_id"]},
                        headers=self._headers(),
                    )
                if r.status_code == 200:
                    self.sig.targets_ready.emit(r.json().get("targets") or [])
            except Exception:
                pass

        threading.Thread(target=_w, daemon=True).start()

    def _capture_excluded(self) -> bool:
        return bool(self.cfg.get("exclude_from_capture", True))

    def _apply_capture_exclusion(self):
        excl = self._capture_excluded()
        self._exclude_ok = _exclude_from_capture(self, excl) if excl else False
        if not excl:
            _exclude_from_capture(self, False)
        if getattr(self, "orb", None):
            self.orb.set_capture_excluded(excl)
        if getattr(self, "scan_pill", None):
            _exclude_from_capture(self.scan_pill, excl)
            _apply_click_through(self.scan_pill)
        if getattr(self, "cursor_glow", None):
            _exclude_from_capture(self.cursor_glow, excl)
            _apply_click_through(self.cursor_glow)
        if getattr(self, "cot_win", None):
            self.cot_win.set_capture_excluded(excl)
        if getattr(self, "short_cot_win", None):
            _exclude_from_capture(self.short_cot_win, excl)
            _apply_click_through(self.short_cot_win)
        for aw in list(getattr(self, "_active_alerts", [])):
            try:
                _exclude_from_capture(aw, excl)
            except Exception:
                pass

    def toggle_cot_panel(self):
        if self.cot_win is None:
            active_t = self._active_target()
            self.cot_win = NeuralCotWindow(
                nas_url=self.cfg.get("nas_url", ""),
                headers_fn=self._headers,
                device_id=self.cfg.get("device_id", ""),
                targets=self.cached_targets or [],
                active_target_id=(active_t.get("id") if active_t else self.cfg.get("last_target_id")),
                on_targets_updated=self._on_cot_targets_updated,
                exclude_from_capture=self._capture_excluded(),
            )
            orig_hide = self.cot_win.hideEvent

            def _sync_btn_hide(ev):
                self._sync_cot_btn(False)
                orig_hide(ev)

            self.cot_win.hideEvent = _sync_btn_hide

        if self.cot_win.isVisible():
            self.cot_win.hide()
            self._sync_cot_btn(False)
        else:
            active_t = self._active_target()
            self.cot_win.show_panel(
                targets=self.cached_targets or [],
                active_target_id=(active_t.get("id") if active_t else self.cfg.get("last_target_id")),
                nas_url=self.cfg.get("nas_url", ""),
            )
            self._sync_cot_btn(True)

    def _sync_cot_btn(self, active: bool):
        if hasattr(self, "btn_cot"):
            self.btn_cot.setChecked(active)
            self._style_sq_btn(self.btn_cot, active)
            self.btn_cot.setIcon(_make_svg_icon("cot", "#7ee8fa" if active else "#9ec4d8", 16))

    def _on_cot_targets_updated(self, targets: list):
        self.cached_targets = targets or []
        self.cfg["cached_targets"] = self.cached_targets
        save_config(self.cfg)
        self._fill_platforms()

    def _on_targets_ready(self, targets: list):
        self.cached_targets = targets or []
        self.cfg["cached_targets"] = self.cached_targets
        save_config(self.cfg)
        self._fill_platforms()
        if self.cot_win is not None and self.cot_win.isVisible():
            self.cot_win.set_targets_silent(self.cached_targets, nas_url=self.cfg.get("nas_url", ""))

    def open_targets_modal(self):
        dlg = DarkDialog(
            self,
            "🏬 店铺 / 巡检目标管理",
            "每条店铺独立设置平台与启动方式（本地浏览器 / 紫鸟 / VPS）。是否参与每日巡检请在「🗓 巡检计划」里统一维护。",
            ok_text="关闭",
            allow_cancel=False,
        )
        dlg.setFixedWidth(540)

        top_bar = QHBoxLayout()
        add_btn = QPushButton("＋ 新增店铺")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet(
            "QPushButton { background:rgba(14,165,201,0.28); color:#e0f7fc; border:1px solid rgba(56,210,238,0.6);"
            "border-radius:7px; padding:5px 12px; font-size:12px; font-weight:600; }"
            "QPushButton:hover { background:rgba(14,165,201,0.45); }"
        )
        plan_btn = QPushButton("🗓 巡检计划")
        plan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        plan_btn.setStyleSheet(
            "QPushButton { background:rgba(30,41,59,0.85); color:#bae6fd; border:1px solid rgba(100,196,228,0.4);"
            "border-radius:7px; padding:5px 12px; font-size:12px; font-weight:600; }"
            "QPushButton:hover { background:rgba(14,116,144,0.35); }"
        )
        plan_btn.clicked.connect(lambda: (self.open_plan_modal(), _render_rows()))
        top_bar.addWidget(add_btn)
        top_bar.addWidget(plan_btn)
        top_bar.addStretch(1)
        dlg.content_lay.addLayout(top_bar)

        list_box = QVBoxLayout()
        list_box.setSpacing(6)
        dlg.content_lay.addLayout(list_box)

        def _render_rows():
            self._clear_layout_recursive(list_box)
            if not self.cached_targets:
                empty = QLabel("暂未配置店铺。点「＋ 新增店铺」添加后，胶囊里直接选店铺即可按对应环境巡检。")
                empty.setWordWrap(True)
                empty.setStyleSheet("color:#94a3b8; font-size:11.5px; padding:12px 4px; background:transparent; border:none;")
                list_box.addWidget(empty)
                return
            for t in self.cached_targets:
                row = QFrame()
                row.setStyleSheet(
                    "QFrame { background:rgba(15,24,34,0.82); border:1px solid rgba(90,150,185,0.28); border-radius:8px; }"
                )
                rh = QHBoxLayout(row)
                rh.setContentsMargins(10, 7, 8, 7)
                rh.setSpacing(8)
                badge = self._mode_badge(t)
                extra = ""
                if t.get("launch_mode") == "ziniao" and t.get("ziniao_keyword"):
                    extra = f" · 账号:{t['ziniao_keyword']}"
                elif t.get("launch_mode") == "vps":
                    extra = f" · {t.get('vps_tool','mstsc')}:{t.get('vps_target','')}"
                plan_s = "✓计划" if t.get("in_plan") else "暂不巡"
                info = QLabel(f"<b>{t.get('name')}</b>  <span style='color:#67e8f9;'>{t.get('platform')}</span> · {badge}{extra} · <span style='color:{'#4ade80' if t.get('in_plan') else '#94a3b8'};'>{plan_s}</span>")
                info.setStyleSheet("color:#eaf2f8; font-size:11.5px; border:none; background:transparent;")
                rh.addWidget(info, 1)

                eb = QPushButton("编辑")
                eb.setCursor(Qt.CursorShape.PointingHandCursor)
                eb.setStyleSheet("QPushButton { background:rgba(56,210,238,0.14); color:#bae6fd; border:1px solid rgba(56,210,238,0.35); border-radius:5px; padding:3px 9px; font-size:11px; }")
                eb.clicked.connect(lambda _=False, item=t: (_edit(item), _render_rows()))
                rh.addWidget(eb)

                db = QPushButton("删除")
                db.setCursor(Qt.CursorShape.PointingHandCursor)
                db.setStyleSheet("QPushButton { background:rgba(220,38,38,0.18); color:#fca5a5; border:1px solid rgba(248,113,113,0.4); border-radius:5px; padding:3px 9px; font-size:11px; }")
                db.clicked.connect(lambda _=False, tid=t.get("id"): (_delete(tid), _render_rows()))
                rh.addWidget(db)
                list_box.addWidget(row)

        def _delete(tid):
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.delete(f"{self.cfg['nas_url'].rstrip('/')}/api/targets/{tid}", headers=self._headers())
            except Exception:
                pass
            self.cached_targets = [x for x in self.cached_targets if x.get("id") != tid]
            self.cfg["cached_targets"] = self.cached_targets
            (self.cfg.get("local_rdp_paths") or {}).pop(str(tid), None)
            if self.cfg.get("last_target_id") == tid:
                self.cfg["last_target_id"] = None
            save_config(self.cfg)
            self._fill_platforms()

        def _edit(existing=None):
            ed = DarkDialog(dlg, "编辑店铺" if existing else "新增店铺 / 巡检目标", "根据启动方式填写对应参数，仅「本地 .rdp 路径」保留在本机。", ok_text="保存")
            ed.setFixedWidth(450)
            i_name = QLineEdit((existing or {}).get("name") or "")
            i_name.setPlaceholderText("店铺名称（如：US-01 / 美区1店）")
            i_plat = QComboBox()
            plats = self.cfg.get("cached_platforms") or DEFAULT_PLATFORMS
            i_plat.addItems(plats)
            if existing and existing.get("platform") in plats:
                i_plat.setCurrentText(existing["platform"])
            i_mode = QComboBox()
            i_mode.addItem("本地浏览器", "browser")
            i_mode.addItem("紫鸟防关联", "ziniao")
            i_mode.addItem("VPS 远程桌面", "vps")
            cur_mode = (existing or {}).get("launch_mode") or "browser"
            mi = i_mode.findData(cur_mode)
            if mi >= 0:
                i_mode.setCurrentIndex(mi)

            # Browser panel
            w_br = QWidget()
            lb = QVBoxLayout(w_br)
            lb.setContentsMargins(0, 0, 0, 0)
            lb.setSpacing(6)
            i_incog = QCheckBox("以无痕模式启动（Chrome 无痕 / Edge InPrivate）")
            i_incog.setChecked(bool((existing or {}).get("incognito")))
            i_incog.setStyleSheet(
                "QCheckBox { color:#cbd5e1; font-size:12px; spacing:6px; background:transparent; border:none; }"
                "QCheckBox::indicator { width:14px; height:14px; border-radius:3px; border:1px solid rgba(100,196,228,0.65); background:rgba(15,24,34,0.9); }"
                "QCheckBox::indicator:checked { background:rgba(14,165,201,0.9); border-color:#67e8f9; }"
            )
            i_url = QLineEdit((existing or {}).get("custom_url") or "")
            i_url.setPlaceholderText("自定义后台地址（留空则自动继承平台 login_url）")
            lb.addWidget(i_incog)
            lb.addWidget(i_url)

            # Temu store settings apply to all launch modes.
            w_temu = QWidget()
            temu_layout = QVBoxLayout(w_temu)
            temu_layout.setContentsMargins(0, 0, 0, 0)
            temu_layout.setSpacing(7)
            i_temu_mode = QComboBox()
            i_temu_mode.addItem("托管方式（未设置）", "")
            for mode in ("全托管", "半托管"):
                i_temu_mode.addItem(mode, mode)
            i_temu_mode.setCurrentIndex(i_temu_mode.findData((existing or {}).get("temu_mode") or ""))
            temu_layout.addWidget(i_temu_mode)
            region_row = QHBoxLayout()
            region_label = QLabel("运营区域")
            region_label.setStyleSheet("color:#cbd5e1; font-size:12px; border:none;")
            region_row.addWidget(region_label)
            region_checks = []
            for region in ("全球", "欧区", "美区"):
                check = QCheckBox(region)
                check.setStyleSheet(i_incog.styleSheet())
                check.setChecked(region in ((existing or {}).get("temu_regions") or []))
                region_row.addWidget(check)
                region_checks.append(check)
            temu_layout.addLayout(region_row)

            # ZiNiao panel
            w_zn = QWidget()
            lz = QVBoxLayout(w_zn)
            lz.setContentsMargins(0, 0, 0, 0)
            i_zn = QLineEdit((existing or {}).get("ziniao_keyword") or "")
            i_zn.setPlaceholderText("紫鸟账号 / 服务器名称关键词（如：AMZ-01）")
            lz.addWidget(i_zn)

            # VPS panel
            w_vp = QWidget()
            lv = QVBoxLayout(w_vp)
            lv.setContentsMargins(0, 0, 0, 0)
            lv.setSpacing(6)
            i_vtool = QComboBox()
            i_vtool.addItem("Windows 远程桌面 (mstsc)", "mstsc")
            i_vtool.addItem("向日葵 (Sunlogin)", "sunlogin")
            i_vtool.addItem("ToDesk", "todesk")
            i_vtool.addItem("其他远程工具", "other")
            vi = i_vtool.findData((existing or {}).get("vps_tool") or "mstsc")
            if vi >= 0:
                i_vtool.setCurrentIndex(vi)
            i_vtgt = QLineEdit((existing or {}).get("vps_target") or "")
            i_vtgt.setPlaceholderText("远端窗口名 / 设备名关键词（如：AWS-EU-02）")
            rdp_row = QHBoxLayout()
            local_map = self.cfg.get("local_rdp_paths") or {}
            i_rdp = QLineEdit(local_map.get(str((existing or {}).get("id") or ""), ""))
            i_rdp.setPlaceholderText("本地 .rdp / 快捷方式路径（仅存本机，不上传）")
            b_rdp = QPushButton("浏览")
            b_rdp.setStyleSheet("QPushButton { background:rgba(56,210,238,0.16); color:#bae6fd; border:1px solid rgba(56,210,238,0.4); border-radius:6px; padding:4px 10px; font-size:11px; }")
            b_rdp.clicked.connect(lambda: (lambda p: i_rdp.setText(p) if p else None)(QFileDialog.getOpenFileName(ed, "选择本地远程连接文件", "", "RDP/Shortcut (*.rdp *.lnk *.exe);;All (*.*)")[0]))
            rdp_row.addWidget(i_rdp, 1)
            rdp_row.addWidget(b_rdp)
            lv.addWidget(i_vtool)
            lv.addWidget(i_vtgt)
            lv.addLayout(rdp_row)

            def _sync_mode_panels():
                m = i_mode.currentData()
                w_temu.setVisible(i_plat.currentText().upper() == "TEMU")
                w_br.setVisible(m == "browser")
                w_zn.setVisible(m == "ziniao")
                w_vp.setVisible(m == "vps")
                ed.layout().invalidate()
                ed.layout().activate()
                ed.adjustSize()
                QTimer.singleShot(0, ed.adjustSize)

            i_plat.currentIndexChanged.connect(_sync_mode_panels)
            i_mode.currentIndexChanged.connect(_sync_mode_panels)
            _sync_mode_panels()

            ed.content_lay.addWidget(i_name)
            ed.content_lay.addWidget(i_plat)
            ed.content_lay.addWidget(w_temu)
            ed.content_lay.addWidget(i_mode)
            ed.content_lay.addWidget(w_br)
            ed.content_lay.addWidget(w_zn)
            ed.content_lay.addWidget(w_vp)
            ed.layout().activate()
            ed.adjustSize()

            if ed.exec() != QDialog.DialogCode.Accepted:
                return
            nm = i_name.text().strip()
            if not nm:
                self.show_toast("⚠️ 请填写店铺名称")
                return
            payload = {
                "device_id": self.cfg["device_id"],
                "operator": self.cfg.get("operator") or "",
                "name": nm,
                "platform": i_plat.currentText(),
                "launch_mode": i_mode.currentData(),
                "incognito": 1 if i_incog.isChecked() else 0,
                "custom_url": i_url.text().strip(),
                "ziniao_keyword": i_zn.text().strip(),
                "vps_tool": i_vtool.currentData(),
                "vps_target": i_vtgt.text().strip(),
                "in_plan": int((existing or {}).get("in_plan", 0)),
            }
            if payload["platform"].upper() == "TEMU":
                payload["temu_mode"] = i_temu_mode.currentData() or ""
                payload["temu_regions"] = [check.text() for check in region_checks if check.isChecked()]
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    if existing and existing.get("id"):
                        r = c.patch(f"{self.cfg['nas_url'].rstrip('/')}/api/targets/{existing['id']}", headers=self._headers(), json=payload)
                    else:
                        r = c.post(f"{self.cfg['nas_url'].rstrip('/')}/api/targets", headers=self._headers(), json=payload)
                if r.status_code == 200 and r.json().get("target"):
                    saved = r.json()["target"]
                    if existing and existing.get("id"):
                        self.cached_targets = [saved if x.get("id") == saved["id"] else x for x in self.cached_targets]
                    else:
                        self.cached_targets.append(saved)
                    self.cfg.setdefault("local_rdp_paths", {})[str(saved["id"])] = i_rdp.text().strip()
                    self.cfg["cached_targets"] = self.cached_targets
                    self.cfg["last_target_id"] = saved["id"]
                    self.cfg["platform"] = saved["platform"]
                    save_config(self.cfg)
                    self._fill_platforms()
                    if "temu_regions" in payload and "temu_regions" not in saved:
                        self.show_toast("当前 NAS 版本未保存 Temu 托管方式和区域，请更新 NAS 服务")
                    else:
                        self.show_toast(f"✅ 已保存店铺：{saved['name']}")
                else:
                    self.show_toast("⚠️ 保存店铺失败，请检查网络连接")
            except Exception as e:
                self.show_toast(f"⚠️ 保存异常：{e}")

        add_btn.clicked.connect(lambda: (_edit(None), _render_rows()))
        _render_rows()
        dlg.exec()

    def open_plan_modal(self):
        """Dedicated Local Patrol Plan Manager: pull stores IN or kick stores OUT in one clear view."""
        dlg = DarkDialog(
            self,
            "🗓 本地巡检计划",
            "把需要巡检的店铺拉进来，不需要巡检的（如筹备期新店）直接剔除。只维护这一张表，不会忘记。",
            ok_text="关闭",
            allow_cancel=False,
        )
        dlg.setFixedWidth(520)

        top_row = QHBoxLayout()
        run_plan_btn = QPushButton("▶ 立即按计划批量巡检")
        run_plan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        run_plan_btn.setStyleSheet(
            "QPushButton { background:rgba(14,165,201,0.30); color:#e0f7fc; border:1px solid rgba(56,210,238,0.65);"
            "border-radius:7px; padding:5px 12px; font-size:12px; font-weight:600; }"
            "QPushButton:hover { background:rgba(14,165,201,0.48); }"
            "QPushButton:disabled { opacity:0.4; background:rgba(30,41,59,0.5); color:#64748b; border-color:rgba(100,116,139,0.3); }"
        )
        top_row.addWidget(run_plan_btn)
        top_row.addStretch(1)
        dlg.content_lay.addLayout(top_row)

        box = QVBoxLayout()
        box.setSpacing(6)
        dlg.content_lay.addLayout(box)

        def _toggle_plan(item: dict, val: int):
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    r = c.patch(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/targets/{item['id']}",
                        headers=self._headers(),
                        json={"in_plan": val},
                    )
                if r.status_code == 200 and r.json().get("target"):
                    saved = r.json()["target"]
                    self.cached_targets = [saved if x.get("id") == saved["id"] else x for x in self.cached_targets]
                    self.cfg["cached_targets"] = self.cached_targets
                    save_config(self.cfg)
                    self._fill_platforms()
            except Exception as e:
                self.show_toast(f"⚠️ 更新失败：{e}")
            _render()

        def _render():
            self._clear_layout_recursive(box)
            in_list = [t for t in self.cached_targets if t.get("in_plan")]
            out_list = [t for t in self.cached_targets if not t.get("in_plan")]
            run_plan_btn.setEnabled(len(in_list) > 0)
            run_plan_btn.setText(f"▶ 立即按计划批量巡检（{len(in_list)} 店）" if in_list else "▶ 立即按计划批量巡检（请先加入店铺）")

            h1 = QLabel(f"✅ 已在计划中（{len(in_list)}）")
            h1.setStyleSheet("color:#4ade80; font-size:12px; font-weight:700; background:transparent; border:none; padding-top:4px;")
            box.addWidget(h1)
            if not in_list:
                e1 = QLabel("（空，从下方把要巡检的店铺拉进来）")
                e1.setStyleSheet("color:#64748b; font-size:11px; background:transparent; border:none; padding-left:4px;")
                box.addWidget(e1)
            for t in in_list:
                r = QFrame()
                r.setStyleSheet("QFrame { background:rgba(20,40,36,0.68); border:1px solid rgba(74,222,128,0.35); border-radius:8px; }")
                rh = QHBoxLayout(r)
                rh.setContentsMargins(10, 6, 8, 6)
                lbl = QLabel(f"<b>{t.get('name')}</b> · <span style='color:#67e8f9;'>{t.get('platform')}</span> ({self._mode_badge(t)})")
                lbl.setStyleSheet("color:#eaf2f8; font-size:11.5px; border:none; background:transparent;")
                rm = QPushButton("剔除")
                rm.setCursor(Qt.CursorShape.PointingHandCursor)
                rm.setStyleSheet("QPushButton { background:rgba(220,38,38,0.18); color:#fca5a5; border:1px solid rgba(248,113,113,0.4); border-radius:5px; padding:2px 9px; font-size:11px; }")
                rm.clicked.connect(lambda _=False, it=t: _toggle_plan(it, 0))
                rh.addWidget(lbl, 1)
                rh.addWidget(rm)
                box.addWidget(r)

            h2 = QLabel(f"📦 未加入计划（{len(out_list)}）")
            h2.setStyleSheet("color:#94a3b8; font-size:12px; font-weight:700; background:transparent; border:none; padding-top:8px;")
            box.addWidget(h2)
            if not out_list:
                e2 = QLabel("（空，所有店铺都已加入计划）")
                e2.setStyleSheet("color:#64748b; font-size:11px; background:transparent; border:none; padding-left:4px;")
                box.addWidget(e2)
            for t in out_list:
                r = QFrame()
                r.setStyleSheet("QFrame { background:rgba(15,24,34,0.82); border:1px solid rgba(90,150,185,0.28); border-radius:8px; }")
                rh = QHBoxLayout(r)
                rh.setContentsMargins(10, 6, 8, 6)
                lbl = QLabel(f"<b>{t.get('name')}</b> · <span style='color:#67e8f9;'>{t.get('platform')}</span> ({self._mode_badge(t)})")
                lbl.setStyleSheet("color:#cbd5e1; font-size:11.5px; border:none; background:transparent;")
                addb = QPushButton("＋ 加入计划")
                addb.setCursor(Qt.CursorShape.PointingHandCursor)
                addb.setStyleSheet("QPushButton { background:rgba(14,165,201,0.25); color:#bae6fd; border:1px solid rgba(56,210,238,0.5); border-radius:5px; padding:2px 9px; font-size:11px; }")
                addb.clicked.connect(lambda _=False, it=t: _toggle_plan(it, 1))
                rh.addWidget(lbl, 1)
                rh.addWidget(addb)
                box.addWidget(r)

        trigger_batch = [False]
        def _go_batch():
            trigger_batch[0] = True
            dlg.accept()
        run_plan_btn.clicked.connect(_go_batch)

        _render()
        dlg.exec()
        if trigger_batch[0]:
            self.start_scan(force_batch_plan=True)

    def show_toast(self, msg: str, ms: int = 3000):
        self.toast_lbl.setText(msg)
        self.toast_lbl.adjustSize()
        tx = PAD + (BAR_W - self.toast_lbl.width()) // 2
        ty = max(6, (self._drawer_top_y() if self.state == "drawer" else BAR_Y) - 34)
        self.toast_lbl.move(tx, ty)
        self.toast_lbl.show()
        self.toast_lbl.raise_()
        self._toast_timer.start(ms)

    def _clear_toast(self):
        self.toast_lbl.hide()

    def open_setup_modal(self, forced: bool = False):
        dlg = DarkDialog(
            self,
            "⚙️ 连接公司 NAS 服务器",
            "无需填写店铺名（巡检时自动从各平台后台识别）。每台电脑自动生成唯一设备 ID。",
            ok_text="连接并保存",
            allow_cancel=not forced,
        )
        i_nas = QLineEdit(self.cfg.get("nas_url") or "http://192.168.1.100:8088")
        i_nas.setPlaceholderText("NAS 地址，如 http://192.168.1.100:8088")
        i_code = QLineEdit(self.cfg.get("access_code") or "")
        i_code.setPlaceholderText("终端接入码（老板未设置可留空）")
        i_name = QLineEdit(self.cfg.get("operator") or "")
        i_name.setPlaceholderText("你的姓名（如：小王）")

        hk_row = QHBoxLayout()
        hk_row.setSpacing(6)
        hk_lbl = QLabel("急停热键：")
        hk_lbl.setStyleSheet("color:#94a3b8; font-size:12px; background:transparent; border:none;")
        i_hk = QComboBox()
        i_hk.setEditable(True)
        i_hk.setMinimumHeight(32)
        presets = ["Ctrl+Alt+S", "F8", "F9", "Ctrl+Shift+Q", "Ctrl+Shift+X", "Pause"]
        cur_hk = (self.cfg.get("stop_hotkey") or "Ctrl+Alt+S").strip()
        if cur_hk and cur_hk not in presets:
            presets.insert(0, cur_hk)
        i_hk.addItems(presets)
        i_hk.setCurrentText(cur_hk)
        i_hk.setToolTip("巡检中无需抢鼠标，直接按此全局快捷键即可急停（可下拉选或手填如 F10、Ctrl+Alt+X）")
        hk_row.addWidget(hk_lbl)
        hk_row.addWidget(i_hk, 1)

        dlg.content_lay.addWidget(i_nas)
        dlg.content_lay.addWidget(i_code)
        dlg.content_lay.addWidget(i_name)
        dlg.content_lay.addLayout(hk_row)
        monitor_row = QHBoxLayout()
        monitor_row.addWidget(QLabel("短链监控热键："))
        monitor_key = QLineEdit(self.cfg.get("monitor_hotkey") or "Ctrl+Alt+M")
        monitor_key.setToolTip("巡检时按一次查看，再按一次隐藏")
        monitor_row.addWidget(monitor_key, 1)
        dlg.content_lay.addLayout(monitor_row)
        chk_excl = QCheckBox("防截屏隐身（录屏演示时请取消勾选，鼠标穿透保持生效）")
        chk_excl.setChecked(self._capture_excluded())
        chk_excl.setToolTip(
            "勾选：悬浮球、主胶囊、思维链与短链监控窗口对系统录屏和 AI 截屏完全隐身。\n"
            "取消勾选：允许 OBS / 系统录屏正常录制客户端界面与短链监控窗，同时鼠标穿透始终开启，不影响底层点击。"
        )
        chk_excl.setStyleSheet(
            "QCheckBox { color:#cbd5e1; font-size:11.5px; spacing:7px; padding:4px 2px; border:none; background:transparent; }"
            "QCheckBox::indicator { width:15px; height:15px; border-radius:4px; border:1.5px solid rgba(100,196,228,0.75); background:rgba(12,20,30,0.92); }"
            "QCheckBox::indicator:checked { background:#0ea5e9; border-color:#7ee8fa; }"
        )
        dlg.content_lay.addWidget(chk_excl)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            nas = i_nas.text().strip().rstrip("/")
            if nas and not nas.startswith(("http://", "https://")):
                nas = "http://" + nas
            name = i_name.text().strip()
            new_hk = i_hk.currentText().strip() or "Ctrl+Alt+S"
            if not nas or not name:
                self.show_toast("⚠️ 请填写 NAS 地址和你的姓名")
                return
            if not parse_hotkey_spec(new_hk):
                self.show_toast(f"⚠️ 急停热键格式无效：{new_hk}（示例：Ctrl+Alt+S、F8、Pause）")
                return
            monitor_spec = monitor_key.text().strip() or "Ctrl+Alt+M"
            monitor = parse_hotkey_spec(monitor_spec)
            if not monitor or monitor[1] == 0x1B or monitor == parse_hotkey_spec(new_hk):
                self.show_toast("监控热键请避开 Esc 和急停组合键，例如 Ctrl+Alt+M")
                return
            self.cfg["monitor_hotkey"] = monitor_spec
            self.cfg["exclude_from_capture"] = bool(chk_excl.isChecked())
            self.cfg["nas_url"] = nas
            self.cfg["access_code"] = i_code.text().strip()
            self.cfg["operator"] = name
            self.cfg["stop_hotkey"] = new_hk
            self.cfg["configured"] = True
            save_config(self.cfg)
            self._apply_capture_exclusion()
            hk_ok = self._apply_stop_hotkey(new_hk, silent=True)
            self._auth_error = False
            self._sync_nas_async()
            self._load_models_async()
            self._fetch_board_async()
            if hk_ok and not self._hotkey_mgr.monitor_ok:
                self.show_toast(f"监控热键 {monitor_spec} 注册失败，请换一个组合键")
            elif hk_ok:
                self.show_toast(f"已保存配置（短链 {monitor_spec}，急停 {new_hk}）")
            else:
                self.show_toast(f"⚠️ 配置已保存，但热键 {new_hk} 可能被其他软件占用，请换一个")

    def prompt_access_code(self):
        if self._asking_code:
            return
        self._asking_code = True
        try:
            dlg = DarkDialog(self, "🔐 需要终端接入码", "老板后台已开启接入码校验，请填写后重连：", ok_text="保存并重连")
            inp = QLineEdit(self.cfg.get("access_code") or "")
            inp.setPlaceholderText("如：SKY2026")
            dlg.content_lay.addWidget(inp)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.cfg["access_code"] = inp.text().strip()
                save_config(self.cfg)
                self._auth_error = False
                self._sync_nas_async()
                self._load_models_async()
                self._fetch_board_async()
        finally:
            self._asking_code = False

    def _on_image_pasted(self, img: QImage):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        self.pending_img_b64 = base64.b64encode(bytes(buf.data())).decode("ascii")
        self.pending_img_name = "剪贴板截图.png"
        self.show_toast("📷 已附加剪贴板截图（回车发送给 AI）")

    def _pick_chat_image(self):
        fp, _ = QFileDialog.getOpenFileName(self, "选择截图", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if fp:
            self.pending_img_b64 = base64.b64encode(Path(fp).read_bytes()).decode("ascii")
            self.pending_img_name = Path(fp).name
            self.show_toast(f"📷 已附加图片：{self.pending_img_name}")

    # ── Network Sync (Background Threads) ──
    def _sync_nas_async(self):
        if not self.cfg.get("configured"):
            return

        def _w():
            try:
                with httpx.Client(timeout=5.0, trust_env=False) as c:
                    r = c.post(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/terminals/heartbeat",
                        headers=self._headers(),
                        json={
                            "device_id": self.cfg["device_id"],
                            "hostname": self.cfg.get("hostname") or socket.gethostname(),
                            "operator_name": self.cfg.get("operator") or "未命名运营",
                            "current_platform": self.cfg.get("platform") or "SHEIN",
                            "store_name": "",
                        },
                    )
                if r.status_code == 403:
                    self.sig.nas_synced.emit({"ok": False, "auth_error": True})
                elif r.status_code == 200:
                    self.sig.nas_synced.emit({"ok": True, "data": r.json()})
                else:
                    self.sig.nas_synced.emit({"ok": False})
            except Exception:
                self.sig.nas_synced.emit({"ok": False})

        threading.Thread(target=_w, daemon=True).start()

    def _on_nas_synced(self, res: dict):
        if res.get("auth_error"):
            self._online = False
            self._auth_error = True
            self._refresh_conn_dot()
            self.prompt_access_code()
            return
        self._online = bool(res.get("ok"))
        if self._online:
            self._auth_error = False
            data = res.get("data") or {}
            plats = [p["code"] for p in (data.get("platforms") or []) if p.get("code")]
            if plats:
                self.cfg["cached_platforms"] = plats
                self._fill_platforms()
            self._fetch_targets_async()
            if data.get("bound_operator") and data["bound_operator"] != self.cfg.get("operator"):
                self.cfg["operator"] = data["bound_operator"]
                save_config(self.cfg)
                self._fetch_board_async()
            else:
                save_config(self.cfg)
        self._refresh_conn_dot()

    def _load_models_async(self):
        def _w():
            try:
                with httpx.Client(timeout=6.0, trust_env=False) as c:
                    r = c.get(f"{self.cfg['nas_url'].rstrip('/')}/api/models", headers=self._headers())
                if r.status_code == 200:
                    ms = r.json().get("models") or []
                    chats = [m for m in ms if m.get("model_type") == "chat" and m.get("enabled")]
                    imgs = [m for m in ms if m.get("model_type") == "image" and m.get("enabled")]
                    self.sig.models_ready.emit(chats, imgs)
            except Exception:
                pass

        threading.Thread(target=_w, daemon=True).start()

    def _on_chat_model_changed(self, _idx: int):
        mid = self.mod_cb.currentData()
        if mid is not None and mid != self.cfg.get("last_chat_model_id"):
            self.cfg["last_chat_model_id"] = mid
            save_config(self.cfg)

    def _on_img_model_changed(self, mid):
        self.selected_img_model_id = mid
        if mid is not None and mid != self.cfg.get("last_img_model_id"):
            self.cfg["last_img_model_id"] = mid
            save_config(self.cfg)

    def _on_models_ready(self, chats: list, imgs: list):
        self.chat_models = chats
        self.img_models = imgs
        if imgs:
            saved_img = self.selected_img_model_id if self.selected_img_model_id is not None else self.cfg.get("last_img_model_id")
            if any(m["id"] == saved_img for m in imgs):
                self.selected_img_model_id = saved_img
            else:
                self.selected_img_model_id = imgs[0]["id"]
        cur = self.mod_cb.currentData()
        if cur is None:
            cur = self.cfg.get("last_chat_model_id")
        self.mod_cb.blockSignals(True)
        self.mod_cb.clear()
        if chats:
            for m in chats:
                self.mod_cb.addItem(f"● {m['name']}", m["id"])
            idx = self.mod_cb.findData(cur)
            if idx >= 0:
                self.mod_cb.setCurrentIndex(idx)
        else:
            self.mod_cb.addItem("无可用对话模型", None)
        self.mod_cb.blockSignals(False)

    def _fetch_board_async(self):
        if not self.cfg.get("configured"):
            return

        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    tr = c.get(f"{self.cfg['nas_url'].rstrip('/')}/api/tasks", params={"operator": self.cfg["operator"]}, headers=self._headers())
                    rr = c.get(f"{self.cfg['nas_url'].rstrip('/')}/api/reminders", params={"operator": self.cfg["operator"]}, headers=self._headers())
                if tr.status_code == 403 or rr.status_code == 403:
                    self.sig.auth_needed.emit()
                    return
                if tr.status_code == 200 and rr.status_code == 200:
                    self.sig.board_ready.emit(tr.json().get("tasks") or [], rr.json().get("reminders") or [])
            except Exception:
                pass

        threading.Thread(target=_w, daemon=True).start()

    def _on_board_ready(self, tasks: list, rems: list):
        self.cached_tasks = tasks
        self.cached_rems = rems
        active = sum(1 for t in tasks if t.get("status") in ("pending", "accepted", "in_progress"))
        due_cnt = sum(1 for r in rems if r.get("status") == "triggered")
        if self.last_active_count is not None and active > self.last_active_count:
            diff = active - self.last_active_count
            self._desktop_alert("📬 收到新运营任务", f"新增 {diff} 条任务，请点悬浮球 ☑ 查看处理。")
            self.show_toast(f"📬 收到 {diff} 条新任务，点 ☑ 查看")
        # Detect boss override ("打回重做": declined -> accepted)
        if self._last_task_status:
            for t in tasks:
                prev_st = self._last_task_status.get(t["id"])
                if prev_st == "declined" and t.get("status") == "accepted":
                    self._desktop_alert("📌 老板打回重做", f"{t.get('title','')}\n请查看最新批示并继续执行。")
                    self.show_toast(f"📌 老板已打回重做：{t.get('title','')[:18]}")
                    break
        self._last_task_status = {t["id"]: t.get("status") for t in tasks}
        self.last_active_count = active
        total_badge = active + due_cnt
        self.badge_lbl.setText(str(total_badge))
        self.badge_lbl.setVisible(total_badge > 0)
        self._place_badge()
        self.active_pill.setText(f"{active} 待办 · {due_cnt} ⏰" if due_cnt else f"{active} 待办")
        if self.orb:
            self.orb.update_badge(total_badge)
        self._check_due_reminders()
        if self.state == "drawer" and self.drawer_mode == "tasks" and not self._drawer_anim_active and not self._bar_anim_active:
            self._render_drawer()

    def _check_due_reminders(self):
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
        due = [r for r in self.cached_rems if r.get("status") == "scheduled" and r.get("remind_at") and r["remind_at"] <= now_s]
        if not due:
            return
        for r in due:
            r["status"] = "triggered"
            self._desktop_alert(f"⏰ 到期提醒：{r['title']}", f"{r['remind_at']}\n{r.get('detail','')}")
            self.chat_msgs.append({"role": "ai", "text": f"⏰ 【定时提醒已到期】{r['remind_at']}\n{r['title']}\n请到「定时提醒」一键转为今日任务！"})

            def _mark(rid=r["id"]):
                try:
                    with httpx.Client(timeout=6.0, trust_env=False) as c:
                        c.patch(f"{self.cfg['nas_url'].rstrip('/')}/api/reminders/{rid}", headers=self._headers(), json={"status": "triggered"})
                except Exception:
                    pass

            threading.Thread(target=_mark, daemon=True).start()

    # ── Task / Reminder Mutations ──
    def _set_task_status(self, tid: int, status: str, result_note: str = ""):
        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.patch(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/tasks/{tid}",
                        headers=self._headers(),
                        json={"status": status, "result_note": result_note},
                    )
            finally:
                self._fetch_board_async()

        threading.Thread(target=_w, daemon=True).start()

    def _complete_task(self, tid: int):
        dlg = DarkDialog(self, "✅ 标记任务完成", "简短填一句完成结果（选填，方便老板验收）：", ok_text="确认完成")
        area = QPlainTextEdit()
        area.setPlaceholderText("如：已改价至 $29.99 并替换主图")
        area.setFixedHeight(74)
        dlg.content_lay.addWidget(area)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._set_task_status(tid, "done", area.toPlainText().strip())
            self.show_toast("✅ 已提交完成结果")

    def _decline_task(self, tid: int):
        dlg = DarkDialog(self, "❌ 拒绝任务", "请简短填写拒绝理由（系统将自动提炼规则入共享经验库）：", ok_text="确认拒绝")
        area = QPlainTextEdit()
        area.setPlaceholderText("如：该 SKU 已有活动锁定，当前改价会亏损")
        area.setFixedHeight(74)
        dlg.content_lay.addWidget(area)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            reason = area.toPlainText().strip()

            def _w():
                try:
                    with httpx.Client(timeout=15.0, trust_env=False) as c:
                        r = c.patch(
                            f"{self.cfg['nas_url'].rstrip('/')}/api/tasks/{tid}",
                            headers=self._headers(),
                            json={"status": "declined", "decline_reason": reason},
                        )
                    if r.status_code == 200:
                        self.sig.decline_done.emit(r.json())
                finally:
                    self._fetch_board_async()

            threading.Thread(target=_w, daemon=True).start()

    def _on_decline_done(self, res: dict):
        if res.get("distilled_experience"):
            self.chat_msgs.append({"role": "ai", "text": "已记录拒绝理由并同步中控台。", "exp": res["distilled_experience"]})
        self.show_toast("已记录拒绝理由")

    def _review_14d(self, t: dict):
        remind_at = (datetime.now() + timedelta(days=14)).strftime("%Y-%m-%d 10:00")

        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.post(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/reminders",
                        headers=self._headers(),
                        json={
                            "operator": self.cfg["operator"],
                            "platform": t.get("platform") or self.cfg["platform"],
                            "store_name": t.get("store_name") or "",
                            "title": f"14天效果复盘：{t.get('title','')}",
                            "detail": f"对照原定验收标准复盘转化/利润：{t.get('acceptance') or t.get('result_note') or ''}",
                            "remind_at": remind_at,
                        },
                    )
                self.sig.toast_sig.emit(f"⏰ 已设 14 天后复盘提醒 ({remind_at})", 3200)
            finally:
                self._fetch_board_async()

        threading.Thread(target=_w, daemon=True).start()

    def _copy_task(self, t: dict):
        parts = [t.get("title", "")]
        if t.get("mechanism"):
            parts.append(f"手段：{t['mechanism']}")
        if t.get("rule_redline"):
            parts.append(f"红线：{t['rule_redline']}")
        if t.get("backend_path"):
            parts.append(f"路径：{t['backend_path']}")
        QApplication.clipboard().setText("\n".join(parts))
        self.show_toast("📋 已复制任务文案")

    def _add_manual_task(self):
        title = self.man_inp.text().strip()
        if not title:
            return
        self.man_inp.clear()

        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.post(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/tasks",
                        headers=self._headers(),
                        json={
                            "operator": self.cfg["operator"],
                            "platform": self.cfg["platform"],
                            "store_name": "",
                            "priority": "P1",
                            "title": title,
                            "source": "ops_manual",
                        },
                    )
            finally:
                self._fetch_board_async()

        threading.Thread(target=_w, daemon=True).start()

    def _add_manual_rem(self):
        title = self.rem_inp.text().strip()
        if not title:
            return
        self.rem_inp.clear()
        dlg = DarkDialog(self, "⏰ 设置提醒时间", "选择提醒日期与时间（到点自动弹出并响铃）：", ok_text="设为提醒")
        dte = QDateTimeEdit(QDateTime.currentDateTime().addDays(1))
        dte.setDisplayFormat("yyyy-MM-dd HH:mm")
        dte.setCalendarPopup(True)
        dlg.content_lay.addWidget(dte)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        remind_at = dte.dateTime().toString("yyyy-MM-dd HH:mm")

        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.post(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/reminders",
                        headers=self._headers(),
                        json={
                            "operator": self.cfg["operator"],
                            "platform": self.cfg["platform"],
                            "store_name": "",
                            "title": title,
                            "remind_at": remind_at,
                        },
                    )
            finally:
                self._fetch_board_async()

        threading.Thread(target=_w, daemon=True).start()

    def _convert_rem(self, rid: int):
        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.post(f"{self.cfg['nas_url'].rstrip('/')}/api/reminders/{rid}/convert", headers=self._headers())
            finally:
                self._fetch_board_async()

        self.task_subtab = "tasks"
        self.tab_tasks.setChecked(True)
        self.tab_rems.setChecked(False)
        threading.Thread(target=_w, daemon=True).start()

    def _dismiss_rem(self, rid: int):
        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    c.patch(f"{self.cfg['nas_url'].rstrip('/')}/api/reminders/{rid}", headers=self._headers(), json={"status": "dismissed"})
            finally:
                self._fetch_board_async()

        threading.Thread(target=_w, daemon=True).start()

    # ── Chat & Image Gen ──
    def send_chat(self):
        text = self.bar_input.text().strip()
        if not text:
            return
        self.bar_input.clear()
        img_b64 = self.pending_img_b64
        img_label = self.pending_img_name
        self.pending_img_b64 = None
        self.pending_img_name = ""

        self.chat_msgs.append({"role": "user", "text": f"[📷 {img_label}] {text}" if img_label else text})
        self._save_chat_history()
        if self.state != "drawer" or self.drawer_mode != "chat":
            self.toggle_drawer("chat")
        else:
            self._render_drawer()

        # Hard Experience direct shortcut: "@经验 ..." or "@硬经验 ..." (ZERO LLM diagnosis, saved directly!)
        m_hard = re.match(r"^@(?:硬)?经验[\s:：]+(.+)$", text, re.S)
        if m_hard:
            rule_body = m_hard.group(1).strip()
            if not rule_body:
                self.show_toast("⚠️ 请在 @经验 后面填写具体内容")
                return
            plat = self.cfg.get("platform") or "ALL"
            op = self.cfg.get("operator") or "运营"
            rt = "anti_pattern" if any(k in rule_body for k in ("严禁", "禁止", "不能", "不要", "踩坑", "亏本", "避坑")) else "rule"

            def _hw():
                try:
                    with httpx.Client(timeout=10.0, trust_env=False) as c:
                        r = c.post(
                            f"{self.cfg['nas_url'].rstrip('/')}/api/experiences/hard",
                            headers=self._headers(),
                            json={"operator": op, "platform": plat, "rule_text": rule_body, "rule_type": rt},
                        )
                    if r.status_code == 403:
                        self.sig.auth_needed.emit()
                        return
                    self.sig.hard_exp_saved.emit(r.json())
                except Exception as e:
                    self.sig.hard_exp_saved.emit({"ok": False, "error": str(e)})

            threading.Thread(target=_hw, daemon=True).start()
            return

        if text.startswith(("生成主图", "生图")):
            self.chat_msgs.append({"role": "ai", "text": "🎨 正在调用 NAS 生图模型..."})
            self._render_drawer()
            mid = self.selected_img_model_id

            def _iw():
                try:
                    with httpx.Client(timeout=95.0, trust_env=False) as c:
                        r = c.post(
                            f"{self.cfg['nas_url'].rstrip('/')}/api/llm/image",
                            headers=self._headers(),
                            json={"operator": self.cfg["operator"], "prompt": text, "model_db_id": mid},
                        )
                    self.sig.image_reply.emit(r.json())
                except Exception as e:
                    self.sig.image_reply.emit({"ok": False, "error": str(e)})

            threading.Thread(target=_iw, daemon=True).start()
            return

        chat_mid = self.mod_cb.currentData()
        hist = [{"role": "user" if m["role"] == "user" else "assistant", "content": m["text"]} for m in self.chat_msgs[-10:]]

        def _cw():
            try:
                with httpx.Client(timeout=75.0, trust_env=False) as c:
                    r = c.post(
                        f"{self.cfg['nas_url'].rstrip('/')}/api/llm/chat",
                        headers=self._headers(),
                        json={
                            "operator": self.cfg["operator"],
                            "platform": self.cfg["platform"],
                            "model_db_id": chat_mid,
                            "messages": hist,
                            "image_b64": img_b64,
                            "distill_feedback": True,
                        },
                    )
                if r.status_code == 403:
                    self.sig.auth_needed.emit()
                    return
                self.sig.chat_reply.emit(r.json())
            except Exception as e:
                self.sig.chat_reply.emit({"ok": False, "reply": f"NAS 连接失败：{e}"})

        threading.Thread(target=_cw, daemon=True).start()

    def _on_hard_exp_saved(self, res: dict):
        if res.get("ok") and res.get("experience"):
            exp = res["experience"]
            note = "✅ 已直接写入你的【硬经验库】（不经大模型判断，巡检与对话立即生效；老板可在中控台一键晋升全员共享）。"
            if exp.get("deduped"):
                note = "ℹ️ 经验库中已有相同硬经验，无需重复写入。"
            self.chat_msgs.append({"role": "ai", "text": note, "exp": exp})
            self.show_toast("📌 硬经验已入库")
        else:
            self.chat_msgs.append({"role": "ai", "text": f"⚠️ 硬经验写入失败：{res.get('error', '请检查 NAS 连接')}"})
        self._save_chat_history()
        if self.state == "drawer" and self.drawer_mode == "chat":
            self._render_drawer()

    def _on_chat_reply(self, res: dict):
        self.chat_msgs.append({"role": "ai", "text": res.get("reply") or "（无回复）", "exp": res.get("distilled_experience")})
        self._save_chat_history()
        if self.state == "drawer" and self.drawer_mode == "chat":
            self._render_drawer()

    def _on_image_reply(self, res: dict):
        self.chat_msgs.append({
            "role": "ai",
            "text": "✅ 成品主图已生成，点击下方按钮下载打开：" if res.get("ok") else f"⚠️ {res.get('error','')}",
            "imgUrl": (res.get("url") or res.get("file_path")) if res.get("ok") else "",
        })
        self._save_chat_history()
        if self.state == "drawer" and self.drawer_mode == "chat":
            self._render_drawer()

    # ── Autonomous Inspection ──
    def _do_hide_for_cap(self):
        if self.state != "orb":
            self.hide()
        # In recording mode (exclude_from_capture=False), briefly shield ALL floating overlays
        # (short-chain window, bottom-right MiniScanPill, cursor glow) with WDA_EXCLUDEFROMCAPTURE
        # for ONLY the ~50ms AI snapshot window -> 0 visual flicker, recorder still captures them,
        # and AI sees 100% unobstructed webpage / Save-As buttons underneath!
        if not self._capture_excluded():
            for ov in (self.short_cot_win, self.scan_pill, self.cursor_glow):
                if ov is not None and ov.isVisible():
                    _exclude_from_capture(ov, True)
        self._cap_hidden_ev.set()

    def _do_show_after_cap(self):
        if not self._capture_excluded():
            for ov in (self.short_cot_win, self.scan_pill, self.cursor_glow):
                if ov is not None and ov.isVisible():
                    _exclude_from_capture(ov, False)
                    _apply_click_through(ov)
        if self.state != "orb":
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.show()
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)

    def start_scan(self, force_batch_plan: bool = False):
        if self._scan_running:
            return
        if not self.cfg.get("configured"):
            self.open_setup_modal(True)
            return
        if not self._online:
            self.show_toast("⚠️ 当前未连接 NAS，请先检查网络或点击绿点配置", 3500)
            self._sync_nas_async()
            return

        cur_data = self.plat_cb.currentData() if hasattr(self, "plat_cb") else None
        is_batch = force_batch_plan or (isinstance(cur_data, dict) and cur_data.get("kind") == "batch_plan")
        local_paths = self.cfg.get("local_rdp_paths") or {}

        if is_batch:
            queue = []
            for t in (self.cached_targets or []):
                if t.get("in_plan"):
                    mt = dict(t)
                    mt["local_rdp_path"] = local_paths.get(str(t.get("id")), "")
                    queue.append(mt)
            if not queue:
                self.show_toast("⚠️ 本地巡检计划为空，请先加入需要巡检的店铺", 3000)
                self.open_plan_modal()
                return
        else:
            active_target = self._active_target()
            queue = [active_target] if active_target else [None]

        self._short_chain = {}
        self._scan_running = True
        self._scan_stop.clear()
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("⏳ 巡检中")
        self.stop_btn.show()
        self.strip_visible = False
        self.strip_widget.hide()
        self._position_widgets()
        self.update()
        # Plan A+: Hide BOTH the main HUD AND the Orb during inspection — ONLY show the sleek bottom-right MiniScanPill!
        self._saved_orb_pos = (self.orb.x, self.orb.y) if self.orb else (140, 560)
        self._bar_anim_active = False
        self._drawer_anim_active = False
        self.scan_pill.set_text(f"准备批量巡检（共 {len(queue)} 店）..." if is_batch else "准备加载资料库...")
        self.scan_pill.show_bottom_right(self._capture_excluded())
        self.cursor_glow.start(self._capture_excluded())
        self.state = "orb"
        self.drawer_widget.hide()
        self.bar_widget.hide()
        if self.cot_win is not None and self.cot_win.isVisible():
            self.cot_win.hide()
        self.hide()
        if self.orb:
            self.orb.hide()

        chat_mid = self.mod_cb.currentData()
        model_name = self.mod_cb.currentText()

        def _hide_cap():
            if self._exclude_ok and self._capture_excluded():
                return
            need_shield = (self.state != "orb") or (not self._capture_excluded())
            if need_shield:
                self._cap_hidden_ev.clear()
                self.sig.hide_for_cap.emit()
                self._cap_hidden_ev.wait(timeout=0.4)
                time.sleep(0.05)

        def _show_cap():
            if self._exclude_ok and self._capture_excluded():
                return
            need_restore = (self.state != "orb") or (not self._capture_excluded())
            if need_restore:
                self.sig.show_after_cap.emit()

        def _worker():
            if not is_batch:
                tgt = queue[0]
                prefer_incog = bool(tgt.get("incognito")) if tgt else bool(self.cfg.get("prefer_incognito", False))
                plat = (tgt.get("platform") if tgt else None) or self.cfg["platform"]
                try:
                    res = run_quick_scan(
                        nas_url=self.cfg["nas_url"],
                        operator=self.cfg["operator"],
                        platform=plat,
                        store_name="",
                        chat_model_id=chat_mid,
                        access_code=self.cfg.get("access_code", ""),
                        stop_event=self._scan_stop,
                        on_progress=lambda m, st=0, tot=0: self.sig.scan_progress.emit(st, tot, m),
                        model_name=model_name,
                        before_capture=_hide_cap,
                        after_capture=_show_cap,
                        prefer_incognito=prefer_incog,
                        target=tgt,
                        on_short_chain=self.sig.chain_updated.emit,
                        on_loading=self.sig.loading_progress.emit,
                    )
                except Exception as e:
                    res = {"ok": False, "reply": f"巡检异常：{e}"}
                self.sig.scan_finished.emit(res)
                return

            # Batch patrol plan: run each planned store sequentially; Esc/hotkey aborts whole queue cleanly
            total_tasks = 0
            total_rems = 0
            done_cnt = 0
            lines = []
            for idx, tgt in enumerate(queue, 1):
                if self._scan_stop.is_set():
                    lines.append(f"⏹ 第 {idx} 店「{tgt.get('name')}」起已因急停跳过")
                    break
                tname = tgt.get("name") or tgt.get("platform")
                plat = tgt.get("platform") or self.cfg["platform"]
                prefix = f"[店 {idx}/{len(queue)} · {tname}] "
                self.sig.scan_progress.emit(0, 0, f"{prefix}启动巡检...")
                try:
                    r_one = run_quick_scan(
                        nas_url=self.cfg["nas_url"],
                        operator=self.cfg["operator"],
                        platform=plat,
                        store_name="",
                        chat_model_id=chat_mid,
                        access_code=self.cfg.get("access_code", ""),
                        stop_event=self._scan_stop,
                        on_progress=lambda m, st=0, tot=0, pf=prefix: self.sig.scan_progress.emit(st, tot, pf + m),
                        model_name=model_name,
                        before_capture=_hide_cap,
                        after_capture=_show_cap,
                        prefer_incognito=bool(tgt.get("incognito")),
                        target=tgt,
                        on_short_chain=self.sig.chain_updated.emit,
                        on_loading=self.sig.loading_progress.emit,
                    )
                    if r_one.get("stopped"):
                        lines.append(f"⏹ {tname}（{plat}）：已手动急停")
                        break
                    done_cnt += 1
                    at = int(r_one.get("added_tasks") or 0)
                    ar = int(r_one.get("added_reminders") or 0)
                    total_tasks += at
                    total_rems += ar
                    st_icon = "✅" if r_one.get("ok") else "⚠️"
                    result = f"新增任务 {at} 条、提醒 {ar} 条" if r_one.get("ok") else r_one.get("reply", "巡检失败")
                    lines.append(f"{st_icon} {tname}（{plat}）：{result}")
                except Exception as e:
                    lines.append(f"⚠️ {tname}（{plat}）异常：{e}")

            summary_reply = (
                f"🗓 【批量巡检计划完成】共巡检 {done_cnt}/{len(queue)} 家店铺，"
                f"合计新增任务 {total_tasks} 条、提醒 {total_rems} 条：\n" + "\n".join(lines)
            )
            self.sig.scan_finished.emit({
                "ok": True,
                "reply": summary_reply,
                "added_tasks": total_tasks,
                "added_reminders": total_rems,
            })

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_stop_hotkey(self, spec: str, silent: bool = False) -> bool:
        monitor = self.cfg.get("monitor_hotkey") or "Ctrl+Alt+M"
        ok = self._hotkey_mgr.start(spec, monitor)
        self.scan_pill.monitor_lbl.setText(f"{monitor} 短链" if self._hotkey_mgr.monitor_ok else "监控键不可用")
        self.scan_pill.set_hotkey_label(spec if ok else "")
        if not silent:
            if ok:
                self.show_toast(f"⌨️ 急停热键已生效：{spec}")
            else:
                self.show_toast(f"⚠️ 急停热键 {spec} 注册失败（可能被占用）")
        return ok

    def _on_short_chain(self, state: dict):
        if self._scan_running:
            self._short_chain = state
            if self.short_cot_win and self.short_cot_win.isVisible():
                self.short_cot_win.set_state(state)

    def toggle_short_chain_panel(self):
        if not self._scan_running:
            return
        if self.short_cot_win is None:
            self.short_cot_win = LiveShortChainWindow()
        panel = self.short_cot_win
        if panel.isVisible():
            panel.hide()
            return
        panel.set_state(self._short_chain)
        _apply_click_through(panel)
        if self._capture_excluded():
            if not _exclude_from_capture(panel, True):
                self.scan_pill.set_text("系统无法排除监控窗口截图，已暂停显示")
                return
        else:
            _exclude_from_capture(panel, False)
        panel.show()
        panel.canvas.start_anim()
        if self.cursor_glow.isVisible():
            self.cursor_glow.raise_()

    def _handle_hotkey_raw(self):
        # Immediately trip the stop event from the hotkey thread so physical_agent halts with zero lag!
        if self._scan_running:
            self._scan_stop.set()
        self.sig.hotkey_stop.emit()

    def _handle_esc_raw(self):
        # Universal hardcoded physical Esc kill switch: ONLY triggers during active inspection (never interferes otherwise!)
        if self._scan_running and not self._scan_stop.is_set():
            self._scan_stop.set()
            self.sig.hotkey_stop.emit()

    def _on_hotkey_stop(self):
        hk = self.cfg.get("stop_hotkey") or "Ctrl+Alt+S"
        if self._scan_running:
            self.strip_lbl.setText(f"已触发急停（{hk}）...")
            self.scan_pill.set_text(f"已触发急停（{hk}）...")
            self.show_toast(f"⏹ 已通过热键 {hk} 触发急停")
        else:
            self.show_toast(f"⌨️ 急停热键 {hk} 正常就绪（当前未在巡检）", 1800)

    def _on_incog_toggled(self, checked: bool):
        self.cfg["prefer_incognito"] = bool(checked)
        save_config(self.cfg)
        self.show_toast("🕵️ 已开启：找不到窗口时启动无痕浏览器" if checked else "🌐 已切换：找不到窗口时启动常规浏览器", 2000)

    def stop_scan(self):
        self._scan_stop.set()
        self.strip_lbl.setText("正在急停...")
        self.scan_pill.set_text("正在急停...")

    def _on_loading_progress(self, name: str, completed: int, total: int):
        pill = self.scan_pill
        pill.monitor_lbl.hide()
        if name:
            pill.load_bar.setRange(0, total)
            pill.load_bar.setValue(completed)
            msg = f"加载中 {completed + 1}/{total} · {name}" if total else f"{name}加载中"
        else:
            pill.load_bar.setRange(0, 1)
            pill.load_bar.setValue(1)
            msg = f"已加载 {total} 份资料"
        pill.load_bar.show()
        self.strip_lbl.setText(msg)
        pill.set_text(pill.lbl.fontMetrics().elidedText(msg, Qt.TextElideMode.ElideRight, 215))

    def _on_scan_progress(self, step: int, total: int, msg: str):
        self.scan_pill.load_bar.hide()
        self.scan_pill.monitor_lbl.show()
        prefix = f"[{step}/{total}] " if total else ""
        full_msg = prefix + msg
        self.strip_lbl.setText(full_msg)
        self.scan_pill.set_text(full_msg)

    def _on_scan_finished(self, res: dict):
        self._scan_running = False
        self._short_chain = {}
        if self.short_cot_win:
            self.short_cot_win.hide()
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("▶ 巡检")
        self.stop_btn.hide()
        self.strip_visible = False
        self.strip_widget.hide()
        self.cursor_glow.hide()
        self.scan_pill.hide()
        self.scan_pill.load_bar.hide()
        self.scan_pill.monitor_lbl.show()
        self._position_widgets()
        self.update()
        # Restore the Orb cleanly where it was before inspection started (non-blocking WM_WAKE)
        if self.orb:
            ox, oy = getattr(self, "_saved_orb_pos", (self.orb.x, self.orb.y))
            self.orb.show_at(ox, oy)
        if res.get("auth_error"):
            self.prompt_access_code()
        added_t = int(res.get("added_tasks") or 0)
        added_r = int(res.get("added_reminders") or 0)
        reply_text = res.get("reply") or "巡检完成！"
        count_lines = []
        if "任务" not in reply_text:
            count_lines.append(f"新增任务 {added_t} 条")
        if "提醒" not in reply_text:
            count_lines.append(f"新增提醒 {added_r} 条")
        if count_lines:
            reply_text += "\n本次" + "，".join(count_lines) + "。"
        self.chat_msgs.append({"role": "ai", "text": reply_text})
        self._save_chat_history()
        self._notify_beep()
        summary_tip = (
            f"已中止：{res.get('reply', '')[:48]}｜新增任务 {added_t} 条，提醒 {added_r} 条"
            if res.get("stopped")
            else (f"新增任务 {added_t} 条，提醒 {added_r} 条，点击桌面呼吸球查看完整报告。" if res.get("ok") else (res.get("reply", "巡检失败")[:80]))
        )
        self._desktop_alert("🏁 巡检已结束" if res.get("ok") else "⚠️ 巡检未完成", summary_tip)
        if self.state == "drawer":
            self.drawer_mode = "chat"
            self._render_drawer()
        self._fetch_board_async()
        self._fetch_targets_async()

    # ── Assets & Desktop Alerts ──
    def _download_asset(self, url_or_path: str):
        p = Path(url_or_path)
        if p.exists():
            return p
        rel = str(url_or_path)
        if rel.startswith("/assets/"):
            rel = "/api/assets/" + rel[len("/assets/"):]
        if rel.startswith("/api/assets/") or rel.startswith(("http://", "https://")):
            full_url = rel if rel.startswith(("http://", "https://")) else (self.cfg["nas_url"].rstrip("/") + rel)
            DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
            fname = Path(rel.split("?")[0]).name or f"asset_{int(time.time())}.png"
            dest = DOWNLOADS_DIR / fname
            try:
                with httpx.Client(timeout=20.0, trust_env=False) as c:
                    r = c.get(full_url, headers=self._headers())
                    if r.status_code == 200:
                        dest.write_bytes(r.content)
                        return dest
            except Exception:
                return None
        return None

    def _open_asset(self, path_str: str, select: bool = False):
        def _w():
            p = self._download_asset(path_str)
            if p and p.exists():
                if select:
                    subprocess.Popen(["explorer", f"/select,{p}"])
                else:
                    os.startfile(str(p))
            else:
                self.sig.toast_sig.emit("⚠️ 附件下载失败", 2500)

        threading.Thread(target=_w, daemon=True).start()

    def _notify_beep(self):
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    def _desktop_alert(self, title: str, message: str):
        self._notify_beep()
        self.sig.alert_sig.emit(str(title), str(message))

    def _show_styled_alert(self, title: str, message: str):
        """Sleek frameless PyQt6 glowing sci-fi notification card (replaces ugly tkinter dialog!)."""
        w = QWidget()
        w.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        w.setFixedWidth(390)

        outer = QVBoxLayout(w)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame()
        card.setStyleSheet(
            "QFrame#alertCard {"
            "  background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1d2a37,stop:1 #121c25);"
            "  border: 1px solid rgba(68, 208, 238, 0.68);"
            "  border-radius: 12px;"
            "}"
        )
        card.setObjectName("alertCard")
        from PyQt6.QtWidgets import QGraphicsDropShadowEffect
        sh = QGraphicsDropShadowEffect(card)
        sh.setBlurRadius(20)
        sh.setOffset(0, 5)
        sh.setColor(QColor(0, 8, 16, 175))
        card.setGraphicsEffect(sh)

        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 14, 12)
        cl.setSpacing(7)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        dot = QLabel("●")
        dot.setStyleSheet("color:#38d2ee; font-size:10px; border:none; background:transparent;")
        hdr.addWidget(dot)
        tl = QLabel(title)
        tl.setWordWrap(True)
        tl.setStyleSheet("color:#7ee8fa; font-size:13px; font-weight:700; border:none; background:transparent;")
        hdr.addWidget(tl, 1)
        xbtn = QPushButton("✕")
        xbtn.setFixedSize(22, 22)
        xbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        xbtn.setStyleSheet(
            "QPushButton { background:transparent; border:none; color:#7f95a8; font-size:12px; border-radius:5px; }"
            "QPushButton:hover { color:#fb7185; background:rgba(244,63,94,0.14); }"
        )
        hdr.addWidget(xbtn)
        cl.addLayout(hdr)

        ml = QLabel(message)
        ml.setWordWrap(True)
        ml.setStyleSheet("color:#dce7f0; font-size:12px; line-height:1.45; border:none; background:transparent;")
        cl.addWidget(ml)

        foot = QHBoxLayout()
        foot.addStretch()
        ok = QPushButton("知道了")
        ok.setCursor(Qt.CursorShape.PointingHandCursor)
        ok.setStyleSheet(
            "QPushButton { background: rgba(20,184,224,0.22); color:#7ee8fa; border:1px solid rgba(56,208,240,0.58);"
            "border-radius:6px; padding:4px 16px; font-size:11.5px; font-weight:600; }"
            "QPushButton:hover { background: rgba(20,184,224,0.38); }"
        )
        foot.addWidget(ok)
        cl.addLayout(foot)
        outer.addWidget(card)
        w.adjustSize()

        scr = QApplication.primaryScreen().availableGeometry()
        idx = len([a for a in self._active_alerts if a.isVisible()])
        x = scr.right() - w.width() - 16
        y = scr.top() + 24 + idx * (w.height() + 6)
        w.move(x, y)

        def _dismiss():
            try:
                w.hide()
                if w in self._active_alerts:
                    self._active_alerts.remove(w)
                w.deleteLater()
            except RuntimeError:
                pass

        ok.clicked.connect(_dismiss)
        xbtn.clicked.connect(_dismiss)
        QTimer.singleShot(18000, _dismiss)
        self._active_alerts.append(w)
        w.show()
        w.raise_()
        _exclude_from_capture(w, self._capture_excluded())

    # ── System Tray & Windows Startup Toggle ──
    def _autostart_cmd(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        pyw = Path(sys.executable).with_name("pythonw.exe")
        exe = str(pyw if pyw.exists() else Path(sys.executable))
        return f'"{exe}" "{Path(__file__).with_name("main.py").resolve()}"'

    def _is_autostart_on(self) -> bool:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as k:
                val, _ = winreg.QueryValueEx(k, "StoreCopilotOps")
                return bool(val)
        except Exception:
            return False

    def _toggle_autostart(self, checked: bool):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
                if checked:
                    winreg.SetValueEx(k, "StoreCopilotOps", 0, winreg.REG_SZ, self._autostart_cmd())
                    self.show_toast("✅ 已开启开机自启")
                else:
                    try:
                        winreg.DeleteValue(k, "StoreCopilotOps")
                    except FileNotFoundError:
                        pass
                    self.show_toast("已关闭开机自启")
        except Exception as e:
            self.show_toast(f"⚠️ 设置失败：{e}")

    def _setup_tray(self):
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                self.tray = None
                return
            icon = QIcon(_pil_to_qpixmap(render_orb_rgba(size=64, badge_count=0, glow_phase=0.7)))
            self.tray = QSystemTrayIcon(icon, self)
            self.tray.setToolTip("StoreCopilot 运营助手")
            menu = QMenu()
            menu.setStyleSheet(
                "QMenu { background:#141e27; color:#eaf2f8; border:1px solid rgba(68,208,238,0.5); padding:4px; }"
                "QMenu::item { padding:6px 18px; border-radius:4px; }"
                "QMenu::item:selected { background:rgba(14,116,144,0.45); }"
            )
            act_show = QAction("显示 / 重置悬浮球位置", self)
            act_show.triggered.connect(self._reset_orb_home)
            act_targets = QAction("🏬 管理店铺 / 巡检目标", self)
            act_targets.triggered.connect(self.open_targets_modal)
            act_cfg = QAction("⚙ 连接配置 (NAS)", self)
            act_cfg.triggered.connect(lambda: self.open_setup_modal(False))
            act_auto = QAction("开机自动启动", self)
            act_auto.setCheckable(True)
            act_auto.setChecked(self._is_autostart_on())
            act_auto.triggered.connect(self._toggle_autostart)
            act_quit = QAction("退出 StoreCopilot", self)
            act_quit.triggered.connect(self.close_app)
            menu.addAction(act_show)
            menu.addAction(act_targets)
            menu.addAction(act_cfg)
            menu.addAction(act_auto)
            menu.addSeparator()
            menu.addAction(act_quit)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda r: self._reset_orb_home() if r == QSystemTrayIcon.ActivationReason.DoubleClick else None)
            self.tray.show()
        except Exception:
            self.tray = None

    def _reset_orb_home(self):
        if self.state != "orb":
            self.collapse_to_orb()
        elif self.orb:
            self.orb.show_at(140, 560)

    def close_app(self):
        self._scan_stop.set()
        self.cursor_glow.close()
        if self.cot_win is not None:
            try:
                self.cot_win.close()
            except Exception:
                pass
        if self.short_cot_win:
            self.short_cot_win.close()
        if getattr(self, "_hotkey_mgr", None):
            self._hotkey_mgr.stop()
        if getattr(self, "tray", None):
            self.tray.hide()
        if self.orb:
            self.orb.destroy()
        QApplication.quit()
        os._exit(0)


class _PasteLineEdit(QLineEdit):
    """QLineEdit that intercepts Ctrl+V image paste straight into the AI chat."""

    def __init__(self, on_image_cb):
        super().__init__()
        self._on_image_cb = on_image_cb

    def keyPressEvent(self, e):
        if e.matches(e.StandardKey.Paste) if hasattr(e, "StandardKey") else (
            (e.modifiers() & Qt.KeyboardModifier.ControlModifier) and e.key() == Qt.Key.Key_V
        ):
            cb = QApplication.clipboard()
            md = cb.mimeData()
            if md and md.hasImage():
                img = cb.image()
                if not img.isNull():
                    self._on_image_cb(img)
                    return
        super().keyPressEvent(e)


def run_hud():
    # Install persistent crash/exception logging so any future freeze/exit leaves exact traceback
    log_path = APP_DIR / "client_debug.log"
    try:
        lf = open(log_path, "a", encoding="utf-8", buffering=1)
        lf.write(f"\n=== StoreCopilot start {datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
        faulthandler.enable(lf)

        def _ex_hook(etype, val, tb):
            lf.write("".join(traceback.format_exception(etype, val, tb)) + "\n")
            lf.flush()

        def _th_hook(args):
            lf.write(f"[Thread {args.thread.name if args.thread else '?'}] " + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)) + "\n")
            lf.flush()

        sys.excepthook = _ex_hook
        threading.excepthook = _th_hook
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    hud = StoreCopilotHud()
    # Starts hidden as the untouched pure transparent circular Orb (orb_thread.py)!
    sys.exit(app.exec())


if __name__ == "__main__":
    run_hud()
