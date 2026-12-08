"""Counts and totals over every row of a register table (test 8, X4).

"Hány kárbejelentés van 2026 Q4-ben, és mennyi a kárösszegek összege?" on the
Matrix AI read the best few passages of a search and counted those: no claim
of the quarter among five passages, so "none in 2026 Q4", while the register
held 20 of them, 14 150 000 Ft in total. Here such a question is answered from
the whole table the RAG indexed (a CSV or a sheet, `Columns:` line and one
`Header: value; ...` line per row):

    tally(question, lang, list_tables, read_table)
        list_tables()     [{"path", "headers"}] of the tables the caller may see
        read_table(path)  (contexts, document) of one table, every chunk in order
        returns None (not a count or total question) or
        {"contexts": [...], "complete": bool, "info": {...}}

The table is the one whose file name, column labels or record prefix (KÁR-,
FUV-, ...) the question names; rows are kept by the record prefix, the period
(a quarter, a month, a day or range, a year) of the date column the question
points to and the values of other columns the question names; the amount
column is summed. The result is a context the answer cites (the table's own
path); what could not be read (rows the RAG did not index, a cut document,
dates or amounts that do not parse) is said in it, and then `complete` is
False. With no matching table the context is a search note: the passages are
a sample, so the answer must not say "none" or give a total as if every record
were read.

X30 (test 30): the matching rows are broken down per value of each category
column (count and sum, `_breakdowns`) and listed in the context; `check_answer`
holds the answer's breakdown lines to them and `breakdown_note` says the box's
own under the answer when they do not match. The context carries `display`, the
table's own rows, for the source card (X31). Pure stdlib.

M1-4 (.50): the rows of a period of several months are also broken down by month
of the date column (`_month_breakdown`, an empty month with 0), and `check_answer`
holds the answer's month lines to it as well.
"""
import calendar
import datetime
import re
import unicodedata

import period_text

ORIGIN = "register-tally"
# The rows listed in the context after the figures (the count covers every row).
MAX_LISTED_ROWS = 60
MAX_TABLES_READ = 4
# X30: the breakdowns by a category column (claim type, status) the box computes:
# those of at most MAX_GROUPS_LISTED groups go into the context, the first
# MAX_BREAKDOWNS of them; up to MAX_GROUPS_CHECKED groups an answer is checked.
MAX_BREAKDOWNS = 3
MAX_GROUPS_LISTED = 12
MAX_GROUPS_CHECKED = 30
COLUMNS_LINE = "Columns: "
SHEET_LINE = "Sheet: "
_NOT_INDEXED = re.compile(r"^\((\d+) further rows of this (?:file|sheet) were not indexed\)$")

_COUNT_CUES = re.compile(
    r"\b(?:h[aá]ny(?:at|an)?|darabsz[aá]m\w*|how\s+many|number\s+of|count|hvor\s+mange|antal\w*"
    r"|wie\s+viele?|anzahl)\b", re.I)
# "Összegezd", "összegzés" ask for a summary, not a sum.
_SUM_CUES = re.compile(
    r"(?:[oö]sszeg(?!e?z)\w*|\b[oö]sszes(?:en|[ií]t\w*)\b|\btotal\w*|\bsum\b|\bsumme\w*"
    r"|\binsgesamt\b|\bi\s+alt\b|\bsamlet\b|\bbel[oø]b\w*|\bgesamt\w*)", re.I)
# "Hány napig", "how many days": one quantity, not a count of records.
_MEASURE = (r"[eé]v\w*|[oó]r[aá]\w*|nap\w*|h[eé]t\w*|h[oó]nap\w*|perc\w*|sz[aá]zal[eé]k\w*"
            r"|forint\w*|days?|weeks?|months?|years?|hours?|minutes?|percent|dage?|uger?"
            r"|timer?|tage?n?|wochen?|monate?n?|jahre?n?|stunden?|prozent")
_MEASURE_AFTER_COUNT = re.compile(
    r"\b(?:h[aá]ny|how\s+many|hvor\s+mange|wie\s+viele?)\s+(?:%s)\b" % _MEASURE, re.I)

_DATE_HEADER = re.compile(r"d[aá]tum|date|datum|dato|\bnap\b|\bday\b|\btag\b|id[oő]pont", re.I)
_AMOUNT_HEADER = re.compile(
    r"[oö]sszeg|amount|betrag|bel[oø]b|summe|[eé]rt[eé]k|value|wert|v[aæ]rdi|\bft\b|\bhuf\b"
    r"|\beur\b|\busd\b|\bdkk\b|d[ií]j|\b[aá]r\b|price|preis|pris|k[oö]lts[eé]g|cost|kosten"
    r"|omkostning|fizet|payment|zahlung|betaling", re.I)
_PREFIX = re.compile(r"^\s*([A-ZÁÉÍÓÖŐÚÜŰÄÆØÅ]{2,6})-\w")

