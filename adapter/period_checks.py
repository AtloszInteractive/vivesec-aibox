"""The engine's check of a result's per-sheet figures against the sheets' own total
rows (44/3, AF4).

A sales export with a sheet per brand ("Villas", "Bramac", "COM") ends every sheet with
its "Összeredmény" row: the current part year, the same period of the earlier year and
the earlier full year, side by side (period_columns.py). A result row that names a sheet
(or the file's total, "Összesen") and gives its figures must agree with that row: an
amount of a year that matches none of the sheet's figures of that year was taken from
somewhere else (.60: COM 2022 = 2023 = 979 523 008), and a change computed against the
full year of a part year halves it (.60: Bramac -49.8% instead of -48.4%).

    findings(store, outputs)   [{title, kind, items, hint}]: kind "total" (an amount
                               the sheet's total row does not hold), "base" (a change
                               against the full year, where the same period is there) or
                               "ambiguous" (45/2: a sheet's figure columns share one
                               header without a year, so no figure of it can be checked)
    text_refs(store)           the sheets and the files' total for `claims`
    claims(text, refs, groups) [{start, end, kind, said, want, name}]: the sentences of a
                               report text that measure a change against the full year,
                               or give a sheet an amount its total row does not hold
                               (45/2: the executive summary, not only the tables)

`outputs`: [{"name", "columns" (the headers), "rows"}], the result tables. Stdlib only.
"""
import re

import period_columns
import summary_rows

# an amount of a year this far (a factor) from every figure of the sheet's total row is
# taken for another measure (a count of customers), not checked against it
PLAUSIBLE = 3.0
# 45/2: an amount this close to a figure of the sheet's total row, but not that figure,
# is that figure taken from the wrong rows (the rows' sum where the total row holds more)
NEAR = 0.08
MIN_AMOUNT = 100000
MAX_ITEMS = 6


def _plain(text):
    return " ".join(re.findall(r"[a-z0-9]+", summary_rows._plain(text)))


def _decimals(value):
    if isinstance(value, int):
        return 0
    text = repr(float(value))
    if "e" in text or "E" in text:
        return 6
    return min(6, len(text.split(".")[1].rstrip("0"))) if "." in text else 0


def _same(value, target, scales=(1,)):
    """Whether a figure of the result gives `target` as written: to its own decimals,
    in units, thousands or millions."""
    tolerance = 0.5 * 10 ** -_decimals(value)
    for scale in scales:
        if abs(value * scale - target) <= max(tolerance * scale, abs(target) * 1e-9) + 1e-9:
            return True
    return False


def _amount(value, target):
    return _same(value, target, (1, 1000, 1000000))


def _grand(totals):
    for total in reversed(totals):
        if summary_rows.label_kind(total.get("label") or "")[1]:
            return total
    return totals[-1]


def _sheets(store):
    """Every source table with a total row: {"sheet", "file", "figures": {(role, year):
    value}, "columns": {(role, year): header}, "values": {column: value} (the total row's
    additive figures), "ambiguous": [header]}. `figures` is empty unless the period
    columns resolve; `ambiguous` (45/2) lists the headers two or more figure columns
    share without a year: which year or period each one is, nobody can tell."""
    found = []
    for entry in store.catalog():
        summary = entry.get("summary") or {}
        source = entry.get("source") or {}
        if entry.get("kind") != "source" or entry.get("summary_of") or \
                not summary.get("totals") or source.get("truncated"):
            continue
        columns = [column for column in entry.get("columns") or []
                   if column.get("type") == "number"]
        context = [source.get(key) for key in ("file", "path", "title")] + \
            [str(note) for note in source.get("notes") or [] if note]
        kinds, _ = period_columns.resolve(
            [(column["name"], column.get("original")) for column in columns], context)
        values = _grand(summary["totals"])["values"]
        rows_sum = _grand(summary["totals"]).get("rows_sum") or {}
        headers = {column["name"]: column.get("original") or column["name"]
                   for column in columns}
        figures, named, rows = {}, {}, {}
        for name, kind in kinds:
            if name in values and kind["year"]:
                figures.setdefault((kind["role"], kind["year"]), values[name])
                named.setdefault((kind["role"], kind["year"]), headers[name])
                rows.setdefault((kind["role"], kind["year"]), rows_sum.get(name, values[name]))
        additive = {name: value for name, value in values.items()
                    if not summary_rows.not_additive(headers.get(name))}
        seen = {}
        for name in additive:
            header = headers.get(name) or ""
            if period_columns.classify(header) is None:
                seen.setdefault(_plain(header), []).append(header)
        ambiguous = [items[0] for key, items in seen.items() if key and len(items) > 1]
        found.append({"sheet": source.get("sheet") or "",
                      "file": source.get("path") or source.get("file") or entry["name"],
                      "figures": figures, "columns": named, "values": additive,
                      "rows": rows, "ambiguous": ambiguous})
    return found


