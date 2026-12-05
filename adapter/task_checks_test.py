"""Tests of task_checks.py (R-K6) and of the office agent's content checks, with a
scripted model."""
import datetime
import json
import unittest

import office_agent
import task_checks
import task_report
from tablestore import TableStore


def plan(*steps, **extra):
    body = {"summary": "", "assumptions": [], "parameters": [], "questions": [],
            "steps": list(steps), "controls": [], "not_covered": []}
    body.update(extra)
    return json.dumps(body)


def step(name, task="", uses=None, output=False, title=None):
    return {"name": name, "task": task or name, "uses": uses or [], "output": output,
            "title": title}


def sql(query):
    return json.dumps({"sql": query})


def report_text(report):
    """The report's control lines and stop reason as the panel and the DOCX show them."""
    lines = ["%s: %s" % (control["rule"], task_report._control_state(control, report["lang"]))
             for control in report["controls"]]
    return "\n".join(lines + [report.get("stop_line") or ""])


class ScriptedModel:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None, **kwargs):
        self.calls.append({"system": system, "user": user})
        if not self.replies:
            raise OSError("no reply scripted")
        return self.replies.pop(0)


COMPLAINTS = ["Panasz", "Sorozatszám", "Hibakód", "Beérkezés"]
COMPLAINT_ROWS = [["PN-1", "S-1", "HK-01", "2026-11-10"],
                  ["PN-2", "S-2", "HK-02", "2026-11-11"],
                  ["PN-3", "S-3", None, "2026-11-12"],
                  ["PN-4", "S-4", "", "2026-11-13"]]
CODES = ["Kód", "Megnevezés"]
CODE_ROWS = [["HK-01", "Szivárgás"], ["HK-02", "Zaj"]]

LIST = ("SELECT panasz, sorozatszam, hibakod, beerkezes FROM panaszok")
CODE_CONTROL = ("SELECT panasz FROM lista WHERE hibakod NOT IN (SELECT kod FROM kodok)")
NULL_AWARE = ("SELECT panasz FROM lista WHERE hibakod IS NULL OR hibakod = '' "
              "OR hibakod NOT IN (SELECT kod FROM kodok)")
CONTROL = {"name": "kod_szotarban", "rule": "Minden sor hibakódja szerepel a szótárban.",
           "uses": ["lista", "kodok"]}


class Case(unittest.TestCase):
    request = "Kapcsold a panaszokat a hibakódokhoz."

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("panaszok", COMPLAINTS, COMPLAINT_ROWS, source={"file": "panasz.xlsx"})
        self.store.load("kodok", CODES, CODE_ROWS, source={"file": "kodok.xlsx"})

    def run_task(self, model, request=None):
        return office_agent.run(request or self.request, self.store, "WORK PACK", (),
                                model=model, lang="Hungarian", methods=False, rules=False)


