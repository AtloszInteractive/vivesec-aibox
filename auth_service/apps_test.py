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
        overrides.setdefault("link_codes", True)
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
        # The edit form sends the name and the groups unchanged with a room edit: no account change.
        anna = self.auth.store.get_user("anna")
        self.auth.update_user(actor, "anna", display_name=anna["display_name"], groups=anna["groups"],
                              drives=[OFFICE_DRIVE], app="office")
        self.auth.update_user(actor, "anna", groups=[g.upper() for g in anna["groups"]],
                              app="office")
        self.assertRefused("account_level", 403, self.auth.update_user, actor, "anna",
                           groups=["bv-orszagos"], app="office")
        # The list tells the page beforehand where the administrator is missing.
        listed = {u["username"]: u["account_admin_missing"]
                  for u in self.auth.list_users("office", actor)}
        self.assertEqual((listed["anna"], listed["otto"]), (["main"], []))
        self.assertRefused("user_not_found", 404, self.auth.update_user, actor, "admin",
                           roles=["viewer"], app="office")
        # An office-only account is all the office's; its groups are kept in lower case.
        self.assertEqual(self.auth.update_user(actor, "otto", groups=["BV-FEFO", "bv-fefo"],
                                               app="office")["groups"], ["bv-fefo"])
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


