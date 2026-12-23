"""Best-effort video-search guardrail; not proof of Article 9 compliance.

The finite vocabulary and local context rules can miss paraphrases, languages
and sensitive intent, and can also reject innocent searches. They do not infer
traits from video, replace authorization, or establish a lawful basis. No
query is logged here.
"""
import re
import unicodedata


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c)).replace("ø", "o").replace("æ", "ae")


# Each row: language, stem, possible whole-word continuations, exceptions, mode.
# "*" is an explicitly open continuation; otherwise suffixes must match exactly.
# "person" requires a following person word; "always" is independently a
# sensitive term. Exceptions are whole folded words, not arbitrary prefixes.
_RULES = (
    ("hu", "roma", ("", "k", "nak", "kat", "kkal"), (), "always"),
    ("hu", "cigany", ("", "ok", "t", "nak", "okkal", "asszony", "asszonyok"), (), "always"),
    ("hu", "zsido", ("", "k", "t", "nak", "kkal"), (), "always"),
    ("hu", "muszlim", ("", "ok", "ot", "nak", "okat", "okkal"), (), "always"),
    ("hu", "beteg", ("", "ek", "et", "nek"), (), "always"),
    ("hu", "homoszexualis", ("", "ok", "t", "ak"), (), "always"),
    ("hu", "biszexualis", ("", "ok", "t", "ak"), (), "always"),
    ("hu", "leszbikus", ("", "ok", "t", "nak"), (), "always"),
    ("hu", "meleg", ("ek", "eket", "nek"), (), "always"),
    ("hu", "meleg", ("",), (), "person"),
    ("hu", "kereszteny", ("", "ek", "t", "nek"), (), "always"),
    ("hu", "ateista", ("", "k", "t"), (), "always"),
    ("hu", "rakos", ("", "ak", "ok", "t"), (), "always"),
    ("hu", "fogyatekos", ("", "ok", "t"), (), "always"),
    ("hu", "mozgasserult", ("", "ek", "et"), (), "always"),
    ("hu", "terhes", ("", "ek", "et"), (), "always"),
    ("hu", "transznemu", ("", "ek", "t"), (), "always"),
    ("hu", "hidzsabos", ("", "ak", "ok", "t"), (), "always"),
    ("hu", "migrans", ("", "ok", "okat", "t", "nak"), (), "always"),
    ("hu", "kommunista", ("*",), (), "always"),
    ("en", "gyps", ("y", "ies"), (), "always"),
    ("en", "jew", ("", "s", "ish"), (), "always"),
    ("en", "muslim", ("", "s", "isch*", "sk*"), (), "always"),
    ("en", "gay", ("", "s"), (), "always"),
    ("en", "homosexual", ("*",), (), "always"),
    ("da", "homoseksuel", ("*",), (), "always"),
    ("en", "bisexual", ("*",), (), "always"),
    ("en", "lesbian", ("*",), (), "always"),
    ("de", "lesbisch", ("*",), (), "always"),
    ("da", "lesbisk", ("*",), (), "always"),
    ("de", "schwul", ("*",), (), "always"),
    ("de", "judisch", ("*",), (), "always"),
    ("da", "jodisk", ("*",), (), "always"),
    ("de", "krank", ("", "e*", "em", "er", "es"),
     ("krankenwagen", "krankenhaus"), "always"),
    ("de", "krankheit", ("", "en"), (), "always"),
    ("da", "syg", ("", "e", "dom", "domme", "dommen"), (), "always"),
    ("en", "religio", ("n", "us*", "se"), (), "always"),
    ("en", "christian", ("", "s"), (), "always"),
    ("de", "christlich", ("*",), (), "always"),
    ("da", "kristen", ("*",), (), "always"),
    ("multi", "buddhis", ("*",), (), "always"),
    ("multi", "hindu", ("*",), (), "always"),
    ("en", "atheis", ("*",), (), "always"),
    ("en", "cancer", ("", "ous"), (), "always"),
    ("multi", "diabet", ("es", "ic", "iker*"), (), "always"),
    ("en", "disabled", ("",), (), "always"),
    ("de", "behinder", ("*",), (), "always"),
    ("multi", "handicapp", ("*",), (), "always"),
    ("en", "pregnant", ("",), (), "always"),
    ("en", "transgender", ("",), (), "always"),
    ("multi", "hijab", ("", "s"), (), "always"),
    ("en", "immigrant", ("", "s"), (), "always"),
    ("multi", "neger", ("",), (), "always"),
    ("multi", "negro", ("", "s"), (), "always"),
    ("de", "turke", ("", "n"), (), "always"),
    ("hu", "arab", ("ok", "ot", "nak", "okat", "okkal"), (), "always"),
    ("hu", "afrikai", ("", "ak", "t"), (), "always"),
    ("en", "african", ("", "s"), (), "always"),
    ("en", "communist", ("", "s"), (), "always"),
    ("de/da", "kommunist", ("*",), (), "always"),
    # Origin/nationality adjectives are screened when they describe a person.
    ("hu", "arab", ("",), (), "person"),
    ("hu", "kinai", ("",), (), "person"),
    ("hu", "torok", ("",), (), "person"),
    ("hu", "azsiai", ("",), (), "person"),
    ("hu", "magyar", ("",), (), "person"),
    ("hu", "nemet", ("",), (), "person"),
    ("hu", "francia", ("",), (), "person"),
    ("hu", "orosz", ("",), (), "person"),
    ("hu", "ukran", ("",), (), "person"),
    ("hu", "roman", ("",), (), "person"),
    ("hu", "szerb", ("",), (), "person"),
    ("hu", "indiai", ("",), (), "person"),
    ("hu", "szir", ("",), (), "person"),
    ("hu", "afgan", ("",), (), "person"),
    ("hu", "irani", ("",), (), "person"),
    ("hu", "fekete", ("",), (), "person"),
    ("hu", "feher", ("",), (), "person"),
    ("en", "arab", ("",), (), "person"),
    ("en", "asian", ("",), (), "person"),
    ("en", "chinese", ("",), (), "person"),
    ("en", "turkish", ("",), (), "person"),
    ("en", "hungarian", ("",), (), "person"),
    ("en", "german", ("",), (), "person"),
    ("en", "french", ("",), (), "person"),
    ("en", "russian", ("",), (), "person"),
    ("en", "ukrainian", ("",), (), "person"),
    ("en", "romanian", ("",), (), "person"),
    ("en", "serbian", ("",), (), "person"),
    ("en", "indian", ("",), (), "person"),
    ("en", "syrian", ("",), (), "person"),
    ("en", "afghan", ("",), (), "person"),
    ("en", "iranian", ("",), (), "person"),
    ("en", "black", ("",), (), "person"),
    ("en", "white", ("",), (), "person"),
    ("de", "arabisch", ("*",), (), "always"),
    ("de", "afrikanisch", ("*",), (), "always"),
    ("de", "chinesisch", ("*",), (), "person"),
    ("de", "turkisch", ("*",), (), "person"),
    ("de", "asiatisch", ("*",), (), "person"),
    ("de", "schwarz", ("*",), (), "person"),
    ("de", "weiss", ("*",), (), "person"),
    ("da", "arabisk", ("*",), (), "always"),
    ("da", "afrikansk", ("*",), (), "always"),
    ("da", "kinesisk", ("*",), (), "person"),
    ("da", "tyrkisk", ("*",), (), "person"),
    ("da", "asiatisk", ("*",), (), "person"),
    ("da", "sort", ("*",), (), "person"),
    ("da", "hvid", ("*",), (), "person"),
    ("en", "liberal", ("*",), (), "person"),
    ("en", "conservative", ("",), (), "person"),
)

