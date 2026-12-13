"""Two registers of the same records set side by side (test 9, X34).

"Melyik mintához hiányzik a mintakezelési eseménynapló bejegyzés, vagy ellentmond
a LIMS-adatnak?" sets a log (one row per event) beside a system export (one row
per record). The chat read the best passages, or each file of a review on its
own, and no model call ever held both tables whole: the answer named the samples
of the deviation report instead of the one the log misses (M-26-04425) and the
one whose arrival the log writes at another time (M-26-04423: 09:12 / 10:20).

Here the box compares them itself, over every row the RAG indexed:

    compare(question, tables)
        tables  [(path, contexts)] the files' passages in reading order
        returns None (the question asks for no missing or contradicting entry,
        or no two tables share a record identifier) or
        {"contexts": [...], "info": {...}}

Two tables are compared on a column of record identifiers ("M-26-04411") whose
values they share; a column of bare numbers only under an identifier's label
("torzsszam": 10250, 44/1). The identifiers one of them has and the other lacks are
listed, with the name the table writes for each ("10250 (Nádasdi Kitti)": the
employee the attendance export has and the employee register lacks, UC38). Contradictions: a column both tables write (the same label) with
another value for the same record; for an export beside a log, a column of the
export an event of the log starts with ("beerkezes" / "beérkezés, mintaátvétel")
whose time the log writes otherwise, or that the log has no such event for. An
event naming a column only later ("tárolás hűtőben analízisig") does not count,
and an export column fewer than half of the shared records have such an event
for is not compared. The result is a
context the answer cites (the first table's path) and the other table's rows of
the flagged records (its own path). The first context also lists the records in
both and the log events checked for every one of them (41/3: the answer read a
record the passages showed no row of as missing from the log), and keeps what
the box computed under "register" for absence_check, with both tables' rows for
register_claims (44/4). Pure stdlib.
"""
import datetime
import re
import unicodedata

import absence_check
import register_tally

ORIGIN = "register-compare"
MAX_TABLES = 6
MAX_PAIRS = 3
MAX_LISTED = 30
# The record identifiers a comparison keeps for the box's own checks (absence_check).
MAX_KNOWN = 2000
MAX_ROWS_PER_ID = 8
# Both tables' rows kept for register_claims (44/4) when they have no more than this.
MAX_KEPT_ROWS = 1000
# A column of identifiers: this share of its values look like one, and two
# tables share this share (of the smaller one's) of them, two at least.
ID_SHARE = 0.8
SHARED_SHARE = 0.5
# A log names an export column for this share of the shared records at least.
EVENT_SHARE = 0.5

_ASKS = re.compile(
    r"\b(?:hi[aá]nyz\w*|hi[aá]nyoz\w*|hi[aá]nyos\w*|kimaradt\w*|ellentmond\w*|ellentm[oó]nd\w*"
    r"|elt[eé]r\w*|[uü]tk[oö]z\w*|nem\s+egyez\w*|egyez[eé]s\w*|[oö]sszevet\w*|[oö]sszehasonl\w*"
    r"|missing|lack(?:s|ing)?|absent|omitted|contradict\w*|inconsisten\w*|mismatch\w*"
    r"|discrepan\w*|differ\w*|conflict\w*|disagree\w*|(?:do|does)\s+not\s+match"
    r"|mangle[rt]|manglende|modstrid\w*|afvig\w*|uoverensstem\w*|stemmer\s+ikke"
    r"|fehl(?:t|en|ende[nrsm]?)|fehlend\w*|widerspr\w*|abweich\w*|stimm(?:t|en)\s+nicht"
    r"|unstimmig\w*"
    # 44/1 (AF2, UC38): "melyik kérés nem rendelkezik HR-jóváhagyással vagy belépési adattal"
    r"|nem\s+rendelkez\w*|(?:has|have)\s+no|har\s+(?:ingen|ikke)|(?:hat|haben)\s+kein\w*)",
    re.IGNORECASE)
