import json
import unittest

import office_agent
import task_report
import tolerance_checks
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

# made up: a register and three certificates; MM-310 reads +23 V against ±2 V in a PDF
# (its table as text, column by column), MM-306 +0,04 mm against ±0,05 mm (within)
REGISTER = ("nyilvantartas", ["Azonosító", "Megnevezés", "Tűrés", "Jegyzőkönyv"],
            [["MM-306", "Mérőóra", "±0,05 mm", "JK-0150"],
             ["MM-310", "Multiméter", "±2 V", "JK-0355"],
             ["MM-311", "Hőmérő", "±0,5 °C", "JK-0360"]])


def pdf(device, number, tolerance, deviations):
    return ("/d/%s_%s.pdf" % (number, device),
            "Kalibrálási jegyzőkönyv\nJegyzőkönyv száma: %s\nEszköz azonosító: %s\n"
            "Megengedett eltérés (tűrés): %s\nHőmérséklet: 20 ± 1 °C\nMérési tartomány: "
            "0–600 V\nEltérés\n%s\nMegjegyzés: —" % (number, device, tolerance,
                                                    "\n".join(deviations)))


TEXTS = [pdf("MM-306", "JK-0150", "±0,05 mm", ["+0,01 mm", "+0,04 mm"]),
         pdf("MM-310", "JK-0355", "±2 V", ["0,0 V", "+0,6 V", "+23 V", "+1,2 V"])]


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load(*REGISTER, source={"file": "nyilvantartas.xlsx"})


class PointsTest(StoreCase):
    def test_a_written_deviation_beyond_the_documents_tolerance(self):
        self.assertEqual(tolerance_checks.points(self.store, TEXTS), [
            {"item": "MM-310", "file": "JK-0355_MM-310.pdf", "deviation": "+23 V",
             "tolerance": "±2 V", "count": 1}])

    def test_a_word_table_and_the_registers_tolerance(self):
        # the certificate states no tolerance and its points are a table of its own
        self.store.load("jk_0360", ["Névleges", "Mért", "Eltérés"],
                        [["0 °C", "0,2 °C", "+0,2 °C"], ["100 °C", "99,1 °C", "-0,9 °C"]],
                        source={"file": "JK-0360_MM-311.docx", "path": "/d/JK-0360_MM-311.docx"})
        texts = [("/d/JK-0360_MM-311.docx", "Eszköz azonosító: MM-311\n[Table 1]")]
        [point] = tolerance_checks.points(self.store, texts)
        self.assertEqual((point["item"], point["deviation"], point["tolerance"]),
                         ("MM-311", "-0,9 °C", "±0,5 °C"))

    def test_a_ratio_unit_in_the_register_pairs_with_the_certificate(self):
        # 55/1 (O6): the register row of an equipment reads "Nyomásmérő 0-10 bar", so its
        # unit folds to "/bar" while the certificate counts units in "bar". A leading slash
        # from the range is ignored, but a real mm/s unit stays a ratio.
        self.assertEqual(tolerance_checks._unit("/bar"), "bar")
        self.assertEqual(tolerance_checks._unit(" mm / s"), "mm/s")

    def test_tolerance_columns_pair_per_unit_and_split_header(self):
        tolerances = {"v": [(2, "±2 V"), (20, "±20 V")],
                      "bar": [(0.06, "±0,06 bar")]}
        deviations = [("v", 1, "+1 V"), ("v", 21, "+21 V"),
                      ("bar", 0.09, "+0,09 bar")]
        self.assertEqual(tolerance_checks._beyond(tolerances, deviations),
                         [("+21 V", "±20 V"), ("+0,09 bar", "±0,06 bar")])

        text = """ME-06
Pont
Névleges érték (bar)
Mért érték (bar)
Eltérés (bar) Megengedett

1
2
3
4
5

0,00
2,50
5,00
7,50
10,00

-0,03
2,47
5,04
7,59
9,96

-0,03
-0,03
+0,04
+0,09
-0,04

eltérés (±
bar)
0,06
0,06
0,06
0,06
0,06"""
        found_tolerances, found_deviations = tolerance_checks._columns(text)
        self.assertEqual(found_tolerances["bar"][-1], (0.06, "±0,06 bar"))
        self.assertEqual(tolerance_checks._beyond(found_tolerances, found_deviations),
                         [("+0,09 bar", "±0,06 bar")])

    def test_a_superseded_certificate_and_one_naming_more_devices_are_left_out(self):
        self.assertEqual(tolerance_checks.points(self.store, TEXTS,
                                                 earlier={"/d/JK-0355_MM-310.pdf"}), [])
        both = [("/d/osszesito.pdf", "MM-306, MM-310\nTűrés: ±2 V\nEltérés: +23 V")]
        self.assertEqual(tolerance_checks.points(self.store, both), [])

    def test_missing_and_asked(self):
        found = tolerance_checks.points(self.store, TEXTS)
        named = [{"name": "Lista", "rows": [["MM 310", "tűrésen kívül"]]}]
        self.assertEqual(tolerance_checks.missing(found, named), [])
        self.assertEqual(tolerance_checks.incomplete(found, named), [found[0]])
        passed = [{"name": "Lista",
                   "rows": [["MM-310", "+23 V", "±2 V", "MEGFELELT"]]}]
        self.assertEqual(tolerance_checks.false_pass(found, passed), [found[0]])
        self.assertEqual(len(tolerance_checks.missing(found, [{"name": "L", "rows": []}])), 1)
        self.assertTrue(tolerance_checks.asked("Melyik eszköznél van tűrésen kívüli pont?"))
        self.assertTrue(tolerance_checks.asked("Which device is out of tolerance?"))
        self.assertFalse(tolerance_checks.asked("List the features of the devices."))

    def test_a_passing_verdict_is_mended_from_the_point_values(self):
        result = self.store.query(
            "SELECT 'MM-310' AS eszkoz, '+23 V' AS elteres, '±2 V' AS tures, "
            "'MEGFELELT' AS eredmeny", "oot")
        task = office_agent.Task(
            "Melyik eszköz van tűrésen kívül?", self.store, "WORK PACK", TEXTS,
            lang="Hungarian")
        steps = [{"name": "oot", "output": True, "title": "Tűrésen kívül",
                  "status": office_agent.STEP_DONE, "table": result["name"]}]
        self.assertEqual(task._mend_tolerance_status(steps)[0]["item"], "MM-310")
        self.assertEqual(self.store.table(result["name"])["rows"][0][-1],
                         "NEM FELELT MEG")


