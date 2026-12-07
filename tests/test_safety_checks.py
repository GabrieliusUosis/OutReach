"""Pre-send safety checks: typos, forgotten placeholders, attachment wording."""

import unittest

import send_emails as core


class EmailAddressTests(unittest.TestCase):
    def test_valid_and_invalid_addresses(self):
        self.assertTrue(core.is_valid_email("jo.taylor@acme.co.uk"))
        for bad in ("", "no-at-sign", "a@b", "two@@x.com", "a b@x.com", "a@x.com\nBcc: y@z.com"):
            with self.subTest(bad=bad):
                self.assertFalse(core.is_valid_email(bad))

    def test_domain_typos_suggest_a_fix(self):
        cases = {
            "sam@gamil.com": "sam@gmail.com",
            "sam@outlok.com": "sam@outlook.com",
            "sam@protonmial.com": "sam@protonmail.com",
            "sam@acme.con": "sam@acme.com",
            "sam@acme.co.u": "sam@acme.co.uk",
        }
        for address, fix in cases.items():
            with self.subTest(address=address):
                warning = core.check_email_typo(address)
                self.assertIsNotNone(warning)
                self.assertIn(fix, warning)

    def test_structural_problems(self):
        for address in ("sam..lee@acme.com", ".sam@acme.com", "sam@acme.com.", "sam @acme.com"):
            with self.subTest(address=address):
                self.assertIsNotNone(core.check_email_typo(address))

    def test_normal_addresses_pass(self):
        for address in ("sam@gmail.com", "sam.lee@acme.co.uk", "hr@startup.io"):
            with self.subTest(address=address):
                self.assertIsNone(core.check_email_typo(address))

    def test_example_domains_are_placeholders(self):
        self.assertTrue(core.is_placeholder_email("jordan@example.com"))
        self.assertFalse(core.is_placeholder_email("jordan@acme.com"))


class PlaceholderGuardTests(unittest.TestCase):
    def test_catches_forgotten_draft_markers(self):
        hits = core.find_unfilled_placeholders("Role at [Company]", "Hi <insert name>, TODO add link {fist_name}")
        self.assertEqual(hits, ["[Company]", "<insert name>", "TODO", "{fist_name}"])

    def test_ignores_variations_urls_footnotes_and_test_prefix(self):
        hits = core.find_unfilled_placeholders(
            "[TEST] Hello",
            "[[Hi|Hello]] see https://example.com/a[1] and note [2] <br> me@x.com",
        )
        self.assertEqual(hits, [])

    def test_template_vars_allowed_when_asked(self):
        self.assertEqual(core.find_unfilled_placeholders("Hi", "{first_name}", allow_template_vars=True), [])


class AttachmentWordingTests(unittest.TestCase):
    def test_detects_attachment_mentions(self):
        for text in ("I've attached my CV", "Please see my résumé", "find my CV attached", "CV enclosed"):
            with self.subTest(text=text):
                self.assertTrue(core.mentions_attachment("", text))

    def test_ignores_unrelated_text(self):
        self.assertFalse(core.mentions_attachment("Internship enquiry", "I'd love to chat about the role."))


class TitleMatchTests(unittest.TestCase):
    def test_founder_and_engineering_leaders(self):
        for title in ("Co-Founder & CTO", "Founder", "VP of Engineering", "Head of Software Engineering", "CEO"):
            with self.subTest(title=title):
                self.assertTrue(core.is_founder_or_eng_title(title))

    def test_recruiters_and_lookalikes(self):
        for title in ("Campus Recruiter", "Director of Talent", "Executive Assistant to the CEO", ""):
            with self.subTest(title=title):
                self.assertFalse(core.is_founder_or_eng_title(title))


class CvWordingTests(unittest.TestCase):
    def test_swap_resume_and_cv(self):
        self.assertEqual(core.swap_resume_cv("My resume and résumés", to_cv=True), "My CV and CVs")
        self.assertEqual(core.swap_resume_cv("My CV and CVs", to_cv=False), "My resume and resumes")


if __name__ == "__main__":
    unittest.main()
