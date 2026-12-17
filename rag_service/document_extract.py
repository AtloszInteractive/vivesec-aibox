"""Structured extraction for the office agent (A2): a file in, its text and tables out.

`POST /rag/extract_document` (service.py) is stateless: nothing is indexed,
stored or written to disk. Every table fits the adapter's table engine
(`adapter/tablestore.py`):

    store.load(t["name"], t["header"], t["rows"], source=t["source"],
               row_numbers=t["row_numbers"])

- XLSX/XLSM: one table per sheet whose header is recognised (the rule of
  `extract._pick_header`). The title rows above the header go to
  `source["notes"]`, single-cell text rows after an empty row below the table
  to `source["footnotes"]`; every row carries its Excel row number. Merged
  cells are filled across their range from the header down (title banners
  stay notes), and a header with merged group labels over a row of labels is
  read as two levels ("Revenue Plan"). So is (45/2) a pivot's row of years
  right above or below the header row, over its figure columns only: the years
  written as numbers or text, merged or only over the first column of their
  group ("2022" over "Évérték", "Azonos időszak" gives "2022 Évérték", "2022
  Azonos időszak"), in any order. Sheets without a header come out as text.
  A table whose rows are indented (an SAP hierarchy: Excel's indent level, else
  leading spaces of the row's first text cell) carries `row_levels`, the indent
  of each row; the adapter's table engine tells the summing nodes apart by it.
- CSV/TSV: the same, numbered by record (the row Excel shows when it opens
  the file). UTF-8, then Windows-1250, then Latin-1.
- DOCX: the tables in document order with the paragraphs around them
  (`source["context_before"]`, `["context_after"]`); the text keeps a
  `[Table n: title]` marker where each table stood. The header row is the
  one Word repeats on every page, else a bold first row; a table bold only in
  its first column is a key-value list without a header (columns col_1,
  col_2 in the engine). Without such formatting the text decides.
- PPTX: the tables of every slide, with the slide's title and texts.
- ODS, ODT, ODP (OpenDocument, odf_read.py): as XLSX, DOCX and PPTX. An ODT
  table's header is its repeated header row, else the text decides.
- RTF (rtf_text.py): text only.
- EML, Outlook MSG and ZIP (container_read.py): the message's headers, body
  and attachment list (an archive's file list) first, then every readable
  member as a file of its own, its text under a "[letter.eml › attachment.pdf]"
  line and its tables with that `source["file"]` (and `container`, `member`).
  A member that is not read is listed with the reason (`member_not_read`), and
  `parts` lists them all. One level only: an archive in an archive is listed.
- PDF: text with page separators (as in extract.py). Aligned, repeated
  multi-column rows are also emitted as tables.
- The other text formats: text only.

Cells keep their type: numbers stay numbers and dates stay `datetime`;
`to_json` writes dates as ISO text, which the engine reads back as dates. A
percentage stays the fraction Excel stores (0.256 for 25.6%) and its column is
listed in `source["percent_columns"]`. Text cells are only trimmed. Text from
CSV, Word and PowerPoint stays text; the engine types it.

Nothing is dropped silently: cut tables say so (`truncated`, `rows_total`),
and the row and column limits, formulas without a stored value, error values
(#DIV/0! and the like, which become empty cells), likely total rows and
removed repeated header rows are listed in `warnings`.
"""
import bisect
import csv
import datetime
import io
import os
import re
import zipfile

import extract
import odf_read
from extract import ExtractionError


class TooLarge(ExtractionError):
    """The file, or its unpacked content, is over the limit."""


class UnsupportedFormat(ExtractionError):
    """There is no extractor for this file type."""


def _env_int(name, default):
    """A positive integer setting; anything else gives the default."""
    try:
        value = int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default
    return value if value > 0 else default


MAX_BYTES = _env_int("RAG_EXTRACT_MAX_BYTES", 25 * 1024 * 1024)
MAX_ROWS = _env_int("RAG_EXTRACT_MAX_ROWS", 200000)
CONCURRENCY = _env_int("RAG_EXTRACT_CONCURRENCY", 2)
MAX_COLUMNS = 200            # the table engine's column limit
MAX_TEXT_CHARS = 5000000
UNPACK_RATIO = 20            # OOXML content unpacking past MAX_BYTES * this is refused
HEADER_SCAN = 10             # a sheet's header is one of its first non-empty rows
TABLE_HEADER_SCAN = 3        # the same for Word and PowerPoint tables
MAX_LISTED = 10              # cells/rows named in one warning
CONTEXT_BEFORE, CONTEXT_AFTER, CONTEXT_CHARS = 3, 2, 600

SPREADSHEET_EXTS = {".xlsx", ".xlsm"}
DELIMITED_EXTS = {".csv", ".tsv"}
TABLE_EXTS = SPREADSHEET_EXTS | DELIMITED_EXTS | {".docx", ".pptx"} | extract.ODF_EXTS
TEXT_ONLY_EXTS = (extract.TEXT_EXTS | extract.MARKITDOWN_EXTS | {".rtf"}) - TABLE_EXTS
CONTAINER_EXTS = extract.CONTAINER_EXTS
SUPPORTED_EXTS = TABLE_EXTS | TEXT_ONLY_EXTS | CONTAINER_EXTS

_WS = re.compile(r"\s+")
_VALUE_LIKE = re.compile(r"^[\d\s.,:;/%+\-\u00a0\u202f]+$")
_TOTAL = re.compile(r"^(?:mind)?összesen\b|^részösszeg\b|^(?:grand\s+|sub)?total\b|^summa?\b"
                    r"|^(?:össz|rész)?eredmény\b|^végösszeg\b|^(?:gesamt)?ergebnis\b"
                    r"|^hovedtotal\b|^i alt\b",
                    re.IGNORECASE)


