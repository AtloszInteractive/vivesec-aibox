"""Use case evaluation: run the agent use case test set on a box and score it.

    python usecase_eval.py list   --set v2
    python usecase_eval.py score  --set v2 --uc UC07 --result result.json
    python usecase_eval.py run    --set v2 --out <folder> --user <user> --room <room>
                                  [--uc UC07 UC09] [--token-command "<prints a token>"]
    python usecase_eval.py report --out <folder>
    python usecase_eval.py pack   --set v2 [--uc UC07] [--out <folder>] [--describe]
    python usecase_eval.py engine --set v2 --uc UC07 UC09 UC10 --out <folder> [--runs 10]
                                  [--ollama-url URL] [--model NAME] [--num-ctx N] [--think off]
                                  [--think-budget N] [--methods on|off] [--rules on|off]
                                  [--recipes on|off] [--report on|off]
    python usecase_eval.py engine-report --out <folder> [--spec <variant spec>]
    python usecase_eval.py suggest --out <folder> --user <user> --room <room>
                                   [--sets v1 v2] [--questions <jsonl>] [--keep] [--no-upload]
    python usecase_eval.py select --out <folder> [--layout cases|market] [--csv]
                                  [--distractors] [--suggest-module <file>] [--holdout]
    python usecase_eval.py chat   --out <folder> [--layout cases|market] [--csv]
                                  [--distractors] [--saved] [--holdout | --all]
`run` takes each case the way the set's note describes: the source folder goes
to the box, the test prompt is asked, the answer is compared with the etalon
(usecase_score.py). One case at a time: its files are uploaded into a folder of
their own, the question is asked in a thread of its own, and the folder is
deleted again, so the next case starts on an empty room. Use a room made for
this and nothing else.

`--out` is required and must lie outside the repository (or under docs/, which
is ignored): the saved answers quote the confidential test documents.

`score` and `report` need no box: `score` takes one result written by
anything (the box's answer payload, a result description with tables, or a
markdown file), `report` scores the saved answers of a run again. `pack`
needs no box either: it builds each case's work pack the way the office agent
will (usecase_pack.py). `engine` runs the office agent on those packs against
a model server and scores it (usecase_engine.py); `engine-report` scores its
saved runs again. `suggest` measures the task proposal of the office agent on a
standalone box (usecase_suggest.py): the held-out cases are never part of it.
`select` measures the same file selection without a box or a model, in process
(usecase_select.py); `chat` the Office chat's retrieval the same way, before and
after R-K9 (usecase_chat.py).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

import usecase_score
import usecase_set
from usecase_box import BoxClient, BoxError, TokenCommand, language_argument

FOLDER = "usecase-eval"


def run_case(box, case, lang="hu", index_timeout=900.0, answer_timeout=1800.0,
             keep=False) -> dict:
    """One case on the box: {case, uploads, not_indexed, result, seconds, error}.
    The case's folder and thread are removed whatever happened in between."""
    remote = "%s/%s/%s" % (box.room.rstrip("/"), FOLDER, case.case_id)
    record = {"case": case.case_id, "prompt": case.prompt, "uploads": {}, "not_indexed": [],
              "result": None, "seconds": None, "error": None}
    conversation = None
    try:
        box.mkdir(remote)
        ids = {}
        for source in case.sources:
            path = "%s/%s" % (remote, os.path.basename(source))
            with open(source, "rb") as handle:
                ids[box.upload(path, handle.read())] = path
        record["uploads"] = box.wait_uploads(ids, index_timeout)
        record["not_indexed"] = sorted(path for path, upload in record["uploads"].items()
                                       if upload.get("status") != "indexed")
        conversation = box.new_conversation(case.case_id)
        record["result"], record["seconds"] = box.ask(case.prompt, lang, conversation,
                                                      answer_timeout)
    except (BoxError, OSError) as error:
        record["error"] = str(error)
    finally:
        if not keep:
            record["cleanup_error"] = _cleanup(box, conversation, remote)
    return record


