import json
import unittest

import office_agent
import overlap_checks
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

BILLED = {"name": "Elszámolható pótmunkák", "table": "billed",
          "columns": ["Tételkód", "Mennyiség", "Nettó"],
          "rows": [["T-101", 30, 204000], ["T-102", 20, 230000], ["T-107", 18, 340200],
                   ["Összesen", None, 774200]]}
LEFT_OUT = {"name": "Nem elszámolható tételek", "table": "excluded",
            "columns": ["Tételkód", "Ok"],
            "rows": [["T-105", "Nincs írásos elrendelés"], ["T-107", "Csak javaslat"]]}


class OverlapsTest(unittest.TestCase):
    """AK1 HU (53/1): an item billed and listed among the items not billed."""

    def test_an_item_left_out_and_billed(self):
        self.assertEqual(overlap_checks.overlaps([BILLED, LEFT_OUT]),
                         [("Nem elszámolható tételek", "Elszámolható pótmunkák", ["T-107"])])

    def test_no_overlap_a_status_list_or_no_left_out_table(self):
        billed = dict(BILLED, rows=BILLED["rows"][:2])
        self.assertEqual(overlap_checks.overlaps([billed, LEFT_OUT]), [])
        # every item with its status, no figure: not counted
        status = {"name": "Tételek", "table": "all", "columns": ["Tételkód", "Állapot"],
                  "rows": [["T-105", "e-mail"], ["T-107", "javaslat"]]}
        self.assertEqual(overlap_checks.overlaps([status, LEFT_OUT]), [])
        # two tables neither of which lists what is left out
        self.assertEqual(overlap_checks.overlaps([BILLED, dict(LEFT_OUT, name="Tételek",
                                                               table="items")]), [])

    def test_a_unit_is_no_item_code(self):
        # live run 54/7: "m2" in the unit columns of both tables is not an item
        billed = dict(BILLED, columns=["Tételkód", "Egység", "Nettó"],
                      rows=[["T-101", "m2", 204000], ["T-102", "db", 230000]])
        left = dict(LEFT_OUT, columns=["Tételkód", "Egység", "Ok"],
                    rows=[["T-106", "m2", "hibajavítás"], ["T-108", None, "alapszerződés"]])
        self.assertEqual(overlap_checks.overlaps([billed, left]), [])

    def test_an_item_billed_twice_and_left_out(self):
        # .69-like baseline: T-105 twice among the billed rows, once without a figure
        billed = dict(BILLED, rows=[["T-101", 30, 204000], ["T-105", 25, 300000],
                                    ["T-105", None, None], [None, "Összesen", 504000]])
        self.assertEqual(overlap_checks.overlaps([billed, LEFT_OUT])[0][2], ["T-105"])

    def test_the_planners_step_name_and_other_languages(self):
        left = dict(LEFT_OUT, name="Positionen", table="not_billable_items")
        self.assertEqual(len(overlap_checks.overlaps([BILLED, left])), 1)
        left = dict(LEFT_OUT, name="Nicht abrechenbare Positionen", table="t2")
        self.assertEqual(len(overlap_checks.overlaps([BILLED, left])), 1)


class AgentTest(unittest.TestCase):
    def test_an_item_both_billed_and_left_out_is_partial(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("items", ["Tételkód", "Mennyiség", "Ár"],
                   [["T-101", 30, 6800], ["T-105", 25, 12000], ["T-107", 18, 18900]],
                   source={"file": "items.xlsx"})
        model = ScriptedModel(
            plan(step("billed", "billed items", uses=["items"], output=True,
                      title="Elszámolható pótmunkák"),
                 step("excluded", "items not billed", uses=["items"], output=True,
                      title="Nem elszámolható tételek")),
            sql("SELECT tetelkod AS \"Tételkód\", mennyiseg * ar AS \"Nettó\" FROM items"),
            sql("SELECT tetelkod AS \"Tételkód\", 'nincs elrendelés' AS \"Ok\" FROM items "
                "WHERE tetelkod <> 'T-101'"),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Pótmunkák elszámolása.", store, "WORK PACK", (),
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_left_out_counted")
        self.assertEqual(control["wording"]["items"], "T-105, T-107")
        rule = task_report.phrase("control_left_out_counted", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("\u201eElszámolható pótmunkák\u201d", rule)


if __name__ == "__main__":
    unittest.main()
