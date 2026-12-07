"""Open the real desktop app in a throwaway data folder and visit every screen.

Skipped automatically when there is no display (CI runs it under a virtual display on Linux).
"""

import shutil
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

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
        for view in ("recruiters", "template", "send", "settings"):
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


if __name__ == "__main__":
    unittest.main()
