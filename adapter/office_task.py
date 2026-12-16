"""The office agent as a background task of the adapter (E30 A8).

What the adapter adds around the engine (office_agent, task_report): its
settings, the request of a task, the work pack's file source on a box that has
both local rooms and ViVeSecBox drives, the model of a task, its progress, the
job's view and the name of a saved result. The run itself is
service._task_worker; nothing here changes what the engine computes: the
limits default to the engine's own, the method library, the rule extraction
and the recipes are the shipped ones, as in the harness.

The model of a task (SlotModel) waits for the adapter's heavy slot before each
model call and holds it only for that call: on the machine gate the call is
"task" work, so a chat on the box goes first, and between two calls another
heavy job may run.
"""
import os
import re
import sys
import threading
import time

import drivestore
import gpu_gate
import llm
import office_agent
import office_batch
import prose_task
import sample_fill
import scheduler
import tablestore
import task_report
import workpack

KIND = "office_task"
FORMATS = ("docx", "xlsx", "pptx", "pdf")
DEFAULT_RESULT_FOLDER = "agent_outputs"
DEFAULT_QUEUE_MAX = 3
# AK16 follow-up: the time of the report, the deck and the template phase, each
DEFAULT_PHASE_SECONDS = 900.0
DEFAULT_SUGGEST_SECONDS = 60.0
DEFAULT_QUESTION_ROUNDS = 2
MAX_ITEMS = 200
MAX_QUERY_CHARS = 4000
MAX_PARAMS = 20
MAX_PARAM_NAME = 64
MAX_PARAM_VALUE = 1000
MAX_TITLE_CHARS = 60
MAX_OFFSET_MINUTES = 14 * 60    # UTC-12:00 .. UTC+14:00
_ON = ("on", "true", "1", "yes")
_OFF = ("", "off", "false", "0", "no")
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]+')
# AK25: a model that writes its title field's label into it ("Title: Report", "Title Report")
_TITLE_LABEL = re.compile(r"^\s*(?:(?:title|titel|titre|c[ií]m)\s*[:\-\u2013\u2014]\s*|title\s+(?=\S))",
                          re.IGNORECASE)


def _warn(message):
    sys.stderr.write("[adapter] %s\n" % message)


# -- settings ------------------------------------------------------------------------

def _switch(raw):
    value = (raw or "").strip().lower()
    if value in _ON:
        return True
    if value not in _OFF:
        _warn("unknown ADAPTER_OFFICE_AGENT %r -> off" % raw)
    return False


def _number(env, name, default, low, high, kind=int):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = kind(raw)
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        _warn("%s=%r is not %s..%s -> %s" % (name, raw, low, high, default))
        return default
    return value


def _folder_name(raw):
    value = (raw or "").strip()
    if not value:
        return DEFAULT_RESULT_FOLDER
    try:
        name = drivestore.check_segment(value)
    except drivestore.StoreError:
        name = None
    if name is None or name.startswith("~$"):
        _warn("ADAPTER_TASK_RESULT_FOLDER=%r is not a plain folder name -> %s"
              % (raw, DEFAULT_RESULT_FOLDER))
        return DEFAULT_RESULT_FOLDER
    return name


