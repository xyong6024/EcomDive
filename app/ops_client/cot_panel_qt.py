"""
Standalone Dark-Glass Organic Neural CoT Panel (PyQt6).
- Frameless true-alpha rounded window with WDA_EXCLUDEFROMCAPTURE (invisible to AI screenshots).
- 360-degree radial cubic-Bezier tendrils radiating from center Store Core orb.
- Dual glow:
    1) Static soft multi-layer bloom along cables & nodes.
    2) Smooth ~30fps animated flowing light beads & comet pulses traveling root -> tip.
- Dynamic neuron sizing: older slices smaller -> newer / imminent deadline / rollback larger with pulsing halo.
- Interactive: drag-pan, mouse-wheel zoom, click neuron -> floating inspector card with sparkline
  & live status actions (成功结案 / 止损结案 / 恢复追踪) backed by POST /api/targets/{tid}/memory.
"""

import ctypes
import json
import math
import re
import threading
from datetime import date, datetime

import httpx
from PyQt6.QtCore import (
    QPointF,
    QRectF,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


def _exclude_from_capture(widget, exclude: bool = True) -> bool:
    """Toggle WDA_EXCLUDEFROMCAPTURE (0x11) vs WDA_NONE (0x00) for screen recording compatibility."""
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.SetWindowDisplayAffinity.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.SetWindowDisplayAffinity.restype = ctypes.c_bool
        return bool(u.SetWindowDisplayAffinity(hwnd, 0x00000011 if exclude else 0x00000000))
    except Exception:
        return False


def _status_meta(st_raw: str) -> dict:
    s = str(st_raw or "tracking").strip().lower()
    if s in ("validated", "closed"):
        return {
            "key": "validated",
            "label": "成功结案",
            "c1": "#10b981",
            "c2": "#34d399",
            "speed": 0.16,
            "active": False,
        }
    if s in ("stopped", "stop_loss"):
        return {
            "key": "stopped",
            "label": "止损结案",
            "c1": "#475569",
            "c2": "#64748b",
            "speed": 0.08,
            "active": False,
        }
    if s in ("rollback_next", "rollback"):
        return {
            "key": "rollback_next",
            "label": "回滚续跑",
            "c1": "#f43f5e",
            "c2": "#a78bfa",
            "speed": 0.36,
            "active": True,
        }
    return {
        "key": "tracking",
        "label": "追踪中",
        "c1": "#0ea5e9",
        "c2": "#38d2ee",
        "speed": 0.27,
        "active": True,
    }


def _days_until(date_str: str):
    if not date_str:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(date_str))
    if not m:
        return None
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return (d - date.today()).days
    except Exception:
        return None


