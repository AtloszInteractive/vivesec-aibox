"""E30 A8b over HTTP: a chat message taken for a task gets a proposal of files
instead of an answer; the proposal is started (or changed, or dismissed) by
its owner and runs on the A8 task path. The classifier, the task model and the
RAG are fakes: these tests say nothing about how well a real model sorts
messages or how good a real proposal is."""
import json
import unittest
from unittest.mock import patch

import gpu_gate
import office_agent
import office_suggest
import office_task
from office_task_http_test import CSV, TaskHttpCase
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
    def test_a_task_message_gets_a_proposal_and_nothing_runs(self):
        status, body = self.chat(TASK_QUERY)
        self.assertEqual((status, body["backend"]), (200, "office agent (proposal)"))
        proposal = body["office_proposal"]
        self.assertEqual(proposal["items"], [ROOM + "/q3"])
        self.assertEqual(proposal["files"], [ROOM + "/q3/koltseg.csv"])
        self.assertEqual(proposal["recognition"]["by"], office_suggest.BY_MODEL)
        self.assertIn("- koltseg.csv", body["answer"])
        self.assertIn("7", body["answer"])
        self.assertEqual([c[1] for c in self.classifier.calls], ["task"])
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


if __name__ == "__main__":
    unittest.main()
