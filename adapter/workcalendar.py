"""The Hungarian calendar of working days (F2): which days a scheduled task may run on.

A day is a working day unless it is a weekend day, a statutory holiday (fixed
dates, Good Friday, Easter Monday, Whit Monday, 24 December from 2026) or a rest
day the yearly NGM decree moved; a Saturday the decree makes a working day is one.
The moved days of the kit are data (workcalendar_hu.json, per year, with the
decree they come from and whether it was verified); a year without data has the
computed holidays only (`status` "computed"), and the report says so, nothing is
guessed.

The administrator may add more rest days and working days per year (the file
ADAPTER_WORK_CALENDAR_FILE, default `work_calendar.json` beside the job store;
admin endpoints in service.py). Order of decision for a date: admin working day,
admin rest day, the decree's working Saturday, any rest day (statutory, decree,
weekend) -> not working, else working. A date the admin lists as both is ignored.
An unreadable admin file, or an entry that is not a date of its year, falls back to
the kit's data alone (never to "everything works").

Stdlib only.
"""
import datetime
import json
import os
import re
import sys
import threading
import uuid

STATUS_VERIFIED = "verified"
STATUS_UNVERIFIED = "unverified"
STATUS_COMPUTED = "computed"
# 24 December became a statutory rest day with the 2026 amendment of the Labour Code.
CHRISTMAS_EVE_FROM = 2026
FIRST_YEAR, LAST_YEAR = 2000, 2100
MAX_PER_YEAR = 400
FIXED = ((1, 1, "new_year"), (3, 15, "national_day_1848"), (5, 1, "labour_day"),
         (8, 20, "state_foundation"), (10, 23, "national_day_1956"),
         (11, 1, "all_saints"), (12, 25, "christmas"), (12, 26, "boxing_day"))
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
BUILTIN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workcalendar_hu.json")


def _warn(message):
    sys.stderr.write("[adapter] work calendar: %s\n" % message)


def parse_date(value):
    """A `YYYY-MM-DD` string as a date within FIRST_YEAR..LAST_YEAR, else None."""
    match = _DATE.match(value) if isinstance(value, str) else None
    if not match:
        return None
    try:
        date = datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    return date if FIRST_YEAR <= date.year <= LAST_YEAR else None


