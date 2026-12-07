"""Check that each recipient's email domain can receive mail, before a batch goes out.

Mail servers deliver to a domain's MX records, or to its address (A/AAAA) records if it has no
MX, so this asks DNS for the same thing to catch addresses that would bounce, like
`@starlingbnak.com`. The query is written by hand, so OutReach still needs only the standard
library.

Only the domain is looked up (e.g. "starlingbank.com"), never the whole address, and it goes to
your computer's own DNS server (public resolvers only if that can't be found). If DNS can't be
reached (offline, a captive Wi-Fi page) the answer is "unknown" and nothing is skipped.
"""

from __future__ import annotations

import re
import secrets
import socket
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from email_guess import PERSONAL_DOMAINS, PLACEHOLDER_DOMAINS

OK = "ok"
NO_DOMAIN = "no_domain"  # the domain doesn't exist (NXDOMAIN)
NO_MAIL = "no_mail"  # it exists but has no mail servers, or says it accepts no mail (null MX)
UNKNOWN = "unknown"  # DNS couldn't be reached or gave no clear answer

TYPE_A, TYPE_MX, TYPE_AAAA = 1, 15, 28
RCODE_OK, RCODE_SERVFAIL, RCODE_NXDOMAIN, RCODE_REFUSED = 0, 2, 3, 5

DNS_PORT = 53
QUERY_TIMEOUT = 2.0  # seconds per DNS server
MAX_SERVERS = 3
FALLBACK_RESOLVERS = ("1.1.1.1", "8.8.8.8")
CACHE_SECONDS = 3600
RESOLV_CONF = Path("/etc/resolv.conf")

_cache: dict[str, tuple[str, float]] = {}
_cache_lock = threading.Lock()


class DnsError(Exception):
    """No DNS server gave a usable answer."""


class DnsUnreachable(DnsError):
    """No DNS server answered at all (offline, timeouts): later lookups would fail the same way."""


@dataclass(frozen=True)
class DnsAnswer:
    rcode: int
    types: tuple[int, ...]  # record types in the answer section
    null_mx: bool = False  # every MX record is the "accepts no mail" record (RFC 7505)
    truncated: bool = False


# --- DNS wire format -----------------------------------------------------------------------


def build_query(domain: str, qtype: int, qid: int) -> bytes:
    """A standard recursive query for one name."""
    labels = domain.rstrip(".").lower().encode("idna").split(b".")
    if not labels or any(not 0 < len(label) < 64 for label in labels):
        raise ValueError(f"Not a valid domain: {domain!r}")
    qname = b"".join(bytes([len(label)]) + label for label in labels) + b"\x00"
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)  # RD set, one question
    return header + qname + struct.pack(">HH", qtype, 1)


def _skip_name(msg: bytes, pos: int) -> int:
    while True:
        if pos >= len(msg):
            raise ValueError("Name runs past the end of the message")
        length = msg[pos]
        if length & 0xC0 == 0xC0:  # compression pointer: always ends the name
            return pos + 2
        pos += 1 + length
        if length == 0:
            return pos


def _is_root_name(msg: bytes, pos: int) -> bool:
    """True if the name at pos is "." (possibly via a compression pointer)."""
    for _ in range(8):
        if pos >= len(msg):
            return False
        if msg[pos] & 0xC0 == 0xC0:
            if pos + 1 >= len(msg):
                return False
            pos = struct.unpack(">H", msg[pos : pos + 2])[0] & 0x3FFF
            continue
        return msg[pos] == 0
    return False


