"""Questions over the rows of imported structured records (52/10, AJ10).

"Melyik karbantartó javítása után tér vissza ugyanaz a hiba 7 napon belül?" and
"Melyik beszállító szerepel több gyártósoron?" over 120 fault tickets imported
into the Matrix (a structured source, E28) were answered wrong: the trap was
named, or "there is none". The import makes a person-centred graph of the rows
(the maintainer a person, the machine, the supplier and the lot identifiers held
by them; a fault code or a downtime may be no entity at all), so a time window
between two tickets of one machine and fault, or the machines of one supplier,
cannot be read off it; asked by name, the graph only listed the rows.

Here such a question is computed on the rows themselves, as the Office task
computes it on a CSV: every visible record of the register (graph
/query/records, the caller's scope and both access rules applied there, each
row's path checked here again) is loaded into the table engine
(tablestore.py), one row per record, `_row` numbering them; the model writes
ONE read-only SELECT (grouping, COUNT(DISTINCT), a self-join for a time window
...), asked again with the engine's error (at most MAX_TRIES calls) or, once,
when it returned nothing. The result is the first context: computed over every
record, with the records each result row rests on; those records follow, one
context each, verbatim, so the answer cites them. A query that cannot be made
to run gives a note instead: the answer must not state a count or a "none" as
complete.

53/2 (AK7): "Melyik beszállító alkatrésze hibázik több soron?" came back with the right
suppliers but 7-15 times their tickets (Fertő 296 of 120 tickets in all) and a downtime
of tickets x 10: a join repeated each ticket once per row it matched, and a quantity no
column holds was made from a count. Every result is now held to the records: a count
(COUNT without DISTINCT) above the records of the tables or of the records its row
rests on, a SUM above its column's total over the same records, or a count or sum
multiplied by a constant is asked again once with what is wrong; a figure still so is
left out of the result, and the answer is told not to state it.

The model never writes into the tables and sees only what the caller may see.

A register of 200000 records takes seconds to fetch and load, so the rows and the
loaded tables are kept (Cache): the rows under the graph's revision of them and
the exact request (the caller's scope and access in it), the tables also under
the records this caller's own check let through on this question; a question
works on its own copy of them (TableStore.clone), so nothing of one shows in
another. A write in the graph gives a new revision and the rows are read again.
Stdlib only.
"""
import collections
import hashlib
import json
import re
import threading
import unicodedata

import group_checks
import gpu_gate
import sql_repair
import tablestore

ORIGIN = "record-table"
MAX_ROWS = 200000
DEFAULT_MAX_ROWS = MAX_ROWS
DEFAULT_CACHE = 4
MAX_CACHE = 32
MAX_SOURCES = 4
MAX_LISTED_SOURCES = 6
MAX_LISTED_COLUMNS = 30
MAX_TRIES = 3
SAMPLE_ROWS = 3
MAX_RESULT_LISTED = 50
MAX_IDS_PER_ROW = 12
MAX_CITED = 30
ROWS_COLUMN = "record_rows"
NUM_PREDICT = 900
SQL_TIMEOUT = 15.0
MAX_SQL_TIMEOUT = 120.0
# Above this many records a self-join for "follows within N days" runs for
# minutes (each record paired with every other of its group): the prompt asks
# for a window function instead.
LARGE_TABLE_ROWS = 20000

PAIRING_JOIN = (
    "- records that follow or repeat each other: join the table to itself (FROM t a JOIN t b "
    "ON a._row <> b._row AND ...), pair the records the question pairs (the same thing, the "
    "same code ...), keep b after a, and for \"within N days\" days_between(a.date, b.date) "
    "BETWEEN 0 AND N (a gap of N+1 days is outside); a value the question attributes to the "
    "first event (who did it, what it was) comes from a, one attributed to the later one "
    "from b;\n")
PAIRING_WINDOW = (
    "- records that follow or repeat each other: the tables are large, so never join a table "
    "to itself; take each record's next one with a window function over the records the "
    "question pairs (the same thing, the same code ...): WITH s AS (SELECT *, LEAD(_row) "
    "OVER w AS next_row, LEAD(date) OVER w AS next_date FROM t WINDOW w AS (PARTITION BY "
    "thing, code ORDER BY date, _row)) SELECT ... FROM s WHERE next_row IS NOT NULL, and for "
    "\"within N days\" days_between(date, next_date) BETWEEN 0 AND N (a gap of N+1 days is "
    "outside); a value the question attributes to the first event (who did it, what it was) "
    "comes from the record itself, one attributed to the later one from LEAD(column) OVER w; "
    "the records of a pair: _row || ',' || next_row;\n")

