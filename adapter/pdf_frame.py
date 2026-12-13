"""The look of a generated PDF (docgen.render_pdf): built in, or taken from the
organisation's Word frame (templates.DocxFrame, E18; AH1).

A PDF has no Word to lay the frame out, so look() reads from the frame what a
page needs: the page size and margins; the body font, size, line spacing and
colour; the heading, quote and list colours; the frame's table style (borders,
the header row, banding); and its headers and footers as they are -- their
text, the PAGE / NUMPAGES fields, tabs, alignment, borders, simple tables and
pictures. The text is set in the embeddable stand-in pdffont.py has for the
frame's font (Liberation Sans for Arial: same metrics, OFL); one it does not
know gets DejaVu Sans, as the built-in look.

Fail safe: anything look() cannot read gives None, and docgen falls back to
the built-in look; the DOCX in the same frame is not affected. Pure stdlib.
"""
import re
import sys

import ooxml_guard

W = ooxml_guard.W
R = ooxml_guard.R
A = ooxml_guard.A
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_EMU_PER_PT = 12700.0
_DEFAULT_TAB = 35.4      # Word's 1.25 cm default tab stop, in points
_BULLETS = ("\u2022", "\u2013", "\u00b7")
_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")
# The fields a page header or footer shows a number for.
_FIELDS = {"PAGE": "page", "NUMPAGES": "pages", "SECTIONPAGES": "pages"}
_PLACES = ("default", "first", "even")
_MIN_BODY = 144.0        # points of text a page keeps at least (5 cm)


def _w(name):
    return "{%s}%s" % (W, name)


class Look:
    """What a PDF page looks like. The defaults are the built-in look; colours
    are a grey level (0 black .. 1 white) or an (r, g, b) triple of 0..1."""

    def __init__(self):
        self.page_w, self.page_h = 595.0, 842.0      # A4 in points
        self.margins = {"left": 56.0, "right": 56.0, "top": 56.0, "bottom": 56.0}
        self.header_at, self.footer_at = 35.4, 35.4  # header/footer distance from the edge
        self.family = None                           # pdffont family name; None: DejaVu
        self.body = (10.0, 14.0, 0.0)                # size, leading, colour
        self.gap = 7.0                               # between paragraphs
        # level -> (size, leading, space before, space after, colour, bold)
        self.headings = {1: (16.0, 21.0, 12.0, 6.0, 0.0, True),
                         2: (13.0, 17.0, 10.0, 4.0, 0.0, True),
                         3: (11.0, 15.0, 8.0, 3.0, 0.0, True)}
        self.quote = {"color": 0.3, "bar": 0.75, "fill": None, "italic": True}
        self.bullets = {"glyphs": _BULLETS, "color": None, "size": None}
        self.numbers = {"color": None, "bold": False}
        self.table = None        # None: the built-in grid with a grey header row
        self.header = None       # place -> header part element; None: none in the frame
        self.footer = None
        self.title_page = False
        self.even_odd = False
        self.pictures = {}       # (part name, relationship id) -> company_logo.Logo
        self.parts = {}          # part name -> its root element
        self.styles = None       # the frame's _Styles

    @property
    def left(self):
        return self.margins["left"]

    @property
    def right(self):
        return self.page_w - self.margins["right"]

    @property
    def width(self):
        return self.right - self.left


BUILTIN = Look()


# -- reading the frame's styles ---------------------------------------------------------

def _on(element):
    return element is not None and (element.get(_w("val")) or "true").casefold() \
        not in ("0", "false", "off", "none")


def _int(element, name, default=None):
    if element is None:
        return default
    raw = element.get(_w(name))
    try:
        return int(float(raw)) if raw is not None else default
    except ValueError:
        return default


