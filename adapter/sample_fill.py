"""Filling a sample (E32, S4): the common base of the task's sample role.

A task may name one file as its sample (a filled document of an earlier
period, or later a template of the library). The sample is never data: it
gives the output's structure, constant text, form and formulas, and the
engine's results fill it. This module is what every format shares:

    settings(env)      ADAPTER_TEMPLATE_FILL (on|off), ADAPTER_TEMPLATE_MAX_ROWS
    format_of(name)    the output format of a sample file name (docx|xlsx|pptx|None)
    fillable(name, conf)
                       whether a filler exists and filling is on
    prepare(...)       one model call (or two) and a checked plan: the fill record
    write(fill, raw)   the filled file from the plan, the sample read again
    skipped(...)       the record of a sample that is not filled (and why)
    asks(path, raw, conf)
                       what the sample asks for (its labels), for the task's planner

The fill record (JSON, kept with the job; the page reads all but `plan`):

    {"format", "status": "filled" | "fallback", "sample": {source: "folder" | "library",
     path (folder), id (library), name, sha256, size}, "notices": [{"code", ...}],
     "controls": [...], "summary": {...}, "plan": {...}}

`fallback` means the task's own report is the output; the notices say why. A library
template's own notices (attached_template_removed) lead the record's.
Notice codes are stable (the page words them, S8):

    template_fill_off            ADAPTER_TEMPLATE_FILL=off
    template_unsupported_format  no filler for the sample's format (`format`)
    template_invalid             the sample failed the closed check (`reason`:
                                 the ooxml_guard code; a library template also
                                 `broken`: its stored file is missing or changed)
    template_fallback            the filler gave up (`reason`, see the filler)
    template_fill_failed         an unexpected error; the own report instead
    template_time_limit          the fill did not finish within ADAPTER_TASK_TEMPLATE_SECONDS
    assumed_input                a task with a sample went on without inputs no source holds
                                 (`inputs`: their names, as the task's questions of kind
                                 `missing_input` say); what needs them is left unfilled
    plus the filler's own (xlsx_template.NOTICES, docx_template.NOTICES, pptx_master:
    slides_cut) and the
    guard's notices

A filler is a module with FORMAT, prepare(package, inputs, model, conf) ->
(plan, notices, controls, summary) and write(package, plan, conf) -> bytes,
both raising its FillError(reason) to fall back. The XLSX (S4), DOCX (S6) and
PPTX (pptx_master, S5) fillers are in FILLERS.
"""
import hashlib
import importlib
import os
import re
import sys
import unicodedata

import ooxml_guard
import task_report

DEFAULT_MAX_ROWS = 5000
MAX_ROWS_LIMIT = 100000
MAX_BYTES = ooxml_guard.LIMITS.max_bytes     # a sample larger than this is not read
PROMPT_ROWS = 5
RESULT_PROMPT_ROWS = 20      # a result table this short is shown whole (B1: a KPI table)
FILLERS = {"xlsx": "xlsx_template", "docx": "docx_template", "pptx": "pptx_master"}
EXTENSIONS = {"docx": "docx", "dotx": "docx", "xlsx": "xlsx", "xltx": "xlsx", "pptx": "pptx",
              "potx": "pptx"}
SAMPLE_WORDS = ("sablon", "minta", "template", "vorlage", "skabelon")

FILLED = "filled"
FALLBACK = "fallback"
FILL_OFF = "template_fill_off"
UNSUPPORTED = "template_unsupported_format"
INVALID = "template_invalid"
GAVE_UP = "template_fallback"
FAILED = "template_fill_failed"
TIME_LIMIT = "template_time_limit"

_ON = ("on", "true", "1", "yes")
_OFF = ("off", "false", "0", "no")


def _warn(message):
    sys.stderr.write("[adapter] %s\n" % message)


