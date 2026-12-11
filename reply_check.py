"""Notice replies from contacts you've emailed, read-only.

Gmail and Proton Mail Bridge are checked over IMAP with the same app/Bridge
password used for sending; Outlook through Microsoft Graph with the
Mail.ReadBasic permission. Only the From, Date and Subject of messages from
people you've emailed are read (plus the headers that mark automatic replies).
Their message bodies are never downloaded, the mailbox is opened read-only, and
nothing is stored except which contacts replied or bounced.

Bounce notices ("address not found") come from the mail system, not the contact.
Over IMAP the start of each notice from a mailer-daemon/postmaster (up to 32 KB) is
read to see which address failed. Outlook's Mail.ReadBasic can't read bodies, so its
"Undeliverable:" notices are matched to the email in Sent Items they came back from.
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
# Bounce notices: who sends them, how much of each is read, and what they look like inside.
_BOUNCE_SENDERS = ("mailer-daemon", "postmaster")
_BOUNCE_TEXT_BYTES = 32 * 1024
# Delay warnings and delivery receipts look like bounces. Anchored at the start, because the
# rest of a notice's subject is often the original subject ("Undeliverable: Sorry for the delay").
_NOT_A_FAILURE_RE = re.compile(
    r"^\s*(delivery status notification \((delay|success|relayed)\)|delayed mail|delivery delayed|"
    r"warning:|delivered:|relayed:|read:)",
    re.IGNORECASE,
)
_DSN_RECIPIENT_RE = re.compile(
    r"^(?:final|original)-recipient\s*:\s*rfc822\s*;\s*<?\s*([^\s<>;]+@[^\s<>;]+?)\s*>?\s*$", re.IGNORECASE | re.MULTILINE
)
_DSN_ACTION_RE = re.compile(r"^action\s*:\s*([a-z]+)", re.IGNORECASE | re.MULTILINE)
_ADDRESS_RE = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w-]+(?:\.[\w-]+)+")
_NEW_FETCH_RE = re.compile(rb"^\d+ \(")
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
    # A bounce notice saying email to this address couldn't be delivered (automatic is True too).
    # email is "" when the notice could be about more than one contact.
    bounced: bool = False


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


def is_failure_notice(subject: str) -> bool:
    """False for delay warnings and delivery receipts, which look like bounces but aren't."""
    return not _NOT_A_FAILURE_RE.match(subject or "")


def failed_recipients(headers: Mapping[str, str], text: str) -> set[str] | None:
    """Addresses a bounce notice says couldn't be delivered (lower-case).

    Uses Gmail's X-Failed-Recipients header, else the standard delivery-status report
    (Final-Recipient with Action: failed). None when the notice has neither.
    """
    x_failed = str(headers.get("X-Failed-Recipients", "") or "")
    if x_failed.strip():
        return {a.lower() for a in _ADDRESS_RE.findall(x_failed)}
    found = False
    failed: set[str] = set()
    for block in re.split(r"\r?\n[ \t]*\r?\n", text or ""):
        recipients = [m.group(1).lower() for m in _DSN_RECIPIENT_RE.finditer(block)]
        if not recipients:
            continue
        found = True
        action = _DSN_ACTION_RE.search(block)
        if action is None or action.group(1).lower() == "failed":
            failed.update(recipients)
    return failed if found else None


def _match_bounce(failed: set[str] | None, text: str, by_email: Mapping[str, "Candidate"]) -> set[str]:
    """Which contacts a bounce notice is about: its failed addresses, else contacts it mentions."""
    if failed is not None:
        return {e for e in failed if e in by_email}
    unfolded = re.sub(r"=\r?\n", "", text or "")  # quoted-printable soft line breaks
    return {a.lower() for a in _ADDRESS_RE.findall(unfolded)} & set(by_email)


def _bounce_replies(matched: set[str], received: dt.datetime, subject: str, by_email: Mapping[str, "Candidate"]) -> list["Reply"]:
    """One bounced Reply per contact emailed before the notice; one with email "" if it's ambiguous."""
    matched = {e for e in matched if by_email[e].sent_at <= received}
    if len(matched) == 1:
        return [Reply(matched.pop(), received, subject, True, bounced=True)]
    if matched:
        return [Reply("", received, subject, True, bounced=True)]
    return []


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


