"""The look of the office agent's Word report (A7b): the built-in frame, the page
header and footer, landscape sections and the report's tables.

The built-in frame is a templates.DocxFrame of the box's own: Calibri, a title
style, blue headings, a bullet list, A4 portrait with 2 cm margins, the text in
the report's language for the spelling check. An organisation's frame (E18) is
used as it is: its styles, theme, page and pictures; dress() only adds the
report's page header (the title) and footer (the date and "page X of Y") where
the frame has none, on a copy, so the shared frame stays untouched.

A table wider than the portrait page gets a landscape section of its own; every
section carries the frame's headers and footers, only the first its title page.
The tables have light horizontal rules and a shaded header row repeated on
every page: the theme's first accent, lightened, in an organisation's frame
with a theme, a fixed light blue otherwise.

Pure stdlib.
"""
import copy
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

import company_logo
import templates
import xlsx

W = templates.W
R = templates.R
LANG_TAGS = {"en": "en-GB", "hu": "hu-HU", "da": "da-DK", "de": "de-DE"}
FONT = "Calibri"
ACCENT = "1F3864"
HEADING = "2F5496"
HEADER_FILL = "D9E2F3"
RULE = "8EAADB"
LINE = "D9D9D9"
GREY = "7F7F7F"
_XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_FIELD = re.compile(r"(\{page\}|\{pages\})")

_STYLES = """<w:styles xmlns:w="%(w)s">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="%(font)s" w:hAnsi="%(font)s" \
w:eastAsia="%(font)s" w:cs="%(font)s"/><w:sz w:val="21"/><w:szCs w:val="21"/>\
<w:lang w:val="%(lang)s" w:eastAsia="en-US" w:bidi="ar-SA"/></w:rPr></w:rPrDefault>\
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr>\
</w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>\
</w:style>
<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name \
w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>
<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>\
<w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar>\
<w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>\
<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>\
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="8" w:space="4" \
w:color="%(accent)s"/></w:pBdr><w:spacing w:after="360" w:line="240" w:lineRule="auto"/>\
<w:contextualSpacing/></w:pPr><w:rPr><w:color w:val="%(accent)s"/><w:kern w:val="28"/>\
<w:sz w:val="52"/><w:szCs w:val="52"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn \
w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/>\
<w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/>\
<w:color w:val="%(heading)s"/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn \
w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/>\
<w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/>\
<w:color w:val="%(heading)s"/><w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn \
w:val="Normal"/><w:qFormat/><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>\
<w:spacing w:after="60"/><w:contextualSpacing/></w:pPr></w:style>
</w:styles>"""

_NUMBERING = ('<w:numbering xmlns:w="%s"><w:abstractNum w:abstractNumId="0"><w:multiLevelType '
              'w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt '
              'w:val="bullet"/><w:lvlText w:val="\u2022"/><w:lvlJc w:val="left"/><w:pPr><w:ind '
              'w:left="360" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum><w:num w:numId="1">'
              '<w:abstractNumId w:val="0"/></w:num></w:numbering>') % W


def builtin_frame(lang):
    """The box's own frame: styles, a bullet list, A4 portrait."""
    frame = templates.DocxFrame()
    styles = _STYLES % {"w": W, "font": FONT, "lang": LANG_TAGS.get(lang, "en-GB"),
                        "accent": ACCENT, "heading": HEADING}
    frame.parts["word/styles.xml"] = ((_XML_HEAD + styles).encode("utf-8"),
                                      templates.PART_TYPES["styles"])
    frame.parts["word/numbering.xml"] = ((_XML_HEAD + _NUMBERING).encode("utf-8"),
                                         templates.PART_TYPES["numbering"])
    frame.doc_parts = [("styles", "word/styles.xml"), ("numbering", "word/numbering.xml")]
    frame.styles = {"h1": "Heading1", "h2": "Heading2", "bullet": "ListBullet", "title": "Title"}
    return frame


