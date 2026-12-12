"""A record the answer says is missing from a file, while the file holds it (41/3, AD6).

UC29 ("which sample has no handling log entry, or one contradicting the LIMS?"): the
full review read the log's file in excerpts, and its reading said "the excerpts have no
entry for M-26-04418…M-26-04425". The answer turned that into "complete absence from
the event log" for samples the log does hold (and quoted the log's own rows for one of
them, "M-26-04423 arrival 10:20 [#2]"), or into "missing arrival" for samples whose
arrival the log writes. The box compared both tables over every row (register_compare)
and found one sample missing (M-26-04425).

Here a missing claim of the answer comes from matching identifiers, not from the
model's summary: a sentence or table row writing an identifier (a range "M-26-04418–
M-26-04424" too) with a missing word ("hiányzik", "nincs bejegyzés", "teljes hiány",
"missing", "fehlt", "mangler"), about a file the sources have (its name or a passage of
it cited, in the row, its table header or the heading above). The claim is contradicted
when:

- the register comparison (its "register" record) has the identifier in both tables,
  for a claim about the whole record, or has checked that every record in both has
  the event the claim says is missing ("beérkezés" for the "beerkezes" column);
- a passage of that file holds a row with the identifier as a whole field (its key;
  a code inside a field's text, "tetel: T-100 többlettétel", is not);
- the answer itself cites a row of that file for the identifier elsewhere.

The answer is asked again with RULE and noted under it when it still does; the
identifiers the box found missing stay as they are. A summary table cell left empty
(every other row fills its column) is asked about too. 42/2 (AE4, the .59 retest: the
note stood under eight wrong rows): a claim the complete register comparison
contradicts is taken out after the second call instead (`repair`), and the box's own
comparison is written in its place. Stdlib only.
"""
import re
import unicodedata

LABEL = "(missing record the source holds: asked again)"
NOTED_LABEL = "(missing record the source holds: noted)"

_MAX = 12
_MAX_RANGE = 60
_ID = r"[A-Z][A-Z0-9]{0,6}(?:-[A-Z0-9]{1,10}){1,3}"
_ID_RE = re.compile(r"(?<![\w-])(%s)(?![\w]|-[A-Z0-9])" % _ID)
_RANGE = re.compile(r"(?<![\w-])(%s)\s*(?:[\u2013\u2014]|-(?=\s)|\.{2,3}|\u2026|-?t[oó]l\b"
                    r"|\bto\b|\bbis\b|\btil\b)\s*(%s)(?![\w]|-[A-Z0-9])" % (_ID, _ID))
_WHOLE = re.compile(
    r"teljes(?:en)?\s+hi[aá]ny|nincs\s+(?:egyetlen\s+)?(?:[\w-]*bejegyz|sor|nyom|adat)|egy[aá]ltal[aá]n"
    r"|nem\s+szerepel|nem\s+tal[aá]lhat|completely|entirely|at\s+all|\bno\s+(?:entr|record|row)"
    r"|not\s+(?:in|found|listed|present)\b|g[aä]nzlich|v[oö]llig|kein(?:e|en)?\s+(?:eintr|zeile)"
    r"|nicht\s+(?:enthalten|vorhanden)|slet\s+ikke|\bhelt\b|\bingen\s+(?:post|r[aæ]kke)"
    r"|findes\s+ikke", re.IGNORECASE)
_ABSENT = re.compile(
    r"hi[aá]ny|nincs(?:en(?:ek)?)?\b|nem\s+szerepel|nem\s+tal[aá]lhat|kimaradt|nem\s+r[oö]gz[ií]t"
    r"|missing|absent|\bno\s+(?:entr|record|row|event)|not\s+(?:in|found|listed|recorded|present)"
    r"|\black|fehl|kein(?:e|en)?\s+(?:eintr|zeile|ereignis)|nicht\s+(?:enthalten|vorhanden|erfasst)"
    r"|mangl|\bingen\s+(?:post|r[aæ]kke|h[aæ]ndelse)|findes\s+ikke", re.IGNORECASE)
