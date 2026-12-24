import json
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gate


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def wait_until(probe, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if probe():
            return True
        time.sleep(0.02)
    return False


class ClassGateTest(unittest.TestCase):
    def queue_call(self, g, name, order, **kwargs):
        def run():
            try:
                with g.slot(name, **kwargs):
                    order.append(name)
            except gate.Abandoned:
                order.append("abandoned:" + name)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def test_higher_class_goes_first_and_a_running_call_is_not_interrupted(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600)
        order = []
        g.acquire("background")
        threads = []
        for name in ("background", "task", "chat"):
            threads.append(self.queue_call(g, name, order))
            self.assertTrue(wait_until(lambda: len(g.queue) == len(threads)))
        self.assertEqual(g.running, {"chat": 0, "task": 0, "background": 1})
        g.release("background")
        for thread in threads:
            thread.join(5)
        self.assertEqual(order, ["chat", "task", "background"])

    def test_lower_classes_wait_the_grace_after_a_higher_call(self):
        clock = FakeClock()
        g = gate.ClassGate(grace_seconds=2, max_wait_seconds=600, clock=clock)
        with g.slot("chat"):
            pass
        order = []
        task = self.queue_call(g, "task", order)
        time.sleep(0.3)
        self.assertEqual(order, [])
        # The chat turn's next call comes within the grace and goes at once.
        with g.slot("chat"):
            order.append("chat")
        clock.now += 2.5
        task.join(5)
        self.assertEqual(order, ["chat", "task"])

    def test_a_call_that_waited_max_wait_goes_before_higher_classes(self):
        clock = FakeClock()
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=10, clock=clock)
        g.acquire("chat")
        order = []
        background = self.queue_call(g, "background", order)
        self.assertTrue(wait_until(lambda: len(g.queue) == 1))
        clock.now += 5
        chat = self.queue_call(g, "chat", order)
        self.assertTrue(wait_until(lambda: len(g.queue) == 2))
        clock.now += 6  # the background call has waited 11 s, the chat 6 s
        g.release("chat")
        background.join(5)
        chat.join(5)
        self.assertEqual(order, ["background", "chat"])
        self.assertEqual(g.stats()["classes"]["background"]["forced"], 1)

    def test_a_caller_that_hangs_up_leaves_the_queue(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600)
        g.acquire("task")
        gone = threading.Event()
        order = []
        waiter = self.queue_call(g, "chat", order, gone=gone.is_set)
        self.assertTrue(wait_until(lambda: len(g.queue) == 1))
        gone.set()
        waiter.join(5)
        self.assertEqual(order, ["abandoned:chat"])
        self.assertEqual(g.queue, [])
        self.assertEqual(g.stats()["classes"]["chat"]["abandoned"], 1)

    def test_unknown_or_missing_class_is_background(self):
        self.assertEqual(gate.call_class(" Chat "), "chat")
        self.assertEqual(gate.call_class("urgent"), "background")
        self.assertEqual(gate.call_class(None), "background")

    def test_a_ticket_tells_its_place_in_the_queue(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600)
        g.acquire("task", ticket_id="running-1")
        order = []
        task = self.queue_call(g, "task", order, ticket_id="waiting-task")
        self.assertTrue(wait_until(lambda: len(g.queue) == 1))
        chat = self.queue_call(g, "chat", order, ticket_id="waiting-chat")
        self.assertTrue(wait_until(lambda: len(g.queue) == 2))
        # the chat goes first, so the task that came earlier is second in turn
        self.assertEqual(g.where("waiting-chat")["position"], 1)
        here = g.where("waiting-task")
        self.assertEqual((here["state"], here["position"], here["waiting"], here["running"], here["class"]),
                         ("waiting", 2, 2, 1, "task"))
        self.assertEqual(g.where("running-1"), {"state": "running"})
        self.assertEqual(g.where("nobody-here"), {"state": "unknown"})
        g.release("task", ticket_id="running-1")
        task.join(5)
        chat.join(5)
        self.assertEqual(g.where("running-1"), {"state": "unknown"})
        self.assertEqual(g.where("waiting-task"), {"state": "unknown"})


