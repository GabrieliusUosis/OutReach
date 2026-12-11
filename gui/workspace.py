"""Loads and saves settings, the contacts CSV and templates."""

from __future__ import annotations

import datetime as dt
import json
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import keychain
import send_emails as core
import sequence

from gui.constants import DEFAULT_COLUMNS, GREETING_OPTIONS, TEMPLATES_DIR_NAME
from gui.dialogs import OutlookSetupGuideDialog, TemplateNameDialog
from gui.widgets import FlatButton
from gui.helpers import list_available_templates, normalize_http_url, open_local_file, read_env_dict, sync_env_to_environ, write_env_file


# .env keys that hold passwords (Outlook signs in with Microsoft instead).
PASSWORD_KEYS = tuple(pw for _, pw in core.PROVIDER_ENV_KEYS.values() if pw)

class WorkspaceMixin:
    """Loads and saves settings, the contacts CSV and templates. Mixed into OutreachApp (see app.py)."""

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
            self.lbl_smtp_hint.configure(text=f"{spec.hint} {self._password_storage_note()}")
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

    # =========================================================================
    # PASSWORDS IN THE SYSTEM KEYCHAIN
    # =========================================================================
    def _move_passwords_to_keychain(self) -> None:
        """Passwords still in .env (an older version, or typed in by hand) go to the keychain, and .env keeps blanks."""
        if self.keychain is None:
            return
        provider = core.normalize_provider(self.env_data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))
        moving = {}
        for pkey in core.PROVIDER_KEYS:
            _, pw_key = core.get_provider_env_keys(pkey)
            if pw_key is None:
                continue
            _, pw = core.extract_provider_credentials(self.env_data, pkey, active_provider=provider)
            pw = core.normalize_password(pkey, pw)
            if pw:
                moving[pw_key] = pw
        if not moving:
            return
        try:
            for key, pw in moving.items():
                self.keychain.set(key, pw)
        except keychain.KeychainError as exc:
            self.keychain_problem = str(exc)
            return
        data = dict(self.env_data)
        data.pop("EMAIL_PASSWORD", None)
        for key in moving:
            data[key] = ""
        try:
            write_env_file(self.env_path, data, passwords_in=self.keychain.name)
        except OSError:
            return  # still readable from .env; the keychain copy is used once .env is saved
        self.env_data = read_env_dict(self.env_path)

    def _store_passwords(self, data: dict[str, str]) -> None:
        """Save Settings: passwords go to the keychain and are blanked in `data`; a cleared one is removed."""
        if self.keychain is None:
            return
        self.keychain_problem = ""
        for key in PASSWORD_KEYS:
            secret = data.get(key, "")
            try:
                if secret:
                    self.keychain.set(key, secret)
                    data[key] = ""
                else:
                    self.keychain.delete(key)
            except keychain.KeychainError as exc:
                self.keychain_problem = str(exc)  # this one stays in .env

    def _keychain_in_use(self) -> str:
        """The keychain's name when it holds the passwords (for the note in .env), else ""."""
        return self.keychain.name if self.keychain is not None and not self.keychain_problem else ""

    def _password_storage_note(self) -> str:
        if self.keychain is None:
            return "Saved in the .env file in your data folder."
        if self.keychain_problem:
            return f"Saved in .env: {self.keychain.name} couldn't be used ({self.keychain_problem})."
        return f"Saved in {self.keychain.name}, not in .env."

    def load_settings(self) -> None:
        self.env_data = read_env_dict(self.env_path)
        self._move_passwords_to_keychain()
        provider = core.normalize_provider(self.env_data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))
        self.var_provider.set(provider)
        with_passwords = dict(self.env_data)
        keychain.fill_missing(with_passwords, PASSWORD_KEYS, self.keychain)

        # Populate isolated per-provider email/password slots (never bleed across providers)
        outlook_cid = self.env_data.get("OUTLOOK_CLIENT_ID", "").strip() or core.DEFAULT_OUTLOOK_CLIENT_ID
        self._provider_creds = {}
        for pkey in core.PROVIDER_KEYS:
            pe, pp = core.extract_provider_credentials(with_passwords, pkey, active_provider=provider)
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
        self.var_company_limit.set(self.env_data.get("COMPANY_DAILY_LIMIT", str(core.DEFAULT_COMPANY_DAILY_LIMIT)))
        min_d = self.env_data.get("MIN_DELAY_SECONDS", str(int(core.DEFAULT_MIN_DELAY)))
        max_d = self.env_data.get("MAX_DELAY_SECONDS", str(int(core.DEFAULT_MAX_DELAY)))
        self.var_min_delay.set(min_d)
        self.var_max_delay.set(max_d)
        self.var_send_min_delay.set(min_d)
        self.var_send_max_delay.set(max_d)
        self.var_followup_days.set(self.env_data.get("FOLLOWUP_DAYS", str(core.DEFAULT_FOLLOWUP_DAYS)))
        self.var_final_nudge_days.set(self.env_data.get("FINAL_NUDGE_DAYS", str(sequence.DEFAULT_FINAL_NUDGE_DAYS)))
        auto_replies = self.env_data.get("AUTO_CHECK_REPLIES", "true").strip().lower()
        self.var_auto_check_replies.set(auto_replies not in ("false", "0", "no", "off"))
        warn_hours = self.env_data.get("WARN_OUTSIDE_WORK_HOURS", "true").strip().lower()
        self.var_warn_off_hours.set(warn_hours not in ("false", "0", "no", "off"))
        check_domains = self.env_data.get("CHECK_EMAIL_DOMAINS", "true").strip().lower()
        self.var_check_domains.set(check_domains not in ("false", "0", "no", "off"))
        auto_updates = self.env_data.get("CHECK_FOR_UPDATES", "true").strip().lower()
        self.var_auto_check_updates.set(auto_updates not in ("false", "0", "no", "off"))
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

    def _safe_company_limit(self) -> int:
        """Most emails to one company per day; 0 = no limit."""
        try:
            v = int(self.var_company_limit.get().strip())
            return v if v >= 0 else core.DEFAULT_COMPANY_DAILY_LIMIT
        except ValueError:
            return core.DEFAULT_COMPANY_DAILY_LIMIT

    def _safe_followup_days(self) -> int:
        try:
            v = int(self.var_followup_days.get().strip())
            return v if v >= 1 else core.DEFAULT_FOLLOWUP_DAYS
        except ValueError:
            return core.DEFAULT_FOLLOWUP_DAYS

    def _safe_final_nudge_days(self) -> int:
        """Days after the follow-up before the final nudge; 0 turns the final nudge off."""
        try:
            v = int(self.var_final_nudge_days.get().strip())
            return v if v >= 0 else sequence.DEFAULT_FINAL_NUDGE_DAYS
        except ValueError:
            return sequence.DEFAULT_FINAL_NUDGE_DAYS

    def _sequence(self) -> sequence.Sequence:
        return sequence.Sequence(self._safe_followup_days(), self._safe_final_nudge_days())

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
        raw_company = self.var_company_limit.get().strip() or str(core.DEFAULT_COMPANY_DAILY_LIMIT)
        try:
            company_limit = int(raw_company)
        except ValueError as exc:
            raise ValueError(f"Per-company limit must be a whole number (got {raw_company!r}).") from exc
        if company_limit < 0:
            raise ValueError("Per-company limit cannot be negative (0 means no limit).")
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
            company_daily_limit=company_limit,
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
            "COMPANY_DAILY_LIMIT": str(cfg.company_daily_limit),
            "MIN_DELAY_SECONDS": f"{cfg.min_delay:g}",
            "MAX_DELAY_SECONDS": f"{cfg.max_delay:g}",
            "FOLLOWUP_DAYS": str(self._safe_followup_days()),
            "FINAL_NUDGE_DAYS": str(self._safe_final_nudge_days()),
            "SIGNATURE_GITHUB": cfg.signature_github,
            "SIGNATURE_LINKEDIN": cfg.signature_linkedin,
            "SIGNATURE_PORTFOLIO": cfg.signature_portfolio,
            "UI_THEME": self.theme_name,
            "USER_FIELD": self.user_field,
            "ONBOARDING_COMPLETED": "true" if self.onboarding_completed else "false",
            "AUTO_CHECK_REPLIES": "true" if self.var_auto_check_replies.get() else "false",
            "WARN_OUTSIDE_WORK_HOURS": "true" if self.var_warn_off_hours.get() else "false",
            "CHECK_EMAIL_DOMAINS": "true" if self.var_check_domains.get() else "false",
            "CHECK_FOR_UPDATES": "true" if self.var_auto_check_updates.get() else "false",
        }
        for key in ("LAST_UPDATE_CHECK", "NOTIFIED_UPDATE_VERSION"):
            if (self.env_data.get(key) or "").strip():
                data[key] = self.env_data[key].strip()
        # Keep hand-set IMAP overrides for reply checking.
        for key in ("IMAP_HOST", "IMAP_PORT", "IMAP_SECURITY"):
            if (self.env_data.get(key) or "").strip():
                data[key] = self.env_data[key].strip()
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

        self._store_passwords(data)
        stored = bool(self._keychain_in_use())
        try:
            write_env_file(self.env_path, data, passwords_in=self._keychain_in_use())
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
        if show_toast and self.keychain is not None and self.keychain_problem:
            self._show_toast("✓ Settings saved", subtitle=f"Password kept in {self.env_path.name}: {self.keychain.name} couldn't be used.", kind="warn")
        elif show_toast:
            where = f" · password in {self.keychain.name}" if stored and cfg.provider_key != "outlook" else ""
            self._show_toast("✓ Settings saved", subtitle=f"Updated {self.env_path.name} locally{where}.")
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
                text="Recommended: 20–40 emails/day with 25–60s random delays. Follow-ups: one after the first email, "
                "then an optional final nudge (0 days = none), stopping as soon as someone replies.",
                fg=t["text_muted"],
            )

    def _custom_columns(self) -> dict[str, str]:
        """CSV columns templates can use as {placeholders}, as {placeholder name: header}."""
        return core.custom_placeholder_columns(getattr(self, "csv_fieldnames", []))

    def _refresh_csv_chips(self) -> None:
        """Rebuild the template editor's chips for the CSV's own columns ({event}, {referrer}...)."""
        row = getattr(self, "tpl_csv_chip_row", None)
        if row is None:
            return
        columns = self._custom_columns()
        if getattr(self, "_csv_chip_columns", None) == columns:
            return  # nothing changed: refresh_all_indicators runs often
        self._csv_chip_columns = columns
        t = self.theme
        for child in row.winfo_children():
            child.destroy()
        lbl = tk.Label(row, text="From CSV:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold"))
        lbl.pack(side="left", padx=(0, self._s(5)))
        if not columns:
            hint = tk.Label(
                row,
                text="add a column to your CSV (e.g. event) to use it as {event}",
                bg=t["surface"],
                fg=t["text_muted"],
                font=(self.ui_font, 8),
            )
            hint.pack(side="left")
            return
        shown = list(columns.items())[:6]
        for key, header in shown:
            token = f"{{{key}}}"
            cb = FlatButton(row, token, lambda tok=token: self._insert_placeholder(tok), t, variant="chip", font_spec=(self.mono_font, 8), padx=self._s(5), pady=1)
            cb.pack(side="left", padx=(0, self._s(4)))
            self._tip(cb, f"Fills in each contact's '{header}' column. Contacts with it empty are skipped when you send.")
        if len(columns) > len(shown):
            more = ", ".join(f"{{{k}}}" for k in list(columns)[len(shown):])
            extra_lbl = tk.Label(row, text=f"+{len(columns) - len(shown)} more", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8))
            extra_lbl.pack(side="left")
            self._tip(extra_lbl, f"Also available: {more}")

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
        self.company_sent_today = core.company_sends_on(self.log_path, today_str)
        self.sent_counts = sequence.sent_counts(self.log_path)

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
            core.validate_template_syntax(subject, body, self._custom_columns())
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
