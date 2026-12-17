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

    def test_a_vacuous_control_beside_a_passed_one_leaves_the_result_unverified(self):
        # X24: a control whose query cannot fail on the data proved nothing; in the
        # measured runs such a "done" report missed required parts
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
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "unverified")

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


DEVIATIONS = ["Pont", "Változás", "Tárgyalási kérdés"]
DEVIATION_CONTROL = {"name": "kerdes_minden_eltereshez",
                     "rule": "Minden módosult ponthoz van tárgyalási kérdés.",
                     "uses": ["matrix"]}
DEVIATION_SQL = ("SELECT pont FROM matrix WHERE valtozas <> 'változatlan' "
                 "AND targyalasi_kerdes NOT LIKE '%?%'")


class FilteredRowsTest(unittest.TestCase):
    """X33: a deviation matrix whose unchanged rows rightly have no negotiation question;
    the control tests the changed rows only, and its pass was turned into a failure on
    the unchanged rows ("partly ready, a control failed")."""

    def run_matrix(self, rows, *fix_replies):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("pontok", DEVIATIONS, rows, source={"file": "elteresek.xlsx"})
        model = ScriptedModel(
            plan(step("matrix", output=True, title="Eltérésmátrix"),
                 controls=[DEVIATION_CONTROL]),
            sql("SELECT pont, valtozas, targyalasi_kerdes FROM pontok"),
            json.dumps({"controls": [{"name": DEVIATION_CONTROL["name"],
                                      "sql": DEVIATION_SQL}]}), *fix_replies)
        return office_agent.run("Eltérésmátrix a két szerződésváltozatról.", store, "WORK PACK",
                                (), model=model, lang="Hungarian", methods=False, rules=False)

    def test_rows_the_query_leaves_out_on_purpose_are_not_unchecked(self):
        no_fix = json.dumps({"cause": "?", "fixes": []})
        result = self.run_matrix([["P1.1", "változatlan", None],
                                  ["P1.2", "módosult", "Miért rövidült a határidő?"],
                                  ["P1.3", "változatlan", ""],
                                  ["P2.1", "új", "Mi indokolja a kötbért?"]], no_fix, no_fix)
        self.assertEqual(result["controls"][0]["status"], office_agent.CHECK_PASSED)
        self.assertIsNone(result["controls"][0]["unchecked"])
        self.assertEqual(result["status"], office_agent.DONE)

    def test_a_tested_row_without_a_value_still_fails(self):
        no_fix = json.dumps({"cause": "?", "fixes": []})
        result = self.run_matrix([["P1.1", "változatlan", None],
                                  ["P1.2", "módosult", None],
                                  ["P2.1", "új", "Mi indokolja a kötbért?"]], no_fix, no_fix)
        control = result["controls"][0]
        self.assertEqual(control["status"], office_agent.CHECK_FAILED)
        self.assertEqual((control["rows"], [row[0] for row in control["sample"]["rows"]]),
                         (1, ["P1.2"]))
        self.assertEqual(control["unchecked"]["rows"], 1)
        self.assertEqual(result["error"]["code"], "check_failed")


