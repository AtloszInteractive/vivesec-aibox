import datetime
import json
import unittest

import office_agent
import task_report
import window_checks as w
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

D = datetime.date
TODAY = D(2026, 12, 15)
O1_HU = ("Kinek jár le valamelyik okmánya a következő 90 napban? Kérem a listát Excelben, "
         "lejárat szerint rendezve.")
O1_EN = ("Whose documents expire in the next 90 days? Please give me the list in Excel, "
         "sorted by expiry date.")


class WindowTest(unittest.TestCase):
    def test_a_window_counted_from_today_in_four_languages(self):
        for request in (O1_HU, O1_EN,
                        "Wessen Dokumente laufen in den nächsten 90 Tagen ab?",
                        "Hvis dokumenter udløber inden for de næste 90 dage?",
                        "Kinek jár le 90 napon belül az engedélye?"):
            self.assertEqual(w.window(request, TODAY)[:2], (TODAY, D(2027, 3, 15)), request)
        self.assertEqual(w.window("Which licences expire within three months?", TODAY)[1],
                         D(2027, 3, 15))
        self.assertEqual(w.window("a következő hét napban", TODAY)[1], D(2026, 12, 22))

    def test_a_window_ending_on_a_written_date(self):
        self.assertEqual(w.window("Melyik GKI kártya jár le 2027. március 31-ig?", TODAY)[1],
                         D(2027, 3, 31))
        self.assertEqual(w.window("Which cards expire until 2027-03-31?", TODAY)[1],
                         D(2027, 3, 31))
        self.assertEqual(w.window("Which licences expire by 31 March 2027?", TODAY)[1],
                         D(2027, 3, 31))
        self.assertEqual(w.window(
            "Which instruments are due by 28 February 2027?", TODAY)[1],
            D(2027, 2, 28))

    def test_no_window(self):
        for request in ("Show the next 3 articles", "Összesítsd a 2026-os számlákat",
                        "Készíts listát a sofőrökről", "Mi történt 2026-03-31-én?"):
            self.assertIsNone(w.window(request, TODAY), request)

    def test_an_order_asked_by_a_date(self):
        self.assertTrue(w.wants_order(O1_HU))
        self.assertTrue(w.wants_order(O1_EN))
        self.assertTrue(w.wants_order("Bitte die Liste nach Ablaufdatum sortiert."))
        self.assertFalse(w.wants_order("Rendezd a listát név szerint."))
        self.assertFalse(w.wants_order(O1_HU.split("?")[0]))


ROWS = [["Csonka Gábor", "GKI kártya", "2027-01-20"],
        ["Nagy István", "Orvosi alkalmassági", "2027-07-15"],
        ["Illés Tamás", "Orvosi alkalmassági", "2026-12-28"],
        ["Tóth Gábor", "GKI kártya", "2027. 09. 03."]]
OUTPUT = {"name": "Lejáró okmányok", "columns": ["Név", "Okmány", "Lejárat"], "rows": ROWS}


class RowsTest(unittest.TestCase):
    def test_rows_after_the_window_and_the_order(self):
        found = w.window(O1_HU, TODAY)
        [(title, column, late)] = w.beyond([OUTPUT], found)
        self.assertEqual((title, column), ("Lejáró okmányok", "Lejárat"))
        self.assertEqual(late, [("Nagy István / Orvosi alkalmassági", D(2027, 7, 15)),
                                ("Tóth Gábor / GKI kártya", D(2027, 9, 3))])
        self.assertEqual(w.unsorted([OUTPUT], O1_HU), [("Lejáró okmányok", "Lejárat")])
        self.assertEqual(w.order(ROWS, 2), [2, 0, 1, 3])
        right = dict(OUTPUT, rows=[ROWS[2], ROWS[0]])
        self.assertEqual(w.beyond([right], found), [])
        self.assertEqual(w.unsorted([right], O1_HU), [])
        self.assertEqual(w.unsorted([OUTPUT], "Kinek jár le okmánya 90 napon belül?"), [])

    def test_the_date_column_is_the_expiry_one(self):
        headers = ["Név", "Kiállítva", "Érvényes", "Megjegyzés"]
        rows = [["A", "2020-01-01", "2027-01-01", ""], ["B", "2021-01-01", "2027-02-01", ""]]
        self.assertEqual(w.date_column(headers, rows), 2)
        self.assertEqual(w.date_column(
            ["Eszköz", "Következő kalibrálás dátuma"], [rows[0][:2]]), 1)
        # two date columns, none named for an expiry: nothing is claimed
        self.assertIsNone(w.date_column(["Név", "Kezdet", "Vég"], [r[:3] for r in rows]))


