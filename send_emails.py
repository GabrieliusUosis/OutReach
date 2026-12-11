"""Automated personalized recruiter outreach script via Gmail, Outlook, or Proton Mail.

Features:
- Uses only the Python standard library (no pip install required).
- Supports Gmail (SMTP SSL), Outlook / Hotmail / Microsoft 365 (OAuth 2.0 PKCE + Graph),
  Proton Mail Bridge (local STARTTLS), and Proton Mail SMTP Submission (custom domain token).
- Loads credentials and defaults from a local .env file.
- Reads recipients from a CSV file (handles Excel UTF-8 BOM & flexible headers).
- Personalizes Subject and Body with {greeting}, {first_name}, {name}, {company},
  {title}, {role}, {sender_name}, and {signature}, plus any other CSV column by its
  header (a column 'event' fills {event}).
- Attaches a PDF resume (configurable path, or skipped with --no-attachment).
- Auto-selects time-of-day greeting (Good morning / afternoon / evening).
- Safe modes: --dry-run (default), --test (email yourself), --send (live).
- Tracks sent emails in both sent_log.csv (append-only) and recruiters.csv
  (status & sent_at columns) so re-runs automatically skip contacted recruiters.
- Enforces randomized delays between sends and a daily send cap across runs.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import os
import random
import re
import smtplib
import ssl
import sys
import tempfile
import time
import string
from collections import Counter
from dataclasses import dataclass, field as dc_field
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from pathlib import Path
from typing import Iterable, Mapping

import domain_check  # noqa: E402
import keychain  # noqa: E402
from mail_providers import (  # noqa: E402
    AUTH_ERRORS,
    DEFAULT_OUTLOOK_CLIENT_ID,
    DEFAULT_OUTLOOK_TENANT,
    DEFAULT_OUTLOOK_TOKEN_FILE,
    DEFAULT_PROVIDER,
    OUTLOOK_MAX_ATTACHMENT_BYTES,
    OUTLOOK_SETUP_GUIDE_TEXT,
    PROVIDERS,
    PROVIDER_ENV_KEYS,
    PROVIDER_KEYS,
    PROVIDER_MAP,
    EmailAuthError,
    OutlookGraphSender,
    ProviderSpec,
    SMTPSender,
    delete_outlook_token,
    detect_provider_from_email,
    extract_provider_credentials,
    format_auth_error,
    get_outlook_token_status,
    get_provider_env_keys,
    get_provider_spec,
    is_placeholder_secret,
    is_placeholder_sender_email,
    is_valid_client_id,
    is_valid_tenant,
    normalize_password,
    normalize_provider,
    run_outlook_oauth_login,
)
from reply_check import (  # noqa: E402
    OUTLOOK_NEEDS_SIGNIN,
    Candidate as ReplyCandidate,
    Reply,
    ReplyCheckError,
    check_for_replies,
    unsupported_reason as reply_check_unsupported_reason,
)
from version import __version__  # noqa: E402

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
SMTP_TIMEOUT_SECONDS = 30
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # 20 MB (Gmail hard cap is 25 MB)

DEFAULT_CSV = "recruiters.csv"
DEFAULT_TEMPLATE = "email_template.txt"
DEFAULT_FOUNDER_TEMPLATE = "templates/founder_eng.txt"
DEFAULT_LOG = "sent_log.csv"
DEFAULT_ENV = ".env"
DEFAULT_ROLE_FALLBACK = "jobs or internships"
DEFAULT_DAILY_LIMIT = 30
# Most emails to one company in a day: recruiters at the same firm compare notes, and a
# burst from one sender looks like spam. 0 = no limit.
DEFAULT_COMPANY_DAILY_LIMIT = 2
_COMPANY_SUFFIXES = frozenset({"ltd", "limited", "inc", "incorporated", "plc", "llc", "llp", "corp", "corporation", "gmbh", "co"})
DEFAULT_MIN_DELAY = 25.0
DEFAULT_MAX_DELAY = 60.0
DEFAULT_FOLLOWUP_DAYS = 7

# Application stages that mean "never email this contact again".
# "replied" is the original one; the rest track how the application went, and "bounced"
# means the address doesn't exist (changing the contact's email clears it).
BOUNCED = "bounced"
STAGE_STATUSES = ("replied", "interview", "offer", "rejected", "no response", BOUNCED)

EMAIL_REGEX = re.compile(r"^[^\s@<>(),;:\\\"\[\]]+@[^\s@<>(),;:\\\"\[\]]+\.[^\s@<>(),;:\\\"\[\]]+$")
PLACEHOLDER_DOMAINS = ("@example.com", "@example.org", "@example.net")
LOG_FIELDS = ["timestamp", "date", "email", "name", "company", "role", "status", "error", "template"]
SUPPORTED_PLACEHOLDERS = (
    "greeting",
    "first_name",
    "name",
    "company",
    "title",
    "role",
    "sender_name",
    "signature",
)
# CSV columns that never become {placeholders}: the recipient's own address, the app's
# tracking columns, and notes, which are usually private.
NON_PLACEHOLDER_COLUMNS = frozenset({"email", "status", "sent_at", "notes"})
_PLACEHOLDER_KEY_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
VARIATION_REGEX = re.compile(r"\[\[([^\[\]]*)\]\]")
URL_REGEX = re.compile(r"(https?://[^\s<>]+)")
NAME_PREFIXES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "professor"}
SPAM_WORDS_REGEX = re.compile(
    r"\b(free|urgent|guaranteed|act now|click here|limited time|100%|winner|congratulations|buy now)\b",
    re.IGNORECASE,
)
REPEATED_WORD_REGEX = re.compile(r"\b([a-zA-Z]{2,})\s+\1\b", re.IGNORECASE)
ALL_CAPS_ALLOWLIST = {
    "AI", "ML", "API", "AWS", "B2B", "B2C", "CEO", "CFO", "CIO", "COO", "CS", "CTO",
    "CV", "EM", "EMEA", "EU", "FAQ", "FX", "GCP", "GMT", "BST", "GTM", "HR", "HTML",
    "ID", "IT", "LLM", "PDF", "PHD", "PM", "QA", "RD", "SAAS", "SDK", "SQL", "SWE",
    "TA", "UK", "URL", "US", "USA", "VP", "ARIA", "HASH", "ICE", "QIC", "RISQ",
    "TORTUS", "DCC", "TEG", "BCB", "TEST", "OK", "HI", "PS",
}
US_SPELLING_HINTS = {
    "resume": "CV",
    "résumé": "CV",
    "favor": "favour",
    "color": "colour",
    "organize": "organise",
    "organized": "organised",
    "recognize": "recognise",
    "analyze": "analyse",
    "program": "programme",
    "inquire": "enquire",
    "inquiring": "enquiring",
}
COMMON_EMAIL_DOMAIN_TYPOS = {
    "gmial.com": "gmail.com",
    "gamil.com": "gmail.com",
    "gmal.com": "gmail.com",
    "gmai.com": "gmail.com",
    "gnail.com": "gmail.com",
    "gmaill.com": "gmail.com",
    "gmail.co": "gmail.com",
    "gmail.con": "gmail.com",
    "gmail.cm": "gmail.com",
    "gmail.om": "gmail.com",
    "gmail.cmo": "gmail.com",
    "gmail.ocm": "gmail.com",
    "gmail.comm": "gmail.com",
    "googlemial.com": "googlemail.com",
    "hotmial.com": "hotmail.com",
    "hotmal.com": "hotmail.com",
    "hotmai.com": "hotmail.com",
    "hotamil.com": "hotmail.com",
    "hotmail.con": "hotmail.com",
    "hotmail.co": "hotmail.com",
    "outlok.com": "outlook.com",
    "outllok.com": "outlook.com",
    "outloook.com": "outlook.com",
    "outlook.con": "outlook.com",
    "outlook.cm": "outlook.com",
    "live.con": "live.com",
    "yaho.com": "yahoo.com",
    "yahooo.com": "yahoo.com",
    "yahho.com": "yahoo.com",
    "yhoo.com": "yahoo.com",
    "yahoo.con": "yahoo.com",
    "icloud.con": "icloud.com",
    "icoud.com": "icloud.com",
    "protonmial.com": "protonmail.com",
    "protonmal.com": "protonmail.com",
    "proton.con": "proton.me",
    "protonmail.con": "protonmail.com",
    "protonmail.co": "protonmail.com",
}
COMMON_TLD_TYPOS: tuple[tuple[str, str], ...] = (
    (".co.ukk", ".co.uk"),
    (".co.ku", ".co.uk"),
    (".co.u", ".co.uk"),
    (".comm", ".com"),
    (".con", ".com"),
    (".cmo", ".com"),
    (".ocm", ".com"),
    (".ogr", ".org"),
    (".nte", ".net"),
    (".ioo", ".io"),
)
_SINGLE_BRACKET_PLACEHOLDER_RE = re.compile(r"(?<!\[)\[([^\[\]\r\n]{1,40})\](?!\])")
_ANGLE_PLACEHOLDER_RE = re.compile(r"<([a-zA-Z][a-zA-Z0-9 _/-]{1,30})>")
_DRAFT_MARKER_RE = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b")
_CURLY_LEFTOVER_RE = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_ ]{0,30}\}")
_ATTACHMENT_MENTION_RE = re.compile(
    r"\b(?:"
    r"attach(?:ed|ing|ment|ments)?|"
    r"enclos(?:ed|ing)|"
    r"see\s+(?:the\s+)?(?:attached|my\s+(?:cv|r[eé]sum[eé]))|"
    r"find\s+(?:my\s+)?(?:cv|r[eé]sum[eé])\s+(?:attached|below|here)|"
    r"i(?:'ve|\s+have)\s+included\s+my\s+(?:cv|r[eé]sum[eé])"
    r")\b",
    re.IGNORECASE,
)
DEFAULT_TEMPLATE_PDF_MAP = "template_pdfs.json"
_CEO_SUPPORT_REGEX = re.compile(
    r"\b(?:office\s+of|assistant\s+to|chief\s+of\s+staff\s+to)\s+(?:the\s+)?ceo\b",
    re.IGNORECASE,
)
_FOUNDER_ENG_REGEX = re.compile(
    r"\b(?:"
    r"co-?founder|"
    r"founder|"
    r"cto|"
    r"ceo|"
    r"chief\s+technology\s+officer|"
    r"managing\s+director|"
    r"(?:vp|vice\s+president|head|director)\s+of\s+(?:software\s+)?engineering|"
    r"engineering\s+manager"
    r")\b",
    re.IGNORECASE,
)


def is_founder_or_eng_title(title: str) -> bool:
    """Return True if a contact's job title is a Founder, CTO/CEO, or Eng leader.

    Uses strict word boundaries (so 'Director' never matches 'cto') and ignores
    support roles like 'Head of Office of CEO'.
    """
    raw = (title or "").strip()
    if not raw:
        return False
    cleaned = _CEO_SUPPORT_REGEX.sub(" ", raw)
    return bool(_FOUNDER_ENG_REGEX.search(cleaned))


@dataclass
class RecruiterRow:
    row_index: int  # 0-based index into loaded CSV rows
    csv_line: int   # 1-based line number in file (including header)
    name: str
    email: str
    company: str
    role: str
    status: str
    sent_at: str
    title: str = ""
    # Values of the CSV's other columns, by placeholder name (see custom_placeholder_columns).
    extra: dict[str, str] = dc_field(default_factory=dict)


@dataclass
class Config:
    gmail_address: str
    gmail_app_password: str
    sender_name: str
    resume_path: Path | None
    daily_limit: int
    min_delay: float
    max_delay: float
    default_role: str
    signature_github: str = ""
    signature_linkedin: str = ""
    signature_portfolio: str = ""
    provider: str = DEFAULT_PROVIDER
    smtp_host: str = ""
    smtp_port: int = 0
    smtp_security: str = ""
    smtp_username: str = ""
    smtp_ca_cert: Path | None = None
    outlook_client_id: str = ""
    outlook_tenant: str = DEFAULT_OUTLOOK_TENANT
    outlook_token_path: Path | None = None
    company_daily_limit: int = DEFAULT_COMPANY_DAILY_LIMIT

    @property
    def provider_key(self) -> str:
        return normalize_provider(self.provider)

    @property
    def provider_spec(self) -> ProviderSpec:
        return get_provider_spec(self.provider)

    @property
    def effective_smtp_host(self) -> str:
        return (self.smtp_host or "").strip() or self.provider_spec.default_host

    @property
    def effective_smtp_port(self) -> int:
        return int(self.smtp_port) if self.smtp_port else self.provider_spec.default_port

    @property
    def effective_smtp_security(self) -> str:
        return (self.smtp_security or "").strip().lower() or self.provider_spec.default_security

    @property
    def effective_outlook_client_id(self) -> str:
        return (self.outlook_client_id or "").strip() or DEFAULT_OUTLOOK_CLIENT_ID

    @property
    def effective_outlook_tenant(self) -> str:
        return (self.outlook_tenant or "").strip() or DEFAULT_OUTLOOK_TENANT

    @property
    def effective_outlook_token_path(self) -> Path:
        return self.outlook_token_path if self.outlook_token_path is not None else Path(DEFAULT_OUTLOOK_TOKEN_FILE)

    @property
    def effective_email_address(self) -> str:
        addr = (self.gmail_address or "").strip()
        if addr:
            return addr
        if self.provider_key == "outlook":
            st = get_outlook_token_status(self.effective_outlook_token_path, self.effective_outlook_client_id)
            if st["email"]:
                return str(st["email"])
        return ""

    @property
    def max_attachment_bytes(self) -> int:
        return self.provider_spec.max_attachment_bytes

    @property
    def signature(self) -> str:
        return format_signature(
            self.sender_name,
            github=self.signature_github,
            linkedin=self.signature_linkedin,
            portfolio=self.signature_portfolio,
        )


def load_env_file(env_path: Path) -> None:
    """Load KEY=VALUE pairs from a .env file without overriding os.environ."""
    if not env_path.is_file():
        return

    text = env_path.read_text(encoding="utf-8-sig")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()

        os.environ.setdefault(key, value)


def parse_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {name}: {raw!r}") from exc


def parse_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid number for {name}: {raw!r}") from exc


def resolve_path(raw: str, base_dir: Path) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return path


# Outside these hours (local time), or at the weekend, a live send gets a warning first.
WORK_DAY_START_HOUR = 7
WORK_DAY_END_HOUR = 21
GOOD_SEND_HOUR = 9


def env_flag(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw not in ("false", "0", "no", "off")


def _clock(when: dt.datetime) -> str:
    """9:00am / 10:42pm, the same on every OS."""
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d}{'am' if when.hour < 12 else 'pm'}"


def next_good_send_time(now: dt.datetime) -> dt.datetime:
    """The next weekday at 9am (today if it's a weekday before 9am)."""
    day = now.date()
    if now.weekday() < 5 and now.hour < GOOD_SEND_HOUR:
        return dt.datetime.combine(day, dt.time(GOOD_SEND_HOUR))
    day += dt.timedelta(days=1)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return dt.datetime.combine(day, dt.time(GOOD_SEND_HOUR))


def describe_send_time(when: dt.datetime, now: dt.datetime) -> str:
    """"9:00am", "tomorrow at 9:00am" or "Monday at 9:00am"."""
    days = (when.date() - now.date()).days
    if days == 0:
        return f"today at {_clock(when)}"
    if days == 1:
        return f"tomorrow at {_clock(when)}"
    return f"{when:%A} at {_clock(when)}"


def send_time_warning(now: dt.datetime | None = None) -> str | None:
    """Explain why now is a poor time for a live send (late night or weekend), or None if it's fine."""
    now = now or dt.datetime.now()
    if now.weekday() >= 5:
        when = f"It's {now:%A}"
        why = "emails sent at the weekend tend to sink under Monday's inbox."
    elif now.hour >= WORK_DAY_END_HOUR or now.hour < WORK_DAY_START_HOUR:
        when = f"It's {_clock(now)}"
        why = "emails sent overnight are often buried under the morning's mail."
    else:
        return None
    best = describe_send_time(next_good_send_time(now), now)
    return f"{when}, and {why} Consider waiting until {best}, when recruiters are more likely to read it."


def get_greeting(now: dt.datetime | None = None, override: str | None = None) -> str:
    """Return time-appropriate greeting based on local time."""
    if override:
        return override.strip()
    current = now or dt.datetime.now()
    hour = current.hour
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    return "Good evening"


def normalize_status(value: str | None) -> str:
    """Lower-case a CSV status and treat "No_Response", "no-response" etc. as "no response"."""
    return " ".join((value or "").replace("_", " ").replace("-", " ").lower().split())


def is_stage_status(value: str | None) -> bool:
    """True for replied/interview/offer/rejected/no response/bounced: contacts that are never emailed again."""
    return normalize_status(value) in STAGE_STATUSES


def is_valid_email(address: str) -> bool:
    if not address or "\r" in address or "\n" in address:
        return False
    return bool(EMAIL_REGEX.match(address.strip()))


def is_followup_template_path(path: Path) -> bool:
    """Return True if a template filename represents a follow-up email (a follow-up or final nudge)."""
    stem = path.stem.lower()
    return "follow" in stem or "nudge" in stem


def check_email_typo(address: str) -> str | None:
    """Return a human-friendly warning if an email has a likely bounce typo, else None."""
    raw = (address or "").strip()
    if not raw:
        return None
    if any(ch.isspace() for ch in raw):
        return f"Contains unexpected spaces: {raw!r}"
    if raw.count("@") != 1:
        return None
    local, domain = raw.split("@", 1)
    domain_l = domain.lower()
    if ".." in local or ".." in domain_l:
        return f"Contains consecutive dots ('..') in '{raw}'"
    if local.startswith(".") or local.endswith("."):
        return f"Starts or ends with a dot before '@' in '{raw}'"
    if domain_l.startswith(".") or domain_l.endswith("."):
        suggested = f"{local}@{domain_l.strip('.')}"
        return f"Leading/trailing dot in domain '{raw}' — did you mean '{suggested}'?"
    if domain_l in COMMON_EMAIL_DOMAIN_TYPOS:
        fixed = f"{local}@{COMMON_EMAIL_DOMAIN_TYPOS[domain_l]}"
        return f"Possible domain typo in '{raw}' — did you mean '{fixed}'?"
    for bad_tld, good_tld in COMMON_TLD_TYPOS:
        if domain_l.endswith(bad_tld) and len(domain_l) > len(bad_tld) + 1:
            fixed_dom = domain_l[: -len(bad_tld)] + good_tld
            return f"Possible TLD typo in '{raw}' — did you mean '{local}@{fixed_dom}'?"
    return None


def find_unfilled_placeholders(subject: str, body: str, *, allow_template_vars: bool = False) -> list[str]:
    """Detect forgotten draft markers like [Company], <role>, TODO, TBD, XXX, or stray {vars}.

    Ignores OutReach's own [[option A|option B]] phrasing variations, leading '[TEST] ',
    URLs, and numeric footnotes like [1].
    """
    clean_subj = re.sub(r"^\s*\[TEST\]\s*", "", subject or "")
    combined = f"{clean_subj}\n{body or ''}"
    # Strip valid [[a|b]] variation blocks and URLs before scanning
    stripped = VARIATION_REGEX.sub(" ", combined)
    stripped = URL_REGEX.sub(" ", stripped)

    hits: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        key = tok.lower()
        if key not in seen:
            seen.add(key)
            hits.append(tok)

    for m in _SINGLE_BRACKET_PLACEHOLDER_RE.finditer(stripped):
        inner = m.group(1).strip()
        if not inner or inner.isdigit() or inner.upper() in {"TEST", "OK", "WARN"}:
            continue
        _add(m.group(0))

    for m in _ANGLE_PLACEHOLDER_RE.finditer(stripped):
        inner = m.group(1).strip()
        if "@" in inner or inner.lower() in {"br", "p", "a", "b", "i", "div", "span"}:
            continue
        _add(m.group(0))

    for m in _DRAFT_MARKER_RE.finditer(stripped):
        _add(m.group(0))

    if not allow_template_vars:
        for m in _CURLY_LEFTOVER_RE.finditer(stripped):
            _add(m.group(0))

    return hits


def mentions_attachment(subject: str, body: str) -> bool:
    """Return True if the email wording tells the reader a CV/file is attached."""
    combined = f"{subject or ''}\n{body or ''}"
    return bool(_ATTACHMENT_MENTION_RE.search(combined))


def is_placeholder_email(address: str) -> bool:
    lowered = address.strip().lower()
    return any(lowered.endswith(domain) for domain in PLACEHOLDER_DOMAINS)


def has_header_newline(value: str) -> bool:
    return "\r" in value or "\n" in value


def extract_first_name(full_name: str) -> str:
    """Return a natural first name from a full name (e.g. 'Amie Box' -> 'Amie')."""
    parts = (full_name or "").strip().split()
    if not parts:
        return ""
    if len(parts) > 1 and parts[0].rstrip(".").lower() in NAME_PREFIXES:
        return parts[1].rstrip(",")
    return parts[0].rstrip(",")


def _normalize_sig_link(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if "://" not in val and "." in val:
        return f"https://{val}"
    return val


def format_signature(
    sender_name: str,
    *,
    github: str = "",
    linkedin: str = "",
    portfolio: str = "",
) -> str:
    """Build a clean multi-line signature from display name and optional URLs."""
    lines = [(sender_name or "").strip() or "Your Name"]
    for label, raw_url in (("GitHub", github), ("LinkedIn", linkedin), ("Portfolio", portfolio)):
        url = _normalize_sig_link(raw_url)
        if url:
            lines.append(f"{label}: {url}")
    return "\n".join(lines)


def analyze_email_quality(
    subject: str,
    body: str,
    *,
    will_attach_pdf: bool | None = None,
    allow_template_vars: bool = False,
) -> dict:
    """Return readability, spam-signal, safety-check, and UK/US wording diagnostics."""
    words = re.findall(r"\b[\w'-]+\b", body)
    word_count = len(words)
    read_seconds = max(5, int(round(word_count / 3.3))) if word_count else 0

    warnings: list[str] = []
    placeholders = find_unfilled_placeholders(subject, body, allow_template_vars=allow_template_vars)
    if placeholders:
        warnings.append(f"Unfilled placeholder: {', '.join(placeholders[:3])}")

    missing_attachment = bool(will_attach_pdf is False and mentions_attachment(subject, body))
    if missing_attachment:
        warnings.append("Mentions attachment, but PDF attach is off")

    if word_count > 160:
        warnings.append("Long email (>160 words — shorter outreach usually gets more replies)")
    elif 0 < word_count < 20:
        warnings.append("Very short (<20 words)")

    combined = f"{subject}\n{body}"
    spam_hits = sorted({m.group(0).lower() for m in SPAM_WORDS_REGEX.finditer(combined)})
    if spam_hits:
        warnings.append(f"Spam-prone phrasing: {', '.join(spam_hits[:3])}")

    # Strip URLs before checking ALL CAPS and repeated words
    no_urls = URL_REGEX.sub("", combined)
    caps_hits = sorted(
        {
            tok
            for tok in re.findall(r"\b[A-Z]{4,}\b", no_urls)
            if tok not in ALL_CAPS_ALLOWLIST
        }
    )
    if caps_hits:
        warnings.append(f"ALL-CAPS: {', '.join(caps_hits[:3])}")

    exclamations = no_urls.count("!")
    if exclamations >= 3:
        warnings.append(f"{exclamations} exclamation marks")

    url_count = len(URL_REGEX.findall(body))
    if url_count >= 4:
        warnings.append(f"{url_count} links (keep <=3 to look natural)")

    rep_hits = sorted({m.group(1).lower() for m in REPEATED_WORD_REGEX.finditer(no_urls)})
    if rep_hits:
        warnings.append(f"Repeated word: '{rep_hits[0]} {rep_hits[0]}'")

    lower_tokens = {tok.lower() for tok in re.findall(r"\b[a-zA-Zé]+\b", no_urls)}
    us_terms = [(us, uk) for us, uk in US_SPELLING_HINTS.items() if us in lower_tokens]
    has_resume = bool(re.search(r"\br[eé]sum[eé]s?\b", no_urls, re.IGNORECASE))
    has_cv = bool(re.search(r"\bCVs?\b", no_urls))

    return {
        "word_count": word_count,
        "read_seconds": read_seconds,
        "warnings": warnings,
        "placeholders": placeholders,
        "missing_attachment": missing_attachment,
        "us_terms": us_terms,
        "has_resume": has_resume,
        "has_cv": has_cv,
    }


def swap_resume_cv(text: str, *, to_cv: bool) -> str:
    """Swap 'resume'/'resumes' <-> 'CV'/'CVs' naturally inside template text."""
    if to_cv:
        text = re.sub(r"\br[eé]sum[eé]s\b", "CVs", text, flags=re.IGNORECASE)
        text = re.sub(r"\br[eé]sum[eé]\b", "CV", text, flags=re.IGNORECASE)
        return text
    text = re.sub(r"\bCVs\b", "resumes", text)
    text = re.sub(r"\bCV\b", "resume", text)
    return text


def _validate_variation_brackets(text: str) -> None:
    """Ensure [[option A | option B]] variation blocks are balanced and non-empty."""
    pos = 0
    while True:
        start = text.find("[[", pos)
        end = text.find("]]", pos)
        if end != -1 and (start == -1 or end < start):
            raise ValueError("Unmatched ']]' in template variation block.")
        if start == -1:
            break
        close = text.find("]]", start + 2)
        if close == -1:
            raise ValueError("Unclosed '[[' in template variation block (close it with ']]').")
        inner = text[start + 2 : close]
        if "[[" in inner:
            raise ValueError("Nested '[[...]]' variation blocks are not supported.")
        options = [opt.strip() for opt in inner.split("|")]
        if not any(options):
            raise ValueError("Empty '[[...]]' variation block in template.")
        pos = close + 2


def expand_variations(text: str, rng: random.Random | None = None) -> str:
    """Expand [[option A | option B]] phrasing variations using rng (or global random)."""
    _validate_variation_brackets(text)
    chooser = rng.choice if rng is not None else random.choice

    def replace(match: re.Match[str]) -> str:
        options = [opt.strip() for opt in match.group(1).split("|")]
        return chooser(options)

    return VARIATION_REGEX.sub(replace, text)


def placeholder_key(header: str) -> str:
    """The {placeholder} name for a CSV column header: 'Event Name' -> 'event_name'."""
    return re.sub(r"[^a-z0-9]+", "_", (header or "").strip().lower()).strip("_")


def custom_placeholder_columns(fieldnames: Iterable[str]) -> dict[str, str]:
    """CSV columns that templates can use as {placeholders}, as {placeholder name: header}.

    Every column counts except the built-in ones (name, company, title, role...), email,
    the tracking columns (status, sent_at) and notes, which are usually private. A header
    that doesn't make a usable name (empty, or starting with a digit) is left out.
    """
    columns: dict[str, str] = {}
    for header in fieldnames:
        key = placeholder_key(header)
        if (
            _PLACEHOLDER_KEY_RE.match(key)
            and key not in SUPPORTED_PLACEHOLDERS
            and key not in NON_PLACEHOLDER_COLUMNS
        ):
            columns.setdefault(key, header)
    return columns


def custom_values(row: Mapping[str, str], columns: Mapping[str, str]) -> dict[str, str]:
    """One CSV row's values for the custom placeholder columns (see custom_placeholder_columns)."""
    return {key: (row.get(header) or "").strip() for key, header in columns.items()}


def template_placeholders(*texts: str) -> set[str]:
    """Names of every {placeholder} the texts use, in every [[a|b]] option."""
    names: set[str] = set()
    for text in texts:
        try:
            parsed = list(string.Formatter().parse(text or ""))
        except ValueError:
            continue  # bad braces: validate_template_syntax explains those
        for _literal, field_name, _spec, _conv in parsed:
            if field_name:
                names.add(re.split(r"[.\[]", field_name, maxsplit=1)[0])
    return names


def missing_custom_values(subject_template: str, body_template: str, extra: Mapping[str, str]) -> list[str]:
    """Custom placeholders the template uses that are blank for this contact, sorted.

    Sending anyway would leave a gap in the email ("I enjoyed your talk at ."), so these
    contacts are skipped until the column is filled in.
    """
    used = template_placeholders(subject_template, body_template)
    return sorted(k for k in used if k in extra and not (extra[k] or "").strip())


def _unknown_placeholder_error(exc: KeyError, where: str, extra_keys: Iterable[str]) -> ValueError:
    allowed = ", ".join(f"{{{k}}}" for k in SUPPORTED_PLACEHOLDERS)
    custom = sorted(extra_keys)
    if custom:
        from_csv = "From your contacts CSV: " + ", ".join(f"{{{k}}}" for k in custom) + "."
    else:
        from_csv = "Or add a column to your contacts CSV to use its name, e.g. a column 'event' for {event}."
    return ValueError(
        f"Unknown placeholder {exc} in {where}. Supported placeholders: {allowed}. {from_csv}"
    )


def validate_template_syntax(
    subject_template: str, body_template: str, extra_placeholders: Iterable[str] = ()
) -> None:
    """Validate [[...]] blocks and {placeholders} across EVERY variation branch.

    extra_placeholders are the custom names (CSV columns) the template may also use.
    """
    extra_keys = list(extra_placeholders)
    sample_values = {k: k for k in extra_keys}
    sample_values |= {
        "greeting": "Good morning",
        "first_name": "Alex",
        "name": "Alex Taylor",
        "company": "Acme Corp",
        "title": "Technical Recruiter",
        "role": DEFAULT_ROLE_FALLBACK,
        "sender_name": "Your Name",
        "signature": "Your Name",
    }

    for label, raw in (("Subject", subject_template), ("Body", body_template)):
        _validate_variation_brackets(raw)

        # Check every branch individually so typos inside unpicked options never slip through
        def check_options(match: re.Match[str]) -> str:
            for opt in match.group(1).split("|"):
                try:
                    opt.strip().format(**sample_values)
                except KeyError as exc:
                    raise _unknown_placeholder_error(exc, f"{label} variation option", extra_keys) from exc
                except ValueError as exc:
                    raise ValueError(
                        f"Invalid curly-brace syntax in {label} variation option: {exc}. "
                        "Escape literal braces as '{{' and '}}'."
                    ) from exc
            return "OPTION"

        skeleton = VARIATION_REGEX.sub(check_options, raw)
        try:
            rendered = skeleton.format(**sample_values)
        except KeyError as exc:
            raise _unknown_placeholder_error(exc, "email template", extra_keys) from exc
        except ValueError as exc:
            raise ValueError(
                f"Invalid curly-brace syntax in email template: {exc}. "
                "Escape literal braces as '{{' and '}}'."
            ) from exc

        if label == "Subject" and has_header_newline(rendered.strip()):
            raise ValueError("Rendered Subject line cannot contain newline characters.")


def load_template(template_path: Path) -> tuple[str, str]:
    """Parse email template file with 'Subject: ...' on the first line."""
    if not template_path.is_file():
        raise FileNotFoundError(f"Template file not found: {template_path}")

    content = template_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    lines = content.split("\n")
    if not lines or not lines[0].lower().startswith("subject:"):
        raise ValueError(
            f"Template {template_path.name} must start with 'Subject: ...' on the first line."
        )

    subject_template = lines[0].split(":", 1)[1].strip()
    if not subject_template:
        raise ValueError(f"Template {template_path.name} has an empty Subject line.")

    body_lines = lines[1:]
    if body_lines and body_lines[0].strip() == "":
        body_lines = body_lines[1:]
    body_template = "\n".join(body_lines).rstrip() + "\n"
    if not body_template.strip():
        raise ValueError(f"Template {template_path.name} has an empty email body.")

    return subject_template, body_template


def render_email(
    subject_template: str,
    body_template: str,
    *,
    greeting: str,
    name: str,
    company: str,
    role: str,
    sender_name: str,
    title: str = "",
    signature: str = "",
    rng: random.Random | None = None,
    extra: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Render subject and body templates (expanding optional [[A | B]] variations).

    extra holds the contact's custom placeholder values (other CSV columns); the
    built-in placeholders win if a name is in both.
    """
    extra = dict(extra or {})
    validate_template_syntax(subject_template, body_template, extra)

    resolved_sender = sender_name or "Your Name"
    values = extra | {
        "greeting": greeting,
        "first_name": extract_first_name(name) or name,
        "name": name,
        "company": company,
        "title": title,
        "role": role,
        "sender_name": resolved_sender,
        "signature": signature.strip() if signature and signature.strip() else resolved_sender,
    }
    subject_expanded = expand_variations(subject_template, rng=rng)
    body_expanded = expand_variations(body_template, rng=rng)

    try:
        subject = subject_expanded.format(**values).strip()
        body = body_expanded.format(**values)
    except KeyError as exc:
        raise _unknown_placeholder_error(exc, "email template", extra) from exc
    except ValueError as exc:
        raise ValueError(
            f"Invalid curly-brace syntax in email template: {exc}. "
            "Escape literal braces as '{{' and '}}'."
        ) from exc

    if has_header_newline(subject):
        raise ValueError("Rendered Subject line cannot contain newline characters.")

    return subject, body


def _linkify_escaped_line(line: str) -> str:
    """HTML-escape a line and convert bare http(s) URLs into plain clickable links."""
    parts: list[str] = []
    last = 0
    for match in URL_REGEX.finditer(line):
        start, end = match.span()
        parts.append(html.escape(line[last:start], quote=False))
        url = match.group(1)
        trailing = ""
        while url and url[-1] in ".,;:!?)>]}":
            trailing = url[-1] + trailing
            url = url[:-1]
        if url:
            safe_href = html.escape(url, quote=True)
            safe_text = html.escape(url, quote=False)
            parts.append(f'<a href="{safe_href}">{safe_text}</a>')
        if trailing:
            parts.append(html.escape(trailing, quote=False))
        last = end
    parts.append(html.escape(line[last:], quote=False))
    return "".join(parts)


def plain_text_to_gmail_html(body: str) -> str:
    """Wrap plain text in minimal Gmail-style HTML so Proton/Outlook use normal sans-serif.

    Omits hardcoded foreground/background colors so email clients can cleanly
    apply light or dark mode natively.
    """
    normalized = body.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    lines = normalized.split("\n")
    div_lines: list[str] = []
    for line in lines:
        if line.strip() == "":
            div_lines.append("<div><br></div>")
        else:
            div_lines.append(f"<div>{_linkify_escaped_line(line)}</div>")
    inner = "".join(div_lines)
    return (
        '<!DOCTYPE html><html><body style="margin:0;padding:0;">'
        '<div dir="ltr" style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;">'
        f"{inner}"
        "</div></body></html>"
    )


def load_recruiters_csv(
    csv_path: Path,
) -> tuple[list[str], list[dict[str, str]], dict[str, str]]:
    """Read recruiters CSV, preserving extra columns and returning header mapping."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"Recruiter CSV file not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV file {csv_path.name} is empty or missing a header row.")

        raw_fields = [f for f in reader.fieldnames if f is not None]
        col_map: dict[str, str] = {}
        for field in raw_fields:
            normalized = field.strip().lower()
            if normalized and normalized not in col_map:
                col_map[normalized] = field

        missing = [req for req in ("name", "email", "company") if req not in col_map]
        if missing:
            raise ValueError(
                f"CSV file {csv_path.name} is missing required column(s): {', '.join(missing)}. "
                "Required headers: name, email, company (optional: role, status, sent_at)."
            )

        for tracking_col in ("status", "sent_at"):
            if tracking_col not in col_map:
                raw_fields.append(tracking_col)
                col_map[tracking_col] = tracking_col

        rows: list[dict[str, str]] = []
        for raw_row in reader:
            cleaned = {field: (raw_row.get(field) or "") for field in raw_fields}
            rows.append(cleaned)

    return raw_fields, rows, col_map


def save_recruiters_csv(
    csv_path: Path,
    fieldnames: list[str],
    rows: list[dict[str, str]],
) -> bool:
    """Atomically write updated CSV back to disk. Returns False if file is locked."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            dir=csv_path.parent,
            prefix=f".{csv_path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            writer = csv.DictWriter(tmp, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp_path, csv_path)
        return True
    except PermissionError:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        return False
    except Exception:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def load_sent_log_details(log_path: Path, today_str: str) -> tuple[set[str], int, dict[str, str]]:
    """Return (sent email set, count sent today, latest sent timestamp per lowercase email)."""
    sent_emails: set[str] = set()
    sent_today = 0
    latest_sent: dict[str, str] = {}

    if not log_path.is_file():
        return sent_emails, sent_today, latest_sent

    with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            status = (row.get("status") or "").strip().lower()
            email = (row.get("email") or "").strip().lower()
            date_val = (row.get("date") or "").strip()
            ts_val = (row.get("timestamp") or "").strip() or date_val
            if status == "sent":
                if email:
                    sent_emails.add(email)
                    if ts_val and ts_val >= latest_sent.get(email, ""):
                        latest_sent[email] = ts_val
                if date_val == today_str:
                    sent_today += 1

    return sent_emails, sent_today, latest_sent


def load_first_sent_map(log_path: Path) -> dict[str, str]:
    """Return the earliest 'sent' timestamp per lowercase email in the sent log."""
    first: dict[str, str] = {}
    if not log_path.is_file():
        return first
    with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row.get("status") or "").strip().lower() != "sent":
                continue
            email = (row.get("email") or "").strip().lower()
            ts_val = (row.get("timestamp") or "").strip() or (row.get("date") or "").strip()
            if email and ts_val and (email not in first or ts_val < first[email]):
                first[email] = ts_val
    return first


def reply_check_candidates(
    raw_rows: list[dict[str, str]],
    col_map: dict[str, str],
    first_sent: dict[str, str],
) -> list[ReplyCandidate]:
    """Contacts worth checking for replies: emailed, and not already replied/at a later stage or skipped."""
    candidates: list[ReplyCandidate] = []
    for row in raw_rows:
        email = (row.get(col_map["email"]) or "").strip()
        status = normalize_status(row.get(col_map["status"]))
        if not is_valid_email(email) or is_stage_status(status) or status == "skip":
            continue
        times = [parse_sent_datetime(first_sent.get(email.lower(), ""))]
        if status == "sent":
            times.append(parse_sent_datetime(row.get(col_map["sent_at"]) or ""))
        known = [t for t in times if t is not None]
        if known:
            candidates.append(ReplyCandidate(email.lower(), min(known)))
    return candidates


def mark_replied(
    raw_rows: list[dict[str, str]],
    col_map: dict[str, str],
    replies: Iterable[Reply],
) -> list[int]:
    """Set status 'replied' on rows that got a real (not automatic) reply. Returns the changed row indexes."""
    replied = {r.email.lower() for r in replies if not r.automatic}
    changed: list[int] = []
    for idx, row in enumerate(raw_rows):
        email = (row.get(col_map["email"]) or "").strip().lower()
        status = normalize_status(row.get(col_map["status"]))
        if email in replied and not is_stage_status(status) and status != "skip":
            row[col_map["status"]] = "replied"
            changed.append(idx)
    return changed


def mark_bounced(
    raw_rows: list[dict[str, str]],
    col_map: dict[str, str],
    replies: Iterable[Reply],
) -> list[int]:
    """Set status 'bounced' on rows whose address bounced and who haven't written back.
    Returns the changed row indexes."""
    bounced = {r.email.lower() for r in replies if r.bounced and r.email}
    answered = {r.email.lower() for r in replies if not r.automatic}
    changed: list[int] = []
    for idx, row in enumerate(raw_rows):
        email = (row.get(col_map["email"]) or "").strip().lower()
        status = normalize_status(row.get(col_map["status"]))
        if email in bounced and email not in answered and not is_stage_status(status) and status != "skip":
            row[col_map["status"]] = BOUNCED
            changed.append(idx)
    return changed


def company_key(company: str) -> str:
    """A company name for comparing: case, punctuation and endings like Ltd or Inc ignored."""
    words = re.sub(r"[^a-z0-9]+", " ", (company or "").casefold().replace("&", " and ")).split()
    while len(words) > 1 and words[-1] in _COMPANY_SUFFIXES:
        words.pop()
    return " ".join(words)


def company_sends_on(log_path: Path, day_str: str) -> Counter[str]:
    """How many emails went to each company (by company_key) on day_str (YYYY-MM-DD)."""
    counts: Counter[str] = Counter()
    if not log_path.is_file():
        return counts
    with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row.get("status") or "").strip().lower() != "sent" or (row.get("date") or "").strip() != day_str:
                continue
            key = company_key(row.get("company") or "")
            if key:
                counts[key] += 1
    return counts


def hold_for_company_cap(
    recs: Iterable[RecruiterRow],
    limit: int,
    already: Mapping[str, int] | None = None,
) -> tuple[list[RecruiterRow], list[RecruiterRow]]:
    """Split contacts into (send now, hold for another day) so no company gets more than
    `limit` emails in a day, counting `already` (today's sends per company_key). Keeps order,
    so the first contacts at each company go first. limit <= 0 holds nobody."""
    recs = list(recs)
    if limit <= 0:
        return recs, []
    counts = Counter(already or {})
    kept: list[RecruiterRow] = []
    held: list[RecruiterRow] = []
    for rec in recs:
        key = company_key(rec.company)
        if key and counts[key] >= limit:
            held.append(rec)
            continue
        counts[key] += 1
        kept.append(rec)
    return kept, held


def describe_held(held: Iterable[RecruiterRow], *, most: int = 4) -> str:
    """'Starling Bank (3), Wise (1)': who was held back by the per-company cap."""
    names: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for rec in held:
        key = company_key(rec.company)
        names.setdefault(key, rec.company.strip())
        counts[key] += 1
    parts = [f"{names[k]} ({n})" for k, n in counts.most_common()]
    if len(parts) > most:
        parts = parts[:most] + [f"{len(parts) - most} more"]
    return ", ".join(parts)


def load_sent_log(log_path: Path, today_str: str) -> tuple[set[str], int]:
    """Return (set of lowercase emailed addresses, count sent today)."""
    sent_emails, sent_today, _ = load_sent_log_details(log_path, today_str)
    return sent_emails, sent_today


def parse_sent_datetime(value: str) -> dt.datetime | None:
    """Parse common sent_at timestamp formats into a naive local datetime."""
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%Y %H:%M"):
        try:
            return dt.datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def days_since_sent(sent_at: str, now: dt.datetime | None = None) -> int | None:
    """Return whole calendar days elapsed since sent_at, or None if unparseable."""
    parsed = parse_sent_datetime(sent_at)
    if parsed is None:
        return None
    ref = now or dt.datetime.now()
    return (ref.date() - parsed.date()).days


def template_label(path: Path | str) -> str:
    """Name a template the way the app shows it: "Default" for email_template.txt, else "Founder Eng" etc."""
    name = Path(path).name
    if name == DEFAULT_TEMPLATE:
        return "Default"
    stem = Path(name).stem
    return " ".join(part.capitalize() for part in re.split(r"[_\-]+", stem) if part) or stem


def _sent_log_fieldnames(log_path: Path) -> list[str]:
    """The header to append with. A log from before a column was added (e.g. 'template') is upgraded
    once, rows kept as they are; if that can't be done, appending carries on with the old header."""
    with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle), [])
    if all(f in header for f in LOG_FIELDS):
        return header
    upgraded = LOG_FIELDS + [f for f in header if f and f not in LOG_FIELDS]
    tmp_path = log_path.with_name(log_path.name + ".tmp")
    try:
        with log_path.open("r", encoding="utf-8-sig", newline="") as src:
            rows = list(csv.DictReader(src))
        with tmp_path.open("w", encoding="utf-8", newline="") as dst:
            writer = csv.DictWriter(dst, fieldnames=upgraded, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp_path, log_path)
        return upgraded
    except OSError:
        tmp_path.unlink(missing_ok=True)
        return header


def append_sent_log(
    log_path: Path,
    *,
    timestamp: str,
    date_str: str,
    email: str,
    name: str,
    company: str,
    role: str,
    status: str,
    error: str = "",
    template: str = "",
) -> None:
    """Append a single send outcome immediately and flush to disk."""
    file_exists = log_path.is_file() and log_path.stat().st_size > 0
    fieldnames = _sent_log_fieldnames(log_path) if file_exists else LOG_FIELDS
    with log_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        if not file_exists:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp": timestamp,
                "date": date_str,
                "email": email,
                "name": name,
                "company": company,
                "role": role,
                "status": status,
                "error": error,
                "template": template,
            }
        )
        handle.flush()


