"""The register rows a question's documents point to (test 20, AJ12).

"We received complaint PN-2026-0532 about an infusion pump. Summarize what happened and
what service found, and write a reply letter to the customer." The complaint form and the
service report came into the context, the CAPA register beside them did not (or did, and
the model did not tie it in): the row of CAPA-2026-007 writes the service report's fault
code (HK-OKK) and the complaint's lot only inside a range ("VF-300: L2406–L2410" for
L2408), so neither the search nor the exact match of the question's identifier finds it.
What ties a register row to a case is the codes the case's documents write, not the
question's words. So, for a chat question:

- the keys of the context's documents (not tables) are taken: record identifiers
  (record_pin.identifiers: "SZL-2026-1190", "VF3-24-11873", "VF-300"), codes in capitals
  ("HK-OKK") and compact codes ("L2408"), at most MAX_KEYS, those written by more than one
  of the documents first;
- they are looked up by exact match (/rag/match_chunks, the caller's scope and ACL), and the
  table rows of other files that write one, with the table passages already in the context,
  are the candidates;
- a compact code counts as written by a row that writes a range holding it ("L2406–L2410",
  "L2406-2410", "L2406 to L2410": the same letters, the same number of digits);
- a row that writes another code of a key's shape and not the key (another lot "L2405",
  another serial, another fault code "HK-KIJ") speaks against the tie;
- a row is linked when the keys it writes outnumber those speaking against it by two, or it
  writes one key no other candidate row writes and nothing speaks against it; at most
  MAX_ROWS rows, the best tied first;
- each linked row goes into the context as a box context (record_pin.ORIGIN): the row
  verbatim, under its table's header, with the keys that tie it and the rule that it
  belongs to the same case and is named in the answer where it bears on the question;
- a row record_pin stepped to (linked_via: the product code "VF-300" the report names, on
  every row of that product) is not taken as given (test 22, AL12): that step says only
  that its rows apply, not the range nor why. The rows linked here, and the rows that
  speak against the case, leave the step; a step without a row goes.

Pure stdlib, no I/O: the caller passes the lookup.
"""
import re
import unicodedata

import record_pin

MAX_SOURCE_FILES = 4
MAX_KEYS = 8
MAX_ROWS = 3
MATCH_LIMIT = 40
MIN_KEY_LEN = 4

TABLE_EXTS = frozenset((".xlsx", ".xlsm", ".xls", ".csv", ".tsv", ".ods"))

# "HK-OKK", "QA-REL-2": capitals (a digit or two) joined by hyphens, every part two at least.
_CAPS_CODE = re.compile(r"(?<![\w-])([A-Z][A-Z0-9]{1,7}(?:-[A-Z0-9]{2,8})+)(?![\w-])")
# "L2408", "SN104233": one to three letters glued to three to eight digits.
_COMPACT = re.compile(r"(?<![\w-])([A-Za-z]{1,3})(\d{3,8})(?![\w-])")
# A range of compact codes: "L2406–L2410", "L2406-2410", "L2406 .. L2410", "L2406 to L2410".
_RANGE = re.compile(r"(?<![\w-])([A-Za-z]{1,3})(\d{3,8})\s*(?:[-\u2010-\u2015]|\.\.|to|bis|til)"
                    r"\s*([A-Za-z]{1,3})?(\d{3,8})(?![\w-])", re.IGNORECASE)
# Capitals that are words or standards, not codes.
_NOT_CODE = {"iso", "en", "din", "msz", "iec", "ieee", "rfc", "covid", "sars", "gdpr", "ce",
             "usb", "pdf", "faq", "ok", "eu", "us", "uk", "hr", "it", "ai", "qa"}


def _fold(text):
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _ext(path):
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _name(path):
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1]


def is_table(context):
    """A passage of a table file (its rows "Header: value; ...")."""
    return _ext(context.get("source_path")) in TABLE_EXTS


def keys(text):
    """The codes a document writes, in order, as written: record identifiers, codes in
    capitals and compact codes."""
    text = unicodedata.normalize("NFC", text or "")
    found = []
    for ident in record_pin.identifiers(text):
        found.append((text.find(ident), ident))
    for match in _CAPS_CODE.finditer(text):
        code = match.group(1)
        if (_fold(code.split("-", 1)[0]) in _NOT_CODE
                or sum(ch.isdigit() for ch in code) >= 3):
            continue
        found.append((match.start(1), code))
    for match in _COMPACT.finditer(text):
        if _fold(match.group(1)) in _NOT_CODE:
            continue
        found.append((match.start(1), match.group(0)))
    out, seen = [], set()
    for _, key in sorted(found, key=lambda item: item[0]):
        folded = _fold(key)
        if len(key) < MIN_KEY_LEN or folded in seen:
            continue
        seen.add(folded)
        out.append(key)
    return out