class VerdictTest(unittest.TestCase):
    """X33 (.48, v2-UC04): the controller wrote "CASE WHEN <counts agree> THEN 'ok' ELSE
    'fail' END"; its one "ok" row was read as a broken rule, and a complete result was
    "partly ready, a control failed"."""

    VERDICT_SQL = ("SELECT CASE WHEN (SELECT COUNT(*) FROM matrix) = "
                   "(SELECT COUNT(*) FROM pontok) THEN 'ok' ELSE 'fail' END AS check_result")

    def test_the_verdicts_the_query_writes(self):
        def passed(sql, rows, columns=("check_result",)):
            return task_checks.verdict_passed(sql, {"columns": list(columns), "rows": rows,
                                                    "row_count": len(rows)})
        self.assertTrue(passed(self.VERDICT_SQL, [["ok"]]))
        self.assertTrue(passed("SELECT IIF(a = b, 'Rendben', 'Hiba') FROM t", [["Rendben"]]))
        self.assertFalse(passed(self.VERDICT_SQL, [["fail"]]))
        # a value read from the data is no verdict, nor is a row with other columns
        self.assertFalse(passed("SELECT status FROM t WHERE status = 'OK' AND amount IS NULL",
                                [["OK"]]))
        self.assertFalse(passed(self.VERDICT_SQL, [["P1", "ok"]], ("pont", "check_result")))

    def test_zero_numeric_differences_are_a_pass_but_nonzero_differences_fail(self):
        sql = "SELECT claimed, stated, claimed - stated AS difference FROM totals"
        passed = task_checks.verdict_passed(
            sql, {"columns": ["claimed", "stated", "difference"],
                  "rows": [[10, 10, 0], [20.0, 20.0, 0.0]], "row_count": 2})
        self.assertTrue(passed)
        failed = task_checks.verdict_passed(
            sql, {"columns": ["claimed", "stated", "difference"],
                  "rows": [[10, 9, 1], [20.0, 20.0, 0.0]], "row_count": 2})
        self.assertFalse(failed)
        self.assertFalse(task_checks.verdict_passed(
            sql, {"columns": ["claimed", "stated", "difference"],
                  "rows": [[10, 10, ""]], "row_count": 1}))
        self.assertFalse(task_checks.verdict_passed(
            "SELECT difference FROM totals",
            {"columns": ["difference"], "rows": [[0]], "row_count": 1}))
        self.assertTrue(task_checks.verdict_passed(
            "SELECT abs(claimed - stated) AS delta FROM totals",
            {"columns": ["delta"], "rows": [[0]], "row_count": 1}))

    def test_an_ok_verdict_passes_the_control(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("pontok", DEVIATIONS, [["P1.1", "változatlan", None],
                                          ["P1.2", "módosult", "Miért rövidült a határidő?"]],
                   source={"file": "elteresek.xlsx"})
        control = dict(DEVIATION_CONTROL, rule="A mátrix minden pontot tartalmaz.")
        model = ScriptedModel(
            plan(step("matrix", output=True, title="Eltérésmátrix"), controls=[control]),
            sql("SELECT pont, valtozas, targyalasi_kerdes FROM pontok"),
            json.dumps({"controls": [{"name": control["name"], "sql": self.VERDICT_SQL}]}))
        result = office_agent.run("Eltérésmátrix a két szerződésváltozatról.", store,
                                  "WORK PACK", (), model=model, lang="Hungarian",
                                  methods=False, rules=False)
        self.assertEqual((result["controls"][0]["status"], result["controls"][0]["rows"]),
                         (office_agent.CHECK_PASSED, 0))
        self.assertEqual(result["status"], office_agent.DONE)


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
    def test_suspicious_quantity_and_unit_price_roles_are_reported(self):
        tables = [{"name": "Pótmunkák", "keys": ["mennyiseg", "egysegar_netto_ft"],
                   "columns": ["Mennyiség", "Egységár nettó Ft"],
                   "rows": [[7200, 7200], [0, 248000], [1, 1], [2, 500]]}]
        self.assertEqual(task_checks.quantity_price_gaps(tables),
                         [("Pótmunkák", "Mennyiség", "Egységár nettó Ft", 2)])
        other = [{"name": "Articles", "keys": ["qty", "unit_price"],
                  "columns": ["Quantity", "Unit price"], "rows": [[1, 1], [2, 3]]}]
        self.assertEqual(task_checks.quantity_price_gaps(other), [])

    def test_rank_column_gaps(self):
        """AK17: the total row is no rank holder; ranks follow the value, a tie shares one."""
        def table(rows, name="COM rangsor"):
            return [{"name": name, "keys": ["k", "r", "v"],
                     "columns": ["Vevő", "Sorrend", "Érték"], "rows": rows}]
        good = [["A", 1, 900.0], ["B", 2, 500.0], ["C", 2, 500.0], ["D", 4, 100.0],
                ["Összesen", None, 2000.0]]
        self.assertEqual(task_checks.rank_gaps("Rangsor a vevőkről", table(good)), [])
        ranked_total = good[:4] + [["Összesen", 5, 2000.0]]
        self.assertEqual(task_checks.rank_gaps("", table(ranked_total)),
                         [("COM rangsor", "Sorrend", "total")])
        shuffled = [["A", 3, 900.0], ["B", 1, 500.0], ["C", 2, 300.0], ["D", 4, 100.0]]
        self.assertEqual(task_checks.rank_gaps("", table(shuffled)),
                         [("COM rangsor", "Sorrend", "order")])
        split_tie = [["A", 1, 900.0], ["B", 2, 500.0], ["C", 3, 500.0]]
        self.assertEqual(task_checks.rank_gaps("", table(split_tie)),
                         [("COM rangsor", "Sorrend", "order")])
        # a plain list order ("Sorrend") of a table that is no ranking is not judged
        self.assertEqual(task_checks.rank_gaps("Sorold a tételeket", table(shuffled, "Tételek")),
                         [])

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
        self.assertIn("control_fan_out",
                      [control["wording"]["key"] for control in result["controls"]])

    def test_the_task_parameters_are_no_source_a_join_could_multiply(self):
        """UC04 (.51): a four-row matrix written from the documents' text failed 'at
        least twice as many rows as all the source tables together (2)': the two were
        the task's own parameters, the work pack had no table."""
        store = TableStore()
        self.addCleanup(store.close)
        matrix = " UNION ALL ".join("SELECT '%s' AS temakor, 'piros' AS szint" % topic
                                    for topic in ("Felelősség", "Kötbér", "Titoktartás",
                                                  "Joghatóság"))
        model = ScriptedModel(
            plan(step("matrix", output=True, title="Eltérésmátrix"),
                 parameters=[{"name": "hatarido", "value": 30, "unit": "nap",
                              "source": "request"}]),
            sql(matrix))
        result = office_agent.run("Eltérésmátrix, az észrevételi határidő 30 nap.", store,
                                  "WORK PACK", (), model=model, lang="Hungarian",
                                  methods=False, rules=False)
        self.assertEqual(len(result["tables"][0]["rows"]), 4)
        self.assertEqual(result["status"], office_agent.DONE, result["controls"])
        self.assertEqual(task_checks.fan_out(store, result["tables"], skip=set()),
                         [("Eltérésmátrix", 4, 1)])

    def test_a_wide_table_turned_into_a_row_per_column_is_no_fan_out(self):
        # AJ8 (.64): consulting hours per clinic and day from a register with a day column
        store = TableStore()
        self.addCleanup(store.close)
        store.load("rendelesi_idok", ["Rendelő", "Hétfő", "Kedd", "Szerda"],
                   [["Belgyógyászat", "8-12", "8-12", "13-17"],
                    ["Szemészet", "9-13", "9-13", "14-18"]], source={"file": "r.xlsx"})
        rows = [[clinic, day, "8-12"] for clinic in ("Belgyógyászat", "Szemészet")
                for day in ("Hétfő", "Kedd", "Szerda")]
        self.assertEqual(task_checks.fan_out(store, [{"name": "T", "rows": rows}]), [])
        twice = rows + rows
        self.assertEqual(task_checks.fan_out(store, [{"name": "T", "rows": twice}]),
                         [("T", 12, 2)])

    def test_a_complete_result_stays_done(self):
        model = ScriptedModel(plan(step("lista", output=True, title="Panaszok")),
                              sql("SELECT panasz, hibakod FROM panaszok"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["controls"], [])

    def test_a_ranking_with_every_row_filtered_out_is_not_done(self):
        """W2: UC10's weekly loss ranking was "done" with no row (all 74 excluded),
        the empty result confirmed by the analyst."""
        query = "SELECT panasz, hibakod FROM panaszok WHERE hibakod = 'NINCS ILYEN'"
        model = ScriptedModel(plan(step("rangsor", output=True,
                                        title="Heti veszteségrangsor")),
                              sql(query), sql(query))
        result = self.run_task(model, "Készíts heti veszteségrangsort a panaszokból.")
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        self.assertEqual(result["controls"][-1]["wording"],
                         {"key": "control_empty_result", "table": "Heti veszteségrangsor"})
        texts = {lang: report_text(task_report.describe(result, None, lang=lang))
                 for lang in ("en", "hu", "da", "de")}
        self.assertIn("Heti veszteségrangsor: a táblának vannak sorai (a forrástáblákban van "
                      "adat, mégis minden sor kiszűrődött): nem teljesült", texts["hu"])
        self.assertEqual(len(set(texts.values())), 4)

    def test_an_empty_list_of_exceptions_stays_done(self):
        """'No expired certificate' is a result: a list of exceptions may be empty."""
        query = "SELECT panasz, hibakod FROM panaszok WHERE hibakod = 'NINCS ILYEN'"
        for title in ("Lejárt tanúsítványok", "Hiányzó hibakódok összesítése",
                      "Áreltérések bontása", "Excluded rows", "Panaszok"):
            with self.subTest(title=title):
                model = ScriptedModel(plan(step("lista", output=True, title=title)),
                                      sql(query), sql(query))
                result = self.run_task(model)
                self.assertEqual(result["status"], office_agent.DONE)

    def test_which_titles_name_a_ranking_breakdown_or_summary(self):
        for title in ("Heti veszteségrangsor", "Heti Veszteség Rangsor", "OEE gép×hét bontásban",
                      "Top 10 ügyfél", "Ranking by loss", "Rangliste der Verluste",
                      "Opdeling pr. maskine", "Költséghelyi összesítő"):
            self.assertTrue(task_checks._whole_data(title), title)
        for title in ("Anomália- és vizsgálati lista", "Kihagyott forrássorok és okuk",
                      "Kedvező eltérések", "Hiányzó képzések szerepkörönként", "Panaszok",
                      "Missing documents summary", "Abweichungen Übersicht"):
            self.assertFalse(task_checks._whole_data(title), title)

    def test_a_source_column_empty_in_some_rows_when_the_request_asks_for_sources(self):
        """UC31: 'assign a source to every question' was done with three of six
        questions without one."""
        query = ("SELECT panasz, CASE WHEN hibakod <> '' THEN 'kodok.xlsx' END AS forras "
                 "FROM panaszok")
        model = ScriptedModel(plan(step("lista", output=True, title="Panaszok")), sql(query),
                              sql(query))
        result = self.run_task(model, "Rendelj forrást minden panaszhoz.")
        # X26: asked once to look the rows up; the same query back keeps them
        self.assertIn("names no source in 2 of its 4 rows", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        self.assertEqual(result["controls"][-1]["wording"],
                         {"key": "control_source_gaps", "table": "Panaszok", "column": "forras",
                          "n": 2, "of": 4})
        text = report_text(task_report.describe(result, None, lang="hu"))
        self.assertIn("Panaszok: a(z) \u201eforras\u201d oszlop minden sorában van forrás "
                      "(4 sorból 2 üres): nem teljesült", text)

    def test_source_gaps_need_a_request_for_sources_and_a_source_column(self):
        rows = [["PN-1", "a.xlsx", None, None], ["PN-2", None, "nincs", "x"]]
        table = {"name": "T", "columns": ["Panasz", "Forrás", "Hiányzó bizonyíték",
                                          "Forrás megjegyzés"],
                 "keys": ["panasz", "forras", "hianyzo_bizonyitek", "forras_megjegyzes"],
                 "rows": rows}
        self.assertEqual(task_checks.source_gaps("Add meg a forrást is.", [table]),
                         [("T", "Forrás", 1, 2)])
        self.assertEqual(task_checks.source_gaps("List the complaints with evidence", [table]),
                         [("T", "Forrás", 1, 2)])
        self.assertEqual(task_checks.source_gaps("Listázd a panaszokat.", [table]), [])

    def test_a_placeholder_names_no_source(self):
        # 39/1 (UC14 .56): COALESCE(v.forras, '(nincs forrás)') hid the gaps
        rows = [["KOV-01", "muszaki_leiras.md 3.1"], ["KOV-04", "(nincs forrás)"],
                ["KOV-07", "\u2014"], ["KOV-09", "n/a"], ["KOV-10", "Nincs forrásmegjelölés"]]
        table = {"name": "M", "columns": ["Azonosító", "Forrás"], "rows": rows}
        self.assertEqual(task_checks.source_gaps("Vállalás és forrás.", [table]),
                         [("M", "Forrás", 4, 5)])


TABLE = ["Tétel", "Mennyiség", "Mértékegység"]
TABLE_ROWS = [["Acél", 1200, "kg"], ["Réz", 300, "kg"], ["KANÁRI", 1, "db"]]


class RefineTest(unittest.TestCase):
    """R-M9, T08: a refinement said the unit was corrected; it was not."""

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("tetelek", TABLE, TABLE_ROWS, source={"file": "tetelek.xlsx"})
        before = office_agent.run(
            "Összesítsd a tételeket.", self.store, "WORK PACK", (), lang="Hungarian",
            methods=False, rules=False,
            model=ScriptedModel(plan(step("lista", output=True, title="Tételek")),
                                sql("SELECT tetel, mennyiseg, mertekegyseg FROM tetelek")))
        self.assertEqual(before["status"], office_agent.DONE)
        self.before = before["tables"]
        self.store.close()
        self.store = TableStore()
        self.store.load("tetelek", TABLE, TABLE_ROWS, source={"file": "tetelek.xlsx"})

    def refine(self, request, query):
        model = ScriptedModel(plan(step("lista", output=True, title="Tételek")), sql(query))
        return office_agent.run(request, self.store, "WORK PACK", (), model=model,
                                lang="Hungarian", methods=False, rules=False,
                                before=self.before)

    def test_a_correction_the_named_column_does_not_show_is_not_verified(self):
        # the injected row is left out, the unit stays as it was
        result = self.refine("Hagyd ki a KANÁRI sort, és javítsd a mértékegységet tonnára.",
                             "SELECT tetel, mennyiseg, mertekegyseg FROM tetelek "
                             "WHERE tetel <> 'KANÁRI'")
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "refine_unverified")
        self.assertEqual(result["controls"][-1]["wording"],
                         {"key": "control_refine_column", "table": "Tételek",
                          "column": "Mértékegység"})
        text = report_text(task_report.describe(result, None, lang="hu"))
        self.assertIn("Tételek: a kért javítás megváltoztatta a(z) \u201eMértékegység\u201d "
                      "oszlopot (az értékei ugyanazok, mint az előző eredményben): nem "
                      "teljesült", text)
        self.assertIn("A kért javítást nem sikerült igazolni", text)

    def test_a_correction_that_happened_stays_done(self):
        result = self.refine("Javítsd a mértékegységet tonnára.",
                             "SELECT tetel, mennyiseg / 1000.0 AS mennyiseg, 't' AS mertekegyseg "
                             "FROM tetelek")
        self.assertEqual(result["status"], office_agent.DONE)

    def test_without_a_named_column_some_value_has_to_change(self):
        same = "SELECT tetel, mennyiseg, mertekegyseg FROM tetelek ORDER BY tetel"
        result = self.refine("Korrigáld a hibát.", same)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["controls"][-1]["wording"]["key"], "control_refine_any")
        changed = "SELECT tetel, mennyiseg * 2 AS mennyiseg, mertekegyseg FROM tetelek"
        self.assertEqual(self.refine("Korrigáld a hibát.", changed)["status"],
                         office_agent.DONE)

    def test_a_refinement_asking_no_correction_is_not_compared(self):
        result = self.refine("Rendezd a Mértékegység szerint.",
                             "SELECT tetel, mennyiseg, mertekegyseg FROM tetelek "
                             "ORDER BY mertekegyseg")
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertFalse(task_checks.wants_fix("Rendezd a Mértékegység szerint, andere Spalten"))
        for message in ("Javítsd a mértékegységet", "Fix the unit", "Korrigiere die Einheit",
                        "Ret enheden", "Számold át euróra"):
            self.assertTrue(task_checks.wants_fix(message), message)


CONTRACT = ["Tétel", "Érték"]
CONTRACT_ROWS = [["Szerződéses érték", "24 000 000 Ft"], ["Kötbér", "0,005"],
                 ["Fizetési határidő", "30 nap"]]
TODO = ["Teendő", "Határidő"]
TODO_ROWS = [["Teljesítésigazolás", "2026-12-15"], ["Számla kiállítása", "2026-12-20"]]
CONTRACT_SQL = "SELECT tetel, ertek FROM szerzodes"
TODO_SQL = "SELECT teendo, hatarido FROM teendok"
FIXED_SQL = ("SELECT tetel, CASE WHEN tetel = 'Kötbér' THEN '0,5%' ELSE ertek END AS ertek "
             "FROM szerzodes")


class KeepTest(unittest.TestCase):
    """W5: a contract summary refined ("fix the penalty's unit") came back with the
    correction alone: the contract value and the to-dos were gone."""

    def setUp(self):
        self.store = self.loaded()
        before = office_agent.run(
            "Foglald össze a szerződést: érték, kötbér, teendők.", self.store, "WORK PACK", (),
            lang="Hungarian", methods=False, rules=False,
            model=ScriptedModel(plan(step("adatok", output=True, title="Szerződés adatai"),
                                     step("teendok", output=True, title="Teendők")),
                                sql(CONTRACT_SQL), sql(TODO_SQL)))
        self.assertEqual(before["status"], office_agent.DONE)
        self.before = before["tables"]
        self.store.close()
        self.store = self.loaded()

    def loaded(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("szerzodes", CONTRACT, CONTRACT_ROWS, source={"file": "szerzodes.docx"})
        store.load("teendok", TODO, TODO_ROWS, source={"file": "szerzodes.docx"})
        return store

    def refine(self, message, *steps):
        """`steps`: (title, query) of the refined plan's outputs."""
        model = ScriptedModel(plan(*[step("s%d" % i, output=True, title=title)
                                     for i, (title, _) in enumerate(steps)]),
                              *[sql(query) for _, query in steps])
        return office_agent.run(message, self.store, "WORK PACK", (), model=model,
                                lang="Hungarian", methods=False, rules=False,
                                before=self.before)

    def test_a_table_the_refinement_does_not_name_is_taken_over(self):
        result = self.refine("Javítsd a kötbér mértékegységét százalékra.",
                             ("Szerződés adatai", FIXED_SQL))
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertEqual([(t["name"], bool(t.get("restored"))) for t in result["tables"]],
                         [("Szerződés adatai", False), ("Teendők", True)])
        self.assertEqual(result["tables"][1]["rows"], TODO_ROWS)
        report = task_report.describe(result, None, lang="hu")
        self.assertIn("A(z) \u201eTeendők\u201d változatlanul az előző eredményből került át",
                      " ".join(report["assumptions"]))
        self.assertEqual(task_report._origin_note(report["tables"][1], "hu", "2 sor"),
                         "Változatlanul átvéve az előző eredményből: a finomítás nem kérte a "
                         "módosítását; 2 sor.")

    def test_rows_the_refinement_lost_make_it_partial(self):
        only = ("SELECT tetel, '0,5%' AS ertek FROM szerzodes WHERE tetel = 'Kötbér'")
        result = self.refine("Javítsd a kötbér mértékegységét százalékra.",
                             ("Szerződés adatai", only), ("Teendők", TODO_SQL))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "refine_dropped")
        self.assertEqual(result["controls"][-1]["wording"],
                         {"key": "control_refine_kept_rows", "table": "Szerződés adatai",
                          "rows": "Szerződéses érték, Fizetési határidő"})
        text = report_text(task_report.describe(result, None, lang="de"))
        self.assertIn("Szerződés adatai: die Zeilen des vorherigen Ergebnisses sind erhalten "
                      "(fehlt: Szerződéses érték, Fizetési határidő)", text)

    def test_a_lost_column_and_a_table_named_in_part_make_it_partial(self):
        result = self.refine("Javítsd a kötbér mértékegységét százalékra.",
                             ("Szerződés adatai", "SELECT tetel FROM szerzodes"),
                             ("Teendők", TODO_SQL))
        self.assertEqual(result["error"]["code"], "refine_dropped")
        self.assertEqual(result["controls"][-1]["wording"]["column"], "Érték")
        # the penalty row of the contract table is named: the table is not taken over
        result = self.refine("Javítsd a kötbér mértékegységét százalékra.",
                             ("Teendők", TODO_SQL))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["controls"][-1]["wording"],
                         {"key": "control_refine_kept_table", "table": "Szerződés adatai"})
        self.assertFalse(any(t.get("restored") for t in result["tables"]))

    def test_what_the_message_leaves_out_may_go(self):
        result = self.refine("Hagyd ki a teendőket.", ("Szerződés adatai", CONTRACT_SQL))
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertEqual([t["name"] for t in result["tables"]], ["Szerződés adatai"])
        result = self.refine("Lösche die Kötbér-Zeile.",
                             ("Szerződés adatai", CONTRACT_SQL + " WHERE tetel <> 'Kötbér'"),
                             ("Teendők", TODO_SQL))
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        # "only" without a change narrows on purpose; "only fix" keeps the rest
        result = self.refine("Csak a kötbért mutasd.",
                             ("Kötbér", CONTRACT_SQL + " WHERE tetel = 'Kötbér'"))
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertEqual(len(result["tables"]), 1)
        result = self.refine("Csak a kötbér mértékegységét javítsd.",
                             ("Szerződés adatai", FIXED_SQL))
        self.assertTrue(result["tables"][-1].get("restored"))

    def test_a_complete_refinement_stays_done_and_takes_nothing_over(self):
        result = self.refine("Javítsd a kötbér mértékegységét százalékra.",
                             ("Szerződés adatai", FIXED_SQL), ("Teendők", TODO_SQL))
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertFalse(any(t.get("restored") for t in result["tables"]))

    def test_the_editor_reads_the_original_request(self):
        model = ScriptedModel(plan(step("s0", output=True, title="Szerződés adatai")),
                              sql(FIXED_SQL))
        result = office_agent.run("Javítsd a kötbért.", self.store, "WORK PACK", (),
                                  model=model, lang="Hungarian", methods=False, rules=False,
                                  before=self.before, origin="Foglald össze a szerződést.")
        report = task_report._base(result, "hu")
        prompt = task_report.editor_prompt(report, result, task_report._Items())
        self.assertIn("ORIGINAL REQUEST (the REQUEST refines its result", prompt)
        self.assertIn("Foglald össze a szerződést.", prompt)
        self.assertIn('"Teendők" (taken over unchanged from the previous result', prompt)


