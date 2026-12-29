"""
Apple-Grade Per-Pixel Alpha (ULW_ALPHA) Floating Logo Orb for Windows.
- Uses PIL 4x supersampling + Windows native UpdateLayeredWindow (32-bit premultiplied RGBA).
- 100% smooth anti-aliased edges, soft cyan breathing glow, blue-to-purple gradient,
  orange-yellow lightning bolt, and crisp red unread badge — ZERO jaggies, ZERO white/black box!
"""

import ctypes
import math
import queue
import threading
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFilter, ImageFont

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_TIMER = 0x0113
WM_DESTROY = 0x0002
WM_WAKE = 0x8001  # instant command wake (eliminates 90ms WM_TIMER handoff gap!)
IDC_HAND = 32649

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_longlong
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", POINT),
    ]


def render_orb_rgba(size: int = 96, badge_count: int = 3, glow_phase: float = 0.5) -> Image.Image:
    """Render 4x supersampled smooth anti-aliased gradient orb + orange-yellow lightning + red badge."""
    S = 4
    W = size * S
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))

    # 1. Soft breathing cyan outer glow (Gaussian blur — 100% smooth per-pixel alpha!)
    glow_layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    pad = int(W * 0.17)
    glow_alpha = int(120 + 95 * glow_phase)
    gd.rounded_rectangle([pad - 12, pad - 12, W - pad + 12, W - pad + 12], radius=int(W * 0.24), fill=(56, 189, 248, glow_alpha))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=int(18 + 8 * glow_phase)))
    img = Image.alpha_composite(img, glow_layer)

    # 2. Smooth blue -> indigo -> purple diagonal gradient rounded-orb body
    grad = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    gpix = grad.load()
    c1 = (14, 165, 233)   # #0ea5e9 sky cyan
    c2 = (37, 99, 235)    # #2563eb royal blue
    c3 = (124, 58, 237)   # #7c3aed violet
    x0, y0, x1, y1 = pad, pad, W - pad, W - pad
    span = max(1, (x1 - x0) + (y1 - y0))
    for y in range(y0, y1):
        for x in range(x0, x1):
            t = ((x - x0) + (y - y0)) / span
            if t < 0.55:
                u = t / 0.55
                r = int(c1[0] + (c2[0] - c1[0]) * u)
                g = int(c1[1] + (c2[1] - c1[1]) * u)
                b = int(c1[2] + (c2[2] - c1[2]) * u)
            else:
                u = (t - 0.55) / 0.45
                r = int(c2[0] + (c3[0] - c2[0]) * u)
                g = int(c2[1] + (c3[1] - c2[1]) * u)
                b = int(c2[2] + (c3[2] - c2[2]) * u)
            gpix[x, y] = (r, g, b, 255)

    mask = Image.new("L", (W, W), 0)
    md = ImageDraw.Draw(mask)
    rad = int(W * 0.22)
    md.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=255)
    body = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    body.paste(grad, (0, 0), mask)
    bd = ImageDraw.Draw(body)
    bd.rounded_rectangle([x0, y0, x1, y1], radius=rad, outline=(147, 197, 253, 210), width=6)
    img = Image.alpha_composite(img, body)

    # 3. Crisp orange-yellow lightning bolt in center (matching v1 look!)
    bolt = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    bdr = ImageDraw.Draw(bolt)
    cx, cy = W * 0.5, W * 0.5
    sc = W * 0.22
    pts = [
        (cx + sc * 0.16, cy - sc * 0.92),
        (cx - sc * 0.56, cy + sc * 0.08),
        (cx - sc * 0.04, cy + sc * 0.08),
        (cx - sc * 0.18, cy + sc * 0.92),
        (cx + sc * 0.56, cy - sc * 0.08),
        (cx + sc * 0.04, cy - sc * 0.08),
    ]
    bdr.polygon(pts, fill=(255, 165, 38, 255))
    # Subtle warm highlight core
    inner_pts = [(cx + (px - cx) * 0.72, cy + (py - cy) * 0.72) for px, py in pts]
    bdr.polygon(inner_pts, fill=(255, 206, 68, 255))
    img = Image.alpha_composite(img, bolt)

    # 4. Crisp red unread badge on top-right
    if badge_count and badge_count > 0:
        bdg = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        bgd = ImageDraw.Draw(bdg)
        br = int(W * 0.115)
        bx, by = int(x1 - br * 0.25), int(y0 + br * 0.25)
        bgd.ellipse([bx - br, by - br, bx + br, by + br], fill=(244, 63, 94, 255), outline=(255, 255, 255, 160), width=4)
        try:
            font = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", int(br * 1.25))
        except Exception:
            font = ImageFont.load_default()
        txt = str(badge_count)
        tb = bgd.textbbox((0, 0), txt, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        bgd.text((bx - tw / 2, by - th / 2 - tb[1]), txt, fill=(255, 255, 255, 255), font=font)
        img = Image.alpha_composite(img, bdg)

    # Downscale 4x -> 1x with LANCZOS for razor-sharp anti-aliasing
    return img.resize((size, size), Image.Resampling.LANCZOS)


def _apply_ulw_image(hwnd: int, pil_img: Image.Image, x: int, y: int):
    """Push 32-bit premultiplied BGRA image to Windows layered window via UpdateLayeredWindow."""
    w, h = pil_img.size
    rgba = pil_img.convert("RGBA")
    raw = bytearray(rgba.tobytes("raw", "BGRA"))
    # Premultiply alpha for Win32 AC_SRC_ALPHA
    for i in range(0, len(raw), 4):
        a = raw[i + 3]
        if a == 0:
            raw[i] = raw[i + 1] = raw[i + 2] = 0
        elif a < 255:
            raw[i] = (raw[i] * a) // 255
            raw[i + 1] = (raw[i + 1] * a) // 255
            raw[i + 2] = (raw[i + 2] * a) // 255

    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h  # top-down DIB
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    ctypes.memmove(bits, bytes(raw), len(raw))
    old_bmp = gdi32.SelectObject(hdc_mem, hbmp)

    pt_dst = POINT(int(x), int(y))
    sz = SIZE(w, h)
    pt_src = POINT(0, 0)
    blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)

    user32.UpdateLayeredWindow(
        hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(sz),
        hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA
    )

    gdi32.SelectObject(hdc_mem, old_bmp)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(0, hdc_screen)


