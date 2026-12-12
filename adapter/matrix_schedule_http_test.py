"""Matrix schedules over HTTP (standalone, no office agent): a finished background task
of the list runs again by a rule; the account's state and rooms are asked at every run
(/auth/link/principal, faked here), the case number follows the schedule's rule and goes
into the query log, the answer is saved into a folder of a room by a name template, and
the administrator lists, pauses and resumes every schedule. The model and the RAG are
fakes (`_answer`): these tests say nothing about a real model's answers."""
import datetime
import io
import json
import os
import tempfile
import time
import unittest
import uuid
import zipfile
from unittest.mock import patch

import authlink
import company_profile
import corpus
import gpu_gate
import jobstore
import purpose
import querylog
import schedstore
import session
import task_schedule
import templates
from store_http_test import ROOM, StandaloneHttpCase, b64

MONTHLY = {"freq": "monthly", "time": "07:00", "day": 1}
DEC = datetime.date(2026, 12, 12)


class FakePrincipal:
    """The auth service's /auth/link/principal of the Matrix's accounts."""
    enabled = True

    def __init__(self):
        self.accounts = {"anna": {"state": "active", "username": "anna", "roles": ["admin"],
                                  "groups": [], "drives": [ROOM + "/"], "vvs_user": None},
                         "bela": {"state": "active", "username": "bela", "roles": ["analyst"],
                                  "groups": [], "drives": [ROOM + "/"], "vvs_user": None}}
        self.down = False
        self.calls = []

    def principal(self, username):
        self.calls.append(username)
        if self.down:
            raise authlink.LinkError(503, "link_unavailable")
        found = self.accounts.get(username)
        return dict(found) if found else dict(authlink.DELETED_PRINCIPAL, username=username)


