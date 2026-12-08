"""Organisation names an answer makes up (test 9, X32, Matrix M5-4).

Asked whom a suspicious transaction is reported to, the model named authorities
no source writes ("Nemzeti Bank Pénzügyi Nyomozati Iroda", then "Szankciós
Iroda"), although the prompt's rule (llm.NAMES_RULE) says to name one only as
the sources do. This is the deterministic check behind the rule: a run of
capitalised words ending in a word an authority's or an institution's name ends
in ("Iroda", "Hatóság", "Hivatal", "Authority", "Behörde", "Styrelsen" ...), its
Hungarian case ending aside ("Irodához"), that the allowed text (the sources,
the question, the conversation; answer_guard.allowed_text) does not hold.

A lowercase description ("az illetékes hatóság", "the competent authority") is
not a name; a single word ("Vámhivatal") is left alone, as is a name the
sources write in another case or with other spacing (compared folded).
"""
import re
import unicodedata

# The words an authority's or an institution's name ends in, folded. A word is
# one of them when it starts with it, or ends a compound in it, and the rest is
# an _ENDING (a case ending, the Danish article: "Irodához", "Styrelsen").
HEADS = (
    # Hungarian
    "iroda", "hatosag", "hivatal", "felugyelet", "birosag", "torvenyszek", "ugyeszseg",
    "igazgatosag", "foigazgatosag", "szolgalat", "kozpont", "miniszterium", "kamara",
    "bizottsag", "testulet", "intezet", "ugynokseg", "rendorseg", "kapitanysag", "egyseg",
    # English
    "office", "authority", "authorities", "agency", "bureau", "commission", "court",
    "ministry", "department", "directorate", "inspectorate", "unit", "council", "tribunal",
    # German
    "behorde", "aufsicht", "anstalt", "gericht", "ministerium", "kommission", "direktion",
    "bundesamt", "landesamt",
    # Danish
    "styrelse", "myndighed", "tilsyn", "ministeriet", "kontor", "domstol", "direktorat",
    "enhed",
)
# The endings a head takes in a name: the Hungarian cases and possessive, the
# German, English and Danish plural, genitive and article ("Irodához",
# "Hatóságnak", "Styrelsen"); "Irodaszer" is no office. Folded.
_ENDING = re.compile(
    r"^(?:s|es|e|en|n|et|ets|ens|er|erne|ernes|a|ja|je|i|t|ot|at|ak|ok|ek|hoz|hez|nak|"
    r"nek|nal|nel|ban|ben|ba|be|bol|bel|rol|rel|tol|tel|ra|re|val|vel|ig|ert|on|ul)?$")
# A compound ending in a head ("Vámhivatal", "Finanzdienstleistungsaufsicht"):
# heads of at least this many letters, after at least COMPOUND_LEAD letters.
COMPOUND_HEAD = 5
COMPOUND_LEAD = 3
# Words that join a name's capitalised words ("Adó- és Vámhivatal", "Office of ...").
CONNECTORS = {"és", "and", "of", "for", "the", "und", "für", "der", "og", "de"}
# Capitalised words that open a sentence, not a name.
ARTICLES = {"a", "az", "egy", "the", "an", "der", "die", "das", "den", "dem", "des", "ein",
            "eine", "einer", "det", "en", "et", "de"}
_WORD = re.compile(r"[^\W\d_][\w]*(?:-(?=\s))?", re.UNICODE)


