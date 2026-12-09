"""An amount the answer gives a person the sources give another one (39/3, AB5, UC38).

.56 retest: "Héder Bálint ... 50 000 Ft prémium". The sources write 80 000 Ft for Héder
Bálint (the HR list and the e-mail) and 50 000 Ft for Lakatos Imre, in the e-mail just
before. The number check passes it (50 000 is in the sources); the figure belongs to
another name. So the box binds each amount of the sources to the names of its sentence
(a table row, a line of a letter), and each amount of the answer to the name written
before it on its line; an amount the answer gives a name whose own amounts the sources
write, that is not one of them but another name's, is a clash. The answer is asked again
with RULE, and what is still left is noted under it; no figure is replaced (which of
the two is right is the user's to check). Stdlib only.
"""
import re
import unicodedata

LABEL = "(amount of another person: asked again)"
NOTED_LABEL = "(amount of another person: noted)"

_UP = "A-ZÁÉÍÓÖŐÚÜŰÄÆØÅ"
_LOW = "a-záéíóöőúüűäßæøå"
_NAME = re.compile(r"(?<![\w-])[%s][%s]+(?:-[%s][%s]+)?(?:[ \u00a0][%s][%s]+(?:-[%s][%s]+)?){1,2}"
                   r"(?![\w-])" % ((_UP, _LOW) * 4))
_SPACE = " \u00a0\u202f"
# A figure of a source: grouped ("80 000") or plain ("80000"); not a part of a date, an
# identifier or a decimal ("2026-11-06", "HRV-2026-11-06", "4,47").
_SOURCE_FIG = re.compile(r"(?<![\w.,\-/])(?:\d{1,3}(?:[%s]\d{3})+|\d{3,})(?![\w\-/]|[.,]\d)"
                         % _SPACE)
# An amount of the answer: a figure with its currency.
_AMOUNT = re.compile(r"(?<![\w.,\-/])(\d{1,3}(?:[%s]\d{3})+|\d{3,})[%s]?"
                     r"(?:Ft|HUF|forint|EUR|euró|euro|€|DKK|kr\.?)(?![^\W\d_])"
                     % (_SPACE, _SPACE), re.IGNORECASE)
# 40/2 (AC2, UC38): a sentence also ends after its closing quote or bracket (".” (HR"),
# and a heading written inline ("… ## 2026-11-19 · Pálfi Sándor") starts a new one: an
# e-mail digest extracted onto one line is one sentence per letter, not one for all.
_SENTENCE = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"”’»)]))\s+(?=[\"„“(A-ZÁÉÍÓÖŐÚÜŰ])"
                       r"|\s+(?=#{1,6}\s)")
# A line of the answer that opens a person's section: a heading, a bold or numbered item.
_HEAD = re.compile(r"^\s*(?:#{1,6}\s|\*\*|\d{1,2}[.)]\s|[-*•]\s+\*\*)")
# The cell of an identifier, not an amount ("torzsszam: 10239", "ID: 4471").
_ID_LABEL = re.compile(r"(?:^|[\s;,|(])[^\W_]*(?:id|azonosító|azonosito|szám|szam|kód|kod|code"
                       r"|nr|no|nummer|number)\.?\s*:\s*$", re.IGNORECASE)
_MIN = 100
# 40/3: the identifier label is looked for in this many characters before a figure, not
# in the whole sentence before it (a long table line made it quadratic)
_LABEL_WINDOW = 48

RULE = ("AMOUNT OF ANOTHER PERSON: your previous answer gave %s. Write the answer again "
        "from the start and give every person the amount of their own row or sentence in "
        "the sources, never the amount of another person written next to it.")

