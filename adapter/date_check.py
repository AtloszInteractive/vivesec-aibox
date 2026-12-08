"""Day counts between dates, checked by arithmetic (test 6, V1).

"How many days before the audit did the qualification expire?" was answered
"1090 days": the model took the wrong date and also subtracted wrongly, and the
number check let it through because the figure stood in the full review's own
per-file answer (model text) and its digits occur in a CSV row of the sources.

A day count in an answer ("38 nap", "38 nappal", "38 days", "38 Tage", "38 dage")
is supported only when
- the sources write that number as a figure of its own (a payment term of
  "30 nap", a delay column "Késés (nap): 12"; never digits inside a date, a code
  or a longer number), or the length of a date range they write on one line
  ("2026-06-01 – 2026-08-29": 89 or 90 days; X13, test 8), or
- it is the difference of two dates the answer itself writes (inclusive
  counting, one more, allowed): the dates are checked against the sources by
  the usual number check, the subtraction here.

A day count no date pair of the answer gives and no source writes is
unsupported, whatever its digits match. Business days are not checked here
(they need a calendar).

A number of hours ("79 óra", "79 hours", "79 Stunden", "79 timer"; test 8, X16) is
held to the same rule: a figure the sources write, or the whole hours between two
dates with a time of day the answer writes ("2026-11-02 08:15 -> 2026-11-05 15:15",
a date without its year before a time takes the year of the last full date;
rounded down, to the nearest or up, so "29 óra 30 perc" passes), or 24 times the
days between two dates it writes. Pure stdlib, no I/O.
"""
import datetime
import re
import unicodedata

_MONTHS = {
    1: ("január", "jan", "january", "januar", "jänner"),
    2: ("február", "febr", "feb", "february", "februar"),
    3: ("március", "márc", "mar", "march", "marts", "märz", "marz"),
    4: ("április", "ápr", "apr", "april"),
    5: ("május", "máj", "may", "maj", "mai"),
    6: ("június", "jún", "jun", "june", "juni"),
    7: ("július", "júl", "jul", "july", "juli"),
    8: ("augusztus", "aug", "august"),
    9: ("szeptember", "szept", "sept", "sep", "september"),
    10: ("október", "okt", "oct", "october", "oktober"),
    11: ("november", "nov"),
    12: ("december", "dec", "dezember"),
}
_MONTH_OF = {name: month for month, names in _MONTHS.items() for name in names}
_MONTH = "|".join(sorted(map(re.escape, _MONTH_OF), key=len, reverse=True))

# 2026-10-31, 2026.10.31., 2026. 10. 31., 2026/10/31
_YMD = re.compile(r"(?<!\d)((?:19|20)\d{2})\s?[-./]\s?(\d{1,2})\s?[-./]\s?(\d{1,2})(?!\d)")
# 31.10.2026, 31. 10. 2026 (German, Danish)
_DMY = re.compile(r"(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.\s?((?:19|20)\d{2})(?!\d)")
# 2026. október 31., 2026 October 31
_Y_MONTH_D = re.compile(r"(?<!\d)((?:19|20)\d{2})\.?\s+(%s)\.?\s+(\d{1,2})(?!\d)" % _MONTH,
                        re.IGNORECASE)
# 31 October 2026, 31. Oktober 2026, 31. oktober 2026
_D_MONTH_Y = re.compile(r"(?<!\d)(\d{1,2})\.?\s+(%s)\.?\s+((?:19|20)\d{2})(?!\d)" % _MONTH,
                        re.IGNORECASE)
# October 31, 2026
_MONTH_D_Y = re.compile(r"(?<![^\W\d_])(%s)\.?\s+(\d{1,2}),?\s+((?:19|20)\d{2})(?!\d)" % _MONTH,
                        re.IGNORECASE)

# A number of calendar days: "38 nap", "38 nappal", "38 napot", "38 naptári nap", "38 days",
# "38 calendar days", "38 Tage", "38 Kalendertage", "38 dage", "38 kalenderdage". Not
# "munkanap", "working days", "Arbeitstage", "arbejdsdage".
_DAYS = re.compile(
    r"(?<![\d.,\-/])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,6})(?:\s*-?\s*)"
    r"(?:napt[aá]ri\s+)?(?:nap(?:ot|pal|ig|ja|j[aá]val|ra|on|os\w*|nyi)?"
    r"|(?:calendar\s+)?days?|(?:kalender)?tagen?|(?:kalender)?dage|dag(?:en)?)(?![^\W\d_])",
    re.IGNORECASE)
# A figure of its own: not part of a date ("2026-10-31") or a code ("TAN-FM-19044"); a
# CSV field after a comma counts ("2026-11-20,38").
_FIGURE = re.compile(r"(?<!\d)(?<!\d[.\-/])(?<![^\W\d_]-)"
                     r"(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?!\d|[\-/.]\d)")


