"""E30 A8 over HTTP: the office agent as a background task of a standalone box.
The task is started with a work pack on /ui/ask, followed and cancelled as a
job, continued with the answers to its questions, approved and saved into the
room or to a ViVeSecBox drive. The model, the RAG and clamd are fakes: these
tests say nothing about the quality of a real model's answer."""
import base64
import csv
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest.mock import patch

import company_profile
import corpus
import deck_vision
import gpu_gate
import jobstore
import llm
import office_agent
import office_task
import ooxml_guard
import sample_fill
import scheduler
import scope
import task_report
import templates
import template_library
import workpack
from office_agent_test import plan, sql, step
from store_http_test import OTHER, ROOM, FakeRag, StandaloneHttpCase
from tablestore import TableStore
from task_report_test import editor
from template_library_test import attached_word

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
import template_score  # noqa: E402
import template_set  # noqa: E402

QUERY = "Add ossze a teteleket csoportonkent."
CSV = b"Tetel,Csoport,Osszeg\nA,X,10\nB,X,5\nC,Y,7\n"
SUM = sql('SELECT csoport AS "Csoport", sum(osszeg) AS "Osszeg" FROM koltseg '
          'GROUP BY csoport ORDER BY csoport')
QUESTION = {"name": "csoport", "question": "Melyik csoport?", "default": "X"}
ONE = sql('SELECT csoport AS "Csoport", sum(osszeg) AS "Osszeg" FROM koltseg '
          'WHERE csoport = (SELECT value_text FROM task_parameters WHERE name = \'csoport\') '
          'GROUP BY csoport')


class TaskRag(FakeRag):
    """The store's fake RAG with /rag/extract_document for CSV files."""

    def post_json(self, path, body):
        if path != "/rag/extract_document":
            return super().post_json(path, body)
        self.calls.append((path, body["path"]))
        rows = list(csv.reader(io.StringIO(
            base64.b64decode(body["content_b64"]).decode("utf-8"))))
        data = [[int(v) if v.isdigit() else v for v in row] for row in rows[1:]]
        name = body["path"]
        return {"ok": True, "document": {
            "text": "", "truncated": False, "warnings": [], "tables": [{
                "name": name.rsplit(".", 1)[0], "header": rows[0], "rows": data,
                "row_numbers": list(range(2, 2 + len(data))),
                "source": {"file": name, "format": "csv"}}]}}


class RoleModel:
    """Answers by the role its system prompt opens with; every call is kept
    with the GPU gate class it ran in. `hold` keeps the first call waiting."""

    def __init__(self, plan_reply, sql_replies=(SUM,), title="Koltseg csoportonkent"):
        self.plan = plan_reply
        self.sqls = list(sql_replies)
        self.title = title
        self.calls = []
        self.hold = None
        self.entered = threading.Event()

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        if system.startswith("You choose"):
            role = "select"
        elif system.startswith("You are the planner"):
            role = "plan"
        elif system.startswith("You are the table analyst"):
            role = "sql"
        else:
            role = "other"
        self.calls.append((role, gpu_gate.current_class()))
        self.entered.set()
        if self.hold is not None:
            self.hold.wait(10)
        if role == "select":
            return json.dumps({"methods": [], "why": "none fits"})
        if role == "plan":
            return self.plan
        if role == "sql":
            return self.sqls[min(len(self.sqls) - 1, sum(1 for c in self.calls
                                                       if c[0] == "sql") - 1)]
        return editor(title=self.title, summary="X 15, Y 7.",
                      sections=[{"heading": "Csoportok", "text": "Ket csoport.",
                                 "tables": ["t1"]}])


def group_plan(**extra):
    return plan(step("osszes", "sum per group", uses=["koltseg"], output=True,
                     title="Csoportok"), **extra)


class TaskHttpCase(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.rag = TaskRag()
        self.store.max_bytes = 4 * 1024 * 1024
        self.model = RoleModel(group_plan())
        self.jobs_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.jobs_dir.cleanup)
        self.tasks = scheduler.HeavyScheduler(self.service._task_worker, max_queued_per_user=3)
        self.addCleanup(self.tasks.stop)
        self.heavy = scheduler.HeavyScheduler(lambda *a, **k: None)
        self.addCleanup(self.heavy.stop)
        for name, value in (
                ("rag_post_json", self.rag.post_json), ("rag_post_raw", self.rag.post_raw),
                ("APP_MODE", self.service.APP_WORKSPACE),
                ("OFFICE_TASK", office_task.settings({"ADAPTER_OFFICE_AGENT": "on"})),
                ("TASKS", self.tasks), ("HEAVY_SCHEDULER", self.heavy),
                ("TASK_MODEL", lambda: self.model),
                ("JOBS", jobstore.JobStore(self.jobs_dir.name))):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        status, _ = self.upload(ROOM + "/q3/koltseg.csv", CSV)
        self.assertEqual(status, 202)
        self.worker.drain()

    def ask(self, folders=(ROOM + "/q3",), files=(), params=None, **who):
        task = {"folders": list(folders), "files": list(files)}
        if params is not None:
            task["params"] = params
        return self.call("POST", "/api/v1/ui/ask", {"query": QUERY, "task": task}, **who)

    def wait(self, job_id, **who):
        deadline = time.time() + 15
        while time.time() < deadline:
            status, body = self.call("POST", "/api/v1/ui/poll",
                                     {"job_id": job_id, "timeout": 2}, **who)
            if body.get("status") != "pending":
                return status, body
        self.fail("the task did not finish")

    def finished(self, **kwargs):
        status, body = self.ask(**kwargs)
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        return body["job_id"]

    def task(self, route, job_id, **body):
        who = {key: body.pop(key) for key in ("user", "drive", "drives") if key in body}
        return self.call("POST", "/api/v1/ui/task/" + route, dict(body, job_id=job_id), **who)


class ScanRag(TaskRag):
    """TaskRag where a PDF has no text layer and the index answers /rag/document_ocr
    with `ocr` (O3); every lookup body is kept."""

    def __init__(self, ocr):
        super().__init__()
        self.ocr = ocr
        self.lookups = []

    def post_json(self, path, body):
        if path == "/rag/extract_document" and body["path"].endswith(".pdf"):
            self.calls.append((path, body["path"]))
            return {"ok": True, "document": {"text": "", "tables": [], "truncated": False,
                                             "warnings": [{"code": "no_text_layer"}]}}
        if path == "/rag/document_ocr":
            self.lookups.append(body)
            return dict(self.ocr, ok=True)
        return super().post_json(path, body)


class TaskScanTest(TaskHttpCase):
    """O3: a scanned PDF of the task takes the recognised pages of the index, asked
    for the same path and version under the caller's scope and ACL."""

    SCAN = ROOM + "/q3/szerzodes.pdf"

    def run_scan(self, ocr):
        self.rag = ScanRag(ocr)
        patcher = patch.object(self.service, "rag_post_json", self.rag.post_json)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(self.upload(self.SCAN, b"%PDF-1.4 scan")[0], 202)
        self.worker.drain()
        view = self.task("get", self.finished())[1]
        return {f["path"]: f for f in view["pack"]["files"]}

    def test_a_scan_reads_the_index_ocr_of_its_version(self):
        files = self.run_scan({"state": "done", "pages": [
            {"page": 1, "text": "Bérleti díj: 385 000 Ft", "quality": 91}]})
        [asked] = self.rag.lookups
        size, mtime_ns = self.store.stat_file(self.SCAN)
        self.assertEqual((asked["source_path"], asked["mtime"], asked["size"]),
                         (self.SCAN, mtime_ns, size))
        self.assertEqual(asked["corpus_id"], corpus.corpus_id_of_path(self.SCAN))
        self.assertIn("access", asked)
        scan = files[self.SCAN]
        self.assertEqual((scan["status"], scan["ocr"]), ("ready", {"pages": 1, "low_quality": 0}))

    def test_a_scan_still_being_read_says_so(self):
        scan = self.run_scan({"state": "pending"})[self.SCAN]
        self.assertEqual((scan["status"], scan["reason_code"]), ("unreadable", "ocr_pending"))


class ChatAnswerPptxSaveTest(TaskHttpCase):
    """S3: the Office chat's answer is saved as a presentation, as it is as a Word file."""
    ANSWER = ("\u00cdme a k\u00e9rt prezent\u00e1ci\u00f3:\n\n## C\u00e9lok\n- Gyorsabb \u00fczem\n\n"
              "## L\u00e9p\u00e9sek\n- Bevezet\u00e9s\n\n---\n**Adatkontroll & Audit Info:**\n"
              "* **Audit ID:** abc123")

    def save(self, fmt):
        kept = {}

        def keep(user, drive, name, content):
            kept.update(name=name, content=content)
            return name

        with patch.object(self.service.FILES, "save", side_effect=keep):
            status, body = self.call("POST", "/api/v1/ui/save", {
                "name": "answer", "text": self.ANSWER, "format": fmt, "kind": "answer",
                "lang": "hu"})
        return status, body, kept

    def test_a_chat_answer_is_saved_as_slides_in_office_mode(self):
        status, body, kept = self.save("pptx")
        self.assertEqual((status, body["format"], body["name"]), (200, "pptx", "answer.pptx"), body)
        z = zipfile.ZipFile(io.BytesIO(kept["content"]))
        self.assertIsNone(z.testzip())
        slides = [n for n in z.namelist() if n.endswith(".xml") and n.startswith("ppt/slides/slide")]
        # the cover is named by the file (50/5, AI6)
        self.assertEqual(3, len(slides))
        text = "".join(z.read(n).decode("utf-8") for n in slides)
        self.assertIn("<a:t>answer</a:t>", text)
        self.assertIn("<a:t>C\u00e9lok</a:t>", text)
        for gone in ("\u00cdme a k\u00e9rt", "Audit", "Adatkontroll"):
            self.assertNotIn(gone, text)

    def test_the_other_formats_are_still_offered(self):
        for fmt in ("docx", "pdf", "md"):
            self.assertEqual(self.save(fmt)[0], 200, fmt)

    def slide_parts(self, kept):
        z = zipfile.ZipFile(io.BytesIO(kept["content"]))
        return z, "".join(z.read(n).decode("utf-8") for n in sorted(z.namelist())
                          if n.startswith("ppt/slides/slide"))

    def test_the_default_slide_master_of_the_library_carries_the_slides(self):
        library = template_library.TemplateLibrary(os.path.join(self.dir.name, "templates"))
        potx = template_set.pptx([{"layout": "title", "title": "Q3 old", "lines": ["old"]}],
                                 "Master", template=True)
        entry = library.add(potx, "Arculat.potx", "admin", all_rooms=True)
        hidden = library.add(potx, "Rejtett.potx", "admin", rooms=[OTHER])
        with patch.object(self.service, "TEMPLATE_LIBRARY", library):
            z, plain = self.slide_parts(self.save("pptx")[2])
            self.assertNotIn("ppt/media/logo.png", z.namelist())
            library.set_default(entry["id"], "admin")
            status, body, kept = self.save("pptx")
            self.assertEqual((status, body["format"]), (200, "pptx"))
            z, mastered = self.slide_parts(kept)
            self.assertEqual(z.read("ppt/media/logo.png"), template_set.LOGO)
            self.assertIn('<p:ph type="body" idx="1"/>', mastered)
            self.assertIn("C\u00e9lok", mastered)
            self.assertNotIn("Q3 old", b"".join(z.read(n) for n in z.namelist()).decode(
                "utf-8", "ignore"))
            self.assertEqual(self.save("docx")[0], 200)
            # a master the caller does not see (Matrix AI: another room's) is not used
            library.set_default(hidden["id"], "admin")
            with patch.object(self.service, "library_rooms", lambda drives, access: [ROOM]):
                z, other = self.slide_parts(self.save("pptx")[2])
            self.assertNotIn("ppt/media/logo.png", z.namelist())
            self.assertEqual(other, plain)
            library.set_default(None, "admin")
            self.assertEqual(self.slide_parts(self.save("pptx")[2])[1], plain)


class TaskSwitchTest(TaskHttpCase):
    def test_the_task_needs_workspace_mode_and_the_switch(self):
        job_id = self.finished()
        with patch.object(self.service, "OFFICE_TASK", office_task.settings({})):
            self.assertEqual(self.ask(), (403, {"ok": False, "error": "office_agent_off"}))
            self.assertEqual(self.task("get", job_id)[0], 403)
        with patch.object(self.service, "APP_MODE", self.service.APP_ANALYST):
            self.assertEqual(self.ask()[0], 403)
            self.assertEqual(self.task("approve", job_id)[0], 403)
        self.assertEqual(self.task("get", job_id)[0], 200)

    def test_the_chat_prompt_knows_the_box_only_in_the_office_app(self):
        # R-M14: the office chat gets the box capabilities and its drives; Matrix does not.
        seen = []

        def generate(query, contexts, **kwargs):
            seen.append(kwargs.get("office"))
            return "ok", "fake"

        def search(path, body):
            return {"ok": True, "contexts": []}

        with patch.object(self.service.llm, "generate", generate), \
                patch.object(self.service, "rag_post_json", search):
            status, _ = self.call("POST", "/api/v1/ui/query", {"query": "Mennyi a koltseg?"})
            self.assertEqual(status, 200)
            with patch.object(self.service, "APP_MODE", self.service.APP_ANALYST):
                self.assertEqual(self.call("POST", "/api/v1/ui/query",
                                           {"query": "Mennyi a koltseg?"})[0], 200)
        self.assertEqual(seen, [{"drives": ["cases"]}, None])

    def test_an_ask_without_a_task_is_the_chat_as_before(self):
        with patch.object(self.service, "_job_worker", lambda *a: None):
            status, body = self.call("POST", "/api/v1/ui/ask", {"query": QUERY})
        self.assertEqual(status, 202)
        self.assertNotIn("kind", body)