_NOTES = {
    "Hungarian": "A válaszban %(name)s mellett %(amount)s szerepel, de a források szerint "
                 "%(name)s összege %(own)s, ez az összeg pedig ehhez a névhez tartozik: "
                 "%(others)s.",
    "German": "In der Antwort steht bei %(name)s der Betrag %(amount)s, laut den Quellen "
              "beträgt er für %(name)s %(own)s; dieser Betrag gehört zu: %(others)s.",
    "Danish": "I svaret står %(amount)s ved %(name)s, men ifølge kilderne er beløbet for "
              "%(name)s %(own)s; dette beløb hører til: %(others)s.",
    "English": "The answer gives %(amount)s for %(name)s, but the sources give %(own)s for "
               "%(name)s; this amount belongs to: %(others)s.",
}
_CHECK = {
    "Hungarian": " Ellenőrizze a forrásokban.",
    "German": " Bitte prüfen Sie es in den Quellen.",
    "Danish": " Kontrollér det venligst i kilderne.",
    "English": " Please verify it in the sources.",
}


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


def _digits(figure):
    return re.sub(r"\D", "", figure)


def _spaced(digits):
    groups = []
    while digits:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    return " ".join(groups)


def owners(sources):
    """{name: {amount digits}} and {amount digits: {name}} of the source sentences."""
    by_name, by_figure = {}, {}
    for text in sources or ():
        for line in _nfc(text).split("\n"):
            for sentence in _SENTENCE.split(line):
                names = {m.group(0) for m in _NAME.finditer(sentence)}
                if not names:
                    continue
                for match in _SOURCE_FIG.finditer(sentence):
                    digits = _digits(match.group(0))
                    if int(digits) < _MIN or _ID_LABEL.search(
                            sentence[max(0, match.start() - _LABEL_WINDOW):match.start()]):
                        continue
                    by_figure.setdefault(digits, set()).update(names)
                    for name in names:
                        by_name.setdefault(name, set()).add(digits)
    return by_name, by_figure


def _relays(by_name, by_figure):
    """The names of the sources that only pass on other people's amounts: each of their
    amounts is another name's too, and no one other name shares them all ("Pálfi Sándor"
    requesting Lakatos Imre's 50 000 Ft in one letter and Héder Bálint's 80 000 Ft in the
    next)."""
    out = set()
    for name, own in by_name.items():
        others = [(by_figure.get(digits) or set()) - {name} for digits in own]
        if len(others) >= 2 and all(others) and not set.intersection(*others):
            out.add(name)
    return out


def clashes(text, sources):
    """[(name, amount as written, own amounts, other names)] of `text`: an amount after a
    name (the nearest one before it on its line) that the sources give another name only,
    while they write the name's own amounts. With no name before it on its line, or only
    a name that passes on other people's amounts (the requester of a letter), the amount
    is the person's whose section it stands in (the name of the heading or item above;
    40/2, UC38: "### 1. Héder Bálint …" over "Pálfi Sándor … kérte az 50 000 Ft-ot")."""
    by_name, by_figure = owners(sources)
    if not by_name:
        return []
    relays = _relays(by_name, by_figure)
    out = []
    subject = None
    for line in _nfc(text).split("\n"):
        names = [(m.start(), m.group(0)) for m in _NAME.finditer(line) if m.group(0) in by_name]
        if _HEAD.match(line):
            subject = next((name for _, name in names if name not in relays), None)
        for match in _AMOUNT.finditer(line):
            before = [name for start, name in names if start < match.start()]
            name = before[-1] if before else None
            if (name is None or name in relays) and subject is not None:
                name = subject
            if name is None:
                continue
            digits = _digits(match.group(1))
            own = by_name.get(name) or set()
            others = by_figure.get(digits) or set()
            others = others - relays if others - relays else others
            if not own or digits in own or not others or name in others:
                continue
            item = (name, match.group(0).strip(), sorted(own), sorted(others))
            if item not in out:
                out.append(item)
    return out


def rule(found):
    return RULE % "; ".join(
        "%s to %s, but the sources write %s for %s and %s for %s" % (
            amount, name, " / ".join(_spaced(d) for d in own), name,
            _spaced(_digits(amount)), ", ".join(others))
        for name, amount, own, others in found[:3])


def note(found, lang):
    template = _NOTES.get(lang) or _NOTES["English"]
    parts = [template % {"name": name, "amount": amount,
                         "own": " / ".join(_spaced(d) for d in own),
                         "others": ", ".join(others)}
             for name, amount, own, others in found[:3]]
    return " ".join(parts) + (_CHECK.get(lang) or _CHECK["English"])
