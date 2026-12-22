"""Table engine of the office agent: one in-memory SQLite database per task.

Source tables are loaded from a header and rows (the extraction gives them);
column names are cleaned into plain SQL identifiers and the catalog keeps the
original ones. Every table has `_row`, the row number in the source (the Excel
row), so a result row can be traced back to its source.

The model never writes into the database: `query` runs exactly one SELECT (or
WITH ... SELECT) under an authorizer that only allows reading, within a time
and a row limit. The result is stored as a new table that later queries can
use, and every query is recorded in the trace.

Values are typed when loaded: numbers stay numbers, dates become ISO text
(YYYY-MM-DD), everything else text. Rounding is left to the query, at the end:
`round_half_up` rounds like Excel's ROUND (half away from zero).

A work pack's tables are loaded with `summaries` (R-K2): the file's subtotal,
total and group heading rows (summary_rows.py) are kept out of the data, in a
table `<name>_totals` of their own, so a SUM over the data never counts a
record twice.

Stdlib only: the adapter has no third-party dependencies.
"""
import calendar
import copy
import datetime
import decimal
import re
import sqlite3
import threading
import time
import unicodedata

import company_names
import document_fields
import summary_rows


class TableError(ValueError):
    """A load or query the engine refused or could not run. The message is
    meant for the model, so it can correct its query."""


DEFAULT_SQL_TIMEOUT = 5.0
DEFAULT_MAX_RESULT_ROWS = 10000
DEFAULT_MAX_TOTAL_ROWS = 300000    # a full work pack (200000) leaves room for result tables
DEFAULT_MAX_COLUMNS = 200
MAX_SQL_LENGTH = 20000
MAX_VALUE_LENGTH = 10 * 1024 * 1024
MAX_NAME_LENGTH = 48
ROW_COLUMN = "_row"
KIND_COLUMN = "_row_kind"    # the kind of a summary row: subtotal, total or group
SUMMARY_SUFFIX = "_totals"   # the name of a table's summary-row table: <table>_totals
MAX_FILE_TOTALS = 5          # total rows of one table whose figures the catalog keeps
MAX_LISTED_SUMMARY = 20
MAX_LISTED_VALUES = 12       # a source text column with this many values or fewer lists them
LISTED_VALUE_CHARS = 40

# SQLite keywords (https://sqlite.org/lang_keywords.html): a cleaned name that
# collides with one gets a trailing underscore, so it never needs quoting.
_KEYWORDS = frozenset("""
abort action add after all alter always analyze and as asc attach autoincrement before begin
between by cascade case cast check collate column commit conflict constraint create cross current
current_date current_time current_timestamp database default deferrable deferred delete desc
detach distinct do drop each else end escape except exclude exclusive exists explain fail filter
first following for foreign from full generated glob group groups having if ignore immediate in
index indexed initially inner insert instead intersect into is isnull join key last left like
limit match materialized natural no not nothing notnull null nulls of offset on or order others
outer over partition plan pragma preceding primary query raise range recursive references regexp
reindex release rename replace restrict returning right rollback row rows savepoint select set
table temp temporary then ties to transaction trigger unbounded union unique update using vacuum
values view virtual when where window with without
""".split())

_ALLOWED_ACTIONS = frozenset((sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ,
                              sqlite3.SQLITE_FUNCTION,
                              getattr(sqlite3, "SQLITE_RECURSIVE", 33)))
_DENIED_FUNCTIONS = frozenset(("load_extension",))

_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DOTTED_DATE = re.compile(r"^(\d{4})\.\s?(\d{1,2})\.\s?(\d{1,2})\.?$")
_SLASHED_YMD = re.compile(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$")
_NUMERIC_DMY = re.compile(r"^(\d{1,2})\s?([./-])\s?(\d{1,2})\s?\2\s?(\d{4})\.?$")
_WRITTEN_YMD = re.compile(r"^(\d{4})\.?\s*([^\W\d_]{3,}\.?)\s*(\d{1,2})\.?$")
_WRITTEN_DMY = re.compile(r"^(\d{1,2})\.?\s*([^\W\d_]{3,}\.?),?\s*(\d{4})\.?$")
_WRITTEN_MDY = re.compile(r"^([^\W\d_]{3,}\.?)\s*(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})$")
# an ISO date the query wrote that is none (2026-20-12, 2027-03-10-)
_BROKEN_ISO = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}[-./\s]*$")
# The months of the box's languages (HU, EN, DE, DA), folded, with their usual
# abbreviations.
_MONTHS = {}
for _number, _names in enumerate((
        "januar jan january janner jänner",
        "februar febr feb february",
        "marcius marc mar march marz maerz marts",
        "aprilis apr april",
        "majus maj may mai",
        "junius jun june juni",
        "julius jul july juli",
        "augusztus aug august",
        "szeptember szept sep sept september",
        "oktober okt oct october",
        "november nov",
        "december dec dezember"), 1):
    for _name in _names.split():
        _MONTHS[unicodedata.normalize("NFKD", _name).encode("ascii", "ignore").decode()] = _number
_ISO_DATETIME = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?$")
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")
_GROUPED = re.compile(r"^[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?$")
_EN_GROUPED = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+\.\d+$")
_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+$")
# 54/5 (AL6): grouping that can only be thousands: "1.234.567", "1.234,5", "1,234,567"
_DOT_GROUPED = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3})+,\d+$")
_DOT_GROUPS = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3}){2,}$")
_EN_GROUPS = re.compile(r"^[+-]?\d{1,3}(?:,\d{3}){2,}$")
# "30.000", "1,500": one group of three after one separator, thousands or a decimal;
# the column decides (_grouping)
_ONE_GROUP = re.compile(r"^[+-]?[1-9]\d{0,2}([.,])\d{3}$")
# a header naming a currency or a price: a sum of money writes no thousandths
_MONEY_HEADER = re.compile(
    r"(?<![^\W\d_])(?:ft|huf|forint|eur|euro|usd|dkk|kr|gbp|chf|sek|nok|pln|czk|ar|arak|"
    r"dij|dija|dijak|osszeg|egysegar|price|prices|fee|fees|cost|amount|preis|betrag|"
    r"gebuhr|kosten|pris|belob|gebyr)(?![^\W\d_])|[\u20ac$\u00a3]")


def clean_name(text, fallback="col"):
    """A plain lowercase SQL identifier: accents dropped, everything else that
    is not a letter or digit becomes `_`; never a keyword, never starting
    with a digit."""
    folded = unicodedata.normalize("NFKD", str(text or ""))
    ascii_text = "".join(ch for ch in folded if not unicodedata.combining(ch))
    name = re.sub(r"[^0-9a-z]+", "_", ascii_text.lower()).strip("_")
    if not name:
        name = fallback
    if name and name[0].isdigit():
        name = "c_" + name
    name = name[:MAX_NAME_LENGTH].rstrip("_")
    if name in _KEYWORDS:
        name += "_"
    return name


