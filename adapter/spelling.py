"""Spelling guard of the answers (tests 6-7, V4/W8/B6; stdlib).

The generation model (qwen4 Q4_K_M) writes 5-7 misspelt or made-up Hungarian words per 1000
("költséexport", "ellenőrizzi", "mennyiségcökkenés"), whatever the sampling. After the
answer is written:

1. words_of(): the words of its running text. Left out: tables, quotes, quotations, code,
   links, file names and paths, numbers and codes and the endings written to them
   ("UC03-ban"), all-capital abbreviations, words with an inner capital, capitalised
   words inside a sentence (names), short words, and every word the question, the sources
   or the conversation write (names, terms, the sources' own spelling).
2. The rag_service's Hunspell (POST /spell; the box's own word list adds correct compounds
   the dictionary lacks) returns the ones its dictionary rejects, with suggestions; a word
   an English dictionary takes is left to the English guard (answer_guard.english_words).
   foreign_words() hands the English guard what the dictionaries tell (test 8, X6): in a
   Hungarian answer two or more adjacent words only the English dictionary takes
   ("available details") and any word only the German one takes ("suchen"); a single
   English term ("timeout") stays.
3. ADAPTER_SPELLCHECK=mark only logs and labels them. fix asks the model once, briefly:
   only those words, each with its sentence and Hunspell's suggestions, for a JSON
   word -> correction. The box replaces a word only with a single word close to it that
   Hunspell accepts, and only in the running text where it was found; numbers, quotes,
   source text, file names and [#n] never change. A word the model leaves as it is (or
   gives no usable correction for) takes the dictionary's only suggestion that differs
   from it in its accents alone ("teljesülné" -> "teljesülne", test 8, X16).

Any failure (no hunspell, rag_service down, a time-out, an unusable reply) leaves the text
as it is: the guard never blocks an answer. A text with many unknown words is taken for
one in another language and left alone.
"""
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request

MODES = ("off", "mark", "fix")
DEFAULT_MODE = "off"
LANG_CODES = {"Hungarian": "hu", "German": "de", "Danish": "da",
              "hu": "hu", "de": "de", "da": "da"}
LANG_NAMES = {"hu": "Hungarian", "de": "German", "da": "Danish"}
RAG_TIMEOUT = 5
MODEL_TIMEOUT = 90
NUM_PREDICT = 400
# The correction is no writing: the same words get the same answer (measured: at 0.2 one
# run wrote "keltető" for "eltető", another "eltérő").
SAMPLING = {"temperature": 0}
MAX_WORDS = 500
MAX_FIX = 12
MAX_SUGGESTIONS = 8
# More unknown words than this share of the checked ones (and than MIN_UNKNOWN_SKIP): not a
# text of this language.
MAX_UNKNOWN_SHARE = 0.2
MIN_UNKNOWN_SKIP = 8
MIN_LETTERS = 3
# A case ending or suffix written with a hyphen after a code, a name or a number ("SLA-nak",
# "UC03-ban"): no word of its own (typo_count.py of the V4 measurement, extended).
SUFFIXES = frozenset("""ban ben ba be ból ből ra re ról ről nak nek hoz hez höz tól től nál
    nél val vel al el tal tel kal kel ig ként on en ön os es as ös ja je jei jai ját jét ához
    éhez ának ének ában ében ából éből ára ére áról éről ánál énél ától étől ával ével beli
    ek ok ak ök et ot at öt eket okat akat öket jában jében jából jéből jára jére jának jének
    ját jét jával jével ért ig nként""".split())

WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_SINGLE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_PAIR = re.compile(r"[^\W\d_]+ [^\W\d_]+")
# Quotes, inline code, links and addresses, citations: never running text.
_SKIP_SPANS = re.compile(
    r"„[^”\n]*”|“[^”\n]*”|\"[^\"\n]*\"|»[^«\n]*«|`[^`\n]*`|\[[^\]\n]*\]\([^)\n]*\)|"
    r"https?://\S+|www\.\S+|\S+@\S+\.\w+|\[#\d+\]")
# A word next to one of these is part of a file name, a path, an identifier or an address.
_NOT_PROSE_EDGE = "./\\_@:#"
_LINE_START = re.compile(r"^\s*(?:#+\s*|>\s*|[-*+•]\s+|\d+[.)]\s+|\*\*|__)*")
_SENTENCE_END = re.compile(r"[.!?…]\s*[\"'”»)*_]*\s*$")

# 35/4 (34/6, "Javasolom"): verb forms hu_HU takes (it lets the stem keep its vowel) but
# the language writes without it: "javasol" -> "javaslom", "érez" -> "érzem", "elemez" ->
# "elemzi". Only forms with no other reading; the replacement keeps the initial case.
WRONG_FORMS = {"hu": {
    "javasolom": "javaslom", "javasolod": "javaslod", "javasolok": "javaslok",
    "érezem": "érzem", "érezed": "érzed", "érezi": "érzi",
    "megérezem": "megérzem", "megérezed": "megérzed", "megérezi": "megérzi",
    "elemezem": "elemzem", "elemezed": "elemzed", "elemezi": "elemzi",
}}
# 47/2 (AG7, UC04 "lazasodása" -> "lázasodása"): stems of words hu_HU lacks whose one
# accent-only suggestion is another word; their forms are not given to the dictionary.
KNOWN_STEMS = {"hu": ("lazasod",)}


def _known(code, word):
    return word.lower().startswith(KNOWN_STEMS.get(code) or ())
# The languages whose rag_service check names the 6-3 rule's hyphenated spellings.
HYPHEN_LANGS = ("hu",)


def _cased(word, value):
    return (value[0].upper() if word[0].isupper() else value[0]) + value[1:]

SYSTEM = (
    "You check the spelling of single words of a %s text a language model wrote. A "
    "dictionary does not know the listed words, and most of them are the model's "
    "misspellings or made-up words. For each one: if it is misspelt or no real word, give "
    "the correctly spelt %s word the writer meant in that sentence, in the same grammatical "
    "form (the same ending, number and person); the dictionary's suggestions may help, but "
    "choose by the sentence. Keep a word unchanged only when it is correct exactly as "
    "written (a valid compound, a name, a technical term, an abbreviation or a foreign "
    "term). Never give a word of another meaning, never add or leave out words. Reply with "
    "one JSON object only, every listed word as a key: {\"listed word\": \"correct word\"}")

_STATE = threading.local()


def mode():
    value = (os.environ.get("ADAPTER_SPELLCHECK") or DEFAULT_MODE).strip().lower()
    return value if value in MODES else "off"


def lang_code(lang):
    return LANG_CODES.get(lang or "")


def reset():
    _STATE.last = None


def last():
    """What the last check of this thread did ({"seconds", "unknown", "fixed", ...}), or
    None; service.py puts it beside the turn timings."""
    return getattr(_STATE, "last", None)


# -- the words of the running text -----------------------------------------------------------