class _Styles:
    """The frame's paragraph, character and table styles resolved through
    their basedOn chains, on top of the document defaults, with the theme's
    colours and fonts."""

    def __init__(self, styles, theme):
        self.by_id, self.default_para = {}, None
        self.colors, self.fonts = {}, {}
        if theme is not None:
            scheme = theme.find(".//{%s}clrScheme" % A)
            for slot in list(scheme) if scheme is not None else []:
                name = slot.tag.rsplit("}", 1)[-1]
                for color in slot:
                    value = color.get("val") or color.get("lastClr")
                    if value and _HEX.match(value):
                        self.colors[name] = value
            for key, tag in (("major", "majorFont"), ("minor", "minorFont")):
                latin = theme.find(".//{%s}%s/{%s}latin" % (A, tag, A))
                if latin is not None and latin.get("typeface"):
                    self.fonts[key] = latin.get("typeface")
        for style in styles.findall(_w("style")):
            sid = style.get(_w("styleId"))
            if not sid:
                continue
            self.by_id.setdefault(sid, style)
            if style.get(_w("type")) == "paragraph" and self.default_para is None \
                    and (style.get(_w("default")) or "").casefold() in ("1", "true", "on"):
                self.default_para = sid
        if self.default_para is None and "Normal" in self.by_id:
            self.default_para = "Normal"
        defaults = styles.find(_w("docDefaults"))
        self.base_r, self.base_p = {}, {}
        if defaults is not None:
            self.base_r = self.run_props(defaults.find("%s/%s" % (_w("rPrDefault"), _w("rPr"))))
            self.base_p = self.para_props(defaults.find("%s/%s" % (_w("pPrDefault"), _w("pPr"))))

    # -- colours and fonts --
    def color(self, element):
        """A w:color / w:shd value as (r, g, b), or None for auto / none."""
        if element is None:
            return None
        for attr in ("val", "fill", "color"):
            value = element.get(_w(attr))
            if value and _HEX.match(value):
                return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
        theme = element.get(_w("themeColor")) or element.get(_w("themeFill"))
        mapped = {"text1": "dk1", "background1": "lt1", "text2": "dk2",
                  "background2": "lt2"}.get(theme, theme)
        value = self.colors.get(mapped or "")
        if value:
            return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
        return None

    def font(self, fonts):
        if fonts is None:
            return None
        name = fonts.get(_w("ascii")) or fonts.get(_w("hAnsi"))
        if name:
            return name
        theme = fonts.get(_w("asciiTheme")) or fonts.get(_w("hAnsiTheme")) or ""
        return self.fonts.get("major" if theme.startswith("major") else "minor") \
            if theme else None

    # -- property sets --
    def run_props(self, rpr):
        out = {}
        if rpr is None:
            return out
        size = _int(rpr.find(_w("sz")), "val")
        if size and 2 <= size <= 3276:
            out["size"] = size / 2.0
        color = rpr.find(_w("color"))
        if color is not None:
            out["color"] = self.color(color)
        for key in ("b", "i", "caps", "vanish"):
            element = rpr.find(_w(key))
            if element is not None:
                out[key] = _on(element)
        font = self.font(rpr.find(_w("rFonts")))
        if font:
            out["font"] = font
        return out

    def para_props(self, ppr):
        out = {}
        if ppr is None:
            return out
        spacing = ppr.find(_w("spacing"))
        if spacing is not None:
            for key in ("before", "after"):
                value = _int(spacing, key)
                if value is not None and 0 <= value <= 31680:
                    out[key] = value / 20.0
            line = _int(spacing, "line")
            rule = spacing.get(_w("lineRule")) or "auto"
            if line and rule == "auto" and 60 <= line <= 2400:
                out["line"] = line / 240.0
        jc = ppr.find(_w("jc"))
        if jc is not None and jc.get(_w("val")):
            out["jc"] = jc.get(_w("val"))
        tabs = ppr.find(_w("tabs"))
        if tabs is not None:
            out["tabs"] = [(tab.get(_w("val")) or "left", _int(tab, "pos", 0) / 20.0)
                           for tab in tabs.findall(_w("tab"))
                           if tab.get(_w("val")) not in ("clear", "bar", "num")]
        borders = ppr.find(_w("pBdr"))
        if borders is not None:
            for side in ("top", "bottom", "left"):
                found = self.border(borders.find(_w(side)))
                if found:
                    out["border_" + side] = found
        shade = self.color(ppr.find(_w("shd")))
        if shade:
            out["fill"] = shade
        num = ppr.find("%s/%s" % (_w("numPr"), _w("numId")))
        if num is not None:
            out["num"] = num.get(_w("val"))
        return out

    def border(self, element):
        """(width, colour, space) in points of a border element, or None."""
        if element is None or (element.get(_w("val")) or "nil") in ("nil", "none"):
            return None
        width = max(0.25, min(6.0, (_int(element, "sz", 4) or 4) / 8.0))
        return width, self.color(element) or 0.0, min(31.0, _int(element, "space", 0) or 0)

    def _chain(self, sid, kind):
        chain, seen = [], set()
        while sid and sid not in seen and len(chain) < 12:
            seen.add(sid)
            style = self.by_id.get(sid)
            if style is None or style.get(_w("type")) != kind:
                break
            chain.append(style)
            based = style.find(_w("basedOn"))
            sid = based.get(_w("val")) if based is not None else None
        return list(reversed(chain))

    def paragraph(self, sid=None):
        """(run props, paragraph props) of a paragraph style (default: Normal)."""
        runs, paras = dict(self.base_r), dict(self.base_p)
        for style in self._chain(sid or self.default_para, "paragraph"):
            runs.update(self.run_props(style.find(_w("rPr"))))
            paras.update(self.para_props(style.find(_w("pPr"))))
        return runs, paras

    def character(self, sid):
        runs = {}
        for style in self._chain(sid, "character"):
            runs.update(self.run_props(style.find(_w("rPr"))))
        return runs

    def by_name(self, name, kind="paragraph"):
        for sid, style in self.by_id.items():
            label = style.find(_w("name"))
            if style.get(_w("type")) == kind and label is not None and \
                    " ".join((label.get(_w("val")) or "").split()).casefold() == name:
                return sid
        return None

    def table(self, sid):
        """The PDF table spec of a table style, or None."""
        chain = self._chain(sid, "table")
        if not chain:
            return None
        borders, margins, runs, parts = {}, {}, {}, {}
        for style in chain:
            runs.update(self.run_props(style.find(_w("rPr"))))
            tblpr = style.find(_w("tblPr"))
            if tblpr is not None:
                edges = tblpr.find(_w("tblBorders"))
                for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
                    element = edges.find(_w(side)) if edges is not None else None
                    if element is not None:
                        borders[side] = self.border(element)
                cell = tblpr.find(_w("tblCellMar"))
                for side in ("top", "left", "bottom", "right"):
                    element = cell.find(_w(side)) if cell is not None else None
                    if element is not None and element.get(_w("type"), "dxa") == "dxa":
                        margins[side] = max(0.0, min(20.0, (_int(element, "w", 0) or 0) / 20.0))
            for part in style.findall(_w("tblStylePr")):
                kind = part.get(_w("type"))
                entry = parts.setdefault(kind, {})
                entry.update(self.run_props(part.find(_w("rPr"))))
                fill = self.color(part.find("%s/%s" % (_w("tcPr"), _w("shd"))))
                if fill:
                    entry["fill"] = fill
        head = parts.get("firstRow", {})
        band = parts.get("band2Horz", {})
        return {"size": runs.get("size"),
                "color": runs.get("color"),
                "pad": (margins.get("left", 3.0), margins.get("top", 2.5)),
                "head_fill": head.get("fill"),
                "head_color": head.get("color"),
                "band": band.get("fill"),
                "borders": {side: value for side, value in borders.items() if value}}

    def numbering_level(self, numbering, num_id, level):
        """(lvlText, numFmt, run props) of a list level, or None."""
        if numbering is None or not num_id:
            return None
        abstract = None
        for num in numbering.findall(_w("num")):
            if num.get(_w("numId")) == num_id:
                ref = num.find(_w("abstractNumId"))
                abstract = ref.get(_w("val")) if ref is not None else None
        for node in numbering.findall(_w("abstractNum")):
            if node.get(_w("abstractNumId")) != abstract:
                continue
            for lvl in node.findall(_w("lvl")):
                if lvl.get(_w("ilvl")) == str(level):
                    text = lvl.find(_w("lvlText"))
                    fmt = lvl.find(_w("numFmt"))
                    return ((text.get(_w("val")) if text is not None else "") or "",
                            fmt.get(_w("val")) if fmt is not None else "",
                            self.run_props(lvl.find(_w("rPr"))))
        return None


