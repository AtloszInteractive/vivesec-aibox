"""Item checks of an office task's result (X43, X44), without a model.

The 9th test run (.49) found three faults of a matrix or a deviation list that the
model's judgement made and plain code can see:

- a certificate that had expired before the tender's submission was rejected for
  another reason ("a marketing text"), and an entitlement that runs out while the
  project runs was shown valid (UC16 TAN-0630): the dates were in the documents, the
  comparison was not made;
- the same role came back in two rows, once "met", once "missing" (UC16 R04);
- requirement rows of a numbered list (K01..K14) were left out of a matrix that
  listed most of them.

So:

- validity(store, texts, request, skip): the dated validity of the items the sources
  name (a certificate, a licence, an entitlement with an id such as TAN-0630 or a
  standard such as ISO 13485, and a date "valid until" / "expires"), set against the
  task's reference date (the submission, the reference or the start date the request
  or the documents state) and the end of its period (the project's end): "expired"
  before the reference date, "expires" before the end. Without a reference date
  nothing is judged. prompt_lines() words the findings for the planner and the
  analyst, as facts computed by the engine.
- unmarked(found, outputs): an output row that names such an item without its expiry
  (an expiry word or its date): the row judges the item without the fact.
- mislabeled(found, outputs): an output row that calls an item expired that expires
  only within the period (TAN-0630 "lejárt" though valid until 2027-02-28).
- conflicts(outputs): rows of an output with the same key (R04) and the same other
  short values, but different statuses: the result contradicts itself.
- repeats(store, outputs): rows of an output equal in every column that name an item:
  a join counted a row twice (D-1055 with two R04 rows).
- missing_codes(store, texts, request, outputs): a numbered code list of the sources
  (K01..K14) of which an output names most, or, when the request asks for every item
  and the output holds a status column, any: the codes it left out.
- code_rows(store, texts, request, outputs): the codes the request names as a range
  ("R01-R06", "K01-K14"), or, when it asks for one row per item ("szerepkörönként",
  "per role") without a range, the numbered list of the sources: an output keyed by them
  (its first column of codes) leaves none out, and when the request asks per item it
  holds each once (X44, UC16 .52: a one-row R01 matrix; .49: R04 in two rows).
- shortfalls(store, texts, outputs): a numbered item's figure in an output beyond the
  threshold a source table or a document's markdown table sets for it (UC16 R03: 10%
  monthly availability against the required 50%) that no output row marks as not met.

The office agent (office_agent.py) runs them after its steps; a finding goes to the
reviewer for one round of corrections, and one still found makes the result partial with
the check's reason, worded by the report's code (task_report.py).

Stdlib only.
"""
import calendar
import datetime
import re
import unicodedata

import date_check
import verdict_checks

ROW_COLUMN = "_row"
LONG_TEXT = 80          # a cell longer than this is an explanation, not an identity
MIN_FAMILY = 4          # the codes of a numbered list the sources must hold
FAMILY_FILL = 0.8       # the share of its range the list must fill (K01..K14 with gaps)
COVERED_SHARE = 0.6     # an output naming this share of a list must name all of it
MAX_ITEMS = 12          # facts given to the prompts
LINE_CHARS = 400        # a document line longer than this is not read for dates


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def _words(*stems, inner=()):
    """A pattern of word stems at a word's start; the `inner` ones anywhere (the parts of
    a compound: "projektindulás", "Projektbeginn")."""
    parts = ["(?<![a-z])(?:%s)" % "|".join(stems)] if stems else []
    parts += ["(?:%s)" % "|".join(inner)] if inner else []
    return re.compile("|".join(parts))


# A header or a line that dates the validity of an item.
_VALID = _words("valid", "expir", "udlob", "udløb", "gyldig",
                inner=("ervenyes", "hataly", "lejar", "gultig", "ablauf", "lauft ab", "befrist"))
# An item that never expires.
_FOREVER = _words("hatarozatlan", "nem jar le", "indefinit", "unlimited", "no expiry",
                  "unbefristet", "unbegrenzt", "tidsubegraens", "ubegraens")
# The words of the reference date (first the submission or a stated reference date, then
# the start of the work) and of the end of the period.
_SUBMIT = _words(r"submission", r"submit", r"tilbudsfrist", r"aflevering", r"reference date",
                 r"ref\b", r"skaeringsdato", r"skæringsdato",
                 inner=(r"beadas", r"benyujt", r"ajanlattetel", r"abgabe", r"einreich",
                        r"angebotsfrist", r"referencia ?datum", r"referencianap",
                        r"fordulonap", r"stichtag"))
