import base64
import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import product_license as lic
import updater as up


class LicenseUpdaterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.kit = self.base / "kit"
        self.kit.mkdir()
        (self.kit / "KIT.json").write_text(json.dumps({"label": "26.10.1"}))
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.kid = lic.key_id(raw)
        self.keys = self.base / "keys.json"
        self.keys.write_text(json.dumps({"keys": {self.kid: base64.b64encode(raw).decode()}}))
        self.path = self.base / "license.json"
        self.settings = up.Settings({"MATRIX_LICENSE": "required", "MATRIX_UPDATE": "on",
                                     "MATRIX_UPDATE_URL": "https://example.invalid"},
                                    state_dir=self.base / "state", share_dir=self.base / "share",
                                    kit_dir=self.kit, license_path=self.path, keys_path=self.keys)
        self.settings.share_dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def signed(self, expires="2999-12-01"):
        doc = {"format": "license/1", "license_id": "test", "expires": expires,
               "products": {lic.PRODUCT: {}}}
        doc["signature"] = {"alg": "Ed25519", "kid": self.kid,
                            "sig": base64.b64encode(self.key.sign(lic.signing_bytes(doc))).decode()}
        return json.dumps(doc).encode()

    def request(self, content, host=None):
        body = {"action": "license", "by": "admin", "license": base64.b64encode(content).decode()}
        (self.settings.share_dir / "request.json").write_text(json.dumps(body))
        if host is None:
            host = mock.Mock()
            host.run.return_value = 0
        return up.handle_request(self.settings, host=host)

    def test_bad_upload_does_not_replace_good_and_good_replaces(self):
        old = self.signed(); self.path.write_bytes(old)
        state = self.request(b"not json")
        self.assertFalse(state["license_upload"]["accepted"])
        self.assertEqual(state["license_upload"]["reason"], "invalid_json")
        self.assertEqual(self.path.read_bytes(), old)
        state = self.request(self.signed("2000-01-01"))
        self.assertFalse(state["license_upload"]["accepted"])
        self.assertEqual(self.path.read_bytes(), old)
        new = self.signed("2998-12-01")
        host = mock.Mock()
        def start_after_unlock(*_args, **_kwargs):
            with up.locked(self.settings, wait=False) as acquired:
                self.assertTrue(acquired)
            return 0
        host.run.side_effect = start_after_unlock
        self.assertTrue(self.request(new, host)["license_upload"]["accepted"])
        host.run.assert_called_once_with(["systemctl", "start", "--no-block", up.CHECK_UNIT], timeout=60)
        self.assertEqual(self.path.read_bytes(), new)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)

    def test_clock_back_and_unknown_mode(self):
        self.path.write_bytes(self.signed("2027-01-01"))
        state = {"license_seen_date": "2030-01-01"}
        self.assertEqual(up.license_summary(self.settings, state)["state"], "expired")
        self.assertGreaterEqual(state["license_seen_date"], "2030-01-01")
        self.assertTrue(up.Settings({"MATRIX_LICENSE": "typo"}).license_required)
        self.assertFalse(up.Settings({"MATRIX_LICENSE": "off"}).license_required)

    def test_accepted_upload_reports_check_start_failure(self):
        host = mock.Mock()
        host.run.return_value = 1
        state = self.request(self.signed(), host)
        self.assertTrue(state["license_upload"]["accepted"])
        self.assertEqual(state["license_upload"]["reason"], "check_start_failed")
        self.assertTrue(self.path.exists())

    def test_only_successful_refresh_advances_the_clock(self):
        self.path.write_bytes(self.signed("2027-01-15"))
        real_date = dt.date
        class FrozenDate(real_date):
            current = real_date(2099, 1, 1)
            @classmethod
            def today(cls):
                return cls.current
        repository = mock.Mock()
        repository.refresh.side_effect = ValueError("bad clock or offline")
        with mock.patch.object(up.dt, "date", FrozenDate), \
             mock.patch.object(up, "make_updater", return_value=repository), \
             mock.patch.object(up, "fetch_json", return_value=(None, None)):
            failed = up.check(self.settings, has_image=lambda _: False)
            self.assertNotIn("license_seen_date", failed)
            self.assertNotIn("license_seen_date", up.read_state(self.settings))
            state = {"license_seen_date": "malformed"}
            up.license_summary(self.settings, state)
            self.assertEqual(state["license_seen_date"], "malformed")
            FrozenDate.current = real_date(2027, 1, 31)
            repository.refresh.side_effect = None
            checked = up.check(self.settings, has_image=lambda _: False)
            self.assertEqual(checked["license_seen_date"], "2027-01-31")
            self.assertEqual(up.read_state(self.settings)["license_seen_date"], "2027-01-31")
            FrozenDate.current = real_date(2026, 1, 1)
            self.assertEqual(up.license_summary(self.settings, checked)["state"], "expired")
            up.save_state(self.settings, checked)
            self.assertEqual(checked["license_seen_date"], "2027-01-31")

    def test_expired_blocks_check_and_install_but_not_rollback(self):
        self.path.write_bytes(self.signed("2000-01-01"))
        pointer = {"version": "26.11.1", "release": "releases/r.json"}
        release = {"version": "26.11.1", "kit": {"length": 1}, "images": []}
        class Repository:
            def refresh(self):
                pass
        def fetch(_repo, target):
            return (pointer if target.startswith("channels/") else release), None
        with mock.patch.object(up, "make_updater", return_value=Repository()), \
             mock.patch.object(up, "fetch_json", side_effect=fetch), \
             mock.patch.object(up, "fetch_file", side_effect=AssertionError("downloaded")):
            state = up.check(self.settings, has_image=lambda _: False)
        self.assertEqual((state["status"], state["blocked_reason"], state["available"]["version"]),
                         ("blocked", "license", "26.11.1"))
        with self.assertRaises(up.UpdateError):
            up.install(self.settings, "26.11.1", object())
        state["last"] = {"version": "26.9.1", "previous": {"label": "26.8.1"}}
        up.save_state(self.settings, state)
        (self.settings.share_dir / "request.json").write_text(json.dumps({"action": "rollback", "by": "admin"}))
        with mock.patch.object(up, "rollback") as rollback:
            up.handle_request(self.settings, host=object())
            rollback.assert_called_once()

    def test_off_does_not_block_a_download(self):
        self.settings.license_required = False
        self.path.write_bytes(self.signed("2000-01-01"))
        pointer = {"version": "26.11.1", "release": "releases/r.json"}
        release = {"version": "26.11.1", "kit": {"length": 1, "target": "kit.tgz"}, "images": []}
        class Repository:
            def refresh(self):
                pass
        def fetch(_repo, target):
            return (pointer if target.startswith("channels/") else release), self.base / "release.json"
        with mock.patch.object(up, "make_updater", return_value=Repository()), \
             mock.patch.object(up, "fetch_json", side_effect=fetch), \
             mock.patch.object(up, "fetch_file", return_value=self.base / "kit.tgz") as download:
            state = up.check(self.settings, has_image=lambda _: False)
        self.assertEqual(state["status"], "ready")
        download.assert_called_once()

    def test_oversize_and_symlink_requests_are_refused(self):
        old = self.signed(); self.path.write_bytes(old)
        self.request(b"x" * (lic.MAX_BYTES + 1))
        self.assertEqual(self.path.read_bytes(), old)
        if os.name == "posix":
            target = self.base / "target"; target.write_text("untouched")
            (self.settings.share_dir / "request.json").symlink_to(target)
            up.handle_request(self.settings, host=object())
            self.assertEqual(target.read_text(), "untouched")
            self.assertEqual(self.path.read_bytes(), old)


