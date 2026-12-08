#!/usr/bin/env python3
"""Machine-wide GPU gate (P5): every model call of every app on the box passes here.

    MATRIX_GPU_GATE_PORT=8094 MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:11435 python3 gate.py

The Spark runs several apps (Matrix AI, Office AI) on one GPU and one Ollama. Inside an app its adapter
still decides (its heavy scheduler's workers, its GPU broker for graph extraction). Between the apps this gate
decides. It lets MATRIX_GPU_GATE_SLOTS model calls through at once (the Ollama's OLLAMA_NUM_PARALLEL; 1 when
unset) and, when a slot frees up, the waiting call of the highest class goes next:

    chat        an answer a user is waiting for, in any app
    task        agent steps, quick functions, whole-document analysis (the adapter's heavy scheduler)
    background  graph extraction, indexing (the adapter's GPU broker)

With more than one slot, one is always kept for chat: task and background together hold at most slots - 1,
task at most MATRIX_GPU_GATE_MAX_TASK of them (unset: all of those), background at most
MATRIX_GPU_GATE_MAX_BACKGROUND (1).

The caller names its class in the X-GPU-Class header; a call without a known class is background, so an
unlabelled caller never overtakes a user's chat. A running call is never interrupted. Within
MATRIX_GPU_GATE_GRACE seconds after a call of a higher class ended, a lower class does not take the last free
slot (a chat turn makes several calls in a row). A call that has waited MATRIX_GPU_GATE_MAX_WAIT seconds goes
next whatever its class (within the limits above), so nothing starves. A caller that hangs up while it waits
leaves the queue; one that hangs up while its answer streams ends the upstream call too.

A call with X-GPU-Exclusive: 1 (an Office AI task step, 34/1) runs alone: it starts only when no call runs
(and after the grace), nothing starts while it runs, and once it is the next in turn the calls behind it wait
so the running ones drain (a chat ranks before a task, so it may still go first). The Ollama decodes parallel
calls in one batch, and a batch gives slightly different numbers than a call alone: at temperature 0 and a
fixed seed the same task could still take another plan. After MATRIX_GPU_GATE_MAX_WAIT it goes before the
others like any call, so it does not starve.

There is no way around it: the adapters' OLLAMA_URL is this gate, so while it is down their model calls fail
(systemd restarts it). Only model calls and the read-only model list pass; pulling, copying or deleting a
model does not.

GET /health: the slots and limits, the running and waiting calls and, per class, the calls, the forced and
abandoned ones and the waits (seconds).
Every gated call writes one line to stderr: class, wait, run time, status (no content).
"""
import itertools
import json
import os
import re
import select
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLASSES = ("chat", "task", "background")
CLASS_HEADER = "X-GPU-Class"
EXCLUSIVE_HEADER = "X-GPU-Exclusive"
GATED = frozenset(("/api/chat", "/api/generate", "/api/embed", "/api/embeddings",
                   "/v1/chat/completions", "/v1/completions", "/v1/embeddings"))
PASS_GET = frozenset(("/api/tags", "/api/version", "/api/ps", "/v1/models"))
PASS_POST = frozenset(("/api/show",))
MAX_BODY = 32 * 1024 * 1024
UPSTREAM_TIMEOUT = 3600.0
CHUNK = 64 * 1024


class Abandoned(Exception):
    """The caller hung up while it waited."""


