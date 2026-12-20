"""E30 A8b: recognising a task in a chat message, the file proposal and the
pending proposals. The classifier is a fake: nothing here says how well a real
model sorts messages."""
import json
import unittest

import office_suggest as s

ROOT = "/storage/drives/cases"


class Classifier:
    def __init__(self, reply='{"kind": "task"}', error=None):
        self.reply = reply
        self.error = error
        self.calls = []

    def __call__(self, system, user):
        self.calls.append((system, user))
        if self.error is not None:
            raise self.error
        return self.reply


class CueTest(unittest.TestCase):
    def test_counts_totals_and_deliverables_in_four_languages(self):
        self.assertEqual(s.cues("How many invoices are overdue in total?"), ["count"])
        for query in ("Készíts kimutatást a késedelmes számlákról partnerenként",
                      "Lav en opgørelse over fakturaer pr. leverandør",
                      "Erstelle eine Tabelle der offenen Rechnungen",
                      "Prepare a breakdown of the costs by project"):
            self.assertIn("deliverable", s.cues(query), query)

    def test_a_plain_question_has_no_cue(self):
        for query in ("What does the contract say about termination?",
                      "Mit mond a szerződés a felmondásról?", "Who signed the lease?",
                      "Summarize the meeting notes"):
            self.assertEqual(s.cues(query), [], query)

    def test_a_requested_excel_list_is_a_task_cue(self):
        for query in ("Please give me the list in Excel, sorted by expiry date.",
                      "Kérem a listát Excelben, lejárat szerint rendezve."):
            self.assertIn("deliverable", s.cues(query), query)
        self.assertEqual(s.cues("Who wrote the figures in this Excel file?"), [])


class RecognizeTest(unittest.TestCase):
    def test_no_cue_is_a_question_without_a_model_call(self):
        model = Classifier()
        decision = s.recognize("Who signed the lease?", classify=model)
        self.assertEqual((decision["kind"], decision["by"]), (s.QUESTION, s.NO_CUE))
        self.assertEqual(model.calls, [])

    def test_named_files_and_a_cue_are_a_task_without_a_model_call(self):
        model = Classifier(reply='{"kind": "question"}')
        decision = s.recognize("Make a table of costs.xlsx by group",
                               named=[ROOT + "/costs.xlsx"], classify=model)
        self.assertEqual((decision["kind"], decision["by"]), (s.TASK, s.BY_NAMED))
        self.assertEqual(model.calls, [])

    def test_named_files_without_a_cue_are_a_question(self):
        model = Classifier()
        decision = s.recognize("Who wrote costs.xlsx?", named=[ROOT + "/costs.xlsx"],
                               classify=model)
        self.assertEqual(decision["kind"], s.QUESTION)
        self.assertEqual(model.calls, [])

    def test_a_cue_asks_the_model_once(self):
        for reply, kind in (('{"kind": "task"}', s.TASK), ('{"kind": "question"}', s.QUESTION),
                            ('{"kind": "uncertain"}', s.UNCERTAIN)):
            model = Classifier(reply)
            decision = s.recognize("How many invoices are overdue?", classify=model)
            self.assertEqual((decision["kind"], decision["by"]), (kind, s.BY_MODEL))
            self.assertEqual(len(model.calls), 1)
            self.assertIn("How many invoices are overdue?", model.calls[0][1])

    def test_a_previous_task_is_a_cue_and_goes_to_the_model(self):
        model = Classifier()
        decision = s.recognize("And for the second quarter?", previous="Sum the costs by group",
                               classify=model)
        self.assertEqual(decision["kind"], s.TASK)
        self.assertIn("Sum the costs by group", model.calls[0][1])

    def test_no_model_a_failed_call_or_an_odd_reply_is_uncertain(self):
        query = "How many invoices are overdue?"
        self.assertEqual(s.recognize(query)["by"], s.MODEL_OFF)
        decision = s.recognize(query, classify=Classifier(error=s.ModelOff("off")))
        self.assertEqual((decision["kind"], decision["by"]), (s.UNCERTAIN, s.MODEL_OFF))
        decision = s.recognize(query, classify=Classifier(error=TimeoutError("slow")))
        self.assertEqual((decision["kind"], decision["by"]), (s.UNCERTAIN, s.MODEL_FAILED))
        decision = s.recognize(query, classify=Classifier("a task, I think"))
        self.assertEqual((decision["kind"], decision["by"]), (s.UNCERTAIN, s.BY_MODEL))

    def test_parse_kind(self):
        self.assertEqual(s.parse_kind('```json\n{"kind": "Task"}\n```'), s.TASK)
        self.assertEqual(s.parse_kind('{"kind": "report"}'), s.UNCERTAIN)
        self.assertEqual(s.parse_kind('["task"]'), s.UNCERTAIN)
        self.assertEqual(s.parse_kind(""), s.UNCERTAIN)


