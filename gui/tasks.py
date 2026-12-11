"""Activity log and background work: test sends, batch sending and connection checks."""

from __future__ import annotations

import datetime as dt
import queue
import random
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import Callable, TypeVar

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]

import domain_check
import jobs
import schedule
import send_emails as core
import sequence

from gui.constants import TEMPLATES_DIR_NAME
from gui.dialogs import ChoiceDialog, ConfirmSendDialog, ScheduleDialog
from gui.helpers import is_founder_or_eng_title, prettify_template_stem
from gui.scheduler import BatchEntry

T = TypeVar("T")


class TasksMixin:
    """Activity log and background work: test sends, batch sending and connection checks. Mixed into OutreachApp (see app.py)."""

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
            self.btn_schedule,
            self.btn_send_test,
            self.btn_verify_login,
            self.btn_save_settings,
            self.btn_add_rec,
            self.btn_import_rec,
            self.btn_edit_rec,
            self.btn_replied_rec,
            self.btn_stage_rec,
            self.btn_check_replies,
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

        if not self.var_auto_template.get() or fdr_path is None or core.is_followup_template_path(active_res):
            return (editor_subject, editor_body), active_lbl, None, None

        fdr_lbl = prettify_template_stem(fdr_path.stem)
        if active_res == fdr_path:
            default_path = (self.base_dir / core.DEFAULT_TEMPLATE).resolve()
            if not default_path.is_file():
                return (editor_subject, editor_body), fdr_lbl, None, None
            rec_subj, rec_body = core.load_template(default_path)
            core.validate_template_syntax(rec_subj, rec_body, self._custom_columns())
            return (rec_subj, rec_body), "Default", (editor_subject, editor_body), fdr_lbl

        fdr_subj, fdr_body = core.load_template(fdr_path)
        core.validate_template_syntax(fdr_subj, fdr_body, self._custom_columns())
        return (editor_subject, editor_body), active_lbl, (fdr_subj, fdr_body), fdr_lbl

    def _sequence_step_templates(self, editor_subject: str, editor_body: str) -> dict[int, tuple[str, str, str, Path]]:
        """With a follow-up or final-nudge template open, the template each sequence step uses.

        The open template (with any unsaved edits) covers its own step; the other step's template is read
        from disk, so one batch can mix follow-ups and final nudges. Empty for any other template.
        """
        active = self.template_path.resolve()
        if not core.is_followup_template_path(active):
            return {}
        nudge_open = sequence.is_final_nudge_template_path(active)
        active_step, other_step = (sequence.FINAL_NUDGE, sequence.FOLLOW_UP) if nudge_open else (sequence.FOLLOW_UP, sequence.FINAL_NUDGE)
        steps = {active_step: (editor_subject, editor_body, core.template_label(active), active)}
        other = self._find_followup_template_path() if nudge_open else self._find_final_nudge_template_path()
        if other is not None and other != active:
            subj, body = core.load_template(other)
            core.validate_template_syntax(subj, body, self._custom_columns())
            steps[other_step] = (subj, body, core.template_label(other), other)
        return steps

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
        deadline_col = self.csv_col_map.get(jobs.DEADLINE)
        today = dt.date.today()
        closed: list[str] = []
        for idx, (rec, subj, body) in enumerate(items):
            tw = core.check_email_typo(rec.email)
            if tw:
                warnings.append(f"{rec.name}: {tw}")
            if deadline_col and 0 <= rec.row_index < len(self.csv_rows):
                day = jobs.parse_deadline(self.csv_rows[rec.row_index].get(deadline_col) or "")
                if day is not None and jobs.has_closed(day, today):
                    closed.append(f"{rec.name} ({jobs.short_day(day, today)})")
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
        if closed:
            more = f" and {len(closed) - 4} more" if len(closed) > 4 else ""
            warnings.append(f"The application deadline has passed for: {', '.join(closed[:4])}{more}.")
        return warnings

    def _ask_choice(self, title: str, heading: str, message: str, choices: list[tuple[str, str, str]]) -> str | None:
        """Show a themed question with labelled buttons and wait. The chosen key, or None if closed."""
        dlg = ChoiceDialog(self.root, self.ui_font, self.theme, self.dpi_scale, title=title, heading=heading, message=message, choices=choices)
        self.root.wait_window(dlg)
        return dlg.result

    def _confirm_send_time(self, now: dt.datetime | None = None) -> str:
        """Late at night or at the weekend, suggest scheduling for a better time.
        Returns "send", "schedule" (for core.next_good_send_time) or "cancel"."""
        if not self.var_warn_off_hours.get():
            return "send"
        warning = core.send_time_warning(now)
        if not warning:
            return "send"
        now = now or dt.datetime.now()
        best = core.next_good_send_time(now)
        choice = self._ask_choice(
            "Send Outside Working Hours?",
            "Send later instead?",
            f"{warning}\n\nOutReach can send them {schedule.describe(best, now)} instead, as long as it's open then.\n\n"
            "(You can turn this check off in Settings.)",
            [
                ("schedule", f"Schedule for {best:%a} {best:%H:%M}", "primary"),
                ("send", "Send Now Anyway", "secondary"),
                ("cancel", "Cancel", "secondary"),
            ],
        )
        if choice in ("schedule", "send"):
            return choice
        self._set_status(f"Not sent. A good time to send: {core.describe_send_time(best, now)}.", self.theme["text_secondary"])
        return "cancel"

    def _wait_for_background(self, fn: Callable[[], T], status: str) -> T | None:
        """Run fn on a worker thread while the window stays responsive. None if it failed or the app closed."""
        done = threading.Event()
        box: dict[str, T] = {}

        def run() -> None:
            try:
                box["value"] = fn()
            except Exception:  # a failed check must never block sending
                pass
            finally:
                done.set()

        threading.Thread(target=run, daemon=True).start()
        if not done.wait(0.15):  # most checks finish (or hit the cache) before there's anything to show
            finished = tk.BooleanVar(master=self.root, value=False)

            def poll() -> None:
                if done.is_set():
                    finished.set(True)
                else:
                    self.root.after(50, poll)

            self._set_busy(True)
            self._set_status(status, self.theme["text_secondary"])
            try:
                self.root.after(50, poll)
                self.root.wait_variable(finished)
            except tk.TclError:  # window closed while waiting
                return None
            finally:
                if self.root.winfo_exists():
                    self._set_busy(False)
        return box.get("value")

    def _drop_missing_details(
        self,
        recs: list[core.RecruiterRow],
        pick_tpl: Callable[[core.RecruiterRow], tuple[str, str, str, Path]],
    ) -> list[core.RecruiterRow] | None:
        """Offer to skip contacts with nothing in a CSV column their template uses (their email
        would have a gap in it). Returns the contacts to send to, or None to cancel the send."""
        cols = self._custom_columns()
        blanks: dict[int, list[str]] = {}
        for rec in recs:
            st, bt, _, _ = pick_tpl(rec)
            missing = core.missing_custom_values(st, bt, rec.extra)
            if missing:
                blanks[rec.row_index] = [cols.get(k, k) for k in missing]
        if not blanks:
            return recs
        bad = [r for r in recs if r.row_index in blanks]
        good = [r for r in recs if r.row_index not in blanks]
        lines = "\n".join(f"•  {r.name} <{r.email}>: no {', '.join(blanks[r.row_index])}" for r in bad[:8])
        if len(bad) > 8:
            lines += f"\n…and {len(bad) - 8} more"
        fix = "Fill in the column (double-click a row to edit it, or edit the CSV) and try again."
        if not good:
            messagebox.showwarning(
                "Details Missing",
                f"Your template uses a column that's empty for {'this contact' if len(bad) == 1 else 'these contacts'}:\n\n"
                f"{lines}\n\n{fix}",
                parent=self.root,
            )
            self._set_status("Not sent: details the template needs are missing.", self.theme["text_secondary"])
            return None
        go = messagebox.askyesno(
            "Some Details Missing",
            f"Your template uses a column that's empty for {len(bad)} of {len(recs)} contacts, "
            f"so their email would have a gap in it:\n\n{lines}\n\n"
            f"Skip {'it' if len(bad) == 1 else 'them'} and continue with the other {len(good)}?\n\n{fix}",
            parent=self.root,
        )
        if not go:
            return None
        for r in bad:
            self.append_log(f"Skipped {r.name} <{r.email}>: no {', '.join(blanks[r.row_index])}", "warn")
        return good

    def _drop_undeliverable(self, recs: list[core.RecruiterRow]) -> list[core.RecruiterRow] | None:
        """Look up each recipient's email domain and offer to skip the ones that would bounce.
        Returns the contacts to send to, or None to cancel the send."""
        if not self.var_check_domains.get() or not recs:
            return recs
        problems = self._wait_for_background(
            lambda: domain_check.find_undeliverable(r.email for r in recs),
            f"Checking {len(recs)} email address(es)…",
        )
        if not problems:
            return recs
        reasons = {email.lower(): reason for email, reason in problems}
        bad = [r for r in recs if r.email.lower() in reasons]
        good = [r for r in recs if r.email.lower() not in reasons]
        lines = "\n".join(f"•  {r.name} <{r.email}>: {reasons[r.email.lower()]}" for r in bad[:8])
        if len(bad) > 8:
            lines += f"\n…and {len(bad) - 8} more"
        if not good:
            messagebox.showwarning(
                "Emails Would Bounce",
                f"None of these addresses can receive email:\n\n{lines}\n\n"
                "Check the addresses (double-click a row to edit it) and try again.\n\n"
                "(You can turn this check off in Settings.)",
                parent=self.root,
            )
            self._set_status("Not sent: the email domains don't exist.", self.theme["text_secondary"])
            return None
        go = messagebox.askyesno(
            "Some Emails Would Bounce",
            f"{len(bad)} of {len(recs)} addresses can't receive email:\n\n{lines}\n\n"
            f"Skip {'it' if len(bad) == 1 else 'them'} and continue with the other {len(good)}?\n\n"
            "Skipped rows stay as they are so you can fix the address. You can turn this check off in Settings.",
            icon="warning",
            default="yes",
            parent=self.root,
        )
        if not go:
            self._set_status("Not sent.", self.theme["text_secondary"])
            return None
        for r in bad:
            self.append_log(f"Skipped {r.name} <{r.email}>: {reasons[r.email.lower()]}", "warn")
        return good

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
            extra = self._selected_preview_extra()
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
                extra=extra,
            )
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Cannot Send Test Email", str(exc), parent=self.root)
            return

        test_warns: list[str] = []
        blank = core.missing_custom_values(used_subj_tpl, used_body_tpl, extra)
        if blank:
            cols = self._custom_columns()
            names = ", ".join(f"'{cols.get(k, k)}'" for k in blank)
            test_warns.append(f"This contact's {names} is empty, so the email has a gap (a real send skips them).")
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

    def start_live_send(self, *, schedule_mode: bool = False, preset: schedule.SchedulePlan | None = None) -> None:
        """Review and send now, or (schedule_mode) review and schedule for later.
        `preset` pre-fills the Schedule dialog when setting up a saved schedule again."""
        if self.is_busy or self._schedule_blocks_new_send():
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
            if remaining <= 0 and not schedule_mode:
                if not messagebox.askyesno(
                    "Daily Limit Reached",
                    f"You have already sent {self.sent_today}/{cfg.daily_limit} emails today.\n\n"
                    "Schedule this batch for another day instead? (Or adjust Daily Cap in Settings.)",
                    parent=self.root,
                ):
                    return
                schedule_mode = True
            # No company gets more than its daily share (today's earlier sends count when sending now).
            kept, held = core.hold_for_company_cap(
                pending, cfg.company_daily_limit, {} if schedule_mode else self.company_sent_today
            )
            if not kept and not schedule_mode:
                if not messagebox.askyesno(
                    "Company Limit Reached",
                    f"Every ready contact is at a company that already got {cfg.company_daily_limit} "
                    f"email(s) today: {core.describe_held(held)}.\n\n"
                    "Schedule this batch for another day instead? (Or change 'Per company' in Settings.)",
                    parent=self.root,
                ):
                    return
                schedule_mode = True
                kept, held = core.hold_for_company_cap(pending, cfg.company_daily_limit)
            # A scheduled batch can use a whole day's allowance; it's checked again on the day it goes out.
            day_cap = cfg.daily_limit if schedule_mode else remaining
            cap = min(day_cap, run_limit) if run_limit is not None else day_cap
            to_send = kept[:cap]

            core.validate_template_syntax(subject_tpl, body_tpl, self._custom_columns())
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Cannot Start Send", str(exc), parent=self.root)
            return

        quick_start: dt.datetime | None = None  # chosen from the off-hours question: no Schedule dialog needed
        if not schedule_mode:
            when_choice = self._confirm_send_time()
            if when_choice == "cancel":
                return
            if when_choice == "schedule":
                schedule_mode = True
                quick_start = core.next_good_send_time(dt.datetime.now())
        checked = self._drop_undeliverable(to_send)
        if checked is None:
            return
        to_send = checked

        greeting_override = self._selected_greeting_override()
        sig_text = cfg.signature
        try:
            rec_pair, rec_label, fdr_pair, fdr_label = self._resolve_batch_templates(subject_tpl, body_tpl)
            rec_tpl_path, fdr_tpl_path = self._resolve_batch_template_paths()
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Template Error", str(exc), parent=self.root)
            return

        auto_active = fdr_pair is not None and fdr_label is not None and fdr_tpl_path is not None
        try:
            step_tpls = self._sequence_step_templates(subject_tpl, body_tpl) if fup_emails else {}
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Template Error", str(exc), parent=self.root)
            return

        def pick_tpl(rec: core.RecruiterRow) -> tuple[str, str, str, Path]:
            if step_tpls and rec.email.lower() in fup_emails:
                step = self._sequence_status(rec.email, core.normalize_status(rec.status), rec.sent_at).next_step
                if step in step_tpls:
                    return step_tpls[step]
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
                extra=rec.extra,
            )

        to_send = self._drop_missing_details(to_send, pick_tpl)
        if to_send is None:
            return

        pdf_cache: dict[Path | None, tuple[bytes | None, str | None, str]] = {}
        item_templates: list[str] = []
        item_pdfs: list[tuple[bytes | None, str | None, str]] = []
        template_by_email: dict[str, str] = {}  # recorded in sent_log.csv for the Stats screen
        try:
            for rec in to_send:
                _, _, t_lbl, t_path = pick_tpl(rec)
                item_templates.append(t_lbl)
                template_by_email[rec.email.lower()] = core.template_label(t_path)
                item_pdfs.append(self._load_validated_pdf_for_template(t_path, cfg.max_attachment_bytes, pdf_cache))
        except (ValueError, FileNotFoundError) as exc:
            messagebox.showerror("Cannot Start Send", str(exc), parent=self.root)
            return

        mixed_steps = len(set(item_templates)) > 1  # e.g. follow-ups and final nudges in one batch
        per_item_templates = auto_active or mixed_steps
        unique_att_labels = list(dict.fromkeys(st for _, _, st in item_pdfs))
        resume_status = unique_att_labels[0] if len(unique_att_labels) == 1 else f"Mixed ({len(unique_att_labels)} PDF settings — see preview)"
        item_att_labels = [st for _, _, st in item_pdfs]
        item_has_pdf = [b is not None for b, _, _ in item_pdfs]

        rendered_items = [(rec, *render_one(rec)) for rec in to_send]
        safety_warnings = self._collect_safety_warnings(rendered_items, item_has_pdf)
        if held:
            safety_warnings.append(
                f"{len(held)} contact(s) held for another day so no company gets more than "
                f"{cfg.company_daily_limit} email(s) {'that day' if schedule_mode else 'today'}: {core.describe_held(held)}"
            )
        has_variations = (
            "[[" in rec_pair[0]
            or "[[" in rec_pair[1]
            or (fdr_pair is not None and ("[[" in fdr_pair[0] or "[[" in fdr_pair[1]))
            or any("[[" in st or "[[" in bt for st, bt, _, _ in step_tpls.values())
        )

        spec = cfg.provider_spec
        sender_addr = cfg.effective_email_address
        sender_disp = f"{cfg.sender_name} <{sender_addr}> ({spec.pill_prefix})" if cfg.sender_name else f"{sender_addr} ({spec.pill_prefix})"
        if auto_active:
            f_cnt = sum(1 for lbl in item_templates if lbl == fdr_label)
            r_cnt = len(item_templates) - f_cnt
            tpl_label = f"Auto ({r_cnt} {rec_label} · {f_cnt} {fdr_label})"
        elif mixed_steps:
            tpl_label = " · ".join(f"{item_templates.count(lbl)} {lbl}" for lbl in dict.fromkeys(item_templates))
        else:
            tpl_label = rec_label
        send_times: list[dt.datetime] = []
        schedule_text: str | None = None
        if schedule_mode:
            if quick_start is not None:
                start, spread_until = quick_start, None
            else:
                pick = ScheduleDialog(
                    self.root,
                    self.ui_font,
                    self.theme,
                    self.dpi_scale,
                    count=len(rendered_items),
                    min_gap_seconds=cfg.min_delay,
                    initial_start=preset.start if preset else None,
                    initial_spread_until=preset.end if preset and preset.spread else None,
                )
                self.root.wait_window(pick)
                if pick.result is None:
                    return
                start, spread_until = pick.result
            now = dt.datetime.now()
            if spread_until is not None:
                send_times = schedule.spread_times(start, spread_until, len(rendered_items), min_gap_seconds=cfg.min_delay)
                schedule_text = f"one by one {schedule.describe(start, now)} until about {spread_until:%H:%M}"
            else:
                send_times = [start] * len(rendered_items)
                schedule_text = schedule.describe(start, now)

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
            item_templates=item_templates if per_item_templates else None,
            item_attachments=item_att_labels if len(unique_att_labels) > 1 or any(not x for x in item_has_pdf) else None,
            safety_warnings=safety_warnings or None,
            schedule_text=schedule_text,
        )
        self.root.wait_window(dlg)
        if not dlg.confirmed:
            return

        confirmed_items = list(getattr(dlg, "rendered_items", rendered_items))
        entries = [
            BatchEntry(
                rec=rec,
                subject=subj,
                body=body,
                pdf=item_pdfs[i],
                template_label=template_by_email.get(rec.email.lower(), ""),
                tag=f" [{item_templates[i]}]" if per_item_templates and i < len(item_templates) else "",
                followup=rec.email.lower() in fup_emails,
            )
            for i, (rec, subj, body) in enumerate(confirmed_items)
        ]
        if schedule_mode:
            if send_times[0] < dt.datetime.now():
                send_times = [max(t, dt.datetime.now()) for t in send_times]  # the review took past the start time
            plan = schedule.SchedulePlan(
                emails=[e.rec.email for e in entries],
                times=send_times,
                created=dt.datetime.now().replace(microsecond=0),
                spread=len(set(send_times)) > 1,
                template=tpl_label,
            )
            self._start_schedule(plan, cfg, entries, tpl_label)
            return

        mode_note = "selected rows" if self.var_send_scope.get() == "selected" else "all ready"
        self._launch_batch(
            entries,
            cfg=cfg,
            intro=f"--- Starting batch of {len(entries)} email(s) via {cfg.provider_spec.label} [{mode_note} | template: {tpl_label}] ({len(skipped)} skipped) ---",
        )

    def _launch_batch(self, entries: list[BatchEntry], *, cfg: core.Config, intro: str, scheduled: bool = False) -> None:
        """Send confirmed emails on a worker thread. The contacts snapshot is taken now, not when the
        batch was confirmed, so edits made while a scheduled batch waited are kept."""
        spec = cfg.provider_spec
        sender_addr = cfg.effective_email_address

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
        total_batch = len(entries)
        self._set_progress(0, f"Connecting to {spec.label}… (0 / {total_batch})", maximum=total_batch)
        self.append_log(intro, "info")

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
                    for i, entry in enumerate(entries, start=1):
                        rec, subj, body = entry.rec, entry.subject, entry.body
                        if wait_if_paused(i - 1, sent_count):
                            stopped = True
                            break

                        self.event_queue.put(("progress", {"value": i - 1, "text": f"Sending {i}/{total_batch} → {rec.name} ({rec.company})…"}))
                        now = dt.datetime.now()
                        ts = now.strftime("%Y-%m-%d %H:%M:%S")
                        date_str = now.strftime("%Y-%m-%d")

                        try:
                            item_bytes, item_fname, _ = entry.pdf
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
                                template=entry.template_label,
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
                                template=entry.template_label,
                            )
                            self.event_queue.put(("row_update", {"idx": rec.row_index, "status": "sent", "sent_at": ts}))
                            fup_tag = " [follow-up]" if entry.followup else ""
                            self.event_queue.put(("log", {"text": f"[{i}/{total_batch}] [OK]  Sent to {rec.name} <{rec.email}> ({rec.company}){entry.tag}{fup_tag}", "tag": "ok"}))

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
                self.event_queue.put(("batch_done", {"sent": sent_count, "failed": failed_count, "stopped": stopped, "scheduled": scheduled}))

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
                    if payload.get("scheduled"):
                        self.append_log(f"    {sent} sent  |  {failed} failed", "warn" if (stopped or failed) else "ok")
                        self._on_scheduled_chunk_done(sent, failed, stopped)
                        continue
                    label = "Stopped" if stopped else "Finished"
                    summary = f"{label}: {sent} sent  |  {failed} failed"
                    self._set_progress(None, summary)
                    self.append_log(f"--- {summary} ---", "warn" if (stopped or failed) else "ok")
                    self._set_status(summary, self.theme["success"] if (failed == 0 and not stopped) else self.theme["warn"])
                    if not stopped and self.var_alert_on_done.get() and (sent > 0 or failed > 0):
                        self._play_completion_sound()
                        messagebox.showinfo("Batch Complete", f"{summary}\n\nDetails saved to {self.log_path.name}.", parent=self.root)
                elif kind.startswith("update_"):
                    self._handle_update_event(kind, payload)
                elif kind.startswith("replies_"):
                    self._handle_reply_event(kind, payload)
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
        if self._scheduled is not None and not self.is_sending_batch:
            left = len(self._scheduled.plan.remaining())
            if not messagebox.askyesno(
                "Scheduled Emails Waiting",
                f"{left} scheduled email(s) haven't gone out yet ({self._scheduled.plan.summary(dt.datetime.now())}). "
                "They're only sent while OutReach is open.\n\nClose anyway? OutReach will ask about them next time it opens.",
                icon="warning",
                default="no",
                parent=self.root,
            ):
                return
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
