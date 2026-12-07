"""Scheduled sending: when a confirmed batch should go out, optionally spread across a window.

OutReach has to be open at the scheduled time; nothing runs in the background when it's closed.
The plan is saved to scheduled_send.json so that, if OutReach was closed in the meantime, it can
offer to set the batch up again (or send it now if the time has passed) the next time it opens.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import random
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SCHEDULE_FILE = "scheduled_send.json"
GOOD_HOUR = 9  # matches send_emails.GOOD_SEND_HOUR
SPREAD_END_HOUR = 17
MIN_LEAD = dt.timedelta(minutes=1)
DATE_CHOICES = 14  # how many days ahead the date picker offers


def _clock(when: dt.datetime) -> str:
    return when.strftime("%H:%M")


def describe(when: dt.datetime, now: dt.datetime) -> str:
    """"today at 09:00", "tomorrow at 09:00", "Mon 14 Dec at 09:00"."""
    days = (when.date() - now.date()).days
    if days == 0:
        return f"today at {_clock(when)}"
    if days == 1:
        return f"tomorrow at {_clock(when)}"
    return f"{when:%a} {when.day} {when:%b} at {_clock(when)}"


def next_weekday_at(now: dt.datetime, hour: int = GOOD_HOUR) -> dt.datetime:
    """The next Monday–Friday at `hour` that is still ahead of now."""
    day = now.date()
    while True:
        when = dt.datetime.combine(day, dt.time(hour))
        if when > now and when.weekday() < 5:
            return when
        day += dt.timedelta(days=1)


def quick_choices(now: dt.datetime) -> list[tuple[str, dt.datetime]]:
    """Ready-made times for the Schedule dialog, the suggested one first, without duplicates."""
    tomorrow_9 = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time(GOOD_HOUR))
    in_an_hour = (now + dt.timedelta(hours=1)).replace(second=0, microsecond=0)
    options = [  # the first is the suggested default
        (f"Next working morning ({describe(next_weekday_at(now), now)})", next_weekday_at(now)),
        (f"Tomorrow morning ({describe(tomorrow_9, now)})", tomorrow_9),
        (f"In an hour ({_clock(in_an_hour)})", in_an_hour),
    ]
    seen: set[dt.datetime] = set()
    out = []
    for label, when in options:
        if when not in seen:
            seen.add(when)
            out.append((label, when))
    return out


def date_choices(now: dt.datetime, days: int = DATE_CHOICES) -> list[tuple[str, dt.date]]:
    out = []
    for n in range(days):
        day = now.date() + dt.timedelta(days=n)
        label = "Today" if n == 0 else "Tomorrow" if n == 1 else f"{day:%a} {day.day} {day:%b}"
        out.append((label, day))
    return out


def parse_clock(text: str) -> dt.time:
    """"9", "9:30", "09.30", "17:00" -> time. ValueError with a friendly message otherwise."""
    raw = (text or "").strip().lower().replace(".", ":")
    suffix = ""
    if raw.endswith(("am", "pm")):
        raw, suffix = raw[:-2].strip(), raw[-2:]
    try:
        hour_s, _, minute_s = raw.partition(":")
        hour, minute = int(hour_s), int(minute_s or 0)
    except ValueError:
        raise ValueError(f"Enter a time like 9:00 or 17:30 (got {text!r}).") from None
    if suffix:
        if not 1 <= hour <= 12:
            raise ValueError(f"Enter a time like 9:00am or 5:30pm (got {text!r}).")
        hour = hour % 12 + (12 if suffix == "pm" else 0)
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError(f"Enter a time like 9:00 or 17:30 (got {text!r}).")
    return dt.time(hour, minute)


def check_start(start: dt.datetime, now: dt.datetime) -> None:
    if start < now + MIN_LEAD:
        raise ValueError(f"Pick a time in the future (it's {describe(now, now)} now).")


def spread_times(
    start: dt.datetime,
    end: dt.datetime,
    count: int,
    *,
    min_gap_seconds: float = 0.0,
    rng: random.Random | None = None,
) -> list[dt.datetime]:
    """`count` send times from `start` to before `end`: evenly spaced with some jitter so they
    don't look automated, the first at `start`. ValueError if they can't be `min_gap_seconds` apart."""
    if count < 1:
        return []
    if end <= start:
        raise ValueError("The end time must be after the start time.")
    if count == 1:
        return [start]
    slot = (end - start).total_seconds() / count
    if slot < max(min_gap_seconds, 1.0):
        raise ValueError(
            f"{count} emails don't fit between {_clock(start)} and {_clock(end)} with at least "
            f"{min_gap_seconds:g}s between them. Pick a later end time or send fewer."
        )
    rng = rng or random.Random()
    jitter = max(0.0, min(slot * 0.5, slot - min_gap_seconds))
    times = [start]
    for i in range(1, count):
        offset = slot * i + rng.uniform(0, jitter)
        times.append((start + dt.timedelta(seconds=offset)).replace(microsecond=0))
    return times


def default_spread_end(start: dt.datetime) -> dt.datetime:
    """17:00 the same day, or three hours after a late start."""
    end = start.replace(hour=SPREAD_END_HOUR, minute=0, second=0, microsecond=0)
    return end if end > start + dt.timedelta(hours=1) else start + dt.timedelta(hours=3)


@dataclass
class SchedulePlan:
    """A confirmed batch waiting to go out. `times[i]` is when `emails[i]` is due."""

    emails: list[str]
    times: list[dt.datetime]
    created: dt.datetime
    spread: bool = False
    template: str = ""
    done: list[str] = field(default_factory=list)  # sent (or dropped) so far

    @property
    def start(self) -> dt.datetime:
        return self.times[0]

    @property
    def end(self) -> dt.datetime:
        return self.times[-1]

    def remaining(self) -> list[tuple[str, dt.datetime]]:
        finished = {e.lower() for e in self.done}
        return [(e, t) for e, t in zip(self.emails, self.times) if e.lower() not in finished]

    def summary(self, now: dt.datetime) -> str:
        left = self.remaining()
        if not left:
            return "Nothing left to send"
        n = len(left)
        what = f"{n} email{'s' if n != 1 else ''}"
        if not self.spread or n == 1:
            return f"{what} {describe(left[0][1], now)}"
        return f"{what} spread from {describe(left[0][1], now)} to {_clock(left[-1][1])}"

    def to_json(self) -> dict:
        return {
            "version": 1,
            "created": self.created.isoformat(timespec="seconds"),
            "spread": self.spread,
            "template": self.template,
            "items": [{"email": e, "at": t.isoformat(timespec="seconds")} for e, t in zip(self.emails, self.times)],
            "done": list(self.done),
        }

    @classmethod
    def from_json(cls, data: dict) -> "SchedulePlan":
        items = data["items"]
        if not items:
            raise ValueError("Empty schedule")
        return cls(
            emails=[str(i["email"]) for i in items],
            times=[dt.datetime.fromisoformat(i["at"]) for i in items],
            created=dt.datetime.fromisoformat(data["created"]),
            spread=bool(data.get("spread")),
            template=str(data.get("template") or ""),
            done=[str(e) for e in data.get("done") or []],
        )


def save_plan(path: Path, plan: SchedulePlan) -> None:
    """Write atomically, so a crash mid-write never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".scheduled_send.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(plan.to_json(), handle, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_plan(path: Path) -> SchedulePlan | None:
    """The saved plan, or None if there isn't one (or it's unreadable, which is treated as none)."""
    try:
        plan = SchedulePlan.from_json(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return plan if plan.remaining() else None


def clear_plan(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
