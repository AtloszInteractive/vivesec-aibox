"""When a scheduled office task must be ready (F2, R-M12).

A schedule names a time of day (HH:MM, in steps of five minutes), a rule that
selects days, what to do when such a day is a rest day, and when the schedule
ends. The time is when the result must be READY; the runner starts earlier.

Rule (JSON; `parse` checks and normalises it, a field a frequency does not use is
dropped, a default is not written, so a rule stored before a field existed is
unchanged):

    {"freq": ..., "time": "HH:MM", <the frequency's fields>,
     "holiday": "none" | "previous" | "next" | "skip",
     "end": {"type": "never"} | {"type": "until", "date": "YYYY-MM-DD"}
          | {"type": "count", "count": N}}

Frequencies (the fields of each are in adapter/README.md, "Schedule rules"):
once, daily, weekly, monthly, quarterly, yearly, custom (every N days, weeks,
months or quarters from a start day) and dates (a list of dates).

Rest days (`holiday`): the Hungarian calendar of working days (workcalendar.py:
weekends, statutory holidays, the decree's moved days, the administrator's days).
`none` runs on the selected day as it is; `previous` / `next` move a run that
falls on a rest day to the nearest working day before / after it; `skip` drops it.
Two runs that land on the same day make one. The selectors "first / last working
day" already name working days, so `holiday` never moves them. With no working
day within SHIFT_MAX days a run stays where it is.

End: a run whose (moved) day is after `until` does not happen; after `count`
runs the schedule stops. The count is kept by the caller (the schedule's `runs`)
and passed as `runs`; None means "do not apply the count".

Times are the box's local time (`TZ`, a zone name such as Europe/Budapest, read
with the stdlib zoneinfo); without a usable zone everything is UTC, and the
caller says so. On the spring change a local time that does not exist (02:30)
becomes the next valid minute (03:00); on the autumn change a time that occurs
twice is the first one.

Stdlib only.
"""
import calendar
import datetime
import heapq
import os

import workcalendar

FREQ_ONCE = "once"
FREQ_DAILY = "daily"
FREQ_WEEKLY = "weekly"
FREQ_MONTHLY = "monthly"
FREQ_QUARTERLY = "quarterly"
FREQ_YEARLY = "yearly"
FREQ_CUSTOM = "custom"
FREQ_DATES = "dates"
FREQS = (FREQ_ONCE, FREQ_DAILY, FREQ_WEEKLY, FREQ_MONTHLY, FREQ_QUARTERLY, FREQ_YEARLY,
         FREQ_CUSTOM, FREQ_DATES)
LAST_DAY = "last"
HOLIDAY_NONE, HOLIDAY_PREVIOUS, HOLIDAY_NEXT, HOLIDAY_SKIP = "none", "previous", "next", "skip"
HOLIDAY_MODES = (HOLIDAY_NONE, HOLIDAY_PREVIOUS, HOLIDAY_NEXT, HOLIDAY_SKIP)
END_NEVER, END_UNTIL, END_COUNT = "never", "until", "count"
UNITS = ("day", "week", "month", "quarter")
# The largest "every N <unit>" per unit: a period of at most 24 months.
UNIT_LIMITS = {"day": 366, "week": 104, "month": 24, "quarter": 8}
WORKDAY_FIRST, WORKDAY_LAST = "first", "last"
STEP_MINUTES = 5
MAX_COUNT = 1000
MAX_DATES = 366
# How far ahead a deadline is searched for: five years, so that a preview of five yearly
# runs reaches them even when some are skipped (the longest period is 24 months).
MAX_DAYS = 2000
# How far a run on a rest day moves to a working day at most.
SHIFT_MAX = 10
_UTC = datetime.timezone.utc


