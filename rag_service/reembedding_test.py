"""Server switches stage complete corpora without exposing mixed vectors."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
import uuid
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import access
import store
import sqlite_store
import config
import embeddings
from store import EmbeddingConflict, Reindexing


class FakeEmbeddingServer(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeHandler)
        self.calls = []
        self.block_at = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.fail = False
        self.width = 2
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        texts = body.get("input") or [body.get("prompt")]
        if isinstance(texts, str):
            texts = [texts]
        self.server.calls.append(list(texts))
        if self.server.block_at and len(self.server.calls) >= self.server.block_at:
            self.server.entered.set()
            self.server.release.wait(10)
        if self.server.fail:
            self.send_response(503)
            self.end_headers()
            return
        vectors = [[1.0] + [0.0] * (self.server.width - 1) for _ in texts]
        if self.path == "/v1/embeddings":
            out = {"data": [{"index": i, "embedding": v} for i, v in enumerate(vectors)]}
        elif self.path == "/api/embeddings":
            out = {"embedding": vectors[0]}
        else:
            out = {"embeddings": vectors}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        try:
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


class ReembeddingTest(unittest.TestCase):
    def setUp(self):
        self.directory = os.path.join(os.getcwd(), "reembed-test-" + uuid.uuid4().hex)
        os.mkdir(self.directory)
        self.path = os.path.join(self.directory, "index.db")
        self.server = FakeEmbeddingServer()
        self.stores = []
        self.env = patch.dict(os.environ, {"RAG_REEMBED": "auto", "VIVESEC_EMBED_API": "ollama"})
        self.env.start()
        self.patches = [patch.object(embeddings, "use_ollama_embed", return_value=True),
                        patch.object(config, "BACKEND", "ollama"),
                        patch.object(config, "EMBED_MODEL", "bge-m3"),
                        patch.object(config, "OLLAMA_URL", "http://127.0.0.1:%s" % self.server.server_port)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        self.server.release.set()
        for index in self.stores:
            index._reembed_stop.set()
            thread = index._reembed_thread
            if thread:
                thread.join(12)
                self.assertFalse(thread.is_alive())
            index._conn.close()
        self.server.shutdown()
        self.server.server_close()
        for p in reversed(self.patches):
            p.stop()
        self.env.stop()
        shutil.rmtree(self.directory)

    def open(self, api):
        os.environ["VIVESEC_EMBED_API"] = api
        index = sqlite_store.SqliteVecStore(self.path)
        self.stores.append(index)
        return index

    def close(self, index):
        index._reembed_stop.set()
        thread = index._reembed_thread
        if thread:
            thread.join(12)
            self.assertFalse(thread.is_alive())
        index._conn.close()
        self.stores.remove(index)

    def seed(self, api, n=1, corpus="drive", tenant="tenant"):
        index = self.open(api)
        for i in range(n):
            index.ingest_text(corpus, tenant, "/drive/%03d.txt" % i, "doc",
                              "shared policy item %03d" % i, {})
        return index

    def wait(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.02)
        self.fail("timed out waiting for re-embedding")

    def done(self, index):
        return not index.reembedding_status()["corpora"]

    def test_both_directions_and_search_while_rebuilding(self):
        for old, new in (("ollama", "openai"), ("openai", "ollama")):
            with self.subTest(old=old):
                index = self.seed(old, 3)
                hits, _ = index.search_context("drive", "shared policy", top_k=3)
                before = {h["chunk_id"] for h in hits}
                self.close(index)
                self.server.calls.clear()
                self.server.block_at = 1
                self.server.entered.clear()
                self.server.release.clear()
                index = self.open(new)
                self.assertTrue(self.server.entered.wait(5))
                start = time.monotonic()
                for _ in range(10):
                    with self.assertRaises(Reindexing) as e:
                        index.search_context("drive", "shared policy")
                    self.assertEqual((e.exception.done, e.exception.total), (0, 3))
                self.assertLess(time.monotonic() - start, 1)
                with self.assertRaises(Reindexing):
                    index.ingest_text("drive", "tenant", "/drive/new.txt", "new", "new text", {})
                with self.assertRaises(Reindexing):
                    index.match_chunks(["drive"], ["policy"])
                with self.assertRaises(Reindexing):
                    index.check("drive", "tenant", "/drive/new.txt", 4, 1, None)
                self.server.release.set()
                self.wait(lambda: self.done(index))
                after, _ = index.search_context("drive", "shared policy", top_k=3)
                self.assertEqual(before, {h["chunk_id"] for h in after})
                self.close(index)
                os.remove(self.path)
                self.server.block_at = 0

    def test_resume_after_process_killed_during_http(self):
        index = self.seed("ollama", 70)
        self.close(index)
        self.server.calls.clear()
        self.server.block_at = 2
        self.server.entered.clear()
        self.server.release.clear()
        env = dict(os.environ, VIVESEC_BACKEND="ollama", VIVESEC_EMBED_API="openai",
                   VIVESEC_EMBED_MODEL="bge-m3", RAG_REEMBED="auto",
                   OLLAMA_URL="http://127.0.0.1:%s" % self.server.server_port)
        command = "import store, sqlite_store, sys, time; s=sqlite_store.SqliteVecStore(sys.argv[1]); time.sleep(60)"
        child = subprocess.Popen([sys.executable, "-c", command, self.path], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(self.server.entered.wait(10))
            child.kill()
            child.wait(timeout=10)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
            self.server.release.set()
        self.server.block_at = 0
        self.server.calls.clear()
        index = self.open("openai")
        self.wait(lambda: self.done(index))
        self.assertEqual(sum(map(len, self.server.calls)), 38)
        self.assertEqual(index._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 70)

    def test_resume_delete_acl_and_multiple_tenants(self):
        index = self.seed("ollama", 70)
        index.ingest_text("other", "tenant-2", "/other/a.txt", "a", "shared policy second", {})
        self.close(index)
        self.server.calls.clear()
        self.server.block_at = 2
        self.server.entered.clear()
        self.server.release.clear()
        index = self.open("openai")
        self.assertTrue(self.server.entered.wait(5))
        self.assertEqual(index._reembed_progress("drive"), (32, 70))
        index.drop_tree("drive", "/drive/000.txt", False)
        acl = {"restricted": True, "allow": ["group:hr"], "deny": [], "classification": 1}
        index.update_acl("drive", "tenant", [{"path": "/drive/001.txt", "acl": acl}])
        index._reembed_stop.set()
        self.server.release.set()
        self.close(index)
        self.server.block_at = 0
        self.server.calls.clear()
        index = self.open("openai")
        self.wait(lambda: self.done(index))
        # Only the last six surviving chunks and the other tenant are sent after restart.
        self.assertLessEqual(sum(map(len, self.server.calls)), 7)
        contexts, _ = index.search_context("drive", "shared policy", top_k=50,
                                           access=access.parse_access({"principals": ["everyone"],
                                               "clearance": 1, "membership_known": True,
                                               "default_classification": 1}))
        paths = {c["source_path"] for c in contexts}
        self.assertNotIn("/drive/000.txt", paths)
        self.assertNotIn("/drive/001.txt", paths)
        self.assertEqual(index._conn.execute("SELECT embedding FROM corpora WHERE corpus_id='other'").fetchone()[0], "openai:bge-m3")
        self.assertEqual(index._conn.execute("SELECT COUNT(*) FROM chunks WHERE corpus_id='drive'").fetchone()[0], 69)

    def test_health_http_progress_and_ready_corpus_concurrent(self):
        os.environ["RAG_REEMBED"] = "off"
        index = self.seed("openai", corpus="ready", tenant="tenant-2")
        self.close(index)
        index = self.seed("ollama")
        self.close(index)
        os.environ["RAG_REEMBED"] = "auto"
        self.server.calls.clear()
        self.server.block_at = 1
        self.server.entered.clear()
        self.server.release.clear()
        index = self.open("openai")
        self.assertTrue(self.server.entered.wait(5))
        # Do not let the fake server block the ready corpus's query embedding.
        self.server.block_at = 0
        start = time.monotonic()
        contexts, _ = index.search_context("ready", "shared policy")
        self.assertTrue(contexts)
        self.assertLess(time.monotonic() - start, 1)
        import service
        with patch.object(service, "STORE", index), patch.object(service, "API_KEY", ""):
            http = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                url = "http://127.0.0.1:%s" % http.server_port
                with urllib.request.urlopen(url + "/health", timeout=2) as response:
                    health = json.load(response)
                self.assertEqual(health["reembedding"]["corpora"][0]["total"], 1)
                request = urllib.request.Request(url + "/rag/search_context",
                    data=json.dumps({"corpus_id": "drive", "question": "shared"}).encode(),
                    headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request, timeout=2)
                self.assertEqual(error.exception.code, 503)
                self.assertEqual(error.exception.headers["Retry-After"], "30")
                body = json.load(error.exception)
                self.assertEqual((body["code"], body["done"], body["total"]), ("reindexing", 0, 1))
            finally:
                http.shutdown()
                http.server_close()
                thread.join()
        self.server.release.set()
        self.wait(lambda: self.done(index))

    def test_disk_space_and_auto_detection_do_not_fall_back(self):
        index = self.seed("ollama")
        self.close(index)
        self.server.calls.clear()
        with patch.object(embeddings, "use_ollama_embed", return_value=False), \
                patch.object(config, "BACKEND", "auto"), \
                patch.object(sqlite_store.shutil, "disk_usage", return_value=shutil._ntuple_diskusage(10, 10, 0)):
            index = self.open("openai")
            self.wait(lambda: bool(index.reembedding_status()["corpora"][0]["error"]))
            self.assertTrue(index._use_ollama)
            self.assertIn("free disk space", index.reembedding_status()["corpora"][0]["error"])
            with self.assertRaises(Reindexing):
                index.search_context("drive", "policy")
            self.close(index)

    def test_swap_failure_rolls_back_vectors_and_identity(self):
        os.environ["RAG_REEMBED"] = "off"
        index = self.seed("ollama", 2)
        before = index._conn.execute("SELECT rowid, embedding FROM chunk_vectors ORDER BY rowid").fetchall()
        chunks = index._conn.execute("SELECT chunk_id FROM chunks ORDER BY rowid").fetchall()
        index._backend = "openai:bge-m3"
        index._conn.executemany("INSERT INTO reembed_vectors VALUES(?,?,?,?)", [
            ("drive", chunks[0][0], index._backend, before[0][1]),
            ("drive", chunks[1][0], index._backend, b"invalid")])
        index._conn.commit()
        with self.assertRaises(Exception):
            index._swap_reembedded("drive", "ollama:bge-m3")
        self.assertEqual(index._conn.execute("SELECT embedding FROM corpora").fetchone()[0], "ollama:bge-m3")
        self.assertEqual(index._conn.execute("SELECT rowid, embedding FROM chunk_vectors ORDER BY rowid").fetchall(), before)

    def test_conflict_detected_after_start_schedules_worker(self):
        index = self.seed("ollama")
        self.server.calls.clear()
        self.server.block_at = 1
        self.server.entered.clear()
        self.server.release.clear()
        os.environ["VIVESEC_EMBED_API"] = "openai"
        index._backend = embeddings.backend_name(True)
        with self.assertRaises(Reindexing):
            index.search_context("drive", "shared")
        self.assertTrue(self.server.entered.wait(5))
        self.server.release.set()
        self.wait(lambda: self.done(index))

    def test_unavailable_then_retry(self):
        index = self.seed("ollama")
        self.close(index)
        self.server.calls.clear()
        self.server.fail = True
        index = self.open("openai")
        self.wait(lambda: bool(index.reembedding_status()["corpora"][0]["error"]))
        with self.assertRaises(Reindexing):
            index.search_context("drive", "shared")
        self.server.fail = False
        self.wait(lambda: self.done(index))

    def test_off_different_model_and_hashing_are_conflicts(self):
        index = self.seed("ollama")
        self.close(index)
        for backend, setting in (("openai:bge-m3", "off"), ("openai:other", "auto"),
                                 ("fallback:hashing-384d", "auto"), ("openai:bge-m3", "invalid")):
            os.environ["RAG_REEMBED"] = setting
            index = self.open("ollama")
            index._backend = backend
            with self.assertRaises(EmbeddingConflict):
                index.search_context("drive", "shared")
            self.close(index)

    def test_dimension_mismatch_and_switch_back_discards_staging(self):
        index = self.seed("ollama", 40)
        self.close(index)
        self.server.calls.clear()
        self.server.block_at = 2
        self.server.release.clear()
        index = self.open("openai")
        self.assertTrue(self.server.entered.wait(5))
        index._reembed_stop.set()
        self.server.release.set()
        self.close(index)
        self.server.block_at = 0
        index = self.open("ollama")
        self.assertEqual(index._conn.execute("SELECT COUNT(*) FROM reembed_vectors").fetchone()[0], 0)
        self.close(index)
        self.server.width = 3
        index = self.open("openai")
        self.wait(lambda: bool(index.reembedding_status()["corpora"][0]["error"]))
        self.assertIn("dimension mismatch", index.reembedding_status()["corpora"][0]["error"])
        with self.assertRaises(Reindexing):
            index.search_context("drive", "shared")
        self.assertEqual(index._conn.execute("SELECT embedding FROM corpora").fetchone()[0], "ollama:bge-m3")


if __name__ == "__main__":
    unittest.main()

