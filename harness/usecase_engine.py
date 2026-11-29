"""The office agent on the use case test set (A4, A5): the G1 and G2 measurements.

    python usecase_eval.py engine --set v2 --uc UC07 UC09 UC10 --out <folder>
                                  [--runs 10] [--ollama-url URL] [--model NAME]
                                  [--num-ctx N] [--think off] [--think-budget N]
                                  [--methods on|off] [--rules on|off]

Each case's work pack is built the way the adapter builds it (usecase_pack.py),
the planner and the table analyst (adapter/office_agent.py) run on it with the
case's test prompt, and the result description is scored against the etalon
(usecase_score.py). No box: only a model server is needed, e.g. the box's GPU
broker or Ollama through an SSH tunnel. Use the context size the box runs
with, or a shared model server reloads the model.

The model is not deterministic, so a case runs `--runs` times (10: the gate
needs 6); the summary gives the median and the worst run. The gate holds for
a case when at least 95% of the figures of its etalon tables (the number
cells) match in the majority of its runs: G1 without the method library and
the rule extraction (A4), G2 with them (A5; measured without the library as
well, to see what it adds). The other cells (labels, names) are wording: their
share is reported, the gate does not use it (plan 5.2). Each run is given the
kind of its outcome (KINDS), so that a change shows which failure it removed.
A question of the planner does not stop a measured run: it goes on with the
planner's default answer (ask="assume") and the result lists the question as
open.

The result descriptions quote the confidential test documents: `--out` follows
the rule of `run`.
"""
from __future__ import annotations

import os
import statistics
import sys
import time

import usecase_pack  # puts adapter/ and rag_service/ on the path
import usecase_score
import usecase_set

# poc/llm.py shares the name and comes first on the path: the agent needs the adapter's.
_llm = sys.modules.get("llm")
if _llm is not None and os.path.dirname(os.path.abspath(_llm.__file__)) != usecase_pack.ADAPTER:
    raise ImportError("poc/llm.py is already loaded: run the agent in a process of its own")
sys.path.insert(0, usecase_pack.ADAPTER)
try:
    import llm  # noqa: E402
    import office_agent  # noqa: E402
    import office_methods  # noqa: E402
    import task_report  # noqa: E402
finally:
    sys.path.remove(usecase_pack.ADAPTER)
import workpack  # noqa: E402

GATE_CELLS = 0.95

# The outcome of a run, the first that applies.
KINDS = (
    ("error", "the work pack or the agent could not start"),
    ("ok", "the figures match (gate), even if a step on the side failed"),
    ("model", "the model server failed, or the planner gave no usable plan"),
    ("limit", "the limit of model calls or of time was reached"),
    ("stop", "the agent stopped with a question or a message (an input missing, a control "
             "still failing after its corrections)"),
    ("sql", "a step failed: its query was refused to the last attempt"),
    ("done", "every step ran; the case has no etalon tables"),
    ("silent", "every step ran, but the figures are wrong or missing, with no warning"),
)
MODEL_STOPS = ("model_error", "plan_invalid", "model_off")
LIMIT_STOPS = ("model_call_limit", "time_limit")


def configure_model(url=None, model=None, num_ctx=None, think=None, temperature=None,
                    think_budget=None):
    """Points adapter/llm.py at a model server; unset values keep the
    ADAPTER_* environment's. `think_budget` is the agent's token budget for the
    model's reasoning, on top of each call's answer budget."""
    if url:
        llm.OLLAMA_URL = url.rstrip("/")
    if model:
        llm.GEN_MODEL = model
    if num_ctx is not None:
        llm.NUM_CTX = int(num_ctx)
    if think is not None:
        llm.THINK = think.lower()
    if temperature is not None:
        llm.TEMPERATURE = float(temperature)
    if think_budget is not None:
        office_agent.THINK_NUM_PREDICT = int(think_budget)
    if llm.GENERATE == "off":
        llm.GENERATE = "on"
    return {"url": llm.OLLAMA_URL, "model": llm.GEN_MODEL, "num_ctx": llm.NUM_CTX,
            "think": llm.THINK, "think_budget": office_agent.THINK_NUM_PREDICT,
            "temperature": llm.TEMPERATURE}


