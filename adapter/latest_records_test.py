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

    def test_another_form_of_the_id_and_a_reference_standard_beside_it(self):
        # AL4 (.69): the renewal writes the register's MM-103 as "MM 103" and names the
        # laboratory's reference standard of the same kind
        texts = TEXTS[:2] + [("/d/KT-2026-0133.pdf",
                              "Eszköz azonosító: MM 103\nEtalon: MM-900\n"
                              "Kalibrálás dátuma: 2026. június 20.\n"
                              "Következő kalibrálás esedékes: 2027. június 20.")]
        found = latest_records.histories(self.store, texts)
        self.assertEqual(found["MM-103"]["current"]["source"], "/d/KT-2026-0133.pdf")
        self.assertNotIn("MM-900", found)

    def test_every_certificate_in_one_document(self):
        texts = [("/d/tanusitvanyok.pdf", "\n".join(text for _, text in TEXTS))]
        found = latest_records.histories(self.store, texts)
        self.assertEqual(list(found), ["MM-103"])
        self.assertEqual(found["MM-103"]["current"]["source"],
                         "/d/tanusitvanyok.pdf, section 3")
        self.assertEqual(found["MM-103"]["current"]["labels"][
            ("kovetkezo kalibralas esedekes", 0)], D(2027, 6, 20))

    def test_the_task_table_rows(self):
        found = latest_records.histories(self.store, TEXTS)
        self.assertEqual(latest_records.rows(found), [
            ["MM-103", "KT-2026-0133.docx", "Kalibrálás dátuma", "2026-06-20", 1],
            ["MM-103", "KT-2026-0133.docx", "Következő kalibrálás esedékes", "2027-06-20", 1],
            ["MM-103", "KT-2025-0107.docx", "Kalibrálás dátuma", "2025-01-15", 0],
            ["MM-103", "KT-2025-0107.docx", "Következő kalibrálás esedékes", "2026-01-15", 0]])


