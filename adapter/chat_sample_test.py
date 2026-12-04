"""E32 S6 and S7 in the chat: an Office chat request on a sample reads the
sample whole and gets the approved company fields as a source it may cite;
the Matrix AI is unchanged. The RAG and the model are fakes: these tests say
nothing about a real model's answer."""
import os
import unittest
from unittest.mock import patch

import company_profile as cp
import llm
import office_task
import templates
from store_http_test import ROOM, StandaloneHttpCase

SAMPLE = ROOM + "/minta/Jegyzokonyv_2026-11-19.docx"
NOTES = ROOM + "/adat/jegyzet.txt"
OLD = ROOM + "/adat/korabbi_jegyzokonyv.docx"
QUERY = "Írd meg a mai vezetői értekezlet jegyzőkönyvét a minta szerint a jegyzetből."


class ChatSampleTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.company = cp.CompanyProfile(templates.TemplateStore(
            os.path.join(self.dir.name, "templates")))
        for field, value, level in (("name", "Északi Fény Logisztika Kft.", "public"),
                                    ("tax_number", "29876543-2-41", "internal"),
                                    ("representation", "Kovács Anna", "confidential")):
            state = self.company.save_fact({"group": "legal", "field": field, "value": value,
                                            "classification": level}, "admin",
                                           self.company.state()["revision"])
            self.company.set_state(state["facts"][-1]["id"], "effective", "admin",
                                   self.company.state()["revision"])
        self.calls = []
        patcher = patch.object(self.service, "COMPANY", self.company)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/rag/document_context":
            return {"contexts": [{"text": "Jegyzőkönyv\nKészült: ...\nHatározatok ...",
                                  "source_path": body["source_path"], "chunk_id": "whole",
                                  "page_number": 1}],
                    "document": {"source_path": body["source_path"], "chunks_total": 1,
                                 "chunks_used": 1, "truncated": False}}
        if path == "/rag/search_context":
            return {"contexts": [{"text": "Jelen: Kovács Anna", "source_path": NOTES,
                                  "chunk_id": "n1"},
                                 {"text": "Határozatok", "source_path": SAMPLE,
                                  "chunk_id": "part"}], "debug": {"retrieval": "hybrid"}}
        return {"ok": True}

    def ask(self, query=QUERY, files=(SAMPLE, NOTES), office=True):
        seen = {}

        def generate(question, contexts, **kwargs):
            seen.update(kwargs, contexts=contexts)
            return "Jegyzőkönyv [#1]", "fake"

        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "generate", generate)]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        for patcher in patches:
            patcher.start()
        access = self.service.ACL.access_for("anna", None, None)
        try:
            result = self.service._answer("anna", ROOM + "/", query, 5, "Hungarian",
                                          files=list(files), access=access)
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        return result, seen

    def paths(self, kind):
        return [body.get("source_path") if kind == "/rag/document_context"
                else body.get("source_paths") for path, body in self.calls if path == kind]

    def test_the_office_chat_reads_a_sample_whole_and_may_cite_the_profile(self):
        result, seen = self.ask()
        self.assertEqual(self.paths("/rag/document_context"), [SAMPLE])
        self.assertEqual(self.paths("/rag/search_context"), [[NOTES]])
        contexts = seen["contexts"]
        self.assertEqual([c.get("chunk_id") for c in contexts], ["whole", "n1", None])
        company = contexts[-1]
        self.assertEqual((company["origin"], company["source_path"]),
                         ("company-profile", None))
        self.assertTrue(company["text"].startswith("Cégprofil – adminisztrátor által"))
        self.assertIn("- Adószám: 29876543-2-41", company["text"])
        self.assertNotIn("Kovács Anna", company["text"])
        self.assertEqual((seen["task"], seen["sample"]), ("sample", SAMPLE))
        self.assertEqual((result["sample"], result["retrieval_debug"]["retrieval"]),
                         (SAMPLE, "sample"))
        profile = [c for c in result["citations"] if c.get("origin")]
        self.assertEqual([(c["path"], c["title"]) for c in profile],
                         [(None, "Cégprofil – adminisztrátor által jóváhagyva")])
        self.assertIn("Cégprofil – adminisztrátor által jóváhagyva",
                      result["answer"].split("Felhasznált források")[-1])

    def test_a_sample_named_by_the_request_alone(self):
        _, seen = self.ask("A minta alapján írd meg a mai jegyzőkönyvet.", (OLD, NOTES))
        self.assertEqual(self.paths("/rag/document_context"), [OLD])
        self.assertEqual(seen["sample"], OLD)
        self.calls.clear()
        _, seen = self.ask("Mi volt a döntés?", (OLD, NOTES))
        self.assertEqual(self.paths("/rag/document_context"), [])
        self.assertNotIn("sample", seen)
        self.assertEqual(seen["contexts"][-1]["chunk_id"], "part")

    def test_a_sample_named_alone_searches_nothing_else(self):
        # Empty source_paths would search the whole scope: only the sample is read.
        _, seen = self.ask(files=(SAMPLE,))
        self.assertEqual(self.paths("/rag/document_context"), [SAMPLE])
        self.assertEqual(self.paths("/rag/search_context"), [])
        self.assertEqual(seen["sample"], SAMPLE)

    def test_the_matrix_chat_is_unchanged(self):
        result, seen = self.ask(office=False)
        self.assertEqual(self.paths("/rag/document_context"), [])
        self.assertEqual(self.paths("/rag/search_context"), [[SAMPLE, NOTES]])
        self.assertNotIn("sample", seen)
        self.assertIsNone(seen.get("task"))
        self.assertFalse(any(c.get("origin") == "company-profile" for c in seen["contexts"]))
        self.assertNotIn("sample", result)


class SamplePromptTest(unittest.TestCase):
    def test_the_sample_instruction_keeps_the_grounding_rules(self):
        contexts = [{"text": "Jegyzőkönyv", "source_path": SAMPLE}]
        with patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_ollama_up", return_value=True), \
                patch.object(llm, "_chat", return_value=("ok", 0, 0)) as chat:
            llm.generate(QUERY, contexts, lang="Hungarian", task="sample", sample=SAMPLE,
                         profile="hybrid", office={"drives": ["iroda"]})
            llm.generate(QUERY, contexts, lang="Hungarian")
        (system, user), _ = chat.call_args_list[0]
        self.assertIn("STRICT RULES:", system)
        self.assertIn("SAMPLE: the passages of %s are a SAMPLE" % SAMPLE, user)
        self.assertIn("write [KITÖLTENDŐ] instead", user)
        self.assertIn("approved company profile is a source", user)
        self.assertNotIn("SAMPLE:", chat.call_args_list[1][0][1])
        self.assertIn("approved company profile", cp.HEADER)


if __name__ == "__main__":
    unittest.main()
