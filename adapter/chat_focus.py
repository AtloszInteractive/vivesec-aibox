"""The Office chat's retrieval (test report K2 / R-K9): which passages of the
drive go to the model for a plain chat question.

Before, the chat asked the RAG for its best 5 passages over the whole scope and
then took out our own earlier outputs (the save folder, the task results): a
saved answer to the same question, the best match of all, left the context
empty ("nothing found", the J45 swing), and the passages of one case came mixed
with another's ("UC11" answered from UC01's files): a code or a folder the
question writes did not count, only a whole file name did.

Now, deterministically and inside the scope the caller passes:

- the files the question names (named_files) are searched, as before;
- a code the question writes ("UC11", "K-1042") that is the code group of files
  or the code of a folder ("UC11__karbantartas.xlsx", "UC11_Gyartas/"), or a
  folder name (named_files.folders): the search runs on those files only
  (`basis` code / folder), in batches of the RAG's source_paths limit; nothing
  found there is answered as not found, never from another case's files;
- otherwise one wider search (POOL_K passages), our own outputs and hidden files
  taken out BEFORE the cut; the task proposal's weighing picks the files
  (office_suggest.propose: the names, folders, table headers and period of the
  files with those passages, by unit, R-M6) and the search runs on them
  (`basis` focus). When it picks nothing, the wide search's best passages go
  (`basis` search).

The order is the RAG's (stable for one index); the batches go in path order and
are merged by score, then path and chunk id. Nothing here widens the scope: every file comes
from `files` (the caller's scope, its ACL already applied) and every passage
passes `keep`.
"""
import re
import unicodedata

import named_files
import office_suggest

# The RAG's /rag/search_context takes at most this many source paths.
BATCH = 20
# A focus of more files is searched in at most this many batches; a larger one
# is narrowed from the wide search instead.
MAX_BATCHES = 5
# The wide search of a question that names nothing.
POOL_K = 20
POOL_TOKENS = 16000
# R-K11: what the chat's searches ask the RAG for besides the question: the
# keyword search by word stems ("vivesecboxon" finds "ViVeSecBox").
SEARCH_OPTIONS = {"lexical_stems": True}

BASIS_NAMED, BASIS_CODE, BASIS_FOLDER = "named", "code", "folder"
BASIS_FOCUS, BASIS_SEARCH = "focus", "search"

_CODE_TEXT = re.compile(r"(?<![a-z0-9])([a-z]{1,6})[ \-]?(\d{1,6})([a-z][a-z0-9]{0,5})?(?![a-z0-9])")
_CODE_KEY = re.compile(r"^([a-z]{1,6})-?(\d{1,6})([a-z0-9]*)$")
_NOT_CODE = re.compile(r"^(?:q[1-4]|h[12]|kw?\d{1,2}|w\d{1,2}|v\d+|(?:19|20)\d{2}|"
                       r"iso\d+|en\d+|din\d+|pdf|xlsx?|docx?|csv)$")


def estimate_tokens(text):
    """The RAG's own context budget estimate (rag_service/store.py)."""
    return int(len((text or "").split()) * 1.3) + 1


def _key(code):
    """(letters, number, suffix) of a code ("uc03v2" -> ("uc", 3, "v2")), or None."""
    match = _CODE_KEY.match(code or "")
    if not match or _NOT_CODE.match(code):
        return None
    return match.group(1), int(match.group(2)), match.group(3) or ""


def question_codes(question):
    """The codes the question writes, as keys: "UC11", "UC 3", "K-1042". With a
    space between the letters and the digits only in capitals ("UC 3", not "a 3")."""
    text = office_suggest.fold(question or "")
    original = unicodedata.normalize("NFKD", question or "")
    original = "".join(ch for ch in original if not unicodedata.combining(ch))
    out = []
    for match in _CODE_TEXT.finditer(text):
        letters, digits, suffix = match.group(1), match.group(2), match.group(3) or ""
        joined = letters + digits + suffix
        if _NOT_CODE.match(joined) or _NOT_CODE.match(letters + digits):
            continue
        written = original[match.start(1):match.end(1)] if len(original) == len(text) else ""
        if match.group(0)[len(letters):len(letters) + 1] == " " and not written.isupper():
            continue
        key = (letters, int(digits), suffix)
        if key not in out:
            out.append(key)
    return out


def _codes_of(path, roots, shared=frozenset()):
    """The code keys of a file: its own code when it names a group (written with a
    double underscore, "UC11__lapok.xlsx", or shared by two files of its folder:
    `shared` units), and every code of its folders ("UC11_Gyartas", "v1-UC03"). A
    product code on one file ("HX-500_kezikonyv.pdf") is not a group."""
    keys = set()
    name = path.rsplit("/", 1)[-1]
    code = office_suggest.group_code(path)
    if code and ("__" in name or office_suggest.unit(path) in shared):
        key = _key(code)
        if key:
            keys.add(key)
    for segment in [s for s in relative_folder(path, roots).split("/") if s]:
        folded = office_suggest.fold(segment)
        for token in {office_suggest.group_code(segment) or ""} | set(
                re.split(r"[\s_.\-]+", folded)):
            key = _key(token)
            if key:
                keys.add(key)
    return keys


def _matches(asked, held):
    """A code the question writes matches a file's code: the same letters and
    number, and the same suffix when the question writes one."""
    return any(a[0] == h[0] and a[1] == h[1] and (not a[2] or a[2] == h[2])
               for a in asked for h in held)


