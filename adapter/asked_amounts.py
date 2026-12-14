"""A net or gross amount the task's request names and its result does not give (AG1).

Test 17, the 292-PDF task: the gross total was missing from every run, and the request
that asked for the gross only still ended "done". The engine's check here: when the
request names a net or gross amount, a result table gives it (a numeric column labelled
so, with a value), and the code's amount tables (doc_amounts) give it for every document
that has an amount. Otherwise the result is not done: it is partial (incomplete), and a
failed control of the engine says which figure is missing. The request's words are
matched folded (EN, HU, DA, DE; "brutó", "netó" with one letter of the doubled one).
AI1 (the real 292 PDFs): the code's amounts contradicting themselves (a document whose
net + VAT is not its gross) do not make a done result either; the amounts added at
their minimum ("-tól", "from") are said. A document whose VAT rate the administrator's
table (vat.py) does not list is said by a failed control that leaves the status as it is.
The chat's own check of asked figures is asked_figures.py.

Stdlib only.
"""
import re
import unicodedata

import doc_amounts
import vat as vat_table

GROSS, NET = "gross", "net"
AGREE = "agree"
_ASKED = {
    GROSS: re.compile(r"\bbrut+o\w*|\bgross\b|\binkl\w*\.?\s*(?:mwst|moms|ust)\b"
                      r"|\bincl\w*\.?\s+vat\b|\bafa-?val\s+egyutt|\bafas\b|\bfizetend\w*"
                      r"|\bendbetrag\b|\bgesamtbetrag\b"),
    NET: re.compile(r"\bnet+o\w*|\bnet\b|\bexcl\w*\.?\s+vat\b|\bafa\s+nelkul\w*"
                    r"|\bohne\s+(?:mwst|ust)\b|\buden\s+moms\b"),
}
# the column of a table that gives the figure; not a count, a source or a check of it
_GIVES = {
    GROSS: re.compile(r"brut+o|gross|fizetend|vegosszeg|incl\w*\.?\s*vat|inkl|endbetrag"
                      r"|gesamtbetrag"),
    NET: re.compile(r"net+o|\bnet\b|ex\w*\.?\s*vat|afa\s+nelkul|ohne\s+mwst|uden\s+moms"),
}
_NOT_THE_FIGURE = re.compile(r"[=\u2260%]|szamolt|computed|beregnet|berechnet|forras"
                             r"|\bfrom\b|\baus\b|\bfra\b|\bdb\b|darab|count|antal|anzahl"
                             r"|arany|ratio|share|check|ellenor|kontrol|prufung")


