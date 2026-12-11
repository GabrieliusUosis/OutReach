"""Checking the inbox for replies (read-only) and marking those contacts Replied."""

from __future__ import annotations

import threading
import time
from tkinter import messagebox

import send_emails as core

# Don't re-check automatically before queueing follow-ups if we checked this recently.
AUTO_CHECK_MIN_GAP_SECONDS = 10 * 60
_LIST_LIMIT = 12


class RepliesMixin:
    """Checking the inbox for replies (read-only) and marking those contacts Replied. Mixed into OutreachApp (see app.py)."""

    def _reply_check_config(self) -> tuple[core.Config | None, str]:
        """Return (config, "") when a reply check can run, else (None, why not)."""
        try:
            cfg = self._current_config(use_send_delays=False, attach_override=False)
        except ValueError as exc:
            return None, str(exc)
        reason = core.reply_check_unsupported_reason(cfg.provider_key)
        if reason:
            return None, reason
        try:
            core.require_credentials(cfg)
        except ValueError as exc:
            return None, f"Set up your email account in Settings first.\n\n{exc}"
        return cfg, ""

    def check_replies(self) -> None:
        """The Check Replies button."""
        self._start_reply_check("manual")

    def _auto_check_replies_on_start(self) -> None:
        if self._destroyed or not self.var_auto_check_replies.get() or self.is_busy or not self.onboarding_completed:
            return
        self._start_reply_check("startup")

    def _should_check_before_followups(self) -> bool:
        return (
            self.var_auto_check_replies.get()
            and not self._reply_check_running
            and time.time() - self._last_reply_check > AUTO_CHECK_MIN_GAP_SECONDS
            and self._reply_check_config()[0] is not None
        )

    def _start_reply_check(self, mode: str, then=None) -> bool:
        """mode is "manual" (button), "startup" (quiet) or "followups" (before queueing). True if it started."""
        if self._reply_check_running or (mode != "startup" and self.is_busy):
            return False
        cfg, reason = self._reply_check_config()
        if cfg is None:
            if mode == "manual":
                messagebox.showwarning("Can't Check Replies", reason, parent=self.root)
            return False

        self.reload_sent_log()
        candidates = core.reply_check_candidates(self.csv_rows, self.csv_col_map, core.load_first_sent_map(self.log_path))
        if not candidates:
            self._last_reply_check = time.time()
            if mode == "manual":
                messagebox.showinfo(
                    "Check Replies",
                    "Nobody to check yet: no one you've emailed is still waiting on a reply.",
                    parent=self.root,
                )
            return False

        label = cfg.provider_spec.label
        self._reply_check_running = True
        self._reply_check_mode = mode
        self._reply_check_then = then
        if mode != "startup":
            self._set_busy(True, sending_batch=False)
            self._set_progress(0, f"Checking {label} for replies from {len(candidates)} contact(s)…", maximum=len(candidates))
        self._set_status(f"Checking {label} for replies (read-only)…", self.theme["text_secondary"])

        events = self.event_queue

        def progress(done: int, total: int) -> None:
            events.put(("replies_progress", {"done": done, "total": total}))

        def worker() -> None:
            try:
                replies = core.check_for_replies(cfg, candidates, progress=progress)
                events.put(("replies_done", {"replies": replies, "checked": len(candidates), "provider": label}))
            except core.ReplyCheckError as exc:
                events.put(("replies_err", {"msg": str(exc), "needs_signin": str(exc) == core.OUTLOOK_NEEDS_SIGNIN}))
            except core.AUTH_ERRORS as exc:
                events.put(("replies_err", {"msg": core.format_auth_error(cfg.provider_key, exc)}))
            except Exception as exc:
                events.put(("replies_err", {"msg": f"Connection failed: {type(exc).__name__}: {exc}"}))

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _handle_reply_event(self, kind: str, payload: dict) -> None:
        mode = self._reply_check_mode
        if kind == "replies_progress":
            if mode != "startup":
                self._set_progress(payload["done"], f"Checked {payload['done']}/{payload['total']} contact(s) for replies…")
            return

        self._reply_check_running = False
        self._last_reply_check = time.time()
        then, self._reply_check_then = self._reply_check_then, None
        if mode != "startup":
            self._set_busy(False)

        if kind == "replies_err":
            self._on_reply_check_failed(mode, payload)
        else:
            self._apply_reply_check(mode, payload)
        if then is not None:
            then()

    def _on_reply_check_failed(self, mode: str, payload: dict) -> None:
        msg = payload["msg"]
        if mode != "startup":
            self._set_progress(None, "Reply check failed.")
        self._set_status(f"Couldn't check for replies: {msg}"[:180], self.theme["warn"])
        if mode == "manual":
            self.root.update_idletasks()
            if payload.get("needs_signin") and hasattr(self, "start_outlook_signin"):
                if messagebox.askyesno("Outlook Permission Needed", f"{msg}\n\nSign in with Microsoft now?", parent=self.root):
                    self.start_outlook_signin()
            else:
                messagebox.showerror("Couldn't Check Replies", msg, parent=self.root)
        elif mode == "followups":
            self._show_toast(
                "Couldn't check for replies",
                subtitle="Follow-ups queued anyway: check nobody has answered before sending.",
                kind="warn",
                duration_ms=5000,
            )

    def _apply_reply_check(self, mode: str, payload: dict) -> None:
        replies: list[core.Reply] = payload["replies"]
        c = self.csv_col_map
        snap = self._snapshot_csv()
        changed = core.mark_replied(self.csv_rows, c, replies)
        bounced = core.mark_bounced(self.csv_rows, c, replies)
        if changed or bounced:
            if self._save_csv_or_warn():
                parts = [f"{len(changed)} replied"] if changed else []
                parts += [f"{len(bounced)} bounced"] if bounced else []
                self._push_undo(f"Mark {', '.join(parts)} (inbox check)", snap)
            else:
                self.csv_fieldnames, self.csv_col_map, self.csv_rows = snap
                changed, bounced = [], []
            self.refresh_all_indicators()

        first_reply: dict[str, core.Reply] = {}
        for r in sorted(replies, key=lambda r: r.received_at):
            if not r.automatic:
                first_reply.setdefault(r.email, r)
        first_bounce: dict[str, core.Reply] = {}
        for r in sorted(replies, key=lambda r: r.received_at):
            if r.bounced and r.email:
                first_bounce.setdefault(r.email, r)
        changed_emails = {self.csv_rows[i][c["email"]].strip().lower() for i in changed}
        bounced_emails = {self.csv_rows[i][c["email"]].strip().lower() for i in bounced}
        automatic_only = sorted({r.email for r in replies if r.automatic and not r.bounced} - set(first_reply))
        unmatched_bounces = sum(1 for r in replies if r.bounced and not r.email)

        def who(email: str) -> str:
            for row in self.csv_rows:
                if row[c["email"]].strip().lower() == email:
                    return f"{row[c['name']].strip()} ({row[c['company']].strip()})"
            return email

        n, b = len(changed), len(bounced)
        summary = f"Reply check: {n} new repl{'y' if n == 1 else 'ies'} from {payload['checked']} contact(s)"
        if b:
            summary += f", {b} bounced"
        if mode != "startup":
            self._set_progress(None, summary)
        self._set_status(summary, self.theme["success"] if n else (self.theme["warn"] if b else self.theme["text_secondary"]))

        if mode == "manual":
            lines: list[str] = []
            if n:
                lines.append(f"Marked {n} contact(s) as ★ Replied, so they won't get follow-ups:")
                for email in sorted(changed_emails, key=lambda e: first_reply[e].received_at)[:_LIST_LIMIT]:
                    lines.append(f"  • {who(email)}: replied {first_reply[email].received_at:%d %b}")
                if n > _LIST_LIMIT:
                    lines.append(f"  … and {n - _LIST_LIMIT} more")
            else:
                lines.append(f"No new replies from the {payload['checked']} people you've emailed.")
            if b:
                lines.append("")
                lines.append(f"Marked {b} contact(s) as Bounced: the address doesn't exist, so they won't get follow-ups:")
                for email in sorted(bounced_emails, key=lambda e: first_bounce[e].received_at)[:_LIST_LIMIT]:
                    lines.append(f"  • {who(email)}: {email}")
                if b > _LIST_LIMIT:
                    lines.append(f"  … and {b - _LIST_LIMIT} more")
                lines.append("Fix the address with Edit Recruiter (its Guess button suggests others) to email them again.")
            if n or b:
                lines.append("")
                lines.append("Undo with Ctrl+Z if any of these are wrong.")
            if unmatched_bounces:
                lines.append("")
                lines.append(
                    f"{unmatched_bounces} bounce notice(s) could be about more than one contact, so nobody was "
                    "marked. Look for “Undeliverable” or “Delivery Status Notification” in your inbox."
                )
            if automatic_only:
                lines.append("")
                lines.append("Automatic replies ignored (out of office, auto-acknowledgements):")
                lines.extend(f"  • {who(e)}" for e in automatic_only[:_LIST_LIMIT])
            lines.append("")
            lines.append(
                f"OutReach only read who wrote and when from {payload['provider']} (and, for bounce notices, "
                "which address failed), never what people wrote."
            )
            self.root.update_idletasks()  # show the updated table behind the dialog
            messagebox.showinfo("Reply Check Done", "\n".join(lines), parent=self.root)
        elif n or b:
            # One toast (a second would replace the first): replies first, bounces after.
            def names(emails: set[str]) -> str:
                shown = ", ".join(who(e).split(" (")[0] for e in sorted(emails)[:3])
                return shown + (f" and {len(emails) - 3} more" if len(emails) > 3 else "")

            bounce_line = f"{b} bounced (address doesn't exist): {names(bounced_emails)}. No follow-ups will go to them."
            if n:
                title = f"★ {n} new repl{'y' if n == 1 else 'ies'}"
                subtitle = f"{names(changed_emails)} marked Replied." + (f" {bounce_line}" if b else "")
            else:
                title = f"{b} email{'' if b == 1 else 's'} bounced"
                subtitle = f"{names(bounced_emails)}: the address doesn't exist. No follow-ups will go to {'it' if b == 1 else 'them'}."
            self._show_toast(title, subtitle=subtitle, kind="warn" if b else "success", duration_ms=6000 if b else 5000)
