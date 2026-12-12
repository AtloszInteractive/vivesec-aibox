"""Tests of offer_lookup: a matrix's "no commitment" the offer's text names (39/1)."""
import unittest

import offer_lookup

COLUMNS = ["azonosito", "kovetelmeny", "vallalas", "forras", "statusz", "indoklas"]
LABELS = {"azonosito": "Azonosító", "kovetelmeny": "Követelmény", "vallalas": "Vállalás",
          "forras": "Forrás", "statusz": "Státusz", "indoklas": "Indoklás"}
REGISTER = [
    ("KOV-01", "6 db érintőképernyős sorszámkiadó kioszk"),
    ("KOV-02", "12 db váróterem-kijelző, legalább 43 hüvelyk"),
    ("KOV-03", "Integráció a kórházi információs rendszerrel (HIS) HL7 alapon, az ajánlati "
               "árban"),
    ("KOV-04", "Magyar és angol nyelvű betegfelület"),
    ("KOV-05", "Havi rendelkezésre állás legalább 99,5%"),
    ("KOV-06", "Helyszíni hibaelhárítás megkezdése munkanapokon 4 órán belül"),
    ("KOV-07", "Adatok tárolása kizárólag az EU területén"),
    ("KOV-08", "Akadálymentes betegfelület (WCAG 2.1 AA)"),
    ("KOV-09", "SMS-értesítés a beteg sorra kerülése előtt"),
    ("KOV-10", "Jótállás legalább 36 hónap"),
    ("KOV-11", "2 alkalom felhasználói képzés (adminisztrátor, recepció)"),
    ("KOV-12", "Valós idejű vezetői műszerfal (várakozási idők, terheltség)"),
]
# the statuses of the .56 run
STATUSES = {"KOV-01": ("Teljesül", "6 db kioszk", "muszaki_leiras.md 3.1"),
            "KOV-02": ("Eltérés", "10 db kijelző", "muszaki_leiras.md 3.2"),
            "KOV-03": ("Eltérés", "HL7 interfész, egyedi mezők külön", "kivetelek.md 1"),
            "KOV-05": ("Vállalás nélküli", "iparágvezető stabilitás", "muszaki_leiras.md 3.5")}
MISSING = ("Hiány", "nincs vállalás", "(nincs forrás)")

OFFER = """# Műszaki ajánlat – Betegirányítási és sorszámkezelő rendszer (BESZ-2026-07)

## 1. Bemutatkozás
Az InfoSzál Rendszerház Kft. 14 éve fejleszt ügyfélirányítási megoldásokat. Rendszereink piacvezető
megbízhatóságot nyújtanak, ügyfeleink rendkívül elégedettek a folyamatos, zavartalan működéssel.

## 3. Megoldás

**3.1. Kioszkok.** 6 db 21,5 hüvelykes érintőképernyős sorszámkiadó kioszk, hőpapíros nyomtatóval.

**3.2. Kijelzők.** 10 db 43 hüvelykes váróterem-kijelző, falikonzollal, a rendelők ajtajánál.

**3.3. Nyelvek.** A betegfelület magyar, angol és német nyelven érhető el, nyelvválasztó gombbal.

**3.4. Integráció.** A rendszer HL7 alapú interfésszel kapcsolódik a kórházi információs rendszerhez; a betegadatok
és az időpontok automatikusan átvehetők.

**3.5. Üzemeltetés.** Felhőalapú üzemeltetés, adatközpont: Frankfurt (EU). Modern, redundáns architektúra, amely
iparágvezető stabilitást biztosít.

**3.6. Támogatás.** Telefonos ügyfélszolgálat munkanapokon 8–17 óráig; helyszíni hibaelhárítás megkezdése a
bejelentéstől számított 8 órán belül.

**3.7. Értesítés.** SMS-értesítés a beteg sorra kerülése előtt, beállítható időzítéssel.

**3.8. Vezetői műszerfal.** Valós idejű kimutatás a várakozási időkről és a rendelők terheltségéről.

**3.9. Képzés.** 2 alkalom képzés: adminisztrátori és recepciós.

**3.10. Jótállás.** 24 hónap teljes körű jótállás az eszközökre és a szoftverre.
"""
RULES = """# Bírálati szabályok – BESZ-2026-07
3. **Marketingállítás:** általános, nem mérhető állítás (pl. „piacvezető”, „iparágvezető”) nem minősül
   vállalásnak; a követelmény ilyenkor vállalás nélkülinek tekintendő.
4. **Értékelés:** ár 60%, minőségi szempontok (KOV-09, KOV-10, KOV-12) 40% súllyal.
"""
REGISTER_CSV = "követelmény;típus;leírás;terület\n" + "\n".join(
    "%s;kötelező;%s;x" % item for item in REGISTER)
