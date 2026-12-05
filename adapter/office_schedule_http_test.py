"""F2 (R-M12) over HTTP: scheduling an approved task, its runs on a fake clock, the
scope computed again at each run (it only narrows), the save rule and the marks of
a scheduled result. The model, the RAG and the file channel are fakes: these tests
say nothing about a real model's answers or a night run on a real ViVeSecBox."""
import datetime
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

import drive_probe
import drivestore
import schedstore
import scope
import task_schedule
from office_task_http_test import QUERY, TaskHttpCase
from store_http_test import OTHER, ROOM

DAILY = {"freq": "daily", "time": "07:00"}
MARKS = ("Scheduled run, without human approval", "Ütemezett futás, emberi jóváhagyás nélkül",
         "Planlagt kørsel, uden menneskelig godkendelse",
         "Geplanter Lauf, ohne menschliche Freigabe")


class ScheduleHttpCase(TaskHttpCase):
    def setUp(self):
        super().setUp()
        self.sched_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.sched_dir.cleanup)
        self.entitled = os.path.join(self.sched_dir.name, "entitlements.json")
        self.grant({"anna": [ROOM], "bela": [ROOM]})
        self.real_caller_ok = self.service._schedule_caller_ok
        for name, value in (
                ("SCHEDULES", schedstore.ScheduleStore(os.path.join(self.sched_dir.name, "s"))),
                ("SCHEDULE", task_schedule.settings({})),
                ("ENTITLEMENTS", scope.Entitlements(self.entitled)),
                ("STORE_WRITERS", drivestore.parse_writers("user:anna")),
                ("_schedule_caller_ok", lambda caller: caller is not None)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def grant(self, grants):
        with open(self.entitled, "w", encoding="utf-8") as handle:
            json.dump(grants, handle)
        stamp = time.time() + len(json.dumps(grants))
        os.utime(self.entitled, (stamp, stamp))

    def approved(self, **kwargs):
        job_id = self.finished(**kwargs)
        self.assertEqual(self.task("approve", job_id)[0], 200)
        return job_id

    def schedule(self, route, **body):
        who = {key: body.pop(key) for key in ("user", "drive", "drives") if key in body}
        return self.call("POST", "/api/v1/ui/task/schedule/" + route, body, **who)

    def create(self, job_id, recurrence_rule=DAILY, **body):
        status, reply = self.schedule("create", job_id=job_id, recurrence=recurrence_rule, **body)
        self.assertEqual(status, 200, reply)
        return reply["schedule"]

    def run_now(self, sid, user="anna"):
        """Make the schedule due in a minute and let the runner start it: the run's job."""
        record = self.service.SCHEDULES.get(user, ROOM, sid)
        now = time.time()
        self.service.SCHEDULES.update(user, ROOM, sid, next_due=now + 60, retry_at=None)
        runner = task_schedule.Runner(self.service.SCHEDULES, self.service._ScheduleHooks(),
                                      self.service.SCHEDULE, self.service.BOX_TZ,
                                      clock=lambda: now)
        done = runner.tick()
        record = self.service.SCHEDULES.get(user, ROOM, sid)
        if done != [(sid, "queued")]:
            return done, record, None
        job_id = record["pending"]["job_id"]
        self.wait(job_id, user=user)
        return done, record, self.service.JOBS.get(user, ROOM, job_id)

    def listed(self, job_id, user="anna"):
        status, body = self.call("GET", "/api/v1/ui/jobs", user=user)
        self.assertEqual(status, 200)
        return next(job for job in body["jobs"] if job["job_id"] == job_id)


class ScheduleManageTest(ScheduleHttpCase):
    def test_create_list_pause_resume_delete_and_only_the_owner(self):
        job_id = self.approved()
        view = self.create(job_id, {"freq": "weekly", "time": "08:00", "days": [0]})
        sid = view["schedule_id"]
        self.assertEqual((view["state"], view["output"], view["format"], view["target"]),
                         ("active", "report", "docx", ROOM))
        due = datetime.datetime.fromtimestamp(view["next_due"], self.service.BOX_TZ)
        self.assertEqual((due.weekday(), due.strftime("%H:%M")), (0, "08:00"))
        self.assertLess(view["next_start"], view["next_due"])
        status, body = self.schedule("list")
        self.assertEqual((status, body["supported"]), (200, True))
        self.assertEqual([s["schedule_id"] for s in body["schedules"]], [sid])
        self.assertEqual(body["timezone"], self.service.BOX_TZ_NAME)
        # another user: none listed, none to change
        self.assertEqual(self.schedule("list", user="bela")[1]["schedules"], [])
        self.assertEqual(self.schedule("update", schedule_id=sid, state="paused",
                                       user="bela")[0], 404)
        self.assertEqual(self.schedule("delete", schedule_id=sid, user="bela")[0], 404)
        self.assertEqual(self.task("schedule/create", job_id, recurrence=DAILY,
                                   user="bela")[0], 404)
        status, body = self.schedule("update", schedule_id=sid, state="paused")
        self.assertEqual((status, body["schedule"]["state"], body["schedule"]["paused_reason"]),
                         (200, "paused", "user"))
        self.assertEqual(self.schedule("update", schedule_id=sid, state="maybe")[0], 400)
        status, body = self.schedule("update", schedule_id=sid, state="active")
        self.assertEqual((status, body["schedule"]["state"]), (200, "active"))
        self.assertEqual(self.schedule("delete", schedule_id=sid)[1]["deleted"], True)
        self.assertEqual(self.schedule("list")[1]["schedules"], [])

    def test_what_is_refused(self):
        job_id = self.finished()
        self.assertEqual(self.task("schedule/create", job_id, recurrence=DAILY)[1]["error"],
                         "not_approved")
        self.task("approve", job_id)
        status, body = self.task("schedule/create", job_id, recurrence={"freq": "daily",
                                                                         "time": "07:03"})
        self.assertEqual((status, body["error"], body["field"]), (400, "invalid_recurrence",
                                                                   "time"))
        status, body = self.task("schedule/create", job_id, recurrence=DAILY, target=OTHER)
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        status, body = self.task("schedule/create", job_id, recurrence=DAILY, format="pdf")
        self.assertEqual(status, 400)
        with patch.object(self.service, "SCHEDULE", dict(self.service.SCHEDULE,
                                                         max_per_user=1)):
            self.create(job_id)
            self.assertEqual(self.task("schedule/create", job_id, recurrence=DAILY)[1]["error"],
                             "schedule_limit")

    def test_a_web_account_cannot_schedule_yet(self):
        job_id = self.approved()
        with patch.object(self.service, "_schedule_caller_ok", self.real_caller_ok):
            status, body = self.task("schedule/create", job_id, recurrence=DAILY)
            self.assertEqual((status, body["error"]), (403, "schedule_unsupported"))
            status, body = self.schedule("list")
            self.assertEqual((status, body["supported"], body["reason"]),
                             (200, False, "web_account"))
        with patch.object(self.service, "SCHEDULE", dict(self.service.SCHEDULE, enabled=False)):
            self.assertEqual(self.task("schedule/create", job_id, recurrence=DAILY)[1]["error"],
                             "schedule_off")


class ScheduleRunTest(ScheduleHttpCase):
    def test_a_complete_run_is_saved_marked_and_announced(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        self.model.calls.clear()
        done, record, run = self.run_now(sid)
        self.assertEqual(done, [(sid, "queued")])
        self.assertEqual(run["status"], "done")
        self.assertEqual(run["request"]["schedule_id"], sid)
        self.assertEqual(run["request"]["origin"], "background")
        # every model call of the run waited for the task class of the GPU gate
        self.assertTrue(self.model.calls)
        self.assertEqual({cls for _, cls in self.model.calls}, {"task"})
        self.assertEqual((run["task_approved"]["by"], run["task_approved"]["schedule_id"]),
                         ("anna", sid))
        saved = run["task_saves"][0]
        self.assertTrue(saved["transferred"], saved)
        self.assertTrue(saved["path"].startswith(ROOM + "/agent_outputs/"), saved)
        self.worker.drain()
        document = zipfile.ZipFile(io.BytesIO(self.store.read_bytes(saved["path"])))
        text = document.read("word/document.xml").decode("utf-8")
        self.assertTrue(any(mark in text for mark in MARKS), text[:400])
        self.assertEqual(run["schedule_run"]["outcome"], "saved")
        entry = self.listed(run["job_id"])
        self.assertEqual((entry["schedule_id"], entry["schedule"]["outcome"],
                          entry["schedule"]["path"]), (sid, "saved", saved["path"]))
        draft = self.task("get", run["job_id"])[1]["draft"]
        self.assertTrue(any(note.startswith(("Scheduled run on", "Ütemezett futás:"))
                            for note in draft["assumptions"]), draft["assumptions"])
        after = self.service.SCHEDULES.get("anna", ROOM, sid)
        self.assertEqual((after["last"]["outcome"], len(after["durations"])), ("saved", 1))

    def test_a_scheduled_run_goes_to_a_vivesecbox_drive_or_stays_downloadable(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        sent = []

        class Channel:
            reply = {"path": ROOM + "/ViveSec/2026-12/x.docx"}

            def put_file(self, user, drive, name, content, **kwargs):
                sent.append((user, drive, name))
                if self.reply is None:
                    raise self_service.wsfs.ChannelError("no channel")
                return self.reply

        self_service = self.service
        channel = Channel()
        holds = self.service._store_holds
        with patch.object(self.service, "_store_holds", lambda path: path != ROOM and holds(path)), \
                patch.object(self.service, "WSFS", channel):
            run = self.run_now(sid)[2]
            self.assertEqual(run["schedule_run"]["outcome"], "saved")
            self.assertEqual(sent[0][:2], ("anna", ROOM))
            channel.reply = None
            run = self.run_now(sid)[2]
        self.assertEqual((run["schedule_run"]["outcome"], run["schedule_run"]["reason"]),
                         ("stored", "no-channel"))
        self.assertFalse(run["task_saves"][0]["transferred"])

    def test_the_save_rule(self):
        """Only a complete result is saved; partial, a question, a failure only tell."""
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        run = self.run_now(sid)[2]
        request, payload = run["request"], run["result"]
        req_scope = scope.rebuild(ROOM, [ROOM])
        access = self.service._access_of(self.service._schedule_caller(
            self.service.SCHEDULES.get("anna", ROOM, sid)))
        for status, changes, outcome in (
                (200, {"task_status": "partial"}, "partial"),
                (200, {"task_status": "question"}, "question"),
                (200, {"task_status": "empty"}, "failed"),
                (422, {"ok": False, "error": "model_off"}, "failed"),
                (200, {"questions": [{"name": "x", "status": "open"}]}, "question")):
            with self.subTest(outcome=outcome, changes=changes):
                extra = self.service._schedule_finished(
                    "anna", ROOM, run["job_id"], request, status, dict(payload, **changes),
                    req_scope, access)
                self.assertNotIn("task_saves", extra)
                self.assertNotIn("task_approved", extra)
                self.assertEqual(extra["schedule_run"]["outcome"], outcome)

    def test_a_question_without_a_default_stops_the_run_without_a_save(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        self.model.plan = json.dumps(dict(json.loads(self.model.plan), questions=[
            {"name": "hatar", "question": "Mi a hatar?", "options": [], "default": None,
             "why": ""}]))
        run = self.run_now(sid)[2]
        self.assertEqual((run["result"]["task_status"], run["schedule_run"]["outcome"]),
                         ("question", "question"))
        self.assertNotIn("task_saves", run)


class ScheduleScopeTest(ScheduleHttpCase):
    def test_the_run_scope_only_narrows(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        self.grant({"anna": [ROOM, OTHER]})
        run = self.run_now(sid)[2]
        self.assertEqual(run["request"]["scope_drives"], [ROOM])

    def test_a_lost_drive_pauses_without_a_run(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        self.grant({"anna": [OTHER]})
        done, record, run = self.run_now(sid)
        self.assertEqual(done, [(sid, "pause")])
        self.assertIsNone(run)
        self.assertEqual((record["state"], record["paused_reason"]), ("paused", "out_of_scope"))
        skipped = [job for job in self.service.JOBS.list("anna", ROOM)
                   if (job.get("result") or {}).get("error") == "schedule_skipped"]
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["status"], "error")
        self.assertEqual(self.listed(skipped[0]["job_id"])["schedule"]["reason"], "out_of_scope")
        # resuming is checked against the caller's scope now
        status, body = self.schedule("update", schedule_id=sid, state="active")
        self.assertEqual(status, 200, body)

    def test_an_unreachable_box_is_tried_again_not_paused(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        with patch.object(self.service, "_schedule_granted",
                          side_effect=drive_probe.ChannelDown("no channel")):
            done, record, _ = self.run_now(sid)
        self.assertEqual(done, [(sid, "retry")])
        self.assertEqual((record["state"], record["retry_reason"]),
                         ("active", "source_unavailable"))

    def test_a_locked_user_pauses(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        with patch.object(self.service, "_user_locked", lambda *users: "suspended"):
            done, record, _ = self.run_now(sid)
        self.assertEqual((done, record["paused_reason"]), ([(sid, "pause")], "user_locked"))
        sid2 = self.create(job_id)["schedule_id"]
        self.assertEqual(self.service._pause_schedules(["anna"], "user_locked"), 1)
        self.assertEqual(self.service.SCHEDULES.get("anna", ROOM, sid2)["state"], "paused")


class ScheduleRequestTest(ScheduleHttpCase):
    def test_the_periods_move_and_the_run_has_its_date(self):
        status, body = self.call("POST", "/api/v1/ui/ask", {
            "query": "Add ossze a teteleket csoportonkent a 2026-W48 hetre.",
            "task": {"folders": [ROOM + "/q3"]}})
        self.wait(body["job_id"])
        self.task("approve", body["job_id"])
        sid = self.create(body["job_id"])["schedule_id"]
        created = datetime.datetime(2026, 12, 2, 12, tzinfo=self.service.BOX_TZ).timestamp()
        self.service.SCHEDULES.update("anna", ROOM, sid, template_created=created)
        record = self.service.SCHEDULES.get("anna", ROOM, sid)
        due = datetime.datetime(2026, 12, 14, 7, tzinfo=self.service.BOX_TZ).timestamp()
        query, _, _, shifts = self.service._schedule_shift(record, due)
        self.assertEqual(query, "Add ossze a teteleket csoportonkent a 2026-W50 hetre.")
        self.assertEqual(shifts, [("2026-W48", "2026-W50")])
        note = self.service._schedule_note(due)
        self.assertIn("2026-12-14 (Monday)", note)
        run = self.run_now(sid)[2]
        self.assertIn("Scheduled run", run["request"]["schedule_note"])
        self.assertNotIn("context", run["request"])

    def test_a_refinement_is_scheduled_as_the_original_with_its_instructions(self):
        first = self.finished()
        status, body = self.task("refine", first, query="Csak az X csoport.")
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        self.task("approve", body["job_id"])
        sid = self.create(body["job_id"])["schedule_id"]
        record = self.service.SCHEDULES.get("anna", ROOM, sid)
        self.assertEqual(record["request"]["query"],
                         QUERY + "\n\nAdditional instructions:\n- Csak az X csoport.")
        for key in ("context", "follows", "context_files", "refines", "conversation_id"):
            self.assertNotIn(key, record["request"])


class ScheduleRoundTwoTest(ScheduleHttpCase):
    """F2 2nd round: run now, edit, a target drive of the caller's choice, the
    preview of the next request, and "Run and schedule" on a proposal."""

    def test_run_now_saves_by_the_same_rules_and_keeps_the_deadline(self):
        job_id = self.approved()
        view = self.create(job_id)
        sid = view["schedule_id"]
        status, body = self.schedule("run", schedule_id=sid)
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        run = self.service.JOBS.get("anna", ROOM, body["job_id"])
        self.assertTrue(run["request"]["schedule_manual"])
        self.assertEqual((run["schedule_run"]["outcome"], run["schedule_run"]["late"],
                          run["schedule_run"]["manual"]), ("saved", False, True))
        record = self.service.SCHEDULES.get("anna", ROOM, sid)
        self.assertEqual(record["next_due"], view["next_due"])
        self.assertEqual(self.schedule("run", schedule_id=sid, user="bela")[0], 404)

    def test_run_now_without_the_drive_pauses(self):
        sid = self.create(self.approved())["schedule_id"]
        self.grant({"anna": [OTHER]})
        status, body = self.schedule("run", schedule_id=sid)
        self.assertEqual((status, body["error"], body["paused"]), (403, "out_of_scope", True))
        self.assertEqual(body["schedule"]["state"], "paused")
        self.grant({"anna": [ROOM]})
        with patch.object(self.service, "_schedule_granted",
                          side_effect=drive_probe.ChannelDown("no channel")):
            status, body = self.schedule("run", schedule_id=sid)
        self.assertEqual((status, body["error"]), (503, "source_unavailable"))

    def test_edit_the_rule_the_output_and_the_target(self):
        both = (ROOM + "/", OTHER + "/")
        self.assertEqual(self.upload(OTHER + "/x.txt", drives=both)[0], 202)
        self.worker.drain()
        sid = self.create(self.approved())["schedule_id"]
        status, body = self.schedule("update", schedule_id=sid,
                                     recurrence={"freq": "monthly", "time": "06:30",
                                                 "day": "last"}, format="xlsx")
        self.assertEqual(status, 200, body)
        view = body["schedule"]
        due = datetime.datetime.fromtimestamp(view["next_due"], self.service.BOX_TZ)
        self.assertEqual(due.strftime("%H:%M"), "06:30")
        self.assertEqual((due + datetime.timedelta(days=1)).day, 1)
        self.assertEqual((view["output"], view["format"]), ("report", "xlsx"))
        self.assertEqual(self.schedule("update", schedule_id=sid,
                                       recurrence={"freq": "daily", "time": "06:31"})[0], 400)
        self.assertEqual(self.schedule("update", schedule_id=sid)[0], 400)
        # a target outside the caller's scope now is refused
        status, body = self.schedule("update", schedule_id=sid, target=OTHER)
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        status, body = self.schedule("update", schedule_id=sid, target=OTHER, drives=both)
        self.assertEqual((status, body["schedule"]["target"]), (200, OTHER))
        # the run reads only the task's drive and saves to the target while granted
        self.grant({"anna": [ROOM, OTHER]})
        run = self.run_now(sid)[2]
        self.assertEqual(run["request"]["scope_drives"], [ROOM])
        saved = run["task_saves"][0]
        self.assertTrue(saved["path"].startswith(OTHER + "/agent_outputs/"), saved)
        self.grant({"anna": [ROOM]})
        done, record, _ = self.run_now(sid)
        self.assertEqual((done, record["paused_reason"]), ([(sid, "pause")], "out_of_scope"))

    def test_create_with_a_target_the_caller_is_granted(self):
        job_id = self.approved()
        status, body = self.task("schedule/create", job_id, recurrence=DAILY, target=OTHER)
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        status, body = self.task("schedule/create", job_id, recurrence=DAILY, target=OTHER,
                                 drives=(ROOM + "/", OTHER + "/"))
        self.assertEqual((status, body["schedule"]["target"]), (200, OTHER))

    def test_the_preview_shows_the_next_request(self):
        status, body = self.call("POST", "/api/v1/ui/ask", {
            "query": "Add ossze a teteleket a 2026-W48 hetre.",
            "task": {"folders": [ROOM + "/q3"]}})
        self.wait(body["job_id"])
        rule = {"freq": "weekly", "time": "07:00", "days": [0]}
        status, preview = self.schedule("preview", job_id=body["job_id"], recurrence=rule)
        self.assertEqual(status, 200, preview)
        due = datetime.datetime.fromtimestamp(preview["next_due"], self.service.BOX_TZ)
        made = datetime.datetime.now(self.service.BOX_TZ)
        weeks = (due.date() - (made.date() - datetime.timedelta(days=made.weekday()))).days // 7
        if weeks:
            self.assertNotIn("2026-W48", preview["query"])
            self.assertEqual(preview["shifts"][0][0], "2026-W48")
        self.assertEqual(preview["run_date"], due.strftime("%Y-%m-%d"))
        self.assertLess(preview["next_start"], preview["next_due"])
        self.task("approve", body["job_id"])
        sid = self.create(body["job_id"], rule)["schedule_id"]
        status, again = self.schedule("preview", schedule_id=sid)
        self.assertEqual((status, again["query"]), (200, preview["query"]))
        self.assertEqual(self.schedule("preview", schedule_id=sid, user="bela")[0], 404)
        self.assertEqual(self.schedule("preview")[0], 400)

    def proposal(self):
        return self.service.PROPOSALS.put("anna", ROOM + "/", {
            "query": QUERY, "items": [ROOM + "/q3/koltseg.csv"]})["proposal_id"]

    def test_run_and_schedule_waits_for_the_first_approval(self):
        pid = self.proposal()
        status, preview = self.schedule("preview", proposal_id=pid, recurrence=DAILY)
        self.assertEqual((status, preview["query"]), (200, QUERY))
        status, body = self.call("POST", "/api/v1/ui/task/start", {
            "proposal_id": pid, "schedule": {"recurrence": DAILY, "format": "xlsx"}})
        self.assertEqual(status, 202, body)
        self.assertIsNone(body["schedule_error"])
        sid = body["schedule"]["schedule_id"]
        self.assertEqual(body["schedule"]["state"], "awaiting_approval")
        self.wait(body["job_id"])
        # waiting: it does not run, cannot be resumed, but can be changed
        self.assertEqual(self.schedule("run", schedule_id=sid)[1]["error"], "awaiting_approval")
        self.assertEqual(self.schedule("update", schedule_id=sid, state="active")[0], 409)
        status, changed = self.schedule("update", schedule_id=sid,
                                        recurrence={"freq": "daily", "time": "06:00"})
        self.assertEqual((status, changed["schedule"]["next_due"]), (200, None))
        status, approved = self.task("approve", body["job_id"])
        self.assertEqual(status, 200, approved)
        [view] = approved["schedules"]
        self.assertIsNone(view["error"])
        self.assertEqual((view["state"], view["format"], view["recurrence"]["time"]),
                         ("active", "xlsx", "06:00"))
        record = self.service.SCHEDULES.get("anna", ROOM, sid)
        self.assertEqual(record["request"]["query"], QUERY)
        self.assertEqual(record["job_id"], body["job_id"])
        # approving again switches nothing more
        self.assertNotIn("schedules", self.task("approve", body["job_id"])[1])

    def test_run_and_schedule_is_refused_like_a_schedule(self):
        pid = self.proposal()
        status, body = self.call("POST", "/api/v1/ui/task/start", {
            "proposal_id": pid, "schedule": {"recurrence": {"freq": "daily", "time": "7"}}})
        self.assertEqual((status, body["error"]), (400, "invalid_recurrence"))
        status, body = self.call("POST", "/api/v1/ui/task/start", {
            "proposal_id": pid, "schedule": {"recurrence": DAILY, "target": OTHER}})
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        with patch.object(self.service, "_schedule_caller_ok", self.real_caller_ok):
            status, body = self.call("POST", "/api/v1/ui/task/start", {
                "proposal_id": pid, "schedule": {"recurrence": DAILY}})
        self.assertEqual((status, body["error"]), (403, "schedule_unsupported"))
        # nothing was started: the proposal is still there
        self.assertIsNotNone(self.service.PROPOSALS.get("anna", ROOM + "/", pid))

    def test_an_answered_question_switches_the_schedule_on(self):
        self.model.plan = json.dumps(dict(json.loads(self.model.plan), questions=[
            {"name": "hatar", "question": "Mi a hatar?", "options": [], "default": None,
             "why": ""}]))
        pid = self.proposal()
        status, body = self.call("POST", "/api/v1/ui/task/start", {
            "proposal_id": pid, "schedule": {"recurrence": DAILY}})
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        sid = body["schedule"]["schedule_id"]
        self.model.plan = json.dumps(dict(json.loads(self.model.plan), questions=[]))
        status, answer = self.task("answer", body["job_id"], answers={"hatar": "100"})
        self.assertEqual(status, 202, answer)
        self.wait(answer["job_id"])
        status, approved = self.task("approve", answer["job_id"])
        self.assertEqual((status, approved["schedules"][0]["schedule_id"]), (200, sid))
        self.assertEqual(self.service.SCHEDULES.get("anna", ROOM, sid)["state"], "active")


if __name__ == "__main__":
    unittest.main()
