"""Secondary sources (40/7, AC10): a presentation or a summary next to the documents it
restates.

A drive often holds a slide deck or an overview of the same cases as its primary
documents (the .57 demo drives: a presentation PDF beside the demo files). Its passages
are short and dense with the question's words, so they took slots from the contract's
clauses (demo 08: 9.2, 11.2 and 14.2 left out, the answer cited the "presentation
material"). Now a secondary passage gives its top-k slot to a primary candidate of about
the same score, the primary passages go first, and every secondary passage carries
`source_kind` so the adapter can tell the model what it is. A passage of a secondary
document is still returned when no primary candidate comes close: a question only the
presentation answers is answered from it. Its text stays verbatim.

What counts as secondary, conservatively (in doubt a document stays primary):

- a presentation file: .pptx, .ppt, .pps(x), .pptm, .odp, .key;
- a file name with a presentation or summary word (`presentation`, `prezentáció`,
  `bemutató`, `slides`, `deck`, `diasor`, `Präsentation`, `Foliensatz`, `summary`,
  `összefoglaló`, `overview`, `áttekintés`, `Zusammenfassung`, `Übersicht`,
  `sammenfatning`, `oversigt`...), as a word of its own or, for the long Hungarian,
  German and Danish ones, at the end of a compound ("termékbemutató"); never a table
  file (an "Invoice summary.xlsx" holds the figures themselves) and never "kivonat"
  (a cégkivonat or a bank statement is a primary document);
- a slide-like PDF: at least SLIDE_MIN_PAGES pages with text, short pages
  (median SLIDE_MEDIAN_WORDS words, nearly all under SLIDE_PAGE_WORDS, none over
  SLIDE_MAX_WORDS) but more than a drawing's few labels.

The adapter (adapter/secondary_source.py) holds the same rules for the whole files of a task;
keep the two in step.

A guide (41/4, AD4) is told per question: a demo walkthrough or test script that quotes
the question itself ("Type this question into the chat, in Chat mode: ..."). On the .58 a
dense walkthrough PDF passed none of the rules above; its passage held every word of the
question, so it ranked first and the Office chat's focus on the case's folder gave way to
it (chat_focus.uncertain), and the answer quoted the instruction. A document is a guide
for a question when one of its passages writes the question nearly word for word
(GUIDE_MIN_TOKENS words at least, GUIDE_COVER of them in runs of GUIDE_RUN, close
together) right after an instruction to ask or type it (`type`, `enter`, `ask`,
`prompt`, `Írja be`, `kérdezze`, `geben Sie ... ein`, `skriv`...). Its passages carry
`source_kind` "guide" and give their slots to primary candidates within GUIDE_FACTOR
times the margin. A quote without such an instruction, a short question or a paraphrase
marks nothing.

A description (46/1, AG3) is a document that describes other documents of the drive: a
use case description, a case study, a manual, a catalogue. On the .62 a PDF describing the
demo cases (it quotes the two contracts and the policy of demo 08) beside those very files
took half of the chat's passages (the table ended "(a részlet vágva)", 9.2, 11.2 and 14.2
were missing). A document is a description when its file name says so and the files it
describes stand beside it: a use case or case study name (STRONG_CUES) on its own, a manual
or catalogue name (WEAK_CUES) when its passages also name another file of the pool, or any
non-table document whose passages name DESCRIBES_MIN other files with their extension.
Its passages carry `source_kind` "description" and give their slots to primary candidates
within DESCRIPTION_FACTOR times the margin; the adapter tells the model to answer from the
files and to say "secondary source" when it still has to use a description. Alone (no
other file in the pool) nothing is marked and nothing changes.
"""
import difflib
import os
import re
import unicodedata

PRESENTATION = "presentation"
SUMMARY = "summary"
GUIDE = "guide"
DESCRIPTION = "description"
KINDS = (PRESENTATION, SUMMARY, GUIDE, DESCRIPTION)

PRESENTATION_EXTS = frozenset((".pptx", ".ppt", ".pps", ".ppsx", ".pptm", ".odp", ".key"))
TABLE_EXTS = frozenset((".xlsx", ".xlsm", ".xls", ".csv", ".tsv", ".ods"))

_PRESENTATION_WORDS = frozenset((
    "presentation", "presentations", "prezentacio", "prezentaciok", "bemutato", "bemutatok",
    "slides", "slidedeck", "deck", "pitchdeck", "diasor", "praesentation",
    "praesentationen", "prasentation", "prasentationen", "foliensatz"))