def _cleanup(box, conversation, remote):
    problems = []
    try:
        if conversation:
            box.delete_conversation(conversation)
    except (BoxError, OSError) as error:
        problems.append("thread: %s" % error)
    try:
        box.delete(remote)
    except (BoxError, OSError) as error:
        problems.append("folder: %s" % error)
    return "; ".join(problems) or None


def score_record(case, record: dict) -> dict:
    answer = record.get("result") if isinstance(record.get("result"), dict) else {}
    ok = bool(answer.get("ok")) and not record.get("error")
    score = usecase_score.score_case(usecase_score.result_from(answer if ok else ""),
                                     usecase_set.etalon_sheets(case.tables_path), case.checks)
    score.update(case=case.case_id, name=case.name, ok=ok, seconds=record.get("seconds"),
                 error=record.get("error") or (None if ok else answer.get("error") or "no answer"),
                 not_indexed=len(record.get("not_indexed") or []),
                 cleanup_error=record.get("cleanup_error"))
    return score


def _share(done, total) -> str:
    return "%d/%d" % (done, total) if total else "-"


def summary_markdown(scores: list) -> str:
    lines = ["| Case | Table rows | Table cells | Checks covered | partial | missing | manual "
             "| Seconds | Note |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    total = {"rows": 0, "rows_found": 0, "cells": 0, "cells_ok": 0, "checks": 0, "covered": 0,
             "partial": 0, "missing": 0, "manual": 0}
    for score in scores:
        tables, checks = score["tables"], score["checks"]
        for key in ("rows", "rows_found", "cells", "cells_ok"):
            total[key] += tables[key]
        total["checks"] += checks["total"]
        for key in ("covered", "partial", "missing", "manual"):
            total[key] += checks[key]
        notes = [score.get("error") or ""]
        if score.get("not_indexed"):
            notes.append("%d source file(s) not indexed" % score["not_indexed"])
        if score.get("cleanup_error"):
            notes.append("cleanup failed")
        seconds = score.get("seconds")
        lines.append("| %s | %s | %s | %s | %d | %d | %d | %s | %s |" % (
            score["case"], _share(tables["rows_found"], tables["rows"]),
            _share(tables["cells_ok"], tables["cells"]),
            _share(checks["covered"], checks["total"]), checks["partial"], checks["missing"],
            checks["manual"], "-" if seconds is None else "%.0f" % seconds,
            "; ".join(note for note in notes if note)))
    lines.append("| **Total** | %s | %s | %s | %d | %d | %d | | |" % (
        _share(total["rows_found"], total["rows"]), _share(total["cells_ok"], total["cells"]),
        _share(total["covered"], total["checks"]), total["partial"], total["missing"],
        total["manual"]))
    lines += ["", "Table rows and cells: etalon rows found in the result, and their cells that "
              "match by value (HUF +-1, percent +-0.1 points).",
              "Checks covered: every identifier and figure of the expected finding occurs in the "
              "result. This is an upper bound: it does not show the finding was stated correctly."]
    return "\n".join(lines) + "\n"


def _write(path: str, value) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        if isinstance(value, str):
            handle.write(value)
        else:
            json.dump(value, handle, ensure_ascii=False, indent=2)


def _write_summary(out: str, scores: list) -> None:
    scores = sorted(scores, key=lambda score: score["case"])
    _write(os.path.join(out, "summary.json"), scores)
    _write(os.path.join(out, "summary.md"), summary_markdown(scores))
    sys.stdout.write(summary_markdown(scores))


def _cases(args) -> list:
    cases = usecase_set.load_set(args.set, args.base)
    wanted = {uc.upper() for uc in (getattr(args, "uc", None) or [])}
    unknown = wanted - {case.uc for case in cases}
    if unknown:
        raise SystemExit("not in set %s: %s" % (args.set, ", ".join(sorted(unknown))))
    return [case for case in cases if not wanted or case.uc in wanted]


