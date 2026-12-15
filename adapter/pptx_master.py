"""The company slide master (E32, S5): a deck on the master of a .pptx/.potx.

A presentation (a library template or the sample a task names) lends its slide
master, layouts, theme and pictures (the logo); its own slides are not kept. The
deck's slides go into the placeholders of the master's layouts by kind, so the
fonts, colours and the logo come from the master:

    cover        the layout with a ctrTitle (and a subTitle)
    content      the layout with a title and a body placeholder
    table        a title-only layout (else the content layout), the table as a
                 native a:tbl of at most TABLE_COLUMNS columns under the title
                 (the text, when the slide has one, above it)
    chart        the content layout, a native chart (deck_chart: bar, line or
                 pie, literal data, no workbook) below the bullets
    section      secHead, else a custom layout named a section, with a title
    two columns  twoTxTwoObj (headings in their placeholders) or twoObj, else a
                 custom layout of the same shape, an accent divider between them
    columns      three columns, or two on a master without such a layout: drawn
                 in the body's place (heading, accent rule, bullets) with
                 vertical accent dividers, on the title-only layout

AH2: a master's own layouts of these shapes (of any type, e.g. "obj") are used by the
content: three short parallel bullets (or three designed columns) go on a layout of
three bodies side by side (cards); a short list of TEXT_COLUMNS_MIN lines or more on
the two-content layout in two halves (on a body of text columns, numCol, without one);
a chart with its bullets on a layout of a chart placeholder and a body (its highlights).
A master without such a layout keeps the look above; a slide that "needs" one
("chart_layout") is left out there (offered()).

A slide is a dict: {"title", "bullets": [..], "body": [..], "chart": {...},
"table": {"header", "rows", "align", "weights"?}, "note", "notes", "cover": bool,
"final": bool, "list": bool, "needs"} (docgen.parse_slides makes the first five; "weights" the
columns' relative widths). "notes" (lines) are the presenter's: the
slide's notes page, on the master's notes master, else on a plain one added with a
theme of its own; a slide cut over more slides has them on its first. A text of too many lines goes on
over more slides ("Title (2/3)"); at most ADAPTER_PPTX_MAX_SLIDES (default 30)
slides are written, a "final" slide (the sources) being the last to go.

build(package, slides, ...) -> the .pptx bytes: the package of the master (an
ooxml_guard.OoxmlPackage) is rebuilt with the sample slides, their notes, their
pictures, the thumbnail, the section list and the slide-show lists gone and the
new slides in; the result passes ooxml_guard.check again. FillError(reason) when
the master cannot carry a deck: no_layout (no layout with a title and a body),
master_unsupported (a part whose XML prefixes cannot be kept), master_invalid
(the result fails the closed check).

The task's filler (sample_fill.FILLERS) is in this module too: prepare() makes
the deck of the task's report (task_report.deck_slides) and write() builds it on
the sample's master. Pure stdlib.
"""
import os
import posixpath
import re
import sys
import time
import xml.etree.ElementTree as ET

import deck_chart
import docgen
import ooxml_guard
import ooxml_write

FORMAT = "pptx"
P, A, R, PKG = ooxml_guard.P, ooxml_guard.A, ooxml_guard.R, ooxml_guard.PKG
DEFAULT_MAX_SLIDES = 30
MAX_SLIDES_LIMIT = 200
TABLE_COLUMNS = 6
TABLE_SIZES = (1200, 1100, 1000)    # the table's type: the largest at which the rows fit one slide
GROW_SIZES = ((4, 1800), (6, 1400))  # a short table of at most N columns grows up to this size
MIN_ROWS = 3                        # rows that must fit under a text, else the table goes on its own slide
NOTE_RESERVE = 500000               # EMU kept under a table for its note
LINES_PER_SLIDE = 7
CHARS_PER_SLIDE = 700
LANG_TAGS = {"en": "en-US", "hu": "hu-HU", "da": "da-DK", "de": "de-DE"}
SLIDE_TYPE = ooxml_guard.OOXML + "presentationml.slide+xml"
_SLIDE_RELS = ("slide", "viewProps")


def _warn(message):
    sys.stderr.write("[adapter] %s\n" % message)


def settings(env=None):
    """ADAPTER_PPTX_MAX_SLIDES (1..MAX_SLIDES_LIMIT, default 30; an invalid
    value is the default)."""
    env = os.environ if env is None else env
    raw = (env.get("ADAPTER_PPTX_MAX_SLIDES") or "").strip()
    count = DEFAULT_MAX_SLIDES
    if raw:
        try:
            count = int(raw)
        except ValueError:
            count = None
        if count is None or not 1 <= count <= MAX_SLIDES_LIMIT:
            _warn("ADAPTER_PPTX_MAX_SLIDES=%r is not 1..%d -> %d"
                  % (raw, MAX_SLIDES_LIMIT, DEFAULT_MAX_SLIDES))
            count = DEFAULT_MAX_SLIDES
    return {"max_slides": count}


SETTINGS = settings()


class FillError(Exception):
    """The master cannot carry the deck: the task's own report instead."""

    def __init__(self, reason, detail=""):
        super().__init__("%s: %s" % (reason, detail) if detail else reason)
        self.reason = reason
        self.detail = detail


# -- how many slides ---------------------------------------------------------------------

CUT_ROWS = {
    "en": "%d more rows are not shown: the slide limit is reached.",
    "hu": "További %d sor nem látható: a diák számának korlátja betelt.",
    "da": "%d yderligere rækker vises ikke: grænsen for antal slides er nået.",
    "de": "%d weitere Zeilen werden nicht angezeigt: das Folienlimit ist erreicht.",
}


def _continued(slide):
    part = slide.get("part")
    return bool(slide.get("table") and part and part[0] > 1 and not slide.get("final"))


def _cut_note(slide, rows, lang):
    text = CUT_ROWS.get(lang, CUT_ROWS["en"]) % rows
    if slide.get("table"):
        return dict(slide, note=(str(slide.get("note") or "") + " " + text).strip(),
                    cut_rows=rows)
    return dict(slide, body=list(slide.get("body") or []) + [text], cut_rows=rows)


def cap(slides, max_slides=None, lang="en"):
    """(slides, how many were cut): at most `max_slides` (default
    ADAPTER_PPTX_MAX_SLIDES); the first slide stays. The continuation slides of a long
    table go first, from the end (the last slide left of such a table says in `lang` how
    many rows are not shown: its note, `cut_rows`); then the last slide that is not
    "final" goes, then the rest."""
    limit = max_slides or SETTINGS["max_slides"]
    slides = list(slides)
    cut = 0
    lost = {}
    while len(slides) > limit:
        index = next((i for i in range(len(slides) - 1, 0, -1) if _continued(slides[i])), None)
        if index is None:
            index = next((i for i in range(len(slides) - 1, 0, -1)
                          if not slides[i].get("final")), None)
        if index is None:
            break
        gone = slides.pop(index)
        cut += 1
        if gone.get("chain") is not None:
            entry = lost.setdefault(gone["chain"], [0, ""])
            entry[0] += len((gone.get("table") or {}).get("rows") or [])
            entry[1] = entry[1] or str(gone.get("note") or "")
    if len(slides) > limit:
        cut += len(slides) - limit
        slides = slides[:limit]
    for chain, (rows, note) in lost.items():
        left = [i for i, slide in enumerate(slides) if slide.get("chain") == chain]
        if rows and left:
            last = slides[left[-1]]
            slides[left[-1]] = _cut_note(dict(last, note=last.get("note") or note)
                                         if last.get("table") else last, rows, lang)
        for number, i in enumerate(left, 1):
            # the counter of what is left: "Title (1/2)" alone is "Title"
            title = _PART_TITLE.sub("", str(slides[i].get("title") or ""))
            slides[i] = dict(slides[i], title=title if len(left) == 1 else
                             "%s (%d/%d)" % (title, number, len(left)),
                             part=(number, len(left)))
    return slides, cut


