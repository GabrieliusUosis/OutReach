"""Follow-up reminders as a calendar file (.ics) for Google Calendar, Outlook or Apple Calendar.

One all-day event per contact on the day their follow-up is due (overdue ones go on today),
with a 9am reminder. Each contact keeps the same event ID, so importing a newer file updates
their reminder instead of adding a second one (in calendars that support it).

Application deadlines go in too: one all-day event per job on the day it closes, with an
alert at 9am two days before.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass

PRODID = "-//OutReach//Follow-up reminders//EN"
CALENDAR_NAME = "OutReach follow-ups"
REMINDER_HOUR = 9


@dataclass(frozen=True)
class FollowUp:
    name: str
    email: str
    company: str
    last_sent: dt.datetime
    due: dt.date
    action: str = "Follow up"  # or "Final nudge", the last email of a sequence

    def event_date(self, today: dt.date) -> dt.date:
        return max(self.due, today)


def follow_ups(contacts: list[tuple[str, str, str, dt.datetime]], followup_days: int) -> list[FollowUp]:
    """(name, email, company, last sent) for people still waiting on a reply -> reminders, soonest first."""
    items = [
        FollowUp(name, email, company, sent, sent.date() + dt.timedelta(days=followup_days))
        for name, email, company, sent in contacts
    ]
    return sorted(items, key=lambda f: (f.due, f.name.lower()))


@dataclass(frozen=True)
class Deadline:
    company: str
    role: str
    day: dt.date
    link: str = ""
    contacts: tuple[str, ...] = ()  # names of the people there you're in touch with


def deadline_uid(company: str, role: str, day: dt.date) -> str:
    key = f"{' '.join(company.lower().split())}|{' '.join(role.lower().split())}|{day.isoformat()}"
    return f"deadline-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]}@outreach.local"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Split lines longer than 75 bytes, as the iCalendar format requires (never inside a UTF-8 character)."""
    out, chunk, size = [], "", 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > (75 if not out else 74):
            out.append(chunk)
            chunk, size = "", 0
        chunk += ch
        size += width
    out.append(chunk)
    return "\r\n ".join(out)


def _day(d: dt.date) -> str:
    return f"{d.day} {d:%b}"


def event_uid(email: str) -> str:
    digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:20]
    return f"followup-{digest}@outreach.local"


def build_ics(items: list[FollowUp], now: dt.datetime | None = None, deadlines: list[Deadline] | tuple = ()) -> str:
    now = now or dt.datetime.now()
    today = now.date()
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{CALENDAR_NAME}",
    ]
    for item in items:
        day = item.event_date(today)
        who = f"{item.name} ({item.company})" if item.company else item.name
        overdue = f" It was due {_day(item.due)}." if item.due < today else ""
        description = (
            f"You emailed {item.name} <{item.email}> on {_day(item.last_sent.date())} and haven't heard back.{overdue}\n"
            "Open OutReach and click Queue Follow-ups (or Check Replies first)."
        )
        lines += [
            "BEGIN:VEVENT",
            f"UID:{event_uid(item.email)}",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + dt.timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(f'{item.action}: {who}')}",
            f"DESCRIPTION:{_escape(description)}",
            "TRANSP:TRANSPARENT",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_escape(f'{item.action}: {who}')}",
            f"TRIGGER:PT{REMINDER_HOUR}H",
            "END:VALARM",
            "END:VEVENT",
        ]
    for item in deadlines:
        title = f"Applications close: {item.role} at {item.company}" if item.role else f"Applications close: {item.company}"
        details = [f"The application deadline for {item.role or 'the role'} at {item.company} is {_day(item.day)}."]
        if item.contacts:
            details.append(f"You're in touch with {', '.join(item.contacts)} there.")
        if item.link:
            details.append(f"Job posting: {item.link}")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{deadline_uid(item.company, item.role, item.day)}",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{item.day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{item.day + dt.timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(title)}",
            f"DESCRIPTION:{_escape(chr(10).join(details))}",
        ]
        if item.link:
            lines.append(f"URL:{item.link}")
        lines += [
            "TRANSP:TRANSPARENT",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_escape(title)}",
            f"TRIGGER:-P1DT{24 - REMINDER_HOUR}H",  # 9am two days before
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)
