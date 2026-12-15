"""Test 20, AJ12: the register row a question's documents point to by their codes (a fault
code, a lot inside a lot range) is in the context. The RAG and the model are fakes: these
tests show what the model is given, not how well a real model answers from it.

    python -m unittest linked_records_test
"""
import unittest

import linked_records as lr
import record_pin

ROOM = "/storage/drives/qa/Reklamacio"
COMPLAINT = ROOM + "/RK-2027-0114_reklamacio.docx"
REPORT = ROOM + "/SZJ-2027-0310_szervizjelentes.docx"
REGISTER = ROOM + "/helyesbito_intezkedesek.csv"
OTHER = "/storage/drives/qa/Masik/HX-2027-0001_jegyzet.txt"

COMPLAINT_TEXT = ("Reklamáció száma: RK-2027-0114\nTermék: AquaDos AD-40 adagolószivattyú\n"
                  "Sorozatszám: AD4-25-20417\nGyártási tétel: T3315\n"
                  "A szivattyú háromszor leállt túlnyomás-riasztással.")
REPORT_TEXT = ("Szervizjelentés: SZJ-2027-0310\nKapcsolódó reklamáció: RK-2027-0114\n"
               "Eszköz: AD-40, sorozatszám AD4-25-20417, tétel T3315\n"
               "A nyomásszenzor elhangolódott. Hibakód: NY-TUL (hamis túlnyomás-riasztás).")
HEAD = "Columns: azonosito | hibakod | erintett_tetelek | felelos | hatarido | allapot"
ROW_02 = ("azonosito: HI-2027-002; hibakod: NY-VIL; erintett_tetelek: AD-40: T3312, T3318; "
          "felelos: Varga Bence; hatarido: 2027-03-01; allapot: nyitott")
ROW_05 = ("azonosito: HI-2027-005; hibakod: NY-TUL; erintett_tetelek: AD-40: T3313\u2013T3317; "
          "felelos: Dr. Kertész Júlia; hatarido: 2027-04-15; allapot: nyitott, vizsgálat alatt")
ROW_08 = ("azonosito: HI-2027-008; hibakod: NY-JEL; erintett_tetelek: BX-12: T3315; "
          "felelos: Molnár Ádám; hatarido: 2027-02-10; allapot: lezárva")
TABLE = "\n".join((HEAD, ROW_02, ROW_05, ROW_08))


def chunk(path, text, n=1):
    return {"source_path": path, "text": text, "chunk_id": "%s#%d" % (path, n),
            "score": 0.5, "corpus_id": "c"}


def documents():
    return [chunk(COMPLAINT, COMPLAINT_TEXT), chunk(REPORT, REPORT_TEXT)]


def lookup(corpus):
    seen = []

    def match(terms):
        seen.append(list(terms))
        return [dict(c) for c in corpus
                if any(record_pin._writes(c["text"], t) for t in terms)]
    match.seen = seen
    return match


class KeysTest(unittest.TestCase):
    def test_identifiers_capital_codes_and_compact_codes(self):
        self.assertEqual(lr.keys(REPORT_TEXT),
                         ["SZJ-2027-0310", "RK-2027-0114", "AD-40", "AD4-25-20417", "T3315",
                          "NY-TUL"])
        self.assertEqual(lr.keys("ISO-9001, COVID-19, CE-MDR, PDF, 2026-11-30, 2.4.3"), [])

    def test_keys_both_documents_write_go_first(self):
        found, files = lr.case_keys(documents() + [chunk(REGISTER, TABLE)])
        self.assertEqual(files, [COMPLAINT, REPORT])
        self.assertEqual(found[:4], ["RK-2027-0114", "AD-40", "AD4-25-20417", "T3315"])
        self.assertIn("NY-TUL", found)


class TiesTest(unittest.TestCase):
    def test_a_lot_inside_a_range(self):
        self.assertEqual(lr.ties(ROW_05, "T3315"), "T3313\u2013T3317")
        self.assertEqual(lr.ties("tetelek: T3313-3317", "T3315"), "T3313-3317")
        self.assertEqual(lr.ties("tetelek: T3313 to T3317", "T3315"), "T3313 to T3317")
        self.assertIsNone(lr.ties(ROW_05, "T3318"))
        self.assertIsNone(lr.ties("tetelek: T3313\u2013T33170", "T3315"))
        self.assertIsNone(lr.ties("tetelek: L3313\u2013L3317", "T3315"))

    def test_another_lot_or_fault_code_speaks_against(self):
        self.assertTrue(lr.conflicts(ROW_02, "T3315"))
        self.assertTrue(lr.conflicts(ROW_02, "NY-TUL"))
        self.assertFalse(lr.conflicts(ROW_05, "T3315"))
        self.assertFalse(lr.conflicts(ROW_05, "AD4-25-20417"))


