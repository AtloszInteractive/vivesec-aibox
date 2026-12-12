"""E30 A8b over HTTP: a chat message taken for a task gets the answer and an
offer with a proposal of files under it; in task mode (R-M3) the proposal is
the answer. The proposal is started (or changed, or dismissed) by
its owner and runs on the A8 task path. The classifier, the task model and the
RAG are fakes: these tests say nothing about how well a real model sorts
messages or how good a real proposal is."""
import json
import threading
import unittest
from unittest.mock import patch

import gpu_gate
import office_agent
import office_suggest
import office_task
from office_task_http_test import CSV, ONE, QUESTION as TASK_QUESTION, RoleModel, \
    TaskHttpCase, group_plan
from store_http_test import OTHER, ROOM

TASK_QUERY = "Összesítsd a költséget csoportonként"
QUESTION = "Who signed the lease?"


class Classifier:
    """The recogniser's model: one reply, every call kept with its GPU class."""

    def __init__(self, kind="task", error=None):
        self.kind = kind
        self.error = error
        self.calls = []

    def __call__(self, system, user):
        self.calls.append((user, gpu_gate.current_class()))
        if self.error is not None:
            raise self.error
        return json.dumps({"kind": self.kind})


class SuggestHttpCase(TaskHttpCase):
    def setUp(self):
        super().setUp()
        self.classifier = Classifier()
        self.proposals = office_suggest.ProposalStore(7 * 86400)
        for name, value in (("PROPOSALS", self.proposals),
                            ("SUGGEST_MODEL", self._classify)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(self.service.llm, "GENERATE", "off")
        patcher.start()
        self.addCleanup(patcher.stop)
        for path in (ROOM + "/misc/jegyzet.txt", ROOM + "/agent_outputs/koltseg_riport.csv"):
            self.assertEqual(self.upload(path, b"x")[0], 202)
        self.worker.drain()

    def _classify(self, system, user):
        # Through the real hook's class, as the service runs it.
        with gpu_gate.work_class("task"):
            return self.classifier(system, user)

    def chat(self, query, **body):
        who = {key: body.pop(key) for key in ("user", "drive", "drives") if key in body}
        status, sent = self.call("POST", "/api/v1/ui/ask", dict(body, query=query), **who)
        self.assertEqual(status, 202, sent)
        return self.wait(sent["job_id"], **who)

    def suggest(self, query=TASK_QUERY, **body):
        who = {key: body.pop(key) for key in ("user", "drive", "drives") if key in body}
        return self.call("POST", "/api/v1/ui/task/suggest", dict(body, query=query), **who)

    def proposal(self, route, proposal_id, **body):
        who = {key: body.pop(key) for key in ("user", "drive", "drives") if key in body}
        return self.call("POST", "/api/v1/ui/task/" + route,
                         dict(body, proposal_id=proposal_id), **who)

    def proposed(self, **body):
        status, out = self.suggest(**body)
        self.assertEqual((status, out["kind"]), (200, office_suggest.TASK), out)
        return out["proposal"]


class SuggestSwitchTest(SuggestHttpCase):
    def test_switched_off_the_chat_is_as_before_and_the_routes_are_closed(self):
        for name, value in (("OFFICE_TASK", office_task.settings({})),
                            ("APP_MODE", self.service.APP_ANALYST)):
            with patch.object(self.service, name, value):
                status, body = self.chat(TASK_QUERY)
                self.assertEqual(status, 200)
                self.assertNotIn("office_proposal", body)
                self.assertNotIn("office_offer", body)
                for route in ("suggest", "proposal", "dismiss", "start"):
                    self.assertEqual(self.proposal(route, "x", query="q"),
                                     (403, {"ok": False, "error": "office_agent_off"}))
        self.assertEqual(self.classifier.calls, [])
        self.assertTrue(all("suggest" not in (job.get("request") or {})
                            for job in self.service.JOBS.list("anna", ROOM + "/")))

    def test_a_client_can_ask_without_the_recognition(self):
        status, body = self.chat(TASK_QUERY, suggest=False)
        self.assertNotIn("office_proposal", body)
        self.assertEqual(self.classifier.calls, [])


class SuggestChatTest(SuggestHttpCase):
    def test_a_task_message_in_task_mode_gets_a_proposal_and_nothing_runs(self):
        status, body = self.chat(TASK_QUERY, office_mode="task")
        self.assertEqual((status, body["backend"]), (200, "office agent (proposal)"))
        proposal = body["office_proposal"]
        self.assertEqual(proposal["items"], [ROOM + "/q3"])
        self.assertEqual(proposal["files"], [ROOM + "/q3/koltseg.csv"])
        self.assertEqual(proposal["recognition"]["by"], office_suggest.FORCED)
        self.assertIn("- koltseg.csv", body["answer"])
        self.assertIn("7", body["answer"])
        # The user chose task mode: no classifier call.
        self.assertEqual(self.classifier.calls, [])
        self.assertEqual(self.model.calls, [])
        kinds = [(job.get("request") or {}).get("kind")
                 for job in self.service.JOBS.list("anna", ROOM + "/")]
        self.assertNotIn(office_task.KIND, kinds)
        status, shown = self.proposal("proposal", proposal["proposal_id"])
        self.assertEqual((status, shown["items"]), (200, [ROOM + "/q3"]))
        # The card is the assistant's turn: the next message sees it.
        status, sent = self.call("POST", "/api/v1/ui/ask", {"query": QUESTION})
        history = self.service.JOBS.get("anna", ROOM + "/", sent["job_id"])["request"]["history"]
        self.assertEqual([turn["role"] for turn in history[-2:]], ["user", "assistant"])
        self.assertEqual(history[-2]["content"], TASK_QUERY)
        self.assertIn("- koltseg.csv", history[-1]["content"])
        self.wait(sent["job_id"])

    def test_task_mode_proposes_even_a_plain_question(self):
        status, body = self.chat("koltseg", office_mode="task")
        self.assertEqual((status, body["office_proposal"]["recognition"]["by"]),
                         (200, office_suggest.FORCED))
        self.assertEqual(self.classifier.calls, [])

    def test_in_chat_mode_a_task_message_is_answered_and_offered_as_a_task(self):
        # R-M3: chat (the default, and anything unknown) never turns into a task.
        for mode in (None, "chat", "TASK", "auto"):
            body = {} if mode is None else {"office_mode": mode}
            status, out = self.chat(TASK_QUERY, **body)
            self.assertEqual(status, 200, out)
            self.assertNotIn("office_proposal", out)
            self.assertNotEqual(out["backend"], "office agent (proposal)")
            offer = out["office_offer"]
            self.assertEqual((offer["kind"], offer["by"], offer["text"]),
                             (office_suggest.TASK, office_suggest.BY_MODEL,
                              office_suggest.text("offer", "hu")))
            # The proposal is ready under the answer: one click starts it.
            self.assertEqual(offer["proposal"]["files"], [ROOM + "/q3/koltseg.csv"])
        self.assertEqual([c[1] for c in self.classifier.calls], ["task"] * 4)
        self.assertEqual(self.model.calls, [])
        status, started = self.proposal("start", offer["proposal"]["proposal_id"])
        self.assertEqual((status, started["kind"]), (202, office_task.KIND), started)
        self.wait(started["job_id"])
        # The answer is the assistant's turn, not a card.
        status, sent = self.call("POST", "/api/v1/ui/ask", {"query": QUESTION})
        history = self.service.JOBS.get("anna", ROOM + "/", sent["job_id"])["request"]["history"]
        self.assertEqual(history[-2]["content"], TASK_QUERY)
        self.assertNotIn("- koltseg.csv", history[-1]["content"])
        self.wait(sent["job_id"])

    def test_a_dismissed_task_mode_proposal_gets_its_chat_answer(self):
        status, body = self.chat(TASK_QUERY, office_mode="task")
        pid = body["office_proposal"]["proposal_id"]
        self.assertEqual(self.proposal("dismiss", pid)[0], 200)
        # What the client sends after Dismiss: the same request, as a chat answer.
        status, body = self.chat(TASK_QUERY, suggest=False)
        self.assertEqual(status, 200)
        self.assertNotIn("office_proposal", body)
        self.assertNotIn("office_offer", body)
        self.assertNotEqual(body["backend"], "office agent (proposal)")
        self.assertTrue(body["answer"].strip())

    def test_no_cue_no_model_call(self):
        status, body = self.chat(QUESTION)
        self.assertEqual(status, 200)
        self.assertNotIn("office_proposal", body)
        self.assertNotIn("office_offer", body)
        self.assertEqual(self.classifier.calls, [])
        self.assertEqual(len(self.proposals), 0)

    def test_uncertain_answers_as_before_and_offers_a_task(self):
        self.classifier.kind = "uncertain"
        status, body = self.chat("Hány tétel van összesen?")
        self.assertEqual(status, 200)
        self.assertNotIn("office_proposal", body)
        self.assertEqual(body["office_offer"], {
            "kind": office_suggest.UNCERTAIN, "by": office_suggest.BY_MODEL,
            "text": office_suggest.text("offer", "hu")})
        self.assertEqual(len(self.proposals), 0)

    def test_a_failing_recogniser_leaves_the_chat_alone(self):
        self.classifier.error = TimeoutError("slow")
        status, body = self.chat(TASK_QUERY)
        self.assertEqual((status, body["office_offer"]["by"]),
                         (200, office_suggest.MODEL_FAILED))
        with patch.object(self.service, "_suggest", side_effect=RuntimeError("broken")):
            status, body = self.chat(TASK_QUERY)
        self.assertEqual(status, 200)
        self.assertNotIn("office_offer", body)
        self.assertNotIn("office_proposal", body)

    def test_a_quick_action_is_never_recognised(self):
        status, sent = self.call("POST", "/api/v1/ui/ask",
                                 {"query": TASK_QUERY, "action": "summary",
                                  "origin": "background"})
        self.assertEqual(status, 202)
        job = self.service.JOBS.get("anna", ROOM + "/", sent["job_id"])
        self.assertNotIn("suggest", job["request"])


class SuggestEndpointTest(SuggestHttpCase):
    def test_the_request_s_parameters_come_with_the_proposal_and_start_with_it(self):
        proposal = self.proposed(query="koltseg kimutatás, fordulónap: 2025. március 7.",
                                 force=True)
        self.assertEqual([(p["name"], p["value"]) for p in proposal["params"]],
                         [(office_suggest.REFERENCE_DATE, "2025-03-07")])
        status, started = self.proposal("start", proposal["proposal_id"],
                                        params={"reference_date": "2025-03-08"})
        self.assertEqual(status, 202, started)
        job = self.service.JOBS.get("anna", ROOM + "/", started["job_id"])
        # The user's value, not the recognised one: the proposal only suggests.
        self.assertEqual(job["request"]["params"], {"reference_date": "2025-03-08"})

    def test_a_question_has_no_proposal_unless_forced(self):
        status, body = self.suggest(QUESTION)
        self.assertEqual((status, body["kind"], body["by"], body["proposal"]),
                         (200, office_suggest.QUESTION, office_suggest.NO_CUE, None))
        status, body = self.suggest("koltseg", force=True)
        self.assertEqual((body["kind"], body["by"]), (office_suggest.TASK, office_suggest.FORCED))
        self.assertEqual(body["proposal"]["items"], [ROOM + "/q3"])
        self.assertIn("koltseg.csv", body["card"])
        self.assertEqual(self.classifier.calls, [])

    def test_the_result_folder_hidden_files_and_other_drives_are_never_proposed(self):
        self.assertEqual(self.upload(OTHER + "/q3/koltseg_masik.csv", CSV, drive=OTHER + "/",
                                     drives=(OTHER + "/",))[0], 202)
        self.worker.drain()
        self.write_rules({"paths": {ROOM + "/misc": {"deny": ["user:anna"]}}})
        proposal = self.proposed(query="koltseg jegyzet riport", force=True)
        self.assertEqual(proposal["files"], [ROOM + "/q3/koltseg.csv"])
        proposal = self.proposed(query="koltseg", force=True, drive=ROOM + "/",
                                 drives=(ROOM + "/", OTHER + "/"))
        self.assertIn(OTHER + "/q3/koltseg_masik.csv", proposal["files"])

    def test_earlier_ai_outputs_are_proposed_only_when_named(self):
        saved = ROOM + "/ViveSec/2026-12/koltseg_heti_jelentes.csv"
        self.assertEqual(self.upload(saved, CSV)[0], 202)
        self.worker.drain()
        proposal = self.proposed(query="koltseg heti jelentes", force=True)
        self.assertNotIn(saved, proposal["files"])
        proposal = self.proposed(query="koltseg_heti_jelentes.csv osszesites", force=True)
        self.assertIn(saved, proposal["files"])

    def test_chat_retrieval_leaves_earlier_ai_outputs_out(self):
        real = self.service.rag_post_json
        self.classifier.kind = office_suggest.QUESTION
        saved = ROOM + "/ViveSec/2026-12/koltseg_heti_jelentes.csv"
        seen = []

        def rag(path, body):
            if path == "/rag/search_context":
                seen.append(body.get("source_paths"))
                return {"contexts": [
                    {"source_path": saved, "text": "old", "title": "t", "chunk_id": "a",
                     "corpus_id": body["corpus_id"], "score": 1.0},
                    {"source_path": ROOM + "/q3/koltseg.csv", "text": "data", "title": "t",
                     "chunk_id": "b", "corpus_id": body["corpus_id"], "score": 0.9}]}
            return real(path, body)

        with patch.object(self.service, "rag_post_json", rag):
            status, body = self.chat("Mennyi a koltseg a harmadik negyedevben?")
            self.assertEqual(status, 200, body)
            paths = [h.get("source_path") or h.get("path") for h in body.get("hits") or []]
            self.assertNotIn(saved, paths)
            self.assertIn(ROOM + "/q3/koltseg.csv", paths, body)
            status, body = self.chat("Mennyi a koltseg a koltseg_heti_jelentes.csv szerint?")
            paths = [h.get("source_path") or h.get("path") for h in body.get("hits") or []]
            self.assertIn(saved, paths)

    def test_files_marked_on_the_drive_are_left_out_of_proposals_and_chat(self):
        # AC9: a demo description with the expected answers beside the data.
        marked = ROOM + "/_kizart/koltseg_bemutato.csv"
        self.assertEqual(self.upload(marked, CSV)[0], 202)
        self.worker.drain()
        proposal = self.proposed(query="koltseg bemutato", force=True)
        self.assertNotIn(marked, proposal["files"])
        self.assertIn(ROOM + "/q3/koltseg.csv", proposal["files"])
        real = self.service.rag_post_json
        self.classifier.kind = office_suggest.QUESTION

        def rag(path, body):
            if path == "/rag/search_context":
                return {"contexts": [
                    {"source_path": marked, "text": "expected", "title": "t", "chunk_id": "a",
                     "corpus_id": body["corpus_id"], "score": 1.0},
                    {"source_path": ROOM + "/q3/koltseg.csv", "text": "data", "title": "t",
                     "chunk_id": "b", "corpus_id": body["corpus_id"], "score": 0.9}]}
            return real(path, body)

        with patch.object(self.service, "rag_post_json", rag):
            status, body = self.chat("Mennyi a koltseg a harmadik negyedevben?")
            self.assertEqual(status, 200, body)
            paths = [h.get("source_path") or h.get("path") for h in body.get("hits") or []]
            self.assertNotIn(marked, paths)
            self.assertIn(ROOM + "/q3/koltseg.csv", paths, body)
            status, body = self.chat("Mennyi a koltseg?", files=[marked])
            self.assertEqual(status, 200, body)
            paths = [h.get("source_path") or h.get("path") for h in body.get("hits") or []]
            self.assertIn(marked, paths)

    def test_content_hits_outside_the_scope_or_hidden_are_dropped(self):
        real = self.service.rag_post_json

        def rag(path, body):
            if path == "/rag/search_context":
                return {"contexts": [{"source_path": OTHER + "/q3/koltseg_masik.csv"},
                                     {"source_path": ROOM + "/misc/jegyzet.txt"}]}
            return real(path, body)

        self.write_rules({"paths": {ROOM + "/misc": {"deny": ["user:anna"]}}})
        with patch.object(self.service, "rag_post_json", rag):
            proposal = self.proposed(query="Tabulate the shipments", force=True)
        self.assertEqual(proposal["files"], [])
        with patch.object(self.service, "rag_post_json", rag):
            self.write_rules({})
            proposal = self.proposed(query="Tabulate the shipments", force=True)
        self.assertEqual(proposal["files"], [ROOM + "/misc/jegyzet.txt"])

    def test_the_column_headers_of_the_scope_s_tables_name_a_table(self):
        # R-M6: the RAG's header lines of the caller's visible tables only.
        for path in (ROOM + "/adat/export_1.csv", ROOM + "/misc/export_2.csv"):
            self.assertEqual(self.upload(path, CSV)[0], 202)
        self.worker.drain()
        real, asked = self.service.rag_post_json, []

        def rag(path, body):
            if path == "/rag/table_headers":
                asked.append(body)
                return {"documents": [
                    {"path": ROOM + "/adat/export_1.csv", "headers": "Columns: Gép | Selejt db"},
                    {"path": ROOM + "/misc/export_2.csv", "headers": "Columns: Selejt"},
                    {"path": OTHER + "/q3/selejt.csv", "headers": "Columns: Selejt"}]}
            return real(path, body)

        self.write_rules({"paths": {ROOM + "/misc": {"deny": ["user:anna"]}}})
        with patch.object(self.service, "rag_post_json", rag):
            proposal = self.proposed(query="Számold ki a selejtarányt", force=True)
        self.assertEqual(proposal["files"], [ROOM + "/adat/export_1.csv"])
        self.assertEqual((len(asked[0]["corpus_ids"]), "access" in asked[0]), (1, True))
        # A failing call leaves the proposal to the names and the content.
        with patch.object(self.service, "rag_post_json",
                          side_effect=self.service.RagError(503, "down")):
            proposal = self.proposed(query="Számold ki a selejtarányt", force=True)
        self.assertEqual(proposal["files"], [])

    def test_a_named_identifier_proposes_the_visible_files_whose_text_writes_it(self):
        # X22: through /rag/match_chunks in the caller's scope and ACL.
        for path in (ROOM + "/beerkezett/K01-K14.txt", ROOM + "/misc/K15.txt"):
            self.assertEqual(self.upload(path, b"x")[0], 202)
        self.worker.drain()
        real, asked = self.service.rag_post_json, []

        def rag(path, body):
            if path == "/rag/match_chunks":
                asked.append(body)
                text = "TVK-2026-118 K01: Mi a teljesitesi hatarido?"
                return {"chunks": [{"source_path": p, "text": text} for p in (
                    ROOM + "/beerkezett/K01-K14.txt", ROOM + "/misc/K15.txt",
                    OTHER + "/q3/K16.txt")]}
            return real(path, body)

        self.write_rules({"paths": {ROOM + "/misc": {"deny": ["user:anna"]}}})
        query = "Válaszold meg a TVK-2026-118 felhívás kérdéseit"
        with patch.object(self.service, "rag_post_json", rag):
            proposal = self.proposed(query=query, force=True)
        self.assertEqual(proposal["files"], [ROOM + "/beerkezett/K01-K14.txt"])
        self.assertEqual((asked[0]["terms"], "access" in asked[0]), (["TVK-2026-118"], True))
        with patch.object(self.service, "rag_post_json",
                          side_effect=self.service.RagError(503, "down")):
            proposal = self.proposed(query=query, force=True)
        self.assertEqual(proposal["files"], [])


class SuggestStartTest(SuggestHttpCase):
    def test_a_started_proposal_runs_on_the_task_path_once(self):
        proposal = self.proposed()
        status, body = self.proposal("start", proposal["proposal_id"])
        self.assertEqual((status, body["kind"], body["proposal_id"]),
                         (202, office_task.KIND, proposal["proposal_id"]))
        status, done = self.wait(body["job_id"])
        self.assertEqual((status, done["task_status"]), (200, office_agent.DONE))
        self.assertEqual(done["result"]["tables"][0]["rows"], [["X", 15], ["Y", 7]])
        self.assertEqual({c[1] for c in self.model.calls}, {"task"})
        job = self.service.JOBS.get("anna", ROOM + "/", body["job_id"])
        self.assertEqual((job["request"]["query"], job["request"]["items"],
                          job["request"]["proposal_id"]),
                         (TASK_QUERY, [ROOM + "/q3"], proposal["proposal_id"]))
        self.assertEqual(self.proposal("start", proposal["proposal_id"])[0], 404)
        self.assertEqual(self.proposal("proposal", proposal["proposal_id"])[0], 404)

    def test_the_caller_changes_the_files_and_the_scope_is_checked_again(self):
        pid = self.proposed()["proposal_id"]
        status, body = self.proposal("start", pid, files=[OTHER + "/q3/x.csv"])
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))
        self.write_rules({"paths": {ROOM + "/q3": {"deny": ["user:anna"]}}})
        status, body = self.proposal("start", pid)
        self.assertEqual((status, body["error"]), (404, "missing"))
        self.write_rules({})
        status, body = self.proposal("start", pid, files=[ROOM + "/q3/koltseg.csv"],
                                     params={"csoport": "X"})
        self.assertEqual(status, 202, body)
        job = self.service.JOBS.get("anna", ROOM + "/", body["job_id"])
        self.assertEqual((job["request"]["items"], job["request"]["params"]),
                         ([ROOM + "/q3/koltseg.csv"], {"csoport": "X"}))
        self.wait(body["job_id"])

    def test_a_proposal_starts_in_the_chat_s_scope_never_a_wider_one(self):
        # R-K5, retest P2 (E02): "Run as a task" from a chat on one drive ran on
        # files of every drive. The proposal keeps the scope it was made in.
        both = (ROOM + "/", OTHER + "/")
        self.assertEqual(self.upload(OTHER + "/q3/koltseg_masik.csv", CSV, drives=both)[0], 202)
        self.worker.drain()

        def start(pid, **body):
            return self.call("POST", "/api/v1/ui/task/start", dict(body, proposal_id=pid),
                             drives=both)

        status, sent = self.call("POST", "/api/v1/ui/ask",
                                 {"query": TASK_QUERY, "office_mode": "task", "drives": [ROOM]},
                                 drives=both)
        self.assertEqual(status, 202, sent)
        status, answer = self.wait(sent["job_id"], drives=both)
        chat_pid = answer["office_proposal"]["proposal_id"]
        status, out = self.call("POST", "/api/v1/ui/task/suggest",
                                {"query": "koltseg", "force": True, "drives": [ROOM],
                                 "conversation_id": "offer"},
                                drives=both)
        self.assertEqual(status, 200, out)
        offer = out["proposal"]
        self.assertEqual(offer["files"], [ROOM + "/q3/koltseg.csv"])
        for pid in (chat_pid, offer["proposal_id"]):
            status, body = start(pid, drives=[ROOM, OTHER])
            self.assertEqual((status, body["error"]), (403, "out_of_scope"))
            status, body = start(pid, files=[OTHER + "/q3/koltseg_masik.csv"])
            self.assertEqual((status, body["error"]), (403, "out_of_scope"))
            status, body = start(pid)
            self.assertEqual(status, 202, body)
            job = self.service.JOBS.get("anna", ROOM + "/", body["job_id"])
            self.assertEqual(job["request"]["scope_drives"], [ROOM])
            self.wait(body["job_id"], drives=both)
        # A proposal of every drive may still be started narrower.
        pid = self.proposed(query="koltseg", force=True, drives=both)["proposal_id"]
        status, body = start(pid, drives=[ROOM], files=[ROOM + "/q3/koltseg.csv"])
        self.assertEqual(status, 202, body)
        job = self.service.JOBS.get("anna", ROOM + "/", body["job_id"])
        self.assertEqual(job["request"]["scope_drives"], [ROOM])
        self.wait(body["job_id"], drives=both)

    def test_a_reopened_conversation_gets_its_proposal_back_until_it_is_used(self):
        # E59: the proposal is server-side; the turn carries its id, the
        # conversation API says what became of it.
        def turns(cid, **who):
            status, body = self.call("POST", "/api/v1/ui/conversations/get",
                                     {"conversation_id": cid}, **who)
            self.assertEqual(status, 200, body)
            return [t for t in body["conversation"]["turns"] if t.get("proposal_id")]

        status, created = self.call("POST", "/api/v1/ui/conversations/create", {})
        task_cid = created["conversation"]["id"]
        status, created = self.call("POST", "/api/v1/ui/conversations/create", {})
        chat_cid = created["conversation"]["id"]
        status, body = self.chat(TASK_QUERY, office_mode="task", conversation_id=task_cid)
        task_pid = body["office_proposal"]["proposal_id"]
        status, body = self.chat(TASK_QUERY, conversation_id=chat_cid)
        chat_pid = body["office_offer"]["proposal"]["proposal_id"]
        for cid, pid, kind in ((task_cid, task_pid, "card"), (chat_cid, chat_pid, "offer")):
            (turn,) = turns(cid)
            self.assertEqual((turn["proposal_id"], turn["proposal_kind"]), (pid, kind))
            self.assertEqual(turn["proposal_state"]["state"], "pending")
            self.assertEqual(turn["proposal_state"]["proposal"]["files"],
                             [ROOM + "/q3/koltseg.csv"])
            # Another user does not get the state, nor the thread.
            self.assertEqual(self.call("POST", "/api/v1/ui/conversations/get",
                                       {"conversation_id": cid}, user="bela")[0], 404)
        # Started (from the other tab): the second start is refused, the turn says so.
        status, started = self.proposal("start", task_pid)
        self.assertEqual(status, 202, started)
        self.assertEqual(self.proposal("start", task_pid)[0], 404)
        self.wait(started["job_id"])
        state = turns(task_cid)[0]["proposal_state"]
        self.assertEqual((state["state"], state["job_id"], state["query"]),
                         ("started", started["job_id"], TASK_QUERY))
        # Dismissed or expired: gone, with no files in the answer.
        self.assertEqual(self.proposal("dismiss", chat_pid)[0], 200)
        self.assertEqual(turns(chat_cid)[0]["proposal_state"], {"state": "expired"})

    def test_another_users_proposal_does_not_exist(self):
        pid = self.proposed()["proposal_id"]
        for route in ("proposal", "start", "dismiss"):
            self.assertEqual(self.proposal(route, pid, user="bela"),
                             (404, {"ok": False, "error": "unknown proposal_id"}))
            self.assertEqual(self.proposal(route, pid, drive=OTHER + "/",
                                           drives=(OTHER + "/",))[0], 404)
        self.assertEqual(self.proposal("proposal", pid)[0], 200)
        self.assertEqual(self.model.calls, [])

    def test_dismiss_and_a_newer_proposal_of_the_conversation_end_it(self):
        first = self.proposed(conversation_id="c1")["proposal_id"]
        other = self.proposed(conversation_id="c2")["proposal_id"]
        second = self.proposed(conversation_id="c1")["proposal_id"]
        self.assertEqual(self.proposal("proposal", first)[0], 404)
        self.assertEqual(self.proposal("proposal", other)[0], 200)
        self.assertEqual(self.proposal("dismiss", second),
                         (200, {"ok": True, "proposal_id": second, "dismissed": True}))
        self.assertEqual(self.proposal("start", second)[0], 404)

    def test_a_previous_task_of_the_conversation_is_a_cue_and_an_anchor(self):
        pid = self.proposed(query="koltseg", force=True, conversation_id="c1")["proposal_id"]
        status, body = self.proposal("start", pid)
        self.assertEqual(status, 202)
        self.wait(body["job_id"])
        status, body = self.suggest("And now only for X?", conversation_id="c1")
        self.assertEqual((body["kind"], body["by"]), (office_suggest.TASK, office_suggest.BY_MODEL))
        self.assertEqual(body["proposal"]["items"], [ROOM + "/q3"])
        self.assertIn("koltseg", self.classifier.calls[-1][0])
        calls = len(self.classifier.calls)
        status, body = self.suggest("And now only for X?")
        self.assertEqual(body["kind"], office_suggest.QUESTION)
        self.assertEqual(len(self.classifier.calls), calls)