class MatrixScheduleCase(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.store.create_room("cases")
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        root = self.work.name
        self.logdir = os.path.join(root, "log")
        self.company = company_profile.CompanyProfile(
            templates.TemplateStore(os.path.join(root, "templates")))
        self.company.set_case_settings("admin", 0, numbering={
            "template": "BV-{ÉÉÉÉ}-{SORSZÁM:4}", "prefix": "", "start": 1, "reset": "yearly"})
        self.link = FakePrincipal()
        self.answers = []
        self.drive = corpus.decode_vvs_drive(b64(ROOM + "/"))

        def answer(user, drive, query, top_k, lang, action=None, *args, **kwargs):
            self.answers.append({"query": query, "action": action, "class": gpu_gate.current_class(),
                                 "history": args[4], "conversation_id": args[9]})
            return {"ok": True, "answer": "Havi összefoglaló [#1].", "lang": "hu",
                    "citations": [{"ref": 1, "path": ROOM + "/a.txt", "page_number": 2}]}

        required = purpose.settings({"ADAPTER_PURPOSE": "required",
                                     "ADAPTER_PURPOSE_FIELDS": "case_ref"})
        for name, value in (
                ("SCHEDULES", schedstore.ScheduleStore(os.path.join(root, "schedules"))),
                ("SCHEDULE", task_schedule.settings({})),
                ("JOBS", jobstore.JobStore(os.path.join(root, "jobs"))),
                ("SESSIONS", session.SessionManager()),
                ("LINK", self.link), ("PURPOSE", required), ("COMPANY", self.company),
                ("QUERY_LOG", querylog.QueryLog(self.logdir)), ("_case_day", lambda: DEC),
                ("_answer", answer)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    # -- helpers ---------------------------------------------------------------------
    def finished(self, user="anna", case_ref="BV-2026-0007", origin="background"):
        """A finished background task of the list (a quick action)."""
        job_id = uuid.uuid4().hex
        self.service.JOBS.create(job_id, user, self.drive, {
            "query": "Havi összefoglaló a látogatásokról", "top_k": 4, "lang": "hu",
            "action": "summary", "mode": None, "files": [], "params": {}, "agent": None,
            "profile": "grounded", "scope_drives": [ROOM], "origin": origin,
            "purpose": {"case_ref": case_ref}, "access": {}})
        self.service.JOBS.start(user, self.drive, job_id)
        self.service.JOBS.finish(user, self.drive, job_id, 200, {"ok": True, "answer": "x"})
        return job_id

    def schedule(self, route, user="anna", roles=("admin",), **body):
        return self.call("POST", "/api/v1/ui/task/schedule/" + route, body, user=user,
                         roles=roles)

    def create(self, job_id, **body):
        body.setdefault("recurrence", MONTHLY)
        body.setdefault("case_ref", "BV-2026-0007")
        status, reply = self.schedule("create", job_id=job_id, **body)
        self.assertEqual(status, 200, reply)
        return reply["schedule"]

    def run_due(self, sid, user="anna"):
        """Make the schedule due in a minute and let the runner start it."""
        now = time.time()
        self.service.SCHEDULES.update(user, self.drive, sid, next_due=now + 60, retry_at=None)
        runner = task_schedule.Runner(self.service.SCHEDULES, self.service._ScheduleHooks(),
                                      self.service.SCHEDULE, self.service.BOX_TZ,
                                      clock=lambda: now)
        done = runner.tick()
        record = self.service.SCHEDULES.get(user, self.drive, sid)
        if done != [(sid, "queued")]:
            return done, record, None
        job_id = record["pending"]["job_id"]
        deadline = time.time() + 20
        while time.time() < deadline:
            job = self.service.JOBS.get(user, self.drive, job_id)
            if job and job.get("status") in ("done", "error", "cancelled"):
                return done, record, job
            time.sleep(0.05)
        self.fail("the run did not end")

    def logged(self, kind):
        records = querylog.QueryLog(self.logdir).read(DEC - datetime.timedelta(days=400),
                                                      datetime.date.today() + datetime.timedelta(
                                                          days=1))["records"]
        return [r for r in records if r.get("kind") == kind]


class MatrixScheduleRunTest(MatrixScheduleCase):
    def test_a_monthly_task_runs_on_a_new_case_number_each_time_and_is_logged(self):
        """Acceptance: a Matrix task scheduled monthly, each run logged with the case
        number its rule gave it."""
        job_id = self.finished()
        view = self.create(job_id, case_run="new", folder="Riportok/Havi",
                           name_template="{ÜGYSZÁM} havi {DÁTUM}", notify=["failed"])
        sid = view["schedule_id"]
        self.assertEqual((view["kind"], view["state"], view["target"], view["case_run"]),
                         ("matrix", "active", ROOM, "new"))
        due = datetime.datetime.fromtimestamp(view["next_due"], self.service.BOX_TZ)
        self.assertEqual((due.day, due.strftime("%H:%M")), (1, "07:00"))
        refs = []
        for _ in range(2):
            done, _, run = self.run_due(sid)
            self.assertEqual(done, [(sid, "queued")])
            self.assertEqual(run["status"], "done", run)
            refs.append(run["request"]["purpose"]["case_ref"])
            info = run["schedule_run"]
            self.assertEqual((info["outcome"], info["case_ref"]), ("saved", refs[-1]), info)
            self.assertTrue(info["path"].startswith(ROOM + "/Riportok/Havi/%s havi " % refs[-1]),
                            info["path"])
            self.assertTrue(info["path"].endswith(".docx"))
            # a complete result is not among the notified kinds: no "new" mark
            self.assertIsNotNone(run.get("seen_ts"))
        self.assertEqual(refs, ["BV-2026-0001", "BV-2026-0002"])
        # the GPU work waited in the task class, without a conversation
        self.assertEqual({a["class"] for a in self.answers}, {"task"})
        self.assertEqual({(len(a["history"]), a["conversation_id"]) for a in self.answers},
                         {(0, "~schedule-" + sid)})
        self.assertEqual([a["query"] for a in self.answers], ["Havi összefoglaló a látogatásokról"] * 2)
        logged = [r for r in self.logged("summary") if (r.get("result") or {}).get("schedule_id") == sid]
        self.assertEqual(sorted(r["case_ref"] for r in logged), refs)
        self.worker.drain()
        record = self.service.SCHEDULES.get("anna", self.drive, sid)
        self.assertEqual((record["runs"], record["last"]["outcome"]), (2, "saved"))
        # the answer is a document of the room now, marked as a run nobody reviewed
        content = self.store.read_bytes(record["last"]["path"])
        text = zipfile.ZipFile(io.BytesIO(content)).read("word/document.xml").decode("utf-8")
        self.assertIn("Ütemezett futás, emberi jóváhagyás nélkül", text)

    def test_the_same_case_number_every_run(self):
        job_id = self.finished(case_ref="BV-2026-0007")
        sid = self.create(job_id, case_run="same")["schedule_id"]
        first = self.run_due(sid)[2]
        second = self.run_due(sid)[2]
        self.assertEqual([first["request"]["purpose"]["case_ref"],
                          second["request"]["purpose"]["case_ref"]],
                         ["BV-2026-0007", "BV-2026-0007"])
        # a done run notifies by default: it stays new
        self.assertIsNone(second.get("seen_ts"))
        # without a number of the task, the first run's own is kept
        job_id = self.finished(case_ref="")
        sid = self.create(job_id, case_run="same")["schedule_id"]
        refs = [self.run_due(sid)[2]["request"]["purpose"]["case_ref"] for _ in range(2)]
        self.assertEqual(refs, ["BV-2026-0001", "BV-2026-0001"])
        self.assertEqual(self.service.SCHEDULES.get("anna", self.drive, sid)["case_ref"],
                         "BV-2026-0001")

    def test_a_locked_account_or_a_lost_room_pauses_and_an_unanswered_check_waits(self):
        job_id = self.finished()
        sid = self.create(job_id)["schedule_id"]
        self.link.accounts["anna"]["state"] = "suspended"
        done, record, _ = self.run_due(sid)
        self.assertEqual(done, [(sid, "pause")])
        record = self.service.SCHEDULES.get("anna", self.drive, sid)
        self.assertEqual((record["state"], record["paused_reason"]), ("paused", "user_locked"))
        listed = self.call("GET", "/api/v1/ui/jobs")[1]["jobs"]
        skipped = [j for j in listed if j["schedule_id"] == sid]
        self.assertEqual((skipped[0]["kind"], skipped[0]["schedule"]["reason"]),
                         (None, "user_locked"))
        self.link.accounts["anna"].update(state="active", drives=["/storage/drives/other/"])
        self.service.SCHEDULES.update("anna", self.drive, sid, state="active", paused_reason=None)
        done = self.run_due(sid)[0]
        self.assertEqual(done, [(sid, "pause")])
        self.assertEqual(self.service.SCHEDULES.get("anna", self.drive, sid)["paused_reason"],
                         "out_of_scope")
        self.link.accounts["anna"]["drives"] = [ROOM + "/"]
        self.link.down = True
        self.service.SCHEDULES.update("anna", self.drive, sid, state="active", paused_reason=None)
        done = self.run_due(sid)[0]
        self.assertEqual(done, [(sid, "retry")])
        self.assertEqual(self.answers, [])

    def test_a_save_checks_the_account_again(self):
        job_id = self.finished()
        sid = self.create(job_id)["schedule_id"]
        original = self.service._answer

        def answer_then_lock(*args, **kwargs):
            self.link.accounts["anna"]["state"] = "revoked"
            return original(*args, **kwargs)

        with patch.object(self.service, "_answer", answer_then_lock):
            run = self.run_due(sid)[2]
        self.assertEqual((run["schedule_run"]["outcome"], run["schedule_run"]["reason"]),
                         ("not_saved", "user_locked"))


class MatrixScheduleManageTest(MatrixScheduleCase):
    def test_what_is_refused(self):
        job_id = self.finished()
        for body, field in (({"folder": "../x"}, "folder"), ({"name_template": "{NOPE}"},
                                                            "name_template"),
                            ({"notify": ["always"]}, "notify"), ({"case_run": "each"}, "case_run"),
                            ({"format": "xlsx"}, "format")):
            status, reply = self.schedule("create", job_id=job_id, recurrence=MONTHLY,
                                          case_ref="BV-2026-0007", **body)
            self.assertEqual((status, reply.get("field")), (400, field), reply)
        chat = self.finished(origin="chat")
        self.assertEqual(self.schedule("create", job_id=chat, recurrence=MONTHLY,
                                       case_ref="BV-2026-0007")[1]["error"], "not_schedulable")
        self.assertEqual(self.schedule("create", job_id=job_id, recurrence=MONTHLY,
                                       case_ref="BV-2026-0007", target="/storage/drives/other")[0],
                         403)
        self.company.set_case_settings("admin", self.company.state()["revision"],
                                       clear_numbering=True)
        status, reply = self.schedule("create", job_id=job_id, recurrence=MONTHLY,
                                      case_ref="BV-2026-0007", case_run="new")
        self.assertEqual((status, reply["error"]), (400, "case_numbering_off"))
        # without the principal check no run could be checked: nothing is scheduled
        with patch.object(self.service, "LINK", authlink.AuthLink(None, None, None)):
            status, body = self.schedule("list")
            self.assertEqual((status, body["supported"], body["reason"]),
                             (200, False, "no_principal"))
            self.assertEqual(self.schedule("create", job_id=job_id, recurrence=MONTHLY,
                                           case_ref="BV-2026-0007")[1]["error"],
                             "schedule_unsupported")

    def test_list_change_preview_and_another_users_schedule(self):
        job_id = self.finished()
        sid = self.create(job_id)["schedule_id"]
        status, body = self.schedule("list")
        self.assertEqual((status, body["supported"], body["kind"], body["case_runs"]),
                         (200, True, "matrix", ["same", "new"]))
        self.assertEqual([s["schedule_id"] for s in body["schedules"]], [sid])
        self.assertEqual(self.schedule("list", user="bela", roles=("analyst",))[1]["schedules"], [])
        status, body = self.schedule("update", schedule_id=sid, format="pdf",
                                     name_template="{TITLE} {DATE}", notify=["done", "failed"])
        self.assertEqual(status, 200, body)
        self.assertEqual((body["schedule"]["format"], body["schedule"]["notify"]),
                         ("pdf", ["done", "failed"]))
        status, body = self.schedule("preview", job_id=job_id, recurrence=MONTHLY,
                                     name_template="{CASE} {DATE}", format="docx")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["runs"]), 5)
        first = datetime.datetime.fromtimestamp(body["runs"][0]["due"], self.service.BOX_TZ)
        self.assertEqual(body["name_preview"],
                         "BV-2026-0001 %s.docx" % first.strftime("%Y-%m-%d"))
        self.assertEqual(self.schedule("delete", schedule_id=sid)[1]["deleted"], True)


