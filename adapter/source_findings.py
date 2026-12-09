"""The problems of a letter's sources the code finds itself (39/4, .56 CP-5, AB6).

The letter's findings list (letter_findings.collect) was the model's one call and the
computed tables' problem rows. A cover letter computes no table, so a problem the model
did not list was never checked: the .56 CP-5 letter left out a complaint whose serial
number the batch list does not hold (PN-2026-0418, HV24-35847) and a CAPA whose scope does
not cover the product the same error code was found on (CAPA-2026-007, HV-IP300), and the
control said "passed". Here the code reads the sources' tables (the table store's source
tables, the documents' markdown tables and their "Key: value" records under a heading)
and lists what it can prove from them alone:

    wrong        a code column of a table refers to another table's list (most of its
                 values are there) and a value is not there
    missing      a cell of such a column is empty
    mismatch     a record refers to another table's row by its key, and a column of the
                 same name holds another value
    duplicate    a mostly unique code column repeats a value, on the same date(s)
    not_covered  a row with a scope column ("Hatókör", "Scope"): a record of another table
                 with the row's code (its error code) names an item of the scope's kind (a
                 product) the scope does not hold

    collect(store, texts, lang)  [finding]: {"kind", "statement", "keys", "origin":
                                 "source"}, at most MAX_FINDINGS; the statement is worded
                                 by the code in the report's language

Nothing here calls a model. Pure stdlib.
"""
import csv
import io
import re
import unicodedata

import item_checks

MAX_FINDINGS = 8
MIN_ROWS = 3
MIN_SHARE = 0.75            # of a column's values found in the list it refers to
MIN_MATCHES = 3
MAX_REPEAT_SHARE = 0.2      # a "mostly unique" column repeats at most this share of values
MAX_CELL = 60               # longer cells are text, not codes to compare

# A code: letters and digits joined by "-" or "/" ("PN-2026-0418", "HV24-35847",
# "HV-IP200", "HK-OKK"), or a short code with digits ("L2405").
_CODE = re.compile(r"(?<![\w-])(?:[A-Za-z][A-Za-z0-9]*(?:[-/][A-Za-z0-9]+)+|[A-Z]{1,5}\d{3,})"
                   r"(?![\w-])")
_DATE = re.compile(r"^\d{4}[-./]\s?\d{1,2}[-./]\s?\d{1,2}\.?$")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FIELD = re.compile(r"^\s*([^:|]{1,40}?)\s*:\s+(.*\S)\s*$")
_SCOPE = re.compile(r"\b(?:hatokor\w*|scope\w*|geltungsbereich\w*|anwendungsbereich\w*|"
                    r"omfang\w*|daekning\w*)")
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-")

STATEMENTS = {
    "wrong": {
        "en": "{key}: the {column} {value} is not in {target}.",
        "hu": "{key}: a(z) {value} ({column}) nem szerepel itt: {target}.",
        "da": "{key}: {column} {value} findes ikke i {target}.",
        "de": "{key}: {column} {value} ist nicht in {target} enthalten.",
    },
    "missing": {
        "en": "{key}: the {column} is missing.",
        "hu": "{key}: hiányzik a(z) {column}.",
        "da": "{key}: {column} mangler.",
        "de": "{key}: {column} fehlt.",
    },
    "mismatch": {
        "en": "{key} gives the {column} {value}, {other} gives {other_value}.",
        "hu": "{key} szerint a(z) {column} {value}, {other} szerint {other_value}.",
        "da": "{key} angiver {column} {value}, {other} angiver {other_value}.",
        "de": "{key} nennt {column} {value}, {other} nennt {other_value}.",
    },
    "duplicate": {
        "en": "{keys} have the same {column} ({value}) on the same date: a possible "
              "duplicate.",
        "hu": "{keys} azonos {column} ({value}) és azonos dátum: duplikátum gyanúja.",
        "da": "{keys} har samme {column} ({value}) på samme dato: mulig dublet.",
        "de": "{keys} haben dieselbe {column} ({value}) am selben Datum: mögliche "
              "Doublette.",
    },
    "not_covered": {
        "en": "{key}: its {column} ({scope}) does not cover {value}, though {code} is "
              "recorded with {value} ({where}).",
        "hu": "{key}: a(z) {column} ({scope}) nem fedi le a(z) {value} terméket, pedig a(z) "
              "{code} a(z) {value} esetén is előfordul ({where}).",
        "da": "{key}: {column} ({scope}) dækker ikke {value}, selv om {code} er registreret "
              "med {value} ({where}).",
        "de": "{key}: {column} ({scope}) deckt {value} nicht ab, obwohl {code} bei {value} "
              "erfasst ist ({where}).",
    },
}


def _fold(text):
    flat = unicodedata.normalize("NFKD", str(text or "").translate(_DASHES))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold().strip()


def _name_key(text):
    return re.sub(r"[^0-9a-z]", "", _fold(text))


def _cell(value):
    text = "" if value is None else " ".join(str(value).split()).translate(_DASHES)
    return "" if text.casefold() in ("null", "none", "nan", "-", "\u2013") else text