def settings(env=None):
    """The office agent's settings; an unknown switch is off, an invalid
    number or folder name the default."""
    env = os.environ if env is None else env
    return {
        "enabled": _switch(env.get("ADAPTER_OFFICE_AGENT")),
        "result_folder": _folder_name(env.get("ADAPTER_TASK_RESULT_FOLDER")),
        "max_files": _number(env, "ADAPTER_TASK_MAX_FILES", workpack.DEFAULT_MAX_FILES, 1, 1000),
        "max_bytes": _number(env, "ADAPTER_TASK_MAX_BYTES", workpack.DEFAULT_MAX_BYTES,
                             1, 1024 * 1024 * 1024),
        "max_rows": _number(env, "ADAPTER_TASK_MAX_ROWS", workpack.DEFAULT_MAX_ROWS,
                            1, tablestore.DEFAULT_MAX_TOTAL_ROWS),
        "max_model_calls": _number(env, "ADAPTER_TASK_MAX_MODEL_CALLS",
                                   office_agent.DEFAULT_MAX_MODEL_CALLS, 2, 200),
        "max_seconds": _number(env, "ADAPTER_TASK_MAX_SECONDS",
                               office_agent.DEFAULT_MAX_SECONDS, 60.0, 14400.0, float),
        # AK16: one step, and one round of corrections, within the task's time
        "step_seconds": _number(env, "ADAPTER_TASK_STEP_SECONDS",
                                office_agent.DEFAULT_STEP_SECONDS, 60.0, 14400.0, float),
        "fix_seconds": _number(env, "ADAPTER_TASK_FIX_SECONDS",
                               office_agent.DEFAULT_FIX_SECONDS, 60.0, 14400.0, float),
        # AK16 follow-up: the phases after the calculation, each within its own time
        "report_seconds": _number(env, "ADAPTER_TASK_REPORT_SECONDS", DEFAULT_PHASE_SECONDS,
                                  60.0, 14400.0, float),
        "deck_seconds": _number(env, "ADAPTER_TASK_DECK_SECONDS", DEFAULT_PHASE_SECONDS,
                                60.0, 14400.0, float),
        "template_seconds": _number(env, "ADAPTER_TASK_TEMPLATE_SECONDS", DEFAULT_PHASE_SECONDS,
                                    60.0, 14400.0, float),
        "sql_timeout": _number(env, "ADAPTER_TASK_SQL_TIMEOUT",
                               tablestore.DEFAULT_SQL_TIMEOUT, 0.5, 120.0, float),
        "queue_max": _number(env, "ADAPTER_TASK_QUEUE_MAX", DEFAULT_QUEUE_MAX, 1, 20),
        # A8b: the time the classifier call of a chat message may take.
        "suggest_seconds": _number(env, "ADAPTER_TASK_SUGGEST_SECONDS", DEFAULT_SUGGEST_SECONDS,
                                   5.0, 600.0, float),
        # R-M13: after this many answered rounds a task no longer stops at a question.
        "question_rounds": _number(env, "ADAPTER_TASK_QUESTION_ROUNDS", DEFAULT_QUESTION_ROUNDS,
                                   1, 10),
        # R-K3: a selection over max_files runs in at most this many batches (1: never).
        "max_batches": _number(env, "ADAPTER_TASK_MAX_BATCHES", office_batch.DEFAULT_MAX_BATCHES,
                               1, 20),
    }


def pack_limits(conf):
    return workpack.Limits(max_files=conf["max_files"], max_bytes=conf["max_bytes"],
                           max_rows=conf["max_rows"])


def agent_limits(conf):
    return office_agent.Limits(max_model_calls=conf["max_model_calls"],
                               max_seconds=conf["max_seconds"],
                               step_seconds=conf.get("step_seconds",
                                                     office_agent.DEFAULT_STEP_SECONDS),
                               fix_seconds=conf.get("fix_seconds",
                                                    office_agent.DEFAULT_FIX_SECONDS))


def table_store(conf):
    return tablestore.TableStore(sql_timeout=conf["sql_timeout"])


# -- the request ---------------------------------------------------------------------

class RequestError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status

    def as_dict(self):
        return {"ok": False, "error": self.code, "message": str(self)}


def parse_request(body):
    """(items, params) of the `task` object of an /ui/ask body: the named
    folders and files (drive-absolute paths) and the task's parameters."""
    if not isinstance(body, dict):
        raise RequestError("invalid_task", "'task' must be an object")
    items = parse_items(body)
    if not items:
        raise RequestError("empty", "name at least one folder or file")
    return items, parse_params(body.get("params"))


def parse_items(body):
    """The `folders` and `files` of a body as one list of paths, perhaps empty."""
    items = []
    for key in ("folders", "files"):
        value = body.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise RequestError("invalid_task", "'%s' must be a list of paths" % key)
        items += [item.strip() for item in value if item.strip()]
    items = list(dict.fromkeys(items))
    if len(items) > MAX_ITEMS:
        raise RequestError("too_many_items", "at most %d folders and files" % MAX_ITEMS)
    return items


