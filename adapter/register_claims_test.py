"""Tests of register_claims (44/4, AF5): claims both tables' rows do not bear out."""
import json
import os
import unittest

import register_claims as rcl
import register_compare as rc

LIMS = "/storage/drives/lab/UC29__LIMS_export_2026-11-12.csv"
LOG = "/storage/drives/lab/UC29__mintakezelesi_esemenyek_2026-11-12.csv"
QUESTION = ("Melyik mintához hiányzik a mintakezelési eseménynapló bejegyzés, vagy ellentmond "
            "a LIMS-adatnak?")
HELD = "eredmény visszatartva"
FREE = "eredmény felszabadítva"
LIMS_ROWS = [
    ("M-26-04414", "2026-11-12 07:44", "KA-02", HELD),
    ("M-26-04417", "2026-11-12 08:23", "KA-01", HELD),
    ("M-26-04419", "2026-11-12 08:49", "KA-02", HELD),
    ("M-26-04420", "2026-11-12 09:02", "KA-01", HELD),
    ("M-26-04421", "2026-11-12 09:15", "KA-01", FREE),
    ("M-26-04423", "2026-11-12 09:12", "KA-01", HELD),
    ("M-26-04424", "2026-11-12 09:54", "KA-02", FREE),
    ("M-26-04425", "2026-11-12 10:07", "KA-01", FREE),
]
LOG_ROWS = [
    ("2026-11-12 07:44", "M-26-04414", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 08:52", "M-26-04414", "tárolás hűtőben analízisig", "H-2"),
    ("2026-11-12 09:40", "M-26-04414", "átadás analizátorra", "KA-02"),
    ("2026-11-12 08:23", "M-26-04417", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 11:58", "M-26-04417", "átadás analizátorra", "KA-01"),
    ("2026-11-12 08:49", "M-26-04419", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 10:30", "M-26-04419", "átadás analizátorra", "KA-02"),
    ("2026-11-12 09:02", "M-26-04420", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 09:55", "M-26-04420", "tárolás hűtőben analízisig", "H-3"),
    ("2026-11-12 10:35", "M-26-04420", "átadás analizátorra", "KA-01"),
    ("2026-11-12 09:15", "M-26-04421", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 11:05", "M-26-04421", "átadás analizátorra", "KA-02"),
    ("2026-11-12 10:00", "M-26-04423", "átadás analizátorra", "KA-01"),
    ("2026-11-12 10:20", "M-26-04423", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 09:54", "M-26-04424", "beérkezés, mintaátvétel", "Recepció"),
    ("2026-11-12 11:07", "M-26-04424", "tárolás hűtőben analízisig", "H-2"),
    ("2026-11-12 12:02", "M-26-04424", "átadás analizátorra", "KA-02"),
]


def chunk(path, headers, rows, note=None):
    lines = ["Columns: " + " | ".join(headers)]
    lines += ["; ".join("%s: %s" % (h, v) for h, v in zip(headers, row) if v) for row in rows]
    if note:
        lines.append(note)
    return {"text": "\n".join(lines), "source_path": path, "chunk_id": path + "#1"}


def contexts(note=None):
    out = rc.compare(QUESTION, [
        (LIMS, [chunk(LIMS, ["minta_id", "beerkezes", "muszer", "statusz"], LIMS_ROWS, note)]),
        (LOG, [chunk(LOG, ["idopont", "minta_id", "esemeny", "helyszin_eszkoz"], LOG_ROWS)])])
    return out["contexts"]


def real_answer(key="uc29_base_r1"):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata",
                        "af5_uc29_answer.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)[key]


class RegisterClaimsTest(unittest.TestCase):
    def test_the_comparison_keeps_both_tables_rows(self):
        register = contexts()[0]["register"]
        self.assertEqual(register["conflicts"][0]["id"], "M-26-04423")
        self.assertEqual(len(register["rows"][LOG]), len(LOG_ROWS))
        self.assertEqual(register["rows"][LIMS][3]["muszer"], "KA-01")

    def test_the_real_answer_loses_its_third_and_fourth_sample(self):
        # 44/4 (AF5, .61 base run 1): M-26-04420 "H-3 vs KA-01" (two fields of the log)
        # and M-26-04424 "LIMS 09:54 vs. log 09:54" next to the two right ones
        answer = real_answer()
        found = rcl.found(answer, contexts())
        self.assertEqual(sorted({item[1] for item in found}), ["M-26-04420", "M-26-04424"])
        self.assertIn("CLAIMS THE TABLES' ROWS DO NOT BEAR OUT", rcl.rule(found))
        text, note = rcl.fix(answer, contexts(), "Hungarian")
        self.assertNotIn("### M-26-04424", text)
        self.assertNotIn("| **M-26-04424** |", text)
        self.assertNotIn("| **M-26-04420** | Eszköz-ellentmondás", text)
        self.assertNotIn("H-3 hűtőhöz köti", text)
        # the row of the held samples stays, without its wrong clause
        self.assertIn("| M-26-04420 | KA-01 | eredmény visszatartva | Szerepel a bejelentésben |",
                      text)
        # the two right ones and the rest of the answer stay
        self.assertIn("### M-26-04423 – beérkezés időpontja ellentmondás", text)
        self.assertIn("| **M-26-04425** | Teljes hiány az eseménynaplóban", text)
        self.assertIn("időrendi ellentmondás az eseménynaplón belül", text)
        self.assertIn("**Adatkontroll & Audit Info**", text)
        self.assertIn("M-26-04420", note)
        self.assertIn("M-26-04424", note)
        self.assertTrue(note.startswith("A doboz"))
        self.assertEqual(rcl.found(text, contexts()), [])

    def test_a_section_left_with_only_its_conclusion_goes_whole(self):
        # 44/4 (fix run 3): "## 3. A DEV-2026-019 bejelentés ellentmondása" kept its heading
        # and "A bejelentés tehát … ellentmondásban áll" once the 04420 sentence went
        answer = real_answer("uc29_fix_r3_second_call")
        text, note = rcl.fix(answer, contexts(), "Hungarian")
        self.assertNotIn("DEV-2026-019 bejelentés ellentmondása", text)
        self.assertNotIn("tehát nem az eseménynaplóval", text)
        self.assertNotIn("| **M-26-04420** |", text)
        self.assertNotIn("---\n\n---", text)
        self.assertIn("## 2. Ellentmondó bejegyzés", text)
        self.assertIn("## 3. Összegzés", text)
        self.assertIn("\nA LIMS-export szerint a beérkezés 09:12-kor", text)
        self.assertIn("| **M-26-04423** | Ellentmondó beérkezési időpont", text)
        self.assertIn("M-26-04420", note)
        self.assertEqual(rcl.found(text, contexts()), [])

    def test_a_count_against_the_table_is_set_right_with_its_blame(self):
        # the .60 retest: "6 minta ... (a forrás 5 mintát sorol fel, noha 6-ról beszél)"
        answer = ("A LIMS-export 6 minta státuszát jelöli »eredmény visszatartva« értékkel "
                  "(M-26-04414, M-26-04417, M-26-04419, M-26-04420, M-26-04423) (a forrás 5 "
                  "mintát sorol fel, noha 6-ról beszél) [#1].")
        self.assertEqual(rcl.found(answer, contexts()),
                         [("count", HELD, "count", ("UC29__LIMS_export_2026-11-12.csv", 6, 5))])
        text, note = rcl.fix(answer, contexts(), "Hungarian")
        self.assertEqual(text, "A LIMS-export 5 minta státuszát jelöli »eredmény visszatartva« "
                               "értékkel (M-26-04414, M-26-04417, M-26-04419, M-26-04420, "
                               "M-26-04423) [#1].")
        self.assertIn("„eredmény visszatartva” a(z) UC29__LIMS_export_2026-11-12.csv fájlban "
                      "5 rekordnál", note)
        right = "A LIMS-ben öt minta státusza „eredmény visszatartva” [#1]."
        self.assertEqual(rcl.found(right, contexts()), [])

    def test_what_the_rows_cannot_settle_stays(self):
        answer = "\n".join([
            # the same field, two values: a contradiction the box did not compare
            "- M-26-04421 ellentmondás: a LIMS szerint a műszer KA-01, a napló átadása KA-02.",
            # a record the comparison flagged itself
            "- M-26-04423 ellentmondás: a LIMS 09:12, a napló 10:20.",
            # an order within the log
            "- M-26-04424 eltérés: az átadás 12:02, a beérkezés 09:54 előtt nem lehetett.",
            # two records in one sentence
            "- Ellentmondás: M-26-04414 (KA-02) és M-26-04420 (H-3 hűtő).",
            # a value no row of the tables holds
            "- M-26-04420 ellentmondás: a bejelentés KA-03-at ír, a LIMS KA-01-et.",
        ])
        self.assertEqual(rcl.found(answer, contexts()), [])
        self.assertEqual(rcl.fix(answer, contexts(), "Hungarian"), (answer, ""))

    def test_a_wrong_list_item_goes_with_its_footnote_and_the_numbering_goes_on(self):
        # 46/2 (AG4): the item's claim spans its sub-lines; the footnote only said "not
        # verifiable"; the summary counts the items
        answer = "\n".join([
            "## Eltérések", "",
            "1. **M-26-04425** – Teljes hiány az eseménynaplóban.",
            "2. **M-26-04423** – Beérkezés: LIMS 09:12, napló 10:20.",
            "3. **M-26-04420** – Eszközeltérés",
            "   - Bejelentés: H-3 hűtő",
            "   - LIMS: KA-01 analizátor",
            "   - Megjegyzés: nem igazolható¹",
            "4. **M-26-04424** – Más.", "",
            "¹ nem igazolható a nyers adatokból.", "",
            "Összesen 4 eltérés van."])
        self.assertEqual([i[1] for i in rcl.found(answer, contexts())], ["M-26-04420"])
        text, note = rcl.fix(answer, contexts(), "Hungarian")
        self.assertNotIn("04420", text)
        self.assertNotIn("¹", text)
        self.assertIn("\n3. **M-26-04424** – Más.", text)
        self.assertIn("Összesen 3 eltérés van.", text)
        self.assertIn("M-26-04420", note)
        self.assertEqual(rcl.found(text, contexts()), [])

    def test_a_multi_sentence_item_and_a_bold_paragraph_go_whole(self):
        answer = ("- **M-26-04420** – A bejelentés eltérést jelez. A jelentés a H-3 hűtőt, a LIMS "
                  "a KA-01 analizátort adja.\n- **M-26-04425** – Teljes hiány.\n\n"
                  "**M-26-04420** – a bejelentés H-3 hűtőt említ.\nA LIMS KA-01 analizátort "
                  "ír, ez eltérés.\n\n**M-26-04423** – x.")
        text, _ = rcl.fix(answer, contexts(), "Hungarian")
        self.assertEqual(text, "- **M-26-04425** – Teljes hiány.\n\n**M-26-04423** – x.")

    def test_an_incomplete_comparison_settles_nothing(self):
        partial = contexts(note="(12 further rows of this sheet were not indexed)")
        self.assertEqual(rcl.found(real_answer(), partial), [])
        self.assertEqual(rcl.found(real_answer(), []), [])

    def test_a_sentence_and_the_note_in_another_language(self):
        answer = ("M-26-04420 contradicts the LIMS: the report ties it to the H-3 fridge, the "
                  "LIMS gives KA-01 [#1]. M-26-04425 is missing from the log [#2].")
        text, note = rcl.fix(answer, contexts(), "English")
        self.assertEqual(text, "M-26-04425 is missing from the log [#2].")
        self.assertIn("records both values for this record in separate entries: H-3, KA-01",
                      note)


if __name__ == "__main__":
    unittest.main()
