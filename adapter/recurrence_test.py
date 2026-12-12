"""F2: the deadlines of a schedule (recurrence.py), with a zone and DST."""
import datetime
import unittest
import zoneinfo

import recurrence
import workcalendar
BUDAPEST = zoneinfo.ZoneInfo("Europe/Budapest")


def ts(text, tz=BUDAPEST):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=tz).timestamp()


def local(moment, tz=BUDAPEST):
    return recurrence.local_text(moment, tz)


class ParseTest(unittest.TestCase):
    def test_a_rule_is_checked_and_normalised(self):
        self.assertEqual(recurrence.parse({"freq": "Weekly", "time": "7:05", "days": [4, 0, 0]}),
                         {"freq": "weekly", "time": "07:05", "days": [0, 4]})
        self.assertEqual(recurrence.parse({"freq": "monthly", "time": "08:00", "day": "last"}),
                         {"freq": "monthly", "time": "08:00", "day": "last"})
        for bad, code in (({"freq": "hourly", "time": "08:00"}, "freq"),
                          ({"freq": "daily", "time": "08:03"}, "time"),
                          ({"freq": "daily", "time": "24:00"}, "time"),
                          ({"freq": "weekly", "time": "08:00", "days": []}, "days"),
                          ({"freq": "weekly", "time": "08:00", "days": [7]}, "days"),
                          ({"freq": "monthly", "time": "08:00", "day": 0}, "day"),
                          ({"freq": "monthly", "time": "08:00", "day": True}, "day")):
            with self.assertRaises(recurrence.RuleError) as caught:
                recurrence.parse(bad)
            self.assertEqual(caught.exception.code, code, bad)


class NextDueTest(unittest.TestCase):
    def due(self, rule, after):
        return local(recurrence.next_due(recurrence.parse(rule), ts(after), BUDAPEST))

    def test_daily_and_weekdays_only(self):
        rule = {"freq": "daily", "time": "07:00"}
        self.assertEqual(self.due(rule, "2026-12-04 06:59"), "2026-12-04 07:00")
        self.assertEqual(self.due(rule, "2026-12-04 07:00"), "2026-12-05 07:00")
        # Friday 07:00 is past: the next weekday is Monday
        self.assertEqual(self.due(dict(rule, weekdays_only=True), "2026-12-04 07:00"),
                         "2026-12-07 07:00")

    def test_weekly_days(self):
        rule = {"freq": "weekly", "time": "08:00", "days": [0, 3]}
        self.assertEqual(self.due(rule, "2026-12-07 08:00"), "2026-12-10 08:00")
        self.assertEqual(self.due(rule, "2026-12-10 09:00"), "2026-12-14 08:00")

    def test_month_end(self):
        day31 = {"freq": "monthly", "time": "06:00", "day": 31}
        self.assertEqual(self.due(day31, "2026-02-01 00:00"), "2026-02-28 06:00")
        self.assertEqual(self.due(day31, "2028-02-01 00:00"), "2028-02-29 06:00")
        self.assertEqual(self.due(day31, "2026-04-30 06:00"), "2026-05-31 06:00")
        last = {"freq": "monthly", "time": "06:00", "day": "last"}
        self.assertEqual(self.due(last, "2026-04-01 00:00"), "2026-04-30 06:00")
        self.assertEqual(self.due({"freq": "monthly", "time": "06:00", "day": 15},
                                  "2026-12-15 06:00"), "2027-01-15 06:00")

    def test_the_spring_gap_takes_the_next_valid_minute(self):
        rule = recurrence.parse({"freq": "daily", "time": "02:30"})
        due = recurrence.next_due(rule, ts("2026-03-29 00:00"), BUDAPEST)
        self.assertEqual(local(due), "2026-03-29 03:00")
        self.assertEqual(datetime.datetime.fromtimestamp(due, datetime.timezone.utc).hour, 1)
        self.assertEqual(local(recurrence.next_due(rule, due, BUDAPEST)), "2026-03-30 02:30")

    def test_a_time_twice_in_autumn_is_the_first(self):
        rule = recurrence.parse({"freq": "daily", "time": "02:30"})
        due = recurrence.next_due(rule, ts("2026-10-25 00:00"), BUDAPEST)
        # 02:30 CEST (+02:00) = 00:30 UTC, not the second 02:30 (+01:00)
        self.assertEqual(datetime.datetime.fromtimestamp(due, datetime.timezone.utc)
                         .strftime("%H:%M"), "00:30")
        self.assertEqual(local(recurrence.next_due(rule, due, BUDAPEST)), "2026-10-26 02:30")

    def test_without_a_zone_it_is_utc(self):
        tz, name = recurrence.box_zone({})
        self.assertEqual((tz, name), (datetime.timezone.utc, "UTC"))
        self.assertEqual(recurrence.box_zone({"TZ": "Nowhere/Never"})[1], "UTC")
        self.assertEqual(recurrence.box_zone({"TZ": "Europe/Budapest"})[1], "Europe/Budapest")
        rule = recurrence.parse({"freq": "daily", "time": "07:00"})
        due = recurrence.next_due(rule, ts("2026-12-04 06:00", tz), tz)
        self.assertEqual(local(due, tz), "2026-12-04 07:00")

    def test_due_between_lists_the_missed_deadlines(self):
        rule = recurrence.parse({"freq": "daily", "time": "07:00"})
        first = ts("2026-12-01 07:00")
        self.assertEqual([local(d) for d in recurrence.due_between(
            rule, first, ts("2026-12-03 08:00"), BUDAPEST)],
            ["2026-12-01 07:00", "2026-12-02 07:00", "2026-12-03 07:00"])


