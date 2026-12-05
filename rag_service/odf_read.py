"""OpenDocument (ODT, ODS, ODP) read with the stdlib: zip + content.xml.

The package is read the closed way of adapter/ooxml_guard.py: a bounded number
of entries, every part read with a size cap (a part that unpacks past its
stated size is refused), the XML refused when it carries a DTD (no entity
expansion, no external entities), and nothing outside content.xml and the
manifest is opened: links, embedded objects and macros are never followed. An
encrypted (password protected) document is refused with that reason.

What comes out is neutral; rag_service/extract.py renders it for the index,
rag_service/document_extract.py for the table engine:

- text documents: blocks in reading order, ("p", text) or
  ("t", grid, header row number or None);
- spreadsheets: Sheet objects (title, rows [(row number, {column: Cell})],
  merges, overflow, errors, hidden);
- presentations: [(slide title, blocks)].

Text is kept as written: `text:s` spaces, tabs and line breaks are restored,
notes (footnotes) and comments are left out.
"""
import datetime
import io
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

MAX_ENTRIES = 2000
MAX_PART = 32 * 1024 * 1024
MAX_COLUMNS = 1024           # a repeated cell run never expands past this
ERROR_VALUES = frozenset(("#REF!", "#N/A", "#VALUE!", "#DIV/0!", "#NAME?", "#NULL!", "#NUM!"))
_ERR = re.compile(r"^Err:\d{3}$")

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
PRESENTATION = "urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"

KINDS = {".odt": "text", ".ods": "spreadsheet", ".odp": "presentation"}


def q(ns, name):
    return "{%s}%s" % (ns, name)


class OdfError(ValueError):
    """Not a readable OpenDocument file."""


class OdfTooLarge(OdfError):
    """The package or one of its parts is over the limit."""


class Cell:
    """A spreadsheet cell as document_extract and extract read it."""
    __slots__ = ("value", "number_format", "indent")

    def __init__(self, value, number_format=None, indent=0):
        self.value = value
        self.number_format = number_format
        self.indent = indent


class Sheet:
    def __init__(self, title):
        self.title = title
        self.rows = []           # [(row number, {column: Cell})]
        self.merges = []         # [(col1, row1, col2, row2)]
        self.overflow = 0
        self.errors = []
        self.hidden = False

    @property
    def sheet_state(self):
        return "hidden" if self.hidden else "visible"


# -- the package ---------------------------------------------------------------------

def _part(archive, infos, name, max_unpacked):
    info = infos.get(name)
    if info is None:
        return None
    limit = min(MAX_PART, max_unpacked)
    if info.file_size > limit:
        raise OdfTooLarge("%s unpacks to %d bytes, the limit is %d" % (name, info.file_size, limit))
    try:
        with archive.open(info) as handle:
            data = handle.read(limit + 1)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError,
            OSError, ValueError):
        raise OdfError("%s is damaged" % name)
    if len(data) > limit or len(data) > info.file_size:
        raise OdfTooLarge("%s unpacks past its stated size" % name)
    return data


def _xml(data, name):
    body = data[3:] if data[:3] == b"\xef\xbb\xbf" else data
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise OdfError("%s carries a DTD, which is not read" % name)
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        raise OdfError("%s is not well-formed XML" % name)


def _content(raw, max_unpacked):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        listing = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError):
        raise OdfError("not a readable OpenDocument file (damaged)")
    with archive:
        if len(listing) > MAX_ENTRIES:
            raise OdfTooLarge("%d entries, the limit is %d" % (len(listing), MAX_ENTRIES))
        infos = {info.filename: info for info in listing}
        if any(info.flag_bits & 0x1 for info in listing):
            raise OdfError("the document is protected by a password")
        manifest = _part(archive, infos, "META-INF/manifest.xml", max_unpacked)
        if manifest is not None:
            root = _xml(manifest, "META-INF/manifest.xml")
            if root.find(".//" + q(MANIFEST, "encryption-data")) is not None:
                raise OdfError("the document is protected by a password")
        mimetype = _part(archive, infos, "mimetype", max_unpacked)
        if mimetype is not None and not mimetype.strip().startswith(
                b"application/vnd.oasis.opendocument."):
            raise OdfError("not an OpenDocument file")
        content = _part(archive, infos, "content.xml", max_unpacked)
        if content is None:
            raise OdfError("not an OpenDocument file (no content.xml)")
    return _xml(content, "content.xml")


def _body(root, kind):
    body = root.find(q(OFFICE, "body"))
    part = body.find(q(OFFICE, kind)) if body is not None else None
    if part is None:
        raise OdfError("not an OpenDocument %s" % kind)
    return part


# -- text ----------------------------------------------------------------------------