def max_request_bytes():
    """The largest JSON body the endpoint reads: the file in base64 plus room."""
    return (MAX_BYTES + 2) // 3 * 4 + 64 * 1024


class _Cell:
    """A spreadsheet cell's value and number format (what extract._cell_text reads),
    and the indent of a text cell (its alignment, else its leading spaces)."""
    __slots__ = ("value", "number_format", "indent")

    def __init__(self, value, number_format=None, indent=0):
        self.value = value
        self.number_format = number_format
        self.indent = indent


def _label(value):
    """A header label or a line of text: whitespace runs become one space."""
    if value is None:
        return None
    text = _WS.sub(" ", str(value)).strip()
    return text or None


def _cell_value(text):
    """A text cell (CSV, Word, PowerPoint): trimmed, empty is None."""
    if text is None:
        return None
    text = str(text).strip()
    return text or None


def _listed(items):
    return [str(item) for item in items[:MAX_LISTED]]


class _Document:
    def __init__(self, path, size, max_rows):
        self.file = os.path.basename(str(path).replace("\\", "/")) or "file"
        self.stem = os.path.splitext(self.file)[0] or self.file
        self.ext = extract.ext_of(self.file)
        self.size = size
        self.rows_left = max_rows
        self.text = []
        self.tables = []
        self.warnings = []
        self.truncated = False
        self.table_count = 0
        self.parts = []             # the members of a message or archive

    def warn(self, code, **fields):
        warning = {"code": code}
        warning.update(fields)
        self.warnings.append(warning)

    def source(self, **fields):
        source = {"file": self.file, "format": self.ext.lstrip(".")}
        source.update(fields)
        return source

    def add_table(self, name, header, data, source, rows_total=None, levels=None):
        """`data` is [(row number, values)]; the row budget of the document
        is shared by its tables. `levels` ({row number: indent}) gives
        `row_levels` when a row is indented."""
        truncated = False
        if len(header) > MAX_COLUMNS:
            self.warn("columns_truncated", table=name, columns_total=len(header),
                      columns_kept=MAX_COLUMNS)
            header = header[:MAX_COLUMNS]
            data = [(number, values[:MAX_COLUMNS]) for number, values in data]
            truncated = True
        total = len(data) if rows_total is None else rows_total
        kept = min(len(data), self.rows_left)
        if kept < total:
            self.warn("rows_truncated", table=name, rows_total=total, rows_kept=kept)
            truncated = True
        self.rows_left -= kept
        self.truncated = self.truncated or truncated
        table = {
            "name": name,
            "header": header,
            "rows": [values for _, values in data[:kept]],
            "row_numbers": [number for number, _ in data[:kept]],
            "source": source,
            "rows_total": total,
            "truncated": truncated,
        }
        if levels:
            row_levels = [int(levels.get(number) or 0) for number, _ in data[:kept]]
            if any(row_levels):
                table["row_levels"] = row_levels
        self.tables.append(table)

    def result(self):
        text = "\n\n".join(part for part in self.text if part)
        if len(text) > MAX_TEXT_CHARS:
            self.warn("text_truncated", chars_total=len(text), chars_kept=MAX_TEXT_CHARS)
            text = text[:MAX_TEXT_CHARS]
            self.truncated = True
        result = {"file": self.file, "format": self.ext.lstrip("."), "size": self.size,
                  "text": text, "tables": self.tables, "truncated": self.truncated,
                  "warnings": self.warnings}
        if self.ext in CONTAINER_EXTS:
            result["parts"] = self.parts
        return result


# --- shared table post-processing ------------------------------------------------

def _repeated_headers(header, data):
    """Drops rows that repeat the header (exports with a header on every page)."""
    labels = [label.casefold() if label else None for label in header]
    kept, dropped = [], []
    for number, values in data:
        texts = [_label(v).casefold() if isinstance(v, str) and _label(v) else
                 (None if v is None else object()) for v in values]
        (dropped if any(labels) and texts == labels else kept).append((number, values))
    return kept, [number for number, _ in dropped]


def _total_rows(data):
    return [number for number, values in data
            if any(isinstance(v, str) and _TOTAL.match(v.strip()) for v in values)]


def _footnotes(data, width):
    """Splits off the trailing single-text-cell rows that follow an empty row:
    footnotes under a table, not records."""
    if width < 2:
        return data, []
    i = len(data)
    while i > 0:
        values = [v for v in data[i - 1][1] if v is not None]
        if len(values) == 1 and isinstance(values[0], str):
            i -= 1
        else:
            break
    if i in (0, len(data)) or data[i][0] - data[i - 1][0] < 2:
        return data, []
    return data[:i], data[i:]


def _finish(doc, name, header, data, source, rows_total=None, footnotes=True, levels=None):
    data, dropped = _repeated_headers(header, data)
    if dropped:
        doc.warn("repeated_header_removed", table=name, rows=dropped)
    notes = []
    if footnotes:
        data, notes = _footnotes(data, len(header))
    source["footnotes"] = [next(v for v in values if v is not None) for _, values in notes]
    totals = _total_rows(data)
    if totals:
        doc.warn("possible_total_rows", table=name, rows=_listed(totals))
    if rows_total is not None:
        rows_total -= len(dropped) + len(notes)
    doc.add_table(name, header, data, source, rows_total, levels)