CAL = workcalendar.Calendar(workcalendar.load_builtin())


def dates(rule, after, n=5, cal=CAL, runs=0):
    """The local `date` of the next runs, with `(from original)` where one moved."""
    return [p["local"][:10] + ("<%s" % p["moved_from"][5:] if p["moved_from"] else "")
            for p in recurrence.preview(recurrence.parse(rule), ts(after), BUDAPEST, n=n,
                                        runs=runs, cal=cal)]


class StoredRulesTest(unittest.TestCase):
    def test_a_rule_stored_before_the_new_fields_loads_and_runs_unchanged(self):
        stored = [{"freq": "daily", "time": "07:00", "weekdays_only": True},
                  {"freq": "weekly", "time": "08:00", "days": [0, 3]},
                  {"freq": "monthly", "time": "06:00", "day": 31},
                  {"freq": "monthly", "time": "06:00", "day": "last"}]
        for rule in stored:
            # parsing it again changes nothing, and it never gets the new keys
            self.assertEqual(recurrence.parse(rule), rule)
        # the days of 2026-12 (a holiday on the 24th..26th included: `holiday` is none)
        self.assertEqual(dates(stored[0], "2026-12-23 08:00", 4, cal=None),
                         ["2026-12-24", "2026-12-25", "2026-12-28", "2026-12-29"])
        self.assertEqual(dates(stored[1], "2026-12-07 08:00", 3),
                         ["2026-12-10", "2026-12-14", "2026-12-17"])
        self.assertEqual(dates(stored[2], "2027-01-01 00:00", 3),
                         ["2027-01-31", "2027-02-28", "2027-03-31"])
        self.assertEqual(dates(stored[3], "2028-01-31 07:00", 2), ["2028-02-29", "2028-03-31"])
        # the old call signature still works
        self.assertEqual(local(recurrence.next_due(stored[2], ts("2027-02-01 00:00"), BUDAPEST)),
                         "2027-02-28 06:00")


