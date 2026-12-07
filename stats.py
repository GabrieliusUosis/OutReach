"""Outreach stats (emails per week, reply rate, replies by company and template), calculated locally.

Reads only recruiters.csv rows and sent_log.csv rows; nothing leaves the computer.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from send_emails import normalize_status, parse_sent_datetime

# Statuses that mean the person answered (a rejection is still an answer).
ANSWERED = frozenset({"replied", "interview", "offer", "rejected"})
STAGE_ORDER = ("replied", "interview", "offer", "rejected", "no response")
NO_COMPANY = "(no company)"
NOT_RECORDED = "Not recorded"  # sends from before the sent log had a template column


@dataclass
class GroupStat:
    name: str
    emailed: int = 0
    answered: int = 0

    @property
    def rate(self) -> float | None:
        return self.answered / self.emailed if self.emailed else None


@dataclass
class WeekStat:
    start: dt.date  # Monday
    first_emails: int = 0
    followups: int = 0

    @property
    def total(self) -> int:
        return self.first_emails + self.followups


@dataclass
class OutreachStats:
    people_emailed: int = 0
    emails_sent: int = 0
    followups_sent: int = 0
    failed: int = 0
    answered: int = 0
    stage_counts: dict[str, int] = field(default_factory=dict)
    weeks: list[WeekStat] = field(default_factory=list)  # oldest first
    by_company: list[GroupStat] = field(default_factory=list)
    by_template: list[GroupStat] = field(default_factory=list)

    @property
    def reply_rate(self) -> float | None:
        return self.answered / self.people_emailed if self.people_emailed else None

    @property
    def templates_recorded(self) -> bool:
        return any(g.name != NOT_RECORDED for g in self.by_template)


def load_log_rows(log_path: Path) -> list[dict[str, str]]:
    if not log_path.is_file():
        return []
    with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def _group(groups: dict[str, GroupStat], name: str) -> GroupStat:
    key = name.strip().lower()
    if key not in groups:
        groups[key] = GroupStat(name.strip())
    return groups[key]


def _sorted_groups(groups: dict[str, GroupStat]) -> list[GroupStat]:
    return sorted(groups.values(), key=lambda g: (-g.answered, -g.emailed, g.name.lower()))


def compute_stats(
    raw_rows: list[dict[str, str]],
    col_map: dict[str, str],
    log_rows: list[dict[str, str]],
    *,
    today: dt.date | None = None,
    weeks: int = 12,
) -> OutreachStats:
    today = today or dt.date.today()
    stats = OutreachStats(stage_counts={s: 0 for s in STAGE_ORDER})

    # Each sent email from the log, oldest first; the first per address is the first email, the rest follow-ups.
    sends: list[tuple[dt.datetime, str, dict[str, str]]] = []
    for row in log_rows:
        status = (row.get("status") or "").strip().lower()
        if status == "failed":
            stats.failed += 1
        if status != "sent":
            continue
        email = (row.get("email") or "").strip().lower()
        when = parse_sent_datetime(row.get("timestamp") or "") or parse_sent_datetime(row.get("date") or "")
        if email and when:
            sends.append((when, email, row))
    sends.sort(key=lambda s: s[0])

    first_send: dict[str, dict[str, str]] = {}  # email -> its first sent-log row ({} if only in recruiters.csv)
    send_times: list[tuple[dt.datetime, bool]] = []  # (when, is_followup)
    for when, email, row in sends:
        is_followup = email in first_send
        if not is_followup:
            first_send[email] = row
        send_times.append((when, is_followup))

    # Contacts from recruiters.csv: status, company. Anyone sent to or at a stage counts as emailed,
    # even if the log is missing (e.g. sends from before the log existed).
    contacts: dict[str, tuple[str, str]] = {}  # email -> (status, company)
    for row in raw_rows:
        email = (row.get(col_map["email"]) or "").strip().lower()
        if not email:
            continue
        status = normalize_status(row.get(col_map["status"]))
        company = (row.get(col_map["company"]) or "").strip()
        contacts[email] = (status, company)
        if email not in first_send and (status == "sent" or status in ANSWERED or status == "no response"):
            when = parse_sent_datetime(row.get(col_map["sent_at"]) or "")
            first_send[email] = {}
            if when:
                send_times.append((when, False))

    companies: dict[str, GroupStat] = {}
    templates: dict[str, GroupStat] = {}
    for email, log_row in first_send.items():
        status, company = contacts.get(email, ("", ""))
        company = company or (log_row.get("company") or "").strip() or NO_COMPANY
        template = (log_row.get("template") or "").strip() or NOT_RECORDED
        answered = status in ANSWERED
        stats.people_emailed += 1
        stats.answered += answered
        if status in stats.stage_counts:
            stats.stage_counts[status] += 1
        for group in (_group(companies, company), _group(templates, template)):
            group.emailed += 1
            group.answered += answered

    stats.emails_sent = len(send_times)
    stats.followups_sent = sum(1 for _, f in send_times if f)
    stats.by_company = _sorted_groups(companies)
    stats.by_template = _sorted_groups(templates)

    this_week = week_start(today)
    buckets = {this_week - dt.timedelta(weeks=n): WeekStat(this_week - dt.timedelta(weeks=n)) for n in range(weeks)}
    for when, is_followup in send_times:
        bucket = buckets.get(week_start(when.date()))
        if bucket is not None:
            if is_followup:
                bucket.followups += 1
            else:
                bucket.first_emails += 1
    stats.weeks = [buckets[k] for k in sorted(buckets)]
    return stats
