"""Case numbers (ügyszám): a template per app, the next number, issuing it once.

The administrator sets, per app (Matrix AI, Office AI), a template of literal
text and tokens, e.g. "BV-{ÉÉÉÉ}-{SORSZÁM:4}" -> BV-2026-0001. Tokens (the
Hungarian name, its unaccented spelling and an ASCII alias are the same):

  {ÉÉÉÉ} {EEEE} {YYYY}      the year, four digits
  {ÉÉ}   {EE}   {YY}        the year, two digits
  {HH}   {MM}               the month, two digits
  {SORSZÁM} {SORSZAM} {SEQ} the sequence number; {SORSZÁM:n} pads it to n digits
  {ELŐTAG} {ELOTAG} {PREFIX} the prefix of the settings

Exactly one sequence token; anything else between the tokens is literal text
(any separator). The settings are {template, prefix, start, reset}: the first
number of a period (`start`) and when the count starts again (`reset`: never,
yearly, monthly; yearly needs a year token, monthly a year and a month token,
otherwise one number would be issued twice). clean_settings() refuses an
invalid element with SettingsInvalid naming the field.

The regular expression a typed number must match follows from the template
(Numbering.regex: literals and the prefix verbatim, case-insensitive; digits
for the tokens). A number issued earlier under another template is still
accepted where the register knows it (Register.known).

Issuing (Register.issue) happens when the first question or task of a new case
is sent, never when the dialog opens. Under this process's lock and a file
lock across processes (two adapters may share the company folder), it reads
the counter and the register afresh, takes the next free number, appends it to
the register (fsync) and writes the counter atomically. So two requests at
once never get the same number.

The counter belongs to a series: the template and the prefix. A new template
or prefix starts a new series at `start`; a number the register already holds
(issued under any template, or typed in as an existing case) is skipped, so a
change of the settings never issues a number twice and never rewrites one
already issued. Raising `start` jumps the series forward; lowering it does not
go back. The series and the register are shared by the apps of one folder: the
same template in two apps draws from one count.

Files in the company folder (company_profile: ADAPTER_COMPANY_DIR or
<templates>/company): cases.lock, case_counters.json (atomic, owner-only) and
case_register.jsonl (append-only: every number issued, and the first use of a
number by a user in an app). The register serves the "continue an existing
case" list; who may see which entry is the caller's decision (service.py).

case_ref_for_run() is the HTTP-free entry for scheduled runs: the same number
every run, or a new one each run.
Pure stdlib.
"""
import contextlib
import datetime
import json
import os
import re
import threading
import time
import unicodedata

try:
    import fcntl
except ImportError:  # Windows (development): msvcrt below
    fcntl = None
    import msvcrt

RESETS = ("never", "yearly", "monthly")
RUN_POLICIES = ("same", "new")
MAX_CASE_REF = 64  # purpose.MAX_CASE_REF
MAX_TEMPLATE = 64
MAX_PREFIX = 32
MAX_PAD = 12
MAX_START = 999999999
MAX_LIST = 200
LOCK_WAIT = 10.0
# A series never skips more than this many numbers in one issue.
MAX_SKIP = 100000

