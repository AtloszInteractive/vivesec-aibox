"""Rows a step's query repeats, against the rows its sources hold (AJ2).

A travel expense check (7 claims, a policy) listed every item twice in one run out of
three, the same request and files giving a clean table in another: the analyst's query
read the claims twice (a UNION ALL over overlapping tables, a join that matched a row
more than once). A repeated row is no error of the files, so the engine settles it
itself, before any later step reads the table:

- `find` groups the result's identical rows and counts how many times the step's base
  tables (the source tables and the literal results it was derived from, followed back
  through earlier results: `leaves`) hold such a row: a row of a base table holds it when
  it has every one of its values that table writes (at least MIN_VALUES of them). A
  group larger than that count was made by the query: its surplus copies go
  (`surplus`). A group the files hold as often (the same voucher claimed twice in one
  claim) stays. The same row held once by each of two files (a summary sheet beside
  the claims) is reported (`files`), not removed: one file may restate the other.
- A row no base table explains (a list the analyst wrote from the documents' text) is
  checked on the text: an identifier it carries (letters and digits, "SZ-2026/1187")
  written fewer times in the documents than the row is repeated. Without one, the rows
  go only when every row of the result is repeated alike (a list written twice), each
  row an item (MIN_ITEM_VALUES values or more).
- Rows that are not identical but repeat the same base row (a join that matched two
  rules), or carry an identifier more often than the documents' text writes it (a list
  from a PDF joined to itself on its voucher), are `joined`: the analyst is asked once;
  they are never removed by the code.
- `backed` tells an output's identical rows the files hold as often (in their own tables,
  or every identifier the rows carry written as often in the text) from a join's copies,
  for the engine's check of repeated rows (item_checks.repeats): the voucher a PDF claim
  lists twice is data.

Stdlib only.
"""
import re
import unicodedata

MIN_VALUES = 2          # values of a base row a result row must hold to be explained by it
MIN_JOINED_VALUES = 3   # values that tell an item apart, for a join that repeats it
MIN_ITEM_VALUES = 3     # values of a row of a list written twice from the text
MAX_WORK = 4000000      # result rows x base rows past which only repeated rows are looked up
MAX_SHOWN = 8
_CODE = re.compile(r"(?=.*\d)(?=.*[^\W\d_])[\w][\w./-]{2,}", re.UNICODE)
_DATE = re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}\.?$")


def norm(value):
    """A cell compared without differences of case, spacing and number type; None when it
    is empty."""
    if value is None or isinstance(value, bool):
        return None if value is None else ("b", value)
    if isinstance(value, (int, float)):
        if value != value:
            return None
        return ("n", round(float(value), 6))
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip().casefold()
    return ("s", text) if text else None


def leaves(store, names):
    """The base tables of `names`: source tables, and results read from no table (a
    literal list), followed back through earlier results."""
    catalog = {entry["name"]: entry for entry in store.catalog()}
    seen, found, stack = set(), [], list(names or ())
    while stack:
        name = stack.pop()
        entry = catalog.get(name)
        if entry is None or name in seen:
            continue
        seen.add(name)
        upstream = entry.get("sources") or []
        if entry["kind"] == "source" or not upstream:
            found.append(name)
        else:
            stack.extend(upstream)
    return [name for name in catalog if name in found]


def _file(entry):
    source = entry.get("source") or {}
    return str(source.get("container_path") or source.get("path") or source.get("file")
               or entry["name"])


class Bases:
    """The rows of a step's base tables, indexed by value: which base rows hold a result
    row's values."""

    def __init__(self, rows=(), files=()):
        self.rows = [frozenset(row) for row in rows]
        self.files = list(files)
        self.index = {}
        for number, row in enumerate(self.rows):
            for value in row:
                self.index.setdefault(value, []).append(number)

    def held(self, values):
        """(explained values, {file: rows holding them}) of a result row: the most of its
        values one base row holds, and every base row that holds them all, by file."""
        hits = {}
        for value in values:
            for number in self.index.get(value, ()):
                hits[number] = hits.get(number, 0) + 1
        if not hits:
            return frozenset(), {}
        most = max(hits.values())
        if most < MIN_VALUES:
            return frozenset(), {}
        first = min(number for number, count in hits.items() if count == most)
        best = frozenset(values) & self.rows[first]
        counts = {}
        for number, count in hits.items():
            if count >= most and best <= self.rows[number]:
                counts[self.files[number]] = counts.get(self.files[number], 0) + 1
        return best, counts


def base_tables(store, names, sources_only=False):
    """Bases of the base tables of `names` (leaves); with `sources_only` the files' own
    tables only (a literal list the analyst wrote is no evidence of the files)."""
    catalog = {entry["name"]: entry for entry in store.catalog()}
    rows, files = [], []
    for name in leaves(store, names):
        if sources_only and catalog[name]["kind"] != "source":
            continue
        for row in store.table(name)["rows"]:
            rows.append({norm(value) for value in row} - {None})
            files.append(_file(catalog[name]))
    return Bases(rows, files)