def _sheet_letter(position):
    letters = ""
    while position > 0:
        position, rest = divmod(position - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _original_note(column):
    """The schema's note of a column's header. 54/12 (AL16): a source column with no header
    says so, with its place in the file, so that no name of the model's own stands for it."""
    original = str(column["original"] or "")
    if original == column["name"]:
        return ""
    if not original.strip():
        found = re.fullmatch(r"col_(\d+)", column["name"])
        if found:
            return " (no header in the file, column %s)" % _sheet_letter(int(found.group(1)))
        return ""
    return " (%s)" % original


def _table_name(hint, fallback):
    name = clean_name(hint, fallback)
    # SQLite reserves sqlite_* for its own objects
    return "t_" + name if name.startswith("sqlite_") else name


def _repeats_header(row, columns):
    """A result row that only repeats its own column names ('"Kód"', '"Állapot"'): a header
    row the model wrote as data (40/5, UC14 .57: the table of risks), no row of the result."""
    matched = 0
    for value, column in zip(row, columns):
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if not isinstance(value, str) or clean_name(value, "") != clean_name(column, ""):
            return False
        matched += 1
    return matched >= 2


def _unique(name, taken):
    if name not in taken:
        return name
    n = 2
    while True:
        candidate = "%s_%d" % (name[:MAX_NAME_LENGTH - 4], n)
        if candidate not in taken:
            return candidate
        n += 1


# --- value typing ----------------------------------------------------------

def _parse_number(text):
    """A number written as text, or None. Hungarian (1 234,5) and English
    (1,234.5) grouping are read; an ambiguous 1,234 is not a number. A trailing
    % gives the fraction, as Excel stores it."""
    s = text.strip()
    percent = s.endswith("%")
    if percent:
        s = s[:-1].rstrip()
    if not s:
        return None
    if _NUMBER.match(s):
        digits = s.lstrip("+-")
        # codes such as 007 are text, not 7
        if len(digits) > 1 and digits[0] == "0" and digits[1].isdigit():
            return None
        plain = s
    elif _GROUPED.match(s):
        plain = re.sub(r"[ \u00a0\u202f]", "", s).replace(",", ".")
    elif _EN_GROUPED.match(s) or _EN_GROUPS.match(s):
        plain = s.replace(",", "")
    elif _DOT_GROUPED.match(s) or _DOT_GROUPS.match(s):
        plain = s.replace(".", "").replace(",", ".")
    elif _DECIMAL_COMMA.match(s) and not re.match(r"^[+-]?\d{1,3},\d{3}$", s):
        plain = s.replace(",", ".")
    else:
        return None
    if re.match(r"^[+-]?\d+$", plain) and not percent:
        return _int(int(plain))
    value = float(plain)
    return value / 100.0 if percent else value


def _int(value):
    """SQLite integers are 64-bit; a larger one is kept as a float."""
    return value if -2 ** 63 <= value < 2 ** 63 else float(value)


def _date_of(year, month, day):
    try:
        return datetime.date(int(year), int(month), int(day)).isoformat()
    except (ValueError, TypeError):
        return None


def _month(word):
    folded = unicodedata.normalize("NFKD", word)
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).casefold()
    return _MONTHS.get(folded.rstrip("."))


def _numeric_order(first, second, separator, order):
    """'dmy' or 'mdy' for a day and month written as numbers (10/03/2027): a part
    over 12 is the day; a dotted one is always day first (10.03.2027); else
    `order` decides ('auto' reads day first, as the box's markets write)."""
    if separator == "." or int(first) > 12:
        return "dmy"
    if int(second) > 12:
        return "mdy"
    return "dmy" if order == "auto" else order


def _parse_date(text, order=None):
    """ISO text of a date written as text, or None. `order` None reads only the
    unambiguous year-first forms (2027-03-10, 2027.03.10.); 'auto', 'dmy' or 'mdy'
    also the day and month written as numbers (10/03/2027, 10.03.2027: 'auto' reads
    a part over 12 as the day, else the day first) and the written months of the
    box's languages ('2027. március 10.', '10 March 2027', 'March 10, 2027',
    '10. März 2027', '10. marts 2027')."""
    s = text.strip()
    match = _ISO_DATE.match(s) or _DOTTED_DATE.match(s) or _SLASHED_YMD.match(s)
    if match:
        return _date_of(match.group(1), match.group(2), match.group(3))
    if order is None:
        return None
    match = _NUMERIC_DMY.match(s)
    if match:
        first, separator, second, year = match.groups()
        found = _numeric_order(first, second, separator, order)
        if found is None:
            return None
        day, month = (first, second) if found == "dmy" else (second, first)
        return _date_of(year, month, day)
    match = _WRITTEN_YMD.match(s)
    if match and _month(match.group(2)):
        return _date_of(match.group(1), _month(match.group(2)), match.group(3))
    match = _WRITTEN_DMY.match(s)
    if match and _month(match.group(2)):
        return _date_of(match.group(3), _month(match.group(2)), match.group(1))
    match = _WRITTEN_MDY.match(s)
    if match and _month(match.group(1)):
        return _date_of(match.group(3), _month(match.group(1)), match.group(2))
    return None


def _column_order(texts):
    """How a column writes its numeric dates (10/03/2027): 'dmy' or 'mdy' when one of
    its dates settles it (a part over 12) and none says otherwise; dotted ones are
    day first. None when its slashed dates are all ambiguous or contradict."""
    days_first = months_first = ambiguous = False
    for text in texts:
        match = _NUMERIC_DMY.match(text.strip())
        if not match:
            continue
        first, separator, second, _ = match.groups()
        if separator == "." or int(first) > 12:
            days_first = True
        elif int(second) > 12:
            months_first = True
        else:
            ambiguous = True
    if days_first and months_first:
        return None
    if months_first:
        return "mdy"
    if days_first or not ambiguous:
        return "dmy"
    return None


_UNREAD = threading.local()
MAX_UNREAD = 20


_DATE_WORDS = re.compile(r"[^\W\d_]+\.?")


def _note_unread(text):
    """Remembers a date a date function of the running query could not read: text of
    a year and numbers or a month's name (a code such as INV-2027-0001 is none)."""
    found = getattr(_UNREAD, "found", None)
    if found is None or len(found) >= MAX_UNREAD or len(text) > 40 or \
            not re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", text):
        return
    rest = _DATE_WORDS.sub(lambda m: "" if _month(m.group(0)) else "#", text)
    if re.fullmatch(r"[\d\s./,-]+", rest) and re.search(r"\d[\s./-]+\d", rest):
        found.add(text)


def to_date(value):
    """The ISO date (YYYY-MM-DD) of a date written in any common form, else NULL."""
    day = _date_arg(value)
    return None if day is None else day.isoformat()


def _iso(value):
    if isinstance(value, datetime.datetime):
        if value.time() == datetime.time(0, 0):
            return value.date().isoformat()
        return value.replace(microsecond=0, tzinfo=None).isoformat(sep=" ")
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value.replace(microsecond=0, tzinfo=None).isoformat()


