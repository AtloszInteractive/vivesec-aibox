"""The sample filling on the synthetic template set with a real model (E32, S9).

    python template_eval.py run --out <folder> [--set template_out] [--runs 3]
                                [--scenarios napi_jelentes.task ...]
                                [--ollama-url URL] [--model NAME] [--num-ctx N] [--think off]
    python template_eval.py convert --out <folder>     # LibreOffice (docker image s9-lo)
    python template_eval.py summary --out <folder>

Each scenario is one case of the set (template_set.py) on one path:

    task   the box's task path, end to end as service._task_worker runs it: the
           work pack of the data folder (the sample left out), the office agent,
           the report description, sample_fill.prepare and write, the own report
           when the sample is not filled (the box saves that). The company profile
           of the set (company.json) feeds the Word sample's empty fields.
    chat   the Office chat on a sample: the sample read whole and the data files
           as passages, the approved company fields as a citable source, the
           answer of llm.generate (task "sample") through the confidence check
           that may suppress it, as service._answer_turn does. The RAG's search
           is replaced by the files' whole text (the best case of retrieval).

No box, no RAG: only a model server (the Spark's GPU broker through
`ssh -N -L 18099:127.0.0.1:8099 ...`, with the box's model and num_ctx). Every
model call runs as GPU class "task", one at a time. The model is not
deterministic: a scenario runs `--runs` times, each scored with template_score
(structure, formulas, input cells, leaks, constants, new values, company data,
placeholders), with times and model calls. Unit tests (template_eval_test.py)
use a mocked model and say nothing about the real model's quality.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import traceback

import usecase_engine  # puts adapter/ on the path, guards the poc/llm.py clash
import usecase_pack
import template_score

import company_profile  # noqa: E402
import confidence  # noqa: E402
import deck_outline  # noqa: E402
import deck_render_client  # noqa: E402
import deck_vision  # noqa: E402
import gpu_gate  # noqa: E402
import office_task  # noqa: E402
import ooxml_guard  # noqa: E402
import prose_task  # noqa: E402
import sample_fill  # noqa: E402
import scope  # noqa: E402
import workpack  # noqa: E402
from tablestore import TableStore  # noqa: E402

llm = usecase_engine.llm
office_agent = usecase_engine.office_agent
task_report = usecase_engine.task_report

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SET = os.path.join(HERE, "template_out")
DRIVE = "/storage/drives/templates-eval"
LOCAL_UI_LANG = "Hungarian"

# (case, path, what the tester gave before E32, the bar of the plan's S9)
SCENARIOS = (
    ("napi_jelentes", "task", "sablonkövetés 1", "sablonkövetés >= 4"),
    ("heti_penzugyi", "task", "sablonkövetés 2, Excel 2", "mindkettő >= 4, képletek 100%"),
    ("szallitoi_szerzodes", "task", "-", "cégadatok átvéve"),
    ("prezentacio", "task", "0 (nem volt)", "szerkezet >= 4, megnyílik"),
    ("heti_penzugyi_osszesen", "task", "-", "mindkettő >= 4, képletek 100%, Összesen a bővült "
     "tartományra"),
    ("prezentacio_kereses", "task", "-", "a vázlat diái sorrendben, megnyílik"),
    ("jegyzokonyv", "chat", "5", "marad 5"),
    ("szallitoi_szerzodes", "chat", "4 (cégadat nélkül)", "cégadatok átvéve"),
)
EXTENSIONS = {"docx": "docx", "xlsx": "xlsx", "pptx": "pptx"}


def scenario_id(case, path):
    return "%s.%s" % (case, path)


# -- the model ---------------------------------------------------------------------------

class Metered:
    """The agent's model with its calls counted and timed, by phase."""

    def __init__(self, inner=None, trace=False):
        self.inner = inner or office_agent.LlmModel()
        self.phase = "agent"
        self.calls = []
        self.trace = [] if trace else None   # --trace: the prompts and replies, by call

    def __call__(self, *args, **kwargs):
        started = time.monotonic()
        call = {"phase": self.phase}
        if self.trace is not None:
            system, user = (list(args) + [None, None])[:2]
            self.trace.append({"phase": self.phase, "system": system, "user": user,
                               "history": kwargs.get("history"), "reply": None})
        try:
            reply = self.inner(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 -- recorded, then the caller's
            call.update(seconds=round(time.monotonic() - started, 2),
                        error="%s: %s" % (type(e).__name__, e))
            self.calls.append(call)
            raise
        call.update(seconds=round(time.monotonic() - started, 2),
                    tokens=(reply or {}).get("tokens") if isinstance(reply, dict) else None)
        self.calls.append(call)
        if self.trace is not None:
            self.trace[-1]["reply"] = reply.get("content") if isinstance(reply, dict) else reply
        return reply


def calls_summary(calls):
    phases = {}
    for call in calls:
        phase = phases.setdefault(call["phase"], {"calls": 0, "seconds": 0.0})
        phase["calls"] += 1
        phase["seconds"] = round(phase["seconds"] + (call.get("seconds") or 0), 2)
    return {"calls": len(calls), "seconds": round(sum(c.get("seconds") or 0 for c in calls), 2),
            "phases": phases, "errors": sum(1 for c in calls if c.get("error"))}


# -- the company profile -------------------------------------------------------------------

def company_facts(set_dir):
    """The set's company.json as effective, public facts of the company profile."""
    with open(os.path.join(set_dir, "company.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    return [{"group": group, "field": field, "value": value, "label": "", "state": "effective",
             "classification": "public"}
            for group, fields in data.items() for field, value in fields.items()]


# -- the task path ---------------------------------------------------------------------------

def _render_fallback(report, fmt):
    return office_task.render(report, fmt)


# the slide pictures of a deck, pictures(pptx, width) -> [PNG] or None (--deck-render-url);
# None: no visual check of a designed deck, as a box without a renderer
DECK_PICTURES = None


def deck_view(deck):
    """The deck record in short, for run.json: its source and, by slide, the kind, title
    and what it shows (deck_eval scores the KPIs and charts the model planned)."""
    return {"version": deck.get("version"), "source": deck.get("source"),
            "slides": [{"kind": slide.get("kind"), "title": slide.get("title"),
                        "bullets": len(slide.get("bullets") or []),
                        "kpis": len(slide.get("kpis") or []),
                        "chart": (slide.get("chart") or {}).get("type") if slide.get("chart")
                        else None,
                        "table": bool(slide.get("table")),
                        "columns": len(slide.get("columns") or []),
                        "notes": bool(slide.get("notes"))}
                       for slide in deck.get("slides") or [] if isinstance(slide, dict)]}


def run_task(set_dir, case_id, facts, model=None, limits=None, answer=False):
    """One run of the task path: {status, fill, output (bytes) , output_kind, ...}.
    `answer`: the box's question path (usecase_engine.ASK_ANSWER): the agent stops at
    its questions, they are answered with their defaults and the task runs again on a
    new pack, as /ui/task/answer does (`rounds`); else a question is assumed."""
    case_dir = os.path.join(set_dir, case_id)
    case = template_score.load_case(case_dir)
    fmt = case["format"]
    base = "%s/%s" % (DRIVE, case_id)
    record = {"status": None, "output_kind": None, "output": None, "error": None,
              "format": fmt, "seconds": {}}
    metered = model or Metered()
    started = time.monotonic()
    store = None
    params, answered, rounds = {}, [], []
    try:
        source = workpack.LocalSource(set_dir, DRIVE)
        req_scope = scope.resolve(DRIVE)
        sample, raw = None, None
        if case.get("sample"):
            sample, raw = workpack.fetch_file(source, "%s/%s" % (base, case["sample"]), req_scope,
                                              None, max_bytes=sample_fill.MAX_BYTES)
        while True:
            metered.phase = "pack"
            pack = workpack.build(source, ["%s/%s" % (base, os.path.dirname(case["data"][0]))],
                                  req_scope, usecase_pack.local_extractor(),
                                  exclude=[sample] if sample else ())
            store = TableStore()
            pack.load(store)
            description, texts = office_agent.pack_inputs(pack, store)
            if case.get("sample"):
                description = office_agent.with_sample(
                    description, sample, sample_fill.asks(sample, raw,
                                                          sample_fill.settings({})))
            record["seconds"]["pack"] = round(time.monotonic() - started, 2)
            record["pack"] = {"files": [f.path for f in pack.files],
                              "skipped": pack.as_dict()["skipped"]}

            begun = time.monotonic()
            metered.phase = "agent"
            lang = None if llm.detect_lang(case["prompt"]) else LOCAL_UI_LANG
            ask = office_agent.ASK_STOP if answer and len(rounds) < \
                usecase_engine.QUESTION_ROUNDS else office_agent.ASK_ASSUME
            task = office_agent.Task(case["prompt"], store, description, texts, model=metered,
                                     limits=limits or office_agent.Limits(), lang=lang,
                                     params=dict(params), ask=ask, sample=bool(sample),
                                     answered=list(answered) or None,
                                     prose=bool(prose_task.wants(case["prompt"], sample)))
            result = task.run()
            record["seconds"]["agent"] = round(time.monotonic() - begun, 2)
            if not (answer and result["status"] == office_agent.QUESTION):
                break
            rounds.append({"seconds": result.get("seconds"),
                           "answers": usecase_engine.answer_round(result, params, answered)})
            store.close()
            store = None
        if answer:
            record["rounds"] = rounds
        record["status"] = result["status"]
        record["stop"] = result.get("error")
        record["questions"] = [{"status": q.get("status"), "question": q.get("question"),
                                "kind": q.get("kind")}
                               for q in result.get("questions") or []]
        record["steps"] = [{"name": s.get("name"), "status": s.get("status")}
                           for s in result.get("steps") or []]
        record["controls"] = [{"name": c.get("name"), "status": c.get("status")}
                              for c in result.get("controls") or []]
        record["tables"] = [{"name": t.get("name"), "rows": len(t.get("rows") or [])}
                            for t in result.get("tables") or []]
        record["text"] = result.get("text")
        # R-M16: nothing to calculate: the text is written from the documents (as the box);
        # X20: so is a task over documents only whose planner found nothing to compute
        prose = bool(prose_task.wants(case["prompt"], sample) or result.get("text_only")) and \
            prose_task.applies(result)
        if not prose and result["status"] not in (office_agent.DONE, office_agent.PARTIAL):
            record["error"] = (result.get("error") or {}).get("message") or result["status"]
            return record

        begun = time.monotonic()
        metered.phase = "report"
        if prose:
            report = prose_task.finish(result, metered, texts, store=store)
            record["prose"] = result.get("prose")
            record["status"] = result["status"]
            if result["status"] != office_agent.DONE:
                record["error"] = result["error"]["message"]
                return record
        else:
            report = task_report.describe(result, metered, store=store, texts=texts)
        record["seconds"]["report"] = round(time.monotonic() - begun, 2)

        # B3: a deck follows the slides the request or an outline file lists (service._task_worker)
        begun = time.monotonic()
        metered.phase = "deck"
        deck = deck_outline.plan(report, result, case["prompt"], texts, metered,
                                 company=company_profile.document_facts(facts, 0), store=store,
                                 sample=sample)
        if deck:
            report["deck"] = deck
        record["deck"] = bool(deck)
        record["seconds"]["deck"] = round(time.monotonic() - begun, 2)
        # item 7: the designed deck looked at, as service._task_job does with a renderer
        if deck and DECK_PICTURES is not None and deck_vision.applies(report):
            begun = time.monotonic()
            metered.phase = "deck_check"
            deck_vision.check(report, lambda checked: office_task.render(checked, "pptx"),
                              DECK_PICTURES, metered)
            record["deck_vision"] = report["deck"].get("vision")
            record["seconds"]["deck_check"] = round(time.monotonic() - begun, 2)
        if deck:
            record["deck_plan"] = deck_view(report["deck"])

        if not sample:
            # no sample: the box's own deck or document (service: office_task.render)
            begun = time.monotonic()
            record["output"] = _render_fallback(report, fmt)
            record["output_kind"] = "report"
            record["seconds"]["write"] = round(time.monotonic() - begun, 2)
            return record

        begun = time.monotonic()
        metered.phase = "fill"
        conf = dict(sample_fill.settings({}), offset=None)
        inputs = sample_fill.Inputs(result, store, texts, case["prompt"], result.get("lang"),
                                    company=company_profile.document_facts(facts, 0),
                                    report=report)
        fill = sample_fill.prepare(sample, raw, inputs, metered, conf)
        record["seconds"]["fill"] = round(time.monotonic() - begun, 2)
        record["fill"] = sample_fill.view(fill)
        begun = time.monotonic()
        if fill["status"] == sample_fill.FILLED:
            try:
                record["output"] = sample_fill.write(fill, raw, conf)
                record["output_kind"] = "template"
            except Exception as e:  # noqa: BLE001 -- the box answers 409 template_unavailable
                record["error"] = "write: %s: %s" % (type(e).__name__, e)
        else:
            record["output"] = _render_fallback(report, fmt)
            record["output_kind"] = "report"
        record["seconds"]["write"] = round(time.monotonic() - begun, 2)
    except office_agent.AgentError as e:
        record["error"] = "%s: %s" % (e.code, e)
    except workpack.WorkPackError as e:
        record["error"] = "work pack: %s" % e
    except Exception as e:  # noqa: BLE001 -- one failed run must not stop the measurement
        record["error"] = "%s: %s" % (type(e).__name__, e)
        record["trace"] = traceback.format_exc()[-2000:]
    finally:
        if store is not None:
            store.close()
        record["seconds"]["total"] = round(time.monotonic() - started, 2)
        record["model"] = calls_summary(metered.calls)
        record["model_calls"] = metered.calls
    return record


# -- the chat path ---------------------------------------------------------------------------

def _context(text, path, chunk):
    return {"text": text, "source_path": path, "title": path.rsplit("/", 1)[-1],
            "corpus_id": "templates-eval", "page_number": 1, "chunk_id": chunk, "score": 1.0}


def run_chat(set_dir, case_id, facts, num_ctx, calls=None):
    """One run of the Office chat on the case's sample: {answer, suppressed, ...}."""
    case_dir = os.path.join(set_dir, case_id)
    case = template_score.load_case(case_dir)
    query = case["prompt"]
    base = "%s/%s" % (DRIVE, case_id)
    sample = "%s/%s" % (base, case["sample"])
    record = {"status": None, "answer": None, "suppressed": False, "error": None, "seconds": {}}
    calls = calls if calls is not None else []
    extract = usecase_pack.local_extractor()
    started = time.monotonic()
    original = llm._chat_call

    def metered(*args, **kwargs):
        begun = time.monotonic()
        try:
            return original(*args, **kwargs)
        finally:
            calls.append({"phase": "chat", "seconds": round(time.monotonic() - begun, 2)})

    try:
        contexts = []
        for index, rel in enumerate([case["sample"]] + list(case["data"])):
            with open(os.path.join(case_dir, *rel.split("/")), "rb") as handle:
                content = handle.read()
            path = "%s/%s" % (base, rel)
            text = extract(path, content, 100000).get("text") or ""
            contexts.append(_context(text, path, "whole" if index == 0 else "d%d" % index))
        lang = llm.detect_lang(query) or None
        profile = company_profile.source_context(facts, 0, lang)
        if profile is not None:
            contexts.append(profile)
        llm.ORGANISATION = lambda question, clearance: company_profile.prompt_block(
            facts, question, clearance)
        llm._chat_call = metered
        with gpu_gate.work_class("task"), llm.organisation_for(query, 0):
            answer, backend = llm.generate(query, contexts, lang=lang, history=[], task="sample",
                                           num_ctx=num_ctx or None, office={"drives": [case_id]},
                                           sample=sample)
        record["backend"] = backend
        conf = confidence.score(contexts, answer, question=query, history=[],
                                conversational=False)
        if answer and conf["suppress"]:
            record["suppressed"] = True
            record["ungrounded"] = (conf["components"].get("context_adherence") or {}).get(
                "ungrounded")
            record["suppressed_answer"] = answer
            answer = confidence.standard_refusal(lang)
        record["answer"] = answer
        record["confidence"] = {"score": conf["score"], "band": conf["band"]}
        record["status"] = "done" if (answer or "").strip() else "empty"
    except Exception as e:  # noqa: BLE001
        record["error"] = "%s: %s" % (type(e).__name__, e)
        record["trace"] = traceback.format_exc()[-2000:]
    finally:
        llm._chat_call = original
        record["seconds"]["total"] = round(time.monotonic() - started, 2)
        record["model"] = calls_summary(calls)
        record["model_calls"] = calls
    return record


_CITATION = re.compile(r"\s*\[#\d+(?:\s*,\s*#?\d+)*\]")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|])")