def easter(year):
    """Easter Sunday of the Gregorian calendar (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month = (h + m - 7 * n + 114) // 31
    day = (h + m - 7 * n + 114) % 31 + 1
    return datetime.date(year, month, day)


def statutory(year):
    """{date: name} of the statutory holidays of a year (weekend ones included)."""
    days = {datetime.date(year, month, day): name for month, day, name in FIXED}
    sunday = easter(year)
    days[sunday - datetime.timedelta(days=2)] = "good_friday"
    days[sunday + datetime.timedelta(days=1)] = "easter_monday"
    days[sunday + datetime.timedelta(days=50)] = "whit_monday"
    if year >= CHRISTMAS_EVE_FROM:
        days[datetime.date(year, 12, 24)] = "christmas_eve"
    return days


def _dates(raw, year=None):
    """(sorted unique dates, bad entries) of a list of `YYYY-MM-DD` strings; with
    `year`, a date of another year is a bad entry."""
    good, bad = set(), []
    for item in raw if isinstance(raw, list) else []:
        date = parse_date(item)
        if date is None or (year is not None and date.year != year):
            bad.append(item)
        else:
            good.add(date)
    return sorted(good), bad


def _years_of(raw):
    return raw if isinstance(raw, dict) else {}


def load_builtin(path=None):
    """The kit's data: {year: {status, source, in_force, checked, note, rest_days, workdays}}; the
    note is a text or {en, hu, da, de} texts.
    A file that cannot be read gives {} (computed holidays and weekends only)."""
    try:
        with open(path or BUILTIN_PATH, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as e:
        _warn("kit data not read (%s): computed holidays only" % e)
        return {}
    out = {}
    for key, entry in _years_of(raw.get("years") if isinstance(raw, dict) else None).items():
        if not (str(key).isdigit() and FIRST_YEAR <= int(key) <= LAST_YEAR) \
                or not isinstance(entry, dict):
            continue
        year = int(key)
        rest, _ = _dates(entry.get("rest_days"), year)
        work, _ = _dates(entry.get("workdays"), year)
        status = entry.get("status")
        out[year] = {"status": status if status in (STATUS_VERIFIED, STATUS_UNVERIFIED)
                     else STATUS_UNVERIFIED,
                     "source": entry.get("source"), "checked": entry.get("checked"),
                     "in_force": entry.get("in_force"), "note": entry.get("note"),
                     "rest_days": set(rest) - set(work), "workdays": set(work) - set(rest)}
    return out


class AdminDataError(ValueError):
    """The administrator's data is not acceptable; `.field` names the place."""

    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def validate_admin(raw):
    """The administrator's data to save: {"years": {"2028": {"holidays": [dates],
    "workdays": [dates]}}} -> the normalised form. AdminDataError for a year or date
    that is not valid, a date outside its year, one in both lists, or too many."""
    if not isinstance(raw, dict) or not isinstance(raw.get("years"), dict):
        raise AdminDataError("years", "years must be an object {year: {holidays, workdays}}")
    years = {}
    for key, entry in raw["years"].items():
        if not (str(key).isdigit() and FIRST_YEAR <= int(key) <= LAST_YEAR):
            raise AdminDataError("years", "a year must be %d..%d: %r"
                                 % (FIRST_YEAR, LAST_YEAR, key))
        year = int(key)
        if not isinstance(entry, dict):
            raise AdminDataError("years.%d" % year, "a year must be an object")
        lists = {}
        for name in ("holidays", "workdays"):
            value = entry.get(name, [])
            if not isinstance(value, list):
                raise AdminDataError("years.%d.%s" % (year, name), "must be a list of dates")
            dates, bad = _dates(value, year)
            if bad:
                raise AdminDataError("years.%d.%s" % (year, name),
                                     "not a YYYY-MM-DD date of %d: %r" % (year, bad[0]))
            if len(dates) > MAX_PER_YEAR:
                raise AdminDataError("years.%d.%s" % (year, name), "too many dates")
            lists[name] = dates
        both = set(lists["holidays"]) & set(lists["workdays"])
        if both:
            raise AdminDataError("years.%d" % year, "%s is both a holiday and a working day"
                                 % min(both).isoformat())
        if lists["holidays"] or lists["workdays"]:
            years[str(year)] = {name: [d.isoformat() for d in lists[name]] for name in lists}
    return {"years": years}


def decode_admin(raw):
    """The administrator's data as read from the file: what is valid is kept, the
    rest dropped (a date in both lists, outside its year, or not a date)."""
    out = {"years": {}}
    for key, entry in _years_of(raw.get("years") if isinstance(raw, dict) else None).items():
        if not (str(key).isdigit() and FIRST_YEAR <= int(key) <= LAST_YEAR) \
                or not isinstance(entry, dict):
            continue
        year = int(key)
        holidays, _ = _dates(entry.get("holidays"), year)
        workdays, _ = _dates(entry.get("workdays"), year)
        both = set(holidays) & set(workdays)
        holidays = [d for d in holidays if d not in both][:MAX_PER_YEAR]
        workdays = [d for d in workdays if d not in both][:MAX_PER_YEAR]
        if holidays or workdays:
            out["years"][str(year)] = {"holidays": [d.isoformat() for d in holidays],
                                       "workdays": [d.isoformat() for d in workdays]}
    return out


