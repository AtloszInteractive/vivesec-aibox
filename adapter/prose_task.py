"""A task whose output is a text written from the documents, with nothing to calculate (R-M16).

The task path is built on the engine: the planner plans SQL steps, the editor words the
report around their tables, the deck (deck_outline) and the sample are filled from that
report. A request for a presentation or a text document from a product sheet, a policy or
notes needs no calculation: the planner had no step to plan (an empty plan was refused,
"the task produced no result") or listed the presentation as "not covered" (a "done" task
without output). Here such a task is written from the documents' text instead:

    wants(query, sample)     "pptx" or "docx" when the task asks for a presentation (its
                             words, or a pptx/potx sample) or a text document (its words,
                             a letter's too), else None
    letter(query)            X47: whether it asks for a letter and names no table it
                             should be (a list it goes with, "...-listahoz", is none):
                             its text is a running letter, its rows (if any) go to the
                             writer
    applies(result)          whether the engine computed nothing for it: no step, or every
                             step done without a row while the planner left the request's
                             text out (a letter: always, 34/3 even after a failed step);
                             never after a model/limit stop
    letter_steps(result)     34/3: the steps not done that are the letter itself
    finish(result, model, texts, ...)
                             the report written from the texts (task_report.describe_prose,
                             numbers only from the sources); `result` becomes done (`prose`
                             true; a letter partial while a step other than the letter is
                             not done). A letter without a usable reply is asked once more
                             without the tables, then worded by the code as a template
                             signed by `sender` (stop `letter_template`, partial). Otherwise
                             without texts or a usable reply: `result` fails with the stop
                             `no_text` and the report says why: never "done" without an
                             output. 36/3: a letter's findings (letter_findings) are its
                             material and its control; one it leaves out makes it partial
                             unless the code could add it.
    keep_sections(report, previous, message)
                             W5: a refinement's text gets back the parts of the text it
                             refines that its message did not name and it lost.

The deck of a presentation then follows the request's or the outline file's slides as for
any task (deck_outline.plan), else the report's own deck. Pure stdlib.
"""
import re
import unicodedata

import deck_outline
import office_agent
import task_checks
import task_report

PROSE_FAILED = "failed"
NO_TEXT = "no_text"
# A stop the text cannot make up for: the model is gone, a limit is reached.
_HARD_STOPS = ("model_error", "model_timeout", "model_context", "cancelled", "model_call_limit",
               "time_limit")
_DOC_WORD = re.compile(
    r"\b(?:word\b|docx\b|dotx\b|dokument|document|osszefoglal|summary|zusammenfass|"
    r"resume\b|sammendrag|level\b|levelet|letter\b|brief\b|memo\b|jegyzokonyv|minutes\b|"
    r"protokoll|referat|leiras|description|beschreibung|beskrivelse|ismerteto)")
# X47: a letter (a cover letter "in our company's name"): a running text, never a table.
# Hungarian compounds end in "level"/"levelet"; a bare English "level" is no letter.
# 34/3: "levélvázlat"/"levéltervezet", and a kind written apart ("utánkövető levél").
_LETTER_WORD = re.compile(
    r"\b(?:letter|levelet)\b|\blevel-?(?:vazlat|tervezet)|"
    r"(?:kisero|valasz|panasz|felszolito|ertesito|tajekoztato|meghivo|koszono|motivacios|"
    r"ajanlo|szandek|fedo|utankoveto|emlekezteto)[\s-]?level|\bertesito(?:t|k|ket)?\b|"
    r"\b(?:anschreiben|begleitschreiben|begleitbrief|antwortschreiben|"
    r"(?:folge|følge|svar|ansognings|ansøgnings)?brev(?:et)?)\b|"
    # AK22: the German "Brief"; a bare English "brief" ("a brief overview") is no letter
    r"\b(?:einen?|einem|den|dem|der|als|kurzen|formellen|neuen)\s+brief(?:entwurf)?\b|"
    r"\bbrief(?:entwurf|vorlage)\b|\bbrief\s+an\b|"
    r"\b(?:antwort|mahn|kunden|info|dankes|beschwerde|erinnerungs|einladungs|kundigungs|"
    r"geschafts)brief\b|\b(?:ein|einem)\s+schreiben\s+an\b")
# A request that names a table wants one, even about a letter.
_TABLE_WORD = re.compile(
    r"tablazat|\btable|tabelle|\btabel|matrix|\bxlsx\b|excel|kimutatas|\blist")
# 32/4 (X47): unless the letter goes with that table: "a cover letter to the week's
# defect group list" ("...-listahoz", "for the list", "zur Liste", "til listen").
# "Turn the letter into a table", "a letter with a table" still name one.
_ACCOMPANIED = re.compile(r"(?:hoz|hez)$")
_ACCOMPANY_BEFORE = re.compile(
    r"\b(?:for|accompanying|zur|zum|fur|til|ledsager)(?:\s+[\w.-]+){0,3}\s*$")


def _fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def _names_table(folded):
    """Whether a table word of the request asks for a table, not for the letter that goes
    with one."""
    for match in _TABLE_WORD.finditer(folded):
        end = match.end()
        while end < len(folded) and folded[end].isalnum():
            end += 1
        if _ACCOMPANIED.search(folded[match.start():end]) or \
                _ACCOMPANY_BEFORE.search(folded[:match.start()]):
            continue
        return True
    return False


def letter(query):
    """X47: whether the request asks for a letter (a cover letter, a reply, a notice) and
    names no table it should be (a table it goes with is no reason)."""
    folded = _fold(query)
    return bool(_LETTER_WORD.search(folded)) and not _names_table(folded)


