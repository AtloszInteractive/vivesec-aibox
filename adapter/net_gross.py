"""Net and gross the wrong way round, blamed on the source (42/6, AE11).

Asked without accents for the net and gross totals of price offers, the chat read the
same eight offers as with accents but gave three rows with the net amount in the gross
column and the gross in the net one, and wrote that "the labels seem swapped" in the
source. A net amount is never above its gross, and when the VAT is known the gross is
net × (1 + VAT) or net + VAT. Here the box reads the answer's table rows (a net and a
gross column, a VAT rate or amount column when there is one) and its lines that write a
net and a gross figure, and finds the rows that break this; and a sentence that says
the source's net and gross labels are swapped when no passage holds a net above its
gross. The answer is asked again with RULE; a row still broken whose two figures both
stand in the sources is set right (the cells swapped back), the rest is noted, and the
blaming sentence goes. Stdlib only.
"""
import re
import unicodedata

LABEL = "(net and gross against each other: asked again)"
FIXED_LABEL = "(net and gross set back in place)"
NOTED_LABEL = "(net and gross against each other: noted)"

_MAX = 3
# a VAT rate between 0 and 30 %; 1 unit or 0.5 % of the gross, whichever is larger
_MAX_RATE = 30.0
_TOLERANCE = 0.005
# a prose figure belongs to the label it starts at most this many characters after
_NEAR = 25

_NUMBER = re.compile(r"(?<![\w.,\-/:])(\d{1,3}(?:(?:[ \u00a0\u202f]|\.(?=\d{3}\b))\d{3})+"
                     r"|\d+)(,\d{1,2}|\.\d{1,2}(?!\d))?(?![\d\-/:])")
_PERCENT = re.compile(r"(\d{1,2}(?:[.,]\d)?)\s*%")
_NET = re.compile(r"\bnett?o|\bnet\b|\bnet[\s-]?(?:amount|total|price)|ohne\s+mwst"
                  r"|ekskl|excl(?:uding|\.)?\s+(?:vat|moms|mwst)|\bafa\s+nelkul")
_GROSS = re.compile(r"\bbrutt?o|\bgross\b|inkl|incl(?:uding|\.)?\s+(?:vat|moms|mwst)"
                    r"|\bafaval|\bafa-?val|\bafas\b")
_VAT = re.compile(r"\bafa\b|\bafa\s*(?:\(|%|tartalom|osszeg|kulcs)|\bvat\b|\bmwst\b|\bust\b"
                  r"|\bmoms\b|\btax\b|mehrwertsteuer")
# "a feliratok felcseréltnek tűnnek", "the labels appear swapped", "vertauscht"
_SWAPPED = re.compile(r"felcserel|fel\s+van(?:nak)?\s+cserelve|forditva|swapped|switched"
                      r"|reversed|the\s+wrong\s+way|vertauscht|verwechselt|ombyttet|byttet\s+om")
_LABELS = re.compile(r"felirat|cimk|oszlop|fejlec|megnevezes|label|column|heading|header"
                     r"|beschrift|spalte|bezeichn|etiket|kolonne|overskrift|\bnett?o|\bbrutt?o"
                     r"|\bnet\b|\bgross\b")

RULE = ("NET AND GROSS: in your previous answer %s. A net amount is never larger than its "
        "gross amount, and the gross is the net plus the VAT. Read the net and the gross "
        "figure of each document again from its passage, as labelled there, and put each "
        "in its own column. Do not say that the source's labels are swapped: the source "
        "is right unless its own figures contradict each other. Write the answer again "
        "from the start.")
_RULE_ROW = "the row \"%s\" gives the net as %s and the gross as %s"
_RULE_VAT = "the row \"%s\" gives the net as %s and the gross as %s, which is not the net " \
            "plus %s VAT"
_RULE_BLAME = "you wrote that the source's net and gross labels are swapped (\"%s\"), " \
              "but no passage holds a net amount above its gross"

