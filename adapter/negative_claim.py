"""Negative and all-clear conclusions of an Office chat answer that the passages do not
state (test 6, V8).

Asked about a penalty for UC24 (a provider's SLA evidence pack), the chat rightly found no
penalty, then added "nem volt SLA-sértés": no passage says so, the August report is
missing, and the incident log shows a breach the provider's own report does not. A
"there was none" or "everything was met" conclusion needs a passage that states it or the
complete data behind it (every period, every record, the limit); the box can check the
first, not the second.

`unsupported()` finds such conclusions in the answer (HU, EN, DE, DA): no breach,
violation, deviation, delay or overrun; every deadline or requirement met. One a passage
states too (the same kind of conclusion) is supported; a hedged sentence ("nem
állapítható meg", "a talált részletek alapján nem látszik", "cannot be established"), a
question or a condition is no conclusion. The caller keeps the answer (a conclusion drawn
from complete data stays), notes the unsupported phrases under it (`note()`) and keeps it
from green.
"""
import re
import unicodedata

_MAX_PHRASES = 3
_MAX_PHRASE_CHARS = 80


def _fold(text):
    """Lower case without accents, one character for one (offsets map to the original)."""
    out = []
    for char in text or "":
        base = [c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c)]
        low = (base[0] if base else char).lower()
        out.append(low if len(low) == 1 else char)
    return "".join(out)


_GAP = r"(?:[\w%%.'-]+\s+){0,%d}?"
# A compound or "SLA-" prefixed noun ("sla-sertes", "hataridotullepes") ends in its stem.
_PRE = r"\b[\w-]*?"

# The kinds of conclusion and their stems (accent-folded).
_KINDS = {
    "breach": (r"(?:meg)?sertes\w*", r"szeges\w*", r"breach\w*", r"violation\w*",
               r"non-?compliance", r"verletzung\w*", r"verstoß\w*", r"verstoss\w*",
               r"brud(?:det|dene|et)?\b", r"overtrædelse\w*", r"misligholdelse\w*"),
    "deviation": (r"elteres\w*", r"deviation\w*", r"discrepanc\w*", r"abweichung\w*",
                  r"afvigelse\w*"),
    "delay": (r"keses\w*", r"kesedelem\w*", r"kesedelm(?!i)\w*", r"delay\w*",
              r"verzug\w*", r"verzogerung\w*", r"forsinkelse\w*"),
    "overrun": (r"tullepes\w*", r"overrun\w*", r"exceedance\w*", r"shortfall\w*",
                r"uberschreitung\w*", r"unterschreitung\w*", r"overskridelse\w*"),
}
_NOUN = "(?:%s)" % "|".join(stem for stems in _KINDS.values() for stem in stems)

_HU_NEG = (r"\b(?:nem|sem)\s+(?:volt(?:ak)?|tortent(?:ek)?|allt\s+fenn|merult\s+fel|"
           r"kovetkezett\s+be|fordult\s+elo|keletkezett|kerult\s+sor)\b|\bnincs(?:en|enek)?\b")
_VERB_BREACH = (
    r"\b(?:nem|sem)\s+(?:sertett\w*|szegt\w*|kesett\w*|lepte?k?\s+tul|leptek\s+tul)(?:\s+meg\b)?"
                r"|\b(?:did\s+not|didn't|never|was\s+not|were\s+not|has\s+not\s+been|"
                r"have\s+not\s+been)\s+(?:breach\w*|violat\w*|exceed\w*|miss\w*|delay\w*|late)"
                r"|\bnicht\s+(?:verletzt|uberschritten|unterschritten|versaumt|verfehlt)"
                r"|\bikke\s+(?:brudt|overtradt|overskredet|misligholdt)")
_ALL = r"\b(?:minden|mindegyik|az\s+osszes|valamennyi|all|alle)\s+"
_ALL_NOUN = (r"(?:hatarid\w*|kotelezettseg\w*|kovetelmeny\w*|kontroll\w*|vallalas\w*|sla\w*|"
             r"celertek\w*|deadlines?|obligations?|requirements?|targets?|controls?|"
             r"commitments?|milestones?|fristen|anforderungen|verpflichtungen|vorgaben|"
             r"kontrollen|termine|zielwerte|frister|krav|forpligtelser|kontroller)")
_ALL_MET = (r"(?:teljesult\w*|teljesitve|teljesitett\w*|betartva|betartott\w*|rendben|met|"
            r"fulfilled|complied|satisfied|achieved|kept|eingehalten|erfullt|overholdt|opfyldt|"
            r"indfriet)\b")

_CLAIMS = re.compile("|".join((
    # "nem volt SLA-sértés", "nincs eltérés", "no breach", "keine Abweichung", "ingen brud"
    r"(?:%s|\b(?:no|zero)|\bkein\w*|\bingen)\s+%s%s%s" % (_HU_NEG, _GAP % 3, _PRE, _NOUN),
    # "SLA-sértés nem történt", "eltérés egyik hónapban sem volt", "Eltérés: nincs"
    r"%s%s[\s:=|]+%s(?:%s)" % (_PRE, _NOUN, _GAP % 3, _HU_NEG),
    # "nem sértette meg", "was not breached", "wurde nicht verletzt", "blev ikke brudt"
    _VERB_BREACH,
    # "minden határidő teljesült", "all deadlines were met", "alle Fristen eingehalten"
    _ALL + _GAP % 2 + _ALL_NOUN + r"\s+" + _GAP % 2 + _ALL_MET,
    r"\b(?:met|kept|fulfilled|betartott\w*|teljesitett\w*)\s+(?:all|minden|az\s+osszes)\s+"
    + _GAP % 2 + _ALL_NOUN,
)))