def _source_words(allowed):
    words = set()
    for match in WORD.finditer(allowed or ""):
        token = match.group(0).lower()
        words.add(token)
        words.update(token.split("-"))
    return words


# Test 10 (33/6, UC39: "Konyvelt", "szamlazas" in an accented answer): a source's column
# name ("konyvelt_tetel_db"), file name or code is no spelling of its words; a word the
# answer lifts from it into its running text still takes its accents.
_IDENTIFIER = re.compile(r"[^\W\d_]*\w*(?:[_.]\w+)+|\w+\(")


def _prose_words(allowed):
    return _source_words(_IDENTIFIER.sub(" ", allowed or ""))


def _sentence_start(line, pos):
    before = line[:pos]
    head = _LINE_START.match(before)
    if head and head.end() == len(before):
        return True
    rest = before.rstrip(" *_\"'„“(")
    return not rest or bool(_SENTENCE_END.search(rest)) or rest.endswith("|")


# Test 9 (X40, Matrix M1-4): "| Honap | ..." -- the header row of a table is the model's own
# words (the cells below are the sources' values, and stay unchecked).
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _table_header(line, following):
    return line.strip().startswith("|") and bool(_TABLE_RULE.match(following or ""))


# Test 10 (Z8, UC04 "9HV-IP200-eshetet"): what follows a hyphen after a code or a number is
# its ending ("UC03-ban", "IP200-asokat", "10-szeresére", "3-adik"), not a word; a longer
# run no chain of endings makes is a word the model glued there, and is checked.
_ENDING_CHAIN = re.compile(
    r"(?:[aáeéoóöő]?s|[aeoö]?dik|sz[eo]r(?:[aeo]s)?|beli|féle|i)?"
    r"(?:[aáeéoóöőuúüű]?(?:k|t|n|ban|ben|ba|be|ból|ből|ra|re|ról|ről|nak|nek|hoz|hez|höz|"
    r"tól|től|nál|nél|val|vel|al|el|ig|ként|ja|je|jai|jei|ai|ei|i|a|e|á|é))*")
_MIN_GLUED_WORD = 5


def _glued_ending(part):
    part = part.lower()
    return part in SUFFIXES or len(part) < _MIN_GLUED_WORD or bool(_ENDING_CHAIN.fullmatch(part))


def _prose_slash(masked, start, end):
    """Test 9 (X40, Matrix M5-3): "KYC/szamlaversempontból" -- one slash between two words
    ("és/vagy", "KYC/számla") is running text; a path, an address or a file name has
    more marks."""
    chunk_start = start
    while chunk_start > 0 and not masked[chunk_start - 1].isspace():
        chunk_start -= 1
    chunk_end = end
    while chunk_end < len(masked) and not masked[chunk_end].isspace():
        chunk_end += 1
    chunk = masked[chunk_start:chunk_end].strip(".,;:!?()»”„“\"'*")
    return chunk.count("/") == 1 and bool(re.fullmatch(
        r"[^\W\d_]+(?:-[^\W\d_]+)*/[^\W\d_]+(?:-[^\W\d_]+)*", chunk))


# 44/5 (AF7, .60 chat UC29 "10:20-kor Rozgitette", UC15 "Ténylegénybült"): a capitalised
# word inside a sentence is mostly a name and stays unchecked; a long one with a past
# tense verb's ending is the model's garbled verb, and is checked.
_VERB_TAIL = re.compile(r"(?:[aeoö]tt[ae]?|[eöo]tt|ült|ülte|ulta|ulte)$")
VERB_LETTERS = 8


def _verb_like(part):
    return len(part) >= VERB_LETTERS and part[1:].islower() and \
        bool(_VERB_TAIL.search(part.lower()))


def tokens(text, allowed=""):
    """[(start, end, word)] of the words of `text`'s running text that the guard checks
    (see the module doc), in order; a hyphenated word gives its parts."""
    return _tokens(text, _source_words(allowed))


def accent_tokens(text, allowed=""):
    """Test 10 (33/6): [(start, end, word)] of the words without an accent that only their
    accents may change (check_texts: the dictionary's one accent-only suggestion, no model
    call): the words of the table cells, and the words a source writes only inside an
    identifier ("konyvelt" of "konyvelt_tetel_db"); tokens() leaves both out."""
    checked = {(start, end) for start, end, _ in tokens(text, allowed)}
    return [(start, end, word) for start, end, word in
            _tokens(text, _prose_words(allowed), cells=True)
            if (start, end) not in checked and word.isascii() and re.search("[aeiou]", word)]


def _tokens(text, known, cells=False):
    out, offset, fenced = [], 0, False
    lines = (text or "").split("\n")
    for index, line in enumerate(lines):
        start_of_line = offset
        offset += len(line) + 1
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced or stripped.startswith(">") or stripped.startswith("|") and not cells and \
                not _table_header(line, lines[index + 1] if index + 1 < len(lines) else ""):
            continue
        masked = _SKIP_SPANS.sub(lambda m: " " * len(m.group(0)), line)
        for match in WORD.finditer(masked):
            token = match.group(0)
            before = masked[match.start() - 1:match.start()] if match.start() else ""
            after = masked[match.end():match.end() + 1]
            slash = _prose_slash(masked, match.start(), match.end()) \
                if "/" in (before, after) else False
            if before and (before in _NOT_PROSE_EDGE and not (before == "/" and slash)
                           or before.isdigit()) or \
                    after and (after.isdigit() or after in _NOT_PROSE_EDGE
                               and not (after == "/" and slash)
                               and masked[match.end() + 1:match.end() + 2].strip()):
                continue
            if before == "-" and match.start() > 1 and not line[match.start() - 2].isspace() \
                    and _glued_ending(token.split("-")[0]):
                continue  # an ending written to a code, a number or a quote: "UC03-ban", "„X”-ből"
            if token.lower() in known:
                continue
            position = match.start()
            for i, part in enumerate(token.split("-")):
                end = position + len(part)
                if i and part.lower() in SUFFIXES:
                    position = end + 1
                    continue  # "SLA-nak", "Excel-táblá-ban"
                if len(part) >= MIN_LETTERS and not part.isupper() and \
                        not any(c.isupper() for c in part[1:]) and \
                        part.lower() not in known and \
                        (not part[0].isupper() or position == match.start()
                         and (_sentence_start(line, position) or cells and
                              masked[:position].rstrip().endswith("|")
                              or _verb_like(part))):
                    out.append((start_of_line + position, start_of_line + end, part))
                position = end + 1
    return out


def words_of(text, allowed=""):
    return list(dict.fromkeys(word for _, _, word in tokens(text, allowed)))


# -- rag_service ------------------------------------------------------------------------------

class Unavailable(Exception):
    pass