def settings(env=None):
    """ADAPTER_TEMPLATE_FILL (default on; an unknown value is off) and
    ADAPTER_TEMPLATE_MAX_ROWS (rows one data range may get; invalid: the default)."""
    env = os.environ if env is None else env
    raw = (env.get("ADAPTER_TEMPLATE_FILL") or "").strip().lower()
    enabled = True
    if raw in _OFF:
        enabled = False
    elif raw and raw not in _ON:
        _warn("unknown ADAPTER_TEMPLATE_FILL %r -> off" % raw)
        enabled = False
    rows = DEFAULT_MAX_ROWS
    text = (env.get("ADAPTER_TEMPLATE_MAX_ROWS") or "").strip()
    if text:
        try:
            rows = int(text)
        except ValueError:
            rows = None
        if rows is None or not 1 <= rows <= MAX_ROWS_LIMIT:
            _warn("ADAPTER_TEMPLATE_MAX_ROWS=%r is not 1..%d -> %d"
                  % (text, MAX_ROWS_LIMIT, DEFAULT_MAX_ROWS))
            rows = DEFAULT_MAX_ROWS
    return {"enabled": enabled, "max_rows": rows}


def _extension(name):
    return os.path.splitext(str(name or "").rsplit("/", 1)[-1])[1].lower().lstrip(".")


def format_of(name):
    return EXTENSIONS.get(_extension(name))


def fillable(name, conf):
    return bool(conf.get("enabled")) and format_of(name) in FILLERS


def _filler(fmt):
    return importlib.import_module(FILLERS[fmt])


# -- the suggestion ----------------------------------------------------------------------

def _words(text):
    flat = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return [word for word in re.split(r"[^a-z0-9]+", flat.casefold()) if word]


def _sample_word(text):
    return any(word.startswith(key) for word in _words(text) for key in SAMPLE_WORDS)


def _ranked(paths):
    """[(rank, {path, by})] of the files of `paths` that look like a sample."""
    out = []
    for path in paths or ():
        ext = _extension(path)
        if ext not in EXTENSIONS:
            continue
        parts = str(path).rstrip("/").split("/")
        stem = os.path.splitext(parts[-1])[0]
        if ext in ("xltx", "dotx", "potx"):
            rank, by = 0, "extension"
        elif _sample_word(stem):
            rank, by = 1, "name"
        elif any(_sample_word(part) for part in parts[:-1]):
            rank, by = 2, "folder"
        else:
            continue
        out.append((rank, {"path": path, "by": by}))
    return out


def suggest(paths):
    """The file of `paths` that looks like the sample, by its name or folder
    ("sablon", "minta", "template", "Vorlage", "skabelon", any case, accents
    ignored) or a template extension (.xltx, .dotx, .potx): {path, by} or None.
    Only a suggestion: a task uses it as its sample when the request names it,
    or when the request asks for the sample to be filled (requested_sample)."""
    best = None
    for rank, found in _ranked(paths):
        if best is None or rank < best[0]:
            best = (rank, found)
    return best[1] if best else None


# V5 (6th test): a task request written on its sample. A sample word alone is not enough
# ("compare the sample with W48" reads it as data, "mintavétel" is sampling): it needs a
# relation to the sample ("a minta szerint", "based on the template") or a fill verb.
_SAMPLE_NOUN = (r"(?:mint[aá](?:t|j[aá]t|ja|ban|ba|ra|k[eé]nt|ul|j[aá]ba|j[aá]ra)?"
                r"|sablon(?:t|j[aá]t|ja|ban|ba|ra|k[eé]nt|j[aá]ba|j[aá]ra)?"
                r"|templates?|vorlagen?|muster|skabelon(?:en)?|forl[aæ]gget)")
_SAMPLE_RELATION = re.compile(
    r"\b(?:mint[aá]|mint[aá]j[aá]|sablon|sablonj[aá])\s+(?:szerint|alapj[aá]n|alapj[aá]ra"
    r"|form[aá]j[aá]ban|form[aá]tum[aá]ban|szerkezet[eé]ben)\b"
    r"|\bmint[aá]j[aá]ra\b|\bmint[aá]ra\b|\bmint[aá]k[eé]nt\b|\bsablonk[eé]nt\b"
    r"|\b(?:mint[aá]|sablon)(?:j[aá])?(?:ba|ra)\b"
    r"|\b(?:mint[aá]|sablon)(?:t|j[aá]t)\s+k[oö]vetve\b"
    r"|\b(?:based on|following|according to|as in|like|per|into|using|use) (?:the|this|our|my)"
    r" (?:[\w-]+ )?(?:sample|template)\b"
    r"|\b(?:nach|gem[aä](?:ß|ss)|laut|wie|entsprechend|anhand|in) (?:der |dem |die |das |im"
    r" |unserer |unsere )?(?:[\w-]+ )?(?:vorlage|muster)\b"
    r"|\b(?:efter|som|ligesom|ud fra|i) (?:[\w-]+ )?(?:skabelonen|forl[aæ]gget)\b",
    re.IGNORECASE)