_NOT_ABSENT = re.compile(r"\bnem\s+hi[aá]ny|\bnincs\s+hi[aá]ny|\bnot\s+missing|\bnone\s+missing"
                         r"|\bfehlt\s+nicht|\bmangler\s+ikke", re.IGNORECASE)
_TIME_OR_VALUE = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d+[.,]\d+\b")
_CITE = re.compile(r"\[#(\d+)\]")
_TOTAL_ROW = re.compile(r"(?:osszes|osszeg|total|sum|gesamt|i\s+alt|\u03a3)")

RULE = ("MISSING RECORD THE SOURCE HOLDS: your previous answer says %s missing from %s, but "
        "%s. A record is missing from a file only when no row of the file has its "
        "identifier: take that from the register comparison the box computed over every "
        "row (its \"In both tables\" list holds the records both files have), never from "
        "what a passage or a file reading happened to show. Write the answer again from the "
        "start; name as missing only the records the comparison or the file lacks, and "
        "say for the others what the file writes.")
EMPTY_RULE = ("EMPTY CELLS: your previous answer leaves %s empty in its table, while the "
              "other rows fill that column. Write the value from the sources in every cell, "
              "or say in the cell that the source gives none.")

_NOTES = {
    "Hungarian": "A válasz hiányzónak jelöli, pedig a forrás tartalmazza: %s. A hiányt a két "
                 "tábla azonosítóinak összevetése dönti el; ellenőrizze a forrásban.",
    "German": "Die Antwort nennt als fehlend, obwohl die Quelle es enthält: %s. Ob ein "
              "Datensatz fehlt, entscheidet der Abgleich der Kennungen beider Tabellen; bitte "
              "prüfen Sie dies in der Quelle.",
    "Danish": "Svaret angiver som manglende, selv om kilden indeholder det: %s. Om en post "
              "mangler, afgøres ved at sammenholde de to tabellers id'er; kontrollér det i "
              "kilden.",
    "English": "The answer gives as missing, although the source holds it: %s. Whether a "
               "record is missing is decided by matching the identifiers of the two tables; "
               "please check it in the source.",
}
_EMPTY_NOTES = {
    "Hungarian": "A válasz táblázatában üres cella maradt: %s.",
    "German": "In der Tabelle der Antwort ist eine Zelle leer geblieben: %s.",
    "Danish": "I svarets tabel er en celle tom: %s.",
    "English": "A cell of the answer's table was left empty: %s.",
}
_WHY = {
    "register": "the box's comparison has it in both tables",
    "event": "the box's comparison checked that it has that event",
    "row": "a passage of the file holds its row",
    "cited": "the answer itself cites a row of the file for it",
}
_WHY_HU = {
    "register": "a doboz összevetése szerint mindkét táblában szerepel",
    "event": "a doboz összevetése szerint ez az esemény megvan hozzá",
    "row": "a fájl egy részlete tartalmazza a sorát",
    "cited": "a válasz maga idéz hozzá sort a fájlból",
}
_WHY_DE = {
    "register": "laut dem Abgleich der Box in beiden Tabellen",
    "event": "laut dem Abgleich der Box ist dieses Ereignis erfasst",
    "row": "ein Ausschnitt der Datei enthält seine Zeile",
    "cited": "die Antwort zitiert selbst eine Zeile der Datei dazu",
}
_WHY_DA = {
    "register": "ifølge boksens sammenholdelse i begge tabeller",
    "event": "ifølge boksens sammenholdelse er denne hændelse registreret",
    "row": "et uddrag af filen indeholder rækken",
    "cited": "svaret citerer selv en række fra filen for den",
}
_WHYS = {"Hungarian": _WHY_HU, "German": _WHY_DE, "Danish": _WHY_DA}


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _base(path):
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1]


