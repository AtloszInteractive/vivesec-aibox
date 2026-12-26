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

The weighing's pick is a guess, never a limit (test 8, X17: "lejártáig" matched
the "Lejárat" column of a contract list, and a certificate question was searched
in the legal folder only): it is dropped for the wide search when a passage of
the wide search outside it writes clearly more of the question's terms (names,
codes, words) than the best passage inside it (`fallback` uncertain), or when
the wide search's best passage lies outside it and writes as many of the
question's terms as the best one inside (`fallback` weak, X39: a file name
matched, the answer was elsewhere); the service asks once more over the wide
search when the answer from it is "not found", or uncited and naming the focus
folder (`widen`, `fallback` not_found).

A question that sets kinds of documents beside each other (test 9, X42: "Does
the invoice match the fee table?", office_suggest.DOC_KINDS) gets KIND_PASSAGES
passages of each kind the focus holds files of, searched on those files, the
weakest other passages making room within top_k and the budget.

A document the drive holds in the question's language and in another one (test 11,
AA9: the Hungarian and the English contract of a demo on one drive) counts once: a
passage of the other language whose file is a translation of a file in the question's
language (translations) gives its place to the next passage, so the two languages do not
share top_k and the later clauses are not cut.

The order is the RAG's (stable for one index); the batches go in path order and
are merged by score, then path and chunk id. Nothing here widens the scope: every file comes
from `files` (the caller's scope, its ACL already applied) and every passage
passes `keep`.
"""
import re
import unicodedata

import named_files
import office_suggest
import secondary_source

# The RAG's /rag/search_context takes at most this many source paths.
BATCH = 20
# A focus of more files is searched in at most this many batches; a larger one
# is narrowed from the wide search instead.
MAX_BATCHES = 5
# The wide search of a question that names nothing.
POOL_K = 20
POOL_TOKENS = 16000
# X42: the passages a kind of document the question sets beside another one
# (office_suggest.DOC_KINDS) gets at least, when the focus holds files of it.
KIND_PASSAGES = 2
# The adapter cuts a wide 20-passage pool to the final chat size again. Match the
# RAG's default closeness so three passages of one file do not crowd out the
# question's second document in a final top 8.
DOCUMENT_SPREAD_MARGIN = 0.08
# AK13: how much of a passage its language is told from.
PASSAGE_SAMPLE = 2000
# R-K11: what the chat's searches ask the RAG for besides the question: the
# keyword search by word stems ("vivesecboxon" finds "ViVeSecBox").
SEARCH_OPTIONS = {"lexical_stems": True}

BASIS_NAMED, BASIS_CODE, BASIS_FOLDER = "named", "code", "folder"
BASIS_FOCUS, BASIS_SEARCH = "focus", "search"
# Why a weighed focus gave way to the wide search (X17).
FALLBACK_UNCERTAIN, FALLBACK_NOT_FOUND = "uncertain", "not_found"
FALLBACK_WEAK = "weak"
# A passage outside the weighed focus that writes this many more of the question's
# terms than the best one inside makes the focus uncertain.
TERM_MARGIN = 2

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


def _cut(contexts, top_k, max_tokens, spread=True):
    """The RAG's own cut: best first, a passage over the budget skipped, at most top_k;
    a presentation's or summary's passage after the primary ones (source_kind, 40/7)."""
    contexts = secondary_source.primary_first(contexts, top_k)
    if spread and top_k >= 6 and len(contexts) > top_k:
        cap = 1
        chosen = list(range(top_k))
        counts = {}
        for i in chosen:
            path = contexts[i].get("source_path")
            counts[path] = counts.get(path, 0) + 1
        best = max(float(contexts[i].get("score") or 0.0) for i in chosen)
        for i in range(top_k, len(contexts)):
            crowded = [path for path, count in counts.items() if count > cap]
            path = contexts[i].get("source_path")
            if (not crowded or path in counts
                    or float(contexts[i].get("score") or 0.0) < best - DOCUMENT_SPREAD_MARGIN):
                continue
            source = max(crowded, key=lambda value: counts[value])
            drop = max(j for j in chosen if contexts[j].get("source_path") == source)
            chosen.remove(drop)
            counts[source] -= 1
            chosen.append(i)
            counts[path] = 1
        picked = set(chosen)
        contexts = [contexts[i] for i in sorted(picked)] + [
            context for i, context in enumerate(contexts) if i not in picked]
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


def _searched_in(search, question, top_k, max_tokens, paths, spread=True):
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
    return _cut(found, top_k, max_tokens, spread)


def proposed(question, pool, files, roots, headers=None, lang_of=None, subject=None):
    """The files the task proposal's weighing (office_suggest.propose: names,
    folders, table headers, period, the pool's passages, their scores and, with
    `lang_of`, their language against the question's, AK13) picks for the question;
    `subject` the passages of the search for its subject words alone (AL9)."""
    pool = [c for c in pool if c.get("source_path")]
    return office_suggest.propose(question, roots, files,
                                  [c.get("source_path") for c in pool],
                                  max_files=BATCH * MAX_BATCHES,
                                  max_total=BATCH * MAX_BATCHES, headers=headers,
                                  content_scores=scores_of(pool),
                                  content_foreign=foreign(question, pool, lang_of),
                                  content_texts=[c.get("text") or "" for c in pool],
                                  subject_passages=[(c.get("source_path"), c.get("text") or "")
                                                    for c in subject or ()
                                                    if c.get("source_path")],
                                  asked_language=lang_of(question or "") if lang_of else None
                                  ).get("files") or []


def scores_of(contexts):
    """The vector score of each passage, or None when one lacks it."""
    scores = [c.get("score") for c in contexts]
    return scores if scores and all(isinstance(s, (int, float)) for s in scores) else None


def foreign(question, contexts, lang_of):
    """[True for a passage that stands office_suggest.FOREIGN_PENALTY lower for its
    language], or None when the question's language is not known (AK13): one written
    in another language than `question` whose unit is a copy of one written in it
    (counterparts, AL2), or whose unit matches the question only weakly (its best
    passage below CLEAR_SCORE). A matter only another language holds and clearly
    matches keeps its score. A passage's language is its unit's (office_suggest.unit:
    a folder, or a code group of it): the one most of the unit's passages are written
    in, none on a tie; a short passage of terms alone (a policy's "Zahlungsziel
    höchstens 45 Tage") says too little on its own."""
    if lang_of is None or not contexts:
        return None
    asked = lang_of(question or "")
    if not asked:
        return None

    def key_of(context):
        return office_suggest.unit(context.get("source_path") or "")
    language = _languages(contexts, key_of, lang_of)
    copies = counterparts(contexts, key_of, language, asked)
    best = {}
    for context in contexts:
        try:
            score = float(context.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        best[key_of(context)] = max(best.get(key_of(context), 0.0), score)
    return [key_of(c) in copies or (language.get(key_of(c), asked) != asked
                                    and best[key_of(c)] < CLEAR_SCORE)
            for c in contexts]


def _languages(contexts, key_of, lang_of):
    """{key: the language most passages of the key's group are written in} (none on a
    tie)."""
    votes = {}
    for context in contexts:
        written = lang_of((context.get("text") or "")[:PASSAGE_SAMPLE])
        if written:
            count = votes.setdefault(key_of(context), {})
            count[written] = count.get(written, 0) + 1
    language = {}
    for key, count in votes.items():
        ranked = sorted(count.values(), reverse=True)
        if len(ranked) == 1 or ranked[0] > ranked[1]:
            language[key] = max(count, key=count.get)
    return language


# AL2 (test 22, reseller pack v3): English questions on a drive with the pack in Hungarian
# only and English test folders beside it got "not found" 8 times of 14 (2 of 14 before
# AK13): the language weighing of AK13 set the pack FOREIGN_PENALTY lower than any English
# folder, whatever it held, and the chat's coherence left the pack out. A folder in another
# language gives way (coherent) only to its copy, a group written in the answer's language
# when the two share COUNTERPART_FIGURES distinctive figures (a date, a clause number "4.3", a
# decimal, a figure of three digits or more: the drivers' expiry dates, the contract's
# clauses), or a file name but for its language mark. Any other unit in another language
# stands lower only while it matches the request weakly, its best passage below
# CLEAR_SCORE (the bge-m3 calibration of confidence.SIM_MID: a short German question
# "Was hat sich in der zweiten Fassung geändert?" scored every folder 0.37-0.45, and the
# language picked the German contracts); the pack's passages for the English questions
# scored 0.50-0.78.
COUNTERPART_FIGURES = 2
CLEAR_SCORE = 0.55
_DISTINCT_FIGURE = re.compile(r"\d[.,:/\-]\d|\d{3}")


def _distinct_figures(texts):
    return {f.rstrip("%") for text in texts for f in figures(text)
            if _DISTINCT_FIGURE.search(f)}


def counterparts(contexts, key_of, language, lang):
    """The keys of `contexts`' groups written in another language than `lang` whose
    copy, a group written in `lang`, is among them (see COUNTERPART_FIGURES)."""
    texts, names = {}, {}
    for context in contexts:
        key = key_of(context)
        texts.setdefault(key, []).append(context.get("text") or "")
        name = _name_key(context.get("source_path") or "")
        if name:
            names.setdefault(key, set()).add(name)
    native = [k for k in texts if language.get(k) == lang]
    if not native:
        return set()
    held = {k: _distinct_figures(texts[k]) for k in native}
    out = set()
    for key in texts:
        if not language.get(key) or language[key] == lang:
            continue
        own = _distinct_figures(texts[key])
        if any(len(own & held[n]) >= COUNTERPART_FIGURES or names.get(key, set()) & names.get(n, set())
               for n in native):
            out.add(key)
    return out


def _within(search, question, top_k, max_tokens, paths, wide=None):
    """The best passages of `paths`: searched in batches, or, for too many files,
    taken from the wide search (`wide`, else one made here)."""
    found = _searched_in(search, question, top_k, max_tokens, paths, spread=False)
    if found is not None:
        return found
    if wide is None:
        wide = search(question, max(POOL_K, top_k), POOL_TOKENS, None)
    inside = set(paths)
    return _cut([c for c in wide if c.get("source_path") in inside], top_k, max_tokens, False)


def _each_kind(naming, search, question, top_k, max_tokens, paths, found, keep, roots):
    """The passages with KIND_PASSAGES at least of each kind of document the
    question sets side by side ("Does the invoice match the fee table?", X42),
    when `paths` hold files of it: the invoice's passages outscored the fee
    table's, and the model compared the invoice with nothing. A kind's passages
    are searched in its files only and take the place of the weakest passages
    no other kind needs; top_k and the token budget still hold."""
    asked = office_suggest.doc_kinds(naming)
    if len(asked) < 2 or not found:
        return found
    kinds = {path: office_suggest.file_kinds(path, roots) for path in paths}
    out = list(found)
    for kind in asked:
        theirs = sorted(p for p in paths if kind in kinds[p])
        if not theirs or any(c.get("source_path") in set(theirs) for c in out):
            continue
        extra = [c for c in search(question, KIND_PASSAGES, max_tokens, theirs[:BATCH])
                 if keep(c.get("source_path")) and c.get("source_path") in set(theirs)]
        for context in extra[:KIND_PASSAGES]:
            out = _make_room(out, top_k, max_tokens - estimate_tokens(context.get("text")),
                             asked, kinds)
            if out is None:
                return found
            out.append(context)
    return out


def _make_room(contexts, top_k, budget, asked, kinds):
    """`contexts` less their weakest passages, none a kind of `asked` needs as its
    last, until one more fits top_k and `budget` tokens (None when it cannot)."""
    out = list(contexts)

    def needed(i):
        path = out[i].get("source_path")
        return any(kind in kinds.get(path, ()) and
                   not any(kind in kinds.get(c.get("source_path"), ())
                           for j, c in enumerate(out) if j != i)
                   for kind in asked)

    while out and (len(out) >= top_k or
                   sum(estimate_tokens(c.get("text")) for c in out) > budget):
        weakest = [i for i in range(len(out)) if not needed(i)]
        if not weakest:
            return None
        del out[weakest[-1]]
    return out if budget >= 0 else None


def retrieve(question, search, top_k, max_tokens, files, roots, named=(), keep=None,
             headers=None, naming=None, lang=None, lang_of=None, retarget=None):
    """The passages of an Office chat question: (contexts, info).

    `search(question, top_k, max_tokens, source_paths)` is the RAG's
    /rag/search_context for the caller (scope, ACL), returning its contexts;
    `files` every file of the scope the caller may see, our own outputs left
    out; `named` the files the question names or the user selected; `keep(path)`
    False for a passage that must not reach the model (our own earlier output,
    a hidden file); `headers` ({path: header lines}, or a function returning
    them, called only when the proposal's weighing runs); `naming` the text the
    codes and folder names are looked for in (default: the question); `lang` the
    answer's language and `lang_of(text)` the language a text is written in (both
    given: a translation of a file in `lang` gives way, see translations);
    `retarget(contexts)`: given the passages of the first search, the search to
    run instead (the question in their language too, AJ16), or (that search, the
    question's text in their language), or None; when it gives one, the first search
    is made again with it, and the text weighs the files and terms with the question.
    info: {basis, folders, codes, units}: `folders` (relative to the drive) say
    where the passages were searched when the search was narrowed; `translations`
    how many passages of a translation gave way; `strays` how many passages of a
    folder beside the main ones did (coherent)."""
    keep = keep or (lambda path: True)
    also = []

    def first(run):
        """run(search) once more with the retargeted search, when there is one."""
        nonlocal search
        found = run(search)
        other = retarget([c for c in found if keep(c.get("source_path"))]) if retarget else None
        if other is None:
            return found
        search, text = other if isinstance(other, tuple) else (other, "")
        if text:
            also.append(text)
        return run(search)
    named = [str(p) for p in named or () if p]
    if named:
        contexts = first(lambda s: s(question, top_k, max_tokens, named))
        return contexts, {"basis": BASIS_NAMED, "folders": [], "codes": [], "units": 0}
    naming = naming or question
    chosen, basis, folders = focus(naming, files, roots)
    info = {"basis": basis, "folders": folders, "units": 0,
            "codes": ["%s%02d%s" % key for key in question_codes(naming)] if chosen else []}
    if chosen:
        # The named place only: nothing found there is said as such (where it was
        # searched), never answered from another case's files.
        found = first(lambda s: _within(s, question, top_k, max_tokens, chosen))
        found = [c for c in found if keep(c.get("source_path"))]
        if found and translations(found, lang, lang_of):
            more = _within(search, question, min(POOL_K, 2 * top_k), max_tokens, chosen)
            found = _one_language([c for c in more if keep(c.get("source_path"))],
                                  top_k, max_tokens, lang, lang_of, info, spread=False)
        return _each_kind(naming, search, question, top_k, max_tokens, chosen, found,
                          keep, roots), info
    wide = first(lambda s: s(question, max(POOL_K, top_k), POOL_TOKENS, None))
    pool = [c for c in wide if keep(c.get("source_path"))]
    group_of = grouping(files, roots)
    if callable(headers):
        headers = headers()
    # AJ16: the question's terms are weighed in the passages' language too (the
    # retargeted search's text) when the weighed focus is checked: an English
    # question's words match only the English folders' passages. Each text is
    # checked on its own (a translation's function words would blur the question's
    # terms), and a focus doubtful in either gives way. The pick itself stays the
    # question's.
    weighing = "\n".join([naming] + also)
    # AL9: the question's subject words searched alone, their passages' words weighed
    subject_text = office_suggest.subject_query(naming)
    subject = []
    if subject_text:
        try:
            subject = [c for c in search(subject_text, POOL_K, POOL_TOKENS, None)
                       if keep(c.get("source_path"))]
        except TimeoutError:
            raise
        except Exception:  # noqa: BLE001 -- the weighing goes on without them
            subject = []
    picked = proposed(naming, pool, files, roots, headers, lang_of, subject)
    if picked:
        found = [c for c in _within(search, question, top_k, max_tokens, picked, wide)
                 if keep(c.get("source_path"))]
        if found and any(uncertain(text, found, pool, picked) for text in [naming] + also):
            info["fallback"] = FALLBACK_UNCERTAIN
        elif found and any(weak(text, found, pool, picked) for text in [naming] + also):
            info["fallback"] = FALLBACK_WEAK
        elif found:
            info.update(basis=BASIS_FOCUS, folders=folders_of(picked, roots),
                        units=len({office_suggest.unit(p) for p in picked}))
            gone = {id(c) for c in translations(found + pool, lang, lang_of)}
            if any(id(c) in gone for c in found) or strays(found, group_of, weighing)[0]:
                inside, seen = set(picked), {_passage_key(c) for c in found}
                found = _one_language(
                    found + [c for c in pool if c.get("source_path") in inside
                             and _passage_key(c) not in seen],
                    top_k, max_tokens, lang, lang_of, info, group_of, weighing, False)
            return _each_kind(naming, search, question, top_k, max_tokens, picked, found,
                              keep, roots), info
    info["basis"] = BASIS_SEARCH
    return _one_language(pool, top_k, max_tokens, lang, lang_of, info, group_of,
                         weighing), info


def widen(question, search, top_k, max_tokens, keep=None, lang=None, lang_of=None,
          files=None, roots=None):
    """The wide search's best passages over the caller's whole scope (`basis`
    search): what a weighed focus falls back to when its answer is "not found".
    With the scope's `files` (and drive `roots`), its strays give way (coherent)."""
    keep = keep or (lambda path: True)
    wide = search(question, max(POOL_K, top_k), POOL_TOKENS, None)
    pool = [c for c in wide if keep(c.get("source_path"))]
    info = {"basis": BASIS_SEARCH, "folders": [], "codes": [], "units": 0,
            "fallback": FALLBACK_NOT_FOUND}
    group_of = grouping(files, roots) if files else None
    return _one_language(pool, top_k, max_tokens, lang, lang_of, info, group_of,
                         question), info


# AA9 (test 11, .54 demo 08): the drive of a Hungarian partner holds the demo's
# documents in Hungarian and in English. Asked in Hungarian, the English contract's
# passages took half of top_k and three of the nine clauses were cut; in English (a drive
# with the English set only) all nine came. A passage in another language than the
# answer's gives way when its file is a translation of a file in the answer's language
# among the candidates: the same file name but for its language mark ("_EN", "Angol"),
# or every figure of the passage (at least TWIN_FIGURES of them: clause numbers,
# amounts, days) written in that file's passages too, and no other version or date in
# its name. A changed clause has a figure of its own and stays; a document only the other
# language holds stays.
TWIN_FIGURES = 3
_LANG_MARKS = frozenset((
    "en", "eng", "english", "angol", "hu", "hun", "hungarian", "magyar", "de", "deu", "ger",
    "german", "deutsch", "nemet", "da", "dan", "danish", "dansk"))
_VERSION_MARK = re.compile(r"(?<![a-z0-9])(v\d+|(?:19|20)\d{2}(?:[-_.]\d{2}){0,2})(?![0-9])")
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?![\d])")
_FIGURE = re.compile(r"\d+(?:[.,:/\-]\d+)*%?")


def _passage_key(context):
    return (context.get("source_path"), str(context.get("chunk_id")), context.get("text"))


def figures(text):
    """The figures of a text that a translation writes the same way: clause numbers
    ("9.2"), amounts ("1 200 000" and "1,200,000" alike), days, percentages. A digit alone
    and a bare year say nothing of the document and are left out."""
    text = _THOUSANDS.sub(lambda m: re.sub(r"\D", "", m.group(0)), text or "")
    out = set()
    for match in _FIGURE.finditer(text):
        figure = match.group(0)
        if re.fullmatch(r"\d", figure) or re.fullmatch(r"(?:19|20)\d{2}", figure):
            continue
        out.add(re.sub(r"(?<=\d),(?=\d)", ".", figure))
    return out


def _name_key(path):
    """A file's name less its extension and its language marks, folded."""
    name = office_suggest.fold((path or "").rsplit("/", 1)[-1].rsplit(".", 1)[0])
    return "-".join(t for t in re.split(r"[\s_.\-]+", name) if t and t not in _LANG_MARKS)


def _versions(path):
    return set(_VERSION_MARK.findall(office_suggest.fold((path or "").rsplit("/", 1)[-1])))


def translations(contexts, lang, lang_of):
    """The passages of `contexts` that give way to the answer's language `lang` (see
    TWIN_FIGURES): [] without `lang` or `lang_of`, or when no file is written in it."""
    if not lang or lang_of is None or not contexts:
        return []
    by_file = {}
    for context in contexts:
        by_file.setdefault(context.get("source_path") or "", []).append(context)
    language = {path: lang_of(" ".join(c.get("text") or "" for c in passages)[:4000]) or ""
                for path, passages in by_file.items()}
    native = [path for path in by_file if language[path] == lang]
    if not native:
        return []
    held = {path: set().union(*(figures(c.get("text")) for c in by_file[path]))
            for path in native}
    out = []
    for path, passages in by_file.items():
        if not language[path] or language[path] == lang:
            continue
        key, versions = _name_key(path), _versions(path)
        twins = [n for n in native
                 if not (versions and _versions(n) and versions != _versions(n))]
        if key and any(_name_key(n) == key for n in twins):
            out += passages
            continue
        for context in passages:
            own = figures(context.get("text"))
            if len(own) >= TWIN_FIGURES and any(own <= held[n] for n in twins):
                out.append(context)
    return out


def _one_language(contexts, top_k, max_tokens, lang, lang_of, info, group_of=None,
                  question=None, spread=True):
    """_cut of `contexts` with the passages of a translation (translations) left out;
    info["translations"] says how many when any. With `group_of`, the cut is
    coherent()'s."""
    gone = {id(c) for c in translations(contexts, lang, lang_of)}
    if gone:
        info["translations"] = len(gone)
    kept = [c for c in contexts if id(c) not in gone]
    if group_of is not None:
        return coherent(kept, top_k, max_tokens, group_of, question, info, lang, lang_of, spread)
    return _cut(kept, top_k, max_tokens, spread)


# AJ16 (test 20, a reseller pack of 144 files on a drive of 470): a proxy question got
# a test folder's program settings beside the pack's FAQ, a passage that wrote the
# question's word many times (the keyword search) but stood far from it by meaning. The
# passages of an answer come from one or two main folders: the one most of them come
# from and the one of the passage nearest the question by meaning (its `score`). A
# folder with a single passage that stands STRAY_MARGIN or more below the main folders'
# best by score, and writes no more of the question's terms than their passages, is a
# stray: it gives its place to the next passage of a main folder (none when there is
# none). The folders are the first ones below the deepest folder holding every file of
# the scope (grouping), so the sub-folders of one pack count as one.
STRAY_MARGIN = 0.05


def _segments(folder):
    return [s for s in (folder or "").split("/") if s]


def grouping(files, roots=()):
    """group_of(path): the folder a passage counts for (see STRAY_MARGIN): the first
    folder below the deepest one that holds every file of the scope's `files` on the
    passage's drive (`roots`)."""
    roots = sorted({str(r).rstrip("/") for r in roots or () if r}, key=len, reverse=True)

    def root_of(path):
        return next((r for r in roots if path == r or path.startswith(r + "/")), "")
    held = {}
    for path in files or ():
        held.setdefault(root_of(str(path)), []).append(
            _segments(office_suggest.parent(str(path))))
    depth = {}
    for root, folders in held.items():
        shortest, level = min(len(f) for f in folders), 0
        while level < shortest and all(f[level] == folders[0][level] for f in folders):
            level += 1
        depth[root] = level

    def group_of(path):
        path = path or ""
        root = root_of(path)
        level = depth.get(root, len(_segments(root)))
        return "/".join(_segments(office_suggest.parent(path))[:level + 1])
    return group_of


def strays(contexts, group_of, question=None):
    """The passages of `contexts` that are strays (STRAY_MARGIN), as a set of id()s,
    and the main folders."""
    groups = [group_of(c.get("source_path") or "") for c in contexts]
    count = {}
    for group in groups:
        count[group] = count.get(group, 0) + 1
    if len(count) < 2:
        return set(), set(count)
    score = [float(c.get("score") or 0.0) for c in contexts]
    most = min(count, key=lambda g: (-count[g], groups.index(g)))
    nearest = groups[max(range(len(contexts)), key=lambda i: (score[i], -i))]
    main = {most, nearest}
    best = max(s for s, g in zip(score, groups) if g in main)
    terms = question_terms(question) if question else ([], [])
    held = max(_shared(terms, c.get("text")) for c, g in zip(contexts, groups) if g in main) \
        if terms[0] or terms[1] else 0
    out = set()
    for context, group, value in zip(contexts, groups, score):
        if (group not in main and count[group] == 1 and value < best - STRAY_MARGIN
                and (not (terms[0] or terms[1]) or _shared(terms, context.get("text")) <= held)):
            out.add(id(context))
    return out, main


def coherent(contexts, top_k, max_tokens, group_of, question=None, info=None, lang=None,
             lang_of=None, spread=True):
    """_cut of `contexts` (best first) with its strays left out, their places going to
    the next passages of the main folders; info["strays"] says how many when any. With
    the answer's language `lang` and `lang_of`, a main folder written in another
    language gives way to one written in `lang` (other_language); info["other_language"]
    says how many passages."""
    first = _cut(contexts, top_k, max_tokens, spread)
    gone, main = strays(first, group_of, question)
    other = other_language(first, group_of, lang, lang_of)
    if other:
        dropped = {id(c) for c in first if group_of(c.get("source_path") or "") in other}
        gone = gone | dropped
        main = (main | {group_of(c.get("source_path") or "") for c in first}) - other
        if info is not None:
            info["other_language"] = len(dropped)
    if not gone:
        return first
    if info is not None and gone - (dropped if other else set()):
        info["strays"] = len(gone - (dropped if other else set()))
    chosen = {id(c) for c in first}
    return _cut([c for c in contexts if id(c) not in gone and (
        id(c) in chosen or group_of(c.get("source_path") or "") in main)], top_k, max_tokens,
                spread)


def other_language(contexts, group_of, lang, lang_of):
    """AK13 (test 21): the folders of `contexts` that give way to a folder written in
    the answer's language `lang`: a German question about contract versions got the
    passages of the German contracts and of the drive's Hungarian copy of the case
    beside them, and the answer mixed EUR and Ft. A folder whose passages are written
    mostly in another language gives way when a folder in `lang` is its copy
    (counterparts, AL2) and stands no more than office_suggest.FOREIGN_PENALTY below it
    by score; a matter only another language holds, or one clearly nearer, stays (AJ16).
    A folder's language is the one most of its passages are written in."""
    if not lang or lang_of is None:
        return set()
    best = {}
    for context in contexts:
        group = group_of(context.get("source_path") or "")
        best[group] = max(best.get(group, 0.0), float(context.get("score") or 0.0))

    def key_of(context):
        return group_of(context.get("source_path") or "")
    language = _languages(contexts, key_of, lang_of)
    native = [g for g in best if language.get(g) == lang]
    if not native:
        return set()
    near = max(best[g] for g in native)
    # AL2: only a copy of a matter the answer's language holds gives way
    return {g for g in counterparts(contexts, key_of, language, lang)
            if best[g] - office_suggest.FOREIGN_PENALTY <= near}


def question_terms(question):
    """The terms a passage can share with the question: its words that can name
    something (office_suggest.keywords; AL9: no word of its frame, "listát", "napban",
    "Kinek"), each word once whatever its forms ("changed", "changes", AK13), and its
    codes ("d207")."""
    words = [w for w in office_suggest.keywords(question)
             if w not in office_suggest._TASK_VERBS and not office_suggest.frame_word(w)]
    family = office_suggest._families(words)
    return [w for w in words if family[w] == w], question_codes(question)


def _shared(terms, text):
    """How many of the question's `terms` a passage's text writes."""
    words, codes = terms
    folded = office_suggest.fold(text or "")
    tokens = set(t for t in re.split(r"[\W_]+", folded) if t)
    count = sum(1 for w in words if any(office_suggest._same_word(w, t) for t in tokens))
    if codes:
        held = {(m.group(1), int(m.group(2))) for m in _CODE_TEXT.finditer(folded)}
        count += sum(1 for key in codes if (key[0], key[1]) in held)
    return count


def uncertain(question, found, pool, picked):
    """Is the weighed focus a doubtful guess? A passage of the wide search outside
    the picked files writes at least TERM_MARGIN more of the question's terms than
    the best passage found inside them (X17: the certificate list names the
    person, the ID and the licence; the contracts only "lejárat")."""
    terms = question_terms(question)
    if not terms[0] and not terms[1]:
        return False
    inside = set(picked)
    best_in = max([_shared(terms, c.get("text")) for c in found] or [0])
    # 41/4: a guide writes the question itself, every term of it; it says nothing of
    # where the answer lies.
    best_out = max([_shared(terms, c.get("text")) for c in pool
                    if c.get("source_path") not in inside
                    and not secondary_source.says_nothing_of_place(c)] or [0])
    return best_out >= best_in + TERM_MARGIN


def weak(question, found, pool, picked):
    """Does the weighed focus stand on names rather than on the passages? The wide
    search's best passage lies outside the picked files and writes at least as many
    of the question's terms as the best passage inside them (X39: a "Kezdje itt"
    file whose name writes "partnerportál" took the focus, the lead protection
    rules in another folder ranked first). A guide's passage (41/4) is passed over.
    AK13: a best passage that writes none of the terms says nothing (an English
    translation of a German question beside the German contracts it found)."""
    inside = set(picked)
    pool = [c for c in pool if not secondary_source.says_nothing_of_place(c)]
    if not pool or not found or pool[0].get("source_path") in inside:
        return False
    terms = question_terms(question)
    best_in = max(_shared(terms, c.get("text")) for c in found)
    outside = _shared(terms, pool[0].get("text"))
    return outside > 0 and outside >= best_in
