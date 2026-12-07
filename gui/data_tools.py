"""Saving data out of OutReach: the data folder, a backup zip, and follow-up reminders for a calendar."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from tkinter import filedialog, messagebox

import send_emails as core
import sequence
from backup import create_backup, default_backup_name
from calendar_export import FollowUp, build_ics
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

    def export_followup_calendar(self) -> None:
        """The Add to Calendar button: save follow-up reminders as an .ics file."""
        reminders = self._sequence_reminders()
        if not reminders:
            messagebox.showinfo(
                "Nothing to Remind You About",
                "Nobody is waiting on a follow-up: everyone you've emailed has replied, been given a stage, or had every email in the sequence.",
                parent=self.root,
            )
            return
        start = Path.home() / "Downloads"
        chosen = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save Follow-up Reminders",
            initialdir=str(start if start.is_dir() else Path.home()),
            initialfile="OutReach-follow-ups.ics",
            defaultextension=".ics",
            filetypes=[("Calendar file", "*.ics")],
        )
        if not chosen:
            return
        dest = Path(chosen)
        try:
            dest.write_text(build_ics(reminders), encoding="utf-8", newline="")
        except OSError as exc:
            messagebox.showerror("Couldn't Save Calendar File", str(exc), parent=self.root)
            return

        overdue = sum(1 for r in reminders if r.due < dt.date.today())
        n = len(reminders)
        self._set_status(f"Saved {n} follow-up reminder(s) to {dest}", self.theme["success"])
        lines = [f"Saved {n} follow-up reminder{'s' if n != 1 else ''}: one per person, on the day it's due, with a 9am alert."]
        if overdue == 1:
            lines.append("1 is already overdue, so it goes on today.")
        elif overdue:
            lines.append(f"{overdue} are already overdue, so they go on today.")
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