def _stems(path):
    """The name stems of a file ("UC29__mintakezelesi_esemenyek_2026-11-12.csv":
    "mintakez", "esemen"), to find it named in a sentence."""
    name = fold(_base(path)).rsplit(".", 1)[0]
    words = [w for w in re.split(r"[^a-z]+", name) if len(w) >= 4]
    return {w[:max(4, len(w) - 3)] for w in words if not re.fullmatch(r"uc|v|ver\w*", w)}


def _names(text, stems):
    words = re.findall(r"[a-z]{4,}", fold(text))
    return any(w.startswith(s) for w in words for s in stems)


def _expand(first, last):
    """The identifiers of a range "M-26-04418–M-26-04424", or [first, last]."""
    a, b = re.match(r"(.*?)(\d+)$", first), re.match(r"(.*?)(\d+)$", last)
    if a and b and a.group(1) == b.group(1) and len(a.group(2)) == len(b.group(2)):
        lo, hi = int(a.group(2)), int(b.group(2))
        if 0 <= hi - lo <= _MAX_RANGE:
            width = len(a.group(2))
            return ["%s%0*d" % (a.group(1), width, n) for n in range(lo, hi + 1)]
    return [first, last]


def identifiers(text):
    out = []
    for match in _RANGE.finditer(text):
        out += _expand(match.group(1), match.group(2))
    for match in _ID_RE.finditer(_RANGE.sub(" ", text)):
        out.append(match.group(1))
    return list(dict.fromkeys(i for i in out if re.search(r"\d", i)))


def _heading(lines, i):
    for j in range(i - 1, max(-1, i - 40), -1):
        line = lines[j].strip()
        if line.startswith("#") or re.fullmatch(r"\*\*[^*]+\*\*:?", line):
            return line
    return ""


def _table_header(lines, i):
    if not lines[i].lstrip().startswith("|"):
        return ""
    j = i
    while j > 0 and lines[j - 1].lstrip().startswith("|"):
        j -= 1
    return lines[j] if j < i else ""


def _units(answer):
    """[(text, table header, heading, line number)]: the sentences and table rows of
    the answer."""
    lines = _nfc(answer).split("\n")
    out = []
    for i, line in enumerate(lines):
        if not line.strip() or re.fullmatch(r"[\s|:\-]+", line):
            continue
        header, heading = _table_header(lines, i), _heading(lines, i)
        if line.lstrip().startswith("|"):
            out.append((line, header, heading, i))
        else:
            for sentence in _SENTENCES.split(line):
                out.append((sentence, header, heading, i))
    return out


_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ*])")


_CLAUSE = re.compile(r",\s+(?=(?:de|és|valamint|viszont|but|and|while|whereas|aber|und|während"
                     r"|men|og|mens)\b)|;\s+|\s+[\u2013\u2014]\s+(?!%s)" % _ID)


def _claims(answer):
    """[(claim text, identifiers, table header and heading, line number, sentence or
    row)] of the answer's missing claims: a table row whose own cells or header say
    missing (identifiers from its first cell, else the row), or the clause of a sentence
    saying it (identifiers from it, else from the clause before)."""
    out = []
    for text, header, heading, line in _units(answer):
        if _NOT_ABSENT.search(text):
            continue
        if text.lstrip().startswith("|"):
            if not (_ABSENT.search(text) or _ABSENT.search(header)):
                continue
            first = text.strip().strip("|").split("|")[0]
            ids = identifiers(first) or identifiers(text)
            out.append((text, ids, header + " " + heading, line, text))
            continue
        clauses = _CLAUSE.split(text)
        for i, clause in enumerate(clauses):
            if not _ABSENT.search(clause):
                continue
            ids = identifiers(clause) or (identifiers(clauses[i - 1]) if i else [])
            out.append((clause, ids, heading, line, text))
    return out