_PART_TITLE = re.compile(r" \(\d+/\d+\)$")


def _chunks(lines):
    out, current, chars = [], [], 0
    for line in lines:
        if current and (len(current) >= LINES_PER_SLIDE or chars + len(line[1]) > CHARS_PER_SLIDE):
            out.append(current)
            current, chars = [], 0
        current.append(line)
        chars += len(line[1])
    if current:
        out.append(current)
    return out


def _paginate(header, rows, width, size, first_room, full_room, with_text, weights=None):
    """The row slices of a table's slides at `size`: [slice | None, ..] where None is a
    slide of the text alone (the first, when the text leaves room for fewer than
    MIN_ROWS rows); a slice is what fits a slide of `full_room` EMU (`first_room` under
    the text)."""
    heights = docgen.table_row_heights(header, rows, width, size, weights)
    head, data = heights[0], heights[1:]

    def take(start, room):
        used, end = head, start
        while end < len(rows) and used + data[end] <= room:
            used += data[end]
            end += 1
        return end

    pages, start = [], 0
    if with_text:
        end = take(0, first_room)
        if end >= min(MIN_ROWS, len(rows)):
            pages.append(rows[:end])
            start = end
        else:
            pages.append(None)
    while start < len(rows):
        end = max(take(start, full_room), start + 1)
        pages.append(rows[start:end])
        start = end
    return pages or [[]]


def _table_slides(slide, chunks, area, chain):
    """A slide of text and a table as one slide when both fit; else the table's rows go on
    over slides with the same title ("Title (2/3)") and the header on each; the text is
    on the first one (alone, when it leaves no room for MIN_ROWS rows)."""
    _, _, width, height = area
    table = slide["table"]
    header, rows = table["header"], table.get("rows") or []
    lead, last = chunks[:-1], (chunks[-1] if chunks else [])
    full_room = height - NOTE_RESERVE
    first_room = full_room
    if last:
        first_room -= docgen.text_height([(text, kind == "b") for kind, text in last], width,
                                         docgen.TABLE_TEXT_SIZE) + docgen.TABLE_GAP
    base = table.get("size") or (1200 if len(header) <= 4 else 1000)
    # a size set before (a second pass: the built-in look) is kept when it still fits
    sizes = [base] + [size for size in TABLE_SIZES if size < base]
    largest = sizes[0]
    if not table.get("size"):
        top = next((size for columns, size in GROW_SIZES if len(header) <= columns), base)
        sizes = list(range(top, base, -200)) + sizes
    for size in sizes:
        pages = _paginate(header, rows, width, size, first_room, full_room, bool(last),
                          table.get("weights"))
        if len(pages) == 1 and pages[0] is not None:
            break
    else:
        size = largest
        pages = _paginate(header, rows, width, size, first_room, full_room, bool(last),
                          table.get("weights"))
    specs = [(chunk, None) for chunk in lead]
    if last and pages[0] is None:
        specs.append((last, None))
        pages = pages[1:]
    elif last:
        specs.append((last, pages[0]))
        pages = pages[1:]
    specs.extend(([], page) for page in pages)
    if len(specs) == 1:
        return [dict(slide, table=dict(table, size=size))]
    out = []
    for number, (chunk, page) in enumerate(specs, 1):
        item = dict(slide, title="%s (%d/%d)" % (slide.get("title") or "", number, len(specs)),
                    bullets=[text for kind, text in chunk if kind == "b"],
                    body=[text for kind, text in chunk if kind == "p"],
                    part=(number, len(specs)), chain=chain,
                    notes=slide.get("notes") if number == 1 else None)
        if page is None:
            del item["table"]
            item["note"] = ""
        else:
            item["table"] = dict(table, rows=page, size=size)
            if number < len(specs):
                item["note"] = ""
        out.append(item)
    return out


def split_slides(slides, area=None):
    """The slides with a text of too many lines or characters cut over more
    slides, "Title (1/2)", "Title (2/2)"; a cover, a chart slide, a section's divider and a
    slide of key figures or of two columns stay whole. A
    slide of a table (with the text, when it has one) is one slide when the text and the
    table fit the `area` (x, y, cx, cy EMU: the body's; default the built-in look's),
    else the table goes on over more slides under the same title, its header on each."""
    area = area or docgen.PPTX_AREA
    out = []
    for slide in slides:
        if slide.get("cover") or slide.get("chart") or slide.get("part") or \
                slide.get("kpis") or slide.get("columns") or slide.get("kind") == "section":
            out.append(slide)
            continue
        lines = [("b", text) for text in slide.get("bullets") or []] + \
            [("p", text) for text in slide.get("body") or []]
        chunks = _chunks(lines)
        if slide.get("table"):
            made = _table_slides(slide, chunks, area, len(out))
            if slide.get("fixed") and len(made) > 1 and "table" not in made[0]:
                # AL11: a deck of the asked number of slides: the text that leaves the
                # table no room on its slide is the presenter's
                notes = [slide.get("notes")] + [text for _, text in lines]
                made = _table_slides(dict(slide, bullets=[], body=[], notes="\n".join(
                    filter(None, notes))), [], area, len(out))
            out.extend(made)
            continue
        if len(chunks) <= 1 or slide.get("fixed"):
            out.append(slide)
            continue
        for number, chunk in enumerate(chunks, 1):
            out.append(dict(slide, title="%s (%d/%d)" % (slide.get("title") or "", number,
                                                         len(chunks)),
                            bullets=[text for kind, text in chunk if kind == "b"],
                            body=[text for kind, text in chunk if kind == "p"],
                            notes=slide.get("notes") if number == 1 else None))
    return out


# -- reading the master ------------------------------------------------------------------

_TITLE_KINDS = ("title",)
_BODY_KINDS = ("body", "obj")


