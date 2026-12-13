"""Contradictions and counts the box's register comparison does not bear out (44/4, AF5).

UC29 ("which sample has no handling log entry, or one contradicting the LIMS?"): the box
compared the LIMS export and the event log over every row (register_compare) and found
M-26-04425 missing and M-26-04423 arriving at another time. The answer named both, then
a third sample as a contradiction: "M-26-04420: the report ties it to the H-3 fridge,
the LIMS says its analyser is KA-01" (the log holds both: stored in H-3, handed to
KA-01, two fields, no contradiction), or "M-26-04424: LIMS 09:54 vs. log 09:54"; and it
said "the LIMS export marks 6 samples »eredmény visszatartva« (the source lists 5 while
speaking of 6)" over five such rows, no source saying six.

Here the box checks such claims against both tables' rows (the "register" record of a
complete comparison, with its "rows"):

- a contradiction claimed for one record the comparison found agreeing (in both
  tables, no contradiction, no missing event) is not borne out when
  - two values it names (codes, "H-3", "KA-01") are both whole cells of that record's
    rows and one table holds both of them (two fields or two events), values of other
    records it names in passing aside, or
  - its times are the same ("09:54 vs. 09:54"), or it is about the time of an event the
    comparison checked for every record ("beérkezés") and writes the export's time for
    it (an order within the log, "átadás before beérkezés", is kept);
- a count of records with a quoted value ("6 minta ... »eredmény visszatartva«") is
  checked against the table holding that value as a whole cell, and a clause saying a
  source gives another number goes with it.

`found` gives what the answer is asked again about; `fix` takes the claims still there
after the second call out (a heading's section, a table row or its claiming cell, a
sentence) and sets the count right; the note says so under the answer. Anything the
rows cannot settle stays. Stdlib only.
"""
import re
import unicodedata

import absence_check

LABEL = "(contradiction or count the rows do not bear out: asked again)"
FIXED_LABEL = "(contradiction or count the rows do not bear out: corrected by the box)"

_MAX = 12
_CONFLICT = re.compile(
    r"ellentm[oó]nd\w*|elt[eé]r(?![eé]sjelent)\w*|[uü]tk[oö]z\w*|nem\s+egyez\w*|\bkontra\b"
    r"|\bvs\.?(?=\s)|\bversus\b|contradict\w*|conflict\w*|mismatch\w*|discrepan\w*"
    r"|inconsisten\w*|widerspr\w*|abweich\w*|modstrid\w*|afvig\w*|uoverensstem\w*"
    r"|stemmer\s+ikke|stimm\w*\s+nicht", re.IGNORECASE)
# two values set against each other without a word for it: "a bejelentés H-3 hűtőhöz
# kapcsolja, de a LIMS KA-01-et jelez" (50/8, after the second call)
_CONTRAST = re.compile(r"[,;]?\s+(?:de|viszont|azonban|ám|míg|but|while|whereas|however|aber"
                       r"|jedoch|während|men|mens)\s+", re.IGNORECASE)
_SIDE = re.compile(r"szerint|lims|napl[oó]|jelent[eé]s|bejelent|export|t[aá]bl[aá]|according"
                   r"|report|\blog\b|register|laut|bericht|protokoll|if[oø]lge|rapport",
                   re.IGNORECASE)
_ORDER = re.compile(r"el[oő]tt|megel[oő]z|k[eé]s[oő]bb|id[oő]rend|before|after|preced\w*"
                    r"|chronolog\w*|\bvor\b|\bnach\b|reihenfolge|\bf[oø]r\b|\befter\b"
                    r"|r[aæ]kkef[oø]lge", re.IGNORECASE)
_TIME = re.compile(r"(?<![\d:.,])(\d{1,2})[:.](\d{2})(?![\d:]|[.,]\d)")
_VERSUS = re.compile(r"(?<![\d:])(\d{1,2}:\d{2})(?![\d])[^|;\n]{0,60}?(?:\bvs\.?|\bkontra\b"
                     r"|\bversus\b|\u2260|<>)\s[^|;\n]{0,60}?(?<![\d:])(\d{1,2}:\d{2})(?!\d)",
                     re.IGNORECASE)
_HEADING = re.compile(r"^\s*(#{1,6})\s")
_ITEM = re.compile(r"^\s*(?:[-*+\u2022]|\d{1,3}[.)])\s+")
_NUMBERED = re.compile(r"^(\s*)(\d{1,3})([.)])(\s+)")
_NUMBERED_HEADING = re.compile(r"^(\s*#{1,6}\s+)(\d{1,3})([.)])(\s)")
_BOLD_START = re.compile(r"^\s*\*\*\S")
_TITLE = re.compile(r"^\s*(?:(?:[-*+\u2022]|\d{1,3}[.)])\s+)?\*\*[^*\n]+\*\*[:.]?"
                    r"(?:\s*\[#?\d+\])*\s*$")
