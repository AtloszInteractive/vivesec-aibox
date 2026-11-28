"""P3: apps of the box (main = Matrix AI, office = Office AI) and the
ViVeSecBox link of the paired app."""
import json
import os
import sqlite3
import sys
import threading
import urllib.error
import urllib.request

import auth
import config
import service
import store as store_module
import tunnel
from auth_test import ADMIN_PW, KEY, USER_PW, AuthTestCase

ADAPTER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "adapter")
sys.path.append(os.path.abspath(ADAPTER_DIR))
import identity  # noqa: E402  the adapter's verifier: the real contract

VVS_USER = "28744CZP27222"
OTHER_VVS = "11111AAA22222"
SERVICE_KEY = b"service-key-0123456789abcdef0123456789"
LINK_KEY = b"link-key-0123456789abcdef0123456789abcd"
OFFICE_DRIVE = "/storage/local/anna/"


class AppsTestCase(AuthTestCase):
    def make(self, **overrides):
        overrides.setdefault("apps", ["office"])
        overrides.setdefault("paired_apps", ["office"])
        return super().make(**overrides)

    def verifier(self, audience):
        key_file = os.path.join(self.dir, "identity.key")
        with open(key_file, "wb") as handle:
            handle.write(KEY + b"\n")
        return identity.Verifier(mode=identity.MODE_REQUIRE, algorithms=("HS256",),
                                 hs256_secret_file=key_file, issuer=config.DEFAULT_ISSUER,
                                 audience=audience, clock=self.clock)

    def office_user(self, name="anna", roles=("analyst",), main=True):
        if main:
            self.create(name, roles=list(roles))
            return self.auth.grant_user("cli", name, list(roles), [OFFICE_DRIVE], app="office")
        return self.create(name, roles=list(roles), drives=[OFFICE_DRIVE], app="office")

    def map(self):
        return tunnel.TunnelMap(self.auth.settings.tunnel_users_file, auth.normalize_username).mapping()


class MigrationTest(AppsTestCase):
    def test_a_version_2_database_moves_its_rights_into_the_main_app_once(self):
        path = os.path.join(self.dir, "old.sqlite3")
        connection = sqlite3.connect(path)
        connection.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('schema', '2');"
            "CREATE TABLE users (username TEXT PRIMARY KEY, display_name TEXT NOT NULL DEFAULT '',"
            " source TEXT NOT NULL DEFAULT 'local', password_hash TEXT, roles TEXT NOT NULL DEFAULT '[]',"
            " user_groups TEXT NOT NULL DEFAULT '[]', drives TEXT NOT NULL DEFAULT '[]',"
            " status TEXT NOT NULL DEFAULT 'active', must_change_password INTEGER NOT NULL DEFAULT 0,"
            " totp_secret TEXT, totp_last_step INTEGER, failed_count INTEGER NOT NULL DEFAULT 0,"
            " locked_until REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL, updated_at REAL NOT NULL,"
            " password_changed_at REAL, last_login_at REAL, directory_dn TEXT, directory_synced_at REAL);"
            "INSERT INTO users (username, roles, drives, created_at, updated_at)"
            " VALUES ('admin', '[\"admin\"]', '[]', 1, 1), ('anna', '[\"analyst\"]', '[\"/storage/drives/a/\"]', 1, 1);")
        connection.close()
        store = store_module.Store(path)
        try:
            anna = store.get_user("anna")
            self.assertEqual((anna["roles"], anna["drives"], anna["member"]),
                             (["analyst"], ["/storage/drives/a/"], True))
            self.assertEqual(store.user_grants("admin"), {"main": ["admin"]})
            self.assertFalse(store.get_user("anna", "office")["member"])
            self.assertTrue(store.revoke_grant("anna", "main", keep_admin=True))
        finally:
            store.close()
        store = store_module.Store(path)
        try:
            # The revoke stays: the copy runs once.
            self.assertEqual(store.user_grants("anna"), {})
            self.assertEqual([u["username"] for u in store.list_users()], ["admin"])
        finally:
            store.close()


