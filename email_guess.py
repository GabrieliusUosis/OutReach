"""Suggest likely work email addresses from a name and company domain (offline, nothing is sent).

If you already have contacts at the same company, their domain is reused and the format
their addresses use is suggested first.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

# Address formats, most common first.
PATTERNS: tuple[str, ...] = (
    "first.last", "flast", "first", "firstlast", "first_last", "f.last", "firstl", "last.first", "first-last", "last",
)

# Personal mailboxes say nothing about a company's domain or format.
PERSONAL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "hotmail.co.uk", "live.com", "live.co.uk",
    "msn.com", "yahoo.com", "yahoo.co.uk", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me",
    "protonmail.com", "pm.me", "gmx.com", "gmx.co.uk", "mail.com", "zoho.com", "yandex.com", "btinternet.com",
})
PLACEHOLDER_DOMAINS = ("example.com", "example.org", "example.net")

_TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "dame"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "mba", "msc", "bsc", "ba", "ma", "cpa", "cfa", "pe", "md", "frsa", "obe", "mbe"}
_PARTICLES = {"van", "von", "der", "den", "de", "del", "della", "da", "di", "du", "le", "la", "st", "mac", "bin", "al", "el"}
_COMPANY_ENDINGS = {
    "ltd", "limited", "inc", "incorporated", "llc", "llp", "lp", "plc", "corp", "corporation", "co", "company",
    "group", "holdings", "gmbh", "ag", "sa", "sas", "bv", "nv", "pty", "srl", "spa", "ab", "as", "oy", "uk", "the",
}


@dataclass(frozen=True)
class Suggestion:
    email: str
    pattern: str
    matches_known: bool = False  # the format your other contacts at this company use


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def name_parts(name: str) -> tuple[str, str]:
    """"Dr. Zoë O'Brien-Smith, PhD" -> ("zoe", "obriensmith"). Middle names are dropped
    ("John Paul Smith" -> smith) but surname particles kept ("Jane van der Berg" -> vanderberg).
    Last is "" for a single name."""
    text = _ascii(re.sub(r"\(.*?\)|\[.*?\]", " ", name or "")).split(",")[0]
    words = [re.sub(r"[^a-z]", "", w) for w in text.lower().replace("-", "").split()]
    words = [w for w in words if w]
    while words and words[0] in _TITLES:
        words = words[1:]
    while len(words) > 1 and words[-1] in _SUFFIXES:
        words = words[:-1]
    if not words:
        return "", ""
    if len(words) == 1:
        return words[0], ""
    start = len(words) - 1
    while start > 1 and words[start - 1] in _PARTICLES:
        start -= 1
    return words[0], "".join(words[start:])


def local_part(pattern: str, first: str, last: str) -> str:
    """The part before the @ for one format ("" if the name doesn't have the parts it needs)."""
    if not first:
        return ""
    if pattern == "first":
        return first
    if not last:
        return ""
    return {
        "first.last": f"{first}.{last}",
        "flast": f"{first[0]}{last}",
        "firstlast": f"{first}{last}",
        "first_last": f"{first}_{last}",
        "f.last": f"{first[0]}.{last}",
        "firstl": f"{first}{last[0]}",
        "last.first": f"{last}.{first}",
        "first-last": f"{first}-{last}",
        "last": last,
    }.get(pattern, "")


def detect_pattern(email: str, name: str) -> str | None:
    """Which format an existing address uses, e.g. "lee.kim@arm.com" for "Lee Kim" -> "first.last"."""
    first, last = name_parts(name)
    local = email.split("@", 1)[0].lower()
    for key in PATTERNS:
        if local_part(key, first, last) == local:
            return key
    return None


def guess_domain(company: str) -> str:
    """"Starling Bank Ltd" -> "starlingbank.com". A starting point for the user to correct."""
    words = re.sub(r"[^a-z0-9& ]", "", _ascii(company or "").lower()).replace("&", " and ").split()
    while len(words) > 1 and words[-1] in _COMPANY_ENDINGS:
        words = words[:-1]
    if words and words[0] == "the" and len(words) > 1:
        words = words[1:]
    core = "".join(words)
    return f"{core}.com" if core else ""


def _company_key(company: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", "", _ascii(company or "").lower()).split()
    while len(words) > 1 and words[-1] in _COMPANY_ENDINGS:
        words = words[:-1]
    return "".join(words)


def _work_domain(email: str) -> str | None:
    if "@" not in email:
        return None
    domain = email.rsplit("@", 1)[1].strip().lower()
    if not domain or domain in PERSONAL_DOMAINS or domain.endswith(PLACEHOLDER_DOMAINS):
        return None
    return domain


def known_company_formats(company: str, contacts: Iterable[tuple[str, str, str]]) -> tuple[str | None, str | None, str | None]:
    """From (name, email, company) you already have: (domain, format, an example name) for this company."""
    key = _company_key(company)
    domains: Counter[str] = Counter()
    formats: Counter[tuple[str, str]] = Counter()
    examples: dict[tuple[str, str], str] = {}
    for name, email, other_company in contacts:
        if not key or _company_key(other_company) != key:
            continue
        domain = _work_domain(email or "")
        if not domain:
            continue
        domains[domain] += 1
        pattern = detect_pattern(email, name)
        if pattern:
            formats[(domain, pattern)] += 1
            examples.setdefault((domain, pattern), name.strip())
    if not domains:
        return None, None, None
    domain = domains.most_common(1)[0][0]
    best = [(n, p) for (d, p), n in formats.items() if d == domain]
    if not best:
        return domain, None, None
    pattern = max(best)[1]
    return domain, pattern, examples[(domain, pattern)]


def suggest(name: str, domain: str, preferred: str | None = None) -> list[Suggestion]:
    """Candidate addresses, the known format (if any) first, then the most common ones."""
    first, last = name_parts(name)
    domain = (domain or "").strip().lower().lstrip("@")
    if not first or "." not in domain:
        return []
    order = list(PATTERNS)
    if preferred in order:
        order.remove(preferred)
        order.insert(0, preferred)
    seen: set[str] = set()
    out: list[Suggestion] = []
    for pattern in order:
        local = local_part(pattern, first, last)
        email = f"{local}@{domain}" if local else ""
        if email and email not in seen:
            seen.add(email)
            out.append(Suggestion(email, pattern, matches_known=pattern == preferred))
    return out