def table_style_id(styles):
    """The id of the frame's own table style -- one that is not the default,
    with borders or a header row of its own; a quick-style one first -- or
    None (the built-in table look). `styles` is the styles part's root."""
    try:
        resolver = _Styles(styles, None)
        found = []
        for sid, style in resolver.by_id.items():
            if style.get(_w("type")) != "table" or \
                    (style.get(_w("default")) or "").casefold() in ("1", "true", "on"):
                continue
            spec = resolver.table(sid)
            if spec and (spec["borders"] or spec["head_fill"]):
                found.append((0 if style.find(_w("qFormat")) is not None else 1, len(found),
                              sid))
        return min(found)[2] if found else None
    except Exception:  # noqa: BLE001 -- an odd table style gives the built-in table look
        return None


# -- the look of a frame ---------------------------------------------------------------

def _lead(size, line):
    return round(size * 1.17 * max(0.8, min(3.0, line or 1.0)), 2)


def look(frame):
    """The Look of a templates.DocxFrame, or None when it cannot be read (the
    built-in look then)."""
    try:
        return _look(frame)
    except Exception as e:  # noqa: BLE001 -- any odd frame gives the built-in look
        sys.stderr.write("[adapter] pdf: the Word frame is not used: %s: %s\n"
                         % (type(e).__name__, str(e)[:200]))
        return None


