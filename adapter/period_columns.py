"""The period of a table's figure columns (44/3, AF4): which column holds a full year,
which the same period of an earlier year, which the current part year.

A sales export puts the years side by side: "2022 évérték", "2022 azonos időszak",
"2023 évérték" (the file runs to 2023-12-03), or "Tárgyév (2023.01.01-2023.12.03)",
"Előző év teljes (2022)", "Előző év azonos időszak". A comparison of the part year 2023
with the whole of 2022 halves every change; the file itself holds the right base, the
same period of the earlier year.

    classify(header)              {year, relative, scope, end} of one header, or None
    resolve(columns, context, names)  ([(name, kind with year and role)], end) of a table
    describe(columns, context, names) the planner's note lines for a table's columns
                                  ([(name, header)]), when one of them is a same-period
                                  column; [] otherwise
    unresolved(columns, context, names)  50/2: the columns naming only a previous or
                                  current year ("VJ", "LJ") no year can be told for
    measure(header)               50/2: the measure of a column without its period

`context`: the texts around the table (file name, title, notes) that may name the
current year or the period's last day ("Forgalmak 20231203.xlsx", "Időszak: 2023.01.01 -
2023.12.03"); `names`: the sheet's name and the table's title ("COM 2023"). Stdlib only.
"""
import re
import unicodedata

import summary_rows

_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)[.\-/ ]\s?(\d{1,2})[.\-/ ]\s?(\d{1,2})\.?(?!\d)")
_COMPACT_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)(0[1-9]|1[0-2])([0-2]\d|3[01])(?!\d)")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")

SAME_WORDS = ("azonos idoszak", "ugyanazon idoszak", "ugyanezen idoszak", "same period",
              "comparable period", "year to date", "ytd", "vorjahreszeitraum",
              "gleicher zeitraum", "gleichen zeitraum", "vergleichszeitraum", "samme periode",
              "tilsvarende periode", "sammenlignelig periode")
FULL_WORDS = ("teljes ev", "teljes", "egesz ev", "full year", "whole year", "gesamtjahr",
              "ganzes jahr", "hele aret", "helar")
PREVIOUS_WORDS = ("elozo ev", "elozo evi", "tavaly", "previous year", "prior year",
                  "last year", "vorjahr", "forrige ar", "sidste ar")
CURRENT_WORDS = ("targyev", "folyo ev", "current year", "this year", "berichtsjahr",
                 "aktuelles jahr", "laufendes jahr", "indevaerende ar")
# 50/2 (AI2): the abbreviations a report writes beside a measure instead of a year: SAP's
# VJ (Vorjahr) and LJ / AJ (laufendes / aktuelles Jahr), PY / CY, LY / TY
PREVIOUS_ABBREVIATIONS = ("vj", "py", "ly")
CURRENT_ABBREVIATIONS = ("lj", "aj", "cy", "ty")
# words that only say a column holds a year's figure ("2022 Évérték"), not what it measures
_YEAR_WORDS = ("evertek", "evi", "ev", "jahreswert", "jahr", "year", "annual", "arsvaerdi",
               "ar")