def parse_params(raw, allowed=None):
    """The parameters (or answers) of a task: names to plain values. With
    `allowed`, only those names are accepted (the open questions)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise RequestError("invalid_params", "the parameters must be an object")
    if len(raw) > MAX_PARAMS:
        raise RequestError("invalid_params", "at most %d parameters" % MAX_PARAMS)
    out = {}
    for key, value in raw.items():
        name = str(key).strip()
        if not name or len(name) > MAX_PARAM_NAME:
            raise RequestError("invalid_params", "a parameter name is empty or too long")
        if allowed is not None and name not in allowed:
            raise RequestError("unknown_question", "not an open question: %s" % name)
        if isinstance(value, str):
            value = value.strip()
            if not value or len(value) > MAX_PARAM_VALUE:
                raise RequestError("invalid_params", "the value of %s is empty or too long"
                                   % name)
        elif value is None or not isinstance(value, (bool, int, float)):
            raise RequestError("invalid_params", "the value of %s is not plain" % name)
        out[name] = value
    return out


def open_questions(result):
    return [question for question in (result or {}).get("questions") or []
            if question.get("status") == "open"]


def parse_run(body):
    """How a selection over the file limit runs (R-K3): {"run": "batches" | "first" |
    None, "types": [".pdf", ...]} from a start body's `run` and `types`. None: the
    box refuses a selection over the limit and says what it holds."""
    if not isinstance(body, dict):
        return {"run": None, "types": []}
    run = body.get("run")
    if run is not None and run not in office_batch.RUNS:
        raise RequestError("invalid_run", "'run' must be one of %s"
                           % ", ".join(office_batch.RUNS))
    try:
        types = office_batch.parse_types(body.get("types"))
    except ValueError as e:
        raise RequestError("invalid_types", str(e))
    return {"run": run, "types": types}


# -- the sample (E32) ----------------------------------------------------------------

MAX_PATH_CHARS = 4096
OUTPUT_TEMPLATE = "template"
OUTPUT_REPORT = "report"


def parse_template(body, base=None):
    """The sample role of a task request: {"sample": {"path": <drive-absolute
    file>} | {"library": <template id>}, "with_report": bool}, the keys a body
    leaves out taken from `base` (a refinement keeps its task's). `sample:
    null` drops it. A file is checked against the scope like the data and a
    library template against the caller's rooms (see service._task_queue)."""
    out = {key: value for key, value in (base or {}).items()
           if key in ("sample", "with_report")}
    if not isinstance(body, dict):
        return out
    if "sample" in body:
        raw = body["sample"]
        if raw is None:
            out.pop("sample", None)
        elif isinstance(raw, dict) and set(raw) == {"library"} and isinstance(raw["library"], str) \
                and raw["library"].strip() and len(raw["library"]) <= MAX_PATH_CHARS:
            out["sample"] = {"library": raw["library"].strip()}
        elif isinstance(raw, dict) and set(raw) == {"path"} and isinstance(raw["path"], str) \
                and raw["path"].strip() and len(raw["path"]) <= MAX_PATH_CHARS:
            out["sample"] = {"path": raw["path"].strip()}
        else:
            raise RequestError("invalid_sample",
                               "'sample' must be {\"path\": <file>} or {\"library\": <id>}")
    if "with_report" in body:
        if not isinstance(body["with_report"], bool):
            raise RequestError("invalid_task", "'with_report' must be true or false")
        out["with_report"] = body["with_report"]
    return out


def sample_path(request):
    return ((request or {}).get("sample") or {}).get("path")


def sample_library(request):
    """The id of the library template a task names as its sample, or None."""
    return ((request or {}).get("sample") or {}).get("library")


def sample_label(request):
    """What the log keeps of the sample: its path, or `library:<id>`."""
    library = sample_library(request)
    return sample_path(request) or ("library:%s" % library if library else None)


def suggest_sample(request, pack=None):
    """The sample the files of a task suggest (by name or folder), only for a
    request that names none: a suggestion the user confirms (S8) by naming it."""
    if sample_path(request) or sample_library(request):
        return None
    paths = [entry.get("path") for entry in (pack or {}).get("files") or []]
    return sample_fill.suggest(paths) if paths else (request or {}).get("suggested_sample")


def outputs(job):
    """What a finished task can be saved as: the filled sample (when it was
    filled), the own report (without a filled sample, or when asked for)."""
    request = job.get("request") or {}
    result = job.get("result") or {}
    if not result.get("report") or result.get("task_status") == EMPTY:
        # K1: an empty task's report only says why it has no result
        return []
    fill = result.get("template") or {}
    if fill.get("status") == sample_fill.FILLED:
        return [OUTPUT_TEMPLATE] + ([OUTPUT_REPORT] if request.get("with_report") else [])
    return [OUTPUT_REPORT]


def check_scope(items, req_scope):
    """Every named path must be plain and inside the request's scope: one that
    is not refuses the whole request, before any source is asked about it."""
    for item in items:
        if workpack.invalid(item):
            raise workpack.WorkPackError("invalid_path", "not a valid path: %r" % (item,),
                                         [{"path": str(item), "reason": "invalid"}], 400)
        if not req_scope.contains_path(workpack.corpus.norm(item)):
            raise workpack.WorkPackError("out_of_scope", "outside the request scope: %s" % item,
                                         [{"path": item, "reason": "out_of_scope"}], 403)


# -- the file source -----------------------------------------------------------------

class RoutedSource:
    """A work pack naming both local rooms (the box's store) and ViVeSecBox
    drives (ws-fs): every path goes to the side that holds it."""

    name = "store+ws-fs"

    def __init__(self, store_source, channel_source, holds):
        self.store_source = store_source
        self.channel_source = channel_source
        self.holds = holds

    def available(self):
        return True     # each side says so on its first call

    def _side(self, path):
        side = self.store_source if self.holds(path) else self.channel_source
        if side is None or not side.available():
            raise workpack.SourceUnavailable("the source of %s is not available" % path)
        return side

    def canonical(self, path):
        if workpack.invalid(path):
            return None
        side = self.store_source if self.holds(workpack.corpus.norm(path)) \
            else self.channel_source
        return side.canonical(path) if side is not None else None

    def kind(self, path):
        return self._side(path).kind(path)

    def list_files(self, folder):
        return self._side(folder).list_files(folder)

    def stat(self, path):
        return self._side(path).stat(path)

    def read(self, path):
        return self._side(path).read(path)


def source_for(items, store_source, channel_source, holds):
    """The source of a pack: the store or the channel when every named path
    is on one side, else both. `channel_source` is None where there is no
    ViVeSecBox drive to read (standalone, an unlinked local account)."""
    held = [holds(workpack.corpus.norm(item)) for item in items if not workpack.invalid(item)]
    if held and all(held) and store_source.available():
        return store_source
    if held and not any(held) and channel_source is not None:
        return channel_source
    return RoutedSource(store_source, channel_source, holds)


# -- the model -----------------------------------------------------------------------

class SlotModel:
    """The model of a task: each call waits for the heavy slot (`slot()`, a
    context manager yielding the slot's cancel event) and runs in it, alone on the
    model server (gpu_gate.exclusive, 34/1: the same task gives the same plan). A cancel
    of the task or of its waiting slot stops the engine at once:
    AgentError("cancelled") is not caught by the engine. AK16: the task's cancel event
    is the call's abort event (gpu_gate.abort_on): the wait for the slot or the GPU ends
    and a model call already running is cut, not waited for."""

    def __init__(self, slot, cancel, inner=None, on_call=None):
        self.slot = slot
        self.cancel = cancel
        self.inner = inner or office_agent.LlmModel()
        self.on_call = on_call

    def _cancelled(self):
        self.cancel.set()
        return office_agent.AgentError("cancelled", "the task was cancelled")

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None, think=None, images=None):
        if self.on_call is not None:
            self.on_call()
        if self.cancel.is_set():
            raise self._cancelled()
        extra = {"sampling": sampling} if sampling else {}
        if think is not None:
            extra["think"] = think
        if images:
            extra["images"] = images
        try:
            with gpu_gate.abort_on(self.cancel), self.slot() as slot_cancel, \
                    gpu_gate.exclusive():
                if slot_cancel.is_set() or self.cancel.is_set():
                    raise self._cancelled()
                reply = self.inner(system, user, history=history, num_predict=num_predict,
                                   timeout=timeout, **extra)
        except (scheduler.QueueCancelled, gpu_gate.Aborted, llm.GenerationCancelled):
            raise self._cancelled()
        except Exception:
            if self.cancel.is_set():
                raise self._cancelled()
            raise
        if slot_cancel.is_set():
            self.cancel.set()
        return reply


class Phase:
    """AK16 follow-up: a phase after the calculation (the report's editor, the deck, the
    template fill) within its own time. Used as a context manager: its model calls and the
    waits for the heavy slot and the GPU count in `seconds` (gpu_gate.within), and `stop`,
    the event to give SlotModel (and the deck renderer's client), is set when the time ends
    (`expired`) or the task is cancelled; a stop the slot itself raised cancels the task as
    before. Nothing is cut after the block."""

    TICK = 0.05

    def __init__(self, cancel, seconds, clock=time.monotonic):
        self.cancel = cancel
        self.seconds = float(seconds)
        self.clock = clock
        self.stop = threading.Event()
        self.expired = False
        self._until = None
        self._done = threading.Event()
        self._within = None

    def left(self):
        return max(0.0, self._until - self.clock()) if self._until is not None else self.seconds

    def timed_out(self):
        """For a handler of an error in the block: whether the time is up (the watcher may
        not have noticed yet, and the wait for the slot or the GPU ends at the same moment)."""
        return self.expired or (self._until is not None and self.clock() >= self._until)

    def __enter__(self):
        self._until = self.clock() + self.seconds
        self._within = gpu_gate.within(self.seconds)
        self._within.__enter__()
        threading.Thread(target=self._watch, name="task-phase", daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        return self._within.__exit__(*exc)

    def _watch(self):
        while not self._done.is_set():
            if self.cancel.is_set():
                self.stop.set()
                return
            if self.stop.is_set():
                self.cancel.set()
                return
            if self.clock() >= self._until and not self._done.is_set():
                self.expired = True
                self.stop.set()
                return
            self._done.wait(self.TICK)


def progress(task):
    """(phase, done, total, steps) of a running office_agent.Task: the role of
    its model call now and the state of its plan's steps."""
    call = task.calls[-1] if task.calls else {}
    steps = [{"name": step.get("name"), "title": step.get("title"),
              "status": step.get("status") or office_agent.STEP_PENDING}
             for step in (task.plan or {}).get("steps") or []]
    done = sum(1 for step in steps if step["status"] in (
        office_agent.STEP_DONE, office_agent.STEP_FAILED, office_agent.STEP_SKIPPED))
    return call.get("role") or "start", done, len(steps), steps


# -- the job -------------------------------------------------------------------------

EMPTY = "empty"


def outcome(result):
    """How a finished task ended, as the user sees it: the engine's status, but
    "empty" for a run that left no table (even one the engine calls done) unless its
    text was written from the documents (R-M16, prose_task), and for a text that could
    not be written."""
    status = result.get("status")
    if result.get("prose") == prose_task.PROSE_FAILED:
        return EMPTY
    if status in (office_agent.DONE, office_agent.PARTIAL, office_agent.FAILED) \
            and not result.get("tables") and result.get("prose") is not True:
        return EMPTY
    return status


def job_result(result, report, pack, fill=None):
    """What a finished task keeps: the engine's result description, the
    report description (the draft), the pack and the fill of its sample."""
    out = {"ok": True, "kind": KIND, "task_status": outcome(result),
           "questions": open_questions(result), "text": result.get("text"),
           "result": result, "report": report, "pack": pack.as_dict()}
    if fill is not None:
        out["template"] = fill
    return out


def log_summary(payload, code, pack=None, sample=None):
    """What the query log keeps of a task: never its text or figures. The
    sample counts among the sources."""
    payload = payload if isinstance(payload, dict) else {}
    result = payload.get("result") or {}
    sources = [entry.path for entry in pack.files] if pack is not None else []
    out = {"ok": bool(payload.get("ok")), "status": code,
           "task_status": payload.get("task_status"),
           "sources": sources + ([sample] if sample and sample not in sources else []),
           "model_calls": len(result.get("model_calls") or []),
           "sampling": result.get("sampling"),
           "retries": [{"role": call.get("role"), "step": call.get("step"),
                        "retry": call["retry"], "temperature": call.get("temperature"),
                        "seed": call.get("seed")}
                       for call in result.get("model_calls") or [] if call.get("retry")],
           "questions": len(payload.get("questions") or []),
           "error": payload.get("error")}
    if sample:
        fill = payload.get("template") or {}
        out.update(sample=sample, template=fill.get("status"))
    return out


def _shown_steps(steps, result):
    """The progress list of a job; a finished one with the titles of its result's steps
    (44/5, AF7 UC04 .60 "Összoglaló" 5/5: the list kept the planner's titles of the
    last progress, the engine's spelling check corrected only the result's)."""
    final = {step.get("name"): step.get("title")
             for step in (result or {}).get("steps") or ()
             if isinstance(step, dict) and isinstance(step.get("title"), str)
             and step["title"].strip()}
    return [dict(step, title=final[step.get("name")])
            if isinstance(step, dict) and step.get("name") in final else step
            for step in steps or ()]


def view(job, queue_position=None):
    """The caller's view of one task job."""
    request = job.get("request") or {}
    result = job.get("result") or {}
    return {"ok": True, "job_id": job.get("job_id"), "kind": KIND,
            "status": job.get("status"), "task_status": result.get("task_status"),
            "query": request.get("query"), "items": list(request.get("items") or []),
            "params": dict(request.get("params") or {}), "continues": request.get("continues"),
            "answered_by": job.get("task_answered_by"),
            "title": request.get("task_title"),
            "question_round": int(request.get("question_round") or 0),
            "question_limit": (result.get("result") or {}).get("question_limit"),
            "added_items": list(request.get("added_items") or []),
            "refines": request.get("refines"), "refined_by": job.get("task_refined_by"),
            "follows": request.get("follows"), "root_query": request.get("root_query"),
            "with_context": bool(request.get("context")),
            "created": job.get("created"), "started": job.get("started"),
            "finished": job.get("finished"), "error": job.get("error"),
            "message": result.get("message"),
            "progress_phase": job.get("progress_phase"),
            "progress_done": job.get("progress_done", 0),
            "progress_total": job.get("progress_total", 0),
            "batch": job.get("batch_index") or 0, "batches": job.get("batch_total") or 0,
            "run": request.get("run"), "types": list(request.get("types") or []),
            "selected_files": request.get("selected_files"),
            "steps": _shown_steps(job.get("task_steps"), result.get("result")),
            "cancel_requested": bool(job.get("cancel_requested")),
            "queue_position": queue_position,
            "questions": list(result.get("questions") or []),
            "text": result.get("text"), "draft": result.get("report"),
            "result": result.get("result"), "pack": result.get("pack"),
            "run_trace": result.get("run_trace"),
            "approved": job.get("task_approved"), "saves": list(job.get("task_saves") or []),
            "schedule_id": request.get("schedule_id"), "schedule": job.get("schedule_run"),
            "sample": request.get("sample"), "with_report": bool(request.get("with_report")),
            "suggested_sample": suggest_sample(request, result.get("pack")),
            "template": sample_fill.view(result.get("template")),
            "outputs": outputs(job)}


# -- the saved result ----------------------------------------------------------------

def parse_offset(raw):
    """The caller's UTC offset in minutes east of UTC (the browser's, R-Kö2), or None
    for a missing or impossible value: then the box's own local time names the file."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return None
    try:
        minutes = int(str(raw).strip())
    except ValueError:
        return None
    return minutes if -MAX_OFFSET_MINUTES <= minutes <= MAX_OFFSET_MINUTES else None


def local_time(now=None, offset=None):
    """The struct_time of `now` at the caller's UTC offset, else at the box's local time
    (TZ of the container; UTC when the installer set none)."""
    return task_report.local_time(now, offset)


def render(report, fmt, frame=None, offset=None, master=None, logo=None, slogan=""):
    """The report as a file: DOCX on the organisation's frame, PPTX on the slide
    master (the built-in look without one, with the organisation's `logo`), else XLSX
    (the colours and font of the Word `frame`, with the `logo`). The `slogan`, in the
    report's language, goes in the header of a DOCX or PDF without a frame and the band of
    the XLSX."""
    if fmt == "docx":
        return task_report.render_docx(report, frame=frame, offset=offset, logo=logo,
                                       slogan=slogan)
    if fmt == "pdf":
        return task_report.render_pdf(report, frame=frame, offset=offset, logo=logo,
                                      slogan=slogan)
    if fmt == "pptx":
        return task_report.render_pptx(report, master=master, offset=offset, logo=logo)
    return task_report.render_xlsx(report, offset=offset, frame=frame, logo=logo, slogan=slogan)


# Words a cut title must not end on: they lead into the word that was cut off (articles,
# conjunctions, prepositions; a Hungarian adjective such as "pontonkénti" wants its noun).
_DANGLING = frozenset((
    "a an the and or of for to in on with by from at as but "
    "az egy és vagy meg de hogy mint ill "
    "der die das ein eine und oder von für mit zu im am "
    "og eller af til med på en et").split())
_ADJECTIVE_END = re.compile(r"(?:\w{4,}i|\w{3,}[úűóő])$", re.IGNORECASE)
# a Hungarian dative/genitive ("változatának") and an ordinal ("3.") lead into their noun
_LEADS_ON = re.compile(r"(?:\w{4,}n[ae]k|\d+\.)$", re.IGNORECASE)


def _dangling(word):
    bare = word.strip(",;:()").casefold()
    if _LEADS_ON.match(bare):
        return True
    bare = bare.strip(".")
    return bool(bare) and (bare in _DANGLING or (
        len(bare) >= 6 and not bare[-1].isdigit() and bool(_ADJECTIVE_END.match(bare))))


def cut_title(text, limit):
    """`text` cut to `limit` characters at a word end (the whole text when it fits; a cut
    inside the only long word when no space is near enough). 48/7 (AH5): a cut text does
    not end on a word that wants the next one ("... a 2. és 3. változat pontonkénti"): such
    trailing words are dropped, unless that would leave less than a third of the limit."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit] == " ":
        cut = head
    else:
        space = head.rfind(" ")
        cut = head[:space] if space >= limit // 2 else head
        if cut is head:
            return head
    words = cut.split(" ")
    while len(words) > 1 and _dangling(words[-1]):
        words.pop()
    trimmed = " ".join(words)
    return trimmed if len(trimmed) >= limit // 3 else cut


def result_name(title, fmt, now=None, offset=None):
    """`YYYY-MM-DD HH-MM <title>.<fmt>`: a plain file name, the title cut at a word end;
    the time is the caller's local time when the request gave its UTC offset (with a
    dash: a bare "2023" reads as a year)."""
    stamp = time.strftime("%Y-%m-%d %H-%M", local_time(now, offset))
    title = _TITLE_LABEL.sub("", str(title or ""))
    short = cut_title(" ".join(_UNSAFE_NAME.sub(" ", title).split()), MAX_TITLE_CHARS)
    short = short.rstrip(" .").lstrip(". ")
    name = "%s %s.%s" % (stamp, short or "result", fmt)
    try:
        return drivestore.check_segment(name)
    except drivestore.StoreError:
        return "%s result.%s" % (stamp, fmt)


def numbered(name, attempt):
    """`name (n).ext` for the n-th free name."""
    if attempt <= 1:
        return name
    stem, dot, ext = name.rpartition(".")
    return "%s (%d).%s" % (stem, attempt, ext) if dot else "%s (%d)" % (name, attempt)
