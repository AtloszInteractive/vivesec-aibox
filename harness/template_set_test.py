"""Tests of the synthetic template set and its scorer (E32, S0): no box, no
model; the set is generated into a temporary folder."""
import io
import os
import sys
import tempfile
import unittest
import zipfile

import template_score as ts
import template_set

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "adapter"))
import ooxml_guard  # noqa: E402


class TemplateSetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.out = cls.temp.name
        template_set.generate(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def path(self, case, rel):
        return os.path.join(self.out, case, *rel.split("/"))

    def case(self, case_id):
        return ts.load_case(os.path.join(self.out, case_id))

    def test_the_set_is_the_same_every_run(self):
        self.assertEqual(template_set.build_set(), template_set.build_set())

    def test_every_office_file_passes_the_closed_check(self):
        kinds = {".docx": "docx", ".xlsx": "xlsx", ".pptx": "pptx", ".potx": "pptx"}
        seen = set()
        for name, data in template_set.build_set().items():
            ext = os.path.splitext(name)[1]
            if ext in kinds:
                pkg = ooxml_guard.check(data, kinds[ext], name=name)
                seen.add((pkg.format, pkg.template))
        self.assertEqual(seen, {("docx", False), ("xlsx", False), ("pptx", False),
                                ("pptx", True)})

    def test_every_etalon_is_clean_against_its_sample(self):
        ok, lines = template_set.selfcheck(self.out)
        self.assertTrue(ok, "\n".join(lines))
        weekly = ts.score(os.path.join(self.out, "heti_penzugyi"),
                          self.path("heti_penzugyi", self.case("heti_penzugyi")["etalon"]))
        self.assertEqual(weekly["formulas"], {"kept": 8, "total": 8, "percent": 100.0})
        # Every input cell but the margin target is the new week's.
        self.assertEqual(weekly["input_cells"], {"total": 23, "changed": 22, "as_etalon": 23})
        self.assertEqual(weekly["kpis"]["found"], weekly["kpis"]["total"])

    def test_the_delivered_weight_is_the_weight_of_the_delivered_orders(self):
        case = self.case("napi_jelentes")
        self.assertIn("21 967 kg", case["new_values"])
        self.assertEqual(case["kpis"]["weight_kg"], 21967)
        with open(self.path("napi_jelentes", "adat/napi_rendelesek_2026-12-03.csv"),
                  encoding="utf-8") as handle:
            rows = [line.split(";") for line in handle.read().splitlines()[1:]]
        self.assertEqual(sum(int(r[3]) for r in rows if r[2] == "kiszallitva"), 21967)

    def test_the_total_row_case_moves_its_formulas_and_is_scored_against_the_etalon(self):
        case_id = "heti_penzugyi_osszesen"
        case = self.case(case_id)
        etalon = self.path(case_id, case["etalon"])
        result = ts.score(os.path.join(self.out, case_id), etalon)
        self.assertEqual(result["formulas"], {"kept": 11, "total": 11, "percent": 100.0})
        self.assertEqual(result["formula_values"], {"same": 11, "total": 11})
        # the sample's total row sits two rows higher: as the result it keeps fewer formulas
        stale = ts.score(os.path.join(self.out, case_id), self.path(case_id, case["sample"]))
        self.assertLess(stale["formulas"]["percent"], 100.0)
        self.assertLess(stale["formula_values"]["same"], 11)

    def test_the_request_outline_case_checks_the_slide_titles_in_order(self):
        case_id = "prezentacio_kereses"
        case = self.case(case_id)
        result = ts.score(os.path.join(self.out, case_id), self.path(case_id, case["etalon"]))
        self.assertEqual(result["slide_titles"]["in_order"], 4)
        self.assertEqual(result["slide_titles"]["extra"], 0)
        self.assertEqual(result["slide_titles"]["got"], case["slide_titles"])
        # a table's own slide between the outline's slides is an extra, not a misplaced title
        wanted = case["slide_titles"]
        with tempfile.TemporaryDirectory() as folder:
            slides = [{"layout": "title", "title": wanted[0], "lines": []},
                      {"layout": "content", "title": wanted[1], "lines": ["x"]},
                      {"layout": "titleOnly", "title": "Összefoglaló adatok", "table": [["a"]]},
                      {"layout": "titleOnly", "title": wanted[2], "table": [["a"]]},
                      {"layout": "content", "title": wanted[3], "lines": ["x"]}]
            path = os.path.join(folder, "x.pptx")
            with open(path, "wb") as handle:
                handle.write(template_set.pptx(slides, "x"))
            result = ts.score(os.path.join(self.out, case_id), path)
        self.assertEqual((result["slide_titles"]["in_order"], result["slide_titles"]["extra"]),
                         (4, 1))
        self.assertNotIn("prezentacio_vazlat.txt", " ".join(case["data"]))

    def test_the_old_period_never_shares_a_value_with_the_new(self):
        for case_id, _ in template_set.CASES:
            case = self.case(case_id)
            self.assertFalse(set(map(str, case["old_values"])) & set(map(str, case["new_values"])),
                             case_id)

    def test_the_sample_as_the_result_leaks(self):
        for case_id in ("napi_jelentes", "heti_penzugyi", "szallitoi_szerzodes", "prezentacio"):
            case = self.case(case_id)
            result = ts.score(os.path.join(self.out, case_id), self.path(case_id, case["sample"]))
            self.assertTrue(result["leaks"], case_id)
            self.assertFalse(ts.clean(result))
        contract = ts.score(os.path.join(self.out, "szallitoi_szerzodes"),
                            self.path("szallitoi_szerzodes",
                                      self.case("szallitoi_szerzodes")["sample"]))
        self.assertEqual(contract["company"]["missing"], ["info@eszakifeny.example",
                                                          "+36 1 555 0100"])
        self.assertEqual(contract["placeholders"], 2)

    def test_static_values_lose_the_formulas(self):
        case = self.case("heti_penzugyi")
        source = self.path("heti_penzugyi", case["etalon"])
        buf = io.BytesIO()
        with zipfile.ZipFile(source) as zin, zipfile.ZipFile(buf, "w") as zout:
            for name in zin.namelist():
                data = zin.read(name)
                if name.startswith("xl/worksheets/"):
                    text = data.decode()
                    while "<f>" in text:
                        start = text.index("<f>")
                        text = text[:start] + text[text.index("</f>", start) + 4:]
                    data = text.encode()
                zout.writestr(name, data)
        static = os.path.join(self.out, "static.xlsx")
        with open(static, "wb") as handle:
            handle.write(buf.getvalue())
        result = ts.score(os.path.join(self.out, "heti_penzugyi"), static)
        self.assertEqual(result["formulas"]["kept"], 0)
        self.assertEqual(result["leaks"], [])
        self.assertFalse(ts.clean(result))

    def test_a_report_of_its_own_shape_loses_the_structure(self):
        own = os.path.join(self.out, "own.docx")
        with open(own, "wb") as handle:
            handle.write(template_set.docx(
                [("h1", "Jelentés"), ("h2", "Összefoglaló"), ("p", "x"), ("h2", "Részletek"),
                 ("p", "y"), ("p", "z"), ("h2", "Kontrollok"), ("p", "w")], "x", "x"))
        result = ts.score(os.path.join(self.out, "napi_jelentes"), own)
        self.assertLess(result["structure"], 70)

    def test_a_whole_number_may_be_written_grouped_by_thousands(self):
        self.assertTrue(ts._found("1939", ["q4 árbevétel: 1 939 egység"]))
        self.assertTrue(ts._found("1939", ["1939 millió ft"]))
        self.assertFalse(ts._found("1939", ["11 939", "1 9390"]))
        self.assertTrue(ts._found("2117", [ts.norm("2\u00a0117")]))
        self.assertTrue(ts._found("10560", ["total orders: 10,560 in november"]))
        self.assertFalse(ts._found("10560", ["10,5600"]))

    def test_references_expand_ranges_and_sheet_names(self):
        refs = ts.references("SUM('Napi adatok'!C2:C4)+B5-Paraméterek!B2+IF(A1=\"B9\",1,0)",
                             "Összesítő")
        self.assertEqual(refs, {("Napi adatok", "C2"), ("Napi adatok", "C3"),
                                ("Napi adatok", "C4"), ("Összesítő", "B5"),
                                ("Paraméterek", "B2"), ("Összesítő", "A1")})


if __name__ == "__main__":
    unittest.main()