class Calendar:
    """`builtin`: load_builtin(); `admin`: the normalised administrator's data."""

    def __init__(self, builtin=None, admin=None):
        self.builtin = builtin if builtin is not None else {}
        self.admin = decode_admin(admin or {})
        self._admin_holidays, self._admin_workdays = set(), set()
        for entry in self.admin["years"].values():
            self._admin_holidays.update(parse_date(d) for d in entry["holidays"])
            self._admin_workdays.update(parse_date(d) for d in entry["workdays"])
        self._statutory = {}
        self._lock = threading.Lock()

    def _holidays(self, year):
        with self._lock:
            if year not in self._statutory:
                self._statutory[year] = statutory(year)
            return self._statutory[year]

    def kind(self, date):
        """(is_working_day, kind): kind is `workday`, `weekend`, one of the statutory
        names, `moved_rest_day`, `moved_workday`, `admin_holiday` or `admin_workday`."""
        if date in self._admin_workdays:
            return True, "admin_workday"
        if date in self._admin_holidays:
            return False, "admin_holiday"
        data = self.builtin.get(date.year) or {}
        if date in data.get("workdays", ()):
            return True, "moved_workday"
        name = self._holidays(date.year).get(date)
        if name:
            return False, name
        if date in data.get("rest_days", ()):
            return False, "moved_rest_day"
        if date.weekday() >= 5:
            return False, "weekend"
        return True, "workday"

    def is_workday(self, date):
        return self.kind(date)[0]

    def year_status(self, year):
        entry = self.builtin.get(year)
        return entry["status"] if entry else STATUS_COMPUTED

    def year_view(self, year):
        """What the box knows of a year: its status, the decree it rests on and the
        days that are not what the weekday says (rest days on weekdays, working
        weekend days), each with its kind."""
        entry = self.builtin.get(year) or {}
        rest, work = [], []
        day = datetime.date(year, 1, 1)
        while day.year == year:
            working, kind = self.kind(day)
            if not working and day.weekday() < 5:
                rest.append({"date": day.isoformat(), "kind": kind})
            elif working and day.weekday() >= 5:
                work.append({"date": day.isoformat(), "kind": kind})
            day += datetime.timedelta(days=1)
        admin = self.admin["years"].get(str(year)) or {"holidays": [], "workdays": []}
        return {"year": year, "status": self.year_status(year), "source": entry.get("source"),
                "in_force": entry.get("in_force"),
                "checked": entry.get("checked"), "note": entry.get("note"),
                "rest_days": rest, "working_weekend_days": work, "admin": admin}

    def years(self, today=None):
        today = today or datetime.date.today()
        keep = set(self.builtin) | {int(y) for y in self.admin["years"]} | {
            today.year, today.year + 1}
        return sorted(keep)


class AdminStore:
    """The administrator's data in one JSON file, written atomically."""

    def __init__(self, path=None):
        self.path = path or None
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, env=None):
        """ADAPTER_WORK_CALENDAR_FILE; empty: `work_calendar.json` beside
        ADAPTER_JOBS_DIR; `off` (or no job store) keeps no administrator's data."""
        env = env if env is not None else os.environ
        path = (env.get("ADAPTER_WORK_CALENDAR_FILE", "") or "").strip()
        if path.lower() == "off":
            return cls(None)
        if not path:
            jobs = (env.get("ADAPTER_JOBS_DIR", "") or "").strip().rstrip("/\\")
            path = os.path.join(os.path.dirname(jobs), "work_calendar.json") if jobs else ""
        return cls(path or None)

    def enabled(self):
        return bool(self.path)

    def read(self):
        """(data, meta): the normalised data, {} when there is none or the file cannot
        be read (the kit's data alone then); `meta`: updated, updated_by."""
        if not self.path:
            return {"years": {}}, {}
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except FileNotFoundError:
            return {"years": {}}, {}
        except (OSError, ValueError) as e:
            _warn("admin data not read (%s): the kit's data alone" % e)
            return {"years": {}}, {}
        meta = {key: raw.get(key) for key in ("updated", "updated_by")} \
            if isinstance(raw, dict) else {}
        return decode_admin(raw), meta

    def write(self, data, by, now):
        record = dict(data, version=1, updated=now, updated_by=by)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = "%s.%s.tmp" % (self.path, uuid.uuid4().hex[:8])
        with self._lock:
            try:
                with open(tmp, "w", encoding="utf-8") as handle:
                    json.dump(record, handle, ensure_ascii=False, indent=1)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)


_CURRENT = [Calendar(load_builtin())]


def current():
    """The calendar the schedules use (the kit's data with the administrator's)."""
    return _CURRENT[0]


def install(calendar):
    _CURRENT[0] = calendar
    return calendar


def reload(store):
    """Rebuild the current calendar from the kit's data and the store's file."""
    data, _ = store.read()
    return install(Calendar(load_builtin(), data))