_TOKENS = {"ÉÉÉÉ": "YYYY", "EEEE": "YYYY", "YYYY": "YYYY",
           "ÉÉ": "YY", "EE": "YY", "YY": "YY",
           "HH": "MM", "MM": "MM",
           "SORSZÁM": "SEQ", "SORSZAM": "SEQ", "SEQ": "SEQ",
           "ELŐTAG": "PREFIX", "ELOTAG": "PREFIX", "PREFIX": "PREFIX"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
_DIGITS = {"YYYY": r"\d{4}", "YY": r"\d{2}", "MM": r"(?:0[1-9]|1[0-2])"}
COUNTERS = "case_counters.json"
REGISTER = "case_register.jsonl"
LOCK = "cases.lock"
# The tokens for the administrator's help (the UI translates `meaning`).
TOKEN_HELP = [
    {"token": "{ÉÉÉÉ}", "aliases": ["{EEEE}", "{YYYY}"], "meaning": "year4", "example": "2026"},
    {"token": "{ÉÉ}", "aliases": ["{EE}", "{YY}"], "meaning": "year2", "example": "26"},
    {"token": "{HH}", "aliases": ["{MM}"], "meaning": "month2", "example": "12"},
    {"token": "{SORSZÁM}", "aliases": ["{SORSZAM}", "{SEQ}"], "meaning": "sequence",
     "example": "1"},
    {"token": "{SORSZÁM:n}", "aliases": ["{SORSZAM:n}", "{SEQ:n}"], "meaning": "sequence_padded",
     "example": "0001"},
    {"token": "{ELŐTAG}", "aliases": ["{ELOTAG}", "{PREFIX}"], "meaning": "prefix",
     "example": "BV"},
]
# English messages of check()'s codes (the UI shows its own by the code).
MESSAGES = {"case_ref_empty": "the case number is empty",
            "case_ref_too_long": "the case number is longer than %d characters" % MAX_CASE_REF,
            "case_ref_control": "control characters in the case number",
            "case_ref_format": "the case number does not have the expected form"}


class SettingsInvalid(ValueError):
    """A numbering setting the box does not accept: `field` and `code` say which and why."""

    def __init__(self, field, code, message):
        super().__init__(message)
        self.field = field
        self.code = code

    def as_dict(self):
        return {"ok": False, "error": "invalid_case_numbering", "field": self.field,
                "code": self.code, "message": str(self)}


class CaseNumberError(Exception):
    """A number could not be issued: `code` (numbering_off, exhausted, unavailable)."""

    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def _nfc(value):
    return unicodedata.normalize("NFC", value)


def parse_template(text):
    """[("lit", text) | (token,) | ("SEQ", pad)] of a template; SettingsInvalid otherwise."""
    if not isinstance(text, str):
        raise SettingsInvalid("template", "template_type", "the template must be a string")
    text = " ".join(_nfc(text).split())
    if not text:
        raise SettingsInvalid("template", "template_empty", "the template is empty")
    if len(text) > MAX_TEMPLATE:
        raise SettingsInvalid("template", "template_too_long",
                              "the template is longer than %d characters" % MAX_TEMPLATE)
    if _CONTROL.search(text):
        raise SettingsInvalid("template", "template_control", "control characters in the template")
    parts, pos = [], 0
    for match in re.finditer(r"\{([^{}]*)\}", text):
        literal = text[pos:match.start()]
        if "{" in literal or "}" in literal:
            raise SettingsInvalid("template", "template_brace",
                                  "an unmatched brace in the template")
        if literal:
            parts.append(("lit", literal))
        name, _, pad = match.group(1).strip().partition(":")
        token = _TOKENS.get(name.strip().upper())
        if token is None:
            raise SettingsInvalid("template", "template_token",
                                  "unknown token {%s}" % match.group(1))
        if pad and token != "SEQ":
            raise SettingsInvalid("template", "template_token",
                                  "only the sequence number takes a width: {%s}" % match.group(1))
        if token == "SEQ":
            width = 0
            if pad:
                if not pad.strip().isdigit() or not 1 <= int(pad) <= MAX_PAD:
                    raise SettingsInvalid("template", "template_width",
                                          "the width of the sequence number is 1 to %d" % MAX_PAD)
                width = int(pad)
            parts.append(("SEQ", width))
        else:
            parts.append((token,))
        pos = match.end()
    literal = text[pos:]
    if "{" in literal or "}" in literal:
        raise SettingsInvalid("template", "template_brace", "an unmatched brace in the template")
    if literal:
        parts.append(("lit", literal))
    sequences = sum(1 for part in parts if part[0] == "SEQ")
    if sequences != 1:
        raise SettingsInvalid("template", "template_sequence",
                              "the template needs exactly one sequence number {SORSZÁM}")
    return parts


def canonical(parts):
    """The template with the ASCII tokens: one spelling of one series."""
    out = []
    for part in parts:
        if part[0] == "lit":
            out.append(part[1])
        elif part[0] == "SEQ":
            out.append("{SEQ:%d}" % part[1] if part[1] else "{SEQ}")
        else:
            out.append("{%s}" % part[0])
    return "".join(out)


def _int_setting(raw, field, low, high, default):
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise SettingsInvalid(field, field + "_type", "%s must be a whole number" % field)
    try:
        value = int(raw)
    except ValueError:
        raise SettingsInvalid(field, field + "_type", "%s must be a whole number" % field)
    if not low <= value <= high:
        raise SettingsInvalid(field, field + "_range", "%s must be %d to %d" % (field, low, high))
    return value


class Numbering:
    """Validated numbering settings of one app."""

    def __init__(self, template, prefix="", start=1, reset="never"):
        self.parts = parse_template(template)
        self.template = " ".join(_nfc(template).split())
        self.prefix = prefix
        self.start = start
        self.reset = reset
        tokens = {part[0] for part in self.parts}
        if reset == "yearly" and not tokens & {"YYYY", "YY"}:
            raise SettingsInvalid("reset", "reset_needs_year",
                                  "a yearly reset needs the year in the template")
        if reset == "monthly" and not (tokens & {"YYYY", "YY"} and "MM" in tokens):
            raise SettingsInvalid("reset", "reset_needs_month",
                                  "a monthly reset needs the year and the month in the template")
        if "PREFIX" in tokens and not prefix:
            raise SettingsInvalid("prefix", "prefix_required",
                                  "the template has {ELŐTAG}: the prefix is required")
        self.regex = re.compile(self.pattern_text(), re.IGNORECASE)
        sample = self.render(max(start, 1), datetime.date(2000, 12, 1))
        if len(sample) > MAX_CASE_REF:
            raise SettingsInvalid("template", "template_too_long",
                                  "a number would be longer than %d characters" % MAX_CASE_REF)

    def pattern_text(self):
        out = []
        for part in self.parts:
            if part[0] == "lit":
                out.append(re.escape(part[1]))
            elif part[0] == "PREFIX":
                out.append(re.escape(self.prefix))
            elif part[0] == "SEQ":
                out.append(r"\d{%d,}" % part[1] if part[1] else r"\d+")
            else:
                out.append(_DIGITS[part[0]])
        return "".join(out)

    @property
    def series(self):
        return canonical(self.parts) + "\n" + self.prefix

    def period(self, day):
        if self.reset == "yearly":
            return "%04d" % day.year
        if self.reset == "monthly":
            return "%04d-%02d" % (day.year, day.month)
        return ""

    def render(self, seq, day):
        out = []
        for part in self.parts:
            kind = part[0]
            if kind == "lit":
                out.append(part[1])
            elif kind == "PREFIX":
                out.append(self.prefix)
            elif kind == "YYYY":
                out.append("%04d" % day.year)
            elif kind == "YY":
                out.append("%02d" % (day.year % 100))
            elif kind == "MM":
                out.append("%02d" % day.month)
            else:
                out.append(str(seq).zfill(part[1]))
        return "".join(out)

    def matches(self, case_ref):
        return bool(self.regex.fullmatch(case_ref or ""))

    def public(self):
        return {"template": self.template, "prefix": self.prefix, "start": self.start,
                "reset": self.reset, "pattern": self.pattern_text(),
                "canonical": canonical(self.parts)}

    def stored(self):
        return {"template": self.template, "prefix": self.prefix, "start": self.start,
                "reset": self.reset}


def clean_settings(raw):
    """A Numbering of an administrator's {template, prefix?, start?, reset?};
    None for an empty template (numbering off). SettingsInvalid otherwise."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SettingsInvalid("numbering", "numbering_type", "the numbering must be an object")
    template = raw.get("template")
    if template is None or (isinstance(template, str) and not template.strip()):
        return None
    prefix = raw.get("prefix")
    if prefix is None:
        prefix = ""
    if not isinstance(prefix, str):
        raise SettingsInvalid("prefix", "prefix_type", "the prefix must be a string")
    prefix = _nfc(prefix.strip())
    if len(prefix) > MAX_PREFIX:
        raise SettingsInvalid("prefix", "prefix_too_long",
                              "the prefix is longer than %d characters" % MAX_PREFIX)
    if _CONTROL.search(prefix) or "{" in prefix or "}" in prefix or \
            any(ch.isspace() for ch in prefix):
        raise SettingsInvalid("prefix", "prefix_chars",
                              "the prefix takes no spaces, braces or control characters")
    start = _int_setting(raw.get("start"), "start", 0, MAX_START, 1)
    reset = raw.get("reset")
    reset = "never" if reset in (None, "") else reset
    if reset not in RESETS:
        raise SettingsInvalid("reset", "reset_unknown",
                              "reset must be one of %s" % ", ".join(RESETS))
    return Numbering(template, prefix, start, reset)


def stored_numbering(raw):
    """The Numbering of stored settings, or None (none, or no longer valid)."""
    try:
        return clean_settings(raw)
    except SettingsInvalid:
        return None


def check(case_ref, numbering=None, pattern=None, known=None):
    """The error code of a typed case number, or None when it is acceptable:
    case_ref_empty, case_ref_too_long, case_ref_control, case_ref_format. The
    numbering's regex (else `pattern`) decides the format; a number `known`
    says the register holds passes too."""
    value = " ".join(_nfc(str(case_ref or "")).split())
    if not value:
        return "case_ref_empty"
    if len(value) > MAX_CASE_REF:
        return "case_ref_too_long"
    if _CONTROL.search(value):
        return "case_ref_control"
    regex = numbering.regex if numbering is not None else pattern
    if regex is not None and not regex.fullmatch(value):
        if not (known is not None and known(value)):
            return "case_ref_format"
    return None


# -- the counter and the register ----------------------------------------------------


@contextlib.contextmanager
def _file_lock(path):
    """An exclusive lock on `path` across processes (and containers sharing the folder)."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + LOCK_WAIT
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.01)
        try:
            yield
        finally:
            if fcntl is None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


