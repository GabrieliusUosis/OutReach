"""Non-UI helpers: .env reading/writing, pasted-contact parsing, templates and the data folder."""

from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import jobs
import send_emails as core
import sequence
import xlsx_reader
from welcome_wizard import APP_NAME

from gui.constants import HEADER_ALIASES, MANAGED_ENV_KEYS, TEMPLATES_DIR_NAME


def normalize_http_url(raw: str) -> str:
    """Normalize optional web URL and allow only http/https schemes."""
    text = (raw or "").strip()
    if not text:
        return ""
    if any(ch in text for ch in ("\r", "\n", " ")):
        raise ValueError("URL cannot contain spaces or line breaks.")
    candidate = text if "://" in text else f"https://{text}"
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https") or "." not in parsed.netloc:
        raise ValueError(f"Enter a valid http/https URL (got {text!r}).")
    return candidate


def open_local_file(path: Path) -> None:
    """Open a local file using the OS default application."""
    if not path.is_file():
        raise FileNotFoundError(f"File not found:\n{path}")
    _open_with_system(path)


def open_local_folder(path: Path) -> None:
    """Open a folder in Explorer / Finder / the file manager."""
    if not path.is_dir():
        raise FileNotFoundError(f"Folder not found:\n{path}")
    _open_with_system(path)


