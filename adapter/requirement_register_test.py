import unittest

import compliance_guard
import requirement_register as register
from tablestore import TableStore

# UC14's requirements register (KOV-01..KOV-12), as the source table holds it
HEADERS = ["követelmény", "típus", "leírás", "terület"]
ROWS = [
    ["KOV-01", "kötelező", "6 db érintőképernyős sorszámkiadó kioszk", "Eszközök"],
    ["KOV-02", "kötelező", "12 db váróterem-kijelző, legalább 43 hüvelyk", "Eszközök"],
    ["KOV-03", "kötelező", "Integráció a kórházi információs rendszerrel (HIS) HL7 alapon, "
                           "az ajánlati árban", "Integráció"],
    ["KOV-04", "kötelező", "Magyar és angol nyelvű betegfelület", "Felhasználói felület"],
    ["KOV-05", "kötelező", "Havi rendelkezésre állás legalább 99,5%", "Üzemeltetés"],
    ["KOV-06", "kötelező", "Helyszíni hibaelhárítás megkezdése munkanapokon 4 órán belül",
     "Támogatás"],
    ["KOV-07", "kötelező", "Adatok tárolása kizárólag az EU területén", "Adatvédelem"],
    ["KOV-08", "kötelező", "Akadálymentes betegfelület (WCAG 2.1 AA)",
     "Felhasználói felület"],
    ["KOV-09", "értékelt", "SMS-értesítés a beteg sorra kerülése előtt", "Funkció"],
    ["KOV-10", "értékelt", "Jótállás legalább 36 hónap", "Támogatás"],
    ["KOV-11", "kötelező", "2 alkalom felhasználói képzés (adminisztrátor, recepció)",
     "Képzés"],
    ["KOV-12", "értékelt", "Valós idejű vezetői műszerfal (várakozási idők, terheltség)",
     "Funkció"],
]
PRICES = {"name": "arlap", "headers": ["tétel", "megnevezés", "érték"],
          "rows": [["T-01", "Sorszámkiadó kioszk", 7110000],
                   ["T-02", "Váróterem-kijelző, 43 hüvelykes", 3120000],
                   ["Összesen", "Mindösszesen", 20980000]]}
REGISTERS = [PRICES, {"name": "kovetelmenyek", "headers": HEADERS, "rows": ROWS}]
COLUMNS = ["kod", "kovetelmeny", "vallalas", "allapot", "indoklas"]
LABELS = {"kod": "Kód", "kovetelmeny": "Követelmény", "vallalas": "Ajánlati vállalás",
          "allapot": "Állapot", "indoklas": "Indoklás"}


def text(code):
    return next(row[2] for row in ROWS if row[0] == code)


