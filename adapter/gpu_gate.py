"""GPU priority for the shared model server (E26).

The box has one GPU and one Ollama; the adapter's own model calls (chat,
reports, analysis) are what a user is waiting for, the graph extraction is
background work. Background callers reach the model through a small broker on
a loopback-only port instead of calling Ollama directly. The model server runs
ADAPTER_GPU_SLOTS calls at once (the machine gate's slots; 1 by default). With
one slot the broker lets a background call through only when no foreground call
is running and none ended within the last ADAPTER_GPU_GRACE_SECONDS (a chat turn
makes several calls in a row). With more, background calls run next to the
foreground ones but leave one slot free for a chat, at most
ADAPTER_GPU_MAX_BACKGROUND of them at once. A background call that has waited
ADAPTER_GPU_MAX_WAIT_SECONDS goes anyway (within that limit), so extraction
never starves.

A background call already running is not interrupted: a chat that arrives
meanwhile waits for it inside Ollama (one extraction call, typically 10-60 s).

Between the apps of a box (the Spark's Matrix AI and Office AI) a machine-wide
gate decides (model_gate/, P5): OLLAMA_URL points at it and every model call
names its class in X-GPU-Class. A call is "chat" unless the thread runs under
work_class(): the heavy scheduler's jobs are "task", the broker's calls are
"background". Ollama ignores the header where there is no gate.

34/1 (P1): calls made under exclusive() (the Feladat mode's engine, report and
proposal calls) also send X-GPU-Exclusive: 1, and the machine gate runs them
alone on the model server. With OLLAMA_NUM_PARALLEL > 1 a call decoded in one
batch with another one gets slightly different logits, so at temperature 0 and
a fixed seed the same task could still take another plan or ask other
questions. ADAPTER_TASK_EXCLUSIVE=off sends no such header (the calls share the
model server again, as before).
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROXIED = frozenset(("/api/chat", "/api/generate", "/v1/chat/completions"))
MAX_BODY = 16 * 1024 * 1024
CLASS_HEADER = "X-GPU-Class"
EXCLUSIVE_HEADER = "X-GPU-Exclusive"
CLASSES = ("chat", "task", "background")
_work = threading.local()


def parse_exclusive(raw):
    """(on, error) of ADAPTER_TASK_EXCLUSIVE: on unless "off"; anything unknown is on (the
    reproducible task), with an error to log."""
    value = (raw or "").strip().lower()
    if value in ("", "on", "true", "1", "yes"):
        return True, None
    if value in ("off", "false", "0", "no"):
        return False, None
    return True, "%r is not on or off" % raw


TASK_EXCLUSIVE, _EXCLUSIVE_ERROR = parse_exclusive(os.environ.get("ADAPTER_TASK_EXCLUSIVE"))
if _EXCLUSIVE_ERROR:
    sys.stderr.write("[adapter] ADAPTER_TASK_EXCLUSIVE ignored (%s): on applies\n"
                     % _EXCLUSIVE_ERROR)


def current_class():
    """The machine gate class of this thread's model calls (chat by default)."""
    return getattr(_work, "name", "chat")


def exclusive_now():
    """Whether this thread's model calls ask the machine gate to run alone."""
    return bool(getattr(_work, "exclusive", False))


@contextmanager
def exclusive():
    """Mark the model calls made by this thread inside the block as ones the machine gate
    runs alone (when ADAPTER_TASK_EXCLUSIVE is on)."""
    previous = getattr(_work, "exclusive", None)
    _work.exclusive = bool(previous) or TASK_EXCLUSIVE
    try:
        yield
    finally:
        if previous is None:
            del _work.exclusive
        else:
            _work.exclusive = previous


def call_headers():
    """The machine gate headers of a model call made by this thread now."""
    headers = {CLASS_HEADER: current_class()}
    if exclusive_now():
        headers[EXCLUSIVE_HEADER] = "1"
    return headers


@contextmanager
def work_class(name):
    """Mark the model calls made by this thread inside the block."""
    if name not in CLASSES:
        raise ValueError("unknown GPU class %r" % name)
    previous = getattr(_work, "name", None)
    _work.name = name
    try:
        yield
    finally:
        if previous is None:
            del _work.name
        else:
            _work.name = previous


def _whole(raw, default, low, high, name):
    """An integer setting in range; anything else is the default (logged)."""
    try:
        value = int((raw or "").strip() or default)
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        sys.stderr.write("[adapter] %s=%r is not a whole number %d-%d: %d\n" % (name, raw, low, high, default))
        return default
    return value


