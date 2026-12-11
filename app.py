"""Modern local desktop UI for OutReach (Gmail, Outlook, and Proton Mail).

Zero external dependencies — runs on Python's built-in tkinter/ttk (Tcl/Tk 9+)
and reuses all email, CSV, template, throttling, and logging logic from
send_emails.py so the GUI and CLI stay completely in sync.
"""

from __future__ import annotations

import ctypes
import os
import queue
import shutil
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import keychain
import send_emails as core
import sequence
from welcome_wizard import APP_NAME, WelcomeOverlay, load_brand_logo

from gui.constants import DEFAULT_COLUMNS, GREETING_OPTIONS, THEMES
from gui.dialogs import SentHistoryDialog
from gui.helpers import (
    get_default_base_dir,
    normalize_http_url,
    read_env_dict,
    seed_bundled_starter_files,
    sync_env_to_environ,
    write_env_file,
)
# Importing gui.theme also installs the macOS font-size fix, before any widget exists.
from gui.theme import apply_windows_titlebar_style, create_app_icon, pick_font_family
from gui.widgets import Card, FlatButton, ShortcutsDialog, ToolTip

# Each screen / area of logic is a mixin class in its own file under gui/.
from gui.view_recruiters import RecruitersViewMixin
from gui.view_templates import TemplatesViewMixin
from gui.view_send import SendViewMixin
from gui.view_settings import SettingsViewMixin
from gui.workspace import WorkspaceMixin
from gui.table import TableMixin
from gui.targets import TargetsMixin
from gui.contacts import ContactsMixin
from gui.tasks import TasksMixin
from gui.replies import RepliesMixin
from gui.updates import UpdatesMixin
from gui.data_tools import DataToolsMixin
from gui.view_stats import StatsViewMixin
from gui.scheduler import SchedulerMixin

# Enable crisp high-DPI rendering on Windows before creating Tk root.
if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class OutreachApp(
    RecruitersViewMixin,
    TemplatesViewMixin,
    SendViewMixin,
    SettingsViewMixin,
    WorkspaceMixin,
    TableMixin,
    TargetsMixin,
    ContactsMixin,
    TasksMixin,
    RepliesMixin,
    UpdatesMixin,
    DataToolsMixin,
    StatsViewMixin,
    SchedulerMixin,
):
    """The main window. Each screen and area of logic lives in its own mixin under gui/."""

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
        self.company_sent_today: dict[str, int] = {}  # emails per company (core.company_key) today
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
        self.var_auto_check_replies = tk.BooleanVar(value=True)
        self.var_auto_check_updates = tk.BooleanVar(value=True)
        self.var_warn_off_hours = tk.BooleanVar(value=True)
        self.var_check_domains = tk.BooleanVar(value=True)
        self._update_check_running = False
        self._reply_check_running = False
        self._reply_check_mode = ""
        self._reply_check_then = None
        self._last_reply_check = 0.0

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
        self.var_company_limit = tk.StringVar(value=str(core.DEFAULT_COMPANY_DAILY_LIMIT))
        self.var_min_delay = tk.StringVar()
        self.var_max_delay = tk.StringVar()
        self.var_followup_days = tk.StringVar(value=str(core.DEFAULT_FOLLOWUP_DAYS))
        self.var_final_nudge_days = tk.StringVar(value=str(sequence.DEFAULT_FINAL_NUDGE_DAYS))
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

        self.keychain = keychain.system_keychain()  # None: passwords stay in .env
        self.keychain_problem = ""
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
        self.var_company_limit.trace_add("write", lambda *_: self._if_ready(self.refresh_send_summary))
        self.var_followup_days.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))
        self.var_final_nudge_days.trace_add("write", lambda *_: self._if_ready(self.refresh_recruiter_table))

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
        elif not skip_welcome:
            self.root.after(2500, self._auto_check_replies_on_start)
            self.root.after(4000, self._auto_check_for_updates)
            self.root.after(1200, self._offer_schedule_restore)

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
        self.root.bind_all("<Control-Key-5>", lambda _e: self._shortcut_view("stats"))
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
        merged.setdefault("COMPANY_DAILY_LIMIT", str(self._safe_company_limit()))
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
            write_env_file(self.env_path, merged)  # a password typed here moves to the keychain in load_settings below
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
        for attr in ("_poll_after_id", "_greeting_after_id", "_toast_after_id", "_schedule_after_id"):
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
            self._refresh_schedule_banner()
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
            ("stats", "Stats", "Replies & weekly sends"),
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
        tk.Label(footer, text="Credentials stay on\nthis computer only.", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left").pack(fill="x", pady=(2, self._s(6)))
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
        self._build_stats_view()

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
        elif key == "stats":
            self.refresh_stats()


def main() -> int:
    root = tk.Tk(className=APP_NAME)  # the window class Linux desktops match to the menu entry
    OutreachApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