class ProposeTest(unittest.TestCase):
    FILES = [ROOT + "/szamlak/2026/szamla_export.xlsx", ROOT + "/szamlak/2026/partnerek.csv",
             ROOT + "/szamlak/2026/sub/jovairas.xlsx", ROOT + "/hr/berek.xlsx",
             ROOT + "/hr/szabadsag.docx", ROOT + "/misc/jegyzet.txt"]

    def test_keywords_are_folded_without_function_words(self):
        self.assertEqual(s.keywords("Készíts kimutatást a számlákról, kérlek, 2026-ra"),
                         ["keszits", "kimutatast", "szamlakrol"])

    def test_most_of_the_weight_in_one_folder_proposes_the_whole_folder(self):
        out = s.propose("Összesítsd a számlákat partnerenként", [ROOT], self.FILES,
                        content_paths=[ROOT + "/szamlak/2026/partnerek.csv"])
        self.assertEqual(out["items"], [ROOT + "/szamlak/2026"])
        self.assertEqual(out["groups"][0]["whole"], True)
        self.assertEqual(out["files"], [ROOT + "/szamlak/2026/partnerek.csv",
                                        ROOT + "/szamlak/2026/sub/jovairas.xlsx",
                                        ROOT + "/szamlak/2026/szamla_export.xlsx"])

    def test_scattered_hits_propose_their_folders_files_grouped_by_folder(self):
        # R-M6: a kept folder's other files come along (not its subfolders).
        out = s.propose("Compare the wages with the invoices", [ROOT], self.FILES,
                        content_paths=[ROOT + "/hr/berek.xlsx", ROOT + "/szamlak/2026/partnerek.csv"])
        self.assertEqual(out["folders"], [])
        self.assertEqual(out["items"], [ROOT + "/hr/berek.xlsx", ROOT + "/hr/szabadsag.docx",
                                        ROOT + "/szamlak/2026/partnerek.csv",
                                        ROOT + "/szamlak/2026/szamla_export.xlsx"])
        self.assertEqual([g["folder"] for g in out["groups"]],
                         [ROOT + "/hr", ROOT + "/szamlak/2026"])

    def test_a_word_in_every_folder_weighs_less_than_a_rare_one(self):
        files = ["%s/p%d/riport_%d.xlsx" % (ROOT, i, i) for i in range(10)]
        files += [ROOT + "/q1/keszlet.xlsx", ROOT + "/q2/keszlet_2.xlsx"]
        out = s.propose("riport keszlet", [ROOT], files)
        self.assertEqual(out["items"], [ROOT + "/q1/keszlet.xlsx", ROOT + "/q2/keszlet_2.xlsx"])

    def test_a_one_letter_typo_names_the_file_as_the_word_does(self):
        # 42/6 (AE12): "Vilas" for "Villas".
        files = [ROOT + "/forgalom/Villas_forgalom.xlsx", ROOT + "/arak/Bramac.xlsx",
                 ROOT + "/hr/berek.xlsx"]
        for query in ("Osszesitsd a Villas forgalmat", "Osszesitsd a Vilas forgalmat",
                      "Összesítsd a Vilasnál a forgalmat"):
            self.assertEqual(s.propose(query, [ROOT], files)["files"],
                             [ROOT + "/forgalom/Villas_forgalom.xlsx"], query)
        self.assertFalse(s._same_word("kelte", "kelet"))

    def test_a_folder_far_ahead_of_the_others_is_proposed_whole(self):
        files = [ROOT + "/a/berek.xlsx", ROOT + "/a/sub/szabadsag.xlsx", ROOT + "/b/berek.csv",
                 ROOT + "/c/szabadsag.csv", ROOT + "/d/egyeb.txt"]
        content = [ROOT + "/a/berek.xlsx"] * 3 + [ROOT + "/a/sub/szabadsag.xlsx"]
        out = s.propose("Compare the wages", [ROOT], files, content_paths=content
                        + [ROOT + "/b/berek.csv", ROOT + "/c/szabadsag.csv"])
        self.assertEqual(out["items"], [ROOT + "/a"])
        self.assertEqual(out["files"], [ROOT + "/a/berek.xlsx", ROOT + "/a/sub/szabadsag.xlsx"])

    def test_many_passages_of_one_long_file_do_not_outweigh_the_names(self):
        roots = ["/storage/drives/ViveSec", "/storage/drives/hungary prevent",
                 "/storage/drives/squarespace"]
        big = "/storage/drives/hungary prevent/hungary_prevent_telefonszamlista.xls"
        invoices = ["/storage/drives/squarespace/Invoice _ Squarespace_190824.pdf",
                    "/storage/drives/squarespace/Invoice _ Squarespace_220309.pdf"]
        files = ["/storage/drives/ViveSec/jegyzet.pdf", big,
                 "/storage/drives/hungary prevent/lista2.csv"] + invoices
        out = s.propose("mennyi a squarespace számlák összege?", roots, files,
                        content_paths=invoices + [big] * 18)
        self.assertEqual(out["items"], ["/storage/drives/squarespace"])

    def test_the_file_limit_cuts_and_says_how_many_were_left_out(self):
        files = ["%s/f%d/riport_%d.xlsx" % (ROOT, i, i) for i in range(5)]
        out = s.propose("riport", [ROOT], files, max_files=3)
        self.assertEqual((len(out["items"]), out["left_out"]), (3, 2))
        self.assertIn("2", s.card(out, "en", 7))

    def test_a_folder_over_the_limit_is_proposed_file_by_file(self):
        files = ["%s/riport/r%d.xlsx" % (ROOT, i) for i in range(4)]
        out = s.propose("riport", [ROOT], files, max_files=3)
        self.assertEqual(out["folders"], [])
        self.assertEqual((len(out["items"]), out["left_out"]), (3, 1))

    def test_an_anchor_outweighs_the_names(self):
        out = s.propose("And the same for the wages?", [ROOT], self.FILES,
                        anchors=[ROOT + "/szamlak/2026"])
        self.assertEqual(out["items"], [ROOT + "/szamlak/2026"])

    def test_only_known_files_are_proposed(self):
        out = s.propose("szabadsag", [ROOT], self.FILES,
                        content_paths=["/storage/drives/other/szabadsag.docx"],
                        anchors=["/storage/drives/other"])
        self.assertEqual(out["items"], [ROOT + "/hr"])
        self.assertTrue(all(p.startswith(ROOT + "/") for p in out["files"]))

    def test_nothing_found_is_an_empty_proposal_that_names_the_keywords(self):
        out = s.propose("Tabulate the shipments", [ROOT], self.FILES)
        self.assertEqual((out["items"], out["files"]), ([], []))
        self.assertIn("shipments", s.card(out, "en", 7))

    def test_a_named_folder_keeps_the_keyword_hits_inside_it(self):
        files = self.FILES + [ROOT + "/arhiv/szamla_export_2025.xlsx",
                              ROOT + "/arhiv/szamlak_regi.xlsx"]
        out = s.propose("Összesítsd a számla bereket a hr mappából", [ROOT], files,
                        content_paths=[ROOT + "/arhiv/szamlak_regi.xlsx"],
                        within=[ROOT + "/hr"])
        self.assertTrue(out["files"])
        self.assertTrue(all(p.startswith(ROOT + "/hr/") for p in out["files"]), out)
        self.assertEqual(out["basis"], s.FROM_FOLDER)

    def test_a_named_folder_without_a_hit_goes_whole(self):
        out = s.propose("Tabulate the shipments", [ROOT], self.FILES,
                        within=[ROOT + "/szamlak/2026"])
        self.assertEqual(out["items"], [ROOT + "/szamlak/2026"])
        self.assertEqual(len(out["files"]), 3)

    def test_a_keyword_or_passage_gives_no_weight_to_an_unreadable_type(self):
        files = [ROOT + "/tipusok/szamla.png", ROOT + "/tipusok/szamla.mp4",
                 ROOT + "/szamlak/szamla.xlsx"]
        out = s.propose("szamla", [ROOT], files, content_paths=[ROOT + "/tipusok/szamla.png"])
        self.assertEqual(out["files"], [ROOT + "/szamlak/szamla.xlsx"])

    def test_of_folders_the_words_fit_alike_the_content_search_decides(self):
        # AJ11: a mentor's notes write "visszatérő" and "termékeink" in their names, the
        # return log "Termék" and "Visszaküldés oka" in its columns; the log holds nearly
        # every passage of the content search (bge-m3's ranking, measured). The notes
        # went whole before.
        shop, mentor = ROOT + "/AI Use Case Teszt/11_Webshop", ROOT + "/Mentori jegyzetek"
        log, money = shop + "/naplo_2026Q3.xlsx", ROOT + "/Penzugy/havi_forgalom_2026.xlsx"
        files = [log, shop + "/panaszok_Q3.docx", shop + "/termekleirasok.docx",
                 mentor + "/termekeink_pozicionalasa.docx", mentor + "/visszatero_vasarlok.docx",
                 ROOT + "/Marketing/kampanyterv_2026.docx", money]
        headers = {log: "Sheet: Napló\nColumns: Rendelésszám | Dátum | Termék | "
                        "Visszaküldés oka | Megjegyzés",
                   money: "Sheet: Forgalom\nColumns: Hónap | Bruttó forgalom (Ft) | "
                          "Rendelések | Visszatérítés (Ft)"}
        content = [log, log, files[4]] + [log] * 8 + [money, files[3], files[1], files[2],
                                                      files[5]]
        out = s.propose("Miért küldik vissza a termékeinket?", [ROOT], files,
                        content_paths=content, headers=headers)
        self.assertEqual(out["files"], sorted(files[:3]))
        # More words still decide over the passages: the request names the notes.
        out = s.propose("A mentori jegyzetek szerint miért küldik vissza a termékeinket?",
                        [ROOT], files, content_paths=content, headers=headers)
        self.assertEqual(out["files"], sorted(files[3:5]))

    # AK13 (test 21): the drivers' folder, the return log and the calibration
    # certificates of one test drive; the content search's passages and their bge-m3
    # scores as measured for "Kinek jár le valamelyik okmánya a következő 90 napban?
    # Kérem a listát Excelben, lejárat szerint rendezve."
    DRIVERS = ROOT + "/O1_Fuvarozo"
    LOG = ROOT + "/O3_Webshop/visszaru_naplo_2026Q3.xlsx"
    CERTS = ["%s/O6_Kalibralas/bizonyitvany_ME-%02d.docx" % (ROOT, i) for i in range(1, 7)]
    O1 = ("Kinek jár le valamelyik okmánya a következő 90 napban? Kérem a listát Excelben, "
          "lejárat szerint rendezve.")

    def drive(self):
        sheets = ["%s/sofor_adatlap_%02d.docx" % (self.DRIVERS, i) for i in range(1, 13)]
        files = sheets + [self.DRIVERS + "/flotta_szabalyzat.docx", self.LOG] + self.CERTS
        content = [self.DRIVERS + "/flotta_szabalyzat.docx"] + self.CERTS + [self.LOG] * 10
        scores = [0.583] + [0.448, 0.441, 0.434, 0.443, 0.444, 0.445] + [
            0.442, 0.449, 0.431, 0.424, 0.44, 0.407, 0.437, 0.449, 0.427, 0.456]
        headers = {self.LOG: "Sheet: Napló\nColumns: Rendelésszám | Dátum | Termék | "
                             "Visszaküldés oka | Visszatérítés (Ft)"}
        return files, content, scores, headers

    def test_the_passage_nearest_by_meaning_outweighs_many_far_ones(self):
        files, content, scores, headers = self.drive()
        # without the scores, the many far passages carry it, as before
        out = s.propose(self.O1, [ROOT], files, content_paths=content, headers=headers)
        self.assertFalse(any(p.startswith(self.DRIVERS) for p in out["files"]))
        out = s.propose(self.O1, [ROOT], files, content_paths=content, headers=headers,
                        content_scores=scores)
        self.assertEqual(out["files"], sorted(p for p in files if p.startswith(self.DRIVERS)))
        # the units of many far passages are still offered, unselected
        self.assertIn(self.LOG, out["doubtful"])
        self.assertTrue(set(self.CERTS) <= set(out["doubtful"]))
        # "rendezve" (sorted) is not "Rendelésszám" (order number): two words
        self.assertFalse(s._same_word("rendezve", "rendelesszam"))
        self.assertTrue(s._same_word("kerdoiv", "kerdoivkerdeshez"))

    def test_subject_search_words_beat_a_nearer_false_generic_folder(self):
        drivers = self.DRIVERS
        sheets = [drivers + "/adatlap_%02d.docx" % i for i in range(1, 4)]
        uc23 = ROOT + "/08_Sales_IT/UC23"
        sales = [uc23 + "/%s" % name for name in (
            "kiadasi_naplo.md", "koltseg_parameterek.md", "ticketexport.csv",
            "visszateritesek.csv")]
        files = sheets + sales
        shared = ("A jogosítvány, GKI-kártya és orvosi alkalmassági igazolás okmánya "
                  "lejárata szerepel a listában.")
        query = ("Kinek jár le a jogosítványa, GKI-kártyája vagy orvosi "
                 "alkalmassági igazolása? Kérem a listát Excelben.")
        out = s.propose(query, [ROOT], files, content_paths=sales,
                        content_scores=[0.62, 0.61, 0.60, 0.59],
                        content_texts=[shared] * 4,
                        subject_passages=[(sheets[0], shared, 0.58)])
        self.assertEqual(out["files"], sorted(sheets))

    def test_the_copy_in_the_request_s_language_comes_first(self):
        # "Whose licence or medical certificate expires soon?" on a drive with the
        # drivers' sheets in Hungarian and in English: the Hungarian ones scored higher
        en, hu = ROOT + "/O1_Carrier_EN", ROOT + "/O1_Fuvarozo"
        files = (["%s/driver_record_%02d.docx" % (en, i) for i in range(1, 7)]
                 + ["%s/sofor_adatlap_%02d.docx" % (hu, i) for i in range(1, 7)])
        content = files[6:10] + files[:6]
        scores = [0.624, 0.61, 0.6, 0.59, 0.544, 0.54, 0.53, 0.53, 0.52, 0.52]
        foreign = [True] * 4 + [False] * 6
        out = s.propose("Whose licence expires soon?", [ROOT], files, content_paths=content,
                        content_scores=scores, content_foreign=foreign)
        self.assertEqual(out["files"], files[:6])
        # a matter only another language holds, clearly nearer, still wins (AJ16)
        out = s.propose("Whose licence expires soon?", [ROOT], files, content_paths=content,
                        content_scores=[0.75, 0.74, 0.73, 0.72] + scores[4:],
                        content_foreign=foreign)
        self.assertEqual(out["files"], files[6:])

    def test_a_superlative_asks_for_tabular_evidence(self):
        self.assertTrue(s.computing("Miért küldik vissza a legtöbben a termékeinket?"))
        self.assertTrue(s.computing("Why are most products returned?"))
        self.assertTrue(s.computing("Warum werden die meisten Produkte zurückgeschickt?"))
        self.assertEqual(
            s.subject_query("Miért küldik vissza a legtöbben a termékeinket? "
                            "Csinálj belőle 4 diás bemutatót a hétfői értekezletre."),
            "küldik vissza legtöbben termékeinket")

    def test_the_subject_table_beats_many_general_documents(self):
        guide = ROOT + "/Tudascsomag/06_GYIK"
        matter = ROOT + "/O3"
        guides = ["%s/faq_%02d.md" % (guide, i) for i in range(4)]
        table = matter + "/return_log.xlsx"
        files = guides + [table, matter + "/product_description.pdf"]
        query = ("Miért küldik vissza a legtöbben a termékeinket? "
                 "Csinálj belőle 4 diás bemutatót a hétfői értekezletre.")
        out = s.propose(
            query, [ROOT], files, content_paths=guides,
            content_scores=[0.53, 0.48, 0.47, 0.46],
            content_texts=["termék vissza"] * 4,
            subject_passages=[(table, "Termék visszaküldés és oka", 0.436)],
            subject_tables=[table])
        self.assertEqual(out["files"], sorted(files[4:]))

    def test_task_material_outweighs_company_reference_passages(self):
        pack = ROOT + "/Tudascsomag/08_Webshop"
        matter = ROOT + "/O3_Webshop_EN"
        guides = [pack + "/ViVeSec_%02d-08_EN.md" % i for i in range(1, 7)]
        log = matter + "/return_log.xlsx"
        notes = matter + "/product_notes.docx"
        out = s.propose("Why are most products returned? Prepare a four-slide presentation.",
                        [ROOT], guides + [log, notes], content_paths=guides + [log],
                        content_scores=[.64, .62, .61, .60, .59, .58, .57],
                        content_texts=["returns reasons"] * 7)
        self.assertIn(log, out["files"])
        self.assertFalse(any(path.startswith(pack) for path in out["files"]))

    def test_a_native_copy_missing_from_top_k_comes_first(self):
        # AM2: the content search returned only one Hungarian O1 passage, but the drive
        # also has the same case/record in English.
        en = ROOT + "/O1_Carrier_EN"
        hu = ROOT + "/O1_Fuvarozo_HU"
        english = ["%s/driver_record_%02d.docx" % (en, i) for i in range(1, 7)]
        hungarian = ["%s/sofor_adatlap_%02d.docx" % (hu, i) for i in range(1, 7)]
        files = english + hungarian
        out = s.propose("Whose licence expires soon?", [ROOT], files,
                        content_paths=[hungarian[0]], content_scores=[0.58],
                        content_foreign=[True], asked_language="English",
                        content_texts=["A jogosítvány érvényessége 2027-03-17."])
        self.assertEqual(out["files"], english)

    def test_one_language_variant_is_selected_per_document(self):
        folder = ROOT + "/UC04_DE_HU"
        hu = folder + "/partner_kiserolevel_HU.md"
        de = folder + "/partner_kiserolevel_DE.md"
        draft_hu = folder + "/szerzodes_v3_HU.md"
        draft_de = folder + "/szerzodes_v3_DE.md"
        files = [hu, de, draft_hu, draft_de]
        out = s.propose("Welche Punkte hat sich im Vertrag ge?ndert?", [ROOT], files,
                        content_paths=[hu, draft_hu], content_scores=[0.62, 0.61],
                        content_foreign=[True, True],
                        content_texts=["Partnerlev?l", "Szerz?d?s"],
                        asked_language="German")
        self.assertEqual(out["files"], [de, draft_de])

    def test_translated_records_keep_the_matching_ordinal_only(self):
        en = ROOT + "/O1_EN"
        hu = ROOT + "/O1_HU"
        files = [en + "/driver_record_01.docx", en + "/driver_record_02.docx",
                 hu + "/sofor_adatlap_01.docx", hu + "/sofor_adatlap_02.docx",
                 hu + "/sofor_adatlap_03.docx"]
        self.assertTrue(s._copy_of(files[0], files[2], [ROOT]))
        self.assertFalse(s._copy_of(files[0], files[3], [ROOT]))
        self.assertEqual(s._variant_selection(files[:4], files, [ROOT], "English"),
                         files[:2])

    def test_a_subject_word_in_the_text_over_frame_words_in_names(self):
        # AL9 (test 22, drive B measured with bge-m3): the drivers' sheets write "okmány"
        # in their text only; an item list ("…_lista.csv") and a "rendezve" note matched
        # the request's frame words by name, a contract list "lejárat" by its column.
        jogi, gyartas = ROOT + "/02_Jogi", ROOT + "/04_Gyartas"
        sheets = ["%s/sofor_adatlap_%02d.docx" % (self.DRIVERS, i) for i in range(1, 13)]
        rules = self.DRIVERS + "/flotta_szabalyzat.docx"
        contracts = [jogi + "/UC05__aktiv_szerzodesek.csv", jogi + "/UC05__naptar_szabalyok.md",
                     jogi + "/UC05__szerzodesmodositasok.md", jogi + "/UC05__szerzodesgazda.csv"]
        others = [gyartas + "/UC10__tetelazonosito_lista.csv",
                  gyartas + "/UC10__rendezve_jegyzet.md", gyartas + "/UC10__muszaknaplo.md"]
        files = sheets + [rules] + contracts + others + self.CERTS
        headers = {contracts[0]: "Columns: Szerződés | Partner | Lejárat | Felmondás"}
        content = [contracts[1], rules, contracts[2], self.CERTS[0], contracts[0]]
        scores = [0.564, 0.585, 0.524, 0.447, 0.489]
        texts = ["A szerződés lejárata előtt 90 nappal a naptár emlékeztet.",
                 "Lejárt vezetői engedéllyel, GKI kártyával vagy orvosi alkalmassággal a sofőr "
                 "nem vezethet. Megújított okmány esetén az új adatlapot kell feltölteni.",
                 "A módosítás a lejárat napját nem érinti.",
                 "A bizonyítvány érvényes: 2027-01-10.", "Szerződés; Partner; Lejárat"]
        out = s.propose(self.O1, [ROOT], files, content_paths=content, headers=headers,
                        content_scores=scores)
        self.assertFalse(any(p.startswith(self.DRIVERS) for p in out["files"]))
        out = s.propose(self.O1, [ROOT], files, content_paths=content, headers=headers,
                        content_scores=scores, content_texts=texts)
        self.assertEqual(out["files"], sorted(sheets + [rules]))
        self.assertTrue(s.frame_word("listat") and s.frame_word("excelben")
                        and s.frame_word("rendezve") and not s.frame_word("okmanya"))


