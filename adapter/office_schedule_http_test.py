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

import authlink
import corpus
import drive_probe
import drivestore
import identity
import integration
import jobstore
import office_task
import schedstore
import scope
import task_schedule
import wsfs
from channel_test import BOARD, HR, LOCAL, TEAM, FakeLink, b64
from office_task_http_test import QUERY, TaskHttpCase
from store_http_test import NOW, OTHER, ROOM, SECRET, StandaloneHttpCase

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

    def test_the_folder_and_the_name_template_of_a_run(self):
        job_id = self.approved()
        view = self.create(job_id, folder="Havi/Riport", name_template="Riport {DATE}",
                           notify=["failed"])
        sid = view["schedule_id"]
        self.assertEqual((view["folder"], view["name_template"], view["notify"]),
                         ("Havi/Riport", "Riport {DATE}", ["failed"]))
        run = self.run_now(sid)[2]
        saved = run["task_saves"][0]
        self.assertTrue(saved["path"].startswith(ROOM + "/Havi/Riport/Riport 20"), saved)
        # a saved run is not among the notified kinds
        self.assertIsNotNone(run.get("seen_ts"))
        status, body = self.schedule("update", schedule_id=sid, folder="../x")
        self.assertEqual((status, body["field"]), (400, "folder"))
        # a ViVeSecBox drive decides its own folder
        with patch.object(self.service, "_store_holds", lambda path: False):
            status, body = self.schedule("update", schedule_id=sid, folder="Masik")
        self.assertEqual((status, body["error"]), (400, "folder_unsupported"))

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