_FILL_VERB = re.compile(
    r"\bkit[oö]lt\w*|\bt[oö]lts(?:d|e|[uü]k|on|enek)?\s+(?:\S+\s+){0,3}?ki\b"
    r"|\bt[oö]lts(?:d|e|[uü]k)\s+be\b|\bfriss[ií]t\w*|\bfill(?:s|ed|ing)?\b"
    r"|\bupdat(?:e|es|ed|ing)\b|\baus(?:zu)?f[uü]ll\w*|\bf[uü]ll(?:e|en|t)\b"
    r"|\baktualisier\w*|\budfyld\w*|\bfyld\w*|\bopdater\w*",
    re.IGNORECASE)
_SAMPLE_WORD = re.compile(r"\b%s\b" % _SAMPLE_NOUN, re.IGNORECASE)


def wants_sample(query):
    """Whether a task request asks for its sample to be followed or filled."""
    text = str(query or "")
    return bool(_SAMPLE_RELATION.search(text)
                or (_FILL_VERB.search(text) and _SAMPLE_WORD.search(text)))


def requested_sample(query, paths):
    """The sample a request without a named one means (V5): the only file of
    `paths` suggest() would take (no other of the same rank), when the request
    asks for the sample to be followed or filled; None otherwise."""
    if not wants_sample(query):
        return None
    ranked = _ranked(paths)
    if not ranked:
        return None
    best = min(rank for rank, _ in ranked)
    found = [entry for rank, entry in ranked if rank == best]
    return found[0] if len(found) == 1 else None


# -- what a filler reads -----------------------------------------------------------------

class EngineTable:
    """One table the fill may take values from: a result table of the task
    (`t1`, `t2`, ... as the report numbers them) or a source table of the
    work pack (by its engine name)."""

    def __init__(self, table_id, title, origin, keys, labels, formats, rows, path=None):
        self.id = table_id
        self.title = title
        self.origin = origin
        self.keys = list(keys)
        self.labels = list(labels)
        self.formats = list(formats or [None] * len(self.keys))
        self.rows = rows
        self.path = path

    def column(self, name):
        """The index of a column named by its key or label, or None."""
        name = str(name or "").strip()
        for candidates in (self.keys, self.labels):
            if name in candidates:
                return candidates.index(name)
        folded = name.casefold()
        for candidates in (self.keys, self.labels):
            for index, candidate in enumerate(candidates):
                if str(candidate).casefold() == folded:
                    return index
        return None

    def values(self, index):
        return [row[index] if index < len(row) else None for row in self.rows]

    def describe(self, rows=None):
        """The table for a filler's prompt: its columns and first rows (a result table
        of up to RESULT_PROMPT_ROWS rows whole: a row it hides is a value no place gets)."""
        if rows is None:
            rows = len(self.rows) if self.origin == "result" and \
                len(self.rows) <= RESULT_PROMPT_ROWS else PROMPT_ROWS
        origin = "result of the task" if self.origin == "result" else \
            "source table of %s" % self.path if self.path else "source table"
        columns = ", ".join('%s "%s"%s' % (key, label, " (%s)" % fmt if fmt else "")
                            for key, label, fmt in zip(self.keys, self.labels, self.formats))
        lines = ['%s "%s" (%s, %d rows): %s' % (self.id, self.title, origin, len(self.rows),
                                                 columns)]
        for row in self.rows[:rows]:
            lines.append("  " + repr(tuple(row)))
        if len(self.rows) > rows:
            lines.append("  ... %d more rows" % (len(self.rows) - rows))
        return "\n".join(lines)


