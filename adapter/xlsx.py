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


def _styles(codes, look=False):
    """The stylesheet: xf 0 normal, xf 1 the bold header, xf 2+i number format codes[i];
    with `look` then the shaded header, the title, the bold label and the wrapped text
    (see _look_xfs)."""
    numfmts = "".join('<numFmt numFmtId="%d" formatCode="%s"/>' % (
        _FIRST_CUSTOM_FORMAT + i, escape(code, {'"': "&quot;"})) for i, code in enumerate(codes))
    xfs = "".join('<xf numFmtId="%d" fontId="0" fillId="0" borderId="0" xfId="0" '
                  'applyNumberFormat="1"/>' % (_FIRST_CUSTOM_FORMAT + i)
                  for i in range(len(codes)))
    fonts = ('<font><sz val="11"/><name val="Calibri"/></font>'
             '<font><b/><sz val="11"/><name val="Calibri"/></font>')
    fills = '<fill><patternFill patternType="none"/></fill><fill><patternFill ' \
            'patternType="gray125"/></fill>'
    borders = '<border><left/><right/><top/><bottom/><diagonal/></border>'
    extra = 0
    if look:
        fonts += '<font><b/><sz val="18"/><color rgb="FF%s"/><name val="Calibri"/></font>' % (
            LOOK_ACCENT)
        fills += '<fill><patternFill patternType="solid"><fgColor rgb="FF%s"/><bgColor ' \
                 'indexed="64"/></patternFill></fill>' % LOOK_FILL
        borders += '<border><left/><right/><top/><bottom style="thin"><color rgb="FF%s"/>' \
                   '</bottom><diagonal/></border>' % LOOK_RULE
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


def sheet_names(names):
    """Valid, unique sheet names in order (Excel: at most 31 characters, none of
    []:*?/\\, no apostrophe at either end, unique regardless of case)."""
    out, seen = [], set()
    for i, name in enumerate(names, 1):
        base = _BAD_SHEET_CHARS.sub("_", clean_text(name or "")).strip().strip("'").strip()
        base = base[:MAX_SHEET_NAME] or "Sheet%d" % i
        candidate, n = base, 2
        while candidate.casefold() in seen or candidate.casefold() == "history":
            suffix = " (%d)" % n
            candidate = base[:MAX_SHEET_NAME - len(suffix)] + suffix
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


def _sheet_xml(sheet, codes=(), look=None):
    """`look` holds the xf ids of the look's styles when the workbook has them."""
    rows = [list(r) for r in sheet.get("rows") or []]
    formats = [2 + codes.index(code) if code in codes else 0
               for code in sheet.get("formats") or []]
    header = bool(sheet.get("header", True)) and bool(rows)
    ncols = max((len(r) for r in rows), default=1) or 1
    last = "%s%d" % (column_letter(ncols - 1), max(len(rows), 1))
    look = look or {}
    styled = bool(look) and sheet.get("look")
    row_styles = {int(r): look.get(name) for r, name in (sheet.get("row_styles") or {}).items()
                  if look.get(name)}
    cell_styles = {ref: look.get(name) for ref, name in (sheet.get("cells") or {}).items()
                   if look.get(name)}
    heights = {int(r): float(h) for r, h in (sheet.get("heights") or {}).items()}
    widths = [_width(sheet, c, rows) for c in range(ncols)]
    if styled and header and 1 not in heights:
        heights[1] = _header_height(sheet, rows, widths)
    setup = sheet.get("print") or {}
    parts = [_HEAD, '<worksheet xmlns="%s" xmlns:r="%s">' % (_NS, _NS_R)]
    if setup.get("fit_width"):
        parts.append('<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>')
    parts += ['<dimension ref="A1:%s"/>' % last, '<sheetViews><sheetView%s workbookViewId="0">'
              % (' showGridLines="0"' if sheet.get("gridlines") is False else "")]
    if header:
        parts.append('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
                     'state="frozen"/><selection pane="bottomLeft"/>')
    parts.append('</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>')
    parts += ['<col min="%d" max="%d" width="%s" customWidth="1"/>'
              % (c + 1, c + 1, widths[c]) for c in range(ncols)]
    parts.append("</cols><sheetData>")
    for r, row in enumerate(rows, 1):
        head = header and r == 1
        xf = (look["head"] if styled and head else 0) or row_styles.get(r, 0)
        cells = "".join(_cell(ref, v, head, formats[c] if c < len(formats) else 0,
                              cell_styles.get(ref) or xf)
                        for ref, c, v in (("%s%d" % (column_letter(c), r), c, v)
                                          for c, v in enumerate(row))
                        if v is not None and v != "")
        height = (' ht="%s" customHeight="1"' % heights[r]) if r in heights else ""
        parts.append('<row r="%d"%s>%s</row>' % (r, height, cells))
    parts.append("</sheetData>")
    if header and sheet.get("filter", True):
        parts.append('<autoFilter ref="A1:%s"/>' % last)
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
    parts.append("</worksheet>")
    return "".join(parts), (last if header and sheet.get("filter", True) else None)


def _quote_sheet(name):
    return "'%s'" % name.replace("'", "''")


def workbook(sheets, title="", creator="ViVeSec AI", now=None):
    """[{name, rows: [[cell]], header=True, filter=True, widths=[...], formats=[...]}]
    -> .xlsx bytes. A cell is str, int, float or None (empty). `formats` gives an
    Excel number format code per column ("#,##0.00", "0.0%"; None for none); it
    applies to the number cells below the header.

    Optional look keys of a sheet (a workbook without them is written as before):
    look (a shaded, wrapped header row sized to fit, widths from the formatted
    numbers, the header repeated on printed pages), row_styles {row: style} and
    cells {"B4": style} with the styles "head", "title", "label" (bold, wrapped)
    and "wrap"; heights {row: points}, merges ["B4:E4"], gridlines False and
    print {"landscape", "fit_width"}."""
    sheets = list(sheets) or [{"name": "Sheet1", "rows": []}]
    names = sheet_names([s.get("name") for s in sheets])
    codes = format_codes(sheets)
    look = _look_xfs(codes) if any(s.get(key) for s in sheets for key in _LOOK_KEYS) else None
    built = [_sheet_xml(s, codes, look) for s in sheets]
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    defined = "".join(
        '<definedName name="_xlnm._FilterDatabase" localSheetId="%d" hidden="1">%s!$A$1:$%s'
        '</definedName>' % (i, escape(_quote_sheet(names[i])),
                           "$".join(re.match(r"([A-Z]+)(\d+)", ref).groups()))
        for i, (_, ref) in enumerate(built) if ref)
    defined += "".join(
        '<definedName name="_xlnm.Print_Titles" localSheetId="%d">%s!$1:$1</definedName>' % (
            i, escape(_quote_sheet(names[i])))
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
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
             'officedocument.spreadsheetml.sheet.main+xml"/>%s'
             '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
             'officedocument.spreadsheetml.styles+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-'
             'package.core-properties+xml"/>'
             '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-'
             'officedocument.extended-properties+xml"/></Types>') % "".join(
        '<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % i
        for i in range(1, len(names) + 1))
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
        z.writestr("xl/styles.xml", _styles(codes, look=bool(look)))
        for i, (xml, _) in enumerate(built, 1):
            z.writestr("xl/worksheets/sheet%d.xml" % i, xml)
    return buf.getvalue()