def _label_row(cells, width):
    """A header row of a text table: at least two (and half the width)
    distinct, short labels, none of them a number or a date."""
    filled = [label for label in (_label(c) for c in cells) if label]
    return (len(filled) >= max(2, width / 2.0)
            and len({label.casefold() for label in filled}) == len(filled)
            and all(len(label) <= 80 and not _VALUE_LIKE.match(label) for label in filled))


def _trim(cells):
    cells = [_cell_value(c) for c in cells]
    while cells and cells[-1] is None:
        cells.pop()
    return cells


def _text_table(doc, name, rows, source, scan, footnotes, header_hint=None):
    """rows: [(number, [text])] without empty rows. A table without a header
    row gets unnamed columns (the engine calls them col_1, col_2, ...).
    `header_hint` is the header's row number when the file marks it, 0 when
    the file shows there is none, None when only the text can tell."""
    width = max(len(cells) for _, cells in rows)
    if header_hint is None:
        header_at = next((i for i, (_, cells) in enumerate(rows[:scan])
                          if _label_row(cells, width)), None)
    else:
        header_at = next((i for i, (number, _) in enumerate(rows) if number == header_hint), None)
    if header_at is None:
        header, data, notes, header_row = [None] * width, rows, [], None
    else:
        header_row = rows[header_at][0]
        header = [_label(c) for c in rows[header_at][1]]
        data, notes = rows[header_at + 1:], rows[:header_at]
    width = max([len(header)] + [len(cells) for _, cells in data])
    header = header + [None] * (width - len(header))
    data = [(number, cells + [None] * (width - len(cells))) for number, cells in data]
    source.update(header_row=header_row, notes=[
        " | ".join(_unique(label for label in (_label(c) for c in cells) if label))
        for _, cells in notes])
    _finish(doc, name, header, data, source, footnotes=footnotes)


def _unique(items):
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _pdf_lines(page):
    """The positioned text lines below one pdfminer page layout."""
    try:
        from pdfminer.layout import LTTextLine
    except ImportError:
        return []

    def walk(item):
        for child in getattr(item, "_objs", ()) or ():
            if isinstance(child, LTTextLine):
                text = (child.get_text() or "").strip()
                if text:
                    yield (float(child.x0), float(child.y0), float(child.x1),
                           float(child.y1), text)
            else:
                yield from walk(child)

    return list(walk(page))


def _pdf_table_blocks(pages):
    """Find repeated aligned text columns on PDF pages.

    `pages` is [(page number, [(x0, y0, x1, y1, text), ...])]. A row needs at
    least two cells. The same column starts on at least two consecutive rows
    and the first row must look like a header. This deliberately ignores
    arbitrary prose and ordinary two-column letterhead layouts.
    """
    found = []
    for page_number, lines in pages:
        ordered = sorted(lines, key=lambda line: (-line[1], line[0]))
        groups = []
        for line in ordered:
            if groups and abs(groups[-1][0][1] - line[1]) <= 2.5:
                groups[-1].append(line)
            else:
                groups.append([line])

        row_groups = []
        for group in groups:
            cells = sorted(group, key=lambda line: line[0])
            if len(cells) >= 2:
                row_groups.append(([cell[0] for cell in cells],
                                   [cell[4] for cell in cells]))
            else:
                row_groups.append(None)

        run = []
        starts = None

        def finish():
            if len(run) >= 2 and starts is not None and _label_row(run[0][1], len(starts)):
                found.append((page_number, list(run)))

        for row in row_groups:
            if row is None:
                finish()
                run, starts = [], None
                continue
            row_starts, _ = row
            if starts is not None and (
                    len(row_starts) != len(starts)
                    or any(abs(left - right) > 4 for left, right in zip(row_starts, starts))):
                finish()
                run = []
            if not run:
                starts = list(row_starts)
            run.append(row)
        finish()
    return found


def _pdf_tables(doc, raw):
    if len(raw) < 1024:
        return
    try:
        from pdfminer.high_level import extract_pages
    except ImportError:
        return
    try:
        pages = [(number, _pdf_lines(page)) for number, page in
                 enumerate(extract_pages(io.BytesIO(raw)), start=1)]
    except Exception as exc:  # noqa: BLE001 -- keep ordinary PDF text readable
        doc.warn("pdf_table_parse_failed", error=str(exc))
        return
    for table_index, (page, block) in enumerate(_pdf_table_blocks(pages), start=1):
        rows = [(number, list(values)) for number, (_, values) in enumerate(block, start=1)]
        _text_table(doc, "%s page %d table %d" % (doc.stem, page, table_index),
                    rows, doc.source(page=page), 1, footnotes=True)


# --- XLSX ------------------------------------------------------------------------

_TAG = rb"<(?:[A-Za-z_][\w.\-]*:)?"
_FORMULA_TAG = re.compile(_TAG + rb"f[\s>/]")
_SHEET_DATA_END = re.compile(rb"</(?:[A-Za-z_][\w.\-]*:)?sheetData\s*>")
_MERGE_CELL = re.compile(_TAG + rb"mergeCell\b[^>]*?\bref=\"([A-Za-z]{1,3})(\d+)(?::([A-Za-z]{1,3})(\d+))?\"")
_MAX_TAIL = 16 * 1024 * 1024


def _column_index(letters):
    index = 0
    for char in letters.upper():
        index = index * 26 + ord(char) - 64
    return index


def _check_zip(raw, kind):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            unpacked = sum(info.file_size for info in archive.infolist())
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError):
        raise ExtractionError("not a readable %s file (damaged, or protected by a password)" % kind)
    if unpacked > MAX_BYTES * UNPACK_RATIO:
        raise TooLarge("the %s file unpacks to %d bytes, the limit is %d"
                       % (kind, unpacked, MAX_BYTES * UNPACK_RATIO))