PROMPT = (
    "You answer a question about a register of records by writing ONE SQLite query. The "
    "tables below hold EVERY record of the register the user may see, one row per record "
    "(not a sample); `_row` numbers the records.\n"
    "The query computes the whole answer:\n"
    "- grouping and counting: GROUP BY, COUNT(*), COUNT(DISTINCT column), SUM, HAVING (\"which "
    "X appears with more than one Y\" = GROUP BY X HAVING COUNT(DISTINCT Y) > 1);\n"
    "- when the question asks which X has the same identifier Y on more than one Z, group "
    "by X and Y (one row per identifier), and test COUNT(DISTINCT Z) > 1; do not merge "
    "the identifiers of X into one result row;\n"
    "{pairing}"
    "- a record with an empty value stays out of a grouping or pairing by that column "
    "(column IS NOT NULL AND column <> ''), never out of a count or sum by another "
    "column;\n"
    "- every record is counted and summed once: a JOIN repeats a record once for each row "
    "it matches, so over a join count COUNT(DISTINCT a._row) and sum over the distinct "
    "records (a subquery), and decide with EXISTS or IN rather than joining another table "
    "only to filter;\n"
    "- a quantity no column holds (a downtime, a cost, a duration) is never made from a "
    "count or a constant: leave it out;\n"
    "- where the records of a result row share an identifier (a lot, a batch, a serial), "
    "add it (group_concat(DISTINCT lot)), so a common one shows;\n"
    "- a unit the question names that no column is, but that the values of a column hold "
    "(a line in a machine code 'Line 2 / M04', a year in a date), is taken from those "
    "values (substr, instr, strftime), never replaced by the whole column: two machines of "
    "one line are one line;\n"
    "- values are compared exactly as written: two different spellings are two different "
    "values, never one;\n"
    "- return every row that meets the question (not only the first, unless it asks for the "
    "most or the least), with the values that show why (counts, dates, days), ordered;\n"
    "- add the column " + ROWS_COLUMN + ": the `_row` of every record a result row rests on, "
    "comma-separated (a pair: a._row || ',' || b._row; with GROUP BY: "
    "group_concat(DISTINCT a._row || ',' || b._row) or group_concat(_row)).\n"
    "SQLite only: one SELECT or WITH ... SELECT, reading only the tables listed. Functions "
    "besides SQLite's: {functions}\n"
    'Reply with JSON only: {"sql": "<the query>", "computes": "<one short English sentence: '
    'what the result rows are>"}')

TOOL_LINE = (
    "- records {{source?, question}}: computes the answer over EVERY row of an imported "
    "register: {sources}. Use it for any question about these records that counts, groups, "
    "compares or ranks them, or looks for records that repeat, follow each other within a "
    "period, or share or differ in a value (how many, who or what most often, which X has "
    "more than one Y, which ... happens again within N days); source: the register's name; "
    "question: the request as a standalone question in the user's language, in its own "
    "words (add no reading of your own). For these "
    "records it is the tool, not count, sequence or find_pattern.\n")


def _fold(text):
    folded = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


def enabled(raw):
    """Only "off" switches the table route off."""
    return (raw or "on").strip().lower() != "off"


def max_rows(raw):
    try:
        value = int(str(raw or "").strip())
    except ValueError:
        return DEFAULT_MAX_ROWS
    return max(1, min(value, MAX_ROWS))


def cache_size(raw):
    """How many requests' rows (and as many loaded tables) are kept; 0 keeps none.
    Unset or invalid: DEFAULT_CACHE."""
    try:
        value = int(str(raw if raw is not None else "").strip())
    except ValueError:
        return DEFAULT_CACHE
    return max(0, min(value, MAX_CACHE))


def sql_timeout(raw):
    """Seconds one query may run; unset or invalid: SQL_TIMEOUT."""
    try:
        value = float(str(raw or "").strip())
    except ValueError:
        return SQL_TIMEOUT
    if value != value:
        return SQL_TIMEOUT
    return max(1.0, min(value, MAX_SQL_TIMEOUT))


def visible_sources(res, visible):
    """The sources of a /query/records answer (rows: false) with a folder the
    caller may see (`visible(path)`), each with the answer's `revision` (None:
    its rows are read again on every question)."""
    revision = (res or {}).get("revision")
    return [dict(s, revision=revision) for s in (res or {}).get("sources") or []
            if any(visible(f) for f in s.get("folders") or [])]


