"""The outline of a task's deck (E32b, B3): the presentation follows the slides the user asked for.

A task's PPTX (the own report's, or a pptx/potx sample filled) is made of the report's own
structure: cover, summary, a slide per section, tables, sources. When the request lists the
slides ("1. dia: Q4 2026 értékesítési áttekintés, 2. dia: ..."; "Slide 1: ...", "Folie 1: ...",
or a numbered or bulleted list after a word that says slides), or a source file of the task is
the outline (vázlat, outline, Gliederung, udkast: found by its name, else marked by the model),
the deck follows it instead: the slides in its order and under its titles.

    wants(query, sample)       whether the task asks for a deck at all
    from_request(query)        the outline of the request's own text, or None
    from_text(text)            the outline of a document's text, or None
    pick_file(query, texts, model)
                               the path of the source that is the outline (by its name, the
                               model choosing between several or when no name tells)
    plan(report, result, query, texts, model, ...)
                               the deck record `report["deck"]`, or None (the report's own
                               deck then): one model call fills the slides

The record: {"version", "source": "request" | <path> | "design", "title", "company", "slides":
[{"title", "cover", "bullets": [..], "table": <report table id> | None}]}. task_report.deck_slides
turns it into slides. The model writes the content of each slide from the report and the sources;
the titles are the outline's. A figure of a bullet that no table, source or request holds is
replaced by the placeholder of the language ([KITÖLTENDŐ]), never kept. A model that fails
leaves the report's own deck: nothing is invented. Pure stdlib.

Without an outline (version 2, source "design", ADAPTER_DECK_DESIGN on): one model call designs
the deck as a presentation: a cover, action titles (the slide's message), at most 5 short
bullets, a closing slide, and each slide a "kind" (cover, agenda, section, bullets, kpi, chart,
table, comparison, columns, closing) with its "kpis" [{"value", "label"}], "chart" {"table", "label",
"values", "type"} (the columns of a stored table: the data are drawn from its rows, never the
model's), "columns" (two or three of {"heading", "bullets"}) and the presenter's "notes". Titles, bullets,
key figures and notes are number-checked like the outline's bullets, but a designed slide never
shows the placeholder: such a line is asked again, then left out (AL11). A request that says how
many slides (asked_count: "4 diás", "a 4-slide deck") gets that many, the cover included.
"""
import os
import re
import sys
import unicodedata

import llm
import pptx_master
import spelling
import task_report
import count_claims
import returns_checks

VERSION = 2
ATTEMPTS = 2
NUM_PREDICT = 4096
TIMEOUT = 600.0
MAX_TITLE = 160
MAX_BULLET = 300
MAX_BULLETS = 14
MAX_FILE_CHARS = 8000
MAX_PICK_FILES = 40
MIN_SLIDES = 2

_SLIDE = r"(?:dia|dias|slide|folie|diapositiva)"
_MARK_NUMBER_FIRST = re.compile(
    r"(?<![\w.])(\d{1,2})\s*[.)]?\s*" + _SLIDE + r"\b\s*[:.\-\u2013\u2014)]?", re.I)
_MARK_WORD_FIRST = re.compile(
    r"(?<!\w)" + _SLIDE + r"\s*(\d{1,2})\s*[:.\-\u2013\u2014)]", re.I)
_ITEM = re.compile(r"^\s*(?:(\d{1,2})[.)]|[-*\u2022\u2013])\s+(\S.*?)\s*$")
_HEADING = re.compile(r"^(#{1,3})\s+(\S.*?)\s*#*\s*$")
_DECK_WORD = re.compile(r"\b(?:dia\b|diak|dias\b|slide|folie|prezent|presentation|prasent|"
                        r"praesent|deck\b|powerpoint|pptx\b)")
_OUTLINE_WORDS = ("vazlat", "outline", "gliederung", "disposition", "udkast", "skitse",
                  "storyboard")
_COVER_WORDS = ("cimdia", "cimlap", "cim dia", "cover", "title slide", "titelfolie",
                "titelseite", "titelblad", "forside", "titeldias")
_CONTENT_WORDS = ("osszefoglalo", "summary", "agenda", "tartalom", "napirend",
                  "zusammenfassung", "inhalt", "indhold", "oversigt", "executive")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ])")
_QUOTES = "\"'\u201e\u201c\u201d\u00bb\u00ab"


def _warn(message):
    sys.stderr.write("[adapter] %s\n" % message)


def settings(env=None):
    """ADAPTER_DECK_DESIGN on|off (default on; an invalid value is the default): whether a
    deck task without an outline gets the model's own presentation design."""
    env = os.environ if env is None else env
    raw = (env.get("ADAPTER_DECK_DESIGN") or "").strip().lower()
    if raw in ("", "on", "1", "true", "yes"):
        return {"design": True}
    if raw in ("off", "0", "false", "no"):
        return {"design": False}
    _warn("ADAPTER_DECK_DESIGN=%r is not on|off -> on" % raw)
    return {"design": True}


SETTINGS = settings()


def _fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def mark_text(lang):
    """The placeholder of a figure no source holds, in the report's language."""
    return llm.FILL_MARKS.get(task_report.LANG_NAMES.get(lang, "English"),
                              llm.FILL_MARKS["English"])


# -- the words the model may bring ----------------------------------------------------------

_WORD = re.compile(r"[^\W\d_]+")
_STEM = 5
MIN_VETTED = 4          # shorter words are not asked about
MIN_SHARED_STEMS = 2    # stems a slide line shares with the sentence that replaces it


