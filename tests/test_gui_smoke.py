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


if __name__ == "__main__":
    unittest.main()
