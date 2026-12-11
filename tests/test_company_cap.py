"""No company gets more than COMPANY_DAILY_LIMIT emails a day."""

import contextlib
import datetime as dt
import io
import os
import tempfile
import unittest
from pathlib import Path

import send_emails as core


def rec(name, company):
    return core.RecruiterRow(0, 2, name, f"{name.lower()}@example.org", company, "", "", "")


class CompanyKeyTests(unittest.TestCase):
    def test_case_punctuation_and_endings_are_ignored(self):
        self.assertEqual(core.company_key("Monzo Bank Ltd."), "monzo bank")
        self.assertEqual(core.company_key("  monzo   BANK "), "monzo bank")
        self.assertEqual(core.company_key("Starling Bank PLC"), "starling bank")
        self.assertEqual(core.company_key("AT&T Inc"), "at and t")

    def test_a_name_that_is_only_an_ending_is_kept(self):
        self.assertEqual(core.company_key("Co"), "co")
        self.assertEqual(core.company_key(""), "")


class HoldTests(unittest.TestCase):
    def test_first_contacts_at_each_company_go_first(self):
        recs = [rec("A", "Starling"), rec("B", "Monzo"), rec("C", "Starling Bank"), rec("D", "starling"), rec("E", "Monzo")]
        kept, held = core.hold_for_company_cap(recs, 2)
        self.assertEqual([r.name for r in kept], ["A", "B", "C", "D", "E"])
        self.assertEqual([r.name for r in held], [])  # "Starling Bank" is a different name from "Starling"
        kept, held = core.hold_for_company_cap(recs + [rec("F", "STARLING ltd")], 2)
        self.assertEqual([r.name for r in held], ["F"])

    def test_todays_sends_count(self):
        kept, held = core.hold_for_company_cap([rec("A", "Wise"), rec("B", "Wise")], 2, {"wise": 1})
        self.assertEqual(([r.name for r in kept], [r.name for r in held]), (["A"], ["B"]))

    def test_zero_means_no_limit(self):
        recs = [rec(str(i), "Wise") for i in range(5)]
        self.assertEqual(core.hold_for_company_cap(recs, 0, {"wise": 9}), (recs, []))

    def test_describe(self):
        held = [rec("A", "Wise"), rec("B", "Starling Bank"), rec("C", "Starling Bank")]
        self.assertEqual(core.describe_held(held), "Starling Bank (2), Wise (1)")
        many = [rec(str(i), f"Firm {i}") for i in range(6)]
        self.assertTrue(core.describe_held(many).endswith("2 more"))


class SentLogTests(unittest.TestCase):
    def test_counts_todays_sent_rows_per_company(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "sent_log.csv"
            log.write_text(
                "timestamp,date,email,name,company,role,status,error,template\n"
                "x,2026-12-11,a@w.com,A,Wise,,sent,,\n"
                "x,2026-12-11,b@w.com,B,WISE Ltd,,sent,,\n"
                "x,2026-12-11,c@w.com,C,Wise,,failed,boom,\n"
                "x,2026-12-10,d@w.com,D,Wise,,sent,,\n"
                "x,2026-12-11,e@m.com,E,Monzo,,sent,,\n",
                encoding="utf-8",
            )
            self.assertEqual(dict(core.company_sends_on(log, "2026-12-11")), {"wise": 2, "monzo": 1})
            self.assertEqual(dict(core.company_sends_on(Path(tmp) / "missing.csv", "2026-12-11")), {})


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        (self.dir / "recruiters.csv").write_text(
            "name,email,company\n"
            "Amie Box,amie@starlingbank.com,Starling Bank\n"
            "Ben Ode,ben@starlingbank.com,Starling Bank\n"
            "Cal Ray,cal@starlingbank.com,Starling Bank Ltd\n"
            "Dee Lin,dee@monzo.com,Monzo\n",
            encoding="utf-8",
        )
        (self.dir / "email_template.txt").write_text("Subject: Hi {company}\n\nHello {first_name}\n")
        today = dt.date.today().isoformat()
        (self.dir / "sent_log.csv").write_text(
            "timestamp,date,email,name,company,role,status,error,template\n"
            f"{today} 09:00:00,{today},zed@starlingbank.com,Zed,Starling Bank,,sent,,\n",
            encoding="utf-8",
        )

    def run_cli(self, *args, env="EMAIL_PROVIDER=gmail\n"):
        (self.dir / ".env").write_text(env)
        out = io.StringIO()
        old_cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = core.main([*args, "--env", ".env", "--no-attachment"])
        finally:
            os.chdir(old_cwd)
        return code, out.getvalue()

    def test_dry_run_holds_the_rest_for_another_day(self):
        code, out = self.run_cli("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("Amie Box", out)
        self.assertIn("Dee Lin", out)
        self.assertNotIn("Ben Ode <", out)
        self.assertIn("2 held for another day so no company gets more than 2 email(s) today: Starling Bank (2)", out)

    def test_limit_from_env_and_flag(self):
        code, out = self.run_cli("--dry-run", env="EMAIL_PROVIDER=gmail\nCOMPANY_DAILY_LIMIT=3\n")
        self.assertIn("Ben Ode", out)
        self.assertIn("1 held", out)
        code, out = self.run_cli("--dry-run", "--company-limit", "0")
        self.assertIn("Cal Ray", out)
        self.assertNotIn("held for another day", out)

    def test_negative_limit_is_rejected(self):
        code, out = self.run_cli("--dry-run", "--company-limit", "-1")
        self.assertNotEqual(code, 0)
        self.assertIn("--company-limit cannot be negative", out)


if __name__ == "__main__":
    unittest.main()