_ORDINALS = {
    1: r"els[oő]|first|1st|erste[nrs]?|f[oø]rste",
    2: r"m[aá]sodik|second|2nd|zweite[nrs]?|anden",
    3: r"harmadik|third|3rd|dritte[nrs]?|tredje",
    4: r"negyedik|fourth|4th|vierte[nrs]?|fjerde",
}
_ORDINAL_QUARTER = re.compile(
    r"(?:(?P<y>(?:19|20)\d{2})\.?\s+)?(?:(?P<o1>%s)|(?P<o2>%s)|(?P<o3>%s)|(?P<o4>%s)"
    r"|(?<![\w.])(?P<n>[1-4]|IV|I{1,3})\.)\s*"
    r"(?:negyed[eé]v\w*|quarter|quartal\w*|kvartal\w*)(?:\s+(?:of\s+|des\s+jahres\s+|i\s+)?"
    r"(?P<y2>(?:19|20)\d{2}))?" % (_ORDINALS[1], _ORDINALS[2], _ORDINALS[3], _ORDINALS[4]),
    re.I)
_YEAR = re.compile(r"(?<![\d./\-])((?:19|20)\d{2})(?![\d/]|\.\d|-\d)")
_LOOSE_MONTH = re.compile(r"(?<![\w.])(?P<y>(?:19|20)\d{2})\.?\s+(?P<n>%s)[^\W\d_]*"
                          % period_text._MONTH_WORD, re.I)

_DATE_VALUE = [
    re.compile(r"^(?P<y>(?:19|20)\d{2})\s?[.\-/]\s?(?P<m>\d{1,2})\s?[.\-/]\s?(?P<d>\d{1,2})\.?"
               r"(?:[ T].*)?$"),
    re.compile(r"^(?P<d>\d{1,2})\.\s?(?P<m>\d{1,2})\.\s?(?P<y>(?:19|20)\d{2})\.?(?:\s.*)?$"),
    re.compile(r"^(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>(?:19|20)\d{2})(?:\s.*)?$"),
]
_NUMBER = re.compile(r"^[-\u2212]?[\d\s\u00a0\u202f.,']+$")
_CURRENCY = re.compile(r"(?i)\b(?:ft|huf|eur|usd|dkk|kr|forint)\b\.?|[€$£]")

# Words of a question that name no record kind (they ask, or name the period).
_STOP = {
    "hany", "hanyat", "mennyi", "mennyit", "osszeg", "osszege", "osszegu", "osszegek",
    "osszegeket", "osszegenek", "osszeget", "osszegük", "osszegu", "osszes", "osszesen",
    "osszesitve", "darab", "darabszam", "darabszama", "volt", "voltak", "lesz", "van", "vannak",
    "negyedev", "negyedevben", "negyedeveben", "negyedik", "harmadik", "masodik", "elso",
    "how", "many", "much", "total", "number", "count", "were", "there", "what", "which",
    "with", "their", "amount", "amounts", "quarter", "month", "year", "during", "between",
    "wie", "viele", "anzahl", "summe", "insgesamt", "gesamt", "quartal", "monat", "jahr",
    "hvor", "mange", "antal", "samlet", "kvartal", "maned", "periode", "period", "idoszak",
    "idoszakban", "kozott", "alatt", "soran", "eseten", "kerem", "kerlek", "listazd",
    "sorold", "osszesitsd", "szamold", "egyutt", "illetve", "valamint", "teljes",
}


def _fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def _words(text, minimum=4):
    return [w for w in re.findall(r"[^\W\d_]+", _fold(text)) if len(w) >= minimum]


def _common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _related(word, other, minimum=5):
    """Two folded words of one stem: a shared start, or one inside the other
    (a Hungarian compound: "kárbejelentés" holds "bejelentés")."""
    if len(word) < minimum or len(other) < minimum:
        return False
    if _common_prefix(word, other) >= minimum:
        return True
    return (len(other) >= 6 and other in word) or (len(word) >= 6 and word in other)


def asks(question):
    """Does the question ask for a count or a total of records?"""
    text = unicodedata.normalize("NFC", question or "")
    if _MEASURE_AFTER_COUNT.search(text) and not _SUM_CUES.search(text):
        return False
    return bool(_COUNT_CUES.search(text) or _SUM_CUES.search(text))


def asks_sum(question):
    return bool(_SUM_CUES.search(unicodedata.normalize("NFC", question or "")))


# ----- the period ------------------------------------------------------------
class Window:
    """The period the question names: first and last day (datetime.date), label."""

    def __init__(self, first, last, label):
        self.first, self.last, self.label = first, last, label

    def holds(self, day):
        return self.first <= day <= self.last


def _quarter_window(year, quarter):
    first = datetime.date(year, 3 * quarter - 2, 1)
    last_month = 3 * quarter
    last = datetime.date(year, last_month, calendar.monthrange(year, last_month)[1])
    return Window(first, last, "%d Q%d" % (year, quarter))


def _month_window(year, month):
    return Window(datetime.date(year, month, 1),
                  datetime.date(year, month, calendar.monthrange(year, month)[1]),
                  "%d-%02d" % (year, month))