class AgentTest(unittest.TestCase):
    """AL8 (.69, O1 EN): July and September in a list of the next 90 days, unsorted."""

    LIST = ("SELECT 'Csonka Gábor' AS nev, 'GKI kártya' AS okmany, '2027-01-20' AS lejarat "
            "UNION ALL SELECT 'Nagy István', 'Orvosi alkalmassági', '2027-07-15' "
            "UNION ALL SELECT 'Illés Tamás', 'Orvosi alkalmassági', '2026-12-28'")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("okmanyok", ["Név", "Okmány", "Érvényes"],
                        [list(row) for row in ROWS], source={"file": "okmanyok.xlsx"})

    def run_task(self, model):
        return office_agent.run(O1_HU, self.store, "WORK PACK: okmanyok.xlsx", [],
                                model=model, lang="Hungarian", methods=False, rules=False,
                                today=TODAY)

    def test_the_window_reaches_the_prompts_and_the_reviewer(self):
        model = ScriptedModel(
            plan(step("list", "expiring", uses=["okmanyok"], output=True,
                      title="Lejáró okmányok")),
            sql(self.LIST), json.dumps({"cause": "-", "fixes": []}))
        result = self.run_task(model)
        self.assertIn("WINDOW: the request's period \"kovetkezo 90 napban\" runs from "
                      "2026-12-15 to 2027-03-15", model.calls[0]["user"])
        self.assertIn("item_window_lejaro_okmanyok", model.calls[-1]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [c for c in result["controls"]
                     if (c["wording"] or {}).get("key") == "control_window_beyond_mended"]
        self.assertEqual(control["wording"]["items"], "Nagy István / Orvosi alkalmassági: "
                                                      "2027-07-15")
        rule = task_report.phrase("control_window_beyond_mended", "hu", **{
            k: v for k, v in control["wording"].items() if k != "key"})
        self.assertIn("időszak utáni", rule)
        # the engine ordered the rows by the expiry, earliest first
        table = self.store.table(result["steps"][0]["table"])
        self.assertEqual([row[0] for row in table["rows"]],
                         ["Illés Tamás", "Csonka Gábor"])
        [ordered] = [c for c in result["controls"]
                     if (c["wording"] or {}).get("key") == "control_window_sorted"]
        self.assertEqual(ordered["status"], office_agent.CHECK_PASSED)
        self.assertFalse(any((c["wording"] or {}).get("key") == "control_window_order"
                             for c in result["controls"]))

    def test_the_reviewer_keeps_the_window_and_the_result_is_done(self):
        fixed = ("SELECT 'Csonka Gábor' AS nev, 'GKI kártya' AS okmany, '2027-01-20' AS "
                 "lejarat UNION ALL SELECT 'Illés Tamás', 'Orvosi alkalmassági', '2026-12-28'")
        model = ScriptedModel(
            plan(step("list", "expiring", uses=["okmanyok"], output=True,
                      title="Lejáró okmányok")),
            sql(self.LIST),
            json.dumps({"cause": "rows after the window",
                        "fixes": [{"kind": "step", "name": "list", "sql": fixed}]}))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        table = self.store.table(result["steps"][0]["table"])
        self.assertEqual([row[0] for row in table["rows"]], ["Illés Tamás", "Csonka Gábor"])


if __name__ == "__main__":
    unittest.main()
