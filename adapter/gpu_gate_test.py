"""GPU priority: background model calls wait for foreground ones."""
import io
import json
import threading
import time
import socket
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import gpu_gate
import llm
import scheduler


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class GateTest(unittest.TestCase):
    def test_background_waits_for_foreground_and_grace(self):
        clock = Clock()
        gate = gpu_gate.GpuGate(grace_seconds=2, max_wait_seconds=60, clock=clock)
        order = []
        with gate.foreground():
            done = threading.Event()

            def background():
                with gate.background():
                    order.append("background")
                done.set()

            t = threading.Thread(target=background, daemon=True)
            t.start()
            time.sleep(0.3)
            order.append("foreground")
        time.sleep(0.3)
        self.assertEqual(["foreground"], order)  # still inside the grace period
        clock.now += 2.5
        self.assertTrue(done.wait(2))
        self.assertEqual(["foreground", "background"], order)

    def test_one_background_call_at_a_time_and_no_starvation(self):
        clock = Clock()
        gate = gpu_gate.GpuGate(grace_seconds=0, max_wait_seconds=10, clock=clock)
        entered = threading.Event()
        with gate.background():
            t = threading.Thread(target=lambda: (gate.background().__enter__(), entered.set()),
                                 daemon=True)
            t.start()
            time.sleep(0.3)
            self.assertFalse(entered.is_set())
        self.assertTrue(entered.wait(2))
        gate.background_active = False
        busy = threading.Event()

        def chat():
            with gate.foreground():
                busy.wait(5)

        threading.Thread(target=chat, daemon=True).start()
        time.sleep(0.1)
        forced = threading.Event()
        threading.Thread(target=lambda: (gate.background().__enter__(), forced.set()),
                         daemon=True).start()
        time.sleep(0.3)
        self.assertFalse(forced.is_set())
        clock.now += 11  # waited past ADAPTER_GPU_MAX_WAIT_SECONDS
        self.assertTrue(forced.wait(2))
        self.assertEqual(1, gate.stats()["counts"]["background_forced"])
        busy.set()

    def test_more_slots_run_background_beside_chat_but_keep_one_free(self):
        gate = gpu_gate.GpuGate(grace_seconds=60, max_wait_seconds=600, slots=4, max_background=2)
        started, release = [], threading.Event()

        def background():
            with gate.background():
                started.append(1)
                release.wait(5)

        with gate.foreground():
            threads = [threading.Thread(target=background, daemon=True) for _ in range(3)]
            for thread in threads:
                thread.start()
            time.sleep(0.3)
            # one foreground + two background = slots - 1; the third waits (max_background)
            self.assertEqual(2, len(started))
            with gate.foreground():
                release.set()
                time.sleep(0.3)
            self.assertEqual(3, len(started))
        for thread in threads:
            thread.join(5)

    def test_slot_settings_out_of_range_fall_back_to_one(self):
        with mock.patch.dict("os.environ", {"ADAPTER_GPU_SLOTS": "x", "ADAPTER_GPU_MAX_BACKGROUND": "0"}):
            gate = gpu_gate.GpuGate.from_env()
        self.assertEqual((1, 1), (gate.slots, gate.max_background))
        with mock.patch.dict("os.environ", {"ADAPTER_GPU_SLOTS": "4", "ADAPTER_GPU_MAX_BACKGROUND": "9"}):
            gate = gpu_gate.GpuGate.from_env()
        self.assertEqual((4, 3), (gate.slots, gate.max_background))


