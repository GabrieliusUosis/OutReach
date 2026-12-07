"""Checking GitHub for a newer OutReach release (button + optional weekly check on launch)."""

from __future__ import annotations

import datetime as dt
import threading
import webbrowser
from tkinter import messagebox

from update_check import UpdateCheckError, check_for_update
from gui.helpers import read_env_dict, write_env_file

AUTO_CHECK_EVERY_DAYS = 7


class UpdatesMixin:
    """Checking GitHub for a newer OutReach release. Mixed into OutreachApp (see app.py)."""

    def check_for_updates_now(self) -> None:
        """The Check for Updates button."""
        self._start_update_check("manual")

    def _auto_check_for_updates(self) -> None:
        if self._destroyed or not self.var_auto_check_updates.get() or not self.onboarding_completed:
            return
        last = (self.env_data.get("LAST_UPDATE_CHECK") or "").strip()
        try:
            if last and (dt.date.today() - dt.date.fromisoformat(last)).days < AUTO_CHECK_EVERY_DAYS:
                return
        except ValueError:
            pass
        self._start_update_check("auto")

    def _start_update_check(self, mode: str) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True
        if mode == "manual":
            self._set_status("Checking GitHub for a newer version…", self.theme["text_secondary"])
        events = self.event_queue

        def worker() -> None:
            try:
                events.put(("update_result", {"mode": mode, "info": check_for_update()}))
            except UpdateCheckError as exc:
                events.put(("update_err", {"mode": mode, "msg": str(exc)}))
            except Exception as exc:
                events.put(("update_err", {"mode": mode, "msg": f"{type(exc).__name__}: {exc}"}))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_update_event(self, kind: str, payload: dict) -> None:
        self._update_check_running = False
        mode = payload["mode"]
        if kind == "update_err":
            if mode == "manual":
                self._set_status("Couldn't check for updates.", self.theme["warn"])
                messagebox.showerror("Couldn't Check for Updates", payload["msg"], parent=self.root)
            return

        info = payload["info"]
        self._remember_env(LAST_UPDATE_CHECK=dt.date.today().isoformat())
        if not info.is_newer:
            if mode == "manual":
                self._set_status(f"You have the latest version (v{info.current}).", self.theme["success"])
                messagebox.showinfo("You're Up to Date", f"OutReach v{info.current} is the latest version.", parent=self.root)
            return

        # Automatic checks mention each new version once; the button always shows it.
        if mode == "auto" and (self.env_data.get("NOTIFIED_UPDATE_VERSION") or "").strip() == info.latest:
            return
        self._remember_env(NOTIFIED_UPDATE_VERSION=info.latest)
        self._set_status(f"OutReach v{info.latest} is available (you have v{info.current}).", self.theme["primary"])
        if messagebox.askyesno(
            "Update Available",
            f"OutReach v{info.latest} is available. You have v{info.current}.\n\n"
            "Open the download page? Your contacts, templates and settings stay where they are.",
            parent=self.root,
        ):
            webbrowser.open(info.url)

    def _on_auto_update_toggle(self) -> None:
        self._remember_env(CHECK_FOR_UPDATES="true" if self.var_auto_check_updates.get() else "false")

    def _remember_env(self, **values: str) -> None:
        """Save a few .env keys straight away, keeping everything else in the file as it is."""
        self.env_data.update(values)
        if not self.env_path.is_file():
            return  # don't create a settings file before setup has made one
        try:
            data = read_env_dict(self.env_path)
            data.update(values)
            write_env_file(self.env_path, data, passwords_in=self._keychain_in_use())
        except OSError:
            pass  # not worth interrupting anyone over; it'll just check again next launch

