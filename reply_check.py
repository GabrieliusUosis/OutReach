"""Notice replies from contacts you've emailed, read-only.

Gmail and Proton Mail Bridge are checked over IMAP with the same app/Bridge
password used for sending; Outlook through Microsoft Graph with the
Mail.ReadBasic permission. Only the From, Date and Subject of messages from
people you've emailed are read (plus the headers that mark automatic replies).
Message bodies are never downloaded, the mailbox is opened read-only, and
nothing is stored except which contacts replied.
"""

from __future__ import annotations

import datetime as dt
import imaplib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.parser import BytesHeaderParser
from email.policy import default as default_policy
from email.utils import parseaddr, parsedate_to_datetime
from typing import Callable, Iterable, Mapping

from mail_providers import GRAPH_BASE_URL, EmailAuthError, create_tls_context, is_loopback_host

ProgressFn = Callable[[int, int], None]

IMAP_TIMEOUT_SECONDS = 30
# (host, port, security) per provider; IMAP_HOST / IMAP_PORT / IMAP_SECURITY in .env override them.
IMAP_DEFAULTS = {
    "gmail": ("imap.gmail.com", 993, "ssl"),
    "proton_bridge": ("127.0.0.1", 1143, "starttls"),
}
UNSUPPORTED_REASONS = {
    "proton_smtp": (
        "Proton SMTP tokens can only send mail, not read it. To check for replies, "
        "use Proton Mail Bridge instead (Settings → Provider)."
    ),
}
OUTLOOK_NEEDS_SIGNIN = (
    "Outlook needs one more permission to check for replies. Click 'Sign in with Microsoft' "
    "in Settings again and accept 'Read your basic mail' (OutReach only sees who wrote and "
    "when, never the message itself)."
)

# Headers read for each message: enough to match the sender and spot automatic replies.
_HEADER_FIELDS = "FROM DATE SUBJECT AUTO-SUBMITTED X-AUTOREPLY X-AUTORESPOND PRECEDENCE"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_AUTO_SUBJECT_RE = re.compile(
    r"^\s*(automatic reply|auto[- ]?reply|autoreply|auto:|out of (the )?office|ooo\b|"
    r"abwesenheitsnotiz|r[ée]ponse automatique|respuesta autom[aá]tica|risposta automatica|"
    r"undeliverable|delivery status notification|mail delivery failed)",
    re.IGNORECASE,
)
_LIST_RE = re.compile(rb'^\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$')
_INTERNALDATE_RE = re.compile(rb'INTERNALDATE "([^"]+)"')


class ReplyCheckError(Exception):
    """Reply checking isn't possible (unsupported provider, missing permission, server error)."""


@dataclass(frozen=True)
class Candidate:
    """Someone we've emailed: replies from this address after sent_at count."""

    email: str  # lower-case
    sent_at: dt.datetime  # naive local time of the first email sent to them


@dataclass(frozen=True)
class Reply:
    email: str  # lower-case sender address
    received_at: dt.datetime  # naive local time
    subject: str
    automatic: bool  # out-of-office, auto-acknowledgement, bounce...


def unsupported_reason(provider_key: str) -> str:
    """Why reply checking can't work for this provider ("" when it can)."""
    return UNSUPPORTED_REASONS.get(provider_key, "")


def is_automatic_reply(headers: Mapping[str, str], subject: str) -> bool:
    """True for out-of-office replies, auto-acknowledgements and bounces."""
    auto_submitted = str(headers.get("Auto-Submitted", "") or "").strip().lower()
    if auto_submitted and auto_submitted != "no":
        return True
    if headers.get("X-Autoreply") or headers.get("X-Autorespond"):
        return True
    if str(headers.get("Precedence", "") or "").strip().lower() in ("auto_reply", "bulk", "junk"):
        return True
    return bool(_AUTO_SUBJECT_RE.match(subject or ""))


