"""Put the accents back on a query, using the corpus's own vocabulary.

Users type Hungarian without accents. Measured on the production index, that is
not a degradation but a failure: "utazasi koltsegterites napidij" scores 0.350
where "utazási költségtérítés napidíj" scores 0.715, so every hit falls under
the relevance floor and the box answers "no data". German and Danish barely
move (0.02), because ue/oe/aa are established spellings that the embedding
model has seen; Hungarian accent loss instead changes vowel identity (a/á,
o/ó/ö/ő), which turns the words into nonsense for the model.

The repair needs no dictionary: the corpus already contains the words spelled
correctly. Fold every corpus word to its accent-less form, and a query token
that folds onto a corpus word -- but is not itself a corpus word -- is that
word with its accents dropped.

Matching is by longest common folded prefix, not by equality, because Hungarian
is agglutinative: the corpus has "költségtérítési", the user types
"koltsegterites". One word must be a prefix of the other, so that words which
only share an opening are left alone; accents are copied over the shared part
and the rest of the token is kept as typed.

A one-letter typo (42/6, AE12, AE13: "Vilas" for the sheet "Villas", "Arajanaltok"
for the folder "Árajánlatok") found nothing either: no corpus word starts with it.
A token that is no corpus word, no corpus word's opening and starts with none is
read as the one corpus word one edit away (typo()); see `typo` for the rules.
"""
import bisect
import collections
import re
import unicodedata

WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

# NFD leaves these alone, so they need spelling out. Danish ø/æ and German ß
# fold to what a user without the key would type.
_EXTRA_FOLD = {
    "ø": "o", "æ": "ae", "ß": "ss", "đ": "d", "ł": "l", "ð": "d", "þ": "th",
}

# Below this many shared characters a prefix match is a coincidence, not a word.
MIN_PREFIX = 5
# ...and it has to cover most of the token, or "kulfoldi" would be repaired
# from any corpus word starting with "kulf".
MIN_PREFIX_RATIO = 0.6
# A folded form with several accented spellings is only repaired if one of them
# clearly dominates; otherwise we would be guessing.
MIN_DOMINANCE = 0.6
# How far to look back for the longest corpus word the token starts with.
_SCAN_BACK = 64
# A typo (typo_pair) is read only in words of this many letters or more; a
# substituted letter only from TYPO_MIN_SUBSTITUTED ("kocsi" / "kocka" stay apart).
TYPO_MIN = 5
TYPO_MIN_SUBSTITUTED = 6
# The longest ending kept after a typo'd word ("Vilasnál" -> "Villasnál").
TYPO_TAIL = 4


