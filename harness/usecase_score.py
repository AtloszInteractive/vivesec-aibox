"""Scoring one use case result against its etalon (agent use case test set).

The test set (docs/usecase, local only) gives every use case a source folder,
a test prompt, the expected findings as free text (the "key checks") and, in
the v2 set, the expected tables as a workbook. A result is what the box
produced: its text and its tables.

  tables      Every etalon row is looked up in the result by its key cells
              (a table row, or a line of the text). Its other cells are
              compared by VALUE, whatever the result calls its columns:
              numbers within the set's tolerance (HUF +-1, percent +-0.1
              points), short labels and dates as text. A free-text cell counts
              only through the identifiers it names. The figures are counted
              apart as well: they are what was computed, the rest is wording.
  key checks  The identifiers and figures an expected finding names must occur
              in the result. A missing one means the finding is not there; all
              of them present does not prove the statement was made, or made
              the right way round. The covered share is therefore an UPPER
              bound, and the manual column of the index sheet still decides.

Nothing here judges wording, reasoning or the forbidden outputs.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MONEY_TOLERANCE = 1.0       # HUF
PERCENT_TOLERANCE = 0.1     # percentage points
# A figure below this says too little to anchor a finding ("6 db").
MIN_ANCHOR_NUMBER = 10
LABEL_MAX_CHARS = 40
LABEL_MAX_WORDS = 4
# A result cell shorter than its key ("AluForm Kft." for "A - AluForm Kft.").
MIN_PARTIAL_KEY = 4
KEY_MAX_CHARS = 80
MAX_KEY_COLUMNS = 3
MAX_LISTED = 20
TEXT_LINES = -1

_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-")
_TOKEN_RE = re.compile(r"[^\W_]+(?:[-/.][^\W_]+)*")
_DATE_RE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")
# "2025-ös", "100-as": a number with a Hungarian suffix, not an identifier.
_SUFFIXED_RE = re.compile(r"\d+-[^\W\d_]{1,4}")
_NUMBER_RE = re.compile(
    r"(?<![\w.,])[-+]?(?:\d{1,3}(?:[ .,]\d{3}(?!\d))+|\d+)(?:[.,]\d+)?(?:\s?%)?")
_MONEY_HEADER_RE = re.compile(r"\b(huf|ft)\b")
_RULE_CELL_RE = re.compile(r":?-{2,}:?")


def norm(value) -> str:
    """Text as it is compared: one kind of dash and space, case folded."""
    text = unicodedata.normalize("NFKC", "" if value is None else str(value))
    return " ".join(text.translate(_DASHES).split()).casefold()


def _is_identifier(token: str) -> bool:
    if _DATE_RE.fullmatch(token):
        return True
    if _SUFFIXED_RE.fullmatch(token):
        return False
    return any(c.isdigit() for c in token) and any(c.isalpha() for c in token)


def identifiers(text) -> list[str]:
    """Codes and dates a text names ("TI-09011", "2026-12-01"), without repeats."""
    found = [t for t in _TOKEN_RE.findall(norm(text)) if _is_identifier(t)]
    return list(dict.fromkeys(found))


@dataclass(frozen=True)
class Number:
    # "1,234" reads as 1.234 or as 1234: both are kept.
    values: tuple
    percent: bool = False
    decimals: int = 0


def _read_number(token: str):
    percent = token.endswith("%")
    body = token.rstrip("%").strip()
    sign = -1.0 if body.startswith("-") else 1.0
    digits = body.lstrip("+-").replace(" ", "")
    marks = [c for c in digits if c in ".,"]
    if not marks:
        readings = [(digits, "")]
    elif "." in marks and "," in marks:
        last = max(digits.rfind("."), digits.rfind(","))
        readings = [(digits[:last].replace(".", "").replace(",", ""), digits[last + 1:])]
    elif len(marks) > 1:
        readings = [(digits.replace(marks[0], ""), "")]
    else:
        whole, fraction = digits.split(marks[0])
        readings = [(whole, fraction)]
        if len(fraction) == 3 and len(whole) <= 3 and " " not in body:
            readings.append((whole + fraction, ""))
    try:
        values = tuple(sign * float(w + ("." + f if f else "")) for w, f in readings)
    except ValueError:
        return None
    return Number(values, percent, len(readings[0][1]))


def numbers(value) -> list[Number]:
    """The figures of a cell or a text; codes and dates are not figures."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        text = repr(float(value))
        decimals = 0 if "e" in text or float(value).is_integer() else len(text.split(".")[1])
        return [Number((float(value),), False, decimals)]
    masked = _TOKEN_RE.sub(lambda m: " " if _is_identifier(m.group()) else m.group(), norm(value))
    found = (_read_number(m.group()) for m in _NUMBER_RE.finditer(masked))
    return [n for n in found if n is not None]


def _tolerance(expected: Number, header: str) -> float:
    if expected.percent:
        return PERCENT_TOLERANCE
    if abs(expected.values[0]) >= 1000 or _MONEY_HEADER_RE.search(norm(header)):
        return MONEY_TOLERANCE
    return 0.5 * 10 ** -expected.decimals if expected.decimals else 0.0


