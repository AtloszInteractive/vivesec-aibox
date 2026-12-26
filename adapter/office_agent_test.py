import datetime
import io
import json
import os
import socket
import threading
import unittest
import urllib.error
from contextlib import contextmanager
from unittest import mock

import answer_guard
import gpu_gate
import llm
import office_agent
import office_methods
import spelling
import task_report
import task_checks
from office_agent import Limits, parse_plan, parse_sql, texts_block
from tablestore import TableStore

HEADER = ["Cikk", "Költséghely", "Összeg"]
ROWS = [["A-1", "Gyártás", 100], ["A-2", "Gyártás", 50], ["B-1", "Logisztika", 30],
        ["B-1", "Logisztika", 30]]


def plan(*steps, **extra):
    data = {"summary": "Költség költséghelyenként.", "assumptions": ["Nettó összegek."],
            "steps": list(steps), "not_covered": []}
    data.update(extra)
    return json.dumps(data, ensure_ascii=False)


def step(name, task="task", uses=("szamla",), output=False, title=None):
    data = {"name": name, "task": task, "uses": list(uses), "output": output}
    if title:
        data["title"] = title
    return data


def sql(text):
    return json.dumps({"sql": text})


def chosen(*ids):
    return json.dumps({"methods": list(ids), "why": "fits"})


def shipped(*ids):
    """The shipped methods with these ids, as a library of their own."""
    return office_methods.Library([method for method in office_methods.load().methods.values()
                                   if method.id in ids])


BASE = "SELECT DISTINCT _row, cikk, koltseghely, osszeg FROM szamla WHERE _row <> 5"
SUMMARY = ("SELECT koltseghely AS \"Költséghely\", round_half_up(sum(osszeg), 0) AS \"Összeg\" "
           "FROM tetelek GROUP BY koltseghely ORDER BY koltseghely")


class ScriptedModel:
    """Replies in order; every call is kept for the assertions."""

    def __init__(self, *replies, clock=None, tick=0.0, on_call=None):
        self.replies = list(replies)
        self.calls = []
        self.clock = clock
        self.tick = tick
        self.on_call = on_call

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None, think=None):
        self.calls.append({"system": system, "user": user, "history": history,
                           "num_predict": num_predict, "timeout": timeout,
                           "sampling": sampling, "think": think})
        if self.clock is not None:
            self.clock.now += self.tick
        if self.on_call:
            self.on_call(len(self.calls))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("szamla", HEADER, ROWS, source={"file": "szamla.xlsx"})

    def run_task(self, model, **kwargs):
        kwargs.setdefault("lang", "Hungarian")
        kwargs.setdefault("methods", False)
        kwargs.setdefault("rules", False)
        return office_agent.run("Költség költséghelyenként, a duplikált sor nélkül.", self.store,
                                "WORK PACK: szamla.xlsx", kwargs.pop("texts", ()),
                                model=model, **kwargs)