class SlotsTest(unittest.TestCase):
    def start(self, g, name, done, hold=None, exclusive=False, tag=None):
        """A call of class `name` that holds its slot until `hold` is set."""
        def run():
            with g.slot(name, exclusive=exclusive):
                done.append(tag or name)
                if hold is not None:
                    hold.wait(10)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def test_an_exclusive_call_runs_alone_after_the_running_ones_drain(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600, slots=4)
        hold_a, hold_chat, hold_x = threading.Event(), threading.Event(), threading.Event()
        done = []
        a = self.start(g, "task", done, hold_a, tag="a")
        self.assertTrue(wait_until(lambda: g.running["task"] == 1))
        x = self.start(g, "task", done, hold_x, exclusive=True, tag="x")
        self.assertTrue(wait_until(lambda: len(g.queue) == 1))
        b = self.start(g, "task", done, tag="b")
        self.assertTrue(wait_until(lambda: len(g.queue) == 2))
        time.sleep(0.3)
        # Free slots, yet the task behind the exclusive one waits: the running call drains.
        self.assertEqual(done, ["a"])
        chat = self.start(g, "chat", done, hold_chat, tag="chat")
        self.assertTrue(wait_until(lambda: done == ["a", "chat"]))
        hold_a.set()
        a.join(5)
        time.sleep(0.3)
        self.assertEqual(done, ["a", "chat"])
        hold_chat.set()
        chat.join(5)
        self.assertTrue(wait_until(lambda: done == ["a", "chat", "x"]))
        late = self.start(g, "chat", done, tag="late")
        time.sleep(0.3)
        self.assertEqual(done, ["a", "chat", "x"])
        self.assertEqual(g.stats()["exclusive"], {"running": 1, "calls": 1, "waiting": 0})
        hold_x.set()
        for thread in (x, b, late):
            thread.join(5)
        self.assertEqual(done[:3], ["a", "chat", "x"])
        self.assertEqual(sorted(done[3:]), ["b", "late"])
        self.assertEqual(g.active(), 0)

    def test_an_exclusive_call_that_waited_max_wait_goes_before_a_chat(self):
        clock = FakeClock()
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=10, clock=clock, slots=2)
        g.acquire("chat")
        hold, done = threading.Event(), []
        x = self.start(g, "task", done, hold, exclusive=True, tag="x")
        self.assertTrue(wait_until(lambda: len(g.queue) == 1))
        clock.now += 11
        chat = self.start(g, "chat", done, tag="chat")
        self.assertTrue(wait_until(lambda: len(g.queue) == 2))
        time.sleep(0.3)
        self.assertEqual(done, [])
        g.release("chat")
        self.assertTrue(wait_until(lambda: done == ["x"]))
        time.sleep(0.3)
        self.assertEqual(done, ["x"])
        hold.set()
        x.join(5)
        chat.join(5)
        self.assertEqual(done, ["x", "chat"])
        self.assertEqual(g.stats()["classes"]["task"]["forced"], 1)

    def test_with_one_slot_exclusive_changes_nothing(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600, slots=1)
        with g.slot("task", exclusive=True):
            self.assertEqual(g.stats()["exclusive"]["running"], 0)
        self.assertEqual(g.active(), 0)

    def test_one_slot_is_kept_for_chat(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600, slots=4)
        hold, done = threading.Event(), []
        threads = [self.start(g, "task", done, hold) for _ in range(4)]
        self.assertTrue(wait_until(lambda: g.running["task"] == 3 and len(g.queue) == 1))
        chat = self.start(g, "chat", done, hold)
        self.assertTrue(wait_until(lambda: g.running["chat"] == 1))
        self.assertEqual(g.active(), 4)
        hold.set()
        for thread in threads + [chat]:
            thread.join(5)
        self.assertEqual(sorted(done), ["chat"] + ["task"] * 4)

    def test_class_limits_hold_while_slots_are_free(self):
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=600, slots=4, max_task=2, max_background=1)
        hold, done = threading.Event(), []
        threads = [self.start(g, name, done, hold) for name in ("background", "background", "task", "task",
                                                                 "task")]
        self.assertTrue(wait_until(lambda: g.running == {"chat": 0, "task": 2, "background": 1}
                                   and len(g.queue) == 2))
        time.sleep(0.3)
        self.assertEqual(g.active(), 3)
        hold.set()
        for thread in threads:
            thread.join(5)
        self.assertEqual(len(done), 5)

    def test_within_the_grace_a_lower_class_leaves_the_last_slot_free(self):
        clock = FakeClock()
        g = gate.ClassGate(grace_seconds=2, max_wait_seconds=600, clock=clock, slots=2)
        with g.slot("chat"):
            pass
        hold, done = threading.Event(), []
        first = self.start(g, "chat", done, hold)
        self.assertTrue(wait_until(lambda: g.running["chat"] == 1))
        task = self.start(g, "task", done, hold)
        time.sleep(0.3)
        self.assertEqual(done, ["chat"])
        clock.now += 2.5
        self.assertTrue(wait_until(lambda: g.running["task"] == 1))
        hold.set()
        first.join(5)
        task.join(5)

    def test_a_forced_call_still_keeps_the_class_limits(self):
        clock = FakeClock()
        g = gate.ClassGate(grace_seconds=0, max_wait_seconds=10, clock=clock, slots=3)
        g.acquire("background")
        done = []
        waiting = self.start(g, "background", done)
        self.assertTrue(wait_until(lambda: len(g.queue) == 1))
        clock.now += 20
        time.sleep(0.3)
        self.assertEqual(done, [])
        g.release("background")
        waiting.join(5)
        self.assertEqual(done, ["background"])
        self.assertEqual(g.stats()["classes"]["background"]["forced"], 1)