def title_style(frame):
    """The id of the frame's "Title" paragraph style, or None."""
    data = frame.parts.get("word/styles.xml", (b"", None))[0]
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    for style in root.findall("{%s}style" % W):
        name = style.find("{%s}name" % W)
        if style.get("{%s}type" % W) == "paragraph" and name is not None and \
                " ".join((name.get("{%s}val" % W) or "").split()).casefold() == "title":
            return style.get("{%s}styleId" % W)
    return None


def has_theme(frame):
    return any(kind == "theme" for kind, _ in frame.doc_parts)


# -- the page header and footer ----------------------------------------------------------

def _run(text, size=16, color=GREY):
    return ('<w:r><w:rPr><w:color w:val="%s"/><w:sz w:val="%d"/><w:szCs w:val="%d"/></w:rPr>'
            '<w:t xml:space="preserve">%s</w:t></w:r>') % (color, size, size, _escape(text))


def _field(code):
    return ('<w:fldSimple w:instr=" %s "><w:r><w:rPr><w:color w:val="%s"/><w:sz w:val="16"/>'
            '<w:szCs w:val="16"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>') % (code, GREY)


def header_xml(text, logo_rid=None, logo=None, slogan=""):
    """The page header: the title on the right; the organisation's logo (the
    built-in frame only) on the left when `logo` is given, and its `slogan`
    after it."""
    left = (company_logo.docx_run(logo, logo_rid) if logo is not None else "") + \
        (_run("  " + slogan if logo is not None else slogan) if slogan else "")
    if not left:
        return (_XML_HEAD + '<w:hdr xmlns:w="%s" xmlns:r="%s"><w:p><w:pPr><w:pBdr><w:bottom '
                'w:val="single" w:sz="4" w:space="4" w:color="BFBFBF"/></w:pBdr><w:spacing '
                'w:after="0"/><w:jc w:val="right"/></w:pPr>%s</w:p></w:hdr>') % (W, R, _run(text))
    return (_XML_HEAD + '<w:hdr xmlns:w="%s" xmlns:r="%s"><w:p><w:pPr><w:pBdr><w:bottom '
            'w:val="single" w:sz="4" w:space="4" w:color="BFBFBF"/></w:pBdr><w:spacing '
            'w:after="0"/></w:pPr>%s<w:r><w:ptab w:relativeTo="margin" w:alignment="right" '
            'w:leader="none"/></w:r>%s</w:p></w:hdr>') % (W, R, left, _run(text))


def footer_xml(left, page_words):
    """`page_words` holds {page} and {pages}: "Page {page} of {pages}"."""
    runs = []
    for piece in _FIELD.split(page_words):
        if piece == "{page}":
            runs.append(_field("PAGE"))
        elif piece == "{pages}":
            runs.append(_field("NUMPAGES"))
        elif piece:
            runs.append(_run(piece))
    return (_XML_HEAD + '<w:ftr xmlns:w="%s" xmlns:r="%s"><w:p><w:pPr><w:spacing w:after="0"/>'
            '</w:pPr>%s<w:r><w:ptab w:relativeTo="margin" w:alignment="right" '
            'w:leader="none"/></w:r>%s</w:p></w:ftr>') % (W, R, _run(left), "".join(runs))


def dress(frame, header_text, footer_left, page_words, logo=None, slogan=""):
    """A copy of `frame` with the report's header and footer where it has none;
    `logo` (a company_logo.Logo) and the `slogan` go in that header."""
    dressed = copy.copy(frame)
    dressed.parts = dict(frame.parts)
    dressed.part_rels = dict(frame.part_rels)
    dressed.doc_parts = list(frame.doc_parts)
    dressed.refs = list(frame.refs)
    dressed.styles = dict(frame.styles)
    dressed.page = dict(frame.page)
    kinds = {kind for kind, _, _ in frame.refs}
    if "header" in kinds:
        logo, slogan = None, ""
    for kind, xml in (("header", header_xml(header_text, "rIdLogo1", logo, slogan)),
                      ("footer", footer_xml(footer_left, page_words))):
        if kind in kinds:
            continue
        number = 1
        while "word/%s%d.xml" % (kind, number) in dressed.parts:
            number += 1
        name = "word/%s%d.xml" % (kind, number)
        dressed.parts[name] = (xml.encode("utf-8"), templates.PART_TYPES[kind])
        dressed.doc_parts.append((kind, name))
        dressed.refs.append((kind, "default", name))
        if kind == "header" and logo is not None:
            media = "word/media/logo.%s" % logo.extension
            dressed.parts[media] = (logo.data, logo.content_type)
            dressed.part_rels[name] = [("rIdLogo1", "image", media)]
    return dressed