class Upstream(BaseHTTPRequestHandler):
    classes = []

    def do_POST(self):
        Upstream.classes.append(self.headers.get(gpu_gate.CLASS_HEADER))
        body = self.rfile.read(int(self.headers["Content-Length"]))
        data = json.dumps({"message": {"content": body.decode()}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class BrokerTest(unittest.TestCase):
    def setUp(self):
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.gate = gpu_gate.GpuGate(grace_seconds=0, max_wait_seconds=30)
        self.broker = gpu_gate.start_broker(
            self.gate, "http://127.0.0.1:%d" % self.upstream.server_port, 0)
        self.url = "http://127.0.0.1:%d" % self.broker.server_port

    def tearDown(self):
        for server in (self.broker, self.upstream):
            server.shutdown()
            server.server_close()

    def post(self, path, body):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_forwards_after_foreground_and_refuses_other_paths(self):
        result = {}
        with self.gate.foreground():
            t = threading.Thread(target=lambda: result.update(
                r=self.post("/api/chat", {"model": "m", "stream": False})), daemon=True)
            t.start()
            time.sleep(0.4)
            self.assertNotIn("r", result)
        t.join(5)
        self.assertEqual(200, result["r"][0])
        self.assertIn('"model": "m"', result["r"][1]["message"]["content"])
        self.assertEqual(404, self.post("/api/pull", {"name": "x"})[0])
        self.assertEqual(400, self.post("/api/chat", {"stream": True})[0])
        # Upstream is the machine gate on a Spark: the graph's calls are its background class.
        self.assertEqual(["background"], Upstream.classes)


class MachineGateClassTest(unittest.TestCase):
    """The class each model call names for the machine gate (P5)."""

    class Reply:
        def __init__(self):
            self.body = io.BytesIO(json.dumps({"message": {"content": "ok"}}).encode())

        def read(self):
            return self.body.read()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def sent_class(self, call):
        sent = []

        def urlopen(req, timeout=None):
            sent.append(req.get_header(gpu_gate.CLASS_HEADER.capitalize()))
            return self.Reply()

        with mock.patch.object(llm.urllib.request, "urlopen", urlopen):
            call()
        return sent

    def chat(self, cancel_event=None):
        llm._chat("system", "user", stream=False)

    def test_chat_by_default_task_in_the_heavy_scheduler(self):
        self.assertEqual(["chat"], self.sent_class(self.chat))
        done = threading.Event()
        heavy = scheduler.HeavyScheduler(lambda cancel_event=None: (self.chat(), done.set()))
        try:
            sent = self.sent_class(lambda: (heavy.submit("j1", "u", "d", ()), done.wait(5)))
            self.assertEqual(["task"], sent)

            def held():
                with heavy.slot("j2", "u", "d"):
                    self.chat()
            self.assertEqual(["task"], self.sent_class(held))
        finally:
            heavy.stop()
        self.assertEqual(["chat"], self.sent_class(self.chat))
        with self.assertRaises(ValueError):
            with gpu_gate.work_class("urgent"):
                pass

    def test_exclusive_calls_send_the_exclusive_header(self):
        sent = []

        def urlopen(req, timeout=None):
            sent.append((req.get_header(gpu_gate.CLASS_HEADER.capitalize()),
                         req.get_header(gpu_gate.EXCLUSIVE_HEADER.capitalize())))
            return self.Reply()

        with mock.patch.object(llm.urllib.request, "urlopen", urlopen):
            self.chat()
            with gpu_gate.work_class("task"), gpu_gate.exclusive():
                self.chat()
            self.chat()
            with mock.patch.object(gpu_gate, "TASK_EXCLUSIVE", False), gpu_gate.exclusive():
                self.chat()
        self.assertEqual(sent, [("chat", None), ("task", "1"), ("chat", None), ("chat", None)])

    def test_the_exclusive_switch_falls_back_to_on(self):
        self.assertEqual(gpu_gate.parse_exclusive(None), (True, None))
        self.assertEqual(gpu_gate.parse_exclusive(" Off "), (False, None))
        on, error = gpu_gate.parse_exclusive("sometimes")
        self.assertTrue(on)
        self.assertIn("sometimes", error)

    def test_a_gate_that_is_down_fails_the_call(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        with mock.patch.object(llm, "OLLAMA_URL", "http://127.0.0.1:%d" % port):
            with self.assertRaises(urllib.error.URLError):
                llm._chat("system", "user", stream=False, timeout=5)


class FakeGate(BaseHTTPRequestHandler):
    """A machine gate that keeps a chat call waiting while `hold` is set and tells where it is."""
    hold = threading.Event()
    tickets = []
    polls = []

    def log_message(self, fmt, *args):
        return

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        ticket = self.path.rsplit("/", 1)[-1]
        FakeGate.polls.append(ticket)
        if not self.path.startswith("/ticket/") or ticket not in FakeGate.tickets:
            return self._send(200, {"state": "unknown"})
        if FakeGate.hold.is_set():
            return self._send(200, {"state": "waiting", "position": 2, "waiting": 3, "running": 4,
                                    "class": "chat", "waited": 1.5})
        self._send(200, {"state": "running"})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        FakeGate.tickets.append(self.headers.get(gpu_gate.TICKET_HEADER))
        while FakeGate.hold.is_set():
            time.sleep(0.02)
        self._send(200, {"message": {"content": "ok"}})


class WaitReportTest(unittest.TestCase):
    """35/5 (M1-4): where a chat call waits at the machine gate."""

    def setUp(self):
        FakeGate.hold = threading.Event()
        FakeGate.tickets, FakeGate.polls = [], []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGate)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        for name, value in (("WAIT_FIRST_POLL", 0.05), ("WAIT_POLL", 0.05)):
            patcher = mock.patch.object(gpu_gate, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        FakeGate.hold.clear()
        self.server.shutdown()
        self.server.server_close()

    def test_a_waiting_call_reports_its_place_and_clears_it(self):
        reports = []
        FakeGate.hold.set()
        threading.Timer(0.4, FakeGate.hold.clear).start()
        with mock.patch.object(llm, "OLLAMA_URL", self.url), gpu_gate.report_wait(reports.append):
            content, _, _ = llm._chat_call("system", "user", stream=False, timeout=5)
        self.assertEqual(content, "ok")
        self.assertEqual(reports, [{"position": 2, "waiting": 3, "waited": 1.5}, None])
        ticket = FakeGate.tickets[0]
        self.assertRegex(ticket, r"^[0-9a-f]{32}$")
        self.assertEqual(set(FakeGate.polls), {ticket})

    def test_no_reporter_no_ticket_and_no_gate_no_report(self):
        with mock.patch.object(llm, "OLLAMA_URL", self.url):
            llm._chat_call("system", "user", stream=False, timeout=5)
        self.assertEqual((FakeGate.tickets, FakeGate.polls), ([None], []))
        # a model server without the ticket path (Ollama: 404) ends the watching at once
        reports = []
        with mock.patch.object(gpu_gate, "_ticket_state", lambda base, ticket: None):
            with mock.patch.object(llm, "OLLAMA_URL", self.url), \
                    gpu_gate.report_wait(reports.append):
                FakeGate.hold.set()
                threading.Timer(0.3, FakeGate.hold.clear).start()
                llm._chat_call("system", "user", stream=False, timeout=5)
        self.assertEqual(reports, [])

    def test_ak16_a_call_waiting_at_the_gate_ends_when_its_abort_event_is_set(self):
        # test 21: a stopped task kept its call at the model for 3 minutes
        FakeGate.hold.set()
        abort = threading.Event()
        threading.Timer(0.3, abort.set).start()
        started = time.monotonic()
        with mock.patch.object(llm, "OLLAMA_URL", self.url), gpu_gate.abort_on(abort), \
                self.assertRaises(llm.GenerationCancelled):
            llm._chat_call("system", "user", stream=False, timeout=30)
        self.assertLess(time.monotonic() - started, 3)
        self.assertIsNone(gpu_gate.abort_event())
        # without an abort event the same call waits for its answer
        threading.Timer(0.3, FakeGate.hold.clear).start()
        with mock.patch.object(llm, "OLLAMA_URL", self.url), gpu_gate.abort_on(threading.Event()):
            self.assertEqual(llm._chat_call("system", "user", stream=False, timeout=30)[0], "ok")


class BudgetTest(unittest.TestCase):
    """35/5 (X38/X40): a time budget, the wait for the GPU included."""

    def test_a_background_call_gives_up_when_its_budget_ends(self):
        gate = gpu_gate.GpuGate(grace_seconds=0, max_wait_seconds=600)
        with gate.foreground():
            started = time.monotonic()
            with self.assertRaises(gpu_gate.OutOfTime), gpu_gate.within(0.3):
                with gate.background():
                    pass
            self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(gate.stats()["background_waiting"], 0)

    def test_ak16_a_background_wait_ends_when_its_abort_event_is_set(self):
        gate = gpu_gate.GpuGate(grace_seconds=0, max_wait_seconds=600)
        abort = threading.Event()
        threading.Timer(0.3, abort.set).start()
        with gate.foreground():
            started = time.monotonic()
            with self.assertRaises(gpu_gate.Aborted), gpu_gate.abort_on(abort):
                with gate.background():
                    pass
            self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(gate.stats()["background_waiting"], 0)

    def test_the_call_time_out_is_what_is_left(self):
        self.assertEqual(gpu_gate.time_left(600), 600)
        with gpu_gate.within(20):
            self.assertLessEqual(gpu_gate.time_left(600), 20)
            self.assertEqual(gpu_gate.time_left(5), 5)
            with gpu_gate.within(60):
                self.assertLessEqual(gpu_gate.remaining(), 20)
        with gpu_gate.within(0.5), self.assertRaises(gpu_gate.OutOfTime):
            gpu_gate.time_left(600)
        self.assertIsNone(gpu_gate.remaining())

    def test_a_bounded_ask_that_does_not_fit_is_logged(self):
        def slow(system, user):
            raise socket.timeout("timed out")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, \
                self.assertRaises(TimeoutError):
            gpu_gate.bounded(slow, 30, "smoothing")("s", "u")
        self.assertIn("smoothing skipped: not done within its 30s budget", err.getvalue())

        def fails(system, user):
            raise ValueError("bad reply")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, \
                self.assertRaises(ValueError):
            gpu_gate.bounded(fails, 30, "smoothing")("s", "u")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
