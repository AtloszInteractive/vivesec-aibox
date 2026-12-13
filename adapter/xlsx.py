"""A minimal XLSX (SpreadsheetML) writer: PURE STDLIB, zip + XML, like docgen's DOCX.

Enough for a data table: several sheets, a bold header row frozen at the top
with an auto filter, column widths, text and number cells; optionally a report
look (a shaded header, titles, wrapped and merged cells, print setup). Text goes into
inline-string cells, so a value that starts with "=" stays text and is never
evaluated as a formula. Characters XML 1.0 cannot carry are dropped; a cell is
cut at Excel's 32 767-character limit.
"""
import io
import math
import re
import time
import zipfile
from xml.sax.saxutils import escape

CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_CELL = 32767
MAX_SHEET_NAME = 31
_BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
_BAD_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

_FIRST_CUSTOM_FORMAT = 164
_FORMAT_CODE = re.compile(r"^[#0.,%;\-\[\]A-Za-z ]{1,40}$")
LOOK_ACCENT = "1F3864"
LOOK_FILL = "D9E2F3"
LOOK_RULE = "8EAADB"
LOOK_HEADER_WIDTH = 24      # a longer header wraps in a look sheet
ROW_HEIGHT = 15
_LOOK_KEYS = ("look", "row_styles", "cells")


_COLOR = re.compile(r"^[0-9A-Fa-f]{6}$")
_FONT_NAME = re.compile(r"^[^\x00-\x1f<>&\"']{1,60}$")


def _brand(brand):
    """(accent, fill, rule, font) of an organisation's look ({accent, fill, rule, font}
    from its Word frame); what is missing or not valid keeps the built-in look."""
    brand = brand or {}
    pick = lambda key, default: (brand[key].upper() if isinstance(  # noqa: E731
        brand.get(key), str) and _COLOR.match(brand[key]) else default)
    font = brand.get("font")
    return (pick("accent", LOOK_ACCENT), pick("fill", LOOK_FILL), pick("rule", LOOK_RULE),
            font.strip() if isinstance(font, str) and _FONT_NAME.match(font.strip())
            else "Calibri")


def _styles(codes, look=False, brand=None):
    """The stylesheet: xf 0 normal, xf 1 the bold header, xf 2+i number format codes[i];
    with `look` then the shaded header, the title, the bold label and the wrapped text
    (see _look_xfs); `brand` the organisation's colours and font for them."""
    accent, fill, rule, font = _brand(brand)
    name = escape(font, {'"': "&quot;"})
    numfmts = "".join('<numFmt numFmtId="%d" formatCode="%s"/>' % (
        _FIRST_CUSTOM_FORMAT + i, escape(code, {'"': "&quot;"})) for i, code in enumerate(codes))
    xfs = "".join('<xf numFmtId="%d" fontId="0" fillId="0" borderId="0" xfId="0" '
                  'applyNumberFormat="1"/>' % (_FIRST_CUSTOM_FORMAT + i)
                  for i in range(len(codes)))
    fonts = ('<font><sz val="11"/><name val="%s"/></font>'
             '<font><b/><sz val="11"/><name val="%s"/></font>') % (name, name)
    fills = '<fill><patternFill patternType="none"/></fill><fill><patternFill ' \
            'patternType="gray125"/></fill>'
    borders = '<border><left/><right/><top/><bottom/><diagonal/></border>'
    extra = 0
    if look:
        fonts += '<font><b/><sz val="18"/><color rgb="FF%s"/><name val="%s"/></font>' % (
            accent, name)
        fills += '<fill><patternFill patternType="solid"><fgColor rgb="FF%s"/><bgColor ' \
                 'indexed="64"/></patternFill></fill>' % fill
        borders += '<border><left/><right/><top/><bottom style="thin"><color rgb="FF%s"/>' \
                   '</bottom><diagonal/></border>' % rule
        xfs += ('<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" '
                'applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" '
                'wrapText="1"/></xf>'
                '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
                '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" '
                'applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
                '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" '
                'applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>')
        extra = 4
    count = lambda part, tag: part.count("<%s>" % tag) + part.count("<%s " % tag)  # noqa: E731
    return (_HEAD + '<styleSheet xmlns="%s">%s'
            '<fonts count="%d">%s</fonts>'
            '<fills count="%d">%s</fills>'
            '<borders count="%d">%s</borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
            '</cellStyleXfs>'
            '<cellXfs count="%d"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>%s'
            '</cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            '</styleSheet>') % (
        _NS, '<numFmts count="%d">%s</numFmts>' % (len(codes), numfmts) if codes else "",
        count(fonts, "font"), fonts, count(fills, "fill"), fills, count(borders, "border"),
        borders, 2 + len(codes) + extra, xfs)