def _part(frame, name):
    entry = frame.parts.get(name)
    return ooxml_guard.xml(entry[0], name) if entry else None


def _look(frame):
    out = Look()
    styles_root = _part(frame, "word/styles.xml")
    if styles_root is None:
        return None
    theme = next((_part(frame, name) for kind, name in frame.doc_parts if kind == "theme"), None)
    numbering = next((_part(frame, name) for kind, name in frame.doc_parts
                      if kind == "numbering"), None)
    styles = out.styles = _Styles(styles_root, theme)

    page = frame.page
    out.page_w, out.page_h = page["w"] / 20.0, page["h"] / 20.0
    out.margins = {key: abs(page[key]) / 20.0 for key in ("left", "right", "top", "bottom")}
    out.margins["left"] += max(0, page.get("gutter") or 0) / 20.0
    if out.width < 144 or out.page_h - out.margins["top"] - out.margins["bottom"] < 144:
        return None
    out.header_at, out.footer_at = page["header"] / 20.0, page["footer"] / 20.0

    runs, paras = styles.paragraph()
    out.family = runs.get("font")
    size = runs.get("size", 11.0)
    color = runs.get("color") or 0.0
    out.body = (size, _lead(size, paras.get("line")), color)
    out.gap = max(2.0, min(20.0, paras.get("after", 7.0)))

    ids = dict(frame.styles)
    ids.setdefault("h3", styles.by_name("heading 3"))
    for level in (1, 2, 3):
        sid = ids.get("h%d" % level)
        if not sid or sid not in styles.by_id:
            continue
        h_runs, h_paras = styles.paragraph(sid)
        h_size = h_runs.get("size", size)
        out.headings[level] = (h_size, _lead(h_size, h_paras.get("line")),
                               min(36.0, h_paras.get("before", 6.0)),
                               min(24.0, h_paras.get("after", 3.0)),
                               h_runs.get("color") or color, h_runs.get("b", False))
    quote = styles.by_name("quote")
    if quote:
        q_runs, q_paras = styles.paragraph(quote)
        bar = q_paras.get("border_left")
        out.quote = {"color": q_runs.get("color") or color,
                     "bar": bar[1] if bar else 0.75, "fill": q_paras.get("fill"),
                     "italic": q_runs.get("i", False)}
    out.bullets, out.numbers = _lists(styles, numbering, ids.get("bullet"), size)
    sid = ids["table"] if "table" in ids else table_style_id(styles_root)
    if sid:
        out.table = styles.table(sid)

    out.title_page, out.even_odd = bool(frame.title_page), bool(frame.even_odd)
    headers, footers = {}, {}
    for kind, place, name in frame.refs:
        root = _part(frame, name)
        if root is None:
            continue
        out.parts[name] = root
        (headers if kind == "header" else footers)[place] = name
        for rid, rel_kind, target in frame.part_rels.get(name, []):
            if rel_kind == "image" and target in frame.parts:
                picture = _picture(frame.parts[target][0])
                if picture is not None:
                    out.pictures[(name, rid)] = picture
    out.header = headers or None
    out.footer = footers or None
    return out


