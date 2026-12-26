"""R-K9 / K2: the Office chat's retrieval (chat_focus), its "not found" answer and
the upload filter. The RAG and the model are fakes: these tests show which files
the passages may come from and what the box says, not how well a real model
answers or how good the real embedding's ranking is (harness: usecase_eval.py chat)."""
import json
import tempfile
import unittest
import uuid
from unittest.mock import patch

import chat_focus as cf
import gpu_gate
import jobstore
import llm
import office_task
from store_http_test import ROOM, StandaloneHttpCase

D = "/storage/drives/room"


def ctx(path, score=0.5, text=None, chunk=1):
    return {"source_path": path, "text": text or "szöveg %s" % path, "score": score,
            "chunk_id": "%s#%d" % (path, chunk)}


class FakeSearch:
    """search(question, top_k, max_tokens, source_paths) over a fixed ranking."""

    def __init__(self, ranked):
        self.ranked = ranked
        self.calls = []

    def __call__(self, question, top_k, max_tokens, source_paths=None):
        self.calls.append((top_k, list(source_paths or [])))
        allowed = set(source_paths or [])
        hits = sorted((c for c in self.ranked if not allowed or c["source_path"] in allowed),
                      key=lambda c: -c["score"])
        return [dict(c) for c in hits[:top_k]]


class CodesTest(unittest.TestCase):
    def test_the_codes_a_question_writes(self):
        self.assertEqual(cf.question_codes("UC11: csoportosítsd; UC 3 és K-1042"),
                         [("uc", 11, ""), ("uc", 3, ""), ("k", 1042, "")])
        self.assertEqual(cf.question_codes("UC03v2 auditcsomag"), [("uc", 3, "v2")])

    def test_periods_years_and_standards_are_not_codes(self):
        self.assertEqual(cf.question_codes("W46 és KW 47, Q1, H2, 2026, ISO 13485, v2, a 3. hét"),
                         [])

    def test_a_code_points_to_its_files_and_folders(self):
        files = [D + "/03_Medtech/UC03__audit.xlsx", D + "/03_Medtech/UC03v2__SOP.xlsx",
                 D + "/03_Medtech/UC01__panasz.xlsx", D + "/UC11_Gyartas/lapok.xlsx",
                 D + "/UC11_Gyartas/sub/kezikonyv.pdf", D + "/09_Irodai_sablonok/minta.docx"]
        chosen, basis, folders = cf.focus("A UC11 hibái", files, [D])
        self.assertEqual((chosen, basis, folders),
                         ([D + "/UC11_Gyartas/lapok.xlsx", D + "/UC11_Gyartas/sub/kezikonyv.pdf"],
                          cf.BASIS_CODE, ["UC11_Gyartas", "UC11_Gyartas/sub"]))
        # Without a suffix both versions of a case; with one, only that version.
        self.assertEqual(cf.focus("UC03 auditcsomag", files, [D])[0],
                         [D + "/03_Medtech/UC03__audit.xlsx", D + "/03_Medtech/UC03v2__SOP.xlsx"])
        self.assertEqual(cf.focus("UC3v2", files, [D])[0], [D + "/03_Medtech/UC03v2__SOP.xlsx"])
        # A code no file has, and a plain question: no focus.
        self.assertEqual(cf.focus("UC99 tételei", files, [D]), ([], None, []))
        self.assertEqual(cf.focus("Mikor jár le a szerződés?", files, [D]), ([], None, []))

    def test_a_product_code_on_one_file_is_not_a_group(self):
        # "HX-500 hibái" is about the machine: its manual alone would leave out the
        # maintenance sheets that list its faults.
        files = [D + "/05_Gyartas/HX-500_kezikonyv.pdf", D + "/05_Gyartas/karbantartas.xlsx",
                 D + "/05_Gyartas/K-1042_panasz.pdf", D + "/05_Gyartas/K-1042_valasz.docx",
                 D + "/usecase/v1-UC03/audit.xlsx"]
        self.assertEqual(cf.focus("A HX-500 hibái", files, [D]), ([], None, []))
        # Two files of one code are a matter; a code inside a folder name counts.
        self.assertEqual(cf.focus("K-1042 ügy", files, [D])[0],
                         [D + "/05_Gyartas/K-1042_panasz.pdf", D + "/05_Gyartas/K-1042_valasz.docx"])
        self.assertEqual(cf.focus("UC03 auditcsomag", files, [D])[0],
                         [D + "/usecase/v1-UC03/audit.xlsx"])

    def test_a_named_folder_and_a_code_inside_it(self):
        files = [D + "/03_Medtech/UC03__audit.xlsx", D + "/03_Medtech/UC01__panasz.xlsx",
                 D + "/05_Gyartas/UC03__lap.xlsx"]
        self.assertEqual(cf.focus("a 03_Medtech mappa", files, [D])[:2],
                         ([D + "/03_Medtech/UC01__panasz.xlsx", D + "/03_Medtech/UC03__audit.xlsx"],
                          cf.BASIS_FOLDER))
        self.assertEqual(cf.focus("a 03_Medtech mappában az UC03", files, [D])[0],
                         [D + "/03_Medtech/UC03__audit.xlsx"])


