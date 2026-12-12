"""The findings a letter of the task mode must state, and the control that it states them
(36/3, .53 CP-5, Z4).

A letter (prose_task.letter) is written from the sources and the tables the steps computed
(task_report.describe_prose). The .53 CP-5 cover letter said the CAPA states and the
overdue deadline, but left out a complaint's wrong serial number and a CAPA whose scope
does not cover a product's complaints. Here the letter's material is a list of findings,
and the written letter is checked against it:

    mode()                       ADAPTER_LETTER_FINDINGS: "on" (default): a finding the
                                 letter leaves out is asked for once more, then added by
                                 the code from the list; "mark": asked once more, then the
                                 result is partial with a failed control; "off": no list,
                                 no check. An unknown value is "mark".
    table_findings(result)       the problem rows of the computed tables (a cell says
                                 missing, wrong, invalid, not covered, overdue, mismatch,
                                 duplicate), each keyed by the row's identifiers
    extract(result, texts, model, lang)
                                 the problems one model call lists from the request, the
                                 tables and the sources; each identifier it gives must be
                                 written by the sources, the tables or the request
    collect(result, texts, model, lang, prompt, store, code)
                                 the model's, then the tables', then (39/4, .56 CP-5) the
                                 problems the code finds in the sources' own tables
                                 (source_findings: a serial number not in the batch list, a
                                 CAPA scope not covering a product) that no finding already
                                 holds; (findings, error)
    prompt_block(findings)       the FINDINGS block of the writer's prompt
    missing(findings, sections)  the findings whose identifiers the letter does not all
                                 write in one sentence or two following ones (39/4: a
                                 "CAPA-2026-007" in one paragraph and a "HV-IP300" in
                                 another state no scope gap); a "PN-2026-0404" may be
                                 written "PN-0404"; in a list after its prefix,
                                 "PN-2026-0404, 0407": by its number
    ask_again(findings)          the writer's correction request for them
    paragraph(statements, lang)  the paragraph the code adds to the letter

A finding: {"kind", "statement", "keys", "origin": "model" | "table" | "source"}; only the
model's are ever added to a letter by the code (a code-worded source finding is asked for,
then flagged). Pure stdlib.
"""
import json
import os
import re
import unicodedata

import source_findings

KINDS = ("missing", "wrong", "not_covered", "overdue", "duplicate", "mismatch")
MAX_FINDINGS = 12
MAX_TOTAL = MAX_FINDINGS + source_findings.MAX_FINDINGS
MAX_KEYS = 6
MAX_STATEMENT = 400
TABLE_ROWS = 40             # the rows of a table the writer sees (task_report.PROSE_TABLE_ROWS)
NUM_PREDICT = 1500
TIMEOUT = 300.0
SAMPLING = {"temperature": 0}

FINDINGS_SYSTEM = """You read the SOURCES (the documents the user selected) and the TABLES \
computed from them for the REQUEST, which asks for a letter. List the problems the letter \
must state: what is missing, wrong or invalid (an identifier or a serial number not found \
where it should be), not covered (outside a scope, a list or a rule that should cover it), \
overdue, duplicated, or contradicting another source.

Rules:
- Only problems about what the REQUEST is about; leave out documents on another subject.
- Only problems the SOURCES or the TABLES show. Never one of your own, never a fact that is \
in order, never advice.
- "kind": one of missing, wrong, not_covered, overdue, duplicate, mismatch.
- "statement": one sentence in LANGUAGE stating the problem with its identifiers and \
figures written as in the sources.
- "ids": the identifiers a reader needs to recognise the problem (codes, document, \
complaint or serial numbers, product or batch ids), written exactly as the sources write \
them, the main one first, at most 6.
- Check every identifier against the list or register it belongs to (a serial number \
against the serial or batch list, a reference against the records it names), and every \
scope (of a corrective action, a contract, a rule) against the records of the same code.
- At most 12 findings, the most important first; an empty list when there is none.
Reply with one JSON object only:
{"findings": [{"kind": "...", "statement": "...", "ids": ["..."]}]}"""

# A cell of a computed table that says a row is a problem (folded: no accents, lower case).
_PROBLEM = re.compile(
    r"\b(?:hiany\w*|hianyz\w*|hibas\w*|ervenytelen\w*|nem szerepel\w*|nem talalhato\w*|"
    r"nem fed\w*|nem lefed\w*|lefedetlen\w*|lejart\w*|kesesben|eltere\w*|ellentmond\w*|"
    r"duplikal\w*|ismetlod\w* bejelentes\w*|"
    r"missing|invalid|wrong|not found|not covered|uncovered|overdue|mismatch\w*|"
    r"duplicate\w*|contradict\w*|"
    r"fehl\w*|ungultig\w*|nicht gefunden|nicht abgedeckt|uberfallig\w*|abweich\w*|"
    r"doppel\w*|mangl\w*|ugyldig\w*|ikke fundet|ikke daekket|forfald\w*|afvig\w*|dublet\w*)")