def classify_rows(
    raw_rows: list[dict[str, str]],
    col_map: dict[str, str],
    logged_sent_emails: set[str],
    default_role: str,
    *,
    ignore_log: bool,
    allow_example_domains: bool,
) -> tuple[list[RecruiterRow], list[tuple[int, str, str]]]:
    """Split CSV rows into (pending_rows, skipped_rows[(csv_line, email_or_label, reason)])."""
    pending: list[RecruiterRow] = []
    skipped: list[tuple[int, str, str]] = []
    seen_in_batch: set[str] = set()

    role_col = col_map.get("role")
    title_col = col_map.get("title")
    custom_cols = custom_placeholder_columns(col_map.values())

    for idx, row in enumerate(raw_rows):
        csv_line = idx + 2  # header is line 1
        if not any(v.strip() for v in row.values()):
            continue  # silently ignore blank lines

        name = row[col_map["name"]].strip()
        email = row[col_map["email"]].strip()
        company = row[col_map["company"]].strip()
        title = row[title_col].strip() if title_col else ""
        role = (row[role_col].strip() if role_col else "") or default_role
        status = row[col_map["status"]].strip()
        sent_at = row[col_map["sent_at"]].strip()
        status_lower = normalize_status(status)
        email_lower = email.lower()
        label = email or name or f"row {csv_line}"

        if status_lower == BOUNCED:
            skipped.append((csv_line, label, "this address bounced: fix the email to try again"))
            continue
        if status_lower in STAGE_STATUSES:
            skipped.append((csv_line, label, f"already marked '{status_lower}' in CSV"))
            continue
        if status_lower == "sent":
            skipped.append((csv_line, label, "already marked 'sent' in CSV"))
            continue
        if status_lower == "skip":
            skipped.append((csv_line, label, "marked 'skip' in CSV"))
            continue
        if not name:
            skipped.append((csv_line, label, "missing recruiter name"))
            continue
        if not company:
            skipped.append((csv_line, label, "missing company name"))
            continue
        if not is_valid_email(email):
            skipped.append((csv_line, label, f"invalid email address ({email!r})"))
            continue
        if has_header_newline(name) or has_header_newline(company) or has_header_newline(role):
            skipped.append((csv_line, label, "unexpected newline inside field"))
            continue
        if not allow_example_domains and is_placeholder_email(email):
            skipped.append((csv_line, label, "placeholder example domain (replace with real email)"))
            continue
        if not ignore_log and email_lower in logged_sent_emails:
            skipped.append((csv_line, label, "already logged as sent in sent_log.csv"))
            continue
        if email_lower in seen_in_batch:
            skipped.append((csv_line, label, "duplicate email in CSV"))
            continue

        seen_in_batch.add(email_lower)
        pending.append(
            RecruiterRow(
                row_index=idx,
                csv_line=csv_line,
                name=name,
                email=email,
                company=company,
                role=role,
                status=status,
                sent_at=sent_at,
                title=title,
                extra=custom_values(row, custom_cols),
            )
        )

    return pending, skipped