def _classify(value):
    """(kind, typed value) of one cell; kind is number, date, text or None."""
    if value is None:
        return None, None
    if isinstance(value, bool):
        return "number", int(value)
    if isinstance(value, int):
        return "number", _int(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None, None
        return "number", value
    if isinstance(value, decimal.Decimal):
        if not value.is_finite():
            return None, None
        return "number", _int(int(value)) if value == value.to_integral_value() else float(value)
    if isinstance(value, datetime.date):
        return "date", _iso(value)
    if isinstance(value, datetime.time):
        return "text", _iso(value)
    if isinstance(value, (bytes, bytearray)):
        raise TableError("binary cell values are not supported")
    text = str(value).strip()
    if not text:
        return None, None
    return "text", text


def _grouping(texts, header):
    """{separator: "thousands" | "decimal" | None} for the column's text figures written
    with one group of three after one separator ("30.000", "1,500"): thousands when the
    column's other figures group so (a space grouping, a decimal comma, "1.234.567"; for
    a comma "2.5", "1,234,567"), or when nothing contradicts and the header names a
    currency or a price (a sum of money writes no thousandths). Otherwise as before: a
    dot is a decimal, a comma no number (None: the column stays text)."""
    found = {}
    for sep in (".", ","):
        if not any((m := _ONE_GROUP.match(t)) and m.group(1) == sep for t in texts):
            continue
        rest = [t for t in texts if not _ONE_GROUP.match(t)]
        dot_decimal = any(re.match(r"^[+-]?\d*\.\d+$", t) for t in rest)
        comma_decimal = any(_DECIMAL_COMMA.match(t) for t in rest)
        hungarian = comma_decimal or any(_GROUPED.match(t) or _DOT_GROUPED.match(t) or
                                         _DOT_GROUPS.match(t) for t in rest)
        english = dot_decimal or any(_EN_GROUPED.match(t) or _EN_GROUPS.match(t)
                                     for t in rest)
        thousands, decimal = (hungarian, english) if sep == "." else (english, hungarian)
        if thousands and not decimal:
            found[sep] = "thousands"
        elif not thousands and not decimal and header and \
                _MONEY_HEADER.search(fold(header) or ""):
            found[sep] = "thousands"
        else:
            # as before: "30.000" a decimal, "1,234" no number (the column stays text)
            found[sep] = "decimal" if sep == "." else None
    return found


def _figure(text, grouping):
    """A text cell's number, the column's grouping applied (_grouping)."""
    found = _ONE_GROUP.match(text.strip())
    if not found:
        return _parse_number(text)
    sep = found.group(1)
    way = grouping.get(sep)
    if way == "thousands":
        return _int(int(text.strip().replace(sep, "")))
    if way == "decimal":
        return float(text.strip().replace(",", "."))
    return None


def _type_column(cells, header=None):
    """Types one column: (type, values). A column whose every non-empty cell
    reads as a number (or a date) gets those; otherwise numbers stay numbers
    and text stays the original text (type `mixed` or `text`). 54/5 (AL6): a
    figure with one group of three ("30.000") is read as the column writes its
    figures (_grouping): "Kontrollvizsgálat 30.000" was 30 beside "1 500"."""
    classified = [_classify(cell) for cell in cells]
    kinds = {kind for kind, _ in classified if kind}
    if not kinds:
        return "empty", [None] * len(cells)
    if kinds <= {"number", "text"}:
        texts = [value for kind, value in classified if kind == "text"]
        grouping = _grouping(texts, header)
        numbers = [value if kind != "text" else _figure(value, grouping)
                   for kind, value in classified]
        if all(number is not None or kind is None
               for number, (kind, _) in zip(numbers, classified)):
            return "number", numbers
    if kinds <= {"date", "text"}:
        order = _column_order([value for kind, value in classified if kind == "text"])
        dates = [value if kind != "text" else _parse_date(value, order)
                 for kind, value in classified]
        if all(date is not None or kind is None for date, (kind, _) in zip(dates, classified)):
            return "date", dates
    values = [value for _, value in classified]
    return ("text" if kinds == {"text"} else "mixed"), values


def _result_type(values):
    """The type of a result column, from the values SQLite returned."""
    kinds = set()
    for value in values:
        if value is None:
            continue
        if isinstance(value, (int, float)):
            kinds.add("number")
        elif _ISO_DATE.match(value):
            kinds.add("date")
        else:
            kinds.add("text")
    if not kinds:
        return "empty"
    return kinds.pop() if len(kinds) == 1 else ("text" if "number" not in kinds else "mixed")


# --- SQL functions -----------------------------------------------------------

def _number_arg(value):
    if value is None or isinstance(value, (bytes, bytearray)):
        return None
    if isinstance(value, (int, float)):
        return value
    return _parse_number(str(value))


def round_half_up(value, digits=0):
    """Excel's ROUND: half away from zero, on the decimal value that is shown
    (2.675 -> 2.68), at Excel's 15 significant digits (1000 * 1.005 -> 1005).
    Whole numbers come back as integers."""
    number = _number_arg(value)
    places = _number_arg(digits)
    if number is None or places is None:
        return None
    places = max(-15, min(10, int(places)))
    quantum = decimal.Decimal(1).scaleb(-places)
    shown = format(number, ".15g") if isinstance(number, float) else repr(number)
    rounded = decimal.Decimal(shown).quantize(quantum, rounding=decimal.ROUND_HALF_UP)
    return int(rounded) if places <= 0 else float(rounded)


def _date_arg(value):
    if value is None:
        return None
    text = str(value).strip()
    match = _ISO_DATETIME.match(text)
    if match:
        text = match.group(1)
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        parsed = _parse_date(text, "auto")
        if parsed is None:
            _note_unread(text)
        return datetime.date.fromisoformat(parsed) if parsed else None


def days_between(start, end):
    """Whole days from start to end (end - start); the time part is ignored."""
    a, b = _date_arg(start), _date_arg(end)
    if a is None or b is None:
        return None
    return (b - a).days


def add_days(value, days):
    day, n = _date_arg(value), _number_arg(days)
    if day is None or n is None:
        return None
    try:
        return (day + datetime.timedelta(days=int(n))).isoformat()
    except OverflowError:
        return None


def add_months(value, months):
    """Excel's EDATE: the same day n months later, clamped to the month's end
    (2026-01-31 + 1 month = 2026-02-28)."""
    day, n = _date_arg(value), _number_arg(months)
    if day is None or n is None:
        return None
    year, month = divmod(day.year * 12 + day.month - 1 + int(n), 12)
    month += 1
    if not 1 <= year <= 9999:
        return None
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1])).isoformat()


def iso_week(value):
    day = _date_arg(value)
    return None if day is None else day.isocalendar()[1]


def iso_year(value):
    day = _date_arg(value)
    return None if day is None else day.isocalendar()[0]


# SQLite's strftime('%W') counts weeks from the year's first Monday, so 2026-11-23
# (ISO week 48) is its week 47; %U starts on Sunday; %V, %G and %u are missing before
# SQLite 3.46. The model writes '%W' for "the week" (X1: "11.23-11.28 is week 47"),
# so a query's strftime() with a week code runs as iso_strftime(): the ISO week.
_WEEK_FORMAT = re.compile(r"\bstrftime(\s*\(\s*(['\"])[^'\"]*%[WUVGu])", re.IGNORECASE)
_DAY_CODES = re.compile(r"%[mdjFBb]")
_AUX = threading.local()


def _aux():
    con = getattr(_AUX, "con", None)
    if con is None:
        con = _AUX.con = sqlite3.connect(":memory:", check_same_thread=False)
    return con


def iso_weeks(sql):
    """The query with its week strftime() calls run as iso_strftime()."""
    return _WEEK_FORMAT.sub(r"iso_strftime\1", sql)


def iso_strftime(fmt, *args):
    """strftime() whose week codes (%W, %U, %V) are the ISO 8601 week, %G its year,
    %u the ISO weekday; %Y is the ISO year too when the format names no month or day
    ('%Y-W%W' of 2027-01-01 is 2026-W53). Other codes and the modifiers are SQLite's."""
    if fmt is None or not args:
        return None
    args = list(args)
    try:
        text = _aux().execute("SELECT date(%s)" % ", ".join("?" * len(args)), args).fetchone()[0]
    except sqlite3.Error:
        return None
    if text is None and len(args) == 1:
        day = _date_arg(args[0])
        if day is None:
            return None
        args = [day.isoformat()]
        text = args[0]
    day = _date_arg(text)
    if day is None:
        return None
    year, week, weekday = day.isocalendar()
    fmt = str(fmt)
    dated = bool(_DAY_CODES.search(fmt))
    out, i = [], 0
    while i < len(fmt):
        code = fmt[i + 1] if fmt[i] == "%" and i + 1 < len(fmt) else None
        if code is None:
            out.append(fmt[i])
            i += 1
            continue
        if code in "WUV":
            out.append("%02d" % week)
        elif code == "G" or (code == "Y" and not dated):
            out.append("%04d" % year)
        elif code == "u":
            out.append(str(weekday))
        else:
            out.append(fmt[i:i + 2])
        i += 2
    try:
        return _aux().execute("SELECT strftime(?%s)" % (", ?" * len(args)),
                              ["".join(out)] + args).fetchone()[0]
    except sqlite3.Error:
        return None


