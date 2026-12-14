"""Counts a report's text states that the result's tables do not bear out (AJ2).

A travel expense check of seven claims: the report said "hat munkavállaló" (six
employees) over a table of seven. The editor (task_report) sees only the first rows of a
long table (PROMPT_ROWS) and the value counts of columns with a few values, so it
counted the employees of the rows it saw. Here the code reads the text's counts of a
thing the tables have a text column of ("7 munkavállaló", "seven employees", "sieben
Mitarbeiter"), and holds each to the tables:

- the word after the number (or the one after it) names a column when it starts with a
  word of the column's label ("munkavállalónál" and "Munkavállaló", "employees" and
  "Employee");
- the count of that thing is the number of different non-empty values of that column in
  a table of the result, or the table's row count ("22 tétel" over a column of item
  kinds) (`counts`: the totals);
- a count said of the whole (the clause says what was checked, what a table holds, a
  total: "ellenőriztem", "tartalmaz", "összesen", "checked", "contains") must be a total;
  one said of a part ("hat munkavállalónál volt eltérés", "of whom", "davon": the clause
  names a finding or a part, or the noun ends in "-nál/-nél"), or with any other predicate
  ("hat munkavállaló tartotta be a határidőt"), may also be the count within the rows of
  one value of another column, or of the rows another column fills, or another table's
  row count (the parts);
- a number the request writes is never questioned;
- (AK22) a column of point numbers ("1.4", "14.2") counts as a text column, and a word for
  the points ("Ziffern", "Punkte", "pontok", "points") names it; a count of one value the
  clause writes ("vier auf Stufe Rot", "négy piros szintű") may be the rows of that value,
  and a count of points the number of them its sentence lists; either word after the number
  may name the thing; a one-row table (a letter's own fields) counts nothing.

`wrong(text, tables, request)` gives the counts the editor is asked again about (`ask`),
with the tables' facts; the caller takes a sentence still wrong after that out. Stdlib
only.
"""
import re
import unicodedata

MIN_STEM = 4            # letters of a label word a noun is matched on
MAX_PART_VALUES = 12    # values of another column a part may be counted by
TEXT_SHARE = 0.8        # share of a column's filled cells that are text, for a thing it names
VALUE_ENDING = 3        # letters an inflected value may add ("rote", "roten" for "Rot")
# AK22: the words for a contract's or a policy's numbered points (folded stems)
POINT_STEMS = ("pont", "point", "punkt", "ziffer", "klausel", "klausul", "clause", "abschnitt",
               "paragra")
_POINT_NO = re.compile(r"^\s*(?:§\s*)?\d{1,3}(?:\.\d{1,2}){1,3}\.?\s*$")
_SENTENCE = re.compile(r"[.!?](?=\s|$)|\n")
# AK22: a number followed by a unit is a figure ("15 napra rövidül", "30 Tage"), no count
_UNIT = re.compile(
    r"nap\w{0,3}|honap\w{0,4}|ev(?:es|re|ig|en|et|ben)?|ora\w{0,3}|perc\w{0,3}"
    r"|het(?:re|ig|en|es|et)|tag(?:e|en)?|monat\w{0,3}|jahr\w{0,3}|stunden?|minuten?"
    r"|wochen?|days?|months?|years?|hours?|weeks?|minutes?|dage?|maned\w{0,3}|uger?"
    r"|eur|euro|huf|usd|ft|forint\w{0,3}|prozent|percent|szazalek\w{0,3}")
WORD_NUMBERS = {
    # "egy"/"one"/"ein"/"en" are articles as often as counts: left out
    "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6, "het": 7, "nyolc": 8,
    "kilenc": 9, "tiz": 10, "tizenegy": 11, "tizenket": 12, "tizenketto": 12, "husz": 20,
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20,
    "zwei": 2, "drei": 3, "vier": 4, "funf": 5, "sechs": 6, "sieben": 7, "acht": 8,
    "neun": 9, "zehn": 10, "elf": 11, "zwolf": 12, "zwanzig": 20,
    "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "otte": 8, "ni": 9, "ti": 10,
    "tolv": 12, "tyve": 20,
}
_CLAIM = re.compile(r"(?<![\w.,/:-])(?P<n>\d{1,4}|[^\W\d_]{2,10})(?![\w.,/:%-])"
                    r"(?=\s+(?P<first>[^\W\d_]{2,40})(?:\s+(?P<second>[^\W\d_]{3,40}))?)",
                    re.UNICODE)