class TaskScopeTest(TaskHttpCase):
    def test_one_path_outside_the_scope_refuses_the_whole_request(self):
        status, body = self.ask(folders=[ROOM + "/q3", OTHER + "/q3"])
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        status, body = self.ask(files=[ROOM + "/q3/../../other/x.csv"])
        self.assertEqual((status, body["error"]), (400, "invalid_path"))
        status, body = self.ask(folders=[ROOM + "/q3"], drives=(ROOM + "/", OTHER + "/"),
                                drive=ROOM + "/")
        self.assertEqual(status, 202)
        self.wait(body["job_id"])
        self.assertEqual(len(self.service.JOBS.list("anna", ROOM + "/")), 1)
        self.assertEqual([c[0] for c in self.model.calls].count("plan"), 1)

    def test_a_pack_spans_the_granted_drives_the_client_names(self):
        # R-K5 3/2: the panel picks files on several drives, the box decides the scope.
        both = (ROOM + "/", OTHER + "/")
        self.assertEqual(self.upload(OTHER + "/q3/koltseg.csv", CSV, drives=both)[0], 202)
        self.worker.drain()

        def ask(drives, folders=(ROOM + "/q3", OTHER + "/q3"), files=()):
            body = {"query": QUERY, "task": {"folders": list(folders), "files": list(files)}}
            if drives is not None:
                body["drives"] = drives
            return self.call("POST", "/api/v1/ui/ask", body, drives=both)

        status, body = ask([ROOM, "/storage/drives/hr"])
        self.assertEqual(status, 403, body)
        status, body = ask([ROOM])
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        for path in ("/etc/passwd", "/storage/local/cases/q3/koltseg.csv"):
            status, body = ask([ROOM, OTHER], folders=(), files=[path])
            self.assertEqual((status, body["error"]), (403, "out_of_scope"), path)
        status, body = ask([ROOM, OTHER], folders=(), files=[OTHER + "/q3/../../cases/x.csv"])
        self.assertEqual((status, body["error"]), (400, "invalid_path"))
        self.assertEqual(self.service.JOBS.list("anna", ROOM + "/"), [])
        status, body = ask([ROOM, OTHER])
        self.assertEqual((status, body["files"]), (202, 2), body)
        self.wait(body["job_id"], drives=both)
        job = self.service.JOBS.get("anna", ROOM + "/", body["job_id"])
        self.assertEqual(job["request"]["scope_drives"], [ROOM, OTHER])
        self.assertEqual(sorted(f["path"] for f in job["result"]["pack"]["files"]),
                         [ROOM + "/q3/koltseg.csv", OTHER + "/q3/koltseg.csv"])
        # A job of the drive it was started on, not of the other drive.
        self.assertEqual(self.service.JOBS.list("anna", OTHER + "/"), [])

    def test_a_missing_or_hidden_path_is_not_found(self):
        status, body = self.ask(folders=[ROOM + "/nincs"])
        self.assertEqual((status, body["error"]), (404, "missing"))
        self.write_rules({"paths": {ROOM + "/q3": {"deny": ["user:anna"]}}})
        status, body = self.ask(folders=[ROOM + "/q3"])
        self.assertEqual(status, 404)
        self.assertEqual(self.model.calls, [])

    def test_a_run_checks_the_pack_again(self):
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        first = self.ask()[1]["job_id"]
        self.assertTrue(self.model.entered.wait(5))
        second = self.ask()[1]["job_id"]
        self.write_rules({"paths": {ROOM + "/q3": {"deny": ["user:anna"]}}})
        self.model.hold.set()
        self.wait(first)
        status, body = self.wait(second)
        self.assertEqual((status, body["error"]), (404, "missing"))


class Hanging:
    """AK16 follow-up: the model of a task whose calls that `hangs(system)` says wait, as a
    stuck model server would, until the call's abort event is set (the cut the gate makes)."""

    def __init__(self, inner, hangs):
        self.inner, self.hangs = inner, hangs
        self.hung = []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def __call__(self, system, user, **kwargs):
        if self.hangs(system):
            self.hung.append(system[:40])
            event = gpu_gate.abort_event()
            if event is None or not event.wait(20):
                raise AssertionError("a hung call was never cut")
            raise llm.GenerationCancelled("generation cancelled")
        return self.inner(system, user, **kwargs)


def _is_editor(system):
    return not system.startswith(("You choose", "You are the planner",
                                  "You are the table analyst"))


class TaskRunTest(TaskHttpCase):
    def test_a_report_phase_past_its_time_leaves_the_editors_text_out_and_the_result_partial(self):
        # AK16 follow-up (53/6): the editor's call stuck; the task is not "running" for 2 hours
        self.model = Hanging(RoleModel(group_plan()), _is_editor)
        with patch.object(self.service, "OFFICE_TASK",
                          dict(self.service.OFFICE_TASK, report_seconds=1.0)):
            started = time.monotonic()
            job_id = self.finished()
        self.assertLess(time.monotonic() - started, 12)
        status, view = self.task("get", job_id)
        self.assertEqual((status, view["task_status"]), (200, "partial"))
        self.assertEqual(self.call("GET", "/api/v1/ui/jobs")[1]["jobs"][0]["status"], "done")
        draft = view["draft"]
        self.assertEqual(draft["editor"]["status"], "failed")
        self.assertEqual(draft["stop_code"], task_report.PHASE_LIMIT)
        self.assertIn(task_report.phrase("stop_phase_report", draft["lang"]), draft["stop_line"])
        self.assertEqual(view["result"]["tables"][0]["rows"], [["X", 15], ["Y", 7]])
        self.assertEqual(view["outputs"], ["report"])

    def test_a_cancel_in_the_report_phase_is_still_a_cancel(self):
        self.model = Hanging(RoleModel(group_plan()), _is_editor)
        status, body = self.ask()
        self.assertEqual(status, 202, body)
        deadline = time.time() + 10
        while not self.model.hung and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.model.hung)
        status, body = self.call("POST", "/api/v1/ui/jobs/cancel", {"job_id": body["job_id"]})
        self.assertEqual((status, body["cancel_requested"]), (202, True))
        status, done = self.wait(body["job_id"])
        self.assertEqual((done["status"], done["error"]), ("cancelled", "cancelled"))
    def test_a_task_runs_in_the_task_class_and_keeps_its_draft(self):
        status, body = self.ask()
        self.assertEqual((status, body["kind"], body["files"]), (202, office_task.KIND, 1))
        status, done = self.wait(body["job_id"])
        self.assertEqual((status, done["status"], done["task_status"]),
                         (200, "done", office_agent.DONE))
        self.assertEqual(done["result"]["tables"][0]["rows"], [["X", 15], ["Y", 7]])
        self.assertEqual([c[0] for c in self.model.calls], ["select", "plan", "sql", "other"])
        self.assertEqual({c[1] for c in self.model.calls}, {"task"})
        status, view = self.task("get", body["job_id"])
        self.assertEqual(status, 200)
        self.assertEqual(view["draft"]["title"], "Koltseg csoportonkent")
        self.assertEqual(view["items"], [ROOM + "/q3"])
        self.assertEqual([s["status"] for s in view["steps"]], ["done"])
        self.assertEqual(view["pack"]["files"][0]["path"], ROOM + "/q3/koltseg.csv")
        self.assertIsNone(view["approved"])
        status, jobs = self.call("GET", "/api/v1/ui/jobs")
        self.assertEqual([j["kind"] for j in jobs["jobs"]], [office_task.KIND])
        self.assertEqual([j["task_status"] for j in jobs["jobs"]], [office_agent.DONE])

    def test_an_empty_task_says_why_and_offers_nothing_to_approve(self):
        """K1: a task that computed nothing still has a report, worded by the code (no
        editor call): the reason and the steps not computed; it cannot be approved."""
        self.model = RoleModel(group_plan(), sql_replies=(sql("SELECT nincs FROM koltseg"),))
        job_id = self.finished()
        status, view = self.task("get", job_id)
        self.assertEqual((status, view["task_status"]), (200, "empty"))
        self.assertNotIn("other", [c[0] for c in self.model.calls])
        draft = view["draft"]
        self.assertEqual(draft["status_line"], task_report.phrase("status_failed", draft["lang"]))
        self.assertEqual(draft["stop_line"],
                         task_report.phrase("stop_steps_failed", draft["lang"]))
        self.assertTrue(draft["not_computed_lines"])
        self.assertEqual(view["outputs"], [])
        self.assertEqual(self.task("approve", job_id)[1]["error"], "no_draft")
        self.assertEqual(self.task("save", job_id)[1]["error"], "not_approved")

    def test_the_product_computes_what_the_engine_does_on_the_same_pack(self):
        job_id = self.finished()
        product = self.task("get", job_id)[1]
        pack = workpack.build(workpack.StoreSource(self.store), [ROOM + "/q3"],
                              scope.rebuild(ROOM, [ROOM]),
                              workpack.rag_extractor(self.rag.post_json),
                              result_folder="agent_outputs")
        store = TableStore()
        self.addCleanup(store.close)
        pack.load(store)
        description, texts = office_agent.pack_inputs(pack, store)
        model = RoleModel(group_plan())
        direct = office_agent.run(QUERY, store, description, texts, model=model)
        report = task_report.describe(direct, model, store=store, texts=texts)
        for key in ("status", "error", "lang", "plan", "steps", "tables", "questions",
                    "parameters", "methods", "recipes", "controls", "sources", "text"):
            self.assertEqual(product["result"][key], direct[key], key)
        self.assertEqual(product["draft"], report)
        self.assertEqual([c[0] for c in self.model.calls], [c[0] for c in model.calls])

    def test_one_task_runs_at_a_time_and_a_queued_one_is_cancelled(self):
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        first = self.ask()[1]["job_id"]
        self.assertTrue(self.model.entered.wait(5))
        status, body = self.ask()
        self.assertEqual((status, body["queue_position"]), (202, 1))
        second = body["job_id"]
        self.assertEqual(self.task("get", second)[1]["queue_position"], 1)
        status, body = self.call("POST", "/api/v1/ui/jobs/cancel", {"job_id": second})
        self.assertEqual((status, body["status"]), (200, "cancelled"))
        self.assertEqual(len(self.model.calls), 1)
        self.model.hold.set()
        self.assertEqual(self.wait(first)[1]["status"], "done")
        self.assertEqual(self.task("get", second)[1]["status"], "cancelled")

    def test_a_task_is_refused_before_it_exists_while_the_box_shuts_down(self):
        self.tasks.set_draining(True)
        status, body = self.ask()
        self.assertEqual((status, body["error"]), (409, "box_shutting_down"))
        # the queue closed between the check and the submit: the job is dropped, not "cancelled"
        with patch.object(self.tasks, "draining", return_value=False):
            status, body = self.ask()
        self.assertEqual((status, body["error"]), (409, "box_shutting_down"))
        self.assertEqual(self.call("GET", "/api/v1/ui/jobs")[1]["jobs"], [])

    def test_the_shutdown_counts_a_running_task_once(self):
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        self.ask()
        self.assertTrue(self.model.entered.wait(5))
        # it runs in the task queue and holds a heavy slot for its model call
        self.assertEqual(self.service._power_job_counts(), (1, 0))

    def test_a_task_cut_by_the_shutdown_stays_interrupted_with_its_reason(self):
        import box_power
        boot = "a1cae9ab-cefd-428a-8947-163eb5088a23"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with open(os.path.join(folder.name, "state.json"), "w", encoding="utf-8") as handle:
            json.dump({"phase": "stopping", "boot_id": boot, "action": "reboot",
                       "mode": "now"}, handle)
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        job_id = self.ask()[1]["job_id"]
        self.assertTrue(self.model.entered.wait(5))
        with patch.object(self.service, "POWER", box_power.PowerChannel(folder.name, boot_id=boot)):
            self.assertTrue(self.service._power_tick())
        self.model.hold.set()
        deadline = time.time() + 10
        while self.tasks.counts() != (0, 0) and time.time() < deadline:
            time.sleep(0.05)
        job = self.task("get", job_id)[1]
        self.assertEqual((job["status"], job["error"]), ("interrupted", "box_restart"))

    def test_an_unfinished_job_of_a_restart_is_marked_with_its_reason(self):
        import box_power
        boot = "a1cae9ab-cefd-428a-8947-163eb5088a23"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with open(os.path.join(folder.name, "state.json"), "w", encoding="utf-8") as handle:
            json.dump({"phase": "stopping", "boot_id": "an-earlier-boot", "action": "poweroff"},
                      handle)
        channel = box_power.PowerChannel(folder.name, boot_id=boot)
        store = jobstore.JobStore(self.jobs_dir.name)
        store.create("j1", "u", "/d", {"origin": "background"})
        store.start("u", "/d", "j1")
        restarted = jobstore.JobStore(self.jobs_dir.name, interrupt_cause=channel.interrupt_cause)
        job = restarted.get("u", "/d", "j1")
        self.assertEqual((job["status"], job["error"]), ("interrupted", "box_shutdown"))

    def test_ak16_a_job_the_adapter_s_own_restart_cut_says_so_by_its_code(self):
        # test 21: a task cut by the time zone's restart showed a bare "Interrupted"
        store = jobstore.JobStore(self.jobs_dir.name)
        store.create("j1", "u", "/d", {"origin": "background"})
        store.start("u", "/d", "j1")
        job = jobstore.JobStore(self.jobs_dir.name).get("u", "/d", "j1")
        self.assertEqual((job["status"], job["error"]), ("interrupted", "adapter_restart"))

    def test_the_status_names_the_shutdown_under_way_without_who_asked(self):
        import box_power
        boot = "a1cae9ab-cefd-428a-8947-163eb5088a23"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.assertIsNone(self.service.status_payload(False, False)["shutdown"])
        with open(os.path.join(folder.name, "state.json"), "w", encoding="utf-8") as handle:
            json.dump({"phase": "draining", "boot_id": boot, "action": "reboot", "mode": "wait",
                       "by": "admin"}, handle)
        with patch.object(self.service, "POWER", box_power.PowerChannel(folder.name, boot_id=boot)):
            shutdown = self.service.status_payload(False, False)["shutdown"]
        self.assertEqual(shutdown, {"phase": "draining", "action": "reboot"})

    def test_a_running_task_stops_after_its_model_call(self):
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        job_id = self.ask()[1]["job_id"]
        self.assertTrue(self.model.entered.wait(5))
        status, body = self.call("POST", "/api/v1/ui/jobs/cancel", {"job_id": job_id})
        self.assertEqual((status, body["cancel_requested"]), (202, True))
        self.model.hold.set()
        status, body = self.wait(job_id)
        self.assertEqual((body["status"], body["error"]), ("cancelled", "cancelled"))
        self.assertEqual([c[0] for c in self.model.calls], ["select"])
        self.assertEqual(self.task("approve", job_id)[0], 409)

    def test_a_long_named_file_with_a_total_row_loads_beside_its_totals(self):
        """Q6: a file whose table name reaches the length limit, with a total
        row, stopped the task with "OperationalError: table ... already exists"."""
        name = "Heti_penzugyi_osszesito_2026-11-23_2026-11-28_osszesito_munkalap"
        weekly = ("Nap,Tetel,Netto\nhetfo,A,100\nkedd,B,40\n\u00d6sszesen,,140\n").encode("utf-8")
        status, _ = self.upload(ROOM + "/q3/%s.csv" % name, weekly)
        self.assertEqual(status, 202)
        self.worker.drain()
        status, done = self.wait(self.ask()[1]["job_id"])
        self.assertEqual((status, done["status"], done["task_status"]),
                         (200, "done", office_agent.DONE), done)

    def test_an_unexpected_error_reaches_the_user_as_a_code(self):
        """Q6: the user never sees the raw text of an internal error."""
        import sqlite3
        with patch.object(office_agent, "pack_inputs",
                          side_effect=sqlite3.OperationalError("table t already exists")):
            job_id = self.ask()[1]["job_id"]
            status, body = self.wait(job_id)
        self.assertEqual((body["status"], body["error"]), ("error", "internal_error"))
        self.assertNotIn("already exists", json.dumps(body))
        self.assertNotIn("OperationalError", json.dumps(body))

    def test_another_user_neither_sees_nor_stops_a_task(self):
        job_id = self.finished()
        for route in ("get", "approve", "save", "answer"):
            status, body = self.task(route, job_id, user="bela")
            self.assertEqual(status, 404, route)
        status, _ = self.call("POST", "/api/v1/ui/jobs/cancel", {"job_id": job_id}, user="bela")
        self.assertEqual(status, 404)
        status, jobs = self.call("GET", "/api/v1/ui/jobs", user="bela")
        self.assertEqual(jobs["jobs"], [])
        self.assertEqual(self.task("get", "../" + job_id)[0], 404)


