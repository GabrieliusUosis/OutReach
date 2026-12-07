"""Back up OutReach's data (contacts, templates, sent log, settings) into one zip file.

Passwords are blanked in the backed-up .env and the Outlook sign-in token is left
out, so a backup can sit in cloud storage or on a USB stick without exposing logins.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from version import __version__

ENV_FILE = ".env"
INFO_FILE = "BACKUP_INFO.txt"
OUTSIDE_FOLDER = "from-other-folders"
TEMPLATES_DIR = "templates"

# .env values that are logins; the backup keeps the key with an empty value.
SECRET_ENV_KEYS = frozenset({"EMAIL_PASSWORD", "GMAIL_APP_PASSWORD", "PROTON_BRIDGE_PASSWORD", "PROTON_SMTP_PASSWORD"})
# Never copied: a live sign-in token (signing in again is quick).
NEVER_BACKED_UP = frozenset({".outlook_token.json"})
# Files at the top of the data folder worth keeping: contacts, sent log, templates, PDF map, CVs.
TOP_LEVEL_SUFFIXES = frozenset({".csv", ".txt", ".json", ".pdf"})

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


@dataclass
class BackupResult:
    path: Path
    files: list[str] = field(default_factory=list)  # names inside the zip, without BACKUP_INFO.txt
    passwords_removed: bool = False


def default_backup_name(today: dt.date | None = None) -> str:
    return f"OutReach-backup-{(today or dt.date.today()).isoformat()}.zip"


def strip_secrets(env_text: str) -> tuple[str, bool]:
    """Blank the values of password keys. Returns (new text, whether anything was removed)."""
    removed = False
    lines = []
    for line in env_text.splitlines():
        match = _ENV_LINE.match(line)
        if match and match.group(1) in SECRET_ENV_KEYS:
            value = line.split("=", 1)[1].strip().strip("\"'")
            removed = removed or bool(value)
            line = line.split("=", 1)[0] + "="
        lines.append(line)
    return "\n".join(lines) + ("\n" if env_text.endswith("\n") else ""), removed


def collect_backup_files(base_dir: Path, extra_paths: Iterable[Path] = ()) -> list[tuple[Path, str]]:
    """Return (file on disk, name inside the zip) for everything worth backing up.

    Takes the top level of the data folder (contacts, sent log, templates, PDFs, settings)
    and its templates/ folder, plus any files in use that live elsewhere (extra_paths),
    which go under from-other-folders/.
    """
    base_dir = Path(base_dir)
    chosen: list[tuple[Path, str]] = []
    seen: set[Path] = set()

    def add(path: Path, arcname: str) -> None:
        resolved = path.resolve()
        if resolved not in seen and path.is_file() and path.name not in NEVER_BACKED_UP:
            seen.add(resolved)
            chosen.append((path, arcname))

    if base_dir.is_dir():
        for path in sorted(base_dir.iterdir()):
            if path.name == ENV_FILE or path.suffix.lower() in TOP_LEVEL_SUFFIXES:
                add(path, path.name)
        templates = base_dir / TEMPLATES_DIR
        if templates.is_dir():
            for path in sorted(templates.rglob("*")):
                if path.is_file() and not path.name.startswith("."):
                    add(path, path.relative_to(base_dir).as_posix())

    used_names = {arc for _, arc in chosen}
    for path in extra_paths:
        path = Path(path)
        if not path.is_file() or path.resolve() in seen:
            continue
        arcname = f"{OUTSIDE_FOLDER}/{path.name}"
        n = 2
        while arcname in used_names:
            arcname = f"{OUTSIDE_FOLDER}/{path.stem}-{n}{path.suffix}"
            n += 1
        used_names.add(arcname)
        add(path, arcname)
    return chosen


def _info_text(base_dir: Path, files: list[tuple[Path, str]], passwords_removed: bool, now: dt.datetime) -> str:
    lines = [
        f"OutReach backup, made {now:%d %B %Y at %H:%M} with OutReach v{__version__}.",
        f"Data folder: {base_dir}",
        "",
        "To restore: unzip this file and copy its contents into OutReach's data folder",
        "(Settings > Extras & Support > Open Data Folder), replacing the files there.",
    ]
    if any(arc.startswith(OUTSIDE_FOLDER + "/") for _, arc in files):
        lines.append(f"Files in {OUTSIDE_FOLDER}/ were in use from other folders; put them back where you keep them.")
    lines.append("")
    if passwords_removed:
        lines.append("Passwords were removed from .env: enter yours again in Settings after restoring.")
    lines.append("The Outlook sign-in is not included: sign in again in Settings if you use Outlook.")
    lines.append("")
    lines.append("Files:")
    lines.extend(f"  {arc}" for _, arc in files)
    return "\n".join(lines) + "\n"


def create_backup(
    dest: Path,
    base_dir: Path,
    extra_paths: Iterable[Path] = (),
    now: dt.datetime | None = None,
) -> BackupResult:
    """Write the backup zip to dest. Writes to a temporary file first, so a failure never leaves half a zip."""
    dest, base_dir = Path(dest), Path(base_dir)
    now = now or dt.datetime.now()
    files = [(p, arc) for p, arc in collect_backup_files(base_dir, extra_paths) if p.resolve() != dest.resolve()]
    if not files:
        raise FileNotFoundError(f"Nothing to back up in {base_dir}")

    passwords_removed = False
    fd, tmp_name = tempfile.mkstemp(prefix=".outreach-backup-", suffix=".zip", dir=dest.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for path, arcname in files:
                if arcname == ENV_FILE:
                    text, removed = strip_secrets(path.read_text(encoding="utf-8", errors="replace"))
                    passwords_removed = passwords_removed or removed
                    zf.writestr(arcname, text)
                else:
                    zf.write(path, arcname)
            zf.writestr(INFO_FILE, _info_text(base_dir, files, passwords_removed, now))
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return BackupResult(path=dest, files=[arc for _, arc in files], passwords_removed=passwords_removed)
