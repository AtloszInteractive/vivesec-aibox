"""ViveFlow sign-in: who may open it, and its accounts following the box's (viveflow.py)."""
import json
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import auth
import config
import directory
import service
import store as store_module
import tunnel
import viveflow
from auth_test import KEY, USER_PW, AuthTestCase

INTEGRATION_KEY = b"integration-key-0123456789abcdef01234567"
SERVICE_KEY = b"service-key-0123456789abcdef0123456789"
TUNNEL_KEY = b"tunnel-key-0123456789abcdef0123456789a"
VVS_USER = "28744CZP27222"


class FakeViveFlow(ThreadingHTTPServer):
    """The integration API as the program (1.3.20) answers it; a role change alone does not end a
    session, a disabled account's sessions end."""
    daemon_threads = True

    def __init__(self):
        self.users = {"viveflow-breakglass": {"role": "admin", "display_name": None, "disabled": False,
                                              "source": "local", "breakglass": True}}
        self.sessions = {}
        self.limit = 100
        super().__init__(("127.0.0.1", 0), FakeHandler)


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_call(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        users, sessions = self.server.users, self.server.sessions
        if self.headers.get("Authorization") != "Bearer " + INTEGRATION_KEY.decode():
            return self.reply(401, {"detail": "key"})
        if self.path == "/api/integration/users":
            return self.reply(200, {"users": [dict(row, username=name) for name, row in users.items()]})
        if self.path == "/api/integration/launch":
            if users.get(body["username"], {"disabled": True})["disabled"]:
                return self.reply(403, {"detail": "disabled"})
            code = secrets.token_urlsafe(24)
            sessions.setdefault(body["username"], []).append(code)
            return self.reply(200, {"code": code, "path": "/integration/launch?code=" + code, "expires_in": 60})
        if self.path == "/api/integration/logout":
            if body["username"] not in users:
                return self.reply(404, {"detail": "unknown"})
            sessions.pop(body["username"], None)
            return self.reply(200, {"ok": True})
        name = urllib.parse.unquote(self.path.rsplit("/", 1)[1])
        if self.command == "DELETE":
            users[name]["disabled"] = True
            sessions.pop(name, None)
            return self.reply(200, {"disabled": True})
        if name not in users and len(users) > self.server.limit:
            return self.reply(403, {"detail": "licence"})
        users[name] = {"role": body["role"], "display_name": body.get("display_name"),
                       "disabled": body["disabled"], "source": "integration"}
        self.reply(200, {"created": True})

    do_GET = do_POST = do_PUT = do_DELETE = handle_call


class ViveflowTestCase(AuthTestCase):
    def setUp(self):
        self.program = FakeViveFlow()
        threading.Thread(target=self.program.serve_forever, daemon=True).start()
        self.addCleanup(self.program.server_close)
        self.addCleanup(self.program.shutdown)
        super().setUp()

    def make(self, **overrides):
        settings = config.Settings(data_dir=self.dir, apps=["office"], viveflow_port=8444,
                                   viveflow_url="http://127.0.0.1:%d" % self.program.server_address[1], **overrides)
        store = store_module.Store(settings.db_path)
        self.addCleanup(store.close)
        return auth.Authenticator(store, settings, KEY, clock=self.clock, viveflow_key=INTEGRATION_KEY)

    def sync(self):
        self.auth.viveflow.reconcile()

    def active(self):
        return {name: row["role"] for name, row in self.program.users.items()
                if row["source"] == "integration" and not row["disabled"]}


class AccessTest(ViveflowTestCase):
    def test_only_the_role_opens_it(self):
        self.create("root1", roles=["admin"])
        self.create(roles=["analyst", "admin"])
        session = self.sign_in()[0]["session"]
        self.assertNotIn("viveflow", self.auth.me(session)["apps"])
        self.assertRefused("viveflow_forbidden", 403, self.auth.viveflow_launch, session)
        self.sync()
        self.assertEqual(self.active(), {})
        self.auth.update_user("cli", "anna", display_name="Kiss Anna", roles=["analyst", "viveflow"], root=True)
        self.assertEqual(self.auth.me(session)["apps"], ["main", "viveflow"])
        opened = self.auth.viveflow_launch(session)
        self.assertEqual((opened["port"], opened["username"]), (8444, "anna"))
        self.assertRegex(opened["path"], viveflow.LAUNCH_PATH)
        self.assertEqual(self.program.users["anna"]["display_name"], "Kiss Anna")

    def test_the_role_counts_in_any_app_and_names_the_administrator(self):
        self.create(roles=["analyst"])
        self.auth.grant_user("cli", "anna", ["viveflow-admin"], [], app="office")
        self.sync()
        self.assertEqual(self.active(), {"anna": "admin"})

    def test_a_password_to_change_comes_first(self):
        self.create(roles=["viveflow"], temporary=True)
        session = self.sign_in()[0]["session"]
        self.assertRefused("password_change_required", 403, self.auth.viveflow_launch, session)

    def test_the_licence_limit_and_a_stopped_program_have_their_own_answer(self):
        self.create(roles=["viveflow"])
        session = self.sign_in()[0]["session"]
        self.program.limit = 0
        self.assertRefused("viveflow_license", 403, self.auth.viveflow_launch, session)
        self.auth.viveflow.client.url = urllib.parse.urlsplit("http://127.0.0.1:1")
        self.assertRefused("viveflow_unavailable", 503, self.auth.viveflow_launch, session)
        self.assertRaises(viveflow.Unavailable, self.sync)

    def test_a_vivesecbox_user_opens_it_as_the_mapped_account(self):
        self.create(roles=["viveflow"])
        self.assertRefused("tunnel_user_unknown", 403, self.auth.viveflow_tunnel_launch, VVS_USER)
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna"})
        self.assertEqual(self.auth.viveflow_tunnel_launch(VVS_USER)["username"], "anna")
        self.assertIn("viveflow", self.auth.issue_tunnel_token(VVS_USER)["apps"])
        self.auth.update_user("cli", "anna", status="suspended", root=True)
        self.assertRefused("tunnel_user_unknown", 403, self.auth.viveflow_tunnel_launch, VVS_USER)


class AccountsFollowTest(ViveflowTestCase):
    def test_losing_the_role_suspension_and_deletion_disable_the_account(self):
        changes = {"anna": lambda: self.auth.update_user("cli", "anna", roles=["analyst"]),
                   "bela": lambda: self.auth.update_user("cli", "bela", status="suspended", root=True),
                   "cili": lambda: self.auth.delete_user("cli", "cili", root=True),
                   "dora": lambda: self.auth.revoke_user("cli", "dora")}
        self.create("root1", roles=["admin", "viveflow"])
        for name in changes:
            self.create(name, roles=["viveflow"])
            self.auth.viveflow_launch(self.sign_in(name)[0]["session"])
        self.assertEqual(sorted(self.program.sessions), sorted(changes))
        for change in changes.values():
            self.auth.viveflow._wake.clear()
            change()
            self.assertTrue(self.auth.viveflow._wake.is_set())
        self.sync()
        self.assertEqual(self.active(), {"root1": "user"})
        self.assertEqual(self.program.sessions, {})
        self.assertFalse(self.program.users["viveflow-breakglass"]["disabled"])
        self.auth.update_user("cli", "bela", status="active", root=True)
        self.sync()
        self.assertEqual(self.active(), {"root1": "user", "bela": "user"})

    def test_a_changed_role_ends_the_running_session(self):
        self.create(roles=["viveflow-admin"])
        self.auth.viveflow_launch(self.sign_in()[0]["session"])
        self.sync()
        self.assertIn("anna", self.program.sessions)
        self.auth.update_user("cli", "anna", roles=["viveflow"])
        self.sync()
        self.assertEqual((self.active(), self.program.sessions), ({"anna": "user"}, {}))

    def test_a_new_account_of_an_old_name_does_not_get_its_files(self):
        self.create("root1", roles=["admin"])
        self.create(roles=["viveflow"])
        self.sync()
        self.auth.delete_user("cli", "anna", root=True)
        self.clock.advance(60)
        self.create(roles=["viveflow"])
        self.sync()
        self.assertEqual(self.active(), {"anna-2": "user"})
        self.assertTrue(self.program.users["anna"]["disabled"])
        # The next account whose own name is taken that way, a short and a reserved name.
        for name, expected in (("anna-2", "anna-2-2"), ("ab", "ab-1"), ("viveflow-breakglass", "viveflow-breakglass-2")):
            self.create(name, roles=["viveflow"])
            self.assertEqual(self.auth.viveflow._name(self.auth.store.get_user(name)), expected)

    def test_signing_out_of_the_last_session_ends_viveflow(self):
        self.create(roles=["viveflow"])
        first = self.sign_in()[0]["session"]
        self.clock.advance(30)
        second = self.sign_in()[0]["session"]
        self.auth.viveflow_launch(first)
        self.auth.logout(first)
        self.sync()
        self.assertIn("anna", self.program.sessions)
        # The program does not answer now: the end is kept, also over a restart of this service.
        self.auth.logout(second)
        self.auth = self.make()
        self.sync()
        self.assertEqual(self.program.sessions, {})
        self.assertEqual(self.active(), {"anna": "user"})

    def test_a_reset_password_ends_the_sessions(self):
        self.create(roles=["viveflow"])
        self.sync()
        for reset in (lambda: self.auth.reset_password("cli", "anna", "Masik-jelszava-2026", root=True),
                      lambda: self.auth.reset_totp("cli", "anna", root=True)):
            self.program.sessions["anna"] = ["x"]
            reset()
            self.sync()
            self.assertEqual(self.program.sessions, {})

    def test_a_directory_account_stays_only_while_the_directory_lets_it_in(self):
        self.auth.store.insert_user("ldapos", self.clock(), source="ldap", must_change_password=False,
                                    directory_synced_at=self.clock(), roles=["viveflow"])
        self.sync()
        self.assertEqual(self.active(), {})  # nobody opened it
        user = self.auth.store.get_user("ldapos")
        self.auth.viveflow.launch(user)
        self.sync()
        self.assertEqual(self.active(), {"ldapos": "user"})
        self.clock.advance(self.auth.settings.ldap_refresh_seconds + 1)

        class Gone:
            state = "ready"

            def lookup(self, name):
                raise directory.Refused("disabled")
        self.auth.directory = Gone()
        self.sync()
        self.assertEqual((self.active(), self.program.sessions), ({}, {}))


class ServiceRouteTest(ViveflowTestCase):
    def serve(self, authenticator, tunnel_key=TUNNEL_KEY):
        server = service.AuthServer(("127.0.0.1", 0), authenticator, SERVICE_KEY, tunnel_key)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(path, body, **headers):
            request = urllib.request.Request("http://127.0.0.1:%d%s" % (server.server_address[1], path),
                                             json.dumps(body).encode(), {name.replace("_", "-"): value
                                                                         for name, value in headers.items()})
            for _ in range(5):
                try:
                    with urllib.request.urlopen(request, timeout=10) as response:
                        return response.status, json.loads(response.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
                except OSError:
                    pass  # Windows: a refusal before the body was read may reset the connection
            raise AssertionError("no answer")
        return call

    def test_the_tunnel_user_counts_only_with_the_tunnel_key(self):
        self.create(roles=["viveflow", "admin"])
        session = self.sign_in()[0]["session"]
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna"})
        call = self.serve(self.auth)
        service_key = {"X_Auth_Service_Key": SERVICE_KEY.decode()}
        self.assertEqual(call(service.VIVEFLOW_PATH, {"session": session})[0], 401)
        self.assertEqual(call(service.VIVEFLOW_PATH, {"session": session}, **service_key)[0], 200)
        self.assertEqual(call(service.VIVEFLOW_PATH, {"vvs_user": VVS_USER}, **service_key)[0], 401)
        self.assertEqual(call(service.VIVEFLOW_PATH, {"vvs_user": VVS_USER}, X_Auth_Tunnel_Key="x" * 40,
                              **service_key)[0], 401)
        status, answer = call(service.VIVEFLOW_PATH, {"vvs_user": VVS_USER},
                              X_Auth_Tunnel_Key=TUNNEL_KEY.decode(), **service_key)
        self.assertEqual((status, answer["username"]), (200, "anna"))
        self.assertEqual(call("/auth/admin/users", {"session": session}, **service_key)[1]["extra_roles"],
                         ["viveflow", "viveflow-admin"])

    def test_without_viveflow_nothing_shows(self):
        plain = AuthTestCase.make(self)
        self.auth = plain
        self.create(roles=["viveflow", "admin"])
        session = self.sign_in()[0]["session"]
        call = self.serve(plain)
        service_key = {"X_Auth_Service_Key": SERVICE_KEY.decode()}
        self.assertEqual(call(service.VIVEFLOW_PATH, {"session": session}, **service_key)[0], 404)
        self.assertEqual(plain.me(session)["apps"], ["main"])
        self.assertNotIn("extra_roles", call("/auth/admin/users", {"session": session}, **service_key)[1])


class ConfigTest(AuthTestCase):
    def test_only_a_loopback_url_with_a_key_turns_it_on(self):
        def url(**env):
            warnings = []
            settings = config.Settings.from_env(dict({"AUTH_VIVEFLOW_KEY_FILE": "/k"}, **env), warnings.append)
            return settings.viveflow_url, len(warnings)
        self.assertEqual(url(), ("", 0))
        self.assertEqual(url(AUTH_VIVEFLOW_URL="http://127.0.0.1:8089"), ("http://127.0.0.1:8089", 0))
        for bad in ({"AUTH_VIVEFLOW_URL": "http://192.168.0.161:8089"}, {"AUTH_VIVEFLOW_URL": "https://127.0.0.1:8444"},
                    {"AUTH_VIVEFLOW_URL": "http://127.0.0.1:8089", "AUTH_VIVEFLOW_KEY_FILE": ""},
                    {"AUTH_VIVEFLOW_URL": "http://127.0.0.1:8089", "AUTH_APPS": "viveflow"}):
            self.assertEqual(url(**bad), ("", 1), bad)
