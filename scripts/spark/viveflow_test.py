"""ViveFlow: the relay's rules and what the installer writes for it."""
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import spark_install as si
import viveflow_relay as vr

BASE = "MATRIX_PARTNER=absent\nMATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\nMATRIX_GEN_MODEL=qwen4:35b-a3b\n"
KEY = "BSAtest-customer_key-0001"


def conf_of(text="", server="vllm"):
    return si.settings(BASE + text, env={}, model_server=server)


def hello(name):
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    context = ssl.create_default_context()
    if name is None:
        context.check_hostname = False
    tls = context.wrap_bio(incoming, outgoing, server_hostname=name)
    try:
        tls.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()


class SearchExitTest(unittest.TestCase):
    def test_the_name_comes_from_a_real_client_hello(self):
        self.assertEqual(vr.server_name(hello("api.search.brave.com")), "api.search.brave.com")
        self.assertEqual(vr.server_name(hello("example.com")), "example.com")
        self.assertIsNone(vr.server_name(hello(None)))
        whole = hello("api.search.brave.com")
        for broken in (b"", b"GET / HTTP/1.1\r\n\r\n", whole[:60], whole[:5] + b"\x02" + whole[6:]):
            self.assertIsNone(vr.server_name(broken))

    def exchange(self, data):
        near, far = socket.socketpair()
        with mock.patch.object(vr, "connect_public") as connect, mock.patch.object(vr, "pump") as pump, \
                mock.patch.object(vr, "log"):
            near.sendall(data)
            near.shutdown(socket.SHUT_WR)
            vr.search_connection(far)
        near.close()
        return connect, pump

    def test_only_the_search_host_is_connected(self):
        connect, pump = self.exchange(hello("api.search.brave.com"))
        connect.assert_called_once_with("api.search.brave.com", 443)
        self.assertEqual(vr.server_name(connect.return_value.sendall.call_args[0][0]), "api.search.brave.com")
        pump.assert_called_once()
        for data in (hello("example.com"), hello("api.search.brave.com.evil.test"), hello(None), b"plain", b""):
            connect, pump = self.exchange(data)
            connect.assert_not_called()
            pump.assert_not_called()

    def test_an_internal_address_behind_the_name_is_refused(self):
        def rows(*addresses):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses]
        for address in ("127.0.0.1", "192.168.0.161", "10.1.2.3", "169.254.169.254", "100.64.0.1"):
            with mock.patch.object(vr.socket, "getaddrinfo", return_value=rows(address)), \
                    mock.patch.object(vr.socket, "socket") as made, self.assertRaises(OSError):
                vr.connect_public("api.search.brave.com", 443)
            made.assert_not_called()


class ModelRouteTest(unittest.TestCase):
    def setUp(self):
        seen = self.seen = []

        class Gate(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, *args):
                pass
        self.gate = HTTPServer(("127.0.0.1", 0), Gate)
        handler = type("Handler", (vr.ModelHandler,), {"gate_port": self.gate.server_address[1]})
        self.relay = vr.ModelServer(("127.0.0.1", 0), handler)
        for server in (self.gate, self.relay):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.relay.server_port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()

    def test_a_model_call_is_always_a_task(self):
        answer = self.call("POST", "/v1/chat/completions", b'{"a":1}', {"X-GPU-Class": "chat", "X-GPU-Exclusive": "1"})
        self.assertEqual(answer, (200, b"data: [DONE]\n\n"))
        path, headers, body = self.seen[0]
        self.assertEqual((path, headers["X-GPU-Class"], body), ("/v1/chat/completions", "task", b'{"a":1}'))
        self.assertNotIn("X-GPU-Exclusive", headers)

    def test_other_routes_do_not_reach_the_gate(self):
        for method, path in (("GET", "/health"), ("GET", "/metrics"), ("POST", "/api/pull"), ("POST", "/v1/completions"),
                             ("DELETE", "/v1/models"), ("POST", "/v1/chat/completions/../../api/pull")):
            self.assertEqual(self.call(method, path, b"{}")[0], 403, path)
        self.assertEqual(self.seen, [])


class RollbackTest(unittest.TestCase):
    def test_only_a_complete_kit_without_viveflow_is_obsolete(self):
        with tempfile.TemporaryDirectory() as folder:
            kit = Path(folder)
            scripts = kit / "src" / "scripts" / "spark"
            self.assertFalse(vr.obsolete(kit))
            scripts.mkdir(parents=True)
            (scripts / "spark_install.py").write_text("x")
            self.assertFalse(vr.obsolete(kit))
            (kit / "KIT.json").write_text("{}")
            self.assertTrue(vr.obsolete(kit))
            (scripts / "viveflow_relay.py").write_text("x")
            self.assertFalse(vr.obsolete(kit))