class ClassGate:
    """`slots` calls at a time. A free slot goes to the waiting call of the highest class, then the
    earliest; one that waited MAX_WAIT goes before the classes. With more than one slot, one is always
    kept for chat: task and background together hold at most slots - 1, each class at most its limit."""

    def __init__(self, grace_seconds=2.0, max_wait_seconds=240.0, clock=time.monotonic, slots=1,
                 max_task=None, max_background=1):
        self.grace = grace_seconds
        self.max_wait = max_wait_seconds
        self.clock = clock
        self.slots = max(1, int(slots))
        self.reserve = 1 if self.slots > 1 else 0
        shared = self.slots - self.reserve
        self.limits = {"chat": self.slots,
                       "task": min(shared, max_task if max_task else shared),
                       "background": min(shared, max(1, int(max_background or 1)))}
        self.cond = threading.Condition()
        self.running = {name: 0 for name in CLASSES}
        self.exclusive_running = 0
        self.exclusive_calls = 0
        self.queue = []
        self.seq = itertools.count()
        self.last_end = {name: float("-inf") for name in CLASSES}
        self.counts = {name: {"calls": 0, "forced": 0, "abandoned": 0, "wait_total": 0.0, "wait_max": 0.0}
                       for name in CLASSES}

    def active(self):
        return sum(self.running.values())

    def _settled(self, rank, now):
        return all(now - self.last_end[name] >= self.grace for name in CLASSES[:rank])

    def _admissible(self, ticket, now, forced):
        """A slot is free for the ticket's class. Within the grace after a higher class's call, a lower
        class may not take the last free slot: the next call of that chat turn finds it free."""
        name = CLASSES[ticket["rank"]]
        active = self.active()
        if self.exclusive_running:
            return False
        if ticket["exclusive"]:
            return active == 0 and (forced or self._settled(ticket["rank"], now))
        if active >= self.slots or self.running[name] >= self.limits[name]:
            return False
        if ticket["rank"] and active - self.running["chat"] >= self.slots - self.reserve:
            return False
        return forced or active + 1 < self.slots or self._settled(ticket["rank"], now)

    def _next(self, now):
        """The ticket the next free slot goes to, or None while none of the waiting calls may start.
        The waiting calls in turn: the ones that waited MAX_WAIT (forced) by arrival, then by class and
        arrival. A call that may not start yet is skipped, except an exclusive one: the calls after it
        wait too, so the running ones drain and it gets the model server to itself."""
        def turn(ticket):
            due = now - ticket["since"] >= self.max_wait
            return (0, 0, ticket["seq"]) if due else (1, ticket["rank"], ticket["seq"])

        for ticket in sorted(self.queue, key=turn):
            forced = turn(ticket)[0] == 0
            if self._admissible(ticket, now, forced):
                return ticket, forced
            if ticket["exclusive"]:
                break
        return None, False

    def acquire(self, name, gone=None, exclusive=False):
        """Wait for a slot; returns (seconds waited, forced). Abandoned when gone() turns true first.
        An exclusive call runs alone: it starts when nothing runs and nothing starts while it runs."""
        rank = CLASSES.index(name)
        exclusive = bool(exclusive) and self.slots > 1
        with self.cond:
            ticket = {"rank": rank, "since": self.clock(), "seq": next(self.seq),
                      "exclusive": exclusive}
            self.queue.append(ticket)
            try:
                while True:
                    now = self.clock()
                    head, forced = self._next(now)
                    if head is ticket:
                        break
                    if gone is not None and gone():
                        self.counts[name]["abandoned"] += 1
                        raise Abandoned()
                    self.cond.wait(0.1)
            finally:
                self.queue.remove(ticket)
                self.cond.notify_all()
            self.running[name] += 1
            if exclusive:
                self.exclusive_running += 1
                self.exclusive_calls += 1
            waited = max(0.0, now - ticket["since"])
            count = self.counts[name]
            count["calls"] += 1
            count["forced"] += int(forced)
            count["wait_total"] += waited
            count["wait_max"] = max(count["wait_max"], waited)
            return waited, forced

    def release(self, name, exclusive=False):
        with self.cond:
            self.running[name] = max(0, self.running[name] - 1)
            if exclusive and self.slots > 1:
                self.exclusive_running = max(0, self.exclusive_running - 1)
            self.last_end[name] = self.clock()
            self.cond.notify_all()

    @contextmanager
    def slot(self, name, gone=None, exclusive=False):
        waited, forced = self.acquire(name, gone, exclusive)
        try:
            yield waited, forced
        finally:
            self.release(name, exclusive)

    def stats(self):
        with self.cond:
            waiting = {name: 0 for name in CLASSES}
            for ticket in self.queue:
                waiting[CLASSES[ticket["rank"]]] += 1
            exclusive = {"running": self.exclusive_running, "calls": self.exclusive_calls,
                         "waiting": sum(1 for ticket in self.queue if ticket["exclusive"])}
            return {"slots": self.slots, "limits": dict(self.limits), "running": dict(self.running),
                    "waiting": waiting, "exclusive": exclusive,
                    "grace": self.grace, "max_wait": self.max_wait,
                    "classes": {name: {key: round(value, 3) if isinstance(value, float) else value
                                       for key, value in count.items()}
                                for name, count in self.counts.items()}}


def call_class(raw):
    name = (raw or "").strip().lower()
    return name if name in CLASSES else "background"


def call_exclusive(raw):
    return (raw or "").strip().lower() in ("1", "true", "on", "yes")