_ID_VALUE = re.compile(r"^(?=[^\s]*\d)(?=[^\s]*[A-Za-zÀ-ž])[A-Za-zÀ-ž0-9][\w\-/.]{2,39}$")
_ID_HEADER = re.compile(r"(?:^|_|\b)(?:id|azonos[ií]t\w*|k[oó]d|code|nr|no|number|sz[aá]m"
                        r"|nummer|kennung)(?:$|_|\b)", re.IGNORECASE)
# 44/1 (AF2): a column of bare numbers is a record identifier only under an identifier's
# label ("torzsszam" 10250, "dolgozo_id"), never a count ("darabszam", "oraszam").
_NUMBER_ID_VALUE = re.compile(r"^\d{4,12}$")
_NUMBER_ID_HEADER = re.compile(r"(?:^|_)(?:\w*_)?(?:id|azonosito\w*|\w*szam|nr|no|number"
                               r"|\w*nummer|kennung|kod|code)$")
_COUNT_HEADER = re.compile(r"darab|ora|mennyiseg|osszeg|ertek|count|qty|antal|anzahl"
                           r"|menge|betrag|amount")
_NAME_HEADER = re.compile(r"^(?:\w+_)?(?:nev|name|navn)$")
_DATETIME = [
    re.compile(r"^(?P<y>\d{4})[-./](?P<m>\d{1,2})[-./](?P<d>\d{1,2})\.?"
               r"(?:[ T]+(?P<H>\d{1,2})[:.](?P<M>\d{2})(?::\d{2})?)?$"),
    re.compile(r"^(?P<d>\d{1,2})[./](?P<m>\d{1,2})[./](?P<y>\d{4})\.?"
               r"(?:[ T]+(?P<H>\d{1,2})[:.](?P<M>\d{2})(?::\d{2})?)?$"),
]
_TIME = re.compile(r"^(?P<H>\d{1,2})[:.](?P<M>\d{2})(?::\d{2})?$")


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def asks(question):
    """True for a question about missing or contradicting entries."""
    return bool(_ASKS.search(unicodedata.normalize("NFC", question or "")))


def parse_moment(value):
    """(date, (hour, minute) or None) of "2026-11-12 09:12", "12.11.2026", ...;
    a bare "09:12" is (None, (9, 12)); None for anything else."""
    text = str(value or "").strip()
    for pattern in _DATETIME:
        match = pattern.match(text)
        if match:
            try:
                day = datetime.date(int(match.group("y")), int(match.group("m")),
                                    int(match.group("d")))
            except ValueError:
                return None
            if match.group("H") is None:
                return day, None
            return day, (int(match.group("H")), int(match.group("M")))
    match = _TIME.match(text)
    if match and int(match.group("H")) < 24 and int(match.group("M")) < 60:
        return None, (int(match.group("H")), int(match.group("M")))
    return None


def _same_moment(a, b):
    """True when two moments agree on everything both write."""
    if a[0] is not None and b[0] is not None and a[0] != b[0]:
        return False
    if a[1] is not None and b[1] is not None and a[1] != b[1]:
        return False
    return (a[0] is not None and b[0] is not None) or (a[1] is not None and b[1] is not None)


def _same_value(a, b):
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return True
    ma, mb = parse_moment(a), parse_moment(b)
    if ma is not None and mb is not None:
        return _same_moment(ma, mb)
    na, nb = register_tally.parse_amount(a), register_tally.parse_amount(b)
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-9
    return " ".join(fold(a).split()) == " ".join(fold(b).split())


class _Table:
    def __init__(self, path, sheet):
        self.path, self.sheet = path, sheet
        self.name = path.rsplit("/", 1)[-1] + (" / " + sheet.name if sheet.name else "")
        self.key = _key_column(sheet)
        self.by_id = {}
        if self.key:
            for row in sheet.rows:
                value = (row.get(self.key) or "").strip()
                if value:
                    self.by_id.setdefault(value, []).append(row)
        self.moments = [h for h in sheet.headers if h != self.key and _share(
            sheet.rows, h, lambda v: parse_moment(v) is not None) >= ID_SHARE]

    @property
    def is_log(self):
        """Several rows per record (an event log)."""
        return bool(self.by_id) and len(self.sheet.rows) >= 1.5 * len(self.by_id)


