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
                               the sheet's total row does not hold) or "base" (a change
                               against the full year, where the same period is there)

`outputs`: [{"name", "columns" (the headers), "rows"}], the result tables. Stdlib only.
"""
import re

import period_columns
import summary_rows

# an amount of a year this far (a factor) from every figure of the sheet's total row is
# taken for another measure (a count of customers), not checked against it
PLAUSIBLE = 3.0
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


def sheet_totals(store):
    """[{"sheet", "file", "figures": {(role, year): value}, "columns": {(role, year):
    header}}] of the source tables whose total row holds a current part year and the
    same period of an earlier year."""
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
        headers = {column["name"]: column.get("original") or column["name"]
                   for column in columns}
        figures, named = {}, {}
        for name, kind in kinds:
            if name in values and kind["year"]:
                figures.setdefault((kind["role"], kind["year"]), values[name])
                named.setdefault((kind["role"], kind["year"]), headers[name])
        if any(role == "current" for role, _ in figures) and \
                any(role == "same" for role, _ in figures):
            found.append({"sheet": source.get("sheet") or "",
                          "file": source.get("path") or source.get("file") or entry["name"],
                          "figures": figures, "columns": named})
    return found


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
    return {"sheet": "", "key": "", "figures": {key: sum(sheet["figures"][key]
                                                        for sheet in sheets)
                                                for key in keys},
            "columns": sheets[0]["columns"]}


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


def findings(store, outputs):
    sheets = sheet_totals(store)
    if not sheets:
        return []
    for sheet in sheets:
        sheet["key"] = _plain(sheet["sheet"])
    by_file = {}
    for sheet in sheets:
        by_file.setdefault(sheet["file"], []).append(sheet)
    # the files' total row only when the sheets of one file are all there
    grand = _combined(next(iter(by_file.values()))) if len(by_file) == 1 and \
        len(sheets) > 1 else None
    out = []
    for output in outputs:
        headers = [str(header) for header in output.get("columns") or []]
        totals, bases = [], []
        for row in output.get("rows") or []:
            ref = _label(row, sheets, grand)
            if ref is None:
                continue
            name = ref["sheet"] or "total"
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
                        "engine moved to the sheet's _totals table, _row_kind='total'): the "
                        "same column of the same year (%s); a sheet's figure of one year "
                        "never stands for another year." % ", ".join(columns)})
        if bases:
            out.append({
                "title": title, "kind": "base", "items": bases[:MAX_ITEMS],
                "count": len(bases),
                "hint": "The current year runs only to the end of its period: compare it "
                        "with the same period of the earlier year (its own column), never "
                        "with the earlier full year; compute the change from these sums."})
    return out