def parse_response(msg: bytes, qid: int) -> DnsAnswer:
    """The parts of a DNS response this check needs. ValueError if it isn't a reply to qid."""
    try:
        rid, flags, qdcount, ancount = struct.unpack(">HHHH", msg[:8])
        if rid != qid or not flags & 0x8000:
            raise ValueError("Not a reply to this query")
        pos = 12
        for _ in range(qdcount):
            pos = _skip_name(msg, pos) + 4
        types: list[int] = []
        real_mx = null_mx = 0
        for _ in range(ancount):
            pos = _skip_name(msg, pos)
            rtype, _rclass, _ttl, rdlength = struct.unpack(">HHIH", msg[pos : pos + 10])
            rdata = pos + 10
            pos = rdata + rdlength
            if pos > len(msg):
                raise ValueError("Record runs past the end of the message")
            types.append(rtype)
            if rtype == TYPE_MX:
                if rdlength >= 3 and _is_root_name(msg, rdata + 2):
                    null_mx += 1
                else:
                    real_mx += 1
    except struct.error as exc:
        raise ValueError("Short DNS message") from exc
    return DnsAnswer(flags & 0x000F, tuple(types), null_mx > 0 and real_mx == 0, bool(flags & 0x0200))


def query(domain: str, qtype: int, servers: Sequence[str], *, timeout: float = QUERY_TIMEOUT, port: int = DNS_PORT) -> DnsAnswer:
    """Ask each server in turn until one answers. DnsError if none do."""
    last_error: Exception | None = None
    any_reply = False
    for server in servers:
        qid = secrets.randbits(16)
        packet = build_query(domain, qtype, qid)
        family = socket.AF_INET6 if ":" in server else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.connect((server, port))
                sock.send(packet)
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(f"No answer from {server}")
                    sock.settimeout(remaining)
                    try:
                        answer = parse_response(sock.recv(4096), qid)
                        break
                    except ValueError:
                        continue  # a stray or garbled packet: keep waiting for ours
        except OSError as exc:
            last_error = exc
            continue
        if answer.rcode in (RCODE_SERVFAIL, RCODE_REFUSED):
            any_reply = True
            last_error = DnsError(f"{server} could not answer (code {answer.rcode})")
            continue
        return answer
    message = str(last_error) if last_error else "No DNS servers to ask"
    raise DnsError(message) if any_reply else DnsUnreachable(message)


# --- Which DNS server to ask -----------------------------------------------------------------


def _usable(address: str) -> bool:
    if "%" in address:  # IPv6 link-local with a zone index: skip rather than guess the interface
        return False
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.inet_pton(family, address)
            return True
        except OSError:
            continue
    return False