class GpuGate:
    def __init__(self, grace_seconds=2.0, max_wait_seconds=240.0, clock=time.monotonic, slots=1,
                 max_background=1):
        self.grace = grace_seconds
        self.max_wait = max_wait_seconds
        self.clock = clock
        self.slots = max(1, int(slots))
        # More than one slot: one stays free for a chat (as on the machine gate).
        self.shared = self.slots - 1 if self.slots > 1 else 1
        self.max_background = max(1, min(int(max_background), self.shared))
        self.cond = threading.Condition()
        self.foreground_active = 0
        self.last_foreground_end = float("-inf")
        self.background_active = 0
        self.waiting = 0
        self.counts = {"foreground": 0, "background": 0, "background_forced": 0}

    @classmethod
    def from_env(cls):
        return cls(float(os.environ.get("ADAPTER_GPU_GRACE_SECONDS", "2") or 0),
                   float(os.environ.get("ADAPTER_GPU_MAX_WAIT_SECONDS", "240") or 0),
                   slots=_whole(os.environ.get("ADAPTER_GPU_SLOTS"), 1, 1, 16, "ADAPTER_GPU_SLOTS"),
                   max_background=_whole(os.environ.get("ADAPTER_GPU_MAX_BACKGROUND"), 1, 1, 15,
                                         "ADAPTER_GPU_MAX_BACKGROUND"))

    @contextmanager
    def foreground(self):
        with self.cond:
            self.foreground_active += 1
            self.counts["foreground"] += 1
        try:
            yield
        finally:
            with self.cond:
                self.foreground_active -= 1
                self.last_foreground_end = self.clock()
                self.cond.notify_all()

    def _free(self):
        """A background call may start now: with one slot, nothing else runs and no foreground call
        ended within the grace; with more, one slot stays free beside the running calls."""
        if self.background_active >= self.max_background:
            return False
        if self.slots == 1:
            return (self.foreground_active == 0 and self.background_active == 0
                    and self.clock() - self.last_foreground_end >= self.grace)
        return self.foreground_active + self.background_active < self.shared

    @contextmanager
    def background(self):
        deadline = self.clock() + self.max_wait
        forced = False
        with self.cond:
            self.waiting += 1
            try:
                while True:
                    if self._free():
                        break
                    if self.background_active < self.max_background and self.clock() >= deadline:
                        forced = True
                        break
                    self.cond.wait(0.25)
            finally:
                self.waiting -= 1
            self.background_active += 1
            self.counts["background_forced" if forced else "background"] += 1
        try:
            yield
        finally:
            with self.cond:
                self.background_active -= 1
                self.cond.notify_all()

    def stats(self):
        with self.cond:
            return {"slots": self.slots, "max_background": self.max_background,
                    "foreground_active": self.foreground_active,
                    "background_active": self.background_active,
                    "background_waiting": self.waiting, "counts": dict(self.counts)}


# One gate per process: llm.py marks foreground calls, the broker waits on it.
GATE = GpuGate.from_env()


def make_broker_handler(gate, upstream, timeout=900.0):
    """HTTP handler forwarding model calls to `upstream` behind gate.background()."""

    class BrokerHandler(BaseHTTPRequestHandler):
        server_version = "ViVeSecGpuBroker/1.0"

        def _reply(self, status, data, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status, message):
            self._reply(status, json.dumps({"error": message}).encode("utf-8"))

        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            if self.path == "/health":
                return self._reply(200, json.dumps(dict(gate.stats(), ok=True)).encode())
            self._error(404, "not found")

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path not in PROXIED:
                return self._error(404, "not found")
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._error(413, "body missing or too large")
            body = self.rfile.read(length)
            try:
                if json.loads(body.decode("utf-8")).get("stream"):
                    return self._error(400, "streaming is not supported by the broker")
            except (ValueError, UnicodeDecodeError, AttributeError):
                return self._error(400, "invalid JSON body")
            req = urllib.request.Request(upstream + path, data=body, method="POST",
                                         headers={"Content-Type": "application/json",
                                                  CLASS_HEADER: "background"})
            with gate.background():
                try:
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        status, data = resp.status, resp.read()
                        ctype = resp.headers.get("Content-Type", "application/json")
                except urllib.error.HTTPError as e:
                    status, data = e.code, e.read()
                    ctype = e.headers.get("Content-Type", "application/json")
                except (urllib.error.URLError, OSError) as e:
                    return self._error(502, "model server unreachable: %s" % type(e).__name__)
            self._reply(status, data, ctype)

    return BrokerHandler


def start_broker(gate, upstream, port):
    """Serve the broker on 127.0.0.1:port (never another interface)."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_broker_handler(gate, upstream))
    threading.Thread(target=server.serve_forever, name="gpu-broker", daemon=True).start()
    sys.stderr.write("[adapter] gpu broker on 127.0.0.1:%d -> %s\n"
                     % (server.server_port, upstream))
    return server
