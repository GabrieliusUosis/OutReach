"""Multi-provider email transport helpers for OutReach (pure Python stdlib).

Supported providers:
- gmail:         Gmail SMTP over SSL (smtp.gmail.com:465) with 16-char App Password
- outlook:       Outlook / Hotmail / Microsoft 365 via OAuth 2.0 PKCE + Microsoft Graph
- proton_bridge: Proton Mail (paid plans) via local Proton Mail Bridge (127.0.0.1:1025)
- proton_smtp:   Proton Mail (paid custom-domain plans) via SMTP token (smtp.protonmail.ch:587)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import smtplib
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import getaddresses
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

DEFAULT_PROVIDER = "gmail"
DEFAULT_OUTLOOK_TENANT = "common"
DEFAULT_OUTLOOK_TOKEN_FILE = ".outlook_token.json"
DEFAULT_SMTP_TIMEOUT_SECONDS = 30
DEFAULT_HTTP_TIMEOUT_SECONDS = 30

# Microsoft Graph /me/sendMail inline request limit is 4 MB total (~3 MB raw PDF after base64).
OUTLOOK_MAX_ATTACHMENT_BYTES = 3 * 1024 * 1024
SMTP_MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024

OUTLOOK_SEND_SCOPES = (
    "offline_access",
    "openid",
    "profile",
    "email",
    "https://graph.microsoft.com/User.Read",
    "https://graph.microsoft.com/Mail.Send",
)
# Mail.ReadBasic lets OutReach notice replies: it can see who a message is from,
# when it arrived and its subject, but never its body or attachments.
OUTLOOK_READ_SCOPE = "https://graph.microsoft.com/Mail.ReadBasic"
OUTLOOK_SCOPES = OUTLOOK_SEND_SCOPES + (OUTLOOK_READ_SCOPE,)

# Optional shared public-client App Registration ID (empty by default so each user
# supplies their own free Entra ID Client ID, or a maintainer can set a shared one).
DEFAULT_OUTLOOK_CLIENT_ID = ""

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
MS_AUTH_BASE_URL = "https://login.microsoftonline.com"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_PLACEHOLDER_SECRETS = frozenset(
    {
        "xxxxxxxxxxxxxxxx",
        "your-16-char-app-password",
        "your-app-password",
        "your-bridge-password",
        "your-smtp-token",
        "your-azure-client-id",
    }
)
_PLACEHOLDER_EMAILS = frozenset(
    {
        "your.email@gmail.com",
        "your.email@outlook.com",
        "your.email@proton.me",
        "you@yourdomain.com",
    }
)
_CLIENT_ID_REGEX = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
_TENANT_REGEX = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

OUTLOOK_SETUP_GUIDE_TEXT = """\
Microsoft turned off regular passwords and App Passwords for Outlook / Hotmail /
Microsoft 365 SMTP, so OutReach signs in securely through your browser using
OAuth 2.0 (Microsoft Graph).

To enable "Sign in with Microsoft", create a free public-client App ID once
(takes about 2 minutes):

1. Open Microsoft Entra App Registrations:
   https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade
   (or portal.azure.com → search "App registrations") and sign in.

2. Click "+ New registration":
   • Name: OutReach (local)
   • Supported account types: select
     "Accounts in any organizational directory and personal Microsoft accounts"
   • Redirect URI:
     - Platform: "Public client/native (mobile & desktop)"
     - URI: http://localhost
   • Click "Register".

3. On the Overview page, copy the "Application (client) ID" (a UUID like
   12345678-abcd-1234-ef56-1234567890ab). No client secret is needed.

4. Paste that Client ID into OutReach → Settings → Outlook Client ID, click
   Save Settings, then click "Sign in with Microsoft".

Notes:
• Your refresh token is stored locally in .outlook_token.json (never uploaded).
• Microsoft will also ask to let OutReach "read your basic mail". That lets
  "Check Replies" see who wrote to you and when (never the message text), so
  contacts who answer are marked Replied and get no follow-ups.
• Sent emails are saved automatically in your Outlook Sent Items folder.
• Some university / work Microsoft 365 admins restrict third-party apps — if
  Microsoft says "Need admin approval", use a personal Outlook/Gmail/Proton account.