def _resolv_conf_servers(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    servers = []
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            servers.append(parts[1])
    return servers


def _windows_servers() -> list[str]:  # pragma: no cover - only runs on Windows
    try:
        import winreg
    except ImportError:
        return []
    base = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters"

    def value(key, name: str) -> str:
        try:
            return str(winreg.QueryValueEx(key, name)[0] or "")
        except OSError:
            return ""

    def split(raw: str) -> list[str]:
        return [s for s in re.split(r"[\s,]+", raw) if s]

    servers: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as params:
            servers += split(value(params, "NameServer"))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\Interfaces") as interfaces:
            for i in range(winreg.QueryInfoKey(interfaces)[0]):
                with winreg.OpenKey(interfaces, winreg.EnumKey(interfaces, i)) as iface:
                    # Only adapters with an address: disconnected ones keep stale DNS servers.
                    ips = split(value(iface, "DhcpIPAddress")) + split(value(iface, "IPAddress"))
                    if not any(ip != "0.0.0.0" for ip in ips):
                        continue
                    servers += split(value(iface, "NameServer")) or split(value(iface, "DhcpNameServer"))
    except OSError:
        pass
    return servers


def system_resolvers(resolv_conf: Path | None = None) -> list[str]:
    """This computer's DNS servers, or public resolvers if they can't be found."""
    raw = _windows_servers() if sys.platform == "win32" else _resolv_conf_servers(resolv_conf or RESOLV_CONF)
    servers = list(dict.fromkeys(s for s in raw if _usable(s)))[:MAX_SERVERS]
    return servers or list(FALLBACK_RESOLVERS)


# --- The check ---------------------------------------------------------------------------------


def domain_of(email: str) -> str:
    return (email or "").strip().rsplit("@", 1)[-1].strip().rstrip(".").lower() if "@" in (email or "") else ""


def _needs_lookup(domain: str) -> bool:
    return bool(domain) and domain not in PERSONAL_DOMAINS and not domain.endswith(PLACEHOLDER_DOMAINS)


def check_domain(domain: str, servers: Sequence[str], *, timeout: float = QUERY_TIMEOUT, port: int = DNS_PORT) -> str:
    """OK, NO_DOMAIN, NO_MAIL or UNKNOWN for one domain."""
    try:
        return _check(domain, servers, timeout=timeout, port=port)
    except DnsError:
        return UNKNOWN


def _check(domain: str, servers: Sequence[str], *, timeout: float, port: int) -> str:
    """Like check_domain, but DnsUnreachable is raised so a batch can stop early."""
    try:
        mx = query(domain, TYPE_MX, servers, timeout=timeout, port=port)
        if mx.rcode == RCODE_NXDOMAIN:
            return NO_DOMAIN
        if mx.rcode != RCODE_OK:
            return UNKNOWN
        if mx.truncated:
            return OK  # too many records to fit: it certainly has some
        if TYPE_MX in mx.types:
            return NO_MAIL if mx.null_mx else OK
        # No MX records: mail servers fall back to the domain's own address.
        for qtype in (TYPE_A, TYPE_AAAA):
            ans = query(domain, qtype, servers, timeout=timeout, port=port)
            if ans.rcode == RCODE_NXDOMAIN:
                return NO_DOMAIN
            if ans.rcode != RCODE_OK:
                return UNKNOWN
            if qtype in ans.types or ans.truncated:
                return OK
        return NO_MAIL
    except DnsUnreachable:
        raise
    except (DnsError, ValueError, UnicodeError):
        return UNKNOWN


def check_domains(
    domains: Iterable[str],
    *,
    servers: Sequence[str] | None = None,
    timeout: float = QUERY_TIMEOUT,
    port: int = DNS_PORT,
    workers: int = 8,
) -> dict[str, str]:
    """Status per domain. Webmail and example.* domains are OK without a lookup; answers are cached for an hour."""
    results: dict[str, str] = {}
    todo: list[str] = []
    now = time.monotonic()
    with _cache_lock:
        for domain in dict.fromkeys(d.strip().rstrip(".").lower() for d in domains if d and d.strip()):
            if not _needs_lookup(domain):
                results[domain] = OK
            elif domain in _cache and now - _cache[domain][1] < CACHE_SECONDS:
                results[domain] = _cache[domain][0]
            else:
                todo.append(domain)
    if not todo:
        return results

    servers = list(servers) if servers else system_resolvers()
    gave_up = threading.Event()  # once DNS is unreachable, don't wait on every other domain too

    def run(domain: str) -> str:
        if gave_up.is_set():
            return UNKNOWN
        try:
            return _check(domain, servers, timeout=timeout, port=port)
        except DnsUnreachable:
            gave_up.set()
            return UNKNOWN

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(todo)))) as pool:
        statuses = list(pool.map(run, todo))
    stamp = time.monotonic()
    with _cache_lock:
        for domain, status in zip(todo, statuses):
            results[domain] = status
            if status != UNKNOWN:
                _cache[domain] = (status, stamp)
    return results


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def problem_text(domain: str, status: str) -> str | None:
    if status == NO_DOMAIN:
        return f"the domain {domain} doesn't exist"
    if status == NO_MAIL:
        return f"{domain} can't receive email"
    return None


def find_undeliverable(emails: Iterable[str], **kwargs) -> list[tuple[str, str]]:
    """(email, reason) for each address whose domain can't receive mail, in the order given."""
    emails = [e for e in emails if e]
    statuses = check_domains((domain_of(e) for e in emails), **kwargs)
    problems = []
    for email in emails:
        domain = domain_of(email)
        reason = problem_text(domain, statuses.get(domain, UNKNOWN))
        if reason:
            problems.append((email, reason))
    return problems