def _compact(key):
    """(letters, number, digits) of a compact code ("L2408" -> ("l", 2408, 4)), or None."""
    match = _COMPACT.fullmatch(key or "")
    if not match:
        return None
    return _fold(match.group(1)), int(match.group(2)), len(match.group(2))


def _shape(key):
    """What another code of the same kind looks like: its first part's letters kept, its
    digit runs and later letter parts counted ("L2408" -> "l#4", "HK-OKK" -> "hk-@3",
    "SZL-2026-1190" -> "szl-#4-#4")."""
    first, *rest = _fold(key).split("-")
    first = re.sub(r"\d{3,}", lambda m: "#%d" % len(m.group(0)), first)
    rest = [re.sub(r"\d+", lambda m: "#%d" % len(m.group(0)), part) if any(
        ch.isdigit() for ch in part) else "@%d" % len(part) for part in rest]
    return "-".join([first] + rest)


def _ranges(row):
    """[(letters, low, high, digits, as written)] of the compact code ranges a row writes."""
    out = []
    for match in _RANGE.finditer(row or ""):
        letters, low, other, high = match.groups()
        if (other and _fold(other) != _fold(letters)) or len(low) != len(high):
            continue
        if int(low) > int(high):
            continue
        out.append((_fold(letters), int(low), int(high), len(low), match.group(0)))
    return out


def _codes_of(row):
    """Every code of the row, folded, with the compact codes the ranges' ends write."""
    return {_fold(k) for k in keys(row)}


def ties(row, key):
    """How the row writes `key`: the key itself, or the range ("L2406–L2410") that holds a
    compact code; None when it does not."""
    if record_pin._writes(row, key):
        return key
    compact = _compact(key)
    if compact is None:
        return None
    letters, number, digits = compact
    for r_letters, low, high, r_digits, written in _ranges(row):
        if r_letters == letters and r_digits == digits and low <= number <= high:
            return written
    return None


def conflicts(row, key):
    """Does the row write another code of `key`'s shape and not `key` (another lot,
    serial or report: the row is about another record)?"""
    if ties(row, key):
        return False
    shape = _shape(key)
    if any(_shape(code) == shape for code in _codes_of(row)):
        return True
    compact = _compact(key)
    return compact is not None and any(
        r[0] == compact[0] and r[3] == compact[2] for r in _ranges(row))


def case_keys(contexts):
    """(keys, files): the keys of the document passages (not tables, not the box's own) of
    the first MAX_SOURCE_FILES files, those written by more files first; and those files."""
    files, by_file = [], {}
    for context in contexts or ():
        path = context.get("source_path")
        if not path or context.get("origin") or is_table(context):
            continue
        if path not in by_file:
            if len(files) >= MAX_SOURCE_FILES:
                continue
            files.append(path)
            by_file[path] = []
        for key in keys(context.get("text")):
            if _fold(key) not in {_fold(k) for k in by_file[path]}:
                by_file[path].append(key)
    count, first, order = {}, {}, []
    for path in files:
        for key in by_file[path]:
            folded = _fold(key)
            if folded not in count:
                first[folded] = key
                order.append(folded)
            count[folded] = count.get(folded, 0) + 1
    ranked = sorted(order, key=lambda k: (-count[k], order.index(k)))
    return [first[k] for k in ranked[:MAX_KEYS]], [p for p in files if by_file[p]]


def _rows(chunk):
    """[(head, row)] of a table chunk's rows."""
    lines = (chunk.get("text") or "").split("\n")
    return [(record_pin._table_head(lines, i), line.strip())
            for i, line in enumerate(lines) if record_pin.is_row(line)]


def _context(path, head, row, tied, sources, chunk):
    tie = "; ".join(
        ("%s is inside the range %s the row writes" % (key, how)) if how != key
        else ("the row writes %s" % key) for key, how in tied)
    ranges = [how for key, how in tied if how != key]
    text = ["LINKED RECORD: a row of %s, found by the box (not by a search) because it writes "
            "codes the documents of this question write (%s). Why it belongs to this case: "
            "%s. It is a record about the same case (for example a corrective action, an "
            "open issue, a recall or a contract). Where it bears on the question, name it "
            "in the answer with its key fields as the row writes them (identifier, the "
            "%sowner, due date, status), say why it is tied to the case, and cite it; do "
            "not mix its figures with another row's."
            % (_name(path), ", ".join(_name(s) for s in sources), tie,
               "range %s, " % ", ".join(ranges) if ranges else ""),
            "File: %s" % _name(path)]
    text.extend(head)
    text.append("Row: %s" % row)
    return {"text": "\n".join(text), "display": row, "source_path": path, "title": _name(path),
            "corpus_id": chunk.get("corpus_id"), "page_number": chunk.get("page_number"),
            "chunk_id": None, "score": 1.0, "origin": record_pin.ORIGIN}


