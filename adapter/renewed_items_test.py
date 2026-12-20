import datetime
import json
import unittest

import office_agent
import renewed_items
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

D = datetime.date

# made up: Gulyás's licence renewed under a new number, Csonka's GKI card not
SHEETS = [("Csonka Gábor", "sofor_adatlap_01.docx", [["Vezetői engedély (C+E)", "PK100037",
                                                       "2029-04-11"],
                                                      ["GKI kártya", "GKI-00911", "2027-01-20"]]),
          ("Gulyás Ferenc", "sofor_adatlap_06.docx", [["Vezetői engedély (C+E)", "PK100222",
                                                        "2027-01-08"],
                                                       ["GKI kártya", "GKI-05466", "2028-09-14"]]),
          ("Gulyás Ferenc", "Gulyas_Ferenc_megujitas.docx", [["Vezetői engedély (C+E)",
                                                              "PK907311", "2036-11-28"]])]


def load(store):
    texts = []
    for name, file, rows in SHEETS:
        path = "/d/O1/" + file
        store.load(file.split(".")[0], ["Okmány", "Szám", "Érvényes"], rows,
                   source={"file": file, "path": path,
                           "context_before": ["Név: %s" % name]})
        texts.append((path, "Gépjárművezetői adatlap\nNév: %s" % name))
    return texts


class LaterTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.texts = load(self.store)

    def later(self, columns, rows):
        return renewed_items.later(self.store, self.texts,
                                   [{"name": "Lista", "columns": columns, "rows": rows}])

    def test_a_renewal_under_a_new_number_in_any_wording(self):
        for columns, rows in (
                (["Név", "Okmány", "Szám", "Lejárat"],
                 [["Gulyás Ferenc", "Vezetői engedély (C+E)", "PK100222", "2027-01-08"],
                  ["Csonka Gábor", "GKI kártya", "GKI-00911", "2027-01-20"]]),
                (["Driver", "Document", "Expiry date"],
                 [["Gulyás Ferenc", "Driving licence (C+E)", "2027-01-08"],
                  ["Csonka Gábor", "GKI card", "2027-01-20"]])):
            [(title, column, found)] = self.later(columns, rows)
            self.assertEqual(column, columns[-1])
            self.assertEqual([(day, new, name) for _, day, new, name, _ in found],
                             [(D(2027, 1, 8), D(2036, 11, 28), "Gulyas_Ferenc_megujitas.docx")])

    def test_table_records_keep_the_holder_for_engine_repair(self):
        records = renewed_items._records(self.store, self.texts, ())
        gulyas = [record for record in records
                  if record["day"] == D(2027, 1, 8) and
                  record["path"].endswith("sofor_adatlap_06.docx")]
        self.assertEqual(gulyas[0]["values"]["holder"], "Gulyás Ferenc")

    def test_holder_comes_from_another_table_of_the_same_document(self):
        path = "/d/O1/sofor.docx"
        self.store.load("personal", ["Mező", "Érték"], [["Név", "Lukács Dénes"]],
                        source={"path": path, "file": "sofor.docx"})
        self.store.load("documents", ["Okmány", "Érvényes"],
                        [["Orvosi alkalmassági igazolás", "2027-03-28"]],
                        source={"path": path, "file": "sofor.docx"})
        records = [record for record in renewed_items._records(
            self.store, [(path, "")], ()) if record["path"] == path]
        self.assertEqual(records[0]["values"]["holder"], "Lukács Dénes")

    def test_no_claim_without_a_tie_to_the_item(self):
        # the kind alone names every licence; a date of no record ties the row to nothing
        self.assertEqual(self.later(["Okmány", "Lejárat"],
                                    [["Vezetői engedély (C+E)", "2027-01-08"],
                                     ["GKI kártya", "2027-01-20"]]), [])
        self.assertEqual(self.later(["Név", "Okmány", "Lejárat"],
                                    [["Gulyás Ferenc", "Vezetői engedély (C+E)",
                                      "2027-02-01"]]), [])
        # the same holder's other document, valid later, is no renewal of this one
        self.assertEqual(self.later(["Név", "Okmány", "Lejárat"],
                                    [["Csonka Gábor", "GKI kártya", "2027-01-20"]]), [])

    def test_real_docx_and_column_extracted_pdf_renewal(self):
        store = TableStore()
        self.addCleanup(store.close)
        sheet = (
            "## Személyes adatok\n\n"
            "|  |  |\n| --- | --- |\n| **Név** | Gulyás Attila |\n\n"
            "## Okmányok és érvényességük\n\n"
            "| **Okmány** | **Szám** | **Kiállítva** | **Érvényes** |\n"
            "| --- | --- | --- | --- |\n"
            "| Orvosi alkalmassági igazolás | 2. csoport | 2025. 01. 22. | 2027. 01. 22. |\n")
        renewal = (
            "Munkavállaló\n\nGulyás Attila\n\n"
            "Okmány\n\nOrvosi alkalmassági\nigazolás\n\n"
            "Új érvényesség\n\n2028. 12. 07.\n\n"
            "Állapot\n\nmegújítva 2026. 12. 08.\n")
        texts = [("/d/O1/gulyas.docx", sheet), ("/d/O1/renewals.pdf", renewal)]
        [(title, column, found)] = renewed_items.later(
            store, texts, [{"name": "Lista",
                            "columns": ["Név", "Okmány", "Lejárat"],
                            "rows": [["Gulyás Attila", "Orvosi alkalmassági igazolás",
                                      "2027. 01. 22."]]}])
        self.assertEqual((title, column), ("Lista", "Lejárat"))
        self.assertEqual([(old, new, name) for _, old, new, name, _ in found],
                         [(D(2027, 1, 22), D(2028, 12, 7), "renewals.pdf")])


