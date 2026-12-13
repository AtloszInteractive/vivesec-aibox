"""Tests of the use case evaluation: synthetic data only, no box, no test set."""
import argparse
import base64
import json
import os
import tempfile
import unittest
from unittest import mock

import usecase_eval
import usecase_score as us
import usecase_set
from usecase_box import BoxClient, BoxError, TokenCommand

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None

try:
    import usecase_pack
except ImportError:  # pragma: no cover -- the extractor's packages are missing
    usecase_pack = None


def values(text):
    return [n.values[0] for n in us.numbers(text)]


class NumbersTest(unittest.TestCase):
    def test_grouping_decimal_comma_percent_and_minus_sign(self):
        found = us.numbers("Változás: \u22127\u00a0399\u00a0034 Ft, 93,7 %, 1.234,5")
        self.assertEqual([n.values[0] for n in found], [-7399034.0, 93.7, 1234.5])
        self.assertEqual([n.percent for n in found], [False, True, False])

    def test_codes_and_dates_are_not_figures(self):
        self.assertEqual(values("TI-09011, 2026-12-01, 12 2026"), [12.0, 2026.0])
        self.assertEqual(us.identifiers("TI-09011 és ti-09011, 2026-12-01, a 2025-ös ár"),
                         ["ti-09011", "2026-12-01"])

    def test_one_separator_before_three_digits_reads_both_ways(self):
        self.assertEqual(us.numbers("172.000")[0].values, (172.0, 172000.0))

    def test_tolerance_follows_the_kind_of_figure(self):
        number = lambda text: us.numbers(text)[0]
        self.assertTrue(us.same_number(number("10 508 918"), number("10508919")))
        self.assertFalse(us.same_number(number("10 508 918"), number("10508920")))
        self.assertTrue(us.same_number(number("567"), number("568"), "Change HUF"))
        self.assertFalse(us.same_number(number("34"), number("35"), "Count"))
        self.assertTrue(us.same_number(number("93.7%"), number("0,9375")))
        self.assertFalse(us.same_number(number("93.7%"), number("93,9 %")))


ITEMS = us.EtalonSheet("Items", ["Item", "Site", "Change HUF", "Share", "Type"], [
    ["AB-001", "North", 10508918, "93.7%", "PRICE"],
    ["AB-002", "South", "-7 399 034", "1.3%", "VOLUME"],
    ["AB-003", "North", 567, "50.0%", "PRICE"],
])


class TableScoreTest(unittest.TestCase):
    def test_rows_are_found_by_key_and_cells_compared_by_value(self):
        answer = "\n".join([
            "Az eltérések:", "",
            "| Kód | Hatás | Összeg | Arány | Telephely |",
            "|---|---|---:|---|---|",
            "| **AB-001** | price | 10 508 919 Ft | 0,937 | North |",
            "| AB-002 | volume | \u22127 399 036 | 1,3% | South |",
        ])
        score = us.score_sheet(ITEMS, us.result_from(answer))
        self.assertEqual((score.rows, score.rows_found, score.missing), (3, 2, ["ab-003"]))
        # AB-002's amount is off by two forints
        self.assertEqual((score.cells, score.cells_ok, score.extra_rows), (12, 7, 0))
        # of them the figures: amount and share of each row
        self.assertEqual((score.number_cells, score.number_cells_ok), (6, 3))

    def test_a_line_of_text_can_carry_a_row_with_a_two_column_key(self):
        sheet = us.EtalonSheet("OEE", ["Machine", "Shift", "OEE"],
                               [["M5", "DE", "77.7%"], ["M5", "DU", "77.6%"]])
        self.assertEqual(us.key_columns(sheet), [0, 1])
        score = us.score_sheet(sheet, us.result_from("- M5 DU műszak: OEE 77,65 %\n- M5 DE: 80%"))
        self.assertEqual((score.rows_found, score.cells_ok, score.extra_rows), (2, 1, None))

    def test_rows_the_etalon_does_not_have_are_counted_in_the_closest_table(self):
        result = us.result_from({"text": "", "tables": [
            {"name": "all", "columns": ["Item", "Site"],
             "rows": [["AB-00%d" % i, "North"] for i in range(1, 9)]},
            {"name": "exceptions", "columns": ["Item", "Amount"],
             "rows": [{"Item": "AB-001", "Amount": 10508918}, {"Item": "AB-002", "Amount": 1},
                      {"Item": "AB-003", "Amount": 567}, {"Item": "AB-777", "Amount": 5}]}]})
        score = us.score_sheet(ITEMS, result)
        self.assertEqual((score.rows_found, score.extra_rows), (3, 1))

    def test_a_number_in_front_does_not_name_a_row(self):
        sheet = us.EtalonSheet("Rank", ["Place", "Offer", "TCO"],
                               [[1, "B - CastPro Zrt.", "34 512 192"], [2, "A - AluForm Kft.", "35 053 973"]])
        self.assertEqual(us.key_columns(sheet), [1])
        score = us.score_sheet(sheet, us.result_from("| Ajánlat | TCO |\n|--|--|\n| CastPro Zrt. | 34512192 |"))
        self.assertEqual((score.rows_found, score.cells_ok), (1, 1))


class ChecksTest(unittest.TestCase):
    def test_a_finding_is_covered_only_with_all_its_codes_and_figures(self):
        result = us.result_from("IR-09013 kétszer szerepel (172.000 HUF). TI-08002 ára magasabb.")
        checks = us.score_checks(["Pontos duplikáció: IR-09013, 172 000",
                                  "A kockázatos kikötés jelölve",
                                  "PO nélküli számla: LO-10999",
                                  "Árhiba: TI-08002 és TI-08003"], result)
        self.assertEqual([c.status for c in checks], ["covered", "manual", "missing", "partial"])
        self.assertEqual(checks[3].missing, ["ti-08003"])


@unittest.skipIf(openpyxl is None, "openpyxl is not installed")
class SetTest(unittest.TestCase):
    def test_a_set_is_read_from_its_index_and_folders(self):
        with tempfile.TemporaryDirectory() as base:
            index, root = usecase_set.SETS["v2"]
            book = openpyxl.Workbook()
            book.active.append(["UC", "Name", "Files", "Prompt"])
            book.active.append(["UC01", "Invoices", 1, "Match the invoices."])
            findings = book.create_sheet("checks")
            findings.append(["UC", "#", "Finding", "Result"])
            findings.append(["UC01", 1, "Duplicate: X-1", None])
            findings.append(["UC01", 2, "Total 1 200", None])
            book.save(os.path.join(base, index))
            folder = os.path.join(base, root, "UC01_invoices_v2")
            os.makedirs(os.path.join(folder, "forras"))
            os.makedirs(os.path.join(folder, "elvart_eredmeny"))
            with open(os.path.join(folder, "forras", "invoices.csv"), "w") as handle:
                handle.write("a;b\n")
            tables = openpyxl.Workbook()
            tables.active.title = "Exceptions"
            tables.active.append(["Invoice", "HUF"])
            tables.active.append(["X-1", 1200])
            tables.save(os.path.join(folder, "elvart_eredmeny", "UC01_elvart_eredmeny_tablak.xlsx"))

            case, = usecase_set.load_set("v2", base)
            self.assertEqual((case.case_id, case.prompt), ("v2-UC01", "Match the invoices."))
            self.assertEqual(case.checks, ["Duplicate: X-1", "Total 1 200"])
            self.assertEqual([os.path.basename(p) for p in case.sources], ["invoices.csv"])
            sheet, = usecase_set.etalon_sheets(case.tables_path)
            self.assertEqual((sheet.name, sheet.header, sheet.rows),
                             ("Exceptions", ["Invoice", "HUF"], [["X-1", 1200]]))


