"""ViveFlow (AI1Q's SuperAgent) through the ViVeSecBox tunnel (gateway.py, `apps/viveflow/`).

The frame of a ViVeSecBox tile carries GET and POST with a JSON body and an answer; no
cookies, no other method or header, no WebSocket. ViveFlow's pages need all of them, so
the UI runs ViveFlow's page in a frame of its own whose requests come here (src/lib/
viveflow-frame.ts), and this relay makes them on the box's loopback. All are POST:

  call      {method, path, type?, accept?, body? (base64) | parts?}
            -> bytes: one line of JSON {status, type, disposition, location}, then the body
  part      {id, seq, data (base64)}: a piece of a large body, named by `parts` later
  ws/open   {page, socket, path}      ws/send {page, socket, text | data (base64)}
  ws/close  {page, socket}            ws/bye  {page}: the page was closed
  ws/poll   {page, ack}   -> {events: [[number, socket, kind, value], ...]}, waits up to
            POLL_SECONDS; an event is sent again until a later poll acknowledges it

The caller is the account the gateway mapped the ViVeSecBox user to. The sign-in service
gives the code that opens its ViveFlow session (auth_service/viveflow.py: only with the
ViveFlow role); the session cookie stays here. Stdlib only.
"""
import base64
import binascii
import collections
import hashlib
import http.client
import json
import os
import posixpath
import re
import socket
import struct
import sys
import tempfile
import threading
import time
import urllib.parse

APP = "viveflow"
COOKIE = "superagent_token"
# As on ViveFlow's own TLS port (scripts/spark/spark_install.py SUPERAGENT_CLOSED), and the
# launch path: its code is redeemed here only.
CLOSED = re.compile(r"^/(api/integration/|api/auth/(login|oidc)|openapi\.json|docs|redoc|v1/|mcp|a2a|\.well-known/|"
                    r"api/(device|endpoints|triggers|actions|addin)(/|$)|addin/)", re.IGNORECASE)
LAUNCH = re.compile(r"^/integration/", re.IGNORECASE)
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")
PATH = re.compile(r"^/(?!/)[\x21-\x7e]{0,4095}$")
IDENT = re.compile(r"^[a-z0-9]{8,64}$")
HEADER = re.compile(r"^[\x20-\x7e]{1,512}$")
MAX_REQUEST = 4 * 1024 * 1024
MAX_UPLOAD = 256 * 1024 * 1024
MAX_UPLOADS = 4
MAX_PAGES = 8
MAX_SOCKETS = 16
MAX_WAITING_BYTES = 32 * 1024 * 1024
MAX_ANSWER_BYTES = 1024 * 1024
MAX_MESSAGE = 16 * 1024 * 1024
POLL_SECONDS = 20
# A page that stopped asking is gone (closed tab, lost channel).
PAGE_IDLE_SECONDS = 90
UPLOAD_IDLE_SECONDS = 300
CALL_TIMEOUT = 300
# An open page keeps asking after its user lost the role: the sign-in service is not asked each time.
REFUSAL_SECONDS = 30
CHUNK = 64 * 1024


