"""The visual check of a designed deck (office-teszt-8, item 7): the model looks at the slides.

A deck the model designed (deck_outline, source "design") is written, drawn to pictures by the
deck renderer (deck_render_client) and shown to the model in one call; it names what a viewer
would notice, slide by slide, from a fixed list, and the code makes the fixes on the deck record:

    crowded     too much text, cut off or too small: at most CROWDED_BULLETS shorter bullets
                (the first sentence of a long one), a column at most CROWDED_BULLETS, no text
                above a table; what goes is the presenter's notes, word for word
    empty       a slide mostly empty: a key-figure slide takes the bullets of a short bullet
                slide after it; a slide of a title alone goes (its notes to the slide before)
    duplicate   the same as another slide: the plainer one goes (a chart or a table is kept
                before key figures or columns, those before bullets; else the later goes), its
                text the notes of the one kept
    language    a word not in the deck's language: replaced where it stands on that slide
                (title, bullets, columns, key-figure labels); never a word with a digit, so
                no figure changes, nor another form of the same word ("trend" / "trendek")

The model never writes the slides: it only points. One round: the deck is not drawn again. The
cover and the closing slide are never dropped, the sources slide is not the deck's (never
touched), and a deck keeps deck_outline.MIN_DESIGN_SLIDES slides. Every failure (no renderer,
no pictures, no model, a reply that is no JSON) leaves the deck as it was. Pure stdlib.

    ADAPTER_DECK_VISION   on|off (default on; an invalid value is the default)

    check(report, write, pictures, model)  the fixes made ([{"slide", "problem"}]) or None;
                                           report["deck"]["vision"] records the check
"""
import difflib
import io
import os
import posixpath
import re
import sys
import zipfile
from xml.etree import ElementTree

import deck_outline
import task_report

PROBLEMS = ("crowded", "empty", "duplicate", "language")
WIDTH = 768                 # the pictures' width: legible text, a few hundred tokens a slide
MAX_PICTURES = 16           # slides shown to the model; the rest are not checked
NUM_PREDICT = 2048
TIMEOUT = 600.0
CROWDED_BULLETS = 3
CROWDED_CHARS = 90          # a kept bullet of a crowded slide longer than this: its first sentence
MAX_WORD = 60
SPELL_CUTOFF = 0.88         # a replacement this close to a word the report writes is that word

_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_PART = re.compile(r"\s\(\d+/\d+\)$")


def _warn(message):
    sys.stderr.write("[adapter] %s\n" % message)


def settings(env=None):
    """ADAPTER_DECK_VISION on|off (default on; an invalid value is the default): whether a
    designed deck is drawn and shown to the model before it is offered."""
    env = os.environ if env is None else env
    raw = (env.get("ADAPTER_DECK_VISION") or "").strip().lower()
    if raw in ("", "on", "1", "true", "yes"):
        return {"vision": True}
    if raw in ("off", "0", "false", "no"):
        return {"vision": False}
    _warn("ADAPTER_DECK_VISION=%r is not on|off -> on" % raw)
    return {"vision": True}


SETTINGS = settings()


def applies(report):
    """Whether the report's deck is one the check may change: the model's own design."""
    deck = (report or {}).get("deck") or {}
    return SETTINGS["vision"] and deck.get("source") == "design" and bool(deck.get("slides"))


# -- the written deck --------------------------------------------------------------------

def slide_titles(data):
    """The title of each slide of the .pptx `data`, in the deck's order ("" for a slide
    without a title)."""
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        root = ElementTree.fromstring(package.read("ppt/presentation.xml"))
        rels = ElementTree.fromstring(package.read("ppt/_rels/presentation.xml.rels"))
        targets = {rel.get("Id"): rel.get("Target") for rel in rels.iter("{%s}Relationship" % _REL)}
        titles = []
        for item in root.iter("{%s}sldId" % _P):
            target = targets.get(item.get("{%s}id" % _R)) or ""
            name = target.lstrip("/") if target.startswith("/") else \
                posixpath.normpath("ppt/" + target)
            slide = ElementTree.fromstring(package.read(name))
            title = ""
            for shape in slide.iter("{%s}sp" % _P):
                head = shape.find("{%s}nvSpPr/{%s}cNvPr" % (_P, _P))
                if head is not None and head.get("name") == "Title":
                    title = "".join(t.text or "" for t in shape.iter("{%s}t" % _A))
                    break
            titles.append(" ".join(title.split()))
    return titles


