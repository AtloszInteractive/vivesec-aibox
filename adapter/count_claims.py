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
- a number the request writes is never questioned.

`wrong(text, tables, request)` gives the counts the editor is asked again about (`ask`),
with the tables' facts; the caller takes a sentence still wrong after that out. Stdlib
only.
"""
import re
import unicodedata

MIN_STEM = 4            # letters of a label word a noun is matched on
MAX_PART_VALUES = 12    # values of another column a part may be counted by
TEXT_SHARE = 0.8        # share of a column's filled cells that are text, for a thing it names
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


def _names(noun, label):
    noun = fold(noun)
    return any(noun.startswith(stem) or (len(noun) >= 5 and stem.startswith(noun))
               for stem in _stems(label))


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


def counts(noun, tables):
    """(facts, totals, parts) the tables give for the thing `noun` names: facts
    [(table, column, different values, rows)]; see the module doc."""
    facts, totals, parts = [], set(), set()
    for table in tables or ():
        columns, rows = table.get("columns") or [], table.get("rows") or []
        for index, label in enumerate(columns):
            if not _names(noun, label) or not _text_column(rows, index):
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


def wrong(text, tables, request=""):
    """[{start, end, said, noun, facts}] of the counts of `text` the tables do not give."""
    text = str(text or "")
    asked = {int(token) for token in re.findall(r"\d+", str(request or ""))}
    out = []
    for match in _CLAIM.finditer(text):
        said = _number(match.group("n"))
        if said is None or said < 2 or said in asked:
            continue
        facts = []
        for key in ("first", "second"):
            noun = match.group(key)
            if noun:
                facts, totals, parts = counts(noun, tables)
            if facts:
                break
        if not facts:
            continue
        end = match.end(key)
        clause = fold(_clause(text, match.start(), end))
        part = bool(_PART.search(clause) or _PART_ENDING.search(fold(noun)))
        whole = not part and bool(_WHOLE.search(_ACCORDING.sub(" ", clause)))
        # a count said of the whole is the tables' total; one said of a part, or with a
        # predicate that may hold of some ("tartotta be a határidőt"), may be a part's count
        if said in totals or (not whole and said in parts):
            continue
        out.append({"start": match.start("n"), "end": end, "said": match.group("n"),
                    "noun": noun, "facts": facts})
    return out


def ask(found):
    """The editor's instruction for the counts `wrong` found."""
    parts = []
    for item in found:
        facts = "; ".join("the table \"%s\" holds %d different values of \"%s\" in %d rows" % (
            table, distinct, column, rows) for table, column, distinct, rows in item["facts"])
        parts.append("\"%s %s\" (%s)" % (item["said"], item["noun"], facts))
    return ("Your text gives counts the tables do not: %s. Never count rows yourself: write "
            "the count the table gives, or leave the count out." % ", ".join(parts))
