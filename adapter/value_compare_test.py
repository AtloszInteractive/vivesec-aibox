import json
import unittest

import office_agent
import tablestore
import task_report
import value_compare
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

HEADERS = ["Rendelő", "Nap", "Tájékoztató szerint", "Nyilvántartás szerint", "Eltér-e"]


class NormalizedTest(unittest.TestCase):
    def test_the_forms_of_a_time_range_and_a_day_without_hours(self):
        same = ["8–12", "8:00-12:00", "08.00–12.00 óra", "08:00 - 12:00", "8-12 h"]
        self.assertEqual({value_compare.normalized(value) for value in same},
                         {("time", ((480, 720),))})
        self.assertEqual({value_compare.normalized(value)
                          for value in ("-", "zárva", "nincs rendelés", "closed")},
                         {("time", value_compare.CLOSED)})
        self.assertEqual(value_compare.normalized("8–12 és 14–16 óra"),
                         ("time", ((480, 720), (840, 960))))

    def test_dates_numbers_and_text(self):
        self.assertEqual(value_compare.normalized("2026. 01. 15."),
                         value_compare.normalized("2026-01-15"))
        self.assertEqual(value_compare.normalized("1 200 Ft"), ("number", 1200.0))
        for value in ("MM-103", "Hétfő", "8-12 Kovács", "25:00-26:00"):
            self.assertIsNone(value_compare.normalized(value), value)


class VerdictsTest(unittest.TestCase):
    def test_rows_compared_as_text(self):
        rows = [["Belgyógyászat", "Hétfő", "8–12", "8:00-12:00", "eltér"],
                ["Szemészet", "Péntek", "8–12 h", "9:00-12:00", "eltér"],
                ["Bőrgyógyászat", "Péntek", "nincs rendelés", "-", "eltér"],
                ["Fül-orr-gégészet", "Csütörtök", "13–16", "13:00-17:00", "egyezik"]]
        [(title, column, wrong)] = value_compare.verdicts(
            [{"name": "Összevetés", "columns": HEADERS, "rows": rows}])
        self.assertEqual((title, column), ("Összevetés", "Eltér-e"))
        self.assertEqual([item[0] for item in wrong],
                         ["Belgyógyászat / Hétfő", "Bőrgyógyászat / Péntek",
                          "Fül-orr-gégészet / Csütörtök"])

    def test_a_yes_no_column_under_a_header_that_says_nothing(self):
        # .64-like run: the header misspelt ("Elér-e"), "igen" for a difference
        rows = [["Belgyógyászat", "Hétfő", "8:00-12:00", "8:00-12:00", "nem"],
                ["Szemészet", "Péntek", "8:00-12:00", "9:00-12:00", "igen"],
                ["Ortopédia", "Péntek", "zárva", "-", "igen"]]
        [(_, _, wrong)] = value_compare.verdicts(
            [{"name": "T", "columns": HEADERS[:4] + ["Elér-e"], "rows": rows}])
        self.assertEqual(wrong, [("Ortopédia / Péntek", "zárva", "-", "igen")])

    def test_right_verdicts_and_a_yes_no_column_of_another_meaning_pass(self):
        right = [["Belgyógyászat", "Hétfő", "8–12", "8:00-12:00", "nem"],
                 ["Szemészet", "Péntek", "8–12", "9:00-12:00", "igen"]]
        other = [["A", "8:00-12:00", "8:00-12:00", "igen"],
                 ["B", "8:00-12:00", "9:00-12:00", "igen"]]
        self.assertEqual(value_compare.verdicts([
            {"name": "T", "columns": HEADERS, "rows": right},
            {"name": "U", "columns": ["Rendelő", "Délelőtt", "Délután", "Aktív"],
             "rows": other}]), [])