def fold(value):
    """Text as it is compared loosely: no case, no accents, single spaces; a
    number is compared as its text."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


def in_period(value, period):
    """1 when `value` is the period or starts with it and a separator ('2026-09-15' and
    '2026-09 HUF' are in '2026-09', '2026-10' is not in '2026-1'), else 0."""
    if value is None or period is None:
        return None
    value, period = fold(value), fold(period)
    if not period:
        return 0
    return 1 if value == period or (value.startswith(period) and
                                    not value[len(period)].isalnum()) else 0


def norm_value(value):
    """AJ8: a value in one form, for comparing two sources: time ranges as
    '08:00-12:00, 14:00-16:00' ('8–12', '08.00–12.00 óra'), a day without hours as
    'closed' ('-', 'zárva'), a date as ISO text, a number as its figure; other text as
    fold() gives it."""
    import value_compare  # noqa: PLC0415 -- it reads tablestore's helpers in turn
    if value is None:
        return None
    found = value_compare.normalized(value)
    if not found:
        return fold(value)
    kind, read = found
    if kind == "time":
        return "closed" if read == value_compare.CLOSED else ", ".join(
            "%02d:%02d-%02d:%02d" % (a // 60, a % 60, b // 60, b % 60) for a, b in read)
    if kind == "date":
        return ", ".join(day.isoformat() for day in read)
    # 53/1 (AK3): a number stays a number, so that norm_value(x) > 0.05 and abs() compare
    # figures (a text is greater than any number in SQLite)
    return int(read) if float(read).is_integer() and abs(read) < 2 ** 53 else float(read)


def same_value(a, b):
    """1 when two values are the same in one form (norm_value), else 0."""
    if a is None or b is None:
        return None
    return 1 if norm_value(a) == norm_value(b) else 0


def identifier_key(value):
    """An identifier without accents, case, spaces or punctuation."""
    return document_fields.identifier_key(value)


# 54/4 (AL5): a list of items written two ways ("név; e-mail cím" and "név, e-mail cím")
# compared as text was "different" for every processor; the items are compared instead.
def list_items(value):
    """The shared list reader; same form for SQL and document-record controls."""
    return document_fields.list_items(value)


def list_missing(a, b):
    """The items of list a that list b lacks, as a writes them, joined by "; "; NULL when
    b holds every one (or a is NULL)."""
    if a is None:
        return None
    have = {folded for folded, _ in list_items(b)}
    missing = [item for folded, item in list_items(a) if folded not in have]
    return "; ".join(dict.fromkeys(missing)) or None


def split_part(text, separator, n):
    """The n-th (1-based) part of text split at separator, trimmed; NULL when there is none."""
    if text is None or not separator or n is None:
        return None
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    parts = str(text).split(str(separator))
    return parts[n - 1].strip() if 1 <= n <= len(parts) else None


def same_list(a, b):
    """1 when two lists hold the same items (list_items: order, separators, case and
    accents aside), else 0; NULL when either is NULL."""
    if a is None or b is None:
        return None
    return 1 if {f for f, _ in list_items(a)} == {f for f, _ in list_items(b)} else 0


# 53/1 (AK3): the analyst reads "±0,05 mm" with CAST(REPLACE(x, ' mm', '') AS REAL),
# which SQLite reads as 0 (its decimal comma), and every point is out of tolerance. A
# query's CAST to a number runs as checked_cast(): the same value as SQLite's, but a text
# whose figure it reads otherwise is remembered, and the step is asked once to read it with
# norm_value() (office_agent UNREAD_NUMBERS_AGAIN).
_UNREAD_NUMBERS = threading.local()
_NUMERIC_TYPES = {"real", "integer", "int", "numeric", "float", "double", "decimal"}
_CAST_OPEN = re.compile(r"\bcast\s*\(", re.IGNORECASE)
_CAST_TYPE = re.compile(r"\s+as\s+([a-z]+)\s*$", re.IGNORECASE)


def _closing(sql, start):
    """The index of the parenthesis closing the one before `start`, skipping string
    literals and quoted names; None."""
    depth, i = 1, start
    while i < len(sql):
        ch = sql[i]
        if ch in "'\"`":
            end = sql.find(ch, i + 1)
            while end != -1 and sql[end + 1:end + 2] == ch:
                end = sql.find(ch, end + 2)
            if end == -1:
                return None
            i = end + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


_STRIP_OPEN = re.compile(r"^(?:replace|trim|ltrim|rtrim|upper|lower)\s*\(", re.IGNORECASE)


def _first_argument(args):
    """The first top-level argument of a function's argument list."""
    depth, i = 0, 0
    while i < len(args):
        ch = args[i]
        if ch in "'\"`":
            end = args.find(ch, i + 1)
            while end != -1 and args[end + 1:end + 2] == ch:
                end = args.find(ch, end + 2)
            if end == -1:
                return None
            i = end + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            return args[:i]
        i += 1
    return args


def _unwrapped(expression):
    text = expression.strip()
    while text.startswith("(") and _closing(text, 1) == len(text) - 1:
        text = text[1:-1].strip()
    return text


def _stripped_source(expression):
    """54/5 (AL6): the value a chain of replace()/trim() strips before a CAST
    (CAST(replace(replace("Fee", ',', ''), '.', '') AS REAL) read "HUF 8,000.00" as
    800000, a figure the CAST alone cannot tell wrong); None without such a chain."""
    source, stripped = _unwrapped(expression), False
    while True:
        opening = _STRIP_OPEN.match(source)
        if not opening:
            break
        end = _closing(source, opening.end())
        if end is None or source[end + 1:].strip():
            break
        first = _first_argument(source[opening.end():end])
        if first is None or not first.strip():
            break
        source, stripped = _unwrapped(first), True
    return source if stripped else None


def checked_casts(sql):
    """The query with its CAST(x AS <number type>) run as checked_cast(x, '<type>'), and
    as checked_cast(x, '<type>', source) when x strips a value with replace()."""
    out, i = [], 0
    while True:
        match = _CAST_OPEN.search(sql, i)
        if not match:
            out.append(sql[i:])
            return "".join(out)
        # a CAST inside a string literal is text: count the quotes before it
        if sql[:match.start()].count("'") % 2:
            out.append(sql[i:match.end()])
            i = match.end()
            continue
        end = _closing(sql, match.end())
        if end is None:
            out.append(sql[i:])
            return "".join(out)
        inner = sql[match.end():end]
        kind = _CAST_TYPE.search(inner)
        if not kind or kind.group(1).lower() not in _NUMERIC_TYPES:
            out.append(sql[i:match.end()])
            i = match.end()
            continue
        expression = checked_casts(inner[:kind.start()])
        source = _stripped_source(expression)
        out.append(sql[i:match.start()])
        if source:
            out.append("checked_cast((%s), '%s', (%s))" % (expression, kind.group(1).lower(),
                                                          source))
        else:
            out.append("checked_cast((%s), '%s')" % (expression, kind.group(1).lower()))
        i = end + 1


def checked_cast(value, kind, source=None):
    """SQLite's CAST(value AS kind); a text whose figure norm_value reads otherwise is
    remembered for the running query (unread_numbers). `source` is the text a replace()
    chain stripped into `value`: it is read the same way."""
    kind = str(kind or "").lower()
    if kind not in _NUMERIC_TYPES:
        return None
    result = _aux().execute("SELECT CAST(? AS %s)" % kind, (value,)).fetchone()[0]
    found = getattr(_UNREAD_NUMBERS, "found", None)
    if found is None or len(found) >= MAX_UNREAD:
        return result
    import value_compare  # noqa: PLC0415 -- it reads tablestore's helpers in turn
    for text in (value, source):
        if not isinstance(text, str):
            continue
        read = value_compare.normalized(text)
        if not read or read[0] != "number":
            continue
        figure = float(int(read[1])) if kind in ("integer", "int") else read[1]
        if result is None or abs(float(result) - figure) > 1e-9 * max(1.0, abs(figure)):
            found.setdefault(text.strip(), (result, figure))
            break
    return result


FUNCTIONS = {
    "round_half_up": [(1, round_half_up), (2, round_half_up)],
    "days_between": [(2, days_between)],
    "add_days": [(2, add_days)],
    "to_date": [(1, to_date)],
    "add_months": [(2, add_months)],
    "iso_week": [(1, iso_week)],
    "iso_year": [(1, iso_year)],
    "iso_strftime": [(-1, iso_strftime)],
    "fold": [(1, fold)],
    "company_key": [(1, company_names.key)],
    "identifier_key": [(1, identifier_key)],
    "in_period": [(2, in_period)],
    "norm_value": [(1, norm_value)],
    "same_value": [(2, same_value)],
    "same_list": [(2, same_list)],
    "list_missing": [(2, list_missing)],
    "split_part": [(3, split_part)],
    "checked_cast": [(2, checked_cast), (3, checked_cast)],
}