class Cache:
    """The rows of the last /query/records requests and the tables loaded of them.

    rows(request, revision, fetch): the answer of `request` (the whole body: the
    caller's scope and access are in it), kept while the graph's revision of the
    data is `revision`; a None revision is never kept. The loaded tables are kept
    under those rows and the records the caller's own check let through, so a
    question never sees a row its check hides. Thread-safe."""

    def __init__(self, size=DEFAULT_CACHE):
        self.size = max(0, min(int(size), MAX_CACHE))
        self._lock = threading.Lock()
        self._rows = collections.OrderedDict()    # request -> (revision, answer)
        self._tables = collections.OrderedDict()  # (sources, visible rows) -> _Loaded
        self.hits = self.misses = 0

    def rows(self, request, revision, fetch):
        if not self.size or revision is None:
            return fetch()
        key = json.dumps(request, sort_keys=True, default=str)
        with self._lock:
            kept = self._rows.get(key)
            if kept is not None and kept[0] == revision:
                self._rows.move_to_end(key)
                self.hits += 1
                return kept[1]
            self.misses += 1
        res = fetch()
        with self._lock:
            if res.get("revision") is not None:
                self._rows[key] = (res["revision"], res)
                self._rows.move_to_end(key)
            else:
                self._rows.pop(key, None)
            while len(self._rows) > self.size:
                self._rows.popitem(last=False)
        return res

    def table(self, key, build):
        """The tables loaded under `key`, built once; the caller clones them."""
        with self._lock:
            kept = self._tables.get(key)
            if kept is not None:
                self._tables.move_to_end(key)
                return kept
        built = build()
        with self._lock:
            self._tables[key] = built
            self._tables.move_to_end(key)
            while len(self._tables) > self.size:
                self._tables.popitem(last=False)
        return built


def planner_line(sources):
    """The planner's line for the table tool; "" when no register is visible."""
    if not sources:
        return ""
    listed = []
    for s in sources[:MAX_LISTED_SOURCES]:
        cols = list(s.get("columns") or [])
        more = len(cols) - MAX_LISTED_COLUMNS
        listed.append('"%s" (%d records; columns: %s%s)' % (
            s.get("title") or s.get("id"), int(s.get("count") or 0),
            ", ".join(cols[:MAX_LISTED_COLUMNS]), " ..." if more > 0 else ""))
    if len(sources) > MAX_LISTED_SOURCES:
        listed.append("and %d more" % (len(sources) - MAX_LISTED_SOURCES))
    return TOOL_LINE.format(sources="; ".join(listed))


def pick(sources, wanted):
    """The sources a call is about: the one its name or id matches, else all
    (at most MAX_SOURCES)."""
    key = _fold(wanted)
    if key:
        for s in sources:
            if key in (_fold(s.get("id")), _fold(s.get("title"))):
                return [s]
        close = [s for s in sources if key in _fold(s.get("title")) or
                 _fold(s.get("title")) and _fold(s.get("title")) in key]
        if len(close) == 1:
            return close
    return list(sources[:MAX_SOURCES])