def absent_claim(text):
    """True for a text saying something is missing (not "nincs hiány")."""
    return bool(_ABSENT.search(text or "")) and not _NOT_ABSENT.search(text or "")


class _Facts:
    def __init__(self, contexts):
        self.paths = {}       # passage number: path (the box's own passages left out)
        self.rows = {}        # path: [row text]
        self.registers = []
        for n, context in enumerate(contexts or (), 1):
            path = context.get("source_path") or ""
            if isinstance(context.get("register"), dict):
                self.registers.append(context["register"])
                continue
            if context.get("origin") == "register-compare" or not path:
                continue
            self.paths[n] = path
            for row in _nfc(context.get("text")).split("\n"):
                if _ID_RE.search(row) and not _ABSENT.search(row):
                    self.rows.setdefault(path, []).append(row)
        self.files = sorted(set(self.paths.values())
                            | {p for r in self.registers for p in r.get("tables") or ()})
        # a name stem counts when it names one file only ("esemen", not "mintakeze")
        owners = {}
        for path in self.files:
            for stem in _stems(path):
                owners.setdefault(stem, set()).add(path)
        self.stems = {path: {s for s in _stems(path) if len(owners[s]) == 1}
                      for path in self.files}

    def targets(self, *places):
        """The files a claim is about: cited or named in the first of `places` that
        has any; of the named ones, the one named nearest to the missing word."""
        for where in places:
            found = {self.paths.get(int(n)) for n in _CITE.findall(where)} - {None}
            named = {}
            absent = _ABSENT.search(where)
            at = absent.start() if absent else 0
            for match in re.finditer(r"[a-z]{4,}", fold(where)):
                for path, stems in self.stems.items():
                    if any(match.group().startswith(s) for s in stems):
                        named[path] = min(named.get(path, 10 ** 6), abs(match.start() - at))
            if named:
                nearest = min(named.values())
                return {p for p, d in named.items() if d == nearest}
            if found:
                return found
        return set()

    def known(self, ident, targets):
        """(register, True when the register knows the identifier) of the first register
        comparing one of `targets`; (None, False) when none does."""
        for register in self.registers:
            if set(register.get("tables") or ()) & targets:
                ids = set(register.get("shared") or ())
                for only in (register.get("only") or {}).values():
                    ids |= set(only)
                return register, ident in ids
        return None, False


def _cited_rows(answer, facts):
    """{(identifier, path)} of the answer's lines that cite a row of a file for an
    identifier: a time or a value with the citation, no missing word."""
    out = set()
    for text, _, _, _ in _units(answer):
        if _ABSENT.search(text) or not _TIME_OR_VALUE.search(_ID_RE.sub(" ", text)):
            continue
        paths = {facts.paths.get(int(n)) for n in _CITE.findall(text)} - {None}
        for ident in identifiers(text):
            for path in paths:
                out.add((ident, path))
    return out


def _event_words(text, columns):
    words = re.findall(r"[a-z]{4,}", fold(text))
    return [c for c in columns
            if any(w.startswith(fold(c)[:max(4, len(c) - 2)]) for w in words)]


def _keyed(row, ident):
    """Whether a passage row holds `ident` as a whole field ("minta_id: M-26-04423;", a
    table cell "| EF-03 |"), the key of its record; a code inside a field's text ("tetel:
    T-100 többlettétel", another client's invoice line) is no record of it (UC39)."""
    for cell in re.split(r"[;|]", row):
        cell = re.sub(r"^\s*(?:[-*]\s+)?(?:[^:\s][^:]{0,40}:\s+)?", "", cell).strip(" *`\"'")
        if cell == ident:
            return True
    return False


