"""41/3 (AD6, UC29): a record the answer says is missing from a file that holds it.

    python -m unittest absence_check_test
"""
import json
import os
import unittest

import absence_check as ac

LOG = "/d/UC29__mintakezelesi_esemenyek_2026-11-12.csv"
LIMS = "/d/UC29__LIMS_export_2026-11-12.csv"
REGISTER = {"tables": [LIMS, LOG], "shared": ["M-26-%05d" % n for n in range(4411, 4425)],
            "only": {LIMS: ["M-26-04425"]}, "checked": ["beerkezes", "centrifugalas"],
            "gaps": [], "complete": True}
CONTEXTS = [{"source_path": "", "origin": "register-compare", "register": REGISTER,
             "text": "REGISTER COMPARISON …"},
            {"source_path": LOG, "text": "minta_id: M-26-04411; esemeny: beerkezes; "
                                         "idopont: 2026-11-12 08:05"},
            {"source_path": "/d/UC29__SOP-LAB-014_mintakezeles_v6.md",
             "text": "A mintakezelési eseménynaplóba minden lépést rögzíteni kell."}]


def _real():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                        "ad3_ad6_real_answers.json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["UC29_Q3"]


class FoundTest(unittest.TestCase):
    def test_the_real_answers_call_logged_samples_missing(self):
        case = _real()
        expected = ["M-26-%05d" % n for n in range(4418, 4425)]
        for key in ("answer_r1", "answer_r3"):
            found = ac.found(case[key], case["contexts"])
            self.assertEqual([f[0] for f in found], expected, key)
            self.assertEqual({f[1] for f in found},
                             {"UC29__mintakezelesi_esemenyek_2026-11-12.csv"}, key)
        # the sample the box found missing is not asked about
        self.assertIn("M-26-04425", case["answer_r1"] + case["answer_r3"])

    def test_a_range_a_row_and_a_missing_step(self):
        for text, reason in (
                ("Az M-26-04418–M-26-04420 minták teljesen hiányoznak az eseménynaplóból.",
                 "register"),
                ("| M-26-04423 | Nincs bejegyzés az eseménynaplóban [#2] |", "register"),
                ("Az M-26-04411 mintánál hiányzik a beérkezés az eseménynaplóban.", "event")):
            found = ac.found(text, CONTEXTS)
            self.assertTrue(found, text)
            self.assertEqual({f[2] for f in found}, {reason}, text)
        self.assertEqual([f[0] for f in ac.found(
            "Az M-26-04418–M-26-04420 minták teljesen hiányoznak az eseménynaplóból.",
            CONTEXTS)], ["M-26-04418", "M-26-04419", "M-26-04420"])

    def test_without_a_register_the_files_rows_and_the_answers_quotes_decide(self):
        contexts = CONTEXTS[1:]
        found = ac.found("Az M-26-04411 minta teljesen hiányzik az eseménynaplóból.", contexts)
        self.assertEqual(found, [("M-26-04411", "UC29__mintakezelesi_esemenyek_2026-11-12.csv",
                                  "row")])
        text = ("Az M-26-04423 beérkezése az eseménynaplóban 10:20 [#1].\n"
                "Az M-26-04423 minta teljesen hiányzik az eseménynaplóból.")
        self.assertEqual([f[2] for f in ac.found(text, contexts)], ["cited"])

    def test_the_right_answer_and_other_claims_are_none(self):
        for text in ("Csak az M-26-04425 mintához nincs bejegyzés az eseménynaplóban.",
                     "Az M-26-04423 beérkezése a LIMS-ben 09:12, az eseménynaplóban 10:20.",
                     "Az M-26-04418 mintánál nem hiányzik bejegyzés az eseménynaplóból.",
                     "A KA-01 karbantartás nincs az eseménynaplóban.",
                     "Az M-26-04418 minta hiányzik."):
            self.assertEqual(ac.found(text, CONTEXTS), [], text)
        self.assertEqual(ac.found("Az M-26-04418 teljesen hiányzik az eseménynaplóból.", []),
                         [])

    def test_a_code_inside_another_records_field_is_no_record(self):
        # 41/3 B run (UC39): T-100 is a fee code, the billing file writes it only in
        # another client's invoice line ("tetel: T-100 többlettétel …")
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                            "ad3_ad6_real_answers.json")
        with open(path, encoding="utf-8") as handle:
            contexts = json.load(handle)["UC39_Q2"]["contexts"]
        text = ("A többletkönyvelés és többletlétszám után járó díjak (T-100: 9 000 Ft / 100 "
                "tétel, T-110: 4 500 Ft / fő) **még nem szerepelnek az októberi "
                "számlázásban** [#3] – csak az alap átalánydíj (140 000 Ft) lett számlázva.")
        self.assertEqual(ac.found(text, contexts), [])
        # the invoice number is the key of its row
        self.assertEqual([f[:2] for f in ac.found(
            "Az EFK-2026-1105 számla nem szerepel a számlázásban [#3].", contexts)],
            [("EFK-2026-1105", "UC39__szamlazas_2026-10.csv")])

    def test_a_list_items_missing_steps_are_its_subjects(self):
        # 51/2 (AI21, the 50/8 local runs): the record only at the head of the item, a
        # value of the log ("KA-01") or another document ("SOP-LAB-014") in the claim
        for text in (
                "- **M-26-04411** – csak átadás esemény van; beérkezés és centrifugálás "
                "hiányzik [#2].",
                "- **M-26-04411** – az eseménynaplóban csak átadás analizátorra esemény "
                "szerepel (2026-11-12 08:49, KA-01); beérkezési és centrifugálási esemény "
                "hiányzik [#2].",
                "- **M-26-04411** – az eseménynapló excerptjében csak átadás látható "
                "(2026-11-12 08:49, KA-01), beérkezési és centrifugálási bejegyzés nincs [#2].",
                "- **M-26-04411** – az eseménynapló egyetlen bejegyzést tartalmaz hozzá [#2]. "
                "A beérkezési és a centrifugálási esemény hiányzik, noha az SOP-LAB-014 4.5 "
                "pontja minden lépést előír [#3]."):
            self.assertEqual(ac.found(text, CONTEXTS), [
                ("M-26-04411", "UC29__mintakezelesi_esemenyek_2026-11-12.csv", "event")], text)
        # not a list item: the clause's own code stays its subject
        self.assertEqual(ac.found("Az átadás a KA-01-en történt, a beérkezési bejegyzés "
                                  "nincs meg [#2].", CONTEXTS), [])

    def test_an_entry_a_files_reading_quotes_is_not_missing(self):
        # 51/2 (AI21, local run base 5): the reading of the maintenance log says the KA-02
        # QC is missing, and quotes its row
        log = "/d/UC29__muszer_karbantartasi_naplo.csv"
        contexts = [{"source_path": log, "origin": "review", "text": (
            "A fájl válasza: a KA-02 QC-bejegyzése hiányzik.\n"
            "- KA-02 sikertelen QC-bejegyzés, ehhez nincs LIMS-adat \"idopont: 2026-11-12 "
            "07:30; eszkoz: KA-02; tevekenyseg: napi QC (2 szint); eredmeny: sikertelen\" "
            "(p.1)")}]
        text = ("**KA-02** – a karbantartási napló 2026-11-12-ről csak a KA-01 sikeres napi "
                "QC-jét tartalmazza; a KA-02 aznapi QC-bejegyzése hiányzik abból a naplóból, "
                "noha három minta került rá [#1].")
        self.assertEqual(ac.found(text, contexts), [
            ("KA-02", "UC29__muszer_karbantartasi_naplo.csv", "step")])
        self.assertIn("a fájl egy részlete tartalmazza ezt a bejegyzését",
                      ac.note(ac.found(text, contexts), "Hungarian"))
        # another day, or an entry the row does not hold, is no such entry
        for other in (text.replace("2026-11-12", "2026-11-13"),
                      "A karbantartási naplóban a KA-02-nek nincs sikeres QC-je [#1].",
                      "A karbantartási naplóban a KA-02 elektródcseréje hiányzik [#1]."):
            self.assertEqual(ac.found(other, contexts), [], other)