class ParseNewRulesTest(unittest.TestCase):
    def test_every_frequency_is_checked_and_normalised(self):
        ok = {"freq": "once", "time": "9:30", "date": "2027-02-03"}
        self.assertEqual(recurrence.parse(ok), {"freq": "once", "time": "09:30",
                                                "date": "2027-02-03"})
        self.assertEqual(recurrence.parse(
            {"freq": "monthly", "time": "07:00", "nth": 1, "weekday": 0, "day": None}),
            {"freq": "monthly", "time": "07:00", "nth": 1, "weekday": 0})
        self.assertEqual(recurrence.parse({"freq": "monthly", "time": "07:00", "workday": "last"}),
                         {"freq": "monthly", "time": "07:00", "workday": "last"})
        self.assertEqual(recurrence.parse({"freq": "quarterly", "time": "07:00", "month": 3,
                                           "day": "last", "holiday": "NEXT"}),
                         {"freq": "quarterly", "time": "07:00", "month": 3, "day": "last",
                          "holiday": "next"})
        self.assertEqual(recurrence.parse({"freq": "yearly", "time": "07:00", "month": 12,
                                           "day": 24, "holiday": "none",
                                           "end": {"type": "never"}}),
                         {"freq": "yearly", "time": "07:00", "month": 12, "day": 24})
        self.assertEqual(recurrence.parse(
            {"freq": "custom", "time": "07:00", "every": 2, "unit": "Week",
             "start": "2026-12-14", "end": {"type": "count", "count": 6}}),
            {"freq": "custom", "time": "07:00", "every": 2, "unit": "week",
             "start": "2026-12-14", "end": {"type": "count", "count": 6}})
        self.assertEqual(recurrence.parse({"freq": "dates", "time": "07:00",
                                           "dates": ["2027-03-01", "2027-02-01", "2027-03-01"],
                                           "end": {"type": "until", "date": "2027-02-15"}}),
                         {"freq": "dates", "time": "07:00", "dates": ["2027-02-01", "2027-03-01"],
                          "end": {"type": "until", "date": "2027-02-15"}})

    def test_what_is_refused(self):
        base = {"time": "07:00"}
        for bad, code in (
                (dict(base, freq="once"), "date"),
                (dict(base, freq="once", date="2027-02-30"), "date"),
                (dict(base, freq="once", date="20270203"), "date"),
                (dict(base, freq="monthly", day=1, workday="first"), "day"),
                (dict(base, freq="monthly", nth=1), "weekday"),
                (dict(base, freq="monthly", nth=5, weekday=0), "nth"),
                (dict(base, freq="monthly", workday="middle"), "workday"),
                (dict(base, freq="monthly"), "day"),
                (dict(base, freq="quarterly", month=4, day=1), "month"),
                (dict(base, freq="quarterly", day=1), "month"),
                (dict(base, freq="quarterly", day_of_quarter=93), "day_of_quarter"),
                (dict(base, freq="quarterly", month=1, day=1, workday="last"), "day"),
                (dict(base, freq="yearly", month=13, day=1), "month"),
                (dict(base, freq="yearly", month=2), "day"),
                (dict(base, freq="custom", every=0, unit="day", start="2027-01-01"), "every"),
                (dict(base, freq="custom", every=25, unit="month", start="2027-01-01"), "every"),
                (dict(base, freq="custom", every=1, unit="year", start="2027-01-01"), "unit"),
                (dict(base, freq="custom", every=1, unit="day"), "start"),
                (dict(base, freq="dates", dates=[]), "dates"),
                (dict(base, freq="dates", dates=["2027-01-01", "tomorrow"]), "dates"),
                (dict(base, freq="daily", holiday="sometimes"), "holiday"),
                (dict(base, freq="daily", end="never"), "end"),
                (dict(base, freq="daily", end={"type": "count", "count": 0}), "end"),
                (dict(base, freq="daily", end={"type": "count", "count": True}), "end"),
                (dict(base, freq="daily", end={"type": "until", "date": "soon"}), "end"),
                (dict(base, freq="daily", end={"type": "forever"}), "end")):
            with self.assertRaises(recurrence.RuleError) as caught:
                recurrence.parse(bad)
            self.assertEqual(caught.exception.code, code, bad)