def _verdicts(answer, contexts):
    """[(identifier, file name, reason, register or None, line number, sentence or row)]
    of each identifier of the answer's missing claims the sources contradict."""
    facts = _Facts(contexts)
    if not facts.files or not answer:
        return []
    cited = None
    out = []
    for claim, idents, around, line, unit in _claims(answer):
        targets = facts.targets(claim, around)
        if not idents or not targets:
            continue
        # the whole record ("teljes hiány", "nincs bejegyzés"), not one step of it
        whole = bool(_WHOLE.search(claim) or _WHOLE.search(around))
        for ident in idents:
            register, known = facts.known(ident, targets)
            if register is not None and not known:
                continue  # not a record of the compared tables ("KA-01")
            reason = None
            if register is not None and register.get("complete") is not False:
                only = set()
                for ids in (register.get("only") or {}).values():
                    only |= set(ids)
                if ident in only:
                    continue  # the box found it missing itself
                events = _event_words(claim + " " + around, register.get("checked") or ())
                if events and ident not in set(register.get("gaps") or ()):
                    reason = "event"
                elif whole and not events:
                    reason = "register"
            if reason is None and whole:
                if any(_keyed(row, ident) for path in targets
                       for row in facts.rows.get(path, ())):
                    reason = "row"
                else:
                    if cited is None:
                        cited = _cited_rows(answer, facts)
                    if any((ident, path) in cited for path in targets):
                        reason = "cited"
            if reason:
                out.append((ident, _base(sorted(targets)[0]), reason,
                            register if reason in ("register", "event") else None,
                            line, unit))
    return out


def found(answer, contexts):
    """[(identifier, file name, reason)] of the answer's missing claims the sources
    contradict; reason is a key of _WHY."""
    out = []
    for ident, name, reason, _, _, _ in _verdicts(answer, contexts):
        if not any(o[0] == ident for o in out):
            out.append((ident, name, reason))
    return out[:_MAX]


FIXED_LABEL = "(missing record the source holds: corrected by the box)"

_BOX = {
    "Hungarian": {
        "head": "**A doboz összevetése** (a(z) %s és a(z) %s minden sora, azonosító: %s): "
                "%d rekord mindkét táblában szerepel.",
        "only": "Csak a(z) %s fájlban van, a(z) %s fájlból hiányzik: %s.",
        "none": "nincs ilyen",
        "conflict": "Ellentmondó bejegyzés: %s – %s: „%s” = %s; %s: %s.",
        "gap": "A(z) %s fájlban nincs „%s” esemény ehhez: %s.",
        "removed": "A válasz ennek ellentmondó hiány-állítását (%s) a doboz törölte.",
    },
    "German": {
        "head": "**Abgleich der Box:** %s und %s wurden Zeile für Zeile verglichen "
                "(Kennung: %s); %d Datensätze stehen in beiden Tabellen.",
        "only": "Nur in %s, fehlt in %s: %s.",
        "none": "keine",
        "conflict": "Widersprüchlicher Eintrag: %s – %s: \"%s\" = %s; %s: %s.",
        "gap": "%s hat kein Ereignis \"%s\" für: %s.",
        "removed": "Die widersprechenden Fehlt-Angaben der Antwort (%s) hat die Box "
                   "entfernt.",
    },
    "Danish": {
        "head": "**Boksens sammenholdelse:** alle rækker i %s og %s er sammenholdt "
                "(id: %s); %d poster findes i begge tabeller.",
        "only": "Kun i %s, mangler i %s: %s.",
        "none": "ingen",
        "conflict": "Modstridende post: %s – %s: \"%s\" = %s; %s: %s.",
        "gap": "%s har ingen hændelse \"%s\" for: %s.",
        "removed": "Svarets modstridende påstande om manglende poster (%s) er fjernet af "
                   "boksen.",
    },
    "English": {
        "head": "**The box's comparison:** every row of %s and %s was compared "
                "(identifier: %s); %d records are in both tables.",
        "only": "Only in %s, missing from %s: %s.",
        "none": "none",
        "conflict": "Contradicting entry: %s – %s: \"%s\" = %s; %s: %s.",
        "gap": "%s has no \"%s\" event for: %s.",
        "removed": "The answer's claims of missing records against it (%s) were removed "
                   "by the box.",
    },
}