def _clip(text, limit):
    """`text` cut at a word boundary to at most `limit` characters."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if not text[limit].isspace():
        head = cut.rsplit(None, 1)
        cut = head[0] if len(head) == 2 else cut
    return cut.rstrip(",;:\u2013- ")


class Vocabulary:
    """AJ13 (52/13): the words a slide may hold. A model that shortens or rewords the
    report's text for a slide can bring a word nobody wrote ("thassalasság"). A word of the
    report, the request, the outline or the sources (or one that begins like one of them:
    "visszaküldés" for "visszaküldések") stays; any other word is asked of the dictionary of
    the language (spelling.rejected); a dictionary that cannot answer keeps the text. A line
    with such a word is replaced by the report's own sentence it says, cut at a word
    boundary, else left out. Only for the languages with a dictionary."""

    def __init__(self, lang, texts, sentences=()):
        self.lang = lang
        self.name = task_report.LANG_NAMES.get(lang, "")
        self.active = bool(spelling.lang_code(self.name))
        self.words, self.stems = set(), set()
        for text in texts:
            for word in _WORD.findall(str(text or "")):
                word = word.casefold()
                self.words.add(word)
                if len(word) > _STEM:
                    self.stems.add(word[:_STEM])
        self.sentences = [sentence for sentence in sentences if sentence]
        self.asked = {}
        self.blind = False

    def _known(self, word):
        return word in self.words or (len(word) > _STEM and word[:_STEM] in self.stems)

    def invented(self, text):
        """The words of `text` that no source holds and the dictionary rejects. A dictionary
        that cannot tell (rag_service unavailable) rejects nothing: the text stays."""
        if not self.active or self.blind:
            return []
        suspects = [word.casefold() for word in _WORD.findall(str(text or ""))
                    if len(word) >= MIN_VETTED and not word.isupper()]
        suspects = list(dict.fromkeys(word for word in suspects if not self._known(word)))
        fresh = [word for word in suspects if word not in self.asked]
        if fresh:
            found = spelling.rejected(fresh, self.name)
            if found is None:
                self.blind = True
                return []
            for word in fresh:
                self.asked[word] = word in found
        return [word for word in suspects if self.asked[word]]

    def _stems(self, text):
        return {word.casefold()[:_STEM] for word in _WORD.findall(text)
                if len(word) >= MIN_VETTED}

    def own(self, text, limit):
        """The report's sentence `text` says most of, cut to `limit`, or "" when none."""
        mine = self._stems(text)
        best, share = "", 0
        for sentence in self.sentences:
            shared = len(mine & self._stems(sentence))
            if shared > share:
                best, share = sentence, shared
        return _clip(best, limit) if share >= min(MIN_SHARED_STEMS, len(mine)) else ""

    def vet(self, text, limit):
        """`text` when every word is a known one, else the report's own sentence, else ""."""
        if not text or not self.invented(text):
            return text
        replaced = self.own(text, limit)
        return replaced if replaced and not self.invented(replaced) else ""


def vocabulary_of(report, result, query, outline_text, texts, store, company=""):
    """The Vocabulary of a deck: the report's own text and tables, the request, the outline,
    the company and the sources."""
    parts = [report.get("title"), report.get("summary"), query, outline_text, company,
             task_report._script_sources(result, store, texts)]
    sentences = []
    for section in report.get("sections") or []:
        parts += [section.get("heading"), section.get("text")]
        for line in task_report._deck_lines(section.get("text")):
            sentences += task_report._plain_sentences(line)
    for line in task_report._deck_lines(report.get("summary")):
        sentences += task_report._plain_sentences(line)
    for key in ("assumptions", "not_covered"):
        parts += list(report.get(key) or [])
    parts += [question.get("question") for question in report.get("open_questions") or []]
    for table in report.get("tables") or []:
        parts += [table.get("name")] + [str(column) for column in table.get("columns") or []]
        parts += [cell for row in table.get("rows") or [] for cell in row
                  if isinstance(cell, str)]
    parts += [mark_text(report.get("lang"))]
    return Vocabulary(report.get("lang"), parts, sentences)


# -- the outline ----------------------------------------------------------------------------

def _clean(text):
    text = str(text or "").strip().strip(" \t,;").strip()
    text = text.rstrip(".").strip()
    text = text.strip(_QUOTES).strip()
    return re.sub(r"^[\s:\u2013\u2014-]+", "", text)


def _slide(text, hint=""):
    """{"title", "hint", "cover"} of an outline entry "Title: what it holds"."""
    text = _clean(text)
    split = re.search(r":\s", text)
    title, hint_text = (text[:split.start()], text[split.end():]) if split else (text, "")
    title = _clean(title) or text
    title = title[:1].upper() + title[1:]
    extra = " ".join(part for part in (_clean(hint_text), hint) if part)
    return {"title": title[:MAX_TITLE], "hint": extra.strip()[:400], "cover": False}


def _is_content(title):
    return _fold(title).startswith(_CONTENT_WORDS)


def _finish(slides):
    """The entries as an outline: the first slide is the cover (its title empty when it only
    says "title slide"), unless it plainly is a content slide."""
    slides = [slide for slide in slides if slide["title"]]
    if len(slides) < MIN_SLIDES:
        return None
    first = slides[0]
    folded = _fold(first["title"])
    if any(folded == word or folded.startswith(word) for word in _COVER_WORDS):
        first["cover"], first["title"] = True, ""
    elif not _is_content(first["title"]):
        first["cover"] = True
    return slides


def _consecutive(numbers):
    return len(numbers) >= MIN_SLIDES and numbers[0] in (0, 1) and \
        numbers == list(range(numbers[0], numbers[0] + len(numbers)))


def _markers(text):
    """The outline of "1. dia: A, 2. dia: B" / "Slide 1: A; Slide 2: B" markers, or None."""
    slides, numbers = [], []
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        found = sorted(
            [(m.start(), m.end(), int(m.group(1)))
             for pattern in (_MARK_NUMBER_FIRST, _MARK_WORD_FIRST)
             for m in pattern.finditer(line)])
        merged = []
        for item in found:
            if not merged or item[0] >= merged[-1][1]:
                merged.append(item)
        for index, (_, end, number) in enumerate(merged):
            stop = merged[index + 1][0] if index + 1 < len(merged) else len(line)
            segment = line[end:stop]
            if index + 1 == len(merged):
                segment = _SENTENCE.split(segment.strip())[0]
            numbers.append(number)
            slides.append(_slide(segment))
        if not merged and slides and _ITEM.match(line) and not _ITEM.match(line).group(1):
            slides[-1]["hint"] = (slides[-1]["hint"] + " " + _ITEM.match(line).group(2)).strip()
    return _finish(slides) if _consecutive(numbers) else None


