"""52/3 (AJ3): an output grouped by a key column, and the source rows whose key is empty.

A breakdown "per lot" over 120 tickets, 18 of them with no lot, came out with three "lots":
the 18 tickets made a group of their own, and the group took the supplier of another lot
(the model's MAX(supplier) or a bare column). No model is asked here; the engine reads the
stored tables:

- groups(): the output tables whose rows are the groups of a source column that is empty
  in some source rows. Each one says how many source rows have no key, which rows of the
  output stand for them (an empty key: unmarked; a key that says it is missing, e.g.
  "nincs megadva": marked), and the cells of those rows that hold one value of a
  descriptive column while the keyless source rows hold others (inherited).
- mend(): the engine's own correction of what the reviewer left: an unmarked key cell
  gets the language's "not given", an inherited cell is emptied.
- note(): the sentence of the result that says how many rows have no key.

A table is judged only when a GROUP BY of its query (or of a result it was built on) names
the source column or the output's key column, its other key values are each once in it
and all of them values of that column, and it has fewer rows than the source table: a
listing of the source rows is never a breakdown here.
"""
import re

from tablestore import ROW_COLUMN, fold

_CLAUSE = re.compile(r"\bgroup\s+by\s+(.*?)(?=\bhaving\b|\border\s+by\b|\blimit\b|\bunion\b|"
                     r"\bwindow\b|;|$)", re.IGNORECASE | re.DOTALL)
_PLACEHOLDERS = frozenset(("-", "--", "\u2013", "\u2014", "none", "null", "nan", "n/a", "na",
                           "#n/a", "?"))
# a key that says it is missing (folded: no case, no accents)
_MISSING = re.compile(
    r"\b(?:nincs|hianyz\w*|hiany\w*|ures|ismeretlen|megadatlan|nem ismert|unknown|missing|"
    r"empty|blank|unspecified|not (?:given|specified|set|known|stated)|unassigned|without|"
    r"no (?:lot|value|key|code|data)|ukendt|mangler|ikke angivet|uden|unbekannt|fehlt|"
    r"fehlend\w*|ohne|nicht angegeben|keine? angabe|leer)\b")

NOT_GIVEN = {"en": "(not given)", "hu": "(nincs megadva)", "da": "(ikke angivet)",
             "de": "(nicht angegeben)"}

NOTE = {
    "en": ("The column \u201c{column}\u201d is empty in {n} rows of {file}: they belong to no "
           "group of their own{where}."),
    "hu": ("A(z) \u201e{column}\u201d oszlop {n} sorban üres ({file}): ezek a sorok egyik "
           "csoporthoz sem tartoznak{where}."),
    "da": ("Kolonnen \u00bb{column}\u00ab er tom i {n} rækker i {file}: de hører ikke til nogen "
           "egen gruppe{where}."),
    "de": ("Die Spalte \u201e{column}\u201c ist in {n} Zeilen von {file} leer: sie bilden keine "
           "eigene Gruppe{where}."),
}
NOTE_LEFT_OUT = {
    "en": " and are not counted in the table \u201c{table}\u201d",
    "hu": ", és a(z) \u201e{table}\u201d tábla nem számolja őket",
    "da": " og tælles ikke med i tabellen \u00bb{table}\u00ab",
    "de": " und werden in der Tabelle \u201e{table}\u201c nicht mitgezählt",
}
NOTE_SHOWN = {
    "en": "; the table \u201c{table}\u201d shows them apart, in the row \u201c{key}\u201d",
    "hu": "; a(z) \u201e{table}\u201d tábla külön, \u201e{key}\u201d sorként mutatja őket",
    "da": "; tabellen \u00bb{table}\u00ab viser dem separat i rækken \u00bb{key}\u00ab",
    "de": "; die Tabelle \u201e{table}\u201c zeigt sie gesondert in der Zeile \u201e{key}\u201c",
}


def empty(value):
    """True for a cell with no key: NULL, blank, or a placeholder ("-", "n/a")."""
    if value is None:
        return True
    if isinstance(value, float) and value != value:
        return True
    if isinstance(value, (int, float)):
        return False
    text = str(value).strip()
    return not text or text.casefold() in _PLACEHOLDERS