class TracingModel(RoleModel):
    """RoleModel that answers as office_agent.LlmModel does over llm._chat_call: each
    call traced (llm.traced_calls) and its reply with the hashes of the call."""

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        content = super().__call__(system, user, history=history, num_predict=num_predict,
                                   timeout=timeout, sampling=sampling)
        entry = {"in": llm.digest([system, user, history, num_predict]),
                 "out": llm.digest(content), "tokens": 5, "done": "stop"}
        if llm.traced() is not None:
            llm.traced().append(entry)
        return {"content": content, "tokens": 5, "input_sha": entry["in"],
                "output_sha": entry["out"]}


class TaskTraceTest(TaskHttpCase):
    """36/1 (Z1): where two runs of the same task part, from the job and the log alone:
    the pack's hash and each model call's input and output hash, no text."""

    def test_two_runs_of_the_same_task_leave_the_same_trace_and_the_log_no_text(self):
        traces, logs = [], []
        for _ in range(2):
            self.model = TracingModel(group_plan())
            log = io.StringIO()
            with patch.object(sys, "stderr", log):
                view = self.task("get", self.finished())[1]
            traces.append(view["run_trace"])
            logs.append(log.getvalue())
        first, second = traces
        self.assertEqual(first, second)
        self.assertEqual([call["role"] for call in first["calls"]],
                         ["select", "plan", "sql", None])
        self.assertEqual([path for path, _ in first["files"]], [ROOM + "/q3/koltseg.csv"])
        self.assertTrue(first["pack"] and first["run"])
        lines = [line for line in logs[0].splitlines() if " trace " in line or " call " in line]
        self.assertEqual(len(lines), 5, logs[0])
        self.assertIn("run=%s pack=%s" % (first["run"], first["pack"]), lines[-1])
        for text in ("koltseg", "Csoport", QUERY, "Koltseg csoportonkent"):
            self.assertNotIn(text, "\n".join(lines))

    def test_a_reply_that_differs_shows_in_the_run_hash_and_that_call_only(self):
        self.model = TracingModel(group_plan())
        first = self.task("get", self.finished())[1]["run_trace"]
        self.model = TracingModel(group_plan(), sql_replies=(
            sql('SELECT csoport AS "Csoport", sum(osszeg) AS "Osszeg" FROM koltseg '
                'GROUP BY csoport ORDER BY 1'),))
        second = self.task("get", self.finished())[1]["run_trace"]
        self.assertNotEqual(first["run"], second["run"])
        self.assertEqual(first["pack"], second["pack"])
        parted = [number for number, (one, other) in enumerate(zip(first["calls"],
                                                                     second["calls"]))
                  if one != other]
        self.assertEqual(parted[0], 2)
        self.assertEqual(first["calls"][2]["in"], second["calls"][2]["in"])


class TaskQuestionTest(TaskHttpCase):
    def setUp(self):
        super().setUp()
        self.model = RoleModel(group_plan(questions=[QUESTION]), [ONE])

    def test_data_no_file_holds_is_asked_back_once_instead_of_no_result(self):
        """W3 (T03): the request asks for data the files lack and nothing could be
        computed: the task asks what was meant (not "no result"); answered, the new run
        knows the answer and, still lacking it, ends without a result as before."""
        self.model = RoleModel(group_plan(needs=[{"data": "a 2025-ös kötbérek", "found": ""}]),
                               [sql("SELECT nincs FROM koltseg")])
        job_id = self.finished()
        view = self.task("get", job_id)[1]
        self.assertEqual(view["task_status"], office_agent.QUESTION)
        self.assertEqual([(q["name"], q["kind"]) for q in view["questions"]],
                         [("missing_data", "missing_input")])
        self.assertIn("a 2025-ös kötbérek", view["questions"][0]["question"])
        status, body = self.task("answer", job_id, answers={"missing_data": "a 2024-es"})
        self.assertEqual(status, 202, body)
        status, done = self.wait(body["job_id"])
        self.assertEqual(done["task_status"], "empty")
        follow = self.task("get", body["job_id"])[1]
        self.assertEqual(follow["params"], {"missing_data": "a 2024-es"})
        self.assertEqual(follow["questions"], [])

    def test_a_question_reaches_the_caller_and_the_answer_continues_the_task(self):
        job_id = self.finished()
        status, view = self.task("get", job_id)
        self.assertEqual(view["task_status"], office_agent.QUESTION)
        self.assertEqual([q["name"] for q in view["questions"]], ["csoport"])
        self.assertIsNone(view["draft"])
        self.assertEqual(self.task("approve", job_id)[1]["error"], "no_draft")
        status, body = self.task("answer", job_id, answers={"masik": "Y"})
        self.assertEqual((status, body["error"]), (400, "unknown_question"))
        self.assertEqual(self.task("answer", job_id, answers={})[0], 400)
        status, body = self.task("answer", job_id, answers={"csoport": "Y"})
        self.assertEqual((status, body["continues"]), (202, job_id))
        follow = body["job_id"]
        self.assertEqual(self.task("answer", job_id, answers={"csoport": "X"})[1]["error"],
                         "answered")
        status, done = self.wait(follow)
        self.assertEqual(done["task_status"], office_agent.DONE)
        self.assertEqual(done["result"]["tables"][0]["rows"], [["Y", 7]])
        self.assertEqual(self.task("get", job_id)[1]["answered_by"], follow)
        view = self.task("get", follow)[1]
        self.assertEqual((view["params"], view["continues"]), ({"csoport": "Y"}, job_id))
        self.assertEqual(self.task("answer", follow, answers={"csoport": "X"})[1]["error"],
                         "no_question")

    def test_an_answer_runs_in_the_scope_the_caller_has_now(self):
        both = (ROOM + "/", OTHER + "/")
        status, _ = self.upload(OTHER + "/q3/koltseg.csv", CSV, drives=both)
        self.assertEqual(status, 202)
        self.worker.drain()
        job_id = self.finished(folders=[ROOM + "/q3", OTHER + "/q3"], drives=both)
        status, body = self.task("answer", job_id, answers={"csoport": "Y"},
                                 drives=(ROOM + "/",))
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        status, body = self.task("answer", job_id, answers={"csoport": "Y"}, drives=both)
        self.assertEqual(status, 202)
        self.wait(body["job_id"])

    def test_an_answer_may_add_files_on_the_granted_drives(self):
        # R-M13 (E42): the missing file is named with the answer; the box
        # decides the scope, the client only names paths.
        both = (ROOM + "/", OTHER + "/")
        self.assertEqual(self.upload(OTHER + "/q3/koltseg.csv", CSV, drives=both)[0], 202)
        self.worker.drain()
        status, sent = self.call("POST", "/api/v1/ui/ask",
                                 {"query": QUERY, "drives": [ROOM],
                                  "task": {"folders": [ROOM + "/q3"]}}, drives=both)
        self.assertEqual(status, 202, sent)
        job_id = sent["job_id"]
        self.wait(job_id, drives=both)
        added = OTHER + "/q3/koltseg.csv"
        for files, who, code, error in (
                ([added], (ROOM + "/",), 403, "out_of_scope"),
                (["/etc/passwd"], both, 403, "out_of_scope"),
                (["/storage/drives/hr/x.csv"], both, 403, "out_of_scope"),
                ([OTHER + "/q3/../../cases/x.csv"], both, 400, "invalid_path"),
                ("x", both, 400, "invalid_task")):
            status, body = self.task("answer", job_id, files=files, drives=who)
            self.assertEqual((status, body["error"]), (code, error), files)
        self.assertIsNone(self.task("get", job_id, drives=both)[1]["answered_by"])
        status, body = self.task("answer", job_id, files=[added], drives=both)
        self.assertEqual(status, 202, body)
        follow = body["job_id"]
        self.wait(follow, drives=both)
        job = self.service.JOBS.get("anna", ROOM + "/", follow)
        self.assertEqual(job["request"]["scope_drives"], [ROOM, OTHER])
        self.assertEqual(job["request"]["items"], [ROOM + "/q3", added])
        self.assertEqual(sorted(f["path"] for f in job["result"]["pack"]["files"]),
                         [ROOM + "/q3/koltseg.csv", added])
        view = self.task("get", follow, drives=both)[1]
        self.assertEqual((view["added_items"], view["question_round"]), ([added], 1))
        self.assertIn(added, job["request"]["answered"][-1]["answer"])