def _resolved(sheet):
    return any(role == "current" for role, _ in sheet["figures"]) and \
        any(role == "same" for role, _ in sheet["figures"])


def sheet_totals(store):
    """[{"sheet", "file", "figures": {(role, year): value}, "columns": {(role, year):
    header}}] of the source tables whose total row holds a current part year and the
    same period of an earlier year."""
    return [sheet for sheet in _sheets(store) if _resolved(sheet)]


def _label(row, sheets, grand):
    """The sheet (or the files' total) a result row stands for: every text cell of it
    names one sheet, or the total; None for any other row (a region, a customer)."""
    texts = [cell for cell in row if isinstance(cell, str) and cell.strip()
             and summary_rows._number(cell) is None]
    if not texts:
        return None
    hit = None
    for text in texts:
        plain = _plain(text)
        words = plain.split()
        named = [sheet for sheet in sheets
                 if sheet["key"] and len(words) <= 3 and
                 re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(sheet["key"]), plain)]
        if len(named) == 1:
            this = named[0]
        elif summary_rows.label_kind(text)[0] in ("strong", "weak") or \
                plain in ("osszesen", "mindosszesen", "osszes", "total", "gesamt", "i alt"):
            this = grand
        else:
            return None
        if this is None or hit is not None and hit is not this:
            return None
        hit = this
    return hit


def _combined(sheets):
    """The files' total: the sum of the sheets' figures each of them holds."""
    keys = set.intersection(*(set(sheet["figures"]) for sheet in sheets))
    if not any(role == "current" for role, _ in keys) or \
            not any(role == "same" for role, _ in keys):
        return None
    figures = {key: sum(sheet["figures"][key] for sheet in sheets) for key in keys}
    rows = {key: sum(sheet.get("rows", sheet["figures"]).get(key, sheet["figures"][key])
                     for sheet in sheets) for key in keys}
    return {"sheet": "", "key": "", "figures": figures, "rows": rows, "values": dict(
        ("%s %s" % key, value) for key, value in figures.items()),
            "columns": sheets[0]["columns"]}


def _near(cell, ref):
    """45/2: the total row's figure an amount is close to without being it (a sheet's
    figure summed from its rows where the total row holds more), or None."""
    if abs(cell) < MIN_AMOUNT:
        return None
    values = [value for value in (ref.get("values") or {}).values() if value]
    if any(_amount(cell, value) for value in values):
        return None
    close = [value for value in values if abs(cell - value) <= NEAR * abs(value)]
    return min(close, key=lambda value: abs(cell - value)) if close else None


