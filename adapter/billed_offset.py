"""An amount already billed subtracted from the unbilled one (41/3, AD3, UC39).

Asked for the unbilled surplus of a client and the margin on it, the chat summed the
unbilled fee items (302 500 Ft) and then took the flat fee already invoiced (140 000 Ft)
off it, giving 162 500 Ft as the "unbilled surplus". What was billed belongs to the
margin (billed − cost), not to the unbilled amount. Here the box looks for three figures
of the answer, A − B = C, where C is written as unbilled or surplus, A stands with an
unbilled or surplus word too, and B is written as billed, invoiced or flat fee in the
answer, or stands in an invoice row of the sources. The answer is asked again with
RULE, and noted under it when it still does. 42/2 (AE2): still so after the second call,
the box writes A for C itself (`repair`). Stdlib only.
"""
import re
import unicodedata

LABEL = "(billed amount taken off the unbilled one: asked again)"
NOTED_LABEL = "(billed amount taken off the unbilled one: noted)"

_MAX = 2
_MIN_VALUE = 1000
_NUMBER = re.compile(r"(?<![\w.,\-/:])([\u2212\-]?\d{1,3}(?:(?:[ \u00a0\u202f]|\.(?=\d{3}\b))\d{3})+"
                     r"|[\u2212\-]?\d{4,})(?:,\d+)?(?![\d\-/:])")
_UNBILLED = re.compile(
    r"nem\s+(?:ki)?sz[aá]ml[aá]z|sz[aá]ml[aá]zatlan|nem\s+sz[aá]ml[aá]n|t[oö]bblet"
    r"|unbilled|not\s+(?:yet\s+)?(?:invoiced|billed)|uninvoiced|surplus|excess"
    r"|nicht\s+(?:abgerechnet|berechnet|fakturiert|in\s+rechnung)|mehrleistung|mehrbetrag"
    r"|ikke\s+(?:faktureret|fakturerede)|merarbejde|overskydende", re.IGNORECASE)
_BILLED = re.compile(
    r"(?:ki)?sz[aá]ml[aá]zott|sz[aá]ml[aá]n|sz[aá]mla(?!z)|[aá]tal[aá]ny|invoiced|billed|invoice"
    r"|paid|flat[\s-]fee|fixed\s+fee|retainer|abgerechnet|rechnung|pauschal|fakturer|faktura"
    r"|fast\s+honorar", re.IGNORECASE)
_TOTAL = re.compile(r"[oö]sszes|[oö]sszeg|total|summe|gesamt|i\s+alt|\bsum\b", re.IGNORECASE)
_NEGATED = re.compile(r"(?:nem|not|nicht|ikke|un)[\s-]*$", re.IGNORECASE)
_SOURCE_BILLED = re.compile(r"szamla|sz[aá]mla|invoice|faktura|rechnung|atalany|[aá]tal[aá]ny"
                            r"|flat|pauschal", re.IGNORECASE)

RULE = ("BILLED AMOUNT SUBTRACTED: your previous answer gives %s as the unbilled (surplus) "
        "amount, %s, but %s is an amount already billed (invoiced or flat fee). The "
        "unbilled amount is the sum of the unbilled items themselves; do not take what was "
        "already billed off it. Use the billed amount where the question asks for the "
        "margin or the profit (billed revenue minus the cost). Write the answer again from "
        "the start and give every figure the question asks for, each with its calculation.")

_NOTES = {
    "Hungarian": "A válasz a(z) %s összeget adja nem számlázott összegként (%s), de a(z) %s "
                 "már kiszámlázott összeg. A nem számlázott összeg a nem számlázott tételek "
                 "összege; a kiszámlázott összeg a fedezet számításába tartozik. Ellenőrizze "
                 "a forrásban.",
    "German": "Die Antwort nennt %s als nicht abgerechneten Betrag (%s), aber %s ist bereits "
              "abgerechnet. Der nicht abgerechnete Betrag ist die Summe der nicht "
              "abgerechneten Posten; der abgerechnete Betrag gehört in die Deckungsrechnung. "
              "Bitte prüfen Sie dies in der Quelle.",
    "Danish": "Svaret angiver %s som ikke faktureret beløb (%s), men %s er allerede "
              "faktureret. Det ikke fakturerede beløb er summen af de ikke fakturerede "
              "poster; det fakturerede beløb hører til dækningsbidraget. Kontrollér det i "
              "kilden.",
    "English": "The answer gives %s as the unbilled amount (%s), but %s was already billed. "
               "The unbilled amount is the sum of the unbilled items; the billed amount "
               "belongs to the margin. Please check it in the source.",
}


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