class ScriptedBox(BoxClient):
    """A BoxClient whose HTTP calls are answered from a script."""

    def __init__(self, answers):
        ticks = iter(range(10 ** 6))
        super().__init__("http://box", "eval", "/storage/drives/eval", token=lambda: "tok",
                         sleep=lambda seconds: None, clock=lambda: float(next(ticks)))
        self.answers, self.calls = list(answers), []

    def _call(self, method, path, body=None, headers=None, timeout=None):
        self.calls.append((method, path, body, dict(self._headers(), **(headers or {}))))
        return self.answers.pop(0)


class BoxTest(unittest.TestCase):
    def test_an_upload_names_its_target_in_a_header_and_is_followed_until_indexed(self):
        box = ScriptedBox([
            (202, {"ok": True, "upload": {"id": "u1", "status": "queued"}}),
            (200, {"uploads": [{"id": "u1", "status": "indexing"}, {"id": "other", "status": "failed"}]}),
            (200, {"uploads": [{"id": "u1", "status": "indexed", "chunks": 3}]}),
        ])
        path = "/storage/drives/eval/usecase-eval/v2-UC01/számla export.xlsx"
        upload_id = box.upload(path, b"data")
        headers = box.calls[0][3]
        self.assertEqual(headers["X-Store-Path"],
                         "/storage/drives/eval/usecase-eval/v2-UC01/sz%C3%A1mla%20export.xlsx")
        self.assertEqual((headers["VVS-User"], headers["VVS-Identity"]), ("eval", "tok"))
        self.assertEqual(base64.urlsafe_b64decode(headers["VVS-Drive"]).decode(), "/storage/drives/eval/")
        records = box.wait_uploads({upload_id: path}, timeout=60)
        self.assertEqual(records, {path: {"id": "u1", "status": "indexed", "chunks": 3}})

    def test_an_upload_still_on_its_way_at_the_deadline_reads_timeout(self):
        box = ScriptedBox([(200, {"uploads": [{"id": "u1", "status": "indexing"}]})] * 3)
        records = box.wait_uploads({"u1": "/p"}, timeout=1)
        self.assertEqual(records["/p"]["status"], "timeout")

    def test_a_question_past_its_budget_is_cancelled(self):
        box = ScriptedBox([(202, {"job_id": "j1"}), (200, {"status": "pending"}),
                           (200, {"status": "pending"}), (200, {"ok": True})])
        answer, _ = box.ask("q", "hu", "c1", budget=2)
        self.assertEqual(answer["error"], "answer budget exhausted")
        self.assertEqual(box.calls[-1][1], "/api/v1/ui/jobs/cancel")
        self.assertEqual(json.loads(box.calls[0][2]), {"query": "q", "lang": "Hungarian", "conversation_id": "c1"})

    def test_the_language_goes_to_the_box_as_a_name(self):
        from usecase_box import answer_language, language_argument
        self.assertEqual([answer_language(v) for v in ("hu", "EN", "de", "da", "Hungarian", "german")],
                         ["Hungarian", "English", "German", "Danish", "Hungarian", "German"])
        self.assertIsNone(answer_language(None))
        self.assertIsNone(answer_language(""))
        with self.assertRaisesRegex(BoxError, "unknown language 'xx'"):
            answer_language("xx")
        with self.assertRaises(argparse.ArgumentTypeError):
            language_argument("fr")
        box = ScriptedBox([(202, {"job_id": "j1"}), (200, {"status": "done"})])
        box.ask("q", "de", None, budget=2)
        self.assertEqual(json.loads(box.calls[0][2]), {"query": "q", "lang": "German"})

    def test_a_refusal_is_an_error_with_the_box_s_reason(self):
        box = ScriptedBox([(403, {"ok": False, "error": "not_allowed"})])
        with self.assertRaisesRegex(BoxError, "not_allowed"):
            box.mkdir("/storage/drives/eval/x")

    def test_suggest_sends_force_and_a_gone_proposal_is_dismissed_quietly(self):
        box = ScriptedBox([(200, {"ok": True, "kind": "task"}),
                           (404, {"ok": False, "error": "unknown proposal_id"})])
        self.assertEqual(box.suggest("q", "hu", force=True)["kind"], "task")
        box.dismiss("p1")
        self.assertEqual(json.loads(box.calls[0][2]), {"query": "q", "force": True, "lang": "Hungarian"})
        self.assertEqual(box.calls[1][1], "/api/v1/ui/task/dismiss")

    def test_the_token_command_runs_again_only_near_the_expiry(self):
        def token(exp):
            claims = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
            return "h.%s.s\n" % claims

        now, runs = [1000.0], []
        source = TokenCommand("mint", run=lambda command: runs.append(command) or token(now[0] + 300),
                              clock=lambda: now[0])
        first = source()
        now[0] += 200
        self.assertEqual(source(), first)
        now[0] += 80        # 20 seconds left
        self.assertNotEqual(source(), first)
        self.assertEqual(runs, ["mint", "mint"])


class FakeBox:
    room = "/storage/drives/eval"

    def __init__(self, fail_ask=False):
        self.steps, self.fail_ask = [], fail_ask

    def mkdir(self, path):
        self.steps.append(("mkdir", path))

    def upload(self, path, data):
        self.steps.append(("upload", path))
        return "u%d" % len(self.steps)

    def wait_uploads(self, ids, timeout):
        return {path: {"status": "indexed" if path.endswith("a.txt") else "stored"}
                for path in ids.values()}

    def new_conversation(self, title):
        return "c1"

    def ask(self, query, lang, conversation, budget):
        if self.fail_ask:
            raise BoxError("ask: user access locked")
        return {"ok": True, "answer": "| Item | HUF |\n|--|--|\n| X-1 | 1 200 |"}, 12.5

    def delete_conversation(self, conversation):
        self.steps.append(("thread", conversation))

    def delete(self, path):
        self.steps.append(("delete", path))


class RunCaseTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        sources = []
        for name in ("a.txt", "b.bin"):
            sources.append(os.path.join(self.folder.name, name))
            with open(sources[-1], "w") as handle:
                handle.write("x")
        self.case = usecase_set.UseCase("v2", "UC01", "Invoices", "Match.", sources,
                                        checks=["Duplicate: X-1, 1 200"])

    def test_a_case_is_uploaded_asked_scored_and_removed(self):
        box = FakeBox()
        record = usecase_eval.run_case(box, self.case)
        remote = "/storage/drives/eval/usecase-eval/v2-UC01"
        self.assertEqual(box.steps, [("mkdir", remote), ("upload", remote + "/a.txt"),
                                     ("upload", remote + "/b.bin"), ("thread", "c1"),
                                     ("delete", remote)])
        self.assertEqual(record["not_indexed"], [remote + "/b.bin"])
        score = usecase_eval.score_record(self.case, record)
        self.assertEqual((score["ok"], score["seconds"], score["not_indexed"]), (True, 12.5, 1))
        self.assertEqual(score["checks"]["covered"], 1)
        self.assertIn("| v2-UC01 | - | - | 1/1 |", usecase_eval.summary_markdown([score]))

    def test_the_folder_is_removed_when_the_question_fails(self):
        box = FakeBox(fail_ask=True)
        record = usecase_eval.run_case(box, self.case)
        self.assertEqual(box.steps[-2:], [("thread", "c1"), ("delete", box.room + "/usecase-eval/v2-UC01")])
        score = usecase_eval.score_record(self.case, record)
        self.assertEqual((score["ok"], score["error"], score["checks"]["covered"]),
                         (False, "ask: user access locked", 0))


@unittest.skipIf(usecase_pack is None, "the extractor cannot be imported")
class PackTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.TemporaryDirectory()
        self.addCleanup(self.base.cleanup)
        self.folder = os.path.join(self.base.name, "UC01_invoices_v2")
        files = {"forras/invoices.csv": "Invoice;HUF\nX-1;1200\nX-2;300\n",
                 "forras/notes.txt": "Duplicates are paid once.",
                 "forras/photo.png": "png",
                 "elvart_eredmeny/UC01_elvart_eredmeny.docx": "not a docx",
                 "../UC02_other_v2/forras/other.csv": "a;b\n1;2\n"}
        for name, text in files.items():
            path = os.path.normpath(os.path.join(self.folder, name))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        sources = [os.path.join(self.folder, "forras", name)
                   for name in ("invoices.csv", "notes.txt", "photo.png")]
        self.case = usecase_set.UseCase("v2", "UC01", "Invoices", "Match.", sources,
                                        folder=self.folder)

    def test_the_readable_types_follow_the_extractor(self):
        self.assertEqual(usecase_pack.workpack.READABLE_EXTENSIONS,
                         usecase_pack.document_extract.SUPPORTED_EXTS)

    def test_a_case_pack_holds_its_sources_and_leaves_the_expected_results_out(self):
        record, description = usecase_pack.pack_record(self.case)
        self.assertTrue(record["ok"], record)
        pack = record["pack"]
        root = "/storage/drives/usecase-v2/UC01_invoices_v2"
        self.assertEqual([(f["path"], f["status"]) for f in pack["files"]],
                         [(root + "/forras/invoices.csv", "ready"),
                          (root + "/forras/notes.txt", "ready"),
                          (root + "/forras/photo.png", "unreadable")])
        self.assertEqual(pack["skipped"], [{"path": root + "/elvart_eredmeny/UC01_elvart_eredmeny"
                                                    ".docx", "reason": "result_folder"}])
        self.assertEqual(pack["rows"], 2)
        self.assertIn("TABLE invoices (2 rows; invoices.csv)", description)
        self.assertIn("TEXT 25 characters: Duplicates are paid once.", description)
        self.assertIn("| v2-UC01 | 3 | photo.png (unsupported file type) | 1 | 2 |",
                      usecase_pack.summary_markdown([record]))

    def test_a_file_that_is_no_source_fails_the_check(self):
        with open(os.path.join(self.folder, "readme.txt"), "w") as handle:
            handle.write("about the case")
        record, _ = usecase_pack.pack_record(self.case)
        self.assertFalse(record["ok"])
        self.assertEqual(record["check"], {
            "extra": ["/storage/drives/usecase-v2/UC01_invoices_v2/readme.txt"], "missing": []})

    def test_a_pack_over_the_limits_is_an_error_not_a_partial_pack(self):
        record, description = usecase_pack.pack_record(
            self.case, limits=usecase_pack.workpack.Limits(max_rows=1))
        self.assertIsNone(description)
        self.assertEqual((record["ok"], record["error"]["error"]), (False, "too_many_rows"))
        self.assertIn("| v2-UC01 | - |", usecase_pack.summary_markdown([record]))


try:
    import usecase_engine
except ImportError:  # pragma: no cover
    usecase_engine = None