_SUMMARY_WORDS = frozenset((
    "summary", "summaries", "osszefoglalo", "osszefoglalok", "osszefoglalas", "overview",
    "attekintes", "zusammenfassung", "ubersicht", "uberblick", "sammenfatning",
    "sammendrag", "oversigt"))
# Long enough to be told at the end of a compound ("termekbemutato",
# "Kundenpraesentation", "projektosszefoglalo").
_COMPOUND_ENDS = (
    ("presentation", PRESENTATION), ("prezentacio", PRESENTATION), ("bemutato", PRESENTATION),
    ("praesentation", PRESENTATION), ("prasentation", PRESENTATION),
    ("foliensatz", PRESENTATION), ("osszefoglalo", SUMMARY), ("zusammenfassung", SUMMARY),
    ("sammenfatning", SUMMARY))

SLIDE_MIN_PAGES = 6
SLIDE_MEDIAN_WORDS = (15, 80)
SLIDE_PAGE_WORDS = 120
SLIDE_SHORT_SHARE = 0.85
SLIDE_MAX_WORDS = 200

# A secondary passage keeps its slot unless a primary candidate scores at least its
# score less this margin (cosine), or less twice the margin when the candidate's
# document already has a slot.
MARGIN_DEFAULT = 0.10
# A guide's passage scores high because it copies the question (bge-m3 on the 41/4
# material: 0.80-0.85 against 0.60-0.81 for the case's own documents): it gives way to
# a primary candidate within this many margins.
GUIDE_FACTOR = 3
# A description quotes the documents it describes, so its passages score as high as theirs.
DESCRIPTION_FACTOR = 4
DESCRIBES_MIN = 2
STEM_MIN = 6

# File-name words (folded) of a document describing others. A pair of consecutive words
# or one word.
STRONG_CUES = (
    ("felhasznalasi", "eset"), ("felhasznalasi", "esetek"), ("hasznalati", "eset"),
    ("hasznalati", "esetek"), ("use", "case"), ("use", "cases"),
    ("esettanulmany",), ("esettanulmanyok",), ("usecase",), ("usecases",),
    ("casestudy",), ("casestudies",), ("case", "study"), ("case", "studies"),
    ("fallstudie",), ("fallstudien",), ("anwendungsfall",), ("anwendungsfalle",),
    ("brugsscenarie",), ("brugsscenarier",))
WEAK_CUES = frozenset((
    "kezikonyv", "manual", "handbook", "userguide", "leiras", "description", "handbuch",
    "benutzerhandbuch", "beschreibung", "vejledning", "brugervejledning", "beskrivelse",
    "katalogus", "catalog", "catalogue", "brochure", "prospektus", "tutorial"))
_WEAK_ENDS = ("kezikonyv", "handbuch", "handbook", "vejledning")

GUIDE_MIN_TOKENS = 6
GUIDE_COVER = 0.85
GUIDE_RUN = 3
# How far before the quoted question its instruction may stand (characters).
GUIDE_CUE_WINDOW = 160
# Instructions to ask or type a question, folded (no accents, lower case): EN, HU, DE, DA.
_GUIDE_CUES = re.compile(
    r"\b(?:type|enter|ask|paste|prompt|(?:chat|task)\s+mode"
    r"|irja\s+be|ird\s+be|irjuk\s+be|gepelje|gepeld|kerdezze|kerdezd|masolja\s+be"
    r"|ezt\s+a\s+kerdest|chat\s+modban|feladat\s+modban"
    r"|eingeben|geben\s+sie|tippen\s+sie|fragen\s+sie|skriv|sporg)\b"
    r"|\b(?:question|kerdes|frage|sporgsmal)\s*:")


def active(env=None):
    """RAG_SECONDARY_SOURCES: "off" (or 0/false/no) keeps the old ranking and marks
    nothing; anything else, unset included, ranks primary documents first."""
    raw = ((env if env is not None else os.environ).get("RAG_SECONDARY_SOURCES") or "on")
    return raw.strip().lower() not in ("off", "0", "false", "no")


def margin(env=None):
    """RAG_SECONDARY_MARGIN: 0 to 1; empty or invalid takes the default."""
    raw = ((env if env is not None else os.environ).get("RAG_SECONDARY_MARGIN") or "").strip()
    try:
        value = float(raw) if raw else MARGIN_DEFAULT
    except ValueError:
        return MARGIN_DEFAULT
    return value if 0 <= value <= 1 else MARGIN_DEFAULT