def _frame(shape):
    xfrm = shape.find("{%s}spPr/{%s}xfrm" % (P, A))
    if xfrm is None:
        return None
    off, ext = xfrm.find("{%s}off" % A), xfrm.find("{%s}ext" % A)
    if off is None or ext is None:
        return None
    try:
        frame = (int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy")))
    except (TypeError, ValueError):
        return None
    return frame if frame[2] > 0 and frame[3] > 0 else None


def _placeholders(root):
    found = []
    for shape in root.iter("{%s}sp" % P):
        ph = shape.find("{%s}nvSpPr/{%s}nvPr/{%s}ph" % (P, P, P))
        if ph is not None:
            body = shape.find("{%s}txBody/{%s}bodyPr" % (P, A))
            try:
                columns = int(body.get("numCol") or 1) if body is not None else 1
            except ValueError:
                columns = 1
            found.append({"type": ph.get("type"), "kind": ph.get("type") or "obj",
                          "idx": ph.get("idx"), "frame": _frame(shape), "columns": columns})
    return found


def _first(placeholders, kinds):
    return next((ph for ph in placeholders if ph["kind"] in kinds), None)


class Layout:
    def __init__(self, part, root, placeholders, master_placeholders):
        self.part = part
        csld = root.find("{%s}cSld" % P)
        self.name = (csld.get("name") if csld is not None else None) or posixpath.basename(part)
        self.type = root.get("type")
        self.ctr = _first(placeholders, ("ctrTitle",))
        self.title = _first(placeholders, _TITLE_KINDS)
        self.subtitle = _first(placeholders, ("subTitle",))
        self.body = _first(placeholders, _BODY_KINDS)
        self.bodies = [ph for ph in placeholders if ph["kind"] in _BODY_KINDS]
        self.chart = _first(placeholders, ("chart",))
        master_title = _first(master_placeholders, _TITLE_KINDS)
        master_body = _first(master_placeholders, _BODY_KINDS)
        self.title_frame = ((self.title or self.ctr or {}).get("frame")
                            or (master_title or {}).get("frame"))
        self.body_frame = (self.body or {}).get("frame") or (master_body or {}).get("frame")
        self.columns = None

    @property
    def kind(self):
        if self.ctr is not None:
            return "cover"
        if self.title is not None and self.body is not None:
            return "content"
        return "title_only" if self.title is not None else None


def _pick(layouts, kind, preferred):
    found = [layout for layout in layouts if layout.kind == kind]
    return next((layout for layout in found if layout.type == preferred),
                found[0] if found else None)


_CUSTOM = (None, "cust")
_SECTION_NAMES = ("section", "divider", "szakasz", "fejezet", "elválasztó", "abschnitt",
                  "afsnit", "kapitel")
_COLUMN_SLACK = 91440   # EMU two columns may overlap and still be side by side


def _named(layout, words):
    name = (layout.name or "").lower()
    return any(word in name for word in words)


def _columns(bodies):
    """[(heading | None, content)] of a layout's two side-by-side columns: two body
    placeholders, or four (a short heading above each content), with their frames;
    else None."""
    framed = [ph for ph in bodies if ph["frame"]]
    if len(framed) not in (2, 4) or len(framed) != len(bodies):
        return None
    framed.sort(key=lambda ph: (ph["frame"][0], ph["frame"][1]))
    half = len(framed) // 2
    left, right = framed[:half], framed[half:]
    if max(ph["frame"][0] + ph["frame"][2] for ph in left) > \
            min(ph["frame"][0] for ph in right) + _COLUMN_SLACK:
        return None
    pairs = []
    for column in (left, right):
        column.sort(key=lambda ph: ph["frame"][1])
        if len(column) == 1:
            pairs.append((None, column[0]))
            continue
        head, content = column
        if head["frame"][3] >= content["frame"][3] or \
                head["frame"][1] + head["frame"][3] > content["frame"][1] + _COLUMN_SLACK:
            return None
        pairs.append((head, content))
    widths = [content["frame"][2] for _, content in pairs]
    return pairs if min(widths) >= 0.6 * max(widths) else None


def _two(layouts):
    """The two-content layout: a twoObj one, else a custom one with two side-by-side
    bodies under its title."""
    for layout in layouts:
        if layout.type == "twoObj" and layout.title is not None and len(layout.bodies) >= 2:
            layout.columns = _columns(layout.bodies[:2]) or \
                [(None, ph) for ph in layout.bodies[:2]]
            return layout
    for layout in layouts:
        if layout.type in _CUSTOM and layout.title is not None and layout.ctr is None:
            pairs = _columns(layout.bodies)
            if pairs and len(layout.bodies) == 2:
                layout.columns = pairs
                return layout
    return None


def _compare(layouts):
    """The comparison layout: a heading and a content in each of two columns
    (twoTxTwoObj, or a custom layout of that shape)."""
    for layout in sorted(layouts, key=lambda layout: layout.type != "twoTxTwoObj"):
        if layout.type in ("twoTxTwoObj",) + _CUSTOM and layout.title is not None and \
                layout.ctr is None:
            pairs = _columns(layout.bodies)
            if pairs and all(head is not None for head, _ in pairs):
                layout.columns = pairs
                return layout
    return None


def _section(layouts):
    """The section's divider: secHead, else a custom layout named so ("Section",
    "Szakasz", ..) with a title."""
    return next((layout for layout in layouts if layout.type == "secHead"
                 and layout.title is not None), None) or \
        next((layout for layout in layouts if layout.type in _CUSTOM and layout.ctr is None
              and layout.title is not None and _named(layout, _SECTION_NAMES)), None)


def _plain(layout):
    """A content layout of one single-column body (the usual "Title and Content")."""
    return layout.kind == "content" and layout.chart is None and len(layout.bodies) == 1 \
        and layout.bodies[0]["columns"] < 2


def _text_columns(layouts):
    """AH2: a layout of a title and one body set in two or more text columns (numCol)."""
    return next((layout for layout in layouts if layout.ctr is None and layout.title is not None
                 and layout.chart is None and len(layout.bodies) == 1
                 and layout.bodies[0]["columns"] >= 2), None)


def _chart_layout(layouts):
    """AH2: a layout of a title, a chart placeholder and a body beside it (the highlights)."""
    return next((layout for layout in layouts if layout.ctr is None and layout.title is not None
                 and layout.chart is not None and layout.chart["frame"]
                 and len(layout.bodies) == 1), None)


def _cards(layouts):
    """AH2: a layout of a title and three bodies side by side (cards): (layout, the bodies
    from the left), else None."""
    for layout in layouts:
        if layout.ctr is not None or layout.title is None or layout.chart is not None or \
                len(layout.bodies) != 3 or not all(ph["frame"] for ph in layout.bodies):
            continue
        cards = sorted(layout.bodies, key=lambda ph: ph["frame"][0])
        frames = [ph["frame"] for ph in cards]
        apart = all(a[0] + a[2] <= b[0] + _COLUMN_SLACK for a, b in zip(frames, frames[1:]))
        widths = [frame[2] for frame in frames]
        level = max(frame[1] for frame in frames) - min(frame[1] for frame in frames) <= \
            max(frame[3] for frame in frames) // 5
        if apart and level and min(widths) >= 0.6 * max(widths):
            return layout, cards
    return None


class Template:
    """The layouts a package's first usable master offers."""

    def __init__(self, package):
        if package.format != "pptx":
            raise FillError("no_layout", "not a presentation")
        self.package = package
        sizes = package.xml(package.main).find("{%s}sldSz" % P)
        try:
            self.size = (int(sizes.get("cx")), int(sizes.get("cy")))
        except (AttributeError, TypeError, ValueError):
            self.size = (docgen._EMU_W, docgen._EMU_H)
        for master in package.masters():
            master_placeholders = _placeholders(package.xml(master))
            layouts = []
            for part in package.related(master, "slideLayout"):
                root = package.xml(part)
                layouts.append(Layout(part, root, _placeholders(root), master_placeholders))
            self.content = _pick([layout for layout in layouts if _plain(layout)], "content",
                                 "obj") or _pick(layouts, "content", "obj")
            if self.content is not None:
                self.master = master
                self.cover = _pick(layouts, "cover", "title")
                self.title_only = _pick(layouts, "title_only", "titleOnly")
                self.section = _section(layouts)
                self.two = _two(layouts)
                self.compare = _compare(layouts)
                self.text_columns = _text_columns(layouts)
                self.chart_layout = _chart_layout(layouts)
                self.cards = _cards(layouts)
                self.layouts = layouts
                return
        raise FillError("no_layout", "no layout with a title and a body")

    def names(self):
        return [layout.name for layout in (self.cover, self.title_only, self.content)
                if layout is not None]

    def area(self, layout):
        """(x, y, cx, cy): where a table or a chart goes, in the body's place."""
        frame = self.content.body_frame
        if frame:
            return frame
        width, height = self.size
        title = layout.title_frame or self.content.title_frame
        if title:
            x, y, cx, cy = title
            top = y + cy + int(height * 0.03)
            return x, top, cx, max(int(height * 0.92) - top, int(height * 0.3))
        top = int(height * 0.28)
        return int(width * 0.07), top, int(width * 0.86), int(height * 0.92) - top

    def head_text(self):
        """The colour of a table header's text: light on a dark accent, else dark."""
        try:
            for theme in self.package.related(self.master, "theme"):
                accent = self.package.xml(theme).find(".//{%s}accent1" % A)
                color = accent[0].get("val") or accent[0].get("lastClr")
                red, green, blue = (int(color[i:i + 2], 16) for i in (0, 2, 4))
                return "lt1" if 0.299 * red + 0.587 * green + 0.114 * blue < 150 else "dk1"
        except (IndexError, TypeError, ValueError, KeyError, ET.ParseError):
            pass
        return "lt1"


# -- the slides --------------------------------------------------------------------------

_HEAD = re.compile(r"^(?P<head>[^:\u2013\u2014\n]{2,60}?)(?P<sep>:\s+|\s+[\u2013\u2014-]\s+)"
                   r"(?P<rest>\S.*)$", re.S)
HEAD_WORDS = 6


def split_head(text):
    """(head, separator, rest) of a bullet that opens with its key words ("Budapest: half
    of the revenue", "Risk \u2013 the late delivery"), else None. The head is at most
    HEAD_WORDS words with a letter in them, not a sentence."""
    match = _HEAD.match(str(text or ""))
    if not match:
        return None
    head = match.group("head").strip()
    if (len(head.split()) > HEAD_WORDS or not re.search(r"[^\W\d_]", head)
            or head.endswith((".", ",", ";")) or len(match.group("rest")) < 3
            or head.count("(") > head.count(")")):
        return None
    return head, match.group("sep"), match.group("rest")


def _runs(text, lang, size=None, bold=False, extra="", head=True):
    """The runs of a paragraph: a bullet's key words (split_head) bold, the rest plain."""
    size_attr = ' sz="%d"' % size if size else ""

    def run(part, strong):
        props = '<a:rPr lang="%s"%s%s dirty="0"%s' % (
            lang, size_attr, ' b="1"' if strong else "",
            ">%s</a:rPr>" % extra if extra else "/>")
        return '<a:r>%s<a:t>%s</a:t></a:r>' % (props, docgen.escape(docgen._xml_clean(part)))

    parts = split_head(text) if head and not bold else None
    if parts is None:
        return run(text, bold)
    key, sep, rest = parts
    return run(key, True) + run(sep + rest, False)


def _para(text, lang, bullet=True, bold=False, size=None):
    props = "" if bullet else '<a:pPr marL="0" indent="0"><a:buNone/></a:pPr>'
    return "<a:p>%s%s</a:p>" % (props, _runs(text, lang, size, bold, head=bullet))


def _placeholder(shape_id, name, ph, paragraphs, frame=None):
    attrs = (' type="%s"' % ph["type"] if ph.get("type") else "") + \
        (' idx="%s"' % ph["idx"] if ph.get("idx") is not None else "")
    geometry = ('<a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>' % frame
                if frame else "")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/>'
            '</p:cNvSpPr><p:nvPr><p:ph%s/></p:nvPr></p:nvSpPr><p:spPr>%s</p:spPr><p:txBody>'
            '<a:bodyPr><a:normAutofit/></a:bodyPr><a:lstStyle/>%s</p:txBody></p:sp>'
            % (shape_id, docgen.escape(name), attrs, geometry, "".join(paragraphs) or "<a:p/>"))