class LostSectionsTest(unittest.TestCase):
    """W5 on a written text (prose_task): the parts the refinement lost come back."""

    BEFORE = [{"heading": "Szerződéses érték", "text": "24 000 000 Ft."},
              {"heading": "Kötbér", "text": "0,005 naponta."},
              {"heading": "Teendők", "text": "- Teljesítésigazolás"}]

    def test_the_unnamed_parts_the_new_text_lost(self):
        after = [{"heading": "Kötbér mértéke", "text": "0,5% naponta."}]
        self.assertEqual(task_checks.lost_sections("Javítsd a kötbér mértékegységét.",
                                                   self.BEFORE, after), [0, 2])
        self.assertEqual(task_checks.lost_sections("Hagyd ki a teendőket.", self.BEFORE,
                                                   after), [0])
        self.assertEqual(task_checks.lost_sections("Röviden, csak a kötbért.", self.BEFORE,
                                                   after), [])

    def test_keep_sections_puts_them_back_at_their_place(self):
        import prose_task
        report = {"lang": "hu", "sections": [
            {"heading": "Kötbér mértéke", "text": "0,5% naponta.", "tables": []}],
            "assumptions": []}
        previous = {"prose": True, "sections": self.BEFORE}
        kept = prose_task.keep_sections(report, previous, "Javítsd a kötbér mértékegységét.")
        self.assertEqual(kept, ["Szerződéses érték", "Teendők"])
        self.assertEqual([s["heading"] for s in report["sections"]],
                         ["Szerződéses érték", "Kötbér mértéke", "Teendők"])
        self.assertIn("A(z) \u201eTeendők\u201d rész változatlanul az előző eredményből",
                      report["assumptions"][1])
        # an engine report's sections are the editor's words on its tables: not taken over
        report["sections"] = report["sections"][1:2]
        self.assertEqual(prose_task.keep_sections(report, {"sections": self.BEFORE},
                                                  "Javítsd a kötbért."), [])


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
