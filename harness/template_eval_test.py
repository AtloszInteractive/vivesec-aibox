"""template_eval.py with a mocked model: the orchestration, the chat scoring, the
grade and the summary. They say nothing about a real model's answers."""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

import template_eval as te
import template_score
import template_set

SET = tempfile.mkdtemp(prefix="template_eval_test_")
template_set.generate(SET)
FACTS = te.company_facts(SET)


def etalon_markdown(case_id):
    """The case's etalon as the markdown a model would answer."""
    case = template_score.load_case(os.path.join(SET, case_id))
    read = template_score.read_docx(template_score._files(
        os.path.join(SET, case_id, *case["etalon"].split("/"))))
    lines = []
    for kind, text in read["items"]:
        if kind in ("h1", "h2", "h3"):
            lines.append("# " + text)
        elif kind.startswith("tbl"):
            cells = text.split(" | ")
            width = int(kind.split(":")[1])
            rows = [cells[i:i + width] for i in range(0, len(cells), width)]
            lines += ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
            lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
        elif kind == "li":
            lines.append("- " + text)
        else:
            lines.append(text)
        lines.append("")
    return "\n".join(lines)


class ChatScoreTest(unittest.TestCase):
    case_dir = os.path.join(SET, "jegyzokonyv")

    def test_the_etalon_as_an_answer_scores_clean(self):
        score = te.score_chat(self.case_dir, etalon_markdown("jegyzokonyv") + " [#1]")
        self.assertEqual(score["leaks"], [])
        self.assertEqual(score["headings"]["found"], score["headings"]["total"])
        self.assertEqual(score["labels"]["found"], score["labels"]["total"])
        self.assertEqual(score["new_values"]["found"], score["new_values"]["total"])
        self.assertGreaterEqual(score["structure"], 95)
        self.assertEqual(te.grade(score), 5)

    def test_the_old_period_leaks_and_a_flat_answer_loses_the_structure(self):
        sample = template_score.read_docx(template_score._files(os.path.join(
            self.case_dir, "minta", "Jegyzokonyv_2026-11-19.docx")))
        flat = " ".join(text for _, text in sample["items"])
        score = te.score_chat(self.case_dir, flat)
        self.assertTrue(score["leaks"])
        self.assertLess(score["structure"], 50)
        self.assertEqual(te.grade(score), 1)

    def test_markdown_escapes_do_not_hide_a_constant(self):
        score = te.score_chat(self.case_dir, "\\_" * 22 + " jegyzőkönyvvezető\n\nHitelesítette: " + "\\_" * 22)
        self.assertEqual(score["constants"]["found"], 2)

    def test_the_block_kinds_of_an_answer(self):
        text = "# Cím\n\nSor\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n- x\n- y\n1. z\n"
        self.assertEqual(te.answer_kinds(text), ["h", "p", "tbl", "li"])


class GradeTest(unittest.TestCase):
    def result(self, **kwargs):
        base = {"structure": 100.0, "leaks": [], "constants": {"found": 3, "total": 3},
                "new_values": {"found": 4, "total": 4}, "company": {"found": 0, "total": 0},
                "placeholders": 0}
        base.update(kwargs)
        return base

    def test_the_weakest_measure_and_the_leak_decide(self):
        self.assertEqual(te.grade(self.result()), 5)
        self.assertEqual(te.grade(self.result(structure=92.0)), 4)
        self.assertEqual(te.grade(self.result(structure=75.0)), 3)
        self.assertEqual(te.grade(self.result(leaks=["142"])), 4)
        self.assertEqual(te.grade(self.result(), opens=False), 1)
        self.assertEqual(te.grade(self.result(formulas={"kept": 1, "total": 4, "percent": 25.0})), 1)
        self.assertEqual(te.grade(None), 1)


class MeteredTest(unittest.TestCase):
    def test_calls_are_counted_by_phase_and_errors_are_kept(self):
        replies = [{"content": "{}", "tokens": 3}, RuntimeError("down")]

        def inner(*args, **kwargs):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        model = te.Metered(inner)
        model("s", "u")
        model.phase = "fill"
        with self.assertRaises(RuntimeError):
            model("s", "u")
        summary = te.calls_summary(model.calls)
        self.assertEqual((summary["calls"], summary["errors"]), (2, 1))
        self.assertEqual(sorted(summary["phases"]), ["agent", "fill"])
        self.assertIsNone(model.trace)

    def test_a_trace_keeps_the_prompts_and_replies(self):
        replies = [{"content": "{\"a\": 1}"}, RuntimeError("down")]

        def inner(*args, **kwargs):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        model = te.Metered(inner, trace=True)
        model("rendszer", "kérés", history=None)
        model.phase = "fill"
        with self.assertRaises(RuntimeError):
            model("rendszer 2", "kérés 2", history=[{"role": "user", "content": "x"}])
        self.assertEqual([(t["phase"], t["system"], t["user"], t["reply"]) for t in model.trace],
                         [("agent", "rendszer", "kérés", "{\"a\": 1}"),
                          ("fill", "rendszer 2", "kérés 2", None)])


