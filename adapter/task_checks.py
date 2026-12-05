"""Content checks of a finished office task (R-K6), without a model.

A task was "done" when every step ran and no control failed. That said nothing of
whether the result holds what the request asked for. In the 12-03 test a control
passed on the rows it never tested (an empty error code is not NOT IN a
dictionary: SQL compares NULL to nothing; E09), a control "passed" that checked
nothing (E41), and a task computed another week than the one the request named,
because the selected files lacked it (E22). The checks here look at the result
itself, with the engine's tables and plain code:

- unchecked_rows(): a passed control whose rule speaks of a column of a result
  table it reads, while that column is empty in rows its query skipped: the
  control failed on those rows (the reviewer sees them and may correct the step).
- vacuous(): a passed control whose query read no row of any result table
  checked nothing: it is "not checked", never "passed".
- requested_periods() / period_gap(): the request names a period (an ISO week, a
  month, a quarter) and no source table has a date in it.
- empty_columns(): an output column of the plan with no value in any row.
- fan_out(): an output with at least twice as many rows as all the source tables
  together (a join that multiplied the rows).

The office agent (office_agent.py) runs them; a failed one makes the result
partial with the check's reason, worded by the report's code (task_report.py).

Stdlib only.
"""
import datetime
import re
import unicodedata

CHECK_PREFIX = "check_"
ROW_COLUMN = "_row"
SAMPLE_ROWS = 5
MIN_TOKEN = 4           # a column's word shorter than this does not name it in a rule
STEM = 5                # the leading letters a column's word and a rule's word share

_WORD = re.compile(r"[a-z0-9]+")
_GENERIC = frozenset((
    "minden", "every", "each", "jede", "jeder", "alle", "hver", "sorok", "rows", "zeilen",
    "table", "tabla", "tabelle", "tabel", "value", "ertek", "wert", "vaerdi", "name", "column",
    "oszlop", "spalte", "kolonne", "szerepel", "osszes", "total"))