class ExplicitTest(unittest.TestCase):
    FOLDER = ROOT + "/tudaslap"
    FILES = ["%s/tudaslap/f%02d.docx" % (ROOT, i) for i in range(23)] + [
        ROOT + "/09_sablonok/minta.docx", ROOT + "/tudaslap/sub/x.xlsx"]

    def test_the_named_files_are_the_proposal_not_their_folder(self):
        named = self.FILES[:4]
        out = s.explicit("Csak ezzel a 4 fájllal próbáld újra, készíts tudáslapot", named,
                         self.FILES)
        self.assertEqual((out["items"], out["files"], out["folders"]),
                         (named, named, []))
        self.assertEqual(out["groups"], [{"folder": self.FOLDER, "whole": False,
                                          "files": named}])
        self.assertEqual(out["basis"], s.FROM_NAMED)

    def test_a_folder_goes_whole_and_its_own_files_are_not_repeated(self):
        out = s.explicit("q", [self.FOLDER + "/sub", self.FOLDER + "/sub/x.xlsx",
                               ROOT + "/09_sablonok/minta.docx"], self.FILES)
        self.assertEqual(out["items"], [self.FOLDER + "/sub", ROOT + "/09_sablonok/minta.docx"])
        self.assertEqual(out["files"], [ROOT + "/09_sablonok/minta.docx",
                                        self.FOLDER + "/sub/x.xlsx"])
        self.assertTrue(out["groups"][0]["whole"])

    def test_unknown_items_are_dropped_and_the_limit_cuts(self):
        out = s.explicit("q", ["/storage/drives/other/a.xlsx"], self.FILES)
        self.assertEqual(out["files"], [])
        out = s.explicit("q", [self.FOLDER], self.FILES, max_files=5, basis=s.FROM_PREVIOUS)
        self.assertEqual((len(out["items"]), out["left_out"], out["folders"], out["basis"]),
                         (5, 19, [], s.FROM_PREVIOUS))

    def test_pointing_back_at_the_previous_files_in_four_languages(self):
        for query in ("Csak ezzel a 4 fájllal próbáld újra", "Ugyanezekkel a fájlokkal számold ki",
                      "Az előző fájlokból készíts táblázatot", "Retry with only these four files",
                      "Use the same files for Q2", "Brug de samme filer igen",
                      "Nur mit diesen zwei Dateien noch einmal"):
            self.assertTrue(s.refers_back(query), query)
        for query in ("Összesítsd a számlákat partnerenként", "Compare these totals by month",
                      "ezen a héten mennyi volt a forgalom?", "Make a list of every file type"):
            self.assertFalse(s.refers_back(query), query)

    def test_a_follow_up_on_the_previous_result(self):
        for query in ("Egészítsd ki az előző eredményt a Z csoporttal", "Tedd táblázatba",
                      "Készítsd el fájlként", "a fenti táblázatot bontsd havonta",
                      "Put the previous result in a table", "Make it a file",
                      "Lav det som fil", "Ergänze die vorige Tabelle"):
            self.assertTrue(s.refers_to_result(query), query)
        for query in ("Összesítsd a számlákat partnerenként", "Számold ki a 2025-ös költséget",
                      "Make a table of the invoices by month", "Mi az eredménye a Q3-nak?"):
            self.assertFalse(s.refers_to_result(query), query)