# -- the body --------------------------------------------------------------------------

def _escape(value):
    return escape(xlsx.clean_text(value or ""))


def paragraph(text, style=None, italic=False, size=None, color=None, keep_next=False,
              page_break=False, before=None, after=None):
    ppr = ""
    if style:
        ppr += "<w:pStyle w:val=%s/>" % quoteattr(style)
    if keep_next:
        ppr += "<w:keepNext/>"
    if page_break:
        ppr += "<w:pageBreakBefore/>"
    if before is not None or after is not None:
        ppr += "<w:spacing%s%s/>" % (' w:before="%d"' % before if before is not None else "",
                                     ' w:after="%d"' % after if after is not None else "")
    rpr = ("<w:i/>" if italic else "") + ('<w:color w:val="%s"/>' % color if color else "") + (
        '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (size, size) if size else "")
    run = ('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (
        "<w:rPr>%s</w:rPr>" % rpr if rpr else "", _escape(text))) if text else ""
    return "<w:p>%s%s</w:p>" % ("<w:pPr>%s</w:pPr>" % ppr if ppr else "", run)


def note(text):
    return paragraph(text, italic=True, size=17, color=GREY, before=60, after=200)


def text_width(frame, landscape=False):
    """The width between the margins in twips."""
    page = frame.page
    width = max(page["w"], page["h"]) if landscape else page["w"]
    return max(2000, width - page["left"] - page["right"])


def table_font_size(ncols):
    """Half-points: smaller type for wider tables."""
    return 18 if ncols <= 6 else 16 if ncols <= 9 else 14


CELL_PAD = 200  # twips: the cell's left and right margins and a little air


def _char(size):
    """The width in twips of an average character at `size` half-points."""
    return size * 5.4


def _needs(header, rows, align, size):
    """(least, natural) width of each column in twips: the least keeps a number (a
    right-aligned cell) on one line and every word whole; the natural one fits the
    cells on a line, up to 40 characters."""
    char = _char(size)
    least, natural = [], []
    for col in range(len(header)):
        cells = [row[col] for row in rows if col < len(row) and row[col]]
        words = [len(word) for word in str(header[col]).split()] + [4]
        if align[col] == "right":
            words += [len(cell) for cell in cells]
        else:
            words += [len(word) for cell in cells for word in cell.split()]
        unbroken = max(words)
        least.append(int(unbroken * char) + CELL_PAD)
        natural.append(int(min(max(max([len(cell) for cell in cells] or [0]), unbroken), 40)
                           * char) + CELL_PAD)
    return least, natural


def fits(header, rows, align, total, size=None):
    """Whether a table's numbers and words fit across `total` twips unbroken."""
    ncols = len(header) or 1
    align = (list(align or []) + [None] * ncols)[:ncols]
    rows = [[str(cell if cell is not None else "") for cell in row] for row in rows]
    least, _ = _needs([str(cell or "") for cell in header], rows, align,
                      size or table_font_size(ncols))
    return sum(least) <= total


