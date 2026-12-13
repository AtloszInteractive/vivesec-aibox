"""R-K3 over HTTP: a folder of 272 small files (more than one task run reads).
The chat answers "how many PDFs" from the inventory without a model; a task
proposal and a start say how many files one run reads and offer batches or the
first files; a batched run builds and runs each batch on its own and the code
adds the batches' counts and totals up. The engine is the real one, the model a
script that writes the SQL over the tables it is shown: these tests say nothing
about a real model's answers or about the time a real batch takes."""
import base64
import json
import re
import socket
import unittest

import gpu_gate
import office_agent
import office_suggest
import office_task
from office_agent_test import plan, sql, step
from office_suggest_http_test import SuggestHttpCase
from office_task_http_test import TaskRag
from store_http_test import ROOM
from task_report_test import editor

FOLDER = ROOM + "/arajanlatok"
NORTH, SOUTH, PDFS = FOLDER + "/2021/eszak", FOLDER + "/2021/del", FOLDER + "/pdf"
TOTAL_QUERY = "Add össze az ajánlatok összegét az arajanlatok mappában"
ANALYSIS_QUERY = "Elemezd az ajánlatok kockázatait az arajanlatok mappában"
PDF_QUERY = "Hány PDF van az arajanlatok mappában?"


class SumModel:
    """Plans one output step over every table it is shown and writes its SQL:
    the count and the total of the offers of this batch."""

    def __init__(self):
        self.calls = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None):
        tables = sorted(set(re.findall(r"TABLE (q_\d+) \(", user)))
        if system.startswith("You choose"):
            role = "select"
        elif system.startswith("You are the planner"):
            role = "plan"
        elif system.startswith("You are the table analyst"):
            role = "sql"
        else:
            role = "other"
        self.calls.append({"role": role, "user": user, "tables": tables,
                           "class": gpu_gate.current_class()})
        if role == "select":
            return json.dumps({"methods": [], "why": "none fits"})
        if role == "plan":
            return plan(step("osszes", "count and total", uses=tables, output=True,
                             title="Ajánlatok összesen"))
        if role == "sql":
            return sql("SELECT count(*) AS db, sum(osszeg) AS osszeg FROM (%s)" % " UNION ALL ".join(
                "SELECT osszeg FROM %s" % name for name in tables))
        return editor(title="Ajánlatok", summary="Összesítés.",
                      sections=[{"heading": "Összesen", "text": "", "tables": ["t1"]}])


class LargeFolderCase(SuggestHttpCase):
    def setUp(self):
        super().setUp()
        self.model = SumModel()
        files = [("%s/q_%03d.csv" % (NORTH if index < 130 else SOUTH, index),
                  ("Ajanlat,Osszeg\nA-%d,%d\n" % (index, index + 1)).encode("ascii"))
                 for index in range(260)]
        files += [("%s/p_%02d.pdf" % (PDFS, index), b"%PDF-1.4 x") for index in range(12)]
        # Straight into the room and through the upload's indexing (mirror, index):
        # 272 HTTP uploads would only make the test slow.
        for folder in (NORTH, SOUTH, PDFS):
            self.store.make_dirs(folder)
        for path, body in files:
            with open(self.store._local(path), "wb") as handle:
                handle.write(body)
            self.service._store_index(path)

    def started(self, proposal_id, **body):
        status, out = self.proposal("start", proposal_id, **body)
        self.assertEqual(status, 202, out)
        self.wait(out["job_id"])
        return self.task("get", out["job_id"])[1]

    def task_proposal(self, query):
        status, body = self.chat(query, office_mode="task")
        self.assertEqual(status, 200, body)
        return body


class InventoryChatTest(LargeFolderCase):
    def test_how_many_pdfs_is_answered_from_the_whole_folder_without_a_model(self):
        status, body = self.chat(PDF_QUERY)
        self.assertEqual((status, body["backend"]), (200, "office agent (inventory)"))
        self.assertIn("Összesen: **12** fájl", body["answer"])
        self.assertIn("Hely: cases/arajanlatok", body["answer"])
        self.assertEqual(body["inventory"]["files"], 12)
        # No task is pressed on the user, and nothing asked a model.
        self.assertNotIn("office_offer", body)
        self.assertEqual((self.classifier.calls, self.model.calls), ([], []))

    def test_files_per_folder_count_every_file_past_the_task_limit(self):
        status, body = self.chat("Melyik mappában mennyi fájl van?")
        self.assertEqual(status, 200)
        self.assertIn("- cases/arajanlatok/2021/eszak: **130** (CSV 130)", body["answer"])
        self.assertIn("- cases/arajanlatok/2021/del: **130** (CSV 130)", body["answer"])
        self.assertIn("- cases/arajanlatok/pdf: **12** (PDF 12)", body["answer"])
        # the earlier result in agent_outputs is not one of the user's files
        self.assertNotIn("agent_outputs", body["answer"])
        self.assertIn("(1 kihagyva)", body["answer"])

    def test_a_content_question_is_answered_by_the_chat_as_before(self):
        status, body = self.chat("Mennyi az ajánlatok bruttó összege?")
        self.assertEqual(status, 200)
        self.assertNotEqual(body.get("backend"), "office agent (inventory)")


