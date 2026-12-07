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

import send_emails as core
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


def _match_header_key(header: str) -> str | None:
    norm = re.sub(r"\s+", " ", (header or "").strip().lower().replace("_", " ").replace("-", " "))
    for canonical, aliases in HEADER_ALIASES.items():
        if norm in aliases:
            return canonical
    return None


def parse_bulk_rows(raw_text: str) -> tuple[list[dict[str, str]], int]:
    """Parse pasted tab/comma/semicolon rows into recruiter dicts.

    Returns (valid_records, incomplete_or_invalid_count).
    """
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return [], 0

    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines:
        return [], 0

    sample = "\n".join(lines[:5])
    if "\t" in sample:
        delimiter = "\t"
    elif "," in sample:
        delimiter = ","
    elif ";" in sample:
        delimiter = ";"
    else:
        delimiter = ","

    parsed_rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    parsed_rows = [r for r in parsed_rows if any(cell.strip() for cell in r)]
    if not parsed_rows:
        return [], 0

    # Detect header row if at least 2 recognized column names appear
    header_matches = {idx: _match_header_key(cell) for idx, cell in enumerate(parsed_rows[0])}
    recognized = {k: idx for idx, k in header_matches.items() if k is not None}
    has_header = len(recognized) >= 2 and ("email" in recognized or "company" in recognized or "name" in recognized)

    data_rows = parsed_rows[1:] if has_header else parsed_rows
    records: list[dict[str, str]] = []
    invalid_count = 0

    for row in data_rows:
        def get_col(key: str, pos: int) -> str:
            if has_header:
                idx = recognized.get(key)
                return row[idx].strip() if (idx is not None and idx < len(row)) else ""
            return row[pos].strip() if pos < len(row) else ""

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

        if not name or not company or not core.is_valid_email(email):
            invalid_count += 1
            continue

        linkedin = ""
        if linkedin_raw:
            try:
                linkedin = normalize_http_url(linkedin_raw)
            except ValueError:
                linkedin = ""

        records.append(
            {
                "name": name,
                "email": email,
                "company": company,
                "title": title,
                "role": role,
                "linkedin": linkedin,
                "notes": notes,
            }
        )

    return records, invalid_count


def parse_merge_csv(csv_path: Path) -> tuple[list[dict[str, str]], int]:
    """Read an external CSV file using flexible header mapping."""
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


def write_env_file(env_path: Path, data: dict[str, str]) -> None:
    provider = core.normalize_provider(data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))

    lines = [
        f"# Saved by {APP_NAME} desktop app",
        "# Never share or commit this file to GitHub.",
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
            f"MIN_DELAY_SECONDS={format_env_value(data.get('MIN_DELAY_SECONDS', str(int(core.DEFAULT_MIN_DELAY))))}",
            f"MAX_DELAY_SECONDS={format_env_value(data.get('MAX_DELAY_SECONDS', str(int(core.DEFAULT_MAX_DELAY))))}",
            f"FOLLOWUP_DAYS={format_env_value(data.get('FOLLOWUP_DAYS', str(core.DEFAULT_FOLLOWUP_DAYS)))}",
            f"SIGNATURE_GITHUB={format_env_value(data.get('SIGNATURE_GITHUB', ''))}",
            f"SIGNATURE_LINKEDIN={format_env_value(data.get('SIGNATURE_LINKEDIN', ''))}",
            f"SIGNATURE_PORTFOLIO={format_env_value(data.get('SIGNATURE_PORTFOLIO', ''))}",
            f"UI_THEME={format_env_value(data.get('UI_THEME', 'light'))}",
            f"USER_FIELD={format_env_value(data.get('USER_FIELD', 'stem'))}",
            f"ONBOARDING_COMPLETED={format_env_value(data.get('ONBOARDING_COMPLETED', 'false'))}",
            "",
        ]
    )
    env_path.write_text("\n".join(lines), encoding="utf-8")


def is_founder_or_eng_title(title: str) -> bool:
    return core.is_founder_or_eng_title(title)


def get_default_base_dir() -> Path:
    """Return writable workspace folder (next to OutReach.exe when frozen, else script dir).

    A macOS .app bundle is read-only once signed (and may run from a translocated
    or disk-image path), so the packaged Mac app keeps its files in ~/Documents/OutReach.
    """
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin":
            mac_dir = Path.home() / "Documents" / "OutReach"
            mac_dir.mkdir(parents=True, exist_ok=True)
            return mac_dir
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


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