class AgentTest(StoreCase):
    """AL4 (.69): the device out of tolerance left out of a "done" result."""

    def test_the_result_without_it_is_partial(self):
        model = ScriptedModel(
            plan(step("out", "devices out of tolerance", uses=["nyilvantartas"], output=True,
                      title="Tűrésen kívüli eszközök")),
            sql("SELECT 'MM-306' AS \"Eszköz\", '+0,04 mm' AS \"Eltérés\""),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Melyik eszköz jegyzőkönyvében van tűrésen kívüli mérési "
                                  "pont? Készíts listát.", self.store,
                                  "WORK PACK: nyilvantartas.xlsx", TEXTS, model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertIn("- MM-310 (JK-0355_MM-310.pdf): +23 V against ±2 V",
                      model.calls[0]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [control for control in result["controls"]
                     if (control["wording"] or {}).get("key") == "control_tolerance_missing"]
        rule = task_report.phrase("control_tolerance_missing", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("kimaradt: MM-310: +23 V against ±2 V", rule)


class DeterministicResultTest(StoreCase):
    def test_exception_list_is_mended_even_when_overview_names_the_item(self):
        for overview_first in (False, True):
            with self.subTest(overview_first=overview_first):
                store = TableStore()
                self.addCleanup(store.close)
                store.load(*REGISTER, source={"file": "register.xlsx"})
                details = (step("exceptions", "find exceptions", uses=["nyilvantartas"],
                                output=True, title="Measurements outside tolerance"),
                           sql('SELECT NULL AS "Instrument ID", '
                               'NULL AS "Out-of-Tolerance Deviation", '
                               'NULL AS "Allowed Tolerance", NULL AS "Certificate" WHERE 0'))
                overview = (step("overview", "show register", uses=["nyilvantartas"],
                                 output=True, title="Instrument status"),
                            sql('SELECT azonosito AS "Instrument ID", '
                                '\'No\' AS "Out of Tolerance", \'No\' AS "Due" FROM nyilvantartas'))
                first, second = (overview, details) if overview_first else (details, overview)
                review = json.dumps({"cause": "no SQL correction", "fixes": []})
                replies = [reply for spec, reply in (first, second)
                           for _ in range(2 if spec["name"] == "exceptions" else 1)]
                model = ScriptedModel(plan(first[0], second[0]), *replies, review)
                result = office_agent.run(
                    "Which instruments are out of tolerance?", store, "WORK PACK", TEXTS,
                    model=model, lang="English", methods=False, rules=False)
                report = task_report.describe(result, store=store, texts=TEXTS)
                tables = {table["name"]: table["rows"] for table in report["tables"]}
                self.assertEqual(report["status"], office_agent.PARTIAL)
                self.assertEqual(tables["Measurements outside tolerance"], [
                    ["MM-310", "+23 V", "±2 V", "JK-0355_MM-310.pdf"]])
                self.assertEqual(tables["Instrument status"], [
                    ["MM-306", "No", "No"], ["MM-310", "Yes", "No"],
                    ["MM-311", "No", "No"]])

    def test_dedicated_table_is_checked_even_if_other_rows_have_the_measurements(self):
        empty = sql('SELECT NULL AS "Instrument ID", NULL AS "Deviation", '
                    'NULL AS "Tolerance" WHERE 0')
        model = ScriptedModel(
            plan(step("exceptions", "find exceptions", uses=["nyilvantartas"], output=True,
                      title="Measurements outside tolerance"),
                 step("overview", "show register", uses=["nyilvantartas"], output=True,
                      title="Instrument status")),
            empty, empty,
            sql('SELECT \'MM-310\' AS "Instrument ID", \'+23 V\' AS "Deviation", '
                '\'±2 V\' AS "Tolerance", \'Yes\' AS "Out of Tolerance"'),
            json.dumps({"cause": "no SQL correction", "fixes": []}))
        result = office_agent.run(
            "Which measurements are out of tolerance?", self.store, "WORK PACK", TEXTS,
            model=model, lang="English", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        tables = {table["name"]: table["rows"] for table in result["tables"]}
        self.assertEqual(tables["Measurements outside tolerance"], [["MM-310", "+23 V", "±2 V"]])
        self.assertEqual(tables["Instrument status"], [["MM-310", "+23 V", "±2 V", "Yes"]])

    def test_mend_sparse_exception_list_without_adding_rows_to_due_overview(self):
        texts = TEXTS + [pdf("MM-311", "JK-0360", "±0.5 °C", ["-0.9 °C"])]
        model = ScriptedModel(
            plan(step("exceptions", "find exceptions", uses=["nyilvantartas"],
                      output=True, title="Tűrésen kívüli eltérésű eszközök"),
                 step("overview", "show due instruments", uses=["nyilvantartas"],
                      output=True, title="Lejáró kalibrációk tűrésen kívüli jelöléssel")),
            sql('''SELECT 'MM-310' AS "Eszköz azonosító", 'NEM FELELT MEG' AS "Eredmény",
                   'JK-0355_MM-310.pdf' AS "Tanúsítvány forrása"'''),
            sql('''SELECT azonosito AS "Eszköz ID", 'MEGFELELT' AS "Tanúsítványi eredmény"
                   FROM nyilvantartas WHERE azonosito = 'MM-306' '''),
            json.dumps({"cause": "no SQL correction", "fixes": []}))
        result = office_agent.run("Melyik eszköz van tűrésen kívül?",
                                  self.store, "WORK PACK", texts, model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        details, overview = result["tables"]
        self.assertEqual(details["columns"][-1], "Mért eltérés")
        self.assertEqual(details["rows"], [
            ["MM-310", "NEM FELELT MEG", "JK-0355_MM-310.pdf", "+23 V / ±2 V"],
            ["MM-311", "NEM FELELT MEG", "JK-0360_MM-311.pdf", "-0.9 °C / ±0.5 °C"]])
        self.assertEqual(overview["rows"], [["MM-306", "MEGFELELT"]])
        self.assertIn("item_tolerance_mended", [c["name"] for c in result["controls"]])

    def test_combined_overview_separates_exception_question_and_deviation(self):
        model = ScriptedModel(
            plan(step("overview", "show due calibration and exceptions", uses=["nyilvantartas"],
                      output=True, title="Lejáró kalibrációk tűrésen kívüli jelöléssel")),
            sql('''SELECT azonosito AS "Eszköz ID", 'Nem' AS "Tűrésen kívüli eltérés?",
                   NULL AS "Tűrésen kívüli eltérés leírása"
                   FROM nyilvantartas WHERE azonosito = 'MM-306' '''),
            json.dumps({"cause": "no SQL correction", "fixes": []}))
        result = office_agent.run("Melyik eszköz van tűrésen kívül?", self.store, "WORK PACK",
                                  TEXTS, model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["tables"][0]["rows"], [
            ["MM-306", "Nem", None], ["MM-310", "Igen", "+23 V / ±2 V"]])

    def test_combined_overview_uses_boolean_values_and_distinguishes_certificate_verdict(self):
        model = ScriptedModel(
            plan(step("overview", "show due calibration and exceptions", uses=["nyilvantartas"],
                      output=True, title="Kalibrálási esedékesség és eltérés áttekintése")),
            sql('''SELECT azonosito AS "Eszköz ID", 'MEGFELELT' AS Tanusitvany_eredmenye,
                   'Nem' AS Turesen_kivuli_elteres, NULL AS Elteres_ertek,
                   NULL AS Megengedett_eltures
                   FROM nyilvantartas WHERE azonosito = 'MM-306' '''),
            json.dumps({"cause": "no SQL correction", "fixes": []}))
        result = office_agent.run("Melyik eszköz van tűrésen kívül?", self.store, "WORK PACK",
                                  TEXTS, model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["tables"][0]["rows"], [
            ["MM-306", "MEGFELELT", "Nem", None, None],
            ["MM-310", "NEM FELELT MEG", "Igen", "+23 V", "±2 V"]])

    def test_blank_verdict_is_corrected_even_when_both_figures_are_present(self):
        model = ScriptedModel(
            plan(step("exceptions", "find exceptions", uses=["nyilvantartas"],
                      output=True, title="Measurements outside tolerance")),
            sql('''SELECT 'MM-310' AS "Instrument ID", '+23 V' AS "Deviation",
                   '±2 V' AS "Tolerance", NULL AS "Calibration Result"
                   UNION ALL SELECT 'MM-306', '+0.04 mm', '±0.05 mm', NULL'''),
            json.dumps({"cause": "no SQL correction", "fixes": []}))
        result = office_agent.run("Which instruments are out of tolerance?",
                                  self.store, "WORK PACK", TEXTS, model=model,
                                  lang="English", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual([row[-1] for row in result["tables"][0]["rows"]], ["FAILED", None])
        self.assertIn("item_tolerance_mended", [c["name"] for c in result["controls"]])

    def test_an_empty_tolerance_table_is_rebuilt_from_measured_values(self):
        model = ScriptedModel(
            plan(step("out", "devices out of tolerance", uses=["nyilvantartas"],
                      output=True, title="Turesen kivuli eszkozok")),
            sql("SELECT NULL AS Eszkoz, NULL AS Elteres, NULL AS Tures, "
                "NULL AS Tanusitvany, NULL AS Eredmeny WHERE 0"),
            json.dumps({"cause": "the engine table was empty", "fixes": []}))
        result = office_agent.run(
            "Melyik eszkoz van turesen kivul?", self.store, "WORK PACK", TEXTS,
            model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [table] = [table for table in result["tables"]
                   if table["name"] == "Turesen kivuli eszkozok"]
        self.assertEqual(table["rows"], [[
            "MM-310", "+23 V", "\u00b12 V", "JK-0355_MM-310.pdf", "NEM FELELT MEG"]])
        self.assertTrue(any(control["name"] == "item_tolerance_mended"
                            for control in result["controls"]))

if __name__ == "__main__":
    unittest.main()