def reveal_in_file_manager(path: Path) -> None:
    """Show a file selected in Finder / Explorer; on Linux, open its folder."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    elif sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{path}"])
    else:
        open_local_folder(path.parent)


def _open_with_system(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def slugify_template_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned


def prettify_template_stem(stem: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[_\-]+", stem) if part) or stem


def list_available_templates(base_dir: Path, active_path: Path) -> list[tuple[str, Path]]:
    """Return ordered list of (display_label, resolved_path) for saved templates."""
    items: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    default_path = (base_dir / core.DEFAULT_TEMPLATE).resolve()
    if default_path.is_file():
        items.append(("Default (email_template.txt)", default_path))
        seen.add(default_path)

    tpl_dir = base_dir / TEMPLATES_DIR_NAME
    if tpl_dir.is_dir():
        for p in sorted(tpl_dir.glob("*.txt"), key=lambda x: x.stem.lower()):
            rp = p.resolve()
            if rp not in seen:
                items.append((prettify_template_stem(p.stem), rp))
                seen.add(rp)

    active_resolved = active_path.resolve()
    if active_resolved not in seen:
        label = (
            "Default (email_template.txt)"
            if active_resolved == default_path
            else f"Custom ({active_resolved.name})"
        )
        items.append((label, active_resolved))

    return items


def _normalize_header(header: str) -> str:
    return re.sub(r"\s+", " ", (header or "").strip().lower().replace("_", " ").replace("-", " "))


def _match_header_key(header: str) -> str | None:
    norm = _normalize_header(header)
    for canonical, aliases in HEADER_ALIASES.items():
        if norm in aliases:
            return canonical
    return None


# How far down to look for the header row. LinkedIn's Connections.csv puts a
# few lines of notes above it.
_HEADER_SEARCH_ROWS = 10


def _find_header(rows: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    """Return (row index, {field: column}) for the first row that looks like a header."""
    for row_idx, row in enumerate(rows[:_HEADER_SEARCH_ROWS]):
        normalized = [_normalize_header(cell) for cell in row]
        # LinkedIn's export is recognisable by its "Connected On" column. Its
        # "Position" is the contact's own job, not the role being applied for.
        is_linkedin = "connected on" in normalized
        recognized: dict[str, int] = {}
        for col_idx, cell in enumerate(row):
            key = _match_header_key(cell)
            if is_linkedin and normalized[col_idx] == "position":
                key = "title"
            if key is not None and key not in recognized:
                recognized[key] = col_idx
        if len(recognized) >= 2 and ("email" in recognized or "company" in recognized or "name" in recognized):
            return row_idx, recognized
    return None


def person_key(name: str, company: str) -> tuple[str, str]:
    """Case- and space-insensitive (name, company) key for spotting the same contact twice."""
    return (" ".join(name.lower().split()), " ".join(company.lower().split()))


def filter_new_contacts(
    records: list[dict[str, str]],
    existing_emails: set[str],
    existing_people: set[tuple[str, str]],
) -> tuple[list[dict[str, str]], int, int]:
    """Drop contacts that are already in the list (or repeated within records).

    Contacts with an email are matched by email; contacts without one by name
    and company. Returns (new_records, duplicate_count, new_without_email_count).
    """
    seen = {e.lower() for e in existing_emails if e}
    seen_people = set(existing_people)
    new_items: list[dict[str, str]] = []
    dups = 0
    no_email = 0
    for r in records:
        em = r["email"].lower()
        person = person_key(r["name"], r["company"])
        if em:
            if em in seen:
                dups += 1
                continue
            seen.add(em)
        else:
            if person in seen_people:
                dups += 1
                continue
            no_email += 1
        seen_people.add(person)
        new_items.append(r)
    return new_items, dups, no_email


def parse_bulk_rows(raw_text: str) -> tuple[list[dict[str, str]], int]:
    """Parse pasted tab/comma/semicolon rows into recruiter dicts.

    Rows with a blank email are kept (they show as "No Email" until one is
    added); rows missing a name or company, or with an invalid email, are not.

    Returns (valid_records, incomplete_or_invalid_count).
    """
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return [], 0

    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines:
        return [], 0

    sample = "\n".join(lines[:_HEADER_SEARCH_ROWS])
    if "\t" in sample:
        delimiter = "\t"
    elif "," in sample:
        delimiter = ","
    elif ";" in sample:
        delimiter = ";"
    else:
        delimiter = ","

    return records_from_rows(list(csv.reader(io.StringIO(text), delimiter=delimiter)))


def records_from_rows(rows: list[list[str]]) -> tuple[list[dict[str, str]], int]:
    """Turn table rows (from pasted text, a CSV or a spreadsheet) into recruiter dicts.

    The header row is found by its column names (see HEADER_ALIASES); with none, columns
    are read as name, email, company, role, LinkedIn, notes. Returns
    (valid_records, incomplete_or_invalid_count), as parse_bulk_rows does.
    """
    parsed_rows = [[cell or "" for cell in r] for r in rows if any((cell or "").strip() for cell in r)]
    if not parsed_rows:
        return [], 0

    header = _find_header(parsed_rows)
    has_header = header is not None
    if header is not None:
        header_idx, recognized = header
        data_rows = parsed_rows[header_idx + 1:]
    else:
        recognized = {}
        data_rows = parsed_rows

    records: list[dict[str, str]] = []
    invalid_count = 0

    for row in data_rows:
        def get_col(key: str, pos: int) -> str:
            if has_header:
                idx = recognized.get(key)
                return row[idx].strip() if (idx is not None and idx < len(row)) else ""
            return row[pos].strip() if 0 <= pos < len(row) else ""

        name = get_col("name", 0)
        if not name and has_header:
            first = get_col("first_name", -1)
            last = get_col("last_name", -1)
            name = f"{first} {last}".strip()

        email = get_col("email", 1)
        company = get_col("company", 2)
        title = get_col("title", -1) if has_header else ""
        role = get_col("role", 3)
        linkedin_raw = get_col("linkedin", 4)
        notes = get_col("notes", 5)
        job_link_raw = get_col("job_link", -1) if has_header else ""
        deadline_raw = get_col("deadline", -1) if has_header else ""

        if not name or not company or (email and not core.is_valid_email(email)):
            invalid_count += 1
            continue

        linkedin = ""
        if linkedin_raw:
            try:
                linkedin = normalize_http_url(linkedin_raw)
            except ValueError:
                linkedin = ""

        job_link = ""
        if job_link_raw:
            try:
                job_link = normalize_http_url(job_link_raw)
            except ValueError:
                job_link = ""
        # Dates are saved as YYYY-MM-DD; one OutReach can't read is kept as typed.
        deadline_day = jobs.parse_deadline(deadline_raw)
        deadline = deadline_day.isoformat() if deadline_day else deadline_raw

        records.append(
            {
                "name": name,
                "email": email,
                "company": company,
                "title": title,
                "role": role,
                "linkedin": linkedin,
                "notes": notes,
                "job_link": job_link,
                "deadline": deadline,
            }
        )

    return records, invalid_count


SPREADSHEET_SUFFIXES = (".xlsx", ".xlsm", ".xls")


def parse_merge_csv(csv_path: Path) -> tuple[list[dict[str, str]], int]:
    """Read an external CSV or Excel file using flexible header mapping.

    For a workbook, the first sheet with a recognisable header row is used (so a
    notes or summary tab in front of the contacts doesn't get in the way).
    """
    if csv_path.suffix.lower() in SPREADSHEET_SUFFIXES:
        sheets = xlsx_reader.read_sheets(csv_path)
        for _name, rows in sheets:
            if _find_header([r for r in rows if any(c.strip() for c in r)]) is not None:
                return records_from_rows(rows)
        first = next((rows for _name, rows in sheets if any(any(c.strip() for c in r) for r in rows)), [])
        return records_from_rows(first)
    content = csv_path.read_text(encoding="utf-8-sig")
    return parse_bulk_rows(content)


def read_env_dict(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            quote = val[0]
            val = val[1:-1]
            if quote == '"':
                val = val.replace('\\"', '"')
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        values[key] = val
    return values


def format_env_value(value: str) -> str:
    clean = value.replace("\r", "").replace("\n", "").strip()
    if not clean:
        return ""
    if any(ch in clean for ch in (" ", "#", '"', "'", "=")):
        escaped = clean.replace('"', '\\"')
        return f'"{escaped}"'
    return clean


def sync_env_to_environ(data: dict[str, str]) -> None:
    """Sync saved .env keys into os.environ, clearing stale keys when switching providers."""
    for key in MANAGED_ENV_KEYS:
        if key in data and data[key] != "":
            os.environ[key] = data[key]
        else:
            os.environ.pop(key, None)


def write_env_file(env_path: Path, data: dict[str, str], *, passwords_in: str = "") -> None:
    """Write the app's settings. `passwords_in` names the keychain holding the passwords, noted in the file."""
    provider = core.normalize_provider(data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))

    lines = [
        f"# Saved by {APP_NAME} desktop app",
        "# Never share or commit this file to GitHub.",
        *([f"# Email passwords are saved in {passwords_in}, so they're left blank here."] if passwords_in else []),
        "",
        f"EMAIL_PROVIDER={format_env_value(provider)}",
    ]

    # Store each provider under its own dedicated keys so switching providers
    # never carries one provider's email or password into another.
    for pkey in core.PROVIDER_KEYS:
        addr_key, pw_key = core.get_provider_env_keys(pkey)
        p_email, p_raw_pw = core.extract_provider_credentials(data, pkey, active_provider=provider)
        p_pw = core.normalize_password(pkey, p_raw_pw) if pw_key is not None else ""
        if pkey == provider or p_email or p_pw:
            lines.append(f"{addr_key}={format_env_value(p_email)}")
            if pw_key is not None:
                lines.append(f"{pw_key}={format_env_value(p_pw)}")

    bridge_email, bridge_pw = core.extract_provider_credentials(data, "proton_bridge", active_provider=provider)
    if provider == "proton_bridge" or bridge_email or bridge_pw or (data.get("SMTP_CA_CERT") or "").strip():
        b_spec = core.get_provider_spec("proton_bridge")
        host = (data.get("SMTP_HOST") or b_spec.default_host).strip()
        port = (data.get("SMTP_PORT") or str(b_spec.default_port)).strip()
        sec = (data.get("SMTP_SECURITY") or b_spec.default_security).strip().lower()
        lines.extend(
            [
                f"SMTP_HOST={format_env_value(host)}",
                f"SMTP_PORT={format_env_value(port)}",
                f"SMTP_SECURITY={format_env_value(sec)}",
            ]
        )
        if (data.get("SMTP_CA_CERT") or "").strip():
            lines.append(f"SMTP_CA_CERT={format_env_value(data.get('SMTP_CA_CERT', ''))}")

    # Preserve Outlook Client ID / tenant if configured (even when on another provider)
    outlook_cid = (data.get("OUTLOOK_CLIENT_ID") or "").strip()
    outlook_tenant = (data.get("OUTLOOK_TENANT") or "").strip()
    if provider == "outlook" or outlook_cid:
        lines.append(f"OUTLOOK_CLIENT_ID={format_env_value(outlook_cid)}")
        lines.append(f"OUTLOOK_TENANT={format_env_value(outlook_tenant or core.DEFAULT_OUTLOOK_TENANT)}")

    lines.extend(
        [
            f"SENDER_NAME={format_env_value(data.get('SENDER_NAME', ''))}",
            f"RESUME_PATH={format_env_value(data.get('RESUME_PATH', ''))}",
            f"DEFAULT_ROLE={format_env_value(data.get('DEFAULT_ROLE', core.DEFAULT_ROLE_FALLBACK))}",
            f"DAILY_LIMIT={format_env_value(data.get('DAILY_LIMIT', str(core.DEFAULT_DAILY_LIMIT)))}",
            f"COMPANY_DAILY_LIMIT={format_env_value(data.get('COMPANY_DAILY_LIMIT', str(core.DEFAULT_COMPANY_DAILY_LIMIT)))}",
            f"MIN_DELAY_SECONDS={format_env_value(data.get('MIN_DELAY_SECONDS', str(int(core.DEFAULT_MIN_DELAY))))}",
            f"MAX_DELAY_SECONDS={format_env_value(data.get('MAX_DELAY_SECONDS', str(int(core.DEFAULT_MAX_DELAY))))}",
            f"FOLLOWUP_DAYS={format_env_value(data.get('FOLLOWUP_DAYS', str(core.DEFAULT_FOLLOWUP_DAYS)))}",
            f"FINAL_NUDGE_DAYS={format_env_value(data.get('FINAL_NUDGE_DAYS', str(sequence.DEFAULT_FINAL_NUDGE_DAYS)))}",
            f"SIGNATURE_GITHUB={format_env_value(data.get('SIGNATURE_GITHUB', ''))}",
            f"SIGNATURE_LINKEDIN={format_env_value(data.get('SIGNATURE_LINKEDIN', ''))}",
            f"SIGNATURE_PORTFOLIO={format_env_value(data.get('SIGNATURE_PORTFOLIO', ''))}",
            f"UI_THEME={format_env_value(data.get('UI_THEME', 'light'))}",
            f"USER_FIELD={format_env_value(data.get('USER_FIELD', 'stem'))}",
            f"ONBOARDING_COMPLETED={format_env_value(data.get('ONBOARDING_COMPLETED', 'false'))}",
            f"AUTO_CHECK_REPLIES={format_env_value(data.get('AUTO_CHECK_REPLIES', 'true'))}",
            f"WARN_OUTSIDE_WORK_HOURS={format_env_value(data.get('WARN_OUTSIDE_WORK_HOURS', 'true'))}",
            f"CHECK_EMAIL_DOMAINS={format_env_value(data.get('CHECK_EMAIL_DOMAINS', 'true'))}",
            f"CHECK_FOR_UPDATES={format_env_value(data.get('CHECK_FOR_UPDATES', 'true'))}",
        ]
    )
    # Bookkeeping for the weekly update check (only written once it has run).
    for key in ("LAST_UPDATE_CHECK", "NOTIFIED_UPDATE_VERSION"):
        if (data.get(key) or "").strip():
            lines.append(f"{key}={format_env_value(data[key])}")
    # Optional IMAP overrides for reply checking (only written when set by hand).
    for key in ("IMAP_HOST", "IMAP_PORT", "IMAP_SECURITY"):
        if (data.get(key) or "").strip():
            lines.append(f"{key}={format_env_value(data[key])}")
    lines.append("")
    env_path.write_text("\n".join(lines), encoding="utf-8")