def _shown(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return "{:,}".format(value).replace(",", " ")
    return "%g" % value


def _changes(current, base):
    """The forms a change of `current` against `base` is written in."""
    if not base:
        return []
    ratio = current / base
    return [ratio - 1, (ratio - 1) * 100, ratio, ratio * 100]


def _check_row(row, headers, ref):
    """(totals, bases): the row's amounts its sheet's total row does not hold, and its
    changes against the full year."""
    figures = ref["figures"]
    current = next((value for (role, _), value in figures.items() if role == "current"),
                   None)
    current_year = next((year for (role, year) in figures if role == "current"), None)
    wrong, bases = [], []
    for index, cell in enumerate(row):
        if isinstance(cell, bool) or not isinstance(cell, (int, float)):
            continue
        header = headers[index] if index < len(headers) else ""
        if summary_rows.not_additive(header):
            kind = None
        else:
            kind = period_columns.classify(header)
        if not figures:
            # 45/2: the periods of the sheet's columns are not known; an amount close to
            # a figure of its total row must still be that figure
            want = None if summary_rows.not_additive(header) else _near(cell, ref)
            if want is not None:
                wrong.append((header, cell, want))
            continue
        if kind is not None and kind.get("year") is None and kind.get("relative"):
            kind = dict(kind, year=current_year if kind["relative"] == "current"
                        else current_year - 1 if current_year else None)
        if kind is not None and kind.get("year"):
            year = kind["year"]
            own = {key: value for key, value in figures.items() if key[1] == year}
            if not own:
                continue
            if any(_amount(cell, value) for value in own.values()):
                full = own.get(("full", year))
                same = own.get(("same", year))
                if kind["scope"] == "same" and full is not None and same is not None and \
                        _amount(cell, full) and not _amount(cell, same):
                    wrong.append((header, cell, same))
                continue
            if not any(value and 1 / PLAUSIBLE <= abs(cell * scale / value) <= PLAUSIBLE
                       for value in own.values() for scale in (1, 1000, 1000000)):
                continue
            want = own.get(("same", year)) if kind["scope"] == "same" else \
                own.get(("full", year)) if kind["scope"] == "full" else \
                own.get(("current", year)) or own.get(("same", year))
            wrong.append((header, cell, want if want is not None
                          else next(iter(own.values()))))
            continue
        if not summary_rows.not_additive(header):
            want = _near(cell, ref)
            if want is not None:
                wrong.append((header, cell, want))
                continue
        if current is None:
            continue
        for (role, year), same in figures.items():
            if role != "same":
                continue
            full = figures.get(("full", year))
            if full is None:
                continue
            on_full = _changes(current, full)
            on_same = _changes(current, same)
            if any(_same(cell, value) for value in on_full) and \
                    not any(_same(cell, value) for value in on_same):
                form = next(i for i, value in enumerate(on_full) if _same(cell, value))
                bases.append((header, cell, on_same[form], year))
                break
    return wrong, bases


def _refs(store):
    """(sheets with their "key", the files' total or None) of a store."""
    sheets = _sheets(store)
    for sheet in sheets:
        sheet["key"] = _plain(sheet["sheet"])
    # the files' total row only when the sheets of one file are all there and resolved
    resolved = [sheet for sheet in sheets if _resolved(sheet)]
    files = {sheet["file"] for sheet in resolved}
    grand = None
    if len(files) == 1 and len(resolved) > 1 and not any(
            sheet["file"] in files and not _resolved(sheet) for sheet in sheets):
        grand = _combined(resolved)
    return sheets, grand


def findings(store, outputs):
    sheets, grand = _refs(store)
    if not sheets:
        return []
    out = []
    for output in outputs:
        headers = [str(header) for header in output.get("columns") or []]
        totals, bases, unsure = [], [], []
        for row in output.get("rows") or []:
            ref = _label(row, sheets, grand)
            if ref is None:
                continue
            name = ref["sheet"] or "total"
            if not ref["figures"] and ref.get("ambiguous") and name not in unsure:
                unsure.append(name)
            wrong, changes = _check_row(row, headers, ref)
            totals += ["%s, %s: %s (the total row: %s)" % (
                name, header, _shown(cell), _shown(want)) for header, cell, want in wrong]
            bases += ["%s, %s: %s against the full year %s (against its same period: %s)" % (
                name, header, _shown(cell), year, _shown(round(want, 4)))
                for header, cell, want, year in changes]
        title = output.get("name") or ""
        if totals:
            columns = sorted({header for sheet in sheets
                              for header in sheet["columns"].values()})
            out.append({
                "title": title, "kind": "total", "items": totals[:MAX_ITEMS],
                "count": len(totals),
                "hint": "Take each sheet's figures from its own total row (the row the "
                        "engine moved to the sheet's _totals table, _row_kind='total'), "
                        "never from a SUM over its rows (they may not add up to it): the "
                        "same column of the same year%s; a sheet's figure of one year "
                        "never stands for another year." % (
                            " (%s)" % ", ".join(columns) if columns else "")})
        if bases:
            out.append({
                "title": title, "kind": "base", "items": bases[:MAX_ITEMS],
                "count": len(bases),
                "hint": "The current year runs only to the end of its period: compare it "
                        "with the same period of the earlier year (its own column), never "
                        "with the earlier full year; compute the change from these sums."})
        if unsure:
            # 45/2: which year a column holds cannot be read from its header: the result
            # cannot be checked against the sheet's total row, so it is not done
            items = ["%s: %s" % (name, ", ".join(next(
                sheet["ambiguous"] for sheet in sheets if sheet["sheet"] == name)))
                for name in unsure]
            out.append({
                "title": title, "kind": "ambiguous", "items": items[:MAX_ITEMS],
                "count": len(items),
                "hint": "Several figure columns of these sheets share one header and name no "
                        "year or period: say in the result which column you took for which "
                        "year, from the file's notes, and that the engine could not verify "
                        "it."})
    return out

# -- the report's sentences (45/2, AG2) ------------------------------------------------

_PERCENT = re.compile(r"(?<![\w.,])[-\u2212\u2013+]?\s?(\d{1,3}(?:[.,]\d{1,3})?)\s?%")
_SEGMENT_END = re.compile(r"(?<=[.!?;])\s+|\n")
TOTAL_WORDS = ("osszesen", "osszforgalom", "osszesitett", "mindosszesen", "osszes lap",
               "harom lap", "teljes forgalom", "total", "overall", "combined", "all sheets",
               "insgesamt", "gesamt", "alle blatter", "i alt", "samlet")


def text_refs(store):
    """The sheets whose total row resolves its periods, and the files' total: what a
    report sentence about a sheet or about all of them is checked against."""
    sheets, grand = _refs(store)
    refs = [sheet for sheet in sheets if _resolved(sheet)]
    if grand is not None:
        refs.append(dict(grand, sheet=""))
    return refs


def _segments(text):
    out, start = [], 0
    for match in _SEGMENT_END.finditer(text):
        if text[start:match.start()].strip():
            out.append((start, match.start()))
        start = match.end()
    if text[start:].strip():
        out.append((start, len(text)))
    return out


def _named(segment, refs):
    plain = " %s " % _plain(segment)
    # "Bramacnál", "Villasé": a longer name with a suffix; a short one ("COM-nál") whole
    named = [ref for ref in refs if ref["key"] and re.search(
        r"(?<![a-z0-9])%s%s" % (re.escape(ref["key"]),
                                "" if len(ref["key"]) >= 4 else "(?![a-z0-9])"), plain)]
    if any(" " + word in plain for word in TOTAL_WORDS):
        named += [ref for ref in refs if not ref["key"]]
    return named


def _percents(segment):
    out = []
    for match in _PERCENT.finditer(segment):
        body = match.group(1)
        decimals = len(re.split(r"[.,]", body)[1]) if re.search(r"[.,]", body) else 0
        out.append((float(body.replace(",", ".")), 0.5 * 10 ** -decimals + 1e-9,
                    match.group(0).strip()))
    return out


def _rate(value, decimals=1):
    return ("%%.%df%%%%" % decimals) % value


def claims(text, refs, groups=lambda text: []):
    """The sentences of `text` that compare a part year with the earlier full year (a
    change or ratio of a sheet, or of all sheets, that is the one against the full year
    and not the one against the same period), or compute it from the sums of rows that
    do not add up to the total row, or give a sheet (or all of them, named or not) an
    amount close to its total row's figure but not that figure. `refs`: text_refs;
    `groups(text)`: [[(value, tolerance), ...] per number written] (the report's number
    reading). [{start, end, kind ("base", "rows" or "amount"), said, want, name}]"""
    out = []
    if not text or not refs:
        return out
    every = {value for ref in refs for value in ref["figures"].values() if value}
    # a change between two figures of a sheet (5 608 497 733 - 10 875 529 883) is no figure
    # taken from the wrong rows
    for ref in refs:
        values = [value for value in ref["figures"].values() if value]
        every |= {abs(a - b) for a in values for b in values if a != b}
    for begin, end in _segments(text):
        segment = text[begin:end]
        named = _named(segment, refs)
        pool = named or refs
        found = None
        for value, tolerance, said in _percents(segment):
            for ref in pool:
                current = next((v for (role, _), v in ref["figures"].items()
                                if role == "current"), None)
                rows = ref.get("rows") or {}
                rows_current = next((v for (role, _), v in rows.items() if role == "current"),
                                    None)
                for (role, year), same in ref["figures"].items():
                    if role != "same" or not current:
                        continue
                    on_same = [abs(v) for v in _changes(current, same)[1::2]]
                    if any(abs(value - v) <= tolerance for v in on_same):
                        continue
                    wrong = []
                    full = ref["figures"].get(("full", year))
                    if full is not None:
                        wrong.append(("base", _changes(current, full)[1::2]))
                    # 45/2: the change of the rows' sums where the total row holds more
                    if rows_current and rows.get(("same", year)) and \
                            (rows_current, rows[("same", year)]) != (current, same):
                        wrong.append(("rows", _changes(rows_current,
                                                       rows[("same", year)])[1::2]))
                    for kind, forms in wrong:
                        form = next((i for i, v in enumerate(forms)
                                     if abs(value - abs(v)) <= tolerance), None)
                        if form is not None:
                            found = {"kind": kind, "said": said, "name": ref["sheet"],
                                     "year": year,
                                     "want": _rate(_changes(current, same)[1::2][form])}
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        # an amount close to the total of all sheets needs no name ("10 645 860 978"); a
        # sentence naming several sheets may hold a region close to another sheet's total
        amounts = named if len(named) == 1 else \
            [ref for ref in refs if not ref["key"]] if not named else []
        if found is None and amounts:
            for readings in groups(segment):
                readings = [(v, t) for v, t in readings if abs(v) >= MIN_AMOUNT]
                if not readings or any(abs(abs(v) - f) <= t + abs(f) * 1e-9
                                       for v, t in readings for f in every):
                    continue
                for ref in amounts:
                    close = [(abs(v - f), v, f, key) for v, _ in readings
                             for key, f in ref["figures"].items()
                             if f and abs(v - f) <= NEAR * abs(f)]
                    if close:
                        _, said, want, key = min(close)
                        found = {"kind": "amount", "said": _shown(said),
                                 "name": ref["sheet"], "year": key[1],
                                 "want": _shown(want), "column": ref["columns"].get(key)
                                 or "%s %s" % key}
                        break
                if found:
                    break
        if found:
            found.update(start=begin, end=end)
            out.append(found)
    return out
