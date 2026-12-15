import json
import unittest

import office_agent
import task_report
import uniform_checks
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

REGISTER = ("register", ["Tevékenység", "Adatfeldolgozó"],
            [["Bérszámfejtés", "Példa Bérszámfejtő Kft."], ["IT", "Rendszergazda Kft."],
             ["Támogatás", "Rendszergazda Plusz Kft."], ["Mentés", "Adatpark Kft."],
             ["Hírlevél", "Hírlevél Szolgáltató Kft."]])
PRICES = ("prices", ["Item code", "Description", "Net unit price (USD)"],
          [["PM-01", "Waterproofing", 19], ["PM-02", "Fence", 33], ["PM-03", "Plinth", 25],
           ["PM-04", "Sockets", 22], ["PM-06", "Rainwater", 25]])


class VerdictsTest(unittest.TestCase):
    """AK2 (.68): every processor of the register "no agreement"."""

    def output(self, verdicts, title="Adatfeldolgozók"):
        return {"name": title, "columns": ["Adatfeldolgozó", "Szerződés"],
                "rows": [[row[1], verdict] for row, verdict in zip(REGISTER[2], verdicts)]}

    def test_every_item_of_the_register_judged_alike(self):
        found = uniform_checks.verdicts([self.output(["nincs szerződés"] * 5)], [REGISTER])
        self.assertEqual(found, [("Adatfeldolgozók", "Szerződés", "nincs szerződés", 5,
                                  "register")])

    def test_mixed_verdicts_or_a_list_of_some_items_pass(self):
        mixed = ["van"] * 2 + ["nincs szerződés"] * 3
        self.assertEqual(uniform_checks.verdicts([self.output(mixed)], [REGISTER]), [])
        some = {"name": "Hiányzó szerződések", "columns": ["Adatfeldolgozó", "Szerződés"],
                "rows": [["Rendszergazda Plusz Kft.", "nincs"], ["Adatpark Kft.", "nincs"],
                         ["Iratőr Kft.", "nincs"], ["Futár Kft.", "nincs"]]}
        self.assertEqual(uniform_checks.verdicts([some], [REGISTER]), [])

    def test_the_same_positive_verdict_everywhere_passes(self):
        self.assertEqual(uniform_checks.verdicts([self.output(["egyezik"] * 5)], [REGISTER]),
                         [])
        self.assertEqual(uniform_checks.verdicts([self.output(["van szerződés"] * 5)],
                                                 [REGISTER]), [])


class LookupsTest(unittest.TestCase):
    """AK1 (.68, EN): USD 19, the first unit price, for every extra work item."""

    ROWS = [["PM-01", 45, 19, 855], ["PM-03", 30, 19, 570], ["PM-04", 12, 19, 228],
            ["PM-06", 10, 19, 190], ["TOTAL", None, None, 1843]]

    def output(self, rows):
        return {"name": "Settlement", "columns": ["Item code", "Quantity", "Unit price", "Net"],
                "rows": rows}

    def test_one_price_for_items_whose_prices_differ(self):
        [(title, column, value, key, wrong)] = uniform_checks.lookups(
            [self.output(self.ROWS)], [PRICES])
        self.assertEqual((title, column, value, key), ("Settlement", "Unit price", 19,
                                                       "Item code"))
        self.assertEqual(wrong, [("PM-03", 25), ("PM-04", 22), ("PM-06", 25)])

    def test_each_items_own_price_or_one_price_of_the_source_pass(self):
        rows = [["PM-01", 45, 19, 855], ["PM-03", 30, 25, 750], ["PM-04", 12, 22, 264]]
        self.assertEqual(uniform_checks.lookups([self.output(rows)], [PRICES]), [])
        rows = [["PM-03", 30, 25, 750], ["PM-06", 10, 25, 250], ["PM-03b", 1, 25, 25]]
        self.assertEqual(uniform_checks.lookups([self.output(rows)], [PRICES]), [])


