"""A net or gross amount the task's request names and its result does not give (AG1).

Test 17, the 292-PDF task: the gross total was missing from every run, and the request
that asked for the gross only still ended "done". The engine's check here: when the
request names a net or gross amount, a result table gives it (a numeric column labelled
so, with a value), and the code's amount tables (doc_amounts) give it for every document
that has an amount. Otherwise the result is not done: it is partial (incomplete), and a
failed control of the engine says which figure is missing. The request's words are
matched folded (EN, HU, DA, DE; "brutó", "netó" with one letter of the doubled one).
The chat's own check of asked figures is asked_figures.py.

Stdlib only.
"""
import re
import unicodedata

import doc_amounts

GROSS, NET = "gross", "net"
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


def missing(result):
    """[(amount, documents without it, documents with an amount)] the request names and
    the result does not give; (amount, None, None) when no table gives it at all."""
    tables = result.get("tables") or []
    code = next((table for table in tables if table.get("merged") == "code" and
                 table.get("step") == doc_amounts.TABLE), None)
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


def settle(result):
    """The engine's check on a finished result with tables: an amount the request names
    and the result does not give is a failed control, and a done result becomes partial
    (incomplete). Returns what is missing (missing())."""
    if not isinstance(result, dict) or result.get("status") not in ("done", "partial") or \
            not result.get("tables") or result.get("text_only"):
        return []
    gaps = missing(result)
    if not gaps:
        return gaps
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
        result.setdefault("controls", []).append({
            "name": "asked_" + kind, "rule": rule, "uses": [], "engine": True,
            "wording": wording, "sql": None, "table": None, "rows": lacking, "sample": None,
            "status": "failed", "error": None, "unchecked": None})
    if result["status"] == "done":
        result["status"] = "partial"
        result["error"] = {"code": "incomplete", "message": "the result does not hold what the "
                           "request asks for: %s" % "; ".join(rules)}
    return gaps