_NOTES = {
    "Hungarian": ("A válasz %s soránál a nettó (%s) és a bruttó (%s) összeg nem illik össze "
                  "(a nettó nem lehet nagyobb a bruttónál, a bruttó a nettó és az ÁFA "
                  "összege). Ellenőrizze a forrásban."),
    "English": ("In the row %s of the answer the net (%s) and the gross (%s) amount do not "
                "fit together (a net amount is never above its gross; the gross is the net "
                "plus the VAT). Please check it in the source."),
    "Danish": ("I svarets række %s passer nettobeløbet (%s) og bruttobeløbet (%s) ikke "
               "sammen (et nettobeløb er aldrig større end bruttobeløbet; brutto er netto "
               "plus moms). Kontrollér det i kilden."),
    "German": ("In der Zeile %s der Antwort passen der Nettobetrag (%s) und der "
               "Bruttobetrag (%s) nicht zusammen (netto ist nie größer als brutto; brutto "
               "ist netto plus MwSt.). Bitte prüfen Sie dies in der Quelle."),
}
_FIXED_NOTES = {
    "Hungarian": ("A válaszban a nettó és a bruttó összeg felcserélődött (%s); a box a "
                  "forrás szerinti helyükre tette őket."),
    "English": ("The answer had the net and the gross amount swapped (%s); the box put them "
                "back where the source has them."),
    "Danish": ("Svaret havde byttet om på netto- og bruttobeløbet (%s); boksen satte dem "
               "tilbage, som kilden har dem."),
    "German": ("Die Antwort hatte Netto- und Bruttobetrag vertauscht (%s); die Box hat sie "
               "so gesetzt, wie die Quelle sie hat."),
}
_QUOTE = {"Hungarian": "„%s”", "German": "„%s“"}