class AppAccessTest(AppsTestCase):
    def test_a_token_is_for_one_app_and_only_for_its_members(self):
        self.create("anna", roles=["analyst"], drives=["/storage/drives/a/"])
        session = self.sign_in()[0]["session"]
        self.assertFalse(self.auth.me(session, "office")["member"])
        self.assertRefused("app_forbidden", 403, self.auth.issue_token, session, "office")
        self.assertRefused("unknown_app", 400, self.auth.issue_token, session, "other")
        self.auth.grant_user("cli", "anna", ["viewer"], [OFFICE_DRIVE], app="office")
        office = self.auth.issue_token(session, "office")["token"]
        main = self.auth.issue_token(session)["token"]
        office_audience = self.auth.settings.app_audience("office")
        self.assertNotEqual(office_audience, config.DEFAULT_AUDIENCE)
        claims = self.verifier(office_audience).verify_token(office)
        self.assertEqual((claims["app"], claims["roles"], claims["drives"]),
                         ("office", ["viewer"], [OFFICE_DRIVE]))
        self.assertEqual(self.verifier(config.DEFAULT_AUDIENCE).verify_token(main)["drives"],
                         ["/storage/drives/a/"])
        for token, audience in ((office, config.DEFAULT_AUDIENCE), (main, office_audience)):
            with self.assertRaises(identity.IdentityError):
                self.verifier(audience).verify_token(token)
        self.auth.revoke_user("cli", "anna", app="main")
        self.assertRefused("app_forbidden", 403, self.auth.issue_token, session)
        self.auth.issue_token(session, "office")
        # Losing the last app ends the sessions.
        self.auth.revoke_user("cli", "anna", app="office")
        self.assertRefused("session_invalid", 401, self.auth.me, session, "office")

    def test_an_office_administrator_manages_only_the_office(self):
        self.create("admin", ADMIN_PW, roles=["admin"])
        self.create("olga", ADMIN_PW, roles=["admin"], app="office")
        self.office_user("anna")
        self.office_user("otto", main=False)
        olga = self.sign_in("olga", ADMIN_PW)[0]["session"]
        self.assertRefused("forbidden", 403, self.auth.admin_actor, olga)
        actor = self.auth.admin_actor(olga, "office")
        self.assertEqual([u["username"] for u in self.auth.list_users("office")], ["anna", "olga", "otto"])
        self.assertEqual([u["username"] for u in self.auth.list_users()], ["admin", "anna"])
        # The office rights of a Matrix user are the office's.
        self.assertEqual(self.auth.update_user(actor, "anna", roles=["viewer"], app="office")["roles"],
                         ["viewer"])
        self.assertEqual(self.auth.store.get_user("anna")["roles"], ["analyst"])
        # The account is the Matrix's too: an office administrator cannot change it.
        for function, args, kwargs in ((self.auth.update_user, (actor, "anna"), {"status": "suspended"}),
                                       (self.auth.reset_totp, (actor, "anna"), {}),
                                       (self.auth.reset_password, (actor, "anna", USER_PW + "x"), {}),
                                       (self.auth.unlock, (actor, "anna"), {}),
                                       (self.auth.delete_user, (actor, "anna"), {})):
            self.assertRefused("account_level", 403, function, *args, app="office", **kwargs)
        self.assertRefused("user_not_found", 404, self.auth.update_user, actor, "admin",
                           roles=["viewer"], app="office")
        # An office-only account is all the office's.
        self.auth.update_user(actor, "otto", status="suspended", app="office")
        self.auth.delete_user(actor, "otto", app="office")
        self.assertIsNone(self.auth.store.get_user("otto"))
        self.assertRefused("last_admin", 409, self.auth.revoke_user, actor, "olga", app="office")

    def test_each_app_sees_its_own_events(self):
        self.office_user("anna")
        self.office_user("otto", main=False)
        self.assertRefused("invalid_credentials", 401, self.auth.login, "ghost", "Ghost-jelszo-2026x", "1.2.3.4")
        self.assertRefused("invalid_credentials", 401, self.auth.login, "otto", "Wrong-jelszo-2026x", "1.2.3.4")
        main = [(e["event"], e["username"]) for e in self.auth.list_events(100)]
        office = [(e["event"], e["username"]) for e in self.auth.list_events(100, app="office")]
        self.assertIn(("user_granted", "anna"), office)
        self.assertNotIn(("user_granted", "anna"), main)
        self.assertIn(("user_created", "otto"), office)
        self.assertNotIn(("user_created", "otto"), main)
        self.assertIn(("login_failed", "otto"), office)
        self.assertNotIn(("login_failed", "otto"), main)
        self.assertIn(("login_failed", ""), main)


