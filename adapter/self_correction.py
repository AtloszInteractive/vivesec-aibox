"""A chat answer that corrects itself while it is written (34/4, UC07).

.52 retest: "... = 309 400 Ft. Várjon – az októberi egységár is 312, így az árhatás
0 Ft." The model wrote a figure, took it back in the answer's text and wrote another;
strip_reasoning (llm.py) drops a short restart sentence at the start of a line, which
leaves the first, wrong figure and the second one both standing. Deleting the word is
no fix: the figure around it is what is in doubt. So the box finds the self-corrections
of an answer ("Várjon", "Várjunk", "Bocsánat, javítom", "Wait", "Actually,", "Sorry",
"Moment", "Entschuldigung", "Vent", "Undskyld", ...), anywhere in its running text,
and the answer is asked again with RULE; one the sources write themselves (a letter's
"Elnézést kérünk") is not one. What the second answer still corrects is noted under it.
Stdlib only.
"""
import re
import unicodedata

LABEL = "(self-correction: asked again)"
NOTED_LABEL = "(self-correction: noted)"

_W = r"(?<![^\W\d_])"
_E = r"(?![^\W\d_])"
_STOP = r"\s*[,.!:;…\u2013\u2014-]"
# An interjection counts at the start of a line or a sentence only ("im Moment." is none).
_START = (r"(?:(?<=^)|(?<=^[-*\u2022] )|(?<=[.!?…:;)\u2013\u2014*] )|(?<= - )"
          r"|(?<=[.!?…:;)\u2013\u2014*]))")
# A word that announces a correction of what was written before it.
_MARKERS = re.compile("|".join([
    _START + r"(?:várjon|várjunk|várj|hoppá|elnézést|wait|hold on|oops|hmm+|warte"
             r"|moment(?: mal)?|vent)" + _STOP,
    _START + r"(?:actually|sorry)\s*,",
    # Hungarian
    _W + r"(?:bocsánat|javítom|helyesbítek|helyesbítem|helyesbítés\s*:|javítás\s*:"
         r"|pontosítás\s*:|tévedtem"
         r"|rosszul számoltam|elszámoltam|újraszámolva|újraszámolom"
         r"|számoljuk újra|nézzük újra|ellenőrizzük újra|nézzük meg még egyszer)" + _E,
    # English
    _W + r"(?:let me (?:re-?check|re-?calculate|re-?compute|re-?think|recount|double-?check"
         r"|correct)|let'?s (?:re-?check|re-?calculate|recount|double-?check)|i made an? "
         r"(?:mistake|error)|my mistake|on second thought|scratch that|correction\s*:)" + _E,
    # German
    _W + r"(?:entschuldigung|ich habe mich (?:verrechnet|geirrt)|korrektur\s*:"
         r"|lass mich (?:das )?(?:noch einmal|nochmal)|rechnen wir neu)" + _E,
    # Danish
    _W + r"(?:undskyld|rettelse\s*:|jeg tog fejl|jeg regnede forkert"
         r"|lad mig (?:regne|tjekke) (?:det )?igen)" + _E,
]), re.IGNORECASE)
_THINK = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.S | re.I)
# 39/3 (AB4, UC39): "302 500 Ft, nem 162 500 Ft" takes back a figure written before it.
_FIG = r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
_TAKEN_BACK = re.compile(
    r"(?<![\w.,])(?:%s)(?:[ \u00a0\u202f]?[^\W\d_]{1,8}\.?)?[ \u00a0\u202f]*,?[ \u00a0\u202f]*"
    r"(?:és |and |und |og )?(?:nem|not|nicht|ikke)[ \u00a0\u202f]+(?P<back>%s)(?![\d])"
    % (_FIG, _FIG), re.IGNORECASE)


def _digits(figure):
    return re.sub(r"\D", "", figure)


# 41/2 (AD2, .58 demo 01): "**Elvégzett javítás:** modulcsere" is the service report's own
# field (javítás = repair), not a correction; asked again for it, the Hungarian answer took
# a second whole call and said that it had corrected itself.
_LABEL_WORDS = {"helyesbites", "javitas", "pontositas", "correction", "korrektur", "rettelse"}
_EMPHASIS = re.compile(r"[*_]+")