class TunnelAppTest(AppsTestCase):
    """P4: the app switcher in the tunnel asks for a token of another app."""

    def test_a_tunnel_token_is_for_one_app_its_user_belongs_to(self):
        self.office_user("anna")
        self.create("bela", roles=["analyst"])
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna", OTHER_VVS: "bela"})
        main = self.auth.issue_tunnel_token(VVS_USER, "s1")
        self.assertEqual((main["app"], main["apps"]), ("main", ["main", "office"]))
        self.assertEqual(self.verifier(config.DEFAULT_AUDIENCE).verify_token(main["token"])["app"], "main")
        office = self.auth.issue_tunnel_token(VVS_USER, "s1", app="office")
        office_audience = self.auth.settings.app_audience("office")
        claims = self.verifier(office_audience).verify_token(office["token"])
        self.assertEqual((claims["app"], claims["drives"], claims["amr"]),
                         ("office", [OFFICE_DRIVE], ["vivesecbox-tunnel"]))
        self.assertNotIn("vvs_user", claims)
        with self.assertRaises(identity.IdentityError):
            self.verifier(config.DEFAULT_AUDIENCE).verify_token(office["token"])
        self.assertEqual(self.auth.issue_tunnel_token(OTHER_VVS)["apps"], ["main"])
        self.assertRefused("tunnel_user_unknown", 403, self.auth.issue_tunnel_token, OTHER_VVS, app="office")
        self.assertRefused("unknown_app", 400, self.auth.issue_tunnel_token, VVS_USER, app="other")

    def test_only_the_users_own_link_puts_the_vivesecbox_user_into_the_token(self):
        self.office_user("anna")
        session = self.sign_in()[0]["session"]
        self.auth.link_confirm(VVS_USER, self.auth.link_start(session, "office")["code"], "office")
        verifier = self.verifier(self.auth.settings.app_audience("office"))
        token = self.auth.issue_tunnel_token(VVS_USER, app="office")["token"]
        self.assertEqual(verifier.verify_token(token)["vvs_user"], VVS_USER)
        # Another identity an administrator mapped to the same user is not the linked one.
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna", OTHER_VVS: "anna"})
        token = self.auth.issue_tunnel_token(OTHER_VVS, app="office")["token"]
        self.assertNotIn("vvs_user", verifier.verify_token(token))
        self.assertNotIn("vvs_user", self.verifier(config.DEFAULT_AUDIENCE).verify_token(
            self.auth.issue_tunnel_token(VVS_USER)["token"]))

    def test_a_paired_box_tunnel_names_its_vivesecbox_user_to_the_paired_app(self):
        # Y2: the tunnel front checks the paired ViVeSecBox, so its user reaches its drives
        # in the paired app without a link; main and an unpaired box stay as they were.
        self.office_user("anna")
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna", OTHER_VVS: "anna"})
        verifier = self.verifier(self.auth.settings.app_audience("office"))
        self.assertNotIn("vvs_user", verifier.verify_token(
            self.auth.issue_tunnel_token(OTHER_VVS, app="office")["token"]))
        self.auth.settings.tunnel_paired_box = True
        self.assertEqual(verifier.verify_token(
            self.auth.issue_tunnel_token(OTHER_VVS, app="office")["token"])["vvs_user"], OTHER_VVS)
        self.assertNotIn("vvs_user", self.verifier(config.DEFAULT_AUDIENCE).verify_token(
            self.auth.issue_tunnel_token(OTHER_VVS)["token"]))

    def test_only_main_creates_tunnel_users_or_makes_the_owner_an_administrator(self):
        self.auth.settings = config.Settings(data_dir=self.dir, apps=["office"], paired_apps=["office"],
                                             tunnel_autocreate="analyst", tunnel_owner_admin=True)
        self.assertRefused("tunnel_user_unknown", 403, self.auth.issue_tunnel_token, VVS_USER,
                           owner=True, app="office")
        self.assertEqual(self.map(), {})
        name = self.auth.issue_tunnel_token(VVS_USER, owner=True)["user"]["username"]
        self.assertEqual(self.auth.tunnel_admin_actor(VVS_USER), name)
        self.auth.grant_user("cli", name, ["analyst"], app="office")
        office = self.auth.issue_tunnel_token(VVS_USER, owner=True, app="office")
        self.assertEqual(office["user"]["roles"], ["analyst"])
        self.assertRefused("forbidden", 403, self.auth.tunnel_admin_actor, VVS_USER, app="office")

    def test_tunnel_administration_is_per_app(self):
        self.create("olga", ADMIN_PW, roles=["analyst"])
        self.auth.grant_user("cli", "olga", ["admin"], app="office")
        self.office_user("anna")
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "olga"})
        self.assertRefused("forbidden", 403, self.auth.tunnel_admin_actor, VVS_USER)
        self.assertEqual(self.auth.tunnel_admin_actor(VVS_USER, app="office"), "olga")
        route = service.ROUTES["/auth/admin/users"]
        listed = route(self.auth, {"vvs_user": VVS_USER, "app": "office"}, "10.0.0.1", tunnel=True)
        self.assertEqual([u["username"] for u in listed["users"]], ["anna", "olga"])
        with self.assertRaises(auth.AuthError) as caught:
            route(self.auth, {"vvs_user": VVS_USER}, "10.0.0.1", tunnel=True)
        self.assertEqual(caught.exception.code, "forbidden")
        with self.assertRaises(auth.AuthError) as caught:
            service.ROUTES["/auth/admin/directory"](self.auth, {"vvs_user": VVS_USER, "app": "office"},
                                                    "10.0.0.1", tunnel=True)
        self.assertEqual(caught.exception.code, "forbidden")

    def test_me_lists_the_apps_of_the_account(self):
        self.office_user("anna")
        session = self.sign_in()[0]["session"]
        self.assertEqual(self.auth.me(session)["apps"], ["main", "office"])
        self.auth.revoke_user("cli", "anna", app="main")
        self.assertEqual(self.auth.me(session, "office")["apps"], ["office"])

    def test_the_admin_view_names_the_vivesecbox_users_mapped_to_an_account(self):
        """R-A3: the administrator sees which ViVeSecBox users sign in as whom."""
        self.office_user("anna")
        self.office_user("bela")
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna", OTHER_VVS: "anna"})
        users = {u["username"]: u for u in self.auth.list_users("office")}
        self.assertEqual(users["anna"]["vvs_users"], sorted([VVS_USER, OTHER_VVS]))
        self.assertEqual(users["bela"]["vvs_users"], [])
        updated = self.auth.update_user("cli", "bela", roles=["leader"], app="office")
        self.assertEqual(updated["vvs_users"], [])
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "bela"})
        self.assertEqual({u["username"]: u["vvs_users"] for u in self.auth.list_users("office")},
                         {"anna": [], "bela": [VVS_USER]})


