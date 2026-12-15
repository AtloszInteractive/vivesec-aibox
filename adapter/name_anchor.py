"""Names the model misspells, set back to the spelling the user and the sources write.

Asked about "Száva György" in the Matrix AI, the generation model (qwen, weak on
Hungarian) planned its graph lookup and its search for "Sava György", found nobody of
that name and answered, again and again, that there is nothing about "Sava György".
The prompt's rule ("preserve person names") does not hold it: the model drops a letter
of a Hungarian digraph (sz, cs, zs, gy, ny, ty, ly) as if it did not know it.

The repair is deterministic and needs no dictionary: the user's message, the earlier
questions and the sources write the name right. A word the model writes that none of
them writes, but that is exactly one word they write with one letter of a digraph or
of a doubled consonant left out or added (accents aside, at least MIN_LETTERS
letters), is that word ("Sava" -> "Száva", "Solt" -> "Zsolt"). Other one-letter
differences are too often another word ("Kert" / "Kelt", "Igen" / "Igény") and stay;
so do all-capital
abbreviations. Hungarian endings are allowed on either side ("Saváról" for the
source's "Száva" reads "Száváról", "Sava" for the user's "Szávát" reads "Száva").

The earlier answers are no reference: one of them may hold the misspelt name itself.
"""
import bisect
import re
import sys
import unicodedata

MIN_LETTERS = 4
# Folded Hungarian case endings, possessives and plurals a name takes; at most two of
# them in a row ("Száva-é-ról" -> "Száváéról").
SUFFIXES = frozenset("""
    a e i k t n
    ak ek ok at et ot ja je jai jei ai ei
    ban ben ba be bol bel ra re rol rel nak nek hoz hez hoz nal nel val vel al el
    tol tel ig ert ul kent kor on en eket akat okat
""".split())
MAX_TAIL = 7
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
# A word inside a file name, a path, an address or a code is no name of a person.
_EDGE = "./\\_@:#"


def _fold_char(ch):
    base = [c for c in unicodedata.normalize("NFD", ch.lower()) if not unicodedata.combining(c)]
    return base[0] if base else ch


def fold(word):
    """Lowercase, accents off, one letter for one letter (the spellings stay aligned)."""
    return "".join(_fold_char(ch) for ch in word or "")


def _is_tail(tail):
    if not tail:
        return True
    if len(tail) > MAX_TAIL:
        return False
    if tail in SUFFIXES:
        return True
    return any(tail[:k] in SUFFIXES and tail[k:] in SUFFIXES for k in range(1, len(tail)))


def _one_edit(a, b):
    """Is one of `a` and `b` the other with one letter more, a letter that makes a
    Hungarian digraph with its neighbour ("sava" / "szava") or doubles it ("holos" /
    "hollos")? Other slips (another letter, a vowel left out) are too often another
    word ("Kert" / "Kelt", "Állítás" / "Állíts") to be read as a misspelt name."""
    if abs(len(a) - len(b)) != 1:
        return False
    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
    i = 0
    while i < len(shorter) and longer[i] == shorter[i]:
        i += 1
    if longer[i + 1:] != shorter[i:]:
        return False
    extra = longer[i]
    return (longer[max(i - 1, 0):i + 1] in DIGRAPHS or longer[i:i + 2] in DIGRAPHS
            or (i and longer[i - 1] == extra) or longer[i + 1:i + 2] == extra)


# The Hungarian digraphs (dzs is dz + zs), folded.
DIGRAPHS = frozenset(("sz", "zs", "cs", "gy", "ny", "ty", "ly", "dz"))


def _bases(folded):
    """The cuts of a folded word into a base of MIN_LETTERS or more letters and an
    ending (_is_tail); the whole word first. The -val/-vel and -vá/-vé endings double
    the base's last consonant ("Jánossal": "János" + "sal")."""
    out = []
    for cut in range(len(folded), max(MIN_LETTERS, len(folded) - MAX_TAIL) - 1, -1):
        if not _is_tail(folded[cut:]):
            continue
        out.append(cut)
        if (cut - 1 >= MIN_LETTERS and folded[cut - 1] == folded[cut - 2]
                and folded[cut:] in _ASSIMILATED and cut - 1 not in out):
            out.append(cut - 1)
    return out


_ASSIMILATED = ("al", "el", "a", "e")


