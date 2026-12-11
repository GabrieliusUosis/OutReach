"""Desktop-app helpers that don't need a window: .env files, pasted contacts, templates."""

import tempfile
import unittest
from pathlib import Path

from gui import helpers


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)


class EnvFileTests(TempDirTestCase):
    def test_round_trip_keeps_values(self):
        data = {
            "EMAIL_PROVIDER": "gmail",
            "GMAIL_ADDRESS": "sam@gmail.com",
            "GMAIL_APP_PASSWORD": "abcdefghijklmnop",
            "SENDER_NAME": 'Sam "Sammy" O\'Neil',
            "RESUME_PATH": "CVs/Sam CV #2.pdf",
            "DAILY_LIMIT": "20",
            "UI_THEME": "dark",
            "ONBOARDING_COMPLETED": "true",
        }
        path = self.dir / ".env"
        helpers.write_env_file(path, data)
        loaded = helpers.read_env_dict(path)
        for key, value in data.items():
            with self.subTest(key=key):
                self.assertEqual(loaded[key], value)

    def test_providers_keep_separate_credentials(self):
        path = self.dir / ".env"
        helpers.write_env_file(path, {
            "EMAIL_PROVIDER": "outlook",
            "GMAIL_ADDRESS": "sam@gmail.com",
            "GMAIL_APP_PASSWORD": "abcdefghijklmnop",
            "OUTLOOK_ADDRESS": "sam@outlook.com",
        })
        loaded = helpers.read_env_dict(path)
        self.assertEqual(loaded["EMAIL_PROVIDER"], "outlook")
        self.assertEqual(loaded["GMAIL_ADDRESS"], "sam@gmail.com")
        self.assertEqual(loaded["OUTLOOK_ADDRESS"], "sam@outlook.com")
        self.assertNotIn("OUTLOOK_PASSWORD", loaded)

    def test_values_cannot_inject_new_lines(self):
        self.assertEqual(helpers.format_env_value("evil\nUI_THEME=dark"), '"evilUI_THEME=dark"')

    def test_missing_file_is_empty(self):
        self.assertEqual(helpers.read_env_dict(self.dir / "missing.env"), {})


class PasteContactsTests(unittest.TestCase):
    def test_spreadsheet_paste_with_header(self):
        text = (
            "First Name\tLast Name\tWork Email\tCompany Name\tJob Title\tNotes\n"
            "Amie\tBox\tamie@acme.com\tAcme\tCampus Recruiter\tmet at fair\n"
            "No\tEmail\t\tAcme\t\t\n"
        )
        records, invalid = helpers.parse_bulk_rows(text)
        self.assertEqual(invalid, 0)
        self.assertEqual(records[0], {
            "name": "Amie Box", "email": "amie@acme.com", "company": "Acme",
            "title": "Campus Recruiter", "role": "", "linkedin": "", "notes": "met at fair",
            "job_link": "", "deadline": "",
        })
        # A blank email is kept: the contact shows as "No Email" until one is added.
        self.assertEqual((records[1]["name"], records[1]["email"]), ("No Email", ""))

    def test_rows_missing_name_company_or_with_bad_email_are_skipped(self):
        text = (
            "Name,Email,Company\n"
            ",nobody@acme.com,Acme\n"
            "No Company,nc@acme.com,\n"
            "Bad Email,not-an-email,Acme\n"
            "Good,good@acme.com,Acme\n"
        )
        records, invalid = helpers.parse_bulk_rows(text)
        self.assertEqual(invalid, 3)
        self.assertEqual([r["name"] for r in records], ["Good"])

    def test_position_is_still_the_target_role_outside_linkedin(self):
        records, _ = helpers.parse_bulk_rows("Name,Email,Company,Position\nJo,jo@acme.com,Acme,SWE intern\n")
        self.assertEqual((records[0]["role"], records[0]["title"]), ("SWE intern", ""))

    def test_headerless_rows_use_column_order(self):
        records, invalid = helpers.parse_bulk_rows("Lee Kim, lee@beta.io, Beta, Data roles, linkedin.com/in/lee\n")
        self.assertEqual(invalid, 0)
        self.assertEqual(records[0]["name"], "Lee Kim")
        self.assertEqual(records[0]["role"], "Data roles")
        self.assertEqual(records[0]["linkedin"], "https://linkedin.com/in/lee")

    def test_semicolon_csv(self):
        records, _ = helpers.parse_bulk_rows("name;email;company\nJo;jo@acme.com;Acme\n")
        self.assertEqual([r["email"] for r in records], ["jo@acme.com"])

    def test_blank_input(self):
        self.assertEqual(helpers.parse_bulk_rows("  \n\n"), ([], 0))


