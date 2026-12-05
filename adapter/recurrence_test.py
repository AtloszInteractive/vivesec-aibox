"""F2: the deadlines of a schedule (recurrence.py), with a zone and DST."""
import datetime
import unittest
import zoneinfo

import recurrence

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


if __name__ == "__main__":
    unittest.main()
