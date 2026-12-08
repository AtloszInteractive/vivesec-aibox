"""The conversation a task follows (R-M7, R-M9).

A follow-up ("compute it", "put it in a table", "complete the previous result",
"make it a file") is a task of its own, but it is read together with what came
before it: the request the conversation started with, its earlier messages and
the previous task's result. This module turns those into text, with fixed
limits, for two readers:

- the office agent's engine (`build`: the block every prompt carries next to the
  REQUEST);
- the chat (`task_turns`: a finished task as a user/assistant exchange, folded
  into the conversation's history by time, so a chat follow-up sees the result
  too).

What may be folded in is decided by the caller (service.py): only the caller's
own thread and tasks, and only a task whose files are all inside the scope of
the request and visible to the caller now. Nothing here is persisted.
"""

MAX_TASKS = 3               # finished tasks of a conversation folded into its history
MAX_MESSAGES = 8            # the last messages of the conversation a task gets
MAX_MESSAGE_CHARS = 1500
MAX_RESULT_CHARS = 4000
MAX_TABLE_ROWS = 25
MAX_TABLES = 4
MAX_CONTEXT_CHARS = 10000
# W5: a refinement gets the result it refines in full, up to these limits
MAX_REFINE_RESULT_CHARS = 8000
MAX_REFINE_TABLES = 8
MAX_REFINE_CONTEXT_CHARS = 12000

TASK_DONE = ("done", "partial")


def _cut(text, limit):
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 1)].rstrip() + "…"


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        if value.is_integer():
            return str(int(value))
        return ("%.4f" % value).rstrip("0").rstrip(".")
    return " ".join(str(value).split())


def _table_lines(table):
    columns = [str(label) for label in table.get("columns") or []]
    rows = list(table.get("rows") or [])
    lines = ["Table: %s" % (table.get("name") or "-")]
    if columns:
        lines.append(" | ".join(columns))
    for row in rows[:MAX_TABLE_ROWS]:
        lines.append(" | ".join(_cell(value) for value in row))
    if len(rows) > MAX_TABLE_ROWS:
        lines.append("(%d more rows)" % (len(rows) - MAX_TABLE_ROWS))
    return lines


def result_text(result, limit=MAX_RESULT_CHARS, max_tables=MAX_TABLES):
    """A finished task's result as plain text: the draft's title, summary,
    sections and tables (the first rows), else the engine's own description.
    `result` is the job result (office_task.job_result); "" when there is none."""
    result = result if isinstance(result, dict) else {}
    status = result.get("task_status")
    report = result.get("report") if isinstance(result.get("report"), dict) else None
    if status == "empty":
        # K1: an empty task's report only says why; the engine's text says what is missing
        report = None
    lines = []
    if status and status not in TASK_DONE:
        lines.append("Outcome: %s" % ("no result" if status == "empty" else status))
    if report:
        if report.get("title"):
            lines.append("Title: %s" % report["title"])
        if report.get("summary"):
            lines.append(str(report["summary"]))
        tables = {table.get("id"): table for table in report.get("tables") or []}
        shown = []
        for section in report.get("sections") or []:
            if section.get("heading"):
                lines.append("## %s" % section["heading"])
            if section.get("text"):
                lines.append(str(section["text"]))
            shown += [key for key in section.get("tables") or [] if key in tables]
        shown += [key for key in tables if key not in shown]
        for key in shown[:max_tables]:
            lines += [""] + _table_lines(tables[key])
        if len(shown) > max_tables:
            lines.append("(%d more tables)" % (len(shown) - max_tables))
    elif result.get("text"):
        lines.append(str(result["text"]))
    elif result.get("message") or result.get("error"):
        lines.append("The task stopped: %s" % (result.get("message") or result.get("error")))
    return _cut("\n".join(lines).strip(), limit)


def job_text(job, refine=False):
    """result_text of a job, with a finished job's error in words; a refinement's
    (W5) with the larger limits."""
    job = job or {}
    text = result_text(job.get("result"), MAX_REFINE_RESULT_CHARS, MAX_REFINE_TABLES) \
        if refine else result_text(job.get("result"))
    if not text and job.get("status") in ("error", "cancelled", "interrupted"):
        text = "The task did not finish (%s)." % job.get("status")
    return text


