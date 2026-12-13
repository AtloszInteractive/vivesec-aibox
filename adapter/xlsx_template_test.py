"""E32 S4: filling a sample workbook. The workbooks are written by the tests
(zipfile, and the synthetic weekly case of harness/template_set.py); the
model is a fake: these tests say nothing about a real model's mapping."""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from xml.sax.saxutils import escape

import ooxml_guard
import sample_fill
import xlsx_formula as xf
import xlsx_template as xt
from tablestore import TableStore

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
import template_score  # noqa: E402
import template_set  # noqa: E402

S = ooxml_guard.S
SM = "application/vnd.openxmlformats-officedocument.spreadsheetml."
DML = "application/vnd.openxmlformats-officedocument."
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
CONF = {"enabled": True, "max_rows": 5000}


def c(ref, v=None, f=None, t=None, s=None, shared=None):
    """One <c>: v a number or (for t="s") a shared string index, f a formula."""
    attrs = ' r="%s"' % ref + (' s="%d"' % s if s else "") + (' t="%s"' % t if t else "")
    inner = ""
    if f is not None or shared is not None:
        fa = ""
        if shared is not None:
            fa = ' t="shared" si="%s"' % shared[0] + (' ref="%s"' % shared[1] if shared[1] else "")
        inner += "<f%s>%s</f>" % (fa, escape(f or "")) if f else "<f%s/>" % fa
    if v is not None:
        inner += "<v>%s</v>" % v
    return "<c%s>%s</c>" % (attrs, inner)


def rows(*items):
    """rows((1, [cells]), ...) -> sheetData."""
    return "<sheetData>%s</sheetData>" % "".join(
        '<row r="%d">%s</row>' % (number, "".join(cells)) for number, cells in items)


def workbook(sheets, strings=(), names=(), parts=(), sheet_rels=None, calc_chain=False,
             template=False):
    """sheets: [(name, worksheet body)]; parts: [(name, content type, xml)];
    sheet_rels: {sheet index (1-based): [(id, type, target)]}."""
    sheet_rels = sheet_rels or {}
    files = []
    overrides = [("xl/workbook.xml", SM + ("template.main+xml" if template else "sheet.main+xml")),
                 ("xl/styles.xml", SM + "styles+xml"),
                 ("xl/sharedStrings.xml", SM + "sharedStrings+xml")]
    overrides += [("xl/worksheets/sheet%d.xml" % i, SM + "worksheet+xml")
                  for i in range(1, len(sheets) + 1)]
    overrides += [(name, ctype) for name, ctype, _ in parts]
    book_rels = [("rId%d" % i, REL + "worksheet", "worksheets/sheet%d.xml" % i)
                 for i in range(1, len(sheets) + 1)]
    book_rels += [("rIdS", REL + "styles", "styles.xml"),
                  ("rIdT", REL + "sharedStrings", "sharedStrings.xml")]
    if calc_chain:
        overrides.append(("xl/calcChain.xml", SM + "calcChain+xml"))
        book_rels.append(("rIdC", REL + "calcChain", "calcChain.xml"))
        files.append(("xl/calcChain.xml", HEAD + '<calcChain xmlns="%s"><c r="B1" i="1"/>'
                      '</calcChain>' % S))
    files.append(("[Content_Types].xml", HEAD + (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>%s</Types>'
    ) % "".join('<Override PartName="/%s" ContentType="%s"/>' % o for o in overrides)))
    files.append(("_rels/.rels", _rels([("rId1", REL + "officeDocument", "xl/workbook.xml")])))
    files.append(("xl/_rels/workbook.xml.rels", _rels(book_rels)))
    defined = "".join('<definedName name="%s"%s>%s</definedName>' % (
        name, ' localSheetId="%d"' % local if local is not None else "", escape(text))
        for name, text, local in names)
    files.append(("xl/workbook.xml", HEAD + (
        '<workbook xmlns="%s" xmlns:r="%s"><sheets>%s</sheets>%s<calcPr calcId="191029"/>'
        '</workbook>') % (S, REL[:-1], "".join(
            '<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(name, {'"': "&quot;"}), i, i)
            for i, (name, _) in enumerate(sheets, 1)),
            "<definedNames>%s</definedNames>" % defined if defined else "")))
    files.append(("xl/styles.xml", template_set.XLSX_STYLES))
    files.append(("xl/sharedStrings.xml", HEAD + '<sst xmlns="%s">%s</sst>' % (
        S, "".join('<si><t>%s</t></si>' % escape(text) for text in strings))))
    for i, (_, body) in enumerate(sheets, 1):
        files.append(("xl/worksheets/sheet%d.xml" % i, HEAD + (
            '<worksheet xmlns="%s" xmlns:r="%s" xmlns:mc="http://schemas.openxmlformats.org/'
            'markup-compatibility/2006" xmlns:x14ac="http://schemas.microsoft.com/office/'
            'spreadsheetml/2009/9/ac" mc:Ignorable="x14ac">%s</worksheet>') % (S, REL[:-1], body)))
        if i in sheet_rels:
            files.append(("xl/worksheets/_rels/sheet%d.xml.rels" % i, _rels(sheet_rels[i])))
    for name, _, xml in parts:
        files.append((name, xml))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


def _rels(items):
    return HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/' \
        'relationships">%s</Relationships>' % "".join(
            '<Relationship Id="%s" Type="%s" Target="%s"/>' % item for item in items)