def _group_fetch(fetched) -> list[dict[str, bytes]]:
    """Split a FETCH response into messages: {"meta", "header", "text"} each.

    imaplib returns one tuple per literal, so a message with two body items arrives as two
    tuples, the second's prefix starting with a space rather than the sequence number.
    """
    messages: list[dict[str, bytes]] = []
    current: dict[str, bytes] | None = None
    for item in fetched or []:
        if isinstance(item, tuple) and len(item) >= 2:
            prefix, payload = item[0], item[1] or b""
            if _NEW_FETCH_RE.match(prefix):
                current = {"meta": b"", "header": b"", "text": b""}
                messages.append(current)
            if current is None:
                continue
            current["meta"] += prefix
            upper = prefix.upper()
            if b"HEADER.FIELDS" in upper:
                current["header"] = payload
            elif b"[TEXT]" in upper:
                current["text"] = payload
        elif isinstance(item, bytes) and current is not None:
            current["meta"] += item
    return messages


def find_bounces_imap(conn: imaplib.IMAP4, candidates: Iterable[Candidate]) -> list[Reply]:
    """Bounce notices for contacts, from the mailbox find_replies_imap already selected."""
    by_email = _earliest_by_email(candidates)
    if not by_email:
        return []
    since = min(c.sent_at for c in by_email.values()).date()
    from_terms = ['FROM "%s"' % s for s in _BOUNCE_SENDERS]
    typ, data = conn.uid("SEARCH", f"(SINCE {_imap_date(since)} {_or_chain(from_terms)})")
    if typ != "OK":
        raise ReplyCheckError(f"The mail server could not search for bounce notices ({typ}).")
    uids = (data[0] or b"").split() if data else []
    parser = BytesHeaderParser(policy=default_policy)
    bounces: list[Reply] = []
    for start in range(0, len(uids), 25):
        uid_set = b",".join(uids[start:start + 25]).decode()
        typ, fetched = conn.uid(
            "FETCH",
            uid_set,
            f"(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM DATE SUBJECT X-FAILED-RECIPIENTS)] BODY.PEEK[TEXT]<0.{_BOUNCE_TEXT_BYTES}>)",
        )
        if typ != "OK":
            raise ReplyCheckError(f"The mail server could not read bounce notices ({typ}).")
        for msg in _group_fetch(fetched):
            headers = parser.parsebytes(msg["header"])
            subject = str(headers.get("Subject", "") or "")
            if not is_failure_notice(subject):
                continue
            received = _parse_received(msg["meta"], headers)
            if received is None:
                continue
            text = msg["text"].decode("utf-8", "replace")
            matched = _match_bounce(failed_recipients(headers, text), text, by_email)
            bounces.extend(_bounce_replies(matched, received, subject, by_email))
    return bounces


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


class _GraphBatch:
    """Runs GET lookups through Graph JSON batching: 20 per request, retrying throttled ones and
    refreshing the sign-in once. Returns {id: (status, body)} for every lookup."""

    def __init__(self, get_token: Callable[[bool], str], http: HttpFn, sleep: Callable[[float], None]):
        self.get_token, self.http, self.sleep = get_token, http, sleep
        self.token: str | None = None
        self.refreshed = False

    def run(self, urls: Mapping[str, str]) -> dict[str, tuple[int, dict]]:
        if self.token is None:
            self.token = self.get_token(False)
        pending = dict(urls)
        results: dict[str, tuple[int, dict]] = {}
        for _attempt in range(4):
            if not pending:
                break
            body = {"requests": [{"id": rid, "method": "GET", "url": url} for rid, url in pending.items()]}
            status, payload, _headers = self.http(f"{GRAPH_BASE_URL}/$batch", body, self.token)
            if status == 401 and not self.refreshed:
                self.token, self.refreshed = self.get_token(True), True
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
                if r_status == 429:
                    retry_after = (resp.get("headers") or {}).get("Retry-After", "5")
                    try:
                        wait = max(wait, min(30.0, float(retry_after)))
                    except ValueError:
                        wait = max(wait, 5.0)
                    continue
                if r_status in (401, 403):
                    raise ReplyCheckError(OUTLOOK_NEEDS_SIGNIN)
                del pending[rid]
                results[rid] = (r_status, resp.get("body") or {})
            if pending and wait:
                self.sleep(wait)
        if pending:
            raise ReplyCheckError("Outlook kept asking OutReach to slow down. Try checking for replies again in a minute.")
        return results