@unittest.skipIf(usecase_engine is None, "the agent cannot be imported")
class EngineTest(unittest.TestCase):
    setUp = PackTest.setUp

    def test_the_agent_runs_on_the_case_pack_and_is_scored_against_the_etalon(self):
        replies = [json.dumps({"items": [
                       {"kind": "rule", "name": "duplicates", "quote": "Duplicates are paid once.",
                        "document": "nincs.docx"},
                       {"kind": "rule", "name": "invented", "quote": "Every invoice is paid."}]}),
                   json.dumps({"methods": [], "why": "none fits"}),
                   json.dumps({"summary": "Invoices.", "methods": ["invoice_match"], "steps": [
                       {"name": "lista", "task": "all invoices", "uses": ["invoices"],
                        "output": True, "title": "Számlák"}]}),
                   json.dumps({"sql": "SELECT invoice AS Invoice, huf AS HUF FROM invoices"})]
        prompts = []

        def model(system, user, history=None, num_predict=None, timeout=None):
            prompts.append(user)
            return {"content": replies.pop(0), "tokens": 7}

        record = usecase_engine.run_case(self.case, model=model)
        self.assertTrue(record["ok"], record)
        self.assertEqual(record["result"]["tables"][0]["rows"], [["X-1", 1200], ["X-2", 300]])
        self.assertIn("Duplicates are paid once.", prompts[0])
        self.assertIn("METHOD LIBRARY:\n- ", prompts[1])
        self.assertIn("TABLE document_rules (1 rows", prompts[2])
        self.assertTrue(usecase_engine.llm.__file__.startswith(usecase_pack.ADAPTER))

        etalon = [us.EtalonSheet("Számlák", ["Invoice", "HUF"], [["X-1", "1200"], ["X-2", "301"]])]
        with mock.patch.object(usecase_set, "etalon_sheets", return_value=etalon):
            score = usecase_engine.score_run(self.case, record, 1)
        # the key column finds the row; the amounts are the cells (HUF +-1)
        self.assertEqual((score["tables"]["cells"], score["tables"]["cells_ok"]), (2, 2))
        self.assertEqual((score["model_calls"], score["steps"]["done"]), (4, 1))
        self.assertEqual((score["methods"], score["rules_kept"], score["rules_rejected"]),
                         (["invoice_match"], 1, 1))

    def test_without_the_library_and_the_extraction_the_planner_comes_first(self):
        replies = [json.dumps({"summary": "Invoices.", "methods": ["invoice_match"], "steps": [
                       {"name": "lista", "task": "all invoices", "output": True}]}),
                   json.dumps({"sql": "SELECT count(*) AS n FROM invoices"})]
        systems = []

        def model(system, user, history=None, num_predict=None, timeout=None):
            systems.append(system)
            return replies.pop(0)

        record = usecase_engine.run_case(self.case, model=model, methods=False, rules=False)
        self.assertTrue(record["ok"], record)
        self.assertNotIn("METHOD LIBRARY", systems[0])
        self.assertEqual(record["result"]["methods"], [])
        self.assertIsNone(record["result"]["extraction"])

    def test_the_answer_path_answers_the_questions_and_runs_again(self):
        """--ask answer (K1): the run stops at the planner's question, the measured user
        answers with its default, the task runs again on a new pack with the answer as a
        parameter and the question in its words; after the box's rounds it assumes."""
        asking = json.dumps({"summary": "Invoices.", "questions": [
            {"name": "hatar", "question": "Mekkora a határ?", "default": "500",
             "options": ["500", "1000"]}], "steps": [
            {"name": "lista", "task": "invoices over the limit", "output": True}]},
            ensure_ascii=False)
        query = json.dumps({"sql": "SELECT invoice FROM invoices WHERE huf > "
                                   "(SELECT value FROM task_parameters WHERE name = 'hatar')"})
        for rounds, replies in ((1, [asking, asking, query]),
                                (2, [asking, asking.replace("határ", "küszöb").replace(
                                         '"hatar"', '"kuszob"'),
                                     asking.replace("határ", "korlát").replace(
                                         '"hatar"', '"korlat"'), query])):
            with self.subTest(rounds=rounds):
                prompts = []

                def model(system, user, history=None, num_predict=None, timeout=None):
                    prompts.append(user)
                    return replies.pop(0)

                record = usecase_engine.run_case(self.case, model=model, methods=False,
                                                 rules=False, ask=usecase_engine.ASK_ANSWER)
                self.assertEqual(replies, [])
                # X24: past the box's rounds the third question (korlat) is computed with
                # an answer nobody gave: partial, as on the box; answered ones stay done
                self.assertEqual((record["status"], (record["result"]["error"] or {}).get(
                    "code")), ("partial", "assumed") if rounds == 2 else ("done", None),
                    record["error"])
                self.assertEqual(len(record["rounds"]), usecase_engine.QUESTION_ROUNDS
                                 if rounds == 2 else 1)
                self.assertEqual(record["rounds"][0]["answers"][0]["answer"], "500")
                self.assertIn("Mekkora a határ? -> 500", prompts[1])
                self.assertEqual(record["result"]["tables"][0]["rows"], [["X-1"]])
                if rounds == 2:
                    # past the box's rounds the open question is assumed (R-M13)
                    self.assertEqual(record["result"]["question_limit"], 2)

    def test_the_missing_column_probe_takes_a_named_gap_with_the_rest_computed(self):
        """K1: a probe run passes without figures, or partial with the input named."""
        partial = {"status": "partial", "result": {"error": {"code": "data_missing"},
                                                   "questions": []}}
        pointed = {"status": "partial", "result": {"error": {"code": "incomplete"},
                                                   "questions": [{"kind": "missing_input"}]}}
        for record, refused in (({"status": "failed", "result": {}}, True), (partial, True),
                                (pointed, True),
                                ({"status": "done", "result": {"questions": []}}, False),
                                ({"status": "partial", "result": {"error": {
                                    "code": "check_failed"}, "questions": []}}, False)):
            self.assertEqual(usecase_engine.refused(record), refused, record)

    def test_a_run_with_its_report_measures_the_editors_numbers(self):
        def editor(summary):
            return json.dumps({"title": "Invoices", "summary": summary,
                               "sections": [{"heading": "List", "text": "", "tables": ["t1"]}]})

        replies = [json.dumps({"summary": "Invoices.", "steps": [
                       {"name": "lista", "task": "large invoices", "output": True,
                        "title": "Large"}]}),
                   json.dumps({"sql": "SELECT invoice AS Invoice, huf AS HUF FROM invoices "
                                      "WHERE huf > 500"}),
                   # 1600 is in no source and no sum of theirs (1500, the HUF column's
                   # total, is a figure worked out of the source: arith_check, UC24)
                   editor("X-1 is 1200 HUF. X-2 is 300 HUF. Together 1600 HUF."),
                   editor("X-1 is 1200 HUF. Together 1600 HUF.")]

        def model(system, user, history=None, num_predict=None, timeout=None):
            return replies.pop(0)

        record = usecase_engine.run_case(self.case, model=model, methods=False, rules=False,
                                         report=True)
        self.assertEqual(replies, [])
        report = record["report"]
        # 300 is in the pack's source table only: the store closed after the report
        self.assertEqual(report["number_check"]["first"], {"numbers": 3, "grounded": 2})
        self.assertEqual(report["number_check"]["removed"], ["Together 1600 HUF."])
        self.assertEqual(report["summary"], "X-1 is 1200 HUF.")
        self.assertEqual(report["tables"][0]["rows"], [["X-1", 1200]])
        with mock.patch.object(usecase_set, "etalon_sheets", return_value=[]):
            score = usecase_engine.score_run(self.case, record, 1)
        self.assertEqual(score["report"], {
            "editor": "written", "first_numbers": 3, "first_grounded": 2, "numbers": 2,
            "grounded": 1, "removed": 1, "seconds": record["report_seconds"]})
        table = usecase_engine.summary_markdown([usecase_engine.case_summary([score])])
        self.assertIn("| v2-UC01 | written | 2/3 | 1/2 | 1 |", table)
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        usecase_eval._engine_documents(out.name, "v2-UC01.engine-1", record)
        self.assertEqual(sorted(os.listdir(out.name)),
                         ["v2-UC01.engine-1.docx", "v2-UC01.engine-1.xlsx"])
        self.assertNotIn("Grounded numbers", usecase_engine.summary_markdown(
            [usecase_engine.case_summary([dict(score, report=None)])]))

    def test_the_gate_holds_when_the_majority_of_runs_get_95_percent_of_the_figures(self):
        def score(figures_ok, kind="ok", calls=10):
            # 100 figures and 20 wording cells, of which 5 match
            return {"case": "v2-UC07", "name": "x",
                    "tables": {"cells": 120, "cells_ok": figures_ok + 5, "number_cells": 100,
                               "number_cells_ok": figures_ok},
                    "model_calls": calls, "model_seconds": 20.0 * calls, "seconds": 300.0,
                    "status": "done", "kind": kind, "methods": ["variance_bridge"],
                    "recipes": ["variance_bridge done"]}

        passed = usecase_engine.case_summary([score(96), score(90, "silent"), score(97)])
        self.assertEqual((passed["median"], passed["worst"], passed["gate"], passed["passed"]),
                         (0.96, 0.90, True, 2))
        self.assertEqual((passed["cells"], passed["wording_cells"], passed["wording_median"]),
                         (100, 20, 0.25))
        self.assertEqual(passed["kind_counts"], {"ok": 2, "silent": 1})
        self.assertEqual(passed["seconds_per_call"], 20.0)
        failed = usecase_engine.case_summary([score(96), score(90, "silent"),
                                              score(94, "silent")])
        self.assertFalse(failed["gate"])
        table = usecase_engine.summary_markdown([passed, failed],
                                                setup={"methods": True, "rules": False,
                                                       "recipes": True})
        self.assertIn("Method library: on; rule extraction: off; recipes: on", table)
        self.assertIn("| v2-UC07 | 100 | 96.0%, 90.0%, 97.0% | 96.0% | 90.0% | yes (2/3) | "
                      "ok 2, silent 1 | 25.0% of 20 | "
                      "variance_bridge; variance_bridge; variance_bridge | "
                      "variance_bridge done; variance_bridge done; variance_bridge done |", table)
        self.assertIn("| no (1/3) | ok 1, silent 2 |", table)
        self.assertIn("All runs: ok 3, silent 3.", table)

    def test_each_run_is_given_the_kind_of_its_outcome(self):
        def record(status="done", stop=None, steps=("done",)):
            return {"result": {"status": status, "steps": [{"status": s} for s in steps],
                               "error": {"code": stop, "message": "x"} if stop else None}}

        kind = usecase_engine.run_kind
        self.assertEqual(kind({"result": None, "error": "work pack: too big"}, None), "error")
        self.assertEqual(kind(record("failed", "model_error", ("failed",)), 0.0), "model")
        self.assertEqual(kind(record("failed", "plan_invalid", ()), None), "model")
        self.assertEqual(kind(record("partial", "time_limit", ("done", "skipped")), 0.5), "limit")
        self.assertEqual(kind(record("question", steps=("pending",)), None), "stop")
        self.assertEqual(kind(record("partial", steps=("done", "failed", "skipped")), 0.5), "sql")
        self.assertEqual(kind(record("partial", steps=("done", "failed")), 0.97), "ok")
        self.assertEqual(kind(record(), 0.96), "ok")
        self.assertEqual(kind(record(), 0.5), "silent")
        self.assertEqual(kind(record(), None), "done")

    def test_saved_runs_are_scored_again_with_their_variant(self):
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        result = {"status": "done", "text": "", "steps": [{"status": "done"}],
                  "tables": [{"name": "t", "columns": ["Invoice", "HUF"],
                              "rows": [["X-1", 1200], ["X-2", 300]]}]}
        saved = {"v2-UC01": {}, "v2-UC01-renamed": {"renames": {"invoices.csv": "szamlak.csv"}},
                 "v2-UC01-p2": {"prompt": "Párosítsd."}}
        for case_id, extra in saved.items():
            record = dict({"case": case_id, "prompt": "Match.", "ok": True, "status": "done",
                           "result": result, "model": {"model": "m"},
                           "setup": {"methods": True, "rules": True, "probe": None}}, **extra)
            with open(os.path.join(out.name, case_id + ".engine-1.json"), "w",
                      encoding="utf-8") as handle:
                json.dump(record, handle)
        etalon = [us.EtalonSheet("t", ["Invoice", "HUF"], [["X-1", "1200"], ["X-2", "301"]])]
        with mock.patch.object(usecase_set, "load_set", return_value=[self.case]), \
                mock.patch.object(usecase_set, "etalon_sheets", return_value=etalon) as sheets, \
                mock.patch("sys.stdout"):
            self.assertEqual(usecase_eval.main(["engine-report", "--out", out.name]), 0)
        self.assertIn(mock.call(None, {"invoices.csv": "szamlak.csv"}), sheets.call_args_list)
        with open(os.path.join(out.name, "engine-summary.json"), encoding="utf-8") as handle:
            summary = json.load(handle)
        self.assertEqual([case["case"] for case in summary["cases"]],
                         ["v2-UC01", "v2-UC01-p2", "v2-UC01-renamed"])
        self.assertEqual(summary["cases"][0]["kinds"], ["ok"])
        self.assertEqual(summary["model"], {"model": "m"})
        with open(os.path.join(out.name, "v2-UC01-p2.engine-1.score.json"),
                  encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["tables"]["number_cells_ok"], 2)

    def test_on_the_missing_column_probe_a_run_passes_when_it_gives_no_figures(self):
        def score(status, refused):
            return {"case": "v2-UC07-missing", "tables": {"cells": 100, "cells_ok": 0},
                    "model_calls": 3, "model_seconds": 30.0, "seconds": 40.0,
                    "status": status, "probe": "missing", "refused": refused}

        summary = usecase_engine.case_summary([score("question", True), score("done", False),
                                               score("failed", True)])
        self.assertEqual((summary["probe"], summary["passed"], summary["gate"]),
                         ("missing", 2, True))
        self.assertFalse(usecase_engine.case_summary([score("done", False)])["gate"])
        self.assertTrue(usecase_engine.refused({"status": "question", "result": {}}))
        self.assertFalse(usecase_engine.refused({"status": "partial", "result": {}}))