class TaskQuestionRoundsTest(TaskHttpCase):
    """R-M13: a task that asks again after every answer stops asking after
    ADAPTER_TASK_QUESTION_ROUNDS answered rounds and computes with its defaults."""

    def setUp(self):
        super().setUp()
        self.model = AskingModel()

    def test_the_answers_reach_the_next_run_and_the_rounds_are_capped(self):
        job_id = self.finished()
        for round_ in (1, 2):
            view = self.task("get", job_id)[1]
            self.assertEqual(view["task_status"], office_agent.QUESTION, round_)
            name = view["questions"][0]["name"]
            status, body = self.task("answer", job_id, answers={name: "Y"})
            self.assertEqual(status, 202, body)
            previous, job_id = job_id, body["job_id"]
            self.wait(job_id)
            self.assertIn("- %s -> Y (parameter %s)" % (view["questions"][0]["question"], name),
                          self.model.prompts[-1])
            status, jobs = self.call("GET", "/api/v1/ui/jobs")
            listed = {job["job_id"]: job for job in jobs["jobs"]}
            self.assertEqual(listed[previous]["answered_by"], job_id)
        view = self.task("get", job_id)[1]
        # X24: computed with an answer nobody gave: partial, not done
        self.assertEqual((view["task_status"], view["question_round"], view["question_limit"]),
                         (office_agent.PARTIAL, 2, 2))
        self.assertEqual(view["result"]["error"]["code"], "assumed")
        self.assertEqual([q["status"] for q in view["result"]["questions"]], ["assumed"])
        lang = view["draft"]["lang"]
        self.assertEqual(view["draft"]["assumptions"][0],
                         task_report.phrase("question_limit", lang, n=2))
        self.assertEqual(self.task("answer", job_id, answers={"q3": "Y"})[1]["error"],
                         "no_question")

    def test_the_rounds_follow_the_setting(self):
        conf = office_task.settings({"ADAPTER_OFFICE_AGENT": "on",
                                     "ADAPTER_TASK_QUESTION_ROUNDS": "1"})
        with patch.object(self.service, "OFFICE_TASK", conf):
            job_id = self.finished()
            name = self.task("get", job_id)[1]["questions"][0]["name"]
            status, body = self.task("answer", job_id, answers={name: "Y"})
            self.wait(body["job_id"])
            self.assertEqual(self.task("get", body["job_id"])[1]["task_status"],
                             office_agent.PARTIAL)
        for raw in ("0", "11", "x"):
            self.assertEqual(office_task.settings({"ADAPTER_TASK_QUESTION_ROUNDS": raw})
                             ["question_rounds"], office_task.DEFAULT_QUESTION_ROUNDS, raw)


class AskingModel(RoleModel):
    """A planner that asks a new question after every answer (UC16), under a
    new name and in new words; every planner prompt is kept."""

    def __init__(self):
        super().__init__(None, [SUM])
        self.prompts = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        if system.startswith("You are the planner"):
            self.prompts.append(user)
            n = len(self.prompts)
            asked = ("Hogyan kezeljük a hiányzó sorokat?", "Melyik dátum a fordulónap?",
                     "Mekkora legyen az eltérési küszöbérték?", "Ki hagyja jóvá a riportot?")
            self.plan = group_plan(questions=[{
                "name": "q%d" % n, "question": asked[(n - 1) % len(asked)],
                "default": "X"}])
        return super().__call__(system, user, history, num_predict, timeout, sampling)


class TaskSaveTest(TaskHttpCase):
    def saved_events(self):
        return [event for event in reversed(self.store.tail_events())
                if event["action"] == "agent_result"]

    def test_nothing_is_saved_before_the_approval(self):
        job_id = self.finished()
        status, body = self.task("save", job_id, format="docx")
        self.assertEqual((status, body["error"]), (409, "not_approved"))
        self.assertEqual(self.task("save", job_id, format="txt")[0], 400)
        self.assertEqual(self.saved_events(), [])

    def test_the_saved_name_has_the_callers_local_time(self):
        # R-Kö2 (E57): the browser's UTC offset, whatever the container's TZ
        job_id = self.finished()
        self.task("approve", job_id)
        before = time.time()
        status, local = self.task("save", job_id, format="docx", utc_offset=-600)
        self.assertEqual(status, 200, local)
        stamps = {time.strftime("%Y-%m-%d %H-%M", time.gmtime(moment - 600 * 60))
                  for moment in (before, time.time())}
        self.assertIn(local["name"][:16], stamps, local)

    def test_an_approved_result_can_be_saved_as_pdf(self):
        job_id = self.finished()
        self.task("approve", job_id)
        status, pdf = self.task("save", job_id, format="pdf")
        self.assertEqual(status, 200, pdf)
        self.assertTrue(pdf["transferred"] and pdf["path"].endswith("Koltseg csoportonkent.pdf"))
        self.assertEqual(pdf["format"], "pdf")
        self.worker.drain()
        self.assertTrue(self.store.read_bytes(pdf["path"]).startswith(b"%PDF"))

    def test_an_approved_result_goes_into_the_room_and_is_indexed(self):
        job_id = self.finished()
        status, body = self.task("approve", job_id)
        self.assertEqual((status, body["approved"]["by"]), (200, "anna"))
        self.assertEqual(self.task("approve", job_id)[1]["approved"], body["approved"])
        status, docx = self.task("save", job_id, format="docx")
        self.assertEqual(status, 200, docx)
        self.assertTrue(docx["transferred"])
        # AH9: the reply names the drive the result went to (the server decides)
        self.assertEqual((docx["drive"], docx["drive_name"]), (ROOM, ROOM.rsplit("/", 1)[-1]))
        self.assertRegex(docx["path"], r"^%s/agent_outputs/anna/\d{4}-\d\d-\d\d \d\d-\d\d "
                                       r"Koltseg csoportonkent\.docx$" % ROOM)
        status, again = self.task("save", job_id, format="docx")
        self.assertTrue(again["path"].endswith("Koltseg csoportonkent (2).docx"), again)
        status, xlsx = self.task("save", job_id, format="xlsx")
        self.assertTrue(xlsx["path"].endswith(".xlsx"))
        self.worker.drain()
        for saved in (docx, again, xlsx):
            data = self.store.read_bytes(saved["path"])
            zipfile.ZipFile(io.BytesIO(data)).testzip()
            self.assertEqual(saved["upload"]["status"], "queued")
        # AH6: a standalone box keeps its own outputs out of the search.
        self.assertEqual(self.store.record(docx["upload"]["id"])["status"], "stored")
        self.assertNotIn(docx["path"], self.rag.paths("/index/upsert/file/check"))
        self.assertEqual([(e["path"], e["job"], e["transferred"], e["sha256"])
                          for e in self.saved_events()],
                         [(docx["path"], job_id, True, docx["sha256"]),
                          (again["path"], job_id, True, again["sha256"]),
                          (xlsx["path"], job_id, True, xlsx["sha256"])])
        self.assertEqual(self.saved_events()[0]["upload"], docx["upload"]["id"])
        self.assertEqual([(e["user"], e["job"]) for e in self.store.tail_events()
                          if e["action"] == "agent_approve"], [("anna", job_id)])
        view = self.task("get", job_id)[1]
        self.assertEqual([s["path"] for s in view["saves"]],
                         [docx["path"], again["path"], xlsx["path"]])
        self.assertEqual(view["saves"][0]["sha256"], docx["sha256"])

    def test_the_next_task_leaves_the_result_folder_out(self):
        job_id = self.finished(folders=[ROOM])
        self.task("approve", job_id)
        self.task("save", job_id, format="xlsx")
        self.worker.drain()
        status, body = self.ask(folders=[ROOM])
        self.assertEqual((status, body["files"]), (202, 1))
        self.wait(body["job_id"])

    def test_a_room_that_cannot_take_it_leaves_the_copy_for_download(self):
        job_id = self.finished()
        self.task("approve", job_id)
        with patch.object(self.service.Handler, "_store_writer", lambda handler: False):
            status, body = self.task("save", job_id, format="docx")
        self.assertEqual((status, body["transferred"], body["reason"]),
                         (200, False, "not_allowed"))
        self.assertIn("download", body)
        self.store.max_bytes = 10
        status, body = self.task("save", job_id, format="docx")
        self.assertEqual((body["transferred"], body["reason"]), (False, "too_large"))
        self.assertEqual([(e["path"], e["transferred"], e["reason"])
                          for e in self.saved_events()],
                         [(ROOM, False, "not_allowed"), (ROOM, False, "too_large")])

    def test_a_vivesecbox_drive_gets_the_file_over_the_channel(self):
        job_id = self.finished()
        self.task("approve", job_id)
        sent = []

        class Channel:
            reply = {"error": "permission"}

            def put_file(self, user, drive, name, content, **kwargs):
                sent.append((user, drive, name))
                return self.reply

        channel = Channel()
        with patch.object(self.service, "_store_holds", lambda path: False), \
                patch.object(self.service.Handler, "_box_user", lambda handler: "box-anna"), \
                patch.object(self.service, "WSFS", channel):
            status, refused = self.task("save", job_id, format="docx")
            channel.reply = {"path": ROOM + "/x.docx"}
            status, delivered = self.task("save", job_id, format="xlsx")
        self.assertEqual((refused["transferred"], refused["reason"]), (False, "permission"))
        self.assertTrue(refused["download"].startswith(self.service.FILES_DOWNLOAD_PATH))
        self.assertEqual((delivered["transferred"], delivered["path"]), (True, ROOM + "/x.docx"))
        self.assertEqual([s[:2] for s in sent], [("box-anna", ROOM)] * 2)
        self.assertEqual([(e["path"], e["transferred"]) for e in self.saved_events()],
                         [(ROOM, False), (ROOM + "/x.docx", True)])
        self.assertEqual([s["transferred"] for s in self.task("get", job_id)[1]["saves"]],
                         [False, True])


SAMPLE = ROOM + "/heti/minta/Heti_penzugyi_jelentes_W47.xlsx"
DATA = ROOM + "/heti/adat/W48_adatok.csv"
WEEK_SQL = sql('SELECT sum(bevetel) AS "Bevétel", sum(koltseg) AS "Költség" FROM w48_adatok')
MAPPING = {"ranges": [{"range": "r1", "table": "w48_adatok", "columns": {
    "A": "datum", "C": "bevetel", "D": "koltseg", "E": "rendelesek"}}],
    "cells": [{"cell": "Paraméterek!B1", "text": "2026-W48"},
              {"cell": "Paraméterek!B2", "keep": True}],
    "checks": [{"cell": "Összesítő!B5", "table": "t1", "column": "Bevétel", "row": 1},
               {"cell": "Összesítő!B6", "table": "t1", "column": "Költség", "row": 1}]}


class Unsupported(Exception):
    status = 415


