"""Identifiers kept whole (AK6, 53/9).

The English business trip settlement (O4 of the 67/68 round) listed the voucher
numbers of the claims as "-2611-131" where both the claims and the register write
"B-2611-131": the letter prefix was lost on the way, so 38 claim items were "not in
the register" and 23 register items "missing", for every one of the 7 people. Two
checks over the result, in the code and not in the model's hands:

- `lost_prefix`: a cell of an output that no source holds, but that a source
  identifier holds after a letter prefix ("-2611-131" / "B-2611-131"): the
  identifier was cut. Names the cells and the identifiers they were cut from.
- `forms`: two source columns holding the same identifiers in different forms
  ("B-2611-131" on one side, "2611-131" on the other, systematically: next to none
  of the values is the same as written, most are once the letter prefix is left
  out), when an output lists identifiers of them. Such a result lists items as
  missing that the other side holds under its own form of the identifier; the
  finding names the forms, so the comparison is made on the full identifier (or the
  one form both sides share, said so) and no gap is invented from the forms.

Both read the source tables only as they are, never change a value.
Stdlib only.
"""
import re
import unicodedata

MAX_ROWS = 20000
MIN_VALUES = 3
MAX_LENGTH = 40
MAX_LISTED = 8
SHARED_SHARE = 0.5      # of the smaller side's identifiers equal once the prefix is left out
WRITTEN_SHARE = 0.2     # of them equal as written, at most, for the forms to differ
IDENTIFIER_SHARE = 0.8  # of a column's values that read like identifiers

_IDENTIFIER = re.compile(r"^(?:[^\W\d_]{1,6}[\s./_-]?)?\d[\w./_-]*$")
_PREFIX = re.compile(r"^[^\W\d_]{1,6}[\s./_-]*(?=\d)")
_SEPARATORS = re.compile(r"[\s./_-]+")


def fold(value):
    """An identifier as it is compared: no case, accents or spacing, one separator."""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold().strip()
    return _SEPARATORS.sub("-", text)


def bare(value):
    """The identifier without its letter prefix ("b-2611-131" gives "2611-131")."""
    return _PREFIX.sub("", fold(value), count=1)


def _identifier_columns(headers, rows):
    """[(header, {folded value: value})] of the columns that hold identifiers: short
    texts with digits, most of the column's texts, at least MIN_VALUES different."""
    found = []
    for index, header in enumerate(headers):
        values = {}
        texts = matching = 0
        for row in rows:
            value = row[index] if index < len(row) else None
            if not isinstance(value, str) or not value.strip():
                continue
            texts += 1
            text = value.strip()
            if len(text) <= MAX_LENGTH and _IDENTIFIER.match(text):
                matching += 1
                values[fold(text)] = text
        if len(values) >= MIN_VALUES and matching >= IDENTIFIER_SHARE * texts:
            found.append((str(header), values))
    return found


def _holders(tables):
    """[(table, header, {folded: value}, {bare: [folded]})] of every identifier column."""
    held = []
    for name, headers, rows in tables:
        if len(rows) > MAX_ROWS:
            continue
        for header, values in _identifier_columns(headers, rows):
            keys = {}
            for key in values:
                keys.setdefault(bare(key), []).append(key)
            held.append((name, header, values, keys))
    return held


def _output_cells(outputs):
    for output in outputs:
        for row in output.get("rows") or []:
            for value in row:
                if isinstance(value, str) and value.strip():
                    yield output.get("name") or "", value.strip()


def lost_prefix(tables, outputs):
    """[(title, [(cell, identifier it was cut from)])]: cells of an output that no
    source identifier column holds as written, but one holds with a letter prefix."""
    written = set()
    cut = {}
    for _, _, values, _ in _holders(tables):
        written.update(values)
        for key, text in values.items():
            match = _PREFIX.match(key)
            if match:
                cut.setdefault(key[match.end():], text)
    found = {}
    for title, cell in _output_cells(outputs):
        key = fold(cell)
        origin = cut.get(key.lstrip("-"))
        # "-2611-131" or "2611-131" of "B-2611-131": written in no source, cut from one
        if origin and key not in written and len(cell) <= MAX_LENGTH:
            found.setdefault(title, {})[cell] = origin
    return [(title, sorted(cells.items())[:MAX_LISTED]) for title, cells in found.items()]


def _unprefixed(holder):
    """True when no identifier of the column has a letter prefix. Two sources that write
    prefixes of their own (B-... and T-...) are two series, not one identifier in two forms."""
    return all(key == bare_key for bare_key, keys in holder[3].items() for key in keys)


def forms(tables, outputs):
    """[(title, [(table / column, table / column, example, example)])]: pairs of source
    identifier columns of different tables that hold the same identifiers in different
    forms, with an output that lists identifiers of them."""
    held = _holders(tables)
    if len(held) < 2:
        return []
    listed = {}
    for title, cell in _output_cells(outputs):
        listed.setdefault(fold(cell), set()).add(title)
    found = {}
    for first in range(len(held)):
        for second in range(first + 1, len(held)):
            a, b = held[first], held[second]
            if a[0] == b[0]:
                continue
            smaller = min(len(a[2]), len(b[2]))
            written = len(set(a[2]) & set(b[2]))
            shared = len(set(a[3]) & set(b[3]))
            if smaller < MIN_VALUES or written > WRITTEN_SHARE * smaller or \
                    shared < SHARED_SHARE * smaller or not (_unprefixed(a) != _unprefixed(b)):
                continue
            key = next(key for key in a[3] if key in b[3])
            left, right = a[2][a[3][key][0]], b[2][b[3][key][0]]
            if left == right:
                continue
            for title in {t for value in list(a[2]) + list(b[2]) for t in listed.get(value, ())}:
                found.setdefault(title, []).append(
                    ("%s.%s" % (a[0], a[1]), "%s.%s" % (b[0], b[1]), left, right))
    return [(title, pairs[:MAX_LISTED]) for title, pairs in found.items()]