def make_handler(gate, upstream, timeout=UPSTREAM_TIMEOUT):
    class GateHandler(BaseHTTPRequestHandler):
        server_version = "ViVeSecGpuGate/1.0"
        timeout = 120

        def log_message(self, fmt, *args):
            return

        def _reply(self, status, data, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status, message):
            self._reply(status, json.dumps({"error": message}).encode("utf-8"))

        def _gone(self):
            """The caller closed its connection (it sends nothing more once the body is read)."""
            try:
                readable = select.select([self.connection], [], [], 0)[0]
                return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except (OSError, ValueError):
                return True

        def _forward(self, method, path, body=None):
            """Relay the upstream answer as it comes (a stream stays a stream); returns the status."""
            req = urllib.request.Request(upstream + path, data=body, method=method,
                                         headers={"Content-Type": "application/json"})
            try:
                resp = urllib.request.urlopen(req, timeout=timeout)
            except urllib.error.HTTPError as e:
                self._reply(e.code, e.read(), e.headers.get("Content-Type", "application/json"))
                return e.code
            except (urllib.error.URLError, OSError) as e:
                self._error(502, "model server unreachable: %s" % type(e).__name__)
                return 502
            with resp:
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                length = resp.headers.get("Content-Length")
                if length:
                    self.send_header("Content-Length", length)
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                try:
                    while True:
                        chunk = resp.read1(CHUNK)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return 499
            return resp.status

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/health":
                return self._reply(200, json.dumps(dict(gate.stats(), ok=True)).encode("utf-8"))
            if path in PASS_GET:
                return self._forward("GET", path)
            self._error(404, "not found")

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path not in GATED and path not in PASS_POST:
                return self._error(404, "not found")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_BODY:
                return self._error(413, "body missing or too large")
            body = self.rfile.read(length)
            if path in PASS_POST:
                return self._forward("POST", path, body)
            name = call_class(self.headers.get(CLASS_HEADER))
            exclusive = call_exclusive(self.headers.get(EXCLUSIVE_HEADER))
            try:
                with gate.slot(name, self._gone, exclusive) as (waited, forced):
                    started = time.monotonic()
                    status = self._forward("POST", path, body)
                    ran = time.monotonic() - started
            except Abandoned:
                sys.stderr.write("[gpu-gate] class=%s abandoned while waiting\n" % name)
                self.close_connection = True
                return
            sys.stderr.write("[gpu-gate] class=%s path=%s wait=%.2f run=%.2f status=%s%s%s\n"
                             % (name, path, waited, ran, status, " forced" if forced else "",
                                " exclusive" if exclusive else ""))

    return GateHandler


def make_server(gate, upstream, port, host="127.0.0.1"):
    """Loopback only: the gate is never reachable from another machine."""
    server = ThreadingHTTPServer((host, port), make_handler(gate, upstream))
    server.daemon_threads = True
    return server


def _count(env, key, default, low, high):
    raw = (env.get(key) or "").strip() or default
    if not re.fullmatch(r"\d{1,2}", raw) or not low <= int(raw) <= high:
        raise ValueError("%s must be a whole number (%d-%d)" % (key, low, high))
    return int(raw)


def settings(env):
    """The gate's settings from the environment; ValueError names what is wrong."""
    try:
        port = int(env.get("MATRIX_GPU_GATE_PORT", ""))
    except ValueError:
        port = 0
    if not 1024 <= port <= 65535:
        raise ValueError("MATRIX_GPU_GATE_PORT must be a port number (1024-65535)")
    upstream = (env.get("MATRIX_GPU_GATE_UPSTREAM") or "").rstrip("/")
    if not re.match(r"^http://(127\.\d+\.\d+\.\d+|localhost):\d+$", upstream):
        raise ValueError("MATRIX_GPU_GATE_UPSTREAM must be a loopback http:// URL")
    values = {"port": port, "upstream": upstream}
    for key, name, default, low in (("MATRIX_GPU_GATE_GRACE", "grace", "2", 0.0),
                                    ("MATRIX_GPU_GATE_MAX_WAIT", "max_wait", "240", 1.0)):
        try:
            values[name] = float(env.get(key) or default)
        except ValueError:
            values[name] = -1.0
        if not low <= values[name] <= 3600:
            raise ValueError("%s must be a number of seconds (%g-3600)" % (key, low))
    slots = _count(env, "MATRIX_GPU_GATE_SLOTS", "1", 1, 16)
    shared = max(1, slots - 1)
    values["slots"] = slots
    values["max_task"] = _count(env, "MATRIX_GPU_GATE_MAX_TASK", str(shared), 1, shared)
    values["max_background"] = _count(env, "MATRIX_GPU_GATE_MAX_BACKGROUND", "1", 1, shared)
    return values


def main():
    try:
        conf = settings(os.environ)
    except ValueError as e:
        sys.stderr.write("[gpu-gate] %s\n" % e)
        return 2
    gate = ClassGate(conf["grace"], conf["max_wait"], slots=conf["slots"], max_task=conf["max_task"],
                     max_background=conf["max_background"])
    server = make_server(gate, conf["upstream"], conf["port"])
    sys.stderr.write("[gpu-gate] 127.0.0.1:%d -> %s (%d slot(s), limits %s, grace %gs, max wait %gs)\n"
                     % (conf["port"], conf["upstream"], gate.slots, gate.limits, conf["grace"], conf["max_wait"]))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