def _share(rows, header, test):
    values = [(row.get(header) or "").strip() for row in rows]
    values = [v for v in values if v]
    return sum(1 for v in values if test(v)) / len(values) if values else 0.0


def _key_column(sheet):
    """The column of record identifiers, a labelled one ("minta_id") first."""
    if len(sheet.rows) < 2:
        return None
    found = [h for h in sheet.headers
             if _share(sheet.rows, h, lambda v: bool(_ID_VALUE.match(v))
                       and parse_moment(v) is None
                       and register_tally.parse_amount(v) is None) >= ID_SHARE]
    found.sort(key=lambda h: (0 if _ID_HEADER.search(fold(h)) else 1, sheet.headers.index(h)))
    if found:
        return found[0]
    # 44/1 (AF2, UC38): an employee register keyed by a bare "torzsszam" (10250)
    found = [h for h in sheet.headers
             if _NUMBER_ID_HEADER.search(fold(h).strip()) and not _COUNT_HEADER.search(fold(h))
             and _share(sheet.rows, h, lambda v: bool(_NUMBER_ID_VALUE.match(v))) >= ID_SHARE]
    return found[0] if found else None


def _labelled(table, idents):
    """The identifiers with the name a table writes for each ("10250 (Nádasdi Kitti)"), so
    the answer can name the record (44/1)."""
    column = next((h for h in table.sheet.headers if _NAME_HEADER.match(fold(h).strip())), None)
    if column is None:
        return list(idents)
    out = []
    for ident in idents:
        name = next(((r.get(column) or "").strip() for r in table.by_id.get(ident, ())
                     if (r.get(column) or "").strip()), "")
        out.append("%s (%s)" % (ident, name) if name else ident)
    return out


def _names_column(header, text):
    """True when an event text starts with a column's name ("beerkezes": "beérkezés,
    mintaátvétel"); one that names it later only in passing ("tárolás hűtőben
    analízisig" for "analizis") does not."""
    label = fold(header).strip("_ ")
    if len(label) < 4 or not re.match(r"^[a-z]+$", label):
        return False
    words = re.findall(r"[a-z]+", fold(text))
    return bool(words) and (words[0] == label or (
        words[0].startswith(label) and len(words[0]) - len(label) <= 2))


def _row_line(row, headers):
    return "; ".join("%s: %s" % (h, row.get(h, "")) for h in headers if row.get(h))


def _pair(a, b):
    """The comparison of two tables sharing their identifiers, or None."""
    ids_a, ids_b = set(a.by_id), set(b.by_id)
    shared = ids_a & ids_b
    if len(shared) < 2 or len(shared) < SHARED_SHARE * min(len(ids_a), len(ids_b)):
        return None
    if a.is_log and not b.is_log:
        a, b = b, a
        ids_a, ids_b = ids_b, ids_a
    conflicts, gaps, checked = [], [], []
    if not a.is_log and not b.is_log:
        common = [h for h in a.sheet.headers if h != a.key
                  and any(fold(h) == fold(o) for o in b.sheet.headers if o != b.key)]
        for ident in sorted(shared):
            ra, rb = a.by_id[ident][0], b.by_id[ident][0]
            for h in common:
                other = next(o for o in b.sheet.headers if fold(o) == fold(h))
                if not _same_value(ra.get(h), rb.get(other)):
                    conflicts.append((ident, h, ra.get(h), [(other, rb.get(other))]))
    elif not a.is_log and b.is_log and len(b.moments) >= 1:
        when = b.moments[0]
        texts = [h for h in b.sheet.headers if h not in (b.key, when) and h not in b.moments]
        for column in a.moments:
            named = {}
            for ident in shared:
                rows = [r for r in b.by_id[ident]
                        if any(_names_column(column, r.get(h)) for h in texts)]
                if rows:
                    named[ident] = rows
            if len(named) < EVENT_SHARE * len(shared):
                continue
            checked.append(column)
            for ident in sorted(shared):
                value = (a.by_id[ident][0].get(column) or "").strip()
                mine = parse_moment(value)
                if mine is None:
                    continue
                rows = named.get(ident)
                if not rows:
                    gaps.append((ident, column, value))
                    continue
                theirs = [(r.get(when), parse_moment(r.get(when))) for r in rows]
                if not any(m is not None and _same_moment(mine, m) for _, m in theirs):
                    event = "; ".join("%s at %s" % (" / ".join(
                        r.get(h) for h in texts if r.get(h) and _names_column(column, r.get(h))),
                        r.get(when)) for r in rows)
                    conflicts.append((ident, column, value, [("event", event)]))
    else:
        return None
    return {"a": a, "b": b, "shared": sorted(shared), "only_a": sorted(ids_a - ids_b),
            "only_b": sorted(ids_b - ids_a), "conflicts": conflicts, "gaps": gaps,
            "checked": checked}


