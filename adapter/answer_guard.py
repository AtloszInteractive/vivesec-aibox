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
- replace_internal: the prompt's labels (CONTEXT, DOCUMENTS, SEARCH SCOPE ...) in the words
  of the answer's language, and in a Hungarian answer the prompt's English words it took
  over ("taskként", "relevant"), unless a source itself writes them.
- trim_cut: an answer the model stopped at its token budget ends at its last complete line
  or sentence, with a note that it was cut.
"""
import difflib
import json
import os
import re
import sys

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
    "Hungarian": "A válasz a hosszkorlát miatt itt megszakadt. Kérjen tömörebb választ, szűkítse "
                 "a kérdést, vagy futtassa feladatként.",
    "English": "The answer was cut here at the length limit. Ask for a shorter answer, narrow "
               "the question, or run it as a task.",
    "Danish": "Svaret blev afbrudt her ved længdegrænsen. Bed om et kortere svar, indsnævr "
              "spørgsmålet, eller kør det som opgave.",
    "German": "Die Antwort wurde hier an der Längengrenze abgeschnitten. Bitten Sie um eine "
              "kürzere Antwort, grenzen Sie die Frage ein oder führen Sie sie als Aufgabe aus.",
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


# The contexts the model wrote itself (a full review's per-file answers and notes, a full
# reading's notes and digests): only their verbatim quotes are a source's words.
MODEL_ORIGINS = ("review", "deep")
_QUOTE_SPAN = re.compile(r'"(.+)"')


def _quoted_spans(text):
    return "\n".join(match.group(1) for match in _QUOTE_SPAN.finditer(text or ""))


def allowed_text(question=None, contexts=None, history=None):
    """The text a foreign run may be quoted from: the question, the passages (their text
    and title; of a text the model wrote, only its quotes) and the conversation."""
    parts = [question or ""]
    for context in contexts or []:
        text = str(context.get("text") or "")
        parts.append(_quoted_spans(text) if context.get("origin") in MODEL_ORIGINS else text)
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


def is_foreign_note(text):
    """Whether `text` is a note foreign_note() wrote, in any of the answer languages."""
    return isinstance(text, str) and any(
        re.fullmatch(re.escape(note).replace("%d", r"\d+"), text)
        for note in _FOREIGN_NOTE.values())


class Marker:
    """Marks the foreign runs of the many texts of one result (a task's titles, controls,
    assumptions ...) against one allowed text, which `sources` (a callable) gives only
    once a text holds a foreign run. `count` is the number of runs marked; a text the
    result shows in two places (a step's title that is also its table's title) counts
    once, unless `each` (a table cell)."""

    def __init__(self, sources):
        self._sources = sources
        self._allowed = None
        self._seen = set()
        self.count = 0

    def __call__(self, text, each=False, counted=True):
        if not isinstance(text, str) or not _ANY.search(text):
            return text
        if self._allowed is None:
            self._allowed = self._sources() or ""
        marked, n = mark_foreign(text, self._allowed)
        if n and counted and (each or text not in self._seen):
            self.count += n
        self._seen.add(text)
        return marked


def retry_rule(lang):
    return RETRY_RULE % (lang if lang in LATIN_LANGS else "the language of the question")


# -- an answer in another of the answer languages ---------------------------------------------

LANGUAGE_RULE = (
    "LANGUAGE CHECK: an earlier draft of this answer was written in another language. Write "
    "the whole answer in %s, even where the passages are in another language; only a "
    "quotation copied verbatim from them keeps its own language.")

# A question that names a language or asks for a translation may want its answer in it.
_NAMES_LANGUAGE = re.compile(
    r"(?<![^\W\d_])(?:(?:angol|n[eé]met|d[aá]n|magyar)(?:ul|ra|\s+nyelv\w*)|ford[ií]t\w*|"
    r"english|german|danish|hungarian|translat\w*|deutsch|englisch|d[aä]nisch|ungarisch|"
    r"[uü]bersetz\w*|engelsk|tysk|dansk|ungarsk|overs[aæ]t\w*)(?![^\W\d_])",
    re.IGNORECASE)
_QUOTED = re.compile(r"„[^”\n]*”|“[^”\n]*”|\"[^\"\n]*\"|»[^«\n]*«|`[^`\n]*`")


def names_language(question):
    """Whether a question names one of the answer languages or asks for a translation."""
    return bool(_NAMES_LANGUAGE.search(question or ""))


def prose(text):
    """The running text of an answer, for its language: no tables, quotes, code or
    quotations (a source quoted in its own language)."""
    lines, fenced = [], False
    for line in (text or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(("|", ">")):
            continue
        lines.append(_QUOTED.sub(" ", line))
    return "\n".join(lines)


def language_rule(lang):
    return LANGUAGE_RULE % lang


# One of the supported Latin answer languages can still receive a sentence of another.
# Function words are useful as a compact, dictionary-independent signal; source quotations,
# code, file names, and known source wording are protected by the caller's allowed text.
_MIX_MARKERS = {
    "Hungarian": frozenset("az hogy nem van ezert most de csak".split()),
    "English": frozenset("the of and or but are were with has have because therefore now".split()),
    "German": frozenset("die das dem des und ist sind nicht mit deshalb jetzt".split()),
    "Danish": frozenset("det jeg du vi kan har ikke og derfor nu".split()),
}
_MIX_HIGH = {
    "Hungarian": frozenset("ezert most".split()),
    "English": frozenset("are were therefore now because".split()),
    "German": frozenset("jetzt deshalb".split()),
    "Danish": frozenset("derfor nu".split()),
}
_CONDITIONAL_MARKERS = {
    ("Hungarian", "English"): frozenset(("was",)),
    ("German", "English"): frozenset(("for", "that")),
}
_CONDITIONAL_HIGH = _CONDITIONAL_MARKERS
_MIXED_RULE = (
    "LANGUAGE CHECK: an earlier draft carried words or a sentence fragment of another "
    "language into its %s text (%s). Rewrite every affected sentence and table cell in %s. "
    "Keep exact quotations, citations, file names, product names and technical terms that "
    "the passages themselves write; remove orphaned bracketed fragments instead of guessing.")
_MIX_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*", re.UNICODE)
_ORPHAN_BRACKET = re.compile(r"\[\s*[,;:\-\u2013\u2014]\s*[^\]\n]{1,500}\]")


def _mix_units(text):
    """Prose sentences and table cells (not whole Markdown rows) to inspect separately."""
    fenced = False
    for line in (text or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(">"):
            continue
        cells = line.split("|") if stripped.startswith("|") else [line]
        for cell in cells:
            blank = _QUOTED.sub(" ", cell)
            for sentence in re.split(r"(?<=[.!?;])\s+", blank):
                if sentence.strip():
                    yield sentence


def _fold_mix(word):
    return (word or "").lower().translate(str.maketrans("\u00e1\u00e9\u00ed\u00f3\u00f6\u0151\u00fa\u00fc\u0171\u00f8\u00e5", "aeiooouuuoa"))


def _mix_allowed(word, allowed, unit="", at=0):
    """Whether a proper name/product term is exactly present in the allowed source text."""
    del unit, at
    source = _fold_space(allowed)
    return bool(source and _fold_space(word) in source and ("-" in word or word[:1].isupper()))


def mixed_words(text, lang, allowed=""):
    """Likely words/fragments of another answer language inside `lang` prose or a table cell."""
    if lang not in LATIN_LANGS or not text:
        return []
    found = []
    for unit in _mix_units(text):
        words = []
        for match in _MIX_WORD.finditer(unit):
            shown = match.group(0)
            words.append((shown, tuple(_fold_mix(part) for part in shown.split("-")),
                          match.start()))
        if not words:
            continue
        token_set = {token for _, parts, _ in words for token in parts}
        scores = {name: len(token_set & _MIX_MARKERS[name]) for name in LATIN_LANGS}
        own = scores[lang]
        target_letters = {
            "Hungarian": "áéíóöőúüű",
            "German": "äöüß",
            "Danish": "æøå",
            "English": "",
        }[lang]
        if any(letter in unit.lower() for letter in target_letters):
            own = max(own, 1)
        source = _fold_space(allowed)
        technical = {index for index, (shown, _, at) in enumerate(words)
                     if "-" in shown and _fold_space(shown) in source}
        changed = bool(technical)
        while changed:
            changed = False
            for index in list(technical):
                for near in (index - 1, index + 1):
                    if near < 0 or near >= len(words) or near in technical:
                        continue
                    pair = " ".join(_fold_space(item[0]) for item in
                                    words[min(index, near):max(index, near) + 1])
                    if pair in source:
                        technical.add(near)
                        changed = True
        foreign = []
        target_strong = any(part in _MIX_HIGH[lang] for _, parts, _ in words for part in parts)
        foreign_letters = {
            # Only letters unique to that answer language: ö/ü are shared by HU and DE.
            "Hungarian": "áéíóőúű",
            "German": "äß",
            "Danish": "æøå",
        }
        if target_strong:
            for shown, _, at in words:
                if shown[:1].isupper() and _mix_allowed(shown, allowed, unit, at):
                    continue
                for name, letters in foreign_letters.items():
                    if name != lang and any(letter in shown.lower() for letter in letters) and \
                            not _mix_allowed(shown, allowed, unit, at):
                        foreign.append((shown, shown.lower()))
                        break
        for name in LATIN_LANGS:
            if name == lang:
                continue
            extra = _CONDITIONAL_MARKERS.get((lang, name), ())
            hits = [(shown, token) for index, (shown, parts, at) in enumerate(words)
                    for token in parts if index not in technical and token not in _MIX_MARKERS[lang]
                    and (token in _MIX_MARKERS[name] or token in extra)
                    and not _mix_allowed(shown, allowed, unit, at)]
            strong = _CONDITIONAL_HIGH.get((lang, name), ())
            high = [(shown, token) for shown, token in hits
                    if token in _MIX_HIGH[name] or token in strong]
            # A strong foreign connective/content marker in a clearly target-language
            # sentence, or a run of two foreign function words, is a language slip. A
            # wholly foreign table cell is also caught. Isolated proper names/titles are not.
            distinct = {token for _, token in hits}
            if high and own >= 1 or len(distinct) >= 2 and (own >= 1 or len(distinct) >= 3) or \
                    scores[name] >= 3 and scores[name] >= own:
                foreign += hits
        for shown, token in foreign:
            value = shown if "-" in shown else shown.lower()
            if value not in found:
                found.append(value)
    for match in _ORPHAN_BRACKET.finditer(text or ""):
        if not (_fold_space(match.group(0)) in _fold_space(allowed)):
            found.append("[orphaned fragment]")
            break
    return found


def mixed_rule(lang, words):
    clean = [word for word in words if word != "[orphaned fragment]"]
    shown = ", ".join(clean[:8]) or "an orphaned bracketed fragment"
    return _MIXED_RULE % (lang, shown, lang)


# -- the prompt's own labels ----------------------------------------------------------------

_LABELS = ("SEARCHED FOLDERS", "SEARCH SCOPE", "SEARCH NOTES", "CURRENT REQUEST", "CONTEXT",
           "DOCUMENTS")
_LABEL_RE = "|".join(re.escape(label).replace(r"\ ", r"\s+") for label in _LABELS)
_INTERNAL = re.compile(r"\(\s*(?:the\s+)?(?:%s)\s*\)"
                       r"|(?<![\w\[\-])(?:the\s+|The\s+)?(?P<label>%s)"
                       r"(?:-(?P<suffix>[^\W\d_]+))?(?![\w\]])" % (_LABEL_RE, _LABEL_RE))

# Hungarian: a noun takes the case ending the model put after the label ("CONTEXT-ben").
# The model's ending (any vowel harmony) -> its case.
_HU_ENDINGS = {
    "ban": "ine", "ben": "ine", "ba": "ill", "be": "ill", "ból": "ela", "ből": "ela",
    "ra": "sub", "re": "sub", "ról": "del", "ről": "del", "nak": "dat", "nek": "dat",
    "hoz": "all", "hez": "all", "höz": "all", "t": "acc", "et": "acc", "ot": "acc",
    "at": "acc", "öt": "acc", "tal": "ins", "tel": "ins", "val": "ins", "vel": "ins",
    "al": "ins", "el": "ins", "ig": "ter", "ként": "ess", "on": "sup", "en": "sup",
    "ön": "sup", "beli": "beli", "bali": "beli", "ok": "pl", "ek": "pl", "ök": "pl",
    "nként": "dis", "onként": "dis", "enként": "dis", "önként": "dis", "anként": "dis",
}
_HU_CASES = {
    "back": {"ine": "ban", "ill": "ba", "ela": "ból", "sub": "ra", "del": "ról", "dat": "nak",
             "all": "hoz", "ins": "al", "ter": "ig", "ess": "ként", "sup": "on",
             "beli": "beli", "pl": "ok", "dis": "onként"},
    "front": {"ine": "ben", "ill": "be", "ela": "ből", "sub": "re", "del": "ről",
              "dat": "nek", "all": "hez", "ins": "el", "ter": "ig", "ess": "ként", "sup": "en",
              "beli": "beli", "pl": "ek", "dis": "enként"},
}
_HU_CASES["round"] = dict(_HU_CASES["front"], all="höz", sup="ön", pl="ök", dis="önként")
# noun: (vowel harmony, accusative ending)
_HU_NOUNS = {
    "talált anyag": ("back", "ot"), "keresési kör": ("round", "t"),
    "keresett mappák": ("back", "at"), "keresési megjegyzések": ("front", "et"),
    "kérdés": ("front", "t"), "feladat": ("back", "ot"), "részlet": ("front", "et"),
    "részletek": ("front", "et"), "fájl": ("back", "t"), "fájlok": ("back", "at"),
    "fájlpanel": ("front", "t"), "kategória": ("back", "t"), "kategóriák": ("back", "at"),
    "kérdések": ("front", "et"),
}
# A final a/e lengthens before an ending ("kategória" -> "kategóriánként"), not before
# -ként ("kategóriaként").
_LONG = {"a": "á", "e": "é"}


def _hu_form(noun, ending):
    """`noun` with the case of the model's `ending` ("ben" -> "talált anyagban")."""
    if not ending:
        return noun
    case = _HU_ENDINGS[ending.lower()]
    harmony, accusative = _HU_NOUNS[noun]
    if noun[-1] in _LONG and case not in ("ess", "beli"):
        stem = noun[:-1] + _LONG[noun[-1]]
        if case in ("acc", "sup", "pl"):
            return stem + {"acc": "t", "sup": "n", "pl": "k"}[case]
        if case == "dis":
            return stem + "nként"
        if case == "ins":
            return stem + _HU_CASES[harmony]["ins"].replace("a", "va").replace("e", "ve")
        return stem + _HU_CASES[harmony][case]
    if case == "acc":
        return noun + accusative
    suffix = _HU_CASES[harmony][case]
    if case == "ins":                     # the final consonant doubles: anyaggal, körrel
        return noun + (noun[-1] if noun[-1] not in "aáeéiíoóöőuúüű" else "v") + suffix
    return noun + suffix


