import json
import threading
import unittest
from unittest.mock import patch

import video_summary


class Library:
    pass


class Scheduler:
    def submit(self, job_id, user, drive, args, worker=None):
        self.worker = worker

    def run(self):
        self.worker(cancel_event=threading.Event())


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.lib = Library()
        self.record = {"id": "a" * 32, "path": "/room/a", "size": 1, "mtime": 2}
        self.transcript = {"language": "hu", "segments": [
            {"start": 1.0, "end": 2.0, "text": "Egy autó érkezett."}]}
        self.scheduler = Scheduler()

    def test_grounding_and_valid_times(self):
        answers = [
            {"quotes": [{"at": 1, "quote": "Egy autó"}, {"at": 999, "quote": "Egy autó"},
                        {"at": 1, "quote": "nem létezik"}]},
            {"text": "Egy autó érkezett.", "points": [
                {"at": 1, "text": "autó", "quote": "Egy autó"},
                {"at": 999, "text": "rossz", "quote": "Egy autó"}]}]
        with patch.object(video_summary.llm, "_chat",
                          side_effect=lambda *a, **k: (json.dumps(answers.pop(0)), None, None)):
            video_summary.start(self.lib, self.record, self.transcript, self.scheduler, "u", "d")
            self.scheduler.run()
        result = video_summary.read(self.lib, self.record)
        self.assertEqual("ready", result["state"])
        self.assertEqual([{"at": 1, "text": "autó"}], result["points"])
        self.assertEqual("none", video_summary.read(self.lib, dict(self.record, mtime=3))["state"])

    def test_every_model_call_has_its_own_budget(self):
        budgets = []

        def chat(*_, **options):
            budgets.append(options.get("num_predict"))
            return json.dumps({"quotes": [{"at": 1, "quote": "Egy"}], "text": "x"}), 0, 0
        with patch.object(video_summary.llm, "_chat", side_effect=chat):
            video_summary._summarize(self.transcript, threading.Event())
        self.assertEqual([video_summary._PREDICT] * 2, budgets)

    def test_retry_invalidates_queued_work_and_concurrent_retry(self):
        video_summary.start(self.lib, self.record, self.transcript, self.scheduler, "u", "d")
        first = video_summary.invalidate(self.lib, self.record["id"], busy=True)
        second = video_summary.invalidate(self.lib, self.record["id"], busy=True)
        video_summary.finish_retry(self.lib, self.record["id"], first)
        with self.assertRaises(ValueError):
            video_summary.start(self.lib, self.record, self.transcript, self.scheduler, "u", "d")
        video_summary.finish_retry(self.lib, self.record["id"], second)
        with patch.object(video_summary, "_summarize", return_value={"text": "old"}):
            self.scheduler.run()
        self.assertEqual("none", video_summary.read(self.lib, self.record)["state"])

    def test_oversized_and_empty(self):
        with self.assertRaises(ValueError):
            video_summary.start(self.lib, self.record, {"segments": []},
                                self.scheduler, "u", "d")
        with self.assertRaises(ValueError):
            video_summary._chunks([{"start": 0, "end": 1, "text": "x" * 500001}])


if __name__ == "__main__":
    unittest.main()