class RuleError(ValueError):
    """A recurrence the box does not accept; `code` names the field."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def box_zone(env=None):
    """(tzinfo, name) of the box: the `TZ` zone, else UTC. A value zoneinfo does not
    know (or a POSIX rule string) is UTC too: the caller shows the zone it got."""
    env = os.environ if env is None else env
    name = str(env.get("TZ") or "").strip().lstrip(":")
    if name:
        try:
            import zoneinfo
            return zoneinfo.ZoneInfo(name), name
        except Exception:  # noqa: BLE001 -- unknown zone, no tzdata: UTC
            pass
    return _UTC, "UTC"


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _int(raw, code, low, high, message):
    if not _is_int(raw) or not low <= raw <= high:
        raise RuleError(code, message)
    return raw


def _day(raw, code="day"):
    if raw == LAST_DAY:
        return LAST_DAY
    return _int(raw, code, 1, 31, "%s must be 1..31 or \"last\"" % code)


def _date(raw, code):
    date = workcalendar.parse_date(raw)
    if date is None:
        raise RuleError(code, "%s must be a date YYYY-MM-DD" % code)
    return date


def _only_one(raw, groups, code, message):
    """The one group of fields the rule uses; RuleError when none or several."""
    used = [name for name, keys in groups if any(raw.get(key) is not None for key in keys)]
    if len(used) != 1:
        raise RuleError(code, message)
    return used[0]


def _workday(raw):
    if raw not in (WORKDAY_FIRST, WORKDAY_LAST):
        raise RuleError("workday", "workday must be \"first\" or \"last\"")
    return raw


def _parse_end(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise RuleError("end", "end must be an object")
    kind = str(raw.get("type") or END_NEVER).strip().lower()
    if kind == END_NEVER:
        return None
    if kind == END_UNTIL:
        return {"type": END_UNTIL, "date": _date(raw.get("date"), "end").isoformat()}
    if kind == END_COUNT:
        return {"type": END_COUNT, "count": _int(
            raw.get("count"), "end", 1, MAX_COUNT, "end.count must be 1..%d" % MAX_COUNT)}
    raise RuleError("end", "end.type must be never, until or count")


def _parse_monthly(raw, rule):
    mode = _only_one(raw, (("day", ("day",)), ("nth", ("nth", "weekday")),
                           ("workday", ("workday",))), "day",
                     "monthly: give one of day, nth with weekday, workday")
    if mode == "day":
        rule["day"] = _day(raw.get("day"))
    elif mode == "nth":
        nth = raw.get("nth")
        rule["nth"] = LAST_DAY if nth == LAST_DAY else _int(
            nth, "nth", 1, 4, "nth must be 1..4 or \"last\"")
        rule["weekday"] = _int(raw.get("weekday"), "weekday", 0, 6,
                               "weekday must be 0 (Monday) .. 6 (Sunday)")
    else:
        rule["workday"] = _workday(raw.get("workday"))


def _parse_quarterly(raw, rule):
    mode = _only_one(raw, (("day_of_quarter", ("day_of_quarter",)),
                           ("month", ("month", "day")), ("workday", ("workday",))),
                     "day", "quarterly: give one of day_of_quarter, month with day, workday")
    if mode == "day_of_quarter":
        value = raw.get("day_of_quarter")
        rule["day_of_quarter"] = LAST_DAY if value == LAST_DAY else _int(
            value, "day_of_quarter", 1, 92, "day_of_quarter must be 1..92 or \"last\"")
    elif mode == "month":
        rule["month"] = _int(raw.get("month"), "month", 1, 3,
                             "month must be 1..3 (the month of the quarter)")
        rule["day"] = _day(raw.get("day"))
    else:
        rule["workday"] = _workday(raw.get("workday"))


def _parse_custom(raw, rule):
    unit = str(raw.get("unit") or "").strip().lower()
    if unit not in UNITS:
        raise RuleError("unit", "unit must be one of %s" % ", ".join(UNITS))
    rule["every"] = _int(raw.get("every"), "every", 1, UNIT_LIMITS[unit],
                         "every must be 1..%d for %s" % (UNIT_LIMITS[unit], unit))
    rule["unit"] = unit
    rule["start"] = _date(raw.get("start"), "start").isoformat()


def parse(raw):
    """The rule of a request body (see the module text). RuleError for anything
    else; unknown keys are dropped."""
    if not isinstance(raw, dict):
        raise RuleError("recurrence", "the recurrence must be an object")
    freq = str(raw.get("freq") or "").strip().lower()
    if freq not in FREQS:
        raise RuleError("freq", "freq must be one of %s" % ", ".join(FREQS))
    text = str(raw.get("time") or "").strip()
    try:
        hour, minute = (int(part) for part in text.split(":"))
    except ValueError:
        raise RuleError("time", "time must be HH:MM")
    if not (0 <= hour <= 23 and 0 <= minute <= 59) or minute % STEP_MINUTES:
        raise RuleError("time", "time must be HH:MM in steps of %d minutes" % STEP_MINUTES)
    rule = {"freq": freq, "time": "%02d:%02d" % (hour, minute)}
    if freq == FREQ_ONCE:
        rule["date"] = _date(raw.get("date"), "date").isoformat()
    elif freq == FREQ_DAILY:
        rule["weekdays_only"] = raw.get("weekdays_only") is True
    elif freq == FREQ_WEEKLY:
        days = raw.get("days")
        if not isinstance(days, list) or not days or not all(
                _is_int(day) and 0 <= day <= 6 for day in days):
            raise RuleError("days", "days must list weekdays 0 (Monday) .. 6 (Sunday)")
        rule["days"] = sorted(set(days))
    elif freq == FREQ_MONTHLY:
        _parse_monthly(raw, rule)
    elif freq == FREQ_QUARTERLY:
        _parse_quarterly(raw, rule)
    elif freq == FREQ_YEARLY:
        rule["month"] = _int(raw.get("month"), "month", 1, 12, "month must be 1..12")
        rule["day"] = _day(raw.get("day"))
    elif freq == FREQ_CUSTOM:
        _parse_custom(raw, rule)
    else:
        dates = raw.get("dates")
        if not isinstance(dates, list) or not 1 <= len(dates) <= MAX_DATES:
            raise RuleError("dates", "dates must list 1..%d dates YYYY-MM-DD" % MAX_DATES)
        rule["dates"] = sorted({_date(item, "dates").isoformat() for item in dates})
    mode = raw.get("holiday")
    if mode is not None:
        mode = str(mode).strip().lower()
        if mode not in HOLIDAY_MODES:
            raise RuleError("holiday", "holiday must be one of %s" % ", ".join(HOLIDAY_MODES))
        if mode != HOLIDAY_NONE:
            rule["holiday"] = mode
    end = _parse_end(raw.get("end"))
    if end:
        rule["end"] = end
    return rule


def _end(rule):
    end = rule.get("end")
    return end if isinstance(end, dict) else {}


def exhausted(rule, runs):
    """Whether `runs` runs already reached the rule's count (False without one)."""
    end = _end(rule)
    return runs is not None and end.get("type") == END_COUNT and runs >= int(end["count"])


