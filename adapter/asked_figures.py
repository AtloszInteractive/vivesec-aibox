"""A figure the question asks for that the answer does not give (41/3, AD3, UC39).

.58 retest: "Mennyi a … nem számlázott, felülvizsgálandó többlete forintban, és mennyi az
ügyfél fedezete?" The answer worked out the surplus and wrote "Az ügyfél fedezete:" over a
paragraph on the monthly fee, with no margin figure (the same in every run). A question
that asks for two or more quantities ("mennyi …, és mennyi …", "how much … and what is
…") is split into its parts; the last word of each part (its head noun: "fedezete",
"margin") must stand in the answer next to a figure: in a sentence or line that writes a
number after it, a "Head:" line followed by a figure, or a table column headed by it. A
part the answer says cannot be worked out ("nem állapítható meg", "cannot be
determined") is answered. What is missing is asked again with RULE, and noted under the
answer when it is still missing. A single-part question is left alone. 42/2 (AE2): a
margin given only as a billed amount, or hedged over sources that give a cost rate, is
missing too (see _MARGIN_STEMS). Stdlib only.
"""
import re
import unicodedata

LABEL = "(asked figure missing: asked again)"
NOTED_LABEL = "(asked figure missing: noted)"

_MAX = 3


def _fold(text):
    """Lower case without accents, one character for one (offsets map to the original)."""
    out = []
    for char in text or "":
        base = [c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c)]
        low = (base[0] if base else char).lower()
        out.append(low if len(low) == 1 else char)
    return "".join(out)


# The asking word of a part (folded): "mennyi", "mekkora", "hány"; "how much", "how
# many", "what is/are/was"; "wie viel", "wie hoch"; "hvor meget", "hvor mange", "hvad er".
_ASK = re.compile(r"\b(?:(?:mennyi(?:t|re|vel|be)?|mekkora|hany)(?:\s+(?:volt|lesz|lenne|lett))?|"
                  r"how\s+(?:much|many|high|large)(?:\s+(?:is|are|was|were|will\s+be))?|"
                  r"what\s+(?:is|are|was|were)|wie\s+(?:viel\w*|hoch|gross)(?:\s+(?:ist|war"
                  r"|sind|waren))?|hvor\s+(?:meget|mange|stor\w*|hoj\w*)(?:\s+(?:er|var))?|"
                  r"hvad\s+(?:er|var))\b")
# Where a part's noun phrase ends: the end of the question or of a clause, a unit adverb
# ("forintban", "in HUF"), a postposition ("alapján", "szerint"), a relative clause or a
# verb. A comma alone does not end it ("nem számlázott, felülvizsgálandó többlete"), nor
# does the full stop of an abbreviation ("Kft.").
_END = re.compile(r"[;?!](?=\s|$)|,\s*(?:amely|ami|aki|ahol|which|that|who|where|der|die|"
                  r"das|som|hvor)\b|"
                  r"\b(?:forintban|euroban|szazalekban|darabban|oraban|napban|ft-ban|"
                  r"huf-ban|in\s+(?:huf|eur|euros?|forints?|dkk|percent|%)|"
                  r"alapjan|szerint|kepest|kozott|utan|elott|eseten|"
                  r"based\s+on|according\s+to|for\s+the|in\s+the|of\s+the|"
                  r"laut|nach|ifolge|volt|lesz|lenne|lett|was|were|is|are|ist|war|var)\b")
# What a part's phrase may end with before the next asking word ("…, és", "and").
_TAIL = re.compile(r"(?:[\s,.:]|\b(?:es|and|und|og|illetve|valamint|meg|pedig)\b)+$")
_WORD = re.compile(r"[^\W\d_][\w-]*")
# A head that is no quantity ("mennyi idő alatt", "what is the reason").
_NOT_FIGURE = {"ido", "idot", "oka", "reason", "cause", "why", "grund", "arsag",
               "arsagen", "mod", "modja", "way", "name", "neve", "nev", "datum", "date"}
_ARTICLES = {"a", "az", "the", "der", "die", "das", "den", "det"}
# A Hungarian word with an adverbial case ending ("listaáron", "kedvezménnyel",
# "összeghez"): no head; the head is a possessed noun before it ("nettó értéke").
_HU_CASE = re.compile(r"(?:ban|ben|bol|rol|tol|hoz|hez|hoz|nal|nel|val|vel|ra|re|on|en|ig|"
                      r"kent|(?:([b-df-hj-np-tv-z])\1|nny|ssz|ccs|ggy|lly|tty|zzs)[ae]l)$")