def _graph_query(path: str, params: Mapping[str, str]) -> str:
    return path + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)


def _graph_time(raw: object) -> dt.datetime | None:
    try:
        return _to_local_naive(dt.datetime.fromisoformat(str(raw or "").replace("Z", "+00:00")))
    except ValueError:
        return None


def find_replies_graph(
    get_token: Callable[[bool], str],
    candidates: Iterable[Candidate],
    *,
    progress: ProgressFn | None = None,
    http: HttpFn = _graph_post,
    sleep: Callable[[float], None] = time.sleep,
    batch_size: int = 20,
    batch: _GraphBatch | None = None,
) -> list[Reply]:
    """Look up messages from each address with Graph JSON batching (20 lookups per request)."""
    by_email = _earliest_by_email(candidates)
    emails = sorted(by_email)
    replies: list[Reply] = []
    batch = batch or _GraphBatch(get_token, http, sleep)
    for start in range(0, len(emails), batch_size):
        chunk = emails[start:start + batch_size]
        urls = {
            str(i): _graph_query(
                "/me/messages",
                {
                    "$filter": f"from/emailAddress/address eq '{_odata_quote(email)}'",
                    "$select": "from,receivedDateTime,subject",
                    "$top": "50",
                },
            )
            for i, email in enumerate(chunk)
        }
        for rid, (r_status, r_body) in sorted(batch.run(urls).items(), key=lambda item: int(item[0])):
            if r_status >= 400:
                raise ReplyCheckError(f"Outlook could not check for replies (HTTP {r_status}): {_graph_error_text(r_body)}")
            email = chunk[int(rid)]
            cand = by_email[email]
            for msg in r_body.get("value", []):
                sender = str(((msg.get("from") or {}).get("emailAddress") or {}).get("address", "")).strip().lower()
                if sender != email:
                    continue
                received = _graph_time(msg.get("receivedDateTime"))
                if received is None or received < cand.sent_at:
                    continue
                subject = str(msg.get("subject", "") or "")
                replies.append(Reply(email, received, subject, is_automatic_reply({}, subject)))
        if progress is not None:
            progress(min(start + batch_size, len(emails)), len(emails))
    return replies


# Outlook's bounce notices: "Undeliverable: <the subject you sent>".
_GRAPH_NDR_PREFIX = "Undeliverable:"
_GRAPH_MAX_NDR_PAGES = 5
# How long after an email its bounce notice can arrive, when matching by subject alone.
_NDR_MATCH_WINDOW = dt.timedelta(days=3)


def _sent_recipients(body: dict, received: dt.datetime) -> list[tuple[dt.datetime, str]]:
    """(sent time, recipient) for each sent email in a lookup, sent before the bounce notice."""
    out: list[tuple[dt.datetime, str]] = []
    for msg in body.get("value", []) or []:
        sent = _graph_time(msg.get("sentDateTime"))
        if sent is None or sent > received:
            continue
        for rcpt in msg.get("toRecipients") or []:
            address = str((rcpt.get("emailAddress") or {}).get("address", "")).strip().lower()
            if address:
                out.append((sent, address))
    return out


