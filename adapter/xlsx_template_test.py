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

    def test_fewer_rows_shrink_the_references_and_empty_the_rest(self):
        (store, inputs), reply, data = mapped(2)
        self.addCleanup(store.close)
        out, plan, notices, controls = fill(full_book(), reply, inputs)
        book = cells(out)
        self.assertEqual(book["cells"]["Sum"]["B1"]["f"], "SUM(Data!B2:B3)")
        self.assertEqual(book["names"]["Vals"], "Data!$B$2:$B$3")
        self.assertEqual(book["cells"]["Data"]["B4"]["v"], None)
        self.assertEqual(book["cells"]["Data"]["A4"]["v"], None)
        self.assertIn('<autoFilter ref="A1:B3"/>', unzip(out)["xl/worksheets/sheet1.xml"])
        sst = unzip(out)["xl/sharedStrings.xml"]
        for old in ("hétfő", "kedd", "szerda", "W47"):
            self.assertNotIn(old, sst)

    def test_what_cannot_be_moved_for_sure_gives_up(self):
        below = [(7, [c("A7", 5, t="s"), c("B7", 60, f="SUM(B2:B4)")])]
        cases = ((full_book(below=below), 6, "range_not_resizable"),
                 (full_book(merge='<mergeCells count="1"><mergeCell ref="A6:B6"/></mergeCells>'),
                  6, "range_not_resizable"),
                 (full_book(summary_rows=[(6, [c("B6", 30, f="Data!B4")])]), 2,
                  "reference_not_rewritable"),
                 (full_book(summary_rows=[(6, [c("B6", 0, f="Data!B6")])]), 6,
                  "reference_not_rewritable"))
        for raw, count, reason in cases:
            (store, inputs), reply, _ = mapped(count)
            self.addCleanup(store.close)
            with self.assertRaises(xt.FillError, msg=reason) as caught:
                fill(raw, reply, inputs)
            self.assertEqual(caught.exception.reason, reason)
        (store, inputs), reply, _ = mapped(3)
        self.addCleanup(store.close)
        fill(full_book(below=below), reply, inputs)    # the same number of rows fits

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
