"""
Windows OS-level Physical Mouse / Keyboard / Screen-Vision Driver (Read-Only Safe).
- ZERO CDP (--remote-debugging-port), ZERO Playwright/Selenium, ZERO browser injection.
- Works identically on regular Chrome, ZiNiao (紫鸟), Edge, or any desktop app.
- Uses Windows user32.SendInput (true physical cursor glide via cubic Bezier curves).
- Emergency Failsafe: move mouse to top-left corner (x < 8, y < 8) at any time to abort.

CLI Usage (DO NOT run until user gives permission to control mouse):
  python physical_agent.py screen --name step_01.png [--grid]
  python physical_agent.py move <x> <y>
  python physical_agent.py click <x> <y> [--double] [--right] [--wait 1.5]
  python physical_agent.py scroll <down|up> [--amount 5] [--x 500] [--y 500]
  python physical_agent.py type "<text>" [--enter]
  python physical_agent.py paste "<text>" [--enter]
  python physical_agent.py hotkey <key1> <key2>   (e.g. ctrl l, ctrl t, alt left)
  python physical_agent.py wait <seconds>
"""

import argparse
import ctypes
import math
import random
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import ImageDraw, ImageFont, ImageGrab

OUT_DIR = Path(r"D:\Project\运营\runs\v3_physical")

# --- DPI Awareness (critical so screenshot pixels == SendInput screen pixels) ---
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32

# --- Win32 SendInput structures ---
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


VK_MAP = {
    "ctrl": 0x11, "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "enter": 0x0D, "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "space": 0x20,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "pgup": 0x21, "pgdn": 0x22, "home": 0x24, "end": 0x23,
    "f5": 0x74, "f11": 0x7A,
}


class FailsafeAbort(RuntimeError):
    pass


def get_screen_size():
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    return w, h


def get_cursor_pos():
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def check_failsafe():
    x, y = get_cursor_pos()
    if x < 8 and y < 8:
        raise FailsafeAbort("Failsafe triggered: physical cursor at top-left corner (0,0).")


def _send_mouse(dx=0, dy=0, mouse_data=0, flags=0):
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(
            mi=MOUSEINPUT(dx=dx, dy=dy, mouseData=mouse_data, dwFlags=flags, time=0, dwExtraInfo=0)
        ),
    )
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _move_abs(x: float, y: float):
    sw, sh = get_screen_size()
    nx = int(round(max(0, min(sw - 1, x)) * 65535 / max(1, sw - 1)))
    ny = int(round(max(0, min(sh - 1, y)) * 65535 / max(1, sh - 1)))
    _send_mouse(dx=nx, dy=ny, flags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)


def physical_move(target_x: float, target_y: float):
    """True OS-level cubic Bezier physical cursor glide with ease-in-out timing."""
    check_failsafe()
    sx, sy = get_cursor_pos()
    tx = target_x + random.uniform(-2.0, 2.0)
    ty = target_y + random.uniform(-2.0, 2.0)
    dist = math.hypot(tx - sx, ty - sy)
    if dist < 2:
        return

    steps = max(16, min(60, int(dist / 16) + random.randint(6, 14)))
    spread = min(140.0, dist * 0.25 + 18.0)
    cx1 = sx + (tx - sx) * random.uniform(0.22, 0.38) + random.uniform(-spread, spread)
    cy1 = sy + (ty - sy) * random.uniform(0.22, 0.38) + random.uniform(-spread, spread)
    cx2 = sx + (tx - sx) * random.uniform(0.62, 0.78) + random.uniform(-spread * 0.5, spread * 0.5)
    cy2 = sy + (ty - sy) * random.uniform(0.62, 0.78) + random.uniform(-spread * 0.5, spread * 0.5)

    for i in range(1, steps + 1):
        check_failsafe()
        u = i / steps
        # Smoothstep ease-in-out
        t = u * u * (3 - 2 * u)
        mt = 1.0 - t
        x = (mt**3) * sx + 3 * (mt**2) * t * cx1 + 3 * mt * (t**2) * cx2 + (t**3) * tx
        y = (mt**3) * sy + 3 * (mt**2) * t * cy1 + 3 * mt * (t**2) * cy2 + (t**3) * ty
        _move_abs(x, y)
        time.sleep(random.uniform(0.005, 0.015))

    time.sleep(random.uniform(0.06, 0.16))


def physical_click(x: float, y: float, double=False, right=False):
    physical_move(x, y)
    down_f = MOUSEEVENTF_RIGHTDOWN if right else MOUSEEVENTF_LEFTDOWN
    up_f = MOUSEEVENTF_RIGHTUP if right else MOUSEEVENTF_LEFTUP
    clicks = 2 if double else 1
    for i in range(clicks):
        check_failsafe()
        _send_mouse(flags=down_f)
        time.sleep(random.uniform(0.045, 0.105))
        _send_mouse(flags=up_f)
        if i == 0 and clicks == 2:
            time.sleep(random.uniform(0.07, 0.13))


