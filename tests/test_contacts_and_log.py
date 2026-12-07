"""recruiters.csv reading/writing, who gets emailed, and the sent log."""

import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path

import send_emails as core

HEADER = "Name,Email,Company,title,role,notes\n"


class CsvTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write_csv(self, text, name="recruiters.csv"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class LoadSaveCsvTests(CsvTestCase):
    def test_headers_are_case_insensitive_and_tracking_columns_added(self):
        path = self.write_csv(HEADER + "Amie Box,amie@acme.com,Acme,Recruiter,SWE,hi\n")
        fields, rows, col_map = core.load_recruiters_csv(path)
        self.assertEqual(fields, ["Name", "Email", "Company", "title", "role", "notes", "status", "sent_at"])
        self.assertEqual(col_map["email"], "Email")
        self.assertEqual(rows[0]["Email"], "amie@acme.com")
        self.assertEqual(rows[0]["status"], "")

    def test_missing_required_column(self):
        path = self.write_csv("name,email\nAmie,amie@acme.com\n")
        with self.assertRaisesRegex(ValueError, "company"):
            core.load_recruiters_csv(path)

    def test_round_trip_keeps_extra_columns_and_unicode(self):
        path = self.write_csv("name,email,company,favourite_colour\nZoë Ångström,zoe@acme.com,Acmé,teal\n")
        fields, rows, _ = core.load_recruiters_csv(path)
        rows[0]["status"] = "sent"
        self.assertTrue(core.save_recruiters_csv(path, fields, rows))
        fields2, rows2, _ = core.load_recruiters_csv(path)
        self.assertEqual(fields2, fields)
        self.assertEqual(rows2, rows)
        self.assertEqual(list(self.dir.glob("*.tmp")), [])


class ClassifyRowsTests(CsvTestCase):
    def classify(self, body, logged=(), ignore_log=False, allow_example=False):
        path = self.write_csv("name,email,company,role,status\n" + body)
        _, rows, col_map = core.load_recruiters_csv(path)
        return core.classify_rows(
            rows, col_map, set(logged), "jobs or internships",
            ignore_log=ignore_log, allow_example_domains=allow_example,
        )

    def test_pending_rows_and_default_role(self):
        pending, skipped = self.classify("Amie Box,amie@acme.com,Acme,,\nLee Kim,lee@beta.io,Beta,Data roles,\n")
        self.assertEqual([(r.name, r.role, r.csv_line) for r in pending],
                         [("Amie Box", "jobs or internships", 2), ("Lee Kim", "Data roles", 3)])
        self.assertEqual(skipped, [])

    def test_skip_reasons(self):
        pending, skipped = self.classify(
            "A,a@acme.com,Acme,,replied\n"
            "B,b@acme.com,Acme,,SENT\n"
            "C,c@acme.com,Acme,,skip\n"
            ",d@acme.com,Acme,,\n"
            "E,e@acme.com,,,\n"
            "F,not-an-email,Acme,,\n"
            "G,g@example.com,Acme,,\n"
            "H,h@acme.com,Acme,,\n"
            "H again,H@ACME.com,Acme,,\n"
            ",,,,\n",
        )
        self.assertEqual([r.email for r in pending], ["h@acme.com"])
        reasons = [reason for _, _, reason in skipped]
        self.assertEqual(len(reasons), 8)
        for expected in ("replied", "sent", "skip", "missing recruiter name", "missing company",
                         "invalid email", "placeholder example domain", "duplicate email"):
            self.assertTrue(any(expected in r for r in reasons), expected)

    def test_application_stages_are_never_emailed(self):
        body = "".join(
            f"P{i},p{i}@acme.com,Acme,,{status}\n"
            for i, status in enumerate(
                ["interview", "Offer", "REJECTED", "no response", "No_Response", "no-response"]
            )
        )
        pending, skipped = self.classify(body, ignore_log=True)
        self.assertEqual(pending, [])
        self.assertEqual(
            [reason for _, _, reason in skipped],
            [f"already marked '{s}' in CSV" for s in
             ("interview", "offer", "rejected", "no response", "no response", "no response")],
        )

    def test_status_spelling_is_normalised(self):
        self.assertEqual(core.normalize_status("  No_Response "), "no response")
        self.assertEqual(core.normalize_status(None), "")
        self.assertTrue(core.is_stage_status("Interview"))
        self.assertFalse(core.is_stage_status("sent"))
        self.assertFalse(core.is_stage_status(""))

    def test_sent_log_blocks_resends_unless_ignored(self):
        body = "Amie,AMIE@acme.com,Acme,,\n"
        pending, skipped = self.classify(body, logged={"amie@acme.com"})
        self.assertEqual(pending, [])
        self.assertIn("sent_log", skipped[0][2])
        pending, _ = self.classify(body, logged={"amie@acme.com"}, ignore_log=True)
        self.assertEqual(len(pending), 1)

    def test_example_domains_allowed_for_previews(self):
        pending, _ = self.classify("Jo,jo@example.com,Acme,,\n", allow_example=True)
        self.assertEqual(len(pending), 1)


class SentLogTests(CsvTestCase):
    def log(self, path, email, date, status="sent", time="09:30:00"):
        core.append_sent_log(path, timestamp=f"{date} {time}", date_str=date, email=email,
                             name="N", company="C", role="R", status=status)

    def test_append_writes_header_once(self):
        path = self.dir / "sent_log.csv"
        self.log(path, "a@x.com", "2026-12-01")
        self.log(path, "b@x.com", "2026-12-02", status="failed")
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], core.LOG_FIELDS)
        self.assertEqual(len(rows), 3)

    def test_counts_sent_today_and_latest_send(self):
        path = self.dir / "sent_log.csv"
        self.log(path, "A@x.com", "2026-12-01")
        self.log(path, "a@x.com", "2026-12-07", time="10:00:00")
        self.log(path, "b@x.com", "2026-12-07", status="failed")
        self.log(path, "c@x.com", "2026-12-07")
        sent, today, latest = core.load_sent_log_details(path, "2026-12-07")
        self.assertEqual(sent, {"a@x.com", "c@x.com"})
        self.assertEqual(today, 2)
        self.assertEqual(latest["a@x.com"], "2026-12-07 10:00:00")

    def test_missing_log_is_empty(self):
        self.assertEqual(core.load_sent_log(self.dir / "nope.csv", "2026-12-07"), (set(), 0))

    def test_days_since_sent(self):
        now = dt.datetime(2026, 12, 7, 8, 0)
        self.assertEqual(core.days_since_sent("2026-12-01 23:59:00", now=now), 6)
        self.assertEqual(core.days_since_sent("12/06/2026", now=now), 1)
        self.assertIsNone(core.days_since_sent("last tuesday", now=now))


class EnvFileTests(CsvTestCase):
    def test_load_env_file_rules(self):
        import os
        path = self.dir / ".env"
        path.write_text(
            "# comment\nOUTREACH_T1=plain\nexport OUTREACH_T2='quoted # not comment'\n"
            "OUTREACH_T3=value # trailing comment\nnot a line\nOUTREACH_T4=\"x\"\n",
            encoding="utf-8",
        )
        keys = ("OUTREACH_T1", "OUTREACH_T2", "OUTREACH_T3", "OUTREACH_T4")
        for key in keys:
            os.environ.pop(key, None)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in keys])
        os.environ["OUTREACH_T4"] = "already set"
        core.load_env_file(path)
        self.assertEqual(os.environ["OUTREACH_T1"], "plain")
        self.assertEqual(os.environ["OUTREACH_T2"], "quoted # not comment")
        self.assertEqual(os.environ["OUTREACH_T3"], "value")
        self.assertEqual(os.environ["OUTREACH_T4"], "already set")


if __name__ == "__main__":
    unittest.main()
