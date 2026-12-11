"""Bounce detection: reading bounce notices over IMAP and Outlook, and marking contacts Bounced."""

import contextlib
import datetime as dt
import imaplib
import io
import os
import re
import socketserver
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import reply_check as rc
import send_emails as core
from stats import compute_stats


def local(*args):
    return dt.datetime(*args)


def imap_internaldate(when: dt.datetime) -> str:
    return when.astimezone().strftime("%d-%b-%Y %H:%M:%S %z")


GMAIL_HEADERS = (
    "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
    "Subject: Delivery Status Notification (Failure)\r\n"
    "X-Failed-Recipients: amie@acme.com\r\n\r\n"
)
GMAIL_TEXT = "** Address not found **\r\n\r\nYour message wasn't delivered to amie@acme.com because the address couldn't be found.\r\n"

POSTFIX_HEADERS = "From: MAILER-DAEMON@mail.protonmail.ch (Mail Delivery System)\r\nSubject: Undelivered Mail Returned to Sender\r\n\r\n"


def postfix_text(recipient: str, action: str = "failed") -> str:
    return (
        "--b1\r\nContent-Description: Notification\r\nContent-Type: text/plain\r\n\r\n"
        f"This is the mail system.\r\n\r\n<{recipient}>: host mx said: 550 5.1.1 User unknown\r\n\r\n"
        "--b1\r\nContent-Type: message/delivery-status\r\n\r\n"
        "Reporting-MTA: dns; mail.protonmail.ch\r\n\r\n"
        f"Final-Recipient: rfc822; {recipient}\r\nOriginal-Recipient: rfc822;{recipient}\r\n"
        f"Action: {action}\r\nStatus: 5.1.1\r\n\r\n"
        "--b1\r\nContent-Type: message/rfc822\r\n\r\n"
        f"From: me@proton.me\r\nTo: {recipient}\r\nSubject: Internships\r\n\r\nHi there,\r\n"
    )


class FailedRecipientsTests(unittest.TestCase):
    def test_gmail_header(self):
        self.assertEqual(rc.failed_recipients({"X-Failed-Recipients": "Amie@Acme.com, lee@beta.io"}, ""), {"amie@acme.com", "lee@beta.io"})

    def test_delivery_status_report(self):
        self.assertEqual(rc.failed_recipients({}, postfix_text("lee@beta.io")), {"lee@beta.io"})

    def test_delayed_is_not_a_failure(self):
        self.assertEqual(rc.failed_recipients({}, postfix_text("lee@beta.io", action="delayed")), set())

    def test_nothing_structured(self):
        self.assertIsNone(rc.failed_recipients({}, "Sorry, we couldn't deliver your message to amie@acme.com."))

    def test_failure_subjects(self):
        self.assertTrue(rc.is_failure_notice("Delivery Status Notification (Failure)"))
        self.assertTrue(rc.is_failure_notice("Undeliverable: Sorry for the delay"))
        self.assertFalse(rc.is_failure_notice("Delivery Status Notification (Delay)"))
        self.assertFalse(rc.is_failure_notice("Delayed Mail (still being retried)"))
        self.assertFalse(rc.is_failure_notice("Delivery delayed: Internships"))


class FakeBounceImap:
    """Answers the bounce search and the two-part FETCH the way imaplib hands them back."""

    def __init__(self, notices):
        self.notices = notices  # (uid, headers, text, received)
        self.commands = []

    def uid(self, command, *args):
        self.commands.append((command, args))
        if command == "SEARCH":
            return "OK", [b" ".join(str(n[0]).encode() for n in self.notices)]
        uid_set, items = args
        assert "BODY.PEEK[HEADER.FIELDS" in items and "BODY.PEEK[TEXT]<0.32768>" in items, items
        wanted = {int(u) for u in uid_set.split(",")}
        out = []
        for uid, headers, text, received in self.notices:
            if uid in wanted:
                hdr, body = headers.encode(), text.encode()
                out.append((f'{uid} (UID {uid} INTERNALDATE "{imap_internaldate(received)}" BODY[HEADER.FIELDS (FROM)] {{{len(hdr)}}}'.encode(), hdr))
                out.append((f" BODY[TEXT]<0> {{{len(body)}}}".encode(), body))
                out.append(b")")
        return "OK", out


