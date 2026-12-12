"""A compliance matrix's "no commitment" checked against the offer's own text (39/1, UC14
.56).

The analyst built UC14's matrix by joining the requirement register on the parameters
taken from the documents (document_rules): every requirement that was not one of those
figures (the languages, the data centre, the SMS, the dashboard, the training) became
"Hiány - nincs vállalás az ajánlatban", although the offer's technical description
commits to each of them (3.3, 3.5, 3.7, 3.8, 3.9). The guard checks the "met" rows; a
false "missing" passed it.

Here a matrix row whose status is the missing wording is checked against the documents'
lines: when a line names a subject word distinctive of the row's requirement (one that no
other requirement row of the matrix names: not "betegfelület" shared by KOV-04 and
KOV-08), the offer mentions the subject and the "missing" is not established. The row
gets "Not verified" with a note quoting the line, reason "overlooked"; the reviewer writes
the row again from the offer's lines (reasoning_regen.py). A line naming a requirement code
(a rule listing KOV-09..12), a line that is only a requirement's text, and a document naming
half of the matrix's codes (the register) are not the offer's. Fail-safe: a table that is
not a compliance matrix, a row with no distinctive word, or documents that name none of its
words are left as the model wrote them.

    overlooked(columns, labels, rows, fixes, texts, lang="", records=None)
        -> (fixes with the new ones, log [{"row", "code", "line", "path"}])

42/3 (UC14 .59): a word is distinctive against the requirement register among `records`
too (a list of exceptions holds a few requirements: KOV-08's "betegfelület" is KOV-04's as
well), and a line's word matches it only by its own stem ("rendelők" is no
"rendelkezésre", KOV-05 quoting "3.2. Kijelzők"). A matrix holding only the requirement's
area ("Felhasználói felület", KOV-04's and KOV-08's) is read with the register row's own
text (_register_text).

Stdlib only.
"""
import os
import re

import compliance_guard as guard

NOTE_CHARS = 80
MIN_LINE = 8
# a requirement's code in a document line (KOV-09, K-01, REQ-12): the register, a rule
_CODE = re.compile(r"\b[A-Za-z]{1,8}-\d{1,6}\b")
_WORDS = re.compile(r"[a-z0-9]+")
REGISTER_SHARE = 0.5        # a document naming this share of the matrix's codes is its register

TEXT = {
    "": "The offer names the subject (\"{said}\"); the missing commitment is to be checked",
    "hu": "Az ajánlat említi a tárgyát („{said}”); a hiány ellenőrizendő",
    "de": "Das Angebot nennt den Gegenstand („{said}“); die fehlende Zusage ist zu prüfen",
    "da": "Tilbuddet nævner emnet (»{said}«); det manglende tilsagn skal kontrolleres",
}


def _text(value):
    return "" if value is None else " ".join(str(value).split())


def _short(text):
    return text if len(text) <= NOTE_CHARS else text[:NOTE_CHARS - 1].rstrip() + "\u2026"


def _letters(text):
    return " ".join(_WORDS.findall(guard.fold(text)))


def _lines(texts, codes, asked):
    """(path, line) of the documents' lines that may be the offer's: not a line naming a
    code, not a requirement's text alone, no line of the register (a document naming at
    least half of the matrix's codes)."""
    asked = {_letters(text) for text in asked if text}
    for path, text in texts or ():
        text = str(text or "")
        if codes and len({code for code in _CODE.findall(text)
                          if code.upper() in codes}) >= max(2, REGISTER_SHARE * len(codes)):
            continue
        for line in text.splitlines():
            line = _text(line)
            if len(line) >= MIN_LINE and not _CODE.search(line) \
                    and _letters(line) not in asked:
                yield path, line


def _distinctive(asked, others):
    """The subject words of a requirement no other requirement row names."""
    return {word for word in guard._subjects(asked)
            if not any(guard._same(word, other) for words in others for other in words)}


def _alike(a, b):
    """guard._same, without a prefix shared by words of other stems: "rendelők" (the
    surgeries) is no "rendelkezésre" (availability), 42/3 UC14 .59 KOV-05."""
    if not guard._same(a, b):
        return False
    short, long_ = sorted((a, b), key=len)
    if a == b or guard._group(a) is not None or \
            (len(short) >= guard.STEM and short in long_):
        return True
    return len(os.path.commonprefix((a, b))) >= len(long_) - 2 * guard.SUFFIX


