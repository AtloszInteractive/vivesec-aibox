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
- verdict_passed(): a control's query that returned its own "ok" instead of the
  rows breaking the rule passed (X33).
- vacuous(): a passed control whose query read no row of any result table
  checked nothing: it is "not checked", never "passed".
- requested_periods() / period_gap(): the request names a period (an ISO week, a
  month, a quarter) and no source table has a date in it.
- empty_columns(): an output column of the plan with no value in any row.
- rank_gaps(): an output's rank column ("Sorrend") ranks a total row ("Összesen"), or
  its ranks follow no figure column of the table (AK17).
- empty_results(): an output that ranks, breaks down or sums up the data (its title
  says so, and names no exceptions) has no row while the sources have rows (W2: UC10's
  weekly loss ranking with every row filtered out). A list of exceptions ("expired
  certificates", "excluded rows") may rightly be empty and is not judged.
- source_gaps(): the request asks for sources or evidence, and an output column that
  holds them is empty in some rows (UC31: three questions of six without a source).
- fan_out(): an output with at least twice as many rows as all the source tables
  together (a join that multiplied the rows).
- unchanged(): a refinement (R-M9) asks for a correction, and the column it names
  holds the same values as in the result it refines (T08: "the unit was fixed").
- dropped(): a refinement left out a table, a column or a labelled row of the result
  it refines that its message did not name (W5: the corrected penalty came back
  without the contract value and the to-dos); a table it did not name at all is
  restored from the previous result, the rest is reported.

The office agent (office_agent.py) runs them; a failed one makes the result
partial with the check's reason, worded by the report's code (task_report.py).

Stdlib only.
"""
import datetime
import re
import unicodedata

import summary_rows

CHECK_PREFIX = "check_"
ROW_COLUMN = "_row"
SAMPLE_ROWS = 5
MIN_TOKEN = 4           # a column's word shorter than this does not name it in a rule
STEM = 5                # the leading letters a column's word and a rule's word share
PROBE_ROWS = 200        # a larger table's empty rows are all taken as skipped (X33)
PROBE_TEXTS = ("", "-", 0)          # stand-ins for an empty text cell: blank, a dash, zero
PROBE_NUMBERS = (0, -1e15, 1e15)    # and for a number: zero, far below, far above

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


def _tested(store, sql, table, columns, index, types, number, row, rows):
    """Whether the control's query reads the row `number` of the table, whose cell of a
    named column is empty (X33): with a stand-in value in that cell, it returns a row.
    A deviation matrix's unchanged rows rightly have no negotiation question, and a
    query testing the changed rows only leaves them out on purpose: they are not rows
    it skipped. A table with more empty rows than PROBE_ROWS, or a probe the engine
    cannot run, keeps every empty row (the old, stricter reading)."""
    if rows > PROBE_ROWS:
        return True
    for name, i in zip(columns, index):
        if not _empty(row[i]):
            continue
        for value in (PROBE_NUMBERS if types.get(name) == "number" else PROBE_TEXTS):
            try:
                if store.probe(sql, table, name, number, value):
                    return True
            except Exception:  # noqa: BLE001 -- a probe that cannot run proves nothing
                return True
    return False


PASS_WORDS = ("ok", "pass", "passed", "rendben", "megfelel", "megfelelt", "helyes",
              "bestanden", "korrekt", "godkendt", "true")
DIFFERENCE_WORDS = ("difference", "diff", "delta", "eltér", "kulonbseg", "abweich",
                    "differen", "forskel", "afvig")
_VERDICT = (re.compile(r"\b(?:then|else)\s+'([^']*)'"),
            re.compile(r"\biif\s*\(.*?,\s*'([^']*)'\s*,\s*'([^']*)'\s*\)"))


def _computed_difference_aliases(sql):
    """Aliases of result columns computed by an explicit arithmetic SQL expression."""
    import sql_repair

    tokens = sql_repair._tokens(sql or "")
    computed = set()
    for at, token in enumerate(tokens):
        if token[0] != "word" or token[1].lower() != "as":
            continue
        alias_at = at + 1
        while alias_at < len(tokens) and tokens[alias_at][0] in ("ws", "cmt"):
            alias_at += 1
        if alias_at >= len(tokens) or tokens[alias_at][0] not in ("word", "qid"):
            continue
        alias = tokens[alias_at][1].strip('`"[]').casefold()
        depth, start = 0, at - 1
        while start >= 0:
            kind, value = tokens[start]
            if kind == "op" and value == ")":
                depth += 1
            elif kind == "op" and value == "(":
                depth -= 1
            elif depth == 0 and (value == "," or (kind == "word" and value.lower()
                                                   in ("select", "from"))):
                start += 1
                break
            start -= 1
        expression = [item for item in tokens[max(start, 0):at]
                      if item[0] not in ("ws", "cmt")]
        if any(item == ("op", operator) for item in expression
               for operator in ("+", "-", "*", "/", "%")):
            computed.add(alias)
    return computed


def verdict_passed(sql, result):
    """Whether a control's query, against its contract (rows = the rows breaking the
    rule), returned its own verdict, and that verdict is a pass (X33): one column whose
    every value is a pass word ("ok") that the query writes itself, in a CASE (THEN,
    ELSE) or an IIF. The .48 run's "SELECT CASE WHEN <counts agree> THEN 'ok' ELSE
    'fail' END" returned "ok" and failed a complete result. A value read from the data
    ("WHERE status = 'OK'") is no verdict: it is not written in a THEN or ELSE."""
    columns = result.get("columns") or []
    rows = result.get("rows") or []
    if not rows or len(rows) != result.get("row_count", len(rows)):
        return False
    computed = _computed_difference_aliases(sql)
    differences = [index for index, column in enumerate(columns)
                   if any(word in fold(column) for word in DIFFERENCE_WORDS) and
                   fold(column) in computed]
    if differences:
        for index in differences:
            for row in rows:
                value = row[index] if index < len(row) else None
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value != 0:
                    return False
        return True
    if len(columns) != 1:
        return False
    text = fold(sql or "")
    written = set()
    for pattern in _VERDICT:
        for found in pattern.findall(text):
            written.update(word.strip() for word in
                           (found if isinstance(found, tuple) else (found,)))
    values = {fold(row[0]).strip() if isinstance(row[0], str) else None for row in rows}
    return all(value in PASS_WORDS and value in written for value in values)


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
        types = {column["name"]: column.get("type") for column in entry["columns"]}
        empty = [row for number, row in enumerate(table["rows"])
                 if any(_empty(row[i]) for i in index)
                 and _tested(store, control["sql"], entry["name"], columns, index, types,
                             number, row, len(table["rows"]))]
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


# -- a scheduled run's periods (F2, R-M12) ---------------------------------------------

def _fold_aligned(text):
    """fold() character by character, so a position in the folded text is the same
    position in the original (a letter that folds into two, ß, keeps its first)."""
    out = []
    for char in str(text or ""):
        folded = "".join(c for c in unicodedata.normalize("NFKD", char)
                         if not unicodedata.combining(c)).casefold()
        out.append(folded[0] if folded else " ")
    return "".join(out)


def _period_matches(text):
    """[(start, end, kind, year, number, year_span, number_span, named)] of the periods
    requested_periods() finds, with where they stand in the (aligned) text: the
    number's and the year's own span, `named` for a month written as a word."""
    text = _FULL_DATE.sub(lambda match: " " * len(match.group(0)), text)
    years = sorted(set(int(year) for year in re.findall(r"\b(20\d\d)\b", text)))
    only_year = years[0] if len(years) == 1 else None
    found, taken = [], []

    def free(start, end):
        return not any(start < t_end and t_start < end for t_start, t_end in taken)

    def year_before(start):
        match = re.search(r"\b(20\d\d)\.?\s*[-/]?\s*$", text[:start])
        return (int(match.group(1)), match.span(1)) if match else (None, None)

    def add(start, end, kind, year, number, year_span, number_span, named=False):
        if year is None and year_span is None:
            before, span = year_before(start)
            if before is not None:
                year, year_span, start = before, span, span[0]
        if not free(start, end):
            return
        taken.append((start, end))
        found.append((start, end, kind, year if year is not None else only_year, number,
                      year_span, number_span, named))

    for index, pattern in enumerate(_WEEK_PATTERNS):
        for match in pattern.finditer(text):
            spans = [(match.group(i), match.span(i)) for i in range(1, len(match.groups()) + 1)
                     if match.group(i)]
            number, number_span = int(spans[-1][0]), spans[-1][1]
            if not 1 <= number <= 53:
                continue
            if index == 0:
                add(match.start(), match.end(), "week", int(spans[0][0]), number, spans[0][1],
                    number_span)
            else:
                add(match.start(), match.end(), "week", None, number, None, number_span)
    # "2026. 3. negyedév" is a quarter, not March (the month pattern takes "2026. 3")
    numbered = re.search(r"\bq\d+\s*[-–]\s*q?\d+", text) or \
        len(set(re.findall(r"\bq(\d+)\b", text))) >= 3
    for index, pattern in enumerate(_QUARTER_PATTERNS):
        for match in pattern.finditer(text):
            groups = [(match.group(i), match.span(i)) for i in range(1, len(match.groups()) + 1)
                      if match.group(i)]
            number_group = next(item for item in groups if len(item[0]) == 1)
            year_group = next((item for item in groups if len(item[0]) == 4), None)
            if index == 0 and numbered and year_group is None:
                continue
            add(match.start(), match.end(), "quarter",
                int(year_group[0]) if year_group else None, int(number_group[0]),
                year_group[1] if year_group else None, number_group[1])
    for match in _MONTH_NUMBER.finditer(text):
        add(match.start(), match.end(), "month", int(match.group(1)), int(match.group(2)),
            match.span(1), match.span(2))
    for match in re.finditer(r"\b([a-z]+)\b", text):
        word = match.group(1)
        month = next((number for name, number in MONTHS.items()
                      if len(name) >= 5 and word.startswith(name)), None)
        if not month:
            continue
        before = re.search(r"\b(20\d\d)\.?\s*$", text[:match.start()])
        after = re.match(r"\s+(20\d\d)\b", text[match.end():])
        if before:
            add(before.start(1), match.end(), "month", int(before.group(1)), month,
                before.span(1), None, True)
        elif after:
            add(match.start(), match.end() + after.end(), "month", int(after.group(1)), month,
                None, None, True)
    return found


def _ordinal(kind, year, number):
    """A period as a count of its own kind (weeks by their Monday's ordinal / 7)."""
    if kind == "week":
        return datetime.date.fromisocalendar(year, number, 1).toordinal() // 7
    if kind == "month":
        return year * 12 + number - 1
    return year * 4 + number - 1


def _period_of(kind, date):
    if kind == "week":
        iso = date.isocalendar()
        return iso[0], iso[1]
    if kind == "month":
        return date.year, date.month
    return date.year, (date.month - 1) // 3 + 1


def _from_ordinal(kind, value):
    if kind == "week":
        iso = datetime.date.fromordinal(value * 7 + 1).isocalendar()
        return iso[0], iso[1]
    size = 12 if kind == "month" else 4
    return value // size, value % size + 1


def _distance(kind, year, number, created):
    """How many periods the named one lies from the one `created` falls in; a period
    without a year is taken in the year that makes it the nearest."""
    here = _ordinal(kind, *_period_of(kind, created))
    years = [year] if year is not None else [created.isocalendar()[0] if kind == "week"
                                             else created.year]
    if year is None:
        years = [years[0] - 1, years[0], years[0] + 1]
    best = None
    for candidate in years:
        try:
            delta = _ordinal(kind, candidate, number) - here
        except ValueError:
            continue
        if best is None or abs(delta) < abs(best[1]):
            best = (candidate, delta)
    return best


def _full_label(kind, year, number):
    if kind == "week":
        return "%d-W%02d" % (year, number)
    if kind == "month":
        return "%d-%02d" % (year, number)
    return "%d-Q%d" % (year, number)


def shift_periods(text, created, run):
    """(text, shifts): a scheduled run's request, its periods moved by as many weeks,
    months or quarters as the run lies after the day the task was first run, so they
    keep their distance to the run's day ("week 48" asked in week 49 is the last week:
    run in week 51 it is week 50). `created` and `run` are dates in the box's zone.
    A full date (a reference date, a deadline) is left as it is. `shifts`:
    [(from, to)] labels, in the order of the text."""
    text = str(text or "")
    if not text or created is None or run is None:
        return text, []
    folded = _fold_aligned(text)
    edits, shifts = [], []
    for start, end, kind, year, number, year_span, number_span, named in \
            _period_matches(folded):
        found = _distance(kind, year, number, created)
        if found is None:
            continue
        old_year, delta = found
        try:
            new_year, new_number = _from_ordinal(
                kind, _ordinal(kind, *_period_of(kind, run)) + delta)
        except ValueError:
            continue
        if (new_year, new_number) == (old_year, number):
            continue
        shifts.append((_full_label(kind, old_year, number), _full_label(kind, new_year,
                                                                        new_number)))
        if named or number_span is None or (year_span is None and new_year != old_year):
            edits.append((start, end, _full_label(kind, new_year, new_number)))
            continue
        written = folded[number_span[0]:number_span[1]]
        iso_week = folded[max(0, number_span[0] - 1):number_span[0]] == "w"
        width = len(written) if written.startswith("0") or kind == "month" else \
            (2 if iso_week else 1)
        edits.append((number_span[0], number_span[1], str(new_number).zfill(width)))
        if year_span is not None and new_year != old_year:
            edits.append((year_span[0], year_span[1], str(new_year)))
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    return text, shifts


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


_QUANTITY_HEADERS = ("mennyiseg", "quantity", "qty", "menge", "stueckzahl", "antal",
                     "maengde", "pieces")
_UNIT_PRICE_HEADERS = ("egysegar", "unit price", "unitprice", "einzelpreis", "stuckpreis",
                       "stueckpreis", "enhedspris", "stykpris")


def _column_role(header):
    text = fold(header).strip().replace("_", " ")
    plain = text.replace(" ", "")
    if any(stem.replace(" ", "") in plain for stem in _UNIT_PRICE_HEADERS):
        return "price"
    if any(stem in plain for stem in _QUANTITY_HEADERS):
        return "quantity"
    return None


def _quantity_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def quantity_price_gaps(tables):
    """Suspicious rows with a quantity column and unit-price column.

    A positive unit price cannot be paired with quantity zero, and a large value repeated
    in both roles is almost certainly a column-binding error. Small 1 x 1 values are
    legitimate and deliberately allowed.
    """
    found = []
    for table in tables:
        columns = table.get("columns") or []
        keys = table.get("keys") or columns
        quantity = [(i, str(header)) for i, header in enumerate(columns)
                    if _column_role("%s %s" % (
                        header, keys[i] if i < len(keys) else "")) == "quantity"]
        prices = [(i, str(header)) for i, header in enumerate(columns)
                  if _column_role("%s %s" % (
                      header, keys[i] if i < len(keys) else "")) == "price"]
        for qi, qheader in quantity:
            for pi, pheader in prices:
                wrong = 0
                for row in table.get("rows") or ():
                    if qi >= len(row) or pi >= len(row):
                        continue
                    q, price = _quantity_number(row[qi]), _quantity_number(row[pi])
                    if q is None or price is None:
                        continue
                    if price > 0 and (q == 0 or (q == price and q >= 100)):
                        wrong += 1
                if wrong:
                    found.append((table["name"], qheader, pheader, wrong))
    return found


# AK17 (.67, the COM sheet): a rank column ("Sorrend") that follows no figure of its
# table, and the total row ("Összesen") ranked among the rows it adds up. Unambiguous
# headers are always checked; "Sorrend" and its like also mean a plain list order, so
# they count only where the title or the request speaks of a ranking.
RANK_STEMS = ("rang", "rank", "helyezes", "platz", "placering", "plads")
ORDER_HEADERS = ("sorrend", "order", "reihenfolge", "raekkefolge", "rakkefolge", "poz")
RANK_REQUEST = ("rangsor", "ranking", "ranked", "rangliste", "rangfolge", "toplist", "top")
MIN_RANKED = 2
_TOTAL_STRENGTHS = ("strong", "weak")


def _rank_header(header, request_ranks, title_ranks):
    words = _words(header)
    if any(word.startswith(RANK_STEMS) for word in words):
        return True
    return (request_ranks or title_ranks) and any(
        word.startswith(ORDER_HEADERS) for word in words)


def _total_row(row, skip):
    """Whether a row carries a summary label in a text cell ("Összesen", "Total",
    "Végösszeg"): a total row is no item of a ranking."""
    for i, cell in enumerate(row):
        if i in skip or not isinstance(cell, str) or not cell.strip():
            continue
        if summary_rows.label_kind(cell)[0] in _TOTAL_STRENGTHS:
            return True
    return False


def _follows(pairs):
    """Whether the ranks [(value, rank)] follow the values: one rank per value, a rank
    for each different value in the order of the values (either direction)."""
    by_value = {}
    for value, rank in pairs:
        by_value.setdefault(round(value, 6), set()).add(rank)
    if any(len(ranks) > 1 for ranks in by_value.values()):
        return False
    ranks = [next(iter(by_value[value])) for value in sorted(by_value)]
    return all(a < b for a, b in zip(ranks, ranks[1:])) or \
        all(a > b for a, b in zip(ranks, ranks[1:]))


def rank_gaps(request, tables):
    """[(table title, rank column header, "total" | "order")]: an output's rank column
    gives a rank to a total row, or the ranks of the other rows follow none of the
    table's figure columns (a rank is by the value, higher first, a tie shares its
    rank, so no figure column orders the rows the way the ranks say)."""
    request_ranks = any(word.startswith(RANK_REQUEST) for word in _words(request))
    found = []
    for table in tables:
        rows = table.get("rows") or []
        headers = table.get("columns") or []
        keys = table.get("keys") or [None] * len(headers)
        width = max((len(row) for row in rows), default=0)
        title_ranks = _whole_data(table.get("name") or "")
        for i, header in enumerate(headers[:width]):
            if (keys[i] if i < len(keys) else None) == ROW_COLUMN or \
                    not _rank_header(header, request_ranks, title_ranks):
                continue
            cells = [(row, summary_rows._number(row[i]) if i < len(row) else None)
                     for row in rows]
            given = [number for _, number in cells if number is not None]
            filled = [row for row, _ in cells if i < len(row) and not _empty(row[i])]
            if len(given) < MIN_RANKED or len(given) < len(filled) or \
                    any(number != int(number) or number < 1 for number in given):
                continue
            totals = [number for row, number in cells
                      if number is not None and _total_row(row, {i})]
            if totals:
                found.append((table["name"], str(header), "total"))
                continue
            items = [(row, int(number)) for row, number in cells if number is not None]
            if len(items) < MIN_RANKED:
                continue
            candidates = []
            for j in range(width):
                if j == i or (keys[j] if j < len(keys) else None) == ROW_COLUMN or \
                        _rank_header(headers[j], True, True):
                    continue
                pairs = [(summary_rows._number(row[j]), rank) for row, rank in items
                         if j < len(row)]
                if len(pairs) == len(items) and all(value is not None for value, _ in pairs):
                    candidates.append(pairs)
            if candidates and not any(_follows(pairs) for pairs in candidates):
                found.append((table["name"], str(header), "order"))
    return found


# W2: an output that ranks, breaks down or sums up all the data is never empty while
# the sources have rows (UC10: "weekly loss ranking" with every row filtered out). A
# list of exceptions (missing, excluded, deviations, anomalies, expired) may be: there
# may be none. Folded title words, four languages.
WHOLE_STEMS = ("rangsor", "rangsoro", "ranking", "ranked", "rangliste", "rangfolge",
               "rangordn", "toplist", "bontas", "breakdown", "aufschlussel", "aufteilung",
               "opdeling", "fordeling", "osszesit", "summary", "ubersicht", "uebersicht",
               "oversigt", "zusammenfass", "sammenfat")
_TOP = re.compile(r"\btop\s*\d+\b")
EXCEPTION_STEMS = (
    "hiany", "kihagy", "kimarad", "kimaradt", "kizar", "elter", "anomal", "vizsgal", "hibas",
    "hiba", "ellentmond", "kedvezo", "lejart", "kesedel", "keses", "figyelmeztet", "riaszt",
    "ketes", "missing", "skipped", "exclu", "deviat", "discrepan", "exception", "error",
    "invalid", "expired", "overdue", "conflict", "flag", "warning", "fehl", "ausgeschlossen",
    "abweich", "ausnahm", "abgelaufen", "uberfall", "mangl", "udelad", "ekskluder", "afvig",
    "undtag", "fejl", "udlob", "advarsel")


def _whole_data(title):
    """Whether an output's title names a ranking, a breakdown or a summary of the data,
    and no list of exceptions."""
    words = _words(title)
    if any(stem in word for word in words for stem in EXCEPTION_STEMS):
        return False
    return bool(_TOP.search(" ".join(words))) or \
        any(word.startswith(stem) or stem in word for word in words for stem in WHOLE_STEMS)


def _source_rows(store, skip):
    """The rows of the source tables, without the engine's own (skip: the task's
    parameters and the document rules, which hold no data of the request)."""
    return sum(entry.get("rows") or 0 for entry in store.catalog()
               if entry["kind"] == "source" and entry["name"] not in skip)


def empty_results(store, tables, skip=()):
    """[table title]: an output of the plan that ranks, breaks down or sums up the data
    (its title says so) has no row, while the source tables have rows: every row was
    filtered out on the way, the result the request asks for is missing (W2)."""
    source_rows = _source_rows(store, skip)
    if not source_rows:
        return []
    return [table["name"] for table in tables
            if not table.get("rows") and _whole_data(table.get("name") or "")]


def fan_out(store, tables, skip=()):
    """[(table title, rows, source rows)]: an output with at least twice as many rows as
    all the source tables together, so a join counted rows more than once (a total row
    or two over the sources is not one). With no source table but the engine's own
    (skip), the rows come from the documents' text, not from a join: nothing to judge
    (UC04: a four-row matrix 'twice the sources', the two task parameters)."""
    source_rows = _source_rows(store, skip)
    out = []
    for table in tables:
        rows = len(table.get("rows") or [])
        if not source_rows or rows < max(2 * source_rows, source_rows + 2):
            continue
        spread = _unpivoted(store, table, skip)
        if spread and rows <= spread * source_rows:
            continue
        out.append((table["name"], rows, source_rows))
    return out


def _unpivoted(store, table, skip):
    """AJ8 (.64, consulting hours per clinic and day): the number of a source table's
    column headers one output column holds as its values ("Hétfő" .. "Péntek" of a
    register with a column per day): the wide table turned into a row per column,
    which multiplies its rows by design; 0 when no column does."""
    headers = []
    for entry in store.catalog():
        if entry["kind"] != "source" or entry["name"] in skip:
            continue
        headers.append({fold((column.get("original") or "").strip() or column["name"])
                        for column in entry.get("columns") or []})
    best = 0
    rows = table.get("rows") or []
    for index in range(max((len(row) for row in rows), default=0)):
        values = {fold(row[index]) for row in rows
                  if index < len(row) and isinstance(row[index], str) and row[index].strip()}
        if len(values) < 2:
            continue
        if any(values <= names for names in headers):
            best = max(best, len(values))
    return best


# A source or evidence the request asks for (UC31: "assign a source to every question");
# a column of what is missing or a note is empty where there is nothing to say.
SOURCE_STEMS = ("forras", "source", "quelle", "kilde", "bizonyitek", "evidence", "nachweis",
                "beleg", "bevis")
NOT_SOURCE = ("hiany", "missing", "fehl", "mangl", "megjegyz", "note", "comment", "bemerk",
              "anmerk", "remark")


def _names_source(words):
    return any(word.startswith(stem) for word in words for stem in SOURCE_STEMS)


# 39/1 (UC14 .56): "(nincs forrás)" written by the query names no source either
NO_SOURCE = ("nincs", "none", "no source", "not found", "n a", "na", "keine", "ingen",
             "nem talalhato", "ismeretlen", "unknown", "nicht", "ikke")


def _no_source(value):
    if _empty(value):
        return True
    if not isinstance(value, str):
        return False
    text = " ".join(_words(value))
    return not text or text in NO_SOURCE or text.startswith(
        tuple(stem + " " for stem in NO_SOURCE))


def source_gaps(request, tables):
    """[(table title, column header, empty rows, rows)]: the request asks for sources or
    evidence, and an output column of the plan that holds them is empty in some of its
    rows (empty in every row is empty_columns())."""
    if not _names_source(_words(request)):
        return []
    found = []
    for table in tables:
        rows = table.get("rows") or []
        keys = table.get("keys") or [None] * len(table.get("columns") or [])
        for i, header in enumerate(table.get("columns") or []):
            key = keys[i] if i < len(keys) else None
            if key == ROW_COLUMN:
                continue
            words = _words(header) + _words(key or "")
            if not _names_source(words) or \
                    any(stem in word for word in words for stem in NOT_SOURCE):
                continue
            empty = sum(1 for row in rows if i < len(row) and _no_source(row[i]))
            if 0 < empty < len(rows):
                found.append((table["name"], str(header), empty, len(rows)))
    return found


# X24: a control of the plan that only checks the order of an output's rows (a ranking
# sorted by loss) is about how the result is shown, not what it holds: when it still
# fails after the review, the result is not partial for it. A rule that also compares
# figures, counts or contents is not one. Folded stems, four languages.
ORDER_STEMS = ("sorrend", "csokken", "novekv", "rendez", "sorba", "descend", "ascend", "sorted",
               "sorting", "order", "absteig", "aufsteig", "sortier", "reihenfolg", "faldende",
               "stigende", "sorter", "raekkefolg", "rakkefolg")
CONTENT_STEMS = ("osszeg", "megegyez", "egyenl", "egyez", "szam", "tartalmaz", "szerepel",
                 "hiany", "kimarad", "feltetel", "teljesul", "sum", "total", "equal", "match",
                 "count", "contain", "missing", "include", "condition", "summe", "gleich",
                 "anzahl", "enthalt", "fehl", "bedingung", "lig", "antal", "indehold", "mangl",
                 "betingelse")
_IDENTIFIER = re.compile(r"\w*_\w*")


def order_only(rule):
    """Whether a control's rule only checks the order of rows (X24); a table or column
    name in it (weekly_loss_ranking, troubleshooting_order) is not a word of the rule."""
    words = _words(_IDENTIFIER.sub(" ", str(rule or "")))
    return any(stem in word for word in words for stem in ORDER_STEMS) and \
        not any(word.startswith(stem) for word in words for stem in CONTENT_STEMS)


# -- a refinement (R-M9) --------------------------------------------------------------------

# The refining message asks to correct something (T08: "fix the unit"); a request to
# sort, filter or add is not checked here.
_FIX = re.compile(r"\b(?:javit\w*|korrig\w*|helyesbit\w*|modosit\w*|csereld|valtsd at|"
                  r"szamold at|alakitsd at|fix|fixe|fixes|fixed|fixing|correct\w*|convert\w*|"
                  r"replace\w*|"
                  r"recalculat\w*|berichtig\w*|ersetz\w*|umrechn\w*|umwandl\w*|ret|rett\w*|"
                  r"aendr\w*|erstat\w*|konverter\w*|omregn\w*)\b")


def wants_fix(message):
    return bool(_FIX.search(fold(message)))


def _value(value):
    if _empty(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _columns(tables):
    """{(table title, key or header): (header, [values], format)} of a result's tables."""
    out = {}
    for table in tables or ():
        headers = list(table.get("columns") or [])
        keys = list(table.get("keys") or headers)
        formats = table.get("formats") or [None] * len(headers)
        rows = table.get("rows") or []
        for i, header in enumerate(headers):
            key = keys[i] if i < len(keys) else header
            if key == ROW_COLUMN:
                continue
            out[(str(table.get("name") or ""), str(key))] = (
                str(header), [_value(row[i]) if i < len(row) else "" for row in rows],
                formats[i] if i < len(formats) else None)
    return out


def _changed(before, after):
    """Whether a column holds a value it did not hold before (counted with its repeats),
    or its header or format changed; rows kept, dropped or reordered are no change of its
    values."""
    if before[0] != after[0] or before[2] != after[2]:
        return True
    left = {}
    for value in before[1]:
        left[value] = left.get(value, 0) + 1
    for value in after[1]:
        if not left.get(value):
            return True
        left[value] -= 1
    return False


def unchanged(message, before, after):
    """A refinement that asks for a correction, compared with the result it refines:
    [(table title, column header)] of the columns the message names (in the previous
    result) none of whose values changed; when it names none, [] if any value of the
    result changed, else [(None, None)]: nothing the correction could be seen in. []
    when the message asks for no correction or there is no previous result."""
    if not before or not wants_fix(message):
        return []
    words = _words(message)
    old, new = _columns(before), _columns(after)
    by_key = {}
    for (title, key), column in new.items():
        by_key.setdefault(key, []).append(column)
        by_key.setdefault(fold(column[0]), []).append(column)

    def counterpart(title, key, header):
        if (title, key) in new:
            return new[(title, key)]
        found = by_key.get(key) or by_key.get(fold(header)) or []
        return found[0] if len(found) == 1 else None

    named = [(title, key) for (title, key), column in old.items()
             if _subject((key, column[0]), words)]
    if named:
        found = []
        for title, key in named:
            twin = counterpart(title, key, old[(title, key)][0])
            if twin is not None and not _changed(old[(title, key)], twin):
                found.append((title, old[(title, key)][0]))
        return found
    for (title, key), column in old.items():
        twin = counterpart(title, key, column[0])
        if twin is None or _changed(column, twin):
            return []
    return [(None, None)]


# -- what a refinement keeps (W5) -------------------------------------------------------------

# The refining message leaves something out on purpose ("leave out the penalty"): what it
# names may go, whatever it is.
_OMIT = re.compile(r"\b(?:hagyd ki|hagyja ki|hagyjuk ki|nelkul|torold|torolje|torles|vedd ki|"
                   r"vegye ki|elhagy\w*|kihagy\w*|remove\w*|omit\w*|without|drop\w*|delete\w*|"
                   r"leave out|exclude\w*|weglass\w*|entfern\w*|ohne|loesch\w*|losch\w*|"
                   r"ausschliess\w*|udelad\w*|uden|fjern\w*|slet\w*)\b")
# It narrows the result to some of it ("show only the penalty", "filter", "shorten"):
# nothing is looked for, unless it also asks to change something ("only fix the unit"
# keeps the rest).
_NARROW = re.compile(r"\b(?:csak|kizarolag|only|nur|ausschliesslich|kun|udelukkende|"
                     r"szur\w*|filter\w*|filtr\w*|rovidit\w*|roviden|roviditve|shorten\w*|"
                     r"kuerz\w*|kurz\w*|forkort\w*|top)\b")
_CHANGE = re.compile(r"\b(?:ird at|irja at|irjad at|valtoztas\w*|valtoztat\w*|cserel\w*|"
                     r"change\w*|veraender\w*|verander\w*|aender\w*|skift\w*|\u00e6ndr\w*|"
                     r"rewrite\w*|update\w*|frissit\w*)\b")
MAX_LABELLED_ROWS = 50      # a longer table is a list a refinement may filter: rows not looked at


def lost_sections(message, before, after):
    """W5: the parts of a written result (prose_task: [{heading, text}]) its refinement
    lost though the message does not name them at all: [index in `before`]. A part is
    kept when a heading of the new text shares a word with its heading; a message
    narrowing the result without asking for a change keeps nothing back."""
    if not before or narrows(message):
        return []
    words = _words(message)
    omit = omits(message)
    headings = [word for section in after or () for word in _words(section.get("heading"))]
    lost = []
    for index, section in enumerate(before):
        heading = str(section.get("heading") or "")
        if not _tokens(heading) or not str(section.get("text") or "").strip():
            continue
        if _mention(heading, words, omit) or _subject((heading,), headings):
            continue
        lost.append(index)
    return lost


def omits(message):
    return bool(_OMIT.search(fold(message)))


def narrows(message):
    folded = fold(message)
    return bool(_NARROW.search(folded)) and not wants_fix(message) and \
        not _CHANGE.search(folded)


def _tokens(name):
    return [token for token in _words(name)
            if len(token) >= MIN_TOKEN and token not in _GENERIC and not token.isdigit()]


def _mention(name, words, omit=False):
    """How the message names a title, a column or a row label: "full" (every significant
    word of it; any of them when the message asks to leave something out), "partial"
    (some), None."""
    tokens = _tokens(name)
    if not tokens:
        return None
    hits = [any(word.startswith(token[:STEM]) for word in words) for token in tokens]
    if all(hits) or (omit and any(hits)):
        return "full"
    return "partial" if any(hits) else None


def _numeric(value):
    if isinstance(value, (int, float)):
        return True
    return bool(re.fullmatch(r"[\s\d.,%+\-\u2212]+", str(value)))


def _label_column(table):
    """The index of the column naming the rows of a short table (every value a distinct
    text), else None."""
    rows = table.get("rows") or []
    if not 2 <= len(rows) <= MAX_LABELLED_ROWS:
        return None
    keys = list(table.get("keys") or table.get("columns") or [])
    for index in range(len(table.get("columns") or [])):
        if index < len(keys) and keys[index] == ROW_COLUMN:
            continue
        values = [row[index] if index < len(row) else None for row in rows]
        if any(_empty(value) or _numeric(value) for value in values):
            continue
        folded = [" ".join(_words(value)) for value in values]
        if all(folded) and len(set(folded)) == len(folded):
            return index
    return None


def _headers(table):
    keys = list(table.get("keys") or table.get("columns") or [])
    headers = list(table.get("columns") or [])
    return [(str(keys[i]) if i < len(keys) else str(header), str(header))
            for i, header in enumerate(headers)
            if not (i < len(keys) and keys[i] == ROW_COLUMN)]


def _has_column(table, key, header):
    columns = _headers(table)
    if any(key == other_key or fold(header) == fold(other) for other_key, other in columns):
        return True
    words = [word for other_key, other in columns for word in _words(other) + _words(other_key)]
    return bool(_tokens(header)) and _subject((header,), words)


def _counterpart(table, after, taken):
    """The table of the refined result that stands for `table` of the previous one: the
    same title, else a title sharing a word, else most of its columns; None."""
    title = fold(table.get("name"))
    free = [(index, other) for index, other in enumerate(after) if index not in taken]
    for index, other in free:
        if fold(other.get("name")) == title:
            return index
    for index, other in free:
        if _tokens(table.get("name")) and _subject((table.get("name"),),
                                                    _words(other.get("name"))):
            return index
    columns = _headers(table)
    for index, other in free:
        kept = sum(1 for key, header in columns if _has_column(other, key, header))
        if columns and kept * 2 >= len(columns) and kept:
            return index
    return None


def dropped(message, before, after):
    """W5: what of the result a refinement refines is missing from the new one, though the
    refining message did not name it: [{"table": title, "column": header or None,
    "rows": [labels] or None, "restore": the previous table or None}]. A table the
    message does not name at all is restored (`restore`); one it names in part (a column,
    a row, a word of its title), a column or a labelled row of a kept table is reported.
    What the message names (to change it or to leave it out) may go; a message narrowing
    the result ("only", "filter", "shorten") without asking for a change is not looked at.
    [] without a previous result or a table of the new one."""
    if not before or not after or narrows(message):
        return []
    words = _words(message)
    omit = omits(message)
    found, taken = [], set()
    for table in before:
        if table.get("working") or not table.get("rows"):
            continue
        title = str(table.get("name") or "")
        if _mention(title, words, omit) == "full":
            continue
        index = _counterpart(table, after, taken)
        labels_at = _label_column(table)
        labels = [str(row[labels_at]) for row in table["rows"]] if labels_at is not None \
            else []
        if index is None:
            named = _mention(title, words, omit) or any(
                _mention(header, words, omit) for _, header in _headers(table)) or any(
                _mention(label, words, omit) for label in labels)
            found.append({"table": title, "column": None, "rows": None,
                          "restore": None if named else table})
            continue
        taken.add(index)
        twin = after[index]
        for key, header in _headers(table):
            if _mention(header, words, omit) != "full" and not _has_column(twin, key, header):
                found.append({"table": title, "column": header, "rows": None,
                              "restore": None})
        if labels:
            cells = [word for row in twin.get("rows") or [] for value in row
                     if isinstance(value, str) for word in _words(value)]
            cells_folded = {" ".join(_words(value)) for row in twin.get("rows") or []
                            for value in row if isinstance(value, str)}
            lost = [label for label in labels
                    if _mention(label, words, omit) != "full"
                    and " ".join(_words(label)) not in cells_folded
                    and not (_tokens(label) and _subject((label,), cells))]
            if lost:
                found.append({"table": title, "column": None, "rows": lost, "restore": None})
    return found
