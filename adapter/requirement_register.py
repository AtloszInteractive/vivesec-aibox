"""A compliance matrix's requirements taken from their register by code (38/1, UC14 .54).

The register of an office task (a requirements list, a questionnaire: KOV-01..KOV-12 with
their text) is a source table. Three causes made the model write requirements the register
does not hold ("legalább 24 hüvelyk" for KOV-01, "hazai szerverhelyszín" for KOV-08) and
reasonings of other rows (the kiosk on KOV-04):

- the work pack showed three sample rows of each table, so the planner and the analyst
  saw KOV-01..03 and guessed what the other codes ask (shown(): a small register keyed by
  codes is shown with every row);
- the matrix's requirement cells are the model's text (restore(): a matrix whose rows
  carry the register's codes gets each requirement cell back verbatim from the register's
  row of its code, KOV-xx -> row; a row whose text named another requirement or a figure
  the register's row does not give keeps no verdict of its own: marked());
- the guard read only figures as invented requirements (unstated(): a clause the reasoning
  states as the requirement that shares no subject word with the requirement's row;
  foreign(): a reasoning about another row's requirement, by its code or its distinctive
  words).

Everything here is fail-safe: a matrix whose codes do not all point to one register's
rows, or whose requirement column resembles none of the register's columns, is left as
the model wrote it. Stdlib only.
"""
import re

import compliance_guard as guard

REGISTER_ROWS = 40          # a register shown with every row has at most this many
REGISTER_CHARS = 8000       # and its rows written out at most this many characters
TEXT_CHARS = 15             # the mean length of the text column that states its items
CODE_SHARE = 0.8            # the share of the matrix's coded rows its register must hold
MATCH_SHARE = 0.5           # the share of rows whose cell names its register text's subject
NOTE_CHARS = 80

_CODE = re.compile(r"^[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*-?\d{1,6}[A-Za-z]?$")
_LEADING_CODE = re.compile(r"\s*([A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*-?\d{1,6}[A-Za-z]?)"
                           r"(?![\w-])\s*[-\u2013\u2014:.)]*\s*")
_ROW_COLUMN = "_row"

TEXT = {
    "": "The row described another requirement (\"{said}\"); the requirement is taken from "
        "its register, the verdict is to be checked",
    "hu": "A sor más követelményt írt le („{said}”); a követelmény a jegyzékből, az ítélet "
          "ellenőrizendő",
    "de": "Die Zeile beschrieb eine andere Anforderung („{said}“); die Anforderung stammt "
          "aus dem Verzeichnis, das Urteil ist zu prüfen",
    "da": "Rækken beskrev et andet krav (»{said}«); kravet er hentet fra registret, "
          "vurderingen skal kontrolleres",
}


def _text(value):
    return "" if value is None else " ".join(str(value).split())


def _key_column(headers, rows):
    """The index of a register's column of unique codes (KOV-01, K01), None otherwise."""
    for position in range(len(headers)):
        values = [_text(row[position]) for row in rows if position < len(row)]
        if len(values) < 2 or any(not _CODE.match(value) or not any(c.isdigit() for c in value)
                                  for value in values):
            continue
        if len({value.upper() for value in values}) == len(values):
            return position
    return None


def _stating(values):
    """Whether a register column states its items: texts of TEXT_CHARS on average, nearly
    all distinct (not a category or an area)."""
    texts = [_text(value) for value in values if isinstance(value, str) and _text(value)]
    return len(texts) >= 2 and len(texts) >= CODE_SHARE * len(values) and \
        sum(len(text) for text in texts) >= TEXT_CHARS * len(texts) and \
        len({text.lower() for text in texts}) >= CODE_SHARE * len(texts)


# -- the work pack's description ---------------------------------------------------------