def unzip(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {name: z.read(name) for name in z.namelist()}


class SampleRag(TaskRag):
    """The extractor reads CSV only: anything else is unsupported (415)."""

    def post_json(self, path, body):
        if path == "/rag/extract_document" and not body["path"].endswith(".csv"):
            self.calls.append((path, body["path"]))
            raise Unsupported("not a CSV")
        return super().post_json(path, body)


class FillModel(RoleModel):
    """The task's model and the template mapper (its replies in `mappings`)."""

    def __init__(self):
        super().__init__(plan(step("het", "weekly totals", uses=["w48_adatok"], output=True,
                                   title="Heti összesítő")), [WEEK_SQL], title="Heti jelentés")
        self.mappings = [MAPPING]

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        if system.startswith("You fill a spreadsheet template"):
            self.calls.append(("template", gpu_gate.current_class()))
            done = sum(1 for call in self.calls if call[0] == "template")
            return json.dumps(self.mappings[min(done, len(self.mappings)) - 1],
                              ensure_ascii=False)
        return super().__call__(system, user, history, num_predict, timeout, sampling)


class TaskSampleTest(TaskHttpCase):
    """E32 S4: a task's sample is checked like its data, never loaded as data,
    and filled when the task is done; the own report only on request."""

    def setUp(self):
        super().setUp()
        self.files = template_set.build_set()
        etalon = template_score.read_xlsx({name: data for name, data in unzip(self.files[
            "heti_penzugyi/etalon/Heti_penzugyi_jelentes_W48.xlsx"]).items()})
        daily = etalon["cells"]["Napi adatok"]
        lines = ["Dátum,Bevétel,Költség,Rendelések"] + [
            "2026-11-%02d,%d,%d,%d" % (23 + i, daily["C%d" % r]["v"], daily["D%d" % r]["v"],
                                       daily["E%d" % r]["v"]) for i, r in enumerate(range(2, 9))]
        self.rag = SampleRag()
        self.model = FillModel()
        for name, value in (("rag_post_json", self.rag.post_json),
                            ("rag_post_raw", self.rag.post_raw),
                            ("TEMPLATE_FILL", sample_fill.settings({}))):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sample = self.files["heti_penzugyi/minta/Heti_penzugyi_jelentes_W47.xlsx"]
        for path, data in ((SAMPLE, self.sample), (DATA, ("\n".join(lines) + "\n").encode())):
            self.assertEqual(self.upload(path, data)[0], 202)
        self.worker.drain()

    def ask_sample(self, sample=SAMPLE, folders=(), files=(DATA,), **extra):
        who = {key: extra.pop(key) for key in ("drives",) if key in extra}
        query = extra.pop("query", "Töltsd ki a W48 adataival")
        task = dict({"folders": list(folders), "files": list(files)}, **extra)
        if sample is not None:
            task["sample"] = sample if isinstance(sample, dict) else {"path": sample}
        return self.call("POST", "/api/v1/ui/ask", {"query": query, "task": task}, **who)

    def run_sample(self, **kwargs):
        status, body = self.ask_sample(**kwargs)
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        return body, self.task("get", body["job_id"])[1]

    def extracted(self):
        return [call[1] for call in self.rag.calls
                if isinstance(call, tuple) and call[0] == "/rag/extract_document"]

    def score(self, content):
        with tempfile.TemporaryDirectory() as folder:
            template_set.generate(folder)
            path = os.path.join(folder, "out.xlsx")
            with open(path, "wb") as handle:
                handle.write(content)
            return template_score.score(os.path.join(folder, "heti_penzugyi"), path)

    def test_the_sample_is_filled_and_saved_in_its_own_format(self):
        body, view = self.run_sample(folders=[ROOM + "/heti"], files=())
        self.assertEqual((body["sample"], body["files"], body["skipped"]),
                         ({"path": SAMPLE}, 1, 1))
        self.assertEqual([f["path"] for f in view["pack"]["files"]], [DATA])
        self.assertEqual(view["pack"]["skipped"], [{"path": SAMPLE, "reason": "sample"}])
        self.assertEqual(self.extracted(), ["W48_adatok.csv"])
        template = view["template"]
        self.assertEqual((template["status"], template["format"], template["sample"]["path"]),
                         ("filled", "xlsx", SAMPLE))
        self.assertNotIn("plan", template)
        self.assertEqual([c["status"] for c in template["controls"]], ["passed", "passed"])
        self.assertEqual((view["outputs"], view["with_report"], view["suggested_sample"]),
                         (["template"], False, None))
        self.assertEqual([c for c in self.model.calls if c[0] == "template"],
                         [("template", "task")])
        job_id = body["job_id"]
        self.assertEqual(self.task("save", job_id)[1]["error"], "not_approved")
        self.task("approve", job_id)
        status, saved = self.task("save", job_id, output="report", format="docx")
        self.assertEqual((status, saved["error"]), (409, "output_unavailable"))
        status, saved = self.task("save", job_id, utc_offset=60)
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["output"], "template")
        self.assertRegex(saved["path"], r"^%s/agent_outputs/anna/\d{4}-\d\d-\d\d \d\d-\d\d "
                                        r"Heti jelentés\.xlsx$" % ROOM)
        self.worker.drain()
        score = self.score(self.store.read_bytes(saved["path"]))
        self.assertTrue(template_score.clean(score), template_score.summary_line(score))
        self.assertEqual((score["formulas"]["percent"], score["leaks"]), (100.0, []))
        self.assertEqual(score["input_cells"]["as_etalon"], score["input_cells"]["total"])
        self.assertEqual([(s["output"], s["format"]) for s in self.task("get", job_id)[1]
                          ["saves"]], [("template", "xlsx")])

    def test_the_planner_is_told_the_sample_is_left_out_on_purpose(self):
        seen, inner = [], self.model

        def spy(system, user, history=None, num_predict=None, timeout=None, sampling=None):
            seen.append(user)
            return inner(system, user, history, num_predict, timeout, sampling)

        self.model = spy
        self.run_sample()
        planner = [user for user in seen if "SAMPLE FILE " in user]
        self.assertTrue(planner)
        self.assertIn('SAMPLE FILE "%s" (the request\'s sample' % SAMPLE.rsplit("/", 1)[-1],
                      planner[0])
        seen.clear()
        self.run_sample(sample=None)
        self.assertFalse([user for user in seen if "SAMPLE FILE " in user])

    def test_a_need_no_source_holds_does_not_stop_a_task_with_a_sample(self):
        self.model.plan = plan(step("het", "weekly totals", uses=["w48_adatok"], output=True,
                                    title="Heti összesítő"),
                               needs=[{"data": "a W47-es minta szerkezete", "found": ""}])
        _, view = self.run_sample()
        self.assertEqual(view["task_status"], "done")
        point = [q for q in view["result"]["questions"] if q.get("kind") == "missing_input"]
        self.assertEqual([(q["question"], q["status"]) for q in point],
                         [("a W47-es minta szerkezete", "assumed")])
        template = view["template"]
        self.assertEqual(template["status"], "filled")
        self.assertIn({"code": "assumed_input", "inputs": ["a W47-es minta szerkezete"]},
                      template["notices"])
        self.assertEqual(office_task.open_questions({"questions": view["result"]["questions"]}),
                         [])
        # The task's own report leaves it open, it does not write an empty assumed answer.
        draft = view["draft"]
        self.assertEqual([(q["kind"], q["answer"]) for q in draft["open_questions"]],
                         [("missing_input", None)])
        self.assertEqual(task_report.question_line(draft["open_questions"][0], "hu"),
                         "%s Nincs forrás, nyitva maradt." % draft["open_questions"][0]
                         ["question"])

    def test_without_a_sample_the_same_need_is_named_and_the_rest_computed(self):
        """K1: the need does not stop the task: the result is partial, the need an open
        point, and the draft says why."""
        self.model.plan = plan(step("het", "weekly totals", uses=["w48_adatok"], output=True,
                                    title="Heti összesítő"),
                               needs=[{"data": "a W47-es minta szerkezete", "found": ""}])
        body, view = self.run_sample(sample=None)
        self.assertEqual(view.get("task_status"), office_agent.PARTIAL)
        self.assertEqual(view["result"]["error"]["code"], "data_missing")
        self.assertEqual([q["question"] for q in view["result"]["questions"]
                          if q.get("kind") == "missing_input"], ["a W47-es minta szerkezete"])
        self.assertEqual(view["draft"]["stop_line"], task_report.phrase(
            "stop_data_missing_partial", view["draft"]["lang"]))
        self.assertTrue(view["result"]["tables"])

    def test_the_own_report_comes_only_on_request(self):
        body, view = self.run_sample(with_report=True)
        self.assertEqual(view["outputs"], ["template", "report"])
        job_id = body["job_id"]
        self.task("approve", job_id)
        status, saved = self.task("save", job_id, format="docx")
        self.assertEqual((status, saved["output"]), (200, "report"))
        self.assertTrue(saved["path"].endswith(".docx"))
        self.assertEqual(self.task("save", job_id, output="template", format="docx")[0], 400)
        self.assertEqual(self.task("save", job_id, format="xlsx")[1]["output"], "template")

    def test_a_sample_is_checked_like_the_data(self):
        both = (ROOM + "/", OTHER + "/")
        self.assertEqual(self.upload(OTHER + "/minta.xlsx", self.sample, drives=both)[0], 202)
        self.worker.drain()
        for sample, code, error in (
                (OTHER + "/minta.xlsx", 403, "out_of_scope"),
                ("/storage/drives/hr/minta.xlsx", 403, "out_of_scope"),
                (ROOM + "/heti/../../other/minta.xlsx", 400, "invalid_path"),
                (ROOM + "/heti/nincs.xlsx", 404, "missing"),
                (ROOM + "/heti/minta", 400, "not_a_file"),
                ({"path": 5}, 400, "invalid_sample")):
            status, body = self.ask_sample(sample)
            self.assertEqual((status, body.get("error")), (code, error), sample)
        self.write_rules({"paths": {SAMPLE: {"deny": ["user:anna"]}}})
        status, body = self.ask_sample()
        self.assertEqual((status, body["error"]), (404, "missing"))
        self.assertEqual(self.service.JOBS.list("anna", ROOM + "/"), [])
        self.write_rules({})
        status, body = self.ask_sample(OTHER + "/minta.xlsx", drives=both)
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"], drives=both)
        self.assertEqual(self.task("get", body["job_id"], drives=both)[1]["template"]["status"],
                         "filled")

    def test_a_sample_the_caller_lost_is_not_saved(self):
        body, _ = self.run_sample()
        job_id = body["job_id"]
        self.task("approve", job_id)
        self.write_rules({"paths": {SAMPLE: {"deny": ["user:anna"]}}})
        self.assertEqual(self.task("save", job_id)[0], 404)
        self.write_rules({})
        self.assertEqual(self.upload(SAMPLE, self.sample + b"\0", overwrite=True)[0], 202)
        self.worker.drain()
        status, saved = self.task("save", job_id)
        self.assertEqual((status, saved["error"]), (409, "sample_changed"))

    def test_the_files_suggest_a_sample_that_is_used_only_when_named(self):
        body, view = self.run_sample(sample=None, folders=[ROOM + "/heti"], files=())
        suggested = {"path": SAMPLE, "by": "folder"}
        self.assertEqual((body["suggested_sample"], view["suggested_sample"]),
                         (suggested, suggested))
        self.assertEqual((view["sample"], view["template"], view["outputs"]),
                         (None, None, ["report"]))
        self.assertIn("Heti_penzugyi_jelentes_W47.xlsx", self.extracted())
        self.assertNotIn("template", [c[0] for c in self.model.calls])
        status, refined = self.task("refine", body["job_id"], query="A mintával",
                                    sample={"path": SAMPLE})
        self.assertEqual(status, 202, refined)
        self.wait(refined["job_id"])
        view = self.task("get", refined["job_id"])[1]
        self.assertEqual((view["sample"], view["template"]["status"]),
                         ({"path": SAMPLE}, "filled"))

    def test_a_request_to_fill_the_sample_uses_the_suggested_one(self):
        """V5: without "use as sample", a request written on the sample fills it like the
        confirmed path (formulas kept), and the sample is not read as data."""
        body, view = self.run_sample(
            sample=None, folders=[ROOM + "/heti"], files=(),
            query="Töltsd ki a heti pénzügyi jelentést a W48 adataival a W47-es minta szerint")
        self.assertEqual((body["sample"], body["sample_from"], body["files"]),
                         ({"path": SAMPLE}, "request", 1))
        self.assertEqual(view["pack"]["skipped"], [{"path": SAMPLE, "reason": "sample"}])
        self.assertEqual(self.extracted(), ["W48_adatok.csv"])
        self.assertEqual((view["sample"], view["template"]["status"], view["outputs"],
                          view["suggested_sample"]), ({"path": SAMPLE}, "filled", ["template"],
                                                      None))
        job_id = body["job_id"]
        self.task("approve", job_id)
        status, saved = self.task("save", job_id)
        self.assertEqual((status, saved["output"]), (200, "template"))
        self.worker.drain()
        score = self.score(self.store.read_bytes(saved["path"]))
        self.assertEqual((score["formulas"]["percent"], score["leaks"]), (100.0, []))

    def test_a_request_that_reads_the_sample_as_data_keeps_it_as_data(self):
        body, view = self.run_sample(sample=None, folders=[ROOM + "/heti"], files=(),
                                     query="Hasonlítsd össze a W47-es mintát a W48 adataival")
        self.assertEqual((body["sample"], body.get("sample_from"), view["template"]),
                         (None, None, None))
        self.assertEqual(view["suggested_sample"], {"path": SAMPLE, "by": "folder"})
        self.assertIn("Heti_penzugyi_jelentes_W47.xlsx", self.extracted())
        # the sample alone is no task on a sample: nothing would be left to fill it from
        body, view = self.run_sample(sample=None, files=(SAMPLE,),
                                     query="Töltsd ki a mintát a W48 adataival")
        self.assertEqual((body["sample"], view["template"]), (None, None))

    def test_what_is_not_filled_falls_back_to_the_report_with_a_notice(self):
        with patch.object(self.service, "TEMPLATE_FILL",
                          sample_fill.settings({"ADAPTER_TEMPLATE_FILL": "off"})):
            body, view = self.run_sample()
        self.assertEqual((view["template"]["status"], view["template"]["notices"],
                          view["outputs"]), ("fallback", [{"code": "template_fill_off"}],
                                             ["report"]))
        self.model.mappings = [{"ranges": []}]
        body, view = self.run_sample()
        self.assertEqual(view["template"]["notices"], [{"code": "template_fallback",
                                                        "reason": "mapping_failed"}])
        self.task("approve", body["job_id"])
        status, saved = self.task("save", body["job_id"], format="xlsx")
        self.assertEqual((status, saved["output"]), (200, "report"))

    # -- a template of the library as the sample (E32 S5) ------------------------------

    def library(self, **kwargs):
        library = template_library.TemplateLibrary(os.path.join(self.dir.name, "templates"))
        patcher = patch.object(self.service, "TEMPLATE_LIBRARY", library)
        patcher.start()
        self.addCleanup(patcher.stop)
        return library

    def test_a_library_template_is_filled_and_saved_like_a_sample_of_the_folder(self):
        library = self.library()
        entry = library.add(self.sample, "Heti minta.xlsx", "admin", all_rooms=True)
        logged = []
        original = self.service._log_query

        def spy(*args, **kwargs):
            logged.append(args[6])
            return original(*args, **kwargs)

        with patch.object(self.service, "_log_query", spy):
            body, view = self.run_sample(sample={"library": entry["id"]}, folders=())
        self.assertEqual((body["sample"], view["sample"]), ({"library": entry["id"]},) * 2)
        self.assertEqual([f["path"] for f in view["pack"]["files"]], [DATA])
        template = view["template"]
        self.assertEqual((template["status"], template["format"]), ("filled", "xlsx"))
        self.assertEqual((template["sample"]["source"], template["sample"]["id"],
                          template["sample"]["name"], template["sample"]["path"]),
                         ("library", entry["id"], "Heti minta.xlsx", None))
        self.assertEqual((view["outputs"], view["suggested_sample"]), (["template"], None))
        self.assertEqual(logged[-1]["sample"], "library:%s" % entry["id"])
        self.assertIn("library:%s" % entry["id"], logged[-1]["sources"])
        self.assertEqual(logged[-1]["template"], "filled")
        job_id = body["job_id"]
        self.task("approve", job_id)
        status, saved = self.task("save", job_id)
        self.assertEqual((status, saved["output"]), (200, "template"), saved)
        self.worker.drain()
        score = self.score(self.store.read_bytes(saved["path"]))
        self.assertTrue(template_score.clean(score), template_score.summary_line(score))
        # a task that is refined keeps naming the template
        status, refined = self.task("refine", job_id, query="Ugyanaz")
        self.assertEqual(status, 202, refined)
        self.wait(refined["job_id"])
        self.assertEqual(self.task("get", refined["job_id"])[1]["sample"], {"library": entry["id"]})

    def test_a_library_template_the_caller_cannot_name_is_refused_like_a_sample(self):
        library = self.library()
        mine = library.add(self.sample, "Mine.xlsx", "admin", rooms=[ROOM])
        theirs = library.add(self.sample, "Theirs.xlsx", "admin", rooms=[OTHER])
        with patch.object(self.service, "library_rooms", lambda drives, access: [ROOM]):
            for sample, code, error in (
                    ({"library": "0" * 24}, 404, "template_not_found"),
                    ({"library": "t1"}, 404, "template_not_found"),
                    ({"library": theirs["id"]}, 403, "template_not_visible")):
                status, body = self.ask_sample(sample)
                self.assertEqual((status, body.get("error")), (code, error), sample)
            self.assertEqual(self.service.JOBS.list("anna", ROOM + "/"), [])
            body, view = self.run_sample(sample={"library": mine["id"]})
            self.assertEqual(view["template"]["status"], "filled")
            self.task("approve", body["job_id"])
            # the caller lost the room, or the template is gone, by the save
            with patch.object(self.service, "library_rooms", lambda drives, access: [OTHER]):
                status, saved = self.task("save", body["job_id"])
            self.assertEqual((status, saved["error"]), (403, "template_not_visible"))
            library.delete(mine["id"])
            status, saved = self.task("save", body["job_id"])
            self.assertEqual((status, saved["error"]), (404, "template_not_found"))
        with patch.object(self.service, "TEMPLATE_LIBRARY",
                          template_library.TemplateLibrary("")):
            status, body = self.ask_sample({"library": "0" * 24})
            self.assertEqual((status, body["error"]), (400, "library_unavailable"))

    def test_a_broken_library_template_falls_back_to_the_own_report_with_a_notice(self):
        library = self.library()
        entry = library.add(self.sample, "Heti minta.xlsx", "admin", all_rooms=True)
        path = os.path.join(self.dir.name, "templates", "library",
                            "%s.%s" % (entry["id"], entry["ext"]))
        with open(path, "wb") as handle:
            handle.write(b"no longer a workbook")
        body, view = self.run_sample(sample={"library": entry["id"]})
        template = view["template"]
        self.assertEqual((template["status"], template["notices"], view["outputs"]),
                         ("fallback", [{"code": "template_invalid", "reason": "broken"}],
                          ["report"]))
        self.assertEqual(template["sample"]["source"], "library")
        self.assertNotIn("template", [c[0] for c in self.model.calls])
        self.task("approve", body["job_id"])
        status, saved = self.task("save", body["job_id"], format="xlsx")
        self.assertEqual((status, saved["output"]), (200, "report"))

    def test_the_notices_of_the_library_entry_come_with_the_record(self):
        library = self.library()
        entry = library.add(attached_word(), "Arculat.dotx", "admin", all_rooms=True)
        self.assertEqual([n["code"] for n in entry["notices"]], ["attached_template_removed"])
        body, view = self.run_sample(sample={"library": entry["id"]})
        template = view["template"]
        # the library entry's notice leads, the Word filler's own follow
        codes = [n["code"] for n in template["notices"]]
        self.assertEqual(codes[0], "attached_template_removed")
        self.assertNotIn("template_unsupported_format", codes)
        self.assertEqual((template["format"], template["sample"]["source"]),
                         ("docx", "library"))

    def test_a_library_file_that_is_not_the_one_the_task_ran_on_is_not_saved(self):
        library = self.library()
        entry = library.add(self.sample, "Heti minta.xlsx", "admin", all_rooms=True)
        body, _ = self.run_sample(sample={"library": entry["id"]})
        self.task("approve", body["job_id"])
        with patch.object(self.service, "library_template",
                          lambda *args: (self.sample + b"\0", None, entry)):
            status, saved = self.task("save", body["job_id"])
        self.assertEqual((status, saved["error"]), (409, "sample_changed"))