def box_statement(register, lang, removed=()):
    """The box's own comparison, in the answer's language (42/2)."""
    words = _BOX.get(lang) or _BOX["English"]
    tables = list(register.get("tables") or ())
    names = list(register.get("names") or [_base(p) for p in tables])
    if len(tables) < 2 or len(names) < 2:
        return ""
    only = {}
    for path, ids in (register.get("only") or {}).items():
        only[path] = ids
        only.setdefault(_base(path), ids)
    only = {path: only.get(path) or only.get(_base(path)) for path in tables}
    a, b = names[0], names[1]
    lines = [words["head"] % (a, b, register.get("key") or "?", len(register.get("shared")
                                                                   or ()))]
    if not register.get("key"):
        lines[0] = re.sub(r", azonosító: \?|\s\((?:Kennung|id|identifier): \?\)", "", lines[0])
    lines.append("- " + words["only"] % (a, b, ", ".join(only.get(tables[0]) or ())
                                         or words["none"]))
    if only.get(tables[1]):
        lines.append("- " + words["only"] % (b, a, ", ".join(only[tables[1]])))
    for conflict in register.get("conflicts") or ():
        lines.append("- " + words["conflict"] % (conflict.get("id"), a, conflict.get("column"),
                                                 conflict.get("value"), b,
                                                 conflict.get("other")))
    if register.get("gaps"):
        lines.append("- " + words["gap"] % (b, " / ".join(register.get("checked") or ()),
                                            ", ".join(register["gaps"])))
    if removed:
        lines.append(words["removed"] % ", ".join(removed))
    return "\n".join(lines)


def _rewrite_row(row, keep):
    """The row with its first cell holding only `keep`."""
    cells = row.strip().strip("|").split("|")
    cells[0] = " " + ", ".join("**%s**" % k if "**" in cells[0] else k for k in keep) + " "
    return "|" + "|".join(cells) + "|"


def repair(answer, contexts, lang):
    """42/2 (AE4): the answer's claims that a record is missing, where the box's complete
    comparison of the two tables has it, go (a table row, a sentence; a row naming also a
    record the box found missing keeps that one), and the box's own comparison stands
    where the first of them stood. (answer, [identifiers removed]); the answer unchanged
    when no such claim is left."""
    verdicts = [v for v in _verdicts(answer, contexts)
                if v[3] is not None and v[3].get("complete")]
    if not verdicts:
        return answer, []
    lines = _nfc(answer).split("\n")
    wrong = {}
    for ident, _, _, register, line, unit in verdicts:
        wrong.setdefault((line, unit), (register, set()))[1].add(ident)
    # the same record called missing from the same file elsewhere in the answer (a
    # summary row "Nincs eseménynapló-bejegyzése") goes with it
    proven = {(v[0], v[1]) for v in verdicts}
    facts = _Facts(contexts)
    for claim, idents, around, line, unit in _claims(answer):
        names = {_base(p) for p in facts.targets(claim, around)}
        hit = {i for i in idents if any((i, n) in proven for n in names)}
        if hit:
            wrong.setdefault((line, unit), (verdicts[0][3], set()))[1].update(hit)
    removed, first, register = [], None, verdicts[0][3]
    drop_lines, cut = set(), {}
    for (line, unit), (_, idents) in sorted(wrong.items()):
        first = line if first is None else min(first, line)
        removed += [i for i in idents if i not in removed]
        if unit.lstrip().startswith("|"):
            head = unit.strip().strip("|").split("|")[0]
            keep = [i for i in identifiers(head) or identifiers(unit) if i not in idents]
            if keep:
                lines[line] = _rewrite_row(lines[line], keep)
            else:
                drop_lines.add(line)
        else:
            cut.setdefault(line, []).append(unit)
    for line, units in cut.items():
        text = lines[line]
        indent = re.match(r"[ \t]*", text).group(0)
        for unit in units:
            text = text.replace(unit, "", 1)
        text = indent + re.sub(r"\s{2,}", " ", text).strip()
        level = re.match(r"\s*(#{1,6})\s", lines[line])
        if level and not identifiers(text):
            # 44/4: a heading that named the record: its section was about it
            end = line + 1
            while end < len(lines) and not re.match(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*$",
                                                    lines[end]):
                deeper = re.match(r"\s*(#{1,6})\s", lines[end])
                if deeper and (len(deeper.group(1)) <= len(level.group(1)) or
                               identifiers(lines[end])):
                    break
                end += 1
            drop_lines.update(range(line, end))
        elif not re.sub(r"[\s*_>\-#|.:]+", "", text):
            drop_lines.add(line)
        else:
            lines[line] = text
    # a table left with its header only goes too
    rest = [(i, line) for i, line in enumerate(lines) if i not in drop_lines]
    kept, block = [], []
    for item in rest + [(len(lines), "")]:
        if item[1].lstrip().startswith("|"):
            block.append(item)
            continue
        body = [b for b in block[1:] if not re.fullmatch(r"[\s|:\-]+", b[1])]
        if body or not block:
            kept += block
        block = []
        if item[0] < len(lines):
            kept.append(item)
    # after the table or paragraph of the first wrong claim
    end = first
    while end + 1 < len(lines) and lines[end + 1].strip():
        end += 1
    statement = box_statement(register, lang, removed)
    result, placed = [], False
    for i, line in kept:
        if not placed and i > end:
            result += ["", statement, ""]
            placed = True
        result.append(line)
    if not placed:
        result += ["", statement]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(result)).strip()
    return text, removed


