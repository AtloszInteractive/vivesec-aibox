"""Focused tests for the streaming Ollama response adapter."""
import json
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm


class Response:
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.closed = False

    def readline(self):
        try:
            return next(self.chunks)
        except StopIteration:
            return b""

    def close(self):
        self.closed = True


class BlockingResponse:
    def __init__(self):
        self.closed = threading.Event()

    def readline(self):
        self.closed.wait(2)
        return b""

    def close(self):
        self.closed.set()


class EndlessResponse:
    """A stream that never ends: a chunk every few ms, never "done" (or, `stalled`,
    a socket time-out on every read)."""

    def __init__(self, stalled=False):
        self.stalled = stalled
        self.reads = 0
        self.closed = False

    def readline(self):
        self.reads += 1
        time.sleep(0.005)
        if self.stalled:
            raise socket.timeout("timed out")
        return (json.dumps({"message": {"content": "tovább "}}) + "\n").encode("utf-8")

    def close(self):
        self.closed = True


class StreamTest(unittest.TestCase):
    @staticmethod
    def line(payload):
        return (json.dumps(payload) + "\n").encode("utf-8")

    def test_stream_aggregates_content_thinking_and_final_metrics(self):
        response = Response([
            self.line({"message": {"content": "hello "}, "eval_count": 2}),
            self.line({"message": {"content": "world", "thinking": "step"}}),
            self.line({"message": {}, "eval_count": 7, "eval_duration": 1000000000,
                       "done": True}),
        ])
        progress = []
        with mock.patch.object(llm.urllib.request, "urlopen", return_value=response):
            result = llm._chat(
                "system", "user", stream=True,
                progress_callback=lambda chars, tokens: progress.append((chars, tokens)),
            )
        self.assertEqual(result, ("hello world", 7, 1000000000))
        self.assertEqual(progress[-1], (15, 7))
        self.assertTrue(response.closed)

    def test_streamed_signal_is_localized_and_progress_only_exposes_counts(self):
        first, last = "**`[No_Relevant_", "Evidence]`**."
        response = Response([
            self.line({"message": {"content": first}}),
            self.line({"message": {"content": last}, "done": True,
                       "eval_count": 7, "done_reason": "length"}),
        ])
        progress = mock.Mock()
        office = {"drives": ["test"]}
        with mock.patch.object(llm.urllib.request, "urlopen", return_value=response) as ask, \
                mock.patch.object(llm, "GENERATE", "on"), \
                mock.patch.dict(os.environ, {"ADAPTER_STREAM": "on"}):
            answer, backend = llm.generate("Was steht dort?", [{"text": "Test."}],
                                           lang="German", office=office,
                                           progress_callback=progress)
        self.assertEqual(answer, llm.office_not_found("German", office["drives"]))
        self.assertNotIn(llm.CUT_LABEL, backend)
        self.assertEqual(progress.call_args_list,
                         [mock.call(len(first), None), mock.call(len(first + last), 7)])
        ask.assert_called_once()
        self.assertTrue(response.closed)

    def test_cancel_stops_before_next_chunk(self):
        cancel = threading.Event()
        cancel.set()
        response = Response([self.line({"message": {"content": "never"}})])
        with mock.patch.object(llm.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(llm.GenerationCancelled):
                llm._chat("system", "user", stream=True, cancel_event=cancel)
        self.assertTrue(response.closed)

    def test_cancel_closes_blocking_stream(self):
        cancel = threading.Event()
        response = BlockingResponse()
        errors = []

        def run():
            try:
                llm._chat("system", "user", stream=True, cancel_event=cancel)
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        with mock.patch.object(llm.urllib.request, "urlopen", return_value=response):
            thread = threading.Thread(target=run)
            thread.start()
            self.assertTrue(thread.is_alive())
            cancel.set()
            thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertTrue(response.closed.is_set())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], llm.GenerationCancelled)

    def run_bounded(self, target, limit=5.0):
        """target() in a thread: (finished, error); a run past `limit` is a failure, not
        a hung test."""
        errors = []

        def run():
            try:
                target()
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(limit)
        return not thread.is_alive(), (errors or [None])[0]

    def test_a_stream_without_an_end_stops_at_the_call_time_out(self):
        # 40/3 (AC3, .57 Hungarian demo 01): the socket time-out bounded one read only; a
        # stream that kept sending, or a stalled one read again, ran on past the UI's 420 s.
        for stalled in (False, True):
            with self.subTest(stalled=stalled):
                response = EndlessResponse(stalled)
                with mock.patch.object(llm.urllib.request, "urlopen", return_value=response):
                    started = time.monotonic()
                    finished, error = self.run_bounded(
                        lambda: llm._chat("system", "user", stream=True, timeout=0.3))
                self.assertTrue(finished, "the stream ran on past its time-out")
                self.assertLess(time.monotonic() - started, 2.0)
                self.assertIsInstance(error, TimeoutError)
                self.assertTrue(response.closed)

    def test_a_within_budget_bounds_a_streamed_call(self):
        # The checks' budget (gpu_gate.within) holds for a streamed call too.
        response = EndlessResponse()
        with mock.patch.object(llm.urllib.request, "urlopen", return_value=response):
            def call():
                with llm.gpu_gate.within(1.2):
                    llm._chat("system", "user", stream=True)
            finished, error = self.run_bounded(call)
        self.assertTrue(finished, "the stream ran on past its budget")
        self.assertIsInstance(error, TimeoutError)

    def test_the_answer_first_call_has_its_own_time_out(self):
        # The first call of an answer: answer_timeout(), not the 600 s of one read.
        seen = []

        def call(extra):
            seen.append(llm.gpu_gate.time_left(600))
            return "Rendben.", 1, 1
        with mock.patch.dict(os.environ, {"ADAPTER_ANSWER_TIMEOUT": "45",
                                          "ADAPTER_SPELLCHECK": "off", "ADAPTER_SMOOTH": "off"}):
            llm._guarded_answer(call, "Hungarian", "Kérdés?")
        self.assertLessEqual(seen[0], 45)
        for raw in ("", "x", "5", "99999"):
            with self.subTest(raw=raw), mock.patch.dict(os.environ,
                                                       {"ADAPTER_ANSWER_TIMEOUT": raw}):
                self.assertEqual(llm.answer_timeout(), llm.ANSWER_TIMEOUT)

    def test_record_table_answer_has_a_short_first_and_check_budget(self):
        first, checks = [], []

        def call(extra):
            first.append(llm.gpu_gate.time_left(600))
            return "Rendben.", 1, 1

        def checked(*args):
            checks.append(llm.gpu_gate.remaining())
            return "Rendben.", 1, 1, []

        contexts = [{"origin": "record-table", "text": "Result (1 row)"}]
        with mock.patch.dict(os.environ, {"ADAPTER_ANSWER_TIMEOUT": "500",
                                          "ADAPTER_ANSWER_CHECK_BUDGET": "500",
                                          "ADAPTER_SPELLCHECK": "off",
                                          "ADAPTER_SMOOTH": "off"}), \
                mock.patch.object(llm, "_checked_answer", side_effect=checked):
            llm._guarded_answer(call, "Hungarian", "Kérdés?", contexts)
        self.assertLessEqual(first[0], llm.RECORD_ANSWER_TIMEOUT)
        self.assertLessEqual(checks[0], llm.RECORD_CHECK_BUDGET)

    def test_record_table_total_is_fixed_without_another_model_call(self):
        def call(extra):
            self.fail("a record-table total was asked again")

        text = "- Lot A: 4 minutes\n- Lot B: 6 minutes\nTotal: 11 minutes"
        with mock.patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "off",
                                          "ADAPTER_SMOOTH": "off"}):
            fixed, _, _, labels = llm._checked_answer(
                call, "English", "What is the total?", [{"origin": "record-table"}],
                None, False, text, 1, 1, False)
        self.assertIn("Total: 10 minutes", fixed)
        self.assertIn(llm.TOTAL_FIXED_LABEL, labels)

    def test_record_table_answer_prompt_keeps_the_computed_result_compact(self):
        seen = []

        def chat(system, user, **kwargs):
            seen.append(user)
            return "The computed result.", 1, 1

        with mock.patch.object(llm, "GENERATE", "on"), \
                mock.patch.object(llm, "_chat", side_effect=chat), \
                mock.patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "off",
                                             "ADAPTER_SMOOTH": "off"}):
            llm.generate("What failed?", [
                {"origin": "record-table", "text": "Result (2 rows)"}
            ], lang="English")
        self.assertIn("Do not expand the source records", seen[0])
        self.assertIn("state their combined total", seen[0])


if __name__ == "__main__":
    unittest.main()
