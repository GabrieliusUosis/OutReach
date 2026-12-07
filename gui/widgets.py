"""Reusable themed widgets: flat buttons, tooltips, cards and the shortcuts dialog."""

from __future__ import annotations

import sys
import tkinter as tk

from gui.theme import apply_windows_titlebar_style


# On macOS, tk.Button is drawn by the native Aqua theme, which ignores custom
# background colours (white text then lands on a white button).
_USE_LABEL_BUTTONS = sys.platform == "darwin"


class FlatButton(tk.Frame):
    """Crisp flat button with 1px border, hover state, and clean focus ring."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command,
        theme: dict,
        *,
        variant: str = "secondary",
        font_spec: tuple | None = None,
        padx: int = 12,
        pady: int = 6,
        width: int | None = None,
    ) -> None:
        self._theme = theme
        self._variant = variant
        self._enabled = True
        self._command = command
        self._palette = self._get_palette(theme, variant)

        super().__init__(parent, bg=self._palette["border"], padx=1, pady=1)

        btn_kwargs: dict = {
            "text": text,
            "command": self._on_click,
            "bg": self._palette["bg"],
            "fg": self._palette["fg"],
            "activebackground": self._palette["hover"],
            "activeforeground": self._palette["fg"],
            "disabledforeground": self._palette["disabled_fg"],
            "relief": "flat",
            "bd": 0,
            "highlightthickness": 0,
            "padx": padx,
            "pady": pady,
            "cursor": "hand2",
            "takefocus": 1,
        }
        if font_spec is not None:
            btn_kwargs["font"] = font_spec
        if width is not None:
            btn_kwargs["width"] = width

        if _USE_LABEL_BUTTONS:
            # macOS Aqua draws tk.Button natively and ignores bg colours, so a
            # Label with click/keyboard bindings keeps the themed look readable.
            del btn_kwargs["command"]
            self.button = tk.Label(self, **btn_kwargs)
            self.button.bind("<ButtonPress-1>", self._on_press)
            self.button.bind("<ButtonRelease-1>", self._on_release)
            self.button.bind("<KeyPress-space>", lambda _e: self._on_click())
            self.button.bind("<KeyPress-Return>", lambda _e: self._on_click())
        else:
            self.button = tk.Button(self, **btn_kwargs)
        self.button.pack(fill="both", expand=True)

        self.button.bind("<Enter>", self._on_enter)
        self.button.bind("<Leave>", self._on_leave)
        self.button.bind("<FocusIn>", self._on_focus_in)
        self.button.bind("<FocusOut>", self._on_focus_out)

    @staticmethod
    def _get_palette(t: dict, variant: str) -> dict[str, str]:
        if variant == "primary":
            return {
                "bg": t["primary"],
                "hover": t["primary_hover"],
                "fg": "#FFFFFF",
                "border": t["primary"],
                "disabled_bg": t["primary_disabled_bg"],
                "disabled_fg": t["primary_disabled_fg"],
                "disabled_border": t["primary_disabled_bg"],
            }
        if variant == "danger":
            return {
                "bg": t["surface"],
                "hover": t["danger_bg"],
                "fg": t["danger"],
                "border": t["danger_border"],
                "disabled_bg": t["surface_alt"],
                "disabled_fg": t["disabled_fg"],
                "disabled_border": t["border"],
            }
        if variant == "replied":
            return {
                "bg": t["surface"],
                "hover": t["replied_bg"],
                "fg": t["replied"],
                "border": t["border_strong"],
                "disabled_bg": t["surface_alt"],
                "disabled_fg": t["disabled_fg"],
                "disabled_border": t["border"],
            }
        if variant == "chip":
            return {
                "bg": t["primary_soft"],
                "hover": t["row_select"],
                "fg": t["primary"],
                "border": t["primary_border"],
                "disabled_bg": t["surface_alt"],
                "disabled_fg": t["disabled_fg"],
                "disabled_border": t["border"],
            }
        return {
            "bg": t["surface"],
            "hover": t["nav_hover"],
            "fg": t["text"],
            "border": t["border_strong"],
            "disabled_bg": t["surface_alt"],
            "disabled_fg": t["disabled_fg"],
            "disabled_border": t["border"],
        }

    def _on_click(self) -> None:
        if self._enabled and self._command:
            self._command()

    def _on_press(self, _event=None) -> None:
        if self._enabled:
            self.button.focus_set()
            self.button.configure(bg=self._palette["hover"])

    def _on_release(self, event) -> None:
        if not self._enabled:
            return
        w = self.button
        inside = 0 <= event.x < w.winfo_width() and 0 <= event.y < w.winfo_height()
        w.configure(bg=self._palette["hover"] if inside else self._palette["bg"])
        if inside:
            self._on_click()

    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self.button.configure(bg=self._palette["hover"])

    def _on_leave(self, _event=None) -> None:
        if self._enabled:
            self.button.configure(bg=self._palette["bg"])

    def _on_focus_in(self, _event=None) -> None:
        if self._enabled:
            self.configure(bg=self._theme["primary"])

    def _on_focus_out(self, _event=None) -> None:
        if self._enabled:
            self.configure(bg=self._palette["border"])

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if enabled:
            self.configure(bg=self._palette["border"])
            self.button.configure(
                state="normal",
                bg=self._palette["bg"],
                fg=self._palette["fg"],
                cursor="hand2",
            )
        else:
            self.configure(bg=self._palette["disabled_border"])
            self.button.configure(
                state="disabled",
                bg=self._palette["disabled_bg"],
                disabledforeground=self._palette["disabled_fg"],
                cursor="arrow",
            )

    def set_text(self, text: str) -> None:
        self.button.configure(text=text)

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        self._palette = self._get_palette(self._theme, variant)
        self.set_enabled(self._enabled)


class ToolTip:
    """Lightweight themed hover tooltip that cleans up timers on destroy."""

    def __init__(self, widget: tk.Misc, text: str, theme: dict, ui_font: str, delay_ms: int = 450) -> None:
        self.widget = widget
        self.text = text
        self.theme = theme
        self.ui_font = ui_font
        self.delay_ms = delay_ms
        self._after_id: str | None = None
        self._tip_win: tk.Toplevel | None = None

        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def set_text(self, text: str) -> None:
        self.text = text

    def _schedule(self, _event=None) -> None:
        self._cancel()
        if not self.text:
            return
        try:
            self._after_id = self.widget.after(self.delay_ms, self._show)
        except tk.TclError:
            self._after_id = None

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _show(self) -> None:
        self._after_id = None
        if self._tip_win is not None or not self.text:
            return
        try:
            if not self.widget.winfo_exists():
                return
            x = self.widget.winfo_rootx() + 10
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except tk.TclError:
            return

        bg = "#1E293B" if not self.theme["is_dark"] else "#F8FAFC"
        fg = "#F8FAFC" if not self.theme["is_dark"] else "#0F172A"
        win = tk.Toplevel(self.widget)
        win.wm_overrideredirect(True)
        win.configure(bg=bg, padx=1, pady=1)
        lbl = tk.Label(win, text=self.text, bg=bg, fg=fg, font=(self.ui_font, 8), padx=8, pady=4, justify="left")
        lbl.pack()
        win.update_idletasks()
        sw = win.winfo_screenwidth()
        w = win.winfo_width()
        if x + w > sw - 12:
            x = max(12, sw - w - 12)
        win.wm_geometry(f"+{x}+{y}")
        self._tip_win = win

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except tk.TclError:
                pass
            self._tip_win = None

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self.widget:
            self._hide()


class ShortcutsDialog(tk.Toplevel):
    """Compact keyboard shortcuts reference popup."""

    def __init__(self, parent: tk.Misc, ui_font: str, mono_font: str, theme: dict, scale: float) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title("Keyboard Shortcuts")
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(18))
        box.pack(fill="both", expand=True)
        tk.Label(box, text="Keyboard Shortcuts", bg=theme["surface"], fg=theme["text"], font=(ui_font, 13, "bold"), anchor="w").pack(fill="x", pady=(0, s(10)))

        shortcuts = [
            ("Ctrl + 1 / 2 / 3 / 4 / 5", "Switch between Recruiters, Templates, Send, Settings, Stats"),
            ("Ctrl + S", "Save active template or settings"),
            ("Ctrl + F", "Jump to Recruiter search box"),
            ("Ctrl + N", "Add a new recruiter"),
            ("Ctrl + A", "Select all visible rows in table"),
            ("Escape", "Clear current table selection"),
            ("Ctrl + Z", "Undo last table edit or delete"),
            ("F5", "Reload recruiters CSV from disk"),
            ("Delete", "Delete selected recruiter(s)"),
            ("Double-click row", "Edit recruiter details"),
            ("Right-click row", "Open quick-actions menu"),
            ("Ctrl + /", "Open this shortcuts guide"),
        ]
        for keys, desc in shortcuts:
            r = tk.Frame(box, bg=theme["surface"])
            r.pack(fill="x", pady=s(2))
            tk.Label(
                r,
                text=keys,
                width=22,
                anchor="w",
                bg=theme["surface_alt"],
                fg=theme["primary"],
                font=(mono_font, 8, "bold"),
                padx=s(6),
                pady=s(2),
            ).pack(side="left", padx=(0, s(10)))
            tk.Label(r, text=desc, anchor="w", bg=theme["surface"], fg=theme["text_secondary"], font=(ui_font, 9)).pack(side="left", fill="x", expand=True)

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x", pady=(s(14), 0))
        FlatButton(btns, "Close", self.destroy, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(5)).pack(side="right")

        self.bind("<Escape>", lambda _e: self.destroy())
        center_dialog(self, parent)


class Card(tk.Frame):
    """Surface card with subtle 1px border."""

    def __init__(self, parent: tk.Misc, theme: dict, *, padx: int = 16, pady: int = 14, bg: str | None = None) -> None:
        super().__init__(parent, bg=theme["border"], padx=1, pady=1)
        self.body = tk.Frame(self, bg=bg or theme["surface"], padx=padx, pady=pady)
        self.body.pack(fill="both", expand=True)


def center_dialog(dlg: tk.Toplevel, parent: tk.Misc) -> None:
    dlg.update_idletasks()
    w = dlg.winfo_width()
    h = dlg.winfo_height()
    px = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
    py = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
    sw = dlg.winfo_screenwidth()
    sh = dlg.winfo_screenheight()
    px = max(24, min(px, sw - w - 24))
    py = max(24, min(py, sh - h - 24))
    dlg.geometry(f"+{px}+{py}")