class LicenseClockMemoryTest(unittest.TestCase):
    def test_only_a_successful_refresh_advances_the_date(self):
        import copy
        real_date = dt.date
        class FrozenDate(real_date):
            current = real_date(2099, 1, 1)
            @classmethod
            def today(cls):
                return cls.current
        settings = up.Settings({"MATRIX_LICENSE": "required", "MATRIX_UPDATE": "on",
                                "MATRIX_UPDATE_URL": "https://example.invalid"})
        db = {"status": "current", "license_seen_date": "malformed"}
        repo = mock.Mock()
        repo.refresh.side_effect = ValueError("refresh failed")
        def read(_settings):
            return copy.deepcopy(db)
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        def load(_path, _keys, today, **_kwargs):
            return {"state": "expired" if today > real_date(2027, 1, 15) else "valid"}
        with mock.patch.object(up.dt, "date", FrozenDate), mock.patch.object(up, "read_state", side_effect=read), \
             mock.patch.object(up, "save_state", side_effect=save), mock.patch.object(up, "box_id", return_value="box"), \
             mock.patch.object(up, "installed_version", return_value="26.10.1"), \
             mock.patch.object(up, "make_updater", return_value=repo), \
             mock.patch.object(up, "fetch_json", return_value=(None, None)), \
             mock.patch.object(lic, "machine_ids", return_value=[]), mock.patch.object(lic, "load", side_effect=load):
            up._check(settings, lambda _: False, lambda *_: True)
            self.assertEqual(db["license_seen_date"], "malformed")
            FrozenDate.current = real_date(2027, 1, 31)
            repo.refresh.side_effect = None
            up._check(settings, lambda _: False, lambda *_: True)
            self.assertEqual(db["license_seen_date"], "2027-01-31")
            FrozenDate.current = real_date(2026, 1, 1)
            self.assertEqual(up.license_summary(settings, db)["state"], "expired")
            self.assertEqual(db["license_seen_date"], "2027-01-31")

    def test_refresh_persists_date_without_prematurely_completing_the_check(self):
        import copy
        settings = up.Settings({"MATRIX_LICENSE": "required", "MATRIX_UPDATE": "on",
                                "MATRIX_UPDATE_URL": "https://example.invalid"})
        db = {"status": "blocked", "checked_at": "2026-01-01T00:00:00+00:00"}
        repo = mock.Mock()
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        def fetch(_repo, _target):
            self.assertIn("license_seen_date", db)
            self.assertEqual(db["checked_at"], "2026-01-01T00:00:00+00:00")
            raise ValueError("channel unavailable")
        with mock.patch.object(up, "read_state", side_effect=lambda _: copy.deepcopy(db)), \
             mock.patch.object(up, "save_state", side_effect=save), mock.patch.object(up, "box_id", return_value="box"), \
             mock.patch.object(up, "installed_version", return_value="26.10.1"), \
             mock.patch.object(up, "license_summary", return_value={"state": "valid"}), \
             mock.patch.object(up, "make_updater", return_value=repo), mock.patch.object(up, "fetch_json", side_effect=fetch), \
             mock.patch.object(up, "utcnow", return_value="2027-01-01T00:00:00+00:00"):
            up._check(settings, lambda _: False, lambda *_: True)
        self.assertIn("license_seen_date", db)
        self.assertEqual(db["checked_at"], "2027-01-01T00:00:00+00:00")
        self.assertEqual(db["status"], "error")

    def test_upload_starts_a_check_after_the_lock_is_released(self):
        import copy
        settings = up.Settings({"MATRIX_LICENSE": "required"})
        db = {"status": "current"}
        locked = []
        class Lock:
            def __init__(self, _settings, wait):
                self.wait = wait
            def __enter__(self):
                locked.append(True)
                return True
            def __exit__(self, *_args):
                locked.pop()
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        host = mock.Mock()
        def start(*_args, **_kwargs):
            self.assertFalse(locked)
            return 0
        host.run.side_effect = start
        body = json.dumps({"action": "license", "license": base64.b64encode(b"{}").decode()}).encode()
        with mock.patch.object(up, "locked", Lock), mock.patch.object(up, "read_state", side_effect=lambda _: copy.deepcopy(db)), \
             mock.patch.object(up, "save_state", side_effect=save), \
             mock.patch.object(up, "take_requests", return_value=([(0, "main", body)], [])), \
             mock.patch.object(up, "license_summary", return_value={"state": "valid"}), \
             mock.patch.object(up, "write_license"):
            state = up.handle_request(settings, host)
            self.assertTrue(state["license_upload"]["accepted"])
            host.run.assert_called_once_with(["systemctl", "start", "--no-block", up.CHECK_UNIT], timeout=60)


    def test_check_now_still_starts_the_unit_and_reports_failure(self):
        import copy
        settings = up.Settings({})
        db = {"status": "current"}
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        host = mock.Mock()
        body = json.dumps({"action": "check"}).encode()
        with mock.patch.object(up, "locked") as lock, \
             mock.patch.object(up, "read_state", side_effect=lambda _: copy.deepcopy(db)), \
             mock.patch.object(up, "save_state", side_effect=save), \
             mock.patch.object(up, "take_requests", return_value=([(0, "main", body)], [])):
            lock.return_value.__enter__.return_value = True
            host.run.return_value = 0
            state = up.handle_request(settings, host)
            self.assertEqual(state["request"]["action"], "check")
            host.run.assert_called_once_with(["systemctl", "start", "--no-block", up.CHECK_UNIT], timeout=60)
            host.run.return_value = 1
            state = up.handle_request(settings, host)
            self.assertIn("could not start", state["error"])

    def test_check_start_failure_keeps_the_accepted_licence(self):
        import copy
        settings = up.Settings({"MATRIX_LICENSE": "required"})
        db = {"status": "current"}
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        body = json.dumps({"action": "license", "license": base64.b64encode(b"{}").decode()}).encode()
        host = mock.Mock()
        host.run.return_value = 1
        with mock.patch.object(up, "locked") as lock, \
             mock.patch.object(up, "read_state", side_effect=lambda _: copy.deepcopy(db)), \
             mock.patch.object(up, "save_state", side_effect=save), \
             mock.patch.object(up, "take_requests", return_value=([(0, "main", body)], [])), \
             mock.patch.object(up, "license_summary", return_value={"state": "valid"}), \
             mock.patch.object(up, "write_license") as write:
            lock.return_value.__enter__.return_value = True
            state = up.handle_request(settings, host)
        write.assert_called_once()
        self.assertTrue(state["license_upload"]["accepted"])
        self.assertEqual(state["license_upload"]["reason"], "check_start_failed")

    def test_rejected_upload_never_starts_a_check(self):
        import copy
        settings = up.Settings({"MATRIX_LICENSE": "required"})
        db = {"status": "current"}
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        body = json.dumps({"action": "license", "license": base64.b64encode(b"{}").decode()}).encode()
        host = mock.Mock()
        with mock.patch.object(up, "locked") as lock, \
             mock.patch.object(up, "read_state", side_effect=lambda _: copy.deepcopy(db)), \
             mock.patch.object(up, "save_state", side_effect=save), \
             mock.patch.object(up, "take_requests", return_value=([(0, "main", body)], [])), \
             mock.patch.object(up, "license_summary", return_value={"state": "invalid", "reason": "invalid_json"}), \
             mock.patch.object(up, "write_license") as write:
            lock.return_value.__enter__.return_value = True
            state = up.handle_request(settings, host)
        self.assertFalse(state["license_upload"]["accepted"])
        host.run.assert_not_called()
        write.assert_not_called()

    def test_accepted_upload_rechecks_and_offers_the_blocked_release(self):
        import copy
        settings = up.Settings({"MATRIX_LICENSE": "required", "MATRIX_UPDATE": "on",
                                "MATRIX_UPDATE_URL": "https://example.invalid"})
        db = {"status": "blocked", "blocked_reason": "license"}
        repo = mock.Mock()
        pointer = {"version": "26.11.1", "release": "release.json"}
        release = {"version": "26.11.1", "kit": {"length": 1, "target": "kit.tgz"}, "images": []}
        def save(_settings, state):
            db.clear()
            db.update(copy.deepcopy(state))
        def fetch(_repo, target):
            return (pointer if target.startswith("channels/") else release), "release.json"
        host = mock.Mock()
        host.run.side_effect = lambda *_args, **_kwargs: (up._check(settings, lambda _: False,
                                                                   lambda *_: True) and 0)
        body = json.dumps({"action": "license", "license": base64.b64encode(b"{}").decode()}).encode()
        with mock.patch.object(up, "locked") as lock, \
             mock.patch.object(up, "read_state", side_effect=lambda _: copy.deepcopy(db)), \
             mock.patch.object(up, "save_state", side_effect=save), \
             mock.patch.object(up, "take_requests", return_value=([(0, "main", body)], [])), \
             mock.patch.object(up, "license_summary", return_value={"state": "valid"}), \
             mock.patch.object(up, "write_license"), mock.patch.object(up, "box_id", return_value="box"), \
             mock.patch.object(up, "installed_version", return_value="26.10.1"), \
             mock.patch.object(up, "make_updater", return_value=repo), \
             mock.patch.object(up, "fetch_json", side_effect=fetch), \
             mock.patch.object(up, "fetch_file", return_value="kit.tgz"):
            lock.return_value.__enter__.return_value = True
            up.handle_request(settings, host)
        self.assertEqual((db["status"], db["available"]["version"]), ("ready", "26.11.1"))


if __name__ == "__main__":
    unittest.main()