_START = _words(r"start", r"opstart",
                inner=(r"kezde", r"kezdo", r"(?<!ki)indul", r"beginn", r"szerzodeskot"))
_END = _words(r"end\b", r"end date", r"ending", r"slut", r"afslut", r"completion",
              inner=(r"befejez", r"zaras", r"zarul", r"vege\b", r"teljesitesi hatarido",
                     r"ende\b", r"abschluss"))
_PERIOD = _words("period", "duration", "periode", "varighed",
                 inner=("idotartam", "idoszak", "futamido", "laufzeit", "zeitraum"))
# An output row that names an expiry.
_EXPIRY = _words("lejar", "ervenytelen", "nem ervenyes", "hatalyat vesztett", "expir",
                 "invalid", "out of date", "outdated", "no longer valid", "abgelaufen",
                 "lauft ab", "ablauf", "ungultig", "nicht mehr gultig", "udlob", "udløb",
                 "ugyldig")
# An item's id: a hyphenated code (TAN-0630, D-1043) or a standard (ISO 13485).
_ITEM = re.compile(r"(?<![\w-])(?:[A-Z]{1,5}-\d{2,6}|(?:ISO|IEC|EN|MSZ|DIN)(?:/IEC)?[ -]?"
                   r"\d{3,5}(?:-\d{1,2})?)(?![\w-])")
_MONTH = re.compile(r"(?<![\d.\-/])((?:19|20)\d{2})\s?[-./]\s?(\d{1,2})\.?(?![\d]|\s?[-./]\s?\d)")
# A numbered code: K01, R04, KOV-05.
_CODE = re.compile(r"(?<![\w-])([A-Z]{1,4})(-?)(\d{2,3})(?![\w-])")
_STATUS = _words("statusz", "status", "allapot", "megfelel", "teljesul", "eredmeny",
                 "ertekeles", "minosites", "result", "compliance", "verdict", "assessment",
                 "erfull", "bewertung", "ergebnis", "opfyld", "vurdering", "resultat")
_EXPLAIN = _words("indokl", "megjegyz", "bizonyit", "idezet", "forras", "magyaraz", "reason",
                  "rational", "note", "comment", "evidence", "quote", "source", "justif",
                  "explan", "begrund", "bemerk", "beleg", "quelle", "zitat", "erklar",
                  "bemaerk", "bemærk", "kilde", "citat", "forklar", "hivatkoz", "reference")
_EVERY = _words(r"minden\b", r"mindegyik", r"osszes", r"every", r"each", r"all\b",
                r"jede", r"alle\b", r"hver\b", r"samtlige")
# An output that lists only the exceptions of a list (its deviations, gaps or open
# questions): the items without one have no row there by design.
_EXCEPTIONS = _words("deviation", "discrepanc", "exception", "missing", "gaps?\\b",
                     "clarif", "open question", "afvig", "mangl", "undtag", "afklar",
                     "unverif", "not verifi", "ikke dokumenter", "unchecked", "ukontroller",
                     inner=("elteres", "hiany", "kivetel", "tisztazand", "nyitott kerdes",
                            "abweich", "ausnahme", "fehlend", "offene frage", "klarung",
                            "klaerung", "nem igazol", "nicht beleg", "nicht nachweis",
                            "ellenorizetlen", "igazolatlan", "ungepruft"))
# A range of codes the request names: "R01-R06", "K01–K14", "KOV-01…KOV-12", "R01-tól
# R06-ig".
_CODE_RANGE = re.compile(r"(?<![\w-])([A-Z]{1,4})(-?)(\d{2,3})\s*(?:-\s*t[óo]l|-|\u2013|\u2014|"
                         r"\.{2,3}|\u2026|\bto\b|\bbis\b|\btil\b)\s*(?:([A-Z]{1,4})(-?))?"
                         r"(\d{2,3})(?!\d)")
# A request that asks for one row per item: "szerepkörönként", "követelményenként",
# "per role", "for each", "je Rolle", "for hver".
_PER_ITEM = re.compile(r"[a-z]{3,}(?:onkent|enkent|ankent)\b|\bper\b|\beach\b|\bje\b|"
                       r"\bhver\b")
MAX_RANGE = 200         # a longer range of codes is no list of items


def _norm(token):
    token = re.sub(r"\s+", " ", token).strip()
    return re.sub(r"^(ISO|IEC|EN|MSZ|DIN)(/IEC)?[ -]?(?=\d)", r"\1\2 ", token)


