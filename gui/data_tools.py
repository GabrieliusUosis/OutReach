"""Settings > Extras: open the data folder and back it up to a zip file."""

from __future__ import annotations

import sys
from pathlib import Path
from tkinter import filedialog, messagebox

import send_emails as core
from backup import create_backup, default_backup_name
from gui.helpers import open_local_folder, reveal_in_file_manager


class DataToolsMixin:
    """Open Data Folder and Back Up Data buttons. Mixed into OutreachApp (see app.py)."""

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
