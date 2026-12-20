"""R-K11: the Office chat on the hybrid profile answers questions about the box, its
products, the company and its documents from the documents only. The RAG and the
model call (llm._chat) are fakes: these tests show which path a question takes and
what the box says, not how a real model answers (harness: usecase_eval.py faq)."""
import time
import unittest
from unittest.mock import patch

import llm
import office_grounding as og
import office_task
from store_http_test import ROOM, StandaloneHttpCase


class ReasonTest(unittest.TestCase):
    def test_product_company_and_attribute_questions_are_source_bound(self):
        cases = {
            "Milyen titkosítással dolgozik a vivesecbox?": og.REASON_PRODUCT,
            "Mit tegyek, ha ellopták a boxot?": og.REASON_PRODUCT,
            "Mit tud az Office AI?": og.REASON_PRODUCT,
            "What encryption does the ViVeSecBox use?": og.REASON_PRODUCT,
            "Hány szabadnap jár nálunk?": og.REASON_OWN,
            "Hol vannak az adataim?": og.REASON_OWN,
            "What is our refund policy?": og.REASON_OWN,
            "Wie hoch ist unser Umsatz?": og.REASON_OWN,
            "Hvad er vores returpolitik?": og.REASON_OWN,
            "Mi van, ha elfelejtettem a jelszavam?": og.REASON_TOPIC,
            "Ki fér hozzá a megosztott meghajtóhoz?": og.REASON_TOPIC,
            "Hogyan készül a mentés?": og.REASON_TOPIC,
            "Van kétfaktoros azonosítás?": og.REASON_TOPIC,
            "How do I reset my password?": og.REASON_TOPIC,
            "Welche Verschlüsselung wird verwendet?": og.REASON_TOPIC,
            "Hvordan gendanner jeg min adgangskode?": og.REASON_TOPIC,
        }
        for question, why in cases.items():
            self.assertEqual(og.reason(question), why, question)

    def test_general_questions_and_drafts_stay_general(self):
        for question in ("Miért kék az ég?", "Mi a különbség a TCP és az UDP között?",
                         "Írj egy rövid jelszó-szabályzat tervezetet egy kis irodának!",
                         "Please draft a password policy for a small office.",
                         "Hogyan számoljam ki a kamatos kamatot?", "Mi az a Dropbox?",
                         "Was ist der Unterschied zwischen vor und nach?", ""):
            self.assertIsNone(og.reason(question), question)
        # A product name binds a draft too.
        self.assertEqual(og.reason("Írj egy e-mailt a ViVeSecBox titkosításáról"),
                         og.REASON_PRODUCT)

    def test_questions_about_records_cases_and_documents_are_source_bound(self):
        # test 6, V2: "a diagnosis on the MRI order" was filled in from general knowledge
        for question in (
                "Milyen diagnózis szerepel az MR elrendelésénél?",
                "Mi áll a szerződés 8.1 pontjában?",
                "A szerződés szerint mennyi a kötbér?",
                "Melyik ügyben hiányzik a meghatalmazás?",
                "Mit tartalmaz a jegyzőkönyv a hibáról?",
                "Ki a felelős a CAPA-nyilvántartásban?",
                "Mi szerepel az e-mailben a szállításról?",
                "Az ügyiratokból mi derül ki a szállítás napjáról?",
                "Fel van tüntetve a bruttó ár?",
                "What diagnosis is stated on the MRI order?",
                "What does the contract say about penalties?",
                "According to the minutes, who approved the budget?",
                "Is the claim number listed anywhere?",
                "Welche Diagnose steht in der MRT-Anordnung?",
                "Was sagt der Vertrag über die Kündigung?",
                "In welcher Akte fehlt die Vollmacht?",
                "Hvad står der i kontrakten om opsigelse?",
                "Ifølge referatet, hvem godkendte budgettet?",
                "I hvilken sag mangler fuldmagten?",
                "Melyik decemberi számla nincs még kifizetve?",
                "Foglald össze a beszerzési szabályzat lényegét.",
                "Ki írta alá a megbízási szerződést a megbízó részéről?",
                "Mikor jár le a CNC gépek karbantartási szerződése?",
                "Kik a felperesek a Horváth kontra Rózsa Bt. ügyben?",
                "Does the employment agreement allow remote work?",
                "Who is opposing counsel in the Miller case?",
                "Fasse die offenen Punkte aus der Audit-Checkliste zusammen.",
                "hvad siger henvisningen om patientens symptomer"):
            self.assertEqual(og.reason(question), og.REASON_DOCUMENT, question)

    def test_general_questions_with_document_words_stay_general(self):
        for question in (
                "Mi az a meniscus?", "Hogyan írjak felmondást?",
                "Mi a különbség a számla és a nyugta között?",
                "Mi szerepel általában egy munkaszerződésben?",
                "Mi szerepeljen egy felmondólevélben?",
                "Milyen adatoknak kell szerepelnie egy számlán?",
                "Mit írjak a levélben a főnökömnek?",
                "Mit ír elő a Ptk. a szerződésről?",
                "Az úgy jó, ha holnap küldöm?",
                "What should I include in the cover letter?",
                "What element is number 6 in the periodic table?",
                "What is wrong in the WHERE clause?",
                "What is usually stated in a contract?",
                "Do I listen to music while working?",
                "Was steht normalerweise in einem Arbeitsvertrag?",
                "Wo liegt der Fehler in der Berechnung?",
                "Hvad står der typisk i en kontrakt?",
                "Melyik a legjobb szerződéstípus egy szabadúszónak?",
                "Mi a szó jelentése?", "Mi a számla kötelező tartalma?",
                "Which documents do I need for a visa?",
                "What do you do in the worst case?"):
            self.assertIsNone(og.reason(question), question)

    def test_a_long_pasted_text_is_judged_fast(self):
        start = time.monotonic()
        for text in ("a " + "x-" * 5000, "sagt " * 2000 + "der " * 2000, "melyik " * 2000):
            og.reason(text)
        self.assertLess(time.monotonic() - start, 2)

    def test_names_and_pointed_files(self):
        self.assertIsNone(og.reason("Mikor alakult az Acme Kft.?"))
        self.assertEqual(og.reason("Mikor alakult az Acme Kft.?", ["Acme Kft."]),
                         og.REASON_PRODUCT)
        self.assertEqual(og.reason("Miért kék az ég?", pointed=True), og.REASON_POINTED)
        self.assertEqual(og.own_terms({"ADAPTER_OFFICE_OWN_TERMS": " FL-Konzol , ,X"}),
                         ["fl-konzol"])
        self.assertEqual(og.reason("Mit tud az FL-Konzol?", og.own_terms(
            {"ADAPTER_OFFICE_OWN_TERMS": "FL-Konzol"})), og.REASON_PRODUCT)

    def test_unsourced_exchanges_leave_the_history_of_a_bound_answer(self):
        history = [
            {"role": "user", "content": "Milyen titkosítás?"},
            {"role": "assistant", "content": "Általában TLS és AES-256.", "sources": []},
            {"role": "user", "content": "Mekkora a tárhely?"},
            {"role": "assistant", "content": "4 TB [#1].", "sources": [{"chunk_id": "c1"}]},
            {"role": "assistant", "content": "A feladat eredménye", "task": True},
        ]
        self.assertEqual(og.sourced_history(history), history[2:])

    def test_an_answer_saying_the_documents_lack_it(self):
        for answer in ("A dokumentumok között nincs erről információ, de általában TLS-t "
                       "használnak.",
                       "Erről nem találtam információt a dokumentumokban.",
                       "The documents do not mention the encryption; typically AES-256 is used.",
                       "There is no information about this in the provided documents.",
                       "Die Dokumente enthalten keine Angaben dazu.",
                       "Dokumenterne nævner ikke krypteringen."):
            self.assertTrue(og.admits_missing(answer), answer)
        # test 8 (X15, UC47 Q2): the box's not-found sentence in the model's own words
        for lang in ("Hungarian", "English", "Danish", "German"):
            answer = llm.office_not_found(lang, ["AI Use Case Teszt"], ["09_Projekt"])
            self.assertTrue(og.admits_missing(answer), answer)
        self.assertTrue(og.admits_missing(
            "A keresés nem hozott releváns részletet a ráfordításról. Kerestem itt: D."))
        for answer in ("Az ég a Rayleigh-szórás miatt kék.",
                       "A TCP kapcsolatorientált, az UDP nem.",
                       "Nincs szükség külön szoftverre."):
            self.assertFalse(og.admits_missing(answer), answer)

    def test_the_general_note_in_four_languages(self):
        notes = {lang: og.general_note(lang)
                 for lang in ("Hungarian", "English", "Danish", "German")}
        self.assertIn("Általános tudásból", notes["Hungarian"])
        self.assertIn("general knowledge", notes["English"])
        self.assertIn("generel viden", notes["Danish"])
        self.assertIn("allgemeinem Wissen", notes["German"])
        self.assertEqual(og.general_note(None), notes["English"])

    def test_the_figures_of_a_general_answer_the_sources_do_not_hold(self):
        answer = ("Az szja 15%, így 999 000 Ft után 149 850 Ft; dollárban $1,200, "
                  "és 2026-ban 3 lépés.")
        self.assertEqual(og.unsourced_figures(answer, ["Mennyi 999 000 Ft után?"]),
                         ["15%", "149 850 Ft", "$1,200"])
        self.assertEqual(og.unsourced_figures(answer, ["15 %", "149850", "1200 USD", "999000"]),
                         [])
        note = og.figures_note("Hungarian", ["149 850 Ft"], "Futtatás feladatként")
        self.assertIn("(149 850 Ft) nem a meghajtó dokumentumaiból", note)
        self.assertIn("használja a „Futtatás feladatként” gombot", note)
        self.assertIn("Sie", og.figures_note("German", ["1 %"], "Als Aufgabe ausführen"))

    def test_grouped_source_markers_are_written_as_single_ones(self):
        # X41: "[#1, #2]" was no citation for the box, so a sourced answer got the
        # general-knowledge note.
        self.assertEqual(og.split_citations("A védelem 90 napig él [#1, #3]."),
                         "A védelem 90 napig él [#1][#3].")
        self.assertEqual(og.split_citations("Lásd [#2-#4] és [#5–6]; [# 7]"),
                         "Lásd [#2][#3][#4] és [#5][#6]; [#7]")
        self.assertEqual(og.split_citations("Egy forrás [#1]."), "Egy forrás [#1].")
        self.assertEqual(og.split_citations("Nincs jelölő [1, 2]."), "Nincs jelölő [1, 2].")

    def test_a_range_of_two_markers_is_written_as_single_ones(self):
        # 35/4: "[#1]-[#3]" showed a dash between two superscripts, without source 2.
        self.assertEqual(og.split_citations("A díj 226 000 Ft [#1]-[#3]."),
                         "A díj 226 000 Ft [#1][#2][#3].")
        self.assertEqual(og.split_citations("Lásd [#2] – [#4] és [#6]–[#7]-[#8]"),
                         "Lásd [#2][#3][#4] és [#6][#7][#8]")
        self.assertEqual(og.split_citations("Fordítva [#4]-[#2], túl messze [#1]-[#40]"),
                         "Fordítva [#4][#2], túl messze [#1][#40]")
        self.assertEqual(og.split_citations("A [#2]-ben és a [#3]-[#4]-ben"),
                         "A [#2]-ben és a [#3][#4]-ben")

    def test_a_marker_never_splits_a_number_from_its_ending_or_sticks_to_it(self):
        # X45 (.50 M1-5, UC24, M4-2): "2 -ben", "11848", "FUV-22231" on the screen
        self.assertEqual(og.place_citations("Hibák: 2 [#1]-ben, 3[#2][#4]-ban és 5%[#3]-kal."),
                         "Hibák: 2-ben [#1], 3-ban [#2][#4] és 5%-kal [#3].")
        self.assertEqual(og.place_citations("| 118[#48] | FUV-2223[#1]. |"),
                         "| 118 [#48] | FUV-2223 [#1]. |")
        for text in ("A [#2]-ben leírtak szerint.", "Összesen 118 [#5][#8].",
                     "Szám 12 [#1]-2 között", "", None):
            self.assertEqual(og.place_citations(text), text)

    def test_a_marker_used_as_a_noun_gets_a_word(self):
        # test 10 (Z8, UC17): "a [#2] csak ... tartalmazza" read "a csak ... tartalmazza"
        hu = "Hungarian"
        self.assertEqual(og.noun_citations(
            "A lejárat 2031-ben van, a [#2] csak a teljesítés és a lejárat közötti 1826 "
            "napot tartalmazza.", hu),
            "A lejárat 2031-ben van, a forrás [#2] csak a teljesítés és a lejárat közötti "
            "1826 napot tartalmazza.")
        self.assertEqual(og.noun_citations("Az [#1] szerint 12 nap. A [#2]-ben és a [#3]-ből "
                                           "is, az [#4][#5]-tel.", hu),
                         "A forrás [#1] szerint 12 nap. A forrásban [#2] és a forrásból [#3] "
                         "is, a forrással [#4][#5].")
        self.assertEqual(og.noun_citations("Lásd a [#1] táblázatot és az [#2] adatlapot.", hu),
                         "Lásd a táblázatot [#1] és az adatlapot [#2].")
        self.assertEqual(og.noun_citations("As the [#1] says, the [#2] file.", "English"),
                         "As the source [#1] says, the file [#2].")
        # 38/3 (AA8): markers apart, a no-break space, an adjective ending, the article
        self.assertEqual(og.noun_citations("Ezt a [#2] [#3] csak becsli, a [#1], [#4] "
                                           "pedig nem; a\u00a0[#5] és [#6] sem.", hu),
                         "Ezt a forrás [#2][#3] csak becsli, a forrás [#1][#4] pedig nem; "
                         "a forrás [#5][#6] sem.")
        self.assertEqual(og.noun_citations("A [#2]-es sor és az [#3] táblázat, az [#1] "
                                           "és a [#4] szerint.", hu),
                         "A sor [#2] és a táblázat [#3], a forrás [#1] és a forrás [#4] "
                         "szerint.")
        self.assertEqual(og.noun_citations("a [#1] adatlap, the [#1] and [#2] say", hu),
                         "az adatlap [#1], the [#1] and [#2] say")
        self.assertEqual(og.noun_citations("the [#1] and [#2] say", "English"),
                         "the source [#1][#2] say")
        for text, lang in (("A díj 12 Ft [#1], a határidő 30 nap [#2].", hu),
                           ("Lásd: [#1]. Pont a[#1] és a [#2]-xyz.", hu),
                           ("| a | [#1] |", hu), ("Der [#1] sagt.", "German"),
                           ("A [#2]-es.", hu), ("A 2. [#1] pont.", hu),
                           ("", hu), (None, hu)):
            self.assertEqual(og.noun_citations(text, lang), text)

    def test_markers_in_parentheses_are_written_bare_and_empty_ones_go(self):
        # 34/6 (.52 UC38, M1-5): "([#1], [#2])" reads "(, )" on the screen, and is
        # left so when the markers of no source are dropped
        self.assertEqual(og.bare_citations("A kár 895 000 Ft ([#1], [#2]). Az ügynök ([#3])"),
                         "A kár 895 000 Ft [#1][#2]. Az ügynök [#3]")
        self.assertEqual(og.bare_citations("A kár 895 000 Ft (, ). Kifizetve ( ; ) nincs ()."),
                         "A kár 895 000 Ft. Kifizetve nincs.")
        for text in ("A tétel (lásd [#1]) hiányzik.", "Függvény: f() és (a, b).",
                     "Összesen (2 db) [#1].", "", None):
            self.assertEqual(og.bare_citations(text), text)

    def test_markers_parted_by_a_comma_are_written_together(self):
        # 50/15 (E02): a table's Source column "[#1], [#2]" read ", " once the markers went
        self.assertEqual(og.bare_citations("| Plan | [#1], [#2] |\n| Seats | [#3]; [#4] |"),
                         "| Plan | [#1][#2] |\n| Seats | [#3][#4] |")
        for text in ("Lásd [#1], majd a szöveg [#2].", "[#1], és [#2]"):
            self.assertEqual(og.bare_citations(text), text)

    def test_a_marker_of_the_boxs_own_note_goes(self):
        # 51/2 (AI21, UC29): the full review's coverage note cited as "[#11]" or "[11]",
        # a passage with no source to show
        citations = [{"ref": 1, "path": "/d/lims.csv"}, {"ref": 2, "path": None,
                                                         "origin": "company-profile",
                                                         "title": "Cégprofil"},
                     {"ref": 3, "path": None}]
        refs = og.sourced_refs(citations)
        self.assertEqual(refs, {"1", "2"})
        answer = "8 fájlt olvastam el [#3]. Hiányzik az M-26-04425 [#1], cégünk [#2]; 2 nem [3]."
        self.assertEqual(og.drop_markers(og.hash_markers(answer, 3), refs),
                         "8 fájlt olvastam el. Hiányzik az M-26-04425 [#1], cégünk [#2]; 2 nem.")
        # a bare number is a marker only beside "[#n]" markers and within the passages
        for text in ("A [1] lista elemei.", "Lásd [#1] és [7].", "[2](link) [#1]"):
            self.assertEqual(og.hash_markers(text, 3), text)

    def test_the_passage_an_unmarked_figure_came_from_is_named(self):
        # test 10 (Z6, UC07): the 341 Ft came from the October lines, only September was marked
        passages = ["2026-09 számlasorok: 1 200,00 Ft; 15%", "Módszertan: átlag, 15%",
                    "2026-10 számlasorok: 341,00 Ft; 15%", "Egyéb: 341 kg"]
        answer = "A szeptemberi összeg 1 200 Ft [#1], az októberi 341 Ft, az arány 15% [#2]."
        self.assertEqual(og.figure_refs(answer, passages, {"1", "2"}), ["3"])
        # a figure a cited passage holds, a short one or one in too many passages: nothing
        self.assertEqual(og.figure_refs("Az összeg 1 200 Ft [#1].", passages, {"1"}), [])
        self.assertEqual(og.figure_refs("Az arány 15% [#1].", passages, {"1"}), [])
        passages.append("Napló: 341 Ft")
        self.assertEqual(og.figure_refs(answer, passages + ["341 Ft"], {"1"}), [])
        self.assertEqual(og.figure_refs("", passages, {"1"}), [])
        # a table cell without its unit
        self.assertEqual(og.figure_refs("Októberben 4 512 Ft [#1].",
                                        ["Szeptember", "| 2026-10 | 4 512,00 |"], {"1"}), ["2"])
    def test_an_uncited_answer_in_the_passages_words_is_drawn_from_them(self):
        passages = [LEAD_TEXT]
        question = "Hogyan kérek leadvédelmet a partnerportálon?"
        self.assertTrue(og.drawn_from(
            "A partner a Leadek menüben rögzíti az ügyfelet, a kérelmet két munkanapon "
            "belül bírálják el, a védelem kilencven napig érvényes.", passages, question))
        # General knowledge, and an answer too short to judge, are not.
        self.assertFalse(og.drawn_from(
            "Általában a forgalmazó értékesítési vezetőjénél kell jelezni az érdeklődést "
            "írásban, mielőtt ajánlatot adnánk.", passages, question))
        self.assertFalse(og.drawn_from("Leadek menüben.", passages, question))
        self.assertFalse(og.drawn_from("A partner a Leadek menüben rögzíti az ügyfelet, a "
                                       "kérelmet elbírálják.", [], question))

    def test_an_uncited_letter_with_the_passages_codes_is_drawn_from_them(self):
        # 41/2 (AD7, .58 demo 01): a reply letter wholly from the drive, in its own words
        passages = ["Készülék: HV-IP200 infúziós pumpa, sorozatszám: HV2026-08814, gyártási "
                    "tétel (lot): L2026-07B. Gyökérok: a beszállítói tétel (BT-5521) hibás "
                    "gyári kalibrációja.", "CAPA azonosító: CAPA-2026-007; Felelős: Molnár Péter"]
        question = "Írj válaszlevelet a PN-2026-0418 panaszra."
        letter = ("Tisztelt Főorvos Asszony! Köszönjük levelét. Megvizsgáltuk a HV2026-08814-es "
                  "készüléket: a hibát a BT-5521 tételből származó modul okozta. Intézkedéseinket "
                  "a CAPA-2026-007 keretében haladéktalanul megkezdtük, és tájékoztatjuk "
                  "önöket a további lépésekről. Üdvözlettel")
        self.assertEqual(og.held_codes(letter, passages, question),
                         ["bt-5521", "capa-2026-007", "hv2026-08814"])
        self.assertTrue(og.drawn_from(letter, passages, question))
        # the question's own code, one code alone, or codes no passage writes are not enough
        self.assertFalse(og.drawn_from(
            "Tisztelt Főorvos Asszony! Köszönjük levelét a PN-2026-0418 ügyben, a HV2026-08814 "
            "készüléket megvizsgáljuk, és hamarosan tájékoztatjuk önöket a teendőkről.",
            passages, question))
        self.assertFalse(og.drawn_from(
            "Az ISO-9001 és az EN-60601 szabvány szerint a gyártó vizsgálja ki a panaszt, "
            "és tájékoztatja az ügyfelet a megtett intézkedésekről.", passages, question))
        # a date's ending is no code
        dated = passages + ["A készülék november 15-én érkezett, 22-én visszaszállítható."]
        self.assertEqual(og.held_codes("A készüléket 15-én átvettük, 22-én visszaküldjük.",
                                       dated, question), [])

    def test_unsourced_figures_recomputes_small_sums_and_reads_broken_groupings(self):
        # Test 6, V7: a sum of the question's amounts, written out, is checked, not noted
        prices = ["Mennyi a 12 000 Ft és a 8 500 Ft összesen?"]
        self.assertEqual(og.unsourced_figures("12 000 Ft + 8 500 Ft = 20 500 Ft", prices), [])
        self.assertEqual(og.unsourced_figures("12 000 Ft + 8 500 Ft = 21 500 Ft", prices),
                         ["21 500 Ft"])
        # V9: "2 340 00 Ft" is neither "2 340" nor "00 Ft" of the source's 2 340 000
        self.assertEqual(og.unsourced_figures("Keret: 2 340 00 Ft.", ["Keret: 2 340 000 Ft"]),
                         ["2 340 00"])