def _dates(text):
    """[(position, date)] of the full dates and the months (as their last day) of `text`."""
    text = unicodedata.normalize("NFC", str(text or ""))
    found = [(start, day) for start, _, day in date_check._date_spans(text) if day]
    taken = [(start, end) for start, end, _ in date_check._date_spans(text)]
    for m in _MONTH.finditer(text):
        if any(start <= m.start() < end for start, end in taken):
            continue
        year, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            found.append((m.start(), datetime.date(year, month,
                                                   calendar.monthrange(year, month)[1])))
    return sorted(found, key=lambda item: item[0])


def _lines(texts):
    for path, text in texts or ():
        for line in str(text or "").splitlines():
            line = line.strip()
            if line and len(line) <= LINE_CHARS:
                yield path, line


def _source_tables(store, skip):
    """[(name, headers, rows)] of the source tables, without the row number column."""
    found = []
    for entry in store.catalog():
        if entry.get("kind") != "source" or entry["name"] in skip:
            continue
        table = store.table(entry["name"])
        originals = {column["name"]: (column.get("original") or "").strip() or column["name"]
                     for column in entry.get("columns") or []}
        keep = [index for index, column in enumerate(table["columns"]) if column != ROW_COLUMN]
        found.append((entry["name"], [originals.get(table["columns"][i], table["columns"][i])
                                      for i in keep],
                      [[row[i] for i in keep] for row in table["rows"]]))
    return found


def ids(text):
    """The item ids (TAN-0630, ISO 9001) and numbered codes (R04, KOV-05) of a text."""
    text = str(text or "")
    return {_norm(token) for token in _ITEM.findall(text)} | \
        {m.group(0) for m in _CODE.finditer(text)}


def source_ids(store, texts, skip=()):
    """The ids and codes the source tables and the documents hold (X44b)."""
    found = set()
    for _, _, rows in _source_tables(store, set(skip or ())):
        for row in rows:
            found |= ids(" ".join(str(value) for value in row if value is not None))
    for _, text in texts or ():
        found |= ids(text)
    return found


# -- the reference date and the period --

def _period(request, texts, tables):
    """(start, end, where): the task's reference date, the end of its period (or None)
    and what stated the reference date. A submission or reference date wins over a start
    date, the request over the documents over the tables; the earliest of the first kind
    found. A date range under a period word is a start and an end."""
    starts, ends = [], []

    def read(line, where, rank):
        folded = fold(line)
        if _VALID.search(folded):
            return
        found = _dates(line)
        if not found:
            return
        marks = sorted([(m.start(), 0) for m in _SUBMIT.finditer(folded)] +
                       [(m.start(), 1) for m in _START.finditer(folded)] +
                       [(m.start(), None) for m in _END.finditer(folded)],
                       key=lambda mark: mark[0])
        if _PERIOD.search(folded) and len(found) == 2 and found[0][1] < found[1][1]:
            starts.append((1, rank, found[0][1], where))
            ends.append(found[1][1])
            return
        for position, day in found:
            before = [kind for at, kind in marks if at <= position]
            if not before:
                continue
            if before[-1] is None:
                ends.append(day)
            else:
                starts.append((before[-1], rank, day, where))

    for line in str(request or "").splitlines():
        read(line, "request", 0)
    for path, line in _lines(texts):
        read(line, path, 1)
    for name, headers, rows in tables:
        for row in rows:
            for header, value in zip(headers, row):
                if isinstance(value, str) and value.strip():
                    read("%s: %s" % (header, value), name, 2)
    if not starts:
        only = [day for _, day in _dates(request)]
        if len(set(only)) == 1:
            starts.append((0, 0, only[0], "request"))
    if not starts:
        return None, None, None
    _, _, start, where = min(starts)
    end = max([day for day in ends if day > start], default=None)
    return start, end, where


# -- the dated items --

def _status(until, start, end):
    if until < start:
        return "expired"
    if end is not None and until < end:
        return "expires"
    return None


def _item_keys(rows, skip):
    """The first column whose every value is one item id, unique among the rows (a
    certificate's id; not its holder's, which repeats): [index], or []."""
    for index in range(max((len(row) for row in rows), default=0)):
        if index in skip:
            continue
        values = [str(row[index]).strip() for row in rows
                  if index < len(row) and row[index] not in (None, "")]
        if len(values) == len(rows) and len(set(values)) == len(values) and \
                all(_ITEM.fullmatch(value) for value in values):
            return [index]
    return []