# Each label in the words of the answer languages (Hungarian: the noun of _HU_NOUNS).
_LABEL_WORDS = {
    "CONTEXT": {"Hungarian": "talált anyag", "English": "the retrieved material",
                "Danish": "de fundne uddrag", "German": "Suchbefund"},
    "SEARCH SCOPE": {"Hungarian": "keresési kör", "English": "the search scope",
                     "Danish": "søgeområdet", "German": "Suchbereich"},
    "SEARCHED FOLDERS": {"Hungarian": "keresett mappák", "English": "the searched folders",
                         "Danish": "de gennemsøgte mapper", "German": "durchsuchte Ordner"},
    "SEARCH NOTES": {"Hungarian": "keresési megjegyzések", "English": "the search notes",
                     "Danish": "søgenoterne", "German": "Suchhinweise"},
    "CURRENT REQUEST": {"Hungarian": "kérdés", "English": "the question",
                        "Danish": "spørgsmålet", "German": "Frage"},
}
_LABEL_WORDS["DOCUMENTS"] = _LABEL_WORDS["CONTEXT"]


def _sentence_start(text, pos):
    """Whether `pos` in `text` starts a sentence, a line, a list item or a table cell."""
    before = text[:pos].rstrip(" \t")
    return not before or before[-1] in ".!?\n|" or bool(re.search(r"\n[ \t>*#-]*$", text[:pos]))


def _capital(word, text, pos):
    return word[:1].upper() + word[1:] if _sentence_start(text, pos) else word


def _internal_word(match, lang):
    word = match.group(0)
    if word.startswith("("):
        return ""
    label = " ".join(match.group("label").split())
    suffix = match.group("suffix")
    words = _LABEL_WORDS[label]
    if lang == "Hungarian":
        if suffix and suffix.lower() not in _HU_ENDINGS:
            return suffix                     # a compound: "CONTEXT-részlet" is "részlet"
        return _hu_form(words["Hungarian"], suffix)
    out = words.get(lang, words["English"])
    if word.startswith("The ") and out.startswith("the "):
        out = "The " + out[4:]
    elif word.lower().startswith("the ") and out.startswith("the "):
        out = word[:4] + out[4:]
    return out + (("-" + suffix) if suffix else "")


# Test 5 (Q1): the prompt's English words a model carried into a Hungarian sentence
# ("relevant", "searched passages", "taskként", "contents"). Only these words of our
# prompts, and an English word with a Hungarian ending; any other English word of the
# answer stays (a source may quote English).
_HU_ENDING_RE = "|".join(sorted(map(re.escape, _HU_ENDINGS), key=len, reverse=True))
# one is "on" the file panel, not "in" it (the box's own wording: "a fájlpanelen")
_PANEL_CASE = {"ban": "en", "ben": "en", "ba": "re", "be": "re", "ból": "ről", "ből": "ről"}


def _plural_form(singular, plural, match):
    """The Hungarian noun in the case of the English noun's ending, plural when the English
    one is ("questionsben" -> "kérdésekben"); "-nként" takes the singular."""
    ending = match.group("ending")
    noun = plural if match.group("plural") and _HU_ENDINGS[ending.lower()] != "dis" \
        else singular
    return _hu_form(noun, ending)


_EDGE_BEFORE = r"(?<![\w/\\.\-])"
_EDGE_AFTER = r"(?![\w/\\\-]|\.\w)"
_HU_MIXED = (
    (re.compile(_EDGE_BEFORE + r"(?:the\s+)?(?:retrieved|searched|relevant|found)\s+"
                r"passage(?P<plural>s)?" + _EDGE_AFTER, re.IGNORECASE),
     lambda m: "talált részlet" + ("ek" if m.group("plural") else "")),
    (re.compile(_EDGE_BEFORE + r"search\s+scope" + _EDGE_AFTER, re.IGNORECASE),
     lambda m: "keresési kör"),
    # test 6 (V3): "A searched fájlok" -- the prompt's participle before a Hungarian noun (a
    # word with a Hungarian letter; "The searched documents" is an English sentence, V10)
    (re.compile(_EDGE_BEFORE + r"(?:the\s+)?(?P<word>searched|retrieved)"
                r"(?=[ \t]+[^\W\d_]*[áéíóöőúüű])", re.IGNORECASE),
     lambda m: "keresett" if m.group("word").lower() == "searched" else "talált"),
    (re.compile(_EDGE_BEFORE + r"tasks?-?(?P<ending>%s)" % _HU_ENDING_RE + _EDGE_AFTER,
                re.IGNORECASE),
     lambda m: _hu_form("feladat", m.group("ending"))),
    (re.compile(_EDGE_BEFORE + r"passage(?P<plural>s)?(?:-?(?P<ending>%s))?" % _HU_ENDING_RE
                + _EDGE_AFTER, re.IGNORECASE),
     lambda m: _hu_form("részletek" if m.group("plural") else "részlet", m.group("ending"))),
    (re.compile(_EDGE_BEFORE + r"relevant" + _EDGE_AFTER, re.IGNORECASE),
     lambda m: "releváns"),
    (re.compile(_EDGE_BEFORE + r"table\s+of\s+contents" + _EDGE_AFTER, re.IGNORECASE),
     lambda m: "tartalomjegyzék"),
    (re.compile(_EDGE_BEFORE + r"contents" + _EDGE_AFTER, re.IGNORECASE),
     lambda m: "tartalom"),
    # Test 9 (X40, UC39 Q2, CP-5): the prompt's nouns with a Hungarian ending ("a file
    # panelban", "a questionben", "categories-enként"); a bare English noun stays.
    (re.compile(_EDGE_BEFORE + r"file\s+panel(?:-?(?P<ending>%s))?" % _HU_ENDING_RE
                + _EDGE_AFTER, re.IGNORECASE),
     lambda m: _hu_form("fájlpanel", _PANEL_CASE.get((m.group("ending") or "").lower(),
                                                     m.group("ending")))),
    (re.compile(_EDGE_BEFORE + r"question(?P<plural>s)?-?(?P<ending>%s)" % _HU_ENDING_RE
                + _EDGE_AFTER, re.IGNORECASE),
     lambda m: _plural_form("kérdés", "kérdések", m)),
    (re.compile(_EDGE_BEFORE + r"file(?P<plural>s)?-?(?P<ending>%s)" % _HU_ENDING_RE
                + _EDGE_AFTER, re.IGNORECASE),
     lambda m: _plural_form("fájl", "fájlok", m)),
    (re.compile(_EDGE_BEFORE + r"categor(?:y|(?P<plural>ies))-?(?P<ending>%s)" % _HU_ENDING_RE
                + _EDGE_AFTER, re.IGNORECASE),
     lambda m: _plural_form("kategória", "kategóriák", m)),
)


