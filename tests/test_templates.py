"""Template loading, {placeholder} filling and [[a|b]] variations."""

import random
import tempfile
import unittest
from pathlib import Path

import send_emails as core


def render(subject, body, **overrides):
    values = dict(
        greeting="Good morning",
        name="Amie Box",
        company="Acme Corp",
        role="software internships",
        sender_name="Sam Student",
        title="Campus Recruiter",
    )
    values.update(overrides)
    return core.render_email(subject, body, **values)


class RenderEmailTests(unittest.TestCase):
    def test_fills_every_placeholder(self):
        subject, body = render(
            "{role} at {company}",
            "{greeting} {first_name} ({name}, {title}),\n{signature}\n{sender_name}\n",
            signature="Sam Student\nGitHub: https://github.com/sam",
        )
        self.assertEqual(subject, "software internships at Acme Corp")
        self.assertEqual(
            body,
            "Good morning Amie (Amie Box, Campus Recruiter),\n"
            "Sam Student\nGitHub: https://github.com/sam\nSam Student\n",
        )

    def test_signature_falls_back_to_sender_name(self):
        _, body = render("Hi", "{signature}\n")
        self.assertEqual(body, "Sam Student\n")

    def test_missing_sender_name_uses_placeholder_name(self):
        _, body = render("Hi", "{sender_name}\n", sender_name="")
        self.assertEqual(body, "Your Name\n")

    def test_first_name_skips_titles(self):
        _, body = render("Hi", "{first_name}\n", name="Dr. Priya Shah")
        self.assertEqual(body, "Priya\n")

    def test_unknown_placeholder_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown placeholder"):
            render("Hi {company}", "Hello {fist_name}\n")

    def test_literal_braces_with_doubling(self):
        _, body = render("Hi", "Use {{curly}} braces\n")
        self.assertEqual(body, "Use {curly} braces\n")

    def test_subject_cannot_contain_newline(self):
        with self.assertRaises(ValueError):
            render("{company}", "Body\n", company="Acme\nBcc: x@y.com")


class VariationTests(unittest.TestCase):
    def test_picks_one_option_per_block(self):
        rng = random.Random(1)
        seen = {core.expand_variations("[[Hi|Hello|Hey]] there", rng=rng) for _ in range(60)}
        self.assertEqual(seen, {"Hi there", "Hello there", "Hey there"})

    def test_same_seed_gives_same_email(self):
        tpl = "[[A|B|C]] [[1|2|3]] [[x|y|z]]"
        self.assertEqual(
            core.expand_variations(tpl, rng=random.Random(42)),
            core.expand_variations(tpl, rng=random.Random(42)),
        )

    def test_options_are_trimmed(self):
        self.assertEqual(core.expand_variations("[[  only  ]]", rng=random.Random(0)), "only")

    def test_bad_brackets_are_rejected(self):
        for bad in ("[[open", "close]]", "[[]]", "[[a|[[b]]]]"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                core.expand_variations(bad)

    def test_typo_in_an_unpicked_option_is_still_caught(self):
        with self.assertRaisesRegex(ValueError, "Unknown placeholder"):
            core.validate_template_syntax("Hi", "[[Hi {first_name}|Hello {frist_name}]]\n")

    def test_placeholders_inside_options_are_filled(self):
        _, body = render("Hi", "[[Dear {first_name}]],\n")
        self.assertEqual(body, "Dear Amie,\n")


class LoadTemplateTests(unittest.TestCase):
    def write(self, text):
        # Write raw bytes so the line endings are exactly as given on every OS
        # (text mode on Windows would turn "\n" into "\r\n").
        tmp = tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False)
        tmp.write(text.encode("utf-8"))
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_subject_line_and_body(self):
        path = self.write("Subject: Hello {company}\n\nLine one\nLine two\n\n\n")
        self.assertEqual(core.load_template(path), ("Hello {company}", "Line one\nLine two\n"))

    def test_windows_line_endings(self):
        path = self.write("Subject: Hi\r\n\r\nBody\r\n")
        self.assertEqual(core.load_template(path), ("Hi", "Body\n"))

    def test_requires_subject_first_line(self):
        with self.assertRaisesRegex(ValueError, "Subject"):
            core.load_template(self.write("Hello\nBody\n"))

    def test_requires_body(self):
        with self.assertRaisesRegex(ValueError, "empty email body"):
            core.load_template(self.write("Subject: Hi\n\n"))

    def test_bundled_templates_are_valid(self):
        root = Path(__file__).resolve().parent.parent
        paths = [root / "email_template.txt", *sorted((root / "templates").glob("*.txt"))]
        self.assertGreater(len(paths), 1)
        for path in paths:
            with self.subTest(template=path.name):
                core.validate_template_syntax(*core.load_template(path))

    def test_followup_detection_by_file_name(self):
        self.assertTrue(core.is_followup_template_path(Path("templates/follow_up.txt")))
        self.assertFalse(core.is_followup_template_path(Path("templates/internship.txt")))


if __name__ == "__main__":
    unittest.main()