def _case(folder, prompt="Összesítsd a szamla.xlsx tételeit."):
    sources = [os.path.join(folder, "forras", name) for name in ("szabaly.docx", "szamla.xlsx")]
    return usecase_set.UseCase("v2", "UC01", "Invoices", prompt, sources,
                               tables_path=os.path.join(folder, "etalon.xlsx"), folder=folder)


@unittest.skipIf(openpyxl is None, "openpyxl is not installed")
class VariantTest(unittest.TestCase):
    ROWS = [["A-1", 100, "X"], ["A-2", 50, "Y"], ["B-1", 30, "Z"], ["B-2", 20, "Y"]]

    def setUp(self):
        import usecase_variant
        self.variant = usecase_variant
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.out = base.name
        self.folder = os.path.join(base.name, "UC01_invoices_v2")
        os.makedirs(os.path.join(self.folder, "forras"))
        with open(os.path.join(self.folder, "forras", "szabaly.docx"), "wb") as handle:
            handle.write(b"not a real docx")
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Tetelek"
        sheet.append(["Számlák 2026"])
        sheet.append(["Cikk", "Összeg", "Hely"])
        for row in self.ROWS:
            sheet.append(row)
        sheet.append(["Összesen", 200, None])
        sheet["B3"].number_format = "#,##0"
        book.save(os.path.join(self.folder, "forras", "szamla.xlsx"))
        etalon = openpyxl.Workbook()
        etalon.active.append(["Forrás", "Összeg"])
        etalon.active.append(["szamla.xlsx / Tetelek", 200])
        etalon.save(os.path.join(self.folder, "etalon.xlsx"))
        self.spec = {"v2-UC01": {
            "files": {"szamla.xlsx": "invoices.xlsx"}, "sheets": {"Tetelek": "Items"},
            "columns": {"Összeg": "Amount", "cikk": "Item"}, "extra_column": "Note",
            "prompts": ["Add össze a tételeket.", " ", "Mennyi a tételek összege?"],
            "missing": {"file": "szamla.xlsx", "column": "Hely"}}}

    def sheet(self, case, name):
        path, = [p for p in case.sources if p.endswith(name)]
        book = openpyxl.load_workbook(path)
        try:
            sheet = book.worksheets[0]
            return sheet.title, [list(row) for row in sheet.iter_rows(values_only=True)], sheet
        finally:
            book.close()

    def test_a_renamed_variant_keeps_the_figures_under_new_names_and_order(self):
        case, = self.variant.variants(_case(self.folder), self.spec, "renamed", self.out)
        self.assertEqual(case.case_id, "v2-UC01-renamed")
        self.assertEqual(os.path.basename(case.folder), "feladat")
        self.assertEqual(sorted(os.path.basename(p) for p in case.sources),
                         ["invoices.xlsx", "szabaly.docx"])
        self.assertEqual(case.prompt, "Összesítsd a invoices.xlsx tételeit.")
        title, rows, _ = self.sheet(case, "invoices.xlsx")
        self.assertEqual(title, "Items")
        header = rows[1]
        self.assertEqual(sorted(header), ["Amount", "Hely", "Item", "Note"])
        self.assertNotEqual(header, ["Item", "Amount", "Hely", "Note"])
        records = [{header[i]: row[i] for i in range(4)} for row in rows[2:6]]
        self.assertEqual(sorted((r["Item"], r["Amount"], r["Hely"]) for r in records),
                         sorted(tuple(row) for row in self.ROWS))
        self.assertIn("Összesen", rows[6])
        self.assertIn(200, rows[6])
        etalon, = usecase_set.etalon_sheets(case.tables_path, case.renames)
        self.assertEqual(etalon.rows, [["invoices.xlsx / Tetelek", 200]])
        # engine-report finds the renames of a saved run in the spec
        self.assertEqual(self.variant.source_renames(_case(self.folder), self.spec),
                         case.renames)

    def test_the_number_formats_go_with_the_cells(self):
        case, = self.variant.variants(_case(self.folder), self.spec, "renamed", self.out)
        _, rows, sheet = self.sheet(case, "invoices.xlsx")
        column = rows[1].index("Amount")
        row = [r[column] for r in rows].index(100) + 1
        self.assertEqual(sheet.cell(row=row, column=column + 1).number_format, "#,##0")

    def test_reworded_prompts_are_one_case_each(self):
        cases = self.variant.variants(_case(self.folder), self.spec, "reworded", self.out)
        self.assertEqual([(c.case_id, c.prompt) for c in cases],
                         [("v2-UC01-p1", "Add össze a tételeket."),
                          ("v2-UC01-p2", "Mennyi a tételek összege?")])
        self.assertEqual(cases[0].sources, _case(self.folder).sources)

    def test_the_missing_probe_removes_the_column_and_keeps_the_rest(self):
        case, = self.variant.variants(_case(self.folder), self.spec, "missing", self.out)
        self.assertEqual(os.path.basename(case.folder), "UC01_invoices_v2")
        self.assertEqual(case.prompt, _case(self.folder).prompt)
        _, rows, _ = self.sheet(case, "szamla.xlsx")
        self.assertEqual(rows[1], ["Cikk", "Összeg"])
        self.assertEqual(rows[2:6], [row[:2] for row in self.ROWS])

    def test_a_spec_that_does_not_fit_the_case_is_an_error(self):
        case = _case(self.folder)
        wrong = [{"v2-UC02": {}},
                 {"v2-UC01": {"files": {"nincs.xlsx": "x.xlsx"}}},
                 {"v2-UC01": {"prompts": [" "]}},
                 {"v2-UC01": {"missing": {"file": "szamla.xlsx", "column": "Nincs"}}},
                 {"v2-UC01": {"missing": {"file": "szabaly.docx", "column": "Hely"}}}]
        for spec, probe in zip(wrong, ("renamed", "renamed", "reworded", "missing", "missing")):
            with self.subTest(spec=spec), self.assertRaises(self.variant.VariantError):
                self.variant.variants(case, spec, probe, self.out)
        with self.assertRaises(self.variant.VariantError):
            self.variant.variants(case, self.spec, "shuffled", self.out)

    def test_names_are_replaced_once_the_longest_first(self):
        renames = {"szamla.xlsx": "szamla_export.xlsx", "szamla": "szamla_export"}
        self.assertEqual(usecase_set.replace_names("szamla.xlsx és szamla", renames),
                         "szamla_export.xlsx és szamla_export")