def _sourced_word(word, allowed):
    """Whether a source writes `word` itself (as a word, any case)."""
    return bool(allowed) and re.search(
        r"(?<!\w)%s(?!\w)" % re.escape(word), allowed, re.IGNORECASE) is not None


def replace_internal(text, lang, allowed=""):
    """(text, count): the prompt's labels (CONTEXT, DOCUMENTS, SEARCH SCOPE ...) in the words
    of the answer's language ("a CONTEXT-ben" -> "a talált anyagban"); in a Hungarian answer
    also the prompt's English words it took over ("taskként" -> "feladatként"). A label or
    word a source itself writes stays."""
    if not text:
        return text, 0
    count = 0

    def replace(match):
        nonlocal count
        label = match.group("label") or next(
            label for label in _LABELS
            if re.search(re.escape(label).replace(r"\ ", r"\s+"), match.group(0)))
        if " ".join(label.split()) in (allowed or ""):
            return match.group(0)
        count += 1
        out = _internal_word(match, lang)
        return _capital(out, match.string, match.start()) if out else out

    out = _INTERNAL.sub(replace, text) if any(
        label.split()[0] in text for label in _LABELS) else text
    if lang == "Hungarian":
        for pattern, word in _HU_MIXED:
            def mixed(match, word=word):
                nonlocal count
                if _sourced_word(match.group(0), allowed):
                    return match.group(0)
                count += 1
                return _capital(word(match), match.string, match.start())
            out = pattern.sub(mixed, out)
    out = re.sub(r"[ \t]{2,}(?=\S)", " ", out)
    return out, count


# -- English words in a Hungarian sentence ---------------------------------------------------

# Test 6 (V3): qwen4 switched into English inside Hungarian sentences ("how minősül", "a
# váltás nem occurred", "volume-növekedés"). Only common English function words and verbs
# that are no Hungarian word (not "is", "most", "has", "had", "must", "also", "per", "total"),
# written in lower case: a capitalised word is a name or a title. Test 7 (B6, Matrix AI):
# "a legtöbbször most appearing személy" -- the verbs of listing and mentioning too.
# Test 9 (X40; the tester's .50 run: "percállomány needed", "Új védelem request",
# "tartalmaz-services"): the content words a model carries over; a source may write one
# itself as a status or a term ("pending", "Request"), and then it stays.
_ENGLISH_TERMS = frozenset("""
    needed planned required requested request requests provided expected available
    pending missing approved rejected completed delivered received issued attached
    services computer question questions
    duplicate duplicates duplicated evidence necessary
""".split())
_ENGLISH_WORDS = frozenset("""
    about above across after against already although among another because been before
    being below between both but cannot could does doing done during each either every
    from happened happens how however into itself just least might neither never nothing
    occur occurred occurring occurs often otherwise rather several should since some such
    than that their them then there therefore these they this those though through thus
    until upon very was were what whatever when where whether which while who whom whose
    why will with within without would yet the and
    searched retrieved relevant increased decreased increase decrease increases decreases
    growth volume revenue qualifies considered means shows passages files folders task tasks
    appear appears appeared appearing mentioned listed including regarding according
    physically actually basically currently finally additionally especially typically
    usually generally probably mainly
    further furthermore moreover nevertheless nonetheless meanwhile whereas hence
    instead besides nearly almost exactly safely need needs based
    completely entirely partially clearly particularly
    information
""".split()) | _ENGLISH_TERMS
# Test 9 (X40): "physically" -- an English adverb no ASCII-only Hungarian word ends like.
# 41/5 (AD9, UC29 "completely hiányoznak"): "-etely", "-utely", "-irely", "-arly" too.
_ENGLISH_ADVERB = re.compile(r"[a-z]{3,}(?:ically|ously|ively|fully|ingly|ately|ently|antly"
                             r"|ally|etely|utely|irely|arly)")


def _is_english(word):
    return word in _ENGLISH_WORDS or bool(_ENGLISH_ADVERB.fullmatch(word))


def _capitalised_start(word, text, pos):
    """Test 10 (33/6, UC29 "However, ..."): a word capitalised only for standing first in
    its sentence; the English lists hold it in lower case."""
    return "-" not in word and word[:1].isupper() and word[1:].islower() and \
        _sentence_start(text, pos)


def _key(match, text):
    word = match.group(0)
    return word.lower() if _capitalised_start(word, text, match.start()) else word


_HU_LETTERS = re.compile(r"[áéíóöőúüű]", re.IGNORECASE)
# Test 8 (X6): "Jelenleg however, ..." -- a Hungarian word without an accent is a
# Hungarian neighbour too; only words no English text writes.
_HU_SHORT = frozenset("az egy és nem van nincs hogy ez ezt ezek mint vagy csak már még "
                      "ami amely azt ha sem meg itt ott volt lesz "
                      "jelenleg szerint tehát illetve viszont pedig azonban akkor ugyanakkor "
                      "mivel mert ezért emellett szintén valamint ugyanis emiatt majd hanem "
                      "aki akik amit amelyek amelyet ahol amikor ennek annak ezzel azzal ebben "
                      "abban erre arra azok ezen azon kell lehet lett vannak nincsenek minden "
                      "egyes jelen".split())
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
# A word that is part of a file name, a path, an identifier or an address is not prose.
_NOT_PROSE_EDGE = "./\\_@:#"
# Test 8 (X14): "állapota „teljesítve” [#6][#7], however a ..." -- source markers, commas
# and a quote (prose() blanks it) do not part two words of one sentence; brackets (a gloss:
# "árbevétel (revenue)") and dashes ("Sárközi Dóra — both valid") do. Test 9 (X40): nor
# does an emphasis ("A **szabály** however").
_NEIGHBOUR_GAP = re.compile(r"(?:\s|[,;:*]|\[#\d+\])*")
# Test 9 (X40, UC38 Q3): "A szabály however egyértelmű: the rule applies to ..." -- an
# English clause beside a Hungarian one; each clause is judged on its own.
_CLAUSE_GAP = re.compile(r"[,;:()\u2013\u2014]|\s-\s")


def _clause_english(line, start, end):
    """Whether the clause of `line` that holds start..end is an English one: three English
    words (_is_english or a sentence word), or two that make half of its words."""
    left = max((gap.end() for gap in _CLAUSE_GAP.finditer(line, 0, start)), default=0)
    right = _CLAUSE_GAP.search(line, end)
    clause = line[left:right.start() if right else len(line)]
    parts = [part for match in _WORD.finditer(clause) for part in match.group(0).split("-")]
    english = sum(1 for part in parts if _is_english(part) or
                  part.lower() in _ENGLISH_SENTENCE_WORDS)
    return english >= 3 or english >= 2 and 2 * english >= len(parts)


def _starts_hungarian(words):
    """Whether a Hungarian word comes before the first English one of a sentence: "A
    szabály however ..." does, an English sentence ("The control ... is actually 1488", a
    code comment "Usually, this means ...") does not."""
    for match in words:
        parts = match.group(0).split("-")
        if any(_is_english(part) for part in parts):
            return False
        if any(_hungarian(part) for part in parts):
            return True
    return False

ENGLISH_RULE = (
    "LANGUAGE CHECK: an earlier draft of this answer carried English words into its %s "
    "sentences (%s). Write every word of the answer in %s, spelt correctly; only file "
    "names, quotations copied verbatim from the passages and terms the passages themselves "
    "write in English keep their form.")


def _hungarian(word):
    return bool(_HU_LETTERS.search(word)) or word.lower() in _HU_SHORT


def _fold_space(text):
    return " ".join((text or "").lower().split())


# Test 6 (V10): a whole English sentence in a Hungarian answer ("The searched documents
# contain the following releváns details") echoing the prompt's English. Its words are
# mostly these; one a source writes (a quoted English title, a clause) is left alone.
_ENGLISH_SENTENCE_WORDS = _ENGLISH_WORDS | frozenset("""
    an of to in on at for by as are has have not no any it its our your we
    you contain contains containing following found documents document details detail
    information data answer question passage file folder there here below shown
""".split())
_ENGLISH_FUNCTION = frozenset("the of to in for with and are was were this that these "
                              "which contain contains".split())


