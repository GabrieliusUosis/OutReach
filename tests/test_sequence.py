"""Follow-up sequences: which email each contact is due next, and when."""

import datetime as dt
import tempfile
import unittest
from pathlib import Path

import send_emails as core
import sequence as sq

SENT = dt.datetime(2026, 12, 1, 10, 30)


class SequenceTests(unittest.TestCase):
    def test_follow_up_then_final_nudge_then_stop(self):
        seq = sq.Sequence(followup_days=7, final_nudge_days=7)
        self.assertEqual(seq.total_emails, 3)

        after_first = seq.status(1, SENT)
        self.assertEqual((after_first.next_step, after_first.next_name, after_first.due), (sq.FOLLOW_UP, "Follow-up", dt.date(2026, 12, 8)))
        self.assertFalse(after_first.is_due(dt.date(2026, 12, 7)))
        self.assertTrue(after_first.is_due(dt.date(2026, 12, 8)))

        after_follow_up = seq.status(2, SENT)  # counted from the follow-up, not the first email
        self.assertEqual((after_follow_up.next_step, after_follow_up.next_name, after_follow_up.due), (sq.FINAL_NUDGE, "Final nudge", dt.date(2026, 12, 8)))

        done = seq.status(3, SENT)
        self.assertTrue(done.finished)
        self.assertIsNone(done.next_step)
        self.assertFalse(done.is_due(dt.date(2027, 6, 1)))

    def test_no_final_nudge(self):
        seq = sq.Sequence(followup_days=5, final_nudge_days=0)
        self.assertEqual(seq.total_emails, 2)
        self.assertEqual(seq.status(1, SENT).due, dt.date(2026, 12, 6))
        self.assertTrue(seq.status(2, SENT).finished)
        self.assertTrue(seq.status(4, SENT).finished)  # extra follow-ups sent by hand before sequences existed

    def test_unknown_send_date_and_never_emailed(self):
        seq = sq.Sequence(7, 7)
        unknown = seq.status(1, None)
        self.assertEqual(unknown.next_step, sq.FOLLOW_UP)
        self.assertIsNone(unknown.due)
        self.assertFalse(unknown.is_due(dt.date(2030, 1, 1)))
        never = seq.status(0, None)
        self.assertIsNone(never.next_step)
        self.assertFalse(never.finished)


class SentLogTests(unittest.TestCase):
    def test_sent_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "sent_log.csv"
            self.assertEqual(sq.sent_counts(log), {})
            log.write_text(
                "timestamp,date,email,status\n"
                "2026-12-01 09:00:00,2026-12-01,Sam@Monzo.com,sent\n"
                "2026-12-08 09:00:00,2026-12-08,sam@monzo.com,sent\n"
                "2026-12-08 09:01:00,2026-12-08,aisha@starling.com,failed\n"
                "2026-12-08 09:02:00,2026-12-08,aisha@starling.com,sent\n"
                "2026-12-08 09:03:00,2026-12-08,,sent\n",
                encoding="utf-8",
            )
            self.assertEqual(sq.sent_counts(log), {"sam@monzo.com": 2, "aisha@starling.com": 1})
            log.write_bytes(b"\xff\xfe\x00broken")
            self.assertEqual(sq.sent_counts(log), {})

    def test_sends_for(self):
        counts = {"sam@monzo.com": 2}
        self.assertEqual(sq.sends_for(" SAM@monzo.com ", "sent", counts), 2)
        self.assertEqual(sq.sends_for("new@x.com", "sent", counts), 1)  # marked sent before the log existed
        self.assertEqual(sq.sends_for("new@x.com", "", counts), 0)

    def test_template_names(self):
        self.assertTrue(sq.is_final_nudge_template_path(Path("templates/final_nudge.txt")))
        self.assertFalse(sq.is_final_nudge_template_path(Path("templates/follow_up.txt")))
        # A final nudge is a kind of follow-up: no PDF by default, and no founder auto-switch.
        self.assertTrue(core.is_followup_template_path(Path("templates/final_nudge.txt")))

    def test_starter_template_renders(self):
        subject, body = core.load_template(Path(__file__).resolve().parent.parent / "templates" / "final_nudge.txt")
        core.validate_template_syntax(subject, body)
        rendered = core.render_email(subject, body, greeting="Hi", name="Aisha Khan", company="Monzo", role="Internships",
                                     sender_name="Joe", title="Recruiter", signature="Joe")
        self.assertEqual(core.find_unfilled_placeholders(*rendered), [])
        self.assertIn("Monzo", rendered[0])


if __name__ == "__main__":
    unittest.main()
