import json
import os
import tempfile
import unittest

import clamav_defs

CVD = b"ClamAV-VDB:06 Dec 2026 07-11 +0000:28203:355000:90:md5:dsig:builder:1796545860".ljust(512, b"\0")


class DefsChannelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.now = 1796600000.0
        self.channel = clamav_defs.DefsChannel(self.dir, clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def host(self, **state):
        state.setdefault("online", True)
        with open(os.path.join(self.dir, clamav_defs.STATE), "w", encoding="utf-8") as handle:
            json.dump(state, handle)

    def test_without_the_host_side_nothing_is_offered(self):
        self.assertEqual(self.channel.state(), {"available": False})
        self.assertEqual(clamav_defs.DefsChannel.from_env({}).state(), {"available": False})
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.request("download", "admin")
        self.assertEqual((caught.exception.code, caught.exception.status), ("defs_unavailable", 404))

    def test_chunked_upload_then_install_request(self):
        self.host(status="updated", files={"daily.cvd": 28188, "evil": 1, "main.cvd": True})
        data = CVD + b"x" * 1000
        first = self.channel.upload("daily.cvd", 0, len(data), data[:600])
        self.assertFalse(first["complete"])
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.upload("daily.cvd", 500, len(data), data[500:])
        self.assertEqual((caught.exception.code, caught.exception.detail), ("offset_mismatch", {"have": 600}))
        done = self.channel.upload("daily.cvd", 600, len(data), data[600:])
        self.assertEqual((done["complete"], done["version"], done["build"]), (True, 28203, "06 Dec 2026 07-11 +0000"))
        state = self.channel.state()
        self.assertEqual(state["host"]["files"], {"daily.cvd": 28188})
        self.assertEqual([u["name"] for u in state["uploads"]], ["daily.cvd"])
        body = self.channel.request("upload", "admin")
        self.assertEqual(body, {"action": "upload", "by": "admin", "at": int(self.now)})
        with open(os.path.join(self.dir, clamav_defs.REQUEST), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["action"], "upload")
        self.assertEqual(self.channel.state()["pending"]["action"], "upload")
        # While the host has not taken the request, the files stay as they are.
        for call in (lambda: self.channel.upload("main.cvd", 0, len(data), data),
                     self.channel.discard, lambda: self.channel.request("download", "admin")):
            with self.assertRaises(clamav_defs.DefsRefused) as caught:
                call()
            self.assertEqual(caught.exception.code, "request_pending")

    def test_bad_uploads(self):
        self.host(status="up_to_date")
        cases = ((("../daily.cvd", 0, 1000, b"x"), "unknown_file"), (("daily.cvd", 0, 100, b"x"), "invalid_chunk"),
                 (("daily.cvd", 0, clamav_defs.FILE_MAX + 1, b"x"), "too_large"),
                 (("daily.cvd", 900, 1000, b"x" * 200), "invalid_chunk"),
                 (("daily.cvd", True, 1000, b"x"), "invalid_chunk"))
        for args, code in cases:
            with self.assertRaises(clamav_defs.DefsRefused) as caught:
                self.channel.upload(*args)
            self.assertEqual(caught.exception.code, code, args)
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.upload("daily.cvd", 0, 1000, b"MZ" + b"x" * 998)
        self.assertEqual(caught.exception.code, "not_cvd")
        self.assertEqual(self.channel.uploads(), [])
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.request("upload", "admin")
        self.assertEqual(caught.exception.code, "no_upload")
        self.assertIsNone(clamav_defs.decode_chunk("not base64!"))

    def test_download_rules_follow_the_host(self):
        self.host(status="failed", online=False)
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.request("download", "admin")
        self.assertEqual((caught.exception.code, caught.exception.status), ("online_off", 403))
        self.host(status="updated", last_download_at="2026-12-08T10:00:00+00:00", download_every_seconds=3600)
        self.now = 1796724000.0 + 600  # ten minutes after the last download
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.request("download", "admin")
        self.assertEqual((caught.exception.code, caught.exception.detail), ("downloaded_recently", {"retry_after": 3000}))
        self.now += 3000
        self.assertEqual(self.channel.request("download", "admin")["action"], "download")
        self.host(status="running")
        os.remove(os.path.join(self.dir, clamav_defs.REQUEST))
        with self.assertRaises(clamav_defs.DefsRefused) as caught:
            self.channel.request("download", "admin")
        self.assertEqual(caught.exception.code, "running")

    def test_discard_and_unknown_host_values(self):
        self.host(status="hacked", error="<script>", detail="x" * 999, download_every_seconds=-1)
        self.channel.upload("bytecode.cvd", 0, len(CVD) + 1, CVD + b"x")
        self.channel.discard()
        self.assertEqual(self.channel.uploads(), [])
        host = self.channel.state()["host"]
        self.assertEqual((host["status"], host["error"], len(host["detail"]), host["download_every_seconds"]),
                         (None, "failed", 300, 3600))


if __name__ == "__main__":
    unittest.main()