def fold(text):
    """Lower case without accents (ő -> o), for matching words."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _words(text):
    return [word for word in _WORD.findall(fold(text).replace("_", " "))]


def _empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


# -- the controls -------------------------------------------------------------------

def _read_results(store, control):
    """The result tables (not the controls' own) the control's query read."""
    catalog = {entry["name"]: entry for entry in store.catalog()}
    entry = catalog.get(control.get("table") or "") or {}
    return [catalog[name] for name in entry.get("sources") or ()
            if name in catalog and catalog[name]["kind"] == "result"
            and not name.startswith(CHECK_PREFIX)]


def vacuous(store, control):
    """Why a passed control checked nothing, or None: its query read no table of the
    result, or only empty ones."""
    read = _read_results(store, control)
    if not read:
        return "its query reads no table of the result"
    if all(not entry.get("rows") for entry in read):
        return "the result tables it reads have no rows"
    return None


def _subject(names, rule_words):
    """Whether a column (its name and its header) is named in the rule's words."""
    for name in names:
        for token in _words(name):
            if len(token) < MIN_TOKEN or token in _GENERIC or token.isdigit():
                continue
            stem = token[:STEM]
            if any(word.startswith(stem) and len(word) >= len(stem) for word in rule_words):
                return True
    return False


def _null_aware(column, sql):
    """Whether the query tests the column's empty values itself (as a violation)."""
    c = re.escape(column)
    patterns = (r"\b%s\b\s+is\s+null" % c,
                r"(?:coalesce|ifnull|nullif)\s*\([^()]*\b%s\b" % c,
                r"\b%s\b\s*(?:=|==|<>|!=)\s*''" % c,
                r"(?:trim|length)\s*\(\s*(?:\w+\.)?%s\s*\)" % c,
                r"\bcase\s+when\s+(?:\w+\.)?%s\s+is\s+null" % c)
    return any(re.search(pattern, sql) for pattern in patterns)


def unchecked_rows(store, control):
    """A passed control's rows its query never tested: {table, columns, rows, sample}
    for the result table it reads whose columns, named in its rule, are empty in some
    rows; None when there are none. SQL compares an empty (NULL) value to nothing, so
    "every row's code is in the list" passes on the rows without a code."""
    sql = fold(control.get("sql") or "")
    rule_words = _words(control.get("rule") or "")
    if not sql or not rule_words:
        return None
    found = None
    for entry in _read_results(store, control):
        if not entry.get("rows"):
            continue
        try:
            labels = {label["name"]: label["label"] for label in store.column_labels(entry["name"])}
        except Exception:  # noqa: BLE001 -- a table dropped meanwhile is not checked
            continue
        columns = [column["name"] for column in entry["columns"]
                   if column["name"] != ROW_COLUMN
                   and re.search(r"\b%s\b" % re.escape(fold(column["name"])), sql)
                   and _subject((column["name"], labels.get(column["name"]) or ""), rule_words)
                   and not _null_aware(fold(column["name"]), sql)]
        if not columns:
            continue
        table = store.table(entry["name"])
        index = [table["columns"].index(name) for name in columns]
        empty = [row for row in table["rows"] if any(_empty(row[i]) for i in index)]
        if empty and (found is None or len(empty) > found["rows"]):
            found = {"table": entry["name"], "columns": [labels.get(name) or name
                                                         for name in columns],
                     "rows": len(empty), "of": len(table["rows"]),
                     "sample": {"columns": table["columns"], "rows": empty[:SAMPLE_ROWS]}}
    return found


# -- the period of the request ---------------------------------------------------------

MONTHS = {
    # Hungarian, English, German, Danish month names, folded
    "januar": 1, "january": 1, "jan": 1, "februar": 2, "february": 2, "feb": 2,
    "marcius": 3, "march": 3, "marz": 3, "marts": 3, "aprilis": 4, "april": 4,
    "majus": 5, "may": 5, "mai": 5, "maj": 5, "junius": 6, "june": 6, "juni": 6,
    "julius": 7, "july": 7, "juli": 7, "augusztus": 8, "august": 8, "aug": 8,
    "szeptember": 9, "september": 9, "sep": 9, "oktober": 10, "october": 10, "okt": 10,
    "november": 11, "nov": 11, "december": 12, "dezember": 12, "dec": 12, "dez": 12,
}
_YEAR = r"(20\d\d)"
_FULL_DATE = re.compile(r"\b20\d\d\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}\b")
_WEEK_PATTERNS = (
    re.compile(_YEAR + r"\s*[-/ ]?\s*w(?:k|eek)?\s*(\d{1,2})\b"),          # 2026-W46, 2026W46
    re.compile(r"\bw(\d{1,2})\b|\b(?:kw|cw)\s*(\d{1,2})\b"),                 # W46, KW 46
    re.compile(r"\b(?:week|woche|uge)\s*(?:nr\.?\s*)?(\d{1,2})\b"),          # week 46, uge 46
    re.compile(r"\b(\d{1,2})\.\s*(?:het|heten|hetre|heti|hetet|heterol|woche|uge)\b"),  # 46. hét
)
_MONTH_NUMBER = re.compile(_YEAR + r"\s*[-./]\s*(0?[1-9]|1[0-2])\b(?!\s*[-./]\s*\d)")
_QUARTER_PATTERNS = (
    re.compile(r"(?:" + _YEAR + r"\s*[-/ ]?\s*)?\bq([1-4])\b(?:\s*[-/ ]?\s*" + _YEAR + r")?"),
    re.compile(r"(?:" + _YEAR + r"\.?\s*)?\b([1-4])\.\s*(?:negyedev|quartal|kvartal)"),
    re.compile(r"\b(?:quarter|quartal|kvartal)\s*([1-4])\b"),
)


def _label(period):
    kind, year, number = period
    if kind == "week":
        return "%sW%02d" % ("%d-" % year if year else "", number)
    if kind == "month":
        return "%d-%02d" % (year, number)
    return "%sQ%d" % ("%d-" % year if year else "", number)


def requested_periods(request):
    """The periods the request names: [(kind, year or None, number)], kind week, month
    or quarter, in the order of the request. Full dates (a reference date, a deadline)
    are not periods."""
    text = _FULL_DATE.sub(" ", fold(request))
    years = sorted(set(int(year) for year in re.findall(r"\b(20\d\d)\b", text)))
    only_year = years[0] if len(years) == 1 else None
    found = []

    def add(period):
        if period not in found:
            found.append(period)

    taken = []
    for pattern in _WEEK_PATTERNS:
        for match in pattern.finditer(text):
            if any(start <= match.start() < end for start, end in taken):
                continue
            groups = [g for g in match.groups() if g]
            number = int(groups[-1])
            year = int(groups[0]) if len(groups) == 2 else only_year
            if 1 <= number <= 53:
                add(("week", year, number))
                taken.append(match.span())
    for match in _MONTH_NUMBER.finditer(text):
        if any(start <= match.start() < end for start, end in taken):
            continue
        add(("month", int(match.group(1)), int(match.group(2))))
    for match in re.finditer(r"\b([a-z]+)\b", text):
        word = match.group(1)
        # Hungarian inflects the month: "októberi", "októberben"
        month = next((number for name, number in MONTHS.items()
                      if len(name) >= 5 and word.startswith(name)), None)
        if not month:
            continue
        before = re.search(r"\b(20\d\d)\.?\s*$", text[:match.start()])
        after = re.match(r"\s+(20\d\d)\b", text[match.end():])
        year = (before or after)
        if year:
            add(("month", int(year.group(1)), month))
    # "Q1-Q7" or three Q numbers are the questions of a questionnaire, not quarters
    numbered = re.search(r"\bq\d+\s*[-–]\s*q?\d+", text) or \
        len(set(re.findall(r"\bq(\d+)\b", text))) >= 3
    for index, pattern in enumerate(_QUARTER_PATTERNS):
        for match in pattern.finditer(text):
            groups = match.groups()
            number = next(int(g) for g in groups if g and len(g) == 1)
            year = next((int(g) for g in groups if g and len(g) == 4), None)
            if index == 0 and numbered and year is None:
                continue
            add(("quarter", year or only_year, number))
    return found


_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_ISO_MONTH = re.compile(r"^(\d{4})[-.](\d{2})$")
_ISO_WEEK = re.compile(r"^(?:(\d{4})\s*-?\s*)?w(\d{1,2})$")
_WEEK_HEADER = ("het", "week", "woche", "uge", "kw")


def _in(period, value, week_column=False):
    """Whether one cell's value falls in the period."""
    kind, year, number = period
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return week_column and kind == "week" and int(value) == number and value == int(value)
    text = fold(value).strip()
    match = _ISO_DATE.match(text)
    if match:
        y, m, d = (int(part) for part in match.groups())
        if year is not None and kind != "week" and y != year:
            return False
        if kind == "month":
            return m == number
        if kind == "quarter":
            return (m - 1) // 3 + 1 == number
        try:
            iso = datetime.date(y, m, d).isocalendar()
        except ValueError:
            return False
        return iso[1] == number and (year is None or iso[0] == year)
    match = _ISO_MONTH.match(text)
    if match:
        y, m = int(match.group(1)), int(match.group(2))
        if year is not None and y != year:
            return False
        return m == number if kind == "month" else \
            (kind == "quarter" and (m - 1) // 3 + 1 == number)
    match = _ISO_WEEK.match(text.replace(" ", ""))
    if match and kind == "week":
        return int(match.group(2)) == number and \
            (year is None or not match.group(1) or int(match.group(1)) == year)
    if week_column and kind == "week" and text.isdigit():
        return int(text) == number
    return False


def _dated(value):
    if isinstance(value, str):
        text = fold(value).strip()
        return bool(_ISO_DATE.match(text) or _ISO_MONTH.match(text)
                    or _ISO_WEEK.match(text.replace(" ", "")))
    return False


def period_gap(store, request, skip=()):
    """The request's periods no source table has a date in: {missing: [labels],
    found: (first, last) of the dates the tables hold} or None. None as well when the
    request names no period or the tables hold no dates (nothing to compare)."""
    periods = requested_periods(request)
    if not periods:
        return None
    hits = {period: 0 for period in periods}
    dates = []
    for entry in store.catalog():
        if entry["kind"] != "source" or entry["name"] in skip or \
                (entry.get("source") or {}).get("summary_of"):
            continue
        table = store.table(entry["name"])
        headers = {column["name"]: fold(column.get("original") or column["name"])
                   for column in entry["columns"]}
        for i, name in enumerate(table["columns"]):
            if name == ROW_COLUMN:
                continue
            values = [row[i] for row in table["rows"] if not _empty(row[i])]
            if not values:
                continue
            week_column = any(word in _words(headers.get(name, name)) for word in _WEEK_HEADER) \
                and all(isinstance(v, (int, float)) or str(v).strip().isdigit() for v in values)
            dated = [v for v in values if _dated(v)]
            if not week_column and len(dated) * 2 < len(values):
                continue
            dates += [fold(v).strip()[:10] for v in dated]
            for period in periods:
                hits[period] += sum(1 for v in values if _in(period, v, week_column))
    if not dates and not any(hits.values()):
        return None
    missing = [_label(period) for period in periods if not hits[period]]
    if not missing:
        return None
    return {"missing": missing, "requested": [_label(period) for period in periods],
            "found": (min(dates), max(dates)) if dates else None}


# -- the output tables -------------------------------------------------------------------

def empty_columns(store, tables):
    """[(table title, column header)] of the plan's output tables: a column with no value
    in any of its rows."""
    found = []
    for table in tables:
        rows = table.get("rows") or []
        if not rows:
            continue
        for i, header in enumerate(table.get("columns") or []):
            key = (table.get("keys") or [None] * (i + 1))[i]
            if key == ROW_COLUMN:
                continue
            if all(_empty(row[i]) for row in rows if i < len(row)):
                found.append((table["name"], str(header)))
    return found


def fan_out(store, tables):
    """[(table title, rows, source rows)]: an output with at least twice as many rows as
    all the source tables together, so a join counted rows more than once (a total row
    or two over the sources is not one)."""
    source_rows = sum(entry.get("rows") or 0 for entry in store.catalog()
                      if entry["kind"] == "source")
    return [(table["name"], len(table["rows"]), source_rows) for table in tables
            if source_rows and len(table.get("rows") or []) >= max(2 * source_rows,
                                                                    source_rows + 2)]
