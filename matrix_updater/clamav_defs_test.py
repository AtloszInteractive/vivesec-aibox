import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import clamav_defs
import updater


class FakeDeploy:
    def __init__(self, result=None, fail=None, fetch_fail=None):
        self.result = result or {"result": "updated", "files": {"daily.cvd": 28203}, "clamd": "ClamAV 1.4.7/28203"}
        self.fail = fail
        self.fetch_fail = fetch_fail
        self.calls = []

    def settings(self, env):
        self.env = env
        return env

    def fetch_defs(self, target, config=None):
        self.calls.append(("fetch", sorted(os.listdir(target))))
        if self.fetch_fail:
            raise self.fetch_fail
        Path(target, "daily.cvd").write_bytes(b"ClamAV-VDB:x")

    def update_defs(self, source, allow_older=False, config=None):
        self.calls.append(("update", sorted(os.listdir(source)), allow_older))
        if self.fail:
            raise self.fail
        return self.result


class ClamavDefsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.share = base / "share"
        self.settings = updater.Settings({}, state_dir=base / "state", share_dir=self.share, root=base / "root")
        self.values = {}

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, action, by="admin"):
        self.share.mkdir(parents=True, exist_ok=True)
        (self.share / clamav_defs.REQUEST).write_text(json.dumps({"action": action, "by": by}))

    def upload(self, name, data=b"ClamAV-VDB:upload"):
        folder = self.share / clamav_defs.UPLOAD
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)

    def run_request(self, deploy, **kwargs):
        return clamav_defs.handle_request(self.settings, self.values, deploy=deploy, image_exists=lambda ref: True,
                                          **kwargs)

    def shared_state(self):
        return json.loads((self.share / clamav_defs.STATE).read_text())

    def test_uploaded_files_are_copied_out_installed_and_the_folder_emptied(self):
        self.upload("daily.cvd")
        self.upload("notes.txt", b"x")
        self.request("upload")
        deploy = FakeDeploy()
        state = self.run_request(deploy)
        self.assertEqual(deploy.calls, [("update", ["daily.cvd"], False)])
        self.assertEqual((state["status"], state["by"], state["files"]), ("updated", "admin", {"daily.cvd": 28203}))
        self.assertEqual(os.listdir(self.share / clamav_defs.UPLOAD), [])
        self.assertFalse((self.share / clamav_defs.REQUEST).exists())
        self.assertEqual(self.shared_state()["status"], "updated")
        self.assertFalse((self.settings.state_dir / "clamav" / "upload").exists())
        self.assertEqual(deploy.env["AIBOX_CLAMAV_IMAGE"], clamav_defs.IMAGE)

    def test_a_refused_install_is_reported_without_local_paths(self):
        self.upload("main.cvd")
        self.request("upload")
        work = str(self.settings.state_dir / "clamav" / "upload")
        state = self.run_request(FakeDeploy(fail=SystemExit("signature or content check failed: %s/main.cvd" % work)))
        self.assertEqual((state["status"], state["error"]), ("failed", "refused"))
        self.assertNotIn(work, state["detail"])

    def test_an_oversized_upload_is_refused(self):
        self.upload("daily.cvd", b"x" * 20)
        self.request("upload")
        folder = self.share
        copied, refused = clamav_defs.copy_uploads(folder, Path(self.tmp.name), limit=10)
        self.assertEqual((copied, refused), ([], ["daily.cvd"]))

    def test_an_upload_request_without_files(self):
        self.request("upload")
        deploy = FakeDeploy()
        state = self.run_request(deploy)
        self.assertEqual((state["error"], deploy.calls), ("no_upload", []))

    def test_download_then_install_and_the_hourly_limit(self):
        deploy = FakeDeploy()
        self.request("download")
        state = self.run_request(deploy)
        self.assertEqual(deploy.calls, [("fetch", []), ("update", ["daily.cvd"], False)])
        self.assertEqual(state["status"], "updated")
        self.assertTrue(state["online"])
        self.request("download")
        state = self.run_request(FakeDeploy())
        self.assertEqual(state["error"], "downloaded_recently")
        self.request("download")
        state = self.run_request(FakeDeploy(), clock=lambda: time.time() + clamav_defs.DOWNLOAD_EVERY_SECONDS + 5)
        self.assertEqual(state["status"], "updated")

    def test_a_failed_download_still_counts_for_the_limit(self):
        self.request("download")
        state = self.run_request(FakeDeploy(fetch_fail=SystemExit("freshclam failed")))
        self.assertEqual((state["error"], state["detail"]), ("download_failed", "freshclam failed"))
        self.assertTrue(state["last_download_at"])

    def test_download_is_refused_when_online_is_off(self):
        self.values = {"MATRIX_CLAMAV_ONLINE": "off"}
        self.request("download")
        deploy = FakeDeploy()
        state = self.run_request(deploy)
        self.assertEqual((state["error"], state["online"], deploy.calls), ("online_off", False, []))

    def test_unknown_online_value_is_off(self):
        self.assertFalse(clamav_defs.online_allowed({"MATRIX_CLAMAV_ONLINE": "yes"}))
        self.assertTrue(clamav_defs.online_allowed({}))

    def test_bad_requests(self):
        self.request("rm -rf", by="x; y")
        state = self.run_request(FakeDeploy())
        self.assertEqual((state["error"], state["by"]), ("unknown_request", None))
        self.share.mkdir(exist_ok=True)
        (self.share / clamav_defs.REQUEST).write_bytes(b"x" * (updater.REQUEST_MAX + 10))
        state = self.run_request(FakeDeploy())
        self.assertEqual(state["error"], "unreadable_request")
        self.assertFalse((self.share / clamav_defs.REQUEST).exists())

    def test_busy_while_a_release_installs_keeps_the_uploads(self):
        self.upload("daily.cvd")
        self.request("upload")

        class Held:
            def __init__(self, settings, wait):
                pass

            def __enter__(self):
                return False

            def __exit__(self, *exc):
                return False

        original = updater.locked
        updater.locked = Held
        try:
            deploy = FakeDeploy()
            state = self.run_request(deploy)
        finally:
            updater.locked = original
        self.assertEqual((state["error"], deploy.calls), ("busy", []))
        self.assertTrue((self.share / clamav_defs.UPLOAD / "daily.cvd").exists())

    def test_no_request_changes_nothing(self):
        self.assertEqual(self.run_request(FakeDeploy()), {})
        self.assertFalse((self.share / clamav_defs.STATE).exists())

    def test_settings_follow_the_installer(self):
        env = clamav_defs.clamav_env({"MATRIX_CLAMAV_PORT": "3320"}, lambda ref: False)
        self.assertEqual(env["AIBOX_CLAMAV_PORT"], "3320")
        self.assertEqual(env["AIBOX_CLAMAV_IMAGE"], "clamav/clamav-debian:1.4")
        self.assertTrue(env["AIBOX_CLAMAV_DB_DIR"].endswith("clamav"))
        self.assertTrue(clamav_defs.DEPLOY.is_file())


if __name__ == "__main__":
    unittest.main()
