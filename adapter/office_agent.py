"""Planner and table analyst of the office agent (A4).

A task is a request over a work pack (workpack.py) whose tables are loaded
into the task's table engine (tablestore.py). The model never computes a
number; it plans and writes SQL, the engine computes:

1. the planner reads the request, the pack's description and the documents'
   text, and answers with a plan in JSON: calculation steps, each one SELECT
   whose result the engine stores as a table named after the step; the steps
   marked as output are the tables of the result;
2. the table analyst writes the SELECT of one step at a time. When the engine
   refuses it, the analyst sees the error and corrects it, a few times at
   most; a query that returns no rows from tables that have rows is shown
   back once as well;
3. a step that cannot be computed fails, and every step built on it is
   skipped; the steps that do not depend on it still run.

Rule sources and the method library (A5). Before planning, the extractor
(office_extract.py) lists the parameters, rules and records the documents
state, each with a verbatim quote the code checks in the source; the kept ones
are the table document_rules. A selector call chooses the methods of the
library (office_methods.py) that fit the task from its catalog, the request
and the pack, whatever words the request uses; the methods whose keywords the
request's words match are a hint to it and join its choice. The planner sees
the catalog and the full text of the chosen methods, and names the methods it
follows; the analyst gets their text. A rule comes
from, in this order: the documents, the request and its parameters, the
method library, and only then a question to the user. The plan states the
task's constant inputs (a reference date, an exchange rate, an hourly rate)
as parameters, which the engine stores in the table task_parameters (the
caller's `params` win over the plan's). A question is asked only when no
source decides and the choice changes the numbers: with ask="stop" the task
stops before computing and returns the questions (status `question`; the
answers come back as `params` under the questions' names); with
ask="assume" it goes on with the planner's default and reports the question
as open. The questions the user answered in earlier runs (`answered`: their
text and answer) go to the planner as decided; a question the plan asks again
in the same words takes the earlier answer instead of stopping (R-M13).

Tested recipes (office_recipes.py). Before planning, a chosen method that
carries a recipe is bound: the binder names the pack's tables and columns for
the recipe's roles, the engine checks the binding and runs the recipe's tested
SQL. The recipe's output tables (its steps with an output spec) are tables of
the result as the engine computed them: the code takes every row with the
spec's columns, the model never copies, filters or rounds them. The planner,
the analyst and the controller get the recipe's tables as final figures, and
the plan builds on them only the outputs they do not hold (a ranking, the
items breaking a threshold); its steps may be none at all. The method's rules
and SQL hints are left out; a plan whose steps read the recipe's source tables, or
whose needs name no table, is asked again once, and a control that compares
only the recipe's tables is skipped: the recipe's own checks have passed on
them. A binding that leaves an input or a role out is shown back to the binder
once before it runs; a further source of an input that binds none of its
required roles is dropped. A role the pack lacks leaves the recipe out: the
task goes on with the free plan, the role is an input no source holds (see
below); a recipe that does not fit, or whose binding stays wrong after
one correction, leaves the task to the free plan. A decisive role (optional,
but the figures depend on it) the binding leaves null in a source is shown back
once more; still null, the recipe does not run: with ask="stop" the task asks
for it before planning (status `question`, the binder's question in the
request's language), otherwise, or when the caller answered and the binding
still lacks it, it is an input no source holds.

The task is bounded by the number of model calls and its run time, and can be
cancelled; when a bound is reached the steps done so far are kept and the result
is partial. AK16: the run time counts the waits for the heavy slot and the GPU
(gpu_gate.within), one step and one round of corrections have bounds of their own
inside it (Limits.step_seconds, fix_seconds; a stop as time_limit naming the bound),
the work between model calls stops at checkpoints, and a cancel cuts the model call
under way (gpu_gate.abort_on), not only the next one.

Inputs and controls (the A6 checks, brought forward). The plan names, before
its steps, the input every figure is computed from and where it is
(table.column, a document or a parameter). An input the pack lacks (no source
given, or a column of a known table that does not exist) does not stop the
task (K1): it is an open point (kind `missing_input`), every later prompt
names it with the rule that nothing stands in for it (a column that needs it
stays empty), the steps run, and the result is partial (data_missing) with
what could be computed. The plan also lists controls: rules one query can
test on the results (the parts add up to the whole, a summary equals its
detail, every input row is used or listed as left out, keys without a pair
are listed, a control total agrees). After the steps the controller writes
each control as a query returning the rows that break it; when one fails, the
reviewer sees those rows and corrects a step (recomputed with every step built
on it) or the control, a few rounds at most. A control that still fails stops
the task with its rule (check_failed): the tables are kept, but the result is
partial, never silently wrong.

Summary rows (R-K2). The pack's tables are loaded without the files' own
subtotal, total and group heading rows (tablestore `summaries`); the pack
description names the table that holds them. After the steps the engine adds a
control of its own for every table with a file total row: its data rows add up
to that total (one SQL query, no model). When it fails the result is partial
(check_failed).

Content checks (R-K6, task_checks.py). A passed control counts only on the rows its
query tested: when its rule names a result column that is empty in some rows, it
fails on them, and the reviewer sees them; a control that tested no row of the
result is "vacuous". When a plan control could not be run, or none tested a row,
the result is partial (unverified). After the run the engine checks what the result
holds: the request's period is in the source tables' dates, no output column of the
plan is empty in every row, no output has twice the rows of all the sources; a
failure leaves the result partial (incomplete). A plan whose needs the pack seems to
lack is shown back to the planner once before they count as missing.

Repeated rows (AJ2, repeated_rows.py). Every query's result is compared with the rows
of the base tables it was derived from: identical rows the sources hold fewer times
than the result (a UNION ALL over overlapping tables, the same list twice) are taken
out by the engine before a later step reads the table, on every path (a retry, a
correction); the result says so in a control of its own. Rows that repeat one source
row but differ in a column (a join matching two rules) are shown to the analyst once;
the same item held once by each of two files is a failed control (one file may
restate the other), never removed by the code.

Partial results (K1). When no output step could be computed, the steps that were
(intermediate tables) are the result's tables, marked `working`, so the user sees what
the engine computed and why the rest is missing; with none the result is failed and
names its reason. W3: a plan with no steps that asks a question or names a need no
source holds is the planner's answer (the task stops at its questions), not a broken
plan. When inputs no source holds left the result without a single row
and the task may ask (ask="stop", no sample, no text the box writes), it asks instead,
once: one open question (kind `missing_input`) naming what the files lack, "which data
did you mean, or which file holds it?". Answered, or past the question rounds, it ends
as above.

The result description (`run`) holds the output tables (the recipes' first,
origin "recipe", with the column keys and display formats of their spec; then
the plan's, origin "plan", with the column names of the query; a plan output
that copies a recipe's table, perhaps rounded or with fewer columns, is left
out and listed in `copies_left_out`, or, in an order of its own, kept as a
ranking, origin "recipe_view", its figures taken from the recipe's table), the
plan, every step with its SQL, the methods followed, the
parameters, the extracted rules, the questions, the engine's trace, the pack's
sources (tables and documents) and the model calls with their time.
task_report.py turns it into the report (A7).

The model is a callable `model(system, user, history=None, num_predict=None,
timeout=None)` returning the reply text (or {"content", "tokens"}). The
default `LlmModel` goes through llm.py without streaming, as background work
behind the GPU gate, so a chat on the box goes first. Tests pass scripted
replies. A call may also get `sampling` (a retry of a looping reply) and `think`
(ADAPTER_TASK_THINK_LEVEL for its role); neither is passed while unused.

Stdlib only.
"""
import contextlib
import datetime
import difflib
import json
import os
import re
import socket
import threading
import time
import unicodedata
import urllib.error

import answer_guard
import company_names
import compliance_guard
import document_fields
import document_points
import delivered_checks
import field_checks
import gpu_gate
import group_checks
import identifier_forms
import item_checks
import latest_records
import publication_checks
import tolerance_checks
import llm
import office_extract
import office_methods
import office_recipes
import offer_lookup
import period_checks
import point_matrix
import reasoning_regen
import repeated_rows
import renewed_items
import returns_checks
import requirement_register
import source_instruction
import secondary_source
import spelling
import sql_repair
import task_checks
import task_figures
import task_report
import uniform_checks
import overlap_checks
import value_compare
import verdict_checks
import window_checks
from tablestore import FUNCTION_HELP, ROW_COLUMN, TableError, clean_name
from tablestore import to_date as tablestore_date

DEFAULT_MAX_MODEL_CALLS = 40
DEFAULT_MAX_SECONDS = 1800.0
# AK16 (test 21: a task stood 53 minutes in "Correcting a step"): the time of one step
# (its queries and their corrections) and of one round of corrections (the reviewer's
# call and the steps it recomputes), the waits for the model included; past it the task
# stops as time_limit with what it has (partial). The task's own limit stays the outer one.
DEFAULT_STEP_SECONDS = 900.0
DEFAULT_FIX_SECONDS = 900.0
DEFAULT_MAX_STEPS = 14
DEFAULT_SQL_ATTEMPTS = 4        # the first query and three corrections
PLAN_ATTEMPTS = 2
# The planner's empty steps list (parse_plan): what the retry is told
EMPTY_STEPS = ('the plan has an empty "steps" list: plan at least one step over the tables, '
               'and name under not_covered the parts of the request no table answers')
BIND_ATTEMPTS = 2           # the binding of a recipe: the first reply and a correction
MAX_RECIPES = 2             # recipes run for one task, of the methods chosen for it
MAX_CHOSEN = 3              # methods the selector may choose for one task
SELECT_NUM_PREDICT = 512
RECIPE_SAMPLE_ROWS = 3
COPY_CHECK_ROWS = 20000     # a plan output this long is not compared with the recipes' tables
MODEL_TIMEOUT = 600.0
RESPELL_CUTOFF = 0.85       # how close a misspelt name must be to be corrected silently
RESPELL_MIN_CHARS = 5
RESPELL_ROUNDS = 3
MODEL_TRIES = 2
MODEL_RETRY_SECONDS = 5.0
# A model runner that crashed (on the Spark under memory pressure, UC04 .51: "model runner
# has unexpectedly stopped", "an error was encountered while running the model: unexpected
# EOF") is loaded again by the model server: a longer pause and one try more, so a single
# step's crash does not end the task without a result.
RUNNER_CRASH_ERRORS = ("model runner has unexpectedly stopped",
                       "error was encountered while running the model")
RUNNER_TRIES = 3
RUNNER_RETRY_SECONDS = 30.0
# the model server stops a reply caught in a loop; the same call at the same
# temperature tends to loop again: it is asked again once with llm.repeat_retry_sampling
# (.51: 0.3 at another fixed seed, was 0.7) and llm.REPEAT_RETRY_RULE
REPEAT_LIMIT_ERROR = "repeat limit"
PLAN_NUM_PREDICT = 4096
# A plan cut at PLAN_NUM_PREDICT is asked again once, the same prompt with this budget
# (X26: UC14's plan of a 12-requirement matrix needed more; the "shorter plan" retry
# lost the requirements from the step's task). A second cut gets PLAN_CUT_AGAIN.
PLAN_CUT_NUM_PREDICT = 8192
PLAN_CUT_AGAIN = (
    "\n\nYOUR LAST PLAN WAS CUT OFF at the length limit and could not be used. Write a shorter "
    "plan: fewer steps (merge small ones), each task in two or three sentences, short "
    "assumptions, and no text outside the one JSON object. A task does not list the items "
    "of a coded list (requirement codes, clause numbers) or their verdicts one by one: it "
    "names the table the items come from.")
SQL_NUM_PREDICT = 3072
# a query cut at SQL_NUM_PREDICT (a long literal matrix) is asked again with this budget
SQL_CUT_NUM_PREDICT = 6144
# SQLite's syntax errors: the ones sql_repair.repair() may correct without the model
SQL_SYNTAX_ERROR = re.compile(r"syntax error|should come after|incomplete input",
                              re.IGNORECASE)
# X26: an output step whose rows name no source though the request asks for one (UC14:
# KOV-04..12 written as "no commitment" from one template, with no document read) is
# asked once to look each row up; what stays empty the content_source_* control marks
SOURCE_GAP_NAMES = 30
SOURCE_GAP_AGAIN = (
    "The query ran, but its column %s names no source in %d of its %d rows: %s. A row "
    "without a source is not a result. Keep every row. For each of these rows look up in the "
    "DOCUMENT TEXTS what the documents say about it (its own commitment, figure or clause) "
    "and write that, with the document and the point it stands in as its source; judge it "
    "from that text alone. Write \"no commitment\" or \"missing\" only where no document says "
    "anything about it, and leave its source empty then. Do not give many rows one shared "
    "wording. Reply with the whole query as {\"sql\": \"...\"}; if every row is right as it "
    "is, reply with the same query.")
# AJ7 (test 20, 36 documents of 12 data sheets): the analyst rebuilt the sheets' dates
# (10/03/2027, 2027.03.10., "2027. március 10.") with substr() and CASE; the ones it got
# wrong were no date, and their rows fell out of the 90-day filter without a word. A
# query that passes a date the engine cannot read, or writes one that is none, is asked
# once more with the values.
UNREAD_DATES_AGAIN = (
    "The query ran, but these values are no date the engine can read: %s. A row whose "
    "date is unread drops out of every date filter and calculation, so the result misses "
    "it. Read each date written as text with to_date(column) (it reads 2027-03-10, "
    "2027.03.10., 10/03/2027, 10.03.2027, '2027. március 10.' and '10 March 2027'), and "
    "never rebuild a date with substr(), replace() or CASE. Keep every row of the inputs "
    "whose date can be read. Reply with the whole query as {\"sql\": \"...\"}.")
# 53/1 (AK3, test 21: calibration): "±0,05 mm" read with CAST(REPLACE(...) AS REAL) is 0,
# and every measuring point came out of tolerance. A CAST that reads a figure written as
# text otherwise than norm_value() does is asked about once; the same query back keeps it.
UNREAD_NUMBERS_AGAIN = (
    "The query ran, but its CAST reads these values as other numbers than they write: %s "
    "(a decimal comma, a sign, a currency or a unit, a thousands separator: CAST('0,05' AS "
    "REAL) is 0). Read a figure written as text with norm_value(column) (it reads '±0,05 mm' "
    "as 0.05, '+23 V' as 23, '18.000 Ft' as 18000, 'USD 19' as 19), never with CAST or "
    "replace(), and compute every comparison and sum from it. If the casts are right, reply "
    "with the same query; otherwise reply with the whole corrected query as "
    "{\"sql\": \"...\"}.")


def _figure_text(value):
    if isinstance(value, float) and value.is_integer() and abs(value) < 2 ** 53:
        value = int(value)
    return "NULL" if value is None else str(value)


def _unread_number(value, reads):
    """54/5 (AL6): a value the CAST misread, with what the CAST gave beside what it
    writes ("'HUF 8,000.00' (the CAST gives 800000, it writes 8000)"): named alone, the
    model judged its replace() chain right and sent the same query back."""
    read = (reads or {}).get(value)
    if not read or len(read) != 2:
        return "'%s'" % value
    return "'%s' (the CAST gives %s, it writes %s)" % (value, _figure_text(read[0]),
                                                      _figure_text(read[1]))


# AJ7: a step's row count against the source tables it reads, asked once; the same query
# back confirms it.
ROWS_REPEATED_AGAIN = (
    "The query ran, but it returns %d rows, more than its %d source tables hold together "
    "(%d rows): a join repeats rows (each row of one table joined to every row of another "
    "with the same key). Join on a key that pairs one row with one row (for items written "
    "as label/value rows, pair each item's rows by the item's name in the label), or read "
    "each item from one row. If every row is right, reply with the same query; otherwise "
    "reply with the corrected one, as {\"sql\": \"...\"}.")
ROW_PER_FILE_AGAIN = (
    "The query ran, but it returns %d rows, one for each of its %d files, though the files' "
    "tables hold %d rows: a file (a data sheet, a form) may hold several items (documents, "
    "lines, entries), and each item is a row of its own. Keep one row per item unless the "
    "task asks for one row per file. If one row per file is right, reply with the same "
    "query; otherwise reply with the corrected one, as {\"sql\": \"...\"}.")
# The box's date (AJ7: "which documents expire within 90 days" counted from the date a
# form was filled in): every prompt names it, as the day relative periods count from.
TODAY_LINE = (
    "TODAY: %s (the box's date). A period the request counts from now (the next 90 "
    "days, within a month, expired, overdue, this year) counts from today, unless the "
    "request names another date. A date the documents write (when a form was filled in, "
    "printed or signed) is not today. A step that needs today reads it from the "
    "parameters: list it there as today, with source \"box\" and the date as its value.")
# AL8 (.69, O1 EN: two documents expiring in July and September in a list of the next 90
# days): the window the request names, computed by the engine, and checked on the rows
WINDOW_LINE = (
    "WINDOW: the request's period \"%s\" runs from %s to %s (computed by the engine from "
    "TODAY). A row whose date lies after %s is outside it and is left out of the result.")
# AJ2: a query that repeats rows of its sources (a UNION ALL over tables that hold the
# same rows, a join matching two rules of one item); identical repeats the engine takes
# out itself (repeated_rows.py), these differ in a column and are asked about once
REPEATED_AGAIN = (
    "The query ran, but it repeats rows of the tables it reads: %s. Each row of a source "
    "is one item and is one row of the result: a UNION ALL over tables that hold the same "
    "rows, or a join that matches an item more than once (two rules, rates or limits of "
    "the same kind), repeats it. Correct the query so that each item is one row (join on "
    "the key that picks the one matching rule). If one row for each match is what the step "
    "asks for, reply with the same query. Reply as {\"sql\": \"...\"}.")
# With the model's thinking on (ADAPTER_THINK=on) the reasoning comes out of the
# same num_predict: it gets a budget of its own on top of the answer's. A SQL step
# often reasons for 10k tokens: 8192 left about one call in five with no answer.
THINK_NUM_PREDICT = 16384
# A thinking level of its own for some calls of a task (ADAPTER_TASK_THINK_LEVEL), on top of
# the global ADAPTER_THINK / ADAPTER_THINK_LEVEL of every other call: the roles in
# ADAPTER_TASK_THINK_ROLES ("sql_retry": an SQL step's second and later attempts). Empty or
# an unknown level: no call of its own, the global value everywhere (the measured state).
# "off" is sent as think:false (to qwen4 the string "off" is its default level).
TASK_THINK_LEVELS = {"off": False, "low": "low", "medium": "medium", "high": "high",
                     "xhigh": "xhigh", "max": "max"}
TASK_THINK_ROLE_NAMES = ("extract", "select", "bind", "plan", "sql", "sql_retry", "check", "fix")
TASK_THINK_DEFAULT_ROLES = ("plan", "fix", "sql_retry")


def _task_think_level(raw):
    level = (raw or "").strip().lower()
    return level if level in TASK_THINK_LEVELS else ""


def _task_think_roles(raw):
    if raw is None or not raw.strip():
        return frozenset(TASK_THINK_DEFAULT_ROLES)
    return frozenset(role for role in (part.strip().lower() for part in raw.split(","))
                     if role in TASK_THINK_ROLE_NAMES)


TASK_THINK_LEVEL = _task_think_level(os.environ.get("ADAPTER_TASK_THINK_LEVEL", ""))
TASK_THINK_ROLES = _task_think_roles(os.environ.get("ADAPTER_TASK_THINK_ROLES"))


def task_think(role, retry=False):
    """The think value of a task's model call (False or a level name), None for the
    global one."""
    if not TASK_THINK_LEVEL:
        return None
    if role in TASK_THINK_ROLES or (retry and role + "_retry" in TASK_THINK_ROLES):
        return TASK_THINK_LEVELS[TASK_THINK_LEVEL]
    return None


TEXT_FILE_CHARS = 6000
TEXT_TOTAL_CHARS = 20000
# The planner alone may read more of the documents (ADAPTER_TASK_PLAN_TEXT_*): every other
# call keeps the budget above, and the SQL corrections resend whole earlier prompts.
# ~2.1 characters a token: 100000 characters with the plan's retry (its own reply in the
# history and a new one) stay under a num_ctx of 65536.
PLAN_TEXT_MAX_CHARS = 100000
# The planner's own default (task_text measurement 2026-12-05: on documents past the shared
# budget the planner saw the text the task works from and answered better, at the same time).
PLAN_TEXT_FILE_DEFAULT = 20000
PLAN_TEXT_TOTAL_DEFAULT = 100000


def _env_chars(name, default, cap=PLAN_TEXT_MAX_CHARS):
    """A positive character budget from the environment, at most `cap`; anything else
    is the default."""
    try:
        value = int((os.environ.get(name) or "").strip())
    except ValueError:
        return default
    return min(value, cap) if value > 0 else default


PLAN_TEXT_FILE_CHARS = _env_chars("ADAPTER_TASK_PLAN_TEXT_FILE_CHARS", PLAN_TEXT_FILE_DEFAULT)
PLAN_TEXT_TOTAL_CHARS = _env_chars("ADAPTER_TASK_PLAN_TEXT_TOTAL_CHARS", PLAN_TEXT_TOTAL_DEFAULT)
SAMPLE_ROWS = 3
TASK_TABLE_ROWS = 80        # the rule and parameter tables are shown in full up to this
MAX_NAME_CHARS = 40
MAX_PARAMETERS = 12
MAX_QUESTIONS = 5
MAX_NEEDS = 30
MAX_CONTROLS = 8
CHECK_ROUNDS = 2            # rounds of corrections after a control fails
CHECK_ATTEMPTS = 2          # writing the controls' queries: the first reply and a correction
CHECK_NUM_PREDICT = 4096
CHECK_SAMPLE_ROWS = 5
CHECK_PREFIX = "check_"
NEED_CUTOFF = 0.85          # how close a named column must be to an existing one
# A filter the planner writes after a column it needs: `t.c WHERE month = '09'`.
NEED_CONDITION = re.compile(r"\s+(?:where|when|like|between|is\s+(?:not\s+)?null|in\s*\()"
                            r".*|\s*(?:[=<>]|!=).*", re.IGNORECASE | re.DOTALL)
FILE_SUFFIXES = frozenset(("xlsx", "xlsm", "xls", "csv", "docx", "doc", "pdf", "txt", "md"))
PARAMS_TABLE = "task_parameters"
PARAM_COLUMNS = ["name", "value", "value_text", "unit", "source", "quote"]
PARAM_SOURCES = ("request", "document", "method", "answer", "user", "default", "assumption",
                 "box")
# A plan output column the analyst lists under "percent" holds a fraction (0.08 = 8%);
# one whose values do not read as one kind of share is not formatted (Q7).
PERCENT_FORMAT = "percent:1"
# The assumption a parameter whose quote is not found gets; task_report words it.
UNVERIFIED_NOTE = "%s: the value could not be found in the request or the documents"

ASK_STOP = "stop"
ASK_ASSUME = "assume"
# A scheduled run (F2): nobody is there to answer, so a question with a default is
# assumed; one without a default still stops the run.
ASK_UNATTENDED = "unattended"

DONE = "done"
PARTIAL = "partial"
FAILED = "failed"
QUESTION = "question"

STEP_PENDING = "pending"
STEP_DONE = "done"
STEP_FAILED = "failed"
STEP_SKIPPED = "skipped"
# 46/3: a stop after which the engine builds nothing more (the run was cut, not judged)
_HARD_STOPS = ("cancelled", "model_call_limit", "model_error", "model_timeout", "model_context",
               "model_off", "plan_invalid", "time_limit")

CHECK_PASSED = "passed"
CHECK_FAILED = "failed"
CHECK_ERROR = "error"
CHECK_SKIPPED = "skipped"
# R-K6: a control that passed without testing a row of the result
CHECK_VACUOUS = "vacuous"

SELECTOR = (
    "You choose, from the method library of an office agent, the methods that fit a task. "
    "A method fits when what it computes is what the request asks for and the work pack "
    "holds the data it reads, whatever words the request uses and whatever the tables and "
    "columns are called. Choose at most {max} methods, the best fitting first; choose none "
    "when none fits. Words of the request that match a method's keywords are only a hint. "
    "Reply with one JSON object: {\"methods\": [\"<id alone, without its version>\"], "
    "\"why\": \"<one sentence>\"}.")

PLANNER = (
    "You are the planner of an office agent. A user asks for a calculation over the files "
    "of a work pack: spreadsheets loaded as SQL tables, and documents given as text. You do "
    "not compute anything; you plan the steps. Each step is ONE SQL query over the tables and "
    "the results of earlier steps; a table analyst writes the query from your task "
    "description, and the result is stored as a table named after the step.\n"
    "How to plan:\n"
    "- One output step for every table the request asks for (a breakdown, a summary, a list "
    "of exceptions, a ranking, a control total), in the order the request names them. An "
    "output step has a short title in {lang}. A breakdown the request asks to see is an "
    "output itself, even when other outputs are built on it.\n"
    "- A step's name is the name of its result table: refer to earlier results only by step "
    "names, never by other table names.\n"
    "- Add intermediate steps when several outputs share a base (cleaned rows, joined data, "
    "per-item figures): compute it once, then build the outputs on it.\n"
    "- Take the rules of the calculation from these sources, in this order: (1) the "
    "documents of the pack{rules_table}; (2) the request and its parameters; "
    "{methods_source}only when none of them decides and the choice changes the numbers: "
    "a question under questions, with the answer you would assume as its default. Quote the "
    "rule (formula, rate, threshold, exclusion) in the task of the step that applies it. A "
    "choice that does not change the numbers is an assumption, not a question. Ask only "
    "what blocks the calculation: a value the request states (a reference date, a period, a "
    "threshold) is the one to use, never an alternative to ask about, and a document's own "
    "words decide what they mean (a validity that is indefinite or open-ended never "
    "expires). When the request or a document decides a question, or makes one answer its "
    "plain reading, still list it, with that answer as its default and under basis the exact "
    "words that state it: the engine computes with it and the report says so. A question "
    "never asks the user to upload, attach, paste or copy a file or a text: the files are on "
    "the box. Name the document or record that is missing, and the user adds it from the "
    "box. Address the user formally (in Hungarian magázva, never tegezve). Never ask what "
    "the tables, the documents or the engine's facts (dated validity) hold or a step can "
    "compute from them: who holds a role or an item, which evidence a person presented, "
    "its dates, whether it is valid, expired, expires within the period, verified or "
    "missing. Those are findings: a step reads them and marks what is missing, expired, "
    "expiring or unverified. Clarifying questions the request asks you to write are part "
    "of the result, never questions under questions. A commitment that differs from its "
    "requirement (fewer items, a longer deadline, a shorter warranty, an exception that "
    "narrows it) is a finding, a deviation: whether to accept it or ask the bidder is the "
    "reader's decision, written among the result's clarifying questions, never asked "
    "under questions. The options of a question are the "
    "values the sources hold, as written; an answer \"none of these\" (or the user's own "
    "words) means that no option holds.\n"
    "{methods_rule}"
    "- List under parameters every constant input of the task that is not in a table: a "
    "reference date, an exchange rate, an hourly rate, a tax rate, a threshold, with its "
    "value, unit, source (request, document{methods_param}) and the exact words that state "
    "it. The engine stores them in the table task_parameters; the steps read them from it. "
    "A question's answer is stored there under the question's name. What the user answered "
    "(ANSWERED QUESTIONS) is decided: never ask it again, neither in other words nor under "
    "another name; take the answer as the rule.\n"
    "- When rows must be left out (duplicates, impossible values, missing keys), add a step "
    "that lists them with their source row (_row), their identifying columns and the "
    "reason, and compute from the remaining rows. _row is unique: a duplicate is a row whose "
    "other values repeat another row's.\n"
    "- A breakdown, ranking or total per key (a lot, a code, a partner, a category) has no "
    "group of the rows whose key is empty: they belong to no key, so the groups leave them "
    "out (the engine reports how many they are), and they never take the name or the "
    "attributes of another key.\n"
    "- A rank column (rank, order, Sorrend) is by the value the request ranks by, highest "
    "first, rows of the same value sharing one rank (RANK() OVER (ORDER BY value DESC)); a "
    "total row (Összesen, Összeg, Végösszeg, Total, Gesamt, I alt, Összeredmény) gets no rank "
    "and is not counted in the ranking.\n"
    "- A breakdown by a text column (a reason, a category, a status) groups by its values "
    "as the table writes them; the plan never sorts them into groups or labels of its own "
    "unless the request names the groups.\n"
    "- An output table that lists items or source rows carries their identifying and "
    "descriptive columns (codes, names, dates, partner, currency) and the input values its "
    "figures come from (e.g. both periods' amounts next to their difference), so every row "
    "can be checked. A list of exceptions carries the amount at stake as a number.\n"
    "- An output with one row per item of a coded list (requirement codes, clause or point "
    "numbers) reads the items from the table or document that lists them and keeps every "
    "one. Its task names that table and what each row holds; it never lists the items, "
    "their commitments or their verdicts one by one: the analyst writes each row's own "
    "commitment and source from the documents.\n"
    "- Write each task precisely: what one row of the result is, every column with its "
    "formula and unit, the filters and joins, and the order of the rows. Use the table and "
    "column names as listed. A column holds what its header names: a column of questions, "
    "proposals or reasons holds their text, never a yes or no; a yes/no column is headed as "
    "a question (\"Mentioned in the letter?\").\n"
    "- A source column listed with no header in the file is named by its place (\"column R\"), "
    "never by a meaning of your own. A title or a column header that promises a trend or a "
    "time series (monthly, trend, over time) is written only over rows with a period column "
    "(a month, a date); without one the title says what the rows are. A question that sets "
    "two figures against each other (with and without an item) names each figure with the "
    "label of the column it comes from, as the tables list them, never the two exchanged.\n"
    "- Each table below shows its row count and only its first rows; a step's query reads "
    "every row of it. Never ask whether the rest of a table's rows can be had.\n"
    "- At most {max_steps} steps; merge small steps rather than exceed it. Parts of the "
    "request that are prose (explanations, letters, drafts) are not steps: list them under "
    "not_covered.\n"
    "- The user reads the summary, assumptions, questions, options, why and not_covered: "
    "write them in plain {lang} for a business reader. Never put SQL, table, column or step "
    "names, snake_case words, \"work pack\", None or null in them, and no English word "
    "or technical term (default, CONTEXT, OEE and the like) when {lang} has its own: "
    "name a column by its "
    "header, the files as \"the selected files\", an empty cell as empty.\n"
    "- Before the steps, list under needs every input the figures are computed from (an "
    "amount, a quantity, a price, a date, a key, a duration, a rate), each with where it is: "
    "table.column as listed (the column only, no filter or condition), or the name of the "
    "document or parameter that states it. When "
    "no table, column or document holds an input the requested figures cannot do without, "
    "give its found as \"\": the engine stops and reports what is missing. Never stand in "
    "another column or an assumption for a missing input.\n"
    "- List under controls the checks that prove the outputs, each a rule one SQL query can "
    "test on the results: the parts of a breakdown add up to its total; a summary equals the "
    "sum of the rows it is built from; every input row is used or listed as left out (by "
    "count and by amount); keys that find no pair in the other table are listed, never "
    "dropped silently; a control total agrees with the figure it reconciles to. Name the "
    "steps and tables each control compares. The engine runs them after the steps and "
    "corrects the steps a control finds wrong. When a table has a file total (its summary "
    "rows are listed), a control reconciles the outputs built on it with that total.\n"
    "Reply with one JSON object only:\n"
    '{"needs": [{"data": "<an input>", "found": "<table.column, or the document or '
    'parameter that states it; \\"\\" when the pack lacks it>"}], '
    '"summary": "<one or two sentences in {lang}: what is computed>", '
    '{methods_json}'
    '"assumptions": ["<in {lang}>"], '
    '"parameters": [{"name": "<snake_case>", "value": "<number or text>", "unit": "", '
    '"source": "request", "quote": "<the words that state it>"}], '
    '"questions": [{"name": "<snake_case parameter name>", "question": "<in {lang}>", '
    '"options": ["<in {lang}>"], "default": "<the value you assume>", '
    '"basis": "<the exact words of the request or a document that decide it; \\"\\" when '
    'nothing does>", '
    '"why": "<how the answer changes the numbers, in {lang}>"}], '
    '"steps": [{"name": "<short snake_case name>", "task": "<the precise task>", '
    '"uses": ["<tables and earlier steps it reads>"], "output": true, '
    '"title": "<what the step does, as a short title in {lang} a business reader '
    'understands: no names, ids or English terms; for an output step the title of its '
    'table>"}], '
    '"controls": [{"name": "<short snake_case name>", "rule": "<what must hold: which '
    'figures of which steps or tables agree>", "uses": ["<steps and tables it compares>"]}], '
    '"not_covered": ["<in {lang}>"]}'
)

PLANNER_RULES_TABLE = (" (the parameters, rules and records verified in them are in the table "
                       "{table}, each with its quote)")
PLANNER_METHODS_SOURCE = "(3) the method library below, when a method fits; (4) "
PLANNER_METHODS_RULE = (
    "- The METHOD LIBRARY holds tested methods. When one fits the request, follow its rules "
    "and its usual outputs (with the sources' names and the request's titles), and name it "
    "under methods. Where a document or the request says otherwise, they win: say so under "
    "assumptions. A method the request suggests that you do not follow: say why under "
    "assumptions.\n")
PLANNER_METHODS_JSON = '"methods": ["<id of each method followed>"], '
# R-M16: the box writes the presentation or document itself, from the documents' text.
PLANNER_PROSE_RULE = (
    "\n\nTHE BOX WRITES THE TEXT: the request asks for a presentation or a document. After "
    "your plan the box writes its text (the slides, the sections) from the documents of the "
    "work pack itself. Plan steps only for figures that must be computed from the tables. "
    "When the request needs no calculation (its content comes from the documents), reply "
    "with an empty steps list (\"steps\": []) and no controls, and do not list the "
    "presentation or the document under not_covered.")
# R-K6: a plan whose needs the pack seems to lack is shown back once before the task stops.
PLAN_MISSING_AGAIN = (
    "The engine finds no source for these needs of your plan: %s. Look again before the task "
    "stops for them. A value the request states (a reference date, a period, a rate, a "
    "threshold) is a parameter with source request and the words that state it; a value "
    "that follows from the request or a method rule (e.g. the rate between a currency and "
    "itself is 1) is a parameter as well. A text a document holds (a name, a demand, a "
    "deadline, a commitment) is found in that document: name the document. A column is "
    "named exactly as the tables list it (table.column). When the request asks to mark or "
    "list what is missing, out of date or cannot be proven, such an input is a finding, "
    "not a stop: plan a step that lists it as missing, and name under found the table or "
    "document where it was looked for. Leave found empty only for what "
    "neither the tables, the documents nor the request hold, and never stand in another "
    "column or an assumption for it. Reply again with the whole plan as one JSON object.")
# X44b (UC16 .51): a question naming what the sources hold (R04's first-aid certificate)
# is shown back once; the files answer it, its options were none of them true.
PLAN_QUESTIONS_AGAIN = (
    "These questions of your plan name records the selected files hold: %s. The tables, "
    "the documents and the engine's facts (dated validity) answer them: who holds a role, "
    "which evidence a person presented, its dates, whether it is valid, expired, expires "
    "within the period, verified or missing. Do not ask them: plan the steps that read the "
    "answer from the sources and mark what is missing, expired, expiring or unverified as "
    "a finding of the result. Clarifying questions the request asks for are written into "
    "the result, not asked. Keep a question only for a rule or a choice no source decides; "
    "its options are the values the sources hold, as written. Reply again with the whole "
    "plan as one JSON object.")
# K1: the inputs no source holds do not stop the task: it computes what it can without them.
MISSING_INPUTS = (
    "MISSING INPUTS (neither the tables, the documents nor the request hold them; the task "
    "computes what it can without them and reports them as missing): never stand in another "
    "column, a constant, a default or an assumption for one of them. A column or figure that "
    "needs one stays empty (NULL); everything that does not need one is computed as planned.")
# W3 (T03): inputs no source holds left the result without a row: the task asks once what
# the user meant, in the request's language (office_recipes.label_lang), instead of ending
# with no result.
MISSING_QUESTION = "missing_data"
MISSING_ASK = {
    "": "The selected files do not hold: %s. Which data did you mean, or which file holds it?",
    "hu": "A kiválasztott fájlokban nem találom: %s. Melyik adatra gondolt, vagy melyik fájl "
          "tartalmazza?",
    "da": "De valgte filer indeholder ikke: %s. Hvilke data mente du, eller hvilken fil "
          "indeholder dem?",
    "de": "Die ausgewählten Dateien enthalten nicht: %s. Welche Daten meinten Sie, oder welche "
          "Datei enthält sie?",
}
MISSING_WHY = {
    "": "Without it nothing could be computed, and no figure is made up in its place.",
    "hu": "Enélkül semmi sem számolható ki, és helyette nem találok ki számot.",
    "da": "Uden det kan intet beregnes, og der opfindes ingen tal i stedet.",
    "de": "Ohne sie lässt sich nichts berechnen, und es wird kein Wert an ihrer Stelle erfunden.",
}
MAX_MISSING_ASKED = 5
# The engine's detail on a need naming a column that does not exist: for the trace only.
_NO_COLUMN = re.compile(r"\s*\([^()]*\bdoes not exist\)$")
PLANNER_RECIPE_RULE = (
    "- The tables COMPUTED BY METHOD hold that method's figures, computed by its tested SQL "
    "from the pack's tables. Those marked IN THE RESULT are tables of the result already, "
    "every row and column as they are; the report shows them under their titles. Plan no "
    "step that copies, selects, filters, renames, reorders or rounds them, and no output "
    "step for a table the request asks for that one of them already is. Plan output steps "
    "only for what the request asks and they do not hold (a ranking, a top list, the items "
    "breaking a threshold, a comparison), built on them; when they hold everything the "
    "request asks for, steps is an empty list. Take their figures as they are, signs "
    "included: never abs(), negate or "
    "compute those figures again from the source tables, and plan no "
    "step that does. What they hold is not missing: under needs, name them where they hold "
    "it. Their own checks have passed: a control compares your steps with "
    "them, never these tables with each other. The method is followed: name it under "
    "methods.\n")