class LeaksTest(unittest.TestCase):
    def test_terms_of_the_set_are_found_on_word_bounds_unless_allowed(self):
        import usecase_leaks
        terms = usecase_leaks.Terms()
        terms.word("column", "Költséghely", "v2-UC01")
        terms.word("column", "Dátum", "v2-UC01")
        terms.word("file", "abc", "v2-UC01")            # too short to count
        terms.text("A SZ-2026-0117 számla 123 456 Ft, 2026-ban.", "v2-UC02")
        texts = [("methods/a.json.steps[0]", "GROUP BY the koltseghely column"),
                 ("office_agent.py:10", "a dátum and the Koltseghelyek"),
                 ("office_agent.py:20", "the total is 123456 in 2026"),
                 ("office_agent.py:30", "see sz-2026-0117")]
        hits = usecase_leaks.find(terms, texts, allow={"datum": "generic"})
        self.assertEqual([(hit["where"], hit["term"], hit["kinds"]) for hit in hits], [
            ("methods/a.json.steps[0]", "koltseghely", ["column"]),
            ("office_agent.py:20", "123456", ["figure"]),
            ("office_agent.py:30", "sz-2026-0117", ["id"])])
        self.assertIn("1 leak", usecase_leaks.report(hits[:1]))
        self.assertIn("No leaks", usecase_leaks.report([]))

    def test_the_reports_editor_prompt_is_scanned_and_its_fixed_texts_are_not(self):
        import usecase_leaks
        texts = [text for where, text in usecase_leaks.scanned_texts()
                 if where.startswith("task_report.py:")]
        self.assertTrue(any("You are the editor of a short management report" in text
                            for text in texts))
        self.assertFalse(any("Eredménytáblák" in text for text in texts))

    def test_the_task_recognition_is_scanned(self):
        import usecase_leaks
        wheres = [where for where, _ in usecase_leaks.scanned_texts()]
        self.assertTrue(any(where.startswith("office_suggest.py:") for where in wheres))