_FOOTNOTE = re.compile(r"^\s*(?:[\u00b9\u00b2\u00b3\u2070-\u2079\u2020\u2021]|\[\^?\d+\]|"
                       r"\(?(?:megjegyz[eé]s|jegyzet|l[aá]bjegyzet|note|hinweis|anmerkung|"
                       r"bem[aæ]rkning)\b)", re.IGNORECASE)
_MARK = re.compile(r"^\s*([\u00b9\u00b2\u00b3\u2070-\u2079\u2020\u2021]|\[\^?\d+\])")
_TALLIED = ("elter", "ellentmond", "hib", "probl", "anom", "discrep", "contradict", "mismatch",
            "inconsist", "issue", "abweich", "widerspr", "fejl", "afvig")
_RULER = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_SEPARATOR = re.compile(r"[\s|:\-]+")
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ*„\"])")
_CLAUSES = re.compile(r",\s+(?=(?:de|és|viszont|pedig|noha|bár|but|and|while|whereas|aber|und"
                      r"|während|men|og|mens)\b)|;\s+|\s+[\u2013\u2014]\s+")
_QUOTED = re.compile(r"[\u201e\u201c\u00bb\"](?P<v>[^\u201e\u201c\u201d\u00ab\u00bb\"\n]{2,60})"
                     r"[\u201d\u201c\u00ab\"]")
_PAREN = re.compile(r"\s*\([^()\n]{0,240}\)")
_SOURCE = re.compile(r"forr[aá]s|f[aá]jl|export|source|\bfile\b|quelle|datei|kilde|\bfil(?:en)?\b",
                     re.IGNORECASE)
_RECORD_NOUNS = ("rekord", "minta", "tetel", "sor", "bejegyz", "record", "sample", "row",
                 "entr", "item", "datensat", "probe", "zeile", "eintr", "post", "proeve",
                 "prove", "raekke")
_WORD_NUMBERS = {
    "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6, "het": 7, "nyolc": 8,
    "kilenc": 9, "tiz": 10, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "zwei": 2, "drei": 3, "vier": 4,
    "funf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10,
    "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "otte": 8,
}
_COUNT = re.compile(r"(?<![\w.,:/\-])(?P<n>\d{1,5}|[^\W\d_]{2,6})\s+(?:\*\*)?(?P<noun>[^\W\d_]{3,})",
                    re.UNICODE)

RULE = ("CLAIMS THE TABLES' ROWS DO NOT BEAR OUT: your previous answer %s. A contradiction "
        "is two different values of the same field (the same column, or the same event of "
        "the log) for the same record: two values of different fields (a storage fridge and "
        "an analyser, two events) are no contradiction, and the box's REGISTER COMPARISON "
        "lists every contradiction between the two tables. Never say a source gives a "
        "number it does not write. Write the answer again from the start without these "
        "claims, with the counts the tables give.")
_RULE_PARTS = {
    "fields": "calls %s a contradiction, while %s holds both %s for it (two fields or events)",
    "same": "calls %s a contradiction, while the times it names are the same (%s)",
    "event": "calls the %s time of %s a contradiction, while the box compared that event for "
             "every record and %s agrees",
    "count": "says %s records have \"%s\" in %s, while the table has %s",
}

_NOTES = {
    "Hungarian": {
        "head": "A doboz a két tábla soraival nem igazolt állítást javított: %s.",
        "fields": "%s – a(z) %s ugyanennél a rekordnál két külön bejegyzésben rögzíti ezeket: "
                  "%s; ez nem ellentmondás, kivette",
        "same": "%s – a megnevezett időpontok azonosak (%s), nem ellentmondás, kivette",
        "event": "%s – a(z) „%s” eseményt a doboz minden rekordnál összevetette, ennél egyezik; "
                 "kivette",
        "count": "„%s” a(z) %s fájlban %s rekordnál szerepel (a válasz %s-t írt), javította",
    },
    "German": {
        "head": "Die Box hat Angaben berichtigt, die die Zeilen beider Tabellen nicht "
                "belegen: %s.",
        "fields": "%s – %s erfasst für diesen Datensatz beide Werte in getrennten Einträgen: "
                  "%s; kein Widerspruch, entfernt",
        "same": "%s – die genannten Zeiten sind gleich (%s), kein Widerspruch, entfernt",
        "event": "%s – das Ereignis \"%s\" hat die Box für jeden Datensatz verglichen, hier "
                 "stimmt es überein; entfernt",
        "count": "\"%s\" steht in %s bei %s Datensätzen (die Antwort nannte %s), berichtigt",
    },
    "Danish": {
        "head": "Boksen har rettet påstande, som de to tabellers rækker ikke bekræfter: %s.",
        "fields": "%s – %s registrerer begge værdier for denne post i separate poster: %s; "
                  "ingen modstrid, fjernet",
        "same": "%s – de nævnte tidspunkter er ens (%s), ingen modstrid, fjernet",
        "event": "%s – hændelsen \"%s\" har boksen sammenholdt for hver post, her stemmer "
                 "den; fjernet",
        "count": "\"%s\" står i %s ved %s poster (svaret skrev %s), rettet",
    },
    "English": {
        "head": "The box corrected claims the rows of both tables do not bear out: %s.",
        "fields": "%s – %s records both values for this record in separate entries: %s; no "
                  "contradiction, removed",
        "same": "%s – the times named are the same (%s), no contradiction, removed",
        "event": "%s – the box compared the \"%s\" event for every record, here it agrees; "
                 "removed",
        "count": "\"%s\" stands in %s for %s records (the answer said %s), corrected",
    },
}


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _norm(value):
    return " ".join(fold(value).replace("\u2011", "-").split())