def _register_rows(records, codes, code, asked):
    """The subject words of the requirement register's other rows (a source table naming
    at least half of the matrix's codes), 42/3: a list of exceptions holds a few of the
    requirements, and "betegfelület" of KOV-08 is not its own when KOV-04 names it too."""
    out = []
    own = _letters(asked)
    for record in records or ():
        rows = record.get("rows") or []
        named = {found.upper() for row in rows for cell in row
                 for found in _CODE.findall(str(cell or "")) if found.upper() in codes}
        if not codes or len(named) < max(2, REGISTER_SHARE * len(codes)):
            continue
        for row in rows:
            text = " ".join(_text(cell) for cell in row if _text(cell))
            if (code and code.upper() in {found.upper() for found in _CODE.findall(text)}) \
                    or (own and own in _letters(text)):
                continue
            out.append(guard._subjects(text))
    return out


def _register_text(records, codes, code, asked):
    """42/3 (UC14 .59, a matrix without the requirement's text): the requirement register
    row of `code` gives its longest text when the matrix row's own "requirement" is only a
    shorter cell of it (its area, "Felhasználói felület", which KOV-04 and KOV-08 share
    and the offer's "betegfelület" line matches), else `asked`."""
    own = _letters(asked)
    if not code or not own:
        return asked
    for record in records or ():
        rows = record.get("rows") or []
        named = {found.upper() for row in rows for cell in row
                 for found in _CODE.findall(str(cell or "")) if found.upper() in codes}
        if not codes or len(named) < max(2, REGISTER_SHARE * len(codes)):
            continue
        for row in rows:
            cells = [_text(cell) for cell in row if _text(cell)]
            if code.upper() not in {found.upper() for cell in cells
                                    for found in _CODE.findall(cell)}:
                continue
            texts = [cell for cell in cells if not _CODE.fullmatch(cell)]
            longest = max(texts, key=len, default="")
            if own in {_letters(cell) for cell in texts} and len(longest) > len(asked):
                return longest
    return asked


def overlooked(columns, labels, rows, fixes, texts, lang="", records=None):
    out = list(fixes or ())
    if not texts or not rows:
        return out, []
    labels = labels or {}
    roles = guard._roles(columns, labels, rows)
    if roles is None:
        return out, []
    index = {column: i for i, column in enumerate(columns)}
    status_column = roles["status"]
    status_values = [row[index[status_column]] for row in rows]

    def joined(row, names):
        return " ".join(_text(row[index[column]]) for column in names
                        if _text(row[index[column]]))

    asked = [joined(row, roles["requirement"]) for row in rows]
    subjects = [guard._subjects(text) for text in asked]
    codes = {joined(row, roles["ids"]).upper() for row in rows} - {""}
    lines = [(path, line, guard._subjects(line)) for path, line in _lines(texts, codes, asked)]
    explain = roles["reasons"] + [column for column in roles["commitment"]
                                  if column not in roles["reasons"]
                                  and guard._has(roles["headers"][column],
                                                 guard._REASON_HEADERS)]
    taken = {fix["row"] for fix in out}
    log = []
    for number, row in enumerate(rows):
        old = row[index[status_column]]
        if number in taken or not isinstance(old, str) or not asked[number]:
            continue
        if not guard.fold(old).strip().startswith(guard._MISSING_VALUES):
            continue
        others = [words for other, words in enumerate(subjects)
                  if other != number and asked[other] != asked[number]]
        own_text = _register_text(records, codes, joined(row, roles["ids"]), asked[number])
        others += _register_rows(records, codes, joined(row, roles["ids"]), own_text)
        own = _distinctive(own_text, others)
        if not own:
            continue
        scored = [(sum(1 for word in words if any(_alike(word, mine) for mine in own)),
                   -order, path, line)
                  for order, (path, line, words) in enumerate(lines)]
        best = max(scored, default=None)
        if best is None or best[0] <= 0:
            continue
        hit = best[2:]
        code = guard._value_lang(old)
        lang_code = guard._lang(lang) if code is None else code
        new = guard._wording(status_values, guard._UNVERIFIED_VALUES,
                             guard.TEXT[lang_code]["unverified"], old == old.lower())
        said = _short(hit[1])
        cells = []
        if explain:
            cells.append({"column": explain[0], "old": row[index[explain[0]]],
                          "new": TEXT[lang_code].format(said=said)})
        code_text = joined(row, roles["ids"])
        named = " ".join(part for part in (code_text, asked[number]) if part)
        out.append({"row": number, "column": status_column, "old": old, "new": new,
                    "reason": "overlooked", "requirement": named[:120], "moved_from": None,
                    "cells": cells, "found": said})
        log.append({"row": number, "code": code_text, "line": hit[1][:200], "path": hit[0]})
    out.sort(key=lambda fix: fix["row"])
    return out, log