class ScheduleRuleTest(ScheduleHttpCase):
    """The new rules over HTTP: validation, the preview of the next five runs, the end
    of a schedule. The dates depend on today, so the checks are about what must hold
    for every run."""

    def preview(self, rule, **body):
        return self.schedule("preview", recurrence=rule, **body)

    def test_a_rule_alone_is_previewed_with_five_runs(self):
        rule = {"freq": "quarterly", "time": "07:00", "workday": "last"}
        status, body = self.preview(rule)
        self.assertEqual(status, 200, body)
        self.assertEqual((len(body["runs"]), body["timezone"], body["recurrence"]),
                         (5, self.service.BOX_TZ_NAME, rule))
        days = [datetime.date.fromisoformat(run["date"]) for run in body["runs"]]
        self.assertEqual(days, sorted(days))
        for run in body["runs"]:
            self.assertTrue(run["local"].endswith(" 07:00"))
            self.assertIsNone(run["moved_from"])
            self.assertLess(datetime.date.fromisoformat(run["date"]).weekday(), 5)
            self.assertIn(run["date"][5:], ("03-31", "06-30", "09-30", "12-31",
                                            "03-30", "06-29", "09-29", "12-30", "03-29",
                                            "06-28", "09-28", "12-29"))

    def test_a_run_moved_off_a_holiday_names_the_asked_day(self):
        status, body = self.preview({"freq": "yearly", "time": "07:00", "month": 1, "day": 1,
                                     "holiday": "next"})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["runs"]), 5)
        for run in body["runs"]:
            self.assertTrue(run["moved_from"].endswith("-01-01"))
            self.assertGreater(run["date"], run["moved_from"])
        status, body = self.preview({"freq": "daily", "time": "07:00",
                                     "end": {"type": "count", "count": 2}})
        self.assertEqual((status, len(body["runs"])), (200, 2))

    def test_what_is_not_a_rule_is_refused_before_anything_is_stored(self):
        status, body = self.preview({"freq": "quarterly", "time": "07:00", "month": 4,
                                     "day": 1})
        self.assertEqual((status, body["error"], body["field"]), (400, "invalid_recurrence",
                                                                   "month"))
        self.assertEqual(self.schedule("preview")[0], 400)
        job_id = self.approved()
        for rule, field in (({"freq": "once", "time": "07:00", "date": "2020-01-01"},
                             "recurrence"),
                            ({"freq": "daily", "time": "07:00",
                              "end": {"type": "until", "date": "2020-01-01"}}, "recurrence"),
                            ({"freq": "daily", "time": "07:00", "holiday": "later"}, "holiday")):
            status, body = self.task("schedule/create", job_id, recurrence=rule)
            self.assertEqual((status, body["error"], body["field"]), (400, "invalid_recurrence",
                                                                       field), rule)
        self.assertEqual(self.schedule("list")[1]["schedules"], [])

    def test_a_new_rule_is_created_and_kept_as_given(self):
        job_id = self.approved()
        rule = {"freq": "monthly", "time": "07:00", "nth": "last", "weekday": 4,
                "holiday": "previous", "end": {"type": "count", "count": 3}}
        view = self.create(job_id, rule)
        self.assertEqual((view["recurrence"], view["runs"], view["ended_reason"]), (rule, 0, None))
        due = datetime.datetime.fromtimestamp(view["next_due"], self.service.BOX_TZ)
        self.assertLess(due.weekday(), 5)
        status, body = self.schedule("preview", schedule_id=view["schedule_id"])
        self.assertEqual((status, len(body["runs"])), (200, 3))
        self.assertEqual(body["runs"][0]["due"], view["next_due"])

    def test_an_ended_schedule_stays_listed_and_a_new_rule_revives_it(self):
        job_id = self.approved()
        sid = self.create(job_id)["schedule_id"]
        self.service.SCHEDULES.update("anna", ROOM, sid, state="ended", next_due=None, runs=1,
                                      ended_reason="count")
        view = self.schedule("list")[1]["schedules"][0]
        self.assertEqual((view["state"], view["next_due"], view["ended_reason"], view["runs"]),
                         ("ended", None, "count", 1))
        status, body = self.schedule("update", schedule_id=sid, state="active")
        self.assertEqual((status, body["error"], body["reason"]), (409, "ended", "count"))
        status, body = self.schedule("update", schedule_id=sid,
                                     recurrence={"freq": "daily", "time": "08:00",
                                                 "end": {"type": "count", "count": 2}})
        self.assertEqual(status, 200, body)
        view = body["schedule"]
        self.assertEqual((view["state"], view["runs"], view["ended_reason"]), ("active", 0, None))
        self.assertIsNotNone(view["next_due"])

    def test_a_schedule_stored_before_the_new_fields_still_lists(self):
        job_id = self.approved()
        sid = self.create(job_id, {"freq": "monthly", "time": "06:00", "day": "last"}
                          )["schedule_id"]
        record = dict(self.service.SCHEDULES.get("anna", ROOM, sid))
        self.service.SCHEDULES.delete("anna", ROOM, sid)
        for key in ("runs", "ended_reason", "user", "drive"):
            record.pop(key, None)
        self.service.SCHEDULES.create("anna", ROOM, record)
        view = self.schedule("list")[1]["schedules"][0]
        self.assertEqual((view["runs"], view["recurrence"], view["state"]),
                         (0, {"freq": "monthly", "time": "06:00", "day": "last"}, "active"))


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


class FlakyChannel:
    """The ws-fs hub: down (put-file raises) until `up`, then the box saves."""

    def __init__(self):
        self.up = False
        self.sent = []

    def connected(self):
        return self.up

    def put_file(self, user, drive, name, content, **kwargs):
        self.sent.append((user, drive, name))
        if not self.up:
            raise wsfs.ChannelError("no channel")
        return {"path": drive + "/ViveSec/2026-12/" + name}