def parse_reply(text):
    """(sql, computes) of the model's reply; ("", "") when it holds no query."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    start, end = text.find("{"), text.rfind("}")
    data = None
    if 0 <= start < end:
        try:
            data = json.loads(text[start:end + 1])
        except ValueError:
            data = None
    if isinstance(data, dict) and isinstance(data.get("sql"), str):
        computes = data.get("computes")
        return data["sql"].strip(), computes.strip()[:300] if isinstance(computes, str) else ""
    found = re.search(r"(?is)\b(with|select)\b.*", text)
    return (found.group(0).strip().rstrip(";"), "") if found else ("", "")


def _row_numbers(value):
    return [int(n) for n in re.findall(r"\d+", str(value or ""))]


def _key(row, source):
    columns = source.get("columns") or []
    keys = [columns.index(c) for c in source.get("key_columns") or [] if c in columns]
    values = [row["values"][k] for k in keys if row["values"][k]]
    return "|".join(values) or row.get("title") or row.get("record", "")


def _row_text(columns, values):
    return "; ".join("%s: %s" % (c, v) for c, v in zip(columns, values) if str(v).strip())


def _shown(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


class _Loaded:
    def __init__(self, timeout=SQL_TIMEOUT, store=None):
        self.store = store or tablestore.TableStore(sql_timeout=timeout)
        self.records = {}  # (table, _row) -> (source, row)
        self.by_row = {}   # _row -> [(table, source, row)], for a result naming no table
        self.tables = []
        # every source it was loaded of: kept alive while it is cached (its key holds
        # their id())
        self.sources = []

    def copy(self):
        """These tables in a store of their own (the records, never written, shared)."""
        other = _Loaded(store=self.store.clone())
        other.records, other.by_row, other.tables = self.records, self.by_row, self.tables
        other.sources = self.sources
        return other


def _load(sources, visible, timeout=SQL_TIMEOUT, cache=None):
    shown, digest = [], hashlib.sha256()
    keep = cache is not None and cache.size > 0
    for source in sources:
        rows = source.get("rows") or []
        kept = [n for n, r in enumerate(rows) if visible(r.get("path") or "")]
        shown.append((source, [rows[n] for n in kept]))
        if keep:
            digest.update(("%d:%d:%s;" % (id(source), len(rows), ",".join(map(str, kept))))
                          .encode())
    if not keep:
        return _fill(_Loaded(timeout), shown)
    return cache.table((timeout, digest.hexdigest()),
                       lambda: _fill(_Loaded(timeout), shown)).copy()


def _fill(loaded, shown):
    for source, rows in shown:
        loaded.sources.append(source)
        if not rows or not source.get("columns"):
            continue
        entry = loaded.store.load(source.get("id") or source.get("title") or "records",
                                  source["columns"], [r["values"] for r in rows],
                                  source={"file": source.get("title") or source.get("id")},
                                  row_numbers=range(1, len(rows) + 1),
                                  as_text=tuple(source.get("key_columns") or ()))
        loaded.tables.append((entry["name"], source, len(rows)))
        for n, row in enumerate(rows, 1):
            loaded.records[(entry["name"], n)] = (source, row)
            loaded.by_row.setdefault(n, []).append((entry["name"], source, row))
    return loaded


def _ask(model, system, user):
    try:
        return model(system, user) or ""
    except Exception as e:  # noqa: BLE001 -- a failed call is one failed try
        return "MODEL ERROR: %s" % type(e).__name__


def _out_of_time():
    """54/1 (AL1): the shared budget of the question (gpu_gate.within) has no room for
    another call."""
    left = gpu_gate.remaining()
    return left is not None and left < gpu_gate.MIN_CALL_SECONDS


def _run_sql(store, sql):
    try:
        return store.query(sql), None, sql
    except tablestore.TableError as error:
        fixed = sql_repair.repair(sql)
        if fixed:
            try:
                return store.query(fixed[0]), None, fixed[0]
            except tablestore.TableError:
                pass
        return None, str(error), sql


_AGGREGATE = re.compile(r"(?is)\b(count|sum|total)\s*\(\s*(distinct\b)?((?:[^()]|\([^()]*\))*)\)")
# 54/1: a wrapper that keeps the aggregate's size: ROUND(SUM(x), 1), COALESCE(SUM(x), 0)
_WRAP_BEFORE = re.compile(r"(?is)\b(?:round|abs|coalesce|ifnull)\s*\(\s*$")
_WRAP_AFTER = re.compile(r"(?s)\s*(?:,\s*-?\d+(?:\.\d+)?\s*)?\)")
_QUALIFIER = re.compile(r'(?<![\w."])(?:\w+)\s*\.\s*(?=["`\[]?[^\W\d]\w*)')
_ALIAS = re.compile(r'(?is)\s*(?:as\s+)?["`\[]?([^\W\d]\w*)["`\]]?\s*(?=,|\bfrom\b|$)')
_TIMES_AFTER = re.compile(r"(?s)\s*\*\s*(\d+(?:\.\d+)?)")
_TIMES_BEFORE = re.compile(r"(?s)(\d+(?:\.\d+)?)\s*\*\s*$")
_COLUMN_ARG = re.compile(r'(?s)^\s*(?:\w+\s*\.\s*)?["`\[]?(\w+)["`\]]?\s*$')
_ITEM_START = re.compile(r"(?is)(?:,|\bselect|\bselect\s+distinct|\ball)\s*$")
# a share (x 100) or a cast to a decimal (x 1.0) is no quantity of its own
_NEUTRAL_FACTORS = {1.0, 100.0}
_TOLERANCE = 0.005


def _aggregates(sql, columns):
    """[{column, kind, arg}] of the result columns the query makes with an aggregate as
    a select item of its own: kind "count" (COUNT without DISTINCT), "sum" (SUM or TOTAL
    of one column or, 54/1, of an expression of one table's columns such as SUM(a * b),
    `arg`; `expression` True then) or "scaled" (a count multiplied by a constant: a
    quantity no column holds). A wrapper that keeps the size (ROUND, ABS, COALESCE,
    IFNULL) is looked through; an aggregate inside a larger expression (a ratio, a HAVING)
    is none."""
    sql = sql or ""
    out, seen = [], set()
    for match in _AGGREGATE.finditer(sql):
        function, distinct, arg = match.group(1).lower(), match.group(2), match.group(3)
        start, end, factor = match.start(), match.end(), None
        wrapped = _WRAP_BEFORE.search(sql[:start])
        if wrapped:
            closed = _WRAP_AFTER.match(sql, end)
            if not closed:
                continue
            start, end = wrapped.start(), closed.end()
        times = _TIMES_AFTER.match(sql, end)
        before = _TIMES_BEFORE.search(sql[:start])
        if times:
            factor, end = float(times.group(1)), times.end()
        elif before:
            factor, start = float(before.group(1)), before.start()
        if not _ITEM_START.search(sql[:start]):
            continue
        alias = _ALIAS.match(sql, end)
        if alias:
            column = tablestore.clean_name(alias.group(1))
        elif re.match(r"(?is)\s*(?:,|\bfrom\b|$)", sql[end:]):
            # no alias: SQLite names the column by the expression as written
            column = tablestore.clean_name(sql[start:end])
        else:
            continue
        if column not in columns or column in seen or column == ROWS_COLUMN:
            continue
        if factor is not None:
            if function == "count" and factor not in _NEUTRAL_FACTORS:
                seen.add(column)
                out.append({"column": column, "kind": "scaled", "factor": factor})
            continue
        if distinct:
            continue
        if function == "count":
            seen.add(column)
            out.append({"column": column, "kind": "count"})
        else:
            found = _COLUMN_ARG.match(arg or "")
            if found:
                seen.add(column)
                out.append({"column": column, "kind": "sum", "arg": found.group(1)})
            elif (arg or "").strip() and ";" not in arg and not re.search(
                    r"(?i)\bselect\b", arg) and len(set(re.findall(
                        r"(?<![\w.])([^\W\d]\w*)\s*\.\s*[^\W\d]", arg))) <= 1:
                # the columns of one record (SUM(a.db * a.ar)); two aliases (a.x * b.y)
                # pair two records: no total to hold it to
                seen.add(column)
                out.append({"column": column, "kind": "sum", "expression": True,
                            "arg": _QUALIFIER.sub("", arg).strip()})
    return out


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _column_total(loaded, arg, rows=None, expression=False):
    """The total of |arg| over the records of the table that holds the column (over the
    `rows` numbers only, when given); None when no loaded table holds it. 54/1: with
    `expression`, |arg| is an expression of one table's columns (SUM(a * b)), taken
    over the first table that has them all."""
    for table, _, _ in loaded.tables:
        where = ""
        if rows is not None:
            where = " WHERE _row IN (%s)" % ",".join(str(n) for n in sorted(rows)) \
                if rows else " WHERE 0"
        value = arg if expression else '"%s"' % arg.replace('"', "")
        try:
            found = loaded.store.query('SELECT TOTAL(ABS(%s)) FROM "%s"%s' % (
                value, table, where))
        except tablestore.TableError:
            continue
        return float(found["rows"][0][0] or 0)
    return None


def multiplied(loaded, sql, result):
    """53/2 (AK7): [{column, kind, row, value, bound, why}] of the figures of a result no
    computation that counts each record once gives: a count above the records of the
    tables (in one row or all rows together) or above the records its row rests on, a sum
    above its column's total over the same records; and any count multiplied by a
    constant (a quantity no column holds)."""
    columns = result["columns"]
    records = max((n for _, _, n in loaded.tables), default=0)
    rows_at = columns.index(ROWS_COLUMN) if ROWS_COLUMN in columns else None
    found = []
    for spec in _aggregates(sql, columns):
        at = columns.index(spec["column"])
        label = lambda row: _shown(row[0]) if row else ""  # noqa: E731
        if spec["kind"] == "scaled":
            found.append(dict(spec, row="", value=None, bound=None,
                              why="a count multiplied by %s" % _shown(spec["factor"])))
            continue
        values = [(row, _number(row[at])) for row in result["rows"]]
        values = [(row, v) for row, v in values if v is not None]
        if spec["kind"] == "count":
            whole = records
        else:
            whole = _column_total(loaded, spec["arg"], expression=spec.get("expression"))
            if whole is None:
                continue
        bad = None
        for row, value in values:
            cited = set(_row_numbers(row[rows_at])) if rows_at is not None else set()
            if spec["kind"] == "count":
                own = len(cited) if cited else None
            else:
                own = _column_total(loaded, spec["arg"], cited,
                                    expression=spec.get("expression")) if cited else None
            for bound, what in ((whole, "all the records"), (own, "the records of its row")):
                if bound is not None and abs(value) > bound * (1 + _TOLERANCE) + _TOLERANCE:
                    bad = (label(row), value, bound, what)
                    break
            if bad:
                break
        if bad is None and len(values) > 1:
            total = sum(abs(v) for _, v in values)
            if total > whole * (1 + _TOLERANCE) + _TOLERANCE:
                bad = ("", total, whole, "all the records (the rows together)")
        if bad:
            found.append(dict(spec, row=bad[0], value=bad[1], bound=bad[2], why=bad[3]))
    return found


def complete(info):
    """Whether a record-table computation is a complete result, not only a partial one."""
    return bool(info.get("sql")) and not any((
        info.get("error"),
        info.get("out_of_time"),
        info.get("truncated"),
        info.get("multiplied_left"),
    ))


def _multiplied_hint(found, records):
    parts = []
    for item in found:
        if item["kind"] == "scaled":
            parts.append("%s is %s: a quantity no column holds" % (item["column"], item["why"]))
        else:
            parts.append("%s = %s%s, but %s give only %s" % (
                item["column"], _shown(item["value"]),
                " for %s" % item["row"] if item["row"] else "", item["why"],
                _shown(item["bound"])))
    return ("IT COUNTED RECORDS MORE THAN ONCE OR MADE UP A QUANTITY: %s (the tables hold %d "
            "records). A JOIN repeats a record once for each row it matches: count "
            "COUNT(DISTINCT a._row), sum over the distinct records (a subquery), decide with "
            "EXISTS or IN instead of joining only to filter, and leave out a quantity no "
            "column holds. Write a corrected query." % ("; ".join(parts), records))


def _without(result, drop):
    keep = [i for i, c in enumerate(result["columns"]) if c not in drop]
    return dict(result, columns=[result["columns"][i] for i in keep],
                rows=[[row[i] for i in keep] for row in result["rows"]])


def _split_group(parts):
    """Comma-separated GROUP BY terms, without splitting commas in expressions."""
    out, start, depth, quote = [], 0, 0, None
    for at, char in enumerate(parts):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            out.append(parts[start:at].strip())
            start = at + 1
    out.append(parts[start:].strip())
    return [part for part in out if part]


def _group_indexes(sql, columns):
    """Result columns that are direct or positional GROUP BY keys."""
    names = {str(column).lower(): at for at, column in enumerate(columns)}
    found = set()
    direct = re.compile(
        r'(?is)^\s*(?:(?:\w+)\s*\.\s*)?["`\[]?([^\W\d]\w*)["`\]]?\s*$')
    for clause in group_checks._clauses([sql or ""]):
        for part in _split_group(clause):
            if part.isdigit():
                index = int(part) - 1
                if 0 <= index < len(columns):
                    found.add(index)
                continue
            match = direct.match(part)
            if match:
                index = names.get(match.group(1).lower())
                if index is not None:
                    found.add(index)
    return sorted(found)


def compute(question, standalone, sources, visible, model, truncated=False, cache=None,
            timeout=SQL_TIMEOUT):
    """The contexts and notes of one table question.

    question    the user's message; standalone: the planner's wording ("" when same)
    sources     /query/records sources with rows
    visible     path -> bool, the adapter's own check of every row
    model       (system, user) -> reply text
    cache       a Cache: the tables loaded of these same rows are reused
    timeout     seconds one query may run
    Returns {"contexts", "notes", "info", "labels"}."""
    loaded = _load(sources, visible, timeout, cache)
    try:
        return _compute(loaded, question, standalone, model, truncated)
    finally:
        loaded.store.close()


def prompt(records):
    """The query writer's instructions for tables of `records` records in all."""
    pairing = PAIRING_WINDOW if records > LARGE_TABLE_ROWS else PAIRING_JOIN
    return PROMPT.replace("{pairing}", pairing).replace("{functions}",
                                                         tablestore.FUNCTION_HELP)