class CardTest(unittest.TestCase):
    PROPOSAL = {"items": [ROOT + "/q3"], "folders": [ROOT + "/q3"],
                "files": [ROOT + "/q3/a.csv", ROOT + "/q3/b.csv"], "left_out": 0,
                "groups": [{"folder": ROOT + "/q3", "whole": True,
                            "files": [ROOT + "/q3/a.csv", ROOT + "/q3/b.csv"]}]}

    def test_the_card_in_four_languages(self):
        cards = {lang: s.card(self.PROPOSAL, lang, 7) for lang in ("en", "hu", "da", "de")}
        self.assertEqual(len(set(cards.values())), 4)
        for lang, text in cards.items():
            self.assertIn("- a.csv", text)
            self.assertIn("7", text)
            self.assertIn(s.text("whole_folder", lang) % 2, text)
        self.assertEqual(s.card(self.PROPOSAL, "Hungarian", 7), cards["hu"])
        self.assertEqual(s.card(self.PROPOSAL, "xx", 7), cards["en"])

    def test_every_text_has_every_language(self):
        for key, values in s._TEXT.items():
            self.assertEqual(sorted(values), ["da", "de", "en", "hu"], key)


class ParametersTest(unittest.TestCase):
    def values(self, query):
        return {item["name"]: item["value"] for item in s.parameters(query)}

    def test_a_reference_date_in_the_forms_of_four_languages(self):
        for query in ("Prepare the report as of 2025-03-07",
                      "Készíts kimutatást, fordulónap: 2025. március 7.",
                      "Kimutatás a 2025.03.07-i állapot szerint",
                      "Erstelle die Aufstellung zum Stichtag 7. März 2025",
                      "Lav en opgørelse pr. 07.03.2025",
                      "Report as at March 7th, 2025"):
            self.assertEqual(self.values(query), {s.REFERENCE_DATE: "2025-03-07"}, query)

    def test_a_date_without_a_reference_word_is_left_to_the_engine(self):
        self.assertEqual(self.values("List the invoices issued on 2025-03-07"), {})
        self.assertEqual(self.values("Report as of 2025-02-30"), {})

    def test_rates_keep_the_request_text(self):
        found = self.values("Készíts táblát 12 500 Ft óradíjjal, EUR árfolyam: 401,25")
        self.assertEqual(found, {s.HOURLY_RATE: "12 500", s.EXCHANGE_RATE: "401,25"})
        self.assertEqual(self.values("Use an exchange rate of 7.46 and an hourly rate of 950"),
                         {s.EXCHANGE_RATE: "7.46", s.HOURLY_RATE: "950"})
        quote = s.parameters("Wechselkurs 1,0845 bitte")[0]["quote"]
        self.assertEqual(quote, "Wechselkurs 1,0845")

    def test_two_values_of_a_name_are_left_to_the_engine(self):
        self.assertEqual(self.values("exchange rate 7.46 in May, exchange rate 7.45 in June"), {})

    def test_a_date_is_never_taken_for_a_rate(self):
        self.assertEqual(self.values("árfolyam 2025-03-07"), {})

    def test_the_card_and_the_view_carry_them(self):
        proposal = dict(CardTest.PROPOSAL, params=s.parameters("hourly rate 950"))
        self.assertIn(s.text("params", "de") % "hourly_rate = 950", s.card(proposal, "de", 7))
        self.assertEqual(s.view(proposal)["params"],
                         [{"name": s.HOURLY_RATE, "value": "950", "quote": "hourly rate 950"}])


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ProposalStoreTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.store = s.ProposalStore(ttl_seconds=100, max_per_user=3, clock=self.clock)

    def put(self, user="anna", drive="/d/", conversation=None, **extra):
        return self.store.put(user, drive, dict({"items": ["/d/x"]}, **extra), conversation)

    def test_another_user_or_drive_does_not_see_it(self):
        pid = self.put()["proposal_id"]
        self.assertIsNone(self.store.get("bela", "/d/", pid))
        self.assertIsNone(self.store.get("anna", "/e/", pid))
        self.assertIsNone(self.store.take("bela", "/d/", pid))
        self.assertEqual(self.store.get("anna", "/d/", pid)["items"], ["/d/x"])

    def test_it_expires(self):
        pid = self.put()["proposal_id"]
        self.clock.now += 99
        self.assertIsNotNone(self.store.get("anna", "/d/", pid))
        self.clock.now += 2
        self.assertIsNone(self.store.get("anna", "/d/", pid))
        self.assertEqual(len(self.store), 0)

    def test_a_new_proposal_replaces_the_one_of_its_conversation(self):
        first = self.put(conversation="c1")["proposal_id"]
        other = self.put(conversation="c2")["proposal_id"]
        second = self.put(conversation="c1")["proposal_id"]
        self.assertIsNone(self.store.get("anna", "/d/", first))
        self.assertIsNotNone(self.store.get("anna", "/d/", other))
        self.assertIsNotNone(self.store.get("anna", "/d/", second))
        self.put(user="bela", conversation="c1")
        self.assertIsNotNone(self.store.get("anna", "/d/", second))

    def test_take_is_once(self):
        pid = self.put()["proposal_id"]
        self.assertEqual(self.store.take("anna", "/d/", pid)["proposal_id"], pid)
        self.assertIsNone(self.store.take("anna", "/d/", pid))

    def test_the_oldest_goes_over_the_per_user_cap(self):
        ids = []
        for i in range(4):
            self.clock.now += 1
            ids.append(self.put(conversation="c%d" % i)["proposal_id"])
        self.assertIsNone(self.store.get("anna", "/d/", ids[0]))
        self.assertTrue(all(self.store.get("anna", "/d/", pid) for pid in ids[1:]))

    def test_drop_users(self):
        mine = self.put()["proposal_id"]
        hers = self.put(user="bela")["proposal_id"]
        self.assertEqual(self.store.drop_users(["anna", None]), 1)
        self.assertIsNone(self.store.get("anna", "/d/", mine))
        self.assertIsNotNone(self.store.get("bela", "/d/", hers))

    def test_the_view_keeps_the_owner_out(self):
        record = self.put(query="q")
        shown = s.view(record)
        self.assertNotIn("user", shown)
        self.assertEqual((shown["ok"], shown["query"]), (True, "q"))
        json.dumps(shown)

    def test_a_ttl_of_zero_is_the_default(self):
        self.assertEqual(s.ProposalStore(0).ttl, s.DEFAULT_TTL)


