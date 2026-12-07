"""The Stats screen's numbers, and recording templates in the sent log."""

import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path

import send_emails as core
from stats import NO_COMPANY, NOT_RECORDED, compute_stats

COL = {"name": "name", "email": "email", "company": "company", "status": "status", "sent_at": "sent_at"}
TODAY = dt.date(2026, 12, 9)  # a Wednesday; its week starts Monday 7 Dec


def contact(email, company="Acme", status="sent", sent_at=""):
    return {"name": email.split("@")[0], "email": email, "company": company, "status": status, "sent_at": sent_at}


def sent(email, when, template="", status="sent", company="Acme"):
    return {"timestamp": when, "date": when[:10], "email": email, "company": company, "status": status, "template": template}


class ComputeStatsTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            contact("a@acme.com", status="replied"),
            contact("b@acme.com", status="sent"),
            contact("c@beta.io", company="Beta", status="interview"),
            contact("d@beta.io", company="Beta", status="rejected"),
            contact("e@gamma.dev", company="Gamma", status="no response"),
            contact("f@delta.co", company="Delta", status=""),  # never emailed
            contact("g@old.co", company="", status="sent", sent_at="2026-11-02 10:00:00"),  # sent before the log existed
        ]
        self.log = [
            sent("a@acme.com", "2026-12-01 09:00:00", "Default"),
            sent("b@acme.com", "2026-12-01 09:05:00", "Default"),
            sent("c@beta.io", "2026-12-02 10:00:00", "Founder Eng"),
            sent("d@beta.io", "2026-11-24 10:00:00", ""),  # from before templates were recorded
            sent("e@gamma.dev", "2026-12-07 10:00:00", "Internship"),
            sent("b@acme.com", "2026-12-08 09:00:00", "Follow Up"),  # a follow-up
            sent("x@acme.com", "2026-12-08 09:30:00", "Default", status="failed"),
        ]
        self.stats = compute_stats(self.rows, COL, self.log, today=TODAY)

    def test_headline_numbers(self):
        s = self.stats
        self.assertEqual(s.people_emailed, 6)  # a b c d e g (f never emailed, x only failed)
        self.assertEqual(s.emails_sent, 7)  # 6 log sends + g's from recruiters.csv
        self.assertEqual(s.followups_sent, 1)
        self.assertEqual(s.failed, 1)
        self.assertEqual(s.answered, 3)  # replied, interview, rejected
        self.assertAlmostEqual(s.reply_rate, 0.5)
        self.assertEqual(s.stage_counts["interview"], 1)
        self.assertEqual(s.stage_counts["no response"], 1)

    def test_by_company(self):
        by = {g.name: (g.emailed, g.answered) for g in self.stats.by_company}
        self.assertEqual(by, {"Acme": (2, 1), "Beta": (2, 2), "Gamma": (1, 0), NO_COMPANY: (1, 0)})
        self.assertEqual(self.stats.by_company[0].name, "Beta")  # most replies first

    def test_by_template_uses_the_first_email(self):
        by = {g.name: (g.emailed, g.answered) for g in self.stats.by_template}
        self.assertEqual(by, {"Default": (2, 1), "Founder Eng": (1, 1), "Internship": (1, 0), NOT_RECORDED: (2, 1)})
        self.assertNotIn("Follow Up", by)
        self.assertTrue(self.stats.templates_recorded)

    def test_weeks(self):
        weeks = self.stats.weeks
        self.assertEqual(len(weeks), 12)
        self.assertEqual(weeks[-1].start, dt.date(2026, 12, 7))
        self.assertEqual((weeks[-1].first_emails, weeks[-1].followups), (1, 1))  # e, then b's follow-up
        self.assertEqual(weeks[-2].total, 3)  # a b c in the week of 30 Nov
        self.assertEqual(weeks[-3].total, 1)  # d
        self.assertEqual(weeks[-6].total, 1)  # g, from recruiters.csv sent_at
        self.assertEqual(sum(w.total for w in weeks), 7)

    def test_company_names_group_case_insensitively(self):
        rows = [contact("a@x.com", company="Acme"), contact("b@x.com", company="ACME ")]
        log = [sent("a@x.com", "2026-12-08 09:00:00"), sent("b@x.com", "2026-12-08 09:00:00")]
        stats = compute_stats(rows, COL, log, today=TODAY)
        self.assertEqual([(g.name, g.emailed) for g in stats.by_company], [("Acme", 2)])

    def test_nothing_sent_yet(self):
        stats = compute_stats([contact("a@x.com", status="")], COL, [], today=TODAY)
        self.assertEqual(stats.people_emailed, 0)
        self.assertIsNone(stats.reply_rate)
        self.assertFalse(stats.templates_recorded)
        self.assertEqual(sum(w.total for w in stats.weeks), 0)


class SentLogTemplateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "sent_log.csv"

    def append(self, email, template=""):
        core.append_sent_log(self.log, timestamp="2026-12-08 09:00:00", date_str="2026-12-08", email=email,
                             name="N", company="C", role="R", status="sent", template=template)

    def read(self):
        with self.log.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            return reader.fieldnames, list(reader)

    def test_new_log_has_a_template_column(self):
        self.append("a@x.com", "Default")
        fields, rows = self.read()
        self.assertEqual(fields, core.LOG_FIELDS)
        self.assertEqual(rows[0]["template"], "Default")

    def test_old_log_is_upgraded_once_keeping_its_rows(self):
        old_fields = ["timestamp", "date", "email", "name", "company", "role", "status", "error"]
        with self.log.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=old_fields)
            writer.writeheader()
            writer.writerow({"timestamp": "2026-11-01 09:00:00", "date": "2026-11-01", "email": "old@x.com", "status": "sent"})
        self.append("new@x.com", "Founder Eng")
        fields, rows = self.read()
        self.assertEqual(fields, core.LOG_FIELDS)
        self.assertEqual([(r["email"], r["template"]) for r in rows], [("old@x.com", ""), ("new@x.com", "Founder Eng")])
        # Duplicate protection still sees both.
        sent_emails, _ = core.load_sent_log(self.log, "2026-12-08")
        self.assertEqual(sent_emails, {"old@x.com", "new@x.com"})

    def test_unknown_extra_columns_are_kept(self):
        with self.log.open("w", encoding="utf-8", newline="") as handle:
            handle.write("timestamp,date,email,status,my_note\n2026-11-01 09:00:00,2026-11-01,old@x.com,sent,hello\n")
        self.append("new@x.com", "Default")
        fields, rows = self.read()
        self.assertIn("my_note", fields)
        self.assertEqual(rows[0]["my_note"], "hello")

    def test_template_label(self):
        self.assertEqual(core.template_label("email_template.txt"), "Default")
        self.assertEqual(core.template_label(Path("templates/founder_eng.txt")), "Founder Eng")
        self.assertEqual(core.template_label("follow-up.txt"), "Follow Up")


if __name__ == "__main__":
    unittest.main()
