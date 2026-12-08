import json
import unittest

import office_agent
import verdict_checks
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

COLUMNS = ["dolgozo", "gyakorlat", "min_gyakorlat", "teljesules", "kotelezo"]
LABELS = ["Dolgozó", "Gyakorlat (év)", "Min. gyakorlat (év)", "Gyakorlat teljesülés",
          "Kötelező"]


class PairsTest(unittest.TestCase):
    def test_a_verdict_on_a_figure_and_its_minimum(self):
        rows = [["D-1050", "9", 5, "Elégtelen gyakorlat", "igen"],
                ["D-1055", "3", 5, "Megfelelő", "nem"]]
        found = verdict_checks.pairs(COLUMNS, LABELS, rows)
        self.assertEqual([(item["verdict"], item["actual"], item["limit"], item["bound"],
                           item["met"], item["not_met"]) for item in found],
                         [("teljesules", "gyakorlat", "min_gyakorlat", "ge", ["Megfelelő"],
                           ["Elégtelen gyakorlat"])])

    def test_without_a_threshold_column_nothing_is_judged(self):
        rows = [["D-1050", "9", "Elégtelen"]]
        self.assertEqual(verdict_checks.pairs(["d", "gy", "v"], ["Dolgozó", "Gyakorlat (év)",
                                                                  "Gyakorlat teljesülés"], rows),
                         [])

    def test_the_query_returns_the_contradicting_rows_only(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("matrix", LABELS, [["D-1050", "9", 5, "Elégtelen gyakorlat", "igen"],
                                      ["D-1051", "5", 5, "Megfelelő", "igen"],
                                      ["D-1052", "2", 5, "Elégtelen gyakorlat", "igen"],
                                      ["D-1053", "1", 5, "Megfelelő", "igen"],
                                      ["D-1054", "", 5, "Elégtelen gyakorlat", "igen"]],
                   source={"file": "m.xlsx"})
        table = store.table("matrix")
        names = {label["name"]: label["label"] for label in store.column_labels("matrix")}
        labels = [names.get(column, column) for column in table["columns"]]
        pair = verdict_checks.pairs(table["columns"], labels, table["rows"])[0]
        result = store.query(verdict_checks.sql("matrix", pair), name="check_matrix")
        worker = table["columns"][labels.index("Dolgozó")]
        names = [row[result["columns"].index(worker)] for row in result["rows"]]
        self.assertEqual(sorted(names), ["D-1050", "D-1053"])


class AgentTest(unittest.TestCase):
    """UC16: every role judged "insufficient", though 9 years keep the 5-year minimum."""

    WRONG = ("SELECT dolgozo AS \"Dolgozó\", gyakorlat AS \"Gyakorlat (év)\", minimum AS "
             "\"Min. gyakorlat (év)\", CASE WHEN gyakorlat < minimum THEN 'Megfelelő' ELSE "
             "'Elégtelen gyakorlat' END AS \"Gyakorlat teljesülés\" FROM kompetencia")
    RIGHT = WRONG.replace("gyakorlat < minimum", "gyakorlat >= minimum")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("kompetencia", ["dolgozo", "gyakorlat", "minimum"],
                        [["D-1050", 9, 5], ["D-1055", 3, 5]], source={"file": "k.xlsx"})

    def run_task(self, *replies):
        model = ScriptedModel(
            plan(step("matrix", "role matrix", uses=["kompetencia"], output=True,
                      title="Szerepkör-mátrix")),
            sql(self.WRONG), *replies)
        result = office_agent.run("Szerepkör-mátrix.", self.store, "WORK PACK: k.xlsx", (),
                                  model=model, lang="Hungarian", methods=False, rules=False)
        return model, result

    def test_a_contradicting_verdict_is_corrected_by_the_reviewer(self):
        fix = json.dumps({"cause": "The comparison was reversed.",
                          "fixes": [{"kind": "step", "name": "matrix", "sql": self.RIGHT}]})
        model, result = self.run_task(fix)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "sql", "fix"])
        reviewer = model.calls[2]["user"]
        self.assertIn("FAILED CONTROLS", reviewer)
        self.assertIn("Gyakorlat (év) >= Min. gyakorlat (év)", reviewer)
        self.assertEqual([row[-1] for row in result["tables"][0]["rows"]],
                         ["Megfelelő", "Elégtelen gyakorlat"])
        control = result["controls"][0]
        self.assertEqual((control["engine"], control["status"], control["wording"]["key"]),
                         (True, "passed", "control_threshold"))

    def test_a_verdict_still_contradicting_its_figures_stops_the_task(self):
        # the reviewer may not rewrite the engine's control away
        fix = json.dumps({"cause": "?", "fixes": [
            {"kind": "control", "name": "threshold_matrix_gyakorlat_teljesules",
             "sql": "SELECT 1 WHERE 0"}]})
        model, result = self.run_task(fix, fix, fix)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "check_failed")
        self.assertEqual(result["controls"][0]["status"], "failed")
        self.assertEqual(result["controls"][0]["rows"], 2)


if __name__ == "__main__":
    unittest.main()