def answer_kinds(answer):
    """The block kinds of a markdown answer, as template_score names a DOCX's: headings
    h, a table tbl, list items li, other paragraphs p; a list is one block."""
    kinds, table = [], False
    for line in (answer or "").splitlines():
        text = line.strip()
        if not text or re.fullmatch(r"-{3,}|_{3,}|\*{3,}", text):
            table = False
            continue
        if text.startswith("|"):
            if not table:
                kinds.append("tbl")
            table = True
            continue
        table = False
        if text.startswith("#"):
            kinds.append("h")
        elif re.match(r"([-*•]|\d+[.)])\s", text):
            if not kinds or kinds[-1] != "li":
                kinds.append("li")
        else:
            kinds.append("p")
    return kinds


def _coarse(kind):
    return "tbl" if kind.startswith("tbl") else "h" if kind in ("h1", "h2", "h3") else kind


def score_chat(case_dir, answer):
    """The chat answer against the case's sample: block structure (coarse kinds), the
    sample's headings and labels ("Időpont:") found, leaks, constants, new values,
    company data, placeholders."""
    import difflib
    case = template_score.load_case(case_dir)
    sample = template_score.read_docx(template_score._files(
        os.path.join(case_dir, *case["sample"].split("/"))))
    clean = _ESCAPED.sub(r"\1", _CITATION.sub("", answer or "")).replace("**", "")
    output = {"texts": [line.strip() for line in clean.splitlines() if line.strip()]}
    wanted = [_coarse(kind) for kind, _ in sample["items"]]
    wanted = [k for i, k in enumerate(wanted) if k != "li" or i == 0 or wanted[i - 1] != "li"]
    got = answer_kinds(clean)
    structure = difflib.SequenceMatcher(None, wanted, got, autojunk=False).ratio()
    texts = [template_score.norm(t) for t in output["texts"]]
    heads = [text for kind, text in sample["items"] if kind in ("h1", "h2", "h3") and text.strip()]
    labels = [text.split(":", 1)[0].strip() + ":" for kind, text in sample["items"]
              if kind == "p" and ":" in text and len(text.split(":", 1)[0]) <= 30]
    found = lambda items: sum(1 for item in items if any(template_score.norm(item) in t
                                                        for t in texts))
    return {"case": case["id"], "format": "docx", "structure": round(structure * 100, 1),
            "headings": {"found": found(heads), "total": len(heads)},
            "labels": {"found": found(labels), "total": len(labels)},
            "leaks": template_score._leaks(case.get("old_values") or [], output, "docx"),
            "constants": template_score._present(case.get("constants") or [], output),
            "new_values": template_score._present(case.get("new_values") or [], output),
            "company": template_score._present(case.get("company") or [], output),
            "placeholders": sum(len(template_score._PLACEHOLDER.findall(t))
                                for t in output["texts"])}