class SuggestChosenFilesTest(SuggestHttpCase):
    """R-M6, R-M10: the files the user chose are the proposal, a keyword never
    widens them; a named folder keeps the search inside it."""

    def setUp(self):
        super().setUp()
        for name in ("koltseg_q3_b.csv", "koltseg_q3_c.csv"):
            self.assertEqual(self.upload(ROOM + "/q3/" + name, CSV)[0], 202)
        self.assertEqual(self.upload(ROOM + "/misc/koltseg_misc.csv", CSV)[0], 202)
        self.worker.drain()

    def test_named_files_are_the_proposal_not_their_whole_folder(self):
        proposal = self.proposed(query="Összesítsd a költséget, csak a koltseg.csv és a "
                                       "koltseg_q3_b.csv alapján")
        self.assertEqual(proposal["recognition"]["by"], office_suggest.BY_NAMED)
        self.assertEqual((proposal["items"], proposal["folders"], proposal["basis"]),
                         ([ROOM + "/q3/koltseg.csv", ROOM + "/q3/koltseg_q3_b.csv"], [],
                          office_suggest.FROM_NAMED))

    def test_pointing_back_takes_the_previous_round_s_files(self):
        pid = self.proposed(query="koltseg", force=True, conversation_id="c1")["proposal_id"]
        chosen = [ROOM + "/q3/koltseg.csv", ROOM + "/q3/koltseg_q3_c.csv"]
        status, body = self.proposal("start", pid, files=chosen)
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        proposal = self.proposed(query="Ugyanezekkel a fájlokkal számold ki X-re",
                                 conversation_id="c1")
        self.assertEqual((proposal["items"], proposal["basis"]),
                         (chosen, office_suggest.FROM_PREVIOUS))
        # A pending proposal is the previous round too, when it is the newer one.
        pending = self.proposed(query="koltseg_q3_b.csv osszesites", conversation_id="c1")
        proposal = self.proposed(query="Tabulate the same files by group",
                                 conversation_id="c1")
        self.assertEqual(proposal["items"], pending["items"])
        # Another conversation has no previous round: the search decides.
        proposal = self.proposed(query="Tabulate the same files by group",
                                 conversation_id="c2")
        self.assertEqual(proposal["basis"], office_suggest.FROM_SEARCH)

    def test_a_named_folder_keeps_the_keyword_hits_inside_it(self):
        proposal = self.proposed(query="Összesítsd a koltseg fájlokat", force=True)
        self.assertTrue(any(p.startswith(ROOM + "/q3/") for p in proposal["files"]))
        proposal = self.proposed(query="Összesítsd a koltseg fájlokat a misc mappából",
                                 force=True)
        self.assertEqual(proposal["basis"], office_suggest.FROM_FOLDER)
        self.assertTrue(proposal["files"])
        self.assertTrue(all(p.startswith(ROOM + "/misc/") for p in proposal["files"]),
                        proposal["files"])