def _is_code(value):
    return len(value) <= MAX_CELL and bool(_CODE.fullmatch(value)) and (
        any(ch.isdigit() for ch in value) or "-" in value and value == value.upper())


def _shape(value):
    return re.sub(r"\d+", "#", value.upper())


def _file_name(path):
    return str(path or "").replace("\\", "/").rsplit("/", 1)[-1]


class _Table:
    def __init__(self, name, headers, rows):
        self.name = name
        width = len(headers)
        self.headers = [str(header or "").strip() for header in headers]
        self.rows = [[_cell(row[i]) if i < len(row) else "" for i in range(width)]
                     for row in rows if isinstance(row, (list, tuple))]
        self.rows = [row for row in self.rows if any(row)]
        self.key = self._key()

    def column(self, index):
        return [row[index] for row in self.rows]

    def _key(self):
        for index in range(len(self.headers)):
            values = self.column(index)
            if len(values) >= MIN_ROWS and all(values) and len(set(values)) == len(values) \
                    and all(_is_code(value) for value in values):
                return index
        return None

    def row_key(self, row):
        return row[self.key] if self.key is not None else None

    def code_columns(self):
        out = []
        for index in range(len(self.headers)):
            values = [value for value in self.column(index) if value]
            if len(values) >= MIN_ROWS and \
                    sum(_is_code(value) for value in values) >= 0.8 * len(values):
                out.append(index)
        return out


# -- the tables of the sources ----------------------------------------------------------

def _records(path, text):
    """The "Key: value" records under the headings of a document ("## SZL-26-0881",
    then "- Hibakód: HK-OKK | Készülék: HV-IP300"), as tables: one per heading level whose
    headings are codes of one shape, the heading its first column."""
    groups, current = {}, None
    for line in str(text or "").splitlines():
        heading = _HEADING.match(line)
        if heading:
            title = _cell(heading.group(2).strip("*_ "))
            current = None
            if _is_code(title):
                current = {"": title}
                groups.setdefault((len(heading.group(1)), _shape(title)), []).append(current)
            continue
        if current is None:
            continue
        for part in line.strip().lstrip("-*\u2022 ").split(" | "):
            field = _FIELD.match(part)
            if field and field.group(1) not in current:
                current[field.group(1)] = field.group(2)
    tables = []
    for (_, shape), records in groups.items():
        records = [record for record in records if len(record) >= 3]
        if len(records) < MIN_ROWS:
            continue
        names = list(dict.fromkeys(name for record in records for name in record if name))
        tables.append(_Table(_file_name(path), [shape] + names,
                             [[record[""]] + [record.get(name, "") for name in names]
                              for record in records]))
    return tables


