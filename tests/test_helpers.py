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
        self.assertEqual(invalid, 1)
        self.assertEqual(records, [{
            "name": "Amie Box", "email": "amie@acme.com", "company": "Acme",
            "title": "Campus Recruiter", "role": "", "linkedin": "", "notes": "met at fair",
        }])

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