class QuarterlyTest(unittest.TestCase):
    def test_the_last_working_day_of_each_quarter_at_seven(self):
        # the acceptance rule: "quarterly, on the last working day of the quarter, 07:00"
        rule = {"freq": "quarterly", "time": "07:00", "workday": "last"}
        self.assertEqual(dates(rule, "2026-12-12 09:00", 4),
                         ["2026-12-31", "2027-03-31", "2027-06-30", "2027-09-30"])
        # a quarter that ends on a weekend: the Friday before (2028-09-30 is a Saturday;
        # 2029-03-31 a Saturday after Good Friday, so Thursday the 29th)
        self.assertEqual(dates(rule, "2028-07-01 00:00", 4),
                         ["2028-09-29", "2028-12-29", "2029-03-29", "2029-06-29"])

    def test_a_holiday_moves_the_run_of_the_next_four_quarters(self):
        # "on the last day of the quarter" with `holiday`: a rest day moves back to the
        # working day before it, and the preview names the day that was asked
        rule = {"freq": "quarterly", "time": "07:00", "day_of_quarter": "last",
                "holiday": "previous"}
        self.assertEqual(dates(rule, "2028-07-01 00:00", 4),
                         ["2028-09-29<09-30", "2028-12-29<12-31", "2029-03-29<03-31",
                          "2029-06-29<06-30"])
        # the administrator marks 2027-03-31 a rest day: the working-day rule gives way
        admin = workcalendar.Calendar(workcalendar.load_builtin(), {"years": {
            "2027": {"holidays": ["2027-03-31"], "workdays": []}}})
        working = {"freq": "quarterly", "time": "07:00", "workday": "last"}
        self.assertEqual(dates(working, "2026-12-12 09:00", 4, cal=admin),
                         ["2026-12-31", "2027-03-30", "2027-06-30", "2027-09-30"])
        plain = dict(rule, holiday="next")
        self.assertEqual(dates(plain, "2026-12-12 09:00", 3, cal=admin),
                         ["2026-12-31", "2027-04-01<03-31", "2027-06-30"])

    def test_the_first_working_day_skips_a_holiday_and_the_decrees_rest_day(self):
        rule = {"freq": "quarterly", "time": "07:00", "workday": "first"}
        # 2027-01-01 is a Friday holiday, then the weekend; 2028-01-01 a Saturday
        self.assertEqual(dates(rule, "2026-12-12 09:00", 5),
                         ["2027-01-04", "2027-04-01", "2027-07-01", "2027-10-01", "2028-01-03"])
        # 2026: 1 January, the rest day of the 2nd, the weekend: Monday the 5th
        self.assertEqual(dates(rule, "2025-12-12 09:00", 2), ["2026-01-05", "2026-04-01"])

    def test_the_nth_day_of_the_quarter_and_a_day_of_its_month(self):
        nth = {"freq": "quarterly", "time": "07:00", "day_of_quarter": 60}
        # day 60 of a leap year's first quarter is 29 February, else 1 March
        self.assertEqual(dates(nth, "2027-01-01 00:00", 2), ["2027-03-01", "2027-05-30"])
        self.assertEqual(dates(nth, "2028-01-01 00:00", 1), ["2028-02-29"])
        self.assertEqual(dates({"freq": "quarterly", "time": "07:00", "day_of_quarter": 92},
                               "2027-01-01 00:00", 2), ["2027-03-31", "2027-06-30"])
        monthday = {"freq": "quarterly", "time": "07:00", "month": 2, "day": 31}
        self.assertEqual(dates(monthday, "2027-01-01 00:00", 4),
                         ["2027-02-28", "2027-05-31", "2027-08-31", "2027-11-30"])
        # the 15th of the quarter's third month, March 2027 (a Monday, a holiday)
        self.assertEqual(dates({"freq": "quarterly", "time": "07:00", "month": 3, "day": 15,
                                "holiday": "previous"}, "2027-01-01 00:00", 2),
                         ["2027-03-12<03-15", "2027-06-15"])