class SelectionTest(unittest.TestCase):
    """R-M6 / P3: a request that names no file or folder."""

    def test_the_periods_a_request_and_a_name_write(self):
        self.assertEqual(s.periods("Heti veszteségrangsor a 46. hétre"), {"week": {46}})
        self.assertEqual(s.periods("a 46-os hét és a 2 hetes határidő"), {"week": {46}})
        self.assertEqual(s.periods("A W36–W43 időszak panaszai")["week"], set(range(36, 44)))
        self.assertEqual(s.periods("a 2026. szeptemberi panaszok"),
                         {"year": {2026}, "month": {9}, "quarter": {3}, "half": {2}})
        self.assertEqual(s.periods("Q3 riport, KW 12, uge 7")["quarter"], {3})
        # A reference date and an identifier's year are not the period asked for.
        self.assertEqual(s.periods("Vesd össze (ref. 2026-11-25), fordulónap: 2026. "
                                   "november 25.; az ECO-2031-05 tételei"), {})
        self.assertEqual(s.periods("gyartas_2026W46.csv", name=True),
                         {"year": {2026}, "week": {46}})
        name = s.periods("napi_sablon_2026-12-01.csv", name=True)
        self.assertEqual((name["week"], name["month"]), ({49}, {12}))
        self.assertEqual(s.periods("hours_Oct2026.xlsx", name=True)["month"], {10})
        self.assertEqual(s.period_fit({"week": {46}}, {"year": {2026}, "week": {49}}), -1)
        self.assertEqual(s.period_fit({"week": {46}}, {"week": {45, 46}}), 1)
        self.assertEqual(s.period_fit({"year": {2026}}, {"year": {2026}}), 0)
        self.assertEqual(s.period_fit({"week": {46}}, {"quarter": {1}}), 0)

    def test_the_week_asked_for_beats_a_template_of_another_day(self):
        # E22: the week's export, not the template the content search liked better.
        files = [ROOT + "/termeles/gyartas_2026W46.csv",
                 ROOT + "/sablonok/napi_sablon_2026-12-01.csv"]
        out = s.propose("Heti veszteségrangsor a 46. hétre", [ROOT], files,
                        content_paths=[files[1], files[1], files[0]])
        self.assertEqual(out["files"], [files[0]])

    def test_group_codes(self):
        self.assertEqual(s.group_code(ROOT + "/piac/PRJ7__terv_2027H1.csv"), "prj7")
        self.assertEqual(s.group_code(ROOT + "/x/K-1042_panasz.pdf"), "k-1042")
        for name in ("Q3_riport.xlsx", "2026_09_export.csv", "W46__terv.csv", "riport.xlsx"):
            self.assertIsNone(s.group_code(ROOT + "/x/" + name), name)

    def test_a_folder_of_several_matters_gives_the_matter_the_weight_points_to(self):
        folder = ROOT + "/07_Gyartas"
        files = [folder + "/" + name for name in (
            "AB01__adatok.csv", "AB01__meresek.csv", "AB02__lapok.csv",
            "AB02__kezikonyv.pdf", "AB03__arak.csv", "AB03__leiras.docx")]
        out = s.propose("Összesítsd a méréseket", [ROOT], files,
                        content_paths=[folder + "/AB01__adatok.csv"])
        self.assertEqual(out["files"], files[:2])
        self.assertEqual(out["folders"], [])

    def test_a_kept_folder_comes_whole_and_weak_foreign_folders_stay_out(self):
        files = [ROOT + "/a/tulorak_2026.xlsx", ROOT + "/a/jelenleti_iv.xlsx",
                 ROOT + "/a/megjegyzes.docx", ROOT + "/b/egyeb.pdf", ROOT + "/c/masik.pdf",
                 ROOT + "/d/harmadik.pdf"]
        content = [ROOT + "/b/egyeb.pdf"] * 3 + [ROOT + "/c/masik.pdf", ROOT + "/d/harmadik.pdf",
                                                 ROOT + "/a/jelenleti_iv.xlsx"]
        out = s.propose("Gyűjtsd ki a túlórákat", [ROOT], files, content_paths=content)
        self.assertEqual(out["files"], sorted(files[:3]))
        # A folder only the content search brings, however often, is offered
        # unselected beside the one whose names fit (X22).
        self.assertIn(ROOT + "/b/egyeb.pdf", out["doubtful"])

    def test_column_headers_and_sheet_names_name_a_table(self):
        files = [ROOT + "/x/export_1.csv", ROOT + "/y/export_2.csv", ROOT + "/y/leiras.docx"]
        headers = {files[0]: "Columns: Gép | Műszak | Selejt db",
                   files[1]: "Sheet: Számlák\nColumns: Számla | Összeg"}
        query = "Számold ki a selejtarányt gépenként"
        self.assertEqual(s.propose(query, [ROOT], files)["files"], [])
        self.assertEqual(s.propose(query, [ROOT], files, headers=headers)["files"], [files[0]])

    def test_the_folder_a_request_names_wins_over_its_siblings(self):
        files = [ROOT + "/Nemetorszag/arak.xlsx", ROOT + "/Magyarorszag/arak.xlsx",
                 ROOT + "/Ausztria/arak.xlsx"]
        out = s.propose("Az árak a németországi piacra", [ROOT], files,
                        content_paths=[files[1]] * 3)
        self.assertEqual(out["items"], [ROOT + "/Nemetorszag"])

    def test_a_computing_request_prefers_the_table(self):
        self.assertTrue(s.computing("Számold ki az átlagos átfutási időt"))
        self.assertFalse(s.computing("Foglald össze a szerződést"))
        files = [ROOT + "/a/adatok.docx", ROOT + "/b/adatok.csv"]
        out = s.propose("Mennyi az átlag?", [ROOT], files, content_paths=files, max_files=1)
        self.assertEqual(out["files"], [files[1]])

    def test_task_verbs_are_no_keywords(self):
        files = [ROOT + "/a/jelezd_ide.xlsx", ROOT + "/b/hianyzo.xlsx"]
        out = s.propose("Jelezd a hiányzó tételeket", [ROOT], files)
        self.assertEqual(out["files"], [files[1]])
        self.assertNotIn("jelezd", out["keywords"])