_CLAUSE = re.compile(r"[.;:!?\n]|,\s|\s[\u2013\u2014-]\s")
# a clause that counts a part: a finding, a share or a relative clause
_PART = re.compile(
    r"elter|hib|problem|tullep|meghalad|nem\s+szamolhat|nem\s+fizethet|nem\s+jar|kifogas"
    r"|hiany|kes(?:ve|ett|ed|o)|csak|kozul|ebbol|kozuluk|akik|akinel|akinek|akiknel|amely"
    r"|ahol|eseten|egyeb|tobbi|maradek|tovabbi"
    r"|of\s+whom|of\s+them|of\s+which|among|with\b|where\b|who\b|whose|discrepan|deviat"
    r"|issue|error|exceed|late\b|missing|only\b|other\b|remaining|flagged"
    r"|davon|darunter|\bmit\b|\bbei\b|abweich|fehler|uberschr|verspat|fehlend|nur\b|ubrig"
    r"|heraf|blandt|\bmed\b|\bhvor\b|afvig|fejl|overskr|forsink|mangl|kun\b|ovrige",
    re.IGNORECASE)
# a Hungarian noun in a case that counts among others: "hat munkavállalónál" ("-tól",
# "-ból" name the whole: "22 tétel hat munkavállalótól")
_PART_ENDING = re.compile(r"(?:nal|nel)$")
# a clause that states the whole: what was checked, what a table holds, a total
_WHOLE = re.compile(
    r"ellenor|vizsgal|atnez|feldolgoz|osszesen|tartalmaz|szerepel|osszes\b|mind\b|minden"
    r"|check|review|examin|cover|contain|total|in\s+all|all\b|every"
    r"|pruf|uberpruf|enthalt|insgesamt|alle\b|kontroll|gennemg|indehold|i\s+alt|alle\b",
    re.IGNORECASE)
# a source the clause names ("a határidő ellenőrzése szerint"): not what it states
_ACCORDING = re.compile(r"\w+\s+szerint|according\s+to\s+(?:the\s+)?\w+|laut\s+\w+"
                        r"|gemass\s+\w+|if[oø]lge\s+\w+", re.IGNORECASE)


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()


def _number(token):
    if token.isdigit():
        return int(token)
    return WORD_NUMBERS.get(fold(token))


def _stems(label):
    return [word for word in re.findall(r"[^\W\d_]+", fold(label)) if len(word) >= MIN_STEM]


def _point_word(word):
    word = fold(word)
    return any(word.startswith(stem) for stem in POINT_STEMS)


def _names(noun, label):
    noun = fold(noun)
    if any(noun.startswith(stem) or (len(noun) >= 5 and stem.startswith(noun))
           for stem in _stems(label)):
        return True
    # AK22: "Ziffern", "Punkte", "pontok", "clauses" all name a column of point numbers
    return _point_word(noun) and any(_point_word(stem) for stem in _stems(label))


def _point_column(rows, index):
    """A column of a contract's point numbers ("1.4", "14.2"): numbers, but each one names a
    thing, as an identifier does."""
    cells = [row[index] for row in rows if index < len(row) and row[index] not in (None, "")]
    return bool(cells) and all(isinstance(cell, str) and _POINT_NO.match(cell) for cell in cells)


def _filled(value):
    if value is None or isinstance(value, bool):
        return bool(value)
    if isinstance(value, (int, float)):
        return value != 0
    text = fold(value).strip()
    return bool(text) and text not in ("-", "0", "n/a", "na", "nincs", "none", "ok", "rendben")


def _key(value):
    return fold(value).strip() if isinstance(value, str) else value


def _distinct(rows, index):
    return {_key(row[index]) for row in rows
            if index < len(row) and row[index] not in (None, "") and _key(row[index]) != ""}


def _text_column(rows, index):
    cells = [row[index] for row in rows if index < len(row) and row[index] not in (None, "")]
    texts = [cell for cell in cells if isinstance(cell, str)
             and not re.fullmatch(r"[\s\d.,%+-]*", cell)]
    return bool(cells) and len(texts) >= TEXT_SHARE * len(cells)


def _counted(rows, index):
    return _text_column(rows, index) or _point_column(rows, index)


def counts(noun, tables):
    """(facts, totals, parts) the tables give for the thing `noun` names: facts
    [(table, column, different values, rows)]; see the module doc."""
    facts, totals, parts = [], set(), set()
    for table in tables or ():
        columns, rows = table.get("columns") or [], table.get("rows") or []
        if len(rows) < 2:
            # AK22: one row (a letter's own fields) counts nothing a text says two or more of
            continue
        for index, label in enumerate(columns):
            if not _names(noun, label) or not _counted(rows, index):
                continue
            found = _distinct(rows, index)
            facts.append((table.get("name") or "", label, len(found), len(rows)))
            totals |= {len(found), len(rows)}
            for other in range(len(columns)):
                if other == index:
                    continue
                values = {}
                for row in rows:
                    if other < len(row):
                        values.setdefault(_key(row[other]), []).append(row)
                if len(values) <= MAX_PART_VALUES:
                    for chosen in values.values():
                        parts.add(len(_distinct(chosen, index)))
                parts.add(len(_distinct([row for row in rows if other < len(row)
                                         and _filled(row[other])], index)))
    if facts:
        parts |= {len(table.get("rows") or []) for table in tables or ()}
    return facts, totals - {0}, parts - {0}


