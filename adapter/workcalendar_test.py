"""F2: the Hungarian calendar of working days (workcalendar.py): the computed holidays,
the kit's data of the moved days, and the administrator's days with their fall-backs."""
import datetime
import json
import os
import tempfile
import unittest

import workcalendar

D = datetime.date


class ComputedDaysTest(unittest.TestCase):
    def test_easter(self):
        self.assertEqual([workcalendar.easter(y) for y in (2024, 2025, 2026, 2027, 2029)],
                         [D(2024, 3, 31), D(2025, 4, 20), D(2026, 4, 5), D(2027, 3, 28),
                          D(2029, 4, 1)])

    def test_the_statutory_holidays_of_a_year(self):
        days = workcalendar.statutory(2026)
        self.assertEqual(sorted(days), [
            D(2026, 1, 1), D(2026, 3, 15), D(2026, 4, 3), D(2026, 4, 6), D(2026, 5, 1),
            D(2026, 5, 25), D(2026, 8, 20), D(2026, 10, 23), D(2026, 11, 1), D(2026, 12, 24),
            D(2026, 12, 25), D(2026, 12, 26)])
        self.assertEqual((days[D(2026, 4, 3)], days[D(2026, 4, 6)], days[D(2026, 5, 25)]),
                         ("good_friday", "easter_monday", "whit_monday"))
        # 24 December is a holiday from 2026 on, not before
        self.assertNotIn(D(2025, 12, 24), workcalendar.statutory(2025))
        self.assertIn(D(2027, 12, 24), workcalendar.statutory(2027))

    def test_a_date_is_read_strictly(self):
        self.assertEqual(workcalendar.parse_date("2027-02-28"), D(2027, 2, 28))
        for bad in ("2027-02-29", "20270228", "2027-2-8", "1999-01-01", "2101-01-01", None, 5):
            self.assertIsNone(workcalendar.parse_date(bad), bad)


