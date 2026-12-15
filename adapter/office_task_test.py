import contextlib
import threading
import time
import unittest
from unittest import mock

import gpu_gate
import office_agent
import office_task
import scheduler
import tablestore
import workpack


class SettingsTest(unittest.TestCase):
    def test_the_agent_is_off_unless_switched_on(self):
        self.assertFalse(office_task.settings({})["enabled"])
        self.assertTrue(office_task.settings({"ADAPTER_OFFICE_AGENT": " On "})["enabled"])
        for value in ("off", "0", "maybe", "enabled"):
            self.assertFalse(office_task.settings({"ADAPTER_OFFICE_AGENT": value})["enabled"])

    def test_the_limits_default_to_the_engines_and_refuse_odd_values(self):
        conf = office_task.settings({})
        self.assertEqual((conf["max_files"], conf["max_bytes"], conf["max_rows"]),
                         (workpack.DEFAULT_MAX_FILES, workpack.DEFAULT_MAX_BYTES,
                          workpack.DEFAULT_MAX_ROWS))
        self.assertEqual((conf["max_model_calls"], conf["max_seconds"], conf["sql_timeout"]),
                         (office_agent.DEFAULT_MAX_MODEL_CALLS, office_agent.DEFAULT_MAX_SECONDS,
                          tablestore.DEFAULT_SQL_TIMEOUT))
        conf = office_task.settings({"ADAPTER_TASK_MAX_FILES": "0",
                                     "ADAPTER_TASK_MAX_MODEL_CALLS": "many",
                                     "ADAPTER_TASK_MAX_ROWS": "999999999",
                                     "ADAPTER_TASK_MAX_SECONDS": "600",
                                     "ADAPTER_TASK_QUEUE_MAX": "2"})
        self.assertEqual(conf["max_files"], workpack.DEFAULT_MAX_FILES)
        self.assertEqual(conf["max_model_calls"], office_agent.DEFAULT_MAX_MODEL_CALLS)
        self.assertEqual(conf["max_rows"], workpack.DEFAULT_MAX_ROWS)
        self.assertEqual((conf["max_seconds"], conf["queue_max"]), (600.0, 2))

    def test_the_result_folder_must_be_one_plain_name(self):
        self.assertEqual(office_task.settings({})["result_folder"], "agent_outputs")
        self.assertEqual(office_task.settings(
            {"ADAPTER_TASK_RESULT_FOLDER": "Eredmények"})["result_folder"], "Eredmények")
        for value in ("a/b", "..", "~$x", "a\\b"):
            self.assertEqual(office_task.settings(
                {"ADAPTER_TASK_RESULT_FOLDER": value})["result_folder"], "agent_outputs")