class RetrieveTest(unittest.TestCase):
    MED = D + "/03_Medtech"
    GY = D + "/05_Gyartas"
    SAVED = D + "/ViveSec/2026-12"

    def files(self):
        return [self.MED + "/UC01__szervizlapok.pdf", self.MED + "/UC01__panaszok.xlsx",
                self.GY + "/UC11__karbantartasi_lapok.xlsx", self.GY + "/UC11__kezikonyv.pdf"]

    def keep(self, path):
        return not path.startswith(self.SAVED + "/")

    def test_named_files_are_searched_as_before(self):
        search = FakeSearch([ctx(self.MED + "/UC01__panaszok.xlsx")])
        contexts, info = cf.retrieve("q", search, 5, 4000, self.files(), [D],
                                     named=[self.MED + "/UC01__panaszok.xlsx"])
        self.assertEqual(search.calls, [(5, [self.MED + "/UC01__panaszok.xlsx"])])
        self.assertEqual(info["basis"], cf.BASIS_NAMED)
        self.assertEqual(len(contexts), 1)

    def test_a_code_narrows_the_search_to_its_files(self):
        # The UC01 service sheets rank first, as in the test (J09: UC11 -> UC01).
        search = FakeSearch([ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9),
                             ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.6),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.5)])
        contexts, info = cf.retrieve("UC11: csoportosítsd a tüneteket", search, 5, 4000,
                                     self.files(), [D], keep=self.keep)
        self.assertEqual({c["source_path"] for c in contexts},
                         {self.GY + "/UC11__karbantartasi_lapok.xlsx",
                          self.GY + "/UC11__kezikonyv.pdf"})
        self.assertTrue(all(paths and all("/UC11__" in p for p in paths)
                            for _, paths in search.calls))
        self.assertEqual((info["basis"], info["folders"], info["codes"]),
                         (cf.BASIS_CODE, ["05_Gyartas"], ["uc11"]))

    def test_nothing_in_the_named_place_is_not_answered_from_another_case(self):
        search = FakeSearch([ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9)])
        contexts, info = cf.retrieve("UC11 hibái", search, 5, 4000, self.files(), [D],
                                     keep=self.keep)
        self.assertEqual(contexts, [])
        self.assertEqual((info["basis"], info["folders"]), (cf.BASIS_CODE, ["05_Gyartas"]))

    def test_our_saved_answers_are_left_out_before_the_cut(self):
        # J45: five saved answers to the same question rank first; the old cut of 5
        # then left nothing once they were taken out.
        saved = [ctx(self.SAVED + "/2026-12-04 20%02d valasz.docx" % i, 0.95, chunk=i)
                 for i in range(5)]
        search = FakeSearch(saved + [ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.6),
                                     ctx(self.GY + "/UC11__kezikonyv.pdf", 0.5)])
        contexts, info = cf.retrieve("karbantartási lapok tünetei", search, 5, 4000,
                                     self.files(), [D], keep=self.keep)
        self.assertTrue(contexts)
        self.assertFalse(any(c["source_path"].startswith(self.SAVED) for c in contexts))
        self.assertEqual(search.calls[0][0], cf.POOL_K)

    def test_an_unnamed_question_is_kept_to_the_files_its_words_point_to(self):
        # The pool mixes two cases; the request's words name UC11's files.
        search = FakeSearch([ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9),
                             ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.8),
                             ctx(self.MED + "/UC01__panaszok.xlsx", 0.7),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.6)])
        contexts, info = cf.retrieve("Csoportosítsd a karbantartási lapok tüneteit, nézd meg "
                                     "a kézikönyvet", search, 5, 4000, self.files(), [D],
                                     keep=self.keep)
        self.assertEqual({c["source_path"] for c in contexts},
                         {self.GY + "/UC11__karbantartasi_lapok.xlsx",
                          self.GY + "/UC11__kezikonyv.pdf"})
        self.assertEqual((info["basis"], info["folders"]), (cf.BASIS_FOCUS, ["05_Gyartas"]))

    def test_many_files_are_searched_in_batches_merged_by_score(self):
        files = [self.GY + "/UC11__f%02d.csv" % i for i in range(45)]
        ranked = [ctx(path, 0.1 + i / 100.0) for i, path in enumerate(files)]
        search = FakeSearch(ranked)
        contexts, _ = cf.retrieve("UC11", search, 3, 4000, files, [D])
        self.assertEqual([len(paths) for _, paths in search.calls], [20, 20, 5])
        self.assertEqual([c["source_path"] for c in contexts], files[44:41:-1])
        again, _ = cf.retrieve("UC11", FakeSearch(list(reversed(ranked))), 3, 4000, files, [D])
        self.assertEqual(again, contexts)

    def test_a_general_question_is_searched_where_its_passages_are(self):
        # AJ11: "Miért küldik vissza a termékeinket?" The return log's rows hold the
        # wide search's best passages; a mentor's notes fit the same words by name. The
        # notes took the focus and the log was never searched.
        shop, mentor = D + "/AI Use Case Teszt/11_Webshop", D + "/Mentori jegyzetek"
        log, money = shop + "/naplo_2026Q3.xlsx", D + "/Penzugy/havi_forgalom_2026.xlsx"
        files = [log, shop + "/panaszok_Q3.docx", shop + "/termekleirasok.docx",
                 mentor + "/termekeink_pozicionalasa.docx", mentor + "/visszatero_vasarlok.docx",
                 D + "/Marketing/kampanyterv_2026.docx", money]
        head = "Sheet: Napló\nColumns: Rendelésszám | Dátum | Termék | Visszaküldés oka"
        headers = {log: head, money: "Sheet: Forgalom\nColumns: Hónap | Bruttó forgalom (Ft) "
                                     "| Rendelések | Visszatérítés (Ft)"}
        rows = [ctx(log, 0.63 - i / 200.0, head + "\nRendelésszám: WS-%d; Termék: Lina "
                    "ruha; Visszaküldés oka: Méret nem megfelelő" % i, chunk=i)
                for i in range(10)]
        ranked = rows[:2] + [ctx(files[4], 0.621, "Miért nem térnek vissza a vásárlók? A "
                                 "termékeinket erősebb történettel kell eladni.")]
        ranked += rows[2:] + [ctx(money, 0.46), ctx(files[3], 0.45), ctx(files[1], 0.44),
                              ctx(files[2], 0.43), ctx(files[5], 0.42)]
        contexts, info = cf.retrieve("Miért küldik vissza a termékeinket?", FakeSearch(ranked),
                                     5, 4000, files, [D], headers=headers)
        self.assertEqual((info["basis"], info["folders"]),
                         (cf.BASIS_FOCUS, ["AI Use Case Teszt/11_Webshop"]))
        self.assertEqual({c["source_path"] for c in contexts}, {log})

    def test_the_budget_is_the_rag_s(self):
        long = " ".join(["szó"] * 3000)
        search = FakeSearch([ctx(self.GY + "/UC11__karbantartasi_lapok.xlsx", 0.9, long),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.8)])
        contexts, _ = cf.retrieve("UC11", search, 5, 4000, self.files(), [D])
        self.assertEqual(len(contexts), 2)
        contexts = cf._cut(search.ranked + [ctx(self.GY + "/x.pdf", 0.1, long)], 5, 4000)
        self.assertEqual(len(contexts), 2)

    def test_the_final_cut_leaves_room_for_a_close_second_document(self):
        crowded = [ctx(self.MED + "/one.pdf", 0.9 - i / 100, chunk=i) for i in range(3)]
        others = [ctx(self.GY + "/%s.pdf" % name, score, chunk=i)
                  for i, (name, score) in enumerate(
                      zip("bcdef", (0.87, 0.86, 0.85, 0.84, 0.83)), 1)]
        close = ctx(self.GY + "/answer.pdf", 0.84)
        also_close = ctx(self.GY + "/also.pdf", 0.83)
        chosen = cf._cut(crowded + others + [close, also_close], 8, 4000)
        self.assertEqual(sum(c["source_path"].startswith(self.MED) for c in chosen), 1)
        self.assertIn(close["source_path"], [c["source_path"] for c in chosen])

    def test_a_weighed_focus_the_wide_search_contradicts_gives_way(self):
        # X17 (test 8): "jogosultságának lejártáig" brought three contract passages and
        # the contract list's "Lejárat" column; the weighing picked the legal folder and
        # the answer was "not found (folder: 02_Jogi)". The certificate list holds the
        # person, the ID, the licence and the date.
        jogi, hr = D + "/02_Jogi", D + "/07_HR"
        files = [jogi + "/UC04__szerzodes_v1.docx", jogi + "/UC04__szerzodes_v2.docx",
                 jogi + "/UC04__targyalasi_szabalyzat.docx", jogi + "/UC05__szerzodesgazda_lista.xlsx",
                 hr + "/UC17__tanusitvanyok.xlsx", hr + "/UC17__szerepkorok.xlsx"]
        certificate = ("Dolgozó: Tóth Lajos (D-207); Szerepkör: Targoncavezető; Képzés: K-03 "
                       "targoncavezetői jogosultság; Lejárat: 2026-12-15")
        search = FakeSearch([
            ctx(jogi + "/UC04__szerzodes_v1.docx", 0.8,
                "A Megrendelő jogosult a szerződést felmondani a lejárat előtt."),
            ctx(jogi + "/UC04__szerzodes_v2.docx", 0.75, "A szerződés lejárata 2027-01-31."),
            ctx(jogi + "/UC04__targyalasi_szabalyzat.docx", 0.7, "Aláírásra jogosult a vezető."),
            ctx(hr + "/UC17__tanusitvanyok.xlsx", 0.6, certificate)])
        headers = {jogi + "/UC05__szerzodesgazda_lista.xlsx": "Szerződés Gazda Lejárat",
                   hr + "/UC17__tanusitvanyok.xlsx": "Dolgozó Szerepkör Képzés Lejárat",
                   hr + "/UC17__szerepkorok.xlsx": "Szerepkör Kötelező képzés"}
        question = ("Hány nap van hátra Tóth Lajos (D-207) K-03 targoncavezetői jogosultságának "
                    "lejártáig a 2026-11-20-i állapot szerint?")
        # The weighing alone points to the legal folder (the cause) ...
        self.assertTrue(all("/02_Jogi/" in p for p in
                            cf.proposed(question, search(question, cf.POOL_K, cf.POOL_TOKENS),
                                        files, [D], headers)))
        contexts, info = cf.retrieve(question, search, 5, 4000, files, [D], headers=headers)
        # ... and the answer is searched over the whole scope, said so in the footnote.
        self.assertIn(hr + "/UC17__tanusitvanyok.xlsx", [c["source_path"] for c in contexts])
        self.assertEqual((info["basis"], info["folders"], info.get("fallback")),
                         (cf.BASIS_SEARCH, [], cf.FALLBACK_UNCERTAIN))
        self.assertTrue({c["source_path"] for c in contexts} <= set(files))

    def test_a_name_match_the_wide_search_does_not_back_gives_way(self):
        # X39 (.49, reseller pack): "Hogyan kérek leadvédelmet a partnerportálon?" -
        # a "Kezdje itt" file is named after the portal and lead protection, so the
        # weighing kept the chat to 00_Kezdje-itt; the procedure is in the partner
        # programme's rules, the wide search's best passage.
        start, program = D + "/Vivesec/00_Kezdje-itt", D + "/Vivesec/03_Partnerprogram"
        files = [start + "/Partnerportal_es_leadvedelem_roviden.md", start + "/Olvass_el.md",
                 program + "/Partnerprogram_szabalyzat.pdf", program + "/Jutalek_tabla.xlsx",
                 D + "/Vivesec/01_Termekek/ViVeSecBox_adatlap.pdf"]
        search = FakeSearch([
            ctx(program + "/Partnerprogram_szabalyzat.pdf", 0.8,
                "Leadvédelem kérése: a partner a partnerportálon a Leadek menüben rögzíti az "
                "ügyfelet; a kérelmet 2 munkanapon belül bíráljuk el."),
            ctx(start + "/Partnerportal_es_leadvedelem_roviden.md", 0.7,
                "A partnerportálon érhető el a leadvédelem, az árlista és a marketinganyagok."),
            ctx(start + "/Olvass_el.md", 0.5, "Kezdje itt: a csomag felépítése.")])
        question = "Hogyan kérek leadvédelmet a partnerportálon?"
        # AL9: the programme's rules write "leadvédelem" and "partnerportál" in the near
        # passage's text, the weighing itself picks them now (it picked 00_Kezdje-itt
        # by its name before, and the wide search had to set it right)
        self.assertTrue(all("/03_Partnerprogram/" in p for p in
                            cf.proposed(question, search(question, cf.POOL_K, cf.POOL_TOKENS),
                                        files, [D])))
        contexts, info = cf.retrieve(question, search, 5, 4000, files, [D])
        self.assertEqual(contexts[0]["source_path"], program + "/Partnerprogram_szabalyzat.pdf")
        self.assertEqual((info["basis"], info["folders"]),
                         (cf.BASIS_FOCUS, ["Vivesec/03_Partnerprogram"]))
        self.assertTrue({c["source_path"] for c in contexts} <= set(files))
        # The same files with the rules ranked under the start folder: the focus holds.
        search.ranked[0]["score"] = 0.4
        contexts, info = cf.retrieve(question, search, 5, 4000, files, [D])
        self.assertEqual((info["basis"], info["folders"]),
                         (cf.BASIS_FOCUS, ["Vivesec/00_Kezdje-itt"]))

    def test_the_terms_a_passage_shares_with_the_question(self):
        terms = cf.question_terms("Tóth Lajos (D-207) K-03 targoncavezetői jogosultságának lejártáig")
        self.assertEqual(cf._shared(terms, "Tóth Lajos D-207 Targoncavezető jogosultság Lejárat"), 6)
        self.assertEqual(cf._shared(terms, "A szerződés lejárata"), 1)
        self.assertEqual(cf._shared(terms, "D-2070 kód"), 0)

    def test_widen_searches_the_whole_scope_without_our_outputs(self):
        search = FakeSearch([ctx(self.SAVED + "/valasz.docx", 0.95),
                             ctx(self.MED + "/UC01__szervizlapok.pdf", 0.9),
                             ctx(self.GY + "/UC11__kezikonyv.pdf", 0.6)])
        contexts, info = cf.widen("q", search, 5, 4000, keep=self.keep)
        self.assertEqual(search.calls, [(cf.POOL_K, [])])
        self.assertEqual([c["source_path"] for c in contexts],
                         [self.MED + "/UC01__szervizlapok.pdf", self.GY + "/UC11__kezikonyv.pdf"])
        self.assertEqual((info["basis"], info["folders"], info["fallback"]),
                         (cf.BASIS_SEARCH, [], cf.FALLBACK_NOT_FOUND))

    def test_each_kind_of_document_the_question_compares_gets_passages(self):
        # X42 (reseller demo 03): the invoice's passages outscored the fee table's and
        # the model compared the invoice with nothing.
        demo = D + "/Demo_03"
        files = [demo + "/Invoice_4711.pdf", demo + "/Fees_2026.xlsx", demo + "/Notes.docx"]
        ranked = [ctx(demo + "/Invoice_4711.pdf", 0.9 - i / 100.0, chunk=i) for i in range(6)]
        ranked += [ctx(demo + "/Fees_2026.xlsx", 0.3), ctx(demo + "/Notes.docx", 0.2)]
        contexts, info = cf.retrieve("Demo_03: does the invoice match the fee table?",
                                     FakeSearch(ranked), 5, 4000, files, [D])
        paths = [c["source_path"] for c in contexts]
        self.assertEqual(len(paths), 5)
        self.assertIn(demo + "/Fees_2026.xlsx", paths)
        self.assertEqual(paths.count(demo + "/Invoice_4711.pdf"), 4)
        # One kind asked: the scores decide alone, as before.
        contexts, _ = cf.retrieve("Demo_03: does the invoice add up?", FakeSearch(ranked), 5,
                                  4000, files, [D])
        self.assertEqual({c["source_path"] for c in contexts}, {demo + "/Invoice_4711.pdf"})
        # The budget holds: no room, nothing taken out.
        found = [ctx(demo + "/Invoice_4711.pdf", text=" ".join(["szó"] * 900))]
        self.assertEqual(cf._each_kind("invoice vs fee table", FakeSearch(ranked), "q", 5, 1000,
                                       files, found, lambda p: True, [D]), found)


