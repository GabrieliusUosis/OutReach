"""Importing contacts from Excel workbooks (.xlsx), read with the standard library only."""

import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import xlsx_reader
from gui import helpers

FIXTURES = Path(__file__).resolve().parent / "fixtures"

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def build_xlsx(path, sheets, shared=()):
    """Write a minimal workbook the way Excel does: text in a shared-strings table.

    sheets: [(name, sheet XML <sheetData> contents)].
    """
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        z.writestr("_rels/.rels", f"<Relationships xmlns='{PKG_REL}'/>")
        entries = "".join(
            f"<sheet name='{escape(name)}' sheetId='{i}' r:id='rId{i}'/>" for i, (name, _) in enumerate(sheets, start=1)
        )
        z.writestr("xl/workbook.xml", f"<workbook xmlns='{MAIN}' xmlns:r='{DOC_REL}'><sheets>{entries}</sheets></workbook>")
        rels = "".join(
            f"<Relationship Id='rId{i}' Type='{DOC_REL}/worksheet' Target='worksheets/sheet{i}.xml'/>"
            for i in range(1, len(sheets) + 1)
        )
        rels += f"<Relationship Id='rIdS' Type='{DOC_REL}/sharedStrings' Target='sharedStrings.xml'/>"
        z.writestr("xl/_rels/workbook.xml.rels", f"<Relationships xmlns='{PKG_REL}'>{rels}</Relationships>")
        items = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
        z.writestr("xl/sharedStrings.xml", f"<sst xmlns='{MAIN}'>{items}</sst>")
        for i, (_, data) in enumerate(sheets, start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", f"<worksheet xmlns='{MAIN}'><sheetData>{data}</sheetData></worksheet>")


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_shared_strings_numbers_and_gaps(self):
        path = self.dir / "book.xlsx"
        build_xlsx(path, [("Sheet1", (
            "<row r='1'><c r='A1' t='s'><v>0</v></c><c r='C1' t='s'><v>1</v></c></row>"
            "<row r='3'><c r='B3'><v>42</v></c><c r='C3'><v>4.5</v></c><c r='D3' t='b'><v>1</v></c>"
            "<c r='E3' t='inlineStr'><is><t>inline</t></is></c><c r='F3' t='str'><v>formula text</v></c></row>"
        ))], shared=["Name", "Company"])
        self.assertEqual(
            xlsx_reader.read_sheets(path),
            [("Sheet1", [["Name", "", "Company"], [], ["", "42", "4.5", "TRUE", "inline", "formula text"]])],
        )

    def test_rich_text_is_joined(self):
        path = self.dir / "rich.xlsx"
        build_xlsx(path, [("S", "<row r='1'><c r='A1' t='s'><v>0</v></c></row>")])
        # Rewrite the shared strings with a rich-text entry (bold "Priya" + plain " Shah").
        with zipfile.ZipFile(path) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        parts["xl/sharedStrings.xml"] = (
            f"<sst xmlns='{MAIN}'><si><r><rPr><b/></rPr><t>Priya</t></r><r><t xml:space='preserve'> Shah</t></r></si></sst>"
        ).encode()
        with zipfile.ZipFile(path, "w") as z:
            for name, data in parts.items():
                z.writestr(name, data)
        self.assertEqual(xlsx_reader.read_sheets(path), [("S", [["Priya Shah"]])])

    def test_a_workbook_written_by_another_program(self):
        sheets = xlsx_reader.read_sheets(FIXTURES / "contacts.xlsx")
        self.assertEqual([name for name, _ in sheets], ["Read me", "Contacts"])
        rows = sheets[1][1]
        self.assertEqual(rows[0], ["Full Name", "Work Email", "Company", "Job Title", "Notes", "Score"])
        self.assertEqual(rows[1][:5], ["Priya Shah", "priya.shah@monzo.com", "Monzo", "Campus Recruiter", "Met at stand 4"])
        self.assertEqual(rows[4][4], "2026")  # a number, shown without ".0"

    def test_not_a_workbook(self):
        path = self.dir / "contacts.xlsx"
        path.write_text("name,email\n")
        with self.assertRaisesRegex(xlsx_reader.XlsxError, "isn't an Excel .xlsx workbook"):
            xlsx_reader.read_sheets(path)

    def test_old_xls_files_explain_what_to_do(self):
        path = self.dir / "contacts.xls"
        path.write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 100)
        with self.assertRaisesRegex(xlsx_reader.XlsxError, "Save As"):
            xlsx_reader.read_sheets(path)

    def test_damaged_part(self):
        path = self.dir / "broken.xlsx"
        build_xlsx(path, [("S", "<row r='1'><c r='A1'><v>1</v></c></row>")])
        with zipfile.ZipFile(path) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        parts["xl/worksheets/sheet1.xml"] = b"<worksheet"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in parts.items():
                z.writestr(name, data)
        with self.assertRaisesRegex(xlsx_reader.XlsxError, "damaged"):
            xlsx_reader.read_sheets(path)

    def test_huge_parts_are_refused(self):
        path = self.dir / "big.xlsx"
        build_xlsx(path, [("S", "")])
        old = xlsx_reader.MAX_PART_BYTES
        xlsx_reader.MAX_PART_BYTES = 10
        self.addCleanup(setattr, xlsx_reader, "MAX_PART_BYTES", old)
        with self.assertRaisesRegex(xlsx_reader.XlsxError, "too large"):
            xlsx_reader.read_sheets(path)

    def test_column_letters(self):
        self.assertEqual([xlsx_reader._column_index(c) for c in ("A", "Z", "AA", "AZ", "BA")], [0, 25, 26, 51, 52])


class ImportTests(unittest.TestCase):
    def test_contacts_come_from_the_sheet_with_a_header(self):
        records, invalid = helpers.parse_merge_csv(FIXTURES / "contacts.xlsx")
        self.assertEqual(invalid, 0)
        self.assertEqual(
            [(r["name"], r["email"], r["company"], r["title"], r["notes"]) for r in records],
            [
                ("Priya Shah", "priya.shah@monzo.com", "Monzo", "Campus Recruiter", "Met at stand 4"),
                ("Tom Reed", "", "Starling Bank", "Talent Partner", ""),
                ("Sara Lin", "s.lin@wise.com", "Wise", "", "2026"),
            ],
        )

    def test_a_sheet_without_a_header_is_read_in_the_usual_column_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plain.xlsx"
            build_xlsx(path, [("S", (
                "<row r='1'><c r='A1' t='s'><v>0</v></c><c r='B1' t='s'><v>1</v></c><c r='C1' t='s'><v>2</v></c></row>"
                "<row r='2'><c r='A2' t='s'><v>3</v></c><c r='C2' t='s'><v>2</v></c></row>"
            ))], shared=["Lee Kim", "lee@beta.io", "Beta", "Ann Lo"])
            records, invalid = helpers.parse_merge_csv(path)
        self.assertEqual([(r["name"], r["email"], r["company"]) for r in records], [("Lee Kim", "lee@beta.io", "Beta"), ("Ann Lo", "", "Beta")])
        self.assertEqual(invalid, 0)

    def test_csv_files_still_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.csv"
            path.write_text("name,email,company\nJo,jo@acme.com,Acme\n", encoding="utf-8")
            records, _ = helpers.parse_merge_csv(path)
        self.assertEqual(records[0]["email"], "jo@acme.com")


if __name__ == "__main__":
    unittest.main()