def _flat_kpis(kpis):
    return ["%s \u2013 %s" % (kpi.get("value"), kpi["label"]) if kpi.get("label")
            else str(kpi.get("value")) for kpi in kpis]


def _flat_columns(columns):
    return ["%s: %s" % (column.get("heading") or "", "; ".join(column["bullets"]))
            if column.get("bullets") else str(column.get("heading") or "")
            for column in columns]


def _run(text, lang, size, bold=False, color="tx1", mod=None):
    fill = '<a:solidFill><a:schemeClr val="%s">%s</a:schemeClr></a:solidFill>' % (
        color, '<a:lumMod val="%d"/>' % mod if mod else "")
    return ('<a:p><a:pPr algn="ctr"><a:buNone/></a:pPr><a:r><a:rPr lang="%s" sz="%d"%s'
            ' dirty="0">%s<a:latin typeface="+mn-lt"/></a:rPr><a:t>%s</a:t></a:r></a:p>'
            % (lang, size, ' b="1"' if bold else "", fill,
               docgen.escape(docgen._xml_clean(text))))


def _card(shape_id, number, frame, kpi, lang, large=False):
    """A key figure's card: the value large, its label below, the accent on top; `large`:
    the bigger card of a slide of the cards alone."""
    x, y, cx, cy = frame
    value = str(kpi.get("value") or "")
    size = 3600 if len(value) <= 8 else (2800 if len(value) <= 14 else 2000)
    if large:
        size += 800
    text = _run(value, lang, size, bold=True)
    if kpi.get("label"):
        text += _run(str(kpi["label"]), lang, 1800 if large else 1400, mod=75000)
    return (
        '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="KPI %d"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom'
        ' prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:schemeClr val="bg2"/>'
        '</a:solidFill><a:ln><a:noFill/></a:ln></p:spPr><p:txBody><a:bodyPr wrap="square"'
        ' lIns="91440" rIns="91440" anchor="ctr"><a:normAutofit/></a:bodyPr><a:lstStyle/>%s'
        '</p:txBody></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="KPI %d accent"/><p:cNvSpPr/><p:nvPr/>'
        '</p:nvSpPr><p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="54864"/>'
        '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:schemeClr'
        ' val="accent1"/></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr></p:sp>'
        % (shape_id, number, x, y, cx, cy, text, shape_id + 1, number, x, y, cx))


CARD_GAP = 228600
MAX_COLUMNS = 3
COLUMN_GAP = 457200         # between two drawn columns; their divider is in its middle
COLUMN_HEAD = 548640        # a drawn column's heading
COLUMN_SIZES = {2: (2400, 2000, 1800, 1600, 1400), 3: (2000, 1800, 1600, 1400, 1200)}


def _line(shape_id, name, x, y, cx, cy, width=12700):
    """A straight line in the theme's accent (a column's divider, a heading's rule)."""
    return ('<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="%d" name="%s"/><p:cNvCxnSpPr/><p:nvPr/>'
            '</p:nvCxnSpPr><p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/>'
            '</a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:ln w="%d">'
            '<a:solidFill><a:schemeClr val="accent1"/></a:solidFill></a:ln></p:spPr></p:cxnSp>'
            % (shape_id, docgen.escape(name), x, y, cx, cy, width))


