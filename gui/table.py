"""Contact table: status badges, sorting, filtering and selection."""

from __future__ import annotations

import datetime as dt
import webbrowser
import tkinter as tk
from tkinter import messagebox

import jobs
import send_emails as core
import sequence

from gui.constants import AUDIENCE_OPTIONS, FILTER_OPTIONS, OPTIONAL_FILTER_PILLS, PRIMARY_FILTER_PILLS, STAGES, STATUS_SORT_ORDER
from gui.helpers import is_founder_or_eng_title, normalize_http_url


class TableMixin:
    """Contact table: status badges, sorting, filtering and selection. Mixed into OutreachApp (see app.py)."""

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

    def _sequence_status(self, email: str, status: str, sent_at: str) -> sequence.SequenceStatus:
        """Where a sent contact is in the follow-up sequence (status is the normalized CSV status)."""
        counts = {} if self.var_ignore_log.get() else getattr(self, "sent_counts", {})
        sends = max(sequence.sends_for(email, status, counts), sequence.FIRST_EMAIL)
        return self._sequence().status(sends, core.parse_sent_datetime(sent_at))

    def _row_status_info(self, idx: int, seen_emails: set[str]) -> tuple[str, str, str, str]:
        """Return (filter_bucket, display_badge, tree_tag, effective_sent_at)."""
        row = self.csv_rows[idx]
        c = self.csv_col_map
        name = row[c["name"]].strip()
        email = row[c["email"]].strip()
        company = row[c["company"]].strip()
        status = core.normalize_status(row[c["status"]])
        email_lower = email.lower()
        eff_sent_at = self._effective_sent_at(row)

        for stage_value, stage_label, stage_tag in STAGES:
            if status == stage_value:
                badge = "★ Replied" if stage_value == "replied" else stage_label
                return stage_label, badge, stage_tag, eff_sent_at

        in_log = (not self.var_ignore_log.get()) and (email_lower in self.logged_sent_emails)
        if status == "sent" or in_log:
            step = self._sequence_status(email, status, eff_sent_at)
            if step.is_due(dt.date.today()):
                elapsed = core.days_since_sent(eff_sent_at)
                return "Follow-up", f"{sequence.DUE_BADGES[step.next_step]} ({elapsed}d)", "followup", eff_sent_at
            if step.finished:
                badge = "Sequence done"
            elif step.sends >= sequence.FOLLOW_UP:
                badge = "✓ Followed up"
            else:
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
        deadline_col = c.get(jobs.DEADLINE)
        today = dt.date.today()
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
            deadline_raw = row[deadline_col].strip() if deadline_col else ""
            deadline_day = jobs.parse_deadline(deadline_raw)
            deadline_disp = jobs.describe(deadline_day, today) if deadline_day else deadline_raw

            if query and query not in f"{name} {email} {company} {title} {raw_role} {badge} {notes}".lower():
                continue

            display_entries.append(
                {
                    "idx": idx,
                    "values": (name, email, company, title, role_disp, deadline_disp, badge, sent_disp, li_disp, notes),
                    "tag": tag,
                    "sort": {
                        "name": name.lower(),
                        "email": email.lower(),
                        "company": company.lower(),
                        "title": title.lower(),
                        "role": (raw_role or default_role).lower(),
                        # Soonest first; unreadable dates next, then contacts without one.
                        "deadline": (0, deadline_day.isoformat()) if deadline_day else ((1, deadline_raw.lower()) if deadline_raw else (2, "")),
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
        for _value, stage_label, _tag in STAGES[1:]:
            if counts[stage_label]:
                parts.append(f"{counts[stage_label]} {stage_label.lower()}")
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
        has_job = any(bool(self._row_job_link(i)) for i in self._selected_row_indices())
        self.rec_menu.entryconfigure("Open Job Posting ↗", state="normal" if has_job else "disabled")
        try:
            self.rec_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.rec_menu.grab_release()

    def _popup_stage_menu(self) -> None:
        """Show the Set Stage menu under the toolbar's Stage button."""
        if not self._selected_row_indices():
            self._set_status("Select one or more rows first, then choose a stage.", self.theme["text_secondary"])
            return
        btn = self.btn_stage_rec
        try:
            self.stage_menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())
        finally:
            self.stage_menu.grab_release()

    def _open_url_safe(self, raw_url: str) -> None:
        try:
            url = normalize_http_url(raw_url)
            if url:
                webbrowser.open(url)
                self._set_status(f"Opened {url}", self.theme["text_secondary"])
        except ValueError as exc:
            messagebox.showerror("Invalid URL", str(exc), parent=self.root)

    def _row_job_link(self, idx: int) -> str:
        col = self.csv_col_map.get(jobs.JOB_LINK)
        if not col or idx < 0 or idx >= len(self.csv_rows):
            return ""
        return (self.csv_rows[idx].get(col) or "").strip()

    def open_selected_job_posting(self) -> None:
        for idx in self._selected_row_indices():
            url = self._row_job_link(idx)
            if url:
                self._open_url_safe(url)
                return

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