def validate_resume(
    resume_path: Path | None,
    *,
    required: bool,
    max_bytes: int = MAX_ATTACHMENT_BYTES,
) -> tuple[bytes | None, str]:
    """Read and validate the PDF attachment. Returns (bytes_or_none, status_message)."""
    if resume_path is None:
        return None, "None (--no-attachment)"

    if not resume_path.is_file():
        msg = f"Resume file not found: {resume_path}"
        if required:
            raise FileNotFoundError(
                f"{msg}\nAdd your PDF resume there, pass --resume path/to/file.pdf, "
                "or pass --no-attachment."
            )
        return None, f"[MISSING] {resume_path} (add your PDF before --test or --send)"

    if resume_path.suffix.lower() != ".pdf":
        msg = f"Resume attachment must be a .pdf file (got: {resume_path.name})"
        if required:
            raise ValueError(msg)
        return None, f"[WARN] {msg}"

    size = resume_path.stat().st_size
    if size == 0:
        msg = f"Resume file is empty: {resume_path}"
        if required:
            raise ValueError(msg)
        return None, f"[WARN] {msg}"

    if size > max_bytes:
        mb = size / (1024 * 1024)
        limit_mb = max_bytes / (1024 * 1024)
        limit_str = f"{limit_mb:g}"
        msg = f"Resume file is {mb:.1f} MB (limit is {limit_str} MB)"
        if required:
            raise ValueError(msg)
        return None, f"[WARN] {msg}"

    data = resume_path.read_bytes()
    if not data.startswith(b"%PDF-"):
        warn = " (warning: file header does not look like a standard PDF)"
    else:
        warn = ""

    kb = size / 1024
    return data, f"{resume_path.name} ({kb:.1f} KB){warn}"