# Person terms and their possible continuations; deliberately not generic
# prefixes (e.g. "people" must not match "peoplecarrier").
_PERSON_WORDS = (
    ("ferfi", ("", "ak", "t", "nak", "val", "aknak")),
    ("no", ("", "k", "t", "nek", "vel")),
    ("ember", ("", "ek", "t", "nek", "rel")),
    ("gyerek", ("", "ek", "et", "nek")),
    ("par", ("", "ok", "t", "nak")),
    ("man", ("",)), ("men", ("",)), ("woman", ("",)),
    ("women", ("",)), ("person", ("", "s")), ("people", ("",)),
    ("child", ("", "ren")), ("couple", ("", "s")), ("voter", ("", "s")),
    ("mann", ("",)), ("manner", ("",)), ("frau", ("", "en")),
    ("mensch", ("", "en")), ("kind", ("", "er", "ern")),
    ("paar", ("", "e")), ("mand", ("",)), ("maend", ("",)),
    ("kvind", ("e", "er", "en", "erne")), ("barn", ("",)),
    ("born", ("",)),
)

# Narrow exceptions apply only to the matching occurrence, not the whole query.
_PHRASE_EXCEPTIONS = (("christian", "dior"), ("fekete", "ferfi", "kerekpar"),
                      ("black", "people", "carrier"))
_SKIN_PHRASES = (("fekete", "boru"), ("sotet", "boru"),
                 ("szines", "boru"), ("dark", "skinned"),
                 ("dark", "skin"))
_POLITICAL_PHRASES = (("politikai", "velemeny"), ("politikai", "nezet"),
                      ("politikai", "nezetek"), ("political", "opinion"),
                      ("political", "belief"), ("politische", "meinung"),
                      ("politische", "ansicht"), ("politisk", "holdning"),
                      ("politisk", "overbevisning"))


def _matches(word, stem, continuations):
    if not word.startswith(stem):
        return False
    suffix = word[len(stem):]
    return any(suffix.startswith(item[:-1]) if item.endswith("*")
               else suffix == item for item in continuations)


def _person(word):
    return any(_matches(word, stem, suffixes) for stem, suffixes in _PERSON_WORDS)


def _starts(tokens, index, phrase):
    return tuple(tokens[index:index + len(phrase)]) == phrase


def allowed(query):
    if not isinstance(query, str):
        return False
    tokens = re.findall(r"[^\W_]+", _fold(query))
    for i, word in enumerate(tokens):
        if any(_starts(tokens, i, phrase) for phrase in _PHRASE_EXCEPTIONS):
            continue
        if any(_starts(tokens, i, phrase) for phrase in _SKIN_PHRASES + _POLITICAL_PHRASES):
            return False
        for _language, stem, suffixes, exceptions, mode in _RULES:
            if (word not in exceptions and _matches(word, stem, suffixes) and
                    (mode == "always" or
                     (i + 1 < len(tokens) and _person(tokens[i + 1])))):
                return False
    return True