class CoherenceTest(unittest.TestCase):
    """AJ16 (test 20): a reseller pack's passages and one stray of a test folder that
    writes the question's word ("proxy") but stands far from it by meaning."""

    PACK = D + "/Tudascsomag_v3"
    TEST = D + "/UC12_Szoftverbeallitas"
    Q = "Hogyan állítom be a proxyt?"

    def files(self):
        return [self.PACK + "/02_GYIK/k01.txt", self.PACK + "/02_GYIK/k02.txt",
                self.PACK + "/04_Telepites/k03.txt", self.TEST + "/k04.ini",
                D + "/UC15_Helpdesk/k05.txt"]

    def ranked(self, stray_score):
        return [ctx(self.PACK + "/02_GYIK/k01.txt", 0.72, "Proxy beállítása a menüben"),
                ctx(self.PACK + "/04_Telepites/k03.txt", 0.61, "Tűzfal portok, proxy"),
                ctx(self.TEST + "/k04.ini", stray_score, "proxy_host proxy_port"),
                ctx(self.PACK + "/02_GYIK/k02.txt", 0.55, "Jelszó visszaállítása")]

    def test_a_folder_s_single_weak_passage_gives_way(self):
        info = {}
        contexts = cf.coherent(self.ranked(0.60), 3, 4000, cf.grouping(self.files(), [D]),
                               self.Q, info)
        self.assertEqual([c["source_path"] for c in contexts],
                         [self.PACK + "/02_GYIK/k01.txt", self.PACK + "/04_Telepites/k03.txt",
                          self.PACK + "/02_GYIK/k02.txt"])
        self.assertEqual(info, {"strays": 1})

    def test_a_close_or_better_matching_passage_of_another_folder_stays(self):
        group_of = cf.grouping(self.files(), [D])
        info = {}
        contexts = cf.coherent(self.ranked(0.69), 3, 4000, group_of, self.Q, info)
        self.assertIn(self.TEST + "/k04.ini", [c["source_path"] for c in contexts])
        self.assertEqual(info, {})
        ranked = self.ranked(0.60)
        ranked[2]["text"] = "Hogyan állítom be a proxyt: beállítás proxy"
        contexts = cf.coherent(ranked, 3, 4000, group_of, self.Q)
        self.assertIn(self.TEST + "/k04.ini", [c["source_path"] for c in contexts])

    def test_the_two_main_folders_and_a_pack_s_subfolders_count_as_one(self):
        group_of = cf.grouping(self.files(), [D])
        self.assertEqual(group_of(self.PACK + "/02_GYIK/k01.txt"), "storage/drives/room/Tudascsomag_v3")
        self.assertEqual(group_of(self.PACK + "/04_Telepites/k03.txt"),
                         group_of(self.PACK + "/02_GYIK/k01.txt"))
        # The nearest passage's folder is a main one even when it has one passage.
        found = [ctx(self.TEST + "/k04.ini", 0.8), ctx(self.PACK + "/a.txt", 0.6),
                 ctx(self.PACK + "/b.txt", 0.6, chunk=2), ctx(D + "/UC15_Helpdesk/j.txt", 0.5)]
        gone, main = cf.strays(found, group_of)
        self.assertEqual(len(gone), 1)
        self.assertEqual(len(main), 2)

    def test_named_and_coded_places_are_not_touched(self):
        search = FakeSearch(self.ranked(0.60))
        contexts, info = cf.retrieve(self.Q, search, 3, 4000, self.files(), [D],
                                     named=[self.TEST + "/k04.ini",
                                            self.PACK + "/02_GYIK/k01.txt"])
        self.assertEqual(len(contexts), 2)
        self.assertNotIn("strays", info)

    def test_widen_keeps_its_strays_without_the_scope_s_files(self):
        contexts, _ = cf.widen(self.Q, FakeSearch(self.ranked(0.60)), 3, 4000)
        self.assertIn(self.TEST + "/k04.ini", [c["source_path"] for c in contexts])
        contexts, info = cf.widen(self.Q, FakeSearch(self.ranked(0.60)), 3, 4000,
                                  files=self.files(), roots=[D])
        self.assertNotIn(self.TEST + "/k04.ini", [c["source_path"] for c in contexts])
        self.assertEqual(info.get("strays"), 1)