class RequestTest(unittest.TestCase):
    def test_folders_and_files_are_one_list_without_repeats(self):
        items, params = office_task.parse_request(
            {"folders": ["/storage/drives/a/q3", " "], "files": ["/storage/drives/a/x.csv",
                                                                 "/storage/drives/a/q3"],
             "params": {"ev": 2025, "valuta": " HUF "}})
        self.assertEqual(items, ["/storage/drives/a/q3", "/storage/drives/a/x.csv"])
        self.assertEqual(params, {"ev": 2025, "valuta": "HUF"})

    def test_a_request_without_paths_or_with_odd_values_is_refused(self):
        for body, code in ((None, "invalid_task"), ({}, "empty"),
                           ({"folders": "/storage/drives/a"}, "invalid_task"),
                           ({"files": [1]}, "invalid_task"),
                           ({"files": ["/a/x%d" % i for i in range(201)]}, "too_many_items"),
                           ({"files": ["/a/x"], "params": {"a": {"b": 1}}}, "invalid_params"),
                           ({"files": ["/a/x"], "params": {"a": ""}}, "invalid_params"),
                           ({"files": ["/a/x"], "params": ["a"]}, "invalid_params")):
            with self.assertRaises(office_task.RequestError) as caught:
                office_task.parse_request(body)
            self.assertEqual(caught.exception.code, code, body)

    def test_an_answer_names_an_open_question(self):
        self.assertEqual(office_task.parse_params({"ev": "2025"}, allowed=["ev"]), {"ev": "2025"})
        with self.assertRaises(office_task.RequestError) as caught:
            office_task.parse_params({"masik": "x"}, allowed=["ev"])
        self.assertEqual(caught.exception.code, "unknown_question")

    def test_the_sample_role_and_the_report_switch(self):
        parse = office_task.parse_template
        self.assertEqual(parse({"files": ["/a/x"]}), {})
        self.assertEqual(parse({"sample": {"path": " /a/m.xlsx "}, "with_report": True}),
                         {"sample": {"path": "/a/m.xlsx"}, "with_report": True})
        base = {"sample": {"path": "/a/m.xlsx"}, "with_report": True, "items": ["/a"]}
        self.assertEqual(parse({}, base), {"sample": {"path": "/a/m.xlsx"}, "with_report": True})
        self.assertEqual(parse({"sample": None, "with_report": False}, base),
                         {"with_report": False})
        self.assertEqual(parse({"sample": {"library": " abc "}}), {"sample": {"library": "abc"}})
        self.assertEqual(parse({"sample": {"path": "/a/m.xlsx"}}, {"sample": {"library": "abc"}}),
                         {"sample": {"path": "/a/m.xlsx"}})
        for body, code in (({"sample": "/a/m.xlsx"}, "invalid_sample"),
                           ({"sample": {"path": ""}}, "invalid_sample"),
                           ({"sample": {"path": "/a", "x": 1}}, "invalid_sample"),
                           ({"sample": {"library": ""}}, "invalid_sample"),
                           ({"sample": {"library": 5}}, "invalid_sample"),
                           ({"sample": {"library": "id", "path": "/a"}}, "invalid_sample"),
                           ({"with_report": "yes"}, "invalid_task")):
            with self.assertRaises(office_task.RequestError) as caught:
                parse(body)
            self.assertEqual(caught.exception.code, code, body)

    def test_the_outputs_and_the_log_of_a_task_with_a_sample(self):
        job = {"request": {"sample": {"path": "/a/m.xlsx"}},
               "result": {"report": {"title": "x"}, "template": {"status": "filled"}}}
        self.assertEqual(office_task.outputs(job), ["template"])
        job["request"]["with_report"] = True
        self.assertEqual(office_task.outputs(job), ["template", "report"])
        job["result"]["template"]["status"] = "fallback"
        self.assertEqual(office_task.outputs(job), ["report"])
        self.assertEqual(office_task.outputs({"request": {}, "result": {}}), [])
        summary = office_task.log_summary({"ok": True, "template": {"status": "filled"}}, 200,
                                          sample="/a/m.xlsx")
        self.assertEqual((summary["sources"], summary["sample"], summary["template"]),
                         (["/a/m.xlsx"], "/a/m.xlsx", "filled"))
        self.assertEqual(office_task.sample_label({"sample": {"library": "abc"}}), "library:abc")
        self.assertEqual(office_task.sample_label({"sample": {"path": "/a/m.xlsx"}}), "/a/m.xlsx")
        self.assertIsNone(office_task.suggest_sample({"sample": {"library": "abc"}},
                                                     {"files": [{"path": "/a/minta.xlsx"}]}))