def window(question, lang=None):
    """The period of the question, or None (no period, or one without a year)."""
    text = unicodedata.normalize("NFC", question or "")
    years = [int(y) for y in _YEAR.findall(text)]
    year = years[0] if years else None
    for item in period_text.find(text, lang):
        if item.kind in ("date", "range") and item.year and hasattr(item, "days"):
            try:
                ends = [datetime.date(item.year if index == 0 or "y2" not in item.groups
                                      else int(item.groups["y2"]), m, d)
                        for index, (m, d) in enumerate(zip(item.months, item.days))]
            except ValueError:
                continue
            first, last = min(ends), max(ends)
            label = first.isoformat() if first == last else "%s - %s" % (
                first.isoformat(), last.isoformat())
            return Window(first, last, label)
    for item in period_text.find(text, lang):
        if item.kind == "quarter" and (item.year or year):
            q = item.groups["q"]
            quarter = period_text._ROMAN.get(q.upper(), None) or int(q)
            return _quarter_window(item.year or year, quarter)
        if item.kind == "month" and (item.year or year):
            return _month_window(item.year or year, item.months[0])
    match = _ORDINAL_QUARTER.search(text)
    if match and (match.group("y") or match.group("y2") or year):
        if match.group("n"):
            quarter = period_text._ROMAN.get(match.group("n").upper()) or int(match.group("n"))
        else:
            quarter = next(i for i in range(1, 5) if match.group("o%d" % i))
        return _quarter_window(int(match.group("y") or match.group("y2") or year), quarter)
    loose = _LOOSE_MONTH.search(text)
    if loose:
        found = period_text._month_of(loose.group("n"))
        if found:
            return _month_window(int(loose.group("y")), found[0])
    if len(set(years)) == 1:
        return Window(datetime.date(year, 1, 1), datetime.date(year, 12, 31), str(year))
    return None


def parse_date(value):
    text = str(value or "").strip()
    for pattern in _DATE_VALUE:
        match = pattern.match(text)
        if match:
            try:
                return datetime.date(int(match.group("y")), int(match.group("m")),
                                     int(match.group("d")))
            except ValueError:
                return None
    return None


def parse_amount(value):
    """A number as a register writes it: "1 250 000", "1.250.000 Ft", "850000",
    "1 250 000,50", "1,250,000.50"; None for anything else."""
    text = _CURRENCY.sub("", str(value or "")).strip()
    if not text or not _NUMBER.match(text) or not re.search(r"\d", text):
        return None
    negative = text[0] in "-\u2212"
    text = re.sub(r"[\s\u00a0\u202f'\-\u2212]", "", text)
    if "." in text and "," in text:
        decimal = "." if text.rfind(".") > text.rfind(",") else ","
        text = text.replace("," if decimal == "." else ".", "").replace(decimal, ".")
    elif "." in text:
        if re.match(r"^\d{1,3}(?:\.\d{3})+$", text):
            text = text.replace(".", "")
    elif "," in text:
        text = text.replace(",", "") if re.match(r"^\d{1,3}(?:,\d{3})+$", text) \
            else text.replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return -number if negative else number


def format_amount(number):
    """14150000 -> "14 150 000" (a thin grouping the number check reads as digits)."""
    whole = round(number, 2)
    if whole == int(whole):
        return "{:,}".format(int(whole)).replace(",", " ")
    return "{:,.2f}".format(whole).replace(",", " ").replace(".", ",")


# ----- the table ---------------------------------------------------------------
class Sheet:
    """One sheet (or a whole CSV) read back from the index."""

    def __init__(self, name, headers):
        self.name = name
        self.headers = headers
        self.rows = []
        self.not_indexed = 0
        self._split = re.compile(r";\s(?=(?:%s):\s)" % "|".join(
            re.escape(h) for h in sorted(headers, key=len, reverse=True))) if headers else None

    def parse(self, line):
        if self._split is None:
            return None
        row = {}
        for part in self._split.split(line):
            label, sep, value = part.partition(": ")
            if not sep or label not in self.headers:
                return None
            row[label] = value.strip()
        return row


def _chunk_lines(text):
    """(header lines, body lines) of one chunk: `Sheet:` and `Columns:` lines first."""
    lines = [line.strip() for line in (text or "").split("\n") if line.strip()]
    head = []
    while lines and (lines[0].startswith(SHEET_LINE) or lines[0].startswith(COLUMNS_LINE)
                     or (lines[0].startswith("[") and lines[0].endswith("]"))):
        head.append(lines.pop(0))
    return head, lines


