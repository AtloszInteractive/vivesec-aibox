"""The record a question names by its identifier, in the context (test 8, X16).

"Hány óra telt el az ML-2026-0456 munkalap bejelentése és a kiszállás között, és
teljesült-e a szerződéses vállalás?" was answered from another work order's row
(2026-09-03 10:00 -> 09-04 15:30): the search's best few passages did not hold
the ML-2026-0456 row (a register of many rows is many chunks, and short
documents full of the question's words rank above them), so the model computed
from the row it had. An identifier is not a topic: the passage that writes it is
what the question asks about, whatever the ranking. So, for a chat question:

- the record identifiers it writes ("ML-2026-0456", "KÁR-2026-4117",
  "TAN-FM-19044"; letters, then digit groups, three digits at least) are looked
  up by exact match over the caller's scope (/rag/match_chunks, ACL applied
  there and again by the caller), and a chunk counts only when it writes the
  identifier itself (not "ML-2026-04567");
- each such chunk goes into the context whole and verbatim, before the search's
  passages; for a table row ("Header: value; ..." or "| a | b |") a context of
  the box's own goes first: the row copied verbatim, the time between the
  row's dates computed here ("79 hours 0 minutes"), and the rule that any
  figure about the record comes from this row, never another one;
- a code many rows write (an article on every invoice line of every month,
  34/4) gets one context with all of its rows (read from up to MAX_ROW_CHUNKS
  chunks), each an entry of its own period: the figures of the period asked
  come from every row of that period, never from another period's row; its
  rows lead on to no linked record;
- the other identifiers the row writes (its contract "SZ-2024-011") are looked
  up the same way, one step only, in other files than the row's own, so the
  question's second half has its source too;
- an identifier no visible passage writes is said in a search note: its
  figures must not be taken from another record.

The search's passages follow, deduplicated, cut to the token budget (the pinned
ones are never cut). Pure stdlib, no I/O: the caller passes the lookup.
"""
import datetime
import re
import unicodedata

ORIGIN = "record-pin"
MAX_IDS = 3
MAX_CHUNKS = 3
# The chunks a named record's rows are read from (its rows go in, not the chunks whole)
MAX_ROW_CHUNKS = 8
MAX_RECORD_ROWS = 12
MAX_LINKED = 2
MAX_SECOND_HOP = 1
LINKED_CHUNKS = 2
MATCH_LIMIT = 20
MAX_ROWS = 5

# Letters, optionally with a few digits (US7, TAN), an optional second such group (TAN-FM,
# E-T01), then digit groups; a Hungarian suffix after a hyphen ("ML-2026-0456-os") is not
# part of it. X51 (UC35): "US7-22-0198" (a serial number) was no identifier, so the work
# order's row did not lead to the device register that names its customer and contract.
_ID = re.compile(r"(?<![^\W_])([^\W\d_]{1,6}\d{0,3}(?:-[^\W\d_]{1,6}\d{0,3})?"
                 r"(?:[-/]\d[0-9A-Za-z]*)+)(?![^\W_])", re.UNICODE)
# Standards, months and similar codes are not records.
_NOT_ID = {"iso", "en", "din", "msz", "iec", "ieee", "rfc", "covid", "sars", "gdpr",
           "jan", "feb", "febr", "mar", "marc", "apr", "maj", "may", "jun", "jul", "aug",
           "sep", "szept", "sept", "okt", "oct", "nov", "dec", "q", "h", "kw", "w"}

_DATETIME = re.compile(r"(?<!\d)((?:19|20)\d{2})\s?[-./]\s?(\d{1,2})\s?[-./]\s?(\d{1,2})\.?"
                       r"(?:[ T]+(\d{1,2}):(\d{2})(?::\d{2})?)?(?![\d:])")


def estimate_tokens(text):
    """The RAG's own context budget estimate (rag_service/store.py)."""
    return int(len((text or "").split()) * 1.3) + 1


def _fold(text):
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def identifiers(text):
    """The record identifiers the text writes, in order, as written."""
    out, seen = [], set()
    for match in _ID.finditer(unicodedata.normalize("NFC", text or "")):
        ident = match.group(1)
        letters = re.split(r"[-/]", ident, 1)[0].rstrip("0123456789")
        if _fold(letters) in _NOT_ID or sum(ch.isdigit() for ch in ident) < 3:
            continue
        key = _fold(ident)
        if key not in seen:
            seen.add(key)
            out.append(ident)
    return out


