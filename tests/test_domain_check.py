"""Checking that recipients' email domains can receive mail (DNS lookups are faked, nothing goes online)."""

import contextlib
import io
import os
import shutil
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import domain_check as dc
import send_emails as core

ROOT = Path(__file__).resolve().parent.parent


def _name(domain: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in domain.split(".") if p) + b"\x00"


def make_response(query: bytes, rcode: int = 0, answers=(), *, truncated: bool = False, qid: int | None = None) -> bytes:
    """A reply to `query` with (type, rdata) answers, each owner name a pointer to the question."""
    rid = struct.unpack(">H", query[:2])[0] if qid is None else qid
    flags = 0x8180 | rcode | (0x0200 if truncated else 0)
    out = struct.pack(">HHHHHH", rid, flags, 1, len(answers), 0, 0) + query[12:]
    for rtype, rdata in answers:
        out += b"\xc0\x0c" + struct.pack(">HHIH", rtype, 1, 300, len(rdata)) + rdata
    return out


def mx(pref: int, host: str) -> tuple[int, bytes]:
    return dc.TYPE_MX, struct.pack(">H", pref) + _name(host)


NULL_MX = (dc.TYPE_MX, b"\x00\x00\x00")
A_RECORD = (dc.TYPE_A, bytes([93, 184, 216, 34]))