class ResultNameTest(unittest.TestCase):
    def test_the_name_is_the_time_and_the_cut_title(self):
        name = office_task.result_name('Költség: "Q3"/2025 *végleges*', "docx", now=0)
        self.assertRegex(name, r"^\d{4}-\d\d-\d\d \d\d-\d\d Költség Q3 2025 végleges\.docx$")
        for labelled in ("Title: Költség", "Title Költség", "**Title:** Költség"):
            self.assertRegex(office_task.result_name(labelled.replace("*", ""), "pdf", now=0),
                             r"^\d{4}-\d\d-\d\d \d\d-\d\d Költség\.pdf$")
        self.assertRegex(office_task.result_name("", "xlsx", now=0), r" result\.xlsx$")
        self.assertRegex(office_task.result_name(" .. ", "xlsx", now=0), r" result\.xlsx$")
        long = office_task.result_name("x" * 300, "docx", now=0)
        self.assertEqual(len(long), len("2000-01-01 00-00 ") + office_task.MAX_TITLE_CHARS + 5)
        self.assertEqual(office_task.numbered("a b.docx", 1), "a b.docx")
        self.assertEqual(office_task.numbered("a b.docx", 3), "a b (3).docx")

    def test_a_long_title_is_cut_at_a_word_end(self):
        title = "Beszállítói szerződések összevetése és a kötbérek áttekintése negyedévenként"
        name = office_task.result_name(title, "docx", now=0)
        self.assertTrue(name.endswith("a kötbérek.docx"), name)
        self.assertEqual(office_task.cut_title("a" * 70, 60), "a" * 60)
        self.assertEqual(office_task.cut_title("short title", 60), "short title")

    def test_a_cut_title_does_not_end_on_a_word_that_wants_the_next_one(self):
        # 48/7 (AH5): "... a 2. és 3. változat pontonkénti.docx" read as cut off
        title = ("SZ-ZL-2025-04: a 2. és 3. változat pontonkénti eltéréselemzése és a "
                 "kísérőlevél vizsgálata")
        name = office_task.result_name(title, "docx", now=0)
        self.assertTrue(name.endswith("SZ-ZL-2025-04 a 2. és 3. változat.docx"), name)
        self.assertEqual(office_task.cut_title("Szerződések összevetése és a kötbérek az " + "x" * 30, 40),
                         "Szerződések összevetése és a kötbérek")
        # a title that fits, or whose cut leaves a noun, is untouched; so is a short head
        self.assertEqual(office_task.cut_title("Alpha beta gamma delta epsilon", 20), "Alpha beta gamma")
        self.assertEqual(office_task.cut_title("Az " + "x" * 50, 20), "Az " + "x" * 17)

    def test_a_cut_title_does_not_end_on_a_dative_or_an_ordinal(self):
        # 50/13 (AI14): "SZ-ZL-2025-04 szerződés 2. és 3. változatának.docx" read as cut off
        title = "SZ-ZL-2025-04 szerződés 2. és 3. változatának pontonkénti eltéréselemzése"
        self.assertEqual(office_task.cut_title(title, 50), "SZ-ZL-2025-04 szerződés")
        self.assertEqual(office_task.cut_title("Szerződés összevetése a partner kísérőlevelének és más", 40),
                         "Szerződés összevetése a partner")
    def test_the_time_is_the_callers_when_the_request_gives_its_offset(self):
        # 2026-12-03 07:04 UTC, saved at 08:04 in Budapest (E57)
        now = 1796281440
        self.assertTrue(office_task.result_name("RFQ", "docx", now=now, offset=60)
                        .startswith("2026-12-03 08-04 RFQ"))
        self.assertTrue(office_task.result_name("RFQ", "docx", now=now, offset=-300)
                        .startswith("2026-12-03 02-04 RFQ"))
        for raw, expected in ((60, 60), ("-330", -330), (0, 0), (841, None), ("x", None),
                              (None, None), (True, None), ([60], None)):
            self.assertEqual(office_task.parse_offset(raw), expected, raw)
        with mock.patch.object(time, "localtime", return_value=time.gmtime(now)) as local:
            self.assertTrue(office_task.result_name("RFQ", "docx", now=now)
                            .startswith("2026-12-03 07-04"))
        local.assert_called_once_with(now)


class OutcomeTest(unittest.TestCase):
    def test_a_run_without_a_table_is_empty_whatever_the_engine_says(self):
        table = [{"name": "t"}]
        for status in (office_agent.DONE, office_agent.PARTIAL, office_agent.FAILED):
            self.assertEqual(office_task.outcome({"status": status, "tables": []}),
                             office_task.EMPTY)
        self.assertEqual(office_task.outcome({"status": office_agent.DONE, "tables": table}),
                         office_agent.DONE)
        self.assertEqual(office_task.outcome({"status": office_agent.PARTIAL, "tables": table}),
                         office_agent.PARTIAL)
        self.assertEqual(office_task.outcome({"status": office_agent.QUESTION, "tables": []}),
                         office_agent.QUESTION)