class AdminSchedulesTest(MatrixScheduleCase):
    def test_the_administrator_lists_pauses_and_resumes_every_schedule(self):
        mine = self.create(self.finished())["schedule_id"]
        job_id = self.finished(user="bela")
        status, reply = self.schedule("create", user="bela", roles=("analyst",), job_id=job_id,
                                      recurrence=MONTHLY, case_ref="BV-2026-0007")
        self.assertEqual(status, 200, reply)
        hers = reply["schedule"]["schedule_id"]
        status, body = self.call("GET", "/api/v1/ui/admin/schedules")
        self.assertEqual(status, 200, body)
        listed = {s["schedule_id"]: s for s in body["schedules"]}
        self.assertEqual(set(listed), {mine, hers})
        self.assertEqual((listed[hers]["owner"], listed[hers]["state"], listed[hers]["kind"]),
                         ("bela", "active", "matrix"))
        self.assertIsNotNone(listed[hers]["next_due_local"])
        self.assertEqual(self.call("GET", "/api/v1/ui/admin/schedules", user="bela",
                                   roles=("analyst",))[0], 403)
        status, body = self.call("POST", "/api/v1/ui/admin/schedules/pause", {"schedule_id": hers})
        self.assertEqual((status, body["schedule"]["state"], body["schedule"]["paused_by"]),
                         (200, "paused", "anna"))
        # the owner cannot resume or run it
        self.assertEqual(self.schedule("update", user="bela", roles=("analyst",),
                                       schedule_id=hers, state="active")[1]["error"],
                         "paused_by_admin")
        self.assertEqual(self.schedule("run", user="bela", roles=("analyst",),
                                       schedule_id=hers)[1]["error"], "paused_by_admin")
        self.assertEqual(self.call("POST", "/api/v1/ui/admin/schedules/pause",
                                   {"schedule_id": hers})[0], 409)
        status, body = self.call("POST", "/api/v1/ui/admin/schedules/resume", {"schedule_id": hers})
        self.assertEqual((status, body["schedule"]["state"]), (200, "active"))
        self.assertEqual(self.call("POST", "/api/v1/ui/admin/schedules/resume",
                                   {"schedule_id": "0" * 32})[0], 404)
        with open(os.path.join(self.store.root, "events.jsonl"), encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle]
        self.assertEqual([(e["action"], e["owner"]) for e in events if e["action"].startswith("schedule_")],
                         [("schedule_pause", "bela"), ("schedule_resume", "bela")])
        self.assertEqual(len(self.logged("admin:schedule:pause")), 1)


if __name__ == "__main__":
    unittest.main()