def physical_scroll(direction: str, notches: int = 5, x=None, y=None):
    if x is not None and y is not None:
        physical_move(x, y)
    sign = -1 if direction == "down" else 1
    for _ in range(max(1, notches)):
        check_failsafe()
        delta = sign * 120
        _send_mouse(mouse_data=delta & 0xFFFFFFFF, flags=MOUSEEVENTF_WHEEL)
        time.sleep(random.uniform(0.06, 0.15))


def _send_vk(vk: int, key_up=False):
    flags = KEYEVENTF_KEYUP if key_up else 0
    inp = INPUT(
        type=INPUT_KEYBOARD,
        union=_INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)),
    )
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _send_unicode_char(ch: str):
    code = ord(ch)
    for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
        inp = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=flags, time=0, dwExtraInfo=0)),
        )
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def physical_type(text: str, press_enter=False):
    for ch in text:
        check_failsafe()
        # SendInput accepts one UTF-16 code unit per keyboard event.
        for unit in memoryview(ch.encode("utf-16le")).cast("H"):
            _send_unicode_char(chr(unit))
        time.sleep(random.uniform(0.035, 0.095))
    if press_enter:
        time.sleep(random.uniform(0.1, 0.2))
        _send_vk(VK_MAP["enter"], False)
        time.sleep(0.05)
        _send_vk(VK_MAP["enter"], True)


def physical_hotkey(keys):
    vks = []
    for k in keys:
        kl = k.lower()
        if kl in VK_MAP:
            vks.append(VK_MAP[kl])
        elif len(kl) == 1 and kl.isalnum():
            vks.append(ord(kl.upper()))
        else:
            raise ValueError(f"Unsupported key: {k}")
    check_failsafe()
    for vk in vks:
        _send_vk(vk, False)
        time.sleep(0.04)
    time.sleep(0.05)
    for vk in reversed(vks):
        _send_vk(vk, True)
        time.sleep(0.03)


def physical_paste(text: str, press_enter=False):
    """Copy text to Windows clipboard (hidden, zero DOS window flash!) and press Ctrl+V."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(["clip"], input=text.encode("utf-16le"), check=True, creationflags=flags)
    time.sleep(0.08)
    physical_hotkey(["ctrl", "v"])
    if press_enter:
        time.sleep(random.uniform(0.12, 0.25))
        _send_vk(VK_MAP["enter"], False)
        time.sleep(0.05)
        _send_vk(VK_MAP["enter"], True)


def capture_screen(name: str, draw_grid: bool = True):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    img = ImageGrab.grab()
    sw, sh = img.size
    raw_path = OUT_DIR / name
    img.save(str(raw_path))
    print(f"SCREEN: {raw_path} ({sw}x{sh})")

    if draw_grid:
        grid_img = img.copy()
        draw = ImageDraw.Draw(grid_img)
        step = 100
        for x in range(step, sw, step):
            draw.line([(x, 0), (x, sh)], fill=(255, 0, 0), width=1)
            draw.rectangle([x + 2, 2, x + 42, 18], fill=(255, 255, 255))
            draw.text((x + 4, 3), str(x), fill=(220, 0, 0))
        for y in range(step, sh, step):
            draw.line([(0, y), (sw, y)], fill=(255, 0, 0), width=1)
            draw.rectangle([2, y + 2, 42, y + 18], fill=(255, 255, 255))
            draw.text((4, y + 3), str(y), fill=(220, 0, 0))
        grid_path = OUT_DIR / (raw_path.stem + "_grid" + raw_path.suffix)
        grid_img.save(str(grid_path))
        print(f"GRID:   {grid_path}")


def show_topmost_alert(message: str, title: str = "AI 店铺巡检提示"):
    """弹出置顶悬浮提示条（显示在所有窗口最前端，不阻塞进程，用户可随时点击关闭）。"""
    script = f"""
import tkinter as tk
root = tk.Tk()
root.title({title!r})
root.attributes('-topmost', True)
root.overrideredirect(False)
root.configure(bg='#1E3A8A')
sw = root.winfo_screenwidth()
w, h = 760, 140
x = (sw - w) // 2
y = 40
root.geometry(f'{{w}}x{{h}}+{{x}}+{{y}}')
lbl = tk.Label(root, text={message!r}, fg='white', bg='#1E3A8A',
               font=('Microsoft YaHei UI', 14, 'bold'), wraplength=700, justify='left', padx=20, pady=12)
lbl.pack(fill='both', expand=True)
btn = tk.Button(root, text='知道了 / 关闭提示', command=root.destroy,
                bg='#F59E0B', fg='black', font=('Microsoft YaHei UI', 11, 'bold'), padx=16, pady=4)
