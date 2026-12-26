#!/usr/bin/env python3
"""The only way in and out of the ViveFlow (SuperAgent) container, which runs with --network none.

    viveflow_relay.py --container NAME --port HOST_PORT --gate GATE_PORT --kit KIT [--web-search]

In:  127.0.0.1:HOST_PORT on the host -> the program's port 8000 inside the container.
Out: 127.0.0.1:8094 inside the container -> the GPU gate on the host, the listed model routes only, always
     as class `task`. With --web-search also 127.0.0.1:443 inside -> api.search.brave.com:443, that one
     name only; the TLS session stays end to end between the program and Brave.
The container has no interface, route or DNS of its own, so no setting inside the program opens more.

One process per direction: each enters the container's network namespace once and then drops root. The
parent starts the container, follows its restarts, and stops it when the installed kit no longer has this
program (a rollback to a release without ViveFlow).
"""
import argparse
import http.client
import ipaddress
import json
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROGRAM_PORT = 8000
MODEL_PORT = 8094
TLS_PORT = 443
SEARCH_HOST = "api.search.brave.com"
MODEL_ROUTES = {("POST", "/v1/chat/completions"), ("POST", "/v1/embeddings"), ("GET", "/v1/models")}
MAX_BODY = 32 << 20
MAX_CONNECTIONS = 256
MODEL_TIMEOUT = 1800
IDLE_SECONDS = 3600
CONNECT_SECONDS = 5
HELLO_SECONDS = 10
NOBODY = 65534
BUFFER = 65536