class Reference(object):
    """The words of the texts that spell names right (the user's, the sources')."""

    def __init__(self, texts, names_only=False):
        """`names_only`: only capitalised words that the texts never write in lowercase
        are candidates (an answer's common words must not turn into a source's)."""
        self.known = set()
        spellings = {}
        lowercase = set()
        for text in texts:
            for word in _WORD.findall(text or ""):
                folded = fold(word)
                self.known.add(folded)
                if word[:1].islower():
                    lowercase.add(folded)
                elif len(folded) >= MIN_LETTERS:
                    spellings.setdefault(folded, word)
                if not names_only and len(folded) >= MIN_LETTERS:
                    spellings.setdefault(folded, word)
        if names_only:
            spellings = {f: w for f, w in spellings.items() if f not in lowercase}
        self._by_letter = {}
        for folded, word in spellings.items():
            self._by_letter.setdefault(folded[0], []).append((folded, word))
            if folded[:2] in DIGRAPHS:
                # "Solt" for "Zsolt": the digraph's first letter left out
                self._by_letter.setdefault(folded[1], []).append((folded, word))
        self._known_sorted = sorted(self.known)

    def _is_known(self, folded):
        """Is the word, or its stem with another ending, a word of the reference
        ("Egységhez" when the source writes "Egységnek", "György" for "Györgyről")?"""
        if folded in self.known:
            return True
        for cut in _bases(folded):
            for known in self._candidates_starting(folded[:cut]):
                if cut in _bases(known):
                    return True
        return False

    def _candidates_starting(self, prefix):
        at = bisect.bisect_left(self._known_sorted, prefix)
        while at < len(self._known_sorted) and self._known_sorted[at].startswith(prefix):
            yield self._known_sorted[at]
            at += 1

    def meant(self, word):
        """The reference spelling `word` is a slip of, with its own ending; None."""
        folded = fold(word)
        if len(folded) < MIN_LETTERS or not folded.isalpha() or self._is_known(folded):
            return None
        found = {}
        for ref_folded, ref_word in self._by_letter.get(folded[0], ()):
            if abs(len(ref_folded) - len(folded)) > MAX_TAIL + 1:
                continue
            for cut in _bases(folded):
                base = folded[:cut]
                for ref_cut in _bases(ref_folded):
                    # a slip inside the stem: another last letter is another word or
                    # ending ("Igen" / "Igény", "Egység|hez" / "Egységn|ek")
                    if (base[-1] != ref_folded[ref_cut - 1]
                            or not _one_edit(base, ref_folded[:ref_cut])):
                        continue
                    spelled = ref_word[:ref_cut]
                    # the word's own last letter keeps its lengthening ("Savá|ról")
                    if fold(spelled[-1]) == fold(word[cut - 1]):
                        spelled = spelled[:-1] + word[cut - 1]
                    spelled += word[cut:]
                    found.setdefault(fold(spelled), _cased(spelled, word))
        return next(iter(found.values())) if len(found) == 1 else None


def _cased(spelled, word):
    if word.isupper() and len(word) > 1:
        return spelled.upper()
    if word[:1].isupper():
        return spelled[:1].upper() + spelled[1:]
    return spelled[:1].lower() + spelled[1:]


def anchor(text, reference, capitalized_only=True):
    """(text with its misspelt names set right, [(was, now)]). `capitalized_only`: only
    capitalised words are read as names (running text); False for a name field."""
    if not text or not reference.known:
        return text, []
    changed = []

    def repair(match):
        word = match.group(0)
        if capitalized_only and not word[:1].isupper():
            return word
        if len(word) > 1 and word.isupper():
            return word                     # an abbreviation ("HIPAA"), not a name
        start, end = match.span()
        if (start and text[start - 1] in _EDGE) or (end < len(text) and text[end] in _EDGE
                                                     and end + 1 < len(text)
                                                     and text[end + 1].isalnum()):
            return word
        now = reference.meant(word)
        if not now or now == word:
            return word
        changed.append((word, now))
        return now

    out = _WORD.sub(repair, text)
    if changed:
        # counts only: the names are personal data
        sys.stderr.write("[adapter] name anchor: %d misspelt name(s) set to the reference "
                         "spelling\n" % len(changed))
    return out, changed


def user_texts(question, history):
    """The user's own words: the message and the earlier user turns (no answers)."""
    return [question or ""] + [str(turn.get("content") or "") for turn in history or []
                               if turn.get("role") == "user"]