def _english_sentence(words, source):
    """The English words of `words` (one sentence) when it is an English sentence no source
    writes: at least four words, at least half of them (and three) English ones, one a
    function word; None otherwise."""
    tokens = [part.lower() for match in words for part in match.group(0).split("-")]
    english = [token for token in tokens if token in _ENGLISH_SENTENCE_WORDS]
    if len(tokens) < 4 or len(english) < max(3, (len(tokens) + 1) // 2) or \
            not any(token in _ENGLISH_FUNCTION for token in english):
        return None
    triples = [" ".join(tokens[i:i + 3]) for i in range(len(tokens) - 2)]
    if source and 2 * sum(triple in source for triple in triples) >= len(triples):
        return None
    out = []
    for token in english:
        if token not in out:
            out.append(token)
    return out


# Test 9 (X40, Matrix M2-3): "dokumentummal, those could be feltöltve" -- an English run
# whose own words border on each other; the Hungarian word is found past them.
_BRIDGE = frozenset("be is been".split())


def _english_ish(word):
    lower = word.lower()
    return _is_english(lower) or lower in _ENGLISH_SENTENCE_WORDS or lower in _BRIDGE


def _reach(words, line, i, step):
    """The index of the Hungarian word next to words[i] in the direction `step`, past
    English words, when the gaps between them are a sentence's (_NEIGHBOUR_GAP; past an
    English word only spaces: "listája: no such column" is a label and an error message);
    else None. A word crossed is in lower case ("received IS NOT NULL és" is SQL)."""
    j, last = i + step, i
    while 0 <= j < len(words):
        a, b = (words[j], words[last]) if step < 0 else (words[last], words[j])
        gap = line[a.end():b.start()]
        if not (_NEIGHBOUR_GAP if last == i else _SPACE_GAP).fullmatch(gap):
            return None
        word = words[j].group(0)
        if _hungarian(word):
            return j
        if not word.islower() or not all(_english_ish(part) for part in word.split("-")):
            return None
        j, last = j + step, j
    return None


_SPACE_GAP = re.compile(r"[ \t]+")
MIN_LONE_HUNGARIAN = 3
# The words a Hungarian sentence carries alone (the 33rd round's scan of 8402 saved answers:
# "az ügy further processing-re", "kerül nearly", "Miért necessary"); a lone function word
# ("the", "with") is mostly a label or a name ("Stopped: the result ...", "Run as a task").
_LONE_WORDS = frozenset("""
    however therefore although because thus otherwise further furthermore moreover
    nevertheless nonetheless meanwhile whereas hence instead besides nearly almost exactly
    safely necessary need needs needed duplicate duplicates duplicated evidence
    information
""".split())


def _lone_slip(words, line, i):
    """Test 10 (33/6; .51: "szerepel, however a jegyzőkönyvben", "Egy further
    megállapítás"): words[i] with no Hungarian word (_hungarian) beside it, in a sentence of
    Hungarian words (MIN_LONE_HUNGARIAN lower-case ones, more than twice its English ones,
    no identifier: "suspected_duplicate és duplicate" lists codes), its neighbours
    lower-case words (capitalised only first in the sentence) that are no English ones, the
    gaps a sentence's (_NEIGHBOUR_GAP: never a bracket, a gloss "(favourable)", or a dash);
    only _LONE_WORDS and English adverbs."""
    lower = [match.group(0) for match in words if match.group(0).islower()]
    hungarian = sum(1 for word in lower if _hungarian(word))
    english = sum(1 for word in lower if any(_english_ish(part) for part in word.split("-")))
    if hungarian < MIN_LONE_HUNGARIAN or hungarian <= 2 * english or \
            any("_" in word for word in re.findall(r"\S+", line)):
        return False
    word = _key(words[i], line)
    if word not in _LONE_WORDS and not _ENGLISH_ADVERB.fullmatch(word):
        return False
    near = 0
    for j in (i - 1, i + 1):
        if not 0 <= j < len(words):
            continue
        a, b = min(i, j), max(i, j)
        if not _NEIGHBOUR_GAP.fullmatch(line[words[a].end():words[b].start()]):
            return False
        word = words[j].group(0)
        if not (word.islower() or _capitalised_start(word, line, words[j].start())) or \
                any(_english_ish(part) for part in word.split("-")):
            return False
        near += 1
    return near > 0


def _plain_part(parts):
    """Test 9 (X40, UC39): "tartalmaz-services" -- the other part of a word of two is a
    lower-case word of three letters or more no English list holds ("price-volume-mix" is
    an English term)."""
    return len(parts) == 2 and any(
        len(part) >= 3 and part.islower() and not _english_ish(part) for part in parts)


# The 32nd round's scan: "a questions tábla", "tábla planned oszlopának" -- an English word
# right before a noun naming a table, a column or a field is that thing's name.
_NAME_NOUN = re.compile(r"(?:tábl|táblázat|oszlop|mező|munkalap|paraméter|változó|nézet"
                        r"|cell)\w*", re.IGNORECASE)


def _named(words, line, i):
    """Whether words[i] is a name: the word next to it (after a space) is a _NAME_NOUN."""
    def noun(a, b):
        return 0 <= a < len(words) and _NAME_NOUN.fullmatch(words[a].group(0)) and \
            _SPACE_GAP.fullmatch(line[words[min(a, b)].end():words[max(a, b)].start()])
    return bool(noun(i + 1, i) or noun(i - 1, i))


def english_words(text, allowed=""):
    """The common English words (_ENGLISH_WORDS) a Hungarian answer writes in a Hungarian
    sentence: in lower case, next to a Hungarian word (or joined to one with a hyphen,
    "volume-növekedés"), outside quotes, code, quotations and file names, and not as the
    words of a source ("allowed" holds that pair of words itself). Distinct, in order."""
    if not text:
        return []
    source = _fold_space(allowed)
    source_words = " ".join(part.lower() for match in _WORD.finditer(allowed or "")
                            for part in match.group(0).split("-"))
    source_terms = set(source_words.split())
    found = []
    lines = [sentence for line in prose(text.replace("|", "\n")).split("\n")
             for sentence in re.split(r"(?<=[.!?;])\s+", line)]
    for line in lines:
        words = [m for m in _WORD.finditer(line)]
        sentence = _english_sentence(words, source_words)
        if sentence is not None:
            found += [word for word in sentence if word not in found]
            continue
        # an English sentence (an excerpt, a title) is not a Hungarian one with a slip; in
        # a sentence of both, only the English words of a Hungarian clause (X40)
        crowded = sum(1 for m in words for p in m.group(0).split("-") if _is_english(p)) >= 3
        if crowded and not _starts_hungarian(words):
            continue
        for i, match in enumerate(words):
            token = match.group(0)
            before = line[match.start() - 1:match.start()] if match.start() else ""
            after = line[match.end():match.end() + 1]
            if before and before in _NOT_PROSE_EDGE or after and after in _NOT_PROSE_EDGE \
                    and line[match.end() + 1:match.end() + 2].strip():
                continue
            parts = _key(match, line).split("-")
            hits = [p for p in parts if _is_english(p) and not (
                p in _ENGLISH_TERMS and p in source_terms)]
            if not hits:
                continue
            if crowded and _clause_english(line, match.start(), match.end()):
                continue
            if _named(words, line, i):
                continue
            if len(parts) > 1 and (any(_hungarian(p) for p in parts) or _plain_part(parts)):
                phrase = token
            else:
                neighbours = [j for j in (_reach(words, line, i, -1), _reach(words, line, i, 1))
                              if j is not None]
                if token != _key(match, line):
                    neighbours = []   # "However, **Pintér Gyula's** ..." starts English
                if not neighbours and not _lone_slip(words, line, i):
                    continue
                neighbours = neighbours or [j for j in (i - 1, i + 1) if 0 <= j < len(words)]
                pairs = [" ".join(m.group(0) for m in words[min(i, j):max(i, j) + 1])
                         for j in neighbours]
                if any(_fold_space(pair) in source for pair in pairs):
                    continue
                phrase = pairs[0]
            if source and _fold_space(phrase) in source:
                continue
            for word in hits:
                if word not in found:
                    found.append(word)
    found += [word for word in hunglish_words(text, allowed) if word not in found]
    found += [word for word in glued_words(text, allowed) if word not in found]
    return found


def english_rule(lang, words):
    return ENGLISH_RULE % (lang, ", ".join(words[:8]), lang)


# Test 9 (X32, Matrix M5-4): "requestelni" -- an English verb given a Hungarian verb suffix
# (-ol/-el/-öl + an ending: "checkolni", "updatelve", "approve-olták"). Only these stems,
# in English spelling ("csekkol", "tesztel", "fixál" are Hungarian), and only verb endings,
# so "checklista" and "cancelled" stay. A stem -> the Hungarian infinitive that replaces its
# infinitive in the answer kept ("" : no single word fits every sentence, asked again only).
_HUNGLISH_VERBS = {
    "request": "kérni", "check": "ellenőrizni", "update": "frissíteni",
    "approve": "jóváhagyni", "deploy": "telepíteni", "commit": "", "merge": "",
    "push": "", "submit": "benyújtani", "review": "átnézni", "upload": "feltölteni",
    "download": "letölteni", "delete": "törölni", "cancel": "", "confirm": "megerősíteni",
    "schedule": "ütemezni", "forward": "továbbítani", "assign": "", "escalate": "",
    "handle": "kezelni", "manage": "kezelni", "fix": "javítani", "track": "követni",
    "report": "jelenteni", "process": "feldolgozni", "save": "menteni",
    "share": "megosztani", "print": "nyomtatni", "scan": "szkennelni",
    "send": "elküldeni", "sync": "szinkronizálni", "refresh": "frissíteni",
    "reset": "", "restart": "újraindítani", "install": "telepíteni",
    "invite": "meghívni", "follow": "követni", "reject": "elutasítani", "sign": "aláírni",
    "book": "", "close": "lezárni", "call": "", "deliver": "", "order": "megrendelni",
    "notify": "értesíteni", "remind": "", "support": "támogatni", "match": "",
    "run": "futtatni",
}
# The endings of a Hungarian verb (present, past, conditional, imperative, infinitive,
# participles, the -ás/-és noun and its cases) after its -l.
_HUNGLISH_ENDINGS = (
    "ni nia nie niuk niük niük nunk nünk nod ned nom nem "
    "ja je juk jük ják jék jon jen jön junk jünk jatok jetek jál jél j d "
    "ok ek ök om em öm sz unk ünk tok tek tök nak nek "
    "t ta te tam tem tad ted tuk tük tunk tünk tátok tétek tak ták ték tál tél "
    "ott ett ött otta ette ötte va ve ván vén ó ő ók ők "
    "ás és ása ése ását ését ást ést ások ések ásra ésre ásban ésben ásról ésről ához éhez "
    "hat het ható hető hatja heti hatjuk hetjük hatnak hetnek "
    "ná né nék nák nánk nénk nám ném nátok nétek").split()


def _hunglish_stem(stem):
    # the last consonant may double ("scannelni", "committolták")
    doubled = re.escape(stem[-1]) + "?" if stem[-1] not in "aeiouy" else ""
    return re.escape(stem) + doubled


_HUNGLISH = re.compile(
    r"(?<![\w\-./\\@#])(?P<stem>%s)-?[oeö]?l(?P<ending>%s)?(?![\w\-]|\.\w)" % (
        "|".join(_hunglish_stem(stem) for stem in
                 sorted(_HUNGLISH_VERBS, key=len, reverse=True)),
        "|".join(sorted(map(re.escape, set(_HUNGLISH_ENDINGS)), key=len, reverse=True))),
    re.IGNORECASE)


def _hunglish_matches(text, allowed=""):
    """The Hungarian-suffixed English verbs of `text`'s running text: in lower case (or
    capitalised at the start of a sentence), outside quotes, code, quotations, file names
    and paths, and not a word a source writes."""
    found = []
    for line_match in re.finditer(r"[^\n]*", text or ""):
        line = line_match.group(0)
        if line.strip().startswith(">"):
            continue
        blank = _QUOTED.sub(lambda match: " " * len(match.group(0)), line)
        for match in _HUNGLISH.finditer(blank):
            word = match.group(0)
            if not word[0].islower() and not (word[1:].islower()
                                               and _sentence_start(blank, match.start())):
                continue
            if _sourced_word(word, allowed):
                continue
            found.append((line_match.start() + match.start(),
                          line_match.start() + match.end(), match))
    return found


def hunglish_words(text, allowed=""):
    """Test 9 (X32): the English verbs a Hungarian answer wrote with a Hungarian suffix
    ("requestelni", "checkolták"), as written, distinct, in order."""
    out = []
    fenced = False
    for line in (text or "").split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        for _, _, match in _hunglish_matches(line, allowed):
            word = match.group(0).lower()
            if word not in out:
                out.append(word)
    return out


def _replace_hunglish(text, allowed=""):
    """(text, count): the infinitives of _HUNGLISH_VERBS ("requestelni") replaced by the
    Hungarian infinitive, outside code; the other forms stay for the retry rule."""
    out, count, fenced = [], 0, False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
        if fenced or line.strip().startswith("```"):
            out.append(line)
            continue
        pieces, last = [], 0
        for start, end, match in _hunglish_matches(line, allowed):
            stem = match.group("stem").lower()
            stem = stem if stem in _HUNGLISH_VERBS else stem[:-1]
            word = _HUNGLISH_VERBS.get(stem)
            if (match.group("ending") or "").lower() != "ni" or not word:
                continue
            if match.group(0)[0].isupper():
                word = word[0].upper() + word[1:]
            pieces += [line[last:start], word]
            last, count = end, count + 1
        out.append("".join(pieces) + line[last:])
    return "\n".join(out), count


# Test 9 (X40): "figuredbeli eltérés" (Matrix M2-1), "fájlbase-n" (UC39), earlier
# "fájlbasedményeket", "áreffect": an English stem glued into a Hungarian word. Only these
# stems, none of which a Hungarian word holds; a stem standing first takes a Hungarian
# case ending only ("base-n", "figuredbeli"; "baseball", "figures" stay), one inside a
# word follows a Hungarian part with an accented letter ("fájlbase", "áreffect"; "database"
# stays).
_GLUED_ENDINGS = frozenset(_HU_ENDINGS) | frozenset(
    "n nál nél tól től ja je ját jét jában jében jából jéből jának jének jára jére "
    "szerű szerűen nként".split())
_GLUED = re.compile(
    r"(?<![\w\-./\\@#])(?P<pre>[^\W\d_]*?)(?P<stem>figured|figure|base|effect|weight)"
    r"(?P<post>-?[^\W\d_]*)(?![\w\-]|\.\w)", re.IGNORECASE)


def glued_words(text, allowed=""):
    """Test 9 (X40): the words of `text` in which an English stem (_GLUED) is glued to a
    Hungarian ending or word, as written, distinct, in order; not in quotes, code,
    quotations, file names and paths, not capitalised inside a sentence (a name), and not
    a word a source writes."""
    out, fenced = [], False
    for line in (text or "").split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if fenced or line.strip().startswith(">"):
            continue
        blank = _QUOTED.sub(lambda match: " " * len(match.group(0)), line)
        for match in _GLUED.finditer(blank):
            word, pre = match.group(0), match.group("pre")
            post = match.group("post").lstrip("-").lower()
            if pre and not _HU_LETTERS.search(pre) or not pre and post not in _GLUED_ENDINGS \
                    and not _HU_LETTERS.search(post):
                continue
            if not word[0].islower() and not (word[1:].islower()
                                               and _sentence_start(blank, match.start())):
                continue
            if _sourced_word(word, allowed) or word.lower() in out:
                continue
            out.append(word.lower())
    return out


# Test 8 (X14): "however" stayed in four Hungarian answers whose second call wrote it again.
# A connective with one Hungarian word in every sentence, written next to a Hungarian word,
# is replaced in the answer kept; "and", "already" stay (a Hungarian name in English text:
# "Győr and Budapest"). Test 9 (X40): the adverbs a Hungarian sentence takes as one word.
_ENGLISH_FIX = {"Hungarian": {
    "however": "azonban", "therefore": "ezért", "although": "bár", "because": "mert",
    "thus": "így", "otherwise": "egyébként", "physically": "fizikailag",
    "actually": "valójában", "basically": "alapvetően", "currently": "jelenleg",
    "additionally": "emellett", "especially": "különösen", "typically": "jellemzően",
    "usually": "általában", "generally": "általában", "probably": "valószínűleg",
    "mainly": "főként", "finally": "végül", "planned": "tervezett",
    # test 10 (33/6, CP-5 "Egy further megállapítás")
    "further": "további", "furthermore": "továbbá", "moreover": "ráadásul",
    "nevertheless": "ennek ellenére", "nonetheless": "ennek ellenére",
    "meanwhile": "eközben", "whereas": "míg", "hence": "ezért",
    # 41/5 (AD9, UC29 "completely hiányoznak")
    "completely": "teljesen", "entirely": "teljesen", "fully": "teljesen",
    "partially": "részben", "clearly": "egyértelműen", "particularly": "különösen",
    # 42/7 (AE6, UC39 chat)
    "information": "információ"}}
_SENTENCE_GAP = re.compile(r"((?<=[.!?;])\s+)")


def _fix_piece(piece, words, fixes, crowded=False):
    """(piece, count): the `words` of one sentence next to a Hungarian word, replaced; in a
    `crowded` sentence (English words beside the Hungarian ones) only in a clause of
    Hungarian words."""
    blank = _QUOTED.sub(lambda match: " " * len(match.group(0)), piece)
    tokens = list(_WORD.finditer(blank))
    out, last, count = [], 0, 0
    for i, match in enumerate(tokens):
        key = _key(match, blank)
        if key not in words or \
                piece[match.start() - 1:match.start()] in tuple(_NOT_PROSE_EDGE + "-") or \
                piece[match.end():match.end() + 1] in tuple(_NOT_PROSE_EDGE + "-"):
            continue
        if crowded and _clause_english(blank, match.start(), match.end()):
            continue
        if (key != match.group(0) or not any(
                0 <= j < len(tokens) and _hungarian(tokens[j].group(0))
                and _NEIGHBOUR_GAP.fullmatch(
                    blank[min(tokens[j].end(), match.end()):
                          max(tokens[j].start(), match.start())])
                for j in (i - 1, i + 1))) and not _lone_slip(tokens, blank, i):
            continue
        value = fixes[key]
        if key != match.group(0):
            value = value[:1].upper() + value[1:]
        out += [piece[last:match.start()], value]
        last, count = match.end(), count + 1
    return "".join(out) + piece[last:], count


def replace_english(text, lang, allowed=""):
    """(text, count): the connectives of _ENGLISH_FIX that english_words() finds in a
    sentence of a `lang` answer, replaced by their word in `lang` where they stand next to
    a word of it; quotes, quotations, code, English sentences and the words of a source
    stay as they are. In Hungarian also the infinitive of a Hungarian-suffixed English
    verb ("requestelni" -> "kérni", X32)."""
    fixes = _ENGLISH_FIX.get(lang)
    if not fixes or not text:
        return text, 0
    text, count = _replace_hunglish(text, allowed) if lang == "Hungarian" else (text, 0)
    out, fenced = [], False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
        if fenced or stripped.startswith(("```", ">")):
            out.append(line)
            continue
        pieces = _SENTENCE_GAP.split(line)
        for index in range(0, len(pieces), 2):
            words = list(_WORD.finditer(prose(pieces[index])))
            if _english_sentence(words, "") is not None:
                continue  # an English sentence goes back to the model, not word by word
            tokens = [part.lower() for m in words for part in m.group(0).split("-")]
            crowded = sum(token in _ENGLISH_SENTENCE_WORDS or _is_english(token)
                          for token in tokens) >= 3
            words = [word for word in english_words(pieces[index], allowed) if word in fixes]
            if words:
                pieces[index], fixed = _fix_piece(pieces[index], words, fixes, crowded)
                count += fixed
        out.append("".join(pieces))
    return "\n".join(out), count


# Test 9 (X40; the tester's .50 run): an English content word the second call wrote again
# ("percállomány needed", "Új védelem request", "tartalmaz-services", "ilyenek those could
# be feltöltve"). No single Hungarian word fits every sentence, so the model is asked once,
# briefly, for the Hungarian words of each, in its sentence; the box takes a reply of
# Hungarian words only (no English word, digit or mark) and puts it in place of the words
# found in the running text, never in a quote, quotation, code or a source's own words.
FIX_SYSTEM = (
    "A Hungarian text a language model wrote carries English words into Hungarian "
    "sentences. For each listed item give the Hungarian word or words that replace it in "
    "its sentence, in the grammatical form the sentence needs (a hyphenated item as a "
    "whole: \"tartalmaz-services\" -> \"szolgáltatásokat tartalmaz\"), spelt correctly. "
    "Never add or leave out anything else. Reply with one JSON object only, every listed "
    "item as a key: {\"listed item\": \"Hungarian words\"}")
MAX_FIX_WORDS = 12
_FIX_VALUE = re.compile(r"[^\W\d_]+(?:[- ][^\W\d_]+){0,5}")


def _english_spans(line, words):
    """[(start, end)] of the items of one line of running text that hold one of `words`: a
    word (a hyphenated one whole), with the English words beside it ("those could be")."""
    blank = _QUOTED.sub(lambda match: " " * len(match.group(0)), line)
    tokens = list(_WORD.finditer(blank))
    spans = []
    for i, match in enumerate(tokens):
        if not any(part in words for part in _key(match, blank).split("-")) or \
                blank[match.start() - 1:match.start()] in tuple(_NOT_PROSE_EDGE) or \
                blank[match.end():match.end() + 1] in tuple(_NOT_PROSE_EDGE) and \
                blank[match.end() + 1:match.end() + 2].strip():
            continue
        first = last = i
        while first > 0 and _english_ish(tokens[first - 1].group(0)) and \
                not blank[tokens[first - 1].end():tokens[first].start()].strip():
            first -= 1
        while last + 1 < len(tokens) and _english_ish(tokens[last + 1].group(0)) and \
                not blank[tokens[last].end():tokens[last + 1].start()].strip():
            last += 1
        span = (tokens[first].start(), tokens[last].end())
        if spans and span[0] < spans[-1][1]:
            continue
        spans.append(span)
    return spans


def _json_object(reply):
    reply = str(reply or "")
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(reply[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _fix_value(item, value):
    """The model's Hungarian words for `item` when the box may use them, else None."""
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    if not _FIX_VALUE.fullmatch(value) or value.lower() == item.lower() or \
            any(_is_english(part.lower()) or part.lower() in _ENGLISH_SENTENCE_WORDS
                and not _hungarian(part) for part in re.split(r"[- ]", value)):
        return None
    if item[:1].islower():
        value = value[:1].lower() + value[1:]
    elif item[:1].isupper():
        value = value[:1].upper() + value[1:]
    return value


def fix_english(text, lang, allowed="", ask=None):
    """(text, fixed): the English words english_words() still finds in a Hungarian answer
    replaced by the Hungarian words `ask(system, user)` (the model's JSON reply) gives for
    them in their sentence; `fixed` maps each item to its replacement. Any failure leaves
    the text as it is."""
    if lang != "Hungarian" or not text or ask is None:
        return text, {}
    words = {word for word in english_words(text, allowed) if _is_english(word)}
    if not words:
        return text, {}
    items, places, fenced = {}, [], False
    offset = 0
    for line in text.split("\n"):
        start = offset
        offset += len(line) + 1
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(">"):
            continue
        for piece in re.finditer(r"[^.!?;|]+[.!?;]?", line):
            sentence = piece.group(0)
            found = set(english_words(sentence, allowed)) & words
            if not found:
                continue
            for a, b in _english_spans(sentence, found):
                item = sentence[a:b]
                if _sourced_word(item, allowed):
                    continue
                places.append((start + piece.start() + a, start + piece.start() + b, item))
                if item not in items and len(items) < MAX_FIX_WORDS:
                    items[item] = " ".join(sentence.split())[:240]
    if not items:
        return text, {}
    user = "ITEMS:\n" + "\n".join('%d. "%s" in: "%s"' % (i, item, sentence)
                                  for i, (item, sentence) in enumerate(items.items(), 1))
    try:
        reply = ask(FIX_SYSTEM, user)
    except Exception as e:  # noqa: BLE001 -- the text stays as it is
        if type(e).__name__ == "GenerationCancelled":
            raise
        return text, {}
    answers = _json_object(reply)
    fixed = {}
    for item in items:
        value = _fix_value(item, answers.get(item))
        if value:
            fixed[item] = value
    for a, b, item in sorted(places, reverse=True):
        if item in fixed:
            value = fixed[item]
            if item[:1].islower() and _sentence_start(text, a):
                value = value[:1].upper() + value[1:]
            text = text[:a] + value + text[b:]
    return text, fixed


# -- a Hungarian answer without its accents ---------------------------------------------------

# Test 9 (X38, UC37 Q2): qwen4 wrote a whole Hungarian answer without accents ("Tuldoni lap
# kora a zaras napjan", "mindket szerzodesi feltetelnek megfelel"). Such a text has hardly
# an accented word, and many of the accentless forms of common words, which no correct
# Hungarian text writes (a source's own spelling excepted).
_HU_BARE_WORDS = frozenset(
    "es igy ugy mig tobb utan elott kozott kozul altal napjan alapjan mindket zaras "
    "datum honap eves".split())
# the accentless function words a sentence of running text writes; a column name
# ("egysegar_huf", "szamlaszam") or a list of codes does not
_HU_BARE_FUNCTION = frozenset("es igy ugy mig utan elott kozott kozul altal mindket".split())
_IDENTIFIER = re.compile(r"[^\W\d_]*\w*(?:[_.]\w+)+|\w+\(")
_HU_BARE_STEMS = (
    "szerzod", "feltetel", "teljesul", "teljesit", "kovetkez", "kulonbs", "eredmeny",
    "hatarid", "kesedel", "osszeg", "osszes", "ertek", "szaml", "tablaz", "kerdes",
    "valasz", "tetel", "erveny", "hianyz", "szukseg", "lehetos", "jovahagy", "szamit",
    "modosit", "dokumentumbol", "kotber", "fizetes", "dontes",
    "kotelez", "megallapit", "vizsgal", "rogzit")
MIN_ACCENT_WORDS = 25
MIN_BARE = 4
MIN_BARE_SHARE = 0.04
MAX_ACCENT_SHARE = 0.08

ACCENT_RULE = (
    "LANGUAGE CHECK: an earlier draft of this answer was written without the Hungarian "
    "accents ('szerzodes', 'napjan', 'mindket' instead of 'szerződés', 'napján', 'mindkét'). "
    "Write the whole answer in correct Hungarian spelling, with every accent (á, é, í, ó, ö, "
    "ő, ú, ü, ű); quotations, names and codes keep their form as the passages write them.")
_ACCENT_NOTE = ("Megjegyzés: a modell ezt a választ ékezetek nélkül írta, és az újrakérdezés "
                "sem javította ki; a tartalmát a forrásokban is ellenőrizze.")


def _bare(token):
    return token in _HU_BARE_WORDS or len(token) >= 5 and token.startswith(_HU_BARE_STEMS)


def unaccented(text, allowed=""):
    """Whether `text` (a Hungarian answer) is written without its accents: at least
    MIN_ACCENT_WORDS words outside quotes, code and quotations (table cells included),
    under MAX_ACCENT_SHARE of them with an accented letter, and at least MIN_BARE (and
    MIN_BARE_SHARE of the words) accentless forms of common accented words, three of them
    different, one a function word ("es", "igy"), that no source writes. A short answer, a
    list of codes or names, code, or an answer in another
    language is never one."""
    if not text:
        return False
    plain = _IDENTIFIER.sub(" ", prose(text).replace("|", "\n"))
    tokens = [part.lower() for match in _WORD.finditer(plain)
              for part in match.group(0).split("-") if len(part) >= 2]
    if len(tokens) < MIN_ACCENT_WORDS:
        return False
    accented = sum(1 for token in tokens if _HU_LETTERS.search(token))
    if accented > MAX_ACCENT_SHARE * len(tokens):
        return False
    source = {part.lower() for match in _WORD.finditer(allowed or "")
              for part in match.group(0).split("-")}
    bare = [token for token in tokens if token not in source and _bare(token)]
    return len(bare) >= MIN_BARE and len(set(bare)) >= 3 and \
        len(bare) >= MIN_BARE_SHARE * len(tokens) and \
        any(token in _HU_BARE_FUNCTION for token in bare)


def accent_rule():
    return ACCENT_RULE


def accent_note():
    return _ACCENT_NOTE


# Test 9 (X38, UC37 Q2): the second call wrote the answer without its accents again (the
# long prompt is the same; the rule at the end of the system prompt did not turn it). The
# model is then asked only for the accented spelling of the answer's words without an
# accent (asked for the whole text back, the real model copied most of it unchanged), and
# the box takes from its reply nothing but accents: a word changes only into the reply's
# word that differs from it in a plain vowel turned into an accented one (a -> á, o ->
# ó/ö/ő ...); every other letter, number, mark and line stays. A word whose accents depend
# on its place ("meg"/"még") is left out. A word in a quote, a quotation or code, beside a
# digit or an identifier mark, or a capitalised word inside a sentence (a name) changes
# only into a form a source writes; a word a source writes as it is (a column name:
# "allapot_a_listan") never changes.
RESTORE_SYSTEM = (
    "A language model wrote the Hungarian TEXT below without its accents. For each word of "
    "WORDS (all of them from the TEXT) give its correct Hungarian spelling with all its "
    "accents (á, é, í, ó, ö, ő, ú, ü, ű) as the TEXT uses it. Change only the accents, no "
    "other letter. Leave out a word that needs no accent, a name, a code, a word of "
    "another language, and a word whose accents depend on its place (meg/még, el/él). "
    "Reply with one JSON object only: {\"word\": \"accented word\", ...}.")
MAX_RESTORE_WORDS = 400
# Common words both without and with an accent: the box never picks one for all places.
_PLACE_ACCENT = frozenset("meg el kor kerek fel hat sor szel var tol bor kar ver irt keres "
                          "kert tart teli tor".split())
# Common words with one spelling only, the box puts their accents in itself (the real
# model left "es", "mar", "elott" out of its reply): only these exact forms.
_COMMON_ACCENTS = {
    "es": "és", "mar": "már", "elott": "előtt", "utan": "után",
    "kozott": "között", "alapjan": "alapján", "ugy": "úgy", "igy": "így", "tobb": "több",
    "kulon": "külön", "tovabbi": "további", "eseten": "esetén", "soran": "során",
    "altal": "által", "nelkul": "nélkül", "ezert": "ezért", "keresztul": "keresztül",
    "belul": "belül", "kivul": "kívül", "elso": "első", "masodik": "második",
    "utolso": "utolsó", "osszes": "összes", "osszesen": "összesen", "osszeg": "összeg",
    "datum": "dátum", "szam": "szám", "ertek": "érték", "honap": "hónap",
    "mindket": "mindkét", "szukseges": "szükséges", "szukseg": "szükség",
    "kerdes": "kérdés", "talalt": "talált", "forras": "forrás", "forrasok": "források",
    "fajl": "fájl", "tablazat": "táblázat", "kovetkeztetes": "következtetés",
    "lepes": "lépés", "allapot": "állapot", "hatarido": "határidő",
    "szerzodes": "szerződés", "feltetel": "feltétel", "feltetelek": "feltételek",
    "ketto": "kettő", "teljesul": "teljesül", "ervenyes": "érvényes",
}
_ACCENTED = {"a": "á", "e": "é", "i": "í", "o": "óöő", "u": "úüű"}
_PROTECT_EDGE = "_./\\@:#`"


def _accents_only(old, new):
    """Whether `new` is `old` with some plain vowels accented, nothing else changed."""
    if len(old) != len(new) or old == new:
        return False
    for a, b in zip(old, new):
        if a == b:
            continue
        if b.lower() not in _ACCENTED.get(a.lower(), "") or a.isupper() != b.isupper():
            return False
    return True


def _protected_spans(text):
    spans, offset, fenced = [], 0, False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            spans.append((offset, offset + len(line)))
        elif fenced:
            spans.append((offset, offset + len(line)))
        else:
            spans += [(offset + m.start(), offset + m.end()) for m in _QUOTED.finditer(line)]
        offset += len(line) + 1
    return spans


def _restore_words(text, source):
    """The answer's distinct words (lower case) without an accent that one could take: a
    plain vowel, two letters or more, not written so by a source, not _PLACE_ACCENT."""
    words = []
    for match in re.finditer(r"[^\W\d_]+", text):
        word = match.group(0).lower()
        if len(word) < 2 or not word.isascii() or not re.search(r"[aeiou]", word) or \
                word in source or word in _PLACE_ACCENT or word in words:
            continue
        words.append(word)
        if len(words) >= MAX_RESTORE_WORDS:
            break
    return words


def _cased(written, word):
    if len(written) > 1 and written.isupper():
        return word.upper()
    return (word[:1].upper() if written[:1].isupper() else word[:1].lower()) + word[1:]


def restore_accents(text, allowed="", ask=None):
    """(text, count): a Hungarian `text` written without its accents with the accents the
    model's reply to `ask(system, user)` gives its words, and the accents of
    _COMMON_ACCENTS's words the reply leaves out (see above); `count` words changed. On a
    failed call only the latter change."""
    if not text or ask is None:
        return text, 0
    # test 10 (33/6): a column name's parts ("konyvelt_tetel_db") are no source spelling
    source = {match.group(0).lower() for match in re.finditer(
        r"[^\W\d_]+", _IDENTIFIER.sub(" ", allowed or ""))}
    words = _restore_words(text, source)
    if not words:
        return text, 0
    try:
        reply = ask(RESTORE_SYSTEM, "TEXT:\n%s\n\nWORDS:\n%s" % (
            text, json.dumps(words, ensure_ascii=False)))
    except Exception as e:  # noqa: BLE001 -- the common words only
        if type(e).__name__ == "GenerationCancelled":
            raise
        reply = ""
    wanted = set(words)
    accented = {str(key).strip().lower(): value.strip()
                for key, value in _json_object(reply).items()
                if isinstance(value, str) and str(key).strip().lower() in wanted}
    protected = _protected_spans(text)
    changes = []
    for match in re.finditer(r"[^\W\d_]+", text):
        written = match.group(0)
        if written.lower() in source:
            continue
        word = next((word for word in (_cased(written, value) for value in (
            accented.get(written.lower()), _COMMON_ACCENTS.get(written.lower())) if value)
            if _accents_only(written, word)), None)
        if word is None:
            continue
        before = text[match.start() - 1:match.start()]
        after = text[match.end():match.end() + 1]
        guarded = (before and (before in _PROTECT_EDGE or before.isdigit())) or \
            (after and (after.isdigit() or after in _PROTECT_EDGE
                        and text[match.end() + 1:match.end() + 2].strip())) or \
            any(a <= match.start() < b for a, b in protected) or \
            written[:1].isupper() and not _sentence_start(text, match.start())
        if guarded and word.lower() not in source:
            continue
        changes.append((match.start(), match.end(), word))
    for start, end, word in reversed(changes):
        text = text[:start] + word + text[end:]
    return text, len(changes)


# -- garbled sentences -------------------------------------------------------------------------

# Test 10 (33/6; UC38 "ki van töltve nélkülözve", "érdemes mielőtt intéznie", CP-5 "Egy
# further megállapítás"): qwen4 now and then breaks a Hungarian sentence while it corrects
# itself mid-sentence; no word list finds that. The model reads the answer's prose sentences
# once more (temperature 0, a short JSON reply: ~1 s when all are correct, 3-6 s with
# fixes) and gives back only the broken ones. The box takes a corrected sentence only when
# it keeps every source marker, number, quote, code, name and identifier, its final mark and
# most of its words, adds no English word, and (when the dictionary can tell) no word the
# dictionary rejects; anything else keeps the sentence as the model wrote it.
SMOOTH_SYSTEM = (
    "You proofread Hungarian sentences a language model wrote. Most are correct. A few may "
    "be ungrammatical or make no sense: a wrong or missing word, a wrongly formed word (a "
    "wrong conjugation, ending or compound), a broken construction, a word of another "
    "language, a word mixing an English stem with a Hungarian ending (\"observationlódik\"), "
    "a garbled phrase, a phrase that repeats itself or trails off in repeated punctuation "
    "(\"közvetít,,,,\"), a wrong conjunction (\"hol\" where \"holott\" is meant). "
    "A text addresses its reader one way throughout: when most of its sentences use the "
    "formal address (\"Önök\", \"tekintsék\"), a sentence in the informal one "
    "(\"tekintsétek\", \"nektek\") is wrong, and the other way round. For each such sentence "
    "give the corrected "
    "sentence with the smallest change that makes it correct, natural Hungarian with the "
    "meaning the writer intended. Keep every number, date, code, name, file name, quoted "
    "text and [#n] marker exactly as written; never add or leave out information. Leave a "
    "correct sentence out, also one you would only word differently. Reply with one JSON "
    "object only: {\"fixes\": [{\"n\": sentence number, \"text\": \"corrected sentence\"}]}, "
    "an empty list when every sentence is correct.")
SMOOTH_DICTIONARY = (
    "DICTIONARY CHECK: the dictionary does not know these words: %s. Such a word is most "
    "often misspelt, wrongly formed or made up: give its sentence back with the correct, "
    "existing Hungarian word (or the words it was meant to be) in its place. Leave it only "
    "when it is a name or a correct, existing term.")
MAX_SMOOTH_SENTENCES = 60
MIN_SMOOTH_WORDS = 4
MIN_SMOOTH_SIMILARITY = 0.5
SMOOTH_LENGTH = (0.6, 1.5)
SMOOTH_TIMEOUT = 60
SMOOTH_PREDICT = 1200
SMOOTH_BUDGET = 30


def smooth_budget():
    """ADAPTER_SMOOTH_BUDGET: seconds the smoothing call may take, its wait for the GPU
    included (35/5: 46-139 s on a busy GPU); one that does not fit leaves the text as the
    guards made it. Unset or invalid: SMOOTH_BUDGET (logged)."""
    raw = (os.environ.get("ADAPTER_SMOOTH_BUDGET") or "").strip()
    if not raw:
        return SMOOTH_BUDGET
    try:
        value = int(raw)
    except ValueError:
        value = None
    if value is None or not 5 <= value <= 600:
        sys.stderr.write("[adapter] ADAPTER_SMOOTH_BUDGET=%r is not 5-600 seconds: %d\n"
                         % (raw, SMOOTH_BUDGET))
        return SMOOTH_BUDGET
    return value


def smooth_on():
    """ADAPTER_SMOOTH: on (unset) or off; an unknown value turns it off (the answer is
    then left as the model wrote it)."""
    return (os.environ.get("ADAPTER_SMOOTH") or "on").strip().lower() == "on"


_SMOOTH_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ„\"(*])")
_SMOOTH_PREFIX = re.compile(r"\s*(?:[-*+•]\s+|\d+[.)]\s+)?(?:\*\*[^*\n]+\*\*:?\s*)?")
_SOURCE_MARK = re.compile(r"\[#\d+\]")
_CAPS = re.compile(r"(?<![^\W\d_])[^\W\d_a-záéíóöőúüű]{2,}(?![^\W\d_])")


def _smooth_sentences(text):
    """(start, end, sentence) of the prose sentences of `text` worth a reading: no table,
    quotation, code, heading, rule or note line; MIN_SMOOTH_WORDS words or more, one of them
    with a Hungarian accent."""
    found, offset, fenced = [], 0, False
    for line in text.split("\n"):
        start = offset
        offset += len(line) + 1
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not stripped or stripped.startswith(("|", ">", "#", "---", "_")):
            continue
        head = _SMOOTH_PREFIX.match(line).end()
        body = line[head:]
        position = 0
        for part in _SMOOTH_SPLIT.split(body):
            at = body.index(part, position)
            position = at + len(part)
            sentence = part.strip()
            if len(sentence.split()) < MIN_SMOOTH_WORDS or not _HU_LETTERS.search(sentence):
                continue
            a = start + head + at + (len(part) - len(part.lstrip()))
            found.append((a, a + len(sentence), sentence))
    return found


def _kept(sentence):
    """What a corrected sentence must keep of the one the model wrote."""
    old = sentence
    words = old.split()
    return (sorted(_SOURCE_MARK.findall(old)), sorted(re.findall(r"\d+", old)),
            sorted(_QUOTED.findall(old)), sorted(_IDENTIFIER.findall(old)),
            sorted(_CAPS.findall(old)),
            sorted(w.strip(".,;:!?()[]") for w in words[1:] if w[:1].isupper()),
            tuple(old.count(mark) for mark in ("**", "`", "\"", "„", "”", "(", ")")),
            old[-1:] if old[-1:] in ".!?:;" else "")


def _smooth_ok(old, new, allowed=""):
    if not isinstance(new, str):
        return False
    new = new.strip()
    if not new or new == old or "\n" in new or \
            not SMOOTH_LENGTH[0] <= len(new) / max(1, len(old)) <= SMOOTH_LENGTH[1]:
        return False
    if _kept(old) != _kept(new):
        return False
    if difflib.SequenceMatcher(None, old.split(), new.split()).ratio() < \
            MIN_SMOOTH_SIMILARITY:
        return False
    return not set(english_words(new, allowed)) - set(english_words(old, allowed))


def smooth_texts(texts, lang, allowed="", ask=None, unknown=None, doubtful=()):
    """(texts, count): the broken prose sentences of Hungarian `texts` replaced by the
    corrections the model's reply to `ask(system, user)` gives (see above); `unknown(words)`
    -> the words the dictionary rejects, or None when it cannot tell; `doubtful`: the words
    the dictionary rejected and the spelling check could not correct, named beside their
    sentences. A text written without its accents is left to restore_accents(). Any
    failure keeps the texts."""
    texts = list(texts)
    if lang != "Hungarian" or ask is None:
        return texts, 0
    places = []
    for index, text in enumerate(texts):
        if not text or unaccented(text, allowed):
            continue
        for start, end, sentence in _smooth_sentences(text):
            if len(places) < MAX_SMOOTH_SENTENCES:
                places.append((index, start, end, sentence))
    if not places:
        return texts, 0
    # 34/6 (.52: "időknóták", "börtönkapcsolattartó"): a made-up word the spelling check
    # could not mend in one word; the sentence around it can be.
    # A note beside the sentence was not enough (.52 M4-3 "literó": no fix); a block of its
    # own after the sentences is.
    doubtful = {w for w in doubtful or () if isinstance(w, str) and w}
    marked = ["%s (sentence %d)" % (word, n) for n, place in enumerate(places, 1)
              for word in dict.fromkeys(_WORD.findall(place[3])) if word in doubtful]
    user = "SENTENCES:\n" + "\n".join("%d. %s" % (n, place[3])
                                      for n, place in enumerate(places, 1))
    if marked:
        user += "\n\n" + SMOOTH_DICTIONARY % "; ".join(marked)
    try:
        reply = ask(SMOOTH_SYSTEM, user)
    except Exception as e:  # noqa: BLE001 -- the texts stay as they are
        if type(e).__name__ == "GenerationCancelled" or getattr(e, "code", None) == \
                "cancelled":
            raise
        return texts, 0
    fixes = _json_object(reply).get("fixes")
    chosen = {}
    for item in fixes if isinstance(fixes, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            n = int(item.get("n"))
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(places) and n not in chosen and \
                _smooth_ok(places[n - 1][3], item.get("text"), allowed):
            chosen[n] = item["text"].strip()
    if chosen and unknown is not None:
        added = {n: [w for w in _WORD.findall(new) if w.lower() not in
                     {v.lower() for v in _WORD.findall(places[n - 1][3])}]
                 for n, new in chosen.items()}
        rejected = unknown(sorted({w for words in added.values() for w in words}))
        if rejected:
            chosen = {n: new for n, new in chosen.items()
                      if not set(added[n]) & set(rejected)}
    for n in sorted(chosen, key=lambda n: places[n - 1][1], reverse=True):
        index, start, end, _ = places[n - 1]
        texts[index] = texts[index][:start] + chosen[n] + texts[index][end:]
    return texts, len(chosen)


def smooth(text, lang, allowed="", ask=None, unknown=None, doubtful=()):
    """(text, count) of one text (smooth_texts)."""
    out, count = smooth_texts([text], lang, allowed, ask, unknown, doubtful)
    return out[0], count


# -- a conclusion against its own table --------------------------------------------------------

# Test 9 (X38, UC37 Q2): the table said neither condition was met, the closing sentence
# "mindket szerzodesi feltetelnek megfelel". Read from the answer itself: a table column of
# verdicts (its header names a verdict, or each cell does), every row the same way, and a
# sentence of the running text that says the opposite about all of them.
_VERDICT_HEADER = re.compile(
    r"teljes[uü]l|teljes[ií]t|megfelel|st[aá]tusz|[aá]llapot|eredm[eé]ny|[eé]rt[eé]kel[eé]s|"
    r"rendben|ok\?", re.IGNORECASE)
_VERDICT_WORD = re.compile(r"teljes[uü]l|teljes[ií]t|megfelel", re.IGNORECASE)
_NEGATIVE_CELL = re.compile(r"(?:nem|nincs|hi[aá]nyzik|hi[aá]nyos)(?![^\W\d_])|[❌✗✘×]",
                            re.IGNORECASE)
_POSITIVE_CELL = re.compile(r"(?:igen|teljes[uü]l|teljes[ií]ti?|megfelel|rendben|ok)"
                            r"(?![^\W\d_])|[✅✓✔]", re.IGNORECASE)
_ALL_CLAIM = re.compile(r"(?<![^\W\d_])(?:mindk[eé]t|minden|mindegyik|valamennyi|[oö]sszes)"
                        r"(?![^\W\d_])", re.IGNORECASE)
_NONE_CLAIM = re.compile(r"(?<![^\W\d_])egyik\w*(?![^\W\d_]).*(?<![^\W\d_])sem(?![^\W\d_])",
                         re.IGNORECASE)
_NEGATION = re.compile(r"(?<![^\W\d_])(?:nem|sem|nincs|hi[aá]ny\w*)(?![^\W\d_])",
                       re.IGNORECASE)

CONSISTENCY_RULE = (
    "CONSISTENCY CHECK: in an earlier draft the conclusion (\"%s\") said the opposite of its "
    "own table, whose rows all say the conditions are %s. Draw every conclusion from the "
    "rows of the table and the passages, and say plainly which conditions are met and which "
    "are not.")
_CONTRADICTION_NOTE = ("Megjegyzés: a válasz összegző mondata („%s”) ellentmond a saját "
                       "táblázatának (annak minden sora szerint a feltételek %s); a "
                       "táblázat sorait a forrásokban is ellenőrizze.")


def _verdict(cell):
    cell = cell.strip(" \t*_`").lstrip("\ufe0f")
    if _NEGATIVE_CELL.match(cell):
        return False
    if _POSITIVE_CELL.match(cell):
        return True
    return None


def _table_verdicts(text):
    """The verdicts of each verdict column of the markdown tables of `text`: a list of
    True (all its rows met) / False (none met)."""
    out, rows = [], []
    for line in (text or "").split("\n") + [""]:
        if line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
                rows.append(cells)
            continue
        if len(rows) >= 3:
            header, body = rows[0], rows[1:]
            for column, name in enumerate(header):
                cells = [row[column] for row in body if column < len(row)]
                if len(cells) != len(body):
                    continue
                verdicts = [_verdict(cell) for cell in cells]
                if None in verdicts or not (_VERDICT_HEADER.search(name) or all(
                        _VERDICT_WORD.search(cell) for cell in cells)):
                    continue
                if all(verdicts) or not any(verdicts):
                    out.append(verdicts[0])
        rows = []
    return out


def contradiction(text):
    """(sentence, met) when a sentence of the running text of a Hungarian answer says the
    opposite about all the conditions of what a verdict column of its own table says
    about every row (`met`: what the table says); None otherwise."""
    verdicts = set(_table_verdicts(text))
    if len(verdicts) != 1:
        return None
    met = verdicts.pop()
    for line in prose(text).split("\n"):
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if not _VERDICT_WORD.search(sentence):
                continue
            says_all = _ALL_CLAIM.search(sentence) and not _NEGATION.search(sentence)
            says_none = _NONE_CLAIM.search(sentence)
            if (not met and says_all) or (met and says_none):
                return sentence.strip(" *_"), met
    return None


def consistency_rule(found):
    sentence, met = found
    return CONSISTENCY_RULE % (sentence[:200], "met" if met else "not met")


def contradiction_note(found):
    sentence, met = found
    return _CONTRADICTION_NOTE % (sentence[:200], "teljesülnek" if met else "nem teljesülnek")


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


# -- a degenerate run -------------------------------------------------------------------------

# 42/7 (AE18, the .59 chat: "... nem árajánlat jellegű tartalmat közvetít,,,,,,,"): a run of
# three or more of the same mark (one mark is kept, a full stop at the end of a line), and a
# group of one to four words the model wrote three times or more in a row (once is kept).
_MARK_RUN = re.compile(r"[ \t]*([,;:])(?:[ \t]*\1){2,}")
# a list may name one value a few times ("magas, magas, magas"): with commas only a long run
_WORD_LOOP = re.compile(r"(?<![\w-])([^\W\d_]{2,}(?:[ \t]+[^\W\d_]{2,}){0,3})"
                        r"(?:(?:[ \t]+\1(?![\w-])){2,}|(?:[ \t]*,[ \t]*\1(?![\w-])){5,})",
                        re.IGNORECASE)


def _collapse_line(line):
    count = 0

    def mark(match):
        nonlocal count
        count += 1
        rest = match.string[match.end():]
        return "." if not rest.strip() else match.group(1) + ("" if rest[:1].isspace() else " ")

    def loop(match):
        nonlocal count
        count += 1
        return match.group(1)

    parts, last = [], 0
    for match in _QUOTED.finditer(line):
        parts += [line[last:match.start()], match.group(0)]
        last = match.end()
    parts.append(line[last:])
    out = []
    for index, part in enumerate(parts):
        if index % 2 == 0:
            part = _WORD_LOOP.sub(loop, _MARK_RUN.sub(mark, part))
        out.append(part)
    return "".join(out), count


def collapse_degenerate(text):
    """(text, count): the degenerate runs above collapsed in the running text of an answer
    or a report (any language); code, quotations, quotes and table rows stay as written."""
    if not text:
        return text, 0
    out, fenced, total = [], False, 0
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            out.append(line)
            continue
        if fenced or stripped.startswith(("|", ">")):
            out.append(line)
            continue
        line, count = _collapse_line(line)
        total += count
        out.append(line)
    return "\n".join(out), total