def says_missing(value):
    """True for a key that says it is missing ("nincs megadva", "(no lot)", "Unknown")."""
    return not empty(value) and isinstance(value, str) and bool(_MISSING.search(fold(value)))


def _sql_chain(catalog, name):
    """The queries of a result table and of the results it was built on."""
    found, stack, seen = [], [name], set()
    while stack:
        current = stack.pop()
        entry = catalog.get(current)
        if entry is None or current in seen or entry.get("kind") != "result":
            continue
        seen.add(current)
        found.append(entry.get("sql") or "")
        stack.extend(entry.get("sources") or [])
    return found


def _clauses(sqls):
    """The GROUP BY clauses of the queries, up to HAVING, ORDER BY, LIMIT or the end."""
    return [match.group(1) for sql in sqls for match in _CLAUSE.finditer(sql)]


def _word(name):
    return re.compile(r"(?<![\w])%s(?![\w])" % re.escape(name), re.IGNORECASE)


def _grouped(clauses, source_column, column, index):
    """True when a GROUP BY clause names the source column, the output column (its alias)
    or the output column's position (GROUP BY 1)."""
    for clause in clauses:
        if _word(source_column).search(clause) or _word(column).search(clause):
            return True
        if str(index + 1) in [part.strip() for part in clause.split(",")]:
            return True
    return False


def _sources(store, catalog, name):
    """[(name, entry, columns, rows)] of the source tables a result was built on."""
    out = []
    for source in store.origins(name):
        entry = catalog.get(source)
        if entry is None or entry.get("kind") != "source":
            continue
        table = store.table(source)
        out.append((source, entry, table["columns"], table["rows"]))
    return out


def _label(entry, column):
    for item in entry.get("columns") or []:
        if item["name"] == column:
            return (item.get("original") or "").strip() or column
    return column


def _key_column(columns, rows, values, grouped):
    """(index, blank rows, marked rows) of the output column whose other values are each
    once in it and all of them `values` (folded), or None. `grouped(column, index)`: a
    GROUP BY names it."""
    for index, column in enumerate(columns):
        if column == ROW_COLUMN or not grouped(column, index):
            continue
        seen, blank, marked, other = set(), [], [], 0
        unique = True
        for number, row in enumerate(rows):
            value = row[index]
            if empty(value):
                blank.append(number)
                continue
            folded = fold(value)
            if folded in values:
                unique = unique and folded not in seen
                seen.add(folded)
            elif says_missing(value):
                marked.append(number)
            else:
                other += 1      # a total row ("Összesen") at most
        if seen and unique and other <= 1:
            return index, blank, marked
    return None


def _attribute(source_rows, key_at, at):
    """True when the source column `at` holds one value for each key (a lot's supplier):
    an attribute of the group, not a figure aggregated over its rows (a date)."""
    held = {}
    for row in source_rows:
        if empty(row[key_at]) or empty(row[at]):
            continue
        held.setdefault(fold(row[key_at]), set()).add(fold(row[at]))
    return bool(held) and all(len(values) == 1 for values in held.values())


def _inherited(columns, rows, key, keyless_rows, source_columns, source_rows, key_at):
    """[(row, column index, value)] of the keyless group's cells that hold one value of an
    attribute column of the key (a lot's supplier) while the source rows without the key
    hold other ones."""
    found = []
    others = [row for number, row in enumerate(rows) if number not in keyless_rows]
    for index, column in enumerate(columns):
        if index == key or column == ROW_COLUMN:
            continue
        shown = {fold(row[index]) for row in others
                 if isinstance(row[index], str) and not empty(row[index])}
        if not shown:
            continue
        for at, source_column in enumerate(source_columns):
            if at == key_at or source_column == ROW_COLUMN:
                continue
            values = {fold(row[at]) for row in source_rows if not empty(row[at])}
            if not shown <= values or not _attribute(source_rows, key_at, at):
                continue
            held = {fold(row[at]) for row in source_rows
                    if empty(row[key_at]) and not empty(row[at])}
            for number in keyless_rows:
                value = rows[number][index]
                if isinstance(value, str) and not empty(value) and \
                        fold(value) in values and held != {fold(value)}:
                    found.append((number, index, value))
            break
    return found


