"""Ask GitHub whether a newer OutReach release exists.

Only GitHub's public "latest release" API is called. The request carries no
information about you: no account, contacts or settings, just a generic
User-Agent naming the app.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from mail_providers import create_tls_context
from version import __version__

LATEST_RELEASE_API = "https://api.github.com/repos/GabrieliusUosis/OutReach/releases/latest"
RELEASES_PAGE = "https://github.com/GabrieliusUosis/OutReach/releases/latest"
TIMEOUT_SECONDS = 10

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")


class UpdateCheckError(Exception):
    """GitHub couldn't be reached or answered with something unexpected."""


@dataclass(frozen=True)
class UpdateInfo:
    current: str  # e.g. "1.2.0"
    latest: str  # e.g. "1.3.0"
    url: str  # release page to download from

    @property
    def is_newer(self) -> bool:
        latest, current = parse_version(self.latest), parse_version(self.current)
        return latest is not None and current is not None and latest > current


def parse_version(text: str) -> tuple[int, int, int] | None:
    """"v1.2.0" / "1.2" -> (1, 2, 0); anything else (pre-releases, junk) -> None."""
    match = _VERSION_RE.match((text or "").strip())
    if not match:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch or 0)


def _fetch_latest_release() -> dict:
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "OutReach-update-check"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS, context=create_tls_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise UpdateCheckError(f"GitHub answered with HTTP {exc.code}. Try again later.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise UpdateCheckError(f"Couldn't reach GitHub ({reason}). Check your internet connection.") from exc
    except ValueError as exc:
        raise UpdateCheckError("GitHub sent an answer OutReach couldn't read.") from exc


def check_for_update(
    current: str = __version__,
    fetch: Callable[[], dict] = _fetch_latest_release,
) -> UpdateInfo:
    """Return the latest published version and where to get it."""
    data = fetch()
    tag = str(data.get("tag_name", "") or "").strip()
    if parse_version(tag) is None:
        raise UpdateCheckError(f"GitHub's latest release has an unexpected version ({tag!r}).")
    url = str(data.get("html_url", "") or "")
    if not url.startswith("https://github.com/"):
        url = RELEASES_PAGE
    return UpdateInfo(current=current, latest=tag.lstrip("v"), url=url)
