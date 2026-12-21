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
    r"\b(?:el)?tures|toleran|megengedett (?:elteres|hiba)|hibahatar|permissible|"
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
_OUTSIDE = re.compile(
    r"\bout of tolerance\b|\boutside (?:the )?tolerance\b|"
    r"\btures(?:en)? kivul\w*\b|\bausserhalb der toleranz\b|"
    r"\buden for tolerance\w*\b")
# A mixed overview can mention exceptions in its title without being their list.
_OVERVIEW = re.compile(
    r"\b(?:attekintes\w*|overview|ubersicht\w*|oversigt\w*|jelolessel|markering\w*|"
    r"kennzeichnung\w*|flag(?:s|ged)?|combined)\b|\blejaro\b|\bdue\b|\bfallig\w*\b")
_VERDICT = re.compile(
    r"\b(?:eredmeny\w*|minosites\w*|verdict|result|outcome|ergebnis|resultat|vurdering)\b")
_NO = re.compile(r"^(?:no|nem|nein|nej|false|0)$")
_YES = re.compile(r"^(?:yes|igen|ja|true|1)$")
_PASS = re.compile(r"\b(?:megfelelt|megfelel|passed?|ok|valid|bestanden|godkendt)\b")
_FAIL = re.compile(r"\b(?:nem felelt|nem megfelel|failed?|fail|not passed|nicht bestanden|"
                   r"ikke godkendt)\b")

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
    # pdfminer may retain only the slash and range unit ("/bar"); a real ratio remains
    # a ratio so equivalent tolerance and deviation units still pair exactly.
    unit = re.sub(r"\s+", "", str(text or "")).casefold()
    return unit[1:] if unit.startswith("/") else unit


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
    header names a tolerance ("megengedett eltérés", "±", a tolerance label) or a
    deviation ("eltérés"). pdfminer may put several column bodies after the last header:
    the deviation is the final numeric block before the tolerance header. A tolerance
    header may wrap ("Megengedett " / "eltérés (± V)"), and a merged line may name the
    deviation before an unfinished tolerance header ("Eltérés (bar) Megengedett ")."""
    tolerances = {}
    kind = unit = None
    run = []
    deviation_runs = []
    tolerance_runs = []

    def flush():
        nonlocal run
        if run and kind == "deviation" and unit:
            deviation_runs.append((unit, list(run)))
        elif run and kind == "tolerance" and unit:
            tolerance_runs.append((unit, list(run)))
        run = []

    lines = str(text or "").splitlines()
    for line in lines:
        plain = latest_records._plain(line).strip()
        if not plain:
            flush()
            continue
        if _BARE.match(plain):
            run.append(plain)
            continue
        flush()
        folded = item_checks.fold(plain)
        is_tolerance = bool(_TOLERANCE.search(folded)) or "±" in plain
        is_deviation = bool(_DEVIATION.search(folded))
        if is_tolerance:
            kind, unit = "tolerance", _header_unit(plain)
        elif is_deviation:
            kind, unit = "deviation", _header_unit(plain)
        elif kind == "tolerance" and not unit and re.fullmatch(
                r"[\u00b1+\-\u2212\u2013\s()]*[^\W\d_]{1,4}(?:/[^\W\d_]{1,4})?[\s)]*",
                plain):
            unit = _unit(plain.strip(" ()\u00b1+-\u2212\u2013"))
        else:
            kind = unit = None
    flush()

    deviations = []
    # Column headers can precede several column bodies in a PDF. The deviation block is
    # the final numeric block below the deviation header, immediately before the tolerance
    # column when one is present.
    if deviation_runs:
        column_unit, values = deviation_runs[-1]
        deviations = [
            (column_unit,
             (-1 if value[:1] in ("-", "\u2212", "\u2013") else 1) * _number(value),
             value + " " + column_unit) for value in values]
    for column_unit, values in tolerance_runs:
        tolerances[column_unit] = [
            (_number(value), "±" + value + " " + column_unit) for value in values]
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
    counts = {}
    for unit, _, _ in deviations:
        counts[unit] = counts.get(unit, 0) + 1
    for unit, value, shown in deviations:
        values = tolerances.get(unit)
        if not values:
            continue
        if len(values) == counts[unit]:
            index = seen.get(unit, 0)
            seen[unit] = index + 1
            limit, limit_shown = values[index]
        elif len(values) == 1:
            limit, limit_shown = values[0]
        else:
            continue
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
        tolerances = _tolerances(text)
        for unit, pairs in col_tolerances.items():
            if not tolerances.get(unit):
                tolerances[unit] = pairs
        for unit, pairs in _row_tolerances(store, skip, item).items():
            if not tolerances.get(unit):
                tolerances[unit] = pairs
        beyond = _beyond(tolerances, deviations)
        if beyond:
            shown, tolerance = max(beyond, key=lambda pair: abs(_number(
                re.sub(r"[^\d.,]", "", pair[0]) or "0")))
            found.append({"item": item, "file": path.rsplit("/", 1)[-1], "deviation": shown,
                          "tolerance": tolerance, "count": len(beyond)})
    return sorted(found, key=lambda point: point["item"])[:MAX_ITEMS]


def _flag_values(output, index):
    values = {latest_records.fold(str(row[index])).strip() for row in output.get("rows") or ()
              if index < len(row) and row[index] not in (None, "")}
    return bool(values and all(_YES.fullmatch(value) or _NO.fullmatch(value) for value in values))


def result_columns(output):
    """The deviation, tolerance and exception flag columns, where identifiable."""
    deviation, tolerance, flag = None, None, None
    for index, value in enumerate(output.get("columns", ())):
        header = re.sub(r"[-_]", " ", latest_records.fold(value)).strip()
        rest = _OUTSIDE.sub("", header).strip()
        if rest != header and (not rest or header.endswith("?") or _flag_values(output, index)):
            flag = index
        elif _TOLERANCE.search(rest):
            tolerance = index if tolerance is None else tolerance
        elif _DEVIATION.search(rest):
            deviation = index if deviation is None else deviation
    return deviation, tolerance, flag


def detail_tables(outputs):
    """Prefer explicit exception lists to broader overviews with a yes/no flag."""
    details, overviews, candidates = [], [], []
    for output in outputs:
        deviation, tolerance, flag = result_columns(output)
        title = re.sub(r"[-_]", " ", latest_records.fold(output["name"]))
        if (deviation is not None and tolerance is not None and flag is None) or (
                _OUTSIDE.search(title) and flag is None):
            (overviews if _OVERVIEW.search(title) else details).append(output)
        if _ASKED.search(title) or any(i is not None for i in (deviation, tolerance, flag)):
            candidates.append(output)
    return details or overviews or candidates[-1:]


def verdict_column(output):
    """An explicit result column, not an instrument's general status."""
    return next((i for i, label in enumerate(output.get("columns", ()))
                 if _VERDICT.search(latest_records.fold(label).replace("_", " "))), None)