class MonthlyAndYearlyTest(unittest.TestCase):
    def test_the_nth_weekday_of_the_month(self):
        first_monday = {"freq": "monthly", "time": "07:00", "nth": 1, "weekday": 0}
        self.assertEqual(dates(first_monday, "2026-12-12 00:00", 3),
                         ["2027-01-04", "2027-02-01", "2027-03-01"])
        last_friday = {"freq": "monthly", "time": "07:00", "nth": "last", "weekday": 4}
        self.assertEqual(dates(last_friday, "2027-01-01 00:00", 3),
                         ["2027-01-29", "2027-02-26", "2027-03-26"])
        # a month with five Fridays
        self.assertEqual(dates(last_friday, "2027-04-01 00:00", 1), ["2027-04-30"])
        fourth_thursday = {"freq": "monthly", "time": "07:00", "nth": 4, "weekday": 3}
        self.assertEqual(dates(fourth_thursday, "2028-02-01 00:00", 2),
                         ["2028-02-24", "2028-03-23"])

    def test_the_first_and_last_working_day_of_the_month(self):
        first = {"freq": "monthly", "time": "07:00", "workday": "first"}
        # 2026-05-01 is a holiday (Friday), then the weekend; 2026-06-01 a Monday
        self.assertEqual(dates(first, "2026-03-02 08:00", 3),
                         ["2026-04-01", "2026-05-04", "2026-06-01"])
        last = {"freq": "monthly", "time": "07:00", "workday": "last"}
        # 2026-05-31 is a Sunday; February 2028 ends on a Tuesday (the 29th)
        self.assertEqual(dates(last, "2026-05-01 00:00", 2), ["2026-05-29", "2026-06-30"])
        self.assertEqual(dates(last, "2028-02-01 00:00", 1), ["2028-02-29"])
        # the decree's working Saturday counts: 2026-01-10 is a day to work
        self.assertTrue(CAL.is_workday(datetime.date(2026, 1, 10)))

    def test_yearly_clamps_to_the_month_end_and_leaves_leap_years_alone(self):
        leap_day = {"freq": "yearly", "time": "07:00", "month": 2, "day": 29}
        self.assertEqual(dates(leap_day, "2027-01-01 00:00", 3),
                         ["2027-02-28", "2028-02-29", "2029-02-28"])
        self.assertEqual(dates({"freq": "yearly", "time": "07:00", "month": 12, "day": "last"},
                               "2026-12-12 00:00", 2), ["2026-12-31", "2027-12-31"])
        # skipped on a holiday: 24 December 2026 is one, 2027 too, 2028 is a Sunday
        skip = {"freq": "yearly", "time": "07:00", "month": 12, "day": 24, "holiday": "skip"}
        self.assertEqual(dates(skip, "2026-01-01 00:00", 3), [])
        self.assertEqual(dates({"freq": "yearly", "time": "07:00", "month": 12, "day": 24,
                                "holiday": "previous"}, "2026-01-01 00:00", 3),
                         ["2026-12-23<12-24", "2027-12-23<12-24", "2028-12-22<12-24"])