def _to_local_naive(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone().replace(tzinfo=None)


def _earliest_by_email(candidates: Iterable[Candidate]) -> dict[str, Candidate]:
    by_email: dict[str, Candidate] = {}
    for cand in candidates:
        email = cand.email.strip().lower()
        if not email:
            continue
        current = by_email.get(email)
        if current is None or cand.sent_at < current.sent_at:
            by_email[email] = Candidate(email, cand.sent_at)
    return by_email


# =============================================================================
# IMAP (Gmail, Proton Mail Bridge)
# =============================================================================
def imap_settings(provider_key: str, env: Mapping[str, str] | None = None) -> tuple[str, int, str]:
    """Return (host, port, security) for the provider, honouring IMAP_* overrides."""
    env = os.environ if env is None else env
    host, port, security = IMAP_DEFAULTS.get(provider_key, ("", 993, "ssl"))
    host = (env.get("IMAP_HOST", "") or "").strip() or host
    raw_port = (env.get("IMAP_PORT", "") or "").strip()
    if raw_port:
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise ReplyCheckError(f"IMAP_PORT must be a number (got {raw_port!r}).") from exc
    security = (env.get("IMAP_SECURITY", "") or "").strip().lower() or security
    if security not in ("ssl", "starttls"):
        raise ReplyCheckError(f"IMAP_SECURITY must be 'ssl' or 'starttls' (got {security!r}).")
    if not host:
        raise ReplyCheckError("Set IMAP_HOST in .env to check for replies with this provider.")
    return host, port, security


def open_imap(
    host: str,
    port: int,
    security: str,
    username: str,
    password: str,
    *,
    provider: str = "",
    allow_loopback_self_signed: bool = False,
    timeout: int = IMAP_TIMEOUT_SECONDS,
) -> imaplib.IMAP4:
    """Connect and log in over TLS. Self-signed certificates are only accepted on this computer (Bridge)."""

    def connect(verify: bool) -> imaplib.IMAP4:
        ctx = create_tls_context()
        if not verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        if security == "ssl":
            return imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=timeout)
        conn = imaplib.IMAP4(host, port, timeout=timeout)
        try:
            conn.starttls(ssl_context=ctx)
        except Exception:
            conn.shutdown()
            raise
        return conn

    try:
        try:
            conn = connect(verify=True)
        except ssl.SSLCertVerificationError:
            if allow_loopback_self_signed and is_loopback_host(host):
                conn = connect(verify=False)
            else:
                raise
    except ConnectionRefusedError as exc:
        if provider == "proton_bridge":
            raise ReplyCheckError(
                f"Could not connect to Proton Mail Bridge at {host}:{port}. Make sure Bridge is open "
                "and check its IMAP port (set IMAP_PORT in .env if you changed it)."
            ) from exc
        raise ReplyCheckError(f"Could not connect to {host}:{port} to check for replies.") from exc

    try:
        conn.login(username, password)
    except imaplib.IMAP4.error as exc:
        try:
            conn.logout()
        except Exception:
            pass
        detail = str(exc).strip() or "login refused"
        raise EmailAuthError(f"The mail server refused the login for checking replies ({detail}).", provider=provider) from exc
    return conn


def _imap_date(day: dt.date) -> str:
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


def _or_chain(terms: list[str]) -> str:
    """IMAP OR is binary: OR a OR b c."""
    if len(terms) == 1:
        return terms[0]
    return f"OR {terms[0]} {_or_chain(terms[1:])}"


def pick_search_mailbox(conn: imaplib.IMAP4) -> str:
    """Prefer the mailbox holding all mail (so archived replies count), else the inbox."""
    try:
        typ, data = conn.list()
    except imaplib.IMAP4.error:
        return "INBOX"
    if typ != "OK":
        return "INBOX"
    by_name: list[tuple[bytes, bytes]] = []
    for line in data or []:
        if not isinstance(line, bytes):
            continue
        match = _LIST_RE.match(line)
        if match:
            by_name.append((match.group("flags"), match.group("name")))
    for flags, name in by_name:
        if b"\\All" in flags.split():
            return name.decode("utf-8", "replace")
    for _flags, name in by_name:
        if name.strip(b'"').lower() in (b"all mail", b"[gmail]/all mail", b"[google mail]/all mail"):
            return name.decode("utf-8", "replace")
    return "INBOX"