def _writes(text, ident):
    """Does the text write the identifier itself (not as part of a longer one)?"""
    pattern = r"(?<![^\W_])%s(?![0-9A-Za-z]|[-/]\d)" % re.escape(_fold(ident))
    return re.search(pattern, _fold(text)) is not None


def _value_of(text):
    """(datetime, has_time) of a cell value that is a date, or None."""
    match = _DATETIME.fullmatch((text or "").strip())
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    try:
        if hour is None:
            return datetime.datetime(int(year), int(month), int(day)), False
        return datetime.datetime(int(year), int(month), int(day), int(hour), int(minute)), True
    except ValueError:
        return None


def _cells(line):
    """[(label, value)] of a row line: "Header: value; ..." or "| a | b |"."""
    if "|" in line:
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
    else:
        parts = [p.strip() for p in line.split(";")]
    out = []
    for part in parts:
        label, sep, value = part.partition(": ")
        out.append((label.strip(), value.strip()) if sep else (None, part))
    return out


def is_row(line):
    """A table row of the RAG's rendering ("Header: value; Header: value") or a
    markdown table row ("| a | b |")."""
    line = (line or "").strip()
    if line.startswith("|") and line.count("|") >= 3:
        return True
    return line.count("; ") >= 1 and line.count(": ") >= 2


def _duration(delta, has_time):
    if not has_time:
        return "%d days" % abs(delta.days)
    minutes = abs(int(delta.total_seconds())) // 60
    hours, rest = divmod(minutes, 60)
    days, day_hours = divmod(hours, 24)
    text = "%d hours %d minutes" % (hours, rest)
    if days:
        text += " (%d days %d hours %d minutes)" % (days, day_hours, rest)
    return text


def elapsed(line):
    """The time between the dates of a row, in their order: ["Bejelentés 2026-11-02
    08:15 -> Kiszállás 2026-11-05 15:15: 79 hours 0 minutes (3 days 7 hours 0
    minutes)"]. Between consecutive dates and, of more than two, the first and the
    last; a date with a time is not paired with one without."""
    found = []
    for label, value in _cells(line):
        parsed = _value_of(value)
        if parsed is not None:
            found.append((label, value, parsed[0], parsed[1]))
    if not 2 <= len(found) <= 4:
        return []
    pairs = [(found[i], found[i + 1]) for i in range(len(found) - 1)]
    if len(found) > 2:
        pairs.append((found[0], found[-1]))
    out = []
    for a, b in pairs:
        if a[3] != b[3]:
            continue
        delta = b[2] - a[2]
        first = "%s %s" % (a[0], a[1]) if a[0] else a[1]
        second = "%s %s" % (b[0], b[1]) if b[0] else b[1]
        note = "" if delta.total_seconds() >= 0 else " (the second is the earlier)"
        out.append("%s -> %s: %s%s" % (first, second, _duration(delta, a[3]), note))
    return out


def _table_head(lines, upto):
    """The Sheet:/Columns: lines (or the markdown header) above line `upto`."""
    head = []
    for line in lines[:upto]:
        stripped = line.strip()
        if stripped.startswith("Sheet:"):
            head = [stripped]
        elif stripped.startswith("Columns:"):
            head = [h for h in head if h.startswith("Sheet:")] + [stripped]
    if head:
        return head
    for i in range(upto - 1, -1, -1):
        stripped = lines[i].strip()
        if re.fullmatch(r"\|[\s:\-|]+\|", stripped) and i > 0:
            return [lines[i - 1].strip()]
    return []


def _row_lines(entries, limit):
    """[(path, head, row)] of the rows of [(chunk, row indexes)], the same row of a file
    once, at most `limit`."""
    out, seen = [], set()
    for chunk, rows in entries:
        lines = (chunk.get("text") or "").split("\n")
        path = chunk.get("source_path") or ""
        for index in rows:
            row = lines[index].strip()
            if (path, row) in seen:
                continue
            seen.add((path, row))
            if len(out) >= limit:
                return out, False
            out.append((path, _table_head(lines, index), row))
    return out, True