def _look_xfs(codes):
    """The xf ids of the look's styles (after the number formats)."""
    base = 2 + len(codes)
    return {"head": base, "title": base + 1, "label": base + 2, "wrap": base + 3}


def column_letter(index):
    """0 -> A, 25 -> Z, 26 -> AA."""
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def clean_text(value):
    text = _BAD_XML_CHARS.sub("", str(value))
    return text[:MAX_CELL]


_TRAILING_NOTE = re.compile(r"\s*\([^()]*\)\s*$")
_CUT_END = " ,;:.-\u2013\u2014(&+/"
ELLIPSIS = "\u2026"


def short_name(name, limit=MAX_SHEET_NAME):
    """`name` within `limit` characters, cut where it reads well (50/3, AI3): a trailing
    note in brackets goes first ("Piros szintű eltérések (partneri engedély szükséges)"
    -> "Piros szintű eltérések"); otherwise the name is cut at a word boundary, without a
    dangling short word or punctuation, and ends with an ellipsis. A first word longer
    than the limit is cut inside."""
    name = " ".join(str(name or "").split())
    if len(name) <= limit:
        return name
    bare = _TRAILING_NOTE.sub("", name)
    if bare and bare != name and len(bare) <= limit:
        return bare
    room = limit - len(ELLIPSIS)
    words = name[:room + 1].split(" ")
    if len(words) > 1:
        words = words[:-1]      # the last one is cut, or the room ends before it
        while len(words) > 1 and len(words[-1].strip(_CUT_END)) <= 3 and \
                not any(ch.isdigit() for ch in words[-1]):
            words = words[:-1]
        kept = " ".join(words).rstrip(_CUT_END)
    else:
        kept = name[:room].rstrip(_CUT_END)
    return (kept or name[:room]) + ELLIPSIS


def sheet_names(names):
    """Valid, unique sheet names in order (Excel: at most 31 characters, none of
    []:*?/\\, no apostrophe at either end, unique regardless of case). A longer name is
    shortened where it reads well (short_name)."""
    out, seen = [], set()
    for i, name in enumerate(names, 1):
        full = _BAD_SHEET_CHARS.sub("_", clean_text(name or "")).strip().strip("'").strip()
        base = short_name(full).strip("'").strip() or "Sheet%d" % i
        candidate, n = base, 2
        while candidate.casefold() in seen or candidate.casefold() == "history":
            suffix = " (%d)" % n
            candidate = short_name(full or base, MAX_SHEET_NAME - len(suffix)) + suffix
            n += 1
        seen.add(candidate.casefold())
        out.append(candidate)
    return out


def _cell(ref, value, style, number_style=0, xf=0):
    """`style` true: the bold header; `number_style` the xf of a number cell; `xf` the
    look's style of the cell (a number keeps its format unless it is in a header)."""
    attr = ' s="1"' if style else ""
    if xf:
        attr = ' s="%d"' % xf
    if isinstance(value, bool) or (isinstance(value, float) and not math.isfinite(value)):
        value = str(value)
    if isinstance(value, (int, float)):
        if not style and number_style:
            attr = ' s="%d"' % number_style
        return '<c r="%s"%s><v>%s</v></c>' % (ref, attr, repr(value) if isinstance(
            value, float) else value)
    return '<c r="%s"%s t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (
        ref, attr, escape(clean_text(value)))


def _shown_len(value, code):
    """About how many characters a cell shows under its number format."""
    if code and isinstance(value, (int, float)) and not isinstance(value, bool) and \
            math.isfinite(value):
        decimals = len(code.split(".", 1)[1].rstrip("%")) if "." in code else 0
        number = value * 100 if code.endswith("%") else value
        return len("{:,.{d}f}".format(number, d=decimals)) + code.endswith("%")
    return len(str(value))