def unzip(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {name: z.read(name).decode("utf-8") for name in z.namelist()}


def cells(raw):
    """{sheet: {ref: {"f", "v"}}} as the harness scorer reads a workbook."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return template_score.read_xlsx({n: z.read(n) for n in z.namelist()})


class Model:
    """Replies in turn (the last one again); every call is kept."""

    def __init__(self, *replies):
        self.replies = [r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
                        for r in replies]
        self.calls = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None):
        self.calls.append((system, user, history))
        return {"content": self.replies[min(len(self.calls), len(self.replies)) - 1]}


def engine(tables, result_tables=(), params=None, request="fill it"):
    """Inputs over source tables {name: (header, rows)} and result tables."""
    store = TableStore()
    for name, (header, data) in tables.items():
        store.load(name, header, data, source={"path": "/r/%s.csv" % name})
    result = {"request": request, "params": dict(params or {}), "parameters": [],
              "tables": list(result_tables), "sources": {"tables": [
                  {"table": entry["name"], "rows": entry["rows"]} for entry in store.catalog()]}}
    return store, sample_fill.Inputs(result, store, [], request)


# A data sheet (header row 1, rows 2-4) and a summary sheet reading it.
STRINGS = ["Nap", "Összeg", "hétfő", "kedd", "szerda", "Összesen", "Átlag", "Első", "Cím", "W47"]


def data_sheet(extra="", below=()):
    return rows((1, [c("A1", 0, t="s"), c("B1", 1, t="s")]),
                (2, [c("A2", 2, t="s"), c("B2", 10, s=2)]),
                (3, [c("A3", 3, t="s"), c("B3", 20, s=2)]),
                (4, [c("A4", 4, t="s"), c("B4", 30, s=2)]), *below) + extra


def summary_sheet(extra_rows=()):
    return rows((1, [c("A1", 5, t="s"), c("B1", 60, f="SUM(Data!B2:B4)")]),
                (2, [c("A2", 6, t="s"), c("B2", 20, f="AVERAGE(Data!$B$2:$B$4)")]),
                (3, [c("A3", 7, t="s"), c("B3", 10, f="Data!B2")]),
                (4, [c("A4", 8, t="s"), c("B4", 9, t="s")]),
                (5, [c("B5", "W47", f="B4", t="str")]), *extra_rows)


CHART = HEAD + (
    '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart><c:plotArea>'
    '<c:barChart><c:barDir val="col"/><c:ser><c:idx val="0"/><c:order val="0"/>'
    '<c:tx><c:strRef><c:f>Data!$B$1</c:f><c:strCache><c:ptCount val="1"/><c:pt idx="0">'
    '<c:v>Összeg</c:v></c:pt></c:strCache></c:strRef></c:tx>'
    '<c:cat><c:strRef><c:f>Data!$A$2:$A$4</c:f><c:strCache><c:ptCount val="3"/>'
    '<c:pt idx="0"><c:v>hétfő</c:v></c:pt></c:strCache></c:strRef></c:cat>'
    '<c:val><c:numRef><c:f>Data!$B$2:$B$4</c:f><c:numCache><c:formatCode>General'
    '</c:formatCode><c:ptCount val="3"/><c:pt idx="0"><c:v>10</c:v></c:pt><c:pt idx="1">'
    '<c:v>20</c:v></c:pt><c:pt idx="2"><c:v>30</c:v></c:pt></c:numCache></c:numRef></c:val>'
    '</c:ser><c:axId val="1"/><c:axId val="2"/></c:barChart></c:plotArea></c:chart>'
    '</c:chartSpace>')
DRAWING = HEAD + (
    '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<xdr:twoCellAnchor><xdr:from><xdr:col>3</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0'
    '</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>8</xdr:col><xdr:colOff>0'
    '</xdr:colOff><xdr:row>10</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to><xdr:graphicFrame '
    'macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="2" name="Chart 1"/><xdr:cNvGraphicFramePr/>'
    '</xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>'
    '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
    '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="rId1"/>'
    '</a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>'
    '</xdr:wsDr>')
RULES = ('<autoFilter ref="A1:B4"/>'
         '<conditionalFormatting sqref="B2:B4"><cfRule type="expression" priority="1">'
         '<formula>B2&gt;AVERAGE($B$2:$B$4)</formula></cfRule></conditionalFormatting>'
         '<dataValidations count="1"><dataValidation type="decimal" sqref="B2:B4">'
         '<formula1>0</formula1></dataValidation></dataValidations>')


def full_book(below=(), summary_rows=(), merge=""):
    """The data and summary sheets with a name, an auto filter, a conditional
    format, a validation and a chart on the range."""
    return workbook(
        [("Data", data_sheet(RULES.replace("<conditionalFormatting", merge
                                           + "<conditionalFormatting", 1)
                             if merge else RULES, below) + '<drawing r:id="rId1"/>'),
         ("Sum", summary_sheet(summary_rows))],
        STRINGS, names=[("Vals", "Data!$B$2:$B$4", None)],
        parts=[("xl/drawings/drawing1.xml", DML + "drawing+xml", DRAWING),
               ("xl/drawings/_rels/drawing1.xml.rels", "application/vnd.openxmlformats-package."
                "relationships+xml", _rels([("rId1", REL + "chart", "../charts/chart1.xml")])),
               ("xl/charts/chart1.xml", DML + "drawingml.chart+xml", CHART)],
        sheet_rels={1: [("rId1", REL + "drawing", "../drawings/drawing1.xml")]})


def mapped(rows_count, start=100):
    """An engine table of `rows_count` days and the mapping reply for full_book."""
    data = [["nap%d" % i, start + i] for i in range(rows_count)]
    reply = {"ranges": [{"range": "r1", "table": "napok", "columns": {"A": "nap",
                                                                    "B": "osszeg"}}],
             "cells": [{"cell": "Sum!B4", "text": "W48"}],
             "checks": [{"cell": "Sum!B1", "table": "t1", "column": "total", "row": 1}]}
    total = sum(row[1] for row in data)
    result = [{"name": "Total", "table": "q", "columns": ["Total"], "keys": ["total"],
               "rows": [[total]]}]
    return engine({"napok": (["Nap", "Összeg"], data)}, result, request="W48 heti adatok"), \
        reply, data


def total_book(c4="B4*2", e4=None, e4_array=False, merges=("A7:B7",), sum_rows=(), names=()):
    """A data range (rows 2-4) with an "Összesen" row (row height 24), a hidden
    average row and a merged note below it; beside it a formula per row (C:
    B*2, D: a running total); a filter, two conditional formats, a
    validation, a print area, a page break and a chart; a summary sheet
    reading the total row and a span across it."""
    def row(number, items, attrs=""):
        return '<row r="%d"%s>%s</row>' % (number, attrs, "".join(items))

    row4 = [c("A4", 4, t="s"), c("B4", 30, s=2), c("C4", 60, f=c4),
            c("D4", 60, f="SUM($B$2:B4)")]
    row5 = [c("A5", 5, t="s", s=1), c("B5", 60, f="SUM(B2:B4)", s=2),
            c("C5", 120, f="SUM(C2:C4)")]
    if e4 is not None:
        row4.append(c("E4", e4))
    if e4_array:
        row4.append('<c r="E4"><f t="array" ref="E4:E5">B4:B5*2</f><v>60</v></c>')
        row5.append('<c r="E5"><v>120</v></c>')
    data = "<sheetData>%s</sheetData>" % "".join((
        row(1, [c("A1", 0, t="s"), c("B1", 1, t="s")]),
        row(2, [c("A2", 2, t="s"), c("B2", 10, s=2), c("C2", 20, f="B2*2"),
                c("D2", 10, f="SUM($B$2:B2)")]),
        row(3, [c("A3", 3, t="s"), c("B3", 20, s=2), c("C3", 40, f="B3*2"),
                c("D3", 30, f="SUM($B$2:B3)")]),
        row(4, row4, ' ht="18" customHeight="1"'),
        row(5, row5, ' ht="24" customHeight="1"'),
        row(6, [c("A6", 6, t="s"), c("B6", 20, f="AVERAGE(B2:B4)")], ' hidden="1"'),
        row(7, [c("A7", 8, t="s")])))
    data += ('<autoFilter ref="A1:B4"/><mergeCells count="%d">%s</mergeCells>'
             '<conditionalFormatting sqref="B2:B4"><cfRule type="expression" priority="1">'
             '<formula>B2&gt;AVERAGE($B$2:$B$4)</formula></cfRule></conditionalFormatting>'
             '<conditionalFormatting sqref="A5:D5"><cfRule type="expression" priority="2">'
             '<formula>$B5&gt;0</formula></cfRule></conditionalFormatting>'
             '<dataValidations count="1"><dataValidation type="decimal" sqref="B2:B4">'
             '<formula1>0</formula1></dataValidation></dataValidations>'
             '<rowBreaks count="1" manualBreakCount="1"><brk id="7" max="16383" man="1"/>'
             '</rowBreaks><drawing r:id="rId1"/>') % (
        len(merges), "".join('<mergeCell ref="%s"/>' % ref for ref in merges))
    summary = rows((1, [c("A1", 5, t="s"), c("B1", 60, f="Data!B5")]),
                   (2, [c("B2", 60, f="MAX(Data!B2:B5)")]),
                   (3, [c("A3", 7, t="s"), c("B3", 10, f="Data!B2")]),
                   (4, [c("A4", 8, t="s"), c("B4", 9, t="s")]),
                   (5, [c("B5", "W47", f="B4", t="str")]), *sum_rows)
    return workbook(
        [("Data", data), ("Sum", summary)], STRINGS,
        names=[("Vals", "Data!$B$2:$B$4", None), ("_xlnm.Print_Area", "Data!$A$1:$D$7", 0)]
        + list(names),
        parts=[("xl/drawings/drawing1.xml", DML + "drawing+xml", DRAWING),
               ("xl/drawings/_rels/drawing1.xml.rels", "application/vnd.openxmlformats-package."
                "relationships+xml", _rels([("rId1", REL + "chart", "../charts/chart1.xml")])),
               ("xl/charts/chart1.xml", DML + "drawingml.chart+xml", CHART)],
        sheet_rels={1: [("rId1", REL + "drawing", "../drawings/drawing1.xml")]})


def fill(raw, reply, inputs, conf=CONF):
    package = ooxml_guard.check(raw, "xlsx", "minta.xlsx")
    plan, notices, controls, summary = xt.prepare(package, inputs, Model(reply), conf)
    out = xt.write(package, plan, conf)
    ooxml_guard.check(out, "xlsx", "out.xlsx")
    return out, plan, notices, controls


class AnalysisTest(unittest.TestCase):
    def test_the_weekly_sample_has_one_range_two_inputs_and_eight_formulas(self):
        raw = template_set.build_set()["heti_penzugyi/minta/Heti_penzugyi_jelentes_W47.xlsx"]
        found = xt.analyze(xt.Book(ooxml_guard.check(raw, "xlsx")))
        [block] = found.blocks
        self.assertEqual(block.geometry(), {"sheet": "Napi adatok", "header": 1, "top": 2,
                                            "bottom": 8, "cols": ["A", "B", "C", "D", "E"]})
        self.assertEqual([block.kinds[c] for c in block.cols],
                         ["date", "text", "number", "number", "number"])
        self.assertEqual([key for key, _, _ in found.inputs],
                         ["Paraméterek!B1", "Paraméterek!B2"])
        self.assertEqual(len(found.formulas), 8)

    def test_a_table_is_a_range_and_a_mixed_range_gives_input_cells(self):
        table = HEAD + ('<table xmlns="%s" id="1" name="Tbl" displayName="Tbl" ref="D1:E3">'
                        '<autoFilter ref="D1:E3"/><tableColumns count="2"><tableColumn id="1" '
                        'name="Tétel"/><tableColumn id="2" name="Db"/></tableColumns></table>' % S)
        raw = workbook([("S", rows(
            (1, [c("A1", 1), c("B1", f="A1+A2"), c("D1", 0, t="s"), c("E1", 1, t="s")]),
            (2, [c("A2", 2), c("D2", 2, t="s"), c("E2", 5)]),
            (3, [c("A3", f="A1*2"), c("B3", f="SUM(A1:A3)"), c("D3", 3, t="s"), c("E3", 6)]))
            + '<tableParts count="1"><tablePart r:id="rId1"/></tableParts>')],
            ["Tétel", "Db", "x", "y"],
            parts=[("xl/tables/table1.xml", SM + "table+xml", table)],
            sheet_rels={1: [("rId1", REL + "table", "../tables/table1.xml")]})
        found = xt.analyze(xt.Book(ooxml_guard.check(raw, "xlsx")))
        [block] = found.blocks
        self.assertEqual((block.header, block.top, block.bottom, block.labels),
                         (1, 2, 3, {4: "Tétel", 5: "Db"}))
        self.assertEqual([key for key, _, _ in found.inputs], ["S!A1", "S!A2"])

    def test_data_going_on_below_the_read_range_is_refused(self):
        raw = workbook([("Data", data_sheet(below=[(5, [c("A5", 2, t="s"), c("B5", 40)])])),
                        ("Sum", summary_sheet())], STRINGS)
        with self.assertRaises(xt.FillError) as caught:
            xt.analyze(xt.Book(ooxml_guard.check(raw, "xlsx")))
        self.assertEqual(caught.exception.reason, "layout_unsupported")


class FormulaTest(unittest.TestCase):
    def evaluate(self, formula, values=None, names=None):
        values = values or {}

        def cells(sheet, col, row):
            entry = values.get((sheet, xf.cell_name(col, row)))
            if isinstance(entry, tuple):
                return None, entry[0]
            return entry, None

        return xf.Evaluator(cells, names, ["S", "Other sheet"]).formula(formula, "S")

    def test_arithmetic_references_and_functions(self):
        values = {("S", "A1"): 10.0, ("S", "A2"): 5.0, ("S", "A3"): "x",
                  ("Other sheet", "B2"): 4.0, ("S", "A4"): ("A1*2",)}
        for formula, expected in (
                ("1+2*3^2", 19.0), ("-2^2", 4.0), ("50%", 0.5), ("A1/A2", 2.0),
                ("'Other sheet'!B2+A4", 24.0), ("SUM(A1:A3,1)", 16.0),
                ("AVERAGE(A1:A2)", 7.5), ("MIN(A1:A2)", 5.0), ("MAX(A1:A3)", 10.0),
                ("COUNT(A1:A4)", 3.0), ("ROUND(2.345,2)", 2.35), ("ROUND(-2.5,0)", -3.0),
                ("ROUND(1234,-2)", 1200.0), ("ABS(-3)", 3.0), ('IF(A1>A2,"Igen","Nem")', "Igen"),
                ("IF(A9,1)", False), ('A3&"-"&A2', "x-5"), ('"a"="A"', True),
                ("A1/0", "#DIV/0!"), ("A3*2", "#VALUE!"), ("Vals*2", 20.0), ("A9", 0.0)):
            self.assertEqual(self.evaluate(formula, values, {(None, "vals"): "S!$A$1"}),
                             expected, formula)

    def test_what_is_not_computed_here_is_unsupported(self):
        for formula in ("VLOOKUP(1,A1:B2,2)", "SUM(Tbl[Db])", "SUM(A:A)", "{1,2}",
                        "SUM(S1:S2!A1)", "A1:A2"):
            with self.assertRaises(xf.Unsupported, msg=formula):
                self.evaluate(formula)
        with self.assertRaises(xf.Unsupported):
            self.evaluate("A1", {("S", "A1"): ("A1+1",)})

    def test_references_are_rewritten_and_moved_as_written(self):
        grow = lambda ref: ref.copy(r2=9) if ref.kind == "area" else None  # noqa: E731
        self.assertEqual(xf.rewrite("SUM('Napi adatok'!$C$2:$C$8)+Vals", grow),
                         "SUM('Napi adatok'!$C$2:$C$9)+Vals")
        self.assertEqual(xf.rewrite('IF(A1="B2:B3",1,0)', grow), 'IF(A1="B2:B3",1,0)')
        self.assertEqual(xf.shift("B2*$C$1+SUM(D$2:D3)", 2, 1), "C4*$C$1+SUM(E$2:E5)")


class BlankRowsTest(unittest.TestCase):
    """AH4: a template of a header and blank formatted rows (H6, H11, H12)."""

    STRINGS = ["Cím", "Alcím", "Sorszám", "Tétel", "Szint", "Határidő", "Összesen"]

    def book(self):
        blank = lambda r: [c("A%d" % r, s=2), c("B%d" % r, s=1), c("C%d" % r, s=1),
                           c("D%d" % r, s=4)]
        body = rows((1, [c("A1", 0, t="s")]), (2, [c("A2", 1, t="s")]),
                    (4, [c("A4", 2, t="s"), c("B4", 3, t="s"), c("C4", 4, t="s"),
                         c("D4", 5, t="s")]),
                    *[(r, blank(r)) for r in range(5, 15)],
                    (15, [c("A15", 6, t="s"), c("B15", f="COUNTA(B5:B14)"),
                          c("C15", f='COUNTIF(C5:C14,"Piros")')]))
        body += ('<conditionalFormatting sqref="C5:C14"><cfRule type="cellIs" dxfId="0" '
                 'priority="1" operator="equal"><formula>"Piros"</formula></cfRule>'
                 '</conditionalFormatting><dataValidations count="1"><dataValidation '
                 'type="list" sqref="C5:C14"><formula1>"Piros,Sárga,Zöld"</formula1>'
                 '</dataValidation></dataValidations>')
        return workbook([("Tételek", body)], self.STRINGS)

    def test_blank_rows_under_a_header_are_the_data_range_and_follow_the_rows(self):
        data = [["P-%d" % i, "Piros" if i % 2 else "Zöld", "2026-12-%02d" % (10 + i)]
                for i in range(1, 10)]
        store, inputs = engine({"t": (["Tétel", "Szint", "Határidő"], data)},
                               request="A cím: SZ-ZL-2025-04 eltéréslista, az alcím a mai dátum")
        self.addCleanup(store.close)
        today = __import__("datetime").date.today().isoformat()
        reply = {"ranges": [{"range": "r1", "table": "t", "columns": {
            "B": "tetel", "C": "szint", "D": "hatarido"}}], "cells": [],
            "texts": [{"cell": "Tételek!A1", "text": "SZ-ZL-2025-04 eltéréslista"},
                      {"cell": "Tételek!A2", "text": "Mai dátum: " + today}]}
        out, plan, notices, controls = fill(self.book(), reply, inputs)
        book = cells(out)["cells"]["Tételek"]
        self.assertEqual([book["A%d" % r]["v"] for r in range(5, 14)], [float(i) for i in range(1, 10)])
        self.assertEqual(book["B5"]["v"], "P-1")
        self.assertEqual(book["A1"]["v"], "SZ-ZL-2025-04 eltéréslista")
        self.assertEqual(book["A2"]["v"], "Mai dátum: " + today)
        self.assertEqual(book["B14"]["f"], "COUNTA(B5:B13)")
        xml = unzip(out)["xl/worksheets/sheet1.xml"]
        for fragment in ('sqref="C5:C13"', 'COUNTIF(C5:C13,"Piros")'):
            self.assertIn(fragment, xml)
        self.assertNotIn("C14", xml.split("<conditionalFormatting")[1])


class SampleRowsTest(unittest.TestCase):
    """AI4/AI5: a list column takes only a list value, columns follow their header's
    meaning, the request's title and subtitle and the box's date reach the sample, a text
    is the source's own."""

    STRINGS = ["Szerződés eltéréslista", "[KITÖLTENDŐ]", "Sorszám", "Tétel", "Leírás",
               "Szint", "Álláspont", "Összesen"]
    CLAUSE = "Késedelmi kamat: évi 12%, továbbá behajtási költségátalány."

    def book(self):
        body = rows((1, [c("A1", 0, t="s")]), (2, [c("A2", 1, t="s")]),
                    (4, [c("A4", 2, t="s"), c("B4", 3, t="s"), c("C4", 4, t="s"),
                         c("D4", 5, t="s"), c("E4", 6, t="s")]),
                    *[(r, [c("A%d" % r, f='IF(B%d="","",ROW()-4)' % r), c("B%d" % r, s=1),
                           c("C%d" % r, s=1), c("D%d" % r, s=1), c("E%d" % r, s=1)])
                      for r in range(5, 13)],
                    (13, [c("A13", 7, t="s"), c("B13", f='COUNTIF(D5:D12,"Sárga")')]))
        body += ('<dataValidations count="1"><dataValidation type="list" sqref="D5:D12">'
                 '<formula1>"Piros,Sárga,Zöld"</formula1></dataValidation></dataValidations>')
        return workbook([("Tételek", body)], self.STRINGS)

    def inputs(self, request):
        rows_ = [["6.2", "Fizetési határidő: 15 nap.", "JK-06: legalább 30 nap", "Sarga"],
                 ["6.3", "Kesedelmi kamat: evi 12%, tovabba behajtasi koltsegatalany.",
                  "JK-06: Ptk. szerinti", "piros"]]
        result = [{"name": "Eltérések", "table": "q",
                   "columns": ["Pont", "Szöveg", "Álláspont", "Szint"],
                   "keys": ["pont", "szoveg", "allaspont", "szint"], "rows": rows_}]
        store, inputs = engine({"x": (["a"], [[1]])}, result, request=request)
        inputs.texts = [("/r/szerzodes_v3.docx", "9.1 Valami. 6.3 " + self.CLAUSE + " 7.1 Más.")]
        inputs.lang = "hu"
        self.addCleanup(store.close)
        return inputs

    RIGHT = {"ranges": [{"range": "r1", "table": "t1", "columns": {
        "B": "pont", "C": "szoveg", "D": "szint", "E": "allaspont"}}], "cells": []}

    def test_the_list_value_the_title_the_date_and_the_source_text(self):
        today = xt._today()
        request = ("Töltsd ki a mintát. A cím legyen: SZ-ZL-2025-04 eltéréslista. "
                   "Az alcím a két változat és a mai dátum.")
        reply = dict(self.RIGHT, texts=[{"cell": "Tételek!A2",
                                         "text": "a két változat · {TODAY}"}])
        out, plan, notices, _ = fill(self.book(), reply, self.inputs(request))
        book = cells(out)["cells"]["Tételek"]
        self.assertEqual([book["D5"]["v"], book["D6"]["v"]], ["Sárga", "Piros"])
        self.assertEqual(book["B7"]["f"], 'COUNTIF(D5:D6,"Sárga")')
        self.assertEqual(book["A1"]["v"], "SZ-ZL-2025-04 eltéréslista")
        self.assertEqual(book["A2"]["v"], "a két változat · %d. %s %d." % (
            today.year, xt.period_text._MONTHS["hu"][today.month - 1], today.day))
        self.assertEqual(book["C6"]["v"], self.CLAUSE)

    def test_a_column_that_is_not_the_list_one_is_shown_back_and_then_left_empty(self):
        shifted = {"ranges": [{"range": "r1", "table": "t1", "columns": {
            "B": "pont", "C": "szoveg", "D": "allaspont", "E": "szint"}}], "cells": []}
        inputs = self.inputs("Töltsd ki a mintát.")
        package = ooxml_guard.check(self.book(), "xlsx", "minta.xlsx")
        model = Model(shifted, self.RIGHT)
        plan, notices, _, _ = xt.prepare(package, inputs, model, CONF)
        self.assertIn("column D takes only Piros | Sárga | Zöld", model.calls[1][1])
        self.assertEqual(plan["blocks"][0]["values"]["D"], ["Sárga", "Piros"])
        model = Model(shifted)
        plan, notices, _, _ = xt.prepare(package, inputs, model, CONF)
        self.assertNotIn("D", plan["blocks"][0]["values"])
        unclear = [n for n in notices if n["code"] == "column_unclear"]
        self.assertEqual(unclear[0]["columns"], ["Szint (D)"])
        self.assertFalse([n for n in notices if n["code"] == "column_cleared"
                          and "D" in n["columns"]])

    def test_an_engine_column_fills_one_template_column(self):
        twice = {"ranges": [{"range": "r1", "table": "t1", "columns": {
            "B": "pont", "C": "szoveg", "D": "szint", "E": "szint"}}], "cells": []}
        package = ooxml_guard.check(self.book(), "xlsx", "minta.xlsx")
        model = Model(twice, self.RIGHT)
        xt.prepare(package, self.inputs("Töltsd ki."), model, CONF)
        self.assertIn("already fills column D", model.calls[1][1])

    def test_a_subtitle_the_request_words_is_asked_for_once(self):
        request = "Az alcím a mai dátum."
        package = ooxml_guard.check(self.book(), "xlsx", "minta.xlsx")
        model = Model(self.RIGHT, dict(self.RIGHT, texts=[{"cell": "Tételek!A2",
                                                           "text": "{TODAY}"}]))
        plan, _, _, _ = xt.prepare(package, self.inputs(request), model, CONF)
        self.assertIn('give it in "texts" for Tételek!A2', model.calls[1][1])
        self.assertNotIn("TODAY", plan["texts"]["Tételek!A2"])

    def test_the_planner_is_told_the_columns_and_the_list_values(self):
        asks = sample_fill.asks("/r/minta.xlsx", self.book(), CONF)
        self.assertIn('Tétel | Leírás | Szint (one of: Piros | Sárga | Zöld) | Álláspont', asks[0])
        self.assertNotIn("Sorszám", asks[0])


class FillTest(unittest.TestCase):
    def test_the_weekly_case_scores_clean_and_its_controls_pass(self):
        files = template_set.build_set()
        raw = files["heti_penzugyi/minta/Heti_penzugyi_jelentes_W47.xlsx"]
        etalon = cells(files["heti_penzugyi/etalon/Heti_penzugyi_jelentes_W48.xlsx"])
        daily = etalon["cells"]["Napi adatok"]
        data = [["2026-11-%02d" % (23 + i), int(daily["C%d" % r]["v"]), int(daily["D%d" % r]["v"]),
                 int(daily["E%d" % r]["v"])] for i, r in enumerate(range(2, 9))]
        revenue = sum(row[1] for row in data)
        result = [{"name": "Heti", "table": "q", "columns": ["Bevétel"], "keys": ["bevetel"],
                   "rows": [[revenue]]}]
        (store, inputs) = engine({"w48": (["Dátum", "Bevétel", "Költség", "Rendelések"], data)},
                                 result, request="Töltsd ki a W48 adataival")
        self.addCleanup(store.close)
        reply = {"ranges": [{"range": "r1", "table": "w48", "columns": {
            "A": "datum", "C": "bevetel", "D": "koltseg", "E": "Rendelések"}}],
            "cells": [{"cell": "Paraméterek!B1", "text": "2026-W48"},
                      {"cell": "'Paraméterek'!B2", "keep": True}],
            "checks": [{"cell": "Összesítő!B5", "table": "t1", "column": "Bevétel", "row": 1}]}
        out, plan, notices, controls = fill(raw, reply, inputs)
        self.assertEqual([(n["code"], n.get("columns")) for n in notices],
                         [("column_cleared", ["B"])])
        self.assertEqual([(c["cell"], c["status"]) for c in controls],
                         [("Összesítő!B5", "passed")])
        with tempfile.TemporaryDirectory() as folder:
            template_set.generate(folder)
            path = os.path.join(folder, "out.xlsx")
            with open(path, "wb") as handle:
                handle.write(out)
            score = template_score.score(os.path.join(folder, "heti_penzugyi"), path)
        self.assertTrue(template_score.clean(score), template_score.summary_line(score))
        self.assertEqual((score["formulas"]["percent"], score["leaks"]), (100.0, []))
        self.assertEqual(score["input_cells"]["as_etalon"], score["input_cells"]["total"])
        self.assertEqual(score["kpis"]["found"], score["kpis"]["total"])
        parts = unzip(out)
        self.assertNotIn("2026-W47", "".join(parts.values()))
        self.assertIn('fullCalcOnLoad="1"', parts["xl/workbook.xml"])

    def test_more_rows_move_every_reference_to_the_range_end(self):
        (store, inputs), reply, data = mapped(6)
        self.addCleanup(store.close)
        out, plan, notices, controls = fill(full_book(), reply, inputs)
        book = cells(out)
        sheet, summary = book["cells"]["Data"], book["cells"]["Sum"]
        self.assertEqual([sheet["B%d" % r]["v"] for r in range(2, 8)],
                         [float(row[1]) for row in data])
        self.assertEqual([sheet["A%d" % r]["v"] for r in range(2, 8)], [row[0] for row in data])
        self.assertEqual((summary["B1"]["f"], summary["B1"]["v"]),
                         ("SUM(Data!B2:B7)", float(sum(row[1] for row in data))))
        self.assertEqual(summary["B2"]["f"], "AVERAGE(Data!$B$2:$B$7)")
        self.assertEqual((summary["B3"]["f"], summary["B3"]["v"]), ("Data!B2", 100.0))
        self.assertEqual((summary["B5"]["v"], book["names"]["Vals"]), ("W48", "Data!$B$2:$B$7"))
        parts = unzip(out)
        data_xml = parts["xl/worksheets/sheet1.xml"]
        for fragment in ('<autoFilter ref="A1:B7"/>', 'conditionalFormatting sqref="B2:B7"',
                         "B2&gt;AVERAGE($B$2:$B$7)", 'dataValidation type="decimal" sqref="B2:B7"',
                         '<c r="B7" s="2"><v>105</v></c>', 'mc:Ignorable="x14ac"'):
            self.assertIn(fragment, data_xml)
        chart = parts["xl/charts/chart1.xml"]
        self.assertIn("<c:f>Data!$B$2:$B$7</c:f>", chart)
        self.assertIn("<c:f>Data!$A$2:$A$7</c:f>", chart)
        self.assertNotIn("Cache", chart)
        self.assertEqual([(c["status"], c["template_value"]) for c in controls],
                         [("passed", float(sum(row[1] for row in data)))])

    def test_a_reply_may_name_the_range_by_its_coordinates_and_the_table_by_its_title(self):
        # E32b measurement: models copy "Data, rows 2-4" as Data!A2:B4 and write `t1 "Total"`
        # as "Total"; each names one range or table, so the reply is usable as it is.
        for name in ("Data!A2:B4", "'Data'!$A$2:$B$4", "data!a1:b4", "R1"):
            (store, inputs), reply, data = mapped(3)
            self.addCleanup(store.close)
            reply["ranges"][0]["range"] = name
            reply["checks"][0]["table"] = "Total"
            out, plan, notices, controls = fill(full_book(), reply, inputs)
            self.assertEqual(notices, [], name)
            self.assertEqual([c["status"] for c in controls], ["passed"], name)
            self.assertEqual(cells(out)["cells"]["Data"]["B4"]["v"], float(data[2][1]), name)
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        reply["ranges"][0]["range"] = "Data!A2:B9"
        with self.assertRaises(xt.FillError):
            fill(full_book(), reply, inputs)

    def test_fewer_rows_shrink_the_references_and_delete_the_rest(self):
        (store, inputs), reply, data = mapped(2)
        self.addCleanup(store.close)
        out, plan, notices, controls = fill(full_book(), reply, inputs)
        book = cells(out)
        self.assertEqual(book["cells"]["Sum"]["B1"]["f"], "SUM(Data!B2:B3)")
        self.assertEqual(book["names"]["Vals"], "Data!$B$2:$B$3")
        self.assertNotIn("B4", book["cells"]["Data"])
        self.assertNotIn("A4", book["cells"]["Data"])
        self.assertIn('<autoFilter ref="A1:B3"/>', unzip(out)["xl/worksheets/sheet1.xml"])
        sst = unzip(out)["xl/sharedStrings.xml"]
        for old in ("hétfő", "kedd", "szerda", "W47"):
            self.assertNotIn(old, sst)

    def test_what_cannot_be_moved_for_sure_gives_up(self):
        cases = ((full_book(summary_rows=[(6, [c("B6", 30, f="Data!B4")])]), 2,
                  "reference_not_rewritable"),
                 (full_book(summary_rows=[(6, [c("B6", 30, f="SUM(Data!F2:F4)")])]), 6,
                  "reference_not_rewritable"),
                 (full_book(merge='<mergeCells count="1"><mergeCell ref="A4:B4"/></mergeCells>'),
                  6, "range_not_resizable"))
        for raw, count, reason in cases:
            (store, inputs), reply, _ = mapped(count)
            self.addCleanup(store.close)
            with self.assertRaises(xt.FillError, msg=reason) as caught:
                fill(raw, reply, inputs)
            self.assertEqual(caught.exception.reason, reason)
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        fill(cases[0][0], reply, inputs)    # the same number of rows moves nothing

    def test_a_table_grows_with_its_calculated_column(self):
        table = HEAD + ('<table xmlns="%s" id="1" name="Tbl" displayName="Tbl" ref="A1:C3">'
                        '<autoFilter ref="A1:C3"/><tableColumns count="3"><tableColumn id="1" '
                        'name="Tétel"/><tableColumn id="2" name="Db"/><tableColumn id="3" '
                        'name="Dupla"><calculatedColumnFormula>Tbl[[#This Row],[Db]]*2'
                        '</calculatedColumnFormula></tableColumn></tableColumns></table>' % S)
        raw = workbook([
            ("T", rows((1, [c("A1", 0, t="s"), c("B1", 1, t="s"), c("C1", 2, t="s")]),
                       (2, [c("A2", 3, t="s"), c("B2", 5), c("C2", 10, f="B2*2",
                                                             shared=("0", "C2:C3"))]),
                       (3, [c("A3", 4, t="s"), c("B3", 6), c("C3", 12, shared=("0", None))]))
             + '<tableParts count="1"><tablePart r:id="rId1"/></tableParts>'),
            ("Sum", rows((1, [c("A1", 11, f="SUM(T!B2:B3)")]), (2, [c("A2", 11, f="SUM(Tbl[Db])")])))],
            ["Tétel", "Db", "Dupla", "a", "b"],
            parts=[("xl/tables/table1.xml", SM + "table+xml", table)],
            sheet_rels={1: [("rId1", REL + "table", "../tables/table1.xml")]})
        store, inputs = engine({"tetelek": (["Név", "Darab"], [["x", 1], ["y", 2], ["z", 3],
                                                              ["w", 4]])})
        self.addCleanup(store.close)
        reply = {"ranges": [{"range": "r1", "table": "tetelek",
                             "columns": {"A": "nev", "B": "darab"}}], "cells": []}
        out, plan, notices, _ = fill(raw, reply, inputs)
        book = cells(out)
        self.assertEqual([(book["cells"]["T"]["C%d" % r]["f"], book["cells"]["T"]["C%d" % r]["v"])
                          for r in range(2, 6)],
                         [("B2*2", 2.0), ("B3*2", 4.0), ("B4*2", 6.0), ("B5*2", 8.0)])
        self.assertEqual(book["cells"]["Sum"]["A1"], {"f": "SUM(T!B2:B5)", "v": 10.0})
        self.assertEqual(book["cells"]["Sum"]["A2"], {"f": "SUM(Tbl[Db])", "v": None})
        self.assertIn({"code": "formulas_not_computed", "count": 1}, notices)
        table_xml = unzip(out)["xl/tables/table1.xml"]
        self.assertIn('ref="A1:C5"', table_xml)
        self.assertIn('<autoFilter ref="A1:C5"/>', table_xml)

    def test_shared_formulas_stay_shared_when_the_rows_do_not_change(self):
        raw = workbook([("S", rows(
            (1, [c("A1", 0, t="s"), c("B1", 1, t="s")]),
            (2, [c("A2", 1), c("B2", 2, f="A2*2", shared=("0", "B2:B3"))]),
            (3, [c("A3", 2), c("B3", 4, shared=("0", None))]),
            (4, [c("B4", 6, f="SUM(A2:A3)")])))], ["Db", "Dupla"])
        store, inputs = engine({"db": (["Db"], [[7], [8]])})
        self.addCleanup(store.close)
        out, _, _, _ = fill(raw, {"ranges": [{"range": "r1", "table": "db",
                                              "columns": {"A": "db"}}]}, inputs)
        xml = unzip(out)["xl/worksheets/sheet1.xml"]
        self.assertIn('<f t="shared" si="0"/><v>16</v>', xml)
        self.assertEqual(cells(out)["cells"]["S"]["B4"]["v"], 15.0)

    def test_an_input_the_mapping_cannot_fill_is_emptied_and_said(self):
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        bad = dict(reply, cells=[{"cell": "Sum!B4", "text": "1234"}])
        package = ooxml_guard.check(full_book(), "xlsx")
        model = Model(bad, dict(reply, cells=[{"cell": "Sum!B4", "text": "a 99. hét"}]))
        plan, notices, _, _ = xt.prepare(package, inputs, model, CONF)
        self.assertEqual(len(model.calls), 2)
        self.assertIn("a number must come from an engine table", model.calls[1][1])
        self.assertIsNotNone(model.calls[1][2])
        self.assertIn({"code": "input_cleared", "cells": ["Sum!B4"]}, notices)
        out = xt.write(package, plan, CONF)
        self.assertNotIn("W47", unzip(out)["xl/sharedStrings.xml"])
        self.assertEqual((cells(out)["cells"]["Sum"]["B4"]["v"], cells(out)["cells"]["Sum"]["B5"]["v"]),
                         (None, 0.0))

    def test_a_mapping_is_checked_and_shown_back_once(self):
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        package = ooxml_guard.check(full_book(), "xlsx")
        wrong = {"ranges": [{"range": "r1", "table": "nincs", "columns": {"B": "osszeg"}}],
                 "cells": [{"cell": "Sum!B9", "keep": True}]}
        model = Model("not json", wrong)
        with self.assertRaises(xt.FillError) as caught:
            xt.prepare(package, inputs, model, CONF)
        self.assertEqual((caught.exception.reason, len(model.calls)), ("mapping_failed", 2))
        model = Model(wrong, reply)
        xt.prepare(package, inputs, model, CONF)
        self.assertIn("unknown engine table 'nincs'", model.calls[1][1])
        self.assertIn("'Sum!B9' is not an input cell", model.calls[1][1])
        typed = {"ranges": [{"range": "r1", "table": "napok", "columns": {"B": "nap"}}]}
        model = Model(typed, typed)
        with self.assertRaises(xt.FillError):
            xt.prepare(package, inputs, model, CONF)
        self.assertIn("column B is number", model.calls[1][1])
        hinted = {"ranges": reply["ranges"], "cells": [{"cell": "Sum!B4", "param": "nincs"}]}
        model = Model(hinted, hinted)
        xt.prepare(package, inputs, model, CONF)
        self.assertIn('is {"keep": true}', model.calls[1][1])
        model = Model(dict(reply, ranges=[{"range": "r1", "table": "napok",
                                           "columns": {"B": "nincs_ilyen"}}]), reply)
        xt.prepare(package, inputs, model, CONF)
        self.assertIn("leave the template column out", model.calls[1][1])
        with self.assertRaises(xt.FillError) as caught:
            xt.prepare(package, inputs, Model(reply), dict(CONF, max_rows=2))
        self.assertEqual(caught.exception.reason, "too_many_rows")

    def test_a_control_that_differs_is_listed_not_overwritten(self):
        (store, inputs), reply, data = mapped(3)
        self.addCleanup(store.close)
        reply = dict(reply, checks=[{"cell": "Sum!B1", "table": "napok", "column": "osszeg",
                                     "row": 1}])
        out, _, notices, controls = fill(full_book(), reply, inputs)
        self.assertEqual([(c["status"], c["template_value"], c["engine_value"])
                          for c in controls], [("failed", 303.0, 100)])
        self.assertIn({"code": "control_failed", "cells": ["Sum!B1"]}, notices)
        self.assertEqual(cells(out)["cells"]["Sum"]["B1"]["v"], 303.0)

    def test_the_calculation_chain_goes_and_a_template_becomes_a_workbook(self):
        raw = workbook([("Data", data_sheet()), ("Sum", summary_sheet())], STRINGS,
                       calc_chain=True, template=True)
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        package = ooxml_guard.check(raw, "xlsx", "minta.xltx")
        plan, _, _, _ = xt.prepare(package, inputs, Model(reply), CONF)
        parts = unzip(xt.write(package, plan, CONF))
        self.assertNotIn("xl/calcChain.xml", parts)
        self.assertNotIn("calcChain", parts["[Content_Types].xml"] + parts[
            "xl/_rels/workbook.xml.rels"])
        self.assertIn(SM + "sheet.main+xml", parts["[Content_Types].xml"])
        self.assertIn('<calcPr calcId="191029" fullCalcOnLoad="1"/>', parts["xl/workbook.xml"])

    def test_a_changed_sample_is_not_written_from_an_old_plan(self):
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        _, plan, _, _ = fill(full_book(), reply, inputs)
        plan["blocks"][0]["bottom"] = 5
        with self.assertRaises(xt.FillError) as caught:
            xt.write(ooxml_guard.check(full_book(), "xlsx"), plan, CONF)
        self.assertEqual(caught.exception.reason, "sample_changed")

    TITLE = "Heti jelentés – 47. hét (11.16–11.22)"

    def period_book(self):
        return workbook([("Data", data_sheet()),
                         ("Sum", summary_sheet([(6, [c("A6", len(STRINGS), t="s")])]))],
                        STRINGS + [self.TITLE])

    def test_the_period_of_a_title_follows_the_request_or_the_data(self):
        """R-M17: the earlier period in a text cell never stays."""
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        out, plan, notices, _ = fill(self.period_book(), reply, inputs)
        self.assertEqual(cells(out)["cells"]["Sum"]["A6"]["v"],
                         "Heti jelentés – 48. hét (11.23–11.29)")
        self.assertIn({"code": "period_updated", "cells": ["Sum!A6"]}, notices)
        self.assertNotIn("47. hét", unzip(out)["xl/sharedStrings.xml"])
        # no week in the request: the dates of the result say it
        days = [["2026-11-%d" % day, 1] for day in range(23, 30)]
        store2, by_data = engine({"napok": (["Nap", "Összeg"], [["n", 1]] * 3)},
                                 [{"name": "Napok", "columns": ["Dátum", "Db"],
                                   "keys": ["datum", "db"], "rows": days}])
        self.addCleanup(store2.close)
        out, _, _, _ = fill(self.period_book(), reply, by_data)
        self.assertEqual(cells(out)["cells"]["Sum"]["A6"]["v"],
                         "Heti jelentés – 48. hét (11.23–11.29)")

    def test_a_period_that_cannot_be_told_is_the_placeholder(self):
        store, inputs = engine({"napok": (["Nap", "Összeg"], [["n", 1]] * 3)}, [])
        self.addCleanup(store.close)
        reply = {"ranges": [{"range": "r1", "table": "napok",
                             "columns": {"A": "nap", "B": "osszeg"}}],
                 "cells": [{"cell": "Sum!B4", "keep": True}]}
        out, _, notices, _ = fill(self.period_book(), reply, inputs)
        values = cells(out)["cells"]["Sum"]
        self.assertEqual(values["A6"]["v"], "[TO BE FILLED]")
        self.assertIn({"code": "period_unfilled", "cells": ["Sum!B4", "Sum!A6"]}, notices)
        self.assertEqual(values["B4"]["v"], "[TO BE FILLED]")   # a kept "W47" input too
        self.assertNotIn("47", unzip(out)["xl/sharedStrings.xml"])

    def test_the_forms_of_a_period_are_kept(self):
        import datetime
        import period_text
        days = [datetime.date(2026, 11, 23) + datetime.timedelta(days=n) for n in range(7)]
        period = period_text.Period.of("Heti jelentés", days, "hu")
        for old, new in (("2026-W47", "2026-W48"), ("KW 47 Bericht", "KW 48 Bericht"),
                         ("2026.11.16.", "2026.11.23."), ("16.11.2026-22.11.2026",
                                                          "23.11.2026-29.11.2026"),
                         ("november 16–22.", "november 23–29."), ("Q4 2026", "Q4 2026"),
                         ("A mai jelentés", "A mai jelentés"), ("verzió 2.1", "verzió 2.1")):
            self.assertEqual(period_text.rewrite(old, period, "hu")[0], new, old)
        december = period_text.Period.of("A 2026. decemberi jelentés", [], "hu")
        self.assertEqual(period_text.rewrite("2026. november, IV. negyedév", december, "hu")[0],
                         "2026. december, IV. negyedév")
        self.assertIsNone(period_text.rewrite("47. hét", december, "hu")[0])


class RowInsertTest(unittest.TestCase):
    """E32b: rows inserted or deleted at a range's end; what is below moves."""

    def test_a_total_row_below_moves_down_and_everything_follows(self):
        (store, inputs), reply, data = mapped(6)
        self.addCleanup(store.close)
        reply = dict(reply, checks=reply["checks"] + [
            {"cell": "Data!B5", "table": "t1", "column": "total", "row": 1}])
        out, _, notices, controls = fill(total_book(), reply, inputs)
        total = float(sum(row[1] for row in data))
        book = cells(out)
        sheet, summary = book["cells"]["Data"], book["cells"]["Sum"]
        self.assertEqual([sheet["B%d" % r]["v"] for r in range(2, 8)],
                         [float(row[1]) for row in data])
        self.assertEqual([(sheet["C%d" % r]["f"], sheet["C%d" % r]["v"]) for r in (5, 7)],
                         [("B5*2", 206.0), ("B7*2", 210.0)])
        self.assertEqual([sheet["D%d" % r]["f"] for r in (4, 5, 7)],
                         ["SUM($B$2:B4)", "SUM($B$2:B5)", "SUM($B$2:B7)"])
        self.assertEqual(sheet["D7"]["v"], total)
        self.assertEqual((sheet["A8"]["v"], sheet["B8"], sheet["C8"]["f"]),
                         ("Összesen", {"f": "SUM(B2:B7)", "v": total}, "SUM(C2:C7)"))
        self.assertEqual(sheet["B9"], {"f": "AVERAGE(B2:B7)", "v": total / 6})
        self.assertEqual(sheet["A10"]["v"], "Cím")
        self.assertEqual(summary["B1"], {"f": "Data!B8", "v": total})
        self.assertEqual(summary["B2"], {"f": "MAX(Data!B2:B8)", "v": total})
        self.assertEqual(summary["B3"]["f"], "Data!B2")
        self.assertEqual(book["names"]["Vals"], "Data!$B$2:$B$7")
        self.assertEqual(book["names"]["_xlnm.Print_Area"], "Data!$A$1:$D$10")
        xml = unzip(out)["xl/worksheets/sheet1.xml"]
        for fragment in ('<row r="5" ht="18" customHeight="1">', '<c r="B7" s="2"><v>105</v>',
                         '<row r="8" ht="24" customHeight="1">', '<row r="9" hidden="1">',
                         '<autoFilter ref="A1:B7"/>', '<mergeCell ref="A10:B10"/>',
                         'sqref="B2:B7"', "B2&gt;AVERAGE($B$2:$B$7)", 'sqref="A8:D8"',
                         '$B8&gt;0', 'dataValidation type="decimal" sqref="B2:B7"',
                         '<brk id="10"'):
            self.assertIn(fragment, xml)
        parts = unzip(out)
        self.assertIn("<c:f>Data!$B$2:$B$7</c:f>", parts["xl/charts/chart1.xml"])
        self.assertIn("<xdr:row>13</xdr:row>", parts["xl/drawings/drawing1.xml"])
        self.assertEqual([(c["cell"], c["status"]) for c in controls],
                         [("Sum!B1", "passed"), ("Data!B8", "passed")])
        self.assertNotIn("formulas_not_computed", [n["code"] for n in notices])

    def test_fewer_rows_delete_rows_and_the_total_row_moves_up(self):
        (store, inputs), reply, data = mapped(2)
        self.addCleanup(store.close)
        out, _, _, controls = fill(total_book(), reply, inputs)
        book = cells(out)
        sheet, summary = book["cells"]["Data"], book["cells"]["Sum"]
        self.assertEqual((sheet["A4"]["v"], sheet["B4"]), ("Összesen",
                                                           {"f": "SUM(B2:B3)", "v": 201.0}))
        self.assertEqual((sheet["C3"]["f"], sheet["D3"]["f"], sheet["C4"]["f"]),
                         ("B3*2", "SUM($B$2:B3)", "SUM(C2:C3)"))
        self.assertEqual(sheet["B5"]["f"], "AVERAGE(B2:B3)")
        self.assertEqual(sheet["A6"]["v"], "Cím")
        self.assertEqual(summary["B1"], {"f": "Data!B4", "v": 201.0})
        self.assertEqual(summary["B2"]["f"], "MAX(Data!B2:B4)")
        self.assertEqual(book["names"]["_xlnm.Print_Area"], "Data!$A$1:$D$6")
        xml = unzip(out)["xl/worksheets/sheet1.xml"]
        for fragment in ('<row r="4" ht="24" customHeight="1">', '<row r="5" hidden="1">',
                         '<mergeCell ref="A6:B6"/>', 'sqref="A4:D4"', '<brk id="6"',
                         'dataValidation type="decimal" sqref="B2:B3"'):
            self.assertIn(fragment, xml)
        self.assertIn("<xdr:row>9</xdr:row>", unzip(out)["xl/drawings/drawing1.xml"])
        self.assertNotIn("szerda", unzip(out)["xl/sharedStrings.xml"])
        self.assertEqual([c["status"] for c in controls], ["passed"])

    def test_a_table_with_a_totals_row_grows_over_what_is_below(self):
        table = HEAD + ('<table xmlns="%s" id="1" name="Tbl" displayName="Tbl" ref="A1:C4" '
                        'totalsRowCount="1"><autoFilter ref="A1:C3"/><tableColumns count="3">'
                        '<tableColumn id="1" name="Tétel" totalsRowLabel="Összesen"/>'
                        '<tableColumn id="2" name="Db" totalsRowFunction="sum"/><tableColumn '
                        'id="3" name="Dupla"><calculatedColumnFormula>Tbl[[#This Row],[Db]]*2'
                        '</calculatedColumnFormula></tableColumn></tableColumns></table>' % S)
        raw = workbook([
            ("T", rows((1, [c("A1", 0, t="s"), c("B1", 1, t="s"), c("C1", 2, t="s")]),
                       (2, [c("A2", 3, t="s"), c("B2", 5), c("C2", 10, f="B2*2")]),
                       (3, [c("A3", 4, t="s"), c("B3", 6), c("C3", 12, f="B3*2")]),
                       (4, [c("A4", 5, t="s"), c("B4", 11, f="SUBTOTAL(109,Tbl[Db])")]),
                       (6, [c("A6", 6, t="s")]))
             + '<tableParts count="1"><tablePart r:id="rId1"/></tableParts>'),
            ("Sum", rows((1, [c("A1", 11, f="T!B4")])))],
            ["Tétel", "Db", "Dupla", "a", "b", "Összesen", "Megjegyzés"],
            parts=[("xl/tables/table1.xml", SM + "table+xml", table)],
            sheet_rels={1: [("rId1", REL + "table", "../tables/table1.xml")]})
        store, inputs = engine({"tetelek": (["Név", "Darab"], [["x", 1], ["y", 2], ["z", 3],
                                                              ["w", 4]])})
        self.addCleanup(store.close)
        reply = {"ranges": [{"range": "r1", "table": "tetelek",
                             "columns": {"A": "nev", "B": "darab"}}], "cells": []}
        out, _, _, _ = fill(raw, reply, inputs)
        book = cells(out)["cells"]
        self.assertEqual([book["T"]["C%d" % r]["f"] for r in range(2, 6)],
                         ["B2*2", "B3*2", "B4*2", "B5*2"])
        self.assertEqual((book["T"]["A6"]["v"], book["T"]["B6"]["f"], book["T"]["A8"]["v"]),
                         ("Összesen", "SUBTOTAL(109,Tbl[Db])", "Megjegyzés"))
        self.assertEqual(book["Sum"]["A1"]["f"], "T!B6")
        table_xml = unzip(out)["xl/tables/table1.xml"]
        self.assertIn('ref="A1:C6"', table_xml)
        self.assertIn('<autoFilter ref="A1:C5"/>', table_xml)

    def test_what_cannot_be_moved_for_sure_falls_back(self):
        cases = (
            ("indirect", total_book(sum_rows=[(9, [c("B9", 10, f='INDIRECT("Data!B2")')])]), 6,
             "reference_not_rewritable"),
            ("offset", total_book(names=[("Dyn", "OFFSET(Data!$B$2,0,0,3,1)", None)]), 2,
             "reference_not_rewritable"),
            ("into deleted rows", total_book(sum_rows=[(9, [c("B9", 30, f="Data!D4")])]), 2,
             "reference_not_rewritable"),
            ("merged across", total_book(merges=("A4:A5",)), 6, "range_not_resizable"),
            ("merged in the last row", total_book(merges=("A7:B7", "A4:B4")), 6,
             "range_not_resizable"),
            ("formula column without a pattern", total_book(c4="B4*3"), 6,
             "range_not_resizable"),
            ("beside the deleted rows", total_book(e4=7), 2, "range_not_resizable"),
            ("array formula", total_book(e4_array=True), 6, "range_not_resizable"))
        for name, raw, count, reason in cases:
            (store, inputs), reply, _ = mapped(count)
            self.addCleanup(store.close)
            with self.assertRaises(xt.FillError, msg=name) as caught:
                fill(raw, reply, inputs)
            self.assertEqual(caught.exception.reason, reason, name)
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        fill(cases[0][1], reply, inputs)       # no row moves: nothing to rewrite
        (store, inputs), reply, _ = mapped(6)
        self.addCleanup(store.close)
        record = sample_fill.prepare("/d/m.xlsx", cases[0][1], inputs, Model(reply), CONF)
        self.assertEqual((record["status"], record["notices"]),
                         ("fallback", [{"code": "template_fallback",
                                        "reason": "reference_not_rewritable"}]))

    def test_the_weekly_case_with_a_total_row_grows_and_shrinks(self):
        rng = template_set.random.Random(7)
        old = template_set._week(rng, template_set.dt.date(2026, 11, 16), 1_200_000, 2_400_000)
        new = template_set._week(rng, template_set.dt.date(2026, 11, 23), 1_300_000, 2_600_000)
        for old_days, new_days in ((5, 7), (7, 5)):
            raw, _ = template_set._weekly_book("2026-W47", old[:old_days], total_row=True)
            days = new[:new_days]
            data = [[r["date"].isoformat(), r["revenue"], r["cost"], r["orders"]] for r in days]
            revenue = sum(r["revenue"] for r in days)
            result = [{"name": "Heti", "table": "q", "columns": ["Bevétel"],
                       "keys": ["bevetel"], "rows": [[revenue]]}]
            store, inputs = engine({"w48": (["Dátum", "Bevétel", "Költség", "Rendelések"],
                                            data)}, result, request="Töltsd ki a W48 adataival")
            self.addCleanup(store.close)
            reply = {"ranges": [{"range": "r1", "table": "w48", "columns": {
                "A": "datum", "C": "bevetel", "D": "koltseg", "E": "Rendelések"}}],
                "cells": [{"cell": "Paraméterek!B1", "text": "2026-W48"},
                          {"cell": "Paraméterek!B2", "keep": True}],
                "checks": [{"cell": "Összesítő!B5", "table": "t1", "column": "Bevétel",
                            "row": 1}]}
            out, _, _, controls = fill(raw, reply, inputs)
            book = cells(out)["cells"]
            total, last = new_days + 2, new_days + 1
            daily, summary = book["Napi adatok"], book["Összesítő"]
            self.assertEqual(daily["A%d" % total]["v"], "Összesen")
            self.assertEqual(daily["C%d" % total], {"f": "SUM(C2:C%d)" % last,
                                                     "v": float(revenue)})
            self.assertEqual(summary["B5"], {"f": "'Napi adatok'!C%d" % total,
                                             "v": float(revenue)})
            self.assertEqual(summary["B9"]["f"], "AVERAGE('Napi adatok'!C2:C%d)" % last)
            self.assertAlmostEqual(summary["B9"]["v"], revenue / new_days)
            self.assertEqual(cells(out)["names"]["Heti_bevetel"],
                             "'Napi adatok'!$C$2:$C$%d" % last)
            self.assertEqual([c["status"] for c in controls], ["passed"])
            self.assertNotIn("A%d" % (total + 1), daily)


class SampleFillTest(unittest.TestCase):
    def test_settings_fail_safe(self):
        self.assertEqual(sample_fill.settings({}), {"enabled": True, "max_rows": 5000})
        self.assertFalse(sample_fill.settings({"ADAPTER_TEMPLATE_FILL": "off"})["enabled"])
        self.assertFalse(sample_fill.settings({"ADAPTER_TEMPLATE_FILL": "maybe"})["enabled"])
        self.assertEqual(sample_fill.settings({"ADAPTER_TEMPLATE_MAX_ROWS": "0"})["max_rows"],
                         5000)
        self.assertEqual(sample_fill.settings({"ADAPTER_TEMPLATE_MAX_ROWS": "40"})["max_rows"], 40)

    def test_the_suggestion_reads_names_folders_and_template_types(self):
        suggest = sample_fill.suggest
        self.assertEqual(suggest(["/d/adat/W48.xlsx", "/d/Minta/W47.xlsx"]),
                         {"path": "/d/Minta/W47.xlsx", "by": "folder"})
        self.assertEqual(suggest(["/d/Minta/W47.xlsx", "/d/x/Heti SABLON.docx"])["by"], "name")
        self.assertEqual(suggest(["/d/x/Heti SABLON.docx", "/d/x/a.xltx"])["by"], "extension")
        for name in ("Vorlage_2026.pptx", "skabelon.xlsx", "Templates/a.xlsx", "Mintája.docx"):
            self.assertIsNotNone(suggest(["/d/" + name]), name)
        self.assertIsNone(suggest(["/d/sablon/a.csv", "/d/mintavetel/b.pdf", "/d/a.xlsx"]))

    def test_a_request_on_its_sample_takes_the_only_suggested_file(self):
        """V5: the base path (no sample named) fills the sample when the request asks for it."""
        files = ["/d/adat/W48.xlsx", "/d/Minta/W47.xlsx"]
        for query in ("Töltsd ki a heti pénzügyi jelentést a W48 adataival a W47-es minta "
                      "szerint.", "Készítsd el a W48-as riportot a sablon alapján",
                      "A W48 adatait írd be a mintába", "Töltsd ki a mintát a W48 adataival",
                      "Frissítsd a W47-es sablont a W48 adataival",
                      "Fill in the template with the W48 figures",
                      "Make the weekly report based on the W47 template",
                      "Fülle die Vorlage mit den Daten von KW 48 aus",
                      "Lav ugerapporten efter skabelonen"):
            self.assertEqual(sample_fill.requested_sample(query, files),
                             {"path": "/d/Minta/W47.xlsx", "by": "folder"}, query)
        for query in ("Töltsd ki a W48 adataival", "Hasonlítsd össze a W47-es mintát a W48-cal",
                      "Számold ki a selejtarányt a mintavétel alapján",
                      "Egyeztesd az azonosítót és időszakot a HR-lista és a jelenlét között; "
                      "készíts átadásra előkészített csomagot és kivétellistát.",
                      "Mi a bruttó összeg a W47-es sablonban?"):
            self.assertIsNone(sample_fill.requested_sample(query, files), query)
        query = "Töltsd ki a mintát"
        self.assertIsNone(sample_fill.requested_sample(query, ["/d/a.xlsx", "/d/b.csv"]))
        # two files of the same rank: the user chooses, the box only suggests
        self.assertIsNone(sample_fill.requested_sample(
            query, ["/d/minta/a.xlsx", "/d/minta/b.xlsx", "/d/c.csv"]))
        self.assertEqual(sample_fill.requested_sample(
            query, ["/d/minta/a.xlsx", "/d/minta/Heti_minta.xlsx"])["by"], "name")

    def test_what_is_not_filled_falls_back_with_its_notice(self):
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        raw = full_book()
        off = sample_fill.prepare("/d/m.xlsx", raw, inputs, Model(reply), {"enabled": False})
        self.assertEqual((off["status"], off["notices"]), ("fallback", [{"code": FILL_OFF}]))
        with patch.dict(sample_fill.FILLERS, clear=True, xlsx="xlsx_template"):
            docx = sample_fill.prepare("/d/m.docx", b"x", inputs, Model(reply), CONF)
        self.assertEqual(docx["notices"], [{"code": "template_unsupported_format",
                                            "format": "docx"}])
        broken = sample_fill.prepare("/d/m.xlsx", b"PK no zip", inputs, Model(reply), CONF)
        self.assertEqual(broken["notices"][0]["code"], "template_invalid")
        gave_up = sample_fill.prepare("/d/m.xlsx", raw, inputs, Model("no"), CONF)
        self.assertEqual(gave_up["notices"], [{"code": "template_fallback",
                                               "reason": "mapping_failed"}])
        done = sample_fill.prepare("/d/m.xlsx", raw, inputs, Model(reply), CONF)
        self.assertEqual(done["status"], "filled")
        self.assertNotIn("plan", sample_fill.view(done))
        out = sample_fill.write(done, raw, CONF)
        self.assertEqual(cells(out)["cells"]["Sum"]["B1"]["v"], 303.0)
        with self.assertRaises(sample_fill.SampleChanged):
            sample_fill.write(done, raw + b" ", CONF)

    def test_a_cancelled_model_call_is_not_a_fallback(self):
        (store, inputs), _, _ = mapped(3)
        self.addCleanup(store.close)

        class Cancelled(Exception):
            code = "cancelled"

        def model(*args, **kwargs):
            raise Cancelled()

        with self.assertRaises(Cancelled):
            sample_fill.prepare("/d/m.xlsx", full_book(), inputs, model, CONF)


FILL_OFF = sample_fill.FILL_OFF


if __name__ == "__main__":
    unittest.main()
