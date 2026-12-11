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
        self.assertNotIn("### 3.", fixed)
        self.assertNotIn("nem követhető", fixed)
        self.assertIn("### 4. M-26-04425 – hiányzó bejegyzés\n\nAz M-26-04425 nem szerepel", fixed)

    def test_without_a_complete_comparison_nothing_changes(self):
        text = "Az M-26-04418 nem szerepel az eseménynaplóban."
        contexts = [dict(CONTEXTS[0], register=dict(REGISTER, complete=False))] + CONTEXTS[1:]
        self.assertEqual(ac.repair(text, contexts, "Hungarian"), (text, []))
        self.assertEqual(ac.repair("Csak az M-26-04425 hiányzik az eseménynaplóból.",
                                   CONTEXTS, "Hungarian"),
                         ("Csak az M-26-04425 hiányzik az eseménynaplóból.", []))


if __name__ == "__main__":
    unittest.main()
