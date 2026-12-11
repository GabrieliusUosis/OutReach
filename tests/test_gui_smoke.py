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

    def test_bounced_contacts_stop_until_the_address_is_fixed(self):
        import reply_check
        import send_emails as core

        app = self.app
        c = app.csv_col_map
        snap = app._snapshot_csv()
        self.addCleanup(self._restore_snapshot, snap)
        self.addCleanup(setattr, app, "_last_reply_check", app._last_reply_check)  # later tests check again
        first = app.csv_rows[0]
        first[c["email"]] = "amie.box@acme.com"
        first[c["status"]] = "sent"
        first[c["sent_at"]] = (dt.datetime.now() - dt.timedelta(days=20)).strftime("%Y-%m-%d %H:%M:%S")
        app.refresh_all_indicators()
        self.assertIn(0, app._due_followup_indices())

        bounce = reply_check.Reply("amie.box@acme.com", dt.datetime.now(), "Delivery Status Notification (Failure)", True, bounced=True)
        with mock.patch.object(core, "check_for_replies", lambda cfg, candidates, progress=None: [bounce]), \
                mock.patch.object(app, "_reply_check_config", return_value=(app._current_config(attach_override=False), "")), \
                mock.patch("gui.replies.messagebox") as box:
            app.check_replies()
            self._wait_for_reply_check()

        self.assertEqual(first[c["status"]], "bounced")
        self.assertEqual(self.badge("0"), "Bounced")
        self.assertEqual(self.pill_text("Bounced"), "Bounced (1)")
        self.assertNotIn(0, app._due_followup_indices())
        summary = box.showinfo.call_args.args[1]
        self.assertIn("Marked 1 contact(s) as Bounced", summary)
        self.assertIn("amie.box@acme.com", summary)
        self.assertNotIn("Automatic replies ignored", summary)

        # A new address clears Bounced, so the contact is ready to email again.
        class FakeEditor:
            def __init__(self, *args, initial=None, **kwargs):
                self.result = dict(initial, email="amie@acme.com")
                self.extra_result = {}

        app.rec_tree.selection_set("0")
        with mock.patch("gui.contacts.RecruiterDialog", FakeEditor), mock.patch.object(app.root, "wait_window"):
            app.edit_selected_recruiter()
        self.assertEqual((first[c["email"]], first[c["status"]], first[c["sent_at"]]), ("amie@acme.com", "", ""))
        self.assertEqual(self.badge("0"), "Ready")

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

        with mock.patch.object(app, "_ask_choice") as ask:
            self.assertEqual(app._confirm_send_time(weekday), "send")
            ask.assert_not_called()

            ask.return_value = "schedule"
            self.assertEqual(app._confirm_send_time(saturday), "schedule")
            title, heading, message, choices = ask.call_args.args
            self.assertIn("weekend", message)
            self.assertEqual(choices[0], ("schedule", "Schedule for Mon 09:00", "primary"))  # the default

            ask.return_value = "send"
            self.assertEqual(app._confirm_send_time(saturday), "send")  # send anyway
            ask.return_value = None  # closed the question
            self.assertEqual(app._confirm_send_time(saturday), "cancel")

            ask.reset_mock()
            app.var_warn_off_hours.set(False)
            self.assertEqual(app._confirm_send_time(saturday), "send")
            ask.assert_not_called()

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

    def test_csv_columns_as_placeholders(self):
        import send_emails as core
        from gui.dialogs import RecruiterDialog

        app = self.app
        snap = app._snapshot_csv()

        def restore():
            app.csv_fieldnames, app.csv_col_map, app.csv_rows = snap
            app.refresh_all_indicators()

        self.addCleanup(restore)
        app._ensure_optional_column("Event")
        app.csv_rows[0]["Event"] = "Fintech Week"
        app.refresh_all_indicators()
        app.show_view("template")
        self.root.update()
        chips = [getattr(w, "button", w).cget("text") for w in app.tpl_csv_chip_row.winfo_children()]
        self.assertEqual(chips, ["From CSV:", "{linkedin}", "{event}"])

        # The preview fills the column in, and warns about a contact who has it empty.
        app.var_subject.set("After {event}")
        app.body_text.delete("1.0", "end")
        app.body_text.insert("1.0", "Hi {first_name}, we met at {event}.\n")
        self.addCleanup(app.load_template_into_editor)
        names = list(app.preview_combo.cget("values"))
        app.var_preview_choice.set(names[0])
        app.update_live_preview()
        self.assertEqual(app.pv_subj_lbl.cget("text"), "After Fintech Week")
        self.assertFalse(app.preview_err_banner.winfo_manager())
        app.var_preview_choice.set(names[1])
        app.update_live_preview()
        self.assertIn("'Event' is empty", app.preview_err_banner.cget("text"))

        # Sending offers to skip the contact with nothing in the column.
        recs = [
            core.RecruiterRow(0, 2, "Sam Okafor", "sam@monzo.com", "Monzo", "", "", "", extra={"event": "Fintech Week"}),
            core.RecruiterRow(1, 3, "Aisha Khan", "aisha@starling.com", "Starling", "", "", "", extra={"event": ""}),
        ]
        tpl = ("After {event}", "We met at {event}.\n", "Default", app.template_path)
        with mock.patch("gui.tasks.messagebox") as box:
            box.askyesno.return_value = True
            kept = app._drop_missing_details(recs, lambda rec: tpl)
        self.assertEqual([r.name for r in kept], ["Sam Okafor"])
        self.assertIn("Aisha Khan <aisha@starling.com>: no Event", box.askyesno.call_args.args[1])
        with mock.patch("gui.tasks.messagebox") as box:
            self.assertIsNone(app._drop_missing_details(recs[1:], lambda rec: tpl))
            box.showwarning.assert_called_once()

        # Add/Edit Recruiter shows the CSV's own columns so they can be filled in.
        self.assertEqual(app._dialog_extra_columns(), ["Event"])
        editor = RecruiterDialog(self.root, app.ui_font, app.theme, 1.0, title="Edit Recruiter",
                                 initial={"name": "Aisha Khan", "company": "Starling"}, extra_fields={"Event": ""})
        self.root.update()
        editor.extra_vars["Event"].set("  HackLDN ")
        editor._on_save()
        self.assertEqual(editor.extra_result, {"Event": "HackLDN"})

    def test_job_links_and_deadlines(self):
        import jobs
        import send_emails as core
        from gui.dialogs import RecruiterDialog

        app = self.app
        self.addCleanup(self._restore_snapshot, app._snapshot_csv())

        # Add/Edit Recruiter reads the deadline in common forms and saves it as YYYY-MM-DD.
        editor = RecruiterDialog(self.root, app.ui_font, app.theme, 1.0, title="Add Recruiter",
                                 initial={"name": "Priya Shah", "company": "Monzo"})
        self.root.update()
        editor.vars[jobs.DEADLINE].set("next week")
        editor._on_save()
        self.assertIsNone(editor.result)
        self.assertIn("Couldn't read the deadline", editor.error_lbl.cget("text"))
        editor.vars[jobs.DEADLINE].set("31 Jan 2099")
        editor.vars[jobs.JOB_LINK].set("monzo.com/careers/123")
        editor._on_save()
        self.assertEqual((editor.result[jobs.DEADLINE], editor.result[jobs.JOB_LINK]), ("2099-01-31", "https://monzo.com/careers/123"))

        c = app.csv_col_map
        first, second = app.csv_rows[0], app.csv_rows[1]
        deadline_col = app._ensure_optional_column(jobs.DEADLINE)
        link_col = app._ensure_optional_column(jobs.JOB_LINK)
        first[deadline_col], first[link_col] = "2099-01-31", "https://example.com/job/1"
        second[deadline_col] = "2020-01-31"
        self.assertNotIn("deadline", app._dialog_extra_columns())  # it has its own box
        app.refresh_recruiter_table()
        self.assertEqual(app.rec_tree.set("0", "deadline"), "31 Jan 2099")
        self.assertEqual(app.rec_tree.set("1", "deadline"), "31 Jan 2020 · closed")
        app.rec_tree.selection_set("0")
        with mock.patch("gui.table.webbrowser.open") as opened:
            app.open_selected_job_posting()
        opened.assert_called_once_with("https://example.com/job/1")

        # Add to Calendar: one event per upcoming job.
        deadlines = app._deadline_reminders()
        self.assertEqual([(d.company, d.day.isoformat(), d.link) for d in deadlines],
                         [(first[c["company"]].strip(), "2099-01-31", "https://example.com/job/1")])

        # Review & Send warns when applications have closed.
        rec = core.RecruiterRow(1, 3, "Alex Rivera", "alex@northstar.dev", "Northstar Labs", "", "", "")
        warnings = app._collect_safety_warnings([(rec, "Hi", "Body")], [True])
        self.assertIn("The application deadline has passed for: Alex Rivera (31 Jan 2020).", warnings)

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

    def _pump(self, until=lambda: False, timeout=5.0):
        end = time.time() + timeout
        while not until() and time.time() < end:
            self.root.update()
            time.sleep(0.02)

    def test_schedule_dialog(self):
        from gui.dialogs import ScheduleDialog

        app = self.app
        friday_night = dt.datetime(2026, 12, 11, 22, 0)
        dlg = ScheduleDialog(self.root, app.ui_font, app.theme, 1.0, count=3, min_gap_seconds=30, now=friday_night)
        self.root.update()
        self.assertEqual(dlg._selection(), (dt.datetime(2026, 12, 14, 9, 0), None))  # suggested: Monday morning
        self.assertIn("Mon 14 Dec at 09:00", dlg.when_lbl.cget("text"))

        dlg.var_choice.set("custom")
        dlg.var_date.set("Tomorrow")
        dlg.var_time.set("10:30")
        self.assertEqual(dlg._selection(), (dt.datetime(2026, 12, 12, 10, 30), None))
        self.assertIn("outside working hours", dlg.note_lbl.cget("text"))  # a Saturday

        dlg.var_time.set("25:00")
        self.assertFalse(dlg.btn_ok._enabled)
        self.assertIn("Enter a time", dlg.when_lbl.cget("text"))
        dlg.var_time.set("10:30")
        dlg.var_spread.set(True)
        dlg.var_spread_until.set("10:31")  # 3 emails 30s apart don't fit in a minute
        self.assertFalse(dlg.btn_ok._enabled)
        dlg.var_spread_until.set("15:00")
        self.assertTrue(dlg.btn_ok._enabled)
        self.assertIn("one by one", dlg.when_lbl.cget("text"))
        dlg._ok()
        self.assertEqual(dlg.result, (dt.datetime(2026, 12, 12, 10, 30), dt.datetime(2026, 12, 12, 15, 0)))

        one = ScheduleDialog(
            self.root, app.ui_font, app.theme, 1.0, count=1, now=friday_night, initial_start=dt.datetime(2026, 12, 15, 8, 15)
        )
        self.root.update()
        self.assertEqual(one._selection(), (dt.datetime(2026, 12, 15, 8, 15), None))  # pre-filled
        self.assertIn("disabled", one.chk_spread.state())  # nothing to spread
        one.destroy()

    def test_scheduled_send(self):
        import schedule
        import send_emails as core
        from gui.scheduler import BatchEntry

        app = self.app
        self.addCleanup(self._restore_snapshot, app._snapshot_csv())
        self.addCleanup(lambda: app.log_path.unlink(missing_ok=True))
        self.addCleanup(app._end_schedule)
        cfg = app._current_config(use_send_delays=True)
        cfg.min_delay = cfg.max_delay = 0
        c = app.csv_col_map
        entries = []
        for i, row in enumerate(app.csv_rows[:2]):
            rec = core.RecruiterRow(i, i + 2, row[c["name"]], row[c["email"]], row[c["company"]], "Internships", "", "")
            entries.append(BatchEntry(rec, f"Hello {rec.name}", "Body", (None, None, "None"), "Default"))
        first, second = (e.rec.email for e in entries)
        now = dt.datetime.now().replace(microsecond=0)
        plan = schedule.SchedulePlan(
            emails=[first, second], times=[now + dt.timedelta(hours=1), now + dt.timedelta(hours=2)],
            created=now - dt.timedelta(minutes=1), spread=True, template="Default",
        )
        app._start_schedule(plan, cfg, entries, "Default")
        self.root.update()
        self.assertTrue(app.schedule_path.is_file())
        self.assertTrue(app.send_schedule_banner.winfo_manager())
        self.assertIn("2 emails spread from tomorrow" if now.hour >= 23 else "2 emails spread from today", app.send_schedule_lbl.cget("text"))
        with mock.patch("gui.scheduler.messagebox") as box:
            self.assertTrue(app._schedule_blocks_new_send())  # only one scheduled batch at a time
            box.showinfo.assert_called_once()

        sent = []

        class FakeSender:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def send(self, msg):
                sent.append(msg["To"])

        with mock.patch("gui.tasks.core.create_sender", lambda cfg: FakeSender()), mock.patch("gui.scheduler.messagebox") as box:
            plan.times[0] = dt.datetime.now() - dt.timedelta(seconds=5)  # the first email is due
            app._schedule_tick()
            self._pump(until=lambda: not app.is_busy)
            self.assertEqual(sent, [first])
            self.assertEqual(core.normalize_status(app.csv_rows[0][c["status"]]), "sent")
            self.assertEqual([e for e, _ in plan.remaining()], [second])
            self.assertIsNotNone(app._scheduled)  # still waiting for the second
            self.assertIn("1 of 2 done", app.send_schedule_lbl.cget("text"))

            app.csv_rows[1][c["status"]] = "replied"  # they replied in the meantime
            plan.times[1] = dt.datetime.now() - dt.timedelta(seconds=1)
            app._schedule_tick()
            self._pump(until=lambda: app._scheduled is None)
            self.assertEqual(sent, [first])  # not emailed after replying
            self.assertIsNone(app._scheduled)
            self.assertFalse(app.schedule_path.exists())
            self.assertFalse(app.send_schedule_banner.winfo_manager())
            message = box.showinfo.call_args.args[1]
            self.assertIn("1 sent", message)
            self.assertIn(f"{second}>: marked 'replied' since you scheduled it", message)

    def test_per_company_daily_cap(self):
        import schedule
        import send_emails as core
        from gui.scheduler import BatchEntry, ScheduledBatch

        app = self.app
        self.addCleanup(self._restore_snapshot, app._snapshot_csv())
        self.addCleanup(lambda: app.log_path.unlink(missing_ok=True))
        self.addCleanup(app.var_company_limit.set, app.var_company_limit.get())
        self.addCleanup(app.var_check_domains.set, app.var_check_domains.get())
        app.var_check_domains.set(False)
        c = app.csv_col_map
        for who in ("amie", "ben", "cal"):
            row = {f: "" for f in app.csv_fieldnames}
            row[c["name"]], row[c["email"]], row[c["company"]] = f"{who.title()} Box", f"{who}@monzo.com", "Monzo"
            app.csv_rows.append(row)
        today = dt.date.today().isoformat()
        app.log_path.write_text(
            "timestamp,date,email,name,company,role,status,error,template\n"
            f"{today} 09:00:00,{today},zed@monzo.com,Zed,Monzo Ltd,,sent,,Default\n",
            encoding="utf-8",
        )
        app.var_company_limit.set("2")
        app.refresh_all_indicators()
        app.refresh_send_summary()
        self.assertEqual(app.metric_batch[0].cget("text"), "1")  # one more to Monzo today, the rest wait
        self.assertEqual(app.metric_batch[1].cget("text"), "2 deferred (2 by per-company cap)")

        # A scheduled batch is checked again when it goes out.
        cfg = app._current_config(use_send_delays=True)
        entries = [
            BatchEntry(core.RecruiterRow(0, 0, r[c["name"]], r[c["email"]], "Monzo", "", "", ""), "Hi", "Body", (None, None, "None"), "Default")
            for r in app.csv_rows[-3:]
        ]
        now = dt.datetime.now().replace(microsecond=0)
        plan = schedule.SchedulePlan(
            emails=[e.rec.email for e in entries], times=[now] * 3,
            created=now - dt.timedelta(minutes=1), spread=False, template="Default",
        )
        batch = ScheduledBatch(plan, cfg, {e.rec.email: e for e in entries}, "Default")
        ready = app._recheck_scheduled(batch, plan.emails)
        self.assertEqual([e.rec.email for e in ready], ["amie@monzo.com"])
        self.assertEqual(batch.not_sent, [
            "Ben Box <ben@monzo.com>: already 2 email(s) to Monzo today",
            "Cal Box <cal@monzo.com>: already 2 email(s) to Monzo today",
        ])

        app.var_company_limit.set("0")  # no limit
        app.refresh_send_summary()
        self.assertEqual(app.metric_batch[0].cget("text"), "3")

    def test_schedule_restore_after_restart(self):
        import schedule

        app = self.app
        self.addCleanup(self._restore_snapshot, app._snapshot_csv())
        self.addCleanup(lambda: schedule.clear_plan(app.schedule_path))
        email = app.csv_rows[0][app.csv_col_map["email"]]
        future = (dt.datetime.now() + dt.timedelta(days=1)).replace(second=0, microsecond=0)
        plan = schedule.SchedulePlan(emails=[email, "gone@nowhere.com"], times=[future, future], created=dt.datetime.now())

        schedule.save_plan(app.schedule_path, plan)
        with mock.patch.object(app, "_ask_choice", return_value=None) as ask:
            app._offer_schedule_restore()
        self.assertIn("paused", ask.call_args.args[1])
        self.assertTrue(app.schedule_path.exists())  # closing the question keeps it for next time

        with mock.patch.object(app, "_ask_choice", return_value="again"), mock.patch.object(app, "start_live_send") as start:
            app._offer_schedule_restore()
            self._pump(until=lambda: start.called, timeout=1)
        self.assertEqual(app.selected_send_indices, {0})
        self.assertEqual(app.var_send_scope.get(), "selected")
        self.assertTrue(start.call_args.kwargs["schedule_mode"])
        self.assertEqual(start.call_args.kwargs["preset"].start, future)
        self.assertFalse(app.schedule_path.exists())  # a new one is saved if they schedule again

        past = schedule.SchedulePlan(emails=[email], times=[dt.datetime.now() - dt.timedelta(hours=2)], created=dt.datetime.now())
        schedule.save_plan(app.schedule_path, past)
        with mock.patch.object(app, "_ask_choice", return_value="discard") as ask, mock.patch.object(app, "start_live_send") as start:
            app._offer_schedule_restore()
            self.root.update()
        self.assertIn("weren't sent", ask.call_args.args[1])
        self.assertEqual(ask.call_args.args[3][0][0], "send")  # the default is to review and send now
        start.assert_not_called()
        self.assertFalse(app.schedule_path.exists())

    def test_followup_sequence(self):
        app = self.app
        c = app.csv_col_map
        self.addCleanup(self._restore_snapshot, app._snapshot_csv())
        self.addCleanup(lambda: app.log_path.unlink(missing_ok=True))
        prev_tpl, prev_attach = app.template_path, app.var_attach_resume.get()
        self.addCleanup(self._restore_template, prev_tpl, prev_attach)
        app.var_followup_days.set("7")
        app.var_final_nudge_days.set("7")

        def ago(days):
            return (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")

        first, second = app.csv_rows[0], app.csv_rows[1]
        a, b = first[c["email"]], second[c["email"]] = "sam@monzo.com", "aisha@starlingbank.com"
        # First contact: emailed 20 days ago and followed up 8 days ago. Second: emailed 3 days ago.
        app.log_path.write_text(
            "timestamp,date,email,status\n"
            f"{ago(20)},{ago(20)[:10]},{a},sent\n{ago(8)},{ago(8)[:10]},{a},sent\n{ago(3)},{ago(3)[:10]},{b},sent\n",
            encoding="utf-8",
        )
        first[c["status"]], first[c["sent_at"]] = "sent", ago(8)
        second[c["status"]], second[c["sent_at"]] = "sent", ago(3)
        app.refresh_all_indicators()
        self.assertEqual(self.badge("0"), "Final nudge (8d)")
        self.assertEqual(self.badge("1"), "✓ Sent")
        self.assertEqual(app._due_followup_indices(), [0])

        app.var_final_nudge_days.set("0")  # no final nudge: the first contact's sequence is over
        self.root.update()
        self.assertEqual(self.badge("0"), "Sequence done")
        self.assertEqual(app._due_followup_indices(), [])
        app.var_final_nudge_days.set("7")
        self.root.update()

        # Both due: one for a follow-up, one for the final nudge.
        second[c["sent_at"]] = ago(10)
        app.refresh_all_indicators()
        self.assertEqual(self.badge("1"), "Follow up (10d)")
        with mock.patch.object(app, "_should_check_before_followups", return_value=False), \
                mock.patch.object(app, "_show_toast") as toast:
            self.assertEqual(app.queue_due_followups(), 2)
        self.assertEqual(app.template_path.name, "follow_up.txt")
        self.assertEqual(app.selected_send_indices, {0, 1})
        self.assertFalse(app.var_attach_resume.get())
        self.assertIn("1 get the final nudge", toast.call_args.kwargs["subtitle"])

        # Each contact gets the template for their step.
        shown = {}

        class FakeConfirm:
            def __init__(self, *args, **kwargs):
                shown.update(kwargs)
                self.confirmed = False

        with mock.patch("gui.tasks.core.require_credentials"), mock.patch("gui.tasks.ConfirmSendDialog", FakeConfirm), \
                mock.patch.object(app, "_confirm_send_time", return_value="send"), \
                mock.patch.object(app, "_drop_undeliverable", side_effect=lambda recs: recs), \
                mock.patch.object(app.root, "wait_window"), mock.patch("gui.tasks.messagebox") as box:
            app.start_live_send()
        self.assertEqual(box.mock_calls, [])
        by_email = {rec.email: (subject, tpl) for (rec, subject, _), tpl in zip(shown["rendered_items"], shown["item_templates"])}
        self.assertEqual(by_email[a][1], "Final Nudge")
        self.assertEqual(by_email[b][1], "Follow Up")
        self.assertEqual(shown["template_label"], "1 Final Nudge · 1 Follow Up")
        self.assertIsNone(shown["safety_warnings"])  # the starters don't promise a PDF that isn't attached
        self.assertNotEqual(by_email[a][0].split(":")[0], by_email[b][0].split(":")[0])

        # Once the final nudge has gone, the sequence is over.
        with app.log_path.open("a", encoding="utf-8") as log:
            log.write(f"{ago(0)},{ago(0)[:10]},{a},sent\n")
        first[c["sent_at"]] = ago(0)
        app.refresh_all_indicators()
        self.assertEqual(self.badge("0"), "Sequence done")

    def _restore_template(self, path, attach):
        self.app.template_path = path
        self.app._refresh_template_selector()
        self.app.load_template_into_editor(silent_missing=True)
        self.app.var_attach_resume.set(attach)

    def test_passwords_in_the_keychain(self):
        from gui.helpers import read_env_dict
        from tests.test_keychain import FakeKeychain

        app = self.app
        env_path = app.env_path
        original = env_path.read_text(encoding="utf-8") if env_path.exists() else None

        def restore():
            app.keychain, app.keychain_problem = None, ""
            if original is not None:
                env_path.write_text(original, encoding="utf-8")
            elif env_path.exists():
                env_path.unlink()
            app.load_settings()

        self.addCleanup(restore)
        # A password left in .env by an older version moves to the keychain when settings load.
        env_path.write_text("EMAIL_PROVIDER=gmail\nGMAIL_ADDRESS=me@gmail.com\nGMAIL_APP_PASSWORD=abcd efgh ijkl mnop\nSENDER_NAME=Me\n", encoding="utf-8")
        app.keychain = FakeKeychain()
        app.load_settings()
        self.assertEqual(app.keychain.saved, {"GMAIL_APP_PASSWORD": "abcdefghijklmnop"})
        saved = read_env_dict(env_path)
        self.assertEqual(saved["GMAIL_APP_PASSWORD"], "")
        self.assertEqual((saved["GMAIL_ADDRESS"], saved["SENDER_NAME"]), ("me@gmail.com", "Me"))
        self.assertIn("saved in the test keychain", env_path.read_text(encoding="utf-8"))
        self.assertEqual(app.var_app_password.get(), "abcdefghijklmnop")  # read back from the keychain
        self.assertIn("Saved in the test keychain, not in .env.", app.lbl_smtp_hint.cget("text"))

        # Saving a new password updates the keychain; .env stays blank.
        app.var_app_password.set("wxyz wxyz wxyz wxyz")
        with mock.patch.object(app, "_show_toast") as toast:
            self.assertTrue(app.save_settings())
        self.assertEqual(app.keychain.saved, {"GMAIL_APP_PASSWORD": "wxyzwxyzwxyzwxyz"})
        self.assertEqual(read_env_dict(env_path)["GMAIL_APP_PASSWORD"], "")
        self.assertIn("password in the test keychain", toast.call_args.kwargs["subtitle"])
        app.load_settings()
        self.assertEqual(app.var_app_password.get(), "wxyzwxyzwxyzwxyz")

        # Clearing the password removes it from the keychain too.
        app.var_app_password.set("")
        with mock.patch.object(app, "_show_toast"):
            app.save_settings()
        self.assertEqual(app.keychain.saved, {})

        # A keychain that refuses: the password stays in .env, and Settings says why.
        app.keychain = FakeKeychain(fail=True)
        app.var_app_password.set("abcd abcd abcd abcd")
        with mock.patch.object(app, "_show_toast") as toast:
            self.assertTrue(app.save_settings())
        self.assertEqual(read_env_dict(env_path)["GMAIL_APP_PASSWORD"], "abcdabcdabcdabcd")
        self.assertNotIn("saved in the test keychain", env_path.read_text(encoding="utf-8"))
        self.assertEqual(toast.call_args.kwargs.get("kind"), "warn")
        self.assertIn("couldn't be used (locked)", app.lbl_smtp_hint.cget("text"))
        app.load_settings()
        self.assertEqual(app.var_app_password.get(), "abcdabcdabcdabcd")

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