def _value(text):
    text = text.replace("\u2212", "-")
    return int(re.sub(r"[ \u00a0\u202f.]", "", text))


def _figures(line):
    out = []
    for match in _NUMBER.finditer(line):
        value = abs(_value(match.group(1)))
        if value >= _MIN_VALUE and not 1900 <= value <= 2100:
            out.append((value, match.start()))
    return out


def _labelled(pattern, text):
    for match in pattern.finditer(text):
        if pattern is _BILLED and _NEGATED.search(text[max(0, match.start() - 6):match.start()]):
            continue
        return True
    return False


def _heading(lines, i):
    """The nearest heading above line i ("## …", "**…**", "…:"), or ""."""
    for j in range(i - 1, max(-1, i - 15), -1):
        line = lines[j].strip()
        if line.startswith("#") or re.fullmatch(r"\*\*[^*]+\*\*:?", line) \
                or (line.endswith(":") and len(line) < 80):
            return line
    return ""


def _table_label(lines, i):
    """The header row of the table line i is in, or ""."""
    if not lines[i].lstrip().startswith("|"):
        return ""
    j = i
    while j > 0 and lines[j - 1].lstrip().startswith("|"):
        j -= 1
    return lines[j]


def _source_billed(value, contexts):
    """True when a source row holding `value` is an invoice or flat fee row."""
    for context in contexts or ():
        for row in _nfc(context.get("text")).split("\n"):
            if not _SOURCE_BILLED.search(row) or _UNBILLED.search(row):
                continue
            if value in {abs(_value(m.group(1))) for m in _NUMBER.finditer(row)}:
                return True
    return False


def _clause_at(line, start):
    """(offset, text) of the sentence, clause or table cell the figure at `start` stands in."""
    head = line[:start]
    cut = max([m.end() for m in re.finditer(r"[.;!?](?=[\s*])|\|", head)] or [0])
    tail = re.search(r"[.;!?](?=\s|\*|$)|\|", line[start:])
    return cut, line[cut:start + (tail.start() if tail else len(line) - start)]


def _clause(line, start):
    return _clause_at(line, start)[1]


def _part(line, start):
    """The part of the clause at `start` between commas (or the whole clause)."""
    cut, own = _clause_at(line, start)
    at, offset = start - cut, 0
    for piece in re.split(r",\s", own):
        if offset <= at <= offset + len(piece):
            return piece
        offset += len(piece) + 2
    return own


def found(answer, contexts=()):
    """[(C, A, B)]: the answer's unbilled figure C written as A − B, B already billed."""
    lines = _nfc(answer).split("\n")
    unbilled, figures, billed = [], [], set()
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        around = " ".join((_heading(lines, i), _table_label(lines, i)))
        for value, start in _figures(line):
            figures.append(value)
            own = _clause(line, start)
            # "302 500 Ft, ebből levonva a már kiszámlázott 140 000 Ft átalánydíjat": the
            # billed word marks the part between the commas only
            part = _part(line, start)
            if line.lstrip().startswith("|") and line.count("|") > 2:
                own = line.split("|")[1] + " " + own
                part = own
            if _labelled(_BILLED, part):
                billed.add(value)
            elif _MARGIN.search(part) or (_MARGIN.search(own) and not _UNBILLED.search(own)):
                # 43/2 (AE2): "fedezet: 140 000 − 256 200 (az összes óra) = −116 200" is
                # the margin's calculation, not the unbilled amount
                continue
            elif _labelled(_UNBILLED, part) or _labelled(_UNBILLED, own) \
                    or _labelled(_UNBILLED, around) or _labelled(_TOTAL, own):
                unbilled.append(value)
    out = []
    for c in unbilled:
        for a in unbilled:
            b = a - c
            if b < _MIN_VALUE or b == c or b not in figures:
                continue
            if b in billed or _source_billed(b, contexts):
                item = (c, a, b)
                if item not in out:
                    out.append(item)
    # 302 500 − 140 000 = 162 500 found, then 162 500 − 140 000 = 22 500 (another item's
    # figure) is a coincidence of the result, not a second subtraction
    results = {c for c, _, _ in out}
    out = [item for item in out if item[1] not in results]
    out.sort(key=lambda item: -item[1])
    return out[:_MAX]


def _fmt(value):
    return "{:,}".format(value).replace(",", " ")


def rule(items):
    c, a, b = items[0]
    return RULE % (_fmt(c), "= %s − %s" % (_fmt(a), _fmt(b)), _fmt(b))


