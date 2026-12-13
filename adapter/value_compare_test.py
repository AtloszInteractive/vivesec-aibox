import json
import unittest

import office_agent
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


class SqlFunctionsTest(unittest.TestCase):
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


class AgentTest(unittest.TestCase):
    """AJ8 (.64): every consulting hour marked different, the forms compared as text."""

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
