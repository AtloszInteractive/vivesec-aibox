"""The time window and the order a request asks for, checked on the result rows by code
(AL8, test 22).

"Kinek jár le valamelyik okmánya a következő 90 napban? Kérem a listát Excelben, lejárat
szerint rendezve." (O1, .69): the English result listed two documents that expire in July
and September, beyond the 90 days, and its rows were not in the order of the expiry dates.
Both are facts a date comparison decides, not the model:

    window(request, today)      (start, end, label): the window the request names, counted
                                from the box's date ("a következő 90 napban", "60 napon
                                belül", "in the next 3 months", "within 30 days", "in den
                                nächsten 90 Tagen", "de næste 90 dage") or ending on a date
                                it writes ("2027. március 31-ig", "until 2027-03-31", "bis
                                31.03.2027", "indtil 31. marts 2027"); None without one
    wants_order(request)        True when the request asks for the rows in date order
                                ("lejárat szerint rendezve", "sorted by expiry date",
                                "nach Ablaufdatum sortiert", "sorteret efter udløbsdato")
    date_column(headers, rows)  the column of a result the window or the order is about:
                                the one date column whose header names an expiry, a due
                                date or a deadline, else the table's only date column
    beyond(outputs, window)     [(title, column, [(label, date)])]: rows whose date lies
                                after the window's end
    unsorted(outputs, request)  [(title, column)]: a result the request asks in date order
                                whose rows are not (the rows without a readable date last)
    order(headers, rows, i)     the row order by the date of column i (stable)

A request without a window or an order is not checked; a result with no single date
column of the kind is not either (the safer reading: nothing is claimed about it).
Stdlib only, besides the box's own date reader (tablestore._date_arg).
"""
import calendar
import datetime
import re
import unicodedata

import date_check
import tablestore

ROW_COLUMN = "_row"
MIN_DATED = 2           # a column holding fewer readable dates is no date column
MAX_SHOWN = 6

# The unit words, folded; a short stem only with its own endings ("év" is no prefix).
_UNITS = (
    ("day", r"nap\w*|days?|tag(?:e|en)?|dage?|dagen[e]?|d[oø]gn\w*"),
    ("week", r"het(?:en|et|re|ben|ig|nyi)?|weeks?|wochen?|uger?|ugen[e]?"),
    ("month", r"honap\w*|months?|monat(?:e|en)?|maned(?:er|en|erne)?"),
    ("year", r"ev(?:ben|en|re|ig|et)?|years?|jahr(?:e|en)?|ar(?:et|ene)?"),
)
_NUMBER_WORDS = {
    "egy": 1, "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6, "het": 7,
    "nyolc": 8, "kilenc": 9, "tiz": 10, "tizenket": 12,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "twelve": 12,
    "ein": 1, "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "funf": 5, "sechs": 6, "sieben": 7,
    "acht": 8, "neun": 9, "zehn": 10, "zwolf": 12,
    "en": 1, "et": 1, "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "otte": 8,
    "ni": 9, "ti": 10, "tolv": 12,
}
_COUNT = r"(\d{1,4}|%s)" % "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
_UNIT = r"(%s)\b" % "|".join(pattern for _, pattern in _UNITS)
# "a következő 90 napban", "next 90 days", "nächsten 90 Tagen", "de næste 90 dage"
_NEXT = re.compile(r"\b(?:kovetkezo|elkovetkezo|elkovetkezendo|next|coming|following|"
                   r"nachsten|kommenden|folgenden|naeste|næste|kommende)\s+" + _COUNT
                   + r"\s+" + _UNIT)
# "90 napon belül", "within 30 days", "innerhalb von 30 Tagen", "inden for 30 dage"
_WITHIN = re.compile(r"\b" + _COUNT + r"\s+" + _UNIT + r"\s+belul\b|"
                     r"\b(?:within|innerhalb(?:\s+(?:von|der\s+nachsten))?|inden\s+for"
                     r"(?:\s+de\s+n(?:ae|æ)ste)?)\s+(?:the\s+next\s+)?" + _COUNT + r"\s+"
                     + _UNIT)
# the end of a window written as a date: "...-ig", "until", "bis", "indtil"
_UNTIL_BEFORE = re.compile(r"(?:\buntil|\btill|\bthrough|\bby|\bup\s+to|\bno\s+later\s+than|"
                           r"\bbis(?:\s+(?:zum|spatestens))?|\bspatestens|\bindtil|\bsenest)"
                           r"\s*$")
_UNTIL_AFTER = re.compile(r"^\s*\.?\s*-?\s*(?:[aeiou]?i[g])\b")
# a request for the rows in date order: a sort word near a date word
_SORT = re.compile(r"\b(?:rendez\w*|sorrend\w*|sorba|sort\w*|order(?:ed)?\s+by|"
                   r"in\s+order\s+of|sortier\w*|geordnet|reihenfolge|sorter\w*|"
                   r"raekkefolge|rækkefølge)\b")
_DATE_WORDS = re.compile(r"(?:lejar|esedek|hatarid|ervenyes|datum|expir|due\b|deadline|"
                         r"valid|date\b|dates\b|ablauf|fallig|gultig|frist|datum|udlob|"
                         r"udløb|forfald|gyldig|dato)")