def _parse_received(meta: bytes, headers) -> dt.datetime | None:
    match = _INTERNALDATE_RE.search(meta)
    if match:
        try:
            return _to_local_naive(dt.datetime.strptime(match.group(1).decode(), "%d-%b-%Y %H:%M:%S %z"))
        except ValueError:
            pass
    try:
        return _to_local_naive(parsedate_to_datetime(str(headers.get("Date", ""))))
    except (TypeError, ValueError):
        return None


def find_replies_imap(
    conn: imaplib.IMAP4,
    candidates: Iterable[Candidate],
    *,
    progress: ProgressFn | None = None,
    chunk_size: int = 20,
) -> list[Reply]:
    by_email = _earliest_by_email(candidates)
    emails = sorted(by_email)
    if not emails:
        return []

    mailbox = pick_search_mailbox(conn)
    typ, _ = conn.select(mailbox, readonly=True)
    if typ != "OK" and mailbox != "INBOX":
        typ, _ = conn.select("INBOX", readonly=True)
    if typ != "OK":
        raise ReplyCheckError("Could not open your inbox to check for replies.")

    parser = BytesHeaderParser(policy=default_policy)
    replies: list[Reply] = []
    for start in range(0, len(emails), chunk_size):
        chunk = emails[start:start + chunk_size]
        since = min(by_email[e].sent_at for e in chunk).date()
        # Addresses were validated before sending: no quotes, spaces or backslashes.
        from_terms = ['FROM "%s"' % e for e in chunk]
        criteria = f"(SINCE {_imap_date(since)} {_or_chain(from_terms)})"
        typ, data = conn.uid("SEARCH", criteria)
        if typ != "OK":
            raise ReplyCheckError(f"The mail server could not search for replies ({typ}).")
        uids = (data[0] or b"").split() if data else []
        for fetch_start in range(0, len(uids), 100):
            uid_set = b",".join(uids[fetch_start:fetch_start + 100]).decode()
            typ, fetched = conn.uid("FETCH", uid_set, f"(INTERNALDATE BODY.PEEK[HEADER.FIELDS ({_HEADER_FIELDS})])")
            if typ != "OK":
                raise ReplyCheckError(f"The mail server could not read message headers ({typ}).")
            for item in fetched or []:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                meta, raw_headers = item[0], item[1]
                headers = parser.parsebytes(raw_headers)
                sender = parseaddr(str(headers.get("From", "")))[1].strip().lower()
                cand = by_email.get(sender)
                if cand is None:
                    continue  # FROM search is a substring match; keep exact addresses only
                received = _parse_received(meta, headers)
                if received is None or received < cand.sent_at:
                    continue
                subject = str(headers.get("Subject", "") or "")
                replies.append(Reply(sender, received, subject, is_automatic_reply(headers, subject)))
        if progress is not None:
            progress(min(start + chunk_size, len(emails)), len(emails))
    return replies


# =============================================================================
# MICROSOFT GRAPH (Outlook / Hotmail / Microsoft 365)
# =============================================================================
HttpFn = Callable[[str, dict, str], tuple[int, dict, Mapping[str, str]]]


def _graph_post(url: str, body: dict, token: str) -> tuple[int, dict, Mapping[str, str]]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=IMAP_TIMEOUT_SECONDS, context=create_tls_context()) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}"), resp.headers
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except (ValueError, OSError):
            payload = {}
        return exc.code, payload, exc.headers


def _odata_quote(value: str) -> str:
    return value.replace("'", "''")


def _graph_error_text(body: dict) -> str:
    err = (body or {}).get("error") or {}
    return str(err.get("message") or err.get("code") or "unknown error")


