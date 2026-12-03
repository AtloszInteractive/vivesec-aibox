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
import tempfile
import threading
import time
import unittest
import zipfile
from unittest.mock import patch

import gpu_gate
import jobstore
import office_agent
import office_task
import scheduler
import scope
import task_report
import workpack
from office_agent_test import plan, sql, step
from store_http_test import OTHER, ROOM, FakeRag, StandaloneHttpCase
from tablestore import TableStore
from task_report_test import editor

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


class TaskRunTest(TaskHttpCase):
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


class TaskQuestionTest(TaskHttpCase):
    def setUp(self):
        super().setUp()
        self.model = RoleModel(group_plan(questions=[QUESTION]), [ONE])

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
        self.assertEqual((view["task_status"], view["question_round"], view["question_limit"]),
                         (office_agent.DONE, 2, 2))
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
                             office_agent.DONE)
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
            self.plan = group_plan(questions=[{
                "name": "q%d" % n, "question": "Hogyan kezeljük a hiányt (%d. kör)?" % n,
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
        self.assertEqual(self.task("save", job_id, format="pdf")[0], 400)
        self.assertEqual(self.saved_events(), [])

    def test_the_saved_name_has_the_callers_local_time(self):
        # R-Kö2 (E57): the browser's UTC offset, whatever the container's TZ
        job_id = self.finished()
        self.task("approve", job_id)
        before = time.time()
        status, local = self.task("save", job_id, format="docx", utc_offset=-600)
        self.assertEqual(status, 200, local)
        stamps = {time.strftime("%Y-%m-%d %H%M", time.gmtime(moment - 600 * 60))
                  for moment in (before, time.time())}
        self.assertIn(local["name"][:15], stamps, local)

    def test_an_approved_result_goes_into_the_room_and_is_indexed(self):
        job_id = self.finished()
        status, body = self.task("approve", job_id)
        self.assertEqual((status, body["approved"]["by"]), (200, "anna"))
        self.assertEqual(self.task("approve", job_id)[1]["approved"], body["approved"])
        status, docx = self.task("save", job_id, format="docx")
        self.assertEqual(status, 200, docx)
        self.assertTrue(docx["transferred"])
        self.assertRegex(docx["path"], r"^%s/agent_outputs/\d{4}-\d\d-\d\d \d{4} "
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
        self.assertEqual(self.store.record(docx["upload"]["id"])["status"], "indexed")
        self.assertIn(docx["path"], self.rag.paths("/index/upsert/file/check"))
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


if __name__ == "__main__":
    unittest.main()