def validity(store, texts, request, skip=()):
    """{"start", "end", "where", "items": [{"label", "tokens", "until", "status", "source",
    "context"}]}: the items whose validity ends before the reference date ("expired") or
    before the end of the period ("expires"); None without a reference date or without
    such an item. `tokens`: the item's own ids (a table's key column when it has one);
    `context`: the other ids of its row (its holder)."""
    tables = _source_tables(store, set(skip or ()))
    start, end, where = _period(request, texts, tables)
    if start is None:
        return None
    items = {}

    def take(tokens, until, source, context=()):
        status = _status(until, start, end)
        tokens = sorted({_norm(token) for token in tokens})
        if status and tokens:
            key = tuple(tokens)
            if key not in items or until < items[key]["until"]:
                items[key] = {"label": ", ".join(tokens), "tokens": tokens, "until": until,
                              "status": status, "source": source,
                              "context": sorted({_norm(token) for token in context}
                                                - set(tokens))}

    for name, headers, rows in tables:
        dated = [index for index, header in enumerate(headers)
                 if _VALID.search(fold(header))]
        keys = _item_keys(rows, dated)
        for row in rows:
            for index in dated:
                value = row[index] if index < len(row) else None
                if value is None or _FOREVER.search(fold(value)):
                    continue
                found = _dates(value)
                if not found:
                    continue
                tokens = [token for other, cell in enumerate(row) if other != index
                          for token in _ITEM.findall(str(cell if cell is not None else ""))]
                if keys:
                    # the row's own id (TAN-0412) is the item; the others (its holder,
                    # D-1050) are its context: a row naming only the holder is not about it
                    own = [token for other in keys if other < len(row)
                           for token in _ITEM.findall(str(row[other] or ""))]
                    take(own, found[0][1], name, tokens)
                else:
                    take(tokens, found[0][1], name)
    for path, line in _lines(texts):
        folded = fold(line)
        mark = _VALID.search(folded)
        if not mark or _FOREVER.search(folded):
            continue
        after = [day for position, day in _dates(line) if position >= mark.start()]
        found = after or [day for _, day in _dates(line)]
        if len(found) == 1 or after:
            take(_ITEM.findall(line), found[0], path)
    if not items:
        return None
    ordered = sorted(items.values(), key=lambda item: (item["until"], item["label"]))
    return {"start": start, "end": end, "where": where, "items": ordered[:MAX_ITEMS]}


def prompt_lines(found):
    """The findings as facts for a prompt (empty without any)."""
    if not found:
        return []
    # 34/6 (.52 UC16): the capitalised English labels ("DATED VALIDITY", "EXPIRED") were
    # copied into a Hungarian report as they stood.
    head = "Dated validity of the items (computed by the engine from the dates of the " \
        "sources; reference date %s (%s)%s):" % (
            found["start"].isoformat(), found["where"],
            ", end of the period %s" % found["end"].isoformat() if found["end"] else "")
    lines = ["", head]
    for item in found["items"]:
        lines.append("- %s (%s): valid until %s: %s" % (
            item["label"], item["source"], item["until"].isoformat(),
            "expired before the reference date" if item["status"] == "expired" else
            "expires during the period, before its end"))
    lines.append("An expired item does not meet a requirement that needs it; one that expires "
                 "during the period must be marked as such. Name the expiry and its date as "
                 "the reason in the row of the item, never another reason in its place. "
                 "These facts are written in English for you only: say them in the words of "
                 "the answer's language, never quoting this heading or its English words.")
    return lines


def _row_text(row):
    return " ".join(str(value) for value in row if value is not None)


def unmarked(found, outputs):
    """[(title, [labels])]: the output tables whose rows name an expired or expiring item
    without its expiry (no expiry word, not its date)."""
    if not found:
        return []
    out = []
    for output in outputs:
        missed = []
        for row in output.get("rows") or []:
            text = _row_text(row)
            named = set(_norm(token) for token in _ITEM.findall(text))
            for item in found["items"]:
                if item["label"] in missed or not named.intersection(item["tokens"]):
                    continue
                if _EXPIRY.search(fold(text)) or \
                        item["until"] in [day for _, day in _dates(text)]:
                    continue
                missed.append(item["label"])
        if missed:
            out.append((output["name"], missed))
    return out


def unnamed(found, outputs):
    """[(title, [labels])]: the expired or expiring items no output names, though an
    output names their holder (D-1050 without its TAN-0412): the item was left out of the
    rows judging its holder. Reported for the first such output."""
    if not found:
        return []
    named = set()
    for output in outputs:
        for row in output.get("rows") or []:
            named.update(_norm(token) for token in _ITEM.findall(_row_text(row)))
    out = {}
    for item in found["items"]:
        if not item.get("context") or named.intersection(item["tokens"]):
            continue
        for output in outputs:
            if any(set(_norm(token) for token in _ITEM.findall(_row_text(row)))
                   .intersection(item["context"]) for row in output.get("rows") or []):
                out.setdefault(output["name"], []).append(item["label"])
                break
    return [(title, labels) for title, labels in out.items()]