class EmptyCellsTest(unittest.TestCase):
    def test_one_empty_cell_of_a_filled_column(self):
        text = ("| Minta | Eltérés | Forrás |\n|---|---|---|\n| M-26-04411 | időeltérés | [#2] |\n"
                "| M-26-04423 | | [#2] |\n| M-26-04425 | nincs bejegyzés | [#1] |")
        self.assertEqual(ac.empty_cells(text), ["M-26-04423 / Eltérés"])

    def test_a_total_row_and_a_sparse_column_are_none(self):
        text = ("| Tétel | Óra | Összeg |\n|---|---|---|\n| T-100 | 2 | 54 000 |\n"
                "| T-200 | 6,5 | 91 000 |\n| Összesen | | 145 000 |")
        self.assertEqual(ac.empty_cells(text), [])
        text = ("| Minta | Megjegyzés |\n|---|---|\n| A | |\n| B | |\n| C | x |")
        self.assertEqual(ac.empty_cells(text), [])


class RuleNoteTest(unittest.TestCase):
    def test_rule_and_note_name_the_records_and_why(self):
        items = [("M-26-04418", "log.csv", "register"), ("M-26-04419", "log.csv", "register")]
        self.assertIn("M-26-04418, M-26-04419", ac.rule(items))
        self.assertIn("In both tables", ac.rule(items))
        self.assertIn("EMPTY CELLS", ac.rule(items, ["M-26-04423 / Eltérés"]))
        note = ac.note(items, "Hungarian", ["M-26-04423 / Eltérés"])
        self.assertIn("M-26-04418, M-26-04419 (log.csv: a doboz összevetése szerint mindkét "
                      "táblában szerepel)", note)
        self.assertIn("üres cella", note)
        self.assertIn("in beiden Tabellen", ac.note(items, "German"))
        self.assertTrue(ac.note(items, "Klingon"))