def _runs(lines):
    run = []
    for index, line in enumerate(lines):
        if _ITEM.match(line):
            run.append(index)
        elif run:
            yield run
            run = []
    if run:
        yield run


def _list(text, cue_required):
    """The outline of a numbered or bulleted list; in a request only one that a word about
    slides leads in."""
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    for run in _runs(lines):
        items = [_ITEM.match(lines[index]) for index in run]
        if cue_required:
            before = _fold("\n".join(lines[:run[0]])[-400:])
            if not _DECK_WORD.search(before):
                continue
        numbered = [int(item.group(1)) for item in items if item.group(1)]
        if numbered:
            if not _consecutive(numbered):
                continue
            slides = []
            for item in items:
                if item.group(1):
                    slides.append(_slide(item.group(2)))
                elif slides:
                    slides[-1]["hint"] = (slides[-1]["hint"] + " " + item.group(2)).strip()
        else:
            slides = [_slide(item.group(2)) for item in items]
        found = _finish(slides)
        if found:
            return found
    return None


def _headings(text):
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    marked = [(len(m.group(1)), m.group(2), index) for index, line in enumerate(lines)
              for m in [_HEADING.match(line)] if m]
    for level in (2, 1, 3):
        chosen = [item for item in marked if item[0] == level]
        if len(chosen) < MIN_SLIDES:
            continue
        slides = []
        for position, (_, title, index) in enumerate(chosen):
            stop = chosen[position + 1][2] if position + 1 < len(chosen) else len(lines)
            body = " ".join(line.strip(" -*\u2022") for line in lines[index + 1:stop]
                            if line.strip() and not _HEADING.match(line))
            slides.append(_slide(title, body))
        return _finish(slides)
    return None


def from_request(query):
    """The slides the request lists, in order: {"title", "hint", "cover"} each, or None."""
    return _markers(query) or _list(query, True)