# A cell that calls an item expired (not one that expires later), unless negated.
_EXPIRED = re.compile(r"(?<!nem )(?<!not )(?<!nicht )(?<!ikke )(?:\blejart|\bexpired|"
                      r"\babgelaufen|\budlobet|\budløbet|hatalyat vesztett)")
_EXPIRING = re.compile(r"\blejar(?!t)|\bexpir(?:es|ing)\b|lauft ab|\budlober|\budløber")


def mislabeled(found, outputs):
    """[(title, [labels])]: the output tables whose rows call an item expired (a cell
    "lejárt igazolás") that expires only within the period, after the reference date
    (UC16 .51: TAN-0630, valid until 2027-02-28, listed as expired). The row names the
    item by its id or by its expiry date, or names only its holder (D-1055 and the
    certificate's title), who holds no expired item."""
    if not found:
        return []
    own = set(token for item in found["items"] for token in item["tokens"])
    expired = set(token for item in found["items"] if item["status"] == "expired"
                  for token in item["context"])
    out = []
    for output in outputs:
        wrong = []
        for row in output.get("rows") or []:
            text = _row_text(row)
            named = set(_norm(token) for token in _ITEM.findall(text))
            days = [day for _, day in _dates(text)]
            cells = [fold(value) for value in row if isinstance(value, str)]
            if not any(_EXPIRED.search(cell) and not _EXPIRING.search(cell)
                       for cell in cells):
                continue
            holder = not named.intersection(own) and not named.intersection(expired)
            for item in found["items"]:
                if item["status"] != "expires" or item["label"] in wrong:
                    continue
                if named.intersection(item["tokens"]) or item["until"] in days or \
                        (holder and named.intersection(item["context"])):
                    wrong.append(item["label"])
        if wrong:
            out.append((output["name"], wrong))
    return out


# -- rows that contradict each other --

def _key_column(headers, rows):
    for index in range(len(headers)):
        values = [str(row[index]).strip() for row in rows
                  if index < len(row) and row[index] not in (None, "")]
        if values and sum(1 for value in values if _CODE.fullmatch(value) or
                          _ITEM.fullmatch(value)) >= 0.6 * len(values):
            return index
    return None


def _evidence(rows, index):
    """Whether a column holds the ids of the documents a row rests on (TAN-0630, D-1043):
    the evidence of a status, not the identity of its row."""
    values = [str(row[index]).strip() for row in rows
              if index < len(row) and row[index] not in (None, "")]
    return bool(values) and all(_ITEM.search(value) for value in values)


def conflicts(outputs):
    """[(title, column, [(key, [statuses])])]: rows of an output with the same key and the
    same short values except their status and its evidence (explanations, document ids),
    whose statuses differ."""
    out = []
    for output in outputs:
        rows = [list(row) for row in output.get("rows") or []]
        headers = list(output.get("columns") or [])
        names = list(output.get("keys") or headers)
        if len(rows) < 2 or not headers:
            continue
        key = _key_column(headers, rows)
        status = next((index for index, header in enumerate(headers)
                       if index != key and _STATUS.search(fold(header))), None)
        if key is None or status is None:
            continue
        identity = [index for index, header in enumerate(headers)
                    if index not in (key, status) and
                    (names[index] if index < len(names) else header) != ROW_COLUMN and
                    not _EXPLAIN.search(fold(header)) and not _evidence(rows, index) and
                    not any(len(str(row[index] or "")) > LONG_TEXT for row in rows
                            if index < len(row))]
        groups = {}
        for row in rows:
            value = row[status] if status < len(row) else None
            if value in (None, ""):
                continue
            group = (fold(row[key]).strip(),) + tuple(
                fold(row[index] if index < len(row) else "").strip() for index in identity)
            groups.setdefault(group, []).append(str(value).strip())
        found = []
        for group, statuses in groups.items():
            distinct = []
            for value in statuses:
                if fold(value) not in [fold(seen) for seen in distinct]:
                    distinct.append(value)
            if len(distinct) > 1:
                label = next(str(row[key]).strip() for row in rows
                             if fold(row[key]).strip() == group[0])
                found.append((label, distinct))
        if found:
            out.append((output["name"], headers[status], found))
    return out