class LanguageCopyTest(unittest.TestCase):
    """AK13 (test 21): a German question about contract versions on a drive holding the
    case in German (EUR) and a Hungarian copy of it (Ft)."""

    DE = D + "/08_Vertragsversionen"
    HU = D + "/UC04_Szerzodesverziok"
    Q = "Was hat sich in der neuen Version des Rahmenvertrags geändert?"

    @staticmethod
    def lang_of(text):
        return {"de": "German", "hu": "Hungarian", "en": "English"}.get((text or "")[:2], "")

    def files(self):
        return [self.DE + "/Rahmenvertrag_v1.docx", self.DE + "/Rahmenvertrag_v2.docx",
                self.HU + "/Keretszerzodes_v1.docx", self.HU + "/Keretszerzodes_v2.docx"]

    def ranked(self, hu_score):
        return [ctx(self.HU + "/Keretszerzodes_v2.docx", hu_score,
                    "hu 1.4 60 nap; 3.1 12 hónap; 4.3 15 000 000 Ft"),
                ctx(self.DE + "/Rahmenvertrag_v2.docx", 0.53, "de 1.4 60 Tage; 4.3 50.000 EUR"),
                ctx(self.DE + "/Rahmenvertrag_v1.docx", 0.52,
                    "de 1.4 30 Tage; 3.1 24 Monate; 4.3 40.000 EUR"),
                ctx(self.HU + "/Keretszerzodes_v1.docx", hu_score - 0.02,
                    "hu 1.4 30 nap; 4.3 12 000 000 Ft")]

    def test_the_copy_in_the_answer_s_language_is_kept_alone(self):
        info = {}
        contexts = cf.coherent(self.ranked(0.55), 4, 4000, cf.grouping(self.files(), [D]),
                               self.Q, info, "German", self.lang_of)
        self.assertEqual([c["source_path"] for c in contexts],
                         [self.DE + "/Rahmenvertrag_v2.docx", self.DE + "/Rahmenvertrag_v1.docx"])
        self.assertEqual(info, {"other_language": 2})
        # without the answer's language, both stay
        contexts = cf.coherent(self.ranked(0.55), 4, 4000, cf.grouping(self.files(), [D]),
                               self.Q, {})
        self.assertEqual(len(contexts), 4)

    def test_a_clearly_nearer_matter_in_another_language_stays(self):
        info = {}
        contexts = cf.coherent(self.ranked(0.70), 4, 4000, cf.grouping(self.files(), [D]),
                               self.Q, info, "German", self.lang_of)
        self.assertEqual(len(contexts), 4)
        self.assertEqual(info, {})

    def test_a_passage_s_language_is_its_folder_s(self):
        # a policy of terms alone reads as Hungarian; its folder is German
        found = [ctx(self.DE + "/Rahmenvertrag_v1.docx", text="de Vertrag 1.4 3.1"),
                 ctx(self.DE + "/Rahmenvertrag_v2.docx", text="de Vertrag 4.3"),
                 ctx(self.DE + "/Einkaufsrichtlinie.docx", text="hu höchstens 45 Tage"),
                 ctx(self.HU + "/Keretszerzodes_v1.docx", text="hu szerződés 1.4 4.3")]
        self.assertEqual(cf.foreign("de Was hat sich geändert?", found, self.lang_of),
                         [False, False, False, True])
        self.assertIsNone(cf.foreign("?? x", found, self.lang_of))

    def test_a_matter_only_another_language_holds_is_no_copy(self):
        # AL2 (test 22): an English question on the reseller pack held in Hungarian only,
        # an English test folder of another matter beside it within FOREIGN_PENALTY
        pack, test = D + "/TUDASCSOMAG_v3", D + "/UC20_HR_EN"
        files = [pack + "/Licenc_HU.md", pack + "/GYIK_HU.md", test + "/onboarding.txt"]
        found = [ctx(pack + "/Licenc_HU.md", 0.58, "hu éves licenc 2.0 2026-12-06 3.6"),
                 ctx(pack + "/GYIK_HU.md", 0.55, "hu leadvédelem 90 nap 80%"),
                 ctx(test + "/onboarding.txt", 0.52, "en licences per user 90 days 12")]
        self.assertEqual(cf.foreign("en What does the annual licence include?", found,
                                    self.lang_of), [False, False, False])
        # matching only weakly, a folder of another language stands lower all the same
        weak = [dict(c, score=c["score"] - 0.1) for c in found]
        self.assertEqual(cf.foreign("en What does the annual licence include?", weak,
                                    self.lang_of), [True, True, False])
        info = {}
        contexts = cf.coherent(found, 3, 4000, cf.grouping(files, [D]),
                               "What does the annual licence include?", info, "English",
                               self.lang_of)
        self.assertIn(pack + "/Licenc_HU.md", [c["source_path"] for c in contexts])
        self.assertNotIn("other_language", info)
        # an English copy of the same file (its name but for the mark) is one
        found.append(ctx(D + "/Pack_EN/Licenc_EN.md", 0.5, "en annual licence"))
        self.assertEqual(cf.foreign("en What does the annual licence include?", found,
                                    self.lang_of), [True, True, False, False])

    def test_a_translation_s_terms_no_passage_writes_say_nothing(self):
        # the English translation of the German question: the German contracts write none
        # of its words, nor does the leaflet the wide search ranked first
        found = [ctx(self.DE + "/Rahmenvertrag_v2.docx", text="Rahmenvertrag Zahlungsziel")]
        pool = [ctx(D + "/O8_Leaflets/leaflet_01.docx", 0.6, "Read all of this leaflet")]
        text = "Which points of the contract were changed in the new version?"
        self.assertFalse(cf.weak(text, found, pool, [self.DE + "/Rahmenvertrag_v2.docx"]))
        pool[0]["text"] = "The contract points were changed"
        self.assertTrue(cf.weak(text, found, pool, [self.DE + "/Rahmenvertrag_v2.docx"]))
        # one word in two forms counts once
        self.assertEqual(cf.question_terms("changed changes")[0], ["changed"])


