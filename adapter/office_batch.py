"""A task over more files than one run may read (test report R-K3).

A task reads at most `max_files` files (ADAPTER_TASK_MAX_FILES), within the byte,
row, model-call and time limits of one run. A larger selection is never cut
silently: the proposal and the start say how many files it has and how many one
run reads, and the user chooses: narrow it (a subfolder, a file type), run it in
batches, or read only the first files.

Batches. The files are split, in path order, into batches of at most
`max_files` files and `max_bytes` bytes, at most `max_batches` of them
(ADAPTER_TASK_MAX_BATCHES). Each batch is one ordinary run of the engine: its own
work pack (fetch, extraction, table load), its own table store, the same limits
as a single task, every model call through the heavy slot and the GPU gate as
"task" work. Only the batch's result tables are kept between batches.

Merging is done by the code, never by the model, and only where the request
allows it: a count, a total or a list (`batchable`). An output table is combined
over the batches when every batch produced it (same name, same columns) and its
query can be added up: each column is a group key, a COUNT or a SUM (added up), a
MIN or a MAX (the smallest or largest); a list without aggregates is joined (rows
deduplicated when the query used DISTINCT or GROUP BY). A table with an average,
a share, a ratio, a COUNT(DISTINCT), a HAVING or a LIMIT cannot be combined
correctly: it is kept per batch, named so ("[2/3]"), and the report says so. A
free-text analysis is not batched at all: the user is told before the start that
only the first `max_files` files would be read.

The amounts written on the documents (AE9): when the request asks for a count or a
total, the code reads every batch's labelled net, VAT and gross amounts
(doc_amounts) and the merged result starts with their count, totals and the files
that could not be processed, whatever the batches' model calls did. A batch's own
unfinished step on the amounts or the duplicates, and the checks skipped with it, then
give way to them (`batching.superseded`); a run whose batches stopped only on that work
is done; and the batches' notes on their own share are left out of the plan.

Stdlib only.
"""
import math
import re
import unicodedata

import aggregate
import doc_amounts
import office_inventory
import workpack

DEFAULT_MAX_BATCHES = 5
RUN_BATCHES, RUN_FIRST = "batches", "first"
RUNS = (RUN_BATCHES, RUN_FIRST)
MAX_TYPES = 20
MAX_SUBFOLDERS = 12
SUM, MIN, MAX, KEY, OTHER = "sum", "min", "max", "key", "other"
MERGED, PER_BATCH = "merged", "per_batch"

# A list to produce over every file (EN, HU, DA, DE), folded text.
_LIST = re.compile(
    r"\b(?:list\s+(?:all|every|each)|list\s+the|tabulate|collect|gather|extract"
    r"|listazd\w*|listazza\w*|sorold\s+fel|sorolja\s+fel|gyujtsd\w*|kigyujt\w*|szedd\s+ki"
    r"|tablazatba|tablazatot|lista\w*"
    r"|liste\s+(?:alle|jede)|auflist\w*|sammle\w*|tabelle\w*"
    r"|opliste\w*|saml\w*|tabel\w*"
    r")\b")


