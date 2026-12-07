"""Open the real desktop app in a throwaway data folder and visit every screen.

Skipped automatically when there is no display (CI runs it under a virtual display on Linux).
"""

import datetime as dt
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class DesktopAppSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"no display available: {exc}")
        cls.root.withdraw()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        shutil.copy(ROOT / "recruiters.example.csv", cls.data_dir / "recruiters.csv")
        shutil.copy(ROOT / "email_template.txt", cls.data_dir)
        shutil.copytree(ROOT / "templates", cls.data_dir / "templates")
        import app

        cls.app = app.OutreachApp(cls.root, cls.data_dir, skip_welcome=True)
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        finally:
            cls._tmp.cleanup()

    def test_contacts_are_loaded(self):
        self.assertEqual(len(self.app.rec_tree.get_children()), 2)

    def test_every_screen_opens(self):
        for view in ("recruiters", "template", "send", "settings", "stats"):
            with self.subTest(view=view):
                self.app.show_view(view)
                self.root.update()
                self.assertEqual(self.app.active_view, view)

    def test_both_themes_build(self):
        for theme in ("dark", "light"):
            with self.subTest(theme=theme):
                self.app.set_theme(theme)
                self.root.update()
                self.assertEqual(self.app.theme_name, theme)

    def test_every_wizard_step_opens(self):
        for step in range(5):
            with self.subTest(step=step):
                self.app.open_welcome_wizard(allow_dismiss=True, initial_step=step)
                self.root.update()
                self.assertEqual(self.app.welcome_overlay.current_step, step)
                self.app.close_welcome_wizard()
                self.root.update()

    def badge(self, iid):
        return self.app.rec_tree.set(iid, "status")

    def pill_text(self, key):
        return self.app.filter_pills[key].button.cget("text")

    def test_application_stages(self):
        app = self.app
        first = app.rec_tree.get_children()[0]
        idx = int(first)
        status_col = app.csv_col_map["status"]
        sent_at_col = app.csv_col_map["sent_at"]
        original = (app.csv_rows[idx][status_col], app.csv_rows[idx][sent_at_col])
        self.addCleanup(self._restore_row, idx, original)

        app.csv_rows[idx][sent_at_col] = "2026-12-01 09:00:00"
        app.rec_tree.selection_set(first)
        app.set_stage_selected("interview")
        self.root.update()
        self.assertEqual(app.csv_rows[idx][status_col], "interview")
        self.assertEqual(self.badge(first), "Interview")
        self.assertEqual(self.pill_text("Interview"), "Interview (1)")
        self.assertEqual(app.filter_pills["Interview"].winfo_manager(), "pack")  # pill is shown

        # Never offered for sending, even when picked by hand.
        app.var_send_scope.set("selected")
        app.selected_send_indices = {idx}
        pending, skipped, _ = app._compute_send_targets()
        self.assertEqual(pending, [])
        self.assertIn("interview", skipped[0][2])

        app.rec_tree.selection_set(first)
        app.set_stage_selected("")
        self.root.update()
        # It had been emailed, so clearing the stage goes back to "sent".
        self.assertEqual(app.csv_rows[idx][status_col], "sent")
        self.assertEqual(self.pill_text("Interview"), "Interview (0)")
        self.assertEqual(app.filter_pills["Interview"].winfo_manager(), "")  # hidden again

    def _restore_row(self, idx, original):
        app = self.app
        app.csv_rows[idx][app.csv_col_map["status"]], app.csv_rows[idx][app.csv_col_map["sent_at"]] = original
        app.var_send_scope.set("all")
        app.selected_send_indices = set()
        app.refresh_all_indicators()
        self.root.update()

    def _wait_for_reply_check(self):
        deadline = time.time() + 5
        while self.app._reply_check_running and time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.root.update()
        self.assertFalse(self.app._reply_check_running)

    def test_check_replies_marks_contacts_and_can_be_undone(self):
        import reply_check
        import send_emails as core

        app = self.app
        c = app.csv_col_map
        snap = app._snapshot_csv()
        self.addCleanup(self._restore_snapshot, snap)
        first, second = app.csv_rows[0], app.csv_rows[1]
        old = (dt.datetime.now() - dt.timedelta(days=20)).strftime("%Y-%m-%d %H:%M:%S")
        for row in (first, second):
            row[c["status"]], row[c["sent_at"]] = "sent", old
        app.refresh_all_indicators()
        self.assertEqual(len(app._due_followup_indices()), 2)

        reply = reply_check.Reply(first[c["email"]].lower(), dt.datetime.now(), "Re: hello", False)
        ooo = reply_check.Reply(second[c["email"]].lower(), dt.datetime.now(), "Out of office", True)
        seen = []

        def fake_check(cfg, candidates, progress=None):
            seen.append(sorted(cand.email for cand in candidates))
            if progress:
                progress(len(candidates), len(candidates))
            return [reply, ooo]

        with mock.patch.object(core, "check_for_replies", fake_check), \
                mock.patch.object(app, "_reply_check_config", return_value=(app._current_config(attach_override=False), "")), \
                mock.patch("gui.replies.messagebox") as box:
            # Queueing follow-ups checks for replies first, so only the person who didn't answer is queued.
            app.queue_due_followups()
            self._wait_for_reply_check()

        self.assertEqual(seen, [sorted([first[c["email"]].lower(), second[c["email"]].lower()])])
        self.assertEqual((first[c["status"]], second[c["status"]]), ("replied", "sent"))
        self.assertEqual(app.selected_send_indices, {1})
        box.showinfo.assert_not_called()  # only the button shows a summary dialog

        app.undo_last_csv_action()
        self.assertEqual(app.csv_rows[0][c["status"]], "sent")

    def _run_update_check(self, mode, info):
        app = self.app
        with mock.patch("gui.updates.check_for_update", return_value=info), \
                mock.patch("gui.updates.messagebox") as box, \
                mock.patch("gui.updates.webbrowser") as browser:
            box.askyesno.return_value = True
            app._start_update_check(mode)
            deadline = time.time() + 5
            while app._update_check_running and time.time() < deadline:
                self.root.update()
                time.sleep(0.02)
            self.root.update()
        self.assertFalse(app._update_check_running)
        return box, browser

    def test_check_for_updates(self):
        from gui.helpers import read_env_dict
        from update_check import UpdateInfo

        app = self.app
        env_path = app.env_path
        had_env = env_path.exists()
        original = env_path.read_text(encoding="utf-8") if had_env else None
        saved_env = dict(app.env_data)

        def restore():
            app.env_data.clear()
            app.env_data.update(saved_env)
            if had_env:
                env_path.write_text(original, encoding="utf-8")
            elif env_path.exists():
                env_path.unlink()

        self.addCleanup(restore)
        env_path.write_text("EMAIL_PROVIDER=gmail\nSENDER_NAME=Test Person\n", encoding="utf-8")
        for key in ("LAST_UPDATE_CHECK", "NOTIFIED_UPDATE_VERSION"):
            app.env_data.pop(key, None)

        url = "https://github.com/GabrieliusUosis/OutReach/releases/tag/v9.0.0"
        newer = UpdateInfo("1.2.0", "9.0.0", url)
        current = UpdateInfo("1.2.0", "1.2.0", url)

        # The button says when you're already up to date.
        box, browser = self._run_update_check("manual", current)
        box.showinfo.assert_called_once()
        browser.open.assert_not_called()

        # A newer version is offered, and saying yes opens the release page.
        box, browser = self._run_update_check("auto", newer)
        box.askyesno.assert_called_once()
        browser.open.assert_called_once_with(url)
        saved = read_env_dict(env_path)
        self.assertEqual(saved.get("NOTIFIED_UPDATE_VERSION"), "9.0.0")
        self.assertEqual(saved.get("LAST_UPDATE_CHECK"), dt.date.today().isoformat())
        self.assertEqual(saved.get("SENDER_NAME"), "Test Person")  # the rest of .env is kept

        # The weekly check doesn't nag about the same version twice, but the button still shows it.
        box, _ = self._run_update_check("auto", newer)
        box.askyesno.assert_not_called()
        box, _ = self._run_update_check("manual", newer)
        box.askyesno.assert_called_once()

        # Already checked today, so the weekly check doesn't run again.
        with mock.patch.object(app, "_start_update_check") as start:
            app._auto_check_for_updates()
        start.assert_not_called()

        # Switching the weekly check off is saved straight away.
        app.var_auto_check_updates.set(False)
        app._on_auto_update_toggle()
        self.assertEqual(read_env_dict(env_path).get("CHECK_FOR_UPDATES"), "false")
        app.var_auto_check_updates.set(True)
        app._on_auto_update_toggle()

    def test_update_check_failure_only_shows_for_the_button(self):
        from update_check import UpdateCheckError

        app = self.app
        for mode, shown in (("auto", False), ("manual", True)):
            with self.subTest(mode=mode), \
                    mock.patch("gui.updates.check_for_update", side_effect=UpdateCheckError("offline")), \
                    mock.patch("gui.updates.messagebox") as box:
                app._start_update_check(mode)
                deadline = time.time() + 5
                while app._update_check_running and time.time() < deadline:
                    self.root.update()
                    time.sleep(0.02)
                self.root.update()
                self.assertEqual(box.showerror.called, shown)

    def test_open_data_folder_and_back_up(self):
        import zipfile

        app = self.app
        with mock.patch("gui.data_tools.open_local_folder") as opener:
            app.open_data_folder()
        opener.assert_called_once_with(app.base_dir)

        with tempfile.TemporaryDirectory() as out:
            dest = Path(out) / "backup.zip"
            with mock.patch("gui.data_tools.filedialog.asksaveasfilename", return_value=str(dest)), \
                    mock.patch("gui.data_tools.messagebox") as box, \
                    mock.patch("gui.data_tools.reveal_in_file_manager") as reveal:
                box.askyesno.return_value = True
                app.back_up_data()
            with zipfile.ZipFile(dest) as zf:
                names = zf.namelist()
            self.assertIn("recruiters.csv", names)
            self.assertIn("email_template.txt", names)
            self.assertTrue(any(n.startswith("templates/") for n in names))
            reveal.assert_called_once_with(dest)

        # Cancelling the save dialog does nothing.
        with mock.patch("gui.data_tools.filedialog.asksaveasfilename", return_value=""), \
                mock.patch("gui.data_tools.create_backup") as create:
            app.back_up_data()
        create.assert_not_called()

    def test_send_time_warning(self):
        app = self.app
        saturday = dt.datetime(2026, 12, 12, 11, 0)
        weekday = dt.datetime(2026, 12, 8, 10, 0)
        self.addCleanup(app.var_warn_off_hours.set, True)

        with mock.patch("gui.tasks.messagebox") as box:
            self.assertTrue(app._confirm_send_time(weekday))
            box.askyesno.assert_not_called()

            box.askyesno.return_value = False
            self.assertFalse(app._confirm_send_time(saturday))
            self.assertIn("weekend", box.askyesno.call_args.args[1])
            self.assertEqual(box.askyesno.call_args.kwargs["default"], "no")

            box.askyesno.return_value = True
            self.assertTrue(app._confirm_send_time(saturday))  # send anyway

            box.askyesno.reset_mock()
            app.var_warn_off_hours.set(False)
            self.assertTrue(app._confirm_send_time(saturday))
            box.askyesno.assert_not_called()

    def test_stats_screen(self):
        app = self.app
        c = app.csv_col_map
        snap = app._snapshot_csv()
        self.addCleanup(self._restore_snapshot, snap)
        first = app.csv_rows[0]
        first[c["status"]], first[c["sent_at"]] = "replied", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        app.show_view("stats")
        self.root.update()
        self.assertEqual(app.stat_emailed[0].cget("text"), "1")
        self.assertEqual(app.stat_rate[0].cget("text"), "100%")
        self.assertEqual(app.stat_week[0].cget("text"), "1")
        company = first[c["company"]].strip()
        self.assertEqual(app.stats_company_tree.item(app.stats_company_tree.get_children()[0])["values"][0], company)
        self.assertTrue(app.stats_chart.find_all())  # the chart drew

    def test_add_to_calendar(self):
        app = self.app
        c = app.csv_col_map
        snap = app._snapshot_csv()
        self.addCleanup(self._restore_snapshot, snap)

        # Nobody emailed yet: just a message.
        with mock.patch("gui.data_tools.messagebox") as box, mock.patch("gui.data_tools.filedialog") as dialog:
            app.export_followup_calendar()
        box.showinfo.assert_called_once()
        dialog.asksaveasfilename.assert_not_called()

        first, second = app.csv_rows[0], app.csv_rows[1]
        first[c["status"]], first[c["sent_at"]] = "sent", (dt.datetime.now() - dt.timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        second[c["status"]], second[c["sent_at"]] = "replied", (dt.datetime.now() - dt.timedelta(days=9)).strftime("%Y-%m-%d %H:%M:%S")
        with tempfile.TemporaryDirectory() as out:
            dest = Path(out) / "f.ics"
            with mock.patch("gui.data_tools.filedialog.asksaveasfilename", return_value=str(dest)), \
                    mock.patch("gui.data_tools.messagebox") as box, \
                    mock.patch("gui.data_tools.open_local_file") as opener:
                box.askyesno.return_value = True
                app.export_followup_calendar()
            ics = dest.read_bytes().decode("utf-8")
            opener.assert_called_once_with(dest)
        self.assertEqual(ics.count("BEGIN:VEVENT"), 1)  # the replied contact gets no reminder
        self.assertIn(first[c["name"]].strip(), ics.replace("\r\n ", ""))

    def test_email_guesser(self):
        from gui.dialogs import EmailGuessDialog, RecruiterDialog

        app = self.app
        known = [("Lee Kim", "lkim@starlingbank.com", "Starling Bank"), ("Ann Lo", "ann.lo@gmail.com", "Starling Bank")]
        dlg = EmailGuessDialog(self.root, app.ui_font, app.theme, 1.0, name="Aisha Khan", company="Starling Bank", known_contacts=known)
        self.root.update()
        self.assertEqual(dlg.var_domain.get(), "starlingbank.com")
        self.assertTrue(dlg.listbox.get(0).startswith("akhan@starlingbank.com"))
        self.assertIn("same format as Lee Kim", dlg.listbox.get(0))
        dlg.var_domain.set("starling.co.uk")  # editing the domain updates the list
        self.assertTrue(dlg.listbox.get(0).startswith("akhan@starling.co.uk"))
        dlg.listbox.selection_clear(0, "end")
        dlg.listbox.selection_set(1)
        dlg._use()
        self.assertEqual(dlg.result, "aisha.khan@starling.co.uk")

        editor = RecruiterDialog(self.root, app.ui_font, app.theme, 1.0, title="Add Recruiter", known_contacts=known)
        self.root.update()
        editor._open_guesser()  # no name or company yet
        self.assertIn("name and company", editor.error_lbl.cget("text"))
        editor.vars["name"].set("Aisha Khan")
        editor.vars["company"].set("Starling Bank")
        with mock.patch("gui.dialogs.EmailGuessDialog") as picker, mock.patch.object(editor, "wait_window"):
            picker.return_value.result = "akhan@starlingbank.com"
            editor._open_guesser()
        self.assertEqual(editor.vars["email"].get(), "akhan@starlingbank.com")
        editor.destroy()

    def test_domain_check_before_send(self):
        import send_emails as core

        app = self.app
        recs = [
            core.RecruiterRow(0, 2, "Sam Okafor", "sam@monzo.com", "Monzo", "", "", ""),
            core.RecruiterRow(1, 3, "Aisha Khan", "aisha@starlingbnak.com", "Starling Bank", "", "", ""),
        ]
        self.addCleanup(app.var_check_domains.set, True)

        def slow_lookup(emails):  # slow enough that the window has to keep running while it waits
            emails = list(emails)
            time.sleep(0.3)
            return [(e, "the domain starlingbnak.com doesn't exist") for e in emails if "starlingbnak" in e]

        with mock.patch("gui.tasks.domain_check.find_undeliverable", side_effect=slow_lookup), mock.patch("gui.tasks.messagebox") as box:
            box.askyesno.return_value = True
            self.assertEqual(app._drop_undeliverable(recs), recs[:1])  # skip the bad one, keep the rest
            self.assertIn("Aisha Khan <aisha@starlingbnak.com>: the domain starlingbnak.com doesn't exist", box.askyesno.call_args.args[1])
            self.assertFalse(app.is_busy)

            box.askyesno.return_value = False
            self.assertIsNone(app._drop_undeliverable(recs))  # cancel the whole send

            self.assertIsNone(app._drop_undeliverable(recs[1:]))  # nobody left to send to
            box.showwarning.assert_called_once()

            box.reset_mock()
            self.assertEqual(app._drop_undeliverable(recs[:1]), recs[:1])
            box.askyesno.assert_not_called()

        with mock.patch("gui.tasks.domain_check.find_undeliverable", side_effect=OSError("boom")):
            self.assertEqual(app._drop_undeliverable(recs), recs)  # a failed check never blocks sending

        app.var_check_domains.set(False)
        with mock.patch("gui.tasks.domain_check.find_undeliverable") as lookup:
            self.assertEqual(app._drop_undeliverable(recs), recs)
            lookup.assert_not_called()

    def _restore_snapshot(self, snap):
        app = self.app
        app.csv_fieldnames, app.csv_col_map, app.csv_rows = snap
        app._save_csv_or_warn()
        app.var_send_scope.set("all")
        app.selected_send_indices = set()
        app.show_view("recruiters")
        app.refresh_all_indicators()
        self.root.update()


if __name__ == "__main__":
    unittest.main()