class SettingsTest(unittest.TestCase):
    def test_off_by_default_and_an_unclear_search_wish_is_off(self):
        conf, _ = conf_of()
        self.assertEqual((conf["MATRIX_SUPERAGENT"], conf["MATRIX_SUPERAGENT_WEB_SEARCH"]), ("off", "off"))
        conf, warnings = conf_of("MATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_WEB_SEARCH=yes\n")
        self.assertEqual(conf["MATRIX_SUPERAGENT_WEB_SEARCH"], "off")
        self.assertTrue(any("WEB_SEARCH" in warning for warning in warnings))
        conf, warnings = conf_of("MATRIX_SUPERAGENT_WEB_SEARCH=on\n")
        self.assertEqual(conf["MATRIX_SUPERAGENT_WEB_SEARCH"], "off")
        self.assertTrue(any("no effect" in warning for warning in warnings))

    def test_unclear_program_wish_or_an_ollama_release_stops(self):
        self.assertRaises(si.InstallError, conf_of, "MATRIX_SUPERAGENT=yes\n")
        self.assertRaises(si.InstallError, conf_of, "MATRIX_SUPERAGENT=on\n", "ollama")

    def test_the_search_changes_only_the_search(self):
        off, _ = conf_of("MATRIX_SUPERAGENT=on\n")
        on, _ = conf_of("MATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_WEB_SEARCH=on\n")
        for conf, search in ((off, False), (on, True)):
            args = si.superagent_args(conf)
            self.assertEqual(args[args.index("--network") + 1], "none")
            self.assertEqual("api.search.brave.com:127.0.0.1" in args, search)
            unit = si.superagent_unit(conf)
            self.assertEqual("--web-search" in unit, search)
            self.assertEqual("CAP_NET_BIND_SERVICE" in unit, search)
        self.assertEqual([a for a in si.superagent_args(on) if a not in si.superagent_args(off)],
                         ["--add-host", "api.search.brave.com:127.0.0.1"])


class TlsPortTest(unittest.TestCase):
    WEB = "MATRIX_WEB_PORT=8443\nMATRIX_WEB_DNS=spark-one\nMATRIX_WEB_IPS=192.168.0.161\n"

    def test_the_port_follows_the_program_and_the_web_front(self):
        off, _ = conf_of(self.WEB)
        on, _ = conf_of(self.WEB + "MATRIX_SUPERAGENT=on\n")
        self.assertEqual((off["MATRIX_SUPERAGENT_TLS_PORT"], on["MATRIX_SUPERAGENT_TLS_PORT"]), (None, 8444))
        self.assertEqual(si.firewall_ports(off)["users"]["tcp"], [8443])
        self.assertEqual(si.firewall_ports(on)["users"]["tcp"], [8443, 8444])
        self.assertIn('ip saddr @lan4 tcp dport { 8443, 8444 } accept comment "users"', si.firewall_ruleset(on))
        self.assertNotIn("viveflow", si.web_conf(off))
        self.assertTrue(si.web_conf(on).startswith(
            si.web_conf(off).rstrip()[:-1].replace('Web-Apps "main"', 'Web-Apps "main,viveflow"')))
        self.assertEqual((si.auth_app_env(off)["AUTH_VIVEFLOW_URL"], si.auth_app_env(on)["AUTH_VIVEFLOW_URL"],
                          si.auth_app_env(on)["AUTH_VIVEFLOW_PORT"]), ("", "http://127.0.0.1:8089", "8444"))
        self.assertNotIn("VIVEFLOW", si.gateway_unit(off))
        self.assertIn("\nEnvironment=MATRIX_VIVEFLOW_URL=http://127.0.0.1:8089\n", si.gateway_unit(on))
        empty, _ = conf_of(self.WEB + "MATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_TLS_PORT=\n")
        self.assertEqual(si.web_conf(empty), si.web_conf(off))
        alone, warnings = conf_of("MATRIX_SUPERAGENT=on\n")
        self.assertIsNone(alone["MATRIX_SUPERAGENT_TLS_PORT"])
        self.assertTrue(any("stays on loopback" in warning for warning in warnings))

    def test_the_tunnel_closes_the_same_routes(self):
        source = (si.SRC / "matrix_tunnel" / "viveflow.py").read_text(encoding="utf-8")
        start = source.index("CLOSED = re.compile(")
        scope = {"re": re}
        exec(source[start:source.index("LAUNCH = ", start)], scope)
        self.assertEqual(scope["CLOSED"].pattern, si.SUPERAGENT_CLOSED)

    def test_a_port_in_use_stops(self):
        office = "MATRIX_RAG_PORT=8190\nMATRIX_ADAPTER_PORT=8188\nMATRIX_UI_PORT=8444\n"
        for port in ("8443", "8089", "7476", "8093", "11435", "443", "x"):
            self.assertRaises(si.InstallError, conf_of,
                              self.WEB + "MATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_TLS_PORT=%s\n" % port)
        with self.assertRaisesRegex(si.InstallError, "office MATRIX_UI_PORT"):
            si.settings(BASE + self.WEB + "MATRIX_INSTANCES=office\nMATRIX_SUPERAGENT=on\n", env={},
                        read_instance={"office": office}.get, model_server="vllm")


