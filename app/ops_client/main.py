"""
StoreCopilot Ops Desktop Client Entrypoint.
- Uses single-window true per-pixel alpha PyQt6 HUD (hud_qt.py) — exact same Windows DWM
  compositing technology as the locked pure-transparent Orb (orb_thread.py)!
- ZERO WebView2 flicker, ZERO SetWindowRgn, ZERO dual-window seam, elastic spring whip animations!
- Legacy pywebview launcher kept at main_webview_legacy.py for reference.
"""

from hud_qt import run_hud

if __name__ == "__main__":
    run_hud()
