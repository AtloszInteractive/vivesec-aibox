"""P3 over HTTP: the two channels of a paired box. The ViVeSecBox speaks over
mutual TLS with its header identity; everyone else comes through the box's own
web front with an auth-service token and is a local user."""
import base64
import json
import os
import unittest
from unittest.mock import patch

import authlink
import company_profile
import corpus
import drivestore
import identity
import integration
import scope
import templates
from store_http_test import NOW, SECRET, StandaloneHttpCase

LOCAL = "/storage/local"
TEAM = LOCAL + "/team"
FINANCE = "/storage/drives/finance"
HR = "/storage/drives/hr"
BOARD = "/storage/drives/board"


def b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


class FakeLink:
    enabled = True

    def __init__(self):
        self.calls = []
        self.error = None
        self.accounts = {
            "vvs-17": {"username": "anna", "display_name": "Anna", "roles": ["analyst"],
                       "groups": ["team"], "drives": [TEAM + "/", BOARD + "/"]},
            "boss": {"username": "vvs-b055", "display_name": "", "roles": ["admin"],
                     "groups": [], "drives": [TEAM + "/"]},
        }
        self.admin_reply = (200, {"ok": True, "users": []})

    def account(self, vvs_user, owner=False):
        self.calls.append(("account", vvs_user, owner))
        return dict(self.accounts.get(vvs_user) or authlink.NO_ACCOUNT)

    def admin(self, action, vvs_user, body, client=""):
        self.calls.append(("admin", action, vvs_user, body))
        return self.admin_reply

    def status(self, vvs_user):
        self.calls.append(("status", vvs_user))
        return {"username": "anna" if vvs_user == "vvs-17" else None, "display_name": ""}

    def _code(self, action, vvs_user, code):
        self.calls.append((action, vvs_user, code))
        if self.error:
            raise self.error
        return {"username": "anna", "display_name": "Anna"}

    def preview(self, vvs_user, code):
        return self._code("preview", vvs_user, code)

    def confirm(self, vvs_user, code):
        return self._code("confirm", vvs_user, code)


class ChannelHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.mtls = False
        secret_file = os.path.join(self.dir.name, "secret")
        header_verifier = identity.Verifier(mode=identity.MODE_OFF, hs256_secret_file=secret_file,
                                            audience="aibox-office", app="office",
                                            clock=lambda: NOW)
        entitlements = os.path.join(self.dir.name, "entitlements.json")
        with open(entitlements, "w", encoding="utf-8") as handle:
            json.dump({"vvs-17": [HR + "/"]}, handle)
        self.link = FakeLink()
        self.local_store = drivestore.DriveStore(os.path.join(self.dir.name, "local"),
                                                 prefix=LOCAL, max_bytes=4096)
        test = self
        for target, name, value in (
                (self.service, "INTEGRATION", integration.MODE_VIVESECBOX),
                (self.service, "TWO_CHANNEL", True),
                (self.service, "IDENTITY", header_verifier),
                (self.service, "WEB_IDENTITY", identity.web_verifier(
                    header_verifier, env={}, two_channel=True)),
                (self.service, "LINK", self.link),
                (self.service, "ENTITLEMENTS", scope.Entitlements(entitlements)),
                (self.service, "HTTP_SCOPE", self.service.HTTP_SCOPE_PAIRING),
                (self.service, "STORE", self.local_store),
                (self.service, "UPLOADS", drivestore.UploadWorker(
                    self.local_store, self.scanner, "required", self.service._store_index,
                    self.service._store_unindex)),
                (corpus, "LOCAL_PREFIX", LOCAL),
                (self.service.Handler, "_is_mutual_tls", lambda handler: test.mtls)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    # -- helpers ---------------------------------------------------------------
    def web(self, user="anna", drive=TEAM, roles=("admin",), drives=(TEAM + "/",), **claims):
        base = {"sub": user, "aud": "aibox-office", "app": "office", "iat": NOW,
                "exp": NOW + 300, "roles": list(roles), "drives": list(drives)}
        base.update(claims)
        self.mtls = False
        return {"VVS-Drive": b64(drive + "/"), "VVS-User": user,
                "VVS-Identity": identity.sign_hs256({k: v for k, v in base.items()
                                                     if v is not None}, SECRET),
                "X-Forwarded-Host": "box:9443"}

    def box(self, user="vvs-17", drive=FINANCE, permissions=None):
        self.mtls = True
        headers = {"VVS-Drive": b64(drive + "/"), "VVS-User": user}
        if permissions is not None:
            headers["VVS-Permissions"] = permissions
        return headers

    def send(self, method, path, headers, body=None):
        headers = dict(headers)
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, raw, _ = self.request(method, path, data, headers)
        return status, (json.loads(raw.decode("utf-8")) if raw else None)

    def scope_of(self, headers):
        status, body = self.send("GET", "/api/v1/ui/scope", headers)
        self.assertEqual(status, 200)
        return [d["path"] for d in body["drives"]]

    # -- the web channel -------------------------------------------------------
    def test_the_web_channel_needs_a_token_of_this_app(self):
        headers = self.web()
        del headers["VVS-Identity"]
        self.assertEqual(self.send("GET", "/api/v1/ui/init", headers)[0], 401)
        self.assertEqual(self.send("GET", "/api/v1/ui/init", self.web(aud="aibox"))[0], 401)
        self.assertEqual(self.send("GET", "/api/v1/ui/init", self.web(app="main"))[0], 401)
        status, body = self.send("GET", "/api/v1/ui/init", self.web())
        self.assertEqual((status, body["user"]), (200, "local:anna"))

    def test_a_network_peer_never_reaches_the_plain_listener(self):
        with patch.object(self.service.Handler, "_peer_is_loopback", return_value=False):
            self.assertEqual(self.send("GET", "/api/v1/ui/init", self.web())[0], 403)

    def test_a_local_user_reads_its_rooms_and_the_linked_users_drives(self):
        unlinked = self.web(drives=(TEAM + "/", FINANCE + "/"))
        unlinked["VVS-Other-Drives"] = b64(BOARD + "/")
        self.assertEqual(self.scope_of(unlinked), [TEAM])
        self.assertEqual(self.send("GET", "/api/v1/ui/scope", self.web(drive=HR))[0], 403)
        linked = self.web(vvs_user="vvs-17")
        self.assertEqual(sorted(self.scope_of(linked)), [HR, TEAM])
        self.assertEqual(self.scope_of(self.web(drive=HR, vvs_user="vvs-17")), [HR, TEAM])
        self.assertEqual(self.send("GET", "/api/v1/ui/scope",
                                   self.web(drive=FINANCE, vvs_user="vvs-17"))[0], 403)
        self.assertEqual(self.link.calls, [])

    def test_locking_the_vivesecbox_user_locks_its_linked_account(self):
        self.service.LIFECYCLE.apply("suspended", "vvs-17")
        status, body = self.send("GET", "/api/v1/ui/init", self.web(vvs_user="vvs-17"))
        self.assertEqual((status, body["error"]), (403, "user access locked"))
        self.assertEqual(self.send("GET", "/api/v1/ui/init", self.web())[0], 200)

    def test_the_room_picker_lists_the_web_drives_on_the_web_channel_only(self):
        headers = self.web(vvs_user="vvs-17", drives=(TEAM + "/", FINANCE + "/"))
        del headers["VVS-Drive"]
        status, body = self.send("GET", "/api/v1/ui/rooms", headers)
        self.assertEqual((status, sorted(body["drives"]), body["vvs_user"]),
                         (200, [HR, TEAM], "vvs-17"))
        self.assertEqual(self.send("GET", "/api/v1/ui/rooms", self.box())[0], 404)

    def test_a_tunnel_caller_of_a_paired_box_gets_the_drives_its_box_confirms(self):
        # Y2: the Matrix app switcher's token names the ViVeSecBox user (amr
        # vivesecbox-tunnel); the box decides its drives, as on the tile.
        asked = []

        class Probe:
            def drives_for(self, user, fresh=False, strict=False):
                asked.append(user)
                return [FINANCE] if user == "lars" else []

        with patch.object(self.service, "DRIVE_PROBE", Probe()), \
                patch.object(self.service, "SCOPE_BOX_PROBE", True):
            tunnel = dict(vvs_user="lars", amr=["vivesecbox-tunnel"])
            headers = self.web(**tunnel)
            del headers["VVS-Drive"]
            status, body = self.send("GET", "/api/v1/ui/rooms", headers)
            self.assertEqual((status, body["drives"]), (200, [TEAM, FINANCE]))
            self.assertEqual(self.scope_of(self.web(drive=FINANCE, **tunnel)), [FINANCE, TEAM])
            self.assertEqual(self.send("GET", "/api/v1/ui/scope", self.web(drive=HR, **tunnel))[0], 403)
            # A web sign-in (no tunnel amr) and a tunnel token without its user get no probe.
            self.assertEqual(self.send("GET", "/api/v1/ui/scope",
                                       self.web(drive=FINANCE, vvs_user="lars"))[0], 403)
            self.assertEqual(self.send("GET", "/api/v1/ui/scope",
                                       self.web(drive=FINANCE, amr=["vivesecbox-tunnel"]))[0], 403)
            self.assertEqual(set(asked), {"lars"})
            asked.clear()
            with patch.object(self.service, "SCOPE_BOX_PROBE", False):
                self.assertEqual(self.send("GET", "/api/v1/ui/scope",
                                           self.web(drive=FINANCE, **tunnel))[0], 403)
            self.assertEqual(asked, [])

    # -- the mutual-TLS channel ------------------------------------------------
    def test_the_vivesecbox_names_only_its_own_users_and_drives(self):
        status, body = self.send("GET", "/api/v1/ui/init", self.box("lars"))
        self.assertEqual((status, body["user"]), (200, "lars"))
        self.assertEqual(self.send("GET", "/api/v1/ui/init", self.box("Local:anna"))[0], 403)
        self.assertEqual(self.send("GET", "/api/v1/ui/init", self.box(drive=TEAM))[0], 403)

    def test_a_linked_vivesecbox_user_also_reads_the_local_rooms(self):
        self.assertEqual(sorted(self.scope_of(self.box())), [FINANCE, HR, TEAM])
        self.assertEqual(self.link.calls, [("account", "vvs-17", False)])
        self.assertEqual(self.scope_of(self.box("lars")), [FINANCE])

    def test_a_vivesecbox_user_acts_with_its_local_account(self):
        status, body = self.send("GET", "/api/v1/ui/init", self.box(permissions="write, Owner"))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["user"], "vvs-17")
        self.assertEqual(body["identity"]["account"],
                         {"username": "anna", "display_name": "Anna", "roles": ["analyst"]})
        self.assertEqual((body["identity"]["roles"], body["identity"]["groups"]),
                         (["analyst"], ["team"]))
        self.assertEqual(self.link.calls, [("account", "vvs-17", True)])
        status, body = self.send("GET", "/api/v1/ui/init", self.box("lars"))
        self.assertEqual((status, body["identity"]["account"]), (200, None))
        # The web channel never asks: its caller is the local account itself.
        self.link.calls.clear()
        status, body = self.send("GET", "/api/v1/ui/init", self.web())
        self.assertEqual((status, body["identity"]["account"], self.link.calls), (200, None, []))

    def test_vivesecbox_surfaces_need_mutual_tls_even_on_loopback(self):
        self.mtls = False
        for method, path, body in (("POST", "/api/v1/index/get", {"path": FINANCE}),
                                   ("POST", "/api/v1/index/upsert/directory", {"path": FINANCE}),
                                   ("GET", "/api/v1/ws/fs", None)):
            status, payload = self.send(method, path, {}, body)
            self.assertEqual((status, payload["error"]),
                             (403, "endpoint available over mutual TLS only"), path)

    def test_the_sync_never_touches_a_local_room(self):
        self.mtls = True
        self.assertEqual(self.send("POST", "/api/v1/index/get", {}, {"path": TEAM}), (200, None))
        self.assertEqual(self.send("POST", "/api/v1/index/get/children", {}, {"path": LOCAL}),
                         (200, []))
        for path in ("/api/v1/index/upsert/directory", "/api/v1/index/upsert/acl",
                     "/api/v1/index/drop/tree"):
            self.assertEqual(self.send("POST", path, {}, {"path": TEAM + "/x"})[0], 400, path)
        self.assertEqual(self.mirror.get(TEAM + "/x"), None)

    # -- the store -------------------------------------------------------------
    def test_only_a_writer_account_changes_the_local_rooms(self):
        self.local_store.create_room("team")
        status, body = self.send("GET", "/api/v1/ui/store/info", self.web())
        self.assertEqual((status, body["writable"], body["rooms"]), (200, True, [TEAM]))
        for user in ("vvs-17", "lars"):
            status, body = self.send("GET", "/api/v1/ui/store/info", self.box(user))
            self.assertEqual((status, body["writable"]), (200, False), user)
            upload = dict(self.box(user), **{"X-Store-Path": TEAM + "/a.txt"})
            self.assertEqual(self.request("POST", "/api/v1/ui/store/upload", b"hello", upload)[0],
                             403, user)
        status, body = self.send("GET", "/api/v1/ui/store/info", self.box("boss"))
        self.assertEqual((status, body["writable"]), (200, True))
        upload = dict(self.box("boss"), **{"X-Store-Path": TEAM + "/b.txt"})
        self.assertEqual(self.request("POST", "/api/v1/ui/store/upload", b"hello", upload)[0], 202)
        upload = dict(self.web(), **{"X-Store-Path": TEAM + "/a.txt"})
        self.assertEqual(self.request("POST", "/api/v1/ui/store/upload", b"hello", upload)[0], 202)

    def test_a_vivesecbox_user_without_an_account_gets_no_local_rights(self):
        # The auth service cannot be asked: NO_ACCOUNT, fail closed.
        self.link.accounts = {}
        self.local_store.create_room("team")
        self.assertEqual(self.scope_of(self.box("boss")), [FINANCE])
        status, body = self.send("GET", "/api/v1/ui/store/info", self.box("boss"))
        self.assertEqual((status, body["writable"]), (200, False))
        self.assertEqual(self.send("GET", "/api/v1/ui/admin/rooms", self.box("boss"))[0], 404)

    # -- administration and linking --------------------------------------------
    def test_only_an_admin_account_administers_the_box(self):
        self.assertEqual(self.send("GET", "/api/v1/ui/admin/rooms", self.web())[0], 200)
        self.assertEqual(self.send("GET", "/api/v1/ui/admin/rooms", self.web(roles=()))[0], 403)
        self.assertEqual(self.send("GET", "/api/v1/ui/admin/rooms", self.box())[0], 403)
        self.assertEqual(self.send("GET", "/api/v1/ui/admin/rooms", self.box("lars"))[0], 404)
        self.assertEqual(self.send("GET", "/api/v1/ui/admin/rooms", self.box("boss"))[0], 200)
        status, body = self.send("POST", "/api/v1/ui/admin/acl", self.web(), {"rules": {}})
        self.assertEqual((status, body["error"]), (409, "rules_managed_by_vivesecbox"))

    def test_the_user_administration_is_relayed_for_the_channel_user_only(self):
        status, body = self.send("POST", "/api/v1/ui/auth/admin/users/update", self.box("boss"),
                                 {"username": "anna", "roles": ["analyst"], "vvs_user": "x",
                                  "app": "main", "session": "s", "client": "c", "owner": True})
        self.assertEqual((status, body), (200, {"ok": True, "users": []}))
        self.assertEqual(self.link.calls[-1], ("admin", "users/update", "boss",
                                               {"username": "anna", "roles": ["analyst"]}))
        self.link.admin_reply = (403, {"ok": False, "error": "forbidden"})
        status, body = self.send("POST", "/api/v1/ui/auth/admin/users", self.box(), {})
        self.assertEqual((status, body["error"]), (403, "forbidden"))
        calls = len(self.link.calls)
        for path, headers in (("/api/v1/ui/auth/admin/users", self.web),
                              ("/api/v1/ui/auth/admin/directory", lambda: self.box("boss")),
                              ("/api/v1/ui/auth/admin/../link/rooms", lambda: self.box("boss"))):
            self.assertEqual(self.send("POST", path, headers(), {})[0], 404, path)
        self.assertEqual(self.send("POST", "/api/v1/ui/auth/admin/users", self.box("boss"),
                                   {"x": "y" * 70000})[0], 413)
        status, _, _ = self.request("POST", "/api/v1/ui/auth/admin/users", b"[1]",
                                    dict(self.box("boss"), **{"Content-Type": "application/json"}))
        self.assertEqual(status, 400)
        self.assertEqual(self.send("POST", "/api/v1/ui/auth/admin/users",
                                   self.box("Local:anna"), {})[0], 403)
        self.assertNotIn("admin", [call[0] for call in self.link.calls[calls:]])

    def test_an_admin_account_reads_documents_of_its_request_scope_only(self):
        tpl = templates.TemplateStore(os.path.join(self.dir.name, "templates"))
        for name, value in (("TEMPLATES", tpl), ("COMPANY", company_profile.CompanyProfile(tpl))):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for path in (TEAM + "/a.txt", HR + "/b.txt", FINANCE + "/c.txt", BOARD + "/d.txt"):
            self.mirror.upsert(path, file=True, mtime=1, size=1)
        status, body = self.send("GET", "/api/v1/ui/admin/company/documents", self.box("boss"))
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(d["path"] for d in body["documents"]),
                         [FINANCE + "/c.txt", TEAM + "/a.txt"])

    def test_a_local_admin_reads_documents_of_its_own_drives_only(self):
        tpl = templates.TemplateStore(os.path.join(self.dir.name, "templates"))
        started = []

        class Reader(self.service._CompanyReader):
            def start(self, paths, user, access, actor=None):
                started.append(list(paths))
                return True
        for name, value in (("TEMPLATES", tpl), ("COMPANY", company_profile.CompanyProfile(tpl)),
                            ("COMPANY_READER", Reader())):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for path in (TEAM + "/a.txt", HR + "/b.txt", FINANCE + "/c.txt"):
            self.mirror.upsert(path, file=True, mtime=1, size=1)

        def documents(headers):
            del headers["VVS-Drive"]
            status, body = self.send("GET", "/api/v1/ui/admin/company/documents", headers)
            self.assertEqual(status, 200, body)
            return sorted(d["path"] for d in body["documents"])
        self.assertEqual(documents(self.web()), [TEAM + "/a.txt"])
        self.assertEqual(documents(self.web(vvs_user="vvs-17")), [HR + "/b.txt", TEAM + "/a.txt"])
        for headers, path in ((self.web(), HR + "/b.txt"),
                              (self.web(vvs_user="vvs-17"), FINANCE + "/c.txt")):
            status, body = self.send("POST", "/api/v1/ui/admin/company/extract", headers,
                                     {"paths": [TEAM + "/a.txt", path]})
            self.assertEqual((status, body["error"]), (404, "not-found"), path)
        self.assertEqual(started, [])
        status, _ = self.send("POST", "/api/v1/ui/admin/company/extract",
                              self.web(vvs_user="vvs-17"), {"paths": [HR + "/b.txt"]})
        self.assertEqual((status, started), (200, [[HR + "/b.txt"]]))

    def test_a_local_admin_sees_only_the_rules_of_the_local_rooms(self):
        self.write_rules({"paths": {TEAM: {"allow": ["user:local:anna"]},
                                    FINANCE + "/secret": {"allow": ["group:board"]}},
                          "clearance": {"user:vvs-17": "secret"},
                          "default_classification": "internal"})
        status, body = self.send("GET", "/api/v1/ui/admin/acl", self.web())
        self.assertEqual(status, 200, body)
        self.assertEqual(body["rules"], {"paths": {TEAM: {"allow": ["user:local:anna"]}},
                                         "default_classification": "internal"})

    def test_linking_is_relayed_for_the_channel_user_only(self):
        status, body = self.send("POST", "/api/v1/ui/link/preview", self.box(),
                                 {"code": " ABCD-1234 ", "vvs_user": "admin"})
        self.assertEqual((status, body["username"]), (200, "anna"))
        self.assertEqual(self.link.calls[-1], ("preview", "vvs-17", "ABCD-1234"))
        status, body = self.send("POST", "/api/v1/ui/link/status", self.box(), {})
        self.assertEqual((status, body["username"]), (200, "anna"))
        for code in (None, "", 7, "x" * 65):
            status, body = self.send("POST", "/api/v1/ui/link/confirm", self.box(), {"code": code})
            self.assertEqual((status, body["error"]), (400, "invalid_code"), code)
        self.link.error = authlink.LinkError(429, "too_many_attempts")
        status, body = self.send("POST", "/api/v1/ui/link/confirm", self.box(), {"code": "x"})
        self.assertEqual((status, body["error"]), (429, "too_many_attempts"))
        calls = len(self.link.calls)
        self.assertEqual(self.send("POST", "/api/v1/ui/link/confirm", self.web(),
                                   {"code": "ABCD-1234"})[0], 404)
        self.assertEqual(len(self.link.calls), calls)


if __name__ == "__main__":
    unittest.main()