SORT_REACH = 60
# a header that names an expiry, a due date, a deadline
_DUE_HEADER = re.compile(r"(?:lejar|esedek|hatarid|ervenyes|ervenyesseg|kovetkezo|"
                         r"\bnext\b|expir|\bdue\b|deadline|valid|ablauf|fallig|gultig|frist|"
                         r"udlob|udløb|forfald|gyldig)")


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def _count(word):
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word)


def _unit(word):
    for unit, pattern in _UNITS:
        if re.fullmatch(pattern, word):
            return unit
    return None


def _add(today, number, unit):
    if unit == "day":
        return today + datetime.timedelta(days=number)
    if unit == "week":
        return today + datetime.timedelta(weeks=number)
    months = number * (12 if unit == "year" else 1)
    year, month = divmod(today.month - 1 + months, 12)
    year, month = today.year + year, month + 1
    return datetime.date(year, month, min(today.day, calendar.monthrange(year, month)[1]))


def window(request, today):
    """(start, end, label) of the window the request names, or None."""
    if today is None:
        return None
    text = fold(request)
    for pattern in (_NEXT, _WITHIN):
        for match in pattern.finditer(text):
            groups = [g for g in match.groups() if g]
            if len(groups) < 2:
                continue
            number, unit = _count(groups[0]), _unit(groups[1])
            if not number or not unit or number > 3660:
                continue
            end = _add(today, number, unit)
            return today, end, match.group(0).strip()
    original = unicodedata.normalize("NFC", str(request or ""))
    ends = []
    for start, end, day in date_check._date_spans(original):
        if not day:
            continue
        before = fold(original[max(0, start - 30):start])
        after = fold(original[end:end + 6])
        if _UNTIL_BEFORE.search(before) or _UNTIL_AFTER.match(after):
            ends.append((day, original[start:end]))
    if len({day for day, _ in ends}) == 1 and ends[0][0] >= today:
        return today, ends[0][0], ends[0][1]
    return None


def wants_order(request):
    """Whether the request asks for the rows in the order of a date."""
    text = fold(request)
    for match in _SORT.finditer(text):
        near = text[max(0, match.start() - SORT_REACH):match.end() + SORT_REACH]
        if _DATE_WORDS.search(near):
            return True
    return False


def _day(value):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, (int, float)) or value is None:
        return None
    text = str(value).strip()
    if not text or len(text) > 40:
        return None
    try:
        return tablestore._date_arg(text)
    except Exception:  # noqa: BLE001 -- an unreadable cell is no date
        return None


def date_column(headers, rows, keys=None):
    """The index of the result column the window or the order is about, or None: the one
    date column whose header names an expiry or a due date, else the only date column."""
    keys = keys or [None] * len(headers)
    dated = []
    for i, header in enumerate(headers):
        if (keys[i] if i < len(keys) else None) == ROW_COLUMN:
            continue
        days = [_day(row[i]) for row in rows if i < len(row)]
        filled = [row[i] for row in rows if i < len(row) and row[i] not in (None, "")]
        read = [day for day in days if day is not None]
        if len(read) >= min(MIN_DATED, len(rows)) and read and len(read) * 2 >= len(filled):
            dated.append(i)
    due = [i for i in dated if _DUE_HEADER.search(fold(headers[i]))]
    if len(due) == 1:
        return due[0]
    if not due and len(dated) == 1:
        return dated[0]
    return None


def _label(row, skip):
    parts = [str(value) for i, value in enumerate(row)
             if i != skip and value not in (None, "") and not isinstance(value, (int, float))
             and len(str(value)) <= 40]
    return " / ".join(parts[:2]) or "-"


def beyond(outputs, found):
    """[(title, column header, [(row label, date)])] of the rows dated after the window."""
    if not found:
        return []
    _, end, _ = found
    out = []
    for output in outputs:
        rows = output.get("rows") or []
        headers = [str(h) for h in output.get("columns") or []]
        i = date_column(headers, rows, output.get("keys"))
        if i is None:
            continue
        late = [(_label(row, i), _day(row[i])) for row in rows
                if i < len(row) and _day(row[i]) is not None and _day(row[i]) > end]
        if late:
            out.append((output["name"], headers[i], late))
    return out


def order(rows, i):
    """The row indexes in the order of column i's dates (unreadable ones last, stable)."""
    far = datetime.date.max
    return sorted(range(len(rows)), key=lambda n: (
        _day(rows[n][i]) if i < len(rows[n]) and _day(rows[n][i]) else far, n))


def unsorted(outputs, request):
    """[(title, column header)] of the results the request asks in date order whose rows
    are not in that order (either direction is accepted)."""
    if not wants_order(request):
        return []
    out = []
    for output in outputs:
        rows = output.get("rows") or []
        headers = [str(h) for h in output.get("columns") or []]
        i = date_column(headers, rows, output.get("keys"))
        if i is None or len(rows) < 2:
            continue
        days = [_day(row[i]) if i < len(row) else None for row in rows]
        known = [day for day in days if day is not None]
        tail = days[len(known):]
        ordered = all(a <= b for a, b in zip(known, known[1:])) or \
            all(a >= b for a, b in zip(known, known[1:]))
        if not ordered or any(day is not None for day in tail) or \
                days[:len(known)] != known:
            out.append((output["name"], headers[i]))
    return out


def shown(late):
    return "; ".join("%s: %s" % (label, day.isoformat()) for label, day in late[:MAX_SHOWN])