def repeats(store, outputs, skip=()):
    """[(title, extra, [labels], row)]: the outputs with rows equal in every column that
    name an item or a code (D-1055, TAN-0630), with the first repeated row: a join matched
    a row more than once (the person with two rows in another table), and the copies
    count it twice (X44b, UC16 R04). Not judged when a source table holds rows equal in
    every column itself: there a copy may be the data."""
    for _, _, rows in _source_tables(store, set(skip or ())):
        seen = set()
        for row in rows:
            key = tuple(row)
            if key in seen:
                return []
            seen.add(key)
    out = []
    for output in outputs:
        seen, extra, labels, first = set(), 0, [], None
        for row in output.get("rows") or []:
            key = tuple(row)
            named = ids(_row_text(row))
            if not named:
                continue
            if key in seen:
                extra += 1
                first = first if first is not None else list(row)
                for label in sorted(named):
                    if label not in labels:
                        labels.append(label)
            seen.add(key)
        if extra:
            out.append((output["name"], extra, labels, first))
    return out


# -- a numbered list left out --

def _codes(text):
    return [(m.group(1), m.group(2), len(m.group(3)), int(m.group(3)))
            for m in _CODE.finditer(str(text or ""))]


def _spell(family, number):
    prefix, dash, width = family
    return "%s%s%0*d" % (prefix, dash, width, number)


_MD_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?$")


def _md_tables(texts):
    """[(path, headers, rows)] of the markdown tables of the documents."""
    found = []
    for path, text in texts or ():
        lines = [line.strip() for line in str(text or "").splitlines()]
        index = 0
        while index + 1 < len(lines):
            head, rule = lines[index], lines[index + 1]
            if not (head.startswith("|") and _MD_SEPARATOR.match(rule)):
                index += 1
                continue
            headers = [cell.strip() for cell in head.strip("|").split("|")]
            rows = []
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                rows.append([cell.strip() for cell in lines[index].strip("|").split("|")])
                index += 1
            found.append((path, headers, rows))
    return found


_TABLE_ROW = re.compile(r"^\s*\|(?:[^|\n]*\|){2,}")
_SHORTENED = ("", "\u2026", "...")


def table_cells(columns, labels, rows, texts):
    """36/2 (UC16 .53): the cells of a result that hold a markdown table's row ("| R01 |
    Projektvezető | C szintű ... |") instead of one value. When one row of a documents'
    table repeats its cells (a shortened "…" aside), the cell of the column's header in
    that row is the value. Returns ({(row, column): value}, [(row, column)] the cells
    left as they are). `labels`: {column: header}."""
    tables = _md_tables(texts)
    fixes, left = {}, []
    for number, row in enumerate(rows):
        for position, value in enumerate(row):
            if not isinstance(value, str) or not _TABLE_ROW.match(value):
                continue
            column = columns[position]
            header = labels.get(column) or column
            lines = [line for line in value.strip().splitlines() if line.strip()]
            cells = [cell.strip() for cell in lines[0].strip().strip("|").split("|")]
            found = _md_value(cells, header, tables) if len(lines) == 1 else None
            if found is None:
                # 38/2 (UC16 .54): the row's code (R01) names the documents' row when the
                # model shortened or reworded its other cells; the result row's own code
                # first, then the one code of the pasted rows.
                own = {cell for index, cell in enumerate(row)
                       if index != position and _whole_code(cell)}
                pasted = {cell.strip() for line in lines
                          for cell in line.strip().strip("|").split("|")
                          if _whole_code(cell)}
                found = _md_coded(own, header, tables) if len(own) == 1 else None
                if found is None and len(pasted) == 1:
                    found = _md_coded(pasted, header, tables)
            if found is None:
                left.append((number, column))
            else:
                fixes[(number, column)] = found
    return fixes, left


def _whole_code(value):
    """A cell that is one item code ("R01"), nothing else."""
    text = str(value or "").strip()
    return isinstance(value, str) and bool(_CODE.fullmatch(text))


def _header_index(headers, header):
    want = fold(header).strip()
    heads = [fold(name).strip() for name in headers]
    if not want:
        return None
    if want in heads:
        return heads.index(want)
    return next((index for index, name in enumerate(heads)
                 if name and (want in name or name in want)), None)


def _md_coded(codes, header, tables):
    """The cell of `header` in the one documents' table row whose code cell is the code."""
    code = next(iter(codes)).strip()
    values = set()
    for _, headers, rows in tables:
        position = _header_index(headers, header)
        if position is None:
            continue
        for row in rows:
            if position < len(row) and any(cell.strip() == code for cell in row[:position]
                                           if _whole_code(cell)):
                values.add(row[position].strip())
    return values.pop() if len(values) == 1 and next(iter(values)) else None