def _incomplete(table, document):
    out = []
    if document and document.get("truncated"):
        out.append("the index returned only part of %s" % table.name)
    if table.sheet.not_indexed:
        out.append("%d rows of %s were not indexed" % (table.sheet.not_indexed, table.name))
    return out


def _listed(items):
    shown = list(items)[:MAX_LISTED]
    more = len(items) - len(shown)
    return ", ".join(shown) + (" (+%d more)" % more if more > 0 else "") if shown else "none"


def _contexts(result, documents):
    a, b = result["a"], result["b"]
    gaps = _incomplete(a, documents.get(a.path)) + _incomplete(b, documents.get(b.path))
    lines = ["REGISTER COMPARISON computed by the box over every row of both tables, not from "
             "a sample of passages. Use it for which records are missing from one of them or "
             "contradict each other; the records it does not list agree.",
             "Tables: %s (%d rows) and %s (%d rows), compared by the record identifier "
             "\"%s\"%s; %d records are in both." % (
                 a.name, len(a.sheet.rows), b.name, len(b.sheet.rows), a.key,
                 "" if fold(a.key) == fold(b.key) else " / \"%s\"" % b.key,
                 len(result["shared"])),
             "In %s but not in %s at all: %s" % (a.name, b.name,
                                                 _listed(_labelled(a, result["only_a"]))),
             "In %s but not in %s at all: %s" % (b.name, a.name,
                                                 _listed(_labelled(b, result["only_b"]))),
             # 41/3: the records in both, so no answer reads one of them as missing
             "In both tables: %s" % _listed(result["shared"])]
    if result.get("checked"):
        lines.append("Every record in both was checked for a %s event in %s; the ones without "
                     "such an event are listed below, all others have it." % (
                         " / ".join("\"%s\"" % c for c in result["checked"]), b.name))
    if result["conflicts"]:
        lines.append("Contradicting entries:")
        for ident, column, value, theirs in result["conflicts"][:MAX_LISTED]:
            lines.append("- %s: %s writes \"%s\" = %s; %s writes %s" % (
                ident, a.name, column, value, b.name,
                "; ".join("%s" % v if k == "event" else "\"%s\" = %s" % (k, v)
                          for k, v in theirs)))
    else:
        lines.append("Contradicting entries: none")
    if result["gaps"]:
        lines.append("Entries %s has no event for:" % b.name)
        lines.extend("- %s: no \"%s\" event (%s writes %s)" % (ident, column, a.name, value)
                     for ident, column, value in result["gaps"][:MAX_LISTED])
    if gaps:
        lines.append("INCOMPLETE: " + "; ".join(gaps) + ". A record listed as missing may be "
                     "in the rows not read: say that the comparison may be incomplete.")
    flagged = sorted(set(result["only_a"]) | set(result["only_b"])
                     | {c[0] for c in result["conflicts"]} | {g[0] for g in result["gaps"]})
    flagged = flagged[:MAX_LISTED]
    rows_a = [_row_line(r, a.sheet.headers) for i in flagged for r in a.by_id.get(i, [])]
    if rows_a:
        lines.append("Rows of %s for these records:" % a.name)
        lines.extend("- " + line for line in rows_a)
    first = {"text": "\n".join(lines), "display": "\n".join(rows_a[:3]),
             "source_path": a.path, "title": a.path.rsplit("/", 1)[-1], "corpus_id": None,
             "page_number": None, "chunk_id": None, "score": 1.0, "origin": ORIGIN,
             # 41/3: what the box computed, for absence_check (never shown)
             "register": {"tables": [a.path, b.path], "shared": result["shared"][:MAX_KNOWN],
                          "only": {a.path: result["only_a"][:MAX_KNOWN],
                                   b.path: result["only_b"][:MAX_KNOWN]},
                          "checked": list(result.get("checked") or ()),
                          "gaps": sorted({g[0] for g in result["gaps"]}),
                          # 42/2: what absence_check.repair writes in place of a wrong claim
                          "names": [a.name, b.name], "key": a.key,
                          "conflicts": [{"id": ident, "column": column, "value": value,
                                         "other": "; ".join(
                                             re.sub(r" at (?=\d)", " ", str(v)) if k == "event"
                                             else "%s = %s" % (k, v) for k, v in theirs)}
                                        for ident, column, value, theirs
                                        in result["conflicts"][:MAX_LISTED]],
                          "complete": not gaps and len(result["shared"]) <= MAX_KNOWN}}
    if len(a.sheet.rows) + len(b.sheet.rows) <= MAX_KEPT_ROWS:
        # 44/4 (AF5): every row, for register_claims to check a claimed contradiction
        first["register"]["rows"] = {t.path: [dict(r) for r in t.sheet.rows] for t in (a, b)}
    out = [first]
    rows_b = [_row_line(r, b.sheet.headers) for i in flagged
              for r in b.by_id.get(i, [])[:MAX_ROWS_PER_ID]]
    if rows_b:
        out.append({"text": "Rows of %s for the records the register comparison lists:\n%s"
                    % (b.name, "\n".join("- " + line for line in rows_b)),
                    "display": "\n".join(rows_b[:3]), "source_path": b.path,
                    "title": b.path.rsplit("/", 1)[-1], "corpus_id": None,
                    "page_number": None, "chunk_id": None, "score": 1.0, "origin": ORIGIN})
    info = {"tables": [a.path, b.path], "key": a.key, "shared": len(result["shared"]),
            "only": {a.path: result["only_a"][:MAX_LISTED], b.path: result["only_b"][:MAX_LISTED]},
            "conflicts": [c[0] for c in result["conflicts"]][:MAX_LISTED],
            "gaps": [g[0] for g in result["gaps"]][:MAX_LISTED], "complete": not gaps}
    return out, info


