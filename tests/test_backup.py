"""Backing up the data folder to a zip file."""

import datetime as dt
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import backup
from backup import INFO_FILE, OUTSIDE_FOLDER, collect_backup_files, create_backup, default_backup_name, strip_secrets

ENV = (
    "# Saved by OutReach desktop app\n"
    "EMAIL_PROVIDER=gmail\n"
    "GMAIL_ADDRESS=me@gmail.com\n"
    'GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"\n'
    "PROTON_BRIDGE_PASSWORD=\n"
    "SENDER_NAME=Test Person\n"
)


class BackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        (self.data / "templates").mkdir(parents=True)
        (self.data / "recruiters.csv").write_text("name,email\nA,a@x.com\n")
        (self.data / "sent_log.csv").write_text("timestamp,email\n")
        (self.data / "email_template.txt").write_text("Subject: Hi\n\nHello")
        (self.data / "templates" / "founder_eng.txt").write_text("Subject: Hey\n\nHi")
        (self.data / "template_pdfs.json").write_text("{}")
        (self.data / "cv.pdf").write_bytes(b"%PDF-1.4")
        (self.data / ".env").write_text(ENV)
        (self.data / ".outlook_token.json").write_text('{"refresh_token": "secret"}')
        (self.data / "app.py").write_text("print('source code')")
        (self.data / "README.md").write_text("docs")
        (self.data / "__pycache__").mkdir()
        (self.data / "__pycache__" / "x.pyc").write_bytes(b"\0")
        self.out = self.root / "out"
        self.out.mkdir()

    def names(self, zip_path):
        with zipfile.ZipFile(zip_path) as zf:
            return sorted(zf.namelist())

    def test_backs_up_data_but_not_code_or_tokens(self):
        dest = self.out / "b.zip"
        result = create_backup(dest, self.data)
        self.assertEqual(
            self.names(dest),
            sorted([".env", INFO_FILE, "cv.pdf", "email_template.txt", "recruiters.csv", "sent_log.csv",
                    "template_pdfs.json", "templates/founder_eng.txt"]),
        )
        self.assertNotIn(INFO_FILE, result.files)
        self.assertTrue(result.passwords_removed)

    def test_passwords_are_blanked_and_other_settings_kept(self):
        dest = self.out / "b.zip"
        create_backup(dest, self.data)
        with zipfile.ZipFile(dest) as zf:
            env = zf.read(".env").decode()
            info = zf.read(INFO_FILE).decode()
        self.assertNotIn("abcd", env)
        self.assertIn("GMAIL_APP_PASSWORD=\n", env)
        self.assertIn("SENDER_NAME=Test Person", env)
        self.assertIn("# Saved by OutReach desktop app", env)
        self.assertIn("Passwords were removed", info)
        self.assertIn("To restore", info)
        # The original file is untouched.
        self.assertIn("abcd efgh", (self.data / ".env").read_text())

    def test_files_in_use_from_other_folders_are_included(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "recruiters.csv").write_text("name,email\n")
        (elsewhere / "resume.pdf").write_bytes(b"%PDF")
        extras = [elsewhere / "recruiters.csv", elsewhere / "resume.pdf", self.data / "recruiters.csv", elsewhere / "missing.pdf"]
        dest = self.out / "b.zip"
        create_backup(dest, self.data, extras)
        names = self.names(dest)
        self.assertIn(f"{OUTSIDE_FOLDER}/recruiters.csv", names)  # same name as the data folder's copy, kept apart
        self.assertIn(f"{OUTSIDE_FOLDER}/resume.pdf", names)
        self.assertEqual(names.count("recruiters.csv"), 1)

    def test_same_name_from_two_other_folders(self):
        a, b = self.root / "a", self.root / "b"
        for d in (a, b):
            d.mkdir()
            (d / "cv.pdf").write_bytes(b"%PDF")
        files = collect_backup_files(self.root / "empty", [a / "cv.pdf", b / "cv.pdf"])
        self.assertEqual([arc for _, arc in files], [f"{OUTSIDE_FOLDER}/cv.pdf", f"{OUTSIDE_FOLDER}/cv-2.pdf"])

    def test_saving_inside_the_data_folder_doesnt_include_itself(self):
        dest = self.data / "backup.zip"
        create_backup(dest, self.data)
        create_backup(dest, self.data)  # a second backup next to the first
        self.assertNotIn("backup.zip", self.names(dest))

    def test_failure_leaves_no_partial_zip(self):
        dest = self.out / "b.zip"
        with mock.patch.object(backup.zipfile.ZipFile, "write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                create_backup(dest, self.data)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_empty_folder_is_an_error(self):
        (self.root / "empty").mkdir()
        with self.assertRaises(FileNotFoundError):
            create_backup(self.out / "b.zip", self.root / "empty")

    def test_strip_secrets(self):
        text, removed = strip_secrets("export EMAIL_PASSWORD='x'\nOTHER=1")
        self.assertEqual(text, "export EMAIL_PASSWORD=\nOTHER=1")
        self.assertTrue(removed)
        self.assertEqual(strip_secrets("GMAIL_APP_PASSWORD=\n"), ("GMAIL_APP_PASSWORD=\n", False))

    def test_default_name(self):
        self.assertEqual(default_backup_name(dt.date(2026, 12, 7)), "OutReach-backup-2026-12-07.zip")


if __name__ == "__main__":
    unittest.main()