_NEGATED = re.compile(r"^\s*(?:nincs|nem volt|no|none|not|kein\w*|ingen|0)\b")
# An identifier in a cell: letters and digits joined by "-" or "/" with a digit in it
# ("PN-2026-0418", "HV24-35847", "HV-IP200"), or a short code with digits ("L2405").
_ID = re.compile(r"(?<![\w-])(?:[A-Za-z][A-Za-z0-9]*(?:[-/][A-Za-z0-9]+)+|[A-Z]{1,5}\d{3,})"
                 r"(?![\w-])")
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-")

PARAGRAPH_INTRO = {
    "en": "We also draw your attention to the following:",
    "hu": "Felhívjuk a figyelmét a következőkre is:",
    "da": "Vi gør desuden opmærksom på følgende:",
    "de": "Außerdem weisen wir auf Folgendes hin:",
}


def mode():
    """ADAPTER_LETTER_FINDINGS: on (unset), mark or off; an unknown value is mark (the
    letter is checked and flagged, never completed by the code)."""
    value = (os.environ.get("ADAPTER_LETTER_FINDINGS") or "on").strip().lower()
    return value if value in ("on", "mark", "off") else "mark"


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or "").translate(_DASHES))
    flat = "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()
    return " ".join(flat.split())


def _key_pattern(key):
    tail = r"(?!\d)" if key[-1:].isdigit() else ""
    return re.compile(r"(?<![\w])" + re.escape(key) + tail)


def _written(key, text):
    """Whether the folded `text` writes the folded `key`: as it is, shortened to its first
    and last part ("pn-2026-0404" as "pn-0404"), or by its last number in a list after its
    prefix ("pn-2026-0404, 0407 es 0412")."""
    if _key_pattern(key).search(text):
        return True
    parts = key.split("-")
    if len(parts) >= 3 and all(part.isdigit() for part in parts[1:]):
        if _key_pattern(parts[0] + "-" + parts[-1]).search(text):
            return True
    if len(parts) >= 2 and parts[-1].isdigit() and len(parts[-1]) >= 3 and \
            re.search(r"(?<![\w])" + re.escape(parts[0]) + "-", text):
        return bool(re.search(r"(?<![\w-])" + re.escape(parts[-1]) + r"(?![\w-])", text))
    return False


def _cell(value):
    text = "" if value is None else str(value)
    return "" if text.strip().casefold() in ("null", "none", "nan") else " ".join(text.split())


def _row_keys(row):
    keys = []
    for value in row:
        for match in _ID.finditer(_cell(value)):
            key = match.group(0)
            if any(ch.isdigit() for ch in key) and key not in keys:
                keys.append(key)
    return keys[:MAX_KEYS]


def table_findings(result):
    """The rows of the computed tables a cell of which says the row is a problem, each
    with the row's identifiers as its keys (a row without one cannot be checked and is
    left to the writer)."""
    found = []
    for table in result.get("tables") or []:
        columns = [str(column) for column in table.get("columns") or []]
        for row in (table.get("rows") or [])[:TABLE_ROWS]:
            if not isinstance(row, (list, tuple)):
                continue
            cells = [_cell(value) for value in row]
            if not any(_PROBLEM.search(fold(cell)) and not _NEGATED.match(fold(cell))
                       for cell in cells if cell):
                continue
            keys = _row_keys(row)
            if not keys:
                continue
            shown = ["%s: %s" % (columns[index], cell) if index < len(columns) and columns[index]
                     else cell for index, cell in enumerate(cells) if cell]
            found.append({"kind": "table", "origin": "table", "keys": keys,
                          "statement": ("%s: %s" % (table.get("name") or "",
                                                    "; ".join(shown)))[:MAX_STATEMENT]})
    return found


def _corpus(result, texts):
    parts = [str(result.get("request") or "")]
    parts += [str(text or "") for _, text in texts or ()]
    for table in result.get("tables") or []:
        parts += [" ".join(_cell(value) for value in row)
                  for row in table.get("rows") or [] if isinstance(row, (list, tuple))]
    return fold("\n".join(parts))