class RunChatTest(unittest.TestCase):
    def run_chat(self, answer, suppress=False):
        seen = {}

        def generate(question, contexts, **kwargs):
            seen.update(kwargs, contexts=contexts)
            return answer, "fake"

        conf = {"score": 90, "band": "green", "suppress": suppress,
                "components": {"context_adherence": {"ungrounded": ["99"]}}}
        with mock.patch.object(te.llm, "generate", generate), \
                mock.patch.object(te.confidence, "score", return_value=conf):
            return te.run_chat(SET, "szallitoi_szerzodes", FACTS, 4096), seen

    def test_the_sample_is_read_whole_and_the_profile_is_a_citable_source(self):
        record, seen = self.run_chat("Szerződés")
        self.assertEqual((seen["task"], seen["num_ctx"]), ("sample", 4096))
        self.assertTrue(seen["sample"].endswith("Szallitoi_keretszerzodes_minta.docx"))
        origins = [c.get("origin") for c in seen["contexts"]]
        self.assertEqual(origins[-1], "company-profile")
        self.assertEqual(seen["contexts"][0]["chunk_id"], "whole")
        self.assertIn("29876543-2-41", seen["contexts"][-1]["text"])
        self.assertEqual((record["status"], record["suppressed"]), ("done", False))

    def test_a_suppressed_answer_is_the_refusal_the_user_would_get(self):
        record, _ = self.run_chat("A 99 nap", suppress=True)
        self.assertTrue(record["suppressed"])
        self.assertEqual(record["suppressed_answer"], "A 99 nap")
        self.assertNotIn("99", record["answer"])

    def test_no_answer_is_an_empty_run(self):
        record, _ = self.run_chat(None)
        self.assertEqual(record["status"], "empty")


class RunTaskTest(unittest.TestCase):
    def fake_task(self, status):
        class Task:
            def __init__(self, request, store, description, texts, **kwargs):
                self.kwargs = kwargs

            def run(self):
                return {"status": status, "tables": [], "questions": [], "steps": [],
                        "controls": [], "lang": "Hungarian"}
        return Task

    def run_task(self, status="done", fill=None, written=b"filled"):
        with mock.patch.object(te.office_agent, "Task", self.fake_task(status)), \
                mock.patch.object(te.task_report, "describe", return_value={"title": "R"}), \
                mock.patch.object(te.sample_fill, "prepare", return_value=fill), \
                mock.patch.object(te.sample_fill, "write", return_value=written), \
                mock.patch.object(te.office_task, "render", return_value=b"own report"):
            return te.run_task(SET, "napi_jelentes", FACTS)

    def test_a_filled_sample_is_the_output(self):
        record = self.run_task(fill={"status": "filled", "plan": {}, "notices": [],
                                     "sample": {}, "format": "docx", "controls": [],
                                     "summary": {}})
        self.assertEqual((record["status"], record["output_kind"], record["output"]),
                         ("done", "template", b"filled"))
        self.assertIsNone(record["error"])
        self.assertNotIn("plan", record["fill"])

    def test_a_fallback_saves_the_own_report(self):
        record = self.run_task(fill={"status": "fallback", "plan": None, "sample": {},
                                     "notices": [{"code": "template_fallback"}],
                                     "format": "docx", "controls": [], "summary": {}})
        self.assertEqual((record["output_kind"], record["output"]), ("report", b"own report"))

    def test_a_task_that_gave_no_figures_has_no_output(self):
        record = self.run_task(status="failed")
        self.assertIsNone(record["output"])
        self.assertTrue(record["error"])

    def test_the_deck_the_outline_plans_goes_into_the_report(self):
        seen = {}

        def prepare(sample, raw, inputs, model, conf):
            seen["report"] = inputs.report
            return {"status": "fallback", "plan": None, "sample": {}, "notices": [],
                    "format": "docx", "controls": [], "summary": {}}
        with mock.patch.object(te.deck_outline, "plan", return_value={"slides": [1]}) as plan, \
                mock.patch.object(te.office_agent, "Task", self.fake_task("done")), \
                mock.patch.object(te.task_report, "describe", return_value={"title": "R"}), \
                mock.patch.object(te.sample_fill, "prepare", prepare), \
                mock.patch.object(te.office_task, "render", return_value=b"x"):
            record = te.run_task(SET, "napi_jelentes", FACTS)
        self.assertEqual(seen["report"]["deck"], {"slides": [1]})
        self.assertTrue(record["deck"])
        self.assertEqual(plan.call_args.kwargs["sample"].rsplit("/", 1)[-1],
                         "Napi_jelentes_minta_2026-12-02.docx")

    def test_the_data_folder_alone_is_the_pack_and_the_sample_stays_out(self):
        record = self.run_task(fill={"status": "fallback", "plan": None, "sample": {},
                                     "notices": [], "format": "docx", "controls": [],
                                     "summary": {}})
        files = [path.rsplit("/", 1)[-1] for path in record["pack"]["files"]]
        self.assertEqual(sorted(files), ["jegyzet_2026-12-03.txt", "napi_rendelesek_2026-12-03.csv"])