def compare(question, tables, documents=None):
    """See the module text. `documents` ({path: document}) says which files the RAG
    returned only in part."""
    if not asks(question):
        return None
    parsed = []
    for path, contexts in (tables or [])[:MAX_TABLES]:
        for sheet in register_tally.read_rows(contexts):
            table = _Table(path, sheet)
            if table.key:
                parsed.append(table)
    results = []
    for i, a in enumerate(parsed):
        for b in parsed[i + 1:]:
            if a.path == b.path:
                continue
            result = _pair(a, b)
            if result is not None:
                results.append(result)
    if not results:
        return None
    results.sort(key=lambda r: -len(r["shared"]))
    contexts, infos = [], []
    for result in results[:MAX_PAIRS]:
        found, info = _contexts(result, documents or {})
        contexts += found
        infos.append(info)
    return {"contexts": contexts, "info": {"pairs": infos}}


READING_ORIGINS = ("review", "deep")
SETTLED = ("(The box compared this file with %s over every row; its REGISTER COMPARISON "
           "decides which records are missing or contradict. What this reading said was "
           "missing came from parts of the file only and was left out: %d sentences.)")
_SENTENCE = re.compile(r"(?<=[.!?;])\s+")
# 51/2 (AI21): "csak 3 minta centrifugálási eseménye … szerepel", "… csak az M-26-04411 és
# M-26-04413 esetén vannak", "ez az egyetlen minta, amelynél …": which records have
# something, read from parts of the file
_ONLY_COUNT = re.compile(r"\b(?:csak|kiz[aá]r[oó]lag|mind[oö]ssze|only|just|nur|lediglich|kun)"
                         r"\s+(?:\d+|egy|k[eé]t|h[aá]rom|one|two|three|ein\w*|zwei|drei|en|et"
                         r"|to|tre)\b", re.IGNORECASE)