btn.pack(pady=(0, 12))
root.mainloop()
"""
    subprocess.Popen(
        [sys.executable, "-c", script],
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        close_fds=True,
    )
    print(f"TOPMOST ALERT SHOWN: {message}")


def wait_human_confirm(message: str, title: str = "AI 店铺巡检 — 需要你配合"):
    """无边框高对比度置顶贴纸条（类似屏幕字幕贴图，不消耗 Token，点击「好了，继续」立即恢复）。"""
    import tkinter as tk
    result = {"status": "CLOSED"}
    root = tk.Tk()
    root.title(title)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    bg_color = "#FACC15"  # 醒目黄底黑字，高对比度一眼可见
    fg_color = "#111827"
    root.configure(bg="#111827")  # 2px 深色外框

    inner = tk.Frame(root, bg=bg_color, padx=22, pady=14)
    inner.pack(padx=3, pady=3, fill="both", expand=True)

    lbl = tk.Label(
        inner,
        text=message,
        fg=fg_color,
        bg=bg_color,
        font=("Microsoft YaHei UI", 13, "bold"),
        wraplength=760,
        justify="left",
    )
    lbl.pack(side="top", anchor="w", pady=(0, 12))

    btn_frame = tk.Frame(inner, bg=bg_color)
    btn_frame.pack(side="bottom", anchor="e")

    def on_done():
        result["status"] = "USER_CONFIRMED"
        root.destroy()

    def on_cancel():
        result["status"] = "USER_CANCELLED"
        root.destroy()

    tk.Button(
        btn_frame,
        text="✓ 好了，继续",
        command=on_done,
        bg="#111827",
        fg="#FACC15",
        activebackground="#1F2937",
        activeforeground="#FDE047",
        relief="flat",
        cursor="hand2",
        font=("Microsoft YaHei UI", 12, "bold"),
        padx=20,
        pady=5,
    ).pack(side="left", padx=(0, 10))

    tk.Button(
        btn_frame,
        text="暂缓",
        command=on_cancel,
        bg="#FEF08A",
        fg="#111827",
        relief="flat",
        cursor="hand2",
        font=("Microsoft YaHei UI", 11),
        padx=12,
        pady=5,
    ).pack(side="left")

    root.update_idletasks()
    w = max(560, min(860, root.winfo_reqwidth() + 10))
    h = root.winfo_reqheight() + 6
    sw = root.winfo_screenwidth()
    x = (sw - w) // 2
    y = 28
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.mainloop()
    print(f"HUMAN_HANDOFF_RESULT: {result['status']}")
    return result["status"]


def main():
    parser = argparse.ArgumentParser(description="Windows OS-level Physical Mouse/Keyboard Read-Only Driver")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_al = sub.add_parser("alert")
    p_al.add_argument("message")
    p_al.add_argument("--title", default="AI 店铺巡检提示")

    p_wh = sub.add_parser("wait_human")
    p_wh.add_argument("message")
    p_wh.add_argument("--title", default="AI 店铺巡检 — 需要你配合")

    p_scr = sub.add_parser("screen")
    p_scr.add_argument("--name", default="screen.png")
    p_scr.add_argument("--no-grid", action="store_true")

    p_mv = sub.add_parser("move")
    p_mv.add_argument("x", type=float)
    p_mv.add_argument("y", type=float)

    p_ck = sub.add_parser("click")
    p_ck.add_argument("x", type=float)
    p_ck.add_argument("y", type=float)
    p_ck.add_argument("--double", action="store_true")
    p_ck.add_argument("--right", action="store_true")
    p_ck.add_argument("--wait", type=float, default=1.2)

    p_sc = sub.add_parser("scroll")
    p_sc.add_argument("direction", choices=["down", "up"])
    p_sc.add_argument("--amount", type=int, default=5)
    p_sc.add_argument("--x", type=float, default=None)
    p_sc.add_argument("--y", type=float, default=None)

    p_tp = sub.add_parser("type")
    p_tp.add_argument("text")
    p_tp.add_argument("--enter", action="store_true")

    p_ps = sub.add_parser("paste")
    p_ps.add_argument("text")
    p_ps.add_argument("--enter", action="store_true")

    p_hk = sub.add_parser("hotkey")
    p_hk.add_argument("keys", nargs="+")

    p_wt = sub.add_parser("wait")
    p_wt.add_argument("seconds", type=float)

    args = parser.parse_args()
    if args.cmd == "alert":
        show_topmost_alert(args.message, args.title)
    elif args.cmd == "wait_human":
        wait_human_confirm(args.message, args.title)
    elif args.cmd == "screen":
        capture_screen(args.name, draw_grid=not args.no_grid)
    elif args.cmd == "move":
        physical_move(args.x, args.y)
        print(f"Physical cursor moved to {get_cursor_pos()}")
    elif args.cmd == "click":
        physical_click(args.x, args.y, double=args.double, right=args.right)
        time.sleep(args.wait)
        print(f"Physical click done at {get_cursor_pos()}")
    elif args.cmd == "scroll":
        physical_scroll(args.direction, notches=args.amount, x=args.x, y=args.y)
        print(f"Physical scrolled {args.direction} x{args.amount}")
    elif args.cmd == "type":
        physical_type(args.text, press_enter=args.enter)
        print("Physical typing done")
    elif args.cmd == "paste":
        physical_paste(args.text, press_enter=args.enter)
        print("Physical paste done")
    elif args.cmd == "hotkey":
        physical_hotkey(args.keys)
        print(f"Physical hotkey {args.keys} done")
    elif args.cmd == "wait":
        time.sleep(args.seconds)
        print(f"Waited {args.seconds}s")


if __name__ == "__main__":
    main()
