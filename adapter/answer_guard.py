"""Checks of the text a model writes for the user, after it is written (stdlib).

The answer languages of the box (Hungarian, English, Danish, German) are written in the Latin
alphabet. A model may still slip a word of another writing system into the answer (Chinese
characters in the middle of a Hungarian sentence), copy the prompt's own labels ("CONTEXT")
into it, or stop at its token budget in the middle of a sentence. The functions here find
and mend these without touching what the sources say:

- foreign_runs / mark_foreign: the runs of a foreign writing system (CJK, Cyrillic, Arabic,
  ...) that the sources (the retrieved passages, the question, the earlier answers) do not
  hold; a verbatim quotation of a source written in that script is never touched. The
  caller asks the model once more with RETRY_RULE, and marks what is still left with
  MARK ("[…]") and a note, so the answer never pretends to say something it does not.
- replace_internal: the prompt's labels (CONTEXT, DOCUMENTS) in the words of the answer's
  language, unless a source itself writes them.
- trim_cut: an answer the model stopped at its token budget ends at its last complete line
  or sentence, with a note that it was cut.
"""
import re

LATIN_LANGS = ("Hungarian", "English", "Danish", "German")

# Writing systems none of the answer languages uses. Greek is left out on purpose: its
# letters are symbols in business and technical text (Δ, Σ, α, Ω).
_FOREIGN = (
    "\u0400-\u052f"            # Cyrillic
    "\u0530-\u058f"            # Armenian
    "\u0590-\u05ff"            # Hebrew
    "\u0600-\u06ff\u0750-\u077f"  # Arabic
    "\u0900-\u0dff"            # Indic scripts
    "\u0e00-\u0eff"            # Thai, Lao
    "\u10a0-\u10ff"            # Georgian
    "\u1100-\u11ff"            # Hangul Jamo
    "\u2e80-\u2fdf"            # CJK radicals
    "\u3000-\u303f"            # CJK punctuation
    "\u3040-\u30ff"            # Hiragana, Katakana
    "\u3100-\u31ff"            # Bopomofo, Hangul compatibility, Katakana extension
    "\u3400-\u4dbf"            # CJK extension A
    "\u4e00-\u9fff"            # CJK unified ideographs
    "\ua960-\ua97f\uac00-\ud7ff"  # Hangul
    "\uf900-\ufaff"            # CJK compatibility ideographs
    "\ufe30-\ufe4f"            # CJK compatibility forms
    "\uff00-\uffef"            # fullwidth and halfwidth forms
)
_CHAR = "[%s]" % _FOREIGN
# One run: foreign characters, with the spaces and punctuation between them.
FOREIGN_RUN = re.compile(r"%s+(?:[ \t,.;:!?()\-]+%s+)*" % (_CHAR, _CHAR))
_ANY = re.compile(_CHAR)

MARK = "[…]"

RETRY_RULE = (
    "LANGUAGE CHECK: an earlier draft of this answer mixed in words of another writing "
    "system. Write the whole answer in %s only, in the Latin alphabet. Never write Chinese, "
    "Japanese, Korean, Cyrillic or any other script, not even a single character or word; "
    "only a quotation copied verbatim from the source passages keeps its own script.")

_FOREIGN_NOTE = {
    "Hungarian": "Megjegyzés: a válaszból %d, nem a válasz nyelvén írt részt kihagytam "
                 "(jele: […]).",
    "English": "Note: %d part(s) of the answer written in another script were left out "
               "(marked […]).",
    "Danish": "Bemærk: %d del(e) af svaret skrevet i en anden skrift er udeladt "
              "(markeret […]).",
    "German": "Hinweis: %d Teil(e) der Antwort in einer anderen Schrift wurden ausgelassen "
              "(markiert mit […]).",
}

_CUT_NOTE = {
    "Hungarian": "A válasz a hosszkorlát miatt itt megszakadt. Kérj tömörebb választ, szűkítsd "
                 "a kérdést, vagy futtasd feladatként.",
    "English": "The answer was cut here at the length limit. Ask for a shorter answer, narrow "
               "the question, or run it as a task.",
    "Danish": "Svaret blev afbrudt her ved længdegrænsen. Bed om et kortere svar, indsnævr "
              "spørgsmålet, eller kør det som opgave.",
    "German": "Die Antwort wurde hier an der Längengrenze abgeschnitten. Bitte um eine kürzere "
              "Antwort, grenze die Frage ein oder führe sie als Aufgabe aus.",
}


def _lang(lang):
    return lang if lang in LATIN_LANGS else "English"


# A question about another language or writing system may want its words in the answer.
_ASKS_SCRIPT = re.compile(
    r"\b(?:k[ií]nai|jap[aá]n|koreai|orosz|ukr[aá]n|bolg[aá]r|szerb|arab|h[eé]ber|thai|hindi"
    r"|cirill|chinese|mandarin|cantonese|japanese|korean|russian|ukrainian|bulgarian|serbian"
    r"|arabic|hebrew|cyrillic|kanji|hanzi|kinesisk|japansk|koreansk|russisk|chinesisch"
    r"|japanisch|koreanisch|russisch|kyrillisch|kyrillisk|arabisk|hebr[aä]isk)",
    re.IGNORECASE)


def checked(lang, question=""):
    """Whether an answer in `lang` is held to the Latin alphabet: one of the answer
    languages (or none given), a question without a foreign script that does not ask
    about another language or script."""
    if lang and lang not in LATIN_LANGS:
        return False
    return not _ANY.search(question or "") and not _ASKS_SCRIPT.search(question or "")