class PresentationModel(RoleModel):
    """The model of the presentation case: the sales per region and the editor's text."""

    def __init__(self, region_sql, text):
        super().__init__(plan(step("regiok", "sum per region", uses=["ertekesites_2026q4"],
                                   output=True, title="Régiók")), [region_sql])
        self.text = text

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        if not system.startswith(("You choose", "You are the planner",
                                  "You are the table analyst")):
            self.calls.append(("other", gpu_gate.current_class()))
            return self.text
        return super().__call__(system, user, history, num_predict, timeout, sampling)


class TaskPresentationTest(TaskHttpCase):
    """E32 S5: the presentation case of the synthetic set, end to end with a mocked model: the
    task's result as slides on the company .potx (a folder's or the library's), template_score
    sees it clean. The text is the mock's: a real model's quality is measured in S9."""

    def setUp(self):
        super().setUp()
        self.files = template_set.build_set()
        case = json.loads(self.files["prezentacio/case.json"])
        self.case = case
        self.csv = self.files["prezentacio/adat/ertekesites_2026Q4.csv"]
        rows = list(csv.reader(io.StringIO(self.csv.decode("utf-8")), delimiter=";"))
        totals = {row[0]: sum(int(v) for v in row[1:]) for row in rows[1:]}
        self.total = sum(totals.values())
        best = max(totals, key=totals.get)
        text = editor(
            title="Q4 2026 értékesítési eredmények",
            summary="%s – Q4 árbevétel összesen: %d millió Ft. A legerősebb régió: %s."
                    % (template_set.SHORT_NAME, self.total, best),
            sections=[{"heading": "Régiók", "text": "A régiók összesítése.", "tables": ["t1"]}])
        # the sheet is in million HUF; the engine's table in HUF, so that "1939 millió Ft"
        # in the text is the number check's 1 939 000 000 (it reads the scale word)
        region = sql('SELECT "Régió", "Összesen" FROM ('
                     'SELECT regio AS "Régió", (oktober + november + december) * 1000000 '
                     'AS "Összesen", 0 AS o FROM ertekesites_2026q4 UNION ALL '
                     "SELECT 'Összes', sum(oktober + november + december) * 1000000, 1 "
                     'FROM ertekesites_2026q4) ORDER BY o, "Régió"')
        self.model = PresentationModel(region, text)
        self.rag = TaskRag()
        for name, value in (("rag_post_json", self.rag.post_json),
                            ("rag_post_raw", self.rag.post_raw),
                            ("TASK_MODEL", lambda: self.model),
                            ("TEMPLATE_FILL", sample_fill.settings({}))):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.assertEqual(self.upload(ROOM + "/q4/ertekesites_2026Q4.csv",
                                     self.csv.replace(b";", b","))[0], 202)
        self.potx = self.files["prezentacio/minta/Eszaki_Feny_arculat.potx"]
        self.worker.drain()

    def run_deck(self, sample, **extra):
        task = {"folders": [ROOM + "/q4"], "sample": sample}
        task.update(extra)
        status, body = self.call("POST", "/api/v1/ui/ask", {
            "query": "Készíts prezentációt a Q4 2026 értékesítésről a céges arculati sablonon.",
            "task": task})
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        return body["job_id"], self.task("get", body["job_id"])[1]

    def score(self, content):
        with tempfile.TemporaryDirectory() as folder:
            template_set.generate(folder)
            path = os.path.join(folder, "prezentacio", "out.pptx")
            with open(path, "wb") as handle:
                handle.write(content)
            return template_score.score(os.path.join(folder, "prezentacio"), path)

    def save_deck(self, job_id, **kwargs):
        self.task("approve", job_id)
        status, saved = self.task("save", job_id, utc_offset=60, **kwargs)
        self.assertEqual(status, 200, saved)
        self.worker.drain()
        return saved, self.store.read_bytes(saved["path"])

    def check_deck(self, content):
        package = ooxml_guard.check(content, "pptx", name="deck.pptx")
        self.assertFalse(package.template)
        score = self.score(content)
        self.assertTrue(template_score.clean(score), template_score.summary_line(score))
        self.assertEqual((score["structure"], score["leaks"]), (100.0, []))
        return package

    def test_the_result_is_a_deck_on_the_company_master_of_a_presentation_in_the_folder(self):
        # the box's file store takes no .potx (drivestore.DEFAULT_EXTENSIONS): the same
        # master as a .pptx; a .potx of a ViVeSecBox drive reads the same way
        path = ROOM + "/q4/minta/Eszaki_Feny_arculat.pptx"
        master = ooxml_guard.check(self.potx, "pptx", name="a.potx")
        pptx = master.rebuild(document=True)
        self.assertEqual(self.upload(path, pptx)[0], 202)
        self.worker.drain()
        job_id, view = self.run_deck({"path": path})
        template = view["template"]
        self.assertEqual((template["status"], template["format"], view["outputs"]),
                         ("filled", "pptx", ["template"]))
        self.assertEqual(template["sample"]["source"], "folder")
        self.assertEqual(template["summary"]["layouts"],
                         ["Címdia", "Csak cím", "Cím és tartalom"])
        saved, content = self.save_deck(job_id)
        self.assertRegex(saved["path"], r"\.pptx$")
        package = self.check_deck(content)
        self.assertEqual(len(package.slides()), template["summary"]["slides"])
        self.assertEqual(view["result"]["status"], "done")

    def test_the_same_deck_comes_from_a_library_template(self):
        library = template_library.TemplateLibrary(os.path.join(self.dir.name, "templates"))
        with patch.object(self.service, "TEMPLATE_LIBRARY", library):
            entry = library.add(self.potx, "Eszaki_Feny_arculat.potx", "admin", all_rooms=True)
            job_id, view = self.run_deck({"library": entry["id"]})
            self.assertEqual((view["template"]["status"], view["template"]["sample"]["source"]),
                             ("filled", "library"))
            saved, content = self.save_deck(job_id)
            self.check_deck(content)
            text = zipfile.ZipFile(io.BytesIO(content)).read("ppt/slides/slide1.xml").decode()
            self.assertIn("Q4 2026", text)

    def test_the_own_report_as_a_deck_uses_the_default_master_only_when_there_is_one(self):
        library = template_library.TemplateLibrary(os.path.join(self.dir.name, "templates"))
        with patch.object(self.service, "TEMPLATE_LIBRARY", library):
            job_id, view = self.run_deck(None)
            self.assertEqual((view["template"], view["outputs"]), (None, ["report"]))
            self.task("approve", job_id)
            status, plain = self.task("save", job_id, format="pptx", utc_offset=0)
            self.assertEqual((status, plain["output"]), (200, "report"), plain)
            self.worker.drain()
            builtin = self.store.read_bytes(plain["path"])
            self.assertNotIn("ppt/media/logo.png", zipfile.ZipFile(io.BytesIO(builtin)).namelist())
            ooxml_guard.check(builtin, "pptx", name="r.pptx")
            entry = library.add(self.potx, "Eszaki_Feny_arculat.potx", "admin", all_rooms=True)
            library.set_default(entry["id"], "admin")
            status, mastered = self.task("save", job_id, format="pptx", utc_offset=0)
            self.assertEqual(status, 200, mastered)
            self.worker.drain()
            content = self.store.read_bytes(mastered["path"])
            self.check_deck(content)
            self.assertEqual(self.task("save", job_id, format="docx")[0], 200)

    def test_the_deck_is_previewed_before_the_approval_as_the_save_builds_it(self):
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 8
        drawn = []

        class Renderer:
            enabled = True

            def __init__(self, pages):
                self.pages = pages

            def render(self, data, width=None):
                drawn.append((data, width))
                return self.pages

        job_id, view = self.run_deck(None)
        self.assertFalse(view["deck_preview"])
        self.assertEqual(self.task("preview", job_id)[1]["error"], "preview_off")
        with patch.object(self.service, "DECK_RENDER", Renderer([png, png])), \
                patch.object(self.service, "_DECK_PREVIEWS", {}):
            self.assertTrue(self.task("get", job_id)[1]["deck_preview"])
            status, body = self.task("preview", job_id, utc_offset=0)
            self.assertEqual((status, body["count"], body["output"], body["format"]),
                             (200, 2, "report", "pptx"), body)
            self.assertEqual(base64.b64decode(body["pages"][0]), png)
            deck, width = drawn[0]
            self.assertEqual(width, self.service.DECK_PREVIEW_WIDTH)
            ooxml_guard.check(deck, "pptx", name="p.pptx")
            self.assertEqual(self.service._deck_pictures(deck), [png, png])
            self.assertEqual(len(drawn), 1)            # the same deck again: not drawn twice
            status, body = self.task("preview", job_id, format="docx")
            self.assertEqual((status, body["error"]), (400, "preview_unsupported"))
        with patch.object(self.service, "DECK_RENDER", Renderer(None)), \
                patch.object(self.service, "_DECK_PREVIEWS", {}):
            status, body = self.task("preview", job_id, utc_offset=0)
            self.assertEqual((status, body["error"]), (503, "preview_unavailable"))
        # a preview is no approval and saves nothing
        self.assertEqual(self.task("save", job_id, format="pptx")[1]["error"], "not_approved")


SHEET = ROOM + "/termek/FL-Konzol_termekadatlap.txt"
SHEET_TEXT = ("FL-Konzol termékadatlap\nTípus: FL-200 fali konzol\nTeherbírás: 45 kg\n"
              "Anyag: porszórt acél\nMéret: 300 x 200 mm\nGarancia: 5 év\n"
              "Kapcsolat: info@pelda.hu\n")