def build_message(
    *,
    gmail_address: str,
    sender_name: str,
    recipient_email: str,
    subject: str,
    body: str,
    resume_bytes: bytes | None,
    resume_filename: str | None,
    include_html: bool = True,
) -> EmailMessage:
    """Construct a Gmail-authentic EmailMessage (plain + minimal HTML) with optional PDF.

    Omits a synthetic Python Message-ID so Gmail's SMTP server assigns its own
    standard @mail.gmail.com Message-ID header, matching Gmail web compose.
    """
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, gmail_address)) if sender_name else gmail_address
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg.set_content(body, subtype="plain", charset="utf-8")

    if include_html:
        msg.add_alternative(plain_text_to_gmail_html(body), subtype="html", charset="utf-8")

    if resume_bytes is not None and resume_filename:
        msg.add_attachment(
            resume_bytes,
            maintype="application",
            subtype="pdf",
            filename=resume_filename,
        )

    return msg


class GmailSender(SMTPSender):
    """Backwards-compatible Gmail SMTP_SSL wrapper (smtp.gmail.com:465)."""

    def __init__(self, gmail_address: str, app_password: str) -> None:
        self.gmail_address = gmail_address
        self.app_password = app_password
        super().__init__(
            email_address=gmail_address,
            password=app_password,
            host=SMTP_HOST,
            port=SMTP_PORT,
            security="ssl",
            timeout=SMTP_TIMEOUT_SECONDS,
            provider="gmail",
        )