def _fold(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def asked(request):
    """The amounts the request names, in order: [GROSS, NET]."""
    words = _fold(request)
    return [kind for kind in (GROSS, NET) if _ASKED[kind].search(words)]


def _number(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == value
    return bool(re.fullmatch(r"\s*[-\u2212]?\d[\d\s\u00a0.,]*\s*", str(value or "")))


def _labels(table):
    keys = table.get("keys") or []
    out = []
    for index, column in enumerate(table.get("columns") or []):
        name = column if isinstance(column, str) else \
            (column or {}).get("label") or (column or {}).get("name")
        key = keys[index] if index < len(keys) else ""
        out.append(_fold("%s %s" % (name or "", key or "")).replace("_", " "))
    return out


def _gives(kind, table):
    for index, words in enumerate(_labels(table)):
        if not _GIVES[kind].search(words) or _NOT_THE_FIGURE.search(words):
            continue
        if any(index < len(row) and row[index] is not None and _number(row[index])
               for row in table.get("rows") or []):
            return True
    return False


def _code_table(tables, step):
    return next((table for table in tables if table.get("merged") == "code" and
                 table.get("step") == step), None)


def _agreement(result):
    """AI1: (documents whose amounts do not agree, documents with an amount, documents
    with a minimum amount) of the code's amount table, else None."""
    code = _code_table(result.get("tables") or [], doc_amounts.TABLE)
    if code is None:
        return None
    keys = code.get("keys") or []
    if not all(key in keys for key in ("check", "status", "minimum")):
        return None
    lang = result.get("lang")
    check, status, minimum = keys.index("check"), keys.index("status"), keys.index("minimum")
    read = doc_amounts.label(doc_amounts.READ, lang)
    off = doc_amounts.label(doc_amounts.CHECK_OFF, lang)
    rows = [row for row in code.get("rows") or [] if row[status] == read]
    return (sum(1 for row in rows if row[check] == off), len(rows),
            sum(1 for row in rows if row[minimum] is not None))


def _rate_checks(result):
    """(documents whose VAT rate the administrator's table does not list, documents whose
    rate was checked) of the code's amount table, else None (no table of rates)."""
    code = _code_table(result.get("tables") or [], doc_amounts.TABLE)
    keys = (code or {}).get("keys") or []
    if "rate_check" not in keys:
        return None
    lang = result.get("lang")
    column = keys.index("rate_check")
    ok = doc_amounts.label("rate_" + vat_table.RATE_OK, lang)
    off = doc_amounts.label("rate_" + vat_table.RATE_OFF, lang)
    values = [row[column] for row in code.get("rows") or [] if column < len(row)]
    return sum(1 for value in values if value == off), \
        sum(1 for value in values if value in (ok, off))


def missing(result):
    """[(amount, documents without it, documents with an amount)] the request names and
    the result does not give; (amount, None, None) when no table gives it at all."""
    tables = result.get("tables") or []
    code = _code_table(tables, doc_amounts.TABLE)
    out = []
    for kind in asked(result.get("request")):
        if code is not None:
            keys = code.get("keys") or []
            column, status = keys.index(kind), keys.index("status")
            read = doc_amounts.label(doc_amounts.READ, result.get("lang"))
            rows = [row for row in code.get("rows") or [] if row[status] == read]
            lacking = sum(1 for row in rows if row[column] is None)
            if lacking:
                out.append((kind, lacking, len(rows)))
            continue
        if not any(_gives(kind, table) for table in tables):
            out.append((kind, None, None))
    return out


def _control(result, name, rule, wording, rows, status):
    result.setdefault("controls", []).append({
        "name": name, "rule": rule, "uses": [], "engine": True, "wording": wording,
        "sql": None, "table": None, "rows": rows, "sample": None, "status": status,
        "error": None, "unchecked": None})


def settle(result):
    """The engine's check on a finished result with tables: an amount the request names
    and the result does not give is a failed control, and a done result becomes partial
    (incomplete). AI1: so is a document of the code's amount table whose net + VAT is
    not its gross (the totals would contradict themselves); every document agreeing is
    a passed control, and the documents whose amounts are added at their minimum
    ("-tól", "from") are said by a passed one. Returns what is missing (missing()), and
    (AGREE, documents that do not agree, documents with an amount) when some do not."""
    if not isinstance(result, dict) or result.get("status") not in ("done", "partial") or \
            not result.get("tables") or result.get("text_only"):
        return []
    gaps = missing(result)
    rules = []
    for kind, lacking, of in gaps:
        if lacking is None:
            wording = {"key": "control_asked_" + kind}
            rule = "the result gives the %s amount the request asks for" % kind
        else:
            wording = {"key": "control_asked_%s_part" % kind, "n": lacking, "of": of}
            rule = "the result gives the %s amount the request asks for of every document " \
                   "(%d of %d without it)" % (kind, lacking, of)
        rules.append(rule)
        _control(result, "asked_" + kind, rule, wording, lacking, "failed")
    agreement = _agreement(result)
    if agreement is not None and agreement[1]:
        off, of, at_least = agreement
        rule = "every document's net + VAT = gross (%d of %d differ)" % (off, of)
        _control(result, "amounts_agree", rule,
                 {"key": "control_amounts_agree", "n": off, "of": of}, off,
                 "failed" if off else "passed")
        if off:
            rules.append(rule)
            gaps.append((AGREE, off, of))
        if at_least:
            _control(result, "amounts_minimum",
                     "%d documents write an amount as a minimum; it is added at its minimum"
                     % at_least, {"key": "control_amounts_minimum", "n": at_least},
                     at_least, "passed")
    checked = _rate_checks(result)
    if checked is not None and checked[1]:
        # a rate the table does not list is said, never a reason for partial: the
        # document's own figures stand (vat.py)
        off, of = checked
        _control(result, "vat_rates_listed",
                 "every document's VAT rate is in the administrator's table "
                 "(%d of %d not)" % (off, of),
                 {"key": "control_vat_rates_listed", "n": off, "of": of}, off,
                 "failed" if off else "passed")
    if rules and result["status"] == "done":
        result["status"] = "partial"
        result["error"] = {"code": "incomplete", "message": "the result does not hold what the "
                           "request asks for: %s" % "; ".join(rules)}
    return gaps
