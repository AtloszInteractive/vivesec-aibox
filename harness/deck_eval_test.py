"""deck_eval.py with a mocked model and renderer: a case without a sample runs to the
box's own deck, a run is scored and drawn, and the summary sums it up. They say nothing
about the real model's decks."""
import json
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

import deck_eval as de
import deck_set
import template_eval as te
import template_set as ts

SET = tempfile.mkdtemp(prefix="deck_eval_test_")
deck_set.generate(SET)

DECK = ts.pptx([{"layout": "title", "title": "Q4 2026 sales", "lines": ["Northern Light Ltd."]},
                {"layout": "content", "title": "North leads",
                 "lines": ["Total 1939 million", "North is the strongest region"]},
                {"layout": "titleOnly", "title": "Monthly figures",
                 "table": [["Region", "Oct"], ["North", "87"]]}], "Test")
PLAN = {"version": 1, "source": "request",
        "slides": [{"kind": "cover"}, {"kind": "kpi", "kpis": 3}, {"kind": "table"}]}


class FakeRenderer:
    """A PDF of `pages` blank slides (PyMuPDF), the pictures from it."""

    def __init__(self, pages=3):
        self.pages = pages
        self.drawn = 0

    def pdf(self, data):
        fitz = de._fitz()
        doc = fitz.open()
        for _ in range(self.pages):
            doc.new_page(width=960, height=540)
        self.drawn += 1
        return doc.tobytes()

    def pictures(self, data, width=None):
        fitz = de._fitz()
        out = []
        with fitz.open(stream=self.pdf(data), filetype="pdf") as doc:
            for page in doc:
                out.append(page.get_pixmap(dpi=20).tobytes("png"))
        return out


def fake_task(status="done"):
    class Task:
        def __init__(self, request, store, description, texts, **kwargs):
            self.kwargs = kwargs

        def run(self):
            return {"status": status, "tables": [], "questions": [], "steps": [],
                    "controls": [], "lang": "English"}
    return Task


class Globals(unittest.TestCase):
    def setUp(self):
        saved = (te.SCENARIOS, te.DECK_PICTURES, te.llm.GENERATE,
                 os.environ.get("ADAPTER_STREAM"))

        def restore():
            te.SCENARIOS, te.DECK_PICTURES, te.llm.GENERATE, stream = saved
            if stream is None:
                os.environ.pop("ADAPTER_STREAM", None)
            else:
                os.environ["ADAPTER_STREAM"] = stream
        self.addCleanup(restore)
        self.out = tempfile.mkdtemp(prefix="deck_eval_out_")
        self.addCleanup(shutil.rmtree, self.out, True)


class RunTaskWithoutSampleTest(Globals):
    def test_the_own_deck_is_the_output_with_its_plan_and_visual_check(self):
        report = {}

        def check(rep, write, pictures, model):
            report.update(rep)
            rep["deck"]["vision"] = {"slides": 2, "issues": [{"problem": "crowded",
                                                              "slide": 2}], "fixed": [2]}
        te.DECK_PICTURES = lambda data, width=None: []
        deck = {"version": 1, "source": "request",
                "slides": [{"kind": "cover", "title": "Q4"},
                           {"kind": "chart", "title": "By region", "bullets": ["a"],
                            "chart": {"type": "bar"}, "notes": "say it"}]}
        with mock.patch.object(te.office_agent, "Task", fake_task()), \
                mock.patch.object(te.prose_task, "wants", return_value=False), \
                mock.patch.object(te.prose_task, "applies", return_value=False), \
                mock.patch.object(te.task_report, "describe", return_value={"title": "R"}), \
                mock.patch.object(te.deck_outline, "plan", return_value=deck), \
                mock.patch.object(te.deck_vision, "applies", return_value=True), \
                mock.patch.object(te.deck_vision, "check", check), \
                mock.patch.object(te.sample_fill, "prepare") as prepare, \
                mock.patch.object(te.office_task, "render", return_value=b"own deck"):
            record = te.run_task(SET, "en_table_plan", te.company_facts(SET))
        prepare.assert_not_called()
        self.assertEqual((record["status"], record["output_kind"], record["output"]),
                         ("done", "report", b"own deck"))
        self.assertEqual(record["deck_vision"]["fixed"], [2])
        self.assertEqual(record["deck_plan"]["slides"][1],
                         {"kind": "chart", "title": "By region", "bullets": 1, "kpis": 0,
                          "chart": "bar", "table": False, "columns": 0, "notes": True})
        self.assertEqual(report["deck"]["source"], "request")


