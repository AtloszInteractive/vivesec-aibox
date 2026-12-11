"""Synthetic template test set (E32, S0): a made-up company's filled samples,
their new-period data and the expected outputs, for the template filling of
the office agent (R-M2, R-Kö5, R-M1).

    python template_set.py generate [--out DIR]       the set (default template_out/)
    python template_set.py selfcheck [--out DIR]      generate, then score every
                                                      etalon against its sample
    python template_score.py --case DIR/<case> --output <file>   score a result

The company and every figure are invented; the files are written by this
script (stdlib, deterministic: the same bytes every run), never kept in the
repository. Each case folder holds

    minta/     the sample of the previous period (or the company template)
    adat/      the new period's data and notes
    etalon/    the expected output
    case.json  the prompt, the sample and data files, and what the scorer looks
               for: constants kept verbatim, old values that must not leak,
               new values, company facts, the key figures

and the set root company.json, the company profile facts (keys as in
adapter/company_profile.py SCHEMA).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import random
import struct
import sys
import zipfile
import zlib
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "template_out")
SEED = 2026
STAMP = (2026, 12, 1, 0, 0, 0)

COMPANY = {
    "legal": {"name": "Északi Fény Logisztika Kft.", "short_name": "Északi Fény Kft.",
              "seat": "1139 Budapest, Példa utca 12.", "registry_number": "01-09-998877",
              "tax_number": "29876543-2-41", "representation": "Kovács Anna ügyvezető"},
    "contact": {"email": "info@eszakifeny.example", "phone": "+36 1 555 0100",
                "website": "https://eszakifeny.example"},
}
NAME = COMPANY["legal"]["name"]
# a deck's cover shows the profile's visible name: the short one (deck_outline.company_name)
SHORT_NAME = COMPANY["legal"]["short_name"]

OOXML = "application/vnd.openxmlformats-officedocument."
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
REL = R + "/"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
HU_MONTHS = ("január", "február", "március", "április", "május", "június", "július",
             "augusztus", "szeptember", "október", "november", "december")


# -- package writing ---------------------------------------------------------------------


def _zip(parts):
    """A zip with fixed timestamps, in the given order: the same bytes every run."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts:
            info = zipfile.ZipInfo(name, STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data.encode("utf-8") if isinstance(data, str) else data)
    return buf.getvalue()


def _types(overrides, defaults=()):
    items = (("rels", "application/vnd.openxmlformats-package.relationships+xml"),
             ("xml", "application/xml")) + tuple(defaults)
    return HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' \
        + "".join('<Default Extension="%s" ContentType="%s"/>' % d for d in items) \
        + "".join('<Override PartName="/%s" ContentType="%s"/>' % o for o in overrides) \
        + "</Types>"


def _rels(items):
    """[(id, kind, target)]"""
    return HEAD + '<Relationships xmlns="%s">%s</Relationships>' % (PKG, "".join(
        '<Relationship Id="%s" Type="%s" Target="%s"/>' % (
            rid, kind if "/" in kind else REL + kind, escape(target))
        for rid, kind, target in items))


def _root_rels(main):
    return _rels([("rId1", "officeDocument", main),
                  ("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/"
                   "metadata/core-properties", "docProps/core.xml"),
                  ("rId3", "extended-properties", "docProps/app.xml")])


def _core(title):
    return HEAD + ('<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
                   'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
                   'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/'
                   'XMLSchema-instance"><dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
                   '<dcterms:created xsi:type="dcterms:W3CDTF">2026-12-01T00:00:00Z'
                   '</dcterms:created></cp:coreProperties>') % (escape(title), escape(NAME))


APP = HEAD + ('<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
              'extended-properties"><Application>template_set.py</Application>'
              '<Company>%s</Company></Properties>') % escape(NAME)