FUNCTION_HELP = (
    "round_half_up(x[, digits]) rounds like Excel ROUND; days_between(start, end) = end - start "
    "in days; add_days(date, n); add_months(date, n) like Excel EDATE; iso_week(date), "
    "iso_year(date) (a week is always the ISO week, strftime's %W too); fold(text) drops case, accents and extra spaces, for comparing names; "
    "company_key(name) is a company's name without its legal form, accents, case, spaces and "
    "punctuation ('Példa Kft.' and 'Pelda Korlátolt Felelősségű Társaság' give 'pelda'), for "
    "matching and grouping companies whose tables spell them differently; "
    "identifier_key(value) removes case, accents, spaces and punctuation from an identifier, "
    "so a registration number or tax number with spaces or hyphens matches the same code; "
    "in_period(value, period) is 1 when a date or label falls in a period such as '2026-09'; "
    "same_value(a, b) is 1 when two values are the same once written in one form (time "
    "ranges '8–12' = '8:00-12:00' = '08.00–12.00 óra', '-' = 'closed', dates, numbers), "
    "norm_value(x) gives that form: compare values of two sources with them, never as text. "
    "same_list(a, b) is 1 when two lists ('név; e-mail cím' and 'Név, e-mail cím és "
    "telefonszám') hold the same items, whatever their separators, order and case; "
    "list_missing(a, b) gives the items of list a that list b lacks ('telefonszám'), NULL "
    "when none: compare lists with them, never as text. "
    "A figure written as text with a decimal comma, a sign, a currency or a unit ('±0,05 mm', "
    "'+0,04 mm', '18.000 Ft', 'USD 19') is read as a number with norm_value(x); never CAST it "
    "or strip it with replace(). "
    "Dates are ISO text (YYYY-MM-DD). to_date(text) reads a date written as text in any "
    "common form (2027-03-10, 2027.03.10., 10/03/2027, 10.03.2027, '2027. március 10.', "
    "'10 March 2027') as YYYY-MM-DD, NULL when it is none; days_between, add_days and "
    "add_months read the same forms. Read a date column that is text with to_date(); never "
    "rebuild a date with substr(), replace() or CASE.")


# --- the store ---------------------------------------------------------------

def _leading_keyword(sql):
    """The first keyword after comments and opening parentheses."""
    s = sql
    while True:
        s = s.lstrip()
        if s.startswith("--"):
            s = s.split("\n", 1)[1] if "\n" in s else ""
        elif s.startswith("/*"):
            end = s.find("*/")
            s = s[end + 2:] if end >= 0 else ""
        elif s.startswith("("):
            s = s[1:]
        else:
            break
    match = re.match(r"[A-Za-z]+", s)
    return match.group(0).lower() if match else ""


