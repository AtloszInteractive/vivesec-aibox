"""F2: the administrator's endpoints of the calendar of working days over HTTP. The
file store and the schedule store are temporary; nothing here says anything about
the real decree data beyond what workcalendar_test.py checks."""
import datetime
import os
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

import integration
import recurrence
import schedstore
import task_schedule
import workcalendar
from store_http_test import StandaloneHttpCase

READ = "/api/v1/ui/admin/workcalendar"
SAVE = "/api/v1/ui/admin/workcalendar/save"
FINANCE = "/storage/drives/finance"


class WorkCalendarHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.cal_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.cal_dir.cleanup)
        self.path = os.path.join(self.cal_dir.name, "work_calendar.json")
        self.addCleanup(workcalendar.reload, workcalendar.AdminStore(None))
        for name, value in (("WORK_CALENDAR", workcalendar.AdminStore(self.path)),
                            ("SCHEDULES", schedstore.ScheduleStore(
                                os.path.join(self.cal_dir.name, "s")))):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_only_administrators_read_and_save(self):
        for method, path, body in (("GET", READ, None), ("POST", READ, {}),
                                   ("POST", SAVE, {"years": {}})):
            status, answer = self.call(method, path, body, roles=("analyst",))
            self.assertEqual((status, answer.get("error")), (403, "forbidden"), path)
            with patch.object(self.service, "INTEGRATION", integration.MODE_VIVESECBOX):
                self.assertEqual(self.call(method, path, body)[0], 404, path)
        self.assertFalse(os.path.exists(self.path))

    def test_it_tells_what_the_kit_knows_of_each_year(self):
        for method in ("GET", "POST"):
            status, body = self.call(method, READ, {} if method == "POST" else None)
            self.assertEqual(status, 200, body)
            years = {entry["year"]: entry for entry in body["years"]}
            self.assertEqual((years[2026]["status"], years[2027]["status"]),
                             ("verified", "unverified"))
            self.assertIn("10/2025. (IV. 30.) NGM", years[2026]["source"])
            self.assertEqual(body["admin"], {"years": {}})
            self.assertTrue(body["configured"])
            kinds = {d["date"]: d["kind"] for d in years[2026]["rest_days"]}
            self.assertEqual(kinds["2026-01-02"], "moved_rest_day")
            self.assertEqual(kinds["2026-12-24"], "christmas_eve")

    def test_a_saved_calendar_is_used_at_once_and_survives_a_restart(self):
        days = {"holidays": ["2028-05-02"], "workdays": ["2028-05-06"]}
        status, body = self.call("POST", SAVE, {"years": {"2028": days}})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["admin"], {"years": {"2028": days}})
        self.assertEqual(body["updated_by"], "anna")
        rule = recurrence.parse({"freq": "once", "time": "07:00", "date": "2028-05-02",
                                 "holiday": "next"})
        utc = recurrence.box_zone({"TZ": "UTC"})[0]
        after = datetime.datetime(2028, 4, 1, tzinfo=utc).timestamp()
        moved = recurrence.preview(rule, after, utc, n=1)
        self.assertEqual((moved[0]["date"], moved[0]["moved_from"]), ("2028-05-03", "2028-05-02"))
        # what a restart reads back
        again = workcalendar.Calendar(workcalendar.load_builtin(),
                                      workcalendar.AdminStore(self.path).read()[0])
        self.assertEqual(again.kind(datetime.date(2028, 5, 6)), (True, "admin_workday"))
        # an empty list removes the administrator's days
        self.assertEqual(self.call("POST", SAVE, {"years": {}})[1]["admin"], {"years": {}})

    def test_invalid_data_is_refused_whole(self):
        self.call("POST", SAVE, {"years": {"2028": {"holidays": ["2028-05-02"]}}})
        with open(self.path, encoding="utf-8") as handle:
            before = handle.read()
        for bad in ({"years": {"2028": {"holidays": ["2028-02-30"]}}},
                    {"years": {"2028": {"holidays": ["2028-05-02"], "workdays": ["2028-05-02"]}}},
                    {"years": {"20x8": {}}}, {"holidays": []}):
            status, body = self.call("POST", SAVE, bad)
            self.assertEqual((status, body["error"]), (400, "invalid_workcalendar"), bad)
            self.assertIn("field", body)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_without_a_place_to_keep_it_nothing_is_saved(self):
        with patch.object(self.service, "WORK_CALENDAR", workcalendar.AdminStore(None)):
            self.assertFalse(self.call("GET", READ)[1]["configured"])
            status, body = self.call("POST", SAVE, {"years": {}})
            self.assertEqual((status, body["error"]), (409, "workcalendar_not_configured"))

    def test_a_waiting_schedule_takes_its_next_deadline_again(self):
        rule = recurrence.parse({"freq": "daily", "time": "07:00", "holiday": "next"})
        now, zone = time.time(), self.service.BOX_TZ
        due = recurrence.next_due(rule, now, zone, cal=workcalendar.current())
        day = recurrence.local_date(due, zone)
        record = {"schedule_id": uuid.uuid4().hex, "state": task_schedule.STATE_ACTIVE,
                  "recurrence": rule, "next_due": due, "created": now}
        self.service.SCHEDULES.create("anna", FINANCE, record)
        plain = dict(record, schedule_id=uuid.uuid4().hex,
                     recurrence={"freq": "daily", "time": "07:00"})
        self.service.SCHEDULES.create("anna", FINANCE, plain)
        status, body = self.call("POST", SAVE, {"years": {str(day.year): {
            "holidays": [day.isoformat()]}}})
        self.assertEqual((status, body["schedules_moved"]), (200, 1), body)
        moved = self.service.SCHEDULES.get("anna", FINANCE, record["schedule_id"])
        self.assertGreater(moved["next_due"], due)
        self.assertGreater(recurrence.local_date(moved["next_due"], zone), day)
        # a rule that does not use the calendar keeps its deadline
        kept = self.service.SCHEDULES.get("anna", FINANCE, plain["schedule_id"])
        self.assertEqual(kept["next_due"], due)


if __name__ == "__main__":
    unittest.main()