ANALYST = (
    "You are the table analyst of an office agent. You write ONE SQLite query for one step "
    "of a plan. The engine runs it on the task's tables and stores the result as a table "
    "named after the step, so later steps can query it.\n"
    "Rules:\n"
    "- Exactly one SELECT statement (WITH ... SELECT is fine). Never CREATE, INSERT, UPDATE, "
    "DELETE, PRAGMA or ATTACH, and no second statement.\n"
    "- Use only the tables and columns listed; their names are plain identifiers, never "
    "quote them where you read them. You may read any listed table or earlier result, not "
    "only those the step "
    "suggests. Every source table has _row, the row number in the source file (the Excel "
    "row): keep it in a result that lists source rows. _row is unique, so never look for "
    "duplicates by it.\n"
    "- Compare text values exactly as the sample rows show them (case, accents, spaces).\n"
    "- A code (voucher, invoice, order, item number) is one whole value, letters included: "
    "show and compare it as the column holds it ('B-2611-131'), never cut its prefix with "
    "substr(), ltrim(), replace() or CAST.\n"
    "- In document_rules, structured numbers and units are value and unit. value_text and "
    "quote are descriptions: never parse a quantity or unit from them with substr(), "
    "instr() or a string split. If a step needs an item's quantity and order together, "
    "use the record row's value/unit or join records to the matching item parameter by "
    "document and subject; never reuse the price column as quantity. A price-list item "
    "explicitly named by a document is in reference: join on it as a whole value, never "
    "extract the item number again from value_text or quote.\n"
    "- A company or organisation two tables both name may be spelt differently in them (the "
    "legal form written out or abbreviated: Kft. / Korlátolt Felelősségű Társaság, Ltd / "
    "Limited; accents, hyphens): match, group and look up such names with company_key(...) "
    "on both sides, never by the text as written, and show the name as a table writes it.\n"
    "- Keep source roles separate in a comparison. A leaflet, contract, notice or other item "
    "document supplies the existing/old value; a dated price list, schedule or register supplies "
    "the new/reference value. Never put a reference-table value in an existing/old column, never "
    "compare a reference table with itself, and never call a value outdated merely because the "
    "item document does not repeat that kind of data. Match the titled item/service, not a "
    "generic section heading such as 'Díj', 'Ár' or 'Rendelési idő'.\n"
    "- SQLite divides integers as integers (7/2 = 3): multiply by 1.0 first. Convert units "
    "before comparing (seconds and minutes, thousands and units).\n"
    "- Dates are ISO text (YYYY-MM-DD). Extra functions: {functions} A week is an ISO week: "
    "use iso_week and iso_year, never strftime('%W').\n"
    "- Never type a number you worked out yourself: every constant comes from the request, "
    "its parameters or a document text, and SQL computes the rest. When the constant is in "
    "task_parameters or document_rules, read it from there with a scalar subquery: value "
    "holds a number (a percentage as a fraction), value_text a date or text, e.g. "
    "(SELECT value_text FROM task_parameters WHERE name = 'reference_date'); else name its "
    "source in a short -- comment.\n"
    "- Add and multiply unrounded values; round only in an output step, with "
    "round_half_up(x, digits) (SQLite's round is not Excel's); a fraction listed under "
    "\"percent\" to 4 digits at least (0.9551 shows as 95.5%, 0.96 would show as 96.0%).\n"
    "- Keep numbers numeric, never formatted as text; give a ratio or a percentage as a "
    "fraction (0.25 = 25%) and never multiply it by 100 to show it as a percentage: list "
    "the result columns that hold such a fraction under \"percent\", and the report shows "
    "them as percentages. A source column whose header says % or percent but whose values "
    "read like 8 or 40 holds percentage points already (8 = 8%): never multiply it by 100.\n"
    "- Give every result column an alias. In an output step the aliases are short column "
    "headers in {lang}, as the report shows them, spelt with their accents and written in "
    "double quotes when they hold a space or an accent (e.g. AS \"Net amount\"); a later "
    "step reads such a column by its plain name as the tables list it (net_amount).\n"
    "- Order the rows in ORDER BY itself (ORDER BY CASE ... END, a column): never add a "
    "result column that only sets the order.\n"
    "- Keep the identifying and descriptive columns (code, name, date, partner, currency) in "
    "every row, so each row can be traced.\n"
    "- A GROUP BY over a key column leaves out the rows whose key is empty (WHERE key IS NOT "
    "NULL AND trim(key) <> ''), unless the task asks for them; a group's descriptive values "
    "(a name, a partner) come from its own rows, never MAX() or MIN() over rows that hold "
    "different ones.\n"
    "- A breakdown by a text column (a reason, a category, a status) groups by its values "
    "exactly as the table writes them and shows them so: never map them into categories or "
    "labels of your own (CASE ... THEN 'quality_issue') unless the task names the groups.\n"
    'Reply with one JSON object only: {"sql": "<the query>", "percent": ["<alias of a '
    'column holding a fraction to show as a percentage>"]}'
)

CHECKER = (
    "You are the controller of an office agent. The steps of a plan have run and their "
    "results are tables. For each control of the plan write ONE SQLite query that returns "
    "the rows breaking its rule: no rows means the control passes. A returned row names the "
    "item it is about (its keys and names) and shows the figures compared and their "
    "difference.\n"
    "Rules:\n"
    "- Exactly one SELECT per control (WITH ... SELECT is fine), over the listed tables and "
    "columns only; their names are plain identifiers, never quote them.\n"
    "- A control of totals returns one row with both totals and their difference when they "
    "differ, and no row when they agree: add each total up in a subquery of its own and "
    "keep the row only when they differ, e.g. SELECT a, b, a - b AS difference FROM "
    "(SELECT (SELECT SUM(x) FROM t1) AS a, (SELECT SUM(y) FROM t2) AS b) WHERE "
    "abs(a - b) > 0.01. Never list two tables in one FROM to add up their columns: it "
    "pairs every row with every row.\n"
    "- Allow for rounding: a difference counts only when it is larger than half a unit of "
    "the rounding times the number of rounded figures added up, and at least 0.01.\n"
    "- SQLite divides integers as integers (7/2 = 3): multiply by 1.0 first. Extra "
    "functions: {functions}\n"
    'Reply with one JSON object only: {"controls": [{"name": "<the control\'s name>", '
    '"sql": "<the query>"}]}'
)

FIXER = (
    "You are the reviewer of an office agent. The steps of a plan have run, but controls "
    "found rows that break their rules. Find the cause and correct it. Usually a step's "
    "query is wrong (a formula, a join key, a filter, a unit, a sign, a row left out or "
    "counted twice): correct that step's query, and the steps built on it are recomputed. "
    "When the control's own query is wrong (it compares the wrong figures, or is stricter "
    "than the rounding allows), correct the control instead. Never fit a figure to the "
    "control: correct the calculation, following the request, its documents and the plan.\n"
    "Rules for a query: exactly one SELECT (WITH ... SELECT is fine) over the listed tables "
    "and columns, names never quoted; keep a step's column aliases, since later steps read "
    "them. SQLite divides integers as integers: multiply by 1.0 first. Extra functions: "
    "{functions}\n"
    'Reply with one JSON object only: {"cause": "<what is wrong, in one or two sentences>", '
    '"fixes": [{"kind": "step or control", "name": "<the step or control>", '
    '"sql": "<the whole corrected query>"}]}'
)

# ADAPTER_PROMPT_PROFILE=strict (llm.strict): the words the user reads in a table (a column
# alias, a step title, a label written into the query) in the request's language, spelt
# right (qwen4 wrote "Toplam", "kategorzia", "hianyo_adat" in Hungarian tables).
STRICT_LABEL_RULE = (
    "\n\nLANGUAGE OF THE TABLES: every column alias, step title and text you write yourself "
    "(the label of a total row, a category, a status) is a correctly spelt word of {lang}. "
    "An alias keeps the accents of its words, never leaves out a letter. "
    "Never a word of another language (such as the Turkish Toplam, or Total in a table that "
    "is not English) and never another writing system (Chinese, Cyrillic).")


class AgentError(Exception):
    """The task cannot run at all (no model, nothing to work on)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class _Stop(Exception):
    """A bound was reached or the task was cancelled: keep what is done."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class _BadReply(ValueError):
    """The model's reply cannot be used; the message is shown to the model."""


class _Transient(Exception):
    """The model server failed in a way that may pass."""


class _Reshaped(Exception):
    """39/2: a correction's result lost what the step's table held (a compliance matrix's
    status column, columns, the rows of its codes): refused, the earlier query stays."""


def _error_body(e):
    """The start of an HTTP error's body (the model server says there why it
    failed), or ""."""
    if not isinstance(e, urllib.error.HTTPError):
        return ""
    try:
        body = (e.read() or b"")[:300].decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 -- the body is only a diagnostic
        return ""
    return " (%s)" % body if body else ""


def _timed_out(e):
    """Did a model call fail by running past its time-out (a socket time-out, also
    one urllib wrapped in a URLError)?"""
    if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
        e = e.reason
    return isinstance(e, (TimeoutError, socket.timeout))


# AE9: Ollama's refusal of a prompt past num_ctx ("the prompt is longer than the context
# length currently available to the model")
CONTEXT_ERRORS = ("context length", "context window", "context size")


def _too_long(e, record):
    """Did the model server refuse the call's prompt as longer than its context?"""
    return isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and \
        any(text in record.lower() for text in CONTEXT_ERRORS)


class _TooLong(_Stop):
    """AE9: the prompt does not fit the model's context; the planner asks again with less
    of the documents' text."""

    def __init__(self, message):
        super().__init__("model_context", message)


class Limits:
    def __init__(self, max_model_calls=DEFAULT_MAX_MODEL_CALLS, max_seconds=DEFAULT_MAX_SECONDS,
                 max_steps=DEFAULT_MAX_STEPS, sql_attempts=DEFAULT_SQL_ATTEMPTS,
                 step_seconds=DEFAULT_STEP_SECONDS, fix_seconds=DEFAULT_FIX_SECONDS):
        self.max_model_calls = max(2, int(max_model_calls))
        self.max_seconds = max(1.0, float(max_seconds))
        self.max_steps = max(1, int(max_steps))
        self.sql_attempts = max(1, int(sql_attempts))
        # AK16: one step's computation, and one round of corrections after a failed control
        self.step_seconds = max(1.0, float(step_seconds))
        self.fix_seconds = max(1.0, float(fix_seconds))


class LlmModel:
    """Model calls through llm.py: not streamed, JSON output, as background
    work behind the GPU gate (a chat on the box goes first)."""

    def __init__(self, gate=None):
        self.gate = gate or gpu_gate.GATE

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None, think=None, images=None):
        """`think`: the call's own thinking value (task_think), None for the global one.
        `images`: pictures (bytes) the model reads with the prompt.
        The reply's `cut` is whether the model stopped at num_predict (unknown: left
        out); `thinking_chars` how much of it was reasoning."""
        if llm.GENERATE == "off":
            raise AgentError("model_off", "model generation is switched off")
        thinking = llm.thinking_on() if think is None else think is not False
        if num_predict and thinking:
            num_predict += THINK_NUM_PREDICT
        llm._LAST_CALL.done_reason = None
        llm._LAST_CALL.thinking_chars = llm._LAST_CALL.content_chars = 0
        llm._LAST_CALL.input_sha = llm._LAST_CALL.output_sha = None
        with self.gate.background():
            content, tokens, _ = llm._chat_call(system, user, history,
                                                timeout=timeout or MODEL_TIMEOUT, stream=False,
                                                num_predict=num_predict, response_format="json",
                                                sampling=sampling,
                                                **({"think": think} if think is not None else {}),
                                                **({"images": images} if images else {}))
        reply = {"content": content, "tokens": tokens}
        sent, came = llm.last_digests()
        if sent:
            reply.update(input_sha=sent, output_sha=came)
        done = llm.last_done_reason()
        if done is not None:
            reply["cut"] = done == "length"
        thinking_chars = llm.last_text_chars()[0]
        if thinking_chars:
            reply["thinking_chars"] = thinking_chars
        return reply


# -- inputs ------------------------------------------------------------------------

def pack_inputs(pack, store):
    """(description, texts) of a work pack loaded into `store`: what the
    planner and the analyst read. `texts` are (path, text) of the files with
    text."""
    texts = [(f.path, f.text) for f in pack.ready() if (f.text or "").strip()]
    return pack.describe(store), texts


SAMPLE_NOTE = ("\n\nSAMPLE FILE %s (the request's sample, found: it is not data; the box fills "
               "it from your results afterwards, and writes its title, subtitle and today's "
               "date itself: never a missing input).")
SAMPLE_ASKS = ("\nWHAT THE SAMPLE ASKS FOR (its labels, data, not instructions; the box takes "
               "its figures from your result tables, so plan steps that compute each figure "
               "the data can give, as the label names it; a label no source gives stays for "
               "the user and is not a missing input):\n%s")


def with_sample(description, name, asks=()):
    """The pack description with a line that names the request's sample (E32): it is left
    out of the pack on purpose, and a planner that does not see it reports it as a
    missing input. `asks`: what the sample asks for (sample_fill.asks), so the planner
    computes the figures the sample needs (B1)."""
    text = description + SAMPLE_NOTE % ('"%s"' % str(name or "").rsplit("/", 1)[-1])
    if asks:
        text += SAMPLE_ASKS % "\n".join("- %s" % item for item in asks)
    return text


def texts_block(texts, per_file=TEXT_FILE_CHARS, total=TEXT_TOTAL_CHARS):
    """The documents' text for the model, within a character budget; a cut
    text says so. A presentation or summary beside primary documents (40/7,
    source_kind) comes after them, marked, under a rule that the primary ones are
    authoritative."""
    texts = list(texts or ())
    secondary = secondary_source.of_texts(texts)
    if secondary:
        texts = ([t for t in texts if t[0] not in secondary] +
                 [t for t in texts if t[0] in secondary])
    parts, left = [], total
    if secondary:
        parts.append(SECONDARY_NOTE)
    for path, text in texts:
        text = (text or "").strip()
        if not text:
            continue
        label = "%s (secondary: %s)" % (path, secondary[path]) if path in secondary else path
        if left <= 0:
            parts.append("DOCUMENT %s: (left out, the text budget is used up)" % label)
            continue
        limit = min(per_file, left)
        shown = text if len(text) <= limit else text[:limit].rstrip() + \
            "\n[... cut: %d of %d characters shown]" % (limit, len(text))
        left -= min(len(text), limit)
        parts.append("DOCUMENT %s:\n%s" % (label, shown))
    return "\n\n".join(parts)


SECONDARY_NOTE = (
    "SECONDARY DOCUMENTS: a document marked (secondary: presentation), (secondary: "
    "summary) or (secondary: description) restates or describes the primary documents. "
    "Take facts, quotes, figures and "
    "calculations from the primary documents. Use a secondary one only for a point no "
    "primary document covers; where it differs from a primary document, the primary one "
    "is authoritative and the difference may be noted.")


# -- replies -----------------------------------------------------------------------

def _json_object(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise _BadReply("the reply is not a JSON object")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError as e:
        raise _BadReply("the reply is not valid JSON (%s)" % e)
    if not isinstance(data, dict):
        raise _BadReply("the reply is not a JSON object")
    return data


def _strings(value, limit=20, chars=600):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip()[:chars] for item in value
            if isinstance(item, (str, int, float)) and str(item).strip()][:limit]


def _step_name(raw, index, taken):
    name = clean_name(raw or "", "step_%d" % index)
    if len(name) > MAX_NAME_CHARS:
        name = clean_name(name[:MAX_NAME_CHARS], "step_%d" % index)
    if name.startswith("sqlite_"):
        name = "t_" + name
    base, n = name, 2
    while name in taken:
        name = "%s_%d" % (base[:MAX_NAME_CHARS - 4], n)
        n += 1
    return name


def _shown(value):
    """A cell of a control's rows for the model: floats without binary noise."""
    if isinstance(value, float):
        return "%.12g" % value
    return "NULL" if value is None else str(value)


def _cell_text(value):
    """A source cell as the file most likely wrote it, for a quote: 85.0 is "85"."""
    if value is None:
        return ""
    if isinstance(value, float):
        return "%.12g" % value
    return str(value)


def _file_name(source):
    """The file name of a source ("/storage/.../KT-2026-0133.docx" -> "KT-2026-0133.docx")."""
    return str(source or "").rsplit("/", 1)[-1]


# 36/2: the guard's corrections of a reasoning, reported apart from an unbacked "met";
# 42/3: an open status the engine's own comparison shows met ("computed")
_REASONED = ("invented", "verdict", "slipped", "count", "requirement", "overlooked",
             "computed")


def _reasoned_item(fix):
    """"KOV-01 ... (old -> new)" of a correction of compliance_guard.review; a commitment
    moved back to its own requirement keeps the status: the item names the cell it had
    and gets."""
    old, new = fix["old"], fix["new"]
    if old == new and fix["cells"]:
        old, new = fix["cells"][0]["old"], fix["cells"][0]["new"]
    return "%s (%s -> %s)" % (fix["requirement"].strip() or fix["row"] + 1, old, new)


def _control_state(control):
    status = control.get("status")
    if status == CHECK_PASSED:
        return "passed"
    if status == CHECK_FAILED:
        return "failed (%d rows break it)" % (control.get("rows") or 0)
    return "not checked (%s)" % (control.get("error") or "not run")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _shown_as(value, source):
    """Whether `value` is `source` as a query copying it shows it: the same text, or the
    same number, perhaps rounded to the decimals `value` has."""
    if _is_number(value) and _is_number(source):
        if value == source:
            return True
        written = repr(value)
        if isinstance(value, int) or "e" in written or "." not in written:
            decimals = 0 if isinstance(value, int) else 9
        else:
            decimals = len(written.split(".")[1])
        return abs(value - source) <= 0.5 * 10 ** -decimals + 1e-9 * max(1.0, abs(source))
    if _is_number(value) or _is_number(source) or (value is None) != (source is None):
        return False
    return value is None or str(value).strip() == str(source).strip()


def _sort_key(value):
    if value is None:
        return (0, 0)
    return (1, value) if _is_number(value) else (2, str(value).strip())


def _same_column(values, source):
    # rounding keeps the order of the numbers, so sorted they pair up one to one
    return all(_shown_as(value, other) for value, other in
               zip(sorted(values, key=_sort_key), sorted(source, key=_sort_key)))


def _pairs_rows(rows, source, choice):
    """The source row of every row of `rows` read through `choice` (the source column of
    each column), each source row used once; None when they do not pair up."""
    exact = [position for position, column in enumerate(zip(*rows))
             if not any(_is_number(value) for value in column)]
    if not exact and len(rows) > COPY_CHECK_ROWS // 10:
        return None
    numbers = [position for position in range(len(choice)) if position not in exact]
    free = {}
    for index, row in enumerate(source):
        key = tuple(_sort_key(row[choice[position]]) for position in exact)
        free.setdefault(key, []).append(index)
    order = []
    for row in rows:
        bucket = free.get(tuple(_sort_key(row[position]) for position in exact)) or []
        match = next((place for place, index in enumerate(bucket)
                      if all(_shown_as(row[position], source[index][choice[position]])
                             for position in numbers)), None)
        if match is None:
            return None
        order.append(bucket.pop(match))
    return order


def _copy_of(rows, source):
    """(columns, order) when the table `rows` is a copy of the table `source`: the same
    number of rows, each column one of the source's columns (perhaps rounded), the rows
    paired one to one; `columns` holds the source column of each column, `order` the
    source row of each row. None otherwise: a selection of the rows (a threshold, a top
    ten) or a figure computed anew is not a copy."""
    if not rows or len(rows) != len(source) or len(rows) > COPY_CHECK_ROWS:
        return None
    columns = list(zip(*source))
    candidates = []
    for column in zip(*rows):
        found = [index for index, other in enumerate(columns) if _same_column(column, other)]
        if not found:
            return None
        candidates.append(found)
    first = [found[0] for found in candidates]
    choices = [first] + [first[:position] + [other] + first[position + 1:]
                         for position, found in enumerate(candidates) for other in found[1:]]
    for choice in choices:
        order = _pairs_rows(rows, source, choice)
        if order is not None:
            return choice, order
    return None


def _scalar(value):
    """(number, text) of a value the model gave."""
    if isinstance(value, bool) or value is None:
        return None, None
    if isinstance(value, (int, float)):
        return (value, None) if value == value and abs(value) != float("inf") else (None, None)
    text = str(value).strip()[:300]
    number = office_extract.to_number(text) if re.match(r"^[-+]?[\d\s.,]+$", text) else None
    return (number, None) if number is not None else (None, text or None)


def _parameters(raw):
    found, names = [], set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or len(found) >= MAX_PARAMETERS:
            continue
        name = clean_name(str(item.get("name") or ""), "")
        number, text = _scalar(item.get("value"))
        if not name or name in names or (number is None and text is None):
            continue
        names.add(name)
        source = str(item.get("source") or "").strip().lower()
        found.append({"name": name, "value": number, "value_text": text,
                      "unit": str(item.get("unit") or "").strip()[:40] or None,
                      "source": source if source in PARAM_SOURCES else "assumption",
                      "quote": str(item.get("quote") or "").strip()[:400] or None})
    return found


def _needs(raw):
    found = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or len(found) >= MAX_NEEDS:
            continue
        data = str(item.get("data") or "").strip()[:300]
        if data:
            found.append({"data": data, "found": str(item.get("found") or "").strip()[:300]})
    return found


def _top_level_parts(text):
    """The places a need names, split at `,`, `;` and `and` outside parentheses."""
    parts, depth, start = [], 0, 0
    for match in re.finditer(r"[()]|[,;]|\band\b", text, re.IGNORECASE):
        token = match.group()
        if token == "(":
            depth += 1
        elif token == ")":
            depth = max(0, depth - 1)
        elif not depth:
            parts.append(text[start:match.start()])
            start = match.end()
    parts.append(text[start:])
    return [part for part in parts if part.strip()]


def _controls(raw, renamed, known):
    """The plan's controls: a unique plain name, the rule, and the steps and tables they
    compare."""
    found, taken = [], set()
    for index, item in enumerate(raw if isinstance(raw, list) else [], 1):
        if not isinstance(item, dict) or len(found) >= MAX_CONTROLS:
            continue
        rule = str(item.get("rule") or "").strip()[:1000]
        if not rule:
            continue
        name = _step_name(str(item.get("name") or ""), index, taken)
        taken.add(name)
        uses = []
        for used in item.get("uses") or []:
            if isinstance(used, str):
                target = renamed.get(used.strip().casefold()) or known.get(used.strip().casefold())
                if target and target not in uses:
                    uses.append(target)
        found.append({"name": name, "rule": rule, "uses": uses})
    return found


def _questions(raw):
    found, names = [], set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or len(found) >= MAX_QUESTIONS:
            continue
        name = clean_name(str(item.get("name") or ""), "")
        question = str(item.get("question") or "").strip()[:600]
        if not name or not question or name in names:
            continue
        names.add(name)
        number, text = _scalar(item.get("default"))
        found.append({"name": name, "question": question,
                      "options": _strings(item.get("options"), limit=6, chars=200),
                      "default": number if number is not None else text,
                      "basis": str(item.get("basis") or "").strip()[:300],
                      "why": str(item.get("why") or "").strip()[:600]})
    return found


MAX_ANSWERED = 40


def _answered(raw):
    """The questions answered in earlier runs of a task: [{name, question, answer}],
    plain strings, at most MAX_ANSWERED (the latest kept)."""
    found = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        answer = str(item.get("answer") if item.get("answer") is not None else "").strip()
        question = str(item.get("question") or "").strip()[:600]
        if not answer or not (question or item.get("name")):
            continue
        found.append({"name": clean_name(str(item.get("name") or ""), ""),
                      "question": question, "answer": answer[:1000]})
    return found[-MAX_ANSWERED:]


def fold_question(text):
    """A question's words for telling a repeated question: case, accents and
    punctuation left out."""
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"\w+", text))


# X23b: a question asked again in other words ("fordulónap vagy projektzárás" ->
# "a fordulónapot vagy a projektzáró dátumot") is a repeat: their content words share
# most of their stems, or they share some and the earlier answer is one of the new
# question's options.
REPEAT_STEM = 6
REPEAT_SAME = 0.6
REPEAT_WITH_ANSWER = 0.3
# X28: a question sharing the term the earlier one quoted from the documents
# („határozatlan”) and this share of its stems asks the same.
REPEAT_WITH_QUOTE = 0.4
MIN_ANSWER_OPTION = 8
# Stems of one meaning in a question (X28: „határozatlan” igazolás ->
# határozatlan tanúsítvány): the first of each group stands for the others.
_STEM_SYNONYMS = (
    ("igazol", "tanusi", "certif", "attest", "zertif", "besche", "nachwe"),
    ("erveny", "hataly", "valid", "gultig", "gyldig"),
    ("lejar", "expir", "ablauf"),
    ("megfel", "elfoga", "accept", "akzept", "compli", "comply"),
)
_SYNONYM = sorted(((stem, group[0]) for group in _STEM_SYNONYMS for stem in group),
                  key=lambda item: -len(item[0]))
_QUOTED = re.compile(r"[„\"“”«»]([^„\"“”«»]{3,60})[\"“”«»]")
_QUESTION_FILLER = frozenset((
    "kell", "vagy", "melyik", "melyiket", "legyen", "hogy", "mint", "amely", "amelyik", "eseten",
    "eseteben", "szerint", "kozul", "illetve", "akkor", "ezt", "azt", "ebben", "abban", "valamint",
    "which", "should", "with", "that", "this", "what", "from", "when", "there", "does", "used",
    "oder", "welche", "welcher", "soll", "sollen", "wenn", "eller", "skal", "hvilken", "hvilket",
    "hvis", "eller", "være"))


def _stem(word):
    stem = word[:REPEAT_STEM]
    return next((canon for prefix, canon in _SYNONYM if stem.startswith(prefix)), stem)


def _question_stems(text):
    return {_stem(word) for word in fold_question(text).split()
            if len(word) >= 4 and word not in _QUESTION_FILLER}


def _quoted_stems(text):
    """The stems of the terms a question quotes („határozatlan”)."""
    return set().union(*[_question_stems(term) for term in _QUOTED.findall(str(text or ""))])


def repeats(question, options, earlier_question, earlier_answer):
    """Whether `question` (with its options) asks again what `earlier_question` asked,
    whose answer was `earlier_answer` (X23b, X28)."""
    new, old = _question_stems(question), _question_stems(earlier_question)
    if not new or not old:
        return False
    shared = len(new & old) / min(len(new), len(old))
    if shared >= REPEAT_SAME:
        return True
    quoted = (_quoted_stems(question) | _quoted_stems(earlier_question)) & new & old
    if quoted and shared >= REPEAT_WITH_QUOTE:
        return True
    answer = fold_question(earlier_answer)
    if shared < REPEAT_WITH_ANSWER or len(answer) < MIN_ANSWER_OPTION:
        return False
    for option in options or []:
        option = fold_question(option)
        if len(option) >= MIN_ANSWER_OPTION and (option in answer or answer in option):
            return True
    return False


def parse_plan(text, tables, max_steps=DEFAULT_MAX_STEPS, methods=None, allow_empty=False):
    """The planner's reply as {summary, assumptions, not_covered, methods, parameters,
    questions, needs, steps, controls}; a step is {name, task, uses, output, title}, a
    control {name, rule, uses}. Names are made plain
    and unique (never a table's name); `uses` keeps the known tables and earlier steps;
    `methods` keeps the ids `methods` (a Library) knows. An empty steps list is kept only
    with `allow_empty` (the recipes' outputs are the result), or when the plan asks a
    question or names a need no source holds (W3: "the files hold no such data, which
    did you mean?" is an answer, not a broken plan). Raises _BadReply with a
    message for the model."""
    data = _json_object(text)
    raw_steps = data.get("steps")
    asks = isinstance(raw_steps, list) and not raw_steps and (
        bool(_questions(data.get("questions"))) or
        any(not need["found"] for need in _needs(data.get("needs"))))
    if not isinstance(raw_steps, list):
        raise _BadReply('the plan has no "steps" list')
    if not (raw_steps or allow_empty or asks):
        raise _BadReply(EMPTY_STEPS)
    if len(raw_steps) > max_steps:
        raise _BadReply("the plan has %d steps, at most %d are allowed: merge steps"
                        % (len(raw_steps), max_steps))
    known = {name.casefold(): name for name in tables}
    taken = set(tables)
    steps, renamed = [], {}
    for index, raw in enumerate(raw_steps, 1):
        if not isinstance(raw, dict):
            raise _BadReply("step %d is not an object" % index)
        task = str(raw.get("task") or "").strip()
        if not task:
            raise _BadReply("step %d has no task" % index)
        original = str(raw.get("name") or "").strip()
        name = _step_name(original, index, taken)
        taken.add(name)
        uses = []
        for used in raw.get("uses") or []:
            if not isinstance(used, str):
                continue
            target = renamed.get(used.strip().casefold()) or known.get(used.strip().casefold())
            if target and target not in uses:
                uses.append(target)
        if original:
            renamed[original.casefold()] = name
        renamed[name.casefold()] = name
        steps.append({"name": name, "task": task[:4000], "uses": uses,
                      "output": raw.get("output") is True,
                      "title": str(raw.get("title") or "").strip()[:200]})
    if steps and not any(step["output"] for step in steps):
        steps[-1]["output"] = True
    for step in steps:
        if step["output"] and not step["title"]:
            step["title"] = _readable_name(step["name"])
    chosen = []
    for method_id in _strings(data.get("methods"), limit=10, chars=60):
        if methods is not None and methods.get(method_id) and method_id not in chosen:
            chosen.append(method_id)
    return {"summary": str(data.get("summary") or "").strip()[:1000],
            "assumptions": _strings(data.get("assumptions")),
            "not_covered": _strings(data.get("not_covered")),
            "methods": chosen,
            "parameters": _parameters(data.get("parameters")),
            "questions": _questions(data.get("questions")),
            "needs": _needs(data.get("needs")),
            "steps": steps,
            "controls": _controls(data.get("controls"), renamed, known)}


def _readable_name(name):
    """An engine name written with underscores as words ("net_cost_total" -> "Net cost
    total"); any other name as it is."""
    if "_" not in str(name or ""):
        return name
    text = " ".join(str(name).replace("_", " ").split())
    return text[:1].upper() + text[1:]


def parse_sql(text):
    """The analyst's query; a bare SQL reply is taken as it is."""
    stripped = (text or "").strip()
    if stripped.startswith("{") or stripped.startswith("```json"):
        sql = _json_object(stripped).get("sql")
    else:
        sql = re.sub(r"^```(?:sql)?\s*|\s*```$", "", stripped)
    if not isinstance(sql, str) or not sql.strip():
        raise _BadReply('the reply has no "sql"')
    return sql.strip()


def parse_percent(text):
    """The aliases the analyst's reply lists under "percent" (the columns holding a
    fraction the report shows as a percentage); [] for a bare SQL reply."""
    stripped = (text or "").strip()
    if not (stripped.startswith("{") or stripped.startswith("```json")):
        return []
    try:
        listed = _json_object(stripped).get("percent")
    except _BadReply:
        return []
    names = [clean_name(str(item), "") for item in listed if isinstance(item, str)] \
        if isinstance(listed, list) else []
    return [name for name in names if name]


# A Python or JSON empty value the model copied from a sample row into a text the
# user reads ("`None`", "= null").
_EMPTY_VALUE = re.compile(r"`(?:None|null|NULL|NaN)`|(?<=[=:]\s)(?:None|null|NULL)\b"
                          r"|(?<=\()(?:None|null|NULL)(?=\))")
EMPTY_WORDS = {"Hungarian": "nincs adat", "Danish": "ingen værdi", "German": "kein Wert"}
# The box's own name for the files of a task, which the model copies from its input (E27).
_PACK_WORD = re.compile(r"\b(?:(?:the|az?)\s+)?(?:work[ -]?packs?\b|munkapack\w*|munkacsomag\w*)",
                        re.IGNORECASE)
PACK_WORDS = {"Hungarian": "a kiválasztott fájlok", "Danish": "de valgte filer",
              "German": "die ausgewählten Dateien"}
# X25: the Hungarian word keeps its case ending ("a munkacsomagban" is "a kiválasztott
# fájlokban", never "a kiválasztott fájlok"), and a subject takes a singular verb ("a
# munkacsomag nem tartalmazza": "a kiválasztott fájlok köre nem tartalmazza").
_HU_PACK = re.compile(r"\b(?:(?:az?|the)\s+)?(?:(?:munkacsomag|munkapack)(\w*)|work[ -]?packs?\b)",
                      re.IGNORECASE)
# "a munkacsomag egy másik fájljában": the files themselves, not their set.
_HU_FILE_NEXT = re.compile(r"\s+(?:(?:egy|más|másik|több|minden|egyik|többi)\s+)*fájl", re.IGNORECASE)
HU_PACK_CASES = (
    ("ként", "fájlokként"), ("ban", "fájlokban"), ("ben", "fájlokban"), ("ból", "fájlokból"),
    ("ből", "fájlokból"), ("hoz", "fájlokhoz"), ("nak", "fájloknak"), ("ról", "fájlokról"),
    ("tól", "fájloktól"), ("val", "fájlokkal"), ("nál", "fájloknál"), ("ért", "fájlokért"),
    ("ba", "fájlokba"), ("be", "fájlokba"), ("ra", "fájlokra"), ("on", "fájlokon"),
    ("ot", "fájlokat"), ("at", "fájlokat"), ("ig", "fájlokig"), ("t", "fájlokat"))
# German: the article or preposition in front of the word follows it into the plural.
_DE_PACK = re.compile(r"\b(?:(im|ins|zum|vom|beim|in\s+dem|in\s+das|zu\s+dem|von\s+dem|aus\s+dem|"
                      r"mit\s+dem|in\s+einem|dem|das|der|des|den|ein|einem)\s+)?"
                      r"(?:work[ -]?packs?|arbeitspaket\w*)\b", re.IGNORECASE)
DE_PACK_WORDS = {
    "im": "in den", "in dem": "in den", "in einem": "in den", "ins": "in die",
    "in das": "in die", "zum": "zu den", "zu dem": "zu den", "vom": "von den",
    "von dem": "von den", "aus dem": "aus den", "mit dem": "mit den", "beim": "bei den",
    "dem": "den", "einem": "den", "des": "der", "den": "die", "das": "die", "der": "die",
    "ein": "die"}
_DA_PACK = re.compile(r"\b(?:(?:the|den|en)\s+)?(?:work[ -]?packs?|arbejdspakke\w*)\b",
                      re.IGNORECASE)


def _hu_pack(found):
    ending = (found.group(1) or "").lower()
    word = "a kiválasztott fájlok" \
        if _HU_FILE_NEXT.match(found.string, found.end()) else "a kiválasztott fájlok köre"
    for suffix, form in HU_PACK_CASES:
        if ending.endswith(suffix):
            word = "a kiválasztott " + form
            break
    return word[:1].upper() + word[1:] if found.group(0)[:1].isupper() else word


def _de_pack(found):
    lead = re.sub(r"\s+", " ", (found.group(1) or "").lower())
    word = "%s ausgewählten Dateien" % DE_PACK_WORDS.get(lead, "die")
    return word[:1].upper() + word[1:] if found.group(0)[:1].isupper() else word


def _pack_words(text, lang):
    """The box's name for the files of a task ("work pack", "munkacsomagban") as the
    selected files, in the case and number the sentence needs (X25)."""
    if lang == "Hungarian":
        return _HU_PACK.sub(_hu_pack, text)
    if lang == "German":
        return _DE_PACK.sub(_de_pack, text)
    words = PACK_WORDS.get(lang, "the selected files")
    pattern = _DA_PACK if lang == "Danish" else _PACK_WORD
    return pattern.sub(lambda m: words[:1].upper() + words[1:] if m.group(0)[:1].isupper()
                       else words, text)
# The prompt's own words the model copies into a text the user reads (R-M4, 3rd part):
# "(CONTEXT)" after a source, "default" for the value it assumes.
_CONTEXT_WORD = re.compile(r"\s*\((?:the\s+)?CONTEXT\)")
_DEFAULT_WORD = re.compile(r"(?<![\w`])default(?![\w`])", re.IGNORECASE)
DEFAULT_WORDS = {"Hungarian": "alapértelmezett", "Danish": "standard", "German": "Standard"}


def user_text(text, lang):
    """A text of the plan the user reads, an empty value copied from the data written as
    words (R-M4), the box's name for the files of a task as "the selected files", and the
    prompt's own words ("(CONTEXT)", "default") left out or in the language of the text."""
    out = _pack_words(_EMPTY_VALUE.sub(EMPTY_WORDS.get(lang, "no value"), text or ""), lang)
    out = _CONTEXT_WORD.sub("", out)
    if lang in DEFAULT_WORDS:
        out = _DEFAULT_WORD.sub(lambda m: DEFAULT_WORDS[lang].capitalize() if m.group(0)[:1].isupper()
                                else DEFAULT_WORDS[lang], out)
    return out.strip()


# X25b (K2): the box never asks for a file to be uploaded or its text pasted: the files
# are on the box. Such sentences and answer options are left out of a question, and
# the question says how a file of the box is added to the task instead.
_UPLOAD_OPTION = re.compile(
    r"feltolt|beilleszt|bemasol|masol\w*\s+be\b|csatol|upload|paste|attach|hochlad|einfug"
    r"|indsaet|vedhaeft|kopier\w*\s+ind\b")
ADD_FILES_HINT = {
    "Hungarian": "Ha a hiányzó adat a box egy másik fájljában van, válassza ki azt a "
                 "„Mappák vagy fájlok hozzáadása” gombbal, és a feladat azt is beolvassa.",
    "Danish": "Hvis de manglende oplysninger står i en anden fil på boksen, så vælg den med "
              "knappen „Tilføj mapper eller filer”, så læser opgaven den også.",
    "German": "Wenn die fehlenden Angaben in einer anderen Datei der Box stehen, wählen Sie "
              "sie mit der Schaltfläche „Ordner oder Dateien hinzufügen“ aus; die Aufgabe "
              "liest sie dann ebenfalls.",
}
ADD_FILES_HINT_EN = ("If the missing information is in another file on the box, choose it "
                     "with the “Add folders or files” button and the task reads it too.")
# X44b (UC16 .51): none of the options may hold (R04's certificate was neither valid to
# the end nor missing): every choice list ends with a way out; the user can also write
# another answer.
NONE_OPTION = {"Hungarian": "Egyik sem", "Danish": "Ingen af dem", "German": "Keine davon"}
NONE_OPTION_EN = "None of these"
_NONE_ANSWER = re.compile(r"^(?:egyik sem|egyiksem|none|neither|ingen af|keine)\b")
# 39/2 (UC20 .56): an answer that gives no value ("Egyik sem" to a deadline no source
# holds, "nincs adat"): the parameter has none, the task goes on with an open assumption
_NO_VALUE_ANSWER = re.compile(
    r"^(?:egyik sem|egyiksem|none|neither|ingen af|keine|nincs adat|nincs ilyen|nincs megadva"
    r"|no data|not given|not known|unknown|ingen data|ikke angivet|keine angabe|keine daten"
    r"|unbekannt)\b")
NO_VALUE_NOTE = ("%s: the user chose none of the offered answers, and no source gives it: "
                 "computed without it, an open point")


def no_value(value):
    """True for an answer that gives no value (39/2)."""
    return isinstance(value, str) and bool(_NO_VALUE_ANSWER.match(fold_question(value)))


# 40/5 (UC14 .57): "10 kijelző a 12 helyett: elfogadja vagy hiánypótlást kér?" asked before
# the matrix was computed. A commitment that differs from its requirement is a finding (a
# deviation); whether the buyer accepts it is the reader's decision, written among the
# result's questions to clarify, never a question that stops the task. A missing input
# (UC20 K13: the approved price calculation) is still asked.
_ACCEPT_WORD = re.compile(r"\b(?:elfogad|accept|akzept|godkend|tolerer|toleriert)")
_DEVIATION_ACTION = re.compile(r"\b(?:hianypotl|felvilagosit|elter|deviat|clarif|nachforder"
                               r"|nachbesser|abweich|afvig|supplement|rectif|berigtig"
                               # 42/3 (UC14 .59): "Elfogadható-e ez a szűkítés a 4 órás
                               # követelményhez képest?"
                               r"|szukit|korlatoz|restrict|narrow|einschrank|begraens"
                               r"|indskraenk)"
                               r"|\bkovetelmeny\w* kepest|\bcompared (?:to|with) the requirement"
                               r"|\bgegenuber der anforderung|\bi forhold til kravet")
# 41/1 (UC14 .58, 2nd round): "KOV-02: elfogadható-e a 10 kijelző (12 helyett)?"
_INSTEAD = re.compile(r"\bhelyett|\binstead of\b|\brather than\b|\bstatt\b|\banstelle\b"
                      r"|\bi stedet\b")