class CustomTest(unittest.TestCase):
    def test_every_n_days_weeks_months_quarters_from_a_start_day(self):
        base = {"freq": "custom", "time": "07:00", "start": "2026-12-14"}
        self.assertEqual(dates(dict(base, every=10, unit="day"), "2026-12-01 00:00", 3),
                         ["2026-12-14", "2026-12-24", "2027-01-03"])
        self.assertEqual(dates(dict(base, every=2, unit="week"), "2026-12-14 07:00", 3),
                         ["2026-12-28", "2027-01-11", "2027-01-25"])
        # the start day of the month is kept, clamped to short months and leap years
        self.assertEqual(dates({"freq": "custom", "time": "07:00", "start": "2027-01-31",
                                "every": 1, "unit": "month"}, "2027-01-01 00:00", 4),
                         ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30"])
        self.assertEqual(dates({"freq": "custom", "time": "07:00", "start": "2027-11-30",
                                "every": 3, "unit": "month"}, "2027-12-01 00:00", 2),
                         ["2028-02-29", "2028-05-30"])
        self.assertEqual(dates(dict(base, every=1, unit="quarter"), "2026-12-15 00:00", 3),
                         ["2027-03-14", "2027-06-14", "2027-09-14"])
        # a run before the start day does not exist
        self.assertEqual(dates(dict(base, every=1, unit="week"), "2026-01-01 00:00", 1),
                         ["2026-12-14"])

    def test_a_list_of_dates_and_a_single_date(self):
        listed = {"freq": "dates", "time": "07:00",
                  "dates": ["2027-03-01", "2026-12-20", "2027-01-15"]}
        self.assertEqual(dates(listed, "2026-12-12 00:00", 5),
                         ["2026-12-20", "2027-01-15", "2027-03-01"])
        self.assertEqual(dates(listed, "2027-01-15 07:00", 5), ["2027-03-01"])
        once = {"freq": "once", "time": "07:00", "date": "2027-02-03"}
        self.assertEqual(dates(once, "2026-12-12 00:00", 3), ["2027-02-03"])
        self.assertEqual(dates(once, "2027-02-03 07:00", 3), [])
        # a date on a rest day follows `holiday` as any other
        self.assertEqual(dates(dict(once, date="2027-03-15", holiday="next"),
                               "2026-12-12 00:00", 3), ["2027-03-16<03-15"])
        self.assertEqual(dates(dict(once, date="2027-03-15", holiday="skip"),
                               "2026-12-12 00:00", 3), [])


class RestDayTest(unittest.TestCase):
    def test_previous_next_and_skip(self):
        monday = {"freq": "weekly", "time": "07:00", "days": [0]}
        # Easter Monday 2026-04-06; Good Friday 2026-04-03 is a holiday as well
        self.assertEqual(dates(monday, "2026-03-30 08:00", 3),
                         ["2026-04-06", "2026-04-13", "2026-04-20"])
        self.assertEqual(dates(dict(monday, holiday="previous"), "2026-03-30 08:00", 3),
                         ["2026-04-02<04-06", "2026-04-13", "2026-04-20"])
        self.assertEqual(dates(dict(monday, holiday="next"), "2026-03-30 08:00", 3),
                         ["2026-04-07<04-06", "2026-04-13", "2026-04-20"])
        self.assertEqual(dates(dict(monday, holiday="skip"), "2026-03-30 08:00", 3),
                         ["2026-04-13", "2026-04-20", "2026-04-27"])

    def test_two_runs_on_one_day_make_one(self):
        daily = {"freq": "daily", "time": "07:00", "holiday": "next"}
        # 24..26 December 2026 and the weekend all land on Monday the 28th
        self.assertEqual(dates(daily, "2026-12-22 08:00", 4),
                         ["2026-12-23", "2026-12-28", "2026-12-29", "2026-12-30"])
        previous = dict(daily, holiday="previous")
        self.assertEqual(dates(previous, "2026-12-22 08:00", 3),
                         ["2026-12-23", "2026-12-28", "2026-12-29"])

    def test_the_decrees_moved_days_count(self):
        # 2026-01-02 is a rest day (worked off on Saturday the 10th): a Saturday run
        # of 3 January goes back past the 2nd and the holiday of the 1st
        saturday = {"freq": "weekly", "time": "07:00", "days": [5], "holiday": "previous"}
        runs = dates(saturday, "2025-12-29 00:00", 3)
        self.assertEqual(runs[0], "2025-12-31<01-03")
        # the working Saturday stays where it is
        self.assertEqual(runs[1], "2026-01-10")
        self.assertEqual(runs[2], "2026-01-16<01-17")

    def test_the_administrator_may_add_rest_days_and_working_days(self):
        admin = workcalendar.Calendar(workcalendar.load_builtin(), {"years": {
            "2027": {"holidays": ["2027-06-15"], "workdays": ["2027-08-20"]}}})
        tuesday = {"freq": "weekly", "time": "07:00", "days": [1], "holiday": "next"}
        self.assertEqual(dates(tuesday, "2027-06-10 00:00", 2, cal=admin),
                         ["2027-06-16<06-15", "2027-06-22"])
        self.assertEqual(dates(tuesday, "2027-06-10 00:00", 2, cal=CAL), ["2027-06-15",
                                                                          "2027-06-22"])
        friday = {"freq": "weekly", "time": "07:00", "days": [4], "holiday": "skip"}
        # 20 August 2027 is a Friday holiday; the administrator made it a working day
        self.assertEqual(dates(friday, "2027-08-10 00:00", 2, cal=CAL), ["2027-08-13",
                                                                         "2027-08-27"])
        self.assertEqual(dates(friday, "2027-08-10 00:00", 2, cal=admin), ["2027-08-13",
                                                                           "2027-08-20"])


class EndTest(unittest.TestCase):
    def test_until_counts_the_day_the_run_takes_place_on(self):
        rule = {"freq": "weekly", "time": "07:00", "days": [0], "holiday": "next",
                "end": {"type": "until", "date": "2026-04-07"}}
        # Easter Monday moves to the 7th, which is the last day
        self.assertEqual(dates(rule, "2026-03-30 08:00", 5), ["2026-04-07<04-06"])
        rule["end"]["date"] = "2026-04-06"
        self.assertEqual(dates(rule, "2026-03-30 08:00", 5), [])
        self.assertEqual(dates({"freq": "daily", "time": "07:00",
                                "end": {"type": "until", "date": "2026-12-09"}},
                               "2026-12-07 08:00", 5), ["2026-12-08", "2026-12-09"])

    def test_count_leaves_the_runs_that_remain(self):
        rule = {"freq": "daily", "time": "07:00", "end": {"type": "count", "count": 3}}
        parsed = recurrence.parse(rule)
        self.assertEqual(len(dates(rule, "2026-12-07 00:00", 5)), 3)
        self.assertEqual(len(dates(rule, "2026-12-07 00:00", 5, runs=2)), 1)
        self.assertEqual(dates(rule, "2026-12-07 00:00", 5, runs=3), [])
        after = ts("2026-12-07 00:00")
        self.assertIsNotNone(recurrence.next_due(parsed, after, BUDAPEST, runs=2))
        self.assertIsNone(recurrence.next_due(parsed, after, BUDAPEST, runs=3))
        # without `runs` the count is not applied (the deadlines that passed)
        self.assertEqual(len(recurrence.due_between(parsed, ts("2026-12-07 07:00"),
                                                    ts("2026-12-12 08:00"), BUDAPEST)), 6)
        self.assertEqual(recurrence.ended_reason(parsed, 3), "count")
        self.assertEqual(recurrence.ended_reason(recurrence.parse(
            dict(rule, end={"type": "until", "date": "2026-12-08"})), 1), "until")
        self.assertEqual(recurrence.ended_reason(recurrence.parse(
            {"freq": "once", "time": "07:00", "date": "2026-12-08"}), 1), "no_more")


class TimeAndCalendarEdgesTest(unittest.TestCase):
    def test_the_time_of_day_survives_the_clock_change(self):
        weekly = {"freq": "custom", "time": "07:00", "every": 1, "unit": "week",
                  "start": "2027-03-22"}
        due = [p["due"] for p in recurrence.preview(recurrence.parse(weekly), ts("2027-03-20 00:00"),
                                                    BUDAPEST, n=2, cal=CAL)]
        self.assertEqual([local(d) for d in due], ["2027-03-22 07:00", "2027-03-29 07:00"])
        # the spring change is on 2027-03-28: the second gap is an hour shorter
        self.assertEqual(due[1] - due[0], 7 * 86400 - 3600)

    def test_a_time_in_the_spring_gap_and_a_doubled_autumn_time(self):
        once = {"freq": "once", "time": "02:30", "date": "2027-03-28"}
        due = recurrence.next_due(recurrence.parse(once), ts("2027-03-27 00:00"), BUDAPEST)
        self.assertEqual(local(due), "2027-03-28 03:00")
        quarterly = {"freq": "quarterly", "time": "02:30", "day_of_quarter": "last",
                     "holiday": "previous"}
        # 2027-10-31 is not a quarter end; 2027-09-30 (Thursday) runs on its own day
        self.assertEqual(dates(quarterly, "2027-09-01 00:00", 1), ["2027-09-30"])
        autumn = {"freq": "once", "time": "02:30", "date": "2027-10-31"}
        due = recurrence.next_due(recurrence.parse(autumn), ts("2027-10-30 00:00"), BUDAPEST)
        self.assertEqual(datetime.datetime.fromtimestamp(due, datetime.timezone.utc)
                         .strftime("%H:%M"), "00:30")

    def test_a_leap_year_and_the_end_of_months(self):
        last = {"freq": "monthly", "time": "07:00", "day": "last"}
        self.assertEqual(dates(last, "2027-12-31 07:00", 3),
                         ["2028-01-31", "2028-02-29", "2028-03-31"])
        self.assertEqual(dates({"freq": "monthly", "time": "07:00", "day": 30},
                               "2028-01-31 07:00", 2), ["2028-02-29", "2028-03-30"])


if __name__ == "__main__":
    unittest.main()
