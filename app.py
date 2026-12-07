"""Modern local desktop UI for OutReach (Gmail, Outlook, and Proton Mail).

Zero external dependencies — runs on Python's built-in tkinter/ttk (Tcl/Tk 9+)
and reuses all email, CSV, template, throttling, and logging logic from
send_emails.py so the GUI and CLI stay completely in sync.
"""

from __future__ import annotations

import csv
import ctypes
import datetime as dt
import io
import json
import os
import queue
import random
import re
import shutil
import smtplib
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlparse
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]

import send_emails as core
from welcome_wizard import APP_NAME, WelcomeOverlay, load_brand_logo

SUPPORT_AUTHOR = "Gabrielius Uosis"
SUPPORT_EMAIL = "gabrieliusuosis@gmail.com"
GITHUB_REPO_URL = "https://github.com/GabrieliusUosis/OutReach"

# Enable crisp high-DPI rendering on Windows before creating Tk root.
if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

# --- Theme Palettes ---
THEMES: dict[str, dict[str, str | bool]] = {
    "light": {
        "is_dark": False,
        "bg": "#F4F6F9",
        "surface": "#FFFFFF",
        "surface_alt": "#F8FAFC",
        "input_bg": "#FFFFFF",
        "border": "#E2E8F0",
        "border_strong": "#CBD5E1",
        "text": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "primary": "#2563EB",
        "primary_hover": "#1D4ED8",
        "primary_soft": "#EFF6FF",
        "primary_border": "#BFDBFE",
        "primary_disabled_bg": "#93C5FD",
        "primary_disabled_fg": "#EFF6FF",
        "nav_hover": "#F1F5F9",
        "success": "#15803D",
        "success_bg": "#DCFCE7",
        "replied": "#0F766E",
        "replied_bg": "#CCFBF1",
        "replied_row_bg": "#F0FDFA",
        "followup": "#6D28D9",
        "followup_bg": "#EDE9FE",
        "followup_row_bg": "#F5F3FF",
        "sent_row_bg": "#F1F5F9",
        "sent_row_fg": "#94A3B8",
        "skip_row_bg": "#F8FAFC",
        "skip_row_fg": "#94A3B8",
        "failed_row_bg": "#FEF2F2",
        "issue_row_bg": "#FFFBEB",
        "warn": "#B45309",
        "warn_bg": "#FEF3C7",
        "warn_border": "#FCD34D",
        "danger": "#DC2626",
        "danger_bg": "#FEE2E2",
        "danger_border": "#FCA5A5",
        "neutral_bg": "#F1F5F9",
        "row_select": "#DBEAFE",
        "scroll_thumb": "#CBD5E1",
        "scroll_thumb_active": "#94A3B8",
        "disabled_fg": "#94A3B8",
        "log_bg": "#0F172A",
        "log_fg": "#E2E8F0",
        "log_ok": "#4ADE80",
        "log_warn": "#FBBF24",
        "log_err": "#F87171",
        "log_info": "#93C5FD",
    },
    "dark": {
        "is_dark": True,
        "bg": "#0B1120",
        "surface": "#111827",
        "surface_alt": "#172033",
        "input_bg": "#0F172A",
        "border": "#263244",
        "border_strong": "#334155",
        "text": "#F1F5F9",
        "text_secondary": "#CBD5E1",
        "text_muted": "#94A3B8",
        "primary": "#3B82F6",
        "primary_hover": "#2563EB",
        "primary_soft": "#172554",
        "primary_border": "#1D4ED8",
        "primary_disabled_bg": "#1E3A8A",
        "primary_disabled_fg": "#93C5FD",
        "nav_hover": "#1E293B",
        "success": "#4ADE80",
        "success_bg": "#14532D",
        "replied": "#2DD4BF",
        "replied_bg": "#134E4A",
        "replied_row_bg": "#0D2B2A",
        "followup": "#C4B5FD",
        "followup_bg": "#3B0764",
        "followup_row_bg": "#231942",
        "sent_row_bg": "#141C2B",
        "sent_row_fg": "#64748B",
        "skip_row_bg": "#121926",
        "skip_row_fg": "#64748B",
        "failed_row_bg": "#2D1418",
        "issue_row_bg": "#2C210E",
        "warn": "#FBBF24",
        "warn_bg": "#451A03",
        "warn_border": "#92400E",
        "danger": "#F87171",
        "danger_bg": "#450A0A",
        "danger_border": "#991B1B",
        "neutral_bg": "#1E293B",
        "row_select": "#1E3A5F",
        "scroll_thumb": "#334155",
        "scroll_thumb_active": "#475569",
        "disabled_fg": "#475569",
        "log_bg": "#070B14",
        "log_fg": "#E2E8F0",
        "log_ok": "#4ADE80",
        "log_warn": "#FBBF24",
        "log_err": "#F87171",
        "log_info": "#93C5FD",
    },
}

GREETING_OPTIONS = [
    "Auto (time of day)",
    "Good morning",
    "Good afternoon",
    "Good evening",
    "Hello",
    "Hi",
]

FILTER_OPTIONS = (
    "All",
    "Ready",
    "Missing Email",
    "Follow-up",
    "Sent",
    "Replied",
    "Skipped",
    "Failed",
    "Issues",
)

PRIMARY_FILTER_PILLS = (
    ("All", "All"),
    ("Ready", "Ready"),
    ("Missing Email", "No Email"),
    ("Follow-up", "Follow-up"),
    ("Sent", "Sent"),
    ("Replied", "Replied"),
)

OPTIONAL_FILTER_PILLS = (
    ("Skipped", "Skipped"),
    ("Failed", "Failed"),
    ("Issues", "Issues"),
)

AUDIENCE_OPTIONS = (
    ("all", "Everyone"),
    ("recruiters", "Recruiters"),
    ("founders", "Founders / Eng"),
)

STATUS_SORT_ORDER = {
    "Ready": 0,
    "Failed": 1,
    "Follow-up": 2,
    "Missing Email": 3,
    "Issues": 4,
    "Skipped": 5,
    "Sent": 6,
    "Replied": 7,
}

TEMPLATES_DIR_NAME = "templates"
DEFAULT_COLUMNS = ["name", "email", "company", "title", "role", "linkedin", "notes", "status", "sent_at"]

HEADER_ALIASES = {
    "name": {"name", "recruiter", "recruiter name", "full name", "contact", "contact name"},
    "first_name": {"first", "first name", "firstname", "given name"},
    "last_name": {"last", "last name", "lastname", "surname"},
    "email": {"email", "e-mail", "email address", "mail", "work email"},
    "company": {"company", "company name", "organization", "org", "employer", "firm"},
    "title": {"title", "job title", "contact title", "recruiter title", "headline"},
    "role": {"role", "target role", "position", "job", "internship", "opportunity"},
    "linkedin": {"linkedin", "linkedin url", "linkedin profile", "profile", "profile url", "url"},
    "notes": {"notes", "note", "comment", "comments", "memo", "details"},
}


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


def normalize_http_url(raw: str) -> str:
    """Normalize optional web URL and allow only http/https schemes."""
    text = (raw or "").strip()
    if not text:
        return ""
    if any(ch in text for ch in ("\r", "\n", " ")):
        raise ValueError("URL cannot contain spaces or line breaks.")
    candidate = text if "://" in text else f"https://{text}"
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https") or "." not in parsed.netloc:
        raise ValueError(f"Enter a valid http/https URL (got {text!r}).")
    return candidate


def open_local_file(path: Path) -> None:
    """Open a local file using the OS default application."""
    if not path.is_file():
        raise FileNotFoundError(f"File not found:\n{path}")
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def slugify_template_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned


def prettify_template_stem(stem: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[_\-]+", stem) if part) or stem


def list_available_templates(base_dir: Path, active_path: Path) -> list[tuple[str, Path]]:
    """Return ordered list of (display_label, resolved_path) for saved templates."""
    items: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    default_path = (base_dir / core.DEFAULT_TEMPLATE).resolve()
    if default_path.is_file():
        items.append(("Default (email_template.txt)", default_path))
        seen.add(default_path)

    tpl_dir = base_dir / TEMPLATES_DIR_NAME
    if tpl_dir.is_dir():
        for p in sorted(tpl_dir.glob("*.txt"), key=lambda x: x.stem.lower()):
            rp = p.resolve()
            if rp not in seen:
                items.append((prettify_template_stem(p.stem), rp))
                seen.add(rp)

    active_resolved = active_path.resolve()
    if active_resolved not in seen:
        label = (
            "Default (email_template.txt)"
            if active_resolved == default_path
            else f"Custom ({active_resolved.name})"
        )
        items.append((label, active_resolved))

    return items


def _match_header_key(header: str) -> str | None:
    norm = re.sub(r"\s+", " ", (header or "").strip().lower().replace("_", " ").replace("-", " "))
    for canonical, aliases in HEADER_ALIASES.items():
        if norm in aliases:
            return canonical
    return None


def parse_bulk_rows(raw_text: str) -> tuple[list[dict[str, str]], int]:
    """Parse pasted tab/comma/semicolon rows into recruiter dicts.

    Returns (valid_records, incomplete_or_invalid_count).
    """
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return [], 0

    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines:
        return [], 0

    sample = "\n".join(lines[:5])
    if "\t" in sample:
        delimiter = "\t"
    elif "," in sample:
        delimiter = ","
    elif ";" in sample:
        delimiter = ";"
    else:
        delimiter = ","

    parsed_rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    parsed_rows = [r for r in parsed_rows if any(cell.strip() for cell in r)]
    if not parsed_rows:
        return [], 0

    # Detect header row if at least 2 recognized column names appear
    header_matches = {idx: _match_header_key(cell) for idx, cell in enumerate(parsed_rows[0])}
    recognized = {k: idx for idx, k in header_matches.items() if k is not None}
    has_header = len(recognized) >= 2 and ("email" in recognized or "company" in recognized or "name" in recognized)

    data_rows = parsed_rows[1:] if has_header else parsed_rows
    records: list[dict[str, str]] = []
    invalid_count = 0

    for row in data_rows:
        def get_col(key: str, pos: int) -> str:
            if has_header:
                idx = recognized.get(key)
                return row[idx].strip() if (idx is not None and idx < len(row)) else ""
            return row[pos].strip() if pos < len(row) else ""

        name = get_col("name", 0)
        if not name and has_header:
            first = get_col("first_name", -1)
            last = get_col("last_name", -1)
            name = f"{first} {last}".strip()

        email = get_col("email", 1)
        company = get_col("company", 2)
        title = get_col("title", -1) if has_header else ""
        role = get_col("role", 3)
        linkedin_raw = get_col("linkedin", 4)
        notes = get_col("notes", 5)

        if not name or not company or not core.is_valid_email(email):
            invalid_count += 1
            continue

        linkedin = ""
        if linkedin_raw:
            try:
                linkedin = normalize_http_url(linkedin_raw)
            except ValueError:
                linkedin = ""

        records.append(
            {
                "name": name,
                "email": email,
                "company": company,
                "title": title,
                "role": role,
                "linkedin": linkedin,
                "notes": notes,
            }
        )

    return records, invalid_count


def parse_merge_csv(csv_path: Path) -> tuple[list[dict[str, str]], int]:
    """Read an external CSV file using flexible header mapping."""
    content = csv_path.read_text(encoding="utf-8-sig")
    return parse_bulk_rows(content)


def read_env_dict(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            quote = val[0]
            val = val[1:-1]
            if quote == '"':
                val = val.replace('\\"', '"')
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        values[key] = val
    return values


def format_env_value(value: str) -> str:
    clean = value.replace("\r", "").replace("\n", "").strip()
    if not clean:
        return ""
    if any(ch in clean for ch in (" ", "#", '"', "'", "=")):
        escaped = clean.replace('"', '\\"')
        return f'"{escaped}"'
    return clean


MANAGED_ENV_KEYS = (
    "EMAIL_PROVIDER",
    "EMAIL_ADDRESS",
    "EMAIL_PASSWORD",
    "GMAIL_ADDRESS",
    "GMAIL_APP_PASSWORD",
    "OUTLOOK_ADDRESS",
    "PROTON_BRIDGE_ADDRESS",
    "PROTON_BRIDGE_PASSWORD",
    "PROTON_SMTP_ADDRESS",
    "PROTON_SMTP_PASSWORD",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_SECURITY",
    "SMTP_USERNAME",
    "SMTP_CA_CERT",
    "OUTLOOK_CLIENT_ID",
    "OUTLOOK_TENANT",
    "SENDER_NAME",
    "RESUME_PATH",
    "DEFAULT_ROLE",
    "DAILY_LIMIT",
    "MIN_DELAY_SECONDS",
    "MAX_DELAY_SECONDS",
    "FOLLOWUP_DAYS",
    "SIGNATURE_GITHUB",
    "SIGNATURE_LINKEDIN",
    "SIGNATURE_PORTFOLIO",
    "UI_THEME",
    "USER_FIELD",
    "ONBOARDING_COMPLETED",
)


def sync_env_to_environ(data: dict[str, str]) -> None:
    """Sync saved .env keys into os.environ, clearing stale keys when switching providers."""
    for key in MANAGED_ENV_KEYS:
        if key in data and data[key] != "":
            os.environ[key] = data[key]
        else:
            os.environ.pop(key, None)


def write_env_file(env_path: Path, data: dict[str, str]) -> None:
    provider = core.normalize_provider(data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))

    lines = [
        f"# Saved by {APP_NAME} desktop app",
        "# Never share or commit this file to GitHub.",
        "",
        f"EMAIL_PROVIDER={format_env_value(provider)}",
    ]

    # Store each provider under its own dedicated keys so switching providers
    # never carries one provider's email or password into another.
    for pkey in core.PROVIDER_KEYS:
        addr_key, pw_key = core.get_provider_env_keys(pkey)
        p_email, p_raw_pw = core.extract_provider_credentials(data, pkey, active_provider=provider)
        p_pw = core.normalize_password(pkey, p_raw_pw) if pw_key is not None else ""
        if pkey == provider or p_email or p_pw:
            lines.append(f"{addr_key}={format_env_value(p_email)}")
            if pw_key is not None:
                lines.append(f"{pw_key}={format_env_value(p_pw)}")

    bridge_email, bridge_pw = core.extract_provider_credentials(data, "proton_bridge", active_provider=provider)
    if provider == "proton_bridge" or bridge_email or bridge_pw or (data.get("SMTP_CA_CERT") or "").strip():
        b_spec = core.get_provider_spec("proton_bridge")
        host = (data.get("SMTP_HOST") or b_spec.default_host).strip()
        port = (data.get("SMTP_PORT") or str(b_spec.default_port)).strip()
        sec = (data.get("SMTP_SECURITY") or b_spec.default_security).strip().lower()
        lines.extend(
            [
                f"SMTP_HOST={format_env_value(host)}",
                f"SMTP_PORT={format_env_value(port)}",
                f"SMTP_SECURITY={format_env_value(sec)}",
            ]
        )
        if (data.get("SMTP_CA_CERT") or "").strip():
            lines.append(f"SMTP_CA_CERT={format_env_value(data.get('SMTP_CA_CERT', ''))}")

    # Preserve Outlook Client ID / tenant if configured (even when on another provider)
    outlook_cid = (data.get("OUTLOOK_CLIENT_ID") or "").strip()
    outlook_tenant = (data.get("OUTLOOK_TENANT") or "").strip()
    if provider == "outlook" or outlook_cid:
        lines.append(f"OUTLOOK_CLIENT_ID={format_env_value(outlook_cid)}")
        lines.append(f"OUTLOOK_TENANT={format_env_value(outlook_tenant or core.DEFAULT_OUTLOOK_TENANT)}")

    lines.extend(
        [
            f"SENDER_NAME={format_env_value(data.get('SENDER_NAME', ''))}",
            f"RESUME_PATH={format_env_value(data.get('RESUME_PATH', ''))}",
            f"DEFAULT_ROLE={format_env_value(data.get('DEFAULT_ROLE', core.DEFAULT_ROLE_FALLBACK))}",
            f"DAILY_LIMIT={format_env_value(data.get('DAILY_LIMIT', str(core.DEFAULT_DAILY_LIMIT)))}",
            f"MIN_DELAY_SECONDS={format_env_value(data.get('MIN_DELAY_SECONDS', str(int(core.DEFAULT_MIN_DELAY))))}",
            f"MAX_DELAY_SECONDS={format_env_value(data.get('MAX_DELAY_SECONDS', str(int(core.DEFAULT_MAX_DELAY))))}",
            f"FOLLOWUP_DAYS={format_env_value(data.get('FOLLOWUP_DAYS', str(core.DEFAULT_FOLLOWUP_DAYS)))}",
            f"SIGNATURE_GITHUB={format_env_value(data.get('SIGNATURE_GITHUB', ''))}",
            f"SIGNATURE_LINKEDIN={format_env_value(data.get('SIGNATURE_LINKEDIN', ''))}",
            f"SIGNATURE_PORTFOLIO={format_env_value(data.get('SIGNATURE_PORTFOLIO', ''))}",
            f"UI_THEME={format_env_value(data.get('UI_THEME', 'light'))}",
            f"USER_FIELD={format_env_value(data.get('USER_FIELD', 'stem'))}",
            f"ONBOARDING_COMPLETED={format_env_value(data.get('ONBOARDING_COMPLETED', 'false'))}",
            "",
        ]
    )
    env_path.write_text("\n".join(lines), encoding="utf-8")


# On macOS, tk.Button is drawn by the native Aqua theme, which ignores custom
# background colours (white text then lands on a white button).
_USE_LABEL_BUTTONS = sys.platform == "darwin"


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
            ("Ctrl + 1 / 2 / 3 / 4", "Switch between Recruiters, Templates, Send, Settings"),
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


def is_founder_or_eng_title(title: str) -> bool:
    return core.is_founder_or_eng_title(title)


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


class TemplateNameDialog(tk.Toplevel):
    """Small themed prompt for naming a new or duplicated email template."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        title: str,
        subtitle: str,
        initial: str = "",
    ) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title(title)
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        self.result: str | None = None
        self.var_name = tk.StringVar(value=initial)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(18))
        box.pack(fill="both", expand=True)

        tk.Label(box, text=title, bg=theme["surface"], fg=theme["text"], font=(ui_font, 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(box, text=subtitle, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8), anchor="w").pack(fill="x", pady=(2, s(12)))

        entry = ttk.Entry(box, textvariable=self.var_name, width=36, font=(ui_font, 10))
        entry.pack(fill="x", ipady=s(3))

        self.err_lbl = tk.Label(box, text="", bg=theme["surface"], fg=theme["danger"], font=(ui_font, 8), anchor="w")
        self.err_lbl.pack(fill="x", pady=(s(5), s(10)))

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        FlatButton(btns, "Create", self._save, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(5)).pack(side="right")
        FlatButton(btns, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(5)).pack(side="right", padx=(0, s(8)))

        self.bind("<Return>", lambda _e: self._save())
        self.bind("<Escape>", lambda _e: self.destroy())
        center_dialog(self, parent)
        entry.focus_set()
        entry.select_range(0, "end")

    def _save(self) -> None:
        slug = slugify_template_name(self.var_name.get())
        if not slug:
            self.err_lbl.configure(text="Enter a template name using letters or numbers.")
            return
        self.result = slug
        self.destroy()


class RecruiterDialog(tk.Toplevel):
    """Modal dialog for adding or editing a single recruiter row."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        title: str,
        initial: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title(title)
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        self.result: dict[str, str] | None = None
        init = initial or {}

        container = tk.Frame(self, bg=theme["surface"], padx=s(24), pady=s(18))
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text=title,
            bg=theme["surface"],
            fg=theme["text"],
            font=(ui_font, 13, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, s(12)))

        self.vars: dict[str, tk.StringVar] = {
            "name": tk.StringVar(value=init.get("name", "")),
            "email": tk.StringVar(value=init.get("email", "")),
            "company": tk.StringVar(value=init.get("company", "")),
            "title": tk.StringVar(value=init.get("title", "")),
            "role": tk.StringVar(value=init.get("role", "")),
            "linkedin": tk.StringVar(value=init.get("linkedin", "")),
            "status": tk.StringVar(value=init.get("status", "")),
        }

        fields = [
            ("Contact Name *", "name", "e.g. Amie Box ({first_name} = Amie)"),
            ("Email Address (optional)", "email", "Blank stays in 'No Email' until filled"),
            ("Company *", "company", "e.g. Jane Street"),
            ("Their Job Title (optional)", "title", "e.g. Campus Recruiter / CTO"),
            ("Target Role / Internship (optional)", "role", "Blank uses fallback role"),
            ("LinkedIn URL (optional)", "linkedin", "e.g. linkedin.com/in/amie"),
        ]

        first_entry = None
        for label_text, key, hint in fields:
            row = tk.Frame(container, bg=theme["surface"])
            row.pack(fill="x", pady=(0, s(8)))
            hdr = tk.Frame(row, bg=theme["surface"])
            hdr.pack(fill="x", pady=(0, 2))
            tk.Label(hdr, text=label_text, bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold")).pack(side="left")
            tk.Label(hdr, text=hint, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8)).pack(side="right")
            entry = ttk.Entry(row, textvariable=self.vars[key], width=46, font=(ui_font, 9))
            entry.pack(fill="x", ipady=s(3))
            if first_entry is None:
                first_entry = entry

        status_row = tk.Frame(container, bg=theme["surface"])
        status_row.pack(fill="x", pady=(0, s(8)))
        tk.Label(status_row, text="Status", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        ttk.Combobox(
            status_row,
            textvariable=self.vars["status"],
            values=("", "sent", "replied", "skip", "failed"),
            state="readonly",
            font=(ui_font, 9),
        ).pack(fill="x", ipady=s(1))

        notes_row = tk.Frame(container, bg=theme["surface"])
        notes_row.pack(fill="x", pady=(0, s(6)))
        tk.Label(notes_row, text="Notes (optional)", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        nb = tk.Frame(notes_row, bg=theme["border_strong"], padx=1, pady=1)
        nb.pack(fill="x")
        self.notes_text = tk.Text(
            nb,
            width=44,
            height=3,
            bg=theme["input_bg"],
            fg=theme["text"],
            insertbackground=theme["text"],
            font=(ui_font, 9),
            relief="flat",
            wrap="word",
            padx=s(8),
            pady=s(6),
        )
        self.notes_text.pack(fill="x")
        self.notes_text.insert("1.0", init.get("notes", ""))

        self.error_lbl = tk.Label(container, text="", bg=theme["surface"], fg=theme["danger"], font=(ui_font, 8), anchor="w")
        self.error_lbl.pack(fill="x", pady=(s(4), s(8)))

        btn_bar = tk.Frame(container, bg=theme["surface"])
        btn_bar.pack(fill="x")
        FlatButton(btn_bar, "Save", self._on_save, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(16), pady=s(5)).pack(side="right")
        FlatButton(btn_bar, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(5)).pack(side="right", padx=(0, s(8)))

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Control-Return>", lambda _e: self._on_save())
        center_dialog(self, parent)
        if first_entry is not None:
            first_entry.focus_set()

    def _on_save(self) -> None:
        name = self.vars["name"].get().strip()
        email = self.vars["email"].get().strip()
        company = self.vars["company"].get().strip()
        title = self.vars["title"].get().strip()
        role = self.vars["role"].get().strip()
        linkedin_raw = self.vars["linkedin"].get().strip()
        status = self.vars["status"].get().strip().lower()
        notes = " ".join(self.notes_text.get("1.0", "end-1c").splitlines()).strip()

        if not name:
            self.error_lbl.configure(text="Please enter the contact's name.")
            return
        if email and not core.is_valid_email(email):
            self.error_lbl.configure(text="Please enter a valid email address (or leave blank for now).")
            return
        if email:
            typo_warn = core.check_email_typo(email)
            if typo_warn:
                keep = messagebox.askyesno(
                    "Possible Email Typo",
                    f"{typo_warn}\n\nSave '{email}' anyway?",
                    parent=self,
                )
                if not keep:
                    self.error_lbl.configure(text=typo_warn)
                    return
        if not company:
            self.error_lbl.configure(text="Please enter the company name.")
            return

        linkedin = ""
        if linkedin_raw:
            try:
                linkedin = normalize_http_url(linkedin_raw)
            except ValueError as exc:
                self.error_lbl.configure(text=str(exc))
                return

        self.result = {
            "name": name,
            "email": email,
            "company": company,
            "title": title,
            "role": role,
            "linkedin": linkedin,
            "notes": notes,
            "status": status,
        }
        self.destroy()


class BulkImportDialog(tk.Toplevel):
    """Bulk-paste rows (from Sheets/Excel/CSV) or merge another CSV file, skipping duplicates."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        mono_font: str,
        theme: dict,
        scale: float,
        existing_emails: set[str],
        initial_dir: Path,
    ) -> None:
        super().__init__(parent)
        self.theme = theme
        self.existing_emails = {e.lower() for e in existing_emails if e}
        self.initial_dir = initial_dir
        self.result: list[dict[str, str]] | None = None
        self._pending_new: list[dict[str, str]] = []
        self._file_records: list[dict[str, str]] = []
        self._file_invalid = 0
        self._mode = "paste"

        s = lambda px: max(1, int(round(px * scale)))
        self.title("Import / Bulk Paste Recruiters")
        self.geometry(f"{s(720)}x{s(520)}")
        self.configure(bg=theme["surface"])
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(18))
        box.pack(fill="both", expand=True)

        tk.Label(box, text="Import or Paste Recruiters", bg=theme["surface"], fg=theme["text"], font=(ui_font, 13, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            box,
            text="Duplicate email addresses already in your list (or repeated inside the import) are automatically skipped.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(2, s(12)))

        # Mode switch buttons
        tab_bar = tk.Frame(box, bg=theme["surface"])
        tab_bar.pack(fill="x", pady=(0, s(10)))
        self.btn_tab_paste = FlatButton(tab_bar, "Paste Rows (Sheets / Excel / CSV)", lambda: self._set_mode("paste"), theme, variant="primary", font_spec=(ui_font, 8, "bold"), padx=s(12), pady=s(5))
        self.btn_tab_paste.pack(side="left")
        self.btn_tab_csv = FlatButton(tab_bar, "Merge CSV File…", lambda: self._set_mode("csv"), theme, variant="secondary", font_spec=(ui_font, 8, "bold"), padx=s(12), pady=s(5))
        self.btn_tab_csv.pack(side="left", padx=(s(8), 0))

        # Paste pane
        self.paste_pane = tk.Frame(box, bg=theme["surface"])
        tk.Label(
            self.paste_pane,
            text="Order (header optional):  name, email, company, role, linkedin, notes   (tabs or commas both work)",
            bg=theme["surface"],
            fg=theme["text_secondary"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(0, s(4)))
        tb = tk.Frame(self.paste_pane, bg=theme["border_strong"], padx=1, pady=1)
        tb.pack(fill="both", expand=True)
        self.paste_text = tk.Text(
            tb,
            width=1,
            height=10,
            bg=theme["input_bg"],
            fg=theme["text"],
            insertbackground=theme["text"],
            font=(mono_font, 9),
            relief="flat",
            wrap="none",
            padx=s(10),
            pady=s(8),
        )
        sb = ttk.Scrollbar(tb, orient="vertical", command=self.paste_text.yview)
        self.paste_text.configure(yscrollcommand=sb.set)
        self.paste_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.paste_text.bind("<KeyRelease>", lambda _e: self._recompute())
        self.paste_text.bind("<<Paste>>", lambda _e: self.after(20, self._recompute))

        # CSV pane
        self.csv_pane = tk.Frame(box, bg=theme["surface"])
        pick_row = tk.Frame(self.csv_pane, bg=theme["surface_alt"], padx=s(12), pady=s(12), highlightbackground=theme["border"], highlightthickness=1)
        pick_row.pack(fill="x", pady=(0, s(8)))
        self.csv_file_lbl = tk.Label(pick_row, text="No file selected yet.", bg=theme["surface_alt"], fg=theme["text_muted"], font=(ui_font, 9), anchor="w")
        self.csv_file_lbl.pack(side="left", fill="x", expand=True)
        FlatButton(pick_row, "Browse CSV…", self._browse_csv, theme, variant="secondary", font_spec=(ui_font, 8, "bold"), padx=s(10), pady=s(4)).pack(side="right")

        pb = tk.Frame(self.csv_pane, bg=theme["border"], padx=1, pady=1)
        pb.pack(fill="both", expand=True)
        self.csv_preview = tk.Text(pb, width=1, height=9, bg=theme["surface_alt"], fg=theme["text"], font=(mono_font, 8), relief="flat", padx=s(10), pady=s(8), state="disabled")
        csb = ttk.Scrollbar(pb, orient="vertical", command=self.csv_preview.yview)
        self.csv_preview.configure(yscrollcommand=csb.set)
        self.csv_preview.pack(side="left", fill="both", expand=True)
        csb.pack(side="right", fill="y")

        self.paste_pane.pack(fill="both", expand=True)

        # Summary + buttons
        self.summary_lbl = tk.Label(
            box,
            text="Paste rows above or choose a CSV file to preview.",
            bg=theme["surface_alt"],
            fg=theme["text_secondary"],
            font=(ui_font, 9, "bold"),
            anchor="w",
            padx=s(10),
            pady=s(7),
            highlightbackground=theme["border"],
            highlightthickness=1,
        )
        self.summary_lbl.pack(fill="x", pady=(s(10), s(12)))

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        self.btn_import = FlatButton(btns, "Add 0 Recruiters", self._confirm, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(16), pady=s(6))
        self.btn_import.pack(side="right")
        self.btn_import.set_enabled(False)
        FlatButton(btns, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(6)).pack(side="right", padx=(0, s(8)))

        self.bind("<Escape>", lambda _e: self.destroy())
        center_dialog(self, parent)
        self.paste_text.focus_set()

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode == "paste":
            self.csv_pane.pack_forget()
            self.paste_pane.pack(fill="both", expand=True, before=self.summary_lbl)
            self.btn_tab_paste._palette = FlatButton._get_palette(self.theme, "primary")
            self.btn_tab_csv._palette = FlatButton._get_palette(self.theme, "secondary")
        else:
            self.paste_pane.pack_forget()
            self.csv_pane.pack(fill="both", expand=True, before=self.summary_lbl)
            self.btn_tab_paste._palette = FlatButton._get_palette(self.theme, "secondary")
            self.btn_tab_csv._palette = FlatButton._get_palette(self.theme, "primary")
        self.btn_tab_paste.set_enabled(True)
        self.btn_tab_csv.set_enabled(True)
        if mode == "csv" and not self._file_records and self.csv_file_lbl.cget("text").startswith("No file"):
            self._browse_csv()
        self._recompute()

    def _browse_csv(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Select CSV to Merge",
            initialdir=str(self.initial_dir),
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not chosen:
            return
        p = Path(chosen)
        try:
            recs, inv = parse_merge_csv(p)
        except Exception as exc:
            messagebox.showerror("Could Not Read CSV", str(exc), parent=self)
            return
        self._file_records = recs
        self._file_invalid = inv
        self.csv_file_lbl.configure(text=str(p), fg=self.theme["text"])
        self._recompute()

    def _recompute(self) -> None:
        if self._mode == "paste":
            recs, invalid = parse_bulk_rows(self.paste_text.get("1.0", "end-1c"))
        else:
            recs, invalid = self._file_records, self._file_invalid

        seen = set(self.existing_emails)
        new_items: list[dict[str, str]] = []
        dups = 0
        for r in recs:
            em = r["email"].lower()
            if em in seen:
                dups += 1
                continue
            seen.add(em)
            new_items.append(r)

        self._pending_new = new_items
        if self._mode == "csv":
            self.csv_preview.configure(state="normal")
            self.csv_preview.delete("1.0", "end")
            for i, r in enumerate(new_items[:100], start=1):
                role_part = f" ({r['role']})" if r["role"] else ""
                self.csv_preview.insert("end", f"{i:>3}. {r['name']} <{r['email']}> — {r['company']}{role_part}\n")
            if len(new_items) > 100:
                self.csv_preview.insert("end", f"\n... and {len(new_items) - 100} more new row(s).\n")
            elif not new_items and (dups or invalid):
                self.csv_preview.insert("end", "No new unique valid rows found in this file.\n")
            self.csv_preview.configure(state="disabled")

        if not recs and not invalid:
            self.summary_lbl.configure(text="Paste rows above or choose a CSV file to preview.", fg=self.theme["text_muted"])
        else:
            color = self.theme["success"] if new_items else self.theme["warn"]
            self.summary_lbl.configure(
                text=f"{len(new_items)} new to add  ·  {dups} duplicate(s) skipped  ·  {invalid} incomplete/invalid skipped",
                fg=color,
            )

        noun = "Recruiter" if len(new_items) == 1 else "Recruiters"
        self.btn_import.set_text(f"Add {len(new_items)} {noun}")
        self.btn_import.set_enabled(bool(new_items))

    def _confirm(self) -> None:
        if self._pending_new:
            self.result = list(self._pending_new)
        self.destroy()


class ConfirmSendDialog(tk.Toplevel):
    """Split confirmation dialog with per-recipient email preview & two-step 'Are you sure?'."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        sender_display: str,
        template_label: str,
        attachment_text: str,
        delay_text: str,
        sent_today: int,
        daily_limit: int,
        rendered_items: list[tuple[core.RecruiterRow, str, str]],
        reroll_fn=None,
        followup_emails: set[str] | None = None,
        item_templates: list[str] | None = None,
        item_attachments: list[str] | None = None,
        safety_warnings: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme
        self.reroll_fn = reroll_fn
        self.rendered_items = list(rendered_items)
        self.followup_emails = followup_emails or set()
        self.item_templates = list(item_templates) if item_templates else None
        self.item_attachments = list(item_attachments) if item_attachments else None
        self.safety_warnings = list(safety_warnings) if safety_warnings else []
        self.confirmed = False
        self._armed = False
        self._selected_idx = 0

        s = lambda px: max(1, int(round(px * scale)))
        self.title("Review & Confirm Live Send")
        self.geometry(f"{s(900)}x{s(590)}")
        self.minsize(s(740), s(480))
        self.configure(bg=theme["surface"])
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        count = len(self.rendered_items)
        box = tk.Frame(self, bg=theme["surface"], padx=s(20), pady=s(16))
        box.pack(fill="both", expand=True)

        tk.Label(box, text=f"Review {count} live email(s) before sending", bg=theme["surface"], fg=theme["text"], font=(ui_font, 14, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            box,
            text="Click any recipient on the left to inspect the exact message that will be sent. You can pause or stop anytime.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(2, s(10)))

        # Compact metadata strip
        meta = tk.Frame(box, bg=theme["surface_alt"], padx=s(12), pady=s(8), highlightbackground=theme["border"], highlightthickness=1)
        meta.pack(fill="x", pady=(0, s(10)))
        summary_line = (
            f"From: {sender_display}   ·   Template: {template_label}   ·   "
            f"Attach: {attachment_text}   ·   Delay: {delay_text}   ·   "
            f"Today after: {sent_today + count} / {daily_limit}"
        )
        tk.Label(meta, text=summary_line, bg=theme["surface_alt"], fg=theme["text_secondary"], font=(ui_font, 8, "bold"), anchor="w", justify="left", wraplength=s(830)).pack(fill="x")

        if self.safety_warnings:
            warn_box = tk.Frame(
                box,
                bg=theme["warn_bg"],
                padx=s(12),
                pady=s(7),
                highlightbackground=theme["warn_border"],
                highlightthickness=1,
            )
            warn_box.pack(fill="x", pady=(0, s(8)))
            shown = self.safety_warnings[:4]
            extra = len(self.safety_warnings) - len(shown)
            body_txt = "\n".join(f"• {w}" for w in shown)
            if extra > 0:
                body_txt += f"\n• …and {extra} more warning(s) — check highlighted recipients below."
            tk.Label(
                warn_box,
                text="⚠ Pre-send safety check — double-check before continuing:",
                bg=theme["warn_bg"],
                fg=theme["warn"],
                font=(ui_font, 8, "bold"),
                anchor="w",
            ).pack(fill="x")
            tk.Label(
                warn_box,
                text=body_txt,
                bg=theme["warn_bg"],
                fg=theme["text"],
                font=(ui_font, 8),
                anchor="w",
                justify="left",
                wraplength=s(825),
            ).pack(fill="x", pady=(1, 0))

        # Split pane: left = recipient list, right = exact rendered email preview
        split = tk.Frame(box, bg=theme["surface"])
        split.pack(fill="both", expand=True, pady=(0, s(12)))
        split.columnconfigure(0, weight=2, uniform="cf")
        split.columnconfigure(1, weight=3, uniform="cf")
        split.rowconfigure(0, weight=1)

        left_wrap = tk.Frame(split, bg=theme["border"], padx=1, pady=1)
        left_wrap.grid(row=0, column=0, sticky="nsew", padx=(0, s(8)))
        tk.Label(left_wrap, text=f"  Recipients ({count})", bg=theme["surface_alt"], fg=theme["text_secondary"], font=(ui_font, 8, "bold"), anchor="w", pady=s(5)).pack(fill="x")
        tk.Frame(left_wrap, bg=theme["border"], height=1).pack(fill="x")
        lb_frame = tk.Frame(left_wrap, bg=theme["input_bg"])
        lb_frame.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            lb_frame,
            bg=theme["input_bg"],
            fg=theme["text"],
            selectbackground=theme["primary"],
            selectforeground="#FFFFFF",
            font=(ui_font, 9),
            relief="flat",
            bd=0,
            highlightthickness=0,
            activestyle="none",
            exportselection=False,
        )
        lb_sb = ttk.Scrollbar(lb_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=lb_sb.set)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(s(4), 0), pady=s(2))
        lb_sb.pack(side="right", fill="y")

        for i, (rec, _subj, _body) in enumerate(self.rendered_items, start=1):
            badge = " [FUP]" if rec.email.lower() in self.followup_emails else ""
            if self.item_templates and i - 1 < len(self.item_templates):
                tname = self.item_templates[i - 1]
                short_t = "Fdr" if "founder" in tname.lower() else tname.split(" ")[0][:8]
                badge = f" [{short_t}]{badge}"
            warn_mark = " ⚠" if (core.check_email_typo(rec.email) or core.find_unfilled_placeholders(_subj, _body)) else ""
            self.listbox.insert("end", f" {i:>2}. {rec.name} — {rec.company}{badge}{warn_mark}")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        right_wrap = tk.Frame(split, bg=theme["border"], padx=1, pady=1)
        right_wrap.grid(row=0, column=1, sticky="nsew")
        pv_hdr = tk.Frame(right_wrap, bg=theme["surface_alt"], padx=s(10), pady=s(5))
        pv_hdr.pack(fill="x")
        tk.Label(pv_hdr, text="Exact Email Preview (locked for send)", bg=theme["surface_alt"], fg=theme["text_secondary"], font=(ui_font, 8, "bold")).pack(side="left")
        if self.reroll_fn is not None:
            FlatButton(pv_hdr, "Re-roll wording", self._reroll_current, theme, variant="secondary", font_spec=(ui_font, 7, "bold"), padx=s(6), pady=1).pack(side="right")
        tk.Frame(right_wrap, bg=theme["border"], height=1).pack(fill="x")

        pv_meta = tk.Frame(right_wrap, bg=theme["surface_alt"], padx=s(10), pady=s(7))
        pv_meta.pack(fill="x")
        self.lbl_to = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["text"], font=(ui_font, 8), anchor="w", justify="left", wraplength=s(450))
        self.lbl_to.pack(fill="x")
        self.lbl_subj = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w", justify="left", wraplength=s(450))
        self.lbl_subj.pack(fill="x", pady=(2, 0))
        self.lbl_att_item = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["text_muted"], font=(ui_font, 7), anchor="w", justify="left", wraplength=s(450))
        if self.item_attachments is not None:
            self.lbl_att_item.pack(fill="x", pady=(2, 0))
        self.lbl_item_warn = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["warn"], font=(ui_font, 7, "bold"), anchor="w", justify="left", wraplength=s(450))
        tk.Frame(right_wrap, bg=theme["border"], height=1).pack(fill="x")

        pv_body_frame = tk.Frame(right_wrap, bg=theme["input_bg"])
        pv_body_frame.pack(fill="both", expand=True)
        self.body_preview = tk.Text(
            pv_body_frame,
            width=1,
            height=8,
            bg=theme["input_bg"],
            fg=theme["text"],
            font=(ui_font, 9),
            relief="flat",
            wrap="word",
            padx=s(12),
            pady=s(10),
            state="disabled",
            spacing1=2,
            spacing3=2,
        )
        pv_sb = ttk.Scrollbar(pv_body_frame, orient="vertical", command=self.body_preview.yview)
        self.body_preview.configure(yscrollcommand=pv_sb.set)
        self.body_preview.pack(side="left", fill="both", expand=True)
        pv_sb.pack(side="right", fill="y")

        # Step 1 footer buttons
        self.stage1_bar = tk.Frame(box, bg=theme["surface"])
        self.stage1_bar.pack(fill="x")
        FlatButton(self.stage1_bar, f"Continue → Send {count} Email(s)", self._arm_confirm, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(16), pady=s(6)).pack(side="right")
        FlatButton(self.stage1_bar, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(6)).pack(side="right", padx=(0, s(8)))

        # Step 2 explicit "Are you sure?" confirmation bar (hidden until Continue clicked)
        self.stage2_bar = tk.Frame(box, bg=theme["warn_bg"], padx=s(12), pady=s(9), highlightbackground=theme["warn_border"], highlightthickness=1)
        tk.Label(
            self.stage2_bar,
            text=f"Are you sure? This will permanently send {count} real email(s) and cannot be undone.",
            bg=theme["warn_bg"],
            fg=theme["warn"],
            font=(ui_font, 9, "bold"),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        FlatButton(self.stage2_bar, "Yes, I'm Sure — Send Now", self._confirm, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(6)).pack(side="right", padx=(s(8), 0))
        FlatButton(self.stage2_bar, "← Go Back", self._disarm_confirm, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(10), pady=s(6)).pack(side="right")

        if self.rendered_items:
            self.listbox.selection_set(0)
            self._show_item(0)

        self.bind("<Escape>", self._on_escape)
        center_dialog(self, parent)

    def _on_select(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if sel:
            self._show_item(int(sel[0]))

    def _show_item(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.rendered_items):
            return
        self._selected_idx = idx
        rec, subj, body = self.rendered_items[idx]
        fup = "   [FOLLOW-UP RESEND]" if rec.email.lower() in self.followup_emails else ""
        tpl_part = (
            f"   ·   Template: {self.item_templates[idx]}"
            if self.item_templates and idx < len(self.item_templates)
            else ""
        )
        title_part = f" ({rec.title})" if rec.title else ""
        self.lbl_to.configure(text=f"To: {rec.name}{title_part} <{rec.email}>{tpl_part}{fup}")
        self.lbl_subj.configure(text=f"Subject: {subj}")
        if self.item_attachments is not None and idx < len(self.item_attachments):
            self.lbl_att_item.configure(text=f"Attach: {self.item_attachments[idx]}")
        per_warns: list[str] = []
        tw = core.check_email_typo(rec.email)
        if tw:
            per_warns.append(tw)
        ph = core.find_unfilled_placeholders(subj, body)
        if ph:
            per_warns.append(f"Unfilled placeholder: {', '.join(ph[:3])}")
        if self.item_attachments is not None and idx < len(self.item_attachments) and self.item_attachments[idx].startswith("None") and core.mentions_attachment(subj, body):
            per_warns.append("Mentions attachment, but no PDF is attached")
        if per_warns:
            self.lbl_item_warn.configure(text="⚠ " + "  ·  ".join(per_warns))
            if not self.lbl_item_warn.winfo_manager():
                self.lbl_item_warn.pack(fill="x", pady=(2, 0))
        elif self.lbl_item_warn.winfo_manager():
            self.lbl_item_warn.pack_forget()
        self.body_preview.configure(state="normal")
        self.body_preview.delete("1.0", "end")
        self.body_preview.insert("1.0", body.rstrip("\n"))
        self.body_preview.configure(state="disabled")

    def _reroll_current(self) -> None:
        if self.reroll_fn is None or not self.rendered_items:
            return
        rec, _, _ = self.rendered_items[self._selected_idx]
        new_subj, new_body = self.reroll_fn(rec)
        self.rendered_items[self._selected_idx] = (rec, new_subj, new_body)
        self._show_item(self._selected_idx)

    def _arm_confirm(self) -> None:
        self._armed = True
        self.stage1_bar.pack_forget()
        self.stage2_bar.pack(fill="x")

    def _disarm_confirm(self) -> None:
        self._armed = False
        self.stage2_bar.pack_forget()
        self.stage1_bar.pack(fill="x")

    def _on_escape(self, _event=None) -> None:
        if self._armed:
            self._disarm_confirm()
        else:
            self.destroy()

    def _confirm(self) -> None:
        self.confirmed = True
        self.destroy()


class SentHistoryDialog(tk.Toplevel):
    """Simple viewer for append-only sent_log.csv records."""

    def __init__(self, parent: tk.Misc, ui_font: str, theme: dict, log_path: Path, scale: float = 1.0) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title("Sent History (sent_log.csv)")
        self.geometry(f"{s(840)}x{s(460)}")
        self.configure(bg=theme["bg"])
        self.transient(parent)
        apply_windows_titlebar_style(self, theme)

        top = tk.Frame(self, bg=theme["surface"], padx=s(20), pady=s(14))
        top.pack(fill="x")
        tk.Frame(self, bg=theme["border"], height=1).pack(fill="x")
        tk.Label(top, text="Sent History", bg=theme["surface"], fg=theme["text"], font=(ui_font, 13, "bold")).pack(side="left")
        tk.Label(top, text=str(log_path), bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8)).pack(side="left", padx=(s(12), 0))
        FlatButton(top, "Close", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(4)).pack(side="right")

        wrap = tk.Frame(self, bg=theme["bg"], padx=s(16), pady=s(14))
        wrap.pack(fill="both", expand=True)

        card = Card(wrap, theme, padx=0, pady=0)
        card.pack(fill="both", expand=True)

        cols = ("timestamp", "name", "email", "company", "status", "error")
        tree = ttk.Treeview(card.body, columns=cols, show="headings", style="Modern.Treeview")
        for col, title, width in (
            ("timestamp", "Timestamp", s(145)),
            ("name", "Name", s(105)),
            ("email", "Email", s(195)),
            ("company", "Company", s(125)),
            ("status", "Status", s(72)),
            ("error", "Details", s(150)),
        ):
            tree.heading(col, text=title, anchor="w")
            tree.column(col, width=width, anchor="w")

        tree.tag_configure("sent", foreground=theme["sent_row_fg"])
        tree.tag_configure("failed", foreground=theme["danger"])

        sb = ttk.Scrollbar(card.body, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        count = 0
        if log_path.is_file():
            with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            for row in reversed(rows):
                status = (row.get("status") or "").strip().lower()
                tag = status if status in ("sent", "failed") else ""
                tree.insert(
                    "",
                    "end",
                    values=(
                        row.get("timestamp", ""),
                        row.get("name", ""),
                        row.get("email", ""),
                        row.get("company", ""),
                        "✓ SENT" if status == "sent" else status.upper(),
                        row.get("error", ""),
                    ),
                    tags=(tag,) if tag else (),
                )
                count += 1

        if count == 0:
            tk.Label(wrap, text="No emails have been logged yet.", bg=theme["bg"], fg=theme["text_muted"], font=(ui_font, 9)).pack(pady=(s(8), 0))


class OutlookSetupGuideDialog(tk.Toplevel):
    """Plain-English 4-step walkthrough for registering a free Microsoft Entra App Client ID."""

    def __init__(self, parent: tk.Misc, ui_font: str, theme: dict, scale: float = 1.0) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title("Outlook / Microsoft 365 Setup Guide")
        self.configure(bg=theme["bg"])
        self.transient(parent)
        self.grab_set()
        self.geometry(f"{s(620)}x{s(470)}")
        self.minsize(s(500), s(380))
        apply_windows_titlebar_style(self, theme)

        wrap = tk.Frame(self, bg=theme["bg"], padx=s(20), pady=s(16))
        wrap.pack(fill="both", expand=True)

        tk.Label(
            wrap,
            text="How to Connect Outlook / Hotmail / Microsoft 365",
            bg=theme["bg"],
            fg=theme["text"],
            font=(ui_font, 13, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            wrap,
            text="Free one-time Microsoft Entra public-client App ID — no client secret required.",
            bg=theme["bg"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(2, s(10)))

        box = tk.Frame(wrap, bg=theme["border_strong"], padx=1, pady=1)
        box.pack(fill="both", expand=True, pady=(0, s(12)))
        txt = tk.Text(
            box,
            width=1,
            height=12,
            bg=theme["surface"],
            fg=theme["text"],
            font=(ui_font, 9),
            relief="flat",
            wrap="word",
            padx=s(14),
            pady=s(12),
            spacing1=1,
            spacing3=2,
        )
        sb = ttk.Scrollbar(box, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        txt.insert("1.0", core.OUTLOOK_SETUP_GUIDE_TEXT.strip())
        txt.configure(state="disabled")

        foot = tk.Frame(wrap, bg=theme["bg"])
        foot.pack(fill="x")
        entra_url = core.get_provider_spec("outlook").help_url
        FlatButton(
            foot,
            "Open Entra App Registrations ↗",
            lambda: webbrowser.open(entra_url),
            theme,
            variant="primary",
            font_spec=(ui_font, 9, "bold"),
            padx=s(12),
            pady=s(6),
        ).pack(side="left")
        FlatButton(
            foot,
            "Close",
            self.destroy,
            theme,
            variant="secondary",
            font_spec=(ui_font, 9),
            padx=s(14),
            pady=s(6),
        ).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())


def get_default_base_dir() -> Path:
    """Return writable workspace folder (next to OutReach.exe when frozen, else script dir).

    A macOS .app bundle is read-only once signed (and may run from a translocated
    or disk-image path), so the packaged Mac app keeps its files in ~/Documents/OutReach.
    """
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin":
            mac_dir = Path.home() / "Documents" / "OutReach"
            mac_dir.mkdir(parents=True, exist_ok=True)
            return mac_dir
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def seed_bundled_starter_files(base_dir: Path) -> None:
    """When launched as a frozen PyInstaller .exe, copy missing starter files beside the exe."""
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return
    bundle_dir = Path(meipass)
    for rel_name in (core.DEFAULT_TEMPLATE, "recruiters.example.csv", ".env.example"):
        src = bundle_dir / rel_name
        dst = base_dir / rel_name
        if src.is_file() and not dst.exists():
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass
    src_tpls = bundle_dir / TEMPLATES_DIR_NAME
    dst_tpls = base_dir / TEMPLATES_DIR_NAME
    if src_tpls.is_dir():
        try:
            dst_tpls.mkdir(parents=True, exist_ok=True)
            for src_file in src_tpls.glob("*.txt"):
                dst_file = dst_tpls / src_file.name
                if not dst_file.exists():
                    shutil.copy2(src_file, dst_file)
        except OSError:
            pass


class OutreachApp:
    def __init__(self, root: tk.Tk, base_dir: Path | None = None, *, skip_welcome: bool = False) -> None:
        self.root = root
        self.base_dir = (base_dir or get_default_base_dir()).resolve()
        if base_dir is None:
            seed_bundled_starter_files(self.base_dir)

        self.env_path = self.base_dir / core.DEFAULT_ENV
        self.outlook_token_path = self.base_dir / core.DEFAULT_OUTLOOK_TOKEN_FILE
        self.template_pdf_map_path = self.base_dir / core.DEFAULT_TEMPLATE_PDF_MAP
        self.template_pdf_map: dict[str, str] = self._load_template_pdf_map()
        self._attach_before_followup: bool | None = None
        self._auto_unchecked_followup_pdf: bool = False
        self.csv_path = self.base_dir / core.DEFAULT_CSV
        self.template_path = (self.base_dir / core.DEFAULT_TEMPLATE).resolve()
        self.log_path = self.base_dir / core.DEFAULT_LOG
        self.welcome_overlay: WelcomeOverlay | None = None
        self.outlook_cancel_event = threading.Event()
        self.is_signing_in_outlook = False

        # On a fresh GitHub clone, seed recruiters.csv from recruiters.example.csv if missing
        example_csv = self.base_dir / "recruiters.example.csv"
        if not self.csv_path.exists() and example_csv.is_file():
            try:
                shutil.copy2(example_csv, self.csv_path)
            except OSError:
                pass

        # Read theme preference early before building widgets
        initial_env = read_env_dict(self.env_path)
        pref_theme = initial_env.get("UI_THEME", "light").strip().lower()
        self.theme_name = "dark" if pref_theme == "dark" else "light"
        self.theme = THEMES[self.theme_name]
        self.user_field = initial_env.get("USER_FIELD", "stem").strip().lower() or "stem"
        self.onboarding_completed = initial_env.get("ONBOARDING_COMPLETED", "").strip().lower() == "true"

        # Compute DPI scale relative to standard 96 DPI (tk scaling = 4/3)
        try:
            tk_scaling = float(self.root.tk.call("tk", "scaling"))
        except Exception:
            tk_scaling = 96.0 / 72.0
        self.dpi_scale = max(1.0, tk_scaling / (96.0 / 72.0))

        self.ui_font, self.mono_font = pick_font_family(self.root)
        self.root.title(APP_NAME)
        self._app_icon_img = None
        for cand_root in (
            Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", None) else None,
            Path(__file__).resolve().parent,
            self.base_dir,
        ):
            if cand_root is None:
                continue
            png_ico = cand_root / "assets" / "outreach.png"
            if png_ico.is_file():
                try:
                    self._app_icon_img = tk.PhotoImage(file=str(png_ico))
                    self.root.iconphoto(True, self._app_icon_img)
                    break
                except Exception:
                    pass
            if sys.platform == "win32":
                ico = cand_root / "assets" / "outreach.ico"
                if ico.is_file():
                    try:
                        self.root.iconbitmap(default=str(ico))
                        break
                    except Exception:
                        pass

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        init_w = min(self._s(1220), max(self._s(980), int(sw * 0.88)))
        init_h = min(self._s(770), max(self._s(650), int(sh * 0.85)))
        self.initial_width = init_w
        self.initial_height = init_h
        self.root.geometry(f"{init_w}x{init_h}")
        self.root.minsize(min(self._s(960), init_w), min(self._s(640), init_h))

        try:
            self._icon = create_app_icon(self.root)
            self.root.iconphoto(True, self._icon)
        except Exception:
            pass

        # App data state
        self.env_data: dict[str, str] = {}
        self.csv_fieldnames: list[str] = list(DEFAULT_COLUMNS)
        self.csv_rows: list[dict[str, str]] = []
        self.csv_col_map: dict[str, str] = {c: c for c in self.csv_fieldnames}
        self.logged_sent_emails: set[str] = set()
        self.latest_sent_map: dict[str, str] = {}
        self.sent_today: int = 0
        self.template_dirty: bool = False
        self._loading_template: bool = False
        self._last_template_widget: tk.Widget | None = None
        self.template_choices: list[tuple[str, Path]] = []
        self._current_template_label: str = ""

        # Table sorting, selection & undo state
        self.sort_col: str | None = None
        self.sort_reverse: bool = False
        self.selected_send_indices: set[int] = set()
        self.preview_variant_seed: int = 0
        self.undo_stack: list[tuple[str, list[str], dict[str, str], list[dict[str, str]]]] = []
        self._prev_gmail_for_test: str = ""
        self._tooltips: list[ToolTip] = []

        # Background worker state
        self.event_queue: queue.Queue[tuple[str, dict]] = queue.Queue()
        self.worker_thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.is_busy = False
        self.is_sending_batch = False
        self._log_entries: list[tuple[str, str]] = []
        self._last_progress_text = "Idle — ready to test or send."
        self._last_progress_val = 0.0
        self._last_progress_max = 100.0
        self._last_status_text = "Ready — edits stay in sync with send_emails.py"

        # Persistent Tk Variables (survive light/dark theme rebuilds)
        self.var_search = tk.StringVar()
        self.var_status_filter = tk.StringVar(value="All")
        self.var_audience = tk.StringVar(value="all")  # "all" | "recruiters" | "founders"
        self.var_hide_sent = tk.BooleanVar(value=False)

        self.var_template_choice = tk.StringVar()
        self.var_subject = tk.StringVar()
        self.var_greeting = tk.StringVar(value=GREETING_OPTIONS[0])
        self.var_preview_choice = tk.StringVar()

        self.var_send_scope = tk.StringVar(value="all")  # "all" | "selected"
        self.var_auto_template = tk.BooleanVar(value=True)
        self.var_allow_followup_resend = tk.BooleanVar(value=False)
        self.var_batch_limit = tk.StringVar(value="")
        self.var_send_min_delay = tk.StringVar(value=str(int(core.DEFAULT_MIN_DELAY)))
        self.var_send_max_delay = tk.StringVar(value=str(int(core.DEFAULT_MAX_DELAY)))
        self.var_attach_resume = tk.BooleanVar(value=True)
        self.var_ignore_log = tk.BooleanVar(value=False)
        self.var_test_to = tk.StringVar(value="")
        self.var_alert_on_done = tk.BooleanVar(value=True)

        self.var_provider = tk.StringVar(value=core.DEFAULT_PROVIDER)
        self.var_gmail = tk.StringVar()
        self.var_app_password = tk.StringVar()
        self.var_show_password = tk.BooleanVar(value=False)
        self.var_smtp_host = tk.StringVar(value="127.0.0.1")
        self.var_smtp_port = tk.StringVar(value="1025")
        self.var_smtp_security = tk.StringVar(value="starttls")
        self.var_outlook_client_id = tk.StringVar()
        self.var_outlook_tenant = tk.StringVar(value=core.DEFAULT_OUTLOOK_TENANT)
        self.var_sender_name = tk.StringVar()
        self.var_sig_github = tk.StringVar()
        self.var_sig_linkedin = tk.StringVar()
        self.var_sig_portfolio = tk.StringVar()
        self.var_resume_path = tk.StringVar()
        self.var_default_role = tk.StringVar()
        self.var_daily_limit = tk.StringVar()
        self.var_min_delay = tk.StringVar()
        self.var_max_delay = tk.StringVar()
        self.var_followup_days = tk.StringVar(value=str(core.DEFAULT_FOLLOWUP_DAYS))
        self.var_csv_path = tk.StringVar(value=str(self.csv_path))
        self.var_template_path = tk.StringVar(value=str(self.template_path))

        # Dynamic UI refs
        self.nav_buttons: dict[str, tuple[tk.Frame, tk.Label, tk.Label]] = {}
        self.views: dict[str, tk.Frame] = {}
        self.filter_pills: dict[str, FlatButton] = {}
        self.audience_pills: dict[str, FlatButton] = {}
        self._provider_buttons: dict[str, FlatButton] = {}
        self._provider_creds: dict[str, tuple[str, str]] = {k: ("", "") for k in core.PROVIDER_KEYS}
        self._settings_tab_buttons: dict[str, FlatButton] = {}
        self._settings_tab: str = "general"
        self._toast_frame: tk.Frame | None = None
        self._toast_after_id: str | None = None
        self.active_view = "recruiters"
        self.preview_indices: list[int] = []
        self._rebuilding_ui = False

        self._configure_ttk_styles()
        self._build_layout()
        self._center_window()
        apply_windows_titlebar_style(self.root, self.theme)

        # Load workspace files
        self.load_settings()
        self.load_csv(silent_missing=True)
        self._refresh_template_selector()
        self.load_template_into_editor(silent_missing=True)
        self.refresh_all_indicators()
        self.show_view("recruiters")

        # Variable trace bindings (registered once)
        self.var_search.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))
        self.var_status_filter.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))
        self.var_audience.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))
        self.var_hide_sent.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))
        self.var_subject.trace_add("write", lambda *_: self._if_ready(self._on_template_modified))
        self.var_greeting.trace_add("write", lambda *_: self._if_ready(self.update_live_preview))
        self.var_sender_name.trace_add("write", lambda *_: self._if_ready(self.update_live_preview))
        self.var_sig_github.trace_add("write", lambda *_: self._if_ready(self.update_live_preview))
        self.var_sig_linkedin.trace_add("write", lambda *_: self._if_ready(self.update_live_preview))
        self.var_sig_portfolio.trace_add("write", lambda *_: self._if_ready(self.update_live_preview))
        self.var_send_scope.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_auto_template.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_allow_followup_resend.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_batch_limit.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_send_min_delay.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_send_max_delay.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_attach_resume.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_ignore_log.trace_add("write", lambda *_: self._if_ready(self.refresh_all_indicators))
        self.var_resume_path.trace_add("write", lambda *_: self._if_ready(self._update_settings_resume_hint))
        self.var_daily_limit.trace_add("write", lambda *_: self._if_ready(self._update_settings_limit_hint))
        self.var_followup_days.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))

        self._bind_keyboard_shortcuts()

        self._poll_after_id: str | None = None
        self._greeting_after_id: str | None = None
        self._destroyed = False

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Destroy>", self._on_root_destroy, add="+")
        self._poll_after_id = self.root.after(100, self._poll_queue)
        self._greeting_after_id = self.root.after(60_000, self._periodic_greeting_refresh)

        if not skip_welcome and not self.onboarding_completed:
            self.open_welcome_wizard(allow_dismiss=False)

    def _tip(self, widget: tk.Misc, text: str) -> ToolTip:
        target = widget.button if isinstance(widget, FlatButton) else widget
        tip = ToolTip(target, text, self.theme, self.ui_font)
        self._tooltips.append(tip)
        return tip

    def _bind_keyboard_shortcuts(self) -> None:
        self.root.bind_all("<Control-Key-1>", lambda _e: self._shortcut_view("recruiters"))
        self.root.bind_all("<Control-Key-2>", lambda _e: self._shortcut_view("template"))
        self.root.bind_all("<Control-Key-3>", lambda _e: self._shortcut_view("send"))
        self.root.bind_all("<Control-Key-4>", lambda _e: self._shortcut_view("settings"))
        self.root.bind_all("<Control-s>", self._shortcut_save)
        self.root.bind_all("<Control-S>", self._shortcut_save)
        self.root.bind_all("<Control-f>", self._shortcut_search)
        self.root.bind_all("<Control-F>", self._shortcut_search)
        self.root.bind_all("<Control-n>", self._shortcut_add)
        self.root.bind_all("<Control-N>", self._shortcut_add)
        self.root.bind_all("<Control-z>", self._shortcut_undo)
        self.root.bind_all("<Control-Z>", self._shortcut_undo)
        self.root.bind_all("<F5>", self._shortcut_reload)
        self.root.bind_all("<Control-slash>", self._shortcut_help)
        self.root.bind_all("<Escape>", self._shortcut_escape)

    def _is_modal_open(self) -> bool:
        if self.welcome_overlay is not None:
            return True
        try:
            return self.root.grab_current() is not None
        except tk.TclError:
            return False

    def open_welcome_wizard(
        self,
        *,
        allow_dismiss: bool = True,
        initial_step: int = 0,
        terms_accepted: bool | None = None,
        profile_saved: bool = False,
        override_data: dict[str, str] | None = None,
    ) -> None:
        if self.is_busy:
            return
        self.close_welcome_wizard()
        init_data = dict(self.env_data)
        cur_provider = core.normalize_provider(self.var_provider.get())
        init_data["EMAIL_PROVIDER"] = cur_provider
        # Snapshot per-provider creds (including live un-saved text for active provider)
        for pkey in core.PROVIDER_KEYS:
            addr_key, pw_key = core.get_provider_env_keys(pkey)
            if pkey == cur_provider:
                pe = self.var_gmail.get().strip()
                pp = self.var_app_password.get() if pw_key is not None else ""
            else:
                pe, pp = self._provider_creds.get(pkey, ("", ""))
            init_data[addr_key] = pe
            if pw_key is not None:
                init_data[pw_key] = pp
        init_data.pop("EMAIL_ADDRESS", None)
        init_data.pop("EMAIL_PASSWORD", None)
        init_data.setdefault("SMTP_HOST", self.var_smtp_host.get().strip())
        init_data.setdefault("SMTP_PORT", self.var_smtp_port.get().strip())
        init_data.setdefault("SMTP_SECURITY", self.var_smtp_security.get().strip())
        init_data.setdefault("OUTLOOK_CLIENT_ID", self.var_outlook_client_id.get().strip())
        init_data.setdefault("OUTLOOK_TENANT", self.var_outlook_tenant.get().strip() or core.DEFAULT_OUTLOOK_TENANT)
        init_data.setdefault("SENDER_NAME", self.var_sender_name.get().strip())
        init_data.setdefault("RESUME_PATH", self.var_resume_path.get().strip())
        init_data.setdefault("DEFAULT_ROLE", self.var_default_role.get().strip() or core.DEFAULT_ROLE_FALLBACK)
        init_data.setdefault("SIGNATURE_LINKEDIN", self.var_sig_linkedin.get().strip())
        init_data.setdefault("SIGNATURE_GITHUB", self.var_sig_github.get().strip())
        init_data.setdefault("SIGNATURE_PORTFOLIO", self.var_sig_portfolio.get().strip())
        init_data["USER_FIELD"] = self.user_field
        if override_data:
            init_data.update(override_data)

        self.welcome_overlay = WelcomeOverlay(
            self.root,
            theme=self.theme,
            ui_font=self.ui_font,
            mono_font=self.mono_font,
            scale=self.dpi_scale,
            button_cls=FlatButton,
            card_cls=Card,
            normalize_url_fn=normalize_http_url,
            initial_data=init_data,
            base_dir=self.base_dir,
            allow_dismiss=allow_dismiss,
            initial_step=initial_step,
            terms_accepted=self.onboarding_completed if terms_accepted is None else terms_accepted,
            profile_saved=profile_saved,
            on_complete=self._finish_welcome_wizard,
            on_dismiss=self.close_welcome_wizard if allow_dismiss else None,
            on_toggle_theme=self.toggle_theme,
            on_show_outlook_guide=self.show_outlook_setup_guide,
        )
        self.welcome_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.welcome_overlay.lift()

    def close_welcome_wizard(self) -> None:
        if self.welcome_overlay is not None:
            try:
                self.welcome_overlay.destroy()
            except tk.TclError:
                pass
            self.welcome_overlay = None

    def _finish_welcome_wizard(self, wiz_data: dict[str, str], *, apply_profile: bool = True) -> None:
        existing = read_env_dict(self.env_path)
        merged = dict(existing)
        merged.setdefault("DAILY_LIMIT", self.var_daily_limit.get().strip() or str(core.DEFAULT_DAILY_LIMIT))
        merged.setdefault("MIN_DELAY_SECONDS", self.var_min_delay.get().strip() or str(int(core.DEFAULT_MIN_DELAY)))
        merged.setdefault("MAX_DELAY_SECONDS", self.var_max_delay.get().strip() or str(int(core.DEFAULT_MAX_DELAY)))
        merged.setdefault("FOLLOWUP_DAYS", self.var_followup_days.get().strip() or str(core.DEFAULT_FOLLOWUP_DAYS))
        merged["UI_THEME"] = self.theme_name
        merged["USER_FIELD"] = wiz_data.get("USER_FIELD", "stem")
        merged["ONBOARDING_COMPLETED"] = "true"

        if apply_profile:
            old_provider = core.normalize_provider(existing.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))
            new_provider = core.normalize_provider(wiz_data.get("EMAIL_PROVIDER", old_provider))
            merged["EMAIL_PROVIDER"] = new_provider
            merged.pop("EMAIL_ADDRESS", None)
            merged.pop("EMAIL_PASSWORD", None)

            # Save each provider into its own isolated keys, never leaking across providers
            for pkey in core.PROVIDER_KEYS:
                addr_key, pw_key = core.get_provider_env_keys(pkey)
                prev_email, prev_pw = core.extract_provider_credentials(existing, pkey, active_provider=old_provider)
                if addr_key in wiz_data or (pw_key is not None and pw_key in wiz_data):
                    w_email = (wiz_data.get(addr_key, "") or "").strip()
                    w_pw = (wiz_data.get(pw_key, "") or "") if pw_key is not None else ""
                elif pkey == new_provider and ("EMAIL_ADDRESS" in wiz_data or "EMAIL_PASSWORD" in wiz_data):
                    w_email = (wiz_data.get("EMAIL_ADDRESS", "") or "").strip()
                    w_pw = (wiz_data.get("EMAIL_PASSWORD", "") or "") if pw_key is not None else ""
                else:
                    w_email, w_pw = prev_email, prev_pw

                # Preserve existing secret if wizard password box for THAT same provider was left blank
                if pw_key is not None and not w_pw and prev_pw:
                    w_pw = prev_pw

                if pkey == new_provider or w_email or w_pw:
                    merged[addr_key] = w_email
                    if pw_key is not None:
                        merged[pw_key] = core.normalize_password(pkey, w_pw)
                else:
                    merged.pop(addr_key, None)
                    if pw_key is not None:
                        merged.pop(pw_key, None)

            if new_provider == "proton_bridge":
                b_spec = core.get_provider_spec("proton_bridge")
                merged["SMTP_HOST"] = (wiz_data.get("SMTP_HOST") or existing.get("SMTP_HOST") or b_spec.default_host).strip()
                merged["SMTP_PORT"] = (wiz_data.get("SMTP_PORT") or existing.get("SMTP_PORT") or str(b_spec.default_port)).strip()
                merged["SMTP_SECURITY"] = (wiz_data.get("SMTP_SECURITY") or existing.get("SMTP_SECURITY") or b_spec.default_security).strip().lower()

            wiz_cid = (wiz_data.get("OUTLOOK_CLIENT_ID") or "").strip()
            if wiz_cid or new_provider == "outlook":
                if wiz_cid:
                    merged["OUTLOOK_CLIENT_ID"] = wiz_cid
                elif existing.get("OUTLOOK_CLIENT_ID"):
                    merged["OUTLOOK_CLIENT_ID"] = existing["OUTLOOK_CLIENT_ID"]
                else:
                    merged["OUTLOOK_CLIENT_ID"] = ""
            if wiz_data.get("OUTLOOK_TENANT"):
                merged["OUTLOOK_TENANT"] = wiz_data["OUTLOOK_TENANT"].strip()

            for key in (
                "SENDER_NAME",
                "RESUME_PATH",
                "DEFAULT_ROLE",
                "SIGNATURE_LINKEDIN",
                "SIGNATURE_GITHUB",
                "SIGNATURE_PORTFOLIO",
            ):
                merged[key] = wiz_data.get(key, "")

        try:
            write_env_file(self.env_path, merged)
            sync_env_to_environ(read_env_dict(self.env_path))
        except OSError as exc:
            messagebox.showwarning("Could Not Save .env", f"Setup finished, but saving .env failed:\n{exc}", parent=self.root)

        self.onboarding_completed = True
        self.user_field = merged["USER_FIELD"]
        self.load_settings()
        self.close_welcome_wizard()
        self.refresh_all_indicators()
        self.update_live_preview()
        self.show_view("recruiters")
        msg = f"Welcome to {APP_NAME}! Profile saved to Settings." if apply_profile else f"Welcome to {APP_NAME}! Configure Settings anytime."
        self._set_status(msg, self.theme["success"])

    def _shortcut_view(self, key: str) -> str | None:
        if self._is_modal_open():
            return None
        self.show_view(key)
        return "break"

    def _shortcut_save(self, _event=None) -> str | None:
        if self._is_modal_open() or self.is_busy:
            return None
        if self.active_view == "template":
            self.save_template()
            return "break"
        if self.active_view == "settings":
            self.save_settings()
            return "break"
        return None

    def _shortcut_search(self, _event=None) -> str | None:
        if self._is_modal_open():
            return None
        self.show_view("recruiters")
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def _shortcut_add(self, _event=None) -> str | None:
        if self._is_modal_open() or self.is_busy:
            return None
        self.show_view("recruiters")
        self.add_recruiter()
        return "break"

    def _shortcut_undo(self, _event=None) -> str | None:
        if self._is_modal_open() or self.is_busy:
            return None
        focus = self.root.focus_get()
        # Let native text undo run inside Text/Entry inputs
        if isinstance(focus, (tk.Text, tk.Entry, ttk.Entry, ttk.Combobox)):
            return None
        if self.undo_stack:
            self.undo_last_csv_action()
            return "break"
        return None

    def _shortcut_reload(self, _event=None) -> str | None:
        if self._is_modal_open() or self.is_busy:
            return None
        self._reload_csv_action()
        return "break"

    def _shortcut_help(self, _event=None) -> str | None:
        if self._is_modal_open():
            return None
        ShortcutsDialog(self.root, self.ui_font, self.mono_font, self.theme, self.dpi_scale)
        return "break"

    def _shortcut_escape(self, _event=None) -> str | None:
        if self._is_modal_open():
            return None
        if self.active_view == "recruiters" and hasattr(self, "rec_tree") and self.rec_tree.selection():
            self.clear_table_selection()
            return "break"
        return None

    def _if_ready(self, fn) -> None:
        if not self._rebuilding_ui and not getattr(self, "_destroyed", False):
            fn()

    def _s(self, px: int) -> int:
        return max(1, int(round(px * self.dpi_scale)))

    def _cancel_timers(self) -> None:
        for attr in ("_poll_after_id", "_greeting_after_id", "_toast_after_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _hide_toast(self) -> None:
        if self._toast_after_id is not None:
            try:
                self.root.after_cancel(self._toast_after_id)
            except tk.TclError:
                pass
            self._toast_after_id = None
        if self._toast_frame is not None:
            try:
                self._toast_frame.destroy()
            except tk.TclError:
                pass
            self._toast_frame = None

    def _show_toast(self, title: str, *, subtitle: str = "", kind: str = "success", duration_ms: int = 2600) -> None:
        """Show a sleek non-blocking floating notification popup inside the window."""
        if getattr(self, "_destroyed", False):
            return
        self._hide_toast()
        t = self.theme
        if kind == "warn":
            bg, fg, border = t["warn_bg"], t["warn"], t["warn"]
        elif kind == "danger":
            bg, fg, border = t["danger_bg"], t["danger"], t["danger"]
        else:
            bg, fg, border = t["success_bg"], t["success"], t["success"]

        toast = tk.Frame(
            self.root,
            bg=bg,
            padx=self._s(14),
            pady=self._s(9),
            highlightbackground=border,
            highlightthickness=1,
            cursor="hand2",
        )
        text_col = tk.Frame(toast, bg=bg, cursor="hand2")
        text_col.pack(side="left")
        lbl_title = tk.Label(
            text_col,
            text=title,
            bg=bg,
            fg=fg,
            font=(self.ui_font, 9, "bold"),
            anchor="w",
            cursor="hand2",
        )
        lbl_title.pack(anchor="w")
        widgets: list[tk.Widget] = [toast, text_col, lbl_title]
        if subtitle:
            lbl_sub = tk.Label(
                text_col,
                text=subtitle,
                bg=bg,
                fg=t["text_secondary"],
                font=(self.ui_font, 8),
                anchor="w",
                cursor="hand2",
            )
            lbl_sub.pack(anchor="w")
            widgets.append(lbl_sub)

        btn_x = tk.Label(
            toast,
            text="✕",
            bg=bg,
            fg=fg,
            font=(self.ui_font, 8, "bold"),
            padx=self._s(4),
            cursor="hand2",
        )
        btn_x.pack(side="left", padx=(self._s(12), 0), anchor="n")
        widgets.append(btn_x)

        for w in widgets:
            w.bind("<Button-1>", lambda _e: self._hide_toast())

        toast.place(relx=1.0, rely=1.0, x=-self._s(22), y=-self._s(40), anchor="se")
        toast.lift()
        self._toast_frame = toast
        self._toast_after_id = self.root.after(max(400, int(duration_ms)), self._hide_toast)

    def _on_root_destroy(self, event: tk.Event) -> None:
        if event.widget is self.root:
            self.outlook_cancel_event.set()
            self._destroyed = True
            self._cancel_timers()

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w, h = self.initial_width, self.initial_height
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = max(20, (sw - w) // 2)
        y = max(20, (sh - h) // 2 - self._s(16))
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def toggle_theme(self) -> None:
        if self.is_busy:
            return
        self.set_theme("light" if self.theme_name == "dark" else "dark", persist=True)

    def set_theme(self, name: str, *, persist: bool = False) -> None:
        target = "dark" if name == "dark" else "light"
        if target == self.theme_name:
            return

        # Snapshot unsaved body editor text & dirty flag + progress + selection
        saved_body = self.body_text.get("1.0", "end-1c")
        saved_dirty = self.template_dirty
        saved_view = self.active_view
        saved_tree_sel = list(self.rec_tree.selection())
        saved_login_msg = self.login_status_lbl.cget("text")
        saved_wizard = self.welcome_overlay.snapshot_state() if self.welcome_overlay is not None else None
        self.welcome_overlay = None
        self._hide_toast()

        self.theme_name = target
        self.theme = THEMES[target]
        self.env_data["UI_THEME"] = target

        if persist and self.env_path.is_file():
            try:
                existing = read_env_dict(self.env_path)
                existing["UI_THEME"] = target
                write_env_file(self.env_path, existing)
                os.environ["UI_THEME"] = target
            except OSError:
                pass

        self._rebuilding_ui = True
        try:
            for child in list(self.root.winfo_children()):
                child.destroy()
            self.nav_buttons.clear()
            self.views.clear()
            self.filter_pills.clear()
            self.audience_pills.clear()
            self._provider_buttons.clear()
            self._settings_tab_buttons.clear()
            self._tooltips.clear()

            self._configure_ttk_styles()
            self._build_layout()
            apply_windows_titlebar_style(self.root, self.theme)

            # Restore body text + dirty state
            self._loading_template = True
            self.body_text.delete("1.0", "end")
            self.body_text.insert("1.0", saved_body)
            self._loading_template = False
            self.template_dirty = saved_dirty
            self.tpl_dirty_lbl.configure(text="● Unsaved changes" if saved_dirty else "")

            # Restore password visibility & active provider UI state
            showing = self.var_show_password.get()
            self.pw_entry.configure(show="" if showing else "•")
            self.btn_toggle_pw.set_text("Hide" if showing else "Show")
            self._sync_provider_ui()

            # Restore activity log entries & progress
            self.log_text.configure(state="normal")
            for line, tag in self._log_entries:
                self.log_text.insert("end", line, (tag,) if tag else ())
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
            self.progress_bar.configure(maximum=self._last_progress_max, value=self._last_progress_val)
            self.progress_lbl.configure(text=self._last_progress_text)
            if saved_login_msg:
                self.login_status_lbl.configure(text=saved_login_msg)
            self.status_msg_lbl.configure(text=self._last_status_text)

            self._refresh_template_selector()
            self._update_settings_resume_hint()
            self._update_settings_limit_hint()
            self.refresh_all_indicators()
            self._update_unsaved_banner()
            self._refresh_undo_button()

            for iid in saved_tree_sel:
                if self.rec_tree.exists(iid):
                    self.rec_tree.selection_add(iid)
            self._update_selection_bar()
            self.show_view(saved_view)
            if saved_wizard is not None:
                self.open_welcome_wizard(
                    allow_dismiss=bool(saved_wizard["allow_dismiss"]),
                    initial_step=int(saved_wizard["step"]),
                    terms_accepted=bool(saved_wizard["terms"]),
                    profile_saved=bool(saved_wizard["profile_saved"]),
                    override_data=saved_wizard["data"],
                )
        finally:
            self._rebuilding_ui = False

    def _configure_ttk_styles(self) -> None:
        t = self.theme
        self.root.configure(bg=t["bg"])
        # Style dropdown popdown listbox for ttk.Combobox (matches dark/light mode!)
        self.root.option_add("*TCombobox*Listbox.background", t["input_bg"])
        self.root.option_add("*TCombobox*Listbox.foreground", t["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", t["primary"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure(
            "TEntry",
            fieldbackground=t["input_bg"],
            foreground=t["text"],
            bordercolor=t["border_strong"],
            lightcolor=t["input_bg"],
            darkcolor=t["input_bg"],
            insertcolor=t["text"],
            padding=(8, 4),
        )
        style.map(
            "TEntry",
            fieldbackground=[("readonly", t["surface_alt"])],
            bordercolor=[("focus", t["primary"]), ("!focus", t["border_strong"])],
        )

        style.configure(
            "TCombobox",
            fieldbackground=t["input_bg"],
            background=t["surface_alt"],
            foreground=t["text"],
            bordercolor=t["border_strong"],
            lightcolor=t["input_bg"],
            darkcolor=t["input_bg"],
            arrowcolor=t["text_secondary"],
            padding=(7, 4),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", t["input_bg"])],
            foreground=[("readonly", t["text"])],
            bordercolor=[("focus", t["primary"]), ("!focus", t["border_strong"])],
        )

        style.configure(
            "Modern.Treeview",
            background=t["surface"],
            foreground=t["text"],
            fieldbackground=t["surface"],
            borderwidth=0,
            relief="flat",
            rowheight=self._s(34),
            font=(self.ui_font, 9),
        )
        style.map(
            "Modern.Treeview",
            background=[("selected", t["row_select"])],
            foreground=[("selected", t["text"])],
        )
        style.configure(
            "Modern.Treeview.Heading",
            background=t["surface_alt"],
            foreground=t["text_secondary"],
            borderwidth=1,
            relief="flat",
            bordercolor=t["border"],
            font=(self.ui_font, 8, "bold"),
            padding=(8, 7),
        )
        style.map(
            "Modern.Treeview.Heading",
            background=[("active", t["nav_hover"])],
        )
        style.layout("Modern.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

        # Clean arrowless scrollbars
        style.layout(
            "Vertical.TScrollbar",
            [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=t["scroll_thumb"],
            troughcolor=t["surface_alt"],
            borderwidth=0,
            arrowsize=0,
            width=10,
        )
        style.map("Vertical.TScrollbar", background=[("active", t["scroll_thumb_active"])])

        style.layout(
            "Horizontal.TScrollbar",
            [("Horizontal.Scrollbar.trough", {"sticky": "we", "children": [("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})],
        )
        style.configure(
            "Horizontal.TScrollbar",
            background=t["scroll_thumb"],
            troughcolor=t["surface_alt"],
            borderwidth=0,
            arrowsize=0,
            width=10,
        )
        style.map("Horizontal.TScrollbar", background=[("active", t["scroll_thumb_active"])])

        style.configure(
            "Modern.Horizontal.TProgressbar",
            troughcolor=t["border"],
            background=t["primary"],
            borderwidth=0,
            thickness=8,
        )

        style.configure(
            "Modern.TCheckbutton",
            background=t["surface"],
            foreground=t["text"],
            indicatorcolor=t["input_bg"],
            indicatorrelief="flat",
            font=(self.ui_font, 9),
        )
        style.map(
            "Modern.TCheckbutton",
            background=[("active", t["surface"])],
            indicatorcolor=[("selected", t["primary"]), ("!selected", t["input_bg"])],
        )

        style.configure(
            "Modern.TRadiobutton",
            background=t["surface"],
            foreground=t["text"],
            indicatorcolor=t["input_bg"],
            font=(self.ui_font, 9),
        )
        style.map(
            "Modern.TRadiobutton",
            background=[("active", t["surface"])],
            indicatorcolor=[("selected", t["primary"]), ("!selected", t["input_bg"])],
        )

    def _build_layout(self) -> None:
        t = self.theme

        # Top Header Bar
        header = tk.Frame(self.root, bg=t["surface"], height=self._s(62), padx=self._s(20))
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Frame(self.root, bg=t["border"], height=1).pack(fill="x")

        brand = tk.Frame(header, bg=t["surface"])
        brand.pack(side="left", pady=self._s(7))

        self._header_logo_img = load_brand_logo(is_dark=bool(t["is_dark"]), scale=self.dpi_scale, base_dir=self.base_dir)
        if self._header_logo_img is not None:
            tk.Label(brand, image=self._header_logo_img, bg=t["surface"], bd=0).pack(anchor="w")
            tk.Label(brand, text="Local email desktop sender", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7), anchor="w").pack(anchor="w", padx=(2, 0))
        else:
            tk.Label(
                brand,
                text="O",
                bg=t["primary"],
                fg="#FFFFFF",
                font=(self.ui_font, 11, "bold"),
                width=2,
                padx=3,
                pady=2,
            ).pack(side="left", padx=(0, self._s(10)))
            title_col = tk.Frame(brand, bg=t["surface"])
            title_col.pack(side="left")
            tk.Label(title_col, text=APP_NAME, bg=t["surface"], fg=t["text"], font=(self.ui_font, 12, "bold"), anchor="w").pack(anchor="w")
            tk.Label(title_col, text="Local email desktop sender", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w").pack(anchor="w")

        # Right side: theme toggle + status pills
        right_hdr = tk.Frame(header, bg=t["surface"])
        right_hdr.pack(side="right", pady=self._s(14))

        toggle_label = "☀ Light" if t["is_dark"] else "☾ Dark"
        self.btn_theme = FlatButton(
            right_hdr,
            toggle_label,
            self.toggle_theme,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8, "bold"),
            padx=self._s(10),
            pady=self._s(3),
        )
        self.btn_theme.pack(side="right", padx=(self._s(10), 0))
        self._tip(self.btn_theme, "Switch between Light and Dark theme (saved in .env)")

        self.pill_today = self._make_pill(
            right_hdr, "Today: 0 / 30", t["neutral_bg"], t["text_secondary"],
            command=lambda: SentHistoryDialog(self.root, self.ui_font, self.theme, self.log_path, scale=self.dpi_scale),
        )
        self.pill_today.pack(side="right")
        self._tip(self.pill_today, "Click to open Sent History log")

        self.pill_followup = self._make_pill(
            right_hdr, "Follow-up: 0", t["followup_bg"], t["followup"],
            command=lambda: self._jump_to_filter("Follow-up"),
        )
        self.pill_followup.pack(side="right", padx=(0, self._s(6)))
        self._tip(self.pill_followup, "Click to show contacts due for a follow-up")

        self.pill_pending = self._make_pill(
            right_hdr, "Ready: 0", t["primary_soft"], t["primary"],
            command=lambda: self._jump_to_filter("Ready"),
        )
        self.pill_pending.pack(side="right", padx=(0, self._s(6)))
        self._tip(self.pill_pending, "Click to filter to Ready recruiters")

        self.pill_resume = self._make_pill(
            right_hdr, "PDF missing", t["warn_bg"], t["warn"],
            command=self._on_click_resume_pill,
        )
        self.pill_resume.pack(side="right", padx=(0, self._s(6)))
        self._tip(self.pill_resume, "Click to open attached PDF (or configure in Settings)")

        self.pill_gmail = self._make_pill(
            right_hdr, "Gmail: Setup needed", t["warn_bg"], t["warn"],
            command=lambda: self.show_view("settings"),
        )
        self.pill_gmail.pack(side="right", padx=(0, self._s(6)))
        self._tip(self.pill_gmail, "Click to configure email provider & login (Gmail, Outlook, or Proton Mail)")

        # Main Body (Sidebar + Content Area)
        body = tk.Frame(self.root, bg=t["bg"])
        body.pack(fill="both", expand=True)

        sidebar = tk.Frame(body, bg=t["surface"], width=self._s(192))
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(body, bg=t["border"], width=1).pack(side="left", fill="y")

        nav_inner = tk.Frame(sidebar, bg=t["surface"], padx=self._s(12), pady=self._s(16))
        nav_inner.pack(fill="both", expand=True)

        tk.Label(nav_inner, text="WORKSPACE", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold"), anchor="w", padx=self._s(10)).pack(fill="x", pady=(0, self._s(8)))

        nav_items = [
            ("recruiters", "Recruiters", "CSV, replies & notes"),
            ("template", "Templates", "Edit & live preview"),
            ("send", "Send", "Test & live batch"),
            ("settings", "Settings", "Email, PDF & limits"),
        ]
        for key, label, subtitle in nav_items:
            row = tk.Frame(nav_inner, bg=t["surface"], padx=self._s(10), pady=self._s(8), cursor="hand2")
            row.pack(fill="x", pady=2)
            lbl = tk.Label(row, text=label, bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w", cursor="hand2")
            lbl.pack(fill="x")
            sub = tk.Label(row, text=subtitle, bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", cursor="hand2")
            sub.pack(fill="x")

            for w in (row, lbl, sub):
                w.bind("<Button-1>", lambda _e, k=key: self.show_view(k))
                w.bind("<Enter>", lambda _e, k=key: self._hover_nav(k, True))
                w.bind("<Leave>", lambda _e, k=key: self._hover_nav(k, False))
            self.nav_buttons[key] = (row, lbl, sub)

        footer = tk.Frame(nav_inner, bg=t["surface_alt"], padx=self._s(10), pady=self._s(10), highlightbackground=t["border"], highlightthickness=1)
        footer.pack(side="bottom", fill="x")
        tk.Label(footer, text="100% Local App", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x")
        tk.Label(footer, text="Credentials stay in your\nlocal .env file only.", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left").pack(fill="x", pady=(2, self._s(6)))
        btn_guide = FlatButton(
            footer,
            "Welcome Guide",
            lambda: self.open_welcome_wizard(allow_dismiss=True, initial_step=0),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 7, "bold"),
            padx=self._s(6),
            pady=2,
        )
        btn_guide.pack(fill="x", pady=(0, self._s(4)))
        self._tip(btn_guide, "Re-open the OutReach intro, field email tips, quick setup & tutorial")
        btn_keys = FlatButton(
            footer,
            "? Shortcuts  (Ctrl+/)",
            lambda: ShortcutsDialog(self.root, self.ui_font, self.mono_font, self.theme, self.dpi_scale),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 7, "bold"),
            padx=self._s(6),
            pady=2,
        )
        btn_keys.pack(fill="x")

        self.content = tk.Frame(body, bg=t["bg"], padx=self._s(20), pady=self._s(16))
        self.content.pack(side="left", fill="both", expand=True)

        self._build_recruiters_view()
        self._build_template_view()
        self._build_send_view()
        self._build_settings_view()

        # Subtle bottom status bar with clickable Undo button
        tk.Frame(self.root, bg=t["border"], height=1).pack(fill="x")
        statusbar = tk.Frame(self.root, bg=t["surface"], height=self._s(30), padx=self._s(16))
        statusbar.pack(fill="x")
        statusbar.pack_propagate(False)
        self.status_msg_lbl = tk.Label(statusbar, text=self._last_status_text, bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w")
        self.status_msg_lbl.pack(side="left", fill="y")
        self.btn_undo = FlatButton(
            statusbar,
            "Undo ↩",
            self.undo_last_csv_action,
            t,
            variant="chip",
            font_spec=(self.ui_font, 7, "bold"),
            padx=self._s(7),
            pady=1,
        )
        self._tip(self.btn_undo, "Undo last recruiter list change (Ctrl+Z)")
        self.greeting_hint_lbl = tk.Label(statusbar, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="e")
        self.greeting_hint_lbl.pack(side="right", fill="y")

    def _make_pill(self, parent: tk.Misc, text: str, bg: str, fg: str, *, command=None) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=(self.ui_font, 8, "bold"),
            padx=self._s(8),
            pady=self._s(3),
            cursor="hand2" if command else "",
        )
        if command is not None:
            lbl.bind("<Button-1>", lambda _e: command())
            lbl.bind("<Enter>", lambda _e, w=lbl: w.configure(font=(self.ui_font, 8, "bold underline")))
            lbl.bind("<Leave>", lambda _e, w=lbl: w.configure(font=(self.ui_font, 8, "bold")))
        return lbl

    def _jump_to_filter(self, bucket: str) -> None:
        self.var_status_filter.set(bucket)
        self.var_audience.set("all")
        self.show_view("recruiters")

    def _on_click_resume_pill(self) -> None:
        raw = self.var_resume_path.get().strip()
        if raw and core.resolve_path(raw, self.base_dir).is_file():
            self.open_resume_pdf()
        else:
            self.show_view("settings")

    def _set_status(self, text: str, color: str | None = None) -> None:
        self._last_status_text = text
        self.status_msg_lbl.configure(text=text, fg=color or self.theme["text_muted"])

    def _hover_nav(self, key: str, entering: bool) -> None:
        if key == self.active_view:
            return
        t = self.theme
        row, lbl, sub = self.nav_buttons[key]
        bg = t["nav_hover"] if entering else t["surface"]
        row.configure(bg=bg)
        lbl.configure(bg=bg)
        sub.configure(bg=bg)

    def show_view(self, key: str) -> None:
        self.active_view = key
        t = self.theme
        for k, (row, lbl, sub) in self.nav_buttons.items():
            if k == key:
                row.configure(bg=t["primary_soft"])
                lbl.configure(bg=t["primary_soft"], fg=t["primary"])
                sub.configure(bg=t["primary_soft"], fg=t["primary"])
            else:
                row.configure(bg=t["surface"])
                lbl.configure(bg=t["surface"], fg=t["text"])
                sub.configure(bg=t["surface"], fg=t["text_muted"])

        for k, frame in self.views.items():
            if k == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        if key == "template":
            self._populate_preview_selector()
            self.update_live_preview()
        elif key == "send":
            self.refresh_send_summary()

    # =========================================================================
    # VIEW 1: RECRUITERS
    # =========================================================================
    def _build_recruiters_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["recruiters"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))

        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Recruiters", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(
            left,
            text="Sent contacts appear greyed out. Double-click to edit, click LinkedIn to open, or click headers to sort.",
            bg=t["bg"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
        ).pack(anchor="w")

        right = tk.Frame(top, bg=t["bg"])
        right.pack(side="right", pady=self._s(4))
        self.btn_add_rec = FlatButton(right, "+ Add Recruiter", self.add_recruiter, t, variant="primary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(6))
        self.btn_add_rec.pack(side="right")
        self.btn_import_rec = FlatButton(right, "Import / Paste", self.open_bulk_import, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6))
        self.btn_import_rec.pack(side="right", padx=(0, self._s(6)))
        FlatButton(right, "Open CSV…", self.switch_csv_file, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6)).pack(side="right", padx=(0, self._s(6)))
        FlatButton(right, "Reload", self._reload_csv_action, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6)).pack(side="right", padx=(0, self._s(6)))

        card = Card(view, t, padx=0, pady=0)
        card.pack(fill="both", expand=True)

        toolbar = tk.Frame(card.body, bg=t["surface"], padx=self._s(12), pady=self._s(8))
        toolbar.pack(fill="x")

        tk.Label(toolbar, text="Search:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8)).pack(side="left", padx=(0, self._s(5)))
        self.search_entry = ttk.Entry(toolbar, textvariable=self.var_search, width=26, font=(self.ui_font, 9))
        self.search_entry.pack(side="left", ipady=1)
        self._tip(self.search_entry, "Search name, email, company, title, role, or notes (Ctrl+F)")

        chk_hide = ttk.Checkbutton(toolbar, text="Hide sent", variable=self.var_hide_sent, style="Modern.TCheckbutton")
        chk_hide.pack(side="left", padx=(self._s(12), 0))
        self._tip(chk_hide, "Hide greyed-out ✓ Sent rows (keeps Follow-up & Replied visible)")

        self.btn_del_rec = FlatButton(toolbar, "Delete", self.delete_selected_recruiters, t, variant="danger", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_del_rec.pack(side="right")
        self._tip(self.btn_del_rec, "Delete selected row(s) — supports Ctrl+Z Undo (Del)")
        self.btn_reset_rec = FlatButton(toolbar, "Reset", self.reset_selected_status, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_reset_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_reset_rec, "Clear CSV status & sent date on selected row(s)")
        self.btn_skip_rec = FlatButton(toolbar, "Skip", self.toggle_skip_selected, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_skip_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_skip_rec, "Hold back / un-skip selected row(s) during sends")
        self.btn_replied_rec = FlatButton(toolbar, "★ Replied", self.toggle_replied_selected, t, variant="replied", font_spec=(self.ui_font, 8, "bold"), padx=self._s(8), pady=self._s(3))
        self.btn_replied_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_replied_rec, "Toggle Replied status (always skipped during sends)")
        self.btn_edit_rec = FlatButton(toolbar, "Edit", self.edit_selected_recruiter, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_edit_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_edit_rec, "Edit selected recruiter (or double-click row)")

        # Live-count filter pills + audience segmented toggle
        pill_bar = tk.Frame(card.body, bg=t["surface_alt"], padx=self._s(12), pady=self._s(6))
        pill_bar.pack(fill="x")
        tk.Frame(card.body, bg=t["border"], height=1).pack(fill="x")

        self.filter_pill_left = tk.Frame(pill_bar, bg=t["surface_alt"])
        self.filter_pill_left.pack(side="left")
        for key, label in PRIMARY_FILTER_PILLS + OPTIONAL_FILTER_PILLS:
            btn = FlatButton(
                self.filter_pill_left,
                f"{label} (0)",
                lambda k=key: self.var_status_filter.set(k),
                t,
                variant="chip" if key == self.var_status_filter.get() else "secondary",
                font_spec=(self.ui_font, 7, "bold"),
                padx=self._s(6),
                pady=2,
            )
            self.filter_pills[key] = btn
            if any(key == pk for pk, _ in PRIMARY_FILTER_PILLS):
                btn.pack(side="left", padx=(0, self._s(4)))

        aud_frame = tk.Frame(pill_bar, bg=t["surface_alt"])
        aud_frame.pack(side="right")
        for aud_key, aud_label in AUDIENCE_OPTIONS:
            abtn = FlatButton(
                aud_frame,
                aud_label,
                lambda ak=aud_key: self.var_audience.set(ak),
                t,
                variant="primary" if aud_key == self.var_audience.get() else "secondary",
                font_spec=(self.ui_font, 7, "bold"),
                padx=self._s(7),
                pady=2,
            )
            abtn.pack(side="left", padx=(self._s(3), 0))
            self.audience_pills[aud_key] = abtn
        self._tip(self.audience_pills["recruiters"], "Show HR, Talent, People & Recruiting contacts")
        self._tip(self.audience_pills["founders"], "Show Founders, CTOs, CEOs, VPs & Heads of Engineering")

        table_wrap = tk.Frame(card.body, bg=t["surface"])
        table_wrap.pack(fill="both", expand=True)

        self._table_col_titles = {
            "name": "Name",
            "email": "Email",
            "company": "Company",
            "title": "Their Title",
            "role": "Target Role",
            "status": "Status",
            "sent_at": "Sent At",
            "linkedin": "LinkedIn",
            "notes": "Notes",
        }
        cols = tuple(self._table_col_titles.keys())
        self.rec_tree = ttk.Treeview(table_wrap, columns=cols, show="headings", style="Modern.Treeview", selectmode="extended")

        col_widths = [
            ("name", self._s(92), self._s(55)),
            ("email", self._s(155), self._s(85)),
            ("company", self._s(102), self._s(60)),
            ("title", self._s(130), self._s(65)),
            ("role", self._s(96), self._s(60)),
            ("status", self._s(102), self._s(70)),
            ("sent_at", self._s(88), self._s(64)),
            ("linkedin", self._s(62), self._s(48)),
            ("notes", self._s(92), self._s(55)),
        ]
        for col, width, minw in col_widths:
            self.rec_tree.heading(col, text=self._table_col_titles[col], anchor="w", command=lambda c=col: self.sort_by_column(c))
            self.rec_tree.column(col, width=width, minwidth=minw, anchor="w")

        # Distinct visual tags — already-sent rows are cleanly GREYED OUT
        self.rec_tree.tag_configure("ready", background=t["surface"], foreground=t["text"])
        self.rec_tree.tag_configure("sent", background=t["sent_row_bg"], foreground=t["sent_row_fg"])
        self.rec_tree.tag_configure("replied", background=t["replied_row_bg"], foreground=t["replied"])
        self.rec_tree.tag_configure("followup", background=t["followup_row_bg"], foreground=t["followup"])
        self.rec_tree.tag_configure("skip", background=t["skip_row_bg"], foreground=t["skip_row_fg"])
        self.rec_tree.tag_configure("failed", background=t["failed_row_bg"], foreground=t["danger"])
        self.rec_tree.tag_configure("issue", background=t["issue_row_bg"], foreground=t["warn"])

        y_scroll = ttk.Scrollbar(table_wrap, orient="vertical", command=self.rec_tree.yview)
        x_scroll = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.rec_tree.xview)
        self.rec_tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self.rec_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)

        self.rec_tree.bind("<Double-1>", self._on_tree_double_click)
        self.rec_tree.bind("<Button-1>", self._on_tree_click)
        self.rec_tree.bind("<Motion>", self._on_tree_motion)
        self.rec_tree.bind("<Button-3>", self._on_tree_right_click)
        self.rec_tree.bind("<<TreeviewSelect>>", lambda _e: self._update_selection_bar())
        self.rec_tree.bind("<Delete>", lambda _e: self.delete_selected_recruiters())
        self.rec_tree.bind("<Control-a>", self._select_all_visible_rows)
        self.rec_tree.bind("<Control-A>", self._select_all_visible_rows)

        # Table right-click context menu
        self.rec_menu = tk.Menu(self.root, tearoff=0, bg=t["surface"], fg=t["text"], activebackground=t["primary"], activeforeground="#FFFFFF", font=(self.ui_font, 9))
        self.rec_menu.add_command(label="Edit Recruiter", command=self.edit_selected_recruiter)
        self.rec_menu.add_command(label="Toggle Replied (★)", command=self.toggle_replied_selected)
        self.rec_menu.add_command(label="Toggle Skip", command=self.toggle_skip_selected)
        self.rec_menu.add_command(label="Reset Status", command=self.reset_selected_status)
        self.rec_menu.add_separator()
        self.rec_menu.add_command(label="Open LinkedIn Profile ↗", command=self.open_selected_linkedin)
        self.rec_menu.add_command(label="Send Selected →", command=self.send_selected_from_table)
        self.rec_menu.add_command(label="Clear Selection  (Esc)", command=self.clear_table_selection)
        self.rec_menu.add_separator()
        self.rec_menu.add_command(label="Delete", command=self.delete_selected_recruiters)

        # Table footer with selection action ("Clear" + "Send Selected →")
        tk.Frame(card.body, bg=t["border"], height=1).pack(fill="x")
        foot = tk.Frame(card.body, bg=t["surface_alt"], padx=self._s(12), pady=self._s(7))
        foot.pack(fill="x")
        self.rec_summary_lbl = tk.Label(foot, text="", bg=t["surface_alt"], fg=t["text_secondary"], font=(self.ui_font, 8, "bold"))
        self.rec_summary_lbl.pack(side="left")

        self.btn_send_selected = FlatButton(foot, "Send Selected →", self.send_selected_from_table, t, variant="chip", font_spec=(self.ui_font, 8, "bold"), padx=self._s(10), pady=self._s(2))
        self.btn_send_selected.pack(side="right")
        self.btn_send_selected.set_enabled(False)
        self.btn_queue_followups_rec = FlatButton(foot, "Queue Follow-ups →", self.queue_due_followups, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(9), pady=self._s(2))
        self._tip(self.btn_queue_followups_rec, "1-click: select all due follow-ups, switch to Follow Up template, and untick PDF attachment")
        self.btn_clear_table_sel = FlatButton(foot, "Clear", self.clear_table_selection, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(2))
        self._tip(self.btn_clear_table_sel, "Unselect all highlighted rows (Esc or click empty area)")
        self.rec_sel_lbl = tk.Label(foot, text="", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 8))
        self.rec_sel_lbl.pack(side="right", padx=(0, self._s(8)))

        # Clicking neutral background outside the table clears row selection cleanly
        for bg_w in (view, top, left, foot, self.rec_summary_lbl):
            bg_w.bind("<Button-1>", lambda _e: self.clear_table_selection(), add="+")

        self._update_sort_headings()

    # =========================================================================
    # VIEW 2: TEMPLATES & LIVE PREVIEW
    # =========================================================================
    def _build_template_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["template"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(10)))

        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Email Templates & Live Preview", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(left, text="Switch between saved templates (Internship, Full-Time, Follow-Up) and inspect live output.", bg=t["bg"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w").pack(anchor="w")

        right = tk.Frame(top, bg=t["bg"])
        right.pack(side="right", pady=self._s(4))
        self.btn_save_tpl = FlatButton(right, "Save Template", self.save_template, t, variant="primary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(14), pady=self._s(6))
        self.btn_save_tpl.pack(side="right")
        FlatButton(right, "Reload", lambda: self.load_template_into_editor(silent_missing=False), t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6)).pack(side="right", padx=(0, self._s(6)))
        self.tpl_dirty_lbl = tk.Label(right, text="", bg=t["bg"], fg=t["warn"], font=(self.ui_font, 8, "bold"))
        self.tpl_dirty_lbl.pack(side="right", padx=(0, self._s(10)))

        # Template switcher bar
        bar_card = Card(view, t, padx=self._s(14), pady=self._s(8))
        bar_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(bar_card.body, text="Active Template:", bg=t["surface"], fg=t["text_secondary"], font=(self.ui_font, 9, "bold")).pack(side="left", padx=(0, self._s(8)))
        self.tpl_combo = ttk.Combobox(bar_card.body, textvariable=self.var_template_choice, state="readonly", width=28, font=(self.ui_font, 9))
        self.tpl_combo.pack(side="left", ipady=1)
        self.tpl_combo.bind("<<ComboboxSelected>>", self._on_template_selected)

        FlatButton(bar_card.body, "+ New", self.create_new_template, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3)).pack(side="left", padx=(self._s(8), 0))
        FlatButton(bar_card.body, "Save As…", self.duplicate_template, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3)).pack(side="left", padx=(self._s(5), 0))
        self.btn_del_tpl = FlatButton(bar_card.body, "Delete", self.delete_active_template, t, variant="danger", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3))
        self.btn_del_tpl.pack(side="left", padx=(self._s(5), 0))

        self.tpl_file_hint = tk.Label(bar_card.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8))
        self.tpl_file_hint.pack(side="right")

        split = tk.Frame(view, bg=t["bg"])
        split.pack(fill="both", expand=True)
        split.columnconfigure(0, weight=1, uniform="tpl")
        split.columnconfigure(1, weight=1, uniform="tpl")
        split.rowconfigure(0, weight=1)

        # Left Card: Editor
        ed_card = Card(split, t, padx=self._s(16), pady=self._s(14))
        ed_card.grid(row=0, column=0, sticky="nsew", padx=(0, self._s(7)))

        tk.Label(ed_card.body, text="Subject Line", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
        self.subject_entry = ttk.Entry(ed_card.body, textvariable=self.var_subject, font=(self.ui_font, 10))
        self.subject_entry.pack(fill="x", ipady=self._s(3), pady=(0, self._s(10)))
        self.subject_entry.bind("<FocusIn>", lambda _e: self._remember_tpl_focus(self.subject_entry))

        chip_row1 = tk.Frame(ed_card.body, bg=t["surface"])
        chip_row1.pack(fill="x", pady=(0, self._s(4)))
        tk.Label(chip_row1, text="Insert:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(5)))
        for ph in ("greeting", "first_name", "name", "company", "role"):
            token = f"{{{ph}}}"
            FlatButton(chip_row1, token, lambda tok=token: self._insert_placeholder(tok), t, variant="chip", font_spec=(self.mono_font, 8), padx=self._s(6), pady=1).pack(side="left", padx=(0, self._s(4)))

        chip_row2 = tk.Frame(ed_card.body, bg=t["surface"])
        chip_row2.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(chip_row2, text="More:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(8)))
        for label_tok, insert_tok in (
            ("{title}", "{title}"),
            ("{sender_name}", "{sender_name}"),
            ("{signature}", "{signature}"),
            ("[[A|B]]", "[[option A|option B]]"),
        ):
            cb = FlatButton(chip_row2, label_tok, lambda tok=insert_tok: self._insert_placeholder(tok), t, variant="chip", font_spec=(self.mono_font, 8), padx=self._s(5), pady=1)
            cb.pack(side="left", padx=(0, self._s(4)))
            if label_tok == "{signature}":
                self._tip(cb, "Inserts your name + GitHub/LinkedIn/Portfolio links from Settings")
            elif label_tok == "[[A|B]]":
                self._tip(cb, "Picks one wording at random per recipient so emails stay varied")

        hdr_body = tk.Frame(ed_card.body, bg=t["surface"])
        hdr_body.pack(fill="x", pady=(0, 3))
        tk.Label(hdr_body, text="Message Body (clean sans-serif + plain text)", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold")).pack(side="left")

        greeting_box = tk.Frame(hdr_body, bg=t["surface"])
        greeting_box.pack(side="right")
        tk.Label(greeting_box, text="Greeting:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8)).pack(side="left", padx=(0, 4))
        ttk.Combobox(greeting_box, textvariable=self.var_greeting, values=GREETING_OPTIONS, state="readonly", width=18, font=(self.ui_font, 8)).pack(side="left")

        body_border = tk.Frame(ed_card.body, bg=t["border_strong"], padx=1, pady=1)
        body_border.pack(fill="both", expand=True)
        self.body_text = tk.Text(
            body_border,
            width=1,
            height=8,
            bg=t["input_bg"],
            fg=t["text"],
            insertbackground=t["text"],
            font=(self.ui_font, 10),
            relief="flat",
            wrap="word",
            padx=self._s(12),
            pady=self._s(10),
            undo=True,
            spacing1=2,
            spacing3=2,
        )
        body_sb = ttk.Scrollbar(body_border, orient="vertical", command=self.body_text.yview)
        self.body_text.configure(yscrollcommand=body_sb.set)
        self.body_text.pack(side="left", fill="both", expand=True)
        body_sb.pack(side="right", fill="y")
        self.body_text.bind("<KeyRelease>", lambda _e: self._on_template_modified())
        self.body_text.bind("<FocusIn>", lambda _e: self._remember_tpl_focus(self.body_text))
        self._last_template_widget = self.body_text

        # Right Card: Live Preview
        pv_card = Card(split, t, padx=self._s(16), pady=self._s(14))
        pv_card.grid(row=0, column=1, sticky="nsew", padx=(self._s(7), 0))

        pv_top = tk.Frame(pv_card.body, bg=t["surface"])
        pv_top.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(pv_top, text="Preview for:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 9, "bold")).pack(side="left", padx=(0, self._s(6)))
        self.preview_combo = ttk.Combobox(pv_top, textvariable=self.var_preview_choice, state="readonly", width=18, font=(self.ui_font, 9))
        self.preview_combo.pack(side="left", fill="x", expand=True)
        self.preview_combo.bind("<<ComboboxSelected>>", lambda _e: self.update_live_preview())
        FlatButton(pv_top, "<", lambda: self._step_preview(-1), t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(7), pady=2).pack(side="left", padx=(self._s(5), 2))
        FlatButton(pv_top, ">", lambda: self._step_preview(1), t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(7), pady=2).pack(side="left")
        FlatButton(pv_top, "Shuffle", self._shuffle_preview_variant, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(7), pady=2).pack(side="left", padx=(self._s(5), 0))

        self.preview_err_banner = tk.Label(
            pv_card.body,
            text="",
            bg=t["danger_bg"],
            fg=t["danger"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(380),
            padx=self._s(10),
            pady=self._s(6),
        )

        self.preview_meta_frame = tk.Frame(
            pv_card.body,
            bg=t["surface_alt"],
            padx=self._s(12),
            pady=self._s(9),
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        self.preview_meta_frame.pack(fill="x", pady=(0, self._s(10)))

        self.pv_from_lbl = self._meta_row(self.preview_meta_frame, "From")
        self.pv_to_lbl = self._meta_row(self.preview_meta_frame, "To")
        self.pv_subj_lbl = self._meta_row(self.preview_meta_frame, "Subject", bold=True)

        att_row = tk.Frame(self.preview_meta_frame, bg=t["surface_alt"])
        att_row.pack(fill="x", pady=1)
        tk.Label(att_row, text="Attach:", width=8, anchor="w", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 9)).pack(side="left")
        self.pv_att_lbl = tk.Label(att_row, text="", anchor="w", justify="left", wraplength=self._s(280), bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8))
        self.pv_att_lbl.pack(side="left", fill="x", expand=True)
        self.btn_pv_open_pdf = FlatButton(att_row, "Open PDF", self.open_active_template_pdf, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(6), pady=1)
        self.btn_pv_open_pdf.pack(side="right", padx=(self._s(4), 0))
        self.btn_pv_change_pdf = FlatButton(att_row, "PDF ▾", self._show_template_pdf_menu, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(6), pady=1)
        self.btn_pv_change_pdf.pack(side="right", padx=(self._s(4), 0))
        self._tip(self.btn_pv_change_pdf, "Assign a custom PDF resume (or none) specifically for this template")

        pv_body_border = tk.Frame(pv_card.body, bg=t["border"], padx=1, pady=1)
        pv_body_border.pack(fill="both", expand=True)
        self.preview_text = tk.Text(
            pv_body_border,
            width=1,
            height=8,
            bg=t["surface_alt"],
            fg=t["text"],
            font=(self.ui_font, 10),
            relief="flat",
            wrap="word",
            padx=self._s(12),
            pady=self._s(10),
            state="disabled",
            spacing1=2,
            spacing3=2,
        )
        pv_sb = ttk.Scrollbar(pv_body_border, orient="vertical", command=self.preview_text.yview)
        self.preview_text.configure(yscrollcommand=pv_sb.set)
        self.preview_text.pack(side="left", fill="both", expand=True)
        pv_sb.pack(side="right", fill="y")

        # Live readability, spam-signal & UK/US wording bar
        qual_bar = tk.Frame(pv_card.body, bg=t["surface_alt"], padx=self._s(10), pady=self._s(6), highlightbackground=t["border"], highlightthickness=1)
        qual_bar.pack(fill="x", pady=(self._s(8), 0))
        self.quality_lbl = tk.Label(qual_bar, text="", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(310))
        self.quality_lbl.pack(side="left", fill="x", expand=True)
        self._swap_to_cv = True
        self.btn_uk_swap = FlatButton(qual_bar, "resume → CV", self._toggle_resume_cv, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(7), pady=1)
        self._tip(self.btn_uk_swap, "Swap between US 'resume' and UK 'CV' in this template")

    def _meta_row(self, parent: tk.Misc, key: str, *, bold: bool = False) -> tk.Label:
        t = self.theme
        row = tk.Frame(parent, bg=t["surface_alt"])
        row.pack(fill="x", pady=1)
        tk.Label(row, text=f"{key}:", width=8, anchor="w", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 9)).pack(side="left")
        val = tk.Label(
            row,
            text="",
            anchor="w",
            justify="left",
            wraplength=self._s(340),
            bg=t["surface_alt"],
            fg=t["text"],
            font=(self.ui_font, 9, "bold") if bold else (self.ui_font, 9),
        )
        val.pack(side="left", fill="x", expand=True)
        return val

    # =========================================================================
    # VIEW 3: SEND CENTER
    # =========================================================================
    def _build_send_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["send"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))
        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Send Emails", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(left, text="Test to yourself first, then send to all ready recruiters or just your selected rows.", bg=t["bg"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w").pack(anchor="w")

        FlatButton(
            top,
            "View Sent History",
            lambda: SentHistoryDialog(self.root, self.ui_font, self.theme, self.log_path, scale=self.dpi_scale),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 9),
            padx=self._s(12),
            pady=self._s(6),
        ).pack(side="right", pady=self._s(4))

        # Unsaved template banner
        self.send_unsaved_banner = tk.Frame(view, bg=t["warn_bg"], padx=self._s(12), pady=self._s(7), highlightbackground=t["warn_border"], highlightthickness=1)
        tk.Label(self.send_unsaved_banner, text="You have unsaved changes in your email template.", bg=t["warn_bg"], fg=t["warn"], font=(self.ui_font, 8, "bold")).pack(side="left")
        FlatButton(self.send_unsaved_banner, "Save Template Now", self.save_template, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(9), pady=2).pack(side="right")

        # 4 Summary Metric Cards
        self.send_metrics_frame = tk.Frame(view, bg=t["bg"])
        self.send_metrics_frame.pack(fill="x", pady=(0, self._s(12)))
        for i in range(4):
            self.send_metrics_frame.columnconfigure(i, weight=1, uniform="m")

        self.metric_ready = self._make_metric_card(self.send_metrics_frame, 0, "ELIGIBLE NOW", "0", "Pending contacts")
        self.metric_batch = self._make_metric_card(self.send_metrics_frame, 1, "THIS BATCH", "0", "After daily/run cap")
        self.metric_today = self._make_metric_card(self.send_metrics_frame, 2, "SENT TODAY", "0 / 30", "Across all runs")
        self.metric_eta = self._make_metric_card(self.send_metrics_frame, 3, "EST. DELAY TIME", "0s", "Random pacing")

        # Controls card
        ctrl = Card(view, t, padx=self._s(16), pady=self._s(14))
        ctrl.pack(fill="x", pady=(0, self._s(12)))

        # Row 1: Target scope + Template picker
        scope_row = tk.Frame(ctrl.body, bg=t["surface"])
        scope_row.pack(fill="x", pady=(0, self._s(10)))

        tk.Label(scope_row, text="Recipients:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(8)))
        ttk.Radiobutton(scope_row, text="All ready recruiters", value="all", variable=self.var_send_scope, style="Modern.TRadiobutton").pack(side="left", padx=(0, self._s(12)))
        self.rb_selected = ttk.Radiobutton(scope_row, text="Selected rows only (0)", value="selected", variable=self.var_send_scope, style="Modern.TRadiobutton")
        self.rb_selected.pack(side="left")
        self.btn_clear_sel_scope = FlatButton(scope_row, "Clear", self.clear_selected_scope, t, variant="secondary", font_spec=(self.ui_font, 7), padx=self._s(6), pady=1)
        self.btn_clear_sel_scope.pack(side="left", padx=(self._s(6), 0))
        self.btn_queue_followups_send = FlatButton(scope_row, "Follow-ups (0)", self.queue_due_followups, t, variant="chip", font_spec=(self.ui_font, 7, "bold"), padx=self._s(8), pady=1)
        self._tip(self.btn_queue_followups_send, "Select all due follow-ups, load Follow Up template, and auto-skip PDF")

        tpl_box = tk.Frame(scope_row, bg=t["surface"])
        tpl_box.pack(side="right")
        tk.Label(tpl_box, text="Template:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(6)))
        self.send_tpl_combo = ttk.Combobox(tpl_box, textvariable=self.var_template_choice, state="readonly", width=22, font=(self.ui_font, 8))
        self.send_tpl_combo.pack(side="left")
        self.send_tpl_combo.bind("<<ComboboxSelected>>", self._on_template_selected)
        chk_auto_tpl = ttk.Checkbutton(
            tpl_box,
            text="Auto-match by title",
            variable=self.var_auto_template,
            style="Modern.TCheckbutton",
        )
        chk_auto_tpl.pack(side="left", padx=(self._s(10), 0))
        self._tip(
            chk_auto_tpl,
            "Auto-uses 'Founder Eng' for Founders, CTOs, CEOs & Eng leaders,\n"
            "and your chosen template for recruiters (paused on Follow Up).",
        )

        # Optional follow-up resend checkbox (shown when scope == "selected")
        self.followup_resend_frame = tk.Frame(ctrl.body, bg=t["followup_row_bg"], padx=self._s(10), pady=self._s(6), highlightbackground=t["border"], highlightthickness=1)
        ttk.Checkbutton(
            self.followup_resend_frame,
            text="Include already-sent selected rows (for sending a follow-up — replied rows stay skipped)",
            variable=self.var_allow_followup_resend,
            style="Modern.TCheckbutton",
        ).pack(side="left")

        tk.Frame(ctrl.body, bg=t["border"], height=1).pack(fill="x", pady=(self._s(4), self._s(10)))

        # Row 2: Limit, Delays, Resume + Open PDF
        opt_grid = tk.Frame(ctrl.body, bg=t["surface"])
        opt_grid.pack(fill="x", pady=(0, self._s(12)))

        c1 = tk.Frame(opt_grid, bg=t["surface"])
        c1.pack(side="left", padx=(0, self._s(18)))
        tk.Label(c1, text="Run limit (optional)", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Entry(c1, textvariable=self.var_batch_limit, width=12, font=(self.ui_font, 9)).pack(anchor="w", ipady=2)

        c2 = tk.Frame(opt_grid, bg=t["surface"])
        c2.pack(side="left", padx=(0, self._s(10)))
        tk.Label(c2, text="Min delay (s)", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Entry(c2, textvariable=self.var_send_min_delay, width=9, font=(self.ui_font, 9)).pack(anchor="w", ipady=2)

        c3 = tk.Frame(opt_grid, bg=t["surface"])
        c3.pack(side="left", padx=(0, self._s(20)))
        tk.Label(c3, text="Max delay (s)", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Entry(c3, textvariable=self.var_send_max_delay, width=9, font=(self.ui_font, 9)).pack(anchor="w", ipady=2)

        c4 = tk.Frame(opt_grid, bg=t["surface"])
        c4.pack(side="left", fill="x", expand=True)
        att_top = tk.Frame(c4, bg=t["surface"])
        att_top.pack(fill="x")
        ttk.Checkbutton(att_top, text="Attach PDF resume", variable=self.var_attach_resume, style="Modern.TCheckbutton").pack(side="left")
        self.btn_send_open_pdf = FlatButton(att_top, "Open PDF", self.open_active_template_pdf, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(7), pady=1)
        self.btn_send_open_pdf.pack(side="left", padx=(self._s(8), 0))

        self.send_resume_lbl = tk.Label(c4, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(420))
        self.send_resume_lbl.pack(anchor="w", padx=(self._s(20), 0))
        chk_row = tk.Frame(c4, bg=t["surface"])
        chk_row.pack(fill="x", pady=(3, 0))
        ttk.Checkbutton(
            chk_row,
            text="Ignore sent_log.csv",
            variable=self.var_ignore_log,
            style="Modern.TCheckbutton",
        ).pack(side="left", padx=(0, self._s(14)))
        ttk.Checkbutton(
            chk_row,
            text="Alert when done",
            variable=self.var_alert_on_done,
            style="Modern.TCheckbutton",
        ).pack(side="left")

        tk.Frame(ctrl.body, bg=t["border"], height=1).pack(fill="x", pady=(0, self._s(10)))

        action_row = tk.Frame(ctrl.body, bg=t["surface"])
        action_row.pack(fill="x")

        self.btn_send_live = FlatButton(action_row, "Review & Send Live", self.start_live_send, t, variant="primary", font_spec=(self.ui_font, 10, "bold"), padx=self._s(16), pady=self._s(7))
        self.btn_send_live.pack(side="left")
        self._tip(self.btn_send_live, "Inspect every recipient's email + two-step confirmation before sending")

        # Inline test-email recipient box
        test_box = tk.Frame(action_row, bg=t["surface"])
        test_box.pack(side="left", padx=(self._s(14), 0))
        tk.Label(test_box, text="Test to:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(5)))
        self.test_to_entry = ttk.Entry(test_box, textvariable=self.var_test_to, width=22, font=(self.ui_font, 9))
        self.test_to_entry.pack(side="left", ipady=self._s(2), padx=(0, self._s(6)))
        self._tip(self.test_to_entry, "Send a [TEST] email to yourself or e.g. a friend's Proton Mail address")
        self.btn_send_test = FlatButton(test_box, "Send Test", self.start_test_send, t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(6))
        self.btn_send_test.pack(side="left")

        self.btn_stop_send = FlatButton(action_row, "Stop", self.request_stop, t, variant="danger", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(7))
        self.btn_stop_send.pack(side="right")
        self.btn_stop_send.set_enabled(False)
        self._tip(self.btn_stop_send, "Stop sending after any in-flight email completes")

        self.btn_pause_send = FlatButton(action_row, "Pause", self.toggle_pause, t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(7))
        self.btn_pause_send.pack(side="right", padx=(0, self._s(6)))
        self.btn_pause_send.set_enabled(False)
        self._tip(self.btn_pause_send, "Pause or resume the active sending batch")

        self.send_readiness_lbl = tk.Label(ctrl.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(780))
        self.send_readiness_lbl.pack(fill="x", pady=(self._s(8), 0))

        # Progress + Activity Log
        log_card = Card(view, t, padx=self._s(14), pady=self._s(12))
        log_card.pack(fill="both", expand=True)

        prog_top = tk.Frame(log_card.body, bg=t["surface"])
        prog_top.pack(fill="x", pady=(0, self._s(5)))
        self.progress_lbl = tk.Label(prog_top, text=self._last_progress_text, bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"))
        self.progress_lbl.pack(side="left")
        FlatButton(prog_top, "Clear Log", self.clear_activity_log, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=2).pack(side="right")

        self.progress_bar = ttk.Progressbar(log_card.body, mode="determinate", style="Modern.Horizontal.TProgressbar")
        self.progress_bar.pack(fill="x", pady=(0, self._s(10)))

        log_wrap = tk.Frame(log_card.body, bg=t["log_bg"])
        log_wrap.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            log_wrap,
            width=1,
            height=3,
            bg=t["log_bg"],
            fg=t["log_fg"],
            font=(self.mono_font, 9),
            relief="flat",
            padx=self._s(12),
            pady=self._s(8),
            state="disabled",
            wrap="word",
        )
        log_sb = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_sb.pack(side="right", fill="y")

        self.log_text.tag_configure("ok", foreground=t["log_ok"])
        self.log_text.tag_configure("warn", foreground=t["log_warn"])
        self.log_text.tag_configure("err", foreground=t["log_err"])
        self.log_text.tag_configure("info", foreground=t["log_info"])

    def _make_metric_card(self, parent: tk.Misc, col: int, title: str, value: str, subtitle: str) -> tuple[tk.Label, tk.Label]:
        t = self.theme
        pad = (0, self._s(10)) if col < 3 else (0, 0)
        card = Card(parent, t, padx=self._s(14), pady=self._s(10))
        card.grid(row=0, column=col, sticky="nsew", padx=pad)
        tk.Label(card.body, text=title, bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x")
        val_lbl = tk.Label(card.body, text=value, bg=t["surface"], fg=t["text"], font=(self.ui_font, 17, "bold"), anchor="w")
        val_lbl.pack(fill="x", pady=(1, 0))
        sub_lbl = tk.Label(card.body, text=subtitle, bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w")
        sub_lbl.pack(fill="x")
        return val_lbl, sub_lbl

    # =========================================================================
    # VIEW 4: SETTINGS (.env editor)
    # =========================================================================
    def _build_settings_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["settings"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))
        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        title_row = tk.Frame(left, bg=t["bg"])
        title_row.pack(anchor="w")
        tk.Label(title_row, text="Settings", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(side="left")

        tab_strip = tk.Frame(title_row, bg=t["surface_alt"], padx=2, pady=2, highlightbackground=t["border"], highlightthickness=1)
        tab_strip.pack(side="left", padx=(self._s(14), 0), pady=(self._s(2), 0))
        self._settings_tab_buttons.clear()
        for tkey, tlabel in (("general", "General"), ("extras", "Extras & Support")):
            tbtn = FlatButton(
                tab_strip,
                tlabel,
                lambda k=tkey: self._select_settings_tab(k),
                t,
                variant="primary" if self._settings_tab == tkey else "secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(10),
                pady=self._s(2),
            )
            tbtn.pack(side="left", padx=(0, 2) if tkey == "general" else (0, 0))
            self._settings_tab_buttons[tkey] = tbtn

        self.settings_subtitle_lbl = tk.Label(
            left,
            text="Stored locally in .env — shared directly with send_emails.py.",
            bg=t["bg"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
        )
        self.settings_subtitle_lbl.pack(anchor="w")

        self.settings_actions_box = tk.Frame(top, bg=t["bg"])
        self.settings_actions_box.pack(side="right", pady=self._s(4))
        self.btn_save_settings = FlatButton(self.settings_actions_box, "Save Settings", self.save_settings, t, variant="primary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(14), pady=self._s(6))
        self.btn_save_settings.pack(side="right")
        self.btn_verify_login = FlatButton(self.settings_actions_box, "Verify Connection", self.verify_gmail_login, t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(6))
        self.btn_verify_login.pack(side="right", padx=(0, self._s(8)))

        self.settings_body = tk.Frame(view, bg=t["bg"])
        self.settings_body.pack(fill="both", expand=True)

        grid = tk.Frame(self.settings_body, bg=t["bg"])
        self.settings_general_frame = grid
        grid.columnconfigure(0, weight=1, uniform="set")
        grid.columnconfigure(1, weight=1, uniform="set")

        # Left column: Email account + Shared Signature
        left_col = tk.Frame(grid, bg=t["bg"])
        left_col.grid(row=0, column=0, sticky="new", padx=(0, self._s(8)))

        gmail_card = Card(left_col, t, padx=self._s(18), pady=self._s(12))
        gmail_card.pack(fill="x", pady=(0, self._s(10)))

        self.account_card_title = tk.Label(gmail_card.body, text="Email Account", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w")
        self.account_card_title.pack(fill="x", pady=(0, self._s(6)))

        # Provider selector pills (Gmail | Outlook / 365 | Proton Bridge | Proton SMTP)
        prov_row = tk.Frame(gmail_card.body, bg=t["surface"])
        prov_row.pack(fill="x", pady=(0, self._s(8)))
        self._provider_buttons.clear()
        cur_prov = core.normalize_provider(self.var_provider.get())
        for idx, spec in enumerate(core.PROVIDERS):
            prov_row.columnconfigure(idx, weight=1, uniform="prov")
            pbtn = FlatButton(
                prov_row,
                spec.short_label,
                lambda k=spec.key: self._select_provider(k),
                t,
                variant="primary" if spec.key == cur_prov else "secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(5),
                pady=self._s(4),
            )
            pbtn.grid(row=0, column=idx, sticky="ew", padx=(0, self._s(4) if idx < len(core.PROVIDERS) - 1 else 0))
            self._provider_buttons[spec.key] = pbtn

        self.lbl_email_addr = tk.Label(gmail_card.body, text="Gmail Address", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w")
        self.lbl_email_addr.pack(fill="x", pady=(0, 2))
        self.email_entry = ttk.Entry(gmail_card.body, textvariable=self.var_gmail, font=(self.ui_font, 9))
        self.email_entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(7)))
        self.email_entry.bind("<FocusOut>", self._auto_detect_provider_from_entry, add="+")

        # Container holding whichever credential block matches the active provider
        self.creds_slot = tk.Frame(gmail_card.body, bg=t["surface"])
        self.creds_slot.pack(fill="x")

        # --- SMTP credentials block (Gmail, Proton Bridge, Proton SMTP) ---
        self.smtp_creds_frame = tk.Frame(self.creds_slot, bg=t["surface"])
        pw_hdr = tk.Frame(self.smtp_creds_frame, bg=t["surface"])
        pw_hdr.pack(fill="x", pady=(0, 2))
        self.lbl_pw = tk.Label(pw_hdr, text="16-Character App Password", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"))
        self.lbl_pw.pack(side="left")
        self.lbl_pw_help = tk.Label(pw_hdr, text="Get App Password ↗", bg=t["surface"], fg=t["primary"], font=(self.ui_font, 8, "underline"), cursor="hand2")
        self.lbl_pw_help.pack(side="right")
        self.lbl_pw_help.bind("<Button-1>", lambda _e: self._open_provider_help())

        pw_row = tk.Frame(self.smtp_creds_frame, bg=t["surface"])
        pw_row.pack(fill="x", pady=(0, 3))
        self.pw_entry = ttk.Entry(pw_row, textvariable=self.var_app_password, show="•", font=(self.mono_font, 10))
        self.pw_entry.pack(side="left", fill="x", expand=True, ipady=self._s(2))
        self.btn_toggle_pw = FlatButton(pw_row, "Show", self._toggle_password_visibility, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3))
        self.btn_toggle_pw.pack(side="left", padx=(self._s(6), 0))

        # Proton Mail Bridge inline server row (packed only for proton_bridge)
        self.bridge_server_row = tk.Frame(self.smtp_creds_frame, bg=t["surface"])
        self.bridge_server_row.columnconfigure(0, weight=2)
        self.bridge_server_row.columnconfigure(1, weight=1)
        self.bridge_server_row.columnconfigure(2, weight=1)
        h_cell = tk.Frame(self.bridge_server_row, bg=t["surface"])
        h_cell.grid(row=0, column=0, sticky="ew", padx=(0, self._s(6)))
        tk.Label(h_cell, text="Bridge Host", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        ttk.Entry(h_cell, textvariable=self.var_smtp_host, font=(self.mono_font, 8)).pack(fill="x", ipady=1)
        p_cell = tk.Frame(self.bridge_server_row, bg=t["surface"])
        p_cell.grid(row=0, column=1, sticky="ew", padx=(0, self._s(6)))
        tk.Label(p_cell, text="SMTP Port", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        ttk.Entry(p_cell, textvariable=self.var_smtp_port, width=6, font=(self.mono_font, 8)).pack(fill="x", ipady=1)
        s_cell = tk.Frame(self.bridge_server_row, bg=t["surface"])
        s_cell.grid(row=0, column=2, sticky="ew")
        tk.Label(s_cell, text="Security", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        ttk.Combobox(s_cell, textvariable=self.var_smtp_security, values=("starttls", "ssl"), state="readonly", width=8, font=(self.ui_font, 8)).pack(fill="x")

        self.lbl_smtp_hint = tk.Label(
            self.smtp_creds_frame,
            text="Requires 2-Step Verification. Spaces are stripped automatically.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            wraplength=self._s(380),
            justify="left",
        )
        self.lbl_smtp_hint.pack(fill="x", pady=(2, self._s(7)))

        # --- Outlook OAuth2 / Microsoft Graph block ---
        self.outlook_creds_frame = tk.Frame(self.creds_slot, bg=t["surface"])
        cid_hdr = tk.Frame(self.outlook_creds_frame, bg=t["surface"])
        cid_hdr.pack(fill="x", pady=(0, 2))
        tk.Label(cid_hdr, text="Microsoft Entra App Client ID", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold")).pack(side="left")
        cid_help = tk.Label(cid_hdr, text="How to get one ?", bg=t["surface"], fg=t["primary"], font=(self.ui_font, 8, "underline"), cursor="hand2")
        cid_help.pack(side="right")
        cid_help.bind("<Button-1>", lambda _e: self.show_outlook_setup_guide())
        cid_entry = ttk.Entry(self.outlook_creds_frame, textvariable=self.var_outlook_client_id, font=(self.mono_font, 9))
        cid_entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(6)))
        cid_entry.bind("<KeyRelease>", lambda _e: (self._refresh_outlook_auth_badge(), self.refresh_all_indicators()), add="+")

        oa_row = tk.Frame(self.outlook_creds_frame, bg=t["surface"])
        oa_row.pack(fill="x", pady=(0, self._s(4)))
        self.btn_outlook_signin = FlatButton(oa_row, "Sign in with Microsoft", self.start_outlook_signin, t, variant="primary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(10), pady=self._s(4))
        self.btn_outlook_signin.pack(side="left")
        self.btn_outlook_cancel = FlatButton(oa_row, "Cancel", self.cancel_outlook_signin, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(4))
        self.btn_outlook_signout = FlatButton(oa_row, "Sign Out", self.sign_out_outlook, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(4))
        self.btn_outlook_signout.pack(side="left", padx=(self._s(6), 0))
        self.outlook_auth_lbl = tk.Label(oa_row, text="Not signed in", bg=t["surface"], fg=t["warn"], font=(self.ui_font, 8, "bold"), anchor="w", justify="left", wraplength=self._s(165))
        self.outlook_auth_lbl.pack(side="left", padx=(self._s(8), 0), fill="x", expand=True)

        tk.Label(
            self.outlook_creds_frame,
            text="Uses OAuth 2.0 + Microsoft Graph (saves to Sent Items). Token stays locally in .outlook_token.json. PDF limit: 3 MB.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 7),
            anchor="w",
            wraplength=self._s(380),
            justify="left",
        ).pack(fill="x", pady=(0, self._s(6)))

        self._form_entry(gmail_card.body, "Your Display Name ({sender_name})", self.var_sender_name)

        self.login_status_lbl = tk.Label(
            gmail_card.body,
            text="",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            wraplength=self._s(380),
            justify="left",
        )
        self.login_status_lbl.pack(fill="x")
        self._sync_provider_ui()

        # Shared signature card (auto-populates {signature} across all templates)
        sig_card = Card(left_col, t, padx=self._s(18), pady=self._s(12))
        sig_card.pack(fill="x")
        tk.Label(sig_card.body, text="Shared Signature Links ({signature})", bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            sig_card.body,
            text="Optional — blank fields are omitted. Links auto-become clickable when sent.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 7),
            anchor="w",
        ).pack(fill="x", pady=(1, self._s(6)))
        self._compact_entry_row(sig_card.body, "GitHub", self.var_sig_github)
        self._compact_entry_row(sig_card.body, "LinkedIn", self.var_sig_linkedin)
        self._compact_entry_row(sig_card.body, "Portfolio", self.var_sig_portfolio)

        # Right column: Resume + Pacing/Follow-up + Files
        right_col = tk.Frame(grid, bg=t["bg"])
        right_col.grid(row=0, column=1, sticky="new", padx=(self._s(8), 0))

        res_card = Card(right_col, t, padx=self._s(18), pady=self._s(14))
        res_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(res_card.body, text="Resume & Personalization", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        tk.Label(res_card.body, text="PDF Resume File", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
        res_row = tk.Frame(res_card.body, bg=t["surface"])
        res_row.pack(fill="x")
        ttk.Entry(res_row, textvariable=self.var_resume_path, font=(self.ui_font, 9)).pack(side="left", fill="x", expand=True, ipady=self._s(3))
        FlatButton(res_row, "Browse…", self.browse_resume, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(4)).pack(side="left", padx=(self._s(5), 0))
        self.btn_set_open_pdf = FlatButton(res_row, "Open PDF", self.open_resume_pdf, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(8), pady=self._s(4))
        self.btn_set_open_pdf.pack(side="left", padx=(self._s(5), 0))

        self.settings_resume_hint = tk.Label(res_card.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(380))
        self.settings_resume_hint.pack(fill="x", pady=(4, self._s(10)))

        self._form_entry(res_card.body, "Default Fallback Role (when CSV 'role' is blank)", self.var_default_role)

        # Pacing + Follow-up card
        lim_card = Card(right_col, t, padx=self._s(18), pady=self._s(14))
        lim_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(lim_card.body, text="Pacing, Daily Cap & Follow-ups", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        row4 = tk.Frame(lim_card.body, bg=t["surface"])
        row4.pack(fill="x")
        for idx, (label, var) in enumerate(
            (
                ("Daily cap", self.var_daily_limit),
                ("Min delay (s)", self.var_min_delay),
                ("Max delay (s)", self.var_max_delay),
                ("Follow-up (d)", self.var_followup_days),
            )
        ):
            row4.columnconfigure(idx, weight=1)
            cell = tk.Frame(row4, bg=t["surface"])
            cell.grid(row=0, column=idx, sticky="ew", padx=(0, self._s(8) if idx < 3 else 0))
            tk.Label(cell, text=label, bg=t["surface"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
            ttk.Entry(cell, textvariable=var, width=7, font=(self.ui_font, 9)).pack(fill="x", ipady=self._s(3))

        self.settings_limit_hint = tk.Label(
            lim_card.body,
            text="Recommended: 20–40 emails/day with 25–60s random delays. Follow-up badge highlights non-replied sends after N days.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(380),
        )
        self.settings_limit_hint.pack(fill="x", pady=(self._s(6), 0))

        # Active workspace files card
        file_card = Card(right_col, t, padx=self._s(18), pady=self._s(12))
        file_card.pack(fill="x")
        tk.Label(file_card.body, text="Active Workspace Files", bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(6)))
        self._file_picker_row(file_card.body, "CSV", self.var_csv_path, self.switch_csv_file)
        self._file_picker_row(file_card.body, "Template", self.var_template_path, self.switch_template_file)

        # --- Sub-tab 2: Extras & Support ---
        extras = tk.Frame(self.settings_body, bg=t["bg"])
        self.settings_extras_frame = extras
        extras.columnconfigure(0, weight=1, uniform="ext")
        extras.columnconfigure(1, weight=1, uniform="ext")

        ext_left = tk.Frame(extras, bg=t["bg"])
        ext_left.grid(row=0, column=0, sticky="new", padx=(0, self._s(8)))

        help_card = Card(ext_left, t, padx=self._s(20), pady=self._s(16))
        help_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(help_card.body, text="Need Help or Found an Issue?", bg=t["surface"], fg=t["text"], font=(self.ui_font, 12, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(6)))
        tk.Label(
            help_card.body,
            text=(
                f"{APP_NAME} is built and maintained by {SUPPORT_AUTHOR}. "
                "If you find any bugs, run into trouble setting up Gmail, Outlook, or Proton Mail, "
                "or just need a hand using the app, feel free to contact me personally — I'm happy to help!"
            ),
            bg=t["surface"],
            fg=t["text_secondary"],
            font=(self.ui_font, 9),
            anchor="w",
            justify="left",
            wraplength=self._s(390),
        ).pack(fill="x", pady=(0, self._s(12)))

        mail_box = tk.Frame(
            help_card.body,
            bg=t["primary_soft"],
            padx=self._s(14),
            pady=self._s(10),
            highlightbackground=t["primary_border"],
            highlightthickness=1,
        )
        mail_box.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(mail_box, text="DIRECT EMAIL", bg=t["primary_soft"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        mail_link = tk.Label(
            mail_box,
            text=SUPPORT_EMAIL,
            bg=t["primary_soft"],
            fg=t["primary"],
            font=(self.mono_font, 11, "bold"),
            anchor="w",
            cursor="hand2",
        )
        mail_link.pack(fill="x", pady=(2, 0))
        mailto_url = f"mailto:{SUPPORT_EMAIL}?subject=OutReach%20Help%20%2F%20Feedback"
        mail_link.bind("<Button-1>", lambda _e, u=mailto_url: webbrowser.open(u))

        btn_row = tk.Frame(help_card.body, bg=t["surface"])
        btn_row.pack(fill="x", pady=(0, self._s(10)))
        FlatButton(
            btn_row,
            "Email Me ↗",
            lambda u=mailto_url: webbrowser.open(u),
            t,
            variant="primary",
            font_spec=(self.ui_font, 9, "bold"),
            padx=self._s(12),
            pady=self._s(5),
        ).pack(side="left")
        FlatButton(
            btn_row,
            "Copy Email",
            self._copy_support_email,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 9, "bold"),
            padx=self._s(12),
            pady=self._s(5),
        ).pack(side="left", padx=(self._s(8), 0))

        tk.Label(
            help_card.body,
            text="Tip: Never attach your .env file or .outlook_token.json when emailing for help — they contain your private login credentials.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(390),
        ).pack(fill="x")

        ext_right = tk.Frame(extras, bg=t["bg"])
        ext_right.grid(row=0, column=1, sticky="new", padx=(self._s(8), 0))

        tools_card = Card(ext_right, t, padx=self._s(20), pady=self._s(14))
        tools_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(tools_card.body, text="Quick Guides & Tools", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        tool_grid = tk.Frame(tools_card.body, bg=t["surface"])
        tool_grid.pack(fill="x")
        tool_grid.columnconfigure(0, weight=1, uniform="et")
        tool_grid.columnconfigure(1, weight=1, uniform="et")
        quick_actions = [
            ("Welcome Guide", lambda: self.open_welcome_wizard(allow_dismiss=True, initial_step=0)),
            ("Outlook Setup Guide", self.show_outlook_setup_guide),
            ("Keyboard Shortcuts", lambda: ShortcutsDialog(self.root, self.ui_font, self.mono_font, self.theme, self.dpi_scale)),
            ("Sent History Log", lambda: SentHistoryDialog(self.root, self.ui_font, self.theme, self.log_path, scale=self.dpi_scale)),
        ]
        for idx, (lbl, cmd) in enumerate(quick_actions):
            r, c = divmod(idx, 2)
            FlatButton(
                tool_grid,
                lbl,
                cmd,
                t,
                variant="secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(10),
                pady=self._s(6),
            ).grid(row=r, column=c, sticky="ew", padx=(0, self._s(6) if c == 0 else 0), pady=(0, self._s(6) if r == 0 else 0))

        FlatButton(
            tools_card.body,
            "Open App Folder",
            lambda: open_local_file(self.base_dir),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(5),
        ).pack(anchor="w", pady=(self._s(8), 0))

        about_card = Card(ext_right, t, padx=self._s(20), pady=self._s(14))
        about_card.pack(fill="x")
        tk.Label(about_card.body, text=f"About {APP_NAME}", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(4)))
        tk.Label(
            about_card.body,
            text="100% local desktop outreach tool · Zero external dependencies · Supports Gmail, Outlook / 365, and Proton Mail.",
            bg=t["surface"],
            fg=t["text_secondary"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(390),
        ).pack(fill="x", pady=(0, self._s(6)))
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        tk_ver = str(self.root.tk.call("info", "patchlevel"))
        tk.Label(
            about_card.body,
            text=f"Python {py_ver}  ·  Tcl/Tk {tk_ver}  ·  Platform: {sys.platform}",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.mono_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(0, self._s(10)))

        about_btns = tk.Frame(about_card.body, bg=t["surface"])
        about_btns.pack(fill="x")
        FlatButton(
            about_btns,
            "GitHub Repo ↗",
            lambda: webbrowser.open(GITHUB_REPO_URL),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8, "bold"),
            padx=self._s(10),
            pady=self._s(4),
        ).pack(side="left")
        FlatButton(
            about_btns,
            "Report Issue ↗",
            lambda: webbrowser.open(f"{GITHUB_REPO_URL}/issues"),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(4),
        ).pack(side="left", padx=(self._s(6), 0))
        FlatButton(
            about_btns,
            "Copy System Info",
            self._copy_system_info,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(4),
        ).pack(side="left", padx=(self._s(6), 0))

        self._select_settings_tab(self._settings_tab)

    def _select_settings_tab(self, tab: str) -> None:
        key = "extras" if tab == "extras" else "general"
        self._settings_tab = key
        for k, btn in self._settings_tab_buttons.items():
            btn.set_variant("primary" if k == key else "secondary")
        self.settings_general_frame.pack_forget()
        self.settings_extras_frame.pack_forget()
        if key == "extras":
            self.settings_extras_frame.pack(fill="both", expand=True)
            self.settings_actions_box.pack_forget()
            self.settings_subtitle_lbl.configure(text=f"Support, guides & info — questions? Email {SUPPORT_EMAIL}.")
        else:
            self.settings_general_frame.pack(fill="both", expand=True)
            if not self.settings_actions_box.winfo_manager():
                self.settings_actions_box.pack(side="right", pady=self._s(4))
            self.settings_subtitle_lbl.configure(text="Stored locally in .env — shared directly with send_emails.py.")

    def _copy_support_email(self) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(SUPPORT_EMAIL)
            self.root.update_idletasks()
        except tk.TclError:
            return
        self._set_status(f"Copied {SUPPORT_EMAIL} to clipboard.", self.theme["success"])
        self._show_toast("✓ Email copied", subtitle=SUPPORT_EMAIL)

    def _copy_system_info(self) -> None:
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        tk_ver = str(self.root.tk.call("info", "patchlevel"))
        prov = core.normalize_provider(self.var_provider.get())
        info = f"{APP_NAME} | OS: {sys.platform} | Python: {py_ver} | Tcl/Tk: {tk_ver} | Provider: {prov}"
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(info)
            self.root.update_idletasks()
        except tk.TclError:
            return
        self._set_status("Copied system info (no private data included).", self.theme["success"])
        self._show_toast("✓ System info copied", subtitle="Safe to paste into a support email.")

    def _form_entry(self, parent: tk.Misc, label: str, var: tk.StringVar) -> ttk.Entry:
        t = self.theme
        tk.Label(parent, text=label, bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        entry = ttk.Entry(parent, textvariable=var, font=(self.ui_font, 9))
        entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(8)))
        return entry

    def _compact_entry_row(self, parent: tk.Misc, label: str, var: tk.StringVar) -> ttk.Entry:
        t = self.theme
        r = tk.Frame(parent, bg=t["surface"])
        r.pack(fill="x", pady=2)
        tk.Label(r, text=label, width=9, anchor="w", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left")
        entry = ttk.Entry(r, textvariable=var, font=(self.ui_font, 8))
        entry.pack(side="left", fill="x", expand=True, ipady=2)
        return entry

    def _file_picker_row(self, parent: tk.Misc, label: str, var: tk.StringVar, cmd) -> None:
        t = self.theme
        r = tk.Frame(parent, bg=t["surface"])
        r.pack(fill="x", pady=2)
        tk.Label(r, text=label, width=9, anchor="w", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left")
        ttk.Entry(r, textvariable=var, state="readonly", font=(self.ui_font, 8)).pack(side="left", fill="x", expand=True, ipady=2)
        FlatButton(r, "Change…", cmd, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(7), pady=2).pack(side="left", padx=(self._s(5), 0))

    # =========================================================================
    # SETTINGS, CSV & MULTI-TEMPLATE MANAGEMENT
    # =========================================================================
    def show_outlook_setup_guide(self) -> None:
        OutlookSetupGuideDialog(self.root, self.ui_font, self.theme, scale=self.dpi_scale)

    def _open_provider_help(self) -> None:
        spec = core.get_provider_spec(self.var_provider.get())
        if spec.key == "outlook":
            self.show_outlook_setup_guide()
        else:
            webbrowser.open(spec.help_url)

    def _select_provider(self, provider_key: str, *, carry_email: str | None = None) -> None:
        if self.is_busy:
            return
        key = core.normalize_provider(provider_key)
        prev = core.normalize_provider(self.var_provider.get())

        if key != prev:
            prev_saved_email, _prev_saved_pw = self._provider_creds.get(prev, ("", ""))
            prev_pw_val = "" if prev == "outlook" else self.var_app_password.get()
            if carry_email is not None:
                # Auto-detect from typing a new provider's email: keep prev's stored email intact
                self._provider_creds[prev] = (prev_saved_email, prev_pw_val)
            else:
                self._provider_creds[prev] = (self.var_gmail.get().strip(), prev_pw_val)

            next_email, next_pw = self._provider_creds.get(key, ("", ""))
            if carry_email is not None:
                next_email = carry_email.strip()
            elif not next_email and key == "outlook":
                st = core.get_outlook_token_status(
                    self.outlook_token_path,
                    self.var_outlook_client_id.get().strip() or core.DEFAULT_OUTLOOK_CLIENT_ID,
                )
                next_email = st["email"]

            self.var_gmail.set(next_email)
            self.var_app_password.set("" if key == "outlook" else next_pw)
            self._provider_creds[key] = (next_email, "" if key == "outlook" else next_pw)

            # Re-mask password field whenever switching providers
            if self.var_show_password.get():
                self.var_show_password.set(False)
                if hasattr(self, "pw_entry"):
                    self.pw_entry.configure(show="•")
                if hasattr(self, "btn_toggle_pw"):
                    self.btn_toggle_pw.set_text("Show")

        self.var_provider.set(key)
        spec = core.get_provider_spec(key)
        if key == "proton_bridge" and not self.var_smtp_host.get().strip():
            self.var_smtp_host.set(self.env_data.get("SMTP_HOST", spec.default_host) or spec.default_host)
            self.var_smtp_port.set(self.env_data.get("SMTP_PORT", str(spec.default_port)) or str(spec.default_port))
            self.var_smtp_security.set(self.env_data.get("SMTP_SECURITY", spec.default_security) or spec.default_security)
        self._sync_provider_ui()
        self.login_status_lbl.configure(text="")
        self._update_settings_resume_hint()
        self.refresh_all_indicators()
        self.update_live_preview()

    def _auto_detect_provider_from_entry(self, _event=None) -> None:
        if self.is_busy or getattr(self, "_rebuilding_ui", False):
            return
        typed = self.var_gmail.get().strip()
        detected = core.detect_provider_from_email(typed)
        cur = core.normalize_provider(self.var_provider.get())
        if detected and detected != cur:
            # Move ONLY the newly typed email (never carry over another provider's password)
            self._select_provider(detected, carry_email=typed)
            spec = core.get_provider_spec(detected)
            self._set_status(f"Switched email provider to {spec.label} based on address.", self.theme["text_secondary"])

    def _refresh_outlook_auth_badge(self) -> None:
        if not hasattr(self, "outlook_auth_lbl"):
            return
        t = self.theme
        cid = self.var_outlook_client_id.get().strip() or core.DEFAULT_OUTLOOK_CLIENT_ID
        st = core.get_outlook_token_status(self.outlook_token_path, cid)
        if st["connected"]:
            who = st["email"] or "Microsoft account"
            short = who if len(who) <= 24 else f"{who[:21]}…"
            self.outlook_auth_lbl.configure(text=f"✓ {short}", fg=t["success"])
            self.btn_outlook_signin.set_text("Reconnect")
            self.btn_outlook_signin.set_variant("secondary")
            self.btn_outlook_signout.set_enabled(not self.is_busy)
        elif st["client_mismatch"]:
            self.outlook_auth_lbl.configure(text="Client ID changed — sign in again", fg=t["warn"])
            self.btn_outlook_signin.set_text("Sign in with Microsoft")
            self.btn_outlook_signin.set_variant("primary")
            self.btn_outlook_signout.set_enabled(not self.is_busy)
        else:
            self.outlook_auth_lbl.configure(text="Not signed in", fg=t["warn"])
            self.btn_outlook_signin.set_text("Sign in with Microsoft")
            self.btn_outlook_signin.set_variant("primary")
            self.btn_outlook_signout.set_enabled(False)

        if self.is_signing_in_outlook:
            if not self.btn_outlook_cancel.winfo_manager():
                self.btn_outlook_cancel.pack(side="left", padx=(self._s(6), 0), before=self.btn_outlook_signout)
            self.btn_outlook_cancel.set_enabled(True)
        else:
            if self.btn_outlook_cancel.winfo_manager():
                self.btn_outlook_cancel.pack_forget()

    def _sync_provider_ui(self) -> None:
        if not hasattr(self, "creds_slot"):
            return
        key = core.normalize_provider(self.var_provider.get())
        spec = core.get_provider_spec(key)
        for k, btn in self._provider_buttons.items():
            btn.set_variant("primary" if k == key else "secondary")

        self.account_card_title.configure(text=f"Email Account · {spec.label}")
        self.lbl_email_addr.configure(text=spec.email_label)

        self.smtp_creds_frame.pack_forget()
        self.outlook_creds_frame.pack_forget()
        if spec.transport == "outlook_graph":
            self.outlook_creds_frame.pack(fill="x")
            self._refresh_outlook_auth_badge()
        else:
            self.lbl_pw.configure(text=spec.password_label)
            self.lbl_pw_help.configure(text=spec.help_link_text)
            self.lbl_smtp_hint.configure(text=spec.hint)
            if key == "proton_bridge":
                if not self.bridge_server_row.winfo_manager():
                    self.bridge_server_row.pack(fill="x", pady=(self._s(3), self._s(2)), before=self.lbl_smtp_hint)
            else:
                if self.bridge_server_row.winfo_manager():
                    self.bridge_server_row.pack_forget()
            self.smtp_creds_frame.pack(fill="x")

    def _credentials_ready_summary(self) -> tuple[bool, str, str]:
        """Return (is_ready, display_email, missing_note) for the active email provider."""
        key = core.normalize_provider(self.var_provider.get())
        spec = core.get_provider_spec(key)
        typed = self.var_gmail.get().strip()

        if spec.transport == "outlook_graph":
            cid = self.var_outlook_client_id.get().strip() or core.DEFAULT_OUTLOOK_CLIENT_ID
            st = core.get_outlook_token_status(self.outlook_token_path, cid)
            disp = typed or st["email"]
            if not core.is_valid_client_id(cid):
                return False, disp, "Add Outlook Client ID & sign in under Settings"
            if st["client_mismatch"]:
                return False, disp, "Client ID changed — sign in to Outlook again in Settings"
            if not st["connected"]:
                return False, disp, "Click 'Sign in with Microsoft' in Settings"
            if typed and (not core.is_valid_email(typed) or core.is_placeholder_email(typed) or core.is_placeholder_sender_email(typed)):
                return False, disp, "Fix Outlook email address in Settings"
            return True, disp or "Connected", ""

        pw = core.normalize_password(key, self.var_app_password.get())
        ok = (
            core.is_valid_email(typed)
            and not core.is_placeholder_email(typed)
            and not core.is_placeholder_sender_email(typed)
            and bool(pw)
            and not core.is_placeholder_secret(pw)
        )
        if not ok:
            return False, typed, f"Configure {spec.pill_prefix} & {spec.password_short_label} in Settings"
        return True, typed, ""

    def load_settings(self) -> None:
        self.env_data = read_env_dict(self.env_path)
        provider = core.normalize_provider(self.env_data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))
        self.var_provider.set(provider)

        # Populate isolated per-provider email/password slots (never bleed across providers)
        outlook_cid = self.env_data.get("OUTLOOK_CLIENT_ID", "").strip() or core.DEFAULT_OUTLOOK_CLIENT_ID
        self._provider_creds = {}
        for pkey in core.PROVIDER_KEYS:
            pe, pp = core.extract_provider_credentials(self.env_data, pkey, active_provider=provider)
            if pkey == "outlook" and not pe:
                st = core.get_outlook_token_status(self.outlook_token_path, outlook_cid)
                pe = st["email"]
            self._provider_creds[pkey] = (pe, "" if pkey == "outlook" else pp)

        addr, pw = self._provider_creds[provider]
        self.var_gmail.set(addr)
        if not self.var_test_to.get().strip() or self.var_test_to.get().strip() == self._prev_gmail_for_test:
            self.var_test_to.set(addr)
        self._prev_gmail_for_test = addr
        self.var_app_password.set(pw)

        bridge_spec = core.get_provider_spec("proton_bridge")
        self.var_smtp_host.set(self.env_data.get("SMTP_HOST", bridge_spec.default_host) or bridge_spec.default_host)
        self.var_smtp_port.set(self.env_data.get("SMTP_PORT", str(bridge_spec.default_port)) or str(bridge_spec.default_port))
        sec_val = (self.env_data.get("SMTP_SECURITY") or bridge_spec.default_security).strip().lower()
        self.var_smtp_security.set(sec_val if sec_val in {"starttls", "ssl"} else "starttls")

        self.var_outlook_client_id.set(self.env_data.get("OUTLOOK_CLIENT_ID", ""))
        self.var_outlook_tenant.set(self.env_data.get("OUTLOOK_TENANT", core.DEFAULT_OUTLOOK_TENANT) or core.DEFAULT_OUTLOOK_TENANT)

        self.var_sender_name.set(self.env_data.get("SENDER_NAME", ""))
        self.var_sig_github.set(self.env_data.get("SIGNATURE_GITHUB", ""))
        self.var_sig_linkedin.set(self.env_data.get("SIGNATURE_LINKEDIN", ""))
        self.var_sig_portfolio.set(self.env_data.get("SIGNATURE_PORTFOLIO", ""))
        self.var_resume_path.set(self.env_data.get("RESUME_PATH", "resume.pdf"))
        self.var_default_role.set(self.env_data.get("DEFAULT_ROLE", core.DEFAULT_ROLE_FALLBACK))
        self.var_daily_limit.set(self.env_data.get("DAILY_LIMIT", str(core.DEFAULT_DAILY_LIMIT)))
        min_d = self.env_data.get("MIN_DELAY_SECONDS", str(int(core.DEFAULT_MIN_DELAY)))
        max_d = self.env_data.get("MAX_DELAY_SECONDS", str(int(core.DEFAULT_MAX_DELAY)))
        self.var_min_delay.set(min_d)
        self.var_max_delay.set(max_d)
        self.var_send_min_delay.set(min_d)
        self.var_send_max_delay.set(max_d)
        self.var_followup_days.set(self.env_data.get("FOLLOWUP_DAYS", str(core.DEFAULT_FOLLOWUP_DAYS)))
        self._sync_provider_ui()
        self._update_settings_resume_hint()
        self._update_settings_limit_hint()

    def _current_signature(self) -> str:
        return core.format_signature(
            self.var_sender_name.get().strip(),
            github=self.var_sig_github.get().strip(),
            linkedin=self.var_sig_linkedin.get().strip(),
            portfolio=self.var_sig_portfolio.get().strip(),
        )

    def _safe_daily_limit(self) -> int:
        try:
            v = int(self.var_daily_limit.get().strip())
            return v if v >= 1 else core.DEFAULT_DAILY_LIMIT
        except ValueError:
            return core.DEFAULT_DAILY_LIMIT

    def _safe_followup_days(self) -> int:
        try:
            v = int(self.var_followup_days.get().strip())
            return v if v >= 1 else core.DEFAULT_FOLLOWUP_DAYS
        except ValueError:
            return core.DEFAULT_FOLLOWUP_DAYS

    def _safe_delays(self) -> tuple[float, float]:
        try:
            mn = max(0.0, float(self.var_send_min_delay.get().strip()))
            mx = max(mn, float(self.var_send_max_delay.get().strip()))
            return mn, mx
        except ValueError:
            return core.DEFAULT_MIN_DELAY, core.DEFAULT_MAX_DELAY

    def _current_config(self, *, use_send_delays: bool = False, attach_override: bool | None = None) -> core.Config:
        raw_limit = self.var_daily_limit.get().strip() or str(core.DEFAULT_DAILY_LIMIT)
        raw_min = (self.var_send_min_delay if use_send_delays else self.var_min_delay).get().strip() or str(core.DEFAULT_MIN_DELAY)
        raw_max = (self.var_send_max_delay if use_send_delays else self.var_max_delay).get().strip() or str(core.DEFAULT_MAX_DELAY)
        raw_fup = self.var_followup_days.get().strip() or str(core.DEFAULT_FOLLOWUP_DAYS)

        try:
            daily_limit = int(raw_limit)
        except ValueError as exc:
            raise ValueError(f"Daily cap must be a whole number (got {raw_limit!r}).") from exc
        try:
            fup_days = int(raw_fup)
        except ValueError as exc:
            raise ValueError(f"Follow-up days must be a whole number (got {raw_fup!r}).") from exc
        try:
            min_delay = float(raw_min)
            max_delay = float(raw_max)
        except ValueError as exc:
            raise ValueError("Delay values must be valid numbers.") from exc

        if daily_limit < 1:
            raise ValueError("Daily cap must be at least 1.")
        if fup_days < 1:
            raise ValueError("Follow-up days must be at least 1.")
        if min_delay < 0 or max_delay < 0:
            raise ValueError("Delay values cannot be negative.")
        if max_delay < min_delay:
            raise ValueError(f"Max delay ({max_delay:g}s) cannot be less than min delay ({min_delay:g}s).")

        attach = self.var_attach_resume.get() if attach_override is None else attach_override
        raw_resume = self.var_resume_path.get().strip()
        resume_path = core.resolve_path(raw_resume, self.base_dir) if (attach and raw_resume) else None

        sig_gh = normalize_http_url(self.var_sig_github.get()) if self.var_sig_github.get().strip() else ""
        sig_li = normalize_http_url(self.var_sig_linkedin.get()) if self.var_sig_linkedin.get().strip() else ""
        sig_pf = normalize_http_url(self.var_sig_portfolio.get()) if self.var_sig_portfolio.get().strip() else ""

        provider = core.normalize_provider(self.var_provider.get())
        spec = core.get_provider_spec(provider)
        smtp_host = spec.default_host
        smtp_port = spec.default_port
        smtp_security = spec.default_security
        if provider == "proton_bridge":
            smtp_host = self.var_smtp_host.get().strip() or spec.default_host
            raw_port = self.var_smtp_port.get().strip() or str(spec.default_port)
            try:
                smtp_port = int(raw_port)
            except ValueError as exc:
                raise ValueError(f"Bridge SMTP port must be a whole number (got {raw_port!r}).") from exc
            if not (1 <= smtp_port <= 65535):
                raise ValueError(f"Bridge SMTP port must be between 1 and 65535 (got {smtp_port}).")
            smtp_security = (self.var_smtp_security.get().strip().lower() or spec.default_security)
            if smtp_security not in {"starttls", "ssl"}:
                raise ValueError(f"Bridge security must be 'starttls' or 'ssl' (got {smtp_security!r}).")

        raw_ca = (self.env_data.get("SMTP_CA_CERT") or "").strip()
        smtp_ca_cert = core.resolve_path(raw_ca, self.base_dir) if raw_ca else None

        return core.Config(
            gmail_address=self.var_gmail.get().strip(),
            gmail_app_password=core.normalize_password(provider, self.var_app_password.get()),
            sender_name=self.var_sender_name.get().strip(),
            resume_path=resume_path,
            daily_limit=daily_limit,
            min_delay=min_delay,
            max_delay=max_delay,
            default_role=self.var_default_role.get().strip() or core.DEFAULT_ROLE_FALLBACK,
            signature_github=sig_gh,
            signature_linkedin=sig_li,
            signature_portfolio=sig_pf,
            provider=provider,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_security=smtp_security,
            smtp_ca_cert=smtp_ca_cert,
            outlook_client_id=self.var_outlook_client_id.get().strip(),
            outlook_tenant=self.var_outlook_tenant.get().strip() or core.DEFAULT_OUTLOOK_TENANT,
            outlook_token_path=self.outlook_token_path,
        )

    def save_settings(self, *, show_toast: bool = True) -> bool:
        try:
            cfg = self._current_config(use_send_delays=False, attach_override=True)
        except ValueError as exc:
            messagebox.showerror("Invalid Settings", str(exc), parent=self.root)
            return False

        raw_resume = self.var_resume_path.get().strip()
        provider = cfg.provider_key
        self._provider_creds[provider] = (
            cfg.gmail_address,
            "" if provider == "outlook" else cfg.gmail_app_password,
        )

        data: dict[str, str] = {
            "EMAIL_PROVIDER": provider,
            "SENDER_NAME": cfg.sender_name,
            "RESUME_PATH": raw_resume,
            "DEFAULT_ROLE": cfg.default_role,
            "DAILY_LIMIT": str(cfg.daily_limit),
            "MIN_DELAY_SECONDS": f"{cfg.min_delay:g}",
            "MAX_DELAY_SECONDS": f"{cfg.max_delay:g}",
            "FOLLOWUP_DAYS": str(self._safe_followup_days()),
            "SIGNATURE_GITHUB": cfg.signature_github,
            "SIGNATURE_LINKEDIN": cfg.signature_linkedin,
            "SIGNATURE_PORTFOLIO": cfg.signature_portfolio,
            "UI_THEME": self.theme_name,
            "USER_FIELD": self.user_field,
            "ONBOARDING_COMPLETED": "true" if self.onboarding_completed else "false",
        }
        # Persist each provider's own saved keys separately (never cross-contaminating)
        for pkey in core.PROVIDER_KEYS:
            addr_key, pw_key = core.get_provider_env_keys(pkey)
            pe, pp = self._provider_creds.get(pkey, ("", ""))
            clean_pw = core.normalize_password(pkey, pp) if pw_key is not None else ""
            if pkey == provider or pe or clean_pw:
                data[addr_key] = pe.strip()
                if pw_key is not None:
                    data[pw_key] = clean_pw

        b_spec = core.get_provider_spec("proton_bridge")
        b_email, b_pw = self._provider_creds.get("proton_bridge", ("", ""))
        if provider == "proton_bridge" or b_email or b_pw or (self.env_data.get("SMTP_CA_CERT") or "").strip():
            data["SMTP_HOST"] = (self.var_smtp_host.get().strip() or b_spec.default_host) if provider == "proton_bridge" else (self.env_data.get("SMTP_HOST") or self.var_smtp_host.get().strip() or b_spec.default_host)
            data["SMTP_PORT"] = str(cfg.effective_smtp_port) if provider == "proton_bridge" else (self.env_data.get("SMTP_PORT") or str(b_spec.default_port))
            data["SMTP_SECURITY"] = cfg.effective_smtp_security if provider == "proton_bridge" else (self.env_data.get("SMTP_SECURITY") or b_spec.default_security)
            if (self.env_data.get("SMTP_CA_CERT") or "").strip():
                data["SMTP_CA_CERT"] = self.env_data["SMTP_CA_CERT"].strip()

        if cfg.outlook_client_id or provider == "outlook":
            data["OUTLOOK_CLIENT_ID"] = cfg.outlook_client_id
            data["OUTLOOK_TENANT"] = cfg.effective_outlook_tenant

        try:
            write_env_file(self.env_path, data)
        except OSError as exc:
            messagebox.showerror("Save Failed", f"Could not write {self.env_path}:\n{exc}", parent=self.root)
            return False

        self.env_data = read_env_dict(self.env_path)
        sync_env_to_environ(self.env_data)
        eff_addr = cfg.effective_email_address
        if not self.var_test_to.get().strip() or self.var_test_to.get().strip() == self._prev_gmail_for_test:
            self.var_test_to.set(eff_addr)
        self._prev_gmail_for_test = eff_addr
        self.var_sig_github.set(cfg.signature_github)
        self.var_sig_linkedin.set(cfg.signature_linkedin)
        self.var_sig_portfolio.set(cfg.signature_portfolio)
        self.var_send_min_delay.set(data["MIN_DELAY_SECONDS"])
        self.var_send_max_delay.set(data["MAX_DELAY_SECONDS"])
        self._sync_provider_ui()
        self._update_settings_resume_hint()
        self.refresh_all_indicators()
        self.update_live_preview()
        self._set_status(f"Saved settings to {self.env_path.name}", self.theme["success"])
        if show_toast:
            self._show_toast("✓ Settings saved", subtitle=f"Updated {self.env_path.name} locally.")
        return True

    def _toggle_password_visibility(self) -> None:
        showing = not self.var_show_password.get()
        self.var_show_password.set(showing)
        self.pw_entry.configure(show="" if showing else "•")
        self.btn_toggle_pw.set_text("Hide" if showing else "Show")

    def browse_resume(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self.root,
            title="Select Resume PDF",
            initialdir=str(self.base_dir),
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )
        if not chosen:
            return
        path = Path(chosen).resolve()
        try:
            self.var_resume_path.set(str(path.relative_to(self.base_dir)))
        except ValueError:
            self.var_resume_path.set(str(path))
        self.refresh_all_indicators()
        self.update_live_preview()

    def _load_template_pdf_map(self) -> dict[str, str]:
        if not self.template_pdf_map_path.is_file():
            return {}
        try:
            raw = json.loads(self.template_pdf_map_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): str(v) for k, v in raw.items()}
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    def _save_template_pdf_map(self) -> None:
        try:
            if not self.template_pdf_map:
                if self.template_pdf_map_path.exists():
                    self.template_pdf_map_path.unlink()
                return
            self.template_pdf_map_path.write_text(
                json.dumps(self.template_pdf_map, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            messagebox.showwarning("Could Not Save PDF Mapping", str(exc), parent=self.root)

    def _template_pdf_key(self, tpl_path: Path) -> str:
        resolved = tpl_path.resolve()
        try:
            return resolved.relative_to(self.base_dir).as_posix()
        except ValueError:
            return str(resolved)

    def set_template_pdf_override(self, tpl_path: Path, pdf_value: str | None) -> None:
        """Set a per-template PDF override (str path, '' for none, or None to use Settings default)."""
        key = self._template_pdf_key(tpl_path)
        if pdf_value is None:
            self.template_pdf_map.pop(key, None)
        else:
            self.template_pdf_map[key] = pdf_value.strip()
        self._save_template_pdf_map()
        self.refresh_all_indicators()
        self.update_live_preview()

    def _resolve_pdf_for_template(
        self,
        tpl_path: Path,
        *,
        respect_global_attach: bool = True,
    ) -> tuple[Path | None, str]:
        """Return (resolved_pdf_path_or_none, mode) where mode is 'off'|'none'|'custom'|'default'."""
        if respect_global_attach and not self.var_attach_resume.get():
            return None, "off"
        key = self._template_pdf_key(tpl_path)
        if key in self.template_pdf_map:
            raw = self.template_pdf_map[key].strip()
            if not raw:
                return None, "none"
            return core.resolve_path(raw, self.base_dir), "custom"
        raw_default = self.var_resume_path.get().strip()
        if not raw_default:
            return None, "default"
        return core.resolve_path(raw_default, self.base_dir), "default"

    def _show_template_pdf_menu(self) -> None:
        t = self.theme
        menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=t["surface"],
            fg=t["text"],
            activebackground=t["primary"],
            activeforeground="#FFFFFF",
            font=(self.ui_font, 8),
        )
        key = self._template_pdf_key(self.template_path)
        has_override = key in self.template_pdf_map
        def_name = Path(self.var_resume_path.get().strip()).name if self.var_resume_path.get().strip() else "None"
        menu.add_command(label="Choose custom PDF for this template…", command=self._browse_template_pdf)
        menu.add_command(
            label="No PDF for this template",
            command=lambda: (
                self.set_template_pdf_override(self.template_path, ""),
                self._show_toast("✓ Template PDF updated", subtitle=f"{self.template_path.name} → No PDF"),
            ),
        )
        menu.add_separator()
        menu.add_command(
            label=f"Use Settings default ({def_name})" + ("  ✓" if not has_override else ""),
            command=lambda: (
                self.set_template_pdf_override(self.template_path, None),
                self._show_toast("✓ Using default PDF", subtitle=f"{self.template_path.name} → {def_name}"),
            ),
        )
        w = self.btn_pv_change_pdf
        try:
            menu.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height() + 2)
        finally:
            menu.grab_release()

    def _browse_template_pdf(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self.root,
            title=f"Select PDF for {self.template_path.name}",
            initialdir=str(self.base_dir),
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )
        if not chosen:
            return
        path = Path(chosen).resolve()
        try:
            stored = str(path.relative_to(self.base_dir))
        except ValueError:
            stored = str(path)
        self.set_template_pdf_override(self.template_path, stored)
        self._show_toast("✓ Custom PDF assigned", subtitle=f"{self.template_path.name} → {path.name}")

    def _apply_followup_pdf_default(self, prev_path: Path | None, new_path: Path) -> None:
        """Auto-untick PDF attachment when switching to a Follow Up template; restore on return."""
        was_fup = prev_path is not None and core.is_followup_template_path(prev_path)
        now_fup = core.is_followup_template_path(new_path)
        key = self._template_pdf_key(new_path)
        has_custom_pdf = key in self.template_pdf_map and bool(self.template_pdf_map[key].strip())
        if now_fup and not was_fup and not has_custom_pdf:
            if self.var_attach_resume.get():
                self._attach_before_followup = True
                self._auto_unchecked_followup_pdf = True
                self.var_attach_resume.set(False)
        elif not now_fup and was_fup:
            if self._auto_unchecked_followup_pdf and self._attach_before_followup is True:
                self.var_attach_resume.set(True)
            self._auto_unchecked_followup_pdf = False
            self._attach_before_followup = None

    def open_active_template_pdf(self) -> None:
        path, mode = self._resolve_pdf_for_template(self.template_path, respect_global_attach=False)
        if mode == "none":
            messagebox.showinfo("No PDF for Template", f"{self.template_path.name} is set to send without a PDF attachment.\nUse 'PDF ▾' in Templates to change it.", parent=self.root)
            return
        if path is None:
            messagebox.showinfo("No Resume Configured", "Choose a PDF resume file in Settings first.", parent=self.root)
            return
        try:
            open_local_file(path)
            self._set_status(f"Opened {path.name}", self.theme["text_secondary"])
        except Exception as exc:
            messagebox.showerror("Could Not Open PDF", str(exc), parent=self.root)

    def open_resume_pdf(self) -> None:
        raw = self.var_resume_path.get().strip()
        if not raw:
            messagebox.showinfo("No Resume Configured", "Choose a PDF resume file in Settings first.", parent=self.root)
            return
        path = core.resolve_path(raw, self.base_dir)
        try:
            open_local_file(path)
            self._set_status(f"Opened {path.name}", self.theme["text_secondary"])
        except Exception as exc:
            messagebox.showerror("Could Not Open PDF", str(exc), parent=self.root)

    def _update_settings_resume_hint(self) -> None:
        t = self.theme
        raw = self.var_resume_path.get().strip()
        if not raw:
            self.settings_resume_hint.configure(text="No PDF path configured.", fg=t["warn"])
            self.btn_set_open_pdf.set_enabled(False)
            return
        path = core.resolve_path(raw, self.base_dir)
        max_bytes = core.get_provider_spec(self.var_provider.get()).max_attachment_bytes
        data, msg = core.validate_resume(path, required=False, max_bytes=max_bytes)
        self.settings_resume_hint.configure(text=msg, fg=t["success"] if data is not None else t["warn"])
        self.btn_set_open_pdf.set_enabled(path.is_file())

    def _update_settings_limit_hint(self) -> None:
        t = self.theme
        try:
            val = int(self.var_daily_limit.get().strip())
        except ValueError:
            self.settings_limit_hint.configure(text="Enter a positive whole number for Daily cap.", fg=t["danger"])
            return
        if val > 100:
            self.settings_limit_hint.configure(text="Warning: >100 cold emails/day increases spam-filter risk.", fg=t["warn"])
        else:
            self.settings_limit_hint.configure(
                text="Recommended: 20–40 emails/day with 25–60s random delays. Follow-up badge highlights non-replied sends after N days.",
                fg=t["text_muted"],
            )

    def _ensure_optional_column(self, canonical: str) -> str:
        if canonical not in self.csv_col_map:
            self.csv_fieldnames.append(canonical)
            self.csv_col_map[canonical] = canonical
            for r in self.csv_rows:
                r[canonical] = ""
        return self.csv_col_map[canonical]

    def reload_sent_log(self) -> None:
        today_str = dt.datetime.now().strftime("%Y-%m-%d")
        self.logged_sent_emails, self.sent_today, self.latest_sent_map = core.load_sent_log_details(self.log_path, today_str)

    def load_csv(self, *, silent_missing: bool = False) -> None:
        self.reload_sent_log()
        self.var_csv_path.set(str(self.csv_path))
        self.selected_send_indices.clear()
        if self.var_send_scope.get() == "selected":
            self.var_send_scope.set("all")
        try:
            fields, rows, col_map = core.load_recruiters_csv(self.csv_path)
            self.csv_fieldnames = fields
            self.csv_rows = rows
            self.csv_col_map = col_map
        except FileNotFoundError:
            self.csv_fieldnames = list(DEFAULT_COLUMNS)
            self.csv_rows = []
            self.csv_col_map = {c: c for c in self.csv_fieldnames}
            if not silent_missing:
                messagebox.showwarning("CSV Not Found", f"File not found:\n{self.csv_path}", parent=self.root)
        except Exception as exc:
            messagebox.showerror("CSV Error", str(exc), parent=self.root)
        self.refresh_all_indicators()

    def _reload_csv_action(self) -> None:
        if self.is_busy:
            return
        self.load_csv(silent_missing=False)
        self._set_status(f"Reloaded {self.csv_path.name}", self.theme["text_secondary"])

    def switch_csv_file(self) -> None:
        if self.is_busy:
            return
        chosen = filedialog.askopenfilename(
            parent=self.root,
            title="Select Recruiters CSV",
            initialdir=str(self.csv_path.parent),
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not chosen:
            return
        self.csv_path = Path(chosen).resolve()
        self.undo_stack.clear()
        self._refresh_undo_button()
        self.load_csv(silent_missing=False)
        self._set_status(f"Switched CSV to {self.csv_path.name}", self.theme["success"])

    def _save_csv_or_warn(self) -> bool:
        if core.save_recruiters_csv(self.csv_path, self.csv_fieldnames, self.csv_rows):
            return True
        messagebox.showwarning(
            "CSV File Locked",
            f"Could not write to {self.csv_path.name}.\n\nClose it in Excel (or another editor) and try again.",
            parent=self.root,
        )
        return False

    # --- Multiple Saved Templates ---
    def _refresh_template_selector(self) -> None:
        self.template_choices = list_available_templates(self.base_dir, self.template_path)
        labels = [lbl for lbl, _ in self.template_choices]
        self.tpl_combo.configure(values=labels)
        self.send_tpl_combo.configure(values=labels)

        active_res = self.template_path.resolve()
        matched_label = next((lbl for lbl, p in self.template_choices if p == active_res), labels[0] if labels else "")
        self._current_template_label = matched_label
        self.var_template_choice.set(matched_label)
        self.var_template_path.set(str(self.template_path))

        try:
            rel_hint = str(self.template_path.resolve().relative_to(self.base_dir))
        except ValueError:
            rel_hint = self.template_path.name
        self.tpl_file_hint.configure(text=rel_hint)

        is_in_templates_dir = self.template_path.resolve().parent == (self.base_dir / TEMPLATES_DIR_NAME).resolve()
        self.btn_del_tpl.set_enabled(is_in_templates_dir and self.template_path.is_file())

    def _on_template_selected(self, _event=None) -> None:
        if self.is_busy:
            self.var_template_choice.set(self._current_template_label)
            return
        chosen_label = self.var_template_choice.get()
        if chosen_label == self._current_template_label:
            return
        if not self._maybe_save_dirty_template(action_text="switching templates"):
            self.var_template_choice.set(self._current_template_label)
            return
        target = next((p for lbl, p in self.template_choices if lbl == chosen_label), None)
        if target is None:
            return
        prev_tpl = self.template_path
        self.template_path = target.resolve()
        self._apply_followup_pdf_default(prev_tpl, self.template_path)
        self._refresh_template_selector()
        self.load_template_into_editor(silent_missing=False)
        self.refresh_all_indicators()
        self._set_status(f"Switched template to {chosen_label}", self.theme["text_secondary"])

    def switch_template_file(self) -> None:
        if self.is_busy:
            return
        if not self._maybe_save_dirty_template(action_text="switching templates"):
            return
        chosen = filedialog.askopenfilename(
            parent=self.root,
            title="Select Email Template",
            initialdir=str(self.template_path.parent),
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not chosen:
            return
        prev_tpl = self.template_path
        self.template_path = Path(chosen).resolve()
        self._apply_followup_pdf_default(prev_tpl, self.template_path)
        self._refresh_template_selector()
        self.load_template_into_editor(silent_missing=False)
        self.refresh_all_indicators()
        self._set_status(f"Switched template to {self.template_path.name}", self.theme["success"])

    def create_new_template(self) -> None:
        if self.is_busy:
            return
        if not self._maybe_save_dirty_template(action_text="creating a new template"):
            return
        dlg = TemplateNameDialog(
            self.root,
            self.ui_font,
            self.theme,
            self.dpi_scale,
            title="New Email Template",
            subtitle="Saved inside the templates/ folder as a .txt file.",
            initial="Summer Internship",
        )
        self.root.wait_window(dlg)
        if not dlg.result:
            return
        tpl_dir = self.base_dir / TEMPLATES_DIR_NAME
        tpl_dir.mkdir(parents=True, exist_ok=True)
        new_path = (tpl_dir / f"{dlg.result}.txt").resolve()
        if new_path.exists():
            messagebox.showerror("Already Exists", f"A template named {new_path.name} already exists.", parent=self.root)
            return
        starter = (
            "Subject: [[Quick question about|Reaching out about]] {role} at {company}\n\n"
            "[[{greeting}|Hi|Hello]] {first_name},\n\n"
            "I've been looking into {company} and wanted to reach out directly. "
            "I'm currently exploring {role} and wondered if your team has anything open.\n\n"
            "I've attached my resume in case it's helpful.\n\n"
            "[[Thanks for your time,|Best regards,]]\n{signature}\n"
        )
        new_path.write_text(starter, encoding="utf-8")
        self.template_path = new_path
        self._refresh_template_selector()
        self.load_template_into_editor(silent_missing=False)
        self.refresh_send_summary()
        self._set_status(f"Created template templates/{new_path.name}", self.theme["success"])

    def duplicate_template(self) -> None:
        if self.is_busy:
            return
        subject, body = self._get_editor_template()
        if not subject or not body.strip():
            messagebox.showerror("Incomplete Template", "Enter a Subject and Body before saving as a new template.", parent=self.root)
            return
        dlg = TemplateNameDialog(
            self.root,
            self.ui_font,
            self.theme,
            self.dpi_scale,
            title="Save Template As",
            subtitle="Saves a copy of the current editor contents inside templates/.",
            initial=f"{self.template_path.stem}_copy",
        )
        self.root.wait_window(dlg)
        if not dlg.result:
            return
        tpl_dir = self.base_dir / TEMPLATES_DIR_NAME
        tpl_dir.mkdir(parents=True, exist_ok=True)
        new_path = (tpl_dir / f"{dlg.result}.txt").resolve()
        if new_path.exists():
            if not messagebox.askyesno("Overwrite?", f"Overwrite existing template {new_path.name}?", parent=self.root):
                return
        prev_path = self.template_path
        self.template_path = new_path
        if self.save_template():
            self._refresh_template_selector()
            self.refresh_send_summary()
        else:
            self.template_path = prev_path

    def delete_active_template(self) -> None:
        if self.is_busy:
            return
        tpl_dir = (self.base_dir / TEMPLATES_DIR_NAME).resolve()
        if self.template_path.resolve().parent != tpl_dir:
            messagebox.showinfo("Protected Template", "The default email_template.txt cannot be deleted here.", parent=self.root)
            return
        if not messagebox.askyesno("Delete Template", f"Delete {self.template_path.name}?", parent=self.root):
            return
        try:
            self.template_path.unlink()
        except OSError as exc:
            messagebox.showerror("Delete Failed", str(exc), parent=self.root)
            return
        self.template_path = (self.base_dir / core.DEFAULT_TEMPLATE).resolve()
        self._refresh_template_selector()
        self.load_template_into_editor(silent_missing=True)
        self.refresh_send_summary()
        self._set_status("Deleted template and switched back to Default.", self.theme["text_secondary"])

    def load_template_into_editor(self, *, silent_missing: bool = False) -> None:
        self.var_template_path.set(str(self.template_path))
        self._loading_template = True
        try:
            subject, body = core.load_template(self.template_path)
        except FileNotFoundError:
            subject = "Interest in {role} at {company}"
            body = (
                "{greeting} {name},\n\n"
                "I'm interested in {company} and was wondering if you currently have any {role} available.\n\n"
                "I've attached my resume for your review.\n\n"
                "Thank you,\n{sender_name}\n"
            )
            if not silent_missing:
                messagebox.showwarning("Template Not Found", f"File not found:\n{self.template_path}", parent=self.root)
        except ValueError as exc:
            subject, body = "", ""
            messagebox.showerror("Template Error", str(exc), parent=self.root)
        finally:
            self.var_subject.set(subject)
            self.body_text.delete("1.0", "end")
            self.body_text.insert("1.0", body.rstrip("\n"))
            self.template_dirty = False
            self.tpl_dirty_lbl.configure(text="")
            self._loading_template = False

        self._populate_preview_selector()
        self.update_live_preview()
        self._update_unsaved_banner()

    def _get_editor_template(self) -> tuple[str, str]:
        return self.var_subject.get().strip(), self.body_text.get("1.0", "end-1c").rstrip() + "\n"

    def save_template(self) -> bool:
        subject, body = self._get_editor_template()
        if not subject:
            messagebox.showerror("Empty Subject", "Please enter a Subject line before saving.", parent=self.root)
            return False
        if core.has_header_newline(subject):
            messagebox.showerror("Invalid Subject", "Subject line cannot contain newlines.", parent=self.root)
            return False
        if not body.strip():
            messagebox.showerror("Empty Body", "Please enter an email message body before saving.", parent=self.root)
            return False
        try:
            core.validate_template_syntax(subject, body)
        except ValueError as exc:
            messagebox.showerror("Template Syntax Error", str(exc), parent=self.root)
            return False

        try:
            self.template_path.write_text(f"Subject: {subject}\n\n{body}", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Save Failed", f"Could not write {self.template_path}:\n{exc}", parent=self.root)
            return False

        self.template_dirty = False
        self.tpl_dirty_lbl.configure(text="")
        self._update_unsaved_banner()
        self.refresh_send_summary()
        self._set_status(f"Saved template to {self.template_path.name}", self.theme["success"])
        return True

    def _on_template_modified(self) -> None:
        if self._loading_template:
            return
        self.template_dirty = True
        self.tpl_dirty_lbl.configure(text="● Unsaved changes")
        self._update_unsaved_banner()
        self.update_live_preview()

    def _update_unsaved_banner(self) -> None:
        if self.template_dirty:
            if not self.send_unsaved_banner.winfo_manager():
                self.send_unsaved_banner.pack(fill="x", pady=(0, self._s(10)), before=self.send_metrics_frame)
        else:
            self.send_unsaved_banner.pack_forget()

    def _remember_tpl_focus(self, widget: tk.Widget) -> None:
        self._last_template_widget = widget

    def _insert_placeholder(self, token: str) -> None:
        target = self._last_template_widget or self.body_text
        if target is self.subject_entry:
            pos = self.subject_entry.index(tk.INSERT)
            self.subject_entry.insert(pos, token)
            self.subject_entry.focus_set()
        else:
            self.body_text.insert(tk.INSERT, token)
            self.body_text.focus_set()
        self._on_template_modified()

    def _selected_greeting_override(self) -> str | None:
        choice = self.var_greeting.get().strip()
        return None if (not choice or choice == GREETING_OPTIONS[0]) else choice

    # =========================================================================
    # CLASSIFICATION, SORTING & TABLE INTERACTIONS
    # =========================================================================
    def _effective_sent_at(self, row: dict[str, str]) -> str:
        c = self.csv_col_map
        val = row[c["sent_at"]].strip()
        if val:
            return val
        email_lower = row[c["email"]].strip().lower()
        return self.latest_sent_map.get(email_lower, "")

    def _row_status_info(self, idx: int, seen_emails: set[str]) -> tuple[str, str, str, str]:
        """Return (filter_bucket, display_badge, tree_tag, effective_sent_at)."""
        row = self.csv_rows[idx]
        c = self.csv_col_map
        name = row[c["name"]].strip()
        email = row[c["email"]].strip()
        company = row[c["company"]].strip()
        status = row[c["status"]].strip().lower()
        email_lower = email.lower()
        eff_sent_at = self._effective_sent_at(row)
        fup_days = self._safe_followup_days()

        if status == "replied":
            return "Replied", "★ Replied", "replied", eff_sent_at

        in_log = (not self.var_ignore_log.get()) and (email_lower in self.logged_sent_emails)
        if status == "sent" or in_log:
            elapsed = core.days_since_sent(eff_sent_at)
            if elapsed is not None and elapsed >= fup_days:
                return "Follow-up", f"Follow up ({elapsed}d)", "followup", eff_sent_at
            badge = "✓ Sent" if status == "sent" else "✓ Sent (log)"
            return "Sent", badge, "sent", eff_sent_at

        if status == "skip":
            return "Skipped", "Skipped", "skip", eff_sent_at
        if not name:
            return "Issues", "Missing name", "issue", eff_sent_at
        if not company:
            return "Issues", "Missing company", "issue", eff_sent_at
        if not email:
            return "Missing Email", "Missing email", "issue", eff_sent_at
        if not core.is_valid_email(email):
            return "Issues", "Invalid email", "issue", eff_sent_at
        if core.is_placeholder_email(email):
            return "Issues", "Example email", "issue", eff_sent_at
        if email_lower in seen_emails:
            return "Issues", "Duplicate", "issue", eff_sent_at
        seen_emails.add(email_lower)
        if status == "failed":
            return "Failed", "Failed (retry)", "failed", eff_sent_at
        return "Ready", "Ready", "ready", eff_sent_at

    def sort_by_column(self, col: str) -> None:
        if self.sort_col == col:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_col = col
            self.sort_reverse = False
        self._update_sort_headings()
        self.refresh_recruiter_table()

    def _update_sort_headings(self) -> None:
        for col, base_title in self._table_col_titles.items():
            if col == self.sort_col:
                arrow = " ↓" if self.sort_reverse else " ↑"
                self.rec_tree.heading(col, text=f"{base_title}{arrow}")
            else:
                self.rec_tree.heading(col, text=base_title)

    def refresh_recruiter_table(self) -> None:
        selected = set(self.rec_tree.selection())
        self.rec_tree.delete(*self.rec_tree.get_children())

        query = self.var_search.get().strip().lower()
        bucket_filter = self.var_status_filter.get()
        audience_filter = self.var_audience.get()
        hide_sent = self.var_hide_sent.get()
        c = self.csv_col_map
        title_col = c.get("title")
        role_col = c.get("role")
        li_col = c.get("linkedin")
        notes_col = c.get("notes")
        default_role = self.var_default_role.get().strip() or core.DEFAULT_ROLE_FALLBACK

        counts = {k: 0 for k in FILTER_OPTIONS if k != "All"}
        aud_counts = {"all": 0, "recruiters": 0, "founders": 0}
        total_in_aud = 0
        seen_emails: set[str] = set()
        display_entries: list[dict] = []

        for idx, row in enumerate(self.csv_rows):
            if not any(v.strip() for v in row.values()):
                continue
            bucket, badge, tag, eff_sent_at = self._row_status_info(idx, seen_emails)
            title = row[title_col].strip() if title_col else ""
            is_founder = is_founder_or_eng_title(title)

            aud_counts["all"] += 1
            if is_founder:
                aud_counts["founders"] += 1
            else:
                aud_counts["recruiters"] += 1

            if audience_filter == "founders" and not is_founder:
                continue
            if audience_filter == "recruiters" and is_founder:
                continue

            total_in_aud += 1
            counts[bucket] += 1

            if hide_sent and bucket == "Sent" and bucket_filter != "Sent":
                continue
            if bucket_filter != "All" and bucket != bucket_filter:
                continue

            name = row[c["name"]].strip()
            email = row[c["email"]].strip()
            company = row[c["company"]].strip()
            raw_role = row[role_col].strip() if role_col else ""
            role_disp = raw_role or f"({default_role})"
            li_url = row[li_col].strip() if li_col else ""
            li_disp = "↗ Open" if li_url else ""
            notes = row[notes_col].strip() if notes_col else ""
            sent_disp = eff_sent_at[:16] if len(eff_sent_at) >= 16 else eff_sent_at

            if query and query not in f"{name} {email} {company} {title} {raw_role} {badge} {notes}".lower():
                continue

            display_entries.append(
                {
                    "idx": idx,
                    "values": (name, email, company, title, role_disp, badge, sent_disp, li_disp, notes),
                    "tag": tag,
                    "sort": {
                        "name": name.lower(),
                        "email": email.lower(),
                        "company": company.lower(),
                        "title": title.lower(),
                        "role": (raw_role or default_role).lower(),
                        "status": (STATUS_SORT_ORDER.get(bucket, 99), badge.lower()),
                        "sent_at": eff_sent_at,
                        "linkedin": 0 if li_url else 1,
                        "notes": notes.lower(),
                    },
                }
            )

        if self.sort_col:
            display_entries.sort(key=lambda e: e["sort"][self.sort_col], reverse=self.sort_reverse)

        for entry in display_entries:
            iid = str(entry["idx"])
            self.rec_tree.insert("", "end", iid=iid, values=entry["values"], tags=(entry["tag"],))
            if iid in selected:
                self.rec_tree.selection_add(iid)

        # Update live filter pills & audience toggle buttons
        for key, label in PRIMARY_FILTER_PILLS:
            btn = self.filter_pills.get(key)
            if btn is not None:
                n = total_in_aud if key == "All" else counts[key]
                btn.set_text(f"{label} ({n})")
                btn.set_variant("chip" if bucket_filter == key else "secondary")
        for key, label in OPTIONAL_FILTER_PILLS:
            btn = self.filter_pills.get(key)
            if btn is not None:
                n = counts[key]
                btn.set_text(f"{label} ({n})")
                btn.set_variant("chip" if bucket_filter == key else "secondary")
                should_show = n > 0 or bucket_filter == key
                if should_show and not btn.winfo_manager():
                    btn.pack(side="left", padx=(0, self._s(4)))
                elif not should_show and btn.winfo_manager():
                    btn.pack_forget()

        for aud_key, aud_label in AUDIENCE_OPTIONS:
            abtn = self.audience_pills.get(aud_key)
            if abtn is not None:
                abtn.set_text(f"{aud_label} ({aud_counts[aud_key]})")
                abtn.set_variant("primary" if audience_filter == aud_key else "secondary")

        ready_total = counts["Ready"] + counts["Failed"]
        parts = [
            f"Showing {len(display_entries)} of {total_in_aud}",
            f"{ready_total} ready",
            f"{counts['Sent']} sent",
            f"{counts['Follow-up']} follow-up",
            f"{counts['Replied']} replied",
        ]
        if counts["Missing Email"]:
            parts.append(f"{counts['Missing Email']} missing email")
        if counts["Skipped"]:
            parts.append(f"{counts['Skipped']} skipped")
        if counts["Failed"]:
            parts.append(f"{counts['Failed']} failed")
        if counts["Issues"]:
            parts.append(f"{counts['Issues']} issues")
        self.rec_summary_lbl.configure(text="  ·  ".join(parts))
        self._update_selection_bar()

    def _select_all_visible_rows(self, _event=None) -> str:
        children = self.rec_tree.get_children()
        if children:
            self.rec_tree.selection_set(children)
            self._update_selection_bar()
        return "break"

    def clear_table_selection(self) -> None:
        if hasattr(self, "rec_tree") and self.rec_tree.selection():
            self.rec_tree.selection_remove(*self.rec_tree.selection())
            self._update_selection_bar()

    def _update_selection_bar(self) -> None:
        sel = self._selected_row_indices()
        if sel:
            self.rec_sel_lbl.configure(text=f"{len(sel)} selected")
            self.btn_send_selected.set_text(f"Send Selected ({len(sel)}) →")
            self.btn_send_selected.set_enabled(not self.is_busy)
            if not self.btn_clear_table_sel.winfo_manager():
                self.btn_clear_table_sel.pack(side="right", padx=(0, self._s(6)), before=self.rec_sel_lbl)
        else:
            self.rec_sel_lbl.configure(text="")
            self.btn_send_selected.set_text("Send Selected →")
            self.btn_send_selected.set_enabled(False)
            self.btn_clear_table_sel.pack_forget()

    def _linkedin_col_id(self) -> str:
        # Columns are 1-indexed as '#1', '#2', ...
        cols = list(self._table_col_titles.keys())
        return f"#{cols.index('linkedin') + 1}"

    def _row_linkedin_url(self, idx: int) -> str:
        li_col = self.csv_col_map.get("linkedin")
        if not li_col or idx < 0 or idx >= len(self.csv_rows):
            return ""
        return self.csv_rows[idx][li_col].strip()

    def _on_tree_motion(self, event: tk.Event) -> None:
        region = self.rec_tree.identify("region", event.x, event.y)
        if region == "cell" and self.rec_tree.identify_column(event.x) == self._linkedin_col_id():
            iid = self.rec_tree.identify_row(event.y)
            if iid and self._row_linkedin_url(int(iid)):
                self.rec_tree.configure(cursor="hand2")
                return
        self.rec_tree.configure(cursor="")

    def _on_tree_click(self, event: tk.Event) -> None:
        region = self.rec_tree.identify("region", event.x, event.y)
        iid = self.rec_tree.identify_row(event.y)
        if not iid and region not in ("heading", "separator"):
            self.clear_table_selection()
            return
        if region == "cell" and self.rec_tree.identify_column(event.x) == self._linkedin_col_id():
            if iid:
                url = self._row_linkedin_url(int(iid))
                if url:
                    self._open_url_safe(url)

    def _on_tree_double_click(self, event: tk.Event) -> None:
        region = self.rec_tree.identify("region", event.x, event.y)
        if region != "cell":
            return
        if self.rec_tree.identify_column(event.x) == self._linkedin_col_id():
            return
        self.edit_selected_recruiter()

    def _on_tree_right_click(self, event: tk.Event) -> None:
        iid = self.rec_tree.identify_row(event.y)
        if not iid:
            self.clear_table_selection()
            return
        if iid not in self.rec_tree.selection():
            self.rec_tree.selection_set(iid)
        has_li = any(bool(self._row_linkedin_url(i)) for i in self._selected_row_indices())
        self.rec_menu.entryconfigure("Open LinkedIn Profile ↗", state="normal" if has_li else "disabled")
        try:
            self.rec_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.rec_menu.grab_release()

    def _open_url_safe(self, raw_url: str) -> None:
        try:
            url = normalize_http_url(raw_url)
            if url:
                webbrowser.open(url)
                self._set_status(f"Opened {url}", self.theme["text_secondary"])
        except ValueError as exc:
            messagebox.showerror("Invalid URL", str(exc), parent=self.root)

    def open_selected_linkedin(self) -> None:
        for idx in self._selected_row_indices():
            url = self._row_linkedin_url(idx)
            if url:
                self._open_url_safe(url)
                return

    def send_selected_from_table(self) -> None:
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            return
        self.selected_send_indices = set(indices)
        self.var_send_scope.set("selected")
        # If user selected follow-up/sent rows, keep resend opt-in visible (unchecked by default for safety)
        self.show_view("send")
        self._set_status(f"Targeted {len(indices)} selected recruiter(s) for sending.", self.theme["primary"])

    def clear_selected_scope(self) -> None:
        self.selected_send_indices.clear()
        self.var_send_scope.set("all")
        self.var_allow_followup_resend.set(False)
        self.refresh_send_summary()

    # =========================================================================
    # TARGET ELIGIBILITY & INDICATORS
    # =========================================================================
    def _compute_send_targets(self) -> tuple[list[core.RecruiterRow], list[tuple[int, str, str]], set[str]]:
        """Return (eligible_rows, skipped_rows, followup_lowercase_emails) honoring current send scope."""
        default_role = self.var_default_role.get().strip() or core.DEFAULT_ROLE_FALLBACK
        scope = self.var_send_scope.get()

        if scope != "selected":
            pending, skipped = core.classify_rows(
                self.csv_rows,
                self.csv_col_map,
                self.logged_sent_emails,
                default_role,
                ignore_log=self.var_ignore_log.get(),
                allow_example_domains=False,
            )
            return pending, skipped, set()

        # Selected-only mode
        allow_resend = self.var_allow_followup_resend.get()
        c = self.csv_col_map
        title_col = c.get("title")
        role_col = c.get("role")
        pending: list[core.RecruiterRow] = []
        skipped: list[tuple[int, str, str]] = []
        followup_emails: set[str] = set()
        seen: set[str] = set()

        for idx in sorted(self.selected_send_indices):
            if idx < 0 or idx >= len(self.csv_rows):
                continue
            row = self.csv_rows[idx]
            csv_line = idx + 2
            name = row[c["name"]].strip()
            email = row[c["email"]].strip()
            company = row[c["company"]].strip()
            title = row[title_col].strip() if title_col else ""
            role = (row[role_col].strip() if role_col else "") or default_role
            status = row[c["status"]].strip()
            status_lower = status.lower()
            email_lower = email.lower()
            label = email or name or f"row {csv_line}"

            if status_lower == "replied":
                skipped.append((csv_line, label, "already marked 'replied'"))
                continue
            if status_lower == "skip":
                skipped.append((csv_line, label, "marked 'skip' (un-skip in Recruiters to send)"))
                continue
            if not name or not company or not core.is_valid_email(email):
                skipped.append((csv_line, label, "incomplete or invalid row"))
                continue
            if core.is_placeholder_email(email):
                skipped.append((csv_line, label, "placeholder example domain"))
                continue
            if core.has_header_newline(name) or core.has_header_newline(company) or core.has_header_newline(role):
                skipped.append((csv_line, label, "unexpected newline in field"))
                continue
            already_sent = (status_lower == "sent") or (
                not self.var_ignore_log.get() and email_lower in self.logged_sent_emails
            )
            if already_sent and not allow_resend:
                skipped.append((csv_line, label, "already sent (check follow-up box to resend)"))
                continue
            if email_lower in seen:
                skipped.append((csv_line, label, "duplicate email in selection"))
                continue
            seen.add(email_lower)
            if already_sent:
                followup_emails.add(email_lower)
            pending.append(
                core.RecruiterRow(
                    row_index=idx,
                    csv_line=csv_line,
                    name=name,
                    email=email,
                    company=company,
                    role=role,
                    status=status,
                    sent_at=row[c["sent_at"]].strip(),
                    title=title,
                )
            )
        return pending, skipped, followup_emails

    def _due_followup_indices(self) -> list[int]:
        seen: set[str] = set()
        indices: list[int] = []
        for idx, row in enumerate(self.csv_rows):
            if not any(v.strip() for v in row.values()):
                continue
            bucket, *_ = self._row_status_info(idx, seen)
            if bucket == "Follow-up":
                indices.append(idx)
        return indices

    def _count_followup_due(self) -> int:
        return len(self._due_followup_indices())

    def _find_followup_template_path(self) -> Path | None:
        preferred = (self.base_dir / TEMPLATES_DIR_NAME / "follow_up.txt").resolve()
        if preferred.is_file():
            return preferred
        tpl_dir = self.base_dir / TEMPLATES_DIR_NAME
        if tpl_dir.is_dir():
            for p in sorted(tpl_dir.glob("*.txt")):
                if core.is_followup_template_path(p):
                    return p.resolve()
        return None

    def queue_due_followups(self) -> int:
        """1-click: select all due follow-ups, load Follow Up template, and skip PDF attach."""
        if self.is_busy:
            return 0
        due = self._due_followup_indices()
        if not due:
            self._show_toast("No follow-ups due", subtitle="No unanswered sent contacts have passed your follow-up window.", kind="warn")
            return 0

        fup_tpl = self._find_followup_template_path()
        switched_tpl = False
        if fup_tpl is not None and fup_tpl != self.template_path.resolve():
            if not self._maybe_save_dirty_template(action_text="switching to Follow Up template"):
                return 0
            prev_tpl = self.template_path
            self.template_path = fup_tpl
            self._apply_followup_pdf_default(prev_tpl, fup_tpl)
            self._refresh_template_selector()
            self.load_template_into_editor(silent_missing=False)
            switched_tpl = True
        elif self.var_attach_resume.get():
            self._attach_before_followup = True
            self._auto_unchecked_followup_pdf = True
            self.var_attach_resume.set(False)

        self.selected_send_indices = set(due)
        self.var_send_scope.set("selected")
        self.var_allow_followup_resend.set(True)
        self.refresh_all_indicators()
        self.update_live_preview()
        self.show_view("send")
        extra = " · Follow Up template loaded" if switched_tpl else ""
        self._show_toast(
            f"✓ Queued {len(due)} due follow-up(s)",
            subtitle=f"PDF attach auto-unchecked{extra}.",
        )
        self._set_status(f"Queued {len(due)} due follow-up(s) in Send view (PDF unchecked).", self.theme["success"])
        return len(due)

    def refresh_all_indicators(self) -> None:
        t = self.theme
        self.reload_sent_log()
        self.selected_send_indices = {i for i in self.selected_send_indices if 0 <= i < len(self.csv_rows)}
        if not self.selected_send_indices and self.var_send_scope.get() == "selected":
            self.var_send_scope.set("all")
            self.var_allow_followup_resend.set(False)
        self.refresh_recruiter_table()

        default_role = self.var_default_role.get().strip() or core.DEFAULT_ROLE_FALLBACK
        pending_all, _ = core.classify_rows(
            self.csv_rows,
            self.csv_col_map,
            self.logged_sent_emails,
            default_role,
            ignore_log=self.var_ignore_log.get(),
            allow_example_domains=False,
        )
        followup_due = self._count_followup_due()
        daily_limit = self._safe_daily_limit()

        # Active email provider pill (keeps self.pill_gmail attr name for compatibility)
        spec = core.get_provider_spec(self.var_provider.get())
        creds_ok, disp_addr, _ = self._credentials_ready_summary()
        if creds_ok:
            short = disp_addr if len(disp_addr) <= 22 else f"{disp_addr[:19]}…"
            self.pill_gmail.configure(text=f"{spec.pill_prefix}: {short}", bg=t["success_bg"], fg=t["success"])
        else:
            needed = "Sign in needed" if spec.key == "outlook" else "Setup needed"
            self.pill_gmail.configure(text=f"{spec.pill_prefix}: {needed}", bg=t["warn_bg"], fg=t["warn"])

        # Resume pill
        raw_res = self.var_resume_path.get().strip()
        pdf_exists = False
        if not raw_res:
            self.pill_resume.configure(text="PDF: None", bg=t["neutral_bg"], fg=t["text_muted"])
        else:
            rp = core.resolve_path(raw_res, self.base_dir)
            pdf_exists = rp.is_file()
            data, _ = core.validate_resume(rp, required=False, max_bytes=spec.max_attachment_bytes)
            if data is not None:
                self.pill_resume.configure(text=f"PDF: {rp.name}", bg=t["success_bg"], fg=t["success"])
            elif pdf_exists:
                self.pill_resume.configure(text="PDF over limit", bg=t["warn_bg"], fg=t["warn"])
            else:
                self.pill_resume.configure(text="PDF missing", bg=t["warn_bg"], fg=t["warn"])

        active_pdf, _ = self._resolve_pdf_for_template(self.template_path, respect_global_attach=False)
        active_pdf_exists = active_pdf is not None and active_pdf.is_file()
        self.btn_pv_open_pdf.set_enabled(active_pdf_exists)
        self.btn_send_open_pdf.set_enabled(active_pdf_exists)
        self.btn_set_open_pdf.set_enabled(pdf_exists)

        self.pill_pending.configure(
            text=f"Ready: {len(pending_all)}",
            bg=t["primary_soft"] if pending_all else t["neutral_bg"],
            fg=t["primary"] if pending_all else t["text_muted"],
        )

        if followup_due > 0:
            self.pill_followup.configure(text=f"Follow-up: {followup_due}", bg=t["followup_bg"], fg=t["followup"])
            if hasattr(self, "btn_queue_followups_rec"):
                self.btn_queue_followups_rec.set_text(f"Queue Follow-ups ({followup_due}) →")
                self.btn_queue_followups_rec.set_enabled(not self.is_busy)
                if not self.btn_queue_followups_rec.winfo_manager():
                    self.btn_queue_followups_rec.pack(side="right", padx=(0, self._s(6)), before=self.btn_send_selected)
            if hasattr(self, "btn_queue_followups_send"):
                self.btn_queue_followups_send.set_text(f"Queue Follow-ups ({followup_due})")
                self.btn_queue_followups_send.set_enabled(not self.is_busy)
                if not self.btn_queue_followups_send.winfo_manager():
                    self.btn_queue_followups_send.pack(side="left", padx=(self._s(8), 0))
        else:
            self.pill_followup.configure(text="Follow-up: 0", bg=t["neutral_bg"], fg=t["text_muted"])
            if hasattr(self, "btn_queue_followups_rec") and self.btn_queue_followups_rec.winfo_manager():
                self.btn_queue_followups_rec.pack_forget()
            if hasattr(self, "btn_queue_followups_send") and self.btn_queue_followups_send.winfo_manager():
                self.btn_queue_followups_send.pack_forget()

        ratio = self.sent_today / daily_limit if daily_limit else 1.0
        if self.sent_today >= daily_limit:
            bg, fg = t["danger_bg"], t["danger"]
        elif ratio >= 0.8:
            bg, fg = t["warn_bg"], t["warn"]
        else:
            bg, fg = t["neutral_bg"], t["text_secondary"]
        self.pill_today.configure(text=f"Today: {self.sent_today} / {daily_limit}", bg=bg, fg=fg)

        self.greeting_hint_lbl.configure(text=f"Auto greeting right now: \"{core.get_greeting()}\"")
        self._populate_preview_selector()
        self.refresh_send_summary()

    def _periodic_greeting_refresh(self) -> None:
        if self._destroyed:
            return
        self.greeting_hint_lbl.configure(text=f"Auto greeting right now: \"{core.get_greeting()}\"")
        if self.active_view == "template":
            self.update_live_preview()
        self._greeting_after_id = self.root.after(60_000, self._periodic_greeting_refresh)

    def _populate_preview_selector(self) -> None:
        prev_choice = self.var_preview_choice.get()
        c = self.csv_col_map
        options: list[str] = []
        self.preview_indices = []
        seen: set[str] = set()
        for idx, row in enumerate(self.csv_rows):
            if not any(v.strip() for v in row.values()):
                continue
            bucket, badge, *_ = self._row_status_info(idx, seen)
            name = row[c["name"]].strip() or "(No name)"
            company = row[c["company"]].strip() or "(No company)"
            email = row[c["email"]].strip()
            suffix = f"  [{badge}]" if bucket in ("Sent", "Replied", "Follow-up") else ""
            options.append(f"{name} — {company} <{email}>{suffix}")
            self.preview_indices.append(idx)

        if not options:
            options = ["Sample: Alex — Acme Corp <alex@example.com>"]
            self.preview_indices = [-1]

        self.preview_combo.configure(values=options)
        self.var_preview_choice.set(prev_choice if prev_choice in options else options[0])

    def _step_preview(self, delta: int) -> None:
        values = list(self.preview_combo.cget("values"))
        if len(values) <= 1:
            return
        try:
            cur = values.index(self.var_preview_choice.get())
        except ValueError:
            cur = 0
        self.var_preview_choice.set(values[(cur + delta) % len(values)])
        self.update_live_preview()

    def _shuffle_preview_variant(self) -> None:
        self.preview_variant_seed += 1
        self.update_live_preview()

    def _selected_preview_recruiter(self) -> tuple[str, str, str, str, str]:
        """Return (name, email, company, role, title) for the active preview row."""
        default_role = self.var_default_role.get().strip() or core.DEFAULT_ROLE_FALLBACK
        values = list(self.preview_combo.cget("values"))
        try:
            pos = values.index(self.var_preview_choice.get())
            idx = self.preview_indices[pos]
        except (ValueError, IndexError):
            idx = -1
        if idx < 0 or idx >= len(self.csv_rows):
            return "Alex Taylor", "alex@example.com", "Acme Corp", default_role, "Technical Recruiter"
        row = self.csv_rows[idx]
        c = self.csv_col_map
        role_col = c.get("role")
        title_col = c.get("title")
        return (
            row[c["name"]].strip() or "(Missing name)",
            row[c["email"]].strip() or "(Missing email)",
            row[c["company"]].strip() or "(Missing company)",
            (row[role_col].strip() if role_col else "") or default_role,
            row[title_col].strip() if title_col else "",
        )

    def update_live_preview(self) -> None:
        t = self.theme
        name, email, company, role, title = self._selected_preview_recruiter()
        sender_name = self.var_sender_name.get().strip() or "Your Name"
        spec = core.get_provider_spec(self.var_provider.get())
        _, disp_addr, _ = self._credentials_ready_summary()
        sender_email = disp_addr or spec.placeholder_email
        greeting = core.get_greeting(override=self._selected_greeting_override())
        subject_tpl, body_tpl = self._get_editor_template()

        self.pv_from_lbl.configure(text=f"{sender_name} <{sender_email}>")
        to_suffix = "  (example domain — skipped in live send)" if core.is_placeholder_email(email) else ""
        typo_pv = core.check_email_typo(email)
        if typo_pv and not to_suffix:
            to_suffix = "  ⚠ possible typo"
        self.pv_to_lbl.configure(text=f"{name} <{email}>{to_suffix}", fg=t["warn"] if to_suffix else t["text"])

        tpl_pdf, pdf_mode = self._resolve_pdf_for_template(self.template_path, respect_global_attach=True)
        self._preview_will_attach = False
        if pdf_mode == "off":
            fup_hint = " (auto-skipped for Follow Up)" if core.is_followup_template_path(self.template_path) else " (unchecked in Send view)"
            self.pv_att_lbl.configure(text=f"Disabled{fup_hint}", fg=t["text_muted"])
        elif pdf_mode == "none":
            self.pv_att_lbl.configure(text="None (custom override for this template)", fg=t["text_muted"])
        elif tpl_pdf is None:
            self.pv_att_lbl.configure(text="None configured (set in Settings)", fg=t["warn"])
        else:
            data, msg = core.validate_resume(tpl_pdf, required=False, max_bytes=spec.max_attachment_bytes)
            tag = " [custom]" if pdf_mode == "custom" else ""
            self.pv_att_lbl.configure(text=f"{msg}{tag}", fg=t["success"] if data is not None else t["warn"])
            self._preview_will_attach = data is not None

        rng = random.Random(f"{name}|{company}|{self.preview_variant_seed}")
        subj = ""
        try:
            subj, body = core.render_email(
                subject_tpl,
                body_tpl,
                greeting=greeting,
                name=name,
                company=company,
                role=role,
                sender_name=sender_name,
                title=title,
                signature=self._current_signature(),
                rng=rng,
            )
            self.preview_err_banner.pack_forget()
            self.pv_subj_lbl.configure(text=subj or "(Empty subject)", fg=t["text"] if subj else t["danger"])
            rendered = body.rstrip("\n")
        except ValueError as exc:
            self.preview_err_banner.configure(text=f"Template error: {exc}")
            if not self.preview_err_banner.winfo_manager():
                self.preview_err_banner.pack(fill="x", pady=(0, self._s(8)), before=self.preview_meta_frame)
            self.pv_subj_lbl.configure(text="(Fix template error above)", fg=t["danger"])
            rendered = ""

        self.preview_text.configure(state="normal")
        self.preview_text.delete("1.0", "end")
        self.preview_text.insert("1.0", rendered)
        self.preview_text.configure(state="disabled")
        self._update_quality_bar(subj, rendered)

    def _update_quality_bar(self, subject: str, body: str) -> None:
        t = self.theme
        if not body.strip():
            self.quality_lbl.configure(text="Fix template to see readability & UK/US check.", fg=t["text_muted"])
            self.btn_uk_swap.pack_forget()
            return
        will_attach = getattr(self, "_preview_will_attach", self.var_attach_resume.get())
        info = core.analyze_email_quality(subject, body, will_attach_pdf=will_attach)
        wc, secs = info["word_count"], info["read_seconds"]
        warnings = info["warnings"]
        us_terms = info["us_terms"]

        base = f"{wc} words · ~{secs}s read"
        if warnings:
            text = f"{base} · ⚠ {'; '.join(warnings[:2])}"
            color = t["warn"]
        else:
            pace = "Ideal length" if wc <= 130 else "Good length"
            text = f"{base} · ✓ {pace}"
            color = t["success"]

        other_us = [(u, k) for u, k in us_terms if u not in ("resume", "résumé")]
        if info["has_resume"]:
            text += " · UK tip: 'CV'"
        elif other_us:
            sample = ", ".join(f"{u}→{k}" for u, k in other_us[:2])
            text += f" · UK spelling: {sample}"
        self.quality_lbl.configure(text=text, fg=color)

        raw_subj, raw_body = self._get_editor_template()
        raw_info = core.analyze_email_quality(raw_subj, raw_body, allow_template_vars=True)
        if raw_info["has_resume"]:
            self._swap_to_cv = True
            self.btn_uk_swap.set_text("resume → CV")
            if not self.btn_uk_swap.winfo_manager():
                self.btn_uk_swap.pack(side="right", padx=(self._s(6), 0))
        elif raw_info["has_cv"]:
            self._swap_to_cv = False
            self.btn_uk_swap.set_text("CV → resume")
            if not self.btn_uk_swap.winfo_manager():
                self.btn_uk_swap.pack(side="right", padx=(self._s(6), 0))
        else:
            self.btn_uk_swap.pack_forget()

    def _toggle_resume_cv(self) -> None:
        to_cv = self._swap_to_cv
        new_subj = core.swap_resume_cv(self.var_subject.get(), to_cv=to_cv)
        cur_body = self.body_text.get("1.0", "end-1c")
        new_body = core.swap_resume_cv(cur_body, to_cv=to_cv)
        self._loading_template = True
        self.var_subject.set(new_subj)
        self.body_text.delete("1.0", "end")
        self.body_text.insert("1.0", new_body)
        self._loading_template = False
        self._on_template_modified()
        label = "'resume' → 'CV'" if to_cv else "'CV' → 'resume'"
        self._set_status(f"Swapped {label} in {self.template_path.name} (Ctrl+S to save)", self.theme["text_secondary"])

    def refresh_send_summary(self) -> None:
        t = self.theme
        sel_count = len(self.selected_send_indices)
        self.rb_selected.configure(text=f"Selected rows only ({sel_count})")
        self.btn_clear_sel_scope.set_enabled(sel_count > 0 or self.var_send_scope.get() == "selected")

        if self.var_send_scope.get() == "selected" and sel_count > 0:
            if not self.followup_resend_frame.winfo_manager():
                # Pack right below scope_row
                siblings = self.followup_resend_frame.master.winfo_children()
                self.followup_resend_frame.pack(fill="x", pady=(0, self._s(6)), after=siblings[0])
        else:
            self.followup_resend_frame.pack_forget()

        pending, skipped, fup_emails = self._compute_send_targets()
        daily_limit = self._safe_daily_limit()
        remaining = max(0, daily_limit - self.sent_today)

        raw_cap = self.var_batch_limit.get().strip()
        batch_cap = remaining
        if raw_cap:
            try:
                parsed = int(raw_cap)
                batch_cap = min(remaining, parsed) if parsed >= 1 else 0
            except ValueError:
                batch_cap = 0

        to_send_count = min(len(pending), batch_cap)
        mn, mx = self._safe_delays()
        eta_str = (
            f"{core.format_duration((to_send_count - 1) * mn)} – {core.format_duration((to_send_count - 1) * mx)}"
            if to_send_count > 1
            else "0s"
        )

        self.metric_ready[0].configure(text=str(len(pending)))
        scope_note = f"{len(skipped)} skipped" + (f" · {len(fup_emails)} follow-up" if fup_emails else "")
        self.metric_ready[1].configure(text=scope_note)

        self.metric_batch[0].configure(text=str(to_send_count))
        deferred = len(pending) - to_send_count
        self.metric_batch[1].configure(text=f"{deferred} deferred for later" if deferred > 0 else "Within cap")

        self.metric_today[0].configure(text=f"{self.sent_today} / {daily_limit}")
        self.metric_today[1].configure(text=f"{remaining} remaining today")

        self.metric_eta[0].configure(text=eta_str)
        self.metric_eta[1].configure(text=f"{mn:g}s – {mx:g}s per gap")

        spec = core.get_provider_spec(self.var_provider.get())
        tpl_pdf, pdf_mode = self._resolve_pdf_for_template(self.template_path, respect_global_attach=True)
        send_will_attach = False
        if pdf_mode == "off":
            if core.is_followup_template_path(self.template_path):
                self.send_resume_lbl.configure(text="Auto-unchecked for Follow Up template (re-tick to attach).", fg=t["text_muted"])
            else:
                self.send_resume_lbl.configure(text="Will send without PDF attachment.", fg=t["text_muted"])
        elif pdf_mode == "none":
            self.send_resume_lbl.configure(text=f"None ({self.template_path.name} override — change in Templates).", fg=t["text_muted"])
        elif tpl_pdf is None:
            self.send_resume_lbl.configure(text="No PDF path set in Settings.", fg=t["warn"])
        else:
            data, msg = core.validate_resume(tpl_pdf, required=False, max_bytes=spec.max_attachment_bytes)
            tag = " [template override]" if pdf_mode == "custom" else ""
            self.send_resume_lbl.configure(text=f"{msg}{tag}", fg=t["success"] if data is not None else t["warn"])
            send_will_attach = data is not None

        # Keep template preview attachment warning synced when toggling Attach PDF
        if hasattr(self, "pv_att_lbl") and self.active_view == "send":
            self._preview_will_attach = send_will_attach

        notes: list[str] = []
        creds_ok, _, missing_note = self._credentials_ready_summary()
        if not creds_ok and missing_note:
            notes.append(missing_note)
        if remaining <= 0:
            notes.append("Daily send limit reached for today")
        elif self.var_send_scope.get() == "selected" and sel_count == 0:
            notes.append("Select rows in the Recruiters tab and click 'Send Selected →'")
        elif not pending:
            if self.var_send_scope.get() == "selected" and not self.var_allow_followup_resend.get():
                notes.append("Selected row(s) are already sent or skipped — check the follow-up box above to resend")
            else:
                notes.append("Add real (non-example.com) pending recruiters to send live")

        if notes:
            self.send_readiness_lbl.configure(text="Note: " + "  ·  ".join(notes), fg=t["warn"])
        else:
            tpl_lbl = self.var_template_choice.get() or self.template_path.name
            batch_slice = pending[:to_send_count]
            founder_hits = sum(1 for rec in batch_slice if is_founder_or_eng_title(rec.title))
            recruiter_hits = len(batch_slice) - founder_hits
            tips: list[str] = []
            now_local = dt.datetime.now()
            if now_local.weekday() >= 5 or now_local.hour < 8 or now_local.hour >= 20:
                tips.append("Tip: weekday daytime sends usually get higher replies")

            fdr_path = self._find_founder_template_path()
            is_followup_tpl = "follow" in self.template_path.stem.lower()
            if self.var_auto_template.get() and fdr_path is not None and not is_followup_tpl:
                rec_lbl = self._recruiter_template_label_for_auto()
                fdr_lbl = prettify_template_stem(fdr_path.stem)
                routing = f"Auto-match ON ({recruiter_hits} → \"{rec_lbl}\", {founder_hits} → \"{fdr_lbl}\")"
            elif self.var_auto_template.get() and is_followup_tpl:
                routing = f"template \"{tpl_lbl}\" (auto-match paused for follow-ups)"
            else:
                routing = f"template \"{tpl_lbl}\""
                if founder_hits > 0 and "founder" not in self.template_path.stem.lower() and not is_followup_tpl and fdr_path is not None:
                    tips.append(f"{founder_hits} Founder/CTO/Eng leader(s) — enable 'Auto-match by title'")

            raw_s, raw_b = self._get_editor_template()
            typo_count = sum(1 for rec in batch_slice if core.check_email_typo(rec.email))
            if typo_count:
                tips.append(f"⚠ {typo_count} possible email typo(s)")
            ph_hits = core.find_unfilled_placeholders(raw_s, raw_b, allow_template_vars=True)
            if ph_hits:
                tips.append(f"⚠ placeholder {ph_hits[0]}")
            if not send_will_attach and core.mentions_attachment(raw_s, raw_b):
                tips.append("⚠ mentions attachment while PDF is off")

            has_safety_tip = any(x.startswith("⚠") for x in tips)
            suffix = f"  ·  {' · '.join(tips)}" if tips else ""
            self.send_readiness_lbl.configure(
                text=f"Ready to send {to_send_count} email(s) · {routing}{suffix}",
                fg=t["warn"] if has_safety_tip else t["success"],
            )

    # =========================================================================
    # RECRUITER CRUD, UNDO & BULK IMPORT
    # =========================================================================
    def _snapshot_csv(self) -> tuple[list[str], dict[str, str], list[dict[str, str]]]:
        return list(self.csv_fieldnames), dict(self.csv_col_map), [dict(r) for r in self.csv_rows]

    def _push_undo(self, description: str, snap: tuple[list[str], dict[str, str], list[dict[str, str]]]) -> None:
        self.undo_stack.append((description, snap[0], snap[1], snap[2]))
        if len(self.undo_stack) > 20:
            self.undo_stack.pop(0)
        self._refresh_undo_button()

    def _refresh_undo_button(self) -> None:
        if not hasattr(self, "btn_undo"):
            return
        if self.undo_stack:
            desc = self.undo_stack[-1][0]
            self.btn_undo.set_text(f"Undo ↩")
            self.btn_undo.set_enabled(not self.is_busy)
            if not self.btn_undo.winfo_manager():
                self.btn_undo.pack(side="left", padx=(self._s(10), 0), pady=self._s(3))
            # Update tooltip text dynamically if attached
            for tip in self._tooltips:
                if tip.widget is self.btn_undo.button:
                    tip.set_text(f"Undo: {desc} (Ctrl+Z)")
                    break
        else:
            self.btn_undo.pack_forget()

    def undo_last_csv_action(self) -> bool:
        if self.is_busy or not self.undo_stack:
            return False
        desc, prev_fields, prev_map, prev_rows = self.undo_stack.pop()
        cur_snap = self._snapshot_csv()
        self.csv_fieldnames = prev_fields
        self.csv_col_map = prev_map
        self.csv_rows = prev_rows
        if self._save_csv_or_warn():
            self.selected_send_indices.clear()
            self.refresh_all_indicators()
            self._refresh_undo_button()
            self._set_status(f"Undid: {desc}", self.theme["primary"])
            return True
        self.csv_fieldnames, self.csv_col_map, self.csv_rows = cur_snap
        self.undo_stack.append((desc, prev_fields, prev_map, prev_rows))
        self._refresh_undo_button()
        return False

    def _selected_row_indices(self) -> list[int]:
        out: list[int] = []
        for iid in self.rec_tree.selection():
            try:
                idx = int(iid)
                if 0 <= idx < len(self.csv_rows):
                    out.append(idx)
            except ValueError:
                pass
        return out

    def add_recruiter(self) -> None:
        if self.is_busy:
            return
        dlg = RecruiterDialog(self.root, self.ui_font, self.theme, self.dpi_scale, title="Add Recruiter")
        self.root.wait_window(dlg)
        if not dlg.result:
            return

        snap = self._snapshot_csv()
        title_col = self._ensure_optional_column("title")
        role_col = self._ensure_optional_column("role")
        li_col = self._ensure_optional_column("linkedin")
        notes_col = self._ensure_optional_column("notes")

        new_row = {f: "" for f in self.csv_fieldnames}
        new_row[self.csv_col_map["name"]] = dlg.result["name"]
        new_row[self.csv_col_map["email"]] = dlg.result["email"]
        new_row[self.csv_col_map["company"]] = dlg.result["company"]
        new_row[title_col] = dlg.result["title"]
        new_row[role_col] = dlg.result["role"]
        new_row[li_col] = dlg.result["linkedin"]
        new_row[notes_col] = dlg.result["notes"]
        new_row[self.csv_col_map["status"]] = dlg.result["status"]

        self.csv_rows.append(new_row)
        if self._save_csv_or_warn():
            self._push_undo(f"Add {dlg.result['name']}", snap)
            self.refresh_all_indicators()
            self._set_status(f"Added {dlg.result['name']} ({dlg.result['company']})", self.theme["success"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    def open_bulk_import(self) -> None:
        if self.is_busy:
            return
        existing = {r[self.csv_col_map["email"]].strip().lower() for r in self.csv_rows if r.get(self.csv_col_map["email"])}
        dlg = BulkImportDialog(
            self.root,
            self.ui_font,
            self.mono_font,
            self.theme,
            self.dpi_scale,
            existing_emails=existing,
            initial_dir=self.csv_path.parent,
        )
        self.root.wait_window(dlg)
        if not dlg.result:
            return

        snap = self._snapshot_csv()
        title_col = self._ensure_optional_column("title")
        role_col = self._ensure_optional_column("role")
        li_col = self._ensure_optional_column("linkedin")
        notes_col = self._ensure_optional_column("notes")

        for item in dlg.result:
            row = {f: "" for f in self.csv_fieldnames}
            row[self.csv_col_map["name"]] = item["name"]
            row[self.csv_col_map["email"]] = item["email"]
            row[self.csv_col_map["company"]] = item["company"]
            row[title_col] = item.get("title", "")
            row[role_col] = item["role"]
            row[li_col] = item["linkedin"]
            row[notes_col] = item["notes"]
            self.csv_rows.append(row)

        if self._save_csv_or_warn():
            self._push_undo(f"Import {len(dlg.result)} recruiter(s)", snap)
            self.refresh_all_indicators()
            self._set_status(f"Imported {len(dlg.result)} new recruiter(s) into {self.csv_path.name}", self.theme["success"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    def edit_selected_recruiter(self) -> None:
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            messagebox.showinfo("Select a Row", "Select a recruiter row to edit.", parent=self.root)
            return
        idx = indices[0]
        row = self.csv_rows[idx]
        c = self.csv_col_map
        initial = {
            "name": row[c["name"]].strip(),
            "email": row[c["email"]].strip(),
            "company": row[c["company"]].strip(),
            "title": row[c["title"]].strip() if "title" in c else "",
            "role": row[c["role"]].strip() if "role" in c else "",
            "linkedin": row[c["linkedin"]].strip() if "linkedin" in c else "",
            "notes": row[c["notes"]].strip() if "notes" in c else "",
            "status": row[c["status"]].strip().lower(),
        }
        dlg = RecruiterDialog(self.root, self.ui_font, self.theme, self.dpi_scale, title="Edit Recruiter", initial=initial)
        self.root.wait_window(dlg)
        if not dlg.result:
            return

        snap = self._snapshot_csv()
        if dlg.result["title"]:
            self._ensure_optional_column("title")
        if dlg.result["role"]:
            self._ensure_optional_column("role")
        if dlg.result["linkedin"]:
            self._ensure_optional_column("linkedin")
        if dlg.result["notes"]:
            self._ensure_optional_column("notes")

        c = self.csv_col_map
        row[c["name"]] = dlg.result["name"]
        row[c["email"]] = dlg.result["email"]
        row[c["company"]] = dlg.result["company"]
        if "title" in c:
            row[c["title"]] = dlg.result["title"]
        if "role" in c:
            row[c["role"]] = dlg.result["role"]
        if "linkedin" in c:
            row[c["linkedin"]] = dlg.result["linkedin"]
        if "notes" in c:
            row[c["notes"]] = dlg.result["notes"]
        row[c["status"]] = dlg.result["status"]
        if dlg.result["status"] not in ("sent", "replied"):
            row[c["sent_at"]] = ""

        if self._save_csv_or_warn():
            self._push_undo(f"Edit {dlg.result['name']}", snap)
            self.refresh_all_indicators()
            self._set_status(f"Updated {dlg.result['name']}", self.theme["success"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    def toggle_replied_selected(self) -> None:
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            return
        snap = self._snapshot_csv()
        c = self.csv_col_map
        for i in indices:
            row = self.csv_rows[i]
            cur = row[c["status"]].strip().lower()
            if cur == "replied":
                eff_ts = self._effective_sent_at(row)
                row[c["status"]] = "sent" if eff_ts else ""
            else:
                row[c["status"]] = "replied"
        if self._save_csv_or_warn():
            self._push_undo(f"Toggle Replied ({len(indices)})", snap)
            self.refresh_all_indicators()
            self._set_status(f"Toggled Replied status on {len(indices)} row(s)", self.theme["replied"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    def toggle_skip_selected(self) -> None:
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            return
        snap = self._snapshot_csv()
        c = self.csv_col_map
        changed = 0
        for i in indices:
            cur = self.csv_rows[i][c["status"]].strip().lower()
            if cur in ("sent", "replied"):
                continue
            self.csv_rows[i][c["status"]] = "" if cur == "skip" else "skip"
            changed += 1
        if not changed:
            return
        if self._save_csv_or_warn():
            self._push_undo(f"Toggle Skip ({changed})", snap)
            self.refresh_all_indicators()
            self._set_status(f"Updated skip status on {changed} row(s)", self.theme["text_secondary"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    def reset_selected_status(self) -> None:
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            return
        snap = self._snapshot_csv()
        c = self.csv_col_map
        in_log = False
        for i in indices:
            self.csv_rows[i][c["status"]] = ""
            self.csv_rows[i][c["sent_at"]] = ""
            if self.csv_rows[i][c["email"]].strip().lower() in self.logged_sent_emails:
                in_log = True
        if self._save_csv_or_warn():
            self._push_undo(f"Reset Status ({len(indices)})", snap)
            self.refresh_all_indicators()
            if in_log:
                self._set_status(
                    "Status cleared — sent_log.csv still remembers prior sends (use 'Send Selected' follow-up or 'Ignore sent_log.csv' to resend).",
                    self.theme["warn"],
                )
            else:
                self._set_status(f"Reset status on {len(indices)} row(s)", self.theme["text_secondary"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    def delete_selected_recruiters(self) -> None:
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            return
        if not messagebox.askyesno("Delete Recruiter(s)", f"Remove {len(indices)} selected row(s) from {self.csv_path.name}?\n(You can press Ctrl+Z to undo.)", parent=self.root):
            return
        snap = self._snapshot_csv()
        for i in sorted(indices, reverse=True):
            self.csv_rows.pop(i)
        if self._save_csv_or_warn():
            self._push_undo(f"Delete {len(indices)} row(s)", snap)
            self.selected_send_indices.clear()
            self.refresh_all_indicators()
            self._set_status(f"Deleted {len(indices)} row(s)", self.theme["text_secondary"])
        else:
            self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap

    # =========================================================================
    # ACTIVITY LOG & BACKGROUND TASKS
    # =========================================================================
    def append_log(self, text: str, tag: str = "") -> None:
        ts = dt.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {text}\n"
        self._log_entries.append((line, tag))
        if len(self._log_entries) > 2000:
            self._log_entries = self._log_entries[-1500:]
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line, (tag,) if tag else ())
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def clear_activity_log(self) -> None:
        self._log_entries.clear()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _set_progress(self, value: float | None, text: str, maximum: float | None = None) -> None:
        if maximum is not None:
            self._last_progress_max = maximum
            self.progress_bar.configure(maximum=maximum)
        if value is not None:
            self._last_progress_val = value
            self.progress_bar.configure(value=value)
        self._last_progress_text = text
        self.progress_lbl.configure(text=text)

    def _set_busy(self, busy: bool, *, sending_batch: bool = False) -> None:
        self.is_busy = busy
        self.is_sending_batch = sending_batch
        for btn in (
            self.btn_send_live,
            self.btn_send_test,
            self.btn_verify_login,
            self.btn_save_settings,
            self.btn_add_rec,
            self.btn_import_rec,
            self.btn_edit_rec,
            self.btn_replied_rec,
            self.btn_skip_rec,
            self.btn_reset_rec,
            self.btn_del_rec,
            self.btn_theme,
        ):
            btn.set_enabled(not busy)
        if hasattr(self, "btn_outlook_signin"):
            self.btn_outlook_signin.set_enabled(not busy)
            self._refresh_outlook_auth_badge()
        for pbtn in self._provider_buttons.values():
            pbtn.set_enabled(not busy)
        self.btn_stop_send.set_enabled(busy and sending_batch)
        self.btn_pause_send.set_enabled(busy and sending_batch)
        if not (busy and sending_batch):
            self.btn_pause_send.set_text("Pause")
            self.btn_pause_send.set_variant("secondary")
        self._refresh_undo_button()
        self._update_selection_bar()

    def _find_founder_template_path(self) -> Path | None:
        preferred = (self.base_dir / TEMPLATES_DIR_NAME / "founder_eng.txt").resolve()
        if preferred.is_file():
            return preferred
        tpl_dir = self.base_dir / TEMPLATES_DIR_NAME
        if tpl_dir.is_dir():
            for p in sorted(tpl_dir.glob("*.txt")):
                if "founder" in p.stem.lower():
                    return p.resolve()
        return None

    def _recruiter_template_label_for_auto(self) -> str:
        active_res = self.template_path.resolve()
        fdr_path = self._find_founder_template_path()
        default_path = (self.base_dir / core.DEFAULT_TEMPLATE).resolve()
        if fdr_path is not None and active_res == fdr_path and default_path.is_file():
            return "Default"
        raw = self.var_template_choice.get() or self.template_path.name
        return "Default" if raw.startswith("Default (") else raw

    def _resolve_batch_templates(
        self, editor_subject: str, editor_body: str
    ) -> tuple[tuple[str, str], str, tuple[str, str] | None, str | None]:
        """Return ((rec_subj, rec_body), rec_label, (fdr_subj, fdr_body)|None, fdr_label|None)."""
        active_res = self.template_path.resolve()
        active_lbl_raw = self.var_template_choice.get() or self.template_path.name
        active_lbl = "Default" if active_lbl_raw.startswith("Default (") else active_lbl_raw
        fdr_path = self._find_founder_template_path()

        if not self.var_auto_template.get() or fdr_path is None or "follow" in active_res.stem.lower():
            return (editor_subject, editor_body), active_lbl, None, None

        fdr_lbl = prettify_template_stem(fdr_path.stem)
        if active_res == fdr_path:
            default_path = (self.base_dir / core.DEFAULT_TEMPLATE).resolve()
            if not default_path.is_file():
                return (editor_subject, editor_body), fdr_lbl, None, None
            rec_subj, rec_body = core.load_template(default_path)
            core.validate_template_syntax(rec_subj, rec_body)
            return (rec_subj, rec_body), "Default", (editor_subject, editor_body), fdr_lbl

        fdr_subj, fdr_body = core.load_template(fdr_path)
        core.validate_template_syntax(fdr_subj, fdr_body)
        return (editor_subject, editor_body), active_lbl, (fdr_subj, fdr_body), fdr_lbl

    def _maybe_save_dirty_template(self, *, action_text: str = "sending") -> bool:
        if not self.template_dirty:
            return True
        ans = messagebox.askyesnocancel(
            "Unsaved Template Changes",
            f"Save your changes to {self.template_path.name} before {action_text}?",
            parent=self.root,
        )
        if ans is None:
            return False
        if ans is True:
            return self.save_template()
        return True

    def start_outlook_signin(self) -> None:
        if self.is_busy:
            return
        cid = self.var_outlook_client_id.get().strip() or core.DEFAULT_OUTLOOK_CLIENT_ID
        if not core.is_valid_client_id(cid):
            self.login_status_lbl.configure(
                text="Paste your Microsoft Entra App Client ID first — click 'How to get one ?' for the 4-step guide.",
                fg=self.theme["danger"],
            )
            if messagebox.askyesno(
                "Outlook Client ID Needed",
                "Microsoft requires OAuth 2.0 for Outlook / Hotmail / Microsoft 365.\n\n"
                "Open the 4-step guide to register a free Microsoft Entra App Client ID?",
                parent=self.root,
            ):
                self.show_outlook_setup_guide()
            return
        tenant = self.var_outlook_tenant.get().strip() or core.DEFAULT_OUTLOOK_TENANT
        if not core.is_valid_tenant(tenant):
            self.login_status_lbl.configure(text=f"Invalid Outlook tenant: {tenant!r}", fg=self.theme["danger"])
            return

        self.outlook_cancel_event.clear()
        self.is_signing_in_outlook = True
        self._set_busy(True, sending_batch=False)
        self.login_status_lbl.configure(
            text="Opening Microsoft sign-in in your browser… complete sign-in there (or click Cancel).",
            fg=self.theme["text_muted"],
        )
        self._set_status("Waiting for Microsoft sign-in in browser…", self.theme["text_secondary"])
        tok_path = self.outlook_token_path

        def worker() -> None:
            try:
                rec = core.run_outlook_oauth_login(
                    cid,
                    token_path=tok_path,
                    tenant=tenant,
                    timeout_seconds=180,
                    cancel_event=self.outlook_cancel_event,
                )
                self.event_queue.put(
                    (
                        "outlook_login_ok",
                        {
                            "email": str(rec.get("account_email", "")).strip(),
                            "display_name": str(rec.get("display_name", "")).strip(),
                        },
                    )
                )
            except core.EmailAuthError as exc:
                self.event_queue.put(
                    (
                        "outlook_login_err",
                        {
                            "msg": str(exc),
                            "cancelled": self.outlook_cancel_event.is_set(),
                        },
                    )
                )
            except Exception as exc:
                self.event_queue.put(
                    (
                        "outlook_login_err",
                        {
                            "msg": f"{type(exc).__name__}: {exc}",
                            "cancelled": False,
                        },
                    )
                )

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def cancel_outlook_signin(self) -> None:
        if self.is_signing_in_outlook:
            self.outlook_cancel_event.set()
            self.btn_outlook_cancel.set_enabled(False)
            self.login_status_lbl.configure(text="Cancelling Microsoft sign-in…", fg=self.theme["text_muted"])

    def sign_out_outlook(self) -> None:
        if self.is_busy:
            return
        if not self.outlook_token_path.exists():
            self._refresh_outlook_auth_badge()
            return
        if not messagebox.askyesno(
            "Sign Out of Outlook",
            "Remove your locally saved Microsoft OAuth token (.outlook_token.json)?\n"
            "You can sign back in anytime.",
            parent=self.root,
        ):
            return
        core.delete_outlook_token(self.outlook_token_path)
        self._refresh_outlook_auth_badge()
        self.refresh_all_indicators()
        self.login_status_lbl.configure(text="Signed out of Outlook (local token removed).", fg=self.theme["text_muted"])
        self._set_status("Signed out of Outlook.", self.theme["text_secondary"])

    def verify_gmail_login(self) -> None:
        if self.is_busy:
            return
        try:
            cfg = self._current_config(use_send_delays=False, attach_override=False)
            core.require_credentials(cfg)
        except ValueError as exc:
            self.login_status_lbl.configure(text=str(exc), fg=self.theme["danger"])
            return

        spec = cfg.provider_spec
        if spec.transport == "outlook_graph":
            testing_msg = "Testing Microsoft Graph connection…"
        else:
            testing_msg = f"Testing {spec.label} ({cfg.effective_smtp_host}:{cfg.effective_smtp_port})…"
        self.login_status_lbl.configure(text=testing_msg, fg=self.theme["text_muted"])
        self._set_busy(True, sending_batch=False)

        def worker() -> None:
            try:
                with core.create_sender(cfg) as sender:
                    verified_email = sender.verify()
                self.event_queue.put(("login_ok", {"email": verified_email or cfg.effective_email_address, "provider": spec.label}))
            except core.AUTH_ERRORS as exc:
                self.event_queue.put(("login_err", {"msg": core.format_auth_error(spec.key, exc), "provider": spec.label}))
            except Exception as exc:
                self.event_queue.put(("login_err", {"msg": f"Connection failed: {type(exc).__name__}: {exc}", "provider": spec.label}))

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _resolve_batch_template_paths(self) -> tuple[Path, Path | None]:
        """Return (recruiter_template_path, founder_template_path_or_none) mirroring _resolve_batch_templates."""
        active_res = self.template_path.resolve()
        fdr_path = self._find_founder_template_path()
        if not self.var_auto_template.get() or fdr_path is None or core.is_followup_template_path(active_res):
            return active_res, None
        if active_res == fdr_path:
            default_path = (self.base_dir / core.DEFAULT_TEMPLATE).resolve()
            if default_path.is_file():
                return default_path, fdr_path
            return active_res, None
        return active_res, fdr_path

    def _load_validated_pdf_for_template(
        self,
        tpl_path: Path,
        max_bytes: int,
        cache: dict[Path | None, tuple[bytes | None, str | None, str]],
    ) -> tuple[bytes | None, str | None, str]:
        """Return (resume_bytes, filename, display_status) for a template path, validating once."""
        resolved, mode = self._resolve_pdf_for_template(tpl_path, respect_global_attach=True)
        if mode == "off":
            return None, None, "None (unchecked)"
        if mode == "none":
            return None, None, f"None ({tpl_path.name} override)"
        if resolved is None:
            return None, None, "None (not configured)"
        if resolved not in cache:
            data, status = core.validate_resume(resolved, required=True, max_bytes=max_bytes)
            cache[resolved] = (data, resolved.name, status)
        return cache[resolved]

    def _collect_safety_warnings(
        self,
        items: list[tuple[core.RecruiterRow, str, str]],
        item_has_pdf: list[bool],
    ) -> list[str]:
        warnings: list[str] = []
        placeholder_seen: set[str] = set()
        forgot_attach_count = 0
        for idx, (rec, subj, body) in enumerate(items):
            tw = core.check_email_typo(rec.email)
            if tw:
                warnings.append(f"{rec.name}: {tw}")
            for ph in core.find_unfilled_placeholders(subj, body):
                key = ph.lower()
                if key not in placeholder_seen:
                    placeholder_seen.add(key)
                    warnings.append(f"Possible unfilled placeholder {ph!r} (e.g. in email to {rec.name})")
            has_pdf = item_has_pdf[idx] if idx < len(item_has_pdf) else False
            if not has_pdf and core.mentions_attachment(subj, body):
                forgot_attach_count += 1
        if forgot_attach_count:
            warnings.append(
                f"{forgot_attach_count} email(s) mention an attachment / attached CV, but no PDF will be attached."
            )
        return warnings

    def start_test_send(self) -> None:
        if self.is_busy:
            return
        if not self._maybe_save_dirty_template():
            return
        try:
            cfg = self._current_config(use_send_delays=True)
            core.require_credentials(cfg)
            sender_addr = cfg.effective_email_address
            test_to = (self.var_test_to.get().strip() or sender_addr).strip()
            if not core.is_valid_email(test_to):
                raise ValueError(f"Enter a valid 'Test to' email address (got {test_to!r}).")
            subject_tpl, body_tpl = self._get_editor_template()
            rec_pair, rec_label, fdr_pair, fdr_label = self._resolve_batch_templates(subject_tpl, body_tpl)
            rec_tpl_path, fdr_tpl_path = self._resolve_batch_template_paths()
            name, _email, company, role, title = self._selected_preview_recruiter()
            if fdr_pair is not None and fdr_label is not None and fdr_tpl_path is not None and is_founder_or_eng_title(title):
                used_subj_tpl, used_body_tpl, used_tpl_label, used_tpl_path = fdr_pair[0], fdr_pair[1], f"{fdr_label} (auto)", fdr_tpl_path
            else:
                used_subj_tpl, used_body_tpl, used_tpl_label, used_tpl_path = rec_pair[0], rec_pair[1], rec_label, rec_tpl_path
            pdf_cache: dict[Path | None, tuple[bytes | None, str | None, str]] = {}
            resume_bytes, resume_filename, resume_status = self._load_validated_pdf_for_template(
                used_tpl_path, cfg.max_attachment_bytes, pdf_cache
            )
            greeting = core.get_greeting(override=self._selected_greeting_override())
            subj, body = core.render_email(
                used_subj_tpl,
                used_body_tpl,
                greeting=greeting,
                name=name,
                company=company,
                role=role,
                sender_name=cfg.sender_name,
                title=title,
                signature=cfg.signature,
            )
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Cannot Send Test Email", str(exc), parent=self.root)
            return

        test_warns: list[str] = []
        tw = core.check_email_typo(test_to)
        if tw:
            test_warns.append(tw)
        ph = core.find_unfilled_placeholders(subj, body)
        if ph:
            test_warns.append(f"Possible unfilled placeholder(s): {', '.join(ph[:4])}")
        if resume_bytes is None and core.mentions_attachment(subj, body):
            test_warns.append("Email mentions an attachment, but no PDF is attached.")
        if test_warns:
            bullet_txt = "\n".join(f"• {w}" for w in test_warns)
            if not messagebox.askyesno(
                "Pre-Send Safety Check",
                f"Heads-up before sending your test email:\n\n{bullet_txt}\n\nSend anyway?",
                parent=self.root,
            ):
                return

        spec = cfg.provider_spec
        test_subject = f"[TEST] {subj}"
        msg = core.build_message(
            gmail_address=sender_addr,
            sender_name=cfg.sender_name,
            recipient_email=test_to,
            subject=test_subject,
            body=body,
            resume_bytes=resume_bytes,
            resume_filename=resume_filename,
        )

        self._set_busy(True, sending_batch=False)
        self.progress_bar.configure(mode="indeterminate")
        self.progress_bar.start(12)
        self._set_progress(None, f"Sending test email via {spec.pill_prefix} to {test_to}…")
        self.append_log(f"[TEST] Sending via {spec.label} to {test_to} | Template: {used_tpl_label} | Subject: {test_subject} | Attach: {resume_status}", "info")

        def worker() -> None:
            try:
                with core.create_sender(cfg) as sender:
                    sender.send(msg)
                self.event_queue.put(("test_done", {"ok": True, "to": test_to}))
            except core.AUTH_ERRORS as exc:
                self.event_queue.put(("test_done", {"ok": False, "err": core.format_auth_error(spec.key, exc)}))
            except Exception as exc:
                self.event_queue.put(("test_done", {"ok": False, "err": f"{type(exc).__name__}: {exc}"}))

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def start_live_send(self) -> None:
        if self.is_busy:
            return
        if not self._maybe_save_dirty_template():
            return

        self.reload_sent_log()
        try:
            cfg = self._current_config(use_send_delays=True)
            core.require_credentials(cfg)
            subject_tpl, body_tpl = self._get_editor_template()
            if not subject_tpl or not body_tpl.strip():
                raise ValueError("Template Subject and Body cannot be empty.")

            raw_limit = self.var_batch_limit.get().strip()
            run_limit: int | None = None
            if raw_limit:
                try:
                    run_limit = int(raw_limit)
                except ValueError as exc:
                    raise ValueError(f"Run limit must be a whole number (got {raw_limit!r}).") from exc
                if run_limit < 1:
                    raise ValueError("Run limit must be at least 1.")

            pending, skipped, fup_emails = self._compute_send_targets()
            if not pending:
                msg = (
                    "None of the selected rows are eligible.\nIf you want to send a follow-up to already-sent contacts, check the 'Include already-sent selected rows' box."
                    if self.var_send_scope.get() == "selected"
                    else "There are no ready recruiters to email.\n(Placeholder @example.com, already-sent, and replied rows are skipped automatically.)"
                )
                messagebox.showinfo("Nothing to Send", msg, parent=self.root)
                return

            remaining = max(0, cfg.daily_limit - self.sent_today)
            if remaining <= 0:
                messagebox.showwarning(
                    "Daily Limit Reached",
                    f"You have already sent {self.sent_today}/{cfg.daily_limit} emails today.\nTry again tomorrow or adjust Daily Cap in Settings.",
                    parent=self.root,
                )
                return

            cap = min(remaining, run_limit) if run_limit is not None else remaining
            to_send = pending[:cap]

            core.validate_template_syntax(subject_tpl, body_tpl)
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Cannot Start Send", str(exc), parent=self.root)
            return

        greeting_override = self._selected_greeting_override()
        sig_text = cfg.signature
        try:
            rec_pair, rec_label, fdr_pair, fdr_label = self._resolve_batch_templates(subject_tpl, body_tpl)
            rec_tpl_path, fdr_tpl_path = self._resolve_batch_template_paths()
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Template Error", str(exc), parent=self.root)
            return

        auto_active = fdr_pair is not None and fdr_label is not None and fdr_tpl_path is not None

        def pick_tpl(rec: core.RecruiterRow) -> tuple[str, str, str, Path]:
            if auto_active and is_founder_or_eng_title(rec.title):
                assert fdr_pair is not None and fdr_label is not None and fdr_tpl_path is not None
                return fdr_pair[0], fdr_pair[1], fdr_label, fdr_tpl_path
            return rec_pair[0], rec_pair[1], rec_label, rec_tpl_path

        def render_one(rec: core.RecruiterRow) -> tuple[str, str]:
            st, bt, _, _ = pick_tpl(rec)
            return core.render_email(
                st,
                bt,
                greeting=core.get_greeting(override=greeting_override),
                name=rec.name,
                company=rec.company,
                role=rec.role,
                sender_name=cfg.sender_name,
                title=rec.title,
                signature=sig_text,
            )

        pdf_cache: dict[Path | None, tuple[bytes | None, str | None, str]] = {}
        item_templates: list[str] = []
        item_pdfs: list[tuple[bytes | None, str | None, str]] = []
        try:
            for rec in to_send:
                _, _, t_lbl, t_path = pick_tpl(rec)
                item_templates.append(t_lbl)
                item_pdfs.append(self._load_validated_pdf_for_template(t_path, cfg.max_attachment_bytes, pdf_cache))
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Cannot Start Send", str(exc), parent=self.root)
            return

        unique_att_labels = list(dict.fromkeys(st for _, _, st in item_pdfs))
        resume_status = unique_att_labels[0] if len(unique_att_labels) == 1 else f"Mixed ({len(unique_att_labels)} PDF settings — see preview)"
        item_att_labels = [st for _, _, st in item_pdfs]
        item_has_pdf = [b is not None for b, _, _ in item_pdfs]

        rendered_items = [(rec, *render_one(rec)) for rec in to_send]
        safety_warnings = self._collect_safety_warnings(rendered_items, item_has_pdf)
        has_variations = (
            "[[" in rec_pair[0]
            or "[[" in rec_pair[1]
            or (fdr_pair is not None and ("[[" in fdr_pair[0] or "[[" in fdr_pair[1]))
        )

        spec = cfg.provider_spec
        sender_addr = cfg.effective_email_address
        sender_disp = f"{cfg.sender_name} <{sender_addr}> ({spec.pill_prefix})" if cfg.sender_name else f"{sender_addr} ({spec.pill_prefix})"
        if auto_active:
            f_cnt = sum(1 for lbl in item_templates if lbl == fdr_label)
            r_cnt = len(item_templates) - f_cnt
            tpl_label = f"Auto ({r_cnt} {rec_label} · {f_cnt} {fdr_label})"
        else:
            tpl_label = rec_label
        dlg = ConfirmSendDialog(
            self.root,
            self.ui_font,
            self.theme,
            self.dpi_scale,
            sender_display=sender_disp,
            template_label=tpl_label,
            attachment_text=resume_status,
            delay_text=f"{cfg.min_delay:g}s – {cfg.max_delay:g}s between emails",
            sent_today=self.sent_today,
            daily_limit=cfg.daily_limit,
            rendered_items=rendered_items,
            reroll_fn=render_one if has_variations else None,
            followup_emails=fup_emails,
            item_templates=item_templates if auto_active else None,
            item_attachments=item_att_labels if len(unique_att_labels) > 1 or any(not x for x in item_has_pdf) else None,
            safety_warnings=safety_warnings or None,
        )
        self.root.wait_window(dlg)
        if not dlg.confirmed:
            return

        locked_items = list(getattr(dlg, "rendered_items", rendered_items))
        locked_pdfs = list(item_pdfs)
        rows_snapshot = [dict(r) for r in self.csv_rows]
        fieldnames_snapshot = list(self.csv_fieldnames)
        col_map_snapshot = dict(self.csv_col_map)
        csv_path_snapshot = self.csv_path
        log_path_snapshot = self.log_path

        self.stop_event.clear()
        self.pause_event.clear()
        self._set_busy(True, sending_batch=True)
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        total_batch = len(locked_items)
        self._set_progress(0, f"Connecting to {spec.label}… (0 / {total_batch})", maximum=total_batch)
        mode_note = "selected rows" if self.var_send_scope.get() == "selected" else "all ready"
        self.append_log(f"--- Starting batch of {total_batch} email(s) via {spec.label} [{mode_note} | template: {tpl_label}] ({len(skipped)} skipped) ---", "info")

        def wait_if_paused(done_count: int, sent_so_far: int) -> bool:
            """Block while paused; returns True if stop was requested."""
            announced = False
            while self.pause_event.is_set():
                if not announced:
                    announced = True
                    self.event_queue.put(
                        ("progress", {"value": done_count, "text": f"Paused — {sent_so_far}/{total_batch} sent. Click Resume to continue."})
                    )
                if self.stop_event.wait(0.25):
                    return True
            return self.stop_event.is_set()

        def worker() -> None:
            sent_count = 0
            failed_count = 0
            stopped = False
            lock_warned = False
            try:
                with core.create_sender(cfg) as sender:
                    for i, (rec, subj, body) in enumerate(locked_items, start=1):
                        if wait_if_paused(i - 1, sent_count):
                            stopped = True
                            break

                        self.event_queue.put(("progress", {"value": i - 1, "text": f"Sending {i}/{total_batch} → {rec.name} ({rec.company})…"}))
                        now = dt.datetime.now()
                        ts = now.strftime("%Y-%m-%d %H:%M:%S")
                        date_str = now.strftime("%Y-%m-%d")

                        try:
                            item_bytes, item_fname, _ = locked_pdfs[i - 1]
                            msg = core.build_message(
                                gmail_address=sender_addr,
                                sender_name=cfg.sender_name,
                                recipient_email=rec.email,
                                subject=subj,
                                body=body,
                                resume_bytes=item_bytes,
                                resume_filename=item_fname,
                            )
                            sender.send(msg)
                        except core.AUTH_ERRORS as exc:
                            self.event_queue.put(("log", {"text": f"[ERR] {core.format_auth_error(spec.key, exc)} Stopping batch.", "tag": "err"}))
                            failed_count += 1
                            break
                        except Exception as exc:
                            failed_count += 1
                            err_text = f"{type(exc).__name__}: {exc}"
                            rows_snapshot[rec.row_index][col_map_snapshot["status"]] = "failed"
                            core.append_sent_log(
                                log_path_snapshot,
                                timestamp=ts,
                                date_str=date_str,
                                email=rec.email,
                                name=rec.name,
                                company=rec.company,
                                role=rec.role,
                                status="failed",
                                error=err_text,
                            )
                            self.event_queue.put(("row_update", {"idx": rec.row_index, "status": "failed", "sent_at": ""}))
                            self.event_queue.put(("log", {"text": f"[{i}/{total_batch}] [ERR] {rec.email} — {err_text}", "tag": "err"}))
                        else:
                            sent_count += 1
                            rows_snapshot[rec.row_index][col_map_snapshot["status"]] = "sent"
                            rows_snapshot[rec.row_index][col_map_snapshot["sent_at"]] = ts
                            core.append_sent_log(
                                log_path_snapshot,
                                timestamp=ts,
                                date_str=date_str,
                                email=rec.email,
                                name=rec.name,
                                company=rec.company,
                                role=rec.role,
                                status="sent",
                            )
                            self.event_queue.put(("row_update", {"idx": rec.row_index, "status": "sent", "sent_at": ts}))
                            fup_tag = " [follow-up]" if rec.email.lower() in fup_emails else ""
                            tpl_tag = f" [{item_templates[i - 1]}]" if auto_active and i - 1 < len(item_templates) else ""
                            self.event_queue.put(("log", {"text": f"[{i}/{total_batch}] [OK]  Sent to {rec.name} <{rec.email}> ({rec.company}){tpl_tag}{fup_tag}", "tag": "ok"}))

                        if not core.save_recruiters_csv(csv_path_snapshot, fieldnames_snapshot, rows_snapshot) and not lock_warned:
                            lock_warned = True
                            self.event_queue.put(
                                ("log", {"text": f"[WARN] Could not update {csv_path_snapshot.name} (open in Excel?). Progress IS saved in {log_path_snapshot.name}.", "tag": "warn"})
                            )

                        self.event_queue.put(("progress", {"value": i, "text": f"Processed {i}/{total_batch}…"}))

                        if i < total_batch and cfg.max_delay > 0:
                            delay = random.uniform(cfg.min_delay, cfg.max_delay)
                            self.event_queue.put(("log", {"text": f"         Waiting {delay:.1f}s before next email…", "tag": ""}))
                            remaining_wait = delay
                            while remaining_wait > 0:
                                if wait_if_paused(i, sent_count):
                                    stopped = True
                                    break
                                step = min(0.5, remaining_wait)
                                if self.stop_event.wait(step):
                                    stopped = True
                                    break
                                if not self.pause_event.is_set():
                                    remaining_wait -= step
                                    secs_left = max(0, int(round(remaining_wait)))
                                    self.event_queue.put(("progress", {"value": i, "text": f"Waiting {secs_left}s before email {i + 1}/{total_batch} ({sent_count} sent)…"}))
                            if stopped:
                                break
            except core.AUTH_ERRORS as exc:
                self.event_queue.put(("log", {"text": f"[ERR] {core.format_auth_error(spec.key, exc)}", "tag": "err"}))
            except Exception as exc:
                self.event_queue.put(("log", {"text": f"[ERR] Connection error: {type(exc).__name__}: {exc}", "tag": "err"}))
            finally:
                self.pause_event.clear()
                self.event_queue.put(("batch_done", {"sent": sent_count, "failed": failed_count, "stopped": stopped}))

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def toggle_pause(self) -> None:
        if not self.is_sending_batch or self.stop_event.is_set():
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.btn_pause_send.set_text("Pause")
            self.btn_pause_send.set_variant("secondary")
            self.append_log("[INFO] Resumed sending batch.", "info")
        else:
            self.pause_event.set()
            self.btn_pause_send.set_text("Resume")
            self.btn_pause_send.set_variant("primary")
            self.append_log("[PAUSE] Paused — click Resume to continue or Stop to finish.", "warn")

    def request_stop(self) -> None:
        if self.is_sending_batch and not self.stop_event.is_set():
            self.stop_event.set()
            self.pause_event.clear()
            self.btn_stop_send.set_enabled(False)
            self.btn_pause_send.set_enabled(False)
            self._set_progress(None, "Stopping… (waiting for any active send to finish)")
            self.append_log("[STOP] Stop requested by user.", "warn")

    def _play_completion_sound(self) -> None:
        try:
            if winsound is not None:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            else:
                self.root.bell()
        except Exception:
            pass

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.event_queue.get_nowait()
                if kind == "log":
                    self.append_log(payload["text"], payload.get("tag", ""))
                elif kind == "progress":
                    self._set_progress(payload["value"], payload["text"])
                elif kind == "row_update":
                    idx = payload["idx"]
                    if 0 <= idx < len(self.csv_rows):
                        self.csv_rows[idx][self.csv_col_map["status"]] = payload["status"]
                        if payload["sent_at"]:
                            self.csv_rows[idx][self.csv_col_map["sent_at"]] = payload["sent_at"]
                    self.refresh_all_indicators()
                elif kind == "batch_done":
                    self._set_busy(False)
                    self.refresh_all_indicators()
                    sent, failed, stopped = payload["sent"], payload["failed"], payload["stopped"]
                    label = "Stopped" if stopped else "Finished"
                    summary = f"{label}: {sent} sent  |  {failed} failed"
                    self._set_progress(None, summary)
                    self.append_log(f"--- {summary} ---", "warn" if (stopped or failed) else "ok")
                    self._set_status(summary, self.theme["success"] if (failed == 0 and not stopped) else self.theme["warn"])
                    if not stopped and self.var_alert_on_done.get() and (sent > 0 or failed > 0):
                        self._play_completion_sound()
                        messagebox.showinfo("Batch Complete", f"{summary}\n\nDetails saved to {self.log_path.name}.", parent=self.root)
                elif kind == "test_done":
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode="determinate")
                    self._set_progress(1 if payload["ok"] else 0, f"Test email sent to {payload['to']}" if payload["ok"] else "Test email failed.", maximum=1)
                    self._set_busy(False)
                    if payload["ok"]:
                        self.append_log(f"[OK] Test email sent to {payload['to']} (no recruiters marked sent).", "ok")
                        self._set_status("Test email sent — check your inbox!", self.theme["success"])
                    else:
                        self.append_log(f"[ERR] {payload['err']}", "err")
                        messagebox.showerror("Test Send Failed", payload["err"], parent=self.root)
                elif kind == "login_ok":
                    self._set_busy(False)
                    prov_lbl = payload.get("provider") or core.get_provider_spec(self.var_provider.get()).label
                    self.login_status_lbl.configure(text=f"✓ Connected to {prov_lbl} as {payload['email']}", fg=self.theme["success"])
                    self._set_status(f"{prov_lbl} connection verified!", self.theme["success"])
                    if core.normalize_provider(self.var_provider.get()) == "outlook" and payload.get("email"):
                        if not self.var_gmail.get().strip():
                            self.var_gmail.set(payload["email"])
                        self._refresh_outlook_auth_badge()
                        self.refresh_all_indicators()
                elif kind == "login_err":
                    self._set_busy(False)
                    prov_lbl = payload.get("provider") or core.get_provider_spec(self.var_provider.get()).label
                    self.login_status_lbl.configure(text=f"✗ {payload['msg']}", fg=self.theme["danger"])
                    self._set_status(f"{prov_lbl} login failed — see Settings.", self.theme["danger"])
                elif kind == "outlook_login_ok":
                    self.is_signing_in_outlook = False
                    self._set_busy(False)
                    signed_email = payload.get("email", "")
                    signed_name = payload.get("display_name", "")
                    if signed_email and (not self.var_gmail.get().strip() or core.is_placeholder_sender_email(self.var_gmail.get())):
                        self.var_gmail.set(signed_email)
                    if signed_name and not self.var_sender_name.get().strip():
                        self.var_sender_name.set(signed_name)
                    if self.var_provider.get() != "outlook":
                        self.var_provider.set("outlook")
                    self._sync_provider_ui()
                    self.save_settings()
                    who = signed_email or "Microsoft account"
                    self.login_status_lbl.configure(text=f"✓ Signed in to Outlook as {who} (saved locally).", fg=self.theme["success"])
                    self._set_status(f"Signed in to Outlook as {who}!", self.theme["success"])
                elif kind == "outlook_login_err":
                    self.is_signing_in_outlook = False
                    self._set_busy(False)
                    self._refresh_outlook_auth_badge()
                    if payload.get("cancelled"):
                        self.login_status_lbl.configure(text="Microsoft sign-in cancelled.", fg=self.theme["text_muted"])
                        self._set_status("Microsoft sign-in cancelled.", self.theme["text_secondary"])
                    else:
                        self.login_status_lbl.configure(text=f"✗ Outlook sign-in failed: {payload['msg']}", fg=self.theme["danger"])
                        self._set_status("Outlook sign-in failed — see Settings.", self.theme["danger"])
        except queue.Empty:
            pass
        finally:
            if not self._destroyed:
                self._poll_after_id = self.root.after(100, self._poll_queue)

    def _on_close(self) -> None:
        if self.is_sending_batch:
            if not messagebox.askyesno("Sending in Progress", "Emails are currently being sent. Stop after the current email and close?", parent=self.root):
                return
            self.stop_event.set()
            self.pause_event.clear()
            if self.worker_thread and self.worker_thread.is_alive():
                self.worker_thread.join(timeout=3.0)
        elif self.template_dirty:
            ans = messagebox.askyesnocancel("Unsaved Template", f"Save changes to {self.template_path.name} before closing?", parent=self.root)
            if ans is None:
                return
            if ans is True and not self.save_template():
                return
        self.outlook_cancel_event.set()
        self._destroyed = True
        self._cancel_timers()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    OutreachApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