def library(methods):
    """The method library of a measurement: True the shipped one, "trial" with the
    methods on trial as well, False none."""
    if methods == "trial":
        return office_methods.load(trial=True)
    return None if methods else False


def run_case(case, model=None, limits=None, extract=None, methods=True, rules=True,
             ask=None, recipes=True, report=False) -> dict:
    """One run of the agent on one case: {case, ok, status, error,
    pack_seconds, seconds, result}. `methods` (see library), `rules` and
    `recipes` switch the method library, the rule extraction and the methods'
    tested SQL recipes; `ask` is the agent's (default "assume": a question does
    not stop a measured run). With `report` the run's report description is
    written as well (A7: one editor call, its numbers checked against the
    result and the pack): {report, report_seconds}."""
    record = {"case": case.case_id, "prompt": case.prompt, "ok": False, "status": None,
              "error": None, "pack_seconds": None, "seconds": None, "result": None}
    started = time.monotonic()
    try:
        pack, store = usecase_pack.build_pack(case, extract=extract)
    except workpack.WorkPackError as e:
        record["error"] = "work pack: %s" % e
        return record
    finally:
        record["pack_seconds"] = round(time.monotonic() - started, 3)
    try:
        description, texts = office_agent.pack_inputs(pack, store)
        result = office_agent.run(case.prompt, store, description, texts, model=model,
                                  limits=limits, methods=library(methods),
                                  rules=rules, ask=ask or office_agent.ASK_ASSUME,
                                  recipes=recipes)
        record["seconds"] = round(time.monotonic() - started, 3)
        if report:
            begun = time.monotonic()
            try:
                record["report"] = task_report.describe(
                    result, model or office_agent.LlmModel(), store=store, texts=texts)
            except Exception as e:  # noqa: BLE001 -- the run is measured without its report
                record["report_error"] = "%s: %s" % (type(e).__name__, e)
            record["report_seconds"] = round(time.monotonic() - begun, 3)
    except office_agent.AgentError as e:
        record["error"] = "%s: %s" % (e.code, e)
        record["seconds"] = round(time.monotonic() - started, 3)
        return record
    finally:
        store.close()
    record["result"] = result
    record["status"] = result["status"]
    record["ok"] = result["status"] != office_agent.FAILED
    record["error"] = (result.get("error") or {}).get("message")
    return record


def refused(record: dict) -> bool:
    """The agent gave no figures: it stopped with a question, or failed."""
    return record.get("status") in (office_agent.QUESTION, office_agent.FAILED) or \
        record.get("result") is None


def run_kind(record: dict, share) -> str:
    """The outcome of a run (KINDS); `share` is its number cell share."""
    result = record.get("result")
    if not isinstance(result, dict):
        return "error"
    if share is not None and share >= GATE_CELLS:
        return "ok"
    stop = (result.get("error") or {}).get("code")
    if stop in MODEL_STOPS:
        return "model"
    if stop in LIMIT_STOPS:
        return "limit"
    if stop or result.get("status") == office_agent.QUESTION:
        return "stop"
    if any(step.get("status") == office_agent.STEP_FAILED for step in result.get("steps") or []):
        return "sql"
    if share is None:
        return "done"
    return "ok" if share >= GATE_CELLS else "silent"


def score_run(case, record: dict, run: int, probe: str = None) -> dict:
    result = record.get("result") or {}
    score = usecase_score.score_case(usecase_score.result_from(result or ""),
                                     usecase_set.etalon_sheets(case.tables_path, case.renames),
                                     case.checks)
    calls = result.get("model_calls") or []
    timed = [call["seconds"] for call in calls if call.get("seconds") is not None]
    extraction = result.get("extraction") or {}
    score.update(case=case.case_id, name=case.name, run=run, ok=record.get("ok"),
                 status=record.get("status"), error=record.get("error"),
                 seconds=record.get("seconds"), model_calls=len(calls),
                 model_seconds=round(sum(timed), 3),
                 methods=[method["id"] for method in result.get("methods") or []],
                 recipes=["%s %s" % (recipe.get("method"), recipe.get("status"))
                          for recipe in result.get("recipes") or []],
                 questions=len(result.get("questions") or []),
                 rules_kept=len(extraction.get("items") or []),
                 rules_rejected=len(extraction.get("rejected") or []),
                 steps={status: sum(1 for step in result.get("steps") or []
                                    if step.get("status") == status)
                        for status in ("done", "failed", "skipped")},
                 controls={status: sum(1 for control in result.get("controls") or []
                                       if control.get("status") == status)
                           for status in ("passed", "failed", "error", "skipped")},
                 fix_rounds=len(result.get("fixes") or []))
    score["kind"] = run_kind(record, number_share(score))
    score["report"] = report_check(record)
    if probe:
        score["probe"] = probe
    if probe == "missing":
        score["refused"] = refused(record)
    return score