def _box(shape_id, name, frame, paragraphs, anchor="t"):
    x, y, cx, cy = frame
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
            '</p:nvSpPr><p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody>'
            '<a:bodyPr wrap="square" lIns="0" rIns="0" anchor="%s"><a:noAutofit/></a:bodyPr>'
            '<a:lstStyle/>%s</p:txBody></p:sp>'
            % (shape_id, docgen.escape(name), x, y, cx, cy, anchor,
               "".join(paragraphs) or "<a:p/>"))


def _bullet_para(text, lang, size):
    """A bullet of a drawn text box: the accent's dot, its key words bold, theme font."""
    return ('<a:p><a:pPr marL="228600" indent="-228600"><a:spcBef><a:spcPts val="600"/>'
            '</a:spcBef><a:buClr><a:schemeClr val="accent1"/></a:buClr><a:buFont'
            ' typeface="Arial"/><a:buChar char="\u2022"/></a:pPr>%s</a:p>'
            % _runs(text, lang, size, extra='<a:latin typeface="+mn-lt"/>'))


def _drawn_columns(next_id, area, columns, lead, lang):
    """(shapes, next id) of 2 or 3 columns drawn in the body's place on any master: each a
    heading over an accent rule and its bullets, a vertical accent line between two;
    the slide's own bullets (`lead`) above them."""
    x, y, cx, cy = area
    shapes = []
    count = len(columns)
    sizes = COLUMN_SIZES[count]
    if lead:
        height = min(docgen.text_height([(text, True) for text in lead], cx, sizes[1]),
                     int(cy * 0.3))
        shapes.append(_box(next_id, "Text", (x, y, cx, height),
                           [_bullet_para(text, lang, sizes[1]) for text in lead]))
        next_id += 1
        y, cy = y + height + CARD_GAP, cy - height - CARD_GAP
    width = (cx - COLUMN_GAP * (count - 1)) // count
    body_h = cy - COLUMN_HEAD - 91440
    size, used = sizes[-1], body_h
    for candidate in sizes:
        heights = [docgen.text_height([(str(text), True) for text in column.get("bullets") or []],
                                      width, candidate) for column in columns]
        if max(heights) <= body_h:
            size, used = candidate, max(heights)
            break
    rule_h = min(cy, max(COLUMN_HEAD + 91440 + used + 182880, int(cy * 0.6)))
    for number, column in enumerate(columns):
        left = x + number * (width + COLUMN_GAP)
        if number:
            shapes.append(_line(next_id, "Divider %d" % number, left - COLUMN_GAP // 2, y, 0,
                                rule_h))
            next_id += 1
        heading = str(column.get("heading") or "")
        shapes.append(_box(next_id, "Column %d heading" % (number + 1),
                           (left, y, width, COLUMN_HEAD),
                           ['<a:p><a:pPr marL="0" indent="0"><a:buNone/></a:pPr>%s</a:p>'
                            % _runs(heading, lang, size + 400, bold=True,
                                    extra='<a:latin typeface="+mj-lt"/>')], anchor="b"))
        shapes.append(_line(next_id + 1, "Column %d rule" % (number + 1), left,
                            y + COLUMN_HEAD + 45720, width, 0, 19050))
        shapes.append(_box(next_id + 2, "Column %d" % (number + 1),
                           (left, y + COLUMN_HEAD + 91440, width, body_h),
                           [_bullet_para(str(text), lang, size)
                            for text in column.get("bullets") or []]))
        next_id += 3
    return shapes, next_id


CARD_CHARS = 220            # AH2: the longest bullet a card of a three-card layout takes
TEXT_COLUMNS_MIN = 4        # AH2: lines a slide needs for a two-column text layout
TEXT_COLUMN_CHARS = 140     # .. each at most this long
TEXT_COLUMNS_CHARS = 900    # .. together at most this long


def _capital(text):
    text = str(text or "").strip()
    return text[:1].upper() + text[1:]


def _card_texts(slide, template, bullets, body, columns):
    """AH2: the paragraphs [(text, bold)] of the three cards of the master's card layout:
    three designed columns (heading, bullets) without other text, or exactly three short
    bullets that are parallel items (each opening with its key words, split_head, its
    card's heading; or a slide marked "list"); else None."""
    if template.cards is None or slide.get("final") or slide.get("cover"):
        return None
    if len(columns) == 3 and not (bullets or body):
        return [([(str(column["heading"]), True)] if column.get("heading") else []) +
                [(str(text), False) for text in column.get("bullets") or []]
                for column in columns]
    if columns or body or len(bullets) != 3 or any(len(str(t)) > CARD_CHARS for t in bullets):
        return None
    heads = [split_head(text) for text in bullets]
    if not (slide.get("list") or all(heads)):
        return None     # the sentences of one paragraph are no three parallel cards
    out = []
    for text, parts in zip(bullets, heads):
        out.append([(parts[0], True), (_capital(parts[2]), False)] if parts
                   else [(str(text), False)])
    return out


def _in_columns(slide, bullets, body):
    """AH2: whether a slide's text reads as a list for two text columns: TEXT_COLUMNS_MIN
    short lines or more."""
    lines = [str(text) for text in bullets + body]
    return not (slide.get("final") or slide.get("cover")) and \
        len(lines) >= TEXT_COLUMNS_MIN and all(len(t) <= TEXT_COLUMN_CHARS for t in lines) \
        and sum(len(t) for t in lines) <= TEXT_COLUMNS_CHARS