_HU_POSSESSED = re.compile(r"(?:[ae]|j[ae]|[ae]i|j[ae]i)$")
_HU_ASK = re.compile(r"^(?:mennyi|mekkora|hany)")

_CITE = re.compile(r"\[#\d+\]")
_FIGURE = re.compile(r"(?<![\w.,])[-−–+]?\d")
_SENT = re.compile(r"(?<=[.!?])\s+(?=\S)")
# "nem állapítható meg", "nem számítható ki", "cannot be determined": the part answered
_HEDGE = re.compile(
    r"\bnem\s+(?:allapithato|szamithato|hatarozhato|adhato|ismert|szerepel|derul|lehet"
    r"\s+(?:megallapitani|kiszamitani|megadni))|\bnincs(?:en)?\s+(?:adat|informacio)|"
    r"\bhianyzik|\bcannot\s+be\s+(?:determined|calculated|computed|given|established)|"
    r"\bnot\s+(?:stated|given|available|possible|known)|\bno\s+(?:data|information)\b|"
    r"\bnicht\s+(?:ermittel|berechen|bekannt|angegeben)|\bikke\s+(?:muligt|oplyst|kendt)|"
    # 54/1 (AL1): what the box left out of a register's result (record_table), as the
    # answer is told to say it: "a box nem tudta megbízhatóan megszámolni"
    r"\bnem\s+(?:tudt[ae]k?|tudom|lehetett)\s+(?:\w+\s+){0,2}?(?:meg|ki|ossze)?"
    r"(?:szamol|szamit|allapit|hataroz)|\bcould\s+not\s+(?:\w+\s+){0,2}?(?:count|compute"
    r"|calculate|determine|establish)|\bkonnte\s+(?:\w+\s+){0,3}?nicht\b|\bkunne\s+"
    r"(?:\w+\s+){0,2}?ikke\b")

RULE = ("ASKED FIGURE MISSING: the question asks for more than one figure, and your "
        "previous answer gives no figure for: %s. Write the answer again from the start "
        "and give each figure the question asks for, with its calculation from the "
        "sources' figures, under the question's own words; when the sources do not allow "
        "one, say so for that one.")
MARGIN_RULE = (" A margin (profit; in Hungarian bookkeeping the 'fedezet') is the billed "
               "revenue minus the cost of the work (for example every recorded hour times "
               "the cost rate the sources give), not the billed or flat fee itself and not a "
               "collateral; when the sources give a cost rate, work it out.")
BOX_MARGIN_RULE = (" The box's COST AND MARGIN PRE-CALCULATION passage works the margin out "
                   "over every row of the time sheet: %s. Give the margin with it and its "
                   "calculation; an amount billable but not yet billed is no margin.")
BOX_SURPLUS_RULE = (" The box's UNBILLED SURPLUS PRE-CALCULATION passage works the unbilled "
                    "surplus out from every unbilled row and every quota overrun: %s. Give it "
                    "with each of its items and their calculation; take nothing already billed "
                    "off it.")
# 43/2 (AE2): the head of a part that asks for the unbilled surplus ("többlete",
# "surplus", "Mehrbetrag")
_SURPLUS_STEMS = ("tobbl", "surpl", "unbil", "exces", "mehr", "merar", "overs")

# 42/2 (AE2, UC39): "Az ügyfél fedezete: az átalánydíj 140 000 Ft, ez már kiszámlázva" is
# no margin. A margin's figure written only as a billed amount, without a calculation,
# does not answer it; nor does "nem állapítható meg" (read as a collateral) when the
# sources give the cost rate ("Belső önköltség 8 400 Ft/óra") to work it out from.
_MARGIN_STEMS = ("fedez", "margi", "profi", "nyereseg", "deckung", "dakning", "dækning",
                 "avance")
_BILLED_WORD = re.compile(r"atalany|szamlazott|szamlan|invoiced|billed|flat[\s-]fee|retainer"
                          r"|pauschal|abgerechnet|fakturer")