def fold(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def batchable(query):
    """Can the batches' results of this request be combined: a count, a total or
    a list over the files (or the inventory)? A free-text analysis cannot."""
    return bool(aggregate.asks_for_count(query) or _LIST.search(fold(query))
                or office_inventory.ask(query))


# -- the selection ----------------------------------------------------------------------

def _readable_bytes(entry):
    if workpack.extension(entry["path"]) not in workpack.READABLE_EXTENSIONS:
        return 0
    return entry.get("size") or 0


def split(entries, max_files, max_bytes=None):
    """The entries ({path, size}) in batches, in their order: at most `max_files`
    files and `max_bytes` readable bytes each (a single larger file is a batch of
    its own: the work pack refuses it with its own error)."""
    batches, current, used = [], [], 0
    max_files = max(1, int(max_files))
    for entry in entries:
        size = _readable_bytes(entry)
        if current and (len(current) >= max_files
                        or (max_bytes and used + size > max_bytes)):
            batches.append(current)
            current, used = [], 0
        current.append(entry)
        used += size
    if current:
        batches.append(current)
    return batches


def parse_types(raw):
    """A list of file extensions (".pdf", "PDF", "xlsx") as [".pdf", ".xlsx"], or
    ValueError."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_TYPES:
        raise ValueError("'types' must be a list of at most %d file types" % MAX_TYPES)
    out = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("a file type is not a string")
        ext = "." + item.strip().lstrip(".").lower()
        if not re.match(r"^\.[a-z0-9]{1,10}$", ext):
            raise ValueError("not a file type: %r" % item)
        if ext not in out:
            out.append(ext)
    return out


def _subfolders(paths):
    """The first folders below the selection's common folder, with their file counts
    (the narrowing choices), most files first; none when there is only one."""
    folders = [p.rsplit("/", 1)[0] for p in paths]
    if not folders:
        return []
    common = folders[0]
    for folder in folders[1:]:
        while common and folder != common and not folder.startswith(common + "/"):
            common = common.rsplit("/", 1)[0] if "/" in common else ""
    counts = {}
    for folder in folders:
        if folder == common:
            continue
        child = common + "/" + folder[len(common):].strip("/").split("/")[0]
        counts[child] = counts.get(child, 0) + 1
    if len(counts) < 2:
        return []
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_SUBFOLDERS]
    return [{"folder": folder, "files": n} for folder, n in ranked]


def coverage(entries, query, max_files, max_batches, max_bytes=None):
    """What a task would read of this selection ({path, size} entries): {files,
    max_files, over, batchable, batches, max_batches, fits, types, subfolders}.
    `over`: more files than one run reads; `fits`: the batches needed are within
    `max_batches`."""
    entries = list(entries)
    count = len(entries)
    needed = len(split(entries, max_files, max_bytes)) if count else 0
    found = office_inventory.summary(entries)
    # A question about the files themselves reads none of them: no file limit applies.
    inventory = office_inventory.ask(query) is not None
    return {"files": count, "max_files": int(max_files),
            "over": count > max_files and not inventory,
            "batchable": batchable(query), "batches": needed, "inventory": inventory,
            "max_batches": int(max_batches), "fits": needed <= max_batches,
            "types": [{"ext": t["ext"], "files": t["files"]} for t in found["types"]],
            "subfolders": _subfolders([entry["path"] for entry in entries])}


def context_note(index, total, files, first, last, shape=None):
    """The planner's note of one batch (English, for the model)."""
    lines = ["BATCHED RUN: the selection has %d files; this run reads batch %d of %d "
             "(files %d to %d in path order). The box combines the output tables of the "
             "batches by code: a COUNT or SUM column is added up, MIN and MAX are combined, "
             "a list is joined; an average, a share, a ratio, a ranking with LIMIT or a "
             "threshold with HAVING cannot be combined. So compute counts and sums (not "
             "averages or shares) and do not cut lists. The box says what each batch read: "
             "do not write the batch or its share of the selection into the assumptions or "
             "what is not covered." % (files, index, total, first, last)]
    if shape:
        lines.append("Give the output tables the same names and columns as the first batch: "
                     + "; ".join("%s (%s)" % (name, ", ".join(columns))
                                 for name, columns in shape))
    return "\n".join(lines)


def first_note(files, read):
    return ("PARTIAL SELECTION: the selection has %d files; this run reads the first %d of "
            "them in path order, the rest is not read." % (files, read))


# -- the queries --------------------------------------------------------------------------

def _mask(sql):
    """`sql` with the contents of string literals and comments blanked, the same
    length, so positions stay."""
    out, i, n = [], 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and (j + 1 >= n or sql[j + 1] != "'"):
                    break
                j += 2 if sql[j] == "'" else 1
            out.append("'" + " " * (min(j, n) - i - 1) + ("'" if j < n else ""))
            i = j + 1
            continue
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(" " * (j - i))
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _top(masked):
    """The depth of each position (parentheses), the same length."""
    depth, out = 0, []
    for ch in masked:
        if ch == "(":
            out.append(depth)
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
            out.append(depth)
        else:
            out.append(depth)
    return out


def _keywords(masked, depths, words):
    return [m.start() for m in re.finditer(r"\b(?:%s)\b" % words, masked, re.IGNORECASE)
            if depths[m.start()] == 0]


def _split_top(text, masked_text, depths, offset):
    parts, start = [], 0
    for i, ch in enumerate(masked_text):
        if ch == "," and depths[offset + i] == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [part.strip() for part in parts]


def _unquote(name):
    name = name.strip()
    if len(name) >= 2 and name[0] in "\"`[" and name[-1] in "\"`]":
        name = name[1:-1].replace('""', '"')
    return name


_IDENT = r'(?:"(?:[^"]|"")+"|`[^`]+`|\[[^\]]+\]|[^\W\d]\w*)'
_COLUMN = re.compile(r"^(?:%s\s*\.\s*)?(%s)$" % (_IDENT, _IDENT), re.UNICODE)
_LITERAL = re.compile(r"^(?:'(?:[^']|'')*'|[-+]?\d+(?:\.\d+)?|null)$", re.IGNORECASE)
_AS = re.compile(r"^(.*\S)\s+as\s+(%s)$" % _IDENT, re.IGNORECASE | re.DOTALL | re.UNICODE)
_IMPLICIT = re.compile(r"^(.*[)\w\"\]`])\s+(%s)$" % _IDENT, re.DOTALL | re.UNICODE)


def _alias(part):
    """(expression, alias or None) of one select item."""
    for pattern in (_AS, _IMPLICIT):
        match = pattern.match(part)
        if match and (pattern is _AS or not _COLUMN.match(part)):
            return match.group(1).strip(), _unquote(match.group(2))
    return part, None


def _call(expr):
    """(function name, argument text) when `expr` is one call spanning it whole."""
    match = re.match(r"^(\w+)\s*\(", expr)
    if not match or not expr.endswith(")"):
        return None
    depth = 0
    masked = _mask(expr)
    for i in range(match.end() - 1, len(expr)):
        if masked[i] == "(":
            depth += 1
        elif masked[i] == ")":
            depth -= 1
            if depth == 0:
                if i != len(expr) - 1:
                    return None
                return match.group(1).lower(), expr[match.end():i].strip()
    return None


def _first_arg(args):
    masked = _mask(args)
    depths = _top(masked)
    return _split_top(args, masked, depths, 0)


def _kind(expr):
    """(kind, column) of one select expression: the column is the referenced
    column of a plain reference (for a projection of an earlier step)."""
    expr = expr.strip()
    for _ in range(6):
        found = _call(expr)
        if found is None:
            break
        name, args = found
        parts = _first_arg(args)
        if name in ("round", "cast", "coalesce", "ifnull", "abs") and parts:
            if name in ("coalesce", "ifnull") and not all(
                    _LITERAL.match(p) for p in parts[1:]):
                return OTHER, None
            inner = parts[0]
            if name == "cast":
                inner = re.split(r"\s+as\s+", inner, flags=re.IGNORECASE)[0]
            if name == "abs":
                return OTHER, None
            expr = inner.strip()
            continue
        if name in ("sum", "total"):
            return SUM, None
        if name == "count":
            return (OTHER, None) if re.match(r"^distinct\b", args, re.IGNORECASE) \
                else (SUM, None)
        if name in ("min", "max") and len(parts) == 1:
            return (MIN if name == "min" else MAX), None
        return OTHER, None
    match = _COLUMN.match(expr)
    if match:
        return KEY, _unquote(match.group(1))
    if _LITERAL.match(expr):
        return KEY, None
    return OTHER, None


def query_shape(sql):
    """{columns: [(alias, kind, column)], source, distinct, grouped, order} of the
    main SELECT of `sql`, or None when it cannot be read (UNION, SELECT *, no
    SELECT). `source` is the single table read (no join), else None; `order` the
    ORDER BY items as (alias or position, descending)."""
    if not isinstance(sql, str) or not sql.strip():
        return None
    sql = sql.strip().rstrip(";")
    masked = _mask(sql)
    depths = _top(masked)
    selects = _keywords(masked, depths, "select")
    if len(selects) != 1 or _keywords(masked, depths, "union|intersect|except"):
        return None
    if _keywords(masked, depths, "limit|having"):
        return {"columns": [], "source": None, "distinct": False, "grouped": False,
                "order": [], "cut": True}
    start = selects[0] + len("select")
    ends = [p for p in _keywords(masked, depths, "from|where|group|order|window")
            if p > start]
    end = min(ends) if ends else len(sql)
    found = re.match(r"^\s*(distinct\b|all\b)?", sql[start:end], re.IGNORECASE)
    distinct = (found.group(1) or "").lower().startswith("distinct")
    offset = start + found.end()
    columns = []
    for part in _split_top(sql[offset:end], masked[offset:end], depths, offset):
        if not part or part == "*" or part.endswith(".*"):
            return None
        expr, alias = _alias(part)
        kind, column = _kind(expr)
        columns.append((alias if alias is not None else column, kind, column))
    froms = [p for p in _keywords(masked, depths, "from") if p > selects[0]]
    source = None
    if froms:
        tail_ends = [p for p in _keywords(masked, depths, "where|group|order|window")
                     if p > froms[0]]
        tail = sql[froms[0] + 4:min(tail_ends) if tail_ends else len(sql)].strip()
        if not re.search(r"\bjoin\b|,", _mask(tail), re.IGNORECASE):
            first = re.match(r"^(%s)" % _IDENT, tail, re.UNICODE)
            source = _unquote(first.group(1)) if first else None
    order = []
    orders = _keywords(masked, depths, "order")
    if orders:
        tail = sql[orders[0]:]
        tail = re.sub(r"^order\s+by\s+", "", tail, flags=re.IGNORECASE)
        for item in _split_top(tail, _mask(tail), _top(_mask(tail)), 0):
            match = re.match(r"^(.*?)(?:\s+(asc|desc))?(?:\s+nulls\s+(?:first|last))?$",
                             item, re.IGNORECASE | re.DOTALL)
            if match:
                order.append((_unquote(match.group(1)),
                              (match.group(2) or "").lower() == "desc"))
    grouped = bool(_keywords(masked, depths, "group"))
    return {"columns": columns, "source": source, "distinct": distinct, "grouped": grouped,
            "order": order, "cut": False}


def column_kinds(result, table):
    """The merge kind of each column of an output table, by its step's query (and,
    for a plain projection of an earlier step, by that step's), or None when the
    table cannot be combined (a recipe's table, an unreadable query, a cut)."""
    if table.get("origin") != "plan":
        return None, None
    steps = {}
    for step in result.get("steps") or []:
        steps[step.get("name")] = step
        if step.get("table"):
            steps.setdefault(step["table"], step)
    step = steps.get(table.get("step"))
    if step is None:
        return None, None
    shape = query_shape(step.get("sql"))
    if shape is None or shape.get("cut") or len(shape["columns"]) != len(table.get("keys") or []):
        return None, None
    kinds = []
    for alias, kind, column in shape["columns"]:
        depth, current, source = 0, (kind, column), shape
        while current[0] == KEY and current[1] and source.get("source") in steps and depth < 5:
            inner = query_shape(steps[source["source"]].get("sql"))
            if inner is None or inner.get("cut"):
                current = (OTHER, None)
                break
            named = {(a or "").casefold(): (k, c) for a, k, c in inner["columns"]}
            if current[1].casefold() not in named:
                break
            current = named[current[1].casefold()]
            source = inner
            depth += 1
        kinds.append(current[0])
    return kinds, shape


# -- merging ------------------------------------------------------------------------------

def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) \
            and not isinstance(a, bool) and not isinstance(b, bool):
        return a + b
    return None