TEXTS = [("muszaki_leiras.md", OFFER), ("biralati_szabalyok.md", RULES),
         ("kovetelmenyjegyzek.csv", REGISTER_CSV)]


def matrix():
    rows = []
    for code, text in REGISTER:
        status, said, source = STATUSES.get(code, MISSING)
        rows.append([code, text, said, source, status, "%s: %s" % (status, said)])
    return rows


class OverlookedTest(unittest.TestCase):

    def test_missing_rows_the_offer_names_are_not_verified(self):
        rows = matrix()
        fixes, log = offer_lookup.overlooked(COLUMNS, LABELS, rows, [], TEXTS, "Hungarian")
        marked = {rows[fix["row"]][0]: fix for fix in fixes}
        self.assertEqual(sorted(marked), ["KOV-04", "KOV-06", "KOV-07", "KOV-09", "KOV-10",
                                          "KOV-11", "KOV-12"])
        fix = marked["KOV-09"]
        self.assertEqual((fix["reason"], fix["column"], fix["old"], fix["new"]),
                         ("overlooked", "statusz", "Hiány", "Nem igazolt"))
        self.assertEqual(fix["cells"][0]["column"], "indoklas")
        self.assertTrue(fix["cells"][0]["new"].startswith("Az ajánlat említi a tárgyát („"))
        self.assertIn("SMS-értesítés", fix["found"])
        self.assertIn("Jótállás", marked["KOV-10"]["found"])
        self.assertIn("2 alkalom képzés", marked["KOV-11"]["found"])
        self.assertEqual({entry["code"] for entry in log}, set(marked))
        self.assertTrue(all(entry["path"] == "muszaki_leiras.md" for entry in log))

    def test_a_subject_another_requirement_shares_does_not_mark_a_true_gap(self):
        # KOV-08's "betegfelület" is in 3.3 too, but it is KOV-04's as well: WCAG is not
        fixes, _ = offer_lookup.overlooked(COLUMNS, LABELS, matrix(), [], TEXTS)
        self.assertNotIn(7, [fix["row"] for fix in fixes])

    def test_lines_naming_a_code_and_the_requirement_itself_are_not_the_offer(self):
        rows = matrix()
        texts = [("biralati_szabalyok.md", RULES), ("kovetelmenyjegyzek.csv", REGISTER_CSV),
                 ("jegyzet.md", "Magyar és angol nyelvű betegfelület")]
        self.assertEqual(offer_lookup.overlooked(COLUMNS, LABELS, rows, [], texts), ([], []))

    def test_rows_already_fixed_and_other_statuses_are_left(self):
        rows = matrix()
        earlier = [{"row": 3, "column": "statusz", "old": "Hiány", "new": "Nem igazolt",
                    "reason": "requirement", "requirement": "KOV-04", "moved_from": None,
                    "cells": [], "found": ""}]
        fixes, _ = offer_lookup.overlooked(COLUMNS, LABELS, rows, earlier, TEXTS)
        self.assertEqual([fix["reason"] for fix in fixes if fix["row"] == 3], ["requirement"])
        self.assertNotIn(0, [fix["row"] for fix in fixes])
        self.assertNotIn(4, [fix["row"] for fix in fixes])

    def test_a_list_of_exceptions_weighs_its_words_against_the_register(self):
        # 42/3 (UC14 .59): the list holds KOV-03, KOV-05, KOV-08 only; "betegfelület" is
        # KOV-04's too (the register), "rendelők" of 3.2 is no "rendelkezésre"
        rows = [row for row in matrix() if row[0] in ("KOV-03", "KOV-05", "KOV-08")]
        rows[1][2:6] = list(MISSING) + ["Hiány: nincs vállalás"]
        register = [{"name": "kovetelmenyjegyzek", "headers": ["követelmény", "leírás"],
                     "rows": [list(item) for item in REGISTER]}]
        self.assertEqual(offer_lookup.overlooked(COLUMNS, LABELS, rows, [], TEXTS,
                                                 records=register), ([], []))
        fixes, _ = offer_lookup.overlooked(COLUMNS, LABELS, rows, [], TEXTS)
        self.assertEqual([rows[fix["row"]][0] for fix in fixes], ["KOV-08"])

    def test_a_matrix_holding_the_area_reads_the_registers_requirement(self):
        # 42/3 (UC14 .59 run p14_1): a matrix without the requirement's text, its area in its
        # place ("Üzemeltetés", "Felhasználói felület"): 3.5 and 3.3 named the area only
        areas = {"KOV-04": "Felhasználói felület", "KOV-05": "Üzemeltetés",
                 "KOV-08": "Felhasználói felület", "KOV-10": "Támogatás"}
        register = [{"name": "kovetelmenyjegyzek",
                     "headers": ["követelmény", "leírás", "terület"],
                     "rows": [[code, text, areas.get(code, "Eszközök")]
                              for code, text in REGISTER]}]
        columns = ["kovetelmeny", "terulet", "vallalas", "minosites", "indoklas"]
        rows = [["KOV-04", "Felhasználói felület", "magyar, angol és német", "teljesül",
                 "a kértet tartalmazza"],
                ["KOV-05", "Üzemeltetés", "iparágvezető stabilitás", "hiány",
                 "marketingállítás"],
                ["KOV-08", "Felhasználói felület", "nincs vállalás", "hiány",
                 "nincs WCAG nyilatkozat"],
                ["KOV-10", "Támogatás", "nincs vállalás", "hiány", "nincs vállalás"]]
        fixes, _ = offer_lookup.overlooked(columns, {}, rows, [], TEXTS, "Hungarian",
                                           records=register)
        marked = {rows[fix["row"]][0]: fix["found"] for fix in fixes}
        self.assertEqual(list(marked), ["KOV-10"])
        self.assertIn("3.10. Jótállás", marked["KOV-10"])

    def test_english_wording_and_not_a_matrix(self):
        rows = [["R-1", "Dashboard of waiting times", "none", "", "Missing", "Missing"],
                ["R-2", "Accessible patient interface", "none", "", "Missing", "Missing"],
                ["R-3", "Two training sessions", "2 sessions", "offer 3.9", "Met", "Met"]]
        columns = ["id", "requirement", "commitment", "source", "status", "reasoning"]
        texts = [("offer.md", "3.8 A real-time dashboard shows the waiting times.")]
        fixes, _ = offer_lookup.overlooked(columns, {}, rows, [], texts, "English")
        self.assertEqual([(fix["row"], fix["new"]) for fix in fixes], [(0, "Not verified")])
        self.assertTrue(fixes[0]["cells"][0]["new"].startswith("The offer names the subject"))
        plain = [["Budapest", 12], ["Szeged", 3]]
        self.assertEqual(offer_lookup.overlooked(["varos", "db"], {}, plain, [], texts),
                         ([], []))
        self.assertEqual(offer_lookup.overlooked(columns, {}, rows, [], []), ([], []))


if __name__ == "__main__":
    unittest.main()