def _base(path):
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1]


def _times(text):
    return {"%02d:%s" % (int(h), m) for h, m in _TIME.findall(text or "")
            if int(h) < 24 and int(m) < 60}


class _Register:
    """A complete register comparison with both tables' rows."""

    def __init__(self, register):
        self.raw = register
        self.tables = list(register.get("tables") or ())
        self.names = list(register.get("names") or [_base(p) for p in self.tables])
        self.key = register.get("key") or ""
        self.records = set(register.get("shared") or ())
        known = set(self.records)
        for ids in (register.get("only") or {}).values():
            known |= set(ids)
        self.known = known
        self.flagged = set(register.get("gaps") or ()) | (known - self.records)
        self.flagged |= {c.get("id") for c in register.get("conflicts") or ()}
        self.checked = list(register.get("checked") or ())
        self.rows = {}
        for path, rows in (register.get("rows") or {}).items():
            by_id = {}
            for row in rows:
                ident = next((str(v).strip() for k, v in row.items()
                              if fold(k) == fold(self.key) and str(v or "").strip()), None)
                if ident:
                    by_id.setdefault(ident, []).append(row)
            self.rows[path] = by_id

    def name(self, path):
        return self.names[self.tables.index(path)] if path in self.tables and \
            len(self.names) == len(self.tables) else _base(path)

    def cells(self, path, ident):
        """[(row number, column, normalised value)] of a record's rows, its key left out."""
        out = []
        for n, row in enumerate(self.rows.get(path, {}).get(ident, ())):
            for column, value in row.items():
                if fold(column) != fold(self.key) and str(value or "").strip():
                    out.append((n, column, _norm(value)))
        return out

    def domain(self):
        """Every whole cell value of both tables (their keys left out)."""
        if not hasattr(self, "_domain"):
            self._domain = {value for path in self.rows for ident in self.rows[path]
                            for _, _, value in self.cells(path, ident)}
        return self._domain


def _registers(contexts):
    out = []
    for context in contexts or ():
        register = context.get("register")
        if isinstance(register, dict) and register.get("complete") and register.get("rows"):
            out.append(_Register(register))
    return out


def _level(line):
    match = _HEADING.match(line)
    return len(match.group(1)) if match else 0


def _indent(line):
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())


def _starts_item(line):
    return bool(_ITEM.match(line) or _BOLD_START.match(line))


def _item_end(lines, i):
    """The line after the list item (or bold-led paragraph) starting at i: its
    continuation lines, sub-items and loose-list blank lines, up to the next item of its
    own level, a heading, a ruler, a table or a footnote. An item that is only a bold
    title takes the paragraphs under it too, up to the next item (50/8: "3. **Hivatkozási
    ellentmondás (M-26-04420)**", its text below it unindented)."""
    base, j = _indent(lines[i]), i + 1
    while j < len(lines):
        line = lines[j]
        if not line.strip():
            k = j
            while k < len(lines) and not lines[k].strip():
                k += 1
            if k < len(lines) and _indent(lines[k]) > base and not _stops_item(lines[k]):
                j = k
                continue
            break
        if _stops_item(line) or (_starts_item(line) and _indent(line) <= base):
            break
        j += 1
    if j == i + 1 and _TITLE.match(lines[i]):
        while True:
            k = j
            while k < len(lines) and not lines[k].strip():
                k += 1
            if k == len(lines) or _stops_item(lines[k]) or _starts_item(lines[k]):
                return j
            while k < len(lines) and lines[k].strip() and not _stops_item(lines[k]) and \
                    not _starts_item(lines[k]):
                k += 1
            j = k
    return j


def _stops_item(line):
    return bool(_level(line) or _RULER.match(line) or line.lstrip().startswith("|")
                or _FOOTNOTE.match(line))


