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

The model never writes into the tables and sees only what the caller may see.
Stdlib only.
"""
import json
import re
import unicodedata

import group_checks
import sql_repair
import tablestore

ORIGIN = "record-table"
DEFAULT_MAX_ROWS = 5000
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
SQL_TIMEOUT = 5.0

PROMPT = (
    "You answer a question about a register of records by writing ONE SQLite query. The "
    "tables below hold EVERY record of the register the user may see, one row per record "
    "(not a sample); `_row` numbers the records.\n"
    "The query computes the whole answer:\n"
    "- grouping and counting: GROUP BY, COUNT(*), COUNT(DISTINCT column), SUM, HAVING (\"which "
    "X appears with more than one Y\" = GROUP BY X HAVING COUNT(DISTINCT Y) > 1);\n"
    "- records that follow or repeat each other: join the table to itself (FROM t a JOIN t b "
    "ON a._row <> b._row AND ...), pair the records the question pairs (the same thing, the "
    "same code ...), keep b after a, and for \"within N days\" days_between(a.date, b.date) "
    "BETWEEN 0 AND N (a gap of N+1 days is outside); a value the question attributes to the "
    "first event (who did it, what it was) comes from a, one attributed to the later one "
    "from b;\n"
    "- a record with an empty value stays out of a grouping or pairing by that column "
    "(column IS NOT NULL AND column <> '');\n"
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
    return max(1, min(value, 20000))


def visible_sources(res, visible):
    """The sources of a /query/records answer (rows: false) with a folder the
    caller may see (`visible(path)`)."""
    return [s for s in (res or {}).get("sources") or []
            if any(visible(f) for f in s.get("folders") or [])]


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
    def __init__(self):
        self.store = tablestore.TableStore(sql_timeout=SQL_TIMEOUT)
        self.records = {}  # (table, _row) -> (source, row)
        self.by_row = {}   # _row -> [(table, source, row)], for a result naming no table
        self.tables = []


def _load(sources, visible):
    loaded = _Loaded()
    for source in sources:
        rows = [r for r in source.get("rows") or [] if visible(r.get("path") or "")]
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


def compute(question, standalone, sources, visible, model, truncated=False):
    """The contexts and notes of one table question.

    question    the user's message; standalone: the planner's wording ("" when same)
    sources     /query/records sources with rows
    visible     path -> bool, the adapter's own check of every row
    model       (system, user) -> reply text
    Returns {"contexts", "notes", "info", "labels"}."""
    loaded = _load(sources, visible)
    info = {"sources": [s.get("id") for _, s, _ in loaded.tables],
            "records": sum(n for _, _, n in loaded.tables), "tries": 0}
    if not loaded.tables:
        info["error"] = "no visible records"
        return {"contexts": [], "notes": [], "info": info, "labels": []}
    system = PROMPT.replace("{functions}", tablestore.FUNCTION_HELP)
    asked = "QUESTION: %s" % question
    if standalone and _fold(standalone) != _fold(question):
        asked += "\n(as a standalone question: %s; where the two differ, the QUESTION " \
                 "decides)" % standalone
    base = "TABLES:\n%s\n\n%s" % (loaded.store.schema_text(sample_rows=SAMPLE_ROWS), asked)
    user, result, error, sql, computes, empty_checked = base, None, None, "", "", False
    while info["tries"] < MAX_TRIES:
        info["tries"] += 1
        reply = _ask(model, system, user)
        new_sql, new_computes = parse_reply(reply)
        if not new_sql:
            error = "the reply held no query"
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
    return _contexts(loaded, result, computes, from_text, truncated, info)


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


def _contexts(loaded, result, computes, from_text, truncated, info):
    names = result["columns"]
    keep = [i for i, n in enumerate(names) if n != ROWS_COLUMN]
    rows_at = names.index(ROWS_COLUMN) if ROWS_COLUMN in names else (
        names.index("row") if "row" in names else None)
    one_table = loaded.tables[0][0] if len(loaded.tables) == 1 else None
    cited, lines, labels = [], [], []
    dropped = 0
    for row in result["rows"]:
        if keep and (row[keep[0]] is None or
                     (isinstance(row[keep[0]], str) and not row[keep[0]].strip())):
            # An empty value is no group (test 20, 15.: the tickets with no lot).
            dropped += 1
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
        if len(lines) < MAX_RESULT_LISTED:
            shown = " | ".join(_shown(row[i]) for i in keep)
            if ids:
                more = len(ids) - MAX_IDS_PER_ROW
                shown += " | records: %s%s" % (", ".join(ids[:MAX_IDS_PER_ROW]),
                                               " (+%d)" % more if more > 0 else "")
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
                     % (dropped, "" if dropped == 1 else "s", names[keep[0]]))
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
    contexts = [{"text": "\n".join([head] + notes + body),
                 "display": "\n".join(lines[:3]) or body[0],
                 "source_path": path, "title": first_source.get("title") or "records",
                 "corpus_id": (first_row or {}).get("corpus_id"), "page_number": None,
                 "chunk_id": None, "score": 1.0, "origin": ORIGIN}]
    for t, n in cited[:MAX_CITED]:
        source, row = loaded.records[(t, n)]
        contexts.append({"text": _row_text(source["columns"], row["values"]),
                         "source_path": row["path"],
                         "title": "%s %s" % (source.get("title") or "", _key(row, source)),
                         "corpus_id": row.get("corpus_id"), "page_number": 1, "chunk_id": None,
                         "score": 1.0, "origin": "graph"})
    info.update(rows=shown_rows, cited=len(cited), from_text=from_text)
    return {"contexts": contexts, "notes": [], "info": info, "labels": labels}