class MissedTest(unittest.TestCase):
    WINDOW = (D(2026, 12, 15), D(2027, 3, 15), "kovetkezo 90 napban")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.texts = load(self.store)

    def missed(self, rows):
        return renewed_items.missed(
            self.store, self.texts,
            [{"name": "Lista", "columns": ["Név", "Okmány", "Lejárat"], "rows": rows}],
            self.WINDOW)

    def test_an_item_of_the_window_left_out(self):
        # Csonka's GKI card is due within the window; Gulyás's old licence was renewed
        self.assertEqual(self.missed([["Csonka Gábor", "GKI kártya", "2027-01-20"]]), [])
        [(title, gone)] = self.missed([["Gulyás Ferenc", "Vezetői engedély (C+E)",
                                        "2027-01-08"],
                                       ["Gulyás Ferenc", "GKI kártya", "2028-09-14"]])
        self.assertEqual(gone, [("sofor_adatlap_01.docx", "GKI kártya", D(2027, 1, 20))])

    def test_no_claim_on_a_list_of_other_dates_or_without_a_window(self):
        self.assertEqual(self.missed([["Valami", "x", "2027-02-02"],
                                      ["Más", "y", "2027-02-03"]]), [])
        self.assertEqual(renewed_items.missed(self.store, self.texts, [], None), [])

    def test_an_empty_list(self):
        [(title, gone)] = self.missed([])
        self.assertEqual(gone, [("sofor_adatlap_01.docx", "GKI kártya", D(2027, 1, 20))])