def is_founder_or_eng_title(title: str) -> bool:
    return core.is_founder_or_eng_title(title)


def _documents_dir() -> Path:
    """The user's Documents folder; on Linux the one named in ~/.config/user-dirs.dirs (it may be translated)."""
    home = Path.home()
    if sys.platform.startswith("linux"):
        config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
        try:
            for line in config.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("XDG_DOCUMENTS_DIR="):
                    value = line.split("=", 1)[1].strip().strip('"').replace("$HOME", str(home))
                    if value and Path(value) != home:
                        return Path(value)
        except (OSError, UnicodeDecodeError):
            pass
    return home / "Documents"


def get_default_base_dir() -> Path:
    """Return writable workspace folder (next to OutReach.exe when frozen, else the project folder).

    Some packaged apps can't write beside themselves, so they keep their files in Documents/OutReach:
    a macOS .app bundle (read-only once signed, and may run from a translocated or disk-image path),
    the Linux AppImage (runs from a read-only mount) and the Linux .deb (installed in /opt).
    """
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        packaged_linux = sys.platform.startswith("linux") and (bool(os.environ.get("APPIMAGE")) or not os.access(exe_dir, os.W_OK))
        if sys.platform == "darwin" or packaged_linux:
            docs_dir = _documents_dir() / "OutReach"
            docs_dir.mkdir(parents=True, exist_ok=True)
            return docs_dir
        return exe_dir
    # Running from source: the project folder (where app.py is), not this gui/ package.
    return Path(__file__).resolve().parent.parent


def seed_bundled_starter_files(base_dir: Path) -> None:
    """When launched as a frozen PyInstaller .exe, copy missing starter files beside the exe."""
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return
    bundle_dir = Path(meipass)
    for rel_name in (core.DEFAULT_TEMPLATE, "recruiters.example.csv", ".env.example"):
        src = bundle_dir / rel_name
        dst = base_dir / rel_name
        if src.is_file() and not dst.exists():
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass
    src_tpls = bundle_dir / TEMPLATES_DIR_NAME
    dst_tpls = base_dir / TEMPLATES_DIR_NAME
    if src_tpls.is_dir():
        try:
            dst_tpls.mkdir(parents=True, exist_ok=True)
            for src_file in src_tpls.glob("*.txt"):
                dst_file = dst_tpls / src_file.name
                if not dst_file.exists():
                    shutil.copy2(src_file, dst_file)
        except OSError:
            pass
