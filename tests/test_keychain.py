"""Email passwords in the system keychain (macOS Keychain, Windows Credential Manager, Linux Secret Service)."""

import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import keychain
import send_emails as core

PASSWORD_KEYS = ("GMAIL_APP_PASSWORD", "PROTON_BRIDGE_PASSWORD", "PROTON_SMTP_PASSWORD", "EMAIL_PASSWORD")


class FakeKeychain:
    """An in-memory stand-in, so tests never touch the real keychain."""

    name = "the test keychain"

    def __init__(self, saved=None, fail=False):
        self.saved = dict(saved or {})
        self.fail = fail
        self.calls = []

    def get(self, account):
        self.calls.append(("get", account))
        if self.fail:
            raise keychain.KeychainError("locked")
        return self.saved.get(account)

    def set(self, account, secret):
        self.calls.append(("set", account))
        if self.fail:
            raise keychain.KeychainError("locked")
        self.saved[account] = secret

    def delete(self, account):
        self.calls.append(("delete", account))
        if self.fail:
            raise keychain.KeychainError("locked")
        self.saved.pop(account, None)


def done(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class EncodingTests(unittest.TestCase):
    def test_round_trip(self):
        for secret in ("abcdefghijklmnop", 'a b"c\\d $x!', "tab\there", "café", "hex:looks-encoded", ""):
            with self.subTest(secret=secret):
                self.assertEqual(keychain._decode(keychain._encode(secret)), secret)
        self.assertEqual(keychain._encode("abcd efgh ijkl mnop"), "abcd efgh ijkl mnop")  # readable in Keychain Access
        self.assertTrue(keychain._encode("café").startswith("hex:"))
        self.assertEqual(keychain._decode("hex:not hex"), "hex:not hex")


class FillMissingTests(unittest.TestCase):
    def test_only_blank_keys_are_filled(self):
        store = FakeKeychain({"GMAIL_APP_PASSWORD": "from-keychain", "PROTON_SMTP_PASSWORD": "token"})
        env = {"GMAIL_APP_PASSWORD": "", "PROTON_SMTP_PASSWORD": "typed-in-env"}
        filled = keychain.fill_missing(env, ["GMAIL_APP_PASSWORD", "PROTON_SMTP_PASSWORD", "PROTON_BRIDGE_PASSWORD"], store)
        self.assertEqual(filled, ["GMAIL_APP_PASSWORD"])
        self.assertEqual(env["GMAIL_APP_PASSWORD"], "from-keychain")
        self.assertEqual(env["PROTON_SMTP_PASSWORD"], "typed-in-env")  # .env wins
        self.assertNotIn("PROTON_BRIDGE_PASSWORD", env)

    def test_no_keychain_or_a_failing_one(self):
        env = {}
        self.assertEqual(keychain.fill_missing(env, ["GMAIL_APP_PASSWORD"], None), [])
        broken = FakeKeychain(fail=True)
        self.assertEqual(keychain.fill_missing(env, ["GMAIL_APP_PASSWORD", "PROTON_SMTP_PASSWORD"], broken), [])
        self.assertEqual(env, {})
        self.assertEqual(broken.calls, [("get", "GMAIL_APP_PASSWORD")])  # gives up after the first failure

    def test_can_be_turned_off(self):
        with mock.patch.dict(os.environ, {"OUTREACH_KEYCHAIN": "off"}):
            self.assertIsNone(keychain.system_keychain())


class MacKeychainTests(unittest.TestCase):
    def test_password_goes_on_stdin_not_the_command_line(self):
        store = keychain.MacKeychain()
        with mock.patch("keychain.subprocess.run", return_value=done()) as run:
            store.set("GMAIL_APP_PASSWORD", 'pa"ss\\word')
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["/usr/bin/security", "-i"])
        self.assertNotIn("pa", " ".join(args[0]))
        self.assertIn('-w "pa\\"ss\\\\word"', kwargs["input"])
        self.assertIn('-s "OutReach" -a "GMAIL_APP_PASSWORD"', kwargs["input"])

    def test_get_delete_and_errors(self):
        store = keychain.MacKeychain()
        with mock.patch("keychain.subprocess.run", return_value=done(stdout="abcd efgh\n")):
            self.assertEqual(store.get("GMAIL_APP_PASSWORD"), "abcd efgh")
        with mock.patch("keychain.subprocess.run", return_value=done(44, stderr="could not be found")):
            self.assertIsNone(store.get("GMAIL_APP_PASSWORD"))
            store.delete("GMAIL_APP_PASSWORD")  # already gone: fine
        with mock.patch("keychain.subprocess.run", return_value=done(51, stderr="User interaction is not allowed.")):
            with self.assertRaisesRegex(keychain.KeychainError, "not allowed"):
                store.get("GMAIL_APP_PASSWORD")
        with mock.patch("keychain.subprocess.run", return_value=done(0, stderr="security: SecKeychainItemCreateFromContent: locked")):
            with self.assertRaises(keychain.KeychainError):
                store.set("GMAIL_APP_PASSWORD", "x")
        with mock.patch("keychain.subprocess.run", side_effect=subprocess.TimeoutExpired("security", 15)):
            with self.assertRaises(keychain.KeychainError):
                store.get("GMAIL_APP_PASSWORD")