def _widths(header, rows, align, total, size):
    """Column widths filling `total`: every column its least width first, then the
    rest shared by how much more each one would like."""
    least, natural = _needs(header, rows, align, size)
    if sum(least) >= total:
        whole = sum(least) or 1
        return [max(300, total * width // whole) for width in least]
    if sum(natural) <= total:
        whole = sum(natural) or 1
        return [total * width // whole for width in natural]
    room = total - sum(least)
    wish = sum(n - m for n, m in zip(natural, least)) or 1
    return [m + room * (n - m) // wish for n, m in zip(natural, least)]


def _cell(text, width, align, size, bold=False, header=False, themed=False):
    tcpr = '<w:tcW w:w="%d" w:type="dxa"/>' % width
    if header:
        fill = ('<w:shd w:val="clear" w:color="auto" w:fill="%s"%s/>' % (
            HEADER_FILL, ' w:themeFill="accent1" w:themeFillTint="33"' if themed else ""))
        tcpr += ('<w:tcBorders><w:bottom w:val="single" w:sz="8" w:space="0" w:color="%s"/>'
                 '</w:tcBorders>%s<w:vAlign w:val="bottom"/>') % (RULE, fill)
    ppr = '<w:pPr><w:spacing w:before="20" w:after="20" w:line="240" w:lineRule="auto"/>%s' \
          '</w:pPr>' % ('<w:jc w:val="%s"/>' % align if align else "")
    rpr = '%s<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % ("<w:b/>" if bold else "", size, size)
    run = ('<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (
        rpr, _escape(text))) if text else ""
    return "<w:tc><w:tcPr>%s</w:tcPr><w:p>%s%s</w:p></w:tc>" % (tcpr, ppr, run)


def table(header, rows, align, total, themed=False, size=None):
    """A report table (w:tbl) of display strings: light rules, the header row shaded,
    bold and repeated on every page, rows never split; columns sized by their text."""
    header = [str(cell if cell is not None else "") for cell in header]
    ncols = len(header) or 1
    rows = [[str(cell if cell is not None else "") for cell in row][:ncols] +
            [""] * (ncols - len(row)) for row in rows]
    align = (list(align or []) + [None] * ncols)[:ncols]
    size = size or table_font_size(ncols)
    widths = _widths(header, rows, align, total, size)
    borders = ('<w:top w:val="single" w:sz="8" w:space="0" w:color="%s"/>'
               '<w:bottom w:val="single" w:sz="8" w:space="0" w:color="%s"/>'
               '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="%s"/>') % (
        RULE, RULE, LINE)
    parts = ['<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>%s</w:tblBorders>'
             '<w:tblLayout w:type="autofit"/><w:tblCellMar><w:top w:w="23" w:type="dxa"/>'
             '<w:left w:w="85" w:type="dxa"/><w:bottom w:w="23" w:type="dxa"/>'
             '<w:right w:w="85" w:type="dxa"/></w:tblCellMar><w:tblLook w:val="0020" '
             'w:firstRow="1" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="1" '
             'w:noVBand="1"/></w:tblPr><w:tblGrid>%s</w:tblGrid>' % (
                 borders, "".join('<w:gridCol w:w="%d"/>' % width for width in widths))]
    parts.append('<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>%s</w:tr>' % "".join(
        _cell(text, widths[c], align[c], size, bold=True, header=True, themed=themed)
        for c, text in enumerate(header)))
    for row in rows:
        parts.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>%s</w:tr>' % "".join(
            _cell(text, widths[c], align[c], size) for c, text in enumerate(row)))
    parts.append("</w:tbl>")
    return "".join(parts)


def body(blocks, frame):
    """The body XML and the last section's sectPr of [(xml, landscape, on_new_page)]
    blocks: a new section wherever the orientation changes. `on_new_page` is the
    block's XML when it starts a page anyway (at the start or right after a section
    break), given for a block that begins with a page break; else None."""
    out, current, index, fresh = [], None, 0, True
    for xml, landscape, on_new_page in blocks:
        if current is not None and landscape != current:
            out.append("<w:p><w:pPr>%s</w:pPr></w:p>" % frame.sect_pr(
                landscape=current, title_page=None if index == 0 else False))
            index += 1
            fresh = True
        if fresh and on_new_page is not None:
            xml = on_new_page
        if xml:
            fresh = False
        current = landscape
        out.append(xml)
    last = frame.sect_pr(landscape=bool(current), title_page=None if index == 0 else False)
    return "".join(out), last
