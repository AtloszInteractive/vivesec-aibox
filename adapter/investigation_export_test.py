"""XLSX writer and investigation export (E26b, BV 1.5 / 2.5)."""
import io
import os
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest.mock import patch

import investigation_export as ie
import orchestrator
import xlsx
from orchestrator_test import InvestigationGraph, person

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
CONFIG = {"relations": ["RELATIVE_OF"], "via": ["INVOLVED_IN"], "branch": 10, "max_rows": 80}
DEFAULT = {"columns": list(ie.COLUMNS), "sheets": "single", "birth_except": ["inmate"],
           "columns_set": False}

try:
    import openpyxl  # noqa: F401 -- dev-only independent reader; the adapter never imports it
    HAVE_OPENPYXL = True
except ImportError:
    HAVE_OPENPYXL = False


def parts(content):
    z = zipfile.ZipFile(io.BytesIO(content))
    return {name: z.read(name).decode("utf-8") if not name.startswith("xl/media/")
            else "(binary)" for name in z.namelist()}


def sheet_rows(xml):
    """The cell values of a worksheet, row by row (text or number strings)."""
    out = []
    for row in ET.fromstring(xml).find("m:sheetData", NS):
        values = {}
        for c in row:
            col = "".join(ch for ch in c.get("r") if ch.isalpha())
            text = c.find("m:is/m:t", NS)
            values[col] = text.text if text is not None else c.find("m:v", NS).text
        width = max((ord(k[-1]) - 64 + 26 * (len(k) - 1) for k in values), default=0)
        out.append([values.get(xlsx.column_letter(i)) for i in range(width)])
    return out


def run_investigation(graph=None, **kw):
    graph = graph or InvestigationGraph()
    run = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                           lambda p: "/hr/" not in p, "Hungarian", investigate=CONFIG, **kw)
    return ie.investigate(run, "Sas Tibor", 2), graph


class BirthGraph(InvestigationGraph):
    S = person("S", "Sas Tibor", "inmate", [("registry_number", "NY-100", "d1"),
                                            ("birth_date", "1980-01-02", "d1"),
                                            ("mother_name", "Sas Anna", "d1")])
    K1 = person("K1", "Kende Anna", "", [("birth_date", "1975-05-06", "d1"),
                                         ("mother_name", "Tóth Ilona", "d1"),
                                         ("mother_name", "Kende Mária", "d2")])