class FindBouncesImapTests(unittest.TestCase):
    candidates = [rc.Candidate("amie@acme.com", local(2026, 12, 1, 9, 0)), rc.Candidate("lee@beta.io", local(2026, 12, 3, 9, 0))]

    def run_check(self, notices):
        self.conn = FakeBounceImap(notices)
        return [(b.email, b.bounced, b.automatic) for b in rc.find_bounces_imap(self.conn, self.candidates)]

    def test_gmail_and_proton_notices(self):
        found = self.run_check([
            (1, GMAIL_HEADERS, GMAIL_TEXT, local(2026, 12, 1, 9, 1)),
            (2, POSTFIX_HEADERS, postfix_text("lee@beta.io"), local(2026, 12, 3, 9, 2)),
        ])
        self.assertEqual(found, [("amie@acme.com", True, True), ("lee@beta.io", True, True)])

    def test_searches_mail_system_senders_since_the_first_send(self):
        self.run_check([])
        self.assertEqual(self.conn.commands[0], ("SEARCH", ('(SINCE 01-Dec-2026 OR FROM "mailer-daemon" FROM "postmaster")',)))

    def test_ignores_delays_old_notices_and_strangers(self):
        found = self.run_check([
            (1, POSTFIX_HEADERS.replace("Undelivered Mail Returned to Sender", "Delayed Mail (still being retried)"),
             postfix_text("amie@acme.com", action="delayed"), local(2026, 12, 2)),
            (2, POSTFIX_HEADERS, postfix_text("lee@beta.io"), local(2026, 12, 2)),  # before we emailed Lee
            (3, POSTFIX_HEADERS, postfix_text("someone@else.org"), local(2026, 12, 4)),
        ])
        self.assertEqual(found, [])

    def test_falls_back_to_the_address_mentioned(self):
        headers = "From: postmaster@acme.com\r\nSubject: Mail delivery failed\r\n\r\n"
        found = self.run_check([(1, headers, "Could not deliver to amie@ac=\r\nme.com: no such user", local(2026, 12, 2))])
        self.assertEqual(found, [("amie@acme.com", True, True)])

    def test_a_notice_about_two_contacts_marks_nobody(self):
        headers = "From: postmaster@acme.com\r\nSubject: Mail delivery failed\r\n\r\n"
        found = self.run_check([(1, headers, "Failed: amie@acme.com and lee@beta.io", local(2026, 12, 4))])
        self.assertEqual(found, [("", True, True)])


class _WireBounceHandler(socketserver.StreamRequestHandler):
    """A real IMAP wire exchange, so imaplib splits the two literals the way it really does."""

    notices = []

    def handle(self):
        w = self.wfile.write
        w(b"* OK IMAP4rev1 ready\r\n")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            tag, _, rest = line.decode().rstrip("\r\n").partition(" ")
            upper = rest.upper()
            if upper.startswith("CAPABILITY"):
                w(b"* CAPABILITY IMAP4rev1\r\n")
            elif upper.startswith("EXAMINE"):
                w(f"* {len(self.notices)} EXISTS\r\n{tag} OK [READ-ONLY] done\r\n".encode())
                continue
            elif upper.startswith("UID SEARCH"):
                w(("* SEARCH " + " ".join(str(n[0]) for n in self.notices) + "\r\n").encode())
            elif upper.startswith("UID FETCH"):
                for seq, (uid, headers, text, when) in enumerate(self.notices, start=1):
                    hdr, body = headers.encode(), text.encode()
                    w(f'* {seq} FETCH (UID {uid} INTERNALDATE "{when}" BODY[HEADER.FIELDS (FROM)] {{{len(hdr)}}}\r\n'.encode())
                    w(hdr)
                    w(f" BODY[TEXT]<0> {{{len(body)}}}\r\n".encode())
                    w(body)
                    w(b")\r\n")
            elif upper.startswith("LOGOUT"):
                w(b"* BYE\r\n" + f"{tag} OK LOGOUT completed\r\n".encode())
                return
            w(f"{tag} OK done\r\n".encode())