def _md_value(cells, header, tables):
    want = fold(header).strip()
    known = [(index, fold(cell).strip()) for index, cell in enumerate(cells)
             if cell.strip() not in _SHORTENED]
    if not want or not known:
        return None
    values = set()
    for _, headers, rows in tables:
        heads = [fold(name).strip() for name in headers]
        position = heads.index(want) if want in heads else next(
            (index for index, name in enumerate(heads) if name and (want in name or name in want)),
            None)
        if position is None:
            continue
        for row in rows:
            if position < len(row) and all(index < len(row) and fold(row[index]).strip() == cell
                                           for index, cell in known):
                values.add(row[position].strip())
    return values.pop() if len(values) == 1 else None


def _limit(value):
    """(number, percent) of a threshold cell ("50%", "3", "60 %"), or None: one number."""
    text = str(value if value is not None else "").strip()
    if not isinstance(value, (int, float)) and len(re.findall(r"\d+(?:[.,]\d+)?", text)) != 1:
        return None
    number = verdict_checks._number(re.sub(r"^[^\d-]*|[^\d%]*$", "", text) or text)
    return None if number is None else (number, "%" in text)


def _limits(store, texts, skip):
    """{code: [(header, topic, bound, number, percent)]}: the thresholds of numbered items
    (R03 "Min. rendelkezésre állás": 50%) the source tables and the documents' markdown
    tables state, in a column whose header bounds it (min., legalább, max.)."""
    found = {}
    tables = [(name, headers, rows) for name, headers, rows in _source_tables(store, skip)]
    for name, headers, rows in tables + _md_tables(texts):
        bounded = [(index, header, verdict_checks._bound(header),
                    verdict_checks._topic(header)) for index, header in enumerate(headers)]
        bounded = [entry for entry in bounded if entry[2] and entry[3]]
        if not bounded:
            continue
        for row in rows:
            codes = {m.group(0) for value in row for m in _CODE.finditer(str(value or ""))}
            if len(codes) != 1:
                continue
            code = codes.pop()
            for index, header, bound, topic in bounded:
                limit = _limit(row[index]) if index < len(row) else None
                if limit is not None:
                    found.setdefault(code, []).append((header, topic, bound) + limit)
    return found


def _breaks(value, bound, number, percent):
    actual = verdict_checks._number(value)
    if actual is None:
        return None
    if percent and 0 < actual < 1 and number >= 1:
        actual *= 100  # a share written as a fraction (0.1 for 10%)
    if (bound == "ge" and actual < number) or (bound == "le" and actual > number):
        return actual
    return None


def _marked(row, headers, code, topic):
    """Whether an output row naming `code` says that its threshold of `topic` is not met:
    a negative verdict in a cell about the topic, by its header or its own words, or in
    the row's status column."""
    if code not in {m.group(0) for m in _CODE.finditer(_row_text(row))}:
        return False
    for index, value in enumerate(row):
        if not isinstance(value, str) or verdict_checks.verdict(value) != "not_met":
            continue
        header = headers[index] if index < len(headers) else ""
        if topic & (verdict_checks._topic(header) | verdict_checks._topic(value)) or \
                _STATUS.search(fold(header)):
            return True
    return False


def _shown(number):
    return ("%g" % number).replace(".", ",")


def shortfalls(store, texts, outputs, skip=()):
    """[(title, [labels])]: the output rows that show a numbered item's figure beyond the
    threshold the sources set for it (UC16 .52: R03's monthly availability 10 against the
    required 50%), while no output row of the item says that it is not met: the figure is
    there as data, unmarked. A share written as a fraction counts as a percentage against
    a percentage threshold. Labels: "R03: 10 / 50% (header)"."""
    limits = _limits(store, texts, set(skip or ()))
    if not limits:
        return []
    marked = set()
    for output in outputs:
        headers = list(output.get("columns") or [])
        for row in output.get("rows") or []:
            for code, entries in limits.items():
                for header, topic, *_ in entries:
                    if _marked(row, headers, code, topic):
                        marked.add((code, header))
    out = []
    for output in outputs:
        headers = list(output.get("columns") or [])
        labels = []
        for row in output.get("rows") or []:
            codes = {m.group(0) for m in _CODE.finditer(_row_text(row))} & set(limits)
            if len(codes) != 1:
                continue
            code = codes.pop()
            for header, topic, bound, number, percent in limits[code]:
                if (code, header) in marked:
                    continue
                for index, value in enumerate(row):
                    column = headers[index] if index < len(headers) else ""
                    if not topic & verdict_checks._topic(column):
                        continue
                    actual = _breaks(value, bound, number, percent)
                    if actual is None:
                        continue
                    label = "%s: %s / %s%s (%s)" % (code, _shown(actual), _shown(number),
                                                    "%" if percent else "", header)
                    if label not in labels:
                        labels.append(label)
                    break
        if labels:
            out.append((output["name"], labels))
    return out


