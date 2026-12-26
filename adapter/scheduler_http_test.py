"""HTTP integration test for heavyweight queueing and cancellation."""
import base64
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import gpu_gate
import jobstore
import model_warmup
import scheduler
import service
import session


def vvs(path):
    return base64.urlsafe_b64encode(path.encode("utf-8")).decode("ascii").rstrip("=")


class SchedulerHttpTest(unittest.TestCase):
    def setUp(self):
        self.release = threading.Event()
        self.started = threading.Event()
        self.interactive_started = threading.Event()
        service.JOBS = jobstore.JobStore(tempfile.mkdtemp(prefix="vivesec-http-jobs-"))
        service.SESSIONS = session.SessionManager()

        def worker(job_id, user, drive, *_args, **_kwargs):
            service.JOBS.start(user, drive, job_id)
            self.started.set()
            self.release.wait(3)
            service.JOBS.finish(user, drive, job_id, 200,
                                {"ok": True, "answer": job_id})

        service.HEAVY_SCHEDULER = scheduler.HeavyScheduler(
            worker, max_queued_per_user=1)
        self.original_job_worker = service._job_worker

        def interactive_worker(job_id, user, drive, *_args):
            service.JOBS.start(user, drive, job_id)
            self.interactive_started.set()
            service.JOBS.finish(user, drive, job_id, 200,
                                {"ok": True, "answer": "interactive"})

        service._job_worker = interactive_worker
        self.original_warmup = service.WARMUP
        service.WARMUP = model_warmup.Warmup("", "")  # off: no model server here
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.server.server_port
        self.headers = {"VVS-Drive": vvs("/storage/drives/finance/"),
                        "VVS-User": "queue-user"}

    def tearDown(self):
        self.release.set()
        service._job_worker = self.original_job_worker
        service.WARMUP = self.original_warmup
        service.HEAVY_SCHEDULER.stop()
        self.server.shutdown()
        self.server.server_close()

    def request(self, path, body=None, method="POST"):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        for key, value in self.headers.items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_queue_limit_positions_and_cancel(self):
        service.SESSIONS.record("queue-user", "/storage/drives/finance/",
                                "earlier question", "earlier answer")
        code, first = self.request("/api/v1/ui/ask",
                                   {"action": "report", "query": "first",
                                    "origin": "background"})
        self.assertEqual(code, 202)
        self.assertTrue(self.started.wait(1))

        code, second = self.request("/api/v1/ui/ask",
                                    {"action": "report", "query": "second",
                                     "origin": "background"})
        self.assertEqual(code, 202)
        self.assertEqual(second["queue_position"], 1)
        service.SESSIONS.record("queue-user", "/storage/drives/finance/",
                                "later question", "later answer")
        stored = service.JOBS.get("queue-user", "/storage/drives/finance/",
                                  second["job_id"])
        history = stored["request"]["history"]
        self.assertEqual([turn["content"] for turn in history],
                         ["earlier question", "earlier answer"])

        code, interactive = self.request("/api/v1/ui/ask", {"query": "chat now"})
        self.assertEqual(code, 202)
        self.assertIsNone(interactive["queue_position"])
        self.assertTrue(self.interactive_started.wait(1))
        self.assertEqual(service.JOBS.get(
            "queue-user", "/storage/drives/finance/", interactive["job_id"]
        )["status"], "done")

        code, rejected = self.request("/api/v1/ui/ask",
                                      {"action": "report", "query": "third",
                                       "origin": "background"})
        self.assertEqual(code, 429)
        self.assertIn("too many queued", rejected["error"])

        code, listing = self.request("/api/v1/ui/jobs", method="GET")
        self.assertEqual(code, 200)
        queued = next(job for job in listing["jobs"]
                      if job["job_id"] == second["job_id"])
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(queued["queue_position"], 1)
        # The poll-sized list carries a file count, never the file list itself.
        self.assertEqual(0, queued["file_count"])
        self.assertNotIn("files", queued)
        self.assertNotIn(interactive["job_id"],
                         [job["job_id"] for job in listing["jobs"]])
        # A chat question is listed on its own, so a reloaded page can follow it.
        code, chats = self.request("/api/v1/ui/jobs?origin=chat", method="GET")
        self.assertEqual(code, 200)
        self.assertEqual([(interactive["job_id"], "chat now", None)],
                         [(job["job_id"], job["query"], job["conversation_id"])
                          for job in chats["jobs"]])

        code, cancelled = self.request("/api/v1/ui/jobs/cancel",
                                       {"job_id": second["job_id"]})
        self.assertEqual((code, cancelled["status"]), (200, "cancelled"))
        code, polled = self.request("/api/v1/ui/poll",
                                    {"job_id": second["job_id"], "timeout": 0})
        self.assertEqual((code, polled["status"]), (200, "cancelled"))

        code, running = self.request("/api/v1/ui/jobs/cancel",
                                     {"job_id": first["job_id"]})
        self.assertEqual((code, running["status"], running.get("cancel_requested")),
                 (202, "running", True))

    def test_a_failed_answer_says_why_through_the_frame_socket(self):
        # 54/1 (AL1): the tile's frame socket drops an error answer's body; the page asks
        # for it as a 200, and an unexpected error is a code, its text only in the log
        def broken(*_args, **_kwargs):
            raise RuntimeError("secret internal detail")

        service._job_worker = self.original_job_worker
        original_answer = service._answer
        service._answer = broken
        try:
            code, asked = self.request("/api/v1/ui/ask", {"query": "will fail"})
            self.assertEqual(code, 202)
            code, polled = self.request("/api/v1/ui/poll", {"job_id": asked["job_id"],
                                                            "timeout": 2})
            self.assertEqual((code, polled["error"]), (500, "internal_error"))
            self.assertNotIn("secret", json.dumps(polled))
            self.headers["Accept"] = "application/json, application/json;vivesec-errors=body"
            code, polled = self.request("/api/v1/ui/poll", {"job_id": asked["job_id"],
                                                            "timeout": 0})
            self.assertEqual((code, polled["vivesec_http_status"], polled["error"]),
                             (200, 500, "internal_error"))
            code, missing = self.request("/api/v1/ui/poll", {"job_id": "nope", "timeout": 0})
            self.assertEqual((code, missing["vivesec_http_status"]), (200, 404))
            # the real frame socket drops the Accept parameter: the ask in the body
            del self.headers["Accept"]
            request = urllib.request.Request(
                self.base + "/api/v1/ui/poll", method="POST",
                data=b'{"vivesec_errors":"body","job_id":"nope","timeout":0}')
            for key, value in self.headers.items():
                request.add_header(key, value)
            with urllib.request.urlopen(request, timeout=2) as response:
                self.assertEqual((response.status, json.loads(response.read())["vivesec_http_status"]),
                                 (200, 404))
            self.assertEqual(404, self.request("/api/v1/ui/poll",
                                               {"job_id": "nope", "timeout": 0})[0])
            self.assertEqual((True, b'{"a":1}'), service.unmark_errors(b'{"vivesec_errors":"body","a":1}'))
            self.assertEqual((True, b"{}"), service.unmark_errors(b'{"vivesec_errors":"body"}'))
            self.assertEqual((False, b'{"vivesec_errors":"body"x'),
                             service.unmark_errors(b'{"vivesec_errors":"body"x'))
        finally:
            service._answer = original_answer

    def test_the_poll_says_where_a_question_waits_for_the_gpu(self):
        # 35/5 (M1-4): the job worker hears the machine gate's place of its model call
        told = threading.Event()

        def run_job(job_id, user, drive, *_args, **_kwargs):
            service.JOBS.start(user, drive, job_id)
            gpu_gate._work.report({"position": 2, "waiting": 3, "waited": 4.5})
            told.set()
            self.release.wait(3)
            gpu_gate._work.report(None)
            service.JOBS.finish(user, drive, job_id, 200, {"ok": True, "answer": "x"})

        service._job_worker = self.original_job_worker
        original_run = service._run_job
        service._run_job = run_job
        try:
            code, asked = self.request("/api/v1/ui/ask", {"query": "busy model"})
            self.assertEqual(code, 202)
            self.assertTrue(told.wait(2))
            code, polled = self.request("/api/v1/ui/poll", {"job_id": asked["job_id"], "timeout": 0})
            self.assertEqual((code, polled["status"], polled["gpu_wait"]),
                             (200, "pending", {"position": 2, "waiting": 3, "waited": 4.5}))
            self.release.set()
            code, polled = self.request("/api/v1/ui/poll", {"job_id": asked["job_id"], "timeout": 2})
            self.assertEqual((code, polled["status"]), (200, "done"))
        finally:
            service._run_job = original_run

    def test_a_question_to_an_unloaded_model_loads_it_and_the_poll_says_so(self):
        # 36/4 (M1-4): the first question after a pause loaded the model inside its own
        # calls, silently; now the ask starts the load and the poll names it.
        loads, loaded, started = [], threading.Event(), threading.Event()

        def post_json(url, payload, headers, timeout):
            loads.append((url, payload["model"], headers))
            loaded.wait(3)
            return {}

        service.WARMUP = model_warmup.Warmup(
            "http://gate", "qwen4:35b-a3b", get_json=lambda url, timeout: {"models": []},
            post_json=post_json)

        def run_job(job_id, user, drive, *_args, **_kwargs):
            service.JOBS.start(user, drive, job_id)
            started.set()
            self.release.wait(3)
            service.JOBS.finish(user, drive, job_id, 200, {"ok": True, "answer": "x"})

        service._job_worker = self.original_job_worker
        original_run = service._run_job
        service._run_job = run_job
        try:
            code, asked = self.request("/api/v1/ui/ask", {"query": "cold model"})
            self.assertEqual(code, 202)
            self.assertTrue(started.wait(2))
            for _ in range(100):
                if loads:
                    break
                time.sleep(0.01)
            self.assertEqual([("http://gate/api/generate", "qwen4:35b-a3b",
                               {gpu_gate.CLASS_HEADER: "chat"})], loads)
            code, polled = self.request("/api/v1/ui/poll", {"job_id": asked["job_id"], "timeout": 0})
            self.assertEqual((code, polled["status"], polled["progress_phase"]),
                             (200, "pending", "model_loading"))
            loaded.set()
            for _ in range(100):
                if not service.WARMUP.loading():
                    break
                time.sleep(0.01)
            code, polled = self.request("/api/v1/ui/poll", {"job_id": asked["job_id"], "timeout": 0})
            self.assertEqual((code, polled["progress_phase"]), (200, None))
            self.release.set()
        finally:
            loaded.set()
            service._run_job = original_run

    def test_openai_poll_reports_loading_until_the_server_is_ready(self):
        now, ready, posts = [1000.0], [False], []
        def get_json(url, timeout):
            if not ready[0]:
                raise ConnectionRefusedError("starting")
            return {"data": []}
        service.WARMUP = model_warmup.Warmup(
            "http://gate", "model", api="openai", clock=lambda: now[0],
            get_json=get_json, post_json=lambda *args: posts.append(args),
            start=lambda target: target())
        previous_api = service.llm.LLM_API
        service.llm.LLM_API = "openai"
        drive = "/storage/drives/finance/"
        try:
            service.JOBS.create("loading-job", "queue-user", drive, {})
            service.JOBS.start("queue-user", drive, "loading-job")
            service.JOBS.update("queue-user", drive, "loading-job", progress_phase="generating")
            for _ in range(2):
                code, polled = self.request("/api/v1/ui/poll", {"job_id": "loading-job", "timeout": 0})
                self.assertEqual((code, polled["status"], polled["progress_phase"]),
                                 (200, "pending", "model_loading"))
            for existing_phase, expected in (("generating", "generating"), (None, None),
                                              ("model_loading", None)):
                service.JOBS.update("queue-user", drive, "loading-job",
                                    progress_chars=12, progress_phase=existing_phase)
                code, polled = self.request("/api/v1/ui/poll", {"job_id": "loading-job", "timeout": 0})
                self.assertEqual((code, polled["progress_phase"]), (200, expected))
            service.JOBS.update("queue-user", drive, "loading-job", progress_chars=0,
                                progress_phase="generating")
            ready[0] = True
            now[0] += model_warmup.OPENAI_CHECK_SECONDS
            code, polled = self.request("/api/v1/ui/poll", {"job_id": "loading-job", "timeout": 0})
            self.assertEqual((code, polled["progress_phase"]), (200, "generating"))
            def timeout(*_):
                raise TimeoutError("busy")
            service.WARMUP.get_json = timeout
            now[0] += model_warmup.OPENAI_CHECK_SECONDS
            code, polled = self.request("/api/v1/ui/poll", {"job_id": "loading-job", "timeout": 0})
            self.assertEqual((code, polled["progress_phase"]), (200, "generating"))
            service.llm.LLM_API = "ollama"
            service.WARMUP._loading = True
            service.JOBS.update("queue-user", drive, "loading-job", progress_chars=12,
                                progress_phase=None)
            code, polled = self.request("/api/v1/ui/poll", {"job_id": "loading-job", "timeout": 0})
            self.assertEqual((code, polled["progress_phase"]), (200, None))
            self.assertEqual(posts, [])
        finally:
            service.llm.LLM_API = previous_api

    def test_opening_the_ui_loads_an_unloaded_model(self):
        loads = []
        service.WARMUP = model_warmup.Warmup(
            "http://gate", "qwen4:35b-a3b", get_json=lambda url, timeout: {"models": []},
            post_json=lambda url, payload, headers, timeout: loads.append(url) or {},
            start=lambda target: target())
        original_status = service.status_payload
        service.status_payload = lambda **_kwargs: {"ok": True}
        try:
            code, _ = self.request("/api/v1/ui/status", {})
        finally:
            service.status_payload = original_status
        self.assertEqual(code, 200)
        self.assertEqual(["http://gate/api/generate"], loads)

    def test_delete_removes_finished_jobs_only(self):
        code, job = self.request("/api/v1/ui/ask",
                                 {"action": "report", "query": "deletable",
                                  "origin": "background"})
        self.assertEqual(code, 202)
        job_id = job["job_id"]
        self.assertTrue(self.started.wait(1))

        # A running job must be cancelled first: removing its file would leave
        # the worker writing into nothing.
        code, refused = self.request("/api/v1/ui/jobs/delete", {"job_id": job_id})
        self.assertEqual(code, 409)
        self.assertIn("cancel", refused["error"])

        self.release.set()
        for _ in range(50):
            if service.JOBS.get("queue-user", "/storage/drives/finance/",
                                job_id)["status"] == "done":
                break
            time.sleep(0.02)

        code, deleted = self.request("/api/v1/ui/jobs/delete", {"job_id": job_id})
        self.assertEqual((code, deleted["deleted"]), (200, True))
        code, listing = self.request("/api/v1/ui/jobs", method="GET")
        self.assertNotIn(job_id, [item["job_id"] for item in listing["jobs"]])

        # Gone for good, and an id outside the caller's scope is unknown.
        code, again = self.request("/api/v1/ui/jobs/delete", {"job_id": job_id})
        self.assertEqual((code, again["error"]), (404, "unknown job_id"))
        code, traversal = self.request("/api/v1/ui/jobs/delete",
                                       {"job_id": "../escape"})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()