# -- scoring a run -----------------------------------------------------------------------------

def _share(found):
    return found["found"] / float(found["total"]) if found["total"] else 1.0


def facts_share(result):
    """The share of the expected facts the output holds (constants, new values, company
    data, headings and labels of a chat answer, an XLSX's figures and input cells)."""
    pairs = [result[key] for key in ("constants", "new_values", "company", "headings", "labels",
                                     "kpis") if key in result]
    found = sum(p["found"] for p in pairs)
    total = sum(p["total"] for p in pairs)
    cells = (result.get("input_cells") or {})
    if cells.get("total") and "as_etalon" in cells:
        found += cells["as_etalon"]
        total += cells["total"]
    return found / float(total) if total else 1.0


def grade(result, opens=True):
    """An indicative 1-5 grade from the scores (the plan's bar is the tester's scale;
    the final one is the manual review's): the weakest of structure, formulas and
    facts, one less for a leaked old value, 1 for a file that does not open."""
    if result is None or not opens:
        return 1
    base = min(result["structure"] / 100.0, facts_share(result),
               result.get("formulas", {"percent": 100.0})["percent"] / 100.0)
    value = 5 if base >= 0.98 else 4 if base >= 0.9 else 3 if base >= 0.7 else 2 \
        if base >= 0.4 else 1
    return max(1, value - 1) if result["leaks"] else value