def _same(a, b):
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


def _inflected(wrong, right):
    """Two forms of one word ("trend" / "trendek"): a word's ending, not another language."""
    a, b = wrong.casefold(), right.casefold()
    common = len(os.path.commonprefix([a, b]))
    return common >= max(4, min(len(a), len(b)) - 1)


def slide_map(titles, slides):
    """The deck record's slide index of each written slide, None for one that is not the
    record's (the sources). A table's continuation slides ("Title (2/3)") are their slide's."""
    out, pointer, last = [], 0, None
    for title in titles:
        bare = _PART.sub("", title)
        if pointer < len(slides) and (_same(title, slides[pointer].get("title")) or
                                      _same(bare, slides[pointer].get("title"))):
            last = pointer
            pointer += 1
            out.append(last)
        elif last is not None and bare != title and _same(bare, slides[last].get("title")):
            out.append(last)
        else:
            out.append(None)
    return out


# -- the model ----------------------------------------------------------------------------

SYSTEM = """You check the slides of a presentation by looking at their pictures, as a careful \
presenter does before a meeting. Each picture is one slide, in order; the list names them.

Report only clear problems a viewer would notice, of these kinds:
- "crowded": too much text on the slide: text is cut off, runs over the slide's edge or over \
another element, or is too small to read.
- "empty": most of the slide is empty, e.g. a few cards at the top and nothing below them.
- "duplicate": the slide says the same as another slide; give that slide's number in "same_as".
- "language": a word that is not %(language)s, the presentation's language (e.g. an English word \
in a %(language)s sentence); give the word exactly as it is written in "wrong" and the \
%(language)s word in "right". Names, product names, abbreviations, usual technical terms and \
words in use in %(language)s (also borrowed ones, e.g. trend, marketing, online) are not \
problems; neither is a word's form or ending.

Do not report colours, fonts, the design or whether the content is right. The title slide and \
the sources slide are fine unless their text is cut off.

Reply with one JSON object only:
{"issues": [{"slide": <number>, "problem": "crowded" | "empty" | "duplicate" | "language", \
"same_as": <number>, "wrong": "<word>", "right": "<word>"}]}
No problems: {"issues": []}"""


def _listing(titles, index, slides, lang):
    lines = ["THE PRESENTATION (%s), %d slides:" % (
        task_report.LANG_NAMES.get(lang, "English"), len(titles))]
    for number, (title, at) in enumerate(zip(titles, index), 1):
        if at is None:
            kind = "sources"
        else:
            kind = "title slide" if slides[at].get("cover") else slides[at].get("kind") or "bullets"
        lines.append("%d. [%s] %s" % (number, kind, title or "(no title)"))
    return "\n".join(lines)


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _word(value):
    text = " ".join(str(value or "").split()) if isinstance(value, str) else ""
    if not text or len(text) > MAX_WORD or re.search(r"\d", text):
        return ""
    return text


def issues_of(data, count):
    """The usable issues of the model's reply: a known problem on a slide 1..count."""
    out = []
    for item in (data or {}).get("issues") if isinstance((data or {}).get("issues"), list) else []:
        if not isinstance(item, dict) or item.get("problem") not in PROBLEMS:
            continue
        slide = _number(item.get("slide"))
        if slide is None or not 1 <= slide <= count:
            continue
        issue = {"slide": slide, "problem": item["problem"]}
        if item["problem"] == "duplicate":
            other = _number(item.get("same_as"))
            if other is None or not 1 <= other <= count or other == slide:
                continue
            issue["same_as"] = other
        if item["problem"] == "language":
            wrong, right = _word(item.get("wrong")), _word(item.get("right"))
            if not wrong or not right or _same(wrong, right) or _inflected(wrong, right):
                continue
            issue.update(wrong=wrong, right=right)
        out.append(issue)
    return out


# -- the fixes ------------------------------------------------------------------------------

def _notes(slide, lines):
    lines = [str(line) for line in lines if line]
    if lines:
        slide["notes"] = "\n".join(filter(None, [slide.get("notes") or ""] + lines))[
            :deck_outline.MAX_NOTES]


def _plain(slide):
    return not (slide.get("chart") or slide.get("table") or slide.get("kpis")
                or slide.get("columns"))