def shown(store, name):
    """The number of rows of a source table the work pack shows: every row of a small
    register keyed by codes (its rows are what the matrix asks about), else None (the
    default sample)."""
    entry = next((item for item in store.catalog() if item["name"] == name), None)
    if not entry or entry.get("kind") != "source" or not 2 <= entry["rows"] <= REGISTER_ROWS:
        return None
    table = store.table(name)
    keep = [index for index, column in enumerate(table["columns"]) if column != _ROW_COLUMN]
    rows = [[row[index] for index in keep] for row in table["rows"]]
    key = _key_column([table["columns"][index] for index in keep], rows)
    if key is None:
        return None
    # a register states its items in words (a requirement, a question); a coded list of
    # figures (a price list) keeps its sample: the analyst reads figures by SQL
    if not any(_stating([row[position] for row in rows])
               for position in range(len(keep)) if position != key):
        return None
    if sum(len(repr(tuple(row))) for row in table["rows"]) > REGISTER_CHARS:
        return None
    return entry["rows"]


# -- the matrix's requirement column -------------------------------------------------------

def _codes(columns, rows, roles):
    """{row: (code, prefix column, prefix)}: each row's code, from the matrix's id column or
    leading its requirement cell ("KOV-01 – ..."; the prefix is kept)."""
    index = {column: i for i, column in enumerate(columns)}
    found = {}
    for number, row in enumerate(rows):
        for column in roles["ids"]:
            value = _text(row[index[column]])
            if _CODE.match(value):
                found[number] = (value.upper(), None, "")
                break
        else:
            for column in roles["requirement"]:
                value = str(row[index[column]] or "")
                match = _LEADING_CODE.match(value)
                if match and any(c.isdigit() for c in match.group(1)) and \
                        match.end() < len(value):
                    found[number] = (match.group(1).upper(), column, value[:match.end()])
                    break
    return found


def _register(codes, registers):
    """(register rows by code, its headers) of the one register that holds the matrix's
    codes; None when none or more than one does."""
    wanted = {code for code, _, _ in codes.values()}
    if len(wanted) < 2:
        return None
    chosen = []
    for register in registers or ():
        headers, rows = register.get("headers") or [], register.get("rows") or []
        key = _key_column(headers, rows)
        if key is None:
            continue
        by_code = {_text(row[key]).upper(): row for row in rows}
        held = sum(1 for code, _, _ in codes.values() if code in by_code)
        if held >= 2 and held >= CODE_SHARE * len(codes):
            chosen.append((by_code, headers, key))
    return chosen[0] if len(chosen) == 1 else None


def _matches(cell, text):
    said, asked = guard._subjects(cell), guard._subjects(text)
    return bool(said and asked) and guard._score(said, asked) > 0


def restore(columns, labels, rows, registers):
    """({(row, column): value}, log): the matrix's requirement cells that differ from the
    register's text of their code, set to it verbatim. A requirement column is restored
    from the register column most of its coded rows name the subject of; none when no
    column fits (fail-safe). Each log entry: {"row", "code", "column", "old", "new",
    "suspect"}; suspect: the old text named none of the register text's subject words, or a
    figure the register's row does not give (the verdict was written against it)."""
    roles = guard.row_roles(columns, labels or {}, rows)
    if roles is None or not roles["requirement"]:
        return {}, []
    codes = _codes(columns, rows, roles)
    found = _register(codes, registers)
    if found is None:
        return {}, []
    by_code, headers, key = found
    index = {column: i for i, column in enumerate(columns)}
    held = {number: by_code[code] for number, (code, _, _) in codes.items() if code in by_code}
    # the register's columns that state its items: distinct texts (a description), not a
    # category ("kötelező") or an area
    texts = [position for position in range(len(headers)) if position != key
             and _stating([record[position] if position < len(record) else None
                           for record in by_code.values()])]
    # the register's text stands verbatim in a column the guard did not take for the
    # requirement: the roles are not the matrix's, nothing is restored
    for column in columns:
        if column in roles["requirement"]:
            continue
        for position in texts:
            same = sum(1 for number, record in held.items() if position < len(record)
                       and _text(rows[number][index[column]]) == _text(record[position]))
            if same and same >= MATCH_SHARE * len(held):
                return {}, []
    changes, log = {}, []
    for column in roles["requirement"]:
        prefixed = {number: prefix for number, (_, where, prefix) in codes.items()
                    if where == column}

        def own(number):
            value = str(rows[number][index[column]] or "")
            return value[len(prefixed[number]):] if number in prefixed else value

        best, best_score = None, 0
        for position in texts:
            score = sum(1 for number, record in held.items()
                        if position < len(record) and _matches(own(number),
                                                               record[position]))
            if score > best_score:
                best, best_score = position, score
        if best is None or best_score < MATCH_SHARE * len(held):
            continue
        for number, record in sorted(held.items()):
            text = _text(record[best]) if best < len(record) else ""
            old = own(number)
            if not text or _text(old) == text:
                continue
            new = prefixed.get(number, "") + text
            changes[(number, column)] = new
            extra = [label for value, unit, label, _ in guard._claims_all(old)
                     if not guard._traced(value, unit, text, text)]
            log.append({"row": number, "code": codes[number][0], "column": column,
                        "old": rows[number][index[column]], "new": new,
                        "suspect": bool(_text(old)) and (not _matches(old, text)
                                                         or bool(extra))})
    return changes, log