def find_replies_graph(
    get_token: Callable[[bool], str],
    candidates: Iterable[Candidate],
    *,
    progress: ProgressFn | None = None,
    http: HttpFn = _graph_post,
    sleep: Callable[[float], None] = time.sleep,
    batch_size: int = 20,
) -> list[Reply]:
    """Look up messages from each address with Graph JSON batching (20 lookups per request)."""
    by_email = _earliest_by_email(candidates)
    emails = sorted(by_email)
    replies: list[Reply] = []
    token = get_token(False) if emails else ""
    for start in range(0, len(emails), batch_size):
        chunk = emails[start:start + batch_size]
        pending = {
            str(i): (
                email,
                "/me/messages?" + urllib.parse.urlencode(
                    {
                        "$filter": f"from/emailAddress/address eq '{_odata_quote(email)}'",
                        "$select": "from,receivedDateTime,subject",
                        "$top": "50",
                    },
                    quote_via=urllib.parse.quote,
                ),
            )
            for i, email in enumerate(chunk)
        }
        refreshed = False
        for _attempt in range(4):
            if not pending:
                break
            body = {"requests": [{"id": rid, "method": "GET", "url": url} for rid, (_e, url) in pending.items()]}
            status, payload, _headers = http(f"{GRAPH_BASE_URL}/$batch", body, token)
            if status == 401 and not refreshed:
                token, refreshed = get_token(True), True
                continue
            if status in (401, 403):
                raise ReplyCheckError(OUTLOOK_NEEDS_SIGNIN)
            if status >= 400:
                raise ReplyCheckError(f"Outlook could not check for replies (HTTP {status}): {_graph_error_text(payload)}")

            wait = 0.0
            for resp in payload.get("responses", []):
                rid = str(resp.get("id", ""))
                if rid not in pending:
                    continue
                r_status = int(resp.get("status", 0) or 0)
                r_body = resp.get("body") or {}
                if r_status == 429:
                    retry_after = (resp.get("headers") or {}).get("Retry-After", "5")
                    try:
                        wait = max(wait, min(30.0, float(retry_after)))
                    except ValueError:
                        wait = max(wait, 5.0)
                    continue
                if r_status in (401, 403):
                    raise ReplyCheckError(OUTLOOK_NEEDS_SIGNIN)
                if r_status >= 400:
                    raise ReplyCheckError(f"Outlook could not check for replies (HTTP {r_status}): {_graph_error_text(r_body)}")
                email, _url = pending.pop(rid)
                cand = by_email[email]
                for msg in r_body.get("value", []):
                    sender = str(((msg.get("from") or {}).get("emailAddress") or {}).get("address", "")).strip().lower()
                    if sender != email:
                        continue
                    raw_received = str(msg.get("receivedDateTime", "") or "")
                    try:
                        received = _to_local_naive(dt.datetime.fromisoformat(raw_received.replace("Z", "+00:00")))
                    except ValueError:
                        continue
                    if received < cand.sent_at:
                        continue
                    subject = str(msg.get("subject", "") or "")
                    replies.append(Reply(email, received, subject, is_automatic_reply({}, subject)))
            if pending and wait:
                sleep(wait)
        if pending:
            raise ReplyCheckError("Outlook kept asking OutReach to slow down. Try checking for replies again in a minute.")
        if progress is not None:
            progress(min(start + batch_size, len(emails)), len(emails))
    return replies


# =============================================================================
# ENTRY POINT
# =============================================================================
def check_for_replies(config, candidates: list[Candidate], *, progress: ProgressFn | None = None) -> list[Reply]:
    """Check the configured account for replies from candidates.

    `config` is a send_emails.Config (not imported here to avoid a circular import).
    """
    key = config.provider_key
    reason = unsupported_reason(key)
    if reason:
        raise ReplyCheckError(reason)
    if not candidates:
        return []

    spec = config.provider_spec
    if spec.transport == "outlook_graph":
        from mail_providers import OutlookGraphSender

        sender = OutlookGraphSender(
            client_id=config.effective_outlook_client_id,
            token_path=config.effective_outlook_token_path,
            tenant=config.effective_outlook_tenant,
            email_address=config.effective_email_address,
        )
        if sender.can_read_mail() is False:
            raise ReplyCheckError(OUTLOOK_NEEDS_SIGNIN)
        return find_replies_graph(sender.access_token, candidates, progress=progress)

    host, port, security = imap_settings(key)
    conn = open_imap(
        host,
        port,
        security,
        (config.smtp_username or config.gmail_address).strip(),
        config.gmail_app_password,
        provider=key,
        allow_loopback_self_signed=spec.allow_loopback_self_signed,
    )
    try:
        return find_replies_imap(conn, candidates, progress=progress)
    except imaplib.IMAP4.error as exc:
        raise ReplyCheckError(f"The mail server reported an error while checking for replies: {exc}") from exc
    finally:
        try:
            conn.logout()
        except Exception:
            pass