def _fixed(slide):
    return slide.get("cover") or slide.get("kind") in ("cover", "closing")


def _shorter(lines, notes):
    kept = []
    for line in lines[:CROWDED_BULLETS]:
        if len(line) > CROWDED_CHARS:
            head = task_report._first_sentence(line)
            if head:
                notes.append(line)
                line = head
        kept.append(line)
    notes.extend(lines[CROWDED_BULLETS:])
    return kept


def _uncrowd(slide):
    if _fixed(slide) and not slide.get("bullets"):
        return False
    before = repr(slide)
    notes = []
    bullets = [str(line) for line in slide.get("bullets") or []]
    if slide.get("table"):
        notes.extend(bullets)
        slide["bullets"] = []
    else:
        room = 2 if (slide.get("chart") or slide.get("kpis")) else CROWDED_BULLETS
        kept = _shorter(bullets, notes)
        notes.extend(kept[room:])
        slide["bullets"] = kept[:room]
    if slide.get("columns"):
        columns = []
        for column in slide["columns"]:
            more = []
            lines = _shorter([str(line) for line in column.get("bullets") or []], more)
            if more:
                notes.append("%s: %s" % (column.get("heading") or "", "; ".join(more)))
            columns.append(dict(column, bullets=lines))
        slide["columns"] = columns
    _notes(slide, notes)
    return repr(slide) != before


def _replace(text, wrong, right):
    pattern = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(wrong))
    return pattern.sub(lambda _: right, text) if isinstance(text, str) else text


def _reword(slide, wrong, right):
    before = repr(slide)
    slide["title"] = _replace(slide.get("title") or "", wrong, right)
    slide["bullets"] = [_replace(line, wrong, right) for line in slide.get("bullets") or []]
    if slide.get("columns"):
        slide["columns"] = [dict(column, heading=_replace(column.get("heading") or "", wrong,
                                                          right),
                                 bullets=[_replace(line, wrong, right)
                                          for line in column.get("bullets") or []])
                            for column in slide["columns"]]
    if slide.get("kpis"):
        slide["kpis"] = [dict(kpi, label=_replace(kpi.get("label") or "", wrong, right))
                         for kpi in slide["kpis"]]
    return repr(slide) != before


def _rank(slide):
    if slide.get("chart") or slide.get("table"):
        return 2
    return 1 if slide.get("kpis") or slide.get("columns") else 0


def _fix(slides, issues, index, floor=None):
    """The fixes of `issues` on the deck record's `slides` (changed in place, the dropped
    ones left out): (slides, [{"slide", "problem"}]). `floor`: the slides the deck keeps
    (deck_outline.MIN_DESIGN_SLIDES, the count the request asks for when it is more)."""
    floor = max(floor or 0, deck_outline.MIN_DESIGN_SLIDES)
    done, gone = [], {}           # a dropped slide -> the slide its text went to

    def at(number):
        return index[number - 1] if 1 <= number <= len(index) else None

    def follow(where):
        while where in gone:
            where = gone[where]
        return where

    for issue in issues:
        where = at(issue["slide"])
        if where is None or issue["problem"] != "language":
            continue
        if _reword(slides[where], issue["wrong"], issue["right"]):
            done.append({"slide": issue["slide"], "problem": "language"})
    for issue in issues:
        where = at(issue["slide"])
        if where is None or issue["problem"] != "crowded" or where in gone:
            continue
        if _uncrowd(slides[where]):
            done.append({"slide": issue["slide"], "problem": "crowded"})

    def left():
        return len(slides) - len(gone)

    def drop(where, into):
        gone_slide = slides[where]
        lines = list(gone_slide.get("bullets") or [])
        if lines:
            lines.insert(0, gone_slide.get("title") or "")
        _notes(slides[into], lines + [gone_slide.get("notes") or ""])
        gone[where] = into

    for issue in issues:
        where = at(issue["slide"])
        if where is None or left() <= floor or (
                where in gone and issue["problem"] != "duplicate"):
            continue
        slide = slides[where]
        if issue["problem"] == "duplicate":
            where, other = follow(where), at(issue["same_as"])
            other = None if other is None else follow(other)
            if other is None or other == where:
                continue
            pair = sorted((where, other))
            loser = min(pair, key=lambda i: (_rank(slides[i]), -i))
            if any(_fixed(slides[i]) for i in pair):
                loser = next((i for i in pair if not _fixed(slides[i])), None)
            if loser is None:
                continue
            drop(loser, other if loser == where else where)
            done.append({"slide": issue["slide"], "problem": "duplicate"})
        elif issue["problem"] == "empty" and not _fixed(slide):
            after = next((i for i in range(where + 1, len(slides)) if i not in gone), None)
            if slide.get("kpis") and not slide.get("bullets") and after is not None and \
                    slides[after].get("kind") == "bullets" and _plain(slides[after]) and \
                    1 <= len(slides[after].get("bullets") or []) <= CROWDED_BULLETS:
                slide["bullets"] = list(slides[after]["bullets"])
                _notes(slide, [slides[after].get("notes") or ""])
                gone[after] = where
                done.append({"slide": issue["slide"], "problem": "empty"})
            elif _plain(slide) and not slide.get("bullets") and slide.get("kind") != "section":
                before = next((i for i in range(where - 1, -1, -1) if i not in gone), None)
                if before is not None:
                    drop(where, before)
                    done.append({"slide": issue["slide"], "problem": "empty"})
    return [slide for number, slide in enumerate(slides) if number not in gone], done