def _csv_tables(path, text):
    if not str(path or "").lower().endswith((".csv", ".tsv")) or not str(text or "").strip():
        return []
    sample = text[:2000]
    delimiter = max(";,\t|", key=sample.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if len(rows) < MIN_ROWS + 1:
        return []
    return [_Table(_file_name(path), rows[0], rows[1:])]


def tables_of(store, texts):
    """The sources' tables: the store's source tables, the documents' CSV text (when the
    store has no table of that file), markdown tables and records."""
    found = []
    if store is not None:
        try:
            found = [_Table(name, headers, rows)
                     for name, headers, rows in item_checks._source_tables(store, set())]
        except Exception:  # noqa: BLE001 -- a store that cannot be read: the texts only
            found = []
    seen = {tuple(_name_key(header) for header in table.headers) for table in found}
    for path, headers, rows in item_checks._md_tables(texts):
        table = _Table(_file_name(path), headers, rows)
        if tuple(_name_key(header) for header in table.headers) not in seen:
            found.append(table)
            seen.add(tuple(_name_key(header) for header in table.headers))
    for path, text in texts or ():
        for table in _csv_tables(path, text) + _records(path, text):
            if tuple(_name_key(header) for header in table.headers) not in seen:
                found.append(table)
                seen.add(tuple(_name_key(header) for header in table.headers))
    return [table for table in found if len(table.rows) >= MIN_ROWS]


# -- the checks ---------------------------------------------------------------------------

def _statement(kind, lang, **values):
    templates = STATEMENTS[kind]
    return " ".join(templates.get(lang, templates["en"]).format(**values).split())


def _reference(table, index, tables):
    """(target table, its column) the code column `index` of `table` refers to: a code
    column of another table whose values are unique, of the same shape, and hold most of
    this column's values (the one holding the most); None when there is none. A table's
    key column refers to nothing (a list is not checked against the records naming it)."""
    values = {value for value in table.column(index) if value}
    shapes = {_shape(value) for value in values}
    best, best_share = None, 0.0
    for other in tables:
        if other is table:
            continue
        for column in other.code_columns():
            listed = [value for value in other.column(column) if value]
            unique = set(listed)
            if len(unique) != len(listed) or not shapes & {_shape(value) for value in unique}:
                continue
            matches = len(values & unique)
            share = matches / float(len(values))
            if matches >= MIN_MATCHES and share > best_share:
                best, best_share = (other, column), share
    return best if best_share >= MIN_SHARE else None


def _references(tables, lang):
    out = []
    for table in tables:
        if table.key is None:
            continue
        for index in table.code_columns():
            if index == table.key:
                continue
            target = _reference(table, index, tables)
            if target is None:
                continue
            other, column = target
            listed = set(other.column(column))
            for row in table.rows:
                key, value = table.row_key(row), row[index]
                if not value:
                    out.append({"kind": "missing", "keys": [key], "statement": _statement(
                        "missing", lang, key=key, column=table.headers[index])})
                elif value not in listed:
                    out.append({"kind": "wrong", "keys": [key, value], "statement": _statement(
                        "wrong", lang, key=key, column=table.headers[index], value=value,
                        target=other.name)})
    return out


def _mismatches(tables, lang):
    """A record of `table` referring to a row of `other` by its key, and a column of both
    (by its name) with another value."""
    out = []
    for other in tables:
        if other.key is None:
            continue
        keyed = {other.row_key(row): row for row in other.rows}
        names = {_name_key(header): i for i, header in enumerate(other.headers)}
        for table in tables:
            if table is other or table.key is None:
                continue
            for index in table.code_columns():
                values = {value for value in table.column(index) if value}
                if not values or len(values & set(keyed)) < MIN_MATCHES or \
                        len(values & set(keyed)) < MIN_SHARE * len(values):
                    continue
                pairs = [(i, names[_name_key(header)]) for i, header in enumerate(table.headers)
                         if i not in (index, table.key) and _name_key(header) in names and
                         names[_name_key(header)] != other.key]
                for row in table.rows:
                    target = keyed.get(row[index])
                    if target is None:
                        continue
                    for mine, theirs in pairs:
                        a, b = row[mine], target[theirs]
                        if a and b and len(a) <= MAX_CELL and len(b) <= MAX_CELL and \
                                _fold(a) != _fold(b):
                            out.append({"kind": "mismatch",
                                        "keys": [row[index], table.row_key(row)],
                                        "statement": _statement(
                                            "mismatch", lang, key=row[index],
                                            column=other.headers[theirs], value=b,
                                            other=table.row_key(row), other_value=a)})
    return out


def _duplicates(tables, lang):
    out = []
    for table in tables:
        if table.key is None:
            continue
        dates = [i for i in range(len(table.headers))
                 if sum(bool(_DATE.match(value)) for value in table.column(i) if value)
                 >= MIN_ROWS]
        for index in table.code_columns():
            values = [value for value in table.column(index) if value]
            if index == table.key or not dates or \
                    len(values) - len(set(values)) > MAX_REPEAT_SHARE * len(values):
                continue
            seen = {}
            for row in table.rows:
                if row[index]:
                    seen.setdefault(row[index], []).append(row)
            for value, rows in seen.items():
                if len(rows) < 2 or any(len({row[i] for row in rows}) > 1 for i in dates):
                    continue
                keys = [table.row_key(row) for row in rows]
                out.append({"kind": "duplicate", "keys": keys,
                            "statement": _statement("duplicate", lang, keys=", ".join(keys),
                                                    column=table.headers[index], value=value)})
    return out


def _scopes(tables, lang):
    out = []
    for table in tables:
        scopes = [i for i, header in enumerate(table.headers) if _SCOPE.search(_fold(header))]
        if table.key is None or not scopes:
            continue
        scope = scopes[0]
        for row in table.rows:
            named = [match.group(0) for match in _CODE.finditer(row[scope])]
            kinds = {_shape(code) for code in named}
            codes = [value for i, value in enumerate(row)
                     if i not in (table.key, scope) and value and _is_code(value)]
            if not kinds or not codes:
                continue
            for code in codes:
                seen = {}
                for other in tables:
                    if other is table:
                        continue
                    for record in other.rows:
                        if code not in record:
                            continue
                        for value in record:
                            if _is_code(value) and _shape(value) in kinds and \
                                    value not in named:
                                seen.setdefault(value, []).append(
                                    other.row_key(record) or other.name)
                for value, where in seen.items():
                    out.append({"kind": "not_covered", "keys": [table.row_key(row), value],
                                "statement": _statement(
                                    "not_covered", lang, key=table.row_key(row),
                                    column=table.headers[scope], scope=row[scope],
                                    value=value, code=code,
                                    where=", ".join(dict.fromkeys(where)))})
    return out


def collect(store, texts, lang="en"):
    """The problems the sources' tables show (see the module doc), each once, the scope
    and the reference ones first; at most MAX_FINDINGS."""
    tables = tables_of(store, texts)
    if len(tables) < 2:
        return []
    found, seen = [], set()
    for finding in _scopes(tables, lang) + _references(tables, lang) + \
            _mismatches(tables, lang) + _duplicates(tables, lang):
        mark = frozenset(_fold(key) for key in finding["keys"])
        if not all(finding["keys"]) or mark in seen:
            continue
        seen.add(mark)
        finding["origin"] = "source"
        found.append(finding)
        if len(found) >= MAX_FINDINGS:
            break
    return found
