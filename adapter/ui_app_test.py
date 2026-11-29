"""P8: the UI app the tile bootloader loads over the paired channel."""
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import integration
import ui_app
from store_http_test import StandaloneHttpCase

BUNDLE = json.dumps({"format": 1, "html": "<div id=root></div>", "script": "1"}).encode("utf-8")
DIGEST = hashlib.sha256(BUNDLE).hexdigest()
MANIFEST = "/api/v1/ui/app/manifest"
BUNDLE_PATH = "/api/v1/ui/app/bundle/" + DIGEST


def write_app(folder, bundle=BUNDLE, digest=DIGEST):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "bundle.json"), "wb") as handle:
        handle.write(bundle)
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"format": 1, "kind": "vivesec-office-app", "bundle": {"sha256": digest,
                                                                          "bytes": len(bundle)}}, handle)


class ServeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.app = os.path.join(self.dir.name, "app")
        write_app(self.app)
        with open(os.path.join(self.dir.name, "secret.json"), "w") as handle:
            handle.write("{}")

    def test_the_manifest_and_the_named_bundle_only(self):
        status, body, kind, cache = ui_app.serve(self.app, MANIFEST)
        self.assertEqual((status, json.loads(body)["bundle"]["sha256"], cache), (200, DIGEST, "no-store"))
        status, body, kind, cache = ui_app.serve(self.app, BUNDLE_PATH)
        self.assertEqual((status, body, kind, cache), (200, BUNDLE, ui_app.JSON, ui_app.IMMUTABLE))
        for path in ("/api/v1/ui/app/bundle/" + "0" * 64, "/api/v1/ui/app/bundle/" + DIGEST.upper(),
                     "/api/v1/ui/app/bundle", "/api/v1/ui/app/bundle.json", "/api/v1/ui/app/manifest.json",
                     "/api/v1/ui/app/bundle/../secret.json", "/api/v1/ui/app/../secret.json",
                     "/api/v1/ui/app/bundle/" + DIGEST + "/../../secret.json", "/api/v1/ui/app/",
                     "/api/v1/matrix/app/manifest"):
            self.assertEqual(ui_app.serve(self.app, path)[:2], (404, None), path)

    def test_no_folder_is_not_found_and_a_broken_one_is_not_ready(self):
        self.assertEqual(ui_app.serve("", MANIFEST)[0], 404)
        self.assertEqual(ui_app.serve(os.path.join(self.dir.name, "missing"), MANIFEST)[0], 503)
        with open(os.path.join(self.app, "manifest.json"), "w") as handle:
            handle.write("{not json")
        self.assertEqual(ui_app.serve(self.app, MANIFEST)[0], 503)
        write_app(self.app, digest="nope")
        self.assertEqual(ui_app.serve(self.app, MANIFEST)[0], 503)

    def test_a_bundle_that_does_not_match_its_manifest_is_never_served(self):
        write_app(self.app, bundle=BUNDLE + b" ", digest=DIGEST)
        self.assertEqual(ui_app.serve(self.app, BUNDLE_PATH)[:2], (503, None))
        os.remove(os.path.join(self.app, "bundle.json"))
        self.assertEqual(ui_app.serve(self.app, BUNDLE_PATH)[:2], (503, None))


class UiAppHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.mtls = True
        self.app = os.path.join(self.dir.name, "ui-app")
        write_app(self.app)
        test = self
        for target, name, value in (
                (self.service, "INTEGRATION", integration.MODE_VIVESECBOX),
                (self.service, "TWO_CHANNEL", True),
                (self.service, "HTTP_SCOPE", self.service.HTTP_SCOPE_PAIRING),
                (ui_app, "APP_DIR", self.app),
                (self.service.Handler, "_is_mutual_tls", lambda handler: test.mtls)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def get(self, path, headers=None):
        status, raw, response = self.request("GET", path, headers=headers)
        return status, raw, response.getheader("Cache-Control")

    def test_the_paired_box_gets_the_app_without_naming_a_user(self):
        status, raw, cache = self.get(MANIFEST + "?v=1")
        self.assertEqual((status, json.loads(raw)["kind"], cache), (200, "vivesec-office-app", "no-store"))
        self.assertEqual(self.get(BUNDLE_PATH), (200, BUNDLE, ui_app.IMMUTABLE))
        # The frame's headers change nothing: the app is the same for everybody.
        self.assertEqual(self.get(BUNDLE_PATH, {"VVS-User": "lars", "VVS-Drive": "x"})[:2], (200, BUNDLE))

    def test_only_over_mutual_tls_and_only_when_paired(self):
        self.mtls = False
        for path in (MANIFEST, BUNDLE_PATH):
            self.assertEqual(self.get(path)[0], 404, path)
            with patch.object(self.service.Handler, "_peer_is_loopback", return_value=False):
                self.assertEqual(self.get(path)[0], 403, path)
        self.mtls = True
        with patch.object(self.service, "INTEGRATION", integration.MODE_STANDALONE), \
                patch.object(self.service, "TWO_CHANNEL", False):
            self.assertEqual(self.get(MANIFEST)[0], 404)

    def test_without_a_folder_nothing_and_never_another_file(self):
        for path in ("/api/v1/ui/app/bundle.json", "/api/v1/ui/app/bundle/../manifest.json",
                     "/api/v1/ui/app/bundle/" + "a" * 64, "/api/v1/ui/app"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.request("POST", MANIFEST, b"{}")[0], 404)
        with patch.object(ui_app, "APP_DIR", ""):
            self.assertEqual(self.get(MANIFEST)[0], 404)
        write_app(self.app, bundle=b"changed", digest=DIGEST)
        status, raw, _ = self.get(BUNDLE_PATH)
        self.assertEqual((status, json.loads(raw)["error"]), (503, "app not ready"))


if __name__ == "__main__":
    unittest.main()