def backed(rows, bases, texts=()):
    """The rows of `rows` (normalized, `norm`) repeated no more often than the files hold
    them: in their own tables (`bases`, sources_only) or, by an identifier the row carries,
    in the documents' text (the same voucher claimed twice in a PDF's lines)."""
    texts = [text for _, text in texts or ()]
    groups, carried = {}, {}
    for row in rows:
        groups.setdefault(tuple(norm(value) for value in row), []).append(row)
        for code in _codes(row):
            carried[code] = carried.get(code, 0) + 1
    out = set()
    for key, found in groups.items():
        if len(found) < 2:
            continue
        values = frozenset(value for value in key if value is not None)
        _, counts = bases.held(values)
        codes = _codes(found[0])
        # every identifier the row carries is written as often as the rows carry it
        written = bool(codes) and all(_written(code, texts) >= max(carried[code], len(found))
                                      for code in codes)
        if sum(counts.values()) >= len(found) or written:
            out.add(key)
    return out


def _codes(row):
    return [str(value).strip() for value in row
            if isinstance(value, str) and _CODE.fullmatch(str(value).strip())
            and not _DATE.match(str(value).strip())]


def _written(code, texts):
    folded = code.casefold()
    return sum(str(text or "").casefold().count(folded) for text in texts)


def find(rows, bases, texts=()):
    """{surplus: [row indexes to remove], groups: [{row, copies, kept, why}],
    files: [{row, copies, files}], joined: [{row, copies, held}]} of a result's rows
    (`rows` in stored order) against its base tables (base_tables) and the documents'
    texts [(path, text)]."""
    found = {"surplus": [], "groups": [], "files": [], "joined": []}
    if len(rows) < 2:
        return found
    texts = [text for _, text in texts or ()]
    keys = [tuple(norm(value) for value in row) for row in rows]
    groups = {}
    for index, key in enumerate(keys):
        groups.setdefault(key, []).append(index)
    values = {key: frozenset(value for value in key if value is not None) for key in groups}
    cheap = len(groups) * max(1, len(bases.rows)) <= MAX_WORK
    held = {key: bases.held(values[key]) for key in groups
            if cheap or len(groups[key]) > 1}
    uniform = len(groups) >= 2 and all(len(indexes) > 1 for indexes in groups.values()) and \
        all(len(found_values) >= MIN_ITEM_VALUES for found_values in values.values())
    for key, indexes in groups.items():
        if len(indexes) < 2:
            continue
        first = indexes[0]
        explained, counts = held[key]
        copies, kept, why = len(indexes), None, None
        if counts:
            total = sum(counts.values())
            if copies > total:
                kept, why = total, "base"
            elif len(counts) > 1 and len(explained) >= MIN_JOINED_VALUES and \
                    set(counts.values()) == {1}:
                # one item, once in each of two files: one may restate the other
                found["files"].append({"row": list(rows[first]), "copies": copies,
                                       "files": sorted(counts)})
        else:
            written = min((_written(code, texts) for code in _codes(rows[first])), default=0)
            if written and written < copies:
                kept, why = written, "text"
            elif uniform and not written:
                kept, why = 1, "uniform"
        if kept is not None:
            found["surplus"] += indexes[kept:]
            found["groups"].append({"row": list(rows[first]), "copies": copies, "kept": kept,
                                    "why": why})
    gone = set(found["surplus"])
    by_held = {}
    for index, key in enumerate(keys):
        if index in gone or key not in held:
            continue
        explained, counts = held[key]
        if counts and len(explained) >= MIN_JOINED_VALUES:
            by_held.setdefault(explained, []).append(index)
    for indexes in by_held.values():
        total = sum(held[keys[indexes[0]]][1].values())
        if len({keys[index] for index in indexes}) > 1 and len(indexes) > total:
            found["joined"].append({"row": list(rows[indexes[0]]), "copies": len(indexes),
                                    "held": total})
    # rows no table of the files explains (a list written from the text): an identifier
    # the text writes fewer times than the rows carry it, the rows not all alike (a list
    # joined to itself on a voucher, two verdicts of one item)
    by_code = {}
    for index, key in enumerate(keys):
        if index not in gone and not (held.get(key) or (None, None))[1]:
            for code in _codes(rows[index]):
                by_code.setdefault(code, []).append(index)
    for code, indexes in by_code.items():
        written = _written(code, texts)
        if written and len(indexes) > written and len({keys[i] for i in indexes}) > 1:
            found["joined"].append({"row": list(rows[indexes[0]]), "copies": len(indexes),
                                    "held": written})
    found["surplus"].sort()
    return found


def shown(row, limit=6):
    """A row as the prompts and the controls name it."""
    cells = [str(value) for value in row if value not in (None, "")]
    return " | ".join(cells[:limit]) + (" | ..." if len(cells) > limit else "")