def _units(answer):
    """[{kind, start, end, text, context, line}]: the answer's heading sections (a
    heading naming a record, with its body), list items (with their continuation lines),
    table rows and sentences."""
    lines = _nfc(answer).split("\n")
    out, heading, header = [], "", ""
    for i, line in enumerate(lines):
        if not line.strip() or _RULER.match(line):
            header = "" if not line.lstrip().startswith("|") else header
            continue
        level = _level(line)
        if level:
            heading, header = line, ""
            end = i + 1
            while end < len(lines) and not _RULER.match(lines[end]) and \
                    not (_level(lines[end]) and _level(lines[end]) <= level):
                end += 1
            out.append({"kind": "section", "start": i, "end": end,
                        "text": "\n".join(lines[i:end]), "context": line, "line": i})
            continue
        if line.lstrip().startswith("|"):
            if not header:
                header = line
                continue
            if _SEPARATOR.fullmatch(line):
                continue
            out.append({"kind": "row", "start": i, "end": i + 1, "text": line,
                        "context": header + "\n" + heading, "line": i})
            continue
        header = ""
        if _starts_item(line) and not _FOOTNOTE.match(line):
            end = _item_end(lines, i)
            out.append({"kind": "item", "start": i, "end": end,
                        "text": "\n".join(lines[i:end]), "context": heading, "line": i})
        for sentence in _SENTENCES.split(line):
            if sentence.strip():
                out.append({"kind": "sentence", "start": i, "end": i + 1, "text": sentence,
                            "context": heading, "line": i})
    return out


def _codes(text, register):
    """(records, codes): the register's record identifiers a text names, and the other
    codes it names that are whole cells of the tables."""
    found = absence_check.identifiers(_nfc(text))
    records = [i for i in found if i in register.known]
    domain = register.domain()
    codes = [i for i in found if i not in register.known and _norm(i) in domain]
    return records, codes


def _claimed(text, ident, register, own):
    """The codes (normalised) a text gives for the record `ident`: its own values
    (`own`), and any other value but one of another record the same sentence names, or
    one in a sentence naming neither the record nor any of its values. "Más minták H-2-t
    használnak" or "M-26-04414 (KA-02)" in a section on M-26-04420 are about other
    records, not values set against its own (50/8, AI9)."""
    out = []
    domain = register.domain()
    for line in _nfc(text).split("\n"):
        for sentence in _SENTENCES.split(line):
            found = absence_check.identifiers(sentence)
            others = [i for i in found if i in register.known and i != ident]
            codes = [_norm(i) for i in found if i not in register.known and _norm(i) in domain]
            beside = ident in found or any(c in own for c in codes)
            for code in codes:
                if code not in own and (not beside or any(
                        code == value for other in others for path in register.tables
                        for _, _, value in register.cells(path, other))):
                    continue
                out.append(code)
    return list(dict.fromkeys(out))


def _subject(unit, register):
    """The record(s) a unit is about: a section's heading; an item's or a sentence's text,
    or an item's first line when its body names other records too (50/8: "3. Hivatkozási
    ellentmondás (M-26-04420)" quoting the report's M-26-04414 under it)."""
    if unit["kind"] == "section":
        return _codes(unit["context"], register)[0], unit["context"]
    records, _ = _codes(unit["text"], register)
    if unit["kind"] == "item" and len(set(records)) > 1:
        first = unit["text"].split("\n", 1)[0]
        return _codes(first, register)[0], first + "\n" + unit["context"]
    return records, unit["text"] + "\n" + unit["context"]


def _set_against(text, codes):
    """Whether a sentence of the text has one of `codes` before an adversative and
    another after it, that side naming a source."""
    for line in _nfc(text).split("\n"):
        for sentence in _SENTENCES.split(line):
            for match in _CONTRAST.finditer(sentence):
                left, right = sentence[:match.start()], sentence[match.end():]
                ahead = {_norm(i) for i in absence_check.identifiers(left)} & set(codes)
                after = {_norm(i) for i in absence_check.identifiers(right)} & set(codes)
                if ahead and after - ahead and _SIDE.search(right):
                    return True
    return False


def _conflict(unit, register):
    """(reason, record, detail) when the unit claims a contradiction the rows do not bear
    out, else None."""
    text = unit["text"]
    claim_place = unit["context"] if unit["kind"] == "section" else text
    records, claiming = _subject(unit, register)
    worded = bool(_CONFLICT.search(claiming))
    if not worded and unit["kind"] not in ("item", "sentence"):
        return None
    if len(set(records)) != 1:
        return None
    ident = records[0]
    if ident not in register.records or ident in register.flagged:
        return None
    held = {path: {value for _, _, value in register.cells(path, ident)}
            for path in register.tables}
    codes = _claimed(text, ident, register, set().union(*held.values()))
    if len(codes) >= 2 and (worded or _set_against(text, codes)):
        if all(any(c in values for values in held.values()) for c in codes):
            for path in register.tables:
                both = [c for c in codes if c in held[path]]
                if len(both) >= 2:
                    shown = [c.upper() for c in codes]
                    return "fields", ident, (register.name(path), ", ".join(shown))
    if not worded:
        return None
    for first, second in _VERSUS.findall(text):
        if _times(first) == _times(second):
            return "same", ident, first
    times = _times(text)
    if times and register.checked and not _ORDER.search(text) and unit["kind"] != "item":
        events = absence_check._event_words(claim_place + " " + unit["context"],
                                            register.checked)
        export = register.tables[0] if register.tables else None
        for column in events:
            for row in register.rows.get(export, {}).get(ident, ())[:1]:
                value = next((v for k, v in row.items() if fold(k) == fold(column)), "")
                if _times(value) & times:
                    return "event", ident, column
    return None