def _fold(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


def _amount(text):
    """The amount a cell or a stretch of text writes first (no percent, no year), or None."""
    for match in _NUMBER.finditer(text or ""):
        after = text[match.end():match.end() + 2].lstrip()
        if after.startswith("%"):
            continue
        whole = re.sub(r"[ \u00a0\u202f.]", "", match.group(1))
        value = float(whole + "." + match.group(2)[1:] if match.group(2) else whole)
        if 1900 <= value <= 2100 and not match.group(2) and len(whole) == 4 \
                and " " not in match.group(1):
            continue
        return value
    return None


def _rate(text):
    match = _PERCENT.search(text or "")
    if not match:
        return None
    rate = float(match.group(1).replace(",", "."))
    return rate if 0 < rate <= _MAX_RATE else None


def _cells(line):
    line = line.strip()
    if not line.startswith("|"):
        return None
    return [cell.strip() for cell in line.strip("|").split("|")]


def _rule_line(line):
    return bool(re.fullmatch(r"\|?[\s:\-|]+\|?", line.strip())) and "-" in line


def _column(header, pattern, *others):
    """The one header cell `pattern` matches and none of `others` does, or None."""
    hits = [i for i, cell in enumerate(header)
            if pattern.search(_fold(cell)) and not any(o.search(_fold(cell)) for o in others)]
    return hits[0] if len(hits) == 1 else None


def _fits(net, gross, rate=None, vat=None):
    tolerance = max(1.0, _TOLERANCE * abs(gross))
    if net > gross + tolerance:
        return False
    if rate is not None and abs(net * (1 + rate / 100.0) - gross) > tolerance:
        return False
    if vat is not None and abs(net + vat - gross) > tolerance:
        return False
    return True


def _table_rows(lines):
    """[(line index, net column, gross column, net, gross, rate, vat, label)]."""
    out, i = [], 0
    while i < len(lines):
        header = _cells(lines[i])
        if header is None or i + 1 >= len(lines) or not _rule_line(lines[i + 1]):
            i += 1
            continue
        net_at = _column(header, _NET, _GROSS)
        gross_at = _column(header, _GROSS, _NET)
        vat_at = _column(header, _VAT, _NET, _GROSS)
        header_rate = _rate(header[vat_at]) if vat_at is not None else None
        j = i + 2
        while j < len(lines) and _cells(lines[j]) is not None:
            cells = _cells(lines[j])
            if net_at is not None and gross_at is not None and len(cells) == len(header):
                net, gross = _amount(cells[net_at]), _amount(cells[gross_at])
                rate = vat = None
                if vat_at is not None:
                    rate = _rate(cells[vat_at]) or header_rate
                    vat = None if rate is not None else _amount(cells[vat_at])
                if net is not None and gross is not None and gross > 0:
                    label = next((c for c in cells if c and _amount(c) is None), cells[0])
                    out.append((j, net_at, gross_at, net, gross, rate, vat, label))
            j += 1
        i = j
    return out


def _labelled_amount(pattern, text, *others):
    """The amount that starts right after a label `pattern` matches (within _NEAR
    characters, before any `others` label), or None. A citation ("[#5]") is no amount, and
    a figure further on belongs to something else ("nettó értékű ajánlat az AJ-2021/031
    (7 304 100 Ft nettó / ...)", a real answer of the 42/6 measurement)."""
    folded = re.sub(r"\[#[^\]]*\]", lambda m: " " * len(m.group(0)), _fold(text))
    for match in pattern.finditer(folded):
        rest = folded[match.end():]
        cut = min([m.start() for o in others for m in [o.search(rest)] if m] or [len(rest)])
        number = _NUMBER.search(rest[:cut])
        if number is None or number.start() > _NEAR:
            continue
        value = _amount(rest[number.start():cut])
        if value is not None:
            return value
    return None


def _prose_rows(lines):
    """[(line index, net, gross, rate)]: a line (not a table row) that writes a net and
    a gross figure, each after its label."""
    out = []
    for i, line in enumerate(lines):
        if line.lstrip().startswith("|"):
            continue
        net = _labelled_amount(_NET, line, _GROSS, _VAT)
        gross = _labelled_amount(_GROSS, line, _NET, _VAT)
        if net is not None and gross is not None and gross > 0:
            out.append((i, net, gross, _rate(line)))
    return out


def _source_inverted(contexts):
    """True when a passage itself writes a net figure above its gross one."""
    for context in contexts or ():
        text = _nfc(context.get("text"))
        net = _labelled_amount(_NET, text, _GROSS, _VAT)
        gross = _labelled_amount(_GROSS, text, _NET, _VAT)
        if net is not None and gross is not None and net > gross * (1 + _TOLERANCE) + 1:
            return True
    return False


def _blame(answer):
    """The sentences of the answer that call the net and gross labels swapped."""
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", _nfc(answer)):
        folded = _fold(sentence)
        if _SWAPPED.search(folded) and _LABELS.search(folded):
            out.append(sentence.strip())
    return [s for s in out if s]


def _fmt(value):
    whole = int(round(value))
    text = "{:,}".format(whole).replace(",", " ")
    return text if abs(value - whole) < 0.005 else ("%s,%02d" % (text, round(
        abs(value - whole) * 100)))


def found(answer, contexts=()):
    """[(kind, label, net, gross, rate)]: kind "row" (net above gross, or not net plus
    its VAT) or "blame" (label is the sentence); at most _MAX."""
    lines = _nfc(answer).split("\n")
    out = []
    for _, _, _, net, gross, rate, vat, label in _table_rows(lines):
        if not _fits(net, gross, rate, vat):
            out.append(("row", label, net, gross, rate))
    for i, net, gross, rate in _prose_rows(lines):
        if not _fits(net, gross, rate):
            out.append(("row", lines[i].strip()[:60], net, gross, rate))
    if not _source_inverted(contexts):
        out += [("blame", sentence[:120], None, None, None) for sentence in _blame(answer)]
    return out[:_MAX]


def rule(items):
    parts = []
    for kind, label, net, gross, rate in items:
        if kind == "blame":
            parts.append(_RULE_BLAME % label)
        elif rate is not None and net <= gross:
            parts.append(_RULE_VAT % (label, _fmt(net), _fmt(gross), "%g%%" % rate))
        else:
            parts.append(_RULE_ROW % (label, _fmt(net), _fmt(gross)))
    return RULE % "; ".join(parts)


def _in_sources(value, sources):
    return any(abs(value - other) < 0.005 for other in sources)


def _source_amounts(contexts):
    out = []
    for context in contexts or ():
        for match in _NUMBER.finditer(_nfc(context.get("text"))):
            value = _amount(match.group(0))
            if value is not None:
                out.append(value)
    return out


def fix(answer, contexts=()):
    """(answer, swapped): the table rows whose net is above the gross set back (the two
    cells swapped) when both figures stand in the sources and the swap makes the row
    fit, and the sentences blaming the source's labels taken out. `swapped` lists the
    rows' labels."""
    lines = _nfc(answer).split("\n")
    sources = _source_amounts(contexts)
    swapped = []
    for j, net_at, gross_at, net, gross, rate, vat, label in _table_rows(lines):
        if net <= gross or not _fits(gross, net, rate, vat):
            continue
        if not (_in_sources(net, sources) and _in_sources(gross, sources)):
            continue
        cells = _cells(lines[j])
        cells[net_at], cells[gross_at] = cells[gross_at], cells[net_at]
        lines[j] = "| " + " | ".join(cells) + " |"
        swapped.append(label)
    text = "\n".join(lines)
    if not _source_inverted(contexts):
        for sentence in _blame(text):
            text = text.replace(sentence, "")
        text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", text)).strip()
    return text, swapped


def note(items, lang):
    rows = [item for item in items if item[0] == "row"]
    if not rows:
        return ""
    quote = _QUOTE.get(lang, "\"%s\"")
    template = _NOTES.get(lang) or _NOTES["English"]
    return " ".join(template % (quote % label, _fmt(net), _fmt(gross))
                    for _, label, net, gross, _ in rows)


def fixed_note(labels, lang):
    quote = _QUOTE.get(lang, "\"%s\"")
    template = _FIXED_NOTES.get(lang) or _FIXED_NOTES["English"]
    return template % ", ".join(quote % label for label in labels)