# Shaped like LinkedIn's "Download your data" Connections.csv: notes above the
# header, Position is the contact's own job, and most emails are blank.
LINKEDIN_EXPORT = (
    "Notes:\r\n"
    '"When exporting your connection data, you may notice that some of the email addresses are missing. '
    'You will only see email addresses for connections who have allowed it."\r\n'
    "\r\n"
    "First Name,Last Name,URL,Email Address,Company,Position,Connected On\r\n"
    "Amie,Box,https://www.linkedin.com/in/amie-box,,Acme Corp,Campus Recruiter,03 Nov 2026\r\n"
    "Priya,Shah,https://www.linkedin.com/in/priya-shah,priya@beta.io,Beta,\"Talent Partner, Early Careers\",14 Oct 2026\r\n"
    "Lee,Kim,https://www.linkedin.com/in/lee-kim,,,Student,01 Sep 2026\r\n"
)


class LinkedInImportTests(unittest.TestCase):
    def setUp(self):
        self.records, self.invalid = helpers.parse_bulk_rows(LINKEDIN_EXPORT)

    def test_notes_above_the_header_are_skipped(self):
        self.assertEqual([r["name"] for r in self.records], ["Amie Box", "Priya Shah"])

    def test_columns_map_to_the_right_fields(self):
        self.assertEqual(self.records[1], {
            "name": "Priya Shah",
            "email": "priya@beta.io",
            "company": "Beta",
            "title": "Talent Partner, Early Careers",
            "role": "",
            "linkedin": "https://www.linkedin.com/in/priya-shah",
            "notes": "",
            "job_link": "",
            "deadline": "",
        })

    def test_contacts_without_email_are_kept(self):
        self.assertEqual(self.records[0]["email"], "")
        self.assertEqual(self.records[0]["title"], "Campus Recruiter")

    def test_contacts_without_a_company_are_skipped(self):
        self.assertEqual(self.invalid, 1)

    def test_csv_file_with_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Connections.csv"
            path.write_bytes(LINKEDIN_EXPORT.encode("utf-8-sig"))
            records, invalid = helpers.parse_merge_csv(path)
        self.assertEqual((len(records), invalid), (2, 1))


class FilterNewContactsTests(unittest.TestCase):
    def contact(self, name, email="", company="Acme"):
        return {"name": name, "email": email, "company": company}

    def test_matches_by_email_when_there_is_one(self):
        new, dups, no_email = helpers.filter_new_contacts(
            [self.contact("Amie", "AMIE@acme.com"), self.contact("Amie again", "amie@acme.com"), self.contact("Jo", "jo@acme.com")],
            existing_emails={"jo@acme.com"},
            existing_people=set(),
        )
        self.assertEqual(([c["name"] for c in new], dups, no_email), (["Amie"], 2, 0))

    def test_matches_by_name_and_company_without_email(self):
        new, dups, no_email = helpers.filter_new_contacts(
            [self.contact("Amie  Box"), self.contact("amie box"), self.contact("Lee Kim"), self.contact("Lee Kim", company="Beta")],
            existing_emails=set(),
            existing_people={helpers.person_key("Lee Kim", "ACME")},
        )
        self.assertEqual(([(c["name"], c["company"]) for c in new], dups, no_email), ([("Amie  Box", "Acme"), ("Lee Kim", "Beta")], 2, 2))

    def test_reimporting_the_same_export_adds_nobody(self):
        records, _ = helpers.parse_bulk_rows(LINKEDIN_EXPORT)
        emails = {r["email"] for r in records if r["email"]}
        people = {helpers.person_key(r["name"], r["company"]) for r in records}
        new, dups, _ = helpers.filter_new_contacts(records, emails, people)
        self.assertEqual((new, dups), ([], 2))