def _number(token):
    if token.isdigit():
        return int(token)
    return _WORD_NUMBERS.get(fold(token))


def _record_noun(noun, register):
    word = fold(noun).replace("ø", "o").replace("æ", "ae")
    stems = list(_RECORD_NOUNS)
    key = re.split(r"[_\W]+", fold(register.key))[0] if register.key else ""
    if len(key) >= 4:
        stems.append(key[:max(4, len(key) - 1)])
    return any(word.startswith(s) for s in stems)


def _value_count(value, register):
    """{path: records} of the tables holding `value` as a whole cell."""
    want, out = _norm(value), {}
    for path in register.tables:
        n = sum(1 for ident in register.rows.get(path, {})
                if any(v == want for _, _, v in register.cells(path, ident)))
        if n:
            out[path] = n
    return out


def _count(unit, register):
    """(value, path, said, count, match) of a sentence counting the records with a quoted
    value (the quote nearest to the count) against the table that holds it, or None when
    they agree or it is not one."""
    if unit["kind"] != "sentence":
        return None
    text = unit["text"]
    held = []
    for m in _QUOTED.finditer(text):
        counts = _value_count(m.group("v").strip(" *"), register)
        if counts:
            held.append((m.start(), m.group("v").strip(" *"), counts))
    if not held:
        return None
    outside = _PAREN.sub(lambda m: " " * len(m.group(0)), text)
    for match in _COUNT.finditer(outside):
        said = _number(match.group("n"))
        if said is None or not _record_noun(match.group("noun"), register):
            continue
        _, value, counts = min(held, key=lambda h: abs(h[0] - match.start()))
        paths = list(counts)
        if len(paths) > 1:
            paths = [p for p in paths if absence_check._names(text, absence_check._stems(p))]
            if len(paths) != 1:
                return None
        if said == counts[paths[0]]:
            return None
        return value, paths[0], said, counts[paths[0]], match
    return None


def _blame_cut(text, said):
    """The text without its parentheses and clauses saying a source gives `said`."""
    number = re.compile(r"(?<![\d.,])%d(?![\d.,]\d)" % said)
    for paren in _PAREN.findall(text):
        if number.search(paren) and _SOURCE.search(paren):
            text = text.replace(paren, "", 1)
    parts = _CLAUSES.split(text)
    if len(parts) > 1:
        kept = [p for p in parts if not (number.search(p) and _SOURCE.search(p))]
        if kept and len(kept) < len(parts):
            for part in parts:
                if part not in kept:
                    text = re.sub(r"(?:,\s+|;\s+|\s+[\u2013\u2014]\s+)?" + re.escape(part), "",
                                  text, count=1)
    return text


def _verdicts(answer, contexts):
    registers = _registers(contexts)
    if not registers or not answer:
        return []
    out, covered = [], set()
    for unit in _units(answer):
        if unit["line"] in covered:
            continue
        for register in registers:
            verdict = _conflict(unit, register)
            if verdict:
                out.append(("conflict", unit, register, verdict))
                if unit["kind"] in ("section", "item"):
                    covered |= set(range(unit["start"], unit["end"]))
                break
            counted = _count(unit, register)
            if counted:
                out.append(("count", unit, register, counted))
                break
    return out


def found(answer, contexts):
    """[(kind, record or value, reason, detail)] of the answer's claims the tables' rows
    do not bear out; at most _MAX."""
    out = []
    for kind, _, register, verdict in _verdicts(_nfc(answer), contexts):
        if kind == "conflict":
            reason, ident, detail = verdict
            item = ("conflict", ident, reason, detail)
        else:
            value, path, said, count, _ = verdict
            item = ("count", value, "count", (register.name(path), said, count))
        if item not in out:
            out.append(item)
    return out[:_MAX]


def rule(items):
    parts = []
    for kind, what, reason, detail in items:
        if reason == "fields":
            parts.append(_RULE_PARTS["fields"] % (what, detail[0], detail[1]))
        elif reason == "same":
            parts.append(_RULE_PARTS["same"] % (what, detail))
        elif reason == "event":
            parts.append(_RULE_PARTS["event"] % (detail, what, what))
        else:
            parts.append(_RULE_PARTS["count"] % (detail[1], what, detail[0], detail[2]))
    return RULE % "; ".join(parts)


def _row_cells(line):
    return line.strip().strip("|").split("|")


def _cut_cell(cell, values):
    """The cell without its clauses naming one of `values`, or None when nothing is
    left."""
    parts = _CLAUSES.split(cell.strip())
    parts = [re.split(r",\s+", p) for p in parts]
    kept = []
    for group in parts:
        kept += [p for p in group if not any(_norm(v) in _norm(p) for v in values)]
    text = ", ".join(p.strip() for p in kept if p.strip(" *[]#0-9"))
    return text or None