_COUNT_WORDS = {
    "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6, "het": 7,
    "nyolc": 8, "kilenc": 9, "tiz": 10,
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "twelve": 12,
    "zwei": 2, "drei": 3, "vier": 4, "funf": 5, "sechs": 6, "sieben": 7, "acht": 8,
    "neun": 9, "zehn": 10,
    "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "otte": 8}
_COUNT = re.compile(
    r"(?<![\w.])(\d{1,2}|%s)(?![.\d])\s*-?\s*(?:dias|diat|diabol|dia\b|slides?\b|"
    r"folien\b)" % "|".join(sorted(_COUNT_WORDS, key=len, reverse=True)))
MIN_ASKED = 2           # "egy dia" / "one slide" is a slide of a deck, not its size


def asked_count(query):
    """The number of slides the request asks for ("4 diás", "négy diából álló", "a 4-slide
    deck", "4 Folien", "6 slides"), or None. Every slide of the file counts, the cover too:
    a "4 diás prezentáció" is a file of 4 slides. "1. dia:" (an outline marker) is no count,
    nor are several different counts."""
    found = set()
    for match in _COUNT.finditer(_fold(query)):
        word = match.group(1)
        number = int(word) if word.isdigit() else _COUNT_WORDS[word]
        if MIN_ASKED <= number <= pptx_master.SETTINGS["max_slides"]:
            found.add(number)
    return found.pop() if len(found) == 1 else None


def from_text(text):
    """The slides a document's text lists: markers, a numbered or bulleted list, headings."""
    return _markers(text) or _list(text, False) or _headings(text)


def wants(query, sample=None):
    """Whether the task asks for a presentation: its words (dia, slide, Folie, prezentáció,
    Präsentation, deck, PowerPoint...), or its sample is a .pptx/.potx."""
    if str(sample or "").lower().rsplit(".", 1)[-1] in ("pptx", "potx"):
        return True
    return bool(_DECK_WORD.search(_fold(query)))


# -- the outline file -----------------------------------------------------------------------

def _named(path):
    stem = str(path).rsplit("/", 1)[-1].rsplit(".", 1)[0]
    words = [word for word in re.split(r"[^a-z0-9]+", _fold(stem)) if word]
    return any(word.startswith(key) for word in words for key in _OUTLINE_WORDS)


def _ask(model, system, user, check):
    """One call and one correction: check(data) -> (result, errors); the last usable
    result, None when there was none."""
    message, history, result = user, None, None
    for _ in range(ATTEMPTS):
        reply = model(system, message, history=history, num_predict=NUM_PREDICT,
                      timeout=TIMEOUT)
        content = reply.get("content") if isinstance(reply, dict) else reply
        history = [{"role": "user", "content": user},
                   {"role": "assistant", "content": content}]
        try:
            data = task_report._json_object(content)
        except task_report.ReportError as e:
            message = "Your reply could not be used: %s. Reply with the whole JSON object." % e
            continue
        result, errors = check(data)
        if not errors:
            return result
        message = ("These parts of your reply cannot be used: %s. Reply with the whole JSON "
                   "object again." % "; ".join(errors[:20]))
    return result


PICK_SYSTEM = (
    "You choose the OUTLINE of a presentation: the document, among the listed files, that lists "
    "the slides to make (their order and titles). Data files (tables, figures) and earlier "
    "reports are not outlines. Reply with one JSON object only: {\"outline\": \"<path of the "
    "file>\"}, or {\"outline\": null} when none of the files is the outline.")


def pick_file(query, texts, model):
    """The path of the source that is the task's outline, or None. A file named as an outline
    is it; several of them, or none while the request speaks of an outline, are the model's
    to mark (one call). `texts`: [(path, text)] of the task's documents."""
    texts = [(path, text) for path, text in texts or () if str(text or "").strip()]
    if not texts:
        return None
    named = [item for item in texts if _named(item[0])]
    if len(named) == 1:
        return named[0][0]
    if named:
        asked = _fold(query)
        mentioned = [item for item in named
                     if _fold(item[0].rsplit("/", 1)[-1]) in asked
                     or _fold(item[0].rsplit("/", 1)[-1].rsplit(".", 1)[0]) in asked]
        if len(mentioned) == 1:
            return mentioned[0][0]
        choices = named
    elif any(word in _fold(query) for word in _OUTLINE_WORDS):
        choices = texts
    else:
        return None
    choices = choices[:MAX_PICK_FILES]
    paths = {path.casefold(): path for path, _ in choices}
    lines = ["REQUEST:", str(query or "")[:2000], "", "FILES:"]
    for path, text in choices:
        lines.append("- %s: %s" % (path, " ".join(str(text).split())[:200]))

    def check(data):
        value = data.get("outline")
        if value is None:
            return "", []
        found = paths.get(str(value).strip().casefold())
        if found is None:
            return None, ["%r is not one of the listed files" % (value,)]
        return found, []

    return _ask(model, PICK_SYSTEM, "\n".join(lines), check) or None


# -- the content ----------------------------------------------------------------------------

FILL_SYSTEM = """You fill the slides of a presentation from a finished report. The OUTLINE says \
which slides to make, in which order and under which titles: follow it exactly, one entry per \
outline slide. Write the content of each slide from the REPORT and the SOURCES only.

Reply with one JSON object only:
{"title": "<deck title>", "company": "<organisation name>", "slides": [{"n": 1, "title": "<slide \
title>", "bullets": ["..."], "table": "t1"}]}

Rules:
- Write in %(language)s. Short bullets: at most 7 per slide, each under 120 characters, plain text. \
Open a bullet with its key words and a colon where that helps ("Risk: the late delivery"); the slide \
shows them bold.
- Every figure (number, amount, percentage) in a bullet must be one of the report's tables, the \
sources or the request, written as there. Never calculate, estimate or invent a figure; where the \
slide needs a figure you do not have, write %(mark)s in its place.
- "table": the id of one of the report's TABLES to show on the slide, only where the outline asks \
for a table or the figures of one; otherwise null. Never invent an id.
- The first outline slide is the cover: no bullets; "title" is the deck's title only when the \
outline gives it none; "company" is the organisation the deck is for only when the request or the \
COMPANY line names it, else null.
- "title" of the other slides: keep the outline's title%(titles)s.
"""


def _numeric_columns(table):
    """The indexes of the columns whose filled values are all numbers (a chart's values)."""
    found = []
    for index in range(len(table["columns"])):
        values = [row[index] for row in table["rows"]
                  if index < len(row) and row[index] not in (None, "")]
        if values and all(isinstance(value, (int, float)) and not isinstance(value, bool)
                          for value in values):
            found.append(index)
    return found


def _prompt(report, query, outline, outline_text, company, texts, design=False):
    import office_agent
    lines = ["REQUEST:", str(query or "")[:3000], ""]
    if company:
        lines += ["COMPANY: %s" % company, ""]
    if design:
        notes = task_report._bullet_notes(report)
        if notes:
            lines += ["FOR THE PRESENTER (assumptions, open questions, not covered):"]
            lines += ["- %s" % line for line in notes]
    elif outline:
        lines.append("OUTLINE (fixed):")
        for number, slide in enumerate(outline, 1):
            lines.append("%d. %s%s%s" % (number, slide["title"] or "(cover)",
                                         " - " + slide["hint"] if slide["hint"] else "",
                                         " [cover]" if slide["cover"] else ""))
    else:
        lines += ["OUTLINE DOCUMENT (list its slides, in order, under its titles):",
                  outline_text[:MAX_FILE_CHARS]]
    lines += ["", "REPORT: %s" % report.get("title", "")]
    if report.get("summary"):
        lines += ["Summary: %s" % report["summary"]]
    for section in report.get("sections") or []:
        if section.get("heading") or section.get("text"):
            lines.append("Section %s: %s" % (section.get("heading") or "", section.get("text")))
    lines += [""] + task_report.settled_category_lines(report)
    lines += ["TABLES (the code inserts them; you only name one):"]
    lines += task_report.settled_amount_lines(report)
    for table in report.get("tables") or []:
        lines.append('%s "%s" (%d rows)' % (table["id"], table["name"], len(table["rows"])))
        lines.append("  columns: " + " | ".join(table["columns"]))
        if design:
            numeric = [table["columns"][index] for index in _numeric_columns(table)]
            lines.append("  numeric columns: " + (" | ".join(numeric) if numeric else "(none)"))
        formats = task_report.column_formats(table)
        for row in table["rows"][:task_report.PROMPT_ROWS]:
            lines.append("  " + " | ".join(
                task_report.display(value, fmt, report["lang"])
                for value, fmt in zip(row, formats)))
        if len(table["rows"]) > task_report.PROMPT_ROWS:
            lines.append("  (%d more rows)" % (len(table["rows"]) - task_report.PROMPT_ROWS))
    if not report.get("tables"):
        lines.append("(none)")
    block = office_agent.texts_block(texts)
    if block:
        lines += ["", "SOURCES:", block]
    return "\n".join(lines)


def _scale_stated(scale, units):
    """Whether a scale word of that size (million, ezer, ...) is written in `units`."""
    words = re.findall(r"[^\W\d_]+\.?", units)
    return any(pattern.match(word) for pattern, factor in task_report._SCALES
               if factor == scale for word in words)


def _vetted(text, grounding, limit):
    """`text` with the words of the report's vocabulary only (Vocabulary.vet), cut at a word
    boundary to `limit`; `grounding` carries the vocabulary of the deck being planned."""
    vocabulary = getattr(grounding, "vocabulary", None)
    return _clip(vocabulary.vet(text, limit) if vocabulary is not None else text, limit)


def _bullets(value, grounding, mark, units=""):
    """The bullets with every ungrounded figure replaced by the placeholder. "2 117 millió
    Ft" is grounded when the table holds 2 117 and the request, the outline or a table
    says "millió": a sheet in millions is read as the sheet states it."""
    out = []
    for item in value if isinstance(value, list) else []:
        for line in task_report._deck_lines(item if isinstance(item, str) else ""):
            bad = [(start, end) for start, end, _, body, scale in task_report.numbers_in(line)
                   if not grounding.has(body, scale)
                   and not (scale != 1.0 and grounding.has(body)
                            and _scale_stated(scale, units))]
            for start, end in reversed(bad):
                line = line[:start] + mark + line[end:]
            line = _vetted(line, grounding, MAX_BULLET)
            if line:
                out.append(line)
    return out[:MAX_BULLETS]


def _fill(report, query, outline, outline_text, company, texts, grounding, model):
    """The checked slide entries of the model: [{"title", "bullets", "table"}] (one per
    outline slide when there is an outline), title and company of the deck."""
    lang = report["lang"]
    mark = mark_text(lang)
    tables = {table["id"] for table in report.get("tables") or []}
    units = " ".join([str(query or ""), outline_text] + [
        " ".join([str(table["name"])] + [str(column) for column in table["columns"]])
        for table in report.get("tables") or []])
    system = FILL_SYSTEM % {
        "language": task_report.LANG_NAMES.get(lang, "English"), "mark": mark,
        "titles": "" if outline else " (list the outline document's own titles)"}

    def check(data):
        entries = data.get("slides")
        if not isinstance(entries, list) or not entries:
            return None, ["\"slides\" is not a list of slides"]
        slides = []
        for entry in entries:
            entry = entry if isinstance(entry, dict) else {}
            table = entry.get("table")
            slides.append({
                "title": _vetted(task_report._plain(entry.get("title"), MAX_TITLE).replace(
                    "\n", " "), grounding, MAX_TITLE),
                "bullets": _bullets(entry.get("bullets"), grounding, mark, units),
                "table": table if isinstance(table, str) and table in tables else None})
        if not outline and not any(slide["title"] for slide in slides):
            return None, ["the slides have no titles"]
        head = _vetted(task_report._plain(data.get("title"), MAX_TITLE).replace("\n", " "),
                       grounding, MAX_TITLE)
        name = data.get("company")
        return {"slides": slides, "title": head,
                "company": name.strip()[:MAX_TITLE] if isinstance(name, str) else ""}, []

    return _ask(model, system, _prompt(report, query, outline, outline_text, company, texts),
                check)


DESIGN_SYSTEM = """You design a presentation from a finished report: the slides a person can \
present to managers, not the report cut into slides. No outline is given: you choose the slides.

Reply with one JSON object only:
{"title": "<deck title>", "subtitle": "<one line under the title>", "company": "<organisation \
name>", "slides": [{"kind": "<kind>", \
"title": "...", "bullets": ["..."], "kpis": [{"value": "...", "label": "..."}], "chart": \
{"table": "t1", "label": "<column>", "values": ["<column>"], "type": "bar"}, "table": "t1", \
"columns": [{"heading": "...", "bullets": ["..."]}, {"heading": "...", "bullets": ["..."]}], \
"notes": "..."}]}
Leave out the keys a slide does not use.

Rules:
- Write in %(language)s. %(count)s The first is the cover (kind "cover": the \
deck's title, no bullets; "subtitle" says in a few words what the deck covers, e.g. the subject \
and the period); the last is the closing (kind "closing": the conclusions and the next \
steps). An "agenda" slide only for a deck of more than 7 slides; "section" slides (a title only) \
only between larger parts.
- Each content slide's title is its message, one statement under 70 characters ("Budapest brings \
half of the Q4 revenue"), not a topic label ("Revenue by region").
- The deck answers every question of the REQUEST (which, how many, how much, why, what next), \
each in a bullet with its figures: "how much" the amount of the tables, "why" from a document the \
values it compares ("limit 50 kg, measured 62 kg"). With a fixed number of slides, put two \
answers on one slide rather than leave one out.
- At most 5 bullets a slide, each a short phrase under 15 words, no paragraphs. Open a bullet with \
its key words and a colon where that helps the reader ("Budapest: half of the Q4 revenue"); the \
slide shows the key words bold. Do not write on a \
slide what its chart or table already shows, and do not repeat a figure on several slides.
- Every figure (number, amount, percentage) must be one of the report's tables, the sources or the \
request, written as there. Never calculate, estimate or invent a figure; where you need one you do \
not have, leave that point out: never write a placeholder, the deck goes to managers as it is.
- kind "kpi": 2 to 4 key figures, "value" the figure with its unit as in the tables, "label" what \
it is in a few words.
- kind "chart": "chart" names a table by its id, its "label" column (the categories, at most \
%(points)d rows) and 1 to 3 of its numeric columns as "values", with "type" "bar" (compare), "line" \
(a series over time) or "pie" (shares of a whole, one value column). The code draws it from the \
stored rows: never write the data. Managers read a chart faster than figures: draw at least one \
chart when a table has 2 to %(points)d rows and a numeric column, and put compared figures in a \
chart rather than in bullets.
- kind "table": "table" is a table id, only where the reader needs the rows; a table at most once \
as a table in the deck. A chart may show other columns of a table shown elsewhere, never the same \
columns twice.
- kind "columns": 2 or 3 groups side by side (options, regions, risks and measures, before and \
after): "columns", each a short heading and at most 4 bullets. Prefer it to a long bullet list \
whose points fall into groups. ("comparison" is the same with two columns.)
- kind "bullets": bullets only.
- "notes": 2 to 4 sentences the presenter says on the slide: the context, the reason, the caveats \
(the assumptions and open questions belong here, not on the slides).
- Use only the listed table ids and their exact column names. "company": the organisation the deck \
is for only when the request or the COMPANY line names it, else null.
"""

KINDS = ("cover", "agenda", "section", "bullets", "kpi", "chart", "table", "comparison",
         "columns", "closing")
CHART_TYPES = ("bar", "line", "pie")
MIN_DESIGN_SLIDES = 3
DESIGN_SLIDES = (5, 12)
MAX_CHART_POINTS = 12
MAX_CHART_SERIES = 3
MAX_KPIS = 4
MAX_NOTES = 1200


def _ground(text, grounding, mark, units, limit=MAX_BULLET):
    """One line of text with every ungrounded figure replaced by the placeholder."""
    lines = _bullets([" ".join(str(text or "").split())], grounding, mark, units)
    return _clip(lines[0] if lines else "", limit)


def _chart_spec(value, tables):
    """(chart, error) of a slide's chart entry: the table, its label column and its numeric
    value columns, checked against the stored rows; the data stay the code's."""
    if not isinstance(value, dict):
        return None, "\"chart\" is not an object"
    table = tables.get(value.get("table"))
    if table is None:
        return None, "chart table %r is not one of the TABLES" % (value.get("table"),)
    columns = list(table["columns"])
    label = value.get("label")
    if label not in columns:
        return None, "chart label column %r is not a column of %s" % (label, table["id"])
    names = value.get("values")
    names = [names] if isinstance(names, str) else names
    numeric = {columns[index] for index in _numeric_columns(table)}
    if not isinstance(names, list) or not names or any(name not in numeric for name in names):
        return None, "chart values of %s must be its numeric columns (%s)" % (
            table["id"], ", ".join(sorted(numeric)) or "none")
    names = list(dict.fromkeys(names))[:MAX_CHART_SERIES]
    if not 2 <= len(table["rows"]) <= MAX_CHART_POINTS:
        return None, "table %s has %d rows; a chart takes 2 to %d" % (
            table["id"], len(table["rows"]), MAX_CHART_POINTS)
    kind = value.get("type") if value.get("type") in CHART_TYPES else "bar"
    if kind == "pie":
        index = columns.index(names[0])
        if len(names) > 1 or any(isinstance(row[index], (int, float)) and row[index] < 0
                                 for row in table["rows"] if index < len(row)):
            kind = "bar"
    return {"table": table["id"], "label": label, "values": names, "type": kind}, None


def _unmarked_title(text, mark):
    """A title that still holds the placeholder after the correction: the words before
    it (two at least), else the words after it, never the placeholder."""
    before, _, after = text.partition(mark)
    before = before.rstrip(" ,;:\u2013-")
    if len(before.split()) >= 2:
        return before
    return " ".join(after.replace(mark, " ").split()).strip(" ,;:\u2013-")


def _design(report, query, company, texts, grounding, model, count=None):
    """The model's own slides when no outline is given: [{"kind", "title", "bullets", "kpis",
    "chart", "table", "columns", "notes"}], title, subtitle and company of the deck; every
    figure checked, every table, column and chart checked against the stored ones. AL11: a
    line with a figure no table, source or request holds is asked again once, then left out
    (the slide's "left_out" counts them): a placeholder never goes on a slide. `count`: the
    slides the request asks for (asked_count), the cover included."""
    lang = report["lang"]
    mark = mark_text(lang)
    tables = {table["id"]: table for table in report.get("tables") or []}
    units = " ".join([str(query or "")] + [
        " ".join([str(table["name"])] + [str(column) for column in table["columns"]])
        for table in tables.values()])
    if count:
        count_rule = ("Exactly %d slides, the cover and the closing included: the request asks "
                      "for %d." % (count, count))
    else:
        count_rule = "%d to %d slides." % DESIGN_SLIDES
    system = DESIGN_SYSTEM % {
        "language": task_report.LANG_NAMES.get(lang, "English"), "count": count_rule,
        "points": MAX_CHART_POINTS}
    least = min(MIN_DESIGN_SLIDES, count or MIN_DESIGN_SLIDES)

    def check(data):
        entries = data.get("slides")
        if not isinstance(entries, list) or len(entries) < least:
            return None, ["\"slides\" is not a list of at least %d slides" % least]
        errors, slides, used, drawn = [], [], set(), set()
        if count and len(entries) != count:
            errors.append("the request asks for exactly %d slides (the cover and the closing "
                          "included), the reply has %d" % (count, len(entries)))

        def unmarked(lines, number, slide):
            kept = []
            for line in lines:
                if mark in line:
                    errors.append("slide %d: \"%s\" needs a figure that no table, source or "
                                  "request holds (%s): write one of theirs or leave the point "
                                  "out" % (number, line[:120], mark))
                    slide["left_out"] = slide.get("left_out", 0) + 1
                else:
                    kept.append(line)
            return kept

        def text_list(value, limit, number, slide):
            items = value if isinstance(value, list) else []
            lines = [line for line in _bullets([item for item in items if isinstance(item, str)],
                                               grounding, mark, units) if line]
            return unmarked(lines, number, slide)[:limit]

        def one(value, limit, number, slide):
            line = _ground(value, grounding, mark, units, limit)
            return (unmarked([line], number, slide) or [""])[0] if line else ""

        for number, entry in enumerate(entries[:pptx_master.SETTINGS["max_slides"]], 1):
            entry = entry if isinstance(entry, dict) else {}
            kind = entry.get("kind") if entry.get("kind") in KINDS else None
            if number == 1:
                kind = "cover"
            slide = {"kind": kind}
            title = _ground(entry.get("title"), grounding, mark, units, MAX_TITLE)
            if mark in title:
                errors.append("slide %d: the title \"%s\" needs a figure that no table, source "
                              "or request holds: write one of theirs or a title without it"
                              % (number, title))
                title = _unmarked_title(title, mark)
            slide["title"] = title
            slide["bullets"] = text_list(entry.get("bullets"), MAX_BULLETS, number, slide)
            notes = _ground(entry.get("notes"), grounding, mark, units, MAX_NOTES)
            if mark in notes:
                notes = " ".join(part for part in task_report._plain_sentences(notes)
                                 if mark not in part)
            if notes:
                slide["notes"] = notes
            if entry.get("chart") and kind not in ("cover", "section"):
                chart, error = _chart_spec(entry["chart"], tables)
                key = chart and (chart["table"], frozenset(chart["values"]))
                if error:
                    errors.append("slide %d: %s" % (number, error))
                elif key in drawn:
                    errors.append("slide %d: the same columns of table %s are drawn twice"
                                  % (number, chart["table"]))
                else:
                    slide["chart"] = chart
                    drawn.add(key)
            table = entry.get("table")
            if table and kind not in ("cover", "section") and not slide.get("chart"):
                if table not in tables:
                    errors.append("slide %d: table %r is not one of the TABLES" % (number, table))
                elif table in used:
                    errors.append("slide %d: table %s is shown twice as a table"
                                  % (number, table))
                else:
                    slide["table"] = table
                    used.add(table)
            kpis = []
            for item in entry.get("kpis") if isinstance(entry.get("kpis"), list) else []:
                if isinstance(item, dict) and str(item.get("value") or "").strip():
                    value = one(item["value"], 40, number, slide)
                    label = _ground(item.get("label"), grounding, mark, units, 80)
                    if value and mark not in label:
                        kpis.append({"value": value, "label": label})
            if kpis:
                slide["kpis"] = kpis[:MAX_KPIS]
            columns = []
            for item in entry.get("columns") if isinstance(entry.get("columns"), list) else []:
                if isinstance(item, dict):
                    heading = _ground(item.get("heading"), grounding, mark, units, MAX_TITLE)
                    columns.append({"heading": _unmarked_title(heading, mark)
                                    if mark in heading else heading,
                                    "bullets": text_list(item.get("bullets"), 6, number,
                                                         slide)})
            if len(columns) >= 2:
                slide["columns"] = columns[:pptx_master.MAX_COLUMNS]
            if slide["kind"] is None:
                slide["kind"] = ("chart" if slide.get("chart") else "table" if slide.get("table")
                                 else "kpi" if slide.get("kpis") else "columns"
                                 if slide.get("columns") else "bullets")
            if not slide["title"] and kind != "cover":
                errors.append("slide %d has no title" % number)
            slides.append(slide)
        head = _ground(task_report._plain(data.get("title"), MAX_TITLE).replace("\n", " "),
                       grounding, mark, units, MAX_TITLE)
        if mark in head:
            head = _unmarked_title(head, mark)
        subtitle = _ground(task_report._plain(data.get("subtitle"), MAX_TITLE).replace(
            "\n", " "), grounding, mark, units, MAX_TITLE)
        name = data.get("company")
        return {"slides": slides, "title": head,
                "subtitle": "" if mark in subtitle else subtitle,
                "company": name.strip()[:MAX_TITLE] if isinstance(name, str) else ""}, errors

    return _ask(model, system,
                _prompt(report, query, None, "", company, texts, design=True), check)


_TOTAL_WORDS = ("osszes", "osszesen", "total", "sum", "summe", "gesamt", "i alt", "ialt",
                "insgesamt")


def _auto_chart(table, codes):
    """The chart spec of a stored table the deck may draw on its own: 2 to MAX_CHART_POINTS
    rows, a label column of distinct values (text, or whole years: a line) and a number
    column (the method's extract column, else one the table's name names, else the first),
    no total row that would dwarf the rest.
    One series: the code cannot tell whether two number columns share a unit."""
    rows, columns = table["rows"], list(table["columns"])
    if not 2 <= len(rows) <= MAX_CHART_POINTS:
        return None
    formats = task_report.column_formats(table, codes)
    numeric = _numeric_columns(table)
    values = [index for index in numeric
              if formats[index].startswith(("number:", "percent:", "points:"))]
    label = next((index for index in range(len(columns))
                  if index not in numeric or formats[index] == "year"), None)
    if label is None or not values:
        return None
    names = [row[label] if label < len(row) else None for row in rows]
    if any(name in (None, "") for name in names) or len(set(map(str, names))) < len(names):
        return None
    if any(re.match(r"(?:%s)\b" % "|".join(_TOTAL_WORDS), _fold(name).strip())
           for name in names):
        return None
    extract = (table.get("extract") or {}).get("column")
    named = [index for index in values
             if re.search(r"(?<!\w)%s(?!\w)" % re.escape(_fold(columns[index])),
                          _fold(table.get("name")))]
    value = extract if extract in values else (named or values)[0]
    return {"table": table["id"], "label": columns[label], "values": [columns[value]],
            "type": "line" if formats[label] == "year" else "bar"}


def _add_chart(report, slides):
    """A chart slide after the first content slide when the model drew none: a picture
    reads faster than figures in bullets (customer feedback, office-teszt-8). Only a table
    the deck does not show as a table, so no figure is shown twice."""
    if any(slide.get("chart") for slide in slides) or \
            len(slides) >= pptx_master.SETTINGS["max_slides"]:
        return
    shown = {slide.get("table") for slide in slides}
    for table in report.get("tables") or []:
        if table["id"] in shown:
            continue
        chart = _auto_chart(table, report.get("codes"))
        if chart:
            break
    else:
        return
    first = next((index for index, slide in enumerate(slides)
                  if slide["kind"] not in ("cover", "agenda", "section")), len(slides) - 1)
    if slides[first]["kind"] != "closing":
        first += 1
    title = task_report.pretty_label(table.get("name") or chart["values"][0])
    slides.insert(first, {"kind": "chart", "title": " ".join(str(title).split())[:MAX_TITLE],
                          "bullets": [], "chart": chart})


LEFT_OUT = {
    "en": "{n} point(s) of this slide were left out: their figures are in none of the "
          "tables or sources.",
    "hu": "A diáról {n} pont kimaradt: a számuk egyik táblában és forrásban sincs meg.",
    "da": "{n} punkt(er) på dette slide er udeladt: deres tal står ikke i nogen tabel "
          "eller kilde.",
    "de": "{n} Punkt(e) dieser Folie wurden weggelassen: ihre Zahlen stehen in keiner "
          "Tabelle und keiner Quelle.",
}


def _empty(slide):
    return not (slide.get("bullets") or slide.get("kpis") or slide.get("columns") or
                slide.get("chart") or slide.get("table"))


def _designed(report, found, query, name, count=None):
    """The deck record of the model's own slides. A table or chart slide whose table or chart
    was refused is a bullet slide when its bullets carry it, else left out (its notes go to
    the slide before): an empty slide under a title is no slide; nor is one whose every point
    was left out for a figure no source holds (AL11). `count` (asked_count): the deck has at
    most that many slides, the cover and the closing kept, and no chart slide is added."""
    lang = report.get("lang")
    slides = []
    for slide in found["slides"]:
        if not (slide["kind"] in ("cover", "section") or slide["title"]):
            continue
        left_out = slide.pop("left_out", 0)
        if left_out:
            slide["notes"] = " ".join(filter(None, [slide.get("notes"), LEFT_OUT.get(
                lang, LEFT_OUT["en"]).format(n=left_out)]))[:MAX_NOTES]
        if slide["kind"] in ("table", "chart") and not (slide.get("table") or
                                                        slide.get("chart")):
            if len(slide["bullets"]) < 2:
                if slide.get("notes") and slides:
                    before = slides[-1]
                    before["notes"] = " ".join(filter(None, [before.get("notes"),
                                                             slide["notes"]]))[:MAX_NOTES]
                continue
            slide = dict(slide, kind="bullets")
        if left_out and slides and slide["kind"] not in ("cover", "section") and _empty(slide):
            before = slides[-1]
            before["notes"] = " ".join(filter(None, [before.get("notes"), slide.get("notes")]))[
                :MAX_NOTES]
            continue
        slides.append(slide)
    if len(slides) < min(MIN_DESIGN_SLIDES, count or MIN_DESIGN_SLIDES):
        return None
    if count:
        if len(slides) > count:
            slides = slides[:count - 1] + slides[-1:]
    else:
        _add_chart(report, slides)
    deck_title = slides[0]["title"] or found["title"] or report.get("title") or ""
    slides[0] = dict(slides[0], title=deck_title, bullets=[])
    for slide in slides:
        slide["cover"] = slide["kind"] == "cover"
    company_line = name or (found["company"] if _named_in(found["company"], query) else "")
    subtitle = found.get("subtitle") or ""
    if _fold(subtitle) == _fold(deck_title):
        subtitle = ""
    deck = {"version": VERSION, "source": "design", "title": deck_title,
            "subtitle": subtitle, "company": company_line, "slides": slides}
    if count:
        deck["count"] = count
    return deck


def company_name(facts):
    """The visible name of the company profile ({(group, field): value},
    company_profile.document_facts): its short name, else its name."""
    facts = facts or {}
    return facts.get(("legal", "short_name")) or facts.get(("legal", "name")) or ""


def _named_in(name, *texts):
    folded = _fold(name)
    return bool(folded) and any(folded in _fold(text) for text in texts)


def plan(report, result, query, texts, model, company=None, store=None, sample=None):
    """The deck record for `report["deck"]`, or None: no outline, no model, an unusable
    reply (the report's own deck then). `company`: the company profile's document facts the
    caller may see. A cancelled model call (its error's code "cancelled") goes up."""
    try:
        deck = _plan(report, result, query, texts, model, company, store, sample)
        if deck and report.get("settled_categories"):
            _settle_category_claims(deck, report, result)
        return deck
    except Exception as e:  # noqa: BLE001 -- the task keeps the report's own deck
        if getattr(e, "code", None) == "cancelled":
            raise
        _warn("deck outline not used: %s: %s" % (type(e).__name__, e))
        return None


def _settle_category_claims(deck, report, result):
    """The deck designer writes new prose after the report editor has settled its claims."""
    claims = []

    def settle(text, context="", aliases=None):
        wrong = returns_checks.prose_claims(context + text, report["settled_categories"],
                                           report["lang"], report.get("settled_category_total"), aliases)
        wrong = [item for item in wrong if item["start"] >= len(context)]
        claims.extend("%s %s" % (item["said"], item["noun"]) for item in wrong)
        written, _ = count_claims.repair(context + text, wrong)
        return written[len(context):]

    for item in [deck, *deck["slides"]]:
        aliases = returns_checks.coordinated_aliases(item.get("notes") or "", report["settled_categories"])
        for key in ("title", "subtitle", "notes"):
            if item.get(key):
                item[key] = settle(item[key], aliases=aliases if key != "notes" else None)
        for part in [item, *item.get("columns", [])]:
            if part.get("heading"):
                part["heading"] = settle(part["heading"])
            if part.get("bullets"):
                part["bullets"] = [settle(line) for line in part["bullets"]]
        for kpi in item.get("kpis", []):
            kpi["label"] = settle(kpi["label"])
            kpi["value"] = settle(kpi["value"], kpi["label"] + ": ")
    if claims:
        task_report._settle_count_claims(report, result, claims)


def _plan(report, result, query, texts, model, company, store, sample):
    if model is None or not wants(query, sample):
        return None
    outline, outline_text, source = from_request(query), "", "request"
    count = None
    if not outline:
        path = pick_file(query, texts, model)
        if path:
            outline_text = dict(texts).get(path) or ""
            outline, source = from_text(outline_text), path
        else:
            count = asked_count(query)
            if count:
                # AL11: the report's own deck (no design, an unusable one) keeps it too
                report["deck_count"] = count
            if not SETTINGS["design"]:
                return None
    if outline:
        outline = outline[:pptx_master.SETTINGS["max_slides"]]
    grounding = task_report.grounding_of(result, store, texts)
    grounding.add_text(query)
    grounding.add_text(outline_text)
    name = company_name(company)
    grounding.vocabulary = vocabulary_of(report, result, query, outline_text, texts, store, name)
    if not outline and not outline_text:
        found = _design(report, query, name, texts, grounding, model, count)
        return _designed(report, found, query, name, count) if found else None
    found = _fill(report, query, outline, outline_text, name, texts, grounding, model)
    if not found:
        return None
    mark = mark_text(report["lang"])
    entries = found["slides"]
    if outline:
        entries = [entries[index] if index < len(entries) else
                   {"title": "", "bullets": [], "table": None} for index in range(len(outline))]
        titles = [slide["title"] for slide in outline]
        covers = [slide["cover"] for slide in outline]
    else:
        entries = entries[:pptx_master.SETTINGS["max_slides"]]
        titles = [entry["title"] for entry in entries]
        covers = [index == 0 and not _is_content(entry["title"])
                  for index, entry in enumerate(entries)]
    deck_title = found["title"] or report.get("title") or ""
    company_line = name or (found["company"] if _named_in(found["company"], query,
                                                          outline_text) else "")
    slides = []
    for entry, title, cover in zip(entries, titles, covers):
        if cover:
            slides.append({"title": title or entry["title"] or deck_title, "cover": True,
                           "bullets": [], "table": None})
            continue
        bullets = entry["bullets"]
        if not bullets and not entry["table"]:
            bullets = [mark]
        slides.append({"title": title or entry["title"] or deck_title, "cover": False,
                       "bullets": bullets, "table": entry["table"]})
    if not slides:
        return None
    return {"version": VERSION, "source": source, "title": slides[0]["title"] if covers[0]
            else deck_title, "company": company_line, "slides": slides}