class EmptyListsTest(unittest.TestCase):
    """AL7 (.69, patient leaflets): "done" with no item and "all fine"."""

    REQUEST = "Melyik betegtájékoztatóban szerepel elavult ár? Készíts listát."

    def test_a_list_asked_and_nothing_found(self):
        empty = {"name": "Elavult árak", "keys": ["fajl", "ar"], "rows": []}
        fine = {"name": "Összegzés", "keys": ["ellenorzes", "db"],
                "rows": [["mind rendben", 0], ["Összesen", 0]]}
        self.assertEqual(uniform_checks.empty_lists(self.REQUEST, [fine, empty]),
                         ["Elavult árak"])
        self.assertEqual(uniform_checks.empty_lists(
            "Which devices are due? Make a list.", [{"name": "Due", "rows": [["None"]]}]),
            ["Due"])

    def test_a_row_of_data_or_no_list_asked_passes(self):
        empty = {"name": "Elavult árak", "rows": []}
        compared = {"name": "Összevetés", "rows": [["tajekoztato_1.pdf", "egyezik"]]}
        self.assertEqual(uniform_checks.empty_lists(self.REQUEST, [compared, empty]), [])
        self.assertEqual(uniform_checks.empty_lists(
            "Van-e elavult ár? Válaszolj röviden.", [empty]), [])


class AgentTest(unittest.TestCase):
    """AK5: an empty match or one looked-up value for all is not "done"."""

    def run_task(self, tables, query, request, *replies):
        store = TableStore()
        self.addCleanup(store.close)
        for name, headers, rows in tables:
            store.load(name, headers, rows, source={"file": name + ".xlsx"})
        model = ScriptedModel(
            plan(step("out", "the result", uses=[t[0] for t in tables], output=True,
                      title="Result")), sql(query), *replies)
        return office_agent.run(request, store, "WORK PACK", (), model=model,
                                lang="Hungarian", methods=False, rules=False)

    def test_no_processor_matched_is_partial(self):
        contracts = ("contracts", ["Szám", "Partner"],
                     [["AFSZ-01", "a(z) Példa Bérszámfejtő Kft. (adatfeldolgozó)"],
                      ["AFSZ-02", "a(z) Rendszergazda Kft. (adatfeldolgozó)"]])
        query = ("SELECT r.adatfeldolgozo AS \"Adatfeldolgozó\", CASE WHEN c.partner IS NULL "
                 "THEN 'nincs szerződés' ELSE 'van' END AS \"Szerződés\" FROM register r "
                 "LEFT JOIN contracts c ON c.partner = r.adatfeldolgozo")
        result = self.run_task([REGISTER, contracts], query,
                               "Melyik adatfeldolgozóval nincs szerződés?",
                               json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_uniform_verdict")
        rule = task_report.phrase("control_uniform_verdict", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("nem minden tétel ítélete \u201enincs szerződés\u201d", rule)

    def test_one_unit_price_for_all_is_partial(self):
        log = ("log", ["Item code", "Quantity"], [["PM-01", 45], ["PM-02", 20], ["PM-03", 30],
                                                  ["PM-04", 12], ["PM-06", 10]])
        query = ("SELECT l.item_code AS \"Item code\", l.quantity AS \"Quantity\", "
                 "(SELECT net_unit_price_usd FROM prices LIMIT 1) AS \"Unit price\" FROM log l")
        result = self.run_task([PRICES, log], query, "Settle the ordered extra work.",
                               json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_uniform_lookup")
        self.assertIn("PM-03: 25", control["wording"]["items"])

    def test_an_empty_list_is_partial(self):
        query = ("SELECT r.adatfeldolgozo AS \"Adatfeldolgozó\" FROM register r "
                 "WHERE r.adatfeldolgozo = 'nincs ilyen'")
        result = self.run_task([REGISTER], query, "Sorold fel a szerződés nélküli "
                               "adatfeldolgozókat.", json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") == "control_empty_list")
        rule = task_report.phrase("control_empty_list", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("listát kér", rule)


if __name__ == "__main__":
    unittest.main()