class OfficeAgentTest(StoreCase):
    def test_a_plan_is_computed_step_by_step_into_output_tables(self):
        model = ScriptedModel(
            plan(step("tetelek", "unique rows"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True,
                      title="Költséghelyek")),
            sql(BASE), sql(SUMMARY))
        result = self.run_task(model, texts=[("szabaly.docx", "A duplikált sort ki kell hagyni.")])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIsNone(result["error"])
        self.assertEqual(result["tables"], [{
            "name": "Költséghelyek", "table": "osszesites", "origin": "plan",
            "step": "osszesites", "columns": ["Költséghely", "Összeg"],
            "sourced": [True, True],
            "keys": ["koltseghely", "osszeg"], "formats": None,
            "rows": [["Gyártás", 150], ["Logisztika", 30]]}])
        self.assertEqual([(s["name"], s["status"], s["rows"]) for s in result["steps"]],
                         [("tetelek", "done", 3), ("osszesites", "done", 2)])
        self.assertEqual(result["plan"]["assumptions"], ["Nettó összegek."])
        self.assertIn("Nettó összegek.", result["text"])
        self.assertEqual([call["role"] for call in result["model_calls"]], ["plan", "sql", "sql"])
        self.assertEqual(len(result["trace"]), 2)
        planner, _, analyst = model.calls
        self.assertIn("A duplikált sort ki kell hagyni.", planner["user"])
        self.assertIn("Hungarian", planner["system"])
        self.assertEqual(planner["num_predict"], office_agent.PLAN_NUM_PREDICT)
        self.assertIn("RESULTS OF EARLIER STEPS", analyst["user"])
        self.assertIn("tetelek", analyst["user"])
        self.assertIn("round_half_up", analyst["system"])
        self.assertNotIn("METHOD LIBRARY", planner["user"])
        self.assertNotIn('"methods"', planner["system"])
        self.assertNotIn("document_rules", planner["system"])
        self.assertEqual((result["methods"], result["parameters"], result["questions"],
                          result["extraction"]), ([], [], [], None))
        self.assertEqual(result["sources"], {
            "tables": [{"table": "szamla", "rows": 4, "path": "szamla.xlsx", "sheet": None}],
            "documents": ["szabaly.docx"]})

    def test_full_width_punctuation_of_a_query_is_written_in_ascii_before_it_runs(self):
        # 36/1 (Z1): the UC04 run that ended empty: "，" between two columns stops SQLite
        # ("unrecognized token"), and asked again the model may send it back; a string
        # literal keeps its own
        model = ScriptedModel(
            plan(step("osszesites", output=True, title="Költséghelyek")),
            sql("SELECT koltseghely AS \"Költséghely\"，count（*） AS n，'a，b' AS jel "
                "FROM szamla GROUP BY koltseghely ORDER BY koltseghely"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(result["tables"][0]["rows"][0][:2], ["Gyártás", 2])
        self.assertEqual(result["steps"][0]["respelt"],
                         ["syntax: full-width punctuation (U+FF0C, U+FF08, U+FF09)"])
        self.assertIn("count(*) AS n,'a，b' AS jel", result["steps"][0]["sql"])

    def test_a_foreign_character_in_a_steps_error_is_not_counted_as_a_left_out_part(self):
        # 36/1 (Z1): the note says a part of the result was left out; an error that quotes
        # the engine hides none
        bad = sql("SELECT 合计 FROM szamla")
        model = ScriptedModel(plan(step("osszesites", output=True)), bad, bad, bad, bad, bad)
        result = self.run_task(model)
        errors = [s["error"] for s in result["steps"] if s.get("error")]
        self.assertTrue(errors and "合计" not in errors[0], errors)
        self.assertEqual(result["foreign_marked"], 0)
        self.assertFalse(any(answer_guard.is_foreign_note(item)
                             for item in result["plan"]["assumptions"]))

    def test_a_column_the_analyst_lists_under_percent_is_shown_as_a_percentage(self):
        model = ScriptedModel(
            plan(step("arany", "share per cost centre", output=True, title="Arány")),
            json.dumps({"sql": "SELECT koltseghely, sum(osszeg) * 1.0 / 210 AS arany FROM "
                               "szamla GROUP BY koltseghely", "percent": ["arany"]}))
        result = self.run_task(model)
        self.assertEqual(result["tables"][0]["formats"], [None, office_agent.PERCENT_FORMAT])
        self.assertEqual(result["steps"][0]["percent"], ["arany"])
        self.assertIn('"percent"', model.calls[1]["system"])
        self.assertIn("never multiply it by 100", model.calls[1]["system"])

    def test_a_percent_column_mixing_shares_and_other_figures_is_not_formatted(self):
        """Q7: a value column listed under percent (0.005 penalty, 0.1, 0.04 price rise next
        to 30 days) showed every value with a % sign: 0.0%, 0.1%, 0.0%, 30.0%."""
        model = ScriptedModel(
            plan(step("feltetelek", "contract terms", output=True, title="Feltételek")),
            json.dumps({"sql": "SELECT 'kotber' AS tetel, 0.005 AS ertek UNION ALL "
                               "SELECT 'elotet', 0.1 UNION ALL SELECT 'aremeles', 0.04 "
                               "UNION ALL SELECT 'hatarido', 30", "percent": ["ertek"]}))
        result = self.run_task(model)
        self.assertIsNone(result["tables"][0]["formats"])
        self.assertEqual(result["steps"][0]["percent"], ["ertek"])

    def test_only_the_planner_reads_the_documents_with_its_larger_text_budget(self):
        model = ScriptedModel(
            plan(step("tetelek", "unique rows"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True)),
            sql(BASE), sql(SUMMARY))
        texts = [("hatter%d.txt" % n, str(n) * 7000) for n in range(4)] + \
            [("szabaly.docx", "A duplikált sort ki kell hagyni.")]
        with mock.patch.object(office_agent, "PLAN_TEXT_FILE_CHARS", 8000), \
                mock.patch.object(office_agent, "PLAN_TEXT_TOTAL_CHARS", 40000):
            result = self.run_task(model, texts=texts)
        self.assertEqual(result["status"], office_agent.DONE)
        planner, first, second = model.calls
        self.assertIn("3" * 7000 + "\n\nDOCUMENT szabaly.docx:\nA duplikált sort",
                      planner["user"])
        self.assertNotIn("[... cut", planner["user"])
        for analyst in (first, second):
            self.assertIn("0" * 6000 + "\n[... cut: 6000 of 7000", analyst["user"])
            self.assertIn("3" * 2000 + "\n[... cut: 2000 of 7000", analyst["user"])
            self.assertIn("DOCUMENT szabaly.docx: (left out", analyst["user"])
            self.assertNotIn("A duplikált sort", analyst["user"])

    def test_a_query_alias_naming_a_source_column_shows_the_files_header(self):
        summary = ("SELECT koltseghely, round_half_up(sum(osszeg), 0) AS ossz_ft "
                   "FROM tetelek GROUP BY koltseghely ORDER BY koltseghely")
        model = ScriptedModel(
            plan(step("tetelek", "unique rows"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True,
                      title="Költséghelyek")),
            sql(BASE), sql(summary))
        result = self.run_task(model)
        table = result["tables"][0]
        self.assertEqual((table["columns"], table["sourced"], table["keys"]),
                         (["Költséghely", "ossz_ft"], [True, False],
                          ["koltseghely", "ossz_ft"]))

    def test_a_foreign_script_the_model_wrote_into_a_table_is_marked(self):
        self.store.load("partner", ["Név"], [["\u5317\u4eac Kft."]], source={"file": "p.xlsx"})
        query = ("SELECT koltseghely, 'Össz\u5408\u8ba1' AS jel, "
                 "(SELECT nev FROM partner) AS partner FROM szamla GROUP BY koltseghely "
                 "ORDER BY koltseghely")
        result = self.run_task(ScriptedModel(
            plan(step("osszesites", output=True, title="Összesítés\u5408\u8ba1")), sql(query)))
        table = result["tables"][0]
        self.assertEqual((table["name"], table["columns"]),
                         ("Összesítés […]", ["Költséghely", "jel", "partner"]))
        self.assertEqual(table["rows"][0], ["Gyártás", "Össz […]", "\u5317\u4eac Kft."])
        self.assertIn("3, nem a válasz nyelvén írt részt kihagytam",
                      result["plan"]["assumptions"][-1])

    def test_the_strict_profile_asks_for_labels_in_the_request_language(self):
        for profile, expected in (("standard", False), ("strict", True)):
            model = ScriptedModel(plan(step("osszesites", output=True)),
                                  sql("SELECT count(*) AS n FROM szamla"))
            with mock.patch.object(llm, "PROMPT_PROFILE", profile):
                self.run_task(model)
            for call in model.calls:
                self.assertEqual("LANGUAGE OF THE TABLES" in call["system"], expected, profile)
                self.assertEqual("correctly spelt word of Hungarian" in call["system"], expected)

    def test_a_plan_cut_at_the_budget_is_asked_again_with_a_larger_one(self):
        """X26: UC14's plan was cut at 4096 tokens and the "shorter plan" dropped the
        requirement codes; the same prompt gets a larger budget first."""
        cut = {"content": '{"summary": "Költség", "steps": [{"name": "a", "task": "',
               "tokens": office_agent.PLAN_NUM_PREDICT, "cut": True}
        model = ScriptedModel(cut, plan(step("osszesites", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        first, retry = model.calls[:2]
        self.assertEqual((retry["user"], retry["history"], retry["num_predict"]),
                         (first["user"], None, office_agent.PLAN_CUT_NUM_PREDICT))

    def test_a_plan_cut_at_the_larger_budget_is_asked_afresh_for_a_shorter_one(self):
        cut = {"content": '{"summary": "Költség", "steps": [{"name": "a", "task": "',
               "tokens": office_agent.PLAN_NUM_PREDICT}
        longer = dict(cut, tokens=office_agent.PLAN_CUT_NUM_PREDICT)
        model = ScriptedModel(cut, longer, plan(step("osszesites", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        retry = model.calls[2]
        self.assertIsNone(retry["history"])
        self.assertTrue(retry["user"].startswith(model.calls[0]["user"]))
        self.assertIn("LAST PLAN WAS CUT OFF", retry["user"])
        self.assertIn("coded list", retry["user"])
        self.assertEqual(retry["num_predict"], office_agent.PLAN_CUT_NUM_PREDICT)

    def test_a_long_plan_with_reasoning_that_was_not_cut_is_asked_again_as_usual(self):
        # with thinking the token count holds the reasoning: the done_reason decides
        long = {"content": "Here is my plan.", "tokens": office_agent.PLAN_NUM_PREDICT + 900,
                "cut": False, "thinking_chars": 9000}
        for reply, think in ((long, None), (dict(long, cut=None), "low")):
            if reply["cut"] is None:
                del reply["cut"]
            model = ScriptedModel(reply, plan(step("osszesites", output=True)),
                                  sql("SELECT count(*) AS n FROM szamla"))
            with mock.patch.object(office_agent, "TASK_THINK_LEVEL", "low" if think else ""):
                result = self.run_task(model)
            self.assertEqual(result["status"], office_agent.DONE)
            self.assertNotIn("LAST PLAN WAS CUT OFF", model.calls[1]["user"])
            self.assertEqual(len(model.calls[1]["history"]), 2)
        self.assertEqual(result["model_calls"][0]["think"], "low")

    def test_a_task_thinking_level_goes_to_the_planner_and_the_sql_retries_only(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT nincs FROM szamla"),
                              sql("SELECT count(*) AS n FROM szamla"))
        with mock.patch.object(office_agent, "TASK_THINK_LEVEL", "medium"):
            result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["think"] for call in model.calls], ["medium", None, "medium"])
        self.assertEqual([call.get("think") for call in result["model_calls"]],
                         ["medium", None, "medium"])

    def test_task_thinking_settings_fall_back_to_the_global_value(self):
        self.assertEqual([office_agent._task_think_level(raw) for raw in
                          (" Medium ", "meduim", "", None, "on", "OFF")],
                         ["medium", "", "", "", "", "off"])
        self.assertEqual(office_agent._task_think_roles(None),
                         frozenset(("plan", "fix", "sql_retry")))
        self.assertEqual(office_agent._task_think_roles("Plan, check ,bogus"),
                         frozenset(("plan", "check")))
        with mock.patch.object(office_agent, "TASK_THINK_LEVEL", "off"), \
                mock.patch.object(office_agent, "TASK_THINK_ROLES", frozenset(("sql",))):
            self.assertEqual([office_agent.task_think("sql"), office_agent.task_think("plan"),
                              office_agent.task_think("sql", retry=True)], [False, None, False])
        self.assertIsNone(office_agent.task_think("plan"))

    def test_an_unusable_plan_is_asked_again_once(self):
        model = ScriptedModel("Here is my plan: first sum.",
                              plan(step("osszesites", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        retry = model.calls[1]
        self.assertIn("could not be used", retry["user"])
        self.assertEqual([turn["role"] for turn in retry["history"]], ["user", "assistant"])
        self.assertEqual(retry["history"][1]["content"], "Here is my plan: first sum.")

    def test_an_english_list_plan_refusing_steps_gets_one_tabular_output(self):
        refused = plan(not_covered=["Check the November expense claims against the policy."])
        model = ScriptedModel(refused, refused,
                              sql('SELECT koltseghely AS "Employee", osszeg AS "Amount" '
                                  "FROM szamla"))
        result = office_agent.run(
            "Review the expense claims: which receipts are missing? Make a list.",
            self.store, "WORK PACK", (), model=model, lang="English", methods=False,
            rules=False)
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertFalse(result["text_only"])
        self.assertEqual([step["name"] for step in result["steps"]], ["result"])
        self.assertEqual(len(result["tables"][0]["rows"]), 4)
        self.assertTrue(all(row for row in result["tables"][0]["rows"]))

    def test_two_unusable_plans_fail_the_task(self):
        result = self.run_task(ScriptedModel("{}", "[1, 2]"))
        self.assertEqual(result["status"], office_agent.FAILED)
        self.assertEqual(result["error"]["code"], "plan_invalid")
        self.assertEqual(result["tables"], [])
        self.assertEqual(len(result["model_calls"]), 2)

    def test_a_plan_with_nothing_to_compute_over_documents_is_kept_as_text_only(self):
        """X20 (test 8, UC04): two contract versions to compare, nothing to compute: the
        planner left the steps empty and named the text parts under not_covered, and the
        task failed with "no usable calculation plan". The plan is kept and the task is
        marked text_only (service: written from the documents, prose_task)."""
        textual = plan(not_covered=["A változástérkép és a szövegjavaslatok szöveges rész."])
        texts = [("szerzodes_v1.docx", "Fizetési határidő: 30 nap."),
                 ("szerzodes_v2.docx", "Fizetési határidő: 60 nap.")]
        model = ScriptedModel(textual, textual)
        result = self.run_task(model, texts=texts)
        self.assertTrue(result["text_only"])
        self.assertIsNone(result["error"])
        self.assertEqual((result["steps"], result["tables"]), ([], []))
        self.assertEqual(result["plan"]["not_covered"],
                         ["A változástérkép és a szövegjavaslatok szöveges rész."])
        # the retry was asked for steps first, with what to do
        self.assertIn('empty "steps" list', model.calls[1]["user"])
        # a second reply with steps wins
        model = ScriptedModel(textual, plan(step("osszesites", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, texts=texts)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertFalse(result["text_only"])
        # no documents, or nothing named as text: the plan stays unusable
        for kwargs, reply in (({}, textual), ({"texts": texts}, plan())):
            with self.subTest(texts=bool(kwargs), reply=reply):
                result = self.run_task(ScriptedModel(reply, reply), **kwargs)
                self.assertEqual(result["error"]["code"], "plan_invalid")
                self.assertFalse(result["text_only"])

    def test_x20_document_comparisons_are_not_recast_as_table_steps(self):
        textual = plan(not_covered=["Differences and drafting suggestions in the contracts."])
        texts = [("contract_v2.docx", "Payment is due in 30 days."),
                 ("contract_v3.docx", "Payment is due in 60 days.")]
        requests = (
            "Review the two contracts and list every change.",
            "Prüfe und vergleiche die zwei Verträge; liste alle Änderungen auf.",
            "Ellenőrizd és hasonlítsd össze a két szerződést; sorold fel a változásokat.",
        )
        for request in requests:
            with self.subTest(request=request):
                model = ScriptedModel(textual, textual)
                result = office_agent.run(request, self.store, "WORK PACK", texts, model=model,
                                          lang="English", methods=False, rules=False)
                self.assertTrue(result["text_only"])
                self.assertEqual((result["steps"], result["tables"]), ([], []))
                self.assertIsNone(result["error"])

    def test_a_presentation_of_tables_alone_is_planned_from_steps(self):
        """.161 deck run: "make a presentation of Q4 sales" over a CSV alone (no document
        text): the planner left the steps empty ("the box fills the template"), the plan
        was kept for the prose writer, which had no text to write from and failed. With
        no document text and a table holding rows, the empty plan is asked again; with
        document text it stays the writer's answer."""
        empty = plan()
        model = ScriptedModel(empty, plan(step("osszesites", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, prose=True)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIn('empty "steps" list', model.calls[1]["user"])
        texts = [("vazlat.txt", "A negyedév fő üzenetei.")]
        result = self.run_task(ScriptedModel(empty), prose=True, texts=texts)
        self.assertIsNone(result["error"])
        self.assertEqual(result["steps"], [])

    def test_a_refused_query_is_shown_to_the_analyst_and_corrected(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT nincs FROM szamla"),
                              "```sql\nSELECT count(*) AS n FROM szamla\n```")
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["steps"][0]["attempts"], 2)
        self.assertEqual(result["steps"][0]["sql"], "SELECT count(*) AS n FROM szamla")
        self.assertIn("no such column: nincs", model.calls[2]["user"])
        self.assertIn("szamla: _row, cikk, koltseghely, osszeg", model.calls[2]["user"])
        self.assertNotIn("refused before", model.calls[2]["user"])
        self.assertEqual(len(model.calls[2]["history"]), 2)
        self.assertEqual([entry["error"] is None for entry in result["trace"]], [False, True])

    def test_the_same_refused_query_again_is_pointed_out(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT nincs FROM szamla"), sql("SELECT nincs FROM szamla"),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model)
        self.assertEqual(result["steps"][0]["attempts"], 3)
        self.assertIn("refused before", model.calls[3]["user"])

    def test_a_misspelt_name_is_corrected_without_the_model(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT s.koltseghelly, 'koltseghelly' AS t FROM szamlak s"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(model.calls), 2)
        done = result["steps"][0]
        self.assertEqual(done["sql"], "SELECT s.koltseghely, 'koltseghelly' AS t FROM szamla s")
        self.assertEqual(done["respelt"], ["szamlak -> szamla", "koltseghelly -> koltseghely"])

    def test_a_comma_before_union_is_corrected_without_the_model(self):
        """X33: UC04's matrix was refused 4 times for `... AS javaslat,` before UNION ALL;
        asked again with the error, qwen4 sent the same query back."""
        model = ScriptedModel(plan(step("matrix", output=True)),
                              sql("SELECT 'a' AS pont, 1 AS sorrend, UNION ALL "
                                  "SELECT 'b', 2, UNION ALL SELECT 'c', 3 ORDER BY sorrend"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(model.calls), 2)
        done = result["steps"][0]
        self.assertEqual((done["rows"], done["attempts"]), (3, 1))
        self.assertNotIn("2, UNION", done["sql"])
        self.assertEqual(done["respelt"], ["syntax: a comma before UNION"])

    def test_a_postgres_values_matrix_is_corrected_without_the_model(self):
        """40/1 (AC1): on the .57 the UC04 matrix came as `FROM (VALUES ...) AS
        tema("pont", ...)` with `tema['pont']`; the model sent it back three times, the
        matrix failed and every step and control after it was skipped."""
        model = ScriptedModel(plan(step("matrix", output=True)),
                              sql("SELECT tema['pont'] AS \"pont\", tema.sorrend FROM "
                                  "(VALUES ('a', 1), ('b', 2)) AS tema(\"pont\", sorrend)"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(model.calls), 2)
        done = result["steps"][0]
        self.assertEqual((done["rows"], done["attempts"]), (2, 1))
        self.assertEqual(done["respelt"], [
            "syntax: a column written as tema['name']; "
            "a column list after the alias of a subquery (tema)"])

    def test_a_syntax_error_no_repair_helps_shows_where_it_stands(self):
        model = ScriptedModel(plan(step("matrix", output=True)),
                              sql("SELECT 'a' AS pont UNION ALL UNION ALL SELECT 'd'"),
                              sql("SELECT 'a' AS pont UNION ALL SELECT 'b'"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIn("syntax error", model.calls[2]["user"])
        self.assertIn("SQLite stopped at", model.calls[2]["user"])
        self.assertEqual(result["steps"][0]["respelt"], [])

    def test_a_query_cut_at_the_budget_is_asked_again_with_a_larger_one(self):
        cut = {"content": '{"sql": "SELECT \'a\' AS pont UNION ALL SELECT', "tokens": 3072,
               "cut": True}
        model = ScriptedModel(plan(step("osszesites", output=True)), cut,
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        first, again = model.calls[1:]
        self.assertEqual((again["user"], again["history"], again["num_predict"]),
                         (first["user"], None, office_agent.SQL_CUT_NUM_PREDICT))
        self.assertEqual(result["steps"][0]["attempts"], 1)

    def test_a_farther_wrong_name_gets_the_nearest_existing_one(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT koltseg FROM szamla"),
                              sql("SELECT koltseghely FROM szamlazas"),
                              sql("SELECT koltseghely FROM szamla"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["steps"][0]["respelt"], [])
        self.assertIn("koltseg does not exist; did you mean koltseghely or osszeg?",
                      model.calls[2]["user"])
        self.assertIn("Existing tables: szamla", model.calls[3]["user"])
        self.assertIn("did you mean szamla?", model.calls[3]["user"])

    def test_a_passing_model_server_error_is_tried_once_more(self):
        def failure():
            return urllib.error.HTTPError("http://model", 500, "Internal Server Error", {}, None)

        with mock.patch.object(office_agent, "MODEL_RETRY_SECONDS", 0):
            model = ScriptedModel(failure(), plan(step("darab", output=True)),
                                  sql("SELECT count(*) AS n FROM szamla"))
            result = self.run_task(model)
            self.assertEqual(result["status"], office_agent.DONE)
            self.assertEqual([call["error"] is None for call in result["model_calls"]],
                             [False, True, True])

            result = self.run_task(ScriptedModel(failure(), failure()))
            self.assertEqual(result["error"]["code"], "model_error")
            self.assertEqual(len(result["model_calls"]), 2)

    def test_ae9_a_call_past_its_time_out_is_not_a_model_out_of_reach(self):
        for error in (socket.timeout("timed out"),
                      urllib.error.URLError(socket.timeout("timed out"))):
            result = self.run_task(ScriptedModel(error))
            self.assertEqual(result["error"]["code"], "model_timeout")
            self.assertEqual(len(result["model_calls"]), 1)
        result = self.run_task(ScriptedModel(urllib.error.HTTPError(
            "http://model", 400, "Bad Request", {}, None)))
        self.assertEqual(result["error"]["code"], "model_error")

    def test_ae9_a_call_cut_short_by_the_task_s_time_is_its_time_limit(self):
        with mock.patch.object(office_agent, "MODEL_TIMEOUT", 600):
            result = self.run_task(ScriptedModel(socket.timeout("timed out")),
                                   limits=Limits(max_seconds=120))
        self.assertEqual(result["error"]["code"], "time_limit")

    def test_ae9_a_planner_prompt_past_the_context_is_asked_with_less_text(self):
        def too_long():
            body = io.BytesIO(b'{"error":"the prompt is longer than the context length '
                              b'currently available to the model"}')
            return urllib.error.HTTPError("http://model", 400, "Bad Request", {}, body)

        texts = [("hatter%d.txt" % n, str(n) * 7000) for n in range(4)]
        model = ScriptedModel(too_long(), plan(step("darab", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        with mock.patch.object(office_agent, "PLAN_TEXT_FILE_CHARS", 8000), \
                mock.patch.object(office_agent, "PLAN_TEXT_TOTAL_CHARS", 40000):
            result = self.run_task(model, texts=texts)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["plan_texts"], "shared")
        self.assertNotIn("[... cut", model.calls[0]["user"])
        self.assertIn("0" * 6000 + "\n[... cut: 6000 of 7000", model.calls[1]["user"])

        # no smaller text and no extracted items: the task says what happened
        result = self.run_task(ScriptedModel(too_long()), texts=[("rovid.txt", "Rövid.")])
        self.assertEqual(result["error"]["code"], "model_context")

    def test_a_crashed_model_runner_is_waited_for_and_tried_twice_more(self):
        """UC04 (.51): the model server's runner crashed under memory pressure; the one
        step of the task must not end it without a result."""
        def crash(text=b"model runner has unexpectedly stopped, this may be due to resource "
                       b"limitations"):
            return urllib.error.HTTPError("http://model", 500, "Internal Server Error", {},
                                          io.BytesIO(b'{"error":"%s"}' % text))

        eof = b"an error was encountered while running the model: unexpected EOF"

        class Cancel(threading.Event):
            def __init__(self):
                super().__init__()
                self.waits = []

            def wait(self, timeout=None):
                self.waits.append(timeout)
                return False

        cancel = Cancel()
        model = ScriptedModel(plan(step("darab", output=True)), crash(), crash(eof),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, cancel=cancel)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(cancel.waits, [office_agent.RUNNER_RETRY_SECONDS] * 2)
        result = self.run_task(ScriptedModel(crash(), crash(), crash()), cancel=Cancel())
        self.assertEqual(result["error"]["code"], "model_error")
        self.assertEqual(len(result["model_calls"]), 3)

    def test_a_reply_stopped_in_a_loop_is_tried_at_a_low_temperature_and_another_seed(self):
        # .51 (P1): 0.3 (was 0.7) at another fixed seed, with a rule against repeating
        loop = urllib.error.HTTPError("http://model", 500, "Internal Server Error", {}, io.BytesIO(
            b'{"error":"prediction aborted, token repeat limit reached"}'))
        with mock.patch.object(office_agent, "MODEL_RETRY_SECONDS", 0), \
                mock.patch.object(llm, "SEED", 4242), mock.patch.object(llm, "SAMPLING", {}), \
                mock.patch.object(llm, "TEMPERATURE", 0.0):
            model = ScriptedModel(loop, plan(step("darab", output=True)),
                                  sql("SELECT count(*) AS n FROM szamla"))
            result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        retry = {"temperature": 0.3, "seed": 4242 + 7919}
        self.assertEqual([call["sampling"] for call in model.calls], [None, retry, None])
        self.assertNotIn(llm.REPEAT_RETRY_RULE, model.calls[0]["system"])
        self.assertTrue(model.calls[1]["system"].endswith(llm.REPEAT_RETRY_RULE))
        self.assertNotIn(llm.REPEAT_RETRY_RULE, model.calls[2]["system"])
        # the audit, call by call
        self.assertEqual([(c["temperature"], c["seed"], c.get("retry"))
                          for c in result["model_calls"]],
                         [(0.0, 4242, None), (0.3, 4242 + 7919, "repeat_limit"),
                          (0.0, 4242, None)])
        self.assertEqual(result["sampling"], {"temperature": 0.0, "seed": 4242, "calls": 3,
                                              "other": [{"temperature": 0.3,
                                                         "seed": 4242 + 7919, "calls": 1}]})

    def test_the_loop_retry_temperature_stays_at_most_0_3(self):
        self.assertEqual(llm.parse_retry_temperature(None), (0.3, None))
        self.assertEqual(llm.parse_retry_temperature("0"), (0.0, None))
        for raw in ("0.7", "-0.1", "warm", "nan"):
            value, error = llm.parse_retry_temperature(raw)
            self.assertEqual(value, 0.3)
            self.assertTrue(error)

    def test_the_loop_retry_takes_no_seed_when_seeds_are_off(self):
        with mock.patch.object(llm, "SEED", None), mock.patch.object(llm, "SAMPLING", {}):
            self.assertEqual(llm.retry_seed(1), {})
        with mock.patch.object(llm, "SEED", None), \
                mock.patch.object(llm, "SAMPLING", {"seed": 5}):
            self.assertEqual(llm.retry_seed(1), {"seed": 5 + 7919})

    def test_a_sampling_override_reaches_the_model_server_options(self):
        sent = {}

        def urlopen(request, timeout=None):
            sent.update(json.loads(request.data.decode("utf-8")))
            return io.BytesIO(json.dumps({"message": {"content": "{}"}}).encode("utf-8"))

        with mock.patch.object(llm.urllib.request, "urlopen", urlopen):
            llm._chat_call("sys", "user", stream=False, sampling={"temperature": 0.7})
        self.assertEqual(sent["options"]["temperature"], 0.7)

    def test_a_model_server_error_keeps_what_the_server_said(self):
        failure = urllib.error.HTTPError("http://model", 400, "Bad Request", {},
                                         io.BytesIO(b'{"error":"invalid format"}'))
        result = self.run_task(ScriptedModel(failure))
        self.assertEqual(result["error"]["code"], "model_error")
        self.assertIn('HTTP Error 400: Bad Request ({"error":"invalid format"})',
                      result["error"]["message"])

    def test_an_ambiguous_column_gets_the_tables_that_have_it(self):
        self.store.load("arak", ["Cikk", "Ár"], [["A-1", 2]], source={"file": "arak.xlsx"})
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT cikk, ar FROM szamla s JOIN arak a ON s.cikk = a.cikk"),
                              sql("SELECT _row FROM szamla s JOIN arak a ON s.cikk = a.cikk"),
                              sql("SELECT s.cikk FROM szamla s JOIN arak s ON s.cikk = s.cikk"),
                              sql("SELECT s.cikk, a.ar FROM szamla s JOIN arak a "
                                  "ON s.cikk = a.cikk"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        column, row, alias = (call["user"] for call in model.calls[2:5])
        self.assertIn("cikk is a column of szamla and arak: write it with the alias", column)
        self.assertNotIn("source row number", column)
        self.assertIn("_row is a column of szamla and arak", row)
        self.assertIn("e.g. a._row AS a_row", row)
        self.assertIn("The alias s stands for more than one table", alias)

    def test_a_qualified_missing_column_gets_the_table_of_its_alias(self):
        self.store.load("arak", ["Cikk", "Ár"], [["A-1", 2]], source={"file": "arak.xlsx"})
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT s.ar FROM szamla s JOIN arak a ON s.cikk = a.cikk"),
                              sql("WITH t AS (SELECT cikk, 0 AS jovairas FROM szamla) "
                                  "SELECT t.cikk, a.jovairas FROM t JOIN arak AS a "
                                  "ON t.cikk = a.cikk"),
                              sql("SELECT s.cikk, a.ar FROM szamla s JOIN arak a "
                                  "ON s.cikk = a.cikk"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        other, subquery = (call["user"] for call in model.calls[2:4])
        self.assertIn("s stands for szamla, which has no column ar.", other)
        self.assertIn("ar is a column of arak.", other)
        self.assertIn("a stands for arak, which has no column jovairas.", subquery)
        self.assertIn("jovairas is a name this query gives (AS jovairas)", subquery)

    def test_a_failed_step_skips_the_steps_built_on_it_only(self):
        model = ScriptedModel(
            plan(step("tetelek"), step("osszesites", uses=["tetelek"], output=True),
                 step("darab", output=True, title="Darab")),
            sql("SELECT nincs FROM szamla"), sql("DELETE FROM szamla"),
            sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, limits=Limits(sql_attempts=2))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual([s["status"] for s in result["steps"]], ["failed", "skipped", "done"])
        self.assertIn("tetelek", result["steps"][1]["error"])
        self.assertEqual([table["name"] for table in result["tables"]], ["Darab"])
        self.assertIn("Not computed:", result["text"])

    def test_the_model_call_limit_stops_the_task_and_keeps_what_is_done(self):
        model = ScriptedModel(plan(step("darab", output=True), step("tobbi", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, limits=Limits(max_model_calls=2))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "model_call_limit")
        self.assertEqual([s["status"] for s in result["steps"]], ["done", "skipped"])
        self.assertEqual(len(model.calls), 2)

    def test_the_time_limit_stops_before_the_next_model_call(self):
        clock = FakeClock()
        model = ScriptedModel(plan(step("a"), step("b", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"),
                              clock=clock, tick=1000.0)
        result = self.run_task(model, limits=Limits(max_seconds=1500), clock=clock)
        self.assertEqual(result["error"]["code"], "time_limit")
        # K1: the output was not computed: the working step that was is the result
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual([(t["name"], t.get("working"), t["rows"]) for t in result["tables"]],
                         [("a", True, [[4]])])
        self.assertEqual([s["status"] for s in result["steps"]], ["done", "skipped"])
        self.assertEqual(result["seconds"], 2000.0)
        self.assertEqual([call["seconds"] for call in result["model_calls"]], [1000.0, 1000.0])
        self.assertEqual(model.calls[1]["timeout"], 500.0)

    def test_cancel_stops_between_model_calls(self):
        cancel = threading.Event()
        model = ScriptedModel(plan(step("a", output=True)),
                              on_call=lambda n: cancel.set())
        result = self.run_task(model, cancel=cancel)
        self.assertEqual(result["error"]["code"], "cancelled")
        self.assertEqual(len(model.calls), 1)

    def test_ak16_a_cancel_cuts_the_model_call_under_way(self):
        # the call runs under the task's abort event and its time left (the slot and GPU
        # waits included); the cut call is the cancel, not a model error
        cancel = threading.Event()
        seen = []

        def cut(number):
            seen.append((gpu_gate.abort_event(), gpu_gate.remaining()))
            cancel.set()
        model = ScriptedModel(llm.GenerationCancelled("generation cancelled"), on_call=cut)
        result = self.run_task(model, cancel=cancel, limits=Limits(max_seconds=120))
        self.assertEqual(result["error"]["code"], "cancelled")
        self.assertIs(seen[0][0], cancel)
        self.assertTrue(0 < seen[0][1] <= 120)
        self.assertIsNone(gpu_gate.abort_event())

    def test_ak16_a_step_past_its_own_bound_stops_the_task_with_what_is_done(self):
        clock = FakeClock()
        refused = sql("SELECT nincs FROM szamla")
        model = ScriptedModel(plan(step("a"), step("b", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"), refused, refused,
                              clock=clock, tick=400.0)
        result = self.run_task(model, limits=Limits(max_seconds=14400, step_seconds=600),
                               clock=clock)
        self.assertEqual(result["error"]["code"], "time_limit")
        self.assertIn("time limit of a step of 600 s", result["error"]["message"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual([s["status"] for s in result["steps"]], ["done", "failed"])
        self.assertEqual([(t["name"], t["rows"]) for t in result["tables"]], [("a", [[4]])])
        # b's bound began at 800: its second call had what was left of it
        self.assertEqual([call["timeout"] for call in model.calls[2:]], [600.0, 200.0])
        self.assertEqual(len(model.calls), 4)

    def test_a_failing_model_server_stops_the_task(self):
        model = ScriptedModel(OSError("connection refused"))
        result = self.run_task(model)
        self.assertEqual(result["error"]["code"], "model_error")
        self.assertIn("connection refused", result["model_calls"][0]["error"])

    def test_an_empty_result_from_full_tables_is_shown_back_once(self):
        empty = "SELECT cikk FROM szamla WHERE koltseghely = 'gyartas'"
        model = ScriptedModel(plan(step("lista", output=True)), sql(empty), sql(empty))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["steps"][0]["rows"], 0)
        self.assertIn("returned no rows", model.calls[2]["user"])
        self.assertEqual(len(result["trace"]), 1)

        self.store.close()
        self.setUp()
        fixed = "SELECT cikk FROM szamla WHERE koltseghely = 'Gyártás'"
        result = self.run_task(ScriptedModel(plan(step("lista", output=True)), sql(empty),
                                             sql(fixed)))
        self.assertEqual(result["steps"][0]["rows"], 2)
        self.assertEqual(result["tables"][0]["table"], "lista")
        self.assertEqual([entry["name"] for entry in self.store.catalog()], ["szamla", "lista"])
        self.assertEqual(len(result["trace"]), 2)

    def test_an_empty_request_does_not_run(self):
        with self.assertRaises(office_agent.AgentError):
            office_agent.run("  ", self.store, "", model=ScriptedModel())


ALL_ROWS = "SELECT _row, cikk, koltseghely, osszeg FROM szamla"
TOTAL_CONTROL = ("SELECT t, s, t - s AS diff FROM (SELECT (SELECT sum(osszeg) FROM osszesites) "
                 "AS t, (SELECT sum(osszeg) FROM (SELECT DISTINCT cikk, koltseghely, osszeg "
                 "FROM szamla)) AS s) WHERE abs(t - s) > 0.5")
CONTROL = {"name": "osszeg_egyezik", "rule": "The summary adds up to the unique rows.",
           "uses": ["osszesites", "szamla"]}


def two_steps(**extra):
    return plan(step("tetelek", "unique rows"),
                step("osszesites", "sum per cost centre", uses=["tetelek"], output=True,
                     title="Költséghelyek"), **extra)


def controls(**queries):
    return json.dumps({"controls": [{"name": name, "sql": query}
                                    for name, query in queries.items()]})


class InputsAndControlsTest(StoreCase):
    def test_a_foreign_script_in_the_plan_controls_and_steps_is_marked(self):
        # 19/1: qwen4 wrote "同理" into a control and "判定" into an assumption (r2 UC03, UC31)
        control = dict(CONTROL, rule="A lejárt képzések száma\u540c\u7406 megegyezik.")
        model = ScriptedModel(
            plan(step("tetelek", "egyedi sorok,\u4ee5\u53ca a duplikált nélkül"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True,
                      title="Költséghelyek"),
                 summary="Költség költséghelyenként,\u4ee5\u53ca ellenőrzés.",
                 assumptions=["Az elavultság\u5224\u5b9ahoz a mai napot vesszük.",
                              "A partner neve \u5317\u4eac Kft., ahogy a szerződés írja."],
                 controls=[control]),
            sql(BASE), sql(SUMMARY), controls(osszeg_egyezik=TOTAL_CONTROL))
        result = self.run_task(model, texts=[("szerzodes.docx", "Partner: \u5317\u4eac Kft.")])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["plan"]["summary"], "Költség költséghelyenként, […] ellenőrzés.")
        self.assertEqual(result["plan"]["assumptions"], [
            "Az elavultság […] hoz a mai napot vesszük.",
            "A partner neve \u5317\u4eac Kft., ahogy a szerződés írja.",
            "Megjegyzés: a válaszból 4, nem a válasz nyelvén írt részt kihagytam (jele: […])."])
        self.assertEqual(result["controls"][0]["rule"], "A lejárt képzések száma […] megegyezik.")
        self.assertEqual(result["steps"][0]["task"], "egyedi sorok, […] a duplikált nélkül")
        self.assertEqual(result["foreign_marked"], 4)
        text = result["text"].replace("\u5317\u4eac", "")
        self.assertFalse(office_agent.answer_guard.has_foreign(text))
        self.assertIn("4, nem a válasz nyelvén írt részt kihagytam", result["text"])
        self.assertIn("száma […] megegyezik.: passed", result["text"])

        unchecked = office_agent.run(
            "Költség költséghelyenként, a címke legyen \u5408\u8ba1.", self.store, "", (),
            model=ScriptedModel(plan(step("osszesites", output=True),
                                     summary="Total\u5408\u8ba1"),
                                sql("SELECT count(*) AS n FROM szamla")),
            lang="Hungarian", methods=False, rules=False)
        self.assertEqual(unchecked["plan"]["summary"], "Total\u5408\u8ba1")
        self.assertEqual(unchecked["foreign_marked"], 0)

    def test_an_english_connective_in_the_plan_and_a_step_title_is_replaced(self):
        # test 9 (X40, UC14 Feladat mód): "however" in the Hungarian texts of a result
        model = ScriptedModel(
            plan(step("tetelek", "unique rows"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True,
                      title="Költséghelyek, however összesítve"),
                 summary="Költség költséghelyenként, however ellenőrzéssel.",
                 assumptions=["A szabály however egyértelmű.",
                              "A „however” szó a kérésben szerepel."]),
            sql(BASE), sql(SUMMARY))
        result = self.run_task(model)
        self.assertEqual(result["plan"]["summary"],
                         "Költség költséghelyenként, azonban ellenőrzéssel.")
        self.assertEqual(result["plan"]["assumptions"][:2], [
            "A szabály azonban egyértelmű.", "A „however” szó a kérésben szerepel."])
        self.assertEqual(result["steps"][1]["title"], "Költséghelyek, azonban összesítve")

    def test_a_misspelt_word_of_the_result_is_corrected_the_sources_stay(self):
        # test 10 (Z8, UC04 Feladat mód): "javintézkedések" in a task's texts; a chat
        # answer's spelling guard did not reach them. 40/5: the box fixes this word itself,
        # without a correction call
        model = ScriptedModel(
            plan(step("tetelek", "unique rows"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True,
                      title="Javintézkedések költséghelyenként"),
                 summary="A javintézkedések költsége."),
            sql(BASE), sql(SUMMARY))
        unknown = {"javintézkedések", "Javintézkedések", "Logisztika"}

        def rag(code, words, accept, hyphen):
            data = {"unknown": {word: [] for word in words if word in unknown}}
            return dict(data, hyphen={}) if hyphen else data
        with mock.patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "fix"}), \
                mock.patch.object(spelling, "_rag_call", side_effect=rag):
            result = self.run_task(model)
        self.assertEqual(result["plan"]["summary"], "A javító intézkedések költsége.")
        self.assertEqual(result["steps"][1]["title"], "Javító intézkedések költséghelyenként")
        self.assertEqual(result["tables"][0]["rows"], [["Gyártás", 150], ["Logisztika", 30]])
        self.assertNotEqual(result["model_calls"][-1]["role"], "spelling")
        self.assertIn("javintézkedések", result["spelling"]["fixed"])
        # off: no check, no call
        model = ScriptedModel(
            plan(step("osszesites", "sum", output=True, title="Javintézkedések")), sql(SUMMARY))
        with mock.patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "off"}), \
                mock.patch.object(spelling, "_rag_call", side_effect=AssertionError):
            result = self.run_task(model)
        self.assertEqual(result["steps"][0]["title"], "Javintézkedések")
        self.assertNotIn("spelling", result)

    def test_a_misspelt_word_of_a_control_s_rule_is_corrected(self):
        # 40/5 (AC6, UC20 .57): "Referencia-shűrés" was left in a control's text
        control = dict(CONTROL, rule="A Referencia-shűrés után az összeg egyezik.")
        model = ScriptedModel(
            two_steps(controls=[control]), sql(BASE), sql(SUMMARY),
            controls(osszeg_egyezik=TOTAL_CONTROL),
            {"content": json.dumps({"shűrés": "szűrés"}, ensure_ascii=False)})

        def rag(code, words, accept, hyphen):
            data = {"unknown": {word: ["szűrés"] for word in words if word == "shűrés"}}
            return dict(data, hyphen={}) if hyphen else data
        with mock.patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "fix"}), \
                mock.patch.object(spelling, "_rag_call", side_effect=rag):
            result = self.run_task(model)
        self.assertEqual(result["controls"][0]["rule"],
                         "A Referencia-szűrés után az összeg egyezik.")
        self.assertEqual(result["model_calls"][-1]["role"], "spelling")

    def test_an_english_word_in_a_question_and_its_options_is_replaced(self):
        # test 9, .50 (UC16): "mikor planned pótolni" in a question the user answers
        model = ScriptedModel(
            plan(step("tetelek", "unique rows"),
                 step("osszesites", "sum per cost centre", uses=["tetelek"], output=True),
                 questions=[{"name": "potlas", "question": "A tanúsítványt mikor planned "
                                                           "pótolni?",
                             "options": ["A projekt előtt planned pótolni", "Nem pótolják"],
                             "default": "A projekt előtt planned pótolni",
                             "basis": "", "why": "A lejárat számít."}]),
            sql(BASE), sql(SUMMARY))
        result = self.run_task(model)
        question = result["questions"][0]
        self.assertEqual(question["question"], "A tanúsítványt mikor tervezett pótolni?")
        self.assertEqual(question["options"], ["A projekt előtt tervezett pótolni",
                                               "Nem pótolják", "Egyik sem"])
        self.assertEqual(question["default"], "A projekt előtt tervezett pótolni")

    def test_an_input_the_pack_lacks_is_named_and_the_rest_is_computed(self):
        """K1: a need no source holds no longer stops the task before computing: it is an
        open point, every later prompt says nothing may stand in for it, the steps run and
        the result is partial (data_missing)."""
        for found in ("szamla.mennyiseg", "", "szamla.mennyiseg WHERE tipus = 'db'",
                      "szamla.osszeg (tipus='a', honap='09'), szamla.mennyiseg (honap='09')"):
            with self.subTest(found=found):
                lacking = two_steps(needs=[
                    {"data": "amount", "found": "szamla.osszeg"},
                    {"data": "quantity", "found": found}])
                model = ScriptedModel(lacking, lacking, sql(BASE), sql(SUMMARY))
                result = self.run_task(model)
                self.assertEqual(result["status"], office_agent.PARTIAL)
                self.assertEqual(result["error"]["code"], "data_missing")
                self.assertIn("quantity", result["error"]["message"])
                # R-K6: shown back to the planner once before it counts as missing
                self.assertEqual([call["role"] for call in result["model_calls"]],
                                 ["plan", "plan", "sql", "sql"])
                self.assertIn("finds no source for these needs of your plan: quantity",
                              model.calls[1]["user"])
                self.assertEqual([s["status"] for s in result["steps"]], ["done", "done"])
                self.assertEqual(result["tables"][0]["rows"],
                                 [["Gyártás", 150], ["Logisztika", 30]])
                points = [(q["question"], q["status"]) for q in result["questions"]
                          if q.get("kind") == "missing_input"]
                # the engine's detail on a column that does not exist is for the trace
                self.assertEqual(points, [("quantity", "assumed")])
                for call in model.calls[2:]:
                    self.assertIn("MISSING INPUTS", call["user"])
                    self.assertIn("- quantity", call["user"])
                self.assertNotIn("MISSING INPUTS", model.calls[0]["user"])

    def test_a_need_named_wrong_is_found_on_the_second_look(self):
        """R-K6 (12-03 test, empty results): a reference date the request states, or a
        column named with a typo, is not a missing input once the planner looks again."""
        lacking = two_steps(needs=[{"data": "amount", "found": "szamla.osszeg"},
                                   {"data": "reference date", "found": ""}])
        named = two_steps(needs=[{"data": "amount", "found": "szamla.osszeg"},
                                 {"data": "reference date", "found": "the request"}])
        model = ScriptedModel(lacking, named, sql(BASE), sql(SUMMARY))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertIn("reference date", model.calls[1]["user"])
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "plan", "sql", "sql"])
        self.assertNotIn("MISSING INPUTS", model.calls[2]["user"])
        # an unusable second reply keeps the first plan, and its missing input
        model = ScriptedModel(lacking, "no json", sql(BASE), sql(SUMMARY))
        result = self.run_task(model)
        self.assertEqual(result["error"]["code"], "data_missing")
        self.assertEqual(result["status"], office_agent.PARTIAL)

    def test_the_source_row_number_is_an_input_the_pack_holds(self):
        """R-K6: `table._row` (the source row the description lists) is no missing input,
        nor is a column named with the value it holds (`table.column: 0.65`)."""
        model = ScriptedModel(two_steps(needs=[{"data": "row", "found": "szamla._row"},
                                               {"data": "amount",
                                                "found": "szamla.osszeg: 1200"}]),
                              sql(BASE), sql(SUMMARY))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "sql", "sql"])

    def test_a_need_no_source_holds_is_an_open_point_for_a_task_with_a_sample(self):
        for sample in (True, False):
            with self.subTest(sample=sample):
                lacking = two_steps(needs=[{"data": "amount", "found": "szamla.osszeg"},
                                           {"data": "the quantity", "found": ""}])
                # without a sample the planner looks once more first (R-K6)
                model = ScriptedModel(*([lacking] if sample else [lacking, lacking]),
                                      sql(BASE), sql(SUMMARY))
                result = self.run_task(model, sample=sample)
                points = [q for q in result["questions"] if q.get("kind") == "missing_input"]
                self.assertEqual([(q["question"], q["status"], q["default"]) for q in points],
                                 [("the quantity", "assumed", None)])
                self.assertEqual(result["tables"][0]["rows"], [["Gyártás", 150], ["Logisztika", 30]])
                self.assertIn("Not found in the files", result["text"])
                self.assertEqual([c["role"] for c in result["model_calls"]],
                                 ["plan", "sql", "sql"] if sample else
                                 ["plan", "plan", "sql", "sql"])
                if not sample:
                    # K1: without a sample the result says it is not complete
                    self.assertEqual(result["status"], office_agent.PARTIAL)
                    self.assertEqual(result["error"]["code"], "data_missing")
                    continue
                self.assertEqual(result["status"], office_agent.DONE)
                self.assertIsNone(result["error"])

    def test_a_request_for_data_no_file_holds_asks_back_when_nothing_is_computed(self):
        """W3 (T03): the request asks for data no file holds; the steps, run without it,
        compute nothing (a failed query, no row): the task asks what the user meant
        instead of ending with no result. Once, and only where it may ask."""
        lacking = plan(step("kotber", "penalties of 2025", output=True, title="Kötbérek"),
                       needs=[{"data": "a 2025-ös beszállítói kötbérek", "found": ""}])
        broken = sql("SELECT kotber FROM szamla")
        no_row = sql("SELECT cikk, osszeg FROM szamla WHERE 0")
        one = Limits(sql_attempts=1)
        for name, reply in (("failed query", broken), ("no row", no_row)):
            with self.subTest(name):
                result = self.run_task(ScriptedModel(lacking, lacking, reply), limits=one)
                self.assertEqual(result["status"], office_agent.QUESTION, result["error"])
                self.assertIsNone(result["error"])
                self.assertEqual(result["tables"], [])
                self.assertEqual(
                    [(q["name"], q["status"], q["kind"], q["question"]) for q in
                     result["questions"]],
                    [("missing_data", "open", "missing_input",
                      "A kiválasztott fájlokban nem találom: a 2025-ös beszállítói kötbérek. "
                      "Melyik adatra gondolt, vagy melyik fájl tartalmazza?")])
                self.assertIn("nem találok ki számot", result["questions"][0]["why"])
                self.assertIn("nothing is computed until they are answered", result["text"])

        english = office_agent.run("Penalties of 2025 per supplier", self.store, "", (),
                                   model=ScriptedModel(lacking, lacking, broken), lang="English",
                                   methods=False, rules=False, limits=one)
        self.assertEqual(english["questions"][0]["question"],
                         "The selected files do not hold: a 2025-ös beszállítói kötbérek. "
                         "Which data did you mean, or which file holds it?")

        # answered once, past the question rounds (assume), or computed in part: as before
        answered = [{"name": "missing_data", "question": "?", "answer": "a 2024-es"}]
        for kwargs in ({"answered": answered}, {"ask": office_agent.ASK_ASSUME},
                       {"ask": office_agent.ASK_UNATTENDED}, {"sample": True}):
            with self.subTest(**{key: str(value) for key, value in kwargs.items()}):
                replies = [lacking] if kwargs.get("sample") else [lacking, lacking]
                result = self.run_task(ScriptedModel(*replies, broken), limits=one, **kwargs)
                self.assertNotEqual(result["status"], office_agent.QUESTION)
                self.assertEqual(result["tables"], [])
                self.assertNotIn("missing_data", [q["name"] for q in result["questions"]])
        computed = self.run_task(ScriptedModel(lacking, lacking,
                                               sql("SELECT cikk, osszeg FROM szamla")),
                                 limits=one)
        self.assertEqual(computed["status"], office_agent.PARTIAL)
        self.assertEqual(computed["error"]["code"], "data_missing")

    def test_a_planner_that_asks_without_steps_reaches_the_user_as_a_question(self):
        """W3 (T03, qwen4 on 12-06): for data no file holds the planner asks back with an
        empty steps list. That is a question to the user, not a broken plan
        (plan_invalid, "the task produced no result")."""
        asking = plan(
            needs=[{"data": "Havi számlázott összegek (2025)", "found": ""}],
            questions=[{"name": "szamlak", "question": "Hol találhatók a 2025-ös számlák?",
                        "options": ["Csatolom a számlatáblát"], "default": "",
                        "why": "Enélkül nincs miből számolni."}],
            summary="A kimutatás nem készíthető el a kiválasztott fájlokból.")
        result = self.run_task(ScriptedModel(asking, asking))
        self.assertEqual(result["status"], office_agent.QUESTION, result["error"])
        self.assertIsNone(result["error"])
        self.assertEqual([(q["name"], q["status"]) for q in result["questions"]
                          if q.get("kind") != "missing_input"], [("szamlak", "open")])
        self.assertEqual([call["role"] for call in result["model_calls"]], ["plan", "plan"])
        # only unfound needs: the engine asks which data was meant
        lacking = plan(needs=[{"data": "a 2025-ös számlák", "found": ""}])
        result = self.run_task(ScriptedModel(lacking, lacking))
        self.assertEqual(result["status"], office_agent.QUESTION, result["error"])
        self.assertEqual([q["name"] for q in result["questions"]], ["missing_data"])
        # past the question rounds it ends without a result, with the reason
        result = self.run_task(ScriptedModel(asking, asking), ask=office_agent.ASK_ASSUME)
        self.assertEqual(result["status"], office_agent.FAILED)
        self.assertEqual(result["error"]["code"], "data_missing")
        # an empty plan that neither asks nor lacks anything is still no plan
        with self.assertRaises(office_agent._BadReply):
            parse_plan(plan(), ["szamla"])

    def test_inputs_named_by_header_document_or_near_name_are_found(self):
        model = ScriptedModel(two_steps(needs=[
            {"data": "amount", "found": "szamla.Összeg (net)"},
            {"data": "cost centre", "found": "szamla.koltseghelyek"},
            {"data": "rule", "found": "szabaly.docx"},
            {"data": "sheet", "found": "szamla.xlsx"},
            {"data": "unit", "found": "szamla.(HUF)"},
            {"data": "share", "found": "szamla.%"},
            {"data": "monthly amount", "found": "szamla.osszeg WHERE honap='2026-09' AND x='y'"},
            {"data": "amount above", "found": "szamla.osszeg>=1000"},
            {"data": "typed amount", "found": "szamla.osszeg (tipus='a', honap='09'), "
                                              "szamla.koltseghely"},
            {"data": "monthly sum", "found": "szamla.osszeg (honap='2026-10')"},
            {"data": "listed", "found": "szamla.osszeg IN ('a', 'b')"}]), sql(BASE), sql(SUMMARY))
        result = self.run_task(model, texts=[("szabaly.docx", "A duplikált sort ki kell hagyni.")])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(result["needs"]), 11)

    def test_a_passing_control_is_reported_after_its_refused_query_is_corrected(self):
        model = ScriptedModel(two_steps(controls=[CONTROL]), sql(BASE), sql(SUMMARY),
                              controls(osszeg_egyezik=TOTAL_CONTROL.replace("sum(osszeg) FROM "
                                                                            "osszesites",
                                                                            "sum(osszegek) FROM "
                                                                            "osszesites", 1)),
                              controls(osszeg_egyezik=TOTAL_CONTROL))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "sql", "sql", "check", "check"])
        self.assertIn("osszesites: koltseghely, osszeg", model.calls[4]["user"])
        self.assertEqual([(c["name"], c["status"], c["rows"]) for c in result["controls"]],
                         [("osszeg_egyezik", "passed", 0)])
        self.assertIn("The summary adds up to the unique rows.: passed", result["text"])
        self.assertIn("RESULTS:", model.calls[3]["user"])

    def test_a_failed_control_corrects_the_step_and_recomputes_the_ones_built_on_it(self):
        fix = json.dumps({"cause": "The duplicate row was kept.",
                          "fixes": [{"kind": "step", "name": "tetelek", "sql": BASE}]})
        model = ScriptedModel(two_steps(controls=[CONTROL]), sql(ALL_ROWS), sql(SUMMARY),
                              controls(osszeg_egyezik=TOTAL_CONTROL), fix)
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIsNone(result["error"])
        self.assertEqual(result["tables"][0]["rows"], [["Gyártás", 150], ["Logisztika", 30]])
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "sql", "sql", "check", "fix"])
        reviewer = model.calls[4]["user"]
        self.assertIn("FAILED CONTROLS", reviewer)
        self.assertIn("SQL: %s" % ALL_ROWS, reviewer)
        self.assertIn("210 | 180 | 30", reviewer)
        self.assertEqual(result["controls"][0]["status"], "passed")
        self.assertEqual(result["fixes"][0]["cause"], "The duplicate row was kept.")
        self.assertEqual([(f["kind"], f["name"], f["sql_before"], f["sql"], f["error"])
                          for f in result["fixes"][0]["fixes"]],
                         [("step", "tetelek", ALL_ROWS, BASE, None)])
        self.assertEqual([(s["name"], s["status"], s["sql"]) for s in result["steps"]],
                         [("tetelek", "done", BASE), ("osszesites", "done", SUMMARY)])

    def test_ak16_a_correction_round_past_its_bound_keeps_the_tables_as_they_were(self):
        # test 21: a task stood 53 minutes in "Correcting a step"
        clock = FakeClock()
        fix = json.dumps({"cause": "The duplicate row was kept.",
                          "fixes": [{"kind": "step", "name": "tetelek", "sql": BASE}]})
        model = ScriptedModel(two_steps(controls=[CONTROL]), sql(ALL_ROWS), sql(SUMMARY),
                              controls(osszeg_egyezik=TOTAL_CONTROL), fix,
                              clock=clock, tick=400.0)
        result = self.run_task(model, limits=Limits(max_seconds=14400, fix_seconds=300),
                               clock=clock)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "time_limit")
        self.assertIn("time limit of a correction round of 300 s", result["error"]["message"])
        self.assertEqual(model.calls[4]["timeout"], 300.0)
        self.assertEqual(result["tables"][0]["rows"], [["Gyártás", 150], ["Logisztika", 60]])
        self.assertEqual([(s["status"], s["sql"]) for s in result["steps"]],
                         [("done", ALL_ROWS), ("done", SUMMARY)])
        self.assertEqual(result["controls"][0]["status"], "failed")

    def test_a_control_that_still_fails_stops_the_task_and_keeps_the_tables(self):
        refused = json.dumps({"cause": "?", "fixes": [{"kind": "step", "name": "tetelek",
                                                       "sql": "SELECT nincs FROM szamla"}]})
        model = ScriptedModel(two_steps(controls=[CONTROL]), sql(ALL_ROWS), sql(SUMMARY),
                              controls(osszeg_egyezik=TOTAL_CONTROL), refused)
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "check_failed")
        self.assertIn("The summary adds up to the unique rows. (1 rows)", result["error"]["message"])
        self.assertEqual(result["tables"][0]["rows"], [["Gyártás", 150], ["Logisztika", 60]])
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "sql", "sql", "check", "fix"])
        first = result["fixes"][0]["fixes"][0]
        self.assertEqual((first["sql_before"], first["sql"]), (ALL_ROWS, "SELECT nincs FROM szamla"))
        self.assertIn("no such column", first["error"])
        self.assertEqual(result["steps"][0]["sql"], ALL_ROWS)
        self.assertIn("failed (1 rows break it)", result["text"])

    def test_a_failed_control_of_the_row_order_alone_does_not_stop_the_task(self):
        # X24: the content is complete; only its order is off
        rule = dict(CONTROL, rule="A költséghelyek ábécérendben, csökkenő sorrendben vannak.")
        order = ("SELECT koltseghely FROM osszesites WHERE koltseghely <> "
                 "(SELECT max(koltseghely) FROM osszesites) LIMIT 1")
        no_fix = json.dumps({"cause": "?", "fixes": []})
        model = ScriptedModel(two_steps(controls=[rule]), sql(BASE), sql(SUMMARY),
                              controls(osszeg_egyezik=order), no_fix, no_fix)
        result = self.run_task(model)
        self.assertEqual(result["controls"][0]["status"], "failed")
        self.assertNotEqual((result["error"] or {}).get("code"), "check_failed")
        self.assertTrue(task_checks.order_only(rule["rule"]))
        self.assertFalse(task_checks.order_only(
            "A sorok sorrendben vannak, és minden feltétel teljesül."))
        self.assertFalse(task_checks.order_only("A weekly_loss_ranking összege egyezik."))


CONTRACT = ("Szerződés. Az árak 2026. január 1-től 2,5%-kal emelkednek. "
            "Az ÁFA mértéke 27%.")


def extracted(*items):
    return json.dumps({"items": list(items)}, ensure_ascii=False)


def item(name, value, quote, unit="%", kind="parameter", document="szerzodes.docx"):
    return {"kind": kind, "subject": "", "name": name, "value": value, "value_text": "",
            "unit": unit, "valid_from": "", "quote": quote, "document": document}


def library():
    return office_methods.Library([
        office_methods.Method({
            "id": "cost_split", "version": 2, "title": "Cost per cost centre",
            "when": "costs are split by cost centre", "triggers": ["költséghely"],
            "rules": ["Sum the net amounts per cost centre."],
            "outputs": ["Cost centres: cost centre, amount"],
            "sql": ["GROUP BY the cost centre column."]}),
        office_methods.Method({
            "id": "oee", "version": 1, "title": "Overall equipment effectiveness",
            "when": "machine efficiency", "triggers": ["oee"],
            "rules": ["OEE = availability x performance x quality."]})])


class RuleSourcesTest(StoreCase):
    """A5: extracted rules, the method library, parameters and questions."""

    def test_a_need_naming_a_rule_of_the_documents_by_its_name_is_found(self):
        """R-K6: `document_rules.indexation_rate` names a rule (a row), not a column."""
        needs = [{"data": "indexation", "found": "document_rules.indexation_rate"},
                 {"data": "own rate", "found": "document_rules.sajat_rata"}]
        model = ScriptedModel(
            extracted(item("indexation_rate", 2.5, "Az árak 2026. január 1-től 2,5%-kal "
                                                   "emelkednek.")),
            plan(step("index", "read the indexation rate", uses=["document_rules"],
                      output=True), needs=needs,
                 parameters=[{"name": "sajat_rata", "value": 2, "unit": "", "source":
                              "assumption", "quote": ""}]),
            sql("SELECT value AS rate FROM document_rules WHERE name = 'indexation_rate'"))
        result = self.run_task(model, rules=True, texts=[("szerzodes.docx", CONTRACT)])
        self.assertEqual(result["status"], office_agent.DONE, result["error"])
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["extract", "plan", "sql"])

    def test_document_rules_are_kept_only_when_their_quote_and_number_are_in_the_text(self):
        model = ScriptedModel(
            extracted(item("indexation_rate", 2.5, "Az árak 2026. január 1-től 2,5%-kal "
                                                   "emelkednek."),
                      item("vat_rate", 25, "Az ÁFA mértéke 27%."),
                      item("discount", 2, "A kedvezmény 2%.")),
            plan(step("index", "read the indexation rate", uses=["document_rules"],
                      output=True)),
            sql("SELECT value AS rate FROM document_rules WHERE name = 'indexation_rate'"))
        result = self.run_task(model, rules=True, texts=[("szerzodes.docx", CONTRACT)])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([(row["name"], row["value"], row["unit"])
                          for row in result["extraction"]["items"]],
                         [("indexation_rate", 0.025, "fraction")])
        self.assertEqual([entry["reason"] for entry in result["extraction"]["rejected"]],
                         ["the value is not written in the quote",
                          "the quote is not in the documents"])
        self.assertEqual(result["tables"][0]["rows"], [[0.025]])
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["extract", "plan", "sql"])
        extractor, planner, analyst = model.calls
        self.assertIn("DOCUMENT szerzodes.docx:\n" + CONTRACT, extractor["user"])
        self.assertIn("in the table document_rules", planner["system"])
        self.assertIn("TABLE document_rules (1 rows; documents, extracted rules)", planner["user"])
        self.assertIn("2,5%-kal", analyst["user"])

    def test_an_unreadable_extraction_is_noted_and_the_task_goes_on(self):
        model = ScriptedModel("not json", plan(step("darab", output=True)),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, rules=True, texts=[("szerzodes.docx", CONTRACT)])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["extraction"]["items"], [])
        self.assertIn("szerzodes.docx: the reply is not a JSON object",
                      result["extraction"]["notes"])
        self.assertNotIn("document_rules", model.calls[1]["system"])

    def test_the_planner_gets_the_suggested_methods_and_the_analyst_the_followed_ones(self):
        model = ScriptedModel(chosen("cost_split"),
                              plan(step("osszesites", output=True),
                                   methods=["cost_split", "nincs_ilyen"]),
                              sql(SUMMARY.replace("tetelek", "szamla")))
        result = self.run_task(model, methods=library())
        self.assertEqual(result["status"], office_agent.DONE)
        ref = {"id": "cost_split", "version": 2, "title": "Cost per cost centre"}
        self.assertEqual((result["methods"], result["methods_offered"]), ([ref], [ref]))
        self.assertIn("Methods: cost_split v2", result["text"])
        selector, planner, analyst = model.calls
        self.assertIn("THE REQUEST'S WORDS MATCH THE KEYWORDS OF: cost_split", selector["user"])
        self.assertIn('"methods"', planner["system"])
        self.assertIn("(3) the method library below", planner["system"])
        self.assertIn("- oee (v1): Overall equipment effectiveness", planner["user"])
        self.assertIn("METHOD cost_split v2", planner["user"])
        self.assertIn("Usual outputs:", planner["user"])
        self.assertNotIn("METHOD oee", planner["user"])
        self.assertIn("METHODS THE PLAN FOLLOWS:\nMETHOD cost_split v2", analyst["user"])
        self.assertIn("GROUP BY the cost centre column.", analyst["user"])

    def test_the_analyst_gets_the_suggested_methods_when_the_plan_names_none(self):
        model = ScriptedModel(chosen(), plan(step("osszesites", output=True)),
                              sql(SUMMARY.replace("tetelek", "szamla")))
        result = self.run_task(model, methods=library())
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["methods"], [])
        self.assertEqual([ref["id"] for ref in result["methods_offered"]], ["cost_split"])
        analyst = model.calls[2]["user"]
        self.assertIn("METHODS THE REQUEST SUGGESTS (the plan names none", analyst)
        self.assertIn("METHOD cost_split v2", analyst)
        self.assertNotIn("METHOD oee", analyst)

    def test_the_shipped_library_is_the_default_without_the_methods_on_trial(self):
        model = ScriptedModel(chosen("duplicates"),
                              plan(step("darab", output=True), methods=["oee", "duplicates"]),
                              sql("SELECT count(*) AS n FROM szamla"))
        result = self.run_task(model, methods=None)
        # the request asks for duplicates, but that method is still on trial
        self.assertEqual(result["methods_offered"], [])
        self.assertEqual(result["methods_selection"]["unknown"], ["duplicates"])
        self.assertEqual([method["id"] for method in result["methods"]], ["oee"])
        self.assertEqual(result["method_errors"], [])

    def test_parameters_are_checked_stored_and_the_callers_values_win(self):
        model = ScriptedModel(
            plan(step("ertekek", output=True), parameters=[
                {"name": "arfolyam", "value": 390, "unit": "HUF", "source": "request",
                 "quote": "Költség költséghelyenként"},
                {"name": "afa", "value": "27", "unit": "%", "source": "document",
                 "quote": "az áfa mértéke 27%"},
                {"name": "kuszob", "value": 1000, "source": "request",
                 "quote": "a küszöb ezer forint"},
                {"name": "datum", "value": "2026-10-31", "source": "méret"}]),
            sql("SELECT (SELECT value FROM task_parameters WHERE name = 'afa') AS afa, "
                "(SELECT value FROM task_parameters WHERE name = 'arfolyam') AS arfolyam, "
                "(SELECT value_text FROM task_parameters WHERE name = 'datum') AS datum"))
        result = self.run_task(model, params={"arfolyam": 400},
                               texts=[("szerzodes.docx", CONTRACT)])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([(p["name"], p["value"], p["value_text"], p["unit"], p["source"])
                          for p in result["parameters"]],
                         [("arfolyam", 400, None, None, "user"),
                          ("afa", 0.27, None, "fraction", "document"),
                          ("kuszob", 1000, None, None, "unverified"),
                          ("datum", None, "2026-10-31", None, "assumption")])
        self.assertEqual(result["tables"][0]["rows"], [[0.27, 400, "2026-10-31"]])
        self.assertIn("kuszob: the value could not be found", result["text"])
        self.assertIn("TABLE task_parameters (4 rows; task, parameters)", model.calls[1]["user"])

    def test_a_parameter_quoted_from_a_source_table_row_is_not_unverified(self):
        # 44/5 AF6 (UC20 .60): K11 of the requirement CSV was marked an assumed value
        self.store.load("kerdessor", ["Azonosító", "Terület", "Követelmény", "Kötelező"],
                        [["K11", "Kereskedelmi", "85 db szállítása 8 héten belül", "igen"],
                         ["K12", "Műszaki", "Garancia", 36]],
                        source={"file": "kerdessor.csv"})
        model = ScriptedModel(
            plan(step("ertekek", output=True), parameters=[
                {"name": "darab", "value": 85, "unit": "db", "source": "request",
                 "quote": "85 db szállítása 8 héten belül"},
                {"name": "sor", "value": 8, "unit": "hét", "source": "document",
                 "quote": "K11; Kereskedelmi; 85 db szállítása 8 héten"},
                {"name": "garancia", "value": 36, "unit": "hónap", "source": "document",
                 "quote": "Garancia 36"},
                {"name": "hatarido", "value": 6, "unit": "hét", "source": "document",
                 "quote": "szállítás 6 héten belül"}]),
            sql("SELECT 1 AS n"))
        result = self.run_task(model)
        self.assertEqual({p["name"]: p["source"] for p in result["parameters"]},
                         {"darab": "document", "sor": "document", "garancia": "document",
                          "hatarido": "unverified"})
        self.assertNotIn("darab: the value could not be found", result["text"])
        self.assertIn("hatarido: the value could not be found", result["text"])

    def test_an_open_question_stops_the_task_before_computing(self):
        question = {"name": "duplikalt", "question": "Kihagyjuk a duplikált sort?",
                    "options": ["igen", "nem"], "default": "igen",
                    "why": "A Logisztika összege 30 vagy 60."}
        result = self.run_task(ScriptedModel(plan(step("osszesites", output=True),
                                                  questions=[question])))
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertIsNone(result["error"])
        self.assertEqual([s["status"] for s in result["steps"]], ["pending"])
        self.assertEqual(len(result["model_calls"]), 1)
        self.assertEqual(result["questions"][0]["status"], "open")
        self.assertIn("Kihagyjuk a duplikált sort?", result["text"])
        self.assertEqual([entry["name"] for entry in self.store.catalog()], ["szamla"])

    def test_a_question_judging_a_deviation_is_a_finding_a_missing_input_is_asked(self):
        # 40/5 (UC14 .57): "10 kijelző a 12 helyett: elfogadja vagy hiánypótlást kér?"
        judging = {"name": "kijelzo", "question": "Az ajánlat 10 kijelzőt vállal a 12 helyett. "
                   "Elfogadja az eltérést, vagy hiánypótlást kér?",
                   "options": ["Elfogadom", "Hiánypótlást kérek"], "default": "Hiánypótlást kérek"}
        missing = {"name": "arkalkulacio", "question": "A K13 egységárához hiányzik a "
                   "jóváhagyott árkalkuláció. Melyik dokumentum tartalmazza?",
                   "options": [], "default": None}
        result = self.run_task(ScriptedModel(plan(step("osszesites", output=True),
                                                  questions=[judging, missing])))
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual([q["name"] for q in result["questions"]], ["arkalkulacio"])
        self.assertIn(office_agent.JUDGED_NOTE % "kijelzo", result["plan"]["assumptions"])
        # alone, it does not stop the task; answered, it stays the user's answer
        count = sql("SELECT count(*) AS n FROM szamla")
        result = self.run_task(ScriptedModel(plan(step("osszesites", output=True),
                                                  questions=[judging]), count))
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["questions"], [])
        result = self.run_task(ScriptedModel(plan(step("osszesites", output=True),
                                                  questions=[judging]), count),
                               params={"kijelzo": "Elfogadom"})
        self.assertEqual([q["name"] for q in result["questions"]], ["kijelzo"])

    def test_a_question_past_the_last_code_of_a_list_is_no_question(self):
        # 41/1 (UC14 .58): "Van-e KOV-13?" of a list holding KOV-01..KOV-12
        self.store.load("kov", ["kod", "kovetelmeny"],
                        [["KOV-%02d" % n, "követelmény %d" % n] for n in range(1, 13)
                         if n != 7], source={"file": "kovetelmenyek.xlsx"})
        beyond = {"name": "kov_13", "question": "A jegyzék 13. sora (KOV-13) nem szerepel a "
                  "kiválasztott fájlokban. Van-e KOV-13?", "options": ["Nincs", "Van"],
                  "default": "Nincs"}
        gap = {"name": "kov_07", "question": "Hol van a KOV-07 követelmény szövege?",
               "options": [], "default": None}
        result = self.run_task(ScriptedModel(plan(step("osszesites", output=True),
                                                  questions=[beyond, gap])))
        # KOV-07, a gap inside the list, is a missing input: still asked
        self.assertEqual([q["name"] for q in result["questions"]], ["kov_07"])
        self.assertIn(office_agent.BEYOND_NOTE % ("kov_13", "KOV-13"),
                      result["plan"]["assumptions"])

    def test_a_requirements_alternative_figure_to_accept_is_a_finding(self):
        # 41/1 (UC14 .58, 2nd round): "KOV-02: elfogadható-e a 10 kijelző (12 helyett)?"
        for asked in ("KOV-02: elfogadható-e a 10 kijelző (12 helyett)?",
                      "KOV-06: elfogadja-e a 8 órás helyszíni reakcióidőt?",
                      # UC14 41/1 run: "hiányzó" names the deviation, not a missing input
                      "A 2 db hiányzó kijelző pótlása elfogadható-e, vagy eltérésnek minősül?",
                      # 42/3 (UC14 .59): a narrowed commitment, set against the requirement
                      "A helyszíni hibaelhárítás 8 órás reakcióideje csak az 50 km-es "
                      "körzeten belüli telephelyekre vonatkozik. Elfogadható-e ez a "
                      "szűkítés a 4 órás követelményhez képest?",
                      "Is the 8-hour response time acceptable compared to the requirement?"):
            self.assertTrue(office_agent.judges_deviation(
                {"question": asked, "options": ["Igen", "Nem"]}), asked)
        for asked in ("A K13 egységárához hiányzik a jóváhagyott árkalkuláció. Elfogadja "
                      "a 12 helyett a 10 kijelzőt?",
                      "Elfogadja a duplikált sor kihagyását?",
                      "Elfogadjuk a KOV-04 követelményt?"):
            self.assertFalse(office_agent.judges_deviation(
                {"question": asked, "options": ["Igen", "Nem"]}), asked)
        # 42/3 (UC14 .59): the plan's reason names the deviation
        asked = ("Elfogadja-e, hogy a HIS-integráció egyedi adatmezőinek illesztése az "
                 "ajánlati áron felül kerül számlázásra?")
        why = "Ha nem fogadja el, a KOV-03 eltérésből hiánnyá válik."
        self.assertTrue(office_agent.judges_deviation(
            {"question": asked, "options": ["Igen", "Nem"], "why": why}))
        self.assertFalse(office_agent.judges_deviation(
            {"question": asked, "options": ["Igen", "Nem"]}))

    def test_an_answered_question_runs_and_an_assumed_one_is_reported(self):
        question = {"name": "duplikalt", "question": "Kihagyjuk a duplikált sort?",
                    "options": ["igen", "nem"], "default": "igen", "why": ""}
        count = sql("SELECT value_text AS valasz FROM task_parameters WHERE name = 'duplikalt'")
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[question]), count),
                               params={"duplikalt": "nem"})
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["nem"]])
        self.assertEqual(result["questions"][0]["status"], "answered")

        self.store.close()
        self.setUp()
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[question]), count),
                               ask=office_agent.ASK_ASSUME)
        # X24: an answer nobody gave nor the sources state leaves the result partial
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "assumed")
        self.assertEqual(result["tables"][0]["rows"], [["igen"]])
        self.assertEqual(result["questions"][0]["status"], "assumed")
        self.assertEqual(result["parameters"][0]["source"], "default")
        self.assertIn("Open questions (computed with the assumed answer):", result["text"])

    def test_a_none_of_these_answer_gives_no_value_and_the_task_goes_on(self):
        # 39/2 (UC20 .56): the deadline no source holds, answered "Egyik sem"
        question = {"name": "hatarido", "question": "Mi a beadási határidő?",
                    "options": ["2026-12-15", "2026-12-31"], "default": None, "why": ""}
        read = sql("SELECT count(*) AS db, count(value_text) + count(value) AS ertek "
                   "FROM task_parameters WHERE name = 'hatarido'")
        model = ScriptedModel(plan(step("valasz", output=True), questions=[question]), read)
        result = self.run_task(model, params={"hatarido": "Egyik sem"},
                               answered=[{"name": "hatarido", "question": question["question"],
                                          "answer": "Egyik sem"}])
        self.assertEqual((result["status"], result["error"]), (office_agent.DONE, None))
        self.assertEqual(result["tables"][0]["rows"], [[1, 0]])
        self.assertEqual(result["questions"][0]["status"], "answered")
        self.assertIn(office_agent.NO_VALUE_NOTE % "hatarido", result["plan"]["assumptions"])
        self.assertIn("PARAMETERS WITHOUT A VALUE (the user chose none of the offered answers",
                      model.calls[1]["user"])
        self.assertIn("): hatarido", model.calls[1]["user"])

    def test_an_unattended_run_assumes_a_default_and_stops_without_one(self):
        # F2: a scheduled run has nobody to ask
        with_default = {"name": "duplikalt", "question": "Kihagyjuk a duplikált sort?",
                        "options": ["igen", "nem"], "default": "igen", "why": ""}
        count = sql("SELECT value_text AS valasz FROM task_parameters WHERE name = 'duplikalt'")
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[with_default]), count),
                               ask=office_agent.ASK_UNATTENDED)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "assumed")
        self.assertEqual(result["questions"][0]["status"], "assumed")
        self.store.close()
        self.setUp()
        without = dict(with_default, name="hatar", question="Mi a határ?", default=None)
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[with_default, without]), count),
                               ask=office_agent.ASK_UNATTENDED)
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual([q["status"] for q in result["questions"]], ["assumed", "open"])

    def test_an_unknown_ask_mode_stops_at_a_question(self):
        question = {"name": "x", "question": "Melyik?", "default": "a"}
        result = self.run_task(ScriptedModel(plan(step("a", output=True), questions=[question])),
                               ask="guess")
        self.assertEqual(result["status"], office_agent.QUESTION)

    def test_an_answered_question_is_not_asked_again(self):
        # R-M13: the earlier answers reach the planner with their words; a
        # question asked again in the same words under another name takes the
        # earlier answer instead of stopping the task once more.
        again = {"name": "hiany_kezelese", "question": "Kihagyjuk a DUPLIKÁLT sort?!",
                 "options": ["igen", "nem"], "default": "igen", "why": ""}
        count = sql("SELECT value_text AS valasz FROM task_parameters "
                    "WHERE name = 'hiany_kezelese'")
        model = ScriptedModel(plan(step("valasz", output=True), questions=[again]), count)
        answered = [{"name": "duplikalt", "question": "Kihagyjuk a duplikált sort?",
                     "answer": "nem"}, {"name": "", "question": "", "answer": "x"}]
        result = self.run_task(model, params={"duplikalt": "nem"}, answered=answered)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["nem"]])
        self.assertEqual(result["questions"][0]["status"], "answered")
        prompt = model.calls[0]["user"]
        self.assertIn("ANSWERED QUESTIONS", prompt)
        self.assertIn("- Kihagyjuk a duplikált sort? -> nem (parameter duplikalt)", prompt)
        self.assertIn("never ask it again", model.calls[0]["system"])

        # Another question still stops it.
        self.store.close()
        self.setUp()
        other = dict(again, question="Melyik évet nézzük?")
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[other]), count),
                               answered=answered)
        self.assertEqual(result["status"], office_agent.QUESTION)

    def test_a_question_the_request_or_a_document_answers_does_not_stop_the_task(self):
        # X23: the request names the rule and the document says "határozatlan"
        rule = {"name": "duplikalt", "question": "Kihagyjuk a duplikált sort?",
                "options": ["igen", "nem"], "default": "igen", "why": "",
                "basis": "a duplikált sor nélkül"}
        valid = {"name": "hatarozatlan", "question": "A határozatlan igazolás megfelel?",
                 "options": ["igen", "nem"], "default": "igen", "why": "",
                 "basis": "Érvényes: határozatlan ideig"}
        count = sql("SELECT value_text AS valasz FROM task_parameters "
                    "WHERE name = 'hatarozatlan'")
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[rule, valid]), count),
                               texts=[("igazolas.docx", "Érvényes:  határozatlan ideig.")])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([(q["status"], q["basis_found"]) for q in result["questions"]],
                         [("assumed", True), ("assumed", True)])
        self.assertEqual([(p["name"], p["source"], p["quote"]) for p in result["parameters"]],
                         [("duplikalt", "default", "a duplikált sor nélkül"),
                          ("hatarozatlan", "default", "Érvényes: határozatlan ideig")])
        self.assertEqual(result["tables"][0]["rows"], [["igen"]])
        lines = [task_report.question_line(item, "hu")
                 for item in task_report._open_questions(result)]
        self.assertIn("Kihagyjuk a duplikált sort? Feltételezett válasz: igen (a kérés vagy a "
                      "dokumentumok szerint: „a duplikált sor nélkül”)", lines)

        # words the sources do not hold are no basis: the question stops it
        self.store.close()
        self.setUp()
        guessed = dict(valid, basis="az igazolás nem jár le soha")
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[guessed])),
                               texts=[("igazolas.docx", "Érvényes: határozatlan ideig.")])
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual(result["questions"][0]["status"], "open")

    def test_a_question_asked_again_in_other_words_takes_the_earlier_answer(self):
        # X23b: the reply to the date question must not bring it back reworded
        answered = [{"name": "datum", "answer": "Fordulónap (2026-11-20)",
                     "question": "Melyik dátumot kell alkalmazni az igazolások érvényességének "
                                 "vizsgálatához: a fordulónapot (2026-11-20) vagy a projektzárás "
                                 "dátumát (2027-06-30)?"}]
        again = {"name": "lejarat_datum", "default": None, "why": "",
                 "question": "A lejárt igazolásnál a fordulónapot vagy a projektzáró dátumot "
                             "kell-e alkalmazni?",
                 "options": ["Fordulónap (2026-11-20)", "Projektzárás (2027-06-30)"]}
        count = sql("SELECT value_text AS valasz FROM task_parameters "
                    "WHERE name = 'lejarat_datum'")
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[again]), count),
                               answered=answered)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["Fordulónap (2026-11-20)"]])
        self.assertEqual(result["questions"][0]["status"], "answered")

        # a new question still stops it
        self.store.close()
        self.setUp()
        role = {"name": "szerepkor", "default": None, "why": "",
                "question": "Melyik szerepkörbe tartozik a D-1062 dolgozó: R01…R06?",
                "options": ["R01", "R02"]}
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[again, role])),
                               answered=answered)
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual([q["status"] for q in result["questions"]], ["answered", "open"])

    def test_the_indefinite_validity_question_reworded_is_not_asked_again(self):
        # X28 (UC16): round 2 asked the „határozatlan” question of round 1 again with
        # "tanúsítvány" for "igazolás"; the earlier "Igen" stands and reaches the planner
        answered = [{"name": "hatarozatlan_igazolas", "answer": "Igen",
                     "question": "A „határozatlan” érvényességű igazolás megfelel-e a "
                                 "követelménynek?"}]
        again = {"name": "hatarozatlan_ervenyes", "default": None, "why": "",
                 "question": "A „határozatlan” érvényességű belső tanúsítványokat érvényesnek "
                             "tekintsük a fordulónapon?", "options": ["Igen", "Nem"]}
        count = sql("SELECT value_text AS valasz FROM task_parameters "
                    "WHERE name = 'hatarozatlan_ervenyes'")
        model = ScriptedModel(plan(step("valasz", output=True), questions=[again]), count)
        result = self.run_task(model, params={"hatarozatlan_igazolas": "Igen"},
                               answered=answered)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["Igen"]])
        self.assertEqual(result["questions"][0]["status"], "answered")
        self.assertIn("- A „határozatlan” érvényességű igazolás megfelel-e a követelménynek? -> "
                      "Igen (parameter hatarozatlan_igazolas)", model.calls[0]["user"])

        # the role question of the same case is new: it still stops the task
        self.store.close()
        self.setUp()
        role = {"name": "szerepkor", "default": None, "why": "",
                "question": "Melyik szerepkörbe tartozik a D-1062 dolgozó: R01…R06?",
                "options": ["R01", "R02"]}
        result = self.run_task(ScriptedModel(plan(step("valasz", output=True),
                                                  questions=[again, role])),
                               answered=answered)
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual([q["status"] for q in result["questions"]], ["answered", "open"])

    def test_repeats_tells_a_reworded_question_from_another_one(self):
        earlier = "Melyik dátumot kell alkalmazni: a fordulónapot vagy a projektzárás dátumát?"
        self.assertTrue(office_agent.repeats(
            "A fordulónapot vagy a projektzárás dátumát alkalmazzuk?", [], earlier, "x"))
        self.assertFalse(office_agent.repeats(
            "Melyik szerepkörbe tartozik a D-1062 dolgozó?", ["R01"], earlier, "R01"))
        self.assertFalse(office_agent.repeats("", [], earlier, "x"))
        # X28: one meaning in other words (igazolás ~ tanúsítvány), the quoted term kept
        indefinite = "A „határozatlan” érvényességű igazolás megfelel-e a követelménynek?"
        for again in ("Hogyan kezeljük a „határozatlan” érvényességű belső tanúsítványokat: "
                      "érvényesnek tekintsük őket?",
                      "A határozatlan érvényességű tanúsítványokat érvényesnek tekintsük a "
                      "fordulónapon?",
                      "Is a certificate valid „indefinitely” accepted?"):
            self.assertTrue(office_agent.repeats(again, ["Igen", "Nem"], indefinite, "Igen"),
                            again)
        self.assertTrue(office_agent.repeats(
            "Is a certificate valid indefinitely accepted for the role?", [],
            "Is an attestation with „indefinite” validity acceptable?", "Yes"))
        for other in (earlier, "Melyik dátumhoz viszonyítva vizsgáljuk az igazolások "
                               "érvényességét?",
                      "A „határozatlan” idejű szerződést hogyan számoljuk a költségben?"):
            self.assertFalse(office_agent.repeats(other, [], indefinite, "Igen"), other)

    def test_a_question_never_asks_for_an_upload_or_pasted_text(self):
        # X25b (K2): the files are on the box
        question = {"name": "kerdessor", "status": "open", "default": None,
                    "question": "A kérdéssor nincs a kiválasztott fájlok között. Kérjük, töltsük "
                                "fel a fájlt, vagy másolja be a szöveget.",
                    "why": "", "options": ["Fájl feltöltése a work packba", "Szöveg beillesztése",
                                           "Mégsem kell a kérdéssor"]}
        shown = office_agent.user_question(question, "Hungarian")
        self.assertEqual(shown["question"],
                         "A kérdéssor nincs a kiválasztott fájlok között.")
        self.assertEqual(shown["options"], ["Mégsem kell a kérdéssor", "Egyik sem"])
        self.assertIn("„Mappák vagy fájlok hozzáadása” gombbal", shown["why"])
        only = dict(question, question="Please upload the file.", options=[])
        self.assertIn("“Add folders or files” button",
                      office_agent.user_question(only, "English")["question"])
        plain = dict(question, question="Melyik évet nézzük?", options=["2025", "2026"])
        self.assertEqual(office_agent.user_question(plain, "Hungarian"),
                         dict(plain, question="Melyik évet nézzük?", why="",
                              options=["2025", "2026", "Egyik sem"]))
        self.assertEqual(office_agent.user_question(plain, "German")["options"],
                         ["2025", "2026", "Keine davon"])
        # X44b: a list that has its way out already keeps it, without options none is added
        own = dict(plain, options=["2025", "Egyik sem, más évet"])
        self.assertEqual(office_agent.user_question(own, "Hungarian")["options"],
                         ["2025", "Egyik sem, más évet"])
        self.assertEqual(office_agent.user_question(dict(plain, options=[]),
                                                    "Hungarian")["options"], [])


