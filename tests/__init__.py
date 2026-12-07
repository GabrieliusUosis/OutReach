"""Tests never read or write the real system keychain; keychain tests use a fake one."""

import os

os.environ["OUTREACH_KEYCHAIN"] = "off"