def _lists(styles, numbering, bullet_sid, size):
    bullets = {"glyphs": _BULLETS, "color": None, "size": None}
    numbers = {"color": None, "bold": False}
    if bullet_sid is None:
        bullet_sid = styles.by_name("list bullet")
    if bullet_sid:
        num = styles.paragraph(bullet_sid)[1].get("num")
        glyphs = []
        for level in range(3):
            found = styles.numbering_level(numbering, num, level)
            if found and found[1] == "bullet" and found[0] and len(found[0]) == 1:
                glyphs.append(found[0])
                if level == 0:
                    bullets["color"] = found[2].get("color")
                    if found[2].get("size"):
                        bullets["size"] = min(size, max(size * 0.5, found[2]["size"]))
            else:
                glyphs.append(_BULLETS[level])
        bullets["glyphs"] = tuple(glyphs)
    number_sid = styles.by_name("list number")
    if number_sid:
        num = styles.paragraph(number_sid)[1].get("num")
        found = styles.numbering_level(numbering, num, 0)
        if found and found[1] not in ("bullet", "none", ""):
            numbers = {"color": found[2].get("color"), "bold": found[2].get("b", False)}
    return bullets, numbers


def _picture(data):
    import company_logo
    try:
        return company_logo.read(data)
    except (company_logo.LogoInvalid, ValueError):
        return None


# -- the page header and footer -----------------------------------------------------------