class XlsxWriterTest(unittest.TestCase):
    def book(self):
        return xlsx.workbook([
            {"name": "Adatok: [1/2]", "rows": [["Név", "Szint"], ["=1+1", 2],
                                                ["a\x00b\x1fc", 1.5], ["x" * 40000, None]]},
            {"name": "Adatok: [1/2]", "rows": [["k", "v"]], "filter": False}], title="T & T")

    def test_package_parts_are_well_formed_and_linked(self):
        files = parts(self.book())
        for name in ("[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
                     "xl/_rels/workbook.xml.rels", "xl/styles.xml", "docProps/core.xml",
                     "docProps/app.xml", "xl/worksheets/sheet1.xml",
                     "xl/worksheets/sheet2.xml"):
            self.assertIn(name, files)
            ET.fromstring(files[name])  # well-formed
        types = files["[Content_Types].xml"]
        self.assertIn('PartName="/xl/worksheets/sheet2.xml"', types)
        self.assertIn("spreadsheetml.sheet.main+xml", types)
        book = ET.fromstring(files["xl/workbook.xml"])
        names = [s.get("name") for s in book.find("m:sheets", NS)]
        # Excel: no []:*?/\, at most 31 characters, unique regardless of case.
        self.assertEqual(["Adatok_ _1_2_", "Adatok_ _1_2_ (2)"], names)
        self.assertIn("worksheets/sheet2.xml", files["xl/_rels/workbook.xml.rels"])
        self.assertIn("&amp;", files["docProps/core.xml"])

    def test_cells_are_text_or_numbers_never_formulas(self):
        files = parts(self.book())
        sheet = files["xl/worksheets/sheet1.xml"]
        self.assertNotIn("<f>", sheet)
        rows = sheet_rows(sheet)
        self.assertEqual(["Név", "Szint"], rows[0])
        self.assertEqual(["=1+1", "2"], rows[1])
        self.assertEqual(["abc", "1.5"], rows[2])
        self.assertEqual(xlsx.MAX_CELL, len(rows[3][0]))
        root = ET.fromstring(sheet)
        self.assertEqual("1", root.find("m:sheetData/m:row/m:c", NS).get("s"))  # bold header
        self.assertEqual("frozen", root.find("m:sheetViews/m:sheetView/m:pane", NS).get("state"))
        self.assertEqual("A1:B4", root.find("m:autoFilter", NS).get("ref"))
        self.assertIsNone(ET.fromstring(files["xl/worksheets/sheet2.xml"]).find(
            "m:autoFilter", NS))
        self.assertIn("_xlnm._FilterDatabase", files["xl/workbook.xml"])

    def test_column_letters(self):
        self.assertEqual(["A", "Z", "AA", "AZ", "BA"],
                         [xlsx.column_letter(i) for i in (0, 25, 26, 51, 52)])

    @unittest.skipUnless(HAVE_OPENPYXL, "openpyxl (dev only) not installed")
    def test_an_independent_reader_opens_it(self):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(self.book()))
        self.assertEqual(["Adatok_ _1_2_", "Adatok_ _1_2_ (2)"], wb.sheetnames)
        ws = wb.worksheets[0]
        self.assertEqual(("Név", "Szint"), (ws["A1"].value, ws["B1"].value))
        self.assertEqual(("=1+1", 2, 1.5), (ws["A2"].value, ws["B2"].value, ws["B3"].value))
        self.assertEqual("s", ws["A2"].data_type)
        self.assertTrue(ws["A1"].font.b)
        self.assertEqual("A2", ws.freeze_panes)
        self.assertEqual("A1:B4", ws.auto_filter.ref)

    def formatted_book(self):
        return xlsx.workbook([
            {"name": "a", "formats": [None, "#,##0.00", "0.0%"],
             "rows": [["k", "amount", "share"], ["x", 1234.5, 0.125], ["y", "n/a", 0.5]]},
            {"name": "b", "formats": ["0.0%", '"bad"<code>'], "rows": [["s", "t"], [0.2, 3]]}])

    def test_number_formats_apply_per_column_to_number_cells(self):
        files = parts(self.formatted_book())
        styles = ET.fromstring(files["xl/styles.xml"])
        codes = {f.get("numFmtId"): f.get("formatCode")
                 for f in styles.find("m:numFmts", NS)}
        # Shared between the sheets; an unsafe code is ignored.
        self.assertEqual(["#,##0.00", "0.0%"], sorted(codes.values()))
        xfs = list(styles.find("m:cellXfs", NS))
        self.assertEqual(str(len(xfs)), styles.find("m:cellXfs", NS).get("count"))

        def code_of(sheet, ref):
            cell = ET.fromstring(files[sheet]).find(".//m:c[@r='%s']" % ref, NS)
            style = cell.get("s")
            return codes.get(xfs[int(style)].get("numFmtId")) if style else None
        sheet = "xl/worksheets/sheet1.xml"
        self.assertEqual("#,##0.00", code_of(sheet, "B2"))
        self.assertEqual("0.0%", code_of(sheet, "C2"))
        self.assertIsNone(code_of(sheet, "A2"))
        self.assertIsNone(code_of(sheet, "B3"))  # text stays unformatted
        self.assertEqual("1", ET.fromstring(files[sheet]).find(".//m:c[@r='B1']", NS).get("s"))
        self.assertEqual("0.0%", code_of("xl/worksheets/sheet2.xml", "A2"))
        self.assertIsNone(code_of("xl/worksheets/sheet2.xml", "B2"))

    def test_a_book_without_formats_has_no_number_formats(self):
        self.assertNotIn("numFmts", parts(self.book())["xl/styles.xml"])

    @unittest.skipUnless(HAVE_OPENPYXL, "openpyxl (dev only) not installed")
    def test_an_independent_reader_sees_the_number_formats(self):
        import openpyxl
        ws = openpyxl.load_workbook(io.BytesIO(self.formatted_book())).worksheets[0]
        self.assertEqual(("#,##0.00", "0.0%"), (ws["B2"].number_format, ws["C2"].number_format))
        self.assertEqual(1234.5, ws["B2"].value)