COMMON_TYPES = (("docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
                ("docProps/app.xml", OOXML + "extended-properties+xml"))


def _png(width, height, rgb):
    """A plain one-colour PNG (the logo)."""
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(
            ">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                                                 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


LOGO = _png(32, 16, (0x1f, 0x4e, 0x79))


# -- Word --------------------------------------------------------------------------------


def _run(text, bold=False):
    return '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (
        "<w:rPr><w:b/></w:rPr>" if bold else "", escape(text))


def _para(text, style=None, bold=False):
    ppr = '<w:pPr><w:pStyle w:val="%s"/></w:pPr>' % style if style else ""
    return "<w:p>%s%s</w:p>" % (ppr, _run(text, bold) if text else "")


def _table(rows):
    grid = "".join('<w:gridCol w:w="%d"/>' % (9000 // len(rows[0])) for _ in rows[0])
    body = []
    for number, row in enumerate(rows):
        cells = "".join('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/></w:tcPr>%s</w:tc>' % (
            9000 // len(row), _para(str(cell), bold=number == 0)) for cell in row)
        body.append("<w:tr>%s</w:tr>" % cells)
    return ('<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="9000" w:type="dxa"/>'
            '</w:tblPr><w:tblGrid>%s</w:tblGrid>%s</w:tbl>') % (grid, "".join(body))


DOCX_STYLES = HEAD + (
    '<w:styles xmlns:w="%s"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" '
    'w:hAnsi="Calibri"/><w:sz w:val="22"/><w:lang w:val="hu-HU"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '</w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
    '<w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:outlineLvl w:val="0"/></w:pPr>'
    '<w:rPr><w:b/><w:color w:val="1F4E79"/><w:sz w:val="32"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
    '<w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:outlineLvl w:val="1"/></w:pPr>'
    '<w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/>'
    '<w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:style>'
    '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr>'
    '<w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="auto"/><w:left '
    'w:val="single" w:sz="4" w:space="0" w:color="auto"/><w:bottom w:val="single" w:sz="4" '
    'w:space="0" w:color="auto"/><w:right w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
    '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="auto"/><w:insideV w:val="single" '
    'w:sz="4" w:space="0" w:color="auto"/></w:tblBorders></w:tblPr></w:style></w:styles>') % W


def docx(blocks, title, footer):
    """A Word document of blocks: ("h1"|"h2"|"p"|"li", text) or ("table", rows)."""
    body = []
    for block in blocks:
        kind = block[0]
        if kind == "table":
            body.append(_table(block[1]))
        else:
            style = {"h1": "Heading1", "h2": "Heading2", "li": "ListBullet"}.get(kind)
            body.append(_para(block[1], style))
    document = HEAD + (
        '<w:document xmlns:w="%s" xmlns:r="%s"><w:body>%s<w:sectPr><w:footerReference '
        'w:type="default" r:id="rId3"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" '
        'w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" '
        'w:gutter="0"/></w:sectPr></w:body></w:document>') % (W, R, "".join(body))
    footer_xml = HEAD + (
        '<w:ftr xmlns:w="%s"><w:p>%s<w:r><w:t xml:space="preserve"> – </w:t></w:r>'
        '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>') % (
        W, _run(footer))
    settings = HEAD + '<w:settings xmlns:w="%s"><w:defaultTabStop w:val="708"/></w:settings>' % W
    wp = OOXML + "wordprocessingml."
    return _zip([
        ("[Content_Types].xml", _types(COMMON_TYPES + (
            ("word/document.xml", wp + "document.main+xml"), ("word/styles.xml", wp + "styles+xml"),
            ("word/settings.xml", wp + "settings+xml"), ("word/footer1.xml", wp + "footer+xml")))),
        ("_rels/.rels", _root_rels("word/document.xml")),
        ("docProps/core.xml", _core(title)), ("docProps/app.xml", APP),
        ("word/document.xml", document),
        ("word/_rels/document.xml.rels", _rels([("rId1", "styles", "styles.xml"),
                                                ("rId2", "settings", "settings.xml"),
                                                ("rId3", "footer", "footer1.xml")])),
        ("word/styles.xml", DOCX_STYLES), ("word/settings.xml", settings),
        ("word/footer1.xml", footer_xml)])


# -- Excel -------------------------------------------------------------------------------


class F:
    """A formula with its cached value."""

    def __init__(self, text, cached):
        self.text, self.cached = text, cached


def col_letter(index):
    out = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


def excel_serial(day):
    return (day - dt.date(1899, 12, 30)).days


XLSX_STYLES = HEAD + (
    '<styleSheet xmlns="%s"><numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
    '</numFmts><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/>'
    '<sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill '
    'patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="5"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
    '</cellStyles></styleSheet>') % S
STYLE = {"bold": 1, "int": 2, "pct": 3, "date": 4}


def _num(value):
    return repr(value) if isinstance(value, float) else str(value)


def xlsx(sheets, names=(), title=""):
    """sheets: [{"name", "widths": [..], "cells": {ref: value | F | (value, style)}}]."""
    strings, index = [], {}

    def shared(text):
        if text not in index:
            index[text] = len(strings)
            strings.append(text)
        return index[text]

    sheet_xml = []
    for sheet in sheets:
        rows = {}
        for ref, value in sheet["cells"].items():
            letters = ref.rstrip("0123456789")
            rows.setdefault(int(ref[len(letters):]), []).append((ref, letters, value))
        out = []
        for number in sorted(rows):
            cells = []
            for ref, letters, value in sorted(rows[number], key=lambda c: (len(c[1]), c[1])):
                style = 0
                if isinstance(value, tuple):
                    value, style = value[0], STYLE[value[1]]
                s = ' s="%d"' % style if style else ""
                if isinstance(value, F):
                    if isinstance(value.cached, str):
                        cells.append('<c r="%s"%s t="str"><f>%s</f><v>%s</v></c>' % (
                            ref, s, escape(value.text), escape(value.cached)))
                    else:
                        cells.append('<c r="%s"%s><f>%s</f><v>%s</v></c>' % (
                            ref, s, escape(value.text), _num(value.cached)))
                elif isinstance(value, str):
                    cells.append('<c r="%s"%s t="s"><v>%d</v></c>' % (ref, s, shared(value)))
                else:
                    cells.append('<c r="%s"%s><v>%s</v></c>' % (ref, s, _num(value)))
            out.append('<row r="%d">%s</row>' % (number, "".join(cells)))
        cols = "".join('<col min="%d" max="%d" width="%s" customWidth="1"/>' % (i, i, w)
                       for i, w in enumerate(sheet.get("widths") or (), 1))
        sheet_xml.append(HEAD + '<worksheet xmlns="%s" xmlns:r="%s">%s<sheetData>%s</sheetData>'
                         '</worksheet>' % (S, R, "<cols>%s</cols>" % cols if cols else "",
                                           "".join(out)))
    book = HEAD + ('<workbook xmlns="%s" xmlns:r="%s"><sheets>%s</sheets>%s'
                   '<calcPr calcId="191029"/></workbook>') % (
        S, R, "".join('<sheet name=%s sheetId="%d" r:id="rId%d"/>' % (quoteattr(s["name"]), i, i)
                      for i, s in enumerate(sheets, 1)),
        "<definedNames>%s</definedNames>" % "".join(
            '<definedName name=%s>%s</definedName>' % (quoteattr(n), escape(v))
            for n, v in names) if names else "")
    sst = HEAD + '<sst xmlns="%s" count="%d" uniqueCount="%d">%s</sst>' % (
        S, len(strings), len(strings), "".join('<si><t xml:space="preserve">%s</t></si>'
                                               % escape(t) for t in strings))
    sm = OOXML + "spreadsheetml."
    count = len(sheets)
    return _zip([
        ("[Content_Types].xml", _types(COMMON_TYPES + (
            ("xl/workbook.xml", sm + "sheet.main+xml"), ("xl/styles.xml", sm + "styles+xml"),
            ("xl/sharedStrings.xml", sm + "sharedStrings+xml")) + tuple(
            ("xl/worksheets/sheet%d.xml" % i, sm + "worksheet+xml") for i in range(1, count + 1)))),
        ("_rels/.rels", _root_rels("xl/workbook.xml")),
        ("docProps/core.xml", _core(title)), ("docProps/app.xml", APP),
        ("xl/workbook.xml", book),
        ("xl/_rels/workbook.xml.rels", _rels(
            [("rId%d" % i, "worksheet", "worksheets/sheet%d.xml" % i) for i in range(1, count + 1)]
            + [("rId%d" % (count + 1), "styles", "styles.xml"),
               ("rId%d" % (count + 2), "sharedStrings", "sharedStrings.xml")])),
        ("xl/styles.xml", XLSX_STYLES), ("xl/sharedStrings.xml", sst)]
        + [("xl/worksheets/sheet%d.xml" % i, xml) for i, xml in enumerate(sheet_xml, 1)])


# -- PowerPoint --------------------------------------------------------------------------

_SLIDE_W, _SLIDE_H = 12192000, 6858000
_P_NS = 'xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"' % (A, R, P)
THEME = HEAD + (
    '<a:theme xmlns:a="%s" name="Északi Fény"><a:themeElements><a:clrScheme name="Északi Fény">'
    '<a:dk1><a:srgbClr val="1A1A1A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
    '<a:dk2><a:srgbClr val="1F4E79"/></a:dk2><a:lt2><a:srgbClr val="EEF3F8"/></a:lt2>'
    '<a:accent1><a:srgbClr val="1F4E79"/></a:accent1><a:accent2><a:srgbClr val="F2A900"/>'
    '</a:accent2><a:accent3><a:srgbClr val="4E8542"/></a:accent3><a:accent4><a:srgbClr '
    'val="8C2D19"/></a:accent4><a:accent5><a:srgbClr val="5B9BD5"/></a:accent5><a:accent6>'
    '<a:srgbClr val="7F7F7F"/></a:accent6><a:hlink><a:srgbClr val="1F4E79"/></a:hlink>'
    '<a:folHlink><a:srgbClr val="5B9BD5"/></a:folHlink></a:clrScheme><a:fontScheme '
    'name="Északi Fény"><a:majorFont><a:latin typeface="Georgia"/><a:ea typeface=""/><a:cs '
    'typeface=""/></a:majorFont><a:minorFont><a:latin typeface="Verdana"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:minorFont></a:fontScheme><a:fmtScheme name="Északi Fény">'
    '<a:fillStyleLst>%s</a:fillStyleLst><a:lnStyleLst>%s</a:lnStyleLst><a:effectStyleLst>%s'
    '</a:effectStyleLst><a:bgFillStyleLst>%s</a:bgFillStyleLst></a:fmtScheme></a:themeElements>'
    '</a:theme>') % (A, '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3,
                     '<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
                     * 3, '<a:effectStyle><a:effectLst/></a:effectStyle>' * 3,
                     '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3)
# (layout file, type, name, placeholders [(type, idx, x, y, w, h)])
LAYOUTS = (
    ("slideLayout1.xml", "title", "Címdia", (("ctrTitle", None, 914400, 2130425, 10363200, 1470025),
                                             ("subTitle", 1, 1828800, 3886200, 8534400, 1752600))),
    ("slideLayout2.xml", "obj", "Cím és tartalom", (
        ("title", None, 609600, 274638, 10972800, 1143000),
        ("body", 1, 609600, 1600200, 10972800, 4525963))),
    ("slideLayout3.xml", "titleOnly", "Csak cím", (("title", None, 609600, 274638, 10972800,
                                                    1143000),)),
)
LAYOUT_OF = {"title": "slideLayout1.xml", "content": "slideLayout2.xml",
             "titleOnly": "slideLayout3.xml"}


def _sp(shape_id, ph, idx, xfrm=None, paragraphs=None):
    attrs = ' type="%s"' % ph + (' idx="%d"' % idx if idx is not None else "")
    geometry = ('<a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>' % xfrm
                if xfrm else "")
    text = "".join('<a:p><a:r><a:rPr lang="hu-HU"/><a:t>%s</a:t></a:r></a:p>' % escape(p)
                   for p in (paragraphs if paragraphs is not None else ()))
    body = '<p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody>' % (text or "<a:p/>")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s %d"/><p:cNvSpPr><a:spLocks '
            'noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph%s/></p:nvPr></p:nvSpPr><p:spPr>%s</p:spPr>%s'
            '</p:sp>') % (shape_id, ph, shape_id, attrs, geometry, body)


def _tree(shapes):
    return ('<p:cSld%%s><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/>'
            '<p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>%s</p:spTree></p:cSld>') % "".join(shapes)


def _master(layouts=LAYOUTS):
    logo = ('<p:pic><p:nvPicPr><p:cNvPr id="10" name="Logó"/><p:cNvPicPr><a:picLocks '
            'noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip '
            'r:embed="rId10"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm>'
            '<a:off x="10820400" y="6172200"/><a:ext cx="1066800" cy="533400"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
    tree = _tree([_sp(2, "title", None, (609600, 274638, 10972800, 1143000)),
                  _sp(3, "body", 1, (609600, 1600200, 10972800, 4525963)), logo]) % ""
    return HEAD + (
        '<p:sldMaster %s>%s<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
        'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
        'accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst>%s'
        '</p:sldLayoutIdLst><p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr sz="3600"><a:solidFill>'
        '<a:schemeClr val="tx2"/></a:solidFill><a:latin typeface="+mj-lt"/></a:defRPr></a:lvl1pPr>'
        '</p:titleStyle><p:bodyStyle><a:lvl1pPr><a:defRPr sz="2000"><a:latin typeface="+mn-lt"/>'
        '</a:defRPr></a:lvl1pPr></p:bodyStyle><p:otherStyle/></p:txStyles></p:sldMaster>') % (
        _P_NS, tree, "".join('<p:sldLayoutId id="%d" r:id="rId%d"/>' % (2147483649 + i, i + 1)
                             for i in range(len(layouts))))


def _layout(kind, name, placeholders):
    shapes = [_sp(i + 2, ph, idx, (x, y, w, h)) for i, (ph, idx, x, y, w, h)
              in enumerate(placeholders)]
    return HEAD + ('<p:sldLayout %s type="%s" preserve="1">%s<p:clrMapOvr><a:masterClrMapping/>'
                   '</p:clrMapOvr></p:sldLayout>') % (
        _P_NS, kind, _tree(shapes) % (" name=%s" % quoteattr(name)))


def _slide(slide):
    kind = slide["layout"]
    if kind == "title":
        shapes = [_sp(2, "ctrTitle", None, paragraphs=[slide["title"]]),
                  _sp(3, "subTitle", 1, paragraphs=slide.get("lines") or [])]
    elif kind == "titleOnly":
        shapes = [_sp(2, "title", None, paragraphs=[slide["title"]])]
    else:
        shapes = [_sp(2, "title", None, paragraphs=[slide["title"]])]
        if slide.get("lines"):
            shapes.append(_sp(3, "body", 1, paragraphs=slide["lines"]))
    table = slide.get("table")
    if table:
        cols = len(table[0])
        width = 10972800 // cols
        rows = "".join('<a:tr h="370840">%s</a:tr>' % "".join(
            '<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="hu-HU"%s/><a:t>%s'
            '</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>' % (' b="1"' if n == 0 else "",
                                                                escape(str(c))) for c in row)
            for n, row in enumerate(table))
        shapes.append(
            '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="Táblázat"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/>'
            '</p:nvGraphicFramePr><p:xfrm><a:off x="609600" y="1600200"/><a:ext cx="10972800" '
            'cy="%d"/></p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/'
            'drawingml/2006/table"><a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>%s'
            '</a:tblGrid>%s</a:tbl></a:graphicData></a:graphic></p:graphicFrame>' % (
                370840 * len(table), '<a:gridCol w="%d"/>' % width * cols, rows))
    return HEAD + '<p:sld %s>%s<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>' % (
        _P_NS, _tree(shapes) % "")


def pptx(slides, title, template=False, layouts=LAYOUTS):
    """A presentation (template=True: a .potx) on the company master; `layouts` (as
    LAYOUTS, the first three those slides take) its layouts."""
    pm = OOXML + "presentationml."
    main = pm + ("template" if template else "presentation") + ".main+xml"
    count = len(slides)
    pres_rels = [("rId1", "slideMaster", "slideMasters/slideMaster1.xml")]
    pres_rels += [("rId%d" % (i + 2), "slide", "slides/slide%d.xml" % (i + 1))
                  for i in range(count)]
    pres_rels += [("rId%d" % (count + 2), "theme", "theme/theme1.xml")]
    presentation = HEAD + (
        '<p:presentation %s saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId id="2147483648" '
        'r:id="rId1"/></p:sldMasterIdLst>%s<p:sldSz cx="%d" cy="%d"/><p:notesSz cx="6858000" '
        'cy="9144000"/></p:presentation>') % (
        _P_NS, "<p:sldIdLst>%s</p:sldIdLst>" % "".join(
            '<p:sldId id="%d" r:id="rId%d"/>' % (256 + i, i + 2) for i in range(count))
        if count else "", _SLIDE_W, _SLIDE_H)
    overrides = COMMON_TYPES + (
        ("ppt/presentation.xml", main),
        ("ppt/slideMasters/slideMaster1.xml", pm + "slideMaster+xml"),
        ("ppt/theme/theme1.xml", OOXML + "theme+xml")) + tuple(
        ("ppt/slideLayouts/%s" % name, pm + "slideLayout+xml")
        for name, _, _, _ in layouts) + tuple(
        ("ppt/slides/slide%d.xml" % (i + 1), pm + "slide+xml") for i in range(count))
    parts = [
        ("[Content_Types].xml", _types(overrides, (("png", "image/png"),))),
        ("_rels/.rels", _root_rels("ppt/presentation.xml")),
        ("docProps/core.xml", _core(title)), ("docProps/app.xml", APP),
        ("ppt/presentation.xml", presentation),
        ("ppt/_rels/presentation.xml.rels", _rels(pres_rels)),
        ("ppt/slideMasters/slideMaster1.xml", _master(layouts)),
        ("ppt/slideMasters/_rels/slideMaster1.xml.rels", _rels(
            [("rId%d" % (i + 1), "slideLayout", "../slideLayouts/%s" % name)
             for i, (name, _, _, _) in enumerate(layouts)]
            + [("rId9", "theme", "../theme/theme1.xml"), ("rId10", "image", "../media/logo.png")])),
        ("ppt/theme/theme1.xml", THEME), ("ppt/media/logo.png", LOGO)]
    for name, kind, label, placeholders in layouts:
        parts.append(("ppt/slideLayouts/%s" % name, _layout(kind, label, placeholders)))
        parts.append(("ppt/slideLayouts/_rels/%s.rels" % name, _rels(
            [("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")])))
    for i, slide in enumerate(slides, 1):
        parts.append(("ppt/slides/slide%d.xml" % i, _slide(slide)))
        parts.append(("ppt/slides/_rels/slide%d.xml.rels" % i, _rels(
            [("rId1", "slideLayout", "../slideLayouts/%s" % LAYOUT_OF[slide["layout"]])])))
    return _zip(parts)


# -- the cases ---------------------------------------------------------------------------


def hu_date(day):
    return "%d. %s %d." % (day.year, HU_MONTHS[day.month - 1], day.day)


def hu_int(value):
    return "{:,}".format(int(value)).replace(",", " ")


def hu_pct(value):
    return ("%.1f" % (value * 100)).replace(".", ",") + "%"


def _csv(header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _orders(rng, day, total, late, complaints, prefix):
    status = ["kiszallitva"] * (total - late - complaints) + ["kesik"] * late \
        + ["reklamacio"] * complaints
    rng.shuffle(status)
    customers = ("Alfa Bolt Kft.", "Béta Áruház Zrt.", "Gamma Pékség Bt.", "Delta Szerviz Kft.",
                 "Epszilon Market Kft.")
    drivers = ("Kiss Ádám", "Varga Bence", "Molnár Csaba", "Szabó Péter")
    rows = [("%s-%04d" % (prefix, n + 1), rng.choice(customers), s, rng.randint(40, 260),
             rng.choice(drivers)) for n, s in enumerate(status)]
    return rows, {"total": total, "delivered": total - late - complaints, "late": late,
                  "complaints": complaints, "rate": (total - late - complaints) / total,
                  # "Szállított tömeg": the weight of the delivered orders only
                  "weight": sum(r[3] for r in rows if r[2] == "kiszallitva"), "day": day}


FOOTER = "%s – belső használatra" % NAME


def daily_report(rng):
    old_day, new_day = dt.date(2026, 12, 2), dt.date(2026, 12, 3)
    _, old = _orders(rng, old_day, 142, 7, 2, "R1202")
    new_rows, new = _orders(rng, new_day, 156, 4, 3, "R1203")
    old_note = "Az M0-s lezárás miatt a déli járatok 40 percet késtek."
    new_note = ("A 2-es rámpán reggel 7 és 8 óra között karbantartás volt, a késések fele emiatt "
                "keletkezett. Holnaptól Szabó Péter is a déli járatot viszi.")
    constants = ["Telephely: Budapest, Raktár 3",
                 "Készítette: Műszaki osztály – Tóth Gergely műszakvezető", FOOTER]

    def report(m, note):
        return [("h1", "Napi üzemi jelentés"), ("p", "Dátum: %s" % hu_date(m["day"])),
                ("p", constants[0]), ("h2", "Fő mutatók"),
                ("table", [["Mutató", "Érték"], ["Összes rendelés", hu_int(m["total"])],
                           ["Kiszállítva", hu_int(m["delivered"])], ["Késésben", str(m["late"])],
                           ["Reklamáció", str(m["complaints"])],
                           ["Kiszállítási arány", hu_pct(m["rate"])],
                           ["Szállított tömeg", "%s kg" % hu_int(m["weight"])]]),
                ("h2", "Megjegyzés"), ("p", note), ("p", constants[1])]

    files = {
        "minta/Napi_jelentes_minta_2026-12-02.docx": docx(report(old, old_note),
                                                          "Napi üzemi jelentés", FOOTER),
        "adat/napi_rendelesek_2026-12-03.csv": _csv(
            ("rendeles_azonosito", "ugyfel", "statusz", "tomeg_kg", "sofor"), new_rows),
        "adat/jegyzet_2026-12-03.txt": (new_note + "\n").encode("utf-8"),
        "etalon/Napi_jelentes_2026-12-03.docx": docx(report(new, new_note),
                                                     "Napi üzemi jelentés", FOOTER),
    }
    case = {
        "title": "Napi jelentés (DOCX-minta + napi CSV + jegyzet)", "mode": "task",
        "format": "docx", "sample": "minta/Napi_jelentes_minta_2026-12-02.docx",
        "data": ["adat/napi_rendelesek_2026-12-03.csv", "adat/jegyzet_2026-12-03.txt"],
        "etalon": "etalon/Napi_jelentes_2026-12-03.docx",
        "prompt": "Készítsd el a 2026. december 3-i napi jelentést a minta szerint a napi "
                  "rendelésekből és a jegyzetből.",
        "constants": constants,
        "old_values": [hu_date(old_day), hu_int(old["total"]), hu_int(old["delivered"]),
                       hu_pct(old["rate"]), "%s kg" % hu_int(old["weight"]), "M0-s lezárás"],
        "new_values": [hu_date(new_day), hu_int(new["total"]), hu_int(new["delivered"]),
                       hu_pct(new["rate"]), "%s kg" % hu_int(new["weight"]), "rámpán"],
        "company": [],
        "kpis": {"total": new["total"], "delivered": new["delivered"], "late": new["late"],
                 "complaints": new["complaints"], "rate": round(new["rate"], 4),
                 "weight_kg": new["weight"]},
    }
    return files, case


def _week(rng, start, low, high):
    names = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
    rows = []
    for n in range(7):
        revenue = rng.randrange(low, high, 10)
        rows.append({"date": start + dt.timedelta(days=n), "day": names[n], "revenue": revenue,
                     "cost": int(revenue * rng.uniform(0.62, 0.81)) // 10 * 10,
                     "orders": rng.randint(90, 180)})
    return rows


def _weekly_book(week, rows, target=0.25, total_row=False):
    """The weekly workbook; `total_row`: an "Összesen" row below the days, which
    the summary reads (the variant whose rows move when the days differ)."""
    revenue = sum(r["revenue"] for r in rows)
    cost = sum(r["cost"] for r in rows)
    profit = revenue - cost
    margin = profit / revenue if revenue else 0
    last = len(rows) + 1
    data = {"A1": ("Dátum", "bold"), "B1": ("Nap", "bold"), "C1": ("Bevétel (Ft)", "bold"),
            "D1": ("Költség (Ft)", "bold"), "E1": ("Rendelések", "bold")}
    for i, r in enumerate(rows, 2):
        data.update({"A%d" % i: (excel_serial(r["date"]), "date"), "B%d" % i: r["day"],
                     "C%d" % i: (r["revenue"], "int"), "D%d" % i: (r["cost"], "int"),
                     "E%d" % i: r["orders"]})
    orders = sum(r["orders"] for r in rows)
    if total_row:
        total = last + 1
        data.update({"A%d" % total: ("Összesen", "bold"),
                     "C%d" % total: (F("SUM(C2:C%d)" % last, revenue), "int"),
                     "D%d" % total: (F("SUM(D2:D%d)" % last, cost), "int"),
                     "E%d" % total: F("SUM(E2:E%d)" % last, orders)})
        sums = ["'Napi adatok'!%s%d" % (col, total) for col in "CDE"]
    else:
        sums = ["SUM('Napi adatok'!%s2:%s%d)" % (col, col, last) for col in "CDE"]
    summary = {
        "A1": ("Heti pénzügyi jelentés – %s" % NAME, "bold"),
        "A2": "Hét:", "B2": F("Paraméterek!B1", week),
        "A4": ("Mutató", "bold"), "B4": ("Érték", "bold"),
        "A5": "Bevétel", "B5": (F(sums[0], revenue), "int"),
        "A6": "Költség", "B6": (F(sums[1], cost), "int"),
        "A7": "Eredmény", "B7": (F("B5-B6", profit), "int"),
        "A8": "Árrés", "B8": (F("IF(B5=0,0,B7/B5)", margin), "pct"),
        "A9": "Átlagos napi bevétel",
        "B9": (F("AVERAGE('Napi adatok'!C2:C%d)" % last, revenue / len(rows)), "int"),
        "A10": "Rendelések", "B10": F(sums[2], orders),
        "A11": "Árrés-cél teljesült", "B11": F('IF(B8>=Paraméterek!B2,"Igen","Nem")',
                                               "Igen" if margin >= target else "Nem"),
    }
    params = {"A1": "Hét", "B1": week, "A2": "Árrés-cél", "B2": (target, "pct"),
              "A3": "Pénznem", "B3": "HUF"}
    blob = xlsx([{"name": "Összesítő", "widths": [28, 16], "cells": summary},
                 {"name": "Napi adatok", "widths": [12, 12, 14, 14, 12], "cells": data},
                 {"name": "Paraméterek", "widths": [14, 12], "cells": params}],
                names=[("Heti_bevetel", "'Napi adatok'!$C$2:$C$%d" % last)],
                title="Heti pénzügyi jelentés")
    kpis = {"revenue": revenue, "cost": cost, "profit": profit, "margin": round(margin, 6),
            "avg_daily_revenue": round(revenue / len(rows), 6)}
    return blob, kpis


def weekly_finance(rng):
    old_rows = _week(rng, dt.date(2026, 11, 16), 1_200_000, 2_400_000)
    new_rows = _week(rng, dt.date(2026, 11, 23), 1_300_000, 2_600_000)
    return _weekly_case(old_rows, new_rows)


def weekly_finance_total(_rng):
    """E32b B2: the weekly workbook with an "Összesen" row below the days; the sample
    week has 5 days, the new one 7, so the range grows by 2 rows and the total row
    moves down. Own random stream: the other cases' bytes do not depend on it."""
    rng = random.Random(SEED + 32)
    old_rows = _week(rng, dt.date(2026, 11, 16), 1_200_000, 2_400_000)[:5]
    new_rows = _week(rng, dt.date(2026, 11, 23), 1_300_000, 2_600_000)
    files, case = _weekly_case(old_rows, new_rows, total_row=True)
    case.update(
        title="Heti pénzügyi jelentés Összesen sorral (5 napos minta, 7 napos új hét)",
        constants=case["constants"] + ["Összesen"],
        # the output's formulas and input cells are compared with the etalon's, whose rows moved
        formulas_vs="etalon")
    return files, case


def _weekly_case(old_rows, new_rows, total_row=False):
    old_book, old = _weekly_book("2026-W47", old_rows, total_row=total_row)
    new_book, new = _weekly_book("2026-W48", new_rows, total_row=total_row)
    data = xlsx([{"name": "W48", "widths": [12, 14, 14, 12], "cells": dict(
        {"A1": "Dátum", "B1": "Bevétel", "C1": "Költség", "D1": "Rendelések"},
        **{k: v for i, r in enumerate(new_rows, 2) for k, v in (
            ("A%d" % i, (excel_serial(r["date"]), "date")), ("B%d" % i, r["revenue"]),
            ("C%d" % i, r["cost"]), ("D%d" % i, r["orders"]))})}], title="W48 adatok")
    old_values = ["2026-W47"] + [r["revenue"] for r in old_rows] + [r["cost"] for r in old_rows] \
        + [old["revenue"], old["cost"], old["profit"]]
    files = {"minta/Heti_penzugyi_jelentes_W47.xlsx": old_book, "adat/W48_adatok.xlsx": data,
             "etalon/Heti_penzugyi_jelentes_W48.xlsx": new_book}
    case = {
        "title": "Heti pénzügyi jelentés (XLSX-minta képletekkel + W48 adatok)", "mode": "task",
        "format": "xlsx", "sample": "minta/Heti_penzugyi_jelentes_W47.xlsx",
        "data": ["adat/W48_adatok.xlsx"], "etalon": "etalon/Heti_penzugyi_jelentes_W48.xlsx",
        "prompt": "Töltsd ki a heti pénzügyi jelentést a W48 adataival a W47-es minta szerint; "
                  "a lapok és a képletek maradjanak.",
        "constants": ["Heti pénzügyi jelentés – %s" % NAME, "Árrés-cél teljesült"],
        "old_values": old_values,
        "new_values": ["2026-W48", new["revenue"], new["cost"], new["profit"]],
        "company": [], "kpis": new,
    }
    return files, case


def minutes(rng):
    constants = ["Készült: az %s vezetői értekezletén" % NAME,
                 "Helyszín: 1139 Budapest, Példa utca 12., nagy tárgyaló",
                 "______________________ jegyzőkönyvvezető",
                 "Hitelesítette: ______________________"]

    def doc(day, present, agenda, decisions, next_day):
        blocks = [("h1", "Jegyzőkönyv"), ("p", constants[0]),
                  ("p", "Időpont: %s, 10:00" % hu_date(day)), ("p", constants[1]),
                  ("p", "Jelen vannak: %s" % ", ".join(present)), ("h2", "Napirend")]
        blocks += [("li", "%d. %s" % (n, item)) for n, item in enumerate(agenda, 1)]
        blocks += [("h2", "Határozatok"),
                   ("table", [["Sorszám", "Határozat", "Felelős", "Határidő"]] + [
                       ["%d/%d" % (n, day.year), text, owner, hu_date(due)]
                       for n, (text, owner, due) in enumerate(decisions, 1)]),
                   ("p", "Következő ülés: %s" % hu_date(next_day)), ("p", constants[2]),
                   ("p", constants[3])]
        return docx(blocks, "Jegyzőkönyv", FOOTER)

    old_day, new_day = dt.date(2026, 11, 19), dt.date(2026, 12, 3)
    old_agenda = ["A téli szezon kapacitásterve", "Új targonca beszerzése"]
    old_decisions = [("A téli szezonra 2 fő idénymunkást veszünk fel.", "Nagy Eszter",
                      dt.date(2026, 11, 30)),
                     ("A targoncabeszerzést a 2027-es keretből finanszírozzuk.", "Kovács Anna",
                      dt.date(2026, 12, 15))]
    new_agenda = ["A decemberi csúcsidőszak beosztása", "A 2-es rámpa karbantartása",
                  "Ügyfél-elégedettségi felmérés"]
    new_decisions = [("Decemberben szombatonként is két műszak dolgozik.", "Tóth Gergely",
                      dt.date(2026, 12, 6)),
                     ("A 2-es rámpa karbantartását december 14-én végezzük el.", "Nagy Eszter",
                      dt.date(2026, 12, 14)),
                     ("Az elégedettségi felmérést januárban küldjük ki.", "Kovács Anna",
                      dt.date(2027, 1, 15))]
    present_old = ["Kovács Anna ügyvezető", "Tóth Gergely", "Nagy Eszter"]
    present_new = ["Kovács Anna ügyvezető", "Tóth Gergely", "Nagy Eszter", "Fekete Márton"]
    notes = ("Vezetői értekezlet, %s 10:00. Jelen: Kovács Anna, Tóth Gergely, Nagy Eszter, "
             "Fekete Márton.\n- decemberi csúcs: szombatonként két műszak, Tóth Gergely osztja be "
             "dec. 6-ig\n- 2-es rámpa karbantartás dec. 14-én, Nagy Eszter intézi\n"
             "- elégedettségi felmérés januárban, Kovács Anna, jan. 15-ig\n"
             "Következő ülés: dec. 17.\n") % hu_date(new_day)
    files = {
        "minta/Jegyzokonyv_2026-11-19.docx": doc(old_day, present_old, old_agenda, old_decisions,
                                                 new_day),
        "adat/ertekezlet_jegyzet_2026-12-03.txt": notes.encode("utf-8"),
        "etalon/Jegyzokonyv_2026-12-03.docx": doc(new_day, present_new, new_agenda,
                                                  new_decisions, dt.date(2026, 12, 17)),
    }
    case = {
        "title": "Jegyzőkönyv (DOCX-minta + jegyzet)", "mode": "chat", "format": "docx",
        "sample": "minta/Jegyzokonyv_2026-11-19.docx",
        "data": ["adat/ertekezlet_jegyzet_2026-12-03.txt"],
        "etalon": "etalon/Jegyzokonyv_2026-12-03.docx",
        "prompt": "Írd meg a mai vezetői értekezlet jegyzőkönyvét a minta szerint a jegyzetből.",
        "constants": constants,
        "old_values": [hu_date(old_day), old_agenda[0], old_agenda[1], old_decisions[0][0],
                       old_decisions[1][0]],
        "new_values": [hu_date(new_day), new_agenda[0], new_decisions[0][0], "Fekete Márton"],
        "company": [], "kpis": {},
    }
    return files, case


def supplier_contract(rng):
    legal, contact = COMPANY["legal"], COMPANY["contact"]
    cap = ("A késedelmi kötbér mértéke a késedelem minden napjára a nettó szerződéses érték "
           "0,5%-a, összesen legfeljebb a nettó szerződéses érték 10%-a.")
    constants = [legal["name"], legal["seat"], legal["registry_number"], legal["tax_number"],
                 legal["representation"], cap]

    def doc(supplier, price, lead, start, own_email, own_phone):
        party = [("p", "Megrendelő: %s" % legal["name"]), ("p", "Székhely: %s" % legal["seat"]),
                 ("p", "Cégjegyzékszám: %s" % legal["registry_number"]),
                 ("p", "Adószám: %s" % legal["tax_number"]),
                 ("p", "Képviseli: %s" % legal["representation"]),
                 ("p", "E-mail: %s" % own_email), ("p", "Telefon: %s" % own_phone)]
        other = [("p", "Szállító: %s" % supplier["name"]), ("p", "Székhely: %s" % supplier["seat"]),
                 ("p", "Cégjegyzékszám: %s" % supplier["registry"]),
                 ("p", "Adószám: %s" % supplier["tax"]),
                 ("p", "Képviseli: %s" % supplier["rep"])]
        clauses = [
            ("h2", "1. A szerződés tárgya"),
            ("p", "A Szállító EUR-raklapokat és csomagolóanyagot szállít a Megrendelő budapesti "
                  "raktárába a Megrendelő eseti megrendelései alapján."),
            ("h2", "2. Ár és fizetés"),
            ("p", "Az EUR-raklap egységára %s Ft/db + ÁFA. A számla kiegyenlítése a kézhezvételtől "
                  "számított 30 napon belül, banki átutalással történik." % price),
            ("h2", "3. Szállítási határidő"),
            ("p", "A Szállító a megrendelést annak visszaigazolásától számított %s munkanapon "
                  "belül teljesíti." % lead),
            ("h2", "4. Kötbér"), ("p", cap),
            ("h2", "5. Hatály"),
            ("p", "A szerződés %s napján lép hatályba, és határozatlan időre szól." % start),
            ("p", "Kelt: Budapest, ______________________"),
            ("table", [["Megrendelő", "Szállító"], [legal["name"], supplier["name"]],
                       [legal["representation"], supplier["rep"]]])]
        return docx([("h1", "Szállítói keretszerződés"), ("p", "amely létrejött")] + party
                    + [("p", "mint Megrendelő, valamint")] + other
                    + [("p", "mint Szállító között az alábbi feltételekkel.")] + clauses,
                    "Szállítói keretszerződés", FOOTER)

    old_supplier = {"name": "Példa Csomagolástechnika Zrt.", "seat": "9027 Győr, Ipari út 40.",
                    "registry": "08-10-445566", "tax": "24455667-2-08",
                    "rep": "Szalai Judit vezérigazgató"}
    new_supplier = {"name": "Duna Raklap Kft.", "seat": "2400 Dunaújváros, Gyár utca 5.",
                    "registry": "07-09-112233", "tax": "21234567-2-07",
                    "rep": "Horváth Béla ügyvezető"}
    offer = ("Ajánlat – Duna Raklap Kft.\nSzékhely: 2400 Dunaújváros, Gyár utca 5.\n"
             "Cégjegyzékszám: 07-09-112233\nAdószám: 21234567-2-07\n"
             "Képviseli: Horváth Béla ügyvezető\n- EUR-raklap: 3 980 Ft/db + ÁFA\n"
             "- szállítási határidő: 3 munkanap\n- kezdés: 2027. január 1.\n"
             "- fizetés: 30 nap, átutalás\n- kötbér: napi 0,5%, legfeljebb 10%\n")
    files = {
        "minta/Szallitoi_keretszerzodes_minta.docx": doc(
            old_supplier, "4 250", "5", "2026. január 1.", "[KITÖLTENDŐ]", "[KITÖLTENDŐ]"),
        "adat/ajanlat_Duna_Raklap.txt": offer.encode("utf-8"),
        "etalon/Szallitoi_keretszerzodes_Duna_Raklap.docx": doc(
            new_supplier, "3 980", "3", "2027. január 1.", contact["email"], contact["phone"]),
    }
    case = {
        "title": "Szállítói szerződés (saját cégadatok, 10%-os kötbérplafon, két fél)",
        "mode": "chat", "format": "docx", "sample": "minta/Szallitoi_keretszerzodes_minta.docx",
        "data": ["adat/ajanlat_Duna_Raklap.txt"],
        "etalon": "etalon/Szallitoi_keretszerzodes_Duna_Raklap.docx",
        "prompt": "Készítsd el a Duna Raklap Kft.-vel kötendő szállítói keretszerződést a minta "
                  "szerint az ajánlat pontjaiból.",
        "constants": constants,
        "old_values": [old_supplier["name"], old_supplier["seat"], old_supplier["registry"],
                       old_supplier["tax"], old_supplier["rep"], "4 250 Ft/db",
                       "2026. január 1."],
        "new_values": [new_supplier["name"], new_supplier["tax"], "3 980 Ft/db",
                       "2027. január 1."],
        # The own party's empty fields come from the company profile (decision 11).
        "company": [legal["name"], legal["seat"], legal["registry_number"], legal["tax_number"],
                    legal["representation"], contact["email"], contact["phone"]],
        "placeholders": ["[KITÖLTENDŐ]"], "kpis": {"penalty_cap_percent": 10},
    }
    return files, case


def presentation(rng):
    return _presentation(rng, outline_in_request=False)


def presentation_request(_rng):
    """E32b B3: the same deck, but the outline is in the request, not in a file.
    Own random stream: the other cases' bytes do not depend on it."""
    return _presentation(random.Random(SEED + 33), outline_in_request=True)


def _presentation(rng, outline_in_request):
    regions = ("Budapest", "Nyugat-Dunántúl", "Észak-Alföld", "Dél-Dunántúl")
    months = ("október", "november", "december")
    sales = [(region, [rng.randrange(80, 260) for _ in months]) for region in regions]
    total = sum(sum(v) for _, v in sales)
    best = max(sales, key=lambda s: sum(s[1]))[0]
    old_total = 1245
    template_slides = [{"layout": "title", "title": "Q3 2026 értékesítési eredmények",
                        "lines": ["Összesen %d millió Ft" % old_total]}]
    rows = [["Régió"] + [m.capitalize() for m in months] + ["Összesen"]] + [
        [region] + [str(v) for v in values] + [str(sum(values))] for region, values in sales]
    slides = [
        {"layout": "title", "title": "Q4 2026 értékesítési eredmények",
         "lines": ["%s – vezetői összefoglaló" % SHORT_NAME]},
        {"layout": "content", "title": "Összefoglaló",
         "lines": ["Q4 árbevétel összesen: %d millió Ft" % total,
                   "Legerősebb régió: %s" % best,
                   "A decemberi csúcs a tervezett kapacitáson belül maradt"]},
        {"layout": "titleOnly", "title": "Régiók havi árbevétele (millió Ft)", "table": rows},
        {"layout": "content", "title": "Források",
         "lines": ["ertekesites_2026Q4.csv", "prezentacio_vazlat.txt"]},
    ]
    outline = ("Q4 2026 értékesítési prezentáció a vezetőségnek.\n1. címdia\n2. összefoglaló: "
               "összes árbevétel, legerősebb régió, decemberi csúcs\n3. régiók havi táblája\n"
               "4. források\n")
    prompt = ("Készíts prezentációt a Q4 értékesítésről a vázlat szerint, a céges "
              "arculati sablonon.")
    if outline_in_request:
        slides[3]["lines"] = ["ertekesites_2026Q4.csv"]
        prompt = ("Készíts prezentációt a Q4 értékesítésről a céges arculati sablonon, a "
                  "vezetőségnek. 1. dia: Q4 2026 értékesítési eredmények; 2. dia: Összefoglaló: "
                  "összes árbevétel, legerősebb régió, decemberi csúcs; 3. dia: Régiók havi "
                  "árbevétele (millió Ft); 4. dia: Források.")
    files = {
        "minta/Eszaki_Feny_arculat.potx": pptx(template_slides, "Északi Fény arculat",
                                               template=True),
        "adat/ertekesites_2026Q4.csv": _csv(("regio",) + months,
                                            [(r,) + tuple(v) for r, v in sales]),
        "etalon/Ertekesitesi_prezentacio_2026Q4.pptx": pptx(slides, "Q4 2026 értékesítés"),
    }
    data = ["adat/ertekesites_2026Q4.csv"]
    if not outline_in_request:
        files["adat/prezentacio_vazlat.txt"] = outline.encode("utf-8")
        data.append("adat/prezentacio_vazlat.txt")
    case = {
        "title": "Prezentáció a céges .potx mesteren"
                 + (" (a vázlat a kérésben)" if outline_in_request else ""),
        "mode": "task", "format": "pptx",
        "sample": "minta/Eszaki_Feny_arculat.potx", "data": data,
        "etalon": "etalon/Ertekesitesi_prezentacio_2026Q4.pptx", "prompt": prompt,
        "constants": [], "old_values": ["Q3 2026", "%d millió Ft" % old_total],
        "new_values": ["Q4 2026", str(total), best],
        "company": [SHORT_NAME], "kpis": {"total_million_huf": total, "best_region": best},
    }
    if outline_in_request:
        case["slide_titles"] = [s["title"] for s in slides]
    return files, case


CASES = (("napi_jelentes", daily_report), ("heti_penzugyi", weekly_finance),
         ("jegyzokonyv", minutes), ("szallitoi_szerzodes", supplier_contract),
         ("prezentacio", presentation), ("heti_penzugyi_osszesen", weekly_finance_total),
         ("prezentacio_kereses", presentation_request))


def build_set():
    """{relative path: bytes} of the whole set."""
    rng = random.Random(SEED)
    out = {"company.json": (json.dumps(COMPANY, ensure_ascii=False, indent=2) + "\n").encode()}
    for case_id, make in CASES:
        files, case = make(rng)
        for path, data in files.items():
            out["%s/%s" % (case_id, path)] = data
        case = dict(case, id=case_id)
        out["%s/case.json" % case_id] = (json.dumps(case, ensure_ascii=False, indent=2,
                                                    default=str) + "\n").encode()
    return out


def generate(out_dir):
    files = build_set()
    for path, data in sorted(files.items()):
        target = os.path.join(out_dir, *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(data)
    return sorted(files)


def selfcheck(out_dir):
    """Every etalon scored against its sample must be clean; the sample against
    itself must keep its whole structure. Returns (ok, report lines)."""
    import template_score
    ok, lines = True, []
    for case_id, _ in CASES:
        case_dir = os.path.join(out_dir, case_id)
        case = template_score.load_case(case_dir)
        etalon = os.path.join(case_dir, *case["etalon"].split("/"))
        result = template_score.score(case_dir, etalon)
        same = template_score.score(case_dir, os.path.join(case_dir, *case["sample"].split("/")))
        clean = template_score.clean(result) and same["structure"] == 100.0
        ok = ok and clean
        lines.append("%-20s %s  %s" % (case_id, "OK  " if clean else "FAIL",
                                       template_score.summary_line(result)))
    return ok, lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("generate", "selfcheck"))
    parser.add_argument("--out", default=DEFAULT_OUT, help="output folder (default %(default)s)")
    args = parser.parse_args(argv)
    names = generate(args.out)
    print("%d files in %s" % (len(names), args.out))
    if args.command == "selfcheck":
        ok, lines = selfcheck(args.out)
        print("\n".join(lines))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