class RunScenarioAndSummaryTest(unittest.TestCase):
    def test_the_task_runs_with_its_sample_so_a_missing_input_does_not_stop_it(self):
        seen = {}

        class Task:
            def __init__(self, request, store, description, texts, **kwargs):
                seen.update(kwargs, description=description)

            def run(self):
                return {"status": "failed", "error": {"message": "x"}, "questions": []}

        with mock.patch.object(te.office_agent, "Task", Task):
            te.run_task(SET, "napi_jelentes", FACTS)
        self.assertTrue(seen["sample"])
        self.assertIn('SAMPLE FILE "Napi_jelentes_minta_2026-12-02.docx"', seen["description"])

    def test_the_comparison_sets_the_old_runs_beside_the_new(self):
        def record(output, filled, grade, assumed=False):
            notices = [{"code": "assumed_input"}] if assumed else []
            return {"scenario": "napi_jelentes.task", "run": 1, "grade": grade,
                    "score": {"structure": 100.0, "leaks": [], "constants": {"found": 3, "total": 3},
                              "new_values": {"found": 3, "total": 3},
                              "company": {"found": 0, "total": 0}} if output else None,
                    "fill": {"status": "filled" if filled else "fallback", "notices": notices},
                    "model": {"calls": 5}, "seconds": {"total": 10.0}}

        text = "\n".join(te.comparison_markdown([record(False, False, 1)],
                                                [record(True, True, 4, assumed=True)]))
        self.assertIn("| napi_jelentes.task | 1 → 1 | 0 → 1 | 0 → 1 | 1.0 → 4.0 |", text)
        self.assertIn("| 0 → 1 |", text)

    def test_the_etalon_as_the_output_is_a_clean_run_and_summarised(self):
        case_dir = os.path.join(SET, "napi_jelentes")
        with open(os.path.join(case_dir, "etalon", "Napi_jelentes_2026-12-03.docx"), "rb") as h:
            etalon = h.read()
        record = {"status": "done", "output_kind": "template", "output": etalon, "error": None,
                  "format": "docx", "seconds": {"total": 1.0},
                  "model": {"calls": 3, "seconds": 1.0, "phases": {}, "errors": 0},
                  "model_calls": []}
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(te, "run_task", return_value=record):
            run = te.run_scenario(SET, out, "napi_jelentes", "task", 1, FACTS, 4096)
            self.assertEqual((run["grade"], run["clean"], run["guard_ok"]), (5, True, True))
            self.assertTrue(os.path.exists(os.path.join(out, "napi_jelentes.task", "run-1",
                                                        "output.txt")))
            text = te.summary_markdown(te.load_records(out), {"model": {"model": "m"}, "runs": 1})
        self.assertIn("| napi_jelentes.task | 1 | sablonkövetés 1 |", text)
        self.assertIn("## napi_jelentes.task", text)
        self.assertNotIn("jegyzokonyv.chat", text)

    def test_rescore_rewrites_the_scores_of_the_saved_runs(self):
        case_dir = os.path.join(SET, "napi_jelentes")
        with open(os.path.join(case_dir, "etalon", "Napi_jelentes_2026-12-03.docx"), "rb") as h:
            etalon = h.read()
        with tempfile.TemporaryDirectory() as out:
            folder = os.path.join(out, "napi_jelentes.task", "run-1")
            os.makedirs(folder)
            with open(os.path.join(folder, "output.docx"), "wb") as handle:
                handle.write(etalon)
            record = {"scenario": "napi_jelentes.task", "case": "napi_jelentes", "run": 1,
                      "file": "napi_jelentes.task/run-1/output.docx", "score": None, "grade": 1,
                      "guard_ok": True, "seconds": {"total": 1.0},
                      "model": {"calls": 1, "seconds": 1.0, "phases": {}, "errors": 0}}
            te._write(os.path.join(folder, "run.json"), record)
            te.cmd_rescore(types.SimpleNamespace(out=out, set=SET, before=None))
            (run,) = te.load_records(out)
            self.assertEqual((run["grade"], run["clean"]), (5, True))

    def test_the_output_must_lie_outside_the_repository_or_under_docs(self):
        with self.assertRaises(SystemExit):
            te._out_dir(os.path.join(te.HERE, "somewhere"))
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(te._out_dir(out), os.path.abspath(out))


if __name__ == "__main__":
    unittest.main()