class AccountTest(AppsTestCase):
    """The ViVeSecBox user of the paired app's mTLS channel gets the account
    the tunnel signs it in as (like the Matrix AI), without a link code."""

    def configure(self, **values):
        values.setdefault("apps", ["office"])
        values.setdefault("paired_apps", ["office"])
        self.auth.settings = config.Settings(data_dir=self.dir, **values)

    def granted(self, app):
        return [e["username"] for e in self.auth.list_events(100, app=app)
                if e["event"] in ("user_granted", "tunnel_user_created")]

    def test_the_vivesecbox_user_gets_one_account_for_the_office_and_the_matrix(self):
        self.configure(tunnel_autocreate="analyst", tunnel_default_drives=["/storage/drives/kozos/"])
        account = self.auth.link_account(VVS_USER, "office")
        name = tunnel.auto_username(VVS_USER)
        self.assertEqual((account["username"], account["roles"], account["drives"]), (name, ["analyst"], []))
        self.assertEqual(self.map(), {VVS_USER: name})
        self.assertEqual(self.auth.link_account(VVS_USER, "office")["username"], name)
        self.assertEqual(self.granted("office"), [name])
        # The Matrix tunnel signs the same account in, which joins main with the default rooms.
        main = self.auth.issue_tunnel_token(VVS_USER)
        self.assertEqual((main["user"]["username"], main["apps"]), (name, ["main", "office"]))
        self.assertEqual(self.auth.store.get_user(name)["drives"], ["/storage/drives/kozos/"])
        self.assertIsNone(self.auth.store.link_of(vvs_user=VVS_USER))
        # An administrator's revoke stays; suspending ends the rights of the account.
        self.auth.revoke_user("cli", name, app="office")
        for _ in range(2):
            self.assertEqual(self.auth.link_account(VVS_USER, "office"),
                             {"username": None, "roles": [], "groups": [], "drives": []})
        self.auth.grant_user("cli", name, ["viewer"], app="office")
        self.assertEqual(self.auth.link_account(VVS_USER, "office")["roles"], ["viewer"])
        self.auth.update_user("cli", name, status="suspended", app="office", root=True)
        self.assertIsNone(self.auth.link_account(VVS_USER, "office")["username"])
        self.assertRefused("not_paired", 404, self.auth.link_account, VVS_USER, "main")
        self.assertRefused("invalid_vvs_user", 400, self.auth.link_account, "../x", "office")

    def test_an_account_the_administrator_mapped_keeps_its_own_rights(self):
        self.configure(tunnel_autocreate="analyst")
        self.office_user("anna", roles=("viewer",))
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna"})
        account = self.auth.link_account(VVS_USER, "office")
        self.assertEqual((account["username"], account["roles"], account["drives"]),
                         ("anna", ["viewer"], [OFFICE_DRIVE]))
        self.auth.revoke_user("cli", "anna", app="office")
        self.assertIsNone(self.auth.link_account(VVS_USER, "office")["username"])
        self.assertEqual(self.granted("office"), ["anna"])  # the administrator's grant only

    def test_without_autocreate_only_the_owner_gets_an_account_and_administers_the_office(self):
        self.configure(tunnel_owner_admin=True)
        self.assertIsNone(self.auth.link_account(OTHER_VVS, "office")["username"])
        self.assertEqual(self.map(), {})
        account = self.auth.link_account(VVS_USER, "office", owner=True)
        self.assertEqual(account["roles"], ["admin", "analyst"])
        name = account["username"]
        self.assertEqual(self.auth.tunnel_admin_actor(VVS_USER, app="office"), name)
        self.assertEqual(self.auth.store.user_grants(name), {"office": ["admin", "analyst"]})
        # The owner in the Matrix tunnel: main joins it, with the admin role there too.
        self.auth.issue_tunnel_token(VVS_USER, owner=True)
        self.assertEqual(self.auth.store.user_grants(name)["main"], ["admin", "analyst"])
        self.assertRefused("invalid_owner", 400, self.auth.link_account, VVS_USER, "office", owner="yes")
        # Without AUTH_TUNNEL_OWNER_ADMIN the owner flag counts for nothing.
        self.configure()
        self.assertIsNone(self.auth.link_account(OTHER_VVS, "office", owner=True)["username"])

    def test_the_owner_administers_only_the_app_it_comes_through(self):
        self.configure(tunnel_owner_admin=True)
        self.office_user("anna")
        tunnel.write_map(self.auth.settings.tunnel_users_file, {VVS_USER: "anna"})
        self.assertEqual(self.auth.link_account(VVS_USER, "office", owner=True)["roles"], ["admin", "analyst"])
        self.assertEqual(self.auth.store.get_user("anna")["roles"], ["analyst"])

    def test_automatic_users_made_before_the_markers_join_the_office_but_stay_revoked(self):
        self.configure(tunnel_autocreate="analyst")
        name = self.auth.issue_tunnel_token(VVS_USER)["user"]["username"]
        other = self.auth.issue_tunnel_token(OTHER_VVS)["user"]["username"]
        self.auth.grant_user("cli", other, ["analyst"], app="office")
        self.auth.revoke_user("cli", other, app="office")
        self.auth.store.revoke_grant(name, "main")
        # An older service build kept no markers.
        connection = sqlite3.connect(self.auth.settings.db_path)
        with connection:
            connection.execute("DELETE FROM auto_grants")
            connection.execute("DELETE FROM meta WHERE key = 'auto_grants'")
        connection.close()
        self.auth.store.close()
        self.auth.store = store_module.Store(self.auth.settings.db_path)
        self.addCleanup(self.auth.store.close)
        self.assertEqual(self.auth.link_account(VVS_USER, "office")["username"], name)
        self.assertIsNone(self.auth.link_account(OTHER_VVS, "office")["username"])
        self.assertRefused("tunnel_user_unknown", 403, self.auth.issue_tunnel_token, VVS_USER)

    def test_a_deleted_automatic_user_stays_deleted(self):
        self.configure(tunnel_autocreate="analyst")
        name = self.auth.link_account(VVS_USER, "office")["username"]
        self.auth.delete_user("cli", name, app="office", root=True)
        self.assertIsNone(self.auth.link_account(VVS_USER, "office")["username"])
        self.assertIsNone(self.auth.store.get_user(name))

    def test_an_app_the_administrator_decided_is_never_joined_again(self):
        self.configure(tunnel_autocreate="analyst")
        name = self.auth.issue_tunnel_token(VVS_USER)["user"]["username"]
        self.auth.grant_user("cli", name, ["viewer"], app="office")
        self.auth.revoke_user("cli", name, app="office")
        self.assertIsNone(self.auth.link_account(VVS_USER, "office")["username"])
        # The other way round: an office account an administrator took out of main.
        other = self.auth.link_account(OTHER_VVS, "office")["username"]
        self.auth.grant_user("cli", other, ["analyst"], app="main")
        self.auth.revoke_user("cli", other, app="main")
        self.assertRefused("tunnel_user_unknown", 403, self.auth.issue_tunnel_token, OTHER_VVS)

    def test_the_link_codes_are_off_by_default(self):
        self.configure(tunnel_autocreate="analyst")
        self.office_user("anna")
        session = self.sign_in()[0]["session"]
        for function, args in ((self.auth.link_start, (session, "office")),
                               (self.auth.link_preview, (VVS_USER, "AAAA-AAAA", "office")),
                               (self.auth.link_confirm, (VVS_USER, "AAAA-AAAA", "office"))):
            self.assertRefused("link_codes_off", 403, function, *args)
        self.auth.link_remove(session, "office")
        self.assertFalse(config.Settings.from_env({}).link_codes)
        self.assertTrue(config.Settings.from_env({"AUTH_LINK_CODES": "on"}).link_codes)
        self.assertFalse(config.Settings.from_env({"AUTH_LINK_CODES": "yes"}, warn=lambda m: None).link_codes)

    def test_a_code_link_replaces_the_automatic_account_and_gives_it_back(self):
        self.configure(tunnel_autocreate="analyst", link_codes=True)
        name = self.auth.link_account(VVS_USER, "office")["username"]
        self.office_user("anna")
        session = self.sign_in()[0]["session"]
        code = self.auth.link_start(session, "office")["code"]
        self.assertEqual(self.auth.link_preview(VVS_USER, code, "office")["username"], "anna")
        self.auth.link_confirm(VVS_USER, code, "office")
        self.assertEqual(self.map(), {VVS_USER: "anna"})
        self.assertEqual(self.auth.link_account(VVS_USER, "office")["username"], "anna")
        self.auth.link_remove(session, "office")
        self.assertEqual(self.map(), {})
        self.assertEqual(self.auth.link_account(VVS_USER, "office")["username"], name)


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

    def test_the_principal_of_a_local_account_for_a_scheduled_run(self):
        self.office_user("anna")
        self.office_user("bela", main=False)
        session = self.sign_in()[0]["session"]
        code = self.auth.link_start(session, "office")["code"]
        self.auth.link_confirm(VVS_USER, code, "office")
        base = self.serve(LINK_KEY)
        link = {service.LINK_KEY_HEADER: LINK_KEY.decode()}
        body = {"username": "Anna", "app": "office"}
        for headers in ({}, {service.LINK_KEY_HEADER: "wrong"},
                        {service.KEY_HEADER: SERVICE_KEY.decode()}):
            self.assertEqual(self.call(base, "/auth/link/principal", body, headers)[0], 401)
        status, answer = self.call(base, "/auth/link/principal", body, link)
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["username"], answer["state"], answer["roles"], answer["drives"],
                          answer["vvs_user"]),
                         ("anna", "active", ["analyst"], [OFFICE_DRIVE], VVS_USER))
        self.assertEqual(self.call(base, "/auth/link/principal", dict(body, username="bela"),
                                   link)[1]["vvs_user"], None)
        status, answer = self.call(base, "/auth/link/principal", dict(body, username="nobody"), link)
        self.assertEqual((status, answer["error"]), (404, "user_not_found"))
        self.assertEqual(self.call(base, "/auth/link/principal", dict(body, app="main"),
                                   link)[1]["error"], "not_paired")
        self.assertEqual(self.call(base, "/auth/link/principal", dict(body, username=""),
                                   link)[0], 400)
        # A suspended account: its state, never its rights.
        self.auth.update_user("cli", "anna", status="suspended", root=True)
        answer = self.call(base, "/auth/link/principal", body, link)[1]
        self.assertEqual((answer["state"], answer["roles"], answer["drives"], answer["vvs_user"]),
                         ("suspended", [], [], None))
        # An account that left the app.
        self.auth.revoke_user("cli", "bela", app="office")
        answer = self.call(base, "/auth/link/principal", dict(body, username="bela"), link)[1]
        self.assertEqual((answer["state"], answer["drives"]), ("revoked", []))
        base = self.serve(None)
        self.assertEqual(self.call(base, "/auth/link/principal", body, link)[0], 404)

    def test_the_principal_key_asks_only_the_principal_of_its_own_apps(self):
        self.auth.settings = config.Settings(data_dir=self.dir, apps=["office"], paired_apps=["office"],
                                             principal_apps=["main"])
        self.create("cecil", roles=["analyst"], drives=["/storage/drives/cases/"])
        principal_key = b"principal-key-0123456789abcdef0123456"
        server = service.AuthServer(("127.0.0.1", 0), self.auth, SERVICE_KEY, link_key=LINK_KEY,
                                    principal_key=principal_key)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:%d" % server.server_address[1]
        key = {service.LINK_KEY_HEADER: principal_key.decode()}
        status, answer = self.call(base, "/auth/link/principal", {"username": "cecil", "app": "main"}, key)
        self.assertEqual((status, answer["state"], answer["drives"]),
                         (200, "active", ["/storage/drives/cases/"]))
        # Not an app of AUTH_PRINCIPAL_APPS, and not a key of the other link calls.
        self.assertEqual(self.call(base, "/auth/link/principal", {"username": "cecil", "app": "office"},
                                   key)[1]["error"], "not_principal_app")
        self.assertEqual(self.call(base, "/auth/link/account", {"vvs_user": VVS_USER, "app": "office"},
                                   key)[0], 401)
        # The link key still asks the paired app only.
        self.assertEqual(self.call(base, "/auth/link/principal", {"username": "cecil", "app": "main"},
                                   {service.LINK_KEY_HEADER: LINK_KEY.decode()})[1]["error"], "not_paired")
        self.auth.update_user("cli", "cecil", status="suspended", root=True)
        answer = self.call(base, "/auth/link/principal", {"username": "cecil", "app": "main"}, key)[1]
        self.assertEqual((answer["state"], answer["drives"]), ("suspended", []))

    def test_principal_apps_come_from_the_environment(self):
        warnings = []
        settings = config.Settings.from_env({"AUTH_APPS": "office", "AUTH_PRINCIPAL_APPS": "main,nope",
                                             "AUTH_PRINCIPAL_KEY_FILE": "/x/principal.key"},
                                            warnings.append)
        self.assertEqual((settings.principal_apps, settings.principal_key_file), (["main"], "/x/principal.key"))
        self.assertEqual(len(warnings), 1)

    def test_the_paired_adapter_administers_the_office_for_the_owner_with_the_link_key(self):
        self.auth.settings = config.Settings(data_dir=self.dir, apps=["office"], paired_apps=["office"],
                                             tunnel_owner_admin=True)
        self.office_user("anna")
        base = self.serve(LINK_KEY)
        link = {service.LINK_KEY_HEADER: LINK_KEY.decode()}
        status, answer = self.call(base, "/auth/link/account",
                                   {"vvs_user": VVS_USER, "app": "office", "owner": True}, link)
        self.assertEqual((status, answer["roles"]), (200, ["admin", "analyst"]))
        body = {"vvs_user": VVS_USER, "app": "office"}
        status, answer = self.call(base, "/auth/admin/users", body, link)
        self.assertEqual((status, [u["username"] for u in answer["users"]]),
                         (200, ["anna", tunnel.auto_username(VVS_USER)]))
        self.assertEqual(self.call(base, "/auth/admin/users", dict(body, app="main"), link)[1]["error"],
                         "not_paired")
        self.assertEqual(self.call(base, "/auth/admin/directory", body, link)[1]["error"], "forbidden")
        self.assertEqual(self.call(base, "/auth/admin/users", dict(body, vvs_user=OTHER_VVS), link)[1]["error"],
                         "tunnel_user_unknown")
        self.assertEqual(self.call(base, "/auth/admin/users", body, {service.LINK_KEY_HEADER: "wrong"})[0], 401)
        # With the service key the body's vvs_user is never read.
        self.assertEqual(self.call(base, "/auth/admin/users", body,
                                   dict(link, **{service.KEY_HEADER: SERVICE_KEY.decode()}))[1]["error"],
                         "session_invalid")
        base = self.serve(None)
        self.assertEqual(self.call(base, "/auth/admin/users", body, link)[0], 404)
