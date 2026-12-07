"""Reply detection: picking who to check, IMAP and Microsoft Graph lookups, marking replies."""

import contextlib
import datetime as dt
import imaplib
import socketserver
import threading
import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import mail_providers
import reply_check as rc
import send_emails as core


def local(*args):
    return dt.datetime(*args)


def imap_internaldate(when: dt.datetime) -> str:
    """Format a naive local time the way IMAP servers report INTERNALDATE."""
    aware = when.astimezone()
    return aware.strftime("%d-%b-%Y %H:%M:%S %z")


class FakeImap:
    """Mimics the parts of imaplib.IMAP4 used by find_replies_imap, with real response shapes."""

    def __init__(self, messages, folders=None):
        # messages: list of (uid, raw_from, received_local, subject, extra_headers)
        self.messages = messages
        self.folders = folders if folders is not None else [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"',
            b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"',
        ]
        self.selected = None
        self.readonly = None
        self.commands = []

    def list(self):
        return "OK", self.folders

    def select(self, mailbox, readonly=False):
        self.selected, self.readonly = mailbox, readonly
        return "OK", [str(len(self.messages)).encode()]

    def uid(self, command, *args):
        self.commands.append((command, args))
        if command == "SEARCH":
            criteria = args[0]
            since = dt.datetime.strptime(re.search(r"SINCE (\S+)", criteria).group(1), "%d-%b-%Y").date()
            wanted = re.findall(r'FROM "([^"]+)"', criteria)
            hits = [
                str(uid).encode()
                for uid, raw_from, received, _subject, _extra in self.messages
                if received.date() >= since and any(w.lower() in raw_from.lower() for w in wanted)
            ]
            return "OK", [b" ".join(hits)]
        if command == "FETCH":
            uid_set, items = args
            assert "BODY.PEEK[HEADER.FIELDS" in items, "must only peek at headers"
            wanted = {int(u) for u in uid_set.split(",")}
            out = []
            for uid, raw_from, received, subject, extra in self.messages:
                if uid not in wanted:
                    continue
                headers = f"From: {raw_from}\r\nSubject: {subject}\r\n"
                headers += "".join(f"{k}: {v}\r\n" for k, v in extra.items())
                headers += "\r\n"
                raw = headers.encode()
                meta = f'{uid} (UID {uid} INTERNALDATE "{imap_internaldate(received)}" BODY[HEADER.FIELDS (FROM)] {{{len(raw)}}}'
                out.append((meta.encode(), raw))
                out.append(b")")
            return "OK", out
        raise AssertionError(f"unexpected command {command}")


class FindRepliesImapTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [
            rc.Candidate("amie@acme.com", local(2026, 12, 1, 9, 0)),
            rc.Candidate("lee@beta.io", local(2026, 12, 3, 9, 0)),
        ]

    def run_check(self, messages, **kwargs):
        self.conn = FakeImap(messages, **kwargs)
        return rc.find_replies_imap(self.conn, self.candidates)

    def test_finds_reply_after_the_send(self):
        replies = self.run_check([
            (1, "Amie Box <Amie@Acme.com>", local(2026, 12, 2, 14, 30), "Re: Internships at Acme", {}),
        ])
        self.assertEqual([(r.email, r.automatic, r.subject) for r in replies], [("amie@acme.com", False, "Re: Internships at Acme")])
        self.assertEqual(replies[0].received_at, local(2026, 12, 2, 14, 30))

    def test_opens_all_mail_read_only(self):
        self.run_check([])
        self.assertEqual((self.conn.selected, self.conn.readonly), ('"[Gmail]/All Mail"', True))

    def test_falls_back_to_inbox_without_an_all_mail_folder(self):
        self.run_check([], folders=[b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "Archive"'])
        self.assertEqual(self.conn.selected, "INBOX")

    def test_ignores_mail_sent_before_we_emailed_them(self):
        replies = self.run_check([(1, "lee@beta.io", local(2026, 12, 3, 8, 59), "Coffee chat?", {})])
        self.assertEqual(replies, [])

    def test_exact_address_only(self):
        # IMAP FROM is a substring search, so "xamie@acme.com" is returned but must not count.
        replies = self.run_check([(1, "xamie@acme.com", local(2026, 12, 2), "Hello", {})])
        self.assertEqual(replies, [])

    def test_automatic_replies_are_flagged(self):
        replies = self.run_check([
            (1, "amie@acme.com", local(2026, 12, 2), "Automatic reply: Internships", {}),
            (2, "lee@beta.io", local(2026, 12, 4), "Thanks for your email", {"Auto-Submitted": "auto-replied"}),
        ])
        self.assertEqual(sorted((r.email, r.automatic) for r in replies), [("amie@acme.com", True), ("lee@beta.io", True)])

    def test_search_uses_or_chain_and_since_date(self):
        self.run_check([])
        command, args = self.conn.commands[0]
        self.assertEqual(command, "SEARCH")
        self.assertEqual(args[0], '(SINCE 01-Dec-2026 OR FROM "amie@acme.com" FROM "lee@beta.io")')

    def test_many_contacts_are_searched_in_chunks(self):
        self.candidates = [rc.Candidate(f"p{i}@acme.com", local(2026, 12, 1)) for i in range(45)]
        self.run_check([])
        self.assertEqual(sum(1 for c, _ in self.conn.commands if c == "SEARCH"), 3)


class _WireImapHandler(socketserver.StreamRequestHandler):
    """Just enough of a real IMAP server (RFC 3501 wire format) to drive imaplib end to end."""

    messages = []  # (uid, raw_header_bytes, internaldate)
    log = []

    def send(self, line):
        self.wfile.write(line if isinstance(line, bytes) else line.encode())

    def handle(self):
        self.send("* OK IMAP4rev1 ready\r\n")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            tag, _, rest = line.decode().rstrip("\r\n").partition(" ")
            command = rest.split(" ")[0].upper()
            self.log.append(rest)
            if command == "CAPABILITY":
                self.send("* CAPABILITY IMAP4rev1\r\n")
            elif command == "LIST":
                self.send('* LIST (\\HasNoChildren) "/" "INBOX"\r\n')
                self.send('* LIST (\\HasNoChildren \\All) "/" "[Gmail]/All Mail"\r\n')
            elif command == "EXAMINE":
                self.send(f"* {len(self.messages)} EXISTS\r\n* FLAGS ()\r\n")
                self.send(f"{tag} OK [READ-ONLY] EXAMINE completed\r\n")
                continue
            elif rest.upper().startswith("UID SEARCH"):
                self.send("* SEARCH " + " ".join(str(m[0]) for m in self.messages) + "\r\n")
            elif rest.upper().startswith("UID FETCH"):
                for seq, (uid, raw, when) in enumerate(self.messages, start=1):
                    self.send(f'* {seq} FETCH (UID {uid} INTERNALDATE "{when}" BODY[HEADER.FIELDS (FROM)] {{{len(raw)}}}\r\n')
                    self.send(raw)
                    self.send(")\r\n")
            elif command == "LOGOUT":
                self.send("* BYE\r\n")
                self.send(f"{tag} OK LOGOUT completed\r\n")
                return
            self.send(f"{tag} OK {command} completed\r\n")


class RealImapLibTests(unittest.TestCase):
    def test_imaplib_round_trip(self):
        sent = local(2026, 12, 1, 9, 0)
        _WireImapHandler.messages = [
            (7, b"From: Amie Box <amie@acme.com>\r\nSubject: Re: Internships\r\n\r\n", imap_internaldate(local(2026, 12, 2, 10, 0))),
            (9, b"From: amie@acme.com\r\nSubject: Out of Office\r\nAuto-Submitted: auto-replied\r\n\r\n", imap_internaldate(local(2026, 12, 3, 10, 0))),
        ]
        _WireImapHandler.log = []
        server = socketserver.TCPServer(("127.0.0.1", 0), _WireImapHandler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        conn = imaplib.IMAP4("127.0.0.1", server.server_address[1], timeout=5)
        conn.login("student@gmail.com", "app-password")
        try:
            replies = rc.find_replies_imap(conn, [rc.Candidate("amie@acme.com", sent)])
        finally:
            conn.logout()
        self.assertEqual(
            [(r.email, r.received_at, r.subject, r.automatic) for r in replies],
            [("amie@acme.com", local(2026, 12, 2, 10, 0), "Re: Internships", False),
             ("amie@acme.com", local(2026, 12, 3, 10, 0), "Out of Office", True)],
        )
        self.assertIn('EXAMINE "[Gmail]/All Mail"', _WireImapHandler.log)
        self.assertTrue(any("BODY.PEEK[HEADER.FIELDS" in line for line in _WireImapHandler.log))


class FakeGraph:
    def __init__(self, messages_by_sender, *, first_status=200, throttle_once=False):
        self.messages = messages_by_sender
        self.first_status = first_status
        self.throttle_once = throttle_once
        self.calls = []

    def __call__(self, url, body, token):
        self.calls.append((url, body, token))
        if len(self.calls) == 1 and self.first_status != 200:
            return self.first_status, {"error": {"code": "InvalidAuthenticationToken", "message": "expired"}}, {}
        responses = []
        for req in body["requests"]:
            if self.throttle_once:
                self.throttle_once = False
                responses.append({"id": req["id"], "status": 429, "headers": {"Retry-After": "2"}, "body": {}})
                continue
            sender = re.search(r"address%20eq%20%27(.+?)%27", req["url"]).group(1).replace("%40", "@")
            responses.append({"id": req["id"], "status": 200, "body": {"value": self.messages.get(sender, [])}})
        return 200, {"responses": responses}, {}


def graph_message(sender, received_utc, subject):
    return {"from": {"emailAddress": {"address": sender}}, "receivedDateTime": received_utc, "subject": subject}


class FindRepliesGraphTests(unittest.TestCase):
    candidates = [rc.Candidate("amie@acme.com", local(2026, 12, 1, 9, 0)), rc.Candidate("lee@beta.io", local(2026, 12, 3, 9, 0))]

    def test_matches_replies_after_the_send(self):
        graph = FakeGraph({
            "amie@acme.com": [graph_message("Amie@Acme.com", "2026-12-05T10:00:00Z", "RE: Internships")],
            "lee@beta.io": [graph_message("lee@beta.io", "2026-11-20T10:00:00Z", "Old thread")],
        })
        replies = rc.find_replies_graph(lambda force: "tok", self.candidates, http=graph)
        self.assertEqual([(r.email, r.subject) for r in replies], [("amie@acme.com", "RE: Internships")])
        url, body, token = graph.calls[0]
        self.assertTrue(url.endswith("/$batch"))
        self.assertEqual(token, "tok")
        self.assertIn("%24select=from%2CreceivedDateTime%2Csubject", body["requests"][0]["url"])

    def test_refreshes_an_expired_token_once(self):
        graph = FakeGraph({}, first_status=401)
        tokens = []
        rc.find_replies_graph(lambda force: tokens.append(force) or ("new" if force else "old"), self.candidates, http=graph)
        self.assertEqual(tokens, [False, True])
        self.assertEqual(graph.calls[-1][2], "new")

    def test_missing_permission_asks_to_sign_in_again(self):
        graph = FakeGraph({}, first_status=403)
        with self.assertRaisesRegex(rc.ReplyCheckError, "Sign in with Microsoft"):
            rc.find_replies_graph(lambda force: "tok", self.candidates, http=graph)

    def test_waits_and_retries_when_throttled(self):
        graph = FakeGraph({"amie@acme.com": [graph_message("amie@acme.com", "2026-12-05T10:00:00Z", "Re: hi")]}, throttle_once=True)
        waits = []
        replies = rc.find_replies_graph(lambda force: "tok", self.candidates, http=graph, sleep=waits.append)
        self.assertEqual(waits, [2.0])
        self.assertEqual([r.email for r in replies], ["amie@acme.com"])

    def test_quotes_in_addresses_are_escaped(self):
        graph = FakeGraph({})
        rc.find_replies_graph(lambda force: "tok", [rc.Candidate("o'neil@acme.com", local(2026, 12, 1))], http=graph)
        self.assertIn("o%27%27neil%40acme.com", graph.calls[0][1]["requests"][0]["url"])


class CandidatesAndMarkingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def load(self, body):
        path = self.dir / "recruiters.csv"
        path.write_text("name,email,company,status,sent_at\n" + body, encoding="utf-8")
        return core.load_recruiters_csv(path)[1:]

    def test_only_emailed_contacts_not_at_a_stage(self):
        rows, col_map = self.load(
            "Sent,sent@a.com,A,sent,2026-12-04 10:00:00\n"
            "Logged,logged@a.com,A,,\n"
            "Never,never@a.com,A,,\n"
            "Replied,replied@a.com,A,replied,2026-12-01 10:00:00\n"
            "Offer,offer@a.com,A,offer,2026-12-01 10:00:00\n"
            "Skipped,skip@a.com,A,skip,\n"
        )
        first = {"logged@a.com": "2026-11-30 08:00:00", "sent@a.com": "2026-12-02 09:00:00"}
        cands = core.reply_check_candidates(rows, col_map, first)
        # The earliest send counts, so a reply to the first email isn't missed after a follow-up.
        self.assertEqual(
            [(c.email, c.sent_at) for c in cands],
            [("sent@a.com", local(2026, 12, 2, 9, 0)), ("logged@a.com", local(2026, 11, 30, 8, 0))],
        )

    def test_first_sent_map_reads_the_log(self):
        log = self.dir / "sent_log.csv"
        log.write_text(
            "timestamp,date,email,name,company,role,status,error\n"
            "2026-12-05 10:00:00,2026-12-05,A@a.com,A,A,r,sent,\n"
            "2026-12-01 10:00:00,2026-12-01,a@a.com,A,A,r,sent,\n"
            "2026-11-01 10:00:00,2026-11-01,a@a.com,A,A,r,failed,boom\n",
            encoding="utf-8",
        )
        self.assertEqual(core.load_first_sent_map(log), {"a@a.com": "2026-12-01 10:00:00"})

    def test_mark_replied_ignores_automatic_replies(self):
        rows, col_map = self.load(
            "Amie,amie@acme.com,Acme,sent,2026-12-01 10:00:00\n"
            "Lee,lee@beta.io,Beta,sent,2026-12-01 10:00:00\n"
            "Jo,jo@gamma.dev,Gamma,interview,2026-12-01 10:00:00\n"
        )
        replies = [
            rc.Reply("amie@acme.com", local(2026, 12, 2), "Re: hi", False),
            rc.Reply("lee@beta.io", local(2026, 12, 2), "Out of office", True),
            rc.Reply("jo@gamma.dev", local(2026, 12, 2), "Re: hi", False),
        ]
        self.assertEqual(core.mark_replied(rows, col_map, replies), [0])
        self.assertEqual([r["status"] for r in rows], ["replied", "sent", "interview"])
        self.assertEqual(rows[0]["sent_at"], "2026-12-01 10:00:00")


class CommandLineTests(unittest.TestCase):
    def test_check_replies_updates_the_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "recruiters.csv").write_text(
                "name,email,company,status,sent_at\n"
                "Amie,amie@acme.com,Acme,sent,2026-12-01 10:00:00\n"
                "Lee,lee@beta.io,Beta,sent,2026-12-01 10:00:00\n",
                encoding="utf-8",
            )
            (tmp / ".env").write_text("EMAIL_PROVIDER=gmail\nGMAIL_ADDRESS=me@gmail.com\nGMAIL_APP_PASSWORD=abcdabcdabcdabcd\n")
            seen = []

            def fake_check(cfg, candidates, progress=None):
                seen.append((cfg.provider_key, sorted(c.email for c in candidates)))
                return [rc.Reply("amie@acme.com", local(2026, 12, 2), "Re: hi", False)]

            out = io.StringIO()
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.object(core, "check_for_replies", fake_check), contextlib.redirect_stdout(out), \
                        mock.patch.dict(os.environ, {}, clear=False):
                    code = core.main(["--check-replies", "--env", str(tmp / ".env")])
            finally:
                os.chdir(old_cwd)
            self.assertEqual(code, 0, out.getvalue())
            self.assertEqual(seen, [("gmail", ["amie@acme.com", "lee@beta.io"])])
            self.assertIn("[REPLIED] Amie <amie@acme.com> (Acme)", out.getvalue())
            _, rows, _ = core.load_recruiters_csv(tmp / "recruiters.csv")
            self.assertEqual([r["status"] for r in rows], ["replied", "sent"])


class ProviderSupportTests(unittest.TestCase):
    def test_imap_defaults_and_overrides(self):
        self.assertEqual(rc.imap_settings("gmail", {}), ("imap.gmail.com", 993, "ssl"))
        self.assertEqual(rc.imap_settings("proton_bridge", {}), ("127.0.0.1", 1143, "starttls"))
        self.assertEqual(rc.imap_settings("proton_bridge", {"IMAP_PORT": "1144"}), ("127.0.0.1", 1144, "starttls"))
        with self.assertRaises(rc.ReplyCheckError):
            rc.imap_settings("gmail", {"IMAP_SECURITY": "plain"})

    def test_proton_smtp_tokens_are_unsupported(self):
        self.assertIn("Bridge", rc.unsupported_reason("proton_smtp"))
        self.assertEqual(rc.unsupported_reason("gmail"), "")

    def test_automatic_reply_detection(self):
        self.assertTrue(rc.is_automatic_reply({}, "Out of Office: back Monday"))
        self.assertTrue(rc.is_automatic_reply({"Precedence": "auto_reply"}, "Re: hi"))
        self.assertFalse(rc.is_automatic_reply({"Auto-Submitted": "no"}, "Re: Internship question"))


class TlsContextTests(unittest.TestCase):
    def test_falls_back_to_system_certificates_when_python_has_none(self):
        import ssl

        bundles = [b for b in mail_providers._SYSTEM_CA_BUNDLES if os.path.isfile(b)]
        if not bundles:
            self.skipTest("no system certificate bundle on this OS (Windows uses its own store)")
        empty_paths = ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", "/nonexistent.pem", "SSL_CERT_DIR", "/nonexistent")
        with mock.patch.object(ssl, "create_default_context", lambda cafile=None: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)), \
                mock.patch.object(ssl, "get_default_verify_paths", return_value=empty_paths):
            ctx = mail_providers.create_tls_context()
        self.assertGreater(len(ctx.get_ca_certs()), 0)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)


class OutlookScopeTests(unittest.TestCase):
    def test_old_sign_ins_refresh_with_send_scopes_only(self):
        old = {"scope": "openid profile email https://graph.microsoft.com/Mail.Send https://graph.microsoft.com/User.Read"}
        new = {"scope": old["scope"] + " https://graph.microsoft.com/Mail.ReadBasic"}
        self.assertFalse(mail_providers.outlook_token_can_read_mail(old))
        self.assertTrue(mail_providers.outlook_token_can_read_mail(new))
        self.assertIsNone(mail_providers.outlook_token_can_read_mail({}))
        self.assertNotIn(mail_providers.OUTLOOK_READ_SCOPE, mail_providers._refresh_scopes(old))
        self.assertIn(mail_providers.OUTLOOK_READ_SCOPE, mail_providers._refresh_scopes(new))
        self.assertIn(mail_providers.OUTLOOK_READ_SCOPE, mail_providers.OUTLOOK_SCOPES)


if __name__ == "__main__":
    unittest.main()