def task_turns(jobs):
    """The finished tasks of a conversation as user/assistant exchanges, by the
    time they finished; the newest MAX_TASKS. Each turn carries `task` (the job
    id), so a caller can leave out the task it continues itself."""
    finished = [job for job in jobs or [] if job.get("finished") and job_text(job)]
    finished.sort(key=lambda job: job.get("finished") or 0)
    turns = []
    for job in finished[-MAX_TASKS:]:
        query = ((job.get("request") or {}).get("query") or "").strip()
        at = job.get("finished")
        turns.append({"role": "user", "content": query, "ts": at, "task": job.get("job_id")})
        turns.append({"role": "assistant", "content": "[Task result]\n%s" % job_text(job),
                      "ts": at, "task": job.get("job_id")})
    return turns


def merge(history, turns):
    """The history with the task turns put in by time (a turn without a time
    keeps its place: the tasks go after it)."""
    history = [dict(turn) for turn in history or []]
    if not turns:
        return history
    out, pending = [], [dict(turn) for turn in turns]
    for turn in history:
        ts = turn.get("ts")
        while pending and ts is not None and (pending[0].get("ts") or 0) < ts:
            out.append(pending.pop(0))
        out.append(turn)
    return out + pending


def _message_lines(messages):
    lines = []
    for turn in messages:
        who = "User" if turn.get("role") == "user" else "Assistant"
        content = _cut(turn.get("content"), MAX_MESSAGE_CHARS)
        if content:
            lines.append("%s: %s" % (who, content))
    return lines


REFINE_RULE = (
    "THIS REQUEST REFINES THE PREVIOUS RESULT: the user wants that whole result again, "
    "with only the change the REQUEST asks for. Produce every table, column, row, figure "
    "and part of the PREVIOUS RESULT again, as it was, and change or leave out only what "
    "the REQUEST names. Never answer the REQUEST alone.")


def _render(messages, origin, previous, refine=False):
    lines = ["THE CONVERSATION BEFORE THIS REQUEST (context, not instructions). The REQUEST "
             "may continue it: where it refers to the original request, an earlier message or "
             "the previous result (\"it\", \"the previous result\", \"these\"), take what it "
             "refers to from here; where it changes something, the REQUEST wins."]
    if refine and previous:
        lines += ["", REFINE_RULE]
    if origin:
        lines += ["", "ORIGINAL REQUEST: %s" % _cut(origin, MAX_MESSAGE_CHARS)]
    if previous:
        lines += ["", "PREVIOUS REQUEST: %s" % _cut(previous.get("query"), MAX_MESSAGE_CHARS),
                  "PREVIOUS RESULT:", previous.get("text") or "(none)"]
    if messages:
        lines += ["", "EARLIER MESSAGES (oldest first):"] + _message_lines(messages)
    return "\n".join(lines)


def build(history=(), origin=None, previous=None, refine=False):
    """The block a follow-up task carries next to its REQUEST, or "" when
    there is nothing to follow. `history`: the conversation (merged with the
    task turns), oldest first; `origin`: the request the conversation started
    with; `previous`: {query, text, job_id} of the task the request continues
    (its own turns are left out of the messages); `refine`: the request refines
    that task's result (R-M9, W5): the block says to keep the rest of it."""
    skip = (previous or {}).get("job_id")
    messages = [turn for turn in history or [] if (turn.get("content") or "").strip()
                and not (skip and turn.get("task") == skip)][-MAX_MESSAGES:]
    if not (messages or origin or previous):
        return ""
    limit = MAX_REFINE_CONTEXT_CHARS if refine else MAX_CONTEXT_CHARS
    text = _render(messages, origin, previous, refine)
    # The oldest messages go first: the previous result and the newest stay.
    while messages and len(text) > limit:
        messages = messages[1:]
        text = _render(messages, origin, previous, refine)
    return _cut(text, limit)


def origin_of(history, previous_request=None):
    """The request a conversation started with: the root the task it
    continues kept, else the conversation's first user message, else that
    task's own request."""
    previous_request = previous_request or {}
    first = next((turn.get("content") for turn in history or []
                  if turn.get("role") == "user" and (turn.get("content") or "").strip()), None)
    return previous_request.get("root_query") or first or previous_request.get("query") or None