class DataFolderTests(unittest.TestCase):
    def test_open_local_folder_opens_folders(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(helpers.subprocess, "Popen") as popen, \
                mock.patch.object(helpers.os, "startfile", create=True) as startfile:
            helpers.open_local_folder(Path(tmp))
            self.assertTrue(popen.called or startfile.called)
            with self.assertRaises(FileNotFoundError):
                helpers.open_local_folder(Path(tmp) / "missing")
            with self.assertRaises(FileNotFoundError):
                helpers.open_local_file(Path(tmp))  # a folder isn't a file

    def test_running_from_source_uses_the_project_folder(self):
        base = helpers.get_default_base_dir()
        self.assertTrue((base / "app.py").is_file(), base)
        self.assertTrue((base / "send_emails.py").is_file(), base)

    def _frozen_base_dir(self, tmp, platform, *, appimage="", writable=True, user_dirs=None):
        """get_default_base_dir() for a packaged app whose program lives in tmp/app, with home at tmp/home."""
        import os
        from unittest import mock

        home = Path(tmp) / "home"
        exe_dir = Path(tmp) / "app"
        exe_dir.mkdir(exist_ok=True)
        if user_dirs is not None:
            (home / ".config").mkdir(parents=True, exist_ok=True)
            (home / ".config" / "user-dirs.dirs").write_text(user_dirs, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in ("APPIMAGE", "XDG_CONFIG_HOME")}
        if appimage:
            env["APPIMAGE"] = appimage
        real_access = os.access
        with mock.patch.object(helpers.sys, "frozen", True, create=True), \
                mock.patch.object(helpers.sys, "executable", str(exe_dir / "OutReach")), \
                mock.patch.object(helpers.sys, "platform", platform), \
                mock.patch.object(helpers.Path, "home", return_value=home), \
                mock.patch.dict(helpers.os.environ, env, clear=True), \
                mock.patch.object(helpers.os, "access", lambda p, m: writable and real_access(p, m)):
            return helpers.get_default_base_dir()

    def test_packaged_apps_pick_a_writable_data_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, exe_dir = Path(tmp) / "home", (Path(tmp) / "app").resolve()
            self.assertEqual(self._frozen_base_dir(tmp, "win32"), exe_dir)  # beside OutReach.exe
            self.assertEqual(self._frozen_base_dir(tmp, "linux"), exe_dir)  # the plain .tar.gz binary
            self.assertEqual(self._frozen_base_dir(tmp, "darwin"), home / "Documents" / "OutReach")
            # The AppImage runs from a read-only mount and the .deb from /opt: both use Documents.
            self.assertEqual(self._frozen_base_dir(tmp, "linux", appimage="/x/OutReach-x86_64.AppImage"), home / "Documents" / "OutReach")
            self.assertEqual(self._frozen_base_dir(tmp, "linux", writable=False), home / "Documents" / "OutReach")
            self.assertTrue((home / "Documents" / "OutReach").is_dir())

    def test_linux_documents_folder_may_be_translated(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            dirs = '# written by xdg-user-dirs-update\nXDG_DESKTOP_DIR="$HOME/Schreibtisch"\nXDG_DOCUMENTS_DIR="$HOME/Dokumente"\n'
            self.assertEqual(self._frozen_base_dir(tmp, "linux", writable=False, user_dirs=dirs), home / "Dokumente" / "OutReach")
            # Documents turned off (pointing at home itself): the usual folder name.
            self.assertEqual(self._frozen_base_dir(tmp, "linux", writable=False, user_dirs='XDG_DOCUMENTS_DIR="$HOME/"\n'), home / "Documents" / "OutReach")


class LinuxPackagingTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent / "packaging" / "linux"

    def test_menu_entry(self):
        import configparser

        entry = configparser.ConfigParser(interpolation=None)
        entry.optionxform = str
        entry.read(self.ROOT / "outreach.desktop", encoding="utf-8")
        desktop = entry["Desktop Entry"]
        self.assertEqual((desktop["Type"], desktop["Name"], desktop["Exec"], desktop["Icon"]), ("Application", "OutReach", "outreach", "outreach"))
        self.assertEqual(desktop["Terminal"], "false")
        from welcome_wizard import APP_NAME
        self.assertEqual(desktop["StartupWMClass"], APP_NAME)  # matches tk.Tk(className=APP_NAME) in app.py

    def test_icon_and_control_file(self):
        png = (self.ROOT / "outreach.png").read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual((int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")), (256, 256))
        control = (self.ROOT / "control").read_text(encoding="utf-8")
        for field in ("Package: outreach", "Version: @VERSION@", "Architecture: amd64", "Installed-Size: @SIZE@", "Maintainer:", "Description:"):
            self.assertIn(field, control)
        self.assertTrue(control.endswith("\n"))  # dpkg-deb needs the final newline


class UrlTests(unittest.TestCase):
    def test_adds_https_and_rejects_other_schemes(self):
        self.assertEqual(helpers.normalize_http_url("github.com/sam"), "https://github.com/sam")
        self.assertEqual(helpers.normalize_http_url(""), "")
        with self.assertRaises(ValueError):
            helpers.normalize_http_url("javascript:alert(1)")


class TemplateListTests(TempDirTestCase):
    def test_lists_default_then_templates_folder(self):
        (self.dir / "email_template.txt").write_text("Subject: Hi\n\nBody\n", encoding="utf-8")
        (self.dir / "templates").mkdir()
        for name in ("internship.txt", "follow_up.txt"):
            (self.dir / "templates" / name).write_text("Subject: Hi\n\nBody\n", encoding="utf-8")
        items = helpers.list_available_templates(self.dir, self.dir / "email_template.txt")
        self.assertEqual([label for label, _ in items], ["Default (email_template.txt)", "Follow Up", "Internship"])

    def test_slug_and_pretty_names(self):
        self.assertEqual(helpers.slugify_template_name("Founder / Eng!"), "founder_eng")
        self.assertEqual(helpers.prettify_template_stem("full_time"), "Full Time")


if __name__ == "__main__":
    unittest.main()