def _tuning_cases(args) -> list:
    """The cases of a model run: the held-out ones only with --holdout, and then
    only those."""
    cases = _cases(args)
    held = usecase_set.holdout()
    if getattr(args, "holdout", False):
        cases = [case for case in cases if case.case_id in held]
        if not cases:
            raise SystemExit("--holdout: none of these cases is held out")
        return cases
    kept = [case for case in cases if case.case_id not in held]
    if len(kept) < len(cases):
        names = sorted(case.case_id for case in cases if case.case_id in held)
        if getattr(args, "uc", None):
            raise SystemExit("held out (usecase_holdout.json), measured with --holdout "
                             "only: %s" % ", ".join(names))
        sys.stderr.write("[usecase] left out, held out: %s\n" % ", ".join(names))
    return kept


def _inside(path: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(parent)]) == \
            os.path.normcase(parent)
    except ValueError:      # another drive
        return False


def _out_dir(path: str) -> str:
    out = os.path.abspath(path)
    repo = os.path.dirname(usecase_set.HERE)
    if _inside(out, repo) and not _inside(out, os.path.join(repo, "docs")):
        raise SystemExit("--out must lie outside the repository or under docs/: the answers "
                         "quote the confidential test documents")
    os.makedirs(out, exist_ok=True)
    return out


def cmd_list(args) -> int:
    for case in _cases(args):
        print("%s  %d files  %d checks  %s  %s" % (
            case.case_id, len(case.sources), len(case.checks),
            "tables" if case.tables_path else "      ", case.name))
    return 0


