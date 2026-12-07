"""Follow-up sequences: email 1, then a follow-up, then an optional final nudge, then stop.

Where each contact is comes from how many emails the sent log shows they've been sent, so nothing
extra is stored. Replies (and any stage such as Interview or Rejected) end the sequence, because
those contacts are never emailed again.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from pathlib import Path

FIRST_EMAIL, FOLLOW_UP, FINAL_NUDGE = 1, 2, 3
DEFAULT_FINAL_NUDGE_DAYS = 7
STEP_NAMES = {FOLLOW_UP: "Follow-up", FINAL_NUDGE: "Final nudge"}
DUE_BADGES = {FOLLOW_UP: "Follow up", FINAL_NUDGE: "Final nudge"}  # Recruiters table: "Follow up (8d)"


@dataclass(frozen=True)
class Sequence:
    followup_days: int  # days after the first email
    final_nudge_days: int = 0  # days after the follow-up; 0 = no final nudge

    @property
    def total_emails(self) -> int:
        return FINAL_NUDGE if self.final_nudge_days > 0 else FOLLOW_UP

    def gap_before(self, step: int) -> int | None:
        """Days to wait after the previous email before this step, or None if the step isn't used."""
        if step == FOLLOW_UP:
            return self.followup_days
        if step == FINAL_NUDGE and self.final_nudge_days > 0:
            return self.final_nudge_days
        return None

    def status(self, sends: int, last_sent: dt.datetime | None) -> "SequenceStatus":
        """Where a contact is, given how many emails they've had and when the last one went."""
        step = sends + 1
        gap = self.gap_before(step) if sends >= FIRST_EMAIL else None
        if gap is None:
            return SequenceStatus(sends, self.total_emails, None, None)
        due = last_sent.date() + dt.timedelta(days=gap) if last_sent else None
        return SequenceStatus(sends, self.total_emails, step, due)


@dataclass(frozen=True)
class SequenceStatus:
    sends: int
    total: int
    next_step: int | None  # FOLLOW_UP or FINAL_NUDGE, None once the sequence is finished
    due: dt.date | None  # None if finished, or if the last send date is unknown

    @property
    def finished(self) -> bool:
        return self.sends >= 1 and self.next_step is None

    @property
    def next_name(self) -> str:
        return STEP_NAMES.get(self.next_step or 0, "")

    def is_due(self, today: dt.date) -> bool:
        return self.next_step is not None and self.due is not None and today >= self.due


def sent_counts(log_path: Path) -> dict[str, int]:
    """How many emails each address (lowercase) has been sent, from sent_log.csv."""
    counts: dict[str, int] = {}
    if not log_path.is_file():
        return counts
    try:
        with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if (row.get("status") or "").strip().lower() == "sent":
                    email = (row.get("email") or "").strip().lower()
                    if email:
                        counts[email] = counts.get(email, 0) + 1
    except (OSError, UnicodeDecodeError, csv.Error):
        return {}
    return counts


def sends_for(email: str, status: str, counts: dict[str, int]) -> int:
    """Emails sent to a contact: the sent log's count, or 1 for a row marked sent before the log existed."""
    logged = counts.get((email or "").strip().lower(), 0)
    return max(logged, 1 if status == "sent" else 0)


def is_final_nudge_template_path(path: Path) -> bool:
    return "nudge" in path.stem.lower()
