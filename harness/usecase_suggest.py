"""The proposal of a task without a named folder, measured (E30 A8b).

Two figures of the development plan (8., A8b):

- the proposal's accuracy: every case's source folder is in the room at once,
  each case's prompt is sent to /api/v1/ui/task/suggest, and the proposal is a
  hit when it holds every source file of its case. Extra files do not spoil a
  hit; their share is reported as the precision. The recognition of the prompt
  (task, question or uncertain, and how it was decided) is recorded first; a
  prompt not taken as a task is proposed again with `force` (the user's "run
  it as a task"), so the files are measured either way;
- plain questions that would become tasks: the questions of a gold set, sent
  without `force`; a "task" is a false task, an "uncertain" one would get the
  offer beside its answer.

Nothing runs on the box: a proposal is dismissed as soon as it is recorded.
The records name the test documents, so they go where the other use case
results go (outside the repository or under docs/).
"""
from __future__ import annotations

import json
import os
import sys

from usecase_box import BoxError

FOLDER = "usecase-suggest"


def remote_folder(box, case) -> str:
    return "%s/%s/%s" % (box.room.rstrip("/"), FOLDER, case.case_id)


def expected_files(box, case) -> list:
    return sorted("%s/%s" % (remote_folder(box, case), os.path.basename(source))
                  for source in case.sources)


def upload_cases(box, cases, index_timeout=1800.0) -> dict:
    """Every case's sources into a folder of its own, all of them before the
    first prompt: {path: upload record}."""
    ids = {}
    for case in cases:
        remote = remote_folder(box, case)
        box.mkdir(remote)
        for source in case.sources:
            path = "%s/%s" % (remote, os.path.basename(source))
            with open(source, "rb") as handle:
                ids[box.upload(path, handle.read())] = path
    return box.wait_uploads(ids, index_timeout) if ids else {}


def _dismiss(box, body) -> None:
    proposal = (body or {}).get("proposal") or {}
    if proposal.get("proposal_id"):
        box.dismiss(proposal["proposal_id"])


def _recognition(body) -> dict:
    return {"kind": body.get("kind"), "by": body.get("by"), "cues": body.get("cues") or []}


def run_case(box, case, lang="hu") -> dict:
    """{case, prompt, expected, recognition, forced, proposal, error}."""
    record = {"case": case.case_id, "prompt": case.prompt,
              "expected": expected_files(box, case), "recognition": None, "forced": False,
              "proposal": None, "error": None}
    try:
        body = box.suggest(case.prompt, lang, force=False)
        record["recognition"] = _recognition(body)
        if not body.get("proposal"):
            record["forced"] = True
            body = box.suggest(case.prompt, lang, force=True)
        proposal = body.get("proposal") or {}
        record["proposal"] = {key: proposal.get(key) for key in
                              ("items", "folders", "files", "left_out", "keywords", "searched")}
        _dismiss(box, body)
    except (BoxError, OSError) as error:
        record["error"] = str(error)
    return record


def score_case(record: dict) -> dict:
    expected = set(record.get("expected") or [])
    got = set(((record.get("proposal") or {}).get("files")) or [])
    found = expected & got
    recognition = record.get("recognition") or {}
    return {"case": record["case"], "error": record.get("error"),
            "kind": recognition.get("kind"), "by": recognition.get("by"),
            "forced": bool(record.get("forced")), "expected": len(expected),
            "found": len(found), "proposed": len(got),
            "hit": bool(expected) and found == expected and not record.get("error"),
            "precision": (len(found) / len(got)) if got else None,
            "whole_folder": bool((record.get("proposal") or {}).get("folders"))}


def run_question(box, question: dict) -> dict:
    record = {"id": question.get("id"), "query": question.get("query"),
              "lang": question.get("lang"), "recognition": None, "proposal": False,
              "error": None}
    try:
        body = box.suggest(question.get("query") or "", question.get("lang"), force=False)
        record["recognition"] = _recognition(body)
        record["proposal"] = bool(body.get("proposal"))
        _dismiss(box, body)
    except (BoxError, OSError) as error:
        record["error"] = str(error)
    return record


