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

TABLE_EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".csv", ".tsv")
DEFAULT_LIMIT = 8000
MAX_FILES = 4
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


def whole(contexts, read, limit=DEFAULT_LIMIT):
    """(contexts, [paths given whole]). `read(path)` returns (the file's chunks in reading
    order, its document record) or ([], None)."""
    if not limit or not contexts:
        return contexts, []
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
        if text is None or len(text) > limit:
            continue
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