def _slide_xml(slide, template, lang):
    """(xml, layout) of one slide on the master's layouts. A designed slide's "kind"
    section takes the master's section layout, its two "columns" the two-content
    layout (a divider drawn between them), three columns or a master without such a
    layout get them drawn side by side, its "kpis" cards above its text; beside a
    table or a chart they are lines of text."""
    cover = slide.get("cover") and template.cover is not None
    table, chart = slide.get("table"), slide.get("chart")
    if chart and deck_chart.data(chart) is None:
        chart = None
    bullets, body = list(slide.get("bullets") or []), list(slide.get("body") or [])
    kpis, columns = list(slide.get("kpis") or []), list(slide.get("columns") or [])
    plain = not (cover or table or chart)
    if plain and not (kpis or columns) and slide.get("kind") != "section" and \
            template.text_columns is not None and template.two is not None and \
            _in_columns(slide, bullets, body):
        # AH2: a short list in two halves side by side (a text column fills from the left)
        listed = bullets + body
        half = (len(listed) + 1) // 2
        columns = [{"heading": "", "bullets": listed[:half]},
                   {"heading": "", "bullets": listed[half:]}]
        bullets, body = [], []
    section = (plain and slide.get("kind") == "section" and template.section is not None
               and not (kpis or columns))
    two = plain and len(columns) == 2 and not kpis and (template.two or template.compare)
    if two and template.compare is not None and (
            template.two is None or all(str(c.get("heading") or "").strip() for c in columns)):
        two = template.compare
    drawn = plain and not two and not kpis and 2 <= len(columns) <= MAX_COLUMNS
    cards = _card_texts(slide, template, bullets, body, columns) \
        if plain and not two and not kpis and not section else None
    if cards:
        drawn = False
    if columns and not (two or drawn or cards):
        bullets = _flat_columns(columns) + bullets
    figures = kpis if plain else []
    if kpis and not figures:
        bullets = _flat_kpis(kpis) + bullets
    text_columns = (plain and not (section or two or drawn or cards or figures or columns)
                    and template.text_columns is not None and _in_columns(slide, bullets, body))
    beside = bool(chart and template.chart_layout is not None and (bullets or body)
                  and not table)
    if cover:
        layout = template.cover
    elif section:
        layout = template.section
    elif two:
        layout = two
    elif cards:
        layout = template.cards[0]
    elif drawn:
        layout = template.title_only or template.content
    elif table:
        layout = template.content if (bullets or body) else (template.title_only or template.content)
    elif beside:
        layout = template.chart_layout
    elif text_columns:
        layout = template.text_columns
    elif not (bullets or body or chart or figures):
        layout = template.title_only or template.content
    else:
        layout = template.content
    shapes = []
    title_ph = layout.ctr if cover else layout.title
    shapes.append(_placeholder(2, "Title", title_ph, [_para(slide.get("title") or "", lang,
                                                           bullet=False)]))
    next_id = 3
    size = docgen.TABLE_TEXT_SIZE if table else None
    lines = [_para(text, lang, size=size) for text in bullets] + \
        [_para(text, lang, bullet=False, size=size) for text in body]
    if beside:
        area = layout.chart["frame"]
    else:
        area = template.area(layout) if (table or chart or figures) else None
    text_h = 0
    if cover:
        if lines and layout.subtitle is not None:
            shapes.append(_placeholder(next_id, "Subtitle", layout.subtitle,
                                       [_para(text, lang, bullet=False)
                                        for text in bullets + body]))
            next_id += 1
        elif lines:
            frame = layout.title_frame or (0, 0, template.size[0], template.size[1] // 4)
            shapes.append(docgen._pptx_textbox(
                next_id, "Subtitle", frame[0], frame[1] + frame[3], frame[2], 600000,
                [(text, 2000, False, False) for text in bullets + body], lang=lang))
            next_id += 1
    elif section:
        if lines and layout.body is not None:
            shapes.append(_placeholder(next_id, "Text", layout.body,
                                       [_para(text, lang, bullet=False)
                                        for text in bullets + body]))
            next_id += 1
    elif two:
        pairs = layout.columns
        frames = [content.get("frame") for _, content in pairs]
        extra = bullets + body
        below = extra and all(frames)
        if below:
            frames = [(x, y, cx, int(cy * 0.7)) for x, y, cx, cy in frames]
        for number, ((head, ph), column) in enumerate(zip(pairs, columns)):
            heading = _para(str(column.get("heading") or ""), lang, bullet=False, bold=True)
            paragraphs = [_para(str(text), lang) for text in column.get("bullets") or []]
            if head is not None:
                shapes.append(_placeholder(next_id, ("Left heading", "Right heading")[number],
                                           head, [heading]))
                next_id += 1
            elif str(column.get("heading") or "").strip():
                paragraphs.insert(0, heading)
            if number == 1 and extra and not below:
                paragraphs += [_para(text, lang) for text in extra]
            shapes.append(_placeholder(next_id, ("Left", "Right")[number], ph, paragraphs,
                                       frames[number] if below else None))
            next_id += 1
        if below:
            (x, y, _, cy), right = frames[0], frames[1]
            shapes.append(docgen._pptx_textbox(
                next_id, "Text", x, y + cy + CARD_GAP, right[0] + right[2] - x,
                int(cy / 0.7 * 0.3) - CARD_GAP, [(text, 1600, False, True) for text in extra],
                lang=lang))
            next_id += 1
        bodies = [content.get("frame") for _, content in pairs]
        if all(bodies) and frames[0][0] + frames[0][2] < frames[1][0]:
            tops = [head.get("frame")[1] for head, _ in pairs
                    if head is not None and head.get("frame")] + [bodies[0][1]]
            bottom = frames[0][1] + frames[0][3]
            shapes.append(_line(next_id, "Divider 1",
                                (frames[0][0] + frames[0][2] + frames[1][0]) // 2, min(tops),
                                0, bottom - min(tops)))
            next_id += 1
    elif drawn:
        shapes_drawn, next_id = _drawn_columns(next_id, template.area(template.content),
                                               columns, bullets + body, lang)
        shapes += shapes_drawn
    elif cards:
        for number, (ph, paragraphs) in enumerate(zip(template.cards[1], cards)):
            shapes.append(_placeholder(next_id, "Card %d" % (number + 1), ph,
                                       [_para(text, lang, bullet=False, bold=strong)
                                        for text, strong in paragraphs]))
            next_id += 1
    elif lines and layout.body is not None:
        frame = None
        if chart and area and not beside:
            text_h = min(docgen.text_height([(text, True) for text in bullets] +
                                            [(text, False) for text in body], area[2],
                                            CHART_TEXT_SIZE), int(area[3] * CHART_TEXT))
            frame = (area[0], area[1], area[2], text_h)
        elif table and area:
            text_h = docgen.text_height([(text, True) for text in bullets] +
                                        [(text, False) for text in body], area[2], size)
            frame = (area[0], area[1], area[2], text_h)
        elif figures and area:
            top = area[1] + _card_height(area) + CARD_GAP
            frame = (area[0], top, area[2], area[1] + area[3] - top)
        shapes.append(_placeholder(next_id, "Content", layout.body, lines, frame))
        next_id += 1
    if figures and area:
        count = len(figures)
        width = (area[2] - CARD_GAP * (count - 1)) // count
        alone = not lines
        height = _card_height(area, alone)
        top = area[1] + (area[3] - height) // 2 if alone else area[1]
        for number, kpi in enumerate(figures):
            shapes.append(_card(next_id, number + 1, (area[0] + number * (width + CARD_GAP), top,
                                                      width, height), kpi, lang, alone))
            next_id += 2
    charts = []
    data = deck_chart.part(chart, lang) if chart and area else None
    if data:
        top = text_h + docgen.TABLE_GAP if text_h else 0
        rid = "rIdChart1"
        shapes.append(deck_chart.frame(next_id, rid, (area[0], area[1] + top, area[2],
                                                      area[3] - top),
                                       deck_chart.describe(chart, slide.get("title") or "")))
        next_id += 1
        charts.append((rid, data))
    if table:
        x, y, cx, _ = area
        if text_h:
            y += text_h + docgen.TABLE_GAP
        xml, height = docgen._pptx_table(next_id, "Table", x, y, cx, table["header"],
                                         table["rows"], table.get("align"),
                                         table.get("size") or (1200 if len(table["header"]) <= 4
                                                               else 1000),
                                         head_text=template.head_text(),
                                         weights=table.get("weights"), lang=lang)
        shapes.append(xml)
        next_id += 1
        if slide.get("note"):
            shapes.append(docgen._pptx_textbox(next_id, "Note", x, y + height + 120000, cx,
                                               380000, [(slide["note"], 1000, False, False)],
                                               lang=lang))
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<p:sld xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld><p:spTree><p:nvGrpSpPr>'
           '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>%s'
           '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
           % (A, R, P, "".join(shapes)))
    return xml, layout, charts


CHART_TEXT = 0.3        # the most of the body the text above a chart takes
CHART_TEXT_SIZE = 2000  # the body text size the space above a chart is measured at