def _compute(loaded, question, standalone, model, truncated):
    info = {"sources": [s.get("id") for _, s, _ in loaded.tables],
            "records": sum(n for _, _, n in loaded.tables), "tries": 0}
    if not loaded.tables:
        info["error"] = "no visible records"
        return {"contexts": [], "notes": [], "info": info, "labels": []}
    system = prompt(info["records"])
    asked = "QUESTION: %s" % question
    if standalone and _fold(standalone) != _fold(question):
        asked += "\n(as a standalone question: %s; where the two differ, the QUESTION " \
                 "decides)" % standalone
    base = "TABLES:\n%s\n\n%s" % (loaded.store.schema_text(sample_rows=SAMPLE_ROWS), asked)
    user, result, error, sql, computes, empty_checked = base, None, None, "", "", False
    while info["tries"] < MAX_TRIES:
        if _out_of_time():
            # 54/1 (AL1): the question's shared budget is spent: no call that cannot run
            info["out_of_time"] = True
            error = error or "its time for this question ran out"
            break
        info["tries"] += 1
        reply = _ask(model, system, user)
        new_sql, new_computes = parse_reply(reply)
        if not new_sql:
            error = "its time for this question ran out" \
                if reply.startswith("MODEL ERROR") and _out_of_time() else \
                "the reply held no query"
            user = base + "\n\nYour reply held no query. Reply with the JSON object only."
            continue
        if result is not None and new_sql == sql:
            break  # the empty result confirmed
        sql, computes = new_sql, new_computes or computes
        result, error, sql = _run_sql(loaded.store, sql)
        if error:
            hint = sql_repair.syntax_hint(sql, error)
            user = "%s\n\nYOUR PREVIOUS QUERY:\n%s\nIT FAILED: %s%s\nWrite a corrected query." % (
                base, sql, error, "\n" + hint if hint else "")
            continue
        if result["row_count"] or empty_checked:
            break
        empty_checked = True
        user = ("%s\n\nYOUR PREVIOUS QUERY:\n%s\nIT RETURNED NO ROWS. Check its conditions "
                "against the values the tables hold (above): the spelling of the values, the "
                "date columns, the join. If no record really meets the question, send the same "
                "query again." % (base, sql))
    info["sql"] = sql
    from_text = sum(int(s.get("from_text") or 0) for _, s, _ in loaded.tables)
    if result is None:
        info["error"] = error
        return {"contexts": [], "notes": [
            "The box could not compute this over the rows of the register (%s). Do not state "
            "a count, a ranking or that there is none as if every record had been checked."
            % (error or "no query")], "info": info, "labels": []}
    result, sql, computes, left_out = _held_to_records(loaded, base, system, model, info,
                                                       result, sql, computes)
    return _contexts(loaded, result, computes, from_text, truncated, info, left_out)


