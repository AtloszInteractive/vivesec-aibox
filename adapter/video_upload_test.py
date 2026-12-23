import os
import unittest
from unittest.mock import patch

import video_access_test as access
from drivestore import parse_extensions
from video_store import VideoLibrary


class VideoUploadTest(access.VideoCase):
    def test_feature_off_keeps_explicit_document_upload_rules(self):
        off = VideoLibrary(os.path.join(self.dir.name, "off"), None)
        with patch.object(self.service, "VIDEOS", off), patch.object(
                self.store, "extensions", parse_extensions(".mp4")):
            status, body = self.upload(access.ROOM + "/general.mp4", b"legacy upload")
            self.assertEqual((202, "queued"), (status, body["upload"]["status"]))
            self.worker.drain()
            self.assertEqual("indexed", self.store.records()[0]["status"])
        self.assertEqual([], self.library.records())

    def test_feature_on_bypasses_the_document_allowlist_but_not_scan(self):
        with patch.object(self.store, "extensions", parse_extensions(".pdf")):
            video_id = self.add(access.ROOM + "/registered.MP4")
        status, _ = self.call("POST", "/api/v1/ui/file",
                              {"path": access.ROOM + "/registered.MP4", "encode": "base64"})
        self.assertEqual(404, status)
        self.assertEqual(206, self.get("/api/v1/ui/video/" + video_id + "/stream",
                                      {"Range": "bytes=0-5"})[0])

    def test_video_request_line_does_not_log_untrusted_url_text(self):
        with patch.object(self.service.Handler, "log_message") as log:
            status, _ = self.call("POST", "/api/v1/ui/video/search?query=url-opaque-marker",
                                  {"query": "body-opaque-marker"})
        self.assertEqual(200, status)
        self.assertTrue(log.called)
        self.assertNotIn("opaque-marker", str(log.call_args_list))


if __name__ == "__main__":
    unittest.main()