def parse(reply, corpus):
    """The model's findings, checked: a known kind, a statement, and the identifiers the
    corpus (folded) writes; a finding left without one is dropped."""
    if isinstance(reply, dict):
        reply = reply.get("content")
    text = str(reply or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("the reply is not a JSON object")
    data = json.loads(text[start:end + 1])
    items = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("the reply has no findings list")
    found = []
    for item in items:
        if not isinstance(item, dict) or len(found) >= MAX_FINDINGS:
            continue
        kind = str(item.get("kind") or "").strip().lower().replace(" ", "_")
        statement = " ".join(str(item.get("statement") or "").split())[:MAX_STATEMENT]
        if kind not in KINDS or not statement:
            continue
        keys = []
        for key in item.get("ids") if isinstance(item.get("ids"), list) else []:
            key = " ".join(str(key or "").split()).translate(_DASHES)
            if len(key) >= 3 and key not in keys and _key_pattern(fold(key)).search(corpus):
                keys.append(key)
        if keys:
            found.append({"kind": kind, "origin": "model", "statement": statement,
                          "keys": keys[:MAX_KEYS]})
    return found


def extract(result, texts, model, lang_name, prompt):
    """The problems the model lists for the letter (one call, temperature 0); `prompt` is
    the writer's own user prompt (request, tables, sources)."""
    reply = model(FINDINGS_SYSTEM.replace("LANGUAGE", lang_name), prompt,
                  num_predict=NUM_PREDICT, timeout=TIMEOUT, sampling=dict(SAMPLING))
    return parse(reply, _corpus(result, texts))


def collect(result, texts, model, lang_name, prompt, store=None, code="en"):
    """(findings, error): the model's findings, then the tables' problem rows whose first
    identifier no finding of the model's has, then the sources' problems the code finds
    (source_findings, worded in the language `code`) whose identifiers no finding holds
    all. A failed call leaves the others and its error; a cancel is raised."""
    error, found = None, []
    if model is not None and texts:
        try:
            found = extract(result, texts, model, lang_name, prompt)
        except Exception as e:  # noqa: BLE001 -- the letter is written without the list
            if getattr(e, "code", None) == "cancelled":
                raise
            error = str(e)[:300]
    named = {fold(key) for finding in found for key in finding["keys"]}
    for finding in table_findings(result):
        if fold(finding["keys"][0]) not in named and len(found) < MAX_FINDINGS:
            found.append(finding)
            named.update(fold(key) for key in finding["keys"])
    try:
        checked = source_findings.collect(store, texts, code)
    except Exception as e:  # noqa: BLE001 -- the letter is checked without them
        checked = []
        error = error or "source check: %s" % str(e)[:200]
    for finding in checked:
        keys = {fold(key) for key in finding["keys"]}
        if len(found) < MAX_TOTAL and not any(
                keys <= {fold(key) for key in other["keys"]} for other in found):
            found.append(finding)
    return found, error


def prompt_block(findings):
    if not findings:
        return ""
    lines = ["FINDINGS (the problems the letter must state, each with its identifiers):"]
    lines += ["- %s (%s)" % (finding["statement"], ", ".join(finding["keys"]))
              for finding in findings]
    return "\n".join(lines)


def covered(finding, text):
    """Whether a text (any, folded here) writes every identifier of the finding."""
    folded = fold(text)
    return all(_written(fold(key), folded) for key in finding["keys"])


# A sentence ends at ".", "!" or "?" before an upper-case letter (after a quote or a
# bracket too), or at a line break; "2026. 11. 11." and "0409/0415, és" do not end it.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'\u201e\u201c\u00bb(]?[^\W\d_])|\s*\n+\s*")


def _sentences(text):
    out, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        following = text[match.end():match.end() + 2].lstrip("\"'\u201e\u201c\u00bb(")
        if "\n" not in match.group(0) and not following[:1].isupper():
            continue
        out.append(text[start:match.start()])
        start = match.end()
    out.append(text[start:])
    return [part for part in out if part.strip()]


def _windows(text):
    """The letter's sentences, each with the next one: the stretches a finding's
    identifiers must all be written in."""
    sentences = _sentences(text)
    if len(sentences) <= 1:
        return [text]
    return [" ".join(sentences[i:i + 2]) for i in range(len(sentences) - 1)]


MIN_SUBJECT_FINDINGS = 3


def subject_keys(findings):
    """48/7 (AH5): the identifiers the findings share (folded): one the model gave to most
    of them, e.g. the number of the contract all the findings are about, names the subject
    of the letter, not where a finding is stated. A key is shared when at least 3
    findings, and more than half of them, hold it."""
    counts = {}
    for finding in findings:
        for key in {fold(key) for key in finding["keys"]}:
            counts[key] = counts.get(key, 0) + 1
    return {key for key, count in counts.items()
            if count >= MIN_SUBJECT_FINDINGS and count * 2 > len(findings)}


def missing(findings, sections):
    """The findings the letter's sections ({"text"}) do not state: one whose identifiers
    no sentence of the letter, with the one after it, writes all. The identifiers the
    findings share (subject_keys) need only be written somewhere in the letter, and a
    finding is never held to them alone."""
    text = "\n".join(str(section.get("text") or "") for section in sections or ())
    windows = _windows(text)
    subject = subject_keys(findings)
    folded = fold(text)
    subject = {key for key in subject if _written(key, folded)}
    out = []
    for finding in findings:
        if not finding["keys"]:
            continue
        own = [key for key in finding["keys"] if fold(key) not in subject]
        probe = dict(finding, keys=own) if own else finding
        if not any(covered(probe, window) for window in windows):
            out.append(finding)
    return out


def ask_again(findings):
    return ("Your letter leaves out these findings: %s. State each of them in the letter's "
            "paragraphs, with its identifiers; keep the rest of the letter." % "; ".join(
                "%s (%s)" % (finding["statement"], ", ".join(finding["keys"]))
                for finding in findings))


def paragraph(statements, lang):
    """The paragraph the code adds to a letter from the findings it left out."""
    sentences = [text if text.rstrip()[-1:] in ".!?" else text.rstrip() + "."
                 for text in (str(statement).strip() for statement in statements) if text]
    return " ".join([PARAGRAPH_INTRO.get(lang, PARAGRAPH_INTRO["en"])] + sentences) \
        if sentences else ""