def _held_to_records(loaded, base, system, model, info, result, sql, computes):
    """53/2 (AK7): a result whose counts or sums no computation over each record once
    gives (multiplied) is asked again once with what is wrong; the better of the two is
    kept, and a figure still wrong is left out of it. Returns (result, sql, computes,
    the columns left out with why)."""
    bad = multiplied(loaded, sql, result) if result["row_count"] else []
    if not bad:
        return result, sql, computes, []
    records = sum(n for _, _, n in loaded.tables)
    info["multiplied"] = [{k: v for k, v in item.items() if k in ("column", "kind", "value",
                                                                     "bound")}
                          for item in bad]
    if _out_of_time():
        info["out_of_time"] = True
        info["multiplied_left"] = [item["column"] for item in bad]
        return _without(result, {item["column"] for item in bad}), sql, computes, bad
    info["tries"] += 1
    reply = _ask(model, system, "%s\n\nYOUR PREVIOUS QUERY:\n%s\n%s" % (
        base, sql, _multiplied_hint(bad, records)))
    new_sql, new_computes = parse_reply(reply)
    if new_sql and new_sql != sql:
        again, error, new_sql = _run_sql(loaded.store, new_sql)
        if error is None and again["row_count"]:
            still = multiplied(loaded, new_sql, again)
            if len(still) < len(bad):
                result, sql, computes, bad = again, new_sql, new_computes or computes, still
                info["sql"] = sql
    info["multiplied_left"] = [item["column"] for item in bad]
    if bad:
        result = _without(result, {item["column"] for item in bad})
    return result, sql, computes, bad


