import contextlib
import hashlib
import http.server
import io
import json
import os
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "usb"))

import usb_models  # noqa: E402


def blob(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class UsbModelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.served = self.tmp / "source"
        (self.served / "blobs").mkdir(parents=True)
        self.layer, self.config = b"weights" * 1000, b'{"model_format":"gguf"}'
        for data in (self.layer, self.config):
            (self.served / "blobs" / blob(data).replace(":", "-")).write_bytes(data)
        manifest = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                               "config": {"digest": blob(self.config), "size": len(self.config)},
                               "layers": [{"digest": blob(self.layer), "size": len(self.layer)}]})
        pin = {"name": "tiny:1b", "manifest": "registry.ollama.ai/library/tiny/1b",
               "sha256": hashlib.sha256(manifest.encode()).hexdigest(),
               "bytes": len(self.layer) + len(self.config), "manifest_json": manifest}
        self.kit = self.tmp / "matrix-kit-26.10.1.99.tgz"
        with tarfile.open(self.kit, "w:gz") as archive:
            def add(name, data):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            add("KIT.json", json.dumps({"label": "26.10.1.99", "models": [pin]}).encode())
            for name in usb_models.INSTALLER:
                add(name, (HERE / Path(name).name).read_bytes())
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), lambda *a: QuietHandler(*a, directory=str(self.served)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.source = "http://127.0.0.1:%d" % server.server_address[1]
        self.out = self.tmp / "stick" / "matrix-models"

    def run_models(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            code = usb_models.main(["--kit", str(self.kit), "--out", str(self.out), "--source", self.source] + list(extra))
        return code, shown.getvalue()

    def test_the_missing_models_are_downloaded_to_the_stick_once(self):
        self.assertEqual(self.run_models("--check")[0], 1)
        code, shown = self.run_models()
        self.assertEqual(code, 0, shown)
        self.assertTrue((self.out / "manifests/registry.ollama.ai/library/tiny/1b").is_file())
        self.assertEqual((self.out / "blobs" / blob(self.layer).replace(":", "-")).read_bytes(), self.layer)
        code, shown = self.run_models()
        self.assertEqual(code, 0)
        self.assertIn("MODEL_ON_STICK tiny:1b\n", shown)
        self.assertNotIn("MODEL_DOWNLOAD", shown)
        self.assertEqual(self.run_models("--check")[0], 0)

    def test_a_damaged_download_leaves_no_model_on_the_stick(self):
        (self.served / "blobs" / blob(self.layer).replace(":", "-")).write_bytes(b"x" * len(self.layer))
        code, shown = self.run_models()
        self.assertEqual(code, 1)
        self.assertIn("MODELS_STICK_FAILED", shown)
        self.assertIn("damaged", shown)
        self.assertFalse((self.out / "manifests").exists())
        self.assertEqual(os.listdir(self.out / "blobs"), [blob(self.config).replace(":", "-")])


if __name__ == "__main__":
    unittest.main()