def check(report, write, pictures, model):
    """The visual check of the report's designed deck: `write(report)` -> the .pptx bytes,
    `pictures(data, width)` -> [PNG bytes] or None, `model(system, user, images=..)` -> the
    reply. The deck record is fixed in place; the fixes made, or None when there was no
    check. A cancelled model call (its error's code "cancelled") goes up."""
    if not applies(report):
        return None
    try:
        return _check(report, write, pictures, model)
    except Exception as e:  # noqa: BLE001 -- the deck stays as it was
        if getattr(e, "code", None) == "cancelled":
            raise
        _warn("deck check not used: %s: %s" % (type(e).__name__, e))
        return None


def _words(value, out):
    if isinstance(value, str):
        out.update(re.findall(r"[^\W\d_]{4,}", value))
    elif isinstance(value, dict):
        for item in value.values():
            _words(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _words(item, out)
    return out


def _spelled(issues, report):
    """A replacement word the model misspelled ("konisztensen") is the report's own spelling
    when the report writes a word that close ("konzisztensen")."""
    if not any(issue["problem"] == "language" for issue in issues):
        return issues
    known = {}
    for word in _words(report, set()):
        known.setdefault(word.casefold(), word)
    for issue in issues:
        if issue["problem"] != "language" or " " in issue["right"]:
            continue
        right = issue["right"].casefold()
        if right in known:
            continue
        close = difflib.get_close_matches(right, list(known), n=1, cutoff=SPELL_CUTOFF)
        if close and close[0] != issue["wrong"].casefold() and \
                not _inflected(issue["wrong"], close[0]):
            word = known[close[0]]
            first = word[:1].upper() if issue["right"][:1].isupper() else word[:1].lower()
            issue["right"] = first + word[1:]
    return issues


def _check(report, write, pictures, model):
    deck = report["deck"]
    data = write(report)
    images = pictures(data, WIDTH) if data else None
    if not images:
        return None
    titles = slide_titles(data)
    if len(titles) != len(images):
        _warn("deck check not used: %d slides, %d pictures" % (len(titles), len(images)))
        return None
    titles, images = titles[:MAX_PICTURES], images[:MAX_PICTURES]
    slides = [dict(slide) for slide in deck["slides"]]
    index = slide_map(titles, slides)
    lang = report.get("lang") or "en"
    system = SYSTEM % {"language": task_report.LANG_NAMES.get(lang, "English")}
    reply = model(system, _listing(titles, index, slides, lang), num_predict=NUM_PREDICT,
                  timeout=TIMEOUT, images=images)
    content = reply.get("content") if isinstance(reply, dict) else reply
    try:
        found = task_report._json_object(content)
    except task_report.ReportError as e:
        _warn("deck check reply not used: %s" % e)
        return None
    issues = _spelled(issues_of(found, len(titles)), report)
    fixed_slides, done = _fix(slides, issues, index, deck.get("count"))
    if done:
        deck["slides"] = fixed_slides
    deck["vision"] = {"slides": len(titles), "issues": issues, "fixed": done}
    return done