def wants(query, sample=None):
    """"pptx" for a presentation (its words, or a pptx/potx sample), "docx" for a text
    document (its words, a letter's too; a Word sample is the sample filler's), else
    None."""
    if deck_outline.wants(query, sample):
        return "pptx"
    return "docx" if _DOC_WORD.search(_fold(query)) or letter(query) else None


def applies(result):
    """Whether a finished engine run left nothing for the text: no step was planned, or
    every step is done without a row and the planner listed a part of the request as not
    covered (the presentation, the document). X47: a letter is a text even when the steps
    gave rows (its points in a table: number, kind, text): the rows go to the writer.
    34/3 (.52 CP-5): a letter is written even after a failed or skipped step (the planner
    planned the letter itself as a step and its query failed): the text is what the
    request asks for, the steps are only its material. A question, a failed or skipped
    step of another text, another task's row or a hard stop keep the engine's result."""
    if not result or result.get("status") == office_agent.QUESTION:
        return False
    stop = result.get("error") or {}
    if isinstance(stop, dict) and stop.get("code") in _HARD_STOPS:
        return False
    if letter(result.get("request")):
        return True
    steps = result.get("steps") or []
    if any(step.get("status") != office_agent.STEP_DONE for step in steps):
        return False
    if any(table.get("rows") for table in result.get("tables") or []):
        return False
    return not steps or bool((result.get("plan") or {}).get("not_covered"))


def letter_steps(result):
    """34/3: the names of the steps not done that are the letter itself (their title names
    a letter): the written letter stands for them."""
    return [str(step.get("name") or "") for step in result.get("steps") or []
            if step.get("status") != office_agent.STEP_DONE and
            _LETTER_WORD.search(_fold(step.get("title")))]


def finish(result, model, texts, store=None, background="", context=None, previous=None,
           sender=None):
    """The report of a task written from its documents' text; updates `result` (done and
    `prose`, or failed with the stop `no_text`). A refinement (W5) passes its `context`
    (task_context.build: the result it refines and the rule to keep it) and the report
    it refines (`previous`): a part of that written text its message does not name and
    the new one lost is taken over (keep_sections). 34/3: a letter written though the
    step that was the letter failed is done; one written while another step is not done
    is partial (that step is listed as not computed). A letter the model did not write
    is asked once more, simpler (without the computed tables); still none, the code
    words a template letter (task_report.letter_template, signed by `sender`: {"name",
    "role", "company"}) with the tables, the result partial with the stop
    `letter_template` saying why. 36/3 (Z4): a letter is written from the task's
    findings (task_report.letter_findings_of, before the writer); one it leaves out is
    asked for again, then added by the code or the result is partial with a failed
    control (letter_findings, ADAPTER_LETTER_FINDINGS)."""
    texts = [(path, text) for path, text in texts or () if str(text or "").strip()]
    written = dict(result, status=office_agent.DONE, error=None)
    is_letter = letter(result.get("request"))
    stands_for = letter_steps(result) if is_letter else []
    findings, findings_error = task_report.letter_findings_of(
        written, model, texts, context, store=store) if is_letter else (None, None)
    report = task_report.describe_prose(written, model, store=store, texts=texts,
                                        background=background, context=context,
                                        letter=is_letter, stands_for=stands_for,
                                        findings=findings, findings_error=findings_error) \
        if texts else None
    if report is None and is_letter and texts and any(
            table.get("rows") for table in result.get("tables") or []):
        report = task_report.describe_prose(dict(written, tables=[]), model, store=store,
                                            texts=texts, background=background,
                                            context=context, letter=True,
                                            stands_for=stands_for, findings=findings,
                                            findings_error=findings_error)
    if report is not None:
        keep_sections(report, previous, result.get("request"))
        # 36/3 (Z4): a letter leaving out a finding of the task is partial
        status = office_agent.PARTIAL if report.get("status") != office_agent.DONE or \
            report["not_computed"] or (report.get("findings") or {}).get("missing") \
            else office_agent.DONE
        if status != office_agent.DONE:
            report.update(status=status, status_line=task_report.phrase(
                "status_" + status, report["lang"]))
        result.update(status=status, error=None, prose=True,
                      text=report["summary"] or report["title"])
        return report
    if is_letter and (texts or any(table.get("rows") for table in result.get("tables") or [])):
        report = task_report.letter_template(result, stands_for=stands_for, sender=sender,
                                             findings=findings, texts=texts)
        result.update(status=office_agent.PARTIAL, prose=True, text=report["title"], error={
            "code": "letter_template", "message": "the language model gave no usable letter "
                                                  "text: a template letter is given"})
        return report
    result.update(status=office_agent.FAILED, prose=PROSE_FAILED, error={
        "code": NO_TEXT, "message": "the requested text could not be written from the "
                                    "selected files (%d with text)" % len(texts)})
    return task_report.describe(result, None, store=None, texts=())


def keep_sections(report, previous, message):
    """W5: the parts of the written result a refinement refines (`previous`, a prose
    report) that the refined text lost, though `message` does not name them, are taken
    over unchanged at their place, each with a note among the assumptions. Returns their
    headings."""
    if not isinstance(previous, dict) or not previous.get("prose"):
        return []
    before = [section for section in previous.get("sections") or []
              if isinstance(section, dict)]
    lost = task_checks.lost_sections(message, before, report["sections"])
    lang = report.get("lang") or "en"
    for index in lost:
        section = before[index]
        report["sections"].insert(min(index, len(report["sections"])), {
            "heading": str(section.get("heading") or ""), "text": str(section.get("text") or ""),
            "tables": [], "restored": True})
        report["assumptions"].append(task_report.phrase(
            "refine_restored_section", lang, heading=str(section.get("heading") or "")))
    return [str(before[index].get("heading") or "") for index in lost]