def same_number(expected: Number, found: Number, header: str = "") -> bool:
    want = expected.values[0]
    limit = _tolerance(expected, header) + 1e-9
    for value in found.values:
        if abs(value - want) <= limit:
            return True
        # 0.937 for an expected 93.7%
        if expected.percent and not found.percent and abs(value * 100 - want) <= limit:
            return True
    return False


def cell_kind(value) -> str:
    """empty | number | label | text"""
    if value is None:
        return "empty"
    if isinstance(value, bool):
        return "label"
    if isinstance(value, (int, float)):
        return "number"
    text = norm(value)
    if text in ("", "-"):
        return "empty"
    if _NUMBER_RE.fullmatch(text):
        return "number"
    if len(text) <= LABEL_MAX_CHARS and len(text.split()) <= LABEL_MAX_WORDS:
        return "label"
    return "text"


@dataclass
class Table:
    name: str
    columns: list
    rows: list


@dataclass
class Result:
    text: str = ""
    tables: list = field(default_factory=list)

    def full_text(self) -> str:
        parts = [self.text]
        for table in self.tables:
            parts.append(" | ".join(str(c) for c in table.columns))
            parts.extend(" | ".join("" if c is None else str(c) for c in row)
                         for row in table.rows)
        return "\n".join(parts)


@dataclass
class EtalonSheet:
    name: str
    header: list
    rows: list