def marked(columns, labels, rows, fixes, log, lang=""):
    """The guard's fixes with one more for each row whose requirement was restored from a
    text that named another requirement (suspect) and that the guard left unmarked: its
    verdict was written against that text, "Not verified", reason "requirement" (the
    reviewer writes it again, reasoning_regen.py). `rows`: the rows with the restored
    requirements."""
    suspects = {}
    for entry in log or ():
        if entry["suspect"]:
            suspects.setdefault(entry["row"], entry)
    if not suspects:
        return list(fixes or ())
    roles = guard._roles(columns, labels or {}, rows)
    if roles is None:
        return list(fixes or ())
    index = {column: i for i, column in enumerate(columns)}
    status_column, yes = roles["status"], roles["yes"]
    status_values = [row[index[status_column]] for row in rows]
    explain = roles["reasons"] + [column for column in roles["commitment"]
                                  if column not in roles["reasons"]
                                  and guard._has(roles["headers"][column],
                                                 guard._REASON_HEADERS)]
    taken = {fix["row"] for fix in fixes or ()}
    out = list(fixes or ())
    for number, entry in sorted(suspects.items()):
        old = rows[number][index[status_column]]
        if number in taken or not isinstance(old, str) or not guard._verdict(old, yes):
            continue
        if guard.fold(old).strip().startswith(guard._UNVERIFIED_VALUES):
            continue
        code = guard._value_lang(old)
        lang_code = guard._lang(lang) if code is None else code
        words = guard.TEXT[lang_code]
        new = guard._wording(status_values, guard._UNVERIFIED_VALUES, words["unverified"],
                             old == old.lower())
        said = _text(entry["old"])
        said = said if len(said) <= NOTE_CHARS else said[:NOTE_CHARS - 1].rstrip() + "\u2026"
        cells = []
        if explain:
            cells.append({"column": explain[0], "old": rows[number][index[explain[0]]],
                          "new": TEXT[lang_code].format(said=said)})
        named = " ".join(part for part in (
            " ".join(_text(rows[number][index[column]]) for column in roles["ids"]),
            " ".join(_text(rows[number][index[column]]) for column in roles["requirement"]))
            if part)
        out.append({"row": number, "column": status_column, "old": old, "new": new,
                    "reason": "requirement", "requirement": named[:120], "moved_from": None,
                    "cells": cells, "found": said})
    out.sort(key=lambda fix: fix["row"])
    return out


# -- the reasoning's requirement -------------------------------------------------------------

# Words that state what follows as the requirement ("a követelmény hazai szerverhelyszín")
_CUES = re.compile(r"\b(?:kovetelmeny(?:e|k)?|elvaras(?:a)?|eloiras(?:a)?|requirement|"
                   r"anforderung|kravet|krav)\b(?:\s+(?:is|pedig|itt))?\s*[:=]?\s*")
_STOP = re.compile(r"[.;!?()\[\]\u2013\u2014]|,\s|\s(?:es|and|und|og|de|but|aber|men|while|"
                   r"wahrend|mig|mikozben|viszont|azonban|ezzel szemben|az ajanlat|ajanlat|"
                   r"the offer|das angebot|tilbuddet|vallal|offers|bietet)\b")
