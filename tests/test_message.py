"""The email that actually gets sent: headers, plain + HTML parts, PDF attachment."""

import unittest

import send_emails as core


class BuildMessageTests(unittest.TestCase):
    def build(self, **overrides):
        args = dict(
            gmail_address="sam@gmail.com",
            sender_name="Sam Student",
            recipient_email="amie@acme.com",
            subject="Internships at Acme",
            body="Hi Amie,\n\nMy site: https://sam.dev.\n<b>not html</b>\n",
            resume_bytes=b"%PDF-1.4 fake",
            resume_filename="Sam_CV.pdf",
        )
        args.update(overrides)
        return core.build_message(**args)

    def test_headers(self):
        msg = self.build()
        self.assertEqual(msg["From"], "Sam Student <sam@gmail.com>")
        self.assertEqual(msg["To"], "amie@acme.com")
        self.assertEqual(msg["Subject"], "Internships at Acme")
        self.assertIsNotNone(msg["Date"])
        self.assertIsNone(msg["Message-ID"], "the provider should assign its own Message-ID")

    def test_plain_html_and_pdf_parts(self):
        msg = self.build()
        self.assertEqual(msg.get_content_type(), "multipart/mixed")
        body = msg.get_body(preferencelist=("plain",))
        self.assertEqual(body.get_content(), "Hi Amie,\n\nMy site: https://sam.dev.\n<b>not html</b>\n")
        html = msg.get_body(preferencelist=("html",)).get_content()
        self.assertIn('<a href="https://sam.dev">https://sam.dev</a>.', html)
        self.assertIn("&lt;b&gt;not html&lt;/b&gt;", html)
        attachments = list(msg.iter_attachments())
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0].get_filename(), "Sam_CV.pdf")
        self.assertEqual(attachments[0].get_content_type(), "application/pdf")
        self.assertEqual(attachments[0].get_content(), b"%PDF-1.4 fake")

    def test_plain_only_without_attachment(self):
        msg = self.build(resume_bytes=None, resume_filename=None, include_html=False)
        self.assertEqual(msg.get_content_type(), "text/plain")

    def test_no_sender_name(self):
        self.assertEqual(self.build(sender_name="")["From"], "sam@gmail.com")


class HtmlBodyTests(unittest.TestCase):
    def test_blank_lines_and_no_forced_colours(self):
        html = core.plain_text_to_gmail_html("One\n\nTwo")
        self.assertIn("<div>One</div><div><br></div><div>Two</div>", html)
        self.assertNotIn("color:", html)


class SignatureTests(unittest.TestCase):
    def test_links_get_https(self):
        sig = core.format_signature("Sam", github="github.com/sam", linkedin="", portfolio="https://sam.dev")
        self.assertEqual(sig, "Sam\nGitHub: https://github.com/sam\nPortfolio: https://sam.dev")

    def test_default_name(self):
        self.assertEqual(core.format_signature(""), "Your Name")


if __name__ == "__main__":
    unittest.main()