def _label(line, match, source, held=frozenset()):
    """Is the "<word>:" `match` a field label? Named by a word before it ("Elvégzett
    javítás:"), a bold label ("**Javítás:**") of a word the sources write, or (42/1, AE1)
    one at the start of a line of a word the sources write whose line gives only figures
    the sources hold ("- Javítás: mandzsettacsere, 24 órás próba" copies the record and
    takes nothing back; "Javítás: 49 nap" after "48 nap" still does)."""
    word = _fold(match.group(0)).strip(" :")
    if word not in _LABEL_WORDS:
        return False
    before = _EMPHASIS.sub("", line[:match.start()])
    if re.search(r"[^\W\d_]\s+$", before):
        return True
    if not source or re.search(r"(?<!\w)%s" % re.escape(word), source) is None:
        return False
    rest = line[match.end():]
    if rest.startswith(("**", "__")):
        return True
    return not re.search(r"[^\W\d_]", before) and all(
        _digits(f) in held for f in re.findall(_FIG, rest))

RULE = ("SELF-CORRECTION: your previous answer corrected itself in its text (%s): it wrote a "
        "figure or a statement and then took it back. Write the answer again from the start: "
        "first work out every figure silently from the sources (the rows of the period the "
        "question asks about), then write each figure once, the right one, with no earlier "
        "draft, no word that takes something back ('Wait', 'Várjon', 'Bocsánat, javítom', "
        "'Actually') and no second version of a result.")

_NOTES = {
    "Hungarian": "A válasz írás közben javította magát (%s); a benne szereplő számokat "
                 "ellenőrizze a forrásokban, pontos számításhoz használja a „Futtatás "
                 "feladatként” gombot.",
    "German": "Die Antwort hat sich beim Schreiben selbst korrigiert (%s); prüfen Sie ihre "
              "Zahlen in den Quellen, für eine genaue Berechnung nutzen Sie „Als Aufgabe "
              "ausführen“.",
    "Danish": "Svaret rettede sig selv undervejs (%s); kontrollér tallene i kilderne, og brug "
              "„Kør som opgave“ til en præcis beregning.",
    "English": "The answer corrected itself while it was written (%s); check its figures in "
               "the sources, and use \u201cRun as task\u201d for an exact calculation.",
}


def _fold(text):
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).split())


def found(text, allowed=""):
    """The self-corrections of `text` as written, in order: in its running text after a
    figure it may take back (a restart before any figure leaves nothing wrong behind; that
    is strip_reasoning's), not in a fenced block, a quote or a table row, and not words the
    sources (`allowed`) write."""
    out = []
    source = _fold(allowed)
    held = {_digits(f) for f in re.findall(_FIG, allowed or "")}
    # 40/3: the figures of the lines before, gathered once (not joined again per match)
    seen = set()
    fenced = False
    figure = False
    for line in _THINK.sub("", text or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(">") or stripped.startswith("|"):
            figure = figure or any(ch.isdigit() for ch in line)
            seen.update(_digits(f) for f in re.findall(_FIG, line))
            continue
        for match in _MARKERS.finditer(line):
            said = match.group(0).strip(" ,.!:;…\u2013\u2014-")
            if not (figure or any(ch.isdigit() for ch in line[:match.start()])):
                continue
            if source and _fold(_EMPHASIS.sub("", line[match.start():match.end() + 10])[
                    :len(match.group(0)) + 8]) in source:
                continue
            if _label(line, match, source, held):
                continue
            out.append(said)
        spans = [(f.start(), f.end()) for f in re.finditer(_FIG, line)]
        for match in _TAKEN_BACK.finditer(line):
            back = _digits(match.group("back"))
            if len(back) < 3 or back in held:
                continue
            cut = match.start()
            earlier = set()
            for start, end in spans:
                if end <= cut:
                    earlier.add(_digits(line[start:end]))
                elif start < cut:
                    earlier.update(_digits(f) for f in re.findall(_FIG, line[start:cut]))
            if back in seen or back in earlier:
                out.append(match.group(0).strip())
        figure = figure or any(ch.isdigit() for ch in line)
        seen.update(_digits(line[start:end]) for start, end in spans)
    return out


def rule(markers):
    return RULE % ", ".join("\u201c%s\u201d" % m for m in markers[:3])


def note(markers, lang):
    return (_NOTES.get(lang) or _NOTES["English"]) % ", ".join(
        "\u201e%s\u201d" % m if lang == "Hungarian" else "\u201c%s\u201d" % m
        for m in markers[:3])