def groups(store, tables):
    """[{title, table, column, label, source, source_label, file, blank, unmarked, marked,
    inherited}] of the output tables grouped by a source column with empty keys.
    `tables`: [{"title", "table"}] (the stored result's name). `unmarked`/`marked`: the
    output's row indexes standing for the keyless rows; `inherited`: [{row, column, value}]
    (the output's column name)."""
    catalog = {entry["name"]: entry for entry in store.catalog()}
    out = []
    for item in tables:
        name = item["table"]
        if catalog.get(name, {}).get("kind") != "result":
            continue
        sqls = _sql_chain(catalog, name)
        clauses = _clauses(sqls)
        if not clauses:
            continue
        table = store.table(name)
        columns, rows = table["columns"], table["rows"]
        if not rows:
            continue
        labels = {label["name"]: label["label"] for label in store.column_labels(name)}
        done = False
        for source, entry, source_columns, source_rows in _sources(store, catalog, name):
            if done or len(rows) >= len(source_rows):
                continue
            for key_at, column in enumerate(source_columns):
                if column == ROW_COLUMN:
                    continue
                blank = sum(1 for row in source_rows if empty(row[key_at]))
                values = {fold(row[key_at]) for row in source_rows if not empty(row[key_at])}
                if not blank or not values:
                    continue
                found = _key_column(
                    columns, rows, values,
                    lambda out, index, source_column=column: _grouped(
                        clauses, source_column, out, index))
                if found is None:
                    continue
                key, unmarked, marked = found
                keyless = unmarked + marked
                if len(keyless) > 1 and len(keyless) >= blank:
                    continue    # as many rows as the keyless source rows: a listing
                inherited = _inherited(columns, rows, key, set(keyless), source_columns,
                                       source_rows, key_at)
                path = (entry.get("source") or {}).get("path") or source
                out.append({
                    "title": item["title"], "table": name, "column": columns[key],
                    "label": labels.get(columns[key]) or columns[key], "source": source,
                    "source_column": column, "source_label": _label(entry, column),
                    "file": str(path).rsplit("/", 1)[-1], "blank": blank,
                    "unmarked": unmarked, "marked": marked,
                    "key_values": {number: rows[number][key] for number in marked},
                    "inherited": [{"row": number, "column": columns[index], "value": value,
                                   "label": labels.get(columns[index]) or columns[index]}
                                  for number, index, value in inherited]})
                done = True
                break
    return out


def mend(store, found, lang):
    """The engine's correction of a group of keyless rows: its empty key says "not given"
    in `lang` (en, hu, da, de), the cells it inherited are emptied. Returns the cells set,
    [(table, column, row, old, new)]."""
    marker = NOT_GIVEN.get(lang) or NOT_GIVEN["en"]
    changed = []
    for group in found:
        cells = {}
        for number in group["unmarked"]:
            cells.setdefault(group["column"], {})[number] = marker
        for cell in group["inherited"]:
            cells.setdefault(cell["column"], {})[cell["row"]] = None
        if not cells:
            continue
        table = store.table(group["table"])
        for column, values in cells.items():
            store.set_cells(group["table"], column, values)
            at = table["columns"].index(column)
            changed += [(group["table"], column, number, table["rows"][number][at], value)
                        for number, value in values.items()]
    return changed


def note(group, lang):
    """The result's sentence on the keyless rows of one grouped output."""
    lang = lang if lang in NOTE else "en"
    keyless = group["unmarked"] + group["marked"]
    if keyless:
        key = group["key_values"].get(keyless[0]) if group["marked"] else None
        where = NOTE_SHOWN[lang].format(table=group["title"],
                                        key=key or NOT_GIVEN.get(lang) or NOT_GIVEN["en"])
    else:
        where = NOTE_LEFT_OUT[lang].format(table=group["title"])
    return NOTE[lang].format(column=group["source_label"], n=group["blank"],
                             file=group["file"], where=where)