_CALCULATION = re.compile(r"\d\s*[-−–×x*/+]\s*[-−–]?\d|=")
_COST_RATE = re.compile(r"(?:onkoltseg|cost\s+rate|hourly\s+cost|internal\s+cost|selbstkost"
                        r"|kostpris|kostsats)[^\n]{0,60}?\d[^\n]{0,25}?(?:/\s*(?:ora|h|hour"
                        r"|stunde|std|time)\b|per\s+(?:hour|ora|stunde|time)\b|orankent)")

_NOTES = {
    "Hungarian": "A kérdés erre is rákérdez, de a válasz nem ad rá számot: %s. A pontos, "
                 "ellenőrzött számításhoz használja a „Futtatás feladatként” gombot.",
    "German": "Die Frage fragt auch danach, aber die Antwort nennt dafür keine Zahl: %s. "
              "Für eine genaue, geprüfte Berechnung nutzen Sie „Als Aufgabe ausführen“.",
    "Danish": "Spørgsmålet spørger også om dette, men svaret giver intet tal for det: %s. "
              "Brug „Kør som opgave“ til en præcis, kontrolleret beregning.",
    "English": "The question also asks for this, but the answer gives no figure for it: %s. "
               "For an exact, checked calculation, use 'Run as a task'.",
}


def _stem(word):
    folded = _fold(word)
    return folded[:max(5, len(folded) - 3)] if len(folded) > 5 else folded


def asked(question):
    """[(phrase as written, stem)] of the parts of a question that asks for two or more
    figures; [] for one that asks for one (or none)."""
    text = unicodedata.normalize("NFC", question or "")
    folded = _fold(text)
    starts = [m for m in _ASK.finditer(folded)]
    if len(starts) < 2:
        return []
    out = []
    for i, match in enumerate(starts):
        limit = starts[i + 1].start() if i + 1 < len(starts) else len(folded)
        end = _END.search(folded, match.end(), limit)
        stop = end.start() if end else limit
        tail = _TAIL.search(folded, match.end(), stop)
        stop = tail.start() if tail else stop
        words = [(m.start(), m.end()) for m in _WORD.finditer(folded, match.end(), stop)]
        # "a különbözet a befizetett összeghez képest": a second article starts another
        # noun phrase
        for k, (s, e) in enumerate(words):
            if k and folded[s:e] in _ARTICLES:
                words = words[:k]
                break
        words = [w for w in words if folded[w[0]:w[1]] not in _ARTICLES]
        if _HU_ASK.match(match.group(0)):
            skipped = False
            while words and _HU_CASE.search(folded[words[-1][0]:words[-1][1]]):
                words, skipped = words[:-1], True
            if skipped and words and not _HU_POSSESSED.search(
                    folded[words[-1][0]:words[-1][1]]):
                continue
        if not words:
            continue
        start, last = match.end(), words[-1]
        head = folded[last[0]:last[1]]
        if head in _NOT_FIGURE or len(head) < 3:
            continue
        phrase = re.sub(r"^(?:\s|\b(?:a|az|the|der|die|das|den|det)\b)+", "",
                        text[start:last[1]], flags=re.IGNORECASE).strip()
        stem = _stem(head)
        if stem not in [s for _, s in out]:
            out.append((phrase, stem))
    return out


def _has(stem, folded_text, no_hedge=False):
    """True when the answer writes the stem next to a figure (or, unless `no_hedge`, says
    it cannot be worked out)."""
    lines = folded_text.split("\n")
    pattern = re.compile(r"\b[\w-]*?" + re.escape(stem))
    margin = stem.startswith(_MARGIN_STEMS)

    def billed_only(text):
        return margin and bool(_BILLED_WORD.search(text)) and not _CALCULATION.search(text)

    def hedged(text):
        return not no_hedge and bool(_HEDGE.search(text))

    for i, line in enumerate(lines):
        if line.lstrip().startswith("|"):
            continue
        for sentence in _SENT.split(line):
            match = pattern.search(sentence)
            if not match:
                continue
            if hedged(sentence) or (_FIGURE.search(sentence, match.end())
                                    and not billed_only(sentence[match.end():])):
                return True
        if pattern.search(line) and line.rstrip(" *_#").endswith(":"):
            following = next((l for l in lines[i + 1:i + 4] if l.strip()), "")
            if (re.match(r"[\s>*_#-]*[-−–+]?\d", following) and not billed_only(following)) \
                    or hedged(following):
                return True
    # a table: the stem in a row that holds a figure after it, or in the column head
    rows = [line for line in lines if line.lstrip().startswith("|")]
    columns = None
    for line in rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        if columns is None:
            columns = [j for j, cell in enumerate(cells) if pattern.search(cell)]
            if pattern.search(line) and any(_FIGURE.search(c) for c in cells[1:]):
                match = pattern.search(line)
                if _FIGURE.search(line, match.end()) and not billed_only(line):
                    return True
            continue
        match = pattern.search(line)
        if match and ((_FIGURE.search(line, match.end()) and not billed_only(line))
                      or hedged(line)):
            return True
        if any(j < len(cells) and _FIGURE.search(cells[j]) for j in columns) \
                and not billed_only(line):
            return True
    return False