def _one_edit(a, b):
    """The kind of the one edit that turns `a` into `b` ("substitute", "indel",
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
    """Is the accent-less `typed` a one-letter typo of the accent-less `word`?
    A letter left out, doubled, swapped with its neighbour or (in longer words)
    mistyped, never the first or the last letter (another ending is another
    form of the word, not a typo). An established transliteration (oe for ø or
    ö, aa for å) is a spelling, not a typo."""
    if (min(len(typed), len(word)) < TYPO_MIN or typed[0] != word[0]
            or typed[-1] != word[-1] or not typed.isalpha() or not word.isalpha()):
        return False
    if _TRANSLITERATED.sub("", typed) == _TRANSLITERATED.sub("", word):
        return False
    kind = _one_edit(typed, word)
    if kind == "substitute":
        return min(len(typed), len(word)) >= TYPO_MIN_SUBSTITUTED
    return kind is not None


# The second letter of oe, ae, ue (ø, ö, æ, ä, ü) and aa (å).
_TRANSLITERATED = re.compile(r"(?<=[aou])e|(?<=a)a")


def fold(text):
    """The accent-less spelling of `text`, lowercased."""
    out = []
    for ch in unicodedata.normalize("NFD", text.lower()):
        if unicodedata.combining(ch):
            continue
        out.append(_EXTRA_FOLD.get(ch, ch))
    return "".join(out)


def _transfer(spelling, token):
    """Copy the accents of `spelling` onto `token` over their shared prefix."""
    out = []
    i = 0
    for ch in spelling:
        folded = fold(ch)
        if token[i:i + len(folded)].lower() != folded:
            break
        out.append(ch)
        i += len(folded)
    if i < MIN_PREFIX or i < MIN_PREFIX_RATIO * len(token):
        return token
    repaired = "".join(out) + token[i:]
    if token[:1].isupper():
        repaired = repaired[:1].upper() + repaired[1:]
    return repaired


class Vocabulary(object):
    """The accented words of one corpus, indexed by their accent-less form."""

    def __init__(self):
        self._spellings = collections.defaultdict(collections.Counter)
        self._folded = []            # sorted accent-less forms of accented words
        self._accented = []          # their spellings, same order
        self._words = []             # every accent-less form, sorted (typo())
        self._buckets = {}           # (first letter, length) -> accent-less forms
        self._dirty = False

    def add_text(self, text):
        for word in WORD_RE.findall(text or ""):
            word = word.lower()
            if len(word) < MIN_PREFIX:
                continue
            self._spellings[fold(word)][word] += 1
        self._dirty = True

    def _compile(self):
        pairs = []
        for folded, counter in self._spellings.items():
            spelling, count = counter.most_common(1)[0]
            if spelling == folded:
                continue                      # nothing to put back
            if count < MIN_DOMINANCE * sum(counter.values()):
                continue                      # ambiguous spelling
            pairs.append((folded, spelling))
        pairs.sort()
        self._folded = [p[0] for p in pairs]
        self._accented = [p[1] for p in pairs]
        self._words = sorted(self._spellings)
        self._buckets = collections.defaultdict(list)
        for folded in self._words:
            if folded.isalpha():
                self._buckets[(folded[0], len(folded))].append(folded)
        self._dirty = False

    def __len__(self):
        if self._dirty:
            self._compile()
        return len(self._accented)

    def _best_match(self, token):
        """The accented corpus word that contains `token` or is contained by it.

        One word has to be a prefix of the other. Where two words merely share
        an opening and then diverge, the match is a coincidence rather than the
        same word -- "europe" and "európai" share five letters and mean
        different things -- and rewriting one into the other would answer a
        question nobody asked.
        """
        at = bisect.bisect_left(self._folded, token)
        # Anything starting with the whole token sorts right after it, shortest
        # first, so the insertion point itself is the closest such word.
        if at < len(self._folded) and self._folded[at].startswith(token):
            return self._accented[at]
        # Otherwise take the longest corpus word that the token starts with.
        # Words sharing only an opening sit in between, so they are skipped.
        for i in range(at - 1, max(at - _SCAN_BACK, -1), -1):
            candidate = self._folded[i]
            if token.startswith(candidate):
                return self._accented[i]
            if candidate[:MIN_PREFIX] != token[:MIN_PREFIX]:
                break
        return None

    def _known(self, folded):
        """Is the accent-less token a corpus word, one's opening, or one with an
        ending (a corpus word of MIN_PREFIX letters or more that it starts with)?"""
        if folded in self._spellings:
            return True
        at = bisect.bisect_left(self._words, folded)
        if at < len(self._words) and self._words[at].startswith(folded):
            return True
        return any(folded[:k] in self._spellings for k in range(MIN_PREFIX, len(folded)))

    def typo(self, folded):
        """The accent-less corpus word the accent-less token is a one-letter typo of,
        with the token's ending kept; None when it is no typo or not one clear word.

        Only a token the corpus does not know (_known) is read so. The word and the
        token (or the token without an ending of at most TYPO_TAIL letters) are one
        edit apart (typo_pair): both of TYPO_MIN letters or more, the same first and
        last letter, so a different ending ("ajánlata", "ajánlatot") is no typo.
        Every candidate must be the same word, or the token stays as typed."""
        if (len(folded) < TYPO_MIN or not folded.isalpha() or self._known(folded)):
            return None
        found = set()
        for cut in range(0, min(TYPO_TAIL, len(folded) - TYPO_MIN) + 1):
            stem = folded[:len(folded) - cut]
            for size in (len(stem) - 1, len(stem), len(stem) + 1):
                for word in self._buckets.get((stem[0], size), ()):
                    if typo_pair(stem, word):
                        found.add((word, folded[len(stem):]))
            if found:
                break
        return found.pop() if len(found) == 1 else None

    def repair(self, text):
        """Return `text` with the accents its words have in the corpus, and a
        one-letter typo of a corpus word read as that word (typo())."""
        if self._dirty:
            self._compile()
        if not self._spellings or not text:
            return text

        def repair_token(match):
            token = match.group(0)
            folded = fold(token)
            if len(token) < MIN_PREFIX:
                return token
            if folded == token.lower():
                counter = self._spellings.get(folded)
                if counter and counter.get(folded):
                    return token              # a real corpus word as typed
                spelling = self._best_match(folded) if self._accented else None
                if spelling:
                    return _transfer(spelling, token)
            # An accented token can be a typo too ("Árajánaltok").
            meant = self.typo(folded)
            if not meant:
                return token
            word, tail = meant
            if tail:
                tail = token[len(token) - len(tail):] if len(folded) == len(token) else tail
            spelled = self._spelling(word) + tail
            return spelled[:1].upper() + spelled[1:] if token[:1].isupper() else spelled

        return WORD_RE.sub(repair_token, text)

    def _spelling(self, folded):
        """The corpus's (dominant) spelling of an accent-less word."""
        spelling, count = self._spellings[folded].most_common(1)[0]
        if count < MIN_DOMINANCE * sum(self._spellings[folded].values()):
            return folded
        return spelling


def build(texts):
    """A Vocabulary over an iterable of chunk texts."""
    vocabulary = Vocabulary()
    for text in texts:
        vocabulary.add_text(text)
    return vocabulary