class FakeOllama(BaseHTTPRequestHandler):
    calls = []
    release = threading.Event()

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        data = json.dumps({"models": [{"name": "m"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.calls.append((self.path, body.get("tag"), self.headers.get(gate.CLASS_HEADER)))
        if body.get("hold"):
            FakeOllama.release.wait(10)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for word in ("a", "b"):
            self.wfile.write(json.dumps({"message": {"content": word}}).encode() + b"\n")
            self.wfile.flush()
        self.close_connection = True


class GateHttpTest(unittest.TestCase):
    def setUp(self):
        FakeOllama.calls = []
        FakeOllama.release = threading.Event()
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        self.upstream.daemon_threads = True
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.gate = gate.ClassGate(grace_seconds=0, max_wait_seconds=600)
        self.server = gate.make_server(self.gate, "http://127.0.0.1:%d" % self.upstream.server_port, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port

    def tearDown(self):
        FakeOllama.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.upstream.shutdown()
        self.upstream.server_close()

    def post(self, path, body, gpu_class=None, exclusive=False):
        headers = {"Content-Type": "application/json"}
        if gpu_class:
            headers[gate.CLASS_HEADER] = gpu_class
        if exclusive:
            headers[gate.EXCLUSIVE_HEADER] = "1"
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()

    def test_streams_the_model_answer_through(self):
        status, data = self.post("/api/chat", {"tag": "x", "stream": True}, "chat")
        self.assertEqual(status, 200)
        self.assertEqual([json.loads(line)["message"]["content"] for line in data.splitlines()], ["a", "b"])
        with urllib.request.urlopen(self.url + "/api/tags", timeout=5) as resp:
            self.assertEqual(json.loads(resp.read())["models"][0]["name"], "m")
        with urllib.request.urlopen(self.url + "/health", timeout=5) as resp:
            self.assertEqual(json.loads(resp.read())["classes"]["chat"]["calls"], 1)

    def test_queued_calls_reach_the_model_by_class(self):
        results = []

        def call(tag, gpu_class, hold=False):
            results.append(self.post("/api/chat", {"tag": tag, "hold": hold}, gpu_class)[0])

        first = threading.Thread(target=call, args=("first", "background", True), daemon=True)
        first.start()
        self.assertTrue(wait_until(lambda: len(FakeOllama.calls) == 1))
        threads = []
        for tag, gpu_class in (("graph", "background"), ("agent", "task"), ("answer", "chat")):
            threads.append(threading.Thread(target=call, args=(tag, gpu_class), daemon=True))
            threads[-1].start()
            self.assertTrue(wait_until(lambda: len(self.gate.queue) == len(threads)))
        FakeOllama.release.set()
        for thread in [first] + threads:
            thread.join(10)
        self.assertEqual([tag for _, tag, _ in FakeOllama.calls], ["first", "answer", "agent", "graph"])
        self.assertEqual(results, [200] * 4)

    def test_calls_of_several_users_run_at_once(self):
        wide = gate.make_server(gate.ClassGate(grace_seconds=0, max_wait_seconds=600, slots=3),
                                "http://127.0.0.1:%d" % self.upstream.server_port, 0)
        threading.Thread(target=wide.serve_forever, daemon=True).start()
        self.addCleanup(wide.server_close)
        self.addCleanup(wide.shutdown)
        self.url = "http://127.0.0.1:%d" % wide.server_port
        threads = [threading.Thread(target=self.post, args=("/api/chat", {"tag": tag, "hold": True}, name),
                                    daemon=True)
                   for tag, name in (("anna", "chat"), ("bela", "chat"), ("agent", "task"))]
        for thread in threads:
            thread.start()
        self.assertTrue(wait_until(lambda: len(FakeOllama.calls) == 3))
        FakeOllama.release.set()
        for thread in threads:
            thread.join(10)
        self.assertEqual(sorted(tag for _, tag, _ in FakeOllama.calls), ["agent", "anna", "bela"])

    def test_an_exclusive_task_call_does_not_share_the_model_server(self):
        wide = gate.ClassGate(grace_seconds=0, max_wait_seconds=600, slots=3)
        server = gate.make_server(wide, "http://127.0.0.1:%d" % self.upstream.server_port, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = "http://127.0.0.1:%d" % server.server_port
        step = threading.Thread(target=self.post, args=("/api/chat", {"tag": "step", "hold": True}, "task"),
                                kwargs={"exclusive": True}, daemon=True)
        step.start()
        self.assertTrue(wait_until(lambda: len(FakeOllama.calls) == 1))
        other = threading.Thread(target=self.post, args=("/api/chat", {"tag": "other"}, "task"), daemon=True)
        other.start()
        self.assertTrue(wait_until(lambda: len(wide.queue) == 1))
        time.sleep(0.3)
        self.assertEqual(len(FakeOllama.calls), 1)
        FakeOllama.release.set()
        step.join(10)
        other.join(10)
        self.assertEqual([tag for _, tag, _ in FakeOllama.calls], ["step", "other"])
        self.assertEqual(wide.stats()["exclusive"]["calls"], 1)

    def test_model_management_is_not_forwarded(self):
        for path in ("/api/pull", "/api/delete", "/api/create", "/api/copy"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post(path, {"model": "m"}, "chat")
            self.assertEqual(caught.exception.code, 404)
        self.assertEqual(FakeOllama.calls, [])

    def test_a_caller_hanging_up_while_waiting_is_dropped(self):
        holder = threading.Thread(target=self.post, args=("/api/chat", {"tag": "long", "hold": True}, "task"),
                                  daemon=True)
        holder.start()
        self.assertTrue(wait_until(lambda: len(FakeOllama.calls) == 1))
        body = json.dumps({"tag": "gone"}).encode()
        raw = socket.create_connection(("127.0.0.1", self.server.server_port))
        raw.sendall(b"POST /api/chat HTTP/1.1\r\nHost: x\r\nX-GPU-Class: chat\r\nContent-Type: application/json\r\n"
                    b"Content-Length: %d\r\n\r\n%s" % (len(body), body))
        self.assertTrue(wait_until(lambda: len(self.gate.queue) == 1))
        raw.close()
        self.assertTrue(wait_until(lambda: self.gate.stats()["classes"]["chat"]["abandoned"] == 1))
        FakeOllama.release.set()
        holder.join(10)
        self.assertEqual([tag for _, tag, _ in FakeOllama.calls], ["long"])

    def test_a_waiting_call_can_be_asked_for_its_place(self):
        holder = threading.Thread(target=self.post, args=("/api/chat", {"tag": "long", "hold": True}, "task"),
                                  daemon=True)
        holder.start()
        self.assertTrue(wait_until(lambda: len(FakeOllama.calls) == 1))
        headers = {"Content-Type": "application/json", gate.CLASS_HEADER: "chat",
                   gate.TICKET_HEADER: "chat-ticket-1"}
        req = urllib.request.Request(self.url + "/api/chat", data=json.dumps({"tag": "mine"}).encode(),
                                     headers=headers)
        waiting = threading.Thread(target=lambda: urllib.request.urlopen(req, timeout=10).read(), daemon=True)
        waiting.start()
        self.assertTrue(wait_until(lambda: len(self.gate.queue) == 1))

        def where(ticket):
            with urllib.request.urlopen(self.url + "/ticket/" + ticket, timeout=5) as resp:
                return json.loads(resp.read())

        here = where("chat-ticket-1")
        self.assertEqual((here["state"], here["position"], here["waiting"], here["running"]),
                         ("waiting", 1, 1, 1))
        self.assertEqual(where("someone-else"), {"state": "unknown"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.url + "/ticket/bad", timeout=5)
        self.assertEqual(caught.exception.code, 400)
        FakeOllama.release.set()
        holder.join(10)
        waiting.join(10)
        self.assertEqual(where("chat-ticket-1"), {"state": "unknown"})

    def test_a_caller_hanging_up_while_its_call_runs_ends_the_upstream_call(self):
        body = json.dumps({"tag": "late", "hold": True}).encode()
        raw = socket.create_connection(("127.0.0.1", self.server.server_port))
        raw.sendall(b"POST /api/chat HTTP/1.1\r\nHost: x\r\nX-GPU-Class: chat\r\nContent-Type: application/json\r\n"
                    b"Content-Length: %d\r\n\r\n%s" % (len(body), body))
        self.assertTrue(wait_until(lambda: len(FakeOllama.calls) == 1))
        self.assertEqual(self.gate.active(), 1)
        raw.close()
        # the model server still holds the answer, but the slot is free again
        self.assertTrue(wait_until(lambda: self.gate.active() == 0))
        self.assertFalse(FakeOllama.release.is_set())
        status, _ = self.post("/api/chat", {"tag": "next"}, "chat")
        self.assertEqual(status, 200)

    def test_model_server_down_is_an_error(self):
        self.upstream.shutdown()
        self.upstream.server_close()
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/chat", {"tag": "x"}, "chat")
        self.assertEqual(caught.exception.code, 502)
        self.assertTrue(wait_until(lambda: self.gate.active() == 0))


class SettingsTest(unittest.TestCase):
    def test_defaults_and_refusals(self):
        env = {"MATRIX_GPU_GATE_PORT": "8094", "MATRIX_GPU_GATE_UPSTREAM": "http://127.0.0.1:11435/"}
        self.assertEqual(gate.settings(env), {"port": 8094, "upstream": "http://127.0.0.1:11435", "embed_upstream": "", "grace": 2.0,
                                              "max_wait": 240.0, "slots": 1, "max_task": 1, "max_background": 1})
        four = gate.settings(dict(env, MATRIX_GPU_GATE_SLOTS="4"))
        self.assertEqual((four["slots"], four["max_task"], four["max_background"]), (4, 3, 1))
        for extra in ({"MATRIX_GPU_GATE_PORT": "80"}, {"MATRIX_GPU_GATE_PORT": "x"},
                      {"MATRIX_GPU_GATE_UPSTREAM": "http://10.0.0.5:11434"},
                      {"MATRIX_GPU_GATE_GRACE": "-1"}, {"MATRIX_GPU_GATE_MAX_WAIT": "0"},
                      {"MATRIX_GPU_GATE_MAX_WAIT": "soon"}, {"MATRIX_GPU_GATE_SLOTS": "0"},
                      {"MATRIX_GPU_GATE_SLOTS": "17"}, {"MATRIX_GPU_GATE_SLOTS": "two"},
                      # task or background may not take the slot kept for chat
                      {"MATRIX_GPU_GATE_SLOTS": "4", "MATRIX_GPU_GATE_MAX_TASK": "4"},
                      {"MATRIX_GPU_GATE_SLOTS": "4", "MATRIX_GPU_GATE_MAX_BACKGROUND": "4"},
                      {"MATRIX_GPU_GATE_SLOTS": "1", "MATRIX_GPU_GATE_MAX_TASK": "2"}):
            with self.assertRaises(ValueError, msg=str(extra)):
                gate.settings(dict(env, **extra))


if __name__ == "__main__":
    unittest.main()