FAQ = ROOM + "/Vivesec/ViVeSec_GYIK_technikai.docx"
POLICY = ROOM + "/IT/szabalyzat.docx"
FEE = ROOM + "/Hatosag/KH-2026-0412_kerelem.md"
LEAD = ROOM + "/Vivesec/03_Partnerprogram/Partnerprogram_szabalyzat.docx"
PORTAL = ROOM + "/Vivesec/00_Kezdje-itt/Partnerportal.md"
LEAD_TEXT = ("Leadvédelem kérése: a partner a Leadek menüben rögzíti az ügyfelet; a kérelmet "
             "két munkanapon belül bíráljuk el, a védelem kilencven napig érvényes.")
TEXTS = {
    LEAD: LEAD_TEXT,
    PORTAL: "A partnerportálon érhető el a leadvédelem, az árlista és a marketinganyagok.",
    FAQ: "Milyen titkosítást használ a ViVeSecBox? A fájlokat AES-SIV titkosítja, a "
         "kulcscsere Curve25519.",
    POLICY: "Elfelejtett jelszó esetén a helpdesk e-mailben küld visszaállító linket.",
    FEE: "KH-2026/0412 kérelem\nIgénybe vett terület: 24 m², időszak: 30 nap.\n"
         "Díjtétel: 1 350 Ft/m²/nap.\nBefizetett összeg: 864 000 Ft.",
}


class ServiceTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.chats = []
        self.ranked = [FAQ]
        self.reply = "A ViVeSecBox AES-SIV titkosítást használ [#1]."
        for path in TEXTS:
            self.mirror.upsert(path, file=True, mtime=1, size=1)

    def post(self, path, body, timeout=None):
        self.calls.append((path, body))
        if path == "/rag/search_context":
            allowed = set(body.get("source_paths") or [])
            hits = [p for p in self.ranked if not allowed or p in allowed][:body["top_k"]]
            return {"contexts": [{"text": TEXTS[p], "source_path": p, "chunk_id": p + "#1",
                                  "score": 0.7} for p in hits]}
        if path == "/rag/table_headers":
            return {"documents": []}
        return {"ok": True}

    def chat(self, system, user, history=None, **kwargs):
        self.chats.append({"system": system, "user": user, "history": list(history or [])})
        return self.reply, 0, 0

    def ask(self, query, office=True, history=(), profile="hybrid"):
        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "GENERATE", "on"),
                   patch.object(llm, "_chat", self.chat),
                   patch.object(llm, "condense", lambda q, h, lang=None: (q, False))]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        for patcher in patches:
            patcher.start()
        try:
            return self.service._answer(
                "anna", ROOM + "/", query, 5, "Hungarian", history_snapshot=list(history),
                access=self.service.ACL.access_for("anna", None, None), profile=profile)
        finally:
            for patcher in reversed(patches):
                patcher.stop()

    def test_a_product_question_without_passages_is_not_filled_in(self):
        # The tester's case: the FAQ did not come back; the model would have said
        # "TLS and AES-256". No model call, the box says where it searched.
        self.ranked = []
        self.reply = "Nincs róla dokumentum, de általában TLS-t és AES-256-ot használnak."
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        self.assertEqual(self.chats, [])
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertIn("Kerestem itt:", result["answer"])
        self.assertNotIn("AES-256", result["answer"])
        self.assertEqual(result["office_source_bound"], og.REASON_PRODUCT)
        self.assertTrue(result["office_weak"])
        self.assertEqual(result["profile"], "hybrid")

    def test_a_document_question_without_passages_is_not_filled_in(self):
        # test 6, V2 (UC30): no diagnosis in the documents; the hybrid answer guessed one
        self.ranked = []
        self.reply = "Valószínűleg térdsérülés vagy porcsérülés gyanúja."
        result = self.ask("Milyen diagnózis szerepel az MR elrendelésénél?")
        self.assertEqual(self.chats, [])
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertNotIn("porcsérülés", result["answer"])
        self.assertEqual(result["office_source_bound"], og.REASON_DOCUMENT)
        self.assertNotIn("office_general", result)

    def test_a_document_question_with_passages_takes_the_grounded_path(self):
        self.ranked = [POLICY]
        self.reply = "A dokumentumok nem tartalmaznak diagnózist."
        result = self.ask("Milyen diagnózis szerepel az MR elrendelésénél?")
        self.assertIn("return only " + llm._OFFICE_NO_EVIDENCE, self.chats[0]["system"])
        self.assertNotIn("Answer general questions directly", self.chats[0]["system"])
        self.assertEqual(result["office_source_bound"], og.REASON_DOCUMENT)
        # A general question beside it stays hybrid.
        self.chats = []
        self.reply = "A meniszkusz a térd porckorongja."
        result = self.ask("Mi az a meniscus?")
        self.assertIn("Answer general questions directly", self.chats[0]["system"])
        self.assertTrue(result["office_general"])
        self.assertNotIn("office_source_bound", result)

    def test_the_sources_of_a_grounded_office_answer_are_the_ones_it_cites(self):
        # 54/12 (AL17, demo 02): the reseller pack's files stood under a correct answer
        self.ranked = [POLICY, FEE]
        self.reply = "A dokumentumok nem tartalmaznak diagnózist [#1]."
        result = self.ask("Milyen diagnózis szerepel az MR elrendelésénél?")
        self.assertIn("return only " + llm._OFFICE_NO_EVIDENCE, self.chats[0]["system"])
        self.assertEqual([c["path"] for c in result["citations"]], [POLICY])
        # an answer that cites nothing keeps the whole list
        self.reply = "A dokumentumok nem tartalmaznak diagnózist."
        result = self.ask("Milyen diagnózis szerepel az MR elrendelésénél?")
        self.assertEqual([c["path"] for c in result["citations"]], [POLICY, FEE])

    def test_a_product_question_takes_the_grounded_path(self):
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        system = self.chats[0]["system"]
        self.assertIn("return only " + llm._OFFICE_NO_EVIDENCE, system)
        self.assertNotIn("Answer general questions directly", system)
        self.assertIn("AES-SIV", result["answer"])
        self.assertIsNotNone(result["confidence"])
        self.assertNotIn("office_general", result)
        # The keyword search runs by word stems for the Office chat.
        self.assertTrue(all(body.get("lexical_stems") for path, body in self.calls
                            if path == "/rag/search_context"))

    def test_an_ungrounded_figure_in_a_bound_answer_is_suppressed(self):
        self.reply = "A ViVeSecBox AES-256 titkosítást használ [#1]."
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        self.assertNotIn("AES-256", result["answer"])
        self.assertIn("suppressed", result["backend"])

    def test_a_bound_answer_does_not_reuse_an_unsourced_one(self):
        history = [{"role": "user", "content": "Milyen titkosítás van a boxon?"},
                   {"role": "assistant", "content": "Általában TLS és AES-256.", "sources": []}]
        self.ask("És a jelszó helyreállítása a vivesecboxon?", history=history)
        self.assertEqual(self.chats[0]["history"], [])

    def test_a_general_question_stays_hybrid_and_is_marked(self):
        self.ranked = []
        self.reply = "Az ég a Rayleigh-szórás miatt kék."
        result = self.ask("Miért kék az ég?")
        self.assertIn("Answer general questions directly", self.chats[0]["system"])
        self.assertIn(llm.office_hybrid_rule("Hungarian"), self.chats[0]["system"])
        self.assertIn('in words like "A keresés nem hozott a kérdéshez releváns részletet, '
                      'ezért nem állítok róla semmit."', self.chats[0]["system"])
        self.assertNotIn("where you searched", self.chats[0]["system"])
        self.assertIn("Az ég a Rayleigh-szórás miatt kék.", result["answer"])
        self.assertIn("> Általános tudásból válaszoltam", result["answer"])
        self.assertTrue(result["office_general"])
        self.assertNotIn("office_source_bound", result)

    def test_a_cited_hybrid_answer_is_not_marked(self):
        self.reply = "A HX-500 léghűtéses [#1]."
        result = self.ask("Mi a HX-500 hűtése?")
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertNotIn("office_general", result)

    def test_markers_in_parentheses_never_leave_an_empty_pair(self):
        # 34/6 (.52 UC38, M1-5): "(, )" on the screen
        self.reply = "A HX-500 léghűtéses ([#1], [#4]), a gyártó nem ad mást ([#5])."
        result = self.ask("Mi a HX-500 hűtése?", office=False)
        self.assertIn("A HX-500 léghűtéses [#1], a gyártó nem ad mást.", result["answer"])
        self.assertEqual([c["ref"] for c in result["citations"]], [1])

    def test_a_sourced_answer_without_single_markers_is_not_marked(self):
        # X41: the lead protection answer came from the documents, under it "Answered
        # from general knowledge": its markers were grouped, or left out.
        self.ranked = [LEAD, PORTAL]
        query = "Hogyan kérek leadvédelmet a partnerportálon?"
        self.reply = ("A partner a Leadek menüben rögzíti az ügyfelet; a kérelmet két "
                      "munkanapon belül bírálják el [#1, #2].")
        result = self.ask(query)
        self.assertEqual(result["profile"], "hybrid")
        # AL9: the chat's focus is the programme's rules alone (the "Kezdje itt" guide no
        # longer comes with it), so the grouped markers name one passage
        self.assertIn("bírálják el [#1].", result["answer"])
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertNotIn("office_general", result)
        self.assertEqual({str(c["ref"]) for c in result["citations"]}, {"1"})
        self.reply = ("A partner a Leadek menüben rögzíti az ügyfelet, a kérelmet két "
                      "munkanapon belül bírálják el, a védelem kilencven napig érvényes.")
        result = self.ask(query)
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertNotIn("office_general", result)
        self.assertIn("uncited, drawn from the passages", result["backend"])
        # An answer of its own beside the same passages keeps the note.
        self.reply = ("Általában a forgalmazó értékesítési vezetőjénél kell jelezni az "
                      "érdeklődést írásban, mielőtt ajánlatot adnánk.")
        result = self.ask(query)
        self.assertIn("> Általános tudásból válaszoltam", result["answer"])
        self.assertTrue(result["office_general"])

    def test_the_passage_of_an_unmarked_figure_stays_among_the_sources(self):
        # test 10 (Z6, UC07): the figure's file was missing from the cards and the export
        self.ranked = [POLICY, FEE]
        self.reply = ("A jelszót a helpdesk állítja vissza [#1], a befizetett összeg "
                      "864 000 Ft.")
        result = self.ask("Mi a teendő és mennyit fizettek?", office=False)
        self.assertIn("864 000 Ft", result["answer"])
        self.assertEqual([c["path"] for c in result["citations"]], [POLICY, FEE])
        self.reply = "A jelszót a helpdesk állítja vissza [#1]."
        result = self.ask("Mi a teendő és mennyit fizettek?", office=False)
        self.assertEqual([c["path"] for c in result["citations"]], [POLICY])

    def test_a_cited_hybrid_answer_is_held_to_the_figures_of_its_sources(self):
        # test 5 (Q3): the number check runs on the hybrid path once the answer cites
        self.reply = "A kulcscsere Curve25519 [#1]."
        result = self.ask("Mi az eljárás neve?")
        self.assertIn("Curve25519 [#1]", result["answer"])
        self.assertNotIn("suppressed", result["backend"])
        self.reply = "A HX-500 léghűtéses [#1], ára 149 850 Ft."
        result = self.ask("Mi a HX-500 hűtése?")
        self.assertNotIn("149 850", result["answer"])
        self.assertIn("suppressed: ungrounded numbers", result["backend"])

    def test_a_text_question_loses_only_the_sentence_with_an_unbacked_figure(self):
        # AK12 (test 21, K18): "nem közöl ellenőrizetlen számot" for a NIS2 text question
        self.ranked = [FAQ]
        for profile in ("hybrid", "grounded"):
            self.reply = ("A fájlokat AES-SIV titkosítja [#1]. A kulcscsere Curve25519 [#1]. "
                          "A kulcsokat 72 óránként cseréli.")
            result = self.ask("Milyen titkosítással dolgozik a vivesecbox?", profile=profile)
            answer = result["answer"]
            self.assertIn("unbacked sentences removed", result["backend"], profile)
            self.assertNotIn("suppressed", result["backend"])
            self.assertIn("A fájlokat AES-SIV titkosítja [#1]. A kulcscsere Curve25519 [#1].",
                          answer)
            self.assertNotIn("72", answer.split("---")[0])
            self.assertIn("> A válaszból kimaradt 1 mondat", answer)
            if result["confidence"] is not None:
                self.assertNotEqual("green", result["confidence"]["band"])
                self.assertIn("unbacked_removed", result["confidence"]["degraded"])
        # a fabricated price still withholds the whole answer
        self.reply = ("A fájlokat AES-SIV titkosítja [#1]. A kulcscsere Curve25519 [#1]. "
                      "A titkosítási modul ára 149 850 Ft.")
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?")
        self.assertIn("suppressed: ungrounded numbers", result["backend"])
        self.assertNotIn("AES-SIV titkosítja", result["answer"])

    def test_a_withheld_calculation_says_why_and_keeps_its_sources(self):
        # X48 (test 9, UC13): a wrong fee was withheld, and only a "System message" with
        # no source was left. 40/2 (AC2): no source rows in the answer's place either --
        # why, the task suggestion, and the passage among the sources.
        self.ranked = [FEE]
        for profile in ("hybrid", "grounded"):
            self.reply = ("A díj 24 m² × 30 nap × 1 350 Ft = 1 134 000 Ft [#1]; befizetve "
                          "864 000 Ft [#1], a különbözet 270 000 Ft.")
            result = self.ask("Mennyi a KH-2026/0412 kérelem szerinti díj?", profile=profile)
            answer = result["answer"]
            self.assertIn("suppressed: ungrounded numbers", result["backend"])
            self.assertIn("Futtassa a kérdést feladatként", answer)
            self.assertIn("„Futtatás feladatként” gombot", answer)
            for figure in ("1 350", "864 000", "1 134 000", "270 000", "[#1]"):
                self.assertNotIn(figure, answer)
            self.assertNotIn("Számolási megjegyzés", answer)
            self.assertEqual([c["path"] for c in result["citations"]], [FEE])

    def test_a_general_answer_names_its_unchecked_figures(self):
        # test 5 (Q3, UC28): a tax computed from general knowledge, no source
        self.ranked = []
        self.reply = "Az szja 15%, így 999 000 Ft jövedelem után 149 850 Ft a fizetendő adó."
        result = self.ask("Mennyi szja-t kell fizetni 999 000 Ft után?")
        self.assertIn(self.reply, result["answer"])
        self.assertIn("> Általános tudásból válaszoltam", result["answer"])
        self.assertIn("> A válaszban szereplő számok (15%, 149 850 Ft) nem a meghajtó",
                      result["answer"])
        self.assertIn("„Futtatás feladatként”", result["answer"])
        self.assertIn("unsourced figures noted", result["backend"])
        self.reply = "Az ég a Rayleigh-szórás miatt kék."
        result = self.ask("Miért kék az ég?")
        self.assertNotIn("A válaszban szereplő számok", result["answer"])
        self.reply = "Az szja 15%, így 149 850 Ft."
        result = self.ask("Mennyi szja-t kell fizetni 999 000 Ft után?", office=False)
        self.assertNotIn("A válaszban szereplő számok", result["answer"])

    def test_an_unsourced_answer_saying_no_document_is_replaced(self):
        self.reply = "A dokumentumokban nincs erről információ, de általában léghűtéses."
        result = self.ask("Mi a HX-500 hűtése?")
        self.assertNotIn("léghűtéses", result["answer"])
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertIn("unsourced answer replaced", result["backend"])
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertTrue(result["office_weak"])

    def test_the_models_own_not_found_sentence_gets_no_general_note(self):
        # test 8 (X15, UC47 Q2): "A keresés nem hozott ... releváns részletet" written by
        # the model on the hybrid path was marked "Általános tudásból válaszoltam"
        self.reply = ("A keresés nem hozott a kérdéshez releváns részletet a projekt "
                      "ráfordításáról, ezért nem állítok róla semmit. Kerestem itt: Room.")
        result = self.ask("Mennyi a tényleges ráfordítás a tervhez képest?")
        self.assertEqual(result["profile"], "hybrid")
        self.assertIn("A keresés nem hozott a kérdéshez releváns részletet", result["answer"])
        self.assertIn("unsourced answer replaced", result["backend"])
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertNotIn("office_general", result)

    def test_the_matrix_ai_hybrid_is_unchanged(self):
        self.ranked = []
        self.reply = "Nincs róla dokumentum, de általában TLS-t használnak."
        result = self.ask("Milyen titkosítással dolgozik a vivesecbox?", office=False)
        self.assertIn("általában TLS", result["answer"])
        self.assertNotIn("GENERAL KNOWLEDGE LIMIT", self.chats[0]["system"])
        self.assertNotIn("office_source_bound", result)
        self.assertNotIn("office_general", result)
        self.assertFalse(any(body.get("lexical_stems") for path, body in self.calls
                             if path == "/rag/search_context"))
        self.chats = []
        self.ask("Milyen diagnózis szerepel az MR elrendelésénél?", office=False)
        self.assertIn("Answer general questions directly", self.chats[0]["system"])

    def test_the_grounded_profile_uses_the_office_evidence_signal(self):
        self.ask("Miért kék az ég?", profile="grounded")
        self.assertIn("return only " + llm._OFFICE_NO_EVIDENCE, self.chats[0]["system"])


if __name__ == "__main__":
    unittest.main()