def _fix_row(line, unit, verdict, register):
    """The row without its claim (None: the row goes)."""
    reason, ident, detail = verdict
    cells = _row_cells(line)
    own = [c for c in cells[1:] if _CONFLICT.search(c)]
    if own or reason != "fields":
        return None
    values = [v.strip() for v in detail[1].split(",")]
    claiming = [n for n, c in enumerate(cells) if n and
                sum(1 for v in values if _norm(v) in _norm(c)) >= 2]
    if len(claiming) != 1:
        return None
    cut = _cut_cell(cells[claiming[0]], values)
    cells[claiming[0]] = " %s " % (cut or "\u2013")
    return "|" + "|".join(cells) + "|"


def _drop_empty_tables(lines):
    out, block = [], []
    for line in lines + [None]:
        if line is not None and line.lstrip().startswith("|"):
            block.append(line)
            continue
        body = [b for b in block[1:] if not _SEPARATOR.fullmatch(b)]
        if body:
            out += block
        block = []
        if line is not None:
            out.append(line)
    return out


def _emptied_headings(lines, drop, cut):
    """Indexes of the headings whose section held a claim taken out and holds nothing
    else now (blank lines, rulers and a table's header row aside)."""
    out = set()
    touched = drop | cut
    for i, line in enumerate(lines):
        level = _level(line)
        if not level or i in drop:
            continue
        end, left, hit, in_table = i + 1, False, False, False
        while end < len(lines) and not (_level(lines[end]) and _level(lines[end]) <= level):
            n, text = end, lines[end]
            end += 1
            hit = hit or n in touched
            table = text.lstrip().startswith("|")
            first, in_table = table and not in_table, table
            if n in drop or not text.strip() or _RULER.match(text) or first or \
                    (table and _SEPARATOR.fullmatch(text)) or _level(text):
                continue
            left = True
        if hit and not left:
            out.add(i)
    return out


def _summary_rows(lines, drop, verdicts):
    """Table rows left behind by a section or list item taken out: naming only its record
    and calling it a contradiction (the summary's "| M-26-04420 | … ellentmondás |"; 50/8)."""
    whole = {}
    for kind, unit, register, verdict in verdicts:
        if kind == "conflict" and unit["kind"] in ("section", "item"):
            whole[verdict[1]] = register
    out = set()
    for n, line in enumerate(lines):
        if n in drop or not line.lstrip().startswith("|") or _SEPARATOR.fullmatch(line):
            continue
        for ident, register in whole.items():
            if set(_codes(line, register)[0]) == {ident} and \
                    _CONFLICT.search(" ".join(_row_cells(line)[1:])):
                out.add(n)
    return out


_CONJUNCTION = (r"(?:de|viszont|azonban|ám|pedig|noha|bár|but|while|whereas|however|aber|jedoch"
                r"|während|men|mens)\b")
_JOINED = re.compile(r"(,\s+(?=%s)|;\s+|\s+[\u2013\u2014]\s+)" % _CONJUNCTION, re.IGNORECASE)
_LEADS = re.compile(_CONJUNCTION, re.IGNORECASE)


def _bare(text, ident, own):
    """Whether the text gives nothing of its own beyond the record: no number left once
    the record, its own values, citations and a list marker are taken out."""
    rest = _ITEM.sub("", text, count=1)
    for code in absence_check.identifiers(rest):
        if code == ident or _norm(code) in own:
            rest = rest.replace(code, " ")
    return not re.search(r"\d", re.sub(r"\[\^?#?\d+\]", " ", rest))


def _top_split(text):
    """[separator, segment, separator, segment, …] of the text cut at its commas and
    semicolons outside brackets, not before a conjunction ("" before the first)."""
    out, depth, start, i = [""], 0, 0, 0
    while i < len(text):
        ch = text[i]
        depth += 1 if ch in "([" else -1 if ch in ")]" and depth else 0
        if ch in ",;" and not depth and text[i + 1:i + 2] == " " and \
                not _LEADS.match(text, i + 2):
            out += [text[start:i], text[i:i + 2]]
            start = i = i + 2
            continue
        i += 1
    return out + [text[start:]]


def _echo_piece(piece, ident, own, register):
    """The piece without its echo of a contradiction taken out for `ident`: the clause
    saying it ("…, de ellentmond a LIMS-adatnak"), or "" when the claim names the record
    itself ("M-26-04420 (műszer-azonosítási ellentmondás)"); the piece as it was when it
    names another record too, or gives something of its own."""
    if set(_codes(piece, register)[0]) != {ident} or not _CONFLICT.search(piece):
        return piece
    parts = _JOINED.split(piece)
    clauses = parts[0::2]
    hits = [k for k, c in enumerate(clauses) if _CONFLICT.search(c)]
    if not all(_bare(clauses[k], ident, own) for k in hits):
        return piece
    if 0 in hits or any(ident in absence_check.identifiers(clauses[k]) for k in hits):
        return "" if _bare(piece, ident, own) else piece
    out = clauses[0]
    for k in range(1, len(clauses)):
        if k not in hits:
            out += parts[2 * k - 1] + clauses[k]
    return out