def fold(text):
    """Lowercase, accents off, whitespace collapsed."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return re.sub(r"\s+", " ", text).strip()


def _ends(head, tail):
    return bool(_ENDING.match(tail)) or tail in (head[-1] + "al", head[-1] + "el")


def _head(word):
    """(head, its end in the word) of a folded word that is a form of a head
    (HEADS), or None."""
    for head in HEADS:
        if word.startswith(head) and _ends(head, word[len(head):]):
            return head, len(head)
    for head in HEADS:
        if len(head) < COMPOUND_HEAD:
            continue
        at = word.find(head, COMPOUND_LEAD)
        if at >= COMPOUND_LEAD and _ends(head, word[at + len(head):]):
            return head, at + len(head)
    return None


def _runs(text):
    """The runs of words that can be one name: capitalised words, with lowercase
    connectors between them, apart by spaces only. [[word]], each word (start,
    end, folded text, capitalised)."""
    runs, current, last_end = [], [], None
    for match in _WORD.finditer(text):
        word = match.group(0).rstrip("-")
        folded = fold(word)
        cap = word[:1].isupper()
        joined = last_end is not None and text[last_end:match.start()].strip(" -") == ""
        if not joined:
            if current:
                runs.append(current)
            current = []
        if cap and not (not current and folded in ARTICLES):
            current.append((match.start(), match.start() + len(word), folded, True))
        elif current and word in CONNECTORS:
            current.append((match.start(), match.start() + len(word), folded, False))
        else:
            if current:
                runs.append(current)
            current = []
        last_end = match.end()
    if current:
        runs.append(current)
    return runs


def _opens_sentence(text, start):
    before = text[:start].rstrip(" \t*_\"'„“(")
    return not before or before[-1] in ".!?:\n"


def names(text):
    """The organisation names of `text`: [(name as written, its folded stems)], the
    stems the name's endings of two words or more (and the compound head word
    alone), the last word cut after its head ("szankcios iroda")."""
    out = []
    for run in _runs(text or ""):
        heads = [i for i, (_, _, folded, cap) in enumerate(run) if cap and _head(folded)]
        if not heads:
            continue
        words = run[:heads[-1] + 1]
        while words and not words[0][3]:
            words = words[1:]
        # A sentence's first word ("Melden Sie ...", "Kontakt ...") opens no name
        # of three words or more.
        if len(words) >= 3 and _opens_sentence(text, words[0][0]):
            words = words[1:]
            while words and not words[0][3]:
                words = words[1:]
        # A capitalised word before the head: a lone "Hatóság" opens a sentence.
        if len(words) < 2 or not any(cap for _, _, _, cap in words[:-1]):
            continue
        start, end = words[0][0], words[-1][1]
        # A digit marks a label of the matter ("Q1-Investmentkommission"), no authority.
        if any(ch.isdigit() for ch in text[start:end]):
            continue
        # A heading in title case ("## Reporting Authority") is not a name.
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        line = text[line_start:line_end if line_end >= 0 else len(text)]
        if line.strip(" \t#*_:>-").strip() == text[start:end]:
            continue
        _, cut = _head(words[-1][2])
        folded = [w[2] for w in words[:-1]] + [words[-1][2][:cut]]
        stems = [" ".join(folded[i:]) for i in range(len(folded) - 1) if words[i][3]]
        if cut > len(_head(words[-1][2])[0]):
            stems.append(folded[-1])
        out.append((text[start:end], stems))
    return out


def _spaced(text):
    return re.sub(r"\s*-\s*|\s+", " ", fold(text))


def invented(answer, allowed):
    """The organisation names of `answer` the allowed text does not write, once each:
    no ending of two words or more of the name, nor its compound head word, is in it
    (compared folded, a hyphen as a space)."""
    held = " %s " % _spaced(allowed)
    out = []
    for name, stems in names(answer):
        if name in out or any(" %s" % _spaced(stem) in held for stem in stems):
            continue
        out.append(name)
    return out


def retry_rule(names_found):
    """The extra system rule of the second call."""
    return ("NAME CHECK: your answer named an organisation the passages do not name (%s). "
            "Do not write that name or any other name the passages do not write; say in "
            "general words which body it is (e.g. 'the competent authority') and that the "
            "passages do not name it." % ", ".join(names_found))


_NOTE = {
    "Hungarian": "A válasz olyan szervezetnevet ír, amely a forrásokban nem szerepel: %s. "
                 "A dokumentumok nem nevezik meg; ellenőrizd.",
    "English": "The answer names an organisation the sources do not name: %s. "
               "The documents do not name it; please check.",
    "Danish": "Svaret nævner en organisation, som kilderne ikke nævner: %s. "
              "Dokumenterne nævner den ikke; kontrollér venligst.",
    "German": "Die Antwort nennt eine Organisation, die in den Quellen nicht vorkommt: %s. "
              "Die Dokumente nennen sie nicht; bitte prüfen.",
}
_QUOTES = {"Hungarian": "„%s”", "German": "„%s“", "Danish": "»%s«", "English": "\u201c%s\u201d"}


def note(lang, names_found):
    lang = lang if lang in _NOTE else "English"
    return _NOTE[lang] % ", ".join(_QUOTES[lang] % n for n in names_found)