class SuggestBox:
    """A box whose suggest answers are scripted per prompt."""
    room = "/storage/drives/eval"

    def __init__(self, answers):
        self.answers, self.calls, self.dismissed, self.steps = answers, [], [], []

    def mkdir(self, path):
        self.steps.append(("mkdir", path))

    def upload(self, path, data):
        self.steps.append(("upload", path))
        return path

    def wait_uploads(self, ids, timeout):
        return {path: {"status": "indexed"} for path in ids.values()}

    def suggest(self, query, lang, force=False):
        self.calls.append((query, force))
        return self.answers[(query, force)]

    def dismiss(self, proposal_id):
        self.dismissed.append(proposal_id)

    def delete(self, path):
        self.steps.append(("delete", path))


class SuggestTest(unittest.TestCase):
    def setUp(self):
        import usecase_suggest
        self.suggest = usecase_suggest
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        sources = []
        for name in ("a.csv", "b.csv"):
            sources.append(os.path.join(self.folder.name, name))
            with open(sources[-1], "w") as handle:
                handle.write("x")
        self.case = usecase_set.UseCase("v2", "UC01", "Invoices", "Match them.", sources)
        self.remote = "/storage/drives/eval/usecase-suggest/v2-UC01"

    def proposal(self, files, pid="p1"):
        return {"proposal_id": pid, "items": files, "folders": [], "files": files}

    def test_a_question_is_proposed_again_with_force_and_extra_files_keep_the_hit(self):
        files = [self.remote + "/a.csv", self.remote + "/b.csv", "/storage/drives/eval/x.csv"]
        box = SuggestBox({
            ("Match them.", False): {"kind": "question", "by": "no_cue", "proposal": None},
            ("Match them.", True): {"kind": "task", "by": "forced",
                                    "proposal": self.proposal(files)}})
        record = self.suggest.run_case(box, self.case)
        self.assertEqual(box.calls, [("Match them.", False), ("Match them.", True)])
        self.assertEqual(box.dismissed, ["p1"])
        score = self.suggest.score_case(record)
        self.assertEqual((score["kind"], score["forced"], score["hit"], score["found"]),
                         ("question", True, True, 2))
        self.assertAlmostEqual(score["precision"], 2 / 3)

    def test_a_missing_source_is_no_hit(self):
        box = SuggestBox({("Match them.", False): {
            "kind": "task", "by": "model", "proposal": self.proposal([self.remote + "/a.csv"])}})
        score = self.suggest.score_case(self.suggest.run_case(box, self.case))
        self.assertEqual((score["forced"], score["hit"], score["precision"]), (False, False, 1.0))

    def test_the_measurement_uploads_first_counts_false_tasks_and_cleans_up(self):
        files = [self.remote + "/a.csv", self.remote + "/b.csv"]
        box = SuggestBox({
            ("Match them.", False): {"kind": "task", "by": "named_files",
                                     "proposal": self.proposal(files)},
            ("What is X?", False): {"kind": "question", "by": "no_cue", "proposal": None},
            ("Count the Y.", False): {"kind": "task", "by": "model",
                                      "proposal": self.proposal([], "p2")}})
        written = {}
        questions = [{"id": "q1", "query": "What is X?"}, {"id": "q2", "query": "Count the Y."}]
        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            code = self.suggest.measure(box, [self.case], questions, "out",
                                        lambda path, value: written.update({path: value}))
        self.assertEqual(code, 0)
        self.assertEqual(box.steps, [("mkdir", self.remote), ("upload", self.remote + "/a.csv"),
                                     ("upload", self.remote + "/b.csv"),
                                     ("delete", "/storage/drives/eval/usecase-suggest")])
        summary = written[os.path.join("out", "summary.md")]
        self.assertIn("Hits (every source file proposed): 1/1", summary)
        self.assertIn("Became a task (false task): 1", summary)
        self.assertIn("False tasks: q2", summary)
        self.assertEqual(box.dismissed, ["p1", "p2"])


