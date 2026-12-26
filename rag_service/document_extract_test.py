"""Structured extraction (A2): generated files in, text and engine-ready tables out.

    python -m unittest document_extract_test
"""
import atexit
import base64
import datetime
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from unittest.mock import patch

os.environ.setdefault("VIVESEC_BACKEND", "fallback")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "poc"))
sys.path.insert(0, HERE)

import document_extract as de  # noqa: E402
import extract  # noqa: E402

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None
try:
    import docx
except ImportError:  # pragma: no cover
    docx = None
try:
    import pptx
except ImportError:  # pragma: no cover
    pptx = None


def _save(workbook):
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _store_formula_values(raw, values):
    """Writes a cached result next to formulas, as Excel does on save
    (openpyxl writes formulas without one). values: {formula text: result}."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename.startswith("xl/worksheets/"):
                for formula, result in values.items():
                    tag = ("<f>%s</f>" % formula).encode()
                    data = re.sub(re.escape(tag) + rb"(?:<v\s*/>|<v></v>)?",
                                  tag + ("<v>%s</v>" % result).encode(), data)
            target.writestr(info, data)
    return out.getvalue()


def _table(doc, name):
    return next(t for t in doc["tables"] if t["name"] == name)


def _codes(doc):
    return [w["code"] for w in doc["warnings"]]


@unittest.skipIf(openpyxl is None, "openpyxl is not installed")
class WorkbookTest(unittest.TestCase):
    def _report(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sales"
        ws["A1"] = "Quarterly report 2026"
        ws.merge_cells("A1:E1")
        ws["A2"] = "Prepared by Finance"
        ws.append(["Region", "Date", "Units", "Price", "Share"])           # row 3
        ws.append(["North", datetime.datetime(2026, 1, 15), 10, 2.5, 0.256])
        ws.append(["South", datetime.datetime(2026, 2, 1, 13, 30), 7, 3.25, 0.5])
        ws.append([])                                                        # row 6 empty
        ws.append(["East", datetime.datetime(2026, 3, 1), 4, "#DIV/0!", 0.244])
        ws.append(["Összesen", None, 21, None, 1])
        for row in range(4, 9):
            ws.cell(row, 5).number_format = "0.0%"
        ws.append([])
        ws.append(["Source: internal ledger"])                               # row 10
        return wb

    def test_sheet_becomes_typed_table_with_notes_and_row_numbers(self):
        doc = de.extract_document(_save(self._report()), "/drive/q1 report.xlsx")
        self.assertEqual(doc["format"], "xlsx")
        table = _table(doc, "q1 report Sales")
        self.assertEqual(table["header"], ["Region", "Date", "Units", "Price", "Share"])
        self.assertEqual(table["row_numbers"], [4, 5, 7, 8])
        self.assertEqual(table["rows"][0],
                         ["North", datetime.datetime(2026, 1, 15), 10, 2.5, 0.256])
        self.assertEqual(table["rows"][1][1], datetime.datetime(2026, 2, 1, 13, 30))
        self.assertIsNone(table["rows"][2][3], "an error value becomes an empty cell")
        source = table["source"]
        self.assertEqual(source["header_row"], 3)
        self.assertEqual(source["notes"], ["Quarterly report 2026", "Prepared by Finance"])
        self.assertEqual(source["footnotes"], ["Source: internal ledger"])
        self.assertEqual(source["percent_columns"], ["E"])
        self.assertEqual(source["columns"], ["A", "B", "C", "D", "E"])
        self.assertFalse(table["truncated"])
        warnings = {w["code"]: w for w in doc["warnings"]}
        self.assertEqual(warnings["error_values"]["cells"], ["D7"])
        self.assertEqual(warnings["possible_total_rows"]["rows"], ["8"])

    def test_merged_cells_fill_the_data_and_make_a_two_level_header(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Plan"
        ws["A1"], ws["B1"] = "Item", "Revenue"
        ws["B2"], ws["C2"] = "Plan", "Actual"
        ws.merge_cells("A1:A2")
        ws.merge_cells("B1:C1")
        ws.append(["Licences", 100, 90])
        ws.append(["Support", 50, 55])
        ws["D3"], ws["D4"] = "Budapest", None
        ws.merge_cells("D3:D4")
        ws["D2"] = "Site"
        doc = de.extract_document(_save(wb), "plan.xlsx")
        table = _table(doc, "plan Plan")
        self.assertEqual(table["header"], ["Item", "Revenue Plan", "Revenue Actual", "Site"])
        self.assertEqual(table["source"]["header_row"], 2)
        self.assertEqual(table["rows"], [["Licences", 100, 90, "Budapest"],
                                         ["Support", 50, 55, "Budapest"]])

    def test_a_pivots_years_over_or_under_its_measures_name_the_columns(self):
        # 45/2 (AG2): an SAP pivot writes its years (numbers) over the measures, unmerged
        # and only over the first column of each year, in any order; or the measure over
        # the years. The header is the measure row; the years named no column before.
        def sheet(title, top, bottom, merge=None):
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = title
            ws.append(["Forgalom vevőkörzet szerint"])
            ws.append(top)
            ws.append(bottom)
            if merge:
                ws.merge_cells(merge)
            ws.append(["BUDAPEST", "Tető Kft.", 300, 120, 100, 33.3])
            ws.append(["PEST", "Ház Bt.", 200, 80, 70, 35.0])
            ws.append(["Összeredmény", None, 500, 200, 170, 34.0])
            return de.extract_document(_save(wb), "f.xlsx")["tables"][0]

        reverse = sheet("COM", [None, None, 2023, 2022, None, None],
                        ["Vevőkörzet", "Megrendelő", "Évérték", "Azonos időszak", "Évérték",
                         "2023/2022 évérték arány"])
        self.assertEqual(reverse["header"], [
            "Vevőkörzet", "Megrendelő", "2023 Évérték", "2022 Azonos időszak", "2022 Évérték",
            "2023/2022 évérték arány"])
        self.assertEqual(reverse["source"]["notes"], ["Forgalom vevőkörzet szerint"])
        self.assertEqual(reverse["row_numbers"], [4, 5, 6])
        merged = sheet("Bramac", [None, None, "2022", None, "2023", None],
                       ["Vevőkörzet", "Megrendelő", "Évérték", "Azonos időszak", "Évérték",
                        "Arány"], merge="C2:D2")
        self.assertEqual(merged["header"][2:5], ["2022 Évérték", "2022 Azonos időszak",
                                                 "2023 Évérték"])
        under = sheet("Villas", ["Vevőkörzet", "Megrendelő", "Nettó árbevétel", None, None,
                                 None],
                      [None, None, 2023, "2022.01.01-2022.12.03", 2022, "2023/2022 arány"])
        self.assertEqual(under["header"], [
            "Vevőkörzet", "Megrendelő", "Nettó árbevétel 2023",
            "Nettó árbevétel 2022.01.01-2022.12.03", "Nettó árbevétel 2022",
            "Nettó árbevétel 2023/2022 arány"])
        self.assertEqual(under["row_numbers"], [4, 5, 6])
        # a title over the label columns, or a header whose first row holds figures, stays
        plain = sheet("Plain", ["Kimutatás 2023", None, None, None, None, None],
                      ["Vevőkörzet", "Megrendelő", "A", "B", "C", "D"])
        self.assertEqual(plain["header"], ["Vevőkörzet", "Megrendelő", "A", "B", "C", "D"])
        self.assertEqual(plain["source"]["notes"],
                         ["Forgalom vevőkörzet szerint", "Kimutatás 2023"])

    def test_sheets_notes_hidden_and_empty(self):
        wb = self._report()
        notes = wb.create_sheet("Notes")
        notes["A1"] = "All figures are net."
        notes["A2"] = "Approved 2026-04-02."
        wb.create_sheet("Empty")
        hidden = wb.create_sheet("Rates")
        hidden.append(["Code", "Rate"])
        hidden.append(["EUR", 395.5])
        hidden.sheet_state = "hidden"
        doc = de.extract_document(_save(wb), "q1.xlsx")
        self.assertEqual([t["name"] for t in doc["tables"]], ["q1 Sales", "q1 Rates"])
        self.assertTrue(_table(doc, "q1 Rates")["source"]["hidden"])
        self.assertEqual(_table(doc, "q1 Rates")["source"]["sheet_index"], 4)
        self.assertIn("Sheet: Notes\nAll figures are net.\nApproved 2026-04-02.", doc["text"])
        self.assertNotIn("Empty", doc["text"])

    def test_formulas_use_the_stored_value_and_report_a_missing_one(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Calc"
        ws.append(["Item", "Net", "Gross"])
        ws.append(["A", 10, "=B2*1.27"])
        ws.append(["B", 20, "=B3*1.27"])
        raw = _store_formula_values(_save(wb), {"B2*1.27": "12.7"})
        doc = de.extract_document(raw, "calc.xlsx")
        table = _table(doc, "calc Calc")
        self.assertEqual(table["rows"], [["A", 10, 12.7], ["B", 20, None]])
        missing = next(w for w in doc["warnings"] if w["code"] == "formula_without_value")
        self.assertEqual(missing["cells"], ["C3"])

    def test_row_limit_is_shared_and_reported(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "One"
        ws.append(["Id", "Name"])
        for i in range(5):
            ws.append([i, "n%d" % i])
        two = wb.create_sheet("Two")
        two.append(["Id", "Name"])
        two.append([9, "x"])
        doc = de.extract_document(_save(wb), "big.xlsx", max_rows=3)
        one = _table(doc, "big One")
        self.assertEqual((len(one["rows"]), one["rows_total"], one["truncated"]), (3, 5, True))
        two = _table(doc, "big Two")
        self.assertEqual((two["rows"], two["rows_total"], two["truncated"]), ([], 1, True))
        self.assertTrue(doc["truncated"])
        self.assertEqual(_codes(doc).count("rows_truncated"), 2)

    def test_repeated_header_rows_are_removed(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Export"
        ws.append(["Id", "Name"])
        ws.append([1, "a"])
        ws.append(["Id", "Name"])
        ws.append([2, "b"])
        doc = de.extract_document(_save(wb), "export.xlsx")
        table = _table(doc, "export Export")
        self.assertEqual(table["row_numbers"], [2, 4])
        self.assertEqual(next(w for w in doc["warnings"]
                              if w["code"] == "repeated_header_removed")["rows"], [3])

    def test_damaged_too_large_and_bomb(self):
        with self.assertRaises(de.ExtractionError) as caught:
            de.extract_document(b"PK\x03\x04 not really", "broken.xlsx")
        self.assertNotIsInstance(caught.exception, de.TooLarge)
        raw = _save(self._report())
        with patch.object(de, "MAX_BYTES", len(raw) - 1), self.assertRaises(de.TooLarge):
            de.extract_document(raw, "q1.xlsx")
        with patch.object(de, "MAX_BYTES", len(raw)), patch.object(de, "UNPACK_RATIO", 1), \
                self.assertRaises(de.TooLarge):
            de.extract_document(raw, "q1.xlsx")


class DelimitedAndTextTest(unittest.TestCase):
    def test_csv_with_title_hungarian_numbers_and_cp1250(self):
        text = "Árlista 2026\n\nCikk;Ár;Menny\nalma;1 200,50;3\n\nkörte;800;\n"
        doc = de.extract_document(text.encode("cp1250"), "arlista.csv")
        table = _table(doc, "arlista")
        self.assertEqual(table["header"], ["Cikk", "Ár", "Menny"])
        self.assertEqual(table["row_numbers"], [4, 6])
        self.assertEqual(table["rows"], [["alma", "1 200,50", "3"], ["körte", "800", None]])
        self.assertEqual(table["source"]["notes"], ["Árlista 2026"])

    def test_csv_without_header_stays_text(self):
        doc = de.extract_document(b"1;2\n3;4\n", "numbers.csv")
        self.assertEqual(doc["tables"], [])
        self.assertEqual(doc["text"], "1;2\n3;4")

    def test_pdf_is_text_only(self):
        with patch.object(extract, "_extract_pdf", return_value="page one\fpage two"):
            doc = de.extract_document(b"%PDF-1.7", "scan.pdf")
        self.assertEqual((doc["text"], doc["tables"], _codes(doc)),
                         ("page one\fpage two", [], ["text_only"]))
        with patch.object(extract, "_extract_pdf", return_value="\f"):
            doc = de.extract_document(b"%PDF-1.7", "scan.pdf")
        self.assertEqual(_codes(doc), ["no_text_layer", "text_only"])

    def test_pdf_text_and_table_share_one_layout_pass(self):
        lines = [
            (62, 614, 139, 626, "Service"),
            (306, 614, 359, 626, "Fee"),
            (62, 601, 226, 613, "Examination"),
            (306, 601, 359, 613, "26 000 Ft"),
        ]

        def parse(raw, path, on_page=None):
            on_page(object(), lines)
            return "Service\nFee\nExamination\n26 000 Ft\f"

        with patch.object(extract, "_extract_pdf", side_effect=parse) as reader:
            doc = de.extract_document(b"%PDF-1.7", "ar.pdf")
        reader.assert_called_once()
        self.assertEqual(doc["text"], "Service\nFee\nExamination\n26 000 Ft")
        self.assertEqual(doc["tables"][0]["rows"], [["Examination", "26 000 Ft"]])

    def test_pdf_aligned_columns_become_a_table(self):
        page = [
            (62, 614, 139, 626, "Szolgáltatás"),
            (306, 614, 359, 626, "Díj"),
            (62, 601, 226, 613, "Kardiológiai vizsgálat"),
            (306, 601, 359, 613, "26 000 Ft"),
            (62, 588, 182, 600, "Hasi ultrahang"),
            (306, 588, 359, 600, "18 500 Ft"),
        ]
        blocks = de._pdf_table_blocks([(1, page)])
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0][1], [
            ([62, 306], ["Szolgáltatás", "Díj"]),
            ([62, 306], ["Kardiológiai vizsgálat", "26 000 Ft"]),
            ([62, 306], ["Hasi ultrahang", "18 500 Ft"]),
        ])

    def test_pdf_unaligned_prose_is_not_a_table(self):
        page = [
            (62, 700, 200, 712, "Kedves Betegünk!"),
            (400, 700, 500, 712, "Pécs"),
            (62, 680, 210, 692, "Üdvözlettel"),
            (350, 680, 500, 692, "Orvosi igazgató"),
        ]
        self.assertEqual(de._pdf_table_blocks([(1, page)]), [])

    def test_unsupported_type(self):
        with self.assertRaises(de.UnsupportedFormat):
            de.extract_document(b"\x89PNG", "photo.png")


@unittest.skipIf(docx is None, "python-docx is not installed")
class WordTest(unittest.TestCase):
    @staticmethod
    def _table(document, rows, bold_header=False, bold_first_column=False):
        table = document.add_table(rows=len(rows), cols=len(rows[0]))
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                run = table.cell(r, c).paragraphs[0].add_run(value)
                run.bold = (bold_header and r == 0) or (bold_first_column and c == 0)
        return table

    def test_price_lists_come_out_as_separate_tables_with_context(self):
        document = docx.Document()
        document.add_paragraph("Framework contracts and price lists")
        for supplier, items, note in (
                ("TisztaTech Kft.", [("Napi takarítás", "18 000"), ("Kéztörlő karton", "6 500")],
                 "Indexálás 2026-01-01-től 3,5%."),
                ("LogiTrans Kft.", [("Raklapfuvar", "38 000")], "Fix ár.")):
            document.add_paragraph(supplier)
            self._table(document, [("Tétel", "Egységár 2025 HUF")] + list(items), bold_header=True)
            document.add_paragraph(note)
        document.add_paragraph("The offer below was received in writing; it is valid for thirty "
                               "days from the date of issue.")
        self._table(document, [("Egységár", "1 390 HUF/db"), ("Fuvar", "díjmentes")],
                    bold_first_column=True)
        self._table(document, [("Only one row", "here")])
        doc = de.extract_document(_save(document), "arlistak.docx")
        names = [t["name"] for t in doc["tables"]]
        self.assertEqual(names, ["arlistak TisztaTech Kft.", "arlistak LogiTrans Kft.",
                                 "arlistak table 3"])
        first = doc["tables"][0]
        self.assertEqual(first["header"], ["Tétel", "Egységár 2025 HUF"])
        self.assertEqual(first["rows"], [["Napi takarítás", "18 000"], ["Kéztörlő karton", "6 500"]])
        self.assertEqual(first["row_numbers"], [2, 3])
        self.assertEqual(first["source"]["context_before"],
                         ["Framework contracts and price lists", "TisztaTech Kft."])
        self.assertEqual(first["source"]["context_after"][0], "Indexálás 2026-01-01-től 3,5%.")
        key_value = doc["tables"][2]
        self.assertEqual(key_value["header"], [None, None])
        self.assertEqual(key_value["rows"][0], ["Egységár", "1 390 HUF/db"])
        self.assertIn("[Table 1: TisztaTech Kft.]", doc["text"])
        self.assertIn("Only one row | here", doc["text"])

    def test_merged_cells_and_plain_header(self):
        document = docx.Document()
        table = self._table(document, [("Name", "Role", "Site"), ("Kiss", "Lead", "Pécs"),
                                       ("Nagy", "Dev", "")])
        table.cell(1, 2).merge(table.cell(2, 2))
        doc = de.extract_document(_save(document), "team.docx")
        table = doc["tables"][0]
        self.assertEqual(table["header"], ["Name", "Role", "Site"])
        self.assertEqual(table["rows"], [["Kiss", "Lead", "Pécs"], ["Nagy", "Dev", "Pécs"]])

    def test_damaged(self):
        with self.assertRaises(de.ExtractionError):
            de.extract_document(b"not a zip", "contract.docx")


@unittest.skipIf(pptx is None, "python-pptx is not installed")
class PowerPointTest(unittest.TestCase):
    def test_table_with_slide_title_and_merged_cells(self):
        from pptx.util import Inches
        presentation = pptx.Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = "Budget 2026"
        shape = slide.shapes.add_table(3, 3, Inches(1), Inches(2), Inches(6), Inches(2))
        cells = [("Team", "Q1", "Q2"), ("Ops", "10", "12"), ("Dev", "8", "")]
        for r, values in enumerate(cells):
            for c, value in enumerate(values):
                shape.table.cell(r, c).text = value
        shape.table.cell(1, 2).merge(shape.table.cell(2, 2))
        doc = de.extract_document(_save(presentation), "deck.pptx")
        table = doc["tables"][0]
        self.assertEqual(table["name"], "deck Budget 2026")
        self.assertEqual(table["header"], ["Team", "Q1", "Q2"])
        self.assertEqual(table["rows"], [["Ops", "10", "12"], ["Dev", "8", "12"]])
        self.assertEqual((table["source"]["slide"], table["source"]["slide_title"]),
                         (1, "Budget 2026"))
        self.assertTrue(doc["text"].startswith("Slide 1: Budget 2026"))


@unittest.skipIf(openpyxl is None, "openpyxl is not installed")
class EngineContractTest(unittest.TestCase):
    """The JSON the endpoint returns loads into the adapter's table engine
    with the cell types intact."""

    @staticmethod
    def _tablestore():
        adapter = os.path.join(os.path.dirname(HERE), "adapter")
        if adapter not in sys.path:
            sys.path.append(adapter)        # tablestore imports summary_rows from there
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "tablestore", os.path.join(adapter, "tablestore.py"))
        tablestore = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tablestore)
        return tablestore

    def test_tables_load_typed(self):
        tablestore = self._tablestore()
        wb = WorkbookTest()._report()
        doc = json.loads(json.dumps(de.to_json(de.extract_document(_save(wb), "q1.xlsx"))))
        store = tablestore.TableStore()
        self.addCleanup(store.close)
        table = doc["tables"][0]
        self.assertEqual(table["rows"][0][1], "2026-01-15")
        self.assertEqual(table["rows"][1][1], "2026-02-01 13:30:00")
        entry = store.load(table["name"], table["header"], table["rows"],
                           source=table["source"], row_numbers=table["row_numbers"])
        types = {column["original"]: column["type"] for column in entry["columns"]}
        self.assertEqual((types["Units"], types["Price"], types["Share"]),
                         ("number", "number", "number"))
        result = store.query("SELECT _row, units FROM %s WHERE units > 5 ORDER BY _row"
                             % entry["name"])
        self.assertEqual(result["rows"], [[4, 10], [5, 7], [8, 21]])

    def _load(self, wb, name):
        """R-K2: a generated export through the endpoint's JSON into the engine, as
        a work pack loads it."""
        tablestore = self._tablestore()
        doc = json.loads(json.dumps(de.to_json(de.extract_document(_save(wb), name))))
        store = tablestore.TableStore()
        self.addCleanup(store.close)
        entries = [store.load(t["name"], t["header"], t["rows"], source=t["source"],
                              row_numbers=t["row_numbers"], summaries=True,
                              levels=t.get("row_levels")) for t in doc["tables"]]
        return doc, store, entries

    def test_pivot_export_with_subtotals_grand_total_and_a_partner_called_total(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Forgalom"
        ws.append(["Forgalmak 2022-2023 (SAP export)"])
        ws.append(["Partner", "Termék", "Forgalom 2022", "Forgalom 2023"])     # row 2
        ws.append(["Bramac", "Cserép", 1000, 600])
        ws.append([None, "Kúp", 200.5, 100])
        ws.append(["Bramac Összeg", None, 1200.5, 700])
        ws.append(["Total Kft.", "Lemez", 300, 280])
        ws.append([None, "Szalag", 50, 20])
        ws.append(["Total Kft. Összeg", None, 350, 300])
        ws.append(["Végösszeg", None, 1550.5, 1000])                          # row 9
        doc, store, (entry,) = self._load(wb, "Forgalmak 20231203.xlsx")
        self.assertIn("possible_total_rows", _codes(doc))
        self.assertEqual(entry["rows"], 4)
        self.assertEqual(store.query(
            "SELECT partner, sum(forgalom_2023) AS f FROM %s GROUP BY partner ORDER BY f DESC"
            % entry["name"])["rows"], [["Bramac", 700], ["Total Kft.", 300]])
        summary = entry["summary"]
        self.assertEqual((summary["subtotal"], summary["total"], summary["filled"]),
                         (2, 1, ["partner"]))
        self.assertEqual(summary["totals"], [{
            "row": 9, "label": "Végösszeg", "verified": True,
            "values": {"forgalom_2022": 1550.5, "forgalom_2023": 1000}}])

    def test_sap_hierarchy_by_indent(self):
        from openpyxl.styles import Alignment
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Hierarchia"
        ws.append(["Csomópont", "Összeg"])
        for name, value, indent in (("Összes termék", 180, 0), ("Tető", 150, 1),
                                    ("Cserép", 100, 2), ("Kúp", 50, 2),
                                    ("Szigetelés", 30, 1), ("Fólia", 30, 2)):
            ws.append([name, value])
            ws.cell(ws.max_row, 1).alignment = Alignment(indent=indent)
        spaces = wb.create_sheet("Szokozos")
        spaces.append(["Csomópont", "Összeg"])
        for name, value in (("Gyökér", 7), ("  Egyik", 3), ("  Másik", 4)):
            spaces.append([name, value])
        doc, store, (tree, spaced) = self._load(wb, "sap.xlsx")
        self.assertEqual(doc["tables"][0]["row_levels"], [0, 1, 2, 2, 1, 2])
        self.assertEqual(doc["tables"][1]["row_levels"], [0, 2, 2])
        self.assertEqual(doc["tables"][1]["rows"][1], ["Egyik", 3])
        self.assertEqual([row[1] for row in store.table(tree["name"])["rows"]],
                         ["Cserép", "Kúp", "Fólia"])
        self.assertEqual([row[:2] for row in store.table(tree["summary"]["table"])["rows"]],
                         [[2, "total"], [3, "subtotal"], [6, "subtotal"]])
        self.assertEqual(spaced["rows"], 2)

    def test_plain_sheet_has_no_levels_and_loses_no_rows(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Partner", "Összeg"])
        for row in (["Total", 10], ["Alfa", 20], ["Total Kft.", 5]):
            ws.append(row)
        doc, _, (entry,) = self._load(wb, "lista.xlsx")
        self.assertNotIn("row_levels", doc["tables"][0])
        self.assertEqual((entry["rows"], "summary" in entry), (3, False))


class RouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # service.py builds its store on import, once per process: reuse it, and
        # keep its index folder until exit for the other tests that use it.
        if "service" not in sys.modules:
            temp = tempfile.TemporaryDirectory()
            atexit.register(temp.cleanup)
            with patch.dict(os.environ, {"RAG_STORE_BACKEND": "json",
                                         "RAG_INDEX_PATH": os.path.join(temp.name, "index.json"),
                                         "RAG_API_KEY": ""}):
                import service  # noqa: F401
        cls.service = sys.modules["service"]

    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _post(self, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(
            "http://127.0.0.1:%d/rag/extract_document" % self.server.server_address[1],
            data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_extracts_without_touching_the_index(self):
        raw = "Cikk;Ár\nalma;120\n".encode("utf-8")
        before = self.service.STORE.stats()
        status, body = self._post({"path": "/drive/a.csv",
                                   "content_b64": base64.b64encode(raw).decode()})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["document"]["tables"][0]["rows"], [["alma", "120"]])
        self.assertEqual(self.service.STORE.stats(), before)

    def test_errors(self):
        b64 = base64.b64encode(b"x").decode()
        self.assertEqual(self._post({"path": "a.csv"})[0], 400)
        self.assertEqual(self._post({"path": "a.csv", "content_b64": "%%%"})[0], 400)
        self.assertEqual(self._post({"path": "a.csv", "content_b64": b64, "max_rows": -1})[0], 400)
        self.assertEqual(self._post({"path": "a.png", "content_b64": b64})[0], 415)
        self.assertEqual(self._post({"path": "a.docx", "content_b64": b64})[0], 422)
        with patch.object(de, "MAX_BYTES", 0):
            self.assertEqual(self._post({"path": "a.csv", "content_b64": b64})[0], 413)


if __name__ == "__main__":
    unittest.main()