def _echoes(lines, drop, verdicts):
    """(lines to drop, list items among them, lines cut) for what still calls a record a
    contradiction after its claim was taken out, with nothing of its own (no number, no
    value but the record's): a list item, a bold title left with nothing under it, a
    clause or an enumerated piece (50/8: "**M-26-04420 – analizátor/hűtő ellentmondás:**"
    over taken-out lines, "…, de ellentmond a LIMS-adatnak", the summary's "M-26-04423
    (…), M-26-04420 (műszer-azonosítási ellentmondás)")."""
    idents = {}
    for kind, _, register, verdict in verdicts:
        if kind == "conflict":
            idents.setdefault(verdict[1], register)
    out, items, cut = set(), [], set()
    for n, line in enumerate(lines):
        if n in drop or n in out or not line.strip() or _level(line) or _FOOTNOTE.match(line) \
                or line.lstrip().startswith("|"):
            continue
        named = absence_check.identifiers(line)
        for ident, register in idents.items():
            if ident not in named:
                continue
            own = {value for path in register.tables for _, _, value in register.cells(path, ident)}
            if _ITEM.match(line) or _TITLE.match(line):
                end = _item_end(lines, n)
                whole = "\n".join(lines[n:end])
                after = next((k for k in range(end, len(lines))
                              if lines[k].strip() and k not in drop), None)
                alone = _ITEM.match(line) or after is None or _stops_item(lines[after]) or \
                    _BOLD_START.match(lines[after])
                head = _ITEM.sub("", line, count=1)
                if alone and set(_codes(whole, register)[0]) == {ident} and \
                        _CONFLICT.search(line) and _bare(whole, ident, own) and \
                        (_TITLE.match(line) or _echo_piece(head, ident, own, register) == ""):
                    out |= set(range(n, end))
                    if _ITEM.match(line):
                        items.append({"start": n})
                    break
            pieces, changed = [], False
            for sentence in _SENTENCES.split(line):
                parts = _top_split(sentence)
                for k in range(1, len(parts), 2):
                    piece = _echo_piece(parts[k], ident, own, register)
                    changed = changed or piece != parts[k]
                    parts[k] = piece
                text = parts[1]
                for k in range(3, len(parts), 2):
                    if parts[k].strip():
                        text += (parts[k - 1] if text.strip() else "") + parts[k]
                pieces.append(text)
            if changed:
                line = lines[n] = " ".join(p for p in pieces if p.strip())
                cut.add(n)
    return out, items, cut


def _single_rulers(lines):
    """One ruler where taking a section out left two in a row (blank lines between)."""
    out = []
    for line in lines:
        if _RULER.match(line):
            last = next((x for x in reversed(out) if x.strip()), None)
            if last is not None and _RULER.match(last):
                continue
        out.append(line)
    return out


def _orphan_footnotes(lines, drop, removed, verdicts):
    """Footnote lines left behind: naming only records whose claim was taken out, or
    marked by a note that only a removed line carried."""
    if not removed:
        return set()
    register = verdicts[0][2]
    out = set()
    for n, line in enumerate(lines):
        if n in drop or not _FOOTNOTE.match(line):
            continue
        named = set(_codes(line, register)[0])
        marker = _MARK.match(line)
        marker = marker.group(1) if marker else ""
        gone = marker and any(marker in lines[d] for d in drop) and not any(
            marker in other for m, other in enumerate(lines)
            if m not in drop and m != n and not _FOOTNOTE.match(other))
        if (named and named <= removed) or gone:
            out.add(n)
    return out


def _siblings(lines, start):
    """(starts of the list items on the level of the item at `start`, the line after the
    last one's end): same kind of marker (numbered or bullet), same indent."""
    base, numbered = _indent(lines[start]), bool(_NUMBERED.match(lines[start]))

    def same(line):
        return _indent(line) == base and bool(_ITEM.match(line)) and \
            bool(_NUMBERED.match(line)) == numbered

    before, j = [], start - 1
    while j >= 0:
        line = lines[j]
        if line.strip():
            if _stops_item(line):
                break
            if not same(line) and _indent(line) <= base:
                # the paragraph under an earlier title-only item
                owner = next((s for s in range(j - 1, -1, -1) if same(lines[s])), None)
                if owner is None or _item_end(lines, owner) <= j:
                    break
                j = owner
                continue
            if same(line):
                before.append(j)
        j -= 1
    after, j, blank = [], _item_end(lines, start), False
    while j < len(lines):
        line = lines[j]
        if not line.strip():
            blank = True
        else:
            if _stops_item(line):
                break
            if same(line):
                after.append(j)
                j, blank = _item_end(lines, j), False
                continue
            elif _indent(line) <= base and blank:
                break
            blank = False
        j += 1
    starts = sorted(before) + [start] + after
    return starts, _item_end(lines, starts[-1])


