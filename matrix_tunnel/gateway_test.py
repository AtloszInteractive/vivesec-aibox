import base64
import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gateway

FORWARD_KEY = b"forward-key-0123456789abcdef0123456789"
SERVICE_KEY = b"service-key-0123456789abcdef0123456789"
TUNNEL_KEY = b"tunnel-key-0123456789abcdef01234567890"
RELAY_KEY = b"relay-key-0123456789abcdef0123456789012"


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class GatewayTest(unittest.TestCase):
    def setUp(self):
        self.auth_calls = []
        self.adapter_calls = []
        self.rooms_calls = []
        self.adapter_status = 200
        self.rooms_answer = (404, {"ok": False})
        self.user_apps = ["main", "office"]
        self.drives = {"main": ["/storage/drives/közös/", "/storage/drives/b/"],
                       "office": ["/storage/local/anna/"]}
        test = self

        class Auth(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.auth_calls.append((dict(self.headers), body, self.path))
                keys_ok = (self.headers.get("X-Auth-Service-Key") == SERVICE_KEY.decode()
                           and self.headers.get("X-Auth-Tunnel-Key") == TUNNEL_KEY.decode())
                if not keys_ok:
                    status, answer = 401, {"ok": False}
                elif self.path.startswith("/auth/admin/"):
                    status, answer = 200, {"ok": True, "action": self.path}
                elif body["vvs_user"] == "28744CZP27222":
                    app = body.get("app", "main")
                    if app not in test.user_apps:
                        status, answer = 403, {"ok": False, "error": "tunnel_user_unknown"}
                    else:
                        status, answer = 200, {"ok": True, "token": "tok-%d" % len(test.auth_calls),
                                               "expires_at": 4102444800, "app": app, "apps": test.user_apps,
                                               "user": {"username": "anna", "drives": test.drives[app]}}
                else:
                    status, answer = 403, {"ok": False, "error": "tunnel_user_unknown"}
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        class Adapter(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                if self.path == "/api/v1/ui/rooms":
                    test.rooms_calls.append((self.server.server_address[1], dict(self.headers)))
                    status, answer = test.rooms_answer
                else:
                    test.adapter_calls.append((self.command, self.path, dict(self.headers), body))
                    status, answer = test.adapter_status, {"ok": True, "path": self.path,
                                                           "port": self.server.server_address[1]}
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Adapter", "yes")
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _reply

        self.auth = serve(Auth)
        self.adapter = serve(Adapter)
        self.office = serve(Adapter)
        for server in (self.auth, self.adapter, self.office):
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.env = {"MATRIX_TUNNEL_PORT": "0",
                    "MATRIX_ADAPTER_URL": "http://127.0.0.1:%d" % self.adapter.server_address[1],
                    "MATRIX_AUTH_URL": "http://127.0.0.1:%d" % self.auth.server_address[1],
                    "MATRIX_TUNNEL_APPS": "office=http://127.0.0.1:%d" % self.office.server_address[1]}
        for name, key in (("MATRIX_TUNNEL_FORWARD_KEY_FILE", FORWARD_KEY),
                          ("AUTH_SERVICE_KEY_FILE", SERVICE_KEY), ("AUTH_TUNNEL_KEY_FILE", TUNNEL_KEY)):
            path = os.path.join(temp.name, name.lower())
            with open(path, "wb") as handle:
                handle.write(key + b"\n")
            self.env[name] = path
        self.gateway = gateway.Gateway(gateway.Settings(self.env))
        threading.Thread(target=self.gateway.serve_forever, daemon=True).start()
        self.addCleanup(self.gateway.server_close)
        self.addCleanup(self.gateway.shutdown)
        self.base = "http://127.0.0.1:%d" % self.gateway.server_address[1]

    def call(self, path, body=None, front=True, verify="SUCCESS", user="28744CZP27222", **extra):
        request = urllib.request.Request(self.base + path, method="POST" if body is not None else "GET",
                                         data=body)
        if front:
            request.add_header(gateway.FORWARD_KEY_HEADER, FORWARD_KEY.decode())
        if verify:
            request.add_header(gateway.CLIENT_VERIFY_HEADER, verify)
        if user:
            request.add_header("VVS-User", user)
        request.add_header("VVS-Session", "s1")
        for name, value in extra.items():
            request.add_header(name.replace("_", "-"), value)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read()), dict(response.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), dict(e.headers)

    def test_only_the_front_with_a_verified_client_certificate(self):
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", front=False)[0], 403)
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", verify="FAILED:x")[0], 403)
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", verify=None)[0], 403)
        self.assertEqual((self.auth_calls, self.adapter_calls), ([], []))

    def test_the_office_tile_relay_with_its_own_key_only(self):
        relay = RELAY_KEY.decode()
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", front=False,
                                   X_Matrix_Forward_Key=relay)[0], 403)
        path = os.path.join(os.path.dirname(self.env["AUTH_TUNNEL_KEY_FILE"]), "relay")
        with open(path, "wb") as handle:
            handle.write(RELAY_KEY + b"\n")
        self.gateway.settings = gateway.Settings(dict(self.env, MATRIX_TUNNEL_RELAY_KEY_FILE=path))
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", front=False,
                                   X_Matrix_Forward_Key=relay)[0], 200)
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", front=False, verify=None,
                                   X_Matrix_Forward_Key=relay)[0], 403)
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}")[0], 200)
        # A broken relay key only turns the relay off.
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO):
            settings = gateway.Settings(dict(self.env, MATRIX_TUNNEL_RELAY_KEY_FILE="/nonexistent/key"))
        self.assertEqual((settings.relay_key, settings.forward_key), (None, FORWARD_KEY))

    def test_only_matrix_paths_are_relayed(self):
        for path in ("/api/v1/ui/query", "/api/v1/matrix/", "/api/v1/matrix/../admin/acl",
                     "/api/v1/matrix/a//b", "/api/v1/matrix/%2e%2e/x", "/api/v1/matrixquery"):
            self.assertEqual(self.call(path)[0], 404, path)
        self.assertEqual(self.adapter_calls, [])

    def test_relays_with_the_boxs_own_identity(self):
        status, body, headers = self.call(
            "/api/v1/matrix/query?x=1", b'{"query": "hi"}', Content_Type="application/json",
            VVS_Identity="forged", VVS_Drive="L3N0b3JhZ2UvZHJpdmVzL3RoZWlycy8=", X_Demo_Drive="/storage/drives/b/",
            X_Matrix_Peer="192.168.0.20")
        self.assertEqual((status, body["path"], headers.get("X-Adapter")), (200, "/api/v1/ui/query?x=1", "yes"))
        method, path, sent, data = self.adapter_calls[0]
        self.assertEqual((method, data), ("POST", b'{"query": "hi"}'))
        self.assertEqual((sent["VVS-Identity"], sent["VVS-User"]), ("tok-1", "anna"))
        self.assertEqual(base64.urlsafe_b64decode(sent["VVS-Drive"]).decode(), "/storage/drives/közös/")
        self.assertEqual(sent["X-Forwarded-For"], "192.168.0.20")
        for dropped in ("X-Demo-Drive", "X-Matrix-Forward-Key", "VVS-Session"):
            self.assertNotIn(dropped, sent)
        self.assertEqual(self.auth_calls[0][1], {"vvs_user": "28744CZP27222", "vvs_session": "s1", "owner": False})

    def test_the_owner_permission_is_passed_to_the_auth_service_only(self):
        self.assertTrue(gateway.is_owner("write, Owner"))
        for value in (None, "", "write", "owners", "read,write"):
            self.assertFalse(gateway.is_owner(value), value)
        self.call("/api/v1/matrix/files", VVS_Permissions="write,owner")
        self.assertIs(self.auth_calls[-1][1]["owner"], True)
        self.assertNotIn("VVS-Permissions", self.adapter_calls[-1][2])
        # Owner and non-owner tokens are cached apart.
        self.call("/api/v1/matrix/files")
        self.assertIs(self.auth_calls[-1][1]["owner"], False)
        self.call("/api/v1/matrix/scope", VVS_Permissions="write,owner")
        self.assertEqual(len(self.auth_calls), 2)

    def test_tokens_are_cached_until_the_adapter_refuses_one(self):
        self.call("/api/v1/matrix/files")
        self.call("/api/v1/matrix/scope")
        self.assertEqual(len(self.auth_calls), 1)
        self.assertEqual(self.call("/api/v1/matrix/end")[:2], (200, {"ok": True}))
        self.call("/api/v1/matrix/files")
        self.assertEqual(len(self.auth_calls), 2)  # the session's token was dropped
        self.adapter_status = 401
        self.call("/api/v1/matrix/files")
        self.adapter_status = 200
        self.call("/api/v1/matrix/files")
        self.assertEqual(len(self.auth_calls), 3)
        self.assertEqual(self.adapter_calls[-1][2]["VVS-Identity"], "tok-3")

    def test_an_error_answer_goes_in_the_body_for_a_page_that_asks(self):
        # AL1: the frame socket rejects an error answer without its body
        asks = "application/json, application/json;vivesec-errors=body"
        self.adapter_status = 500
        status, body, _ = self.call("/api/v1/matrix/poll", b"{}", Accept=asks)
        self.assertEqual((status, body["vivesec_http_status"], body["path"]),
                         (200, 500, "/api/v1/ui/poll"))
        self.assertEqual("application/json", self.adapter_calls[-1][2]["Accept"])
        # the adapter's 401 still drops the token
        self.adapter_status = 401
        self.assertEqual((200, 401), (lambda r: (r[0], r[1]["vivesec_http_status"]))(
            self.call("/api/v1/matrix/files", Accept=asks)))
        self.adapter_status = 200
        self.call("/api/v1/matrix/files", Accept=asks)
        self.assertEqual(len(self.auth_calls), 2)
        # the gateway's own refusal, a success and a page that does not ask stay as they are
        status, body, _ = self.call("/api/v1/matrix/query", b"{}", front=False, Accept=asks)
        self.assertEqual((status, body["vivesec_http_status"]), (200, 403))
        status, body, _ = self.call("/api/v1/matrix/files", Accept=asks)
        self.assertEqual((status, "vivesec_http_status" in body), (200, False))
        self.adapter_status = 500
        self.assertEqual(500, self.call("/api/v1/matrix/poll", b"{}")[0])

    def test_the_ask_for_errors_in_the_body_travels_in_a_json_body_too(self):
        # The real frame socket drops the Accept parameter: the page puts the ask first
        # in its JSON body; the adapter gets the body as the page meant it
        self.adapter_status = 400
        status, body, _ = self.call("/api/v1/matrix/graph/import/learn/apply",
                                    b'{"vivesec_errors":"body","name":"x"}')
        self.assertEqual((status, body["vivesec_http_status"]), (200, 400))
        self.assertEqual(b'{"name":"x"}', self.adapter_calls[-1][3])
        status, body, _ = self.call("/api/v1/matrix/poll", b'{"vivesec_errors":"body"}')
        self.assertEqual((status, body["vivesec_http_status"]), (200, 400))
        self.assertEqual(b"{}", self.adapter_calls[-1][3])
        # a body that does not ask stays byte for byte, with its real status
        plain = b'{"vivesec_errors":"bodyX","a":1}'
        self.assertEqual(400, self.call("/api/v1/matrix/poll", plain)[0])
        self.assertEqual(plain, self.adapter_calls[-1][3])
        # the gateway's own refusal of an unknown identity says why
        status, body, _ = self.call("/api/v1/matrix/query", b'{"vivesec_errors":"body"}',
                                    user="unknown")
        self.assertEqual((status, body["vivesec_http_status"]), (200, 403))
        # the admin actions read the body as the page meant it
        status, _, _ = self.call("/api/v1/matrix/auth/admin/users",
                                 b'{"vivesec_errors":"body","q":"a"}')
        self.assertEqual(200, status)
        self.assertEqual("a", self.auth_calls[-1][1]["q"])
        self.assertNotIn("vivesec_errors", self.auth_calls[-1][1])

    def test_status_goes_to_the_adapter_status(self):
        self.assertEqual(self.call("/api/v1/matrix/status", b"{}")[0], 200)
        self.assertEqual(self.adapter_calls[-1][1], "/api/v1/status")
        # The ViVeSecBox presence poll carries no user: no identity asked, none passed on.
        self.assertEqual(self.call("/api/v1/matrix/status", b"{}", user=None)[0], 200)
        self.assertNotIn("VVS-Identity", self.adapter_calls[-1][2])
        self.assertEqual(self.call("/api/v1/matrix/status", b"{}", front=False, user=None)[0], 403)

    def test_app_files_without_identity_but_only_through_the_front(self):
        self.assertEqual(self.call("/api/v1/matrix/app/manifest", user=None)[0], 404)  # no app dir
        app = tempfile.TemporaryDirectory()
        self.addCleanup(app.cleanup)
        bundle = b'{"format": 1, "script": "x"}'
        digest = hashlib.sha256(bundle).hexdigest()
        with open(os.path.join(app.name, "bundle.json"), "wb") as handle:
            handle.write(bundle)
        with open(os.path.join(app.name, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump({"format": 1, "bundle": {"sha256": digest, "bytes": len(bundle)}}, handle)
        self.gateway.settings.app_dir = app.name
        status, body, headers = self.call("/api/v1/matrix/app/manifest", user=None)
        self.assertEqual((status, body["bundle"]["sha256"], headers["Cache-Control"]), (200, digest, "no-store"))
        status, body, headers = self.call("/api/v1/matrix/app/bundle/" + digest, user=None)
        self.assertEqual((status, body["script"]), (200, "x"))
        self.assertIn("immutable", headers["Cache-Control"])
        self.assertEqual(self.call("/api/v1/matrix/app/bundle/" + "0" * 64, user=None)[0], 404)
        self.assertEqual(self.call("/api/v1/matrix/app/manifest", front=False, user=None)[0], 403)
        self.assertEqual(self.call("/api/v1/matrix/app/manifest", b"{}", user=None)[0], 405)
        self.assertEqual((self.auth_calls, self.adapter_calls), ([], []))

    def test_init_and_unknown_identities(self):
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            status, body, _ = self.call("/api/v1/matrix/init", user="unknown")
            self.assertEqual((status, body["accepted"]), (400, False))
            self.assertEqual(self.call("/api/v1/matrix/query", b"{}", user="unknown")[0], 403)
        # The administrator finds the id to map in the journal, once per refusal.
        self.assertEqual(err.getvalue().count("identity not accepted: VVS-User=unknown"), 1)
        self.assertEqual(len(self.auth_calls), 1)  # the refusal is cached
        self.assertEqual(self.call("/api/v1/matrix/init", user=None)[0], 400)
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}", user=None)[0], 401)
        self.assertEqual(self.call("/api/v1/matrix/init")[0], 200)
        self.assertEqual(self.adapter_calls[-1][1], "/api/v1/ui/init")

    def test_admin_calls_go_to_the_auth_service_as_the_vivesecbox_user(self):
        forged = json.dumps({"session": "stolen", "vvs_user": "admin-of-the-box", "client": "1.2.3.4",
                             "username": "bela"}).encode()
        status, body, _ = self.call("/api/v1/matrix/auth/admin/users/update", forged,
                                    Content_Type="application/json", X_Matrix_Peer="192.168.0.20")
        self.assertEqual((status, body["action"]), (200, "/auth/admin/users/update"))
        headers, sent, path = self.auth_calls[-1]
        self.assertEqual(sent, {"vvs_user": "28744CZP27222", "client": "192.168.0.20", "username": "bela"})
        self.assertEqual(headers["X-Auth-Tunnel-Key"], TUNNEL_KEY.decode())
        self.assertEqual(self.adapter_calls, [])
        # A change of users drops the cached tokens: the next call asks again.
        calls = len(self.auth_calls)
        self.call("/api/v1/matrix/files")
        self.assertEqual(self.auth_calls[calls][2], "/auth/tunnel/token")
        # Only the listed actions, only POST with a JSON object, only a mapped identity.
        self.assertEqual(self.call("/api/v1/matrix/auth/admin/users")[0], 405)
        for path in ("/api/v1/matrix/auth/admin/login", "/api/v1/matrix/auth/admin/users/x"):
            self.assertEqual(self.call(path, b"{}")[0], 404, path)
        self.assertEqual(self.call("/api/v1/matrix/auth/admin/users", b"[1]")[0], 400)
        self.assertEqual(self.call("/api/v1/matrix/auth/admin/users", b"x" * (70 * 1024))[0], 413)
        self.assertEqual(self.call("/api/v1/matrix/auth/admin/users", b"{}", user="unknown")[0], 403)
        self.assertEqual(self.call("/api/v1/matrix/auth/admin/users", b"{}", front=False)[0], 403)
        self.assertFalse(any(path == "/auth/tunnel/token" and body.get("vvs_user") == "admin-of-the-box"
                             for _, body, path in self.auth_calls))

    def test_another_app_through_the_tunnel(self):
        self.user_apps = ["main", "office", "graph"]  # graph is not routed by this gateway
        self.gateway.settings.labels = gateway.parse_labels("office=Iroda AI, graph=G")
        status, body, _ = self.call("/api/v1/matrix/apps")
        self.assertEqual((status, body["apps"], body["current"]), (200, ["main", "office"], "main"))
        self.assertEqual(body["labels"], {"office": "Iroda AI"})
        self.assertEqual(self.call("/api/v1/matrix/apps/office/apps")[1]["current"], "office")
        status, body, _ = self.call("/api/v1/matrix/apps/office/files?x=1")
        self.assertEqual((status, body["path"], body["port"]),
                         (200, "/api/v1/ui/files?x=1", self.office.server_address[1]))
        sent = self.adapter_calls[-1][2]
        self.assertEqual(self.auth_calls[-1][1]["app"], "office")
        self.assertEqual(sent["VVS-Identity"], "tok-%d" % len(self.auth_calls))
        self.assertEqual(base64.urlsafe_b64decode(sent["VVS-Drive"]).decode(), "/storage/local/anna/")
        self.assertEqual(self.call("/api/v1/matrix/apps/main/files")[1]["port"], self.adapter.server_address[1])
        status, body, _ = self.call("/api/v1/matrix/apps/office/status", user=None)
        self.assertEqual((status, body["path"]), (200, "/api/v1/status"))
        calls = len(self.auth_calls)
        for path in ("/api/v1/matrix/apps/graph/files", "/api/v1/matrix/apps/office",
                     "/api/v1/matrix/apps/Office/files", "/api/v1/matrix/apps/../files"):
            self.assertEqual(self.call(path)[0], 404, path)
        self.assertEqual(len(self.auth_calls), calls)
        # The app's administration acts in that app; the client cannot pick another one.
        self.call("/api/v1/matrix/apps/office/auth/admin/users", b'{"app": "main"}')
        self.assertEqual(self.auth_calls[-1][1]["app"], "office")
        self.call("/api/v1/matrix/auth/admin/users", b'{"app": "office"}')
        self.assertNotIn("app", self.auth_calls[-1][1])
        # Not a member of the app: refused before any token of it is asked for.
        self.user_apps = ["main"]
        self.gateway.identities.clear()
        calls = len(self.auth_calls)
        self.assertEqual(self.call("/api/v1/matrix/apps")[1]["apps"], ["main"])
        self.assertEqual(self.call("/api/v1/matrix/apps/office/files")[0], 403)
        self.assertFalse(any(body.get("app") == "office" for _, body, _ in self.auth_calls[calls:]))
        # Not a member of main: nothing through the Matrix tunnel, not even another app.
        self.user_apps = ["office"]
        self.gateway.identities.clear()
        self.assertEqual(self.call("/api/v1/matrix/apps/office/files")[0], 403)

    def test_another_app_opens_on_the_vivesecbox_drive_it_lists(self):
        # Y2: the paired app lists the ViVeSecBox user's drives among its rooms; the
        # drive the ViVeSecBox names is the active one, but only when it is listed.
        def b64(path):
            return base64.urlsafe_b64encode(path.encode()).decode()

        def drive_sent(path, **headers):
            self.call(path, **headers)
            return base64.urlsafe_b64decode(self.adapter_calls[-1][2]["VVS-Drive"]).decode()

        self.rooms_answer = (200, {"ok": True, "drives": ["/storage/local/anna/", "/storage/drives/x/"]})
        office = "/api/v1/matrix/apps/office/"
        self.assertEqual(drive_sent(office + "files", VVS_Drive=b64("/storage/drives/x/")), "/storage/drives/x/")
        self.assertEqual(drive_sent(office + "files", VVS_Drive=b64("/storage/drives/x/sub/")),
                         "/storage/drives/x/")
        self.assertEqual(self.call(office + "demo-config", VVS_Drive=b64("/storage/drives/x"))[1]["drive"],
                         "/storage/drives/x/")
        for other in (b64("/storage/drives/y/"), b64("/storage/drives/"), b64("/storage/drives/xy/"), "%%%"):
            self.assertEqual(drive_sent(office + "files", VVS_Drive=other), "/storage/local/anna/", other)
        # A room the UI names wins over the ViVeSecBox's drive.
        self.gateway.settings.room_choice = "header"
        self.assertEqual(drive_sent(office + "files", VVS_Drive=b64("/storage/drives/x/"),
                                    X_Demo_Drive="/storage/local/anna/"), "/storage/local/anna/")
        # The main app's rooms are its own: the ViVeSecBox's drive is not its hint.
        self.rooms_answer = (404, {"ok": False})
        self.gateway.identities.clear()
        self.assertEqual(drive_sent("/api/v1/matrix/files", VVS_Drive=b64("/storage/drives/b/")),
                         "/storage/drives/közös/")

    def test_room_choice(self):
        def config(**headers):
            return self.call("/api/v1/matrix/demo-config", **headers)[1]

        def drive_sent(path="/api/v1/matrix/files", **headers):
            self.call(path, **headers)
            return base64.urlsafe_b64decode(self.adapter_calls[-1][2]["VVS-Drive"]).decode()

        b = "/storage/drives/b/"
        # off (default): the first room, no picker, a named room is ignored.
        self.assertEqual(config(X_Demo_Drive=b), {"drive": "/storage/drives/közös/", "driveRoot": "/storage/drives",
                                                  "picker": False, "drives": ["/storage/drives/közös/"],
                                                  "room_via": "off"})
        self.assertEqual(drive_sent(X_Demo_Drive=b), "/storage/drives/közös/")
        self.gateway.settings.room_choice = "header"
        cfg = config(X_Demo_Drive="/storage/drives/b")
        self.assertEqual((cfg["drive"], cfg["picker"], cfg["room_via"]), (b, True, "header"))
        self.assertEqual(cfg["drives"], ["/storage/drives/közös/", b])
        self.assertEqual(drive_sent(X_Demo_Drive=b), b)
        self.assertEqual(drive_sent(X_Demo_Drive="/storage/drives/theirs/"), "/storage/drives/közös/")
        self.gateway.settings.room_choice = "query"
        self.assertEqual(drive_sent("/api/v1/matrix/files?a=1&matrix_room=%2Fstorage%2Fdrives%2Fb&c=%C3%A9"), b)
        self.assertEqual(self.adapter_calls[-1][1], "/api/v1/ui/files?a=1&c=%C3%A9")
        self.assertEqual(drive_sent("/api/v1/matrix/files", X_Demo_Drive=b), "/storage/drives/közös/")
        self.assertEqual(config()["room_via"], "query")
        # A paired app lists its rooms itself (local rooms, linked drives); kept briefly.
        self.rooms_answer = (200, {"ok": True, "drives": ["/storage/local/anna/", "/storage/drives/x/", 5, "rel"]})
        cfg = self.call("/api/v1/matrix/apps/office/demo-config")[1]
        self.assertEqual(cfg["drives"], ["/storage/local/anna/", "/storage/drives/x/"])
        self.assertEqual(drive_sent("/api/v1/matrix/apps/office/files?matrix_room=/storage/drives/x/"),
                         "/storage/drives/x/")
        office_calls = [c for c in self.rooms_calls if c[0] == self.office.server_address[1]]
        self.assertEqual(len(office_calls), 1)
        self.assertTrue(office_calls[0][1]["VVS-Identity"].startswith("tok-"))
        # The room list fails: no room at all (fail closed), and it is asked again.
        self.rooms_answer = (500, {"ok": False})
        self.gateway.identities.clear()
        self.assertEqual(self.call("/api/v1/matrix/apps/office/demo-config")[1]["drives"], [])
        self.call("/api/v1/matrix/apps/office/files")
        self.assertNotIn("VVS-Drive", self.adapter_calls[-1][2])
        # The handshake still loads the app: the bare prefix, which is no drive.
        self.assertEqual(drive_sent("/api/v1/matrix/apps/office/init"), "/storage/drives/")
        self.drives["main"] = []
        self.gateway.identities.clear()
        self.assertEqual(drive_sent("/api/v1/matrix/init"), "/storage/drives/")
        self.call("/api/v1/matrix/files")
        self.assertNotIn("VVS-Drive", self.adapter_calls[-1][2])

    def test_auth_service_down(self):
        self.auth.shutdown()
        self.auth.server_close()
        self.assertEqual(self.call("/api/v1/matrix/query", b"{}")[0], 503)
        self.assertEqual(self.adapter_calls, [])

    def test_settings_fail_closed(self):
        self.assertRaises(gateway.ConfigError, gateway.Settings, dict(self.env, MATRIX_TUNNEL_HOST="0.0.0.0"))
        self.assertRaises(gateway.ConfigError, gateway.Settings,
                          dict(self.env, MATRIX_ADAPTER_URL="http://10.0.0.1:8088"))
        self.assertRaises(gateway.ConfigError, gateway.Settings, dict(self.env, AUTH_TUNNEL_KEY_FILE=""))
        self.assertRaises(gateway.ConfigError, gateway.Settings,
                          dict(self.env, MATRIX_TUNNEL_FORWARD_KEY_FILE="/nonexistent/key"))
        for apps in ("office", "office=http://10.0.0.1:80", "office=https://127.0.0.1:80",
                     "main=http://127.0.0.1:80", "Office=http://127.0.0.1:80", "office=http://127.0.0.1",
                     "office=http://127.0.0.1:80/x", "a=http://127.0.0.1:1,a=http://127.0.0.1:2"):
            self.assertRaises(gateway.ConfigError, gateway.Settings, dict(self.env, MATRIX_TUNNEL_APPS=apps))
        settings = gateway.Settings(dict(self.env, MATRIX_TUNNEL_APPS=" office=http://127.0.0.1:80 , ",
                                         MATRIX_TUNNEL_ROOM_CHOICE="Header"))
        self.assertEqual((sorted(settings.adapters), settings.room_choice), (["main", "office"], "header"))
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO):
            settings = gateway.Settings(dict(self.env, MATRIX_TUNNEL_ROOM_CHOICE="always"))
        self.assertEqual(settings.room_choice, "off")


if __name__ == "__main__":
    unittest.main()
