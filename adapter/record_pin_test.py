"""Test 8, X16: the record a question names by its identifier is in the context,
its row first, with the time between its dates computed by the box. The RAG and
the model are fakes: these tests show what the model is given, not how well a
real model answers from it.

    python -m unittest record_pin_test
"""
import unittest
from unittest.mock import patch

import llm
import office_task
import record_pin as rp
from store_http_test import ROOM, StandaloneHttpCase

REGISTER = ROOM + "/Szerviz/munkalapok_2026.xlsx"
CONTRACT = ROOM + "/Szerviz/SZ-2024-011_szerzodes.docx"
NOISE = ROOM + "/Szerviz/kiszallasi_jegyzet.txt"

ROW_400 = ("Munkalap: ML-2026-0400; Bejelentés: 2026-09-03 10:00; "
           "Kiszállás: 2026-09-04 15:30; Szerződés: SZ-2024-007")
ROW_456 = ("Munkalap: ML-2026-0456; Bejelentés: 2026-11-02 08:15; "
           "Kiszállás: 2026-11-05 15:15; Szerződés: SZ-2024-011")
ROW_4567 = ("Munkalap: ML-2026-04567; Bejelentés: 2026-11-10 08:00; "
            "Kiszállás: 2026-11-10 12:00; Szerződés: SZ-2024-011")
TABLE = ("Sheet: Munkalapok\nColumns: Munkalap | Bejelentés | Kiszállás | Szerződés\n"
         + "\n".join((ROW_400, ROW_456, ROW_4567)))
CONTRACT_TEXT = ("SZ-2024-011 szolgáltatási szerződés. A szolgáltató a bejelentéstől "
                 "számított 48 órán belül a helyszínre kiszáll.")
QUESTION = ("Hány óra telt el az ML-2026-0456 munkalap bejelentése és a kiszállás között, "
            "és teljesült-e a szerződéses vállalás?")


def chunk(path, text, n=1):
    return {"source_path": path, "text": text, "chunk_id": "%s#%d" % (path, n),
            "score": 0.4, "corpus_id": "c"}


CHUNKS = [chunk(REGISTER, TABLE), chunk(CONTRACT, CONTRACT_TEXT),
          chunk(NOISE, "Kiszállás és bejelentés: a szerződéses vállalás teljesült, "
                       "ML-2026-0400 munkalap, 29 óra 30 perc.")]


def match(term):
    # FTS-like: a prefix of the digits matches too ("0456*" takes "04567").
    head = term[:-1]
    return [dict(c) for c in CHUNKS if head.lower() in c["text"].lower()]


class IdentifiersTest(unittest.TestCase):
    def test_record_codes_not_standards_dates_or_periods(self):
        self.assertEqual(rp.identifiers(QUESTION), ["ML-2026-0456"])
        self.assertEqual(rp.identifiers("A KÁR-2026-4117 és a TAN-FM-19044, az "
                                        "ML-2026-0456-os lap"),
                         ["KÁR-2026-4117", "TAN-FM-19044", "ML-2026-0456"])
        self.assertEqual(rp.identifiers("ISO-9001, EN-1090, Q-3, 2026-11-02, nov-12, "
                                        "A-12 és COVID-19"), [])

    def test_a_serial_number_with_digits_in_its_letters_is_one(self):
        # X51 (UC35): the device serial leads from the work order to its customer
        self.assertEqual(rp.identifiers("ML-2026-0456; US7-22-0198; E-T01-03"),
                         ["ML-2026-0456", "US7-22-0198", "E-T01-03"])
        self.assertEqual(rp.identifiers("ISO9-001, COVID-19 és EN-1090"), [])

    def test_a_longer_identifier_is_not_the_named_one(self):
        self.assertTrue(rp._writes(ROW_456, "ML-2026-0456"))
        self.assertFalse(rp._writes(ROW_4567, "ML-2026-0456"))
        self.assertFalse(rp._writes("ML-2026-0456/2 pótlap", "ML-2026-0456"))

    def test_hours_between_the_dates_of_a_row(self):
        self.assertEqual(rp.elapsed(ROW_456), [
            "Bejelentés 2026-11-02 08:15 -> Kiszállás 2026-11-05 15:15: 79 hours 0 minutes "
            "(3 days 7 hours 0 minutes)"])
        self.assertEqual(rp.elapsed("| ML-1 | 2026-09-03 10:00 | 2026-09-04 15:30 |"),
                         ["2026-09-03 10:00 -> 2026-09-04 15:30: 29 hours 30 minutes "
                          "(1 days 5 hours 30 minutes)"])
        self.assertEqual(rp.elapsed("A: 2026-11-02; B: 2026-11-05 15:15"), [])