# A sentence that says the conclusion cannot be drawn, or that the material does not show
# it, is the answer the prompt asks for, not a conclusion.
_HEDGE = re.compile(
    r"nem\s+allapithato|nem\s+(?:lehet|tudom|tudtam)\s+megallapitani|nem\s+latszik|"
    r"nem\s+lathato|nem\s+derul\s+ki|nem\s+igazolhato|nem\s+ellenorizheto|nem\s+dontheto\s+el|"
    r"nem\s+eldontheto|nem\s+teljes\b|hianyos|hianyzik|hianyoznak|nem\s+szerepel|"
    r"cannot\s+be|can't\s+be|can\s+not\s+be|not\s+possible\s+to|unable\s+to|do(?:es)?\s+not\s+show|"
    r"not\s+(?:shown|visible|evident|stated)|incomplete|missing|"
    r"no\s+(?:information|data|details?|evidence|indication|mention|record)\b|"
    r"nicht\s+feststellbar|nicht\s+festgestellt|lasst\s+sich\s+nicht|nicht\s+ersichtlich|"
    r"geht\s+nicht\s+hervor|unvollstandig|\bfehl(?:t|en)\b|"
    r"keine\s+(?:angaben|daten|informationen|hinweise)|"
    r"kan\s+ikke\s+(?:fastslas|afgores|ses)|fremgar\s+ikke|ses\s+ikke|ufuldstændig|mangler|"
    r"ingen\s+(?:oplysninger|data|tegn)\b")
_CONDITION = re.compile(r"^\W*(?:ha|amennyiben|if|wenn|falls|hvis)\b")
_SENTENCE = re.compile(r"[^.!?\n]+(?:[.!?]+|$)")
# A hedge holds for its own clause: "A kötbér nem szerepel a részletekben, mivel nem volt
# SLA-sértés" still concludes.
_CLAUSE = re.compile(r"[^,;()]+")


def _kind(phrase):
    for kind, stems in _KINDS.items():
        if re.search("|".join(stems), phrase):
            return kind
    if re.search(r"breach|violat|verletz|brudt|overtradt|sertett|szegt", phrase):
        return "breach"
    if re.search(r"exceed|uberschritten|unterschritten|overskredet|tul", phrase):
        return "overrun"
    if re.search(r"delay|late|kesett|versaumt|missed|verfehlt", phrase):
        return "delay"
    return "all_met"


def _claims(text):
    """(kind, start, end) of the unhedged conclusions of `text`."""
    folded = _fold(text)
    out = []
    for sentence in _SENTENCE.finditer(folded):
        if sentence.group(0).rstrip().endswith("?"):
            continue
        for clause in _CLAUSE.finditer(sentence.group(0)):
            body = clause.group(0)
            if _HEDGE.search(body) or _CONDITION.search(body):
                continue
            offset = sentence.start() + clause.start()
            for match in _CLAIMS.finditer(body):
                out.append((_kind(match.group(0)), offset + match.start(),
                            offset + match.end()))
    return out


def unsupported(answer, sources=()):
    """The negative or all-clear conclusions of `answer` (as it writes them, at most
    _MAX_PHRASES) that no text of `sources` states as the same kind of conclusion."""
    stated = {kind for text in sources for kind, _, _ in _claims(text)}
    out = []
    for kind, start, end in _claims(answer):
        if kind in stated:
            continue
        phrase = " ".join((answer or "")[start:end].split())
        if len(phrase) > _MAX_PHRASE_CHARS:
            phrase = phrase[:_MAX_PHRASE_CHARS].rsplit(" ", 1)[0] + "…"
        if phrase and phrase not in out:
            out.append(phrase)
    return out[:_MAX_PHRASES]


_NOTE = {
    "Hungarian": ("A válasz tagadó megállapítását (%s) a talált részletek nem mondják ki, és a "
                  "box nem ellenőrizte, hogy az adatok teljesek-e (minden időszak és tétel, a "
                  "határérték). Ha valami hiányzik, ez a részletekből nem állapítható meg; "
                  "teljes, ellenőrzött vizsgálathoz használja a „%s” gombot."),
    "English": ("The negative conclusion of this answer (%s) is not stated in the retrieved "
                "passages, and the box has not checked that the data is complete (every period "
                "and record, the limit). If something is missing, it cannot be established from "
                "the passages; for a complete, checked review use the '%s' button."),
    "Danish": ("Svarets negative konklusion (%s) står ikke i de fundne uddrag, og boksen har "
               "ikke kontrolleret, at dataene er fuldstændige (hver periode og post, "
               "grænseværdien). Mangler noget, kan det ikke fastslås ud fra uddragene; brug "
               "knappen '%s' for en fuldstændig, kontrolleret gennemgang."),
    "German": ("Die verneinende Feststellung dieser Antwort (%s) steht nicht in den gefundenen "
               "Textstellen, und die Box hat nicht geprüft, ob die Daten vollständig sind (jeder "
               "Zeitraum und Eintrag, der Grenzwert). Fehlt etwas, lässt sie sich aus den "
               "Textstellen nicht feststellen; für eine vollständige, geprüfte Auswertung "
               "verwenden Sie die Schaltfläche „%s“."),
}
_QUOTE = {"Hungarian": "„%s”", "German": "„%s“"}


def note(lang, phrases, button):
    """The line under an Office chat answer with unsupported negative conclusions."""
    template = _NOTE.get(lang or "", _NOTE["English"])
    quote = _QUOTE.get(lang or "", "\"%s\"")
    return template % (", ".join(quote % phrase for phrase in phrases), button)