def _date(year, month, day):
    try:
        return datetime.date(int(year), int(month), int(day))
    except (TypeError, ValueError):
        return None


def _date_spans(text):
    """[(start, end, date)] of the calendar dates the text writes, by position."""
    found = []
    for m in _YMD.finditer(text):
        found.append((m.start(), m.end(), _date(m.group(1), m.group(2), m.group(3))))
    for m in _DMY.finditer(text):
        found.append((m.start(), m.end(), _date(m.group(3), m.group(2), m.group(1))))
    for m in _Y_MONTH_D.finditer(text):
        found.append((m.start(), m.end(),
                      _date(m.group(1), _MONTH_OF[m.group(2).lower()], m.group(3))))
    for m in _D_MONTH_Y.finditer(text):
        found.append((m.start(), m.end(),
                      _date(m.group(3), _MONTH_OF[m.group(2).lower()], m.group(1))))
    for m in _MONTH_D_Y.finditer(text):
        found.append((m.start(), m.end(),
                      _date(m.group(3), _MONTH_OF[m.group(1).lower()], m.group(2))))
    return sorted(found, key=lambda item: item[0])


def dates(text):
    """The calendar dates the text writes, in order of first appearance."""
    text = unicodedata.normalize("NFC", text or "")
    out = []
    for _, _, d in _date_spans(text):
        if d is not None and d not in out:
            out.append(d)
    return out


def _value(digits):
    return int(re.sub(r"\D", "", digits))


# X16 (test 8): a number of hours ("79 óra", "79 órát", "79 órával", "79 hours", "79 Stunden",
# "79 timer"), held to the same rule as a day count.
_HOURS = re.compile(
    r"(?<![\d.,\-/:])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,6})(?:\s*-?\s*)"
    r"(?:[oó]r[aá](?:t|val|ja|j[aá]t|n|ig|ra|s\w*|nyi)?|hours?|hrs?|stunden?|timer)"
    r"(?![^\W\d_])",
    re.IGNORECASE)
_TIME = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?!\d|:\d)")
# What may stand between a date and its time: "2026-11-02 08:15", "2026. nov. 2-án 8:15-kor",
# "2 November 2026 at 08:15", "02.11.2026 um 8:15", "kl. 8:15".
_DATE_TIME_GAP = re.compile(r"^\.?(?:-?[aá]n|-?[eé]n|-?i)?[\s,]*(?:at|um|kl\.?|klokken)?\s*$",
                            re.IGNORECASE)
# A date without its year right before a time ("09-04 15:30", "szeptember 4. 15:30"): the
# year is the one of the last full date before it.
_MD = re.compile(r"(?<![\d\-./])(\d{1,2})[-./](\d{1,2})\.?(?![\d\-./])")
_MONTH_D = re.compile(r"(?<![^\W\d_])(%s)\.?\s+(\d{1,2})\.?(?!\d)" % _MONTH, re.IGNORECASE)


def _datetime_spans(text):
    """[(start, datetime)] of the dates with a time of day the text writes."""
    full = [(s, e, d) for s, e, d in _date_spans(text) if d is not None]
    partial = []
    for m in _MD.finditer(text):
        partial.append((m.start(), m.end(), int(m.group(1)), int(m.group(2))))
    for m in _MONTH_D.finditer(text):
        partial.append((m.start(), m.end(), _MONTH_OF[m.group(1).lower()], int(m.group(2))))
    out = []
    for t in _TIME.finditer(text):
        best = None
        for s, e, d in full:
            if e <= t.start() and _DATE_TIME_GAP.match(text[e:t.start()]):
                best = (s, d)
        if best is None:
            for s, e, month, day in partial:
                if (e > t.start() or not _DATE_TIME_GAP.match(text[e:t.start()])
                        or any(fs <= s < fe for fs, fe, _ in full)):
                    continue
                years = [d.year for fs, _, d in full if fs < s]
                if years:
                    best = (s, _date(years[-1], month, day))
        if best is None or best[1] is None:
            continue
        out.append((best[0], datetime.datetime.combine(
            best[1], datetime.time(int(t.group(1)), int(t.group(2))))))
    return out


def datetimes(text):
    """The dates with a time of day the text writes, in order of first appearance."""
    text = unicodedata.normalize("NFC", text or "")
    out = []
    for _, moment in sorted(_datetime_spans(text), key=lambda item: item[0]):
        if moment not in out:
            out.append(moment)
    return out


def hour_counts(text):
    """[(value, start, end)] of the numbers of hours the text states."""
    text = unicodedata.normalize("NFC", text or "")
    return [(_value(m.group(1)), m.start(1), m.end(1)) for m in _HOURS.finditer(text)]