def _rag_call(code, words, accept=(), hyphen=False):
    url = os.environ.get("RAG_URL", "http://127.0.0.1:8090").rstrip("/") + "/spell"
    body = {"lang": code, "words": list(words)}
    if accept:
        body["accept"] = list(accept)
    if hyphen:
        body["hyphen"] = True
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("RAG_API_KEY", "")
    if key:
        headers["X-API-Key"] = key
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=RAG_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Unavailable("rag_service /spell: %s" % e)
    if not isinstance(data, dict) or not data.get("available"):
        raise Unavailable("rag_service /spell: %s" % ((data or {}).get("reason")
                                                       if isinstance(data, dict) else data))
    if not isinstance(data.get("unknown"), dict):
        raise Unavailable("rag_service /spell: no unknown words in the reply")
    return data


def _rag_spell(code, words, accept=(), hyphen=False):
    data = _rag_call(code, words, accept, hyphen)
    unknown = {word: [s for s in (suggestions or []) if isinstance(s, str)]
               for word, suggestions in data["unknown"].items() if word in words}
    if not hyphen:
        return unknown
    splits = data.get("hyphen") if isinstance(data.get("hyphen"), dict) else {}
    return unknown, {word: [s for s in found if isinstance(s, str) and "-" in s
                            and s.replace("-", "", 1) == word]
                     for word, found in splits.items()
                     if word in unknown and isinstance(found, list)}


# -- words of another language -----------------------------------------------------------------

# Test 8 (X6, Matrix AI): "KÁR-2026-4117 – available details", "consumption record",
# "suchen" in Hungarian answers. The English guard (answer_guard.english_words) knows only
# common English function words; any other English word the Hungarian dictionary rejects
# and the English one takes was nobody's. One such word is mostly a term or an abbreviation
# ("timeout", "ref.", "max."); two side by side are a switch into English ("further
# processing", "shortly expiring": ~30 in 577 saved Hungarian qwen4 answers, every one a
# real switch). A German word no English dictionary takes is none of these.
FOREIGN_ACCEPT = {"hu": ("en", "de")}


def foreign_words(text, lang, allowed=""):
    """The words of another language in `text`'s running text (lang "hu" only, and only
    with the guard on): two or more side by side, in lower case, that the Hungarian
    dictionary rejects and the English one takes, and a German word no English dictionary
    takes. Words the question, the sources or the conversation write are no prose (see
    tokens()). [] when nothing is found or the rag_service cannot tell."""
    code = lang_code(lang)
    if mode() == "off" or code not in FOREIGN_ACCEPT or not text:
        return []
    found = [(start, end, word) for start, end, word in tokens(text, allowed)
             if word[0].islower()]
    words = list(dict.fromkeys(word for _, _, word in found))[:MAX_WORDS]
    if not words:
        return []
    try:
        data = _rag_call(code, words, accept=FOREIGN_ACCEPT[code])
    except Unavailable as e:
        sys.stderr.write("[adapter] spelling: foreign words not checked: %s\n" % e)
        return []
    foreign = data.get("foreign")
    if not isinstance(foreign, dict) or not foreign:
        return []
    if len(foreign) + len(data["unknown"]) > max(MIN_UNKNOWN_SKIP,
                                                 MAX_UNKNOWN_SHARE * len(words)):
        return []  # a text in another language: the language guard's
    out, run = [], []

    def close():
        if len(run) >= 2:
            out.extend(word for _, _, word in run if word not in out)
    for start, end, word in found:
        other = foreign.get(word)
        if other == "de" and word not in out:
            out.append(word)
        if other == "en" and (not run or not text[run[-1][1]:start].strip()):
            run.append((start, end, word))
            continue
        close()
        run = [(start, end, word)] if other == "en" else []
    close()
    return out


# -- the correction -----------------------------------------------------------------------------