class Furniture:
    """The frame's headers and footers laid out for one document's faces: the
    body's top and bottom on the page, the pictures (PDF images) they use and
    the drawing operations of each page."""

    def __init__(self, look, faces):
        self.look, self.faces = look, faces
        self.images = []          # [(resource name, company_logo.Logo)]
        self._names = {}
        top = look.page_h - look.margins["top"]
        bottom = look.margins["bottom"]
        for place in self._places(look.header):
            top = min(top, self._part(look.header[place], 1, 1)[1])
        for place in self._places(look.footer):
            _, height = self._layout(look.footer[place], 0.0, 1, 1)
            bottom = max(bottom, look.footer_at + height)
        if top - bottom < _MIN_BODY:
            # a header or footer taller than Word would let it be: the margins
            top, bottom = look.page_h - look.margins["top"], look.margins["bottom"]
        if top - bottom < _MIN_BODY:
            raise ValueError("no room for the text between the margins")
        self.top, self.bottom = top, bottom

    @staticmethod
    def _places(parts):
        return [place for place in _PLACES if parts and place in parts]

    def _pick(self, parts, number):
        if not parts:
            return None
        if number == 1 and self.look.title_page:
            return parts.get("first")
        if self.look.even_odd and number % 2 == 0:
            return parts.get("even")
        return parts.get("default")

    def ops(self, number, total):
        out = []
        name = self._pick(self.look.header, number)
        if name:
            out += self._part(name, number, total)[0]
        name = self._pick(self.look.footer, number)
        if name:
            _, height = self._layout(name, 0.0, number, total)
            out += self._layout(name, self.look.footer_at + height, number, total, draw=True)[0]
        return out

    def _part(self, name, number, total):
        """(ops, the bottom) of a header part from its distance to the top edge."""
        top = self.look.page_h - self.look.header_at
        ops, height = self._layout(name, top, number, total, draw=True)
        return ops, top - height

    def _layout(self, name, top, number, total, draw=False):
        """(ops, height) of a header or footer part from `top` down."""
        root = self.look.parts[name]
        ops, y = [], top
        for child in root:
            if child.tag == _w("p"):
                part, height = self._paragraph(child, name, self.look.left, self.look.right, y,
                                               number, total)
            elif child.tag == _w("tbl"):
                part, height = self._table(child, name, y, number, total)
            else:
                continue
            ops += part
            y -= height
        return (ops if draw else []), top - y

    def _table(self, table, name, top, number, total):
        widths = [max(0.0, (_int(col, "w", 0) or 0) / 20.0)
                  for col in table.findall("%s/%s" % (_w("tblGrid"), _w("gridCol")))]
        scale = self.look.width / sum(widths) if sum(widths) > self.look.width else 1.0
        ops, y = [], top
        for row in table.findall(_w("tr")):
            x, tallest, column = self.look.left, 0.0, 0
            for cell in row.findall(_w("tc")):
                span = _int(cell.find("%s/%s" % (_w("tcPr"), _w("gridSpan"))), "val", 1) or 1
                width = sum(widths[column:column + span]) * scale if widths else \
                    self.look.width / max(1, len(row.findall(_w("tc"))))
                column += span
                cell_y = y
                for paragraph in cell.findall(_w("p")):
                    part, height = self._paragraph(paragraph, name, x + 5.4, x + width - 5.4,
                                                   cell_y, number, total)
                    ops += part
                    cell_y -= height
                tallest = max(tallest, y - cell_y)
                x += width
            y -= tallest
        return ops, top - y

    # -- one paragraph --
    def _paragraph(self, paragraph, name, x0, x1, top, number, total):
        styles = self.look.styles
        ppr = paragraph.find(_w("pPr"))
        style = ppr.find(_w("pStyle")) if ppr is not None else None
        base_r, props = styles.paragraph(style.get(_w("val")) if style is not None else None)
        props = dict(props)
        props.update(styles.para_props(ppr))
        items = []
        self._items(paragraph, name, base_r, number, total, items, {"state": None})
        ops = [self._float(item, x0, top) for item in items if item[0] == "float"]
        lines = self._lines([item for item in items if item[0] != "float"], x0, x1, props)
        y = top - props.get("before", 0.0)
        border = props.get("border_top")
        if border:
            ops.append(("line", x0, y, x1, y, border[0], border[1]))
            y -= border[0] + border[2]
        size = base_r.get("size", self.look.body[0])
        for line in lines:
            texts = [item for item in line if item[0] == "text"]
            ascent = max([item[3] * 0.905 for item in texts] +
                         [item[4] for item in line if item[0] == "image"] + [0.0])
            descent = max([item[3] * 0.212 for item in texts] + [0.0])
            if not texts and ascent == 0.0:
                ascent, descent = size * 0.905, size * 0.212
            height = max(ascent + descent, _lead(size, props.get("line")))
            baseline = y - ascent
            for item in line:
                if item[0] == "text":
                    _, x, text, item_size, color, bold, italic = item
                    ops.append(("text", x, baseline, "bold" if bold else "regular", item_size,
                                text, italic, color))
                else:
                    _, x, resource, width, item_height = item
                    ops.append(("image", x, baseline, width, item_height, resource))
            y -= height
        border = props.get("border_bottom")
        if border:
            y -= border[2]
            ops.append(("line", x0, y, x1, y, border[0], border[1]))
            y -= border[0]
        y -= props.get("after", 0.0)
        return ops, top - y

    def _items(self, element, name, base_r, number, total, out, field):
        """Flatten a paragraph into ("text", text, props) / ("tab", align) /
        ("break",) / ("image", resource, w, h) / ("float", ...) items; fields
        become their value."""
        for child in element:
            tag = child.tag
            if tag in (_w("hyperlink"), _w("smartTag"), _w("ins"), _w("customXml")):
                self._items(child, name, base_r, number, total, out, field)
            elif tag == _w("sdt"):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self._items(content, name, base_r, number, total, out, field)
            elif tag == _w("fldSimple"):
                code = (child.get(_w("instr")) or "").split()
                value = _FIELDS.get(code[0].upper()) if code else None
                if value is None:
                    self._items(child, name, base_r, number, total, out, field)
                    continue
                first = child.find(_w("r"))
                props = self._run_props(first, base_r)
                out.append(("text", str(number if value == "page" else total), props))
            elif tag == _w("r"):
                self._run(child, name, base_r, number, total, out, field)

    def _run_props(self, run, base_r):
        props = dict(base_r)
        rpr = run.find(_w("rPr")) if run is not None else None
        if rpr is not None:
            style = rpr.find(_w("rStyle"))
            if style is not None:
                props.update(self.look.styles.character(style.get(_w("val"))))
            props.update(self.look.styles.run_props(rpr))
        return props

    def _run(self, run, name, base_r, number, total, out, field):
        props = self._run_props(run, base_r)
        for child in run:
            tag = child.tag
            if tag == _w("fldChar"):
                kind = child.get(_w("fldCharType"))
                if kind == "begin":
                    field["state"], field["code"] = "code", ""
                elif kind == "separate":
                    words = field.get("code", "").split()
                    value = _FIELDS.get(words[0].upper()) if words else None
                    field["state"] = "skip" if value else "show"
                    if value:
                        out.append(("text", str(number if value == "page" else total), props))
                elif kind == "end":
                    words = field.get("code", "").split()
                    value = _FIELDS.get(words[0].upper()) if words else None
                    if field["state"] == "code" and value:
                        out.append(("text", str(number if value == "page" else total), props))
                    field["state"] = None
                continue
            if tag == _w("instrText"):
                if field["state"] == "code":
                    field["code"] = field.get("code", "") + (child.text or "")
                continue
            if field["state"] in ("code", "skip") or props.get("vanish"):
                continue
            if tag == _w("t"):
                text = child.text or ""
                out.append(("text", text.upper() if props.get("caps") else text, props))
            elif tag == _w("tab"):
                out.append(("tab", None))
            elif tag == _w("ptab"):
                out.append(("tab", child.get(_w("alignment")) or "left"))
            elif tag in (_w("br"), _w("cr")):
                out.append(("break",))
            elif tag == _w("noBreakHyphen"):
                out.append(("text", "-", props))
            elif tag == _w("drawing"):
                self._drawing(child, name, out)

    def _drawing(self, drawing, name, out):
        """An inline picture goes in the line; an anchored one floats where its
        position says, out of the text's way (a letterhead's background)."""
        holder = next(iter(drawing), None)
        if holder is None:
            return
        extent = holder.find("{%s}extent" % _WP)
        blip = drawing.find(".//{%s}blip" % A)
        if extent is None or blip is None:
            return
        try:
            width = int(extent.get("cx")) / _EMU_PER_PT
            height = int(extent.get("cy")) / _EMU_PER_PT
        except (TypeError, ValueError):
            return
        resource = self._resource(name, blip.get("{%s}embed" % R), width, height)
        if resource is None:
            return
        if holder.tag != "{%s}anchor" % _WP:
            out.append(("image", resource, width, height))
            return
        out.append(("float", resource, width, height, self._position(holder, "H"),
                    self._position(holder, "V")))

    def _resource(self, name, rid, width, height):
        logo = self.look.pictures.get((name, rid))
        if logo is None or not (0 < width <= self.look.page_w and 0 < height <= self.look.page_h):
            return None
        key = logo.sha256
        if key not in self._names:
            self._names[key] = b"Im%d" % (len(self._names) + 1)
            self.images.append((self._names[key], logo))
        return self._names[key]

    @staticmethod
    def _position(anchor, axis):
        """(relative to, offset in points or None, alignment or None) of an anchor."""
        element = anchor.find("{%s}position%s" % (_WP, axis))
        if element is None:
            return ("margin" if axis == "H" else "paragraph", 0.0, None)
        offset = element.find("{%s}posOffset" % _WP)
        align = element.find("{%s}align" % _WP)
        try:
            value = int(offset.text) / _EMU_PER_PT if offset is not None else None
        except (TypeError, ValueError):
            value = None
        return (element.get("relativeFrom") or "", value,
                (align.text or "").strip() if align is not None else None)

    def _float(self, item, x0, top):
        """The image op of an anchored picture in a paragraph starting at `top`."""
        _, resource, width, height, horizontal, vertical = item
        look = self.look
        relative, offset, align = horizontal
        if relative == "page":
            start, span = 0.0, look.page_w
        else:
            start, span = look.left, look.width
        if offset is not None:
            x = start + offset
        elif align == "right":
            x = start + span - width
        elif align == "center":
            x = start + (span - width) / 2
        else:
            x = start
        relative, offset, align = vertical
        if relative == "page":
            start, span = look.page_h, look.page_h
        elif relative in ("margin", "topMargin"):
            start, span = look.page_h - look.margins["top"], look.page_h - \
                look.margins["top"] - look.margins["bottom"]
        else:
            start, span = top, 0.0
        if offset is not None:
            y = start - offset - height
        elif align == "bottom":
            y = start - span
        elif align == "center":
            y = start - (span + height) / 2
        else:
            y = start - height
        return ("image", x, y, width, height, resource)

    def _lines(self, items, x0, x1, props):
        """Placed lines: [("text", x, text, size, color, bold, italic) |
        ("image", x, resource, w, h)]; tabs move to the paragraph's tab stops,
        a line without tabs wraps and follows the paragraph's alignment."""
        rows, row = [], []
        for item in items:
            if item[0] == "break":
                rows.append(row)
                row = []
            else:
                row.append(item)
        rows.append(row)
        placed = []
        for row in rows:
            zones, zone, aligns = [], [], [None]
            for item in row:
                if item[0] == "tab":
                    zones.append(zone)
                    zone = []
                    aligns.append(item[1])
                else:
                    zone.append(item)
            zones.append(zone)
            if len(zones) == 1:
                placed += self._wrapped(zones[0], x0, x1, props.get("jc"))
                continue
            line, cursor = [], x0
            stops = sorted((pos, kind) for kind, pos in props.get("tabs", []))
            for index, zone in enumerate(zones):
                width = self._width(zone)
                if index == 0:
                    start = x0
                else:
                    align = aligns[index]
                    if align:
                        anchor = {"left": x0, "center": (x0 + x1) / 2, "right": x1}.get(align, x0)
                        kind = align
                    else:
                        stop = next(((pos, kind) for pos, kind in stops
                                     if x0 + pos > cursor + 0.5), None)
                        if stop is None:
                            pos = (int((cursor - x0) / _DEFAULT_TAB) + 1) * _DEFAULT_TAB
                            stop = (pos, "left")
                        anchor, kind = x0 + stop[0], stop[1]
                    if kind in ("right", "end"):
                        start = anchor - width
                    elif kind == "center":
                        start = anchor - width / 2
                    else:
                        start = anchor
                    start = max(start, cursor)
                line += self._place(zone, start)
                cursor = start + width
            placed.append(line)
        return placed

    def _measure(self, item):
        if item[0] == "image":
            return item[2]
        props = item[2]
        face = self.faces["bold" if props.get("b") else "regular"]
        return face.width(item[1], props.get("size", self.look.body[0]))

    def _width(self, zone):
        return sum(self._measure(item) for item in zone)

    def _place(self, zone, x):
        out = []
        for item in zone:
            if item[0] == "image":
                out.append(("image", x, item[1], item[2], item[3]))
            else:
                props = item[2]
                if item[1]:
                    out.append(("text", x, item[1], props.get("size", self.look.body[0]),
                                props.get("color") or 0.0, bool(props.get("b")),
                                bool(props.get("i"))))
            x += self._measure(item)
        return out

    def _wrapped(self, zone, x0, x1, jc):
        """A tab-less line, broken at spaces to fit between x0 and x1."""
        pieces = []
        for item in zone:
            if item[0] == "image":
                pieces.append(item)
                continue
            for word in re.findall(r"\s+|\S+", item[1]):
                pieces.append(("text", word, item[2]))
        lines, line, used = [], [], 0.0
        for piece in pieces:
            width = self._measure(piece)
            if line and piece[0] == "text" and not piece[1].isspace() and \
                    used + width > x1 - x0:
                lines.append(line)
                line, used = [], 0.0
            if not line and piece[0] == "text" and piece[1].isspace():
                continue
            line.append(piece)
            used += width
        lines.append(line)
        placed = []
        for line in lines:
            while line and line[-1][0] == "text" and line[-1][1].isspace():
                line.pop()
            width = self._width(line)
            if jc == "center":
                start = x0 + (x1 - x0 - width) / 2
            elif jc in ("right", "end"):
                start = x1 - width
            else:
                start = x0
            placed.append(self._place(line, start))
        return placed