def empty_cells(answer):
    """["row label / column"] of table cells left empty where every other row of the
    table fills that column."""
    lines = _nfc(answer).split("\n")
    out, table = [], []
    for line in lines + [""]:
        if line.lstrip().startswith("|"):
            table.append(line)
            continue
        if len(table) >= 4:
            header = [c.strip() for c in table[0].strip().strip("|").split("|")]
            body = [[c.strip() for c in row.strip().strip("|").split("|")] for row in table[1:]
                    if not re.fullmatch(r"[\s|:\-]+", row)]
            # a total row leaves the columns it does not sum empty
            body = [row for row in body if len(row) == len(header)
                    and not _TOTAL_ROW.match(fold(row[0]).strip("* "))]
            for col in range(1, len(header)):
                empty = [row for row in body if not row[col].strip("* ")]
                if len(empty) == 1 and len(body) >= 3 and header[col]:
                    out.append("%s / %s" % (empty[0][0].strip("* ") or "?", header[col]))
        table = []
    return out[:_MAX]


def _group(items):
    """{(file, reason): [identifiers]}"""
    out = {}
    for ident, name, reason in items:
        out.setdefault((name, reason), []).append(ident)
    return out


def rule(items, cells=()):
    parts = []
    if items:
        groups = _group(items)
        parts.append(RULE % (
            "; ".join(", ".join(ids) for ids in groups.values()),
            ", ".join(sorted({name for name, _ in groups})),
            "; ".join("%s: %s" % (", ".join(ids), _WHY[reason])
                      for (_, reason), ids in groups.items())))
    if cells:
        parts.append(EMPTY_RULE % "; ".join(cells))
    return " ".join(parts)


def note(items, lang, cells=()):
    parts = []
    if items:
        why = _WHYS.get(lang) or _WHY
        groups = _group(items)
        template = _NOTES.get(lang) or _NOTES["English"]
        parts.append(template % "; ".join(
            "%s (%s: %s)" % (", ".join(ids), name, why[reason])
            for (name, reason), ids in groups.items()))
    if cells:
        parts.append((_EMPTY_NOTES.get(lang) or _EMPTY_NOTES["English"]) % "; ".join(cells))
    return " ".join(parts)