"""


class EmailAuthError(Exception):
    """Raised when email authentication fails or a saved OAuth2 token is rejected."""

    def __init__(self, message: str, *, provider: str = "", code: str | int | None = None) -> None:
        super().__init__(message)
        self.provider = provider
        self.code = code


AUTH_ERRORS = (smtplib.SMTPAuthenticationError, EmailAuthError)


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    short_label: str
    pill_prefix: str
    transport: str  # "smtp" | "outlook_graph"
    default_host: str
    default_port: int
    default_security: str  # "ssl" | "starttls" | "oauth2"
    email_label: str
    password_label: str
    password_short_label: str
    help_link_text: str
    help_url: str
    hint: str
    wizard_hint: str
    placeholder_email: str
    strip_password_spaces: bool
    max_attachment_bytes: int
    allow_loopback_self_signed: bool = False


PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        key="gmail",
        label="Gmail",
        short_label="Gmail",
        pill_prefix="Gmail",
        transport="smtp",
        default_host="smtp.gmail.com",
        default_port=465,
        default_security="ssl",
        email_label="Gmail Address",
        password_label="16-Character App Password",
        password_short_label="App Password",
        help_link_text="Get App Password ↗",
        help_url="https://myaccount.google.com/apppasswords",
        hint="Requires 2-Step Verification. Spaces are stripped automatically.",
        wizard_hint="Use a 16-char Google App Password (needs 2-Step Verification), not your main password.",
        placeholder_email="your.email@gmail.com",
        strip_password_spaces=True,
        max_attachment_bytes=SMTP_MAX_ATTACHMENT_BYTES,
    ),
    ProviderSpec(
        key="outlook",
        label="Outlook / Hotmail / 365",
        short_label="Outlook / 365",
        pill_prefix="Outlook",
        transport="outlook_graph",
        default_host="",
        default_port=443,
        default_security="oauth2",
        email_label="Outlook / Microsoft 365 Email (auto-filled on sign-in)",
        password_label="Microsoft Entra App Client ID",
        password_short_label="Client ID",
        help_link_text="How to get one ?",
        help_url="https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade",
        hint="Uses browser OAuth2 (Microsoft Graph) because Microsoft disabled basic SMTP passwords. Saves to Sent Items.",
        wizard_hint="Paste a free Microsoft Entra Client ID, then click 'Sign in with Microsoft' in Settings (PDF ≤ 3 MB).",
        placeholder_email="your.email@outlook.com",
        strip_password_spaces=False,
        max_attachment_bytes=OUTLOOK_MAX_ATTACHMENT_BYTES,
    ),
    ProviderSpec(
        key="proton_bridge",
        label="Proton Mail (Bridge)",
        short_label="Proton Bridge",
        pill_prefix="Proton",
        transport="smtp",
        default_host="127.0.0.1",
        default_port=1025,
        default_security="starttls",
        email_label="Proton Mail Address",
        password_label="Proton Bridge Password",
        password_short_label="Bridge Password",
        help_link_text="Get Proton Bridge ↗",
        help_url="https://proton.me/mail/bridge",
        hint="Requires a paid Proton plan with Proton Mail Bridge open locally. Use the Bridge password, not your login.",
        wizard_hint="Requires a paid Proton plan + Proton Mail Bridge running (127.0.0.1:1025). Use the Bridge password.",
        placeholder_email="your.email@proton.me",
        strip_password_spaces=False,
        max_attachment_bytes=SMTP_MAX_ATTACHMENT_BYTES,
        allow_loopback_self_signed=True,
    ),
    ProviderSpec(
        key="proton_smtp",
        label="Proton Mail (SMTP Token)",
        short_label="Proton SMTP",
        pill_prefix="Proton",
        transport="smtp",
        default_host="smtp.protonmail.ch",
        default_port=587,
        default_security="starttls",
        email_label="Proton Custom Domain Email",
        password_label="Proton SMTP Token",
        password_short_label="SMTP Token",
        help_link_text="SMTP Token guide ↗",
        help_url="https://proton.me/support/smtp-submission",
        hint="Paid Proton plan with a custom domain only. Generate a token in Proton Settings → IMAP/SMTP → SMTP tokens.",
        wizard_hint="Paid Proton custom-domain plans only (smtp.protonmail.ch:587). Paste your SMTP token from Proton Settings.",
        placeholder_email="you@yourdomain.com",
        strip_password_spaces=False,
        max_attachment_bytes=SMTP_MAX_ATTACHMENT_BYTES,
    ),
)

PROVIDER_MAP: dict[str, ProviderSpec] = {spec.key: spec for spec in PROVIDERS}
PROVIDER_KEYS: tuple[str, ...] = tuple(spec.key for spec in PROVIDERS)
PROVIDER_ENV_KEYS: dict[str, tuple[str, str | None]] = {
    "gmail": ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
    "outlook": ("OUTLOOK_ADDRESS", None),
    "proton_bridge": ("PROTON_BRIDGE_ADDRESS", "PROTON_BRIDGE_PASSWORD"),
    "proton_smtp": ("PROTON_SMTP_ADDRESS", "PROTON_SMTP_PASSWORD"),
}


def get_provider_env_keys(provider: str | None) -> tuple[str, str | None]:
    """Return the dedicated (email_env_key, password_env_key_or_none) for a provider."""
    return PROVIDER_ENV_KEYS[normalize_provider(provider)]


def extract_provider_credentials(
    env_map: dict[str, str] | os._Environ[str],
    provider: str | None,
    *,
    active_provider: str | None = None,
) -> tuple[str, str]:
    """Read (email, password) strictly for the requested provider without cross-provider bleed.

    Legacy generic EMAIL_ADDRESS / EMAIL_PASSWORD keys are honored ONLY for the
    currently active provider; Gmail's keys are never copied to Outlook or Proton.
    """
    key = normalize_provider(provider)
    addr_key, pw_key = PROVIDER_ENV_KEYS[key]
    email = (env_map.get(addr_key, "") or "").strip()
    pw = (env_map.get(pw_key, "") or "") if pw_key is not None else ""

    if active_provider is not None and normalize_provider(active_provider) == key:
        if not email:
            email = (env_map.get("EMAIL_ADDRESS", "") or "").strip()
        if pw_key is not None and not pw.strip():
            pw = env_map.get("EMAIL_PASSWORD", "") or ""

    return email, pw


def normalize_provider(raw: str | None) -> str:
    key = (raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "": DEFAULT_PROVIDER,
        "google": "gmail",
        "google_workspace": "gmail",
        "microsoft": "outlook",
        "hotmail": "outlook",
        "live": "outlook",
        "office365": "outlook",
        "microsoft365": "outlook",
        "m365": "outlook",
        "proton": "proton_bridge",
        "protonmail": "proton_bridge",
        "proton_mail": "proton_bridge",
        "proton_token": "proton_smtp",
    }
    key = aliases.get(key, key)
    return key if key in PROVIDER_MAP else DEFAULT_PROVIDER


def get_provider_spec(provider: str | None) -> ProviderSpec:
    return PROVIDER_MAP[normalize_provider(provider)]


def detect_provider_from_email(address: str) -> str | None:
    """Return a known provider key for consumer domains, or None for custom domains."""
    raw = (address or "").strip().lower()
    if "@" not in raw:
        return None
    domain = raw.rsplit("@", 1)[1].strip()
    if not domain or "." not in domain:
        return None
    if domain in {"gmail.com", "googlemail.com"}:
        return "gmail"
    if (
        domain in {"msn.com", "passport.com"}
        or domain.startswith("outlook.")
        or domain.startswith("hotmail.")
        or domain.startswith("live.")
    ):
        return "outlook"
    if domain in {"proton.me", "protonmail.com", "protonmail.ch", "pm.me"}:
        return "proton_bridge"
    return None


def normalize_password(provider: str, raw: str) -> str:
    spec = get_provider_spec(provider)
    if spec.strip_password_spaces:
        return "".join((raw or "").split())
    return (raw or "").strip()


def is_placeholder_secret(value: str) -> bool:
    cleaned = "".join((value or "").split()).lower()
    if not cleaned:
        return False
    return cleaned in _PLACEHOLDER_SECRETS or (len(cleaned) >= 4 and set(cleaned) == {"x"})


def is_placeholder_sender_email(address: str) -> bool:
    return (address or "").strip().lower() in _PLACEHOLDER_EMAILS


def is_valid_client_id(value: str) -> bool:
    cleaned = (value or "").strip()
    if not cleaned or is_placeholder_secret(cleaned):
        return False
    return bool(_CLIENT_ID_REGEX.match(cleaned))


def is_valid_tenant(value: str) -> bool:
    cleaned = (value or "").strip()
    return bool(cleaned and _TENANT_REGEX.match(cleaned))


# Certificate bundles that ship with the operating system, used when Python has none
# of its own (python.org's macOS Python and apps built from it, until "Install
# Certificates.command" has been run).
_SYSTEM_CA_BUNDLES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")


def create_tls_context(cafile: str | None = None) -> ssl.SSLContext:
    """A verifying TLS context that also works when Python ships without CA certificates."""
    ctx = ssl.create_default_context(cafile=cafile)
    if cafile is None and not ctx.get_ca_certs():
        paths = ssl.get_default_verify_paths()
        has_python_certs = bool(paths.cafile) or bool(paths.capath and os.path.isdir(paths.capath) and os.listdir(paths.capath))
        if not has_python_certs:
            for bundle in _SYSTEM_CA_BUNDLES:
                if os.path.isfile(bundle):
                    ctx.load_verify_locations(cafile=bundle)
                    break
    return ctx


def is_loopback_host(host: str) -> bool:
    return (host or "").strip().lower().strip("[]") in _LOOPBACK_HOSTS


def format_auth_error(provider: str, err: Exception) -> str:
    """Return a clear, provider-specific troubleshooting message for auth failures."""
    key = normalize_provider(provider)
    code = getattr(err, "smtp_code", None) or getattr(err, "code", None)
    code_part = f" ({code})" if code else ""
    if key == "gmail":
        return (
            f"Gmail login rejected{code_part}. Turn on 2-Step Verification and use a "
            "16-character App Password (not your regular Gmail password)."
        )
    if key == "proton_bridge":
        return (
            f"Proton Mail Bridge login rejected{code_part}. Use the password shown inside "
            "Proton Mail Bridge → Mailbox details (not your main Proton password)."
        )
    if key == "proton_smtp":
        return (
            f"Proton SMTP login rejected{code_part}. Verify your custom-domain email and "
            "SMTP token under Proton Settings → IMAP/SMTP → SMTP tokens (paid plan required)."
        )
    if key == "outlook":
        detail = str(err).strip()
        if detail:
            return f"Outlook sign-in required{code_part}: {detail}"
        return f"Outlook authentication failed{code_part}. Click 'Sign in with Microsoft' in Settings."
    return f"Authentication failed{code_part}: {err}"


class SMTPSender:
    """Universal SMTP wrapper supporting SSL (465) and STARTTLS (587 / Bridge 1025)."""

    def __init__(
        self,
        email_address: str,
        password: str,
        *,
        host: str = "smtp.gmail.com",
        port: int = 465,
        security: str = "ssl",
        timeout: int = DEFAULT_SMTP_TIMEOUT_SECONDS,
        provider: str = DEFAULT_PROVIDER,
        username: str | None = None,
        ca_cert: Path | None = None,
        allow_loopback_self_signed: bool = False,
    ) -> None:
        self.email_address = email_address
        self.username = (username or email_address).strip()
        self.password = password
        self.host = host.strip()
        self.port = int(port)
        sec = (security or "ssl").strip().lower()
        if sec not in {"ssl", "starttls"}:
            raise ValueError(f"Unsupported SMTP security mode: {security!r} (expected 'ssl' or 'starttls').")
        self.security = sec
        self.timeout = timeout
        self.provider = normalize_provider(provider)
        self.ca_cert = ca_cert
        self.allow_loopback_self_signed = bool(allow_loopback_self_signed)
        self._smtp: smtplib.SMTP | None = None

    def _make_ssl_context(self, *, verify: bool = True) -> ssl.SSLContext:
        if not verify:
            if not is_loopback_host(self.host):
                raise ssl.SSLError("Refusing to disable TLS verification for a non-loopback SMTP host.")
            ctx = create_tls_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            return ctx
        if self.ca_cert is not None:
            if not self.ca_cert.is_file():
                raise FileNotFoundError(f"SMTP CA certificate file not found: {self.ca_cert}")
            return create_tls_context(cafile=str(self.ca_cert))
        return create_tls_context()

    def _open_and_login(self, context: ssl.SSLContext) -> smtplib.SMTP:
        if self.security == "ssl":
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(
                self.host,
                self.port,
                timeout=self.timeout,
                context=context,
            )
        else:
            smtp = smtplib.SMTP(
                self.host,
                self.port,
                timeout=self.timeout,
            )
            try:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            except Exception:
                try:
                    smtp.close()
                except Exception:
                    pass
                raise
        try:
            smtp.login(self.username, self.password)
        except Exception:
            try:
                smtp.quit()
            except Exception:
                try:
                    smtp.close()
                except Exception:
                    pass
            raise
        return smtp

    def connect(self) -> None:
        self.close()
        try:
            smtp = self._open_and_login(self._make_ssl_context(verify=True))
        except ssl.SSLCertVerificationError:
            # Proton Mail Bridge generates a local self-signed TLS cert on 127.0.0.1.
            # Only allow self-signed fallback on loopback when no explicit CA cert was provided.
            if self.allow_loopback_self_signed and self.ca_cert is None and is_loopback_host(self.host):
                smtp = self._open_and_login(self._make_ssl_context(verify=False))
            else:
                raise
        except ConnectionRefusedError as exc:
            if self.provider == "proton_bridge":
                raise ConnectionRefusedError(
                    f"Could not connect to Proton Mail Bridge at {self.host}:{self.port}. "
                    "Make sure the Proton Mail Bridge desktop app is open and check its SMTP port."
                ) from exc
            raise
        self._smtp = smtp

    def verify(self) -> str:
        self._ensure_connected()
        return self.email_address

    def _ensure_connected(self) -> smtplib.SMTP:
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

    def connect_and_get(self) -> smtplib.SMTP:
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

    def close(self) -> None:
        if self._smtp is not None:
            try:
                self._smtp.quit()
            except Exception:
                try:
                    self._smtp.close()
                except Exception:
                    pass
            self._smtp = None

    def __enter__(self) -> "SMTPSender":
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


# =============================================================================
# MICROSOFT OUTLOOK / HOTMAIL / M365 — OAUTH 2.0 PKCE + MICROSOFT GRAPH
# =============================================================================
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge)."""
    verifier = _b64url(secrets.token_bytes(48))
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = _b64url(digest)
    return verifier, challenge