def _pick(a, b, smaller):
    if a is None:
        return b
    if b is None:
        return a
    try:
        return min(a, b) if smaller else max(a, b)
    except TypeError:
        return a


def _combine(tables, kinds, shape):
    """The rows of one output table over the batches, combined by `kinds`."""
    rows = [list(row) for table in tables for row in table.get("rows") or []]
    if all(kind == KEY for kind in kinds):
        if shape.get("distinct") or shape.get("grouped"):
            seen, out = set(), []
            for row in rows:
                key = tuple(map(repr, row))
                if key not in seen:
                    seen.add(key)
                    out.append(row)
            return out
        return rows
    keys = [i for i, kind in enumerate(kinds) if kind == KEY]
    groups, order = {}, []
    for row in rows:
        key = tuple(repr(row[i]) if i < len(row) else None for i in keys)
        if key not in groups:
            groups[key] = list(row)
            order.append(key)
            continue
        merged = groups[key]
        for i, kind in enumerate(kinds):
            if i >= len(row):
                continue
            if kind == SUM:
                merged[i] = _add(merged[i], row[i])
            elif kind in (MIN, MAX):
                merged[i] = _pick(merged[i], row[i], kind == MIN)
    out = [groups[key] for key in order]
    names = [(alias or "").casefold() for alias, _, _ in shape["columns"]]
    for item, descending in reversed(shape.get("order") or []):
        position = None
        if item.isdigit():
            position = int(item) - 1
        elif item.casefold() in names:
            position = names.index(item.casefold())
        if position is None or not 0 <= position < len(kinds):
            continue
        out.sort(key=lambda row, p=position: (row[p] is None, _sortable(row[p])),
                 reverse=descending)
    return out