def ended_reason(rule, runs):
    """Why a schedule with no next deadline is over: `count`, `until`, or `no_more`
    (the rule selects no further day)."""
    if exhausted(rule, runs):
        return END_COUNT
    return END_UNTIL if _end(rule).get("type") == END_UNTIL else "no_more"


def _month_end(year, month):
    return calendar.monthrange(year, month)[1]


def _first_workday(start, cal):
    day = start
    for _ in range(40):
        if cal.is_workday(day):
            return day
        day += datetime.timedelta(days=1)
    return start


def _last_workday(end, cal):
    day = end
    for _ in range(40):
        if cal.is_workday(day):
            return day
        day -= datetime.timedelta(days=1)
    return end


def _quarter_start_month(month):
    return 3 * ((month - 1) // 3) + 1


def _clamped(year, month, day):
    last = _month_end(year, month)
    return datetime.date(year, month, last if day == LAST_DAY else min(int(day), last))


def _matcher(rule, cal):
    """A function: whether a calendar date is a day the rule selects (before the
    rest-day handling)."""
    freq = rule["freq"]
    if freq == FREQ_DAILY:
        weekdays_only = bool(rule.get("weekdays_only"))
        return lambda date: not weekdays_only or date.weekday() < 5
    if freq == FREQ_WEEKLY:
        days = tuple(rule.get("days") or ())
        return lambda date: date.weekday() in days
    if freq == FREQ_MONTHLY:
        return _monthly_matcher(rule, cal)
    if freq == FREQ_QUARTERLY:
        return _quarterly_matcher(rule, cal)
    if freq == FREQ_YEARLY:
        month, day = int(rule["month"]), rule["day"]

        def yearly(date):
            return date.month == month and date == _clamped(date.year, month, day)
        return yearly
    if freq == FREQ_CUSTOM:
        return _custom_matcher(rule)
    if freq == FREQ_ONCE:
        only = workcalendar.parse_date(rule.get("date"))
        return lambda date: date == only
    dates = set(rule.get("dates") or ())
    return lambda date: date.isoformat() in dates


def _monthly_matcher(rule, cal):
    if rule.get("workday"):
        first = rule["workday"] == WORKDAY_FIRST

        def workday(date):
            if first:
                return date == _first_workday(datetime.date(date.year, date.month, 1), cal)
            return date == _last_workday(
                datetime.date(date.year, date.month, _month_end(date.year, date.month)), cal)
        return workday
    if rule.get("nth") is not None:
        nth, weekday = rule["nth"], int(rule["weekday"])

        def nth_weekday(date):
            if date.weekday() != weekday:
                return False
            if nth == LAST_DAY:
                return date.day + 7 > _month_end(date.year, date.month)
            return (date.day - 1) // 7 + 1 == int(nth)
        return nth_weekday
    day = rule.get("day")
    return lambda date: date == _clamped(date.year, date.month, day)


def _quarterly_matcher(rule, cal):
    def bounds(date):
        first = _quarter_start_month(date.month)
        return (datetime.date(date.year, first, 1),
                datetime.date(date.year, first + 2, _month_end(date.year, first + 2)))

    if rule.get("workday"):
        first = rule["workday"] == WORKDAY_FIRST

        def workday(date):
            start, end = bounds(date)
            return date == (_first_workday(start, cal) if first else _last_workday(end, cal))
        return workday
    if rule.get("day_of_quarter") is not None:
        nth = rule["day_of_quarter"]

        def day_of_quarter(date):
            start, end = bounds(date)
            target = end if nth == LAST_DAY else min(
                end, start + datetime.timedelta(days=int(nth) - 1))
            return date == target
        return day_of_quarter
    month, day = int(rule["month"]), rule["day"]

    def month_day(date):
        return date == _clamped(date.year, _quarter_start_month(date.month) + month - 1, day)
    return month_day


def _custom_matcher(rule):
    start = workcalendar.parse_date(rule.get("start"))
    every, unit = int(rule["every"]), rule["unit"]
    if unit in ("day", "week"):
        step = every * (7 if unit == "week" else 1)
        return lambda date: date >= start and (date - start).days % step == 0
    step = every * (3 if unit == "quarter" else 1)

    def months(date):
        gap = (date.year - start.year) * 12 + date.month - start.month
        return gap >= 0 and gap % step == 0 and date == _clamped(date.year, date.month,
                                                                 start.day)
    return months


def matches(rule, date, cal=None):
    """Whether a calendar date is one of the rule's selected days (a run moved onto
    a day by `holiday` is not)."""
    return _matcher(rule, cal or workcalendar.current())(date)


def _shift(date, mode, cal):
    """The day a run selected for `date` takes place on: itself, the nearest working
    day before / after it, or None (skipped)."""
    if mode == HOLIDAY_NONE or cal.is_workday(date):
        return date
    if mode == HOLIDAY_SKIP:
        return None
    step = datetime.timedelta(days=-1 if mode == HOLIDAY_PREVIOUS else 1)
    day = date
    for _ in range(SHIFT_MAX):
        day += step
        if cal.is_workday(day):
            return day
    return date


def _originals(rule, first, last, match):
    """The days the rule selects between `first` and `last`, in order."""
    freq = rule["freq"]
    if freq == FREQ_ONCE:
        days = [workcalendar.parse_date(rule.get("date"))]
    elif freq == FREQ_DATES:
        days = sorted(workcalendar.parse_date(item) for item in rule.get("dates") or ())
    else:
        day = first
        while day <= last:
            if match(day):
                yield day
            day += datetime.timedelta(days=1)
        return
    for day in days:
        if day is not None and first <= day <= last:
            yield day


def _effective(rule, start, cal):
    """(day of the run, day the rule selected) in the order of the runs, from `start`
    on: the selected days moved by `holiday`, those past `until` left out, two on one
    day made one (the one that did not move)."""
    mode = rule.get("holiday") or HOLIDAY_NONE
    until = workcalendar.parse_date(_end(rule).get("date")) \
        if _end(rule).get("type") == END_UNTIL else None
    shift = datetime.timedelta(days=SHIFT_MAX)
    first = start - shift
    last = start + datetime.timedelta(days=MAX_DAYS)
    if until:
        last = min(last, until + shift)
    heap, previous = [], [None]
    match = _matcher(rule, cal)

    def ready(bound):
        # A selected day after `bound` takes place after `bound` - SHIFT_MAX, so what
        # is at or before that can go out in order.
        while heap and (bound is None or heap[0][0] <= bound - shift):
            day, _, original = heapq.heappop(heap)
            if day != previous[0] and day >= start:
                previous[0] = day
                yield day, original

    for original in _originals(rule, first, last, match):
        day = _shift(original, mode, cal)
        if day is not None:
            heapq.heappush(heap, (day, day != original, original))
        for item in ready(original):
            if until and item[0] > until:
                return
            yield item
    for item in ready(None):
        if until and item[0] > until:
            return
        yield item


def _runs(rule, after, tz, cal):
    """(deadline, day of the run, day the rule selected) after `after`, in order."""
    start = datetime.datetime.fromtimestamp(after, tz).date()
    for day, original in _effective(rule, start, cal):
        due = resolve(day, rule["time"], tz)
        if due > after:
            yield due, day, original


def _wall(moment, tz):
    # Through UTC: astimezone() to the moment's own zone would return it unchanged.
    return moment.astimezone(_UTC).astimezone(tz).replace(tzinfo=None)


def resolve(date, time_text, tz):
    """The UTC timestamp of a local date and HH:MM: a time in the spring gap is the
    next valid minute, a time that occurs twice the first one."""
    hour, minute = (int(part) for part in time_text.split(":"))
    local = datetime.datetime(date.year, date.month, date.day, hour, minute)
    for step in range(0, 181):
        candidate = local + datetime.timedelta(minutes=step)
        aware = candidate.replace(tzinfo=tz, fold=0)
        if _wall(aware, tz) == candidate:
            return aware.timestamp()
    return local.replace(tzinfo=tz).timestamp()


def next_due(rule, after, tz, runs=None, cal=None):
    """The first deadline of the rule strictly after `after` (a UTC timestamp), or
    None when there is none (the rule ended, or none within MAX_DAYS). `runs`: the
    runs made so far, for an end by count."""
    if exhausted(rule, runs):
        return None
    for due, _, _ in _runs(rule, after, tz, cal or workcalendar.current()):
        return due
    return None


def due_between(rule, first, until, tz, limit=MAX_DAYS, cal=None):
    """The deadlines from `first` (itself one) up to `until`, in order, at most `limit`.
    An end by count is not applied: these are the deadlines that passed."""
    out = [first] if first <= until else []
    for due, _, _ in _runs(rule, first, tz, cal or workcalendar.current()):
        if due > until or len(out) >= limit:
            break
        out.append(due)
    return out


def preview(rule, after, tz, n=5, runs=0, cal=None):
    """The next `n` runs after `after`: [{due, local, date, weekday, moved_from}]. A run
    moved off a rest day names the day the rule selected in `moved_from` (YYYY-MM-DD,
    else None). An end by count leaves only the runs that remain."""
    end = _end(rule)
    if end.get("type") == END_COUNT:
        n = min(n, max(0, int(end["count"]) - (runs or 0)))
    out = []
    if n <= 0:
        return out
    for due, day, original in _runs(rule, after, tz, cal or workcalendar.current()):
        out.append({"due": due, "local": local_text(due, tz), "date": day.isoformat(),
                    "weekday": day.weekday(),
                    "moved_from": original.isoformat() if original != day else None})
        if len(out) >= n:
            break
    return out


def local_text(moment, tz):
    """`YYYY-MM-DD HH:MM` of a UTC timestamp in the zone."""
    return datetime.datetime.fromtimestamp(moment, tz).strftime("%Y-%m-%d %H:%M")


def local_date(moment, tz):
    return datetime.datetime.fromtimestamp(moment, tz).date()
