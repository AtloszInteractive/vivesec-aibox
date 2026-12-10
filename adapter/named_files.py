"""Resolve file names mentioned in a question against the metadata mirror.

`llm.source_files` finds names by regex and therefore stops at the first
whitespace: "AI SUMMIT nevek.xlsx" becomes "nevek.xlsx", which matches no
document and turns into a confident "the file does not exist" refusal. The
mirror knows every file the box has announced, so the question is checked
against the real basenames instead (case-insensitive, whole-word, with the
extension dot optionally written as a space: "teszt xlsx" -> TESZT.xlsx).
`folders` does the same for the folder names a task request writes (E30 A8b).
"""
import re
import unicodedata

import typo_match

MAX_FILES = 20
_MIN_STEM = 3
# Guard against scanning a runaway mirror on every question.
_SCAN_LIMIT = 50000


def _variants(basename):
    stem, dot, ext = basename.rpartition(".")
    if not dot or len(stem) < _MIN_STEM or not ext:
        return []
    return [basename, "%s %s" % (stem, ext)]


def _mentioned(question_cf, basename):
    for variant in _variants(basename):
        pattern = r"(?<![\w])" + re.escape(variant.casefold()) + r"(?![\w])"
        if re.search(pattern, question_cf):
            return True
    return False


def resolve(mirror, drive_roots, question, fallback=None, visible=None):
    """Return drive-absolute paths of the files the question names.

    Mirror matches win (longest basename first, so "Q1 report v2.xlsx" beats
    "report v2.xlsx"); regex names from `fallback` that no mirror file
    explains are kept so a file the mirror has not seen yet still narrows the
    search the old way. Capped at MAX_FILES. `visible(path)` hides files the
    caller may not see (E03); the RAG filters the fallback names itself."""
    question_cf = (question or "").casefold()
    if not question_cf.strip():
        return list(fallback or [])[:MAX_FILES]
    matches = []
    seen = set()
    for root in drive_roots or []:
        for meta in mirror.find(root, "", files_only=True, limit=_SCAN_LIMIT,
                                visible=visible):
            path = meta.get("path") or ""
            if path in seen:
                continue
            basename = path.rsplit("/", 1)[-1]
            if _mentioned(question_cf, basename):
                seen.add(path)
                matches.append(path)
    matches.sort(key=lambda p: (-len(p.rsplit("/", 1)[-1]), p))
    resolved_names = {p.rsplit("/", 1)[-1].casefold() for p in matches}
    for name in fallback or []:
        name_cf = str(name).casefold()
        # A regex hit that is the tail of a resolved basename ("nevek.xlsx"
        # inside "AI SUMMIT nevek.xlsx") is already covered.
        if any(r.endswith(name_cf) for r in resolved_names):
            continue
        if name not in matches:
            matches.append(name)
    return matches[:MAX_FILES]


# -- folders ---------------------------------------------------------------------------
# A folder name alone is often an everyday word ("Sales", "2026"), so it counts as
# named only when it cannot be one (letters with a digit or a separator:
# "09_Irodai_sablonok", "UC02") or when a folder word stands next to it ("the
# Contracts folder", "a Szerződések mappában").

_FOLDER_WORD = re.compile(r"^(?:\w*mapp\w*|\w*folders?|director\w*|\w*ordner\w*"
                          r"|\w*verzeichnis\w*|\w*katalog\w*)$")
_MIN_FOLDER = 4