def _width(sheet, col, rows):
    widths = sheet.get("widths") or []
    if col < len(widths) and widths[col]:
        return widths[col]
    if not sheet.get("look"):
        longest = max((len(str(r[col])) for r in rows if col < len(r) and r[col] is not None),
                      default=8)
        return max(8, min(longest + 2, 60))
    header = bool(sheet.get("header", True)) and bool(rows)
    formats = sheet.get("formats") or []
    code = formats[col] if col < len(formats) and isinstance(formats[col], str) else None
    body = rows[1:] if header else rows
    longest = max((_shown_len(r[col], code) for r in body
                   if col < len(r) and r[col] is not None), default=0)
    if header and col < len(rows[0]) and rows[0][col] is not None:
        title = str(rows[0][col])
        longest = max(longest, min(len(title), LOOK_HEADER_WIDTH),
                      max((len(word) for word in title.split()), default=0))
    return max(8, min(longest + 2, 60))


def _header_height(sheet, rows, widths):
    """A wrapped look header's height in points (Excel does not size it on opening)."""
    lines = 1
    for col, title in enumerate(rows[0]):
        if title is not None and col < len(widths):
            lines = max(lines, -(-len(str(title)) // max(1, int(widths[col]) - 1)))
    return ROW_HEIGHT * min(lines, 4) + 3


def format_codes(sheets):
    """The distinct, valid number format codes the sheets ask for, in order."""
    codes = []
    for sheet in sheets:
        for code in sheet.get("formats") or []:
            if isinstance(code, str) and _FORMAT_CODE.match(code) and code not in codes:
                codes.append(code)
    return codes


def _header_row(sheet, rows):
    """The 1-based row of a sheet's header: row 1, or `header_row` when a band (logo, title)
    sits above the table."""
    if not (bool(sheet.get("header", True)) and rows):
        return 0
    try:
        return min(max(int(sheet.get("header_row") or 1), 1), len(rows))
    except (TypeError, ValueError):
        return 1


def _sheet_xml(sheet, codes=(), look=None, drawing=False):
    """`look` holds the xf ids of the look's styles when the workbook has them;
    `drawing`: the sheet carries the logo (relationship rId1)."""
    rows = [list(r) for r in sheet.get("rows") or []]
    formats = [2 + codes.index(code) if code in codes else 0
               for code in sheet.get("formats") or []]
    hr = _header_row(sheet, rows)
    header = bool(hr)
    ncols = max((len(r) for r in rows), default=1) or 1
    last = "%s%d" % (column_letter(ncols - 1), max(len(rows), 1))
    look = look or {}
    styled = bool(look) and sheet.get("look")
    row_styles = {int(r): look.get(name) for r, name in (sheet.get("row_styles") or {}).items()
                  if look.get(name)}
    cell_styles = {ref: look.get(name) for ref, name in (sheet.get("cells") or {}).items()
                   if look.get(name)}
    heights = {int(r): float(h) for r, h in (sheet.get("heights") or {}).items()}
    table = rows[hr - 1:] if header else rows
    widths = [_width(sheet, c, table) for c in range(ncols)]
    if styled and header and hr not in heights:
        heights[hr] = _header_height(sheet, table, widths)
    setup = sheet.get("print") or {}
    parts = [_HEAD, '<worksheet xmlns="%s" xmlns:r="%s">' % (_NS, _NS_R)]
    tab = sheet.get("tab")
    tab = tab.upper() if isinstance(tab, str) and _COLOR.match(tab) else None
    if tab or setup.get("fit_width"):
        parts.append('<sheetPr>%s%s</sheetPr>' % (
            '<tabColor rgb="FF%s"/>' % tab if tab else "",
            '<pageSetUpPr fitToPage="1"/>' if setup.get("fit_width") else ""))
    parts += ['<dimension ref="A1:%s"/>' % last, '<sheetViews><sheetView%s workbookViewId="0">'
              % (' showGridLines="0"' if sheet.get("gridlines") is False else "")]
    if header:
        parts.append('<pane ySplit="%d" topLeftCell="A%d" activePane="bottomLeft" '
                     'state="frozen"/><selection pane="bottomLeft"/>' % (hr, hr + 1))
    parts.append('</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>')
    parts += ['<col min="%d" max="%d" width="%s" customWidth="1"/>'
              % (c + 1, c + 1, widths[c]) for c in range(ncols)]
    parts.append("</cols><sheetData>")
    for r, row in enumerate(rows, 1):
        head = header and r == hr
        xf = (look["head"] if styled and head else 0) or row_styles.get(r, 0)
        cells = "".join(_cell(ref, v, head, formats[c] if c < len(formats) else 0,
                              cell_styles.get(ref) or xf)
                        for ref, c, v in (("%s%d" % (column_letter(c), r), c, v)
                                          for c, v in enumerate(row))
                        if v is not None and v != "")
        height = (' ht="%s" customHeight="1"' % heights[r]) if r in heights else ""
        parts.append('<row r="%d"%s>%s</row>' % (r, height, cells))
    parts.append("</sheetData>")
    filter_ref = "A%d:%s" % (hr, last) if header and sheet.get("filter", True) else None
    if filter_ref:
        parts.append('<autoFilter ref="%s"/>' % filter_ref)
    merges = [ref for ref in sheet.get("merges") or []
              if re.match(r"^[A-Z]{1,3}\d+:[A-Z]{1,3}\d+$", str(ref))]
    if merges:
        parts.append('<mergeCells count="%d">%s</mergeCells>' % (
            len(merges), "".join('<mergeCell ref="%s"/>' % ref for ref in merges)))
    if setup:
        parts.append('<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" '
                     'footer="0.3"/><pageSetup paperSize="9" orientation="%s"%s/>' % (
                         "landscape" if setup.get("landscape") else "portrait",
                         ' fitToWidth="1" fitToHeight="0"' if setup.get("fit_width") else ""))
    if drawing:
        parts.append('<drawing r:id="rId1"/>')
    parts.append("</worksheet>")
    return "".join(parts), filter_ref


def _quote_sheet(name):
    return "'%s'" % name.replace("'", "''")


LOGO_BOX = (int(4.5 * 360000), int(1.3 * 360000))     # EMU: at most 4.5 cm wide, 1.3 cm high
LOGO_ROW_HEIGHT = 42
_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_DRAWING_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _drawing_xml(logo, row):
    """The drawing of a sheet: the logo at the left of its 1-based `row`, in LOGO_BOX."""
    cx, cy = logo.fit(*LOGO_BOX)
    return (_HEAD + '<xdr:wsDr xmlns:xdr="%s" xmlns:a="%s"><xdr:oneCellAnchor><xdr:from>'
            '<xdr:col>0</xdr:col><xdr:colOff>38100</xdr:colOff><xdr:row>%d</xdr:row>'
            '<xdr:rowOff>38100</xdr:rowOff></xdr:from><xdr:ext cx="%d" cy="%d"/><xdr:pic>'
            '<xdr:nvPicPr><xdr:cNvPr id="2" name="Logo"/><xdr:cNvPicPr><a:picLocks '
            'noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr><xdr:blipFill><a:blip '
            'xmlns:r="%s" r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>'
            '<xdr:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:pic>'
            '<xdr:clientData/></xdr:oneCellAnchor></xdr:wsDr>') % (
        _XDR, _DRAWING_A, row - 1, cx, cy, _NS_R, cx, cy)


def with_band(sheet, title, logo=None, slogan=""):
    """A copy of a table `sheet` with a band above its header: a row for the logo (when
    given), the title, the `slogan` (when given) and an empty row; `header_row` then names
    the header. For a sheet without row styles, heights or merges of its own (they would
    not move)."""
    title_row = 2 if logo is not None else 1
    band = ([[]] if logo is not None else []) + [[title]] + ([[slogan]] if slogan else []) + [[]]
    out = dict(sheet, rows=band + [list(r) for r in sheet.get("rows") or []],
               header_row=len(band) + 1, look=True,
               row_styles={title_row: "title"},
               heights={title_row: 30})
    if logo is not None:
        out["heights"][1] = LOGO_ROW_HEIGHT
        out["logo"] = True
    return out


def workbook(sheets, title="", creator="ViVeSec AI", now=None, logo=None, brand=None):
    """[{name, rows: [[cell]], header=True, filter=True, widths=[...], formats=[...]}]
    -> .xlsx bytes. A cell is str, int, float or None (empty). `formats` gives an
    Excel number format code per column ("#,##0.00", "0.0%"; None for none); it
    applies to the number cells below the header.

    Optional look keys of a sheet (a workbook without them is written as before):
    look (a shaded, wrapped header row sized to fit, widths from the formatted
    numbers, the header repeated on printed pages), row_styles {row: style} and
    cells {"B4": style} with the styles "head", "title", "label" (bold, wrapped)
    and "wrap"; heights {row: points}, merges ["B4:E4"], gridlines False,
    print {"landscape", "fit_width"}, header_row (the header's row when a band sits
    above it, see with_band), tab (the tab colour, RRGGBB) and logo (the sheet carries
    `logo`, a company_logo.Logo, at the top left of its first row). `brand`
    {accent, fill, rule, font}: the organisation's colours and font for the look."""
    sheets = list(sheets) or [{"name": "Sheet1", "rows": []}]
    names = sheet_names([s.get("name") for s in sheets])
    codes = format_codes(sheets)
    look = _look_xfs(codes) if any(s.get(key) for s in sheets for key in _LOOK_KEYS) else None
    pictured = [i for i, s in enumerate(sheets, 1) if logo is not None and s.get("logo")]
    built = [_sheet_xml(s, codes, look, drawing=i in pictured)
             for i, s in enumerate(sheets, 1)]
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    defined = "".join(
        '<definedName name="_xlnm._FilterDatabase" localSheetId="%d" hidden="1">%s!%s'
        '</definedName>' % (i, escape(_quote_sheet(names[i])),
                           ":".join("$%s$%s" % re.match(r"([A-Z]+)(\d+)", end).groups()
                                    for end in ref.split(":")))
        for i, (_, ref) in enumerate(built) if ref)
    defined += "".join(
        '<definedName name="_xlnm.Print_Titles" localSheetId="%d">%s!$%d:$%d</definedName>' % (
            i, escape(_quote_sheet(names[i])), _header_row(sheet, sheet["rows"]),
            _header_row(sheet, sheet["rows"]))
        for i, sheet in enumerate(sheets)
        if sheet.get("look") and sheet.get("header", True) and sheet.get("rows"))
    book = (_HEAD + '<workbook xmlns="%s" xmlns:r="%s"><bookViews><workbookView/></bookViews>'
            '<sheets>%s</sheets>%s</workbook>') % (
        _NS, _NS_R,
        "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n, {'"': "&quot;"}),
                                                                  i, i)
                for i, n in enumerate(names, 1)),
        "<definedNames>%s</definedNames>" % defined if defined else "")
    book_rels = (_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                 '2006/relationships">%s<Relationship Id="rId%d" Type="%sstyles" '
                 'Target="styles.xml"/></Relationships>') % (
        "".join('<Relationship Id="rId%d" Type="%sworksheet" Target="worksheets/sheet%d.xml"/>'
                % (i, _REL, i) for i in range(1, len(names) + 1)), len(names) + 1, _REL)
    types = (_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
             'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
             '%s<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
             'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>%s'
             '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
             'officedocument.spreadsheetml.styles+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-'
             'package.core-properties+xml"/>'
             '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-'
             'officedocument.extended-properties+xml"/></Types>') % (
        '<Default Extension="%s" ContentType="%s"/>' % (logo.extension, logo.content_type)
        if pictured else "",
        "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.'
                'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % i
                for i in range(1, len(names) + 1)) +
        "".join('<Override PartName="/xl/drawings/drawing%d.xml" ContentType="application/vnd.'
                'openxmlformats-officedocument.drawing+xml"/>' % i for i in pictured))
    root_rels = (_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                 'relationships"><Relationship Id="rId1" Type="%sofficeDocument" '
                 'Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.'
                 'openxmlformats.org/package/2006/relationships/metadata/core-properties" '
                 'Target="docProps/core.xml"/><Relationship Id="rId3" Type="%sextended-'
                 'properties" Target="docProps/app.xml"/></Relationships>') % (_REL, _REL)
    core = (_HEAD + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
            'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
            '</cp:coreProperties>') % (escape(clean_text(title or "Workbook")),
                                       escape(clean_text(creator)), stamp)
    app = (_HEAD + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
           'extended-properties"><Application>ViVeSec AI Box</Application></Properties>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
        z.writestr("xl/workbook.xml", book)
        z.writestr("xl/_rels/workbook.xml.rels", book_rels)
        z.writestr("xl/styles.xml", _styles(codes, look=bool(look), brand=brand))
        for i, (xml, _) in enumerate(built, 1):
            z.writestr("xl/worksheets/sheet%d.xml" % i, xml)
        rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/' \
               'relationships"><Relationship Id="rId1" Type="%s%%s" Target="%%s"/>' \
               '</Relationships>' % _REL
        for i in pictured:
            z.writestr("xl/worksheets/_rels/sheet%d.xml.rels" % i,
                       _HEAD + rels % ("drawing", "../drawings/drawing%d.xml" % i))
            z.writestr("xl/drawings/drawing%d.xml" % i, _drawing_xml(logo, 1))
            z.writestr("xl/drawings/_rels/drawing%d.xml.rels" % i,
                       _HEAD + rels % ("image", "../media/logo.%s" % logo.extension))
        if pictured:
            z.writestr("xl/media/logo.%s" % logo.extension, logo.data)
    return buf.getvalue()
