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
  may name the thing; a one-row table (a letter's own fields) counts nothing;
- (54/10, AL14) a word between the count and the thing ("fünf der neun Ziffern") is passed;
  a count followed by a value of a small text column ("davon sind fünf Rot"), or of
  findings with the value in the clause ("fünf Änderungen sind kritisch (Rot)"), is held
  to the rows of that value; a wrong count that has one count the tables give (the rows of
  the value, the points the sentence lists) is written by the code (`repair`).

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
_NAMED_CLAIM = re.compile(r"(?<![\w.])(?P<n>\d{1,4}|[^\W\d_]{2,10})(?!\w|\.\d)", re.UNICODE)
_COUNT_COLUMN = re.compile(r"count|number|qty|quantity|darab|\bdb\b|menny|antal|menge|tally|returns?|visszakuld|complaint")
_ENTITY_COLUMN = re.compile(r"product|termek|customer|vevo|partner|item|tetel|order|rendeles|worker|employee|person")
_POINT_ID = re.compile(
    r"(?<![\d.])(?:§\s*)?(?P<point>\d{1,3}(?:\.\d{1,2}){1,3})\.?(?!\d|\.\d)")
_IDENTIFIER = re.compile(
    r"(?<![\w-])(?P<id>[A-Z]{1,8}-\d{1,6}(?:-\d{1,6})*)(?![\w-])", re.I)
_STANDARD_ID = re.compile(r"^(?:ISO|IEC|EN|DIN|MSZ)(?:-|$)", re.I)
# 54/10 (AL14): the findings a count may be of ("fünf Änderungen sind kritisch (Rot)"), folded
FINDING_STEMS = ("anderung", "aenderung", "abweich", "change", "deviation", "elteres", "valtozas",
                 "befund", "finding", "issue", "risik", "risk", "problem", "hiba", "fehler",
                 "verst", "kritisch", "critical")
MAX_VALUE_KINDS = 6     # values a small column (a traffic-light level) may have
ROW_STEMS = ("record", "row", "entry", "rekord", "bejegyzes", "eintrag", "zeile",
             "post", "raekke")
# "five of the nine points": the words between the count and the thing counted
_PARTITIVE = {"der", "den", "dem", "von", "vom", "dieser", "diesen", "of", "the", "these",
              "those", "af", "de", "disse"}
_TOKEN = re.compile(r"\s+(\d{1,4}|[^\W\d_]{2,40})", re.UNICODE)
_SENTENCE = re.compile(r"[.!?](?=\s|$)|\n")
# AK22: a number followed by a unit is a figure ("15 napra rövidül", "30 Tage"), no count
_UNIT = re.compile(
    r"nap\w{0,3}|honap\w{0,4}|ev(?:es|re|ig|en|et|ben)?|ora\w{0,3}|perc\w{0,3}"
    r"|het(?:re|ig|en|es|et)|tag(?:e|en)?|monat\w{0,3}|jahr\w{0,3}|stunden?|minuten?"
    r"|wochen?|days?|months?|years?|hours?|weeks?|minutes?|dage?|maned\w{0,3}|uger?"
    r"|eur|euro|huf|usd|ft|forint\w{0,3}|prozent|percent|szazalek\w{0,3}")
WORD_NUMBERS_BY_LANGUAGE = {
    "hu": {
    # "egy"/"one"/"ein"/"en" are articles as often as counts: left out
    "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6, "het": 7, "nyolc": 8,
    "kilenc": 9, "tiz": 10, "tizenegy": 11, "tizenket": 12, "tizenketto": 12, "husz": 20},
    "en": {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20},
    "de": {
    "zwei": 2, "drei": 3, "vier": 4, "funf": 5, "sechs": 6, "sieben": 7, "acht": 8,
    "neun": 9, "zehn": 10, "elf": 11, "zwolf": 12, "zwanzig": 20},
    "da": {
    "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "otte": 8, "ni": 9, "ti": 10,
    "tolv": 12, "tyve": 20},
}
WORD_NUMBERS = {word: value for numbers in WORD_NUMBERS_BY_LANGUAGE.values()
                for word, value in numbers.items()}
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


def _number(token, lang=None):
    if isinstance(token, bool):
        return None
    if isinstance(token, (int, float)):
        return int(token) if float(token).is_integer() else None
    if not isinstance(token, str):
        return None
    if token.isdigit():
        return int(token)
    return WORD_NUMBERS_BY_LANGUAGE.get(lang, WORD_NUMBERS).get(fold(token))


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
    folded = fold(noun)
    if any(folded.startswith(stem) for stem in ROW_STEMS):
        for table in tables or ():
            rows = table.get("rows") or []
            if len(rows) >= 2:
                label = table.get("name") or ""
                facts.append((label, "rows", len(rows), len(rows)))
                totals.add(len(rows))
                parts.add(len(rows))
        return facts, totals - {0}, parts - {0}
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


def point_claims(text, tables):
    """Claims that list point ids absent from the point columns of the result.

    A point list is checked even when the sentence gives no explicit count. One of the
    result's matching point columns must contain every id the text names.
    """
    found = []
    sentences = []
    begin = 0
    for mark in _SENTENCE.finditer(text):
        sentences.append((begin, mark.end(), text[begin:mark.end()]))
        begin = mark.end()
    if begin < len(text):
        sentences.append((begin, len(text), text[begin:]))
    for begin, end, sentence in sentences:
        words = re.findall(r"[^\W\d_]+", fold(sentence))
        nouns = list(dict.fromkeys(word for word in words if _point_word(word)))
        if not nouns:
            continue
        listed_points = list(dict.fromkeys(point.group("point")
                                           for point in _POINT_ID.finditer(sentence)))
        if not listed_points:
            continue
        candidates = []
        for table in tables or ():
            columns, rows = table.get("columns") or [], table.get("rows") or []
            for index, label in enumerate(columns):
                if not any(_names(noun, label) for noun in nouns) or \
                        not _point_column(rows, index):
                    continue
                values = {str(value).strip().rstrip(".") for value in _distinct(rows, index)}
                candidates.append((values, (table.get("name") or "", label,
                                            len(values), len(rows))))
        if not candidates or any(set(listed_points).issubset(values)
                                 for values, _ in candidates):
            continue
        available, fact = max(enumerate(candidates),
                              key=lambda item: (len(set(listed_points) & item[1][0]),
                                                -item[0]))[1]
        missing = [point for point in listed_points if point not in available]
        bad = next((point for point in _POINT_ID.finditer(sentence)
                    if point.group("point") in missing), None)
        found.append({
            "start": begin + bad.start(), "stop": begin + bad.end(),
            "end": end, "said": bad.group(0).strip(),
            "noun": nouns[0], "facts": [fact], "value": None, "fix": None,
            "points": listed_points, "missing": missing,
            "available": sorted(available),
        })
    return found


def _identifiers(text):
    """Normalized equipment/certificate identifiers in text (not standards)."""
    return list(dict.fromkeys(match.group("id").upper()
                              for match in _IDENTIFIER.finditer(str(text or ""))
                              if not _STANDARD_ID.match(match.group("id"))))


def identifier_claims(text, tables):
    """Identifier names in prose absent from the result tables it discusses.

    The item rows, not the prose, are authoritative: e.g. a sentence naming ME-09 as
    out of tolerance fails when its table names ME-06 and ME-10.  Whole sentence spans
    let the report editor repair the sentence and let the task report fail the control
    if it stays wrong after the correction.
    """
    available = {_identifiers(value)[0] for table in tables or ()
                 for row in table.get("rows") or () for value in row
                 if _identifiers(value)}
    out = []
    for match in re.finditer(r"[^.!?\n]*(?:[.!?](?=\s|$)|$)", str(text or "")):
        sentence = match.group(0)
        named = _identifiers(sentence)
        missing = [token for token in named if token not in available]
        if not missing:
            continue
        bad = next((item for item in _IDENTIFIER.finditer(sentence)
                    if item.group("id").upper() in missing), None)
        out.append({"start": match.start() + (bad.start() if bad else 0),
                    "stop": match.start() + (bad.end() if bad else len(sentence)),
                    "end": match.end(), "said": bad.group("id") if bad else missing[0],
                    "missing": missing, "available": sorted(available)})
    return out
def named_claims(text, tables, request=""):
    """Counts stated beside a named result row (a category, product or item).

    The ordinary column-count check covers claims such as "seven employees".  It cannot
    hold "A, B and C have 4 items each" to the three named rows.  This check associates a
    number with the text of the row; an immediately adjacent number can be repaired, while
    an ambiguous shared count is reported for deterministic sentence removal.
    """
    text = str(text or "")
    asked = {int(token) for token in re.findall(r"\d+", str(request or ""))}
    sentence_spans = []
    begin = 0
    for mark in _SENTENCE.finditer(text):
        sentence_spans.append((begin, mark.end(), text[begin:mark.end()]))
        begin = mark.end()
    if begin < len(text):
        sentence_spans.append((begin, len(text), text[begin:]))
    found = []
    for table in tables or ():
        columns, rows = table.get("columns") or [], table.get("rows") or []
        if len(rows) < 2:
            continue
        count_columns = [index for index, label in enumerate(columns)
                         if _COUNT_COLUMN.search(fold(label)) and all(
                             _number(row[index]) is not None for row in rows
                             if index < len(row))]
        if not count_columns:
            continue
        count_at = count_columns[0]
        # Counts in a category-by-product matrix are a part of that entity.  A prose count
        # beside only a category is checked against the global category summary, not
        # against each product row.
        entity_columns = [index for index, label in enumerate(columns)
                          if index != count_at and _ENTITY_COLUMN.search(fold(label))]
        category_columns = [index for index, label in enumerate(columns)
                            if index != count_at and re.search(
                                r"category|reason|kategoria|okcsoport", fold(label))]
        if entity_columns and category_columns:
            continue
        for row in rows:
            if count_at >= len(row):
                continue
            expected = _number(row[count_at])
            if expected is None or expected < 2:
                continue
            names = [str(row[index]).strip() for index, value in enumerate(row)
                     if index != count_at and isinstance(row[index], str)
                     and len(re.findall(r"[^\W\d_]", row[index])) >= 3
                     and not re.fullmatch(r"[\d\s.,%+()\-]+", row[index])]
            for start, stop, sentence in sentence_spans:
                folded_sentence = fold(sentence)
                present = []
                for name in names:
                    key = fold(name)
                    at = folded_sentence.find(key)
                    if at >= 0:
                        present.append((at, at + len(key), name))
                if not present:
                    continue
                claims = []
                for match in _NAMED_CLAIM.finditer(sentence):
                    value = _number(match.group("n"))
                    if value is None or value < 2 or 1900 <= value <= 2100 or value in asked:
                        continue
                    after = sentence[match.end("n"):]
                    if re.match(r"\s*(?:Ft|HUF|EUR|USD|%|nap|hour|day|month|year)\b", after,
                                re.IGNORECASE) or re.match(
                                    r"\s+\d{1,3}(?:\s+\d{3})*\s*(?:Ft|HUF|EUR|USD)\b",
                                    after, re.IGNORECASE):
                        continue
                    claims.append((match.start("n"), match.end("n"), match))
                if not claims:
                    continue
                at, end, shown = min(present, key=lambda value: len(folded_sentence) - value[1])
                claim_at, claim_end, claim = min(
                    claims, key=lambda value: min(abs(value[0] - end), abs(value[1] - at)))
                distance = min(abs(claim_at - end), abs(claim_end - at))
                sentence_shared = bool(re.search(r"\d\s*-\s*\d", sentence))
                if distance > 20 and not sentence_shared:
                    continue
                if _number(claim.group("n")) == expected:
                    continue
                shared = bool(re.search(r"\d\s*-\s*\d", sentence[max(0, claim_at - 4):
                                                                 claim_end + 4]))
                direct = not shared and ((claim_at >= end and claim_at - end <= 16) or
                                         (claim_end <= at and at - claim_end <= 8))
                found.append({
                    "start": start + claim_at, "stop": start + claim_end,
                    "end": start + len(sentence), "said": claim.group("n"),
                    "noun": shown, "facts": [(table.get("name") or "", columns[count_at],
                                              expected, len(rows))],
                    "value": (table.get("name") or "", columns[count_at], shown, expected),
                    "named": True, "fix": expected if direct else None,
                })
    unique = {}
    for item in found:
        unique.setdefault((item["start"], item["stop"], item["noun"]), item)
    return list(unique.values())


def _following(text, match, limit=6):
    """[(word, end)] of the words (or numbers) after the count, up to the first mark."""
    out, at = [], match.end("n")
    while len(out) < limit:
        token = _TOKEN.match(text, at)
        if not token:
            break
        out.append((token.group(1), token.end(1)))
        at = token.end()
    return out


def _nouns(words):
    """54/10 (AL14): the two words that may name the thing counted: the first two after the
    count, or, after "of the nine" ("fünf der neun Ziffern"), the two after those."""
    shift = 0
    if words and fold(words[0][0]) in _PARTITIVE:
        while shift < len(words) and (fold(words[shift][0]) in _PARTITIVE
                                      or _number(words[shift][0]) is not None):
            shift += 1
    return [(word, end) for word, end in words[shift:shift + 2] if not word.isdigit()]


def wrong(text, tables, request=""):
    """[{start, stop, end, said, noun, facts, value, fix}] of the counts of `text` the tables
    do not give: `stop` the end of the number, `fix` the one count the tables give for it
    (None when there are several), `value` (table, column, value, rows) of a count said of
    the rows of one value."""
    text = str(text or "")
    asked = {int(token) for token in re.findall(r"\d+", str(request or ""))}
    out = []
    for match in _CLAIM.finditer(text):
        said = _number(match.group("n"))
        if said is None or said < 2 or 1900 <= said <= 2100 or said in asked:
            continue
        if _UNIT.fullmatch(fold(match.group("first"))):
            continue
        words = _following(text, match)
        nouns = _nouns(words)
        # AK22: either word may name the thing ("öt sárga szintű": "szintű"); a count one
        # of them bears out is right
        checked = [_verdict(text, match, noun, end, said, tables) for noun, end in nouns]
        if all(item is None for item in checked):
            checked = [_value_verdict(text, match, words, nouns, said, tables)]
        checked = [item for item in checked if item is not None]
        if not checked or any(item is True for item in checked):
            continue
        out.append(checked[0])
    out += point_claims(text, tables)
    for item in named_claims(text, tables, request):
        if not any(item["start"] == other["start"] and item["stop"] == other["stop"]
                   and not other.get("named") for other in out):
            out.append(item)
    return out


def _small_values(tables):
    """[(table, column, value as written, folded, rows, table rows)] of the values of the
    small text columns (a traffic-light level): what a count may say the rows of."""
    out = []
    for table in tables or ():
        columns, rows = table.get("columns") or [], table.get("rows") or []
        for index, label in enumerate(columns):
            if len(rows) < 2 or not _text_column(rows, index):
                continue
            tally = {}
            for row in rows:
                if index < len(row) and isinstance(row[index], str) and _key(row[index]):
                    tally.setdefault(_key(row[index]), [row[index].strip(), 0])[1] += 1
            if 2 <= len(tally) <= MAX_VALUE_KINDS:
                out += [(table.get("name") or "", label, shown, key, n, len(rows))
                        for key, (shown, n) in tally.items() if len(key) >= 3]
    return out


def _clause_values(tables, tokens):
    """The row counts of the values of the small text columns that the words write."""
    return {value[4] for value in _small_values(tables) if _says(tokens, value[3])}


def _value_verdict(text, match, words, nouns, said, tables):
    """54/10 (AL14): a count that no word names a column for but that is said of the rows
    of one value: "davon sind fünf Rot" (the value follows the count), "fünf Änderungen
    sind kritisch (Rot)" (the thing counted is a finding, and the clause names the value).
    None when it is no such count or the clause names several values; True when the
    rows of the value, or the table's rows, number it; else the finding."""
    tokens = [fold(word) for word, end in words[:2] if text[end:end + 1] != "-"]
    values = _small_values(tables)
    # the value written as it stands after the count; an inflected word is a noun ("két
    # napidíjjal") unless the thing counted is a finding
    if not any(token == value[3] for token in tokens for value in values):
        if not any(fold(noun).startswith(POINT_STEMS + FINDING_STEMS) for noun, _ in nouns):
            return None
        tokens = re.findall(r"[^\W\d_]+", fold(_clause(text, match.start(), match.end("n"))))
    values = [value for value in values if _says(tokens, value[3])]
    if len({(value[0], value[1], value[3]) for value in values}) != 1:
        return None
    table, column, shown, _, rows, total = values[0]
    if said in (rows, total):
        return True
    noun, end = (nouns or [("", match.end("n"))])[0]
    return {"start": match.start("n"), "stop": match.end("n"), "end": end,
            "said": match.group("n"), "noun": noun, "facts": [],
            "value": (table, column, shown, rows), "fix": rows}


def _verdict(text, match, noun, end, said, tables):
    """None when the word names no column, True when the tables bear the count out, else
    the finding."""
    facts, totals, parts = counts(noun, tables)
    if not facts:
        return None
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
    # a count of the rows of the values the clause writes ("fünf der neun Ziffern tragen Rot"
    # over four red ones: the one count the tables give)
    given = value_rows(noun, tables, raw) | listed(noun, tables, _sentence(text, match.start(),
                                                                          end)) \
        | _clause_values(tables, re.findall(r"[^\W\d_]+", clause))
    if said in given:
        return True
    row_count = next(iter(totals)) if len(totals) == 1 and any(
        fold(noun).startswith(stem) for stem in ROW_STEMS) else None
    return {"start": match.start("n"), "stop": match.end("n"), "end": end,
            "said": match.group("n"), "noun": noun, "facts": facts, "value": None,
            "fix": next(iter(given)) if len(given) == 1 else row_count}


def repair(text, found):
    """(text, n): `text` with the counts of `found` (`wrong`) that have one count the tables
    give written as that number (54/10: the code writes the count, the model need not
    be asked again, and does not leave it out)."""
    fixed = 0
    for item in sorted(found, key=lambda item: -item["start"]):
        if item.get("fix") is not None and text[item["start"]:item["stop"]] == item["said"]:
            text = text[:item["start"]] + str(item["fix"]) + text[item["stop"]:]
            fixed += 1
    return text, fixed


def ask(found):
    """The editor's instruction for the counts `wrong` found."""
    parts = []
    for item in found:
        if item.get("points"):
            parts.append("\"%s\" lists point ids %s, but the matching table has no %s "
                         "(ids: %s)" % (
                             item["said"], ", ".join(item["points"]),
                             ", ".join(item["missing"]), ", ".join(item["available"])))
            continue
        elif item.get("named"):
            table, column, value, rows = item["value"]
            facts = "the table \"%s\" gives %d for \"%s\" in \"%s\"" % (
                table, rows, value, column)
        elif item.get("value"):
            table, column, value, rows = item["value"]
            facts = "the table \"%s\" has %d rows with \"%s\" in \"%s\"" % (
                table, rows, value, column)
        else:
            facts = "; ".join(
                "the table \"%s\" holds %d different values of \"%s\" in %d rows" % (
                    table, distinct, column, rows)
                for table, column, distinct, rows in item["facts"])
        parts.append("\"%s %s\" (%s)" % (item["said"], item["noun"], facts))
    if any(item.get("points") for item in found):
        return ("Your text gives claims the tables do not: %s. Correct the identifiers and never "
                "count rows yourself: write the count the table gives, or leave the count out."
                % ", ".join(parts))
    return ("Your text gives counts the tables do not: %s. Never count rows yourself: write "
            "the count the table gives, or leave the count out." % ", ".join(parts))