def cmd_score(args) -> int:
    case = _cases(args)[0]
    with open(args.result, encoding="utf-8") as handle:
        text = handle.read()
    try:
        payload = json.loads(text)
    except ValueError:
        payload = text
    result = usecase_score.result_from(payload)
    score = usecase_score.score_case(result, usecase_set.etalon_sheets(case.tables_path),
                                     case.checks)
    json.dump(score, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


def cmd_run(args) -> int:
    out = _out_dir(args.out)
    room = args.room if args.room.startswith("/") else "/storage/drives/" + args.room
    box = BoxClient(args.base_url, args.user, room,
                    TokenCommand(args.token_command) if args.token_command else None)
    scores = []
    for case in _tuning_cases(args):
        sys.stderr.write("[usecase] %s: %d files ...\n" % (case.case_id, len(case.sources)))
        record = run_case(box, case, args.lang, args.index_timeout, args.answer_timeout, args.keep)
        _write(os.path.join(out, case.case_id + ".result.json"), record)
        score = score_record(case, record)
        _write(os.path.join(out, case.case_id + ".score.json"), score)
        scores.append(score)
    _write_summary(out, scores)
    return 0 if all(score["ok"] for score in scores) else 1


def cmd_report(args) -> int:
    out = _out_dir(args.out)
    sets = {}
    scores = []
    for path in sorted(glob.glob(os.path.join(out, "*.result.json"))):
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        set_id, _, uc = str(record.get("case") or "").partition("-")
        if set_id not in sets:
            sets[set_id] = {case.uc: case for case in usecase_set.load_set(set_id, args.base)}
        if uc not in sets[set_id]:
            raise SystemExit("%s: no such case in the set" % path)
        score = score_record(sets[set_id][uc], record)
        _write(os.path.join(out, record["case"] + ".score.json"), score)
        scores.append(score)
    if not scores:
        raise SystemExit("no *.result.json in %s" % out)
    _write_summary(out, scores)
    return 0


def cmd_pack(args) -> int:
    import usecase_pack  # puts adapter/ and rag_service/ on the path
    out = _out_dir(args.out) if args.out else None
    records = []
    for case in _cases(args):
        sys.stderr.write("[usecase] %s: work pack of %d files ...\n" % (case.case_id,
                                                                       len(case.sources)))
        record, description = usecase_pack.pack_record(case)
        records.append(record)
        if out:
            _write(os.path.join(out, case.case_id + ".pack.json"), record)
            if description is not None:
                _write(os.path.join(out, case.case_id + ".pack.txt"), description + "\n")
        if args.describe and description is not None:
            sys.stdout.write("== %s\n%s\n\n" % (case.case_id, description))
    summary = usecase_pack.summary_markdown(records)
    if out:
        _write(os.path.join(out, "pack-summary.md"), summary)
    sys.stdout.write(summary)
    return 0 if all(record["ok"] for record in records) else 1


def cmd_leaks(args) -> int:
    import usecase_pack  # puts adapter/ and rag_service/ on the path
    import usecase_leaks
    cases = []
    for set_id in args.sets:
        cases += usecase_set.load_set(set_id, args.base)
    terms = usecase_leaks.collect(cases, usecase_pack.local_extractor())
    hits = usecase_leaks.find(terms, usecase_leaks.scanned_texts(),
                              usecase_leaks.load_allow())
    sys.stdout.write(usecase_leaks.report(hits))
    return 1 if hits else 0


def _engine_score(out, case, record, run, probe) -> dict:
    import usecase_engine
    name = "%s.engine-%d" % (case.case_id, run)
    score = usecase_engine.score_run(case, record, run, probe)
    _write(os.path.join(out, name + ".score.json"), score)
    return score


def _engine_summary(out, summaries, model, setup) -> str:
    import usecase_engine
    summary = usecase_engine.summary_markdown(summaries, model, setup)
    _write(os.path.join(out, "engine-summary.json"), {"model": model, "setup": setup,
                                                      "cases": summaries})
    _write(os.path.join(out, "engine-summary.md"), summary)
    sys.stdout.write(summary)
    return summary


def _engine_documents(out, name, record) -> None:
    """The run's report as a Word document and an Excel workbook (A7)."""
    if not record.get("report"):
        return
    import usecase_engine
    report = usecase_engine.task_report
    for suffix, render in ((".docx", report.render_docx), (".xlsx", report.render_xlsx)):
        with open(os.path.join(out, name + suffix), "wb") as handle:
            handle.write(render(record["report"]))


def cmd_engine(args) -> int:
    import usecase_engine  # puts adapter/ on the path
    import usecase_variant
    out = _out_dir(args.out)
    model = usecase_engine.configure_model(args.ollama_url, args.model, args.num_ctx,
                                           args.think, args.temperature, args.think_budget)
    agent = usecase_engine.office_agent
    limits = agent.Limits(max_model_calls=args.max_model_calls or agent.DEFAULT_MAX_MODEL_CALLS,
                          max_seconds=args.max_seconds or agent.DEFAULT_MAX_SECONDS)
    probe = None if args.probe == "original" else args.probe
    if probe and not args.spec:
        raise SystemExit("--probe %s needs --spec" % probe)
    spec = usecase_variant.load_spec(args.spec) if probe else None
    setup = {"methods": {"on": True, "off": False}.get(args.methods, args.methods),
             "rules": args.rules == "on", "recipes": args.recipes == "on",
             "report": args.report == "on"}
    # the product asks before computing; a measured run assumes, except where the
    # agent must stop for the missing data
    ask = usecase_engine.office_agent.ASK_STOP if probe == "missing" else \
        usecase_engine.ASK_ANSWER if args.ask == "answer" else None
    summaries = []
    for base in _tuning_cases(args):
        try:
            cases = usecase_variant.variants(base, spec, probe, out) if probe else [base]
        except usecase_variant.VariantError as e:
            raise SystemExit(str(e))
        for case in cases:
            scores = []
            for run in range(1, args.runs + 1):
                sys.stderr.write("[usecase] %s: agent run %d/%d ...\n" % (case.case_id, run,
                                                                          args.runs))
                # the box runs a task's model calls as GPU class "task" (model_gate)
                with usecase_engine.gpu_gate.work_class("task"):
                    record = usecase_engine.run_case(case, limits=limits, ask=ask, **setup)
                record["model"] = model
                record["setup"] = dict(setup, probe=probe, ask=args.ask)
                record["renames"] = case.renames
                _write(os.path.join(out, "%s.engine-%d.json" % (case.case_id, run)), record)
                _engine_documents(out, "%s.engine-%d" % (case.case_id, run), record)
                score = _engine_score(out, case, record, run, probe)
                share = usecase_engine.number_share(score)
                sys.stderr.write("[usecase] %s run %d: %s (%s), figures %s, %d model calls, "
                                 "%.0f s\n" % (case.case_id, run, score["kind"],
                                               record["status"] or record["error"],
                                               "-" if share is None else "%.1f%%" % (100 * share),
                                               score["model_calls"], record["seconds"] or 0))
                scores.append(score)
            summaries.append(usecase_engine.case_summary(scores))
    setup["probe"] = probe
    _engine_summary(out, summaries, model, setup)
    return 0 if all(case["gate"] for case in summaries) else 1


_ENGINE_RECORD = re.compile(r"^(?P<case>.+)\.engine-(?P<run>\d+)\.json$")


def _engine_case(case_id: str, record: dict, sets: dict, base: str, spec) -> "usecase_set.UseCase":
    """The case a saved engine run was measured on, back from its id: the set's
    case, or its variant (the prompt is the record's; the renames are the
    record's, or the spec's for a run saved before they were)."""
    import dataclasses
    import usecase_variant
    set_id, _, rest = case_id.partition("-")
    uc, _, variant = rest.partition("-")
    if set_id not in sets:
        sets[set_id] = {case.uc: case for case in usecase_set.load_set(set_id, base)}
    case = sets[set_id].get(uc)
    if case is None:
        raise SystemExit("%s: no such case in the set" % case_id)
    if not variant:
        return case
    renames = record.get("renames")
    if renames is None and variant == "renamed":
        if spec is None:
            raise SystemExit("%s: a renamed run saved without its renames needs --spec" % case_id)
        renames = usecase_variant.source_renames(case, spec)
    return dataclasses.replace(case, variant=variant, prompt=record.get("prompt") or case.prompt,
                               renames=renames or {})


def cmd_engine_report(args) -> int:
    """Scores the saved runs of `engine` again (after a change of the scoring)."""
    import usecase_engine  # noqa: F401  puts adapter/ on the path
    import usecase_variant
    out = _out_dir(args.out)
    spec = usecase_variant.load_spec(args.spec) if args.spec else None
    runs = {}
    for path in glob.glob(os.path.join(out, "*.engine-*.json")):
        match = _ENGINE_RECORD.match(os.path.basename(path))
        if match and not path.endswith(".score.json"):
            runs.setdefault(match.group("case"), []).append((int(match.group("run")), path))
    if not runs:
        raise SystemExit("no *.engine-<run>.json in %s" % out)
    sets, summaries, model, setup = {}, [], None, None
    for case_id in sorted(runs):
        scores = []
        for run, path in sorted(runs[case_id]):
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            model = model or record.get("model")
            setup = setup or record.get("setup")
            case = _engine_case(case_id, record, sets, args.base, spec)
            scores.append(_engine_score(out, case, record, run,
                                        (record.get("setup") or {}).get("probe")))
        summaries.append(usecase_engine.case_summary(scores))
    _engine_summary(out, summaries, model, setup)
    return 0 if all(case["gate"] for case in summaries) else 1


def cmd_suggest(args) -> int:
    import usecase_suggest
    out = _out_dir(args.out)
    held = usecase_set.holdout()
    cases, left = [], []
    for set_id in args.sets:
        for case in usecase_set.load_set(set_id, args.base):
            if case.case_id in held:
                left.append(case.case_id)
            elif case.sources:
                cases.append(case)
    if left:
        sys.stderr.write("[usecase] left out, held out: %s\n" % ", ".join(sorted(left)))
    questions = usecase_suggest.load_questions(args.questions) if args.questions else []
    room = args.room if args.room.startswith("/") else "/storage/drives/" + args.room
    box = BoxClient(args.base_url, args.user, room,
                    TokenCommand(args.token_command) if args.token_command else None)
    setup = {"sets": " ".join(args.sets), "cases": len(cases),
             "questions": os.path.basename(args.questions) if args.questions else "-",
             "note": args.note or "-"}
    return usecase_suggest.measure(box, cases, questions, out, _write, args.lang,
                                   args.index_timeout, upload=not args.no_upload,
                                   keep=args.keep, setup=setup)


def cmd_select(args) -> int:
    import usecase_select
    out = _out_dir(args.out)
    held = usecase_set.holdout()
    cases = [case for set_id in args.sets for case in usecase_set.load_set(set_id, args.base)
             if case.sources and (args.all or (case.case_id in held) == bool(args.holdout))]
    if not cases:
        raise SystemExit("select: no case")
    setup = {"sets": " ".join(args.sets), "cases": len(cases),
             "held out": "with" if args.all else ("only" if args.holdout else "left out"),
             "note": args.note or "-"}
    return usecase_select.measure(cases, out, _write, args.layout, args.csv, args.distractors,
                                  args.suggest_module, args.base, setup)


def cmd_chat(args) -> int:
    import usecase_chat
    out = _out_dir(args.out)
    held = usecase_set.holdout()
    cases = [case for set_id in args.sets for case in usecase_set.load_set(set_id, args.base)
             if case.sources and (args.all or (case.case_id in held) == bool(args.holdout))]
    if not cases:
        raise SystemExit("chat: no case")
    setup = {"sets": " ".join(args.sets), "cases": len(cases),
             "held out": "with" if args.all else ("only" if args.holdout else "left out"),
             "note": args.note or "-"}
    return usecase_chat.measure(cases, out, _write, args.layout, args.csv, args.distractors,
                                args.saved, args.base, setup, tuple(args.versions))


def cmd_faq(args) -> int:
    import faq_chat
    out = _out_dir(args.out)
    return faq_chat.measure(out, _write, args.code, args.saved, {"note": args.note or "-"},
                            args.folder)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Agent use case evaluation")
    parser.add_argument("--base", default=usecase_set.DEFAULT_BASE,
                        help="folder of the test sets (default: docs/usecase)")
    commands = parser.add_subparsers(dest="command", required=True)

    def with_set(name, **kwargs):
        sub = commands.add_parser(name, **kwargs)
        sub.add_argument("--set", default="v2", choices=sorted(usecase_set.SETS))
        return sub

    listing = with_set("list", help="the cases of a set")
    listing.add_argument("--uc", nargs="*")
    listing.set_defaults(run=cmd_list)

    score = with_set("score", help="score one result against a case's etalon")
    score.add_argument("--uc", nargs=1, required=True)
    score.add_argument("--result", required=True, help="JSON (answer payload or result "
                                                       "description) or a markdown file")
    score.set_defaults(run=cmd_score)

    run = with_set("run", help="run the cases on a standalone box and score them")
    run.add_argument("--uc", nargs="*")
    run.add_argument("--out", required=True)
    run.add_argument("--base-url", default="http://127.0.0.1:8088")
    run.add_argument("--user", required=True)
    run.add_argument("--room", required=True, help="a room used for the evaluation only")
    run.add_argument("--token-command", help="prints an identity token of --user "
                                             "(ADAPTER_IDENTITY_MODE=require)")
    run.add_argument("--lang", default="Hungarian", type=language_argument,
                     help="answer language: a code (hu, en, da, de) or a name; the box gets the name")
    run.add_argument("--index-timeout", type=float, default=900.0)
    run.add_argument("--answer-timeout", type=float, default=1800.0)
    run.add_argument("--keep", action="store_true", help="leave the files and threads on the box")
    run.add_argument("--holdout", action="store_true",
                     help="run the held-out cases (usecase_holdout.json), and only them")
    run.set_defaults(run=cmd_run)

    report = commands.add_parser("report", help="score the saved answers of a run again")
    report.add_argument("--out", required=True)
    report.set_defaults(run=cmd_report)

    pack = with_set("pack", help="build the work pack of the cases, without a box (A3)")
    pack.add_argument("--uc", nargs="*")
    pack.add_argument("--out", help="writes <case>.pack.json and .pack.txt (outside the "
                                    "repository or under docs/)")
    pack.add_argument("--describe", action="store_true",
                      help="print the description the planner would read")
    pack.set_defaults(run=cmd_pack)

    engine = with_set("engine", help="run the office agent on the cases' work packs and "
                                     "score it, without a box (A4: G1, A5: G2)")
    engine.add_argument("--uc", nargs="*")
    engine.add_argument("--out", required=True)
    engine.add_argument("--runs", type=int, default=10, help="runs per case (the gate needs "
                                                             "the majority)")
    engine.add_argument("--ollama-url", help="model server (default: OLLAMA_URL)")
    engine.add_argument("--model", help="generation model (default: ADAPTER_GEN_MODEL)")
    engine.add_argument("--num-ctx", type=int, help="the box's context size (default: "
                                                    "ADAPTER_NUM_CTX)")
    engine.add_argument("--think", help="off for qwen3.x (default: ADAPTER_THINK)")
    engine.add_argument("--temperature", type=float)
    engine.add_argument("--think-budget", type=int,
                        help="tokens for the model's reasoning on top of each call's answer "
                             "(default: the agent's THINK_NUM_PREDICT)")
    engine.add_argument("--max-model-calls", type=int,
                        help="default: the agent's (office_agent.DEFAULT_MAX_MODEL_CALLS)")
    engine.add_argument("--max-seconds", type=float,
                        help="default: the agent's (office_agent.DEFAULT_MAX_SECONDS)")
    engine.add_argument("--methods", choices=["on", "off", "trial"], default="on",
                        help="the method library (G2 is measured with and without it); "
                             "trial adds the methods still on trial")
    engine.add_argument("--rules", choices=["on", "off"], default="on",
                        help="the rule extraction from the documents (off for G1)")
    engine.add_argument("--recipes", choices=["on", "off"], default="on",
                        help="the methods' tested SQL recipes (plan 5.2 step 4)")
    engine.add_argument("--report", choices=["on", "off"], default="off",
                        help="write each run's report (one more model call): the result "
                             "description, DOCX and XLSX, and its number check in the summary")
    engine.add_argument("--probe", choices=["original", "renamed", "reworded", "missing"],
                        default="original", help="a variant of the cases (plan 5.1, "
                                                 "usecase_variant.py)")
    engine.add_argument("--spec", help="the variant spec of the set (local, confidential)")
    engine.add_argument("--holdout", action="store_true",
                        help="measure the held-out cases (usecase_holdout.json), and only them")
    engine.add_argument("--ask", choices=["assume", "answer"], default="assume",
                        help="a planner's question: computed with its default (assume), or "
                             "the box's path: the run stops, the question is answered with "
                             "its default and the task runs again (answer)")
    engine.set_defaults(run=cmd_engine)

    engine_report = commands.add_parser("engine-report", help="score the saved runs of "
                                                              "engine again")
    engine_report.add_argument("--out", required=True)
    engine_report.add_argument("--spec", help="the variant spec, for renamed runs saved "
                                              "without their renames")
    engine_report.set_defaults(run=cmd_engine_report)

    leaks = commands.add_parser("leaks", help="the test sets' names and values in the method "
                                              "library and the prompts (plan 5.1)")
    leaks.add_argument("--sets", nargs="+", default=sorted(usecase_set.SETS),
                       choices=sorted(usecase_set.SETS))
    leaks.set_defaults(run=cmd_leaks)

    suggest = commands.add_parser("suggest", help="the task proposal on a standalone box: "
                                                  "its accuracy on the cases and the plain "
                                                  "questions taken as tasks (E30 A8b)")
    suggest.add_argument("--sets", nargs="+", default=sorted(usecase_set.SETS),
                         choices=sorted(usecase_set.SETS))
    suggest.add_argument("--out", required=True)
    suggest.add_argument("--base-url", default="http://127.0.0.1:8088")
    suggest.add_argument("--user", required=True)
    suggest.add_argument("--room", required=True, help="a room used for the evaluation only")
    suggest.add_argument("--token-command", help="prints an identity token of --user "
                                                 "(ADAPTER_IDENTITY_MODE=require)")
    suggest.add_argument("--lang", default="Hungarian", type=language_argument,
                         help="answer language: a code (hu, en, da, de) or a name; the box gets the name")
    suggest.add_argument("--questions", default=os.path.join(usecase_set.HERE, "gold_set",
                                                             "dev_full.jsonl"),
                         help="plain questions (JSON lines with `query`); '' for none")
    suggest.add_argument("--index-timeout", type=float, default=1800.0)
    suggest.add_argument("--no-upload", action="store_true",
                         help="the cases' files are already in the room (a --keep run)")
    suggest.add_argument("--keep", action="store_true", help="leave the files on the box")
    suggest.add_argument("--note", help="a line for the summary (the box's setup)")
    suggest.set_defaults(run=cmd_suggest)

    select = commands.add_parser("select", help="the task proposal's file selection in "
                                                "process: no box, no model (R-M6 / P3)")
    select.add_argument("--sets", nargs="+", default=sorted(usecase_set.SETS),
                        choices=sorted(usecase_set.SETS))
    select.add_argument("--out", required=True)
    select.add_argument("--layout", choices=["cases", "market", "flat", "tree"], default="cases",
                        help="one folder per case, one per target market with the "
                             "cases' files side by side, every case's files in one folder, "
                             "or the set's own tree (UCnn_name/forras/)")
    select.add_argument("--csv", action="store_true", help="workbooks as CSV, one per sheet")
    select.add_argument("--distractors", action="store_true",
                        help="a templates and a file type folder beside the cases")
    select.add_argument("--suggest-module", help="an office_suggest.py to measure instead of "
                                                 "the adapter's (an older version)")
    select.add_argument("--holdout", action="store_true",
                        help="the held-out cases (usecase_holdout.json), and only them")
    select.add_argument("--all", action="store_true", help="every case, held out or not")
    select.add_argument("--note", help="a line for the summary")
    select.set_defaults(run=cmd_select)

    chat = commands.add_parser("chat", help="the Office chat's retrieval in process, before "
                                            "and after R-K9: no box, no model (K2)")
    chat.add_argument("--sets", nargs="+", default=sorted(usecase_set.SETS),
                      choices=sorted(usecase_set.SETS))
    chat.add_argument("--out", required=True)
    chat.add_argument("--layout", choices=["cases", "market"], default="market")
    chat.add_argument("--csv", action="store_true", help="workbooks as CSV, one per sheet")
    chat.add_argument("--distractors", action="store_true",
                      help="a templates and a file type folder beside the cases")
    chat.add_argument("--saved", action="store_true",
                      help="each case's etalon in the box's save folder, as saved answers")
    chat.add_argument("--versions", nargs="+", default=["old", "new"], choices=["old", "new"])
    chat.add_argument("--holdout", action="store_true",
                      help="the held-out cases (usecase_holdout.json), and only them")
    chat.add_argument("--all", action="store_true", help="every case, held out or not")
    chat.add_argument("--note", help="a line for the summary")
    chat.set_defaults(run=cmd_chat)

    faq = commands.add_parser("faq", help="the Office chat on a synthetic product FAQ: "
                                          "retrieval and the general-knowledge route, no "
                                          "box, no model (R-K11)")
    faq.add_argument("--out", required=True)
    faq.add_argument("--code", help="the source tree to measure (an older commit's git "
                                    "archive; default: this tree)")
    faq.add_argument("--saved", action="store_true",
                     help="a saved earlier chat answer in the box's save folder")
    faq.add_argument("--folder", default="Vivesec",
                     help="the top-level folder of the reseller pack (the tester's: Vivesec)")
    faq.add_argument("--note", help="a line for the summary")
    faq.set_defaults(run=cmd_faq)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