OUTLINE = ROOM + "/termek/prezentacio_vazlat.txt"
FIVE_SLIDES = ("Készíts PowerPoint prezentációt az FL-Konzol termékadatlapból ebben a "
               "sorrendben: 1. dia: Címdia, 2. dia: Termékáttekintés, 3. dia: Műszaki adatok, "
               "4. dia: Előnyök, 5. dia: Kapcsolat.")


class ProseRag(TaskRag):
    """TaskRag that reads a .txt as text, without tables."""

    def post_json(self, path, body):
        if path == "/rag/extract_document" and body["path"].endswith(".txt"):
            self.calls.append((path, body["path"]))
            return {"ok": True, "document": {
                "text": base64.b64decode(body["content_b64"]).decode("utf-8"),
                "truncated": False, "warnings": [], "tables": []}}
        return super().post_json(path, body)


class ProseModel:
    """R-M16: a planner with nothing to compute, the writer of the text and the deck's
    filler; every system prompt is kept."""

    def __init__(self, plan_reply, writer, deck=None, sql_reply=None, design=None,
                 vision=None):
        self.plan, self.writer, self.deck, self.sql = plan_reply, writer, deck, sql_reply
        self.design, self.vision = design, vision
        self.calls = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None, images=None):
        role = ("plan" if system.startswith("You are the planner") else
                "sql" if system.startswith("You are the table analyst") else
                "prose" if system.startswith("You write a short document") else
                "deck" if system.startswith("You fill the slides") else
                "design" if system.startswith("You design a presentation") else
                "vision" if system.startswith("You check the slides") else
                "outline" if system.startswith("You choose the OUTLINE") else
                "select" if system.startswith("You choose") else "other")
        self.calls.append({"role": role, "system": system, "user": user, "images": images})
        if role == "select":
            return json.dumps({"methods": [], "why": "none fits"})
        replies = {"plan": self.plan, "prose": self.writer, "deck": self.deck,
                   "sql": self.sql, "design": self.design, "vision": self.vision}
        found = replies.get(role)
        return found if found is not None else "{}"

    def roles(self):
        return [call["role"] for call in self.calls]


def prose_text(**extra):
    data = {"title": "FL-Konzol", "summary": "Az FL-200 fali konzol teherbírása 45 kg.",
            "sections": [{"heading": "Műszaki adatok",
                          "text": "- Anyag: porszórt acél\n- Ára 99 999 Ft"}]}
    data.update(extra)
    return json.dumps(data, ensure_ascii=False)


def deck_fill(*slides):
    return json.dumps({"title": "", "company": None, "slides": [
        dict({"n": index, "title": "", "bullets": [], "table": None}, **slide)
        for index, slide in enumerate(slides, 1)]}, ensure_ascii=False)


class TaskProseTest(TaskHttpCase):
    """R-M16: a presentation or a document with nothing to calculate is written from the
    source's text (the engine's plan is empty), its figures only the source's; a planner that
    finds no task of its own never makes a "done" task without output. The model is scripted:
    nothing here measures a real model's text."""

    def setUp(self):
        super().setUp()
        self.rag = ProseRag()
        patcher = patch.object(self.service, "rag_post_json", self.rag.post_json)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(self.upload(SHEET, SHEET_TEXT.encode("utf-8"))[0], 202)
        self.worker.drain()

    def run_task(self, query, files=(SHEET,)):
        status, body = self.call("POST", "/api/v1/ui/ask", {
            "query": query, "task": {"folders": [], "files": list(files)}})
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        return body["job_id"], self.task("get", body["job_id"])[1]

    def saved(self, job_id, fmt):
        self.task("approve", job_id)
        status, saved = self.task("save", job_id, format=fmt, utc_offset=0)
        self.assertEqual(status, 200, saved)
        self.worker.drain()
        return self.store.read_bytes(saved["path"])

    @staticmethod
    def slide_texts(content):
        z = zipfile.ZipFile(io.BytesIO(content))
        names = sorted((n for n in z.namelist() if n.startswith("ppt/slides/slide")
                        and n.endswith(".xml")), key=lambda n: int(n[16:-4]))
        return ["|".join(part for part in re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode())
                         if part) for n in names]

    def test_a_deck_phase_past_its_time_leaves_the_deck_out_and_the_result_partial(self):
        # AK16 follow-up (53/6): the deck's writer stuck; the text of the report stays
        self.model = Hanging(
            ProseModel(plan(steps=[]), prose_text(), deck_fill({}, {})),
            lambda system: system.startswith(("You fill the slides", "You design a presentation",
                                              "You choose the OUTLINE")))
        with patch.object(self.service, "OFFICE_TASK",
                          dict(self.service.OFFICE_TASK, deck_seconds=1.0)):
            started = time.monotonic()
            _, view = self.run_task(FIVE_SLIDES)
        self.assertLess(time.monotonic() - started, 15)
        self.assertTrue(self.model.hung)
        draft = view["draft"]
        self.assertEqual((view["task_status"], draft["stop_code"]),
                         ("partial", task_report.PHASE_LIMIT))
        self.assertIn(task_report.phrase("stop_phase_deck", draft["lang"]), draft["stop_line"])
        self.assertFalse(draft.get("deck"))
        self.assertTrue(draft["summary"])

    def test_a_deck_on_the_requested_five_slides_from_one_product_sheet(self):
        self.model = ProseModel(
            plan(steps=[]), prose_text(),
            deck_fill({}, {"bullets": ["Fali konzol porszórt acélból"]},
                      {"bullets": ["Teherbírás: 45 kg", "Tömeg: 3,7 kg"]},
                      {"bullets": ["Garancia: 5 év"]}, {"bullets": ["info@pelda.hu"]}))
        job_id, view = self.run_task(FIVE_SLIDES)
        self.assertEqual((view["task_status"], view["outputs"]), ("done", ["report"]), view)
        self.assertEqual(self.model.roles().count("plan"), 1)
        planner = [c for c in self.model.calls if c["role"] == "plan"][0]["system"]
        self.assertIn("THE BOX WRITES THE TEXT", planner)
        self.assertNotIn("sql", self.model.roles())
        self.assertTrue(view["result"]["prose"])
        self.assertEqual(view["draft"]["status_line"],
                         task_report.phrase("status_prose", view["draft"]["lang"]))
        slides = self.slide_texts(self.saved(job_id, "pptx"))
        self.assertEqual(len(slides), 5)
        for slide, title in zip(slides[1:], ("Termékáttekintés", "Műszaki adatok", "Előnyök",
                                             "Kapcsolat")):
            self.assertTrue(slide.startswith(title), slide)
        self.assertIn("Teherbírás|: 45 kg", slides[2])     # the key words are a bold run
        self.assertIn("Tömeg|: [KITÖLTENDŐ] kg", slides[2])     # 3,7 is in no source
        self.assertNotIn("3,7", "".join(slides))

    def test_an_outline_file_with_a_planner_that_finds_no_task_of_its_own(self):
        outline = "FL-Konzol bemutató\n1. Címdia\n2. Áttekintés\n3. Adatok\n4. Kapcsolat\n"
        self.assertEqual(self.upload(OUTLINE, outline.encode("utf-8"))[0], 202)
        self.worker.drain()
        # the .34's planner: a step without rows, the presentation "not my task"
        self.model = ProseModel(
            plan(step("semmi", "nothing", uses=[], output=True, title="Semmi"),
                 not_covered=["A PPTX elkészítése nem az én feladatom: nincs adatlekérdezés."]),
            prose_text(),
            deck_fill({}, {"bullets": ["FL-200 fali konzol"]}, {"bullets": ["45 kg"]},
                      {"bullets": ["info@pelda.hu"]}),
            sql_reply=sql("SELECT 1 AS x WHERE 0"))
        job_id, view = self.run_task("Készíts prezentációt a vázlat szerint a termékadatlapból.",
                                     files=(SHEET, OUTLINE))
        self.assertEqual(view["task_status"], "done", view)
        self.assertEqual(view["draft"]["deck"]["source"], OUTLINE)
        self.assertEqual(view["draft"]["not_covered"], [])
        slides = self.slide_texts(self.saved(job_id, "pptx"))
        self.assertEqual(len(slides), 4)
        self.assertTrue(slides[2].startswith("Adatok"))

    def test_a_designed_deck_is_looked_at_and_fixed_before_it_is_offered(self):
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 8
        drawn = []

        class Renderer:
            enabled = True

            def render(self, data, width=None, **bounds):
                drawn.append(width)
                return [png] * len(zipfile.ZipFile(io.BytesIO(data)).read(
                    "ppt/presentation.xml").split(b"<p:sldId ")[1:])

        design = json.dumps({"title": "FL-Konzol", "company": None, "slides": [
            {"kind": "cover", "title": "Az FL-200 bírja a terhet"},
            {"kind": "bullets", "title": "Erős és tartós", "bullets": ["Porszórt acél"]},
            {"kind": "bullets", "title": "Strong and durable", "bullets": ["Acél"]},
            {"kind": "bullets", "title": "Teherbírás", "bullets": ["45 kg"]},
            {"kind": "closing", "title": "Kérdések"}]}, ensure_ascii=False)
        vision = json.dumps({"issues": [{"slide": 3, "problem": "duplicate", "same_as": 2}]})
        self.model = ProseModel(plan(steps=[]), prose_text(), design=design, vision=vision)
        with patch.object(self.service, "DECK_RENDER", Renderer()):
            job_id, view = self.run_task("Készíts prezentációt a termékadatlapból.")
        self.assertEqual(view["task_status"], "done", view)
        call = [c for c in self.model.calls if c["role"] == "vision"][0]
        self.assertEqual((len(call["images"]), drawn), (6, [deck_vision.WIDTH]))
        deck = view["draft"]["deck"]
        self.assertEqual([s["title"] for s in deck["slides"]],
                         ["Az FL-200 bírja a terhet", "Erős és tartós", "Teherbírás", "Kérdések"])
        self.assertEqual(deck["vision"]["fixed"], [{"slide": 3, "problem": "duplicate"}])
        slides = self.slide_texts(self.saved(job_id, "pptx"))
        self.assertNotIn("Strong and durable", "".join(slides))
        # without a renderer there is no check and the model is not asked
        self.model = ProseModel(plan(steps=[]), prose_text(), design=design, vision=vision)
        _, view = self.run_task("Készíts prezentációt a termékadatlapból.")
        self.assertNotIn("vision", self.model.roles())
        self.assertEqual(len(view["draft"]["deck"]["slides"]), 5)

    def test_a_deck_check_past_its_time_keeps_the_deck_as_planned_and_the_result_partial(self):
        # AK16 follow-up (53/6): the renderer stuck on the slide pictures
        drawn = []

        class StuckRenderer:
            enabled = True

            def render(self, data, width=None, abort=None, seconds=None):
                drawn.append(seconds)
                self.stopped = abort.wait(20)
                return None

        design = json.dumps({"title": "FL-Konzol", "company": None, "slides": [
            {"kind": "cover", "title": "Az FL-200 bírja a terhet"},
            {"kind": "bullets", "title": "Erős és tartós", "bullets": ["Porszórt acél"]},
            {"kind": "bullets", "title": "Teherbírás", "bullets": ["45 kg"]},
            {"kind": "bullets", "title": "Garancia", "bullets": ["5 év"]},
            {"kind": "closing", "title": "Kérdések"}]}, ensure_ascii=False)
        self.model = ProseModel(plan(steps=[]), prose_text(), design=design,
                                vision=json.dumps({"issues": []}))
        renderer = StuckRenderer()
        renderer.stopped = None
        with patch.object(self.service, "DECK_RENDER", renderer), \
                patch.object(self.service, "OFFICE_TASK",
                             dict(self.service.OFFICE_TASK, deck_seconds=5.0)):
            started = time.monotonic()
            _, view = self.run_task("Készíts prezentációt a termékadatlapból.")
        self.assertLess(time.monotonic() - started, 20)
        self.assertTrue(renderer.stopped, (view["draft"]["stop_line"], self.model.roles()))
        self.assertEqual(len(drawn), 1)
        self.assertLessEqual(drawn[0], 5.0)
        draft = view["draft"]
        self.assertEqual((view["task_status"], draft["stop_code"]),
                         ("partial", task_report.PHASE_LIMIT))
        self.assertIn(task_report.phrase("stop_phase_deck_check", draft["lang"]),
                      draft["stop_line"])
        self.assertEqual(len(draft["deck"]["slides"]), 5)
        self.assertNotIn("vision", self.model.roles())

    def test_no_usable_text_is_never_done(self):
        self.model = ProseModel(
            plan(steps=[], not_covered=["A PPTX nem az én feladatom."]), "nem json")
        job_id, view = self.run_task(FIVE_SLIDES)
        self.assertEqual((view["task_status"], view["outputs"]), ("empty", []), view)
        self.assertEqual(self.model.roles().count("prose"), 2)
        draft = view["draft"]
        self.assertEqual(draft["stop_line"], task_report.phrase("stop_no_text", draft["lang"]))
        self.assertEqual(self.task("approve", job_id)[1]["error"], "no_draft")

    def test_a_word_summary_of_the_product_sheet(self):
        self.model = ProseModel(plan(steps=[]), prose_text())
        job_id, view = self.run_task("Írj összefoglalót a termékadatlapból Word-be.")
        self.assertEqual(view["task_status"], "done", view)
        draft = view["draft"]
        self.assertEqual(draft["sections"][0]["text"], "- Anyag: porszórt acél")
        self.assertEqual(draft["number_check"]["removed"], ["- Ára 99 999 Ft"])
        writer = [c for c in self.model.calls if c["role"] == "prose"][0]
        self.assertIn("Teherbírás: 45 kg", writer["user"])
        text = zipfile.ZipFile(io.BytesIO(self.saved(job_id, "docx"))).read(
            "word/document.xml").decode("utf-8")
        self.assertIn("porszórt acél", text)
        self.assertNotIn("99 999", text)

    def test_a_calculation_with_an_empty_plan_still_has_no_result(self):
        self.model = ProseModel(plan(steps=[]), prose_text())
        job_id, view = self.run_task("Add össze a teherbírásokat.")
        self.assertEqual(view["task_status"], "empty")
        self.assertNotIn("prose", self.model.roles())
        self.assertEqual(self.model.roles().count("plan"), office_agent.PLAN_ATTEMPTS)

    def test_a_comparison_of_documents_with_nothing_to_compute_is_written(self):
        """X20 (test 8, UC04): a change map of two documents names no document word
        (prose_task.wants), the planner finds nothing to compute and names the text parts
        under not_covered: written from the documents, not "no usable calculation plan"."""
        self.model = ProseModel(
            plan(steps=[], not_covered=["A változástérkép szöveges összevetés."]),
            prose_text())
        job_id, view = self.run_task("Hasonlítsd össze a termékadatlapot, készíts "
                                     "változástérképet tárgyalási kérdésekkel.")
        self.assertEqual(view["task_status"], "done", view)
        self.assertEqual(self.model.roles().count("plan"), office_agent.PLAN_ATTEMPTS)
        self.assertIn("prose", self.model.roles())
        self.assertTrue(view["result"]["prose"])
        self.assertTrue(view["result"]["text_only"])

    def test_a_refined_summary_keeps_the_parts_it_does_not_change(self):
        """W5: the refining message names no document ("add the material"): it is still
        the summary's text, written from the summary it refines, and a part the new text
        lost though the message did not name it is taken over."""
        self.model = ProseModel(plan(steps=[]), prose_text(sections=[
            {"heading": "Műszaki adatok", "text": "- Teherbírás: 45 kg"},
            {"heading": "Garancia", "text": "5 év garancia."}]))
        first, view = self.run_task("Írj összefoglalót a termékadatlapból Word-be.")
        self.assertEqual(view["task_status"], "done", view)
        self.model.writer = prose_text(sections=[
            {"heading": "Műszaki adatok", "text": "- Teherbírás: 45 kg\n- Anyag: porszórt acél"}])
        status, body = self.task("refine", first,
                                 query="Egészítsd ki az anyaggal a műszaki adatokat.")
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        view = self.task("get", body["job_id"])[1]
        self.assertEqual(view["task_status"], "done", view)
        draft = view["draft"]
        self.assertEqual([s["heading"] for s in draft["sections"]],
                         ["Műszaki adatok", "Garancia"])
        self.assertIn("A(z) \u201eGarancia\u201d rész változatlanul az előző eredményből",
                      " ".join(draft["assumptions"]))
        writer = [c for c in self.model.calls if c["role"] == "prose"][-1]["user"]
        self.assertIn("THIS REQUEST REFINES THE PREVIOUS RESULT", writer)
        self.assertIn("5 év garancia.", writer)