def _ext(path):
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def name_words(path):
    """The words of a file's name, folded: camelCase split, accents and the Danish and
    German letters spelt out, digits and separators dropped."""
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1]
    if "." in name:
        name = name.rsplit(".", 1)[0]
    name = re.sub(r"(?<=[a-z\u00e0-\u00ff])(?=[A-Z])", " ", name)
    name = name.casefold()
    for letter, spelt in (("\u00e6", "ae"), ("\u00f8", "o"), ("\u00df", "ss")):
        name = name.replace(letter, spelt)
    name = unicodedata.normalize("NFKD", name)
    name = "".join(ch for ch in name if not unicodedata.combining(ch))
    return re.findall(r"[a-z]+", name)


def _by_name(path):
    for word in name_words(path):
        if word in _PRESENTATION_WORDS:
            return PRESENTATION
        if word in _SUMMARY_WORDS:
            return SUMMARY
        for end, kind in _COMPOUND_ENDS:
            if len(word) > len(end) and word.endswith(end):
                return kind
    return None


def slide_like(page_words):
    """Do the word counts of a PDF's pages (empty pages left out) read as a deck?"""
    pages = sorted(n for n in page_words or () if n > 0)
    if len(pages) < SLIDE_MIN_PAGES:
        return False
    median = pages[len(pages) // 2]
    if not SLIDE_MEDIAN_WORDS[0] <= median <= SLIDE_MEDIAN_WORDS[1]:
        return False
    short = sum(1 for n in pages if n <= SLIDE_PAGE_WORDS)
    return short >= SLIDE_SHORT_SHARE * len(pages) and pages[-1] <= SLIDE_MAX_WORDS


def kind(path, page_words=None):
    """PRESENTATION, SUMMARY or None (a primary document). `page_words`: the word count
    of each page, or a function returning them, called only for a PDF the name does not
    tell (its slide-like shape)."""
    ext = _ext(path)
    if ext in PRESENTATION_EXTS:
        return PRESENTATION
    if ext in TABLE_EXTS:
        return None
    found = _by_name(path)
    if found:
        return found
    if ext == ".pdf" and page_words is not None:
        if slide_like(page_words() if callable(page_words) else page_words):
            return PRESENTATION
    return None


# The longest overlap looked for between two chunks of a page (poc/chunking.py repeats
# far fewer words).
_OVERLAP_MAX = 200


def page_word_counts(chunks):
    """The word count of each page from a document's chunks, (page_number, text) in
    reading order; the words a chunk repeats from the one before count once."""
    pages = {}
    for page, text in chunks:
        words = pages.setdefault(page, [])
        part = (text or "").split()
        overlap = 0
        for size in range(min(len(words), len(part), _OVERLAP_MAX), 0, -1):
            if words[-size:] == part[:size]:
                overlap = size
                break
        words.extend(part[overlap:])
    return [len(words) for words in pages.values()]


def mark(pool, kind_of):
    """Set `source_kind` on each context of `pool` whose document `kind_of(context)`
    finds secondary (asked once per document); returns `pool`."""
    known = {}
    for context in pool:
        key = context.get("doc_id") or context.get("source_path")
        if key not in known:
            known[key] = kind_of(context)
        if known[key]:
            context["source_kind"] = known[key]
    return pool


def fold(text):
    """`text` lower case, accents and the Danish and German letters spelt out."""
    text = (text or "").casefold()
    for letter, spelt in (("\u00e6", "ae"), ("\u00f8", "o"), ("\u00df", "ss")):
        text = text.replace(letter, spelt)
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


_WORD = re.compile(r"\w+")


def quotes_question(question, text):
    """Does `text` write `question` nearly word for word (see GUIDE_COVER) right after
    an instruction to ask or type it? In doubt, no."""
    asked = _WORD.findall(fold(question))
    if len(asked) < GUIDE_MIN_TOKENS or not text:
        return False
    folded = fold(text)
    spans = [(m.start(), m.group(0)) for m in _WORD.finditer(folded)]
    words = [w for _, w in spans]
    matcher = difflib.SequenceMatcher(None, asked, words, autojunk=False)
    runs = [b for b in matcher.get_matching_blocks() if b.size >= GUIDE_RUN]
    if not runs or sum(b.size for b in runs) < GUIDE_COVER * len(asked):
        return False
    first, last = runs[0].b, runs[-1].b + runs[-1].size
    if last - first > 1.5 * len(asked):
        return False
    start = spans[first][0]
    return bool(_GUIDE_CUES.search(folded[max(0, start - GUIDE_CUE_WINDOW):start]))


def mark_guides(pool, question, document=None):
    """Set `source_kind` GUIDE on every context of `pool` whose document has a passage
    in `pool` that quotes `question` (quotes_question); returns `pool`."""
    document = document or (lambda c: c.get("doc_id") or c.get("source_path"))
    guides = {document(c) for c in pool if quotes_question(question, c.get("text"))}
    for context in pool:
        if document(context) in guides:
            context["source_kind"] = GUIDE
    return pool


def _norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", fold(text)))


def description_cue(path):
    """"strong" (a use case or case study name), "weak" (a manual or catalogue name) or
    None of a non-table file's name."""
    if _ext(path) in TABLE_EXTS:
        return None
    words = name_words(path)
    for cue in STRONG_CUES:
        size = len(cue)
        if any(tuple(words[i:i + size]) == cue for i in range(len(words) - size + 1)):
            return "strong"
    for word in words:
        if word in WEAK_CUES:
            return "weak"
        if any(len(word) > len(end) and word.endswith(end) for end in _WEAK_ENDS):
            return "weak"
    return None


def _file_name(path):
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1]