def _lists(store, texts, skip):
    """{(prefix, dash, width): {numbers}}: the numbered code lists of the sources (at
    least MIN_FAMILY codes filling most of their range from 1)."""
    families = {}
    for _, headers, rows in _source_tables(store, set(skip or ())):
        for row in rows:
            for value in row:
                for prefix, dash, width, number in _codes(value):
                    families.setdefault((prefix, dash, width), set()).add(number)
    for _, line in _lines(texts):
        for prefix, dash, width, number in _codes(line):
            families.setdefault((prefix, dash, width), set()).add(number)
    return {family: numbers for family, numbers in families.items()
            if len(numbers) >= MIN_FAMILY and min(numbers) <= 2 and
            len(numbers) >= FAMILY_FILL * (max(numbers) - min(numbers) + 1)}


def requested_codes(request):
    """{(prefix, dash, width): {numbers}}: the code ranges the request names."""
    found = {}
    for m in _CODE_RANGE.finditer(str(request or "")):
        prefix, dash, low, other, other_dash, high = m.groups()
        if other and (other != prefix or other_dash != dash):
            continue
        first, last = int(low), int(high)
        if not first < last <= first + MAX_RANGE:
            continue
        found.setdefault((prefix, dash, len(low)), set()).update(range(first, last + 1))
    return found


def _code_column(rows, families):
    """The first column most of whose values open with a code of `families`."""
    width = max((len(row) for row in rows), default=0)
    for index in range(width):
        values = [str(row[index]).strip() for row in rows
                  if index < len(row) and row[index] not in (None, "")]
        if not values:
            continue
        leading = [_codes(value)[:1] for value in values if _CODE.match(value)]
        if sum(1 for codes in leading if codes and codes[0][:3] in families) \
                >= COVERED_SHARE * len(values):
            return index
    return None


def code_rows(store, texts, request, outputs, skip=()):
    """[(title, [missing], [repeated])]: the outputs keyed by the codes the request names
    as a range (or, when it asks for one row per item, by a numbered list of the sources)
    that leave some out, or, asked per item, hold one in more rows (X44). An output that
    lists only the exceptions (deviations, gaps, unverified claims) is not judged."""
    families = requested_codes(request)
    per_item = bool(_PER_ITEM.search(fold(request)))
    if not families and per_item:
        families = _lists(store, texts, skip)
    if not families:
        return []
    out = []
    for output in outputs:
        if _EXCEPTIONS.search(fold(output.get("name"))):
            continue
        rows = [list(row) for row in output.get("rows") or []]
        key = _code_column(rows, families)
        if key is None:
            continue
        counts = {}
        for row in rows:
            codes = _codes(row[key] if key < len(row) else "")[:1]
            for prefix, dash, width, number in codes:
                family = (prefix, dash, width)
                if family in families:
                    seen = counts.setdefault(family, {})
                    seen[number] = seen.get(number, 0) + 1
        missing, repeated = [], []
        for family, seen in sorted(counts.items()):
            numbers = families[family]
            if not set(seen) & numbers:
                continue
            missing += [_spell(family, number) for number in sorted(numbers - set(seen))]
            if per_item:
                repeated += [_spell(family, number) for number, count in sorted(seen.items())
                             if count > 1 and number in numbers]
        if missing or repeated:
            out.append((output["name"], missing, repeated))
    return out


def missing_codes(store, texts, request, outputs, skip=()):
    """[(title, [codes])]: the codes of a numbered list of the sources (at least
    MIN_FAMILY codes filling most of their range from 1) an output names partly: most of
    them, or any when the request asks for every item and the output has a status
    column."""
    lists = _lists(store, texts, skip)
    if not lists:
        return []
    every = bool(_EVERY.search(fold(request)))
    out = []
    for output in outputs:
        if _EXCEPTIONS.search(fold(output.get("name"))):
            continue
        named = {}
        for row in output.get("rows") or []:
            for prefix, dash, width, number in _codes(_row_text(row)):
                named.setdefault((prefix, dash, width), set()).add(number)
        status = any(_STATUS.search(fold(header)) for header in output.get("columns") or [])
        missed = []
        for family, numbers in sorted(lists.items()):
            present = named.get(family, set()) & numbers
            left = sorted(numbers - present)
            if not present or not left:
                continue
            if len(present) >= COVERED_SHARE * len(numbers) or (every and status):
                missed += [_spell(family, number) for number in left]
        if missed:
            out.append((output["name"], missed))
    return out