class RealImapLibBounceTests(unittest.TestCase):
    def test_two_part_fetch_round_trip(self):
        _WireBounceHandler.notices = [
            (4, GMAIL_HEADERS, GMAIL_TEXT, imap_internaldate(local(2026, 12, 2, 10, 0))),
            (5, POSTFIX_HEADERS, postfix_text("lee@beta.io"), imap_internaldate(local(2026, 12, 4, 10, 0))),
        ]
        server = socketserver.TCPServer(("127.0.0.1", 0), _WireBounceHandler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        conn = imaplib.IMAP4("127.0.0.1", server.server_address[1], timeout=5)
        conn.login("student@gmail.com", "app-password")
        try:
            conn.select("INBOX", readonly=True)  # find_replies_imap has done this by now
            bounces = rc.find_bounces_imap(conn, FindBouncesImapTests.candidates)
        finally:
            conn.logout()
        self.assertEqual(
            [(b.email, b.received_at) for b in bounces],
            [("amie@acme.com", local(2026, 12, 2, 10, 0)), ("lee@beta.io", local(2026, 12, 4, 10, 0))],
        )


class FakeOutlook:
    """Graph $batch answering the bounce-notice list and the Sent Items lookups."""

    def __init__(self, notices, by_conversation=None, by_subject=None, list_status=200):
        self.notices = notices
        self.by_conversation = by_conversation or {}
        self.by_subject = by_subject or {}
        self.list_status = list_status
        self.urls = []

    def __call__(self, url, body, token):
        responses = []
        for req in body["requests"]:
            self.urls.append(req["url"])
            path, _, query = req["url"].partition("?")
            params = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
            flt = params.get("$filter", "")
            if path == "/me/messages":
                responses.append({"id": req["id"], "status": self.list_status, "body": {"value": self.notices}})
            elif flt.startswith("conversationId eq"):
                key = re.search(r"'(.*)'", flt).group(1)
                responses.append({"id": req["id"], "status": 200, "body": {"value": self.by_conversation.get(key, [])}})
            else:
                key = re.search(r"'(.*)'", flt).group(1).replace("''", "'")
                responses.append({"id": req["id"], "status": 200, "body": {"value": self.by_subject.get(key, [])}})
        return 200, {"responses": responses}, {}


def utc(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ndr(subject, received, conversation=""):
    return {"subject": subject, "receivedDateTime": utc(received), "conversationId": conversation}


def sent_item(to, when):
    return {"toRecipients": [{"emailAddress": {"address": to}}], "sentDateTime": utc(when)}


class FindBouncesGraphTests(unittest.TestCase):
    candidates = FindBouncesImapTests.candidates

    def run_check(self, graph):
        return [(b.email, b.bounced) for b in rc.find_bounces_graph(lambda force: "tok", self.candidates, http=graph)]

    def test_matched_through_the_conversation(self):
        graph = FakeOutlook(
            [ndr("Undeliverable: Internships at Acme", local(2026, 12, 1, 9, 2), "conv-1")],
            by_conversation={"conv-1": [sent_item("Amie@Acme.com", local(2026, 12, 1, 9, 0))]},
        )
        self.assertEqual(self.run_check(graph), [("amie@acme.com", True)])
        self.assertIn("startswith(subject,'Undeliverable')", urllib.parse.unquote(graph.urls[0]))
        self.assertIn("receivedDateTime ge ", urllib.parse.unquote(graph.urls[0]))

    def test_falls_back_to_the_subject(self):
        graph = FakeOutlook(
            [ndr("Undeliverable: Lee's team at Beta", local(2026, 12, 3, 9, 5), "conv-x")],
            by_subject={"Lee's team at Beta": [
                sent_item("lee@beta.io", local(2026, 12, 3, 9, 0)),
                sent_item("lee@beta.io", local(2026, 12, 10, 9, 0)),  # after the notice: not it
            ]},
        )
        self.assertEqual(self.run_check(graph), [("lee@beta.io", True)])

    def test_same_subject_to_two_contacts_marks_nobody(self):
        graph = FakeOutlook(
            [ndr("Undeliverable: Internships", local(2026, 12, 3, 9, 5))],
            by_subject={"Internships": [sent_item("amie@acme.com", local(2026, 12, 3, 9, 0)), sent_item("lee@beta.io", local(2026, 12, 3, 9, 1))]},
        )
        self.assertEqual(self.run_check(graph), [("", True)])

    def test_unsupported_filter_is_an_error_the_reply_check_survives(self):
        graph = FakeOutlook([], list_status=400)
        with self.assertRaises(rc.ReplyCheckError):
            self.run_check(graph)
        self.assertEqual(rc._bounces_or_none(lambda: self.run_check(graph)), [])


class EntryPointTests(unittest.TestCase):
    def test_bounce_errors_keep_the_replies(self):
        reply = rc.Reply("amie@acme.com", local(2026, 12, 2), "Re: hi", False)
        cfg = mock.Mock(provider_key="gmail", gmail_app_password="pw", smtp_username="", gmail_address="me@gmail.com")
        cfg.provider_spec.transport = "smtp"
        cfg.provider_spec.allow_loopback_self_signed = False
        with mock.patch.object(rc, "open_imap"), mock.patch.object(rc, "find_replies_imap", return_value=[reply]), \
                mock.patch.object(rc, "find_bounces_imap", side_effect=imaplib.IMAP4.error("BAD search")):
            self.assertEqual(rc.check_for_replies(cfg, [rc.Candidate("amie@acme.com", local(2026, 12, 1))]), [reply])


COL = {"name": "name", "email": "email", "company": "company", "status": "status", "sent_at": "sent_at"}


def row(email, status="sent"):
    return {"name": email.split("@")[0], "email": email, "company": "Acme", "status": status, "sent_at": "2026-12-01 09:00:00"}


class MarkBouncedTests(unittest.TestCase):
    def test_marks_bounced_contacts_only(self):
        rows = [row("amie@acme.com"), row("lee@beta.io"), row("jo@gamma.dev", status="interview"), row("kim@delta.co")]
        replies = [
            rc.Reply("amie@acme.com", local(2026, 12, 2), "Delivery Status Notification (Failure)", True, bounced=True),
            rc.Reply("lee@beta.io", local(2026, 12, 2), "Mail delivery failed", True, bounced=True),
            rc.Reply("lee@beta.io", local(2026, 12, 3), "Re: hi", False),  # wrote back anyway: not bounced
            rc.Reply("jo@gamma.dev", local(2026, 12, 2), "Undeliverable", True, bounced=True),
            rc.Reply("", local(2026, 12, 2), "Undeliverable", True, bounced=True),
            rc.Reply("kim@delta.co", local(2026, 12, 2), "Out of office", True),
        ]
        self.assertEqual(core.mark_bounced(rows, COL, replies), [0])
        self.assertEqual([r["status"] for r in rows], ["bounced", "sent", "interview", "sent"])
        # A bounce isn't a reply.
        self.assertEqual(core.mark_replied(rows, COL, replies[:1]), [])

    def test_bounced_contacts_are_never_emailed_or_checked_again(self):
        self.assertTrue(core.is_stage_status("Bounced"))
        rows = [row("amie@acme.com", status="bounced")]
        self.assertEqual(core.reply_check_candidates(rows, COL, {"amie@acme.com": "2026-12-01 09:00:00"}), [])

    def test_stats_count_bounces(self):
        rows = [row("amie@acme.com", status="bounced"), row("lee@beta.io")]
        stats = compute_stats(rows, COL, [], today=dt.date(2026, 12, 11))
        self.assertEqual((stats.people_emailed, stats.stage_counts["bounced"], stats.answered), (2, 1, 0))


class CommandLineTests(unittest.TestCase):
    def test_check_replies_marks_bounces(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "recruiters.csv").write_text(
                "name,email,company,status,sent_at\n"
                "Amie,amie@acme.com,Acme,sent,2026-12-01 10:00:00\n"
                "Lee,lee@beta.io,Beta,sent,2026-12-01 10:00:00\n",
                encoding="utf-8",
            )
            (tmp / ".env").write_text("EMAIL_PROVIDER=gmail\nGMAIL_ADDRESS=me@gmail.com\nGMAIL_APP_PASSWORD=abcdabcdabcdabcd\n")

            def fake_check(cfg, candidates, progress=None):
                return [rc.Reply("lee@beta.io", local(2026, 12, 2), "Delivery Status Notification (Failure)", True, bounced=True)]

            out = io.StringIO()
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.object(core, "check_for_replies", fake_check), contextlib.redirect_stdout(out):
                    code = core.main(["--check-replies", "--env", str(tmp / ".env")])
            finally:
                os.chdir(old_cwd)
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("[BOUNCED] Lee <lee@beta.io> (Beta)", out.getvalue())
            self.assertNotIn("[AUTO]", out.getvalue())
            _, rows, _ = core.load_recruiters_csv(tmp / "recruiters.csv")
            self.assertEqual([r["status"] for r in rows], ["sent", "bounced"])


if __name__ == "__main__":
    unittest.main()