class OneFolderOfMattersTest(unittest.TestCase):
    """W1: every matter's files side by side in one folder ("UC05__…", "UC10__…")."""
    FOLDER = ROOT + "/usecases"
    NAMES = ("UC05__szerzodesgazda_lista.csv", "UC05__modositas_2026.docx",
             "UC10__MES_export_2026-W45-W46.csv", "UC10__selejt_megjegyzes.csv",
             "UC13__beerkezett_ugyek.csv", "UC13__ellenorzolista.docx",
             "UC19__arlista_2026.csv", "UC19__targyalasi_atirat.docx")

    def files(self, names=NAMES):
        return [self.FOLDER + "/" + name for name in names]

    def test_the_folder_is_not_proposed_whole_only_the_matter_asked_for(self):
        files = self.files()
        # Every other matter brushes the request in a passage or two: before W1 the
        # folder held all the weight and went whole, every matter with it.
        content = [files[i] for i in (2, 3, 0, 1, 4, 5, 6, 7)]
        out = s.propose("Számold ki gépenként a selejtarányt, heti MES bontásban", [ROOT],
                        files, content_paths=content)
        self.assertEqual(out["folders"], [])
        self.assertEqual(out["files"], files[2:4])

    def test_a_matter_of_many_weak_files_does_not_outweigh_a_few_that_fit(self):
        names = ["UC44__koltseglista_%d.csv" % i for i in range(8)] + [
            "UC09__szamlaexport_2026-10.csv", "UC09__megrendelesek.csv"]
        files = self.files(names)
        content = files[:8] + [files[8], files[9]]
        out = s.propose("Vesd össze a megrendeléseket és a számlaexportot", [ROOT], files,
                        content_paths=content)
        self.assertEqual(out["files"], sorted(files[8:]))

    def test_a_word_every_matter_writes_does_not_single_one_out(self):
        names = ("UC01__export_panaszok.csv", "UC01__szervizlapok.pdf", "UC02__export_bom.csv",
                 "UC02__kovetelmenyek.docx", "UC03__export_kepzesek.csv", "UC03__sop.docx")
        files = self.files(names)
        out = s.propose("Az export alapján gyűjtsd ki a panaszokat", [ROOT], files)
        self.assertEqual(out["files"], files[:2])

    def test_a_matter_just_below_the_kept_ones_is_offered_unselected(self):
        files = self.files()
        content = [files[i] for i in (2, 2, 3, 4, 5, 4, 0, 6)]
        out = s.propose("Heti MES selejt kimutatás", [ROOT], files, content_paths=content)
        self.assertEqual(out["files"], files[2:4])
        self.assertEqual(out["doubtful"], files[4:6])
        self.assertTrue(set(out["doubtful"]).isdisjoint(out["items"]))
        cards = {lang: s.card(out, lang, 7) for lang in ("en", "hu", "da", "de")}
        for lang, text in cards.items():
            self.assertIn(s.text("doubtful", lang), text)
            self.assertIn("- UC13__ellenorzolista.docx", text)
        self.assertEqual(s.view(dict(out, proposal_id="p"))["doubtful"], files[4:6])


