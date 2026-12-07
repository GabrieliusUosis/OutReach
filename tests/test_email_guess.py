"""Suggesting likely email addresses from a name and company."""

import unittest

from email_guess import detect_pattern, guess_domain, known_company_formats, name_parts, suggest


class NamePartsTests(unittest.TestCase):
    def test_names(self):
        cases = {
            "Aisha Khan": ("aisha", "khan"),
            "Dr. Zoë O'Brien-Smith, PhD": ("zoe", "obriensmith"),
            "John Paul Smith": ("john", "smith"),
            "Ms Jane van der Berg": ("jane", "vanderberg"),
            "Sam Okafor (he/him)": ("sam", "okafor"),
            "Mark Jones Jr": ("mark", "jones"),
            "Cher": ("cher", ""),
            "  ": ("", ""),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(name_parts(name), expected)


class GuessDomainTests(unittest.TestCase):
    def test_company_names(self):
        cases = {
            "Starling Bank": "starlingbank.com",
            "Starling Bank Ltd": "starlingbank.com",
            "Jane Street Capital LLC": "janestreetcapital.com",
            "Marks & Spencer plc": "marksandspencer.com",
            "Wise": "wise.com",
            "Café Nero Group": "cafenero.com",
            "": "",
        }
        for company, expected in cases.items():
            with self.subTest(company=company):
                self.assertEqual(guess_domain(company), expected)


class SuggestTests(unittest.TestCase):
    def test_common_formats_in_order(self):
        emails = [s.email for s in suggest("Aisha Khan", "starlingbank.com")]
        self.assertEqual(emails[:6], [
            "aisha.khan@starlingbank.com",
            "akhan@starlingbank.com",
            "aisha@starlingbank.com",
            "aishakhan@starlingbank.com",
            "aisha_khan@starlingbank.com",
            "a.khan@starlingbank.com",
        ])
        self.assertEqual(len(emails), len(set(emails)))

    def test_known_format_goes_first(self):
        sugs = suggest("Aisha Khan", "starlingbank.com", preferred="flast")
        self.assertEqual((sugs[0].email, sugs[0].matches_known), ("akhan@starlingbank.com", True))
        self.assertFalse(any(s.matches_known for s in sugs[1:]))

    def test_single_name_and_bad_input(self):
        self.assertEqual([s.email for s in suggest("Cher", "acme.com")], ["cher@acme.com"])
        self.assertEqual(suggest("Aisha Khan", "not a domain"), [])
        self.assertEqual(suggest("", "acme.com"), [])
        self.assertEqual(suggest("Aisha Khan", "@ACME.com ")[0].email, "aisha.khan@acme.com")


class KnownFormatTests(unittest.TestCase):
    def test_detect_pattern(self):
        self.assertEqual(detect_pattern("lee.kim@arm.com", "Lee Kim"), "first.last")
        self.assertEqual(detect_pattern("LKim@arm.com", "Lee Kim"), "flast")
        self.assertIsNone(detect_pattern("recruiting@arm.com", "Lee Kim"))

    def test_learns_domain_and_format_from_your_contacts(self):
        contacts = [
            ("Lee Kim", "lkim@starlingbank.com", "Starling Bank Ltd"),
            ("Max Roe", "mroe@starlingbank.com", "starling bank"),
            ("Ann Lo", "ann.lo@starlingbank.com", "Starling Bank"),
            ("Al Bo", "al.bo@gmail.com", "Starling Bank"),  # personal address: ignored
            ("Jo Day", "jo@example.com", "Starling Bank"),  # placeholder: ignored
            ("Pat Ng", "pat.ng@monzo.com", "Monzo"),  # another company
        ]
        self.assertEqual(known_company_formats("Starling Bank", contacts), ("starlingbank.com", "flast", "Lee Kim"))
        self.assertEqual(known_company_formats("Revolut", contacts), (None, None, None))

    def test_domain_without_a_recognisable_format(self):
        contacts = [("Lee Kim", "careers@arm.com", "Arm")]
        self.assertEqual(known_company_formats("Arm", contacts), ("arm.com", None, None))


if __name__ == "__main__":
    unittest.main()