class AllDifferTest(unittest.TestCase):
    def test_every_row_different_without_comparable_values(self):
        rows = [[name, "lásd a tájékoztatót", "eltér"] for name in ("A", "B", "C")]
        table = {"name": "T", "columns": ["Rendelő", "Megjegyzés", "Eltérés"], "rows": rows}
        self.assertEqual(value_compare.all_differ([table]), [("T", "Eltérés", 3)])
        table["rows"][0][2] = "egyezik"
        self.assertEqual(value_compare.all_differ([table]), [])

    def test_comparable_values_or_a_short_table_are_not_suspicious(self):
        rows = [["A", "8-12", "9-12", "differs"], ["B", "8-12", "8-13", "differs"],
                ["C", "14-18", "14-17", "differs"]]
        table = {"name": "T", "columns": ["Clinic", "Leaflet", "Register", "Status"],
                 "rows": rows}
        self.assertEqual(value_compare.all_differ([table]), [])
        self.assertEqual(value_compare.verdicts([table]), [])
        short = {"name": "S", "columns": ["Clinic", "Note", "Status"],
                 "rows": [["A", "x", "differs"], ["B", "y", "differs"]]}
        self.assertEqual(value_compare.all_differ([short]), [])
        listed = {"name": "Eltéréslista", "columns": ["Kód", "Követelmény", "Megfelelés"],
                  "rows": [[code, "x", "eltérés"] for code in ("K03", "K07", "K10")]}
        self.assertEqual(value_compare.all_differ([listed]), [])


class HeaderCellsTest(unittest.TestCase):
    def test_a_heading_of_a_document_and_the_own_header_in_a_cell(self):
        texts = [("/d/leaflet_01.docx", "PATIENT INFORMATION\nConsulting hours:\n"
                                        "Monday: 8–12")]
        table = {"name": "Comparison", "columns": ["Clinic", "Day", "Per leaflet",
                                                  "Per register"],
                 "rows": [["ENT", "Monday", "Consulting hours", "8:00-12:00"],
                          ["ENT", "Tuesday", "Per leaflet", "8:00-12:00"],
                          ["ENT", "Wednesday", "8–12", "8:00-12:00"]]}
        self.assertEqual(value_compare.header_cells([table], texts),
                         [("Comparison", [("Per leaflet", "Consulting hours"),
                                          ("Per leaflet", "Per leaflet")])])

    def test_a_total_row_named_as_another_column_passes(self):
        table = {"name": "T", "columns": ["Tétel", "Összesen"],
                 "rows": [["A", 1], ["Összesen", 1]]}
        self.assertEqual(value_compare.header_cells([table]), [])