def _hour_differences(text):
    """Whole hours between two moments the text writes (rounded down, to the nearest
    or up: "29 óra 30 perc" is 29), and 24 times the days between two dates."""
    out = set()
    moments = datetimes(text)
    for i, a in enumerate(moments):
        for b in moments[i + 1:]:
            seconds = abs((b - a).total_seconds())
            out.update((int(seconds // 3600), int(round(seconds / 3600.0)),
                        int(-(-seconds // 3600))))
    for gap in _differences(dates(text)):
        out.add(gap * 24)
    return out


def day_counts(text):
    """[(value, start, end)] of the day counts the text states."""
    text = unicodedata.normalize("NFC", text or "")
    return [(_value(m.group(1)), m.start(1), m.end(1)) for m in _DAYS.finditer(text)]


def figures(texts):
    """The numbers the texts write as figures of their own."""
    out = set()
    for text in texts:
        for m in _FIGURE.finditer(unicodedata.normalize("NFC", text or "")):
            out.add(_value(m.group(0)))
    return out


def _differences(found):
    out = set()
    for i, a in enumerate(found):
        for b in found[i + 1:]:
            gap = abs((a - b).days)
            out.update((gap, gap + 1))
    return out


# A day with the month's name and no year: "június 1-jétől augusztus 29-ig", "1. Juni bis
# 29. August". Short names ("mai", "mar") are common words, left out.
_LONG_MONTH = "|".join(sorted((re.escape(n) for n in _MONTH_OF if len(n) >= 4),
                              key=len, reverse=True))
_NAMED_DAY = re.compile(r"(?<![^\W\d_])(?:(?P<m1>%s)\.?\s*(?P<d1>\d{1,2})(?!\d)"
                        r"|(?P<d2>\d{1,2})\.?\s+(?P<m2>%s)(?![^\W\d_]))"
                        % (_LONG_MONTH, _LONG_MONTH), re.IGNORECASE)
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def _named_days(line):
    """The days of a line written with the month's name, in the line's year (or a year
    with no 29 February); a later month earlier in the year is in the next year."""
    year = _YEAR.search(line)
    year = int(year.group(1)) if year else 2025
    out = []
    for m in _NAMED_DAY.finditer(line):
        month = _MONTH_OF[(m.group("m1") or m.group("m2")).lower()]
        day = _date(year, month, m.group("d1") or m.group("d2"))
        if day is not None and out and day < out[-1]:
            day = _date(year + 1, month, day.day)
        if day is not None and day not in out:
            out.append(day)
    return out


def spans(texts):
    """(days, months) of the date ranges the texts write: two dates next to each other on
    one line. "2026-06-01 – 2026-08-29" is 89 days apart, 90 counting both ends; a range
    that ends the day before (or on) the start's day of a later month is whole months
    ("2026-06-01 – 2026-08-31": 3). X13 (test 8)."""
    days, months = set(), set()
    for text in texts:
        for line in unicodedata.normalize("NFC", text or "").split("\n"):
            found = dates(line)
            if len(found) < 2:
                found = _named_days(line)
            for a, b in zip(found, found[1:]):
                a, b = min(a, b), max(a, b)
                gap = (b - a).days
                days.update((gap, gap + 1))
                for end in (b, b + datetime.timedelta(days=1)):
                    count = (end.year - a.year) * 12 + end.month - a.month
                    if end.day == a.day and count > 0:
                        months.add(count)
    return days, months


def unsupported(text, sources):
    """[(value, start, end)] of the day and hour counts in `text` that neither a pair of
    its own dates (or dates with times), a figure of the `sources` (texts) nor a date range
    of theirs (days only) supports."""
    days, hours = day_counts(text), hour_counts(text)
    if not days and not hours:
        return []
    written = figures(sources)
    bad = []
    if days:
        proven_days = _differences(dates(text))
        span_days = spans(sources)[0]
        bad += [c for c in days
                if c[0] not in proven_days and c[0] not in written and c[0] not in span_days]
    if hours:
        proven_hours = _hour_differences(text)
        bad += [c for c in hours if c[0] not in proven_hours and c[0] not in written]
    return sorted(bad, key=lambda c: c[1])


def proven(text):
    """The day and hour counts of `text` its own dates prove by subtraction (as digit
    strings, the form the number check compares)."""
    gaps = _differences(dates(text))
    out = {str(value) for value, _, _ in day_counts(text) if value in gaps}
    hours = hour_counts(text)
    if hours:
        spans = _hour_differences(text)
        out |= {str(value) for value, _, _ in hours if value in spans}
    return out


def replace_unsupported(text, sources, marker):
    """(text, removed): each unsupported day count's number replaced by `marker`."""
    text = unicodedata.normalize("NFC", text or "")
    bad = unsupported(text, sources)
    for _, start, end in sorted(bad, key=lambda c: c[1], reverse=True):
        text = text[:start] + marker + text[end:]
    return text, len(bad)