class KitDataTest(unittest.TestCase):
    cal = workcalendar.Calendar(workcalendar.load_builtin())

    def test_2026_has_the_decrees_moved_days(self):
        self.assertEqual(self.cal.year_status(2026), "verified")
        # rest days: Friday 2 January and 21 August; Saturdays 10 January and 8 August work
        self.assertEqual(self.cal.kind(D(2026, 1, 2)), (False, "moved_rest_day"))
        self.assertEqual(self.cal.kind(D(2026, 8, 21)), (False, "moved_rest_day"))
        self.assertEqual(self.cal.kind(D(2026, 1, 10)), (True, "moved_workday"))
        self.assertEqual(self.cal.kind(D(2026, 8, 8)), (True, "moved_workday"))
        # the decree's December pair is repealed: 12 December stays free, 24 December is
        # a statutory holiday
        self.assertEqual(self.cal.kind(D(2026, 12, 12)), (False, "weekend"))
        self.assertEqual(self.cal.kind(D(2026, 12, 24)), (False, "christmas_eve"))
        view = self.cal.year_view(2026)
        self.assertEqual([d["date"] for d in view["working_weekend_days"]],
                         ["2026-01-10", "2026-08-08"])
        self.assertIn("10/2025. (IV. 30.) NGM", view["source"])

    def test_2027_is_marked_unverified_and_nothing_is_invented(self):
        self.assertEqual(self.cal.year_status(2027), "unverified")
        view = self.cal.year_view(2027)
        self.assertEqual(view["working_weekend_days"], [])
        self.assertTrue(view["note"])
        # 50/10: the notes and the decree's span come in the four UI languages
        self.assertEqual(set(view["note"]), {"en", "hu", "da", "de"})
        self.assertTrue(all(view["note"].values()))
        self.assertEqual(self.cal.year_view(2026)["in_force"], "2026-11-14..2026-12-31")
        self.assertNotIn("in force", self.cal.year_view(2026)["source"])
        self.assertEqual(self.cal.kind(D(2027, 12, 24)), (False, "christmas_eve"))
        self.assertEqual(self.cal.kind(D(2027, 3, 26)), (False, "good_friday"))
        # a year without data has the computed days only
        self.assertEqual(self.cal.year_status(2030), "computed")
        self.assertEqual(self.cal.kind(D(2030, 1, 1)), (False, "new_year"))
        self.assertEqual(self.cal.kind(D(2030, 1, 2)), (True, "workday"))

    def test_an_unreadable_kit_file_leaves_the_computed_days(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "kit.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            self.assertEqual(workcalendar.load_builtin(path), {})
            self.assertEqual(workcalendar.load_builtin(os.path.join(folder, "none.json")), {})
            cal = workcalendar.Calendar(workcalendar.load_builtin(path))
            self.assertEqual(cal.kind(D(2026, 5, 1)), (False, "labour_day"))


class AdminDataTest(unittest.TestCase):
    def test_the_administrators_days_win(self):
        admin = {"years": {"2027": {"holidays": ["2027-06-15"],
                                    "workdays": ["2027-08-20", "2027-01-02"]}}}
        cal = workcalendar.Calendar(workcalendar.load_builtin(), workcalendar.validate_admin(admin))
        self.assertEqual(cal.kind(D(2027, 6, 15)), (False, "admin_holiday"))
        # a statutory holiday and a Saturday made working days
        self.assertEqual(cal.kind(D(2027, 8, 20)), (True, "admin_workday"))
        self.assertEqual(cal.kind(D(2027, 1, 2)), (True, "admin_workday"))
        self.assertEqual(cal.year_view(2027)["admin"]["holidays"], ["2027-06-15"])
        self.assertIn(2027, cal.years(D(2026, 12, 12)))

    def test_saving_refuses_what_is_not_valid(self):
        for bad, field in (
                (None, "years"), ({"years": []}, "years"),
                ({"years": {"abcd": {}}}, "years"),
                ({"years": {"1900": {}}}, "years"),
                ({"years": {"2027": []}}, "years.2027"),
                ({"years": {"2027": {"holidays": "2027-06-15"}}}, "years.2027.holidays"),
                ({"years": {"2027": {"holidays": ["2027-02-30"]}}}, "years.2027.holidays"),
                ({"years": {"2027": {"holidays": ["2028-01-03"]}}}, "years.2027.holidays"),
                ({"years": {"2027": {"holidays": ["2027-06-15"], "workdays": ["2027-06-15"]}}},
                 "years.2027")):
            with self.assertRaises(workcalendar.AdminDataError) as caught:
                workcalendar.validate_admin(bad)
            self.assertEqual(caught.exception.field, field, bad)
        self.assertEqual(workcalendar.validate_admin(
            {"years": {"2027": {"holidays": ["2027-06-15", "2027-06-15"]}, "2028": {}}}),
            {"years": {"2027": {"holidays": ["2027-06-15"], "workdays": []}}})

    def test_reading_keeps_what_is_valid_and_drops_the_rest(self):
        data = workcalendar.decode_admin({"years": {
            "2027": {"holidays": ["2027-06-15", "nonsense", "2028-01-01", "2027-07-01"],
                     "workdays": ["2027-07-01", "2027-09-04"]},
            "xx": {"holidays": ["2027-01-01"]}, "2028": "bad"}})
        # 2027-07-01 is in both lists: neither counts
        self.assertEqual(data, {"years": {"2027": {"holidays": ["2027-06-15"],
                                                   "workdays": ["2027-09-04"]}}})
        self.assertEqual(workcalendar.decode_admin("garbage"), {"years": {}})


class AdminStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "work_calendar.json")

    def test_the_file_is_written_and_read_back(self):
        store = workcalendar.AdminStore(self.path)
        self.assertEqual(store.read(), ({"years": {}}, {}))
        data = workcalendar.validate_admin({"years": {"2028": {"holidays": ["2028-05-02"]}}})
        store.write(data, "admin", 1700000000.0)
        read, meta = store.read()
        self.assertEqual(read, data)
        self.assertEqual(meta, {"updated": 1700000000.0, "updated_by": "admin"})
        self.assertEqual([n for n in os.listdir(self.dir.name) if n.endswith(".tmp")], [])
        cal = workcalendar.reload(store)
        self.addCleanup(workcalendar.reload, workcalendar.AdminStore(None))
        self.assertIs(workcalendar.current(), cal)
        self.assertEqual(cal.kind(D(2028, 5, 2)), (False, "admin_holiday"))

    def test_a_broken_file_falls_back_to_the_kit_alone(self):
        store = workcalendar.AdminStore(self.path)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{broken")
        self.assertEqual(store.read(), ({"years": {}}, {}))
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"years": {"2027": {"holidays": ["2027-06-15", "x"]}}}, handle)
        self.assertEqual(store.read()[0], {"years": {"2027": {"holidays": ["2027-06-15"],
                                                              "workdays": []}}})

    def test_where_the_file_lives(self):
        self.assertEqual(workcalendar.AdminStore.from_env({}).path, None)
        self.assertEqual(workcalendar.AdminStore.from_env(
            {"ADAPTER_JOBS_DIR": "/data/jobs/"}).path,
            os.path.join("/data", "work_calendar.json"))
        self.assertFalse(workcalendar.AdminStore.from_env(
            {"ADAPTER_JOBS_DIR": "/data/jobs", "ADAPTER_WORK_CALENDAR_FILE": "off"}).enabled())
        self.assertEqual(workcalendar.AdminStore.from_env(
            {"ADAPTER_WORK_CALENDAR_FILE": "/x/cal.json"}).path, "/x/cal.json")


if __name__ == "__main__":
    unittest.main()
