"""A small table the chat found in passages, given whole and once (42/2, AE2, UC39).

"Mennyi a Kőröshegyi Asztalosüzem Kft. októberi nem számlázott, felülvizsgálandó
többlete forintban, és mennyi az ügyfél fedezete?" The search returned five passages of
the 22-row time sheet: two of them carried the same "T-200 6,5 óra" row (the RAG's row
overlap), and the client's first rows were in none. The answer counted the T-200 row
twice (393 500, 430 400 Ft) and its margin had no hours to start from.

Here every table file (CSV, TSV, a workbook) the passages come from is read back whole
from the index; when it is small enough (`limit` characters), its passages give way to
one passage at the place of the first: its `Columns:` line and every row once, verbatim,
in the file's order. The overlap a chunk repeats from the one before is read once (as
register_tally.read_rows does); rows the file itself repeats stay. A table the index
holds only in part, or a bigger one, keeps its passages. Stdlib only.
"""
import re

import register_tally

TABLE_EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".csv", ".tsv")
DEFAULT_LIMIT = 8000
MAX_FILES = 4
# AK15 (test 21): "Why are customers returning our products?" read 6 rows of a return
# log of a hundred: a log over DEFAULT_LIMIT kept its passages, and the answer gave the
# wrong reasons. The table the question is about (FOCUS_SHARE of the passages or more
# come from it) is given whole up to FOCUS_LIMIT characters, with the box's own count
# of its rows and, per category column, of its rows and amounts by value
# (register_tally's breakdowns), the values and the currency as the file writes them.
FOCUS_LIMIT = 40000
FOCUS_SHARE = 0.5
_HEAD = re.compile(r"^(?:Sheet: |Columns: |\[.*\]$)")
_NOT_INDEXED = re.compile(r"^\[\d+ (?:more )?rows? not indexed")


def _extension(path):
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return "." + name.rsplit(".", 1)[-1] if "." in name else ""


def _lines(text):
    """(header lines, body lines) of one chunk."""
    lines = [line.strip() for line in (text or "").split("\n") if line.strip()]
    head = []
    while lines and _HEAD.match(lines[0]):
        head.append(lines.pop(0))
    return head, lines


def merge(contexts):
    """The text of a table's chunks (in reading order) with every row once, or None
    when a chunk is no table chunk or rows were not indexed."""
    parts, previous, order = {}, {}, []
    for context in contexts or ():
        head, body = _lines(context.get("text"))
        if not any(line.startswith("Columns: ") for line in head):
            return None
        if any(_NOT_INDEXED.match(line) for line in body):
            return None
        key = (context.get("page_number"), tuple(head))
        if key not in parts:
            parts[key] = []
            order.append(key)
        tail = previous.get(key) or []
        skip = 0
        for n in range(min(len(tail), len(body)), 0, -1):
            if tail[-n:] == body[:n]:
                skip = n
                break
        parts[key].extend(body[skip:])
        previous[key] = body
    if not order:
        return None
    return "\n\n".join("\n".join(list(key[1]) + parts[key]) for key in order)


def tally_lines(chunks):
    """The box's count lines of a table read whole (AK15): its rows, and per category
    column (register_tally._breakdowns) the rows and the sum of its first amount column
    by value; [] when it is no table register_tally reads."""
    out = []
    for sheet in register_tally.read_rows(chunks):
        if not sheet.rows or sheet.not_indexed:
            continue
        label = (" (%s)" % sheet.name) if sheet.name else ""
        amounts = register_tally._amount_columns(sheet, set())
        amount = amounts[0] if amounts else None
        total = ""
        if amount is not None:
            values = [register_tally.parse_amount(row.get(amount)) for row in sheet.rows]
            total = ", %s total %s" % (amount, register_tally.format_amount(
                sum(v for v in values if v is not None)))
        out.append("[Box count%s: %d rows, every row of the table%s]"
                   % (label, len(sheet.rows), total))
        for breakdown in register_tally._breakdowns(sheet, sheet.rows, amount, set(amounts),
                                                    []):
            parts = []
            for group in breakdown["groups"]:
                part = "%s: %d rows" % (group["value"], group["count"])
                if amount is not None:
                    part += ", %s %s" % (amount, register_tally.format_amount(group["sum"]))
                parts.append(part)
            out.append("[Box count by %s: %s]" % (breakdown["column"], "; ".join(parts)))
    return out


def focus_of(contexts):
    """The table file FOCUS_SHARE of the passages or more come from, or None."""
    counted = [c for c in contexts or () if not c.get("origin")]
    count = {}
    for context in counted:
        path = context.get("source_path") or ""
        if path and _extension(path) in TABLE_EXTENSIONS:
            count[path] = count.get(path, 0) + 1
    if not count:
        return None
    path = max(count, key=lambda p: (count[p], p))
    return path if count[path] >= FOCUS_SHARE * len(counted) else None


def whole(contexts, read, limit=DEFAULT_LIMIT, focus_limit=FOCUS_LIMIT):
    """(contexts, [paths given whole]). `read(path)` returns (the file's chunks in reading
    order, its document record) or ([], None). The table the passages are about
    (focus_of) is given up to `focus_limit` characters, with tally_lines()."""
    if not limit or not contexts:
        return contexts, []
    focus = focus_of(contexts) if focus_limit else None
    paths = []
    for context in contexts:
        path = context.get("source_path") or ""
        if (path and path not in paths and _extension(path) in TABLE_EXTENSIONS
                and not context.get("origin") and "Columns: " in str(context.get("text") or "")):
            paths.append(path)
    replaced = {}
    for path in paths[:MAX_FILES]:
        chunks, document = read(path)
        if not chunks or document is None or (document or {}).get("truncated"):
            continue
        text = merge(chunks)
        if text is None or len(text) > (max(limit, focus_limit) if path == focus else limit):
            continue
        if path == focus:
            text = "\n".join([text] + tally_lines(chunks))
        replaced[path] = text
    if not replaced:
        return contexts, []
    out, placed = [], set()
    for context in contexts:
        path = context.get("source_path") or ""
        if path not in replaced or context.get("origin"):
            out.append(context)
            continue
        if path in placed:
            continue
        placed.add(path)
        out.append(dict(context, text=replaced[path], whole_table=True))
    return out, sorted(replaced)
