"""Read the cells of an Excel workbook (.xlsx) with only the standard library.

An .xlsx file is a zip of XML parts: the workbook lists its sheets, each sheet holds
rows of cells, and text is usually kept once in a shared-strings table that cells
point into. This reads cell values as text, which is all importing contacts needs;
formatting, formulas (their last saved value is used) and charts are ignored.
Old binary .xls files are a different format and aren't supported.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"

# Refuse parts that would unpack to more than this: a contact list is nowhere near it,
# and it keeps a hostile or broken file from filling memory.
MAX_PART_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000

_CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")


class XlsxError(ValueError):
    """The file isn't a readable .xlsx workbook."""


def _column_index(letters: str) -> int:
    """'A' -> 0, 'Z' -> 25, 'AA' -> 26."""
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - ord("A") + 1)
    return index - 1


def _read_part(archive: zipfile.ZipFile, name: str) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise XlsxError(f"The workbook is missing its {name} part.") from exc
    if info.file_size > MAX_PART_BYTES:
        raise XlsxError(f"{name} is too large to import ({info.file_size // (1024 * 1024)} MB).")
    return archive.read(info)


def _parse(archive: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        return ET.fromstring(_read_part(archive, name))
    except ET.ParseError as exc:
        raise XlsxError(f"The workbook's {name} part is damaged: {exc}") from exc


def _text_of(element: ET.Element) -> str:
    """The text of a shared or inline string: plain <t>, or rich text runs <r><t>."""
    return "".join(t.text or "" for t in element.iter(f"{_MAIN}t"))


def _shared_strings(archive: zipfile.ZipFile, path: str | None) -> list[str]:
    if not path or path not in archive.namelist():
        return []
    root = _parse(archive, path)
    return [_text_of(si) for si in root.findall(f"{_MAIN}si")]


def _number_text(raw: str) -> str:
    """Excel stores every number as a float: show 42 rather than 42.0."""
    try:
        value = float(raw)
    except ValueError:
        return raw
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return raw


def _relationships(archive: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """{relationship id: (type, target path inside the zip)} for a part."""
    folder, name = posixpath.split(part)
    rels_path = posixpath.join(folder, "_rels", f"{name}.rels")
    if rels_path not in archive.namelist():
        return {}
    rels: dict[str, tuple[str, str]] = {}
    for rel in _parse(archive, rels_path).findall(f"{_PKG_REL}Relationship"):
        target = rel.get("Target") or ""
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            path = posixpath.normpath(posixpath.join(folder, target))
        rels[rel.get("Id") or ""] = (rel.get("Type") or "", path)
    return rels


def _sheet_rows(archive: zipfile.ZipFile, path: str, shared: list[str]) -> list[list[str]]:
    root = _parse(archive, path)
    data = root.find(f"{_MAIN}sheetData")
    rows: list[list[str]] = []
    if data is None:
        return rows
    for row in data.findall(f"{_MAIN}row"):
        if len(rows) >= MAX_ROWS:
            raise XlsxError(f"The sheet has more than {MAX_ROWS:,} rows.")
        try:
            row_number = int(row.get("r") or len(rows) + 1)
        except ValueError:
            row_number = len(rows) + 1
        while len(rows) < row_number - 1:
            rows.append([])  # rows Excel left out because they're empty
        cells: list[str] = []
        for cell in row.findall(f"{_MAIN}c"):
            match = _CELL_REF_RE.match(cell.get("r") or "")
            col = _column_index(match.group(1)) if match else len(cells)
            while len(cells) < col:
                cells.append("")  # empty cells Excel left out
            kind = cell.get("t") or "n"
            if kind == "inlineStr":
                inline = cell.find(f"{_MAIN}is")
                value = _text_of(inline) if inline is not None else ""
            else:
                v = cell.find(f"{_MAIN}v")
                raw = (v.text or "") if v is not None else ""
                if kind == "s":
                    try:
                        value = shared[int(raw)]
                    except (ValueError, IndexError):
                        value = ""
                elif kind == "b":
                    value = "TRUE" if raw == "1" else "FALSE" if raw == "0" else raw
                elif kind == "n":
                    value = _number_text(raw)
                else:  # "str" (a formula's text result) or "e" (an error such as #N/A)
                    value = raw
            if col < len(cells):
                cells[col] = value
            else:
                cells.append(value)
        rows.append(cells)
    return rows


def read_sheets(path: Path) -> list[tuple[str, list[list[str]]]]:
    """Every worksheet in the workbook, in tab order, as (sheet name, rows of cell text)."""
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        if path.suffix.lower() == ".xls":
            raise XlsxError(
                "Old .xls files aren't supported. In Excel, use File > Save As and pick "
                "Excel Workbook (.xlsx) or CSV, then import that."
            ) from exc
        raise XlsxError(f"{path.name} isn't an Excel .xlsx workbook ({exc}).") from exc
    with archive:
        workbook_rels = _relationships(archive, "xl/workbook.xml")
        shared_path = next((p for t, p in workbook_rels.values() if t.endswith("/sharedStrings")), "xl/sharedStrings.xml")
        shared = _shared_strings(archive, shared_path)
        sheets: list[tuple[str, list[list[str]]]] = []
        workbook = _parse(archive, "xl/workbook.xml")
        for sheet in workbook.iter(f"{_MAIN}sheet"):
            rel_type, sheet_path = workbook_rels.get(sheet.get(f"{_DOC_REL}id") or "", ("", ""))
            if not rel_type.endswith("/worksheet") or sheet_path not in archive.namelist():
                continue  # a chart sheet, or a sheet the file doesn't actually contain
            sheets.append((sheet.get("name") or "", _sheet_rows(archive, sheet_path, shared)))
        return sheets