class SupersededTest(StoreCase):
    """AL4 (.69): a renewed device listed as due, its row with no date."""

    def setUp(self):
        super().setUp()
        self.found = latest_records.histories(self.store, TEXTS)

    def check(self, output, horizon=D(2027, 1, 31)):
        return latest_records.superseded(self.found, [output], horizon)

    def test_an_undated_due_row(self):
        output = {"name": "Lista", "columns": ["Eszköz", "Állapot"],
                  "rows": [["MM-102", "esedékes"], ["MM 103", "lejárt"]]}
        [(title, wrong)] = self.check(output)
        self.assertEqual(wrong, [("MM-103", "lejárt", "/d/KT-2026-0133.docx",
                                  "Következő kalibrálás esedékes", D(2027, 6, 20))])

    def test_a_list_of_due_items_and_yes_under_a_header_asking_it(self):
        listed = {"name": "Due devices", "columns": ["Device"], "rows": [["MM-103"]]}
        self.assertEqual(len(self.check(listed)), 1)
        asked = {"name": "Devices", "columns": ["Device", "Due?"],
                 "rows": [["MM-102", "yes"], ["MM-103", "yes"]]}
        self.assertEqual(self.check(asked)[0][1][0][0], "MM-103")

    def test_a_valid_row_a_history_and_a_later_horizon_pass(self):
        valid = {"name": "Állapot", "columns": ["Eszköz", "Állapot"],
                 "rows": [["MM-103", "érvényes"], ["MM-102", "nem esedékes"]]}
        history = {"name": "Napló", "columns": ["Eszköz", "Állapot"],
                   "rows": [["MM-103", "lejárt"], ["MM-103", "érvényes"]]}
        explained = {"name": "Lista", "columns": ["Eszköz", "Megjegyzés"],
                     "rows": [["MM-103", "a 2025-ös kalibrálás lejárt, 2026-ban "
                                         "újrakalibrálva, érvényes"]]}
        self.assertEqual(self.check(valid) + self.check(history) + self.check(explained), [])
        due = {"name": "Lista", "columns": ["Eszköz", "Állapot"], "rows": [["MM-103", "due"]]}
        self.assertEqual(self.check(due, horizon=D(2027, 7, 1)), [])
    def test_a_renewed_item_with_no_next_due_in_the_certificate(self):
        # 55/1 (O6): the renewed certificate holds only its calibration date, the
        # register's row the two dates; the certificate supersedes the register's row.
        store = TableStore()
        self.addCleanup(store.close)
        store.load("eskozlista2", ["Eszkoz azonosito", "Utolso kalibralas",
                                   "Kovetkezo esedekes"],
                   [["ME-04", "2026. 01. 20.", "2027. 01. 20."],
                    ["ME-05", "2026. 02. 01.", "2027. 02. 01."]],
                   source={"file": "eskozlista2.xlsx"})
        texts = [("/d/KT-2026-9001.pdf", "Eszkoz azonosito: ME04\n"
                                          "Kalibralas datuma: 2026. 12. 02.")]
        found = latest_records.histories(store, texts)
        self.assertEqual(sorted(found), ["ME-04"])
        self.assertEqual(found["ME-04"]["current"]["source"], "/d/KT-2026-9001.pdf")
        self.assertEqual([r["source"] for r in found["ME-04"]["earlier"]],
                         ["eskozlista2, row 1"])

    def test_an_older_certificate_does_not_supersede_a_newer_register_row(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("eskozlista2", ["Eszkoz azonosito", "Utolso kalibralas",
                                   "Kovetkezo esedekes"],
                   [["ME-04", "2026. 01. 20.", "2027. 01. 20."]],
                   source={"file": "eskozlista2.xlsx"})
        texts = [("/d/KT-2025-0107.pdf", "Eszkoz azonosito: ME04\n"
                                         "Kalibralas datuma: 2025. 12. 02.")]
        self.assertEqual(latest_records.histories(store, texts), {})

    def test_due_rows_missing_from_the_output_are_found(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("eskozlista", ["Eszkoz", "Utolso kalibralas", "Kovetkezo esedekes"],
                   [["ME-01", "2026. 02. 10.", "2027. 02. 10."],
                    ["ME-03", "2026. 02. 14.", "2027. 02. 14."],
                    ["ME-04", "2026. 01. 20.", "2027. 01. 20."],
                    ["ME-05", "2026. 03. 03.", "2027. 03. 03."]],
                   source={"file": "eskozlista.xlsx"})
        texts = [("/d/ME04.pdf", "Eszkoz: ME-04\nKalibralas datuma: 2026. 12. 02.")]
        found = latest_records.histories(store, texts)
        outputs = [{"name": "Esedékes", "columns": ["Eszkoz", "Kovetkezo esedekes"],
                    "rows": [["ME-01", "2027-02-10"],
                             ["ME-03", "2027-08-14"]]}]
        span = (D(2026, 12, 17), D(2027, 2, 28), "cutoff")
        self.assertEqual(latest_records.missing_due(store, found, outputs, span),
                         [("Esedékes", [("ME-03", D(2027, 2, 14))])])
        self.assertEqual(latest_records.missing_due(
            store, found,
            [{"name": "Összegzés", "columns": ["Eszkoz"],
              "rows": [["ME-01"]]}], span),
            [("Összegzés", [("ME-01", D(2027, 2, 10)),
                            ("ME-03", D(2027, 2, 14))])])
        self.assertEqual(latest_records.missing_due(
            store, found,
            [{"name": "Esedékes", "columns": ["Eszkoz", "Kovetkezo esedekes"],
              "rows": []}], span),
            [("Esedékes", [("ME-01", D(2027, 2, 10)),
                           ("ME-03", D(2027, 2, 14))])])
        complete = {"name": "\u00c1llapot", "columns": ["Eszkoz", "Kovetkezo esedekes"],
                    "rows": [["ME-01", "2027-02-10"], ["ME-03", "2027-02-14"]]}
        self.assertEqual(latest_records.missing_due(
            store, found, [complete, {"name": "Esed\u00e9kes",
                                      "columns": ["Eszkoz", "Kovetkezo esedekes"],
                                      "rows": []}], span),
            [("Esed\u00e9kes", [("ME-01", D(2027, 2, 10)),
                            ("ME-03", D(2027, 2, 14))])])
        self.assertTrue(latest_records.due_requested("Which devices are due by February?"))
        self.assertTrue(latest_records.due_requested(
            "Melyik mérőeszköz kalibrálása jár le februárig?"))
        self.assertFalse(latest_records.due_requested("List the device names."))
        stale = [{"name": "Attekintes",
                  "columns": ["Eszkoz", "Kovetkezo esedekes",
                              "Lejar az idoszakban?"],
                  "rows": [["ME-04", "2027-01-20", "Igen"]]}]
        self.assertEqual(latest_records.stale_due(
            store, found, stale, span), [("Attekintes", ["ME-04"])])

    def test_a_calibration_without_a_next_due_uses_the_register_interval(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("eszkozlista", ["Eszkoz ID", "Utolso kalibralas",
                                   "Intervallum (honap)", "Kovetkezo esedekesseg"],
                   [["ME-04", "2026-01-20", 12, "2027-01-20"],
                    ["ME-09", "2026-08-25", 6, "2027-02-25"]],
                   source={"file": "eszkozlista.xlsx"})
        texts = [("/d/KT-2026-0918.pdf",
                  "Eszkoz azonosito: ME-04\nKalibralas datuma: 2026. 12. 02.")]
        found = latest_records.histories(store, texts)
        self.assertEqual(latest_records._effective_last(found["ME-04"])[1],
                         D(2027, 12, 2))
        output = {"name": "Esedekes eszkozok",
                  "columns": ["Eszkoz", "Kovetkezo esedekesseg"],
                  "rows": [["ME-04", "2027-01-20"], ["ME-09", "2027-02-25"]]}
        self.assertEqual(latest_records.stale_due(
            store, found, [output], (D(2026, 12, 17), D(2027, 2, 28), "cutoff")),
            [("Esedekes eszkozok", ["ME-04"])])
        self.assertTrue(any(row[0] == "ME-04" and row[3] == "2027-12-02"
                            for row in latest_records.rows(found)))
        current = {"name": "Lejaro 2027-ig", "columns": ["Eszkoz", "Datum"],
                   "rows": [["ME-04", "2026-12-02"]]}
        self.assertEqual(latest_records.stale_due(
            store, found, [current], (D(2026, 12, 17), D(2027, 2, 28), "cutoff")),
            [("Lejaro 2027-ig", ["ME-04"])])

    def test_due_dates_are_mended_from_the_source(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("eskozlista", ["Eszkoz", "Kovetkezo esedekes"],
                   [["ME-01", "2027. 02. 10."], ["ME-03", "2027. 02. 14."]],
                   source={"file": "eskozlista.xlsx"})
        result = store.query(
            "SELECT 'ME-01' AS eszkoz, '2027-02-10' AS kovetkezo_esedekes, "
            "'Igen' AS idoszakon_belul, 'x' AS szines_jelzes WHERE 0", "due")
        task = office_agent.Task(
            "Melyik eszköz esedékes 2027. február 28-ig?", store, "WORK PACK",
            today=D(2026, 12, 17), lang="Hungarian")
        steps = [{"name": "due", "output": True, "title": "Esedékes",
                  "status": office_agent.STEP_DONE, "table": result["name"]}]
        self.assertEqual(task._mend_due(steps),
                         [("ME-01", D(2027, 2, 10)), ("ME-03", D(2027, 2, 14))])
        self.assertEqual(store.table(result["name"])["rows"], [
            ["ME-01", "2027-02-10", "Igen", None],
            ["ME-03", "2027-02-14", "Igen", None]])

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

    def test_the_reviewer_completes_due_rows_before_the_engine_mends_them(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("eszkozlista", ["Eszkoz", "Kovetkezo esedekes"],
                   [["ME-01", "2027. 02. 10."], ["ME-03", "2027. 02. 14."]],
                   source={"file": "eszkozlista.xlsx"})
        initial = ("SELECT 'ME-01' AS \"Eszköz\", '2027-02-10' AS "
                   "\"Következő esedékesség\"")
        fixed = (initial + " UNION ALL SELECT 'ME-03', '2027-02-14'")
        model = ScriptedModel(
            plan(step("due", "devices due", uses=["eszkozlista"], output=True,
                      title="Esedékes eszközök")),
            sql(initial),
            json.dumps({"cause": "ME-03 was omitted",
                        "fixes": [{"kind": "step", "name": "due", "sql": fixed}]}))
        result = office_agent.run(
            "Mely eszközök kalibrálása esedékes 2027. február 28-ig?",
            store, "WORK PACK: eszkozlista.xlsx", [], model=model, lang="Hungarian",
            methods=False, rules=False, today=D(2026, 12, 17))
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertFalse(any(
            (control.get("wording") or {}).get("key") == "control_due_mended"
            for control in result["controls"]))

    def test_an_undated_due_row_of_a_renewed_device_is_partial(self):
        # AL4 (.69): the register the step reads was not updated after the renewal, which
        # only a document holds; the engine's table of the records is in every prompt
        model = ScriptedModel(
            plan(step("due", "devices due", uses=["eszkozlista"], output=True,
                      title="Esedékes eszközök")),
            sql("SELECT 'MM-103' AS \"Eszköz\", 'esedékes' AS \"Állapot\""),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Mely eszközök kalibrálása esedékes 2027-01-31-ig?",
                                  self.store, "WORK PACK: eszkozlista.xlsx", TEXTS,
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertIn("ITEM RECORDS", model.calls[0]["user"])
        self.assertIn("'KT-2026-0133.docx', 'Következő kalibrálás esedékes', '2027-06-20', 1",
                      model.calls[0]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [control for control in result["controls"]
                     if (control["wording"] or {}).get("key") == "control_item_superseded"]
        self.assertIn("MM-103: esedékes, though KT-2026-0133.docx runs until 2027-06-20",
                      control["wording"]["items"])
        rule = task_report.phrase("control_item_superseded", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("még érvényes tétel", rule)


if __name__ == "__main__":
    unittest.main()