class RepairTest(unittest.TestCase):
    def test_the_real_answers_lose_the_wrong_rows_and_get_the_box_comparison(self):
        # 42/2 (AE4): the .58/.59 answer's "no event entry at all" table of 8 samples
        case = _real()
        for key in ("answer_r1", "answer_r3"):
            fixed, removed = ac.repair(case[key], case["contexts"], "Hungarian")
            self.assertEqual(sorted(removed), ["M-26-%05d" % n for n in range(4418, 4425)], key)
            self.assertEqual(ac.found(fixed, case["contexts"]), [], key)
            self.assertIn("M-26-04425", fixed, key)
            self.assertIn("**A doboz összevetése** (a(z) UC29__LIMS_export_2026-11-12.csv és "
                          "a(z) UC29__mintakezelesi_esemenyek_2026-11-12.csv minden sora): "
                          "14 rekord mindkét táblában szerepel.", fixed, key)
            self.assertIn("hiányzik: M-26-04425.", fixed, key)
            self.assertNotIn("\n\n\n", fixed)

    def test_a_mixed_row_keeps_the_record_the_box_found_missing(self):
        text = ("Hiányzó bejegyzések:\n\n| Minta | Megjegyzés |\n|---|---|\n"
                "| M-26-04418, M-26-04425 | Nincs bejegyzés az eseménynaplóban [#2] |\n\n"
                "Az M-26-04423 beérkezése ellentmondásos.")
        register = dict(REGISTER, key="minta_id", conflicts=[
            {"id": "M-26-04423", "column": "beerkezes", "value": "2026-11-12 09:12",
             "other": "beérkezés 2026-11-12 10:20"}])
        contexts = [dict(CONTEXTS[0], register=register)] + CONTEXTS[1:]
        fixed, removed = ac.repair(text, contexts, "Hungarian")
        self.assertEqual(removed, ["M-26-04418"])
        self.assertIn("| M-26-04425 | Nincs bejegyzés az eseménynaplóban [#2] |", fixed)
        self.assertIn("azonosító: minta_id", fixed)
        self.assertIn("M-26-04423", fixed.split("**A doboz összevetése**")[1])
        self.assertTrue(fixed.endswith("Az M-26-04423 beérkezése ellentmondásos."))

    def test_a_heading_naming_the_record_takes_its_section(self):
        # 44/4: cutting the claim out of the heading left a bare "### 3." and its sentences
        text = ("## Eltérések\n\n### 3. M-26-04418 nem szerepel az eseménynaplóban\n\n"
                "A minta útja így nem követhető [#2].\n\n"
                "### 4. M-26-04425 – hiányzó bejegyzés\n\n"
                "Az M-26-04425 nem szerepel az eseménynaplóban [#2].")
        fixed, removed = ac.repair(text, CONTEXTS, "Hungarian")
        self.assertEqual(removed, ["M-26-04418"])
        self.assertNotIn("M-26-04418 nem szerepel", fixed)
        self.assertNotIn("nem követhető", fixed)
        # 51/2: the heading after it counts on
        self.assertIn("### 3. M-26-04425 – hiányzó bejegyzés\n\nAz M-26-04425 nem szerepel", fixed)

    def test_a_list_item_goes_whole_and_its_emptied_list_takes_its_intro(self):
        # 51/2 (AI21): "csak átadás" stayed in the item when only the clause went
        text = ("## 3. Hiányos sorozat\n\nAz SOP 4.5 pontja minden lépést előír [#3]. Az "
                "alábbi mintáknál hiányos a sorozat:\n\n"
                "- **M-26-04411** – az eseménynapló egyetlen bejegyzést tartalmaz hozzá [#2]. "
                "A beérkezési és a centrifugálási esemény hiányzik.\n\n"
                "**Hiányos eseménysor:**\n"
                "- **M-26-04413** – csak tárolás van; beérkezés hiányzik [#2].\n\n"
                "## 4. Ellentmondás\n\n- **M-26-04423** – LIMS 09:12, napló 10:20 [#2].")
        fixed, removed = ac.repair(text, CONTEXTS, "Hungarian")
        self.assertEqual(removed, ["M-26-04411", "M-26-04413"])
        self.assertNotIn("egyetlen bejegyzést", fixed)
        self.assertNotIn("csak tárolás", fixed)
        self.assertNotIn("alábbi mintáknál", fixed)
        self.assertNotIn("Hiányos eseménysor", fixed)
        # the section held nothing else: its heading goes, the next one counts on
        self.assertNotIn("Hiányos sorozat", fixed)
        self.assertTrue(fixed.startswith("**A doboz összevetése**"), fixed)
        self.assertTrue(fixed.endswith("## 3. Ellentmondás\n\n- **M-26-04423** – LIMS 09:12, "
                                       "napló 10:20 [#2]."), fixed)
        # a list keeping an item keeps its intro
        kept = text.replace("- **M-26-04413**", "- **M-26-04425** – nincs a naplóban [#2].\n"
                                                "- **M-26-04413**")
        self.assertIn("**Hiányos eseménysor:**\n- **M-26-04425**",
                      ac.repair(kept, CONTEXTS, "Hungarian")[0])

    def test_a_paragraph_under_a_heading_naming_the_record_is_its_claim(self):
        # 51/2 (AI21, local run baseb 2): the claim's paragraph names no record
        text = ("### 1. M-26-04425 – hiányzik\n\nNincs az eseménynaplóban [#2].\n\n"
                "### 2. M-26-04414 – hiányzó események\n\nEhhez a mintához az eseménynaplóban "
                "csak beérkezési bejegyzés látható (07:44), centrifugálás és "
                "analizátor-esemény hiányzik [#2].\n\n- Eseménynapló: csak beérkezés [#2]\n\n"
                "### 3. M-26-04423 – ellentmondó időrend\n\nLIMS 09:12, napló 10:20 [#2].")
        self.assertEqual([f[0] for f in ac.found(text, CONTEXTS)], ["M-26-04414"])
        fixed, removed = ac.repair(text, CONTEXTS, "Hungarian")
        self.assertEqual(removed, ["M-26-04414"])
        self.assertNotIn("04414", fixed.split("**A doboz összevetése**")[0])
        self.assertNotIn("csak beérkezés", fixed)
        self.assertIn("\n### 2. M-26-04423 – ellentmondó időrend", fixed)

    def test_an_emptied_heading_goes_and_the_boxs_own_words_are_no_claim(self):
        # 51/2 (AI21, local run fix 0): the heading stayed over the box's comparison, and
        # its "beérkezés" made the box's "hiány-állítását (M-26-04414)" a claim again
        text = ("## 1. Ellentmondás\n\n- **M-26-04423** – LIMS 09:12, napló 10:20 [#2].\n\n"
                "## 2. Hiányos sor (a beérkezés megvan, a többi lépés nincs)\n\n"
                "- **M-26-04414** – csak beérkezés van; a centrifugálás hiányzik [#2].\n\n"
                "## 3. Háttér\n\nA KA-02 QC-je sikertelen volt.")
        fixed, removed = ac.repair(text, CONTEXTS, "Hungarian")
        self.assertEqual(removed, ["M-26-04414"])
        self.assertNotIn("Hiányos sor", fixed)
        self.assertIn("**A doboz összevetése**", fixed)
        self.assertIn("\n## 2. Háttér", fixed)
        self.assertEqual(ac.found(fixed, CONTEXTS), [])
        kept = text.replace("nincs)\n\n", "nincs)\n\nAz SOP 4.5 minden lépést előír [#3].\n\n")
        fixed, _ = ac.repair(kept, CONTEXTS, "Hungarian")
        self.assertIn("## 2. Hiányos sor (a beérkezés megvan", fixed)
        self.assertEqual(ac.found(fixed, CONTEXTS), [])

    def test_a_bold_led_paragraph_and_an_enumerated_piece(self):
        # 51/2 (AI21, local final runs 0 and 1)
        text = ("Egyikük hiányzik:\n\n**M-26-04414** (Elektrolit panel): a LIMS 08:39-et ír, de "
                "a naplóhoz csak a beérkezés tartozik (07:44) [#2]. A centrifugálás esemény "
                "hiányzik.\n\n## Összegzés\n\n- **Ellentmondó bejegyzések:** M-26-04423 "
                "(időrendi ellentmondás), M-26-04414 (hiányzó események az eseménynaplóban), "
                "M-26-04424 (státusz) [#2]")
        fixed, removed = ac.repair(text, CONTEXTS, "Hungarian")
        self.assertEqual(removed, ["M-26-04414"])
        self.assertTrue(fixed.startswith("**A doboz összevetése**"), fixed)
        self.assertTrue(fixed.endswith("- **Ellentmondó bejegyzések:** M-26-04423 (időrendi "
                                       "ellentmondás), M-26-04424 (státusz) [#2]"), fixed)
        # "nem látható": a step not seen is called missing too
        self.assertEqual([f[0] for f in ac.found(
            "- **M-26-04414** – centrifugálás esemény nem látható az eseménynaplóban [#2].",
            CONTEXTS)], ["M-26-04414"])

    def test_without_a_complete_comparison_nothing_changes(self):
        text = "Az M-26-04418 nem szerepel az eseménynaplóban."
        contexts = [dict(CONTEXTS[0], register=dict(REGISTER, complete=False))] + CONTEXTS[1:]
        self.assertEqual(ac.repair(text, contexts, "Hungarian"), (text, []))
        self.assertEqual(ac.repair("Csak az M-26-04425 hiányzik az eseménynaplóból.",
                                   CONTEXTS, "Hungarian"),
                         ("Csak az M-26-04425 hiányzik az eseménynaplóból.", []))


if __name__ == "__main__":
    unittest.main()
