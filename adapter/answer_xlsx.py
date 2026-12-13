"""A chat answer as a workbook (AJ6): each table of the answer is a sheet (named by the
heading above it), in the organisation's colours and font and with its logo. An answer
without a table gives one plain sheet with a row per paragraph or list item.

PURE STDLIB, on docgen's markdown parser and xlsx.py."""
import re

import docgen
import xlsx
import xlsx_look

_WORDS = {
    "en": {"table": "Table", "answer": "Answer"},
    "hu": {"table": "Táblázat", "answer": "Válasz"},
    "da": {"table": "Tabel", "answer": "Svar"},
    "de": {"table": "Tabelle", "answer": "Antwort"},
}
MAX_ROWS = 20000
_NUMBER = re.compile(r"^-?(?:0|[1-9]\d{0,14})(?:[.,]\d{1,6})?$")


def _text(runs):
    return "".join(text for text, _ in runs).strip()


def _cell(value):
    """A number when the cell is one plain number (not an identifier with a leading zero,
    not a long digit string), else the text."""
    value = (value or "").strip()
    if not _NUMBER.match(value):
        return value
    number = float(value.replace(",", "."))
    return int(number) if "." not in value and "," not in value else number


def _table_rows(block):
    header = list(block["header"] or [])
    rows = [list(row) for row in block["rows"]]
    width = max([len(header)] + [len(row) for row in rows] or [0])
    if not header:
        header = [""] * width
    header += [""] * (width - len(header))
    return [header] + [[_cell(c) for c in row] + [None] * (width - len(row))
                       for row in rows[:MAX_ROWS]]


def _blocks(text, answer):
    return docgen.doc_blocks(docgen.answer_body(text, answer))


def tables(text, answer=True):
    """How many tables the text holds."""
    return sum(1 for block in _blocks(text, answer) if block["kind"] == "table")


def render(text, title="", lang="en", logo=None, frame=None, now=None, answer=True):
    """The answer as an .xlsx (bytes)."""
    words = _WORDS[docgen.normalize_lang(lang)]
    sheets, heading = [], ""
    blocks = _blocks(text, answer)
    for block in blocks:
        if block["kind"] == "heading":
            heading = _text(block["runs"])
        elif block["kind"] == "table":
            rows = _table_rows(block)
            sheets.append({"name": heading or "%s %d" % (words["table"], len(sheets) + 1),
                           "rows": rows, "look": True,
                           "print": {"landscape": len(rows[0]) > 8, "fit_width": True}})
            heading = ""
    if not sheets:
        lines = [_text(block["runs"]) for block in blocks
                 if block["kind"] in ("heading", "para", "item", "quote")]
        sheets.append({"name": words["answer"], "look": True,
                       "rows": [[words["answer"]]] + [[line] for line in lines if line],
                       "widths": [110]})
    sheets[0] = xlsx.with_band(sheets[0], title or sheets[0]["name"], logo)
    return xlsx.workbook(sheets, title=title, now=now, logo=logo,
                         brand=xlsx_look.from_frame(frame))