def find_bounces_graph(
    get_token: Callable[[bool], str],
    candidates: Iterable[Candidate],
    *,
    http: HttpFn = _graph_post,
    sleep: Callable[[float], None] = time.sleep,
    batch: _GraphBatch | None = None,
) -> list[Reply]:
    """Outlook bounce notices, matched to the sent email they came back from.

    Mail.ReadBasic can't read the notice itself, so its conversation (and failing that, its
    subject) is looked up in Sent Items to see who that email went to.
    """
    by_email = _earliest_by_email(candidates)
    if not by_email:
        return []
    batch = batch or _GraphBatch(get_token, http, sleep)
    since = min(c.sent_at for c in by_email.values()).astimezone(dt.timezone.utc)

    notices: list[tuple[dt.datetime, str, str]] = []  # (received, subject, conversationId)
    url = _graph_query(
        "/me/messages",
        {
            "$filter": f"receivedDateTime ge {since:%Y-%m-%dT%H:%M:%SZ} and startswith(subject,'{_GRAPH_NDR_PREFIX[:-1]}')",
            "$select": "subject,receivedDateTime,conversationId",
            "$top": "50",
        },
    )
    for _page in range(_GRAPH_MAX_NDR_PAGES):
        r_status, body = batch.run({"0": url})["0"]
        if r_status >= 400:
            raise ReplyCheckError(f"Outlook could not look for bounce notices (HTTP {r_status}): {_graph_error_text(body)}")
        for msg in body.get("value", []) or []:
            subject = str(msg.get("subject", "") or "")
            received = _graph_time(msg.get("receivedDateTime"))
            if received is not None and subject.lower().startswith(_GRAPH_NDR_PREFIX.lower()):
                notices.append((received, subject, str(msg.get("conversationId", "") or "")))
        next_link = str(body.get("@odata.nextLink", "") or "")
        if not next_link.startswith(GRAPH_BASE_URL):
            break
        url = next_link[len(GRAPH_BASE_URL):]

    bounces: list[Reply] = []
    sent_items = "/me/mailFolders/sentitems/messages"
    select = "toRecipients,sentDateTime"
    for start in range(0, len(notices), 10):
        chunk = notices[start:start + 10]
        urls: dict[str, str] = {}
        for i, (_received, subject, conversation) in enumerate(chunk):
            if conversation:
                urls[f"c{i}"] = _graph_query(
                    sent_items, {"$filter": f"conversationId eq '{_odata_quote(conversation)}'", "$select": select, "$top": "25"}
                )
            original = subject[len(_GRAPH_NDR_PREFIX):].strip()
            if original:
                urls[f"s{i}"] = _graph_query(
                    sent_items, {"$filter": f"subject eq '{_odata_quote(original)}'", "$select": select, "$top": "25"}
                )
        results = batch.run(urls) if urls else {}
        for i, (received, subject, _conversation) in enumerate(chunk):
            matched: set[str] = set()
            in_thread = results.get(f"c{i}")
            if in_thread and in_thread[0] < 400:
                matched = {a for _sent, a in _sent_recipients(in_thread[1], received) if a in by_email}
            if len(matched) != 1:
                by_subject = results.get(f"s{i}")
                if by_subject and by_subject[0] < 400:
                    recent = [(t, a) for t, a in _sent_recipients(by_subject[1], received) if received - t <= _NDR_MATCH_WINDOW]
                    matched = {a for _t, a in recent if a in by_email} or matched
            bounces.extend(_bounce_replies(matched, received, subject, by_email))
    return bounces


# =============================================================================
# ENTRY POINT
# =============================================================================
def _bounces_or_none(find: Callable[[], list[Reply]]) -> list[Reply]:
    """Bounce checking is a bonus on top of the reply check: if the server can't do it, the
    replies already found still count."""
    try:
        return find()
    except (ReplyCheckError, imaplib.IMAP4.error, OSError, ValueError):
        return []


def check_for_replies(config, candidates: list[Candidate], *, progress: ProgressFn | None = None) -> list[Reply]:
    """Check the configured account for replies from candidates, and for bounce notices about them
    (returned as Reply(bounced=True)).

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
        batch = _GraphBatch(sender.access_token, _graph_post, time.sleep)
        replies = find_replies_graph(sender.access_token, candidates, progress=progress, batch=batch)
        return replies + _bounces_or_none(lambda: find_bounces_graph(sender.access_token, candidates, batch=batch))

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
        replies = find_replies_imap(conn, candidates, progress=progress)
        return replies + _bounces_or_none(lambda: find_bounces_imap(conn, candidates))
    except imaplib.IMAP4.error as exc:
        raise ReplyCheckError(f"The mail server reported an error while checking for replies: {exc}") from exc
    finally:
        try:
            conn.logout()
        except Exception:
            pass