def _split_row(line: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [c.strip().replace("**", "").replace("`", "") for c in cells]


def _is_table_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and stripped.count("|") >= 2


def tables_of_markdown(text: str) -> list[Table]:
    tables, block = [], []
    for line in (text or "").splitlines() + [""]:
        if _is_table_line(line):
            block.append(_split_row(line))
            continue
        rows = [r for r in block if not all(_RULE_CELL_RE.fullmatch(c) or not c for c in r)]
        if rows:
            tables.append(Table("", rows[0], rows[1:]))
        block = []
    return tables


def result_from(payload) -> Result:
    """A result from the box's answer (markdown text) or from a result
    description: {"text"|"answer", "tables": [{name, columns, rows}]}."""
    if isinstance(payload, str):
        return Result(payload, tables_of_markdown(payload))
    text = str(payload.get("text") or payload.get("answer") or "")
    given = payload.get("tables")
    if not isinstance(given, list):
        return Result(text, tables_of_markdown(text))
    tables = []
    for item in given:
        columns = list(item.get("columns") or [])
        rows = [[row.get(c) for c in columns] if isinstance(row, dict) else list(row)
                for row in item.get("rows") or []]
        tables.append(Table(str(item.get("name") or ""), columns, rows))
    return Result(text, tables)


class _Row:
    def __init__(self, table: int, cells):
        self.table = table
        self.cells = [c for c in (norm(cell) for cell in cells) if c]
        self.text = " | ".join(self.cells)
        self.numbers = [n for cell in cells for n in numbers(cell)]
        self.ids = set(identifiers(self.text))


def _candidate_rows(result: Result) -> list[_Row]:
    rows = [_Row(i, row) for i, table in enumerate(result.tables) for row in table.rows]
    for line in result.text.splitlines():
        if line.strip() and not _is_table_line(line):
            rows.append(_Row(TEXT_LINES, [line]))
    return rows


def _within(short: str, long_: str) -> bool:
    return re.search(r"(?<![^\W_])%s(?![^\W_])" % re.escape(short), long_) is not None


def _has_label(expected: str, row: _Row) -> bool:
    if not expected:
        return False
    for cell in row.cells:
        if cell == expected or (len(expected) >= 2 and _within(expected, cell)):
            return True
        if row.table != TEXT_LINES and MIN_PARTIAL_KEY <= len(cell) < len(expected) \
                and len(cell) * 2 >= len(expected) and _within(cell, expected):
            return True
    return False


def key_columns(sheet: EtalonSheet) -> list[int]:
    """The columns that name a row: the first short-text columns that tell the
    rows apart. A typed number in front (a rank, a row number) names nothing;
    the first column may be a longer name."""
    def names_rows(column: int) -> bool:
        cells = [row[column] if column < len(row) else None for row in sheet.rows]
        if not cells or not all(isinstance(cell, str) for cell in cells):
            return False
        if all(cell_kind(cell) in ("label", "number") for cell in cells):
            return True
        return column == 0 and all(0 < len(norm(cell)) <= KEY_MAX_CHARS for cell in cells)

    usable = [c for c in range(len(sheet.header)) if names_rows(c)]
    for size in range(1, min(MAX_KEY_COLUMNS, len(usable)) + 1):
        keys = usable[:size]
        if len({tuple(norm(row[c]) for c in keys) for row in sheet.rows}) == len(sheet.rows):
            return keys
    return usable[:1] or [0]


def _expected_cells(sheet: EtalonSheet, row, keys) -> list:
    expected = []
    for column, value in enumerate(row):
        if column in keys:
            continue
        header = str(sheet.header[column]) if column < len(sheet.header) else ""
        kind = cell_kind(value)
        if kind == "number":
            found = numbers(value)
            if found:
                expected.append(("number", found[0], header))
        elif kind == "label":
            expected.append(("label", norm(value), header))
        elif kind == "text":
            names = identifiers(value)
            if names:
                expected.append(("names", names, header))
    return expected


def _hits(expected: list, row: _Row) -> tuple:
    """(cells matched, of them figures)"""
    free = list(row.numbers)
    hits = figures = 0
    for kind, want, header in expected:
        if kind == "number":
            match = next((n for n in free if same_number(want, n, header)), None)
            if match is not None:
                free.remove(match)
                hits += 1
                figures += 1
        elif kind == "label":
            hits += _has_label(want, row)
        else:
            hits += all(name in row.ids for name in want)
    return hits, figures


@dataclass
class SheetScore:
    name: str
    rows: int = 0
    rows_found: int = 0
    cells: int = 0
    cells_ok: int = 0
    # The figures among the cells: what the agent computes. The rest (labels,
    # names) is wording, often copied from the sources.
    number_cells: int = 0
    number_cells_ok: int = 0
    # Rows of the result table that holds most of the matches and match nothing.
    extra_rows: int | None = None
    missing: list = field(default_factory=list)


def _main_table(candidates, keys_of_rows, result: Result):
    """The result table a sheet is compared with: the one that names most of
    its rows; of several, the smallest (a detail table repeats the keys of a
    summary)."""
    named = {}
    for key in keys_of_rows:
        tables = {c.table for c in candidates
                  if c.table != TEXT_LINES and all(_has_label(k, c) for k in key)}
        for table in tables:
            named[table] = named.get(table, 0) + 1
    if not named:
        return None
    return max(named, key=lambda t: (named[t], -len(result.tables[t].rows)))


def score_sheet(sheet: EtalonSheet, result: Result) -> SheetScore:
    candidates = _candidate_rows(result)
    keys = key_columns(sheet)
    row_keys = [[norm(row[c]) if c < len(row) else "" for c in keys] for row in sheet.rows]
    main = _main_table(candidates, row_keys, result)
    score = SheetScore(sheet.name)
    used, from_main = set(), 0
    for row, key in zip(sheet.rows, row_keys):
        expected = _expected_cells(sheet, row, keys)
        score.rows += 1
        score.cells += len(expected)
        score.number_cells += sum(1 for kind, _, _ in expected if kind == "number")
        best, best_rank, best_figures = None, None, 0
        for index, candidate in enumerate(candidates):
            if index in used or not all(_has_label(k, candidate) for k in key):
                continue
            hits, figures = _hits(expected, candidate)
            rank = (hits, candidate.table == main)
            if best_rank is None or rank > best_rank:
                best, best_rank, best_figures = index, rank, figures
        if best is None:
            if len(score.missing) < MAX_LISTED:
                score.missing.append(" / ".join(key))
            continue
        used.add(best)
        score.rows_found += 1
        score.cells_ok += best_rank[0]
        score.number_cells_ok += best_figures
        from_main += candidates[best].table == main
    if main is not None:
        score.extra_rows = len(result.tables[main].rows) - from_main
    return score


@dataclass
class Check:
    text: str
    anchors: int
    found: int
    missing: list

    @property
    def status(self) -> str:
        if not self.anchors:
            return "manual"
        if self.found == self.anchors:
            return "covered"
        return "partial" if self.found else "missing"


def score_checks(statements, result: Result) -> list[Check]:
    text = result.full_text()
    names = set(identifiers(text))
    figures = numbers(text)
    checks = []
    for statement in statements:
        wanted_names = identifiers(statement)
        wanted_figures = [n for n in numbers(statement)
                          if n.percent or n.decimals or abs(n.values[0]) >= MIN_ANCHOR_NUMBER]
        missing = [name for name in wanted_names if name not in names]
        for figure in wanted_figures:
            if not any(same_number(figure, found) for found in figures):
                missing.append("%g%s" % (figure.values[0], "%" if figure.percent else ""))
        total = len(wanted_names) + len(wanted_figures)
        checks.append(Check(str(statement), total, total - len(missing), missing))
    return checks


def score_case(result: Result, sheets, statements) -> dict:
    sheet_scores = [score_sheet(sheet, result) for sheet in sheets]
    checks = score_checks(statements, result)
    count = lambda status: sum(1 for c in checks if c.status == status)
    return {
        "tables": {
            "rows": sum(s.rows for s in sheet_scores),
            "rows_found": sum(s.rows_found for s in sheet_scores),
            "cells": sum(s.cells for s in sheet_scores),
            "cells_ok": sum(s.cells_ok for s in sheet_scores),
            "number_cells": sum(s.number_cells for s in sheet_scores),
            "number_cells_ok": sum(s.number_cells_ok for s in sheet_scores),
            "sheets": [vars(s) for s in sheet_scores],
        },
        "checks": {
            "total": len(checks), "covered": count("covered"), "partial": count("partial"),
            "missing": count("missing"), "manual": count("manual"),
            "items": [{"text": c.text, "status": c.status, "anchors": c.anchors,
                       "found": c.found, "missing": c.missing} for c in checks],
        },
    }
