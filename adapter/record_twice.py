"""One source row counted twice from two overlapping passages (41/3, AD3, UC39).

The RAG cuts a long table into passages that overlap: the last row of one passage is the
first row of the next ("2026-10-14; EF-02; … T-200; … ora: 6,5; szamlazas: nem" in [#8]
and in [#9]). The chat added it twice ("6,5 óra [#8] + 6,5 óra [#9] = 13 óra", or two
table rows citing [#8] and [#9]) and gave 393 500 Ft for 302 500 Ft. Here the box finds
the rows two passages of the same file both hold, and a value of such a row the answer
writes twice, once with each passage's citation, on one line (a sum) or in two rows of
one table: that is one row counted twice. The answer is asked again with RULE, and noted
under it when it still does. A value written once and cited with both passages
("6,5 óra [#8][#9]") is no double count. Stdlib only.
"""
import re
import unicodedata

LABEL = "(same source row counted twice: asked again)"
NOTED_LABEL = "(same source row counted twice: noted)"

_MAX = 3
# A row of a table passage: "k: v; k: v" pairs or a "|" separated line, with a figure.
_MIN_ROW = 20
_NUMBER = r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
_CITES = re.compile(r"(?:\s*\[#(\d+)\])+")
_CITE = re.compile(r"\[#(\d+)\]")
# A value of the answer and the citations right after it ("6,5 óra [#8]", "91 000 Ft [#9]").
_VALUE_CITED = re.compile(r"(?<![\w.,])(%s)(?![\d])(?:[ \u00a0\u202f]?[^\W\d_][\w/.]{0,11})?"
                          r"((?:\s*\[#\d+\])+)" % _NUMBER)
_VALUE = re.compile(r"(?<![\w.,\-/:])(%s)(?![\d\-/:])" % _NUMBER)
_MARK = re.compile(r"\d{4}-\d{2}-\d{2}|\b[A-Z]{1,5}-\d{2,}(?:-\d+)*\b")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

RULE = ("SAME ROW TWICE: passages %s are overlapping parts of the same file, and both hold "
        "the same row (%s). Your previous answer counted it once for each passage. Write "
        "the answer again from the start and count every row of a file once, however many "
        "passages show it; redo every sum and total that used it twice.")

_NOTES = {
    "Hungarian": "A(z) %s részlet ugyanannak a fájlnak egymást átfedő része, és ugyanazt a "
                 "sort tartalmazza (%s); a válasz ezt a sort kétszer számolja. Ellenőrizze az "
                 "összeget a forrásban.",
    "German": "Die Textstellen %s sind überlappende Teile derselben Datei und enthalten "
              "dieselbe Zeile (%s); die Antwort zählt diese Zeile doppelt. Bitte prüfen Sie "
              "die Summe in der Quelle.",
    "Danish": "Uddragene %s er overlappende dele af den samme fil og indeholder den samme "
              "række (%s); svaret tæller denne række to gange. Kontrollér summen i kilden.",
    "English": "Passages %s are overlapping parts of the same file and hold the same row "
               "(%s); the answer counts this row twice. Please check the total in the source.",
}


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


def _norm_value(text):
    return re.sub(r"[ \u00a0\u202f]", "", text).replace(".", ",")


def _is_row(line):
    line = line.strip()
    if len(line) < _MIN_ROW or not re.search(r"\d", line):
        return False
    return line.count(";") >= 2 and line.count(":") >= 2 or line.count("|") >= 3


def shared_rows(contexts):
    """{row text: sorted passage numbers} of the rows two or more passages of one file
    hold (passage n is contexts[n - 1], as the prompt numbers them)."""
    seen = {}
    for n, context in enumerate(contexts or (), 1):
        path = context.get("source_path") or context.get("title") or ""
        for line in _nfc(context.get("text")).split("\n"):
            line = " ".join(line.split())
            if _is_row(line):
                seen.setdefault((path, line), set()).add(n)
    return {line: sorted(ns) for (_, line), ns in seen.items() if len(ns) >= 2}


def _row_values(row):
    """The values of a source row, normalised ("6,5", "91000"); the dates and the
    identifiers are left out."""
    out = set()
    for match in _VALUE.finditer(row):
        out.add(_norm_value(match.group(1)))
    return out


def _cited_values(line):
    """[(normalised value, {passage numbers})] of the values with a citation after them."""
    out = []
    for match in _VALUE_CITED.finditer(line):
        refs = {int(n) for n in _CITE.findall(match.group(2))}
        out.append((_norm_value(match.group(1)), refs))
    return out


def _row_pairs(line):
    """[(normalised value, {passage numbers})] of a table row: each of its values with
    the citations of the whole row."""
    refs = {int(n) for n in _CITE.findall(line)}
    if not refs:
        return []
    return [(_norm_value(m.group(1)), refs) for m in _VALUE.finditer(_CITE.sub(" ", line))]


def _tables(lines):
    """[[line index]] of the body rows of each markdown table of the answer."""
    out, rows = [], []
    for i, line in enumerate(lines + [""]):
        if line.lstrip().startswith("|"):
            if not re.fullmatch(r"[\s|:\-]+", line):
                rows.append(i)
        elif rows:
            out.append(rows[1:])
            rows = []
    return out


def _twice(pairs, value, passages):
    """True when `value` is written with one of `passages` alone and again with another."""
    singles = {next(iter(refs & passages)) for v, refs in pairs
               if v == value and len(refs & passages) == 1}
    return len(singles) >= 2


def found(answer, contexts):
    """[(passage numbers, row)] of the rows the answer counts once for each of two
    passages that both hold it."""
    shared = shared_rows(contexts)
    if not shared or not answer:
        return []
    lines = _nfc(answer).split("\n")
    sums = [_cited_values(line) for line in lines if not line.lstrip().startswith("|")]
    tables = [[lines[i] for i in table] for table in _tables(lines)]
    out = []
    for row, passages in shared.items():
        values, ids = _row_values(row), set(passages)
        # two table rows are the same record when both write its date (else a code of it)
        marks = set(_DATE.findall(row)) or set(_MARK.findall(row))
        groups = sums + [[pair for line in table if not marks or any(m in line for m in marks)
                          for pair in _row_pairs(line)] for table in tables]
        if any(_twice(pairs, value, ids) for pairs in groups for value in values):
            item = (tuple(passages), row)
            if item not in out:
                out.append(item)
    return out[:_MAX]


def _short(row, limit=110):
    return row if len(row) <= limit else row[:limit - 1].rstrip() + "…"


def _refs(passages):
    return ", ".join("[#%d]" % n for n in passages)


def rule(items):
    return RULE % ("; ".join(_refs(p) for p, _ in items),
                   "; ".join("'%s'" % _short(row) for _, row in items))


def note(items, lang):
    template = _NOTES.get(lang) or _NOTES["English"]
    return template % ("; ".join(_refs(p) for p, _ in items),
                       "; ".join("„%s”" % _short(row) if lang == "Hungarian"
                                 else "'%s'" % _short(row) for _, row in items))
