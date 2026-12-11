"""Works out who can be emailed and keeps the status pills up to date."""

from __future__ import annotations

import datetime as dt
import random
from pathlib import Path
from typing import Callable

import send_emails as core
import sequence

from gui.constants import TEMPLATES_DIR_NAME
from gui.helpers import is_founder_or_eng_title, prettify_template_stem


class TargetsMixin:
    """Works out who can be emailed and keeps the status pills up to date. Mixed into OutreachApp (see app.py)."""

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
        custom_cols = self._custom_columns()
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
            status_lower = core.normalize_status(status)
            email_lower = email.lower()
            label = email or name or f"row {csv_line}"

            if status_lower == core.BOUNCED:
                skipped.append((csv_line, label, "this address bounced (fix the email with Edit Recruiter)"))
                continue
            if core.is_stage_status(status_lower):
                skipped.append((csv_line, label, f"already marked '{status_lower}'"))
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
                    extra=core.custom_values(row, custom_cols),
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

    def _find_step_template_path(self, preferred_name: str, matches: Callable[[Path], bool]) -> Path | None:
        preferred = (self.base_dir / TEMPLATES_DIR_NAME / preferred_name).resolve()
        if preferred.is_file():
            return preferred
        tpl_dir = self.base_dir / TEMPLATES_DIR_NAME
        if tpl_dir.is_dir():
            for p in sorted(tpl_dir.glob("*.txt")):
                if matches(p):
                    return p.resolve()
        return None

    def _find_followup_template_path(self) -> Path | None:
        return self._find_step_template_path(
            "follow_up.txt", lambda p: core.is_followup_template_path(p) and not sequence.is_final_nudge_template_path(p)
        )

    def _find_final_nudge_template_path(self) -> Path | None:
        return self._find_step_template_path("final_nudge.txt", sequence.is_final_nudge_template_path)

    def _due_steps(self, indices: list[int]) -> list[int | None]:
        """The sequence step each due row is waiting for (sequence.FOLLOW_UP or sequence.FINAL_NUDGE)."""
        c = self.csv_col_map
        steps: list[int | None] = []
        for idx in indices:
            row = self.csv_rows[idx]
            status = core.normalize_status(row[c["status"]])
            steps.append(self._sequence_status(row[c["email"]].strip(), status, self._effective_sent_at(row)).next_step)
        return steps

    def queue_due_followups(self) -> int:
        """1-click: select all due follow-ups, load Follow Up template, and skip PDF attach."""
        if self.is_busy:
            return 0
        # Check the inbox first so people who already answered don't get a follow-up.
        if self._due_followup_indices() and self._should_check_before_followups():
            if self._start_reply_check("followups", then=self.queue_due_followups):
                return 0
        due = self._due_followup_indices()
        if not due:
            self._show_toast("No follow-ups due", subtitle="No unanswered sent contacts have passed your follow-up window.", kind="warn")
            return 0

        steps = self._due_steps(due)
        nudges = steps.count(sequence.FINAL_NUDGE)
        # Open the follow-up template unless every due contact is on the final nudge; the send step
        # picks the right template for each contact either way.
        fup_tpl = None
        if nudges == len(due):
            fup_tpl = self._find_final_nudge_template_path()
        if fup_tpl is None:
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
        extra = f" · {core.template_label(fup_tpl)} template loaded" if switched_tpl and fup_tpl is not None else ""
        if nudges and nudges < len(due):
            extra += f" · {nudges} get the final nudge"
        elif nudges:
            extra += " · all on the final nudge"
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
        self._refresh_csv_chips()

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
            suffix = f"  [{badge}]" if bucket not in ("Ready", "Failed", "Missing Email", "Issues") else ""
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

    def _selected_preview_extra(self) -> dict[str, str]:
        """The active preview row's custom placeholder values (its other CSV columns).

        With no row to show, each column's header stands in for its value."""
        columns = self._custom_columns()
        values = list(self.preview_combo.cget("values"))
        try:
            idx = self.preview_indices[values.index(self.var_preview_choice.get())]
        except (ValueError, IndexError):
            idx = -1
        if idx < 0 or idx >= len(self.csv_rows):
            return dict(columns)
        return core.custom_values(self.csv_rows[idx], columns)

    def update_live_preview(self) -> None:
        t = self.theme
        name, email, company, role, title = self._selected_preview_recruiter()
        extra = self._selected_preview_extra()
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
                extra=extra,
            )
            blank = core.missing_custom_values(subject_tpl, body_tpl, extra)
            if blank:
                cols = self._custom_columns()
                names = ", ".join(f"'{cols.get(k, k)}'" for k in blank)
                self.preview_err_banner.configure(
                    text=f"This contact's {names} is empty, so they'll be skipped when you send. "
                    "Fill it in (Recruiters → Edit, or in the CSV) to email them."
                )
                if not self.preview_err_banner.winfo_manager():
                    self.preview_err_banner.pack(fill="x", pady=(0, self._s(8)), before=self.preview_meta_frame)
            else:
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

        kept, held = core.hold_for_company_cap(pending, self._safe_company_limit(), self.company_sent_today)
        to_send_count = min(len(kept), batch_cap)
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
        if held:
            batch_note = f"{deferred} deferred ({len(held)} by per-company cap)"
        else:
            batch_note = f"{deferred} deferred for later" if deferred > 0 else "Within cap"
        self.metric_batch[1].configure(text=batch_note)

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
            is_followup_tpl = core.is_followup_template_path(self.template_path)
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
