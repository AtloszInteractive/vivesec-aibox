"""P3: the adapter's half of the link flow, against a fake auth service."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import authlink

KEY = "link-key-0123456789"


class FakeAuth(BaseHTTPRequestHandler):
    calls = []
    replies = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeAuth.calls.append((self.path, self.headers.get(authlink.LINK_KEY_HEADER), body))
        status, payload = FakeAuth.replies.get(self.path, (404, {"ok": False, "error": "x"}))
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args):
        pass


class AuthLinkTest(unittest.TestCase):
    def setUp(self):
        FakeAuth.calls, FakeAuth.replies = [], {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAuth)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.key_file = os.path.join(temp.name, "link.key")
        with open(self.key_file, "w", encoding="ascii") as handle:
            handle.write(KEY + "\n")
        self.link = authlink.AuthLink.from_env({
            "ADAPTER_AUTH_URL": "http://127.0.0.1:%d" % self.server.server_port,
            "ADAPTER_LINK_KEY_FILE": self.key_file, "ADAPTER_IDENTITY_APP": "office"})

    def test_only_a_loopback_http_origin_is_accepted(self):
        warnings = []
        self.assertEqual(authlink.parse_url("http://127.0.0.1:7480/", warnings.append),
                         "http://127.0.0.1:7480")
        for raw in ("https://127.0.0.1:7480", "http://10.0.0.5:7480", "http://127.0.0.1:7480/auth",
                    "http://u:p@127.0.0.1:7480", "http://127.0.0.1:7480?x=1", "http://127.0.0.1:x"):
            self.assertIsNone(authlink.parse_url(raw, warnings.append), raw)
        self.assertEqual(len(warnings), 6)
        self.assertFalse(authlink.AuthLink.from_env(
            {"ADAPTER_AUTH_URL": "http://127.0.0.1:7480"}, warnings.append).enabled)

    def test_preview_and_confirm_send_the_channel_user_with_the_key(self):
        account = {"ok": True, "username": "anna", "display_name": "Anna", "secret": "x"}
        FakeAuth.replies = {"/auth/link/preview": (200, account), "/auth/link/confirm": (200, account)}
        self.assertEqual(self.link.preview("vvs-17", "ABCD-1234"),
                         {"username": "anna", "display_name": "Anna"})
        self.link.confirm("vvs-17", "ABCD-1234")
        self.assertEqual([c[0] for c in FakeAuth.calls], ["/auth/link/preview", "/auth/link/confirm"])
        path, key, body = FakeAuth.calls[0]
        self.assertEqual(key, KEY)
        self.assertEqual(body, {"vvs_user": "vvs-17", "code": "ABCD-1234", "app": "office",
                                "client": "adapter"})

    def test_refusals_keep_their_code_and_our_own_failures_are_unavailable(self):
        for status, payload, expected in (
                (403, {"ok": False, "error": "invalid_code"}, (403, "invalid_code")),
                (429, {"ok": False, "error": "too_many_attempts"}, (429, "too_many_attempts")),
                (401, {"ok": False, "error": "bad_key"}, (503, "link_unavailable")),
                (404, {"ok": False, "error": "not_found"}, (503, "link_unavailable")),
                (500, b"<html>", (503, "link_unavailable")),
                (200, {"ok": False}, (503, "link_unavailable"))):
            FakeAuth.replies = {"/auth/link/confirm": (status, payload)}
            with self.assertRaises(authlink.LinkError) as caught:
                self.link.confirm("vvs-17", "ABCD-1234")
            self.assertEqual((caught.exception.status, caught.exception.code), expected, status)
        os.remove(self.key_file)
        with self.assertRaises(authlink.LinkError) as caught:
            self.link.preview("vvs-17", "ABCD-1234")
        self.assertEqual(caught.exception.status, 503)

    def test_the_account_fails_closed(self):
        FakeAuth.replies = {"/auth/link/account": (200, {
            "ok": True, "username": "anna", "display_name": "Anna", "roles": ["admin", 7],
            "groups": "team", "drives": ["/storage/local/team", None]})}
        self.assertEqual(self.link.account("vvs-17", owner=True),
                         {"username": "anna", "display_name": "Anna", "roles": ["admin"],
                          "groups": [], "drives": ["/storage/local/team"]})
        self.assertEqual(FakeAuth.calls[-1][2], {"vvs_user": "vvs-17", "owner": True,
                                                 "app": "office", "client": "adapter"})
        for status, payload in ((200, {"ok": True, "username": None, "roles": ["admin"]}),
                                (503, {"ok": False, "error": "tunnel_map_unusable"}),
                                (404, {"ok": False, "error": "not_found"}),
                                (200, b"<html>")):
            FakeAuth.replies = {"/auth/link/account": (status, payload)}
            self.assertEqual(self.link.account("vvs-17"), authlink.NO_ACCOUNT, status)
        self.assertEqual(authlink.AuthLink(None, None, None).account("vvs-17"), authlink.NO_ACCOUNT)

    def test_the_principal_of_a_local_account_fails_closed(self):
        FakeAuth.replies = {"/auth/link/principal": (200, {
            "ok": True, "username": "anna", "state": "active", "roles": ["analyst", 7],
            "groups": ["team"], "drives": ["/storage/local/team"], "vvs_user": "vvs-17"})}
        self.assertEqual(self.link.principal("anna"),
                         {"state": "active", "username": "anna", "roles": ["analyst"],
                          "groups": ["team"], "drives": ["/storage/local/team"],
                          "vvs_user": "vvs-17"})
        self.assertEqual(FakeAuth.calls[-1][1:], (KEY, {"username": "anna", "app": "office",
                                                        "client": "adapter"}))
        # a locked account carries no rights, whatever the answer says
        FakeAuth.replies = {"/auth/link/principal": (200, {
            "ok": True, "state": "suspended", "roles": ["admin"], "drives": ["/x"]})}
        self.assertEqual(self.link.principal("anna"),
                         dict(authlink.DELETED_PRINCIPAL, username="anna", state="suspended"))
        FakeAuth.replies = {"/auth/link/principal": (404, {"ok": False,
                                                           "error": "user_not_found"})}
        self.assertEqual(self.link.principal("anna")["state"], "deleted")
        for status, payload in ((404, {"ok": False, "error": "not_found"}),
                                (401, {"ok": False, "error": "link_key"}),
                                (503, {"ok": False, "error": "directory_unavailable"}),
                                (200, {"ok": True, "state": "maybe"}), (500, b"<html>")):
            FakeAuth.replies = {"/auth/link/principal": (status, payload)}
            with self.assertRaises(authlink.LinkError) as caught:
                self.link.principal("anna")
            self.assertEqual(caught.exception.status, 503, (status, payload))
        with self.assertRaises(authlink.LinkError):
            authlink.AuthLink(None, None, None).principal("anna")

    def test_status_names_the_mapped_account(self):
        FakeAuth.replies = {"/auth/link/rooms": (200, {"ok": True, "username": "anna",
                                                       "drives": []})}
        self.assertEqual(self.link.status("vvs-17")["username"], "anna")
        FakeAuth.replies = {"/auth/link/rooms": (200, {"ok": True, "username": None})}
        self.assertEqual(self.link.status("vvs-17"), {"username": None, "display_name": ""})

    def test_admin_calls_pass_the_answer_through_as_the_channel_user(self):
        FakeAuth.replies = {"/auth/admin/users": (200, {"ok": True, "users": [{"username": "a"}]}),
                            "/auth/admin/users/delete": (403, {"ok": False, "error": "forbidden"})}
        self.assertEqual(self.link.admin("users", "vvs-17", {"vvs_user": "x", "app": "main"},
                                         client="10.0.0.9"),
                         (200, {"ok": True, "users": [{"username": "a"}]}))
        self.assertEqual(FakeAuth.calls[-1][1:], (KEY, {"vvs_user": "vvs-17", "app": "office",
                                                        "client": "10.0.0.9"}))
        self.assertEqual(self.link.admin("users/delete", "vvs-17", {"username": "b"}),
                         (403, {"ok": False, "error": "forbidden"}))
        for status, payload in ((401, {"ok": False, "error": "link_key"}),
                                (404, {"ok": False, "error": "not_found"}), (500, b"<html>")):
            FakeAuth.replies = {"/auth/admin/users": (status, payload)}
            self.assertEqual(self.link.admin("users", "vvs-17", {}),
                             (503, {"ok": False, "error": "link_unavailable"}), status)
        self.assertEqual(authlink.AuthLink(None, None, None).admin("users", "vvs-17", {})[0], 404)


if __name__ == "__main__":
    unittest.main()