def create_sender(config: Config) -> SMTPSender | OutlookGraphSender:
    """Create the right email sender for the configured provider."""
    spec = config.provider_spec
    if spec.transport == "outlook_graph":
        return OutlookGraphSender(
            client_id=config.effective_outlook_client_id,
            token_path=config.effective_outlook_token_path,
            tenant=config.effective_outlook_tenant,
            email_address=config.effective_email_address,
            timeout=SMTP_TIMEOUT_SECONDS,
        )
    return SMTPSender(
        email_address=config.gmail_address,
        password=config.gmail_app_password,
        host=config.effective_smtp_host,
        port=config.effective_smtp_port,
        security=config.effective_smtp_security,
        timeout=SMTP_TIMEOUT_SECONDS,
        provider=spec.key,
        username=config.smtp_username or config.gmail_address,
        ca_cert=config.smtp_ca_cert,
        allow_loopback_self_signed=spec.allow_loopback_self_signed,
    )


def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}h {mins}m {secs}s"
    if mins:
        return f"{mins}m {secs}s"
    return f"{secs}s"


def print_skipped(skipped: Iterable[tuple[int, str, str]]) -> None:
    items = list(skipped)
    if not items:
        return
    print(f"\nSkipped rows ({len(items)}):")
    for csv_line, label, reason in items:
        print(f"  [SKIP] Line {csv_line} ({label}): {reason}")