_SKIPPED = frozenset((q(TEXT, "note"), q(OFFICE, "annotation"), q(OFFICE, "annotation-end"),
                      q(TEXT, "tracked-changes"), q(TEXT, "sequence-decls"),
                      q(TEXT, "variable-decls"), q(OFFICE, "forms")))


def _count(element, attribute, default=1, cap=None):
    try:
        value = int(element.get(attribute) or default)
    except ValueError:
        value = default
    value = max(1, value)
    return min(value, cap) if cap else value


def text_of(element):
    """The text of a paragraph-like element as written."""
    out = []

    def walk(node):
        if node.text:
            out.append(node.text)
        for child in node:
            tag = child.tag
            if tag in _SKIPPED:
                pass
            elif tag == q(TEXT, "s"):
                out.append(" " * _count(child, q(TEXT, "c"), cap=1000))
            elif tag == q(TEXT, "tab"):
                out.append("\t")
            elif tag == q(TEXT, "line-break"):
                out.append("\n")
            elif tag in (q(TEXT, "p"), q(TEXT, "h")):
                if out and not out[-1].endswith("\n"):
                    out.append("\n")
                walk(child)
            else:
                walk(child)
            if child.tail:
                out.append(child.tail)

    walk(element)
    return "".join(out)


def _rows(table):
    """The rows of a table element, header rows marked: [(is header, row)]."""
    out = []

    def walk(node, header):
        for child in node:
            if child.tag == q(TABLE, "table-row"):
                out.append((header, child))
            elif child.tag == q(TABLE, "table-header-rows"):
                walk(child, True)
            elif child.tag in (q(TABLE, "table-rows"), q(TABLE, "table-row-group")):
                walk(child, header)

    walk(table, False)
    return out


def _cells(row):
    return [c for c in row if c.tag in (q(TABLE, "table-cell"), q(TABLE, "covered-table-cell"))]


def text_grid(table, max_rows=10000):
    """A text table as (grid of cell texts, header row number or None). A
    merged cell's text is repeated over its range, as a Word table reads."""
    grid, spans, header_at = [], {}, None
    for header, row in _rows(table):
        repeat = _count(row, q(TABLE, "number-rows-repeated"), cap=max_rows)
        cells = []
        column = 0
        for cell in _cells(row):
            times = _count(cell, q(TABLE, "number-columns-repeated"), cap=MAX_COLUMNS)
            for _ in range(times):
                if column >= MAX_COLUMNS:
                    break
                r = len(grid)
                if cell.tag == q(TABLE, "covered-table-cell"):
                    value = spans.get((r, column))
                else:
                    value = "\n".join(text_of(p) for p in cell
                                      if p.tag in (q(TEXT, "p"), q(TEXT, "h"), q(TEXT, "list")))
                    down = _count(cell, q(TABLE, "number-rows-spanned"), cap=max_rows)
                    across = _count(cell, q(TABLE, "number-columns-spanned"), cap=MAX_COLUMNS)
                    for rr in range(r, r + down):
                        for cc in range(column, column + across):
                            if (rr, cc) != (r, column):
                                spans[(rr, cc)] = value
                cells.append(value)
                column += 1
        for _ in range(repeat if any(cells) else 1):
            if len(grid) >= max_rows:
                break
            if header and header_at is None:
                header_at = len(grid) + 1
            grid.append(list(cells))
    return grid, header_at


def _blocks(node, blocks):
    for child in node:
        tag = child.tag
        if tag in (q(TEXT, "p"), q(TEXT, "h")):
            blocks.append(("p", text_of(child)))
        elif tag == q(TABLE, "table"):
            grid, header_at = text_grid(child)
            blocks.append(("t", grid, header_at))
        elif tag in _SKIPPED:
            continue
        elif tag in (q(TEXT, "list"), q(TEXT, "list-item"), q(TEXT, "list-header"),
                     q(TEXT, "section"), q(TEXT, "table-of-content"), q(TEXT, "index-body"),
                     q(TEXT, "alphabetical-index"), q(TEXT, "illustration-index"),
                     q(TEXT, "table-index"), q(TEXT, "user-index"), q(TEXT, "bibliography"),
                     q(DRAW, "frame"), q(DRAW, "text-box"), q(DRAW, "g"),
                     q(DRAW, "custom-shape"), q(DRAW, "rect"), q(TEXT, "index-title")):
            _blocks(child, blocks)


def text_blocks(raw, max_unpacked=MAX_PART):
    """ODT: [("p", text) | ("t", grid, header row)] in reading order."""
    blocks = []
    _blocks(_body(_content(raw, max_unpacked), "text"), blocks)
    return blocks