def oee_binding(downtime="Stop min"):
    return json.dumps({"fits": True, "why": "OEE per line.", "inputs": {"records": [{
        "table": "shifts", "columns": {"date": "Day", "machine": "Line", "planned": "Planned min",
                                       "downtime": downtime, "good": "Good", "scrap": "Scrap",
                                       "cycle_time": "Seconds per piece"}}]},
        "parameters": {"time_unit": "minutes", "cycle_time_unit": "seconds"},
        "groupings": [["machine"]], "missing": []})


class RecipeTest(unittest.TestCase):
    """5.2 step 4: a suggested method's tested SQL is bound and run before planning."""

    REQUEST = "OEE soronként."

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("shifts", ["Day", "Line", "Planned min", "Stop min", "Good", "Scrap",
                                   "Seconds per piece"],
                        [["2025-03-03", "L1", 480, 48, 900, 100, 20],
                         ["2025-03-04", "L2", 480, 0, 1200, 0, 20]],
                        source={"file": "shifts.xlsx"})

    def run_task(self, model, **kwargs):
        # one method: nothing for the selector to choose (see test_the_selector_...)
        kwargs.setdefault("methods", shipped("oee"))
        kwargs.setdefault("lang", "Hungarian")
        return office_agent.run(self.REQUEST, self.store, "WORK PACK: shifts.xlsx", (),
                                model=model, rules=False, **kwargs)

    def test_a_corrected_binding_runs_the_recipe_and_the_plan_builds_on_its_tables(self):
        output = plan(step("oee_sorok", uses=["oee_by_machine"], output=True, title="OEE"))
        query = sql("SELECT machine AS \"Sor\", round_half_up(oee, 4) AS \"OEE\" "
                    "FROM oee_by_machine WHERE oee < 0.7 ORDER BY machine")
        model = ScriptedModel(oee_binding("Stops"), oee_binding(), oee_binding(), output, query)
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["bind", "bind", "bind", "plan", "sql"])
        self.assertIn("table shifts has no column Stops", model.calls[1]["user"])
        # the usable binding leaves the optional input out: shown back once, not a correction
        self.assertIn("input cycles: no table", model.calls[2]["user"])
        recipe, = result["recipes"]
        self.assertEqual((recipe["method"], recipe["status"], recipe["attempts"]),
                         ("oee", "done", 2))
        self.assertEqual(recipe["reviewed"], ["input cycles: no table",
                                              "records.shift: left null",
                                              "records.product: left null",
                                              "records.total: left null",
                                              "records.reason: left null"])
        planner, analyst = model.calls[3], model.calls[4]
        self.assertIn("COMPUTED BY METHOD oee v2", planner["user"])
        self.assertIn("TABLE oee_by_machine", planner["user"])
        self.assertNotIn("TABLE oee_records", planner["user"])
        self.assertIn("signs included: never abs(), negate or compute those figures again",
                      planner["system"])
        self.assertIn("take each figure as it is, sign included", analyst["user"])
        # the computed method's rules and SQL hints are left out
        self.assertIn("Computed: its tested recipe has run", planner["user"])
        self.assertNotIn("Rules:", planner["user"])
        self.assertIn("COMPUTED BY METHOD oee v2", analyst["user"])
        self.assertNotIn("SQL hints:", analyst["user"])
        self.assertEqual([method["id"] for method in result["methods"]], ["oee"])
        # the recipe's output comes first, taken by the code, in the method's own Hungarian
        # wording; the plan's is built on it
        self.assertEqual([(t["name"], t["origin"]) for t in result["tables"]],
                         [("OEE gép szerint", "recipe"), ("Kizárt rekordok", "recipe"),
                          ("OEE", "plan")])
        # 900 * 20 s / 480 min; the selection of the rows is a new output, not a copy
        self.assertEqual(result["tables"][2]["rows"], [["L1", 0.625]])
        self.assertEqual(result["copies_left_out"], [])

    def test_a_plan_output_copying_a_recipes_table_is_left_out_or_kept_as_a_ranking(self):
        copied = plan(step("oee_sorok", uses=["oee_by_machine"], output=True, title="OEE"))
        for order, ranked in (("machine", False), ("oee DESC", True)):
            with self.subTest(order=order):
                self.setUp()
                query = sql("SELECT round_half_up(oee, 2) AS \"OEE\", machine AS \"Sor\" "
                            "FROM oee_by_machine ORDER BY " + order)
                result = self.run_task(ScriptedModel(oee_binding(), oee_binding(), copied,
                                                     query))
                self.assertEqual(result["status"], office_agent.DONE)
                self.assertEqual(result["steps"][0]["status"], "done")
                by_machine = result["tables"][0]
                if not ranked:
                    self.assertEqual([(t["name"], t["origin"]) for t in result["tables"]],
                                     [("OEE gép szerint", "recipe"),
                                      ("Kizárt rekordok", "recipe")])
                    self.assertEqual(result["copies_left_out"],
                                     [{"step": "oee_sorok", "title": "OEE",
                                       "copy_of": "OEE gép szerint"}])
                    continue
                self.assertEqual(result["copies_left_out"], [])
                view = result["tables"][2]
                self.assertEqual((view["name"], view["origin"], view["method"], view["step"],
                                  view["view_of"]),
                                 ("OEE", "recipe_view", "oee", "oee_sorok", "OEE gép szerint"))
                # the plan's columns and order, the recipe's unrounded figures and labels
                self.assertEqual(view["keys"], ["oee", "machine"])
                labels = dict(zip(by_machine["keys"], by_machine["columns"]))
                self.assertEqual(view["columns"], [labels["oee"], labels["machine"]])
                formats = dict(zip(by_machine["keys"], by_machine["formats"]))
                self.assertEqual(view["formats"], [formats["oee"], formats["machine"]])
                self.assertEqual(view["rows"], [[5 / 6, "L2"], [0.625, "L1"]])

    def test_only_a_whole_copy_counts_as_a_copy(self):
        source = [["L1", 900, 0.625], ["L2", 1200, 5 / 6], ["L3", 1200, 0.5]]
        copy = office_agent._copy_of
        self.assertEqual(copy([[0.83, "L2"], [0.63, "L1"], [0.5, "L3"]], source),
                         ([2, 0], [1, 0, 2]))
        self.assertEqual(copy([[1200], [900], [1200]], source), ([1], [1, 0, 2]))
        # a selection, a figure computed anew, a rounding that is not one
        self.assertIsNone(copy([["L1", 0.63], ["L2", 0.83]], source))
        self.assertIsNone(copy([["L1", 62.5], ["L2", 83.3], ["L3", 50.0]], source))
        self.assertIsNone(copy([["L1", 0.7], ["L2", 0.8], ["L3", 0.5]], source))
        # the columns pair up, the rows do not
        self.assertIsNone(copy([["L1", 1200], ["L2", 900], ["L3", 1200]], source))
        self.assertIsNone(copy([], []))

    def test_the_recipes_outputs_are_taken_whole_and_a_plan_may_have_no_steps(self):
        model = ScriptedModel(oee_binding(), oee_binding(),
                              plan(needs=[{"data": "OEE", "found": "oee_by_machine.oee"}]))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["bind", "bind", "plan"])
        planner = model.calls[2]
        self.assertIn("steps is an empty list", planner["system"])
        self.assertIn("oee_by_machine: the kept rows summed per grouping",
                      planner["user"])
        self.assertIn("[IN THE RESULT as the table 'OEE by machine']", planner["user"])
        by_machine, excluded = result["tables"]
        self.assertEqual((by_machine["origin"], by_machine["method"], by_machine["step"],
                          by_machine["grouping"]), ("recipe", "oee", "by", ["machine"]))
        stored = self.store.table("oee_by_machine")
        # every row and every column of the spec, in its order, unrounded
        self.assertEqual(by_machine["keys"], [name for name in by_machine["keys"]
                                              if name in stored["columns"]])
        self.assertEqual(by_machine["keys"][:3], ["machine", "record_count", "planned"])
        # the labels in the request's language, the unit parameter worded in it too
        self.assertEqual(by_machine["columns"][:3], ["Gép", "Rekordok",
                                                     "Tervezett idő (perc)"])
        self.assertEqual(by_machine["formats"][by_machine["keys"].index("oee")], "percent:1")
        index = [stored["columns"].index(name) for name in by_machine["keys"]]
        self.assertEqual(by_machine["rows"], [[row[i] for i in index] for row in stored["rows"]])
        self.assertEqual(len(by_machine["rows"]), 2)
        self.assertAlmostEqual(by_machine["rows"][1][by_machine["keys"].index("oee")], 5 / 6)
        self.assertEqual(excluded["rows"], [])

        # an English request keeps the method's English wording
        self.store.close()
        self.setUp()
        result = self.run_task(ScriptedModel(oee_binding(), oee_binding(), plan(
            needs=[{"data": "OEE", "found": "oee_by_machine.oee"}])), lang="English")
        self.assertEqual((result["tables"][0]["name"], result["tables"][0]["columns"][:3]),
                         ("OEE by machine", ["Machine", "Records", "Planned time (minutes)"]))

    def test_a_plan_with_no_steps_is_refused_without_a_recipes_output(self):
        model = ScriptedModel(json.dumps({"fits": False}), plan(), plan())
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.FAILED)
        self.assertEqual(result["error"]["code"], "plan_invalid")
        self.assertEqual(result["tables"], [])

    def test_a_plan_reading_the_recipes_source_tables_is_asked_again_once(self):
        again = plan(step("oee_sorok", uses=["shifts"], output=True))
        built = plan(step("oee_sorok", uses=["oee_by_machine"], output=True))
        query = sql("SELECT machine, oee FROM oee_by_machine")
        for replies, uses in (([again, built], ["oee_by_machine"]),
                              ([again, again], ["shifts"])):
            with self.subTest(uses=uses):
                self.setUp()
                model = ScriptedModel(oee_binding(), oee_binding(), *replies, query)
                result = self.run_task(model)
                self.assertEqual(result["status"], office_agent.DONE)
                self.assertIn("oee_sorok reads shifts", model.calls[3]["user"])
                self.assertEqual(result["steps"][0]["uses"], uses)
                self.assertEqual([call["role"] for call in result["model_calls"]],
                                 ["bind", "bind", "plan", "plan", "sql"])

    def test_a_need_naming_no_table_is_asked_again_once_when_a_recipe_has_run(self):
        unfound = plan(step("oee_sorok", uses=["oee_by_machine"], output=True),
                       needs=[{"data": "OEE soronként", "found": ""}])
        named = plan(step("oee_sorok", uses=["oee_by_machine"], output=True),
                     needs=[{"data": "OEE soronként", "found": "oee_by_machine.oee"}])
        query = sql("SELECT machine, oee FROM oee_by_machine")
        for replies, status in (([unfound, named, query], office_agent.DONE),
                                ([unfound, unfound, query], office_agent.PARTIAL)):
            with self.subTest(status=status):
                self.setUp()
                model = ScriptedModel(oee_binding(), oee_binding(), *replies)
                result = self.run_task(model)
                self.assertEqual(result["status"], status)
                self.assertIn("These needs name no table: OEE soronként", model.calls[3]["user"])
                self.assertEqual([call["role"] for call in result["model_calls"]][:4],
                                 ["bind", "bind", "plan", "plan"])
                if status == office_agent.PARTIAL:
                    # K1: the recipe's tables and the steps are computed, the need is named
                    self.assertEqual(result["error"]["code"], "data_missing")
                    self.assertEqual([t["origin"] for t in result["tables"]][0], "recipe")
                    self.assertIn("OEE soronként", [q["question"] for q in result["questions"]
                                                    if q.get("kind") == "missing_input"])

    def test_a_control_comparing_only_the_recipes_tables_is_skipped(self):
        inner = {"name": "belso", "rule": "The method's tables agree.",
                 "uses": ["oee_by_machine"]}
        outer = {"name": "kulso", "rule": "Every line of the method is listed.",
                 "uses": ["oee_sorok", "oee_by_machine"]}
        output = plan(step("oee_sorok", uses=["oee_by_machine"], output=True),
                      controls=[inner, outer])
        model = ScriptedModel(oee_binding(), oee_binding(), output,
                              sql("SELECT machine, oee FROM oee_by_machine"),
                              controls(kulso="SELECT machine FROM oee_by_machine "
                                             "EXCEPT SELECT machine FROM oee_sorok"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIn("never these tables with each other", model.calls[2]["system"])
        self.assertEqual([control["name"] for control in result["controls_skipped"]], ["belso"])
        self.assertEqual([(c["name"], c["status"]) for c in result["controls"]],
                         [("kulso", "passed")])

    def test_a_required_role_still_unbound_after_the_correction_leaves_the_free_plan(self):
        """K1: the recipe does not run, the task goes on with the free plan, which sees
        the role as a missing input; the result is partial (data_missing)."""
        output = plan(step("sorok", uses=["shifts"], output=True))
        model = ScriptedModel(oee_binding(None), oee_binding(None), output,
                              sql("SELECT line FROM shifts"))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "data_missing")
        self.assertIn("records.downtime", result["error"]["message"])
        self.assertIn("records.downtime (shifts): required, but not bound", model.calls[1]["user"])
        self.assertEqual(result["recipes"][0]["status"], "missing")
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["bind", "bind", "plan", "sql"])
        self.assertIn("MISSING INPUTS", model.calls[2]["user"])
        self.assertIn("records.downtime", model.calls[2]["user"])
        self.assertEqual([t["name"] for t in result["tables"]], ["sorok"])

    @staticmethod
    def decisive_shift():
        """The shipped oee method with its optional role records.shift deciding the figures."""
        with open(os.path.join(office_methods.DIRECTORY, "oee.json"), encoding="utf-8") as f:
            data = json.load(f)
        records, = [item for item in data["recipe"]["inputs"] if item["name"] == "records"]
        shift, = [role for role in records["roles"] if role["name"] == "shift"]
        shift["decisive"] = True
        return office_methods.Library([office_methods.Method(data)])

    def test_a_decisive_role_left_null_is_asked_for_instead_of_computing(self):
        asking = json.loads(oee_binding())
        asking["questions"] = {"records.shift": "Melyik műszakra vonatkoznak a sorok?"}
        model = ScriptedModel(oee_binding(), oee_binding(), json.dumps(asking))
        result = self.run_task(model, methods=self.decisive_shift())
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["bind", "bind", "bind"])
        self.assertIn("optional, but it decides the figures", model.calls[0]["user"])
        self.assertIn("records.shift: left null", model.calls[1]["user"])
        focused = model.calls[2]["user"]
        self.assertIn("These roles decide the method's figures", focused)
        self.assertIn("records.shift (", focused)
        self.assertIn("null in shifts", focused)
        self.assertIn("in Hungarian", focused)
        recipe, = result["recipes"]
        self.assertEqual((recipe["status"], recipe["attempts"]), ("undecided", 2))
        self.assertIn("records.shift (shifts)", recipe["error"])
        question, = result["questions"]
        self.assertEqual((question["name"], question["question"], question["status"]),
                         ("records_shift", "Melyik műszakra vonatkoznak a sorok?", "open"))
        self.assertIn("Melyik műszakra vonatkoznak a sorok?", result["text"])
        self.assertEqual(result["tables"], [])
        self.assertFalse(any(entry["name"].startswith("oee_")
                             for entry in self.store.catalog()))

    def test_a_decisive_role_left_null_is_missing_when_not_asking_or_already_answered(self):
        """K1: the recipe does not run; the free plan goes on, the result is partial."""
        output = plan(step("sorok", uses=["shifts"], output=True))
        for kwargs, status in (({"ask": office_agent.ASK_ASSUME}, "open"),
                               ({"params": {"records_shift": "az éjszakai"}}, "answered")):
            with self.subTest(status=status):
                self.setUp()
                model = ScriptedModel(oee_binding(), oee_binding(), oee_binding(), output,
                                      sql("SELECT line FROM shifts"))
                result = self.run_task(model, methods=self.decisive_shift(), **kwargs)
                self.assertEqual(result["status"], office_agent.PARTIAL)
                self.assertEqual(result["error"]["code"], "data_missing")
                self.assertIn("records.shift (shifts)", result["error"]["message"])
                self.assertEqual(result["recipes"][0]["status"], "undecided")
                question = [q for q in result["questions"] if q["name"] == "records_shift"][0]
                self.assertEqual(question["status"], status)
                self.assertIn("The documents do not state it for shifts", question["question"])
                self.assertEqual([c["role"] for c in result["model_calls"]],
                                 ["bind", "bind", "bind", "plan", "sql"])
                self.assertIn("MISSING INPUTS", model.calls[3]["user"])

    def test_a_decisive_role_bound_after_the_focused_look_runs_the_recipe(self):
        bound = json.loads(oee_binding())
        bound["inputs"]["records"][0]["columns"]["shift"] = "Line"
        model = ScriptedModel(oee_binding(), oee_binding(), json.dumps(bound),
                              plan(needs=[{"data": "OEE", "found": "oee_by_machine.oee"}]))
        result = self.run_task(model, methods=self.decisive_shift())
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["bind", "bind", "bind", "plan"])
        self.assertEqual(result["recipes"][0]["status"], "done")
        self.assertEqual(result["questions"], [])

    def test_a_recipe_that_does_not_fit_or_stays_invalid_leaves_the_free_plan(self):
        output = plan(step("sorok", uses=["shifts"], output=True))
        listing = sql("SELECT line FROM shifts")
        for replies, status in (([json.dumps({"fits": False})], "not_fitting"),
                                (["no json", "still none"], "invalid")):
            with self.subTest(status=status):
                self.setUp()
                model = ScriptedModel(*replies, output, listing)
                result = self.run_task(model)
                self.assertEqual(result["status"], office_agent.DONE)
                self.assertEqual(result["recipes"][0]["status"], status)
                self.assertNotIn("COMPUTED BY METHOD", model.calls[-2]["user"])
                self.assertNotIn("compute those figures again", model.calls[-2]["system"])

    def test_recipes_can_be_switched_off(self):
        model = ScriptedModel(plan(step("sorok", uses=["shifts"], output=True)),
                              sql("SELECT line FROM shifts"))
        result = self.run_task(model, recipes=False)
        self.assertEqual([call["role"] for call in result["model_calls"]], ["plan", "sql"])
        self.assertEqual(result["recipes"], [])

    def test_the_selector_brings_a_method_the_requests_words_do_not_name(self):
        self.REQUEST = "Mennyire hatékonyan dolgoztak a gépsorok?"
        model = ScriptedModel(chosen("oee (v2)"), oee_binding(), oee_binding(), plan())
        result = self.run_task(model, methods=shipped("oee", "variance_bridge"))
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["select", "bind", "bind", "plan"])
        self.assertEqual((result["recipes"][0]["method"], result["recipes"][0]["status"]),
                         ("oee", "done"))
        self.assertEqual(result["methods_selection"], {
            "suggested": [], "chosen": ["oee"], "unknown": [], "why": "fits", "error": None})
        selector = model.calls[0]
        self.assertIn("whatever words the request uses", selector["system"])
        self.assertIn("- variance_bridge (v", selector["user"])
        self.assertIn("WORK PACK: shifts.xlsx", selector["user"])
        self.assertNotIn("KEYWORDS OF", selector["user"])

    def test_an_unreadable_selection_leaves_the_methods_the_words_suggest(self):
        model = ScriptedModel("not json", oee_binding(), oee_binding(), plan())
        result = self.run_task(model, methods=shipped("oee", "variance_bridge"))
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["recipes"][0]["method"], "oee")
        self.assertEqual(result["methods_selection"]["error"], "the reply is not a JSON object")
        self.assertIn("THE REQUEST'S WORDS MATCH THE KEYWORDS OF: oee", model.calls[0]["user"])