class ViewTest(unittest.TestCase):
    def test_a_finished_task_lists_its_steps_by_the_result_s_corrected_titles(self):
        progress = [{"name": "matrix", "title": "Eltérésmátrix", "status": "done"},
                    {"name": "summary", "title": "Összoglaló értékelés", "status": "done"}]
        job = {"task_steps": progress, "result": {"result": {"steps": [
            {"name": "matrix", "title": "Eltérésmátrix"},
            {"name": "summary", "title": "Összefoglaló értékelés"}]}}}
        self.assertEqual([step["title"] for step in office_task.view(job)["steps"]],
                         ["Eltérésmátrix", "Összefoglaló értékelés"])
        self.assertEqual(office_task.view(job)["steps"][1]["status"], "done")
        running = {"task_steps": progress}
        self.assertEqual(office_task.view(running)["steps"], progress)


class SlotModelTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.slot_cancel = threading.Event()

    def inner(self, system, user, history=None, num_predict=None, timeout=None, **extra):
        self.calls.append((system, extra))
        return "reply"

    @contextlib.contextmanager
    def slot(self):
        yield self.slot_cancel

    def test_each_call_runs_in_the_slot(self):
        cancel = threading.Event()
        seen = []
        model = office_task.SlotModel(self.slot, cancel, self.inner, lambda: seen.append(1))
        self.assertEqual(model("s", "u", sampling={"seed": 1}), "reply")
        self.assertEqual(model("s2", "u"), "reply")
        self.assertEqual(self.calls, [("s", {"sampling": {"seed": 1}}), ("s2", {})])
        self.assertEqual(seen, [1, 1])

    def test_each_call_asks_the_machine_gate_to_run_alone(self):
        # 34/1: decoded in one batch with another call, the same step could answer otherwise.
        seen = []

        def inner(system, user, **kwargs):
            seen.append(gpu_gate.exclusive_now())
            return "reply"

        model = office_task.SlotModel(self.slot, threading.Event(), inner)
        model("s", "u")
        self.assertEqual(seen, [True])
        self.assertFalse(gpu_gate.exclusive_now())
        with mock.patch.object(gpu_gate, "TASK_EXCLUSIVE", False):
            model("s", "u")
        self.assertEqual(seen, [True, False])

    def test_a_cancel_stops_before_the_call_and_a_slot_cancel_after_it(self):
        cancel = threading.Event()
        model = office_task.SlotModel(self.slot, cancel, self.inner)
        self.slot_cancel.set()
        with self.assertRaises(office_agent.AgentError) as caught:
            model("s", "u")
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertTrue(cancel.is_set())
        self.assertEqual(self.calls, [])

    def test_a_slot_cancelled_while_waiting_cancels_the_task(self):
        cancel = threading.Event()

        @contextlib.contextmanager
        def refused():
            raise scheduler.QueueCancelled("cancelled while queued")
            yield  # pragma: no cover

        with self.assertRaises(office_agent.AgentError):
            office_task.SlotModel(refused, cancel, self.inner)("s", "u")
        self.assertTrue(cancel.is_set())

    def test_ak16_a_cancel_ends_the_wait_for_the_slot_at_once(self):
        # test 21: "Stopping…" for 3 minutes; the task's cancel alone (no slot cancel)
        # ends its wait for a heavy slot another job holds
        heavy = scheduler.HeavyScheduler(lambda *a, **k: None, workers=1)
        self.addCleanup(heavy.stop)
        held, release = threading.Event(), threading.Event()

        def holder():
            with heavy.slot("other", "u2", "/d"):
                held.set()
                release.wait(10)
        threading.Thread(target=holder, daemon=True).start()
        self.assertTrue(held.wait(5))
        self.addCleanup(release.set)
        cancel = threading.Event()
        model = office_task.SlotModel(lambda: heavy.slot("job", "u", "/d"), cancel, self.inner)
        threading.Timer(0.3, cancel.set).start()
        started = time.monotonic()
        with self.assertRaises(office_agent.AgentError) as caught:
            model("s", "u")
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(heavy.job_ids()[1], [])
        self.assertEqual(self.calls, [])

    def test_ak16_a_call_cut_by_the_cancel_is_the_task_s_cancel(self):
        cancel = threading.Event()
        seen = []

        def inner(system, user, **kwargs):
            seen.append(gpu_gate.abort_event())
            cancel.set()
            raise office_task.llm.GenerationCancelled("generation cancelled")

        with self.assertRaises(office_agent.AgentError) as caught:
            office_task.SlotModel(self.slot, cancel, inner)("s", "u")
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertEqual(seen, [cancel])
        self.assertIsNone(gpu_gate.abort_event())

    def test_ak16_the_step_and_fix_bounds_come_from_the_settings(self):
        conf = office_task.settings({"ADAPTER_TASK_STEP_SECONDS": "120",
                                     "ADAPTER_TASK_FIX_SECONDS": "x"})
        limits = office_task.agent_limits(conf)
        self.assertEqual((limits.step_seconds, limits.fix_seconds),
                         (120.0, office_agent.DEFAULT_FIX_SECONDS))

    def test_ak16_the_phase_bounds_come_from_the_settings(self):
        conf = office_task.settings({"ADAPTER_TASK_REPORT_SECONDS": "120",
                                     "ADAPTER_TASK_DECK_SECONDS": "5",
                                     "ADAPTER_TASK_TEMPLATE_SECONDS": "x"})
        self.assertEqual((conf["report_seconds"], conf["deck_seconds"], conf["template_seconds"]),
                         (120.0, office_task.DEFAULT_PHASE_SECONDS,
                          office_task.DEFAULT_PHASE_SECONDS))