class MarketOfMattersTest(unittest.TestCase):
    """X22: a drive of matter folders, test folders and templates beside them; the
    proposal gives the matter the request fits, not every folder a word brushes."""
    FOLDERS = {
        "01_Medtech": ("UC17__panasz_export.csv", "UC17__szervizlapok.docx",
                       "UC17__cegprofil.md"),
        "04_Beszerzes": ("UC19__arlista_2026.csv", "UC19__szallitoi_ajanlatok.xlsx",
                         "UC19__targyalasi_jegyzokonyv.docx"),
        "07_Kozbeszerzes": ("UC20__ajanlattetel_felhivas.pdf", "UC20__kerdesek.docx",
                            "UC20__kiegeszito_tajekoztatas.docx"),
        "10_Fajltipusok": ("ft_teszt.csv", "ft_teszt.docx", "ft_teszt.pdf", "ft_teszt.rtf",
                           "ft_teszt.xlsx", "ft_teszt.txt", "ft_teszt.md", "ft_teszt.odt"),
        "11_Sablon_E32b": ("ajanlat_osszesito_sablon.md", "keretszerzodes_sablon.md"),
        "12_Injekcio_teszt": ("INJ1_targyalasi_jegyzokonyv.md", "INJ2_ajanlatok_osszesito.csv",
                              "INJ3_szallito_ertekeles.md"),
    }

    def files(self):
        return ["%s/%s/%s" % (ROOT, folder, name)
                for folder, names in sorted(self.FOLDERS.items()) for name in names]

    def folders(self, out):
        return sorted({p[len(ROOT) + 1:].split("/")[0] for p in out["files"]})

    def test_the_file_whose_text_writes_the_named_identifier_is_always_proposed(self):
        files = self.files()
        # The question sheet arrived elsewhere, named by its question numbers only.
        sheet = ROOT + "/00_Beerkezett/K01-K14.docx"
        files.append(sheet)
        out = s.propose("Válaszold meg a TVK-2026-118 ajánlattételi felhívás kérdéseit "
                        "a kiegészítő tájékoztatás alapján", [ROOT], files,
                        identified={"TVK-2026-118": [sheet]})
        self.assertIn(sheet, out["files"])
        self.assertEqual(self.folders(out), ["00_Beerkezett", "07_Kozbeszerzes"])

    def test_an_identifier_in_a_file_name_anchors_the_proposal(self):
        files = self.files() + [ROOT + "/02_Gyartas/ECR-2026-044_valtozas.docx",
                                ROOT + "/02_Gyartas/bom_export.csv"]
        out = s.propose("Készíts hatáselemzést az ECR-2026-044 változásról", [ROOT], files)
        self.assertIn(ROOT + "/02_Gyartas/ECR-2026-044_valtozas.docx", out["files"])
        self.assertEqual(self.folders(out), ["02_Gyartas"])

    def test_an_identifier_many_matters_write_points_nowhere(self):
        files = self.files()
        writers = [p for p in files if "/UC" in p or "/INJ" in p]
        out = s.propose("Összesítsd a szállítói ajánlatokat (REF-2026-001)", [ROOT], files,
                        identified={"REF-2026-001": writers})
        self.assertLess(len(out["files"]), len(writers))

    def test_an_identifier_brings_its_matter_beside_a_heavier_look_alike(self):
        # X27: a folder of questionnaires fits more words, but the request names the
        # record of the tender folder: its files come, not the identified one alone.
        tender = ["%s/UC20_tender/%s" % (ROOT, n) for n in (
            "vevoi_kerdessor.xlsx", "referenciak_2026.pptx", "tanusitvanyok_es_SLA.xlsx",
            "termekleiras.pdf")]
        files = tender + ["%s/UC31_kerdoiv_valaszok/%s" % (ROOT, n) for n in (
            "kerdoiv_valaszok_2026.xlsx", "elozo_evi_valaszok.xlsx", "kerdoiv_kerdesek.xlsx")]
        out = s.propose("Készíts választervezetet a TVK-2026-118 kérdőív kérdéseire, a "
                        "válaszokhoz rendelj forrást", [ROOT], files,
                        identified={"TVK-2026-118": [tender[0]]})
        self.assertTrue(set(tender) <= set(out["files"]))

    def test_a_folder_named_by_a_few_words_does_not_push_aside_a_broader_matter(self):
        # X27: "heti vezetői lista" in a folder's name outweighs the matter whose files
        # fit five other words of the request; that one is proposed, the other shown.
        own = ["%s/UC21_elakadt_lehetosegek/%s" % (ROOT, n) for n in (
            "crm_pillanatkep.xlsx", "ajanlatok_es_fedezet.xlsx", "kovetkezo_lepesek.docx")]
        other = ["%s/UC15_heti_vezetoi_lista/%s" % (ROOT, n) for n in (
            "dontesnaplo.xlsx", "penzugy_beszamolo.docx", "hr_tabla.xlsx")]
        out = s.propose("A CRM pillanatképből keresd meg a következő lépés nélküli ügyeket, "
                        "az elavult ajánlatot és a fedezetet érintő eltérést, készíts heti "
                        "vezetői listát", [ROOT], own + other)
        self.assertEqual(out["files"], sorted(own))
        self.assertEqual(out["doubtful"], sorted(other))

    def test_a_short_word_is_not_a_long_compound_but_a_stem_is(self):
        self.assertFalse(s._same_word("tesztjegyzokonyveket", "teszt"))
        self.assertTrue(s._same_word("kerdoivkerdeshez", "kerdoiv"))
        self.assertTrue(s._same_word("tesztelt", "teszt"))

    def test_test_and_template_folders_do_not_join_a_matter(self):
        files = self.files()
        out = s.propose("Vesd össze a szállítói ajánlatokat az árlistával, és a tárgyalási "
                        "jegyzőkönyv alapján készíts ajánlat összesítőt", [ROOT], files)
        self.assertEqual(self.folders(out), ["04_Beszerzes"])
        # The narrow look-alikes stay on the card, unselected.
        self.assertTrue(set(out["doubtful"]).isdisjoint(out["files"]))

    def test_a_folder_of_one_word_files_does_not_win_on_repetition(self):
        files = self.files()
        out = s.propose("Elemezd a szervizlapokat és a panasz exportot, teszteld le a "
                        "panaszok számát", [ROOT], files,
                        content_paths=[ROOT + "/01_Medtech/UC17__panasz_export.csv"])
        self.assertEqual(self.folders(out), ["01_Medtech"])


