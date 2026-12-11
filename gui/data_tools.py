"""Saving data out of OutReach: the data folder, a backup zip, and reminders (follow-ups and
application deadlines) for a calendar."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from tkinter import filedialog, messagebox

import jobs
import send_emails as core
import sequence
from backup import create_backup, default_backup_name
from calendar_export import Deadline, FollowUp, build_ics
from gui.helpers import open_local_file, open_local_folder, reveal_in_file_manager


class DataToolsMixin:
    """Open Data Folder, Back Up Data and Add to Calendar. Mixed into OutreachApp (see app.py)."""

    def _sequence_reminders(self) -> list[FollowUp]:
        """The next follow-up or final nudge for everyone emailed who hasn't replied, soonest first.

        Contacts who have had every email in the sequence (or replied, or moved to a stage) get none.
        """
        c = self.csv_col_map
        seen: set[str] = set()
        reminders = []
        for idx, row in enumerate(self.csv_rows):
            if not any(v.strip() for v in row.values()):
                continue
            bucket, _, _, sent_at = self._row_status_info(idx, seen)
            when = core.parse_sent_datetime(sent_at)
            email = row[c["email"]].strip()
            if bucket not in ("Sent", "Follow-up") or when is None or not email:
                continue
            step = self._sequence_status(email, core.normalize_status(row[c["status"]]), sent_at)
            if step.next_step is None or step.due is None:
                continue
            name = row[c["name"]].strip() or email
            reminders.append(FollowUp(name, email, row[c["company"]].strip(), when, step.due, sequence.DUE_BADGES[step.next_step]))
        return sorted(reminders, key=lambda f: (f.due, f.name.lower()))

    def _deadline_reminders(self) -> list[Deadline]:
        """One reminder per job whose application deadline is today or later, soonest first.

        Contacts at the same company with the same role and deadline share one event. Rows marked
        skip, rejected or offer are left out: you're done with that job.
        """
        c = self.csv_col_map
        deadline_col = c.get(jobs.DEADLINE)
        if not deadline_col:
            return []
        role_col, link_col = c.get("role"), c.get(jobs.JOB_LINK)
        today = dt.date.today()
        jobs_by_key: dict[tuple[str, str, dt.date], dict] = {}
        for row in self.csv_rows:
            day = jobs.parse_deadline(row.get(deadline_col) or "")
            if day is None or day < today:
                continue
            if core.normalize_status(row.get(c["status"])) in ("skip", "rejected", "offer"):
                continue
            company = (row.get(c["company"]) or "").strip()
            role = (row.get(role_col) or "").strip() if role_col else ""
            key = (" ".join(company.lower().split()), " ".join(role.lower().split()), day)
            job = jobs_by_key.setdefault(key, {"company": company, "role": role, "day": day, "link": "", "contacts": []})
            link = (row.get(link_col) or "").strip() if link_col else ""
            job["link"] = job["link"] or link
            name = (row.get(c["name"]) or "").strip()
            if name and name not in job["contacts"]:
                job["contacts"].append(name)
        items = [
            Deadline(j["company"], j["role"], j["day"], j["link"], tuple(j["contacts"])) for j in jobs_by_key.values()
        ]
        return sorted(items, key=lambda d: (d.day, d.company.lower()))

    def export_followup_calendar(self) -> None:
        """The Add to Calendar button: save follow-up reminders and application deadlines as an .ics file."""
        reminders = self._sequence_reminders()
        deadlines = self._deadline_reminders()
        if not reminders and not deadlines:
            messagebox.showinfo(
                "Nothing to Remind You About",
                "Nobody is waiting on a follow-up: everyone you've emailed has replied, been given a stage, or had every email in the sequence.\n\n"
                "No application deadlines are coming up either (add one with Edit Recruiter).",
                parent=self.root,
            )
            return
        start = Path.home() / "Downloads"
        chosen = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save Reminders",
            initialdir=str(start if start.is_dir() else Path.home()),
            initialfile="OutReach-follow-ups.ics",
            defaultextension=".ics",
            filetypes=[("Calendar file", "*.ics")],
        )
        if not chosen:
            return
        dest = Path(chosen)
        try:
            dest.write_text(build_ics(reminders, deadlines=deadlines), encoding="utf-8", newline="")
        except OSError as exc:
            messagebox.showerror("Couldn't Save Calendar File", str(exc), parent=self.root)
            return

        overdue = sum(1 for r in reminders if r.due < dt.date.today())
        n, d = len(reminders), len(deadlines)
        self._set_status(f"Saved {n} follow-up reminder(s) and {d} deadline(s) to {dest}", self.theme["success"])
        lines = []
        if n:
            lines.append(f"Saved {n} follow-up reminder{'s' if n != 1 else ''}: one per person, on the day it's due, with a 9am alert.")
            if overdue == 1:
                lines.append("1 is already overdue, so it goes on today.")
            elif overdue:
                lines.append(f"{overdue} are already overdue, so they go on today.")
        if d:
            lines.append(
                f"Saved {d} application deadline{'s' if d != 1 else ''}: one per job, on the day applications close, "
                "with an alert at 9am two days before."
            )
        lines += [
            "",
            "Open the file to add it to Apple Calendar or Outlook. For Google Calendar, use Settings → Import & export.",
            "Exporting again later updates the same events rather than adding new ones.",
            "",
            "Open it now?",
        ]
        if messagebox.askyesno("Calendar File Saved", "\n".join(lines), parent=self.root):
            try:
                open_local_file(dest)
            except OSError:
                pass

    def open_data_folder(self) -> None:
        try:
            open_local_folder(self.base_dir)
        except OSError as exc:
            messagebox.showerror("Couldn't Open Folder", str(exc), parent=self.root)

    def _files_in_use(self) -> list[Path]:
        """Contacts, template, sent log and PDFs in use, wherever they live (backup also takes the data folder)."""
        paths = [self.csv_path, self.template_path, self.log_path]
        raw_pdfs = [self.var_resume_path.get().strip(), *self.template_pdf_map.values()]
        paths.extend(core.resolve_path(raw, self.base_dir) for raw in raw_pdfs if raw.strip())
        return [Path(p) for p in paths]

    def back_up_data(self) -> None:
        start = Path.home() / "Documents"
        chosen = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save OutReach Backup",
            initialdir=str(start if start.is_dir() else Path.home()),
            initialfile=default_backup_name(),
            defaultextension=".zip",
            filetypes=[("Zip archive", "*.zip")],
        )
        if not chosen:
            return
        dest = Path(chosen)
        try:
            result = create_backup(dest, self.base_dir, self._files_in_use())
        except OSError as exc:
            self._set_status("Backup failed.", self.theme["warn"])
            messagebox.showerror("Backup Failed", f"Couldn't write the backup:\n\n{exc}", parent=self.root)
            return

        self._set_status(f"Backed up {len(result.files)} file(s) to {dest}", self.theme["success"])
        lines = [f"Saved {len(result.files)} file(s) to:", str(dest), ""]
        if result.passwords_removed:
            lines.append("Your email password was left out, so the backup is safe to keep anywhere. Enter it again in Settings after restoring.")
        else:
            lines.append("Backups never include passwords or sign-ins.")
        lines.append("")
        lines.append(f"Show it in {'Finder' if sys.platform == 'darwin' else 'your file manager'}?")
        if messagebox.askyesno("Backup Saved", "\n".join(lines), parent=self.root):
            try:
                reveal_in_file_manager(dest)
            except OSError:
                pass