def _record_context(ident, entries, via=None, every=True):
    """The box's context of a record: the rows of [(chunk, row indexes)] that write
    `ident`, with the rule for reading them. `every`: no other passage writes it."""
    rows, shown_all = _row_lines(entries, MAX_ROWS if via is not None else MAX_RECORD_ROWS)
    chunk = entries[0][0]
    path = chunk.get("source_path") or ""
    files = []
    for row_path, _, _ in rows:
        if row_path not in files:
            files.append(row_path)
    if via is not None:
        # X51 (UC35): the work order names a serial number; the register's row of that
        # serial names the customer and the contract the work order is judged by.
        out = ["LINKED RECORD %s: the row of the sources that writes %s, which the row of %s "
               "names, found by the identifier itself, not by a search. What it gives for %s "
               "(its customer, contract, owner or type) applies to %s." % (
                   ident, ident, via, ident, via)]
    elif len(rows) == 1:
        out = ["NAMED RECORD %s: the row of the sources that writes it, found by the identifier "
               "itself, not by a search. Every figure, date or time about %s comes from this "
               "row only, never from another row or record." % (ident, ident)]
    else:
        # 34/4 (UC07): an article code is written by a row of every invoice line of every
        # month. "This row only" over the September row made October's price 312 for 341.
        out = ["NAMED RECORD %s: the %d rows of the sources that write it, found by the "
               "identifier itself, not by a search (%s). Each row is a separate entry with its "
               "own date or period, told by its date and its file's name. Take every figure "
               "about %s for the period or entry the question asks about from the rows of that "
               "period or entry, from every one of them; never from a row of another period, "
               "another file's kind of data or another record." % (
                   ident, len(rows),
                   "every row that writes it" if every and shown_all
                   else "more rows may write it", ident)]
    times, shown, last = [], [], None
    for number, (row_path, head, row) in enumerate(rows, 1):
        if (row_path, tuple(head)) != last:
            out.append("File: %s" % row_path.rsplit("/", 1)[-1])
            out.extend(head)
            last = (row_path, tuple(head))
        out.append("Row: %s" % row)
        shown.append(row if len(files) == 1 else
                     "%s: %s" % (row_path.rsplit("/", 1)[-1], row))
        if via is None:
            found = elapsed(row)
            times.extend(found if len(rows) == 1 else
                         ["row %d: %s" % (number, t) for t in found])
    if times:
        out.append("Time between the dates of %s (computed by the box, in the row's order):"
                   % ("this row" if len(rows) == 1 else "each row"))
        out.extend("- " + t for t in times)
    # The source card shows the row itself, not the instruction above it (X31).
    context = {"text": "\n".join(out), "display": "\n".join(shown), "source_path": path,
               "title": path.rsplit("/", 1)[-1], "corpus_id": chunk.get("corpus_id"),
               "page_number": chunk.get("page_number"), "chunk_id": None, "score": 1.0,
               "origin": ORIGIN}
    if via is not None:
        # AL12: a step on by an identifier, not a named record (linked_records may refine it)
        context["linked_via"] = via
    return context


def _note(missing):
    text = ("SEARCH NOTE: no passage of the documents the user may see writes %s. Say that "
            "it was not found; do not take its figures, dates or times from another record."
            % ", ".join(missing))
    return {"text": text, "source_path": None, "title": "named record", "corpus_id": None,
            "page_number": None, "chunk_id": None, "score": 1.0, "origin": "search-note"}


def _chunks_writing(ident, match, allowed, limit, skip_paths=()):
    """(chunks, all_found): up to `limit` visible chunks that write `ident`, and whether
    they are all of them (no further chunk writes it, the match was not cut)."""
    out = []
    found = match(ident) or []
    for chunk in found:
        path = chunk.get("source_path") or ""
        if (path in skip_paths or not allowed(path)
                or not _writes(chunk.get("text") or "", ident)):
            continue
        if len(out) >= limit:
            return out, False
        out.append(dict(chunk, score=chunk.get("score") or 1.0))
    return out, len(found) < MATCH_LIMIT