def _fold(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def _distinctive(name):
    return (len(name) >= _MIN_FOLDER and any(ch.isalpha() for ch in name)
            and (any(ch.isdigit() for ch in name) or re.search(r"[_\-.]", name) is not None))


def _words(text):
    return re.findall(r"\w+", text)


def _named_at(question_f, start, end, distinctive):
    """Does the name the question writes at [start, end) count as a folder?
    A distinctive name does; so does one next to a folder word, or a step of a
    path the question writes ("Árak/Árajánlatok", 42/6)."""
    if distinctive:
        return True
    if question_f[start - 1:start] in ("/", "\\") or question_f[end:end + 1] in ("/", "\\"):
        return True
    after = _words(question_f[end:end + 40])[:2]
    before = _words(question_f[max(0, start - 40):start])[-2:]
    return any(_FOLDER_WORD.match(word) for word in after + before)


def _exact_spans(question_f, name):
    """[(start, end)]: where the question writes the folder name as a folder."""
    name_f = _fold(name).strip()
    if len(name_f) < 3:
        return []
    variants = {name_f, re.sub(r"[_\-]+", " ", name_f).strip()}
    distinctive = _distinctive(name_f)
    spans = []
    for variant in variants:
        if not variant:
            continue
        pattern = r"(?<![\w])" + re.escape(variant) + r"(?![\w])"
        for match in re.finditer(pattern, question_f):
            if _named_at(question_f, match.start(), match.end(), distinctive):
                spans.append((match.start(), match.end()))
    return spans


def _typo_spans(question_f, name):
    """[(start, end)]: where the question writes the folder name with one typo'd
    word (typo_match.reads; the name's last word may carry an ending), as a folder
    (_named_at). Its other words as written, accents and case aside."""
    name_f = _fold(name).strip()
    name_words = _words(re.sub(r"[_\-.]+", " ", name_f))
    if not name_words:
        return []
    asked = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\w+", question_f)]
    distinctive = _distinctive(name_f)
    spans = []
    for i in range(len(asked) - len(name_words) + 1):
        typos = 0
        for j, word in enumerate(name_words):
            typed = asked[i + j][0]
            if typed == word:
                continue
            if not typo_match.reads(typed, word, ending=j == len(name_words) - 1):
                break
            typos += 1
        else:
            start, end = asked[i][1], asked[i + len(name_words) - 1][2]
            if typos == 1 and _named_at(question_f, start, end, distinctive):
                spans.append((start, end))
    return spans


def folder_readings(question, drive_roots, paths):
    """{"folders": [...], "typos": [(folder, typed)]}: the folders (drive-absolute,
    below a drive root) of `paths` whose name the question writes, and of them the
    ones it writes with a typo (42/6, AE13), with the text as typed. A named folder
    inside another named one wins over it ("the 2026 folder in szamlak" is
    szamlak/2026). A typo is read only where the question writes no folder name as
    it is, and where one name alone fits it (two different names: none, the search
    stays as wide as before)."""
    question_n = unicodedata.normalize("NFC", question or "")
    question_f = _fold(question_n)
    if not question_f.strip():
        return {"folders": [], "typos": []}
    roots = [str(root).rstrip("/") for root in drive_roots or []]
    candidates = set()
    for path in paths or []:
        folder = str(path).rsplit("/", 1)[0] if "/" in str(path) else ""
        while folder and folder not in roots and any(folder.startswith(r + "/")
                                                     for r in roots):
            if folder in candidates:
                break
            candidates.add(folder)
            folder = folder.rsplit("/", 1)[0]
    exact = set()
    written = []
    for folder in candidates:
        spans = _exact_spans(question_f, folder.rsplit("/", 1)[-1])
        if spans:
            exact.add(folder)
            written += spans
    # _fold keeps the length of an NFC text (it only drops combining marks), so a
    # span of question_f is the same span of the question as typed.
    same_length = len(question_f) == len(question_n)
    by_span = {}
    for folder in candidates - exact:
        for span in _typo_spans(question_f, folder.rsplit("/", 1)[-1]):
            if not any(span[0] < end and start < span[1] for start, end in written):
                by_span.setdefault(span, set()).add(folder)
    typos = []
    for (start, end), found in sorted(by_span.items()):
        if any(s <= start and end <= e and (s, e) != (start, end) for s, e in by_span):
            continue                  # a longer name read there: "bejovo szamlk"
        if len({_fold(f.rsplit("/", 1)[-1]) for f in found}) != 1:
            continue
        typed = question_n[start:end] if same_length else question_f[start:end]
        typos += [(folder, typed) for folder in sorted(found)]
    named = sorted(exact | {folder for folder, _ in typos})
    kept = [f for f in named if not any(g.startswith(f + "/") for g in named)]
    return {"folders": kept, "typos": [(f, t) for f, t in typos if f in kept]}


def folders(question, drive_roots, paths):
    """The folders (drive-absolute, below a drive root) of `paths` whose name the
    question writes, a one-letter typo included (folder_readings)."""
    return folder_readings(question, drive_roots, paths)["folders"]


# -- what the box says about the folder it searched (42/6, AE13) -----------------------
# A typo'd folder name read as a folder, and a folder name the box could not find, are
# said under the answer: the search is never narrowed or left wide without a word.

_QUOTES = "\"'„“”‚‘’«»"


def unnamed_folder(question):
    """The name the question writes right next to a folder word, capitalised (not
    the first word) or in quotes ("az Árajánaltok mappában", "the 'Offers' folder");
    None when it writes none. Whether a folder of that name exists is the caller's."""
    question = unicodedata.normalize("NFC", question or "")
    words = list(re.finditer(r"\w[\w\-]*", question))
    for i, match in enumerate(words):
        if not _FOLDER_WORD.match(_fold(match.group(0))):
            continue
        for j in (i - 1, i + 1):
            if not 0 <= j < len(words):
                continue
            text = words[j].group(0)
            start = words[j].start()
            quoted = start > 0 and question[start - 1] in _QUOTES
            if (len(text) >= 3 and not _FOLDER_WORD.match(_fold(text))
                    and (quoted or (j > 0 and text[0].isupper()))):
                return text
    return None


def _shown(folder, drive_roots):
    for root in drive_roots or []:
        root = str(root).rstrip("/")
        if folder.startswith(root + "/"):
            return folder[len(root) + 1:]
    return folder


_TYPO_NOTE = {
    "Hungarian": "A kérdésben írt „%s” mappanevet a(z) „%s” mappaként értelmeztem "
                 "(egy betű eltérés), és csak annak fájljaiban kerestem.",
    "English": "I read the folder name \"%s\" in the question as the folder \"%s\" "
               "(one letter apart) and searched only its files.",
    "Danish": "Jeg læste mappenavnet \"%s\" i spørgsmålet som mappen \"%s\" "
              "(ét bogstav til forskel) og søgte kun i dens filer.",
    "German": "Den Ordnernamen „%s“ in der Frage habe ich als den Ordner „%s“ gelesen "
              "(ein Buchstabe Unterschied) und nur in dessen Dateien gesucht.",
}
_UNKNOWN_NOTE = {
    "Hungarian": "A kérdésben írt „%s” mappát nem találtam a meghajtón (pontosan és egy "
                 "betű eltéréssel sem), ezért a mappanév nem szűkítette a keresést. Ha egy "
                 "adott mappára gondolt, ellenőrizze a nevét.",
    "English": "I did not find the folder \"%s\" named in the question on the drive (neither "
               "as written nor one letter apart), so the folder name did not narrow the "
               "search. If you meant a specific folder, please check its name.",
    "Danish": "Jeg fandt ikke mappen \"%s\" fra spørgsmålet på drevet (hverken som skrevet "
              "eller ét bogstav til forskel), så mappenavnet afgrænsede ikke søgningen. Hvis "
              "du mente en bestemt mappe, så kontrollér venligst navnet.",
    "German": "Den in der Frage genannten Ordner „%s“ habe ich auf dem Laufwerk nicht "
              "gefunden (weder wie geschrieben noch mit einem Buchstaben Unterschied), daher "
              "hat der Ordnername die Suche nicht eingeschränkt. Wenn Sie einen bestimmten "
              "Ordner meinten, prüfen Sie bitte seinen Namen.",
}


def typo_note(lang, typos, drive_roots):
    """The line under an answer whose search a typo'd folder name narrowed;
    `typos` as folder_readings gives them. "" when there are none."""
    template = _TYPO_NOTE.get(lang or "", _TYPO_NOTE["English"])
    by_typed = {}
    for folder, typed in typos or ():
        by_typed.setdefault(typed, []).append(_shown(folder, drive_roots))
    return " ".join(template % (typed, ", ".join(shown)) for typed, shown in by_typed.items())


def unknown_note(lang, name):
    """The line under an answer whose question names a folder the box did not find."""
    return _UNKNOWN_NOTE.get(lang or "", _UNKNOWN_NOTE["English"]) % name