def _renumber(lines, drop, items):
    """Numbered headings and list items after a dropped one counted on, and a count of
    the list's items elsewhere in the answer ("3 eltérés") set to what is left."""
    shifts = {}
    for n in sorted(drop):
        match = _NUMBERED_HEADING.match(lines[n])
        if not match:
            continue
        level = _level(lines[n])
        for m in range(n + 1, len(lines)):
            if _level(lines[m]) and _level(lines[m]) < level:
                break
            if _level(lines[m]) == level and m not in drop and _NUMBERED_HEADING.match(lines[m]):
                shifts[m] = shifts.get(m, 0) + 1
    tallied = {}
    for unit in items:
        starts, last_end = _siblings(lines, unit["start"])
        if _NUMBERED.match(lines[unit["start"]]):
            for s in starts:
                if s > unit["start"] and s not in drop:
                    shifts[s] = shifts.get(s, 0) + 1
        tallied[tuple(starts)] = (len(starts), sum(1 for s in starts if s in drop),
                                  starts[0], last_end)
    for n, shift in shifts.items():
        match = _NUMBERED_HEADING.match(lines[n]) or _NUMBERED.match(lines[n])
        if match and int(match.group(2)) - shift >= 1:
            lines[n] = lines[n][:match.start(2)] + str(int(match.group(2)) - shift) + \
                lines[n][match.end(2):]
    for total, gone, first, last_end in tallied.values():
        if total - gone < 1:
            continue
        for n, line in enumerate(lines):
            if n in drop or first <= n < last_end or line.lstrip().startswith("|"):
                continue
            for match in reversed(list(_COUNT.finditer(line))):
                noun = fold(match.group("noun"))
                if _number(match.group("n")) == total and \
                        any(noun.startswith(stem) for stem in _TALLIED):
                    line = line[:match.start("n")] + str(total - gone) + line[match.end("n"):]
            lines[n] = line


def fix(answer, contexts, lang):
    """(answer, note): the claims the tables' rows do not bear out taken out (a heading's
    section, a table row or the clause of its cell, a sentence), a wrong count set right
    with the clause blaming a source for it; note says it in the answer's language. The
    answer unchanged and note "" when there is none."""
    verdicts = _verdicts(_nfc(answer), contexts)
    if not verdicts:
        return answer, ""
    answer = _nfc(answer)
    lines = answer.split("\n")
    drop, said, cut = set(), [], set()
    removed, items = set(), []
    words = _NOTES.get(lang) or _NOTES["English"]
    for kind, unit, register, verdict in verdicts:
        if kind == "conflict":
            reason, ident, detail = verdict
            removed.add(ident)
            if unit["kind"] == "item":
                drop |= set(range(unit["start"], unit["end"]))
                items.append(unit)
            elif unit["kind"] == "section":
                drop |= set(range(unit["start"], unit["end"]))
            elif unit["kind"] == "row":
                fixed = _fix_row(lines[unit["line"]], unit, verdict, register)
                if fixed is None:
                    drop.add(unit["line"])
                else:
                    lines[unit["line"]] = fixed
            else:
                line = lines[unit["line"]].replace(unit["text"], "", 1)
                # a sentence after it that names no record only draws its conclusion
                # ("A bejelentés tehát … ellentmondásban áll")
                for rest in _SENTENCES.split(line):
                    if rest.strip() and _CONFLICT.search(rest) and \
                            not _codes(rest, register)[0]:
                        line = line.replace(rest, "", 1)
                lines[unit["line"]] = line
                cut.add(unit["line"])
            if any(ident in s for s in said):
                continue
            if reason == "fields":
                item = words["fields"] % (ident, detail[0], detail[1])
            elif reason == "same":
                item = words["same"] % (ident, detail)
            else:
                item = words["event"] % (ident, detail)
        else:
            value, path, number, count, match = verdict
            sentence = unit["text"]
            fixed = sentence[:match.start("n")] + str(count) + sentence[match.end("n"):]
            fixed = _blame_cut(fixed, number)
            lines[unit["line"]] = lines[unit["line"]].replace(sentence, fixed, 1)
            item = words["count"] % (value, register.name(path), count, number)
        if item not in said:
            said.append(item)
    original = answer.split("\n")
    drop |= _summary_rows(lines, drop, verdicts)
    echoed, echo_items, echo_cut = _echoes(lines, drop, verdicts)
    drop |= echoed
    items += echo_items
    cut |= echo_cut
    for n in cut:
        line = lines[n]
        if not re.sub(r"[\s*_>\-#|.:]+", "", line):
            drop.add(n)
            continue
        indent = re.match(r"[ \t]*", original[n]).group(0)
        lines[n] = indent + re.sub(r"[ \t]{2,}", " ", line).strip()
    drop |= _emptied_headings(lines, drop, cut)
    drop |= _orphan_footnotes(lines, drop, removed, verdicts)
    _renumber(lines, drop, items)
    kept = _drop_empty_tables([line for n, line in enumerate(lines) if n not in drop])
    kept = _single_rulers(kept)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return text, words["head"] % "; ".join(said)
