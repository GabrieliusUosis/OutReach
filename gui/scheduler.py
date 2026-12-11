"""Scheduled sending: hold a confirmed batch until its time, then send it through the normal batch sender.

Nothing is sent while OutReach is closed. The plan is saved to scheduled_send.json so the app can
offer to set it up again (or send it now) the next time it opens.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import dataclass, field
from tkinter import messagebox

import domain_check
import schedule
import send_emails as core

TICK_MS = 30_000  # re-check at least this often, so sleep or a clock change can't make it miss
BUSY_RETRY_MS = 15_000


@dataclass
class BatchEntry:
    """One confirmed email, exactly as reviewed."""

    rec: core.RecruiterRow
    subject: str
    body: str
    pdf: tuple[bytes | None, str | None, str]
    template_label: str  # recorded in sent_log.csv for the Stats screen
    tag: str = ""  # extra note in the activity log, e.g. " [Founder Eng]"
    followup: bool = False


@dataclass
class ScheduledBatch:
    plan: schedule.SchedulePlan
    cfg: core.Config
    entries: dict[str, BatchEntry]  # by lowercase email
    tpl_label: str
    sent: int = 0
    failed: int = 0
    not_sent: list[str] = field(default_factory=list)  # "name <email>: reason"


class SchedulerMixin:
    """Mixed into OutreachApp (see app.py)."""

    _scheduled: ScheduledBatch | None = None
    _schedule_after_id: str | None = None

    @property
    def schedule_path(self):
        return self.base_dir / schedule.SCHEDULE_FILE

    # --- Starting and cancelling ------------------------------------------------------------

    def _start_schedule(self, plan: schedule.SchedulePlan, cfg: core.Config, entries: list[BatchEntry], tpl_label: str) -> None:
        self._scheduled = ScheduledBatch(plan, cfg, {e.rec.email.lower(): e for e in entries}, tpl_label)
        self._save_schedule()
        now = dt.datetime.now()
        self.append_log(f"--- Scheduled {plan.summary(now)} [template: {tpl_label}] ---", "info")
        self._set_status(f"Scheduled {plan.summary(now)}. Keep OutReach open.", self.theme["success"])
        self._show_toast(f"✓ Scheduled {len(entries)} email(s)", subtitle=f"{schedule.describe(plan.start, now).capitalize()}. Keep OutReach open.")
        self._arm_schedule_timer()

    def cancel_schedule(self, *, ask: bool = True) -> None:
        batch = self._scheduled
        if batch is None:
            return
        left = len(batch.plan.remaining())
        if ask and not messagebox.askyesno(
            "Cancel Scheduled Send?",
            f"Cancel the {left} scheduled email(s)? Nothing more will be sent from this batch.\n\n"
            "Your contacts stay as they are, so you can send or schedule them again later.",
            icon="warning",
            default="no",
            parent=self.root,
        ):
            return
        self._end_schedule()
        self.append_log(f"[INFO] Scheduled send cancelled ({left} email(s) not sent).", "warn")
        self._set_status("Scheduled send cancelled.", self.theme["text_secondary"])

    def _end_schedule(self) -> None:
        self._scheduled = None
        self._cancel_schedule_timer()
        schedule.clear_plan(self.schedule_path)
        self._refresh_schedule_banner()

    def _save_schedule(self) -> None:
        if self._scheduled is None:
            return
        try:
            schedule.save_plan(self.schedule_path, self._scheduled.plan)
        except OSError as exc:
            self.append_log(f"[WARN] Couldn't save the schedule to {self.schedule_path.name}: {exc}", "warn")

    # --- Timer ---------------------------------------------------------------------------------

    def _cancel_schedule_timer(self) -> None:
        if self._schedule_after_id is not None:
            try:
                self.root.after_cancel(self._schedule_after_id)
            except Exception:
                pass
            self._schedule_after_id = None

    def _arm_schedule_timer(self, delay_ms: int | None = None) -> None:
        self._cancel_schedule_timer()
        self._refresh_schedule_banner()
        batch = self._scheduled
        if batch is None or getattr(self, "_destroyed", False):
            return
        left = batch.plan.remaining()
        if not left:
            return
        if delay_ms is None:
            wait = (left[0][1] - dt.datetime.now()).total_seconds() * 1000
            delay_ms = int(max(0, min(wait, TICK_MS)))
        self._schedule_after_id = self.root.after(delay_ms, self._schedule_tick)

    def _schedule_tick(self) -> None:
        self._schedule_after_id = None
        batch = self._scheduled
        if batch is None:
            return
        left = batch.plan.remaining()
        if left and left[0][1] <= dt.datetime.now():
            self._fire_schedule()
        else:
            self._arm_schedule_timer()

    # --- Sending what's due ----------------------------------------------------------------

    def _fire_schedule(self) -> None:
        batch = self._scheduled
        if batch is None:
            return
        if self.is_busy:  # a test send, reply check or the previous email is still going
            self._arm_schedule_timer(BUSY_RETRY_MS)
            return
        now = dt.datetime.now()
        due_items = [(email, when) for email, when in batch.plan.remaining() if when <= now]
        due = [email for email, _ in due_items]
        if not self.csv_col_map:
            self.append_log("[WARN] Your contacts file couldn't be read, so the scheduled send is waiting.", "warn")
            self._arm_schedule_timer(BUSY_RETRY_MS)
            return
        ready = self._recheck_scheduled(batch, due)
        batch.plan.done.extend(due)
        self._save_schedule()
        if ready:
            late = " (late: OutReach was busy or the computer was asleep)" if now - due_items[0][1] > dt.timedelta(minutes=5) else ""
            done_so_far = len(batch.plan.done) - len(due)
            total = len(batch.plan.emails)
            if batch.plan.spread:
                intro = f"--- Scheduled email {done_so_far + 1} of {total}{late} ---"
            else:
                intro = f"--- Starting scheduled batch of {len(ready)} email(s) via {batch.cfg.provider_spec.label} [template: {batch.tpl_label}]{late} ---"
            self._launch_batch(ready, cfg=batch.cfg, intro=intro, scheduled=True)
        else:
            self._after_scheduled_chunk()

    def _recheck_scheduled(self, batch: ScheduledBatch, due: list[str]) -> list[BatchEntry]:
        """Re-check each due email against the contacts as they are now. Returns those still OK to send,
        pointing at their current rows; the rest are noted in the log."""
        self.reload_sent_log()
        c = self.csv_col_map
        rows_by_email = {}
        for idx, row in enumerate(self.csv_rows):
            email = (row.get(c["email"]) or "").strip().lower() if c else ""
            if email and email not in rows_by_email:
                rows_by_email[email] = idx
        since = batch.plan.created.strftime("%Y-%m-%d %H:%M:%S")

        ready: list[BatchEntry] = []
        for email in due:
            entry = batch.entries.get(email.lower())
            if entry is None:
                continue
            idx = rows_by_email.get(email.lower())
            reason = None
            if idx is None:
                reason = "no longer in your contacts"
            else:
                status = core.normalize_status(self.csv_rows[idx].get(c["status"]))
                if core.is_stage_status(status):
                    reason = f"marked '{status}' since you scheduled it"
                elif status == "skip":
                    reason = "marked 'skip' since you scheduled it"
                elif self.latest_sent_map.get(email.lower(), "") >= since:
                    reason = "already emailed since you scheduled it"
                elif status == "sent" and not entry.followup:
                    reason = "already marked sent"
            if reason:
                self._note_not_sent(batch, entry, reason)
            else:
                ready.append(dataclasses.replace(entry, rec=dataclasses.replace(entry.rec, row_index=idx, csv_line=idx + 2)))

        if ready and self.var_check_domains.get():
            problems = self._wait_for_background(
                lambda: domain_check.find_undeliverable(e.rec.email for e in ready), "Checking email addresses…"
            ) or []
            reasons = {email.lower(): reason for email, reason in problems}
            for entry in [e for e in ready if e.rec.email.lower() in reasons]:
                self._note_not_sent(batch, entry, reasons[entry.rec.email.lower()])
            ready = [e for e in ready if e.rec.email.lower() not in reasons]

        limit = batch.cfg.company_daily_limit
        if limit > 0:
            counts = dict(self.company_sent_today)
            within: list[BatchEntry] = []
            for entry in ready:
                key = core.company_key(entry.rec.company)
                if key and counts.get(key, 0) >= limit:
                    self._note_not_sent(batch, entry, f"already {limit} email(s) to {entry.rec.company} today")
                    continue
                counts[key] = counts.get(key, 0) + 1
                within.append(entry)
            ready = within

        room = max(0, batch.cfg.daily_limit - self.sent_today)
        for entry in ready[room:]:
            self._note_not_sent(batch, entry, f"daily limit of {batch.cfg.daily_limit} reached")
        return ready[:room]

    def _note_not_sent(self, batch: ScheduledBatch, entry: BatchEntry, reason: str) -> None:
        batch.not_sent.append(f"{entry.rec.name} <{entry.rec.email}>: {reason}")
        self.append_log(f"[SKIP] Scheduled email to {entry.rec.name} <{entry.rec.email}> not sent: {reason}", "warn")

    def _on_scheduled_chunk_done(self, sent: int, failed: int, stopped: bool) -> None:
        batch = self._scheduled
        if batch is None:
            return
        batch.sent += sent
        batch.failed += failed
        if stopped:
            left = len(batch.plan.remaining())
            self._end_schedule()
            if left:
                self.append_log(f"[STOP] Stopped: the rest of the scheduled batch ({left} email(s)) was cancelled.", "warn")
            self._set_progress(None, f"Stopped: {batch.sent} sent  |  {batch.failed} failed")
            return
        self._after_scheduled_chunk()

    def _after_scheduled_chunk(self) -> None:
        batch = self._scheduled
        if batch is None:
            return
        left = batch.plan.remaining()
        if left:
            nxt = schedule.describe(left[0][1], dt.datetime.now())
            self._set_progress(None, f"{batch.sent} of {len(batch.plan.emails)} scheduled emails sent · next {nxt}")
            self._arm_schedule_timer()
            return
        self._end_schedule()
        summary = f"Scheduled send finished: {batch.sent} sent  |  {batch.failed} failed"
        if batch.not_sent:
            summary += f"  |  {len(batch.not_sent)} not sent"
        self._set_progress(None, summary)
        self.append_log(f"--- {summary} ---", "ok" if not (batch.failed or batch.not_sent) else "warn")
        self._set_status(summary, self.theme["success"] if not (batch.failed or batch.not_sent) else self.theme["warn"])
        if self.var_alert_on_done.get():
            self._play_completion_sound()
            details = ""
            if batch.not_sent:
                details = "\n\nNot sent:\n" + "\n".join(f"•  {line}" for line in batch.not_sent[:8])
                if len(batch.not_sent) > 8:
                    details += f"\n…and {len(batch.not_sent) - 8} more"
            messagebox.showinfo("Scheduled Send Complete", f"{summary}{details}\n\nDetails saved to {self.log_path.name}.", parent=self.root)

    # --- Send screen banner ------------------------------------------------------------------

    def _refresh_schedule_banner(self) -> None:
        banner = getattr(self, "send_schedule_banner", None)
        if banner is None:
            return
        batch = self._scheduled
        if batch is None:
            banner.pack_forget()
            return
        now = dt.datetime.now()
        text = f"⏰  Scheduled: {batch.plan.summary(now)}"
        if batch.plan.spread and batch.plan.done:
            text += f"  ({len(batch.plan.done)} of {len(batch.plan.emails)} done)"
        self.send_schedule_lbl.configure(text=text)
        if not banner.winfo_manager():
            banner.pack(fill="x", pady=(0, self._s(10)), before=self.send_metrics_frame)

    def _schedule_blocks_new_send(self) -> bool:
        """True (after telling the user) if a scheduled batch is waiting, so another can't start."""
        if self._scheduled is None:
            return False
        messagebox.showinfo(
            "Batch Already Scheduled",
            f"You already have {self._scheduled.plan.summary(dt.datetime.now())}.\n\n"
            "Cancel it on the Send screen first, or wait until it has gone out.",
            parent=self.root,
        )
        return True

    # --- After a restart -------------------------------------------------------------------

    def _offer_schedule_restore(self) -> None:
        """If a schedule was saved but OutReach closed before it finished, offer to set it up again."""
        if self._scheduled is not None or getattr(self, "_destroyed", False):
            return
        plan = schedule.load_plan(self.schedule_path)
        if plan is None:
            return
        c = self.csv_col_map
        index_by_email = {}
        if c:
            for idx, row in enumerate(self.csv_rows):
                email = (row.get(c["email"]) or "").strip().lower()
                if email:
                    index_by_email.setdefault(email, idx)
        left = plan.remaining()
        indices = sorted({index_by_email[e.lower()] for e, _ in left if e.lower() in index_by_email})
        if not indices:
            schedule.clear_plan(self.schedule_path)
            return

        now = dt.datetime.now()
        when = schedule.describe(left[0][1], now)
        n = len(indices)
        if left[0][1] > now:
            heading = "Your scheduled send is paused"
            message = (
                f"You scheduled {n} email(s) for {when}, but OutReach was closed, so the schedule stopped.\n\n"
                "Set it up again? You'll review the emails again before anything is scheduled."
            )
            choices = [("again", "Schedule Again…", "primary"), ("discard", "Discard", "secondary")]
        else:
            heading = "Scheduled emails weren't sent"
            when = f"{left[0][1]:%a} {left[0][1].day} {left[0][1]:%b} at {left[0][1]:%H:%M}"
            message = (
                f"{n} email(s) were scheduled for {when}, while OutReach was closed, so they weren't sent.\n\n"
                "Review and send them now, or pick a new time?"
            )
            choices = [("send", "Review & Send Now", "primary"), ("again", "Pick a New Time…", "secondary"), ("discard", "Discard", "secondary")]
        choice = self._ask_choice("Scheduled Send", heading, message, choices)
        if choice is None:
            return  # closed the question: ask again next time
        schedule.clear_plan(self.schedule_path)
        if choice == "discard":
            self._set_status("Scheduled send discarded.", self.theme["text_secondary"])
            return

        self.selected_send_indices = set(indices)
        self.var_send_scope.set("selected")
        c_status = c["status"]
        if any(core.normalize_status(self.csv_rows[i].get(c_status)) == "sent" for i in indices):
            self.var_allow_followup_resend.set(True)
        self.refresh_all_indicators()
        self.show_view("send")
        if choice == "send":
            self.root.after(50, self.start_live_send)
        else:
            preset = plan if left[0][1] > now else None
            self.root.after(50, lambda: self.start_live_send(schedule_mode=True, preset=preset))