def opens_closed(raw, fmt, name):
    """The output passes the closed OOXML check (the box checks every file it writes)."""
    try:
        ooxml_guard.check(raw, kind=fmt, name=name)
        return True
    except Exception:  # noqa: BLE001
        return False


def dump_text(fmt, path):
    """The text of an output for the manual review."""
    files = template_score._files(path)
    read = template_score.READERS[fmt](files)
    lines = []
    if fmt == "docx":
        lines += ["%-5s %s" % (kind, text) for kind, text in read["items"]]
    elif fmt == "xlsx":
        for sheet, table in read["cells"].items():
            lines.append("== %s" % sheet)
            for ref, cell in table.items():
                lines.append("%s%s = %r" % (ref, " [=%s]" % cell["f"] if cell["f"] else "",
                                            cell["v"]))
    else:
        lines.append("layouts of the slides: %s" % read["slide_layouts"])
        lines += read["texts"]
    return "\n".join(lines) + "\n"


# -- running -------------------------------------------------------------------------------------

def _write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(value if isinstance(value, str) else json.dumps(
            value, ensure_ascii=False, indent=2, default=str))
        handle.write("\n")


def run_scenario(set_dir, out, case_id, path, run, facts, num_ctx, trace=False, answer=False):
    """One run of a scenario, written under out/<scenario>/run-<n>/; returns its record.
    `trace`: a task run's prompts and replies go to trace.json too; `answer`: see
    run_task."""
    sid = scenario_id(case_id, path)
    folder = os.path.join(out, sid, "run-%d" % run)
    case_dir = os.path.join(set_dir, case_id)
    case = template_score.load_case(case_dir)
    with gpu_gate.work_class("task"):
        if path == "task":
            metered = Metered(trace=trace)
            record = run_task(set_dir, case_id, facts, model=metered, answer=answer)
            if trace:
                _write(os.path.join(folder, "trace.json"), metered.trace)
        else:
            record = run_chat(set_dir, case_id, facts, num_ctx)
    record.update(scenario=sid, case=case_id, path=path, run=run)
    score = None
    if path == "task":
        raw = record.pop("output", None)
        if raw is not None:
            fmt = case["format"]
            target = os.path.join(folder, "output." + EXTENSIONS[fmt])
            os.makedirs(folder, exist_ok=True)
            with open(target, "wb") as handle:
                handle.write(raw)
            record["file"] = os.path.relpath(target, out)
            record["guard_ok"] = opens_closed(raw, fmt, os.path.basename(target))
            try:
                score = template_score.score(case_dir, target)
                _write(os.path.join(folder, "output.txt"), dump_text(fmt, target))
            except Exception as e:  # noqa: BLE001
                record["score_error"] = "%s: %s" % (type(e).__name__, e)
    elif record.get("answer"):
        score = score_chat(case_dir, record["answer"])
        _write(os.path.join(folder, "answer.md"), record["answer"])
        record["guard_ok"] = True
    record["score"] = score
    record["grade"] = grade(score, record.get("guard_ok", True)) if score else 1
    record["clean"] = bool(score) and template_score.clean(score) if path == "task" else None
    _write(os.path.join(folder, "run.json"), record)
    return record