def require_credentials(config: Config) -> None:
    spec = config.provider_spec
    problems: list[str] = []

    if spec.transport == "outlook_graph":
        cid = config.effective_outlook_client_id
        if not cid:
            problems.append("OUTLOOK_CLIENT_ID is missing (register a free Microsoft Entra public-client app).")
        elif is_placeholder_secret(cid):
            problems.append("OUTLOOK_CLIENT_ID is still set to the placeholder value.")
        elif not is_valid_client_id(cid):
            problems.append("OUTLOOK_CLIENT_ID looks invalid (check for extra spaces or invalid characters).")

        if not is_valid_tenant(config.effective_outlook_tenant):
            problems.append(f"OUTLOOK_TENANT is invalid ({config.effective_outlook_tenant!r}).")

        typed_email = (config.gmail_address or "").strip()
        if typed_email:
            if not is_valid_email(typed_email):
                problems.append("Outlook email address is invalid.")
            elif is_placeholder_email(typed_email) or is_placeholder_sender_email(typed_email):
                problems.append("Outlook email address is still set to the placeholder address.")

        if not problems:
            st = get_outlook_token_status(config.effective_outlook_token_path, cid)
            if st["client_mismatch"]:
                problems.append("Outlook Client ID changed — click 'Sign in with Microsoft' (or run --outlook-login) again.")
            elif not st["connected"]:
                problems.append("Not signed in to Outlook yet — click 'Sign in with Microsoft' in Settings (or run --outlook-login).")

        if problems:
            joined = "\n  - ".join(problems)
            raise ValueError(f"Outlook credentials are not ready:\n  - {joined}")
        return

    addr_key, raw_pw_key = get_provider_env_keys(spec.key)
    pw_key = raw_pw_key or "EMAIL_PASSWORD"

    if not config.gmail_address or not is_valid_email(config.gmail_address):
        problems.append(f"{addr_key} is missing or invalid.")
    elif is_placeholder_email(config.gmail_address) or is_placeholder_sender_email(config.gmail_address):
        problems.append(f"{addr_key} is still set to the placeholder address.")

    if not config.gmail_app_password:
        problems.append(f"{pw_key} ({spec.password_short_label}) is missing.")
    elif is_placeholder_secret(config.gmail_app_password):
        problems.append(f"{pw_key} is still set to the placeholder value.")

    if not config.effective_smtp_host:
        problems.append("SMTP_HOST is missing.")
    if not (1 <= config.effective_smtp_port <= 65535):
        problems.append(f"SMTP_PORT must be between 1 and 65535 (got {config.effective_smtp_port}).")
    if config.effective_smtp_security not in {"ssl", "starttls"}:
        problems.append(f"SMTP_SECURITY must be 'ssl' or 'starttls' (got {config.effective_smtp_security!r}).")

    if problems:
        joined = "\n  - ".join(problems)
        if spec.key == "gmail":
            tip = "Copy .env.example to .env and fill in your Gmail address and 16-character App Password."
        elif spec.key == "proton_bridge":
            tip = "Open Proton Mail Bridge (paid plan required) and enter your Proton email + Bridge password."
        else:
            tip = "Enter your custom-domain Proton email and SMTP token from Proton Settings → IMAP/SMTP → SMTP tokens."
        raise ValueError(f"{spec.label} credentials are not configured in .env:\n  - {joined}\n{tip}")


def print_auth_help(err: Exception, provider: str = DEFAULT_PROVIDER) -> None:
    spec = get_provider_spec(provider)
    print(f"\n[ERR] {spec.label} login failed: {err}", file=sys.stderr)
    if spec.key == "gmail":
        print(
            "\nTroubleshooting:\n"
            "  1. Make sure 2-Step Verification is turned ON for your Google account.\n"
            "  2. Generate an App Password at https://myaccount.google.com/apppasswords\n"
            "     (do NOT use your normal Gmail password).\n"
            "  3. Put the 16-character App Password in .env under GMAIL_APP_PASSWORD.\n"
            "  4. Double-check GMAIL_ADDRESS has no typos.",
            file=sys.stderr,
        )
    elif spec.key == "proton_bridge":
        print(
            "\nTroubleshooting:\n"
            "  1. Proton Mail Bridge requires a paid Proton Mail plan and must be running locally.\n"
            "  2. Open Proton Mail Bridge → Mailbox details and copy the Bridge-generated password\n"
            "     (do NOT use your normal Proton login password).\n"
            "  3. Verify SMTP_HOST=127.0.0.1 and SMTP_PORT=1025 match Bridge's settings.",
            file=sys.stderr,
        )
    elif spec.key == "proton_smtp":
        print(
            "\nTroubleshooting:\n"
            "  1. Proton SMTP Submission requires a paid plan with a custom domain address.\n"
            "  2. Generate an SMTP token under Proton Settings → All settings → IMAP/SMTP → SMTP tokens.\n"
            "  3. Check EMAIL_ADDRESS matches the custom-domain address tied to that token.",
            file=sys.stderr,
        )
    else:
        print(
            "\nTroubleshooting:\n"
            "  1. Make sure OUTLOOK_CLIENT_ID in .env is a valid Microsoft Entra public-client App ID\n"
            "     with redirect URI http://localhost (Mobile and desktop applications).\n"
            "  2. Re-authenticate with: python send_emails.py --outlook-login\n"
            "  3. If your university/work org requires admin approval, try a personal Outlook, Gmail, or Proton account.",
            file=sys.stderr,
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send personalized recruiter outreach emails via Gmail, Outlook (OAuth2), or Proton Mail.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"OutReach {__version__}")

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview rendered emails without sending (default when no mode is given).",
    )
    mode.add_argument(
        "--test",
        action="store_true",
        help="Send 1 sample rendered email to yourself with '[TEST] ' in the Subject.",
    )
    mode.add_argument(
        "--send",
        action="store_true",
        help="Send live emails to pending recruiters.",
    )
    mode.add_argument(
        "--check-replies",
        action="store_true",
        help="Check your inbox (read-only) for replies from people you've emailed and mark them 'replied'.",
    )
    mode.add_argument(
        "--outlook-login",
        action="store_true",
        help="Sign in to Outlook / Hotmail / Microsoft 365 via browser OAuth2 (saves token locally).",
    )
    mode.add_argument(
        "--outlook-logout",
        action="store_true",
        help="Delete the locally cached Outlook OAuth2 token (.outlook_token.json).",
    )

    parser.add_argument("--csv", default=DEFAULT_CSV, help="Path to recruiters CSV file.")
    parser.add_argument("--template", default=DEFAULT_TEMPLATE, help="Path to email template file.")
    parser.add_argument(
        "--auto-template",
        action="store_true",
        help=f"Automatically use --founder-template for Founders/CTOs/Engineering leaders.",
    )
    parser.add_argument(
        "--founder-template",
        default=DEFAULT_FOUNDER_TEMPLATE,
        help="Template used for Founders/CTOs/Eng leaders when --auto-template is enabled.",
    )
    parser.add_argument("--log", default=DEFAULT_LOG, help="Path to append-only sent log CSV.")
    parser.add_argument("--env", default=DEFAULT_ENV, help="Path to .env config file.")
    parser.add_argument("--resume", default=None, help="Override RESUME_PATH from .env.")
    parser.add_argument(
        "--no-attachment",
        action="store_true",
        help="Send emails without attaching a resume PDF.",
    )
    parser.add_argument(
        "--plain-only",
        action="store_true",
        help="Send text/plain only (omit the clean sans-serif HTML alternative part).",
    )
    parser.add_argument(
        "--daily-limit",
        type=int,
        default=None,
        help=f"Max emails allowed per day across all runs (default from .env or {DEFAULT_DAILY_LIMIT}).",
    )
    parser.add_argument(
        "--company-limit",
        type=int,
        default=None,
        help="Max emails to one company per day; the rest wait for another day. 0 = no limit "
        f"(default from .env COMPANY_DAILY_LIMIT or {DEFAULT_COMPANY_DAILY_LIMIT}).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max emails to send in this single run (still capped by --daily-limit).",
    )
    parser.add_argument(
        "--min-delay",
        type=float,
        default=None,
        help=f"Minimum random delay in seconds between sends (default from .env or {DEFAULT_MIN_DELAY:g}).",
    )
    parser.add_argument(
        "--max-delay",
        type=float,
        default=None,
        help=f"Maximum random delay in seconds between sends (default from .env or {DEFAULT_MAX_DELAY:g}).",
    )
    parser.add_argument(
        "--greeting",
        default=None,
        help="Override auto time-of-day greeting (e.g. 'Good evening' or 'Hello').",
    )
    parser.add_argument(
        "--test-to",
        default=None,
        help="Recipient for --test mode (defaults to your configured sender email).",
    )
    parser.add_argument(
        "--test-row",
        type=int,
        default=1,
        help="1-based index among pending recruiters to render for --test mode.",
    )
    parser.add_argument(
        "--ignore-log",
        action="store_true",
        help="Only check the CSV 'status' column; ignore sent_log.csv when skipping.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the interactive confirmation prompt in --send mode.",
    )
    return parser.parse_args(argv)


def build_config(args: argparse.Namespace, base_dir: Path) -> Config:
    env_path = resolve_path(args.env, base_dir)
    load_env_file(env_path)

    provider = normalize_provider(os.environ.get("EMAIL_PROVIDER", DEFAULT_PROVIDER))
    spec = get_provider_spec(provider)

    # The desktop app keeps passwords in the system keychain and leaves them blank in .env.
    _, pw_key = get_provider_env_keys(provider)
    if pw_key is not None and not os.environ.get(pw_key, "").strip() and not os.environ.get("EMAIL_PASSWORD", "").strip():
        keychain.fill_missing(os.environ, [pw_key], keychain.system_keychain())
    raw_email, raw_pw = extract_provider_credentials(os.environ, provider, active_provider=provider)
    email_password = normalize_password(provider, raw_pw)

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    raw_port = os.environ.get("SMTP_PORT", "").strip()
    smtp_port = parse_int_env("SMTP_PORT", spec.default_port) if raw_port else spec.default_port
    smtp_security = os.environ.get("SMTP_SECURITY", "").strip().lower() or spec.default_security
    smtp_username = os.environ.get("SMTP_USERNAME", "").strip()
    raw_ca = os.environ.get("SMTP_CA_CERT", "").strip()
    smtp_ca_cert = resolve_path(raw_ca, env_path.parent) if raw_ca else None

    outlook_client_id = os.environ.get("OUTLOOK_CLIENT_ID", "").strip()
    outlook_tenant = os.environ.get("OUTLOOK_TENANT", "").strip() or DEFAULT_OUTLOOK_TENANT
    raw_tok = os.environ.get("OUTLOOK_TOKEN_PATH", "").strip()
    outlook_token_path = resolve_path(raw_tok, env_path.parent) if raw_tok else (env_path.parent / DEFAULT_OUTLOOK_TOKEN_FILE)

    sender_name = os.environ.get("SENDER_NAME", "").strip()
    default_role = os.environ.get("DEFAULT_ROLE", "").strip() or DEFAULT_ROLE_FALLBACK

    if args.no_attachment:
        resume_path = None
    else:
        raw_resume = args.resume if args.resume is not None else os.environ.get("RESUME_PATH", "").strip()
        resume_path = resolve_path(raw_resume, base_dir) if raw_resume else None

    daily_limit = (
        args.daily_limit
        if args.daily_limit is not None
        else parse_int_env("DAILY_LIMIT", DEFAULT_DAILY_LIMIT)
    )
    min_delay = (
        args.min_delay
        if args.min_delay is not None
        else parse_float_env("MIN_DELAY_SECONDS", DEFAULT_MIN_DELAY)
    )
    max_delay = (
        args.max_delay
        if args.max_delay is not None
        else parse_float_env("MAX_DELAY_SECONDS", DEFAULT_MAX_DELAY)
    )

    company_limit = (
        args.company_limit
        if args.company_limit is not None
        else parse_int_env("COMPANY_DAILY_LIMIT", DEFAULT_COMPANY_DAILY_LIMIT)
    )

    if daily_limit < 1:
        raise ValueError("--daily-limit must be at least 1.")
    if company_limit < 0:
        raise ValueError("--company-limit cannot be negative (0 means no limit).")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be at least 1.")
    if min_delay < 0 or max_delay < 0:
        raise ValueError("Delay values cannot be negative.")
    if max_delay < min_delay:
        raise ValueError(f"max-delay ({max_delay}) cannot be less than min-delay ({min_delay}).")

    return Config(
        gmail_address=raw_email,
        gmail_app_password=email_password,
        sender_name=sender_name,
        resume_path=resume_path,
        daily_limit=daily_limit,
        min_delay=min_delay,
        max_delay=max_delay,
        default_role=default_role,
        company_daily_limit=company_limit,
        signature_github=os.environ.get("SIGNATURE_GITHUB", "").strip(),
        signature_linkedin=os.environ.get("SIGNATURE_LINKEDIN", "").strip(),
        signature_portfolio=os.environ.get("SIGNATURE_PORTFOLIO", "").strip(),
        provider=provider,
        smtp_host=smtp_host or spec.default_host,
        smtp_port=smtp_port,
        smtp_security=smtp_security,
        smtp_username=smtp_username,
        smtp_ca_cert=smtp_ca_cert,
        outlook_client_id=outlook_client_id,
        outlook_tenant=outlook_tenant,
        outlook_token_path=outlook_token_path,
    )