def _scan_sheet(workbook, sheet):
    """(has formulas, merged ranges as (col1, row1, col2, row2)) from the
    sheet's XML in one streaming pass: openpyxl's read-only mode reports
    neither. Merged ranges follow the cell data in the file."""
    archive = getattr(workbook, "_archive", None)
    member = getattr(sheet, "_worksheet_path", None)
    if archive is None or member is None:
        return True, []
    formulas, tail, carry = False, None, b""
    with archive.open(member) as stream:
        while True:
            chunk = stream.read(1 << 20)
            if not chunk:
                break
            if tail is not None:
                if len(tail) < _MAX_TAIL:
                    tail += chunk
                continue
            data = carry + chunk
            end = _SHEET_DATA_END.search(data)
            if not formulas and _FORMULA_TAG.search(data[:end.start()] if end else data):
                formulas = True
            if end:
                tail = data[end.end():]
            else:
                carry = data[-64:]
    merges = []
    for match in _MERGE_CELL.finditer(tail or b""):
        c1, r1 = _column_index(match.group(1).decode()), int(match.group(2))
        c2 = _column_index(match.group(3).decode()) if match.group(3) else c1
        r2 = int(match.group(4)) if match.group(4) else r1
        if (c2, r2) != (c1, r1):
            merges.append((min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2)))
    return formulas, merges


def _indent(cell, raw):
    """The indent of a row's first text cell: Excel's indent level, else its leading
    spaces (an SAP hierarchy shows its levels either way)."""
    try:
        level = int(getattr(getattr(cell, "alignment", None), "indent", 0) or 0)
    except (TypeError, ValueError):
        level = 0
    if level:
        return level
    return len(raw) - len(raw.lstrip(" \u00a0\u3000"))


def _read_sheet(sheet, keep):
    """Non-empty rows as [(Excel row, {column: _Cell})]; rows past `keep` are
    only counted. Error values become empty cells and are listed."""
    sheet.reset_dimensions()
    rows, errors, overflow = [], [], 0
    for row in sheet.iter_rows():
        cells, number, indented = {}, None, False
        for cell in row:
            value = getattr(cell, "value", None)
            if value is None:
                continue
            indent = 0
            if isinstance(value, str):
                stripped = value.strip()
                if not stripped:
                    continue
                if stripped in extract._ERROR_VALUES:
                    errors.append(cell.coordinate)
                    continue
                if not indented:
                    indented = True
                    indent = _indent(cell, value)
                value = stripped
            number = cell.row
            cells[cell.column] = _Cell(value, getattr(cell, "number_format", None), indent)
        if not cells:
            continue
        if len(rows) >= keep:
            overflow += 1
            continue
        rows.append((number, cells))
    return rows, errors, overflow


def _formulas_without_value(formula_sheet, rows, last_row, errors):
    """Cells holding a formula whose result the file did not store (an error
    result is reported as an error value instead)."""
    present = {number: cells for number, cells in rows}
    errors = set(errors)
    missing = []
    formula_sheet.reset_dimensions()
    for row in formula_sheet.iter_rows():
        for cell in row:
            value = getattr(cell, "value", None)
            if value is None:
                continue
            if cell.row > last_row:
                return missing
            formula = (isinstance(value, str) and value.startswith("=")) or \
                type(value).__name__ in ("ArrayFormula", "DataTableFormula")
            if formula and cell.column not in present.get(cell.row, {}) \
                    and cell.coordinate not in errors:
                missing.append(cell.coordinate)
    return missing


def _display(cell):
    return extract._cell_text(cell) or ""


def _render_rows(rows):
    return [" | ".join(text for text in (_display(cells[c]) for c in sorted(cells)) if text)
            for _, cells in rows]


def _fill_merges(rows, merges, all_rows):
    """Copies each merged range's value over the range, in `rows` (the header
    and below) only. The value may come from a row above them."""
    numbers = [number for number, _ in rows]
    by_number = dict(rows)
    origins = dict(all_rows)
    first_row = numbers[0]
    for c1, r1, c2, r2 in merges:
        if r2 < first_row:
            continue
        origin = origins.get(r1, {}).get(c1)
        if origin is None:
            continue
        start = bisect.bisect_left(numbers, max(r1, first_row))
        stop = bisect.bisect_right(numbers, r2)
        for number in numbers[start:stop]:
            cells = by_number[number]
            for column in range(c1, min(c2, c1 + MAX_COLUMNS) + 1):
                cells.setdefault(column, origin)


_YEAR_IN = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
BAND_SCAN = 500              # data rows read to tell the figure columns of a header band