def false_flag(value):
    return value in (None, "") or _NO.fullmatch(latest_records.fold(str(value)).strip()) is not None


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


def incomplete(found, outputs):
    """Points the output names without either its deviation or its tolerance figure."""
    if not found:
        return []
    texts = {}
    for output in outputs or ():
        for row in output.get("rows") or ():
            for item in latest_records._named(
                    " | ".join(str(value) for value in row), {point["item"] for point in found}):
                texts.setdefault(item, []).append(" ".join(
                    str(value) for value in row if value not in (None, "")))
    missing = []
    for point in found:
        rows = texts.get(point["item"]) or []
        deviation = abs(_number(re.sub(r"[^\d.,]", "", point["deviation"]) or "0"))
        tolerance = abs(_number(re.sub(r"[^\d.,]", "", point["tolerance"]) or "0"))

        def has(value, text):
            return any(abs(float(number.replace(",", ".")) - value) < 1e-9
                       for number in re.findall(r"(?<![\w.,])\d+(?:[.,]\d+)?", text))

        if rows and not any(has(deviation, row) and has(tolerance, row) for row in rows):
            missing.append(point)
    return missing


def false_pass(found, outputs):
    """Points whose row passes or leaves an explicit tolerance verdict unfilled."""
    out = []
    details = detail_tables(outputs or ())
    tables = []
    for output in outputs or ():
        flag = result_columns(output)[2]
        verdict = verdict_column(output) if flag is not None or output in details else None
        tables.append((output, flag, verdict))
    for point in found or ():
        for output, flag, verdict in tables:
            for row in output.get("rows") or ():
                if point["item"] not in latest_records._named(
                        " | ".join(str(value) for value in row), {point["item"]}):
                    continue
                cells = [item_checks.fold(value) for value in row
                         if value not in (None, "")]
                if (flag is not None and flag < len(row) and false_flag(row[flag])) or (
                        verdict is not None and verdict < len(row) and row[verdict] in (None, "")) or any(
                        _PASS.search(cell) and not _FAIL.search(cell) for cell in cells):
                    out.append(point)
                    break
            else:
                continue
            break
    return out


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