class FileTotalTest(unittest.TestCase):
    """R-K2: the summary rows of a file are not data, and the engine's own control
    reconciles the data rows with the file's total."""

    TOP = ("SELECT partner AS \"Partner\", sum(netto) AS \"Nettó\" FROM forgalom "
           "GROUP BY partner ORDER BY 2 DESC")

    def run_on(self, rows):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("forgalom", ["Partner", "Nettó"], rows, summaries=True,
                   source={"file": "forgalom.xlsx", "path": "/d/forgalom.xlsx", "sheet": "2023"})
        model = ScriptedModel(plan(step("partnerek", "net per partner", uses=["forgalom"],
                                        output=True, title="Partnerek")), sql(self.TOP))
        return office_agent.run("Top partnerek", store, "WORK PACK", (), model=model,
                                lang="Hungarian", methods=False, rules=False)

    def test_the_total_row_is_neither_a_partner_nor_counted_and_the_control_passes(self):
        result = self.run_on([["Bramac", 100], ["Bramac", 50], ["Bramac Összeg", 150],
                              ["Total Kft.", 30], ["Total Kft. Összeg", 30],
                              ["Összeredmény", 180]])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["Bramac", 150], ["Total Kft.", 30]])
        control = result["controls"][-1]
        self.assertEqual((control["name"], control["status"], control["engine"]),
                         ("file_total_forgalom", "passed", True))
        self.assertEqual(control["wording"], {"key": "control_file_total",
                                              "where": "/d/forgalom.xlsx, 2023"})
        self.assertEqual(result["sources"]["tables"], [{
            "table": "forgalom", "rows": 3, "path": "/d/forgalom.xlsx", "sheet": "2023",
            "summary_rows": {"subtotal": 2, "total": 1, "group": 0},
            "summary_table": "forgalom_totals", "filled": []}])
        self.assertIn("Summary rows of the files, not counted as data:\n- /d/forgalom.xlsx, "
                      "2023: 2 subtotal, 1 total", result["text"])
        import task_report
        report = task_report.describe(result)
        self.assertEqual(report["controls"][-1]["rule"], "/d/forgalom.xlsx, 2023: az adatsorok "
                         "összege megegyezik a fájl saját végösszegsorával")
        self.assertIn("/d/forgalom.xlsx, 2023: a fájl 3 rész- vagy végösszeg-, illetve "
                      "csoportfejléc-sorát a számítás nem vette adatsornak, így egyetlen szám "
                      "sem számítódott kétszer.", report["assumptions"])

    def test_a_file_total_the_data_does_not_reach_leaves_the_result_partial(self):
        result = self.run_on([["Bramac", 100], ["Villas", 30], ["Összeredmény", 999]])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "check_failed")
        control = result["controls"][-1]
        self.assertEqual((control["status"], control["rows"]), ("failed", 1))
        self.assertEqual(control["sample"]["rows"], [[4, "netto", 130.0, 999.0, -869.0]])
        self.assertEqual(result["tables"][0]["rows"], [["Bramac", 100], ["Villas", 30]])

    def test_a_row_with_a_summary_word_that_does_not_add_up_leaves_the_result_partial(self):
        # 42/5 (AE10): never counted twice in silence
        store = TableStore()
        self.addCleanup(store.close)
        entry = store.load("forgalom", ["Partner", "Nettó", "Megjegyzés"],
                           [["Bramac", 100, None], ["Villas", 30, None],
                            ["Alfa", 999, "Eredmény"]], summaries=True,
                           source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": "COM"})
        self.assertEqual((entry["rows"], entry["summary"]["suspect"]), (3, [4]))
        model = ScriptedModel(plan(step("partnerek", "net per partner", uses=["forgalom"],
                                        output=True, title="Partnerek")), sql(self.TOP))
        result = office_agent.run("Top partnerek", store, "WORK PACK", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "check_failed")
        control = next(c for c in result["controls"] if c["name"] == "summary_suspect_forgalom")
        self.assertEqual((control["status"], control["rows"]), ("failed", 1))
        import task_report
        report = task_report.describe(result)
        self.assertIn("/d/f.xlsx, COM: egyetlen rész- vagy végösszegnek látszó sor "
                      "(forrássorok: 4) sem számít adatsornak",
                      [c["rule"] for c in report["controls"]])

    def test_bramac_totals_are_mended_without_a_model_repair_loop(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("bramac", ["Vev\u0151k\u00f6rzet", "Megrendel\u0151",
                               "2022 azonos id\u0151szak", "2023 \u00e9v\u00e9rt\u00e9k"],
                   [["VESZPR\u00c9M", "M1", 10804993960.2, 5608205086.72],
                    ["\u00d6sszeredm\u00e9ny", None, 10875529883.07,
                     5608497733.35]], summaries=True,
                   source={"file": "Forgalmak.xlsx", "path": "/d/Forgalmak.xlsx",
                           "sheet": "Bramac 2023"})
        model = ScriptedModel(
            plan(step("lapok", "per sheet", uses=["bramac"], output=True, title="Lapok")),
            sql('SELECT \'Bramac\' AS "Lap", '
                'sum(c_2022_azonos_idoszak) AS "2022 azonos id\u0151szak", '
                'sum(c_2023_evertek) AS "2023", '
                'round((sum(c_2023_evertek) / sum(c_2022_azonos_idoszak) - 1) * 100, 1) '
                'AS "V\u00e1ltoz\u00e1s %" FROM bramac'))
        result = office_agent.run("Bramac forgalom 2023 vs 2022", store, "WORK PACK", (),
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertAlmostEqual(result["tables"][0]["rows"][0][1], 10875529883.07, places=2)
        self.assertAlmostEqual(result["tables"][0]["rows"][0][2], 5608497733.35, places=2)
        self.assertAlmostEqual(result["tables"][0]["rows"][0][3], -48.4, places=1)
        self.assertEqual(len(model.calls), 2)
        self.assertTrue(any(control["name"] == "period_total_mended"
                            and control["status"] == "failed"
                            for control in result["controls"]))

    def test_a_change_against_the_full_year_leaves_the_result_partial(self):
        # 44/3 (AF4): the part year 2023 against the whole of 2022 halves the change
        store = TableStore()
        self.addCleanup(store.close)
        store.load("com", ["Vevőkörzet", "Megrendelő", "2022 évérték", "2022 azonos időszak",
                           "2023 évérték"],
                   [["BUDAPEST", "M1", 100, 90, 60], ["PEST", "M2", 200, 180, 150],
                    ["Összeredmény", None, 300, 270, 210]], summaries=True,
                   source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": "COM"})
        query = ("SELECT 'COM' AS \"Lap\", sum(c_2023_evertek) AS \"2023\", "
                 "round(sum(c_2023_evertek) * 1.0 / sum({base}) - 1, 4) AS \"Változás\" "
                 "FROM com")
        model = ScriptedModel(
            plan(step("lapok", "per sheet", uses=["com"], output=True, title="Lapok")),
            sql(query.format(base="c_2022_evertek")))
        result = office_agent.run("Forgalom laponként", store, "WORK PACK", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        self.assertAlmostEqual(result["tables"][0]["rows"][0][2], -0.2222, places=4)
        control = next(c for c in result["controls"] if c["name"] == "period_total_mended")
        self.assertEqual((control["status"], control["rows"]), ("failed", 1))
        self.assertEqual(len(model.calls), 2)
        import task_report
        report = task_report.describe(result)
        self.assertTrue(any(c["rule"].startswith("A lapid\u0151szak sz\u00e1mai")
                            for c in report["controls"]))
        # the same period as the base passes
        model = ScriptedModel(
            plan(step("lapok", "per sheet", uses=["com"], output=True, title="Lapok")),
            sql(query.format(base="c_2022_azonos_idoszak")))
        result = office_agent.run("Forgalom laponként", store, "WORK PACK", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)

    def test_a_sheet_whose_columns_name_no_year_is_not_done(self):
        # 45/2 (AG2): "Évérték" twice, the years only in a row the file did not mark
        store = TableStore()
        self.addCleanup(store.close)
        store.load("com", ["Vevőkörzet", "Megrendelő", "Évérték", "Azonos időszak", "Évérték"],
                   [["BUDAPEST", "M1", 100, 90, 60], ["PEST", "M2", 200, 180, 150],
                    ["Összeredmény", None, 300, 270, 210]], summaries=True,
                   source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": "COM"})
        model = ScriptedModel(
            plan(step("lapok", "per sheet", uses=["com"], output=True, title="Lapok")),
            sql("SELECT 'COM' AS \"Lap\", sum(evertek) AS \"2023\" FROM com"),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Forgalom laponként", store, "WORK PACK", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(c for c in result["controls"] if c["name"].startswith("period_unsure"))
        self.assertIn("COM: Évérték", control["rule"])
        import task_report
        report = task_report.describe(result)
        self.assertTrue(any(c["rule"].startswith("Lapok: a lapok számoszlopainak éve és "
                                                 "időszaka kiolvasható")
                            for c in report["controls"]))
    TABLES = ["szamla", "partner"]

    def test_methods_parameters_and_questions_are_cleaned(self):
        parsed = parse_plan(plan(
            step("a", output=True), methods=["oee", "nincs", "oee", 5],
            parameters=[{"name": "Árfolyam (EUR)", "value": "1 000,5", "source": "Request"},
                        {"name": "ures", "value": None}, {"name": "flag", "value": True},
                        "not an object", {"name": "datum", "value": "2026-10-31",
                                          "source": "guess", "unit": "x" * 50}],
            questions=[{"name": "q", "question": "Melyik?", "default": 3},
                       {"name": "q", "question": "Again?"}, {"name": "nincs_kerdes"}]),
            self.TABLES, methods=library())
        self.assertEqual(parsed["methods"], ["oee"])
        self.assertEqual([(p["name"], p["value"], p["value_text"], p["source"])
                          for p in parsed["parameters"]],
                         [("arfolyam_eur", 1000.5, None, "request"),
                          ("datum", None, "2026-10-31", "assumption")])
        self.assertEqual(len(parsed["parameters"][1]["unit"]), 40)
        self.assertEqual([(q["name"], q["default"], q["options"]) for q in parsed["questions"]],
                         [("q", 3, [])])
        self.assertEqual(parse_plan(plan(step("a"), methods=["oee"]), self.TABLES)["methods"], [])

    def test_step_names_are_plain_unique_and_uses_keep_known_names(self):
        parsed = parse_plan(plan(
            step("Összesítés", uses=["szamla", "nincs"]),
            step("szamla", uses=["Összesítés", "PARTNER"]),
            step("select", uses=["szamla"]),
            step("", uses=["later"]), step("later", uses=["szamla"])), self.TABLES)
        self.assertEqual([s["name"] for s in parsed["steps"]],
                         ["osszesites", "szamla_2", "select_", "step_4", "later"])
        # a step that took a table's name is what a later step means by it
        self.assertEqual([s["uses"] for s in parsed["steps"]],
                         [["szamla"], ["osszesites", "partner"], ["szamla_2"], [], ["szamla_2"]])
        self.assertEqual([s["output"] for s in parsed["steps"]], [False] * 4 + [True])
        self.assertEqual(parsed["steps"][-1]["title"], "later")

    def test_a_plan_without_steps_or_over_the_limit_is_refused(self):
        for text, message in [("no json", "not a JSON"), (plan(), "empty \"steps\" list"),
                              (plan(steps="x"), "no \"steps\""),
                              (plan(step("a"), step("b")), "at most 1"),
                              (plan({"name": "a"}), "has no task")]:
            with self.subTest(message=message):
                with self.assertRaisesRegex(office_agent._BadReply, message):
                    parse_plan(text, self.TABLES, max_steps=1)

    def test_sql_is_read_from_json_a_fence_or_bare_text(self):
        self.assertEqual(parse_sql('{"sql": "SELECT 1"}'), "SELECT 1")
        self.assertEqual(parse_sql('```json\n{"sql": "SELECT 2"}\n```'), "SELECT 2")
        self.assertEqual(parse_sql("```sql\nSELECT 3\n```"), "SELECT 3")
        self.assertEqual(parse_sql("SELECT 4"), "SELECT 4")
        with self.assertRaises(office_agent._BadReply):
            parse_sql('{"query": "SELECT 5"}')

    def test_the_percent_columns_are_read_from_the_reply(self):
        self.assertEqual(office_agent.parse_percent(
            '{"sql": "SELECT 1", "percent": ["Kedvezmény", "arany", 3]}'),
            ["kedvezmeny", "arany"])
        for reply in ('{"sql": "SELECT 1"}', "SELECT 1", '{"sql": "x", "percent": "a"}'):
            self.assertEqual(office_agent.parse_percent(reply), [], reply)

    def test_an_empty_value_copied_from_the_data_reads_as_words(self):
        self.assertEqual(office_agent.user_text(
            "A fuvardíj `None`, a határidő = null (None).", "Hungarian"),
            "A fuvardíj nincs adat, a határidő = nincs adat (nincs adat).")
        self.assertEqual(office_agent.user_text("None of the offers is late.", "English"),
                         "None of the offers is late.")

    def test_the_boxs_name_for_the_files_of_a_task_is_not_shown_to_the_user(self):
        user_text = office_agent.user_text
        self.assertEqual(user_text("A munkapack egy másik fájljában van.", "Hungarian"),
                         "A kiválasztott fájlok egy másik fájljában van.")
        self.assertEqual(user_text("Not in the work pack.", "English"),
                         "Not in the selected files.")
        self.assertEqual(user_text("Work pack: see UC15.", "Danish"), "De valgte filer: see UC15.")
        self.assertEqual(user_text("Packaging cost per workpackage", "English"),
                         "Packaging cost per workpackage")

    def test_the_selected_files_keep_the_case_the_sentence_needs(self):
        # X25 (UC20): "A kiválasztott fájlok ez a kérdéssor nem szerepel."
        user_text = office_agent.user_text
        for text, want in (
                ("A munkacsomagban ez a kérdéssor nem szerepel.",
                 "A kiválasztott fájlokban ez a kérdéssor nem szerepel."),
                ("A munkacsomagban van, de nem ez a fájl.",
                 "A kiválasztott fájlokban van, de nem ez a fájl."),
                ("Hozzáadom a munkacsomaghoz.", "Hozzáadom a kiválasztott fájlokhoz."),
                ("Másolja a munkacsomagba.", "Másolja a kiválasztott fájlokba."),
                ("Nem hiányzik a munkacsomagból.", "Nem hiányzik a kiválasztott fájlokból."),
                ("A munkacsomag nem tartalmazza.", "A kiválasztott fájlok köre nem tartalmazza."),
                ("Átnéztem a munkacsomagot.", "Átnéztem a kiválasztott fájlokat."),
                ("Not in the work pack.", "Not in the selected files.")):
            self.assertEqual(user_text(text, "Hungarian" if "work" not in text else "English"),
                             want)
        self.assertEqual(user_text("Die Fragenliste ist nicht im Work Pack.", "German"),
                         "Die Fragenliste ist nicht in den ausgewählten Dateien.")
        self.assertEqual(user_text("Fügen Sie sie dem Arbeitspaket hinzu.", "German"),
                         "Fügen Sie sie den ausgewählten Dateien hinzu.")
        self.assertEqual(user_text("Den er ikke i arbejdspakken.", "Danish"),
                         "Den er ikke i de valgte filer.")

    def test_the_prompts_own_words_are_not_shown_to_the_user(self):
        user_text = office_agent.user_text
        self.assertEqual(user_text("A határidő a szerződésből (CONTEXT) olvasható.", "Hungarian"),
                         "A határidő a szerződésből olvasható.")
        self.assertEqual(user_text("Default opció: napi bontás; default érték 8.", "Hungarian"),
                         "Alapértelmezett opció: napi bontás; alapértelmezett érték 8.")
        self.assertEqual(user_text("The default is daily.", "English"), "The default is daily.")
        self.assertEqual(user_text("`default` stays", "Hungarian"), "`default` stays")

    def test_a_step_title_is_the_plans_or_words_made_of_the_name(self):
        parsed = parse_plan(plan(
            step("get_role_requirements", title="Szerepkör-követelmények"),
            step("check_duplicates", output=True)), self.TABLES)
        self.assertEqual([s["title"] for s in parsed["steps"]],
                         ["Szerepkör-követelmények", "Check duplicates"])

    def test_document_texts_stay_within_the_budget(self):
        block = texts_block([("a.docx", "x" * 50), ("b.pdf", "  "), ("c.pdf", "y" * 50),
                             ("d.pdf", "z")], per_file=30, total=60)
        self.assertIn("DOCUMENT a.docx:\n" + "x" * 30 + "\n[... cut: 30 of 50", block)
        self.assertNotIn("b.pdf", block)
        self.assertIn("y" * 30 + "\n[... cut: 30 of 50", block)
        self.assertIn("DOCUMENT d.pdf: (left out", block)

    def test_the_planners_text_budget_falls_back_to_the_default_and_is_capped(self):
        name = "ADAPTER_TASK_PLAN_TEXT_TOTAL_CHARS"
        for raw, expected in (("", 20000), ("abc", 20000), ("0", 20000), ("-5", 20000),
                              ("1e5", 20000), (" 50000 ", 50000), ("500000", 100000)):
            with mock.patch.dict(os.environ, {name: raw}):
                self.assertEqual(office_agent._env_chars(name, 20000), expected, raw)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(office_agent._env_chars(name, 6000), 6000)


class LlmModelTest(unittest.TestCase):
    def test_calls_go_unstreamed_as_json_behind_the_background_gate(self):
        entered = []

        class Gate:
            @contextmanager
            def background(self):
                entered.append("background")
                yield

        with mock.patch.object(llm, "GENERATE", "on"), \
                mock.patch.object(llm, "_chat_call", return_value=("{}", 12, 3)) as chat:
            reply = office_agent.LlmModel(Gate())("sys", "user", num_predict=99)
        self.assertEqual(reply, {"content": "{}", "tokens": 12})
        self.assertEqual(entered, ["background"])
        kwargs = chat.call_args.kwargs
        self.assertEqual((kwargs["stream"], kwargs["response_format"], kwargs["num_predict"]),
                         (False, "json", 99))

    def test_with_thinking_on_the_reasoning_gets_a_budget_of_its_own(self):
        with mock.patch.object(llm, "GENERATE", "on"), mock.patch.object(llm, "THINK", "on"), \
                mock.patch.object(llm, "_chat_call", return_value=("{}", 12, 3)) as chat:
            office_agent.LlmModel()("sys", "user", num_predict=99)
        self.assertEqual(chat.call_args.kwargs["num_predict"],
                         99 + office_agent.THINK_NUM_PREDICT)

    def test_a_calls_own_thinking_level_replaces_the_global_one_with_its_budget(self):
        def chat(*args, **kwargs):
            llm._LAST_CALL.done_reason = "length"
            llm._LAST_CALL.thinking_chars = 500
            return "{", 12, 3

        for think_global, think, budget in (("off", "low", 99 + office_agent.THINK_NUM_PREDICT),
                                            ("on", False, 99)):
            with mock.patch.object(llm, "GENERATE", "on"), \
                    mock.patch.object(llm, "THINK", think_global), \
                    mock.patch.object(llm, "_chat_call", side_effect=chat) as mocked:
                reply = office_agent.LlmModel()("sys", "user", num_predict=99, think=think)
            self.assertEqual((mocked.call_args.kwargs["think"],
                              mocked.call_args.kwargs["num_predict"]), (think, budget))
            self.assertEqual(reply, {"content": "{", "tokens": 12, "cut": True,
                                     "thinking_chars": 500})

    def test_switched_off_generation_is_refused(self):
        with mock.patch.object(llm, "GENERATE", "off"):
            with self.assertRaises(office_agent.AgentError):
                office_agent.LlmModel()("sys", "user")

    def test_a_reply_carries_the_hashes_of_its_call_into_the_model_calls(self):
        # 36/1 (Z1): the run's model calls say which input each got and what came back
        def chat(*args, **kwargs):
            llm._LAST_CALL.input_sha, llm._LAST_CALL.output_sha = "in-1", "out-1"
            return "{}", 12, 3

        with mock.patch.object(llm, "GENERATE", "on"), \
                mock.patch.object(llm, "_chat_call", side_effect=chat):
            reply = office_agent.LlmModel()("sys", "user", num_predict=99)
        self.assertEqual(reply, {"content": "{}", "tokens": 12, "input_sha": "in-1",
                                 "output_sha": "out-1"})
        store = TableStore()
        self.addCleanup(store.close)
        store.load("szamla", HEADER, ROWS, source={"file": "szamla.xlsx"})
        model = ScriptedModel(dict(reply, content=plan(step("osszesites", output=True))),
                              dict(reply, content=sql("SELECT count(*) AS n FROM szamla"),
                                   input_sha="in-2", output_sha="out-2"))
        result = office_agent.run("Hány sor?", store, "WORK PACK", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual([(call["role"], call["input_sha"], call["output_sha"])
                          for call in result["model_calls"]],
                         [("plan", "in-1", "out-1"), ("sql", "in-2", "out-2")])


class SourceGapTest(unittest.TestCase):
    """X26: UC14's matrix wrote KOV-04..12 from one "no commitment" template with no
    source; the request asked for the source of each."""

    REQUEST = "Megfelelési mátrix: minden követelményhez a vállalás és a forrása."
    TEMPLATED = ("SELECT k.azonosito AS \"Azonosító\", CASE k.azonosito WHEN 'R-1' THEN "
                 "'50 licenc' ELSE 'nincs vállalás' END AS \"Vállalás\", CASE k.azonosito "
                 "WHEN 'R-1' THEN 'ajanlat.docx 3.1' ELSE '' END AS \"Forrás\" FROM kov k "
                 "ORDER BY k.azonosito")
    LOOKED_UP = ("SELECT k.azonosito AS \"Azonosító\", CASE k.azonosito WHEN 'R-1' THEN "
                 "'50 licenc' WHEN 'R-2' THEN 'magyar felület' ELSE 'nincs vállalás' END AS "
                 "\"Vállalás\", CASE k.azonosito WHEN 'R-1' THEN 'ajanlat.docx 3.1' WHEN 'R-2' "
                 "THEN 'ajanlat.docx 3.4' ELSE '' END AS \"Forrás\" FROM kov k "
                 "ORDER BY k.azonosito")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("kov", ["Azonosító", "Követelmény"],
                        [["R-1", "Licenc"], ["R-2", "Magyar felület"], ["R-3", "Mobil"]],
                        source={"file": "kovetelmenyek.xlsx"})

    def run_task(self, *replies, request=REQUEST):
        model = ScriptedModel(plan(step("matrix", "matrix", uses=["kov"], output=True,
                                        title="Mátrix")), *replies)
        result = office_agent.run(request, self.store, "WORK PACK: kovetelmenyek.xlsx",
                                  [("ajanlat.docx", "3.4 Magyar felület.")], model=model,
                                  lang="Hungarian", methods=False, rules=False)
        return model, result

    def test_rows_with_no_source_are_asked_once_to_be_looked_up(self):
        model, result = self.run_task(sql(self.TEMPLATED), sql(self.LOOKED_UP))
        ask = model.calls[2]["user"]
        self.assertIn("column Forrás names no source in 2 of its 3 rows: R-2, R-3", ask)
        self.assertIn("A row without a source is not a result", ask)
        self.assertEqual(result["tables"][0]["rows"][1], ["R-2", "magyar felület",
                                                          "ajanlat.docx 3.4"])
        self.assertEqual(result["steps"][0]["attempts"], 2)
        # R-3 stays without a source: the engine's control marks it
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertTrue(any(control["wording"]["key"] == "control_source_gaps"
                            for control in result["controls"]))

    def test_the_result_before_the_look_up_stands_when_no_later_query_runs(self):
        bad = sql("SELECT nincs FROM kov")
        model, result = self.run_task(sql(self.TEMPLATED), bad, bad, bad)
        self.assertEqual(len(model.calls), 5)
        self.assertEqual(result["steps"][0]["status"], office_agent.STEP_DONE)
        self.assertEqual(result["steps"][0]["sql"], self.TEMPLATED)
        self.assertEqual(result["tables"][0]["rows"][1], ["R-2", "nincs vállalás", ""])

    def test_a_request_that_names_no_source_is_not_asked(self):
        model, result = self.run_task(sql(self.TEMPLATED), request="Megfelelési mátrix.")
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(result["status"], office_agent.DONE)


class RequirementRegisterTest(unittest.TestCase):
    """38/1 (UC14 .54): the matrix's requirements written by the model ("legalább 24
    hüvelyk" for KOV-01, "hazai szerverhelyszín" for KOV-08) and a reasoning of another row
    (the kiosk on KOV-04): the requirements come back verbatim from the register by their
    code, and the rows written against another requirement lose their verdict."""

    HEADERS = ["követelmény", "típus", "leírás", "terület"]
    ROWS = [["KOV-01", "kötelező", "6 db érintőképernyős sorszámkiadó kioszk", "Eszközök"],
            ["KOV-04", "kötelező", "Magyar és angol nyelvű betegfelület", "Felület"],
            ["KOV-07", "kötelező", "Adatok tárolása kizárólag az EU területén", "Adatvédelem"],
            ["KOV-08", "kötelező", "Akadálymentes betegfelület (WCAG 2.1 AA)", "Felület"],
            ["KOV-10", "értékelt", "Jótállás legalább 36 hónap", "Támogatás"]]
    MATRIX = (
        "SELECT k.kovetelmeny AS \"Kód\", CASE k.kovetelmeny "
        "WHEN 'KOV-01' THEN 'Legalább 24 hüvelykes kioszk' "
        "WHEN 'KOV-04' THEN 'Magyar és angol nyelvű felület' "
        "WHEN 'KOV-07' THEN 'Adatok tárolása kizárólag az EU területén' "
        "WHEN 'KOV-08' THEN 'Hazai szerverhelyszín' "
        "ELSE 'Jótállás legalább 36 hónap' END AS \"Követelmény\", CASE k.kovetelmeny "
        "WHEN 'KOV-01' THEN '6 db kioszk, 21,5 hüvelykes' "
        "WHEN 'KOV-04' THEN 'Magyar, angol és német felület' "
        "WHEN 'KOV-07' THEN 'Frankfurt (EU) adatközpont' "
        "WHEN 'KOV-08' THEN '' ELSE '24 hónap jótállás' END AS \"Ajánlati vállalás\", "
        "CASE k.kovetelmeny WHEN 'KOV-01' THEN 'Eltérés' WHEN 'KOV-08' THEN 'Hiány' "
        "WHEN 'KOV-10' THEN 'Eltérés' ELSE 'Teljesül' END AS \"Állapot\", CASE k.kovetelmeny "
        "WHEN 'KOV-01' THEN 'Eltérés: a követelmény legalább 24 hüvelyk, az ajánlat 21,5' "
        "WHEN 'KOV-04' THEN 'Teljesül: 6 db kioszk vállalva' "
        "WHEN 'KOV-07' THEN 'Teljesül: az adatok az EU-ban maradnak' "
        "WHEN 'KOV-08' THEN 'Hiány: a követelmény hazai szerverhelyszín' "
        "ELSE 'Eltérés: 24 hónap a 36 helyett' END AS \"Indoklás\" "
        "FROM kov k ORDER BY k.kovetelmeny")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("kov", self.HEADERS, self.ROWS, source={"file": "kovetelmenyek.csv"})

    def run_task(self, *replies):
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix")),
            sql(self.MATRIX), *replies)
        result = office_agent.run("Megfelelési mátrix az ajánlatról.", self.store,
                                  "WORK PACK: kovetelmenyek.csv", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        return model, result

    def test_requirements_come_from_the_register_and_invented_rows_are_not_verified(self):
        with mock.patch.dict(os.environ, {"ADAPTER_REASONING_REGEN": "off"}):
            _, result = self.run_task(json.dumps({"cause": "-", "fixes": []}))
        rows = result["tables"][0]["rows"]
        self.assertEqual([row[1] for row in rows], [row[2] for row in self.ROWS])
        step_ = result["steps"][0]
        self.assertEqual([(entry["code"], entry["suspect"]) for entry in step_["restored"]],
                         [("KOV-01", True), ("KOV-04", False), ("KOV-08", True)])
        self.assertEqual([(fix["row"], fix["reason"]) for fix in step_["guarded"]],
                         [(0, "invented"), (1, "slipped"), (3, "requirement")])
        self.assertEqual([row[3] for row in rows],
                         ["Nem igazolt", "Nem igazolt", "Teljesül", "Nem igazolt", "Eltérés"])
        self.assertIn("Hazai szerverhelyszín", rows[3][4])
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertIn("KOV-08", keys["control_reasoning"]["wording"]["items"])
        self.assertEqual(result["status"], office_agent.PARTIAL)

    def test_a_row_written_for_another_requirement_is_asked_again(self):
        model, result = self.run_task(
            json.dumps({"cells": {"Állapot": "Eltérés", "Indoklás": "Eltérés: 6 db kioszk, "
                                  "de 21,5 hüvelykes"}}, ensure_ascii=False),
            json.dumps({"cells": {"Állapot": "Teljesül", "Indoklás": "Teljesül: magyar és "
                                  "angol felület vállalva"}}, ensure_ascii=False),
            json.dumps({"cells": {"Állapot": "Hiány", "Indoklás": "Hiány: az ajánlat nem "
                                  "vállal WCAG 2.1 AA akadálymentességet"}},
                       ensure_ascii=False),
            json.dumps({"cause": "-", "fixes": []}))
        step_ = result["steps"][0]
        self.assertEqual([(entry["row"], entry["reason"], entry["outcome"])
                          for entry in step_["regenerated"]],
                         [(0, "invented", "accepted"), (1, "slipped", "accepted"),
                          (3, "requirement", "accepted")])
        self.assertEqual([row[3] for row in result["tables"][0]["rows"]],
                         ["Eltérés", "Teljesül", "Teljesül", "Hiány", "Eltérés"])
        self.assertIn("The row was written for another requirement (\"Hazai "
                      "szerverhelyszín\")", model.calls[4]["user"])
        self.assertIn("REQUIREMENT (KOV-08): Akadálymentes betegfelület (WCAG 2.1 AA)",
                      model.calls[4]["user"])


class OfferLookupTest(unittest.TestCase):
    """39/1 (UC14 .56): the matrix joined the register on the extracted parameters and
    wrote "Hiány" for the SMS the offer's 3.7 commits to; the true gap (WCAG) stays."""

    HEADERS = ["követelmény", "típus", "leírás", "terület"]
    ROWS = [["KOV-08", "kötelező", "Akadálymentes betegfelület (WCAG 2.1 AA)", "Felület"],
            ["KOV-09", "értékelt", "SMS-értesítés a beteg sorra kerülése előtt", "Funkció"]]
    MATRIX = (
        "SELECT k.kovetelmeny AS \"Kód\", k.leiras AS \"Követelmény\", 'nincs vállalás' "
        "AS \"Ajánlati vállalás\", 'Hiány' AS \"Állapot\", 'Hiány: nincs vállalás az "
        "ajánlatban' AS \"Indoklás\" FROM kov k ORDER BY k.kovetelmeny")
    OFFER = ("**3.3. Nyelvek.** A betegfelület magyar, angol és német nyelven érhető el.\n"
             "**3.7. Értesítés.** SMS-értesítés a beteg sorra kerülése előtt, beállítható "
             "időzítéssel.")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("kov", self.HEADERS, self.ROWS, source={"file": "kovetelmenyek.csv"})

    def run_task(self, *replies):
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix")),
            sql(self.MATRIX), *replies)
        result = office_agent.run("Megfelelési mátrix az ajánlatról.", self.store,
                                  "WORK PACK: kovetelmenyek.csv, ajanlat.md",
                                  [("ajanlat.md", self.OFFER)], model=model,
                                  lang="Hungarian", methods=False, rules=False)
        return model, result

    def test_a_missing_commitment_the_offer_names_is_not_verified(self):
        with mock.patch.dict(os.environ, {"ADAPTER_REASONING_REGEN": "off"}):
            _, result = self.run_task(json.dumps({"cause": "-", "fixes": []}))
        rows = result["tables"][0]["rows"]
        self.assertEqual([row[3] for row in rows], ["Hiány", "Nem igazolt"])
        self.assertIn("Az ajánlat említi a tárgyát („**3.7. Értesítés.** SMS", rows[1][4])
        step_ = result["steps"][0]
        self.assertEqual([(entry["code"], entry["path"]) for entry in step_["overlooked"]],
                         [("KOV-09", "ajanlat.md")])
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertIn("KOV-09", keys["control_reasoning"]["wording"]["items"])
        self.assertEqual(result["status"], office_agent.PARTIAL)

    def test_the_overlooked_row_is_judged_again_from_the_offer(self):
        model, result = self.run_task(
            json.dumps({"cells": {"Ajánlati vállalás": "SMS-értesítés a beteg sorra "
                                  "kerülése előtt (3.7)", "Állapot": "Teljesül",
                                  "Indoklás": "Teljesül: a 3.7 pont vállalja"}},
                       ensure_ascii=False),
            json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual([row[3] for row in result["tables"][0]["rows"]],
                         ["Hiány", "Teljesül"])
        self.assertEqual([(entry["row"], entry["reason"], entry["outcome"])
                          for entry in result["steps"][0]["regenerated"]],
                         [(1, "overlooked", "accepted")])
        self.assertIn("**3.7. Értesítés.** SMS-értesítés", model.calls[2]["user"])


class ComplianceGuardTest(unittest.TestCase):
    """X26: the model paired the requirements with commitments by CASE literals that
    slipped a row; each slipped "met" was counted as met by the summary built on it."""

    MATRIX = ("SELECT k.azonosito AS \"Azonosító\", k.kovetelmeny AS \"Követelmény\", "
              "CASE k.azonosito WHEN 'R-1' THEN '50 felhasználói licenc' "
              "WHEN 'R-2' THEN 'Hibaelhárítás nyolc órán belül' "
              "WHEN 'R-3' THEN 'Magyar nyelvű kezelőfelület' ELSE '' END "
              "AS \"Ajánlati vállalás\", 'teljesül' AS \"Megfelelés\" FROM kov k "
              "ORDER BY k.azonosito")
    SUMMARY = ("SELECT megfeleles AS allapot, count(*) AS db FROM matrix "
               "GROUP BY megfeleles ORDER BY allapot")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("kov", ["Azonosító", "Követelmény"],
                        [["R-1", "Felhasználói licenc legalább 40"],
                         ["R-2", "Magyar nyelvű felület"],
                         ["R-3", "Hibaelhárítás négy órán belül"],
                         ["R-4", "Mobilalkalmazás"]], source={"file": "kovetelmenyek.xlsx"})

    def test_an_unbacked_met_is_downgraded_before_the_summary_reads_it(self):
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix"),
                 step("osszesites", "count per status", uses=["matrix"], output=True,
                      title="Összesítés")),
            sql(self.MATRIX), sql(self.SUMMARY))
        result = office_agent.run("Megfelelési mátrix az ajánlatról.", self.store,
                                  "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        matrix, summary = result["tables"]
        # The slipped commitments move back to their own requirement, in the stored
        # table too: R-2 is then backed, R-3 asks for four hours, the offer says eight.
        self.assertEqual([row[2:] for row in matrix["rows"]],
                         [["50 felhasználói licenc", "teljesül"],
                          ["Magyar nyelvű kezelőfelület", "teljesül"],
                          ["Hibaelhárítás nyolc órán belül", "eltérés"],
                          ["", "nincs vállalás"]])
        self.assertEqual(summary["rows"], [["eltérés", 1], ["nincs vállalás", 1],
                                           ["teljesül", 2]])
        self.assertEqual([(fix["row"], fix["reason"]) for fix in result["steps"][0]["guarded"]],
                         [(1, "moved_met"), (2, "moved_deviation"), (3, "no_commitment")])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        control = next(control for control in result["controls"]
                       if control["wording"]["key"] == "control_compliance")
        self.assertEqual((control["status"], control["rows"]), (office_agent.CHECK_FAILED, 3))
        self.assertEqual(control["wording"]["column"], "Megfelelés")
        rule = task_report.phrase("control_compliance", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("3 sor javítva", rule)
        self.assertIn("R-2 Magyar nyelvű felület (Hibaelhárítás nyolc órán belül -> "
                      "Magyar nyelvű kezelőfelület)", rule)
        self.assertIn("R-3 Hibaelhárítás négy órán belül (teljesül -> eltérés)", rule)

    def test_a_checklist_agrees_with_the_matrix(self):
        # 35/3 (UC20 fix2): the submission checklist said "kész" where the matrix said
        # "Nem igazolt", and "hiányos" where the matrix said "teljesül"
        matrix = ("SELECT 'K01' AS \"Azonosító\", 'Jótállás legalább 24 hónap' AS "
                  "\"Követelmény\", '24 hónap jótállás' AS \"Ajánlati vállalás\", 'teljesül' AS "
                  "\"Megfelelés\" UNION ALL SELECT 'K02', 'MID tanúsítvány', 'MID tanúsítvány', "
                  "'Nem igazolt' UNION ALL SELECT 'K03', 'IP68 védettség', 'IP68 védettség', "
                  "'teljesül'")
        checklist = ("SELECT 'K01' AS \"Kód\", 'kész' AS \"Ellenőrzés állapota\" UNION ALL "
                     "SELECT 'K02', 'kész' UNION ALL SELECT 'K03', 'hiányos'")
        fixed = checklist.replace("'hiányos'", "'kész'")
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix"),
                 step("lista", "submission checklist", uses=["matrix"], output=True,
                      title="Beadási ellenőrzőlista")),
            sql(matrix), sql(checklist),
            json.dumps({"cause": "wrong", "fixes": [{"kind": "step", "name": "lista",
                                                     "sql": fixed}]}))
        result = office_agent.run("Megfelelési mátrix és beadási ellenőrzőlista.", self.store,
                                  "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(len(model.calls), 4)
        self.assertIn("- item_against_beadasi_ellenorzolista: Beadási ellenőrzőlista: holds "
                      "K03 open (or lists them as exceptions), though the matrix Megfelelési "
                      "mátrix holds them met", model.calls[3]["user"])
        main, listed = result["tables"]
        # the matrix is not rewritten by another table's verdict
        self.assertEqual([row[3] for row in main["rows"]],
                         ["teljesül", "Nem igazolt", "teljesül"])
        self.assertEqual([row[1] for row in listed["rows"]], ["kész", "Nem igazolt", "kész"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if control["wording"]["key"] == "control_sync")
        self.assertEqual(control["name"], "content_sync_beadasi_ellenorzolista")
        rule = task_report.phrase("control_sync", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("1 sorban a mátrix ítélete került be: K02 (kész -> Nem igazolt)", rule)

    def test_a_checklist_whose_step_failed_is_built_by_rule(self):
        # 46/3 (AG5, UC20 .62 run 2): "Beadási ellenőrzőlista: nem készült el"
        matrix = ("SELECT 'K01' AS \"Azonosító\", 'Jótállás legalább 24 hónap' AS "
                  "\"Követelmény\", '24 hónap jótállás' AS \"Ajánlati vállalás\", 'teljesül' AS "
                  "\"Megfelelés\" UNION ALL SELECT 'K02', 'MID tanúsítvány', 'nincs', "
                  "'Nem igazolt' UNION ALL SELECT 'K03', 'IP68 védettség', 'IP68 védettség', "
                  "'teljesül'")
        broken = sql("SELECT nincs_ilyen FROM nincs_ilyen_tabla")
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix"),
                 step("lista", "submission checklist", uses=["matrix"], output=True,
                      title="Beadási ellenőrzőlista")),
            sql(matrix), broken, broken, broken, broken)
        result = office_agent.run("Megfelelési mátrix és beadási ellenőrzőlista.", self.store,
                                  "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual([step["status"] for step in result["steps"]],
                         ["done", "done"])
        main, listed = result["tables"]
        self.assertEqual(listed["name"], "Beadási ellenőrzőlista")
        self.assertEqual([row[0] for row in listed["rows"]], ["K01", "K02", "K03"])
        # every item judged as the matrix judges it (as it stands after the review)
        self.assertEqual([row[3] == "Teljesül" for row in listed["rows"]],
                         [row[3] == "teljesül" for row in main["rows"]])
        self.assertEqual(listed["rows"][1][3], "Nem igazolt")
        self.assertEqual([row[3] for row in listed["rows"]],
                         ["Teljesül", "Nem igazolt", "Teljesül"])
        control = next(control for control in result["controls"]
                       if control["wording"]["key"] == "control_checklist_built")
        self.assertEqual(control["wording"]["items"], "K01, K02, K03")
        self.assertEqual(result["status"], office_agent.PARTIAL)
        # a request that does not ask for a checklist builds none
        other = office_agent.run("Megfelelési mátrix.", self.store, "WORK PACK: k.xlsx", (),
                                 model=ScriptedModel(
                                     plan(step("matrix", "compliance matrix", uses=["kov"],
                                               output=True, title="Megfelelési mátrix")),
                                     sql(matrix)),
                                 lang="Hungarian", methods=False, rules=False)
        self.assertEqual(len(other["tables"]), 1)

    def test_a_list_of_deviations_out_of_step_goes_to_the_reviewer(self):
        # 36/2 (UC20 .53): the list's K05 row empty, K12's holding the references' "300 db"
        matrix = ("SELECT 'K01' AS \"Azonosító\", 'Jótállás legalább 24 hónap' AS "
                  "\"Követelmény\", '24 hónap jótállás' AS \"Ajánlati vállalás\", 'teljesül' AS "
                  "\"Megfelelés\" UNION ALL SELECT 'K05', 'MID tanúsítvány DN100-DN400', "
                  "'MID tanúsítvány DN50-DN300', 'Nem igazolt' UNION ALL SELECT 'K12', "
                  "'Hibaelhárítás 24 órán belül', 'Hibaelhárítás 48 órán belül', 'eltérés'")
        listed = ("SELECT 'K05' AS \"Kód\", '' AS \"Eltérés\", '' AS \"Javaslat\" UNION ALL "
                  "SELECT 'K12', 'REF-07: 300 db mérő', 'egyeztetés'")
        fixed = ("SELECT 'K05' AS \"Kód\", 'MID csak DN50-DN300' AS \"Eltérés\", 'bővítés' AS "
                 "\"Javaslat\" UNION ALL SELECT 'K12', '48 óra a kért 24 óra helyett', "
                 "'egyeztetés'")
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix"),
                 step("lista", "list of deviations", uses=["matrix"], output=True,
                      title="Eltéréslista")),
            sql(matrix), sql(listed),
            json.dumps({"cause": "joined by order", "fixes": [
                {"kind": "step", "name": "lista", "sql": fixed}]}))
        result = office_agent.run("Megfelelési mátrix és eltéréslista.", self.store,
                                  "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(len(model.calls), 4)
        self.assertIn("- item_aligned_eltereslista: Eltéréslista: the rows of K05, K12 hold "
                      "another item's content or none", model.calls[3]["user"])
        self.assertIn("joining the matrix on the item's code", model.calls[3]["user"])
        self.assertNotIn("control_item_aligned", [control["wording"]["key"]
                                                  for control in result["controls"]
                                                  if control.get("engine")])
        self.assertEqual(result["tables"][1]["rows"][1][1], "48 óra a kért 24 óra helyett")

    def test_a_correction_that_drops_the_status_column_and_shifts_the_rows_is_refused(self):
        # 39/2 (UC20 .56): the reviewer, sent a list out of step, wrote the matrix again by
        # the order of its rows without the status column: K07 held K05's "MID B+D", K14
        # K12's "SLA 48 óra", and the guard saw no matrix any more
        matrix = ("SELECT 'K04' AS \"Azonosító\", 'IP68 védettség' AS \"Követelmény\", "
                  "'IP68 védettség' AS \"Ajánlati vállalás\", 'teljesül' AS \"Megfelelés\" "
                  "UNION ALL SELECT 'K05', 'MID tanúsítvány DN100-DN400', 'MID B+D "
                  "DN50-DN300', 'eltérés' UNION ALL SELECT 'K07', 'Robbanásbiztos kivitel', "
                  "'Ex tanúsítvány megújítás alatt', 'eltérés' UNION ALL SELECT 'K12', "
                  "'Hibaelhárítás 24 órán belül', 'SLA 48 óra', 'eltérés' UNION ALL SELECT "
                  "'K14', 'Kezelői oktatás', 'Kezelői oktatás 2 alkalom', 'teljesül'")
        listed = ("SELECT 'K05' AS \"Kód\", '' AS \"Eltérés\", '' AS \"Javaslat\" UNION ALL "
                  "SELECT 'K07', 'Ex tanúsítvány megújítás alatt', 'pótlás' UNION ALL "
                  "SELECT 'K12', '48 óra a kért 24 óra helyett', 'egyeztetés'")
        shifted = ("SELECT 'K04' AS \"Azonosító\", 'IP68 védettség' AS \"Követelmény\", "
                   "'DN50-DN400 mérettartomány' AS \"Ajánlati vállalás\" UNION ALL SELECT "
                   "'K05', 'MID tanúsítvány DN100-DN400', 'IP68 védettség' UNION ALL SELECT "
                   "'K07', 'Robbanásbiztos kivitel', 'MID B+D' UNION ALL SELECT 'K12', "
                   "'Hibaelhárítás 24 órán belül', 'Ex tanúsítvány' UNION ALL SELECT 'K14', "
                   "'Kezelői oktatás', 'SLA 48 óra'")
        fixed = listed.replace("'' AS \"Eltérés\", '' AS \"Javaslat\"",
                               "'MID csak DN50-DN300' AS \"Eltérés\", 'bővítés' AS "
                               "\"Javaslat\"")
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix"),
                 step("lista", "list of deviations", uses=["matrix"], output=True,
                      title="Eltéréslista")),
            sql(matrix), sql(listed),
            json.dumps({"cause": "joined by order", "fixes": [
                {"kind": "step", "name": "matrix", "sql": shifted},
                {"kind": "step", "name": "lista", "sql": fixed}]}, ensure_ascii=False))
        result = office_agent.run("Megfelelési mátrix és eltéréslista.", self.store,
                                  "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(len(model.calls), 4)
        refused = {fix["name"]: fix for fix in result["fixes"][0]["fixes"]}
        self.assertIn("lost its status column", refused["matrix"]["error"])
        self.assertIsNone(refused["lista"]["error"])
        main, listed_ = result["tables"]
        self.assertEqual(main["columns"][-1], "Megfelelés")
        self.assertEqual([(row[0], row[2], row[3]) for row in main["rows"]],
                         [("K04", "IP68 védettség", "teljesül"),
                          ("K05", "MID B+D DN50-DN300", "eltérés"),
                          ("K07", "Ex tanúsítvány megújítás alatt", "eltérés"),
                          ("K12", "SLA 48 óra", "eltérés"),
                          ("K14", "Kezelői oktatás 2 alkalom", "teljesül")])
        self.assertEqual(result["steps"][0]["sql"], matrix)
        self.assertEqual(listed_["rows"][0], ["K05", "MID csak DN50-DN300", "bővítés"])

    def test_guard_corrected_reasonings_and_counts_are_not_sent_to_the_reviewer(self):
        # 39/2 (UC20 .56): the guard's per-row corrections (here a count left short) are
        # reported, the matrix is not handed to the reviewer to be written again
        matrix = ("SELECT 'K10' AS \"Azonosító\", '3 db referencia az elmúlt 5 évből' AS "
                  "\"Követelmény\", '3 db referencia' AS \"Ajánlati vállalás\", 'teljesül' AS "
                  "\"Megfelelés\", 'Teljesül: 3 db referencia' AS \"Indoklás\"")
        fix = {"row": 0, "column": "indoklas", "old": "x", "new": "y", "reason": "count",
               "requirement": "K10", "cells": []}
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix")),
            sql(matrix))
        with mock.patch.object(office_agent.compliance_guard, "review",
                               return_value=[fix]):
            result = office_agent.run("Megfelelési mátrix.", self.store,
                                      "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                      lang="Hungarian", methods=False, rules=False)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(result["fixes"], [])
        keys = {control["wording"]["key"] for control in result["controls"]
                if control.get("engine")}
        self.assertIn("control_reasoning", keys)
        self.assertEqual(result["status"], office_agent.PARTIAL)

    def test_a_list_of_deviations_takes_the_rows_it_left_out(self):
        # 38/2 (UC20 .54): the text named six deviations, the list held three; the rows
        # it left out are built from the matrix, the text gets the matrix's counts
        matrix = ("SELECT 'K03' AS \"Azonosító\", 'Pontosság ±0,3%' AS \"Követelmény\", "
                  "'Pontosság ±0,5%' AS \"Ajánlati vállalás\", 'eltérés' AS \"Megfelelés\" "
                  "UNION ALL SELECT 'K04', 'IP68 védettség', 'IP68 védettség', 'teljesül' "
                  "UNION ALL SELECT 'K07', 'Ex kivitel 2-es zóna', 'Ex kivitel megújítás "
                  "alatt', 'eltérés' UNION ALL SELECT 'K10', '3 db referencia', '2 db "
                  "referencia', 'eltérés'")
        listed = ("SELECT 'K03' AS \"Kód\", 'Pontosság ±0,3%' AS \"Követelmény\", "
                  "'eltérés' AS \"Megfelelés\"")
        model = ScriptedModel(
            plan(step("matrix", "compliance matrix", uses=["kov"], output=True,
                      title="Megfelelési mátrix"),
                 step("lista", "list of deviations", uses=["matrix"], output=True,
                      title="Eltéréslista")),
            sql(matrix), sql(listed))
        result = office_agent.run("Megfelelési mátrix és eltéréslista.", self.store,
                                  "WORK PACK: kovetelmenyek.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(len(model.calls), 3)
        self.assertEqual(result["tables"][1]["rows"],
                         [["K03", "Pontosság ±0,3%", "eltérés"],
                          ["K07", "Ex kivitel 2-es zóna", "eltérés"],
                          ["K10", "3 db referencia", "eltérés"]])
        control = next(control for control in result["controls"]
                       if control["wording"]["key"] == "control_completed")
        rule = task_report.phrase("control_completed", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("2 hiányzó sor került be a mátrixból: K07, K10", rule)
        self.assertIn("A(z) „Megfelelési mátrix” mátrix ítéletei a sorai alapján: eltérés 3: "
                      "K03, K07, K10; teljesül 1: K04", result["plan"]["assumptions"])


class DatesTest(StoreCase):
    """AJ7 (test 20: 36 documents of 12 driver data sheets): the analyst rebuilt the
    sheets' dates by hand, the ones it got wrong fell out of the 90-day filter, and the
    period counted from the date the sheets were filled in, not from the box's date."""

    def setUp(self):
        super().setUp()
        self.store.load("adatlap", ["Okmány", "Érvényes"],
                        [["Jogosítvány", "20/12/2026"], ["GKI-kártya", "15/01/2027"],
                         ["Orvosi", "határozatlan"]], source={"file": "adatlap.docx"})

    def test_a_step_passing_unread_dates_is_asked_again_with_them(self):
        by_hand = ("SELECT okmany, substr(ervenyes, 7, 4) || '-' || substr(ervenyes, 1, 2) || "
                   "'-' || substr(ervenyes, 4, 2) AS lejarat FROM adatlap WHERE "
                   "days_between('2026-12-13', lejarat) BETWEEN 0 AND 90")
        read = ("SELECT okmany, to_date(ervenyes) AS lejarat FROM adatlap WHERE "
                "days_between('2026-12-13', to_date(ervenyes)) BETWEEN 0 AND 90")
        model = ScriptedModel(plan(step("lejaro", uses=["adatlap"], output=True)),
                              sql(by_hand), sql(read))
        result = self.run_task(model)
        self.assertEqual(result["status"], office_agent.DONE)
        done = result["steps"][0]
        self.assertEqual((done["rows"], done["attempts"]), (2, 2))
        again = model.calls[2]["user"]
        self.assertIn("'2026-20-12', '2027-15-01'", again)
        self.assertIn("to_date(column)", again)
        self.assertEqual(result["tables"][0]["rows"],
                         [["Jogosítvány", "2026-12-20"], ["GKI-kártya", "2027-01-15"]])

    def test_the_box_date_is_in_the_prompts_and_checked_as_a_parameter(self):
        parameters = [{"name": "today", "value": "2026-12-13", "source": "box"},
                      {"name": "kitoltes", "value": "2026.11.30.", "source": "box"}]
        model = ScriptedModel(
            plan(step("lejaro", uses=["adatlap"], output=True), parameters=parameters),
            sql("SELECT okmany FROM adatlap WHERE days_between((SELECT value_text FROM "
                "task_parameters WHERE name = 'today'), ervenyes) BETWEEN 0 AND 90"))
        result = self.run_task(model, today=datetime.date(2026, 12, 13))
        self.assertIn("TODAY: 2026-12-13 (the box's date)", model.calls[0]["user"])
        self.assertIn("TODAY: 2026-12-13", model.calls[1]["user"])
        self.assertEqual([(p["name"], p["value_text"], p["source"])
                          for p in result["parameters"]],
                         [("today", "2026-12-13", "box"), ("kitoltes", "2026.11.30.",
                                                           "unverified")])
        self.assertEqual(result["tables"][0]["rows"], [["Jogosítvány"], ["GKI-kártya"]])
    def test_a_join_repeating_rows_is_asked_again_and_a_confirmation_kept(self):
        fanned = "SELECT a.okmany, b.ervenyes FROM adatlap a JOIN adatlap b ON 1 = 1"
        model = ScriptedModel(plan(step("lista", uses=["adatlap"], output=True)),
                              sql(fanned), sql(fanned))
        result = self.run_task(model)
        self.assertIn("returns 9 rows, more than its 1 source tables hold together (3 rows)",
                      model.calls[2]["user"])
        self.assertEqual((result["steps"][0]["rows"], result["steps"][0]["attempts"]), (9, 2))

    def test_one_row_per_file_of_several_items_is_asked_again(self):
        for code in ("KP-01", "NZ-02", "SG-03"):
            self.store.load("lap_" + code, ["Okmány", "Érvényes"],
                            [["Jogosítvány", "2027-01-20"], ["GKI", "2027-02-14"]],
                            source={"file": "Sofor_%s.docx" % code})
        first = " UNION ALL ".join("SELECT okmany, ervenyes FROM %s WHERE _row = 2" % name
                                   for name in ("lap_kp_01", "lap_nz_02", "lap_sg_03"))
        every = first.replace(" WHERE _row = 2", "")
        model = ScriptedModel(plan(step("lista", uses=["lap_kp_01"], output=True)),
                              sql(first), sql(every))
        result = self.run_task(model)
        self.assertIn("returns 3 rows, one for each of its 3 files, though the files' tables "
                      "hold 6 rows", model.calls[2]["user"])
        self.assertEqual(result["steps"][0]["rows"], 6)


class BoxFiguresTest(StoreCase):
    """44/7 (UC39 .60, AF1): the box's own pre-calculation is the task's data and control."""

    FIGURES = [
        ("unbilled_fees", {
            "contexts": [{"text": "UNBILLED SURPLUS PRE-CALCULATION: 302 500 Ft.",
                          "surpluses": ["302 500 Ft"]}],
            "info": {"clients": {"EF-02": {"surplus": 302500.0, "unpriced": 0, "items": {
                "T-100": 54000.0, "T-110": 22500.0, "T-200": 91000.0, "T-220": 135000.0}}}}}),
        ("cost_margin", {
            "contexts": [{"text": "COST AND MARGIN PRE-CALCULATION: \u2212116 200 Ft.",
                          "margins": ["\u2212116 200 Ft"]}],
            "info": {"clients": {"EF-02": {"hours": 30.5, "cost": 256200.0,
                                           "billed": 140000.0, "margin": -116200.0}}}}),
    ]

    def test_a_plan_selecting_the_box_figures_is_done(self):
        model = ScriptedModel(
            plan(step("tobblet", output=True, uses=["box_precalculation"], title="Többlet")),
            sql("SELECT client, figure, amount FROM box_precalculation "
                "WHERE figure IN ('Nem számlázott többlet', 'Fedezet')"))
        result = self.run_task(model, figures=self.FIGURES)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"],
                         [["EF-02", "Nem számlázott többlet", 302500], ["EF-02", "Fedezet", -116200]])
        self.assertFalse([c for c in result["controls"] if c["name"].startswith("content_box")])
        planner = model.calls[0]["user"]
        self.assertIn("BOX PRE-CALCULATION", planner)
        self.assertIn("box_precalculation", planner)
        self.assertIn("unbilled surplus of EF-02: 302 500 Ft", planner)
        # 50/10: the figure cells are in the task language, so is the prompt's naming of them
        self.assertIn('"Fedezet"', planner)

    def test_a_result_with_another_surplus_than_the_boxs_is_not_done(self):
        # the .60 run 2: 31 500 Ft closed as "every step of the task is done"
        model = ScriptedModel(
            plan(step("tobblet", output=True, title="Többlet")),
            sql("SELECT 'EF-02' AS ugyfel, 31500 AS tobblet, -116200 AS fedezet"))
        result = self.run_task(model, figures=self.FIGURES)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        failed = [c for c in result["controls"] if c["name"].startswith("content_box")]
        self.assertEqual([(c["wording"]["key"], c["status"]) for c in failed],
                         [("control_box_surplus", office_agent.CHECK_FAILED)])
        rule = task_report.phrase("control_box_surplus", "hu", **{
            key: value for key, value in failed[0]["wording"].items() if key != "key"})
        self.assertIn("EF-02 nem számlázott többletét", rule)
        self.assertIn("302 500 Ft", rule)

    def test_without_figures_the_task_has_no_box_table(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT 31500 AS tobblet"))
        result = self.run_task(model, figures=[])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertNotIn("BOX PRE-CALCULATION", model.calls[0]["user"])


class BlankOutputFallbackTest(unittest.TestCase):
    def test_an_empty_summary_keeps_the_completed_billable_detail(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("items", ["Position", "Net"], [
            ["T-1", 163200], ["T-2", 184000], ["T-3", 163800], ["T-4", 248000]])
        model = ScriptedModel(
            plan(step("detail", "billable items", uses=["items"]),
                 step("total", "summary", uses=["detail"], output=True, title="Gesamt")),
            sql('SELECT position, net FROM items'),
            sql('SELECT NULL AS "Gesamt"'))
        result = office_agent.run("Abrechnung der Nachtraege als Tabelle.", store,
                                  "WORK PACK", (), model=model, lang="German",
                                  methods=False, rules=False)
        self.assertTrue(result["tables"][0]["working"])
        self.assertEqual(len(result["tables"][0]["rows"]), 4)
        self.assertEqual(sum(row[1] for row in result["tables"][0]["rows"]), 759000)


class RepeatedRowsTest(unittest.TestCase):
    """AJ2 (.64): a travel expense check (claims, a policy) listed every item twice in one
    run out of three; the same request and files gave a clean table in another."""

    ITEMS = ["Tétel", "Dátum", "Bizonylatszám", "Összeg (Ft)"]
    CLAIMS = {
        "anna": [["Napidíj", "2026-10-06", "-", 6000],
                 ["Szállás", "2026-10-06", "SZ-2026/0412", 23500]],
        "lilla": [["Napidíj", "2026-10-20", "-", 6000],
                  # the trap: one voucher claimed twice
                  ["Szállás", "2026-10-20", "SZ-2026/1187", 19900],
                  ["Szállás", "2026-10-20", "SZ-2026/1187", 19900]],
        "bence": [["Saját gépkocsi", "2026-10-22", "UT-2026-118", 14420]],
    }
    UNION = " UNION ALL ".join(
        "SELECT '%s' AS munkavallalo, tetel, datum, bizonylatszam, osszeg_ft FROM %s"
        % pair for pair in (("Kovács Anna", "anna"), ("Horváth Lilla", "lilla"),
                            ("Varga Bence", "bence")))
    CHECK = ("SELECT munkavallalo AS \"Munkavállaló\", tetel AS \"Tétel\", osszeg_ft AS "
             "\"Igényelt\", CASE WHEN tetel = 'Szállás' AND osszeg_ft > 25000 THEN 25000 ELSE "
             "osszeg_ft END AS \"Elfogadható\" FROM tetelek")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        for key, rows in self.CLAIMS.items():
            self.store.load(key, self.ITEMS, rows, source={"file": "elszamolas_%s.docx" % key})

    def run_task(self, model):
        return office_agent.run("Ellenőrizd a kiküldetési elszámolásokat a szabályzat alapján.",
                                self.store, "WORK PACK: 3 claims", (), model=model,
                                lang="Hungarian", methods=False, rules=False)

    def test_a_retried_step_reading_the_claims_twice_keeps_each_item_once(self):
        steps = plan(step("tetelek", "every claimed item", uses=["anna", "lilla", "bence"]),
                     step("ellenorzes", "check per item", uses=["tetelek"], output=True,
                          title="Ellenőrzés"))
        model = ScriptedModel(
            steps,
            sql(self.UNION.replace("osszeg_ft FROM bence", "osszeg FROM bence")),  # refused
            sql(self.UNION + " UNION ALL " + self.UNION),
            sql(self.CHECK))
        result = self.run_task(model)
        self.assertEqual([call["role"] for call in result["model_calls"]],
                         ["plan", "sql", "sql", "sql"])
        self.assertEqual(result["status"], office_agent.DONE)
        rows = result["tables"][0]["rows"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(1 for row in rows if row[0] == "Horváth Lilla" and
                             row[1] == "Szállás"), 2)
        self.assertEqual(result["steps"][0]["rows"], 6)
        self.assertEqual([group["copies"] for group in result["steps"][0]["repeated"]["groups"]],
                         [2, 2, 2, 4, 2])
        control = [c for c in result["controls"] if c["wording"]["key"] ==
                   "control_repeats_removed"]
        self.assertEqual([(c["status"], c["wording"]["n"]) for c in control],
                         [(office_agent.CHECK_PASSED, 6)])
        rule = task_report.phrase("control_repeats_removed", "hu", **{
            key: value for key, value in control[0]["wording"].items() if key != "key"})
        self.assertIn("minden tétel egy sorban szerepel (a doboz kivett 6 sort", rule)

    def test_a_join_repeating_an_item_is_asked_about_once(self):
        steps = plan(step("tetelek", "every claimed item", uses=["anna", "lilla", "bence"]),
                     step("limitek", "the policy's limits"),
                     step("ellenorzes", "check per item", uses=["tetelek", "limitek"],
                          output=True, title="Ellenőrzés"))
        limits = ("SELECT 'Napidíj' AS tetel, 3000 AS limit_ft UNION ALL SELECT 'Napidíj', 6000 "
                  "UNION ALL SELECT 'Szállás', 25000")
        joined = ("SELECT t.munkavallalo, t.tetel, t.datum, t.osszeg_ft, l.limit_ft FROM "
                  "tetelek t LEFT JOIN limitek l ON l.tetel = t.tetel")
        model = ScriptedModel(steps, sql(self.UNION), sql(limits), sql(joined),
                              sql(joined + " AND (l.tetel <> 'Napidíj' OR l.limit_ft = 6000)"))
        result = self.run_task(model)
        self.assertIn("it repeats rows of the tables it reads: Kovács Anna | Napidíj | "
                      "2026-10-06 | 6000 | 3000 (2 rows, the sources hold it 1 times)",
                      model.calls[4]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(result["tables"][0]["rows"]), 6)
        self.assertIsNone(result["steps"][2]["repeated"])

    def test_a_voucher_a_pdf_claim_lists_twice_is_data_not_a_join(self):
        # AJ2 live (.64 code, PDF claims): the trap's two lines, written from the text,
        # made the result partial as "a join matched a row more than once"
        store = TableStore()
        self.addCleanup(store.close)
        texts = [("elszamolas_horvath_lilla.pdf", "Tétel Napidíj Szállás Szállás Dátum "
                  "2026-10-20 SZ-2026/1187 2026-10-20 SZ-2026/1187 6 000 19 900 19 900"),
                 ("elszamolas_toth_gabor.pdf", "Tétel Parkolás PK-77810 1 800")]
        rows = [("Horváth Lilla", "Napidíj", "-", 6000), ("Horváth Lilla", "Szállás",
                                                           "SZ-2026/1187", 19900),
                ("Horváth Lilla", "Szállás", "SZ-2026/1187", 19900),
                ("Tóth Gábor", "Parkolás", "PK-77810", 1800)]

        def literal(rows):
            return " UNION ALL ".join("SELECT '%s' AS munkavallalo, '%s' AS tetel, '%s' AS "
                                      "bizonylat, %d AS osszeg" % row for row in rows)

        def run(rows):
            model = ScriptedModel(
                plan(step("tetelek", "items of the claims", uses=[]),
                     step("ellenorzes", uses=["tetelek"], output=True, title="Ellenőrzés")),
                sql(literal(rows)), sql("SELECT * FROM tetelek"),
                json.dumps({"cause": "-", "fixes": []}), json.dumps({"cause": "-", "fixes": []}))
            return office_agent.run("Ellenőrizd az elszámolásokat.", store, "WORK PACK", texts,
                                    model=model, lang="Hungarian", methods=False, rules=False)

        result = run(rows)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(result["tables"][0]["rows"]), 4)
        # a parking voucher the text writes once, listed twice: still a repeat
        result = run(rows + rows[3:] + rows[3:])
        self.assertEqual(len(result["tables"][0]["rows"]), 4)

    def test_a_pdf_list_joined_to_itself_on_the_voucher_is_asked_about(self):
        # AJ2 live (PDF run 3): the trap's two lines joined on their voucher, four rows of
        # two verdicts; the text writes the voucher twice
        store = TableStore()
        self.addCleanup(store.close)
        texts = [("elszamolas_horvath_lilla.pdf", "Szállás SZ-2026/1187 19 900\n"
                  "Szállás SZ-2026/1187 19 900")]
        items = " UNION ALL ".join(["SELECT 'Horváth Lilla' AS munkavallalo, 'Szállás' AS "
                                    "tetel, 'SZ-2026/1187' AS bizonylat, 19900 AS osszeg"] * 2)
        joined = ("SELECT t.munkavallalo, t.tetel, t.bizonylat, t.osszeg, v.itelet FROM tetelek "
                  "t JOIN (SELECT 'rendben' AS itelet UNION ALL SELECT 'duplikált') v")
        fixed = ("SELECT munkavallalo, tetel, bizonylat, osszeg, CASE WHEN _n = 1 THEN "
                 "'rendben' ELSE 'duplikált' END AS itelet FROM (SELECT *, row_number() OVER "
                 "(PARTITION BY bizonylat) AS _n FROM tetelek)")
        model = ScriptedModel(
            plan(step("tetelek", uses=[]), step("ellenorzes", uses=["tetelek"], output=True,
                                                title="Ellenőrzés")),
            sql(items), sql(joined), sql(fixed))
        result = office_agent.run("Ellenőrizd az elszámolást.", store, "WORK PACK", texts,
                                  model=model, lang="Hungarian", methods=False, rules=False)
        self.assertIn("it repeats rows of the tables it reads: Horváth Lilla | Szállás | "
                      "SZ-2026/1187 | 19900 | rendben (4 rows, the sources hold it 2 times)",
                      model.calls[3]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([row[4] for row in result["tables"][0]["rows"]],
                         ["rendben", "duplikált"])


class DocumentPointsTest(StoreCase):
    """50/3 (AI3, .64): the documents' numbered points, read by the code, are a task table
    a point-by-point comparison pairs by number, the texts verbatim."""

    V2 = ("**1.4** \"Díj\": a havi díj, a licencdíjjal együtt.\n\n"
          "**6.1** Havi díj: 4 850 000 Ft + ÁFA.\n"
          "**6.3** Késedelmi kamat: a Ptk. szerinti mérték.\n\n"
          "**14.2** A jogvitákra a rendes bíróság illetékes.\n")
    V3 = ("**1.4** \"Díj\": a havi díj, a licencdíjak nélkül.\n\n"
          "**6.1** Havi díj: 5 140 000 Ft + ÁFA.\n"
          "**6.3** Késedelmi kamat: évi 12%.\n\n"
          "**14.2** A jogvitákat választottbíróság dönti el.\n")
    MATRIX = ("SELECT point_no AS \"Pont\", text_a AS \"Régi szöveg\", text_b AS \"Új szöveg\" "
              "FROM document_point_pairs WHERE document_a = 'szerzodes_v2.md' AND "
              "document_b = 'szerzodes_v3.md' AND same_text = 0 ORDER BY _row")

    def test_the_versions_pair_by_point_under_accented_headers(self):
        model = ScriptedModel(
            plan(step("matrix", output=True, uses=["document_points"], title="Eltérési mátrix"),
                 step("jogvita", output=True, uses=["matrix"], title="Jogvita")),
            sql(self.MATRIX),
            sql("SELECT pont AS \"Pont\", regi_szoveg AS \"Régi szöveg\", uj_szoveg AS "
                "\"Új szöveg\" FROM matrix WHERE pont = '14.2'"))
        result = self.run_task(model, texts=[("szerzodes_v2.md", self.V2),
                                             ("szerzodes_v3.md", self.V3)])
        self.assertEqual(result["status"], office_agent.DONE)
        matrix, jogvita = result["tables"]
        self.assertEqual(matrix["columns"], ["Pont", "Régi szöveg", "Új szöveg"])
        self.assertEqual([row[0] for row in matrix["rows"]], ["1.4", "6.1", "6.3", "14.2"])
        self.assertEqual(jogvita["rows"], [["14.2", "A jogvitákra a rendes bíróság illetékes.",
                                            "A jogvitákat választottbíróság dönti el."]])
        self.assertEqual(jogvita["columns"], ["Pont", "Régi szöveg", "Új szöveg"])
        self.assertIn("DOCUMENT POINTS", model.calls[0]["user"])
        self.assertIn("TABLE document_point_pairs (8 rows", model.calls[1]["user"])
        self.assertNotIn("document_point_pairs", [t["table"] for t in result["sources"]["tables"]])

    def test_documents_without_numbered_points_give_no_table(self):
        model = ScriptedModel(plan(step("osszesites", output=True)),
                              sql("SELECT 1 AS darab"))
        self.run_task(model, texts=[("level.md", "Tisztelt Uram! Köszönjük a levelét.")])
        self.assertNotIn("DOCUMENT POINTS", model.calls[0]["user"])
        self.assertNotIn("document_points", [t["name"] for t in self.store.catalog()])

    CLAUSES = ("| Kód | Téma | Jóváhagyott álláspont |\n|---|---|---|\n"
               "| JK-01 | Definíciók | a \"Díj\" fogalma nem szűkíthető |\n"
               "| JK-06 | Fizetés | Ptk. szerinti késedelmi kamat |\n"
               "| JK-14 | Jogvita | rendes bíróság |\n")

    def test_the_code_writes_the_positions_the_questions_and_the_order(self):
        # 51/5 (AI24): the model typed the positions, answered "Igen" for a question and
        # sorted the points as text
        model = ScriptedModel(
            plan(step("matrix", output=True, uses=["document_point_pairs"],
                      title="Eltérési mátrix")),
            sql("SELECT point_no AS \"Pont\", text_a AS \"Régi szöveg\", text_b AS "
                "\"Új szöveg\", 'kitalált' AS \"Jóváhagyott álláspont\", 'Igen' AS "
                "\"Tárgyalási kérdés\" FROM document_point_pairs WHERE document_a = "
                "'szerzodes_v2.md' AND document_b = 'szerzodes_v3.md' AND same_text = 0 "
                "ORDER BY point_no"),
            json.dumps({"questions": {"1.4": "Visszakerül-e a licencdíj a Díj fogalmába?",
                                      "14.2": "Igen"}}, ensure_ascii=False))
        result = self.run_task(model, texts=[("szerzodes_v2.md", self.V2),
                                             ("szerzodes_v3.md", self.V3),
                                             ("klauzulak.md", self.CLAUSES)])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIn("POINT REFERENCES", model.calls[0]["user"])
        self.assertIn("POINT 6.1", model.calls[2]["user"])
        matrix = result["tables"][0]
        self.assertEqual([row[0] for row in matrix["rows"]], ["1.4", "6.1", "6.3", "14.2"])
        self.assertEqual([row[3] for row in matrix["rows"]], [
            'JK-01: a "Díj" fogalma nem szűkíthető', "JK-06: Ptk. szerinti késedelmi kamat",
            "JK-06: Ptk. szerinti késedelmi kamat", "JK-14: rendes bíróság"])
        self.assertEqual([row[4] for row in matrix["rows"]], [
            "Visszakerül-e a licencdíj a Díj fogalmába?",
            "Elfogadható-e a 6.1 pont módosítása (JK-06), vagy a korábbi szöveg "
            "visszaállítását kérjük?",
            "Elfogadható-e a 6.3 pont módosítása (JK-06), vagy a korábbi szöveg "
            "visszaállítását kérjük?",
            "Elfogadható-e a 14.2 pont módosítása (JK-14), vagy a korábbi szöveg "
            "visszaállítását kérjük?"])
        log = result["steps"][0]["points"]
        self.assertTrue(log["reordered"])
        self.assertEqual([(item["point"], item["how"]) for item in log["questions"]],
                         [("1.4", "written"), ("14.2", "template"), ("6.1", "template"),
                          ("6.3", "template")])


# 52/3 (AJ3): a breakdown per lot where the tickets with no lot made a "lot" of their own,
# with another lot's supplier
LOT_BAD = ("SELECT lot AS \"Lot\", MAX(beszallito) AS \"Beszállító\", "
           "SUM(perc) AS \"Állásidő\" FROM jegyek GROUP BY lot ORDER BY 3 DESC")
LOT_GOOD = ("SELECT lot AS \"Lot\", MAX(beszallito) AS \"Beszállító\", "
            "SUM(perc) AS \"Állásidő\" FROM jegyek WHERE lot IS NOT NULL AND trim(lot) <> '' "
            "GROUP BY lot ORDER BY 3 DESC")


class EmptyGroupTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("jegyek", ["Jegy", "Beszállító", "Lot", "Perc"], [
            ["J1", "Hanság", "L1", 10], ["J2", "Rába", "L2", 20], ["J3", "Hanság", None, 300],
            ["J4", "Hanság", "L1", 40], ["J5", "Rába", "L2", 50], ["J6", "Rába", None, 200]],
            source={"path": "/storage/drives/d/hibajegyek.csv"})

    def run_task(self, *replies):
        model = ScriptedModel(
            plan(step("lotonkent", "downtime per lot", uses=["jegyek"], output=True,
                      title="Állásidő lotonként"), summary="Állásidő lotonként."),
            *replies)
        result = office_agent.run("Melyik lothoz tartozik a legtöbb állásidő?", self.store,
                                  "WORK PACK: hibajegyek.csv", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        return result, model

    def test_the_reviewer_leaves_the_rows_with_no_lot_out(self):
        fix = json.dumps({"cause": "the rows with no lot made a group",
                          "fixes": [{"kind": "step", "name": "lotonkent", "sql": LOT_GOOD}]})
        result, model = self.run_task(sql(LOT_BAD), fix)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["L2", "Rába", 70], ["L1", "Hanság", 50]])
        reviewer = model.calls[-1]["user"]
        self.assertIn("form a group of their own with no Lot", reviewer)
        self.assertIn("WHERE lot IS NOT NULL AND trim(lot) <> ''", reviewer)
        self.assertIn("holds Rába in the column Beszállító", reviewer)
        self.assertIn("A(z) \u201eLot\u201d oszlop 2 sorban üres (hibajegyek.csv): ezek a sorok "
                      "egyik csoporthoz sem tartoznak, és a(z) \u201eÁllásidő lotonként\u201d "
                      "tábla nem számolja őket.", result["plan"]["assumptions"])

    def test_a_group_the_reviewer_leaves_is_marked_and_the_result_is_not_done(self):
        result, _ = self.run_task(sql(LOT_BAD), "not json")
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        self.assertEqual(result["tables"][0]["rows"][0], ["(nincs megadva)", None, 500])
        failed = [control["wording"]["key"] for control in result["controls"]
                  if control["status"] == "failed"]
        self.assertEqual(failed, ["control_empty_group", "control_group_inherited"])
        self.assertIn("a(z) \u201eÁllásidő lotonként\u201d tábla külön, \u201e(nincs "
                      "megadva)\u201d sorként mutatja őket.", result["plan"]["assumptions"][-1])
        report = task_report.phrase("control_empty_group", "hu",
                                    **{key: value for key, value in
                                       result["controls"][0]["wording"].items() if key != "key"})
        self.assertIn("a fájl 2 sorában nincs megadva", report)


if __name__ == "__main__":
    unittest.main()