def run_reply_check_cli(config: Config, csv_path: Path, log_path: Path) -> int:
    fieldnames, raw_rows, col_map = load_recruiters_csv(csv_path)
    candidates = reply_check_candidates(raw_rows, col_map, load_first_sent_map(log_path))
    print(f"Checking {config.provider_spec.label} for replies from {len(candidates)} contact(s) (read-only)...")
    try:
        replies = check_for_replies(config, candidates, progress=lambda done, total: print(f"  {done}/{total} checked"))
    except ReplyCheckError as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        return 1

    changed = mark_replied(raw_rows, col_map, replies)
    bounced = mark_bounced(raw_rows, col_map, replies)

    def describe(idx: int) -> str:
        row = raw_rows[idx]
        return f"{row[col_map['name']].strip()} <{row[col_map['email']].strip()}> ({row[col_map['company']].strip()})"

    for idx in changed:
        print(f"[REPLIED] {describe(idx)}")
    for idx in bounced:
        print(f"[BOUNCED] {describe(idx)}: the address doesn't exist; no follow-ups will be sent")
    for reply in sorted({r.email: r for r in replies if r.automatic and not r.bounced}.values(), key=lambda r: r.email):
        print(f"[AUTO]    {reply.email} sent an automatic reply ({reply.subject!r}); not marked as replied")
    unmatched = sum(1 for r in replies if r.bounced and not r.email)
    if unmatched:
        print(f"[WARN]    {unmatched} bounce notice(s) could be about more than one contact; check your inbox")
    if (changed or bounced) and not save_recruiters_csv(csv_path, fieldnames, raw_rows):
        print(f"[ERR] Could not save {csv_path.name} (is it open in Excel?).", file=sys.stderr)
        return 1
    print(f"Done: {len(changed)} contact(s) marked replied, {len(bounced)} bounced.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    mode = "send" if args.send else ("test" if args.test else "dry-run")
    base_dir = Path.cwd()
    active_provider = DEFAULT_PROVIDER

    try:
        config = build_config(args, base_dir)
        active_provider = config.provider_key

        if args.outlook_logout:
            removed = delete_outlook_token(config.effective_outlook_token_path)
            if removed:
                print(f"[OK] Removed local Outlook token: {config.effective_outlook_token_path}")
            else:
                print(f"[INFO] No saved Outlook token found at {config.effective_outlook_token_path}")
            return 0

        if args.outlook_login:
            cid = config.effective_outlook_client_id
            if not is_valid_client_id(cid):
                raise ValueError(
                    "Set OUTLOOK_CLIENT_ID in .env first.\n\n" + OUTLOOK_SETUP_GUIDE_TEXT.strip()
                )
            print("Opening Microsoft sign-in in your default browser…")
            record = run_outlook_oauth_login(
                cid,
                token_path=config.effective_outlook_token_path,
                tenant=config.effective_outlook_tenant,
                on_auth_url=lambda u: print(f"If your browser didn't open, visit:\n  {u}\n"),
            )
            signed_email = record.get("account_email") or "(connected account)"
            print(f"[OK] Signed in to Outlook as {signed_email}")
            print(f"     Token saved locally to {config.effective_outlook_token_path}")
            return 0

        csv_path = resolve_path(args.csv, base_dir)
        template_path = resolve_path(args.template, base_dir)
        log_path = resolve_path(args.log, base_dir)

        if args.check_replies:
            return run_reply_check_cli(config, csv_path, log_path)

        subject_template, body_template = load_template(template_path)
        fieldnames, raw_rows, col_map = load_recruiters_csv(csv_path)
        custom_cols = custom_placeholder_columns(fieldnames)
        founder_template_pair: tuple[str, str] | None = None
        founder_template_path: Path | None = None
        if args.auto_template and "follow" not in template_path.stem.lower():
            candidate_ft = resolve_path(args.founder_template, base_dir)
            if candidate_ft.is_file():
                f_subj, f_body = load_template(candidate_ft)
                validate_template_syntax(f_subj, f_body, custom_cols)
                founder_template_pair = (f_subj, f_body)
                founder_template_path = candidate_ft

        def pick_template(title: str) -> tuple[str, str, str]:
            if founder_template_pair is not None and founder_template_path is not None and is_founder_or_eng_title(title):
                return founder_template_pair[0], founder_template_pair[1], founder_template_path.name
            return subject_template, body_template, template_path.name

        today_str = dt.datetime.now().strftime("%Y-%m-%d")
        logged_sent_emails, sent_today = load_sent_log(log_path, today_str)

        pending, skipped = classify_rows(
            raw_rows,
            col_map,
            logged_sent_emails,
            config.default_role,
            ignore_log=args.ignore_log,
            allow_example_domains=(mode != "send"),
        )
        # A contact with nothing in a column the template uses would get an email with a gap in it.
        complete: list[RecruiterRow] = []
        for rec in pending:
            s_tpl, b_tpl, _ = pick_template(rec.title)
            blank = missing_custom_values(s_tpl, b_tpl, rec.extra)
            if blank:
                cols = ", ".join(custom_cols.get(k, k) for k in blank)
                skipped.append((rec.csv_line, rec.email, f"no {cols} for this contact (the template uses it)"))
            else:
                complete.append(rec)
        pending = complete
        skipped.sort(key=lambda item: item[0])

        # Resume check: required in --test / --send when configured; warn if unset in --send
        if config.resume_path is None and not args.no_attachment:
            resume_bytes = None
            resume_status = "[WARN] RESUME_PATH not set in .env (no PDF will be attached)"
        else:
            resume_bytes, resume_status = validate_resume(
                config.resume_path,
                required=(mode in ("test", "send") and config.resume_path is not None),
                max_bytes=config.max_attachment_bytes,
            )

        remaining_today = max(0, config.daily_limit - sent_today)
        batch_cap = remaining_today
        if args.limit is not None:
            batch_cap = min(batch_cap, args.limit)
        # No company gets more than COMPANY_DAILY_LIMIT emails a day (today's earlier sends count).
        kept, held = hold_for_company_cap(
            pending, config.company_daily_limit, company_sends_on(log_path, today_str)
        )
        to_send = kept[:batch_cap]
        deferred_count = len(pending) - len(to_send)
        held_note = (
            f"{len(held)} held for another day so no company gets more than "
            f"{config.company_daily_limit} email(s) today: {describe_held(held)}"
            if held
            else ""
        )

        # Validate template placeholders early using first pending row or sample values
        preview_greeting = get_greeting(override=args.greeting)
        sample_row = pending[0] if pending else RecruiterRow(
            row_index=-1,
            csv_line=0,
            name="Alex",
            email="alex@example.com",
            company="Acme Corp",
            role=config.default_role,
            status="",
            sent_at="",
            extra={key: header for key, header in custom_cols.items()},
        )
        render_email(
            subject_template,
            body_template,
            greeting=preview_greeting,
            name=sample_row.name,
            company=sample_row.company,
            role=sample_row.role,
            sender_name=config.sender_name,
            extra=sample_row.extra,
        )

        # --- DRY-RUN MODE ---
        if mode == "dry-run":
            print("=" * 68)
            print("DRY-RUN PREVIEW (no emails will be sent)")
            print("=" * 68)
            sender_addr = config.effective_email_address or "sender email not set"
            print(f"CSV file:      {csv_path}")
            print(f"Template:      {template_path}")
            print(f"Provider:      {config.provider_spec.label}")
            print(f"Sender:        {config.sender_name or '(SENDER_NAME not set)'} <{sender_addr}>")
            print(f"Attachment:    {resume_status}")
            print(f"Greeting now:  {preview_greeting!r}")
            print(f"Sent today:    {sent_today} / {config.daily_limit} (remaining: {remaining_today})")
            print(f"Delay range:   {config.min_delay:g}s - {config.max_delay:g}s between emails")
            if config.daily_limit > 100:
                print("[WARN] Daily limit > 100 can increase spam-filter risk for cold outreach.")

            print_skipped(skipped)

            if not pending:
                print("\nNo pending recruiters to preview.")
                return 0

            if deferred_count > 0:
                print(
                    f"\n[INFO] {len(pending)} pending recruiter(s) total; "
                    f"{len(to_send)} would send now and {deferred_count} would wait for a later run/day."
                )
            if held_note:
                print(f"[INFO] {held_note}.")

            domain_problems = (
                dict((e.lower(), r) for e, r in domain_check.find_undeliverable(rec.email for rec in to_send))
                if env_flag("CHECK_EMAIL_DOMAINS")
                else {}
            )
            for i, rec in enumerate(to_send, start=1):
                s_tpl, b_tpl, tpl_used = pick_template(rec.title)
                subj, body = render_email(
                    s_tpl,
                    b_tpl,
                    greeting=preview_greeting,
                    name=rec.name,
                    company=rec.company,
                    role=rec.role,
                    sender_name=config.sender_name,
                    title=rec.title,
                    signature=config.signature,
                    extra=rec.extra,
                )
                placeholder_note = " [EXAMPLE DOMAIN - skipped during --send]" if is_placeholder_email(rec.email) else ""
                tpl_note = f" | Template: {tpl_used}" if args.auto_template else ""
                print("\n" + "-" * 68)
                print(f"[{i}/{len(to_send)}] Line {rec.csv_line} -> {rec.name} <{rec.email}>{placeholder_note}")
                print(f"Company: {rec.company} | Role: {rec.role}{tpl_note}")
                print(f"Subject: {subj}")
                print(f"Attach:  {resume_status}")
                typo_warn = check_email_typo(rec.email)
                if typo_warn:
                    print(f"[WARN]   {typo_warn}")
                if rec.email.lower() in domain_problems:
                    print(f"[WARN]   This email would bounce: {domain_problems[rec.email.lower()]} (skipped during --send)")
                ph_hits = find_unfilled_placeholders(subj, body)
                if ph_hits:
                    print(f"[WARN]   Possible unfilled placeholder(s): {', '.join(ph_hits[:4])}")
                if resume_bytes is None and mentions_attachment(subj, body):
                    print("[WARN]   Email mentions an attachment, but no PDF will be attached.")
                print("-" * 68)
                print(body.rstrip())

            if len(to_send) > 1:
                min_total = (len(to_send) - 1) * config.min_delay
                max_total = (len(to_send) - 1) * config.max_delay
                print(
                    f"\nEstimated delay time for {len(to_send)} sends: "
                    f"{format_duration(min_total)} to {format_duration(max_total)}"
                )

            print("\nNext steps:")
            print("  1. Test email to yourself:  python send_emails.py --test")
            print("  2. Send for real:           python send_emails.py --send")
            return 0

        # --- TEST MODE ---
        if mode == "test":
            require_credentials(config)
            sender_addr = config.effective_email_address
            test_to = (args.test_to or sender_addr).strip()
            if not is_valid_email(test_to):
                raise ValueError(f"Invalid --test-to email address: {test_to!r}")

            if pending:
                if args.test_row < 1 or args.test_row > len(pending):
                    raise ValueError(
                        f"--test-row must be between 1 and {len(pending)} (pending rows)."
                    )
                chosen = pending[args.test_row - 1]
                source_desc = f"CSV line {chosen.csv_line} ({chosen.name} at {chosen.company})"
            else:
                chosen = sample_row
                source_desc = "built-in sample data (no pending rows in CSV)"

            greeting = get_greeting(override=args.greeting)
            s_tpl, b_tpl, tpl_used = pick_template(chosen.title)
            subj, body = render_email(
                s_tpl,
                b_tpl,
                greeting=greeting,
                name=chosen.name,
                company=chosen.company,
                role=chosen.role,
                sender_name=config.sender_name,
                title=chosen.title,
                signature=config.signature,
                extra=chosen.extra,
            )
            test_subject = f"[TEST] {subj}"
            msg = build_message(
                gmail_address=sender_addr,
                sender_name=config.sender_name,
                recipient_email=test_to,
                subject=test_subject,
                body=body,
                resume_bytes=resume_bytes,
                resume_filename=config.resume_path.name if config.resume_path else None,
                include_html=not args.plain_only,
            )

            print(f"Sending test email using {source_desc}...")
            print(f"  Provider:   {config.provider_spec.label}")
            print(f"  To:         {test_to}")
            if args.auto_template:
                print(f"  Template:   {tpl_used}")
            print(f"  Subject:    {test_subject}")
            print(f"  Attachment: {resume_status}")
            typo_t = check_email_typo(test_to)
            if typo_t:
                print(f"  [WARN]      {typo_t}")
            ph_t = find_unfilled_placeholders(subj, body)
            if ph_t:
                print(f"  [WARN]      Possible unfilled placeholder(s): {', '.join(ph_t[:4])}")
            if resume_bytes is None and mentions_attachment(subj, body):
                print("  [WARN]      Email mentions an attachment, but no PDF will be attached.")

            with create_sender(config) as sender:
                sender.send(msg)

            print("\n[OK] Test email sent! Check your inbox (and verify the PDF opens cleanly).")
            print("     (No recruiters were marked as sent.)")
            return 0

        # --- LIVE SEND MODE ---
        require_credentials(config)
        print_skipped(skipped)

        if not pending:
            print("\nNo pending recruiters to email. Nothing was sent.")
            return 0

        if remaining_today <= 0:
            print(
                f"\n[STOP] Daily limit reached ({sent_today}/{config.daily_limit} sent today). "
                "Try again tomorrow or adjust DAILY_LIMIT / --daily-limit."
            )
            return 0

        if not to_send and held:
            print(
                f"\n[STOP] Every ready contact is at a company that already got {config.company_daily_limit} "
                f"email(s) today: {describe_held(held)}. Try again tomorrow or adjust "
                "COMPANY_DAILY_LIMIT / --company-limit."
            )
            return 0

        if config.daily_limit > 100:
            print("[WARN] Daily limit > 100 can increase spam-filter risk for cold outreach.")

        if env_flag("CHECK_EMAIL_DOMAINS"):
            domain_problems = domain_check.find_undeliverable(rec.email for rec in to_send)
            if domain_problems:
                bad = {email.lower() for email, _ in domain_problems}
                print(f"\nSkipping {len(bad)} address(es) that would bounce (set CHECK_EMAIL_DOMAINS=false to send anyway):")
                for email, reason in domain_problems:
                    print(f"[SKIP] {email}: {reason}")
                to_send = [rec for rec in to_send if rec.email.lower() not in bad]
                if not to_send:
                    print("\nNo deliverable addresses left. Nothing was sent.")
                    return 0

        sender_addr = config.effective_email_address
        print("\n" + "=" * 68)
        print(f"READY TO SEND {len(to_send)} EMAIL(S)")
        print("=" * 68)
        print(f"Provider:      {config.provider_spec.label}")
        print(f"From:          {config.sender_name or '(no display name)'} <{sender_addr}>")
        print(f"Attachment:    {resume_status}")
        print(f"Sent today:    {sent_today} / {config.daily_limit} (after this batch: {sent_today + len(to_send)})")
        print(f"Delay range:   {config.min_delay:g}s - {config.max_delay:g}s between emails")
        if deferred_count > 0:
            print(f"Deferred:      {deferred_count} remaining pending row(s) left for later.")
        if held_note:
            print(f"Per company:   {held_note}.")
        print("\nRecipients:")
        typo_warns: list[str] = []
        for i, rec in enumerate(to_send, start=1):
            tw = check_email_typo(rec.email)
            tag = "  [WARN: possible typo]" if tw else ""
            if tw:
                typo_warns.append(tw)
            print(f"  {i:>2}. {rec.name} <{rec.email}> — {rec.company} ({rec.role}){tag}")
        for tw in typo_warns[:5]:
            print(f"[WARN] {tw}")
        ph_live = find_unfilled_placeholders(subject_template, body_template, allow_template_vars=True)
        if ph_live:
            print(f"[WARN] Template contains possible unfilled placeholder(s): {', '.join(ph_live[:4])}")
        if resume_bytes is None and mentions_attachment(subject_template, body_template):
            print("[WARN] Template mentions an attachment, but no PDF will be attached.")
        time_warning = send_time_warning() if env_flag("WARN_OUTSIDE_WORK_HOURS") else None
        if time_warning:
            print(f"[WARN] {time_warning}")

        if not args.yes:
            confirm = input(f"\nType 'yes' to send {len(to_send)} email(s): ").strip().lower()
            if confirm != "yes":
                print("Cancelled. No emails were sent.")
                return 0

        sent_count = 0
        failed_count = 0
        csv_lock_warned = False

        try:
            with create_sender(config) as sender:
                for i, rec in enumerate(to_send, start=1):
                    now = dt.datetime.now()
                    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
                    date_str = now.strftime("%Y-%m-%d")
                    greeting = get_greeting(now=now, override=args.greeting)
                    tpl_label = template_label(pick_template(rec.title)[2])

                    try:
                        s_tpl, b_tpl, tpl_used = pick_template(rec.title)
                        subj, body = render_email(
                            s_tpl,
                            b_tpl,
                            greeting=greeting,
                            name=rec.name,
                            company=rec.company,
                            role=rec.role,
                            sender_name=config.sender_name,
                            title=rec.title,
                            signature=config.signature,
                            extra=rec.extra,
                        )
                        msg = build_message(
                            gmail_address=sender_addr,
                            sender_name=config.sender_name,
                            recipient_email=rec.email,
                            subject=subj,
                            body=body,
                            resume_bytes=resume_bytes,
                            resume_filename=config.resume_path.name if config.resume_path else None,
                            include_html=not args.plain_only,
                        )
                        sender.send(msg)
                    except AUTH_ERRORS:
                        raise
                    except Exception as exc:
                        failed_count += 1
                        err_text = f"{type(exc).__name__}: {exc}"
                        print(f"[{i}/{len(to_send)}] [ERR]  {rec.email} — {err_text}", file=sys.stderr)
                        raw_rows[rec.row_index][col_map["status"]] = "failed"
                        append_sent_log(
                            log_path,
                            timestamp=timestamp,
                            date_str=date_str,
                            email=rec.email,
                            name=rec.name,
                            company=rec.company,
                            role=rec.role,
                            status="failed",
                            template=tpl_label,
                            error=err_text,
                        )
                    else:
                        sent_count += 1
                        print(f"[{i}/{len(to_send)}] [OK]   Sent to {rec.name} <{rec.email}> ({rec.company})")
                        raw_rows[rec.row_index][col_map["status"]] = "sent"
                        raw_rows[rec.row_index][col_map["sent_at"]] = timestamp
                        append_sent_log(
                            log_path,
                            timestamp=timestamp,
                            date_str=date_str,
                            email=rec.email,
                            name=rec.name,
                            company=rec.company,
                            role=rec.role,
                            status="sent",
                            template=tpl_label,
                        )

                    if not save_recruiters_csv(csv_path, fieldnames, raw_rows) and not csv_lock_warned:
                        csv_lock_warned = True
                        print(
                            f"[WARN] Could not update {csv_path.name} (is it open in Excel?). "
                            f"Progress IS safely saved in {log_path.name}, so re-runs will still skip sent emails.",
                            file=sys.stderr,
                        )

                    if i < len(to_send) and config.max_delay > 0:
                        delay = random.uniform(config.min_delay, config.max_delay)
                        print(f"         Waiting {delay:.1f}s before next email...")
                        time.sleep(delay)
        except KeyboardInterrupt:
            print("\n[STOP] Interrupted by user. Saving summary of work completed so far...")

        print("\n" + "=" * 68)
        print(f"Finished: {sent_count} sent | {failed_count} failed | {len(skipped)} skipped")
        print(f"Log file: {log_path}")
        print("=" * 68)
        return 1 if failed_count > 0 else 0

    except AUTH_ERRORS as exc:
        print_auth_help(exc, provider=active_provider)
        return 1
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        return 1
    except smtplib.SMTPException as exc:
        print(f"[ERR] SMTP error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[ERR] File or network error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
