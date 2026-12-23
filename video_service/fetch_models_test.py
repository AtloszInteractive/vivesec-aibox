import hashlib
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import fetch_models


class ModelDigestTest(unittest.TestCase):
    def test_hash_verification_rejects_changed_weights(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "weights")
            with open(path, "wb") as target:
                target.write(b"weight")
            fetch_models.verify(path, hashlib.sha256(b"weight").hexdigest())
            with self.assertRaises(RuntimeError):
                fetch_models.verify(path, hashlib.sha256(b"other").hexdigest())

    def test_detector_is_downloaded_before_sha_validation_without_loading_model(self):
        events = []
        download = lambda path: events.append(("download", path))
        fake_modules = {
            "huggingface_hub": types.SimpleNamespace(snapshot_download=mock.Mock()),
            "onnxruntime": types.SimpleNamespace(disable_telemetry_events=mock.Mock()),
            "rfdetr": types.ModuleType("rfdetr"),
            "rfdetr.assets": types.ModuleType("rfdetr.assets"),
            "rfdetr.assets.model_weights": types.SimpleNamespace(download_pretrain_weights=download),
        }
        with mock.patch.dict(sys.modules, fake_modules), \
                mock.patch.object(fetch_models, "verify",
                                  side_effect=lambda path, _: events.append(("verify", path))):
            fetch_models.main()
        self.assertEqual(events[-2:], [("download", fetch_models.analysis.DETECTOR),
                                       ("verify", fetch_models.analysis.DETECTOR)])


if __name__ == "__main__":
    unittest.main()