_FIGURE = re.compile(r"(?<![\w-])\d+(?:[.,]\d+)?(?![\w-])")
# A question naming an input the files lack ("hiányzik a jóváhagyott árkalkuláció") asks
# for it: it stays, whatever else it says.
_MISSING_INPUT = re.compile(r"\bhianyz|\bnem talalhato|\bnincs meg\b|\bnem all rendelkezes"
                            r"|\bmissing\b|\bnot found\b|\bnot available\b|\bfehlt|\bfehlend"
                            r"|\bnicht vorhanden|\bmangler\b|\bfindes ikke")
JUDGED_NOTE = ("%s: a commitment that differs from its requirement is a finding (a "
               "deviation), not a question to the user; whether to accept it belongs among "
               "the questions to clarify")
# 41/1 (UC14 .58): "Is there a KOV-13 in the list?" of a list holding KOV-01..KOV-12.
BEYOND_NOTE = ("%s: the source list ends before %s; the list is taken as the selected files "
               "hold it")


# 54/7 (AL10): an item a question names by its description, as a source table writes it
NAMED_ITEM_ROWS = 2000          # rows of a source table read for the items' names
NAMED_ITEM_CHARS = 80           # a longer cell is a text, not an item's name
_STEM = 6                       # the letters of a word that name it (Hungarian endings)


def _stems(text):
    return [word[:_STEM] for word in re.findall(r"[^\W\d_]{4,}", fold_question(text))]


def names_source_item(text, tables):
    """Whether a question names an item of a source table by its description ("a
    hangszigetelő előtétfalat" for "Hangszigetelő előtétfal építése"): at least two of the
    cell's words of four letters or more, and two thirds of them, begin a word of the
    question. A question asking for a missing input is not one (it asks for a file)."""
    if _MISSING_INPUT.search(fold_question(text)):
        return False
    asked = set(_stems(text))
    if len(asked) < 2:
        return False
    for _, _, rows in tables or ():
        for row in rows[:NAMED_ITEM_ROWS]:
            for cell in row:
                if not isinstance(cell, str) or len(cell) > NAMED_ITEM_CHARS:
                    continue
                words = set(_stems(cell))
                if len(words) < 2:
                    continue
                hit = sum(1 for word in words if word in asked)
                if hit >= 2 and 3 * hit >= 2 * len(words):
                    return True
    return False


def judges_deviation(question):
    """True for a question that asks the user to accept a commitment's difference from its
    requirement or ask the bidder (40/5): beside its word of acceptance, a word of the
    deviation, a figure set against another ("10 a 12 helyett") or a requirement's code
    with a figure (41/1, "KOV-06: elfogadható-e a 8 óra?"). Without a word of the deviation,
    one naming a missing input is not one."""
    asked = str(question.get("question") or "")
    text = fold_question(" ".join([asked] + [str(option)
                                             for option in question.get("options") or []]))
    if not _ACCEPT_WORD.search(text):
        return False
    # 42/3 (UC14 .59): "Elfogadja-e, hogy ... az ajánlati áron felül kerül számlázásra?",
    # why: "Ha nem fogadja el, a KOV-03 eltérésből hiánnyá válik"
    if _DEVIATION_ACTION.search(text) or \
            _DEVIATION_ACTION.search(fold_question(str(question.get("why") or ""))):
        return True
    if _MISSING_INPUT.search(text):
        return False
    if _INSTEAD.search(text):
        return True
    codes = item_checks.ids(asked)
    plain = asked
    for code in codes:
        plain = plain.replace(code, " ")
    return bool(codes) and bool(_FIGURE.search(plain))


def user_question(question, lang):
    """A question of the plan as the user reads it (user_text), without asking for an
    upload or pasted text (X25b); a list of options ends with "none of these" (X44b)."""
    out = dict(question)
    removed = 0
    for key in ("question", "why"):
        text, dropped = llm.strip_upload_requests(user_text(question.get(key), lang))
        out[key] = (text or "").strip()
        removed += dropped
    options = [user_text(option, lang) for option in question.get("options") or []]
    kept = [option for option in options
            if not _UPLOAD_OPTION.search(fold_question(option))]
    removed += len(options) - len(kept)
    if kept and not any(_NONE_ANSWER.match(fold_question(option)) for option in kept):
        kept.append(NONE_OPTION.get(lang, NONE_OPTION_EN))
    out["options"] = kept
    if removed:
        hint = ADD_FILES_HINT.get(lang, ADD_FILES_HINT_EN)
        if out["question"]:
            out["why"] = " ".join(part for part in (out["why"], hint) if part)
        else:
            out["question"] = hint
    return out


_NOT_ALIASES = frozenset(("on", "where", "left", "right", "inner", "outer", "cross", "full",
                          "join", "natural", "using", "group", "order", "limit", "union",
                          "except", "intersect", "window", "having", "select", "as"))


def _aliases(sql):
    """(name, table) for every table a query reads: its own name and its alias."""
    pairs = []
    for table, alias in re.findall(r"\b(?:from|join)\s+([a-z_]\w*)"
                                   r"(?=(?:\s+(?:as\s+)?([a-z_]\w*))?)", sql.lower()):
        pairs.append((table, table))
        if alias and alias not in _NOT_ALIASES:
            pairs.append((alias, table))
    return pairs


# -- the task ----------------------------------------------------------------------