def allowed_text(question=None, contexts=None, history=None):
    """The text a foreign run may be quoted from: the question, the passages (their text
    and title) and the conversation."""
    parts = [question or ""]
    for context in contexts or []:
        parts.append(str(context.get("text") or ""))
        parts.append(str(context.get("title") or ""))
        parts.append(str(context.get("source_path") or ""))
    for turn in history or []:
        parts.append(str(turn.get("content") or ""))
    return "\n".join(parts)


def _sourced(run, allowed):
    words = [word for word in re.split(r"[ \t,.;:!?()\-]+", run) if word]
    return bool(allowed) and all(word in allowed for word in words)


def foreign_runs(text, allowed=""):
    """The runs of a foreign writing system in `text` that `allowed` does not hold."""
    if not text or not _ANY.search(text):
        return []
    return [match for match in FOREIGN_RUN.finditer(text)
            if not _sourced(match.group(0), allowed)]


def has_foreign(text, allowed=""):
    return bool(foreign_runs(text, allowed))


def mark_foreign(text, allowed=""):
    """(text, count): every unsourced foreign run replaced by MARK, the spacing mended."""
    runs = foreign_runs(text, allowed)
    if not runs:
        return text, 0
    out, last = [], 0
    for match in runs:
        before = text[last:match.start()]
        out.append(before)
        lead = "" if not before or before[-1] in " \t\n|(" else " "
        after = text[match.end():match.end() + 1]
        tail = "" if not after or after in " \t\n|).,;:!?" else " "
        out.append(lead + MARK + tail)
        last = match.end()
    out.append(text[last:])
    marked = "".join(out)
    marked = re.sub(r"(?:%s[ \t]*){2,}" % re.escape(MARK), MARK + " ", marked)
    marked = re.sub(r"[ \t]{2,}(?=\S)", " ", marked)
    return marked, len(runs)


def foreign_note(lang, count):
    return _FOREIGN_NOTE[_lang(lang)] % count


def retry_rule(lang):
    return RETRY_RULE % (lang if lang in LATIN_LANGS else "the language of the question")


# -- the prompt's own labels ----------------------------------------------------------------

_INTERNAL = re.compile(r"\(\s*(?:the\s+)?(?:CONTEXT|DOCUMENTS)\s*\)"
                       r"|(?<![\w\[\-])(?:the\s+|The\s+)?(?:CONTEXT|DOCUMENTS)"
                       r"(?:-(?P<suffix>[^\W\d_]+))?(?![\w\]])")
# Hungarian: the noun takes the case ending the model put after the label ("CONTEXT-ben").
_HU_NOUN = "talált anyag"
_HU_ENDINGS = {
    "ban": "ban", "ben": "ban", "ból": "ból", "ből": "ból", "ra": "ra", "re": "ra",
    "ról": "ról", "ről": "ról", "nak": "nak", "nek": "nak", "hoz": "hoz", "hez": "hoz",
    "höz": "hoz", "t": "ot", "et": "ot", "ot": "ot", "at": "ot", "öt": "ot", "tal": "gal",
    "tel": "gal", "val": "gal", "vel": "gal", "al": "gal", "el": "gal", "ig": "ig",
    "ba": "ba", "be": "ba", "on": "on", "en": "on", "ön": "on", "beli": "beli",
    "bali": "beli", "ként": "ként",
}
_PLAIN = {"English": "the retrieved material", "Danish": "de fundne uddrag",
          "German": "Suchbefund"}


def _internal_word(match, lang):
    word = match.group(0)
    if word.startswith("("):
        return ""
    suffix = match.group("suffix")
    if lang == "Hungarian":
        if suffix and suffix.lower() not in _HU_ENDINGS:
            return suffix                     # a compound: "CONTEXT-részlet" is "részlet"
        return _HU_NOUN + (_HU_ENDINGS[suffix.lower()] if suffix else "")
    out = _PLAIN.get(lang, _PLAIN["English"])
    if word.startswith("The ") and out.startswith("the "):
        out = "The " + out[4:]
    return out + (("-" + suffix) if suffix else "")


def replace_internal(text, lang, allowed=""):
    """(text, count): the prompt's labels CONTEXT and DOCUMENTS in the words of the
    answer's language ("a CONTEXT-ben" -> "a talált anyagban"); a label a source itself
    writes stays."""
    if not text or ("CONTEXT" not in text and "DOCUMENTS" not in text):
        return text, 0
    count = 0

    def replace(match):
        nonlocal count
        label = "CONTEXT" if "CONTEXT" in match.group(0) else "DOCUMENTS"
        if label in (allowed or ""):
            return match.group(0)
        count += 1
        return _internal_word(match, lang)

    out = _INTERNAL.sub(replace, text)
    out = re.sub(r"(^|[.!?]\s+|\n[ \t>*#-]*|\|\s*)(talált anyag|the retrieved material|de fundne "
                 r"uddrag|Suchbefund)", lambda m: m.group(1) + m.group(2)[:1].upper() +
                 m.group(2)[1:], out)
    out = re.sub(r"[ \t]{2,}(?=\S)", " ", out)
    return out, count


# -- an answer cut at its token budget -------------------------------------------------------

_END = re.compile(r"[.!?…:;)\]|*_`\"'»”]$")


def trim_cut(text, lang):
    """The answer of a model stopped at its token budget: back to its last complete line
    (or sentence of the last line), then the note that it was cut."""
    body = (text or "").rstrip()
    if body and not _END.search(body):
        cut = body.rfind("\n")
        last = body[cut + 1:]
        sentence = max(last.rfind(". "), last.rfind("! "), last.rfind("? "))
        if sentence > 0 and not last.lstrip().startswith("|"):
            body = body[:cut + 1] + last[:sentence + 1]
        elif cut > 0:
            body = body[:cut].rstrip()
    if body.count("```") % 2:
        body += "\n```"
    note = "_%s_" % _CUT_NOTE[_lang(lang)]
    return (body + "\n\n" + note) if body else note
