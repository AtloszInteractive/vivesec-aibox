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


if __name__ == "__main__":
    unittest.main()