class AgentTest(unittest.TestCase):
    """AK14/AL8 (O1): the renewed licence in the list of documents expiring soon."""

    LIST = ("SELECT 'Gulyás Ferenc' AS nev, 'Vezetői engedély (C+E)' AS okmany, "
            "'2027-01-08' AS lejarat UNION ALL SELECT 'Csonka Gábor', 'GKI kártya', "
            "'2027-01-20'")

    def run_task(self, request):
        store = TableStore()
        self.addCleanup(store.close)
        texts = load(store)
        model = ScriptedModel(
            plan(step("list", "expiring", uses=["sofor_adatlap_01"], output=True,
                      title="Lejáró okmányok")),
            sql(self.LIST), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run(request, store, "WORK PACK", texts, model=model,
                                  lang="Hungarian", methods=False, rules=False,
                                  today=D(2026, 12, 15))
        self.assertIn("item_renewed_lejaro_okmanyok", model.calls[-1]["user"])
        return result, store

    def test_without_a_window_the_result_is_partial(self):
        result, _ = self.run_task("Kinek milyen okmánya jár le, és mikor?")
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [c for c in result["controls"]
                     if (c["wording"] or {}).get("key") == "control_item_renewed"]
        self.assertIn("2027-01-08 -> 2036-11-28", control["wording"]["items"])
        rule = task_report.phrase("control_item_renewed", "hu", **{
            k: v for k, v in control["wording"].items() if k != "key"})
        self.assertIn("legutolsó irata alapján", rule)

    def test_a_row_renewed_beyond_the_window_is_taken_out(self):
        result, store = self.run_task("Kinek jár le valamelyik okmánya a következő 90 "
                                      "napban?")
        self.assertEqual(result["status"], office_agent.DONE)
        table = store.table(result["steps"][0]["table"])
        self.assertEqual([row[0] for row in table["rows"]], ["Csonka Gábor"])
        [control] = [c for c in result["controls"]
                     if (c["wording"] or {}).get("key") == "control_item_renewed_dropped"]
        self.assertEqual(control["status"], office_agent.CHECK_PASSED)

    def test_a_failed_output_step_is_recovered_from_the_source_records(self):
        store = TableStore()
        self.addCleanup(store.close)
        texts = load(store)
        task = office_agent.Task(
            "Kinek jár le valamelyik okmánya 2027. március 15-ig", store,
            "WORK PACK", texts, lang="Hungarian", today=D(2026, 12, 15))
        steps = [{"name": "list", "title": "Lejáró okmányok", "output": True,
                  "status": office_agent.STEP_FAILED, "table": None}]
        repaired = task._mend_window_rows(steps)
        self.assertTrue(repaired)
        self.assertEqual(steps[0]["status"], office_agent.STEP_DONE)
        self.assertEqual([row[4] for row in store.table(steps[0]["table"])["rows"]],
                         ["2027-01-20"])

    def test_an_undated_output_is_replaced_with_the_source_window(self):
        store = TableStore()
        self.addCleanup(store.close)
        texts = load(store)
        wrong = store.query(
            "SELECT 'adatlap.docx' AS Dokumentum, 'TF-0102' AS Torzsszam",
            "wrong_output")
        task = office_agent.Task(
            "Kinek jár le valamelyik okmánya 2027. március 15-ig?", store,
            "WORK PACK", texts, lang="Hungarian", today=D(2026, 12, 15))
        steps = [{"name": "list", "title": "Lejáró okmányok", "output": True,
                  "status": office_agent.STEP_DONE, "table": wrong["name"]}]
        repaired = task._mend_window_rows(steps)
        self.assertTrue(repaired)
        rows = store.table(steps[0]["table"])["rows"]
        self.assertEqual(len(rows), 1)
        self.assertIn("2027-01-20", rows[0])

    def test_an_empty_window_list_is_repaired_from_complete_source_records(self):
        store = TableStore()
        self.addCleanup(store.close)
        common = (
            "Törzsszám: TF-TEST\n\n## Személyes adatok\n\n"
            "|  |  |\n| --- | --- |\n| **Név** | %s |\n\n"
            "## Okmányok és érvényességük\n\n"
            "| **Okmány** | **Szám / csoport** | **Kiállítva** | **Érvényes** |\n"
            "| --- | --- | --- | --- |\n"
            "| %s | %s | 2022. 01. 01. | %s |\n")
        items = [
            ("csonka", "Csonka Imre", "GKI-kártya", "GKI-1", "2027. 01. 14."),
            ("farkas_medical", "Farkas Zoltán", "Orvosi alkalmassági igazolás",
             "2. csoport", "2027. 02. 03."),
            ("illes", "Illés Norbert", "Vezetői engedély", "CD-1", "2027. 02. 26."),
            ("farkas_gki", "Farkas Zoltán", "GKI-kártya", "GKI-2", "2027. 03. 17."),
            ("lukacs", "Lukács Dénes", "Orvosi alkalmassági igazolás",
             "2. csoport", "2027. 03. 28."),
        ]
        texts = [
            ("/d/O1/%s.docx" % file, common % (holder, document, number, day))
            for file, holder, document, number, day in items
        ] + [
            ("/d/O1/gulyas.docx", common % (
                "Gulyás Attila", "Orvosi alkalmassági igazolás", "2. csoport",
                "2027. 01. 22.")),
            ("/d/O1/renewals.pdf",
             "Munkavállaló\n\nGulyás Attila\n\nOkmány\n\n"
             "Orvosi alkalmassági igazolás\n\nÚj érvényesség\n\n2028. 12. 07.\n\n"
             "Állapot\n\nmegújítva 2026. 12. 08.\n"),
        ]
        model = ScriptedModel(
            plan(step("list", "expiring", uses=["documents"],
                      output=True, title="Lejáró okmányok")),
            sql("SELECT '' AS nev, '' AS torzsszam, '' AS okmany, "
                "'' AS szam_csoport, '' AS kiallita, '' AS lejarat, "
                "'' AS forras WHERE 0"),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run(
            "Kinek jár le valamelyik okmánya 2027. március 31-ig? "
            "Lejárat szerint rendezve.", store, "WORK PACK", texts, model=model,
            lang="Hungarian", methods=False, rules=False, today=D(2026, 12, 15))
        table = store.table(result["steps"][0]["table"])
        fix_prompt = model.calls[-1]["user"]
        self.assertIn("item_window_missing", fix_prompt)
        for _, holder, document, _, day in items:
            self.assertIn(holder, fix_prompt)
            self.assertIn(document, fix_prompt)
            self.assertIn(day.replace(". ", "-").rstrip("."), fix_prompt)
        self.assertEqual([(row[0], row[5]) for row in table["rows"]], [
            ("Csonka Imre", "2027-01-14"),
            ("Farkas Zoltán", "2027-02-03"),
            ("Illés Norbert", "2027-02-26"),
            ("Farkas Zoltán", "2027-03-17"),
            ("Lukács Dénes", "2027-03-28"),
        ])
        self.assertNotIn("Gulyás Attila", [row[0] for row in table["rows"]])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        failed = [control for control in result["controls"]
                  if control["status"] == office_agent.CHECK_FAILED]
        self.assertTrue(any((control.get("wording") or {}).get("key") ==
                            "control_window_mended" for control in failed))


if __name__ == "__main__":
    unittest.main()
