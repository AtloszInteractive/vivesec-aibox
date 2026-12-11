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
    rows and one table holds both of them (two fields or two events), or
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
_ORDER = re.compile(r"el[oő]tt|megel[oő]z|k[eé]s[oő]bb|id[oő]rend|before|after|preced\w*"
                    r"|chronolog\w*|\bvor\b|\bnach\b|reihenfolge|\bf[oø]r\b|\befter\b"
                    r"|r[aæ]kkef[oø]lge", re.IGNORECASE)
_TIME = re.compile(r"(?<![\d:.,])(\d{1,2})[:.](\d{2})(?![\d:]|[.,]\d)")
_VERSUS = re.compile(r"(?<![\d:])(\d{1,2}:\d{2})(?![\d])[^|;\n]{0,60}?(?:\bvs\.?|\bkontra\b"
                     r"|\bversus\b|\u2260|<>)\s[^|;\n]{0,60}?(?<![\d:])(\d{1,2}:\d{2})(?!\d)",
                     re.IGNORECASE)
_HEADING = re.compile(r"^\s*(#{1,6})\s")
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


def _units(answer):
    """[{kind, start, end, text, context, line, cells?}]: the answer's heading sections
    (a heading naming a record, with its body), table rows and sentences."""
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


def _conflict(unit, register):
    """(reason, record, detail) when the unit claims a contradiction the rows do not bear
    out, else None."""
    text = unit["text"]
    claim_place = unit["context"] if unit["kind"] == "section" else text
    if unit["kind"] == "section":
        records, _ = _codes(unit["context"], register)
        if not _CONFLICT.search(unit["context"]):
            return None
    else:
        records, _ = _codes(text, register)
        if not (_CONFLICT.search(text) or _CONFLICT.search(unit["context"])):
            return None
    if len(set(records)) != 1:
        return None
    ident = records[0]
    if ident not in register.records or ident in register.flagged:
        return None
    _, codes = _codes(text, register)
    codes = list(dict.fromkeys(_norm(c) for c in codes))
    if len(codes) >= 2:
        held = {path: {value for _, _, value in register.cells(path, ident)}
                for path in register.tables}
        if all(any(c in values for values in held.values()) for c in codes):
            for path in register.tables:
                both = [c for c in codes if c in held[path]]
                if len(both) >= 2:
                    shown = [c.upper() for c in codes]
                    return "fields", ident, (register.name(path), ", ".join(shown))
    for first, second in _VERSUS.findall(text):
        if _times(first) == _times(second):
            return "same", ident, first
    times = _times(text)
    if times and register.checked and not _ORDER.search(text):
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
                if unit["kind"] == "section":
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
    words = _NOTES.get(lang) or _NOTES["English"]
    for kind, unit, register, verdict in verdicts:
        if kind == "conflict":
            reason, ident, detail = verdict
            if unit["kind"] == "section":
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
    for n in cut:
        line = lines[n]
        if not re.sub(r"[\s*_>\-#|.:]+", "", line):
            drop.add(n)
            continue
        indent = re.match(r"[ \t]*", original[n]).group(0)
        lines[n] = indent + re.sub(r"[ \t]{2,}", " ", line).strip()
    drop |= _emptied_headings(lines, drop, cut)
    kept = _drop_empty_tables([line for n, line in enumerate(lines) if n not in drop])
    kept = _single_rulers(kept)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return text, words["head"] % "; ".join(said)