def _card_height(area, alone=False):
    """A key figure's card: above the slide's text, or, on a slide of the cards alone,
    larger (an empty lower half reads as a slide left unfinished)."""
    if alone:
        return min(2743200, area[3] * 3 // 5)
    return min(1645920, area[3] // 2)


# -- the package -------------------------------------------------------------------------

def _reachable(package):
    """The parts the master keeps: everything the package reaches without the
    slides (and so without their notes and pictures), the view settings and the
    thumbnail."""
    keep, queue = set(), []
    for rel in package.rels(""):
        if not rel.external and rel.kind != "thumbnail":
            queue.append(rel.target)
    while queue:
        part = queue.pop()
        if part in keep:
            continue
        keep.add(part)
        for rel in package.rels(part):
            if rel.external or (part == package.main and rel.kind in _SLIDE_RELS):
                continue
            queue.append(rel.target)
    return keep


def _relationships(data, drop, add=()):
    part = ooxml_write.parse(data)
    for rel in list(part.root):
        kind = (rel.get("Type") or "").rstrip("/").rsplit("/", 1)[-1]
        if kind in drop:
            part.root.remove(rel)
    for rid, kind, target in add:
        ET.SubElement(part.root, "{%s}Relationship" % PKG, {
            "Id": rid, "Type": "%s/%s" % (ooxml_guard.REL.rstrip("/"), kind), "Target": target})
    return ooxml_write.serialize(part)


def _presentation(data, ids, notes_master=None):
    """presentation.xml with the slide list `ids` (and a notesMasterIdLst naming
    `notes_master`, the rId of a notes master the package did not have)."""
    part = ooxml_write.parse(data)
    root = part.root
    for child in list(root):
        local = child.tag.rsplit("}", 1)[-1]
        if local in ("sldIdLst", "custShowLst"):
            root.remove(child)
        elif local == "extLst":
            for ext in list(child):
                if any(item.tag.endswith("}sectionLst") for item in ext.iter()):
                    child.remove(ext)
            if not len(child):
                root.remove(child)
    if notes_master:
        masters = [i for i, child in enumerate(list(root))
                   if child.tag.rsplit("}", 1)[-1] == "sldMasterIdLst"]
        listing = ET.Element("{%s}notesMasterIdLst" % P)
        ET.SubElement(listing, "{%s}notesMasterId" % P, {"{%s}id" % R: notes_master})
        root.insert(masters[0] + 1 if masters else 0, listing)
    last = -1
    for index, child in enumerate(list(root)):
        if child.tag.rsplit("}", 1)[-1] in ("sldMasterIdLst", "notesMasterIdLst",
                                            "handoutMasterIdLst"):
            last = index
    listing = ET.Element("{%s}sldIdLst" % P)
    for number, rid in enumerate(ids):
        ET.SubElement(listing, "{%s}sldId" % P, {"id": str(256 + number), "{%s}id" % R: rid})
    root.insert(last + 1, listing)
    return ooxml_write.serialize(part)


def _content_types(data, removed, added):
    """`added`: (part name, content type) of the new parts."""
    part = ooxml_write.parse(data)
    gone = {name.lstrip("/").casefold() for name in removed} | {
        name.lstrip("/").casefold() for name, _ in added}
    for item in list(part.root):
        if item.tag.endswith("}Override") and \
                (item.get("PartName") or "").lstrip("/").casefold() in gone:
            part.root.remove(item)
    for name, kind in added:
        ET.SubElement(part.root, "{%s}Override" % ooxml_guard.TYPES_NS,
                      {"PartName": "/" + name, "ContentType": kind})
    return ooxml_write.serialize(part)


def _app(count):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Properties xmlns="http://'
            'schemas.openxmlformats.org/officeDocument/2006/extended-properties"><TotalTime>0'
            '</TotalTime><Application>ViVeSec AI Box</Application><Slides>%d</Slides>'
            '</Properties>' % count).encode("utf-8")


# -- the speaker notes -------------------------------------------------------------------

NOTES_TYPE = ooxml_guard.OOXML + "presentationml.notesSlide+xml"
NOTES_MASTER_TYPE = ooxml_guard.OOXML + "presentationml.notesMaster+xml"
THEME_TYPE = ooxml_guard.OOXML + "theme+xml"
# the notes page (portrait, notesSz): the slide's picture above, the notes below
_NOTES_IMAGE = (381000, 685800, 6096000, 3429000)
_NOTES_BODY = (685800, 4343400, 5486400, 4114800)


def _notes_shape(shape_id, name, ph, frame, body):
    geometry = ('<a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>' % frame if frame else "")
    locks = ' noRot="1" noChangeAspect="1"' if ph.startswith('type="sldImg"') else ""
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"%s/>'
            '</p:cNvSpPr><p:nvPr><p:ph %s/></p:nvPr></p:nvSpPr><p:spPr>%s</p:spPr>%s</p:sp>'
            % (shape_id, name, locks, ph, geometry, body))


def _notes_master_xml():
    """A plain notes master (the slide's picture, the notes in the theme's body font)
    for a master that has none, the built-in one among them."""
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:notesMaster %s>'
            '<p:cSld><p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill>'
            '<a:effectLst/></p:bgPr></p:bg><p:spTree>%s%s%s</p:spTree></p:cSld>'
            '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1"'
            ' accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5"'
            ' accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:notesStyle>'
            '<a:lvl1pPr marL="0" algn="l"><a:spcBef><a:spcPts val="300"/></a:spcBef>'
            '<a:defRPr sz="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill>'
            '<a:latin typeface="+mn-lt"/></a:defRPr></a:lvl1pPr></p:notesStyle>'
            '</p:notesMaster>'
            % (docgen._PPTX_NS, docgen._PPTX_GROUP,
               _notes_shape(2, "Slide Image", 'type="sldImg" idx="2"', _NOTES_IMAGE, ""),
               _notes_shape(3, "Notes", 'type="body" idx="1"', _NOTES_BODY,
                            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody>'))
            ).encode("utf-8")


def _notes_xml(text, lang):
    """The notes page of a slide: a paragraph a line of `text`, word for word."""
    paragraphs = "".join(_para(line, lang, bullet=False)
                         for line in str(text).split("\n") if line.strip())
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:notes %s><p:cSld>'
            '<p:spTree>%s%s%s</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/>'
            '</p:clrMapOvr></p:notes>'
            % (docgen._PPTX_NS, docgen._PPTX_GROUP,
               _notes_shape(2, "Slide Image", 'type="sldImg"', None, ""),
               _notes_shape(3, "Notes", 'type="body" idx="1"', None,
                            '<p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody>'
                            % (paragraphs or "<a:p/>")))).encode("utf-8")


def _free(taken, pattern, number=1):
    while (pattern % number).casefold() in taken:
        number += 1
    name = pattern % number
    taken.add(name.casefold())
    return name


def _rels_xml(rels):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="%s">'
            '%s</Relationships>' % (PKG, "".join(
                '<Relationship Id="%s" Type="%s/%s" Target="%s"/>'
                % (rid, ooxml_guard.REL.rstrip("/"), kind, docgen.escape(target))
                for rid, kind, target in rels))).encode("utf-8")


