"""The period written in a sample's texts (R-M17): "47. hét (11.16–11.22)" of the earlier
period becomes the new one's, or a placeholder; never stays.

A filled sample's text (an Excel title cell, a header) often names the period it was made
for: a week ("47. hét", "2026-W47", "KW 47", "week 47", "uge 47"), a date or a range of dates
("11.16–11.22", "2026.11.16.", "2026-11-16", "16.11.2026", "2026. november 16."), a month
("november", "2026. november") or a quarter ("Q4", "4. negyedév", "Q4 2026", "4. Quartal").

    Period.of(query, dates)    the new period: what the request names, else what the data's
                               dates (datetime.date) fall in (one ISO week, one month, one
                               quarter, their first and last day)
    find(text, lang)           the period expressions of a text
    rewrite(text, period, lang)
                               (new text, found): every expression written for the new period
                               in the old one's form (the same separators, padding, language
                               of a month name); None when one of them cannot be told for
                               sure (the caller writes the placeholder instead)

Dates move with the week (a week's range stays that week's days: 11.16–11.22 for week 47 is
11.23–11.29 for week 48); without a week, a range becomes the data's first and last day, a
whole month's range the new month's. A short date (11.16) needs two digits on both sides; it
is month.day in Hungarian and English, day.month in German and Danish when both read.
Pure stdlib.
"""
import calendar
import datetime
import re
import unicodedata

_MONTHS = {
    "hu": ("január", "február", "március", "április", "május", "június", "július",
           "augusztus", "szeptember", "október", "november", "december"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
           "September", "Oktober", "November", "Dezember"),
    "da": ("januar", "februar", "marts", "april", "maj", "juni", "juli", "august",
           "september", "oktober", "november", "december"),
}
_ABBREVIATIONS = {"jan": 1, "feb": 2, "febr": 2, "mar": 3, "márc": 3, "marc": 3, "apr": 4,
                  "ápr": 4, "jun": 6, "jún": 6, "jul": 7, "júl": 7, "aug": 8, "sep": 9,
                  "sept": 9, "szept": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12,
                  "dez": 12}
_MONTH_NAMES = {}
for _lang, _names in _MONTHS.items():
    for _index, _name in enumerate(_names, 1):
        _MONTH_NAMES.setdefault(_name.casefold(), (_index, _lang))
_MONTH_WORD = "|".join(sorted({re.escape(name) for name in _MONTH_NAMES if name != "mai"} |
                              {re.escape(name) + r"\." for name in _ABBREVIATIONS},
                              key=len, reverse=True))
_DASH = r"\s*[-\u2013\u2014]\s*"
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4}

# (kind, pattern): the named groups y (year), w (week), m (month number), d (day), n (month
# name), q (quarter); a range has the groups of its second end with a 2 after the name.
_SHORT = r"(?P<{a}>\d{{2}})\.(?P<{b}>\d{{2}})\.?"
_PATTERNS = [
    ("week", re.compile(r"(?<![\w-])(?P<y>\d{4})-?W(?P<w>\d{2})(?!\w)")),
    ("week", re.compile(r"(?<!\w)(?:KW|W)\s?(?P<w>\d{2})(?!\w)")),
    ("week", re.compile(r"(?<![\w.])(?P<w>\d{1,2})\.\s*(?:hét|heti|woche|uge)(?!\w)", re.I)),
    ("week", re.compile(r"(?<!\w)(?:week|woche|uge|hét)\s+(?P<w>\d{1,2})(?![\w.])", re.I)),
    ("range", re.compile(r"(?<![\d.])(?P<y>\d{4})[.\-/]\s?(?P<m>\d{1,2})[.\-/]\s?(?P<d>\d{1,2})"
                         r"\.?" + _DASH + r"(?:(?P<y2>\d{4})[.\-/]\s?)?(?P<m2>\d{1,2})[.\-/]\s?"
                         r"(?P<d2>\d{1,2})\.?(?![\d.])")),
    ("range", re.compile(r"(?<![\d.])(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})" + _DASH +
                         r"(?P<d2>\d{1,2})\.(?P<m2>\d{1,2})\.(?P<y2>\d{4})(?![\d.])")),
    ("range", re.compile(r"(?<![\d.])" + _SHORT.format(a="a", b="b") + _DASH +
                         _SHORT.format(a="a2", b="b2") + r"(?![\d.])")),
    ("range", re.compile(r"(?<![\w.])(?:(?P<y>\d{4})\.?\s+)?(?P<n>" + _MONTH_WORD + r")\s*"
                         r"(?P<d>\d{1,2})\.?" + _DASH + r"(?P<d2>\d{1,2})\.?(?![\d.])", re.I)),
    ("date", re.compile(r"(?<![\d.])(?P<y>\d{4})[.\-/]\s?(?P<m>\d{1,2})[.\-/]\s?(?P<d>\d{1,2})"
                        r"\.?(?![\d.])")),
    ("date", re.compile(r"(?<![\d.])(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})(?![\d.])")),
    ("date", re.compile(r"(?<![\w.])(?:(?P<y>\d{4})\.?\s+)?(?P<n>" + _MONTH_WORD + r")\s*"
                        r"(?P<d>\d{1,2})\.?(?![\d.])", re.I)),
    ("date", re.compile(r"(?<![\d.])" + _SHORT.format(a="a", b="b") + r"(?![\d.])")),
    ("quarter", re.compile(r"(?<!\w)(?:(?P<y>\d{4})\s?)?Q(?P<q>[1-4])(?:\s?(?P<y2>\d{4}))?(?!\w)")),
    ("quarter", re.compile(r"(?<!\w)(?:(?P<y>\d{4})\.?\s+)?(?P<q>[1-4]|IV|I{1,3})\.\s*"
                           r"(?:negyedév|quartal|kvartal)(?!\w)", re.I)),
    ("month", re.compile(r"(?<![\w.])(?:(?P<y>\d{4})\.?\s+)?(?P<n>" + _MONTH_WORD + r")"
                         r"(?:\s+(?P<y2>\d{4}))?(?!\w)", re.I)),
]