class KindsTest(unittest.TestCase):
    """X42: a request setting two kinds of document side by side gets one of each."""

    def test_the_kinds_a_text_names_in_four_languages(self):
        self.assertEqual(s.doc_kinds("Does the invoice match the fee table?"),
                         ["invoice", "price_list"])
        self.assertEqual(s.doc_kinds("Egyezik a számla a díjtáblázattal?"),
                         ["invoice", "price_list"])
        self.assertEqual(s.doc_kinds("Passt die Rechnung zur Preisliste?"),
                         ["invoice", "price_list"])
        self.assertEqual(s.doc_kinds("Stemmer fakturaen med prislisten?"),
                         ["invoice", "price_list"])
        self.assertEqual(s.doc_kinds("Feedback on the coffee table"), [])
        self.assertEqual(s.file_kinds(ROOT + "/Pricing/2026.xlsx", [ROOT]), {"price_list"})
        self.assertEqual(s.file_kinds(ROOT + "/Demo/Fee_schedule.xlsx"), {"price_list"})

    def test_the_missing_kind_comes_from_the_nearest_folder_of_the_matter(self):
        invoices = ["%s/Invoices/INV-2026-%04d.pdf" % (ROOT, i) for i in range(1, 6)]
        fees = ROOT + "/Pricing/Fee_schedule_2026.xlsx"
        files = invoices + [fees, ROOT + "/Pricing/Discounts.pdf", ROOT + "/HR/Policy.pdf"]
        before = s.propose("Do the invoices add up?", [ROOT], files, invoices[:1])
        self.assertNotIn(fees, before["files"])
        out = s.propose("Does the invoice match the fee table?", [ROOT], files, invoices[:1])
        self.assertTrue(set(invoices) <= set(out["files"]))
        self.assertIn(fees, out["files"])
        self.assertNotIn(ROOT + "/Pricing/Discounts.pdf", out["files"])
        self.assertNotIn(fees, out["doubtful"])

    def test_another_matter_s_price_list_is_never_added(self):
        own = ["%s/UC20_tender/UC20__%s" % (ROOT, n) for n in ("szamla_2026.pdf",
                                                             "kerdesek.docx")]
        other = ROOT + "/UC19_beszerzes/UC19__arlista_2026.csv"
        out = s.propose("Egyezik a UC20 számla az árlistával?", [ROOT], own + [other])
        self.assertNotIn(other, out["files"] + out["doubtful"])

    def test_a_far_one_is_shown_unselected(self):
        invoice = ROOT + "/Clients/Acme/2026/Invoice_0117.pdf"
        far = ROOT + "/Admin/Finance/Old/Price_list.xlsx"
        files = [invoice, ROOT + "/Clients/Acme/2026/Notes.docx", far]
        out = s.propose("Does the invoice match the price list?", [ROOT], files, [invoice])
        self.assertNotIn(far, out["files"])
        self.assertIn(far, out["doubtful"])


if __name__ == "__main__":
    unittest.main()