def describes(path, text, others):
    """Does the document `path` with `text` describe other files of `others` (paths)?
    See the module notes (46/1): in doubt, no."""
    if _ext(path) in TABLE_EXTS:
        return False
    folded = " %s " % _norm(text)
    with_ext = stems = 0
    for other in others:
        name = _file_name(other)
        if not name or other == path:
            continue
        stem = _norm(name.rsplit(".", 1)[0] if "." in name else name)
        if len(stem) < STEM_MIN or " %s " % stem not in folded:
            continue
        stems += 1
        if "." in name and " %s " % _norm(name) in folded:
            with_ext += 1
    cue = description_cue(path)
    if cue == "strong":
        return bool(others)
    if cue == "weak":
        return stems >= 1
    return with_ext >= DESCRIBES_MIN


def mark_descriptions(pool, document=None):
    """Set `source_kind` DESCRIPTION on every context of `pool` whose document describes
    other documents of `pool` (describes); returns `pool`. It replaces a presentation or
    summary mark (a use case PDF is often slide-like too) but not a guide's."""
    document = document or (lambda c: c.get("doc_id") or c.get("source_path"))
    paths, texts = {}, {}
    for context in pool:
        key = document(context)
        paths.setdefault(key, context.get("source_path") or "")
        texts.setdefault(key, []).append(context.get("text") or "")
    verdict = {}
    for key, path in paths.items():
        others = [p for k, p in paths.items() if k != key and p]
        verdict[key] = bool(path) and describes(path, " ".join(texts[key]), others)
    for context in pool:
        if verdict.get(document(context)) and context.get("source_kind") != GUIDE:
            context["source_kind"] = DESCRIPTION
    return pool


def _factor(found):
    return {GUIDE: GUIDE_FACTOR, DESCRIPTION: DESCRIPTION_FACTOR}.get(found, 1)


def primary_first(pool, k, margin_value=MARGIN_DEFAULT, document=None):
    """`pool`: candidate contexts in rank order, a secondary one carrying `source_kind`.
    Returns them reordered: the k to use first (the primary ones, then the secondary
    ones, each in rank order), then the rest in rank order. A secondary passage among
    the first k gives its slot to the best-ranked unused primary candidate that scores
    at least its score less `margin_value` (twice that when the candidate's document
    already has a slot; GUIDE_FACTOR times it for a guide's passage, DESCRIPTION_FACTOR
    for a description's); with none, it keeps the slot."""
    document = document or (lambda c: c.get("doc_id") or c.get("source_path"))
    if k < 1 or not pool:
        return pool
    head = list(range(min(k, len(pool))))
    if not any(pool[i].get("source_kind") for i in head):
        return pool
    taken = set(head)
    held = {document(pool[i]) for i in head if not pool[i].get("source_kind")}
    for s in sorted((i for i in head if pool[i].get("source_kind")), reverse=True):
        floor = float(pool[s].get("score") or 0.0) - margin_value * _factor(
            pool[s].get("source_kind"))
        for i, candidate in enumerate(pool):
            if i in taken or candidate.get("source_kind"):
                continue
            score = float(candidate.get("score") or 0.0)
            if score >= floor or (document(candidate) in held and score >= floor - margin_value):
                head.remove(s)
                head.append(i)
                taken.add(i)
                held.add(document(candidate))
                break
    order = (sorted(i for i in head if not pool[i].get("source_kind")) +
             sorted(i for i in head if pool[i].get("source_kind")))
    picked = set(order)
    return [pool[i] for i in order] + [c for i, c in enumerate(pool) if i not in picked]