def read_rows(contexts):
    """The sheets of a table from its chunks in reading order. A chunk carries the
    last rows of the one before it (the RAG's row overlap): they are read once."""
    sheets = []
    by_key = {}
    previous = {}
    for context in contexts or []:
        head, body = _chunk_lines(context.get("text"))
        columns = next((line[len(COLUMNS_LINE):] for line in head
                        if line.startswith(COLUMNS_LINE)), None)
        if columns is None:
            continue
        sheet_name = next((line[len(SHEET_LINE):] for line in head
                           if line.startswith(SHEET_LINE)), "")
        key = (context.get("page_number"), sheet_name, columns)
        sheet = by_key.get(key)
        if sheet is None:
            sheet = Sheet(sheet_name, [h.strip() for h in columns.split(" | ") if h.strip()])
            by_key[key] = sheet
            sheets.append(sheet)
        tail = previous.get(key) or []
        skip = 0
        for n in range(min(len(tail), len(body)), 0, -1):
            if tail[-n:] == body[:n]:
                skip = n
                break
        for line in body[skip:]:
            missing = _NOT_INDEXED.match(line)
            if missing:
                sheet.not_indexed += int(missing.group(1))
                continue
            row = sheet.parse(line)
            if row is not None:
                sheet.rows.append(row)
        previous[key] = body
    return sheets


def _headers_of(text):
    """Column labels of a `table_headers` entry (its `Columns:` lines)."""
    out = []
    for line in str(text or "").split("\n"):
        if line.startswith(COLUMNS_LINE):
            out.extend(h.strip() for h in line[len(COLUMNS_LINE):].split(" | ") if h.strip())
    return out


def _name_words(path, sheet=""):
    name = re.sub(r"\.[^./]+$", "", (path or "").rsplit("/", 1)[-1])
    return set(_words(re.sub(r"([a-z])([A-Z])", r"\1 \2", name + " " + (sheet or ""))))


def _related_to(message_words, stems):
    return {w for w in message_words if any(_related(w, s) for s in stems)}


def _score(message_words, path, headers):
    """(score, words naming the table by its file name, words naming a label)."""
    named = _related_to(message_words, _name_words(path))
    labels = _related_to(message_words, {w for h in headers for w in _words(h)})
    return 2 * len(named) + len(labels - named), named, labels


def _prefix_of(value):
    match = _PREFIX.match(value or "")
    return match.group(1) if match else None


def _prefix_named(prefix, message_words):
    """KÁR- is named by "kárbejelentés", "kár", "károk"; FUV- by "fuvar"."""
    folded = _fold(prefix)
    return [w for w in message_words if w.startswith(folded)] if len(folded) >= 3 else []


def _date_columns(sheet):
    out = []
    for header in sheet.headers:
        values = [row[header] for row in sheet.rows if row.get(header)]
        if not values:
            continue
        parsed = sum(1 for value in values if parse_date(value))
        if parsed >= max(1, 0.8 * len(values)):
            out.append(header)
    return out


def _amount_columns(sheet, skip):
    out = []
    for header in sheet.headers:
        if header in skip:
            continue
        values = [row[header] for row in sheet.rows if row.get(header)]
        if not values:
            continue
        parsed = sum(1 for value in values if parse_amount(value) is not None)
        if parsed >= max(1, 0.8 * len(values)) and _AMOUNT_HEADER.search(header):
            out.append(header)
    return out


def _pick(columns, message_words):
    """The column the question points to by a shared stem, else the first; and the
    message words that named it."""
    for column in columns:
        named = [w for w in message_words if any(_related(w, s) for s in _words(column))]
        if named:
            return column, set(named)
    return (columns[0] if columns else None), set()