def offered(slides, template):
    """AH2: the slides the master can show: a slide that needs a layout of its own
    ("needs": "chart_layout", the chart the report's own deck adds) is left out on a master
    without one (the look stays as it was)."""
    return [slide for slide in slides
            if slide.get("needs") != "chart_layout" or template.chart_layout is not None]


def build(package, slides, title="", lang="en", max_slides=None):
    """The deck `slides` on the master of `package` (an ooxml_guard.OoxmlPackage
    of a .pptx/.potx): the .pptx bytes. FillError(reason), see the module."""
    template = Template(package)
    tag = LANG_TAGS.get(lang, "en-US")
    slides, _ = cap(split_slides(offered(slides, template), template.area(template.content)),
                    max_slides, lang)
    main = package.main
    slides_dir = posixpath.join(posixpath.dirname(main), "slides")
    keep = _reachable(package)
    changes = {}
    removed = []
    for name in package.names():
        if name not in keep:
            changes[name] = None
            removed.append(name)
            rels_part = ooxml_guard.rels_name(name)
            if package.has(rels_part):
                changes[package._name(rels_part)] = None
    names, ids, added, types = [], [], [], []
    charts_dir = posixpath.join(posixpath.dirname(main), "charts")
    taken = {name.casefold() for name in keep}
    chart_number = 0
    ppt_dir = posixpath.dirname(main)
    notes_master, new_master = None, None
    if any(str(slide.get("notes") or "").strip() for slide in slides):
        notes_master = next((rel.target for rel in package.rels(main)
                             if rel.kind == "notesMaster" and not rel.external
                             and rel.target in keep), None)
        if notes_master is None:
            notes_master = _free(taken, posixpath.join(ppt_dir, "notesMasters",
                                                       "notesMaster%d.xml"))
            theme = _free(taken, posixpath.join(ppt_dir, "theme", "theme%d.xml"))
            changes[notes_master] = _notes_master_xml()
            changes[ooxml_guard.rels_name(notes_master)] = _rels_xml([(
                "rId1", "theme", posixpath.relpath(theme, posixpath.dirname(notes_master)))])
            changes[theme] = docgen._PPTX_THEME.encode("utf-8")
            types += [(notes_master, NOTES_MASTER_TYPE), (theme, THEME_TYPE)]
            new_master = "rIdNotesMaster"
            added.append((new_master, "notesMaster", posixpath.relpath(notes_master, ppt_dir)))
    notes_dir = posixpath.join(ppt_dir, "notesSlides")
    for number, slide in enumerate(slides, 1):
        xml, layout, charts = _slide_xml(slide, template, tag)
        name = posixpath.join(slides_dir, "slide%d.xml" % number)
        rels_name = posixpath.join(slides_dir, "_rels", "slide%d.xml.rels" % number)
        target = posixpath.relpath(layout.part, slides_dir)
        changes[name] = xml.encode("utf-8")
        rels = ['<Relationship Id="rId1" Type="%s/slideLayout" Target="%s"/>'
                % (ooxml_guard.REL.rstrip("/"), docgen.escape(target))]
        for rid, data in charts:
            chart_number += 1
            while posixpath.join(charts_dir, "chart%d.xml" % chart_number).casefold() in taken:
                chart_number += 1
            chart_name = posixpath.join(charts_dir, "chart%d.xml" % chart_number)
            changes[chart_name] = data
            types.append((chart_name, deck_chart.CHART_TYPE))
            rels.append('<Relationship Id="%s" Type="%s/chart" Target="%s"/>'
                        % (rid, ooxml_guard.REL.rstrip("/"),
                           posixpath.relpath(chart_name, slides_dir)))
        if notes_master and str(slide.get("notes") or "").strip():
            notes = _free(taken, posixpath.join(notes_dir, "notesSlide%d.xml"), number)
            changes[notes] = _notes_xml(slide["notes"], tag)
            changes[ooxml_guard.rels_name(notes)] = _rels_xml([
                ("rId1", "notesMaster", posixpath.relpath(notes_master, notes_dir)),
                ("rId2", "slide", posixpath.relpath(name, notes_dir))])
            types.append((notes, NOTES_TYPE))
            rels.append('<Relationship Id="rIdNotes1" Type="%s/notesSlide" Target="%s"/>'
                        % (ooxml_guard.REL.rstrip("/"), posixpath.relpath(notes, slides_dir)))
        changes[rels_name] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="%s">'
            '%s</Relationships>' % (PKG, "".join(rels))).encode("utf-8")
        names.append(name)
        types.append((name, SLIDE_TYPE))
        ids.append("rIdSlide%d" % number)
        added.append(("rIdSlide%d" % number, "slide", posixpath.relpath(name, posixpath.dirname(
            main))))
    try:
        changes[main] = _presentation(package.data(main), ids, new_master)
        main_rels = ooxml_guard.rels_name(main)
        changes[package._name(main_rels)] = _relationships(
            package.data(main_rels), _SLIDE_RELS, added)
        changes[package._name("_rels/.rels")] = _relationships(
            package.data("_rels/.rels"), ("thumbnail",))
        changes[package._name("[Content_Types].xml")] = _content_types(
            package.data("[Content_Types].xml"), removed, types)
    except (ooxml_write.XmlUnsupported, ET.ParseError, KeyError) as e:
        raise FillError("master_unsupported", str(e)[:120])
    for rel in package.rels(""):
        if rel.kind == "core-properties" and not rel.external:
            changes[rel.target] = docgen._pptx_core(title).encode("utf-8")
        elif rel.kind == "extended-properties" and not rel.external:
            changes[rel.target] = _app(len(slides))
    try:
        return package.rebuild(changes, document=True)
    except ooxml_guard.OoxmlInvalid as e:
        raise FillError("master_invalid", e.code)


# -- the task's filler (sample_fill.FILLERS) ---------------------------------------------

def _local(conf):
    now = (conf or {}).get("now")
    now = time.time() if now is None else now
    offset = (conf or {}).get("offset")
    return time.gmtime(now + offset * 60) if offset is not None else time.localtime(now)


def prepare(package, inputs, model, conf):
    """(plan, notices, controls, summary) of a sample presentation for a
    finished task: the deck of the task's report. No model call: the report's
    editor wrote the text, the engine's tables the figures."""
    import task_report
    report = getattr(inputs, "report", None)
    if not report:
        raise FillError("nothing_to_fill")
    template = Template(package)
    lang = report.get("lang") or "en"
    slides, cut = cap(split_slides(offered(task_report.deck_slides(report), template),
                                   template.area(template.content)),
                      max_slides=task_report.deck_limit(report), lang=lang)
    plan = {"slides": slides, "title": report.get("title") or "", "lang": lang}
    write(package, plan, conf)      # the deck passes the closed check now, not at the save
    notices = [{"code": "slides_cut", "count": cut}] if cut else []
    rows = sum(slide.get("cut_rows") or 0 for slide in slides)
    if rows:
        notices.append({"code": "rows_cut", "count": rows})
    return plan, notices, [], {"slides": len(slides), "layouts": template.names()}


def write(package, plan, conf):
    slides = [dict(slide) for slide in plan["slides"]]
    if slides and slides[0].get("cover"):
        slides[0]["body"] = list(slides[0].get("body") or []) + [
            time.strftime("%Y-%m-%d", _local(conf))]
    return build(package, slides, plan.get("title") or "", plan.get("lang") or "en")
