"""Adding, editing, deleting and importing contacts, with undo."""

from __future__ import annotations

from tkinter import messagebox

import jobs
import send_emails as core

from gui.dialogs import BulkImportDialog, RecruiterDialog
from gui.helpers import person_key


class ContactsMixin:
    """Adding, editing, deleting and importing contacts, with undo. Mixed into OutreachApp (see app.py)."""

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

    def _known_contacts(self) -> list[tuple[str, str, str]]:
        """(name, email, company) for every contact, so Guess can reuse a company's domain and format."""
        c = self.csv_col_map
        return [(row[c["name"]], row[c["email"]], row[c["company"]]) for row in self.csv_rows if row[c["email"]].strip()]

    def _dialog_extra_columns(self) -> list[str]:
        """Headers of the CSV's own columns that Add/Edit Recruiter should show (it has its own
        LinkedIn box)."""
        return [h for k, h in self._custom_columns().items() if k not in ("linkedin", jobs.JOB_LINK, jobs.DEADLINE)]

    def add_recruiter(self) -> None:
        if self.is_busy:
            return
        dlg = RecruiterDialog(
            self.root,
            self.ui_font,
            self.theme,
            self.dpi_scale,
            title="Add Recruiter",
            known_contacts=self._known_contacts(),
            extra_fields={header: "" for header in self._dialog_extra_columns()},
        )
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
        new_row.update(dlg.extra_result)
        for key in (jobs.JOB_LINK, jobs.DEADLINE):
            if dlg.result[key]:
                new_row[self._ensure_optional_column(key)] = dlg.result[key]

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
        people = {
            person_key(r.get(self.csv_col_map["name"]) or "", r.get(self.csv_col_map["company"]) or "")
            for r in self.csv_rows
        }
        dlg = BulkImportDialog(
            self.root,
            self.ui_font,
            self.mono_font,
            self.theme,
            self.dpi_scale,
            existing_emails=existing,
            existing_people=people,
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
            for key in (jobs.JOB_LINK, jobs.DEADLINE):
                if item.get(key):
                    row[self._ensure_optional_column(key)] = item[key]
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
            "status": core.normalize_status(row[c["status"]]),
            jobs.JOB_LINK: row[c[jobs.JOB_LINK]].strip() if jobs.JOB_LINK in c else "",
            jobs.DEADLINE: row[c[jobs.DEADLINE]].strip() if jobs.DEADLINE in c else "",
        }
        dlg = RecruiterDialog(
            self.root,
            self.ui_font,
            self.theme,
            self.dpi_scale,
            title="Edit Recruiter",
            initial=initial,
            known_contacts=self._known_contacts(),
            extra_fields={header: (row.get(header) or "").strip() for header in self._dialog_extra_columns()},
        )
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
        for key in (jobs.JOB_LINK, jobs.DEADLINE):
            if dlg.result[key]:
                self._ensure_optional_column(key)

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
        for key in (jobs.JOB_LINK, jobs.DEADLINE):
            if key in c:
                row[c[key]] = dlg.result[key]
        row[c["status"]] = dlg.result["status"]
        row.update(dlg.extra_result)
        if (
            initial["status"] == core.BOUNCED
            and dlg.result["status"] == core.BOUNCED
            and dlg.result["email"].strip().lower() != initial["email"].lower()
        ):
            # A new address for a contact whose old one bounced: ready to email again.
            row[c["status"]] = ""
        # Keep the sent date for anything that was emailed (sent or a later stage).
        if row[c["status"]] != "sent" and not core.is_stage_status(row[c["status"]]):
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
            cur = core.normalize_status(row[c["status"]])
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

    def set_stage_selected(self, stage: str) -> None:
        """Set an application stage (e.g. "interview") on the selected rows; "" clears it."""
        if self.is_busy:
            return
        indices = self._selected_row_indices()
        if not indices:
            return
        snap = self._snapshot_csv()
        c = self.csv_col_map
        for i in indices:
            row = self.csv_rows[i]
            if stage:
                row[c["status"]] = stage
            elif core.is_stage_status(row[c["status"]]):
                # Back to plain "sent" if it was emailed, otherwise to no status.
                row[c["status"]] = "sent" if self._effective_sent_at(row) else ""
        label = stage.capitalize() if stage else "Cleared stage"
        if self._save_csv_or_warn():
            self._push_undo(f"{label} ({len(indices)})", snap)
            self.refresh_all_indicators()
            msg = f"Marked {len(indices)} row(s) as {stage}" if stage else f"Cleared the stage on {len(indices)} row(s)"
            self._set_status(msg, self.theme["replied"])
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
            cur = core.normalize_status(self.csv_rows[i][c["status"]])
            if cur == "sent" or core.is_stage_status(cur):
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