def pin(question, match, contexts, max_tokens, allowed=None):
    """(contexts, info): the passages that write the identifiers `question` names
    first (a table row's own context before its chunk), then `contexts` without
    them, cut to `max_tokens`. `match(identifier)` returns the visible chunks
    that may write it (/rag/match_chunks); `allowed(path)` narrows them further
    (the chat's focus). info is None when the question names no identifier."""
    asked = identifiers(question)[:MAX_IDS]
    if not asked:
        return contexts, None
    allowed = allowed or (lambda path: True)
    pinned, records, linked, missing, found = [], [], [], [], {}
    seen = set()
    budget = [0]

    def add(chunk):
        # The first passage always goes; the others while the budget holds them.
        key = chunk.get("chunk_id") or (chunk.get("source_path"), chunk.get("text"))
        cost = estimate_tokens(chunk.get("text"))
        if key in seen or (pinned and budget[0] + cost > max_tokens):
            return False
        seen.add(key)
        budget[0] += cost
        pinned.append(chunk)
        return True

    asked_keys = {_fold(i) for i in asked}
    follow = []
    complete = True

    def named_by(lines, rows, ident, path, into):
        # the identifiers a record's rows name, to follow one step on
        for index in rows[:MAX_ROWS]:
            for other in identifiers(lines[index]):
                if _fold(other) not in asked_keys and _fold(other) != _fold(ident) \
                        and other not in [f[0] for f in follow + into]:
                    into.append((other, path, ident))

    for ident in asked:
        # 34/4 (UC07): the rows come from more chunks than go in whole; a two-row CSV chunk
        # each, the third chunk of KRT-0450 left October's second invoice line out
        chunks, whole = _chunks_writing(ident, match, allowed, MAX_ROW_CHUNKS)
        if not chunks:
            missing.append(ident)
            continue
        complete = complete and whole
        found[ident] = 0
        entries = []
        for number, chunk in enumerate(chunks):
            lines = (chunk.get("text") or "").split("\n")
            rows = [i for i, line in enumerate(lines) if _writes(line, ident) and is_row(line)]
            if rows:
                entries.append((chunk, rows))
            added = number < MAX_CHUNKS and add(chunk)
            if not added and not rows:
                complete = False
        if entries:
            record = _record_context(ident, entries, every=whole)
            records.append(record)
            budget[0] += estimate_tokens(record["text"])
            shown, all_shown = _row_lines(entries, MAX_RECORD_ROWS)
            found[ident] = len(shown)
            complete = complete and all_shown
            if len(shown) == 1:
                # the record's own row leads on; the rows of a code written by many entries
                # (an article on every invoice line) name other records, not its own
                chunk, rows = entries[0]
                named_by((chunk.get("text") or "").split("\n"), rows, ident,
                         chunk.get("source_path") or "", follow)
    # X51 (UC35): one step on from a linked record's row too (work order -> serial ->
    # the register's row -> its contract), MAX_SECOND_HOP identifiers
    second = []
    for hop, (others, limit) in enumerate(((follow, MAX_LINKED), (second, MAX_SECOND_HOP))):
        for other, own_path, via in others[:limit]:
            chunks, _ = _chunks_writing(other, match, allowed, LINKED_CHUNKS,
                                        skip_paths={own_path})
            if chunks:
                linked.append(other)
            for chunk in chunks:
                lines = (chunk.get("text") or "").split("\n")
                rows = [i for i, line in enumerate(lines)
                        if _writes(line, other) and is_row(line)]
                if rows and hop == 0:
                    record = _record_context(other, [(chunk, rows)], via=via)
                    cost = estimate_tokens(record["text"])
                    if budget[0] + cost <= max_tokens:
                        records.append(record)
                        budget[0] += cost
                    named_by(lines, rows, other, chunk.get("source_path") or "", second)
                add(chunk)
    forced = records + pinned
    used = sum(estimate_tokens(c.get("text")) for c in forced)
    rest = []
    for context in contexts or []:
        key = context.get("chunk_id") or (context.get("source_path"), context.get("text"))
        if key in seen:
            continue
        cost = estimate_tokens(context.get("text"))
        if used + cost > max_tokens:
            continue
        seen.add(key)
        used += cost
        rest.append(context)
    out = forced + rest
    if missing:
        out.append(_note(missing))
    # X48: complete when every named record was found and every passage that writes it is
    # in the context (no counting note needed for its rows)
    info = {"ids": asked, "rows": found, "linked": linked, "missing": missing,
            "pinned": len(pinned), "complete": complete and not missing}
    return out, info
