"""ViveFlow through the tunnel (viveflow.py): a stand-in program with sessions and a WebSocket."""
import base64
import hashlib
import json
import struct
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

import gateway
import gateway_test
import viveflow
from gateway_test import FORWARD_KEY, serve

PREFIX = "/api/v1/matrix/apps/viveflow/"
PAGE = "0123456789abcdef"
USER = "28744CZP27222"


def frame(opcode, payload, last=True):
    size = len(payload)
    head = bytes([(0x80 if last else 0) | opcode])
    head += bytes([size]) if size < 126 else bytes([126]) + struct.pack(">H", size) if size < 65536 \
        else bytes([127]) + struct.pack(">Q", size)
    return head + payload


def read_frame(stream):
    first, second = stream.read(2)
    size = second & 0x7F
    if size == 126:
        size = struct.unpack(">H", stream.read(2))[0]
    elif size == 127:
        size = struct.unpack(">Q", stream.read(8))[0]
    assert second & 0x80, "a client masks its frames"
    mask, data = stream.read(4), stream.read(size)
    return first & 0x0F, bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))


class ViveflowTunnelTest(unittest.TestCase):
    call = gateway_test.GatewayTest.call

    def setUp(self):
        gateway_test.GatewayTest.setUp(self)
        self.user_apps.append("viveflow")
        self.sessions, self.seen, self.launches, self.launch_answer = set(), [], [], None
        test = self

        class Program(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, status, data=b"", **headers):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.startswith("/integration/launch?code="):
                    test.sessions.add(self.path[-2:])
                    return self.reply(303, Location="/", Set_Cookie="superagent_token=s%s; HttpOnly; Path=/; Secure"
                                      % self.path[-2:])
                signed_in = (self.headers.get("Cookie") or "")[-2:] in test.sessions
                if self.headers.get("Upgrade"):
                    return self.websocket() if signed_in else self.reply(403)
                test.seen.append((self.command, self.path, dict(self.headers), body))
                if not signed_in:
                    return self.reply(307, Location="/login") if self.path == "/" else self.reply(401, b"{}")
                self.reply(200, b"\x00\xff" + body, Content_Type="application/x-test", Set_Cookie="other=1",
                           Content_Disposition="attachment; filename=\"a.docx\"")
            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = answer

            def websocket(self):
                accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"]
                                                        + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
                self.send_response(101)
                for name, value in (("Upgrade", "websocket"), ("Connection", "Upgrade"),
                                    ("Sec-WebSocket-Accept", accept.decode())):
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(frame(9, b"ping"))
                self.close_connection = True
                while True:
                    try:
                        opcode, data = read_frame(self.rfile)
                    except (ValueError, OSError):
                        return
                    test.seen.append(("ws", opcode, data))
                    if opcode == 8:
                        return
                    if data == b"end":
                        self.wfile.write(frame(8, struct.pack(">H", 4001) + b"over"))
                        return
                    if opcode in (1, 2):
                        half = len(data) // 2
                        self.wfile.write(frame(opcode, data[:half], last=False) + frame(0, data[half:]))
        self.program = serve(Program)
        self.addCleanup(self.program.server_close)
        self.addCleanup(self.program.shutdown)

        class Auth(self.auth.RequestHandlerClass):
            def do_POST(self):
                if self.path != "/auth/viveflow/launch":
                    return super().do_POST()
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.launches.append((body, self.headers.get("X-Auth-Tunnel-Key")))
                status, answer = test.launch_answer or (200, {
                    "ok": True, "path": "/integration/launch?code=abcdefghijklmnopqr%02d" % len(test.launches)})
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.auth.RequestHandlerClass = Auth
        self.env["MATRIX_VIVEFLOW_URL"] = "http://127.0.0.1:%d" % self.program.server_address[1]
        server = gateway.Gateway(gateway.Settings(self.env))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.relay = server.viveflow
        self.base = "http://127.0.0.1:%d" % server.server_address[1]

    def flow(self, rest, body, **extra):
        return self.call(PREFIX + rest, json.dumps(body).encode(), **extra)

    def request(self, body):
        """(first line, body) of a relayed request."""
        sent = urllib.request.Request(self.base + PREFIX + "call", json.dumps(body).encode(), {
            gateway.FORWARD_KEY_HEADER: FORWARD_KEY.decode(), gateway.CLIENT_VERIFY_HEADER: "SUCCESS",
            "VVS-User": USER, "VVS-Session": "s1", "Cookie": "superagent_token=forged", "Content-Type": "application/json"})
        with urllib.request.urlopen(sent, timeout=10) as response:
            self.assertIsNone(response.headers.get("Set-Cookie"))
            line, _, data = response.read().partition(b"\n")
        return json.loads(line), data

    def test_a_request_goes_as_the_mapped_user_with_a_session_kept_here(self):
        data = bytes(range(256))
        line, answer = self.request({"method": "PUT", "path": "/api/x?a=1%202", "type": "text/plain",
                                     "accept": "a/b\r\nX-Evil: 1", "body": base64.b64encode(data).decode()})
        self.assertEqual((line["status"], line["type"], line["disposition"]),
                         (200, "application/x-test", 'attachment; filename="a.docx"'))
        self.assertEqual(answer, b"\x00\xff" + data)
        method, path, headers, body = self.seen[-1]
        self.assertEqual((method, path, body, headers["Cookie"], headers["Content-Type"]),
                         ("PUT", "/api/x?a=1%202", data, "superagent_token=s01", "text/plain"))
        self.assertNotIn("X-Evil", headers)
        self.assertEqual(self.request({"method": "HEAD", "path": "/api/x"})[1], b"")
        self.assertEqual([body["vvs_user"] for body, _ in self.launches], [USER])

    def test_an_ended_session_is_opened_again_once(self):
        self.request({"method": "GET", "path": "/"})
        self.sessions.clear()
        self.assertEqual(self.request({"method": "GET", "path": "/"})[0]["status"], 200)
        self.sessions.clear()
        self.assertEqual(self.request({"method": "POST", "path": "/api/x"})[0]["status"], 200)
        self.assertEqual(len(self.launches), 3)
        self.sessions.clear()
        self.launch_answer = (403, {"ok": False, "error": "viveflow_forbidden"})
        status, answer, _ = self.flow("call", {"method": "GET", "path": "/api/x"})
        self.assertEqual((status, answer["error"]), (403, "viveflow_forbidden"))
        # The page asks on; the sign-in service is asked again after a while only.
        self.launch_answer = None
        self.assertEqual(self.flow("call", {"method": "GET", "path": "/api/x"})[0], 403)
        self.assertEqual(len(self.launches), 4)
        self.relay._refused[USER] = (0, "")
        self.assertEqual(self.request({"method": "GET", "path": "/api/x"})[0]["status"], 200)

    def test_only_an_account_with_the_role_and_only_known_calls(self):
        self.assertEqual(self.call("/api/v1/matrix/apps")[1]["apps"], ["main", "office", "viveflow"])
        self.assertEqual(self.flow("call", {"method": "GET", "path": "/api/x"}, user="11111AAA22222")[0], 403)
        self.assertEqual(self.flow("call", {"method": "GET", "path": "/api/x"}, front=False)[0], 403)
        for rest in ("init", "status", "end", "query", "ws/other"):
            self.assertEqual(self.flow(rest, {})[0], 404, rest)
        self.assertEqual(self.call(PREFIX + "call")[0], 405)
        self.user_apps.remove("viveflow")
        self.assertEqual(self.flow("call", {"method": "GET", "path": "/api/x"}, VVS_Permissions="owner")[0], 403)
        self.assertEqual((self.launches, self.seen), ([], []))

    def test_closed_and_odd_paths(self):
        for path in ("/api/integration/users", "/api//integration/users", "/api/%69ntegration/users", "/api/x/../integration/users",
                     "/API/integration/users", "/integration/launch?code=1", "/api/auth/login", "/v1/models", "/mcp"):
            self.assertEqual(self.flow("call", {"method": "GET", "path": path})[0], 404, path)
        for path in ("//other.host/x", "http://other.host/", "/a b", "/a\r\nX: 1", "", None, 5):
            self.assertEqual(self.flow("call", {"method": "GET", "path": path})[0], 400, path)
        self.assertEqual(self.flow("call", {"method": "TRACE", "path": "/"})[0], 405)
        self.assertEqual(self.seen, [])

    def test_a_large_body_comes_in_parts(self):
        pieces = [b"a" * 1000, b"b" * 1000, b"c"]
        for seq, piece in enumerate(pieces):
            for _ in range(2):  # the answer was lost: the same part again
                self.assertEqual(self.flow("part", {"id": PAGE, "seq": seq, "data": base64.b64encode(piece).decode()})[0], 200)
        self.assertEqual(self.request({"method": "POST", "path": "/api/up", "parts": PAGE})[1], b"\x00\xff" + b"".join(pieces))
        self.assertEqual(self.flow("call", {"method": "POST", "path": "/api/up", "parts": PAGE})[1]["error"], "upload_lost")
        self.assertEqual(self.flow("part", {"id": PAGE, "seq": 3, "data": ""})[1]["error"], "upload_lost")

    def poll(self, ack=0):
        status, answer, _ = self.flow("ws/poll", {"page": PAGE, "ack": ack})
        self.assertEqual(status, 200)
        return answer["events"]

    def wait_events(self, count, ack=0):
        events, until = [], time.time() + 10
        while len(events) < count and time.time() < until:
            events += self.poll(events[-1][0] if events else ack)
        return events

    def test_a_websocket_over_polls(self):
        self.assertEqual(self.flow("ws/open", {"page": PAGE, "socket": 1, "path": "/api/notifications/ws"})[0], 200)
        big = "é" * 40000
        self.assertEqual(self.flow("ws/send", {"page": PAGE, "socket": 1, "text": big})[0], 200)
        self.assertEqual(self.flow("ws/send", {"page": PAGE, "socket": 1, "data": base64.b64encode(b"\x00\x01").decode()})[0], 200)
        events = self.wait_events(3)
        self.assertEqual([event[1:] for event in events],
                         [[1, "o", ""], [1, "m", big], [1, "b", base64.b64encode(b"\x00\x01").decode()]])
        # Not acknowledged: sent again; acknowledged: gone.
        self.assertEqual([event[0] for event in self.poll(events[0][0])], [2, 3])
        self.flow("ws/send", {"page": PAGE, "socket": 1, "text": "end"})
        self.assertEqual(self.wait_events(1, events[-1][0])[0][1:], [1, "c", [4001, "over"]])
        self.assertIn(("ws", 10, b"ping"), self.seen)
        self.assertEqual(self.flow("ws/send", {"page": PAGE, "socket": 1, "text": "x"})[0], 410)

    def test_another_user_or_page_reaches_no_socket_and_an_idle_page_ends(self):
        self.flow("ws/open", {"page": PAGE, "socket": 1, "path": "/api/notifications/ws"})
        self.assertEqual(self.flow("ws/poll", {"page": "f" * 16, "ack": 0})[0], 410)
        with self.assertRaises(viveflow.Refused):
            self.relay.poll("11111AAA22222", {"page": PAGE, "ack": 0})
        for path in ("/static/x", "/api/integration/ws", "/v1/ws"):
            self.assertIn(self.flow("ws/open", {"page": PAGE, "socket": 2, "path": path})[0], (400, 404))
        page = self.relay._pages[(USER, PAGE)]
        page.seen -= viveflow.PAGE_IDLE_SECONDS + 1
        self.relay.reap()
        self.assertEqual((self.relay._pages, page.closed), ({}, True))
        until = time.time() + 5
        while ("ws", 8, b"\x03\xe8") not in self.seen and time.time() < until:
            time.sleep(0.02)
        self.assertIn(("ws", 8, b"\x03\xe8"), self.seen)

    def test_without_the_setting_there_is_no_viveflow(self):
        plain = gateway.Gateway(gateway.Settings(dict(self.env, MATRIX_VIVEFLOW_URL="")))
        threading.Thread(target=plain.serve_forever, daemon=True).start()
        self.addCleanup(plain.server_close)
        self.addCleanup(plain.shutdown)
        self.base = "http://127.0.0.1:%d" % plain.server_address[1]
        self.assertEqual(self.flow("call", {"method": "GET", "path": "/"})[0], 404)
        self.assertEqual(self.call("/api/v1/matrix/apps")[1]["apps"], ["main", "office"])
        with self.assertRaises(gateway.ConfigError):
            gateway.Settings(dict(self.env, MATRIX_VIVEFLOW_URL="http://192.168.0.161:8089"))