def _keyless_note(loaded, sql):
    """AJ3 (AK25): how many records have no value in the column the query groups by, as
    group_checks says it for an Office task; "" when the query groups by no source column
    or none of the records is without one."""
    for clause in group_checks._clauses([sql or ""]):
        word = re.search(r"([A-Za-z_]\w*)\s*$", clause.split(",")[0].strip().strip('"`[]'))
        if not word:
            continue
        for entry in loaded.store.catalog():
            names = [column["name"].lower() for column in entry.get("columns") or []]
            if entry.get("kind") != "source" or word.group(1).lower() not in names:
                continue
            at = names.index(word.group(1).lower())
            rows = [row for (table, _), (_, row) in loaded.records.items()
                    if table == entry["name"]]
            missing = sum(1 for row in rows
                          if group_checks.empty((row.get("values") or [None] * (at + 1))[at]))
            if missing:
                column = entry["columns"][at].get("original") or word.group(1)
                return ("The column \"%s\" is empty in %d of the %d records: they belong to no "
                        "group, and the result does not count them. Say so in the answer."
                        % (column, missing, len(rows)))
    return ""


def _contexts(loaded, result, computes, from_text, truncated, info, left_out=()):
    names = result["columns"]
    keep = [i for i, n in enumerate(names) if n != ROWS_COLUMN]
    group_indexes = _group_indexes(info.get("sql"), names)
    key_indexes = group_indexes or ([keep[0]] if keep else [])
    rows_at = names.index(ROWS_COLUMN) if ROWS_COLUMN in names else (
        names.index("row") if "row" in names else None)
    one_table = loaded.tables[0][0] if len(loaded.tables) == 1 else None
    cited, lines, full_lines, labels = [], [], [], []
    dropped, dropped_keys = 0, set()
    for row in result["rows"]:
        empty_keys = [at for at in key_indexes if group_checks.empty(row[at])]
        if empty_keys:
            # An empty value is no group (test 20, 15.: the tickets with no lot).
            dropped += 1
            dropped_keys.update(names[at] for at in empty_keys)
            continue
        ids = []
        for n in _row_numbers(row[rows_at]) if rows_at is not None else []:
            found = [(t, s, r) for t, s, r in loaded.by_row.get(n, [])
                     if one_table is None or t == one_table][:1]
            for t, s, r in found:
                if (t, n) not in cited:
                    cited.append((t, n))
                key = _key(r, s)
                if key not in ids:
                    ids.append(key)
        shown = " | ".join(_shown(row[i]) for i in keep)
        if ids:
            more = len(ids) - MAX_IDS_PER_ROW
            shown += " | records: %s%s" % (", ".join(ids[:MAX_IDS_PER_ROW]),
                                           " (+%d)" % more if more > 0 else "")
        full_lines.append("- " + shown)
        if len(lines) < MAX_RESULT_LISTED:
            lines.append("- " + shown)
        if keep and row[keep[0]] is not None and len(labels) < 20:
            labels.append(_shown(row[keep[0]]))
    titles = ", ".join('"%s"' % (s.get("title") or s.get("id")) for _, s, _ in loaded.tables)
    head = ("Computed by the box over EVERY row of the register %s (%d records the user may "
            "see; the whole table, not a sample)%s." % (
                titles, info["records"], ": " + computes if computes else ""))
    notes = []
    if from_text:
        notes.append("%d records were imported before the box kept whole rows: only their "
                     "mapped columns are in the table; importing the source again adds the "
                     "rest." % from_text)
    if truncated:
        notes.append("The register holds more records than the box reads at once; the result "
                     "covers the first %d." % info["records"])
    if dropped:
        notes.append("%d result row%s with an empty %s left out: an empty value is no group."
                     % (dropped, "" if dropped == 1 else "s",
                        ", ".join(sorted(dropped_keys))))
    if left_out:
        notes.append("The box left out %s: the query counted records more than once (a join "
                     "repeats a record for each row it matches) or made up a quantity no "
                     "column holds, and the box could not set it right. Do not state, "
                     "estimate or compute these figures; say that the box could not count "
                     "them reliably." % ", ".join(sorted({item["column"] for item in left_out})))
    keyless = _keyless_note(loaded, info.get("sql"))
    if keyless:
        notes.append(keyless)
    shown_rows = result["row_count"] - dropped
    if shown_rows:
        body = ["Result (%d rows): %s%s" % (shown_rows,
                                           " | ".join(names[i] for i in keep),
                                           " | records" if rows_at is not None else "")]
        body += lines
        if shown_rows > len(lines):
            body.append("(%d more rows)" % (shown_rows - len(lines)))
        body.append("This result is complete: answer from it, name every row it lists with "
                    "its figures, and cite the records below.")
    else:
        body = ["No record meets the question: the computation over all %d records returned "
                "no row." % info["records"]]
    first_source, first_row = (loaded.records[cited[0]] if cited
                               else (loaded.tables[0][1], None))
    folder = (first_source.get("folders") or [""])[0]
    path = first_row["path"].rsplit("/", 1)[0] if first_row else "%s/~records/%s" % (
        folder, first_source.get("id"))
    display = [" | ".join(names[i] for i in keep)] + lines[:3] if lines else body[:1]
    fallback = [" | ".join(names[i] for i in keep)] + notes + full_lines
    if not full_lines:
        fallback += body[:1]
    contexts = [{"text": "\n".join([head] + notes + body),
                 "display": "\n".join(display),
                 "fallback": "\n".join(fallback),
                 "source_path": path, "title": first_source.get("title") or "records",
                 "corpus_id": (first_row or {}).get("corpus_id"), "page_number": None,
                 "chunk_id": None, "score": 1.0, "origin": ORIGIN,
                 # 54/1: what the answer must not give (asked_figures.box_withheld)
                 "withheld": sorted({item["column"] for item in left_out})}]
    for t, n in cited[:MAX_CITED]:
        source, row = loaded.records[(t, n)]
        contexts.append({"text": _row_text(source["columns"], row["values"]),
                         "source_path": row["path"],
                         "title": "%s %s" % (source.get("title") or "", _key(row, source)),
                         "corpus_id": row.get("corpus_id"), "page_number": 1, "chunk_id": None,
                         "score": 1.0, "origin": "graph"})
    info.update(rows=shown_rows, cited=len(cited), from_text=from_text,
                truncated=bool(truncated))
    info["complete"] = complete(info)
    return {"contexts": contexts, "notes": [], "info": info, "labels": labels}
