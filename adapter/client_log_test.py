import unittest

import client_log


class ClientLogTest(unittest.TestCase):
    def test_a_frame_channel_log_is_cut_to_short_fields(self):
        events = [{"t": "2026-12-08T10:00:00Z", "ev": "start", "detail": "office reload"},
                  {"t": "x", "ev": "down", "path": "/api/v1/ui/ask?q=1", "detail": "a\nb" * 300,
                   "extra": "dropped"},
                  {"ev": "lost", "ms": 20123.7}, {"ev": ""}, "junk"]
        entry = client_log.clean({"kind": "frame-channel", "app": "office", "events": events})
        self.assertEqual("office", entry["app"])
        self.assertEqual(["start", "down", "lost"], [e["ev"] for e in entry["events"]])
        down = entry["events"][1]
        self.assertNotIn("extra", down)
        self.assertEqual(200, len(down["detail"]))
        self.assertNotIn("\n", down["detail"])
        self.assertEqual(20123, entry["events"][2]["ms"])
        line = client_log.line("anna", entry)
        self.assertTrue(line.startswith('[adapter] client-log frame-channel user="anna" app=office '))
        self.assertEqual(1, line.count("\n"))

    def test_only_the_last_events_are_kept(self):
        events = [{"ev": "down", "detail": str(i)} for i in range(100)]
        entry = client_log.clean({"kind": "frame-channel", "app": "matrix", "events": events})
        self.assertEqual(client_log.MAX_EVENTS, len(entry["events"]))
        self.assertEqual("99", entry["events"][-1]["detail"])

    def test_anything_else_is_not_logged(self):
        for payload in (None, [], {"kind": "other", "events": [{"ev": "x"}]},
                        {"kind": "frame-channel", "events": "x"},
                        {"kind": "frame-channel", "events": [{"t": "no ev"}]}):
            self.assertIsNone(client_log.clean(payload), payload)
        entry = client_log.clean({"kind": "frame-channel", "app": "Bad App!", "events": [{"ev": "x"}]})
        self.assertIsNone(entry["app"])


if __name__ == "__main__":
    unittest.main()