def _year_cell(value):
    """A year written as a number (2022), as a pivot shows its column dimension."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and \
        float(value).is_integer() and 1900 <= value <= 2100


def _band_text(value):
    if _year_cell(value):
        return str(int(value))
    return _label(value) if isinstance(value, str) else None


def _figure_columns(data):
    """The columns of a table's first data rows that hold numbers (most of their
    cells), where a pivot puts its column dimension (the years) over its measures."""
    numbers, filled = {}, {}
    for _, cells in data[:BAND_SCAN]:
        for column, cell in cells.items():
            filled[column] = filled.get(column, 0) + 1
            if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                numbers[column] = numbers.get(column, 0) + 1
    return {column for column, count in numbers.items() if count >= 0.6 * filled[column]}


def _band(cells, figures, merged):
    """Whether a row is the upper or lower level of a two-level header: every cell a
    label or a year, over the figure columns only, and naming a year or merged over
    a group of columns (an SAP pivot's years over its measures, or under them)."""
    if not cells or any(_band_text(cell.value) is None for cell in cells.values()):
        return False
    if not set(cells) <= figures:
        return False
    return merged or any(_year_cell(cell.value) or _YEAR_IN.search(str(cell.value))
                         for cell in cells.values())


def _spread(cells, merges, number, columns):
    """{column: label} of a group-label row: a merged label over its range, an
    unmerged one over the columns right of it up to the next label (a pivot writes
    the year only over the first measure of its group), within `columns`."""
    out = {}
    starts = sorted(cells)
    for k, column in enumerate(starts):
        text = _band_text(cells[column].value)
        end = next((c2 for c1, r1, c2, r2 in merges
                    if c1 == column and r1 <= number <= r2), None)
        if end is None:
            stop = starts[k + 1] if k + 1 < len(starts) else max(columns | {column}) + 1
            end = column
            while end + 1 < stop and end + 1 in columns:
                end += 1
        for c in range(column, end + 1):
            out[c] = text
    return out


def _join(upper, lower):
    if upper and lower and upper != lower:
        if _YEAR_IN.fullmatch(upper) and _YEAR_IN.search(lower):
            return lower        # "2022" over "2023/2022 arány": the lower label names it
        return upper + " " + lower
    return upper or lower


def _two_level_header(body, merges, above=None):
    """When the header has a row of group labels over (or under) it, the two rows make
    one header: "Revenue" over "Plan" gives "Revenue Plan", the year 2022 over
    "Évérték" and "Azonos időszak" gives "2022 Évérték", "2022 Azonos időszak".
    The group row is the header itself with merged labels over a row of labels (the
    rule before 45/2), or (45/2, AG2) a row right above or below the header whose
    cells sit over the figure columns only and name years or a merged group: an SAP
    pivot's column dimension, its years written as numbers, merged or only over the
    first column of their group. `above`: (row number, cells) of the row above the
    header. Returns (header cells, header row, data start index, the row above used)."""
    number, top = body[0]
    figures = _figure_columns(body[1:])
    if above is not None and above[0] == number - 1:
        row, cells = above
        merged = any(r1 <= row <= r2 and c2 > c1 for c1, r1, c2, r2 in merges)
        if figures and _band(cells, figures, merged):
            spread = _spread(cells, merges, row, figures | set(top))
            header = {column: _Cell(_join(spread.get(column), _label(top[column].value)
                                          if column in top else None))
                      for column in set(top) | set(spread)}
            return header, number, 1, True
    if len(body) < 2 or body[1][0] != number + 1:
        return top, number, 1, False
    sub = body[1][1]
    grouped = any(r1 <= number <= r2 and c2 > c1 for c1, r1, c2, r2 in merges)
    if grouped and all(isinstance(cell.value, str) for cell in sub.values()):
        spread = {column: _label(cell.value) for column, cell in top.items()}
    elif figures and _band(sub, _figure_columns(body[2:]), False) and (
            grouped or len([c for c in top if c in figures]) < len(sub)):
        # the measure over its years ("Nettó árbevétel" over 2022, 2023), written once
        spread = {column: _label(cell.value) for column, cell in top.items()}
        heads = {column: cell for column, cell in top.items() if column in figures}
        spread.update(_spread(heads, merges, number, figures) if heads else {})
    else:
        return top, number, 1, False
    header = {}
    for column in set(spread) | set(sub):
        lower = _band_text(sub[column].value) if column in sub else None
        header[column] = _Cell(_join(spread.get(column), lower))
    return header, body[1][0], 2, False


def _sheet_table(doc, sheet, position, rows, merges, overflow):
    header_at = extract._pick_header([{c: cell.value for c, cell in cells.items()}
                                      for _, cells in rows[:HEADER_SCAN]])
    name = "%s %s" % (doc.stem, sheet.title)
    if header_at is None or header_at + 1 >= len(rows):
        lines = ["Sheet: " + sheet.title] + _render_rows(rows)
        if overflow:
            lines.append("(%d further rows of this sheet were not read)" % overflow)
            doc.truncated = True
        doc.text.append("\n".join(lines))
        return
    notes, body = rows[:header_at], [(n, dict(cells)) for n, cells in rows[header_at:]]
    _fill_merges(body, merges, rows)
    header_cells, header_row, start, used = _two_level_header(
        body, merges, rows[header_at - 1] if header_at else None)
    if used:
        notes = notes[:-1]
    body = body[start:]
    columns = sorted(set(header_cells).union(*(cells for _, cells in body)))
    columns = list(range(columns[0], columns[-1] + 1))
    header = [_label(header_cells[c].value) if c in header_cells else None for c in columns]
    data = [(number, [cells[c].value if c in cells else None for c in columns])
            for number, cells in body]
    percent = []
    for c in columns:
        numbers = [cells[c] for _, cells in body if c in cells
                   and isinstance(cells[c].value, (int, float)) and not isinstance(cells[c].value, bool)]
        if numbers and all("%" in (cell.number_format or "") for cell in numbers):
            percent.append(extract._column_letter(c))
    source = doc.source(sheet=sheet.title, sheet_index=position, header_row=header_row,
                        columns=[extract._column_letter(c) for c in columns],
                        notes=_render_rows(notes), percent_columns=percent)
    if getattr(sheet, "sheet_state", "visible") != "visible":
        source["hidden"] = True
    levels = {number: next((cells[c].indent for c in sorted(cells)
                            if isinstance(cells[c].value, str)), 0) for number, cells in body}
    _finish(doc, name, header, data, source, rows_total=len(data) + overflow,
            footnotes=not overflow, levels=levels)


def _extract_workbook(doc, raw):
    openpyxl = extract._openpyxl()
    if openpyxl is None:
        raise ExtractionError("openpyxl is not installed")
    _check_zip(raw, "Excel")
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 -- damaged or encrypted workbook
        raise ExtractionError("not a readable Excel file: %s" % exc)
    formula_book = None
    try:
        for position, sheet in enumerate(workbook.worksheets, start=1):
            has_formulas, merges = _scan_sheet(workbook, sheet)
            rows, errors, overflow = _read_sheet(sheet, doc.rows_left + HEADER_SCAN + 64)
            if errors:
                doc.warn("error_values", sheet=sheet.title, count=len(errors), cells=_listed(errors))
            if has_formulas and rows:
                if formula_book is None:
                    formula_book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True,
                                                          data_only=False)
                missing = _formulas_without_value(formula_book[sheet.title], rows, rows[-1][0],
                                                  errors)
                if missing:
                    doc.warn("formula_without_value", sheet=sheet.title, count=len(missing),
                             cells=_listed(missing))
            if rows:
                _sheet_table(doc, sheet, position, rows, merges, overflow)
    finally:
        for book in (workbook, formula_book):
            if book is not None:
                try:
                    book.close()
                except Exception:  # noqa: BLE001
                    pass


