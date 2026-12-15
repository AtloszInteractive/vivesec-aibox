import datetime
import json
import unittest

import latest_records
import office_agent
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

D = datetime.date


def certificate(number, device, done, due):
    return ("/d/%s.docx" % number,
            "KALIBRÁLÁSI TANÚSÍTVÁNY\nTanúsítvány száma: %s\nEszköz azonosító: %s\n"
            "Kalibrálás dátuma: %s\nKövetkező kalibrálás esedékes: %s\nEredmény: Megfelelt"
            % (number, device, done, due))


# made up: MM-103 calibrated again in 2026, MM-102 once
TEXTS = [certificate("KT-2025-0107", "MM-103", "2025. 01. 15.", "2026. 01. 15."),
         certificate("KT-2025-0402", "MM-102", "2025. 12. 01.", "2026. 12. 01."),
         certificate("KT-2026-0133", "MM-103", "2026. 06. 20.", "2027. 06. 20.")]


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("eszkozlista", ["Azonosító", "Megnevezés"],
                        [["MM-102", "Mikrométer"], ["MM-103", "Nyomatékkulcs"]],
                        source={"file": "eszkozlista.xlsx"})


class HistoriesTest(StoreCase):
    def test_the_later_certificate_is_the_current_record(self):
        found = latest_records.histories(self.store, TEXTS)
        self.assertEqual(list(found), ["MM-103"])
        self.assertEqual(found["MM-103"]["current"]["source"], "/d/KT-2026-0133.docx")
        self.assertEqual([record["source"] for record in found["MM-103"]["earlier"]],
                         ["/d/KT-2025-0107.docx"])

    def test_a_list_of_devices_is_no_record_of_one(self):
        texts = TEXTS + [("/d/ütemterv.docx", "Kalibrálási ütemterv 2027-03-01\nMM-102, "
                                              "MM-103")]
        found = latest_records.histories(self.store, texts)
        self.assertEqual([record["source"] for record in found["MM-103"]["earlier"]],
                         ["/d/KT-2025-0107.docx"])

    def test_the_rows_of_a_calibration_log_and_an_id_without_a_pattern(self):
        self.store.load("naplo", ["Eszköz", "Kalibrálva", "Következő"],
                        [["Mérleg 7", "2025-03-01", "2026-03-01"],
                         ["Mérleg 7", "2026-02-20", "2027-02-20"],
                         ["Mérleg 9", "2026-01-10", "2027-01-10"]],
                        source={"file": "naplo.xlsx"})
        self.store.load("eszkozok", ["Eszköz", "Hely"], [["Mérleg 7", "A"], ["Mérleg 9", "B"]],
                        source={"file": "eszkozok.xlsx"})
        found = latest_records.histories(self.store, [])
        self.assertEqual(found["Mérleg 7"]["current"]["source"], "naplo, row 2")
        self.assertNotIn("Mérleg 9", found)

    def test_records_that_cross_have_no_current_one(self):
        texts = [("/d/a.docx", "Eszköz: MM-103\nKalibrálás dátuma: 2026-01-10\n"
                               "Következő: 2027-06-01"),
                 ("/d/b.docx", "Eszköz: MM-103\nKalibrálás dátuma: 2026-02-10\n"
                               "Következő: 2027-01-01")]
        self.assertEqual(latest_records.histories(self.store, texts), {})

    def test_numbered_agreements_are_no_records_of_one_item(self):
        # 54/4 (AL5): "DPA-2026/03" and "DPA-2026/07" are two agreements, not two records
        # of an item "DPA-2026"
        texts = [("/d/%d.docx" % n, "Agreement no.: DPA-2026/0%d\nDated: 2026-03-0%d"
                  % (n, n)) for n in (3, 7)]
        self.assertEqual(latest_records.histories(self.store, texts), {})


class StaleTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.found = latest_records.histories(self.store, TEXTS)

    def test_a_row_dated_from_the_earlier_certificate(self):
        output = {"name": "Esedékes", "rows": [
            ["MM-102", "2025-12-01", "2026-12-01", "lejárt"],
            ["MM-103", "2025-01-15", "2026-01-15", "lejárt"]]}
        [(title, wrong)] = latest_records.stale(self.found, [output])
        self.assertEqual(title, "Esedékes")
        self.assertEqual(wrong, [("MM-103", D(2025, 1, 15), "/d/KT-2025-0107.docx",
                                  D(2026, 6, 20), "/d/KT-2026-0133.docx")])

    def test_the_latest_dates_and_a_history_pass(self):
        right = {"name": "Állapot", "rows": [["MM-103", "2026-06-20", "2027-06-20", "ok"]]}
        both = {"name": "Előzmény", "rows": [["MM-103", "2025-01-15", "2026-06-20"]]}
        history = {"name": "Tanúsítványok", "rows": [["MM-103", "2025-01-15", "KT-2025-0107"],
                                                     ["MM-103", "2026-06-20", "KT-2026-0133"]]}
        undated = {"name": "Lista", "rows": [["MM-103", "esedékes"]]}
        self.assertEqual(latest_records.stale(self.found, [right, both, history, undated]), [])


class AgentTest(StoreCase):
    """AJ8 (.64): a device calibrated again listed as due from its earlier certificate."""

    STALE = ("SELECT 'MM-102' AS \"Azonosító\", '2026-12-01' AS \"Esedékes\" UNION ALL "
             "SELECT 'MM-103', '2026-01-15'")

    def test_the_result_is_partial_after_the_reviewer(self):
        model = ScriptedModel(
            plan(step("due", "devices due", uses=["eszkozlista"], output=True,
                      title="Esedékes eszközök")),
            sql(self.STALE), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Mely eszközök kalibrálása esedékes 2027-01-31-ig?",
                                  self.store, "WORK PACK: eszkozlista.xlsx", TEXTS,
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertIn("item_latest_esedekes_eszkozok", model.calls[-1]["user"])
        self.assertIn("MAX of the date per item id", model.calls[-1]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [control for control in result["controls"]
                     if control["wording"] and
                     control["wording"]["key"] == "control_item_latest"]
        self.assertEqual(control["wording"]["items"], "MM-103: 2026-01-15 (KT-2025-0107.docx) "
                         "instead of 2027-06-20 (KT-2026-0133.docx)")
        rule = task_report.phrase("control_item_latest", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("a legutolsó irata alapján", rule)

    def test_the_reviewer_takes_the_latest_certificate_and_the_result_is_done(self):
        fixed = "SELECT 'MM-102' AS \"Azonosító\", '2026-12-01' AS \"Esedékes\""
        model = ScriptedModel(
            plan(step("due", "devices due", uses=["eszkozlista"], output=True,
                      title="Esedékes eszközök")),
            sql(self.STALE),
            json.dumps({"cause": "MM-103 was calibrated again",
                        "fixes": [{"kind": "step", "name": "due", "sql": fixed}]}))
        result = office_agent.run("Mely eszközök kalibrálása esedékes 2027-01-31-ig?",
                                  self.store, "WORK PACK: eszkozlista.xlsx", TEXTS,
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)


if __name__ == "__main__":
    unittest.main()