class LimitTest(LargeFolderCase):
    def test_the_proposal_says_how_many_files_one_run_reads(self):
        body = self.task_proposal(TOTAL_QUERY)
        proposal = body["office_proposal"]
        self.assertEqual(proposal["items"], [FOLDER])
        self.assertEqual(len(proposal["files"]), 272)
        coverage = proposal["coverage"]
        self.assertEqual({key: coverage[key] for key in
                          ("files", "max_files", "over", "batchable", "batches", "fits")},
                         {"files": 272, "max_files": 100, "over": True, "batchable": True,
                          "batches": 3, "fits": True})
        self.assertEqual(coverage["types"], [{"ext": ".csv", "files": 260},
                                             {"ext": ".pdf", "files": 12}])
        self.assertIn("**Ez a kijelölés 272 fájl; egy feladatfutás legfeljebb 100 fájlt "
                      "olvas.**", body["answer"])
        self.assertIn("Futhat 3 kötegben", body["answer"])
        self.assertIn("- … és további 242 fájl", body["answer"])

    def test_a_start_over_the_limit_without_a_choice_is_refused_with_the_coverage(self):
        proposal = self.task_proposal(TOTAL_QUERY)["office_proposal"]
        status, body = self.proposal("start", proposal["proposal_id"])
        self.assertEqual((status, body["error"]), (413, "too_many_files"))
        self.assertEqual((body["coverage"]["files"], body["coverage"]["batches"]), (272, 3))
        # the proposal is still there to start with a choice
        self.assertEqual(self.proposal("proposal", proposal["proposal_id"])[0], 200)
        status, body = self.proposal("start", proposal["proposal_id"], run="batches",
                                     types=["exe"])
        self.assertEqual((status, body["error"]), (422, "empty"))
        status, body = self.proposal("start", proposal["proposal_id"], run="all")
        self.assertEqual((status, body["error"]), (400, "invalid_run"))

    def test_a_free_text_analysis_is_not_batched_but_may_read_the_first_files(self):
        proposal = self.task_proposal(ANALYSIS_QUERY)
        self.assertIn("csak az első 100 fájlt olvasná", proposal["answer"])
        pid = proposal["office_proposal"]["proposal_id"]
        status, body = self.proposal("start", pid, run="batches")
        self.assertEqual((status, body["error"]), (409, "not_batchable"))
        job = self.started(pid, run="first", types=["csv"])
        self.assertEqual((job["status"], job["task_status"]), ("done", "done"), job)
        batching = job["result"]["batching"]
        self.assertEqual({key: batching[key] for key in ("mode", "files", "read")},
                         {"mode": "first", "files": 260, "read": 100})
        # path order: 2021/del/ (q_130 ...) comes before 2021/eszak/
        self.assertEqual(job["result"]["tables"][0]["rows"], [[100, sum(range(131, 231))]])
        self.assertIn("A kijelölés 260 fájl; ebből csak az első 100 fájlt olvasta",
                      job["draft"]["assumptions"][0])
        self.assertIn("PARTIAL SELECTION: the selection has 260 files; this run reads the "
                      "first 100", self.model.calls[1]["user"])