def _clause(text, start, end):
    """The clause around text[start:end]."""
    begin = max([m.end() for m in _CLAUSE.finditer(text, 0, start)] or [0])
    stop = next((m.start() for m in _CLAUSE.finditer(text, end)), len(text))
    return text[begin:stop]


def _says(words, value):
    """True when the clause's words write `value` (a cell, folded): each of its words,
    also inflected ("rote" for "Rot", "piros" for "Piros")."""
    tokens = re.findall(r"[^\W\d_]+", value)
    return bool(tokens) and all(any(
        word == token or (len(token) >= 3 and word.startswith(token)
                          and len(word) - len(token) <= VALUE_ENDING)
        for word in words) for token in tokens)


def value_rows(noun, tables, clause):
    """AK22: the row counts of the values of a column `noun` names that the clause writes
    ("vier auf Stufe Rot": the rows whose "Stufe" is "Rot"; "négy piros szintű")."""
    words = re.findall(r"[^\W\d_]+", fold(clause))
    out = set()
    for table in tables or ():
        columns, rows = table.get("columns") or [], table.get("rows") or []
        for index, label in enumerate(columns):
            if not _names(noun, label) or not _text_column(rows, index):
                continue
            tally = {}
            for row in rows:
                if index < len(row) and isinstance(row[index], str) and _key(row[index]):
                    tally[_key(row[index])] = tally.get(_key(row[index]), 0) + 1
            if len(tally) <= MAX_PART_VALUES:
                out |= {n for value, n in tally.items() if _says(words, value)}
    return out


def _sentence(text, start, end):
    """The sentence around text[start:end] (a point number's "1.4" ends none)."""
    begin = max([m.end() for m in _SENTENCE.finditer(text, 0, start)] or [0])
    stop = next((m.start() for m in _SENTENCE.finditer(text, end)), len(text))
    return text[begin:stop]


def listed(noun, tables, sentence):
    """AK22: the counts of the point numbers of a column `noun` names that the sentence
    lists ("mind a hat pont ... 1.4, 7.1, 9.1, 9.2, 11.2, 14.2"): two or more."""
    out = set()
    for table in tables or ():
        columns, rows = table.get("columns") or [], table.get("rows") or []
        for index, label in enumerate(columns):
            if not _names(noun, label) or not _point_column(rows, index):
                continue
            found = {value for value in _distinct(rows, index)
                     if re.search(r"(?<![\d.])%s(?![\d]|\.\d)" % re.escape(value.strip()),
                                  sentence)}
            if len(found) >= 2:
                out.add(len(found))
    return out


def wrong(text, tables, request=""):
    """[{start, end, said, noun, facts}] of the counts of `text` the tables do not give."""
    text = str(text or "")
    asked = {int(token) for token in re.findall(r"\d+", str(request or ""))}
    out = []
    for match in _CLAIM.finditer(text):
        said = _number(match.group("n"))
        if said is None or said < 2 or said in asked:
            continue
        if _UNIT.fullmatch(fold(match.group("first"))):
            continue
        # AK22: either word may name the thing ("öt sárga szintű": "szintű"); a count one
        # of them bears out is right
        checked = [_verdict(text, match, key, said, tables) for key in ("first", "second")
                   if match.group(key)]
        checked = [item for item in checked if item is not None]
        if not checked or any(item is True for item in checked):
            continue
        out.append(checked[0])
    return out


def _verdict(text, match, key, said, tables):
    """None when the word names no column, True when the tables bear the count out, else
    the finding."""
    noun = match.group(key)
    facts, totals, parts = counts(noun, tables)
    if not facts:
        return None
    end = match.end(key)
    raw = _clause(text, match.start(), end)
    clause = fold(raw)
    part = bool(_PART.search(clause) or _PART_ENDING.search(fold(noun)))
    whole = not part and bool(_WHOLE.search(_ACCORDING.sub(" ", clause)))
    # a count said of the whole is the tables' total; one said of a part, or with a
    # predicate that may hold of some ("tartotta be a határidőt"), may be a part's count
    if said in totals or (not whole and said in parts):
        return True
    # AK22: a count of the rows of one value the clause names ("vier auf Stufe Rot"), or of
    # the points the sentence lists
    if said in value_rows(noun, tables, raw) or \
            said in listed(noun, tables, _sentence(text, match.start(), end)):
        return True
    return {"start": match.start("n"), "end": end, "said": match.group("n"),
            "noun": noun, "facts": facts}


def ask(found):
    """The editor's instruction for the counts `wrong` found."""
    parts = []
    for item in found:
        facts = "; ".join("the table \"%s\" holds %d different values of \"%s\" in %d rows" % (
            table, distinct, column, rows) for table, column, distinct, rows in item["facts"])
        parts.append("\"%s %s\" (%s)" % (item["said"], item["noun"], facts))
    return ("Your text gives counts the tables do not: %s. Never count rows yourself: write "
            "the count the table gives, or leave the count out." % ", ".join(parts))
