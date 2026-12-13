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
- unregistered(store, skip): an id a source table refers to (kompetencia's igazolas_azon
  TAN-0577) that the register of such ids (the certificate export keyed by
  tanusitvany_azon, holding most of the referred ids) does not hold (UC16 R06, 40/4);
  unregistered_unmarked() names the outputs no row of which says so.
- availability(store, texts, request, skip): from a capacity plan (a person's booked or
  available percentage per month), the months of the work's period in which an item's
  holder is available less than the item's threshold (UC16 R03: 10% in 2027-02 and
  2027-03 against 50%, hidden by an average); availability_unmarked() names the outputs
  that do not mark them.
- contradictions(outputs): a row whose status contradicts its own finding ("Lejárt
  igazolás" beside "Teljesül", "Nincs hiányosság" beside "Nem teljesül").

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


LIST_CODES = 3          # a source table listing fewer codes of a kind is no list of them


def beyond_lists(store, text, texts=(), skip=()):
    """41/1 (UC14 .58: "Van-e a jegyzékben KOV-13?", the list holds KOV-01..KOV-12): the
    codes `text` names past the last one of a source table that lists at least LIST_CODES
    codes of their kind in a column; [] when it names a code of such a list the sources
    hold, or a gap inside the list (a row left out is a missing input, still asked). The
    list is what the files hold: whether it has a further row is no question to the user.
    Codes of other kinds (the tender's id) do not count."""
    named = [(m.group(0), m.group(1), m.group(2), int(m.group(3)))
             for m in _CODE.finditer(str(text or ""))]
    if not named:
        return []
    last = {}
    for _, _, rows in _source_tables(store, set(skip or ())):
        for position in range(max((len(row) for row in rows), default=0)):
            found = {}
            for row in rows:
                value = row[position] if position < len(row) else None
                m = _CODE.fullmatch(str(value).strip()) if value is not None else None
                if m:
                    found.setdefault((m.group(1), m.group(2)), set()).add(int(m.group(3)))
            for kind, numbers in found.items():
                if len(numbers) >= LIST_CODES:
                    last[kind] = max(last.get(kind, 0), max(numbers))
    listed = [(code, number > last[(prefix, dash)])
              for code, prefix, dash, number in named if (prefix, dash) in last]
    if not listed or not all(past for _, past in listed):
        return []
    held = source_ids(store, texts, skip)
    if any(code in held for code, _ in listed):
        return []
    return sorted({code for code, _ in listed})


# -- the reference date and the period --

def _period(request, texts, tables, work=False):
    """(start, end, where): the task's reference date, the end of its period (or None)
    and what stated the reference date. A submission or reference date wins over a start
    date, the request over the documents over the tables; the earliest of the first kind
    found. A date range under a period word is a start and an end. `work`: the start of
    the work (a start date or the period's) wins over a submission date (40/4)."""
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
    _, _, start, where = min(starts, key=lambda item: (item[0] != 1, item[1], item[2])) \
        if work else min(starts)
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
        # AJ8: a renewed certificate (a later validity of the same item) decides, so the
        # item's latest validity is kept, with or without a status
        tokens = sorted({_norm(token) for token in tokens})
        if not tokens:
            return
        key = tuple(tokens)
        if key not in items or until > items[key]["until"]:
            items[key] = {"label": ", ".join(tokens), "tokens": tokens, "until": until,
                          "status": _status(until, start, end), "source": source,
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
    items = {key: item for key, item in items.items() if item["status"]}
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


# -- 40/4 (UC16 .57): references missing from their register --

REGISTER_SHARE = 0.75   # the share of a column's ids its register must hold
MIN_REGISTERED = 2      # ... and at least this many

# A cell that says the record is not there ("nincs a nyilvántartásban", "missing").
_ABSENT = _words("hiany", "missing", "nincs", "not found", "not in ", "not listed",
                 "unregist", "unknown", "ismeretlen", "fehl", "nicht ", "unbekannt", "mangl",
                 "ikke ", "ukendt", inner=("nem szerepel", "nem talal", "nem lelheto",
                                           "nyilvantartatlan", "nicht vorhanden"))


def _id_column(rows, index):
    values = [str(row[index]).strip() for row in rows
              if index < len(row) and row[index] not in (None, "")]
    if not values or not all(_ITEM.fullmatch(value) and "-" in value for value in values):
        return None
    return values


def _family(value):
    return re.sub(r"\d", "#", value)


def unregistered(store, skip=()):
    """[{"token", "column", "source", "register", "key", "context"}]: the ids a source
    table's column refers to (UC16 kompetencia_nyilvantartas.igazolas_azon: TAN-0577)
    that its register leaves out: another source table whose column holds each of its
    ids once (tanusitvanyok.tanusitvany_azon) and most of this column's ids
    (REGISTER_SHARE). `context`: the other ids and codes of the referring row (its role
    R06, its holder D-1047). Decided by matching the ids, not by a model."""
    tables = _source_tables(store, set(skip or ()))
    registers = []
    for name, headers, rows in tables:
        # a register is keyed by its first column of ids (tanusitvany_azon), not by an id
        # it refers to further right (kompetencia's igazolas_azon)
        for index, header in enumerate(headers):
            values = _id_column(rows, index)
            if not values:
                continue
            if len(values) == len(rows) and len(set(values)) == len(values):
                registers.append((name, header, set(values)))
            break
    out, seen = [], set()
    for name, headers, rows in tables:
        for index, header in enumerate(headers):
            values = _id_column(rows, index)
            if not values:
                continue
            distinct = set(values)
            families = {_family(value) for value in distinct}
            best = None
            for other, key, listed in registers:
                if other == name or not families & {_family(value) for value in listed}:
                    continue
                matches = len(distinct & listed)
                share = matches / float(len(distinct))
                if matches >= MIN_REGISTERED and share >= REGISTER_SHARE and \
                        (best is None or share > best[0]):
                    best = (share, other, key, listed)
            if best is None:
                continue
            _, other, key, listed = best
            for row in rows:
                token = str(row[index]).strip() if index < len(row) and \
                    row[index] not in (None, "") else ""
                if not token or token in listed or token in seen:
                    continue
                seen.add(token)
                context = sorted({token_ for token_ in ids(_row_text(row))
                                  if token_ != token and ("-" in token_ or
                                                          _CODE.fullmatch(token_))})
                out.append({"token": token, "column": header, "source": name,
                            "register": other, "key": key, "context": context})
    return out[:MAX_ITEMS]


def unregistered_lines(found):
    """The unregistered references as facts for a prompt (empty without any)."""
    if not found:
        return []
    lines = ["", "Records referred to but missing from their register (computed by the "
             "engine by matching the ids of the source tables):"]
    for item in found:
        lines.append("- %s (%s, column %s%s): not in the register %s (column %s)" % (
            item["token"], item["source"], item["column"],
            ", row of %s" % ", ".join(item["context"]) if item["context"] else "",
            item["register"], item["key"]))
    lines.append("A requirement whose evidence is such a record is not verified: name the "
                 "record and that the register does not hold it as the reason in the row of "
                 "its item, and never put another record of the same holder in its place. "
                 "These facts are written in English for you only: say them in the words of "
                 "the answer's language, never quoting this heading or its English words.")
    return lines


def _negative(row):
    return any(isinstance(value, str) and not _no_gap(value) and
               (verdict_checks.verdict(value) == "not_met" or _ABSENT.search(fold(value)))
               for value in row)


def unregistered_unmarked(found, outputs):
    """[(title, [tokens])]: the unregistered references no output row names as missing
    (a row naming the id with a negative verdict or a word of absence), though an output
    row names their item or holder (R06's row built on another certificate, TAN-0560).
    Reported for the first output naming the context."""
    if not found:
        return []
    out = {}
    for item in found:
        marked, first = False, None
        for output in outputs:
            for row in output.get("rows") or []:
                named = ids(_row_text(row))
                if item["token"] in named and _negative(row):
                    marked = True
                elif first is None and named.intersection(item["context"]):
                    first = output["name"]
        if not marked and first is not None:
            out.setdefault(first, []).append(item["token"])
    return list(out.items())


# -- 40/4 (UC16 .57): availability by month, from the capacity plan --

# A header of the share booked elsewhere ("mas_projekt_foglaltsag_szazalek") or of the
# availability itself.
_BOOKED = _words("booked", "booking", "occupied", "allocat", "utiliz", "auslast", "belegt",
                 "gebucht", "optaget", "belagt", "belaeg",
                 inner=("foglalt", "lekot", "lefoglal"))
_AVAILABLE = _words("availab", "verfugbar", "verfuegbar", "radighed", "tilgaeng",
                    inner=("rendelkezesre all", "rendelkezesre_all", "rendelkezesreall"))
_PERCENT_HEADER = _words("percent", "prozent", "procent", inner=("szazalek", "%"))
_YEAR_MONTH = re.compile(r"^\s*((?:19|20)\d{2})\s?[-./]\s?(\d{1,2})\b")


def _month_column(rows):
    for index in range(max((len(row) for row in rows), default=0)):
        values = [str(row[index]) if index < len(row) and row[index] is not None else ""
                  for row in rows]
        months = [_YEAR_MONTH.match(value) for value in values]
        if all(months) and all(1 <= int(m.group(2)) <= 12 for m in months):
            return index, [(int(m.group(1)), int(m.group(2))) for m in months]
    return None


def _holder_column(rows):
    """The first column of ids that repeat (a person with a row per month)."""
    for index in range(max((len(row) for row in rows), default=0)):
        values = _id_column(rows, index)
        if values and len(values) == len(rows) and len(set(values)) < len(values):
            return index, values
    return None


def _share_column(headers, rows):
    """(index, header, booked): the column of the share booked elsewhere (booked True)
    or available, in percent (0-100): by its header, all its values numbers."""
    for index, header in enumerate(headers):
        folded = fold(header).replace("_", " ")
        booked = bool(_BOOKED.search(folded))
        if not booked and not _AVAILABLE.search(folded):
            continue
        numbers = [verdict_checks._number(row[index]) if index < len(row) else None
                   for row in rows]
        if any(number is None or not 0 <= number <= 100 for number in numbers):
            continue
        if not (_PERCENT_HEADER.search(folded) or max(numbers) > 1 or
                any("%" in str(row[index]) for row in rows)):
            continue
        return index, header, booked
    return None


def availability(store, texts, request, skip=()):
    """{"source", "column", "booked", "items": [{"code", "holder", "header", "limit",
    "months": [(month, available)]}]}: the months of the period in which a numbered item's
    holder is available for less than the threshold the sources set (UC16 R03, D-1043:
    2027-02 and 2027-03 10% against the required 50%). The availability is read from a
    capacity plan (a source table of a holder, a month and the share booked elsewhere or
    available), as 100 minus the share booked elsewhere; the threshold from a column of
    the item's minimal availability; the item's holder from a source row naming both.
    None when any of them is missing (nothing is guessed)."""
    skip = set(skip or ())
    tables = _source_tables(store, skip)
    plan = None
    for name, headers, rows in tables:
        if len(rows) < 2:
            continue
        months, holders = _month_column(rows), _holder_column(rows)
        share = _share_column(headers, rows)
        if months and holders and share and len({months[0], holders[0], share[0]}) == 3:
            plan = (name, months[1], holders[1], share, rows)
            break
    if plan is None:
        return None
    name, months, holders, (index, column, booked), rows = plan
    limits = {}
    for code, entries in _limits(store, texts, skip).items():
        for header, _topic, bound, number, percent in entries:
            if bound == "ge" and _AVAILABLE.search(fold(header).replace("_", " ")):
                limits.setdefault(code, (header, number * 100 if not percent and
                                         number <= 1 else number))
    if not limits:
        return None
    people = set(holders)
    owners = {}
    for _, _, table_rows in tables:
        for row in table_rows:
            text = _row_text(row)
            codes = {m.group(0) for m in _CODE.finditer(text)} & set(limits)
            named = {token for token in _ITEM.findall(text)} & people
            if len(codes) == 1 and named:
                owners.setdefault(codes.pop(), set()).update(named)
    start, end, _ = _period(request, texts, tables, work=True)
    items = []
    for code in sorted(owners):
        header, limit = limits[code]
        for holder in sorted(owners[code]):
            short = []
            for (year, month), person, row in zip(months, holders, rows):
                if person != holder:
                    continue
                first = datetime.date(year, month, 1)
                last = datetime.date(year, month, calendar.monthrange(year, month)[1])
                if (start is not None and last < start) or (end is not None and first > end):
                    continue
                value = verdict_checks._number(row[index])
                available = 100 - value if booked else value
                if available < limit:
                    short.append(("%04d-%02d" % (year, month), available))
            if short:
                items.append({"code": code, "holder": holder, "header": header,
                              "limit": limit, "months": sorted(short)})
    if not items:
        return None
    return {"source": name, "column": column, "booked": booked, "items": items[:MAX_ITEMS]}


def availability_lines(found):
    """The months below the availability threshold as facts for a prompt."""
    if not found:
        return []
    lines = ["", "Monthly availability below the threshold (computed by the engine from %s: "
             "availability = %s in that month, in percent, months of the period):" % (
                 found["source"], "100%% minus the column %s" % found["column"]
                 if found["booked"] else "the column %s" % found["column"])]
    for item in found["items"]:
        lines.append("- %s (%s): %s; required at least %s%% (%s)" % (
            item["code"], item["holder"], "; ".join(
                "%s: %s%%" % (month, _shown(value)) for month, value in item["months"]),
            _shown(item["limit"]), item["header"]))
    lines.append("A month below the threshold means the requirement is not met: mark it in "
                 "the row of the item, with the months and their figures, never only an "
                 "average over the months. Write every availability and threshold as a "
                 "percentage (10%, 50%), never as a fraction (0.1). These facts are written "
                 "in English for you only: say them in the words of the answer's language, "
                 "never quoting this heading or its English words.")
    return lines


def availability_unmarked(found, outputs):
    """[(title, [labels])]: the items below their availability threshold in a month that
    no output row marks (a negative verdict about the availability, or next to its month
    or its figure), though an output row names the item or its holder. Labels: "R03:
    2027-02 10% / 50%"."""
    if not found:
        return []
    out = {}
    for item in found["items"]:
        names = {item["code"], item["holder"]}
        months = [month for month, _ in item["months"]]
        figures = {_shown(value) for _, value in item["months"]}
        marked, first = False, None
        for output in outputs:
            headers = list(output.get("columns") or [])
            for row in output.get("rows") or []:
                if not ids(_row_text(row)) & names:
                    continue
                first = first or output["name"]
                values = [value for value in row if isinstance(value, str)]
                about = any(_AVAILABLE.search(fold(value)) or
                            any(month in value for month in months) or
                            any(re.search(r"(?<![\d,.])%s\s?%%" % re.escape(figure), value)
                                for figure in figures) for value in values)
                for position, value in enumerate(row):
                    if not isinstance(value, str) or \
                            verdict_checks.verdict(value) != "not_met":
                        continue
                    header = headers[position] if position < len(headers) else ""
                    if about or _AVAILABLE.search(fold(header)):
                        marked = True
        if not marked and first is not None:
            out.setdefault(first, []).append("%s: %s / %s%%" % (
                item["code"], ", ".join("%s %s%%" % (month, _shown(value))
                                        for month, value in item["months"]),
                _shown(item["limit"])))
    return list(out.items())


# -- 40/4 (UC16 .57): a row whose status contradicts its own finding --

# A finding cell that says there is nothing wrong ("Nincs hiányosság", "no gap").
_NO_GAP = ("nincs hiany", "nincs elteres", "nincs problema", "nincs eszrevetel", "no gap",
           "no deviation", "no issue", "no shortfall", "none", "keine abweichung",
           "kein mangel", "keine", "ingen afvig", "ingen mangl", "ingen")
_GAP_HEADER = _words("gap", "shortfall", "deviation", "issue", "mangel", "abweich", "afvig",
                     "mangl", inner=("hiany", "elteres", "problema"))


def _no_gap(value):
    text = " ".join(re.findall(r"[a-z0-9]+", fold(value)))
    return any(text == words or text.startswith(words + " ") or
               (len(words) > 6 and text.startswith(words)) for words in _NO_GAP)


def _status_columns(headers, rows):
    """The status columns of a table: a status header, most of its values a verdict."""
    out = []
    for index, header in enumerate(headers):
        if not _STATUS.search(fold(header)):
            continue
        values = [row[index] for row in rows if index < len(row)
                  and isinstance(row[index], str) and row[index].strip()]
        if values and sum(1 for value in values if verdict_checks.verdict(value)) \
                >= 0.6 * len(values):
            out.append(index)
    return out


def contradictions(outputs):
    """[(title, [labels])]: rows whose status says one thing and their own finding the
    other (UC16 .57: R02 "Lejárt igazolás" next to "Teljesül", R03 "Nincs hiányosság"
    next to "Nem teljesül"): a met status beside a short finding that is negative (an
    item called expired, or a "not met" verdict in a gap, status or validity column); a
    not met status beside a gap column saying in words that there is none, with no
    not met status beside a gap column saying in words that there is none, with no
    negative finding in the row. The last status column is the row's status; a table whose
    status columns rate criteria and disagree in a row has none. Labels:
    "R02 (Lejárt igazolás / Teljesül)"."""
    out = []
    for output in outputs:
        headers = list(output.get("columns") or [])
        rows = [list(row) for row in output.get("rows") or []]
        status = _status_columns(headers, rows)
        if not status:
            continue
        # verdicts by criteria ("Gyakorlat teljesül", "Állás teljesül") at odds in a row:
        # none of them is the row's status
        if any(len({verdict_checks.verdict(row[index]) for index in status
                    if index < len(row)} - {None}) > 1 for row in rows):
            continue
        status = status[-1]
        key = _key_column(headers, rows)
        labels = []
        for row in rows:
            state = verdict_checks.verdict(row[status]) if status < len(row) else None
            if state is None:
                continue
            negative, clear = None, None
            for position, value in enumerate(row):
                header = fold(headers[position] if position < len(headers) else "")
                if position == status or not isinstance(value, str) or not value.strip() \
                        or len(value) > LONG_TEXT or _EXPLAIN.search(header):
                    continue
                folded = fold(value)
                gap = bool(_GAP_HEADER.search(header))
                if gap and _no_gap(value):
                    clear = clear or value
                elif (_EXPIRED.search(folded) and not _EXPIRING.search(folded)) or \
                        (verdict_checks.verdict(value) == "not_met" and
                         (gap or _STATUS.search(header) or _VALID.search(header))):
                    negative = negative or value
            if state == "met" and negative:
                finding = negative
            elif state == "not_met" and clear and not negative:
                finding = clear
            else:
                continue
            name = str(row[key]).strip() if key is not None and key < len(row) else ""
            labels.append("%s (%s / %s)" % (name or "?", finding.strip(),
                                             str(row[status]).strip()))
        if labels:
            out.append((output["name"], labels))
    return out
