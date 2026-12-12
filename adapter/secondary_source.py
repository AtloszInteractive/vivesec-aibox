"""Secondary sources (40/7, AC10): a presentation or a summary next to the documents it
restates, as the adapter handles it.

The RAG (rag_service/source_kind.py) ranks the primary documents first and marks a
passage of a presentation or summary with `source_kind`. Here:

- the chat's context names such a passage (llm.build_context: "[#n] path
  [presentation]") and, when primary passages stand beside it, tells the model that
  the primary documents are authoritative (llm.secondary_rules);
- the chat's own merges (chat_focus._cut: batches, the wide search) keep that order
  (primary_first);
- the whole files of a task (office_agent.texts_block, workpack describe) are told
  with the same rules as the RAG's (kind: the extension, the file name, a slide-like
  PDF's pages, split at the form feed the extractor writes between them); primary
  files go first, a secondary one is marked.

In doubt a document stays primary. ADAPTER_SECONDARY_SOURCES=off ignores the RAG's
marks and marks nothing here. Keep the rules in step with rag_service/source_kind.py.

A guide (41/4, AD4) is the RAG's per-question mark of a demo walkthrough or test script
that quotes the question itself ("Type this question into the chat..."). Its passages
give way to primary ones within GUIDE_FACTOR margins (as the RAG), the model is told it
describes the question and is not a data source (llm.secondary_rules), and the Office
chat's weighed focus does not give way to it (chat_focus.uncertain, weak). Only the RAG
tells a guide: a task's whole files have no question to compare.

A description (46/1, AG3) is a document that describes other documents of the drive (a
use case description, a case study, a manual) while those files stand beside it: its
passages give way within DESCRIPTION_FACTOR margins, the chat's focus passes them over,
and the model is told to answer from the files and to say "secondary source" when it uses
the description (llm.secondary_rules). For a task's whole files `describes` tells it. Keep
the rules in step with rag_service/source_kind.py.
"""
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
PAGE_BREAK = "\f"

# As the RAG's default RAG_SECONDARY_MARGIN: the chat's merges keep the RAG's order.
MARGIN = 0.10
GUIDE_FACTOR = 3
# A description (46/1, AG3: a use case description, a case study, a manual beside the
# files it describes) quotes them, so its passages score as high as theirs.
DESCRIPTION_FACTOR = 4
DESCRIBES_MIN = 2
STEM_MIN = 6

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


def _active(env=None):
    raw = ((env if env is not None else os.environ).get("ADAPTER_SECONDARY_SOURCES") or "on")
    return raw.strip().lower() not in ("off", "0", "false", "no")


ACTIVE = _active()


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
        for end, found in _COMPOUND_ENDS:
            if len(word) > len(end) and word.endswith(end):
                return found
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


def kind(path, text=None):
    """PRESENTATION, SUMMARY or None (a primary document) of a file; `text`, when
    given, is its extracted text (a PDF's pages split at PAGE_BREAK)."""
    ext = _ext(path)
    if ext in PRESENTATION_EXTS:
        return PRESENTATION
    if ext in TABLE_EXTS:
        return None
    found = _by_name(path)
    if found:
        return found
    if ext == ".pdf" and text and PAGE_BREAK in text:
        if slide_like([len(page.split()) for page in text.split(PAGE_BREAK)]):
            return PRESENTATION
    return None


def of_context(context):
    """The RAG's mark of a passage, when this side honours it."""
    found = (context or {}).get("source_kind")
    return found if ACTIVE and found in KINDS else None


def is_guide(context):
    """Did the RAG find the passage's document quoting the question (a guide)?"""
    return of_context(context) == GUIDE


def says_nothing_of_place(context):
    """A guide's or a description's passage (41/4, 46/1): it writes the question's terms
    but says nothing of where the answer lies, so the chat's focus passes it over."""
    return of_context(context) in (GUIDE, DESCRIPTION)


def _factor(found):
    return {GUIDE: GUIDE_FACTOR, DESCRIPTION: DESCRIPTION_FACTOR}.get(found, 1)


def primary_first(contexts, k, margin=MARGIN):
    """rag_service/source_kind.primary_first over passages the RAG marked: the k to
    use first (primary, then secondary), then the rest; a marked passage among the
    first k gives its slot to an unused primary one scoring at least its score less
    `margin` (twice that when that passage's file already has a slot; GUIDE_FACTOR
    times it for a guide's passage)."""
    if not ACTIVE or k < 1 or not contexts:
        return contexts
    head = list(range(min(k, len(contexts))))
    if not any(of_context(contexts[i]) for i in head):
        return contexts
    taken = set(head)
    held = {contexts[i].get("source_path") for i in head if not of_context(contexts[i])}
    for s in sorted((i for i in head if of_context(contexts[i])), reverse=True):
        floor = float(contexts[s].get("score") or 0.0) - margin * _factor(of_context(contexts[s]))
        for i, candidate in enumerate(contexts):
            if i in taken or of_context(candidate):
                continue
            score = float(candidate.get("score") or 0.0)
            if score >= floor or (candidate.get("source_path") in held
                                  and score >= floor - margin):
                head.remove(s)
                head.append(i)
                taken.add(i)
                held.add(candidate.get("source_path"))
                break
    order = (sorted(i for i in head if not of_context(contexts[i])) +
             sorted(i for i in head if of_context(contexts[i])))
    picked = set(order)
    return [contexts[i] for i in order] + [c for i, c in enumerate(contexts) if i not in picked]


def _norm(text):
    text = (text or "").casefold()
    for letter, spelt in (("\u00e6", "ae"), ("\u00f8", "o"), ("\u00df", "ss")):
        text = text.replace(letter, spelt)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def description_cue(path):
    """"strong" (a use case or case study name), "weak" (a manual or catalogue name) or
    None of a non-table file's name. As rag_service/source_kind.description_cue."""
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
    As rag_service/source_kind.describes: in doubt, no."""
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


def of_texts(texts):
    """{path: kind} of the secondary files among `texts` ((path, text) pairs); {} when
    off or when no primary file stands beside them (then nothing is set apart). A file
    describing the others (46/1, `describes`) is secondary: DESCRIPTION."""
    if not ACTIVE:
        return {}
    texts = list(texts or ())
    kinds = {path: kind(path, text) for path, text in texts}
    paths = [path for path, _ in texts]
    for path, text in texts:
        if describes(path, text, [p for p in paths if p != path]):
            kinds[path] = DESCRIPTION
    secondary = {path: found for path, found in kinds.items() if found}
    if not secondary or len(secondary) == len(kinds):
        return {}
    return secondary