class Inputs:
    """What a filler reads of a finished task: its request, result tables,
    the source tables of its pack, its parameters and the numbers a text may
    hold (task_report.grounding_of). `company`: the company profile's document
    fields the caller may see ({(group, field): value},
    company_profile.document_facts), for the own party's empty fields."""

    def __init__(self, result, store=None, texts=(), query="", lang=None, company=None,
                 report=None):
        self.result = result or {}
        self.store = store
        self.texts = list(texts or ())
        self.query = query or self.result.get("request") or ""
        self.lang = lang or self.result.get("lang")
        self.company = dict(company or {})
        self.report = report            # the report description (task_report.describe)
        self._grounding = None
        self.assumed = [question["question"] for question in self.result.get("questions") or []
                        if question.get("kind") == "missing_input" and question.get("question")]
        self.tables = self._tables()

    def _tables(self):
        out = []
        for index, table in enumerate(self.result.get("tables") or [], 1):
            keys = list(table.get("keys") or table.get("columns") or [])
            labels = [str(label) for label in table.get("columns") or keys]
            out.append(EngineTable("t%d" % index, str(table.get("name") or ""), "result", keys,
                                   labels, table.get("formats"),
                                   [list(row) for row in table.get("rows") or []]))
        if self.store is None:
            return out
        for entry in self.store.catalog():
            path = (entry.get("source") or {}).get("path")
            if entry.get("kind") != "source" or not path:
                continue
            try:
                stored = self.store.table(entry["name"])
            except Exception:  # noqa: BLE001 -- a dropped table is not offered
                continue
            columns = entry.get("columns") or []
            out.append(EngineTable(
                entry["name"], (entry.get("source") or {}).get("sheet") or entry["name"],
                "source", [column["name"] for column in columns],
                [column.get("original") or column["name"] for column in columns], None,
                [list(row[1:]) for row in stored["rows"]], path))
        return out

    def table(self, table_id):
        name = str(table_id or "").strip()
        for table in self.tables:
            if table.id == name:
                return table
        for table in self.tables:
            if table.id.casefold() == name.casefold():
                return table
        # a model that names the table by its title (`t2 "W48 Napi Bontás"`) means that table
        titled = [table for table in self.tables
                  if name and str(table.title or "").strip().casefold() == name.casefold()]
        return titled[0] if len(titled) == 1 else None

    @property
    def params(self):
        out = {}
        for row in self.result.get("parameters") or []:
            name = row.get("name")
            if name:
                value = row.get("value")
                out[name] = value if value is not None else row.get("value_text")
        out.update(self.result.get("params") or {})
        return out

    @property
    def grounding(self):
        if self._grounding is None:
            self._grounding = task_report.grounding_of(self.result, self.store, self.texts)
        return self._grounding

    def ungrounded(self, text):
        """The numbers of a text that come from nowhere in the task."""
        return [written for _, _, written in task_report.ungrounded(text, self.grounding)]


# -- the record --------------------------------------------------------------------------

def _sample(path, raw, library=None):
    out = {"path": path, "name": str(path or "").rsplit("/", 1)[-1],
           "sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None,
           "size": len(raw) if raw is not None else None, "source": "folder"}
    if library:
        out.update(path=None, name=library["name"], source="library", id=library["id"])
    return out


def _record(path, raw, status, notices, fmt=None, plan=None, controls=None, summary=None,
            library=None):
    notices = [dict(notice) for notice in (library or {}).get("notices") or []] + list(notices)
    return {"format": fmt or format_of(path), "status": status,
            "sample": _sample(path, raw, library), "notices": notices,
            "controls": list(controls or []), "summary": dict(summary or {}), "plan": plan}


def timed_out(path, raw, library=None):
    """AK16 follow-up: the record of a sample whose fill did not finish within the template
    phase's time: not filled, the own report instead."""
    return _record(path, raw, FALLBACK, [{"code": TIME_LIMIT}], library=library)


def skipped(path, conf, library=None):
    """The record of a sample that is not filled: the switch is off, or no
    filler reads its format."""
    if not conf.get("enabled"):
        return _record(path, None, FALLBACK, [{"code": FILL_OFF}], library=library)
    return _record(path, None, FALLBACK, [{"code": UNSUPPORTED,
                                           "format": format_of(path) or _extension(path)}],
                   library=library)