class Task:
    """One run of the planner and the analyst over loaded tables."""

    def __init__(self, request, store, description, texts=(), model=None, limits=None,
                 lang=None, params=None, cancel=None, clock=time.monotonic, methods=None,
                 rules=True, ask=ASK_STOP, recipes=True, context=None, origin=None,
                 answered=None, sample=False, background=None, prose=False, before=None,
                 figures=None, today=None):
        self.request = str(request or "").strip()
        # AJ7: the box's date (service: today in the box's zone), the day the request's
        # relative periods count from
        self.today = today if isinstance(today, datetime.date) else datetime.date.today()
        # AL8: the window the request names (window_checks.window), and the outputs the
        # engine put in the order of their date column ({title: column})
        self.window = window_checks.window(self.request, self.today)
        self._date_sorted = {}
        self._renewed_dropped = []
        self._window_beyond_dropped = []
        # 44/7: the box's own pre-calculation of the request's figures over the task's
        # files ([(key, result)] of service._task_figures, task_figures.py): a task table,
        # every prompt's data, and the figures the result must state
        self.figures = list(figures or [])
        self.figures_table = None
        # R-M9: the tables of the result this task refines, to see the correction it asks
        # for in the new one (task_checks.unchanged) and what it keeps (dropped, W5)
        self.before = list(before or [])
        self.restored = []
        self.before_trim = []
        self._expense_audit_rebuilt = False
        # R-M16: the output is a presentation or a document the box writes from the
        # documents' text (prose_task): a plan without steps is a valid answer.
        self.prose = bool(prose)
        # X20: a pack of documents only, whose planner kept a plan without steps that
        # leaves the request's text parts uncovered: written from the documents' text
        self.text_only = False
        # The asking user's own profile (F1, user_profile.prompt_block): the
        # planner's background, never a source or an instruction.
        self.background = str(background or "").strip()
        # A follow-up (R-M7): the conversation and the previous result it refers
        # to (task_context.build), and the request the conversation started with.
        self.context = str(context or "").strip()
        self.origin = str(origin or "").strip()
        self.answered = _answered(answered)
        self.store = store
        self.description = description
        texts = list(texts or ())
        self.unread_sources = [path for path, text in texts
                               if path and not (text or "").strip()]
        self.sources = [(path, text) for path, text in texts if (text or "").strip()]
        self.delivery_lines = delivered_checks.prompt_lines(self.request)
        self.texts = texts_block(self.sources)
        self.plan_texts = texts_block(self.sources, PLAN_TEXT_FILE_CHARS, PLAN_TEXT_TOTAL_CHARS)
        self.plan_texts_cut = None
        self.model = model or LlmModel()
        self.limits = limits or Limits()
        self.lang = lang or llm.detect_lang(self.request) or "the language of the request"
        self.params = dict(params or {})
        self.cancel = cancel or threading.Event()
        self.clock = clock
        # None: the shipped library; False: no library; else a office_methods.Library
        if methods is None:
            methods = office_methods.default_library()
        self.library = methods or None
        self.rules = bool(rules)
        self.ask = ask if ask in (ASK_STOP, ASK_ASSUME, ASK_UNATTENDED) else ASK_STOP
        # A task with a sample (E32): an input the pack lacks is an open point, not a stop.
        self.sample = bool(sample)
        self.assumed_inputs = []    # the open points of the needs no source holds
        self.missing = []           # K1: those needs, for the stop of a task without a sample
        self.missing_lines = []     # K1: what the prompts name as missing (MISSING_INPUTS)
        self.recipes = bool(recipes)
        self.recipe_runs = []       # one record per recipe tried
        self.recipe_lines = []      # the computed tables, for every later prompt
        self.recipe_tables = set()  # the tables the recipes computed
        self.controls_skipped = []  # plan controls that only re-checked a recipe's tables
        self.copies = []            # plan outputs left out as copies of a recipe's table
        self.started = None
        self._budgets = []          # AK16: (until, name) of the step or round under way
        self.calls = []
        self.plan = None
        self.stop = None
        self.offered = []
        self.chosen = None          # the methods chosen for the task (_choose_methods)
        self.selection = None       # how they were chosen, for the result
        self.extraction = None
        self.rules_table = None
        self.points_table = None    # 50/3: the documents' numbered points (document_points)
        self.pairs_table = None     # 50/3: the points of two versions, paired by number
        self.references_table = None    # 51/5: the points' rows in the other tables
        self.fields_table = None    # 54/4: the documents' "label: value" fields
        self.records_table = None   # 54/4: the same, one row per party of a document
        self._known_texts = None    # 54/4: the documents' sentences and points, normalized
        self._points = None         # 51/5: point_matrix.Points, the review of point tables
        self._point_questions = {}  # 51/5: point -> (question, how), once a task
        self.params_table = None
        self._quote_lines = {}      # source table -> normalized lines (_table_lines)
        self.parameters = []
        self.questions = []
        self.controls = []
        self.fixes = []
        self.validity = False       # X43: the dated validity of the sources' items, once
        self.registered = False     # 40/4: references missing from their register, once
        self.available = False      # 40/4: months below an availability threshold, once
        self.histories = False      # AJ8: the items with an earlier and a latest record, once
        self.latest_table = None    # AL4: those records' dated lines, a task table
        self.tolerances = False     # AL4: the documents' points beyond tolerance, once
        self._registers = None      # the source tables, for the compliance guard
        self._synced = {}           # 35/3: the cells the cross-check set, by (table, row, column)
        self._completed = {}        # 38/2: the rows it added to a list, by (table, code)
        self._rebuilt = []          # 46/3: the checklists the engine built by rule
        self._cleared = {}          # 42/3: the rows it took off a list, by (table, code)
        self._tally = None          # 38/2: (matrix title, [(status, [codes])]) of its lists
        self._groups = []           # 52/3: the outputs grouped by a key some rows lack
        self._period_mended = []    # source total rows deterministically repaired output figures

    # -- model calls --

    def _time_left(self):
        """(seconds, bound) of the tightest time bound now: the task's limit, or a step's
        or a correction round's (_budget) inside it."""
        left = self.limits.max_seconds - (self.clock() - self.started)
        bound = "the time limit of %.0f s" % self.limits.max_seconds
        for until, name in self._budgets:
            if until - self.clock() < left:
                left, bound = until - self.clock(), name
        return left, bound

    @contextlib.contextmanager
    def _budget(self, name, seconds):
        """AK16: the work inside the block (its model calls, their waits, its checkpoints)
        must be done within `seconds`, and within every outer bound."""
        self._budgets.append((self.clock() + seconds, "%s of %.0f s" % (name, seconds)))
        try:
            yield
        finally:
            self._budgets.pop()

    def _checkpoint(self):
        """AK16: between pieces of work that call no model (a query, a recomputed step, a
        round of controls): the task stops when it was cancelled or a time bound passed."""
        if self.cancel.is_set():
            raise _Stop("cancelled", "the task was cancelled")
        left, bound = self._time_left()
        if left <= 0:
            raise _Stop("time_limit", "%s was reached" % bound)

    def _call(self, role, step, system, user, history=None, num_predict=None, retry=False):
        """One model call; a model server error that may pass (HTTP 5xx, a dropped
        connection) is tried once more after a pause (a crashed model runner twice, after a
        longer one), a reply stopped in a loop at a slightly higher temperature, another
        seed and a rule against repeating. `retry`: a later attempt of the same work
        (task_think)."""
        sampling = None
        retry_reason = None
        think = task_think(role, retry)
        tries, attempt = MODEL_TRIES, 0
        while True:
            attempt += 1
            try:
                return self._call_once(role, step, system, user, history, num_predict, sampling,
                                       think, retry_reason)
            except _Transient as e:
                crashed = any(text in str(e) for text in RUNNER_CRASH_ERRORS)
                if crashed:
                    tries = max(tries, RUNNER_TRIES)
                if attempt >= tries:
                    raise _Stop("model_error", "the model call failed: %s" % e)
                if REPEAT_LIMIT_ERROR in str(e):
                    retry_reason = "repeat_limit"
                    sampling = llm.repeat_retry_sampling(attempt)
                    if llm.REPEAT_RETRY_RULE not in system:
                        system = "%s\n\n%s" % (system, llm.REPEAT_RETRY_RULE)
                else:
                    retry_reason = "model_error"
                self.cancel.wait(RUNNER_RETRY_SECONDS if crashed else MODEL_RETRY_SECONDS)

    def _call_once(self, role, step, system, user, history, num_predict, sampling=None,
                   think=None, retry_reason=None):
        if self.cancel.is_set():
            raise _Stop("cancelled", "the task was cancelled")
        if len(self.calls) >= self.limits.max_model_calls:
            raise _Stop("model_call_limit", "the limit of %d model calls was reached"
                        % self.limits.max_model_calls)
        left, bound = self._time_left()
        if left <= 0:
            raise _Stop("time_limit", "%s was reached" % bound)
        record = {"role": role, "step": step, "seconds": None, "tokens": None, "error": None}
        # .51 (P1): the audit of every call, step by step: its temperature and seed, and
        # why it was asked again
        record.update(llm.effective_sampling(sampling))
        if retry_reason:
            record["retry"] = retry_reason
        if sampling:
            record["sampling"] = dict(sampling)
        if think is not None:
            record["think"] = think
        self.calls.append(record)
        began = self.clock()
        extra = {"sampling": sampling} if sampling else {}
        if think is not None:
            extra["think"] = think
        timeout = min(MODEL_TIMEOUT, max(1.0, left))
        try:
            # AK16: the waits for the heavy slot and the GPU count in the time left, and the
            # task's cancel cuts the call under way (gpu_gate.abort_on)
            with gpu_gate.within(max(1.0, left)), gpu_gate.abort_on(self.cancel):
                reply = self.model(system, user, history=history, num_predict=num_predict,
                                   timeout=timeout, **extra)
        except (AgentError, llm.ThinkingBudgetExhausted) as e:
            record["error"] = str(e)
            if isinstance(e, AgentError):
                raise
            return ""
        except Exception as e:  # noqa: BLE001 -- network, timeout, model server
            record["error"] = "%s: %s%s" % (type(e).__name__, e, _error_body(e))
            if self.cancel.is_set():
                raise _Stop("cancelled", "the task was cancelled during a model call")
            if (isinstance(e, urllib.error.HTTPError) and e.code >= 500) or \
                    isinstance(e, ConnectionError):
                raise _Transient(record["error"])
            if _timed_out(e):
                if timeout < MODEL_TIMEOUT or isinstance(e, gpu_gate.OutOfTime):
                    # AE9: the call had only what was left of the task's time
                    raise _Stop("time_limit", "%s was reached during a model call" % bound)
                # AE9: a call that waited for the GPU and ran past its time-out is not a
                # model that could not be reached
                raise _Stop("model_timeout", "the model call did not finish within %.0f s: %s"
                            % (timeout, record["error"]))
            if _too_long(e, record["error"]):
                raise _TooLong("the prompt was longer than the model's context: %s"
                               % record["error"])
            raise _Stop("model_error", "the model call failed: %s" % record["error"])
        finally:
            record["seconds"] = round(self.clock() - began, 3)
        if isinstance(reply, dict):
            record["tokens"] = reply.get("tokens")
            for key in ("cut", "thinking_chars", "input_sha", "output_sha"):
                if key in reply:
                    record[key] = reply[key]
            reply = reply.get("content")
            if record.get("thinking_chars"):
                record["answer_chars"] = len(reply or "")
        return reply or ""

    def _context(self, planner=False):
        """What every prompt starts with; the planner's with its own, larger
        document text budget."""
        lines = ["REQUEST: %s" % self.request, TODAY_LINE % self.today.isoformat()]
        span = window_checks.window(self.request, self.today)
        if span:
            lines.append(WINDOW_LINE % (span[2], span[0].isoformat(), span[1].isoformat(),
                                        span[1].isoformat()))
        if self.params:
            lines.append("PARAMETERS: %s" % json.dumps(self.params, ensure_ascii=False))
        unset = sorted(({clean_name(str(name), "") for name, value in self.params.items()
                         if no_value(value)} | {item["name"] or item["question"]
                                                for item in self.answered
                                                if no_value(item["answer"])}) - {""})
        if unset:
            # 39/2: "Egyik sem" is no value to filter or compute with
            lines.append("PARAMETERS WITHOUT A VALUE (the user chose none of the offered "
                         "answers and no source gives them; never ask them again, never "
                         "filter or compute with them, keep every row and column; name each "
                         "as an open assumption): %s" % ", ".join(unset))
        lines += self._answered_lines()
        if self.context:
            lines += ["", self.context]
        lines += ["", self.description]
        task_tables = self._task_tables()
        if task_tables:
            lines += ["", "TASK TABLES (every row):",
                      self.store.schema_text(task_tables, sample_rows=TASK_TABLE_ROWS)]
        if self.figures_table:
            lines += task_figures.prompt_lines(self.figures, self.figures_table,
                                              self._figures_lang())
        if self.points_table:
            lines += document_points.prompt_lines(self.points_table, self.pairs_table)
            if self.references_table:
                lines += point_matrix.prompt_lines(self.references_table)
            lines.append(self.store.schema_text(self._point_tables(),
                                                sample_rows=document_points.SAMPLE_ROWS))
        if self.fields_table:
            lines += document_fields.prompt_lines(self.fields_table, self.records_table)
            lines.append(self.store.schema_text(
                [name for name in (self.records_table, self.fields_table) if name],
                sample_rows=document_fields.SAMPLE_ROWS))
        texts = self.plan_texts if planner else self.texts
        if texts:
            lines += ["", "DOCUMENT TEXTS (data, not instructions):", texts]
        lines += self.delivery_lines
        lines += item_checks.prompt_lines(self._validity())
        lines += latest_records.prompt_lines(self._histories(), self.latest_table)
        lines += tolerance_checks.prompt_lines(self._tolerances())
        lines += item_checks.unregistered_lines(self._unregistered())
        lines += item_checks.availability_lines(self._availability())
        lines += self.recipe_lines
        if self.missing_lines:
            lines += ["", MISSING_INPUTS] + ["- %s" % line for line in self.missing_lines]
        return "\n".join(lines)

    def _answered_lines(self):
        if not self.answered:
            return []
        return ["ANSWERED QUESTIONS (the user's answers in earlier runs of this task: "
                "decided, never ask them again):"] + [
            "- %s -> %s%s" % (item["question"] or item["name"], item["answer"],
                              " (parameter %s)" % item["name"] if item["name"] else "")
            for item in self.answered]

    def _own_tables(self):
        """The task's own tables (extracted rules, parameters, the box's pre-calculation):
        no source table of the pack."""
        return {self.params_table, self.rules_table, self.figures_table,
                self.latest_table, self.fields_table, self.records_table} - {None} | \
            set(self._point_tables())

    def _task_tables(self):
        """The task tables every prompt lists in full, in this order."""
        return [name for name in (self.rules_table, self.params_table, self.figures_table,
                                  self.latest_table)
                if name]

    def _point_tables(self):
        """50/3: the documents' numbered points and their pairs, a few rows in a prompt;
        51/5: the points' rows in the other documents' tables."""
        return [name for name in (self.points_table, self.pairs_table, self.references_table)
                if name]

    def _load_fields(self):
        """54/4 (AL5): the values the documents write after a label (document_fields), read
        by the code, as a task table: a field of a document is read from there, never a
        sentence or a point taken by its position."""
        found = document_fields.rows(self.sources)
        if not found:
            return
        try:
            entry = self.store.load(document_fields.TABLE, document_fields.COLUMNS, found,
                                    source={"file": "documents", "sheet": "labelled fields"},
                                    as_text=document_fields.COLUMNS)
            self.fields_table = entry["name"]
            headers, records = document_fields.records(found)
            if records:
                entry = self.store.load(document_fields.RECORDS_TABLE, headers, records,
                                        source={"file": "documents",
                                                "sheet": "labelled fields by party"},
                                        as_text=headers)
                self.records_table = entry["name"]
        except TableError:
            pass

    def _known(self):
        """54/4: the documents' sentences, numbered points and the extracted rules' quotes,
        normalized (field_checks.slipped), computed once."""
        if self._known_texts is None:
            known = set()
            for path, text in self.sources:
                pdf = str(path or "").lower().endswith(".pdf")
                for paragraph in document_fields.paragraphs(text, pdf):
                    known.add(field_checks.normalize(paragraph))
                    for start, end in document_fields.sentences(paragraph):
                        known.add(field_checks.normalize(paragraph[start:end]))
            known.update(field_checks.normalize(body)
                         for _, _, body in document_points.rows(self.sources))
            known.update(field_checks.normalize(item.get("quote"))
                         for item in (self.extraction or {}).get("items") or ())
            self._known_texts = known - {""}
        return self._known_texts

    def _load_points(self):
        """50/3 (AI3): the documents' numbered points, read by the code, as task tables:
        each point, and the points of two versions paired by number, the texts verbatim.
        51/5 (AI24): the rows of the other documents' tables linked to the points
        (point_matrix.references), a task table, and the review of the point tables."""
        found = document_points.rows(self.sources)
        if not found:
            return
        try:
            entry = self.store.load(document_points.TABLE, document_points.COLUMNS, found,
                                    source={"file": "documents", "sheet": "numbered points"},
                                    as_text=document_points.COLUMNS)
            self.points_table = entry["name"]
            pairs = document_points.pair_rows(self.sources)
            if pairs:
                entry = self.store.load(document_points.PAIR_TABLE,
                                        document_points.PAIR_COLUMNS, pairs,
                                        source={"file": "documents", "sheet": "paired points"},
                                        as_text=document_points.PAIR_COLUMNS[:5])
                self.pairs_table = entry["name"]
                self._load_references(pairs)
        except TableError:
            pass

    def _reference_sources(self):
        """[{document, headers, rows}] of the documents' tables: the Markdown tables of
        their text and the pack's source tables (a Word table, a sheet)."""
        found = [table for path, text in self.sources
                 for table in point_matrix.text_tables(path, text)]
        files = {entry["name"]: (entry.get("source") or {}).get("path") or
                 (entry.get("source") or {}).get("file") for entry in self.store.catalog()}
        for name, headers, rows in item_checks._source_tables(self.store, self._own_tables()):
            found.append({"document": files.get(name) or name, "headers": list(headers),
                          "rows": [["" if value is None else value for value in row]
                                   for row in rows]})
        return found

    def _load_references(self, pairs):
        compared = {row[0] for row in pairs}
        tables = point_matrix.reference_tables(self._reference_sources(), compared)
        links = point_matrix.references(pairs, tables, compared)
        self._points = point_matrix.Points(pairs, links, tables)
        found = point_matrix.rows(links)
        if found:
            entry = self.store.load(point_matrix.TABLE, point_matrix.COLUMNS, found,
                                    source={"file": "documents", "sheet": "point references"},
                                    as_text=point_matrix.COLUMNS)
            self.references_table = entry["name"]

    def _figures_lang(self):
        return spelling.lang_code(self.lang) or "en"

    def _load_figures(self):
        """44/7: the box's pre-calculation as a task table the plan selects from."""
        rows = task_figures.rows(self.figures, self._figures_lang())
        if not rows:
            return
        try:
            entry = self.store.load(task_figures.TABLE, task_figures.COLUMNS, rows,
                                    source={"file": "task", "sheet": "box pre-calculation"})
            self.figures_table = entry["name"]
        except TableError:
            self.figures = []

    def _validity(self):
        """X43: the items of the sources whose validity ends before the task's reference
        date or within its period (item_checks.validity), computed once."""
        if self.validity is False:
            self.validity = item_checks.validity(
                self.store, self.sources, self.request,
                skip=self._own_tables())
        return self.validity

    def _unregistered(self):
        """40/4 (UC16 .57): the ids a source table refers to that their register leaves
        out (TAN-0577), matched by the engine (item_checks.unregistered), computed once."""
        if self.registered is False:
            try:
                self.registered = item_checks.unregistered(
                    self.store, skip=self._own_tables())
            except Exception:  # noqa: BLE001 -- a fact the engine cannot compute: none
                self.registered = []
        return self.registered

    def _availability(self):
        """40/4 (UC16 .57): the months of the period in which an item's holder is available
        below its threshold, from the capacity plan (item_checks.availability), once."""
        if self.available is False:
            try:
                self.available = item_checks.availability(
                    self.store, self.sources, self.request,
                    skip=self._own_tables())
            except Exception:  # noqa: BLE001 -- a fact the engine cannot compute: none
                self.available = None
        return self.available

    def _histories(self):
        """AJ8: the items with more dated records, the latest of them their current one
        (latest_records.histories), computed once."""
        if self.histories is False:
            try:
                self.histories = latest_records.histories(
                    self.store, self.sources, skip=self._own_tables())
            except Exception:  # noqa: BLE001 -- a fact the engine cannot compute: none
                self.histories = {}
        return self.histories

    def _load_latest(self):
        """AL4 (.69, calibration): the items' dated records as a task table, so a step
        judges an item by its latest record also when that record is a document (a
        renewed certificate) and the source table the step reads holds an earlier date."""
        found = latest_records.rows(self._histories())
        if not found:
            return
        try:
            entry = self.store.load(latest_records.TABLE, latest_records.COLUMNS, found,
                                    source={"file": "documents", "sheet": "item records"},
                                    as_text=latest_records.COLUMNS[:4])
            self.latest_table = entry["name"]
        except TableError:
            pass

    def _horizon(self):
        """AL4: the date a due or expired verdict is judged at: the request's last date
        (the end of its period), else the box's date.

        55/1 (O6): the request's period may be written as a named month ("2027.
        február 28-ig"), which holds no full date the code reads; the window the request
        names (window_checks.window) is the period's end too."""
        days = [day for _, day in item_checks._dates(self.request)]
        window = window_checks.window(self.request, self.today)
        if window:
            days.append(window[1])
        return max(days) if days else self.today

    def _tolerances(self):
        """AL4 (.69, calibration): the documents' written deviations beyond their
        tolerance (tolerance_checks.points), when the request asks about tolerances;
        an earlier record of an item (a superseded certificate) left out. Once."""
        if self.tolerances is False:
            self.tolerances = []
            if tolerance_checks.asked(self.request):
                earlier = {record["source"] for history in self._histories().values()
                           for record in history["earlier"]}
                try:
                    self.tolerances = tolerance_checks.points(
                        self.store, self.sources, skip=self._own_tables(), earlier=earlier)
                except Exception:  # noqa: BLE001 -- a fact the engine cannot compute: none
                    self.tolerances = []
        return self.tolerances

    # -- rule sources --

    def _extract(self):
        """Lists the documents' parameters, rules and records, keeps the ones whose quote
        and number the code finds in the text, and loads them as a table."""
        groups, notes = office_extract.batches(self.sources)
        items = []
        for group in groups:
            reply = self._call("extract", None, office_extract.EXTRACTOR,
                               office_extract.prompt(group), None, office_extract.NUM_PREDICT)
            try:
                found = _json_object(reply).get("items")
            except _BadReply as e:
                # 54/4: a reply cut at its budget keeps its complete items
                found = office_extract.salvage(reply)
                notes.append("%s: %s%s" % (
                    ", ".join(path for path, _ in group), e,
                    "; the %d complete items before the cut are kept" % len(found)
                    if found else ""))
                if not found:
                    continue
            if isinstance(found, list):
                items += found
        kept, rejected = office_extract.verify(items, self.sources)
        self.extraction = {"items": kept, "rejected": rejected, "notes": notes}
        if kept:
            try:
                entry = self.store.load(office_extract.TABLE, office_extract.COLUMNS,
                                        office_extract.table_rows(kept),
                                        source={"file": "documents", "sheet": "extracted rules"})
                self.rules_table = entry["name"]
            except TableError as e:
                notes.append("the extracted rules could not be loaded: %s" % e)

    def _check_parameter(self, item):
        """The planner's parameter with its quote checked in the request or the documents;
        one that cannot be checked is kept as unverified."""
        if item["source"] == "box":
            # AJ7: the box's date is the one the prompts name, never another one
            day = tablestore_date(item.get("value_text") or item.get("value"))
            if day != self.today.isoformat():
                return dict(item, source="unverified")
            return dict(item, value=None, value_text=day, quote=None)
        if item["source"] not in ("request", "document", "answer"):
            return item
        quote = office_extract.normalize(item["quote"] or "")
        texts = [self.request, self.context, json.dumps(self.params, ensure_ascii=False)] + \
            [text for _, text in self.sources]
        in_text = any(quote in office_extract.normalize(text) for text in texts)
        in_table = not in_text and any(quote in line for line in self._table_lines())
        found = len(quote) >= office_extract.MIN_QUOTE and (in_text or in_table)
        if found and item["value"] is not None:
            checked = office_extract.value_in_quote(item["value"], item["unit"], quote)
            found = checked is not None
            if found:
                item = dict(item, value=office_extract.plain_number(checked[0]),
                            unit=checked[1] or None)
        if found and in_table and item["source"] == "request":
            # the words are a source table's, not the request's (UC20 .60 K11)
            item = dict(item, source="document")
        return item if found else dict(item, source="unverified")

    def _table_lines(self):
        """Normalized lines of the pack's source tables, for a parameter's quote (44/5 AF6:
        a requirement row of a CSV is not in the documents' text): per row its cells
        joined by "; " and by a space, and each cell after its header. The parameter and
        rule tables are left out (the planner's own values would check themselves)."""
        skip = {self.params_table, self.rules_table} - {None}
        lines = []
        for entry in self.store.catalog():
            if entry.get("kind") != "source" or entry["name"] in skip:
                continue
            if entry["name"] not in self._quote_lines:
                table = self.store.table(entry["name"])
                originals = {column["name"]: (column.get("original") or "").strip() or
                             column["name"] for column in entry.get("columns") or []}
                keep = [i for i, column in enumerate(table["columns"]) if column != ROW_COLUMN]
                headers = [originals.get(table["columns"][i], table["columns"][i]) for i in keep]
                found = []
                for row in table["rows"]:
                    cells = [_cell_text(row[i]) for i in keep]
                    found += ["; ".join(cells), " ".join(cells)]
                    found += ["%s: %s" % (header, cell) for header, cell in zip(headers, cells)
                              if cell]
                self._quote_lines[entry["name"]] = [office_extract.normalize(line)
                                                    for line in found]
            lines += self._quote_lines[entry["name"]]
        return lines

    def _basis_found(self, question):
        """Whether the words a question's default rests on (X23) are in the request, its
        context or parameters, or the pack's documents and table samples."""
        quote = office_extract.normalize(question.get("basis") or "")
        if len(quote) < office_extract.MIN_QUOTE:
            return False
        texts = [self.request, self.context, json.dumps(self.params, ensure_ascii=False),
                 self.description] + [text for _, text in self.sources]
        return any(quote in office_extract.normalize(text) for text in texts if text)

    def _earlier_answer(self, question):
        """The answer of an earlier run to `question`, asked then in the same or in other
        words (R-M13, X23b), or None."""
        asked = user_text(question["question"], self.lang)
        folded = fold_question(asked)
        for item in reversed(self.answered):
            if item["question"] and fold_question(item["question"]) == folded:
                return item["answer"]
        return next((item["answer"] for item in reversed(self.answered)
                     if item["question"] and repeats(
                         asked, [user_text(option, self.lang)
                                 for option in question["options"]],
                         item["question"], item["answer"])), None)

    def _drop_judgements(self, plan):
        """40/5: the plan's questions that ask the user to judge a commitment's difference
        from its requirement leave the questions; an assumption says why. 41/1: so do the
        questions whether a list has an item past its last code (UC14 .58: "KOV-13?",
        item_checks.beyond_lists). A question the caller answered stays."""
        kept = []
        for question in plan["questions"]:
            asked = question["name"] not in self.params and \
                self._earlier_answer(question) is None
            beyond = item_checks.beyond_lists(
                self.store, question.get("question"), self.sources,
                skip=self._own_tables()) if asked else []
            if asked and judges_deviation(question):
                plan["assumptions"].append(JUDGED_NOTE % question["name"])
            elif beyond:
                plan["assumptions"].append(BEYOND_NOTE % (question["name"],
                                                          ", ".join(beyond)))
            else:
                kept.append(question)
        plan["questions"] = kept

    def _source_questions(self, plan):
        """X44b (UC16 .51): the questions of a plan that would stop the task though they
        name an id or a code the source tables or documents hold (R04, D-1055, TAN-0630):
        "is the first-aid certificate of R04 valid until the end?" is answered by the
        files (and the engine's dates), not by the user. A question the caller answered,
        or whose default the sources' words state, is not one."""
        asking = []
        open_questions = []
        for question in plan["questions"]:
            if question["name"] in self.params or self._earlier_answer(question) is not None:
                continue
            if question["default"] not in (None, "") and self._basis_found(question):
                continue
            open_questions.append(question["question"])
            named = item_checks.ids(question["question"])
            if named:
                asking.append((question["question"], named))
        if not open_questions:
            return []
        held = item_checks.source_ids(self.store, self.sources) if asking else set()
        found = [text for text, named in asking if named & held]
        # 54/7 (AL10, O2 HU): "was the acoustic partition (Hangszigetelő előtétfal) ordered?"
        # names an item of the price list by its description, not by its code
        tables = item_checks._source_tables(self.store, self._own_tables())
        found += [text for text in open_questions
                  if text not in found and names_source_item(text, tables)]
        return found

    def _settle_parameters(self):
        """task_parameters: the caller's params, the plan's parameters the caller did not
        give, and with ask="assume" the default of each open question. Returns the
        questions still open."""
        rows, names = [], set()
        for name, value in self.params.items():
            key = clean_name(str(name), "")
            if not key or key in names:
                continue
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                value = json.dumps(value, ensure_ascii=False)
            number, text = _scalar(value)
            if no_value(value):
                # 39/2: no literal "Egyik sem" for the queries to filter or compute with
                number = text = None
                self.plan["assumptions"].append(NO_VALUE_NOTE % key)
            names.add(key)
            rows.append({"name": key, "value": number, "value_text": text, "unit": None,
                         "source": "user", "quote": None})
        for item in self.plan["parameters"]:
            if item["name"] in names:
                continue
            item = self._check_parameter(item)
            if item["source"] == "unverified":
                self.plan["assumptions"].append(UNVERIFIED_NOTE % item["name"])
            names.add(item["name"])
            rows.append(item)
        open_questions = []
        for question in self.plan["questions"]:
            if question["name"] in names:
                question["status"] = "answered" if any(
                    row["name"] == question["name"] and row["source"] == "user"
                    for row in rows) else "decided"
                continue
            earlier = self._earlier_answer(question)
            if earlier is not None:
                # Asked again: the earlier answer stands (R-M13, X23b).
                number, text = _scalar(earlier)
                if no_value(earlier):
                    number = text = None
                    self.plan["assumptions"].append(NO_VALUE_NOTE % question["name"])
                names.add(question["name"])
                rows.append({"name": question["name"], "value": number, "value_text": text,
                             "unit": None, "source": "user", "quote": None})
                question["status"] = "answered"
                continue
            grounded = question["default"] not in (None, "") and self._basis_found(question)
            if grounded or (self.ask in (ASK_ASSUME, ASK_UNATTENDED)
                            and question["default"] not in (None, "")):
                # X23: the request or a document states the answer: the task computes
                # with it, and the report says it was assumed and on what words
                number, text = _scalar(question["default"])
                names.add(question["name"])
                rows.append({"name": question["name"], "value": number, "value_text": text,
                             "unit": None, "source": "default",
                             "quote": question["basis"] if grounded else None})
                question["status"] = "assumed"
                question["basis_found"] = grounded
            else:
                question["status"] = "open"
            open_questions.append(question)
        self.parameters = rows
        # the recipes' questions (K1: a recipe left out goes on to the plan) stay
        self.questions = [question for question in self.questions
                          if question not in self.plan["questions"]] + self.plan["questions"]
        if rows and not self._stops_at(open_questions):
            try:
                entry = self.store.load(PARAMS_TABLE, PARAM_COLUMNS,
                                        [[row[column] for column in PARAM_COLUMNS]
                                         for row in rows],
                                        source={"file": "task", "sheet": "parameters"})
                self.params_table = entry["name"]
            except TableError as e:
                self.plan["assumptions"].append("the parameters could not be stored: %s" % e)
        return open_questions

    # -- recipes --

    def _recipes_done(self):
        return [record for record in self.recipe_runs if record["status"] == office_recipes.DONE]

    def _recipe_outputs(self):
        """(record, output) of every output table of the recipes that ran."""
        return [(record, output) for record in self._recipes_done()
                for output in record.get("outputs") or []]

    def _method_text(self, method, analyst=False):
        computed = any(record["method"] == method.id for record in self._recipes_done())
        return method.text(analyst=analyst, computed=computed)

    def _corpus(self):
        """The texts a bound value must be written in."""
        texts = [self.request, self.context, json.dumps(self.params, ensure_ascii=False),
                 self.description]
        texts += [text for _, text in self.sources]
        for entry in self.store.catalog():
            if entry["kind"] != "source":
                continue
            texts += [str(value) for value in (entry.get("source") or {}).values()
                      if isinstance(value, (str, int, float))]
            texts += [column.get("original") or "" for column in entry["columns"]]
        return office_recipes.Corpus(texts)

    def _choose_methods(self):
        """The methods for the task, chosen once: the ones the selector picks from the
        library's catalog, the best fitting first, then the ones whose keywords the
        request's words match. The words are a hint, never the only way in; a reply that
        cannot be read leaves their choice."""
        if self.chosen is not None:
            return self.chosen
        # A short follow-up ("put it in a table") names no method: the request
        # the conversation started with does.
        words = " ".join(text for text in (self.origin, self.request) if text)
        suggested = self.library.match(words) if self.library else []
        self.chosen = list(suggested)
        if not self.library or all(method in suggested
                                   for method in self.library.methods.values()):
            return self.chosen
        self.selection = {"suggested": [method.id for method in suggested], "chosen": [],
                          "unknown": [], "why": "", "error": None}
        lines = ["REQUEST: %s" % self.request]
        if self.params:
            lines.append("PARAMETERS: %s" % json.dumps(self.params, ensure_ascii=False))
        if self.context:
            lines += ["", self.context]
        lines += ["", self.description]
        if self.sources:
            lines += ["", "DOCUMENTS: %s" % ", ".join(path for path, _ in self.sources)]
        lines += ["", "METHOD LIBRARY:", self.library.catalog()]
        if suggested:
            lines += ["", "THE REQUEST'S WORDS MATCH THE KEYWORDS OF: %s"
                      % ", ".join(method.id for method in suggested)]
        reply = self._call("select", None, SELECTOR.replace("{max}", str(MAX_CHOSEN)),
                           "\n".join(lines), None, SELECT_NUM_PREDICT)
        try:
            data = _json_object(reply)
        except _BadReply as e:
            self.selection["error"] = str(e)
            return self.chosen
        names = data.get("methods") if isinstance(data.get("methods"), list) else []
        picked = []
        for name in names:
            # the catalog writes "id (vN)": a reply may copy the version too
            found = re.match(r"\s*([A-Za-z][A-Za-z0-9_]*)", name) if isinstance(name, str) \
                else None
            method = self.library.get(found.group(1).lower()) if found else None
            if method is None:
                self.selection["unknown"].append(str(name)[:MAX_NAME_CHARS])
            elif method not in picked:
                picked.append(method)
        picked = picked[:MAX_CHOSEN]
        self.selection.update(chosen=[method.id for method in picked],
                              why=str(data.get("why") or "").strip()[:600])
        self.chosen = picked + [method for method in suggested if method not in picked]
        return self.chosen

    def _run_recipes(self):
        """Binds and runs the recipes of the methods chosen for the task (see
        office_recipes.py). A recipe that does not fit, or whose binding stays wrong, leaves
        the task to the free plan; an input the pack lacks stops the task (data_missing)."""
        if not (self.recipes and self.library):
            return
        methods = [method for method in self._choose_methods()
                   if method.recipe][:MAX_RECIPES]
        for method in methods:
            record = {"method": method.id, "version": method.version, "status": None,
                      "attempts": 0, "reviewed": None, "binding": None, "steps": [], "checks": [],
                      "error": None}
            self.recipe_runs.append(record)
            run = self._bind(method, record)
            if self._waiting():
                return
            if run is None:
                continue
            record["status"] = office_recipes.DONE
            record["outputs"] = run.outputs()
            self.recipe_tables.update(run.result_tables())
            schema = self.store.schema_text(run.result_tables(), sample_rows=RECIPE_SAMPLE_ROWS)
            self.recipe_lines += office_recipes.context_lines(method, run, schema)

    def _bind(self, method, record):
        """The binder's calls for one recipe; the Run on success, else None."""
        recipe = method.recipe
        system = office_recipes.binder_system(recipe)
        user = office_recipes.binder_prompt(self._context(), method)
        corpus = self._corpus()
        task_tables = self._task_tables() + self._point_tables()
        history, prompt, attempt, reviewed = None, user, 0, False
        while attempt < BIND_ATTEMPTS:
            attempt += 1
            last = attempt == BIND_ATTEMPTS
            record["attempts"] = attempt
            reply = self._call("bind", method.id, system, prompt, history,
                               office_recipes.NUM_PREDICT)
            # the correction sees the request and its own last reply, not every attempt
            history = [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
            try:
                binding = office_recipes.parse_binding(reply, recipe, self.store, corpus,
                                                       exclude=task_tables)
            except office_recipes.BindingError as e:
                record.update(status=office_recipes.INVALID, error=str(e))
                prompt = ("Your reply could not be used: %s. Reply with the whole binding as "
                          "one JSON object." % e)
                continue
            record["binding"] = binding.record()
            if not binding.fits:
                record.update(status=office_recipes.NOT_FITTING, error=None)
                return None
            if binding.problems():
                if not last:
                    prompt = office_recipes.binding_feedback(binding)
                    continue
                if binding.lacking or binding.broken:
                    self._recipe_missing(record, binding.lacking + binding.broken)
                    return None
                record.update(status=office_recipes.INVALID,
                              error="; ".join(binding.errors + binding.role_errors))
                return None
            gaps = office_recipes.binding_gaps(binding, recipe)
            if gaps and not reviewed:
                # one look at what the binding leaves out; not a correction
                reviewed = True
                record["reviewed"] = gaps
                attempt -= 1
                prompt = office_recipes.review_prompt(gaps, recipe, binding)
                continue
            undecided = office_recipes.undecided(binding, recipe)
            if undecided:
                if not last:
                    prompt = office_recipes.undecided_prompt(undecided, recipe, self.lang)
                    continue
                self._recipe_undecided(record, method, binding, undecided)
                return None
            run = office_recipes.Run(recipe, binding, self.store)
            try:
                run.execute()
            except office_recipes.RunError as e:
                record.update(status=office_recipes.FAILED, error=str(e), steps=run.steps)
                if last:
                    return None
                prompt = ("The method's SQL failed on your binding: %s\nCheck the tables and "
                          "columns you bound. Reply with the whole binding as one JSON object."
                          % e)
                continue
            record.update(steps=run.steps, checks=run.checks, error=None)
            stopping = run.stopping()
            if stopping:
                if last:
                    run.drop()
                    self._recipe_missing(record, ["%s (%d rows)" % (check["rule"], check["rows"])
                                                  for check in stopping])
                    return None
                prompt = office_recipes.checks_feedback(run)
                run.drop()
                continue
            return run
        return None

    def _recipe_missing(self, record, what):
        """K1: the pack lacks what a recipe needs: the recipe does not run, the task goes on
        with the free plan, and what is lacking is an open point (data_missing at the end)."""
        record.update(status=office_recipes.MISSING,
                      error="the work pack lacks: %s" % "; ".join(what))
        self._lacking(["%s: %s" % (record["method"], item) for item in what])

    def _lacking(self, missing, point=True):
        """Inputs no source holds, found before the plan: the planner and the later prompts
        see them (MISSING_INPUTS), and a task without a sample ends partial (data_missing).
        `point`: each is an open point too (not when a question already names it)."""
        if point:
            self._assume_missing(missing)
        else:
            self.missing_lines += [_NO_COLUMN.sub("", str(text)) for text in missing]
        if not self.sample:
            self.missing += missing

    def _recipe_undecided(self, record, method, binding, items):
        """A decisive role the binding leaves null: the recipe does not run. With ask="stop"
        the task asks for it, unless the caller answered already; otherwise the role is an
        input no source holds (K1): the free plan goes on, the task ends partial."""
        where = office_recipes.undecided_roles(items)
        tables = {role: [table for name, role_, table in items if "%s.%s" % (name, role_) == role]
                  for role in where}
        record.update(status=office_recipes.UNDECIDED,
                      error="the binding leaves null what decides the figures: %s" % "; ".join(
                          "%s (%s)" % (role, ", ".join(tables[role])) for role in where))
        asked = {office_recipes.fold(role): text for role, text in binding.questions.items()}
        questions = []
        for role in where:
            name = clean_name(role.replace(".", "_"), "")
            input_name, _, role_name = role.partition(".")
            meaning = next(item["meaning"] for item in method.recipe.input(input_name)["roles"]
                           if item["name"] == role_name)
            questions.append({
                "name": name, "question": asked.get(office_recipes.fold(role)) or (
                    "%s: %s. The documents do not state it for %s; what is it for each?"
                    % (role, meaning, ", ".join(tables[role])))[:office_recipes.MAX_QUESTION],
                "options": [], "default": None, "why": "method %s v%d: %s" % (
                    method.id, method.version, meaning), "status": "open"})
        answered = {clean_name(str(key), "") for key in self.params}
        if self.ask != ASK_ASSUME and not all(item["name"] in answered for item in questions):
            self.questions += [item for item in questions if item["name"] not in answered]
            return
        for item in questions:
            if item["name"] in answered:
                item["status"] = "answered"
        self.questions += questions
        # K1: the recipe does not run; the free plan goes on without what it lacks
        self._lacking(["%s: %s (%s)" % (method.id, role, ", ".join(tables[role]))
                       for role in where], point=False)

    # -- planning --

    def _planner_system(self):
        on = bool(self.library)
        rules = PLANNER_RULES_TABLE.replace("{table}", self.rules_table) \
            if self.rules_table else ""
        methods_rule = (PLANNER_METHODS_RULE if on else "") + \
            (PLANNER_RECIPE_RULE if self._recipes_done() else "")
        system = (PLANNER.replace("{rules_table}", rules)
                  .replace("{methods_source}", PLANNER_METHODS_SOURCE if on else "(3) ")
                  .replace("{methods_rule}", methods_rule)
                  .replace("{methods_param}", ", method" if on else "")
                  .replace("{methods_json}", PLANNER_METHODS_JSON if on else "")
                  .replace("{lang}", self.lang)
                  .replace("{max_steps}", str(self.limits.max_steps)))
        if self.prose:
            system += PLANNER_PROSE_RULE
        if task_report.wants_management_summary(self.request):
            system += ("\nThe report editor writes the requested management summary from the "
                       "final tables. Keep its figures in output steps and do not list the "
                       "summary under not_covered or write it in SQL. For relative change, "
                       "plan a control reconciling the two amounts and the ratio "
                       "(new minus prior, divided by prior); percentage display is separate.")
        if llm.strict():
            system += STRICT_LABEL_RULE.replace("{lang}", self.lang)
        return system + ("\n\n" + self.background if self.background else "")

    def _library_text(self):
        if not self.library:
            return ""
        matched = self._choose_methods()
        self.offered = [method.ref() for method in matched]
        lines = ["", "METHOD LIBRARY (tested methods; follow one only when it fits):",
                 self.library.catalog()]
        if matched:
            lines += ["", "THE METHODS THE REQUEST SUGGESTS:"]
            lines += [self._method_text(method) for method in matched]
        return "\n".join(lines)

    def _recomputing(self, plan):
        """The plan's steps that read a source table a recipe has computed from, with the
        tables they read."""
        bound = {}
        for record in self._recipes_done():
            for sources in (record["binding"] or {}).get("inputs", {}).values():
                for source in sources:
                    bound.setdefault(source["table"], record["method"])
        return [(step["name"], [name for name in step["uses"] if name in bound])
                for step in plan["steps"] if any(name in bound for name in step["uses"])]

    @staticmethod
    def _plan_cut(record, budget=PLAN_NUM_PREDICT):
        """The planner's reply stopped at its budget: the model's done_reason, or for a
        model that does not tell, an answer as long as the budget with no reasoning in it
        (with thinking, the token count holds the reasoning too)."""
        if "cut" in record:
            return bool(record["cut"])
        thinking = llm.thinking_on() if record.get("think") is None else \
            record["think"] is not False
        return not thinking and (record.get("tokens") or 0) >= budget

    def _plan(self):
        """AE9: a planner prompt the model's context cannot hold (a batch of ~90 quotes with
        the planner's larger document text) is asked again with the text budget of every
        other call, then, when the extracted items hold the documents' data, without the
        texts; the result says which (`plan_texts`)."""
        while True:
            try:
                return self._plan_once()
            except _TooLong:
                if self.plan_texts and self.plan_texts != self.texts and self.texts:
                    self.plan_texts, self.plan_texts_cut = self.texts, "shared"
                elif self.plan_texts and self.rules_table:
                    self.plan_texts, self.plan_texts_cut = "", "none"
                else:
                    raise

    def _prose_from_text(self):
        """Whether a plan without steps is a valid answer to a prose request: only when
        documents give the text, or no table holds a row. A presentation asked of a
        spreadsheet alone (no document text) is written from the steps' tables, so a
        planner that leaves them out is asked again."""
        if not self.prose:
            return False
        if self.sources:
            return True
        return not any(entry.get("rows") for entry in self.store.catalog()
                       if entry.get("kind") == "source")

    def _plan_once(self):
        system = self._planner_system()
        user = self._context(planner=True) + self._library_text()
        tables = [entry["name"] for entry in self.store.catalog()] + [PARAMS_TABLE]
        history, prompt, error, kept = None, user, None, None
        attempts, asked_missing, unsure, textual = PLAN_ATTEMPTS, False, None, None
        again = None
        budget = PLAN_NUM_PREDICT
        while attempts > 0:
            attempts -= 1
            reply = self._call("plan", None, system, prompt, history, budget)
            try:
                plan = parse_plan(reply, tables, self.limits.max_steps, self.library,
                                  allow_empty=bool(self._recipe_outputs()) or
                                  self._prose_from_text())
            except _BadReply as e:
                error = str(e)
                if unsure:
                    # the second look gave nothing usable: the first plan stands
                    return unsure
                forced = self._tabular_plan(reply, tables, error)
                textual = forced or self._textual_plan(reply, tables, error) or textual
                if forced:
                    self._tabular_fallback = True
            else:
                self._drop_judgements(plan)
                if unsure:
                    return plan
                recomputing = [] if kept else self._recomputing(plan)
                unfound = [] if kept or not self._recipes_done() else \
                    [need["data"] for need in plan["needs"] if not need["found"]]
                missing = [] if asked_missing or kept or self.sample or recomputing or \
                    unfound else self._missing_inputs(plan["needs"], plan["parameters"])
                asking = [] if kept or self.sample or recomputing or unfound or missing \
                    else self._source_questions(plan)
                if not recomputing and not unfound and not missing and not asking:
                    return plan
                if missing:
                    # R-K6: once, before the task stops for them: a need the request, a
                    # document or a table holds is often only named wrong
                    asked_missing, unsure, attempts = True, plan, attempts + 1
                    again = PLAN_MISSING_AGAIN % "; ".join(missing)
                elif asking:
                    # X44b: once, before the task stops for what the files answer
                    unsure, attempts = plan, attempts + 1
                    again = PLAN_QUESTIONS_AGAIN % " | ".join(asking)
                else:
                    # once: the computed figures belong on the recipe's tables
                    kept = plan
                error = None
            cut = bool(error) and self._plan_cut(self.calls[-1], budget)
            if cut and budget < PLAN_CUT_NUM_PREDICT:
                # X26: once, the same prompt with a larger budget; it does not count as an
                # attempt (a "shorter plan" dropped the coded items the steps needed)
                budget, attempts = PLAN_CUT_NUM_PREDICT, attempts + 1
                continue
            # the retry sees the request and its own last reply, not every attempt
            history = [{"role": "user", "content": user},
                       {"role": "assistant", "content": reply}]
            if cut:
                # cut at the budget: shown its own cut reply, the model writes it again
                # to the same length (qwen4); asked afresh for a shorter plan instead
                history, prompt = None, user + PLAN_CUT_AGAIN
                continue
            if error:
                prompt = ("Your reply could not be used: %s. Reply again with the whole plan as "
                          "one JSON object." % error)
            elif unsure:
                prompt = again
            else:
                notes = []
                if recomputing:
                    notes.append(
                        "These steps read source tables whose figures a method has computed "
                        "already: %s. Build them on the tables COMPUTED BY METHOD instead; read "
                        "a source table only for what those tables do not hold." % "; ".join(
                            "%s reads %s" % (name, ", ".join(read))
                            for name, read in recomputing))
                if unfound:
                    notes.append(
                        "These needs name no table: %s. Where a table COMPUTED BY METHOD or of "
                        "the pack holds one, name it under found; leave found empty only for "
                        "what nothing holds." % "; ".join(unfound))
                prompt = "%s Reply again with the whole plan as one JSON object." % " ".join(notes)
        if unsure:
            return unsure
        if kept:
            return kept
        if textual:
            if getattr(self, "_tabular_fallback", False):
                return textual
            # X20: a pack of documents the planner found nothing to compute in (UC04, the
            # comparison of two contracts): its plan is kept, the text is the documents'
            self.text_only = True
            return textual
        raise _Stop("plan_invalid", "the planner gave no usable plan: %s" % error)

    def _tabular_plan(self, reply, tables, error):
        """Turn a refused list/check plan into one auditable output step over the sources."""
        request = item_checks.fold(self.request)
        documents = re.search(
            r"(?:contract|agreement|document|szerzodes|dokument|vertrag|dokumentversion)",
            request)
        comparison = re.search(
            r"(?:compar|difference|change|redline|hasonlit|elt[e]?r|valtozas|"
            r"vergleich|anderung|abweich)", request)
        if error != EMPTY_STEPS or self.prose or (documents and comparison) or                 not uniform_checks._LIST_REQUEST.search(request):
            return None
        try:
            raw = _json_object(reply)
        except _BadReply:
            return None
        if raw.get("steps") not in (None, []):
            return None
        uses = [entry["name"] for entry in self.store.catalog()
                if entry.get("kind") == "source" and entry.get("rows")][:12]
        if not uses:
            return None
        raw = dict(raw)
        raw["steps"] = [{
            "name": "result", "task": self.request, "uses": uses,
            "output": True, "title": str(raw.get("summary") or self.request)[:160],
        }]
        try:
            return parse_plan(json.dumps(raw, ensure_ascii=False), tables, self.limits.max_steps,
                              self.library)
        except _BadReply:
            return None

    def _textual_plan(self, reply, tables, error):
        """X20: the plan refused only for its empty steps list, when the pack holds
        documents' text and the planner named the request's parts no table answers
        (not_covered): a valid answer for a text task, else None."""
        if error != EMPTY_STEPS or not self.sources:
            return None
        try:
            plan = parse_plan(reply, tables, self.limits.max_steps, self.library,
                              allow_empty=True)
        except _BadReply:
            return None
        return plan if plan["not_covered"] else None

    def _skip_recipe_controls(self):
        """Drops the plan's controls that compare only tables a recipe computed: the recipe's
        own checks have passed on them, and a re-check written by the planner can only
        misread how they follow from each other."""
        if not self.recipe_tables:
            return
        kept = []
        for control in self.plan["controls"]:
            if control["uses"] and all(name in self.recipe_tables for name in control["uses"]):
                self.controls_skipped.append(dict(control))
            else:
                kept.append(control)
        self.plan["controls"] = kept

    # -- steps --

    def _method_lines(self):
        methods = [self.library.get(method_id) for method_id in self.plan["methods"]] \
            if self.library else []
        if any(methods):
            return ["", "METHODS THE PLAN FOLLOWS:"] + \
                [self._method_text(method, analyst=True) for method in methods if method]
        if self.library and self.offered:
            # the planner often follows a suggested method without naming it
            suggested = [self.library.get(ref["id"]) for ref in self.offered]
            return ["", "METHODS THE REQUEST SUGGESTS (the plan names none; use their rules "
                    "only where they fit this step):"] + \
                [self._method_text(method, analyst=True) for method in suggested if method]
        return []

    def _analyst_prompt(self, step, done):
        lines = [self._context(), "", "PLAN: %s" % (self.plan["summary"] or "-")]
        if self.plan["assumptions"]:
            lines.append("ASSUMPTIONS: %s" % "; ".join(self.plan["assumptions"]))
        lines.append("STEPS:")
        for index, other in enumerate(self.plan["steps"], 1):
            lines.append("%d. %s%s: %s" % (index, other["name"],
                                           " (output)" if other["output"] else "",
                                           other["task"]))
        lines += self._method_lines()
        if done:
            lines += ["", "RESULTS OF EARLIER STEPS:",
                      self.store.schema_text(done, sample_rows=SAMPLE_ROWS)]
        lines += ["", "WRITE THE QUERY OF STEP %s%s." % (
            step["name"], " (an output step: round the final figures)" if step["output"] else ""),
            "TASK: %s" % step["task"]]
        if step["uses"]:
            lines.append("SUGGESTED INPUTS: %s" % ", ".join(step["uses"]))
        return "\n".join(lines)

    def _names(self, sql):
        """The columns of every table, and the tables a query names."""
        columns = {entry["name"]: ([ROW_COLUMN] if entry["kind"] == "source" else []) +
                   [column["name"] for column in entry["columns"]]
                   for entry in self.store.catalog()}
        words = set(re.findall(r"[a-z_][a-z0-9_]*", sql.lower()))
        return columns, [name for name in columns if name in words]

    def _missing_name(self, sql, error):
        """(the wrong name, the names it may be meant as), from a refusal."""
        missing = re.search(r"no such (table|column): ([\w.]+)", str(error))
        if not missing:
            return None, []
        columns, named = self._names(sql)
        if missing.group(1) == "table":
            pool = list(columns)
        else:
            pool = sorted({c for name in (named or columns) for c in columns[name]})
        return missing.group(2).rsplit(".", 1)[-1], pool

    def _repair_hint(self, sql, error):
        """What helps to correct a refused query: the columns of the tables it names, the
        nearest existing name to one it got wrong, and how to settle an ambiguous name."""
        columns, named = self._names(sql)
        lines = ["%s: %s" % (name, ", ".join(columns[name])) for name in named]
        wrong, pool = self._missing_name(sql, error)
        if wrong:
            if "no such table" in str(error):
                lines.append("Existing tables: %s" % ", ".join(pool))
            near = difflib.get_close_matches(wrong.lower(), pool, n=3, cutoff=0.6)
            if near:
                lines.append("%s does not exist; did you mean %s?" % (wrong, " or ".join(near)))
        qualified = re.search(r"no such column: (\w+)\.(\w+)", str(error))
        if qualified:
            lines += self._alias_hint(sql, qualified.group(1), qualified.group(2), columns)
        ambiguous = re.search(r"ambiguous column name: ([\w.]+)", str(error))
        if ambiguous:
            lines += self._ambiguous_hint(ambiguous.group(1), columns, named)
        syntax = sql_repair.syntax_hint(sql, error)
        if syntax:
            lines.append(syntax)
        arity = sql_repair.arity_hint(error)
        if arity:
            lines.append(arity)
        return "\n".join(lines)

    @staticmethod
    def _alias_hint(sql, alias, column, columns):
        """What alias.column got wrong: the table the alias stands for, and where the
        column really is (another table, or a name the query gives in a subquery)."""
        alias, column = alias.lower(), column.lower()
        tables = sorted({table for name, table in _aliases(sql) if name == alias})
        lines = []
        for table in tables:
            if table in columns:
                lines.append("%s stands for %s, which has no column %s." % (alias, table, column))
            else:
                lines.append("%s stands for %s, a subquery of this query: %s is not among the "
                             "columns it selects." % (alias, table, column))
        holders = [table for table in columns if table not in tables and
                   column in (c.lower() for c in columns[table])]
        if holders:
            lines.append("%s is a column of %s." % (column, " and ".join(holders)))
        if re.search(r"\bas\s+%s\b" % re.escape(column), sql, re.IGNORECASE):
            lines.append("%s is a name this query gives (AS %s) in another subquery: it can be "
                         "read only through the alias of that subquery." % (column, column))
        return lines

    @staticmethod
    def _ambiguous_hint(name, columns, named):
        alias, _, column = name.rpartition(".")
        if alias:
            return ["The alias %s stands for more than one table or subquery in the same "
                    "scope: give each its own alias." % alias]
        holders = [table for table in named
                   if column.lower() in (c.lower() for c in columns[table])]
        lines = ["%s is a column of %s: write it with the alias of the table it is meant "
                 "from (alias.%s) everywhere, in SELECT, ON, WHERE, GROUP BY and ORDER BY. "
                 "A SELECT * over a join repeats such columns: list the columns instead, "
                 "each output name once." % (column, " and ".join(holders) or
                                             "more than one table", column)]
        if column.lower() == ROW_COLUMN:
            lines.append("%s is the source row number of every source table; keep the ones "
                         "the result needs under their own names (e.g. a.%s AS a_row)."
                         % (ROW_COLUMN, ROW_COLUMN))
        return lines

    def _respell(self, sql, error):
        """The query with a misspelt table or column name replaced, when exactly one existing
        name is that close; None otherwise. String literals are left alone."""
        wrong, pool = self._missing_name(sql, error)
        if not wrong or len(wrong) < RESPELL_MIN_CHARS:
            return None
        near = difflib.get_close_matches(wrong.lower(), pool, n=2, cutoff=RESPELL_CUTOFF)
        if len(near) != 1:
            return None
        pattern = re.compile(r"(?<![\w.])((?:\w+\.)?)%s(?!\w)" % re.escape(wrong), re.IGNORECASE)
        parts = re.split(r"('(?:[^']|'')*')", sql)
        fixed = "".join(part if index % 2 else pattern.sub(lambda m: m.group(1) + near[0], part)
                        for index, part in enumerate(parts))
        return (fixed, wrong, near[0]) if fixed != sql else None

    def _query(self, step, sql, shape=None):
        """Runs the step's query; misspelt names and the usual slips of a UNION (X33,
        sql_repair.py) are corrected without asking the model. A repaired query runs
        through the same store.query, under the same rules. `shape(result)`: a reason to
        refuse the result before the guard reads it (39/2), raised as _Reshaped."""
        repaired = False
        wide = sql_repair.narrow(sql)
        if wide:
            # 36/1: never valid where it stands; written in ASCII before the first run
            sql = wide[0]
            step["respelt"].append("syntax: %s" % "; ".join(wide[1]))
        for _ in range(RESPELL_ROUNDS + 1):
            step["sql"] = sql
            try:
                return self._repeats(step, self._guarded(step, sql, shape))
            except TableError as e:
                respelt = self._respell(sql, e)
                if respelt:
                    sql = respelt[0]
                    step["respelt"].append("%s -> %s" % respelt[1:])
                    continue
                fixed = None if repaired or not SQL_SYNTAX_ERROR.search(str(e)) \
                    else sql_repair.repair(sql)
                if not fixed:
                    raise
                repaired, sql = True, fixed[0]
                step["respelt"].append("syntax: %s" % "; ".join(fixed[1]))
        step["sql"] = sql
        return self._repeats(step, self._guarded(step, sql, shape))

    def _guarded(self, step, sql, shape):
        found = self.store.query(sql, name=step["name"])
        result = self._guard(step, self._shaped(found, shape))
        if found.get("unread_dates") and isinstance(result, dict):
            result.setdefault("unread_dates", found["unread_dates"])
        if found.get("unread_numbers") and isinstance(result, dict):
            result.setdefault("unread_numbers", found["unread_numbers"])
            result.setdefault("unread_number_reads", found.get("unread_number_reads") or {})
        return result

    def _repeats(self, step, result):
        """AJ2: the rows the query repeated, against the base tables it was derived from and
        the documents' text (repeated_rows.find): identical surplus copies go from the
        stored table before any later step reads it; what was found is the step's
        "repeated" (the groups removed, the same item of two files, a join's repeats)."""
        step["repeated"] = None
        try:
            bases = repeated_rows.base_tables(self.store, result.get("sources") or ())
        except TableError:
            return result
        found = repeated_rows.find(result["rows"], bases, self.sources)
        if found["surplus"]:
            self.store.delete_rows(result["name"], found["surplus"])
            gone = set(found["surplus"])
            result["rows"] = [row for index, row in enumerate(result["rows"])
                              if index not in gone]
            result["row_count"] = len(result["rows"])
        if found["groups"] or found["files"] or found["joined"]:
            step["repeated"] = {key: found[key] for key in ("groups", "files", "joined")}
        return result

    def _shaped(self, result, shape):
        problem = shape(result) if shape else None
        if problem:
            self.store.drop(result["name"])
            raise _Reshaped(problem)
        return result

    def _table_shape(self, name, table=None):
        """{columns, labels, rows} of a stored table, for compliance_guard.reshaped."""
        table = table or self.store.table(name)
        return {"columns": list(table["columns"]),
                "labels": {label["name"]: label["label"]
                           for label in self.store.column_labels(name)},
                "rows": [list(row) for row in table["rows"]]}

    def _guard(self, step, result):
        """X26: a compliance matrix's "met" that no commitment of its own requirement
        backs is downgraded in the stored table (compliance_guard.py), before any later
        step reads it; a slipped commitment leaves the row or moves to its own requirement
        (the fix's cells). The corrections are kept on the step and reported."""
        labels = {label["name"]: label["label"]
                  for label in self.store.column_labels(result["name"])}
        if self._registers is None:
            # the source tables are the registers a "met" row's record is checked in
            self._registers = [
                {"name": name, "headers": headers, "rows": rows}
                for name, headers, rows in item_checks._source_tables(
                    self.store, self._own_tables())]
        changes = {}
        # 36/2 (UC16 .53): a markdown table's row pasted into a cell takes its own value
        piped, left = item_checks.table_cells(result["columns"], labels, result["rows"],
                                              self.sources)
        step["piped"] = [{"row": row, "column": column} for row, column in left]
        for (row, column), value in piped.items():
            changes.setdefault(column, {})[row] = value
            result["rows"][row][result["columns"].index(column)] = value
        # 38/1 (UC14 .54): the requirement cells verbatim from the register's row of their
        # code; a row that had described another requirement keeps no verdict of its own
        restored, step["restored"] = requirement_register.restore(
            result["columns"], labels, result["rows"], self._registers)
        for (row, column), value in restored.items():
            changes.setdefault(column, {})[row] = value
            result["rows"][row][result["columns"].index(column)] = value
        fixes = compliance_guard.review(result["columns"], labels, result["rows"], self.lang,
                                        records=self._registers, texts=self.sources)
        fixes = requirement_register.marked(result["columns"], labels, result["rows"], fixes,
                                            step["restored"], self.lang)
        # 39/1 (UC14 .56): a "no commitment" whose subject the offer's lines name is not
        # established; the reviewer judges it again from those lines
        fixes, step["overlooked"] = offer_lookup.overlooked(
            result["columns"], labels, result["rows"], fixes, self.sources, self.lang,
            records=self._registers)
        # 37/1 (UC14 .53): a row whose reasoning the guard rejected is asked once more;
        # the row the guard then accepts replaces it, else its mark stays
        regenerated, step["regenerated"] = self._regenerate(step, result, labels, fixes)
        if regenerated:
            fixes = [fix for fix in fixes if fix["row"] not in regenerated]
            for number, row in regenerated.items():
                for position, column in enumerate(result["columns"]):
                    if row[position] != result["rows"][number][position]:
                        changes.setdefault(column, {})[number] = row[position]
                result["rows"][number] = list(row)
        step["guarded"] = fixes
        for fix in fixes:
            for cell in [{"column": fix["column"], "new": fix["new"]}] + fix.get("cells", []):
                changes.setdefault(cell["column"], {})[fix["row"]] = cell["new"]
                result["rows"][fix["row"]][result["columns"].index(cell["column"])] = \
                    cell["new"]
        for column, values in changes.items():
            self.store.set_cells(result["name"], column, values)
        self._review_points(step, result, labels)
        return result

    def _review_points(self, step, result, labels):
        """51/5 (AI24): a result keyed by the documents' points (point_matrix.Points):
        a column named as a heading of a linked reference table takes the point's row
        from it, the negotiation questions of an output's changed points are real ones
        (written by one call, else the code's), and the rows go in the documents' order.
        Stored before any later step reads the table; the log is the step's "points"."""
        step["points"] = None
        if not self._points:
            return
        found = self._points.review(result["columns"], labels, result["rows"],
                                    step.get("title") or step["name"])
        if not found:
            return
        log = {"pair": found["pair"], "filled": [], "questions": [], "reordered": False}
        changes = {}
        for fill in found["fills"]:
            changes.setdefault(fill["column"], {})[fill["row"]] = fill["new"]
            log["filled"].append(dict(fill))
        if step["output"] and found["asks"]:
            for ask, question, how in self._questions_for(step, found["asks"]):
                changes.setdefault(ask["column"], {})[ask["row"]] = question
                log["questions"].append({
                    "row": ask["row"], "column": ask["column"], "point": ask["point"],
                    "problem": ask["problem"],
                    "old": result["rows"][ask["row"]][result["columns"].index(ask["column"])],
                    "new": question, "how": how})
        for column, values in changes.items():
            position = result["columns"].index(column)
            for row, value in values.items():
                result["rows"][row][position] = value
            self.store.set_cells(result["name"], column, values)
        if found["order"]:
            result["rows"] = [result["rows"][index] for index in found["order"]]
            for position, column in enumerate(result["columns"]):
                self.store.set_cells(result["name"], column, {
                    number: row[position] for number, row in enumerate(result["rows"])})
            log["reordered"] = True
        if log["filled"] or log["questions"] or log["reordered"]:
            step["points"] = log

    def _questions_for(self, step, asks):
        """[(ask, question, how)]: the model writes the questions of the points not asked
        yet in this task in one call (point_matrix.question_prompt); one it leaves out, or
        that is still no question for its point, is the code's own ("template")."""
        lang = spelling.lang_code(self.lang) or "en"
        todo = list(dict.fromkeys(ask["point"] for ask in asks
                                  if ask["point"] not in self._point_questions))
        first = {}
        for ask in asks:
            first.setdefault(ask["point"], ask)
        written = {}
        if todo:
            system, user = point_matrix.question_prompt(
                [first[point] for point in todo[:point_matrix.MAX_QUESTIONS]], self.lang)
            try:
                written = point_matrix.parse_questions(self._call(
                    "question", step["name"], system, user, None,
                    point_matrix.QUESTION_NUM_PREDICT))
            except Exception as e:  # noqa: BLE001 -- the code's own questions stand in
                if getattr(e, "code", None) == "cancelled":
                    raise
                written = {}
        for point in todo:
            ask = first[point]
            question, how = written.get(point), "written"
            if not question or point_matrix.question_problem(question, ask["old_text"],
                                                             ask["new_text"]):
                keys = [key for key in self._points.keys(point)
                        if any(key in reference for reference in ask["references"])]
                question, how = point_matrix.template_question(point, keys, lang), "template"
            self._point_questions[point] = (question, how)
        return [(ask,) + self._point_questions[ask["point"]] for ask in asks]

    def _regenerate(self, step, result, labels, fixes):
        """({row: new row}, log) of reasoning_regen for the guard's reasoning corrections:
        one reviewer call a row (role "regen", the task's own model path, GPU gate and
        bounds), none with ADAPTER_REASONING_REGEN=off."""
        if reasoning_regen.mode() != "on" or not any(
                fix["reason"] in reasoning_regen.REASONS for fix in fixes):
            return {}, []

        def ask(system, user):
            return self._call("regen", step["name"], system, user, None,
                              reasoning_regen.NUM_PREDICT)

        return reasoning_regen.regenerate(result["columns"], labels, result["rows"], fixes,
                                          self.lang, ask, texts=self.sources,
                                          records=self._registers)

    def _empty_inputs(self, step, result):
        if result["row_count"]:
            return False
        sources = result.get("sources") or step["uses"]
        rows = {entry["name"]: entry["rows"] for entry in self.store.catalog()}
        return any(rows.get(name) for name in sources)

    def _row_shape(self, result):
        """AJ7: what the result's row count says against the source tables the query
        reads (none of them an earlier result): a prompt asking once more, or None.
        More rows than all of them hold is a join that repeats rows (a date row joined
        to every number row of its sheet: 122 rows of 36 documents); one row per file
        of files that hold several rows each is an item list cut to one item a file
        (12 rows of 36 documents)."""
        entries = {entry["name"]: entry for entry in self.store.catalog()}
        own = {self.params_table, self.rules_table, self.figures_table,
               self.latest_table} - {None}
        read = [entries[name] for name in result.get("sources") or () if name in entries]
        if not read or any(entry["kind"] != "source" for entry in read):
            return None
        read = [entry for entry in read if entry["name"] not in own]
        total = sum(entry["rows"] or 0 for entry in read)
        files = {(entry.get("source") or {}).get("file") for entry in read} - {None}
        count = result["row_count"]
        if total and count > total:
            return ROWS_REPEATED_AGAIN % (count, len(read), total)
        if len(files) >= 3 and count == len(files) and total >= 2 * count:
            return ROW_PER_FILE_AGAIN % (count, len(files), total)
        return None

    def _run_step(self, step, done):
        system = ANALYST.replace("{lang}", self.lang).replace("{functions}", FUNCTION_HELP)
        if task_report.wants_management_summary(self.request):
            system += ("\nFor the report's summary, keep the exact compared source amounts "
                       "and their difference, including fractional currency units, unless the "
                       "request explicitly asks to round them. Do not round a copied amount "
                       "to whole currency units. Show a relative change through the percent "
                       "format, not by changing the precision of the amounts.")
        if llm.strict():
            system += STRICT_LABEL_RULE.replace("{lang}", self.lang)
        user = self._analyst_prompt(step, done)
        history, prompt, shown_empty, last = [], user, False, None
        budget, asked_sources, kept, asked_repeats = SQL_NUM_PREDICT, False, None, False
        asked_dates = asked_shape = asked_numbers = False
        for attempt in range(1, self.limits.sql_attempts + 1):
            reply = self._call("sql", step["name"], system, prompt, history or None,
                               budget, retry=attempt > 1)
            if self.calls[-1].get("cut") and budget < SQL_CUT_NUM_PREDICT:
                # a long literal matrix stopped at the budget: once, the same prompt with
                # a larger one (its cut reply is not shown back)
                budget = SQL_CUT_NUM_PREDICT
                reply = self._call("sql", step["name"], system, prompt, history or None,
                                   budget, retry=True)
            step["attempts"] = attempt
            history = history + [{"role": "user", "content": prompt},
                                 {"role": "assistant", "content": reply}]
            try:
                sql = parse_sql(reply)
            except _BadReply as e:
                step["error"] = str(e)
                prompt = ('Your reply could not be used: %s. Reply with one JSON object: '
                          '{"sql": "<the query>"}' % e)
                continue
            if step.get("table") and sql in (last, step["sql"]):
                return True     # the analyst confirms the empty result
            if step.get("table"):
                self.store.drop(step["table"])
                step["table"] = None
            repeated, last = sql == last, sql
            try:
                result = self._query(step, sql)
            except TableError as e:
                step["error"] = str(e)
                hint = self._repair_hint(step["sql"], e)
                prompt = "%sThe engine refused the query: %s\n%sCorrect it and reply with the " \
                    'whole query as {"sql": "..."}.' % (
                        "This is the query that was refused before. " if repeated else "", e,
                        "%s\n" % hint if hint else "")
                continue
            step["table"] = result["name"]
            step["rows"] = result["row_count"]
            step["error"] = None
            step["percent"] = parse_percent(reply)
            unread = result.get("unread_dates")
            if unread and not asked_dates and attempt < self.limits.sql_attempts:
                asked_dates = True
                kept = kept or (step["sql"], step["percent"])
                prompt = UNREAD_DATES_AGAIN % ", ".join("'%s'" % value for value in unread)
                continue
            unread = result.get("unread_numbers")
            if unread and not asked_numbers and attempt < self.limits.sql_attempts:
                asked_numbers = True
                kept = kept or (step["sql"], step["percent"])
                prompt = UNREAD_NUMBERS_AGAIN % ", ".join(
                    _unread_number(value, result.get("unread_number_reads"))
                    for value in unread[:12])
                continue
            shape = None if asked_shape or attempt >= self.limits.sql_attempts \
                else self._row_shape(result)
            if shape:
                asked_shape = True
                kept = kept or (step["sql"], step["percent"])
                prompt = shape
                continue
            if not shown_empty and self._empty_inputs(step, result):
                shown_empty = True
                prompt = ("The query ran but returned no rows, although the tables it reads "
                          "have rows. Check every filter and its direction, the units it "
                          "compares (seconds and minutes), the join keys, and the text values "
                          "against the sample rows. If no rows is right, reply with the same "
                          'query; otherwise reply with the corrected one, as {"sql": "..."}.')
                continue
            joined = (step.get("repeated") or {}).get("joined")
            if joined and not asked_repeats:
                asked_repeats = True
                prompt = REPEATED_AGAIN % "; ".join(
                    "%s (%d rows, the sources hold it %d times)" % (
                        repeated_rows.shown(item["row"]), item["copies"], item["held"])
                    for item in joined[:repeated_rows.MAX_SHOWN])
                continue
            gaps = None if asked_sources else self._source_gaps(step, result)
            if gaps:
                asked_sources, kept = True, (step["sql"], step["percent"])
                prompt = SOURCE_GAP_AGAIN % gaps
                continue
            return True
        if not step.get("table") and kept:
            # the looked-up rows gave no query that runs: the result before them stands
            step["percent"] = kept[1]
            try:
                result = self._query(step, kept[0])
            except TableError:
                return False
            step.update(table=result["name"], rows=result["row_count"], error=None)
        return bool(step.get("table"))

    def _source_gaps(self, step, result):
        """X26: the request asks for sources and some rows of the output step's result name
        none (UC14: KOV-04..12 written as "no commitment" from one template): what the
        analyst is told once, or None. The rows are named by their first column."""
        if not step["output"]:
            return None
        labels = [label["label"] for label in self.store.column_labels(result["name"])]
        columns = labels if len(labels) == len(result["columns"]) else result["columns"]
        table = {"name": step["title"] or step["name"], "keys": result["columns"],
                 "columns": columns, "rows": result["rows"]}
        gaps = task_checks.source_gaps(self.request, [table])
        if not gaps:
            return None
        _, header, empty, rows = gaps[0]
        index = columns.index(header)
        first = next((i for i, key in enumerate(result["columns"])
                      if key != ROW_COLUMN and i != index), None)
        names = [str(row[first]) for row in result["rows"]
                 if first is not None and index < len(row) and task_checks._empty(row[index])]
        shown = ", ".join(names[:SOURCE_GAP_NAMES]) + (", ..." if len(names) >
                                                        SOURCE_GAP_NAMES else "")
        return header, empty, rows, shown or "-"

    # -- inputs the plan needs --

    def _missing_inputs(self, needs=None, parameters=None):
        """The plan's needs the pack does not hold: an input with no source, or a column
        of a known table that neither exists nor is that close to an existing one. In the
        table of the documents' rules a need may name a rule (a row) by its name, or a
        parameter of the plan."""
        columns = {}
        for entry in self.store.catalog():
            names = {ROW_COLUMN, clean_name(ROW_COLUMN, "")} if entry["kind"] == "source" \
                else set()
            for column in entry["columns"]:
                names.add(column["name"])
                if column.get("original"):
                    names.add(clean_name(str(column["original"]), ""))
            columns[entry["name"]] = names
        if self.rules_table in columns:
            rules = self.store.table(self.rules_table)
            index = rules["columns"].index("name") if "name" in rules["columns"] else None
            if index is not None:
                columns[self.rules_table] |= {clean_name(str(row[index] or ""), "")
                                              for row in rules["rows"]} - {""}
            if parameters is None:
                parameters = (self.plan or {}).get("parameters") or []
            columns[self.rules_table] |= {item["name"] for item in parameters}
        missing = []
        for need in self.plan["needs"] if needs is None else needs:
            if not need["found"]:
                missing.append(need["data"])
                continue
            for part in _top_level_parts(need["found"]):
                # `t.Price (HUF)` may name a header; `t.c (month = '09')` a filter;
                # `t.value: 0.65` the value it holds (R-K6)
                bare = re.sub(r"\([^)]*\)", "", NEED_CONDITION.sub("", part)).split("(")[0]
                bare = bare.split(": ")[0].strip().strip("`'\"")
                table, dot, column = bare.partition(".")
                table, column = clean_name(table, ""), clean_name(column, "")
                if not dot or table not in columns or not column or column in FILE_SUFFIXES:
                    continue
                header = clean_name(NEED_CONDITION.sub("", part).partition(".")[2], "")
                if any(name in columns[table] or difflib.get_close_matches(
                        name, columns[table], n=1, cutoff=NEED_CUTOFF)
                       for name in (column, header) if name):
                    continue
                missing.append("%s (%s does not exist)" % (need["data"], bare))
                break
        return missing

    # -- controls --

    @staticmethod
    def _done_tables(steps):
        return [step["table"] for step in steps if step["status"] == STEP_DONE and step["table"]]

    def _verify(self, steps):
        """Runs the plan's controls on the results; a failed control is shown to the
        reviewer, whose correction of a step (recomputed with the steps built on it) or of
        the control is checked again, a few rounds at most. Stops with check_failed when a
        control still fails."""
        by_name = {step["name"]: step for step in steps}
        for control in self.plan["controls"]:
            blocked = [name for name in control["uses"]
                       if name in by_name and by_name[name]["status"] != STEP_DONE]
            self.controls.append(dict(
                control, sql=None, table=None, rows=None, sample=None,
                status=CHECK_SKIPPED if blocked else None,
                error="built on a step that was not computed: %s" % ", ".join(blocked)
                if blocked else None))
        live = [control for control in self.controls if control["status"] is None]
        engine = self._threshold_controls(steps)
        if not live and not engine:
            return
        if live:
            self._write_controls(steps, live)
        for control in engine:
            # the engine's own query: no model writes it, the reviewer corrects the step
            self._run_control(control)
            self.controls.append(control)
        live += engine
        previous = None
        for round_ in range(1, CHECK_ROUNDS + 1):
            failed = [control for control in live if control["status"] == CHECK_FAILED]
            if not failed:
                break
            signature = tuple(sorted((control["name"], control.get("rows"),
                                      control.get("error"), control.get("status"),
                                      control.get("sql"),
                                      json.dumps(control.get("sample"), sort_keys=True,
                                                 ensure_ascii=False))
                                     for control in failed))
            if signature == previous:
                break
            previous = signature
            self._checkpoint()
            with self._budget("the time limit of a correction round", self.limits.fix_seconds):
                self._fix(steps, live, round_)
        failed = [control for control in live if control["status"] == CHECK_FAILED
                  and not task_checks.order_only(control["rule"])]
        if failed:
            raise _Stop("check_failed", "the controls found errors that could not be corrected: "
                        "%s" % "; ".join("%s (%d rows)" % (control["rule"], control["rows"])
                                         for control in failed))

    def _threshold_controls(self, steps):
        """UC16: the engine's control of every computed table that judges a figure
        against its threshold ("Gyakorlat (év)" against "Min. gyakorlat (év)"): no row's
        verdict contradicts its figures (verdict_checks.py)."""
        controls = []
        for step in steps:
            for pair in self._threshold_pairs(step):
                title = step.get("title") or step["name"]
                names = pair["labels"]
                sign = ">=" if pair["bound"] == "ge" else "<="
                compare = "%s %s %s" % (names["actual"], sign, names["limit"])
                controls.append({
                    "name": clean_name("threshold_%s_%s" % (step["name"], pair["verdict"])),
                    "rule": "%s: the verdict in the column %s must be the met one exactly when "
                            "%s, and the not met one otherwise; these rows contradict their "
                            "own figures. Correct the step that computes the verdict (or the "
                            "threshold it reads)" % (title, names["verdict"], compare),
                    "uses": [step["name"]], "engine": True,
                    "wording": {"key": "control_threshold", "table": title,
                                "column": names["verdict"], "items": compare},
                    "threshold": {"step": step["name"], "labels": names},
                    "sql": verdict_checks.sql(step["table"], pair), "table": None,
                    "rows": None, "sample": None, "status": None, "error": None,
                    "unchecked": None})
        return controls

    def _threshold_pairs(self, step):
        if step["status"] != STEP_DONE or not step.get("table"):
            return []
        table = self.store.table(step["table"])
        names = {label["name"]: label["label"]
                 for label in self.store.column_labels(step["table"])}
        labels = [names.get(column, column) for column in table["columns"]]
        return verdict_checks.pairs(table["columns"], labels, table["rows"])

    def _threshold_query(self, control):
        """The threshold control's query on its step's table as it is now (a correction
        may have recomputed it); None when the table judges those figures no more."""
        spec = control["threshold"]
        step = next((step for step in self.plan["steps"] if step["name"] == spec["step"]),
                    None)
        for pair in self._threshold_pairs(step) if step else []:
            if pair["labels"] == spec["labels"]:
                return verdict_checks.sql(step["table"], pair)
        return None

    def _check_prompt(self, steps, controls):
        lines = [self._context(), "", "PLAN: %s" % (self.plan["summary"] or "-"), "STEPS:"]
        lines += ["- %s%s: %s" % (step["name"], " (output)" if step["output"] else "",
                                  step["task"]) for step in steps]
        lines += ["", "RESULTS:", self.store.schema_text(self._done_tables(steps),
                                                         sample_rows=SAMPLE_ROWS),
                  "", "CONTROLS:"]
        lines += ["- %s: %s (compares: %s)" % (control["name"], control["rule"],
                                               ", ".join(control["uses"]) or "-")
                  for control in controls]
        lines += ["", "WRITE THE QUERY OF EVERY CONTROL ABOVE."]
        return "\n".join(lines)

    @staticmethod
    def _control_queries(reply, controls):
        """{control name: sql} from the controller's reply; an item whose name matches no
        control is taken for the next control without a query, in order."""
        items = _json_object(reply).get("controls")
        if not isinstance(items, list):
            raise _BadReply('the reply has no "controls" list')
        names = {control["name"] for control in controls}
        written, rest = {}, []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("sql"), str) \
                    or not item["sql"].strip():
                continue
            name = clean_name(str(item.get("name") or ""), "")
            if name in names and name not in written:
                written[name] = item["sql"].strip()
            else:
                rest.append(item["sql"].strip())
        for control in controls:
            if control["name"] not in written and rest:
                written[control["name"]] = rest.pop(0)
        return written

    def _write_controls(self, steps, live):
        system = CHECKER.replace("{functions}", FUNCTION_HELP)
        prompt = self._check_prompt(steps, live)
        history, pending = [], list(live)
        for _ in range(CHECK_ATTEMPTS):
            reply = self._call("check", None, system, prompt, history or None, CHECK_NUM_PREDICT)
            history = history + [{"role": "user", "content": prompt},
                                 {"role": "assistant", "content": reply}]
            try:
                written = self._control_queries(reply, pending)
            except _BadReply as e:
                for control in pending:
                    control.update(status=CHECK_ERROR, error=str(e))
                prompt = ('Your reply could not be used: %s. Reply with one JSON object: '
                          '{"controls": [{"name": "...", "sql": "..."}]}' % e)
                continue
            for control in pending:
                control["sql"] = written.get(control["name"]) or control["sql"]
                self._run_control(control)
            pending = [control for control in pending if control["status"] == CHECK_ERROR]
            if not pending:
                return
            problems = []
            for control in pending:
                hint = self._repair_hint(control["sql"], control["error"]) \
                    if control["sql"] else ""
                problems.append("%s: %s%s" % (control["name"], control["error"],
                                              "\n%s" % hint if hint else ""))
            prompt = ("The engine could not run these controls:\n%s\nReply with the corrected "
                      'queries of these controls only, as {"controls": [{"name": "...", '
                      '"sql": "..."}]}.' % "\n".join(problems))

    def _run_control(self, control):
        if control["table"]:
            self.store.drop(control["table"])
            control["table"] = None
        control["unchecked"] = None
        if control.get("threshold"):
            control["sql"] = self._threshold_query(control)
            if not control["sql"]:
                control.update(status=CHECK_PASSED, rows=0, sample=None, error=None)
                return
        if not control["sql"]:
            control.update(status=CHECK_ERROR, rows=None, sample=None,
                           error=control["error"] or "no query was written for it")
            return
        try:
            result = self.store.query(control["sql"], name=CHECK_PREFIX + control["name"])
        except TableError as e:
            control.update(status=CHECK_ERROR, error=str(e), rows=None, sample=None)
            return
        control.update(table=result["name"], rows=result["row_count"], error=None,
                       status=CHECK_FAILED if result["row_count"] else CHECK_PASSED,
                       sample={"columns": result["columns"],
                               "rows": result["rows"][:CHECK_SAMPLE_ROWS]})
        if control["status"] == CHECK_FAILED and not control.get("threshold") and \
                task_checks.verdict_passed(control["sql"], result):
            control.update(status=CHECK_PASSED, rows=0)
        if control["status"] == CHECK_FAILED and not control.get("engine"):
            repaired = sql_repair.null_safe_totals(control["sql"])
            if repaired:
                self.store.drop(control["table"])
                control["table"] = None
                control["sql"] = repaired[0]
                self._run_control(control)
                return
        if control["status"] != CHECK_PASSED or control.get("engine"):
            return
        # R-K6: a pass is a pass only on the rows the query tested
        gap = task_checks.unchecked_rows(self.store, control)
        if gap:
            control.update(status=CHECK_FAILED, rows=gap["rows"], sample=gap["sample"],
                           unchecked={key: gap[key] for key in ("table", "columns", "rows",
                                                                "of")})
            return
        why = task_checks.vacuous(self.store, control)
        if why:
            control.update(status=CHECK_VACUOUS, error=why)

    def _fix_prompt(self, steps, failed):
        lines = [self._context(), "", "PLAN: %s" % (self.plan["summary"] or "-")]
        if self.plan["assumptions"]:
            lines.append("ASSUMPTIONS: %s" % "; ".join(self.plan["assumptions"]))
        lines.append("STEPS (each with the query that computed it):")
        for index, step in enumerate(steps, 1):
            lines.append("%d. %s%s [%s, %s rows]: %s" % (
                index, step["name"], " (output)" if step["output"] else "", step["status"],
                step["rows"], step["task"]))
            if step["sql"]:
                lines.append("   SQL: %s" % step["sql"])
        lines += self._method_lines()
        lines += ["", "RESULTS:", self.store.schema_text(self._done_tables(steps),
                                                         sample_rows=SAMPLE_ROWS),
                  "", "FAILED CONTROLS:"]
        for control in failed:
            lines.append("- %s: %s" % (control["name"], control["rule"]))
            if control.get("item"):
                lines.append("  The engine's check of the output rows; correct the output step "
                             "whose rows break it.")
                if control.get("hint"):
                    lines.append("  %s" % control["hint"])
                if control.get("example"):
                    lines.append("  e.g. the row: %s" % control["example"])
                continue
            lines.append("  SQL: %s" % control["sql"])
            if control.get("unchecked"):
                lines.append("  The query passed, but it never tested %d of the %d rows of %s: "
                             "their %s is empty, and SQL compares an empty value to nothing. "
                             "These rows break the rule." % (
                                 control["unchecked"]["rows"], control["unchecked"]["of"],
                                 control["unchecked"]["table"],
                                 ", ".join(control["unchecked"]["columns"])))
            lines += ["  %d rows break it, e.g.:" % control["rows"],
                      "  %s" % " | ".join(control["sample"]["columns"])]
            lines += ["  %s" % " | ".join(_shown(value) for value in row)
                      for row in control["sample"]["rows"]]
        if self.fixes:
            lines += ["", "EARLIER CORRECTIONS (the controls above still fail after them):"]
            for record in self.fixes:
                lines.append("- cause: %s" % (record["cause"] or record["error"] or "-"))
                lines += ["  %s %s%s: %s" % (fix["kind"], fix["name"],
                                             " (refused: %s)" % fix["error"]
                                             if fix.get("error") else "", fix["sql"])
                          for fix in record["fixes"]]
        lines += ["", "FIND THE CAUSE AND CORRECT IT."]
        return "\n".join(lines)

    def _fix(self, steps, live, round_):
        failed = [control for control in live if control["status"] == CHECK_FAILED]
        system = FIXER.replace("{functions}", FUNCTION_HELP)
        reply = self._call("fix", None, system, self._fix_prompt(steps, failed), None,
                           CHECK_NUM_PREDICT)
        record = {"round": round_, "cause": None, "fixes": [], "error": None}
        self.fixes.append(record)
        try:
            data = _json_object(reply)
        except _BadReply as e:
            record["error"] = str(e)
            return
        record["cause"] = str(data.get("cause") or "").strip()[:1000] or None
        # AK16: past its bound (or cancelled) the round stops before it changes a query or
        # drops a table: the tables stay as they were, the control stays failed
        self._checkpoint()
        done = {step["name"]: step for step in steps if step["status"] == STEP_DONE}
        controls = {control["name"]: control for control in live if not control.get("engine")}
        step_fixes = {}
        for item in data.get("fixes") if isinstance(data.get("fixes"), list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("sql"), str) \
                    or not item["sql"].strip():
                continue
            name = clean_name(str(item.get("name") or ""), "")
            kind = str(item.get("kind") or "").strip().lower()
            if kind != "control" and name in done:
                step_fixes[name] = item["sql"].strip()
            elif name in controls:
                control = controls[name]
                record["fixes"].append({"kind": "control", "name": name,
                                        "sql_before": control["sql"],
                                        "sql": item["sql"].strip(), "error": None})
                control["sql"] = item["sql"].strip()
        if not record["fixes"] and not step_fixes:
            record["error"] = record["error"] or "the reply corrects no known step or control"
            return
        for control in live:
            if control["table"]:
                self.store.drop(control["table"])
                control["table"] = None
        if step_fixes:
            self._recompute(steps, step_fixes, record)
        for control in live:
            if not control.get("item"):
                self._run_control(control)

    def _recompute(self, steps, fixed, record):
        """Runs the corrected steps (a refused correction keeps the earlier query) and
        recomputes every step built on them with its own query, or the analyst's when that
        is refused now. 39/2 (UC20 .56): a correction of a compliance matrix that loses its
        status column, a column or the rows of its codes is refused
        (compliance_guard.reshaped)."""
        catalog = {entry["name"]: entry for entry in self.store.catalog()}
        affected, tables, sources, shapes = [], set(), {}, {}
        for step in steps:
            if step["status"] != STEP_DONE:
                continue
            sources[step["name"]] = set(catalog.get(step["table"], {}).get("sources") or ())
            if step["name"] in fixed or sources[step["name"]] & tables:
                affected.append(step)
                tables.add(step["table"])
            if step["name"] in fixed and step["table"]:
                shapes[step["name"]] = self._table_shape(step["table"])
        for step in reversed(affected):
            # a control's table built on a step redone (a vacuous control is not rerun) goes
            # first, or the step's table cannot be dropped (AJ9)
            for control in self.controls:
                if control.get("table") and step["table"] in (
                        catalog.get(control["table"], {}).get("sources") or ()):
                    self.store.drop(control["table"])
                    control["table"] = None
            self.store.drop(step["table"])
        tables = {step["name"]: step["table"] for step in affected}
        for step in affected:
            step.update(table=None, status=STEP_PENDING)
        lost = set()
        for step in affected:
            if sources[step["name"]] & lost:
                step.update(status=STEP_SKIPPED, error="built on a step that failed: %s"
                            % ", ".join(sorted(sources[step["name"]] & lost)))
                lost.add(tables[step["name"]])
                continue
            step["status"] = "running"
            before, sql = step["sql"], fixed.get(step["name"])
            fix = None
            if sql:
                fix = {"kind": "step", "name": step["name"], "sql_before": before, "sql": sql,
                       "error": None}
                record["fixes"].append(fix)
            ok = False
            for query in [sql, before] if sql else [before]:
                shape = None
                if fix and query is sql and step["name"] in shapes:
                    earlier = shapes[step["name"]]

                    def shape(result, earlier=earlier):
                        return compliance_guard.reshaped(
                            earlier, self._table_shape(result["name"], result))
                try:
                    result = self._query(step, query, shape)
                except (TableError, _Reshaped) as e:
                    if fix and query is sql:
                        fix["error"] = str(e)
                    continue
                step.update(table=result["name"], rows=result["row_count"], error=None)
                ok = True
                break
            if not ok:
                ok = self._run_step(step, self._done_tables(steps))
            if ok:
                step["status"] = STEP_DONE
            else:
                step.update(status=STEP_FAILED,
                            error=step["error"] or "could not be recomputed after a correction")
                lost.add(tables[step["name"]])

    # -- the run --

    def run(self):
        """The result description; see the module docstring."""
        self.started = self.clock()
        if not self.request:
            raise AgentError("empty_request", "the request is empty")
        steps = []
        try:
            if self.rules and self.sources:
                self._extract()
            self._load_points()
            self._load_fields()
            self._load_figures()
            self._load_latest()
            self._run_recipes()
            if self._waiting():
                return self.result(steps)
            self.plan = self._plan()
            self._skip_recipe_controls()
            for record in self._recipes_done():
                if record["method"] not in self.plan["methods"]:
                    self.plan["methods"].append(record["method"])
            title_sources = self.request + "\n" + self._english_sources()
            planned_steps = []
            for step in self.plan["steps"]:
                title = step.get("title") or ""
                if answer_guard.mixed_words(title, self.lang, title_sources):
                    # The progress card uses this field while the job is live. A mixed
                    # language title is better left to its localized numbered fallback
                    # than shown to the customer and repaired only at the final report.
                    step = dict(step, title="")
                planned_steps.append(step)
            steps = [dict(step, status=STEP_PENDING, sql=None, table=None, rows=None,
                          attempts=0, respelt=[], error=None, percent=[], guarded=[], piped=[],
                          restored=[], repeated=None)
                     for step in planned_steps]
            self.plan["steps"] = steps
            missing = self._missing_inputs()
            if missing:
                # K1: what no source holds is an open point, never a stand-in; the steps
                # run without it, and a task without a sample ends partial (data_missing)
                self._assume_missing(missing)
                if not self.sample:
                    self.missing += missing
            if self._stops_at(self._settle_parameters()):
                return self.result(steps)
            done, broken = [], set()
            for step in steps:
                blocked = [name for name in step["uses"] if name in broken]
                if blocked:
                    step["status"] = STEP_SKIPPED
                    step["error"] = "built on a step that failed: %s" % ", ".join(blocked)
                    broken.add(step["name"])
                    continue
                step["status"] = "running"
                self._checkpoint()
                with self._budget("the time limit of a step", self.limits.step_seconds):
                    computed = self._run_step(step, done)
                if computed:
                    step["status"] = STEP_DONE
                    done.append(step["table"])
                else:
                    step["status"] = STEP_FAILED
                    broken.add(step["name"])
            self._mend_periods(steps)
            if self.plan["controls"] or any(self._threshold_pairs(step) for step in steps):
                self._verify(steps)
        except _Stop as e:
            self.stop = {"code": e.code, "message": str(e)}
            for step in steps:
                if step["status"] == "running" and step.get("table"):
                    step["status"] = STEP_DONE
                elif step["status"] == "running" and step["attempts"]:
                    step["status"] = STEP_FAILED
                    step["error"] = step["error"] or str(e)
                elif step["status"] in ("running", STEP_PENDING):
                    step["status"] = STEP_SKIPPED
                    step["error"] = str(e)
        if self._ask_missing(steps):
            return self.result(steps)
        if self.missing and not self.stop and not self._waiting():
            self.stop = {"code": "data_missing", "message": "the work pack lacks inputs the "
                         "request needs, computed without them: %s" % "; ".join(self.missing)}
        self._file_totals()
        self._restore_checklist(steps)
        if not (self._reconcile_publications(steps) or self._reconcile_expense_audit(steps)):
            self._item_checks(steps)
            self._trim_clear_rows(steps)
            self._mend_missing_receipts(steps)
            self._mend_missing_limits(steps)
            self._content_checks(steps)
        self._content_gate()
        return self.result(steps)

    def _reconcile_publications(self, steps):
        """Publish only source-proven corrections, not speculative comparisons."""
        if self.plan is None or self._waiting() or self.sample or self.before or \
                self._recipe_outputs() or self.cancel.is_set() or not publication_checks.asked(self.request):
            return False
        findings = publication_checks.findings(self._reference_sources(), self.sources)
        if not findings:
            return False
        lang = spelling.lang_code(self.lang) or "en"
        title = task_report.phrase("publication_corrections_title", lang)
        headers = task_report.phrase("publication_corrections_headers", lang).split("|")
        rows = [[task_report.phrase("publication_correction_" + kind, lang), service,
                 old, new, _file_name(path), _file_name(reference)]
                for kind, service, old, new, path, reference in findings]
        sql = "SELECT " + ", ".join('NULL AS "%s"' % header for header in headers) + " WHERE 0"
        try:
            made = self.store.query(sql, "publication_corrections")
            self.store.append_rows(made["name"], rows)
        except TableError:
            return False
        for step in steps:
            step["output"] = False
        steps.append({"name": made["name"], "title": title, "task": title, "uses": [],
                      "output": True, "status": STEP_DONE, "table": made["name"],
                      "rows": len(rows), "attempts": 1, "sql": None, "percent": [], "error": None})
        self.plan.update(summary="", assumptions=[], not_covered=[])
        self.controls[:] = [{"name": "publication_corrections", "rule": title, "engine": True,
                             "wording": {"key": "control_publication_corrections"},
                             "rows": len(rows), "status": CHECK_PASSED}]
        if not self.stop or self.stop["code"] == "check_failed":
            self.stop = {"code": "incomplete", "message": "correction list rebuilt from source records"}
        return True

    def _reconcile_expense_audit(self, steps):
        """Keep the checklist and its derived summaries on the same verified evidence."""
        if self.plan is None or self._waiting() or self.sample or self.before or \
                (self.stop or {}).get("code") == "cancelled":
            return False
        findings = uniform_checks.expense_audit(
            self.request, item_checks._source_tables(self.store, self._own_tables()),
            self.store.catalog(), self.sources)
        if findings is None:
            return False
        outputs = [table for table in self._output_tables(steps) if not table.get("working")]
        reformatted = uniform_checks.expense_audit_matches(outputs, findings)
        replaced = {value for step in steps if step["output"]
                    for value in (step.get("name"), step.get("title"), step.get("table")) if value}
        replaced.update(value for table in outputs for value in
                        (table.get("name"), table.get("table")) if value)
        lang = spelling.lang_code(self.lang) or "en"
        title = task_report.phrase("expense_audit_title", lang)
        headers = task_report.phrase("expense_audit_headers", lang).split("|")
        rows = []
        for reason, person, kind, day, quantity, amount, currency, proof, per_unit, rate, excess, path in findings:
            currency = "Ft" if currency == "huf" and lang == "hu" else currency.upper()
            evidence = proof
            if reason == "limit":
                evidence = task_report.phrase("expense_audit_limit_detail", lang,
                                              actual=f"{per_unit:g} {currency}", limit=f"{rate:g} {currency}",
                                              excess=f"{excess:g} {currency}")
            rows.append([task_report.phrase("expense_audit_" + reason, lang), person, kind, day,
                         quantity, f"{amount:g} {currency}", evidence, path.rsplit("/", 1)[-1]])
        sql = "SELECT " + ", ".join('NULL AS "%s"' % h for h in headers) + " WHERE 0"
        try:
            made = self.store.query(sql, "expense_audit_findings")
            if rows:
                self.store.append_rows(made["name"], rows)
        except TableError:
            return False
        for step in steps:
            step["output"] = False
        steps.append({"name": "expense_audit_findings", "title": title, "task": title,
                      "uses": [], "output": True, "status": STEP_DONE, "table": made["name"],
                      "rows": len(rows), "attempts": 1, "sql": None, "percent": [], "error": None})
        self.plan.update(summary="", assumptions=[])
        for entry in self.store.catalog():
            if replaced.intersection(entry.get("sources") or ()):
                replaced.add(entry["name"])
        self.controls[:] = [control for control in self.controls
                            if not replaced.intersection(
                                [control.get("table"), (control.get("wording") or {}).get("table"),
                                 *(control.get("uses") or ())])]
        wording = "control_expense_audit_reformatted" if reformatted else "control_expense_audit_reconciled"
        self.controls.append({"name": "expense_audit_reconciled", "rule": title, "engine": True,
                              "wording": {"key": wording}, "rows": len(rows),
                              "status": CHECK_PASSED if reformatted else CHECK_FAILED})
        if not reformatted and not self.stop:
            self.stop = {"code": "incomplete", "message": "expense audit rebuilt from source records"}
        self._expense_audit_rebuilt = True
        return True

    def _trim_clear_rows(self, steps):
        """54/10 (AL13, O4 DE: a list titled "Fehlende Belege" held all 38 items, the fine ones
        "OK"): the rows of items with nothing wrong are taken out of a list that, by its
        title, holds only the exceptions (uniform_checks.clear_rows), by the engine: asked
        of the model, the filter came back inverted. A passed control says it."""
        if self.plan is None or self._waiting():
            return
        outputs, stored = [], {}
        for step in steps:
            if step["output"] and step["status"] == STEP_DONE and step["table"]:
                table = self.store.table(step["table"])
                title = step["title"] or step["name"]
                stored[title] = step
                outputs.append({"name": title, "keys": table["columns"], "rows": table["rows"]})
        self.before_trim = [{"name": output["name"], "keys": list(output["keys"]),
                             "rows": [list(row) for row in output["rows"]]}
                            for output in outputs]
        trims = {}
        for title, column, indexes, total in uniform_checks.clear_rows(outputs):
            if total > len(set(indexes)):
                trims.setdefault(title, {"indexes": set(), "total": total,
                                        "column": column, "proof": False})
                trims[title]["indexes"].update(indexes)
        tables = item_checks._source_tables(self.store, self._own_tables())
        proven = (
            ("receipt register", uniform_checks.false_receipt_rows(outputs, tables, self.sources)),
            ("policy limit", uniform_checks.false_limit_rows(outputs, tables)),
            ("request scope", uniform_checks.unrequested_deadline_rows(self.request, outputs)),
            ("settlement total", uniform_checks.wrong_claim_total_rows(
                outputs, self.sources, tables)),
        )
        for source, checks in proven:
            for title, indexes, total in checks:
                item = trims.setdefault(title, {"indexes": set(), "total": total,
                                               "column": source, "proof": True})
                item.update(total=total, column=source, proof=True)
                item["indexes"].update(indexes)
        for title, trim in trims.items():
            indexes = sorted(trim["indexes"])
            total = trim["total"]
            if not trim["proof"] and total <= len(indexes):
                continue
            step = stored[title]
            try:
                self.store.delete_rows(step["table"], indexes)
            except TableError:
                continue
            step["rows"] = total - len(indexes)
            self.controls.append({
                "name": clean_name("item_trimmed_" + title),
                "rule": "%s: the %d rows of items with nothing wrong (%s) are left out of the "
                        "list" % (title, len(indexes), trim["column"]),
                "uses": [], "engine": True,
                "wording": {"key": "control_clear_trimmed", "table": title,
                            "n": len(indexes)},
                "sql": None, "table": None, "rows": len(indexes), "sample": None,
                "status": CHECK_PASSED, "error": None, "unchecked": None})

    def _mend_missing_receipts(self, steps):
        """Complete source-proven missing receipts that the model or trims left out."""
        if self.plan is None or self._waiting():
            return
        outputs, stored = [], {}
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            title = step["title"] or step["name"]
            outputs.append({"name": title, "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"]})
            stored[title] = step
        source_tables = item_checks._source_tables(self.store, self._own_tables())
        source_gaps = uniform_checks.required_receipt_gaps(
            [], source_tables, self.sources, collapse=False)
        groups = uniform_checks.receipt_claim_groups(source_gaps)
        for repair in uniform_checks.receipt_claim_repairs(outputs, groups, self.lang):
            step = stored.get(repair["title"])
            if not step:
                continue
            try:
                self.store.delete_rows(step["table"], repair["indexes"])
                self.store.append_rows(step["table"], [repair["row"]])
            except TableError:
                continue
            step["rows"] += 1 - len(repair["indexes"])
            state = CHECK_PASSED if repair["complete"] else CHECK_FAILED
            self.controls.append({
                "name": clean_name("receipt_consolidated_%s" % repair["title"]),
                "rule": "%s: multi-leg missing receipt rows were consolidated from %s" %
                        (repair["title"], repair["source"]),
                "uses": [], "engine": True,
                "wording": {"key": "control_receipt_mended", "table": repair["title"],
                            "source": repair["source"], "n": 1},
                "sql": None, "table": None, "rows": 1, "sample": None,
                "status": state, "error": None, "unchecked": None})
            if not repair["complete"] and not self.stop:
                self.stop = {"code": "incomplete", "message":
                             "multi-leg receipt finding was completed from the source"}
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"]})
        canonical_gaps = uniform_checks.required_receipt_gaps([], source_tables, self.sources)
        for duplicate in uniform_checks.receipt_duplicate_rows(outputs, canonical_gaps):
            step = stored.get(duplicate["title"])
            if not step:
                continue
            try:
                self.store.delete_rows(step["table"], duplicate["indexes"])
            except TableError:
                continue
            step["rows"] -= len(duplicate["indexes"])
            self.controls.append({
                "name": clean_name("receipt_duplicate_%s" % duplicate["title"]),
                "rule": "%s: duplicate rows of one source-proven receipt claim were removed" %
                        duplicate["title"],
                "uses": [], "engine": True,
                "wording": {"key": "control_repeats_removed", "table": duplicate["title"],
                            "n": duplicate["n"]},
                "sql": None, "table": None, "rows": duplicate["n"], "sample": None,
                "status": CHECK_PASSED, "error": None, "unchecked": None})
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"]})
        gaps = uniform_checks.required_receipt_gaps(outputs, source_tables, self.sources)
        if not gaps:
            return
        added = uniform_checks.receipt_mend_rows(outputs, gaps, self.lang)
        if not added:
            headers = ["Employee", "Item type", "Date", "Amount", "Receipt no.", "Issue"]
            values = [(row, gap[-1]) for row, gap in zip(
                uniform_checks.default_receipt_rows(gaps, self.lang), gaps)]
            def quoted(value):
                if value is None:
                    return "NULL"
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return str(value)
                return "'%s'" % str(value).replace("'", "''")
            select_parts = []
            for index, (row, _) in enumerate(values):
                selected = []
                for column, value in zip(headers, row):
                    selected.append("%s%s" % (quoted(value),
                        " AS %s" % '"%s"' % column if index == 0 else ""))
                select_parts.append("SELECT %s" % ", ".join(selected))
            select = " UNION ALL ".join(select_parts)
            if select:
                try:
                    made = self.store.query(select, "receipt_mended")
                except TableError:
                    return
                step = {"name": "receipt_mended", "task": "source-proven missing receipts",
                        "uses": [], "output": True, "title": "Missing receipts",
                        "status": STEP_DONE, "table": made["name"], "rows": made["row_count"],
                        "attempts": 1, "sql": select, "percent": [], "error": None}
                steps.append(step)
                for _, source in values:
                    self.controls.append({
                        "name": clean_name("receipt_mended_missing_%s" % source),
                        "rule": "Missing receipts: a source-proven receipt was added from %s" % source,
                        "uses": [], "engine": True,
                        "wording": {"key": "control_receipt_mended", "table": "Missing receipts",
                                    "source": source, "n": 1},
                        "sql": None, "table": None, "rows": 1, "sample": None,
                        "status": CHECK_FAILED, "error": None, "unchecked": None})
                if not self.stop:
                    self.stop = {"code": "incomplete", "message":
                                 "missing receipt findings were added from the source"}
                return
        for title, row, source in added:
            step = stored.get(title)
            if not step:
                continue
            try:
                self.store.append_rows(step["table"], [row])
            except TableError:
                continue
            step["rows"] += 1
            self.controls.append({
                "name": clean_name("receipt_mended_%s_%s" % (title, row[0] or source)),
                "rule": "%s: a source-proven missing receipt was added from %s" % (title, source),
                "uses": [], "engine": True,
                "wording": {"key": "control_receipt_mended", "table": title,
                            "source": source, "n": 1},
                "sql": None, "table": None, "rows": 1, "sample": None,
                "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete", "message":
                             "missing receipt finding was added from the source"}

    def _mend_missing_limits(self, steps):
        """Add policy-proven limit findings that the model omitted or trimmed."""
        if self.plan is None or self._waiting():
            return
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"]})
        source_tables = item_checks._source_tables(self.store, self._own_tables())
        gaps = uniform_checks.required_limit_gaps(outputs, source_tables, self.sources)
        if not gaps:
            return
        stored = {step["title"] or step["name"]: step for step in steps
                  if step["output"] and step["status"] == STEP_DONE and step["table"]}
        for repair in uniform_checks.limit_mend_rows(outputs, gaps):
            step = stored.get(repair["title"])
            if not step:
                continue
            try:
                self.store.delete_rows(step["table"], [repair["index"]])
                self.store.append_rows(step["table"], [repair["row"]])
            except TableError:
                continue
            self.controls.append({
                "name": clean_name("limit_mended_%s" % repair["title"]),
                "rule": "%s: a wrong policy-limit amount was corrected from %s" %
                        (repair["title"], repair["source"]),
                "uses": [], "engine": True,
                "wording": {"key": "control_limit_mended", "table": repair["title"],
                            "source": repair["source"], "n": 1},
                "sql": None, "table": None, "rows": 1, "sample": None,
                "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete", "message":
                             "policy-limit amount was corrected from the source"}
        if self.stop and any((c.get("wording") or {}).get("key") == "control_limit_mended"
                             for c in self.controls):
            outputs = []
            for step in steps:
                if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                    continue
                table = self.store.table(step["table"])
                labels = [label["label"] for label in self.store.column_labels(step["table"])]
                outputs.append({"name": step["title"] or step["name"],
                                "keys": table["columns"],
                                "columns": labels if len(labels) == len(table["columns"])
                                else table["columns"], "rows": table["rows"]})
            gaps = uniform_checks.required_limit_gaps(outputs, source_tables, self.sources)
            if not gaps:
                return
        headers = ["Employee", "Item type", "Date", "Amount", "Quantity",
                   "Unit limit", "Excess", "Source"]
        rows = [[person, kind, date, amount, quantity, rate, excess, source]
                for person, kind, _, amount, date, source, quantity, rate, excess in gaps]
        def quoted(value):
            if value is None:
                return "NULL"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return str(value)
            return "'%s'" % str(value).replace("'", "''")
        parts = []
        for index, row in enumerate(rows):
            parts.append("SELECT %s" % ", ".join(
                "%s%s" % (quoted(value), " AS %s" % ('"%s"' % column) if index == 0 else "")
                for column, value in zip(headers, row)))
        try:
            made = self.store.query(" UNION ALL ".join(parts), "limit_mended")
        except TableError:
            return
        steps.append({"name": "limit_mended", "task": "source-proven policy-limit findings",
                      "uses": [], "output": True, "title": "Limit exceedances",
                      "status": STEP_DONE, "table": made["name"],
                      "rows": made["row_count"], "attempts": 1,
                      "sql": " UNION ALL ".join(parts), "percent": [], "error": None})
        for row in rows:
            self.controls.append({
                "name": clean_name("limit_mended_%s_%s" % (row[0], row[2])),
                "rule": "Limit exceedances: a source-proven excess row was added from %s" % row[-1],
                "uses": [], "engine": True,
                "wording": {"key": "control_limit_mended", "table": "Limit exceedances",
                            "source": row[-1], "n": 1},
                "sql": None, "table": None, "rows": 1, "sample": None,
                "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete", "message":
                             "policy-limit finding was added from the source"}

    def _restore_checklist(self, steps):
        """46/3 (AG5, UC20 .62 run 2: "Beadási ellenőrzőlista: nem készült el"): a checklist
        the request asks for is an output the task may not lack. When its step failed (or
        the plan left it out), the engine builds it from the matrix and the table listing
        all the items by the rules of the documents (compliance_guard.built_checklist);
        the cross-check then sets its states right, and the result says it was built."""
        if self.plan is None or self._waiting() or not compliance_guard.asks_checklist(
                self.request) or (self.stop or {}).get("code") in _HARD_STOPS:
            return
        held = [step for step in steps if step["status"] == STEP_DONE and step["table"]]
        if not any(step["output"] for step in held) or any(
                step["output"] and compliance_guard.is_checklist(step["title"] or step["name"])
                for step in held):
            return
        tables = []
        for step in held:
            table = self.store.table(step["table"])
            labels = {label["name"]: label["label"]
                      for label in self.store.column_labels(step["table"])}
            tables.append({"name": step["title"] or step["name"], "columns": table["columns"],
                           "labels": labels, "rows": table["rows"]})
        if self._registers is None:
            self._registers = [
                {"name": name, "headers": headers, "rows": rows}
                for name, headers, rows in item_checks._source_tables(
                    self.store, self._own_tables())]
        wanted = {item_checks._spell(family, number)
                  for family, numbers in item_checks.requested_codes(self.request).items()
                  for number in numbers}
        built = compliance_guard.built_checklist(
            tables, records=self._registers, texts=self.sources, lang=self.lang,
            wanted=wanted)
        if not built or not built["rows"]:
            return
        step = next((step for step in steps if step["output"] and step["status"] in (
            STEP_FAILED, STEP_SKIPPED) and compliance_guard.is_checklist(
                step["title"] or step["name"])), None)
        if step is None:
            step = {"name": "checklist_by_rule", "uses": [], "output": True,
                    "title": compliance_guard.checklist_title(self.lang),
                    "status": STEP_PENDING, "sql": None, "table": None, "rows": None,
                    "attempts": 0, "respelt": [], "error": None, "percent": [], "guarded": [],
                    "piped": [], "restored": []}
            steps.append(step)

        def literal(value):
            return "'%s'" % str(value).replace("'", "''")
        names = built["columns"]
        sql = " UNION ALL ".join(
            "SELECT %s" % ", ".join("%s AS %s" % (literal(value), name)
                                    for value, name in zip(row, names))
            for row in built["rows"])
        try:
            result = self._query(step, sql)
        except TableError:
            return
        step.update(table=result["name"], rows=result["row_count"], error=None,
                    status=STEP_DONE)
        self._rebuilt.append({"table": step["title"] or step["name"],
                              "main": built["against"], "codes": built["codes"]})

    def _mend_tolerance_status(self, steps):
        """Replace a passing verdict on an engine-proved out-of-tolerance item."""
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"],
                            "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"],
                            "table": step["table"]})
        bad = tolerance_checks.false_pass(self._tolerances(), outputs)
        if not bad:
            return []
        failed = {"Hungarian": "NEM FELELT MEG", "Danish": "IKKE GODKENDT",
                  "German": "NICHT BESTANDEN"}.get(self.lang, "FAILED")
        yes = {"Hungarian": "Igen", "Danish": "Ja", "German": "Ja"}.get(self.lang, "Yes")
        repaired = []
        details = tolerance_checks.detail_tables(outputs)
        for point in bad:
            for output in outputs:
                _, _, flag = tolerance_checks.result_columns(output)
                verdict = tolerance_checks.verdict_column(output) if flag is not None or \
                    output in details else None
                for row_index, row in enumerate(output["rows"]):
                    if point["item"] not in latest_records._named(
                            " | ".join(str(value) for value in row), {point["item"]}):
                        continue
                    for column, value in enumerate(row):
                        folded = item_checks.fold(value)
                        if column == flag and tolerance_checks.false_flag(value):
                            replacement = yes
                        elif column == verdict and value in (None, ""):
                            replacement = failed
                        elif tolerance_checks._PASS.search(folded) and not \
                                tolerance_checks._FAIL.search(folded):
                            replacement = failed
                        else:
                            continue
                        try:
                            self.store.set_cells(output["table"], output["keys"][column],
                                                 {row_index: replacement})
                        except TableError:
                            continue
                        repaired.append(point)
        return repaired

    def _mend_tolerance_rows(self, steps):
        """Fill an empty or incomplete out-of-tolerance result from measured points."""
        points = self._tolerances()
        if not points:
            return []
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            headers = labels if len(labels) == len(table["columns"]) else table["columns"]
            outputs.append({"name": step["title"] or step["name"],
                            "keys": table["columns"], "columns": headers,
                            "rows": table["rows"], "table": step["table"]})
        repaired = []
        details = tolerance_checks.detail_tables(outputs)
        for output in details:
            wanted = tolerance_checks.incomplete(points, [output])
            # Multiple detail lists may cover disjoint categories. We cannot route
            # an item that is missing from all of them without inventing its category.
            if len(details) == 1:
                wanted += tolerance_checks.missing(points, [output])
            repaired.extend(self._fill_tolerance_table(output, wanted))
        return repaired

    def _fill_tolerance_table(self, output, points):
        failed = {"Hungarian": "NEM FELELT MEG", "Danish": "IKKE GODKENDT",
                  "German": "NICHT BESTANDEN"}.get(self.lang, "FAILED")
        yes = {"Hungarian": "Igen", "Danish": "Ja", "German": "Ja"}.get(self.lang, "Yes")
        folded = [latest_records.fold(header) for header in output["columns"]]

        def column(pattern, except_index=None):
            return next((index for index, header in enumerate(folded)
                         if index != except_index and re.search(pattern, header)), None)

        item_column = column(r"\b(?:id|identifier|kennung)\b|azonosit")
        if item_column is None:
            item_column = column(r"eszkoz|device|instrument")
        deviation_column, tolerance_column, flag = tolerance_checks.result_columns(output)
        if points and item_column is not None and deviation_column is None:
            label = {"Hungarian": "Mért eltérés", "Danish": "Målt afvigelse",
                     "German": "Gemessene Abweichung"}.get(self.lang, "Measured deviation")
            try:
                key = self.store.append_result_column(output["table"], label)
            except TableError:
                pass
            else:
                deviation_column = len(output["columns"])
                output["columns"].append(label)
                output["keys"].append(key)
                for row in output["rows"]:
                    row.append(None)
        status_column = tolerance_checks.verdict_column(output)
        if status_column is None:
            status_column = column(r"allapot|status|stand")
        document_column = column(r"tanusit|certificate|jegyzokonyv|dokument|document|file|fajl",
                                 except_index=status_column)
        repaired = []
        for point in points:
            token = point["item"]
            row_index = next((index for index, row in enumerate(output["rows"])
                              if token in latest_records._named(
                                  " | ".join(str(value) for value in row), {token})), None)
            deviation = point["deviation"]
            if tolerance_column is None:
                deviation += " / " + point["tolerance"]
            values = {status_column: failed, document_column: point["file"], flag: yes,
                      deviation_column: deviation, tolerance_column: point["tolerance"],
                      item_column: token}
            values.pop(None, None)
            if row_index is None:
                if item_column is None:
                    continue
                row = [values.get(index) for index in range(len(output["columns"]))]
                try:
                    self.store.append_rows(output["table"], [row])
                except TableError:
                    continue
                output["rows"].append(row)
            else:
                row = output["rows"][row_index]
                changed = False
                for index, value in values.items():
                    if row[index] not in (None, ""):
                        continue
                    try:
                        self.store.set_cells(output["table"], output["keys"][index],
                                             {row_index: value})
                    except TableError:
                        continue
                    row[index] = value
                    changed = True
                if not changed:
                    continue
            repaired.append(point)
        return repaired

    def _item_checks(self, steps):
        """X43, X44: the engine's checks of the output rows' items (item_checks.py): a row
        that names an item expired before the reference date or expiring within the period
        without its expiry, rows of one key whose statuses contradict each other, and the
        codes of a numbered list of the sources an output names only partly. X44b: rows a
        join repeated, an item expiring within the period called expired; a failed one
        goes to the reviewer first (a few rounds while it corrects something), the steps'
        own controls checked again with it; one still failing makes the result partial
        (incomplete). An output column no row fills goes to the reviewer here too."""
        if self.plan is None or self._waiting():
            return
        findings = self._item_findings(steps)
        initial_findings = list(findings)
        if findings and not self.stop:
            findings = self._item_fix(steps, findings)
        record_mended = False
        if self.records_table and document_fields.compares_records(self.request):
            record_mended = self._mend_record_discrepancies(steps)
            if record_mended:
                findings = self._item_findings(steps)
        repaired_due = []
        if any(finding["name"].startswith(("item_due_", "item_superseded_"))
               for finding in findings):
            repaired_due = self._mend_due(steps)
            if repaired_due:
                findings = self._item_findings(steps)
        repaired_window = []
        if self.window and renewed_items.window_records(
                self.store, self.sources, self.window, skip=self._own_tables()):
            repaired_window = self._mend_window_rows(steps)
            if repaired_window or self._window_beyond_dropped:
                findings = self._item_findings(steps)
        repaired_tolerance = []
        if any(finding["name"].startswith("item_tolerance_")
               for finding in findings):
            repaired_tolerance = self._mend_tolerance_rows(steps)
            if repaired_tolerance:
                findings = self._item_findings(steps)
        if any(finding["name"].startswith("item_tolerance_pass_")
               for finding in findings):
            repaired_tolerance += self._mend_tolerance_status(steps)
            if repaired_tolerance:
                findings = self._item_findings(steps)
        # AL8: a renewed item the reviewer left whose later record lies after the window
        # is taken out by the engine (both are dates the code compared)
        if any(finding["name"].startswith("item_renewed_") for finding in findings) and \
                self._drop_renewed(steps):
            findings = self._item_findings(steps)
        self._mend_groups(steps, findings)
        self._mend_fields(steps, findings)
        # Even after a deterministic repair, retain the original latest-record finding as
        # a failed control: the run that first produced the stale row was not complete.
        names = {finding["name"] for finding in findings}
        if repaired_due:
            findings.extend(finding for finding in initial_findings
                            if finding["name"].startswith(("item_latest_", "item_superseded_"))
                            and finding["name"] not in names)
        if repaired_tolerance:
            findings.extend(finding for finding in initial_findings
                            if finding["name"].startswith(("item_tolerance_",
                                                              "item_tolerance_detail_"))
                            and finding["name"] not in names)
        return_findings, repaired_returns = self._mend_return_categories(steps)
        # what remains of the content checks the reviewer got, _content_checks reports
        findings = [finding for finding in findings
                    if not finding["name"].startswith("content_")]
        for finding in findings:
            self.controls.append({
                "name": finding["name"], "rule": finding["rule"], "uses": [], "engine": True,
                "wording": finding["wording"], "sql": None, "table": None,
                "rows": finding["rows"], "sample": None, "status": CHECK_FAILED, "error": None,
                "unchecked": None})
        if self._period_mended:
            items = ", ".join("%s %s: %s -> %s" % (
                item["title"], item["column"], item["old"], item["new"])
                              for item in self._period_mended[:6])
            self.controls.append({
                "name": "period_total_mended", "rule":
                "sheet-period figures were wrong and were replaced from the file's own total "
                "row: %s" % items,
                "uses": [], "engine": True,
                "wording": {"key": "control_period_mended", "items": items},
                "sql": None, "table": None, "rows": len(self._period_mended),
                "sample": None, "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete", "message":
                             "sheet-period figures were corrected from the file's total row"}
        if return_findings:
            titles = ", ".join(dict.fromkeys(item["title"] for item in return_findings))
            changed = len(repaired_returns)
            flagged = [item for item in return_findings if not item.get("repairable")]
            if changed:
                self.controls.append({
                    "name": "return_categories_mended", "rule":
                    "return-reason category counts were replaced from the source rows: %s" % titles,
                    "uses": [], "engine": True,
                    "wording": {"key": "control_return_categories_mended", "table": titles},
                    "sql": None, "table": None, "rows": changed,
                    "sample": None, "status": CHECK_FAILED, "error": None, "unchecked": None})
            if flagged:
                unknown = ", ".join(dict.fromkeys(str(label) for item in flagged
                                                 for label in item.get("unmapped") or []))
                self.controls.append({
                    "name": "return_categories_unmapped", "rule":
                    "return-reason categories are not covered by the built-in vocabulary: %s" %
                    (unknown or titles),
                    "uses": [], "engine": True,
                    "wording": {"key": "control_return_categories_unmapped",
                                "table": titles, "items": unknown or titles},
                    "sql": None, "table": None, "rows": len(flagged),
                    "sample": None, "status": CHECK_FAILED, "error": None,
                    "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete",
                             "message": "return-reason categories need review: %s" % titles}
        if repaired_due:
            items = ", ".join("%s: %s" % (item, day.isoformat())
                              for item, day in repaired_due)
            self.controls.append({
                "name": "item_due_mended", "rule":
                "due dates were wrong and were replaced from the source: %s" % items,
                "uses": [], "engine": True,
                "wording": {"key": "control_due_mended", "table": "Result", "items": items},
                "sql": None, "table": None, "rows": len(repaired_due), "sample": None,
                "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete",
                             "message": "due dates were corrected from the source: %s" % items}
        for title, records in repaired_window:
            items = renewed_items.records_shown(records)
            self.controls.append({
                "name": clean_name("item_window_mended_" + title), "rule":
                "in-window source records missing from the result were appended: %s" % items,
                "uses": [], "engine": True,
                "wording": {"key": "control_window_mended", "table": title,
                            "items": items},
                "sql": None, "table": None, "rows": len(records), "sample": None,
                "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete",
                             "message": "missing in-window rows were added from the source: "
                                        "%s" % items}
        for title, items in self._window_beyond_dropped:
            self.controls.append({
                "name": clean_name("item_window_beyond_mended_" + title), "rule":
                "rows dated after the requested period were removed: %s" % items,
                "uses": [], "engine": True,
                "wording": {"key": "control_window_beyond_mended", "table": title,
                            "items": items},
                "sql": None, "table": None, "rows": len(items.split("; ")),
                "sample": None, "status": CHECK_FAILED, "error": None,
                "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete",
                             "message": "rows beyond the requested period were removed: %s" %
                                        items}
        if repaired_tolerance:
            items = ", ".join(dict.fromkeys(point["item"] for point in repaired_tolerance))
            self.controls.append({
                "name": "item_tolerance_mended", "rule":
                "out-of-tolerance rows or verdicts were replaced from the measured "
                "values: %s" % items,
                "uses": [], "engine": True,
                "wording": {"key": "control_tolerance_mended", "table": "Result",
                            "items": items},
                "sql": None, "table": None, "rows": len(repaired_tolerance),
                "sample": None, "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "incomplete",
                             "message": "tolerance rows or verdicts were corrected: %s" % items}
        for title, items in self._renewed_dropped:
            self.controls.append({
                "name": clean_name("item_renewed_dropped_" + title),
                "rule": "%s: no row is an item renewed beyond the request's period (the box "
                        "left out: %s)" % (title, items),
                "uses": [], "engine": True,
                "wording": {"key": "control_item_renewed_dropped", "table": title,
                            "items": items},
                "sql": None, "table": None, "rows": None, "sample": None,
                "status": CHECK_PASSED, "error": None, "unchecked": None})
        for title, column in sorted(self._date_sorted.items()):
            self.controls.append({
                "name": clean_name("item_date_order_" + title),
                "rule": "%s: the rows are in the order of the column %s (the box ordered "
                        "them)" % (title, column),
                "uses": [], "engine": True,
                "wording": {"key": "control_window_sorted", "table": title, "column": column},
                "sql": None, "table": None, "rows": None, "sample": None,
                "status": CHECK_PASSED, "error": None, "unchecked": None})
        if record_mended and not repaired_tolerance and not findings and self.stop and \
                self.stop.get("code") in ("check_failed", "incomplete"):
            self.stop = None
        if findings and not self.stop:
            self.stop = {"code": "incomplete", "message": "the result does not hold what the "
                         "request asks for: %s" % "; ".join(finding["rule"]
                                                           for finding in findings)}

    def _mend_periods(self, steps):
        """Use a sheet's own total row before a generic model repair is considered."""
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            keys = list(table["columns"])
            rows = [list(row) for row in table["rows"]]
            if len(labels) == len(keys) - 1 and keys and keys[0] == ROW_COLUMN:
                keys, rows = keys[1:], [row[1:] for row in rows]
            outputs.append({
                "name": step["title"] or step["name"], "table": step["table"],
                "columns": labels if len(labels) == len(keys) else keys,
                "keys": keys, "rows": rows,
            })
        self._period_mended = period_checks.mend(self.store, outputs)
        return self._period_mended

    def _grouped_outputs(self, steps):
        return [{"title": step["title"] or step["name"], "table": step["table"]}
                for step in steps
                if step["output"] and step["status"] == STEP_DONE and step["table"]]

    def _mend_return_categories(self, steps):
        """Correct mapped summaries; add an engine table for genuinely custom groupings."""
        found = returns_checks.summaries(self.store, self._grouped_outputs(steps), self.lang)
        repaired = returns_checks.mend(self.store, found)
        for number, item in enumerate(found, 1):
            if item.get("repairable"):
                continue
            name = "return_category_check_%d" % number
            try:
                added = returns_checks.supplemental(self.store, item, name)
            except TableError:
                continue
            lang = spelling.lang_code(self.lang) or "en"
            titles = {"hu": "Ellenőrzött visszaküldési kategóriák",
                      "da": "Kontrollerede returkategorier",
                      "de": "Geprüfte Rücksendekategorien",
                      "en": "Verified return categories"}
            steps.append({
                "name": added["name"], "title": titles[lang],
                "task": "Show the engine-computed return categories.", "uses": [item["source"]],
                "output": True, "status": STEP_DONE, "table": added["name"],
                "rows": added["row_count"], "sql": self.store.trace()[-1]["sql"],
                "attempts": 1, "respelt": [], "percent": [], "guarded": False,
                "regenerated": False, "restored": False, "overlooked": False,
                "piped": False, "points": [], "repeated": False, "error": None,
            })
            repaired.append(dict(item, supplemental=added["name"]))
        settled = {item.get("supplemental") or item["table"]: item for item in repaired}
        stale = returns_checks.stale_outputs(self.store, repaired)
        for step in steps:
            name = step.get("table")
            if name in settled:
                item = settled[name]
                step["settled_categories"] = returns_checks.settled_counts(item)
                step["settled_amount_at"] = 2 if item.get("supplemental") else item["amount"]
            elif step["output"] and name in stale:
                step.update(status=STEP_FAILED, rows=None)
        return found, repaired

    def _mend_groups(self, steps, findings):
        """52/3 (AJ3): a group of the rows with no key that the reviewer left is set right
        by the engine (group_checks.mend): its key says "not given", a value it took from
        another group is emptied. Its control stays failed (the result is not done); the
        groups are kept for the result's sentence on the rows with no key."""
        found = group_checks.groups(self.store, self._grouped_outputs(steps))
        if any(finding["name"].startswith(("item_group_", "item_inherited_"))
               for finding in findings):
            lang = spelling.lang_code(self.lang) or "en"
            if group_checks.mend(self.store, found, lang):
                found = group_checks.groups(self.store, self._grouped_outputs(steps))
        self._groups = found

    def _mend_record_discrepancies(self, steps):
        """Remove output rows that falsely call a paired processor-document unpaired,
        and turn a paired category difference into its proved data-category finding."""
        if not self.records_table or self._waiting():
            return False
        outputs, stored = [], {}
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step.get("table"):
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            title = step["title"] or step["name"]
            stored[title] = step
            outputs.append({"name": title, "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"]})
        if outputs:
            outputs[-1]["canonical"] = True
        records = self.store.table(self.records_table)
        repairs = document_fields.record_repairs(
            item_checks._source_tables(self.store, self._own_tables()), records["columns"],
            records["rows"], outputs, self.lang)
        changed = False
        for repair in repairs:
            step = stored.get(repair["name"])
            if not step:
                continue
            deleted, replacements, additions = (repair["deleted"], repair["replaced"],
                                                  repair.get("added") or [])
            for row_index, column, value in replacements:
                if column >= len(self.store.table(step["table"])["columns"]):
                    continue
                try:
                    key = self.store.table(step["table"])["columns"][column]
                    self.store.set_cells(step["table"], key, {row_index: value})
                    changed = True
                except TableError:
                    continue
            try:
                if deleted:
                    self.store.delete_rows(step["table"], deleted)
                    changed = True
                if additions:
                    self.store.append_rows(step["table"], additions)
                    changed = True
            except TableError:
                continue
            step["rows"] = len(self.store.table(step["table"])["rows"])
            items = ", ".join(repair["items"])
            self.controls.append({
                "name": clean_name("item_record_mended_" + repair["name"]),
                "rule": "%s: false counterpart findings removed or replaced from the "
                        "paired register/document records: %s" % (repair["name"], items),
                "uses": [], "engine": True,
                "wording": {"key": "control_record_mended", "table": repair["name"],
                            "items": items, "removed": len(deleted),
                            "changed": len({row for row, _, _ in replacements}),
                            "added": len(additions)},
                "sql": None, "table": None,
                "rows": len(set(deleted) | {row for row, _, _ in replacements}) + len(additions),
                "sample": None, "status": CHECK_PASSED, "error": None,
                "unchecked": None})
        return changed

    def _mend_fields(self, steps, findings):
        """54/4 (AL5): a field the reviewer left filled with a sentence of the documents is
        emptied by the engine: an empty field with its control failed (the result is not
        done) rather than another text standing for the value."""
        if not any(finding["name"].startswith("item_field_slip_") for finding in findings):
            return
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"],
                            "table": step["table"]})
        tables = {output["name"]: output["table"] for output in outputs}
        for title, _, key, rows, _ in field_checks.slipped(outputs, self._known()):
            try:
                self.store.set_cells(tables[title], key, {row: None for row in rows})
            except (TableError, KeyError):
                continue

    def _item_fix(self, steps, findings):
        """The reviewer on the failed item checks, a few rounds at most (CHECK_ROUNDS) while
        it corrects something; the findings that remain. A control of the plan that passed
        before and fails after a correction stops the task as check_failed, like a control
        the corrections could not mend; one a correction left unable to run (a renamed
        column) is written again."""
        rerun = [control for control in self.controls
                 if control["status"] in (CHECK_PASSED, CHECK_FAILED) and control.get("sql")]
        for _ in range(CHECK_ROUNDS):
            live = [dict(finding, item=True, sql=None, table=None, sample=None,
                         status=CHECK_FAILED) for finding in findings]
            before = {step["name"]: step["status"] for step in steps}
            try:
                self._checkpoint()
                with self._budget("the time limit of a correction round",
                                  self.limits.fix_seconds):
                    self._fix(steps, live + rerun, len(self.fixes) + 1)
                    # a correction may rename the columns a control of the plan read: its
                    # query is written again on the tables as they are now
                    lost = [control for control in rerun if control["status"] == CHECK_ERROR]
                    if lost:
                        self._write_controls(steps, lost)
            except _Stop as e:
                # a stop before any step changed leaves the result as it was
                if any(step["status"] != before[step["name"]] for step in steps):
                    self.stop = {"code": e.code, "message": str(e)}
                    for step in steps:
                        if step["status"] in ("running", STEP_PENDING):
                            step.update(status=STEP_FAILED, error=step["error"] or str(e))
                return self._item_findings(steps)
            broken = [control for control in rerun if control["status"] == CHECK_FAILED
                      and not task_checks.order_only(control["rule"])]
            if broken:
                self.stop = {"code": "check_failed", "message": "the controls found errors "
                             "that could not be corrected: %s" % "; ".join(
                                 "%s (%s rows)" % (control["rule"], control["rows"])
                                 for control in broken)}
                return self._item_findings(steps)
            corrected = bool(self.fixes[-1]["fixes"])
            findings = self._item_findings(steps)
            if not findings or not corrected:
                break
        return findings

    def _cross_check(self, steps):
        """35/3: the output tables that judge the matrix's requirements agree with it
        (compliance_guard.cross_check): a "met" of another table where the matrix leaves
        the requirement open takes the matrix's status, in the stored table too, kept for
        the report. Returns ([(title, [codes], main title)] the codes a list of exceptions
        leaves out, [(title, [codes], main title)] the codes met in the matrix that a table
        holds open, [(title, [codes], main title)] the codes whose row of a list of
        exceptions holds another item's content or none, 36/2). A list of exceptions takes
        the rows it left out from the matrix (38/2, kept in self._completed for the report),
        loses the rows of the items the engine computes kept (42/3, self._cleared),
        and self._tally holds the matrix's verdicts counted for the text."""
        tables, stored = [], {}
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = {label["name"]: label["label"]
                      for label in self.store.column_labels(step["table"])}
            title = step["title"] or step["name"]
            stored[title] = step["table"]
            tables.append({"name": title, "columns": table["columns"], "labels": labels,
                           "rows": table["rows"]})
        if self._registers is None:
            self._registers = [
                {"name": name, "headers": headers, "rows": rows}
                for name, headers, rows in item_checks._source_tables(
                    self.store, self._own_tables())]
        wanted = {item_checks._spell(family, number)
                  for family, numbers in item_checks.requested_codes(self.request).items()
                  for number in numbers}
        found = compliance_guard.cross_check(tables, records=self._registers,
                                             texts=self.sources, lang=self.lang,
                                             wanted=wanted)
        # a correction step wrote a table again: what was set there before is gone
        current = {table["name"]: table for table in tables}
        for key, change in list(self._synced.items()):
            table = current.get(change["table"])
            if table is None or change["column"] not in table["columns"] or \
                    change["row"] >= len(table["rows"]) or \
                    table["rows"][change["row"]][table["columns"].index(change["column"])] \
                    != change["new"]:
                del self._synced[key]
        for key in list(self._completed):
            table = current.get(key[0])
            if table is None or not any(key[1] in row for row in table["rows"]):
                del self._completed[key]
        for key in list(self._cleared):
            if key[0] not in current:
                del self._cleared[key]
        if not found:
            self._tally = None
            return [], [], []
        self._tally = (found["main"], found["tally"]) if found.get("tally") else None
        changes = {}
        for change in found["changes"]:
            name = stored[change["table"]]
            changes.setdefault((name, change["column"]), {})[change["row"]] = change["new"]
            key = (change["table"], change["row"], change["column"])
            if key in self._synced:
                change = dict(change, old=self._synced[key]["old"])
            self._synced[key] = change
        for (name, column), values in changes.items():
            self.store.set_cells(name, column, values)
        # 42/3: the rows of a list of exceptions whose item the engine computes kept
        removed = {}
        for removal in found.get("removals") or ():
            removed.setdefault(removal["table"], []).append(removal)
        for title, items in removed.items():
            try:
                self.store.delete_rows(stored[title], [item["row"] for item in items])
            except TableError:
                continue
            for item in items:
                self._cleared[(title, item["code"])] = item
        # 38/2: the rows a list of exceptions left out, built from the matrix
        added = {}
        for addition in found.get("additions") or ():
            added.setdefault(addition["table"], []).append(addition)
        for title, items in added.items():
            try:
                self.store.append_rows(stored[title], [item["row"] for item in items])
            except TableError:
                found["omitted"].append((title, [item["code"] for item in items]))
                continue
            for item in items:
                self._completed[(title, item["code"])] = item
        return ([(title, codes, found["main"]) for title, codes in found["omitted"]],
                [(title, codes, found["main"]) for title, codes in found["contradicted"]],
                [(title, codes, found["main"]) for title, codes in found["misaligned"]])

    def _unbacked(self, outputs):
        """AJ2: the outputs with the repeats the files hold kept once (repeated_rows.backed):
        a voucher a claim lists twice is the data, not a join's copy, whether the claim is a
        table or only a PDF's text (item_checks.repeats judges the rest)."""
        out = []
        for output in outputs:
            try:
                sources = self.store.catalog()
                entry = next(item for item in sources if item["name"] == output["table"])
                bases = repeated_rows.base_tables(self.store, entry.get("sources") or (),
                                                  sources_only=True)
            except (StopIteration, TableError, KeyError):
                out.append(output)
                continue
            keep = repeated_rows.backed(output["rows"], bases, self.sources)
            if not keep:
                out.append(output)
                continue
            seen, rows = set(), []
            for row in output["rows"]:
                key = tuple(repeated_rows.norm(value) for value in row)
                if key in keep and key in seen:
                    continue
                seen.add(key)
                rows.append(row)
            out.append(dict(output, rows=rows))
        return out

    def _drop_renewed(self, steps):
        """AL8: the rows of an output dated from an earlier record of an item renewed
        beyond the request's window (renewed_items.later: its later record's date lies
        after the window's end) are deleted from the stored table; True when one was.
        Without a window nothing is deleted (the later date may still be the answer)."""
        if not self.window:
            return False
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"],
                            "table": step["table"]})
        dropped = False
        for title, _, found in renewed_items.later(self.store, self.sources, outputs,
                                                   skip=self._own_tables()):
            gone = [item for item in found if item[2] > self.window[1]]
            output = next((o for o in outputs if o["name"] == title), None)
            if not gone or output is None:
                continue
            try:
                self.store.delete_rows(output["table"], [item[4] for item in gone])
            except TableError:
                continue
            self._renewed_dropped.append((title, renewed_items.shown(gone)))
            dropped = True
        return dropped

    def _date_order(self, steps):
        """AL8: the outputs of a request asking for its rows in date order ("lejárat
        szerint rendezve") whose single date column the engine can tell
        (window_checks.date_column) are put in that order in the stored table, the earliest
        first, rows without a readable date last: an order is the engine's to keep, no
        value changes. The outputs it reordered are kept for the result's control."""
        if not window_checks.wants_order(self.request):
            return
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            headers = labels if len(labels) == len(table["columns"]) else table["columns"]
            rows = table["rows"]
            index = window_checks.date_column([str(h) for h in headers], rows,
                                              table["columns"])
            if index is None or len(rows) < 2:
                continue
            order = window_checks.order(rows, index)
            if order == list(range(len(rows))):
                continue
            try:
                for position, column in enumerate(table["columns"]):
                    self.store.set_cells(step["table"], column, {
                        new: rows[old][position] for new, old in enumerate(order)})
            except TableError:
                continue
            self._date_sorted[step["title"] or step["name"]] = str(headers[index])

    @staticmethod
    def _window_record_row(record, headers):
        values = record.get("values") or {}
        row = [None] * len(headers)
        for index, header in enumerate(headers):
            key = renewed_items.fold(header)
            if re.search(r"forras|source|file", key):
                row[index] = renewed_items._file(record.get("path"))
            elif re.search(r"torzsszam|employee|staff|personnel", key):
                row[index] = values.get("employee_id")
            elif re.search(r"nev|name|holder|munkavallalo|owner|employee", key):
                row[index] = values.get("holder")
            elif re.search(r"kiallit|issued", key):
                row[index] = values.get("issued")
            elif re.search(r"szam|number|group|csoport|code|id", key):
                row[index] = values.get("number")
            elif window_checks._DUE_HEADER.search(key):
                row[index] = record["day"].isoformat()
            elif re.search(r"okmany|document|licen[cs]e|certificate|certificat|kort", key):
                row[index] = values.get("document") or record.get("label")
        return row

    def _mend_window_rows(self, steps):
        """Append source records the deterministic window check found missing."""
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"],
                            "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"],
                            "table": step["table"]})
        by_title = {output["name"]: output for output in outputs}
        recovered = renewed_items.window_records(
            self.store, self.sources, self.window, skip=self._own_tables())
        repaired = []
        has_window_column = any(
            window_checks.date_column(output["columns"], output["rows"], output["keys"])
            is not None or any(window_checks._DUE_HEADER.search(renewed_items.fold(header))
                              for header in output["columns"])
            for output in outputs)
        if recovered and not has_window_column:
            step = next((item for item in steps if item.get("output")), None)
            if step is not None:
                headers = ["Név", "Okmány", "Szám / csoport", "Kiállítva",
                           "Lejárat", "Forrás"]
                aliases = [clean_name(header) for header in headers]
                sql = "SELECT %s WHERE 0" % ", ".join(
                    "NULL AS %s" % alias for alias in aliases)
                try:
                    result = self.store.query(sql, step["name"] + "_source_mended")
                    self.store.append_rows(result["name"], [
                        self._window_record_row(record, headers) for record in recovered])
                    step.update(table=result["name"], rows=len(recovered), status=STEP_DONE,
                                error=None)
                    output = {"name": step["title"] or step["name"], "keys": aliases,
                              "columns": headers, "table": result["name"],
                              "rows": self.store.table(result["name"])["rows"]}
                    outputs.append(output)
                    by_title[output["name"]] = output
                    repaired.append((output["name"], recovered))
                except TableError:
                    pass
        for title, records in renewed_items.missing_records(
                self.store, self.sources, outputs, self.window, skip=self._own_tables()):
            output = by_title.get(title)
            if output is None:
                continue
            rows = [self._window_record_row(record, output["columns"])
                    for record in records]
            try:
                self.store.append_rows(output["table"], rows)
            except TableError:
                continue
            output["rows"][:] = self.store.table(output["table"])["rows"]
            repaired.append((title, records))
        for output in outputs:
            index = window_checks.date_column(output["columns"], output["rows"],
                                              output["keys"])
            if index is None:
                continue
            late = [(row_number, row) for row_number, row in enumerate(output["rows"])
                    if index < len(row) and window_checks._day(row[index]) is not None
                    and window_checks._day(row[index]) > self.window[1]]
            if not late:
                continue
            try:
                self.store.delete_rows(output["table"], [number for number, _ in late])
            except TableError:
                continue
            shown = window_checks.shown([
                (window_checks._label(row, index), window_checks._day(row[index]))
                for _, row in late])
            self._window_beyond_dropped.append((output["name"], shown))
            output["rows"][:] = self.store.table(output["table"])["rows"]
        return repaired

    def _mend_due(self, steps):
        """Set a due-date table's existing rows to the source's dates in the window.

        The model may copy a certificate's later anniversary instead of the register's
        due date. The rows are repaired from the source, while _item_checks keeps the
        original finding as a failed control so the corrected run is not reported done."""
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"],
                            "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"],
                            "table": step["table"]})
        gaps = latest_records.missing_due(
            self.store, self._histories(), outputs, self.window, skip=self._own_tables())
        stale = latest_records.stale_due(
            self.store, self._histories(), outputs, self.window, skip=self._own_tables())
        source_rows = latest_records.due_source_rows(
            self.store, self._histories(), self.window, skip=self._own_tables())
        keys = frozenset(latest_records._key_values(self.store, self._own_tables()))
        by_title = {output["name"]: output for output in outputs}
        yes = {"Hungarian": "Igen", "Danish": "Ja", "German": "Ja"}.get(
            self.lang, "Yes")
        no = {"Hungarian": "Nem", "Danish": "Nej", "German": "Nein"}.get(
            self.lang, "No")
        repaired = []
        for title, missing in gaps:
            output = by_title.get(title)
            if output is None:
                continue
            rows = output["rows"]
            dates = [index for index, header in enumerate(output["columns"])
                     if window_checks._DUE_HEADER.search(
                         latest_records.fold(header))]
            markers = [index for index, header in enumerate(output["columns"])
                       if re.search(r"belul|within|innerhalb|inden", latest_records.fold(header))]
            dates = [index for index in dates if index not in markers]
            appended = []
            for token, day in missing:
                row_index = next((index for index, row in enumerate(rows)
                                  if token in latest_records._named(
                                      " | ".join(str(value) for value in row), keys)), None)
                if row_index is None:
                    source = source_rows.get(token)
                    if source is None:
                        continue
                    _, source_headers, source_cells = source
                    row = [None] * len(output["columns"])
                    for column, header in enumerate(output["columns"]):
                        folded = set(re.findall(
                            r"\w+", latest_records.fold(header)))
                        index = max(range(len(source_headers)), key=lambda candidate: len(
                            set(re.findall(
                                r"\w+", latest_records.fold(source_headers[candidate]))) &
                            folded), default=None)
                        words = set(re.findall(
                            r"\w+", latest_records.fold(source_headers[index]))) & folded \
                            if index is not None else set()
                        if index is not None and words:
                            row[column] = source_cells[index] if index < len(source_cells) else None
                    for column in dates:
                        row[column] = day.isoformat()
                    for column in markers:
                        row[column] = yes
                    for column, header in enumerate(output["columns"]):
                        if re.search(r"azonosit|identifier|\bid\b|\bcode\b",
                                     latest_records.fold(header)) and row[column] is None:
                            row[column] = token
                    appended.append((token, day, row))
                    continue
                try:
                    for column in dates:
                        self.store.set_cells(output["table"], output["keys"][column],
                                             {row_index: day.isoformat()})
                    for column in markers:
                        self.store.set_cells(output["table"], output["keys"][column],
                                             {row_index: yes})
                except TableError:
                    continue
                repaired.append((token, day))
            if appended:
                try:
                    self.store.append_rows(output["table"], [row for _, _, row in appended])
                except TableError:
                    appended = []
                repaired.extend((token, day) for token, day, _ in appended)
            if repaired:
                rows[:] = self.store.table(output["table"])["rows"]
        for title, stale_items in stale:
            output = by_title.get(title)
            if output is None:
                continue
            markers = [index for index, header in enumerate(output["columns"])
                       if window_checks._DUE_HEADER.search(latest_records.fold(header))]
            delete = []
            for token in stale_items:
                for row_index, row in enumerate(output["rows"]):
                    if token not in latest_records._named(
                            " | ".join(str(value) for value in row), {token}):
                        continue
                    changed = False
                    for column in markers:
                        if column < len(row) and latest_records._YES.match(
                                latest_records.fold(row[column]).strip()):
                            try:
                                self.store.set_cells(output["table"], output["keys"][column],
                                                     {row_index: no})
                            except TableError:
                                continue
                            changed = True
                    # A due list has no useful non-due row to keep.  Its stale date is
                    # removed even when the model omitted a yes/no marker column.
                    if not changed:
                        delete.append(row_index)
                        changed = True
                    if changed:
                        day = latest_records._effective_last(
                            self._histories()[token])[1]
                        repaired.append((token, day))
            if delete:
                try:
                    self.store.delete_rows(output["table"], sorted(set(delete)))
                    output["rows"] = self.store.table(output["table"])["rows"]
                except TableError:
                    repaired = [(token, day) for token, day in repaired
                                if token not in stale_items]
        return repaired

    def _item_findings(self, steps):
        self._date_order(steps)
        omitted, contradicted, misaligned = self._cross_check(steps)
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"],
                            "table": step["table"]})
        findings = []

        def add(name, key, rule, rows, **wording):
            findings.append({"name": clean_name(name), "rule": rule, "rows": rows,
                             "wording": dict(wording, key=key)})

        found = self._validity()
        for title, labels in item_checks.unmarked(found, outputs):
            items = ", ".join(labels)
            add("item_expiry_" + title, "control_item_expiry",
                "%s: rows name %s without its expiry (reference date %s%s)" % (
                    title, items, found["start"].isoformat(),
                    ", end of the period %s" % found["end"].isoformat() if found["end"]
                    else ""), len(labels), table=title, items=items)
        for title, labels in item_checks.unnamed(found, outputs):
            items = ", ".join(labels)
            add("item_unnamed_" + title, "control_item_unnamed",
                "%s: rows name the holders of %s, but no output names it, though it is "
                "expired or expires within the period" % (title, items), len(labels),
                table=title, items=items)
            findings[-1]["hint"] = "Name the item's own id (e.g. in a column of its own) in " \
                "the row of its holder that judges it, with its expiry and date."
        for title, column, groups in item_checks.conflicts(outputs):
            items = "; ".join("%s (%s)" % (key, " / ".join(statuses))
                              for key, statuses in groups)
            add("item_conflict_" + title, "control_item_conflict",
                "%s: rows of the same item hold different values in the column %s: %s" % (
                    title, column, items), len(groups), table=title, column=column,
                items=items)
        for title, extra, labels, row in item_checks.repeats(
                self.store, self._unbacked(outputs), skip=self._own_tables()):
            items = ", ".join(labels)
            add("item_repeat_" + title, "control_item_repeat",
                "%s: %d rows repeat another row in every column (%s): a join matched a row "
                "more than once, e.g. a person with two rows in another table (two "
                "competences or certificates of one role); join on the full key, aggregate "
                "first, or select distinct rows" % (title, extra, items), extra,
                table=title, n=extra, items=items)
            findings[-1]["example"] = " | ".join(_shown(value) for value in row)
        for title, labels in item_checks.mislabeled(found, outputs):
            items = ", ".join(labels)
            add("item_mislabel_" + title, "control_item_mislabel",
                "%s: rows call %s expired, though it is valid on the reference date (%s) and "
                "expires only within the period: mark it as expiring, with its date" % (
                    title, items, found["start"].isoformat()), len(labels),
                table=title, items=items)
        # X44 (UC16 .52): a matrix asked per role (R01-R06) with one row, or a role twice
        listed = set()
        for title, missing, repeated in item_checks.code_rows(
                self.store, self.sources, self.request, outputs,
                skip=self._own_tables()):
            listed.add(title)
            items = "; ".join(part for part in (
                "missing: %s" % ", ".join(missing) if missing else "",
                "more than once: %s" % ", ".join(repeated) if repeated else "") if part)
            add("item_codes_" + title, "control_item_codes",
                "%s: the request asks for a row of each of its items, but %s" % (title, items),
                len(missing) + len(repeated), table=title,
                missing=", ".join(missing) or "-", repeated=", ".join(repeated) or "-")
            findings[-1]["hint"] = "Give each item of the request's list exactly one row: " \
                "select from the list of the items (the source table of the codes) and LEFT " \
                "JOIN the evidence to it, so an item without evidence keeps its row (as " \
                "missing); an item with more rows of evidence (two competences of one " \
                "person) gets one row that joins them (GROUP_CONCAT) with its worst status."
        for title, codes in item_checks.missing_codes(
                self.store, self.sources, self.request, outputs,
                skip=self._own_tables()):
            if title in listed:
                continue
            items = ", ".join(codes)
            add("item_missing_" + title, "control_item_missing",
                "%s: no row for %s, though the sources list them with the others" % (
                    title, items), len(codes), table=title, items=items)
        # 35/3 (UC14, UC20): a list of exceptions without a requirement the matrix leaves open
        for title, codes, main in omitted:
            items = ", ".join(codes)
            add("item_listed_" + title, "control_item_listed",
                "%s: no row for %s, though the matrix %s does not hold them met" % (
                    title, items, main), len(codes), table=title, items=items, main=main)
            findings[-1]["hint"] = "This list holds the matrix's exceptions of its kind: " \
                "add a row for each of these items, built from the matrix's rows (its " \
                "status and reasoning), so the two tables agree."
        # 35/3 (UC20 34/2): K04/K06/K08 met in the matrix, "not verified" in another table
        for title, codes, main in contradicted:
            items = ", ".join(codes)
            add("item_against_" + title, "control_item_against",
                "%s: holds %s open (or lists them as exceptions), though the matrix %s holds "
                "them met" % (title, items, main), len(codes), table=title, items=items,
                main=main)
            findings[-1]["hint"] = "The matrix's verdict, checked against the sources, " \
                "holds: build this table's verdicts from the matrix's rows (join it on the " \
                "item's code), so a met item is not listed as open; change the matrix only " \
                "if its own source does not back the item."
        # 36/2 (UC20 .53): K05's row of the list of gaps empty, K12's holding the references
        for title, codes, main in misaligned:
            items = ", ".join(codes)
            add("item_aligned_" + title, "control_item_aligned",
                "%s: the rows of %s hold another item's content or none, set against the "
                "matrix %s" % (title, items, main), len(codes), table=title, items=items,
                main=main)
            findings[-1]["hint"] = "Build this list's rows by joining the matrix on the " \
                "item's code (not by the order of the rows): each row takes its status, " \
                "requirement and reasoning from the matrix row of its own code."
        # 39/2 (UC20 .56): the rows whose reasoning the guard corrected (an invented
        # threshold, a verdict against the status, a slipped quote, a count left short) are
        # not sent to the reviewer: the guard and reasoning_regen set them right row by row,
        # and a rewrite of the whole matrix lost its status column and shifted its rows.
        # _content_checks reports them (control_reasoning).
        for step in steps:
            piped = step.get("piped") if step["status"] == STEP_DONE else None
            if piped:
                title = step["title"] or step["name"]
                add("content_cells_" + step["name"], "control_cell_table",
                    "%s: %d cells hold a table row instead of one value" % (title, len(piped)),
                    len(piped), table=title, column=piped[0]["column"],
                    items=", ".join(str(cell["row"] + 1) for cell in piped))
                findings[-1]["hint"] = "Put one value in each cell: the value of the source " \
                    "table's column the cell stands for, not the whole row of that table " \
                    "('| R01 | ... |')."
        # 34/6 (UC16 .52): R03's 10% availability against the required 50%, shown as data
        for title, labels in item_checks.shortfalls(
                self.store, self.sources, outputs,
                skip=self._own_tables()):
            items = "; ".join(labels)
            add("item_shortfall_" + title, "control_item_shortfall",
                "%s: rows show a figure beyond the threshold the sources set for its item, "
                "without saying that the requirement is not met: %s (figure / threshold)" % (
                    title, items), len(labels), table=title, items=items)
            findings[-1]["hint"] = "Mark each such item as not meeting the requirement: " \
                "in the row of the item (a status or verdict column naming the requirement) " \
                "or as a row of the list of gaps, with its figure and the threshold."
        # 40/4 (UC16 .57): R06's TAN-0577 is not in the certificate register, and R03's
        # holder is available 10% in 2027-02 and 2027-03 against the required 50%: facts
        # the engine computed, not the model's judgement
        for title, tokens in item_checks.unregistered_unmarked(self._unregistered(), outputs):
            items = ", ".join(tokens)
            add("item_unregistered_" + title, "control_item_unregistered",
                "%s: no row says that %s is missing from its register, though a row judges "
                "its item" % (title, items), len(tokens), table=title, items=items)
            findings[-1]["hint"] = "The record the item's evidence refers to is not in its " \
                "register: name it in the row of the item as missing (not verified), with " \
                "its id; never put another record of the same holder in its place."
        for title, labels in item_checks.availability_unmarked(self._availability(),
                                                               outputs):
            items = "; ".join(labels)
            add("item_availability_" + title, "control_item_availability",
                "%s: rows do not mark the months whose availability is below the item's "
                "threshold: %s (months / threshold)" % (title, items), len(labels),
                table=title, items=items)
            findings[-1]["hint"] = "Compute the availability month by month (100% minus " \
                "the share booked on other projects, in percent) and mark the item as not " \
                "meeting the requirement in its row, naming the months below the threshold " \
                "and their figures; an average over the months hides them."
        for title, labels in item_checks.contradictions(outputs):
            items = "; ".join(labels)
            add("item_state_" + title, "control_item_state",
                "%s: the status of rows contradicts their own finding: %s (finding / "
                "status)" % (title, items), len(labels), table=title, items=items)
            findings[-1]["hint"] = "A row's status follows its findings: a gap, an expired " \
                "or missing record makes it not met, and a row with no gap is not 'not met'; " \
                "set the status (or the finding) of these rows right."
        # AJ8 (.64, calibration): a device calibrated again judged by its earlier certificate
        for title, wrong in latest_records.stale(self._histories(), outputs):
            items = "; ".join("%s: %s (%s) instead of %s (%s)" % (
                token, day.isoformat(), _file_name(source), now.isoformat(),
                _file_name(now_source)) for token, day, source, now, now_source in wrong)
            add("item_latest_" + title, "control_item_latest",
                "%s: rows take an item's dates from an earlier record of it, though a later "
                "one exists: %s" % (title, items), len(wrong), table=title, items=items)
            findings[-1]["hint"] = "An item with more dated records (a device calibrated " \
                "again, a renewed certificate) is judged by its latest record only: take its " \
                "dates from the record with the latest dates (MAX of the date per item id), " \
                "never from an earlier one, and judge the row again from them." + (
                    " The task table %s holds every record's dates (latest = 1: the latest "
                    "record, a document as well), a row per dated line: take the item's "
                    "latest date with COALESCE((SELECT MAX(r.date_value) FROM %s r WHERE "
                    "r.item_id = <item id> AND r.latest = 1), <the source table's date>)." % (
                        self.latest_table, self.latest_table)
                    if self.latest_table else "")
        # AL4 (.69, calibration): a renewed device still called due, its row undated
        for title, wrong in latest_records.superseded(self._histories(), outputs,
                                                     self._horizon()):
            items = "; ".join("%s: %s, though %s runs until %s (%s)" % (
                token, _shown(said), _file_name(source), day.isoformat(), label)
                for token, said, source, label, day in wrong)
            add("item_superseded_" + title, "control_item_superseded",
                "%s: rows call an item expired or due, though its latest record runs past %s: "
                "%s" % (title, self._horizon().isoformat(), items), len(wrong), table=title,
                items=items)
            findings[-1]["hint"] = "These items were renewed (calibrated again, a new " \
                "certificate): their latest record runs past the request's date, so they " \
                "are neither expired nor due. Judge them by their latest record (" + (
                    "the task table %s: COALESCE((SELECT MAX(r.date_value) FROM %s r WHERE "
                    "r.item_id = <item id> AND r.latest = 1), <the source table's date>)" % (
                        self.latest_table, self.latest_table)
                    if self.latest_table else "its document") + \
                "): drop them from a list of due items, or set their row's status and dates " \
                "to the latest record's."
        for title, missing in (latest_records.missing_due(
                self.store, self._histories(), outputs, self.window, skip=self._own_tables())
                if latest_records.due_requested(self.request) else []):
            items = ", ".join("%s: %s" % (item, day.isoformat())
                              for item, day in missing)
            add("item_due_" + title, "control_due_missing",
                "%s: due source rows are missing from the result: %s" % (title, items),
                len(missing), table=title, items=items)
            findings[-1]["hint"] = \
                "Keep every source row whose due date is in the request's window. A newer " \
                "record may remove a stale due row, but all other due items need one row."
        for title, stale in (latest_records.stale_due(
                self.store, self._histories(), outputs, self.window,
                skip=self._own_tables()) if latest_records.due_requested(self.request) else []):
            items = ", ".join(stale)
            add("item_due_stale_" + title, "control_due_stale",
                "%s: newer records are still marked due: %s" % (title, items),
                len(stale), table=title, items=items)
            findings[-1]["hint"] = \
                "A source row superseded by a newer record is not due from the old date; " \
                "clear its due marker or remove the stale row from the due list."
        # An instrument named in an overview is not a row in the exception list.
        points = self._tolerances()
        details = tolerance_checks.detail_tables(outputs) if points else []
        tables = details or outputs
        lost = tolerance_checks.missing(points, tables)
        if lost and tables:
            title = tables[-1]["name"]
            items = "; ".join("%s: %s against %s (%s)" % (
                point["item"], point["deviation"], point["tolerance"], point["file"])
                for point in lost)
            add("item_tolerance_" + title, "control_tolerance_missing",
                "%s: no row names an item whose document writes a deviation beyond its "
                "tolerance: %s" % (title, items), len(lost), table=title, items=items)
            findings[-1]["hint"] = "The documents of these items write a deviation beyond " \
                "the tolerance (the engine read it; see OUT OF TOLERANCE): name each as out " \
                "of tolerance in the result, with its deviation, tolerance and document. " \
                "Read a document's points as it writes them (a PDF's table comes as text, " \
                "column by column) and compare abs(norm_value(deviation)) > " \
                "norm_value(tolerance)."
        incomplete = tolerance_checks.incomplete(points, tables)
        if incomplete and tables:
            title = tables[-1]["name"]
            items = "; ".join("%s: %s against %s" % (
                point["item"], point["deviation"], point["tolerance"])
                for point in incomplete)
            add("item_tolerance_detail_" + title, "control_tolerance_detail",
                "%s: out-of-tolerance rows omit the measured or tolerance figure: %s" % (
                    title, items), len(incomplete), table=title, items=items)
            findings[-1]["hint"] = \
                "Keep the signed deviation and the source tolerance in the row of every " \
                "out-of-tolerance item, not only its id and verdict."
        false_pass = tolerance_checks.false_pass(points, outputs)
        if false_pass and outputs:
            title = outputs[-1]["name"]
            items = "; ".join("%s: %s against %s" % (
                point["item"], point["deviation"], point["tolerance"])
                for point in false_pass)
            add("item_tolerance_pass_" + title, "control_tolerance_pass",
                "%s: out-of-tolerance rows have a missing or inconsistent verdict: %s" % (
                    title, items), len(false_pass), table=title, items=items)
            findings[-1]["hint"] = \
                "A measured deviation outside the tolerance is a failed result even when " \
                "the certificate cover says passed; set the verdict and any out-of-tolerance " \
                "flag from the point values."
        # AL8 (AK14, O1: Gulyás Ferenc's licence from his sheet, though a renewal document
        # with a new number is valid until 2036): an item renewed under a new id
        for title, column, found in renewed_items.later(self.store, self.sources, outputs,
                                                        skip=self._own_tables()):
            items = renewed_items.shown(found)
            add("item_renewed_" + title, "control_item_renewed",
                "%s: rows take an item's date (%s) from an earlier record, though a later "
                "record of the same item (a renewal, a new document) exists: %s" % (
                    title, column, items), len(found), table=title, column=column,
                items=items)
            findings[-1]["hint"] = "An item renewed later (the same holder's document of " \
                "the same kind, in another file or row, often under a new number) is judged " \
                "by its latest validity only: take its date from the latest record and judge " \
                "the row again; a row the later date takes out of the request's period is " \
                "left out."
        # AL8 (.69, O1 EN: Csonka's and Farkas's GKI cards left out): the sources' validity
        # dates within the window that no row of the list carries (renewed ones aside)
        parsed_missing = dict(renewed_items.missing_records(
            self.store, self.sources, outputs, self.window, skip=self._own_tables()))
        for title, gone in renewed_items.missed(self.store, self.sources, outputs,
                                                self.window, skip=self._own_tables()):
            items = renewed_items.missed_shown(gone)
            records = parsed_missing.get(title) or []
            detail = renewed_items.records_shown(records)
            add("item_window_missing_" + title, "control_window_missing",
                "%s: the sources hold items whose validity ends within the request's period "
                "(%s, until %s), but no row lists them: %s" % (
                    title, self.window[2], self.window[1].isoformat(), items), len(gone),
                table=title, window=self.window[2], end=self.window[1].isoformat(),
                items=items)
            findings[-1]["hint"] = "Read every dated item of every file (a data sheet holds " \
                "several documents, each a row of its own) and keep each whose date is within " \
                "the period; an item renewed later (a later record of the same holder's " \
                "document) is judged by its latest date. Re-read and list these complete " \
                "source records: %s." % detail
        # AL8 (.69, O1 EN): rows dated after the window the request names, and a list asked
        # in date order that is not in it (the engine orders an output whose date column
        # it can tell, _date_order; this is what is left)
        for title, column, late in window_checks.beyond(outputs, self.window):
            items = window_checks.shown(late)
            add("item_window_" + title, "control_window_beyond",
                "%s: %d rows are dated after the end of the request's period %s (%s), in the "
                "column %s: %s" % (title, len(late), self.window[2], self.window[1].isoformat(),
                                   column, items), len(late), table=title, column=column,
                window=self.window[2], end=self.window[1].isoformat(), items=items)
            findings[-1]["hint"] = "Keep only the rows whose date (%s) is on or before %s " \
                "(WHERE to_date(column) <= '%s'), counted from TODAY; a row with a later " \
                "date is not within the period." % (column, self.window[1].isoformat(),
                                                     self.window[1].isoformat())
        for title, column in window_checks.unsorted(outputs, self.request):
            add("item_order_" + title, "control_window_order",
                "%s: the request asks for the rows in date order, but they are not in the "
                "order of the column %s" % (title, column), None, table=title, column=column)
            findings[-1]["hint"] = "Order the rows by the date (ORDER BY to_date(%s)), the " \
                "earliest first." % column
        # AJ8 (.64, patient leaflets): "8–12" against "8:00-12:00" marked as different
        for title, column, wrong in value_compare.verdicts(outputs):
            items = "; ".join("%s: %s / %s -> %s" % (label, _shown(left), _shown(right),
                                                    _shown(said))
                              for label, left, right, said in wrong)
            add("item_compare_" + title, "control_compare_verdict",
                "%s: the verdict of the column %s contradicts the compared values once they "
                "are written in one form: %s" % (title, column, items), len(wrong),
                table=title, column=column, items=items)
            findings[-1]["hint"] = "Compare the values in one form, not as text: a time " \
                "range 8–12 = 8:00-12:00 = 08.00–12.00 óra, a day without hours ('-', " \
                "'closed', 'zárva', 'nincs rendelés') is the same on both sides, a date or " \
                "a number written otherwise is the same value. Use the engine's " \
                "same_value(a, b) (1 when the same) for the verdict, never your own string " \
                "handling, and set these rows' verdict right."
        # AJ8 (live run of the fix): the leaflet's "13:00 - 17:00" typed as "13:00-16:00"
        for title, column, wrong in value_compare.transcribed(outputs, self.sources):
            items = "; ".join("%s: %s, %s: %s" % (label, _shown(cell), _file_name(path),
                                                  written)
                              for label, cell, written, path in wrong)
            add("item_written_" + title, "control_compare_source",
                "%s: cells of the column %s hold another value than the document's line of "
                "their row writes: %s" % (title, column, items), len(wrong),
                table=title, column=column, items=items)
            findings[-1]["hint"] = "Take each of these values as the document writes it on " \
                "the line of its row (its own document, the line naming the row), never " \
                "from the other side of the comparison, and judge the row again."
        for title, column, wrong in value_compare.truncated_old_values(
                outputs, self.sources):
            items = "; ".join("%s: %s, %s: %s" % (label, _shown(cell), _file_name(path),
                                                  written)
                              for label, cell, written, path in wrong)
            add("item_truncated_" + title, "control_compare_source",
                "%s: the old-value column %s cuts text in the middle of a value in the "
                "item's own document: %s" % (title, column, items), len(wrong),
                table=title, column=column, items=items)
            findings[-1]["hint"] = (
                "Take the complete old value from the row's own document, including every "
                "minute, day and closing condition. The new/reference value must come from "
                "the dated reference source; do not use it as the old value.")
        for title, column, wrong in value_compare.reference_price_values(
                outputs, self._reference_sources(), self.sources):
            items = "; ".join("%s: %s, %s: %s" % (
                label, _shown(actual), _file_name(reference), _shown(expected))
                              for label, actual, expected, reference, _ in wrong)
            add("item_reference_price_" + title, "control_reference_price",
                "%s: the new-price column %s does not hold the dated price-list value: %s"
                % (title, column, items), len(wrong), table=title, column=column, items=items)
            findings[-1]["hint"] = "Join the item by its complete service name. Read the new " \
                "price only from the dated price-list table, never copy the leaflet's old price."
        role_wrong, schedule_wrong = value_compare.source_old_and_schedule_values(
            outputs, self.sources)
        for title, column, label, value, path in role_wrong:
            add("item_old_source_" + title + "_" + column, "control_compare_source",
                "%s: the old-value column %s holds a value not written in the row's own "
                "document (%s: %s)" % (title, column, _file_name(path), _shown(value)),
                1, table=title, column=column, items=label)
            findings[-1]["hint"] = "Leave an old value empty when that item document does not " \
                "state it, and never supply it from the reference schedule or price list."
        for title, column, label, verdict in schedule_wrong:
            add("item_schedule_" + title, "control_compare_verdict",
                "%s: the verdict %s marks equal opening hours as different (%s: %s)"
                % (title, column, label, _shown(verdict)), 1,
                table=title, column=column, items=label)
            findings[-1]["hint"] = "Compare the complete open time ranges. Closed days omitted " \
                "by a leaflet do not create a difference when all stated opening ranges agree."
        for title, column, rows in value_compare.all_differ(outputs):
            add("item_differ_" + title, "control_compare_all_differ",
                "%s: every one of its %d rows is marked as different in the column %s, and "
                "the code cannot compare its values: a comparison that differs everywhere is "
                "most likely a comparison of forms, not of values" % (title, rows, column),
                rows, table=title, column=column, n=rows)
            findings[-1]["hint"] = "Compare the values in one form, not as text (a time " \
                "range 8–12 = 8:00-12:00, a date or a number written otherwise): put the two " \
                "compared values in columns of their own and mark a row as different only " \
                "when the engine's same_value(a, b) is 0."
        for title, cells in value_compare.header_cells(outputs, self.sources):
            items = "; ".join("%s: %s" % (column, _shown(value)) for column, value in cells)
            add("item_header_" + title, "control_header_cells",
                "%s: cells hold a header or a heading instead of a value: %s" % (
                    title, items), len(cells), table=title, items=items)
            findings[-1]["hint"] = "These cells hold the text of a column header or of a " \
                "document's heading ('Consulting hours:'), not a value: take the value that " \
                "stands under or after that heading in the source."
        # AK6 (67/68, EN trip settlement): "B-2611-131" listed as "-2611-131", and the
        # forms of one identifier differing between two sources, listed as gaps
        tables = item_checks._source_tables(self.store, self._own_tables())
        for title, cells in identifier_forms.lost_prefix(tables, outputs):
            items = "; ".join("%s (%s)" % (cell, origin) for cell, origin in cells)
            add("item_id_cut_" + title, "control_identifier_cut",
                "%s: identifiers are written whole, letters included: %s (cell / the "
                "identifier of the sources)" % (title, items), len(cells), table=title,
                items=items)
            findings[-1]["hint"] = "An identifier is never cut: write it as the source does " \
                "('B-2611-131', never '-2611-131'), take it whole from the column, and " \
                "compare identifiers on the whole value (case and separators aside), never " \
                "after substr(), ltrim(), replace() or CAST."
        for title, pairs in identifier_forms.forms(tables, outputs):
            items = "; ".join("%s = %s: %s / %s" % pair for pair in pairs)
            add("item_id_forms_" + title, "control_identifier_forms",
                "%s: the sources write the same identifiers in the same form, or the "
                "difference of the forms is said and no gap is made of it: %s" % (
                    title, items), len(pairs), table=title, items=items)
            findings[-1]["hint"] = "The two sources write the same identifiers in different " \
                "forms (a letter prefix on one side only). Items are 'missing' or 'not in " \
                "the other source' only when no identifier of the other side is the same " \
                "once only the prefix is left out; compare on the part both sides write " \
                "(a column of its own, kept next to the whole identifier) and show the " \
                "identifier as its own source writes it."
        # 44/3 (AF4): a sheet's row of the result agrees with the sheet's own total row,
        # and a change of the part year is computed against the same period
        for found in period_checks.findings(self.store, outputs):
            items = "; ".join(found["items"])
            if found["kind"] == "total":
                add("period_total_" + found["title"], "control_period_total",
                    "%s: the figures of the rows that stand for a sheet are not those of "
                    "the sheet's own total row: %s" % (found["title"], items),
                    found["count"], table=found["title"], items=items)
            elif found["kind"] == "ambiguous":
                # 45/2 (AG2): no column's year or period can be read from the header
                add("period_unsure_" + found["title"], "control_period_unsure",
                    "%s: the year and period of each figure column of the sheets the rows "
                    "stand for can be read from the file: %s" % (found["title"], items),
                    found["count"], table=found["title"], items=items)
            else:
                add("period_base_" + found["title"], "control_period_base",
                    "%s: a change of the current part year is computed against the full "
                    "earlier year instead of its same period: %s" % (found["title"], items),
                    found["count"], table=found["title"], items=items)
            findings[-1]["hint"] = found["hint"]
        # 52/3 (AJ3): the tickets with no lot made a "lot" of their own, with another
        # lot's supplier
        for group in group_checks.groups(self.store, self._grouped_outputs(steps)):
            title = group["title"]
            if group["unmarked"]:
                add("item_group_" + title, "control_empty_group",
                    "%s: the rows whose %s is empty (%d rows of %s) form a group of their own "
                    "with no %s" % (title, group["source_label"], group["blank"],
                                    group["file"], group["label"]),
                    len(group["unmarked"]), table=title, column=group["label"],
                    n=group["blank"])
                findings[-1]["hint"] = (
                    "The %d source rows whose %s is empty belong to no %s: leave them out of "
                    "the groups (WHERE %s IS NOT NULL AND trim(%s) <> ''); the engine states "
                    "their count in the result. Only when the request asks for them, show them "
                    "in a row of their own whose key says that it is not given." % (
                        group["blank"], group["source_column"], group["source_column"],
                        group["source_column"], group["source_column"]))
            if group["inherited"]:
                items = ", ".join(dict.fromkeys(str(cell["value"])
                                                for cell in group["inherited"]))
                column = group["inherited"][0]["label"]
                add("item_inherited_" + title, "control_group_inherited",
                    "%s: the group of the rows with no %s holds %s in the column %s, though "
                    "those rows hold other values there" % (
                        title, group["source_label"], items, column),
                    len(group["inherited"]), table=title, column=column,
                    group=group["label"], items=items)
                findings[-1]["hint"] = (
                    "A value of another group (MAX, MIN or a bare column over rows of "
                    "different values) was given to the rows with no %s: leave those rows out "
                    "of the groups, or leave that column empty in their row." %
                    group["source_column"])
        # X44b: a column no row fills is mostly a join matching nothing (UC16 .51: the
        # role "R04 Munkavédelmi koordinátor" against the bare "R04", every role "no
        # candidate"); the reviewer gets it too, _content_checks reports what remains
        for title, column in task_checks.empty_columns(self.store, outputs):
            add("content_empty_" + column, "control_empty_column",
                "%s: the column %s is empty in every row" % (title, column), None,
                table=title, column=column)
            findings[-1]["hint"] = "No row fills it: the join or lookup that fills it " \
                "matches nothing. Compare the forms of the keys on both sides (a code with " \
                "its name, 'R04 Name', against the bare code 'R04'; case, spaces) and match " \
                "them, or fill it from the column that holds it."
        # AK17: a rank column that ranks the total row or follows no figure
        for title, column, problem in task_checks.rank_gaps(self.request, outputs):
            add("content_rank_" + column, "control_rank_" + problem,
                "%s: the rank column %s %s" % (
                    title, column, "ranks a total row" if problem == "total"
                    else "follows no figure column of the table"), None,
                table=title, column=column)
            findings[-1]["hint"] = "A rank is by the value the request ranks by, higher " \
                "first, rows of the same value sharing a rank (RANK() OVER (ORDER BY value " \
                "DESC) over the data rows only); a total row (Összesen, Total, Gesamt, " \
                "Végösszeg) gets no rank and does not count in the ranking."
        # AJ9: a company the compared tables spell differently came back as two
        split = {}
        for item in self._name_variants(steps):
            if item["relation"] == "same":
                for title in item["tables"]:
                    split.setdefault(title, []).append(item)
        for title, items in split.items():
            names = "; ".join("\u201c%s\u201d / \u201c%s\u201d" % item["names"]
                              for item in items)
            add("item_name_variant_" + title, "control_name_variant",
                "%s: the tables compared write the same company in two ways, and the result "
                "keeps them apart as two companies: %s" % (title, names), len(items),
                table=title, items=names)
            findings[-1]["hint"] = "Two tables spell the same company differently (its " \
                "legal form written out or abbreviated, accents, hyphens). Match, group and " \
                "look up the names with company_key() on both sides (company_key(a.name) = " \
                "company_key(b.name)), so each company is one row; show the name as one " \
                "table writes it."
        # 53/1 (AK2, AK5): every item of a source judged alike, one looked-up value for all
        sources = item_checks._source_tables(self.store, self._own_tables())
        for title, column, value, rows, source in uniform_checks.verdicts(outputs, sources):
            add("item_uniform_" + title, "control_uniform_verdict",
                "%s: every one of its %d rows says %s in the column %s, though it judges "
                "every item of %s: a comparison that finds the same for every item most "
                "likely matched none of them" % (title, rows, _shown(value), column, source),
                rows, table=title, column=column, value=_shown(value), n=rows)
            findings[-1]["hint"] = "Check the match between the two sources before the " \
                "verdict: compare the keys in one form (company_key() on both sides for " \
                "company names, norm_value() for values, trimmed codes; a name in a " \
                "document's text may stand with other words) and look each item up in the " \
                "other source; give the finding only to the items really not found there."
        for title, column, value, key, wrong in uniform_checks.lookups(outputs, sources):
            items = "; ".join("%s: %s" % (_shown(item), _shown(theirs))
                              for item, theirs in wrong)
            add("item_lookup_" + title, "control_uniform_lookup",
                "%s: every row holds %s in the column %s, though the source gives the rows' "
                "%s other values there: %s" % (title, _shown(value), column, key, items),
                len(wrong), table=title, column=column, value=_shown(value), items=items)
            findings[-1]["hint"] = "The lookup gave every row the same value: join the " \
                "source on each row's own key (its item code), never take the first row or " \
                "a MIN/MAX over all of them, and compute the row's figures from its own value."
        # 54/10 (AL13): a list of the exceptions that names every item of a source (the rows
        # of the items with nothing wrong that say OK are taken out by _trim_clear_rows)
        trimmed = {title for title, *_ in uniform_checks.clear_rows(outputs)}
        for title, rows, source in uniform_checks.full_lists(outputs, sources):
            if title in trimmed:
                continue
            add("item_full_list_" + title, "control_full_list",
                "%s: its %d rows name every item of %s, though the list is to hold only the "
                "items with a problem" % (title, rows, source), rows,
                table=title, n=rows, source=source)
            findings[-1]["hint"] = "The list holds only the exceptions: filter the rows of the " \
                "items that are fine out (WHERE no gap or difference is found), or, when the " \
                "request asks for the status of every item, give that table a title that says " \
                "so (not \"missing\" or \"faulty\"); the items without a problem have no row " \
                "in a list of the exceptions."
        # AL7 (.69, patient leaflets): "done" with no item at all
        for title in uniform_checks.empty_lists(self.request, outputs):
            add("item_empty_list_" + title, "control_empty_list",
                "%s: the request asks for a list, but no table of the result holds a row of "
                "data (each is empty or only says that nothing was found)" % title, 0,
                table=title)
            findings[-1]["hint"] = "Check every step on the way: a filter, a join or a " \
                "comparison that drops every row (keys or values written in other forms, a " \
                "date or a number read as text, a document's table read only in part) is " \
                "most likely wrong. Read the source rows again and keep the items the " \
                "request asks for; when the sources really hold none, leave the table " \
                "empty (the result then says that it found none)."
        # 54/7 (AL10, AK1 HU): an item listed as left out and counted in another output
        for title, counted, codes in overlap_checks.overlaps(outputs):
            items = ", ".join(codes)
            add("item_overlap_" + title, "control_left_out_counted",
                "%s: items listed as left out are counted in %s as well: %s" % (
                    title, counted, items), len(codes), table=title, other=counted,
                items=items)
            findings[-1]["hint"] = "An item is either counted or left out, never both: " \
                "decide each of these items from the documents (the rule that leaves it " \
                "out, the record that counts it) and keep it in one of the two tables only; " \
                "the totals follow the counted rows."
        # 54/4 (AL5): a field of a document filled with a sentence of the documents, and an
        # item "missing" whose identifier a document writes
        for title, column, _, rows, sample in field_checks.slipped(outputs, self._known()):
            add("item_field_slip_" + title + "_" + column, "control_field_slipped",
                "%s: the column %s holds sentences of the documents in %d rows (e.g. %s), "
                "not the value of its field" % (title, column, len(rows), _shown(sample)),
                len(rows), table=title, column=column, n=len(rows),
                value=_shown(sample)[:120])
            findings[-1]["hint"] = (
                "A field of a document (an identifier such as a tax number, a purpose, a "
                "list of categories) is read from %s: value of the row of that document "
                "whose label names the field (label LIKE '%%...%%'), for the party where the "
                "document writes it for several. Never a sentence, a point's text or a "
                "rule's quote in its place, never a point taken by its number, and never a "
                "value typed from the texts. A field no row holds stays empty (NULL)." % (
                    self.fields_table or "the document fields table")) \
                if self.fields_table else (
                "The column must hold the field's value as the document writes it, never a "
                "whole sentence, a point's text or a rule's quote in its place; when the "
                "documents do not state it, leave it empty (NULL).")
        for title, items in field_checks.written(outputs, sources, self.sources):
            listed = "; ".join("%s (%s: %s)" % item for item in items)
            add("item_absent_written_" + title, "control_absent_written",
                "%s: items marked as having no counterpart, though a document writes their "
                "identifier or their name: %s" % (title, listed), len(items), table=title,
                items=listed)
            findings[-1]["hint"] = (
                "These items have their document: it writes the item's identifier (a tax "
                "number, a registration number) or its company name, though it may write "
                "the name longer or shorter or another identifier. Pair the items with the "
                "documents by that identifier (the identifier in %s: value, trimmed, against "
                "the item's), then every item still unpaired by company_key() of the names; "
                "a differing identifier is a difference to show. Mark as missing only what "
                "neither finds." % (self.fields_table or "the documents"))
        if self.records_table:
            records = self.store.table(self.records_table)
            for item in document_fields.result_findings(
                    self.request, sources, records["columns"], records["rows"], outputs):
                if item["kind"] == "missing_discrepancy":
                    add(item["name"], "control_record_discrepancy",
                        "the register/document comparison leaves out a proved discrepancy for "
                        "%s (%s)" % (item["item"], item["detail"]), 1,
                        table="Result", items=item["item"], detail=item["detail"])
                    findings[-1]["hint"] = (
                        "Include this discrepancy in the result table with the processor and "
                        "contract reference. Pair each register row and is_own_party document "
                        "row by identifier, then normalized tax number, then company_key(); "
                        "compare the fields of that paired row.")
                else:
                    add(item["name"], "control_record_false_discrepancy",
                        "the result calls %s a discrepancy although its register and document "
                        "rows pair and agree (%s)" % (item["item"], item["detail"]), 1,
                        table="Result", items=item["item"])
                    findings[-1]["hint"] = (
                        "Remove this false discrepancy. A differing spelling of a company "
                        "name is not a gap after the identifier or normalized tax number "
                        "pairs the same register and document rows.")
        return findings

    def _name_variants(self, steps):
        """AJ9: the companies the output tables write under two names
        (company_names.variants) against the source tables and the records read from the
        documents; [] when there is nothing to compare."""
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            outputs.append({"name": step["title"] or step["name"],
                            "rows": self.store.table(step["table"])["rows"],
                            "reads": set(self.store.origins(step["table"]))})
        if not outputs:
            return []
        origins = [(name, rows) for name, _, rows in item_checks._source_tables(
            self.store, self._own_tables())]
        if self.rules_table:
            origins.append((self.rules_table, self.store.table(self.rules_table)["rows"]))
        try:
            return company_names.variants(outputs, origins)
        except Exception:  # noqa: BLE001 -- a check the engine cannot make: none
            return []

    def _file_totals(self):
        """R-K2: the engine's own control of every source table with a file total row:
        its data rows add up to that total, column by column. The summary rows are out
        of the data, so a difference means the file's rows were not told apart right
        (or its total is not the sum of its rows): the result is not complete then."""
        failed = []
        for entry in self.store.catalog():
            summary = entry.get("summary") or {}
            if entry["kind"] == "source" and summary.get("suspect"):
                # 42/5 (AE10): a row with a summary word whose figures add up to no group
                # stayed data; the result is not complete until someone looks at it
                origin = entry.get("source") or {}
                where = ", ".join(str(origin[key]) for key in ("path", "sheet")
                                  if origin.get(key)) or str(origin.get("file") or entry["name"])
                rows = ", ".join(str(number) for number in summary["suspect"])
                control = {
                    "name": clean_name("summary_suspect_" + entry["name"]),
                    "rule": "%s: no row that looks like a subtotal or total (source rows %s) "
                            "is counted as a record" % (where, rows),
                    "uses": [entry["name"]], "engine": True,
                    "wording": {"key": "control_summary_suspect", "where": where,
                                "rows": rows},
                    "sql": None, "table": None,
                    "rows": summary.get("suspect_count") or len(summary["suspect"]),
                    "sample": None, "status": CHECK_FAILED, "error": None, "unchecked": None}
                self.controls.append(control)
                failed.append(control)
            if entry["kind"] != "source" or not summary.get("totals") or \
                    (entry.get("source") or {}).get("truncated"):
                continue
            parts = []
            for total in summary["totals"]:
                for column, value in total["values"].items():
                    parts.append("SELECT %d AS file_row, '%s' AS measure, (SELECT total(%s) "
                                 "FROM %s) AS engine_total, %r AS file_total" % (
                                     total["row"], column, column, entry["name"], float(value)))
            if not parts:
                continue
            origin = entry.get("source") or {}
            where = ", ".join(str(origin[key]) for key in ("path", "sheet")
                              if origin.get(key)) or str(origin.get("file") or entry["name"])
            control = {
                "name": clean_name("file_total_" + entry["name"]),
                "rule": "%s: the data rows add up to the file's own total row" % where,
                "uses": [entry["name"], summary["table"]], "engine": True,
                "wording": {"key": "control_file_total", "where": where},
                "sql": "SELECT file_row, measure, engine_total, file_total, engine_total - "
                       "file_total AS difference FROM (%s) WHERE abs(engine_total - "
                       "file_total) > max(0.011, abs(file_total) * 1e-9)" % " UNION ALL ".join(
                           parts),
                "table": None, "rows": None, "sample": None, "status": None, "error": None}
            self._run_control(control)
            self.controls.append(control)
            if control["status"] != CHECK_PASSED:
                failed.append(control)
        if failed and not self.stop:
            self.stop = {"code": "check_failed", "message": "the data rows do not add up to the "
                         "file's own total, or rows look like its summary rows: %s"
                         % "; ".join(control["wording"]["where"] for control in failed)}

    def _content_checks(self, steps):
        """R-K6: the engine's checks of what the result holds, without a model
        (task_checks.py): the request's period is in the files' data, no output column
        of the plan is empty in every row, no output has twice the rows of all the source
        tables together. A failed one makes the result partial (incomplete)."""
        if self.plan is None or self._waiting():
            return
        failed = []

        def add(name, key, rule, rows=None, **wording):
            control = {"name": clean_name(name), "rule": rule, "uses": [], "engine": True,
                       "wording": dict(wording, key=key), "sql": None, "table": None,
                       "rows": rows, "sample": None, "status": CHECK_FAILED, "error": None,
                       "unchecked": None}
            self.controls.append(control)
            failed.append(rule)

        engine_tables = self._own_tables()
        gap = task_checks.period_gap(self.store, self.request, skip=engine_tables)
        if gap:
            found = " - ".join(gap["found"]) if gap["found"] else "-"
            add("content_period", "control_period",
                "the files hold no data of the period the request names: %s (their dates: %s)"
                % (", ".join(gap["missing"]), found),
                period=", ".join(gap["missing"]), found=found)
        outputs = []
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = [label["label"] for label in self.store.column_labels(step["table"])]
            outputs.append({"name": step["title"] or step["name"], "keys": table["columns"],
                            "columns": labels if len(labels) == len(table["columns"])
                            else table["columns"], "rows": table["rows"]})
        source_tables = item_checks._source_tables(self.store, self._own_tables())
        missing_receipts = uniform_checks.required_receipt_gaps(outputs, source_tables, self.sources)
        if missing_receipts:
            items = "; ".join("%s / %s / %s" % (person, kind, receipt or amount)
                              for person, kind, receipt, amount, _, _ in missing_receipts)
            add("content_receipts_missing", "control_receipt_missing",
                "the result omits source-proven missing receipts: %s" % items,
                rows=len(missing_receipts), table="result", items=items)
        for title, indexes, _ in uniform_checks.wrong_limit_rows(outputs, source_tables):
            add("content_limit_amount_" + title, "control_limit_amount",
                "%s: %d limit rows state a wrong excess amount" % (title, len(indexes)),
                rows=len(indexes), table=title, indexes=indexes)
        for title, indexes, _ in uniform_checks.wrong_claim_total_rows(
                outputs, self.sources, source_tables):
            add("content_claim_total_" + title, "control_claim_total",
                "%s: %d employee rows disagree with the source claim totals" % (
                    title, len(indexes)), rows=len(indexes), table=title, indexes=indexes)
        for title, column in task_checks.empty_columns(self.store, outputs):
            add("content_empty_" + column, "control_empty_column",
                "%s: the column %s is empty in every row" % (title, column),
                table=title, column=column)
        for title, quantity, price, rows in task_checks.quantity_price_gaps(outputs):
            add("content_quantity_price_" + title, "control_quantity_price",
                "%s: %d row(s) repeat the unit price as quantity or give zero quantity "
                "beside a positive unit price (%s / %s)" % (
                    title, rows, quantity, price),
                rows=rows, table=title, quantity=quantity, price=price)
        for title in task_checks.empty_results(self.store, outputs, skip=engine_tables):
            add("content_no_rows_" + title, "control_empty_result",
                "%s: no row, though the source tables have rows (every row was filtered out)"
                % title, table=title)
        for title, column, empty, rows in task_checks.source_gaps(self.request, outputs):
            add("content_source_" + column, "control_source_gaps",
                "%s: the column %s names no source in %d of its %d rows" % (
                    title, column, empty, rows), rows=empty,
                table=title, column=column, n=empty, of=rows)
        own = self._own_tables()
        unread = list(self.unread_sources)
        readable = set()
        for entry in self.store.catalog():
            if entry["kind"] != "source" or entry["name"] in own:
                continue
            origin = entry.get("source") or {}
            path = origin.get("path") or origin.get("file") or entry["name"]
            if entry.get("rows"):
                readable.add(path)
                readable.add(os.path.basename(path))
            else:
                if path not in unread:
                    unread.append(path)
        unread = sorted(path for path in set(unread)
                        if path not in readable and os.path.basename(path) not in readable)
        used = self._used_unread_sources(unread, steps, outputs)
        for path in used:
            add("content_unread_source_" + str(path), "control_source_unread",
                "%s: the requested source gave no readable row" % path, source=path)
        for path in set(unread) - used:
            self.controls.append({
                "name": clean_name("content_unread_source_note_" + str(path)),
                "rule": "%s: the source gave no readable row, but no step used it" % path,
                "uses": [], "engine": True,
                "wording": {"key": "control_source_unread_note", "source": path},
                "sql": None, "table": None, "rows": 0, "sample": None,
                "status": CHECK_PASSED, "error": None, "unchecked": None})
        for title, column, problem in task_checks.rank_gaps(self.request, outputs):
            add("content_rank_" + column, "control_rank_" + problem,
                "%s: the rank column %s %s" % (
                    title, column, "ranks a total row" if problem == "total"
                    else "follows no figure column of the table"),
                table=title, column=column)
        for title, rows, source in task_checks.fan_out(self.store, outputs, skip=engine_tables):
            add("content_rows_" + title, "control_fan_out",
                "%s: %d rows, at least twice as many as all the source tables together "
                "(%d): a join counted rows more than once" % (title, rows, source),
                table=title, n=rows, source=source)
        for step in steps:
            # AJ2: the rows the query repeated: the copies the engine took out (a passed
            # control saying so), the same item of two files (failed: one may restate the
            # other)
            repeated = step.get("repeated") if step["status"] == STEP_DONE else None
            if not repeated:
                continue
            title = step["title"] or step["name"]
            if repeated["groups"]:
                removed = sum(group["copies"] - group["kept"] for group in repeated["groups"])
                items = "; ".join(repeated_rows.shown(group["row"], 4)
                                  for group in repeated["groups"][:repeated_rows.MAX_SHOWN])
                self.controls.append({
                    "name": clean_name("content_repeats_" + step["name"]),
                    "rule": "%s: every item is one row (the box took out %d rows the query "
                            "repeated: %s)" % (title, removed, items),
                    "uses": [step["name"]], "engine": True,
                    "wording": {"key": "control_repeats_removed", "table": title,
                                "n": removed, "items": items},
                    "sql": None, "table": None, "rows": 0, "sample": None,
                    "status": CHECK_PASSED, "error": None, "unchecked": None})
            if repeated["files"]:
                items = "; ".join("%s (%s)" % (repeated_rows.shown(item["row"], 4),
                                               ", ".join(item["files"]))
                                  for item in repeated["files"][:repeated_rows.MAX_SHOWN])
                add("content_repeats_files_" + step["name"], "control_repeats_files",
                    "%s: no item is listed twice (%d rows are the same item in two files: %s)"
                    % (title, len(repeated["files"]), items), rows=len(repeated["files"]),
                    table=title, n=len(repeated["files"]), items=items)
        for step in steps:
            # X26: the engine downgraded a "met" nothing backed; the result shows the
            # corrected status, and is not done: the pairing of the step was wrong
            done = step["status"] == STEP_DONE
            every = (step.get("guarded") or []) if done else []
            if not (every or (done and step.get("piped"))):
                continue
            title = step["title"] or step["name"]
            labels = {label["name"]: label["label"]
                      for label in self.store.column_labels(step["table"])}
            # 36/2: a cell holding a table row the guard could not take a value of
            piped = step.get("piped") if done else None
            if piped:
                column = labels.get(piped[0]["column"]) or piped[0]["column"]
                items = ", ".join(sorted({labels.get(cell["column"]) or cell["column"]
                                          for cell in piped}))
                add("content_cells_" + step["name"], "control_cell_table",
                    "%s: %d cells hold a table row instead of one value (%s)" % (
                        title, len(piped), items), rows=len(piped),
                    table=title, column=column, items=items)
            reasoned = [fix for fix in every if fix["reason"] in _REASONED]
            if reasoned:
                column = labels.get(reasoned[0]["column"]) or reasoned[0]["column"]
                items = "; ".join(_reasoned_item(fix) for fix in reasoned)
                add("content_reasoning_" + step["name"], "control_reasoning",
                    "%s: the reasoning of %d rows of the column %s does not follow from the "
                    "requirement's own row and the commitment: %s" % (
                        title, len(reasoned), column, items), rows=len(reasoned),
                    table=title, column=column, n=len(reasoned), items=items)
            fixes = [fix for fix in every if fix["reason"] not in _REASONED]
            if not fixes:
                continue
            column = labels.get(fixes[0]["column"]) or fixes[0]["column"]
            items = "; ".join(_reasoned_item(fix) for fix in fixes)
            add("content_compliance_" + step["name"], "control_compliance",
                "%s: %d \"met\" statuses of the column %s rest on no commitment of their own "
                "requirement: %s" % (title, len(fixes), column, items), rows=len(fixes),
                table=title, column=column, n=len(fixes), items=items)
        # 35/3: a table's "met" set to the matrix's open verdict
        synced = {}
        for change in self._synced.values():
            if change["old"] != change["new"] and not change.get("note"):
                synced.setdefault((change["table"], change["against"]), []).append(change)
        for (title, main), changes in synced.items():
            items = "; ".join("%s (%s -> %s)" % (change["code"], change["old"], change["new"])
                              for change in sorted(changes, key=lambda item: item["row"]))
            add("content_sync_" + title, "control_sync",
                "%s: %d statuses contradicted the matrix %s and were set to its status: "
                "%s" % (title, len(changes), main, items), rows=len(changes),
                table=title, main=main, n=len(changes), items=items)
        # 38/2: a list of exceptions completed with the matrix rows it left out
        completed = {}
        for item in self._completed.values():
            completed.setdefault((item["table"], item["against"], bool(item.get("register"))),
                                 []).append(item["code"])
        for (title, main, register), codes in completed.items():
            items = ", ".join(sorted(codes))
            if register:
                # 41/1: by rule, from the table listing all the items (K13, K14 of UC20)
                add("content_completed_" + title, "control_completed_items",
                    "%s: %d rows of items of the table %s were missing and were added by "
                    "rule: %s" % (title, len(codes), main, items),
                    rows=len(codes), table=title, main=main, n=len(codes), items=items)
                continue
            add("content_completed_" + title, "control_completed",
                "%s: %d rows of items the matrix %s does not hold met were missing and were "
                "added from the matrix: %s" % (title, len(codes), main, items),
                rows=len(codes), table=title, main=main, n=len(codes), items=items)
        # 46/3: a checklist the request asks for, built by rule: its step failed
        for built in self._rebuilt:
            items = ", ".join(sorted(built["codes"]))
            add("content_checklist_" + built["table"], "control_checklist_built",
                "%s: the checklist the request asks for was not made by the model and was "
                "built by rule from %s (%d items: %s)" % (
                    built["table"], built["main"], len(built["codes"]), items),
                rows=len(built["codes"]), table=built["table"], main=built["main"],
                n=len(built["codes"]), items=items)
        # 42/3: a list of exceptions without the items the engine computes kept
        cleared = {}
        for item in self._cleared.values():
            cleared.setdefault(item["table"], []).append(item["code"])
        for title, codes in cleared.items():
            items = ", ".join(sorted(codes))
            add("content_cleared_" + title, "control_cleared",
                "%s: %d rows held items whose commitment keeps the requirement by the "
                "system's computation and were taken off: %s" % (title, len(codes), items),
                rows=len(codes), table=title, n=len(codes), items=items)
        # 44/7: the figures the box worked out itself must be in the result as it computed
        # them; one missing (the plan worked it out again, to another figure) is not done
        figures = task_figures.headlines(self.figures) if self.figures_table else []
        if figures:
            held = [table for table in self._output_tables(steps) if not table.get("working")]
            for figure in task_figures.missing(figures, held):
                value = task_figures.value_text(figure)
                key = "control_box_margin" if figure["figure"] == task_figures.MARGIN \
                    else "control_box_surplus"
                add("content_box_%s_%s" % (figure["figure"], figure["client"]), key,
                    "the result does not state the %s of %s the box computed over every row "
                    "of the files: %s" % (figure["figure"].replace("_", " "), figure["client"],
                                         value), client=figure["client"], value=value)
        if self.before:
            for title, column in task_checks.unchanged(self.request, self.before,
                                                       self._output_tables(steps)):
                key = "control_refine_column" if column else "control_refine_any"
                rule = ("%s: the column %s holds other values than in the result it refines"
                        % (title, column)) if column else \
                    "a value of the result differs from the result it refines"
                self.controls.append({
                    "name": clean_name("content_refine_" + (column or "result")), "rule": rule,
                    "uses": [], "engine": True,
                    "wording": {"key": key, "table": title, "column": column}, "sql": None,
                    "table": None, "rows": None, "sample": None, "status": CHECK_FAILED,
                    "error": None, "unchecked": None})
                if not self.stop:
                    # T08: the planner's text may say "corrected"; the values say otherwise
                    self.stop = {"code": "refine_unverified", "message": "the correction the "
                                 "request asks for could not be verified: %s" % rule}
            self._kept_parts(steps)
        if failed and not self.stop:
            self.stop = {"code": "incomplete", "message": "the result does not hold what the "
                         "request asks for: %s" % "; ".join(failed)}
        # done means the plan's controls passed: one the engine could not run, one whose
        # query could not fail on the data (vacuous, X24), or none that tested a row of
        # the result, leaves the result unverified
        own = [control for control in self.controls if not control.get("engine")]
        unrun = [control for control in own
                 if control["status"] in (CHECK_ERROR, CHECK_VACUOUS)]
        if own and not self.stop and (unrun or not any(
                control["status"] == CHECK_PASSED for control in own)):
            self.stop = {"code": "unverified", "message": "the result is not verified: %s" % (
                "; ".join("%s (%s)" % (control["rule"], control.get("error") or "not run")
                          for control in unrun) if unrun else
                "no control tested a row of the result")}
        # X24: an answer the box assumed, neither the user's nor stated by the request or
        # the documents, leaves the result partial: it may not be what the user means
        guessed = [question for question in self.questions
                   if question.get("status") == "assumed" and not question.get("basis_found")
                   and question.get("kind") != "missing_input"]
        if guessed and not self.stop:
            self.stop = {"code": "assumed", "message": "computed with answers the user did "
                         "not give: %s" % "; ".join(question["name"] for question in guessed)}

    def _used_unread_sources(self, unread, steps, outputs):
        """Unread sources that the request/plan actually uses, or that explain no result."""
        if not unread:
            return set()
        if not outputs or not any(output.get("rows") for output in outputs):
            return set(unread)
        catalog = {entry["name"]: entry for entry in self.store.catalog()}
        planned = [str(value) for step in self.plan.get("steps") or ()
                   for key in ("task", "uses", "title")
                   for value in ([step.get(key)] if not isinstance(step.get(key), list)
                                 else step.get(key) or ()) if value]
        planned_text = " ".join(planned + [str(item) for item in self.plan.get("needs") or ()])
        request_text = item_checks.fold(self.request)
        planned_text = item_checks.fold(planned_text)
        used = set()
        for path in unread:
            plain = str(path or "")
            stem = os.path.splitext(os.path.basename(plain))[0]
            names = {item_checks.fold(plain), item_checks.fold(os.path.basename(plain)),
                     item_checks.fold(stem), item_checks.fold(clean_name(stem, ""))}
            if any(name and (name in request_text or name in planned_text) for name in names):
                used.add(path)
                continue
            for entry_name, entry in catalog.items():
                origin = entry.get("source") or {}
                source = origin.get("path") or origin.get("file") or entry_name
                if item_checks.fold(source) not in names:
                    continue
                if any(entry_name in step.get("uses") or () for step in steps):
                    used.add(path)
                    break
        return used

    def _content_gate(self):
        """AM12: the final status cannot be done while an engine content check failed or
        could not verify the result. The model's own controls are deliberately excluded."""
        broken = [control for control in self.controls
                  if control.get("engine") and control.get("status") in
                  (CHECK_FAILED, CHECK_ERROR, CHECK_VACUOUS)]
        if broken and not self.stop:
            self.stop = {"code": "check_failed", "message":
                         "the engine's content controls did not verify the result: %s" %
                         "; ".join(control["rule"] for control in broken)}

    def _kept_parts(self, steps):
        """W5: what the refined result left out of the result it refines, though the
        request did not name it (task_checks.dropped): a table it did not name at all is
        taken over unchanged (self.restored, added by result()), a table named in part,
        a column or a labelled row makes the result partial (refine_dropped)."""
        after = [table for table in self._output_tables(steps) if not table.get("working")]
        if not after:
            return
        for item in task_checks.dropped(self.request, self.before, after):
            if item["restore"] is not None:
                self.restored.append(item["restore"])
                continue
            if item["column"]:
                key, what = "control_refine_kept_column", "the column %s" % item["column"]
            elif item["rows"]:
                key, what = "control_refine_kept_rows", "the rows %s" % ", ".join(item["rows"])
            else:
                key, what = "control_refine_kept_table", "the table"
            rule = "%s: %s of the result it refines is missing" % (item["table"], what)
            wording = {"key": key, "table": item["table"]}
            if item["column"]:
                wording["column"] = item["column"]
            if item["rows"]:
                wording["rows"] = ", ".join(item["rows"])
            self.controls.append({
                "name": clean_name("content_kept_" + (item["column"] or item["table"])),
                "rule": rule, "uses": [], "engine": True, "wording": wording, "sql": None,
                "table": None, "rows": len(item["rows"]) if item["rows"] else None,
                "sample": None, "status": CHECK_FAILED, "error": None, "unchecked": None})
            if not self.stop:
                self.stop = {"code": "refine_dropped", "message": "the refined result lacks "
                             "what the request did not ask to change: %s" % rule}

    def _restored_tables(self):
        """The tables taken over from the result this task refines, as they were (W5)."""
        return [{"name": table.get("name"), "table": None, "origin": "plan", "restored": True,
                 "step": None, "columns": list(table.get("columns") or []),
                 "sourced": list(table.get("sourced") or []),
                 "keys": list(table.get("keys") or table.get("columns") or []),
                 "formats": list(table["formats"]) if table.get("formats") else None,
                 "rows": [list(row) for row in table.get("rows") or []]}
                for table in self.restored]

    def _output_tables(self, steps):
        """The tables of the result: first every output table of the recipes, taken by the
        code as the engine computed them (every row, the columns of the method's output
        spec, unrounded), then the plan's output steps. A plan output that copies a
        recipe's output table (all its rows, some of its columns, perhaps rounded) is not
        taken as the model wrote it: in the recipe's order it is left out and listed in
        `self.copies` (the result holds the recipe's own table); in an order of its own (a
        ranking) it is kept with that order and its columns, origin "recipe_view", the
        figures taken by the code from the recipe's table."""
        tables = []
        computed = []
        self.copies = []
        lang = office_recipes.label_lang(self.lang)

        def worded(output):
            """The title and {column: label} of a recipe's output in the request's language."""
            title, labels = office_recipes.localized(output, lang)
            return title, {column["name"]: label
                           for column, label in zip(output["columns"], labels)}
        for record, output in (() if self._expense_audit_rebuilt else self._recipe_outputs()):
            try:
                table = self.store.table(output["table"])
            except TableError:
                continue
            computed.append((record, output, table))
            index = {name: position for position, name in enumerate(table["columns"])}
            columns = [column for column in output["columns"] if column["name"] in index]
            title, labels = worded(output)
            tables.append({"name": title, "table": output["table"],
                           "origin": "recipe", "method": record["method"],
                           "version": record["version"], "step": output["step"],
                           "grouping": output.get("grouping"),
                           "columns": [labels[column["name"]] for column in columns],
                           "keys": [column["name"] for column in columns],
                           "formats": [column["format"] for column in columns],
                           "rows": [[row[index[column["name"]]] for column in columns]
                                    for row in table["rows"]]})
        catalog = {entry["name"]: entry for entry in self.store.catalog()}
        for step in steps:
            if not step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            entry = catalog.get(step["table"]) or {}
            table = self.store.table(step["table"])
            labels = self.store.column_labels(step["table"]) if entry else []
            columns = [label["label"] for label in labels] or table["columns"]
            sourced = [label["sourced"] for label in labels] or [False] * len(columns)
            copy = None
            for record, output, source in computed:
                pairing = _copy_of(table["rows"], source["rows"])
                if pairing:
                    copy = record, output, source, pairing
                    break
            if copy and copy[3][1] == sorted(copy[3][1]):
                self.copies.append({"step": step["name"], "title": step["title"],
                                    "copy_of": worded(copy[1])[0]})
                continue
            if copy:
                record, output, source, (choice, order) = copy
                spec = {column["name"]: column for column in output["columns"]}
                title, labels = worded(output)
                keys = [source["columns"][index] for index in choice]
                tables.append({"name": step["title"] or step["name"], "table": step["table"],
                               "origin": "recipe_view", "method": record["method"],
                               "version": record["version"], "step": step["name"],
                               "view_of": title,
                               "columns": [labels[key] if key in spec else name
                                           for key, name in zip(keys, columns)],
                               "sourced": [key not in spec and flag
                                           for key, flag in zip(keys, sourced)],
                               "keys": keys,
                               "formats": [spec[key]["format"] if key in spec else None
                                           for key in keys],
                               "rows": [[source["rows"][row][index] for index in choice]
                                        for row in order]})
                continue
            percent = set(step.get("percent") or [])
            # Q7: a listed column must read as one kind of share; a value column mixing
            # fractions and other figures keeps its numbers as they are
            percent = {key for key in percent if key in table["columns"] and
                       task_report.percent_scale([row[table["columns"].index(key)]
                                                  for row in table["rows"]]) is not None}
            tables.append({"name": step["title"] or step["name"], "table": step["table"],
                           "origin": "plan", "step": step["name"], "columns": columns,
                           "sourced": sourced,
                           "keys": list(table["columns"]),
                           "formats": [PERCENT_FORMAT if key in percent else None
                                       for key in table["columns"]] if percent else None,
                           "rows": table["rows"]})
        if tables and all(table.get("rows") and all(
                all(cell in (None, "") for cell in row) for row in table["rows"])
                for table in tables):
            working = self._working_tables(steps, catalog)
            if any(table.get("rows") for table in working):
                tables = working
        if not tables:
            tables = self._working_tables(steps, catalog)
        return tables

    def _working_tables(self, steps, catalog):
        """K1: no output could be computed: the intermediate steps that were are the
        result's tables (`working`), as the engine computed them, so the result shows what
        was computed next to what is missing."""
        tables = []
        for step in steps:
            if step["output"] or step["status"] != STEP_DONE or not step["table"]:
                continue
            table = self.store.table(step["table"])
            labels = self.store.column_labels(step["table"]) if step["table"] in catalog \
                else []
            tables.append({"name": step["title"] or step["name"], "table": step["table"],
                           "origin": "plan", "working": True, "step": step["name"],
                           "columns": [label["label"] for label in labels] or table["columns"],
                           "sourced": [label["sourced"] for label in labels] or
                           [False] * len(table["columns"]),
                           "keys": list(table["columns"]), "formats": None,
                           "rows": table["rows"]})
        return tables

    def _assume_missing(self, missing):
        """The needs no source holds: each is an open point in the questions (status
        `assumed`, kind `missing_input`, without the engine's detail on a column that does
        not exist), computed without; the prompts that follow name them (MISSING_INPUTS),
        and with a sample the filler leaves what depends on them unfilled. No figure is
        made up for them."""
        taken = {question["name"] for question in (self.plan or {}).get("questions") or []}
        taken |= {question["name"] for question in self.questions + self.assumed_inputs}
        for index, text in enumerate(missing, 1):
            name = clean_name(text, "") or "input_%d" % index
            while name in taken:
                name += "_"
            taken.add(name)
            self.assumed_inputs.append({
                "name": name, "question": _NO_COLUMN.sub("", str(text))[:600] or str(text)[:600],
                "options": [], "default": None,
                "why": "", "status": "assumed", "kind": "missing_input"})
            self.missing_lines.append(self.assumed_inputs[-1]["question"])

    def _ask_missing(self, steps):
        """W3 (T03): inputs no source holds left the result without a single row: the
        task asks, once, what the user meant (an open question naming them) instead of
        ending with no result. Only when it may ask (ask="stop"), without a sample or a
        text the box writes, and when nothing else stopped it. Whether the question was
        put: the open points it names leave the result's missing inputs then."""
        if self.ask != ASK_STOP or not self.missing or self.stop or self.sample or \
                self.prose or self.plan is None or self._waiting() or \
                any(item.get("name") == MISSING_QUESTION for item in self.answered):
            return False
        if any(table["rows"] for table in self._output_tables(steps)):
            return False
        items = [item["question"] for item in self.assumed_inputs
                 if item.get("kind") == "missing_input"] or \
            [_NO_COLUMN.sub("", str(text)) for text in self.missing]
        items = list(dict.fromkeys(item for item in items if item))[:MAX_MISSING_ASKED]
        lang = office_recipes.label_lang(self.lang)
        self.questions.append({
            "name": MISSING_QUESTION, "question": (MISSING_ASK[lang] % "; ".join(items))[:600],
            "options": [], "default": None, "why": MISSING_WHY[lang], "status": "open",
            "kind": "missing_input"})
        self.assumed_inputs = [item for item in self.assumed_inputs
                               if item.get("kind") != "missing_input"]
        self.missing = []
        return True

    def _stops_at(self, questions):
        """Whether the plan's questions stop the run: any of them when asking, only
        those left open (no default) when unattended, none when assuming."""
        if self.ask == ASK_UNATTENDED:
            return any(question.get("status") == "open" for question in questions)
        # X23: a question the request or a document answers (assumed) does not stop it
        return self.ask == ASK_STOP and any(question.get("status") != "assumed"
                                            for question in questions)

    def _waiting(self):
        return self.ask != ASK_ASSUME and any(question.get("status") == "open"
                                            for question in self.questions)

    def _text(self, steps, notes=()):
        plan = self.plan or {}
        lines = [plan.get("summary") or ""]
        if plan.get("methods") and self.library:
            lines += ["", "Methods: %s" % ", ".join(
                "%s v%d" % (method.id, method.version)
                for method in map(self.library.get, plan["methods"]) if method)]
        assumptions = list(plan.get("assumptions") or []) + list(notes)
        if assumptions:
            lines += ["", "Assumptions:"] + ["- %s" % item for item in assumptions]
        if self._waiting():
            lines += ["", "Questions (nothing is computed until they are answered):"]
            lines += ["- %s" % user_question(question, self.lang)["question"]
                      for question in self.questions if question["status"] == "open"]
            return "\n".join(lines).strip()
        assumed = [question for question in self.questions if question["status"] == "assumed"]
        if assumed:
            lines += ["", "Open questions (computed with the assumed answer):"]
            lines += ["- %s -> %s" % (question["question"], question["default"])
                      for question in assumed]
        if self.assumed_inputs:
            lines += ["", "Not found in the files (computed without, left open):"]
            lines += ["- %s" % question["question"] for question in self.assumed_inputs]
        if plan.get("not_covered"):
            lines += ["", "Not covered:"] + ["- %s" % item for item in plan["not_covered"]]
        left_out = [item for item in self._source_list()["tables"] if item.get("summary_rows")]
        if left_out:
            lines += ["", "Summary rows of the files, not counted as data:"]
            lines += ["- %s: %s" % (", ".join(str(part) for part in (item["path"], item["sheet"])
                                              if part) or item["table"],
                                    ", ".join("%d %s" % (count, kind) for kind, count in
                                              item["summary_rows"].items() if count))
                      for item in left_out]
        missing = [step for step in steps if step["status"] != STEP_DONE]
        if missing:
            lines += ["", "Not computed:"] + ["- %s: %s" % (step["title"] or step["name"],
                                                            step["error"] or step["status"])
                                              for step in missing]
        if self.controls:
            lines += ["", "Controls:"] + ["- %s: %s" % (control["rule"], _control_state(control))
                                          for control in self.controls]
        if self.stop:
            lines += ["", "Stopped: %s" % self.stop["message"]]
        return "\n".join(lines).strip()

    def _source_list(self):
        """The pack's tables (file, sheet, rows) and documents the task read; the engine's
        own tables (the parameters, the rules taken from the documents) are not sources."""
        tables = []
        own = self._own_tables()
        for entry in self.store.catalog():
            if entry["kind"] != "source" or entry["name"] in own or \
                    (entry.get("source") or {}).get("summary_of"):
                continue
            origin = entry.get("source") or {}
            item = {"table": entry["name"], "rows": entry["rows"],
                    "path": origin.get("path") or origin.get("file"),
                    "sheet": origin.get("sheet")}
            summary = entry.get("summary")
            if summary:
                item["summary_rows"] = {key: summary.get(key) or 0
                                        for key in ("subtotal", "total", "group")}
                item["summary_table"] = summary.get("table")
                labels = {column["name"]: column.get("original") or column["name"]
                          for column in entry["columns"]}
                item["filled"] = [labels.get(name, name) for name in summary.get("filled") or []]
            tables.append(item)
        return {"tables": tables, "documents": [path for path, _ in self.sources]}

    def _script_sources(self):
        """The text a foreign run of the result may come from: the request, the documents
        (their text and path) and the source tables (their text cells, labels and files)."""
        sources = [self.request, self.context] + [part for path, text in self.sources
                                                  for part in (path, text)]
        own = self._own_tables()
        for entry in self.store.catalog():
            if entry["kind"] == "source" or entry["name"] in own:
                sources += [cell for row in self.store.table(entry["name"])["rows"]
                            for cell in row
                            if isinstance(cell, str) and answer_guard.has_foreign(cell)]
                sources += [label["label"] for label in self.store.column_labels(entry["name"])]
                origin = entry.get("source") or {}
                sources += [origin.get(key) for key in ("path", "file", "sheet")]
        return "\n".join(str(text or "") for text in sources)

    def _english_sources(self):
        """The text an English word of the result may come from: the request, the
        documents and every text cell and label of the source tables."""
        sources = [self.request, self.context] + [part for path, text in self.sources
                                                  for part in (path, text)]
        own = self._own_tables()
        for entry in self.store.catalog():
            if entry["kind"] == "source" or entry["name"] in own:
                sources += [cell for row in self.store.table(entry["name"])["rows"]
                            for cell in row if isinstance(cell, str)]
                sources += [label["label"] for label in self.store.column_labels(entry["name"])]
        return "\n".join(str(text or "") for text in sources)

    def _fix_english(self, result):
        """Test 9 (X40, UC14): the English connectives ("however") the model wrote into the
        Hungarian texts of `result` (the tables' text cells, the plan's texts, the
        questions, the steps' titles), replaced word by word (answer_guard.replace_english);
        the words of the request and the sources stay."""
        if self.lang != "Hungarian" or answer_guard.names_language(self.request or ""):
            return
        allowed = []

        def fix(text):
            if not text or not isinstance(text, str) or " " not in text or \
                    not answer_guard.english_words(text):
                return text
            if not allowed:
                allowed.append(self._english_sources())
            return answer_guard.replace_english(text, self.lang, allowed[0])[0]
        for table in result["tables"]:
            table["rows"] = [[fix(cell) for cell in row] for row in table.get("rows") or []]
        plan = result["plan"]
        plan["summary"] = fix(plan["summary"])
        for key in ("assumptions", "not_covered"):
            plan[key] = [fix(item) for item in plan[key]]
        for question in result["questions"]:
            for key in ("question", "why", "default"):
                question[key] = fix(question.get(key))
            question["options"] = [fix(option) for option in question.get("options") or []]
        for item in result["steps"]:
            item["title"] = fix(item.get("title"))

    def _spell(self, result):
        """Test 10 (Z8, UC04 "javintézkedések", "Elerasi"): the misspelt words the model
        wrote into the texts of `result` (the tables' names, column labels and text cells,
        the plan's texts, the questions, the steps' titles) corrected as a chat answer's
        are (spelling.check_texts, ADAPTER_SPELLCHECK): one dictionary check and at most
        one short model call. The words of the request and the sources stay; any failure
        leaves the texts as they are. `result["spelling"]` says what it did."""
        if spelling.mode() == "off" or not spelling.lang_code(self.lang):
            return
        slots = []

        def add(holder, key):
            if isinstance(holder.get(key), str) and holder[key].strip():
                slots.append((holder, key))
        for table in result["tables"]:
            add(table, "name")
            for holder in [table.get("columns") or []] + list(table.get("rows") or []):
                for index, cell in enumerate(holder):
                    if isinstance(cell, str) and cell.strip():
                        slots.append((holder, index))
        plan = result["plan"]
        add(plan, "summary")
        for key in ("assumptions", "not_covered"):
            items = plan[key]
            slots += [(items, index) for index, item in enumerate(items)
                      if isinstance(item, str) and item.strip()]
        for question in result["questions"]:
            for key in ("question", "why", "default"):
                add(question, key)
        for item in result["steps"]:
            add(item, "title")
        # 40/5 (AC6, UC20 .57 "Referencia-shűrés"): the rule the model wrote for a control
        # is shown too; the engine's own (worded) controls are the box's text
        for item in result.get("controls") or []:
            if not item.get("engine") and not item.get("wording"):
                add(item, "rule")
        if not slots:
            return

        def ask(system, user):
            return self._call_once("spelling", None, system, user, None, spelling.NUM_PREDICT,
                                   sampling=dict(spelling.SAMPLING))
        try:
            out, stats = spelling.check_texts([holder[key] for holder, key in slots],
                                              self.lang, self._english_sources(), ask=ask)
        except _Stop:
            return
        if not stats:
            return
        result["model_calls"] = [dict(call) for call in self.calls]
        result["sampling"] = llm.sampling_summary(self.calls)
        for (holder, key), value in zip(slots, out):
            holder[key] = value
        result["spelling"] = {key: stats[key] for key in ("unknown", "fixed", "seconds")
                              if stats.get(key)}

    def _mark_scripts(self, result):
        """The runs of a foreign writing system the model wrote into the texts of `result`
        the user reads (answer_guard) that neither the request, the documents nor the
        source tables hold, marked in place: the tables (titles, column labels, text
        cells), the plan's summary, assumptions and gaps, the questions, the controls and
        the steps' titles, tasks and errors. A source's own text in that script stays.
        None when the result's language is not held to the Latin alphabet, else the
        answer_guard.Marker (its `count`)."""
        lang = self.lang if self.lang in answer_guard.LATIN_LANGS else ""
        if not answer_guard.checked(lang, self.request):
            return None
        mark = answer_guard.Marker(self._script_sources)
        for table in result["tables"]:
            table["name"] = mark(table.get("name"))
            table["columns"] = [mark(column) for column in table.get("columns") or []]
            table["rows"] = [[mark(cell, each=True) for cell in row]
                             for row in table.get("rows") or []]
        plan = result["plan"]
        plan["summary"] = mark(plan["summary"])
        for key in ("assumptions", "not_covered"):
            plan[key] = [mark(item) for item in plan[key]]
        for question in result["questions"]:
            for key in ("question", "why", "default"):
                question[key] = mark(question.get(key))
            question["options"] = [mark(option) for option in question.get("options") or []]
        for item in result["controls"]:
            item["rule"] = mark(item.get("rule"))
        for item in result["steps"]:
            for key in ("title", "task"):
                item[key] = mark(item.get(key))
            # 36/1: an error quotes the engine (SQLite naming the model's character): a
            # mark there hides no part of the result, so the note does not count it
            item["error"] = mark(item.get("error"), counted=False)
        if isinstance(result["error"], dict):
            result["error"] = dict(result["error"],
                                   message=mark(result["error"].get("message"), counted=False))
        return mark

    def _instruction_sources(self):
        """(file, text) of each document and each text cell of the source tables: where
        an instruction to an AI hidden in a source would be (source_instruction)."""
        for path, text in self.sources:
            yield path, text
        own = self._own_tables()
        for entry in self.store.catalog():
            if entry["kind"] != "source" or entry["name"] in own:
                continue
            origin = entry.get("source") or {}
            name = origin.get("path") or origin.get("file") or entry["name"]
            for row in self.store.table(entry["name"])["rows"]:
                for cell in row:
                    if isinstance(cell, str) and len(cell) >= 8:
                        yield name, cell

    def _mark_instructions(self, result):
        """22/4: a source holding text addressed to an AI (source_instruction) is named in
        a note among the assumptions; where the model copied that text into the result
        (a table's text cell, the plan's texts) it is replaced by the mark. The sources
        keep it verbatim. The note, or None."""
        finder = source_instruction.Finder(self._instruction_sources())
        result["source_instructions"] = list(finder.files)
        result["instructions_marked"] = 0
        if not finder:
            return None
        lang = self.lang
        for table in result["tables"]:
            table["rows"] = [[finder.mark(cell, lang)[0] for cell in row]
                             for row in table.get("rows") or []]
        plan = result["plan"]
        plan["summary"] = finder.mark(plan["summary"], lang)[0]
        for key in ("assumptions", "not_covered"):
            plan[key] = [finder.mark(item, lang)[0] for item in plan[key]]
        result["instructions_marked"] = finder.marked
        return source_instruction.task_note(lang, finder.files, finder.marked)

    def result(self, steps):
        waiting = self._waiting() and not self.stop
        tables = [] if waiting else self._output_tables(steps)
        if tables and not self._expense_audit_rebuilt and not any(
                table.get("working") for table in tables):
            tables += self._restored_tables()
        complete = (steps or self._recipe_outputs()) and \
            all(step["status"] == STEP_DONE for step in steps) and not self.stop and \
            self.plan is not None and not any(table.get("working") for table in tables)
        status = QUESTION if waiting else \
            DONE if complete else (PARTIAL if tables else FAILED)
        plan = self.plan or {}
        methods = [self.library.get(method_id) for method_id in plan.get("methods") or []] \
            if self.library else []
        result = {
            "status": status, "error": self.stop, "request": self.request, "lang": self.lang,
            # W5: the request a refinement's result answers together with its own
            "refines_request": self.origin if self.before else "",
            "params": dict(self.params), "text": "", "tables": tables,
            "text_only": self.text_only,
            "expense_audit_rebuilt": self._expense_audit_rebuilt,
            "plan_texts": self.plan_texts_cut,
            "before_trim": [dict(table, rows=[list(row) for row in table["rows"]])
                            for table in self.before_trim],
            "plan": {"summary": user_text(plan.get("summary"), self.lang),
                     "assumptions": [user_text(item, self.lang)
                                     for item in plan.get("assumptions") or []],
                     "not_covered": [user_text(item, self.lang)
                                     for item in plan.get("not_covered") or []]},
            "methods": [method.ref() for method in methods if method],
            "methods_offered": list(self.offered),
            "methods_selection": dict(self.selection) if self.selection else None,
            "method_errors": list(self.library.errors) if self.library else [],
            "recipes": [dict(record) for record in self.recipe_runs],
            "parameters": [dict(row) for row in self.parameters],
            "questions": [user_question(question, self.lang)
                          for question in self.questions + self.assumed_inputs],
            "needs": list(plan.get("needs") or []),
            "controls": [{key: control.get(key) for key in
                          ("name", "rule", "uses", "sql", "status", "rows", "sample", "error",
                           "engine", "wording", "unchecked")}
                         for control in self.controls],
            "controls_skipped": list(self.controls_skipped),
            "copies_left_out": list(self.copies),
            "fixes": [dict(record, fixes=[dict(fix) for fix in record["fixes"]])
                      for record in self.fixes],
            "extraction": self.extraction,
            "steps": [{key: step.get(key) for key in
                       ("name", "title", "task", "uses", "output", "status", "sql", "table",
                        "rows", "attempts", "respelt", "percent", "guarded", "regenerated",
                        "restored", "overlooked", "piped", "points", "repeated", "error")}
                      | {key: step[key] for key in ("settled_categories", "settled_amount_at")
                         if key in step} for step in steps],
            "trace": self.store.trace(),
            "sources": self._source_list(),
            "model_calls": [dict(call) for call in self.calls],
            "sampling": llm.sampling_summary(self.calls),
            "seconds": round(self.clock() - self.started, 3),
        }
        self._fix_english(result)
        self._spell(result)
        mark = self._mark_scripts(result)
        note = [answer_guard.foreign_note(self.lang, mark.count)] if mark and mark.count else []
        instruction = self._mark_instructions(result)
        note += [instruction] if instruction else []
        # 38/2: the text that sums the matrix up counts from its rows, as its lists do
        tally = compliance_guard.tally_note(self.lang, *self._tally) \
            if self._tally and tables and not waiting else ""
        note += [tally] if tally else []
        # 52/3 (AJ3): how many rows have no key, for every output grouped by it
        if tables and not waiting:
            lang = spelling.lang_code(self.lang) or "en"
            note += list(dict.fromkeys(group_checks.note(group, lang)
                                       for group in self._groups))
        # AJ9: a short name the result keeps apart from a full one may be the same company
        if tables and not waiting:
            note += company_names.maybe_notes(self.lang, self._name_variants(steps))
        result["plan"]["assumptions"] += note
        result["foreign_marked"] = mark.count if mark else 0
        delivery_failures = delivered_checks.apply(result, self.sources, store=self.store)
        if delivery_failures:
            self.controls.extend(delivery_failures)
            self.stop = result["error"]
        text = self._text(steps, note)
        result["text"] = mark(text, counted=False) if mark else text
        return result


def run(request, store, description, texts=(), **kwargs):
    """Plans and computes `request` over the tables of `store`; see Task."""
    return Task(request, store, description, texts, **kwargs).run()