class InvestigationExportTest(unittest.TestCase):
    def build(self, inv, lang="hu", conf=None, **meta):
        content, name, title = ie.build(inv, lang, conf or DEFAULT,
                                        dict({"config": CONFIG, "now": 1793000000}, **meta))
        return parts(content), name, title, content

    def test_columns_in_order_with_the_visible_rows(self):
        inv, _ = run_investigation()
        files, name, title, _ = self.build(inv, user="lars", drives=["ops"], case_ref="BV-7",
                                           legal_basis="Bv. tv. 1. §", audit_id="abc123")
        rows = sheet_rows(files["xl/worksheets/sheet1.xml"])
        self.assertEqual(["Szint", "Név", "Szerep", "Nyilvántartási szám", "Születési idő",
                          "Anyja neve", "Azonosító szám", "Telefon", "Lakcím", "E-mail",
                          "Egyéb azonosítók", "Kapcsolódás útja", "További szál",
                          "Korlát miatt kimaradt", "Forrás", "Oldal", "Összevont rekordok"],
                         rows[0])
        self.assertEqual(["Sas Tibor", "Kende Anna", "Major Ede", "Izsó Csaba"],
                         [r[1] for r in rows[1:]])
        self.assertEqual(["0", "Sas Tibor", "Fogvatartott", "NY-100"], rows[1][:4])
        self.assertEqual("kiindulópont", rows[1][11])
        kende = rows[2]
        self.assertEqual(("+36 30 111 1111", "Fő utca 5.", None),
                         (kende[7], kende[8], kende[9]))
        self.assertEqual("Sas Tibor \u2014[Rokona]\u2014 Kende Anna", kende[11])
        self.assertEqual("/storage/drives/ops/a.txt", kende[14])
        self.assertIn("Érintett: verekedés (2025-03-01)", rows[3][11])
        self.assertTrue(name.startswith("vizsgalat_Sas_Tibor_"))
        self.assertEqual("Vizsgálati tábla \u2013 Sas Tibor", title)
        info = dict((r + [None])[:2] for r in sheet_rows(files["xl/worksheets/sheet2.xml"]))
        self.assertEqual(("Sas Tibor", "2", "4", "ops", "BV-7", "Bv. tv. 1. §", "abc123", "lars"),
                         (info["Kiindulópont"], info["Kért szintek"], info["Sorok"],
                          info["Hatókör (meghajtók)"], info["Ügyszám"], info["Jogalap"],
                          info["A válasz audit-azonosítója"], info["Kérte"]))
        self.assertEqual("Ezekre a szintekre teljes.", info["Teljesség"])
        self.assertIn("nem a modell válaszából", info["Megjegyzés"])

    def test_birth_data_for_everyone_but_inmates_from_visible_documents(self):
        graph = BirthGraph()
        run = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                               lambda p: "/hr/" not in p, "Hungarian", investigate=CONFIG)
        inv = ie.investigate(run, "Sas Tibor", 2)
        prof = graph.post("/profile/get", {})["profile"]

        def table(conf):
            full = ie.with_personal_data(run, inv, conf, prof)
            files, _, _, _ = self.build(full, conf=dict(DEFAULT, **conf), prof=prof)
            rows = {r[1]: r[4:6] for r in sheet_rows(files["xl/worksheets/sheet1.xml"])[1:]}
            info = dict((r + [None])[:2] for r in sheet_rows(files["xl/worksheets/sheet2.xml"]))
            return rows, info["Születési idő, anyja neve"]

        rows, note = table(DEFAULT)
        # An inmate: name and registry number are enough. Kende Anna's second
        # mother's name rests on the hidden document.
        self.assertEqual([None, None], rows["Sas Tibor"])
        self.assertEqual(["1975-05-06", "Tóth Ilona"], rows["Kende Anna"])
        self.assertEqual("Ahol az iratok tartalmazzák; nem szerepel: Fogvatartott.", note)
        # The answer's own table is not changed.
        self.assertNotIn("birth_date", run.info()["investigations"][0]["rows"][1])
        rows, note = table({"birth_except": []})
        self.assertEqual(["1980-01-02", "Sas Anna"], rows["Sas Tibor"])
        with patch("sys.stderr"):
            rows, note = table({"birth_except": ["inmates"]})
        # A kind the profile does not know: nobody's birth data.
        self.assertEqual([None, None], rows["Kende Anna"])
        self.assertEqual("Nem szerepel.", note)
        self.assertEqual(["*"], ie.settings({"ADAPTER_INVESTIGATION_XLSX_BIRTH_DATA_EXCEPT":
                                             " ALL "})["birth_except"])
        self.assertEqual([], ie.settings({"ADAPTER_INVESTIGATION_XLSX_BIRTH_DATA_EXCEPT":
                                          "none"})["birth_except"])

    def test_what_the_adapter_hides_is_not_in_the_file(self):
        inv, _ = run_investigation()
        _, _, _, content = self.build(inv)
        blob = "".join(parts(content).values())
        # Kiss Bori rests on a hidden document only; Illés Dénes is reached only
        # through her; Kende Anna's e-mail and Sas Tibor's second number are hidden too.
        for hidden in ("Kiss Bori", "Illés Dénes", "kende@example.hu", "NY-999", "/hr/"):
            self.assertNotIn(hidden, blob)

    def test_nothing_visible_gives_no_table(self):
        graph = InvestigationGraph()
        run = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                               lambda p: False, "Hungarian", investigate=CONFIG)
        self.assertIsNone(ie.investigate(run, "Sas Tibor", 2))

    def test_one_sheet_per_level_and_a_cut_table(self):
        inv, _ = run_investigation(InvestigationGraph(truncated=True))
        files, _, _, content = self.build(inv, "en", {"columns": ["name", "level"],
                                                      "sheets": "per_level"})
        names = [s.get("name") for s in ET.fromstring(files["xl/workbook.xml"]).find(
            "m:sheets", NS)]
        self.assertEqual(["Starting point", "Level 1", "Level 2", "About"], names)
        # A cut table always has the column that says where it was cut.
        self.assertEqual([["Name", "Level", "Left out by the limit"], ["Major Ede", "1"],
                          ["Kende Anna", "1"]],
                         sorted(sheet_rows(files["xl/worksheets/sheet2.xml"]), reverse=True))
        info = dict((r + [None])[:2] for r in sheet_rows(files["xl/worksheets/sheet4.xml"]))
        self.assertIn("Cut: at most 10 new people from one person, 80 rows", info["Coverage"])
        if HAVE_OPENPYXL:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(content))
            self.assertEqual([("Name", "Level", "Left out by the limit"),
                              ("Izsó Csaba", 2, None)],
                             list(wb["Level 2"].iter_rows(values_only=True)))

    def test_settings_fall_back_to_the_safe_layout(self):
        with patch("sys.stderr"):
            conf = ie.settings({"ADAPTER_INVESTIGATION_XLSX_COLUMNS": "level, phone, bogus, phone",
                                "ADAPTER_INVESTIGATION_XLSX_SHEETS": "tabs"})
        # The name and the source of a row are always there.
        self.assertEqual({"columns": ["level", "name", "phone", "source"], "sheets": "single",
                          "birth_except": ["inmate"], "columns_set": True}, conf)
        self.assertEqual(DEFAULT, ie.settings({}))
        with patch("sys.stderr"):
            self.assertEqual(list(ie.COLUMNS), ie.settings(
                {"ADAPTER_INVESTIGATION_XLSX_COLUMNS": "nope"})["columns"])
        self.assertEqual("per_level", ie.settings(
            {"ADAPTER_INVESTIGATION_XLSX_SHEETS": " Per_Level "})["sheets"])

    def test_the_organisations_layout_only_arranges_the_columns(self):
        graph = BirthGraph(truncated=True)
        run = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                               lambda p: "/hr/" not in p, "Hungarian", investigate=CONFIG)
        inv = ie.investigate(run, "Sas Tibor", 2)
        prof = graph.post("/profile/get", {})["profile"]
        layout = ie.validate_layout([
            {"column": "name", "label": "Érintett neve", "width": 32},
            {"column": "birth_date", "label": "Szül. dátum", "width": None},
            {"column": None, "label": "Megjegyzés (kézzel)", "width": 40},
            {"column": "source", "label": None, "width": None}])
        conf = ie.with_layout(DEFAULT, layout)
        files, _, _, _ = self.build(ie.with_personal_data(run, inv, conf, prof), "en", conf,
                                    prof=prof)
        rows = sheet_rows(files["xl/worksheets/sheet1.xml"])
        # A cut table still says where it was cut, before the source.
        self.assertEqual(["Érintett neve", "Szül. dátum", "Megjegyzés (kézzel)",
                          "Left out by the limit", "Source"], rows[0])
        people = {r[0]: r for r in rows[1:]}
        # Which personal data a row carries is not the layout's business.
        self.assertIsNone(people["Sas Tibor"][1])
        self.assertEqual("1975-05-06", people["Kende Anna"][1])
        self.assertIsNone(people["Kende Anna"][2])
        self.assertIn('<col min="1" max="1" width="32.0" customWidth="1"/>',
                      files["xl/worksheets/sheet1.xml"])
        self.assertIn('<col min="3" max="3" width="40.0" customWidth="1"/>',
                      files["xl/worksheets/sheet1.xml"])
        for bad in ([], [{"column": "name"}], [{"column": "name"}, {"column": "name"},
                                               {"column": "source"}],
                    [{"column": "name"}, {"column": "source"}, {"column": None, "label": ""}],
                    [{"column": "name"}, {"column": "source"}, {"column": "x"}],
                    [{"column": "name", "width": 500}, {"column": "source"}],
                    [{"column": "name", "label": "x" * 81}, {"column": "source"}],
                    [{"column": "name", "extra": 1}, {"column": "source"}]):
            with self.assertRaises(ValueError, msg=bad):
                ie.validate_layout(bad)

    def test_request_validation(self):
        self.assertEqual(("Sas Tibor", 2), ie.parse_request({"start": " Sas Tibor "}))
        self.assertEqual(("NY-1", 4), ie.parse_request({"start": "NY-1", "levels": "4"}))
        for bad in ({}, {"start": ""}, {"start": {"name": "x"}}, {"start": "x" * 121},
                    {"start": "x", "levels": 5}, {"start": "x", "levels": 0},
                    {"start": "x", "levels": True}, {"start": "x", "levels": "two"}):
            with self.assertRaises(ValueError, msg=bad):
                ie.parse_request(bad)
        self.assertEqual(("hu", "en", "en"), (ie.lang_code("HU"), ie.lang_code("xx"),
                                              ie.lang_code(None)))