class LinkTest(unittest.TestCase):
    def test_the_register_row_of_the_fault_code_and_lot_range(self):
        match = lookup([chunk(REGISTER, TABLE)] + documents())
        contexts, info = lr.link(documents(), match, 4000)
        self.assertEqual(len(match.seen), 1)
        self.assertIn("NY-TUL", match.seen[0])
        self.assertEqual(info["rows"], [ROW_05])
        linked = contexts[2]
        self.assertEqual(linked["origin"], record_pin.ORIGIN)
        self.assertEqual(linked["source_path"], REGISTER)
        self.assertEqual(linked["display"], ROW_05)
        self.assertIn("Row: " + ROW_05, linked["text"])
        self.assertIn(HEAD, linked["text"])
        self.assertIn("T3315 is inside the range T3313\u2013T3317 the row writes", linked["text"])
        self.assertIn("range T3313\u2013T3317, owner, due date, status", linked["text"])
        self.assertIn("NY-TUL", linked["text"])
        self.assertNotIn("HI-2027-002", linked["text"])
        self.assertNotIn("HI-2027-008", linked["text"])
        self.assertEqual([c.get("chunk_id") for c in contexts[:2]],
                         [COMPLAINT + "#1", REPORT + "#1"])

    def test_a_register_passage_already_in_the_context_is_tied_too(self):
        # the lot is only in a range and no key is matched: the row comes from the passage
        contexts, info = lr.link(documents() + [chunk(REGISTER, TABLE)], lambda terms: [],
                                 4000)
        self.assertEqual(info["rows"], [ROW_05])
        self.assertEqual([c.get("origin") for c in contexts],
                         [None, None, record_pin.ORIGIN, None])

    def test_a_row_of_another_record_is_not_linked(self):
        # the same product on another lot, the same lot of another product
        table = "\n".join((HEAD, ROW_02, ROW_08))
        contexts, info = lr.link(documents(), lookup([chunk(REGISTER, table)]), 4000)
        self.assertEqual(info["rows"], [])
        self.assertEqual(len(contexts), 2)

    def test_a_row_naming_an_earlier_complaint_still_ties(self):
        row = ROW_05 + "; elozmeny: RK-2027-0090"
        contexts, info = lr.link(documents(), lookup([chunk(REGISTER, HEAD + "\n" + row)]),
                                 4000)
        self.assertEqual(info["rows"], [row])

    def test_a_record_pin_step_gives_way_to_the_tied_row(self):
        # AL12: record_pin stepped on from the report by the product code (AD-40) and put
        # every row of that product in, saying they apply; the tie (the lot range) was not
        # said, and the row of another lot stood beside it.
        step = record_pin._record_context(
            "AD-40", [(chunk(REGISTER, TABLE), [1, 2])], via="RK-2027-0114")
        self.assertEqual(step["linked_via"], "RK-2027-0114")
        other = dict(chunk(OTHER, "zaj"), origin=record_pin.ORIGIN,
                     text="LINKED RECORD X\nRow: " + ROW_02)
        contexts, info = lr.link(documents() + [step, other], lookup([chunk(REGISTER, TABLE)]),
                                 4000)
        self.assertEqual(info["rows"], [ROW_05])
        texts = [c["text"] for c in contexts]
        self.assertEqual(sum(1 for t in texts if "Row: " + ROW_05 in t), 1)
        self.assertIn("T3315 is inside the range T3313\u2013T3317 the row writes", texts[2])
        self.assertFalse(any("LINKED RECORD AD-40" in t for t in texts))
        # a box context that is not a step stays as it is
        self.assertIn(other, contexts)

    def test_a_step_keeps_its_rows_the_case_does_not_speak_about(self):
        unrelated = "azonosito: HI-2027-011; termek: AD-40; felelos: Fekete Ida"
        table = HEAD + "\n" + ROW_02 + "\n" + unrelated
        step = record_pin._record_context("AD-40", [(chunk(REGISTER, table), [1, 2])],
                                          via="RK-2027-0114")
        contexts, info = lr.link(documents() + [step], lookup([chunk(REGISTER, table)]), 4000)
        self.assertEqual(info["rows"], [])
        kept = [c for c in contexts if c.get("linked_via")]
        self.assertEqual(len(kept), 1)
        self.assertNotIn(ROW_02, kept[0]["text"])
        self.assertNotIn(ROW_02, kept[0]["display"])
        self.assertIn("Row: " + unrelated, kept[0]["text"])

    def test_a_named_record_already_pinned_is_not_repeated(self):
        pinned = {"text": "NAMED RECORD HI-2027-005\nRow: " + ROW_05, "source_path": REGISTER,
                  "origin": record_pin.ORIGIN}
        contexts, info = lr.link([pinned] + documents(), lookup([chunk(REGISTER, TABLE)]),
                                 4000)
        self.assertEqual(info["rows"], [])
        self.assertEqual(len(contexts), 3)

    def test_a_file_the_caller_may_not_read_gives_no_row(self):
        contexts, info = lr.link(documents(), lookup([chunk(REGISTER, TABLE)]), 4000,
                                 allowed=lambda path: path != REGISTER)
        self.assertEqual(info["rows"], [])

    def test_no_document_codes_no_lookup(self):
        match = lookup([chunk(REGISTER, TABLE)])
        contexts, info = lr.link([chunk(OTHER, "Csak szöveg, kód nélkül.")], match, 4000)
        self.assertIsNone(info)
        self.assertEqual(match.seen, [])

    def test_the_weakest_search_passage_makes_room(self):
        noise = chunk(OTHER, "zaj " * 300)
        contexts, info = lr.link(documents() + [noise], lookup([chunk(REGISTER, TABLE)]),
                                 lr.record_pin.estimate_tokens(COMPLAINT_TEXT) +
                                 lr.record_pin.estimate_tokens(REPORT_TEXT) + 200)
        self.assertEqual(info["rows"], [ROW_05])
        self.assertNotIn(OTHER, [c.get("source_path") for c in contexts])


if __name__ == "__main__":
    unittest.main()