class DirectoryRoutesTest(AppsTestCase):
    def test_only_the_main_administrator_reaches_the_directory(self):
        self.create("olga", ADMIN_PW, roles=["admin"], app="office")
        olga = self.sign_in("olga", ADMIN_PW)[0]["session"]
        for path in ("/auth/admin/directory", "/auth/admin/directory/map", "/auth/admin/directory/check"):
            with self.assertRaises(auth.AuthError) as caught:
                service.ROUTES[path](self.auth, {"session": olga, "app": "office"}, "10.0.0.1")
            self.assertEqual(caught.exception.code, "forbidden")


class LinkTest(AppsTestCase):
    def setUp(self):
        super().setUp()
        self.office_user("anna")
        self.session = self.sign_in()[0]["session"]

    def code(self, session=None):
        return self.auth.link_start(session or self.session, "office")["code"]

    def test_the_user_makes_a_code_and_the_vivesecbox_user_approves_it(self):
        code = self.code()
        self.assertRegex(code, r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
        preview = self.auth.link_preview(VVS_USER, code.lower().replace("-", " "), "office")
        self.assertEqual(preview["username"], "anna")
        self.assertEqual(self.map(), {})
        self.assertEqual(self.auth.link_rooms(VVS_USER, "office"), {"username": None, "drives": []})
        self.assertEqual(self.auth.link_confirm(VVS_USER, code, "office")["username"], "anna")
        self.assertEqual(self.map(), {VVS_USER: "anna"})
        self.assertEqual(self.auth.me(self.session, "office")["vvs_link"], VVS_USER)
        token = self.auth.issue_token(self.session, "office")["token"]
        claims = self.verifier(self.auth.settings.app_audience("office")).verify_token(token)
        self.assertEqual(claims["vvs_user"], VVS_USER)
        self.assertNotIn("vvs_user", self.verifier(config.DEFAULT_AUDIENCE).verify_token(
            self.auth.issue_token(self.session)["token"]))
        self.assertEqual(self.auth.link_rooms(VVS_USER, "office")["drives"], [OFFICE_DRIVE])
        # A code works once.
        self.assertRefused("invalid_code", 403, self.auth.link_confirm, OTHER_VVS, code, "office")
        self.assertRefused("already_linked", 409, self.auth.link_start, self.session, "office")
        self.auth.link_remove(self.session, "office")
        self.assertEqual(self.map(), {})
        self.assertIsNone(self.auth.me(self.session, "office")["vvs_link"])

    def test_a_link_needs_a_paired_app_and_an_unlinked_identity(self):
        self.assertRefused("not_paired", 404, self.auth.link_start, self.session, "main")
        self.office_user("bela")
        bela = self.sign_in("bela")[0]["session"]
        self.auth.link_confirm(VVS_USER, self.code(), "office")
        self.assertRefused("already_linked", 409, self.auth.link_preview, VVS_USER, self.code(bela), "office")
        # A mapping an administrator made stays: linking to its user keeps it.
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna", OTHER_VVS: "bela"})
        self.auth.link_confirm(OTHER_VVS, self.code(bela), "office")
        self.auth.link_remove(bela, "office")
        self.assertEqual(self.map(), {VVS_USER: "anna", OTHER_VVS: "bela"})

    def test_wrong_codes_are_throttled(self):
        for _ in range(auth.LINK_MAX_FAILURES):
            self.assertRefused("invalid_code", 403, self.auth.link_preview, VVS_USER, "AAAA-AAAA", "office")
        self.assertRefused("too_many_attempts", 429, self.auth.link_preview, VVS_USER, self.code(), "office")
        self.auth.link_preview(OTHER_VVS, self.code(), "office")
        self.clock.advance(auth.LINK_WINDOW_SECONDS + 1)
        code = self.code()
        self.clock.advance(self.auth.settings.link_code_seconds)
        self.assertRefused("invalid_code", 403, self.auth.link_preview, VVS_USER, code, "office")

    def test_resets_and_administrators_end_the_link_but_never_make_one(self):
        self.create("admin", ADMIN_PW, roles=["admin"])
        self.auth.grant_user("cli", "admin", ["admin"], app="office")
        resets = {"bela": lambda: self.auth.reset_totp("admin", "bela", app="office"),
                  "cecil": lambda: self.auth.reset_password("admin", "cecil", "Uj-jelszo-2026-c", app="office"),
                  "dora": lambda: self.auth.unlink_user("admin", "dora", app="office"),
                  "emil": lambda: self.auth.revoke_user("admin", "emil", app="office")}
        for name, reset in resets.items():
            self.office_user(name)
            self.auth.link_confirm(VVS_USER, self.code(self.sign_in(name)[0]["session"]), "office")
            reset()
            self.assertEqual(self.map(), {}, name)
            self.assertIsNone(self.auth.store.link_of(username=name), name)
        self.assertRefused("not_linked", 404, self.auth.unlink_user, "admin", "anna", app="office")
        # No route lets an administrator make a link.
        self.assertEqual([path for path in service.ROUTES if "link" in path and "admin" in path],
                         ["/auth/admin/users/unlink"])

    def test_deleting_the_user_removes_its_link(self):
        self.auth.link_confirm(VVS_USER, self.code(), "office")
        self.auth.delete_user("cli", "anna", app="office", root=True)
        self.assertEqual(self.map(), {})
        self.assertIsNone(self.auth.store.link_of(vvs_user=VVS_USER))


class LinkServiceTest(AppsTestCase):
    def serve(self, link_key):
        server = service.AuthServer(("127.0.0.1", 0), self.auth, SERVICE_KEY, link_key=link_key)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d" % server.server_address[1]

    def call(self, base, path, body, headers):
        request = urllib.request.Request(base + path, json.dumps(body).encode("utf-8"),
                                         dict(headers, **{"Content-Type": "application/json"}))
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_the_link_calls_take_only_the_link_key(self):
        self.office_user("anna")
        session = self.sign_in()[0]["session"]
        base = self.serve(LINK_KEY)
        status, answer = self.call(base, "/auth/link/start", {"session": session, "app": "office"},
                                   {service.KEY_HEADER: SERVICE_KEY.decode()})
        code = answer["code"]
        body = {"vvs_user": VVS_USER, "code": code, "app": "office"}
        for headers in ({service.KEY_HEADER: SERVICE_KEY.decode()}, {service.LINK_KEY_HEADER: "wrong"}, {}):
            self.assertEqual(self.call(base, "/auth/link/confirm", body, headers)[0], 401)
        status, answer = self.call(base, "/auth/link/confirm", body, {service.LINK_KEY_HEADER: LINK_KEY.decode()})
        self.assertEqual((status, answer["username"]), (200, "anna"))
        # The link key opens nothing else.
        self.assertEqual(self.call(base, "/auth/token", {"session": session},
                                   {service.LINK_KEY_HEADER: LINK_KEY.decode()})[0], 401)
        base = self.serve(None)
        self.assertEqual(self.call(base, "/auth/link/rooms", body, {service.LINK_KEY_HEADER: "x"})[0], 404)