def box_margins(contexts):
    """The margins the box worked out over every row (cost_margin's note, 43/1)."""
    return [m for c in contexts or () if c.get("origin") == "cost-margin"
            for m in c.get("margins") or ()]


def box_surpluses(contexts):
    """The unbilled surpluses the box worked out (unbilled_fees' note, 43/2)."""
    return [m for c in contexts or () if c.get("origin") == "unbilled-fees"
            for m in c.get("surpluses") or ()]


def box_withheld(contexts):
    """54/1 (AL1): the result columns the box left out of a register's result as counted
    more than once or made up (record_table.multiplied); the answer must not give them."""
    return [w for c in contexts or () if c.get("origin") == "record-table"
            for w in c.get("withheld") or ()]


def _digits(text):
    return re.sub(r"(?<=\d)[\s\u00a0\u202f.](?=\d{3}(?!\d))", "", text or "")


def _gives_box_margin(answer, margins):
    """True when the answer writes one of the box's figures (its digits, any sign)."""
    text = _digits(unicodedata.normalize("NFC", answer or ""))
    for margin in margins:
        number = re.search(r"\d[\d\s\u00a0\u202f.,]*", margin)
        if number and re.search(r"(?<![\d,.])%s(?![\d]|[,.]\d)" % re.escape(
                _digits(number.group(0).strip())), text):
            return True
    return False


def missing(answer, question, sources=(), margins=(), surpluses=(), withheld=()):
    """[phrase as the question writes it] of the figures asked for and not given. With
    `sources` (the passages' texts) that give a cost rate, a margin the answer says it
    cannot work out is not given either: the sources allow it (42/2, AE2). With `margins`
    (box_margins: the box worked the margin out over every row), a margin is given only
    with one of them (43/1, AE2: "fedezet" read as the fees over a quota); so is an
    unbilled surplus with `surpluses` (box_surpluses, 43/2: the quota overruns left out).
    54/1 (AL1): a figure the box withheld (box_withheld: a register's column counted more
    than once) is no missing one: asked again, the model would only make it up."""
    parts = asked(question)
    if not parts or not (answer or "").strip():
        return []
    text = _fold(_CITE.sub(" ", unicodedata.normalize("NFC", answer)))
    costed = any(_COST_RATE.search(_fold(str(s or ""))) for s in sources or ())
    boxed = bool(margins) and not _gives_box_margin(answer, margins)
    surplus = bool(surpluses) and not _gives_box_margin(answer, surpluses)
    kept = " ".join(_fold(str(w)).replace("_", " ") for w in withheld or ())
    return [phrase for phrase, stem in parts
            if not (kept and re.search(r"\b[\w-]*?" + re.escape(stem), kept))
            and ((boxed and stem.startswith(_MARGIN_STEMS))
                 or (surplus and stem.startswith(_SURPLUS_STEMS))
                 or not _has(stem, text, costed and stem.startswith(_MARGIN_STEMS)))][:_MAX]


def rule(found, margins=(), surpluses=()):
    text = RULE % ", ".join("'%s'" % phrase for phrase in found)
    stems = [_stem(phrase.split()[-1]) for phrase in found if phrase]
    if any(stem.startswith(_MARGIN_STEMS) for stem in stems):
        text += MARGIN_RULE
        if margins:
            text += BOX_MARGIN_RULE % ", ".join(margins)
    if surpluses and any(stem.startswith(_SURPLUS_STEMS) for stem in stems):
        text += BOX_SURPLUS_RULE % ", ".join(surpluses)
    return text


def note(found, lang):
    template = _NOTES.get(lang) or _NOTES["English"]
    return template % ", ".join("„%s”" % phrase if lang == "Hungarian" else "'%s'" % phrase
                                for phrase in found)
