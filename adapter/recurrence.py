"""When a scheduled office task must be ready (F2, R-M12).

A schedule names a time of day (HH:MM, in steps of five minutes) and a rule:
every day (or only Monday to Friday), some days of the week, or one day of the
month (a day past the month's end is its last day; "last" is always the last
day). The time is when the result must be READY; the runner starts earlier.

Times are the box's local time (`TZ`, a zone name such as Europe/Budapest, read
with the stdlib zoneinfo); without a usable zone everything is UTC, and the
caller says so. On the spring change a local time that does not exist (02:30)
becomes the next valid minute (03:00); on the autumn change a time that occurs
twice is the first one.

Stdlib only.
"""
import calendar
import datetime
import os

FREQ_DAILY = "daily"
FREQ_WEEKLY = "weekly"
FREQ_MONTHLY = "monthly"
FREQS = (FREQ_DAILY, FREQ_WEEKLY, FREQ_MONTHLY)
LAST_DAY = "last"
STEP_MINUTES = 5
# How far ahead a deadline is searched for (a monthly rule finds one within 31 days).
MAX_DAYS = 400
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


def parse(raw):
    """The rule of a request body: {freq, time, weekdays_only?, days?, day?}.
    RuleError for anything else; unknown keys are dropped."""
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
    if freq == FREQ_DAILY:
        rule["weekdays_only"] = raw.get("weekdays_only") is True
    elif freq == FREQ_WEEKLY:
        days = raw.get("days")
        if not isinstance(days, list) or not days or not all(
                isinstance(day, int) and not isinstance(day, bool) and 0 <= day <= 6
                for day in days):
            raise RuleError("days", "days must list weekdays 0 (Monday) .. 6 (Sunday)")
        rule["days"] = sorted(set(days))
    else:
        day = raw.get("day")
        if day == LAST_DAY:
            rule["day"] = LAST_DAY
        elif isinstance(day, int) and not isinstance(day, bool) and 1 <= day <= 31:
            rule["day"] = day
        else:
            raise RuleError("day", "day must be 1..31 or \"last\"")
    return rule


def matches(rule, date):
    """Whether a calendar date is one of the rule's days."""
    freq = rule["freq"]
    if freq == FREQ_DAILY:
        return not rule.get("weekdays_only") or date.weekday() < 5
    if freq == FREQ_WEEKLY:
        return date.weekday() in (rule.get("days") or ())
    last = calendar.monthrange(date.year, date.month)[1]
    day = rule.get("day")
    return date.day == (last if day == LAST_DAY else min(int(day), last))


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


def next_due(rule, after, tz):
    """The first deadline of the rule strictly after `after` (a UTC timestamp), or
    None when there is none within MAX_DAYS."""
    start = datetime.datetime.fromtimestamp(after, tz).date()
    for offset in range(0, MAX_DAYS):
        date = start + datetime.timedelta(days=offset)
        if not matches(rule, date):
            continue
        due = resolve(date, rule["time"], tz)
        if due > after:
            return due
    return None


def due_between(rule, first, until, tz, limit=MAX_DAYS):
    """The deadlines from `first` (itself one) up to `until`, in order, at most `limit`."""
    out = []
    due = first
    while due is not None and due <= until and len(out) < limit:
        out.append(due)
        due = next_due(rule, due, tz)
    return out


def local_text(moment, tz):
    """`YYYY-MM-DD HH:MM` of a UTC timestamp in the zone."""
    return datetime.datetime.fromtimestamp(moment, tz).strftime("%Y-%m-%d %H:%M")


def local_date(moment, tz):
    return datetime.datetime.fromtimestamp(moment, tz).date()