# --- CSV / TSV ---------------------------------------------------------------------

def _decode(raw):
    for encoding in ("utf-8-sig", "cp1250"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def _delimiter(text, ext):
    """The delimiter that splits most of the first lines into the same
    number (at least two) of fields."""
    if ext == ".tsv":
        return "\t"
    lines = [line for line in text.splitlines() if line.strip()][:20]
    best = (0, 0, ",")
    for delimiter in (";", ",", "\t", "|"):
        widths = [len(next(csv.reader([line], delimiter=delimiter), [])) for line in lines]
        widths = [width for width in widths if width > 1]
        if widths:
            mode = max(sorted(set(widths)), key=widths.count)
            if (widths.count(mode), mode) > best[:2]:
                best = (widths.count(mode), mode, delimiter)
    return best[2]


def _extract_delimited(doc, raw):
    text = _decode(raw)
    try:
        records = list(csv.reader(io.StringIO(text), delimiter=_delimiter(text, doc.ext)))
    except csv.Error as exc:
        doc.warn("csv_unreadable", error=str(exc))
        doc.text.append(text.strip())
        return
    rows = [(number, _trim(record)) for number, record in enumerate(records, start=1)]
    rows = [(number, cells) for number, cells in rows if cells]
    if not rows:
        return
    width = max(len(cells) for _, cells in rows[:HEADER_SCAN])
    if not any(_label_row(cells, width) for _, cells in rows[:HEADER_SCAN]):
        doc.text.append(text.strip())
        return
    _text_table(doc, doc.stem, rows, doc.source(), HEADER_SCAN, footnotes=True)


# --- DOCX and PPTX ----------------------------------------------------------------

def _context(blocks, index, step, limit):
    """Up to `limit` paragraphs from `index` in direction `step`, stopping at
    a table and at CONTEXT_CHARS."""
    out, size = [], 0
    i = index + step
    while 0 <= i < len(blocks) and len(out) < limit and blocks[i][0] == "p":
        if size + len(blocks[i][1]) > CONTEXT_CHARS and out:
            break
        out.append(blocks[i][1])
        size += len(blocks[i][1])
        i += step
    return out[::-1] if step < 0 else out


def _emit_blocks(doc, blocks, where, title=None):
    """blocks: [("p", text) | ("t", grid, header hint)] in reading order.
    Returns the text lines; tables go to the document with their surrounding
    paragraphs. A table's title is `title` or else the paragraph right above it."""
    fixed_title = title
    lines = []
    for index, block in enumerate(blocks):
        kind, item = block[0], block[1]
        if kind == "p":
            lines.append(item)
            continue
        rows = [(number, cells) for number, cells in
                ((n, _trim(row)) for n, row in enumerate(item, start=1)) if cells]
        if not rows or max(len(cells) for _, cells in rows) < 2 or len(rows) < 2:
            # a layout box or a single row: text, not a table
            lines.extend(" | ".join(_unique(_label(c) for c in cells if _label(c)))
                         for _, cells in rows)
            continue
        doc.table_count += 1
        before = _context(blocks, index, -1, CONTEXT_BEFORE)
        after = _context(blocks, index, 1, CONTEXT_AFTER)
        title = fixed_title or (before[-1] if before and len(before[-1]) <= 80 else None)
        name = "%s %s" % (doc.stem, title or "table %d" % doc.table_count)
        lines.append("[Table %d: %s]" % (doc.table_count, title or name))
        source = doc.source(table_index=doc.table_count, title=title,
                            context_before=before, context_after=after, **where)
        _text_table(doc, name, rows, source, TABLE_HEADER_SCAN, footnotes=False,
                    header_hint=block[2] if len(block) > 2 else None)
    return lines


def _bold(cell):
    """True when every run with text in a Word cell is bold, None when the cell is empty."""
    runs = [run for paragraph in cell.paragraphs for run in paragraph.runs if run.text.strip()]
    if not runs:
        return None
    return all(run.bold or (run.bold is None and run.style is not None and run.style.font.bold)
               for run in runs)


def _docx_header_hint(table, qn):
    """The header's row number as the document marks it: a row repeated as
    header on every page, else the first row in bold when the others are
    not. Bold only in the first column means a key-value table: no header
    (0). None when the formatting does not tell."""
    rows = list(table.rows)
    for number, row in enumerate(rows[:TABLE_HEADER_SCAN], start=1):
        properties = row._tr.trPr
        if properties is not None and properties.find(qn("w:tblHeader")) is not None:
            return number
    flags = []
    for row in rows:
        cells = [_bold(cell) for cell in _unique_cells(row)]
        flags.append([flag for flag in cells if flag is not None])
    all_bold = [bool(cells) and all(cells) for cells in flags]
    for number, bold in enumerate(all_bold[:TABLE_HEADER_SCAN], start=1):
        if bold:
            return number if not all(all_bold) else None
    first_column = [cells[0] for cells in flags if cells]
    if len(first_column) >= 2 and all(first_column):
        return 0
    return None


def _unique_cells(row):
    """A Word row's cells, a merged cell once."""
    try:
        cells = row.cells
    except Exception:  # noqa: BLE001 -- irregular grid
        return []
    seen, out = set(), []
    for cell in cells:
        if id(cell._tc) not in seen:
            seen.add(id(cell._tc))
            out.append(cell)
    return out


def _docx_blocks(document, element, blocks, qn, Paragraph, Table):
    for child in element.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
        if tag == "p":
            text = _label(Paragraph(child, document).text)
            if text:
                blocks.append(("p", text))
        elif tag == "tbl":
            table = Table(child, document)
            try:
                grid = [[cell.text for cell in row.cells] for row in table.rows]
            except Exception:  # noqa: BLE001 -- irregular grid: read cell by cell
                grid = [[cell.text for cell in _row_cells(row, qn)] for row in table.rows]
            blocks.append(("t", grid, _docx_header_hint(table, qn)))
        elif tag == "sdt":
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                _docx_blocks(document, content, blocks, qn, Paragraph, Table)


def _row_cells(row, qn):
    from docx.table import _Cell as DocxCell
    return [DocxCell(tc, row) for tc in row._tr.iterchildren(qn("w:tc"))]


def _extract_docx(doc, raw):
    try:
        import docx
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        return _text_only(doc, raw, "python-docx is not installed")
    _check_zip(raw, "Word")
    try:
        document = docx.Document(io.BytesIO(raw))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("not a readable Word file: %s" % exc)
    blocks = []
    _docx_blocks(document, document.element.body, blocks, qn, Paragraph, Table)
    doc.text.append("\n".join(_emit_blocks(doc, blocks, {})))


def _pptx_grid(table):
    rows, columns = len(table.rows), len(table.columns)
    grid = [[None] * columns for _ in range(rows)]
    for r in range(rows):
        for c in range(columns):
            cell = table.cell(r, c)
            if cell.is_spanned:
                continue
            height = cell.span_height if cell.is_merge_origin else 1
            width = cell.span_width if cell.is_merge_origin else 1
            for rr in range(r, min(rows, r + height)):
                for cc in range(c, min(columns, c + width)):
                    grid[rr][cc] = cell.text
    return grid


def _extract_pptx(doc, raw):
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError:
        return _text_only(doc, raw, "python-pptx is not installed")
    _check_zip(raw, "PowerPoint")
    try:
        presentation = Presentation(io.BytesIO(raw))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("not a readable PowerPoint file: %s" % exc)
    slides = []
    for number, slide in enumerate(presentation.slides, start=1):
        title_shape = slide.shapes.title
        title = _label(title_shape.text_frame.text) if title_shape is not None \
            and title_shape.has_text_frame else None
        blocks = [("p", title)] if title else []

        def walk(shapes):
            for shape in shapes:
                try:
                    kind = shape.shape_type
                except NotImplementedError:
                    kind = None
                if kind == MSO_SHAPE_TYPE.GROUP:
                    walk(shape.shapes)
                elif getattr(shape, "has_table", False):
                    blocks.append(("t", _pptx_grid(shape.table)))
                elif getattr(shape, "has_text_frame", False) and (
                        title_shape is None or shape.shape_id != title_shape.shape_id):
                    for paragraph in shape.text_frame.paragraphs:
                        text = _label("".join(run.text for run in paragraph.runs))
                        if text:
                            blocks.append(("p", text))

        walk(slide.shapes)
        lines = _emit_blocks(doc, blocks, {"slide": number, "slide_title": title}, title)
        if title and lines and lines[0] == title:
            lines = lines[1:]
        slides.append("\n".join(["Slide %d%s" % (number, ": " + title if title else "")] + lines))
    doc.text.append("\n\n".join(slides))


# --- OpenDocument (ODT, ODS, ODP) ------------------------------------------------------

def _odf(name, *args):
    """odf_read.<name>(*args) within the unpacking limit of the OOXML formats."""
    try:
        return getattr(odf_read, name)(*args, max_unpacked=MAX_BYTES * UNPACK_RATIO)
    except odf_read.OdfTooLarge as exc:
        raise TooLarge("the OpenDocument file is over the limit: %s" % exc)
    except odf_read.OdfError as exc:
        raise ExtractionError("not a readable OpenDocument file: %s" % exc)


def _odf_blocks(blocks):
    """odf_read blocks as _emit_blocks takes them: paragraphs as one line of text."""
    out = []
    for block in blocks:
        if block[0] == "p":
            text = _label(block[1])
            if text:
                out.append(("p", text))
        else:
            out.append(block)
    return out


def _extract_odt(doc, raw):
    blocks = _odf_blocks(_odf("text_blocks", raw))
    doc.text.append("\n".join(_emit_blocks(doc, blocks, {})))


def _extract_odp(doc, raw):
    slides = []
    for number, (title, blocks) in enumerate(_odf("slides", raw), start=1):
        title = _label(title)
        blocks = ([("p", title)] if title else []) + _odf_blocks(blocks)
        lines = _emit_blocks(doc, blocks, {"slide": number, "slide_title": title}, title)
        if title and lines and lines[0] == title:
            lines = lines[1:]
        slides.append("\n".join(["Slide %d%s" % (number, ": " + title if title else "")] + lines))
    doc.text.append("\n\n".join(slides))


def _extract_ods(doc, raw):
    sheets = _odf("sheets", raw, doc.rows_left + HEADER_SCAN + 64)
    for position, sheet in enumerate(sheets, start=1):
        if sheet.errors:
            doc.warn("error_values", sheet=sheet.title, count=len(sheet.errors),
                     cells=_listed(sheet.errors))
        if sheet.rows:
            _sheet_table(doc, sheet, position, sheet.rows, sheet.merges, sheet.overflow)


# --- e-mail messages and ZIP archives ---------------------------------------------------

def _member_note(sub, member):
    if sub["text"].strip() or sub["tables"]:
        return None
    if any(w.get("code") == "no_text_layer" for w in sub["warnings"]):
        return "no text layer (a scanned PDF)"
    return "no text"


def _extract_container(doc, raw):
    """The message's headers, body and file list, then every readable member
    as a file of its own: its text under "[letter.eml › file.pdf]", its tables
    with that source (`source["file"]`, `["container"]`, `["member"]`), its
    warnings with `member`. A member that cannot be read is listed with the
    reason (warning `member_not_read`); the rows budget is shared."""
    container = extract.open_container(raw, doc.file)
    sections = []
    for member in container.members:
        if not member.readable:
            continue
        try:
            sub = extract_document(member.data, member.name, max_rows=doc.rows_left,
                                   _member=True)
        except ExtractionError as exc:
            member.note = "unreadable: %s" % exc
            continue
        except Exception as exc:  # noqa: BLE001 -- one bad member does not sink the rest
            member.note = "unreadable: %s" % (str(exc) or type(exc).__name__)
            continue
        finally:
            member.data = None
        member.note = _member_note(sub, member)
        label = container.label(member)
        if sub["text"].strip():
            sections.append("[%s]\n%s" % (label, sub["text"].strip()))
        for table in sub["tables"]:
            table["source"].update(file=label, container=doc.file, member=member.name)
            doc.rows_left -= len(table["rows"])
            doc.tables.append(table)
        for warning in sub["warnings"]:
            warning["member"] = member.name
            doc.warnings.append(warning)
        doc.truncated = doc.truncated or sub["truncated"]
    for member in container.members:
        why = member.reason or member.note
        if why:
            doc.warn("member_not_read", member=member.name, reason=why)
        doc.parts.append({"name": member.name, "size": member.size, "read": not why,
                          "reason": why})
    doc.text.append(container.text())
    doc.text.extend(sections)


# --- text only ---------------------------------------------------------------------

def _text_only(doc, raw, reason=None):
    if doc.ext == ".pdf":
        text = extract._extract_pdf(raw, doc.file)
        _pdf_tables(doc, raw)
    elif doc.ext in extract.TEXT_EXTS:
        text = _decode(raw)
    elif doc.ext == ".rtf":
        text = extract.rtf_text(raw)
    else:
        text = extract._extract_markitdown(raw, doc.file)
    text = (text or "").strip()
    if doc.ext == ".pdf" and not text.replace(extract.PAGE_BREAK, "").strip():
        doc.warn("no_text_layer")
    if doc.ext != ".pdf" or not doc.tables:
        doc.warn("text_only", reason=reason or "no tables were found in %s" % doc.ext)
    doc.text.append(text)


# --- entry points ------------------------------------------------------------------

def extract_document(raw, path, max_rows=None, _member=False):
    """The text and tables of one file. `path` only names the file and its
    type; nothing is read from disk. `max_rows` lowers the row budget shared
    by the file's tables (never above RAG_EXTRACT_MAX_ROWS). `_member`: the
    file is inside a message or archive, which is never opened in turn."""
    ext = extract.ext_of(str(path or ""))
    if ext not in SUPPORTED_EXTS or (_member and ext in CONTAINER_EXTS):
        raise UnsupportedFormat("unsupported file type: %s" % (ext or "no extension"))
    raw = raw or b""
    if len(raw) > MAX_BYTES:
        raise TooLarge("the file is %d bytes, the limit is %d" % (len(raw), MAX_BYTES))
    limit = MAX_ROWS if max_rows is None else max(0, min(int(max_rows), MAX_ROWS))
    doc = _Document(path, len(raw), limit)
    if raw:
        if ext in SPREADSHEET_EXTS:
            _extract_workbook(doc, raw)
        elif ext in DELIMITED_EXTS:
            _extract_delimited(doc, raw)
        elif ext == ".docx":
            _extract_docx(doc, raw)
        elif ext == ".pptx":
            _extract_pptx(doc, raw)
        elif ext == ".odt":
            _extract_odt(doc, raw)
        elif ext == ".ods":
            _extract_ods(doc, raw)
        elif ext == ".odp":
            _extract_odp(doc, raw)
        elif ext in CONTAINER_EXTS:
            _extract_container(doc, raw)
        else:
            _text_only(doc, raw)
    return doc.result()


def to_json(value):
    """The extraction result as JSON values: dates as ISO text (a midnight
    datetime as the date alone, as the table engine stores it)."""
    if isinstance(value, dict):
        return {key: to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    if isinstance(value, datetime.datetime):
        if value.time() == datetime.time(0, 0):
            return value.date().isoformat()
        return value.replace(microsecond=0, tzinfo=None).isoformat(sep=" ")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, datetime.timedelta):
        return str(value)
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return value