class ScheduleRedeliverTest(ScheduleHttpCase):
    """A scheduled result the file channel could not take goes to its drive again once
    the channel is back, with the target's rights checked again."""

    def setUp(self):
        super().setUp()
        self.channel = FlakyChannel()
        holds = self.service._store_holds
        for name, value in (("_store_holds", lambda path: path != ROOM and holds(path)),
                            ("WSFS", self.channel)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def stored_run(self):
        sid = self.create(self.approved())["schedule_id"]
        run = self.run_now(sid)[2]
        self.assertEqual(run["schedule_run"]["outcome"], "stored")
        self.assertEqual(run["schedule_run"]["redeliver"],
                         {"stored": run["task_saves"][0]["name"], "target": ROOM, "attempts": 0})
        waiting = self.service.SCHEDULES.get("anna", ROOM, sid)["redeliver"]
        self.assertEqual([item["job_id"] for item in waiting], [run["job_id"]])
        return sid, run

    def redeliver(self, after=120):
        now = time.time() + after
        return task_schedule.Runner(self.service.SCHEDULES, self.service._ScheduleHooks(),
                                    self.service.SCHEDULE, self.service.BOX_TZ,
                                    clock=lambda: now).redeliver()

    def test_the_result_is_sent_when_the_channel_is_back(self):
        sid, run = self.stored_run()
        name = run["task_saves"][0]["name"]
        self.assertIsNotNone(self.service.FILES.get("anna", ROOM, name))
        self.assertEqual(self.redeliver(), [])  # the channel is still down: no try
        self.channel.up = True
        self.assertEqual(self.redeliver(), [(sid, run["job_id"], "saved")])
        self.assertEqual(self.channel.sent[-1], ("anna", ROOM, name))
        job = self.service.JOBS.get("anna", ROOM, run["job_id"])
        path = ROOM + "/ViveSec/2026-12/" + name
        self.assertEqual((job["schedule_run"]["outcome"], job["schedule_run"]["path"],
                          job["schedule_run"]["redeliver"]["attempts"]), ("saved", path, 1))
        self.assertEqual((job["task_saves"][0]["transferred"], job["task_saves"][0]["path"]),
                         (True, path))
        self.assertIsNone(self.service.FILES.get("anna", ROOM, name))
        record = self.service.SCHEDULES.get("anna", ROOM, sid)
        self.assertEqual((record["redeliver"], record["last"]["outcome"]), ([], "saved"))
        self.assertEqual(self.listed(run["job_id"])["schedule"]["outcome"], "saved")

    def test_a_target_no_longer_granted_is_not_sent(self):
        sid, run = self.stored_run()
        self.grant({"anna": [OTHER]})
        self.channel.up = True
        self.assertEqual(self.redeliver(), [(sid, run["job_id"], "gave_up")])
        job = self.service.JOBS.get("anna", ROOM, run["job_id"])
        self.assertEqual((job["schedule_run"]["outcome"], job["schedule_run"]["redeliver"]["gave_up"]),
                         ("stored", "out_of_scope"))
        self.assertFalse(job["task_saves"][0]["transferred"])
        self.assertIsNotNone(self.service.FILES.get("anna", ROOM, job["task_saves"][0]["name"]))
        self.assertEqual(self.service.SCHEDULES.get("anna", ROOM, sid)["redeliver"], [])

    def test_a_locked_user_or_a_box_that_cannot_answer(self):
        sid, run = self.stored_run()
        self.channel.up = True
        with patch.object(self.service, "_user_locked", lambda *users: "unavailable"):
            self.assertEqual(self.redeliver(), [(sid, run["job_id"], "retry")])
        with patch.object(self.service, "_schedule_granted",
                          side_effect=drive_probe.ChannelDown("no channel")):
            self.assertEqual(self.redeliver(after=1000), [(sid, run["job_id"], "retry")])
        self.assertEqual(self.channel.sent[1:], [])
        with patch.object(self.service, "_user_locked", lambda *users: "suspended"):
            self.assertEqual(self.redeliver(after=2000), [(sid, run["job_id"], "gave_up")])
        self.assertEqual(self.service.JOBS.get("anna", ROOM, run["job_id"])["schedule_run"][
            "redeliver"], {"stored": run["task_saves"][0]["name"], "target": ROOM,
                           "attempts": 3, "last_error": "source_unavailable",
                           "gave_up": "user_locked"})


class FakeAccounts(FakeLink):
    """The auth service of the web accounts: /auth/link/principal."""

    def __init__(self):
        super().__init__()
        self.principals = {"anna": {"state": "active", "username": "anna", "roles": ["analyst"],
                                    "groups": ["team"], "drives": [TEAM + "/", BOARD + "/"],
                                    "vvs_user": "vvs-17"}}
        self.down = False

    def principal(self, username):
        self.calls.append(("principal", username))
        if self.down:
            raise authlink.LinkError(503, "link_unavailable")
        return dict(self.principals.get(username) or dict(authlink.DELETED_PRINCIPAL,
                                                          username=username))


class ScheduleWebAccountTest(StandaloneHttpCase):
    """A web (local) account's schedule on a paired box: its state, roles and rooms
    asked from the auth service at every run, its scope what its web channel would
    give it now (its rooms, its linked ViVeSecBox user's entitled drives) and never
    wider than the stored one."""

    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        entitled = os.path.join(temp.name, "entitlements.json")
        with open(entitled, "w", encoding="utf-8") as handle:
            json.dump({"vvs-17": [HR + "/"], "vvs-99": [BOARD + "/"]}, handle)
        secret_file = os.path.join(self.dir.name, "secret")
        verifier = identity.Verifier(mode=identity.MODE_OFF, hs256_secret_file=secret_file,
                                     audience="aibox-office", app="office", clock=lambda: NOW)
        self.link = FakeAccounts()
        self.submitted = []
        test = self

        class Tasks:
            def draining(self):
                return False

            def submit(self, job_id, user, drive, args):
                test.submitted.append(job_id)

        class Source:
            def available(self):
                return True

        for target, name, value in (
                (self.service, "INTEGRATION", integration.MODE_VIVESECBOX),
                (self.service, "TWO_CHANNEL", True), (self.service, "IDENTITY", verifier),
                (self.service, "WEB_IDENTITY", identity.web_verifier(verifier, env={},
                                                                     two_channel=True)),
                (self.service, "LINK", self.link),
                (self.service, "ENTITLEMENTS", scope.Entitlements(entitled)),
                (self.service, "SCOPE_BOX_PROBE", False),
                (self.service, "HTTP_SCOPE", self.service.HTTP_SCOPE_PAIRING),
                (self.service, "APP_MODE", self.service.APP_WORKSPACE),
                (self.service, "OFFICE_TASK", office_task.settings({"ADAPTER_OFFICE_AGENT": "on"})),
                (self.service, "SCHEDULES", schedstore.ScheduleStore(os.path.join(temp.name, "s"))),
                (self.service, "SCHEDULE", task_schedule.settings({})),
                (self.service, "JOBS", jobstore.JobStore(os.path.join(temp.name, "jobs"))),
                (self.service, "TASKS", Tasks()),
                (self.service, "_task_source", lambda request, named: Source()),
                (self.service, "STORE_WRITERS", drivestore.parse_writers("role:analyst")),
                (corpus, "LOCAL_PREFIX", LOCAL),
                (self.service.Handler, "_is_mutual_tls", lambda handler: False)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, scope_drives=(TEAM, HR), target=TEAM, **extra):
        request = {"kind": "office_task", "query": QUERY, "items": [TEAM + "/q3", HR + "/x.csv"],
                   "scope_drives": list(scope_drives), "box_user": "vvs-17", "lang": "English"}
        return self.service.SCHEDULES.create("local:anna", TEAM, dict({
            "schedule_id": schedstore.ScheduleStore.new_id(), "state": "active",
            "recurrence": {"freq": "daily", "time": "07:00"}, "created": time.time(),
            "next_due": time.time() + 3600, "request": request, "target": target,
            "title": "t", "output": "report", "format": "docx"}, **extra))

    def launch(self, record):
        return self.service._schedule_launch(record, time.time() + 600, False)

    def test_a_web_account_may_schedule_with_the_link(self):
        local = identity.Identity("local:anna", identity.SOURCE_TOKEN, local=True)
        self.assertTrue(self.service._schedule_caller_ok(local))
        self.assertTrue(self.service._schedule_caller_ok(
            identity.Identity("vvs-17", identity.SOURCE_HEADER)))
        headers = {"VVS-Drive": b64(TEAM + "/"), "VVS-User": "anna", "X-Forwarded-Host": "box:9443",
                   "VVS-Identity": identity.sign_hs256({
                       "sub": "anna", "aud": "aibox-office", "app": "office", "iat": NOW,
                       "exp": NOW + 300, "roles": ["analyst"], "drives": [TEAM + "/"]}, SECRET),
                   "Content-Type": "application/json"}
        status, raw, _ = self.request("POST", "/api/v1/ui/task/schedule/list", b"{}", headers)
        body = json.loads(raw)
        self.assertEqual((status, body["supported"], body["reason"]), (200, True, None))
        with patch.object(self.service.LINK, "enabled", False):
            self.assertFalse(self.service._schedule_caller_ok(local))
            status, raw, _ = self.request("POST", "/api/v1/ui/task/schedule/list", b"{}", headers)
            self.assertEqual(json.loads(raw)["reason"], "web_account")
        with patch.object(self.service, "TWO_CHANNEL", False), \
                patch.object(self.service, "INTEGRATION", integration.MODE_STANDALONE):
            self.assertFalse(self.service._schedule_caller_ok(local))

    def test_the_run_has_the_accounts_rights_now_and_only_narrows(self):
        self.link.principals["anna"]["drives"].append(LOCAL + "/more/")
        record = self.record()
        kind, job_id = self.launch(record)
        self.assertEqual((kind, self.submitted), (task_schedule.LAUNCHED, [job_id]))
        self.assertIn(("principal", "anna"), self.link.calls)
        request = self.service.JOBS.get("local:anna", TEAM, job_id)["request"]
        self.assertEqual((request["scope_drives"], request["box_user"], request["schedule_target"]),
                         ([TEAM, HR], "vvs-17", TEAM))
        self.assertEqual(self.service._schedule_granted(record, self.link.principal("anna")),
                         {TEAM, LOCAL + "/more", HR})
        self.assertTrue(self.service._schedule_may_write(record))

    def test_a_lost_room_or_link_pauses(self):
        self.link.principals["anna"]["drives"] = [LOCAL + "/other/"]
        self.assertEqual(self.launch(self.record()),
                         (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE))
        # linked to another ViVeSecBox user now: the first one's drive is not granted
        self.link.principals["anna"].update(drives=[TEAM + "/"], vvs_user="vvs-99")
        self.assertEqual(self.launch(self.record()),
                         (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE))
        self.link.principals["anna"]["vvs_user"] = None
        self.assertEqual(self.launch(self.record()),
                         (task_schedule.PAUSE, task_schedule.OUT_OF_SCOPE))
        self.assertEqual(self.submitted, [])

    def test_a_locked_or_deleted_account_pauses_and_an_unanswered_one_waits(self):
        record = self.record()
        for state in ("suspended", "revoked"):
            self.link.principals["anna"] = dict(authlink.DELETED_PRINCIPAL, state=state)
            self.assertEqual(self.launch(record), (task_schedule.PAUSE, task_schedule.USER_LOCKED))
            self.assertFalse(self.service._schedule_may_write(record))
        del self.link.principals["anna"]
        self.assertEqual(self.launch(record), (task_schedule.PAUSE, task_schedule.USER_LOCKED))
        self.link.down = True
        self.assertEqual(self.launch(record), (task_schedule.RETRY, "lifecycle_unavailable"))
        self.assertFalse(self.service._schedule_may_write(record))
        self.assertEqual(self.service._schedule_granted(record, None), set())
        self.assertEqual(self.submitted, [])

    def test_locking_the_linked_vivesecbox_user_pauses(self):
        self.service.LIFECYCLE.apply("suspended", "vvs-17")
        self.assertEqual(self.launch(self.record()),
                         (task_schedule.PAUSE, task_schedule.USER_LOCKED))

    def test_a_stored_result_goes_to_the_drive_of_the_current_link(self):
        record = self.record(target=HR)
        job_id = "f" * 32
        self.service.JOBS.create(job_id, "local:anna", TEAM, {"box_user": "vvs-17"})
        stored = self.service.FILES.save("local:anna", TEAM, "r.docx", b"x")
        item = {"job_id": job_id, "stored": stored, "target": HR, "attempts": 1}
        channel = FlakyChannel()
        channel.up = True
        with patch.object(self.service, "WSFS", channel):
            self.link.principals["anna"]["vvs_user"] = None
            self.assertEqual(self.service._schedule_redeliver(record, item),
                             (task_schedule.GAVE_UP, task_schedule.OUT_OF_SCOPE))
            self.link.principals["anna"]["vvs_user"] = "vvs-17"
            self.assertEqual(self.service._schedule_redeliver(record, item),
                             (task_schedule.SAVED, HR + "/ViveSec/2026-12/r.docx"))
        self.assertEqual(channel.sent, [("vvs-17", HR, "r.docx")])


if __name__ == "__main__":
    unittest.main()