class PhaseTest(unittest.TestCase):
    def test_the_time_ends_a_wait_the_slot_holds_and_says_it_expired(self):
        # AK16 follow-up: the report, the deck and the template phase each have their own time
        heavy = scheduler.HeavyScheduler(lambda *a, **k: None, workers=1)
        self.addCleanup(heavy.stop)
        held, release = threading.Event(), threading.Event()

        def holder():
            with heavy.slot("other", "u2", "/d"):
                held.set()
                release.wait(10)
        threading.Thread(target=holder, daemon=True).start()
        self.assertTrue(held.wait(5))
        self.addCleanup(release.set)
        task_cancel = threading.Event()
        started = time.monotonic()
        with office_task.Phase(task_cancel, 0.4) as phase:
            model = office_task.SlotModel(lambda: heavy.slot("job", "u", "/d"), phase.stop,
                                          lambda *a, **k: "never")
            with self.assertRaises((office_agent.AgentError, gpu_gate.OutOfTime)):
                model("s", "u")
        self.assertLess(time.monotonic() - started, 4)
        self.assertTrue(phase.timed_out())
        self.assertFalse(task_cancel.is_set())
        self.assertIsNone(gpu_gate.remaining())

    def test_the_tasks_cancel_stops_the_phase_without_expiring_it(self):
        task_cancel = threading.Event()
        with office_task.Phase(task_cancel, 30) as phase:
            threading.Timer(0.2, task_cancel.set).start()
            self.assertTrue(phase.stop.wait(3))
        self.assertFalse(phase.expired)

    def test_a_phase_that_finishes_in_time_is_not_expired(self):
        with office_task.Phase(threading.Event(), 0.3) as phase:
            self.assertFalse(phase.stop.is_set())
            self.assertGreater(phase.left(), 0)
        time.sleep(0.5)
        self.assertFalse(phase.expired)
        self.assertFalse(phase.stop.is_set())


if __name__ == "__main__":
    unittest.main()
