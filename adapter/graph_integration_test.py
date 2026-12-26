"""E26 end to end: synced files reach the graph, and the graph answers only
what the caller may see.

A real rag_service and a real graph_service (memory store) run as
subprocesses behind the real adapter handler; the extraction model is a tiny
fake that names the people it finds in each excerpt. Every hiding check is
paired with a caller who MAY see the document. This proves the plumbing and
the filtering, not extraction quality.
"""
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import acl
import directory
import graph
from meta import MetaMirror

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVE = "/storage/drives/ops"
PUBLIC = DRIVE + "/reports/note.txt"
HIDDEN = DRIVE + "/hr/secret.txt"
DOCS = {
    PUBLIC: "Kovács János és Nagy Éva a Fő utcán találkozott.",
    HIDDEN: "Kovács János és Titkos Tamás a raktárban találkozott.",
}
PEOPLE = ("Kovács János", "Nagy Éva", "Titkos Tamás")
GROUPS = {"lars": [], "hanna": ["hr"]}
# The adapter image ships the adapter alone; these tests need the source tree.
HAVE_SERVICES = all(os.path.exists(os.path.join(REPO, d, "service.py"))
                    for d in ("rag_service", "graph_service"))


def b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeModel(BaseHTTPRequestHandler):
    """Ollama /api/chat stand-in: every known name in the excerpt, MET between the first two."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = body["messages"][-1]["content"].split("---\n", 1)[-1]
        names = [n for n in PEOPLE if n in text]
        entities = [{"ref": "e%d" % i, "type": "person", "names": [n]}
                    for i, n in enumerate(names)]
        relations = []
        if len(names) >= 2:
            line = next(l for l in text.split("\n") if names[0] in l and names[1] in l)
            relations.append({"type": "MET", "from": "e0", "to": "e1", "quote": line.strip()})
        data = json.dumps({"message": {"content": json.dumps(
            {"entities": entities, "relations": relations})}}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FakeDirectory:
    source = "token"

    def lookup(self, identity):
        user = identity.user if identity is not None else ""
        if user not in GROUPS:
            return directory.DirectoryInfo("token", error="directory unreachable")
        return directory.DirectoryInfo("token", GROUPS[user], [])

    def settings(self):
        return {"source": "token"}


def _start(script, env, url):
    proc = subprocess.Popen([sys.executable, os.path.join(REPO, script)], env=env, cwd=REPO,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 60
    while True:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return proc
        except Exception:  # noqa: BLE001
            if time.time() > deadline or proc.poll() is not None:
                proc.kill()
                raise RuntimeError("%s did not start" % script)
            time.sleep(0.2)


@unittest.skipUnless(HAVE_SERVICES, "needs rag_service/ and graph_service/ next to adapter/")
class GraphIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.model = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.model.serve_forever, daemon=True).start()
        rag_port, graph_port = free_port(), free_port()
        rag_env = dict(os.environ, VIVESEC_BACKEND="fallback", RAG_STORE_BACKEND="sqlite",
                       RAG_PORT=str(rag_port), RAG_HOST="127.0.0.1", RAG_API_KEY="",
                       RAG_INDEX_PATH=os.path.join(cls.temp.name, "index.sqlite"))
        cls.rag_url = "http://127.0.0.1:%d" % rag_port
        cls.rag = _start(os.path.join("rag_service", "service.py"), rag_env,
                         cls.rag_url + "/ready")
        cls.salt = os.path.join(cls.temp.name, "person-key.salt")
        with open(cls.salt, "w") as f:
            f.write("integration-test-salt-0123456789")
        graph_env = dict(os.environ, GRAPH_PORT=str(graph_port), GRAPH_HOST="127.0.0.1",
                         GRAPH_API_KEY="", GRAPH_STORE="memory", GRAPH_PROFILE="bv",
                         GRAPH_OCR="off", GRAPH_INGEST="on",
                         GRAPH_PERSON_KEY_SALT_FILE=cls.salt,
                         GRAPH_LLM_URL="http://127.0.0.1:%d" % cls.model.server_port)
        cls.graph_url = "http://127.0.0.1:%d" % graph_port
        cls.graph = _start(os.path.join("graph_service", "service.py"), graph_env,
                           cls.graph_url + "/health")
        with patch.dict(os.environ, {
            "ADAPTER_PKI_DIR": cls.temp.name + "/pki",
            "ADAPTER_FILES_DIR": cls.temp.name + "/files",
            "ADAPTER_FEEDBACK_DIR": cls.temp.name + "/feedback",
            "ADAPTER_JOBS_DIR": cls.temp.name + "/jobs",
            "ADAPTER_SESSION_DIR": cls.temp.name + "/sessions",
            "ADAPTER_STORAGE_MODE": "off",
            "ADAPTER_META_PATH": "",
        }):
            import service
        cls.service = service

    @classmethod
    def tearDownClass(cls):
        for proc in (cls.rag, cls.graph):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        cls.model.shutdown()
        cls.temp.cleanup()

    def setUp(self):
        service = self.service
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.rules = os.path.join(self.dir.name, "acl.json")
        with open(self.rules, "w", encoding="utf-8") as f:
            json.dump({}, f)
        self.policy = acl.Policy(rules_path=self.rules)
        client = graph.GraphClient(self.graph_url)
        self.mirror = MetaMirror()
        self.forward = graph.Forwarder(client, lambda p: self.policy.effective(
            p, self.mirror.acl_of).as_rag(), 64 << 20, 8 << 20, retry_seconds=0.1)
        patches = {"RAG_URL": self.rag_url, "MIRROR": self.mirror, "ACL": self.policy,
                   "DIRECTORY": FakeDirectory(), "HTTP_SCOPE": service.HTTP_SCOPE_FULL,
                   "ENTITLEMENTS": None, "GRAPH": client, "GRAPH_FORWARD": self.forward,
                   "GRAPH_ADMINS": frozenset({"hanna"}), "_GRAPH_PATHS": {},
                   "_ACL_SYNC": {"fingerprint": None, "generation": 0}}
        for name, value in patches.items():
            patcher = patch.object(service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.call("/api/v1/index/drop/tree", {"path": DRIVE})
        self.sync_corpus()

    # -- helpers -----------------------------------------------------------------
    def call(self, path, body=None, user=None, raw=None, extra=None):
        headers = {"Content-Type": "application/json"}
        if user:
            headers.update({"VVS-Drive": b64(DRIVE + "/"), "VVS-User": user})
        headers.update(extra or {})
        data = raw if raw is not None else json.dumps(body or {}).encode()
        request = urllib.request.Request("http://127.0.0.1:%d%s" % (self.server.server_port,
                                                                     path),
                                         data=data, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def sync_file(self, path, text):
        body = {"path": path, "size": len(text.encode()), "mtime": 1700000000,
                "head": base64.b64encode(text.encode()[:64]).decode()}
        status, check = self.call("/api/v1/index/upsert/file/check", body)
        self.assertEqual(status, 200, check)
        status, done = self.call("/api/v1/index/upsert/file/content/" + check["token"],
                                 raw=text.encode(), extra={"Content-Type": "text/plain"})
        self.assertEqual(status, 200, done)

    def sync_corpus(self):
        self.call("/api/v1/index/upsert/directory", {"path": DRIVE})
        self.call("/api/v1/index/upsert/directory", {"path": DRIVE + "/reports"})
        self.call("/api/v1/index/upsert/directory",
                  {"path": DRIVE + "/hr", "acl": {"allow": ["group:hr"]}})
        for path, text in DOCS.items():
            self.sync_file(path, text)
        self.settle()

    def settle(self):
        deadline = time.time() + 30
        while time.time() < deadline:
            if not self.forward.stats()["pending"]:
                st = graph.GraphClient(self.graph_url).post("/ingest/status", {})
                if not st["queued"] and not st["running"]:
                    return
            time.sleep(0.05)
        self.fail("graph did not settle")

    def query(self, user, name, **params):
        return self.call("/api/v1/ui/graph/query", {"query": name, "params": params}, user=user)

    def people(self, user, text):
        status, out = self.query(user, "find", text=text, types=["person"])
        self.assertEqual(status, 200, out)
        return {e["label"] for e in out["entities"]}

    # -- tests -----------------------------------------------------------------------
    def test_watchlist_reports_what_is_new_within_the_callers_access(self):
        import purpose
        import querylog
        import watch
        service = self.service
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        kovacs = next(e["id"] for e in self.query("lars", "find", text="Kovács János",
                                                  types=["person"])[1]["entities"])
        status, _ = self.call("/api/v1/ui/graph/watch/list", {}, user="lars")
        self.assertEqual(404, status)  # off unless ADAPTER_WATCHLIST=on
        logdir = os.path.join(temp.name, "log")
        log = querylog.QueryLog(logdir)
        with patch.object(service, "WATCHLIST", True), \
                patch.object(service, "WATCHES", watch.WatchStore(os.path.join(temp.name, "w"))), \
                patch.object(service, "PURPOSE",
                             purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                patch.object(service, "QUERY_LOG", log):
            status, out = self.call("/api/v1/ui/graph/watch/add", {"entity_id": kovacs},
                                    user="lars")
            self.assertEqual((428, "purpose_required"), (status, out["error"]))
            bound = {"case_ref": "BV-2026/7"}
            status, out = self.call("/api/v1/ui/graph/watch/add",
                                    dict(bound, entity_id=kovacs), user="lars")
            self.assertEqual((200, True, 1), (status, out["created"], out["item"]["relations"]),
                             out)
            watch_id = out["item"]["id"]
            status, out = self.call("/api/v1/ui/graph/watch/check", bound, user="lars")
            self.assertEqual((200, [], []), (status, out["items"][0]["new"],
                                             out["items"][0]["more"]), out)
            # The watched person's own note changes: Titkos Tamás instead of Nagy Éva.
            # (A namesake in another document is another person until reviewed.)
            self.sync_file(PUBLIC, "Kovács János és Titkos Tamás a Fő utcán találkozott, "
                                   "a kapunál.")
            self.settle()
            status, out = self.call("/api/v1/ui/graph/watch/check", bound, user="lars")
            self.assertEqual(200, status, out)
            item = out["items"][0]
            self.assertEqual(["Titkos Tamás"], [r["other"]["label"] for r in item["new"]], item)
            self.assertEqual((1, [PUBLIC]), (item["gone"], [d["source_path"] for d in
                                                            out["documents"].values()]))
            # Seen: the next check has nothing new; another user has no watches.
            status, out = self.call("/api/v1/ui/graph/watch/seen", {"id": watch_id}, user="lars")
            self.assertTrue(out["seen"])
            status, out = self.call("/api/v1/ui/graph/watch/check", bound, user="lars")
            self.assertEqual(([], []), (out["items"][0]["new"], out["items"][0]["more"]))
            status, out = self.call("/api/v1/ui/graph/watch/list", {}, user="hanna")
            self.assertEqual((200, []), (status, out["items"]))
            status, out = self.call("/api/v1/ui/graph/watch/remove", {"id": watch_id},
                                    user="lars")
            self.assertTrue(out["removed"])
        records = []
        for name in sorted(os.listdir(logdir)):
            with open(os.path.join(logdir, name), encoding="utf-8") as handle:
                records += [json.loads(line) for line in handle]
        self.assertEqual(["watch:add", "watch:check", "watch:check", "watch:check"],
                         [r["kind"] for r in records])
        self.assertEqual({"BV-2026/7"}, {r["case_ref"] for r in records})

    def test_a_picture_of_the_graph_is_a_logged_export_with_its_purpose(self):
        import purpose
        import querylog
        service = self.service
        logdir = tempfile.TemporaryDirectory()
        self.addCleanup(logdir.cleanup)
        body = {"format": "png", "view": "3d", "nodes": 12, "edges": 15}
        with patch.object(service, "PURPOSE",
                          purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                patch.object(service, "QUERY_LOG", querylog.QueryLog(logdir.name)):
            status, out = self.call("/api/v1/ui/graph/image/log", body, user="lars")
            self.assertEqual((428, "purpose_required"), (status, out["error"]))
            status, _ = self.call("/api/v1/ui/graph/image/log",
                                  dict(body, format="gif", case_ref="BV-2026/7"), user="lars")
            self.assertEqual(400, status)
            status, out = self.call("/api/v1/ui/graph/image/log",
                                    dict(body, case_ref="BV-2026/7", user="mallory"),
                                    user="lars")
        self.assertEqual((200, "lars", "BV-2026/7"), (status, out["user"], out["case_ref"]), out)
        name, = os.listdir(logdir.name)
        with open(os.path.join(logdir.name, name), encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle]
        self.assertEqual([("export:image", "lars", "BV-2026/7")],
                         [(r["kind"], r["user"], r["case_ref"]) for r in records])

    def test_a_graph_admin_imports_a_structured_export_with_record_rules(self):
        sys.path.append(os.path.join(REPO, "graph-corpus"))
        import structured_samples as samples
        header, rows = samples.exports()["contacts"]
        body = {"source": "contacts", "as_of": samples.AS_OF, "folder": DRIVE + "/hr",
                "filename": "contacts.csv",
                "content_b64": base64.b64encode(samples.to_csv(header, rows)).decode("ascii")}
        status, out = self.call("/api/v1/ui/graph/import", body, user="lars")
        self.assertEqual(403, status, out)  # not a graph administrator
        status, out = self.call("/api/v1/ui/graph/import", dict(body, folder=DRIVE + "/nope"),
                                user="hanna")
        self.assertEqual(404, status, out)
        status, out = self.call("/api/v1/ui/graph/import", body, user="hanna")
        self.assertEqual(200, status, out)
        self.assertEqual((6, "on"), (out["import"]["stats"]["created"],
                                     out["import"]["stats"]["person_key"]))
        status, sources = self.call("/api/v1/ui/graph/import/sources", {}, user="hanna")
        self.assertIn("contacts", [s["id"] for s in sources["sources"]])
        # A client's long wait stays under the adapter's own graph timeout.
        graph_client = self.service.GRAPH
        sent, post = [], graph_client.post
        with patch.object(graph_client, "timeout", 40), \
                patch.object(graph_client, "post",
                             lambda path, obj, **kw: sent.append(obj.get("wait")) or post(path, obj, **kw)):
            status, out = self.call("/api/v1/ui/graph/import", dict(body, wait=300), user="hanna")
        self.assertEqual((200, [25]), (status, sent[:1]), out)
        # The folder admits hr; the records also need their institution or the national group.
        self.assertEqual(set(), self.people("hanna", "Kerekes"))
        with patch.dict(GROUPS, {"hanna": ["hr", "bv-orszagos"],
                                 "lars": ["bv-orszagos"]}):
            self.assertEqual({"Kerekes Ilona"}, self.people("hanna", "Kerekes"))
            self.assertEqual(set(), self.people("lars", "Kerekes"))
            request = {"start": "NY-1005", "levels": 3, "lang": "hu"}
            status, plain = self.call("/api/v1/ui/graph/investigation/graph", request,
                                      user="hanna")
            self.assertEqual(200, status, plain)
            self.assertNotIn("Varga Péter", [r["name"] for r in plain["rows"]])
            status, shared = self.call("/api/v1/ui/graph/investigation/graph",
                                       dict(request, shared_contact=True), user="hanna")
            self.assertEqual(200, status, shared)
            paths = {r["name"]: r["path"] for r in shared["rows"]}
            self.assertIn("Varga Péter", paths)
            self.assertIn("közös elérhetőség: +36 20 777 2222", paths["Varga Péter"])
            self.assertTrue(shared["shared_contact"])
        status, out = self.call("/api/v1/ui/graph/investigation/graph",
                                dict(request, shared_contact="yes"), user="hanna")
        self.assertEqual(400, status, out)

    def test_an_informant_is_seen_by_the_fefo_only_end_to_end(self):
        """E29 (1.3): answer, subgraph, spreadsheet and query log of a non-FEFO
        caller never name the informant; the FEFO sees them in the same place."""
        import io
        import zipfile

        import purpose
        import querylog

        sys.path.append(os.path.join(REPO, "graph-corpus"))
        import structured_samples as samples
        service = self.service
        for source in ("fonix_base", "intel_log"):
            header, rows = samples.exports()[source]
            status, out = self.call("/api/v1/ui/graph/import", {
                "source": source, "as_of": samples.AS_OF, "folder": DRIVE + "/reports",
                "filename": source + ".csv",
                "content_b64": base64.b64encode(samples.to_csv(header, rows)).decode("ascii")},
                user="hanna")
            self.assertEqual(200, status, out)
        self.assertEqual(6, out["import"]["stats"]["protected"])
        logdir = tempfile.TemporaryDirectory()
        self.addCleanup(logdir.cleanup)
        bound = {"case_ref": "BV-2026/9", "lang": "hu"}

        def find(user, text):
            status, out = self.call("/api/v1/ui/graph/query", dict(
                bound, query="find", params={"text": text, "types": ["person"]}), user=user)
            self.assertEqual(200, status, out)
            return {e["label"] for e in out["entities"]}

        def sheet(out):
            book = zipfile.ZipFile(io.BytesIO(base64.b64decode(out["content_b64"])))
            return "".join(book.read(n).decode("utf-8") for n in book.namelist())
        request = dict(bound, start="NY-1002", levels=1)
        with patch.dict(GROUPS, {"hanna": ["bv-orszagos", "bv-fefo"], "lars": ["bv-orszagos"]}), \
                patch.object(service, "INVESTIGATE_RELATIONS", []), \
                patch.object(service, "INVESTIGATE_VIA", ["INVOLVED_IN", "PROVIDED_INFO"]), \
                patch.object(service, "PURPOSE", purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                patch.object(service, "QUERY_LOG", querylog.QueryLog(logdir.name, True)), \
                patch.object(service, "LEADERS", frozenset({"vera"})):
            self.assertEqual(set(), find("lars", "Rigó"))
            self.assertEqual({"Rigó Lajos"}, find("hanna", "Rigó"))
            for user, fefo in (("lars", False), ("hanna", True)):
                status, sub = self.call("/api/v1/ui/graph/investigation/graph", request,
                                        user=user)
                self.assertEqual(200, status, sub)
                names = [r["name"] for r in sub["rows"]]
                self.assertIn("Illés Dénes", names)  # through the entry they share
                self.assertEqual(fefo, "Rigó Lajos" in names, names)
                status, xlsx = self.call("/api/v1/ui/graph/investigation/export", request,
                                         user=user)
                self.assertEqual(200, status, xlsx)
                blob = sheet(xlsx) + json.dumps(sub, ensure_ascii=False)
                self.assertEqual(fefo, "Rigó Lajos" in blob)
                if not fefo:
                    for hidden in ("Forrás neve", "Forrás típusa", "kapcsolattartó (",
                                   "~protected"):
                        self.assertNotIn(hidden, blob)
            status, log = self.call("/api/v1/ui/querylog", {}, user="vera")
            self.assertEqual((200, "leader"), (status, log["role"]), log)
            by_user = {}
            for record in log["records"]:
                by_user.setdefault(record["user"], []).append(record)
            self.assertTrue(all(r.get("sealed") and "question" not in r for r in by_user["hanna"]))
            self.assertTrue(all("question" in r for r in by_user["lars"]))
            dump = json.dumps(log, ensure_ascii=False)
            self.assertNotIn("Rigó", dump)
            self.assertNotIn("~protected", dump)

    def test_log_and_odin_free_text_reach_the_rag_by_folder_and_record_rule(self):
        """E29 step 2: the open text of the log and ODIN entries is retrievable
        for a caller the folder's ACL AND the entry's institution rule admit;
        never the informant; the folder's ACL change reaches the records."""
        import llm
        import record_rag

        sys.path.append(os.path.join(REPO, "graph-corpus"))
        import structured_samples as samples
        service = self.service
        sync = record_rag.RecordRag(lambda p, b: service.GRAPH.post(p, b),
                                    lambda p, b: service.rag_post_json(p, b), service._flat_acl,
                                    service.corpus.corpus_id_of_path, service.TENANT_ID,
                                    service._acl_changed)
        folder = DRIVE + "/reports"

        def load(source, rows=None, as_of=samples.AS_OF):
            header, sample = samples.exports()[source]
            status, out = self.call("/api/v1/ui/graph/import", {
                "source": source, "as_of": as_of, "folder": folder, "filename": source + ".csv",
                "content_b64": base64.b64encode(samples.to_csv(header, rows or sample)).decode(
                    "ascii")}, user="hanna")
            self.assertEqual(200, status, out)
            return out["rag"]

        def echo(query, contexts, **_kw):
            return "\n".join(c.get("source_path", "") + " " + (c.get("text") or "")
                             for c in contexts) or "NO-CONTEXT", "echo"

        def ask(user, question):
            status, out = self.call("/api/v1/ui/query", {"query": question}, user=user)
            self.assertEqual(200, status, out)
            return out["answer"] + json.dumps(out["hits"], ensure_ascii=False)
        drug, cutter = "kábítószert akarnak bejuttatni", "vágószerszámot találtak"
        groups = {"nat": ["bv-orszagos"], "i01": ["bv-intezet-01"], "lars": [],
                  "fefo": ["bv-orszagos", "bv-fefo"], "hanna": ["hr", "bv-orszagos"],
                  "hrx": ["hr"]}
        with patch.object(service, "RECORD_RAG", sync), \
                patch.object(service, "_RECORD_RAG_JOBS", set()), \
                patch.dict(GROUPS, groups), patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False):
            load("fonix_base")
            self.assertEqual((6, 6, "done"), (lambda r: (r["records"], r["written"],
                                                         r["state"]))(load("intel_log")))
            self.assertEqual(4, load("odin")["written"])
            self.assertEqual((0, 10), (lambda r: (r["written"], r["unchanged"]))(
                load("intel_log") and sync.sync(folder)))
            for user, sees in (("nat", (True, True)), ("i01", (True, False)),
                               ("lars", (False, False)), ("fefo", (True, True))):
                got = (drug in ask(user, drug), cutter in ask(user, cutter))
                self.assertEqual(sees, got, user)
            for user in groups:
                blob = ask(user, "kábítószer mobiltelefon szökés információt adott forrás")
                for hidden in ("Rigó Lajos", "Hollós Péter", "Fehér Gábor", "Forrás neve",
                               "~protected"):
                    self.assertNotIn(hidden, blob, user)
            listed = service.rag_post_json("/index/records", {
                "corpus_id": service.corpus.corpus_id_of_path(folder),
                "prefix": folder + "/~records"})["documents"]
            self.assertEqual(10, len(listed))
            self.assertTrue(all("~protected" not in d["path"] for d in listed))
            self.assertIn("/~records/odin/ODIN R-2026-32 (", json.dumps(listed,
                                                                       ensure_ascii=False))
            # A cited record opens as its text, by the same two rules (no file behind it).
            [first] = [d["path"] for d in listed if "/Felderítési napló 2026-14-1 (" in d["path"]]

            def open_record(user, path):
                request = urllib.request.Request(
                    "http://127.0.0.1:%d/api/v1/ui/file" % self.server.server_port,
                    data=json.dumps({"path": path}).encode(), method="POST",
                    headers={"Content-Type": "application/json", "VVS-User": user,
                             "VVS-Drive": b64(DRIVE + "/")})
                try:
                    with urllib.request.urlopen(request, timeout=60) as response:
                        return response.status, response.headers.get("Content-Type"), \
                            response.read().decode("utf-8")
                except urllib.error.HTTPError as e:
                    return e.code, None, ""
            status, ctype, body = open_record("nat", first)
            self.assertEqual((200, "text/plain; charset=utf-8"), (status, ctype))
            self.assertIn(drug, body)
            self.assertIn("Naplószám: 2026/14/1", body)
            self.assertEqual(200, open_record("i01", first)[0])
            for user in ("lars", "hrx"):
                self.assertEqual(404, open_record(user, first)[0], user)
            twin = first.rsplit("/", 1)[0] + "/~protected/x"
            self.assertEqual(404, open_record("fefo", twin)[0])
            # The folder's ACL narrows: the records follow, their own rule stays.
            self.call("/api/v1/index/upsert/acl", {"path": folder, "acl": {"allow": ["group:hr"]}})
            self.assertNotIn(drug, ask("nat", drug))
            self.assertNotIn(drug, ask("hrx", drug))
            self.assertIn(drug, ask("hanna", drug))
            self.call("/api/v1/index/upsert/acl", {"path": folder, "acl": None})
            self.assertIn(drug, ask("nat", drug))
            # A deleted row leaves the RAG with the next export.
            header, rows = samples.exports()["intel_log"]
            dele = header.index("Törölve")
            rows = [r[:dele] + (["igen"] if r[0] == "N-0001" else [""]) for r in rows]
            self.assertEqual(1, load("intel_log", rows, "2026-11-02")["removed"])
            self.assertNotIn(drug, ask("nat", drug))

    def test_synced_files_become_a_graph_and_hidden_ones_stay_hidden(self):
        self.assertEqual({"Kovács János"}, self.people("lars", "Kovács"))
        self.assertEqual({"Nagy Éva"}, self.people("lars", "Nagy"))
        self.assertIn("Titkos Tamás", self.people("hanna", "Titkos"))
        self.assertEqual(set(), self.people("lars", "Titkos"))
        status, found = self.query("lars", "find", text="Kovács", types=["person"])
        kovacs = found["entities"][0]["id"]
        status, hood = self.query("lars", "neighborhood", id=kovacs, hops=2)
        self.assertEqual(200, status, hood)
        blob = json.dumps(hood, ensure_ascii=False)
        self.assertNotIn("Titkos", blob)
        self.assertNotIn("raktár", blob)
        self.assertEqual([PUBLIC], [d["source_path"] for d in hood["documents"].values()])
        self.assertNotIn("compact", hood)
        # A large picture asked compact keeps its relations and documents, not the quotes.
        with patch.object(graph, "COMPACT_ABOVE", 0):
            status, small = self.query("lars", "neighborhood", id=kovacs, hops=2, compact=True)
        self.assertEqual((200, True), (status, small.get("compact")), small)
        self.assertEqual(({e["id"] for e in hood["edges"]}, hood["documents"]),
                         ({e["id"] for e in small["edges"]}, small["documents"]))
        self.assertTrue(any(ev["quote"] for e in hood["edges"] for ev in e["evidence"]))
        self.assertEqual({""}, {ev["quote"] for e in small["edges"] for ev in e["evidence"]})
        status, found = self.query("hanna", "find", text="Titkos", types=["person"])
        status, control = self.query("hanna", "neighborhood", id=found["entities"][0]["id"])
        self.assertIn("Kovács János", json.dumps(control, ensure_ascii=False))
        # The two Kovács János (name only) wait for a human; only hanna sees both.
        status, review = self.call("/api/v1/ui/graph/review/list", {}, user="hanna")
        self.assertEqual((200, 1), (status, review["total"]), review)
        status, review = self.call("/api/v1/ui/graph/review/list", {}, user="lars")
        self.assertEqual((200, 0), (status, review["total"]), review)

    def test_client_cannot_widen_its_scope(self):
        status, out = self.call("/api/v1/ui/graph/query", {
            "query": "find", "params": {"text": "Titkos", "corpus_ids": ["x"],
                                        "access": None}}, user="lars")
        self.assertEqual(200, status, out)
        self.assertEqual([], out["entities"])
        status, out = self.call("/api/v1/ui/graph/query", {"query": "drop_everything"},
                                user="lars")
        self.assertEqual(400, status)

    def test_acl_change_and_delete_follow_the_sync(self):
        self.call("/api/v1/index/upsert/acl", {"path": DRIVE + "/hr", "acl": None})
        self.settle()
        self.assertIn("Titkos Tamás", self.people("lars", "Titkos"))
        self.call("/api/v1/index/drop/tree", {"path": DRIVE + "/hr"})
        self.settle()
        self.assertEqual(set(), self.people("hanna", "Titkos"))
        self.assertIn("Kovács János", self.people("hanna", "Kovács"))

    def test_stale_graph_acl_fails_closed(self):
        with patch.object(self.forward, "acl", lambda *a, **k: None):
            self.call("/api/v1/index/upsert/acl",
                      {"path": DRIVE + "/reports", "acl": {"allow": ["group:hr"]}})
        status, out = self.query("lars", "find", text="Nagy", types=["person"])
        self.assertEqual(503, status, out)

    def test_status_shows_only_visible_files(self):
        status, out = self.call("/api/v1/ui/graph/status", {}, user="lars")
        self.assertEqual(200, status, out)
        paths = {r["source_path"] for r in out["recent"]}
        self.assertIn(PUBLIC, paths)
        self.assertNotIn(HIDDEN, paths)

    def test_chat_gets_graph_facts_within_the_callers_access(self):
        import llm

        def echo(query, contexts, **_kw):
            return "\n".join(c.get("text") or "" for c in contexts) or "NO-CONTEXT", "echo"

        with patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False), \
                patch.object(llm, "condense", lambda q, h, lang=None: (q, False)):
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Kivel találkozott Kovács János?"}, user="lars")
            self.assertEqual(200, status, out)
            self.assertEqual(["Kovács János"], out["graph"]["entities"])
            self.assertRegex(out["answer"], r"Kovács János -- \w+ -- Nagy Éva")
            self.assertNotIn("Titkos", json.dumps(out, ensure_ascii=False))
            self.assertIn(PUBLIC, {h["path"] for h in out["hits"]})
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Kivel találkozott Titkos Tamás?"}, user="hanna")
            self.assertIn("Titkos Tamás", out["answer"])
            self.assertIn(HIDDEN, {h["path"] for h in out["hits"]})

    def test_chat_names_namesakes_only_among_the_records_the_caller_sees(self):
        import llm

        with patch.object(llm, "generate", lambda q, c, **kw: ("Válasz.", "echo")), \
                patch.object(llm, "TITLES", False), \
                patch.object(llm, "condense", lambda q, h, lang=None: (q, False)):
            # Each note names its own Kovács János: two records until reviewed.
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Kivel találkozott Kovács János?"}, user="hanna")
            self.assertEqual(200, status, out)
            note = ("2 külön bejegyzés viseli a \u201eKovács János\u201d nevet; a dokumentumok "
                    "nem igazolják, hogy ugyanarról van szó.")
            self.assertIn("> Gráfkeresés: " + note, out["answer"])
            self.assertEqual(1, len(out["graph"]["namesakes"]))
            # lars sees one of them: the hidden record is not even hinted at.
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Kivel találkozott Kovács János?"}, user="lars")
            self.assertEqual(200, status, out)
            self.assertNotIn("külön bejegyzés", out["answer"])
            self.assertNotIn("namesakes", out["graph"])

    def test_dossier_cites_only_visible_sources(self):
        import io
        import zipfile

        def dossier(user, fmt="docx", lang="hu"):
            status, found = self.query(user, "find", text="Kovács", types=["person"])
            ids = [e["id"] for e in found["entities"]]
            outs = []
            for eid in ids:
                status, out = self.call("/api/v1/ui/graph/dossier",
                                        {"id": eid, "format": fmt, "lang": lang}, user=user)
                self.assertEqual(200, status, out)
                outs.append(out)
            return outs

        [out] = dossier("lars")
        self.assertTrue(out["name"].endswith(".docx"))
        body = zipfile.ZipFile(io.BytesIO(base64.b64decode(out["content_b64"])))
        xml = body.read("word/document.xml").decode("utf-8")
        self.assertIn("Nagy Éva", xml)
        self.assertIn("Kapcsolatok", xml)
        self.assertNotIn("Titkos", out["text"] + xml)
        self.assertIn("[1] ops \u203a reports \u203a note.txt", out["text"])
        self.assertNotIn(HIDDEN, out["text"])
        hanna = " ".join(o["text"] for o in dossier("hanna", lang="en"))
        self.assertIn("Titkos Tamás", hanna)
        self.assertIn("ops \u203a hr \u203a secret.txt", hanna)
        import pdffont
        with patch.object(pdffont, "FONT_DIRS", []):
            [pdf] = dossier("lars", fmt="pdf")
        content = base64.b64decode(pdf["content_b64"])
        self.assertTrue(content.startswith(b"%PDF"))
        # the footer in the dossier's language (AH1)
        self.assertIn(b"(Oldal 1 / ", content)
        status, out = self.call("/api/v1/ui/graph/dossier", {"id": "nope"}, user="lars")
        self.assertEqual(404, status, out)
        status, out = self.call("/api/v1/ui/graph/dossier", {"id": "x", "format": "exe"},
                                user="lars")
        self.assertEqual(400, status, out)

    def test_analyst_mode_orchestrates_and_asks_back(self):
        import llm

        service = self.service

        def echo(query, contexts, **_kw):
            return "\n".join(c.get("text") or "" for c in contexts) or "NO-CONTEXT", "echo"

        plans = []

        def planner(system, user, **kw):
            plans.append(user)
            return plans_out.pop(0), 0, 0

        plans_out = [
            '{"action": "tools", "calls": [{"tool": "relations", "args": '
            '{"entity": "Kovács János"}}], "search": "Kovács János kapcsolatai"}',
            '{"action": "clarify", "question": "Melyik időszakra gondol?"}',
            '{"action": "tools", "calls": [{"tool": "timeline", "args": '
            '{"entity": "Kovács János"}}], "search": "Kovács János 2025"}',
        ]
        with patch.object(service, "APP_MODE", service.APP_ANALYST), \
                patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", planner), \
                patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False):
            status, out = self.call("/api/v1/status", {})
            self.assertEqual("analyst", out["app"]["mode"])
            self.assertTrue(out["app"]["orchestrator"])
            status, out = self.call("/api/v1/ui/query", {"query": "x", "action": "summary"},
                                    user="lars")
            self.assertEqual(403, status)
            status, out = self.call("/api/v1/ui/files/children", {}, user="lars")
            self.assertEqual(403, status)

            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Kikkel áll kapcsolatban Kovács János?"},
                                    user="lars")
            self.assertEqual(200, status, out)
            self.assertEqual("relations", out["graph"]["calls"][0]["tool"])
            self.assertTrue(any("Kovács János" in s["question"] for s in out["suggestions"]),
                            out["suggestions"])
            self.assertIsInstance(out["observations"], list)
            self.assertRegex(out["answer"], r"Kovács János -- \w+ -- Nagy Éva|"
                                            r"Nagy Éva -- \w+ -- Kovács János")
            self.assertNotIn("Titkos", json.dumps(out, ensure_ascii=False))

            status, out = self.call("/api/v1/ui/query", {"query": "És mikor?"}, user="lars")
            self.assertEqual((200, True), (status, out.get("clarify")), out)
            self.assertTrue(out["answer"].startswith("Melyik időszakra gondol?"))
            status, out = self.call("/api/v1/ui/query", {"query": "2025-ben"}, user="lars")
            self.assertEqual(200, status, out)
            self.assertIn("ASSISTANT: Melyik időszakra gondol?", plans[-1])
            self.assertEqual("timeline", out["graph"]["calls"][0]["tool"])

    def export_investigation(self, user, body):
        payload = dict({"start": "Kovács János", "levels": 2, "lang": "hu"}, **body)
        return self.call("/api/v1/ui/graph/investigation/export", payload, user=user)

    def test_investigation_table_exports_as_xlsx_within_the_callers_access(self):
        import io
        import zipfile

        import llm
        import purpose
        import querylog

        service = self.service
        logdir = tempfile.TemporaryDirectory()
        self.addCleanup(logdir.cleanup)

        def echo(query, contexts, **_kw):
            return "\n".join(c.get("text") or "" for c in contexts) or "NO-CONTEXT", "echo"

        def planner(system, user, **kw):
            return ('{"action": "tools", "calls": [{"tool": "investigate", "args": '
                    '{"start": "Kovács János", "levels": 2}}], "search": "Kovács János"}'), 0, 0

        def sheet(out):
            book = zipfile.ZipFile(io.BytesIO(base64.b64decode(out["content_b64"])))
            return {n: book.read(n).decode("utf-8") for n in book.namelist()}

        # The fake extraction knows only MET: the investigation follows it here.
        with patch.object(service, "APP_MODE", service.APP_ANALYST), \
                patch.object(service, "INVESTIGATE_RELATIONS", ["MET"]), \
                patch.object(service, "INVESTIGATE_VIA", []), \
                patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", planner), \
                patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False):
            status, out = self.call("/api/v1/ui/query", {"query": "Kovács János vizsgálata"},
                                    user="lars")
            self.assertEqual(200, status, out)
            [inv] = out["graph"]["investigations"]
            self.assertEqual((["Kovács János", "Nagy Éva"], [DRIVE]),
                             ([r["name"] for r in inv["rows"]], inv["drives"]))

            status, out = self.export_investigation("lars", {"drives": inv["drives"],
                                                             "audit_id": "aud-1"})
            self.assertEqual(200, status, out)
            self.assertEqual(("xlsx", 2, False), (out["format"], out["rows"], out["truncated"]))
            self.assertTrue(out["name"].startswith("vizsgalat_Kovács_János_"), out["name"])
            self.assertTrue(out["name"].endswith(".xlsx"))
            files = sheet(out)
            table = files["xl/worksheets/sheet1.xml"]
            for text in ("Kapcsolódás útja", "Nagy Éva", "ops \u203a reports \u203a note.txt",
                         "aud-1"):
                self.assertIn(text, table + files["xl/worksheets/sheet2.xml"])
            blob = "".join(files.values())
            self.assertNotIn("Titkos", blob)
            self.assertNotIn(HIDDEN, blob)
            status, out = self.export_investigation("hanna", {"lang": "en"})
            self.assertEqual(200, status, out)
            self.assertIn("Titkos Tamás", "".join(sheet(out).values()))
            self.assertIn("ops \u203a hr \u203a secret.txt", "".join(sheet(out).values()))

            # Purpose binding: no purpose, no export; with one, a query-log entry.
            with patch.object(service, "PURPOSE",
                              purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                    patch.object(service, "QUERY_LOG", querylog.QueryLog(logdir.name)):
                status, out = self.export_investigation("lars", {})
                self.assertEqual((428, "purpose_required"), (status, out["error"]))
                status, out = self.export_investigation("lars", {"case_ref": "BV-2026/7"})
                self.assertEqual(200, status, out)
                self.assertIn("BV-2026/7", sheet(out)["xl/worksheets/sheet2.xml"])
                # Saved through the generated-file path: no ws-fs channel here, so
                # the stored copy is offered for download.
                status, saved = self.export_investigation(
                    "lars", {"case_ref": "BV-2026/7", "deliver": "drive"})
                self.assertEqual((200, False, True, 2), (status, saved["transferred"],
                                                         saved["stored"], saved["rows"]), saved)
            request = urllib.request.Request(
                "http://127.0.0.1:%d%s" % (self.server.server_port, saved["download"]),
                headers={"VVS-Drive": b64(DRIVE + "/"), "VVS-User": "lars"})
            with urllib.request.urlopen(request, timeout=30) as response:
                self.assertIn("spreadsheetml", response.headers["Content-Type"])
                self.assertIn(b"Nagy \xc3\x89va", zipfile.ZipFile(io.BytesIO(
                    response.read())).read("xl/worksheets/sheet1.xml"))
            name, = os.listdir(logdir.name)
            path = os.path.join(logdir.name, name)
            with open(path, encoding="utf-8") as handle:
                records = [json.loads(line) for line in handle]
            self.assertEqual(["export:investigation"] * 2, [r["kind"] for r in records])
            self.assertEqual(("lars", "BV-2026/7", [PUBLIC]),
                             (records[0]["user"], records[0]["case_ref"],
                              records[0]["result"]["sources"]))
            # The starting point is personal data: kept as a hash unless the
            # box keeps question texts (ADAPTER_QUERY_LOG_TEXT=on).
            self.assertEqual(querylog.question_hash(json.dumps(
                {"audit_id": None, "levels": 2, "rows": 2, "start": "Kovács János"},
                ensure_ascii=False, sort_keys=True)), records[0]["question_sha256"])
            self.assertNotIn("question", records[0])
            self.assertEqual((True, 2, None), querylog.verify(path))

            # Refusals: a drive outside the grant, a hidden-only start, bad input.
            status, _ = self.export_investigation("lars", {"drives": ["/storage/drives/hr/"]})
            self.assertEqual(403, status)
            status, _ = self.export_investigation("lars", {"start": "Titkos Tamás"})
            self.assertEqual(404, status)
            for bad in ({"levels": 9}, {"start": ""}, {"deliver": "mail"}):
                status, _ = self.export_investigation("lars", bad)
                self.assertEqual(400, status, bad)
            with patch.object(service, "INVESTIGATE_RELATIONS", ["NO_SUCH"]):
                status, _ = self.export_investigation("lars", {})
                self.assertEqual(409, status)
            # AJ6: client text may be saved as a workbook (answer_xlsx.py); it carries
            # only what the client sent, nothing of the investigation.
            status, _ = self.call("/api/v1/ui/save", {"name": "x", "text": "a",
                                                      "format": "xlsx"}, user="lars")
            self.assertEqual(200, status)

    def investigation_graph(self, user, body):
        payload = dict({"start": "Kovács János", "levels": 2}, **body)
        return self.call("/api/v1/ui/graph/investigation/graph", payload, user=user)

    def test_investigation_subgraph_within_the_callers_access(self):
        import purpose
        import querylog

        service = self.service
        logdir = tempfile.TemporaryDirectory()
        self.addCleanup(logdir.cleanup)
        with patch.object(service, "INVESTIGATE_RELATIONS", ["MET"]), \
                patch.object(service, "INVESTIGATE_VIA", []):
            status, out = self.investigation_graph("lars", {"drives": [DRIVE]})
            self.assertEqual(200, status, out)
            # The /query/neighborhood shape the Relationships view draws.
            self.assertEqual({"Kovács János", "Nagy Éva"}, {n["label"] for n in out["nodes"]})
            ids = {n["id"] for n in out["nodes"]}
            [edge] = out["edges"]
            self.assertEqual(("MET", True), (edge["type"], {edge["a"], edge["b"]} <= ids))
            self.assertEqual({PUBLIC}, {d["source_path"] for d in out["documents"].values()})
            self.assertEqual(set(out["documents"]), {ev["doc_id"] for ev in edge["evidence"]})
            with patch.object(graph, "COMPACT_ABOVE", 0):
                status, small = self.investigation_graph("lars", {"drives": [DRIVE],
                                                                  "compact": True})
            self.assertEqual((200, True, out["documents"]),
                             (status, small.get("compact"), small["documents"]), small)
            self.assertEqual({""}, {ev["quote"] for e in small["edges"] for ev in e["evidence"]})
            self.assertEqual([("Kovács János", 0), ("Nagy Éva", 1)],
                             [(r["name"], r["level"]) for r in out["rows"]])
            self.assertEqual(("Kovács János", 2, False),
                             (out["start"], out["levels"], out["truncated"]))
            blob = json.dumps(out, ensure_ascii=False)
            self.assertNotIn("Titkos", blob)
            self.assertNotIn(HIDDEN, blob)
            # Another caller who may see the hidden folder gets that link too.
            status, out = self.investigation_graph("hanna", {})
            self.assertEqual(200, status, out)
            self.assertIn("Titkos Tamás", {n["label"] for n in out["nodes"]})
            self.assertEqual(2, len(out["edges"]))
            self.assertIn(HIDDEN, {d["source_path"] for d in out["documents"].values()})

            # Purpose binding and the query log, as for the export.
            with patch.object(service, "PURPOSE",
                              purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                    patch.object(service, "QUERY_LOG", querylog.QueryLog(logdir.name)):
                status, out = self.investigation_graph("lars", {})
                self.assertEqual((428, "purpose_required"), (status, out["error"]))
                status, out = self.investigation_graph("lars", {"case_ref": "BV-2026/8",
                                                                "audit_id": "aud-2"})
                self.assertEqual(200, status, out)
            name, = os.listdir(logdir.name)
            path = os.path.join(logdir.name, name)
            with open(path, encoding="utf-8") as handle:
                [record] = [json.loads(line) for line in handle]
            self.assertEqual(("graph:investigation", "lars", "BV-2026/8", [PUBLIC]),
                             (record["kind"], record["user"], record["case_ref"],
                              record["result"]["sources"]))
            self.assertEqual(querylog.question_hash(json.dumps(
                {"audit_id": "aud-2", "edges": 1, "levels": 2, "nodes": 2, "rows": 2,
                 "start": "Kovács János"}, ensure_ascii=False, sort_keys=True)),
                record["question_sha256"])
            self.assertNotIn("question", record)

            # Refusals: a drive outside the grant, a hidden-only start, bad input.
            status, _ = self.investigation_graph("lars", {"drives": ["/storage/drives/hr/"]})
            self.assertEqual(403, status)
            status, _ = self.investigation_graph("lars", {"start": "Titkos Tamás"})
            self.assertEqual(404, status)
            for bad in ({"levels": 9}, {"start": ""}, {"start": ["x"]}):
                status, _ = self.investigation_graph("lars", bad)
                self.assertEqual(400, status, bad)
            with patch.object(service, "INVESTIGATE_RELATIONS", ["NO_SUCH"]):
                status, _ = self.investigation_graph("lars", {})
                self.assertEqual(409, status)

    def summaries(self, user, body):
        payload = dict({"start": "Kovács János", "levels": 1, "lang": "hu"}, **body)
        return self.call("/api/v1/ui/graph/investigation/summaries", payload, user=user)

    def finished(self, user, job_id):
        deadline = time.time() + 60
        while time.time() < deadline:
            status, out = self.call("/api/v1/ui/poll", {"job_id": job_id, "timeout": 5},
                                    user=user)
            if out.get("status") != "pending":
                return status, out
        self.fail("the summary job did not finish")

    def test_person_summaries_run_as_a_job_within_the_callers_access(self):
        import deep
        import llm
        import purpose
        import querylog

        service = self.service
        logdir = tempfile.TemporaryDirectory()
        self.addCleanup(logdir.cleanup)
        written = []

        def model(system, user, **kw):
            if system == deep.MAP_SYSTEM:
                excerpts = user.split("EXCERPTS:\n", 1)[1].split("\n\n")
                return json.dumps({"findings": [
                    {"excerpt": i, "quote": part.split("\n", 1)[1].split(" a ")[0],
                     "note": "találkozó"} for i, part in enumerate(excerpts, 1)]}), 0, 0
            written.append(user)
            return "Az irat szerint találkozott [1].", 0, 0

        with patch.object(service, "INVESTIGATE_RELATIONS", ["MET"]), \
                patch.object(service, "INVESTIGATE_VIA", []), \
                patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", model):
            status, out = self.summaries("lars", {"drives": [DRIVE], "audit_id": "aud-3"})
            self.assertEqual(202, status, out)
            self.assertEqual((2, 2), (out["people"], out["summarised"]))
            status, done = self.finished("lars", out["job_id"])
            self.assertEqual((200, "done"), (status, done["status"]), done)
            self.assertIn("### Kovács János", done["answer"])
            self.assertIn("### Nagy Éva", done["answer"])
            self.assertIn("Az irat szerint találkozott [#1].", done["answer"])
            self.assertIn("Adatkontroll & Audit Info", done["answer"])
            self.assertEqual({PUBLIC}, {c["path"] for c in done["citations"]})
            self.assertEqual(["Kovács János", "Nagy Éva"],
                             [r["name"] for r in done["graph"]["investigations"][0]["rows"]])
            self.assertEqual([DRIVE], [d.rstrip("/") for d in
                                       done["graph"]["investigations"][0]["drives"]])
            blob = json.dumps(done, ensure_ascii=False)
            self.assertNotIn("Titkos", blob)
            self.assertNotIn(HIDDEN, blob)
            self.assertNotIn("Titkos", "".join(written))
            # It is a background task of the caller, named after the start.
            request = urllib.request.Request(
                "http://127.0.0.1:%d/api/v1/ui/jobs" % self.server.server_port,
                headers={"VVS-Drive": b64(DRIVE + "/"), "VVS-User": "lars"})
            with urllib.request.urlopen(request, timeout=30) as response:
                jobs = json.loads(response.read().decode("utf-8"))
            self.assertIn(("Összefoglaló személyenként: Kovács János", "done"),
                          [(j["query"], j["status"]) for j in jobs["jobs"]])
            # A caller who may see the hidden folder reads it too.
            status, out = self.summaries("hanna", {})
            self.assertEqual(202, status, out)
            status, done = self.finished("hanna", out["job_id"])
            self.assertEqual(200, status, done)
            self.assertEqual({PUBLIC, HIDDEN}, {c["path"] for c in done["citations"]},
                             done["person_summaries"])
            self.assertIn("### Titkos Tamás", done["answer"])
            # The client may narrow to people of the table, never widen.
            first = done["graph"]["investigations"][0]["rows"][0]
            status, out = self.summaries("hanna", {"ids": [first["id"], "no-such-row"]})
            self.assertEqual((202, 1), (status, out["people"]), out)
            status, done = self.finished("hanna", out["job_id"])
            self.assertEqual(1, done["answer"].count("### "))

            # Purpose binding and the query log of what was read.
            with patch.object(service, "PURPOSE",
                              purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                    patch.object(service, "QUERY_LOG", querylog.QueryLog(logdir.name)):
                status, out = self.summaries("lars", {})
                self.assertEqual((428, "purpose_required"), (status, out["error"]))
                status, out = self.summaries("lars", {"case_ref": "BV-2026/9",
                                                      "audit_id": "aud-4"})
                self.assertEqual(202, status, out)
                status, done = self.finished("lars", out["job_id"])
                self.assertEqual(200, status, done)
            name, = os.listdir(logdir.name)
            with open(os.path.join(logdir.name, name), encoding="utf-8") as handle:
                [record] = [json.loads(line) for line in handle]
            self.assertEqual(("summary:investigation", "lars", "BV-2026/9", [PUBLIC], 200),
                             (record["kind"], record["user"], record["case_ref"],
                              record["result"]["sources"], record["result"]["status"]))
            self.assertEqual(querylog.question_hash(json.dumps(
                {"audit_id": "aud-4", "ids": None, "levels": 1, "people": 2, "rows": 2,
                 "start": "Kovács János"}, ensure_ascii=False, sort_keys=True)),
                record["question_sha256"])

            # Refusals: a drive outside the grant, a hidden-only start, people not
            # in the table, bad input, no investigation in the profile.
            status, _ = self.summaries("lars", {"drives": ["/storage/drives/hr/"]})
            self.assertEqual(403, status)
            status, _ = self.summaries("lars", {"start": "Titkos Tamás"})
            self.assertEqual(404, status)
            status, _ = self.summaries("lars", {"ids": ["no-such-row"]})
            self.assertEqual(404, status)
            for bad in ({"levels": 9}, {"start": ""}, {"ids": "x"}, {"ids": [3]}):
                status, _ = self.summaries("lars", bad)
                self.assertEqual(400, status, bad)
            with patch.object(service, "INVESTIGATE_RELATIONS", ["NO_SUCH"]):
                status, _ = self.summaries("lars", {})
                self.assertEqual(409, status)

    def test_analyst_counts_then_replans_with_the_results(self):
        import llm

        service = self.service
        prompts = []
        plans_out = [
            '{"action": "tools", "more": true, "calls": [{"tool": "count", "args": '
            '{"relation": "MET", "group_by": "entity"}}], "search": "találkozók"}',
            '{"action": "tools", "calls": [{"tool": "relations", "args": '
            '{"entity": "Kovács János"}}]}',
        ]

        def planner(system, user, **kw):
            prompts.append((system, user))
            return plans_out.pop(0), 0, 0

        def echo(query, contexts, **_kw):
            return "\n".join(c.get("text") or "" for c in contexts) or "NO-CONTEXT", "echo"

        with patch.object(service, "APP_MODE", service.APP_ANALYST), \
                patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", planner), \
                patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False):
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Ki találkozott a legtöbbször másokkal?"},
                                    user="lars")
        self.assertEqual(200, status, out)
        self.assertIn("MET =", prompts[0][0])  # the profile vocabulary reaches the planner
        self.assertIn("RESULTS SO FAR", prompts[1][1])
        self.assertIn("Kovács János", prompts[1][1])
        self.assertEqual([("count", 1), ("relations", 2)],
                         [(c["tool"], c["round"]) for c in out["graph"]["calls"]])
        self.assertIn("Kovács János --", out["answer"])
        self.assertNotIn("Titkos", json.dumps(out, ensure_ascii=False))
        self.assertNotIn("Titkos", "".join(u for _, u in prompts))

    def test_empty_cross_document_result_shows_the_merge_caveat(self):
        import llm
        import orchestrator

        service = self.service
        plan = ('{"action": "tools", "calls": [{"tool": "sequence", "args": {"first": "MET", '
                '"then": "MET", "within_days": 0, "from": "1900", "to": "1900"}}], '
                '"search": "Kovács János találkozói"}')
        with patch.object(service, "APP_MODE", service.APP_ANALYST), \
                patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_chat", return_value=(plan, 0, 0)), \
                patch.object(llm, "generate",
                             lambda *a, **k: ("Nincs ilyen.", "echo")), \
                patch.object(llm, "TITLES", False), \
                patch.object(orchestrator.Run, "_pending", return_value=4):
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Ki találkozott Kovács Jánossal egymás után?"},
                                    user="lars")
        self.assertEqual(200, status, out)
        self.assertEqual(0, out["graph"]["calls"][0]["facts"])
        self.assertRegex(out["answer"], r"^Nincs ilyen\.\n\n> .*\b4\b.*\n\n---\n")

    def test_a_full_reading_reads_every_visible_passage_in_the_heavy_slot(self):
        import deep
        import llm

        service = self.service
        plan = ('{"action": "tools", "calls": [{"tool": "read_all", "args": '
                '{"terms": ["Kovács János"]}}], "search": "Kovács János"}')
        prompts = []

        def model(system, user, **kw):
            prompts.append((system, user))
            if system == deep.MAP_SYSTEM:
                return ('{"findings": [{"excerpt": 1, "quote": "Kovács János és Nagy Éva", '
                        '"note": "Nagy Évával találkozott."}]}'), 0, 0
            return plan, 0, 0

        def echo(query, contexts, **_kw):
            return "\n".join(c.get("text") or "" for c in contexts), "echo"

        with patch.object(service, "APP_MODE", service.APP_ANALYST), \
                patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", model), \
                patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False):
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Sorold fel, hol szerepel Kovács János!"},
                                    user="lars")
            self.assertEqual(200, status, out)
            self.assertEqual((1, 1, 1, False), (out["deep"]["read"], out["deep"]["documents"],
                                                out["deep"]["findings"], out["deep"]["partial"]))
            self.assertIn("1 r\u00e9szlet 1 dokumentumb\u00f3l", out["answer"])
            self.assertIn("\n\n> Teljes \u00e1tn\u00e9z\u00e9s:", out["answer"])  # shown as is
            self.assertIn("Nagy Évával találkozott.", out["answer"])
            self.assertIn("read_all", prompts[0][0])  # offered in the first round
            self.assertNotIn("Titkos", json.dumps(out, ensure_ascii=False))
            self.assertNotIn("Titkos", "".join(u for _, u in prompts))
            # As a job: the phase reaches the job record.
            status, sub = self.call("/api/v1/ui/ask",
                                    {"query": "Sorold fel, hol szerepel Kovács János!"},
                                    user="lars")
            self.assertEqual(202, status, sub)
            status, done = self.call("/api/v1/ui/poll", {"job_id": sub["job_id"], "timeout": 20},
                                     user="lars")
            self.assertEqual((200, "done"), (status, done.get("status")), done)
            status, job = self.call("/api/v1/ui/jobs/get", {"job_id": sub["job_id"]},
                                    user="lars")
            self.assertEqual(("write", 1, 1), (job["job"]["progress_phase"],
                                               job["job"]["progress_done"],
                                               job["job"]["progress_total"]))

    def test_analyst_analyses_one_named_file_in_full(self):
        import deep
        import llm

        service = self.service
        prompts, generated = [], []

        def model(system, user, **kw):
            prompts.append((system, user))
            if system == deep.SECTION_SYSTEM:
                return ('{"findings": [{"excerpt": 1, "quote": "Kovács János és Nagy Éva", '
                        '"note": "Találkoztak."}]}'), 0, 0
            name = "secret.txt" if "secret" in user else "note.txt"
            return ('{"action": "tools", "calls": [{"tool": "analyze_document", "args": '
                    '{"file": "%s"}}], "search": "elemzés"}' % name), 0, 0

        def echo(query, contexts, **kw):
            generated.append(kw.get("task"))
            # An analysis shorter than ANALYZE_MIN_ANSWER_CHARS counts as starved.
            return ("\n".join(c.get("text") or "" for c in contexts) or "NO-CONTEXT") + \
                "\n" + "." * 130, "echo"

        with patch.object(service, "APP_MODE", service.APP_ANALYST), \
                patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", model), \
                patch.object(llm, "generate", echo), patch.object(llm, "TITLES", False):
            # Small enough for one call: the whole file is the context.
            status, out = self.call("/api/v1/ui/query", {"query": "Elemezd a note.txt fájlt!"},
                                    user="lars")
            self.assertEqual(200, status, out)
            self.assertIn(DOCS[PUBLIC], out["answer"])
            self.assertEqual(["analyze"], generated)
            self.assertIn("analyze_document", prompts[0][0])
            # Over the window: read in parts inside the heavy slot.
            with patch.object(service, "ANALYZE_MAX_CHARS", 10):
                status, out = self.call("/api/v1/ui/query",
                                        {"query": "Elemezd a note.txt fájlt!"}, user="lars")
            self.assertEqual(200, status, out)
            self.assertEqual(("document", 1, False), (out["deep"]["kind"], out["deep"]["read"],
                                                      out["deep"]["partial"]))
            self.assertIn("Találkoztak.", out["answer"])
            self.assertIn("\n\n> Teljes lefedetts\u00e9g\u0171 elemz\u00e9s", out["answer"])
            # A file the caller may not see is never read, by name or otherwise.
            status, out = self.call("/api/v1/ui/query",
                                    {"query": "Elemezd a secret.txt fájlt!"}, user="lars")
            self.assertEqual(200, status, out)
            self.assertNotIn("Titkos", json.dumps(out, ensure_ascii=False))
            self.assertNotIn("Titkos", "".join(u for _, u in prompts))
            # The citation button: analyze is the one action the analyst box takes.
            status, out = self.call("/api/v1/ui/query", {"query": "Teljes elemzés",
                                                         "action": "analyze",
                                                         "files": [PUBLIC]}, user="lars")
            self.assertEqual(200, status, out)
            self.assertEqual("analyze", out["action"])
            self.assertIn(DOCS[PUBLIC], out["answer"])
            status, out = self.call("/api/v1/ui/query", {"query": "Teljes elemzés",
                                                         "action": "analyze",
                                                         "files": [HIDDEN]}, user="lars")
            self.assertNotIn("Titkos", json.dumps(out, ensure_ascii=False))

    def test_graph_queries_and_exports_carry_their_purpose(self):
        import purpose
        import querylog

        service = self.service
        logdir = tempfile.TemporaryDirectory()
        self.addCleanup(logdir.cleanup)
        with patch.object(service, "PURPOSE", purpose.settings({"ADAPTER_PURPOSE": "required"})), \
                patch.object(service, "QUERY_LOG", querylog.QueryLog(logdir.name)):
            status, out = self.query("lars", "find", text="Kovács", types=["person"])
            self.assertEqual((428, "purpose_required"), (status, out["error"]))
            status, out = self.call("/api/v1/ui/graph/query",
                                    {"query": "find", "case_ref": "BV-2026/7",
                                     "params": {"text": "Kovács", "types": ["person"]}},
                                    user="lars")
            self.assertEqual(200, status, out)
            status, out = self.call("/api/v1/ui/graph/review/list", {}, user="lars")
            self.assertEqual(428, status)
            # Status is not content: it needs no purpose.
            status, _ = self.call("/api/v1/ui/graph/status", {}, user="lars")
            self.assertEqual(200, status)
        name, = os.listdir(logdir.name)
        path = os.path.join(logdir.name, name)
        with open(path, encoding="utf-8") as handle:
            record, = [json.loads(line) for line in handle]
        self.assertEqual(("lars", "graph:find", "BV-2026/7"),
                         (record["user"], record["kind"], record["case_ref"]))
        self.assertEqual([PUBLIC], record["result"]["sources"])
        self.assertEqual((True, 1, None), querylog.verify(path))

    def test_profile_suggestions_are_for_graph_administrators(self):
        for path in ("/api/v1/ui/graph/profile/suggest", "/api/v1/ui/graph/profile/suggest/apply"):
            status, _ = self.call(path, {}, user="lars")
            self.assertEqual(403, status, path)
        status, out = self.call("/api/v1/ui/graph/profile/suggest", {}, user="hanna")
        self.assertEqual((200, [], "unused"), (status, out["items"], out["model"]))
        _, prof = self.call("/api/v1/ui/graph/profile/get", {}, user="hanna")
        item = {"kind": "relation", "action": "new", "id": "ACQUAINTANCE_OF",
                "labels": {"en": "Acquaintance of", "hu": "Ismerőse"}, "from": ["person"],
                "to": ["person"], "variants": ["ismerőse"]}
        status, out = self.call("/api/v1/ui/graph/profile/suggest/apply", {"items": [item]},
                                user="hanna")
        self.assertEqual((200, prof["profile"]["version"] + 1), (status, out["profile"]["version"]))
        self.assertIn("ACQUAINTANCE_OF", [r["id"] for r in out["profile"]["relation_types"]])
        # Not saved: the administrator saves it through profile/set.
        _, again = self.call("/api/v1/ui/graph/profile/get", {}, user="hanna")
        self.assertEqual(prof["profile"]["version"], again["profile"]["version"])
        status, out = self.call("/api/v1/ui/graph/profile/suggest/apply",
                                {"items": [dict(item, id="MET")]}, user="hanna")
        self.assertEqual(400, status)

    def test_a_graph_admin_learns_a_new_source_from_a_sample_file(self):
        """E28b: inspect, learn (the model's answer carries no cell), apply,
        save as the next version, import with it; aliases for a renamed column."""
        paths = ("inspect", "learn", "learn/apply", "aliases/apply")
        for path in paths:
            status, _ = self.call("/api/v1/ui/graph/import/" + path, {}, user="lars")
            self.assertEqual(403, status, path)
        text = ("Sorszám;Látogató neve;Fogvatartott neve;Látogatás napja\n"
                "L-1;Lator Laura;Fogoly Ferenc;2026-03-12\n")
        file = {"filename": "latogatasok.csv",
                "content_b64": base64.b64encode(text.encode("utf-8")).decode("ascii")}
        status, out = self.call("/api/v1/ui/graph/import/inspect", file, user="hanna")
        self.assertEqual((200, None), (status, out["best"]), out)
        status, draft = self.call("/api/v1/ui/graph/import/learn", file, user="hanna")
        self.assertEqual((200, "used"), (status, draft["model"]), draft)
        self.assertNotIn("Lator Laura", json.dumps(draft, ensure_ascii=False))
        self.assertEqual([("VISITED", "Látogató neve", "Fogvatartott neve", "Látogatás napja")],
                         [(r["type"], r["from"], r["to"], r["start"])
                          for r in draft["relations"]])
        status, applied = self.call("/api/v1/ui/graph/import/learn/apply",
                                    {"draft": draft, "name": "Látogatások"}, user="hanna")
        self.assertEqual(200, status, applied)
        status, saved = self.call("/api/v1/ui/graph/profile/set",
                                  {"profile": applied["profile"]}, user="hanna")
        self.assertEqual(200, status, saved)
        body = dict(file, source=applied["source"]["id"], as_of="2026-11-20",
                    folder=DRIVE + "/hr", wait=60)
        status, out = self.call("/api/v1/ui/graph/import", body, user="hanna")
        self.assertEqual((200, 1), (status, out["import"]["stats"]["created"]), out)
        status, out = self.call("/api/v1/ui/graph/import/aliases/apply",
                                {"source": applied["source"]["id"],
                                 "aliases": {"Sorszám": "Azonosító"}}, user="hanna")
        self.assertEqual((200, [{"column": "Sorszám", "alias": "Azonosító"}]),
                         (status, out["changes"]), out)
        status, out = self.call("/api/v1/ui/graph/import/learn/apply",
                                {"draft": {}, "name": "x"}, user="hanna")
        self.assertEqual(400, status, out)
        # AH12: the refusal's code and column reach the UI, which words them.
        refused = json.loads(json.dumps(draft))
        next(c for c in refused["columns"] if c["column"] == "Látogatás napja").update(
            role="registry_number", of="")
        status, out = self.call("/api/v1/ui/graph/import/learn/apply",
                                {"draft": refused, "name": "x"}, user="hanna")
        self.assertEqual((400, "choose_person", "Látogatás napja"),
                         (status, out.get("code"), out.get("column")), out)

    def test_a_profile_change_is_reprocessed_from_the_file_source(self):
        import reprocess

        service = self.service
        source = tempfile.TemporaryDirectory()
        self.addCleanup(source.cleanup)
        for path, text in DOCS.items():
            local = os.path.join(source.name, path[len("/storage/drives/"):])
            os.makedirs(os.path.dirname(local), exist_ok=True)
            with open(local, "w", encoding="utf-8") as handle:
                handle.write(text)
        runner = reprocess.Reprocessor(service.GRAPH, self.forward, service._reprocess_fetch,
                                       idle_wait=0.05)
        with patch.object(service, "REPROCESS_SOURCE_DIR", source.name), \
                patch.object(service, "REPROCESS", runner):
            status, out = self.call("/api/v1/ui/graph/reprocess/status", {}, user="lars")
            self.assertEqual((200, 0, False, "local"), (status, out["stale_total"],
                                                         out["can_start"], out["source"]))
            _, prof = self.call("/api/v1/ui/graph/profile/get", {}, user="hanna")
            newer = json.loads(json.dumps(prof["profile"]))
            newer["version"] += 1
            # A change of the extraction rules (a structured source alone would not do).
            newer["relation_types"][-1]["synonyms"] = newer["relation_types"][-1]["synonyms"] \
                + ["része"]
            status, _ = self.call("/api/v1/ui/graph/profile/set", {"profile": newer}, user="hanna")
            self.assertEqual(200, status)
            # Counts cover only what the caller may see.
            self.assertEqual(1, self.call("/api/v1/ui/graph/reprocess/status", {},
                                          user="lars")[1]["stale_total"])
            self.assertEqual(2, self.call("/api/v1/ui/graph/reprocess/status", {},
                                          user="hanna")[1]["stale_total"])
            status, _ = self.call("/api/v1/ui/graph/reprocess/start", {}, user="lars")
            self.assertEqual(403, status)
            status, out = self.call("/api/v1/ui/graph/reprocess/start",
                                    {"path_prefix": "/storage/drives/other"}, user="hanna")
            self.assertEqual(403, status)
            status, out = self.call("/api/v1/ui/graph/reprocess/start", {}, user="hanna")
            self.assertEqual((200, 2), (status, out["run"]["total"]))
            self.assertTrue(runner.wait(30))
            self.settle()
            _, out = self.call("/api/v1/ui/graph/reprocess/status", {}, user="hanna")
            self.assertEqual((0, "done", 2), (out["stale_total"], out["run"]["state"],
                                              out["run"]["sent"]))
            self.assertTrue(out["current"].startswith("%s@%s/e" % (newer["id"], newer["version"])))
        self.assertEqual({"Kovács János"}, self.people("lars", "Kovács"))
        self.assertNotIn("Titkos", json.dumps(self.call("/api/v1/ui/graph/reprocess/status", {},
                                                        user="lars")[1], ensure_ascii=False))

    def test_synced_files_the_graph_never_got_are_caught_up(self):
        import corpus
        import reprocess

        service = self.service
        source = tempfile.TemporaryDirectory()
        self.addCleanup(source.cleanup)
        for path, text in DOCS.items():
            local = os.path.join(source.name, path[len("/storage/drives/"):])
            os.makedirs(os.path.dirname(local), exist_ok=True)
            with open(local, "w", encoding="utf-8") as handle:
                handle.write(text)
        corpus_id = corpus.corpus_id_of_path(HIDDEN)
        raw = DOCS[HIDDEN].encode()
        _, check = self.call("/api/v1/index/upsert/file/check",
                             {"path": HIDDEN, "size": len(raw), "mtime": 1700000001,
                              "head": base64.b64encode(raw[:64]).decode()})
        status, done = self.call("/api/v1/index/upsert/file/content/" + check["token"],
                                 raw=raw, extra={"Content-Type": "text/plain"})
        # The id the adapter gives a file it sends itself is the RAG's.
        self.assertEqual(corpus.doc_id_of(service.TENANT_ID, corpus_id, HIDDEN), done["doc_id"])
        self.settle()
        # The graph lost it (a full forward queue during a large sync, say).
        graph.GraphClient(self.graph_url).post("/graph/document/drop_tree",
                                               {"corpus_id": corpus_id, "path": HIDDEN})
        runner = reprocess.Reprocessor(service.GRAPH, self.forward, service._reprocess_fetch,
                                       idle_wait=0.05)
        with patch.object(service, "REPROCESS_SOURCE_DIR", source.name), \
                patch.object(service, "REPROCESS", runner):
            _, out = self.call("/api/v1/ui/graph/reprocess/status", {}, user="hanna")
            self.assertEqual((1, 0), (out["absent_total"], out["stale_total"]))
            # A file the caller may not see is not counted for them.
            self.assertEqual(0, self.call("/api/v1/ui/graph/reprocess/status", {},
                                          user="lars")[1]["absent_total"])
            self.assertEqual(set(), self.people("hanna", "Titkos"))
            status, out = self.call("/api/v1/ui/graph/reprocess/start", {}, user="hanna")
            self.assertEqual((200, 1), (status, out["run"]["total"]))
            self.assertTrue(runner.wait(30))
            self.settle()
            _, out = self.call("/api/v1/ui/graph/reprocess/status", {}, user="hanna")
            self.assertEqual((0, 1), (out["absent_total"], out["run"]["sent"]))
        self.assertIn("Titkos Tamás", self.people("hanna", "Titkos"))
        self.assertEqual(set(), self.people("lars", "Titkos"))

    def test_a_restart_makes_up_for_what_the_graph_never_got(self):
        import drivestore
        service = self.service
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = drivestore.DriveStore(temp.name, prefix="/storage/drives")
        store.make_dirs(DRIVE + "/reports")
        store.make_dirs(DRIVE + "/hr")
        for path, text in DOCS.items():
            with open(os.path.join(temp.name, "rooms", path[len("/storage/drives/"):]), "w",
                      encoding="utf-8", newline="") as handle:
                handle.write(text)
        client = graph.GraphClient(self.graph_url)
        # Lost with the queue: a file, and the delete of another.
        client.post("/graph/document/drop_tree", {
            "corpus_id": service.corpus.corpus_id_of_path(HIDDEN), "path": HIDDEN})
        gone = DRIVE + "/reports/gone.txt"
        self.sync_file(gone, "Nagy Éva és Kovács János találkozott.")
        self.settle()
        self.mirror.drop_tree(gone)
        with patch.object(service, "STORE", store), patch.object(service, "META_PATH", ""), \
                patch.object(service, "INTEGRATION", service.integration.MODE_STANDALONE):
            catchup = service._graph_catchup()
            catchup.idle_wait = 0.05
            counts = catchup.run()
        self.assertEqual((1, 0, 1), (counts["missing"], counts["changed"], counts["deleted"]))
        self.settle()
        listed = {p for _, p, _ in client.post("/graph/document/list", {})["documents"]}
        self.assertIn(HIDDEN, listed)
        self.assertNotIn(gone, listed)
        # It came back with its own rule.
        self.assertIn("Titkos Tamás", self.people("hanna", "Titkos"))
        self.assertEqual(set(), self.people("lars", "Titkos"))

    def test_unreadable_documents_are_listed_within_the_callers_view(self):
        for path in (DRIVE + "/reports/diagram.vsd", DRIVE + "/hr/org.vsd"):
            status, _ = self.call("/api/v1/index/upsert/file/check",
                                  {"path": path, "size": 10, "mtime": 1700000000, "head": ""})
            self.assertEqual(200, status)
        status, out = self.call("/api/v1/ui/index/skipped", {}, user="lars")
        self.assertEqual(200, status, out)
        self.assertEqual([DRIVE + "/reports/diagram.vsd"],
                         [d["source_path"] for d in out["documents"]])
        self.assertEqual({"unsupported_type": 1}, out["reasons"])
        self.assertNotIn("org.vsd", json.dumps(out))
        status, out = self.call("/api/v1/ui/index/skipped", {}, user="hanna")
        self.assertEqual(2, out["count"])

    def test_only_graph_admins_change_shared_state(self):
        status, out = self.call("/api/v1/ui/graph/profile/get", {}, user="lars")
        self.assertEqual((200, False), (status, out["can_edit"]))
        status, out = self.call("/api/v1/ui/graph/review/decide",
                                {"a": "x", "b": "y", "decision": "merge"}, user="lars")
        self.assertEqual(403, status)
        status, out = self.call("/api/v1/ui/graph/review/decide",
                                {"a": "x", "b": "y", "decision": "merge"}, user="hanna")
        self.assertEqual(404, status)  # admin, but no such pair in scope
        status, out = self.call("/api/v1/ui/graph/review/undo", {"a": "x", "b": "y"},
                                user="lars")
        self.assertEqual(403, status)

    def test_review_in_bulk_with_history_and_undo(self):
        status, review = self.call("/api/v1/ui/graph/review/list", {"q": "kovacs"}, user="hanna")
        self.assertEqual((200, 1, {"same name": 1}),
                         (status, review["total"], review["reasons"]), review)
        pair = {k: review["review"][0][k] for k in ("a", "b")}
        status, out = self.call("/api/v1/ui/graph/review/decide", {
            "decision": "merge", "pairs": [pair, {"a": "x", "b": "y"}]}, user="hanna")
        self.assertEqual((200, 1, 1), (status, out["done"], len(out["skipped"])), out)
        status, hist = self.call("/api/v1/ui/graph/review/history", {}, user="hanna")
        self.assertEqual(200, status, hist)
        [entry] = hist["history"]
        self.assertEqual(("merge", "hanna", True, True),
                         (entry["decision"], entry["by"], entry["undoable"], hist["can_undo"]))
        # lars sees only one of the two Kovács János: no history for him.
        status, hist = self.call("/api/v1/ui/graph/review/history", {}, user="lars")
        self.assertEqual((200, [], False), (status, hist["history"], hist["can_undo"]))
        status, out = self.call("/api/v1/ui/graph/review/undo", pair, user="hanna")
        self.assertEqual((200, "merge"), (status, out["undone"]), out)
        status, review = self.call("/api/v1/ui/graph/review/list", {}, user="hanna")
        self.assertEqual(1, review["total"])
        status, out = self.call("/api/v1/ui/graph/review/undo", pair, user="hanna")
        self.assertEqual(404, status)  # nothing left to undo


