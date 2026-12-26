import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import acceptance_client as client


class QueriesTest(unittest.TestCase):
    def test_filter_before_json_decode(self):
        rows = []
        for i in range(27):
            rows.append({"holdout": False, "hu": "keresés",
                         "spans": [[f"{i % 11}.mp4", 1, 2]] if i < 20 else []})
        text = "[\n" + "\n".join(json.dumps(row) + "," for row in rows)
        # Deliberately invalid JSON: parsing a heldout row would fail.
        text += '\n{"holdout": true, invalid heldout content},\n]'
        original_loads = json.loads
        with mock.patch("builtins.open", mock.mock_open(read_data=text)), \
                mock.patch.object(client.json, "loads", wraps=original_loads) as loads:
            queries, names = client.load_queries("unused")
        self.assertEqual((len(queries), len(names), loads.call_count), (27, 11, 27))

    def test_unknown_holdout_marker_fails_closed(self):
        with mock.patch("builtins.open", mock.mock_open(read_data='[\n{"hu":"x"}\n]')):
            with self.assertRaises(client.EvaluationError):
                client.load_queries("unused")


class SearchTest(unittest.TestCase):
    def test_analysis_failure_reports_only_known_reason(self):
        api = mock.Mock()
        api.request.return_value = {"state": "failed", "reason": "not_a_video"}
        with self.assertRaisesRegex(client.EvaluationError, "not_a_video"):
            client.wait_ready(api, "id", 1, 0.01, [], "", [])
        api.request.return_value["reason"] = "private data"
        with self.assertRaisesRegex(client.EvaluationError, "unknown"):
            client.wait_ready(api, "id", 1, 0.01, [], "", [])

    def test_search_uses_api_ranking_and_peak(self):
        api = mock.Mock()
        api.request.return_value = {"searched": 1, "skipped": [], "image": [
            {"video_id": "id", "start": 10, "end": 20, "at": 12, "score": 0.9}]}
        hits = client.search(api, ["id"], "szöveg")
        self.assertEqual(client.video_score.first_rank(hits, [("id", 17, 18)], 5), 1)
        self.assertEqual(api.request.call_args.args[2]["top"], 5)
        self.assertEqual(api.request.call_args.args[2]["sources"], ["image"])

    def test_rejects_skipped_and_unrequested_results(self):
        api = mock.Mock()
        api.request.return_value = {"searched": 0, "skipped": [{"why": "stale"}], "image": []}
        with self.assertRaises(client.EvaluationError):
            client.search(api, ["id"], "x")
        api.request.return_value = {"searched": 1, "skipped": [], "image": [
            {"video_id": "other", "start": 0, "end": 1, "at": 0, "score": 1}]}
        with self.assertRaises(client.EvaluationError):
            client.search(api, ["id"], "x")

    def test_latency_requires_active_state_on_both_sides(self):
        api = mock.Mock()
        api.request.side_effect = [
            {"state": "analyzing"},
            {"searched": 1, "skipped": [], "image": []},
            {"state": "ready", "stale": False},
            {"state": "ready", "stale": False}]
        latencies = []
        with mock.patch.object(client.time, "sleep"):
            client.wait_ready(api, "id", 10, 0.01, ["previous"], "x", latencies)
        self.assertEqual(latencies, [])