class BatchedRunTest(LargeFolderCase):
    def test_the_batches_run_one_by_one_and_their_totals_are_added_up(self):
        proposal = self.task_proposal(TOTAL_QUERY)["office_proposal"]
        job = self.started(proposal["proposal_id"], run="batches", types=["csv"])
        self.assertEqual((job["status"], job["task_status"]), ("done", "done"), job)
        self.assertEqual((job["run"], job["types"], job["selected_files"]),
                         ("batches", [".csv"], 260))
        self.assertEqual((job["batch"], job["batches"]), (3, 3))
        # one work pack per batch: 100, 100 and 60 files, every one read once
        plans = [call for call in self.model.calls if call["role"] == "plan"]
        self.assertEqual([len(call["tables"]) for call in plans], [100, 100, 60])
        self.assertIn("this run reads batch 2 of 3 (files 101 to 200", plans[1]["user"])
        self.assertIn("same names and columns as the first batch: Ajánlatok összesen (db, "
                      "osszeg)", plans[2]["user"])
        extracted = [path for path, name in self.rag.calls if path == "/rag/extract_document"]
        self.assertEqual(len(extracted), 260)
        # the code added the batches up: 260 offers, 1 + 2 + ... + 260
        table = job["result"]["tables"][0]
        self.assertEqual((table["name"], table["rows"], table["merged"]),
                         ("Ajánlatok összesen", [[260, 33930]], "merged"))
        batching = job["result"]["batching"]
        self.assertEqual([run["files"] for run in batching["runs"]], [100, 100, 60])
        self.assertEqual(batching["per_batch"], [])
        self.assertEqual(len(job["pack"]["files"]), 260)
        notes = job["draft"]["assumptions"]
        self.assertIn("A kijelölés 260 fájlját 3 kötegben olvasta", notes[0])
        self.assertIn("csak ezeket a fájltípusokat olvasta: CSV", notes[1])

    def test_a_question_about_the_files_runs_as_the_inventory_without_a_model(self):
        proposal = self.task_proposal(PDF_QUERY)["office_proposal"]
        self.assertFalse(proposal["coverage"]["over"])
        job = self.started(proposal["proposal_id"])
        self.assertEqual((job["status"], job["task_status"]), ("done", "done"), job)
        by_folder = job["result"]["tables"][0]
        self.assertEqual([row[:3] for row in by_folder["rows"]],
                         [["cases/arajanlatok/pdf", "PDF", 12]])
        self.assertEqual(len(job["result"]["tables"][1]["rows"]), 12)
        self.assertEqual(self.model.calls, [])
        self.assertEqual(job["draft"]["editor"]["status"], "none")


class TextRag(TaskRag):
    """The task's fake RAG, with the text of a .txt document."""

    def post_json(self, path, body):
        if path == "/rag/extract_document" and body["path"].endswith(".txt"):
            self.calls.append((path, body["path"]))
            return {"ok": True, "document": {
                "text": base64.b64decode(body["content_b64"]).decode("utf-8"),
                "truncated": False, "warnings": [], "tables": []}}
        return super().post_json(path, body)


class LateModel:
    """Every call runs past its time-out (the GPU was busy)."""

    def __init__(self):
        self.calls = []

    def __call__(self, system, user, history=None, num_predict=None, timeout=None,
                 sampling=None, think=None):
        self.calls.append(system[:40])
        raise socket.timeout("timed out")


class DocumentAmountsTest(SuggestHttpCase):
    """AE9 (test 15): 292 quotes in batches, every model call past its time-out: the run
    still counts the quotes and adds their gross amounts up (the code reads them)."""
    QUOTES = ROOM + "/ajanlatok"

    def setUp(self):
        super().setUp()
        self.rag = TextRag()
        self.service.rag_post_json = self.rag.post_json
        self.model = LateModel()
        self.store.make_dirs(self.QUOTES)
        for index in range(130):
            gross = 1000 + index
            text = "" if index % 50 == 7 else (
                "Árajánlat %d\nNettó összesen: %d Ft\nÁFA (27%%): %d Ft\n"
                "Bruttó összesen: %d Ft\n" % (index, gross - 200, 200, gross))
            path = "%s/a_%03d.txt" % (self.QUOTES, index)
            with open(self.store._local(path), "wb") as handle:
                handle.write(text.encode("utf-8"))
            self.service._store_index(path)

    def test_the_count_and_the_gross_total_come_from_the_code(self):
        status, body = self.chat("Add össze az ajánlatok bruttó összegét az ajanlatok "
                                 "mappában", office_mode="task")
        self.assertEqual(status, 200, body)
        proposal = body["office_proposal"]
        self.assertEqual(proposal["coverage"]["batches"], 2)
        status, out = self.proposal("start", proposal["proposal_id"], run="batches")
        self.assertEqual(status, 202, out)
        self.wait(out["job_id"])
        job = self.task("get", out["job_id"])[1]
        self.assertEqual((job["status"], job["task_status"]), ("done", "partial"), job)
        self.assertEqual(job["result"]["error"]["code"], "model_timeout")
        summary = job["result"]["tables"][0]
        read = [i for i in range(130) if i % 50 != 7]
        # AG1: compared on their amounts, no document repeats another
        self.assertEqual(summary["rows"], [["HUF", 130, 127, 0, 3, sum(800 + i for i in read),
                                            200 * 127, sum(1000 + i for i in read), 0, 0,
                                            0, 0, sum(800 + i for i in read),
                                            sum(1000 + i for i in read)]])
        self.assertEqual(len(job["result"]["tables"][2]["rows"]), 3)
        self.assertIn("nem válaszolt időben", json.dumps(job["draft"], ensure_ascii=False))
        self.assertIn("a rendszer számolta ki", " ".join(job["draft"]["assumptions"]))


if __name__ == "__main__":
    unittest.main()