class TransparentOrbThread:
    def __init__(self, init_x: int, init_y: int, on_click_cb, exclude_from_capture: bool = True):
        self.x = init_x
        self.y = init_y
        self.size = 96
        self.badge_count = 3
        self.on_click_cb = on_click_cb
        self._exclude_from_capture = bool(exclude_from_capture)
        self._q = queue.Queue()
        self._frames = []
        self._frame_idx = 0
        self._visible = True
        self._hwnd = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _wake(self):
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_WAKE, 0, 0)

    def show_at(self, x: int, y: int, badge_count: int = None):
        self._q.put(("show", int(x), int(y), badge_count, None))
        self._wake()

    def show_at_sync(self, x: int, y: int, badge_count: int = None, timeout: float = 0.15):
        ev = threading.Event()
        self._q.put(("show", int(x), int(y), badge_count, ev))
        self._wake()
        ev.wait(timeout=timeout)

    def hide(self):
        self._q.put(("hide", None))
        self._wake()

    def hide_sync(self, timeout: float = 0.1):
        ev = threading.Event()
        self._q.put(("hide", ev))
        self._wake()
        ev.wait(timeout=timeout)

    def update_badge(self, count: int):
        self._q.put(("badge", int(count)))
        self._wake()

    def set_capture_excluded(self, exclude: bool):
        self._exclude_from_capture = bool(exclude)
        self._q.put(("capture_exclude", self._exclude_from_capture))
        self._wake()

    def destroy(self):
        self._q.put(("destroy",))
        self._wake()

    def _rebuild_frames(self):
        self._frames = [
            render_orb_rgba(self.size, self.badge_count, 0.5 + 0.5 * math.sin(2 * math.pi * i / 12))
            for i in range(12)
        ]

    def _run(self):
        self._rebuild_frames()
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"StoreCopilotOrb_{id(self)}"
        drag = {"down": False, "moved": False, "sx": 0, "sy": 0, "wx": self.x, "wy": self.y}

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_LBUTTONDOWN:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                drag.update({"down": True, "moved": False, "sx": pt.x, "sy": pt.y, "wx": self.x, "wy": self.y})
                user32.SetCapture(hwnd)
                return 0
            elif msg == WM_MOUSEMOVE and drag["down"]:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                dx, dy = pt.x - drag["sx"], pt.y - drag["sy"]
                if abs(dx) > 4 or abs(dy) > 4:
                    drag["moved"] = True
                if drag["moved"]:
                    self.x = drag["wx"] + dx
                    self.y = drag["wy"] + dy
                    _apply_ulw_image(hwnd, self._frames[self._frame_idx], self.x, self.y)
                return 0
            elif msg == WM_LBUTTONUP and drag["down"]:
                drag["down"] = False
                user32.ReleaseCapture()
                if not drag["moved"]:
                    # Do NOT hide Orb here — keep it visible until HudWindow paints frame 0 (0ms blank gap!)
                    if self.on_click_cb:
                        threading.Thread(target=self.on_click_cb, args=(self.x, self.y), daemon=True).start()
                return 0
            elif msg == WM_WAKE or msg == WM_TIMER:
                try:
                    while True:
                        item = self._q.get_nowait()
                        cmd = item[0]
                        ev = None
                        try:
                            if cmd == "show":
                                _, nx, ny, cnt, ev = item
                                self.x, self.y = nx, ny
                                if cnt is not None and cnt != self.badge_count:
                                    self.badge_count = cnt
                                    self._rebuild_frames()
                                self._visible = True
                                _apply_ulw_image(hwnd, self._frames[self._frame_idx], self.x, self.y)
                                user32.ShowWindow(hwnd, 8)  # SW_SHOWNA
                            elif cmd == "hide":
                                ev = item[1] if len(item) > 1 else None
                                self._visible = False
                                user32.ShowWindow(hwnd, 0)
                            elif cmd == "badge":
                                if item[1] != self.badge_count:
                                    self.badge_count = item[1]
                                    self._rebuild_frames()
                            elif cmd == "capture_exclude":
                                try:
                                    u = ctypes.WinDLL("user32", use_last_error=True)
                                    u.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
                                    u.SetWindowDisplayAffinity.restype = wintypes.BOOL
                                    u.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0x00000011 if item[1] else 0x00000000)
                                except Exception:
                                    pass
                            elif cmd == "destroy":
                                user32.DestroyWindow(hwnd)
                                return 0
                        finally:
                            if ev is not None:
                                ev.set()
                except queue.Empty:
                    pass
                if msg == WM_TIMER and self._visible:
                    self._frame_idx = (self._frame_idx + 1) % len(self._frames)
                    _apply_ulw_image(hwnd, self._frames[self._frame_idx], self.x, self.y)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        cb = WNDPROC(wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = cb
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, ctypes.cast(IDC_HAND, wintypes.LPCWSTR))
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
            cls_name, "StoreCopilotOrb", WS_POPUP | WS_VISIBLE,
            self.x, self.y, self.size, self.size,
            None, None, hinst, None,
        )
        self._hwnd = hwnd or 0
        # Exclude Orb from screenshots when enabled (WDA_EXCLUDEFROMCAPTURE=0x11 vs WDA_NONE=0x00)
        try:
            u = ctypes.WinDLL("user32", use_last_error=True)
            u.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
            u.SetWindowDisplayAffinity.restype = wintypes.BOOL
            u.SetWindowDisplayAffinity(wintypes.HWND(self._hwnd), 0x00000011 if self._exclude_from_capture else 0x00000000)
        except Exception:
            pass
        _apply_ulw_image(hwnd, self._frames[0], self.x, self.y)
        user32.SetTimer(hwnd, 1, 90, None)

        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
