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
    _W + r"(?:bocsánat|javítom|helyesbítek|helyesbítem|helyesbítés\s*:|tévedtem"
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
    fenced = False
    figure = False
    for line in _THINK.sub("", text or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(">") or stripped.startswith("|"):
            figure = figure or any(ch.isdigit() for ch in line)
            continue
        for match in _MARKERS.finditer(line):
            said = match.group(0).strip(" ,.!:;…\u2013\u2014-")
            if not (figure or any(ch.isdigit() for ch in line[:match.start()])):
                continue
            if source and _fold(line[match.start():match.end() + 8]) in source:
                continue
            out.append(said)
        figure = figure or any(ch.isdigit() for ch in line)
    return out


def rule(markers):
    return RULE % ", ".join("\u201c%s\u201d" % m for m in markers[:3])


def note(markers, lang):
    return (_NOTES.get(lang) or _NOTES["English"]) % ", ".join(
        "\u201e%s\u201d" % m if lang == "Hungarian" else "\u201c%s\u201d" % m
        for m in markers[:3])