# what follows a cue that is a verdict or a reference, not the requirement's content
_NOT_CONTENT = ("teljesul", "teljesit", "megfelel", "nem ", "nincs", "hianyzik", "elter",
                "met", "not ", "is met", "is not", "erfull", "nicht", "opfyld", "ikke",
                "szerinti", "sora", "soraban", "kodu", "row", "ertek", "value", "wert",
                "vaerdi", "szint", "level", "niveau")
# verdict words, never a requirement's subject
_VERDICT_STEMS = ("teljesul", "teljesit", "megfelel", "elter", "hiany", "igazol", "vallal",
                  "fulfil", "complian", "deviat", "missing", "erfull", "abweich", "opfyld",
                  "afvig", "mangl")
_FILLER = ("a", "az", "egy", "hogy", "is", "ir", "elo", "eloirja", "eloir", "kell", "kerd",
           "kert", "kerese", "szerint", "legyen", "the", "is", "be", "must", "asks", "for",
           "der", "die", "das", "ist", "er", "at", "ja")


def unstated(reasoning, asked_text):
    """The clauses a reasoning states as the requirement ("a követelmény hazai
    szerverhelyszín") that share no subject word with the requirement's own text: a
    requirement the row does not hold. A clause that is a verdict ("a követelmény
    teljesül"), a figure only (the figure check's) or about the offer is left out."""
    asked = guard._subjects(asked_text)
    folded_asked = guard.fold(asked_text)
    raw = _text(reasoning)
    text = guard.fold(raw)
    if not asked or not text:
        return []
    found = []
    for cue in _CUES.finditer(text):
        rest = text[cue.end():]
        if rest.startswith(_NOT_CONTENT):
            continue
        clause = _STOP.split(rest, 1)[0]
        words = [word for word in guard._WORD.findall(clause) if word not in _FILLER]
        if not words or any(word.startswith(_VERDICT_STEMS) for word in words[:2]):
            continue
        # the reasoning's own words, when folding kept the positions (it does for accents):
        # an acronym ("SMS") is a subject word only as it is written
        source = raw[cue.end():cue.end() + len(clause)] if len(raw) == len(text) else clause
        said = {word for word in guard._subjects(source) if not word.startswith(_VERDICT_STEMS)}
        if not said or guard._score(said, asked) > 0:
            continue
        if any(word in folded_asked for word in said if len(word) >= guard.STEM):
            continue
        label = " ".join(source.strip(" ,:\"'").split()[:8])
        if label and label not in found:
            found.append(label)
    return found


def foreign(rows, index, explain, terms, ids=()):
    """{row: column}: a reasoning about another row's requirement, not its own: it names
    another row's code and not its own, or a word that only one other row's requirement
    holds (the kiosk on the language row), while no subject word of its own requirement."""
    codes = {}
    for number, row in enumerate(rows):
        for column in ids:
            value = _text(row[index[column]]).upper()
            if _CODE.match(value):
                codes[number] = value
                break
    owners = {}
    for number, term in enumerate(terms):
        for word in term["asked"]:
            owners.setdefault(word, set()).add(number)
    found = {}
    for number, row in enumerate(rows):
        asked = terms[number]["asked"]
        if not asked:
            continue
        for column in explain:
            value = row[index[column]]
            if not isinstance(value, str) or guard._empty(value):
                continue
            folded = guard.fold(value)
            if any(note in folded for note in guard._CHECK_NOTES):
                continue
            said = {word for word in guard._subjects(value)
                    if not word.startswith(_VERDICT_STEMS)}
            if not said or guard._score(said, asked) > 0:
                continue
            named = {code for code in set(codes.values())
                     if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(code.lower()), folded)}
            own = codes.get(number)
            if named and own and own not in named:
                found[number] = column
                break
            others = set()
            for word in said:
                # a short word ties to another row only as itself: "kerül" (is billed) is
                # not "kerülése" (avoiding)
                holders = {other for asked_word, rows_of in owners.items()
                           if (word == asked_word or len(word) >= 6
                               and guard._same(word, asked_word)) for other in rows_of}
                if len(holders) == 1 and number not in holders:
                    others |= holders
            if len(others) == 1:
                found[number] = column
                break
    return found
