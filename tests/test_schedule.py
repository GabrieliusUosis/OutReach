"""Scheduled sending: picking times, spreading a batch, and saving the plan."""

import datetime as dt
import random
import tempfile
import unittest
from pathlib import Path

import schedule as sc

FRI_NIGHT = dt.datetime(2026, 12, 11, 22, 0)  # a Friday
TUE_MORNING = dt.datetime(2026, 12, 8, 7, 30)


class TimeChoiceTests(unittest.TestCase):
    def test_describe(self):
        self.assertEqual(sc.describe(dt.datetime(2026, 12, 11, 23, 0), FRI_NIGHT), "today at 23:00")
        self.assertEqual(sc.describe(dt.datetime(2026, 12, 12, 9, 0), FRI_NIGHT), "tomorrow at 09:00")
        self.assertEqual(sc.describe(dt.datetime(2026, 12, 14, 9, 0), FRI_NIGHT), "Mon 14 Dec at 09:00")

    def test_next_weekday_at(self):
        self.assertEqual(sc.next_weekday_at(FRI_NIGHT), dt.datetime(2026, 12, 14, 9, 0))  # skips the weekend
        self.assertEqual(sc.next_weekday_at(TUE_MORNING), dt.datetime(2026, 12, 8, 9, 0))  # later today
        self.assertEqual(sc.next_weekday_at(dt.datetime(2026, 12, 8, 9, 0)), dt.datetime(2026, 12, 9, 9, 0))  # 9:00 itself has passed

    def test_quick_choices_suggest_next_working_morning_first(self):
        friday = sc.quick_choices(FRI_NIGHT)
        self.assertEqual(
            [when for _, when in friday],
            [dt.datetime(2026, 12, 14, 9, 0), dt.datetime(2026, 12, 12, 9, 0), dt.datetime(2026, 12, 11, 23, 0)],
        )
        self.assertEqual(friday[0][0], "Next working morning (Mon 14 Dec at 09:00)")
        self.assertEqual(friday[2][0], "In an hour (23:00)")
        # On a weekday evening the next working morning *is* tomorrow morning: listed once.
        wednesday = sc.quick_choices(dt.datetime(2026, 12, 9, 20, 0))
        self.assertEqual(len(wednesday), 2)
        self.assertEqual(wednesday[0][1], dt.datetime(2026, 12, 10, 9, 0))

    def test_date_choices(self):
        dates = sc.date_choices(FRI_NIGHT)
        self.assertEqual(len(dates), sc.DATE_CHOICES)
        self.assertEqual(dates[:3], [("Today", dt.date(2026, 12, 11)), ("Tomorrow", dt.date(2026, 12, 12)), ("Sun 13 Dec", dt.date(2026, 12, 13))])

    def test_parse_clock(self):
        cases = {"9": dt.time(9), "9:30": dt.time(9, 30), "09.05": dt.time(9, 5), "17:00": dt.time(17), "9am": dt.time(9),
                 "5:30 pm": dt.time(17, 30), "12am": dt.time(0), "12pm": dt.time(12), " 0:00 ": dt.time(0)}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(sc.parse_clock(text), expected)
        for bad in ("", "noon", "24:00", "9:60", "13pm", "9:3x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sc.parse_clock(bad)

    def test_check_start(self):
        sc.check_start(FRI_NIGHT + dt.timedelta(minutes=5), FRI_NIGHT)
        for when in (FRI_NIGHT, FRI_NIGHT - dt.timedelta(hours=1)):
            with self.assertRaises(ValueError):
                sc.check_start(when, FRI_NIGHT)


class SpreadTests(unittest.TestCase):
    def test_spread_across_the_window(self):
        start, end = dt.datetime(2026, 12, 14, 9, 0), dt.datetime(2026, 12, 14, 17, 0)
        times = sc.spread_times(start, end, 8, min_gap_seconds=60, rng=random.Random(1))
        self.assertEqual(len(times), 8)
        self.assertEqual(times[0], start)
        self.assertEqual(times, sorted(times))
        self.assertTrue(all(t < end for t in times))
        gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
        self.assertGreaterEqual(min(gaps), 60)
        self.assertGreater(len(set(gaps)), 1)  # not a fixed, robotic interval

    def test_tight_window_still_keeps_the_minimum_gap(self):
        start = dt.datetime(2026, 12, 14, 9, 0)
        for seed in range(20):
            times = sc.spread_times(start, start + dt.timedelta(minutes=10), 10, min_gap_seconds=55, rng=random.Random(seed))
            gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
            self.assertGreaterEqual(min(gaps), 54)  # whole seconds after rounding

    def test_spread_errors_and_edges(self):
        start = dt.datetime(2026, 12, 14, 9, 0)
        self.assertEqual(sc.spread_times(start, start + dt.timedelta(hours=1), 0), [])
        self.assertEqual(sc.spread_times(start, start + dt.timedelta(hours=1), 1), [start])
        with self.assertRaises(ValueError):
            sc.spread_times(start, start, 3)
        with self.assertRaisesRegex(ValueError, "don't fit"):
            sc.spread_times(start, start + dt.timedelta(minutes=5), 20, min_gap_seconds=60)

    def test_default_spread_end(self):
        self.assertEqual(sc.default_spread_end(dt.datetime(2026, 12, 14, 9, 0)), dt.datetime(2026, 12, 14, 17, 0))
        self.assertEqual(sc.default_spread_end(dt.datetime(2026, 12, 14, 16, 30)), dt.datetime(2026, 12, 14, 19, 30))


class PlanTests(unittest.TestCase):
    def make_plan(self, spread=True):
        t = dt.datetime(2026, 12, 14, 9, 0)
        return sc.SchedulePlan(
            emails=["a@x.com", "B@x.com", "c@x.com"],
            times=[t, t + dt.timedelta(hours=1), t + dt.timedelta(hours=2)] if spread else [t] * 3,
            created=dt.datetime(2026, 12, 11, 22, 0),
            spread=spread,
            template="Default",
        )

    def test_remaining_and_summary(self):
        plan = self.make_plan()
        self.assertEqual(plan.summary(FRI_NIGHT), "3 emails spread from Mon 14 Dec at 09:00 to 11:00")
        plan.done.append("b@X.com")  # matched without caring about case
        self.assertEqual([e for e, _ in plan.remaining()], ["a@x.com", "c@x.com"])
        plan.done += ["a@x.com", "c@x.com"]
        self.assertEqual(plan.summary(FRI_NIGHT), "Nothing left to send")
        self.assertEqual(self.make_plan(spread=False).summary(FRI_NIGHT), "3 emails Mon 14 Dec at 09:00")

    def test_save_load_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / sc.SCHEDULE_FILE
            self.assertIsNone(sc.load_plan(path))
            plan = self.make_plan()
            plan.done.append("a@x.com")
            sc.save_plan(path, plan)
            loaded = sc.load_plan(path)
            self.assertEqual(loaded, plan)
            self.assertEqual(list(Path(tmp).iterdir()), [path])  # no temp files left behind

            plan.done += ["b@x.com", "c@x.com"]
            sc.save_plan(path, plan)
            self.assertIsNone(sc.load_plan(path))  # nothing left to send

            for junk in ("not json", "{}", '{"items": [], "created": "2026-12-11T22:00:00"}', '{"items": [{"email": "a"}]}'):
                path.write_text(junk, encoding="utf-8")
                self.assertIsNone(sc.load_plan(path), junk)
            sc.clear_plan(path)
            sc.clear_plan(path)  # already gone: fine
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