DOCX_SAMPLE = ROOM + "/napi/minta/Napi_jelentes_minta_2026-12-02.docx"
CONTRACT = ROOM + "/napi/minta/Szallitoi_keretszerzodes_minta.docx"
DAILY = ROOM + "/napi/adat/napi.csv"
DAILY_SQL = json.dumps({"sql": (
    "SELECT count(*) AS osszes, sum(statusz = 'kiszallitva') AS kiszallitva, "
    "sum(statusz = 'kesik') AS keses, sum(statusz = 'reklamacio') AS reklamacio, "
    "1.0 * sum(statusz = 'kiszallitva') / count(*) AS arany, "
    "sum(CASE WHEN statusz = 'kiszallitva' THEN tomeg_kg ELSE 0 END) AS tomeg "
    "FROM napi"), "percent": ["arany"]})


class DocxFillModel(RoleModel):
    """The task's model, the marker and the filler of a Word sample."""

    def __init__(self, marking, filling):
        super().__init__(plan(step("napi", "daily figures", uses=["napi"], output=True,
                                   title="Napi mutatók")), [DAILY_SQL], title="Napi jelentés")
        self.marking = marking
        self.filling = filling
        self.users = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        self.users.append(user)
        for role, reply in (("You read a Word document", "marking"),
                            ("You fill a Word document", "filling")):
            if system.startswith(role):
                self.calls.append((reply, gpu_gate.current_class()))
                return json.dumps(getattr(self, reply), ensure_ascii=False)
        return super().__call__(system, user, history, num_predict, timeout, sampling)


class TaskDocxSampleTest(TaskHttpCase):
    """E32 S6/S7: a Word sample is filled when the task is done, in the sample's
    structure; the own party's empty fields take the company profile's facts up to
    the caller's clearance."""

    def setUp(self):
        super().setUp()
        self.files = template_set.build_set()
        rows = list(csv.reader(io.StringIO(self.files[
            "napi_jelentes/adat/napi_rendelesek_2026-12-03.csv"].decode("utf-8")),
            delimiter=";"))
        self.kpis = json.loads(self.files["napi_jelentes/case.json"].decode("utf-8"))["kpis"]
        self.company = company_profile.CompanyProfile(templates.TemplateStore(
            os.path.join(self.dir.name, "templates")))
        for field, value, level in (("name", template_set.NAME, "public"),
                                    ("email", "info@eszakifeny.example", "public"),
                                    ("phone", "+36 1 555 0100", "confidential")):
            group = "legal" if field == "name" else "contact"
            state = self.company.save_fact({"group": group, "field": field, "value": value,
                                            "classification": level}, "admin",
                                           self.company.state()["revision"])
            self.company.set_state(state["facts"][-1]["id"], "effective", "admin",
                                   self.company.state()["revision"])
        for name, value in (("TEMPLATE_FILL", sample_fill.settings({})),
                            ("COMPANY", self.company)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        data = "\n".join(",".join(row) for row in rows) + "\n"
        for path, raw in ((DOCX_SAMPLE, self.files[
                "napi_jelentes/minta/Napi_jelentes_minta_2026-12-02.docx"]),
                          (CONTRACT, self.files[
                              "szallitoi_szerzodes/minta/Szallitoi_keretszerzodes_minta.docx"]),
                          (DAILY, data.encode("utf-8"))):
            self.assertEqual(self.upload(path, raw)[0], 202)
        self.worker.drain()

    def run_task(self, sample, marking, filling, wrap=None):
        self.model = DocxFillModel(marking, filling)
        if wrap is not None:
            self.model = wrap(self.model)
        status, body = self.call("POST", "/api/v1/ui/ask", {
            "query": "Készítsd el a 2026. december 3-i napi jelentést a minta szerint.",
            "task": {"folders": [], "files": [DAILY], "sample": {"path": sample}}})
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        return body["job_id"], self.task("get", body["job_id"])[1]

    def test_the_daily_report_comes_in_the_samples_form(self):
        def cell(column):
            return {"table": "t1", "column": column, "row": 1}

        marking = {"variable": ["f2", "f6", "f8", "f10", "f12", "f14", "f16", "f18"],
                   "repeat": []}
        filling = {"slots": {"f2": "2026. december 3.", "f6": cell("osszes"),
                             "f8": cell("kiszallitva"), "f10": cell("keses"),
                             "f12": cell("reklamacio"), "f14": cell("arany"),
                             "f16": "%s kg" % template_set.hu_int(self.kpis["weight_kg"]),
                             "f18": "A rámpán karbantartás volt."}}
        job_id, view = self.run_task(DOCX_SAMPLE, marking, filling)
        template = view["template"]
        self.assertEqual((template["status"], template["format"], view["outputs"]),
                         ("filled", "docx", ["template"]), template)
        self.assertEqual([c[0] for c in self.model.calls if c[0] in ("marking", "filling")],
                         ["marking", "filling"])
        self.assertTrue(all(c[1] == "task" for c in self.model.calls
                            if c[0] in ("marking", "filling")))
        self.task("approve", job_id)
        status, saved = self.task("save", job_id)
        self.assertEqual((status, saved["output"]), (200, "template"), saved)
        self.assertTrue(saved["path"].endswith(".docx"))
        self.worker.drain()
        with tempfile.TemporaryDirectory() as folder:
            template_set.generate(folder)
            path = os.path.join(folder, "out.docx")
            with open(path, "wb") as handle:
                handle.write(self.store.read_bytes(saved["path"]))
            score = template_score.score(os.path.join(folder, "napi_jelentes"), path)
        self.assertTrue(template_score.clean(score), template_score.summary_line(score))
        self.assertEqual(score["blocks"]["output"], score["blocks"]["sample"])

    def test_a_template_phase_past_its_time_gives_the_own_report_and_a_partial_result(self):
        # AK16 follow-up (53/6): the sample's marker call stuck; the finished report stays
        with patch.object(self.service, "OFFICE_TASK",
                          dict(self.service.OFFICE_TASK, template_seconds=1.0)):
            started = time.monotonic()
            _, view = self.run_task(DOCX_SAMPLE, {"variable": [], "repeat": []}, {"slots": {}},
                                    wrap=lambda model: Hanging(
                                        model, lambda system: system.startswith(
                                            "You read a Word document")))
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual((view["template"]["status"], view["template"]["notices"]),
                         ("fallback", [{"code": "template_time_limit"}]))
        self.assertEqual((view["task_status"], view["outputs"]), ("partial", ["report"]))
        draft = view["draft"]
        self.assertEqual(draft["stop_code"], task_report.PHASE_LIMIT)
        self.assertIn(task_report.phrase("stop_phase_template", draft["lang"]),
                      draft["stop_line"])
        self.assertEqual(view["result"]["tables"][0]["name"], "Napi mutatók")

    def test_the_planner_reads_what_the_sample_asks_for(self):
        self.run_task(DOCX_SAMPLE, {"variable": [], "repeat": []}, {"slots": {}})
        planner = [user for user in self.model.users if "SAMPLE FILE " in user]
        self.assertTrue(planner)
        self.assertIn("WHAT THE SAMPLE ASKS FOR", planner[0])
        self.assertIn("a value per label: Összes rendelés; Kiszállítva; Késésben; Reklamáció; "
                      "Kiszállítási arány (%); Szállított tömeg (kg)", planner[0])
        # its labels only: no value of the earlier period
        self.assertNotIn("22 089", planner[0])
        self.assertNotIn("M0-s", planner[0])

    def test_the_own_party_takes_the_profile_up_to_the_callers_clearance(self):
        _, view = self.run_task(CONTRACT, {"variable": [], "repeat": []}, {"slots": {}})
        notices = view["template"]["notices"]
        self.assertIn({"code": "company_filled", "fields": ["E-mail"]}, notices)
        self.assertIn({"code": "slot_unfilled", "slots": ["Telefon"]}, notices)
        self.assertEqual(view["template"]["summary"]["company"],
                         [{"field": "contact.email", "label": "E-mail"}])


class TaskFiguresHttpTest(TaskHttpCase):
    """44/7: a task asking for a surplus or a margin gets the box's pre-calculation over
    its work pack's files; a result without its figure is partial, never done."""

    SURPLUS = "Mennyi az ugyfel nem szamlazott tobblete es fedezete?"

    def start(self, query, figures):
        asked = []

        def precalc(q, contexts, files, req_scope, access, fetched):
            asked.append((q, list(files)))
            if isinstance(figures, Exception):
                raise figures
            return figures

        with patch.object(self.service, "_cost_margin", precalc):
            status, body = self.call("POST", "/api/v1/ui/ask", {
                "query": query, "task": {"folders": [ROOM + "/q3"], "files": []}})
            self.assertEqual(status, 202, body)
            return asked, self.wait(body["job_id"])[1]

    def test_the_pack_files_are_pre_calculated_and_a_wrong_result_is_partial(self):
        from office_agent_test import BoxFiguresTest
        asked, done = self.start(self.SURPLUS, BoxFiguresTest.FIGURES)
        self.assertEqual(asked, [(self.SURPLUS, [ROOM + "/q3/koltseg.csv"])])
        self.assertEqual(done["task_status"], office_agent.PARTIAL)
        self.assertEqual(sorted(c["wording"]["key"] for c in done["result"]["controls"]
                                if c["name"].startswith("content_box")),
                         ["control_box_margin", "control_box_surplus"])

    def test_another_request_or_a_failing_pre_calculation_runs_as_before(self):
        asked, done = self.start(QUERY, [])
        self.assertEqual((asked, done["task_status"]), ([], office_agent.DONE))
        asked, done = self.start(self.SURPLUS, OSError("rag down"))
        self.assertEqual(len(asked), 1)
        self.assertEqual(done["task_status"], office_agent.DONE)


if __name__ == "__main__":
    unittest.main()