def report_check(record: dict):
    """The number check of a run's report (A7), None without one: the editor's
    outcome, the numbers of its first reply and of its last (before the sentences
    holding an ungrounded number were removed) with how many of them the result or
    the pack holds, and the removed sentences."""
    report = record.get("report")
    if not isinstance(report, dict):
        return {"editor": "error", "error": record["report_error"]} \
            if record.get("report_error") else None
    check = report.get("number_check") or {}
    first = check.get("first") or {}
    return {"editor": (report.get("editor") or {}).get("status"),
            "first_numbers": first.get("numbers"), "first_grounded": first.get("grounded"),
            "numbers": check.get("numbers"), "grounded": check.get("grounded"),
            "removed": len(check.get("removed") or []),
            "seconds": record.get("report_seconds")}


def number_share(score: dict):
    """The share of the etalon's figures the run got right; None without etalon tables."""
    tables = score["tables"]
    total = tables.get("number_cells") or 0
    return tables["number_cells_ok"] / float(total) if total else None


def wording_share(score: dict):
    tables = score["tables"]
    total = tables["cells"] - (tables.get("number_cells") or 0)
    return (tables["cells_ok"] - (tables.get("number_cells_ok") or 0)) / float(total) \
        if total else None


def kind_counts(kinds) -> dict:
    return {kind: sum(1 for k in kinds if k == kind) for kind, _ in KINDS
            if kind in kinds}


def case_summary(scores: list) -> dict:
    """The runs of one case: median and worst number cell share, and the gate.
    On the missing-column probe a run passes when it gives no figures (refused)."""
    shares = [number_share(score) for score in scores]
    known = [share for share in shares if share is not None]
    wording = [share for share in map(wording_share, scores) if share is not None]
    calls = [score["model_calls"] for score in scores]
    model_seconds = sum(score["model_seconds"] for score in scores)
    probe = scores[0].get("probe")
    if probe == "missing":
        passed = sum(1 for score in scores if score.get("refused"))
        gate = passed * 2 > len(scores)
    else:
        passed = sum(1 for share in known if share >= GATE_CELLS)
        gate = bool(known) and passed * 2 > len(scores)
    tables = scores[0]["tables"]
    kinds = [score.get("kind") or "error" for score in scores]
    return {
        "case": scores[0]["case"], "name": scores[0].get("name"), "runs": len(scores),
        "probe": probe,
        "cells": tables.get("number_cells") or 0,
        "wording_cells": tables["cells"] - (tables.get("number_cells") or 0),
        "shares": shares,
        "median": statistics.median(known) if known else None,
        "worst": min(known) if known else None,
        "wording_median": statistics.median(wording) if wording else None,
        "passed": passed, "gate": gate,
        "kinds": kinds, "kind_counts": kind_counts(kinds),
        "model_calls": calls,
        "seconds_per_call": round(model_seconds / sum(calls), 1) if sum(calls) else None,
        "seconds": [score.get("seconds") for score in scores],
        "statuses": [score.get("status") or "error" for score in scores],
        "methods": [score.get("methods") or [] for score in scores],
        "recipes": [score.get("recipes") or [] for score in scores],
        "fix_rounds": [score.get("fix_rounds") or 0 for score in scores],
        "reports": [score.get("report") for score in scores],
    }


def _grounded(report, prefix="") -> str:
    numbers = report.get(prefix + "numbers")
    if numbers is None:
        return "-"
    return "%s/%d" % (report.get(prefix + "grounded"), numbers)