class Refused(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def checked_path(path):
    """The path as the program will route it must not be a closed one."""
    if not isinstance(path, str) or not PATH.match(path):
        raise Refused(400, "bad_path")
    plain = urllib.parse.unquote(path.split("?", 1)[0].split("#", 1)[0])
    plain = "/" + posixpath.normpath(plain).lstrip("/") + ("/" if plain.endswith("/") else "")
    if CLOSED.match(plain) or LAUNCH.match(plain):
        raise Refused(404, "not_found")
    return path


def decoded(value):
    try:
        return base64.b64decode(value or "", validate=True)
    except (binascii.Error, TypeError, ValueError):
        raise Refused(400, "bad_data")


class WebSocket:
    """A client WebSocket to the program."""

    def __init__(self, host, port, path, cookie):
        self.sock = socket.create_connection((host, port), timeout=10)
        self._send_lock = threading.Lock()
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        try:
            self.sock.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                               "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: %s\r\nCookie: %s\r\n"
                               "X-Forwarded-Proto: https\r\n\r\n" % (path, host, port, key, cookie)).encode("ascii"))
            self.stream = self.sock.makefile("rb")
            status = self.stream.readline(1024).split()
            headers = http.client.parse_headers(self.stream)
            self.status = int(status[1]) if len(status) > 1 and status[1].isdigit() else 0
            accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
            if self.status == 101 and headers.get("Sec-WebSocket-Accept", "").encode() != accept:
                self.status = 0
            # The program is silent for as long as it works; TCP on loopback tells when it is gone.
            self.sock.settimeout(None)
        except BaseException:
            self.sock.close()
            raise
        if self.status != 101:
            self.sock.close()

    def send(self, opcode, payload):
        mask = os.urandom(4)
        size = len(payload)
        head = bytes([0x80 | opcode])
        if size < 126:
            head += bytes([0x80 | size])
        elif size < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", size)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", size)
        repeated = (mask * (size // 4 + 1))[:size]
        masked = (int.from_bytes(payload, "big") ^ int.from_bytes(repeated, "big")).to_bytes(size, "big")
        with self._send_lock:
            self.sock.sendall(head + mask + masked)

    def _exactly(self, size):
        data = self.stream.read(size)
        if len(data) < size:
            raise OSError("closed")
        return data

    def messages(self):
        """(kind, value) until the end: ("m", text), ("b", bytes), last ("c", [code, reason])."""
        parts, kind = [], None
        while True:
            first, second = self._exactly(2)
            opcode, size = first & 0x0F, second & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._exactly(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._exactly(8))[0]
            if second & 0x80 or size + sum(map(len, parts)) > MAX_MESSAGE:
                raise OSError("bad frame")
            payload = self._exactly(size)
            if opcode == 8:
                code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 1005
                try:
                    self.send(8, payload[:2])
                except OSError:
                    pass
                yield "c", [code, payload[2:].decode("utf-8", "replace")]
                return
            if opcode == 9:
                self.send(10, payload)
            elif opcode in (0, 1, 2):
                if opcode:
                    parts, kind = [], "m" if opcode == 1 else "b"
                if kind is None:
                    raise OSError("bad frame")
                parts.append(payload)
                if first & 0x80:
                    whole = b"".join(parts)
                    yield (kind, whole.decode("utf-8", "replace")) if kind == "m" else (kind, whole)
                    parts, kind = [], None

    def close(self):
        try:
            self.send(8, struct.pack(">H", 1000))
        except OSError:
            pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Page:
    """One open ViveFlow page: its sockets and the events it has not acknowledged."""

    def __init__(self, now):
        self.ready = threading.Condition()
        self.sockets = {}
        self.events = collections.deque()  # [number, socket, kind, value], size
        self.number = 0
        self.waiting = 0
        self.seen = now
        self.closed = False

    def add(self, ident, kind, value):
        size = len(value) if isinstance(value, str) else 64
        with self.ready:
            self.number += 1
            self.events.append(([self.number, ident, kind, value], size))
            self.waiting += size
            self.ready.notify_all()
            return self.waiting <= MAX_WAITING_BYTES

    def take(self, ack, seconds):
        with self.ready:
            while self.events and self.events[0][0][0] <= ack:
                self.waiting -= self.events.popleft()[1]
            if not self.events and not self.closed:
                self.ready.wait(seconds)
            answer, size = [], 0
            for event, length in self.events:
                if answer and size + length > MAX_ANSWER_BYTES:
                    break
                answer.append(event)
                size += length
            return answer

    def close(self):
        with self.ready:
            self.closed = True
            sockets, self.sockets = list(self.sockets.values()), {}
            self.ready.notify_all()
        for ws in sockets:
            ws.close()


class Relay:
    """`launch(vvs_user, peer)` -> (status, answer) of the sign-in service."""

    def __init__(self, url, launch, clock=time.monotonic):
        self.host, self.port = url.hostname, url.port
        self.launch = launch
        self.clock = clock
        self._lock = threading.Lock()
        self._opening = {}
        self._cookies = {}
        self._refused = {}
        self._pages = {}
        self._uploads = {}

    # -- the ViveFlow session ------------------------------------------------------
    def _cookie(self, vvs_user, peer, refused=None):
        """The session cookie of a user; `refused`: the one the program no longer takes."""
        with self._lock:
            opening = self._opening.setdefault(vvs_user, threading.Lock())
        with opening:
            held = self._cookies.get(vvs_user)
            if held and held != refused:
                return held
            self._cookies.pop(vvs_user, None)
            until, code = self._refused.get(vvs_user, (0, ""))
            if self.clock() < until:
                raise Refused(403, code)
            try:
                status, answer = self.launch(vvs_user, peer)
            except (OSError, ValueError, http.client.HTTPException) as e:
                sys.stderr.write("[tunnel] auth service unreachable: %s\n" % e)
                raise Refused(503, "viveflow_unavailable")
            if status == 403:
                self._refused[vvs_user] = (self.clock() + REFUSAL_SECONDS, answer.get("error") or "viveflow_forbidden")
            if status != 200:
                raise Refused(status if status in (403, 503) else 503, answer.get("error") or "viveflow_unavailable")
            connection = http.client.HTTPConnection(self.host, self.port, timeout=30)
            try:
                connection.request("GET", answer["path"], headers={"X-Forwarded-Proto": "https"})
                response = connection.getresponse()
                response.read()
                cookies = response.headers.get_all("Set-Cookie") or []
            except (OSError, http.client.HTTPException) as e:
                sys.stderr.write("[tunnel] ViveFlow unreachable: %s\n" % e)
                raise Refused(503, "viveflow_unavailable")
            finally:
                connection.close()
            for line in cookies:
                name, _, rest = line.partition("=")
                value = rest.split(";", 1)[0]
                if name.strip() == COOKIE and re.match(r"^[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]+$", value):
                    held = "%s=%s" % (COOKIE, value)
                    self._cookies[vvs_user] = held
                    return held
            raise Refused(503, "viveflow_unavailable")

    # -- requests ------------------------------------------------------------------
    def _request(self, body, cookie, peer, data, size):
        headers = {"Cookie": cookie, "X-Forwarded-Proto": "https", "X-Forwarded-For": peer,
                   "Accept-Encoding": "identity", "Content-Length": str(size)}
        for name, value in (("Content-Type", body.get("type")), ("Accept", body.get("accept"))):
            if isinstance(value, str) and HEADER.match(value):
                headers[name] = value
        connection = http.client.HTTPConnection(self.host, self.port, timeout=CALL_TIMEOUT)
        try:
            if hasattr(data, "seek"):
                data.seek(0)
            connection.request(body["method"], body["path"], data if size else None, headers)
            return connection, connection.getresponse()
        except (OSError, http.client.HTTPException) as e:
            connection.close()
            sys.stderr.write("[tunnel] ViveFlow unreachable: %s\n" % e)
            raise Refused(502, "viveflow_unavailable")

    def call(self, vvs_user, peer, body):
        """(connection, response, first line) of a request to the program."""
        if body.get("method") not in METHODS:
            raise Refused(405, "method_not_allowed")
        checked_path(body.get("path"))
        if body.get("parts") is not None:
            with self._lock:
                upload = self._uploads.pop((vvs_user, body["parts"] if isinstance(body["parts"], str) else ""), None)
            if upload is None:
                raise Refused(400, "upload_lost")
            data, size = upload["file"], upload["size"]
        else:
            data = decoded(body.get("body"))
            size = len(data)
        cookie = self._cookie(vvs_user, peer)
        for again in (True, False):
            connection, response = self._request(body, cookie, peer, data, size)
            location = response.getheader("Location") or ""
            signed_out = response.status == 401 or (response.status in (302, 303, 307)
                                                    and location.split("?", 1)[0] == "/login")
            if not (signed_out and again):
                break
            connection.close()
            cookie = self._cookie(vvs_user, peer, refused=cookie)
        line = json.dumps({"status": response.status, "type": response.getheader("Content-Type") or "",
                           "disposition": response.getheader("Content-Disposition") or "", "location": location},
                          separators=(",", ":"))
        return connection, response, line.encode("ascii") + b"\n"

    def part(self, vvs_user, body):
        ident, seq = body.get("id"), body.get("seq")
        if not isinstance(ident, str) or not IDENT.match(ident) or not isinstance(seq, int):
            raise Refused(400, "bad_request")
        data = decoded(body.get("data"))
        with self._lock:
            upload = self._uploads.get((vvs_user, ident))
            if upload is None:
                if seq != 0 or sum(1 for user, _ in self._uploads if user == vvs_user) >= MAX_UPLOADS:
                    raise Refused(400 if seq else 429, "upload_lost" if seq else "too_many")
                upload = self._uploads[(vvs_user, ident)] = {"file": tempfile.TemporaryFile(), "size": 0, "seq": 0}
            upload["seen"] = self.clock()
            if seq < upload["seq"]:
                return  # sent again after a lost answer
            if seq != upload["seq"] or upload["size"] + len(data) > MAX_UPLOAD:
                del self._uploads[(vvs_user, ident)]
                raise Refused(413 if seq == upload["seq"] else 400, "too_large" if seq == upload["seq"] else "upload_lost")
            upload["file"].write(data)
            upload["size"] += len(data)
            upload["seq"] += 1

    # -- WebSockets ----------------------------------------------------------------
    def _page(self, vvs_user, body, create=False):
        ident = body.get("page")
        if not isinstance(ident, str) or not IDENT.match(ident):
            raise Refused(400, "bad_request")
        with self._lock:
            page = self._pages.get((vvs_user, ident))
            if page is None and create:
                if sum(1 for user, _ in self._pages if user == vvs_user) >= MAX_PAGES:
                    raise Refused(429, "too_many")
                page = self._pages[(vvs_user, ident)] = Page(self.clock())
            if page is None:
                raise Refused(410, "page_closed")
            page.seen = self.clock()
        return page

    def _socket(self, page, body):
        ws = page.sockets.get(body.get("socket"))
        if ws is None:
            raise Refused(410, "socket_closed")
        return ws

    def open(self, vvs_user, peer, body):
        path = checked_path(body.get("path"))
        ident = body.get("socket")
        if not path.startswith("/api/") or not isinstance(ident, int):
            raise Refused(400, "bad_request")
        page = self._page(vvs_user, body, create=True)
        if len(page.sockets) >= MAX_SOCKETS or ident in page.sockets:
            raise Refused(429, "too_many")
        cookie = self._cookie(vvs_user, peer)
        for again in (True, False):
            try:
                ws = WebSocket(self.host, self.port, path, cookie)
            except (OSError, ValueError, http.client.HTTPException) as e:
                sys.stderr.write("[tunnel] ViveFlow unreachable: %s\n" % e)
                raise Refused(502, "viveflow_unavailable")
            if ws.status == 101:
                break
            if again and ws.status in (401, 403):
                # Also the answer without a session; opening a new one tells which.
                cookie = self._cookie(vvs_user, peer, refused=cookie)
                continue
            raise Refused(403, "socket_refused")
        page.sockets[ident] = ws
        page.add(ident, "o", "")
        threading.Thread(target=self._read, args=(page, ident, ws), daemon=True).start()

    @staticmethod
    def _read(page, ident, ws):
        end = [1006, ""]
        try:
            for kind, value in ws.messages():
                if kind == "c":
                    end = value
                    break
                if kind == "b":
                    value = base64.b64encode(value).decode("ascii")
                if not page.add(ident, kind, value):
                    break  # the page takes nothing any more
        except (OSError, ValueError):
            pass
        page.sockets.pop(ident, None)
        ws.close()
        page.add(ident, "c", end)

    def send(self, vvs_user, body):
        ws = self._socket(self._page(vvs_user, body), body)
        text = body.get("text")
        try:
            if isinstance(text, str):
                ws.send(1, text.encode("utf-8", "replace"))
            else:
                ws.send(2, decoded(body.get("data")))
        except OSError:
            raise Refused(410, "socket_closed")

    def poll(self, vvs_user, body, seconds=POLL_SECONDS):
        page = self._page(vvs_user, body)
        ack = body.get("ack")
        events = page.take(ack if isinstance(ack, int) else 0, seconds)
        page.seen = self.clock()
        return events

    def bye(self, vvs_user, body):
        with self._lock:
            page = self._pages.pop((vvs_user, body.get("page")), None) if isinstance(body.get("page"), str) else None
        if page:
            page.close()

    def reap(self):
        """Drop what no page asked about for a while."""
        now = self.clock()
        with self._lock:
            gone = [key for key, page in self._pages.items() if now - page.seen > PAGE_IDLE_SECONDS]
            pages = [self._pages.pop(key) for key in gone]
            for key in [key for key, upload in self._uploads.items() if now - upload["seen"] > UPLOAD_IDLE_SECONDS]:
                self._uploads.pop(key)["file"].close()
        for page in pages:
            page.close()

    # -- the HTTP side -------------------------------------------------------------
    def handle(self, handler, rest, vvs_user, peer, raw):
        """Answer `apps/viveflow/<rest>`; `raw`: the request body."""
        self.reap()
        try:
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                body = None
            if not isinstance(body, dict):
                raise Refused(400, "bad_request")
            if rest == "call":
                self._answer(handler, body, *self.call(vvs_user, peer, body))
                return
            answer = {"ok": True}
            if rest == "part":
                self.part(vvs_user, body)
            elif rest == "ws/open":
                self.open(vvs_user, peer, body)
            elif rest == "ws/send":
                self.send(vvs_user, body)
            elif rest == "ws/poll":
                answer["events"] = self.poll(vvs_user, body)
            elif rest == "ws/close":
                self._socket(self._page(vvs_user, body), body).close()
            elif rest == "ws/bye":
                self.bye(vvs_user, body)
            else:
                raise Refused(404, "not_found")
        except Refused as e:
            handler._json(e.status, {"ok": False, "error": e.code})
            return
        handler._json(200, answer)

    @staticmethod
    def _answer(handler, body, connection, response, line):
        try:
            handler.send_response(200)
            handler.send_header("Content-Type", "application/octet-stream")
            handler.send_header("Cache-Control", "no-store")
            size = response.getheader("Content-Length")
            if body["method"] == "HEAD":
                size = "0"
            if size is not None:
                handler.send_header("Content-Length", str(len(line) + int(size)))
            handler.send_header("Connection", "close")
            handler.close_connection = True
            handler.end_headers()
            handler.wfile.write(line)
            while True:
                chunk = response.read1(CHUNK)
                if not chunk:
                    break
                handler.wfile.write(chunk)
        except (OSError, http.client.HTTPException):
            pass  # the page hung up, or the program broke off: the length tells
        finally:
            connection.close()