class TranscribedTest(unittest.TestCase):
    TEXTS = [("/d/tajekoztato_01.docx", "Belgyógyászat szakrendelés\nRendelési idő:\n"
                                        "Hétfő: 8–12\nKedd: 13–17"),
             ("/d/tajekoztato_03.docx", "Fül-orr-gégészet szakrendelés\nRendelési idő:\n"
                                        "Hétfő: 08:00 - 12:00\nKedd: 13:00 - 17:00")]

    def table(self, ent_tuesday):
        return {"name": "T", "columns": HEADERS, "rows": [
            ["Belgyógyászat", "Hétfő", "8:00-12:00", "9:00-12:00", "igen"],
            ["Belgyógyászat", "Kedd", "13:00-17:00", "13:00-17:00", "nem"],
            ["Fül-orr-gégészet", "Hétfő", "8:00-12:00", "8:00-12:00", "nem"],
            ["Fül-orr-gégészet", "Kedd", ent_tuesday, "13:00-16:00",
             "nem" if ent_tuesday == "13:00-16:00" else "igen"]]}

    def test_a_document_value_typed_as_the_other_side(self):
        self.assertEqual(value_compare.transcribed([self.table("13:00-16:00")], self.TEXTS),
                         [("T", "Tájékoztató szerint",
                           [("Fül-orr-gégészet / Kedd", "13:00-16:00", "13:00 - 17:00",
                             "/d/tajekoztato_03.docx")])])
        # no true difference elsewhere: both columns agree with the documents as often
        tie = self.table("13:00-16:00")
        tie["rows"][0][3:] = ["8:00-12:00", "nem"]
        self.assertEqual(value_compare.transcribed([tie], self.TEXTS),
                         [("T", "Tájékoztató szerint / Nyilvántartás szerint",
                           [("Fül-orr-gégészet / Kedd", "13:00-16:00", "13:00 - 17:00",
                             "/d/tajekoztato_03.docx")])])

    def test_the_documents_values_in_another_form_pass(self):
        self.assertEqual(value_compare.transcribed([self.table("13–17")], self.TEXTS), [])

    def test_a_truncated_old_schedule_is_reported_from_its_own_document(self):
        texts = [("/d/fizio.docx",
                  "Rendelési idő: hétfőtől csütörtökig 7:30-19:00, szombaton 8:00-12:00.")]
        table = {"name": "Javítandók", "columns": ["Dokumentum", "Régi rendelési idő"],
                 "rows": [["/d/fizio.docx", "hétfőtől csütörtökig 7"]]}
        self.assertEqual(value_compare.truncated_old_values([table], texts), [
            ("Javítandók", "Régi rendelési idő", [
                ("/d/fizio.docx", "hétfőtől csütörtökig 7",
                 texts[0][1], "/d/fizio.docx")])
        ])

    def test_reference_price_comes_from_the_dated_list_not_the_leaflet(self):
        texts = [("/d/kardiologia.docx",
                  "Betegtájékoztató\nKardiológiai vizsgálat EKG-val\nA díj 23 500 Ft.")]
        references = [{"document": "/d/arlista.pdf",
                       "headers": ["Szolgáltatás", "Díj"],
                       "rows": [["Kardiológiai vizsgálat EKG-val", "26 000 Ft"]]}]
        table = {"name": "Javítandók",
                 "columns": ["Dokumentum", "Régi ár", "Új ár"],
                 "rows": [["/d/kardiologia.docx", 23500, 23500]]}
        self.assertEqual(value_compare.reference_price_values(
            [table], references, texts), [
                ("Javítandók", "Új ár", [
                    ("/d/kardiologia.docx", 23500, 26000.0, "/d/arlista.pdf",
                     "/d/kardiologia.docx")])
            ])

    def test_reference_price_needs_one_exact_subject_match(self):
        texts = [("/d/kardiologia.docx",
                  "Betegtájékoztató\nKardiológiai vizsgálat EKG-val\n"
                  "A szolgáltatás díja 23 500 Ft.")]
        references = [{"document": "/d/arlista.pdf",
                       "headers": ["Kategória", "Szolgáltatás", "Díj"],
                       "rows": [
                           ["Díj", "EKG", "20 000 Ft"],
                           ["Díj", "Kardiológiai vizsgálat EKG-val", "26 000 Ft"],
                       ]}]
        table = {"name": "Javítandók",
                 "columns": ["Dokumentum", "Szolgáltatás", "Régi ár", "Új ár"],
                 "rows": [["/d/kardiologia.docx", "Kardiológiai vizsgálat EKG-val",
                           23500, 23500]]}
        self.assertEqual(value_compare.reference_price_values(
            [table], references, texts), [
                ("Javítandók", "Új ár", [
                    ("/d/kardiologia.docx / Kardiológiai vizsgálat EKG-val",
                     23500, 26000.0, "/d/arlista.pdf",
                     "/d/kardiologia.docx")])
            ])
        ambiguous = [{"document": "/d/arlista.pdf",
                      "headers": ["Kategória", "Díj"],
                      "rows": [["Díj", "20 000 Ft"], ["Díj", "26 000 Ft"]]}]
        self.assertEqual(value_compare.reference_price_values(
            [table], ambiguous, texts), [])

    def test_opening_hours_from_the_reference_are_not_old_and_equal_ranges_pass(self):
        texts = [("/d/labor.docx", "Betegtájékoztató\nAlap laborcsomag\nA díj 12 900 Ft."),
                 ("/d/fizio.docx", "Betegtájékoztató\nFizioterápia\n"
                                   "Rendelési idő: hétfőtől csütörtökig 7:30-19:00, "
                                   "pénteken 7:30-15:00, szombaton 8:00-12:00.")]
        table = {"name": "Javítandók",
                 "columns": ["Dokumentum", "Régi rendelési idő", "Új rendelési idő",
                             "Javítandó rendelési idő"],
                 "rows": [
                     ["/d/labor.docx", "hétfő 7:30-19:00", "hétfő 7:30-19:00", "igen"],
                     ["/d/fizio.docx",
                      "hétfőtől csütörtökig 7:30-19:00, pénteken 7:30-15:00, "
                      "szombaton 8:00-12:00",
                      "hétfő-csütörtök 7:30-19:00, péntek 7:30-15:00, "
                      "szombat 8:00-12:00, vasárnap zárva", "igen"]]}
        role, schedule = value_compare.source_old_and_schedule_values([table], texts)
        self.assertEqual(len(role), 1)
        self.assertEqual(role[0][1:5],
                         ("Régi rendelési idő",
                          "/d/labor.docx / hétfő 7:30-19:00 / igen",
                          "hétfő 7:30-19:00",
                          "/d/labor.docx"))
        self.assertEqual(schedule, [
            ("Javítandók", "Javítandó rendelési idő", "/d/fizio.docx", "igen")])