def report_markdown(cases: list) -> list:
    """The lines of the report table (A7), none when no run wrote a report."""
    if not any(report for case in cases for report in case.get("reports") or []):
        return []
    lines = ["", "| Case | Editor | Grounded numbers, first reply | After the correction "
                 "| Sentences removed | Report seconds |",
             "| --- | --- | --- | --- | --- | --- |"]
    for case in cases:
        reports = [report or {} for report in case.get("reports") or []]
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            case["case"], ", ".join(report.get("editor") or "-" for report in reports),
            ", ".join(_grounded(report, "first_") for report in reports),
            ", ".join(_grounded(report) for report in reports),
            ", ".join("-" if report.get("removed") is None else str(report["removed"])
                      for report in reports),
            ", ".join("-" if report.get("seconds") is None else "%.0f" % report["seconds"]
                      for report in reports)))
    lines += ["", "Report: the editor (written, failed, error), then per run the numbers of "
                  "its text found in the result or the pack out of all its numbers, in its "
                  "first reply and after its one correction; a sentence still holding an "
                  "ungrounded number is removed from the report."]
    return lines


def _percent(share) -> str:
    return "-" if share is None else "%.1f%%" % (100.0 * share)


def _counts(counts: dict) -> str:
    return ", ".join("%s %d" % (kind, n) for kind, n in counts.items()) or "-"


def summary_markdown(cases: list, model: dict = None, setup: dict = None) -> str:
    """The table of the cases; `setup` is {methods, rules, probe} of the measurement."""
    lines = []
    if model:
        think = model.get("think") or "default"
        if think in ("on", "true", "1") and model.get("think_budget"):
            think += ", thinking budget %s" % model["think_budget"]
        lines += ["Model: %s at %s (num_ctx %s, think %s, temperature %s)" % (
            model.get("model"), model.get("url"), model.get("num_ctx") or "default",
            think, model.get("temperature")), ""]
    if setup:
        methods = setup.get("methods")
        lines += ["Method library: %s; rule extraction: %s; recipes: %s; probe: %s%s" % (
            methods if isinstance(methods, str) else "on" if methods else "off",
            "on" if setup.get("rules") else "off",
            "on" if setup.get("recipes") else "off",
            setup.get("probe") or "original",
            "; report: on" if setup.get("report") else ""), ""]
    lines += ["| Case | Figures | Runs (figures right) | Median | Worst | Gate | Kinds "
              "| Wording | Methods | Recipes | Fix rounds | Model calls | s / call | Seconds |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- "
              "| --- |"]
    for case in cases:
        lines.append("| %s | %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |"
                     % (
            case["case"], case["cells"], ", ".join(_percent(share) for share in case["shares"]),
            _percent(case["median"]), _percent(case["worst"]),
            "yes (%d/%d)" % (case["passed"], case["runs"]) if case["gate"] else
            "no (%d/%d)" % (case["passed"], case["runs"]),
            _counts(case.get("kind_counts") or {}),
            "%s of %d" % (_percent(case.get("wording_median")), case.get("wording_cells") or 0),
            "; ".join(",".join(run) or "-" for run in case.get("methods") or []) or "-",
            "; ".join(",".join(run) or "-" for run in case.get("recipes") or []) or "-",
            ", ".join(str(n) for n in case.get("fix_rounds") or []) or "-",
            ", ".join(str(n) for n in case["model_calls"]),
            "-" if case["seconds_per_call"] is None else "%.1f" % case["seconds_per_call"],
            ", ".join("-" if s is None else "%.0f" % s for s in case["seconds"])))
    lines += ["", "All runs: %s." % _counts(kind_counts(
                  [kind for case in cases for kind in case.get("kinds") or []])),
              "", "Figures: the number cells of the etalon tables, matched by value (HUF +-1, "
              "percent +-0.1 points). Gate: at least %d%% of them in the majority of the runs "
              "(G1 without the method library and the rule extraction, G2 with them); on the "
              "missing-column probe, the majority of the runs gives no figures (status "
              "question or failed). Wording: the median share of the other cells (labels, "
              "names), for information." % round(GATE_CELLS * 100),
              "Kinds: %s." % "; ".join("%s: %s" % kind for kind in KINDS),
              "Methods: the methods each run's plan followed.",
              "Recipes: each run's tested SQL recipes and their outcome (done, not_fitting, "
              "invalid, missing, failed).",
              "Fix rounds: the reviewer's corrections after a failed control, per run.",
              "s / call: model time per call, the extractor, the planner, the analyst, the "
              "controller and the reviewer together."]
    lines += report_markdown(cases)
    return "\n".join(lines) + "\n"