class RunAndSummaryTest(Globals):
    def fake_run_task(self, set_dir, case_id, facts, model=None, answer=False):
        return {"status": "done", "output_kind": "report", "output": DECK, "error": None,
                "format": "pptx", "seconds": {"total": 12.0},
                "model": {"calls": 4}, "deck_plan": PLAN}

    def run_cmd(self, renderer):
        args = types.SimpleNamespace(
            set=SET, out=self.out, runs=2, scenarios=["en_table_plan"],
            ollama_url="http://x", model="m", num_ctx=8192, think="off", temperature=None,
            trace=False, no_vision=False, before=None, soffice=None, deck_render_url=None)
        model = {"model": "m", "url": "http://x", "num_ctx": 8192, "think": "off"}
        with mock.patch.object(te, "run_task", self.fake_run_task), \
                mock.patch.object(de.usecase_engine, "configure_model", return_value=model), \
                mock.patch.object(de, "renderer_of", return_value=renderer):
            self.assertEqual(de.cmd_run(args), 0)
        return args

    def record(self, run):
        path = os.path.join(self.out, "en_table_plan.task", "run-%d" % run, "run.json")
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_the_runs_are_scored_drawn_and_summed_up(self):
        renderer = FakeRenderer()
        self.run_cmd(renderer)
        record = self.record(2)
        self.assertEqual(record["deck_score"]["slides"], 3)
        self.assertTrue(record["deck_score"]["kpi"])
        self.assertIn("missing", record["deck_problems"])  # the case wants a chart
        self.assertLess(record["deck_grade"], 5)
        folder = os.path.join(self.out, "en_table_plan.task", "run-2")
        for name in ("output.pptx", "output.pdf", "sheet.png"):
            self.assertTrue(os.path.exists(os.path.join(folder, name)), name)
        with open(os.path.join(self.out, "setup.json"), encoding="utf-8") as handle:
            setup = json.load(handle)
        self.assertEqual((setup["renderer"], setup["vision"]), ("FakeRenderer", True))
        with open(os.path.join(self.out, "summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("| en_table_plan |", summary)
        self.assertIn("hiányzik: chart", summary)
        self.assertIn("en_table_plan.task/run-1/sheet.png", summary)

    def test_without_a_renderer_the_deck_is_still_scored(self):
        self.run_cmd(None)
        record = self.record(1)
        self.assertEqual(record["deck_score"]["slides"], 3)
        self.assertEqual(record["deck_score"]["overflow"], [])
        self.assertFalse(os.path.exists(os.path.join(self.out, "en_table_plan.task", "run-1",
                                                     "sheet.png")))

    def test_rescore_and_a_comparison_with_an_earlier_measurement(self):
        args = self.run_cmd(None)
        before = tempfile.mkdtemp(prefix="deck_eval_before_")
        self.addCleanup(shutil.rmtree, before, True)
        shutil.copytree(self.out, before, dirs_exist_ok=True)
        args.before = before
        with mock.patch.object(de, "renderer_of", return_value=FakeRenderer()):
            self.assertEqual(de.cmd_rescore(args), 0)
        self.assertTrue(os.path.exists(os.path.join(self.out, "en_table_plan.task", "run-1",
                                                    "sheet.png")))
        with open(os.path.join(self.out, "summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("## Előző mérés → most", summary)

    def test_a_run_without_output_is_the_lowest_grade(self):
        record = de.score_run(SET, self.out, {"scenario": "x.task", "run": 1,
                                              "case": "en_table_plan"})
        self.assertEqual((record["deck_problems"], record["deck_grade"]), (["no_output"], 1))


class ScenariosTest(unittest.TestCase):
    def test_the_cases_come_in_the_set_order(self):
        self.assertEqual([c for c, _, _, _ in de.scenarios(SET)],
                         [case_id for case_id, _ in deck_set.CASES])


if __name__ == "__main__":
    unittest.main()