@unittest.skipUnless(shutil.which("nginx") and shutil.which("openssl"), "needs nginx and openssl")
class TlsFrontTest(unittest.TestCase):
    """The written nginx configuration in a real nginx, before a program that answers what it received."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        base = Path(folder.name)

        class Program(BaseHTTPRequestHandler):
            def answer(self):
                if self.headers.get("Upgrade"):
                    self.send_response(101)
                    self.send_header("Upgrade", self.headers["Upgrade"])
                    self.send_header("Connection", self.headers["Connection"])
                    self.end_headers()
                    self.wfile.write(self.rfile.readline())
                    self.close_connection = True
                    return
                data = json.dumps({"path": self.path, "headers": dict(self.headers)}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = answer

            def log_message(self, *args):
                pass
        program = ThreadingHTTPServer(("127.0.0.1", 0), Program)
        threading.Thread(target=program.serve_forever, daemon=True).start()
        cls.addClassCleanup(program.server_close)
        cls.addClassCleanup(program.shutdown)
        ports = []
        for _ in range(2):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                ports.append(probe.getsockname()[1])
        cls.web, cls.port = ports
        conf, _ = conf_of("MATRIX_WEB_PORT=%d\nMATRIX_WEB_DNS=spark-one\nMATRIX_WEB_IPS=127.0.0.1\nMATRIX_SUPERAGENT=on\n"
                          "MATRIX_SUPERAGENT_PORT=%d\nMATRIX_SUPERAGENT_TLS_PORT=%d\n"
                          % (cls.web, program.server_address[1], cls.port))
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=spark-one", "-days", "2",
                        "-keyout", str(base / "server.key"), "-out", str(base / "server.crt")], check=True, capture_output=True)
        with mock.patch.object(si, "WEB_PKI", base):
            text = si.web_conf(conf)
        for source in ("/run/vivesec-matrix-web", "/var/log/vivesec-matrix-web"):
            text = text.replace(source, str(base))
        if os.geteuid():
            text = text.replace("user www-data;\n", "")
        (base / "nginx.conf").write_text(text)
        os.chmod(base, 0o755)
        nginx = subprocess.Popen(["nginx", "-p", str(base), "-c", str(base / "nginx.conf"), "-g", "daemon off;"])
        cls.addClassCleanup(nginx.wait)
        cls.addClassCleanup(nginx.terminate)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("nginx did not start")

    def call(self, method, path, headers=None, host="spark-one"):
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, timeout=10, context=context)
        self.addCleanup(connection.close)
        connection.request(method, path, headers={"Host": "%s:%d" % (host, self.port), **(headers or {})})
        response = connection.getresponse()
        return response.status, response.headers, response.read()

    def test_only_its_own_cookie_and_no_key_reach_the_program(self):
        status, _, body = self.call("GET", "/api/auth/me", {
            "Cookie": "__Host-aibox_session=secret; superagent_token=abc; matrix_app=office", "Authorization": "Bearer sa-1",
            "X-Forwarded-For": "10.0.0.1"})
        seen = json.loads(body)["headers"]
        self.assertEqual((status, seen["Cookie"], seen["X-Forwarded-Proto"], seen["X-Forwarded-For"], seen["Host"]),
                         (200, "superagent_token=abc", "https", "127.0.0.1", "spark-one:%d" % self.port))
        self.assertNotIn("Authorization", seen)
        self.assertNotIn("Cookie", json.loads(self.call("GET", "/", {"Cookie": "matrix_app=main"})[2])["headers"])

    def test_the_closed_routes_and_the_password_page(self):
        for path in ("/api/integration/users", "/api//integration/launch", "/api/x/../integration/users",
                     "/api/%69ntegration/users", "/API/integration/users", "/api/auth/login", "/api/auth/oidc/login",
                     "/v1/chat/completions", "/mcp", "/a2a", "/openapi.json", "/api/triggers/webhook/1", "/api/actions"):
            self.assertEqual(self.call("POST", path)[0], 404, path)
        for path in ("/", "/integration/launch?code=1", "/api/auth/me", "/api/auth/logout", "/api/mcp/servers",
                     "/api/sessions/1/files/download?path=a%2Fb.docx"):
            status, _, body = self.call("GET", path)
            self.assertEqual((status, json.loads(body)["path"]), (200, path))
        status, headers, _ = self.call("GET", "/login?loggedout=1")
        self.assertEqual((status, headers["Location"].rstrip("/")), (302, "https://spark-one:%d" % self.web))
        with self.assertRaises((OSError, http.client.HTTPException)):
            self.call("GET", "/", host="unknown.invalid")

    def test_another_site_neither_changes_nor_listens(self):
        own = "https://spark-one:%d" % self.port
        for origin, status in ((None, 200), (own, 200), ("https://spark-one:%d" % self.web, 403),
                               ("https://evil.test", 403), (own + ".evil.test", 403), ("null", 403)):
            headers = {"Origin": origin} if origin else {}
            self.assertEqual(self.call("POST", "/api/sessions", headers)[0], status, origin)
            self.assertEqual(self.call("GET", "/api/sessions", headers)[0], 200, origin)

    def test_a_websocket_passes_both_ways(self):
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        for origin, expected in (("https://spark-one:%d" % self.port, b"101"), ("https://evil.test", b"403")):
            with context.wrap_socket(socket.create_connection(("127.0.0.1", self.port), timeout=10)) as tls:
                tls.sendall(("GET /api/notifications/ws HTTP/1.1\r\nHost: spark-one:%d\r\nOrigin: %s\r\n"
                             "Connection: keep-alive, Upgrade\r\nUpgrade: websocket\r\n\r\n" % (self.port, origin)).encode())
                with tls.makefile("rb") as stream:
                    self.assertIn(expected, stream.readline())
                    if expected == b"101":
                        while stream.readline().strip():
                            pass
                        tls.sendall(b"ping through\n")
                        self.assertEqual(stream.readline(), b"ping through\n")


class ConfigTest(unittest.TestCase):
    def test_the_key_comes_and_goes_with_the_switch_and_other_settings_stay(self):
        conf, _ = conf_of("MATRIX_SUPERAGENT=on\n")
        shipped = {"brave_search_api_key": "vendor-key", "online_mode": True, "vllm_context_window": 256000,
                   "smtp": {"host": "mail"}, "ui_title": "Own title"}
        off = si.superagent_config(conf, shipped, None)
        self.assertEqual((off["online_mode"], off["brave_search_api_key"]), (False, ""))
        self.assertEqual((off["vllm_context_window"], off["smtp"], off["ui_title"]), (131072, {"host": "mail"}, "Own title"))
        on = si.superagent_config(conf, off, KEY)
        self.assertEqual((on["online_mode"], on["brave_search_api_key"]), (True, KEY))
        self.assertEqual(si.superagent_config(conf, on, None), off)

    def test_a_first_installation_starts_from_the_delivered_settings_without_a_secret(self):
        conf, _ = conf_of("MATRIX_SUPERAGENT=on\n")
        fresh = si.superagent_config(conf, {}, None)
        self.assertEqual((fresh["tool_gate_mode"], fresh["injection_scan_mode"], fresh["skills_enabled"],
                          fresh["word_addin_enabled"]), ("on", "on", True, False))
        shipped = json.loads((si.HERE / "viveflow-defaults.json").read_text(encoding="utf-8"))
        self.assertNotIn("brave_search_api_key", shipped)
        self.assertEqual([key for key, value in shipped.items() if key.endswith(("_key", "_secret")) and value], [])

    def test_a_missing_or_malformed_key_stops_without_showing_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "brave-search.key"
            self.assertRaisesRegex(si.InstallError, "own Brave Search key", si.superagent_search_key, path)
            for text in ("", "short", KEY + "\n" + KEY, KEY + " x"):
                path.write_text(text)
                path.chmod(0o600)
                with self.assertRaises(si.InstallError) as caught:
                    si.superagent_search_key(path)
                self.assertNotIn(KEY, str(caught.exception))

    @unittest.skipUnless(os.name == "posix" and os.geteuid() == 0, "file owner and mode")
    def test_a_readable_key_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "brave-search.key"
            path.write_text(KEY + "\n")
            path.chmod(0o600)
            self.assertEqual(si.superagent_search_key(path), KEY)
            path.chmod(0o644)
            self.assertRaisesRegex(si.InstallError, "root only", si.superagent_search_key, path)


class PhaseTest(unittest.TestCase):
    """The phase with Docker and systemd replaced: what is on the disk after success, failure and off."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.root, self.units, self.etc = base / "root", base / "units", base / "etc"
        (self.root / "secrets").mkdir(parents=True)
        self.units.mkdir()
        (self.etc / "brand").mkdir(parents=True)
        (self.etc / "brand" / "brand.json").write_text("{}")
        (self.etc / "license.json").write_text("{}")
        self.calls, self.container, self.healthy = [], None, True

        def run(*args, **kwargs):
            self.calls.append(args)
            if args[:2] == ("docker", "create"):
                self.container = {"Id": "new"}
            if args[:2] == ("docker", "rm"):
                self.container = None
            return mock.Mock(returncode=0, stdout="", stderr="")

        def wait(probe, seconds, what):
            if not self.healthy:
                raise si.InstallError("did not come up")
        for name, value in (("ROOT", self.root), ("UNIT_DIR", self.units), ("SUPERAGENT_DIR", self.etc),
                            ("SUPERAGENT_KEY_FILE", self.etc / "brave-search.key"),
                            ("SUPERAGENT_RELAY", base / "relay.py"), ("SUPERAGENT_OWNER", None),
                            ("run", run), ("wait_for", wait), ("kit_info", lambda: {}), ("log", lambda text: None),
                            ("inspect_container", lambda name: self.container),
                            ("superagent_args", lambda conf: []),
                            ("superagent_search_key", lambda: KEY)):
            patcher = mock.patch.object(si, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(si.os, "chown", create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self, text):
        si.phase_superagent(conf_of(text)[0])

    def config(self):
        return json.loads((self.root / "superagent" / "data" / "config.json").read_text(encoding="utf-8"))

    def prepare(self):
        # SUPERAGENT_OWNER is None here (no chown on the test machine).
        patcher = mock.patch.object(si, "prepare_superagent_files",
                                    lambda: (self.root / "superagent" / "data").mkdir(parents=True, exist_ok=True))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_switching_the_search_on_and_off(self):
        self.prepare()
        self.install("MATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_WEB_SEARCH=on\n")
        self.assertEqual(self.config()["brave_search_api_key"], KEY)
        self.assertIn("--web-search", (self.units / si.SUPERAGENT_UNIT).read_text())
        self.assertFalse(any(KEY in str(call) for call in self.calls))
        self.install("MATRIX_SUPERAGENT=on\n")
        self.assertEqual((self.config()["online_mode"], self.config()["brave_search_api_key"]), (False, ""))
        self.assertNotIn("--web-search", (self.units / si.SUPERAGENT_UNIT).read_text())
        self.assertIn("ce_marking = false", (self.root / "superagent" / "data" / "about.toml").read_text())

    def test_turning_the_program_off_takes_the_key_out_and_keeps_the_data(self):
        self.prepare()
        self.install("MATRIX_VAULT=on\nMATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_WEB_SEARCH=on\n")
        self.install("MATRIX_VAULT=on\nMATRIX_SUPERAGENT=off\n")
        self.assertIsNone(self.container)
        self.assertEqual(list(self.units.iterdir()), [])
        self.assertEqual(self.config()["brave_search_api_key"], "")

    def test_a_failed_start_brings_the_previous_state_back(self):
        self.prepare()
        self.install("MATRIX_SUPERAGENT=on\n")
        unit = (self.units / si.SUPERAGENT_UNIT).read_text()
        self.healthy = False
        self.assertRaises(si.InstallError, self.install, "MATRIX_SUPERAGENT=on\nMATRIX_SUPERAGENT_WEB_SEARCH=on\n")
        self.assertEqual(self.config()["brave_search_api_key"], "")
        self.assertEqual((self.units / si.SUPERAGENT_UNIT).read_text(), unit)
        self.assertEqual(self.calls[-1], ("systemctl", "restart", si.SUPERAGENT_UNIT))


if __name__ == "__main__":
    unittest.main()