# -- presentations -------------------------------------------------------------------

def slides(raw, max_unpacked=MAX_PART):
    """ODP: [(title or None, blocks)] per slide; speaker notes are left out."""
    out = []
    for page in _body(_content(raw, max_unpacked), "presentation").iter(q(DRAW, "page")):
        title, blocks = None, []
        for child in page:
            if child.tag == q(PRESENTATION, "notes"):
                continue
            if child.tag == q(DRAW, "frame") and child.get(q(PRESENTATION, "class")) == "title" \
                    and title is None:
                title = " ".join(text_of(p).strip() for p in child.iter(q(TEXT, "p"))
                                 if text_of(p).strip()) or None
                continue
            _blocks([child], blocks)
        out.append((title, blocks))
    return out


# -- spreadsheets --------------------------------------------------------------------

def _hidden_styles(root):
    hidden = set()
    styles = root.find(q(OFFICE, "automatic-styles"))
    for style in (styles if styles is not None else ()):
        props = style.find(q(STYLE, "table-properties"))
        if props is not None and props.get(q(TABLE, "display")) == "false":
            hidden.add(style.get(q(STYLE, "name")))
    return hidden


def _date(text):
    text = (text or "").strip()
    try:
        if "T" in text:
            return datetime.datetime.fromisoformat(text[:19])
        return datetime.datetime.combine(datetime.date.fromisoformat(text[:10]),
                                         datetime.time(0, 0))
    except ValueError:
        return None


def _number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if value.is_integer() and abs(value) < 1e15:
        return int(value)
    return value


def _cell(cell):
    """(Cell or None, error text or None) of a spreadsheet cell."""
    kind = cell.get(q(OFFICE, "value-type"))
    shown = "\n".join(text_of(p) for p in cell if p.tag == q(TEXT, "p"))
    value, number_format = None, None
    if kind in ("float", "currency"):
        value = _number(cell.get(q(OFFICE, "value")))
    elif kind == "percentage":
        value = _number(cell.get(q(OFFICE, "value")))
        number_format = "0%"
    elif kind == "date":
        value = _date(cell.get(q(OFFICE, "date-value")))
    elif kind == "boolean":
        value = (cell.get(q(OFFICE, "boolean-value")) or "").lower() == "true"
    if value is None:
        stripped = shown.strip()
        if not stripped:
            return None, None
        if stripped in ERROR_VALUES or _ERR.match(stripped):
            return None, stripped
        indent = len(shown) - len(shown.lstrip(" \u00a0\u3000"))
        return Cell(stripped, None, indent), None
    return Cell(value, number_format), None


def sheets(raw, keep, max_unpacked=MAX_PART):
    """ODS: one Sheet per table; rows past `keep` per sheet are only counted.
    A repeated run of empty rows or cells is skipped, never expanded."""
    root = _content(raw, max_unpacked)
    hidden = _hidden_styles(root)
    out = []
    for table in _body(root, "spreadsheet").findall(q(TABLE, "table")):
        sheet = Sheet(table.get(q(TABLE, "name")) or "Sheet%d" % (len(out) + 1))
        sheet.hidden = table.get(q(TABLE, "style-name")) in hidden
        number = 0
        for _, row in _rows(table):
            repeat = _count(row, q(TABLE, "number-rows-repeated"))
            cells, column, errors = {}, 0, []
            for cell in _cells(row):
                times = _count(cell, q(TABLE, "number-columns-repeated"))
                if cell.tag == q(TABLE, "covered-table-cell"):
                    column += times
                    continue
                value, error = _cell(cell)
                if value is None and error is None:
                    column += times
                    continue
                across = _count(cell, q(TABLE, "number-columns-spanned"), cap=MAX_COLUMNS)
                down = _count(cell, q(TABLE, "number-rows-spanned"))
                for _ in range(min(times, MAX_COLUMNS)):
                    column += 1
                    if column > MAX_COLUMNS:
                        break
                    if error is not None:
                        errors.append((column, error))
                        continue
                    cells[column] = value
                    if (across, down) != (1, 1):
                        sheet.merges.append((column, number + 1, column + across - 1,
                                             number + down))
                column += max(0, times - MAX_COLUMNS)
            if not cells and not errors:
                number += repeat
                continue
            for column, error in errors[:MAX_COLUMNS]:
                sheet.errors.append("%s%d" % (_letters(column), number + 1))
            kept = min(repeat, max(0, keep - len(sheet.rows))) if cells else 0
            for offset in range(kept):
                sheet.rows.append((number + 1 + offset, dict(cells)))
            if cells:
                sheet.overflow += repeat - kept
            number += repeat
        out.append(sheet)
    return out


def _letters(index):
    letters = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters
