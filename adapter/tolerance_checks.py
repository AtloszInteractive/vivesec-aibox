"""Measuring points beyond their tolerance, read by the code (AL4).

The 22nd test (.69) asked for the devices whose calibration certificate holds a
measuring point out of tolerance: the multimeter ME-10 read 253 V at 230 V, "+23 V"
against "±2 V", and the Hungarian result left it out three times out of three, "done".
The certificates are documents: a PDF's table comes as text, its columns one under the
other, a Word table as a table of its own, and the model pairs them by hand. The engine
reads them itself:

    points(store, texts, skip, earlier)
        [{"item", "file", "deviation", "tolerance"}]: the documents (and their tables)
        that state a tolerance ("Tűrés: ±0,05 mm", "Permissible error: ±2 V",
        "Toleranz ±0,5 °C"; else the tolerance of the item's row in a source table) and a
        signed deviation of the same unit beyond it ("+23 V" against "±2 V"); the item
        is the key value of a source table the document is about (latest_records). A
        document that is an earlier record of its item (`earlier`, a superseded
        certificate) is left out: the latest record decides.
    asked(request)          whether the request asks about tolerances
    missing(found, outputs) the items of `found` no output row names
    prompt_lines(found)     the facts for the prompts

Only explicit deviations are read: a point given as nominal and measured value alone
is the model's to compute. A deviation equal to the tolerance is within it.

Stdlib only.
"""
import re

import item_checks
import latest_records

MAX_ITEMS = 20

# A label of a tolerance (folded, four languages).
_TOLERANCE = re.compile(
    r"\btures|toleran|megengedett (?:elteres|hiba)|hibahatar|permissible|"
    r"maximum (?:permissible )?error|\bmpe\b|accuracy|fehlergrenze|zulassige abweichung|"
    r"tilladt afvigelse|maksimal fejl|noyagtighed")
# A label of a deviation column.
_DEVIATION = re.compile(r"elteres|hiba\b|deviation|error|abweichung|fehler|afvigelse|fejl")
_UNIT = r"(°\s?[CF]|%|[^\W\d_]{1,4}(?:/[^\W\d_]{1,4})?)"
_PLUS_MINUS = re.compile(r"(?:\u00b1|\+\s?/\s?-|\+-)\s?(\d+(?:[.,]\d+)?)\s?" + _UNIT +
                         r"(?![^\W\d_])")
_SIGNED = re.compile(r"(?<![\w.,])([+\-\u2212\u2013])\s?(\d+(?:[.,]\d+)?)\s?" + _UNIT +
                     r"(?![^\W\d_])")
_ANY = re.compile(r"(?<![\w.,])([+\-\u2212\u2013]?)\s?(\d+(?:[.,]\d+)?)\s?" + _UNIT +
                  r"(?![^\W\d_])")
_ASKED = re.compile(r"\btures|toleran|megengedett elteres|out of spec|abweichung|afvigelse|"
                    r"tilladt|zulassig")

# 55/1 (O6): a certificate's measuring table comes out of a PDF as text, its columns one
# under the other: the header line holds the column's label and unit ("Eltérés (V)",
# "Megengedett eltérés (± V)"), the values are bare numbers on the lines below it. A line
# that is only a number (a sign, digits, a decimal comma or point) is such a value.
_BARE = re.compile(r"^[+\-\u2212\u2013]?\s?\d+(?:[.,]\d+)?$")
# The unit of a column header, in parentheses ("Eltérés (V)", "Megengedett eltérés (± V)").
_PAREN = re.compile(r"\(([^)]*)\)")


def _number(text):
    return float(text.replace(",", "."))


def _unit(text):
    # A unit written as a ratio keeps only its numerator ("0-10 bar" reads as "/bar"):
    # the comparison is unit-blind on the slash, so "/bar" pairs with "bar".
    units = re.sub(r"\s+", "", text).casefold().split("/")
    return units[-1]


def asked(request):
    return bool(_ASKED.search(item_checks.fold(request)))


def _tolerances(text):
    """{unit: [(value, shown)]} of the tolerances a text states on a tolerance's line."""
    found = {}
    for line in str(text or "").splitlines():
        plain = latest_records._plain(line)
        if not _TOLERANCE.search(item_checks.fold(plain)):
            continue
        for m in _PLUS_MINUS.finditer(plain):
            found.setdefault(_unit(m.group(2)), []).append(
                (_number(m.group(1)), m.group(0).strip()))
    return found


def _deviations(text, signed=True):
    """[(unit, value, as written)] of the deviations a text writes."""
    pattern = _SIGNED if signed else _ANY
    out = []
    for m in pattern.finditer(latest_records._plain(text)):
        sign = -1 if m.group(1) in ("-", "\u2212", "\u2013") else 1
        out.append((_unit(m.group(3)), sign * _number(m.group(2)), m.group(0).strip()))
    return out


def _columns(text):
    """({unit: [(value, shown)]}, [(unit, value, shown)]) of a certificate whose measuring
    table comes out of a PDF as text, its columns one under the other (55/1, O6).

    The header of a column holds its label and unit ("Eltérés (V)", "Megengedett eltérés
    (± V)"); the values are bare numbers on the lines below it, until the next header. A
    header that names a tolerance ("megengedett eltérés", "±", a tolerance label) is a
    tolerance column; one that names a deviation but not a tolerance ("eltérés") is a
    deviation column; any other header (a nominal or a measured value, "pont") ends the
    run. A header may wrap over two lines ("Megengedett " / "eltérés (± V)"): each of its
    lines is read on its own, and a line naming a tolerance keeps the column a tolerance
    one. A header may also merge two columns into one line ("Eltérés (bar) Megengedett "):
    the unit of such a line is the unit of its last parenthesis, and the run below it is
    read as deviations first, then tolerances, in the order the values come. The unit of a
    header is the word in its parentheses, else the unit it ends with."""
    tolerances, deviations = {}, []
    kind = unit = None
    for line in str(text or "").splitlines():
        plain = latest_records._plain(line).strip()
        if not plain:
            continue
        if _BARE.match(plain):
            if kind == "tolerance" and unit:
                value = _number(plain)
                tolerances.setdefault(unit, []).append((value, "±" + plain + " " + unit))
            elif kind == "deviation" and unit:
                sign = -1 if plain[:1] in ("-", "\u2212", "\u2013") else 1
                deviations.append((unit, sign * _number(plain), plain + " " + unit))
            continue
        folded = item_checks.fold(plain)
        is_tolerance = bool(_TOLERANCE.search(folded)) or "±" in plain
        is_deviation = bool(_DEVIATION.search(folded))
        if is_tolerance:
            kind, unit = "tolerance", _header_unit(plain)
        elif is_deviation:
            kind, unit = "deviation", _header_unit(plain)
        else:
            kind = unit = None
    return tolerances, deviations


def _header_unit(line):
    """The unit of a column header: the word in its parentheses, else the unit it ends
    with ("Eltérés (V)" -> "v", "Megengedett eltérés (± V)" -> "v", "Eltérés bar" ->
    "bar"); "" when the header names none."""
    m = _PAREN.search(line)
    if m:
        inner = m.group(1).strip().lstrip("±+−–").strip()
        if inner:
            return _unit(inner)
    tail = re.search(_UNIT + r"\s*$", line)
    return _unit(tail.group(0)) if tail else ""


def _beyond(tolerances, deviations):
    """[(shown deviation, shown tolerance)] of the deviations beyond their tolerance. A
    unit's tolerances pair with its deviations in order when there is one tolerance per
    point (55/1, O6: ME-10 reads 5/10/20 V for its three points); a single tolerance
    covers the whole unit."""
    out = []
    seen = {}
    for unit, value, shown in deviations:
        values = tolerances.get(unit)
        if not values:
            continue
        if len(values) == len(deviations):
            index = seen.get(unit, 0)
            seen[unit] = index + 1
            limit, limit_shown = values[index]
        else:
            limit, limit_shown = values[0]
        if abs(value) > limit + 1e-9:
            out.append((shown, limit_shown))
    return out


def _row_tolerances(store, skip, item):
    """{unit: [(value, shown)]} of the tolerance cells of the source rows naming `item`."""
    found = {}
    for _, headers, rows in item_checks._source_tables(store, skip):
        columns = [index for index, header in enumerate(headers)
                   if _TOLERANCE.search(item_checks.fold(header))]
        if not columns:
            continue
        for row in rows:
            cells = ["" if value is None else str(value) for value in row]
            if item not in latest_records._named(" | ".join(cells), {item}):
                continue
            for index in columns:
                if index < len(cells):
                    for unit, pairs in _tolerances("tolerance " + cells[index]).items():
                        found.setdefault(unit, []).extend(pairs)
    return found


def _primary(store, skip, items):
    """The one of `items` (key values) a source table holds in its leftmost column holding
    any of them (the device id, not the certificate number beside it); None."""
    for _, _, rows in item_checks._source_tables(store, skip):
        for index in range(max((len(row) for row in rows), default=0)):
            held = [item for item in items
                    if any(index < len(row) and str(row[index]).strip() == item
                           for row in rows)]
            if len(held) == 1:
                return held[0]
            if held:
                return None
    return None


def points(store, texts, skip=(), earlier=()):
    """See the module docstring."""
    skip = set(skip or ())
    keys = frozenset(latest_records._key_values(store, skip))
    if not keys:
        return []
    earlier = set(earlier or ())
    tables = {}
    for entry in store.catalog():
        if entry.get("kind") != "source" or entry["name"] in skip:
            continue
        path = (entry.get("source") or {}).get("path")
        if path:
            tables.setdefault(path, []).append(entry)
    found = []
    for path, text in texts or ():
        if path in earlier:
            continue
        subjects = latest_records._subjects(latest_records._named(text, keys), keys)
        items = sorted(token for token in subjects if token in keys)
        item = items[0] if len(items) == 1 else _primary(store, skip, items)
        if not item:
            continue
        deviations = _deviations(text)
        col_tolerances, col_deviations = _columns(text)
        deviations += col_deviations
        for entry in tables.get(path, ()):
            table = store.table(entry["name"])
            originals = {column["name"]: (column.get("original") or column["name"])
                         for column in entry.get("columns") or []}
            for index, column in enumerate(table["columns"]):
                if not _DEVIATION.search(item_checks.fold(originals.get(column, column))):
                    continue
                for row in table["rows"]:
                    value = row[index] if index < len(row) else None
                    if value is not None:
                        deviations += _deviations(str(value), signed=False)
        if not deviations:
            continue
        tolerances = _tolerances(text) or _row_tolerances(store, skip, item)
        for unit, pairs in col_tolerances.items():
            if not tolerances.get(unit):
                tolerances[unit] = pairs
        row_tolerances = _row_tolerances(store, skip, item)
        for unit, pairs in row_tolerances.items():
            if not tolerances.get(unit):
                tolerances[unit] = pairs
        beyond = _beyond(tolerances, deviations)
        if beyond:
            shown, tolerance = max(beyond, key=lambda pair: abs(_number(
                re.sub(r"[^\d.,]", "", pair[0]) or "0")))
            found.append({"item": item, "file": path.rsplit("/", 1)[-1], "deviation": shown,
                          "tolerance": tolerance, "count": len(beyond)})
    return sorted(found, key=lambda point: point["item"])[:MAX_ITEMS]


def missing(found, outputs):
    """The items of `found` that no row of any output names."""
    if not found:
        return []
    keys = {point["item"] for point in found}
    named = set()
    for output in outputs or ():
        for row in output.get("rows") or []:
            named |= latest_records._named(
                " | ".join("" if value is None else str(value) for value in row), keys)
    return [point for point in found if point["item"] not in named]


def prompt_lines(found):
    if not found:
        return []
    return ["", "OUT OF TOLERANCE (computed by the engine from the documents: a deviation "
                "the document writes, beyond the tolerance it or the item's source row "
                "states; a point equal to the tolerance is within it; the engine reads "
                "the written deviations only). Name each of these items as out of "
                "tolerance, with its deviation and tolerance:"] + [
        "- %s (%s): %s against %s%s" % (
            point["item"], point["file"], point["deviation"], point["tolerance"],
            " (%d points)" % point["count"] if point["count"] > 1 else "")
        for point in found]