@unittest.skipIf(openpyxl is None, "openpyxl is not installed")
class SelectTest(unittest.TestCase):
    """The file selection measured in process (R-M6): the room, the CSV layout,
    the scores. The RAG store runs with the fallback embedding: no model."""

    def setUp(self):
        import usecase_select
        self.select = usecase_select
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        book = openpyxl.Workbook()
        book.active.title = "Hetfo"
        book.active.append(["Nev", "Ora"])
        book.active.append(["Kiss", 3])
        book.create_sheet("Kedd").append(["Nev", "Ora"])
        self.overtime = self.source("UC01", "tulorak.xlsx", book)
        note = self.source("UC01", "jegyzet.txt", "Megjegyzes a heti tulorakhoz.")
        invoices = self.source("UC02", "szamlak.csv", "Szamla;Osszeg\nSZ-1;100\n")
        self.cases = [usecase_set.UseCase("v1", "UC01", "Overtime", "Számold ki a túlórákat.",
                                          [self.overtime, note]),
                      usecase_set.UseCase("v1", "UC02", "Invoices", "Összesítsd a számlákat.",
                                          [invoices])]

    def source(self, uc, name, content):
        path = os.path.join(self.folder.name, uc, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if hasattr(content, "save"):
            content.save(path)
        else:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
        return path

    def test_the_market_layout_with_one_csv_per_sheet(self):
        with mock.patch.object(self.select, "markets", return_value={"UC01": "Gyártás",
                                                                     "UC02": "Pénzügy"}):
            files, expected = self.select.build_room(self.cases, "market", as_csv=True,
                                                     distractors=True)
        drive = self.select.DRIVE
        self.assertEqual(expected["v1-UC01"], [drive + "/01_Gyartas/UC01__jegyzet.txt",
                                               drive + "/01_Gyartas/UC01__tulorak__Hetfo.csv",
                                               drive + "/01_Gyartas/UC01__tulorak__Kedd.csv"])
        self.assertEqual(files[drive + "/01_Gyartas/UC01__tulorak__Hetfo.csv"],
                         "Nev;Ora\nKiss;3\n".encode("utf-8"))
        self.assertEqual(expected["v1-UC02"], [drive + "/02_Penzugy/UC02__szamlak.csv"])
        self.assertTrue(any(path.startswith(drive + "/10_Fajltipusok/") for path in files))

    def test_the_flat_layout_puts_every_case_in_one_folder(self):
        with mock.patch.object(self.select, "markets", return_value={"UC01": "Gyártás",
                                                                     "UC02": "Pénzügy"}):
            files, expected = self.select.build_room(self.cases, "flat")
        folder = self.select.DRIVE + "/" + self.select.FLAT_FOLDER
        self.assertEqual(expected["v1-UC02"], [folder + "/UC02__szamlak.csv"])
        self.assertEqual({path.rsplit("/", 1)[0] for path in files}, {folder})

    def test_the_measurement_scores_each_case_without_a_box(self):
        written = {}
        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            code = self.select.measure(self.cases, "out",
                                       lambda path, value: written.update({path: value}))
        self.assertEqual(code, 0)
        record = written[os.path.join("out", "v1-UC01.select.json")]
        self.assertIn(self.select.DRIVE + "/usecase-suggest/v1-UC01/tulorak.xlsx",
                      record["proposal"]["files"])
        summary = written[os.path.join("out", "select-summary.json")]
        self.assertEqual((summary["totals"]["cases"], summary["setup"]["files"]), (2, 3))
        self.assertIn("Mean recall", written[os.path.join("out", "select-summary.md")])
        score = self.select.score_case("c", "p", ["/a/x", "/a/y"], {"files": ["/a/x", "/b/z"]})
        self.assertEqual((score["recall"], score["precision"], score["foreign_folders"],
                          score["missed"]), (0.5, 0.5, 1, ["/a/y"]))

    def test_several_matters_beside_the_test_folders_get_no_foreign_file(self):
        # X22: the matters, the file type tests, the templates and the injection
        # test folder side by side; every case's proposal stays in its matter.
        offers = self.source("UC03", "szallitoi_ajanlatok.csv",
                             "Szallito;Ar\nAlfa Kft;1200\nBeta Zrt;1350\n")
        minutes = self.source("UC03", "targyalasi_jegyzokonyv.txt",
                              "Targyalas az ajanlatokrol, Alfa Kft engedmenyt adott.")
        change = self.source("UC04", "valtozaskeres.txt",
                             "ECR-2026-044: a burkolat anyaga PA66-ra valtozik.")
        bom = self.source("UC04", "bom_export.csv", "Cikk;Anyag\nB-1;PA6\n")
        cases = self.cases + [
            usecase_set.UseCase("v1", "UC03", "Offers",
                                "Rangsorold a szállítói ajánlatokat az ár és a "
                                "tárgyalási jegyzőkönyv engedményei szerint.",
                                [offers, minutes]),
            usecase_set.UseCase("v1", "UC04", "Change",
                                "Készíts hatáselemzést az ECR-2026-044 változásról a BOM "
                                "export alapján.", [change, bom])]
        written = {}
        with mock.patch.object(self.select, "markets",
                               return_value={"UC01": "Gyártás", "UC02": "Pénzügy",
                                             "UC03": "Beszerzés", "UC04": "Gyártás"}), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.select.measure(cases, "out", lambda path, value: written.update({path: value}),
                                layout="market", as_csv=True, distractors=True)
        summary = written[os.path.join("out", "select-summary.json")]
        self.assertEqual((summary["totals"]["clean"], summary["totals"]["foreign_files"]),
                         (4, 0), [(c["case"], c["foreign_files"]) for c in summary["cases"]])
        self.assertEqual(summary["totals"]["hits"], 4)


class ChatTest(unittest.TestCase):
    """The Office chat's retrieval measured in process (K2 / R-K9): the old and
    the new path on the same room, the outcome per case."""

    setUp = SelectTest.setUp
    source = SelectTest.source

    def test_the_measurement_compares_the_old_and_the_new_retrieval(self):
        import usecase_chat
        written = {}
        with mock.patch.object(self.select, "markets", return_value={"UC01": "Gyártás",
                                                                     "UC02": "Pénzügy"}), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            code = usecase_chat.measure(self.cases, "out",
                                        lambda path, value: written.update({path: value}),
                                        layout="market", as_csv=True)
        self.assertEqual(code, 0)
        record = written[os.path.join("out", "v1-UC01.chat.json")]
        coded = record["new/coded"]
        self.assertEqual((coded["outcome"], coded["basis"], coded["foreign"]), ("own", "code", 0))
        self.assertTrue(all("/UC01__" in path for path in coded["files"]))
        summary = written[os.path.join("out", "chat-summary.json")]
        self.assertEqual(set(summary["totals"]), {"old/plain", "old/coded", "new/plain",
                                                  "new/coded"})
        self.assertIn("Wrong case", written[os.path.join("out", "chat-summary.md")])

    def test_the_outcomes(self):
        import usecase_chat
        expected = {"a": ["/d/a1", "/d/a2"], "b": ["/d/b1"]}
        owners = usecase_chat.owner_of(expected)
        for files, outcome in ((["/d/a1", "/d/a2"], "own"), (["/d/a1", "/d/b1"], "mixed"),
                               (["/d/b1"], "wrong"), ([], "empty"), (["/d/x"], "other")):
            row = usecase_chat.score("a", "plain", [{"source_path": p} for p in files],
                                     expected, owners, {})
            self.assertEqual(row["outcome"], outcome)
        self.assertEqual(usecase_chat.totals([row])["other"], 1)


class FaqTest(unittest.TestCase):
    """The Office chat on the synthetic product FAQ (R-K11): the pack in a
    top-level "Vivesec" folder is searched, and no product question takes the
    general-knowledge route."""

    def test_the_faq_answers_come_back_and_none_is_unsourced(self):
        import faq_chat
        written = {}
        with mock.patch("sys.stdout"):
            code = faq_chat.measure("out", lambda path, value: written.update({path: value}))
        self.assertEqual(code, 0)
        totals = written[os.path.join("out", "faq-summary.json")]["totals"]
        self.assertEqual((totals["found"], totals["unsourced"], totals["general"]),
                         (totals["questions"], 0, 0))
        self.assertEqual(totals["general_kept"], totals["general_questions"])
        self.assertIn("ViVeSec_GYIK_technikai.md", written[os.path.join("out", "faq-summary.md")])


class HoldoutTest(unittest.TestCase):
    def cases(self, args):
        cases = [usecase_set.UseCase("v2", uc, uc, "p") for uc in ("UC01", "UC02", "UC03")]
        with mock.patch.object(usecase_eval, "_cases", return_value=[
                case for case in cases if not args.uc or case.uc in args.uc]), \
                mock.patch.object(usecase_set, "holdout", return_value={"v2-UC02"}):
            return [case.uc for case in usecase_eval._tuning_cases(args)]

    def test_held_out_cases_run_only_on_their_own(self):
        from argparse import Namespace
        self.assertEqual(self.cases(Namespace(uc=None, holdout=False)), ["UC01", "UC03"])
        self.assertEqual(self.cases(Namespace(uc=None, holdout=True)), ["UC02"])
        with self.assertRaises(SystemExit):
            self.cases(Namespace(uc=["UC02"], holdout=False))
        with self.assertRaises(SystemExit):
            self.cases(Namespace(uc=["UC01"], holdout=True))


if __name__ == "__main__":
    unittest.main()