def _value_filters(sheet, message, message_words, skip_columns, skip_words):
    """{column: values} for the values of other columns the question names
    ("Budapest - Szeged", "lezárt", a client's name)."""
    folded = _fold(message)
    free = [w for w in message_words if w not in skip_words]
    filters = {}
    for header in sheet.headers:
        if header in skip_columns:
            continue
        values = {row.get(header) for row in sheet.rows if row.get(header)}
        if not values or len(values) > max(30, len(sheet.rows) // 2):
            continue
        hits, inflected = set(), set()
        for value in values:
            if parse_amount(value) is not None or parse_date(value):
                continue
            words = _words(value, 3)
            value_folded = " ".join(words)
            pattern = re.escape(value_folded).replace(r"\ ", r"\W+")
            if len(value_folded) >= 4 and re.search(r"(?<!\w)%s(?!\w)" % pattern, folded):
                hits.add(value)
            elif len(words) == 1 and any(_common_prefix(words[0], w) >= 6 for w in free):
                hits.add(value)
            elif len(words) > 1 and re.search(r"(?<!\w)%s\w" % pattern, folded):
                # M1-3: "parkolási káros ügyek" names "parkolási kár" with a suffix.
                inflected.add(value)
        hits = hits or inflected
        if hits and len(hits) < len(values):
            filters[header] = hits
    return filters


def _row_line(row, headers):
    return "; ".join("%s: %s" % (h, row[h]) for h in headers if row.get(h))


def _breakdowns(sheet, rows, amount_column, skip, message_words):
    """X30: the count (and the sum of `amount_column`) of the matching rows per value
    of each category column: a column every matching row fills, with 2 to
    MAX_GROUPS_CHECKED values, at most half as many as the rows, none of them an
    amount, a date or a record id. The columns the question names come first,
    then those with the fewest values."""
    if len(rows) < 4:
        return []
    found = []
    for position, header in enumerate(sheet.headers):
        if header in skip:
            continue
        values = [row.get(header) for row in rows]
        if not all(values):
            continue
        distinct = set(values)
        if not 2 <= len(distinct) <= min(MAX_GROUPS_CHECKED, len(rows) // 2):
            continue
        if any(parse_amount(v) is not None or parse_date(v) or _prefix_of(v) for v in distinct):
            continue
        groups = {}
        for row in rows:
            group = groups.setdefault(row[header], {
                "value": row[header], "count": 0,
                "sum": 0.0 if amount_column is not None else None})
            group["count"] += 1
            if amount_column is not None:
                amount = parse_amount(row.get(amount_column))
                if amount is not None:
                    group["sum"] += amount
        named = any(_related(w, s) for w in message_words for s in _words(header))
        found.append(((0 if named else 1, len(distinct), position), {
            "column": header,
            "groups": sorted(groups.values(), key=lambda g: (-g["count"], g["value"]))}))
    found.sort(key=lambda item: item[0])
    return [item[1] for item in found]


# M1-4: the words an answer names a month by ("október", "okt.", "October"); "mai"
# (Hungarian "today's"), "may" and "mar" ("már") are ordinary words too.
_MONTH_WORDS = {
    month: sorted(({_fold(names[month - 1]) for names in period_text._MONTHS.values()}
                   | {_fold(a) for a, m in period_text._ABBREVIATIONS.items() if m == month})
                  - {"mai", "may", "mar"})
    for month in range(1, 13)}
# "október 15-én", "Nov. 3." name a day, not a figure of the month.
_MONTH_DAY = re.compile(r"(?<!\w)(?:%s)[a-z]*\.?\s+\d{1,2}(?:\.(?!\d)|-[a-z]+)" % "|".join(
    sorted({re.escape(w) for words in _MONTH_WORDS.values() for w in words},
           key=len, reverse=True)))


def _month_breakdown(rows, date_column, amount_column, period):
    """M1-4: the count (and sum) of the matching rows per calendar month of
    `date_column`, every month of the period (or of the rows' span) listed, an
    empty one with 0, so the answer has no month of its own to add. None for a
    single month, more than MAX_GROUPS_LISTED months or a row without a date."""
    if not rows or date_column is None:
        return None
    days = [parse_date(row.get(date_column)) for row in rows]
    if any(day is None for day in days):
        return None
    first, last = (period.first, period.last) if period is not None else (min(days), max(days))
    months, key = [], (first.year, first.month)
    while key <= (last.year, last.month):
        months.append(key)
        if len(months) > MAX_GROUPS_LISTED:
            return None
        key = (key[0] + 1, 1) if key[1] == 12 else (key[0], key[1] + 1)
    if len(months) < 2:
        return None
    groups = {key: {"value": "%d-%02d" % key, "count": 0,
                    "sum": 0.0 if amount_column is not None else None,
                    "names": _MONTH_WORDS[key[1]]} for key in months}
    for row, day in zip(rows, days):
        group = groups.get((day.year, day.month))
        if group is None:
            continue
        group["count"] += 1
        if amount_column is not None:
            amount = parse_amount(row.get(amount_column))
            if amount is not None:
                group["sum"] += amount
    return {"column": date_column, "by": "month", "groups": [groups[k] for k in months]}


class _Table:
    def __init__(self, path, headers, score, named, labels):
        self.path, self.headers, self.score = path, headers, score
        self.named, self.labels = named, labels


def _candidates(tables, message_words, only=None):
    out = []
    for entry in tables or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        if only is not None and entry["path"] not in only:
            continue
        headers = _headers_of(entry.get("headers"))
        if not headers:
            continue
        score, named, labels = _score(message_words, entry["path"], headers)
        out.append(_Table(entry["path"], headers, score, named, labels))
    out.sort(key=lambda t: -t.score)
    return out


def tally(question, lang, list_tables, read_table, only=None):
    """See the module text. `only`: the paths the user named or selected (the
    tables among them are the candidates). `list_tables` and `read_table` may
    raise; the caller handles it (the answer then comes from the search alone)."""
    if not asks(question):
        return None
    message_words = [w for w in _words(question) if w not in _STOP
                     and not period_text._month_of(w)]
    period = window(question, lang)
    candidates = _candidates(list_tables(), message_words, only) if message_words else []
    scored = [t for t in candidates if t.score > 0]
    # A record prefix (KÁR-) is in the rows, not in the labels: tables no word
    # names are read too, the first few, when none is named.
    to_read = scored[:MAX_TABLES_READ] if scored else candidates[:MAX_TABLES_READ]
    best = None
    for table in to_read:
        contexts, document = read_table(table.path)
        for sheet in read_rows(contexts):
            result = _evaluate(question, period, message_words, table, sheet, document,
                               named=only is not None)
            if result is not None and (best is None or result["rank"] > best["rank"]):
                best = result
    if best is None:
        return _not_matched(question, period)
    return {"contexts": [best["context"]], "complete": best["complete"], "info": best["info"]}


def _evaluate(question, period, message_words, table, sheet, document, named=False):
    if not sheet.rows:
        return None
    kind = set(table.named) | _related_to(message_words, _name_words("", sheet.name))
    rows = sheet.rows
    # The record kind: the prefix of the id column the question names.
    prefix_column, prefix, prefixes = None, None, {}
    for header in sheet.headers:
        found = {}
        for row in rows:
            p = _prefix_of(row.get(header))
            if p:
                found[p] = found.get(p, 0) + 1
        if found and sum(found.values()) >= 0.8 * len(rows):
            prefix_column, prefixes = header, found
            break
    for p in sorted(prefixes, key=lambda x: -prefixes[x]):
        words = _prefix_named(p, message_words)
        if words:
            prefix = p
            kind |= set(words)
            break
    # The question must name the kind of record (the file, the sheet or the record
    # prefix), or the user named the file: a column label alone ("Ügyfél") does
    # not make a claims table the answer to "how many clients complained".
    if not kind and not named:
        return None
    matched = kind | set(table.labels)
    if prefix is not None and len(prefixes) > 1:
        rows = [row for row in rows if _prefix_of(row.get(prefix_column)) == prefix]
    dates = _date_columns(sheet)
    date_column, date_words = _pick(dates, message_words)
    if period is not None and date_column is None:
        return None
    amounts = _amount_columns(sheet, set(dates) | {prefix_column})
    amount_column, amount_words = _pick(amounts, message_words)
    filters = _value_filters(sheet, question, message_words,
                             {prefix_column, date_column, amount_column} | set(dates),
                             matched | date_words | amount_words)
    for header, values in filters.items():
        rows = [row for row in rows if row.get(header) in values]
    undated = []
    if period is not None:
        kept = []
        for row in rows:
            day = parse_date(row.get(date_column))
            if day is None:
                undated.append(row)
            elif period.holds(day):
                kept.append(row)
        rows = kept
    total, unparsed = 0.0, []
    if amount_column is not None:
        for row in rows:
            value = parse_amount(row.get(amount_column))
            if value is None:
                unparsed.append(row)
            else:
                total += value
    gaps = []
    if document and document.get("truncated"):
        gaps.append("the index returned only %s of the %s parts of this file"
                    % (document.get("chunks_used"), document.get("chunks_total")))
    if sheet.not_indexed:
        gaps.append("%d further rows of this table were not indexed, so they are not counted"
                    % sheet.not_indexed)
    if undated:
        gaps.append("%d rows have no readable date in \"%s\" and are not counted"
                    % (len(undated), date_column))
    if unparsed:
        gaps.append("%d matching rows have no readable amount in \"%s\" and are not in the sum"
                    % (len(unparsed), amount_column))
    complete = not gaps
    sums = asks_sum(question) and amount_column is not None
    breakdowns = _breakdowns(sheet, rows, amount_column,
                             {prefix_column, date_column, amount_column} | set(dates)
                             | set(filters), message_words)
    months = _month_breakdown(rows, date_column, amount_column, period)
    lines = ["REGISTER COUNT computed by the box over every row of the table, not from a "
             "sample of passages. Use these figures for the count%s." % (
                 " and the total" if sums else ""),
             "Table: %s%s (%d rows read)" % (table.path.rsplit("/", 1)[-1],
                                             (" / sheet " + sheet.name) if sheet.name else "",
                                             len(sheet.rows))]
    if prefix is not None:
        lines.append("Record type: %s- (column \"%s\")" % (prefix, prefix_column))
    for header, values in filters.items():
        lines.append("Only rows where \"%s\" is: %s" % (header, ", ".join(sorted(values))))
    if period is not None:
        lines.append("Period: %s (%s to %s), by column \"%s\"" % (
            period.label, period.first.isoformat(), period.last.isoformat(), date_column))
    lines.append("Matching rows: %d" % len(rows))
    if sums:
        lines.append("Sum of \"%s\": %s (over %d rows)" % (
            amount_column, format_amount(total), len(rows) - len(unparsed)))
    elif asks_sum(question):
        lines.append("No amount column was recognised in this table, so no total is given.")
    listed = [b for b in breakdowns if len(b["groups"]) <= MAX_GROUPS_LISTED][:MAX_BREAKDOWNS]
    if months is not None:
        listed.append(months)
        breakdowns = breakdowns + [months]
    for breakdown in listed:
        lines.append(("Breakdown by month of \"%s\" (computed by the box over the same rows; "
                      "a month with 0 rows has no matching record):"
                      if breakdown.get("by") == "month" else
                      "Breakdown by \"%s\" (computed by the box over the same rows):")
                     % breakdown["column"])
        lines.extend("- %s: %d rows%s" % (
            group["value"], group["count"],
            ", sum %s" % format_amount(group["sum"]) if sums and group.get("sum") is not None
            else "")
            for group in breakdown["groups"])
    if rows:
        # X30: the model added a breakdown by claim type on its own, every line wrong.
        lines.append("Any breakdown or subtotal in the answer uses only the figures above, "
                     "exactly as given; do not compute or estimate any other breakdown, "
                     "subtotal or per-group figure.")
    if gaps:
        lines.append("INCOMPLETE: " + "; ".join(gaps) + ". Say that the figures may be "
                     "incomplete; do not state that there are none.")
    elif not rows:
        lines.append("Every row of the table was read: none matches.")
    if rows:
        lines.append("Matching rows%s:" % (
            " (first %d)" % MAX_LISTED_ROWS if len(rows) > MAX_LISTED_ROWS else ""))
        lines.extend("- " + _row_line(row, sheet.headers) for row in rows[:MAX_LISTED_ROWS])
    # The source card shows the table's own rows, not the instructions (X31).
    context = {"text": "\n".join(lines),
               "display": "\n".join(_row_line(row, sheet.headers) for row in rows[:3]),
               "source_path": table.path,
               "title": table.path.rsplit("/", 1)[-1], "corpus_id": None,
               "page_number": None, "chunk_id": None, "score": 1.0, "origin": ORIGIN}
    info = {"path": table.path, "sheet": sheet.name or None, "rows_read": len(sheet.rows),
            "matching": len(rows), "prefix": prefix, "date_column": date_column,
            "period": period.label if period else None, "amount_column": amount_column,
            "filters": {h: sorted(v) for h, v in filters.items()}, "complete": complete}
    if sums:
        info["sum"] = total
    if breakdowns:
        info["breakdowns"] = breakdowns
    # The table the question names best; a prefix it names beats labels alone.
    rank = (len(matched), 1 if prefix else 0, len(sheet.rows))
    return {"rank": rank, "context": context, "complete": complete, "info": info}


def _not_matched(question, period):
    """No table of the scope holds these records: the passages are a sample. Said
    for a count of a period or a total (the X4 answer: "none in 2026 Q4"), else
    nothing is added."""
    if period is None and not asks_sum(question):
        return None
    text = ("SEARCH NOTE: this question asks for a count or a total, but no table the user "
            "may see could be matched to it, so the passages below are what a search found, "
            "not every record%s. Do not say that there are none, and do not give a count or "
            "a total as if every record had been read: give what the passages show and say "
            "it may be incomplete." % (" of %s" % period.label if period else ""))
    return {"contexts": [{"text": text, "source_path": None, "title": "register count",
                          "corpus_id": None, "page_number": None, "chunk_id": None,
                          "score": 1.0, "origin": "search-note"}],
            "complete": False, "info": {"matched": False}}


# ----- the answer's breakdown (X30) -------------------------------------------
_ANSWER_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)(?!\d)(\s?%)?")
# Parts of a line that are not a figure of a group: a [#n] mark, a date, a record
# id, a quarter, a list marker.
_NOT_FIGURES = re.compile(
    r"\[#\d+\]|(?<!\d)(?:\d{4}\s?[-./]\s?\d{1,2}\s?[-./]\s?\d{1,2}\.?|\d{1,2}\.\s?\d{1,2}\.\s?"
    r"\d{4}\.?)(?!\d)|\b[^\W\d_]{1,6}-\d[\w\-]*|\bQ[1-4]\b|(?<!\w)[1-4]\.\s*(?:negyed\w*|quart\w*"
    r"|kvartal\w*)|^\s*(?:[-*•+]|\d{1,2}[.)])\s+", re.I)
_RECORD_ID = re.compile(r"\b[A-ZÁÉÍÓÖŐÚÜŰÄÆØÅ]{2,6}-\d{2,}[\w\-]*")
_TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$")


def _value_spans(folded_line, groups):
    """(start, end, group) of each group value the folded line names, a word of the
    value matching the start of a word of the line ("parkolási kár" in "parkolási
    károk"); the longer value first where two overlap."""
    spans = []
    for group in sorted(groups, key=lambda g: -len(str(g["value"]))):
        for name in group.get("names") or [group["value"]]:
            words = re.findall(r"[^\W_]+", _fold(name))
            if not words:
                continue
            pattern = re.compile(r"(?<!\w)" + r"\w*\W+".join(re.escape(w) for w in words)
                                 + (r"(?!\w)" if len(words) == 1 and len(words[0]) < 4 else ""))
            for match in pattern.finditer(folded_line):
                if all(match.end() <= s or match.start() >= e for s, e, _ in spans):
                    spans.append((match.start(), match.end(), group))
    return sorted(spans, key=lambda s: s[0])


def _figures(line):
    """(position, value) of the figures of an answer line: not a percentage, a
    year, a date, a record id or a quarter."""
    masked = _NOT_FIGURES.sub(lambda m: " " * len(m.group(0)), line)
    masked = _MONTH_DAY.sub(lambda m: " " * len(m.group(0)), masked)
    out = []
    for match in _ANSWER_NUMBER.finditer(masked):
        if match.group(2):
            continue
        token = match.group(1)
        value = parse_amount(token)
        if value is None or (re.fullmatch(r"\d{4}", token) and 1900 <= value <= 2100):
            continue
        out.append((match.start(), value))
    return out


def _fits(assigned, totals):
    for group, values in assigned.items():
        allowed = [group["count"]] + ([group["sum"]] if group.get("sum") is not None else [])
        if any(all(abs(value - a) >= 0.5 for a in allowed + totals) for value in values):
            return False
    return True


def _line_fits(spans, figures, totals):
    """Do the figures of one line match the box's figures of the groups it names?
    One group: every figure is its own. Several ("6 parkolási kár, 5 oldalütközés"):
    a figure belongs to the group before it or to the one after it; either reading
    may hold."""
    if len({id(s[2]) for s in spans}) == 1:
        return _fits({spans[0][2]: [v for _, v in figures]}, totals)
    after, before = {}, {}
    for position, value in figures:
        previous = [s for s in spans if s[0] <= position]
        following = [s for s in spans if s[0] > position]
        if previous:
            after.setdefault(previous[-1][2]["value"], []).append(value)
        if following:
            before.setdefault(following[0][2]["value"], []).append(value)
    by_value = {s[2]["value"]: s[2] for s in spans}
    return any(_fits({by_value[k]: v for k, v in reading.items()}, totals)
               for reading in (after, before))


class _Key(dict):
    """A group as a dict key (by identity)."""
    __hash__ = object.__hash__


def check_answer(answer, info):
    """X30: the lines of `answer` that give a figure for a group of a breakdown the
    box computed (info["breakdowns"]) must give the box's count or sum of that group
    (or the total). Returns (answer, columns): when a line of a column does not,
    every figure line of that column goes, with a table header or an introducing
    line left without rows, and the column is reported; else (answer, [])."""
    breakdowns = (info or {}).get("breakdowns") or []
    if not answer or not breakdowns:
        return answer, []
    totals = [float(info.get("matching") or 0)] + (
        [info["sum"]] if info.get("sum") is not None else [])
    lines = answer.split("\n")
    wrong, drop = [], set()
    for breakdown in breakdowns:
        groups = [_Key(g) for g in breakdown["groups"]]
        figure_lines, bad = [], False
        for index, line in enumerate(lines):
            if _RECORD_ID.search(line):
                continue  # a record of the register, not a group of it
            folded = _fold(line)
            spans = _value_spans(folded, groups)
            figures = _figures(folded) if spans else []
            if not figures or all(any(abs(v - t) < 0.5 for t in totals) for _, v in figures):
                # The totals only ("20 claims from October to December, 14 150 000 Ft").
                continue
            figure_lines.append(index)
            if not _line_fits(spans, figures, totals):
                bad = True
        if bad:
            wrong.append(breakdown["column"])
            drop.update(figure_lines)
    if not wrong:
        return answer, []
    for index in sorted(drop):
        up = index - 1
        while up >= 0 and up not in drop and _TABLE_LINE.match(lines[up]):
            drop.add(up)
            up -= 1
        if up >= 0 and up not in drop and lines[up].strip().strip("*_ ").endswith(":"):
            drop.add(up)
        down = index + 1
        while down < len(lines) and down not in drop and _TABLE_LINE.match(lines[down]):
            drop.add(down)
            down += 1
    kept = "\n".join(line for i, line in enumerate(lines) if i not in drop)
    return re.sub(r"\n{3,}", "\n\n", kept).strip(), wrong


_NOTE_TEXT = {
    "hu": ("Bontás-ellenőrzés: a válasz „%s” szerinti bontása nem egyezett a box által a "
           "nyilvántartás minden sorából számolt adatokkal, ezért kikerült a válaszból. A box "
           "bontása: %s. Összesen: %s.", "%d db", "összeg %s"),
    "en": ("Breakdown check: the answer's breakdown by \"%s\" did not match the figures the "
           "box computed over every row of the register, so it was removed. The box's "
           "breakdown: %s. Total: %s.", "%d records", "sum %s"),
    "da": ("Kontrol af opdeling: svarets opdeling efter »%s« stemte ikke med de tal, boksen "
           "har beregnet over alle rækker i registret, så den er fjernet. Boksens opdeling: "
           "%s. I alt: %s.", "%d poster", "sum %s"),
    "de": ("Prüfung der Aufschlüsselung: Die Aufschlüsselung der Antwort nach „%s“ stimmte "
           "nicht mit den Zahlen überein, die die Box über alle Zeilen des Registers berechnet "
           "hat, und wurde entfernt. Aufschlüsselung der Box: %s. Gesamt: %s.",
           "%d Einträge", "Summe %s"),
}


def breakdown_note(code, info, columns):
    """The note under an answer whose breakdown `check_answer` removed: the box's
    own breakdown of each column, in the answer language (hu, en, da, de)."""
    text, count, amount = _NOTE_TEXT.get(code) or _NOTE_TEXT["en"]
    with_sum = info.get("sum") is not None

    def figures(n, total):
        out = count % n
        if with_sum and total is not None:
            out += ", " + amount % format_amount(total)
        return out

    notes = []
    for breakdown in info.get("breakdowns") or []:
        if breakdown["column"] not in columns:
            continue
        groups = "; ".join("%s: %s" % (g["value"], figures(g["count"], g.get("sum")))
                           for g in breakdown["groups"])
        notes.append(text % (breakdown["column"], groups,
                             figures(info.get("matching") or 0, info.get("sum"))))
    return "\n".join(notes)