class RetargetTest(unittest.TestCase):
    """AJ16: the first search's passages decide whether the question is searched again
    with its translation (the service's retarget); every later search uses it."""

    def test_a_focused_search_keeps_several_clauses_from_one_document(self):
        contract = D + "/08_DE/Vertrag.docx"
        policy = D + "/08_DE/Richtlinie.docx"
        files = [contract, policy]
        ranked = [ctx(contract, 0.70 - i * .01, "de clause %d" % i, chunk=i)
                  for i in range(8)]
        ranked += [ctx(policy, 0.60, "de policy", chunk=20)]
        contexts, _ = cf.retrieve("Was wurde ge?ndert?", FakeSearch(ranked), 6, 4000,
                                 files, [D],
                                 naming="Vertrag und Richtlinie",
                                 lang="German", lang_of=lambda text: "German")
        self.assertEqual(sum(c["source_path"] == contract for c in contexts), 6)

    def test_the_first_search_is_made_again_with_the_retargeted_search(self):
        files = [D + "/Pack/a.txt", D + "/Pack/b.txt"]
        first = FakeSearch([ctx(D + "/Pack/a.txt", 0.5)])
        other = FakeSearch([ctx(D + "/Pack/b.txt", 0.7)])
        seen = []

        def retarget(found):
            seen.append([c["source_path"] for c in found])
            return other, "hol?"
        contexts, _ = cf.retrieve("where?", first, 5, 4000, files, [D], retarget=retarget)
        self.assertEqual(seen, [[D + "/Pack/a.txt"]])
        self.assertEqual(len(first.calls), 1)
        self.assertTrue(other.calls)
        self.assertEqual([c["source_path"] for c in contexts], [D + "/Pack/b.txt"])

    def test_a_focus_doubtful_in_the_translation_s_words_gives_way(self):
        # "how do i back up the box settings": the weighing picks the test folder by
        # its name ("Settings"); only the Hungarian words show the pack's passage
        # writes more of the question.
        test, pack = D + "/UC12_Settings", D + "/Pack/GYIK"
        files = [test + "/settings_notes.txt", pack + "/mentes.txt", pack + "/jelszo.txt"]
        ranked = [ctx(pack + "/mentes.txt", 0.65,
                      "A doboz beállításai az adminfelület Mentés lapján menthetők ki"),
                  ctx(test + "/settings_notes.txt", 0.43, "Settings notes: proxy_host 10.20.0.5"),
                  ctx(pack + "/jelszo.txt", 0.40, "Jelszó visszaállítása")]
        q = "how do i back up the box settings"
        translated = "Hogyan menthetem ki a doboz beállításait?"
        _, plain = cf.retrieve(q, FakeSearch(ranked), 3, 4000, files, [D])
        contexts, crossed = cf.retrieve(q, FakeSearch(ranked), 3, 4000, files, [D],
                                        retarget=lambda found: (FakeSearch(ranked), translated))
        self.assertEqual((plain["basis"], plain["folders"]), (cf.BASIS_FOCUS, ["UC12_Settings"]))
        self.assertEqual(crossed["basis"], cf.BASIS_SEARCH)
        self.assertEqual(contexts[0]["source_path"], pack + "/mentes.txt")

    def test_no_retarget_keeps_the_one_search(self):
        search = FakeSearch([ctx(D + "/Pack/a.txt", 0.5)])
        contexts, _ = cf.retrieve("where?", search, 5, 4000, [D + "/Pack/a.txt"], [D],
                                  retarget=lambda found: None)
        self.assertEqual([paths for _, paths in search.calls].count([]), 1)
        self.assertEqual(len(contexts), 1)


HU_CLAUSES = [
    "%s pont: A Szállító a hibát %d napon belül köteles kijavítani, és a késedelmi kötbér "
    "naponta %d 000 Ft, amelyet a Megrendelő a számlából levonhat." % (n, 10 + i, 100 + i)
    for i, n in enumerate(("3.1", "5.4", "7.3", "9.2", "11.2", "14.2"))]
EN_CLAUSES = [
    "Clause %s: The Supplier shall fix the defect within %d days, and the penalty for delay "
    "is HUF %d,000 per day, which the Customer may deduct from the invoice." % (n, 10 + i, 100 + i)
    for i, n in enumerate(("3.1", "5.4", "7.3", "9.2", "11.2", "14.2"))]


class TranslationTest(unittest.TestCase):
    """AA9 (test 11, .54 demo 08): a Hungarian question on a drive holding the demo's
    contract in Hungarian and in English. The ranking is a fake: the English passages
    rank between the Hungarian ones, as a multilingual embedding ranks a translation."""

    DEMO = D + "/Demo_08"
    HU = DEMO + "/ViVeSec_08_Szerzodes_HU.md"
    EN = DEMO + "/ViVeSec_08_Contract_EN.md"
    Q = "Demo_08: mik a szerződés főbb pontjai?"

    def ranked(self, en_path=None):
        out = []
        for i, (hu, en) in enumerate(zip(HU_CLAUSES, EN_CLAUSES)):
            out.append(ctx(self.HU, 0.9 - i / 10.0, hu, chunk=i))
            out.append(ctx(en_path or self.EN, 0.89 - i / 10.0, en, chunk=i))
        return out

    def clauses(self, contexts):
        return [c["text"].split(" ", 1)[0] if c["source_path"] == self.HU else
                "EN " + c["text"].split(" ")[1].rstrip(":") for c in contexts]

    def test_a_translation_gives_way_to_the_question_language(self):
        files = [self.HU, self.EN]
        contexts, info = cf.retrieve(self.Q, FakeSearch(self.ranked()), 6, 4000, files, [D],
                                     lang="Hungarian", lang_of=llm.detect_lang)
        self.assertEqual(self.clauses(contexts),
                         ["3.1", "5.4", "7.3", "9.2", "11.2", "14.2"])
        self.assertGreater(info["translations"], 0)
        self.assertEqual(info["basis"], cf.BASIS_FOLDER)
        # Without the language (the old call) the two share top_k: 9.2 and later go.
        contexts, info = cf.retrieve(self.Q, FakeSearch(self.ranked()), 6, 4000, files, [D])
        self.assertEqual(self.clauses(contexts),
                         ["3.1", "EN 3.1", "5.4", "EN 5.4", "7.3", "EN 7.3"])
        self.assertNotIn("translations", info)

    def test_the_figures_tell_a_translation_under_another_name(self):
        en = self.DEMO + "/Supply_agreement.md"
        contexts, _ = cf.widen(self.Q, FakeSearch(self.ranked(en)), 6, 4000,
                               lang="Hungarian", lang_of=llm.detect_lang)
        self.assertEqual({c["source_path"] for c in contexts}, {self.HU})
        # A clause the Hungarian text lacks (a figure of its own) stays.
        extra = ctx(en, 0.95, "Clause 15.1: The warranty is 36 months from handover, "
                    "HUF 500,000 cap per claim.", chunk=9)
        contexts, _ = cf.widen(self.Q, FakeSearch(self.ranked(en) + [extra]), 6, 4000,
                               lang="Hungarian", lang_of=llm.detect_lang)
        self.assertEqual(contexts[0]["text"], extra["text"])

    def test_a_document_only_another_language_holds_stays(self):
        ranked = [c for c in self.ranked() if c["source_path"] == self.EN]
        contexts, info = cf.widen(self.Q, FakeSearch(ranked), 5, 4000,
                                  lang="Hungarian", lang_of=llm.detect_lang)
        self.assertEqual(len(contexts), 5)
        self.assertNotIn("translations", info)

    def test_an_english_question_keeps_the_english_and_drops_the_hungarian(self):
        contexts, _ = cf.widen("What are the main clauses?", FakeSearch(self.ranked()), 6,
                               4000, lang="English", lang_of=llm.detect_lang)
        self.assertEqual({c["source_path"] for c in contexts}, {self.EN})
        self.assertEqual(len(contexts), 6)

    def test_another_version_of_the_document_is_not_a_translation(self):
        en = self.DEMO + "/ViVeSec_08_Szerzodes_v2_EN.md"
        hu = self.DEMO + "/ViVeSec_08_Szerzodes_v1_HU.md"
        ranked = [dict(c, source_path=hu if c["source_path"] == self.HU else en)
                  for c in self.ranked()]
        contexts, info = cf.widen(self.Q, FakeSearch(ranked), 6, 4000,
                                  lang="Hungarian", lang_of=llm.detect_lang)
        self.assertEqual(len({c["source_path"] for c in contexts}), 2)
        self.assertNotIn("translations", info)

    def test_named_files_are_never_touched(self):
        contexts, _ = cf.retrieve(self.Q, FakeSearch(self.ranked()), 6, 4000, [], [D],
                                  named=[self.HU, self.EN], lang="Hungarian",
                                  lang_of=llm.detect_lang)
        self.assertIn(self.EN, {c["source_path"] for c in contexts})

    def test_the_figures_of_a_text(self):
        self.assertEqual(cf.figures("9.2 pont: 15 napon belül, 1 200 000 Ft, 2026-ban, 3 fő"),
                         {"9.2", "15", "1200000"})
        self.assertEqual(cf.figures("Clause 9.2: within 15 days, HUF 1,200,000, in 2026"),
                         {"9.2", "15", "1200000"})
        self.assertEqual(cf._name_key(D + "/ViVeSec_08_Contract_EN.md"),
                         cf._name_key(D + "/vivesec-08-contract.pdf"))