class EvaluationTest(unittest.TestCase):
    def test_aggregate_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "visual.mp4").write_bytes(b"video")
            speech = root / "speech.mp4"
            speech.write_bytes(b"video")
            speech.with_suffix(".txt").write_text("jó napot", encoding="utf-8")
            queries = [{"hu": "x", "spans": [["visual.mp4", 5, 6]]},
                       {"hu": "y", "spans": []}]
            api = mock.Mock()

            def request(method, path, body=None, **kwargs):
                if method == "PUT":
                    return {"id": path.rsplit("/", 1)[-1], "state": "queued"}
                if method == "DELETE":
                    return {"deleted": True}
                if path == "/search":
                    return {"searched": 1, "skipped": [], "image": [
                        {"video_id": body["video_ids"][0], "start": 5, "end": 6,
                         "at": 5, "score": 0.5}]}
                if path.endswith("/transcript"):
                    return {"segments": [{"text": "jó napot"}]}
                raise AssertionError("Unexpected request")

            api.request.side_effect = request
            with mock.patch.object(client, "wait_ready", return_value={"transcript": "ready"}):
                report = client.evaluate(api, queries, ["visual.mp4"], root, [speech], 10, 1)
            self.assertEqual(report["visual"]["top5_hits"], 1)
            self.assertEqual(report["visual"]["negative_queries_with_results"], 1)
            self.assertEqual((report["speech"]["word_errors"],
                              report["speech"]["reference_words"]), (0, 2))
            self.assertIsNone(report["timings"]["active_search_all_at_most_3_seconds"])
            self.assertEqual(sum(call.args[0] == "DELETE" for call in api.request.call_args_list), 2)
            for errors, expected in ((10, True), (11, False)):
                with mock.patch.object(client, "wait_ready", return_value={"transcript": "ready"}), \
                        mock.patch.object(client.video_score, "word_errors", return_value=(errors, 256)):
                    result = client.evaluate(api, queries, ["visual.mp4"], root, [speech], 10, 1)
                self.assertEqual(result["speech"]["at_most_v0_wer"], expected)

    def test_failed_upload_still_attempts_cleanup_without_leaking_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "visual.mp4").write_bytes(b"x")
            speech = root / "speech.mp4"
            speech.write_bytes(b"x")
            speech.with_suffix(".txt").write_text("", encoding="utf-8")
            api = mock.Mock()
            api.request.side_effect = [OSError("confidential"), {"deleted": True}]
            with self.assertRaises(OSError):
                client.evaluate(api, [{"hu": "x"}], ["visual.mp4"], root, [speech], 10, 1)
            self.assertEqual(api.request.call_args.args[0], "DELETE")

    def test_cli_failure_does_not_echo_paths(self):
        stderr = io.StringIO()
        with mock.patch.dict(client.os.environ, {"VIDEO_KEY": "key"}), \
                mock.patch("sys.stderr", stderr):
            result = client.main(["--url", "http://localhost", "--visual-dir", "private-path",
                                  "--speech", "private-speech", "--poll-seconds", "nan"])
        self.assertEqual(result, 1)
        self.assertNotIn("private", stderr.getvalue())

    def test_environment_only_configuration(self):
        env = {"VIDEO_KEY": "secret", "ACCEPTANCE_URL": "http://127.0.0.1:8087",
               "ACCEPTANCE_VISUAL_DIR": "/private/visual",
               "ACCEPTANCE_SPEECH_JSON": '["/private/a.mp4", "/private/b.mp4"]'}
        output = io.StringIO()
        with mock.patch.dict(client.os.environ, env, clear=True), \
                mock.patch.object(client, "load_queries", return_value=(["q"], ["v"])), \
                mock.patch.object(client, "API") as api, \
                mock.patch.object(client, "evaluate", return_value={"ok": True}) as evaluate, \
                mock.patch("sys.stdout", output):
            self.assertEqual(client.main([]), 0)
        api.assert_called_once_with("http://127.0.0.1:8087", "secret", 120)
        self.assertEqual(evaluate.call_args.args[3], Path("/private/visual"))
        self.assertEqual(evaluate.call_args.args[4],
                         [Path("/private/a.mp4"), Path("/private/b.mp4")])
        self.assertNotIn("private", output.getvalue())
        self.assertNotIn("secret", output.getvalue())

    def test_cli_arguments_override_environment(self):
        env = {"VIDEO_KEY": "key", "ACCEPTANCE_URL": "bad",
               "ACCEPTANCE_VISUAL_DIR": "/ignored", "ACCEPTANCE_SPEECH_JSON": "invalid"}
        with mock.patch.dict(client.os.environ, env, clear=True), \
                mock.patch.object(client, "load_queries", return_value=([], [])), \
                mock.patch.object(client, "API") as api, \
                mock.patch.object(client, "evaluate", return_value={}) as evaluate, \
                mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(client.main(["--url", "http://localhost", "--visual-dir", "/v",
                                          "--speech", "/s.mp4"]), 0)
        api.assert_called_once_with("http://localhost", "key", 120)
        self.assertEqual(evaluate.call_args.args[3:5], (Path("/v"), [Path("/s.mp4")]))


if __name__ == "__main__":
    unittest.main()
