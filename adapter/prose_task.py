"""A task whose output is a text written from the documents, with nothing to calculate (R-M16).

The task path is built on the engine: the planner plans SQL steps, the editor words the
report around their tables, the deck (deck_outline) and the sample are filled from that
report. A request for a presentation or a text document from a product sheet, a policy or
notes needs no calculation: the planner had no step to plan (an empty plan was refused,
"the task produced no result") or listed the presentation as "not covered" (a "done" task
without output). Here such a task is written from the documents' text instead:

    wants(query, sample)     "pptx" or "docx" when the task asks for a presentation (its
                             words, or a pptx/potx sample) or a text document (its words),
                             else None
    applies(result)          whether the engine computed nothing for it: no step, or every
                             step done without a row while the planner left the request's
                             text out; never after a failed step or a model/limit stop
    finish(result, model, texts, ...)
                             the report written from the texts (task_report.describe_prose,
                             numbers only from the sources); `result` becomes done (`prose`
                             true). Without texts or a usable reply: `result` fails with
                             the stop `no_text` and the report says why: never "done"
                             without an output.

The deck of a presentation then follows the request's or the outline file's slides as for
any task (deck_outline.plan), else the report's own deck. Pure stdlib.
"""
import re
import unicodedata

import deck_outline
import office_agent
import task_report

PROSE_FAILED = "failed"
NO_TEXT = "no_text"
# A stop the text cannot make up for: the model is gone, a limit is reached.
_HARD_STOPS = ("model_error", "cancelled", "model_call_limit", "time_limit")
_DOC_WORD = re.compile(
    r"\b(?:word\b|docx\b|dotx\b|dokument|document|osszefoglal|summary|zusammenfass|"
    r"resume\b|sammendrag|level\b|levelet|letter\b|brief\b|memo\b|jegyzokonyv|minutes\b|"
    r"protokoll|referat|leiras|description|beschreibung|beskrivelse|ismerteto)")


def _fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def wants(query, sample=None):
    """"pptx" for a presentation (its words, or a pptx/potx sample), "docx" for a text
    document (its words; a Word sample is the sample filler's), else None."""
    if deck_outline.wants(query, sample):
        return "pptx"
    return "docx" if _DOC_WORD.search(_fold(query)) else None


def applies(result):
    """Whether a finished engine run left nothing for the text: no step was planned, or
    every step is done without a row and the planner listed a part of the request as not
    covered (the presentation, the document). A question, a failed or skipped step, a row
    of any table or a hard stop keep the engine's result."""
    if not result or result.get("status") == office_agent.QUESTION:
        return False
    stop = result.get("error") or {}
    if isinstance(stop, dict) and stop.get("code") in _HARD_STOPS:
        return False
    steps = result.get("steps") or []
    if any(step.get("status") != office_agent.STEP_DONE for step in steps):
        return False
    if any(table.get("rows") for table in result.get("tables") or []):
        return False
    return not steps or bool((result.get("plan") or {}).get("not_covered"))


def finish(result, model, texts, store=None, background=""):
    """The report of a task written from its documents' text; updates `result` (done and
    `prose`, or failed with the stop `no_text`)."""
    texts = [(path, text) for path, text in texts or () if str(text or "").strip()]
    written = dict(result, status=office_agent.DONE, error=None)
    report = task_report.describe_prose(written, model, store=store, texts=texts,
                                        background=background) if texts else None
    if report is not None:
        result.update(status=office_agent.DONE, error=None, prose=True,
                      text=report["summary"] or report["title"])
        return report
    result.update(status=office_agent.FAILED, prose=PROSE_FAILED, error={
        "code": NO_TEXT, "message": "the requested text could not be written from the "
                                    "selected files (%d with text)" % len(texts)})
    return task_report.describe(result, None, store=None, texts=())