def _parse_memory(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _case_tokens(c: dict) -> set:
    txt = f"{c.get('subject', '')} {c.get('hypothesis', '')}".upper()
    return set(re.findall(r"[A-Z0-9]{5,}", txt)[:6])


def _rgba(hex_str: str, alpha: int) -> QColor:
    c = QColor(hex_str)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def _build_cubic_path(x1: float, y1: float, x2: float, y2: float, bend: float = 0.24, seed: int = 0) -> QPainterPath:
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    sign = 1.0 if (seed % 2 == 0) else -1.0
    w1 = bend * length * sign
    w2 = -bend * 0.65 * length * sign
    c1x = x1 + dx * 0.34 + nx * w1
    c1y = y1 + dy * 0.34 + ny * w1
    c2x = x1 + dx * 0.68 + nx * w2
    c2y = y1 + dy * 0.68 + ny * w2
    path = QPainterPath()
    path.moveTo(x1, y1)
    path.cubicTo(c1x, c1y, c2x, c2y, x2, y2)
    return path


def _subpath_window(path: QPainterPath, t0: float, t1: float, steps: int = 12) -> QPainterPath:
    """Sample a smooth glowing comet tail segment along a cubic Bezier path."""
    sub = QPainterPath()
    t0 = max(0.0, min(1.0, t0))
    t1 = max(0.0, min(1.0, t1))
    if t1 <= t0 + 0.002:
        return sub
    p0 = path.pointAtPercent(t0)
    sub.moveTo(p0)
    for i in range(1, steps + 1):
        t = t0 + (t1 - t0) * (i / steps)
        sub.lineTo(path.pointAtPercent(t))
    return sub


class _SparklineWidget(QWidget):
    """Tiny glowing curve inside the floating node inspector card."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(36)
        self._count = 2
        self._color = "#38d2ee"

    def set_data(self, slice_count: int, color_hex: str):
        self._count = max(2, int(slice_count or 2))
        self._color = color_hex or "#38d2ee"
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = max(20.0, self.width() - 8.0)
        h = max(14.0, self.height() - 8.0)
        n = self._count
        pts = []
        for i in range(n):
            x = 4.0 + (i / max(1, n - 1)) * w
            y = 4.0 + h - ((i + 1) / n) * (h * 0.62) - math.sin(i * 1.9) * (h * 0.16)
            pts.append(QPointF(x, max(4.0, min(self.height() - 4.0, y))))

        path = QPainterPath()
        path.moveTo(pts[0])
        for i in range(1, len(pts)):
            mid_x = (pts[i - 1].x() + pts[i].x()) * 0.5
            path.cubicTo(mid_x, pts[i - 1].y(), mid_x, pts[i].y(), pts[i].x(), pts[i].y())

        # Baseline faint guide
        p.setPen(QPen(_rgba("#64748b", 55), 1, Qt.PenStyle.DashLine))
        p.drawLine(4, int(self.height() - 6), int(self.width() - 4), int(self.height() - 6))
        # Static glow + crisp line
        p.setPen(QPen(_rgba(self._color, 70), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)
        p.setPen(QPen(QColor(self._color), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)
        # End bead
        last = pts[-1]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_rgba(self._color, 110))
        p.drawEllipse(last, 5.5, 5.5)
        p.setBrush(QColor("#e0f9ff"))
        p.drawEllipse(last, 2.5, 2.5)
        p.end()


class _NeuralCanvas(QWidget):
    """360-degree organic neural constellation canvas with dual glow + flowing light beads."""

    node_clicked = pyqtSignal(dict)
    core_clicked = pyqtSignal()
    zoom_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self._target = None
        self._filter = "all"
        self._selected_key = ""
        self._hover_key = ""

        # Pan / zoom camera in scene coordinates (origin = center core)
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._dragging = False
        self._drag_moved = False
        self._drag_start = QPointF(0.0, 0.0)
        self._pan_start = QPointF(0.0, 0.0)

        # Precomputed layout caches (rebuilt when data/filter changes)
        self._chains = []
        self._nodes = []       # list of hit-testable node dicts
        self._synapses = []    # cross-chain shared SKU hairlines
        self._core_r = 54.0

        # Smooth ~30fps animation phase
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def start_anim(self):
        if not self._timer.isActive():
            self._timer.start()

    def stop_anim(self):
        if self._timer.isActive():
            self._timer.stop()

    def _tick(self):
        if not self.isVisible():
            return
        self._t += 0.033
        self.update()

    def set_data(self, target: dict, status_filter: str = "all"):
        self._target = target
        self._filter = status_filter or "all"
        self._rebuild_graph()
        self.update()

    def set_selected(self, node_key: str):
        self._selected_key = node_key or ""
        self.update()

    def reset_view(self):
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.zoom_changed.emit(self._zoom)
        self.update()

    def step_zoom(self, factor: float):
        self._zoom = max(0.45, min(2.2, self._zoom * factor))
        self.zoom_changed.emit(self._zoom)
        self.update()

    def counts(self):
        if not self._target:
            return (0, 0)
        mem = _parse_memory(self._target.get("memory_json"))
        active = mem.get("active_cases") if isinstance(mem.get("active_cases"), list) else []
        return (len(self._chains), len(active))

    def _rebuild_graph(self):
        self._chains = []
        self._nodes = []
        self._synapses = []
        if not self._target:
            return

        mem = _parse_memory(self._target.get("memory_json"))
        raw_act = mem.get("active_cases") if isinstance(mem.get("active_cases"), list) else []
        raw_arch = mem.get("archived_cases") if isinstance(mem.get("archived_cases"), list) else []

        combined = []
        for i, c in enumerate(raw_act):
            if isinstance(c, dict):
                item = dict(c)
                item["_bucket"] = "active"
                item["_orig_idx"] = i
                combined.append(item)
        for i, c in enumerate(raw_arch):
            if isinstance(c, dict):
                item = dict(c)
                item["_bucket"] = "archived"
                item["_orig_idx"] = i
                combined.append(item)

        filtered = []
        for c in combined:
            meta = _status_meta(c.get("status"))
            if self._filter == "all" or meta["key"] == self._filter:
                filtered.append((c, meta))

        n = len(filtered)
        chain_mids = []
        valid_keys = set()

        for idx, (c, meta) in enumerate(filtered):
            angle = (-math.pi * 0.80) + (idx / max(1, n)) * (math.pi * 2.0) + (-0.10 if idx % 2 == 0 else 0.12)
            slices = c.get("slices") if isinstance(c.get("slices"), list) and c.get("slices") else ["初始观察"]
            total_nodes = len(slices)
            base_dist = 112.0
            step_dist = min(82.0, 200.0 / max(2, total_nodes))
            days_left = _days_until(c.get("max_window_until"))
            is_urgent = bool(meta["active"] and days_left is not None and days_left <= 2)
            tip_color = "#f59e0b" if is_urgent else meta["c2"]

            pts = []
            for s, stxt in enumerate(slices):
                wave = math.sin(s * 1.15 + idx * 1.7) * 0.17
                a = angle + wave
                dist = base_dist + s * step_dist
                pts.append({
                    "x": math.cos(a) * dist,
                    "y": math.sin(a) * dist,
                    "text": str(stxt or ""),
                    "slice_idx": s,
                })

            segs = []
            px, py = 0.0, 0.0
            for s, pt in enumerate(pts):
                segs.append({
                    "path": _build_cubic_path(px, py, pt["x"], pt["y"], 0.23 if s == 0 else 0.18, idx + s),
                    "is_last": (s == total_nodes - 1),
                    "s": s,
                    "phase_off": (idx * 0.29 + s * 0.17) % 1.0,
                })
                px, py = pt["x"], pt["y"]

            rollback_branch = None
            if meta["key"] == "rollback_next" and pts:
                pivot = pts[max(0, len(pts) - 2)]
                bx = pivot["x"] + math.cos(angle + 0.72) * 72.0
                by = pivot["y"] + math.sin(angle + 0.72) * 72.0
                rollback_branch = {
                    "path": _build_cubic_path(pivot["x"], pivot["y"], bx, by, 0.28, idx + 9),
                    "x": bx,
                    "y": by,
                }

            chain_info = {
                "idx": idx,
                "case": c,
                "meta": meta,
                "angle": angle,
                "days_left": days_left,
                "is_urgent": is_urgent,
                "tip_color": tip_color,
                "segs": segs,
                "pts": pts,
                "rollback_branch": rollback_branch,
                "tokens": _case_tokens(c),
            }
            self._chains.append(chain_info)
            chain_mids.append((chain_info, pts[len(pts) // 2]))

            for s, pt in enumerate(pts):
                is_last = (s == total_nodes - 1)
                key = f"{idx}:{s}"
                valid_keys.add(key)
                # Dynamic neuron sizing: older slices smaller -> newer / urgent / near deadline larger!
                base_r = 5.5 + (s / max(1, total_nodes - 1)) * 4.2
                if is_last:
                    if is_urgent:
                        r = 15.0
                    elif meta["key"] == "rollback_next":
                        r = 14.0
                    elif meta["active"]:
                        r = 12.5
                    elif meta["key"] == "validated":
                        r = 12.5
                    else:
                        r = 9.5
                else:
                    r = base_r

                self._nodes.append({
                    "key": key,
                    "chain_idx": idx,
                    "slice_idx": s,
                    "slice_total": total_nodes,
                    "slice_text": pt["text"],
                    "x": pt["x"],
                    "y": pt["y"],
                    "r": r,
                    "is_last": is_last,
                    "case": c,
                    "meta": meta,
                    "days_left": days_left,
                    "is_urgent": is_urgent,
                    "fill_color": "#f59e0b" if (is_last and is_urgent) else (tip_color if is_last else meta["c1"]),
                    "angle": angle,
                    "target_id": self._target.get("id"),
                })

        # Cross-synapse gossamer hairlines for cases sharing SKU/entity tokens
        for i in range(len(chain_mids)):
            for j in range(i + 1, len(chain_mids)):
                ci, pi = chain_mids[i]
                cj, pj = chain_mids[j]
                if ci["tokens"] and (ci["tokens"] & cj["tokens"]):
                    self._synapses.append(_build_cubic_path(pi["x"], pi["y"], pj["x"], pj["y"], 0.25, i + j))

        if self._selected_key and self._selected_key not in valid_keys:
            self._selected_key = ""

    def _scene_to_screen(self, sx: float, sy: float) -> QPointF:
        return QPointF(
            self.width() * 0.5 + self._pan.x() + sx * self._zoom,
            self.height() * 0.5 + self._pan.y() + sy * self._zoom,
        )

    def _screen_to_scene(self, pos: QPointF) -> QPointF:
        return QPointF(
            (pos.x() - self.width() * 0.5 - self._pan.x()) / self._zoom,
            (pos.y() - self.height() * 0.5 - self._pan.y()) / self._zoom,
        )

    def _hit_test(self, pos: QPointF):
        sp = self._screen_to_scene(pos)
        best = None
        best_d = 1e9
        for nd in self._nodes:
            d = math.hypot(sp.x() - nd["x"], sp.y() - nd["y"])
            if d <= max(nd["r"] + 8.0, 14.0) and d < best_d:
                best = nd
                best_d = d
        return best

    def _hit_core(self, pos: QPointF) -> bool:
        sp = self._screen_to_scene(pos)
        return math.hypot(sp.x(), sp.y()) <= self._core_r + 6.0

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            return
        self.step_zoom(1.12 if delta > 0 else 1.0 / 1.12)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_start = event.position()
            self._pan_start = QPointF(self._pan)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._dragging:
            dx = pos.x() - self._drag_start.x()
            dy = pos.y() - self._drag_start.y()
            if math.hypot(dx, dy) > 4.0:
                self._drag_moved = True
            self._pan = QPointF(self._pan_start.x() + dx, self._pan_start.y() + dy)
            self.update()
            return
        hit = self._hit_test(pos)
        new_hover = hit["key"] if hit else ("__core__" if self._hit_core(pos) else "")
        if new_hover != self._hover_key:
            self._hover_key = new_hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if new_hover else Qt.CursorShape.OpenHandCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if not self._drag_moved:
                hit = self._hit_test(event.position())
                if hit:
                    self._selected_key = hit["key"]
                    self.node_clicked.emit(hit)
                    self.update()
                else:
                    self._selected_key = ""
                    self.core_clicked.emit()
                    self.update()
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = float(self.width()), float(self.height())
        # Subtle dot matrix across deep cosmic obsidian background
        p.fillRect(self.rect(), QColor(6, 11, 19, 240))
        dot_pen = QPen(QColor(135, 195, 220, 20), 1.2)
        p.setPen(dot_pen)
        step = 32
        for gx in range(16, int(w), step):
            for gy in range(16, int(h), step):
                p.drawPoint(gx, gy)

        # Restrained deep ambient nebula halo behind core (keeps dark space high-contrast!)
        cx_scr = w * 0.5 + self._pan.x()
        cy_scr = h * 0.5 + self._pan.y()
        neb = QRadialGradient(cx_scr, cy_scr, max(220.0, 310.0 * self._zoom))
        neb.setColorAt(0.0, QColor(14, 155, 220, 34))
        neb.setColorAt(0.45, QColor(20, 52, 98, 16))
        neb.setColorAt(1.0, QColor(6, 11, 19, 0))
        p.fillRect(self.rect(), QBrush(neb))

        # Apply camera transform
        p.save()
        p.translate(cx_scr, cy_scr)
        p.scale(self._zoom, self._zoom)

        # Ultra-delicate sci-fi concentric orbital rings
        for idx, rr in enumerate((98.0, 186.0, 290.0)):
            pen = QPen(QColor(95, 195, 225, max(8, 22 - idx * 6)), 0.9)
            if idx == 1:
                pen.setDashPattern([4, 9])
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(0, 0), rr, rr)

        # Cross-synapse dashed hairlines (shared SKU tokens)
        if self._synapses:
            syn_pen = QPen(QColor(125, 211, 232, 56), 1.0)
            syn_pen.setDashPattern([3, 6])
            p.setPen(syn_pen)
            for sp in self._synapses:
                p.drawPath(sp)

        sel_chain_prefix = self._selected_key.split(":")[0] + ":" if ":" in self._selected_key else ""

        # ── Layer 1: Cables (static multi-layer glow + flowing light beads root -> tip!) ──
        for ch in self._chains:
            idx = ch["idx"]
            meta = ch["meta"]
            is_sel_chain = bool(sel_chain_prefix and f"{idx}:" == sel_chain_prefix)
            dim = 0.25 if (sel_chain_prefix and not is_sel_chain) else 1.0
            c1 = QColor(meta["c1"])
            c2 = QColor(ch["tip_color"])

            for seg in ch["segs"]:
                path = seg["path"]
                is_last = seg["is_last"]
                sw = (2.2 if ch["is_urgent"] else 1.8) if is_last else (1.35 + seg["s"] * 0.15)
                p0 = path.pointAtPercent(0.0)
                p1 = path.pointAtPercent(1.0)
                grad = QLinearGradient(p0, p1)
                c1a = QColor(c1); c1a.setAlpha(int(210 * dim))
                c2a = QColor(c2); c2a.setAlpha(int(250 * dim))
                grad.setColorAt(0.0, c1a)
                grad.setColorAt(1.0, c2a)

                # Soft multi-layer fiber-optic aura bloom
                bloom_a = QColor(c2); bloom_a.setAlpha(int(24 * dim))
                p.setPen(QPen(bloom_a, sw * 5.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPath(path)
                bloom_b = QColor(c2); bloom_b.setAlpha(int(56 * dim))
                p.setPen(QPen(bloom_b, sw * 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPath(path)
                # Core crisp gradient fiber + delicate white-hot filament sheen
                p.setPen(QPen(QBrush(grad), sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPath(path)
                if meta["key"] != "stopped":
                    sheen = QColor(235, 250, 255, int(115 * dim))
                    p.setPen(QPen(sheen, max(0.75, sw * 0.42), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawPath(path)

                # Flowing light pulse + traveling bright comet bead (root -> tip)
                if meta["active"] or is_sel_chain:
                    head = (self._t * meta["speed"] + seg["phase_off"]) % 1.0
                    tail = max(0.0, head - 0.26)
                    comet = _subpath_window(path, tail, head, 10)
                    if not comet.isEmpty():
                        cp0 = path.pointAtPercent(tail)
                        cp1 = path.pointAtPercent(head)
                        cgrad = QLinearGradient(cp0, cp1)
                        cgrad.setColorAt(0.0, QColor(224, 249, 255, 0))
                        cgrad.setColorAt(0.75, QColor(c2.red(), c2.green(), c2.blue(), int(205 * dim)))
                        cgrad.setColorAt(1.0, QColor(255, 255, 255, int(245 * dim)))
                        p.setPen(QPen(QBrush(cgrad), sw * 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawPath(comet)

                    # Bright traveling orb head
                    bead = path.pointAtPercent(head)
                    br = (4.6 if is_last else 3.4) * (1.15 if ch["is_urgent"] else 1.0)
                    rg = QRadialGradient(bead, br * 2.6)
                    rg.setColorAt(0.0, QColor(255, 255, 255, int(245 * dim)))
                    rg.setColorAt(0.35, QColor(c2.red(), c2.green(), c2.blue(), int(185 * dim)))
                    rg.setColorAt(1.0, QColor(c2.red(), c2.green(), c2.blue(), 0))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QBrush(rg))
                    p.drawEllipse(bead, br * 2.6, br * 2.6)

            # Aborted rollback dashed twig
            rb = ch["rollback_branch"]
            if rb is not None:
                rpen = QPen(QColor(244, 63, 94, int(165 * dim)), 1.5)
                rpen.setDashPattern([5, 5])
                p.setPen(rpen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(rb["path"])
                p.setBrush(QColor(244, 63, 94, int(52 * dim)))
                rpen2 = QPen(QColor(244, 63, 94, int(195 * dim)), 1.4)
                rpen2.setDashPattern([2, 2])
                p.setPen(rpen2)
                p.drawEllipse(QPointF(rb["x"], rb["y"]), 6.5, 6.5)
                f = QFont("Microsoft YaHei UI", 8)
                p.setFont(f)
                p.setPen(QColor(253, 164, 175, int(195 * dim)))
                p.drawText(QRectF(rb["x"] - 42, rb["y"] + 9, 84, 16), Qt.AlignmentFlag.AlignCenter, "已回滚废弃")

        # ── Layer 2: Translucent Outer-Glow Energy-Orb Neurons (NO dark donut!) ──
        for nd in self._nodes:
            is_sel_chain = bool(sel_chain_prefix and nd["key"].startswith(sel_chain_prefix))
            dim = 0.26 if (sel_chain_prefix and not is_sel_chain) else 1.0
            is_exact = (nd["key"] == self._selected_key)
            is_hover = (nd["key"] == self._hover_key)
            x, y, r = nd["x"], nd["y"], nd["r"]
            fc = QColor(nd["fill_color"])
            meta = nd["meta"]
            is_stopped = (meta["key"] == "stopped")

            # Animated subtle breathing pulse ring on active/urgent/selected terminal nodes
            if (nd["is_last"] and (meta["active"] or nd["is_urgent"])) or is_exact:
                pulse = (self._t * 0.85 + nd["chain_idx"] * 0.37) % 1.0
                pr = r + 3.0 + pulse * 16.0
                pa = int((1.0 - pulse) * 125 * dim)
                p.setPen(QPen(QColor(fc.red(), fc.green(), fc.blue(), pa), 1.3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), pr, pr)

            # Wide luminous outer glow bloom (authentic energy halo!)
            halo_r = r * (3.4 if (is_exact or is_hover) else (2.9 if nd["is_last"] else 2.6))
            hg = QRadialGradient(QPointF(x, y), halo_r)
            hg.setColorAt(0.0, QColor(fc.red(), fc.green(), fc.blue(), int((140 if not is_stopped else 65) * dim)))
            hg.setColorAt(0.32, QColor(fc.red(), fc.green(), fc.blue(), int((85 if not is_stopped else 30) * dim)))
            hg.setColorAt(0.68, QColor(fc.red(), fc.green(), fc.blue(), int((26 if not is_stopped else 10) * dim)))
            hg.setColorAt(1.0, QColor(fc.red(), fc.green(), fc.blue(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(hg))
            p.drawEllipse(QPointF(x, y), halo_r, halo_r)

            # Translucent glowing glass sphere body (replaces heavy black donut!)
            orb_g = QRadialGradient(QPointF(x, y), r)
            if is_stopped:
                orb_g.setColorAt(0.0, QColor(148, 163, 184, int(130 * dim)))
                orb_g.setColorAt(0.72, QColor(71, 85, 105, int(92 * dim)))
                orb_g.setColorAt(1.0, QColor(51, 65, 85, int(55 * dim)))
            else:
                orb_g.setColorAt(0.0, QColor(255, 255, 255, int(235 * dim)))
                orb_g.setColorAt(0.30, QColor(fc.red(), fc.green(), fc.blue(), int(218 * dim)))
                orb_g.setColorAt(0.72, QColor(fc.red(), fc.green(), fc.blue(), int(115 * dim)))
                orb_g.setColorAt(1.0, QColor(fc.red(), fc.green(), fc.blue(), int(46 * dim)))
            p.setBrush(QBrush(orb_g))
            rim_a = int((235 if is_exact else (210 if is_hover else 175)) * dim)
            p.setPen(QPen(QColor(min(255, fc.red() + 45), min(255, fc.green() + 45), min(255, fc.blue() + 45), rim_a), 2.0 if is_exact else 1.25))
            p.drawEllipse(QPointF(x, y), r, r)

            # Bright white-hot outer-glowing center star dot
            if not is_stopped:
                dot_r = max(2.6, r * 0.42)
                dg = QRadialGradient(QPointF(x, y), dot_r * 1.9)
                dg.setColorAt(0.0, QColor(255, 255, 255, int(250 * dim)))
                dg.setColorAt(0.45, QColor(fc.red(), fc.green(), fc.blue(), int(215 * dim)))
                dg.setColorAt(1.0, QColor(fc.red(), fc.green(), fc.blue(), 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(dg))
                p.drawEllipse(QPointF(x, y), dot_r * 1.9, dot_r * 1.9)

            # Status glyph inside closed terminal beads
            if nd["is_last"] and meta["key"] == "validated":
                p.setFont(QFont("Segoe UI Symbol", 10, QFont.Weight.Bold))
                p.setPen(QColor(6, 52, 26, int(245 * dim)))
                p.drawText(QRectF(x - r, y - r, r * 2, r * 2), Qt.AlignmentFlag.AlignCenter, "✓")
            elif nd["is_last"] and is_stopped:
                p.setFont(QFont("Segoe UI Symbol", 9, QFont.Weight.Bold))
                p.setPen(QColor(226, 232, 240, int(215 * dim)))
                p.drawText(QRectF(x - r, y - r, r * 2, r * 2), Qt.AlignmentFlag.AlignCenter, "×")

            # Clean refined typography & airy translucent pill labels
            if nd.get("live_label"):
                p.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.Medium))
                p.setPen(QColor(nd["label_color"]))
                p.drawText(nd["label_rect"], Qt.AlignmentFlag.AlignVCenter | nd["align"],
                           p.fontMetrics().elidedText(nd["live_label"], Qt.TextElideMode.ElideRight, 194))
            elif nd.get("live"):
                continue
            elif nd["is_last"]:
                subj = str(nd["case"].get("subject") or "未命名议题")
                short_s = subj if len(subj) <= 16 else (subj[:15] + "…")
                f_lbl = QFont("Microsoft YaHei UI", 9, QFont.Weight.Medium)
                p.setFont(f_lbl)
                fm = p.fontMetrics()
                bw = max(86.0, fm.horizontalAdvance(short_s) + 22.0)
                bh = 25.0
                side_right = math.cos(nd["angle"]) >= 0
                lx = x + (r + 14.0 if side_right else -(r + 14.0 + bw))
                ly = y - bh * 0.5
                pill_rect = QRectF(lx, ly, bw, bh)
                p.setBrush(QColor(9, 17, 29, int(192 * dim)))
                p.setPen(QPen(QColor(168, 212, 232, int((155 if is_exact else 68) * dim)), 0.95))
                p.drawRoundedRect(pill_rect, 7.0, 7.0)
                p.setPen(QColor(236, 245, 252, int(245 * dim)))
                p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, short_s)

                dl = nd["days_left"]
                if dl is not None and meta["active"]:
                    dl_txt = f"逾期 {abs(dl)} 天" if dl < 0 else ("今日复盘" if dl == 0 else f"余 {dl} 天")
                    p.setFont(QFont("Microsoft YaHei UI", 8, QFont.Weight.Normal))
                    p.setPen(QColor(251, 191, 36, int(235 * dim)) if nd["is_urgent"] else QColor(148, 210, 228, int(215 * dim)))
                    p.drawText(QRectF(x - 46, y + r + 5, 92, 16), Qt.AlignmentFlag.AlignCenter, dl_txt)
            else:
                dm = re.search(r"\d{4}-(\d{2}-\d{2})", nd["slice_text"])
                day_lbl = dm.group(1) if dm else f"S{nd['slice_idx'] + 1}"
                p.setFont(QFont("Segoe UI", 8, QFont.Weight.Medium))
                p.setPen(QColor(148, 172, 192, int(210 * dim)))
                p.drawText(QRectF(x - 28, y + r + 4, 56, 15), Qt.AlignmentFlag.AlignCenter, day_lbl)

        # ── Layer 3: Hollow Sci-Fi Cosmic Store Core (NO solid marble ball!) ──
        core_pulse = (math.sin(self._t * 1.7) + 1.0) * 0.5
        # Soft wide outward halo ring (never washes out interior text!)
        cg_halo = QRadialGradient(QPointF(0, 0), self._core_r * 2.15)
        cg_halo.setColorAt(0.0, QColor(56, 210, 238, 0))
        cg_halo.setColorAt(0.42, QColor(56, 210, 238, int(18 + core_pulse * 12)))
        cg_halo.setColorAt(0.50, QColor(56, 210, 238, int(82 + core_pulse * 22)))
        cg_halo.setColorAt(0.64, QColor(14, 165, 233, 28))
        cg_halo.setColorAt(1.0, QColor(6, 11, 19, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(cg_halo))
        p.drawEllipse(QPointF(0, 0), self._core_r * 2.15, self._core_r * 2.15)

        # Delicate sci-fi radar spokes + endpoint micro-nodes
        spoke_pen = QPen(QColor(100, 195, 225, 42), 0.9)
        p.setPen(spoke_pen)
        for k in range(8):
            ang = k * (math.pi / 4.0) + self._t * 0.04
            x1, y1 = math.cos(ang) * (self._core_r + 6.0), math.sin(ang) * (self._core_r + 6.0)
            r_end = self._core_r + (28.0 if k % 2 == 0 else 18.0)
            x2, y2 = math.cos(ang) * r_end, math.sin(ang) * r_end
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            p.setBrush(QColor(125, 211, 232, 95))
            p.drawEllipse(QPointF(x2, y2), 1.9, 1.9)

        # Outer thin dashed orbital collar
        collar_pen = QPen(QColor(82, 208, 238, 62), 0.95)
        collar_pen.setDashPattern([6, 6])
        p.setPen(collar_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(0, 0), self._core_r + 14.0, self._core_r + 14.0)

        # Gentle expanding pulse wave
        ring_p = (self._t * 0.45) % 1.0
        p.setPen(QPen(QColor(95, 220, 248, int((1.0 - ring_p) * 90)), 1.1))
        p.drawEllipse(QPointF(0, 0), self._core_r + 4.0 + ring_p * 26.0, self._core_r + 4.0 + ring_p * 26.0)

        # Hollow dark-glass interior with subtle edge-lit inner glow rim
        inner_g = QRadialGradient(QPointF(0, 0), self._core_r)
        inner_g.setColorAt(0.0, QColor(8, 16, 28, 238))
        inner_g.setColorAt(0.76, QColor(10, 24, 42, 228))
        inner_g.setColorAt(0.95, QColor(28, 128, 178, 125))
        inner_g.setColorAt(1.0, QColor(103, 232, 249, 190))
        p.setBrush(QBrush(inner_g))
        p.setPen(QPen(QColor(103, 232, 249, 220), 1.8))
        p.drawEllipse(QPointF(0, 0), self._core_r, self._core_r)

        # Thin inner hairline ring
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(125, 225, 250, 62), 0.9))
        p.drawEllipse(QPointF(0, 0), self._core_r - 6.0, self._core_r - 6.0)

        # Clean crisp Store Core label + inner name pill (full readable text!)
        store_name = str((self._target or {}).get("name") or "未选店铺")
        plat_name = str((self._target or {}).get("platform") or "")
        p.setPen(QColor(238, 248, 255, 245))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        p.drawText(QRectF(-self._core_r + 6, -24, self._core_r * 2 - 12, 18), Qt.AlignmentFlag.AlignCenter, "Store Core")

        f_sn = QFont("Segoe UI", 7, QFont.Weight.Medium)
        p.setFont(f_sn)
        sn_disp = store_name if len(store_name) <= 14 else (store_name[:13] + "…")
        sn_w = min(self._core_r * 2 - 16, max(54.0, p.fontMetrics().horizontalAdvance(sn_disp) + 12.0))
        sn_rect = QRectF(-sn_w * 0.5, -3.0, sn_w, 17.0)
        p.setBrush(QColor(12, 30, 48, 210))
        p.setPen(QPen(QColor(103, 232, 249, 105), 0.85))
        p.drawRoundedRect(sn_rect, 8.0, 8.0)
        p.setPen(QColor(186, 235, 252, 235))
        p.drawText(sn_rect, Qt.AlignmentFlag.AlignCenter, sn_disp)

        if plat_name:
            p.setPen(QColor(125, 175, 200, 195))
            p.setFont(QFont("Segoe UI", 7))
            p.drawText(QRectF(-self._core_r + 8, 17, self._core_r * 2 - 16, 14), Qt.AlignmentFlag.AlignCenter, plat_name)

        if not self._chains and not (self._target or {}).get("live"):
            p.setPen(QColor(124, 150, 170))
            p.setFont(QFont("Microsoft YaHei UI", 10))
            msg = "当前筛选下暂无思维链议题（跑一轮巡检会自动生长神经元）" if self._target else "请先添加店铺并完成一次巡检"
            p.drawText(QRectF(-240, 82, 480, 26), Qt.AlignmentFlag.AlignCenter, msg)

        p.restore()
        p.end()


class NeuralCotWindow(QWidget):
    """Frameless dark-glass standalone floating Neural CoT panel opened from the HUD capsule."""

    _mem_saved = pyqtSignal(int, str, bool, str)
    _targets_fetched = pyqtSignal(list)

    def __init__(self, nas_url: str, headers_fn, device_id: str, targets: list, active_target_id=None, on_targets_updated=None, exclude_from_capture: bool = True, parent=None):
        super().__init__(parent)
        self.nas_url = (nas_url or "").rstrip("/")
        self._headers_fn = headers_fn
        self.device_id = device_id or ""
        self._targets = list(targets or [])
        self._on_targets_updated = on_targets_updated
        self._active_target_id = active_target_id
        self._exclude_from_capture = bool(exclude_from_capture)
        self._filter = "all"
        self._selected_node = None
        self._win_drag_offset = None

        self.setWindowTitle("EcomDive 思维链神经网络")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1040, 680)
        self.setMinimumSize(780, 520)

        self._mem_saved.connect(self._on_mem_saved)
        self._targets_fetched.connect(self._on_targets_fetched)

        self._build_ui()
        self._populate_stores(prefer_id=active_target_id)
        _exclude_from_capture(self, self._exclude_from_capture)

    def set_capture_excluded(self, exclude: bool):
        self._exclude_from_capture = bool(exclude)
        _exclude_from_capture(self, self._exclude_from_capture)

    def show_panel(self, targets: list = None, active_target_id=None, nas_url: str = None):
        if nas_url:
            self.nas_url = nas_url.rstrip("/")
        if targets is not None:
            self._targets = list(targets)
            self._populate_stores(prefer_id=active_target_id or self._current_target_id())
        elif active_target_id is not None:
            self._populate_stores(prefer_id=active_target_id)
        if not self.isVisible():
            self._center_on_screen()
            self.show()
        self.raise_()
        self.activateWindow()
        self.canvas.start_anim()
        self.refresh_from_server()

    def set_targets_silent(self, targets: list, nas_url: str = None):
        if nas_url:
            self.nas_url = nas_url.rstrip("/")
        self._targets = list(targets or [])
        self._populate_stores(prefer_id=self._current_target_id())

    def _center_on_screen(self):
        scr = self.screen()
        if scr:
            geo = scr.availableGeometry()
            self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def hideEvent(self, event):
        self.canvas.stop_anim()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.canvas.stop_anim()
        super().closeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        # Subtle luxury dark drop shadow (replaces loud thick cyan neon frame!)
        for i, alpha in ((5, 32), (3, 52), (1, 80)):
            p.setPen(QPen(QColor(0, 4, 10, alpha), 2.0 + i * 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-i * 0.4, -i * 0.4, i * 0.4, i * 0.4), 16, 16)
        # Deep cosmic obsidian glass body + refined hairline glass rim
        bg = QLinearGradient(0, 0, 0, self.height())
        bg.setColorAt(0.0, QColor(8, 14, 24, 246))
        bg.setColorAt(1.0, QColor(5, 9, 16, 250))
        p.setBrush(QBrush(bg))
        p.setPen(QPen(QColor(115, 200, 232, 86), 1.05))
        p.drawRoundedRect(rect, 15, 15)
        p.end()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(0)

        # ── Draggable Top Glass Header ──
        self.header = QFrame()
        self.header.setObjectName("cotHeader")
        self.header.setFixedHeight(48)
        self.header.setStyleSheet(
            "QFrame#cotHeader { background: rgba(11, 18, 29, 0.92); border: none;"
            "border-bottom: 1px solid rgba(148,196,220,0.14);"
            "border-top-left-radius: 12px; border-top-right-radius: 12px; }"
        )
        hh = QHBoxLayout(self.header)
        hh.setContentsMargins(14, 0, 10, 0)
        hh.setSpacing(8)

        title = QLabel("🧠 思维链神经网络")
        title.setStyleSheet("color:#e0f7fc; font-size:13.5px; font-weight:700; border:none; background:transparent;")
        hh.addWidget(title)

        self.meta_lbl = QLabel("0 链")
        self.meta_lbl.setFixedHeight(22)
        self.meta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meta_lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.meta_lbl.setStyleSheet(
            "color:#7dd3e8; background:rgba(14,165,201,0.18); border:1px solid rgba(56,210,238,0.42);"
            "border-radius:11px; padding:0px 9px; font-size:10.5px; font-weight:600;"
        )
        hh.addWidget(self.meta_lbl)

        self.store_cb = QComboBox()
        self.store_cb.setMinimumWidth(168)
        self.store_cb.setStyleSheet(
            "QComboBox { background:rgba(9,16,25,0.92); color:#e2f2fc; border:1px solid rgba(56,210,238,0.35);"
            "border-radius:7px; padding:4px 18px 4px 8px; font-size:11px; font-weight:600; }"
            "QComboBox QAbstractItemView { background:#0f1a26; color:#eaf4fc; border:1px solid rgba(56,210,238,0.5); selection-background-color:rgba(14,116,144,0.6); }"
        )
        self.store_cb.currentIndexChanged.connect(self._on_store_changed)
        hh.addWidget(self.store_cb)

        hh.addStretch(1)

        # Status filter pills
        self._filter_btns = {}
        for key, label in (("all", "全部"), ("tracking", "进行中"), ("rollback_next", "回滚续跑"), ("validated", "成功结案"), ("stopped", "止损")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background:rgba(15,24,36,0.72); color:#94a3b8; border:1px solid rgba(148,178,202,0.22);"
                "border-radius:10px; padding:3px 9px; font-size:11px; }"
                "QPushButton:checked { background:rgba(14,165,201,0.28); color:#7ee8fa; border-color:rgba(56,210,238,0.62); font-weight:600; }"
                "QPushButton:hover { border-color:rgba(56,210,238,0.5); }"
            )
            b.clicked.connect(lambda _, k=key: self._set_filter(k))
            self._filter_btns[key] = b
            hh.addWidget(b)

        ref_btn = QPushButton("↻")
        ref_btn.setFixedSize(28, 28)
        ref_btn.setToolTip("从服务端刷新思维链数据")
        ref_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ref_btn.setStyleSheet(
            "QPushButton { background:rgba(14,116,144,0.25); color:#7ee8fa; border:1px solid rgba(56,210,238,0.42);"
            "border-radius:7px; font-size:13px; font-weight:700; }"
            "QPushButton:hover { background:rgba(14,165,201,0.42); }"
        )
        ref_btn.clicked.connect(self.refresh_from_server)
        hh.addWidget(ref_btn)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("关闭面板（Esc）")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            "QPushButton { background:transparent; color:#94a3b8; border:none; border-radius:7px; font-size:13px; }"
            "QPushButton:hover { background:rgba(244,63,94,0.28); color:#fecdd3; }"
        )
        close_btn.clicked.connect(self.hide)
        hh.addWidget(close_btn)

        root.addWidget(self.header)

        # ── Main Interactive Neural Canvas (overlays live inside canvas!) ──
        self.canvas = _NeuralCanvas(self)
        self.canvas.node_clicked.connect(self._on_node_clicked)
        self.canvas.core_clicked.connect(self._hide_inspector)
        self.canvas.zoom_changed.connect(lambda z: self.zoom_lbl.setText(f"{int(round(z * 100))}%"))
        root.addWidget(self.canvas, 1)

        # Bottom-left minimal legend + zoom bar (floating inside canvas)
        self.legend_bar = QFrame(self.canvas)
        self.legend_bar.setObjectName("cotLegend")
        self.legend_bar.setStyleSheet(
            "QFrame#cotLegend { background:rgba(9,16,26,0.84); border:1px solid rgba(56,210,238,0.28); border-radius:10px; }"
        )
        lh = QHBoxLayout(self.legend_bar)
        lh.setContentsMargins(10, 5, 10, 5)
        lh.setSpacing(10)
        for col, txt in (("#38d2ee", "追踪中"), ("#f59e0b", "临期/高优"), ("#f43f5e", "回滚续跑"), ("#34d399", "成功结案"), ("#64748b", "止损")):
            dot = QLabel("●")
            dot.setStyleSheet(f"color:{col}; font-size:10px; border:none; background:transparent;")
            lbl = QLabel(txt)
            lbl.setStyleSheet("color:#cbd5e1; font-size:10.5px; border:none; background:transparent;")
            pair = QHBoxLayout()
            pair.setSpacing(3)
            pair.addWidget(dot)
            pair.addWidget(lbl)
            lh.addLayout(pair)

        sep = QFrame()
        sep.setFixedSize(1, 14)
        sep.setStyleSheet("background:rgba(148,178,202,0.25); border:none;")
        lh.addWidget(sep)

        for label, cb in (("－", lambda: self.canvas.step_zoom(1 / 1.18)),):
            zb = QPushButton(label)
            zb.setFixedSize(22, 22)
            zb.setCursor(Qt.CursorShape.PointingHandCursor)
            zb.setStyleSheet("QPushButton { background:transparent; color:#cbd5e1; border:none; font-weight:700; } QPushButton:hover { color:#7ee8fa; }")
            zb.clicked.connect(cb)
            lh.addWidget(zb)

        self.zoom_lbl = QLabel("100%")
        self.zoom_lbl.setStyleSheet("color:#7ee8fa; font-size:10.5px; min-width:34px; border:none; background:transparent;")
        self.zoom_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lh.addWidget(self.zoom_lbl)

        zplus = QPushButton("＋")
        zplus.setFixedSize(22, 22)
        zplus.setCursor(Qt.CursorShape.PointingHandCursor)
        zplus.setStyleSheet("QPushButton { background:transparent; color:#cbd5e1; border:none; font-weight:700; } QPushButton:hover { color:#7ee8fa; }")
        zplus.clicked.connect(lambda: self.canvas.step_zoom(1.18))
        lh.addWidget(zplus)

        zrst = QPushButton("重置")
        zrst.setCursor(Qt.CursorShape.PointingHandCursor)
        zrst.setStyleSheet(
            "QPushButton { background:rgba(56,210,238,0.12); color:#7ee8fa; border:1px solid rgba(56,210,238,0.35);"
            "border-radius:6px; padding:1px 7px; font-size:10px; }"
            "QPushButton:hover { background:rgba(56,210,238,0.28); }"
        )
        zrst.clicked.connect(self.canvas.reset_view)
        lh.addWidget(zrst)

        # Floating frosted-glass Inspector Card (bottom-right overlay)
        self.inspector = QFrame(self.canvas)
        self.inspector.setFixedWidth(316)
        self.inspector.setStyleSheet(
            "QFrame#cotInsp { background:rgba(11,19,31,0.92); border:1px solid rgba(56,210,238,0.45); border-radius:12px; }"
        )
        self.inspector.setObjectName("cotInsp")
        il = QVBoxLayout(self.inspector)
        il.setContentsMargins(14, 12, 14, 12)
        il.setSpacing(7)

        top_row = QHBoxLayout()
        self.ins_title = QLabel("未选中节点")
        self.ins_title.setWordWrap(True)
        self.ins_title.setStyleSheet("color:#eaf6ff; font-size:13px; font-weight:700; border:none; background:transparent;")
        top_row.addWidget(self.ins_title, 1)
        ins_close = QPushButton("×")
        ins_close.setFixedSize(22, 22)
        ins_close.setCursor(Qt.CursorShape.PointingHandCursor)
        ins_close.setStyleSheet("QPushButton { background:transparent; color:#94a3b8; border:none; font-size:14px; } QPushButton:hover { color:#fff; }")
        ins_close.clicked.connect(self._hide_inspector)
        top_row.addWidget(ins_close)
        il.addLayout(top_row)

        self.ins_badges = QHBoxLayout()
        self.ins_badges.setSpacing(6)
        self.ins_status_lbl = QLabel("")
        self.ins_slice_lbl = QLabel("")
        self.ins_due_lbl = QLabel("")
        for lb in (self.ins_status_lbl, self.ins_slice_lbl, self.ins_due_lbl):
            self.ins_badges.addWidget(lb)
        self.ins_badges.addStretch(1)
        il.addLayout(self.ins_badges)

        self.ins_slice_txt = QLabel("")
        self.ins_slice_txt.setWordWrap(True)
        self.ins_slice_txt.setStyleSheet(
            "color:#dbeafe; background:rgba(14,165,201,0.12); border-left:2px solid #38d2ee;"
            "border-radius:4px; padding:6px 8px; font-size:11.5px;"
        )
        il.addWidget(self.ins_slice_txt)

        self.ins_detail = QLabel("")
        self.ins_detail.setWordWrap(True)
        self.ins_detail.setStyleSheet("color:#94a3b8; font-size:11px; line-height:1.45; border:none; background:transparent;")
        il.addWidget(self.ins_detail)

        self.spark = _SparklineWidget()
        il.addWidget(self.spark)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_val = QPushButton("✓ 成功结案")
        self.btn_val.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_val.setStyleSheet(
            "QPushButton { background:rgba(16,185,129,0.22); color:#6ee7b7; border:1px solid rgba(52,211,153,0.62);"
            "border-radius:7px; padding:4px 9px; font-size:11px; font-weight:600; }"
            "QPushButton:hover { background:rgba(16,185,129,0.38); }"
        )
        self.btn_val.clicked.connect(lambda: self._change_status("validated"))
        btn_row.addWidget(self.btn_val)

        self.btn_stop = QPushButton("× 止损结案")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setStyleSheet(
            "QPushButton { background:rgba(244,63,94,0.20); color:#fda4af; border:1px solid rgba(248,113,113,0.58);"
            "border-radius:7px; padding:4px 9px; font-size:11px; font-weight:600; }"
            "QPushButton:hover { background:rgba(244,63,94,0.36); }"
        )
        self.btn_stop.clicked.connect(lambda: self._change_status("stopped"))
        btn_row.addWidget(self.btn_stop)

        self.btn_restore = QPushButton("↻ 恢复追踪")
        self.btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore.setStyleSheet(
            "QPushButton { background:rgba(56,210,238,0.16); color:#7ee8fa; border:1px solid rgba(56,210,238,0.48);"
            "border-radius:7px; padding:4px 9px; font-size:11px; font-weight:600; }"
            "QPushButton:hover { background:rgba(56,210,238,0.30); }"
        )
        self.btn_restore.clicked.connect(lambda: self._change_status("tracking"))
        btn_row.addWidget(self.btn_restore)
        btn_row.addStretch(1)
        il.addLayout(btn_row)

        self.ins_toast = QLabel("")
        self.ins_toast.setStyleSheet("color:#6ee7b7; font-size:10.5px; border:none; background:transparent;")
        self.ins_toast.hide()
        il.addWidget(self.ins_toast)

        self.inspector.hide()
        self._place_overlays()

        # Drag window by header
        self.header.mousePressEvent = self._header_press
        self.header.mouseMoveEvent = self._header_move
        self.header.mouseReleaseEvent = self._header_release

    def _place_overlays(self):
        self.legend_bar.adjustSize()
        self.legend_bar.move(14, max(10, self.canvas.height() - self.legend_bar.height() - 14))
        self.inspector.adjustSize()
        self.inspector.move(
            max(14, self.canvas.width() - self.inspector.width() - 16),
            max(14, self.canvas.height() - self.inspector.height() - 16),
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "canvas"):
            self._place_overlays()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def _header_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._win_drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def _header_move(self, event):
        if self._win_drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._win_drag_offset)
            event.accept()

    def _header_release(self, event):
        self._win_drag_offset = None

    def _current_target_id(self):
        return self.store_cb.currentData() if hasattr(self, "store_cb") else None

    def _current_target(self):
        tid = self._current_target_id()
        for t in self._targets:
            if t.get("id") == tid:
                return t
        return self._targets[0] if self._targets else None

    def _populate_stores(self, prefer_id=None):
        self.store_cb.blockSignals(True)
        self.store_cb.clear()
        sel_idx = 0
        for i, t in enumerate(self._targets):
            label = f"{t.get('name', '未命名')} · {t.get('platform', '')}"
            self.store_cb.addItem(label, t.get("id"))
            if prefer_id is not None and str(t.get("id")) == str(prefer_id):
                sel_idx = i
        if self._targets:
            self.store_cb.setCurrentIndex(sel_idx)
        self.store_cb.blockSignals(False)
        self._refresh_canvas()

    def _on_store_changed(self):
        self._hide_inspector()
        self._refresh_canvas()

    def _set_filter(self, key: str):
        self._filter = key
        for k, btn in self._filter_btns.items():
            btn.setChecked(k == key)
        self._hide_inspector()
        self._refresh_canvas()

    def _refresh_canvas(self):
        tgt = self._current_target()
        self.canvas.set_data(tgt, self._filter)
        total, act = self.canvas.counts()
        self.meta_lbl.setText(f"{total} 链 · {act} 活跃")
        self._place_overlays()

    def _hide_inspector(self):
        self._selected_node = None
        self.canvas.set_selected("")
        self.inspector.hide()

    def _on_node_clicked(self, nd: dict):
        self._selected_node = nd
        c = nd["case"]
        meta = nd["meta"]
        self.ins_title.setText(str(c.get("subject") or "未命名议题"))
        self.ins_status_lbl.setText(meta["label"])
        self.ins_status_lbl.setStyleSheet(
            f"color:{meta['c2']}; background:rgba(56,210,238,0.12); border:1px solid {meta['c2']}88;"
            "border-radius:8px; padding:1px 7px; font-size:10.5px; font-weight:600;"
        )
        self.ins_slice_lbl.setText(f"第 {nd['slice_idx'] + 1}/{nd['slice_total']} 切片")
        self.ins_slice_lbl.setStyleSheet(
            "color:#bae6fd; background:rgba(14,116,144,0.28); border:1px solid rgba(56,210,238,0.35);"
            "border-radius:8px; padding:1px 7px; font-size:10.5px;"
        )
        dl = nd["days_left"]
        if dl is not None and meta["active"]:
            self.ins_due_lbl.setText(f"逾期 {abs(dl)} 天" if dl < 0 else (f"今日复盘" if dl == 0 else f"余 {dl} 天"))
            col = "#fbbf24" if nd["is_urgent"] else "#7dd3e8"
            bg = "rgba(245,158,11,0.18)" if nd["is_urgent"] else "rgba(14,165,201,0.16)"
            self.ins_due_lbl.setStyleSheet(
                f"color:{col}; background:{bg}; border:1px solid {col}66; border-radius:8px; padding:1px 7px; font-size:10.5px; font-weight:600;"
            )
            self.ins_due_lbl.show()
        else:
            self.ins_due_lbl.hide()

        self.ins_slice_txt.setText(nd["slice_text"] or "—")

        def _esc(s):
            return str(s or "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        self.ins_detail.setText(
            f"<b style='color:#cbd5e1;'>假设：</b>{_esc(c.get('hypothesis'))}<br/>"
            f"<b style='color:#cbd5e1;'>基线：</b>{_esc(c.get('baseline'))}<br/>"
            f"<b style='color:#4ade80;'>达标：</b>{_esc(c.get('if_pass'))}<br/>"
            f"<b style='color:#fda4af;'>失败：</b>{_esc(c.get('if_fail'))}"
        )
        self.spark.set_data(nd["slice_total"], meta["c2"])
        self.btn_val.setVisible(meta["key"] != "validated")
        self.btn_stop.setVisible(meta["key"] != "stopped")
        self.btn_restore.setVisible(not meta["active"])
        self.ins_toast.hide()
        self.inspector.show()
        self._place_overlays()
        self.inspector.raise_()

    def refresh_from_server(self):
        if not self.nas_url:
            return
        headers = self._headers_fn() if callable(self._headers_fn) else {}

        def _w():
            try:
                with httpx.Client(timeout=6.0, trust_env=False) as c:
                    r = c.get(f"{self.nas_url}/api/targets", params={"device_id": self.device_id}, headers=headers)
                if r.status_code == 200:
                    self._targets_fetched.emit(r.json().get("targets") or [])
            except Exception:
                pass

        threading.Thread(target=_w, daemon=True).start()

    def _on_targets_fetched(self, targets: list):
        self._targets = list(targets or [])
        if callable(self._on_targets_updated):
            try:
                self._on_targets_updated(self._targets)
            except Exception:
                pass
        cur_id = self._current_target_id()
        self._populate_stores(prefer_id=cur_id)

    def _change_status(self, new_status: str):
        if not self._selected_node:
            return
        tid = self._selected_node["target_id"]
        subject = str(self._selected_node["case"].get("subject") or "")
        tgt = next((x for x in self._targets if x.get("id") == tid), None)
        if not tgt:
            return
        mem = _parse_memory(tgt.get("memory_json"))
        act = list(mem.get("active_cases") if isinstance(mem.get("active_cases"), list) else [])
        arch = list(mem.get("archived_cases") if isinstance(mem.get("archived_cases"), list) else [])

        if new_status in ("validated", "stopped"):
            idx = next((i for i, x in enumerate(act) if str(x.get("subject") or "") == subject), -1)
            if idx >= 0:
                item = dict(act.pop(idx))
                item["status"] = new_status
                item["closed_at"] = datetime.now().strftime("%Y-%m-%d")
                arch.insert(0, item)
            else:
                aidx = next((i for i, x in enumerate(arch) if str(x.get("subject") or "") == subject), -1)
                if aidx >= 0:
                    arch[aidx] = dict(arch[aidx])
                    arch[aidx]["status"] = new_status
        else:
            aidx = next((i for i, x in enumerate(arch) if str(x.get("subject") or "") == subject), -1)
            if aidx >= 0:
                item = dict(arch.pop(aidx))
                item["status"] = "tracking"
                act.insert(0, item)

        mem["active_cases"] = act
        mem["archived_cases"] = arch[:30]
        mem_str = json.dumps(mem, ensure_ascii=False)
        headers = self._headers_fn() if callable(self._headers_fn) else {}

        def _w():
            try:
                with httpx.Client(timeout=8.0, trust_env=False) as c:
                    r = c.post(f"{self.nas_url}/api/targets/{tid}/memory", headers=headers, json={"memory": mem})
                if r.status_code == 200:
                    self._mem_saved.emit(tid, mem_str, True, "已同步服务端 ✓")
                else:
                    self._mem_saved.emit(tid, "", False, f"保存失败 ({r.status_code})")
            except Exception as e:
                self._mem_saved.emit(tid, "", False, f"网络异常: {str(e)[:40]}")

        threading.Thread(target=_w, daemon=True).start()

    def _on_mem_saved(self, tid: int, mem_str: str, ok: bool, msg: str):
        if ok:
            for t in self._targets:
                if t.get("id") == tid:
                    t["memory_json"] = mem_str
                    break
            if callable(self._on_targets_updated):
                try:
                    self._on_targets_updated(self._targets)
                except Exception:
                    pass
            self._hide_inspector()
            self._refresh_canvas()
        else:
            self.ins_toast.setStyleSheet("color:#fda4af; font-size:10.5px; border:none; background:transparent;")
            self.ins_toast.setText(msg)
            self.ins_toast.show()
            self._place_overlays()


class LiveShortChainWindow(QWidget):
    """Local read-only monitor. The HUD pushes one snapshot per model reply."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("StoreCopilot · 巡店短链")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        geo = self.screen().availableGeometry()
        self.setFixedSize(min(1060, geo.width() - 24), min(680, geo.height() - 24))
        self.move(geo.center() - self.rect().center())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(0)
        self.header = QLabel()
        self.canvas = _NeuralCanvas(self)
        self.current = QLabel()
        self.detail = QLabel()
        for label, color, size in ((self.header, "#dbeafe", 14), (self.current, "#67e8f9", 16),
                                   (self.detail, "#cbd5e1", 13)):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setStyleSheet(f"color:{color}; font-size:{size}px; padding:0 18px;")
        self.header.setFixedHeight(44)
        self.current.setFixedHeight(36)
        self.detail.setFixedHeight(38)
        layout.addWidget(self.header)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.current)
        layout.addWidget(self.detail)
        layout.activate()

    def paintEvent(self, event):
        NeuralCotWindow.paintEvent(self, event)

    def hideEvent(self, event):
        self.canvas.stop_anim()
        super().hideEvent(event)

    def set_state(self, state):
        chains = state.get("chains", [])
        path = state.get("active_path", [])
        store = state.get("store_name") or "识别店铺中"
        platform = state.get("platform", "")
        done = sum(c["status"] == "completed" for c in chains)
        blocked = sum(n["status"] == "blocked" for c in chains for n in c["nodes"])
        cancelled = sum(c["status"] == "cancelled" for c in chains)
        self.header.setText(
            f"巡店短链     {platform}  ·  {store}          共 {len(chains)} 条     已完成 {done} 条     已取消 {cancelled} 条     受限节点 {blocked} 个"
            f"          第 {state.get('step', 0)} 步"
        )
        canvas = self.canvas
        canvas._target = {"live": True, "name": store, "platform": platform}
        canvas._nodes.clear()
        canvas._chains.clear()
        canvas.set_selected("")
        row_count = max(1, (len(chains) + 1) // 2)
        pitch = max(32, min(130, 425 / row_count))
        canvas._zoom = min(1.0, canvas.width() / 1000, canvas.height() / max(460, pitch * row_count + 30))
        current_text = "正在确认卖家后台"
        detail = ""
        if state.get("ready"):
            current_text = "正在重新评估巡店计划" if chains else "正在根据现场和长期议题制定巡店计划"
            if state.get("status") == "summarizing":
                current_text = "正在汇总巡检结果"
        colors = {"active": "#5ee9ff", "waiting": "#60a5fa", "pending": "#879bb4",
                  "completed": "#34d399", "blocked": "#fbbf24", "cancelled": "#606779"}
        for index, chain in enumerate(chains):
            side = -1 if index % 2 == 0 else 1
            y = (index // 2 - (row_count - 1) / 2) * pitch
            nodes = chain["nodes"]
            # Parent links determine the fan-out. A resumed parent keeps its original position.
            children = {n["id"]: [] for n in nodes}
            depth = {"": 0}
            for node in nodes:
                depth[node["id"]] = depth[node["parent_id"]] + 1
                if node["parent_id"]:
                    children[node["parent_id"]].append(node["id"])
            leaves = [key for key, group in children.items() if not group]
            offsets = {key: (i - (len(leaves) - 1) / 2) * pitch * 0.82 / len(leaves)
                       for i, key in enumerate(leaves)}
            for key in reversed(children):
                if children[key]:
                    offsets[key] = sum(offsets[k] for k in children[key]) / len(children[key])
            positions = {"": (0, 0)}
            meta = _status_meta("tracking")
            color = colors.get(chain.get("status"), "#5ee9ff")
            prefix = "暂停 " if chain.get("resume_path") else ""
            if chain.get("status") == "cancelled":
                prefix = "已取消 "
            meta.update(active=chain.get("status") == "active", c1=color)
            segments = []
            levels = max(depth.values())
            spacing = min(64, 152 / max(1, levels - 1))
            start_x = 254 - spacing * (levels - 1)
            for node in nodes:
                key = node["id"]
                x = side * (start_x + spacing * (depth[key] - 1))
                ny = y + offsets[key]
                positions[key] = (x, ny)
                px, py = positions[node["parent_id"]]
                segments.append({"path": _build_cubic_path(px, py, x, ny, 0.06, index),
                                 "phase_off": 0.12 * index, "is_last": not children[key], "s": 0})
                selected = bool(path and key == path[-1])
                if selected:
                    canvas.set_selected(f"{index}:{key}")
                    trail = " → ".join(path)
                    current_text = f"第 {chain['id']} 条   ·   节点 {trail}     {chain['title']}"
                    if node["parent_id"]:
                        current_text += "   ›   " + node["title"]
                    detail = node.get("next") or node.get("goal") or node["title"]
                    if node["evidence"]:
                        detail += "     ·     " + node["evidence"][-1]
                canvas._nodes.append({
                    "key": f"{index}:{key}", "chain_idx": index, "x": x, "y": ny,
                    "r": 11 if selected else 6, "meta": meta, "is_last": selected,
                    "is_urgent": False, "live": True, "fill_color": colors.get(node.get("status"), "#5ee9ff"),
                    "live_label": f"{chain['id']}  {prefix}{chain['title']}" if not node["parent_id"] else "",
                    "label_color": color,
                    "label_rect": QRectF(278 if side > 0 else -474, y - 14, 196, 28),
                    "align": Qt.AlignmentFlag.AlignLeft if side > 0 else Qt.AlignmentFlag.AlignRight,
                })
            canvas._chains.append({"idx": index, "meta": meta, "tip_color": color, "segs": segments,
                                   "rollback_branch": None, "is_urgent": False})
        for label, text in ((self.current, current_text), (self.detail, detail)):
            label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, self.width() - 70))
        canvas.update()