def load_questions(path: str) -> list:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _count(values) -> str:
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return ", ".join("%s %d" % (key, counts[key]) for key in sorted(counts, key=str)) or "-"


def summary_markdown(scores: list, questions: list, setup: dict | None = None) -> str:
    lines = ["# Task proposal (E30 A8b)", ""]
    for key, value in sorted((setup or {}).items()):
        lines.append("- %s: %s" % (key, value))
    lines += ["", "| Case | Recognised | By | Forced | Sources found | Proposed | Precision "
              "| Hit | Note |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for score in scores:
        precision = score["precision"]
        lines.append("| %s | %s | %s | %s | %d/%d | %d | %s | %s | %s |" % (
            score["case"], score["kind"] or "-", score["by"] or "-",
            "yes" if score["forced"] else "", score["found"], score["expected"],
            score["proposed"], "-" if precision is None else "%.2f" % precision,
            "yes" if score["hit"] else "no",
            ("whole folder" if score["whole_folder"] else "") + (score["error"] or "")))
    hits = sum(1 for score in scores if score["hit"])
    measured = [score["precision"] for score in scores if score["precision"] is not None]
    lines += ["", "- Hits (every source file proposed): %d/%d" % (hits, len(scores)),
              "- Mean precision (share of proposed files that are the case's sources): %s"
              % ("%.2f" % (sum(measured) / len(measured)) if measured else "-"),
              "- Prompts recognised as: %s" % _count(s["kind"] or "error" for s in scores),
              "- Decided by: %s" % _count(s["by"] or "error" for s in scores)]
    if questions:
        kinds = [(q.get("recognition") or {}).get("kind") or "error" for q in questions]
        lines += ["", "## Plain questions", "",
                  "- Questions: %d" % len(questions),
                  "- Became a task (false task): %d" % kinds.count("task"),
                  "- Uncertain (answered, with the offer): %d" % kinds.count("uncertain"),
                  "- Recognised as: %s" % _count(kinds),
                  "- Decided by: %s" % _count((q.get("recognition") or {}).get("by") or "error"
                                              for q in questions)]
        false_tasks = [q.get("id") for q, kind in zip(questions, kinds) if kind == "task"]
        if false_tasks:
            lines.append("- False tasks: %s" % ", ".join(str(q) for q in false_tasks))
    return "\n".join(lines) + "\n"


def measure(box, cases, questions, out, write, lang="hu", index_timeout=1800.0,
            upload=True, keep=False, setup=None) -> int:
    """Upload, propose, ask, score, clean up: 0 when nothing failed."""
    failures = 0
    try:
        if upload:
            sys.stderr.write("[suggest] uploading %d cases ...\n" % len(cases))
            uploads = upload_cases(box, cases, index_timeout)
            not_indexed = sorted(path for path, rec in uploads.items()
                                 if rec.get("status") != "indexed")
            write(os.path.join(out, "uploads.json"), {"uploads": uploads,
                                                      "not_indexed": not_indexed})
        scores = []
        for case in cases:
            sys.stderr.write("[suggest] %s ...\n" % case.case_id)
            record = run_case(box, case, lang)
            write(os.path.join(out, case.case_id + ".suggest.json"), record)
            scores.append(score_case(record))
            failures += bool(record["error"])
        records = []
        for question in questions:
            records.append(run_question(box, question))
            failures += bool(records[-1]["error"])
        write(os.path.join(out, "questions.json"), records)
        write(os.path.join(out, "summary.json"), {"cases": scores, "questions": records,
                                                  "setup": setup or {}})
        summary = summary_markdown(scores, records, setup)
        write(os.path.join(out, "summary.md"), summary)
        sys.stdout.write(summary)
    finally:
        if upload and not keep:
            try:
                box.delete("%s/%s" % (box.room.rstrip("/"), FOLDER))
            except (BoxError, OSError) as error:
                sys.stderr.write("[suggest] cleanup failed: %s\n" % error)
                failures += 1
    return 1 if failures else 0