class PinTest(unittest.TestCase):
    def search(self):
        # The search's best passages: the noise and the contract, no register.
        return [dict(CHUNKS[2]), dict(CHUNKS[1])]

    def test_the_named_row_goes_first_with_its_hours(self):
        contexts, info = rp.pin(QUESTION, match, self.search(), 4000)
        first = contexts[0]
        self.assertEqual(first["origin"], rp.ORIGIN)
        self.assertEqual(first["source_path"], REGISTER)
        self.assertIn("Row: " + ROW_456, first["text"])
        self.assertNotIn("ML-2026-0400", first["text"])
        self.assertNotIn("04567", first["text"])
        self.assertIn("79 hours 0 minutes", first["text"])
        self.assertIn("Columns: Munkalap | Bejelentés", first["text"])
        # the chunk verbatim, then the contract the row names, then the rest once
        self.assertEqual([c.get("chunk_id") for c in contexts[1:]],
                         [REGISTER + "#1", CONTRACT + "#1", NOISE + "#1"])
        self.assertEqual(contexts[1]["text"], TABLE)
        self.assertEqual(info, {"ids": ["ML-2026-0456"], "rows": {"ML-2026-0456": 1},
                                "linked": ["SZ-2024-011"], "missing": [], "pinned": 2,
                                "complete": True})

    def test_the_serial_leads_on_to_its_customer_and_contract(self):
        # X51 (UC35): work order -> device serial -> register row -> contract
        orders = chunk(REGISTER, "Columns: munkalap | sorozatszam | bejelentes | kiszallas\n"
                       "munkalap: ML-2026-0456; sorozatszam: US7-22-0198; "
                       "bejelentes: 2026-11-02 08:15; kiszallas: 2026-11-05 15:15")
        devices = chunk(ROOM + "/Szerviz/jegyzek.csv",
                        "Columns: sorozatszam | ugyfel | szervizszerzodes\n"
                        "sorozatszam: US5-21-0071; ugyfel: Rétköz Kórház; "
                        "szervizszerzodes: SZ-2024-011\n"
                        "sorozatszam: US7-22-0198; ugyfel: Rétköz Kórház; "
                        "szervizszerzodes: SZ-2024-011")
        corpus = [orders, devices, chunk(CONTRACT, CONTRACT_TEXT)]

        def find(term):
            return [dict(c) for c in corpus if term.lower() in c["text"].lower()]

        contexts, info = rp.pin(QUESTION, find, [], 4000)
        self.assertEqual(info["linked"], ["US7-22-0198", "SZ-2024-011"])
        linked = [c for c in contexts if c["text"].startswith("LINKED RECORD")]
        self.assertEqual(len(linked), 1)
        self.assertIn("LINKED RECORD US7-22-0198", linked[0]["text"])
        self.assertIn("applies to ML-2026-0456", linked[0]["text"])
        self.assertIn("ugyfel: Rétköz Kórház", linked[0]["text"])
        self.assertNotIn("US5-21-0071", linked[0]["text"])
        self.assertIn(CONTRACT + "#1", [c.get("chunk_id") for c in contexts])

    def test_complete_only_when_every_passage_writing_the_record_is_in(self):
        # X48 (test 9, UC07): KRT-0450 was written by 5 chunks, 3 went in: rows may be short;
        # 34/4: the rows are read from MAX_ROW_CHUNKS chunks, more than go in whole
        many = [chunk(REGISTER, ROW_456, n) for n in range(1, rp.MAX_ROW_CHUNKS + 2)]
        _, info = rp.pin(QUESTION, lambda term: [dict(c) for c in many], [], 4000)
        self.assertFalse(info["complete"])
        exact = many[:rp.MAX_ROW_CHUNKS]
        _, info = rp.pin(QUESTION, lambda term: [dict(c) for c in exact], [], 4000)
        self.assertTrue(info["complete"])
        # a match cut at its limit may hold more
        cut = [chunk(NOISE, "egyéb sor", n) for n in range(rp.MATCH_LIMIT - 1)] + exact[:1]
        _, info = rp.pin(QUESTION, lambda term: [dict(c) for c in cut], [], 4000)
        self.assertFalse(info["complete"])
        _, info = rp.pin("Mikor volt az ML-2026-0999 kiszállás?", match, [], 4000)
        self.assertFalse(info["complete"])

    def test_a_code_on_many_invoice_lines_gives_every_row_and_no_single_row_rule(self):
        # 34/4 (UC07): KRT-0450 on two September and two October lines, a two-row chunk each;
        # the October second line was in the fourth chunk and "this row only" bound the
        # September 312 to the October price; the partner P-101 led to another article.
        head = ("Columns: szamlaszam | partner_kod | cikkszam | mennyiseg | egysegar\n")

        def line(no, code, qty, price):
            return ("szamlaszam: %s; partner_kod: P-101; cikkszam: %s; mennyiseg: %d; "
                    "egysegar: %d" % (no, code, qty, price))
        sept = ROOM + "/Penzugy/szamlasorok_2026-09.csv"
        octo = ROOM + "/Penzugy/szamlasorok_2026-10.csv"
        corpus = [
            chunk(sept, head + line("HVK-0218", "KRT-0450", 9850, 312) + "\n"
                  + line("HVK-0231", "KRT-0310", 12260, 198), 1),
            chunk(sept, head + line("HVK-0215", "KRT-0450", 8550, 312) + "\n"
                  + line("HVK-0222", "KRT-0310", 9740, 198), 2),
            chunk(octo, head + line("HVK-0364", "KRT-0450", 10780, 341) + "\n"
                  + line("RT-0425", "RAK-0800", 750, 5350), 1),
            chunk(octo, head + line("NP-1177", "FOL-1190", 400, 90) + "\n"
                  + line("HVK-0367", "KRT-0450", 8320, 341), 2),
            chunk(ROOM + "/Penzugy/partnerek.csv",
                  "Columns: partner_kod | cikkszam\npartner_kod: P-101; cikkszam: KRT-0310"),
        ]

        def find(term):
            return [dict(c) for c in corpus if term.lower() in c["text"].lower()]

        question = "Mennyi a KRT-0450 árhatása októberben?"
        contexts, info = rp.pin(question, find, [], 4000)
        records = [c for c in contexts if c.get("origin") == rp.ORIGIN]
        self.assertEqual(len(records), 1)
        text = records[0]["text"]
        for row in (line("HVK-0218", "KRT-0450", 9850, 312),
                    line("HVK-0364", "KRT-0450", 10780, 341),
                    line("HVK-0367", "KRT-0450", 8320, 341)):
            self.assertIn("Row: " + row, text)
        self.assertNotIn("this row only", text)
        self.assertIn("4 rows", text)
        self.assertIn("File: szamlasorok_2026-10.csv", text)
        self.assertEqual(info["linked"], [])
        self.assertFalse(any("LINKED RECORD" in c["text"] for c in contexts))
        self.assertEqual(info["rows"], {"KRT-0450": 4})
        self.assertTrue(info["complete"])

    def test_a_missing_record_is_said_not_borrowed(self):
        contexts, info = rp.pin("Mikor volt az ML-2026-0999 kiszállás?", match,
                                self.search(), 4000)
        self.assertEqual(info["missing"], ["ML-2026-0999"])
        self.assertEqual(contexts[-1]["origin"], "search-note")
        self.assertIn("ML-2026-0999", contexts[-1]["text"])
        self.assertEqual(len(contexts), 3)

    def test_the_scope_and_the_budget_hold(self):
        contexts, info = rp.pin(QUESTION, match, self.search(), 4000,
                                allowed=lambda path: path != REGISTER)
        self.assertEqual(info["missing"], ["ML-2026-0456"])
        self.assertFalse(any(c.get("source_path") == REGISTER for c in contexts))
        contexts, _ = rp.pin(QUESTION, match, self.search(), 10)
        # the record and its chunk stay, the search's passages do not fit
        self.assertEqual([c.get("chunk_id") for c in contexts], [None, REGISTER + "#1"])

    def test_no_identifier_leaves_the_search(self):
        search = self.search()
        self.assertEqual(rp.pin("Mi a szerződéses vállalás?", match, search, 4000),
                         (search, None))


class ServiceTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.seen = {}
        self.calls = []
        for path in (REGISTER, CONTRACT, NOISE):
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body):
        self.calls.append(path)
        if path == "/rag/search_context":
            return {"contexts": [dict(CHUNKS[2]), dict(CHUNKS[1])][:body["top_k"]]}
        if path == "/rag/match_chunks":
            return {"chunks": [c for term in body["terms"] for c in match(term)]}
        if path == "/rag/table_headers":
            return {"documents": []}
        return {"ok": True}

    def generate(self, question, contexts, **kwargs):
        self.seen["contexts"] = contexts
        return "79 óra telt el [#1].", "fake"

    def ask(self, office=True, pin=True):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(self.service, "RECORD_PIN", pin),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(llm, "condense", side_effect=lambda q, h, lang=None: (q, False)),
                   patch.object(llm, "generate", self.generate)]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        for patcher in patches:
            patcher.start()
        try:
            return self.service._answer(
                "anna", ROOM + "/", QUESTION, 5, "Hungarian",
                access=self.service.ACL.access_for("anna", None, None))
        finally:
            for patcher in reversed(patches):
                patcher.stop()

    def test_the_office_chat_gets_the_named_row(self):
        result = self.ask()
        first = self.seen["contexts"][0]
        self.assertEqual(first["origin"], rp.ORIGIN)
        self.assertIn(ROW_456, first["text"])
        self.assertIn("79 hours", first["text"])
        self.assertIn(CONTRACT, [c.get("source_path") for c in self.seen["contexts"]])
        self.assertEqual(result["record_pin"]["rows"], {"ML-2026-0456": 1})

    def test_the_source_card_shows_the_row_not_the_instruction(self):
        # X31: "NAMED RECORD ...: the row of the sources ..." was on the card.
        result = self.ask()
        card = result["citations"][0]
        self.assertEqual(REGISTER, card["path"])
        self.assertEqual(ROW_456, card["snippet"])
        self.assertEqual(ROW_456, result["hits"][0]["snippet"])
        self.assertIn("NAMED RECORD", self.seen["contexts"][0]["text"])

    def test_the_matrix_chat_too_and_it_can_be_switched_off(self):
        self.ask(office=False)
        self.assertIn(ROW_456, self.seen["contexts"][0]["text"])
        result = self.ask(office=False, pin=False)
        self.assertNotIn("record_pin", result)
        self.assertFalse(any(ROW_456 in (c.get("text") or "") for c in self.seen["contexts"]))


if __name__ == "__main__":
    unittest.main()