def prepare(path, raw, inputs, model, conf, library=None):
    """The fill record of a sample (bytes `raw`) for a finished task. Never
    raises for the sample: what cannot be filled is a fallback with its
    notice. A cancelled model call (its error's code "cancelled") goes up.
    A library template (`library`: its entry's id, name and notices) comes
    with a `path` of its extension ("t.xlsx") and is recorded as such: the
    sample's source is "library", its notices (an attached template removed)
    are the record's first."""
    fmt = format_of(path)
    if not fillable(path, conf):
        return skipped(path, conf, library)
    filler = _filler(fmt)
    try:
        package = ooxml_guard.check(raw, kind=fmt, name=path)
    except ooxml_guard.OoxmlInvalid as e:
        return _record(path, raw, FALLBACK, [{"code": INVALID, "reason": e.code}],
                       library=library)
    notices = [dict(notice) for notice in getattr(package, "notices", None) or []]
    try:
        plan, found, controls, summary = filler.prepare(package, inputs, model, conf)
    except filler.FillError as e:
        return _record(path, raw, FALLBACK, notices + [{"code": GAVE_UP, "reason": e.reason}],
                       fmt, library=library)
    except Exception as e:  # noqa: BLE001 -- the task keeps its own report
        if getattr(e, "code", None) == "cancelled":
            raise
        _warn("sample fill of %s failed: %s: %s" % (path, type(e).__name__, e))
        return _record(path, raw, FALLBACK, notices + [{"code": FAILED}], fmt, library=library)
    return _record(path, raw, FILLED, notices + list(found) + assumed_notice(inputs), fmt, plan,
                   controls, summary, library)


ASSUMED = "assumed_input"


def asks(path, raw, conf):
    """What a sample asks for, for the task's planner (B1): its filler's asks(package)
    (labels and columns, never a value of the sample); [] when no filler reads it, the
    filler has none, or the sample does not pass the closed check."""
    if raw is None or not fillable(path, conf):
        return []
    filler = _filler(format_of(path))
    if not hasattr(filler, "asks"):
        return []
    try:
        return list(filler.asks(ooxml_guard.check(raw, kind=format_of(path), name=path)))
    except Exception as e:  # noqa: BLE001 -- the planner goes on without them
        if not isinstance(e, (ooxml_guard.OoxmlInvalid, filler.FillError)):
            _warn("the labels of sample %s: %s: %s" % (path, type(e).__name__, e))
        return []


def assumed_notice(inputs):
    """The notice of the inputs the task found no source for and went on without
    (office_agent: kind `missing_input`): the places that depend on them are the
    fillers' placeholders, never a made-up value."""
    return [{"code": ASSUMED, "inputs": list(inputs.assumed)}] if inputs.assumed else []


def prompt_lines(inputs):
    """The filler prompts' lines on those inputs, none without."""
    if not inputs.assumed:
        return []
    return ["", "NOT FOUND IN THE DATA (no source holds them: never guess them, leave the "
                "places that need them unfilled):"] + ["- %s" % text for text in inputs.assumed]


def broken(library, fmt, code):
    """The record of a library template that no longer passes the closed check
    or cannot be read (`code`: the library's or the guard's): not filled, the
    own report instead."""
    return _record(None, None, FALLBACK, [{"code": INVALID, "reason": code}], fmt,
                   library=library)


class SampleChanged(Exception):
    """The sample is not the file the fill was planned on."""


def write(fill, raw, conf):
    """The filled file of a `filled` record, the sample (`raw`) read again.
    SampleChanged when the file changed since the task ran; the filler's
    FillError when the plan no longer fits; OoxmlInvalid when the result
    fails the closed check (never handed out)."""
    if (fill or {}).get("status") != FILLED:
        raise ValueError("the sample was not filled")
    if hashlib.sha256(raw).hexdigest() != (fill.get("sample") or {}).get("sha256"):
        raise SampleChanged("the sample changed since the task ran")
    fmt = fill["format"]
    filler = _filler(fmt)
    package = ooxml_guard.check(raw, kind=fmt, name=fill["sample"]["name"])
    return filler.write(package, fill["plan"], conf)


def view(fill):
    """The record as the page reads it: without the plan (the figures are in the
    task's result already)."""
    if not fill:
        return None
    return {key: value for key, value in fill.items() if key != "plan"}