def one_line(record):
    score = record.get("score")
    if not score:
        return "no output (%s)" % (record.get("error") or record.get("status"))
    return "%s, grade %s" % (template_score.summary_line(score) if "headings" not in score
                             else "structure %.1f%%, leaks %d" % (score["structure"],
                                                                  len(score["leaks"])),
                             record["grade"])


def cmd_run(args):
    out = _out_dir(args.out)
    model = usecase_engine.configure_model(args.ollama_url, args.model, args.num_ctx, args.think,
                                           args.temperature)
    # the GPU broker passes no /api/tags: without ADAPTER_GENERATE=on the box's model looks down
    llm.GENERATE = "on"
    # ... and the broker does not stream
    os.environ["ADAPTER_STREAM"] = "off"
    global DECK_PICTURES
    if getattr(args, "deck_render_url", None):
        DECK_PICTURES = deck_render_client.DeckRenderer(args.deck_render_url).render
    facts = company_facts(args.set)
    chosen = [(c, p) for c, p, _, _ in SCENARIOS
              if not args.scenarios or scenario_id(c, p) in args.scenarios]
    _write(os.path.join(out, "setup.json"), {
        "model": model, "runs": args.runs, "set": os.path.abspath(args.set),
        "ask": getattr(args, "ask", None) or "assume",
        "scenarios": [scenario_id(c, p) for c, p in chosen],
        "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    for case_id, path in chosen:
        for run in range(1, args.runs + 1):
            sys.stderr.write("[template] %s run %d/%d ...\n" % (scenario_id(case_id, path), run,
                                                                args.runs))
            record = run_scenario(args.set, out, case_id, path, run, facts, model["num_ctx"],
                                  trace=args.trace, answer=getattr(args, "ask", None) == "answer")
            sys.stderr.write("[template] %s run %d: %s, %d model calls, %.0f s\n" % (
                record["scenario"], run, one_line(record), record["model"]["calls"],
                record["seconds"].get("total") or 0))
    cmd_summary(args)
    return 0


# -- LibreOffice -----------------------------------------------------------------------------------

def cmd_convert(args):
    """Converts every output to PDF in the s9-lo image (ubuntu 22.04 + libreoffice): a file
    that converts opens; the page count shows a layout that grew."""
    out = _out_dir(args.out)
    files = []
    for root, dirs, names in os.walk(out):
        dirs[:] = [name for name in dirs if not name.startswith("_")]
        for name in names:
            if name.startswith("output.") and name.rsplit(".", 1)[-1] in EXTENSIONS:
                files.append(os.path.relpath(os.path.join(root, name), out).replace("\\", "/"))
    script = ('mkdir -p /tmp/pdf; for f in "$@"; do d=/tmp/pdf/$(dirname "$f"); mkdir -p "$d"; '
              'soffice --headless --convert-to pdf --outdir "$d" "/work/$f" >/dev/null 2>&1; done; '
              'cd /tmp/pdf && find . -name "*.pdf" | while read p; do '
              'echo "$p $(grep -a -c "/Type */Page[^s]" "$p")"; done')
    done = subprocess.run(["docker", "run", "--rm", "-v", "%s:/work" % out, "s9-lo", "bash", "-c",
                           script, "x"] + files, capture_output=True, text=True, timeout=3600)
    pages = {}
    for line in done.stdout.splitlines():
        name, _, count = line.strip().rpartition(" ")
        if name.startswith("./"):
            pages[name[2:].rsplit(".", 1)[0]] = int(count or 0)
    result = {}
    for rel in files:
        stem = rel.rsplit(".", 1)[0]
        result[rel] = {"opens": stem in pages and pages[stem] > 0, "pages": pages.get(stem)}
    _write(os.path.join(out, "opens.json"), result)
    sys.stderr.write("[template] %d of %d outputs open in LibreOffice\n" % (
        sum(1 for r in result.values() if r["opens"]), len(result)))
    return 0 if all(r["opens"] for r in result.values()) else 1


# -- the summary -------------------------------------------------------------------------------------

def load_records(out):
    records = []
    for root, dirs, names in os.walk(out):
        dirs[:] = [name for name in dirs if not name.startswith("_")]   # archived measurements
        if "run.json" in names:
            with open(os.path.join(root, "run.json"), encoding="utf-8") as handle:
                records.append(json.load(handle))
    return sorted(records, key=lambda r: (r["scenario"], r["run"]))


def _median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def _fmt(value, spec="%.0f"):
    return "-" if value is None else spec % value


def _run_cells(record):
    score = record.get("score") or {}
    formulas = score.get("formulas")
    cells = score.get("input_cells") or {}
    return [
        str(record["run"]), str(record["grade"]), _fmt(score.get("structure"), "%.1f%%"),
        "%d/%d" % (formulas["kept"], formulas["total"]) if formulas else "-",
        "%d/%d" % (cells.get("as_etalon", 0), cells["total"]) if cells else "-",
        str(len(score["leaks"])) if score else "-",
        _fmt(round(100 * facts_share(score), 1) if score else None, "%.1f%%"),
        str(score.get("placeholders", "-")) if score else "-",
        record.get("output_kind") or ("chat" if record.get("answer") else "-"),
        "ok" if record.get("opens") else "?" if record.get("opens") is None else "no",
        str(record["model"]["calls"]), _fmt(record["seconds"].get("total"))]


def comparison_markdown(before, records):
    """The task scenarios measured again: before -> after, from two sets of records."""
    def stats(runs):
        scores = [r.get("score") for r in runs]
        formulas = [s["formulas"]["percent"] for s in scores if s and "formulas" in s]
        filled = sum(1 for r in runs if (r.get("fill") or {}).get("status") == "filled")
        return {"runs": len(runs), "output": sum(1 for s in scores if s), "filled": filled,
                "grade": _median([r["grade"] for r in runs]),
                "facts": _median([100 * facts_share(s) for s in scores if s]),
                "formulas": _median(formulas),
                "assumed": sum(1 for r in runs if any(n.get("code") == "assumed_input"
                                                      for n in (r.get("fill") or {})
                                                      .get("notices") or [])),
                "calls": _median([r["model"]["calls"] for r in runs]),
                "seconds": _median([r["seconds"].get("total") for r in runs])}

    lines = ["", "## Régi → új (a megállás nélküli feladat-út)", "",
             "| Eset | Futás | Kimenet van | Kitöltött minta | Értékelés (auto) mediánja "
             "| Tények (medián %) | Képletek (medián %) | assumed_input jelzés | Hívás (medián) "
             "| Idő (s, medián) |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for case, path, _, _ in SCENARIOS:
        sid = scenario_id(case, path)
        old = [r for r in before if r["scenario"] == sid]
        new = [r for r in records if r["scenario"] == sid]
        if not old or not new:
            continue
        a, b = stats(old), stats(new)
        cell = lambda key, spec="%.0f": "%s → %s" % (_fmt(a[key], spec), _fmt(b[key], spec))
        lines.append("| %s | %d → %d | %d → %d | %d → %d | %s | %s | %s | %d → %d | %s | %s |" % (
            sid, a["runs"], b["runs"], a["output"], b["output"], a["filled"], b["filled"],
            cell("grade", "%.1f"), cell("facts"), cell("formulas"), a["assumed"], b["assumed"],
            cell("calls"), cell("seconds")))
    return lines


def summary_markdown(records, setup=None, opens=None, previous=None):
    opens = opens or {}
    for record in records:
        rel = record.get("file")
        if rel and rel.replace("\\", "/") in opens:
            record["opens"] = opens[rel.replace("\\", "/")]["opens"]
            record["pages"] = opens[rel.replace("\\", "/")]["pages"]
    lines = ["# Sablonkitöltés mérése valódi modellel (E32 S9)", ""]
    if setup:
        model = setup.get("model") or {}
        lines += ["Modell: %s (%s, num_ctx %s, think %s, hőmérséklet %s); futás/eset: %s; "
                  "indítva: %s." % (model.get("model"), model.get("url"), model.get("num_ctx"),
                                    model.get("think") or "alap", model.get("temperature"),
                                    setup.get("runs"), setup.get("started")), ""]
    by_scenario = {}
    for record in records:
        by_scenario.setdefault(record["scenario"], []).append(record)
    lines += ["| Eset | Futások | Kiinduló (tesztelő) | Mérce | Értékelés (auto) mediánja / legrosszabb "
              "| Szivárgás | Képletek | Modellhívás | Idő (s) mediánja |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for case, path, before, bar in SCENARIOS:
        sid = scenario_id(case, path)
        runs = by_scenario.get(sid) or []
        if not runs:
            continue
        grades = [r["grade"] for r in runs]
        scores = [r.get("score") for r in runs]
        formulas = [s["formulas"]["percent"] for s in scores if s and "formulas" in s]
        lines.append("| %s | %d | %s | %s | %s / %s | %s | %s | %s | %s |" % (
            sid, len(runs), before, bar, _fmt(_median(grades), "%.1f"), min(grades),
            "%d/%d futásban" % (sum(1 for s in scores if s and s["leaks"]), len(runs)),
            "%s%% (min %s%%)" % (_fmt(_median(formulas)), _fmt(min(formulas) if formulas else None))
            if formulas else "-",
            _fmt(_median([r["model"]["calls"] for r in runs])),
            _fmt(_median([r["seconds"].get("total") for r in runs]))))
    for case, path, _, _ in SCENARIOS:
        sid = scenario_id(case, path)
        runs = by_scenario.get(sid) or []
        if not runs:
            continue
        lines += ["", "## %s" % sid, "",
                  "| Futás | Értékelés | Szerkezet | Képletek | Bemenő cella (etalon) | Szivárgás "
                  "| Tények | Helyőrző | Kimenet | LibreOffice | Hívás | Idő (s) |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for record in runs:
            lines.append("| %s |" % " | ".join(_run_cells(record)))
        for record in runs:
            notes = []
            if record.get("error"):
                notes.append("hiba: %s" % record["error"])
            fill = record.get("fill") or {}
            if fill.get("status") == "fallback" or fill.get("notices"):
                notes.append("kitöltés: %s; %s" % (fill.get("status"), ", ".join(
                    n["code"] + ("(%s)" % n["reason"] if n.get("reason") else "")
                    for n in fill.get("notices") or [])))
            if record.get("suppressed"):
                notes.append("a válasz elnyomva (alaptalan szám: %s)" % record.get("ungrounded"))
            score = record.get("score") or {}
            for key in ("leaks",):
                if score.get(key):
                    notes.append("szivárgás: %s" % ", ".join(map(str, score[key])))
            for key in ("constants", "new_values", "company", "kpis"):
                if score.get(key) and score[key]["missing"]:
                    notes.append("hiányzik (%s): %s" % (key, ", ".join(map(str, score[key]["missing"]))))
            if record.get("pages"):
                notes.append("oldalszám: %s" % record["pages"])
            if score.get("formula_values"):
                notes.append("képletek értéke az etalonnal egyezik: %d/%d" % (
                    score["formula_values"]["same"], score["formula_values"]["total"]))
            if score.get("slide_titles"):
                notes.append("diacímek sorrendben: %d/%d, többlet dia: %d, folytatódia: %d, "
                             "pontosan a vázlat diái: %s (%s)" % (
                                 score["slide_titles"]["in_order"], score["slide_titles"]["total"],
                                 score["slide_titles"]["extra"],
                                 score["slide_titles"].get("continued", 0),
                                 "igen" if score["slide_titles"].get("exact") else "nem",
                                 " | ".join(score["slide_titles"]["got"])))
            if notes:
                lines.append("")
                lines.append("- futás %d: %s" % (record["run"], "; ".join(notes)))
    if previous:
        lines += comparison_markdown(previous, records)
    lines += ["", "Az értékelés (auto) a pontozó számaiból becsült 1-5: a szerkezet, a képletek és a "
              "tények közül a leggyengébb (>= 98% 5, >= 90% 4, >= 70% 3, >= 40% 2), szivárgásnál "
              "eggyel kevesebb; a végső érték a kézi átnézésé. Tények: a minta állandói, az új "
              "értékek, a cégadatok (chatben a minta címsorai és címkéi), XLSX-nél a mutatók és a "
              "bemenő cellák az etalonnal. A chat-út a RAG keresése nélkül, a fájlok teljes "
              "szövegével fut; a LibreOffice oszlop a `convert` parancs eredménye."]
    return "\n".join(lines) + "\n"


def cmd_summary(args):
    out = _out_dir(args.out)
    setup, opens = None, None
    for name in ("setup.json", "opens.json"):
        path = os.path.join(out, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                value = json.load(handle)
            if name == "setup.json":
                setup = value
            else:
                opens = value
    previous = getattr(args, "before", None) or os.path.join(out, "_elozo_v1")
    _write(os.path.join(out, "summary.md"), summary_markdown(
        load_records(out), setup, opens,
        load_records(previous) if os.path.isdir(previous) else None))
    sys.stderr.write("[template] summary: %s\n" % os.path.join(out, "summary.md"))
    return 0


def cmd_rescore(args):
    """Scores the saved outputs again against the case of --set (an etalon or a pattern
    changed since the run): the score, grade and clean of every run.json are rewritten."""
    out = _out_dir(args.out)
    count = 0
    for root, dirs, names in os.walk(out):
        dirs[:] = [name for name in dirs if not name.startswith("_")]
        if "run.json" not in names:
            continue
        path = os.path.join(root, "run.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        target = os.path.join(out, record["file"]) if record.get("file") else None
        if not target or not os.path.exists(target):
            continue
        record["score"] = template_score.score(os.path.join(args.set, record["case"]), target)
        record["grade"] = grade(record["score"], record.get("guard_ok", True))
        record["clean"] = template_score.clean(record["score"])
        _write(path, record)
        count += 1
    sys.stderr.write("[template] %d runs scored again\n" % count)
    cmd_summary(args)
    return 0


def _inside(path, parent):
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(parent)]) == \
            os.path.normcase(parent)
    except ValueError:
        return False


def _out_dir(path):
    out = os.path.abspath(path)
    repo = os.path.dirname(HERE)
    if _inside(out, repo) and not _inside(out, os.path.join(repo, "docs")) \
            and not _inside(out, os.path.join(HERE, "template_out")):
        raise SystemExit("--out must lie outside the repository, under docs/ or under "
                         "harness/template_out (git-ignored)")
    os.makedirs(out, exist_ok=True)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the scenarios, score them, write the summary")
    run.add_argument("--set", default=DEFAULT_SET, help="the generated set (template_set.py)")
    run.add_argument("--out", required=True)
    run.add_argument("--runs", type=int, default=3)
    run.add_argument("--scenarios", nargs="*", help="e.g. napi_jelentes.task jegyzokonyv.chat")
    run.add_argument("--ollama-url", default="http://127.0.0.1:18099")
    run.add_argument("--model", default="qwen3.6:35b", help="the box's model")
    run.add_argument("--num-ctx", type=int, default=65536, help="the box's num_ctx")
    run.add_argument("--think", default="off")
    run.add_argument("--temperature", type=float)
    run.add_argument("--trace", action="store_true",
                     help="a task run's prompts and replies to run-<n>/trace.json")
    run.add_argument("--ask", choices=["assume", "answer"], default="assume",
                     help="a task's question: computed with its default (assume), or the "
                          "box's path: answered with its default, the task runs again")
    run.add_argument("--deck-render-url",
                     help="the deck renderer (deck_render, loopback): a designed deck gets "
                          "the visual check (deck_vision) as on a box with a renderer")
    run.set_defaults(run=cmd_run)
    convert = sub.add_parser("convert", help="open every output in LibreOffice (docker)")
    convert.add_argument("--out", required=True)
    convert.set_defaults(run=cmd_convert)
    summary = sub.add_parser("summary", help="the summary of the runs under --out")
    summary.add_argument("--out", required=True)
    summary.add_argument("--before", help="the earlier runs to compare with "
                                          "(default <out>/_elozo_v1)")
    summary.set_defaults(run=cmd_summary)
    rescore = sub.add_parser("rescore", help="score the saved outputs again, then the summary")
    rescore.add_argument("--set", default=DEFAULT_SET, help="the generated set (template_set.py)")
    rescore.add_argument("--out", required=True)
    rescore.add_argument("--before", help="the earlier runs to compare with")
    rescore.set_defaults(run=cmd_rescore)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
