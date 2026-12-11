"""Any extra CSV column can be used in a template as a {placeholder}."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

import send_emails as core


def render(subject, body, extra, **overrides):
    values = dict(greeting="Hi", name="Priya Shah", company="Monzo", role="Internships", sender_name="Sam")
    values.update(overrides)
    return core.render_email(subject, body, extra=extra, **values)


class ColumnNameTests(unittest.TestCase):
    def test_headers_become_placeholder_names(self):
        self.assertEqual(core.placeholder_key("event"), "event")
        self.assertEqual(core.placeholder_key("  Event Name "), "event_name")
        self.assertEqual(core.placeholder_key("Referred-By"), "referred_by")
        self.assertEqual(core.placeholder_key("Mutual (friend)"), "mutual_friend")

    def test_which_columns_are_offered(self):
        headers = ["Name", "Email", "Company", "Title", "Role", "LinkedIn", "Notes", "status", "sent_at",
                   "Event Name", "2nd contact", "???", "Referrer"]
        self.assertEqual(
            core.custom_placeholder_columns(headers),
            {"linkedin": "LinkedIn", "event_name": "Event Name", "referrer": "Referrer"},
        )

    def test_first_header_wins_when_two_make_the_same_name(self):
        self.assertEqual(core.custom_placeholder_columns(["Event", "event "]), {"event": "Event"})

    def test_row_values_are_trimmed_and_missing_cells_blank(self):
        columns = {"event": "Event", "referrer": "Referrer"}
        self.assertEqual(core.custom_values({"Event": "  Fintech Week "}, columns), {"event": "Fintech Week", "referrer": ""})


class RenderTests(unittest.TestCase):
    def test_fills_csv_columns(self):
        subject, body = render(
            "Hello from {event}",
            "{greeting} {first_name}, {referrer} suggested I write after {event}.\n",
            {"event": "Fintech Week", "referrer": "Ana"},
        )
        self.assertEqual(subject, "Hello from Fintech Week")
        self.assertEqual(body, "Hi Priya, Ana suggested I write after Fintech Week.\n")

    def test_columns_work_inside_variations(self):
        _, body = render("Hi", "[[We met at {event}|I saw you at {event}]].\n", {"event": "HackLDN"})
        self.assertIn("HackLDN", body)

    def test_built_in_placeholders_win(self):
        _, body = render("Hi", "{company}\n", {"company": "from the CSV"})
        self.assertEqual(body, "Monzo\n")

    def test_unknown_placeholder_lists_the_csv_columns(self):
        with self.assertRaises(ValueError) as ctx:
            render("Hi", "{evnt}\n", {"event": "x"})
        self.assertIn("'evnt'", str(ctx.exception))
        self.assertIn("From your contacts CSV: {event}", str(ctx.exception))

    def test_unknown_placeholder_without_columns_explains_how_to_add_one(self):
        with self.assertRaisesRegex(ValueError, "add a column to your contacts CSV"):
            core.validate_template_syntax("Hi", "{event}\n")

    def test_typo_in_an_unpicked_option_is_still_caught(self):
        with self.assertRaisesRegex(ValueError, "Unknown placeholder 'evnt'"):
            core.validate_template_syntax("Hi", "[[At {event}|At {evnt}]]\n", ["event"])

    def test_csv_value_cannot_break_the_subject_line(self):
        with self.assertRaisesRegex(ValueError, "newline"):
            render("About {event}", "Body\n", {"event": "Fintech\nBcc: x@y.com"})


class MissingValueTests(unittest.TestCase):
    def test_used_names_include_every_option(self):
        self.assertEqual(
            core.template_placeholders("Hi {company}", "[[{event}|{referrer}]] {{literal}}\n"),
            {"company", "event", "referrer"},
        )

    def test_bad_braces_do_not_crash(self):
        self.assertEqual(core.template_placeholders("Hi {"), set())

    def test_only_blank_columns_the_template_uses_count(self):
        extra = {"event": "", "referrer": " ", "school": ""}
        self.assertEqual(core.missing_custom_values("Hi {company}", "{referrer} {event}\n", extra), ["event", "referrer"])
        self.assertEqual(core.missing_custom_values("Hi", "{event}\n", {"event": "HackLDN"}), [])

    def test_contact_rows_carry_their_column_values(self):
        fields = ["name", "email", "company", "Event", "notes", "status", "sent_at"]
        row = dict(zip(fields, ["Priya", "priya@monzo.com", "Monzo", "Fintech Week", "private", "", ""]))
        pending, _ = core.classify_rows([row], {f.lower(): f for f in fields}, set(), "Internships",
                                        ignore_log=True, allow_example_domains=True)
        self.assertEqual(pending[0].extra, {"event": "Fintech Week"})


class CommandLineTests(unittest.TestCase):
    def run_cli(self, tmp, *args):
        out = io.StringIO()
        old_cwd = os.getcwd()
        os.chdir(tmp)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = core.main([*args, "--env", str(tmp / ".env"), "--csv", "recruiters.csv",
                                  "--template", "email_template.txt", "--no-attachment", "--log", "sent_log.csv"])
        finally:
            os.chdir(old_cwd)
        return code, out.getvalue()

    def test_dry_run_fills_columns_and_skips_contacts_missing_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "recruiters.csv").write_text(
                "name,email,company,Event\n"
                "Priya Shah,priya@monzo.com,Monzo,Fintech Week\n"
                "Lee Park,lee@beta.io,Beta,\n",
                encoding="utf-8",
            )
            (tmp / "email_template.txt").write_text("Subject: After {event}\n\nHi {first_name}, we met at {event}.\n")
            (tmp / ".env").write_text("EMAIL_PROVIDER=gmail\nSENDER_NAME=Sam\n")
            code, out = self.run_cli(tmp, "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("After Fintech Week", out)
        self.assertIn("we met at Fintech Week", out)
        self.assertIn("lee@beta.io", out)
        self.assertIn("no Event for this contact", out)
        self.assertNotIn("Hi Lee", out)

    def test_dry_run_rejects_a_column_the_csv_does_not_have(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "recruiters.csv").write_text("name,email,company\nPriya,priya@monzo.com,Monzo\n", encoding="utf-8")
            (tmp / "email_template.txt").write_text("Subject: Hi\n\nWe met at {event}.\n")
            (tmp / ".env").write_text("EMAIL_PROVIDER=gmail\n")
            code, out = self.run_cli(tmp, "--dry-run")
        self.assertNotEqual(code, 0)
        self.assertIn("Unknown placeholder 'event'", out)


if __name__ == "__main__":
    unittest.main()