def log(text):
    print(text, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- egress: the model routes

class ModelHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ViVeSecRelay/1.0"
    timeout = 600
    gate_port = MODEL_PORT

    def log_message(self, *args):
        pass

    def refuse(self, status, text):
        data = json.dumps({"error": text}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def relay(self):
        self.close_connection = True
        path = self.path.split("?", 1)[0]
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= MAX_BODY or self.headers.get("Transfer-Encoding"):
            return self.refuse(413, "body missing or too large")
        # Read before any refusal: closing on unread data resets the connection and loses the answer.
        body = self.rfile.read(size) if size else None
        if (self.command, path) not in MODEL_ROUTES:
            return self.refuse(403, "not allowed")
        upstream = http.client.HTTPConnection("127.0.0.1", self.gate_port, timeout=MODEL_TIMEOUT)
        try:
            try:
                upstream.request(self.command, path, body=body,
                                 headers={"Content-Type": "application/json", "X-GPU-Class": "task"})
                response = upstream.getresponse()
            except (OSError, http.client.HTTPException):
                return self.refuse(502, "the model server does not answer")
            self.send_response(response.status)
            self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = response.read1(BUFFER)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (OSError, http.client.HTTPException):
            pass  # The program hung up; closing the upstream call frees the model.
        finally:
            upstream.close()

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = relay


class ModelServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer looks up the host's name here; the namespace has no DNS.
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address


# ---------------------------------------------------------------- egress: the web search

def server_name(hello):
    """The name a TLS ClientHello asks for, None when there is none or the bytes are not a ClientHello."""
    def take(data, width):
        size = int.from_bytes(data[:width], "big")
        if len(data) < width + size:
            raise ValueError("truncated")
        return data[width:width + size], data[width + size:]
    try:
        if hello[0] != 22 or hello[5] != 1:
            return None
        body, _ = take(hello[6:], 3)
        rest = body[34:]
        for width in (1, 2, 1):
            _, rest = take(rest, width)
        extensions, _ = take(rest, 2)
        while extensions:
            kind = extensions[:2]
            data, extensions = take(extensions[2:], 2)
            if kind == b"\0\0":
                names, _ = take(data, 2)
                if names[0] != 0:
                    return None
                name, _ = take(names[1:], 2)
                return name.decode("ascii").lower()
    except (ValueError, IndexError, UnicodeDecodeError):
        pass
    return None


def read_hello(client):
    """The first TLS record, as sent."""
    client.settimeout(HELLO_SECONDS)
    data = b""
    size = 5
    while len(data) < size:
        chunk = client.recv(size - len(data))
        if not chunk:
            raise OSError("closed before the TLS hello")
        data += chunk
        if len(data) == 5:
            size = 5 + int.from_bytes(data[3:5], "big")
    return data


def connect_public(host, port):
    """IPv4 first (many offices announce IPv6 that reaches nothing). An address of the box or its network
    is refused: the name must not become a way to an internal service."""
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    error = OSError("no public address")
    for family, _, _, _, address in sorted(addresses, key=lambda item: item[0] != socket.AF_INET):
        if not ipaddress.ip_address(address[0]).is_global:
            continue
        sock = socket.socket(family, socket.SOCK_STREAM)
        sock.settimeout(CONNECT_SECONDS)
        try:
            sock.connect(address)
            return sock
        except OSError as exc:
            sock.close()
            error = exc
    raise error


def search_connection(client):
    with client:
        try:
            hello = read_hello(client)
            if server_name(hello) != SEARCH_HOST:
                log("web search: refused a connection to another name")
                return
            upstream = connect_public(SEARCH_HOST, TLS_PORT)
        except OSError as exc:
            log("web search: %s" % type(exc).__name__)
            return
        with upstream:
            upstream.sendall(hello)
            pump(client, upstream)


# ---------------------------------------------------------------- plumbing

def pump(left, right):
    """Both directions until one side ends or nothing moves for an hour (a WebSocket sends pings)."""
    peers = {left: right, right: left}
    for sock in peers:
        sock.settimeout(IDLE_SECONDS)
    reading = set(peers)
    try:
        while reading:
            ready = select.select(list(reading), [], [], IDLE_SECONDS)[0]
            if not ready:
                return
            for sock in ready:
                data = sock.recv(BUFFER)
                if data:
                    peers[sock].sendall(data)
                else:
                    reading.discard(sock)
                    peers[sock].shutdown(socket.SHUT_WR)
    except OSError:
        pass


def accept_loop(listener, handle):
    slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def work(client):
        try:
            handle(client)
        finally:
            slots.release()
    while True:
        client, _ = listener.accept()
        if not slots.acquire(blocking=False):
            client.close()
            continue
        threading.Thread(target=work, args=(client,), daemon=True).start()


def program_connection(client):
    with client:
        try:
            inner = socket.create_connection(("127.0.0.1", PROGRAM_PORT), timeout=CONNECT_SECONDS)
        except OSError:
            return
        with inner:
            pump(client, inner)


def enter_namespace(pid):
    fd = os.open("/proc/%d/ns/net" % pid, os.O_RDONLY)
    try:
        if os.path.samestat(os.fstat(fd), os.stat("/proc/1/ns/net")):
            raise RuntimeError("the container shares the host's network")
        os.setns(fd, os.CLONE_NEWNET)
    finally:
        os.close(fd)


def drop_privileges():
    os.setgroups([])
    os.setresgid(NOBODY, NOBODY, NOBODY)
    os.setresuid(NOBODY, NOBODY, NOBODY)


def run_ingress(pid, listener):
    # The listener was opened on the host and stays there; everything opened from here on is inside.
    enter_namespace(pid)
    drop_privileges()
    accept_loop(listener, program_connection)


def run_egress(pid, gate_port, web_search):
    host = os.open("/proc/self/ns/net", os.O_RDONLY)
    enter_namespace(pid)
    ModelHandler.gate_port = gate_port
    models = ModelServer(("127.0.0.1", MODEL_PORT), ModelHandler)
    search = socket.create_server(("127.0.0.1", TLS_PORT)) if web_search else None
    os.setns(host, os.CLONE_NEWNET)
    os.close(host)
    drop_privileges()
    if search:
        threading.Thread(target=accept_loop, args=(search, search_connection), daemon=True).start()
    models.serve_forever()


def spawn(action, *args):
    pid = os.fork()
    if pid:
        return pid
    code = 1
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        action(*args)
    except BaseException as exc:
        log("relay process failed: %s: %s" % (type(exc).__name__, exc))
    os._exit(code)


def docker(*args):
    return subprocess.run(("docker",) + args, capture_output=True, text=True, timeout=60)


def container_pid(name):
    """The container's process, 0 when it does not run, None when Docker gave no answer."""
    try:
        result = docker("inspect", "-f", "{{.State.Pid}}", name)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return 0 if "no such" in result.stderr.lower() else None
    return int(result.stdout.strip() or 0)


def obsolete(kit):
    """Only a complete kit without this program counts, not the moment an update swaps the folder."""
    try:
        json.loads((kit / "KIT.json").read_text(encoding="utf-8"))
        scripts = kit / "src" / "scripts" / "spark"
        return (scripts / "spark_install.py").is_file() and not (scripts / "viveflow_relay.py").is_file()
    except (OSError, ValueError):
        return False


def stop_children(children):
    for child in children:
        try:
            os.kill(child, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for child in children:
        try:
            os.waitpid(child, 0)
        except ChildProcessError:
            pass


def supervise(args):
    kit = Path(args.kit)
    listener = socket.create_server(("127.0.0.1", args.port))
    children, current = [], 0
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        while True:
            if obsolete(kit):
                log("the installed release has no ViveFlow: stopping the container (its data stays)")
                docker("stop", "-t", "30", args.container)
                return 0
            pid = container_pid(args.container)
            if pid == 0:
                stop_children(children)
                children, current = [], 0
                docker("start", args.container)
            elif pid is not None:
                dead = [child for child in children if os.waitpid(child, os.WNOHANG)[0]]
                if pid != current or dead:
                    stop_children([child for child in children if child not in dead])
                    children = [spawn(run_ingress, pid, listener), spawn(run_egress, pid, args.gate, args.web_search)]
                    current = pid
                    log("connected to %s, web search %s" % (args.container, "on" if args.web_search else "off"))
            time.sleep(3)
    finally:
        # The container keeps running: a restarted supervisor finds it again.
        stop_children(children)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--container", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--gate", type=int, required=True)
    parser.add_argument("--kit", required=True)
    parser.add_argument("--web-search", action="store_true")
    return supervise(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