def _sortable(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (0, value, "")
    return (1, 0, str(value))


def _signature(table):
    return (str(table.get("name") or "").casefold(), tuple(table.get("keys") or ()))


# a batch's note on itself (EN, HU, DA, DE): "batch 1", "az 1. kötegben", "Stapel 2"
_BATCH_NOTE = re.compile(r"\b(?:batch\w*|k[öo]teg\w*|stapel\w*|portion(?:en|er|erne)?)\b",
                         re.IGNORECASE)
# A batch's step on what doc_amounts computes for every document (EN, HU, DA, DE, folded
# text): a count, a net, VAT or gross amount, a total; and the duplicates.
_AMOUNT_STEP = re.compile(
    r"(?:brutt|nett|\bnet\b|gross|osszeg|osszesit|amount|total|\bsum|darab|\bcount|\bszama\b"
    r"|\bafa\b|\bvat\b|moms|mwst|belob|betrag|antal|anzahl|summe)")
_DUPLICATE_STEP = re.compile(
    r"(?:ismetl|duplik|duplicat|dublet|doppel|kopi|copies|egyedi|unique|distinct|eindeutig"
    r"|unik)")
# a batch's count of "its" files ("A mappában 4 PDF fájl van", "the 96 files"), folded text
_FILE_COUNT = re.compile(r"\b(\d+)\s+(?:\w+\s+){0,2}?(?:fajl|file|fil\b|filer|datei|dokument)")
# A batch that stopped on its own work (its SQL, its checks), not on a limit or a model
# call: once that work is superseded, the code's tables are its result.
_OWN_WORK = ("unverified", "incomplete")
# a batch whose controls failed on its own tables: once all of them are left out
_CHECKS = "check_failed"
_NO_DATA = "data_missing"


def _words(*values):
    return fold(" ".join(str(value or "") for value in values)).replace("_", " ")


def _superseded(results, duplicates):
    """44/2 (AF3): the batches' steps the code's amount tables stand for, by batch.
    A batch's model left its own gross or duplicates step "skipped" and the report said
    the gross was not computed under the code's gross of every document. Only an
    unfinished step on the amounts (on the duplicates, when the code could check them),
    and an unfinished step only such steps were built on, is superseded; any other
    unfinished step stays in the report. Called only beside the code's tables;
    `duplicates`: could the code check them (doc_amounts.compared)?"""
    found = {}
    for index, result in enumerate(results):
        steps = result.get("steps") or []
        names = set()
        for step in steps:
            if step.get("status") == "done":
                continue
            words = _words(step.get("title"), step.get("name"))
            if _on_amounts(words, duplicates):
                names.add(step.get("name"))
        changed = bool(names)
        while changed:
            changed = False
            for step in steps:
                name = step.get("name")
                if step.get("status") == "done" or name in names:
                    continue
                users = [other.get("name") for other in steps
                         if name in (other.get("uses") or ())]
                if users and all(user in names for user in users):
                    names.add(name)
                    changed = True
        if names:
            found[index] = names
    return found


def _answered(question, coded, duplicates):
    """Is a batch's question an input on what the code's tables computed? (44/2: a batch
    asked for "the number of quotes" and the report left the count open under the
    code's count of every document)"""
    return bool(coded) and isinstance(question, dict) and \
        question.get("kind") == "missing_input" and \
        _on_amounts(_words(question.get("question"), question.get("name")), duplicates)


def _on_amounts(words, duplicates):
    return bool(_AMOUNT_STEP.search(words) or (duplicates and _DUPLICATE_STEP.search(words)))


def _table_words(table):
    return _words(table.get("name"), *[column if isinstance(column, str) else
                                       (column or {}).get("name")
                                       for column in table.get("columns") or []])


def _kept_note(item, files, coded, duplicates):
    """Does a batch's plan note stand beside the merged result? Not a note on the batch
    itself (AF3), and beside the code's tables (44/2) not one on the amounts or the
    duplicates the code read for every document, nor one counting other than the
    selection's files ("there are 4 PDF files in the folder": the batch's)."""
    text = str(item)
    if _BATCH_NOTE.search(text):
        return False
    if not coded:
        return True
    words = _words(text)
    if _on_amounts(words, duplicates):
        return False
    return all(int(count) == files for count in _FILE_COUNT.findall(words))


def _settled(result, names):
    """Is a batch's result covered once its superseded steps give way to the code's?
    `names`: its steps the code's tables stand for (superseded, or behind a table on the
    amounts that was left out)."""
    if result.get("status") == "done":
        return True
    code = (result.get("error") or {}).get("code") \
        if isinstance(result.get("error"), dict) else None
    if code == _NO_DATA:
        return True
    if code == _CHECKS:
        # every table of it and every check that did not pass stood on the amounts only
        return all(table.get("step") in names for table in result.get("tables") or []) and \
            all(control.get("status") == "passed" or
                set(control.get("uses") or ()) and set(control.get("uses")) <= names
                for control in result.get("controls") or []) and \
            all(step.get("status") == "done" or step.get("name") in names
                for step in result.get("steps") or [])
    return code in _OWN_WORK + ("model_context",) and bool(names) and all(
        step.get("status") == "done" or step.get("name") in names
        for step in result.get("steps") or [])


def merge(runs, files, max_files, amounts=None):
    """One result (office_agent.Task.result's shape) from the batches' results.
    `runs`: [{"result", "files": [paths]}] in batch order; `files` the selection's
    file count. See the module doc for what is combined. `amounts` (AE9): the rows
    doc_amounts.collect() read from every batch's documents; when they are worth it,
    the code's count, totals and unprocessable files come first, and a run whose
    batches all stopped still has them (partial)."""
    total = len(runs)
    results = [run["result"] for run in runs]
    base = dict(results[0])
    shapes = {}
    for index, result in enumerate(results):
        for table in result.get("tables") or []:
            shapes.setdefault(_signature(table), []).append((index, table))
    tables, merged_names, per_batch_names = [], [], []
    seen = set()
    ordered = [table for result in results for table in result.get("tables") or []]
    for table in ordered:
        signature = _signature(table)
        if signature in seen:
            continue
        seen.add(signature)
        found = shapes[signature]
        batches = {index for index, _ in found}
        combined = None
        # Only a table every batch computed: a sum over the batches that have it
        # would silently leave the files of the others out.
        if total == 1:
            combined = dict(found[0][1])
        elif len(found) == total and len(batches) == total:
            kinds, shape = None, None
            agreed = True
            for index, item in found:
                k, s = column_kinds(results[index], item)
                if k is None or (kinds is not None and k != kinds):
                    agreed = False
                    break
                kinds, shape = k, s
            if agreed and OTHER not in kinds:
                combined = dict(found[0][1], rows=_combine([t for _, t in found], kinds, shape),
                                merged=MERGED, batches=len(found), table=None)
        if combined is not None:
            tables.append(combined)
            if total > 1:
                merged_names.append(combined.get("name"))
            continue
        for index, item in found:
            tables.append(dict(item, name="%s [%d/%d]" % (item.get("name") or "", index + 1,
                                                         total),
                               merged=PER_BATCH, batch=index + 1, table=None))
        per_batch_names.append(table.get("name"))
    coded = doc_amounts.tables(amounts["rows"], base.get("lang"),
                               duplicates_asked=doc_amounts.asks_duplicates(base.get("request"))) \
        if amounts and doc_amounts.worth(amounts) else []
    left_out = []
    if coded:
        # the 42/4 measurement: an unfinished batch's own count ("0", "2 of 92") stood under
        # the code's count of every document and contradicted it; 44/2: so did a finished
        # batch's own total of its files ("4 quotes, gross 0")
        duplicates = doc_amounts.compared(amounts["rows"])
        kept = []
        for table in tables:
            if table.get("merged") == PER_BATCH and (
                    results[table["batch"] - 1].get("status") != "done" or
                    _on_amounts(_table_words(table), duplicates)):
                left_out.append(table.get("name"))
            else:
                kept.append(table)
        tables = kept
        # a table none of whose batch copies is left is not listed "per batch"
        per_batch_names = [name for name in per_batch_names
                           if any(table.get("merged") == PER_BATCH and
                                  table.get("name") == "%s [%d/%d]" % (name, table["batch"],
                                                                      total)
                                  for table in kept)]
    else:
        duplicates = False
    tables[0:0] = coded
    superseded = _superseded(results, duplicates) if coded else {}
    # 44/2: a batch's check on its own count ("the quotes are the 96 files") failed under
    # the code's count; a check on a table left out or on a superseded step goes with it
    dropped = {i: set(superseded.get(i, ())) for i in range(total)}
    covered = {i: set(superseded.get(i, ())) for i in range(total)}
    if coded:
        for i, result in enumerate(results):
            for table in result.get("tables") or []:
                if "%s [%d/%d]" % (table.get("name") or "", i + 1, total) in left_out:
                    dropped[i].add(table.get("step"))
                    if _on_amounts(_table_words(table), duplicates):
                        covered[i].add(table.get("step"))
    statuses = [r.get("status") for r in results]
    if all(status == "done" for status in statuses):
        status = "done"
    elif coded and all(_settled(r, covered[i]) for i, r in enumerate(results)):
        # 44/2 (AF3): every batch read its files and stopped only on the work the code's
        # tables did for every document; their own stops stay in batching.runs
        status = "done"
    else:
        status = "partial" if tables else "failed"
    stop = None if status == "done" else next(
        ({"code": r["error"].get("code"),
          "message": "batch %d/%d: %s" % (i + 1, total, r["error"].get("message"))}
         for i, r in enumerate(results) if isinstance(r.get("error"), dict)), None)
    texts = ["Batch %d/%d (%d files): %s" % (i + 1, total, len(run["files"]),
                                            (run["result"].get("text") or "").strip())
             for i, run in enumerate(runs)]
    plan = dict(base.get("plan") or {})
    # 44/2 (AF3): a batch's model wrote its own share ("this run reads batch 1 (1-89)",
    # "of the 300 files only batch 1") and the report said the whole result was partial;
    # what the batches read is the code's to say (coverage_notes)
    plan["assumptions"] = [item for item in _union(r.get("plan", {}).get("assumptions")
                                                   for r in results)
                           if _kept_note(item, files, coded, duplicates)]
    plan["not_covered"] = [item for item in _union(r.get("plan", {}).get("not_covered")
                                                   for r in results)
                           if _kept_note(item, files, coded, duplicates)]
    read = sum(len(run["files"]) for run in runs)

    def _kept_step(index, step):
        return step.get("name") not in superseded.get(index, ())

    def _kept_control(index, control):
        # a check skipped because a superseded step was not computed, or one on what was
        # left out or superseded only
        uses = set(control.get("uses") or ())
        if control.get("status") == "skipped" and uses & superseded.get(index, set()):
            return False
        return not (uses and uses <= dropped[index])

    base.update(
        status=status, error=stop, tables=tables, text="\n\n".join(texts), plan=plan,
        recipes=[dict(record, batch=i + 1) for i, r in enumerate(results)
                 for record in r.get("recipes") or []],
        parameters=_unique(r.get("parameters") for r in results),
        questions=[item for item in _unique(r.get("questions") for r in results)
                   if not _answered(item, coded, duplicates)],
        controls=[dict(control, name="b%d_%s" % (i + 1, control.get("name")),
                       rule="[%d/%d] %s" % (i + 1, total, control.get("rule") or ""))
                  for i, r in enumerate(results) for control in r.get("controls") or []
                  if _kept_control(i, control)],
        controls_skipped=[item for r in results for item in r.get("controls_skipped") or []],
        copies_left_out=[item for r in results for item in r.get("copies_left_out") or []],
        fixes=[item for r in results for item in r.get("fixes") or []],
        steps=[dict(step, name="b%d_%s" % (i + 1, step.get("name")), batch=i + 1)
               for i, r in enumerate(results) for step in r.get("steps") or []
               if _kept_step(i, step)],
        trace=[item for r in results for item in r.get("trace") or []],
        sources={"tables": [item for r in results
                            for item in (r.get("sources") or {}).get("tables") or []],
                 "documents": [item for r in results
                               for item in (r.get("sources") or {}).get("documents") or []]},
        model_calls=[dict(call, batch=i + 1) for i, r in enumerate(results)
                     for call in r.get("model_calls") or []],
        seconds=round(sum(r.get("seconds") or 0 for r in results), 3),
        source_instructions=_union(r.get("source_instructions") for r in results),
        instructions_marked=sum(int(r.get("instructions_marked") or 0) for r in results),
        batching={"mode": RUN_BATCHES, "files": files, "read": read, "batches": total,
                  "max_files": max_files, "merged": merged_names,
                  "per_batch": per_batch_names,
                  "amounts": [table.get("name") for table in coded],
                  "left_out": left_out,
                  "superseded": ["b%d_%s" % (i + 1, name) for i in sorted(superseded)
                                 for name in sorted(superseded[i], key=str)],
                  "runs": [{"index": i + 1, "files": len(run["files"]),
                            "status": run["result"].get("status"),
                            "tables": len(run["result"].get("tables") or []),
                            "error": (run["result"].get("error") or {}).get("code")
                            if isinstance(run["result"].get("error"), dict) else None}
                           for i, run in enumerate(runs)]})
    return base


def _union(lists):
    out = []
    for items in lists:
        for item in items or []:
            if item not in out:
                out.append(item)
    return out


def _unique(lists):
    out, names = [], set()
    for items in lists:
        for item in items or []:
            name = item.get("name") if isinstance(item, dict) else None
            if name in names:
                continue
            names.add(name)
            out.append(item)
    return out


def needed(count, max_files):
    return int(math.ceil(count / float(max(1, max_files))))