class FakeFrame:
    """What xlsx_look reads of a templates.DocxFrame: its theme part and its fonts."""

    def __init__(self, accent="C00000", font="Arial"):
        theme = ('<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                 '<a:themeElements><a:clrScheme name="x"><a:accent1><a:srgbClr val="%s"/>'
                 '</a:accent1></a:clrScheme></a:themeElements></a:theme>' % accent)
        self.parts = {"word/theme/theme1.xml": (theme.encode(), "x")}
        self.doc_parts = [("theme", "word/theme/theme1.xml")]
        self.summary = {"fonts": {"body": font}}


def small_png():
    import struct
    import zlib

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    raw = b"".join(b"\x00" + b"\xff\x00\x00\xff" * 16 for _ in range(16))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class BrandedWorkbookTest(unittest.TestCase):
    """48/5 (AH3): the organisation's logo, colours and font in a written workbook."""

    def logo(self):
        import company_logo
        return company_logo.read(small_png())

    def test_a_band_with_the_logo_sits_above_the_header(self):
        sheet = xlsx.with_band({"name": "A", "rows": [["k", "v"], ["x", 1]]}, "Cím", self.logo())
        files = parts(xlsx.workbook([sheet, {"name": "B", "rows": [["q"]]}], logo=self.logo(),
                                    brand={"accent": "c00000", "fill": "F2CCCC",
                                           "rule": "E09999", "font": "Arial"}))
        for name, text in files.items():
            if name.endswith((".xml", ".rels")):
                ET.fromstring(text)
        self.assertIn("xl/media/logo.png", parts_names(files))
        self.assertIn("xdr:oneCellAnchor", files["xl/drawings/drawing1.xml"])
        self.assertIn("../drawings/drawing1.xml", files["xl/worksheets/_rels/sheet1.xml.rels"])
        self.assertNotIn("sheet2.xml.rels", " ".join(files))
        self.assertIn('Extension="png"', files["[Content_Types].xml"])
        self.assertIn("drawing+xml", files["[Content_Types].xml"])
        first = files["xl/worksheets/sheet1.xml"]
        self.assertIn('<drawing r:id="rId1"/>', first)
        self.assertIn('ySplit="4" topLeftCell="A5"', first)
        self.assertIn('<autoFilter ref="A4:B5"/>', first)
        rows = sheet_rows(first)
        self.assertEqual([None, ["Cím"], [], ["k", "v"], ["x", "1"]],
                         [r if any(r) else (None if i == 0 else []) for i, r in
                          enumerate(rows)])
        styles = files["xl/styles.xml"]
        self.assertIn('rgb="FFC00000"', styles)
        self.assertIn('rgb="FFF2CCCC"', styles)
        self.assertIn('<name val="Arial"/>', styles)
        self.assertNotIn("Calibri", styles)
        self.assertIn("$A$4:$B$5", files["xl/workbook.xml"])
        self.assertIn("$4:$4", files["xl/workbook.xml"])

    def test_the_colour_and_font_come_from_the_word_frame(self):
        import xlsx_look
        brand = xlsx_look.from_frame(FakeFrame("1F3864", "Arial"))
        self.assertEqual(("1F3864", "Arial"), (brand["accent"], brand["font"]))
        self.assertEqual({}, xlsx_look.from_frame(None))
        # a theme without a usable accent, or too light a one, keeps the built-in colours
        self.assertNotIn("accent", xlsx_look.from_frame(FakeFrame("FFFFCC")))
        self.assertNotIn("accent", xlsx_look.from_frame(FakeFrame("not-a-colour")))
        # an unusable brand never reaches the stylesheet
        sheet = {"name": "A", "rows": [["k"]], "look": True}
        styles = parts(xlsx.workbook([sheet], brand={"accent": "zz", "font": "A<b>"}))[
            "xl/styles.xml"]
        self.assertIn('FF1F3864', styles)
        self.assertIn("Calibri", styles)


