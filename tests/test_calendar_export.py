"""Follow-up reminders exported as a calendar (.ics) file."""

import datetime as dt
import unittest

from calendar_export import FollowUp, build_ics, event_uid, follow_ups

NOW = dt.datetime(2026, 12, 9, 14, 30)  # Wednesday afternoon


def unfold(ics):
    return ics.replace("\r\n ", "")


def events(ics):
    return unfold(ics).split("BEGIN:VEVENT")[1:]


class FollowUpTests(unittest.TestCase):
    def setUp(self):
        self.items = follow_ups(
            [
                ("Priya Shah", "priya@beta.io", "Beta", dt.datetime(2026, 12, 7, 10, 0)),  # due 14 Dec
                ("Amie Box", "amie@acme.com", "Acme", dt.datetime(2026, 11, 25, 9, 0)),  # due 2 Dec: overdue
                ("Lee Kim", "lee@gamma.dev", "", dt.datetime(2026, 12, 2, 9, 0)),  # due today
            ],
            followup_days=7,
        )
        self.ics = build_ics(self.items, now=NOW)

    def test_due_dates_and_order(self):
        self.assertEqual([(f.name, f.due) for f in self.items], [
            ("Amie Box", dt.date(2026, 12, 2)),
            ("Lee Kim", dt.date(2026, 12, 9)),
            ("Priya Shah", dt.date(2026, 12, 14)),
        ])

    def test_one_all_day_event_per_person_overdue_on_today(self):
        evs = events(self.ics)
        self.assertEqual(len(evs), 3)
        self.assertIn("DTSTART;VALUE=DATE:20261209", evs[0])  # overdue -> today
        self.assertIn("It was due 2 Dec.", evs[0])
        self.assertIn("DTSTART;VALUE=DATE:20261209", evs[1])
        self.assertIn("DTSTART;VALUE=DATE:20261214\r\nDTEND;VALUE=DATE:20261215", evs[2])
        self.assertIn("SUMMARY:Follow up: Priya Shah (Beta)", evs[2])
        self.assertIn("SUMMARY:Follow up: Lee Kim\r\n", evs[1])  # no company, no brackets
        for ev in evs:
            self.assertIn("TRIGGER:PT9H", ev)
            self.assertIn("TRANSP:TRANSPARENT", ev)

    def test_file_structure(self):
        ics = self.ics
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"))
        self.assertTrue(ics.endswith("END:VCALENDAR\r\n"))
        self.assertNotIn("\n", ics.replace("\r\n", ""))  # only CRLF line breaks
        for line in ics.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75, line)
        self.assertEqual(ics.count("BEGIN:VEVENT"), ics.count("END:VEVENT"))

    def test_stable_ids_that_dont_reveal_the_address(self):
        self.assertEqual(event_uid("Amie@Acme.com "), event_uid("amie@acme.com"))
        self.assertNotEqual(event_uid("amie@acme.com"), event_uid("priya@beta.io"))
        self.assertNotIn("acme", event_uid("amie@acme.com"))
        later = build_ics(self.items, now=NOW + dt.timedelta(days=3))
        uids = lambda ics: [line for line in ics.split("\r\n") if line.startswith("UID:")]
        self.assertEqual(uids(self.ics), uids(later))

    def test_special_characters_are_escaped_and_long_lines_folded(self):
        name = "Zoë O'Brien, Jr.; Talent & Campus Partnerships Lead " * 2
        items = follow_ups([(name.strip(), "zoe@example.co.uk", "Café, Ltd", dt.datetime(2026, 12, 8, 9))], 7)
        ics = build_ics(items, now=NOW)
        self.assertIn("\r\n ", ics)  # folded
        summary = next(line for line in unfold(ics).split("\r\n") if line.startswith("SUMMARY:"))
        self.assertIn("Zoë O'Brien\\, Jr.\\; Talent", summary)
        self.assertIn("(Café\\, Ltd)", summary)
        description = next(line for line in unfold(ics).split("\r\n") if line.startswith("DESCRIPTION:You"))
        self.assertIn("\\nOpen OutReach", description)

    def test_final_nudge_title(self):
        item = FollowUp("Priya Shah", "priya@beta.io", "Beta", dt.datetime(2026, 12, 7, 10, 0), dt.date(2026, 12, 14), "Final nudge")
        ics = unfold(build_ics([item], now=NOW))
        self.assertIn("SUMMARY:Final nudge: Priya Shah (Beta)", ics)
        self.assertIn("DESCRIPTION:Final nudge: Priya Shah (Beta)", ics)  # the alert
        self.assertIn(event_uid("priya@beta.io"), ics)  # same event as their follow-up reminder: replaced, not added

    def test_nobody_waiting(self):
        self.assertEqual(follow_ups([], 7), [])
        ics = build_ics([], now=NOW)
        self.assertNotIn("VEVENT", ics)


if __name__ == "__main__":
    unittest.main()