def _trim_steps(contexts, rows):
    """`contexts` with `rows` taken out of record_pin's step contexts (linked_via): the
    rows linked here with their tie, and those that write another code of the case's
    kind (another lot, another fault code: another record, which the step would say
    applies). A step left without a row goes."""
    if not rows:
        return contexts
    out = []
    for context in contexts:
        if not context.get("linked_via"):
            out.append(context)
            continue
        lines = (context.get("text") or "").split("\n")
        kept = [line for line in lines
                if not (line.startswith("Row: ") and line[len("Row: "):] in rows)]
        if len(kept) == len(lines):
            out.append(context)
            continue
        if not any(line.startswith("Row: ") for line in kept):
            continue
        shown = [line for line in (context.get("display") or "").split("\n")
                 if line not in rows and not any(line.endswith(": " + row) for row in rows)]
        out.append(dict(context, text="\n".join(kept), display="\n".join(shown)))
    return out


def link(contexts, match, max_tokens, allowed=None):
    """(contexts, info): `contexts` with the register rows their documents point to, after
    the last passage of those documents; info None when the documents write no key.
    `match(terms)` returns the visible chunks that may write one of the terms
    (/rag/match_chunks, mode any); `allowed(path)` narrows them further. The weakest
    passages of the search (no box context) give way when the budget is short."""
    contexts = list(contexts or ())
    found_keys, sources = case_keys(contexts)
    if not found_keys:
        return contexts, None
    allowed = allowed or (lambda path: True)
    candidates, seen = [], set()

    def add_rows(chunk):
        path = chunk.get("source_path") or ""
        if not is_table(chunk) or path in sources or not allowed(path):
            return
        for head, row in _rows(chunk):
            if (path, row) not in seen:
                seen.add((path, row))
                candidates.append((path, head, row, chunk))

    for context in contexts:
        if not context.get("origin"):
            add_rows(context)
    for chunk in match(found_keys) or ():
        add_rows(chunk)
    written = {}
    scored = []
    for index, (path, head, row, chunk) in enumerate(candidates):
        tied = [(key, ties(row, key)) for key in found_keys]
        tied = [(key, how) for key, how in tied if how]
        if not tied:
            continue
        against = sum(1 for key in found_keys if conflicts(row, key))
        for key, _ in tied:
            written[_fold(key)] = written.get(_fold(key), 0) + 1
        scored.append((index, tied, against))
    picked = []
    doubtful = set()
    for index, tied, against in scored:
        if (len(tied) - against >= 2
                or (not against and written[_fold(tied[0][0])] == 1)):
            picked.append((index, tied, against))
        elif against:
            doubtful.add(candidates[index][2])
    picked.sort(key=lambda item: (item[2] - len(item[1]), item[0]))
    # AL12: a row a step of record_pin put in (an identifier the documents name, "VF-300",
    # written by every row of that product) is not given yet: that step says only that
    # the row applies, not why or with which range, and carries the other records of the
    # same identifier along.
    present = "\n".join(c.get("text") or "" for c in contexts
                        if c.get("origin") and not c.get("linked_via"))
    linked = []
    for index, tied, _ in picked:
        path, head, row, chunk = candidates[index]
        if "Row: %s" % row in present:
            continue
        linked.append(_context(path, head, row, tied, sources, chunk))
        if len(linked) >= MAX_ROWS:
            break
    info = {"keys": found_keys, "sources": sources,
            "rows": [c["display"] for c in linked]}
    contexts = _trim_steps(contexts, {c["display"] for c in linked} | doubtful)
    if not linked:
        return contexts, info
    last = max(i for i, c in enumerate(contexts) if c.get("source_path") in sources)
    out = contexts[:last + 1] + linked + contexts[last + 1:]
    used = sum(record_pin.estimate_tokens(c.get("text")) for c in out)
    while used > max_tokens:
        weakest = [i for i, c in enumerate(out) if not c.get("origin")
                   and c.get("source_path") not in sources]
        if not weakest:
            break
        used -= record_pin.estimate_tokens(out[weakest[-1]].get("text"))
        del out[weakest[-1]]
    return out, info