class ForwarderTest(unittest.TestCase):
    class Client:
        enabled = True

        def __init__(self):
            self.calls, self.fail = [], []

        def post(self, path, body):
            if self.fail:
                raise graph.GraphError(self.fail.pop(0), {"error": "busy"})
            self.calls.append((path, body))
            return {"ok": True}

    def make(self, **kw):
        self.client = self.Client()
        self.acl = {"restricted": False, "allow": [], "deny": [], "classification": 0}
        return graph.Forwarder(self.client, lambda p: self.acl, kw.get("max_bytes", 1000),
                               kw.get("max_file", 500), autostart=False)

    def test_busy_graph_keeps_order_and_acl_is_read_at_send_time(self):
        f = self.make()
        f.file("/d/a.txt", "c", "doc-a", b"abc")
        f.drop_tree("/d/old", "c", False)
        self.client.fail = [429]
        self.assertFalse(f.deliver_one())
        self.acl = dict(self.acl, restricted=True)
        while f.deliver_one():
            pass
        self.assertEqual(["/ingest/document", "/graph/document/drop_tree"],
                         [p for p, _ in self.client.calls])
        self.assertTrue(self.client.calls[0][1]["acl"]["restricted"])

    def test_a_long_acl_push_goes_in_parts_the_graph_accepts(self):
        f = self.make()
        entries = [{"path": "/d/%d.txt" % i, "acl": self.acl} for i in range(6001)]
        f.acl("c", entries)
        self.client.fail = [429]
        self.assertFalse(f.deliver_one())
        while f.deliver_one():
            pass
        sent = [body["entries"] for path, body in self.client.calls]
        self.assertLessEqual(max(map(len, sent)), 5000)
        self.assertEqual(entries, [e for part in sent for e in part])

    def test_delete_cancels_waiting_files_and_limits_hold(self):
        f = self.make()
        f.file("/d/x/a.txt", "c", "a", b"12")
        f.file("/d/y.txt", "c", "y", b"12")
        f.drop_tree("/d/x", "c", False)
        self.assertEqual(["y", None], [i.get("doc_id") for i in f.queue])
        self.assertFalse(f.file("/d/big.pdf", "c", "big", b"x" * 600))
        self.assertFalse(f.file("/d/movie.mp4", "c", "m", b"1"))
        self.assertEqual(1, f.stats()["counts"]["dropped"])
        self.assertEqual(1, f.stats()["counts"]["skipped_type"])


if __name__ == "__main__":
    unittest.main()
