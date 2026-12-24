import hashlib
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pack_kit


class SourceKitTest(unittest.TestCase):
    def test_video_service_is_selected_and_hashed_like_other_source(self):
        listed = b"video_service/Dockerfile\0video_service/server.py\0video_service/__pycache__/x.pyc\0"
        with mock.patch.object(pack_kit.subprocess, "check_output", return_value=listed) as git:
            with mock.patch.object(pack_kit.Path, "is_file", return_value=True):
                files = pack_kit.source_files()
        self.assertIn("video_service", git.call_args.args[0])
        self.assertIn("video_service/Dockerfile", files)
        self.assertIn("video_service/server.py", files)
        self.assertNotIn("video_service/__pycache__/x.pyc", files)

    def test_public_license_keys_are_included(self):
        listed = b"matrix_updater/license_keys.json\0matrix_updater/product_license.py\0"
        with mock.patch.object(pack_kit.subprocess, "check_output", return_value=listed):
            with mock.patch.object(pack_kit.Path, "is_file", return_value=True):
                files = pack_kit.source_files()
        self.assertIn("matrix_updater/license_keys.json", files)
        self.assertIn("matrix_updater/product_license.py", files)

    def test_video_source_is_in_archive_with_manifest_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts" / "spark").mkdir(parents=True)
            (root / "adapter").mkdir()
            (root / "video_service").mkdir()
            (root / "VERSION").write_text("26.11.1")
            (root / "adapter" / "build_info.json").write_text(
                json.dumps({"version": "26.11.1", "commit": "abc"}))
            (root / "video_service" / "Dockerfile").write_bytes(b"FROM example\n")
            (root / "ui.tgz").write_bytes(b"ui")
            old = os.getcwd()
            try:
                os.chdir(root)
                with mock.patch.object(pack_kit.subprocess, "check_call"), \
                        mock.patch.object(pack_kit, "ui_version", return_value={"version": "26.11.1",
                                                                                 "commit": "abc"}), \
                        mock.patch.object(pack_kit, "source_files", return_value=["video_service/Dockerfile"]):
                    pack_kit.main(["kit.tgz", "--ui", "ui.tgz"])
                with tarfile.open(root / "kit.tgz") as archive:
                    info = json.load(archive.extractfile("KIT.json"))
                    data = archive.extractfile("src/video_service/Dockerfile").read()
                self.assertIs(info["video_image"], False)
                self.assertEqual(info["files"]["src/video_service/Dockerfile"], hashlib.sha256(data).hexdigest())
            finally:
                os.chdir(old)


if __name__ == "__main__":
    unittest.main()
