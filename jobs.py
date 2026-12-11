"""Job postings and application deadlines kept with each contact.

Two optional CSV columns: `job_link` (the posting's URL) and `deadline` (when
applications close, saved as YYYY-MM-DD). Dates can be typed in a few common
forms; numeric ones are read day first (31/01/2027), as in the UK.
"""

from __future__ import annotations

import datetime as dt
import re

JOB_LINK = "job_link"
DEADLINE = "deadline"

SOON_DAYS = 7  # a deadline this close (or closer) counts as "closing soon"

_MONTHS = {m.lower(): i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1
)}
_ISO_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?$")
_NUMERIC_RE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})$")
_DAY_MONTH_RE = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)\.?,?\s+(\d{4})$")
_MONTH_DAY_RE = re.compile(r"^([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})$")


_FULL_MONTHS = (
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
)


def _month(word: str) -> int | None:
    """1-12 for a month name ('jan', 'January', 'Sept'), else None."""
    word = word.lower()
    if word in _MONTHS:
        return _MONTHS[word]
    if word in _FULL_MONTHS:
        return _FULL_MONTHS.index(word) + 1
    return 9 if word == "sept" else None


def parse_deadline(text: str) -> dt.date | None:
    """A date from '2027-01-31', '31/01/2027', '31 Jan 2027', 'January 31, 2027'... or None."""
    raw = " ".join((text or "").strip().split())
    if not raw:
        return None
    lowered = raw.lower()
    try:
        if m := _ISO_RE.match(lowered):
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _NUMERIC_RE.match(lowered):
            year = int(m.group(3))
            if year < 100:
                year += 2000
            return dt.date(year, int(m.group(2)), int(m.group(1)))
        if m := _DAY_MONTH_RE.match(lowered):
            month = _month(m.group(2))
            return dt.date(int(m.group(3)), month, int(m.group(1))) if month else None
        if m := _MONTH_DAY_RE.match(lowered):
            month = _month(m.group(1))
            return dt.date(int(m.group(3)), month, int(m.group(2))) if month else None
    except ValueError:
        return None  # e.g. 31/02/2027
    return None


def normalize_deadline(text: str) -> str:
    """The deadline as YYYY-MM-DD for the CSV ('' if blank). Raises ValueError if unreadable."""
    if not (text or "").strip():
        return ""
    day = parse_deadline(text)
    if day is None:
        raise ValueError(
            f"Couldn't read the deadline {text.strip()!r}. Use a date like 2027-01-31, 31/01/2027 or 31 Jan 2027."
        )
    return day.isoformat()


def days_left(deadline: dt.date, today: dt.date) -> int:
    return (deadline - today).days


def is_closing_soon(deadline: dt.date | None, today: dt.date) -> bool:
    return deadline is not None and 0 <= days_left(deadline, today) <= SOON_DAYS


def has_closed(deadline: dt.date | None, today: dt.date) -> bool:
    return deadline is not None and deadline < today


def short_day(day: dt.date, today: dt.date) -> str:
    """'31 Jan', with the year added when it isn't this year."""
    return f"{day.day} {day:%b}" + (f" {day.year}" if day.year != today.year else "")


def describe(deadline: dt.date, today: dt.date) -> str:
    """How the deadline reads in the contacts table: '31 Jan · in 5 days', '2 Jan · closed'."""
    left = days_left(deadline, today)
    if left < 0:
        when = "closed"
    elif left == 0:
        when = "today"
    elif left == 1:
        when = "tomorrow"
    elif left <= 60:
        # Close enough that the year goes without saying.
        return f"{deadline.day} {deadline:%b} · in {left} days"
    else:
        return short_day(deadline, today)
    return f"{short_day(deadline, today)} · {when}"
