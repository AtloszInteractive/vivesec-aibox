"""A one-letter typo of a name (42/6, AE12, AE13).

The tester typed "Vilas" for the sheet "Villas" and "Árajánaltok" for the folder
"Árajánlatok": the box found no passage for the first and searched the whole drive
(1196 files instead of 292) for the second. A word the user writes is read as a
name when it is one edit away from it (a letter left out, doubled, swapped with its
neighbour, or in a longer word mistyped), accents and case aside.

Fail-safe rules, the same as the RAG's query repair (rag_service/reaccent.py,
typo_pair): both words of TYPO_MIN letters or more, letters only; the same first
and the same last letter, so a word with another ending ("ajánlata", "ajánlatot")
is not taken for a typo; an established transliteration (oe for ö, aa for å) is a
spelling, not a typo. A caller reads a typo only where exactly one name fits.
"""
import re
import unicodedata

TYPO_MIN = 5
TYPO_MIN_SUBSTITUTED = 6
# The longest ending a typo'd word may carry ("Vilasnál" for "Villas").
TYPO_TAIL = 4

_EXTRA_FOLD = {"ø": "o", "æ": "ae", "ß": "ss", "đ": "d", "ł": "l", "ð": "d", "þ": "th"}
# The second letter of oe, ae, ue (ø, ö, æ, ä, ü) and aa (å).
_TRANSLITERATED = re.compile(r"(?<=[aou])e|(?<=a)a")


def fold(text):
    """`text` without accents, lowercased."""
    out = []
    for ch in unicodedata.normalize("NFD", str(text or "").casefold()):
        if not unicodedata.combining(ch):
            out.append(_EXTRA_FOLD.get(ch, ch))
    return "".join(out)


def _one_edit(a, b):
    """The kind of the one edit between `a` and `b` ("substitute", "indel",
    "swap"), or None when they are equal or further apart."""
    if a == b or abs(len(a) - len(b)) > 1:
        return None
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        if a[i + 1:] == b[i + 1:]:
            return "substitute"
        if i + 1 < len(a) and a[i] == b[i + 1] and a[i + 1] == b[i] and a[i + 2:] == b[i + 2:]:
            return "swap"
        return None
    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
    return "indel" if longer[i + 1:] == shorter[i:] else None


def typo_pair(typed, word):
    """Is the folded `typed` a one-letter typo of the folded `word`?"""
    if (min(len(typed), len(word)) < TYPO_MIN or typed[0] != word[0]
            or typed[-1] != word[-1] or not typed.isalpha() or not word.isalpha()):
        return False
    if _TRANSLITERATED.sub("", typed) == _TRANSLITERATED.sub("", word):
        return False
    kind = _one_edit(typed, word)
    if kind == "substitute":
        return min(len(typed), len(word)) >= TYPO_MIN_SUBSTITUTED
    return kind is not None


def reads(typed, word, ending=True):
    """Is the folded `typed` a typo of the folded `word`, with an ending of at most
    TYPO_TAIL letters after it when `ending` ("vilasnal" for "villas")?"""
    if typo_pair(typed, word):
        return True
    if not ending:
        return False
    for cut in range(1, min(TYPO_TAIL, len(typed) - TYPO_MIN) + 1):
        if typo_pair(typed[:-cut], word):
            return True
    return False