def date_text(date, lang=None):
    """A date as the language writes it: 2026. december 13. / 13 December 2026 /
    13. Dezember 2026 / 13. december 2026 (English when the language is not known)."""
    names = _MONTHS.get(lang) or _MONTHS["en"]
    month = names[date.month - 1]
    if lang == "hu":
        return "%d. %s %d." % (date.year, month, date.day)
    if lang in ("de", "da"):
        return "%d. %s %d" % (date.day, month, date.year)
    return "%d %s %d" % (date.day, month, date.year)


def _fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def _month_of(name):
    """(month, lang, abbreviated) of a month name, or None."""
    key = str(name or "").strip().rstrip(".").casefold()
    if key in _MONTH_NAMES:
        month, lang = _MONTH_NAMES[key]
        return month, lang, False
    folded = _fold(key)
    for abbreviation, month in _ABBREVIATIONS.items():
        if folded == _fold(abbreviation):
            return month, None, True
    return None


def _short(a, b, lang):
    """(month, day) of a short "11.16" date: month.day unless that cannot be, or the
    language writes day.month and both can be."""
    month_day = 1 <= a <= 12 and 1 <= b <= 31
    day_month = 1 <= b <= 12 and 1 <= a <= 31
    if month_day and day_month:
        return (b, a) if lang in ("de", "da") else (a, b)
    if month_day:
        return a, b
    if day_month:
        return b, a
    return None


class Expression:
    """One period expression: its kind, span, the groups' spans and values."""

    def __init__(self, kind, match, lang):
        self.kind = kind
        self.match = match
        self.start, self.end = match.span()
        self.groups = {key: value for key, value in match.groupdict().items()
                       if value is not None}
        self.lang = lang
        self.order = None        # "md" or "dm" of a short date (a, b groups)
        self.valid = self._read()

    def _read(self):
        g = self.groups
        if "a" in g:
            ends = [_short(int(g["a"]), int(g["b"]), self.lang)]
            if "a2" in g:
                ends.append(_short(int(g["a2"]), int(g["b2"]), self.lang))
            if None in ends:
                return False
            self.order = "md" if ends[0] == (int(g["a"]), int(g["b"])) else "dm"
            self.months = [end[0] for end in ends]
            self.days = [end[1] for end in ends]
            return True
        if "n" in g:
            found = _month_of(g["n"])
            if found is None:
                return False
            self.month_name = found
            self.months = [found[0]]
        elif "m" in g:
            self.months = [int(g["m"])] + ([int(g["m2"])] if "m2" in g else [])
        if "d" in g:
            self.days = [int(g["d"])] + ([int(g["d2"])] if "d2" in g else [])
            if self.kind == "range" and "m2" not in g and "n" in g:
                self.months = self.months * 2
        if "w" in g and not 1 <= int(g["w"]) <= 53:
            return False
        if any(not 1 <= m <= 12 for m in getattr(self, "months", [])) or \
                any(not 1 <= d <= 31 for d in getattr(self, "days", [])):
            return False
        return True

    @property
    def year(self):
        for key in ("y", "y2"):
            if key in self.groups:
                return int(self.groups[key])
        return None


