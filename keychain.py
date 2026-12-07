"""Email passwords in the system keychain instead of plain text in .env.

- macOS: the login Keychain, through the built-in `security` command.
- Windows: Credential Manager, through advapi32 (ctypes, no extra packages).
- Linux: the Secret Service (GNOME Keyring, KWallet), through `secret-tool` when it's installed.

Each password is saved under the service "OutReach" with its .env key as the account name
(e.g. GMAIL_APP_PASSWORD). Where no keychain is available, passwords stay in .env as before.
Set OUTREACH_KEYCHAIN=off in the environment to always use .env.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

SERVICE = "OutReach"
TIMEOUT_SECONDS = 15
_HEX_PREFIX = "hex:"


class KeychainError(Exception):
    """The keychain is there but refused or failed: keep the password in .env instead."""


def _encode(secret: str) -> str:
    """Printable ASCII is stored as typed; anything else as hex, which every backend reads back unchanged."""
    if all(" " <= ch <= "~" for ch in secret) and not secret.startswith(_HEX_PREFIX):
        return secret
    return _HEX_PREFIX + secret.encode("utf-8").hex()


def _decode(stored: str) -> str:
    if stored.startswith(_HEX_PREFIX):
        try:
            return bytes.fromhex(stored[len(_HEX_PREFIX):]).decode("utf-8")
        except ValueError:
            return stored
    return stored


def _run(args: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as exc:
        raise KeychainError(str(exc)) from exc


class MacKeychain:
    name = "your Mac's Keychain"
    tool = "/usr/bin/security"
    not_found = 44  # errSecItemNotFound, as the security command's exit status

    def __init__(self, service: str = SERVICE) -> None:
        self.service = service

    def get(self, account: str) -> str | None:
        result = _run([self.tool, "find-generic-password", "-s", self.service, "-a", account, "-w"])
        if result.returncode == self.not_found:
            return None
        if result.returncode != 0:
            raise KeychainError(result.stderr.strip() or f"security exited with {result.returncode}")
        return _decode(result.stdout.rstrip("\n"))

    def set(self, account: str, secret: str) -> None:
        def quote(text: str) -> str:
            return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

        # Sent on stdin (interactive mode) so the password never appears in the process list.
        command = (
            f"add-generic-password -U -s {quote(self.service)} -a {quote(account)} "
            f"-l {quote(f'{self.service} {account}')} -w {quote(_encode(secret))}\n"
        )
        result = _run([self.tool, "-i"], stdin=command)
        problem = (result.stderr or result.stdout).strip()
        if result.returncode != 0 or problem:
            raise KeychainError(problem or f"security exited with {result.returncode}")

    def delete(self, account: str) -> None:
        result = _run([self.tool, "delete-generic-password", "-s", self.service, "-a", account])
        if result.returncode not in (0, self.not_found):
            raise KeychainError(result.stderr.strip() or f"security exited with {result.returncode}")


class LinuxSecretService:
    name = "your system keyring"

    def __init__(self, tool: str, service: str = SERVICE) -> None:
        self.tool = tool
        self.service = service

    def _attrs(self, account: str) -> list[str]:
        return ["service", self.service, "account", account]

    def get(self, account: str) -> str | None:
        result = _run([self.tool, "lookup", *self._attrs(account)])
        if result.returncode != 0:
            if result.stderr.strip():  # no keyring running, locked, etc.
                raise KeychainError(result.stderr.strip())
            return None  # nothing saved under that name
        return _decode(result.stdout.rstrip("\n")) if result.stdout else None

    def set(self, account: str, secret: str) -> None:
        result = _run([self.tool, "store", f"--label={self.service} {account}", *self._attrs(account)], stdin=_encode(secret))
        if result.returncode != 0:
            raise KeychainError(result.stderr.strip() or f"secret-tool exited with {result.returncode}")

    def delete(self, account: str) -> None:
        result = _run([self.tool, "clear", *self._attrs(account)])
        if result.returncode != 0 and result.stderr.strip():
            raise KeychainError(result.stderr.strip())


class WindowsCredentialManager:
    name = "Windows Credential Manager"
    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2
    ERROR_NOT_FOUND = 1168

    def __init__(self, service: str = SERVICE) -> None:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        self._read = advapi32.CredReadW
        self._read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
        self._read.restype = wintypes.BOOL
        self._write = advapi32.CredWriteW
        self._write.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
        self._write.restype = wintypes.BOOL
        self._delete = advapi32.CredDeleteW
        self._delete.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._delete.restype = wintypes.BOOL
        self._free = advapi32.CredFree
        self._free.argtypes = [ctypes.c_void_p]
        self._free.restype = None
        self._ctypes = ctypes
        self._credential = CREDENTIALW
        self.service = service

    def _target(self, account: str) -> str:
        return f"{self.service}/{account}"

    def _fail(self, what: str) -> KeychainError:
        code = self._ctypes.get_last_error()
        return KeychainError(f"{what} failed: {self._ctypes.FormatError(code).strip()} (error {code})")

    def get(self, account: str) -> str | None:
        ctypes = self._ctypes
        found = ctypes.POINTER(self._credential)()
        if not self._read(self._target(account), self.CRED_TYPE_GENERIC, 0, ctypes.byref(found)):
            if ctypes.get_last_error() == self.ERROR_NOT_FOUND:
                return None
            raise self._fail("Reading the password")
        try:
            cred = found.contents
            data = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        finally:
            self._free(found)
        return _decode(data.decode("utf-8", errors="replace"))

    def set(self, account: str, secret: str) -> None:
        ctypes = self._ctypes
        blob = _encode(secret).encode("utf-8")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self._credential()
        cred.Type = self.CRED_TYPE_GENERIC
        cred.TargetName = self._target(account)
        cred.Comment = f"{self.service} email password"
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = account
        if not self._write(ctypes.byref(cred), 0):
            raise self._fail("Saving the password")

    def delete(self, account: str) -> None:
        if not self._delete(self._target(account), self.CRED_TYPE_GENERIC, 0):
            if self._ctypes.get_last_error() != self.ERROR_NOT_FOUND:
                raise self._fail("Removing the password")


def system_keychain(service: str = SERVICE):
    """The keychain for this computer, or None if there isn't one (or OUTREACH_KEYCHAIN=off)."""
    if os.environ.get("OUTREACH_KEYCHAIN", "").strip().lower() in ("off", "0", "false", "no"):
        return None
    try:
        if sys.platform == "darwin" and os.path.exists(MacKeychain.tool):
            return MacKeychain(service)
        if sys.platform == "win32":
            return WindowsCredentialManager(service)
        tool = shutil.which("secret-tool")
        if tool:
            return LinuxSecretService(tool, service)
    except (OSError, AttributeError):
        return None
    return None


def fill_missing(env_map, keys, store) -> list[str]:
    """Put saved passwords into env_map for any of `keys` that's empty there. Returns the keys filled.

    A password typed into .env by hand wins over the keychain. Keychain errors are ignored here:
    the password then just looks missing, and the usual "password is missing" message shows.
    """
    filled = []
    if store is None:
        return filled
    for key in keys:
        if (env_map.get(key) or "").strip():
            continue
        try:
            secret = store.get(key)
        except KeychainError:
            break  # a broken keychain can be slow to fail: don't wait on it once per password
        if secret:
            env_map[key] = secret
            filled.append(key)
    return filled