class TableStore:
    """One task's tables. Thread-safe; close it when the task ends."""

    def __init__(self, sql_timeout=DEFAULT_SQL_TIMEOUT, max_result_rows=DEFAULT_MAX_RESULT_ROWS,
                 max_total_rows=DEFAULT_MAX_TOTAL_ROWS, max_columns=DEFAULT_MAX_COLUMNS):
        self.sql_timeout = max(0.05, float(sql_timeout))
        self.max_result_rows = max(1, int(max_result_rows))
        self.max_total_rows = max(1, int(max_total_rows))
        self.max_columns = max(1, int(max_columns))
        self._lock = threading.RLock()
        self._con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        for name, variants in FUNCTIONS.items():
            for arity, func in variants:
                self._con.create_function(name, arity, func, deterministic=True)
        self._limit(getattr(sqlite3, "SQLITE_LIMIT_ATTACHED", None), 0)
        self._limit(getattr(sqlite3, "SQLITE_LIMIT_LENGTH", None), MAX_VALUE_LENGTH)
        self._limit(getattr(sqlite3, "SQLITE_LIMIT_SQL_LENGTH", None), MAX_SQL_LENGTH * 2)
        self._tables = {}
        self._order = []
        self._trace = []
        self._total_rows = 0
        self._deadline = None
        self._reads = None

    def _limit(self, category, value):
        if category is not None and hasattr(self._con, "setlimit"):
            self._con.setlimit(category, value)

    # -- loading --

    def load(self, name, header, rows, source=None, row_numbers=None, header_row=1,
             summaries=False, levels=None, as_text=()):
        """Loads one source table and returns its catalog entry.

        `header` gives the column names (as in the file), `rows` the cells.
        `row_numbers` gives each row's number in the source; by default the
        rows follow `header_row` directly. Rows with no value are skipped
        (their numbers are not reused). `source` is free metadata for the
        catalog (file, sheet, notes). The columns named in `as_text` keep their
        cells as text, never read as numbers or dates (a clause number "6.10").

        `summaries` (R-K2): the subtotal, total and group heading rows of the
        file (summary_rows.detect; `levels` gives each row's indent) are not
        data: they go to a table of their own, `<name>_totals`, with the
        column `_row_kind` (subtotal, total or group) and the same columns, so
        a SUM over the table counts every record once. The entry's `summary`
        says what was moved, which labels were filled down, and the figures of
        the file's total rows."""
        header = list(header or [])
        if not header:
            raise TableError("a table needs at least one column")
        if len(header) > self.max_columns:
            raise TableError("too many columns: %d (limit %d)" % (len(header), self.max_columns))
        rows = [list(row or []) for row in rows or []]
        if row_numbers is None:
            row_numbers = range(int(header_row) + 1, int(header_row) + 1 + len(rows))
        numbers = list(row_numbers)
        if len(numbers) != len(rows):
            raise TableError("row_numbers and rows differ in length")
        levels = list(levels) if levels is not None and len(levels) == len(rows) else None
        width = len(header)
        kept, kept_levels = [], []
        for index, (number, row) in enumerate(zip(numbers, rows)):
            if len(row) > width and any(_classify(cell)[0] for cell in row[width:]):
                raise TableError("row %s has more cells than the header" % number)
            row = (row + [None] * width)[:width]
            if any(_classify(cell)[0] for cell in row):
                kept.append((int(number), row))
                kept_levels.append(levels[index] if levels else None)
        moved, suspects = [], []
        detection = None
        if summaries and kept:
            detection = summary_rows.detect(header, [row for _, row in kept],
                                            kept_levels if levels else None)
            if detection.found:
                suspects = [kept[i][0] for i in detection.suspects]
                pairs = list(zip([number for number, _ in kept], detection.rows,
                                 detection.kinds, detection.verified))
                kept = [(number, row) for number, row, kind, _ in pairs
                        if kind == summary_rows.DATA]
                moved = [(number, row, kind, ok) for number, row, kind, ok in pairs
                         if kind != summary_rows.DATA]
            else:
                detection = None
        with self._lock:
            if self._total_rows + len(kept) + len(moved) > self.max_total_rows:
                raise TableError("too many rows: %d more would pass the limit of %d"
                                 % (len(kept) + len(moved), self.max_total_rows))
            table = _unique(_table_name(name, "table"), self._tables)
            taken = {ROW_COLUMN}
            columns = []
            for index, original in enumerate(header):
                column = _unique(clean_name(original, "col_%d" % (index + 1)), taken)
                taken.add(column)
                kind, values = _type_column([row[index] for _, row in kept], original)
                if original in as_text and kind != "empty":
                    kind = "text"
                    values = [_classify(row[index])[1] if row[index] is None or
                              isinstance(row[index], str) else str(row[index])
                              for _, row in kept]
                columns.append({"name": column, "original": "" if original is None
                                else str(original), "type": kind, "values": values})
            data = [[number] + [column["values"][i] for column in columns]
                    for i, (number, _) in enumerate(kept)]
            entry = {"name": table, "kind": "source", "source": dict(source or {}),
                     "columns": [{key: column[key] for key in ("name", "original", "type")}
                                 for column in columns],
                     "rows": len(data)}
            summary_entry = None
            if detection is not None:
                summary_entry = self._summary_entry(table, entry, columns, moved, detection,
                                                     suspects, kept)
                entry["summary"] = summary_entry.pop("summary")
            self._create(table, [ROW_COLUMN] + [column["name"] for column in columns], data)
            self._register(entry)
            self._total_rows += len(data)
            if summary_entry is not None:
                values = summary_entry.pop("data")
                self._create(summary_entry["name"],
                             [ROW_COLUMN, KIND_COLUMN] + [column["name"] for column in columns],
                             values)
                self._register(summary_entry)
                self._total_rows += len(values)
            return self._public(entry)

    def _summary_entry(self, table, entry, columns, moved, detection, suspects=(), kept=()):
        """The catalog entry of a table's summary rows (with its rows under "data"
        and the main table's `summary` under "summary")."""
        # Q6: the suffix must survive the length cut, and the main table is not
        # registered yet, so a long name would otherwise come back unchanged.
        base = table[:MAX_NAME_LENGTH - len(SUMMARY_SUFFIX)].rstrip("_") + SUMMARY_SUFFIX
        name = _unique(_table_name(base, "totals"), set(self._tables) | {table})
        typed = [_type_column([row[index] for _, row, _, _ in moved],
                              columns[index].get("original"))
                 for index in range(len(columns))]
        data = [[number, kind] + [typed[index][1][i] for index in range(len(columns))]
                for i, (number, _, kind, _) in enumerate(moved)]
        totals = []
        for number, row, kind, ok in moved:
            if kind != summary_rows.TOTAL or len(totals) >= MAX_FILE_TOTALS:
                continue
            values = {}
            for index in detection.figures:
                value = summary_rows._number(row[index])
                if value is not None and columns[index]["type"] == "number":
                    values[columns[index]["name"]] = value
            label = next((str(cell).strip() for cell in row
                          if isinstance(cell, str) and cell.strip()), "")
            if values:
                total = {"row": number, "label": label, "values": values,
                         "verified": bool(ok)}
                # 45/2 (AG2): the columns where the data rows do not add up to the total
                # row (the file's total holds rows the export left out, or a row was
                # taken for a summary row): the total row is the sheet's figure
                gaps = {}
                for index in detection.figures:
                    column = columns[index]["name"]
                    if column not in values:
                        continue
                    rows_sum = sum(value for value in (
                        summary_rows._number(row[index]) for _, row in kept)
                        if value is not None)
                    if abs(rows_sum - values[column]) > max(0.011,
                                                            abs(values[column]) * 1e-9):
                        gaps[column] = rows_sum
                if gaps:
                    total["rows_sum"] = gaps
                # 44/3: the ratio columns' figures of the total row, shown, never summed
                ratios = {columns[index]["name"]: summary_rows._number(row[index])
                          for index in detection.ratios
                          if summary_rows._number(row[index]) is not None}
                if ratios:
                    total["ratios"] = ratios
                totals.append(total)
        summary = {
            "table": name,
            "subtotal": sum(1 for _, _, kind, _ in moved if kind == summary_rows.SUBTOTAL),
            "total": sum(1 for _, _, kind, _ in moved if kind == summary_rows.TOTAL),
            "group": sum(1 for _, _, kind, _ in moved if kind == summary_rows.GROUP),
            "unverified": [number for number, _, kind, ok in moved
                           if kind != summary_rows.GROUP and not ok][:MAX_LISTED_SUMMARY],
            "rows": [number for number, _, _, _ in moved[:MAX_LISTED_SUMMARY]],
            "filled": [columns[index]["name"] for index in sorted(detection.filled)],
            "blanks": detection.blanks,
            "totals": totals,
        }
        if suspects:
            # 42/5: rows with a summary word whose figures do not add up stay data
            summary["suspect"] = suspects[:MAX_LISTED_SUMMARY]
            summary["suspect_count"] = len(suspects)
        source = {key: value for key, value in entry["source"].items()
                  if key in ("file", "sheet", "path", "format")}
        source["summary_of"] = table
        return {"name": name, "kind": "source", "source": source,
                "columns": [{"name": KIND_COLUMN, "original": KIND_COLUMN, "type": "text"}] +
                [{"name": column["name"], "original": column["original"], "type": kind}
                 for column, (kind, _) in zip(columns, typed)],
                "rows": len(data), "summary_of": table, "data": data, "summary": summary}

    def _create(self, table, columns, data):
        self._con.set_authorizer(None)
        try:
            self._con.execute("CREATE TABLE %s (%s)" % (table, ", ".join(columns)))
        except sqlite3.DatabaseError as error:
            raise TableError("the table %s could not be created: %s" % (table, error)) from None
        if data:
            try:
                self._con.executemany("INSERT INTO %s VALUES (%s)"
                                      % (table, ", ".join("?" * len(columns))), data)
            except sqlite3.DatabaseError as error:
                self._con.execute("DROP TABLE IF EXISTS %s" % table)
                raise TableError("the table %s could not be filled: %s" % (table, error)) \
                    from None

    def _register(self, entry):
        self._tables[entry["name"]] = entry
        self._order.append(entry["name"])

    # -- querying --

    def _authorize(self, action, arg1, arg2, _db, _trigger):
        if action not in _ALLOWED_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _DENIED_FUNCTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and arg1 and self._reads is not None:
            self._reads.add((arg1, arg2))
        return sqlite3.SQLITE_OK

    def _progress(self):
        return 1 if self._deadline is not None and time.monotonic() > self._deadline else 0

    def query(self, sql, name=None):
        """Runs one SELECT and stores its result as a table.

        Returns {name, columns, rows, row_count, seconds, sources}. `name` is a
        hint; the engine cleans it and keeps it unique (default r1, r2, ...).
        Raises TableError with a message for the model."""
        sql = str(sql or "").strip()
        with self._lock:
            entry = {"seq": len(self._trace) + 1, "sql": sql, "name": None, "seconds": 0.0,
                     "rows": None, "sources": [], "error": None}
            self._trace.append(entry)
            started = time.monotonic()
            try:
                result = self._run(sql, name, entry)
            except TableError as error:
                entry["error"] = str(error)
                raise
            finally:
                entry["seconds"] = round(time.monotonic() - started, 4)
            result["seconds"] = entry["seconds"]
            return result

    def _run(self, sql, name, entry):
        if not sql:
            raise TableError("empty query")
        if len(sql) > MAX_SQL_LENGTH:
            raise TableError("query too long: %d characters (limit %d)" % (len(sql), MAX_SQL_LENGTH))
        if _leading_keyword(sql) not in ("select", "with", "values"):
            raise TableError("only one SELECT (or WITH ... SELECT) statement is allowed")
        sql = checked_casts(iso_weeks(sql))
        self._reads = set()
        self._deadline = time.monotonic() + self.sql_timeout
        self._con.set_authorizer(self._authorize)
        self._con.set_progress_handler(self._progress, 1000)
        _UNREAD.found = set()
        _UNREAD_NUMBERS.found = {}
        try:
            cursor = self._con.execute(sql)
            columns = [column[0] for column in cursor.description or ()]
            rows = cursor.fetchmany(self.max_result_rows + 1)
            cursor.close()
        except (sqlite3.Warning, sqlite3.ProgrammingError) as error:
            if "one statement" in str(error):
                raise TableError("only one statement per query is allowed") from None
            raise TableError(str(error)) from None
        except sqlite3.DatabaseError as error:
            if self._deadline is not None and time.monotonic() > self._deadline:
                raise TableError("query stopped: it ran longer than %.1f s" % self.sql_timeout) \
                    from None
            if "not authorized" in str(error) or "prohibited" in str(error):
                raise TableError("not allowed: the query may only read the tables (%s)" % error) \
                    from None
            raise TableError(str(error)) from None
        finally:
            self._con.set_progress_handler(None, 0)
            self._con.set_authorizer(None)
            self._deadline = None
            reads, self._reads = self._reads, None
            unread, _UNREAD.found = _UNREAD.found, None
            numbers, _UNREAD_NUMBERS.found = _UNREAD_NUMBERS.found, None
        read_tables = {table for table, _ in reads}
        sources = [table for table in self._order if table in read_tables]
        entry["sources"] = sources
        if not columns:
            raise TableError("the statement returned no columns")
        if len(rows) > self.max_result_rows:
            raise TableError("the result has more than %d rows; aggregate or filter it"
                             % self.max_result_rows)
        if len(columns) > self.max_columns:
            raise TableError("too many result columns: %d (limit %d)"
                             % (len(columns), self.max_columns))
        if self._total_rows + len(rows) > self.max_total_rows:
            raise TableError("the task's tables would pass the limit of %d rows"
                             % self.max_total_rows)
        for row in rows:
            if any(isinstance(value, (bytes, bytearray)) for value in row):
                raise TableError("binary values are not supported in a result")
        results = sum(1 for entry in self._tables.values() if entry["kind"] == "result")
        table = _unique(_table_name(name, "r") if name else "r%d" % (results + 1), self._tables)
        taken = set()
        names = []
        for index, column in enumerate(columns):
            cleaned = _unique(clean_name(column, "col_%d" % (index + 1)), taken)
            taken.add(cleaned)
            names.append(cleaned)
        rows = [list(row) for row in rows]
        rows = [row for row in rows if not _repeats_header(row, columns)]
        self._create(table, names, rows)
        self._register({"name": table, "kind": "result", "sql": sql, "sources": sources,
                        "reads": frozenset(reads),
                        "columns": [{"name": column, "original": original,
                                     "type": _result_type([row[i] for row in rows])}
                                    for i, (column, original) in enumerate(zip(names, columns))],
                        "rows": len(rows)})
        self._total_rows += len(rows)
        entry["name"] = table
        entry["rows"] = len(rows)
        for row in rows:
            for value in row:
                if len(unread) < MAX_UNREAD and isinstance(value, str) and \
                        _BROKEN_ISO.match(value.strip()) and _parse_date(value) is None:
                    unread.add(value.strip())
        found = {"name": table, "columns": names, "rows": rows, "row_count": len(rows),
                 "sources": sources}
        if unread:
            # AJ7: a date the query could not read (10/03/2027 rebuilt as 2027-10-03-
            # by hand, or passed as it is written to a function that found no date):
            # its rows drop out of a date filter without a word
            found["unread_dates"] = entry["unread_dates"] = sorted(unread)
        if numbers:
            found["unread_numbers"] = entry["unread_numbers"] = sorted(numbers)
            # what the CAST gave beside the figure the value writes, for the question back
            found["unread_number_reads"] = {text: list(read) for text, read in numbers.items()}
        return found

    def drop(self, name):
        """Removes a result table no other result was derived from, so a step
        can be redone under its name. Source tables stay; the trace keeps the
        query that made it."""
        with self._lock:
            entry = self._tables.get(name)
            if entry is None:
                raise TableError("no such table: %s" % name)
            if entry["kind"] != "result":
                raise TableError("only a result table can be dropped: %s" % name)
            users = [other for other in self._order
                     if name in (self._tables[other].get("sources") or ())]
            if users:
                raise TableError("table %s is used by %s" % (name, ", ".join(users)))
            self._con.set_authorizer(None)
            self._con.execute("DROP TABLE %s" % name)
            del self._tables[name]
            self._order.remove(name)
            self._total_rows -= entry["rows"]

    def append_result_column(self, name, label):
        """Append an empty, engine-owned column to a result table and return its key."""
        with self._lock:
            entry = self._tables.get(name)
            if entry is None or entry["kind"] != "result":
                raise TableError("only a result table can be extended: %s" % name)
            if len(entry["columns"]) >= self.max_columns:
                raise TableError("too many result columns (limit %d)" % self.max_columns)
            taken = {column["name"] for column in entry["columns"]} | {"rowid", "_rowid_", "oid"}
            key = _unique(clean_name(label), taken)
            self._con.set_authorizer(None)
            self._con.execute("ALTER TABLE %s ADD COLUMN %s" % (name, key))
            entry["columns"].append({"name": key, "original": label, "type": "text",
                                     "engine": True})
            return key

    def set_cells(self, name, column, values):
        """Overwrites cells of one column of a result table: {row index: value}, the
        index in the table's stored order (table()). The engine's own correction of a
        result (the compliance guard, X26); the model's queries stay read-only."""
        with self._lock:
            entry = self._tables.get(name)
            if entry is None:
                raise TableError("no such table: %s" % name)
            if entry["kind"] != "result":
                raise TableError("only a result table can be corrected: %s" % name)
            if column not in [item["name"] for item in entry["columns"]]:
                raise TableError("no such column in %s: %s" % (name, column))
            rowids = [row[0] for row in
                      self._con.execute("SELECT rowid FROM %s ORDER BY rowid" % name)]
            updates = []
            for index, value in values.items():
                if not 0 <= index < len(rowids):
                    raise TableError("no row %s in %s" % (index, name))
                if isinstance(value, (bytes, bytearray)):
                    raise TableError("binary values are not supported in a result")
                updates.append((value, rowids[index]))
            self._con.set_authorizer(None)
            self._con.executemany("UPDATE %s SET %s = ? WHERE rowid = ?" % (name, column), updates)

    def append_rows(self, name, rows):
        """Appends rows to a result table ([value per column], the table's column order):
        the engine's own completion of a result (38/2: a list of exceptions takes the rows
        its matrix holds and it left out). Raises TableError."""
        with self._lock:
            entry = self._tables.get(name)
            if entry is None:
                raise TableError("no such table: %s" % name)
            if entry["kind"] != "result":
                raise TableError("only a result table can be completed: %s" % name)
            columns = [item["name"] for item in entry["columns"]]
            rows = [list(row) for row in rows]
            if not rows:
                return
            for row in rows:
                if len(row) != len(columns):
                    raise TableError("a row of %s needs %d values" % (name, len(columns)))
                if any(isinstance(value, (bytes, bytearray)) for value in row):
                    raise TableError("binary values are not supported in a result")
            if entry["rows"] + len(rows) > self.max_result_rows:
                raise TableError("result too large: more than %d rows" % self.max_result_rows)
            if self._total_rows + len(rows) > self.max_total_rows:
                raise TableError("tables too large: more than %d rows in total"
                                 % self.max_total_rows)
            self._con.set_authorizer(None)
            self._con.executemany("INSERT INTO %s (%s) VALUES (%s)" % (
                name, ", ".join(columns), ", ".join("?" for _ in columns)), rows)
            entry["rows"] += len(rows)
            self._total_rows += len(rows)

    def delete_rows(self, name, indexes):
        """Deletes rows of a result table by their index in the stored order (table()): the
        engine's own correction of a result (42/3: a list of exceptions loses an item the
        engine computes kept). Raises TableError."""
        with self._lock:
            entry = self._tables.get(name)
            if entry is None:
                raise TableError("no such table: %s" % name)
            if entry["kind"] != "result":
                raise TableError("only a result table can be corrected: %s" % name)
            rowids = [row[0] for row in
                      self._con.execute("SELECT rowid FROM %s ORDER BY rowid" % name)]
            gone = sorted(set(indexes))
            if any(not 0 <= index < len(rowids) for index in gone):
                raise TableError("no such row in %s" % name)
            if not gone:
                return
            self._con.set_authorizer(None)
            self._con.executemany("DELETE FROM %s WHERE rowid = ?" % name,
                                  [(rowids[index],) for index in gone])
            entry["rows"] -= len(gone)
            self._total_rows -= len(gone)

    def probe(self, sql, name, column, index, value):
        """The number of rows (at most max_result_rows + 1) a read-only query returns when
        it sees the result table `name` with `value` in the cell of `column` of the row
        `index` (stored order), the rest as stored. Nothing is stored or traced: the
        engine's own question whether a query reads that row at all (X33).
        Raises TableError."""
        sql = str(sql or "").strip()
        with self._lock:
            entry = self._tables.get(name)
            if entry is None or entry["kind"] != "result":
                raise TableError("no such result table: %s" % name)
            columns = [item["name"] for item in entry["columns"]]
            if column not in columns:
                raise TableError("no such column in %s: %s" % (name, column))
            rowids = [row[0] for row in
                      self._con.execute("SELECT rowid FROM %s ORDER BY rowid" % name)]
            if not 0 <= index < len(rowids):
                raise TableError("no row %s in %s" % (index, name))
            leading = _leading_keyword(sql)
            if leading not in ("select", "with", "values") or len(sql) > MAX_SQL_LENGTH:
                raise TableError("only one SELECT statement can be probed")
            shadow = "%s AS (SELECT %s FROM main.%s ORDER BY rowid)" % (name, ", ".join(
                "CASE WHEN rowid = %d THEN ? ELSE %s END AS %s" % (rowids[index], item, item)
                if item == column else item for item in columns), name)
            if leading == "with":
                head = re.match(r"\s*with\s+(recursive\s+)?", sql, re.IGNORECASE)
                sql = "WITH %s%s, %s" % (head.group(1) or "", shadow, sql[head.end():])
            else:
                sql = "WITH %s %s" % (shadow, sql)
            self._deadline = time.monotonic() + self.sql_timeout
            self._con.set_authorizer(self._authorize)
            self._con.set_progress_handler(self._progress, 1000)
            try:
                cursor = self._con.execute(iso_weeks(sql), (value,))
                count = len(cursor.fetchmany(self.max_result_rows + 1))
                cursor.close()
            except (sqlite3.Warning, sqlite3.DatabaseError) as error:
                raise TableError(str(error)) from None
            finally:
                self._con.set_progress_handler(None, 0)
                self._con.set_authorizer(None)
                self._deadline = None
            return count

    # -- reading --

    @staticmethod
    def _public(entry):
        public = {key: value for key, value in entry.items() if key != "reads"}
        public["columns"] = [dict(column) for column in entry["columns"]]
        if "source" in entry:
            public["source"] = dict(entry["source"])
        if "sources" in entry:
            public["sources"] = list(entry["sources"])
        if "summary" in entry:
            public["summary"] = copy.deepcopy(entry["summary"])
        return public

    def catalog(self):
        """Every table in load order: name, kind (source or result), columns
        (name, original, type), rows, and the source metadata or the SQL."""
        with self._lock:
            return [self._public(self._tables[name]) for name in self._order]

    def read_columns(self, name):
        """The (table, column) pairs read directly by a result query."""
        with self._lock:
            return self._tables.get(name, {}).get("reads", frozenset())

    def origins(self, name):
        """The source tables a table was derived from, through earlier results."""
        with self._lock:
            seen, found, stack = set(), [], [name]
            while stack:
                current = stack.pop()
                entry = self._tables.get(current)
                if entry is None or current in seen:
                    continue
                seen.add(current)
                if entry["kind"] == "source":
                    found.append(current)
                else:
                    stack.extend(entry["sources"])
            return [table for table in self._order if table in found]

    def column_labels(self, name):
        """[{name, label, sourced}] of a table's columns: a source column's header
        as the file writes it; a result column that keeps the name of a column of
        a table it read (a source, or an earlier result, followed back) gets that
        column's label, sourced True; any other result column its alias as the
        query wrote it."""
        with self._lock:
            if name not in self._tables:
                raise TableError("no such table: %s" % name)
            return [dict(column) for column in self._labels(name, set())]

    def _labels(self, name, seen):
        entry = self._tables.get(name)
        if entry is None or name in seen:
            return []
        seen = seen | {name}
        if entry["kind"] == "source":
            return [{"name": column["name"], "label": column["original"].strip() or
                     column["name"], "sourced": bool(column["original"].strip())}
                    for column in entry["columns"]]
        found = []
        upstream = [self._labels(source, seen) for source in entry["sources"]]
        for column in entry["columns"]:
            match = next((label for labels in upstream for label in labels
                          if not column.get("engine") and label["name"] == column["name"] and label["sourced"]), None)
            found.append(dict(match, name=column["name"]) if match else
                         {"name": column["name"], "label": column["original"] or column["name"],
                          "sourced": False})
        return found

    def table(self, name):
        """{name, columns, rows} of a stored table, in its stored order."""
        with self._lock:
            entry = self._tables.get(name)
            if entry is None:
                raise TableError("no such table: %s" % name)
            columns = ([ROW_COLUMN] if entry["kind"] == "source" else []) + \
                [column["name"] for column in entry["columns"]]
            rows = [list(row) for row in
                    self._con.execute("SELECT %s FROM %s ORDER BY rowid" % (", ".join(columns), name))]
            return {"name": name, "columns": columns, "rows": rows}

    def schema_text(self, names=None, sample_rows=3):
        """A compact description of the tables for the model: columns with
        their type and original name, the row count and a few sample rows."""
        with self._lock:
            lines = []
            for name in names or self._order:
                entry = self._tables.get(name)
                if entry is None:
                    continue
                columns = ([ROW_COLUMN + " number (source row)"] if entry["kind"] == "source"
                           else []) + [
                    "%s %s%s" % (column["name"], column["type"], _original_note(column))
                    for column in entry["columns"]]
                origin = entry.get("source") or {}
                label = ", ".join(str(origin[key]) for key in ("file", "sheet") if origin.get(key))
                lines.append("TABLE %s (%d rows%s): %s" % (
                    name, entry["rows"], "; " + label if label else
                    ("; result" if entry["kind"] == "result" else ""), ", ".join(columns)))
                if sample_rows:
                    for row in self.table(name)["rows"][:sample_rows]:
                        lines.append("  " + repr(tuple(row)))
                    if entry["rows"] > sample_rows:
                        # X21: the sample is not the table; a planner seeing 3 of 12 rows
                        # asked whether the rest could be had
                        lines.append("  (the first %d of its %d rows shown; the table holds "
                                     "all %d)" % (sample_rows, entry["rows"], entry["rows"]))
                    if entry["kind"] == "source" and entry["rows"] > sample_rows:
                        lines += self._value_lines(name, entry)
            return "\n".join(lines)

    def _value_lines(self, name, entry):
        """B1: the values of a source table's text column with few of them (a status, a
        type, a site), so that a query filters on the values the data holds and not on
        the ones the sample rows happen to show."""
        out = []
        for column in entry["columns"]:
            if column["type"] != "text":
                continue
            found = [row[0] for row in self._con.execute(
                "SELECT %s FROM %s WHERE %s IS NOT NULL AND %s <> '' GROUP BY %s "
                "ORDER BY count(*) DESC, %s LIMIT %d" % (
                    (column["name"], name) + (column["name"],) * 4 + (MAX_LISTED_VALUES + 1,)))]
            if not 1 < len(found) <= MAX_LISTED_VALUES or len(found) >= entry["rows"] or \
                    any(len(str(value)) > LISTED_VALUE_CHARS for value in found):
                continue
            out.append("  values of %s: %s" % (column["name"], ", ".join(
                repr(value) for value in found)))
        return out

    def trace(self):
        """Every query in order: seq, sql, name, seconds, rows, sources, error."""
        with self._lock:
            return [dict(entry, sources=list(entry["sources"])) for entry in self._trace]

    def clone(self):
        """A store of its own holding these tables as they are now (SQLite's
        backup: no row is typed or inserted again), without the query trace; what
        is queried or added in one never shows in the other."""
        with self._lock:
            other = TableStore(self.sql_timeout, self.max_result_rows, self.max_total_rows,
                               self.max_columns)
            self._con.set_authorizer(None)
            self._con.backup(other._con)
            other._tables = copy.deepcopy(self._tables)
            other._order = list(self._order)
            other._total_rows = self._total_rows
            return other

    def close(self):
        with self._lock:
            self._con.close()