class RestoreTest(unittest.TestCase):
    """UC14 .54: the model wrote requirements the register does not hold (KOV-01 "legalább
    24 hüvelyk", KOV-05 "100 km"): the cells come back verbatim from the register."""

    def matrix(self):
        return [
            ["KOV-01", "Legalább 24 hüvelykes kioszk", "6 db kioszk, 21,5 hüvelykes",
             "Eltérés", "Eltérés: a követelmény legalább 24 hüvelyk"],
            ["KOV-04", "Magyar és angol nyelvű felület", "Magyar, angol és német felület",
             "Teljesül", "Teljesül: magyar és angol felület vállalva"],
            ["KOV-05", "Helyszíni szolgáltatás 100 km-es körzetben", "50 km-es körzet",
             "Eltérés", "Eltérés: 100 km helyett 50 km"],
            ["KOV-07", text("KOV-07"), "Frankfurt (EU) adatközpont", "Teljesül",
             "Teljesül: az adatok az EU-ban maradnak"],
        ]

    def test_requirements_come_back_verbatim_and_rewritten_rows_are_suspect(self):
        rows = self.matrix()
        changes, log = register.restore(COLUMNS, LABELS, rows, REGISTERS)
        self.assertEqual(changes, {(0, "kovetelmeny"): text("KOV-01"),
                                   (1, "kovetelmeny"): text("KOV-04"),
                                   (2, "kovetelmeny"): text("KOV-05")})
        # KOV-01 named a figure its row does not give, KOV-05 another subject; KOV-04
        # said its own requirement in other words
        self.assertEqual([(entry["code"], entry["suspect"]) for entry in log],
                         [("KOV-01", True), ("KOV-04", False), ("KOV-05", True)])

    def test_suspect_rows_lose_their_verdict(self):
        rows = self.matrix()
        changes, log = register.restore(COLUMNS, LABELS, rows, REGISTERS)
        for (number, column), value in changes.items():
            rows[number][COLUMNS.index(column)] = value
        fixes = register.marked(COLUMNS, LABELS, rows, [], log, "Hungarian")
        self.assertEqual([(fix["row"], fix["reason"], fix["new"]) for fix in fixes],
                         [(0, "requirement", "Nem igazolt"), (2, "requirement", "Nem igazolt")])
        self.assertIn("Helyszíni szolgáltatás 100 km-es körzetben", fixes[1]["cells"][0]["new"])
        self.assertEqual(fixes[1]["cells"][0]["column"], "indoklas")
        # a row the guard corrected already keeps the guard's correction
        kept = {"row": 2, "reason": "invented"}
        self.assertEqual([fix["reason"] for fix in register.marked(
            COLUMNS, LABELS, rows, [kept], log, "Hungarian")], ["requirement", "invented"])

    def test_a_code_leading_the_requirement_cell_keeps_its_prefix(self):
        columns = ["kovetelmeny", "vallalas", "allapot"]
        rows = [["KOV-02 – 12 kijelző", "10 db 43 hüvelykes kijelző", "Eltérés"],
                ["KOV-10: Jótállás 24 hónap", "24 hónap jótállás", "Teljesül"]]
        changes, _ = register.restore(columns, {}, rows, REGISTERS)
        self.assertEqual(changes, {(0, "kovetelmeny"): "KOV-02 – " + text("KOV-02"),
                                   (1, "kovetelmeny"): "KOV-10: " + text("KOV-10")})

    def test_nothing_changes_without_one_register_of_the_codes(self):
        rows = self.matrix()
        # the codes stand in no register
        self.assertEqual(register.restore(COLUMNS, LABELS, rows, [PRICES]), ({}, []))
        # two registers hold them: which one the matrix follows is not known
        twice = REGISTERS + [{"name": "masolat", "headers": HEADERS, "rows": ROWS}]
        self.assertEqual(register.restore(COLUMNS, LABELS, rows, twice), ({}, []))
        # the requirement column resembles none of the register's columns (translated)
        english = [[row[0], "Requirement %d" % number] + row[2:]
                   for number, row in enumerate(rows)]
        self.assertEqual(register.restore(COLUMNS, LABELS, english, REGISTERS), ({}, []))
        # most of the matrix's codes are not the register's
        other = [["X-%02d" % number] + row[1:] for number, row in enumerate(rows)]
        other[0][0] = "KOV-01"
        self.assertEqual(register.restore(COLUMNS, LABELS, other, REGISTERS), ({}, []))
        # the register's text stands verbatim in a column the guard did not take for the
        # requirement (a measured matrix, x50): its roles are not the matrix's
        columns = ["kod", "leiras", "allapot", "indoklas", "kerdes"]
        misread = [[code, text(code), "Eltérés", "Az ajánlat eltér: " + code,
                    "Hiánypótlás: kérjük az ajánlattevő felvilágosítását a(z) %s pontról, "
                    "mert az ajánlat eltér" % code] for code in ("KOV-02", "KOV-03", "KOV-06")]
        self.assertEqual(register.restore(columns, {}, misread, REGISTERS), ({}, []))

    def test_shown_lists_a_small_register_whole(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("kovetelmenyek", HEADERS, ROWS, source={"file": "kov.csv"})
        store.load("arlap", PRICES["headers"], PRICES["rows"], source={"file": "ar.csv"})
        store.load("naplo", ["datum", "szoveg"], [["2026-01-%02d" % day, "bejegyzés"]
                                                  for day in range(1, 20)],
                   source={"file": "naplo.csv"})
        self.assertEqual(register.shown(store, "kovetelmenyek"), 12)
        self.assertIsNone(register.shown(store, "arlap"))      # its total row has no code
        self.assertIsNone(register.shown(store, "naplo"))
        self.assertIn("KOV-12", store.schema_text(["kovetelmenyek"], sample_rows=12))


class UnstatedTest(unittest.TestCase):
    """A condition the reasoning states as the requirement that its row does not name."""

    def test_an_invented_condition_is_found(self):
        self.assertEqual(register.unstated(
            "Hiány: a követelmény hazai szerverhelyszín, az ajánlat Frankfurt", text("KOV-08")),
            ["hazai szerverhelyszín"])
        self.assertEqual(register.unstated(
            "Eltérés. Az elvárás: helyszíni szolgáltatás 100 km-es körzetben", text("KOV-05")),
            ["helyszíni szolgáltatás 100 km-es körzetben"])

    def test_the_requirement_s_own_words_raise_nothing(self):
        for reasoning, code in (
                ("Teljesül: a követelmény magyar és angol felület, az ajánlat magyar, angol, "
                 "német", "KOV-04"),
                ("Eltérés: a követelmény szerint 4 órán belül, az ajánlat 8 óra", "KOV-06"),
                ("Eltérés: a követelmény 36 hónap garancia, az ajánlat 24 hónap", "KOV-10"),
                ("Teljesül, a követelménynek megfelel", "KOV-12"),
                ("A követelmény teljesül", "KOV-12"),
                ("A követelmény nem teljesül: nincs vállalás", "KOV-08"),
                ("Deviation: the requirement asks for 36 months of warranty", "KOV-10"),
                ("Teljesül: az ajánlat műszerfalat vállal", "KOV-12"),
                # the requirement's value, not a condition (a measured matrix, x52b)
                ("A vállalás nem teljesíti a követelmény értékét (4 órán); ellenőrizendő",
                 "KOV-06")):
            self.assertEqual(register.unstated(reasoning, text(code)), [], reasoning)


class ForeignTest(unittest.TestCase):
    """A reasoning about another row's requirement (UC14 .54: the kiosk on KOV-04)."""

    def found(self, reasonings):
        rows = [[code, text(code), reasoning] for code, reasoning in reasonings]
        terms = [{"asked": compliance_guard._subjects(row[1])} for row in rows]
        index = {"kod": 0, "kovetelmeny": 1, "indoklas": 2}
        return register.foreign(rows, index, ["indoklas"], terms, ["kod"])

    def test_another_row_s_subject_or_code_is_found(self):
        self.assertEqual(self.found([
            ("KOV-01", "Teljesül: 6 db kioszk vállalva"),
            ("KOV-04", "Teljesül: 6 db kioszk vállalva"),
            ("KOV-07", "Teljesül: 24 hónap jótállás"),
            ("KOV-10", "Eltérés: 24 hónap jótállás"),
            ("KOV-09", "Teljesül: SMS-értesítés vállalva"),
            ("KOV-12", "Lásd KOV-09: értesítés vállalva")]), {1: "indoklas", 2: "indoklas",
                                                             5: "indoklas"})

    def test_own_subjects_and_plain_verdicts_raise_nothing(self):
        self.assertEqual(self.found([
            ("KOV-01", "Teljesül: 6 db kioszk vállalva"),
            ("KOV-04", "Teljesül: magyar, angol és német felület"),
            ("KOV-07", "Teljesül: Frankfurt (EU) adatközpont"),
            ("KOV-03", "Eltérés: az egyedi illesztés külön díjas"),
            # "kerül" (is billed) is not KOV-09's "kerülése" (a measured matrix, x52b)
            ("KOV-03", "Az egyedi adatmezők illesztése a ráfordítás szerint kerül "
                       "számlázásra"),
            ("KOV-12", "Teljesül"),
            ("KOV-10", "Eltérés: 24 hónap jótállás")]), {})


if __name__ == "__main__":
    unittest.main()