class LinuxSecretServiceTests(unittest.TestCase):
    def test_store_lookup_clear(self):
        store = keychain.LinuxSecretService("/usr/bin/secret-tool")
        with mock.patch("keychain.subprocess.run", return_value=done()) as run:
            store.set("GMAIL_APP_PASSWORD", "abcd efgh")
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["/usr/bin/secret-tool", "store", "--label=OutReach GMAIL_APP_PASSWORD", "service", "OutReach", "account", "GMAIL_APP_PASSWORD"])
        self.assertEqual(kwargs["input"], "abcd efgh")
        with mock.patch("keychain.subprocess.run", return_value=done(stdout="abcd efgh")):
            self.assertEqual(store.get("GMAIL_APP_PASSWORD"), "abcd efgh")
        with mock.patch("keychain.subprocess.run", return_value=done(1)):
            self.assertIsNone(store.get("GMAIL_APP_PASSWORD"))  # nothing saved
        with mock.patch("keychain.subprocess.run", return_value=done(1, stderr="Cannot autolaunch D-Bus")):
            with self.assertRaises(keychain.KeychainError):
                store.get("GMAIL_APP_PASSWORD")
            with self.assertRaises(keychain.KeychainError):
                store.set("GMAIL_APP_PASSWORD", "x")


@unittest.skipUnless(os.environ.get("OUTREACH_KEYCHAIN_TEST") == "1", "set OUTREACH_KEYCHAIN_TEST=1 to use the real keychain")
class RealKeychainTests(unittest.TestCase):
    """Saves, reads and removes a throwaway entry under the service "OutReach-test"."""

    def test_round_trip(self):
        with mock.patch.dict(os.environ, {"OUTREACH_KEYCHAIN": "on"}):
            store = keychain.system_keychain("OutReach-test")
        if store is None:
            self.skipTest("no keychain on this machine")
        account = f"TEST_{uuid.uuid4().hex[:8]}"
        try:
            store.set(account, "first")
        except keychain.KeychainError as exc:
            if sys.platform == "win32" and "1312" in str(exc):
                self.skipTest(f"Credential Manager isn't available in this session: {exc}")
            raise
        try:
            self.assertEqual(store.get(account), "first")
            store.set(account, "café\tsecond")  # replaces it
            self.assertEqual(store.get(account), "café\tsecond")
        finally:
            store.delete(account)
        self.assertIsNone(store.get(account))
        store.delete(account)  # already gone: fine


class CommandLineTests(unittest.TestCase):
    def test_password_comes_from_the_keychain_when_env_is_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("EMAIL_PROVIDER=gmail\nGMAIL_ADDRESS=me@gmail.com\nGMAIL_APP_PASSWORD=\n", encoding="utf-8")
            args = core.parse_args(["--dry-run", "--env", str(env_file)])
            clean = {k: v for k, v in os.environ.items() if k not in PASSWORD_KEYS and not k.startswith(("GMAIL_", "EMAIL_"))}
            store = FakeKeychain({"GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"})
            with mock.patch.dict(os.environ, clean, clear=True), mock.patch("keychain.system_keychain", return_value=store):
                config = core.build_config(args, Path(tmp))
            self.assertEqual(config.gmail_app_password, "abcdefghijklmnop")  # spaces stripped as usual
            self.assertEqual(store.calls, [("get", "GMAIL_APP_PASSWORD")])

            # A password typed into .env by hand is used without asking the keychain.
            env_file.write_text("EMAIL_PROVIDER=gmail\nGMAIL_ADDRESS=me@gmail.com\nGMAIL_APP_PASSWORD=wxyzwxyzwxyzwxyz\n", encoding="utf-8")
            store.calls.clear()
            with mock.patch.dict(os.environ, clean, clear=True), mock.patch("keychain.system_keychain", return_value=store):
                config = core.build_config(args, Path(tmp))
            self.assertEqual(config.gmail_app_password, "wxyzwxyzwxyzwxyz")
            self.assertEqual(store.calls, [])


if __name__ == "__main__":
    unittest.main()
