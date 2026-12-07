"""The "Check for updates" logic: version parsing and reading GitHub's answer (no network)."""

import re
import unittest
from pathlib import Path

import update_check
from update_check import RELEASES_PAGE, UpdateCheckError, UpdateInfo, check_for_update, parse_version
from version import __version__

ROOT = Path(__file__).resolve().parent.parent


class ParseVersionTests(unittest.TestCase):
    def test_accepts_tags_and_plain_versions(self):
        self.assertEqual(parse_version("v1.2.0"), (1, 2, 0))
        self.assertEqual(parse_version("1.10.3"), (1, 10, 3))
        self.assertEqual(parse_version(" v2.0 "), (2, 0, 0))

    def test_rejects_prereleases_and_junk(self):
        for text in ("", "latest", "v1.2.0-beta", "1.2.0rc1", "v1", None):
            with self.subTest(text=text):
                self.assertIsNone(parse_version(text))

    def test_compares_numerically_not_alphabetically(self):
        self.assertTrue(UpdateInfo("1.9.0", "1.10.0", RELEASES_PAGE).is_newer)
        self.assertFalse(UpdateInfo("1.10.0", "1.9.0", RELEASES_PAGE).is_newer)
        self.assertFalse(UpdateInfo("1.2.0", "1.2", RELEASES_PAGE).is_newer)
        self.assertFalse(UpdateInfo("1.2.0", "junk", RELEASES_PAGE).is_newer)


class CheckForUpdateTests(unittest.TestCase):
    def test_newer_release(self):
        url = "https://github.com/GabrieliusUosis/OutReach/releases/tag/v1.3.0"
        info = check_for_update("1.2.0", fetch=lambda: {"tag_name": "v1.3.0", "html_url": url})
        self.assertEqual((info.current, info.latest, info.url), ("1.2.0", "1.3.0", url))
        self.assertTrue(info.is_newer)

    def test_same_release(self):
        info = check_for_update("1.2.0", fetch=lambda: {"tag_name": "v1.2.0", "html_url": RELEASES_PAGE})
        self.assertFalse(info.is_newer)

    def test_unexpected_tag_is_an_error(self):
        with self.assertRaises(UpdateCheckError):
            check_for_update("1.2.0", fetch=lambda: {"tag_name": "nightly"})
        with self.assertRaises(UpdateCheckError):
            check_for_update("1.2.0", fetch=lambda: {})

    def test_only_links_to_github(self):
        info = check_for_update("1.2.0", fetch=lambda: {"tag_name": "v1.3.0", "html_url": "https://example.com/evil"})
        self.assertEqual(info.url, RELEASES_PAGE)

    def test_network_failure_becomes_a_friendly_error(self):
        def boom(*_args, **_kwargs):
            raise OSError("no route to host")

        original = update_check.urllib.request.urlopen
        update_check.urllib.request.urlopen = boom
        try:
            with self.assertRaises(UpdateCheckError) as ctx:
                update_check._fetch_latest_release()
        finally:
            update_check.urllib.request.urlopen = original
        self.assertIn("Couldn't reach GitHub", str(ctx.exception))


class VersionFileTests(unittest.TestCase):
    def test_version_is_a_plain_release_number(self):
        self.assertIsNotNone(parse_version(__version__))
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_mac_bundle_reads_version_py(self):
        spec = (ROOT / "OutReach.spec").read_text(encoding="utf-8")
        self.assertIn("from version import __version__", spec)
        self.assertIsNone(re.search(r"CFBundleShortVersionString['\"]\s*:\s*['\"]\d", spec))


if __name__ == "__main__":
    unittest.main()