def note(items, lang):
    c, a, b = items[0]
    template = _NOTES.get(lang) or _NOTES["English"]
    return template % (_fmt(c), "%s − %s" % (_fmt(a), _fmt(b)), _fmt(b))


# 42/2 (AE2): still so after the second call, the box puts it right: the unbilled amount
# is A, the sum of the unbilled items, and B no longer taken off it.
FIXED_LABEL = "(billed amount taken off the unbilled one: corrected by the box)"
_DEDUCT = re.compile(r"levon|levonás|mínusz|minusz|csökkent|deduct|less\b|minus|subtract"
                     r"|abz[uü]glich|abgezogen|fratrukket|fratr[aæ]k", re.IGNORECASE)
_MARGIN = re.compile(r"fedezet|margin|profit|nyeres|deckung|marge|gewinn|d[aæ]kning|avance",
                     re.IGNORECASE)
_FIXED_NOTES = {
    "Hungarian": "A box javította: a nem számlázott többlet a nem számlázott tételek összege "
                 "(%s Ft); a már kiszámlázott %s Ft nem vonható le belőle (a válasz eredetileg "
                 "%s Ft-ot írt).",
    "German": "Von der Box korrigiert: Der nicht abgerechnete Betrag ist die Summe der nicht "
              "abgerechneten Posten (%s Ft); die bereits abgerechneten %s Ft werden davon "
              "nicht abgezogen (die Antwort nannte ursprünglich %s Ft).",
    "Danish": "Rettet af boksen: Det ikke fakturerede beløb er summen af de ikke fakturerede "
              "poster (%s Ft); de allerede fakturerede %s Ft trækkes ikke fra (svaret angav "
              "oprindeligt %s Ft).",
    "English": "Corrected by the box: the unbilled amount is the sum of the unbilled items "
               "(%s Ft); the %s Ft already billed is not taken off it (the answer first "
               "gave %s Ft).",
}


def _figure(value):
    """A regex for `value` written with thousands grouping or without it."""
    digits = str(value)
    groups = [digits[max(0, i - 3):i] for i in range(len(digits), 0, -3)][::-1]
    return re.compile(r"(?<![\w.,\-/:])[\u2212\-]?(?:%s|%s)(?:,0+)?(?![\d\-/:]|[.,]\d)" % (
        r"(?:[ \u00a0\u202f]|\.)".join(groups), digits))


def _without_deduction(line, b, own):
    """`line` without the "− B" of a calculation, the clause that takes B off (`own`: the
    line writes the wrong result), or None for a table row that only takes B off."""
    pb = _figure(b).pattern
    unit = r"(?:[ \u00a0\u202f]?(?:Ft|HUF|forint)\b)?(?:\s*\[#\d+\])*"
    if own:
        line = re.sub(r"\s*[\u2212\-\u2013]\s*%s%s(?=\s*=)" % (pb, unit), "", line)
    if not _figure(b).search(line) or _MARGIN.search(line):
        return line
    if line.lstrip().startswith("|"):
        return None if _DEDUCT.search(line) else line
    if not own:
        return line
    parts = re.split(r"(,\s)", line)
    kept = [p for p in parts[::2] if not (_figure(b).search(p) and _DEDUCT.search(p))]
    return ", ".join(kept) if len(kept) < len(parts[::2]) and kept else line


def repair(answer, contexts, lang):
    """(answer, items corrected): each found C = A − B written as A, B no longer taken
    off; the answer unchanged (and no item) when the check still finds one after it."""
    items = found(answer, contexts)
    if not items:
        return answer, []
    text = _nfc(answer)
    for c, a, b in items:
        lines = []
        for line in text.split("\n"):
            if _figure(c).search(line) or _figure(b).search(line):
                line = _without_deduction(line, b, bool(_figure(c).search(line)))
                if line is None:
                    continue
                line = _figure(c).sub(_fmt(a), line)
                # "302 500 Ft = 302 500 Ft" left of "302 500 − 140 000 = 162 500"
                line = re.sub(r"(%s)((?:[ \u00a0\u202f]?Ft)?)\s*=\s*\1" % re.escape(_fmt(a)),
                              r"\1\2", line)
            lines.append(line)
        text = "\n".join(lines)
    if found(text, contexts) or any(_figure(c).search(text) for c, _, _ in items):
        return answer, []
    c, a, b = items[0]
    template = _FIXED_NOTES.get(lang) or _FIXED_NOTES["English"]
    return text, [(template % (_fmt(a), _fmt(b), _fmt(c)))]