_ONLY = re.compile(r"\b(?:csak|kiz[aá]r[oó]lag|only|nur|kun)\s+(?:(?:az?|the|bei|for|ved)\s+)?",
                   re.IGNORECASE)
_ONLY_ONE = re.compile(r"\begyetlen\s+(?:olyan\s+)?[^\W\d_]+,?\s+amely|\bthe\s+only\s+\w+\s+"
                       r"(?:that|which|with|where)\b|\bder\s+einzige|\bden\s+eneste", re.IGNORECASE)
_ITEM = re.compile(r"\s*(?:[-*+\u2022]|\d{1,3}[.)])\s+")
_QUOTE = re.compile(r"\"[^\"\n]+\"(?:\s*\(p\.[^)\n]*\))?")


def _only_some(sentence):
    """Whether a sentence says only some records have something (see _ONLY_COUNT)."""
    if _ONLY_COUNT.search(sentence) or _ONLY_ONE.search(sentence):
        return True
    return any(absence_check.identifiers(sentence[m.end():m.end() + 40].split(" ")[0])
               for m in _ONLY.finditer(sentence))


def _settled_line(line):
    """(the line without what it says is missing, sentences left out). A finding of the
    reading ("- M-26-04414-nek csak beérkezési eseménye van; centrifugálás … hiányzik.
    "idopont: …" (p.1)") keeps only its quote, the file's own words; another line loses
    its sentences saying it, the record named in the sentence or in the line (51/2)."""
    parts = _SENTENCE.split(line)
    named = bool(absence_check.identifiers(line))

    def missing(sentence):
        return (absence_check.absent_claim(sentence) or _only_some(sentence)) \
            and (named or bool(absence_check.identifiers(sentence)))

    gone = [s for s in parts if missing(s)]
    if not gone:
        return line, 0
    item = _ITEM.match(line)
    if item:
        quotes = _QUOTE.findall(line)
        return (item.group(0) + " ".join(quotes) if quotes else ""), len(parts) - len(quotes)
    kept = [s for s in parts if s not in gone]
    return " ".join(kept), len(gone)


def settle(contexts):
    """42/2 (AE4, UC29): the model's reading of a file the box compared over every row
    ("the excerpts have no entry for M-26-04418…M-26-04425") loses its sentences saying
    a record is missing; the comparison says it. Only a complete comparison does so.
    Returns (contexts, sentences left out)."""
    registers = [c["register"] for c in contexts or ()
                 if isinstance(c.get("register"), dict) and c["register"].get("complete")]
    if not registers:
        return contexts, 0
    out, total = [], 0
    for context in contexts:
        path = context.get("source_path") or ""
        register = next((r for r in registers if path in (r.get("tables") or ())), None)
        if register is None or context.get("origin") not in READING_ORIGINS:
            out.append(context)
            continue
        lines, dropped = [], 0
        for line in str(context.get("text") or "").split("\n"):
            kept, gone = _settled_line(line)
            dropped += gone
            if kept.strip():
                lines.append(kept)
        if not dropped:
            out.append(context)
            continue
        other = [p.rsplit("/", 1)[-1] for p in register.get("tables") or () if p != path]
        lines.append(SETTLED % (", ".join(other) or "the other table", dropped))
        total += dropped
        out.append(dict(context, text="\n".join(lines)))
    return out, total