class ControlTest(Case):
    def test_a_control_passing_on_rows_it_never_tested_fails_on_them(self):
        """E09: 'every row's code is in the dictionary' passed while two rows had no
        code; SQL compares NULL to nothing."""
        model = ScriptedModel(
            plan(step("lista", output=True, title="Panaszok"), controls=[CONTROL]),
            sql(LIST), json.dumps({"controls": [{"name": "kod_szotarban", "sql": CODE_CONTROL}]}),
            json.dumps({"cause": "?", "fixes": []}), json.dumps({"cause": "?", "fixes": []}))
        result = self.run_task(model)
        control = result["controls"][0]
        self.assertEqual(control["status"], office_agent.CHECK_FAILED)
        self.assertEqual(control["rows"], 2)
        self.assertEqual(control["unchecked"], {"table": "lista", "columns": ["Hibakód"],
                                                "rows": 2, "of": 4})
        self.assertEqual([row[0] for row in control["sample"]["rows"]], ["PN-3", "PN-4"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "check_failed")
        # the reviewer is told why the passed query failed
        self.assertIn("never tested 2 of the 4 rows of lista", model.calls[3]["user"])

    def test_a_control_testing_the_empty_values_itself_passes_or_fails_by_its_query(self):
        rows = [row for row in COMPLAINT_ROWS if row[2]]
        self.store.close()
        self.store = TableStore()
        self.store.load("panaszok", COMPLAINTS, rows, source={"file": "panasz.xlsx"})
        self.store.load("kodok", CODES, CODE_ROWS, source={"file": "kodok.xlsx"})
        model = ScriptedModel(
            plan(step("lista", output=True, title="Panaszok"), controls=[CONTROL]),
            sql(LIST), json.dumps({"controls": [{"name": "kod_szotarban", "sql": NULL_AWARE}]}))
        result = self.run_task(model)
        self.assertEqual(result["controls"][0]["status"], office_agent.CHECK_PASSED)
        self.assertEqual(result["status"], office_agent.DONE)

    def test_an_empty_column_the_rule_does_not_name_is_not_its_business(self):
        control = dict(CONTROL, rule="Minden panasz szerepel a listában.")
        query = "SELECT panasz FROM panaszok WHERE panasz NOT IN (SELECT panasz FROM lista)"
        model = ScriptedModel(
            plan(step("lista", output=True, title="Panaszok"), controls=[control]),
            sql(LIST), json.dumps({"controls": [{"name": "kod_szotarban", "sql": query}]}))
        result = self.run_task(model)
        self.assertEqual(result["controls"][0]["status"], office_agent.CHECK_PASSED)

    def test_a_control_reading_nothing_of_the_result_is_not_checked(self):
        """E41: a control that 'passed' without testing a row of the result."""
        for query, why in (("SELECT 1 WHERE 1 = 0", "reads no table of the result"),
                           ("SELECT kod FROM kodok WHERE kod IS NULL",
                            "reads no table of the result"),
                           ("SELECT panasz FROM ures WHERE hibakod IS NULL", "have no rows")):
            with self.subTest(query=query):
                self.setUp()
                model = ScriptedModel(
                    plan(step("lista", output=True, title="Panaszok"),
                         step("ures", "nothing", uses=["lista"]),
                         controls=[dict(CONTROL, rule="A lista rendben van.")]),
                    sql(LIST), sql("SELECT panasz, hibakod FROM lista WHERE 0"),
                    sql("SELECT panasz, hibakod FROM lista WHERE 0"),
                    json.dumps({"controls": [{"name": "kod_szotarban", "sql": query}]}))
                result = self.run_task(model)
                control = result["controls"][0]
                self.assertEqual(control["status"], office_agent.CHECK_VACUOUS)
                self.assertIn(why, control["error"])
                # its only control tested nothing: the result is not verified
                self.assertEqual(result["status"], office_agent.PARTIAL)
                self.assertEqual(result["error"]["code"], "unverified")
                report = task_report.describe(result, None, lang="hu")
                text = report_text(report)
                self.assertIn("nem ellenőrzött: a lekérdezése az eredmény egyetlen sorát sem "
                              "vizsgálta", text)
                self.assertIn("nincs teljesen ellenőrizve", text)

    def test_a_vacuous_control_beside_a_passed_one_leaves_the_result_done(self):
        other = {"name": "minden_panasz", "rule": "Minden panasz szerepel a listában.",
                 "uses": ["lista", "panaszok"]}
        model = ScriptedModel(
            plan(step("lista", output=True, title="Panaszok"),
                 controls=[dict(CONTROL, rule="A lista rendben van."), other]),
            sql(LIST), json.dumps({"controls": [
                {"name": "kod_szotarban", "sql": "SELECT 1 WHERE 1 = 0"},
                {"name": "minden_panasz", "sql": "SELECT panasz FROM panaszok WHERE panasz "
                                                 "NOT IN (SELECT panasz FROM lista)"}]}))
        result = self.run_task(model)
        self.assertEqual([c["status"] for c in result["controls"]], ["vacuous", "passed"])
        self.assertEqual(result["status"], office_agent.DONE)

    def test_a_control_the_engine_could_not_run_leaves_the_result_unverified(self):
        """Done means the plan's controls passed; one never run proves nothing."""
        other = {"name": "minden_panasz", "rule": "Minden panasz szerepel a listában.",
                 "uses": ["lista", "panaszok"]}
        broken = json.dumps({"controls": [
            {"name": "kod_szotarban", "sql": "SELECT nincs FROM lista"},
            {"name": "minden_panasz", "sql": "SELECT panasz FROM panaszok WHERE panasz "
                                             "NOT IN (SELECT panasz FROM lista)"}]})
        model = ScriptedModel(
            plan(step("lista", output=True, title="Panaszok"),
                 controls=[dict(CONTROL, rule="A lista rendben van."), other]),
            sql(LIST), broken, broken)
        result = self.run_task(model)
        self.assertEqual([c["status"] for c in result["controls"]], ["error", "passed"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "unverified")


class PeriodTest(unittest.TestCase):
    def test_the_periods_a_request_names(self):
        cases = {
            "Heti veszteségrangsor a 46. hétre (2026)": [("week", 2026, 46)],
            "Weekly loss ranking for 2026-W46": [("week", 2026, 46)],
            "Rangfolge für KW 46": [("week", None, 46)],
            "Bontsd a 2026-09 → 2026-10 közötti változást": [("month", 2026, 9),
                                                              ("month", 2026, 10)],
            "A 2026. októberi számlák": [("month", 2026, 10)],
            "Számlák, október 2026": [("month", 2026, 10)],
            "A 2026. október számlái": [("month", 2026, 10)],
            "Rendeld a Q3 bizonyítékot (ref. 2026-11-25)": [("quarter", None, 3)],
            "2026 3. negyedév": [("quarter", 2026, 3)],
            # a reference date, a deadline, an amount in watts, questions Q1-Q7: no period
            "Szerepkörönként (ref. 2026-12-01, 60 napos előretekintés)": [],
            "Ajánlat 2027-01-15-ig, max. 450 W 24 órában": [],
            "Válaszold meg a Q1-Q7 kérdéseket": [],
            "Q1, Q2 és Q5 válasza": [],
        }
        for request, periods in cases.items():
            with self.subTest(request=request):
                self.assertEqual(task_checks.requested_periods(request), periods)

    def store(self, header, rows):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("termeles", header, rows, source={"file": "napi.csv"})
        return store

    def test_another_period_than_the_one_asked_for_is_found(self):
        """E22: the week 46 was asked for, the files held 2026-12-01 (week 49)."""
        store = self.store(["Dátum", "Gép", "Perc"], [["2026-12-01", "CNC-01", 30],
                                                       ["2026-12-01", "CNC-02", 45]])
        gap = task_checks.period_gap(store, "Heti veszteségrangsor a 2026-W46 hétre")
        self.assertEqual(gap["missing"], ["2026-W46"])
        self.assertEqual(gap["found"], ("2026-12-01", "2026-12-01"))
        self.assertIsNone(task_checks.period_gap(store, "Heti rangsor a 49. hétre"))
        self.assertIsNone(task_checks.period_gap(store, "Heti veszteségrangsor"))

    def test_months_weeks_and_quarters_in_text_columns(self):
        store = self.store(["Hónap", "Hét", "Összeg"], [["2026-09", 45, 1], ["2026-10", 46, 2]])
        self.assertIsNone(task_checks.period_gap(store, "2026-09 → 2026-10 változás"))
        self.assertEqual(task_checks.period_gap(store, "2026-11 változás")["missing"],
                         ["2026-11"])
        self.assertIsNone(task_checks.period_gap(store, "A 46. hét rangsora"))
        self.assertIsNone(task_checks.period_gap(store, "Q3 és Q4 bizonyíték"))
        self.assertEqual(task_checks.period_gap(store, "2026 Q1")["missing"], ["2026-Q1"])

    def test_tables_without_dates_are_not_judged(self):
        store = self.store(["Gép", "Perc"], [["CNC-01", 30]])
        self.assertIsNone(task_checks.period_gap(store, "A 46. hét rangsora"))

    def test_the_task_with_another_period_is_partial_with_the_reason(self):
        store = self.store(["Dátum", "Gép", "Perc"], [["2026-12-01", "CNC-01", 30],
                                                       ["2026-12-01", "CNC-02", 45]])
        model = ScriptedModel(plan(step("rangsor", output=True, title="Rangsor")),
                              sql("SELECT gep, sum(perc) AS perc FROM termeles GROUP BY gep"))
        result = office_agent.run("Heti veszteségrangsor a 2026-W46 hétre", store, "WORK PACK",
                                  (), model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        control = result["controls"][-1]
        self.assertEqual((control["status"], control["engine"]), ("failed", True))
        report = task_report.describe(result, None, lang="hu")
        text = report_text(report)
        self.assertIn("A kiválasztott fájlokban van adat a kérésben megnevezett időszakra "
                      "(2026-W46; a fájlok dátumai: 2026-12-01 - 2026-12-01): nem teljesült",
                      text)
        self.assertIn("Az eredmény nem tartalmaz meg mindent, amit a kérés kér", text)


class OutputTest(Case):
    def test_an_output_column_empty_in_every_row_makes_the_result_partial(self):
        query = "SELECT panasz, NULL AS capa FROM panaszok"
        model = ScriptedModel(plan(step("lista", output=True, title="Panaszok")), sql(query))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        self.assertEqual(result["controls"][-1]["wording"],
                         {"key": "control_empty_column", "table": "Panaszok", "column": "capa"})
        text = report_text(task_report.describe(result, None, lang="hu"))
        self.assertIn("Panaszok: a(z) \u201ecapa\u201d oszlop minden sorban ki van töltve: "
                      "nem teljesült", text)

    def test_more_rows_than_all_the_sources_is_a_join_that_multiplied_them(self):
        query = "SELECT p.panasz, k.kod FROM panaszok p, kodok k, kodok k2"
        model = ScriptedModel(plan(step("lista", output=True, title="Panaszok")), sql(query))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["controls"][-1]["wording"]["key"], "control_fan_out")

    def test_a_complete_result_stays_done(self):
        model = ScriptedModel(plan(step("lista", output=True, title="Panaszok")),
                              sql("SELECT panasz, hibakod FROM panaszok"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["controls"], [])


class ShiftPeriodsTest(unittest.TestCase):
    """F2: a scheduled run's periods keep their distance to the run's day."""
    D = datetime.date

    def shift(self, text, created, run):
        return task_checks.shift_periods(text, created, run)

    def test_a_week_moves_with_the_run(self):
        text, shifts = self.shift("Készíts riportot a 48. hétre", self.D(2026, 12, 2),
                                  self.D(2026, 12, 14))
        self.assertEqual(text, "Készíts riportot a 50. hétre")
        self.assertEqual(shifts, [("2026-W48", "2026-W50")])
        self.assertEqual(task_checks.requested_periods(text), [("week", None, 50)])
        text, _ = self.shift("Heti zárás 2026-W48, Q1-Q7 kérdések", self.D(2026, 12, 2),
                             self.D(2026, 12, 14))
        self.assertEqual(text, "Heti zárás 2026-W50, Q1-Q7 kérdések")
        self.assertEqual(task_checks.requested_periods(text), [("week", 2026, 50)])

    def test_the_year_end(self):
        created, run = self.D(2026, 12, 21), self.D(2027, 1, 4)
        self.assertEqual(self.shift("Jelentés: 2026-W52", created, run)[0], "Jelentés: 2027-W01")
        self.assertEqual(self.shift("Report for W52", created, run),
                         ("Report for 2027-W01", [("2026-W52", "2027-W01")]))
        self.assertEqual(self.shift("A 2026. 52. hét adatai", created, run)[0],
                         "A 2027. 1. hét adatai")

    def test_months_and_quarters(self):
        self.assertEqual(self.shift("Havi zárás 2026-11 és 2026. november", self.D(2026, 12, 3),
                                    self.D(2027, 1, 5))[0],
                         "Havi zárás 2026-12 és 2026-12")
        self.assertEqual(self.shift("Havi zárás 2026-12", self.D(2027, 1, 3),
                                    self.D(2027, 2, 5))[0], "Havi zárás 2027-01")
        self.assertEqual(self.shift("Monatsbericht Oktober 2026", self.D(2026, 11, 3),
                                    self.D(2026, 12, 1))[0], "Monatsbericht 2026-11")
        self.assertEqual(self.shift("Negyedéves: 2026 Q3", self.D(2026, 10, 5),
                                    self.D(2027, 1, 4)),
                         ("Negyedéves: 2026 Q4", [("2026-Q3", "2026-Q4")]))
        self.assertEqual(self.shift("a 2026. 3. negyedév", self.D(2026, 10, 5),
                                    self.D(2027, 1, 4))[0], "a 2026. 4. negyedév")

    def test_full_dates_and_the_same_period_stay(self):
        text = "Fordulónap 2026-11-30, határidő 2026.12.15, 48. hét"
        self.assertEqual(self.shift(text, self.D(2026, 12, 2), self.D(2026, 12, 3)), (text, []))
        moved, _ = self.shift(text, self.D(2026, 12, 2), self.D(2026, 12, 9))
        self.assertEqual(moved, "Fordulónap 2026-11-30, határidő 2026.12.15, 49. hét")
        self.assertEqual(self.shift("Größe der Tabelle, KW 48", self.D(2026, 12, 2),
                                    self.D(2026, 12, 9))[0], "Größe der Tabelle, KW 49")


if __name__ == "__main__":
    unittest.main()