def focus(question, files, roots):
    """The files the question points to by a code or a folder name, inside
    `files`: (files, basis, labels), or ([], None, []) when it names none."""
    asked = question_codes(question)
    by_code = []
    if asked:
        count = {}
        for path in files:
            count[office_suggest.unit(path)] = count.get(office_suggest.unit(path), 0) + 1
        shared = {unit for unit, n in count.items() if unit[1] and n >= 2}
        by_code = [p for p in files if _matches(asked, _codes_of(p, roots, shared))]
    folders = named_files.folders(question, roots, files)
    by_folder = [p for p in files if any(p.startswith(f + "/") for f in folders)]
    if by_code and by_folder:
        both = [p for p in by_code if p in set(by_folder)]
        chosen = both or sorted(set(by_code) | set(by_folder))
        basis = BASIS_CODE
    elif by_code:
        chosen, basis = by_code, BASIS_CODE
    elif by_folder:
        chosen, basis = by_folder, BASIS_FOLDER
    else:
        return [], None, []
    chosen = sorted(set(chosen))
    return chosen, basis, folders_of(chosen, roots)


def relative_folder(path, roots):
    """The folder of `path` relative to its drive ("" at a drive's root)."""
    folder = office_suggest.parent(path)
    for root in sorted((str(r).rstrip("/") for r in roots or ()), key=len, reverse=True):
        if folder == root:
            return ""
        if folder.startswith(root + "/"):
            return folder[len(root) + 1:]
    return folder


def folders_of(paths, roots):
    """The folders of `paths`, relative to their drive ("" for a drive's root)."""
    return sorted({relative_folder(p, roots) for p in paths})


def _cut(contexts, top_k, max_tokens):
    """The RAG's own cut: best first, a passage over the budget skipped, at most top_k."""
    out, used = [], 0
    for context in contexts:
        est = estimate_tokens(context.get("text"))
        if out and used + est > max_tokens:
            continue
        used += est
        out.append(context)
        if len(out) >= top_k:
            break
    return out


def _searched_in(search, question, top_k, max_tokens, paths):
    """The best passages of `paths`, searched in batches of BATCH files and merged
    by score; None when there are too many files to search in batches."""
    paths = sorted(paths)
    if len(paths) > BATCH * MAX_BATCHES:
        return None
    if len(paths) <= BATCH:
        return search(question, top_k, max_tokens, paths)
    found = []
    for start in range(0, len(paths), BATCH):
        found += search(question, top_k, max_tokens, paths[start:start + BATCH])
    found.sort(key=lambda c: (-(c.get("score") or 0.0), c.get("source_path") or "",
                              str(c.get("chunk_id") or "")))
    return _cut(found, top_k, max_tokens)


def proposed(question, pool, files, roots, headers=None):
    """The files the task proposal's weighing (office_suggest.propose: names,
    folders, table headers, period, the pool's passages) picks for the question."""
    proposal = office_suggest.propose(question, roots, files,
                                      [c.get("source_path") for c in pool
                                       if c.get("source_path")],
                                      max_files=BATCH * MAX_BATCHES,
                                      max_total=BATCH * MAX_BATCHES, headers=headers)
    return proposal.get("files") or []


def _within(search, question, top_k, max_tokens, paths, wide=None):
    """The best passages of `paths`: searched in batches, or, for too many files,
    taken from the wide search (`wide`, else one made here)."""
    found = _searched_in(search, question, top_k, max_tokens, paths)
    if found is not None:
        return found
    if wide is None:
        wide = search(question, max(POOL_K, top_k), POOL_TOKENS, None)
    inside = set(paths)
    return _cut([c for c in wide if c.get("source_path") in inside], top_k, max_tokens)


def retrieve(question, search, top_k, max_tokens, files, roots, named=(), keep=None,
             headers=None, naming=None):
    """The passages of an Office chat question: (contexts, info).

    `search(question, top_k, max_tokens, source_paths)` is the RAG's
    /rag/search_context for the caller (scope, ACL), returning its contexts;
    `files` every file of the scope the caller may see, our own outputs left
    out; `named` the files the question names or the user selected; `keep(path)`
    False for a passage that must not reach the model (our own earlier output,
    a hidden file); `headers` ({path: header lines}, or a function returning
    them, called only when the proposal's weighing runs); `naming` the text the
    codes and folder names are looked for in (default: the question).
    info: {basis, folders, codes, units}: `folders` (relative to the drive) say
    where the passages were searched when the search was narrowed."""
    keep = keep or (lambda path: True)
    named = [str(p) for p in named or () if p]
    if named:
        contexts = search(question, top_k, max_tokens, named)
        return contexts, {"basis": BASIS_NAMED, "folders": [], "codes": [], "units": 0}
    naming = naming or question
    chosen, basis, folders = focus(naming, files, roots)
    info = {"basis": basis, "folders": folders, "units": 0,
            "codes": ["%s%02d%s" % key for key in question_codes(naming)] if chosen else []}
    if chosen:
        # The named place only: nothing found there is said as such (where it was
        # searched), never answered from another case's files.
        found = _within(search, question, top_k, max_tokens, chosen)
        return [c for c in found if keep(c.get("source_path"))], info
    wide = search(question, max(POOL_K, top_k), POOL_TOKENS, None)
    pool = [c for c in wide if keep(c.get("source_path"))]
    if callable(headers):
        headers = headers()
    picked = proposed(naming, pool, files, roots, headers)
    if picked:
        found = [c for c in _within(search, question, top_k, max_tokens, picked, wide)
                 if keep(c.get("source_path"))]
        if found:
            info.update(basis=BASIS_FOCUS, folders=folders_of(picked, roots),
                        units=len({office_suggest.unit(p) for p in picked}))
            return found, info
    info["basis"] = BASIS_SEARCH
    return _cut(pool, top_k, max_tokens), info