def parts_names(files):
    return list(files)


class TailoredExportTest(unittest.TestCase):
    """48/5 (AH3, M8): a generic profile's table has the columns its rows fill."""

    def rows(self):
        return [{"level": 0, "id": "p", "name": "+36 30 555 0147", "role": "Telefonszám",
                 "type": "phone", "registry_number": [], "id_number": [], "phone": [],
                 "address": [], "email": [], "other": {}, "path": "x", "also": [],
                 "source": "/storage/drives/kozos/a.csv", "page": None, "more": 0},
                {"level": 1, "id": "q", "name": "Németh Márk", "role": "Személy",
                 "type": "person", "registry_number": [], "id_number": [], "phone": [],
                 "address": ["1139 Budapest, Béke tér 14."], "email": [],
                 "other": {"Bankszámlaszám": ["1177-3016"], "Rendszám": ["ABC-123"]},
                 "path": "x \u2014[Használja]\u2014 q", "also": [],
                 "source": "/storage/drives/kozos/a.csv", "page": 3, "more": 0}]

    def build(self, prof, conf=None, **meta):
        inv = {"start": "+36 30 555 0147", "levels": 2, "truncated": False, "rows": self.rows(),
               "birth_except": ["inmate"]}
        content, _, _ = ie.build(inv, "hu", conf or DEFAULT, dict(
            {"config": CONFIG, "now": 1793000000, "prof": prof}, **meta))
        return parts(content), content

    def test_a_generic_profile_gets_its_own_columns_and_no_empty_ones(self):
        files, _ = self.build({"id": "generic"})
        rows = sheet_rows(files["xl/worksheets/sheet1.xml"])
        self.assertEqual([
            "Szint", "Név", "Szerep", "Lakcím", "Bankszámlaszám", "Rendszám", "Kapcsolódás útja",
            "Forrás", "Oldal"], rows[0])
        self.assertEqual(["1", "Németh Márk", "Személy", "1139 Budapest, Béke tér 14.",
                          "1177-3016", "ABC-123"], rows[2][:6])

    def test_bv_and_a_fixed_column_setting_keep_their_columns(self):
        files, _ = self.build({"id": "bv"})
        self.assertEqual(17, len(sheet_rows(files["xl/worksheets/sheet1.xml"])[0]))
        files, _ = self.build({"id": "generic"}, dict(DEFAULT, columns_set=True))
        self.assertEqual(17, len(sheet_rows(files["xl/worksheets/sheet1.xml"])[0]))
        files, _ = self.build(None)
        self.assertEqual(17, len(sheet_rows(files["xl/worksheets/sheet1.xml"])[0]))

    def test_the_table_has_the_logo_and_the_frames_colours(self):
        import company_logo
        files, _ = self.build({"id": "generic"}, logo=company_logo.read(small_png()),
                              frame=FakeFrame("C00000", "Arial"))
        self.assertIn("xl/media/logo.png", files)
        first = files["xl/worksheets/sheet1.xml"]
        self.assertIn('<drawing r:id="rId1"/>', first)
        self.assertEqual("Szint", sheet_rows(first)[3][0])
        self.assertIn('rgb="FFC00000"', files["xl/styles.xml"])
        self.assertIn("Vizsgálati tábla", first)
        plain, _ = self.build({"id": "generic"})
        self.assertNotIn("xl/drawings/drawing1.xml", plain)
        self.assertEqual("Szint", sheet_rows(plain["xl/worksheets/sheet1.xml"])[0][0])


class StoredFormatTest(unittest.TestCase):
    def test_xlsx_is_stored_but_not_rendered(self):
        import docgen
        self.assertEqual("xlsx", docgen.stored_format(".XLSX"))
        self.assertEqual("docx", docgen.stored_format("docx"))
        self.assertIsNone(docgen.normalize_format("xlsx"))
        self.assertIsNone(docgen.stored_format("exe"))
        self.assertEqual("a.xlsx", docgen.with_extension("a.xlsx", "xlsx"))
        self.assertEqual(xlsx.CONTENT_TYPE, docgen.content_type("xlsx"))


if __name__ == "__main__":
    unittest.main()