class PromptModel(RoleModel):
    """The task model, every prompt kept."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.prompts = []

    def __call__(self, system, user, *args, **kwargs):
        self.prompts.append(user)
        return super().__call__(system, user, *args, **kwargs)

    def seen(self):
        text = "\n".join(self.prompts)
        self.prompts = []
        return text


class FollowUpTest(SuggestHttpCase):
    """R-M7, R-M9, R-M10: a follow-up task reads the conversation and the
    previous result; the result can be refined; a chat follow-up sees the
    conversation's task results. Only the caller's own thread, and only results
    whose files the request may see."""

    def setUp(self):
        super().setUp()
        self.model = PromptModel(group_plan())
        self.histories = []
        generate = self.service.llm.generate

        def capture(*args, **kwargs):
            self.histories.append([dict(turn) for turn in kwargs.get("history") or []])
            return generate(*args, **kwargs)

        patcher = patch.object(self.service.llm, "generate", capture)
        patcher.start()
        self.addCleanup(patcher.stop)

    def thread(self, **who):
        status, body = self.call("POST", "/api/v1/ui/conversations/create", {}, **who)
        self.assertEqual(status, 200, body)
        return body["conversation"]["id"]

    def task_in(self, cid, query=TASK_QUERY, **who):
        status, body = self.call("POST", "/api/v1/ui/ask",
                                 {"query": query, "conversation_id": cid,
                                  "task": {"folders": [ROOM + "/q3"]}}, **who)
        self.assertEqual(status, 202, body)
        self.assertEqual(self.wait(body["job_id"], **who)[1]["status"], "done")
        return body["job_id"]

    def test_a_task_in_a_conversation_reads_it_and_the_previous_result(self):
        cid = self.thread()
        self.chat("Mennyi volt a Q3 költsége?", conversation_id=cid, suggest=False)
        first = self.task_in(cid)
        prompts = self.model.seen()
        self.assertIn("EARLIER MESSAGES", prompts)
        self.assertIn("User: Mennyi volt a Q3 költsége?", prompts)
        self.assertNotIn("PREVIOUS RESULT", prompts)
        view = self.task("get", first)[1]
        self.assertTrue(view["with_context"])
        self.assertEqual(view["root_query"], "Mennyi volt a Q3 költsége?")
        # The next task of the thread gets the first one's result as well.
        second = self.task_in(cid, query="Tedd táblázatba X-re")
        prompts = self.model.seen()
        self.assertIn("ORIGINAL REQUEST: Mennyi volt a Q3 költsége?", prompts)
        self.assertIn("PREVIOUS REQUEST: %s\nPREVIOUS RESULT:" % TASK_QUERY, prompts)
        self.assertIn("X | 15\nY | 7", prompts)
        view = self.task("get", second)[1]
        self.assertEqual((view["follows"], view["query"]), (first, "Tedd táblázatba X-re"))
        # A task outside the thread reads nothing of it.
        self.assertEqual(self.task("get", self.task_in(None))[1]["with_context"], False)
        self.assertNotIn("PREVIOUS RESULT", self.model.seen())

    def test_another_thread_user_or_profile_gets_none_of_it(self):
        cid = self.thread()
        self.chat("Titkos előzmény", conversation_id=cid, suggest=False)
        self.task_in(cid)
        self.model.seen()
        other = self.thread()
        self.task_in(other)
        self.assertNotIn("Titkos", self.model.seen())
        # Another user naming the thread's id: no history, no result.
        self.task_in(cid, user="bela")
        seen = self.model.seen()
        self.assertNotIn("Titkos", seen)
        self.assertNotIn("PREVIOUS RESULT", seen)
        # The other profile's namespace does not hold the thread: none of it.
        with patch.dict("os.environ", {"ADAPTER_CHAT_POLICY": "selectable_hybrid"}):
            status, body = self.call("POST", "/api/v1/ui/ask",
                                     {"query": TASK_QUERY, "conversation_id": cid,
                                      "profile": "grounded",
                                      "task": {"folders": [ROOM + "/q3"]}})
            self.wait(body["job_id"])
        seen = self.model.seen()
        self.assertNotIn("Titkos", seen)
        self.assertNotIn("PREVIOUS RESULT", seen)

    def test_a_chat_follow_up_sees_the_thread_s_task_result(self):
        cid = self.thread()
        self.task_in(cid)
        status, body = self.chat("Tedd táblázatba az előző eredményt", conversation_id=cid,
                                 suggest=False)
        self.assertEqual(status, 200, body)
        history = self.histories[-1]
        self.assertEqual(history[-2]["content"], TASK_QUERY)
        self.assertIn("X | 15", history[-1]["content"])
        # Recorded history stays the chat's own: the task is not written into it.
        turns = self.call("POST", "/api/v1/ui/conversations/get",
                          {"conversation_id": cid})[1]["conversation"]["turns"]
        self.assertFalse(any("X | 15" in turn["content"] for turn in turns))
        # Another thread does not see it, nor does the thread once the file is hidden.
        self.chat("Tedd táblázatba", conversation_id=self.thread(), suggest=False)
        self.assertFalse(any("X | 15" in t["content"] for t in self.histories[-1]))
        self.write_rules({"paths": {ROOM + "/q3/koltseg.csv": {"deny": ["user:anna"]}}})
        self.chat("Tedd táblázatba", conversation_id=cid, suggest=False)
        self.assertFalse(any("X | 15" in t["content"] for t in self.histories[-1]))

    def test_a_narrower_thread_never_gets_a_wider_task_s_result(self):
        both = (ROOM + "/", OTHER + "/")
        self.assertEqual(self.upload(OTHER + "/q3/koltseg.csv", CSV, drives=both)[0], 202)
        self.worker.drain()
        status, body = self.call("POST", "/api/v1/ui/conversations/create",
                                 {"drives": [ROOM]}, drives=both)
        self.assertEqual(status, 200, body)
        cid = body["conversation"]["id"]
        status, sent = self.call("POST", "/api/v1/ui/ask",
                                 {"query": TASK_QUERY, "conversation_id": cid,
                                  "task": {"folders": [ROOM + "/q3", OTHER + "/q3"]}},
                                 drives=both)
        self.assertEqual(status, 202, sent)
        self.wait(sent["job_id"], drives=both)
        status, body = self.call("POST", "/api/v1/ui/ask",
                                 {"query": "Tedd táblázatba", "conversation_id": cid,
                                  "drives": [ROOM], "suggest": False}, drives=both)
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"], drives=both)
        self.assertFalse(any("X | 15" in t["content"] for t in self.histories[-1]))
        # The narrow thread's own history may go into the wider task.
        self.model.seen()
        status, sent = self.call("POST", "/api/v1/ui/ask",
                                 {"query": TASK_QUERY, "conversation_id": cid,
                                  "task": {"folders": [ROOM + "/q3"]}}, drives=both)
        self.wait(sent["job_id"], drives=both)
        self.assertIn("User: Tedd táblázatba", self.model.seen())

    def test_the_result_is_refined_with_the_request_and_its_result(self):
        cid = self.thread()
        first = self.task_in(cid)
        self.model.seen()
        status, body = self.task("refine", first, query="Egészítsd ki a Z csoporttal")
        self.assertEqual((status, body["refines"]), (202, first), body)
        refined = body["job_id"]
        self.wait(refined)
        prompts = self.model.seen()
        self.assertIn("REQUEST: Egészítsd ki a Z csoporttal", prompts)
        self.assertIn("PREVIOUS REQUEST: %s" % TASK_QUERY, prompts)
        self.assertIn("X | 15", prompts)
        # W5: the planner is told to keep what the refinement does not change
        self.assertIn("THIS REQUEST REFINES THE PREVIOUS RESULT", prompts)
        view = self.task("get", refined)[1]
        self.assertEqual((view["items"], view["refines"], view["root_query"]),
                         ([ROOM + "/q3"], first, TASK_QUERY))
        self.assertEqual(self.task("get", first)[1]["refined_by"], refined)
        # R-M13: the list names the refinement after the task it refines.
        listed = {job["job_id"]: job for job in self.call("GET", "/api/v1/ui/jobs")[1]["jobs"]}
        self.assertEqual((listed[refined]["title"], listed[refined]["refines"]),
                         (TASK_QUERY, first))
        self.assertIsNone(listed[first]["title"])
        # A refinement of the refinement keeps the root of the chain.
        status, body = self.task("refine", refined, query="Most kerekítve")
        self.wait(body["job_id"])
        self.assertEqual(self.task("get", body["job_id"])[1]["title"], TASK_QUERY)
        prompts = self.model.seen()
        self.assertIn("ORIGINAL REQUEST: %s" % TASK_QUERY, prompts)
        self.assertIn("PREVIOUS REQUEST: Egészítsd ki a Z csoporttal", prompts)

    def test_a_correction_the_refined_result_does_not_show_is_partial(self):
        """T08: the refinement asks to fix a column; the engine computes the same values,
        so the result is not done whatever the summary says."""
        first = self.task_in(self.thread())
        self.assertEqual(self.task("get", first)[1]["task_status"], "done")
        status, body = self.task("refine", first, query="Javítsd az összegeket")
        self.assertEqual(status, 202, body)
        self.wait(body["job_id"])
        view = self.task("get", body["job_id"])[1]
        self.assertEqual(view["task_status"], "partial", view)

    def test_what_cannot_be_refined(self):
        first = self.task_in(self.thread())
        self.assertEqual(self.task("refine", first, query=" ")[0], 400)
        self.assertEqual(self.task("refine", first, query="x" * 4001)[0], 400)
        self.assertEqual(self.task("refine", first, query="x", user="bela")[0], 404)
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        running = self.task_in_background()
        self.assertTrue(self.model.entered.wait(5))
        self.assertEqual(self.task("refine", running, query="x")[1]["error"], "not_finished")
        self.model.hold.set()
        self.wait(running)
        self.write_rules({"paths": {ROOM + "/q3/koltseg.csv": {"deny": ["user:anna"]}}})
        status, body = self.task("refine", first, query="x")
        self.assertEqual((status, body["error"]), (403, "out_of_scope"))

    def task_in_background(self):
        status, body = self.call("POST", "/api/v1/ui/ask",
                                 {"query": TASK_QUERY, "task": {"folders": [ROOM + "/q3"]}})
        self.assertEqual(status, 202, body)
        return body["job_id"]

    def test_an_answer_in_a_narrower_scope_leaves_the_conversation_out(self):
        both = (ROOM + "/", OTHER + "/")
        self.model = PromptModel(group_plan(questions=[TASK_QUESTION]), [ONE])
        cid = self.thread(drives=both)
        self.chat("Titkos előzmény", conversation_id=cid, suggest=False, drives=both)
        status, sent = self.call("POST", "/api/v1/ui/ask",
                                 {"query": TASK_QUERY, "conversation_id": cid,
                                  "task": {"folders": [ROOM + "/q3"]}}, drives=both)
        self.wait(sent["job_id"], drives=both)
        self.assertIn("Titkos", self.model.seen())
        for who, seen in ((both, True), ((ROOM + "/",), False)):
            status, body = self.task("answer", sent["job_id"], answers={"csoport": "Y"},
                                     drives=who)
            self.assertEqual(status, 202, body)
            self.wait(body["job_id"], drives=who)
            self.assertEqual("Titkos" in self.model.seen(), seen)
            self.service.JOBS.update("anna", ROOM + "/", sent["job_id"], task_answered_by=None)

    def test_a_follow_up_on_the_result_is_proposed_the_previous_files(self):
        self.assertEqual(self.upload(ROOM + "/misc/eredmeny.csv", CSV)[0], 202)
        self.worker.drain()
        pid = self.proposed(query="koltseg", force=True, conversation_id="c1")["proposal_id"]
        status, body = self.proposal("start", pid)
        self.wait(body["job_id"])
        for query in ("Egészítsd ki az előző eredményt a Z csoporttal",
                      "Tedd táblázatba", "Make it a file"):
            proposal = self.proposed(query=query, force=True, conversation_id="c1")
            self.assertEqual((proposal["items"], proposal["basis"]),
                             ([ROOM + "/q3"], office_suggest.FROM_PREVIOUS), query)
        # Without a previous task the words decide nothing.
        proposal = self.proposed(query="Egészítsd ki az előző eredményt", force=True,
                                 conversation_id="c2")
        self.assertNotEqual(proposal["basis"], office_suggest.FROM_PREVIOUS)


if __name__ == "__main__":
    unittest.main()
