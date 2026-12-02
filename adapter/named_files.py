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


def _folder_named(question_f, name):
    name_f = _fold(name).strip()
    if len(name_f) < 3:
        return False
    variants = {name_f, re.sub(r"[_\-]+", " ", name_f).strip()}
    distinctive = _distinctive(name_f)
    for variant in variants:
        if not variant:
            continue
        pattern = r"(?<![\w])" + re.escape(variant) + r"(?![\w])"
        for match in re.finditer(pattern, question_f):
            if distinctive:
                return True
            after = _words(question_f[match.end():match.end() + 40])[:2]
            before = _words(question_f[max(0, match.start() - 40):match.start()])[-2:]
            if any(_FOLDER_WORD.match(word) for word in after + before):
                return True
    return False


def folders(question, drive_roots, paths):
    """The folders (drive-absolute, below a drive root) of `paths` whose name the
    question writes. A named folder inside another named one wins over it ("the
    2026 folder in szamlak" is szamlak/2026)."""
    question_f = _fold(unicodedata.normalize("NFC", question or ""))
    if not question_f.strip():
        return []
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
    found = sorted(f for f in candidates if _folder_named(question_f, f.rsplit("/", 1)[-1]))
    return [f for f in found if not any(g.startswith(f + "/") for g in found)]