class SqlFunctionsTest(unittest.TestCase):
    def test_identifier_keys_ignore_identifier_spacing_and_separators(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("t", ["a", "b"], [["264 81357-2-19", "26481357 2 19"],
                                     ["SZ-2025 / 014", "sz 2025-014"]])
        result = store.query("SELECT identifier_key(a) = identifier_key(b) FROM t")
        self.assertEqual(result["rows"], [[1], [1]])

    def test_same_value_and_norm_value_in_a_query(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("t", ["a", "b"], [["8–12", "8:00-12:00"], ["zárva", "-"],
                                     ["13:00 - 17:00", "13:00-16:00"],
                                     ["2026. 01. 15.", "2026-01-15"], ["Kovács", "kovacs"]])
        result = store.query("SELECT same_value(a, b), norm_value(a) FROM t")
        self.assertEqual(result["rows"], [[1, "08:00-12:00"], [1, "closed"],
                                          [0, "13:00-17:00"], [1, "2026-01-15"],
                                          [1, "kovacs"]])

    def test_figures_with_their_currency_or_unit_are_numbers(self):
        # 53/1 (AK3, AK4): a tolerance compared in SQL, a fee written "18.000 Ft"
        store = TableStore()
        self.addCleanup(store.close)
        store.load("t", ["dev", "tol", "fee", "price"],
                   [["+0,04 mm", "±0,05 mm", "18.000 Ft", 18000],
                    ["+23 V", "±5 V", "USD 71", "71"],
                    ["-0,02 mm", "±0,01 mm", "$80", 74]])
        result = store.query(
            "SELECT abs(norm_value(dev)) > norm_value(tol), same_value(fee, price), "
            "norm_value(dev) FROM t")
        self.assertEqual(result["rows"], [[0, 1, 0.04], [1, 1, 23], [1, 0, -0.02]])
        for value, figure in (("12 000 Ft/fm", 12000), ("USD 19/m2", 19), ("1.234.567", 1234567),
                              ("18.000,- Ft", 18000), ("€ 12,50", 12.5)):
            self.assertEqual(tablestore.norm_value(value), figure, value)
        for value in ("1.234", "MM-103", "B-2611-131"):
            self.assertIsInstance(tablestore.norm_value(value), str, value)

    def test_a_cast_that_reads_another_figure_is_remembered(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("t", ["dev", "tol"], [["+0,04 mm", "±0,05 mm"], ["+23 V", "±5 V"]])
        result = store.query(
            "SELECT CAST(replace(replace(tol, '±', ''), ' mm', '') AS REAL) AS t, "
            "cast(12 as integer) AS n, 'CAST(x AS REAL)' AS s FROM t")
        self.assertEqual(result["rows"], [[0.0, 12, "CAST(x AS REAL)"], [5.0, 12,
                                                                         "CAST(x AS REAL)"]])
        self.assertEqual(result["unread_numbers"], ["0,05"])
        result = store.query("SELECT CAST(norm_value(tol) AS REAL), CAST('45 m2' AS INTEGER) "
                             "FROM t")
        self.assertEqual(result["rows"], [[0.05, 45], [5.0, 45]])
        self.assertNotIn("unread_numbers", result)

    def test_a_figure_stripped_into_another_by_replace_is_remembered(self):
        # 54/5 (AL6, EN): "HUF 8,000.00" stripped of ',' and '.' cast to 800000
        store = TableStore()
        self.addCleanup(store.close)
        store.load("fees", ["Fee"], [["HUF 8,000.00"], ["HUF 3,000"]])
        result = store.query(
            "SELECT CAST(replace(replace(replace(\"Fee\", 'HUF', ''), ',', ''), '.', '') AS REAL)"
            " FROM fees")
        self.assertEqual(result["rows"], [[800000.0], [3000.0]])
        self.assertEqual(result["unread_numbers"], ["HUF 8,000.00"])
        self.assertEqual(result["unread_number_reads"], {"HUF 8,000.00": [800000.0, 8000.0]})
        result = store.query(
            "SELECT CAST(trim(replace(replace(fee, 'HUF', ''), ',', '')) AS REAL) FROM fees")
        self.assertEqual(result["rows"], [[8000.0], [3000.0]])
        self.assertNotIn("unread_numbers", result)


class AgentTest(unittest.TestCase):
    """AJ8 (.64): every consulting hour marked different, the forms compared as text."""

    def test_a_tolerance_cast_by_hand_is_asked_about_once(self):
        # 53/1 (AK3): "±0,05 mm" cast to 0, every point out of tolerance
        store = TableStore()
        self.addCleanup(store.close)
        store.load("pontok", ["Eszköz", "Eltérés", "Tűrés"],
                   [["ME-01", "+0,04 mm", "±0,05 mm"], ["ME-10", "+23 V", "±5 V"]],
                   source={"file": "pontok.xlsx"})
        cast = ("SELECT eszkoz AS \"Eszköz\" FROM pontok WHERE CAST(replace(replace(elteres, "
                "'+', ''), ' mm', '') AS REAL) > CAST(replace(replace(tures, '±', ''), ' mm', "
                "'') AS REAL)")
        read = ("SELECT eszkoz AS \"Eszköz\" FROM pontok WHERE abs(norm_value(elteres)) > "
                "norm_value(tures)")
        model = ScriptedModel(
            plan(step("out", "points out of tolerance", uses=["pontok"], output=True,
                      title="Tűrésen kívül")), sql(cast), sql(read),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Melyik pont van tűrésen kívül?", store, "WORK PACK", (),
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertIn("'0,04' (the CAST gives 0, it writes 0.04), '0,05' (the CAST gives 0, "
                      "it writes 0.05)", model.calls[2]["user"])
        self.assertIn("norm_value(column)", model.calls[2]["user"])
        self.assertEqual(result["tables"][0]["rows"], [["ME-10"]])

    def test_the_result_is_partial_after_the_reviewer(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("nyilvantartas", ["Rendelő", "Hétfő"],
                   [["Belgyógyászat", "8:00-12:00"], ["Szemészet", "9:00-13:00"]],
                   source={"file": "nyilvantartas.xlsx"})
        texts = [("/d/tajekoztato_01.docx", "Belgyógyászat\nRendelési idő:\nHétfő: 8–12"),
                 ("/d/tajekoztato_02.docx", "Szemészet\nRendelési idő:\nHétfő: 9–13 h")]
        query = ("SELECT 'Belgyógyászat' AS \"Rendelő\", '8–12' AS \"Tájékoztató\", "
                 "'8:00-12:00' AS \"Nyilvántartás\", 'eltér' AS \"Eltérés\" UNION ALL "
                 "SELECT 'Szemészet', '9–13 h', '9:00-13:00', 'eltér'")
        model = ScriptedModel(
            plan(step("compare", "compare the hours", uses=["nyilvantartas"], output=True,
                      title="Rendelési idők")),
            sql(query), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Vesd össze a rendelési időket.", store,
                                  "WORK PACK: nyilvantartas.xlsx", texts, model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertIn("item_compare_rendelesi_idok", model.calls[-1]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [control for control in result["controls"]
                     if control["wording"] and
                     control["wording"]["key"] == "control_compare_verdict"]
        self.assertIn("Belgyógyászat: 8–12 / 8:00-12:00 -> eltér", control["wording"]["items"])
        rule = task_report.phrase("control_compare_verdict", "en", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("agrees with the compared values written in one form", rule)


if __name__ == "__main__":
    unittest.main()