def _plain(text):
    text = unicodedata.normalize("NFKD", " ".join(str(text).split()).casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " " + re.sub(r"[^a-z0-9]+", " ", text).strip() + " "


def _dates(text):
    found = [(int(y), int(m), int(d)) for y, m, d in _DATE.findall(text)]
    found += [(int(y), int(m), int(d)) for y, m, d in _COMPACT_DATE.findall(text)]
    return [date for date in found if 1 <= date[1] <= 12 and 1 <= date[2] <= 31]


def classify(header):
    """{year, relative, scope, end} of a figure column's header, or None when it names
    no year. `year`: the year it names (None for a relative one); `relative`: "current"
    or "previous" ("Tárgyév", "Előző év"); `scope`: "same" (the same period of an
    earlier year), "full" (a whole year), "part" (a range of dates inside a year) or
    None; `end`: (month, day) a range of dates ends on."""
    if header is None or summary_rows.not_additive(header):
        return None
    raw = " ".join(str(header).split())
    plain = _plain(raw)
    dates = _dates(raw)
    years = {date[0] for date in dates} or {int(y) for y in _YEAR.findall(raw)}
    previous = any(word in plain for word in (" %s " % w for w in PREVIOUS_WORDS)) or \
        " vorjahr" in plain
    current = any(" %s " % word in plain for word in CURRENT_WORDS)
    abbreviated_previous = any(" %s " % word in plain for word in PREVIOUS_ABBREVIATIONS)
    abbreviated_current = any(" %s " % word in plain for word in CURRENT_ABBREVIATIONS)
    if abbreviated_previous != abbreviated_current:
        previous = previous or abbreviated_previous
        current = current or abbreviated_current
    if previous and current:
        return None
    if len(years) > 1 or not (years or previous or current):
        return None
    scope, end = None, None
    if any(" %s " % word in plain for word in SAME_WORDS) or " vorjahreszeitraum" in plain:
        scope = "same"
    elif any(" %s " % word in plain for word in FULL_WORDS):
        scope = "full"
    if len(dates) >= 2:
        first, last = dates[0], dates[-1]
        end = last[1:]
        if first[1:] == (1, 1) and end == (12, 31):
            scope = scope or "full"
        elif scope is None:
            scope = "part"
    return {"year": years.pop() if years else None,
            "relative": "previous" if previous else "current" if current else None,
            "scope": scope, "end": end}


def _context_end(context):
    """(year, month, day): the latest date the texts around the table name."""
    dates = []
    for text in context:
        if text:
            dates.extend(_dates(str(text)))
    return max(dates) if dates else None


def _named_year(names):
    """50/2 (AI2): the one year the sheet's name or the table's title names ("COM 2023"),
    None when they name none or several."""
    years = set()
    for text in names:
        if text:
            years |= {int(year) for year in _YEAR.findall(str(text))}
    return years.pop() if len(years) == 1 else None


def measure(header):
    """The measure a period column holds, without its year or period: "MNTE
    20220101 - 20221203 HUF" and "MNTE 20230101 - 20231203 HUF" give "mnte huf", "Mod.
    Száml Ért, VJ HUF" and "Mod. Szaml. Ért. LJ. HUF" give "mod szaml ert huf"."""
    plain = _plain(_COMPACT_DATE.sub(" ", _DATE.sub(" ", str(header or ""))))
    plain = _YEAR.sub(" ", plain)
    for word in SAME_WORDS + FULL_WORDS + PREVIOUS_WORDS + CURRENT_WORDS + \
            PREVIOUS_ABBREVIATIONS + CURRENT_ABBREVIATIONS + _YEAR_WORDS:
        plain = plain.replace(" %s " % word, " ")
    words = [word for word in plain.split() if not word.isdigit() or len(word) < 2]
    return " ".join(words)


def resolve(columns, context=(), names=()):
    """([(name, kind)], end) of a table's period columns ((name, header) pairs), each
    kind with its year resolved and a `role`: "same" (the same period of an earlier
    year), "current" (the current part year) or "full" (a whole year); `end`: (year,
    month, day) the period runs to, or None. ([], None) unless one column holds the same
    period of an earlier year beside another column of that year or of a later one.
    `names`: the sheet's name and the table's title; a year they name is the current
    year of columns that name none ("VJ", "LJ"), before the dates of `context`. A kind
    whose same period is only assumed (50/2: a previous year beside the current one,
    neither naming its period) has "assumed": True."""
    found = []
    for name, header in columns:
        kind = classify(header)
        if kind is not None:
            found.append((name, kind))
    # 45/2 (AG2): an earlier year's range of dates ("2022.01.01-2022.12.03") beside a
    # later year is the same period of that year
    years_named = [kind["year"] for _, kind in found if kind["year"]]
    for _, kind in found:
        if kind["scope"] == "part" and kind["year"] and years_named and \
                kind["year"] < max(years_named):
            kind["scope"] = "same"
    if not any(kind["scope"] == "same" for _, kind in found) and \
            any(kind["relative"] == "current" for _, kind in found) and \
            not any(kind["scope"] == "full" for _, kind in found):
        # 50/2 (AI2): "VJ" beside "LJ" (previous and current year, no period named): a
        # report of the two years side by side compares the same months of both
        for _, kind in found:
            if kind["relative"] == "previous" and kind["scope"] is None:
                kind["scope"], kind["assumed"] = "same", True
    if not any(kind["scope"] == "same" for _, kind in found):
        return [], None
    end = _context_end(context)
    explicit = [kind["year"] for _, kind in found if kind["year"]]
    named = _named_year(names)
    if explicit:
        current = max(explicit + ([end[0]] if end else []))
    elif any(names) and named is None and any(_YEAR.search(str(n)) for n in names if n):
        current = None      # the sheet's name and title name different years
    else:
        current = named or (end[0] if end else None)
    if end and current and end[0] != current:
        end = None
    for _, kind in found:
        if kind["year"] is None and current is not None:
            kind["year"] = current - 1 if kind["relative"] == "previous" else current
        if kind["scope"] == "part" and kind["end"] and (end is None or end[0] < kind["year"]):
            end = (kind["year"],) + kind["end"]
    years = {kind["year"] for _, kind in found if kind["year"]}
    if len(years) < 2 or any(kind["year"] is None for _, kind in found):
        return [], None
    latest = max(years)
    if end is None:
        end = next(((latest,) + kind["end"] for _, kind in found
                    if kind["end"] and kind["scope"] in ("same", "part")), None)
    for _, kind in found:
        if kind["scope"] == "same":
            kind["role"] = "same"
        elif kind["year"] == latest and kind["scope"] != "full":
            kind["role"] = "current"
        else:
            kind["role"] = "full"
    return found, end


def unresolved(columns, context=(), names=()):
    """50/2 (AI2): the names of the columns that name only a previous or current year
    ("VJ", "LJ") when no year can be told for them (the sheet's name, the title and the
    dates around the table name none, or several); [] otherwise."""
    relative = [name for name, header in columns
                for kind in [classify(header)] if kind and kind["relative"] and not kind["year"]]
    if not relative or resolve(columns, context, names)[0]:
        return []
    return relative


def describe(columns, context=(), names=()):
    """The note lines on a table's period columns: (name, header) pairs; [] unless one
    column holds the same period of an earlier year beside another column of that year
    or of a later one, or (50/2) columns name only a previous or current year that no
    year can be told for."""
    found, end = resolve(columns, context, names)
    if not found:
        lost = unresolved(columns, context, names)
        if lost:
            return ["  period columns: %s name only a previous or current year, and neither "
                    "the sheet's name nor the file names that year: which year each holds "
                    "cannot be told; never write a year for them, say so in the result"
                    % ", ".join(lost)]
        return []
    latest = max(kind["year"] for _, kind in found if kind["year"])
    same = [(name, kind) for name, kind in found if kind["role"] == "same"]
    until = " to %02d-%02d" % end[1:] if end and end[1:] != (12, 31) else ""
    labels, current_cols, full_cols = [], [], []
    for name, kind in found:
        year = kind["year"]
        if kind["role"] == "same":
            text = "%s, the same period%s" % (year, until)
        elif kind["role"] == "current":
            text = "%s%s (the current part year)" % (year, until)
            current_cols.append(name)
        else:
            text = "%s, full year" % year
            full_cols.append(name)
        if kind["relative"] and not classify(dict(columns).get(name))["year"]:
            # 50/2 (AI2): the header names no year ("VJ", "LJ"), the engine told it
            text += " (its header says %s year%s)" % (
                kind["relative"], ", the same months as the current one" if kind.get(
                    "assumed") else "")
        labels.append("%s = %s" % (name, text))
    lines = ["  period columns: %s" % "; ".join(labels)]
    if current_cols:
        bases = [name for name, kind in same if kind["year"] < latest]
        if bases:
            rule = "  compare the same periods: a change of %s against an earlier year uses " \
                   "%s as the base" % (" / ".join(current_cols), " / ".join(bases))
            if full_cols:
                rule += ", never the full year (%s)" % ", ".join(full_cols)
            lines.append(rule + "; name the period in the result (e.g. 01-01%s)" % until)
    return lines
