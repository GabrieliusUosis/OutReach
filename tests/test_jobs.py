"""Job posting links and application deadlines."""

import datetime as dt
import unittest

import jobs
from calendar_export import Deadline, build_ics, deadline_uid
from gui import helpers

TODAY = dt.date(2026, 12, 11)


class ParseDeadlineTests(unittest.TestCase):
    def test_common_forms(self):
        for text in ("2027-01-31", "2027-1-31", "31/01/2027", "31.1.27", "31-01-2027", "31 Jan 2027",
                     "31st January 2027", "January 31, 2027", "Jan. 31 2027", "2027-01-31 17:00"):
            with self.subTest(text=text):
                self.assertEqual(jobs.parse_deadline(text), dt.date(2027, 1, 31))
        self.assertEqual(jobs.parse_deadline("3 Sept 2027"), dt.date(2027, 9, 3))

    def test_numeric_dates_are_day_first(self):
        self.assertEqual(jobs.parse_deadline("02/03/2027"), dt.date(2027, 3, 2))

    def test_unreadable_or_impossible(self):
        for text in ("", "  ", "soon", "31/02/2027", "2027", "Jan 2027", "31 Foo 2027", "13/13/2027"):
            with self.subTest(text=text):
                self.assertIsNone(jobs.parse_deadline(text))

    def test_normalize(self):
        self.assertEqual(jobs.normalize_deadline(" 31 Jan 2027 "), "2027-01-31")
        self.assertEqual(jobs.normalize_deadline(""), "")
        with self.assertRaisesRegex(ValueError, "Couldn't read the deadline 'next week'"):
            jobs.normalize_deadline("next week")


class DescribeTests(unittest.TestCase):
    def test_labels(self):
        cases = {
            dt.date(2026, 12, 10): "10 Dec · closed",
            TODAY: "11 Dec · today",
            dt.date(2026, 12, 12): "12 Dec · tomorrow",
            dt.date(2026, 12, 16): "16 Dec · in 5 days",
            dt.date(2027, 1, 31): "31 Jan · in 51 days",
            dt.date(2027, 6, 1): "1 Jun 2027",
        }
        for day, label in cases.items():
            with self.subTest(day=day):
                self.assertEqual(jobs.describe(day, TODAY), label)

    def test_soon_and_closed(self):
        self.assertTrue(jobs.is_closing_soon(dt.date(2026, 12, 18), TODAY))
        self.assertFalse(jobs.is_closing_soon(dt.date(2026, 12, 19), TODAY))
        self.assertFalse(jobs.is_closing_soon(None, TODAY))
        self.assertTrue(jobs.has_closed(dt.date(2026, 12, 10), TODAY))
        self.assertFalse(jobs.has_closed(TODAY, TODAY))


class ImportTests(unittest.TestCase):
    def test_job_columns_are_recognised(self):
        records, invalid = helpers.parse_bulk_rows(
            "Name,Email,Company,Closing Date,Job URL\n"
            "Priya Shah,priya@monzo.com,Monzo,31/01/2027,monzo.com/careers/123\n"
            "Tom Reed,tom@starling.com,Starling,rolling,not a link\n"
        )
        self.assertEqual(invalid, 0)
        self.assertEqual((records[0]["deadline"], records[0]["job_link"]), ("2027-01-31", "https://monzo.com/careers/123"))
        self.assertEqual((records[1]["deadline"], records[1]["job_link"]), ("rolling", ""))  # kept as typed / dropped


class CalendarTests(unittest.TestCase):
    def test_deadline_events(self):
        ics = build_ics(
            [],
            now=dt.datetime(2026, 12, 11, 10, 0),
            deadlines=[Deadline("Monzo", "Software Engineering Intern", dt.date(2027, 1, 31), "https://monzo.com/careers/123", ("Priya Shah", "Ann Lo"))],
        )
        unfolded = ics.replace("\r\n ", "")
        self.assertIn("DTSTART;VALUE=DATE:20270131", unfolded)
        self.assertIn("SUMMARY:Applications close: Software Engineering Intern at Monzo", unfolded)
        self.assertIn("You're in touch with Priya Shah\\, Ann Lo there.", unfolded)
        self.assertIn("URL:https://monzo.com/careers/123", unfolded)
        self.assertIn("TRIGGER:-P1DT15H", unfolded)  # 9am two days before
        self.assertIn(f"UID:{deadline_uid('Monzo', 'Software Engineering Intern', dt.date(2027, 1, 31))}", unfolded)

    def test_same_job_same_event(self):
        day = dt.date(2027, 1, 31)
        self.assertEqual(deadline_uid("Monzo ", "SWE  Intern", day), deadline_uid("monzo", "swe intern", day))
        self.assertNotEqual(deadline_uid("Monzo", "SWE Intern", day), deadline_uid("Monzo", "SWE Intern", day + dt.timedelta(days=1)))


if __name__ == "__main__":
    unittest.main()