def _atomic_write(path, data):
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _key(case_ref):
    return " ".join(_nfc(str(case_ref or "")).split()).casefold()


class Register:
    """The counters and the register of one folder."""

    def __init__(self, folder):
        self.folder = folder
        self._lock = threading.Lock()
        self._entries = {}  # key -> {case_ref, apps, users, issued, first_ts, last_ts}
        self._seen = set()  # (app, key, user) of the uses recorded
        self._read_at = None  # (inode, offset) of the register read so far

    def _path(self, name):
        return os.path.join(self.folder, name)

    @contextlib.contextmanager
    def _locked(self):
        with self._lock:
            os.makedirs(self.folder, mode=0o700, exist_ok=True)
            with _file_lock(self._path(LOCK)):
                yield

    # -- reading (the caller holds self._lock) -----------------------------------
    def _refresh(self):
        """Take in what another process appended since the last read; a file
        replaced or cut is read from the start."""
        path = self._path(REGISTER)
        try:
            info = os.stat(path)
        except FileNotFoundError:
            self._entries, self._seen, self._read_at = {}, set(), None
            return
        inode, offset = self._read_at or (None, 0)
        if inode != info.st_ino or info.st_size < offset:
            self._entries, self._seen, offset = {}, set(), 0
        if info.st_size == offset and inode == info.st_ino:
            return
        with open(path, "rb") as handle:
            handle.seek(offset)
            data = handle.read()
        end = data.rfind(b"\n") + 1  # a half-written last line waits for its end
        for line in data[:end].splitlines():
            try:
                entry = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(entry, dict):
                self._take(entry)
        self._read_at = (info.st_ino, offset + end)

    def _take(self, entry):
        case_ref = " ".join(str(entry.get("case_ref") or "").split())
        if not case_ref:
            return
        key = _key(case_ref)
        app = str(entry.get("app") or "main")
        user = str(entry.get("user") or "").casefold()
        ts = int(entry.get("ts") or 0)
        found = self._entries.get(key)
        if found is None:
            found = self._entries[key] = {"case_ref": case_ref, "apps": set(), "users": set(),
                                          "issued": False, "first_ts": ts, "last_ts": ts,
                                          "issued_to": None}
        found["apps"].add(app)
        if user:
            found["users"].add(user)
        found["last_ts"] = max(found["last_ts"], ts)
        if entry.get("event") == "issued":
            found["issued"] = True
            found["issued_to"] = found["issued_to"] or user or None
        self._seen.add((app, key, user))

    def _append(self, entries):
        path = self._path(REGISTER)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._refresh()

    def _counters(self):
        try:
            with open(self._path(COUNTERS), encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {"series": {}}
        if not isinstance(data, dict) or not isinstance(data.get("series"), dict):
            raise CaseNumberError("unavailable", "the case number counter cannot be read")
        return data

    def _next(self, numbering, counters, day):
        """(sequence, number) of the next free number of the series in `day`'s period."""
        periods = counters["series"].get(numbering.series) or {}
        last = periods.get(numbering.period(day))
        seq = max(numbering.start, (last + 1) if isinstance(last, int) else numbering.start)
        for _ in range(MAX_SKIP):
            number = numbering.render(seq, day)
            if len(number) > MAX_CASE_REF:
                break
            if _key(number) not in self._entries:
                return seq, number
            seq += 1
        raise CaseNumberError("exhausted", "no free case number in this series")

    # -- the API -------------------------------------------------------------------
    def peek(self, numbering, day):
        """The number the next issue would give now; nothing is taken."""
        with self._locked():
            self._refresh()
            return self._next(numbering, self._counters(), day)[1]

    def issue(self, numbering, app, user, day, now=None):
        """Take the next number for a new case of `user` in `app` and record it."""
        with self._locked():
            self._refresh()
            counters = self._counters()
            seq, number = self._next(numbering, counters, day)
            stamp = int(now if now is not None else time.time())
            self._append([{"ts": stamp, "event": "issued", "app": app, "user": user,
                           "case_ref": number, "series": canonical(numbering.parts),
                           "seq": seq}])
            periods = counters["series"].setdefault(numbering.series, {})
            periods[numbering.period(day)] = seq
            _atomic_write(self._path(COUNTERS),
                          (json.dumps(counters, ensure_ascii=False, indent=1, sort_keys=True)
                           + "\n").encode("utf-8"))
            return number

    def note(self, case_ref, app, user, now=None):
        """Record that `user` works on `case_ref` in `app` (only the first time):
        the case is then in their list. True when it was recorded now."""
        case_ref = " ".join(_nfc(str(case_ref or "")).split())
        if not case_ref:
            return False
        key = (app, _key(case_ref), str(user or "").casefold())
        with self._lock:
            self._refresh()
            if key in self._seen:
                return False
        with self._locked():
            self._refresh()
            if key in self._seen:
                return False
            known = self._entries.get(key[1])
            self._append([{"ts": int(now if now is not None else time.time()), "event": "used",
                           "app": app, "user": user or "",
                           "case_ref": known["case_ref"] if known else case_ref}])
            return True

    def _visible(self, app, user):
        user = None if user is None else str(user).casefold()
        for entry in self._entries.values():
            if app not in entry["apps"]:
                continue
            if user is not None and user not in entry["users"]:
                continue
            yield entry

    def known(self, case_ref, app, user=None):
        """Is `case_ref` a number of `app` (that `user` worked on, when given)?"""
        with self._lock:
            self._refresh()
            entry = self._entries.get(_key(case_ref))
            if entry is None or app not in entry["apps"]:
                return False
            return user is None or str(user).casefold() in entry["users"]

    def find(self, case_ref):
        """The register's spelling of `case_ref` (any app), or None."""
        with self._lock:
            self._refresh()
            entry = self._entries.get(_key(case_ref))
            return entry["case_ref"] if entry else None

    def entries(self, app, user=None, query="", offset=0, limit=50):
        """{"cases": [...], "total"} of `app`, newest first; `user` keeps the
        ones that user worked on (None: everyone's), `query` those containing it."""
        needle = _key(query)
        limit = max(1, min(int(limit), MAX_LIST))
        offset = max(0, int(offset))
        with self._lock:
            self._refresh()
            found = [e for e in self._visible(app, user)
                     if not needle or needle in _key(e["case_ref"])]
            mine = None if user is None else str(user).casefold()
        found.sort(key=lambda e: (e["last_ts"], e["first_ts"], e["case_ref"]), reverse=True)
        cases = [{"case_ref": e["case_ref"], "issued": e["issued"], "first_ts": e["first_ts"],
                  "last_ts": e["last_ts"],
                  "mine": mine is None or mine in e["users"]}
                 for e in found[offset:offset + limit]]
        return {"cases": cases, "total": len(found)}


_REGISTERS = {}
_REGISTERS_LOCK = threading.Lock()


def register(folder):
    """The Register of `folder` (one per folder and process)."""
    folder = os.path.abspath(folder)
    with _REGISTERS_LOCK:
        found = _REGISTERS.get(folder)
        if found is None:
            found = _REGISTERS[folder] = Register(folder)
        return found


def case_ref_for_run(folder, numbering, app, user, policy, previous=None, day=None, now=None):
    """The case number of one scheduled run (Matrix scheduler), HTTP-free:

      policy "same": every run on one number -- `previous` (the schedule's
                     number; recorded as used), else a new one issued now
                     (the caller keeps it as the schedule's number);
      policy "new":  a new number issued for this run.

    `numbering` is the app's Numbering (None: numbering off; then "same"
    returns `previous` -- possibly None -- and "new" raises CaseNumberError
    numbering_off). `folder` None (no company folder) raises it too unless
    "same" has a previous number. Raises ValueError for an unknown policy."""
    if policy not in RUN_POLICIES:
        raise ValueError("policy must be one of %s" % ", ".join(RUN_POLICIES))
    day = day or datetime.date.today()
    if policy == "same" and previous:
        if folder:
            register(folder).note(previous, app, user, now)
        return previous
    if numbering is None or not folder:
        if policy == "same":
            return previous or None
        raise CaseNumberError("numbering_off", "case numbering is not set up for this app")
    return register(folder).issue(numbering, app, user, day, now)
