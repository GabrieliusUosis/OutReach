"""Automated personalized recruiter outreach script via Gmail SMTP.

Features:
- Uses only the Python standard library (no pip install required).
- Loads credentials and defaults from a local .env file.
- Reads recipients from a CSV file (handles Excel UTF-8 BOM & flexible headers).
- Personalizes plain-text Subject and Body with {greeting}, {name}, {company},
  {role}, and {sender_name}.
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
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from pathlib import Path
from typing import Iterable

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
DEFAULT_MIN_DELAY = 25.0
DEFAULT_MAX_DELAY = 60.0
DEFAULT_FOLLOWUP_DAYS = 7

EMAIL_REGEX = re.compile(r"^[^\s@<>(),;:\\\"\[\]]+@[^\s@<>(),;:\\\"\[\]]+\.[^\s@<>(),;:\\\"\[\]]+$")
PLACEHOLDER_DOMAINS = ("@example.com", "@example.org", "@example.net")
LOG_FIELDS = ["timestamp", "date", "email", "name", "company", "role", "status", "error"]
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


def is_valid_email(address: str) -> bool:
    if not address or "\r" in address or "\n" in address:
        return False
    return bool(EMAIL_REGEX.match(address.strip()))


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


def analyze_email_quality(subject: str, body: str) -> dict:
    """Return readability, spam-signal, and UK/US wording diagnostics."""
    words = re.findall(r"\b[\w'-]+\b", body)
    word_count = len(words)
    read_seconds = max(5, int(round(word_count / 3.3))) if word_count else 0

    warnings: list[str] = []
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


def validate_template_syntax(subject_template: str, body_template: str) -> None:
    """Validate [[...]] blocks and {placeholders} across EVERY variation branch."""
    sample_values = {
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
                    allowed = ", ".join(f"{{{k}}}" for k in SUPPORTED_PLACEHOLDERS)
                    raise ValueError(
                        f"Unknown placeholder {exc} in {label} variation option. "
                        f"Supported placeholders: {allowed}"
                    ) from exc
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
            allowed = ", ".join(f"{{{k}}}" for k in SUPPORTED_PLACEHOLDERS)
            raise ValueError(
                f"Unknown placeholder {exc} in email template. Supported placeholders: {allowed}"
            ) from exc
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
) -> tuple[str, str]:
    """Render subject and body templates (expanding optional [[A | B]] variations)."""
    validate_template_syntax(subject_template, body_template)

    resolved_sender = sender_name or "Your Name"
    values = {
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
        allowed = ", ".join(f"{{{k}}}" for k in SUPPORTED_PLACEHOLDERS)
        raise ValueError(
            f"Unknown placeholder {exc} in email template. Supported placeholders: {allowed}"
        ) from exc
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
) -> None:
    """Append a single send outcome immediately and flush to disk."""
    file_exists = log_path.is_file() and log_path.stat().st_size > 0
    with log_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_FIELDS)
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
        status_lower = status.lower()
        email_lower = email.lower()
        label = email or name or f"row {csv_line}"

        if status_lower == "replied":
            skipped.append((csv_line, label, "already marked 'replied' in CSV"))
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
            )
        )

    return pending, skipped


def validate_resume(resume_path: Path | None, *, required: bool) -> tuple[bytes | None, str]:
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

    if size > MAX_ATTACHMENT_BYTES:
        mb = size / (1024 * 1024)
        msg = f"Resume file is {mb:.1f} MB (limit is {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB)"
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


class GmailSender:
    """Thin SMTP_SSL wrapper with automatic reconnect if idle delay drops the socket."""

    def __init__(self, gmail_address: str, app_password: str) -> None:
        self.gmail_address = gmail_address
        self.app_password = app_password
        self._smtp: smtplib.SMTP_SSL | None = None

    def connect(self) -> None:
        self.close()
        context = ssl.create_default_context()
        smtp = smtplib.SMTP_SSL(
            SMTP_HOST,
            SMTP_PORT,
            timeout=SMTP_TIMEOUT_SECONDS,
            context=context,
        )
        try:
            smtp.login(self.gmail_address, self.app_password)
        except Exception:
            try:
                smtp.quit()
            except Exception:
                pass
            raise
        self._smtp = smtp

    def _ensure_connected(self) -> smtplib.SMTP_SSL:
        if self._smtp is None:
            self.connect()
        else:
            try:
                code, _ = self._smtp.noop()
                if code != 250:
                    self.connect()
            except smtplib.SMTPException:
                self.connect()
        assert self._smtp is not None
        return self._smtp

    def send(self, msg: EmailMessage) -> None:
        smtp = self._ensure_connected()
        try:
            smtp.send_message(msg)
        except smtplib.SMTPServerDisconnected:
            smtp = self.connect_and_get()
            smtp.send_message(msg)

    def connect_and_get(self) -> smtplib.SMTP_SSL:
        self.connect()
        assert self._smtp is not None
        return self._smtp

    def close(self) -> None:
        if self._smtp is not None:
            try:
                self._smtp.quit()
            except Exception:
                pass
            self._smtp = None

    def __enter__(self) -> "GmailSender":
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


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
    problems: list[str] = []
    if not config.gmail_address or not is_valid_email(config.gmail_address):
        problems.append("GMAIL_ADDRESS is missing or invalid.")
    elif is_placeholder_email(config.gmail_address) or config.gmail_address.lower() == "your.email@gmail.com":
        problems.append("GMAIL_ADDRESS is still set to the placeholder address.")
    if not config.gmail_app_password:
        problems.append("GMAIL_APP_PASSWORD is missing.")
    elif config.gmail_app_password.lower() in {"xxxxxxxxxxxxxxxx", "your-16-char-app-password"} or set(
        config.gmail_app_password.lower()
    ) == {"x"}:
        problems.append("GMAIL_APP_PASSWORD is still set to the placeholder value.")

    if problems:
        joined = "\n  - ".join(problems)
        raise ValueError(
            f"Gmail credentials are not configured in .env:\n  - {joined}\n"
            "Copy .env.example to .env and fill in your Gmail address and 16-character App Password."
        )


def print_auth_help(err: Exception) -> None:
    print(f"\n[ERR] Gmail login failed: {err}", file=sys.stderr)
    print(
        "\nTroubleshooting:\n"
        "  1. Make sure 2-Step Verification is turned ON for your Google account.\n"
        "  2. Generate an App Password at https://myaccount.google.com/apppasswords\n"
        "     (do NOT use your normal Gmail password).\n"
        "  3. Put the 16-character App Password in .env under GMAIL_APP_PASSWORD.\n"
        "  4. Double-check GMAIL_ADDRESS has no typos.",
        file=sys.stderr,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send personalized recruiter outreach emails via Gmail SMTP.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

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
        help="Recipient for --test mode (defaults to your own GMAIL_ADDRESS).",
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

    gmail_address = os.environ.get("GMAIL_ADDRESS", "").strip()
    # Gmail displays App Passwords in 4-char groups with spaces; strip all whitespace.
    gmail_app_password = "".join(os.environ.get("GMAIL_APP_PASSWORD", "").split())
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

    if daily_limit < 1:
        raise ValueError("--daily-limit must be at least 1.")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be at least 1.")
    if min_delay < 0 or max_delay < 0:
        raise ValueError("Delay values cannot be negative.")
    if max_delay < min_delay:
        raise ValueError(f"max-delay ({max_delay}) cannot be less than min-delay ({min_delay}).")

    return Config(
        gmail_address=gmail_address,
        gmail_app_password=gmail_app_password,
        sender_name=sender_name,
        resume_path=resume_path,
        daily_limit=daily_limit,
        min_delay=min_delay,
        max_delay=max_delay,
        default_role=default_role,
        signature_github=os.environ.get("SIGNATURE_GITHUB", "").strip(),
        signature_linkedin=os.environ.get("SIGNATURE_LINKEDIN", "").strip(),
        signature_portfolio=os.environ.get("SIGNATURE_PORTFOLIO", "").strip(),
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    mode = "send" if args.send else ("test" if args.test else "dry-run")
    base_dir = Path.cwd()

    try:
        config = build_config(args, base_dir)
        csv_path = resolve_path(args.csv, base_dir)
        template_path = resolve_path(args.template, base_dir)
        log_path = resolve_path(args.log, base_dir)

        subject_template, body_template = load_template(template_path)
        founder_template_pair: tuple[str, str] | None = None
        founder_template_path: Path | None = None
        if args.auto_template and "follow" not in template_path.stem.lower():
            candidate_ft = resolve_path(args.founder_template, base_dir)
            if candidate_ft.is_file():
                f_subj, f_body = load_template(candidate_ft)
                validate_template_syntax(f_subj, f_body)
                founder_template_pair = (f_subj, f_body)
                founder_template_path = candidate_ft

        def pick_template(title: str) -> tuple[str, str, str]:
            if founder_template_pair is not None and founder_template_path is not None and is_founder_or_eng_title(title):
                return founder_template_pair[0], founder_template_pair[1], founder_template_path.name
            return subject_template, body_template, template_path.name

        fieldnames, raw_rows, col_map = load_recruiters_csv(csv_path)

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

        # Resume check: required in --test / --send when configured; warn if unset in --send
        if config.resume_path is None and not args.no_attachment:
            resume_bytes = None
            resume_status = "[WARN] RESUME_PATH not set in .env (no PDF will be attached)"
        else:
            resume_bytes, resume_status = validate_resume(
                config.resume_path,
                required=(mode in ("test", "send") and config.resume_path is not None),
            )

        remaining_today = max(0, config.daily_limit - sent_today)
        batch_cap = remaining_today
        if args.limit is not None:
            batch_cap = min(batch_cap, args.limit)
        to_send = pending[:batch_cap]
        deferred_count = len(pending) - len(to_send)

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
        )
        render_email(
            subject_template,
            body_template,
            greeting=preview_greeting,
            name=sample_row.name,
            company=sample_row.company,
            role=sample_row.role,
            sender_name=config.sender_name,
        )

        # --- DRY-RUN MODE ---
        if mode == "dry-run":
            print("=" * 68)
            print("DRY-RUN PREVIEW (no emails will be sent)")
            print("=" * 68)
            print(f"CSV file:      {csv_path}")
            print(f"Template:      {template_path}")
            print(f"Sender:        {config.sender_name or '(SENDER_NAME not set)'} <{config.gmail_address or 'GMAIL_ADDRESS not set'}>")
            print(f"Attachment:    {resume_status}")
            print(f"Greeting now:  {preview_greeting!r}")
            print(f"Sent today:    {sent_today} / {config.daily_limit} (remaining: {remaining_today})")
            print(f"Delay range:   {config.min_delay:g}s - {config.max_delay:g}s between emails")
            if config.daily_limit > 100:
                print("[WARN] Daily limit > 100 can increase Gmail spam-filter risk for cold outreach.")

            print_skipped(skipped)

            if not pending:
                print("\nNo pending recruiters to preview.")
                return 0

            if deferred_count > 0:
                print(
                    f"\n[INFO] {len(pending)} pending recruiter(s) total; "
                    f"{len(to_send)} would send now and {deferred_count} would wait for a later run/day."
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
                )
                placeholder_note = " [EXAMPLE DOMAIN - skipped during --send]" if is_placeholder_email(rec.email) else ""
                tpl_note = f" | Template: {tpl_used}" if args.auto_template else ""
                print("\n" + "-" * 68)
                print(f"[{i}/{len(to_send)}] Line {rec.csv_line} -> {rec.name} <{rec.email}>{placeholder_note}")
                print(f"Company: {rec.company} | Role: {rec.role}{tpl_note}")
                print(f"Subject: {subj}")
                print(f"Attach:  {resume_status}")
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
            test_to = (args.test_to or config.gmail_address).strip()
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
            )
            test_subject = f"[TEST] {subj}"
            msg = build_message(
                gmail_address=config.gmail_address,
                sender_name=config.sender_name,
                recipient_email=test_to,
                subject=test_subject,
                body=body,
                resume_bytes=resume_bytes,
                resume_filename=config.resume_path.name if config.resume_path else None,
                include_html=not args.plain_only,
            )

            print(f"Sending test email using {source_desc}...")
            print(f"  To:         {test_to}")
            if args.auto_template:
                print(f"  Template:   {tpl_used}")
            print(f"  Subject:    {test_subject}")
            print(f"  Attachment: {resume_status}")

            with GmailSender(config.gmail_address, config.gmail_app_password) as sender:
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

        if config.daily_limit > 100:
            print("[WARN] Daily limit > 100 can increase Gmail spam-filter risk for cold outreach.")

        print("\n" + "=" * 68)
        print(f"READY TO SEND {len(to_send)} EMAIL(S)")
        print("=" * 68)
        print(f"From:          {config.sender_name or '(no display name)'} <{config.gmail_address}>")
        print(f"Attachment:    {resume_status}")
        print(f"Sent today:    {sent_today} / {config.daily_limit} (after this batch: {sent_today + len(to_send)})")
        print(f"Delay range:   {config.min_delay:g}s - {config.max_delay:g}s between emails")
        if deferred_count > 0:
            print(f"Deferred:      {deferred_count} remaining pending row(s) left for later.")
        print("\nRecipients:")
        for i, rec in enumerate(to_send, start=1):
            print(f"  {i:>2}. {rec.name} <{rec.email}> — {rec.company} ({rec.role})")

        if not args.yes:
            confirm = input(f"\nType 'yes' to send {len(to_send)} email(s): ").strip().lower()
            if confirm != "yes":
                print("Cancelled. No emails were sent.")
                return 0

        sent_count = 0
        failed_count = 0
        csv_lock_warned = False

        try:
            with GmailSender(config.gmail_address, config.gmail_app_password) as sender:
                for i, rec in enumerate(to_send, start=1):
                    now = dt.datetime.now()
                    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
                    date_str = now.strftime("%Y-%m-%d")
                    greeting = get_greeting(now=now, override=args.greeting)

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
                        )
                        msg = build_message(
                            gmail_address=config.gmail_address,
                            sender_name=config.sender_name,
                            recipient_email=rec.email,
                            subject=subj,
                            body=body,
                            resume_bytes=resume_bytes,
                            resume_filename=config.resume_path.name if config.resume_path else None,
                            include_html=not args.plain_only,
                        )
                        sender.send(msg)
                    except smtplib.SMTPAuthenticationError:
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

    except smtplib.SMTPAuthenticationError as exc:
        print_auth_help(exc)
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
