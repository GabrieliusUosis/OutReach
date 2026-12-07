"""Fonts, window styling and the macOS text-size fix."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from tkinter import font as tkfont, ttk


def pick_font_family(root: tk.Misc) -> tuple[str, str]:
    available = set(tkfont.families(root))
    ui_family = next(
        (f for f in ("Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", "Arial") if f in available),
        "TkDefaultFont",
    )
    mono_family = next(
        (f for f in ("Cascadia Mono", "Consolas", "Menlo", "Courier New") if f in available),
        "TkFixedFont",
    )
    return ui_family, mono_family


def apply_windows_titlebar_style(window: tk.Tk | tk.Toplevel, theme: dict) -> None:
    """Style the native Windows 11 title bar to match the active light/dark theme."""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()

        dark_flag = ctypes.c_int(1 if theme["is_dark"] else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(dark_flag), ctypes.sizeof(dark_flag)
        )

        def to_colorref(hex_color: str) -> ctypes.c_int:
            h = hex_color.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            return ctypes.c_int((b << 16) | (g << 8) | r)

        cap = to_colorref(str(theme["surface"]))
        txt = to_colorref(str(theme["text"]))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap), ctypes.sizeof(cap))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(txt), ctypes.sizeof(txt))
    except Exception:
        pass


def create_app_icon(root: tk.Tk) -> tk.PhotoImage:
    """Build a crisp 32x32 envelope icon in memory (no external asset files)."""
    size = 32
    img = tk.PhotoImage(master=root, width=size, height=size)
    bg = "#2563EB"
    white = "#FFFFFF"
    img.put(bg, to=(3, 3, size - 3, size - 3))
    img.put(bg, to=(5, 2, size - 5, size - 2))
    img.put(bg, to=(2, 5, size - 2, size - 5))
    img.put(white, to=(7, 10, 25, 12))
    img.put(white, to=(7, 21, 25, 23))
    img.put(white, to=(7, 10, 9, 23))
    img.put(white, to=(23, 10, 25, 23))
    for step in range(8):
        img.put(white, to=(8 + step, 11 + step, 10 + step, 13 + step))
        img.put(white, to=(22 - step, 11 + step, 24 - step, 13 + step))
    return img


def _install_macos_font_scaling() -> None:
    """Make (family, size, ...) font tuples render at Windows' 96 DPI size on macOS.

    Aqua Tk draws a 9pt font as 9px and ignores `tk scaling`, while Windows draws
    it as 12px, so the whole UI looked ~25% smaller on a Mac. Scaling the tuples
    where Tk receives them keeps every call site unchanged.
    """
    factor = 96.0 / 72.0

    def scale(value):
        if (
            isinstance(value, tuple)
            and len(value) >= 2
            and isinstance(value[1], int)
            and not isinstance(value[1], bool)
            and value[1] > 0
        ):
            return (value[0], max(1, round(value[1] * factor)), *value[2:])
        return value

    def scale_opts(opts):
        if isinstance(opts, dict) and "font" in opts:
            return {**opts, "font": scale(opts["font"])}
        return opts

    orig_options = tk.Misc._options

    def _options(self, cnf, kw=None):
        return orig_options(self, scale_opts(cnf), scale_opts(kw))

    orig_style_configure = ttk.Style.configure

    def _style_configure(self, style, query_opt=None, **kw):
        return orig_style_configure(self, style, query_opt, **scale_opts(kw))

    tk.Misc._options = _options
    ttk.Style.configure = _style_configure


if sys.platform == "darwin":
    _install_macos_font_scaling()
