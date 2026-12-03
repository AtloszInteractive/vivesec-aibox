import contextlib
import threading
import time
import unittest
from unittest import mock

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


class ResultNameTest(unittest.TestCase):
    def test_the_name_is_the_time_and_the_cut_title(self):
        name = office_task.result_name('Költség: "Q3"/2025 *végleges*', "docx", now=0)
        self.assertRegex(name, r"^\d{4}-\d\d-\d\d \d{4} Költség Q3 2025 végleges\.docx$")
        self.assertRegex(office_task.result_name("", "xlsx", now=0), r" result\.xlsx$")
        self.assertRegex(office_task.result_name(" .. ", "xlsx", now=0), r" result\.xlsx$")
        long = office_task.result_name("x" * 300, "docx", now=0)
        self.assertEqual(len(long), len("2000-01-01 0000 ") + office_task.MAX_TITLE_CHARS + 5)
        self.assertEqual(office_task.numbered("a b.docx", 1), "a b.docx")
        self.assertEqual(office_task.numbered("a b.docx", 3), "a b (3).docx")

    def test_the_time_is_the_callers_when_the_request_gives_its_offset(self):
        # 2026-12-03 07:04 UTC, saved at 08:04 in Budapest (E57)
        now = 1796281440
        self.assertTrue(office_task.result_name("RFQ", "docx", now=now, offset=60)
                        .startswith("2026-12-03 0804 RFQ"))
        self.assertTrue(office_task.result_name("RFQ", "docx", now=now, offset=-300)
                        .startswith("2026-12-03 0204 RFQ"))
        for raw, expected in ((60, 60), ("-330", -330), (0, 0), (841, None), ("x", None),
                              (None, None), (True, None), ([60], None)):
            self.assertEqual(office_task.parse_offset(raw), expected, raw)
        with mock.patch.object(time, "localtime", return_value=time.gmtime(now)) as local:
            self.assertTrue(office_task.result_name("RFQ", "docx", now=now)
                            .startswith("2026-12-03 0704"))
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


if __name__ == "__main__":
    unittest.main()