def _distance(a, b):
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _sentence(text, start, end, limit=220):
    left = max(text.rfind("\n", 0, start), *(text.rfind(mark, 0, start) for mark in ".!?"))
    right = len(text)
    for mark in ".!?\n":
        found = text.find(mark, end)
        if found >= 0:
            right = min(right, found + 1)
    sentence = " ".join(text[left + 1:right].split())
    if len(sentence) > limit:
        at = sentence.find(text[start:end])
        begin = max(0, at - limit // 2)
        sentence = "…" + sentence[begin:begin + limit] + "…"
    return sentence


def prompt(code, unknown, contexts, hyphens=None, near=None, foreign=()):
    lines = ["WORDS:"]
    for i, word in enumerate(unknown, 1):
        suggestions = ", ".join(unknown[word][:MAX_SUGGESTIONS]) or "-"
        line = '%d. "%s" in: "%s" (dictionary suggestions: %s)' % (
            i, word, contexts.get(word, ""), suggestions)
        if (near or {}).get(word):
            # 41/5: a real word one letter off the sources' term
            line = '%d. "%s" in: "%s" (the dictionary knows this word, but the request or ' \
                'a source writes "%s": give that when the sentence means it, else keep the ' \
                'word)' % (i, word, contexts.get(word, ""), near[word])
        if (hyphens or {}).get(word):
            # 35/4: the 6-3 rule; the box takes only one of these spellings
            line += (" (a compound of three or more members and more than six syllables: "
                     "if it is spelt right otherwise, write it with a hyphen at its main "
                     "boundary, one of: %s)" % ", ".join(hyphens[word]))
        if word.lower() in (FOREIGN_SLIPS.get(code) or ()):
            line += (" (a word of another language, no term: give the %s word it means "
                     "in that sentence)" % LANG_NAMES[code])
        elif word in (foreign or ()):
            # 42/7 (AE17): "hazır", "observationlódik", "observable"
            line += (" (a word of another language, or an English stem with a %s ending: "
                     "give the %s word it means in that sentence, in the same form; keep it "
                     "only when it is a term %s texts write as it is)"
                     % (LANG_NAMES[code], LANG_NAMES[code], LANG_NAMES[code]))
        lines.append(line)
    return SYSTEM % (LANG_NAMES[code], LANG_NAMES[code]), "\n".join(lines)


def _json_object(reply):
    if isinstance(reply, dict):
        reply = reply.get("content")
    reply = str(reply or "")
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(reply[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _dropped(word, value):
    """Test 9 (X40; the tester's .50 run: "ténylebb" for "ténylegesebb"): letters the model
    left out of a longer word: the word is `value` without one to four of its letters."""
    if len(word) < 5 or not 0 < len(value) - len(word) <= 4:
        return False
    letters = iter(value.lower())
    return all(c in letters for c in word.lower())


def _candidate(word, value, suggestions=(), hyphenated=()):
    """The model's correction of `word` when the box may use it, else None: one word, not
    the same, close to it (at most a fifth of its letters, at least two, changed; or the
    word with letters it left out; or, for a word of seven letters or more, three changes
    to one of the dictionary's suggestions: "rejltség" -> "rejtettség"), written with the
    word's initial case. Only a hyphen added is taken when it is one of `hyphenated`, the
    6-3 rule's spellings of the word (35/4)."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if _PAIR.fullmatch(value) and len(word) >= _MIN_GLUED_WORD:
        # Test 10 (Z8): "javintézkedések" -> "javító intézkedések": two words, judged as
        # one; the dictionary then has to take both
        joined = value.replace(" ", "")
        if joined.lower() != word.lower() and _candidate(word, joined, suggestions) is None:
            return None
        return (value[0].upper() if word[0].isupper() else value[0].lower()) + value[1:]
    if not _SINGLE.fullmatch(value) or value == word:
        return None
    value = (value[0].upper() if word[0].isupper() else value[0].lower()) + value[1:]
    if value.replace("-", "").lower() == word.replace("-", "").lower():
        if value in hyphenated:
            return value
        return None  # only a hyphen added or dropped: a matter of style, not a misspelling
    if value == word:
        return None
    distance = _distance(word.lower(), value.lower())
    if _verb_like(word) and word[0].isupper():
        # 44/5: a garbled verb's accents ("Rozgitette" -> "Rögzítette") are not its slip
        distance = min(distance, _distance(_unaccented(word.lower()),
                                           _unaccented(value.lower())))
    if distance > max(2, len(word) // 5) and not _dropped(word, value) and not (
            len(word) >= 7 and distance <= 3 and
            value.lower() in {s.lower() for s in suggestions or () if isinstance(s, str)}):
        return None
    return value


def _accent_only(word, suggestions):
    """Test 8 (X16): "teljesülné" kept by the model as it was. The dictionary's one
    suggestion that differs from the word in its accents only ("teljesülne"), when there
    is exactly one, else None."""
    folded = _unaccented(word.lower())
    found = {s for s in suggestions or () if isinstance(s, str) and s != word
             and len(s) == len(word) and _unaccented(s.lower()) == folded}
    return _candidate(word, found.pop()) if len(found) == 1 else None


def _dictionary_fix(word, suggestions):
    """41/5 (AD9, UC04 "Elterési", "Összoglaló"): the dictionary's certain correction of a
    word the model gave no correction for (no reply, a failed call, a word past MAX_FIX):
    its one accent-only suggestion ("Elterési" -> "Eltérési"; a word without any accent
    went through _accent_restore and its guards), or its only suggestion when that is the
    word with the letters it left out ("Összoglaló" -> "Összefoglaló")."""
    value = None if word.isascii() else _accent_only(word, suggestions)
    if value:
        return value
    found = [s for s in suggestions or () if isinstance(s, str)]
    if len(found) == 1 and len(word) >= _MIN_GLUED_WORD and " " not in found[0] and \
            _dropped(word, found[0]):
        return _candidate(word, found[0])
    return None


def _unaccented(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))


def _accent_restore(word, suggestions, preferred=()):
    """Test 10 (33/6; UC39 "szamlazas", UC04 "Eleresi"): the dictionary's one suggestion
    for a word written without any accent that differs from it in its accents alone
    ("számlázás"; "ertek" has two: "érték", "értek"), in the word's initial case, else
    None. No distance limit: only accents change. 41/5 (AD9, demo 01 "Felelos": "Felelős",
    "Felélős", "Félélős"): of several, the one `preferred` (the sources' words, lower case)
    holds, when it holds only one."""
    if not word.isascii():
        return None
    folded = word.lower()
    found = {s for s in suggestions or () if isinstance(s, str) and s.lower() != folded
             and len(s) == len(word) and _unaccented(s.lower()) == folded}
    if len({s.lower() for s in found}) > 1:
        found = {s for s in found if s.lower() in preferred}
    if len({s.lower() for s in found}) != 1:
        return None
    value = found.pop()
    return (value[0].upper() if word[0].isupper() else value[0].lower()) + value[1:]


# The scan of 8403 saved answers (33/6): a German or Danish word quoted in a table
# ("Sensor justiert", "begge") and a source's stem with a Hungarian ending ("lotokra" of
# "lot") had one accent-only suggestion too ("justiért", "lótokra").
RESTORE_FOREIGN = ("en", "de", "da")
MIN_SOURCE_STEM = 3
MAX_ENDING = 4


def _restorable(code, restored, allowed):
    """`restored` without the words another answer language's dictionary takes and the
    words that are a word a source writes without an accent with an ending of at most
    MAX_ENDING letters."""
    stems = {word for word in _prose_words(allowed)
             if word.isascii() and len(word) >= MIN_SOURCE_STEM}
    kept = {word: value for word, value in restored.items()
            if not any(word.lower()[:size] in stems
                       for size in range(max(MIN_SOURCE_STEM, len(word) - MAX_ENDING),
                                         len(word)))}
    if not kept:
        return {}
    rejected = _rag_spell(code, list(kept), accept=RESTORE_FOREIGN)
    return {word: value for word, value in kept.items() if word in rejected}


# 41/5 (AD9, UC04 "Elérésmátrix" for the request's "eltérésmátrix"): a long word the
# dictionary takes as a compound of its own, one letter off a term the request or a source
# writes, the difference in its first part (an ending differs at the end: "kifizetése").
# Another real word may be meant ("felszámolás" / "elszámolás"): never replaced by the box,
# only named to the correction call beside the term; the model decides.
NEAR_MIN_LETTERS = 9
NEAR_HEAD_SHARE = 0.6
MAX_NEAR = 4


def _near_terms(words, allowed):
    """{word: the term it is one letter off} of the `words` (the dictionary takes them),
    each with one such term of `allowed` (the term with its ending cut off when it has one
    and the word has not)."""
    long_words = [word for word in words if len(word) >= NEAR_MIN_LETTERS and "-" not in word]
    if not long_words:
        return {}
    stems = {}
    for term in _prose_words(allowed):
        if len(term) < NEAR_MIN_LETTERS or "-" in term:
            continue
        for cut in range(NEAR_MIN_LETTERS - 1, len(term) + 1):
            if cut == len(term) or _glued_ending(term[cut:]):
                stems.setdefault(term[cut - 3:cut], set()).add(term[:cut])
    found = {}
    for word in long_words:
        folded = word.lower()
        near = set()
        for stem in stems.get(folded[-3:], ()):
            if abs(len(stem) - len(folded)) > 1 or stem == folded or \
                    _distance(folded, stem) != 1:
                continue
            first = next((i for i, (a, b) in enumerate(zip(folded, stem)) if a != b),
                         min(len(folded), len(stem)))
            if first < NEAR_HEAD_SHARE * len(folded):
                near.add(stem)
        if len(near) == 1:
            found[word] = _cased(word, near.pop())
        if len(found) >= MAX_NEAR:
            break
    return found


def _replace(texts, spans, fixes):
    out = []
    for text, found in zip(texts, spans):
        for start, end, word in sorted(found, reverse=True):
            if word in fixes:
                text = text[:start] + fixes[word] + text[end:]
        out.append(text)
    return out


def _articles(texts, values):
    """44/5 (AF7, "az accessories" -> "az kiegészítők"): the article before a translated
    word by the translation's first letter."""
    for value in dict.fromkeys(values):
        pattern = re.compile(r"(?<![\w-])([Aa])z? (?=%s(?![\w-]))" % re.escape(value))
        article = "z " if value[:1].upper() in _VOWEL_CODE else " "
        texts = [pattern.sub(lambda m: m.group(1) + article, text) if text else text
                 for text in texts]
    return texts


# Test 10 (Z8, Matrix M1-4): "2026-ban.decemberre" -- a full stop glued between a number's
# ending and a lower-case word ends no sentence: it goes; "2026.decemberre" -- a year's
# full stop before its month takes the space after it.
_HU_MONTHS = ("január|február|március|április|május|június|július|augusztus|szeptember|"
              "október|november|december")
_GLUED_STOP = re.compile(
    r"(?<![\w./\\-])(\d{1,4}-([^\W\d_]{1,5}))\.([a-záéíóöőúüű]{3,})(?![\w.@/\\])"
    r"|(?<![\w./\\-])((?:19|20)\d\d)\.((?:%s)[^\W\d_]*)(?![\w.@/\\])" % _HU_MONTHS)
_EXTENSIONS = frozenset("""doc docx xls xlsx xlsm csv txt pdf ppt pptx md json xml html htm
    odt ods rtf eml msg zip png jpg jpeg""".split())


def _glued_stops(texts, fix):
    """(texts, {as written: as corrected}) of _GLUED_STOP; `fix` False leaves the texts."""
    found = {}

    def one(match):
        if match.group(1):
            if match.group(2).lower() not in SUFFIXES or match.group(3) in _EXTENSIONS:
                return match.group(0)
            value = "%s %s" % (match.group(1), match.group(3))
        else:
            value = "%s. %s" % (match.group(4), match.group(5))
        found[match.group(0)] = value
        return value if fix else match.group(0)
    return [_GLUED_STOP.sub(one, text) if text else text for text in texts], found


# 39/4 (AB7, Matrix M1-4: "Megjegyzés:.decemberben"): a full stop right after a colon, a
# semicolon or a comma that follows a word, before a word: a stray mark; it goes, and
# the word after the first mark takes a space. An ellipsis (":...") stays.
_STACKED_MARK = re.compile(r"(?<=[^\W\d_])([:;,])\.(?!\.)[ \t]*(?=[^\W\d_])")


def _stacked_marks(texts, fix):
    """(texts, {as written: as corrected}) of _STACKED_MARK; `fix` False leaves the
    texts."""
    found = {}

    def one(match):
        found[match.group(0)] = match.group(1) + " "
        return match.group(1) + " " if fix else match.group(0)
    return [_STACKED_MARK.sub(one, text) if text else text for text in texts], found


# 39/4 (AB7, Matrix M5-4: "4 950 000 Ft/oszlallag"): a word after a number's unit and a
# slash ("Ft/…", "kg/…", "%/…") that the dictionary rejects and the correction could not
# fix is no unit anyone writes: "/word" goes, the amount stays.
_UNIT_TAIL = r"(?<=\d)(\s?(?:[^\W\d_]{1,4}|%%))/(%s)(?![\w/-])"


def _unit_tails(texts, words):
    """(texts, {as written: as corrected}) without the `words` written after a number's
    unit and a slash."""
    words = [word for word in words or () if word]
    if not words:
        return texts, {}
    pattern = re.compile(_UNIT_TAIL % "|".join(map(re.escape, words)))
    found = {}

    def one(match):
        found[match.group(0)] = match.group(1)
        return match.group(1)
    return [pattern.sub(one, text) if text else text for text in texts], found


# 40/5 (AC8): fixes the box makes itself, without the model, outside quotes, code and
# links. A glued compound the correction call kept (CP-5 "javintézkedések"), every form
# of it by its stem; an English noun hyphenated to a Hungarian word (UC14
# "consistency-ellenőrzés": each dictionary takes its own part).
GLUED_STEMS = {"hu": {"javintézked": "javító intézked"}}
ENGLISH_STEMS = {"hu": {"consistency": "konzisztencia", "completeness": "teljesség",
                        "compliance": "megfelelőség", "plausibility": "hihetőség"}}
# 42/7 (AE8, the .59 run): the model's own misformed words, by the stem every form of them
# starts with; the dictionary rejects them but suggests no word meant ("Elérségi adatok",
# demo 01's signature: "Elértségi") or takes them ("addicionálisan", UC04 chat: a word no
# Hungarian text writes). A form a source writes stays.
WRONG_STEMS = {"hu": {"elérség": "elérhetőség", "összoglal": "összefoglal",
                      "addicionálisan": "emellett", "addicionális": "további",
                      # 44/5 (AF7, UC16 .60 "lejásként"): no word starts so
                      "lejásként": "lejáratként", "lejásig": "lejáratig"}}
# 44/5 (AF7, UC24 .60 "az eseménynapló permei", the question's "percei"; .60 XLSX
# "Termékvonalónként"): a form the dictionary takes (a perm's, a "vonaló"'s) that no office
# text means. A form a source writes stays.
_WRONG_WORDS = re.compile(r"(?<![\w-])(?:([Pp])erm(ei|eit|einek|eiből|eire)|"
                          r"([^\W\d_]*[Vv]onal)ónként)(?![\w-])")
# 42/7 (AE8, UC29 "8 fájtra"): "fájt" (the past of "fáj", it hurt) with a noun's case
# ending is "fájl"; "fájtok", "fájtak", "fájtam" are the verb's own forms and stay.
_FILE_SLIP = re.compile(r"(?<![\w-])([Ff])ájt(ra|ba|ban|ból|ról|hoz|tól|nál|nak|on|ként|ja|"
                        r"jának|jában|jából|jára|ját|jai|jaiban|jainak)(?![\w-])")
# 42/7 (AE8, CP-5 "Ezrei levél"): "Ezrei" (its thousands) never starts a sentence; the
# model meant "Ez a".
_EZREI = re.compile(r"(?m)(?:^|(?<=[.!?]\s))Ezrei (?=[a-záéíóöőúüű])")
# A code's article by how its first letter is read (UC14/CP-5 "az HV-IP200"): only the
# letters every reading starts the same way (H: "há", HV as a word; F: "ef" or "f" is left).
_CONSONANT_CODE = "BCDGHJKPQTVWZ"
_VOWEL_CODE = "AÁEÉIÍOÓÖŐUÚÜŰ"
_CODE_AFTER = r"(?=[%s](?:[A-ZÁÉÍÓÖŐÚÜŰ]+[\d-]?|[A-ZÁÉÍÓÖŐÚÜŰ]*[\d-])[\w-]*)"
_ARTICLE_AZ = re.compile(r"(?<![\w-])([Aa])z " + _CODE_AFTER % _CONSONANT_CODE)
_ARTICLE_A = re.compile(r"(?<![\w-])([Aa]) " + _CODE_AFTER % _VOWEL_CODE)
# 44/5 (AF7, .60 "Az 8 átnézett fájl"): before a number read with a consonant (2 kettő,
# 3 három, 4 négy, 6 hat, 7 hét, 8 nyolc, 9 kilenc, and every number they start) the
# article is "a"; 1 and 5 are left ("az 1", "a 10", "az 5", "az 50").
_ARTICLE_NUMBER = re.compile(r"(?<![\w-])([Aa])z (?=[2346789])")
# 44/5 (AF7, .60 XLSX "BÖRCS-KISKUN" for the source's "BÁCS-KISKUN"): an upper-case
# hyphenated name whose other parts a source writes, one part two letters off its own.
_UPPER_COMPOUND = re.compile(r"(?<![\w-])[A-ZÁÉÍÓÖŐÚÜŰ]{2,}(?:-[A-ZÁÉÍÓÖŐÚÜŰ]{2,})+(?![\w-])")
UPPER_PART_LETTERS = 4
UPPER_PART_DISTANCE = 2
# Matrix M5-4 "bejelentésről,Suspicious": a comma glued between two words takes its space.
_GLUED_COMMA = re.compile(r"(?<=[^\W\d_]{2}),(?=[^\W\d_]{2})")


# 50/10 (Matrix "készítettSuspicious"): a Hungarian word (lower case, an accented letter,
# four letters or more) with a capitalised word run on to it takes its space.
_HU_LOWER = "a-záéíóöőúüű"
_GLUED_CAPITAL = re.compile(
    r"(?<![\w./\\@#-])((?=[%s]{4})[%s]*[áéíóöőúüű][%s]*)([A-ZÁÉÍÓÖŐÚÜŰ][%s]{2,})(?![\w-])"
    % ((_HU_LOWER,) * 4))


def _outside(text, pattern, one):
    """`text` with `pattern` replaced by `one` outside fenced code, quotes, inline code,
    links and addresses (_SKIP_SPANS)."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
        if fenced or line.strip().startswith("```"):
            out.append(line)
            continue
        parts, last = [], 0
        for match in _SKIP_SPANS.finditer(line):
            parts += [pattern.sub(one, line[last:match.start()]), match.group(0)]
            last = match.end()
        parts.append(pattern.sub(one, line[last:]))
        out.append("".join(parts))
    return "\n".join(out)


def _upper_names(allowed):
    """The upper-case hyphenated names the sources write, as tuples of their parts."""
    return {tuple(name.split("-")) for name in _UPPER_COMPOUND.findall(allowed or "")}


def _upper_name(written, names):
    """The source's name `written` is a slip of (_UPPER_COMPOUND), or `written`: the one
    name with the same parts but one, that part of UPPER_PART_LETTERS letters or more
    and at most UPPER_PART_DISTANCE letters off a part no source writes."""
    parts = written.split("-")
    found = set()
    for name in names:
        if len(name) != len(parts):
            continue
        differ = [i for i, (a, b) in enumerate(zip(parts, name)) if a != b]
        if len(differ) != 1:
            continue
        mine, theirs = parts[differ[0]], name[differ[0]]
        if min(len(mine), len(theirs)) >= UPPER_PART_LETTERS and \
                not any(mine in other for other in names) and \
                _distance(mine, theirs) <= UPPER_PART_DISTANCE:
            found.add(name)
    return "-".join(found.pop()) if len(found) == 1 else written


def _own_fixes(texts, code, fix, allowed=""):
    """(texts, {as written: as corrected}) of the box's own fixes (40/5, above); a form a
    source writes itself stays. `fix` False leaves the texts."""
    found = {}
    known = (allowed or "").lower()

    def rule(pattern, value_of, sourced=False):
        def one(match):
            written = match.group(0)
            if sourced and written.lower() in known:
                return written
            value = value_of(match)
            if value == written:
                return written
            found[written] = value
            return value if fix else written
        return lambda text: _outside(text, pattern, one) if text else text

    rules = []
    stems = GLUED_STEMS.get(code) or {}
    if stems:
        rules.append(rule(re.compile(r"(?<![\w-])(%s)([^\W\d_]*)" % "|".join(
            map(re.escape, stems)), re.IGNORECASE),
            lambda m: _cased(m.group(1), stems[m.group(1).lower()]) + m.group(2), True))
    english = ENGLISH_STEMS.get(code) or {}
    if english:
        rules.append(rule(re.compile(r"(?<![\w./\\@#-])(%s)-(?=[^\W\d_])" % "|".join(
            map(re.escape, english)), re.IGNORECASE),
            lambda m: _cased(m.group(1), english[m.group(1).lower()]) + "-", True))
    wrong = WRONG_STEMS.get(code) or {}
    if wrong:
        rules.append(rule(re.compile(r"(?<![\w./\\@#-])(%s)([^\W\d_]*)" % "|".join(
            map(re.escape, sorted(wrong, key=len, reverse=True))), re.IGNORECASE),
            lambda m: _cased(m.group(1), wrong[m.group(1).lower()]) + m.group(2), True))
    if code == "hu":
        rules.append(rule(_FILE_SLIP, lambda m: m.group(1) + "ájl" + m.group(2), True))
        rules.append(rule(_EZREI, lambda m: "Ez a ", True))
        rules.append(rule(_ARTICLE_AZ, lambda m: m.group(1) + " "))
        rules.append(rule(_ARTICLE_A, lambda m: m.group(1) + "z "))
        rules.append(rule(_ARTICLE_NUMBER, lambda m: m.group(1) + " "))
        rules.append(rule(_WRONG_WORDS, lambda m: m.group(1) + "erc" + m.group(2)
                          if m.group(1) else m.group(3) + "anként", True))
    names = _upper_names(allowed)
    if names:
        rules.append(rule(_UPPER_COMPOUND, lambda m: _upper_name(m.group(0), names), True))
    rules.append(rule(_GLUED_COMMA, lambda m: ", "))
    if code == "hu":
        rules.append(rule(_GLUED_CAPITAL, lambda m: m.group(1) + " " + m.group(2), True))
    for apply in rules:
        texts = [apply(text) for text in texts]
    return texts, found


# 40/5 (AC8, UC35 "bisa"): words of another language the model slips into a Hungarian
# answer that are no word of it and no term; the model's translation is taken whatever its
# distance (the dictionary still has to take it).
FOREIGN_SLIPS = {"hu": frozenset("bisa yang dengan untuk tidak sudah karena juga".split())}
# 42/7 (AE17, real files: "hazır", "observationlódik", "observable"): a word the dictionary
# rejects that is written with a letter no Hungarian word has ("ı", "ş"), or that is an
# English stem with a Hungarian ending, is another language's too; so is an English word
# with an English suffix the Hungarian dictionary itself rejects (the check takes English
# words, _foreign_english asks again without them).
_HU_ALPHABET = frozenset("abcdefghijklmnopqrstuvwxyzáéíóöőúüű")
_ENGLISH_SUFFIX = r"(?:tion|sion|ment|ness|ship|ance|ence|able|ible|ity|ous|ful|less)"
_ENGLISH_STEM_HU = re.compile(r"[a-z]{3,}%s(?=[a-záéíóöőúüű]{2,}$)" % _ENGLISH_SUFFIX)
_ENGLISH_DERIVED = re.compile(r"[a-z]{3,}%ss?" % _ENGLISH_SUFFIX)
# 44/5 (AF7, .60 XLSX and PDF chats: "aggregated", "accessories", "addresses összeget",
# "absolute"): an English inflection or ending; such a word is taken only when the English
# dictionary takes it too.
_ENGLISH_INFLECTED = re.compile(r"[a-z]{4,}(?:ated|ories|sses|lute)")
# Only a word of a Hungarian sentence (two lower-case accented words or more; names do not
# count) is asked about: an English sentence (a quotation, an English source's line), a
# table row, a quoted or bracketed part (a gloss: "variancia-híd (variance bridge)"), a
# lone item of a comma list (data values: "no_receipt, quantity, no_order") and a word
# naming a column or a code ("a difference oszlop") stay as they are.
_SENTENCE = re.compile(r"[^.!?;\n]+")
_ACCENTED_WORD = re.compile(r"(?<!\w)[a-záéíóöőúüű]*[áéíóöőúüű][a-záéíóöőúüű]*")
_SET_APART = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|'[^']*'|\"[^\"]*\"|[„“”][^„“”]*[“”]|`[^`]*`")
_NAMING = re.compile(r"[a-z]+(?=\s+(?:oszlop|mező|táblá|tábla|kód|érték|típus)\w*)")
FOREIGN_LANGS = ("hu",)


def _foreign_form(word):
    lower = word.lower()
    return any(c.isalpha() and c not in _HU_ALPHABET for c in lower) or \
        bool(_ENGLISH_STEM_HU.match(lower))


def _hungarian_sentence_words(texts):
    """The words of the sentences of `texts` written in Hungarian (_SENTENCE's rule)."""
    found = set()
    for text in texts:
        for line in (text or "").split("\n"):
            if line.lstrip().startswith("|"):
                continue
            for sentence in _SENTENCE.findall(_SET_APART.sub(" , ", line)):
                if len(_ACCENTED_WORD.findall(sentence)) < 2:
                    continue
                naming = set(_NAMING.findall(sentence))
                for part in sentence.split(","):
                    words = re.findall(r"(?<![-\w])[^\W\d_]+(?![-\w])", part)
                    if len(words) > 1 and "_" not in part:
                        found.update(word for word in words if word not in naming)
    return found


def _foreign_english(code, words, rejected, texts=()):
    """The lower-case English words with an English suffix (_ENGLISH_DERIVED) of `words`
    in a Hungarian sentence of `texts` the dictionary of `code` rejects without the
    English one, and (44/5, AF7 .60 "aggregated", "accessories", "addresses", "absolute")
    the lower-case English inflected words (_ENGLISH_INFLECTED) the service names English;
    {} when it cannot tell."""
    inside = _hungarian_sentence_words(texts)
    asked = [word for word in words if word not in rejected and word.islower() and
             _ENGLISH_DERIVED.fullmatch(word) and word in inside]
    inflected = [word for word in words if word not in rejected and word.islower() and
                 word not in asked and _ENGLISH_INFLECTED.fullmatch(word) and word in inside]
    if not asked and not inflected:
        return {}
    try:
        found = _rag_spell(code, asked) if asked else {}
        if inflected:
            data = _rag_call(code, inflected, accept=("en",))
            english = data.get("foreign") if isinstance(data.get("foreign"), dict) else {}
            found.update({word: [] for word in inflected if english.get(word) == "en"})
        return found
    except Unavailable:
        return {}


def _translation(word, value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.lower() == word.lower() or not (_SINGLE.fullmatch(value) or
                                             _PAIR.fullmatch(value)):
        return None
    return (value[0].upper() if word[0].isupper() else value[0].lower()) + value[1:]


def check_texts(texts, lang, allowed="", ask=None):
    """(texts, stats): `texts` with the misspelt words corrected (ADAPTER_SPELLCHECK=fix and
    `ask(system, user)` -> the model's reply) or as they are; stats says what was found, or
    None when nothing was checked (off, a language without a dictionary, no text). 39/4:
    a word left unknown after a number's unit and a slash is dropped (_unit_tails)."""
    texts, stats = _check_texts(texts, lang, allowed, ask)
    if stats and stats.get("mode") == "fix" and stats.get("kept"):
        texts, dropped = _unit_tails(texts, stats["kept"])
        if dropped:
            gone = {match.split("/", 1)[1] for match in dropped}
            stats["fixed"] = dict(stats.get("fixed") or {}, **dropped)
            stats["kept"] = [word for word in stats["kept"] if word not in gone]
    return texts, stats


def _check_texts(texts, lang, allowed="", ask=None):
    reset()
    texts = list(texts)
    current = mode()
    code = lang_code(lang)
    if current == "off" or not code or not any(texts):
        return texts, None
    started = time.time()
    spans = [tokens(text or "", allowed) for text in texts]
    # 35/4: a verb form the dictionary takes though the language drops its stem's vowel
    table = WRONG_FORMS.get(code) or {}
    forms = {word: _cased(word, table[word.lower()]) for found in spans
             for _, _, word in found if word.lower() in table}
    if forms and current == "fix":
        texts = _replace(texts, spans, forms)
        spans = [tokens(text or "", allowed) for text in texts]
    stops = {}
    if code == "hu":
        texts, stops = _glued_stops(texts, current == "fix")
    # 39/4 (AB7, Matrix M1-4 "Megjegyzés:.decemberben"): any language
    texts, marks = _stacked_marks(texts, current == "fix")
    stops.update(marks)
    # 40/5 (AC8): the box's own fixes (glued stems, English stems, a code's article, a
    # glued comma)
    texts, own = _own_fixes(texts, code, current == "fix", allowed)
    stops.update(own)
    if stops and current == "fix":
        spans = [tokens(text or "", allowed) for text in texts]
    forms.update(stops)
    accents = [accent_tokens(text or "", allowed) if current == "fix" and code == "hu" else []
               for text in texts]
    words = [word for word in dict.fromkeys(word for found in spans for _, _, word in found)
             if word not in forms and not _known(code, word)][:MAX_WORDS]
    extra = [word for word in dict.fromkeys(word for found in accents for _, _, word in found)
             if word not in words and not _known(code, word)][:MAX_WORDS - len(words)]
    if not words and not extra and not forms:
        return texts, None
    stats = {"mode": current, "lang": code, "checked": len(words), "unknown": [], "fixed": {}}
    try:
        if not words and not extra:
            return texts, stats
        hyphens = {}
        if current == "fix" and code in HYPHEN_LANGS:
            rejected_all, hyphens = _rag_spell(code, words + extra, accept=("en",), hyphen=True)
        else:
            rejected_all = _rag_spell(code, words + extra, accept=("en",))
        unknown = {word: found for word, found in rejected_all.items() if word in words}
        if len(unknown) > max(MIN_UNKNOWN_SKIP, MAX_UNKNOWN_SHARE * len(words)):
            stats["skipped"] = "too many unknown words (%d of %d)" % (len(unknown), len(words))
            return texts, stats
        stats["unknown"] = list(unknown)
        foreign = set()
        if current == "fix" and code in FOREIGN_LANGS and ask is not None:
            # 42/7 (AE17): another language's words, given to the model to translate
            foreign = {word for word in unknown if _foreign_form(word)}
            for word, found in _foreign_english(code, words, rejected_all, texts).items():
                unknown[word] = found
                foreign.add(word)
                stats["unknown"].append(word)
            if foreign:
                stats["foreign"] = sorted(foreign)
        # Test 10 (33/6): a word without its accents the dictionary knows one way only
        # (41/5: or one way the sources write)
        preferred = _prose_words(allowed) if current == "fix" and code == "hu" else set()
        restored = {word: value for word, value in (
            (word, _accent_restore(word, found, preferred))
            for word, found in rejected_all.items())
            if value} if current == "fix" and code == "hu" else {}
        restored = _restorable(code, restored, allowed)
        # 35/4: the 6-3 rule's only spelling of a long compound
        restored.update({word: found[0] for word, found in hyphens.items()
                         if len(found) == 1 and word in unknown and word not in restored})
        hyphens = {word: found for word, found in hyphens.items() if len(found) > 1}
        spans = [found + more for found, more in zip(spans, accents)]
        unknown = {word: list(dict.fromkeys(hyphens.get(word, []) + found))
                   for word, found in unknown.items() if word not in restored}
        near = _near_terms([word for word in words if word not in rejected_all], allowed) \
            if current == "fix" and code == "hu" and ask is not None else {}
        if near:
            stats["near"] = dict(near)
        if not (unknown or near) or current != "fix" or ask is None:
            if current == "fix":
                # 41/5: without a model, the dictionary's certain corrections
                restored.update({word: value for word, value in (
                    (word, _dictionary_fix(word, found)) for word, found in unknown.items())
                    if value})
            stats["fixed"] = restored
            return (_replace(texts, spans, restored) if restored else texts), stats
        chosen = dict(list(unknown.items())[:MAX_FIX])
        chosen.update({word: [term] for word, term in near.items()})
        contexts = {}
        for text, found in zip(texts, spans):
            for start, end, word in found:
                if word in chosen and word not in contexts:
                    contexts[word] = _sentence(text, start, end)
        system, user = prompt(code, chosen, contexts, hyphens, near, foreign)
        try:
            reply = ask(system, user)
        except Exception as e:  # noqa: BLE001 -- only the dictionary's certain fixes then
            if type(e).__name__ == "GenerationCancelled" or getattr(e, "code", None) == \
                    "cancelled":
                raise
            stats["error"] = "model: %s" % str(e)[:200]
            reply = None
        answers = _json_object(reply) if reply is not None else {}
        proposed = {}
        slips = FOREIGN_SLIPS.get(code) or frozenset()
        for word in unknown:
            given = answers.get(word) if word in chosen else None
            value = _candidate(word, given, unknown[word], hyphens.get(word, ())) \
                or (word in chosen and answers and _accent_only(word, unknown[word])) \
                or ((not isinstance(given, str) or given.strip() == word) and
                    word not in foreign and _dictionary_fix(word, unknown[word])) \
                or ((word.lower() in slips or word in foreign) and _translation(word, given))
            if value:
                proposed[word] = value
        for word, term in near.items():
            # only the sources' term itself, and only when the model chose it
            value = _candidate(word, answers.get(word), [term])
            if value and value.lower() == term.lower():
                proposed[word] = value
        if not proposed:
            stats["fixed"] = restored
            return (_replace(texts, spans, restored) if restored else texts), stats
        rejected = _rag_spell(code, sorted({part for value in proposed.values()
                                            for part in value.split()}))
        fixes = {word: value for word, value in proposed.items()
                 if not any(part in rejected for part in value.split())}
        stats["refused"] = {word: value for word, value in proposed.items()
                            if word not in fixes}
        fixes.update(restored)
        stats["fixed"] = fixes
        if not fixes:
            return texts, stats
        texts = _replace(texts, spans, fixes)
        return _articles(texts, [fixes[word] for word in foreign if word in fixes]), stats
    except Unavailable as e:
        stats["error"] = str(e)[:200]
        return texts, stats
    finally:
        stats["seconds"] = round(time.time() - started, 2)
        if forms and current == "fix":
            stats["fixed"] = {**forms, **(stats.get("fixed") or {})}
        elif forms:
            stats["unknown"] = list(forms) + list(stats.get("unknown") or ())
        # 34/6: what is left for the sentence reading (answer_guard.smooth_texts)
        stats["kept"] = [word for word in stats.get("unknown") or ()
                         if word not in (stats.get("fixed") or {})]
        _STATE.last = stats
        if stats.get("unknown") or stats.get("error") or stats.get("skipped"):
            sys.stderr.write("[adapter] spelling: %s\n" % json.dumps(
                {k: v for k, v in stats.items() if v not in (None, [], {})},
                ensure_ascii=False))


def check(text, lang, allowed="", ask=None):
    """(text, stats) of one text (check_texts)."""
    out, stats = check_texts([text], lang, allowed, ask)
    return out[0], stats


def unknown_words(words, lang):
    """The words of `words` the dictionary of `lang` rejects (English ones taken), or None
    when it cannot tell (no dictionary, the guard off, the rag_service unavailable)."""
    code = lang_code(lang)
    words = [word for word in dict.fromkeys(words or ()) if word][:MAX_WORDS]
    if mode() == "off" or not code:
        return None
    if not words:
        return set()
    try:
        return set(_rag_spell(code, words, accept=("en",)))
    except Unavailable:
        return None


def rejected(words, lang):
    """The words of `words` the dictionary of `lang` rejects, English ones too (a word of
    another language in a text of `lang`), or None when it cannot tell. Not tied to the
    guard's mode: it only asks the dictionary."""
    code = lang_code(lang)
    words = [word for word in dict.fromkeys(words or ()) if word][:MAX_WORDS]
    if not code:
        return None
    if not words:
        return set()
    try:
        return set(_rag_call(code, words)["unknown"])
    except Unavailable:
        return None


def label(stats):
    """The backend label of a check that found something, or ""."""
    if not stats:
        return ""
    if stats.get("fixed"):
        return "(spelling: %d fixed)" % len(stats["fixed"])
    if stats.get("unknown") and stats.get("mode") == "mark":
        return "(spelling: %d unknown)" % len(stats["unknown"])
    return ""