class WireFormatTests(unittest.TestCase):
    def test_build_query(self):
        q = dc.build_query("Monzo.com.", dc.TYPE_MX, 0x1234)
        self.assertEqual(q[:12], bytes.fromhex("123401000001000000000000"))
        self.assertEqual(q[12:], b"\x05monzo\x03com\x00\x00\x0f\x00\x01")

    def test_build_query_rejects_bad_names(self):
        for bad in ("", "a..com", "x" * 64 + ".com"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                dc.build_query(bad, dc.TYPE_MX, 1)

    def test_international_domain(self):
        q = dc.build_query("bücher.de", dc.TYPE_MX, 1)
        self.assertIn(b"xn--bcher-kva", q)

    def test_parse_mx_answer(self):
        q = dc.build_query("monzo.com", dc.TYPE_MX, 7)
        ans = dc.parse_response(make_response(q, answers=[mx(10, "aspmx.l.google.com"), mx(20, "alt1.aspmx.l.google.com")]), 7)
        self.assertEqual(ans, dc.DnsAnswer(0, (dc.TYPE_MX, dc.TYPE_MX), False, False))

    def test_parse_null_mx(self):
        q = dc.build_query("gooogle.com", dc.TYPE_MX, 7)
        self.assertTrue(dc.parse_response(make_response(q, answers=[NULL_MX]), 7).null_mx)
        # A real MX next to the null one means mail is still accepted.
        mixed = dc.parse_response(make_response(q, answers=[NULL_MX, mx(10, "mx.gooogle.com")]), 7)
        self.assertFalse(mixed.null_mx)

    def test_parse_nxdomain_and_truncated(self):
        q = dc.build_query("nope.invalid", dc.TYPE_MX, 9)
        self.assertEqual(dc.parse_response(make_response(q, rcode=3), 9).rcode, 3)
        self.assertTrue(dc.parse_response(make_response(q, truncated=True), 9).truncated)

    def test_parse_rejects_other_replies_and_garbage(self):
        q = dc.build_query("monzo.com", dc.TYPE_MX, 9)
        with self.assertRaises(ValueError):
            dc.parse_response(make_response(q, qid=10), 9)  # someone else's id
        with self.assertRaises(ValueError):
            dc.parse_response(q, 9)  # a query, not a response
        with self.assertRaises(ValueError):
            dc.parse_response(make_response(q, answers=[A_RECORD])[:-3], 9)  # cut short
        with self.assertRaises(ValueError):
            dc.parse_response(b"\x00\x09", 9)


class FakeDnsServer:
    """A loopback UDP server answering from a {(name, qtype): (rcode, answers)} table; anything else is NXDOMAIN."""

    def __init__(self, table, *, silent=False):
        self.table = table
        self.silent = silent
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.queries = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(4096)
            except OSError:
                return
            pos, labels = 12, []
            while data[pos]:
                labels.append(data[pos + 1 : pos + 1 + data[pos]].decode())
                pos += 1 + data[pos]
            qtype = struct.unpack(">H", data[pos + 1 : pos + 3])[0]
            name = ".".join(labels)
            self.queries.append((name, qtype))
            if self.silent:
                continue
            rcode, answers = self.table.get((name, qtype), (3, []))
            self.sock.sendto(b"junk", addr)  # a stray packet first: the client must ignore it
            self.sock.sendto(make_response(data, rcode, answers), addr)

    def close(self):
        self.sock.close()


class LookupTests(unittest.TestCase):
    def setUp(self):
        dc.clear_cache()
        self.addCleanup(dc.clear_cache)
        self.server = FakeDnsServer(
            {
                ("monzo.com", dc.TYPE_MX): (0, [mx(1, "aspmx.l.google.com")]),
                ("gooogle.com", dc.TYPE_MX): (0, [NULL_MX]),
                ("apex-only.io", dc.TYPE_MX): (0, []),
                ("apex-only.io", dc.TYPE_A): (0, [A_RECORD]),
                ("parked.io", dc.TYPE_MX): (0, []),
                ("parked.io", dc.TYPE_A): (0, []),
                ("parked.io", dc.TYPE_AAAA): (0, []),
                ("broken.io", dc.TYPE_MX): (2, []),
            }
        )
        self.addCleanup(self.server.close)

    def check(self, domain, **kw):
        return dc.check_domain(domain, ["127.0.0.1"], timeout=1.0, port=self.server.port, **kw)

    def test_statuses(self):
        self.assertEqual(self.check("monzo.com"), dc.OK)
        self.assertEqual(self.check("starlingbnak.com"), dc.NO_DOMAIN)
        self.assertEqual(self.check("gooogle.com"), dc.NO_MAIL)
        self.assertEqual(self.check("apex-only.io"), dc.OK)  # no MX, but mail goes to its address
        self.assertEqual(self.check("parked.io"), dc.NO_MAIL)
        self.assertEqual(self.check("broken.io"), dc.UNKNOWN)  # server failure is never treated as a bad domain

    def test_find_undeliverable_in_order(self):
        problems = dc.find_undeliverable(
            ["sam@monzo.com", "x@starlingbnak.com", "me@gmail.com", "a@example.com", "y@gooogle.com", ""],
            servers=["127.0.0.1"],
            timeout=1.0,
            port=self.server.port,
        )
        self.assertEqual(
            problems,
            [
                ("x@starlingbnak.com", "the domain starlingbnak.com doesn't exist"),
                ("y@gooogle.com", "gooogle.com can't receive email"),
            ],
        )
        looked_up = {name for name, _ in self.server.queries}
        self.assertNotIn("gmail.com", looked_up)  # webmail and example.* are never looked up
        self.assertNotIn("example.com", looked_up)

    def test_one_failing_domain_does_not_stop_the_rest(self):
        result = dc.check_domains(
            ["broken.io", "starlingbnak.com", "monzo.com"], servers=["127.0.0.1"], timeout=1.0, port=self.server.port, workers=1
        )
        self.assertEqual(result, {"broken.io": dc.UNKNOWN, "starlingbnak.com": dc.NO_DOMAIN, "monzo.com": dc.OK})

    def test_answers_are_cached_but_unknown_is_not(self):
        kw = dict(servers=["127.0.0.1"], timeout=1.0, port=self.server.port)
        dc.check_domains(["Monzo.com", "monzo.com", "broken.io"], **kw)
        first = len(self.server.queries)
        self.assertEqual(self.server.queries.count(("monzo.com", dc.TYPE_MX)), 1)
        self.assertEqual(dc.check_domains(["monzo.com", "broken.io"], **kw), {"monzo.com": dc.OK, "broken.io": dc.UNKNOWN})
        self.assertEqual(len(self.server.queries), first + 1)  # only broken.io asked again


class OfflineTests(unittest.TestCase):
    def setUp(self):
        dc.clear_cache()
        self.addCleanup(dc.clear_cache)

    def test_silent_server_gives_unknown_and_gives_up_early(self):
        server = FakeDnsServer({}, silent=True)
        self.addCleanup(server.close)
        result = dc.check_domains([f"co{i}.com" for i in range(6)], servers=["127.0.0.1"], timeout=0.3, port=server.port, workers=1)
        self.assertEqual(set(result.values()), {dc.UNKNOWN})
        self.assertEqual(len(server.queries), 1)  # the rest were not waited on
        self.assertEqual(dc.find_undeliverable(["a@co0.com"], servers=["127.0.0.1"], timeout=0.3, port=server.port), [])

    def test_unreachable_server(self):
        with mock.patch.object(dc.socket, "socket", side_effect=OSError("Network is unreachable")):
            self.assertEqual(dc.check_domain("monzo.com", ["127.0.0.1"]), dc.UNKNOWN)


class ResolverTests(unittest.TestCase):
    def test_resolv_conf(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "resolv.conf"
            conf.write_text(
                "# generated\nsearch home\nnameserver 192.168.1.1\nnameserver fe80::1%en0\n"
                "nameserver 2001:4860:4860::8888 # v6\nnameserver not-an-ip\nnameserver 192.168.1.1\n"
                "nameserver 10.0.0.1\nnameserver 10.0.0.2\n"
            )
            with mock.patch.object(dc.sys, "platform", "linux"):
                self.assertEqual(dc.system_resolvers(conf), ["192.168.1.1", "2001:4860:4860::8888", "10.0.0.1"])
                self.assertEqual(dc.system_resolvers(Path(tmp) / "missing"), list(dc.FALLBACK_RESOLVERS))

    def test_this_computer(self):
        servers = dc.system_resolvers()
        self.assertTrue(servers)
        self.assertTrue(all(isinstance(s, str) for s in servers))

    def test_domain_of(self):
        self.assertEqual(dc.domain_of("  Sam@Monzo.COM. "), "monzo.com")
        self.assertEqual(dc.domain_of("no-at-sign"), "")


class CommandLineTests(unittest.TestCase):
    def run_cli(self, tmp: Path, *args: str, check: str = "true") -> tuple[int, str, list[str]]:
        sent: list[str] = []

        class FakeSender:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def send(self, msg):
                sent.append(msg["To"])

        (tmp / ".env").write_text(
            "EMAIL_PROVIDER=gmail\nGMAIL_ADDRESS=me@gmail.com\nGMAIL_APP_PASSWORD=abcdabcdabcdabcd\n"
            f"SENDER_NAME=Me\nCHECK_EMAIL_DOMAINS={check}\nWARN_OUTSIDE_WORK_HOURS=false\n"
        )
        lookup = lambda emails: [(e, "the domain starlingbnak.com doesn't exist") for e in emails if "starlingbnak" in e]  # noqa: E731
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(core, "create_sender", lambda cfg: FakeSender()), \
                mock.patch.object(core.domain_check, "find_undeliverable", side_effect=lookup) as spy, contextlib.redirect_stdout(out):
            code = core.main([
                *args, "--csv", str(tmp / "recruiters.csv"), "--template", str(tmp / "email_template.txt"),
                "--log", str(tmp / "sent_log.csv"), "--env", str(tmp / ".env"), "--no-attachment",
                "--min-delay", "0", "--max-delay", "0",
            ])
        self.lookups = spy.call_count
        return code, out.getvalue(), sent

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        shutil.copy(ROOT / "email_template.txt", self.tmp)
        (self.tmp / "recruiters.csv").write_text(
            "name,email,company,status,sent_at\n"
            "Sam Okafor,sam@monzo.com,Monzo,,\n"
            "Aisha Khan,aisha@starlingbnak.com,Starling Bank,,\n",
            encoding="utf-8",
        )

    def test_send_skips_addresses_that_would_bounce(self):
        code, out, sent = self.run_cli(self.tmp, "--send", "--yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(sent, ["sam@monzo.com"])
        self.assertIn("[SKIP] aisha@starlingbnak.com: the domain starlingbnak.com doesn't exist", out)
        self.assertIn("READY TO SEND 1 EMAIL(S)", out)
        _, rows, _ = core.load_recruiters_csv(self.tmp / "recruiters.csv")
        self.assertEqual([r["status"] for r in rows], ["sent", ""])  # the skipped row is left as it was

    def test_dry_run_warns(self):
        code, out, sent = self.run_cli(self.tmp, "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(sent, [])
        self.assertIn("This email would bounce: the domain starlingbnak.com doesn't exist", out)

    def test_check_can_be_turned_off(self):
        code, out, sent = self.run_cli(self.tmp, "--send", "--yes", check="false")
        self.assertEqual(code, 0, out)
        self.assertEqual(sent, ["sam@monzo.com", "aisha@starlingbnak.com"])
        self.assertEqual(self.lookups, 0)


if __name__ == "__main__":
    unittest.main()
