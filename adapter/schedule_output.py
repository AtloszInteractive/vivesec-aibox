"""Where a scheduled run's result goes and what it is called (Office and Matrix).

A schedule may name, besides its target (a drive or room checked at every run):

- `folder`: a folder under the target, relative ("Reports/Monthly"); every segment
  is one file-store name (drivestore.check_segment: no "..", no ".", no leading
  dot, no separator inside), at most MAX_DEPTH deep. It can only lead below the
  target, never to another drive or room;
- `name_template`: the file name without its extension, literal text and tokens:

    {DATE} {DÁTUM} {DATUM}      the run's day, 2026-12-31
    {TIME} {IDŐ} {IDO}          the run's time, 0700
    {YYYY} {ÉÉÉÉ} {EEEE}        the year
    {MM} {HH}                   the month, two digits ({HH} is "hónap" as in casenum)
    {DD} {NN}                   the day, two digits
    {CASE} {ÜGYSZÁM} {UGYSZAM}  the run's case number ("/" and the like become "-")
    {TITLE} {CÍM} {CIM}         the task's title

  A token's value never carries a separator; the whole name is checked as one
  segment again when it is made, and a name that cannot be one falls back to the
  box's own name;
- `notify`: which outcomes raise the task list's "new" mark (and the browser
  notice): done, partial, failed; the others are marked seen when they end;
- `case_run`: with case numbers, "same" (every run on one number) or "new" (a new
  number per run, issued when the run starts; casenum.case_ref_for_run).

clean_* refuse what is not valid with OutputError naming the field. Stdlib only.
"""
import re
import unicodedata

import drivestore

MAX_DEPTH = 5
MAX_FOLDER = 200
MAX_TEMPLATE = 120
MAX_STEM = 150
NOTIFY = ("done", "partial", "failed")
CASE_RUNS = ("same", "new")
_TOKENS = {"DATE": "DATE", "DÁTUM": "DATE", "DATUM": "DATE",
           "TIME": "TIME", "IDŐ": "TIME", "IDO": "TIME",
           "YYYY": "YYYY", "ÉÉÉÉ": "YYYY", "EEEE": "YYYY",
           "MM": "MM", "HH": "MM", "DD": "DD", "NN": "DD",
           "CASE": "CASE", "ÜGYSZÁM": "CASE", "UGYSZAM": "CASE",
           "TITLE": "TITLE", "CÍM": "TITLE", "CIM": "TITLE"}
TOKEN_HELP = ["{DATE}", "{TIME}", "{YYYY}", "{MM}", "{DD}", "{CASE}", "{TITLE}"]
_PART = re.compile(r"\{([^{}]*)\}|([^{}]+)|([{}])")
_UNSAFE = re.compile(r"[\\/:*?\"<>|\x00-\x1f\x7f]+")
# What a run's outcome counts as for `notify`.
_KINDS = {"saved": "done", "stored": "done", "done": "done",
          "partial": "partial", "question": "partial"}


class OutputError(ValueError):
    def __init__(self, field, code, message):
        super().__init__(message)
        self.field = field
        self.code = code


def _nfc(value):
    return unicodedata.normalize("NFC", str(value or ""))


def clean_folder(raw):
    """"" (the target itself) or the folder as "A/B"; OutputError otherwise."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise OutputError("folder", "folder_invalid", "the folder must be text")
    text = _nfc(raw).strip().replace("\\", "/").strip("/")
    if not text:
        return ""
    if len(text) > MAX_FOLDER:
        raise OutputError("folder", "folder_too_long", "the folder is too long")
    parts = [part.strip() for part in text.split("/")]
    if len(parts) > MAX_DEPTH:
        raise OutputError("folder", "folder_too_deep", "at most %d folder levels" % MAX_DEPTH)
    try:
        return "/".join(drivestore.check_segment(part) for part in parts)
    except drivestore.StoreError as e:
        raise OutputError("folder", "folder_invalid", str(e))


def _parts(template):
    out = []
    for token, literal, brace in _PART.findall(template):
        if brace:
            raise OutputError("name_template", "template_braces", "a brace is not closed")
        if literal:
            out.append(("text", literal))
            continue
        name = _TOKENS.get(_nfc(token).strip().upper())
        if name is None:
            raise OutputError("name_template", "template_token",
                              "unknown token {%s}" % token)
        out.append(("token", name))
    return out


def clean_template(raw):
    """"" (the box's own name) or the template; OutputError otherwise."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise OutputError("name_template", "template_invalid", "the template must be text")
    text = " ".join(_nfc(raw).split())
    if not text:
        return ""
    if len(text) > MAX_TEMPLATE:
        raise OutputError("name_template", "template_too_long", "the template is too long")
    parts = _parts(text)
    if any(kind == "text" and _UNSAFE.search(value) for kind, value in parts):
        raise OutputError("name_template", "template_character",
                          "the template holds a character a file name cannot")
    return text


def clean_notify(raw):
    """The outcomes that raise the "new" mark; None: all of them."""
    if raw is None:
        return list(NOTIFY)
    if not isinstance(raw, list) or any(item not in NOTIFY for item in raw):
        raise OutputError("notify", "notify_invalid", "notify takes %s" % ", ".join(NOTIFY))
    return [item for item in NOTIFY if item in raw]


def clean_case_run(raw):
    if raw in (None, ""):
        return None
    if raw not in CASE_RUNS:
        raise OutputError("case_run", "case_run_invalid", "case_run is same or new")
    return raw


def notify_kind(outcome):
    """done, partial or failed: what a run's outcome counts as for `notify`."""
    return _KINDS.get(str(outcome or ""), "failed")


def _value(text):
    return " ".join(_UNSAFE.sub("-", _nfc(text)).split()).strip(" .-")


def render_name(template, ext, moment, case_ref=None, title=None):
    """The file name of a run by `template` (clean_template's) at `moment` (an aware
    datetime in the box's zone) with extension `ext` (".docx"); None when the
    template gives no usable name (the caller keeps its own)."""
    if not template:
        return None
    values = {"DATE": moment.strftime("%Y-%m-%d"), "TIME": moment.strftime("%H%M"),
              "YYYY": moment.strftime("%Y"), "MM": moment.strftime("%m"),
              "DD": moment.strftime("%d"), "CASE": _value(case_ref or ""),
              "TITLE": _value(title or "")}
    stem = "".join(values[value] if kind == "token" else value
                   for kind, value in _parts(template))
    stem = " ".join(stem.split()).strip(" .-_")
    if len(stem) > MAX_STEM:
        stem = stem[:MAX_STEM].rstrip(" .-_")
    if not stem:
        return None
    try:
        return drivestore.check_segment(stem + (ext or ""))
    except drivestore.StoreError:
        return None


def extension(name):
    """".docx" of "x.docx", "" when there is none."""
    base = str(name or "").rsplit("/", 1)[-1]
    return "." + base.rsplit(".", 1)[1] if "." in base[1:] else ""


def fields(raw):
    """The output fields a request sets ({} of keys present only), checked:
    {folder, name_template, notify, case_run}. OutputError for an invalid one."""
    out = {}
    if "folder" in raw:
        out["folder"] = clean_folder(raw.get("folder"))
    if "name_template" in raw:
        out["name_template"] = clean_template(raw.get("name_template"))
    if "notify" in raw:
        out["notify"] = clean_notify(raw.get("notify"))
    if "case_run" in raw:
        out["case_run"] = clean_case_run(raw.get("case_run"))
    return out