def find(text, lang=None):
    """The period expressions of a text, without overlaps (the first pattern wins)."""
    text = str(text or "")
    taken, out = [], []
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end() for start, end in taken):
                continue
            expression = Expression(kind, match, lang)
            if not expression.valid:
                continue
            taken.append(match.span())
            out.append(expression)
    out.sort(key=lambda item: item.start)
    return out


def _quarter(month):
    return (month - 1) // 3 + 1


def _last_day(year, month):
    return calendar.monthrange(year, month)[1]


class Period:
    """The new period: `week` (year, week), `month` (year, month), `quarter` (year, quarter),
    `first`, `last` (datetime.date), each None when not told."""

    def __init__(self, week=None, month=None, quarter=None, first=None, last=None):
        self.week, self.month, self.quarter = week, month, quarter
        self.first, self.last = first, last

    @classmethod
    def of(cls, query="", dates=(), lang=None):
        dates = sorted({value for value in dates if isinstance(value, datetime.date)})
        first, last = (dates[0], dates[-1]) if dates else (None, None)
        week = month = quarter = None
        named = [item for item in find(query, lang)]
        years = [item.year for item in named if item.year] + \
            ([first.year] if first else []) + [datetime.date.today().year]
        year = years[0]
        for item in named:
            if item.kind == "week" and week is None:
                week = (item.year or year, int(item.groups["w"]))
            elif item.kind in ("date", "range") and item.year and hasattr(item, "days"):
                try:
                    ends = [datetime.date(item.year if index == 0 or "y2" not in item.groups
                                          else int(item.groups["y2"]), m, d)
                            for index, (m, d) in enumerate(zip(item.months, item.days))]
                except ValueError:
                    continue
                if not dates:
                    first, last = ends[0], ends[-1]
            elif item.kind == "month" and month is None:
                month = (item.year or year, item.months[0])
            elif item.kind == "quarter" and quarter is None:
                quarter = (item.year or year, _roman(item.groups["q"]))
        if month is None:
            # the request may inflect it: "a 2026. decemberi jelentés", "novemberben"
            loose = re.search(r"(?<![\w.])(?:(?P<y>\d{4})\.?\s+)?(?P<n>" + _MONTH_WORD +
                              r")[^\W\d_]*", str(query or ""), re.I)
            found = _month_of(loose.group("n")) if loose else None
            if found:
                month = (int(loose.group("y")) if loose.group("y") else year, found[0])
        if week is None and first and first.isocalendar()[:2] == last.isocalendar()[:2]:
            week = tuple(first.isocalendar()[:2])
        if month is None and first and (first.year, first.month) == (last.year, last.month):
            month = (first.year, first.month)
        if month is None and week is not None:
            monday = _monday(*week)
            sunday = monday + datetime.timedelta(days=6)
            if (monday.year, monday.month) == (sunday.year, sunday.month):
                month = (monday.year, monday.month)
        if quarter is None and month is not None:
            quarter = (month[0], _quarter(month[1]))
        if quarter is None and first and first.year == last.year and \
                _quarter(first.month) == _quarter(last.month):
            quarter = (first.year, _quarter(first.month))
        return cls(week, month, quarter, first, last)

    def known(self):
        return any((self.week, self.month, self.quarter, self.first))


def _roman(text):
    text = str(text).upper()
    return _ROMAN[text] if text in _ROMAN else int(text)


def _monday(year, week):
    return datetime.date.fromisocalendar(year, week, 1)


def _put(text, spans, values):
    """`text` with each span replaced by its value, from the right."""
    for (start, end), value in sorted(zip(spans, values), reverse=True):
        text = text[:start] + value + text[end:]
    return text


def _number(old, value):
    return str(value).zfill(len(old)) if old.startswith("0") or len(old) > len(str(value)) \
        else str(value)


def _month_word(old, month):
    found = _month_of(old)
    if found is None:
        return None
    _, lang, abbreviated = found
    if abbreviated:
        return None
    word = _MONTHS[lang][month - 1]
    stripped = old.rstrip(".")
    if stripped[:1].isupper():
        word = word[:1].upper() + word[1:]
    elif stripped[:1].islower():
        word = word[:1].lower() + word[1:]
    return word + old[len(stripped):]


def _old_year(expression, period, text_year):
    year = expression.year or text_year
    if year:
        return year
    anchor = period.first or (_monday(*period.week) if period.week else None)
    if anchor is None:
        return None
    months = getattr(expression, "months", [anchor.month])
    return anchor.year - 1 if months[0] - anchor.month > 6 else anchor.year


