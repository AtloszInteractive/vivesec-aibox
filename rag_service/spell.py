"""Spell check of answer words (tests 6-7, V4/W8/B6): Hunspell behind POST /spell.

The adapter (stdlib-only) sends the words of an answer's running text and gets back the
ones the language's dictionary rejects, with Hunspell's suggestions. One long-lived
`hunspell -a` (ispell pipe mode) per dictionary serves the requests in turn; it is
started on first use and restarted after a failure or a time-out.

Dictionaries: the system's (/usr/share/hunspell: hunspell-hu, hunspell-de-de,
hunspell-da, hunspell-en-us in the image) plus the box's own word list per dictionary
(spell_words/<dictionary>.dic, Hunspell personal dictionary: "word" or "word/model", the
model word lending its endings) for correct compounds the dictionary lacks. Without
hunspell or the dictionary (a Windows dev machine) the check is unavailable, never an
error: the adapter leaves the answer as it is.
"""
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

DICTIONARIES = {"hu": "hu_HU", "de": "de_DE", "da": "da_DK", "en": "en_US"}
DICTIONARY_DIRS = ("/usr/share/hunspell",)
OWN_WORDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spell_words")
MAX_WORDS = 500
MAX_WORD_CHARS = 64
MAX_SUGGESTIONS = 8
# A word's check (with its suggestions) takes milliseconds; a compound Hungarian miss a
# few hundred at most. Past this the process is taken for stuck and restarted.
TIMEOUT_SECONDS = 10.0
WORD = re.compile(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*")


class Unavailable(Exception):
    pass


def valid_word(word):
    return isinstance(word, str) and 0 < len(word) <= MAX_WORD_CHARS and bool(WORD.fullmatch(word))


def dictionary_path(lang):
    """The path (without .dic/.aff) of the language's dictionary, or None."""
    name = DICTIONARIES.get(lang)
    if not name:
        return None
    for folder in DICTIONARY_DIRS:
        base = os.path.join(folder, name)
        if os.path.isfile(base + ".dic") and os.path.isfile(base + ".aff"):
            return base
    return None


def _binary():
    return shutil.which("hunspell")


class Checker:
    """One `hunspell -a` process for one dictionary, one request at a time."""

    def __init__(self, lang, base, binary):
        self.lang, self.base, self.binary = lang, base, binary
        self.lock = threading.Lock()
        self.proc = None
        self.lines = None

    def _start(self):
        args = [self.binary, "-a", "-i", "UTF-8", "-d", self.base]
        own = os.path.join(OWN_WORDS_DIR, DICTIONARIES[self.lang] + ".dic")
        if os.path.isfile(own):
            args += ["-p", own]
        # Hunspell reads its personal dictionary through iconv: a UTF-8 locale is needed.
        env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self.lines), daemon=True,
                         name="hunspell-%s" % self.lang).start()
        self._line(TIMEOUT_SECONDS)  # the version banner

    @staticmethod
    def _read(proc, lines):
        for raw in proc.stdout:
            lines.put(raw.decode("utf-8", "replace").rstrip("\r\n"))
        lines.put(None)

    def _line(self, timeout):
        try:
            line = self.lines.get(timeout=max(0.01, timeout))
        except queue.Empty:
            raise Unavailable("hunspell timed out")
        if line is None:
            raise Unavailable("hunspell stopped")
        return line

    def _stop(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001 -- it is gone either way
                pass

    def check(self, words, timeout=TIMEOUT_SECONDS):
        """{word: [suggestions]} of the `words` the dictionary rejects."""
        deadline = time.monotonic() + timeout
        with self.lock:
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                unknown = {}
                for word in words:
                    # "^": the line is text, never a pipe-mode command
                    self.proc.stdin.write(("^%s\n" % word).encode("utf-8"))
                    self.proc.stdin.flush()
                    while True:
                        line = self._line(deadline - time.monotonic())
                        if not line:
                            break
                        if line[0] == "&":
                            unknown[word] = [s.strip() for s in line.split(":", 1)[1].split(",")
                                             if s.strip()][:MAX_SUGGESTIONS]
                        elif line[0] == "#":
                            unknown.setdefault(word, [])
                return unknown
            except (Unavailable, OSError, ValueError) as e:
                self._stop()
                raise Unavailable(str(e))


_CHECKERS = {}
_CHECKERS_LOCK = threading.Lock()


def checker(lang):
    """The language's Checker, or None when hunspell or its dictionary is missing."""
    with _CHECKERS_LOCK:
        if lang not in _CHECKERS:
            binary, base = _binary(), dictionary_path(lang)
            _CHECKERS[lang] = Checker(lang, base, binary) if binary and base else None
        return _CHECKERS[lang]


def status():
    """{lang: available} for /health."""
    binary = _binary()
    return {lang: bool(binary and dictionary_path(lang)) for lang in sorted(DICTIONARIES)}


def classify(lang, words, accept=()):
    """(unknown, foreign) of the distinct `words`: unknown = {word: [suggestions]} the `lang`
    dictionary rejects and no dictionary of `accept` takes; foreign = {word: accept language}
    the `lang` dictionary rejects and one of `accept` takes, the first in `accept` order (an
    English word in a Hungarian answer is the English guard's, not a misspelling).
    Unavailable when the language cannot be checked."""
    main = checker(lang)
    if main is None:
        raise Unavailable("no hunspell dictionary for %r" % lang)
    distinct = list(dict.fromkeys(words))
    unknown = main.check(distinct)
    foreign = {}
    for other in accept:
        extra = checker(other) if other != lang else None
        if extra is None or not unknown:
            continue
        try:
            known = set(unknown) - set(extra.check(list(unknown)))
        except Unavailable as e:
            sys.stderr.write("[rag] spell: %s check skipped: %s\n" % (other, e))
            continue
        for word in known:
            unknown.pop(word, None)
            foreign[word] = other
    return unknown, {word: foreign[word] for word in distinct if word in foreign}


def unknown_words(lang, words, accept=()):
    """The unknown words of classify()."""
    return classify(lang, words, accept)[0]


# 35/4: the 6-3 rule of Hungarian spelling (AkH. 138): a compound of three or more
# members and more than six syllables takes a hyphen at its main boundary
# ("börtön-kapcsolattartó"). hu_HU rejects such a compound written as one word
# (COMPOUNDSYLLABLE 6, COMPOUNDWORDMAX 2) but suggests no hyphen, or a wrong one.
HYPHEN_LANGS = ("hu",)
HYPHEN_MIN_SYLLABLES = 7
HYPHEN_MIN_PART = 3
MAX_HYPHEN_WORDS = 12
_VOWELS = frozenset("aáeéiíoóöőuúüű")


def _syllables(word):
    return sum(c in _VOWELS for c in word.lower())


def _halves(word):
    return [(word[:i], word[i:]) for i in range(HYPHEN_MIN_PART, len(word) - HYPHEN_MIN_PART + 1)]


def _rejected(lang, words):
    """The `words` the dictionary rejects, without suggestions (`hunspell -l`, one run):
    the parts of a split are mostly no words, and a suggestion search for each of them
    takes the time of the pipe's."""
    if not words:
        return set()
    base, binary = dictionary_path(lang), _binary()
    if not base or not binary:
        raise Unavailable("no hunspell dictionary for %r" % lang)
    args = [binary, "-l", "-i", "UTF-8", "-d", base]
    own = os.path.join(OWN_WORDS_DIR, DICTIONARIES[lang] + ".dic")
    if os.path.isfile(own):
        args += ["-p", own]
    env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")
    try:
        done = subprocess.run(args, input="\n".join(words).encode("utf-8"), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unavailable("hunspell -l: %s" % e)
    return set(done.stdout.decode("utf-8", "replace").split())


def hyphen_splits(lang, words):
    """{word: ["A-B", ...]} of the rejected `words` the 6-3 rule may write with a hyphen:
    more than six syllables, and a split into two words of two syllables or more the
    dictionary takes, one of them a compound of its own (so three members at least). The
    first member is not an adjective in -i ("tűzvédelmi szakértő" is two words, never
    "tűzvédelmi-szakértő"). {} for a language without the rule; Unavailable as
    classify()."""
    if lang not in HYPHEN_LANGS:
        return {}
    todo = [w for w in dict.fromkeys(words) if WORD.fullmatch(w) and "-" not in w
            and "'" not in w and "\u2019" not in w
            and _syllables(w) >= HYPHEN_MIN_SYLLABLES][:MAX_HYPHEN_WORDS]
    if not todo:
        return {}
    halves = {w: [(a, b) for a, b in _halves(w.lower()) if a[-1] not in "ií"] for w in todo}
    parts = list(dict.fromkeys(p for pairs in halves.values() for pair in pairs for p in pair))
    rejected = _rejected(lang, parts)
    taken = {w: [(a, b) for a, b in pairs if a not in rejected and b not in rejected]
             for w, pairs in halves.items()}
    members = list(dict.fromkeys(p for pairs in taken.values() for pair in pairs for p in pair))
    inner = {m: _halves(m) for m in members}
    pieces = list(dict.fromkeys(p for pairs in inner.values() for pair in pairs for p in pair))
    rejected = _rejected(lang, pieces)
    compound = {m for m, pairs in inner.items()
                if any(a not in rejected and b not in rejected for a, b in pairs)}
    out = {}
    for w in todo:
        found = [w[:len(a)] + "-" + w[len(a):] for a, b in taken[w]
                 if (a in compound or b in compound)
                 and _syllables(a) >= 2 and _syllables(b) >= 2]
        if found:
            out[w] = found
    return out