def decode_jwt_payload(token: str) -> dict:
    """Decode the unverified JWT payload purely to extract display metadata (e.g. email)."""
    parts = (token or "").split(".")
    if len(parts) < 2:
        return {}
    payload_b64 = parts[1]
    pad = "=" * ((4 - len(payload_b64) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode((payload_b64 + pad).encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def load_outlook_token(token_path: Path) -> dict | None:
    if not token_path.is_file():
        return None
    try:
        raw = json.loads(token_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def save_outlook_token(token_path: Path, data: dict) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".outlook_tok_", suffix=".tmp", dir=str(token_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        if os.name == "posix":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, token_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def delete_outlook_token(token_path: Path) -> bool:
    if not token_path.exists():
        return False
    try:
        token_path.unlink()
        return True
    except OSError:
        return False


def get_outlook_token_status(token_path: Path, client_id: str = "") -> dict:
    data = load_outlook_token(token_path)
    if not data:
        return {
            "connected": False,
            "email": "",
            "display_name": "",
            "client_mismatch": False,
            "has_refresh": False,
            "expires_at": 0.0,
        }
    access = str(data.get("access_token", "")).strip()
    refresh = str(data.get("refresh_token", "")).strip()
    expires_at = float(data.get("expires_at", 0.0) or 0.0)
    saved_cid = str(data.get("client_id", "")).strip()
    req_cid = (client_id or "").strip()
    mismatch = bool(req_cid and saved_cid and saved_cid != req_cid)
    connected = bool((refresh or (access and expires_at > time.time() + 30)) and not mismatch)
    return {
        "connected": connected,
        "email": str(data.get("account_email", "")).strip(),
        "display_name": str(data.get("display_name", "")).strip(),
        "client_mismatch": mismatch,
        "has_refresh": bool(refresh),
        "expires_at": expires_at,
    }


def _http_post_form(url: str, form: dict[str, str], *, timeout: int = DEFAULT_HTTP_TIMEOUT_SECONDS) -> dict:
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    ctx = create_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", errors="replace")
        err_code = ""
        err_desc = raw_err.strip()
        try:
            parsed = json.loads(raw_err)
            if isinstance(parsed, dict):
                err_code = str(parsed.get("error", ""))
                err_desc = str(parsed.get("error_description", "") or err_desc)
        except json.JSONDecodeError:
            pass
        first_line = err_desc.splitlines()[0] if err_desc else f"HTTP {exc.code}"
        if exc.code in (400, 401, 403) and (
            err_code in {"invalid_grant", "interaction_required", "consent_required", "login_required", "unauthorized_client", "invalid_client"}
            or exc.code in (401, 403)
        ):
            raise EmailAuthError(
                f"{err_code or f'HTTP {exc.code}'}: {first_line}",
                provider="outlook",
                code=exc.code,
            ) from exc
        raise RuntimeError(f"Microsoft OAuth token error (HTTP {exc.code}): {first_line}") from exc


def _extract_graph_error(exc: urllib.error.HTTPError) -> tuple[str, str]:
    raw = exc.read().decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
            code = str(parsed["error"].get("code", ""))
            msg = str(parsed["error"].get("message", ""))
            return code, msg or raw.strip()
    except json.JSONDecodeError:
        pass
    return "", raw.strip() or f"HTTP {exc.code}"


def fetch_outlook_profile(access_token: str, *, timeout: int = DEFAULT_HTTP_TIMEOUT_SECONDS) -> tuple[str, str]:
    """Return (email, display_name) for the signed-in Microsoft account via Graph /me."""
    url = f"{GRAPH_BASE_URL}/me?$select=mail,userPrincipalName,displayName"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
        method="GET",
    )
    ctx = create_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as exc:
        err_code, err_msg = _extract_graph_error(exc)
        if exc.code in (401, 403):
            raise EmailAuthError(
                f"{err_code or f'HTTP {exc.code}'}: {err_msg}",
                provider="outlook",
                code=exc.code,
            ) from exc
        raise RuntimeError(f"Microsoft Graph /me failed (HTTP {exc.code}): {err_msg}") from exc

    email = str(payload.get("mail") or payload.get("userPrincipalName") or "").strip()
    name = str(payload.get("displayName") or "").strip()
    return email, name


def _render_oauth_callback_html(*, ok: bool, title: str, detail: str) -> bytes:
    accent = "#16a34a" if ok else "#dc2626"
    icon = "✓" if ok else "✕"
    page = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>OutReach — {html.escape(title)}</title>"
        "<style>"
        "body{font-family:Segoe UI,Arial,sans-serif;display:flex;align-items:center;"
        "justify-content:center;min-height:100vh;margin:0;background:#f4f6f9;color:#111827;}"
        "@media(prefers-color-scheme:dark){body{background:#0f172a;color:#f1f5f9;}"
        ".card{background:#1e293b!important;border-color:#334155!important;}}"
        ".card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:32px 36px;"
        "max-width:440px;text-align:center;box-shadow:0 8px 24px rgba(0,0,0,.08);}"
        f".badge{{width:44px;height:44px;border-radius:999px;background:{accent};color:#fff;"
        "font-size:22px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;margin-bottom:14px;}"
        "h1{font-size:19px;margin:0 0 8px;}p{font-size:14px;line-height:1.5;opacity:.85;margin:0;}"
        "</style></head><body><div class='card'>"
        f"<div class='badge'>{icon}</div>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(detail)}</p>"
        "</div></body></html>"
    )
    return page.encode("utf-8")


def run_outlook_oauth_login(
    client_id: str,
    *,
    token_path: Path,
    tenant: str = DEFAULT_OUTLOOK_TENANT,
    timeout_seconds: int = 180,
    cancel_event: threading.Event | None = None,
    open_browser: bool = True,
    on_auth_url: Callable[[str], None] | None = None,
) -> dict:
    """Interactive OAuth 2.0 PKCE browser sign-in for Outlook / Hotmail / Microsoft 365."""
    cid = (client_id or "").strip()
    if not is_valid_client_id(cid):
        raise ValueError(
            "Enter a valid Microsoft Entra App Client ID first (see 'How to get one ?' in Settings)."
        )
    ten = (tenant or DEFAULT_OUTLOOK_TENANT).strip() or DEFAULT_OUTLOOK_TENANT
    if not is_valid_tenant(ten):
        raise ValueError(f"Invalid OUTLOOK_TENANT value: {ten!r}")

    verifier, challenge = generate_pkce_pair()
    expected_state = secrets.token_urlsafe(24)
    result: dict[str, str] = {}
    done_evt = threading.Event()

    class _CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in ("", "/"):
                self.send_response(404)
                self.end_headers()
                return
            params = urllib.parse.parse_qs(parsed.query)
            got_state = (params.get("state") or [""])[0]
            if not hmac.compare_digest(got_state, expected_state):
                body = _render_oauth_callback_html(
                    ok=False,
                    title="Invalid Sign-In State",
                    detail="The browser callback state did not match. Please close this tab and try again in OutReach.",
                )
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if "error" in params:
                err_code = (params.get("error") or ["access_denied"])[0]
                err_desc = (params.get("error_description") or [err_code])[0]
                result["error"] = f"{err_code}: {err_desc}"
                body = _render_oauth_callback_html(
                    ok=False,
                    title="Sign-In Cancelled",
                    detail=f"{err_desc} You can close this tab and return to OutReach.",
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                done_evt.set()
                return

            code = (params.get("code") or [""])[0]
            if not code:
                body = _render_oauth_callback_html(
                    ok=False,
                    title="Missing Authorization Code",
                    detail="Microsoft did not return an authorization code. Please close this tab and try again.",
                )
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            result["code"] = code
            body = _render_oauth_callback_html(
                ok=True,
                title="Connected to OutReach",
                detail="Microsoft sign-in succeeded. You can close this tab and return to OutReach.",
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done_evt.set()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _CallbackHandler)
    server.timeout = 0.25
    try:
        port = server.server_address[1]
        redirect_uri = f"http://localhost:{port}"
        query = urllib.parse.urlencode(
            {
                "client_id": cid,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "response_mode": "query",
                "scope": " ".join(OUTLOOK_SCOPES),
                "state": expected_state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        auth_url = f"{MS_AUTH_BASE_URL}/{urllib.parse.quote(ten)}/oauth2/v2.0/authorize?{query}"
        if on_auth_url is not None:
            on_auth_url(auth_url)
        if open_browser:
            webbrowser.open(auth_url)

        deadline = time.monotonic() + max(10, int(timeout_seconds))
        while not done_evt.is_set():
            if cancel_event is not None and cancel_event.is_set():
                raise EmailAuthError("Microsoft sign-in was cancelled.", provider="outlook")
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Timed out waiting for Microsoft browser sign-in. Please click 'Sign in with Microsoft' again."
                )
            server.handle_request()
    finally:
        server.server_close()

    if "error" in result:
        raise EmailAuthError(result["error"], provider="outlook")

    token_url = f"{MS_AUTH_BASE_URL}/{urllib.parse.quote(ten)}/oauth2/v2.0/token"
    tok_resp = _http_post_form(
        token_url,
        {
            "client_id": cid,
            "grant_type": "authorization_code",
            "code": result["code"],
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
            "scope": " ".join(OUTLOOK_SCOPES),
        },
    )
    access_token = str(tok_resp.get("access_token", "")).strip()
    if not access_token:
        raise EmailAuthError("Microsoft did not return an access token.", provider="outlook")

    expires_in = int(tok_resp.get("expires_in", 3600) or 3600)
    id_claims = decode_jwt_payload(str(tok_resp.get("id_token", "")))
    email = str(id_claims.get("email") or id_claims.get("preferred_username") or "").strip()
    display_name = str(id_claims.get("name") or "").strip()
    try:
        g_email, g_name = fetch_outlook_profile(access_token)
        if g_email:
            email = g_email
        if g_name:
            display_name = g_name
    except Exception:
        pass

    record = {
        "client_id": cid,
        "tenant": ten,
        "account_email": email,
        "display_name": display_name,
        "access_token": access_token,
        "refresh_token": str(tok_resp.get("refresh_token", "")).strip(),
        "scope": str(tok_resp.get("scope", " ".join(OUTLOOK_SCOPES))),
        "expires_at": time.time() + max(60, expires_in),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    save_outlook_token(token_path, record)
    return record


def outlook_token_can_read_mail(token_data: dict | None) -> bool | None:
    """Whether a saved sign-in allows checking for replies: True, False, or None if unknown."""
    scope = str((token_data or {}).get("scope", "")).lower()
    if not scope:
        return None
    granted = {item.rsplit("/", 1)[-1] for item in scope.split()}
    return bool(granted & {"mail.readbasic", "mail.read", "mail.readwrite"})


def _refresh_scopes(token_data: dict) -> tuple[str, ...]:
    # Only ask for what the user already agreed to: asking a refresh for a new
    # permission fails, which would stop people who signed in before reply
    # checking existed from sending at all.
    return OUTLOOK_SCOPES if outlook_token_can_read_mail(token_data) else OUTLOOK_SEND_SCOPES


def refresh_outlook_token(
    token_data: dict,
    *,
    client_id: str,
    tenant: str = DEFAULT_OUTLOOK_TENANT,
    token_path: Path | None = None,
) -> dict:
    refresh_tok = str(token_data.get("refresh_token", "")).strip()
    if not refresh_tok:
        raise EmailAuthError(
            "Saved Outlook session expired and has no refresh token. Click 'Sign in with Microsoft' again.",
            provider="outlook",
        )
    cid = (client_id or str(token_data.get("client_id", ""))).strip()
    ten = (tenant or str(token_data.get("tenant", "")) or DEFAULT_OUTLOOK_TENANT).strip()
    if not is_valid_client_id(cid):
        raise EmailAuthError("Missing or invalid Outlook Client ID.", provider="outlook")
    if not is_valid_tenant(ten):
        raise EmailAuthError(f"Invalid Outlook tenant: {ten!r}", provider="outlook")

    token_url = f"{MS_AUTH_BASE_URL}/{urllib.parse.quote(ten)}/oauth2/v2.0/token"
    tok_resp = _http_post_form(
        token_url,
        {
            "client_id": cid,
            "grant_type": "refresh_token",
            "refresh_token": refresh_tok,
            "scope": " ".join(_refresh_scopes(token_data)),
        },
    )
    access_token = str(tok_resp.get("access_token", "")).strip()
    if not access_token:
        raise EmailAuthError("Microsoft token refresh did not return an access token.", provider="outlook")

    expires_in = int(tok_resp.get("expires_in", 3600) or 3600)
    updated = dict(token_data)
    updated["client_id"] = cid
    updated["tenant"] = ten
    updated["access_token"] = access_token
    if tok_resp.get("refresh_token"):
        updated["refresh_token"] = str(tok_resp["refresh_token"]).strip()
    if tok_resp.get("scope"):
        updated["scope"] = str(tok_resp["scope"])
    updated["expires_at"] = time.time() + max(60, expires_in)
    updated["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if token_path is not None:
        save_outlook_token(token_path, updated)
    return updated


def _header_recipients(msg: EmailMessage, header_name: str) -> list[dict]:
    values = msg.get_all(header_name, [])
    parsed = getaddresses(values)
    out: list[dict] = []
    for disp, addr in parsed:
        clean_addr = (addr or "").strip()
        if not clean_addr:
            continue
        entry: dict[str, str] = {"address": clean_addr}
        clean_disp = (disp or "").strip()
        if clean_disp:
            entry["name"] = clean_disp
        out.append({"emailAddress": entry})
    return out


def email_message_to_graph_payload(msg: EmailMessage, *, save_to_sent_items: bool = True) -> dict:
    """Convert a standard EmailMessage into a Microsoft Graph /me/sendMail JSON body."""
    to_list = _header_recipients(msg, "To")
    if not to_list:
        raise ValueError("Email message has no 'To' recipient.")

    html_part = msg.get_body(preferencelist=("html",))
    plain_part = msg.get_body(preferencelist=("plain",))
    if html_part is not None:
        body_obj = {"contentType": "HTML", "content": str(html_part.get_content())}
    elif plain_part is not None:
        body_obj = {"contentType": "Text", "content": str(plain_part.get_content())}
    else:
        raw_content = msg.get_content() if not msg.is_multipart() else ""
        body_obj = {"contentType": "Text", "content": str(raw_content)}

    attachments: list[dict] = []
    total_attach_bytes = 0
    for part in msg.iter_attachments():
        raw_bytes = part.get_payload(decode=True) or b""
        total_attach_bytes += len(raw_bytes)
        if total_attach_bytes > OUTLOOK_MAX_ATTACHMENT_BYTES:
            mb = total_attach_bytes / (1024 * 1024)
            limit_mb = OUTLOOK_MAX_ATTACHMENT_BYTES / (1024 * 1024)
            raise ValueError(
                f"Attachment is {mb:.1f} MB, which exceeds Outlook Graph direct send limit ({limit_mb:.0f} MB). "
                "Please compress your PDF resume under 3 MB."
            )
        attachments.append(
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": part.get_filename() or "attachment.pdf",
                "contentType": part.get_content_type() or "application/octet-stream",
                "contentBytes": base64.b64encode(raw_bytes).decode("ascii"),
            }
        )

    message_obj: dict[str, object] = {
        "subject": str(msg.get("Subject", "")),
        "body": body_obj,
        "toRecipients": to_list,
    }
    cc_list = _header_recipients(msg, "Cc")
    bcc_list = _header_recipients(msg, "Bcc")
    reply_to = _header_recipients(msg, "Reply-To")
    if cc_list:
        message_obj["ccRecipients"] = cc_list
    if bcc_list:
        message_obj["bccRecipients"] = bcc_list
    if reply_to:
        message_obj["replyTo"] = reply_to
    if attachments:
        message_obj["attachments"] = attachments

    return {
        "message": message_obj,
        "saveToSentItems": bool(save_to_sent_items),
    }


class OutlookGraphSender:
    """Sends EmailMessage objects through Microsoft Graph /v1.0/me/sendMail."""

    def __init__(
        self,
        *,
        client_id: str,
        token_path: Path,
        tenant: str = DEFAULT_OUTLOOK_TENANT,
        email_address: str = "",
        timeout: int = DEFAULT_HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self.client_id = (client_id or "").strip()
        self.token_path = token_path
        self.tenant = (tenant or DEFAULT_OUTLOOK_TENANT).strip() or DEFAULT_OUTLOOK_TENANT
        self.email_address = (email_address or "").strip()
        self.timeout = timeout
        self._token_data: dict | None = None

    def _ensure_token(self, *, force_refresh: bool = False) -> str:
        if self._token_data is None:
            data = load_outlook_token(self.token_path)
            if not data:
                raise EmailAuthError(
                    "Not signed in to Outlook yet. Click 'Sign in with Microsoft' in Settings (or run --outlook-login).",
                    provider="outlook",
                )
            saved_cid = str(data.get("client_id", "")).strip()
            if self.client_id and saved_cid and saved_cid != self.client_id:
                raise EmailAuthError(
                    "Your Outlook Client ID changed since you last signed in. Click 'Sign in with Microsoft' again.",
                    provider="outlook",
                )
            self._token_data = data

        expires_at = float(self._token_data.get("expires_at", 0.0) or 0.0)
        access = str(self._token_data.get("access_token", "")).strip()
        if force_refresh or not access or expires_at < time.time() + 120:
            self._token_data = refresh_outlook_token(
                self._token_data,
                client_id=self.client_id,
                tenant=self.tenant,
                token_path=self.token_path,
            )
            access = str(self._token_data.get("access_token", "")).strip()
        if not self.email_address and self._token_data.get("account_email"):
            self.email_address = str(self._token_data["account_email"]).strip()
        return access

    def connect(self) -> None:
        self._ensure_token(force_refresh=False)

    def access_token(self, force_refresh: bool = False) -> str:
        """A current Graph access token, refreshed if needed."""
        return self._ensure_token(force_refresh=force_refresh)

    def can_read_mail(self) -> bool | None:
        """Whether this sign-in allows checking for replies (None if the saved token doesn't say)."""
        self._ensure_token(force_refresh=False)
        return outlook_token_can_read_mail(self._token_data)

    def verify(self) -> str:
        token = self._ensure_token(force_refresh=False)
        try:
            email, name = fetch_outlook_profile(token, timeout=self.timeout)
        except EmailAuthError as exc:
            if exc.code == 401 and self._token_data and self._token_data.get("refresh_token"):
                token = self._ensure_token(force_refresh=True)
                email, name = fetch_outlook_profile(token, timeout=self.timeout)
            else:
                raise
        if self._token_data is not None and (email or name):
            changed = False
            if email and self._token_data.get("account_email") != email:
                self._token_data["account_email"] = email
                changed = True
            if name and self._token_data.get("display_name") != name:
                self._token_data["display_name"] = name
                changed = True
            if changed:
                try:
                    save_outlook_token(self.token_path, self._token_data)
                except OSError:
                    pass
        if email:
            self.email_address = email
        return self.email_address or "Outlook account"

    def _post_send_mail(self, payload_bytes: bytes, access_token: str) -> None:
        url = f"{GRAPH_BASE_URL}/me/sendMail"
        req = urllib.request.Request(
            url,
            data=payload_bytes,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        ctx = create_tls_context()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            err_code, err_msg = _extract_graph_error(exc)
            if exc.code == 429:
                retry = exc.headers.get("Retry-After", "")
                wait_hint = f" Wait ~{retry}s and retry." if retry else " Increase your delay and retry."
                raise RuntimeError(f"Microsoft Graph rate limit reached (429).{wait_hint}") from exc
            if exc.code in (401, 403):
                raise EmailAuthError(
                    f"{err_code or f'HTTP {exc.code}'}: {err_msg}",
                    provider="outlook",
                    code=exc.code,
                ) from exc
            raise RuntimeError(f"Outlook sendMail error (HTTP {exc.code}): {err_msg}") from exc

    def send(self, msg: EmailMessage) -> None:
        payload = email_message_to_graph_payload(msg, save_to_sent_items=True)
        payload_bytes = json.dumps(payload).encode("utf-8")
        token = self._ensure_token(force_refresh=False)
        try:
            self._post_send_mail(payload_bytes, token)
        except EmailAuthError as exc:
            if exc.code == 401 and self._token_data and self._token_data.get("refresh_token"):
                token = self._ensure_token(force_refresh=True)
                self._post_send_mail(payload_bytes, token)
            else:
                raise

    def close(self) -> None:
        pass

    def __enter__(self) -> "OutlookGraphSender":
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