def _new_dates(expression, period, old_week, text_year):
    """The new dates of a date or range expression, or None."""
    year = _old_year(expression, period, text_year)
    if year is None:
        return None
    try:
        old = [datetime.date(year, m, d) for m, d in zip(expression.months, expression.days)]
    except ValueError:
        return None
    if len(old) == 2 and old[1] < old[0]:
        try:
            old[1] = old[1].replace(year=year + 1)
        except ValueError:
            return None
    if period.week is not None:
        start = _monday(*old_week) if old_week else old[0] - datetime.timedelta(
            days=old[0].weekday())
        delta = _monday(*period.week) - start
        return [day + delta for day in old]
    if len(old) == 2 and period.month is not None and old[0].day == 1 and \
            old[1] == old[0].replace(day=_last_day(old[0].year, old[0].month)):
        y, m = period.month
        return [datetime.date(y, m, 1), datetime.date(y, m, _last_day(y, m))]
    if len(old) == 2 and period.first:
        return [period.first, period.last]
    if len(old) == 1 and period.first and period.first == period.last:
        return [period.first]
    return None


def _write_dates(text, expression, new):
    g, m = expression.groups, expression.match
    spans, values = [], []

    def put(group, value):
        if group in g:
            spans.append((m.start(group) - expression.start, m.end(group) - expression.start))
            values.append(_number(g[group], value))
    piece = text[expression.start:expression.end]
    ends = [("", 0)] + ([("2", 1)] if len(new) > 1 else [])
    for suffix, index in ends:
        day = new[index]
        if "a" in g:
            first, second = (day.month, day.day) if expression.order == "md" else \
                (day.day, day.month)
            put("a" + suffix, first)
            put("b" + suffix, second)
            continue
        put("y" + suffix, day.year)
        put("d" + suffix, day.day)
        if "m" + suffix in g:
            put("m" + suffix, day.month)
    if "n" in g:
        if len(new) > 1 and new[0].month != new[1].month:
            return None
        word = _month_word(g["n"], new[0].month)
        if word is None:
            return None
        spans.append((m.start("n") - expression.start, m.end("n") - expression.start))
        values.append(word)
    return _put(piece, spans, values)


def rewrite(text, period, lang=None):
    """(new text, expressions found); the text None when an expression cannot be written
    for the new period for sure."""
    text = str(text or "")
    found = find(text, lang)
    if not found:
        return text, []
    years = [item.year for item in found if item.year]
    text_year = years[0] if years else None
    weeks = [item for item in found if item.kind == "week"]
    old_week = None
    if weeks:
        year = weeks[0].year or text_year or (period.week[0] if period.week else None)
        if year:
            old_week = (year, int(weeks[0].groups["w"]))
    pieces = []
    for item in found:
        g, m = item.groups, item.match
        piece = text[item.start:item.end]
        if item.kind == "week":
            if period.week is None:
                return None, found
            spans = [(m.start("w") - item.start, m.end("w") - item.start)]
            values = [_number(g["w"], period.week[1])]
            if "y" in g:
                spans.append((m.start("y") - item.start, m.end("y") - item.start))
                values.append(str(period.week[0]))
            pieces.append(_put(piece, spans, values))
        elif item.kind in ("date", "range"):
            new = _new_dates(item, period, old_week, text_year)
            written = _write_dates(text, item, new) if new else None
            if written is None:
                return None, found
            pieces.append(written)
        elif item.kind == "month":
            if period.month is None:
                return None, found
            word = _month_word(g["n"], period.month[1])
            if word is None:
                return None, found
            spans = [(m.start("n") - item.start, m.end("n") - item.start)]
            values = [word]
            for key in ("y", "y2"):
                if key in g:
                    spans.append((m.start(key) - item.start, m.end(key) - item.start))
                    values.append(str(period.month[0]))
            pieces.append(_put(piece, spans, values))
        else:
            if period.quarter is None:
                return None, found
            q = g["q"]
            new_q = str(period.quarter[1])
            if q.upper() in _ROMAN and not q.isdigit():
                new_q = {value: key for key, value in _ROMAN.items()}[period.quarter[1]]
            spans = [(m.start("q") - item.start, m.end("q") - item.start)]
            values = [new_q]
            for key in ("y", "y2"):
                if key in g:
                    spans.append((m.start(key) - item.start, m.end(key) - item.start))
                    values.append(str(period.quarter[0]))
            pieces.append(_put(piece, spans, values))
    out = text
    for item, piece in sorted(zip(found, pieces), key=lambda pair: -pair[0].start):
        out = out[:item.start] + piece + out[item.end:]
    return out, found