class UploadFilterTest(unittest.TestCase):
    def test_requests_go_in_four_languages(self):
        for text in ("A fájl tartalma nincs meg, másold be.",
                     "Kérlek, töltsd fel a fájlt, vagy csatold a dokumentumot.",
                     "Ha feltöltöd az Excel-fájlt, kiszámolom.",
                     "Please paste the content of the file here.",
                     "If you upload the spreadsheet, I can compute it.",
                     "Bitte laden Sie die Datei hoch.",
                     "Upload venligst filen her.",
                     "Vedhæft venligst dokumentet."):
            with self.subTest(text=text):
                self.assertEqual(llm.strip_upload_requests(text), ("", 1))

    def test_the_rest_of_the_answer_stays_verbatim(self):
        text = ("A CAPA-12 nyitott [#1].\nNem találtam a képzési adatokat. Kérlek, másold be "
                "ide a táblázatot.\n- Másold be a fájlt ide.\n- A SOP-7 lejárt [#2].")
        self.assertEqual(llm.strip_upload_requests(text),
                         ("A CAPA-12 nyitott [#1].\nNem találtam a képzési adatokat.\n"
                          "- A SOP-7 lejárt [#2].", 2))

    def test_document_text_tables_negations_are_not_requests(self):
        for text in ("Az SOP szerint töltse fel a tartályt 5 literre [#2].",
                     "| Lépés | Teendő |\n| 1 | Töltsd fel a fájlt |",
                     "> Töltsd fel a fájlt",
                     "A beszállítónak csatolnia kell a tanúsítványt.",
                     "A raktárat fel kell tölteni 200 darabra.",
                     "Nem kell semmit feltöltened.",
                     "Nothing needs to be uploaded.",
                     "```\npaste the file here\n```"):
            with self.subTest(text=text):
                self.assertEqual(llm.strip_upload_requests(text), (text, 0))

    def test_where_it_searched_and_what_to_do_in_four_languages(self):
        hu = llm.office_not_found("Hungarian", ["AI Use Case Teszt"], ["05_Gyartas"])
        self.assertIn("Kerestem itt: AI Use Case Teszt (mappa: 05_Gyartas).", hu)
        self.assertIn("futtassa feladatként", hu)
        many = llm.office_not_found("English", ["Drive"], ["f%d" % i for i in range(8)])
        self.assertIn("I searched: Drive (folder: f0, f1, f2, f3, f4 …).", many)
        for lang, words in (("Hungarian", ("feltöltenie", "feladatként", "mappa: 05_Gyartas")),
                            ("English", ("uploaded", "task", "folder: 05_Gyartas")),
                            ("Danish", ("uploades", "opgave", "mappe: 05_Gyartas")),
                            ("German", ("hochgeladen", "Aufgabe", "Ordner: 05_Gyartas"))):
            hint = llm.office_hint(lang, ["Drive"], ["05_Gyartas"])
            for word in words:
                self.assertIn(word, hint)
        # The Matrix AI's sentence is unchanged; no drive, no "searched" part.
        self.assertNotIn("Kerestem", llm.office_not_found("Hungarian"))


UC = ROOM + "/05_Gyartas"
MED = ROOM + "/03_Medtech"
SAVED = ROOM + "/ViveSec/2026-12"
TEXTS = {
    MED + "/UC01__szervizlapok.pdf": "Szervizlap: HX-500 túlmelegedés, ventilátor csere.",
    UC + "/UC11__karbantartasi_lapok.xlsx": "Gépcsalád HX; tünet: túlmelegedés; javítás.",
    UC + "/UC11__kezikonyv.pdf": "HX-500 kézikönyv: hibakeresési sorrend.",
}
CARD = "Futtassam feladatként? Javasolt fájlok: UC11__karbantartasi_lapok.xlsx"


class ServiceTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.timeouts = []
        self.ranked = [MED + "/UC01__szervizlapok.pdf", UC + "/UC11__karbantartasi_lapok.xlsx",
                       UC + "/UC11__kezikonyv.pdf"]
        self.seen = {}
        self.reply = "A HX gépcsaládnál túlmelegedés ismétlődik [#1]."
        for path in list(TEXTS) + [SAVED + "/2026-12-04 2041 valasz.docx"]:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body, timeout=None):
        self.calls.append((path, body))
        if timeout is not None:
            self.timeouts.append(timeout)
            if getattr(self, "slow_wide", False) and not body.get("source_paths"):
                raise TimeoutError("timed out")
        if path == "/rag/search_context":
            allowed = set(body.get("source_paths") or [])
            hits = [p for p in self.ranked if not allowed or p in allowed][:body["top_k"]]
            return {"contexts": [{"text": TEXTS.get(p, "korábbi mentett válasz"),
                                  "source_path": p, "chunk_id": p + "#1", "score": 0.7}
                                 for p in hits]}
        if path == "/rag/table_headers":
            return {"documents": []}
        return {"ok": True}

    def generate(self, question, contexts, **kwargs):
        self.seen.update(kwargs, contexts=contexts)
        return self.reply, "fake"

    def patches(self, office=True, model=True):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(llm, "condense", side_effect=self.condense)]
        if model:
            patches.append(patch.object(llm, "generate", self.generate))
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        return patches

    def condense(self, question, history, lang=None):
        self.seen["condensed"] = list(history)
        return question, False

    def ask(self, query, office=True, model=True, history=()):
        patches = self.patches(office, model)
        for patcher in patches:
            patcher.start()
        try:
            return self.service._answer(
                "anna", ROOM + "/", query, 5, "Hungarian", history_snapshot=list(history),
                access=self.service.ACL.access_for("anna", None, None))
        finally:
            for patcher in reversed(patches):
                patcher.stop()

    def searched(self):
        return [body for path, body in self.calls if path == "/rag/search_context"]

    def test_an_english_question_on_hungarian_passages_is_searched_in_hungarian_too(self):
        # AJ16: the translation goes with every search as an alternate; off: never.
        asked = []

        def translate(text, lang):
            asked.append((text, lang))
            return "Mi ismétlődik a HX gépcsaládnál?"
        with patch.object(llm, "translate_query", translate):
            result = self.ask("What keeps failing on the HX machines?")
        searched = self.searched()
        self.assertEqual(asked, [("What keeps failing on the HX machines?", "Hungarian")])
        self.assertNotIn("alternates", searched[0])
        self.assertTrue(searched[1:])
        self.assertTrue(all(body["alternates"] == ["Mi ismétlődik a HX gépcsaládnál?"]
                            for body in searched[1:]))
        self.assertEqual(result["office_focus"]["cross_lingual"],
                         {"lang": "Hungarian", "alternates": ["Mi ismétlődik a HX gépcsaládnál?"]})
        self.calls.clear()
        with patch.object(llm, "translate_query", translate), \
                patch.object(self.service, "CROSS_LINGUAL", False):
            result = self.ask("What keeps failing on the HX machines?")
        self.assertEqual(len(asked), 1)
        self.assertFalse(any("alternates" in body for body in self.searched()))
        self.assertNotIn("cross_lingual", result["office_focus"])

    def test_a_code_keeps_the_answer_to_its_case(self):
        result = self.ask("UC11: csoportosítsd az azonos tüneteket gépcsaládonként")
        self.assertEqual({c["source_path"] for c in self.seen["contexts"]},
                         {UC + "/UC11__karbantartasi_lapok.xlsx", UC + "/UC11__kezikonyv.pdf"})
        self.assertTrue(all(body["source_paths"] for body in self.searched()))
        self.assertEqual(self.seen["office"]["folders"], ["05_Gyartas"])
        self.assertEqual(result["office_focus"]["basis"], "code")
        self.assertNotIn("office_weak", result)
        self.assertNotIn("folder_reading", result)

    def test_a_typo_d_folder_name_narrows_and_is_said(self):
        # 42/6 (AE13): "Árajánaltok" searched the whole drive; now its folder, said.
        offer = ROOM + "/Arak/Arajanlatok/ajanlat_01.pdf"
        self.mirror.upsert(offer, file=True, mtime=1, size=1)
        self.ranked = [offer] + self.ranked
        self.reply = "Az ajánlat nettó összege 100 000 Ft [#1]."
        result = self.ask("mi a nettó az Arajanaltok mappában lévő ajánlatban?")
        self.assertTrue(self.searched())
        self.assertTrue(all(body["source_paths"] == [offer] for body in self.searched()))
        self.assertEqual(result["folder_reading"],
                         {"typos": [{"typed": "Arajanaltok", "folder": ROOM + "/Arak/Arajanlatok"}]})
        self.assertIn("„Arajanaltok” mappanevet a(z) „Arak/Arajanlatok” mappaként",
                      result["answer"])

    def test_a_folder_name_found_nowhere_is_said(self):
        result = self.ask("mi a nettó a Szerzodesek mappában lévő ajánlatban?")
        self.assertEqual(result["folder_reading"], {"unknown": "Szerzodesek"})
        self.assertIn("„Szerzodesek” mappát nem találtam", result["answer"])

    def test_a_saved_answer_does_not_empty_the_context(self):
        # J45: saved answers to the same question rank first; the old cut of 5 then
        # left nothing once our own outputs were taken out.
        self.ranked = ["%s/2026-12-04 20%02d valasz.docx" % (SAVED, i)
                       for i in range(5)] + self.ranked
        self.ask("túlmelegedés karbantartási lapok")
        sources = [c["source_path"] for c in self.seen["contexts"]]
        self.assertTrue(sources)
        self.assertFalse(any(s.startswith(SAVED) for s in sources))

    def test_nothing_found_says_where_and_offers_the_task(self):
        self.ranked = [MED + "/UC01__szervizlapok.pdf"]
        jobs_dir = tempfile.TemporaryDirectory()
        self.addCleanup(jobs_dir.cleanup)
        access = self.service.ACL.access_for("anna", None, None)
        req_scope = self.service.scope.resolve(ROOM + "/")
        query = "UC11 tünetei"
        patches = self.patches(model=False) + [
            patch.object(self.service, "JOBS", jobstore.JobStore(jobs_dir.name)),
            patch.object(self.service, "SUGGEST_MODEL",
                         lambda system, user: json.dumps({"kind": "question"}))]
        for patcher in patches:
            patcher.start()
        try:
            results = []
            for suggest in (True, False):
                job_id = uuid.uuid4().hex
                request = {"query": query, "scope_drives": list(req_scope.drive_roots),
                           "access": access.to_dict(), "profile": "grounded", "history": []}
                if suggest:
                    request.update(suggest=True, office_mode="chat")
                self.service.JOBS.create(job_id, "anna", ROOM + "/", request)
                self.service._job_worker(job_id, "anna", ROOM + "/", query, 5, "Hungarian",
                                         history_snapshot=[])
                results.append(self.service.JOBS.get("anna", ROOM + "/", job_id)["result"])
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        offered, declined = results
        self.assertIn("(mappa: 05_Gyartas)", offered["answer"])
        self.assertIn("futtassa feladatként", offered["answer"])
        self.assertNotIn("Rendszerüzenet", offered["answer"])
        self.assertTrue(offered["office_weak"])
        self.assertEqual((offered["office_offer"]["kind"], offered["office_offer"]["by"]),
                         ("uncertain", "not_found"))
        # Turned down ("Dismiss" asks again with suggest: false): the answer alone.
        self.assertNotIn("office_offer", declined)

    def test_an_unchecked_calculation_is_marked_and_a_fabricated_figure_refused(self):
        # X1 (test 8): UC07 Q2 got the defensive reply instead of its answer.
        prices = "KRT-0450: terület 19 100 m², régi egységár 312 Ft/m², új 341 Ft/m²."
        computed = "Árhatás: 19 100 m² × 29 Ft = 553 900 Ft [#1] (312 → 341 Ft/m²)."
        with patch.dict(TEXTS, {UC + "/UC11__karbantartasi_lapok.xlsx": prices}):
            for office, ending in ((True, "használja a „Futtatás feladatként” gombot."),
                                   (False, "Kérjük, ellenőrizze a forrásokban.")):
                self.reply = computed
                result = self.ask("UC11 árhatás", office=office)
                self.assertIn(computed, result["answer"])
                note = [line for line in result["answer"].split("\n")
                        if line.startswith("> A válasz számolt értékét (29, 553 900)")]
                self.assertEqual(len(note), 1, result["answer"])
                self.assertTrue(note[0].endswith(ending), note[0])
                self.assertIn("unchecked calculation noted", result["backend"])
                self.reply = "Árhatás: 650 000 Ft [#1]."
                result = self.ask("UC11 árhatás", office=office)
                # 40/2: the Office chat says why and suggests a task, no figure
                self.assertTrue(result["answer"].startswith(
                    "A válasz egyes számait (számolását) a box nem tudta" if office else
                    "A megadott vállalati dokumentumok alapján a kérdés nem válaszolható meg"),
                    result["answer"])
                self.assertNotIn("650 000", result["answer"])
                self.assertNotIn("számolt értékét", result["answer"])

    def test_an_upload_request_is_taken_out_and_the_box_says_what_to_do(self):
        self.reply = ("A HX gépcsaládnál túlmelegedés ismétlődik [#1]. A javítások eredménye "
                      "nincs meg, másold be ide a fájl tartalmát.")
        result = self.ask("UC11 tünetei")
        self.assertIn("A HX gépcsaládnál túlmelegedés ismétlődik [#1].", result["answer"])
        self.assertNotIn("másold be", result["answer"])
        self.assertIn("> A fájlok a meghajtón vannak, semmit nem kell feltöltenie", result["answer"])
        self.assertIn("(mappa: 05_Gyartas)", result["answer"])
        self.assertTrue(result["office_weak"])
        # Only a request: the box's own not-found answer instead.
        self.reply = "Kérlek, töltsd fel a fájlt."
        result = self.ask("UC11 tünetei")
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertNotIn("töltsd fel", result["answer"])

    def test_a_weighed_focus_not_found_is_asked_again_over_the_scope(self):
        # X17: the weighing's guess (05_Gyartas here) is no limit: its "not found"
        # goes once more to the model with the whole scope's passages, and the
        # footnote then names the drive, not the guessed folder.
        calls = []

        def generate(question, contexts, **kwargs):
            calls.append({"contexts": [c["source_path"] for c in contexts],
                          "office": dict(kwargs.get("office") or {})})
            if len(calls) == 1:
                office = kwargs["office"]
                return llm.office_not_found("Hungarian", office["drives"],
                                            office.get("folders")), "fake"
            return "A HX-500 túlmelegedése a szervizlapon áll [#1].", "fake"

        self.generate = generate
        # The focus's own passage ranks first: the weighing's guess holds until asked.
        self.ranked = [UC + "/UC11__karbantartasi_lapok.xlsx", MED + "/UC01__szervizlapok.pdf",
                       UC + "/UC11__kezikonyv.pdf"]
        result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["office"]["folders"], ["05_Gyartas"])
        self.assertNotIn("folders", calls[1]["office"])
        self.assertIn(MED + "/UC01__szervizlapok.pdf", calls[1]["contexts"])
        self.assertEqual(result["answer"].split("\n")[0],
                         "A HX-500 túlmelegedése a szervizlapon áll [#1].")
        self.assertIn("focus widened", result["backend"])
        self.assertEqual((result["office_focus"]["basis"], result["office_focus"]["fallback"],
                          result["office_focus"]["narrowed"]),
                         ("search", "not_found", ["05_Gyartas"]))
        # The wider search is the caller's own scope and access, never more.
        first, *_, last = self.searched()
        self.assertEqual(last["source_paths"], [])
        self.assertEqual((last["corpus_ids"], last["access"]),
                         (first["corpus_ids"], first["access"]))
        # Still not found: the box's text names where it searched in the end.
        calls.clear()
        self.generate = lambda question, contexts, **kwargs: (llm.office_not_found(
            "Hungarian", kwargs["office"]["drives"], kwargs["office"].get("folders")), "fake")
        result = self.ask("túlmelegedés karbantartási lapok")
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertNotIn("(mappa:", result["answer"])

    def test_no_second_answer_once_the_first_used_the_checks_budget(self):
        # 40/3 (AC3): the widened answer is a whole second one; after a first answer that
        # took the checks' budget (llm.check_budget) it is not asked, the focus's stays.
        calls = []

        def generate(question, contexts, **kwargs):
            calls.append(1)
            office = kwargs["office"]
            return llm.office_not_found("Hungarian", office["drives"],
                                        office.get("folders")), "fake"

        self.generate = generate
        self.ranked = [UC + "/UC11__karbantartasi_lapok.xlsx", MED + "/UC01__szervizlapok.pdf",
                       UC + "/UC11__kezikonyv.pdf"]
        with patch.object(llm, "check_budget", lambda: 0):
            result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("focus widened", result["backend"])
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])

    def test_the_model_s_own_searched_in_the_folder_is_asked_again(self):
        # X39: the model wrote its own not-found naming the folder ("A keresés a …
        # 05_Gyartas mappában futott"), uncited: no answer from the focus.
        calls = []

        def generate(question, contexts, **kwargs):
            calls.append(dict(kwargs.get("office") or {}))
            if len(calls) == 1:
                return ("A keresés a room / 05_Gyartas mappában futott, a lapok csak a "
                        "javításokat sorolják."), "fake"
            return "A HX-500 túlmelegedése a szervizlapon áll [#1].", "fake"

        self.generate = generate
        self.ranked = [UC + "/UC11__karbantartasi_lapok.xlsx", MED + "/UC01__szervizlapok.pdf",
                       UC + "/UC11__kezikonyv.pdf"]
        result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["folders"], ["05_Gyartas"])
        self.assertIn("focus widened", result["backend"])
        # A cited answer from the focus is its answer: not asked again.
        calls.clear()
        self.generate = lambda question, contexts, **kwargs: (
            calls.append(1) or ("A 05_Gyartas lapjain a HX túlmelegszik [#1].", "fake"))
        result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["office_focus"]["basis"], "focus")

    def test_an_uncited_answer_with_the_focus_s_codes_is_not_asked_again(self):
        # 41/2 (AD2, .58 demo 01): an uncited reply letter naming the folder but writing
        # the focus passages' serial and job numbers used the focus: no second answer
        calls = []
        self.generate = lambda question, contexts, **kwargs: (calls.append(1) or (
            "Tisztelt Partnerünk! A 05_Gyartas lapjai szerint a HX2026-0412 sorozatszámú "
            "gépet a KJ-2026-17 munkalapon javítottuk.", "fake"))
        self.ranked = [UC + "/UC11__karbantartasi_lapok.xlsx", MED + "/UC01__szervizlapok.pdf",
                       UC + "/UC11__kezikonyv.pdf"]
        with patch.dict(TEXTS, {UC + "/UC11__karbantartasi_lapok.xlsx":
                                "Gépcsalád HX; sorozatszám HX2026-0412; munkalap KJ-2026-17; "
                                "tünet: túlmelegedés; javítás."}):
            result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("focus widened", result["backend"])
        self.assertEqual(result["office_focus"]["basis"], "focus")
        # 42/1 (AE1, .59 demo 01): its "a részletes … nem szerepel" reads as no not-found
        # once it writes the focus's codes
        calls.clear()
        self.generate = lambda question, contexts, **kwargs: (calls.append(1) or (
            "Tisztelt Partnerünk! A HX2026-0412 sorozatszámú gépet a KJ-2026-17 munkalapon "
            "javítottuk; a részletes mérési jegyzőkönyv a levélben nem szerepel.", "fake"))
        with patch.dict(TEXTS, {UC + "/UC11__karbantartasi_lapok.xlsx":
                                "Gépcsalád HX; sorozatszám HX2026-0412; munkalap KJ-2026-17; "
                                "tünet: túlmelegedés; javítás."}):
            result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("focus widened", result["backend"])

    def test_a_widening_that_does_not_fit_keeps_the_focus_s_answer(self):
        # 42/1 (AE1): the wide search and the second answer share what is left of the
        # checks' budget; a search past it or a failed second answer keeps the first one
        first = llm.office_not_found("Hungarian", ["room"], ["05_Gyartas"])
        calls = []

        def generate(question, contexts, **kwargs):
            calls.append(gpu_gate.remaining())
            if len(calls) == 1:
                return first, "fake"
            return None, "error: timed out"

        self.generate = generate
        self.ranked = [UC + "/UC11__karbantartasi_lapok.xlsx", MED + "/UC01__szervizlapok.pdf",
                       UC + "/UC11__kezikonyv.pdf"]
        with patch.object(llm, "check_budget", lambda: 100):
            result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 2)
        self.assertTrue(0 < calls[1] <= 100, calls)
        self.assertTrue(self.timeouts and all(0 < t <= 100 for t in self.timeouts),
                        self.timeouts)
        self.assertEqual(result["answer"].split("\n")[0], first.split("\n")[0])
        self.assertNotIn("focus widened", result["backend"])
        self.assertEqual(result["office_focus"]["basis"], "focus")
        calls.clear()
        self.slow_wide = True
        result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("focus widened", result["backend"])
        self.assertEqual(result["answer"].split("\n")[0], first.split("\n")[0])

    def test_a_not_found_the_whole_scope_confirms_names_the_drive(self):
        # X39: the wide search brought the same passages: it was searched over the
        # drive, and the footnote does not send the user to the folder.
        self.ranked = [UC + "/UC11__karbantartasi_lapok.xlsx", UC + "/UC11__kezikonyv.pdf"]
        calls = []

        def generate(question, contexts, **kwargs):
            calls.append(1)
            office = kwargs["office"]
            return llm.office_not_found("Hungarian", office["drives"],
                                        office.get("folders")), "fake"

        self.generate = generate
        result = self.ask("túlmelegedés karbantartási lapok")
        self.assertEqual(len(calls), 1)
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertNotIn("05_Gyartas", result["answer"])
        self.assertEqual((result["office_focus"]["basis"], result["office_focus"]["narrowed"]),
                         ("search", ["05_Gyartas"]))

    def test_a_code_s_not_found_is_not_widened(self):
        # R-K9: a case the question names by its code is never answered from another.
        self.reply = llm.office_not_found("Hungarian", ["room"], ["05_Gyartas"])
        result = self.ask("UC11 tünetei")
        self.assertTrue(all(body["source_paths"] for body in self.searched()))
        self.assertEqual(result["office_focus"]["basis"], "code")
        self.assertNotIn("focus widened", result["backend"])

    def test_the_matrix_ai_is_unchanged(self):
        self.reply = "Kérlek, töltsd fel a fájlt."
        result = self.ask("UC11: csoportosítsd a tüneteket", office=False)
        self.assertIn("töltsd fel", result["answer"])
        self.assertEqual([(b["top_k"], b["source_paths"]) for b in self.searched()], [(5, [])])
        self.assertNotIn("office_focus", result)
        self.assertNotIn("office", self.seen)

    def test_a_dismissed_card_is_not_the_conversation(self):
        # T04: "Dismiss" asks the same question again; the card is not an answer.
        query = "UC11: csoportosítsd a tüneteket"
        history = [{"role": "user", "content": query},
                   {"role": "assistant", "content": CARD, "proposal_id": "p1",
                    "proposal_kind": "card"}]
        self.ask(query, history=history)
        self.assertEqual(self.seen["history"], [])
        self.assertNotIn("condensed", self.seen)
        self.assertTrue(self.seen["contexts"])
        # An answer with an offer under it stays in the conversation.
        earlier = [{"role": "user", "content": "Mi a HX-500?"},
                   {"role": "assistant", "content": "Egy gép [#1].", "proposal_id": "p2",
                    "proposal_kind": "offer"}]
        self.ask(query, history=earlier + history)
        self.assertEqual(self.seen["history"], earlier)
        self.assertEqual(self.seen["condensed"], earlier)


if __name__ == "__main__":
    unittest.main()
