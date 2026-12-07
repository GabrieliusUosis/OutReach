"""The warning before a live send late at night or at the weekend."""

import datetime as dt
import os
import unittest
from unittest import mock

import send_emails as core

MON, TUE, FRI, SAT, SUN = (dt.date(2026, 12, d) for d in (7, 8, 11, 12, 13))


def at(day, hour, minute=0):
    return dt.datetime.combine(day, dt.time(hour, minute))


class SendTimeWarningTests(unittest.TestCase):
    def test_working_hours_are_fine(self):
        for when in (at(TUE, 7), at(TUE, 10, 30), at(FRI, 20, 59), at(MON, 13)):
            with self.subTest(when=when):
                self.assertIsNone(core.send_time_warning(when))

    def test_late_night_and_early_morning(self):
        for when in (at(MON, 21), at(TUE, 23, 10), at(TUE, 2), at(TUE, 6, 59), at(TUE, 0)):
            with self.subTest(when=when):
                self.assertIn("overnight", core.send_time_warning(when))

    def test_weekend(self):
        for when in (at(SAT, 11), at(SUN, 15), at(SUN, 23)):
            with self.subTest(when=when):
                self.assertIn("weekend", core.send_time_warning(when))

    def test_suggests_the_next_weekday_morning(self):
        self.assertIn("tomorrow at 9:00am", core.send_time_warning(at(MON, 23, 10)))
        self.assertIn("today at 9:00am", core.send_time_warning(at(TUE, 6, 30)))
        self.assertIn("Monday at 9:00am", core.send_time_warning(at(FRI, 22, 30)))
        self.assertIn("Monday at 9:00am", core.send_time_warning(at(SAT, 11)))
        self.assertIn("It's 11:10pm", core.send_time_warning(at(MON, 23, 10)))
        self.assertIn("It's 12:05am", core.send_time_warning(at(TUE, 0, 5)))

    def test_next_good_send_time(self):
        self.assertEqual(core.next_good_send_time(at(TUE, 6)), at(TUE, 9))
        self.assertEqual(core.next_good_send_time(at(TUE, 9)), at(dt.date(2026, 12, 9), 9))
        self.assertEqual(core.next_good_send_time(at(FRI, 22)), at(dt.date(2026, 12, 14), 9))
        self.assertEqual(core.next_good_send_time(at(SUN, 8)), at(dt.date(2026, 12, 14), 9))

    def test_env_flag(self):
        for raw, expected in (("", True), ("true", True), ("false", False), ("0", False), ("Off", False), ("yes", True)):
            with self.subTest(raw=raw), mock.patch.dict(os.environ, {"WARN_OUTSIDE_WORK_HOURS": raw}):
                self.assertEqual(core.env_flag("WARN_OUTSIDE_WORK_HOURS"), expected)


if __name__ == "__main__":
    unittest.main()
