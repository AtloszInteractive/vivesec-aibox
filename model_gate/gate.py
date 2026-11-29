#!/usr/bin/env python3
"""Machine-wide GPU gate (P5): every model call of every app on the box passes here.

    MATRIX_GPU_GATE_PORT=8094 MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:11435 python3 gate.py

The Spark runs several apps (Matrix AI, Office AI) on one GPU and one Ollama. Inside an app its adapter
still decides: one heavy job at a time (the adapter scheduler), graph extraction waits for that adapter's
chat (its GPU broker). Between the apps this gate decides. It lets one model call through at a time and,
when the GPU frees up, the waiting call of the highest class goes next:

    chat        an answer a user is waiting for, in any app
    task        agent steps, quick functions, whole-document analysis (the adapter's heavy scheduler)
    background  graph extraction, indexing (the adapter's GPU broker)

The caller names its class in the X-GPU-Class header; a call without a known class is background, so an
unlabelled caller never overtakes a user's chat. A running call is never interrupted. After a call of a
higher class ended, the lower classes wait MATRIX_GPU_GATE_GRACE seconds (a chat turn makes several calls in
a row). A call that has waited MATRIX_GPU_GATE_MAX_WAIT seconds goes next whatever its class, so nothing
starves. A caller that hangs up while it waits leaves the queue; one that hangs up while its answer streams
ends the upstream call too.

There is no way around it: the adapters' OLLAMA_URL is this gate, so while it is down their model calls fail
(systemd restarts it). Only model calls and the read-only model list pass; pulling, copying or deleting a
model does not.

GET /health: the queue and, per class, the calls, the forced and abandoned ones and the waits (seconds).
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
    """One call at a time; the next one by class, then by arrival; MAX_WAIT beats the class."""

    def __init__(self, grace_seconds=2.0, max_wait_seconds=240.0, clock=time.monotonic):
        self.grace = grace_seconds
        self.max_wait = max_wait_seconds
        self.clock = clock
        self.cond = threading.Condition()
        self.running = None
        self.queue = []
        self.seq = itertools.count()
        self.last_end = {name: float("-inf") for name in CLASSES}
        self.counts = {name: {"calls": 0, "forced": 0, "abandoned": 0, "wait_total": 0.0, "wait_max": 0.0}
                       for name in CLASSES}

    def _head(self, now):
        due = [ticket for ticket in self.queue if now - ticket["since"] >= self.max_wait]
        if due:
            return min(due, key=lambda ticket: ticket["seq"]), True
        return min(self.queue, key=lambda ticket: (ticket["rank"], ticket["seq"])), False

    def _settled(self, rank, now):
        return all(now - self.last_end[name] >= self.grace for name in CLASSES[:rank])

    def acquire(self, name, gone=None):
        """Wait for the GPU; returns (seconds waited, forced). Abandoned when gone() turns true first."""
        rank = CLASSES.index(name)
        with self.cond:
            ticket = {"rank": rank, "since": self.clock(), "seq": next(self.seq)}
            self.queue.append(ticket)
            try:
                while True:
                    now = self.clock()
                    if self.running is None:
                        head, forced = self._head(now)
                        if head is ticket and (forced or self._settled(rank, now)):
                            break
                    if gone is not None and gone():
                        self.counts[name]["abandoned"] += 1
                        raise Abandoned()
                    self.cond.wait(0.1)
            finally:
                self.queue.remove(ticket)
                self.cond.notify_all()
            self.running = name
            waited = max(0.0, now - ticket["since"])
            count = self.counts[name]
            count["calls"] += 1
            count["forced"] += int(forced)
            count["wait_total"] += waited
            count["wait_max"] = max(count["wait_max"], waited)
            return waited, forced

    def release(self, name):
        with self.cond:
            self.running = None
            self.last_end[name] = self.clock()
            self.cond.notify_all()

    @contextmanager
    def slot(self, name, gone=None):
        waited, forced = self.acquire(name, gone)
        try:
            yield waited, forced
        finally:
            self.release(name)

    def stats(self):
        with self.cond:
            waiting = {name: 0 for name in CLASSES}
            for ticket in self.queue:
                waiting[CLASSES[ticket["rank"]]] += 1
            return {"running": self.running, "waiting": waiting,
                    "grace": self.grace, "max_wait": self.max_wait,
                    "classes": {name: {key: round(value, 3) if isinstance(value, float) else value
                                       for key, value in count.items()}
                                for name, count in self.counts.items()}}


def call_class(raw):
    name = (raw or "").strip().lower()
    return name if name in CLASSES else "background"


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
            try:
                with gate.slot(name, self._gone) as (waited, forced):
                    started = time.monotonic()
                    status = self._forward("POST", path, body)
                    ran = time.monotonic() - started
            except Abandoned:
                sys.stderr.write("[gpu-gate] class=%s abandoned while waiting\n" % name)
                self.close_connection = True
                return
            sys.stderr.write("[gpu-gate] class=%s path=%s wait=%.2f run=%.2f status=%s%s\n"
                             % (name, path, waited, ran, status, " forced" if forced else ""))

    return GateHandler


def make_server(gate, upstream, port, host="127.0.0.1"):
    """Loopback only: the gate is never reachable from another machine."""
    server = ThreadingHTTPServer((host, port), make_handler(gate, upstream))
    server.daemon_threads = True
    return server


def settings(env):
    """Port, upstream, grace and max wait from the environment; ValueError names what is wrong."""
    try:
        port = int(env.get("MATRIX_GPU_GATE_PORT", ""))
    except ValueError:
        port = 0
    if not 1024 <= port <= 65535:
        raise ValueError("MATRIX_GPU_GATE_PORT must be a port number (1024-65535)")
    upstream = (env.get("MATRIX_GPU_GATE_UPSTREAM") or "").rstrip("/")
    if not re.match(r"^http://(127\.\d+\.\d+\.\d+|localhost):\d+$", upstream):
        raise ValueError("MATRIX_GPU_GATE_UPSTREAM must be a loopback http:// URL")
    values = {}
    for key, default, low in (("MATRIX_GPU_GATE_GRACE", "2", 0.0), ("MATRIX_GPU_GATE_MAX_WAIT", "240", 1.0)):
        try:
            values[key] = float(env.get(key) or default)
        except ValueError:
            values[key] = -1.0
        if not low <= values[key] <= 3600:
            raise ValueError("%s must be a number of seconds (%g-3600)" % (key, low))
    return port, upstream, values["MATRIX_GPU_GATE_GRACE"], values["MATRIX_GPU_GATE_MAX_WAIT"]


def main():
    try:
        port, upstream, grace, max_wait = settings(os.environ)
    except ValueError as e:
        sys.stderr.write("[gpu-gate] %s\n" % e)
        return 2
    server = make_server(ClassGate(grace, max_wait), upstream, port)
    sys.stderr.write("[gpu-gate] 127.0.0.1:%d -> %s (grace %gs, max wait %gs)\n" % (port, upstream, grace, max_wait))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
