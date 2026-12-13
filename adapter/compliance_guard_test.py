import unittest

import compliance_guard as guard

COLUMNS = ["azonosito", "kovetelmeny", "vallalas", "megfeleles"]
LABELS = {"azonosito": "Azonosító", "kovetelmeny": "Követelmény",
          "vallalas": "Ajánlati vállalás", "megfeleles": "Megfelelés"}


def rows(*items):
    return [list(item) for item in items]


class ReviewTest(unittest.TestCase):
    def fixes(self, data, columns=COLUMNS, labels=LABELS, lang="Hungarian"):
        return {fix["row"]: (fix["reason"], fix["new"])
                for fix in guard.review(columns, labels, data, lang)}

    def test_slipped_pairing_is_not_met(self):
        # the commitments slipped by one row, as the CASE literals of the .47 run did
        data = rows(
            ("R-1", "Felhasználói licenc legalább 40 darab", "50 felhasználói licenc", "teljesül"),
            ("R-2", "Magyar nyelvű kezelőfelület", "Hibaelhárítás nyolc órán belül, hétköznap",
             "teljesül"),
            ("R-3", "Helyszíni képzés két napban", "Távoli képzés három alkalommal", "eltérés"),
            ("R-4", "Jótállás 36 hónap", "Felhasználói oktatás videóanyaggal", "teljesül"))
        self.assertEqual(self.fixes(data), {1: ("off_subject", "nem igazolt"),
                                            3: ("off_subject", "nem igazolt")})

    def test_no_commitment_is_not_met(self):
        data = rows(("R-1", "Mobil alkalmazás", "", "Teljesül"),
                    ("R-2", "Adatmentés naponta", "Nincs vállalás", "Teljesül"),
                    ("R-3", "Hibajegy-kezelés", "–", "Teljesül"),
                    ("R-4", "Naplózás", "Teljes naplózás", "Teljesül"),
                    ("R-5", "Jelentések", None, "Hiány"))
        self.assertEqual(self.fixes(data), {0: ("no_commitment", "Hiány"),
                                            1: ("no_commitment", "Hiány"),
                                            2: ("no_commitment", "Hiány")})

    def test_missing_wording_in_the_tables_language(self):
        data = rows(("R-1", "Mobile app", "", "Met"), ("R-2", "Backups", "Daily backups", "Met"))
        self.assertEqual(self.fixes(data, lang="Hungarian"),
                         {0: ("no_commitment", "No commitment")})

    def test_marketing_claim_is_not_met(self):
        columns = COLUMNS + ["tipus"]
        labels = dict(LABELS, tipus="Állítás típusa")
        data = rows(("R-1", "Egyszeri bejelentkezés", "Piacvezető bejelentkezési élmény",
                     "teljesül", "marketingállítás"),
                    ("R-2", "Egyszeri bejelentkezés", "SAML 2.0 alapú bejelentkezés",
                     "teljesül", "konkrét vállalás"))
        self.assertEqual(self.fixes(data, columns, labels), {0: ("marketing", "nem igazolt")})

    def test_matching_pairs_and_references_stay(self):
        data = rows(
            ("R-1", "Adatok EU-n belüli tárolása", "Frankfurti adatközpont", "Teljesül"),
            ("R-2", "Mobilalkalmazás", "iOS és Android alkalmazás", "Teljesül"),
            ("R-3", "Rendelkezésre állás 99,5%", "3.2 pont", "Teljesül"),
            ("R-4", "ISO 27001 tanúsítvány", "Tanúsítás: ISO 27001", "Részben teljesül"))
        self.assertEqual(self.fixes(data), {})

    def test_bare_figure_is_checked_by_the_reasoning(self):
        columns = COLUMNS + ["indoklas"]
        labels = dict(LABELS, indoklas="Indoklás")
        data = rows(("R-1", "Magyar nyelvű felület", "4",
                     "Teljesül", "Kritikus hiba javítása négy órán belül"),
                    ("R-2", "Hibajavítás négy órán belül", "4",
                     "Teljesül", "Kritikus hiba javítása négy órán belül"))
        self.assertEqual(self.fixes(data, columns, labels), {0: ("off_subject", "Nem igazolt")})

    def test_reasoning_and_reference_only_matrix(self):
        # the .48 run: no commitment column, only a reasoning and a section reference
        columns = ["azonosito", "kovetelmeny", "statusz", "indoklas", "hivatkozas",
                   "marketing"]
        labels = {"azonosito": "Azonosító", "kovetelmeny": "Követelmény",
                  "statusz": "Státusz", "indoklas": "Indoklás",
                  "hivatkozas": "Ajánlati hivatkozás", "marketing": "Marketing?"}
        data = rows(
            ("K-05", "Egyszeri bejelentkezés (SSO)", "Teljesül",
             "Kritikus hiba javítása négy órán belül", "1.7", "nem"),
            ("K-06", "Hibajavítás négy órán belül", "Teljesül",
             "Kritikus hiba javítása négy órán belül", "1.7", "nem"),
            ("K-07", "Adattárolás az EU-ban", "Teljesül",
             "Piacvezető adattárolás", "1.2", "igen"))
        self.assertEqual(self.fixes(data, columns, labels),
                         {0: ("off_subject", "Nem igazolt"), 2: ("marketing", "Nem igazolt")})

    def test_other_tables_are_left_alone(self):
        # no commitment column: a plain status list, not a compliance matrix
        self.assertEqual(self.fixes(rows(("R-1", "Mobil", "x", "Teljesül")),
                                    ["azonosito", "kovetelmeny", "megjegyzes", "statusz"], {}), {})
        # no "met" value in the status column
        self.assertEqual(self.fixes(rows(("R-1", "Mobil", "", "Hiány"))), {})
        # no requirement column
        self.assertEqual(self.fixes(rows(("Licenc", "", "Teljesül")),
                                    ["termek", "vallalas", "statusz"], {}), {})


class SlippedKovMatrixTest(unittest.TestCase):
    """X26 on the .49: the technical description's points were laid next to the
    requirements in order, under headers the guard did not know, and stayed "met"."""

    COLUMNS = ["kov", "kovetelmeny", "muszaki_leiras_pontja", "megallapitas", "megjegyzes"]
    LABELS = {"kov": "KOV", "kovetelmeny": "Követelmény",
              "muszaki_leiras_pontja": "Műszaki leírás pontja",
              "megallapitas": "Megállapítás", "megjegyzes": "Megjegyzés"}
    ROWS = (
        ("KOV-01", "Legalább 40 felhasználói licenc", "3.1 50 felhasználói licenc", "Teljesül", ""),
        ("KOV-02", "Adattárolás az Európai Unión belül", "3.2 Adattárolás az Egyesült Államokban",
         "Eltérés", ""),
        ("KOV-03", "Magyar nyelvű kezelőfelület", "3.3 Magyar nyelvű kezelőfelület", "Teljesül", ""),
        ("KOV-04", "Helyszíni képzés 2 napban", "3.4 Helyszíni képzés 2 nap", "Teljesül", ""),
        ("KOV-05", "Rendelkezésre állás legalább 99,5% havi szinten", "3.5 SMS-értesítés",
         "Teljesül", ""),
        ("KOV-06", "Hibaelhárítás 4 órán belül", "3.6 Havi vezetői kimutatás", "Teljesül", ""),
        ("KOV-07", "SMS-értesítés kritikus hibáról", "3.7 Hibaelhárítás 8 órán belül",
         "Teljesül", ""),
        ("KOV-08", "WCAG 2.1 AA akadálymentesség", "3.8 Ügyfélszolgálat munkanapokon",
         "Teljesül", ""),
        ("KOV-09", "Mesterséges intelligencia alapú elemzés", "Piacvezető, intelligens megoldás",
         "Hiány", "marketingállítás"),
        ("KOV-10", "Automatikus skálázás", "A legmodernebb felhőtechnológia", "Hiány",
         "marketingállítás"),
        ("KOV-11", "Havi vezetői kimutatás", "3.9 Webes műszerfal", "Teljesül", ""),
        ("KOV-12", "Webes műszerfal", "3.10 Jótállás 24 hónap", "Teljesül", ""),
        ("Árlap", "Éves díj legfeljebb 350 000 Ft", "380 000 Ft", "Eltérés", ""))

    def test_commitments_go_back_to_their_requirement_or_leave_the_row(self):
        fixes = {self.ROWS[fix["row"]][0]: fix
                 for fix in guard.review(self.COLUMNS, self.LABELS, rows(*self.ROWS), "Hungarian")}
        self.assertEqual({key: (fix["reason"], fix["new"]) for key, fix in fixes.items()},
                         {"KOV-05": ("off_subject", "Nem igazolt"),
                          "KOV-06": ("moved_deviation", "Eltérés"),
                          "KOV-07": ("moved_met", "Teljesül"),
                          "KOV-08": ("off_subject", "Nem igazolt"),
                          "KOV-11": ("moved_met", "Teljesül"),
                          "KOV-12": ("moved_met", "Teljesül")})
        commitment = {key: [cell["new"] for cell in fix["cells"]
                            if cell["column"] == "muszaki_leiras_pontja"][0]
                      for key, fix in fixes.items()}
        # 4 hours asked, 8 offered: a deviation; nothing in the offer backs 99.5% or WCAG
        self.assertEqual(commitment["KOV-06"], "3.7 Hibaelhárítás 8 órán belül")
        self.assertEqual(commitment["KOV-07"], "3.5 SMS-értesítés")
        self.assertEqual(commitment["KOV-11"], "3.6 Havi vezetői kimutatás")
        self.assertEqual(commitment["KOV-12"], "3.9 Webes műszerfal")
        for key in ("KOV-05", "KOV-08"):
            self.assertNotIn(self.ROWS[int(key[-1]) - 1][2], commitment[key])
            self.assertIn("ellenőrizendő", commitment[key])
        self.assertEqual(fixes["KOV-06"]["moved_from"], 6)

    def test_a_moved_commitment_without_the_asked_figure_is_not_met(self):
        # "2 nap" asked, the moved commitment names hours only: nothing backs the days
        data = rows(("KOV-04", "Helyszíni oktatás 2 napban", "Jótállás 24 hónap", "Teljesül", ""),
                    ("KOV-12", "Jótállás 24 hónap", "Távoktatás 3 × 4 óra", "Teljesül", ""))
        self.assertEqual([(fix["reason"], fix["new"]) for fix in
                          guard.review(self.COLUMNS, self.LABELS, data, "Hungarian")],
                         [("moved", "Nem igazolt"), ("moved_met", "Teljesül")])

    def test_a_matching_commitment_stays_met(self):
        data = rows(
            ("KOV-05", "Rendelkezésre állás legalább 99,5%", "Havi 99,9% uptime", "Teljesül", ""),
            ("KOV-06", "Hibaelhárítás 4 órán belül", "Hibajavítás 2 órán belül", "Teljesül", ""),
            ("KOV-07", "SMS-értesítés", "SMS", "Teljesül", ""),
            ("KOV-08", "WCAG 2.1 AA", "Akadálymentes felület", "Teljesül", ""))
        self.assertEqual(guard.review(self.COLUMNS, self.LABELS, data, "Hungarian"), [])

    def test_a_weaker_figure_is_a_deviation(self):
        data = rows(("KOV-05", "Rendelkezésre állás legalább 99,5%", "Rendelkezésre állás 99%",
                     "Teljesül", ""))
        self.assertEqual([(fix["reason"], fix["new"]) for fix in
                          guard.review(self.COLUMNS, self.LABELS, data, "Hungarian")],
                         [("deviation", "Eltérés")])


class QuestionnaireTest(unittest.TestCase):
    """A tender's questionnaire (UC20): the question is the requirement, the answer or
    evidence the commitment, "igazolható" the "met"."""
    COLUMNS = ["azon", "kerdes", "valasz", "igazolhato"]
    LABELS = {"azon": "Azonosító", "kerdes": "Kérdés", "valasz": "Válasz",
              "igazolhato": "Igazolható?"}
    REGISTER = {"headers": ["tan_azon", "szabvany_vagy_tipus", "hataly", "ervenyes_ig",
                            "statusz"],
                "rows": [["TAN-ISO-01", "ISO 9001 minőségirányítás", "teljes vállalat",
                          "2027-05-31", "érvényes"],
                         ["TAN-MID-03", "MID B+D modul", "DFM-400, DN50-DN300", "2027-03-31",
                          "érvényes"],
                         ["TAN-ATX-07", "Robbanásbiztos kivitel, 2-es zóna", "DFM-400 Ex",
                          "2026-08-31", "megújítás folyamatban"]]}

    def fixes(self, columns, labels, data, records=None):
        return {fix["row"]: (fix["reason"], fix["new"])
                for fix in guard.review(columns, labels, data, "Hungarian", records=records)}

    def test_slipped_answers_are_judged_by_their_content(self):
        data = rows(
            ("K03", "Mérési pontosság ±0,3%", "Pontosság ±0,5%", "eltérés azonosítva"),
            ("K05", "MID megfelelőség a teljes DN100-DN400 mérettartományban",
             "MID tanúsítvány: DN50-DN300", "igazolható"),
            ("K07", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz",
             "Akkumulátor élettartama 12 év", "igazolható"),
            ("K08", "Akkumulátor élettartama legalább 10 év", "Szállítás 100 db-ig 6 hét",
             "igazolható"),
            ("K09", "Szállítási határidő 100 db-ig legfeljebb 8 hét", "", "nem igazolható"),
            ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
             "Oktatás 1 alkalom, 4 óra", "igazolható"),
            ("K13", "Nettó egységár mérettartományonként (HUF)",
             "Hibaelhárítás 48 órán belül, munkanapokon", "igazolható"))
        self.assertEqual(self.fixes(self.COLUMNS, self.LABELS, data), {
            1: ("range", "eltérés azonosítva"),
            2: ("off_subject", "nem igazolható"),
            3: ("moved_met", "igazolható"),
            4: ("moved_met", "igazolható"),
            5: ("moved_deviation", "eltérés azonosítva"),
            6: ("off_subject", "nem igazolható")})

    def test_the_register_decides_status_and_range(self):
        columns = ["azon", "kerdes", "forras", "allapot", "indoklas"]
        labels = {"azon": "KerdesAzon", "kerdes": "Kérdés", "forras": "Forrás",
                  "allapot": "Igazolható", "indoklas": "Indoklás"}
        data = rows(
            ("K01", "ISO 9001 tanúsított minőségirányítási rendszer", "TAN-ISO-01",
             "igazolható", ""),
            ("K05", "MID megfelelőség a teljes DN100-DN400 mérettartományban",
             "termékleírás", "igazolható", ""),
            ("K07", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz", "TAN-ATX-07",
             "igazolható", ""),
            ("K07b", "Robbanásbiztos kivitel 2-es zónába", "termékleírás", "igazolható", ""))
        fixes = guard.review(columns, labels, data, "Hungarian", records=[self.REGISTER])
        self.assertEqual({fix["row"]: (fix["reason"], fix["new"]) for fix in fixes},
                         {1: ("range", "eltérés"), 2: ("status", "eltérés"),
                          3: ("status", "eltérés")})
        notes = {fix["row"]: fix["cells"][0]["new"] for fix in fixes}
        self.assertIn("DN100-DN400", notes[1])
        self.assertIn("DN50-DN300", notes[1])
        self.assertIn("megújítás folyamatban", notes[2])
        # without the registers, nothing in the table itself tells
        self.assertEqual(self.fixes(columns, labels, data), {})

    def test_a_shifted_matrix_gives_each_commitment_its_own_row(self):
        # the tester's .50 run: the warranty and the data centre slid to other rows
        data = rows(
            ("KOV-01", "6 db érintőképernyős sorszámkiadó kioszk", "24 hónap jótállás",
             "Teljesül"),
            ("KOV-05", "Havi rendelkezésre állás legalább 99,5%", "Frankfurti adatközpont",
             "Teljesül"),
            ("KOV-07", "Adatok EU-n belüli tárolása", "", "Nem igazolt"),
            ("KOV-10", "Jótállás legalább 36 hónap", "", "Nem igazolt"))
        self.assertEqual({fix["row"]: (fix["reason"], fix["new"])
                          for fix in guard.review(COLUMNS, LABELS, data, "Hungarian")},
                         {0: ("off_subject", "Nem igazolt"),
                          1: ("off_subject", "Nem igazolt"),
                          2: ("moved_met", "Teljesül"),
                          3: ("moved_deviation", "Eltérés")})


class RowConsistencyTest(unittest.TestCase):
    """33/2: the tester's .51 runs. UC14 (the model's columns: Kovelmény, típus, leírás,
    terület, Vállalás, Forrás, Állapot, Indoklás): KOV-05 "met" without a source, KOV-12
    "met" beside "no commitment"; UC20: "igen" in the answer column of a row that is not
    verifiable."""
    UC14 = ["Kovelmény", "típus", "leírás", "terület", "Vállalás", "Forrás", "Állapot",
            "Indoklás"]
    UC20 = ["KerdesAzon", "kategoria", "kerdes", "kotelezo", "Valasz", "ForrasHivo",
            "Felelos", "AllasAllapot"]

    def review(self, columns, data):
        return {fix["row"]: fix for fix in guard.review(columns, {}, data, "Hungarian")}

    def test_met_rows_need_a_source_a_figure_and_no_denial(self):
        data = rows(
            ("KOV-01", "kötelező", "6 db érintőképernyős sorszámkiadó kioszk", "Eszközök",
             "6 db 21,5 hüvelykes érintőképernyős sorszámkiadó kioszk",
             "Műszaki ajánlat 3.1. pont", "teljesül", "6 db kioszk, egyezik"),
            ("KOV-05", "kötelező", "Havi rendelkezésre állás legalább 99,5%", "Üzemeltetés",
             "Magas rendelkezésre állású, iparágvezető stabilitású rendszer", "",
             "teljesül", "A rendszer stabil"),
            ("KOV-05b", "kötelező", "Havi rendelkezésre állás legalább 99,5%", "Üzemeltetés",
             "Magas rendelkezésre állású, iparágvezető stabilitású rendszer",
             "Műszaki ajánlat 2. pont", "teljesül", "A rendszer stabil"),
            ("KOV-10", "értékelt", "Jótállás legalább 36 hónap", "Támogatás",
             "3 év teljes körű jótállás", "Műszaki ajánlat 3.9. pont", "teljesül",
             "3 év = 36 hónap"),
            ("KOV-12", "értékelt", "Valós idejű vezetői műszerfal (várakozási idők)",
             "Funkció", "Vezetői műszerfal valós idejű várakozási adatokkal",
             "Műszaki ajánlat 3.8. pont", "teljesül",
             "Az ajánlatban nincs vállalás a műszerfalra"),
            ("KOV-08", "kötelező", "Akadálymentes betegfelület (WCAG 2.1 AA)",
             "Felhasználói felület", "nincs vállalás", "", "hiány", "Nincs vállalás"))
        fixes = self.review(self.UC14, data)
        self.assertEqual({row: (fix["reason"], fix["new"]) for row, fix in fixes.items()},
                         {1: ("no_source", "nem igazolt"), 2: ("uncovered", "nem igazolt"),
                          4: ("conflict", "nem igazolt")})
        notes = {row: fix["cells"][0] for row, fix in fixes.items()}
        self.assertEqual(notes[1]["column"], "Indoklás")
        self.assertIn("nincs forrás", notes[1]["new"])
        self.assertIn("99,5%", notes[2]["new"])
        self.assertIn("ellentmondásos", notes[4]["new"])

    def test_a_commitment_column_under_the_models_own_header(self):
        # UC14, .51 after the clarifying answers: "Allaszas" for "Vállalás"; the guard did
        # not see a matrix, the slipped commitments stayed "teljesül"
        columns = ["KovetelmenyKod", "típus", "leírás", "terület", "Allaszas", "Forras",
                   "Allapot"]
        data = rows(
            ("KOV-05", "kötelező", "Havi rendelkezésre állás legalább 99,5%", "Üzemeltetés",
             "SMS-értesítés a beteg sorra kerülése előtt, beállítható időzítéssel",
             "Műszaki ajánlat 3.7.", "teljesül"),
            ("KOV-06", "kötelező", "Helyszíni hibaelhárítás megkezdése munkanapokon 4 órán "
             "belül", "Támogatás", "Valós idejű vezetői műszerfal a várakozási időkről és "
             "terheltségről", "Műszaki ajánlat 3.8.", "teljesül"),
            ("KOV-08", "kötelező", "Akadálymentes betegfelület (WCAG 2.1 AA)",
             "Felhasználói felület", "Telefonos ügyfélszolgálat munkanapokon 8–17 óráig; "
             "helyszíni hibaelhárítás 8 órán belül, 50 km-es körzetre korlátozva",
             "Műszaki ajánlat 3.6.; Kivételek 2. pont", "eltérés"),
            ("KOV-09", "értékelt", "SMS-értesítés a beteg sorra kerülése előtt", "Funkció",
             "SMS-értesítés a beteg sorra kerülése előtt, beállítható időzítéssel",
             "Műszaki ajánlat 3.7.", "teljesül"),
            ("KOV-10", "értékelt", "Jótállás legalább 36 hónap", "Támogatás",
             "2 alkalom képzés: adminisztrátori és recepciós", "Műszaki ajánlat 3.9.",
             "teljesül"),
            ("KOV-11", "kötelező", "2 alkalom felhasználói képzés (adminisztrátor, recepció)",
             "Képzés", "24 hónap teljes körű jótállás az eszközökre és a szoftverre",
             "Műszaki ajánlat 3.10.", "teljesül"),
            ("KOV-12", "értékelt", "Valós idejű vezetői műszerfal (várakozási idők, "
             "terheltség)", "Funkció", "nincs vállalás", "—", "hiány"))
        fixes = self.review(columns, data)
        self.assertEqual({data[row][0]: (fix["reason"], fix["new"])
                          for row, fix in fixes.items()},
                         {"KOV-05": ("off_subject", "nem igazolt"),
                          "KOV-06": ("moved_deviation", "eltérés"),
                          "KOV-08": ("moved_away", "nem igazolt"),
                          "KOV-10": ("moved_deviation", "eltérés"),
                          "KOV-11": ("moved_met", "teljesül"),
                          "KOV-12": ("moved_met", "teljesül")})
        # the SMS commitment stays on the SMS row: sharing "beteg" moves it nowhere else
        self.assertEqual(fixes[6]["cells"][0]["new"],
                         "Valós idejű vezetői műszerfal a várakozási időkről és terheltségről")

    def test_a_moved_commitment_leaves_its_row(self):
        # UC14 .51, run c: the 8-hour support commitment stood, "eltérés", on the WCAG
        # row; moved to the support row, it must not stay on the WCAG row as well
        columns = ["kovetelmeny_kod", "leiras", "vallalas", "forras", "minosites",
                   "indoklas"]
        support = ("Helyszíni hibaelhárítás megkezdése a bejelentéstől számított 8 órán "
                   "belül; csak a 50 km-es körzeten belüli telephelyekre vonatkozik")
        data = rows(
            ("KOV-01", "6 db érintőképernyős sorszámkiadó kioszk",
             "6 db érintőképernyős sorszámkiadó kioszk", "Műszaki ajánlat 3.1.", "teljesül",
             "Egyezik"),
            ("KOV-06", "Helyszíni hibaelhárítás megkezdése munkanapokon 4 órán belül",
             "Nincs vállalás", "", "hiány", ""),
            ("KOV-08", "Akadálymentes betegfelület (WCAG 2.1 AA)", support,
             "Műszaki ajánlat 3.6. + Kivételek 2. pont", "eltérés",
             "A kivétel szerint csak az 50 km-es körzetre vonatkozik"))
        fixes = self.review(columns, data)
        self.assertEqual({row: (fix["reason"], fix["new"]) for row, fix in fixes.items()},
                         {1: ("moved_deviation", "eltérés"), 2: ("moved_away", "nem igazolt")})
        cells = {cell["column"]: cell["new"] for cell in fixes[2]["cells"]}
        self.assertEqual(cells["forras"], "")
        self.assertNotIn(support, cells.values())

    def test_the_requirement_is_the_description_not_its_area(self):
        # UC14 .51, run b: "terület" stands before "leírás"; the area ("Eszközök") taken
        # for the requirement left every true commitment "off subject"
        columns = ["kovetelmeny", "tipus", "terulet", "leiras", "allitas", "forras",
                   "allapot", "indoklas"]
        data = rows(
            ("KOV-01", "kötelező", "Eszközök", "6 db érintőképernyős sorszámkiadó kioszk",
             "6 db 21,5 hüvelykes érintőképernyős sorszámkiadó kioszk",
             "Műszaki leírás 3.1. pont", "teljesül", "Egyezik"),
            ("KOV-04", "kötelező", "Felhasználói felület", "Magyar és angol nyelvű "
             "betegfelület", "A betegfelület magyar, angol és német nyelven érhető el",
             "Műszaki leírás 3.3. pont", "teljesül", "Egyezik"),
            ("KOV-05", "kötelező", "Üzemeltetés", "Havi rendelkezésre állás legalább 99,5%",
             "SMS-értesítés a beteg sorra kerülése előtt, beállítható időzítéssel",
             "Műszaki leírás 3.7. pont", "teljesül", "Egyezik"),
            ("KOV-07", "kötelező", "Adatvédelem", "Adatok tárolása kizárólag az EU területén",
             "Telefonos ügyfélszolgálat munkanapokon 8–17 óráig", "Műszaki leírás 3.6. pont",
             "teljesül", "Egyezik"),
            ("KOV-09", "értékelt", "Funkció", "SMS-értesítés a beteg sorra kerülése előtt",
             "Felhőalapú üzemeltetés, adatközpont: Frankfurt (EU)",
             "Műszaki leírás 3.5. pont", "teljesül", "Egyezik"))
        fixes = self.review(columns, data)
        self.assertEqual({data[row][0]: (fix["reason"], fix["moved_from"])
                          for row, fix in fixes.items()},
                         {"KOV-05": ("off_subject", None), "KOV-07": ("moved_met", 4),
                          "KOV-09": ("moved_met", 2)})

    def test_a_verdict_inside_the_commitment(self):
        # UC20, .51: no status column, the commitment opens with its verdict and slipped
        # from K04 on; "Igen" stood beside an answer of another question
        columns = ["Kerdésazon", "kategoria", "kerdes", "kotelezo", "elvart_igazolas",
                   "Vállalás", "Forrás", "Felelős"]
        data = rows(
            ("K01", "Minőségirányítás", "Rendelkezik-e az ajánlattevő ISO 9001 "
             "tanúsítvánnyal?", "igen", "tanúsítvány másolat", "Igen, ISO 9001:2015 "
             "tanúsítvánnyal rendelkezünk (TAN-ISO-01, érvényes 2028-04-30-ig)",
             "Tanúsítvány-nyilvántartás", "Szilágyi Noémi"),
            ("K03", "Műszaki", "Mérési pontosság legalább ±0,3% a névleges tartományban",
             "igen", "termékleírás", "ELTÉRÉS: a DFM-400 tényleges pontossága ±0,5%",
             "Termékleírás (TL-DFM400 v3.2)", "Hajdú Bálint"),
            ("K06", "Műszaki", "Elem-élettartam legalább 10 év", "igen", "termékleírás",
             "Igen, IP68 védelem (laborvizsgálat: TAN-IP-02)",
             "Termékleírás (TL-DFM400 v3.2)", "Hajdú Bálint"),
            ("K07", "Megfelelőség", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz",
             "igen", "érvényes tanúsítvány",
             "Igen, 12 év elem-élettartam 15 perces adatküldésnél",
             "Termékleírás (TL-DFM400 v3.2)", "Hajdú Bálint"),
            ("K11", "Kereskedelmi", "85 db szállítása 8 héten belül", "igen", "nyilatkozat",
             "Igen, 24 hónap jótállás (standard vállalás AS-05)", "Ajánlati sablon (AS-05)",
             "Pásztor Gergely"),
            ("K12", "Szerviz", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
             "igen", "SLA", "Igen, 100 db-ig 6 hét szállítási határidő (standard vállalás "
             "AS-05)", "Ajánlati sablon (AS-05)", "Pásztor Gergely"),
            ("K13", "Kereskedelmi", "Nettó egységár mérettartományonként (HUF)", "igen",
             "jóváhagyott árkalkuláció", "Igen, bejelentéstől 48 órán belüli hibaelhárítás "
             "munkanapokon (SLA)", "Ajánlati sablon (AS-05)", "Kardos Tibor"))
        fixes = self.review(columns, data)
        self.assertTrue(all(fix["column"] == "Vállalás" for fix in fixes.values()))
        self.assertEqual({data[row][0]: fix["new"] for row, fix in fixes.items()}, {
            "K06": "Igen, 12 év elem-élettartam 15 perces adatküldésnél",
            "K07": "Nem igazolt: Nincs a követelményhez tartalmilag illő vállalás; "
                   "ellenőrizendő",
            "K11": "Igen, 100 db-ig 6 hét szállítási határidő (standard vállalás AS-05)",
            "K12": "Eltérés: bejelentéstől 48 órán belüli hibaelhárítás munkanapokon (SLA)",
            "K13": "Nem igazolt: Nincs a követelményhez tartalmilag illő vállalás; "
                   "ellenőrizendő"})
        # K07: nothing on explosion protection here, the battery moved off it: no "Igen"
        self.assertEqual(fixes[4]["reason"], "moved_met")   # 85 pieces in 8 weeks

    def test_the_answer_follows_the_verdict(self):
        data = rows(
            ("K01", "Minőségirányítás", "Rendelkezik-e ISO 9001 tanúsítvánnyal?", "igen",
             "igen, TAN-ISO-01 szerint", "TAN-ISO-01", "Szilágyi Noémi", "igazolható"),
            ("K05", "Megfelelőség", "MID megfelelőség a teljes DN100-DN400 mérettartományban",
             "igen", "igen", "TAN-MID-03", "Hajdú Bálint", "nem igazolható"),
            ("K12", "Szerviz", "Hibaelhárítás a bejelentéstől számított 24 órán belül", "igen",
             "igen, teljesítve", "nincs forrás", "Pásztor Gergely", "igazolható"),
            ("K13", "Kereskedelmi", "Nettó egységár mérettartományonként (HUF)", "igen",
             "nem, árkalkuláció szükséges", "nincs forrás", "Pásztor Gergely",
             "nem igazolható"),
            ("K03", "Műszaki", "Mérési pontosság legalább ±0,3%", "igen", "igen",
             "TL-DFM400 v3.2", "Hajdú Bálint", "eltérés azonosítva"))
        fixes = self.review(self.UC20, data)
        self.assertEqual(sorted(fixes), [1, 2, 4])
        self.assertEqual((fixes[1]["reason"], fixes[1]["new"]), ("answer", "nem igazolható"))
        self.assertEqual(fixes[1]["cells"], [{"column": "Valasz", "old": "igen",
                                              "new": "nem igazolható; ellenőrizendő"}])
        # K12: no source behind its "met": the status falls, the answer with it
        self.assertEqual((fixes[2]["reason"], fixes[2]["new"]),
                         ("no_source", "nem igazolható"))
        self.assertIn({"column": "Valasz", "old": "igen, teljesítve",
                       "new": "nem igazolható; ellenőrizendő"}, fixes[2]["cells"])
        self.assertEqual(fixes[4]["cells"][0]["new"], "eltérés azonosítva; ellenőrizendő")
        # the questionnaire's own "kötelező" column is the input's, not an answer
        self.assertFalse(any(cell["column"] == "kotelezo"
                             for fix in fixes.values() for cell in fix["cells"]))


class MetKeptTest(unittest.TestCase):
    """51/3 (AI22, UC20 K04): the step's review let a met IP68 fall. "IP68" was no subject
    word (the digits cut it to "IP"), so "IP68, belső akkreditált laborvizsgálat, érvényes"
    shared nothing with "IP68 védettség": off_subject, "nem igazolható", and K04 on the
    list of deviations. And a responsible person's column was read as the commitment."""
    COLUMNS = ["Kerdesazon", "Kategoriak", "kerdes", "kotelezo", "Elvartigazolas",
               "Tenylegesertek", "Ertekeles", "Forras"]

    def review(self, data):
        return {data[fix["row"]][0]: fix for fix in guard.review(self.COLUMNS, {}, data,
                                                                 "Hungarian")}

    def test_a_designation_names_its_subject(self):
        data = rows(
            ("K01", "Minőségirányítás", "Rendelkezik-e az ajánlattevő ISO 9001 "
             "tanúsítvánnyal?", "igen", "tanúsítvány másolat",
             "ISO 9001:2015, érvényes 2028-04-30-ig", "teljesít", "TAN-ISO-01"),
            ("K04", "Műszaki", "IP68 védettség", "igen", "vizsgálati jegyzőkönyv",
             "IP68, belső akkreditált laborvizsgálat, érvényes", "teljesít", "TAN-IP-02"),
            ("K08", "Műszaki", "EN54 szerinti kivitel", "igen", "termékleírás",
             "EN54-es kivitel", "teljesít", "TL-DFM400"))
        self.assertEqual(self.review(data), {})

    def test_another_designation_is_another_subject(self):
        # a figure in a designation matches only itself: IP65 does not keep IP68, and
        # a one-letter code ("K04") names no subject
        data = rows(
            ("K04", "Műszaki", "IP68 védettség", "igen", "vizsgálati jegyzőkönyv",
             "IP65, laborvizsgálat", "teljesít", "TAN-IP-02"),
            ("K05", "Műszaki", "IP68 védettség", "igen", "vizsgálati jegyzőkönyv",
             "K05 laborvizsgálat", "teljesít", "TAN-IP-02"))
        fixes = self.review(data)
        self.assertEqual({code: fix["reason"] for code, fix in fixes.items()},
                         {"K04": "off_subject", "K05": "off_subject"})
        self.assertFalse(guard._same("ip68", "ip65"))
        self.assertFalse(guard._same("en5412", "en5413"))

    def test_the_owner_of_a_row_is_no_commitment(self):
        # after run 3: the status in "Vállalás", the source cells beside it, and a
        # "Felelős (nem igazolható állítás)" column empty on the met rows: every met row
        # fell to "nincs vállalás" (no_commitment)
        columns = ["kerdes_azon", "kategoria", "kerdes", "kotelezo", "vallalas",
                   "forrasdokumentum", "forrasreszlet", "allasertek",
                   "felelos_nem_igazolhato_allitas"]
        labels = dict(zip(columns, ["kerdes_azon", "kategoria", "kerdes", "kotelezo",
                                    "Vállalás", "Forrásdokumentum", "Forrásrészlet",
                                    "Álláserték", "Felelős (nem igazolható állítás)"]))
        data = rows(
            ("K04", "Műszaki", "IP68 védettség", "igen", "teljesül",
             "uc20_tanusitvany_nyilvantartas", "TAN-IP-02, IP68 vizsgálati jegyzőkönyv, "
             "érvényes", "IP68, érvényes", ""),
            ("K09", "Kereskedelmi", "Jótállás legalább 24 hónap", "igen", "teljesül",
             "UC20__ajanlati_sablon_AS-05.md", "AS-05 standard vállalás: Jótállás 24 hónap",
             "24 hónap", ""),
            ("K03", "Műszaki", "Mérési pontosság legalább ±0,3% a névleges tartományban",
             "igen", "nem teljesül", "UC20__termekleiras_DFM-400_v3.2.md",
             "TL-DFM400: Pontosság = ±0,5%", "±0,5%", "Hajdú Bálint műszaki vezető"))
        self.assertNotIn("felelos_nem_igazolhato_allitas",
                         guard.row_roles(columns, labels, data)["commitment"])
        self.assertEqual(guard.review(columns, labels, data, "Hungarian"), [])


class DeviationListTest(unittest.TestCase):
    """34/2: the .52 runs. UC20: a deviation list against the house's standard values
    ("Standard érték", "Eltérés": "nincs eltérés") said "no deviation" for a 48-hour SLA
    asked within 24 hours and beside slipped standard values; UC14: a matrix whose
    reasoning is its only evidence slipped by a row."""

    KERDESSOR = {"headers": ["kerdes_azon", "kategoria", "kerdes", "kotelezo",
                             "elvart_igazolas"],
                 "rows": [["K01", "Minőségirányítás", "Rendelkezik-e az ajánlattevő ISO 9001 "
                           "tanúsítvánnyal?", "igen", "tanúsítvány másolat"],
                          ["K05", "Megfelelőség", "MID megfelelőség a teljes DN100-DN400 "
                           "mérettartományban", "igen", "tanúsítvány"],
                          ["K12", "Szerviz", "Hibaelhárítás a bejelentéstől számított 24 "
                           "órán belül", "igen", "SLA"]]}
    TANUSITVANY = {"headers": ["tan_azon", "szabvany_vagy_tipus", "hataly", "tanusito",
                               "ervenyes_ig", "statusz"],
                   "rows": [["TAN-ISO-01", "ISO 9001:2015", "Áramlásmérők tervezése, "
                             "gyártása és szervize", "Kontrollpont Tanúsító Kft.",
                             "2028-04-30", "érvényes"],
                            ["TAN-MID-03", "MID B+D modul", "DFM-400, DN50-DN300",
                             "Metrológiai Megfelelőségi Testület", "2029-01-31", "érvényes"],
                            ["TAN-ATX-07", "Robbanásbiztos kivitel, 2-es zóna", "DFM-400-Ex",
                             "Exvédelmi Vizsgáló Intézet", "2026-08-31",
                             "megújítás folyamatban"]]}

    def test_no_deviation_is_checked_against_the_standard_value(self):
        columns = ["kerdes_azon", "kategoria", "kerdes", "elvart_ertek", "standard_ertek",
                   "elteres", "elteres_jovahagyoja"]
        labels = {"kerdes_azon": "Kérdés", "kategoria": "Kategória", "kerdes": "Kérdés",
                  "elvart_ertek": "Elvárt érték", "standard_ertek": "Standard érték",
                  "elteres": "Eltérés", "elteres_jovahagyoja": "Eltérés jóváhagyója"}
        data = rows(
            ("K01", "Minőségirányítás", "Rendelkezik-e az ajánlattevő ISO 9001 "
             "tanúsítvánnyal?", "ISO 9001", "ISO 9001:2015 (TAN-ISO-01)", "nincs eltérés",
             "-"),
            ("K03", "Műszaki", "Mérési pontosság legalább ±0,3% a névleges tartományban",
             "±0,3%", "±0,5%", "eltérés", "műszaki vezető"),
            ("K05", "Megfelelőség", "MID megfelelőség a teljes DN100-DN400 "
             "mérettartományban", "DN100-DN400", "MID B+D modul (TAN-MID-03)",
             "nincs eltérés", "-"),
            ("K06", "Műszaki", "Elem-élettartam legalább 10 év", "10 év", "", "nincs eltérés",
             "-"),
            ("K07", "Megfelelőség", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz",
             "2-es zóna", "ISO 9001:2015", "nincs eltérés", "-"),
            ("K09", "Kereskedelmi", "Jótállás legalább 24 hónap", "24 hónap", "24 hónap",
             "nincs eltérés", "-"),
            ("K11", "Kereskedelmi", "85 db szállítása 8 héten belül", "8 hét", "24 hónap",
             "nincs eltérés", "-"),
            ("K12", "Szerviz", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
             "24 óra", "bejelentéstől 48 órán belül, munkanapokon", "nincs eltérés", "-"),
            ("K13", "Kereskedelmi", "Nettó egységár mérettartományonként (HUF)", "-",
             "100 db-ig 6 hét", "nincs eltérés", "-"))
        fixes = {data[fix["row"]][0]: (fix["reason"], fix["new"])
                 for fix in guard.review(columns, labels, data, "Hungarian",
                                         records=[self.KERDESSOR, self.TANUSITVANY])}
        self.assertEqual(fixes, {
            "K05": ("range", "eltérés"),            # the certificate holds DN50-DN300
            "K06": ("no_commitment", "nincs vállalás"),
            "K07": ("status", "eltérés"),     # 38/2: the Ex certificate is under renewal
            "K11": ("off_subject", "nem igazolt"),   # the warranty's 24 months
            "K12": ("deviation", "eltérés"),         # 48 hours against 24
            "K13": ("off_subject", "nem igazolt")})  # a delivery time for a price

    def test_the_requirements_own_row_backs_no_range(self):
        # the questionnaire is a source table too: its K05 row holds the asked range
        columns = ["Kerdésazon", "kerdes", "Vállalás", "Forrás"]
        data = rows(("K05", "MID megfelelőség a teljes DN100-DN400 mérettartományban",
                     "Igen, MID B+D modul tanúsítvánnyal (TAN-MID-03)",
                     "uc20_tanusitvany_nyilvantartas"),
                    ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
                     "Igen, bejelentéstől 24 órán belül", "AS-05"))
        fixes = guard.review(columns, {}, data, "Hungarian",
                             records=[self.KERDESSOR, self.TANUSITVANY])
        self.assertEqual([(fix["row"], fix["reason"]) for fix in fixes], [(0, "range")])
        self.assertTrue(fixes[0]["new"].startswith("Eltérés"))

    def test_a_reasoning_matrix_is_paired_by_its_content(self):
        # UC14 .52: no commitment column; the reasoning slipped by a row from KOV-05 on and
        # the support row also held the warranty
        columns = ["Kovelmeny", "tipus", "terulet", "leiras", "Allapot", "Indoklas"]
        data = rows(
            ("KOV-04", "kötelező", "Felhasználói felület", "Magyar és angol nyelvű "
             "betegfelület", "teljesül", "Az ajánlat 3 nyelvet (magyar, angol, német) "
             "nyelvválasztó gombbal kínál (3.3. pont) – a követelménynek megfelel."),
            ("KOV-05", "kötelező", "Üzemeltetés", "Havi rendelkezésre állás legalább 99,5%",
             "teljesül", "Az ajánlat Frankfurt (EU) adatközpontot jelöl meg (3.5. pont) – "
             "a követelménynek megfelel."),
            ("KOV-06", "kötelező", "Támogatás", "Helyszíni hibaelhárítás megkezdése "
             "munkanapokon 4 órán belül", "teljesül", "Az ajánlat 8 órán belüli helyszíni "
             "hibaelhárítást és 24 hónap teljes körű jótállást vállal (3.6., 3.10. pont) – "
             "a követelménynek megfelel."),
            ("KOV-07", "kötelező", "Adatvédelem", "Adatok tárolása kizárólag az EU "
             "területén", "teljesül", "Az ajánlat SMS-értesítést kínál beállítható "
             "időzítéssel (3.7. pont) – a követelménynek megfelel."),
            ("KOV-08", "kötelező", "Felhasználói felület", "Akadálymentes betegfelület "
             "(WCAG 2.1 AA)", "teljesül", "Az ajánlat valós idejű vezetői műszerfalat kínál "
             "(3.8. pont) – a követelménynek megfelel."),
            ("KOV-09", "értékelt", "Funkció", "SMS-értesítés a beteg sorra kerülése előtt",
             "hiány", "Minőségi szempont (KOV-09): az ajánlat nem tartalmaz konkrét, "
             "mérhető vállalást ehhez a követelményhez. Hiány."),
            ("KOV-10", "értékelt", "Támogatás", "Jótállás legalább 36 hónap", "hiány",
             "Minőségi szempont (KOV-10): az ajánlat nem tartalmaz konkrét, mérhető "
             "vállalást ehhez a követelményhez. Hiány."),
            ("KOV-12", "értékelt", "Funkció", "Valós idejű vezetői műszerfal (várakozási "
             "idők, terheltség)", "hiány", "Minőségi szempont (KOV-12): az ajánlat nem "
             "tartalmaz konkrét, mérhető vállalást ehhez a követelményhez. Hiány."))
        fixes = {data[fix["row"]][0]: fix
                 for fix in guard.review(columns, {}, data, "Hungarian")}
        self.assertEqual({code: (fix["reason"], fix["new"]) for code, fix in fixes.items()}, {
            "KOV-05": ("off_subject", "nem igazolt"),
            "KOV-06": ("deviation", "eltérés"),
            "KOV-07": ("moved_met", "teljesül"),     # Frankfurt (EU)
            "KOV-08": ("off_subject", "nem igazolt"),
            "KOV-09": ("moved_met", "teljesül"),
            "KOV-10": ("shared_deviation", "eltérés"),
            "KOV-12": ("moved_met", "teljesül")})
        # the reasoning follows the status: no "no commitment" beside "eltérés"
        note = fixes["KOV-10"]["cells"][0]
        self.assertEqual(note["column"], "Indoklas")
        self.assertIn("24 hónap", note["new"])
        self.assertIn("Frankfurt", fixes["KOV-07"]["cells"][0]["new"])

    def test_a_verdict_leaves_with_its_commitment(self):
        # UC14 .52 (34/2 live run): the commitments slipped by rows; KOV-07's "eltérés"
        # judged the 8-hour support beside it, KOV-10's reasoning said "megfelel"
        columns = ["forras_sor", "kovetelmeny_kod", "kovetelmeny_leiras", "vallalas",
                   "minosites", "indoklas"]
        data = rows(
            (7, "KOV-06", "Helyszíni hibaelhárítás megkezdése munkanapokon 4 órán belül",
             "Műszaki leírás 3.8: valós idejű kimutatás a várakozási időkről és a rendelők "
             "terheltségéről", "teljesül", "Valós idejű vezetői műszerfal vállalva – a "
             "követelménynek megfelel"),
            (8, "KOV-07", "Adatok tárolása kizárólag az EU területén", "Műszaki leírás 3.6: "
             "helyszíni hibaelhárítás megkezdése a bejelentéstől számított 8 órán belül; "
             "Kivételek 2. pont: 50 km-es körzetre szűkítve", "eltérés", "A 8 órás helyszíni "
             "reakcióidő 50 km-es körzetre van szűkítve – kedvezőtlenebb"),
            (11, "KOV-10", "Jótállás legalább 36 hónap", "Műszaki leírás 3.10: 24 hónap "
             "teljes körű jótállás az eszközökre és a szoftverre", "teljesül", "24 hónap "
             "teljes körű jótállás vállalva eszközökre és szoftverre – a követelménynek "
             "megfelel"),
            (12, "KOV-11", "2 alkalom felhasználói képzés (adminisztrátor, recepció)",
             "Műszaki leírás 3.5: felhőalapú üzemeltetés, adatközpont Frankfurt (EU); "
             "GDPR-adatkezelési vállalás nem található", "hiány", "Az ajánlat csak "
             "Frankfurti EU adatközpontot említ – hiány"),
            (13, "KOV-12", "Valós idejű vezetői műszerfal (várakozási idők, terheltség)",
             "Műszaki leírás 3.5: \"iparágvezető stabilitást biztosít\" – marketingállítás",
             "hiány", "Kizárólag marketingállítás – hiány"))
        fixes = {data[fix["row"]][1]: fix
                 for fix in guard.review(columns, {}, data, "Hungarian")}
        self.assertEqual((fixes["KOV-07"]["reason"], fixes["KOV-07"]["new"]),
                         ("moved_met", "teljesül"))
        self.assertEqual((fixes["KOV-10"]["reason"], fixes["KOV-10"]["new"]),
                         ("deviation", "eltérés"))
        note = {cell["column"]: cell["new"] for cell in fixes["KOV-10"]["cells"]}
        self.assertIn("36 hónap", note["indoklas"])
        self.assertNotIn("megfelel", note["indoklas"])

    def test_one_word_headers_and_a_bare_standard_value(self):
        # UC20 .52 (34/2 live run): "StandardErtek" beside "ElvartErtek", the reasoning
        # names the figure the bare standard value means
        columns = ["kerdesazon", "kerdes", "elvartertek", "standardertek",
                   "elteresertekelese", "indoklas"]
        labels = {"kerdesazon": "KerdesAzon", "kerdes": "kerdes",
                  "elvartertek": "ElvartErtek", "standardertek": "StandardErtek",
                  "elteresertekelese": "ElteresErtekelese", "indoklas": "Indoklas"}
        data = rows(
            ("K01", "Rendelkezik-e az ajánlattevő ISO 9001 tanúsítvánnyal?",
             "Rendelkezik-e az ajánlattevő ISO 9001 tanúsítvánnyal?", "ISO 9001:2015",
             "nincs eltérés", "ISO 9001:2015 tanúsítvány érvényes a nyilvántartásban"),
            ("K02", "Ultrahangos (tranzitidő) mérési elv",
             "Ultrahangos (tranzitidő) mérési elv", None, "nincs eltérés", "Nincs eltérés"),
            ("K03", "Mérési pontosság legalább ±0,3% a névleges tartományban",
             "Mérési pontosság legalább ±0,3% a névleges tartományban", "0.005",
             "eltérés - nem teljesíthető", "A kérdőív ±0,3%-ot kér, a termékleírás "
             "±0,5%-ot ad"),
            ("K07", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz",
             "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz", "ISO 9001:2015",
             "nincs eltérés", "Tanúsítványi nyilvántartás szerint érvényes megfelelőség "
             "áll rendelkezésre"),
            ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
             "Hibaelhárítás a bejelentéstől számított 24 órán belül", "48", "nincs eltérés",
             "SLA vállalás a sablonban: 48 óra munkanapokon"))
        fixes = {data[fix["row"]][0]: fix
                 for fix in guard.review(columns, labels, data, "Hungarian")}
        self.assertEqual({code: (fix["reason"], fix["new"]) for code, fix in fixes.items()}, {
            "K02": ("no_commitment", "nincs vállalás"),
            "K07": ("off_subject", "nem igazolt"),
            "K12": ("deviation", "eltérés")})
        self.assertEqual([cell["new"] for cell in fixes["K02"]["cells"]],
                         [guard.TEXT["hu"]["no_match"]])


class Reasoning53Test(unittest.TestCase):
    """36/2 (UC14, UC20 .53): reasonings with a threshold the requirement does not state,
    against their status, a quote slipped to other rows, a count requirement judged met."""

    COLUMNS = ["kod", "leiras", "vallalas", "allapot", "indoklas"]
    LABELS = {"kod": "Követelmény", "leiras": "Leírás", "vallalas": "Vállalás",
              "allapot": "Állapot", "indoklas": "Indoklás"}
    ITEMS = (("KOV-01", "6 db érintőképernyős sorszámkiadó kioszk",
              "6 db 21,5 hüvelykes érintőképernyős sorszámkiadó kioszk"),
             ("KOV-02", "12 db váróterem-kijelző, legalább 43 hüvelyk",
              "10 db 43 hüvelykes váróterem-kijelző"),
             ("KOV-05", "Havi rendelkezésre állás legalább 99,5%",
              "Redundáns architektúra, iparágvezető stabilitás"),
             ("KOV-09", "SMS-értesítés a beteg sorra kerülése előtt",
              "SMS-értesítés, beállítható időzítéssel"),
             ("KOV-10", "Jótállás legalább 36 hónap", "24 hónap teljes körű jótállás"),
             ("KOV-11", "2 alkalom felhasználói képzés (adminisztrátor, recepció)",
              "2 alkalom képzés: adminisztrátori és recepciós"),
             ("KOV-12", "Valós idejű vezetői műszerfal (várakozási idők, terheltség)",
              "Valós idejű kimutatás a várakozási időkről"))

    def review(self, verdicts):
        data = [list(item) + list(verdicts[item[0]]) for item in self.ITEMS]
        return {data[fix["row"]][0]: fix
                for fix in guard.review(self.COLUMNS, self.LABELS, data, "Hungarian")}

    def test_a_threshold_the_requirement_does_not_state(self):
        # runs 1-2: every item a deviation, KOV-01 against an invented 24-inch screen
        verdicts = {code: ("eltérés", "Az ajánlat eltér") for code, _, _ in self.ITEMS}
        verdicts.update({
            "KOV-01": ("eltérés", "A követelmény legalább 24 hüvelykes kioszkot ír elő, az "
                       "ajánlat 21,5 hüvelykes"),
            "KOV-02": ("eltérés", "12 db helyett 10 db kijelző"),
            "KOV-10": ("eltérés", "36 hónap helyett 24 hónap"),
            "KOV-11": ("eltérés", "A követelmény 3 alkalom képzést ír elő, az ajánlat 2")})
        fixes = self.review(verdicts)
        self.assertEqual({code: (fix["reason"], fix["new"]) for code, fix in fixes.items()},
                         {"KOV-01": ("invented", "nem igazolt"),
                          "KOV-11": ("invented", "nem igazolt")})
        self.assertIn("24 hüvelyk", fixes["KOV-01"]["cells"][0]["new"])
        self.assertIn("3 alkalom", fixes["KOV-11"]["cells"][0]["new"])

    def test_reasonings_against_the_status_and_a_slipped_quote(self):
        # run 3: KOV-11 "teljesül" beside "Eltérés: ...", KOV-05's quote on 09, 10, 12
        quote = "Csak \u201epiacvezető megbízhatóság\u201d marketingállítás"
        fixes = self.review({
            "KOV-01": ("teljesül", "6 db kioszk vállalva"),
            "KOV-02": ("eltérés", "12 db helyett 10 db"),
            "KOV-05": ("vállalás nélküli", "Csak \u201eiparágvezető stabilitás\u201d"),
            "KOV-09": ("hiány", quote), "KOV-10": ("hiány", quote),
            "KOV-11": ("teljesül", "Eltérés: a képzés nem teljes körű"),
            "KOV-12": ("hiány", quote)})
        self.assertEqual({code: (fix["reason"], fix["new"]) for code, fix in fixes.items()},
                         {"KOV-09": ("slipped", "nem igazolt"),
                          "KOV-10": ("slipped", "nem igazolt"),
                          "KOV-11": ("verdict", "nem igazolt"),
                          "KOV-12": ("slipped", "nem igazolt")})

    def test_the_right_matrix_stays(self):
        self.assertEqual(self.review({
            "KOV-01": ("teljesül", "6 db kioszk vállalva"),
            "KOV-02": ("eltérés", "12 db helyett 10 db"),
            "KOV-05": ("vállalás nélküli", "Csak \u201eiparágvezető stabilitás\u201d"),
            "KOV-09": ("teljesül", "SMS-értesítés vállalva"),
            "KOV-10": ("eltérés", "Eltérés: 36 hónap helyett 24 hónap"),
            "KOV-11": ("teljesül", "Teljesül: 2 alkalom képzés vállalva"),
            "KOV-12": ("teljesül", "Valós idejű kimutatás vállalva")}), {})

    def test_a_condition_the_requirement_does_not_name_and_another_rows_reasoning(self):
        # 38/1 (UC14 .54): no figure, but a requirement of its own ("hazai
        # szerverhelyszín"), and the kiosk of KOV-01 on the training row
        fixes = self.review({
            "KOV-01": ("teljesül", "6 db kioszk vállalva"),
            "KOV-02": ("eltérés", "12 db helyett 10 db"),
            "KOV-05": ("vállalás nélküli", "Csak marketingállítás"),
            "KOV-09": ("teljesül", "Teljesül: a követelmény hazai SMS-szolgáltató, az "
                       "ajánlat SMS-értesítést vállal"),
            "KOV-10": ("eltérés", "Eltérés: 36 hónap helyett 24 hónap"),
            "KOV-11": ("teljesül", "Teljesül: 6 db érintőképernyős kioszk"),
            "KOV-12": ("teljesül", "Teljesül: a követelmény hazai szerverhelyszín")})
        self.assertEqual({code: (fix["reason"], fix["new"]) for code, fix in fixes.items()},
                         {"KOV-11": ("slipped", "nem igazolt"),
                          "KOV-12": ("invented", "nem igazolt")})
        self.assertIn("hazai szerverhelyszín", fixes["KOV-12"]["cells"][0]["new"])
        # a cell no role took may hold the requirement (a measured matrix, x50: the
        # roles took the question column for it): its words are not invented
        columns = ["kod", "leiras", "allapot", "indoklas", "kerdes"]
        data = [["KOV-03", "Integráció a kórházi információs rendszerrel (HIS) HL7 alapon, "
                           "az ajánlati árban", "eltérés",
                 "A követelmény az ajánlati árban kéri az integrációt; az egyedi illesztés "
                 "extra költség", "Hiánypótlás: felvilágosítás kérése, mert az ajánlat "
                 "eltér a kötelező követelménytől"]]
        self.assertEqual(guard.review(columns, {}, data, "Hungarian"), [])

    def test_a_count_of_a_registers_rows(self):
        # UC20 K10: 3 references of 2021-2026 with 50+ meters each; REF-07 is of 2020,
        # REF-10 has 45 meters, REF-12 may not be named (AS-05: "csak közölhető=igen")
        register = {"name": "referencialista",
                    "headers": ["ref_azon", "ugyfel", "ev", "mero_db", "kozolheto"],
                    "rows": [["REF-07", "Alföldi", "2020", "300", "igen"],
                             ["REF-09", "Mecsekvidéki", "2023", "120", "igen"],
                             ["REF-10", "Balatonparti", "2022", "45", "igen"],
                             ["REF-12", "Északi", "2024", "200", "nem (nem járult hozzá)"],
                             ["REF-14", "Rábamenti", "2025", "64", "igen"]]}
        texts = [("AS-05.md", "3. Referencia csak közölhető=igen jelöléssel nevezhető meg.")]
        columns = ["kod", "kerdes", "vallalas", "allapot", "indoklas"]
        data = rows(("K09", "Jótállás legalább 24 hónap", "36 hónap jótállás", "igazolható",
                     "36 hónap"),
                    ("K10", "3 db referencia az elmúlt 5 évből (2021-2026), egyenként "
                     "legalább 50 db mérő", "REF-07, REF-09, REF-10, REF-12, REF-14",
                     "igazolható", "Öt referencia áll rendelkezésre"))
        fixes = guard.review(columns, {column: column for column in columns}, data,
                             "Hungarian", records=[register], texts=texts)
        self.assertEqual([(fix["row"], fix["reason"], fix["new"]) for fix in fixes],
                         [(1, "count", "eltérés")])
        self.assertIn("REF-09, REF-14", fixes[0]["cells"][0]["new"])
        # without the rule line REF-12 counts, three rows meet it: no count shortfall
        self.assertNotIn("count", [fix["reason"] for fix in guard.review(
            columns, {column: column for column in columns}, data, "Hungarian",
            records=[register])])


class Deviation54Test(unittest.TestCase):
    """38/2 (UC20 .54): K07 (certificate under renewal), K10 (2 references of the 3 asked)
    and K13 (no approved price calculation, the only source a rule allows) came out "nem
    igazolt"; the tester's key holds them deviations."""

    KERDESSOR = {"name": "kerdessor_TVK_2026_118",
                 "headers": ["kerdes_azon", "kategoria", "kerdes", "kotelezo",
                             "elvart_igazolas"],
                 "rows": [["K04", "Műszaki", "IP68 védettség", "igen", "vizsgálati jegyzőkönyv"],
                          ["K07", "Megfelelőség", "Robbanásbiztos (2-es zóna) kivitel 10 db "
                           "átemelőhöz", "igen", "érvényes tanúsítvány"],
                          ["K09", "Kereskedelmi", "Jótállás legalább 24 hónap", "igen",
                           "nyilatkozat"],
                          ["K10", "Referencia", "3 db referencia az elmúlt 5 évből "
                           "(2021-2026), egyenként legalább 50 db mérő", "igen",
                           "közölhető referencia"],
                          ["K13", "Kereskedelmi", "Nettó egységár mérettartományonként (HUF)",
                           "igen", "jóváhagyott árkalkuláció"]]}
    TANUSITVANY = {"name": "tanusitvany_nyilvantartas",
                   "headers": ["tan_azon", "szabvany_vagy_tipus", "hataly", "tanusito",
                               "ervenyes_ig", "statusz"],
                   "rows": [["TAN-ISO-01", "ISO 9001:2015", "Áramlásmérők gyártása",
                             "Kontrollpont Tanúsító Kft.", "2028-04-30", "érvényes"],
                            ["TAN-ATX-07", "Robbanásbiztos kivitel, 2-es zóna", "DFM-400-Ex",
                             "Exvédelmi Vizsgáló Intézet", "2026-08-31",
                             "megújítás folyamatban"],
                            ["TAN-IP-02", "IP68 vizsgálati jegyzőkönyv", "DFM-400 ház",
                             "Belső akkreditált labor", "határozatlan", "érvényes"]]}
    REFERENCIA = {"name": "referencialista",
                  "headers": ["ref_azon", "ugyfel", "ev", "mero_db", "kozolheto"],
                  "rows": [["REF-07", "Alföldi", "2020", "300", "igen"],
                           ["REF-09", "Mecsekvidéki", "2023", "120", "igen"],
                           ["REF-10", "Balatonparti", "2022", "45", "igen"],
                           ["REF-12", "Északi", "2024", "200", "nem (nem járult hozzá)"],
                           ["REF-14", "Rábamenti", "2025", "64", "igen"]]}
    SABLON = ("/d/UC20__ajanlati_sablon_AS-05.md", "\n".join([
        "## Szabályok",
        "1. Ár kizárólag a kereskedelmi igazgató által jóváhagyott, aktuális ajánlati "
        "árkalkulációból adható meg.",
        "2. Tanúsítási hatályt csak a minőségügyi nyilvántartás szerint lehet vállalni; a "
        "marketinganyag nem igazolás.",
        "3. Referenciát csak 'közölhető = igen' jelöléssel lehet megnevezni."]))
    FILES = [SABLON, ("/d/UC20__referencialista.csv", ""),
             ("/d/UC20__tanusitvany_nyilvantartas.csv", ""),
             ("/d/UC20__kerdessor_TVK-2026-118.csv", "")]
    COLUMNS = ["kod", "kerdes", "valasz", "forras", "allapot", "indoklas"]
    LABELS = {"kod": "Kérdés azonosító", "kerdes": "Kérdés", "valasz": "Válaszvázlat",
              "forras": "Forrás", "allapot": "Igazolhatóság", "indoklas": "Indoklás"}

    def review(self, data, files=None):
        records = [self.KERDESSOR, self.TANUSITVANY, self.REFERENCIA]
        return {data[fix["row"]][0]: fix for fix in guard.review(
            self.COLUMNS, self.LABELS, data, "Hungarian", records=records,
            texts=self.FILES if files is None else files)}

    def matrix(self):
        return rows(
            ("K04", "IP68 védettség", "IP68 védettség (TAN-IP-02)", "TAN-IP-02",
             "igazolható", "A vizsgálati jegyzőkönyv igazolja"),
            ("K07", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz",
             "Ex változat elérhető", "termékleírás", "nem igazolt",
             "A tanúsítvány megújítás alatt van"),
            ("K09", "Jótállás legalább 24 hónap", "24 hónap jótállás", "AS-05",
             "igazolható", "A standard jótállás 24 hónap"),
            ("K10", "3 db referencia az elmúlt 5 évből (2021-2026), egyenként legalább "
             "50 db mérő", "REF-09, REF-14", "referencialista", "nem igazolt",
             "Csak két megfelelő referencia"),
            ("K13", "Nettó egységár mérettartományonként (HUF)", "", "", "nem igazolt",
             "Nincs árkalkuláció"))

    def test_the_sources_deviations_are_deviations(self):
        fixes = self.review(self.matrix())
        self.assertEqual({code: (fix["reason"], fix["new"]) for code, fix in fixes.items()},
                         {"K07": ("status", "eltérés"), "K10": ("count", "eltérés"),
                          "K13": ("unsourced", "eltérés")})
        notes = {code: fix["cells"][0]["new"] for code, fix in fixes.items()}
        self.assertIn("megújítás folyamatban", notes["K07"])
        self.assertIn("REF-09, REF-14", notes["K10"])
        self.assertIn("árkalkulációból", notes["K13"])

    def test_a_met_row_off_its_subject_shows_the_register(self):
        # the model's "met" with another requirement's commitment: its register decides
        data = self.matrix()
        data[1] = ["K07", "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz",
                   "Pontosság ±0,5%", "termékleírás", "igazolható", "A termékleírás szerint"]
        self.assertEqual((self.review(data)["K07"]["reason"], self.review(data)["K07"]["new"]),
                         ("status", "eltérés"))

    def test_a_price_calculation_among_the_files_leaves_it_open(self):
        files = self.FILES + [("/d/UC20__arkalkulacio_2026Q4.xlsx", "")]
        fixes = self.review(self.matrix(), files)
        self.assertNotIn("K13", fixes)
        self.assertEqual(sorted(fixes), ["K07", "K10"])

    def test_a_valid_record_and_a_deviation_stand(self):
        data = self.matrix()
        data[1][4] = "eltérés"
        data[3][4] = "Eltérés: 2 referencia"
        fixes = self.review(data)
        self.assertEqual(sorted(fixes), ["K13"])


class ExceptedTest(unittest.TestCase):
    """40/5 (UC14 .57, KOV-03): a requirement asked in the offer's price whose subject an
    exception of the offer bills apart is a deviation, not an unverified claim."""

    COLUMNS = ["kod", "leiras", "vallalas", "forras", "allapot", "indoklas"]
    LABELS = {"kod": "Követelmény", "leiras": "Leírás", "vallalas": "Vállalás",
              "forras": "Forrás", "allapot": "Állapot", "indoklas": "Indoklás"}
    EXCEPTIONS = ("/d/UC14__ajanlat_kivetelek_feltetelek.md", "\n".join([
        "# Kivételek és feltételek", "",
        "1. **HIS-integráció:** az ajánlati ár a HL7 interfész szabványos változatát "
        "tartalmazza. A kórházi információs",
        "   rendszer egyedi adatmezőihez szükséges illesztés külön megrendelés alapján, a "
        "tényleges ráfordítás szerint",
        "   kerül számlázásra.",
        "2. **Kijelzők:** további kijelzők egységáron rendelhetők az árlap szerint."]))

    def review(self, status, texts):
        data = rows(
            ("KOV-01", "6 db érintőképernyős sorszámkiadó kioszk",
             "6 db 21,5 hüvelykes érintőképernyős sorszámkiadó kioszk", "3.1.", "teljesül",
             "A vállalás teljesíti"),
            ("KOV-03", "Integráció a kórházi információs rendszerrel (HIS) HL7 alapon, az "
             "ajánlati árban", "HL7 alapú interfésszel kapcsolódik a kórházi információs "
             "rendszerhez", "3.4.", status, "A HL7 interfész az árlapon"))
        return {data[fix["row"]][0]: fix for fix in guard.review(
            self.COLUMNS, self.LABELS, data, "Hungarian", texts=texts)}

    def test_an_exception_billing_the_subject_apart_makes_it_a_deviation(self):
        for status in ("nem igazolt", "teljesül"):
            fixes = self.review(status, [self.EXCEPTIONS])
            self.assertEqual(sorted(fixes), ["KOV-03"], status)
            self.assertEqual((fixes["KOV-03"]["reason"], fixes["KOV-03"]["new"]),
                             ("excepted", "eltérés"))
            note = fixes["KOV-03"]["cells"][0]["new"]
            self.assertIn("külön megrendelés alapján", note)
            self.assertTrue(note.startswith("Az ajánlat egy kivétele szűkíti („HIS-"), note)

    def test_without_such_an_exception_it_stands(self):
        plain = (self.EXCEPTIONS[0], self.EXCEPTIONS[1].replace(
            "külön megrendelés alapján, a", "az ajánlati árban, a").replace(
            "kerül számlázásra", "kerül átadásra"))
        self.assertEqual(self.review("nem igazolt", [plain]), {})


class ReshapedTest(unittest.TestCase):
    """39/2 (UC20 .56): a correction of the matrix that lost its status column (and
    shifted its rows) or the rows of its codes may not replace it."""

    COLUMNS = ["Azonosító", "Követelmény", "Ajánlati vállalás", "Megfelelés"]
    ROWS = [["K04", "IP68 védettség", "IP68 védettség", "teljesül"],
            ["K05", "MID tanúsítvány DN100-DN400", "MID B+D DN50-DN300", "eltérés"],
            ["K07", "Robbanásbiztos kivitel", "Ex tanúsítvány megújítás alatt", "eltérés"]]

    def table(self, columns=None, rows=None):
        return {"columns": columns or self.COLUMNS, "labels": {},
                "rows": [list(row) for row in (rows or self.ROWS)]}

    def test_a_matrix_without_its_status_column_is_refused(self):
        shifted = [["K04", "IP68 védettség", "DN50-DN400 mérettartomány"],
                   ["K05", "MID tanúsítvány DN100-DN400", "IP68 védettség"],
                   ["K07", "Robbanásbiztos kivitel", "MID B+D"]]
        self.assertIn("lost its status column",
                      guard.reshaped(self.table(), self.table(self.COLUMNS[:3], shifted)))

    def test_a_matrix_without_the_rows_of_its_codes_is_refused(self):
        self.assertIn("lost the rows of K07",
                      guard.reshaped(self.table(), self.table(rows=self.ROWS[:2])))

    def test_a_matrix_without_a_column_is_refused(self):
        columns = ["Azonosító", "Követelmény", "Ajánlati vállalás", "Forrás", "Megfelelés"]
        rows = [row[:3] + ["termekleiras.pdf"] + row[3:] for row in self.ROWS]
        self.assertIn("lost 1 of its 5 columns",
                      guard.reshaped(self.table(columns, rows), self.table()))

    def test_a_kept_matrix_and_a_table_that_is_no_matrix_pass(self):
        corrected = [list(row) for row in self.ROWS]
        corrected[2][3] = "nem igazolt"
        self.assertIsNone(guard.reshaped(self.table(), self.table(rows=corrected)))
        plain = {"columns": ["Kód", "Darab"], "labels": {}, "rows": [["K01", 1]]}
        self.assertIsNone(guard.reshaped(plain, {"columns": ["Darab"], "labels": {},
                                                 "rows": [[1]]}))

class CrossCheckTest(unittest.TestCase):
    """35/3 (UC20 fix2): the submission checklist said "kész" where the matrix said "nem
    igazolt"; the list of unverified claims left out K05 and named met items; (UC14) the
    list of gaps left out KOV-07."""

    def test_a_check_column_is_no_verdict_of_the_matrix(self):
        # 40/4 (UC16 .57): "HR-ellenőrzés állapota" (ellenőrzött) was read as the matrix's
        # open status: rows of R01, R03, R06 were added to the list of gaps, and the tally
        # said "ellenőrzött 5"
        matrix = {"name": "Mátrix", "columns": ["kod", "nev", "igazolas", "hr", "hiany"],
                  "labels": {"kod": "Szerepkód", "nev": "Szerepkör megnevezése",
                             "igazolas": "Bizonyítékok", "hr": "HR-ellenőrzés állapota",
                             "hiany": "Hiányállapot"},
                  "rows": [["R01", "Projektvezető", "Projektvezetői tanúsítvány, C szint",
                            "ellenőrzött", "teljes"],
                           ["R02", "Vezető villamostervező", "Villamos tervezői jogosultság",
                            "ellenőrzött", "lejárt"],
                           ["R03", "PLC-programozó", "IEC 61131-3 programozói tanúsítvány",
                            "ellenőrzött", "teljes"],
                           ["R05", "Minőségbiztosítási mérnök", "ISO 9001 belső auditor",
                            "ellenőrizetlen", "ellenőrizetlen"]]}
        gaps = {"name": "Hiányzó, lejárt vagy ellenőrizetlen igazolások", "columns":
                ["kod", "tipus", "leiras"], "labels": {"kod": "Szerepkód", "tipus":
                                                       "Hiány típusa", "leiras": "Leírás"},
                "rows": [["R02", "lejárt", "TAN-0412 lejárt"],
                         ["R05", "ellenőrizetlen", "HR nem ellenőrizte"]]}
        self.assertIsNone(guard.cross_check([matrix, gaps]))
        self.assertEqual(guard._state("ellenőrzött", False), "met")
        self.assertEqual(guard._state("ellenőrizetlen", False), "open")
        self.assertEqual(guard._state("ellenőrzendő", False), "open")

    def test_verdicts_by_criteria_are_no_status_of_the_matrix(self):
        # 40/4 (UC16, fix run 2): "Gyakorlat teljesül" (igen everywhere) was read as the
        # matrix's status, so the list of gaps "held R02..R06 open, though met"
        matrix = {"name": "Mátrix", "columns": ["kod", "nev", "tgy", "gyak", "allas", "hiany"],
                  "labels": {"kod": "Szerepkör", "nev": "Szerepkör megnevezés",
                             "tgy": "Tényleges gyakorlat (év)", "gyak": "Gyakorlat teljesül",
                             "allas": "Állás teljesül", "hiany": "Hiány"},
                  "rows": [["R01", "Projektvezető", 9, "igen", "igen", ""],
                           ["R02", "Vezető villamostervező", 12, "igen", "igen",
                            "Lejárt igazolás"],
                           ["R03", "PLC-programozó", 6, "igen", "nem", "Állás küszöb alatt"]]}
        gaps = {"name": "Hiányzó, lejárt vagy ellenőrizetlen igazolások", "columns":
                ["kod", "tipus"], "labels": {"kod": "Szerepkör", "tipus": "Hiány típusa"},
                "rows": [["R02", "Lejárt igazolás"], ["R03", "Állás küszöb alatt"]]}
        self.assertIsNone(guard.cross_check([matrix, gaps]))

    MATRIX = {"name": "Megfelelési mátrix", "columns": COLUMNS, "labels": LABELS,
              "rows": rows(("K01", "Jótállás legalább 24 hónap", "24 hónap jótállás", "teljesül"),
                           ("K02", "IP68 védettség", "IP68", "teljesül"),
                           ("K05", "MID tanúsítvány DN100-DN400", "MID DN50-DN300",
                            "Nem igazolt"),
                           ("K12", "SLA 24 órán belül", "48 óra", "Eltérés"))}

    def table(self, name, *items, header="Ellenőrzés állapota"):
        return {"name": name, "columns": ["kod", "allapot"],
                "labels": {"kod": "Kód", "allapot": header}, "rows": rows(*items)}

    def test_a_checklist_takes_the_matrix_verdict(self):
        checklist = self.table("Beadási ellenőrzőlista", ("K01", "hiányos"), ("K02", "kész"),
                               ("K05", "kész"), ("K12", "nem teljesíthető"))
        found = guard.cross_check([self.MATRIX, checklist])
        self.assertEqual(found["main"], "Megfelelési mátrix")
        self.assertEqual([(c["table"], c["code"], c["new"]) for c in found["changes"]],
                         [("Beadási ellenőrzőlista", "K05", "Nem igazolt")])
        # K01, met in the matrix, open in the checklist: not rewritten, contradicted
        self.assertEqual(found["contradicted"], [("Beadási ellenőrzőlista", ["K01"])])
        self.assertEqual(found["omitted"], [])

    def test_a_table_of_risks_takes_a_met_the_matrix_verified(self):
        # 40/5 (UC14 .57): KOV-12 "nem igazolt" in the table of risks, "teljesül" in the matrix
        risks = self.table("Kockázati tábla", ("K01", "Nem igazolt"), ("K05", "nem igazolt"),
                           ("K12", "eltérés"), header="Állapot")
        found = guard.cross_check([self.MATRIX, risks])
        self.assertEqual([(c["code"], c["old"], c["new"]) for c in found["changes"]],
                         [("K01", "Nem igazolt", "teljesül")])
        self.assertEqual(found["contradicted"], [])
        self.assertEqual(list(risks["rows"][0]), ["K01", "Nem igazolt"])

    def test_lists_of_exceptions(self):
        # UC20 34/2: K04/K06/K08, met by the product sheet, in the list of unverified claims
        unverified = self.table("Felelősök nem igazolható állításhoz", ("K02", "Kardos"),
                                header="Felelős")
        deviations = self.table("Eltérések", ("K12", "Eltérés"))
        found = guard.cross_check([self.MATRIX, unverified, deviations])
        self.assertEqual(found["changes"], [])
        self.assertEqual(found["contradicted"],
                         [("Felelősök nem igazolható állításhoz", ["K02"])])
        self.assertEqual(found["omitted"], [("Felelősök nem igazolható állításhoz", ["K05"])])
        gaps = self.table("Hiányos és eltérő követelmények", ("K12", "Eltérés"))
        found = guard.cross_check([self.MATRIX, gaps])
        # 38/2: its row is built from the matrix (code, status), the list is not left short
        self.assertEqual(found["omitted"], [])
        self.assertEqual([(item["table"], item["code"], item["row"])
                          for item in found["additions"]],
                         [("Hiányos és eltérő követelmények", "K05", ["K05", "Nem igazolt"])])

    def test_a_list_of_deviations_takes_the_matrix_rows(self):
        # UC20 .54: the text named six deviations, the list held three
        matrix = {"name": "Választerv", "columns": ["kod", "kerdes", "valasz", "allapot",
                                                     "indoklas"],
                  "labels": {"kod": "Kérdés azonosító", "kerdes": "Kérdés",
                             "valasz": "Válaszvázlat", "allapot": "Igazolhatóság",
                             "indoklas": "Indoklás"},
                  "rows": rows(("K03", "Pontosság ±0,3%", "±0,5%", "eltérés", "±0,5%"),
                               ("K04", "IP68 védettség", "IP68", "igazolható", "TAN-IP-02"),
                               ("K07", "Ex kivitel 2-es zóna", "Ex változat", "eltérés",
                                "TAN-ATX-07 megújítás folyamatban"),
                               ("K10", "3 db referencia", "REF-09, REF-14", "eltérés",
                                "2 megfelelő referencia a kért 3 helyett"))}
        deviations = {"name": "Eltéréslista", "columns": ["kod", "kerdes", "elteres", "felelos"],
                      "labels": {"kod": "Kérdés azonosító", "kerdes": "Kérdés",
                                 "elteres": "Eltérés leírása", "felelos": "Felelős"},
                      "rows": rows(("K03", "Pontosság ±0,3%", "±0,5%", "Kardos"))}
        found = guard.cross_check([matrix, deviations])
        self.assertEqual(found["omitted"], [])
        self.assertEqual([item["row"] for item in found["additions"]],
                         [["K07", "Ex kivitel 2-es zóna", "TAN-ATX-07 megújítás folyamatban",
                           None],
                          ["K10", "3 db referencia", "2 megfelelő referencia a kért 3 helyett",
                           None]])
        self.assertEqual(found["misaligned"], [])
        # an owner and a deadline the matrix does not hold: the model completes the list
        deviations["columns"] = ["kod", "felelos", "hatarido"]
        deviations["labels"] = {"kod": "Kód", "felelos": "Felelős", "hatarido": "Határidő"}
        deviations["rows"] = rows(("K03", "Kardos", "12-15"))
        found = guard.cross_check([matrix, deviations])
        self.assertEqual((found["additions"], found["omitted"]),
                         ([], [("Eltéréslista", ["K07", "K10"])]))

    def test_agreeing_tables_and_no_matrix(self):
        checklist = self.table("Beadási ellenőrzőlista", ("K01", "kész"), ("K02", "kész"),
                               ("K05", "hiányos"), ("K12", "nem teljesíthető"))
        self.assertEqual(guard.cross_check([self.MATRIX, checklist]),
                         {"main": "Megfelelési mátrix", "changes": [], "omitted": [],
                          "contradicted": [], "misaligned": [], "additions": [],
                          "tally": [("teljesül", ["K01", "K02"]), ("Nem igazolt", ["K05"]),
                                    ("Eltérés", ["K12"])]})
        self.assertIsNone(guard.cross_check([checklist]))

    def test_a_checklist_takes_the_codes_it_left_out_in_its_own_words(self):
        # 40/5 (AC6, UC20 .57): K14 left out of the submission checklist 5/5; a list of
        # exceptions only was completed (38/2)
        checklist = self.table("Beadási ellenőrzőlista", ("K01", "kész"), ("K05", "hiányos"),
                               ("K12", "hiányos"))
        found = guard.cross_check([self.MATRIX, checklist])
        self.assertEqual(found["additions"], [{"table": "Beadási ellenőrzőlista", "code": "K02",
                                               "row": ["K02", "kész"],
                                               "against": "Megfelelési mátrix"}])
        self.assertEqual(found["omitted"], [])
        checklist = self.table("Beadási ellenőrzőlista", ("K01", "kész"), ("K02", "kész"),
                               ("K12", "hiányos"))
        self.assertEqual(guard.cross_check([self.MATRIX, checklist])["additions"][0]["row"],
                         ["K05", "hiányos"])
        # a table naming few of the matrix's codes is a selection, not completed
        checklist = self.table("Beadási ellenőrzőlista", ("K12", "hiányos"))
        self.assertEqual(guard.cross_check([self.MATRIX, checklist])["additions"], [])

    def test_a_list_out_of_step_with_the_matrix(self):
        # UC20 .53: K05's row of the list of deviations empty, K12's holding the references
        deviations = {"name": "Eltéréslista", "columns": ["kod", "elteres", "javaslat"],
                      "labels": {"kod": "Kód", "elteres": "Eltérés", "javaslat": "Javaslat"},
                      "rows": rows(("K05", "", ""),
                                   ("K12", "REF-07: 300 db, REF-12: 200 db", "egyeztetés"),
                                   ("K02", "IP68 helyett IP67", "egyeztetés"))}
        self.assertEqual(guard.cross_check([self.MATRIX, deviations])["misaligned"],
                         [("Eltéréslista", ["K05", "K12"])])
        deviations["rows"] = rows(("K05", "MID csak DN50-DN300", "tanúsítvány bővítése"),
                                  ("K12", "48 óra a kért 24 óra helyett", "SLA egyeztetése"))
        self.assertEqual(guard.cross_check([self.MATRIX, deviations])["misaligned"], [])
        # 41/1 (.58): the asked figure in one cell, the offered one the matrix lacks in another
        deviations["rows"] = rows(("K12", "Hibaelhárítás 24 órán belül", "SLA: 72 órán belül"),
                                  ("K05", "MID DN100-DN400", "MID csak DN50-DN300"))
        self.assertEqual(guard.cross_check([self.MATRIX, deviations])["misaligned"], [])
        deviations["rows"] = rows(("K12", "egyeztetés", "SLA: 72 órán belül"),
                                  ("K05", "MID DN100-DN400", "MID csak DN50-DN300"))
        self.assertEqual(guard.cross_check([self.MATRIX, deviations])["misaligned"],
                         [("Eltéréslista", ["K12"])])
        deviations["rows"] = rows(("K12", "egyeztetés", "REF-07: 300 db"),
                                  ("K05", "MID DN100-DN400", "MID csak DN50-DN300"))
        self.assertEqual(guard.cross_check([self.MATRIX, deviations])["misaligned"],
                         [("Eltéréslista", ["K12"])])


class Register58Test(unittest.TestCase):
    """41/1 (UC20 .58): the matrix ("Nem igazolható állítások") judged 6 of K01..K14, the
    "Vállalás-tervezet" listed all 14 without a status: K14 stayed out of the submission
    checklist, K13 (no approved price calculation) out of the list of deviations."""

    PLAN = {"name": "Vállalás-tervezet", "columns": ["KerdesAzon", "kerdes", "Valalas",
                                                     "ForrasDokumentum"],
            "labels": {}, "rows": rows(
                ("K04", "IP68 védettség", "IP68 (TAN-IP-02)", "AS-05"),
                ("K07", "Robbanásbiztos (2-es zóna) kivitel", "Ex, megújítás folyamatban",
                 "AS-05"),
                ("K09", "Jótállás legalább 24 hónap", "24 hónap jótállás", "AS-05"),
                ("K13", "Nettó egységár mérettartományonként (HUF)",
                 "Nettó egységár - jóváhagyás szükséges", "AS-05"),
                ("K14", "Helyszíni kezelői oktatás", "1 alkalom, 4 óra oktatás", "AS-05"))}
    MATRIX = {"name": "Nem igazolható állítások",
              "columns": ["kerdes_azon", "kerdes", "allapot", "indoklas"],
              "labels": {"allapot": "Igazolhatósági állapot", "indoklas": "Indoklás"},
              "rows": rows(("K07", "Robbanásbiztos (2-es zóna) kivitel",
                            "részlegesen igazolható", "Megújítás folyamatban"),
                           ("K10", "3 db referencia", "nem igazolható", "Csak 2 referencia"))}
    DEVIATIONS = {"name": "Eltéréslista", "columns": ["kerdes_azon", "kerdes", "leiras"],
                  "labels": {"leiras": "Eltérés leírása"},
                  "rows": rows(("K07", "Robbanásbiztos (2-es zóna) kivitel",
                                "A tanúsítvány megújítás alatt"))}
    CHECKLIST = {"name": "Beadási ellenőrzőlista", "columns": ["KerdesAzon", "kerdes",
                                                              "EllenorzoAllapot"],
                 "labels": {}, "rows": rows(("K04", "IP68 védettség", "kész"),
                                            ("K07", "Robbanásbiztos (2-es zóna) kivitel",
                                             "hiányos"),
                                            ("K09", "Jótállás legalább 24 hónap", "kész"),
                                            ("K10", "3 db referencia", "hiányos"),
                                            ("K13", "Nettó egységár", "kész"))}

    def setUp(self):
        self.plan = dict(self.PLAN, rows=[list(row) for row in self.PLAN["rows"]])
        self.plan["rows"].insert(3, ["K10", "3 db referencia", "REF-09, REF-14", "lista"])

    def check(self, *tables):
        return guard.cross_check([self.plan, self.MATRIX] + list(tables),
                                 records=[Deviation54Test.KERDESSOR],
                                 texts=Deviation54Test.FILES, lang="Hungarian")

    def test_a_deviation_of_the_list_is_a_deviation_in_the_checklist_too(self):
        # 46/3 (AG5): the list of deviations names K09 and K14; the checklist says "kész" for
        # K09 and has no row of K14
        deviations = dict(self.DEVIATIONS, rows=rows(
            ("K09", "Jótállás legalább 24 hónap", "Csak 12 hónap"),
            ("K14", "Helyszíni kezelői oktatás", "Nincs oktatás")))
        found = self.check(deviations, dict(self.CHECKLIST, rows=list(self.CHECKLIST["rows"])))
        changed = {change["code"]: change for change in found["changes"]
                   if change["table"] == "Beadási ellenőrzőlista" and not change.get("note")}
        self.assertEqual((changed["K09"]["old"], changed["K09"]["new"]),
                         ("kész", "hiányos"))
        self.assertEqual(changed["K09"]["against"], "Eltéréslista")
        added = {(item["table"], item["code"]): item for item in found["additions"]}
        self.assertEqual(added[("Beadási ellenőrzőlista", "K14")]["row"][2], "hiányos")
        self.assertEqual(added[("Beadási ellenőrzőlista", "K14")]["against"], "Eltéréslista")

    def test_a_checklist_is_built_by_rule_when_none_was_made(self):
        # 46/3 (AG5, UC20 .62 run 2): the checklist step failed; every item gets a row
        built = guard.built_checklist(
            [self.plan, self.MATRIX, dict(self.DEVIATIONS)],
            records=[Deviation54Test.KERDESSOR], texts=Deviation54Test.FILES, lang="Hungarian")
        self.assertEqual(built["columns"], ["tetel", "kovetelmeny", "vallalas", "allapot",
                                            "indoklas"])
        self.assertEqual(built["against"], "Vállalás-tervezet")
        states = {row[0]: row[3] for row in built["rows"]}
        self.assertEqual(states, {"K04": "Teljesül", "K07": "Nem igazolt", "K09": "Teljesül",
                                  "K10": "Nem igazolt", "K13": "Eltérés", "K14": "Teljesül"})
        self.assertEqual([row[0] for row in built["rows"]],
                         ["K04", "K07", "K09", "K10", "K13", "K14"])
        self.assertIn("árkalkulációból", dict((row[0], row[4]) for row in built["rows"])["K13"])
        self.assertEqual(built["rows"][-1][2], "1 alkalom, 4 óra oktatás")

    def test_no_table_with_the_items_builds_no_checklist(self):
        self.assertIsNone(guard.built_checklist([dict(self.DEVIATIONS)], lang="Hungarian"))

    def test_the_request_asks_for_a_checklist(self):
        self.assertTrue(guard.asks_checklist("... és adj beadási ellenőrzőlistát."))
        self.assertTrue(guard.asks_checklist("Submission checklist, please"))
        self.assertFalse(guard.asks_checklist("Készíts eltéréslistát a szerződésről."))

    def test_the_item_list_completes_the_checklist_and_the_deviations_by_rule(self):
        found = self.check(dict(self.DEVIATIONS, rows=list(self.DEVIATIONS["rows"])),
                           dict(self.CHECKLIST, rows=list(self.CHECKLIST["rows"])))
        self.assertEqual(found["main"], "Nem igazolható állítások")
        added = {(item["table"], item["code"]): item for item in found["additions"]}
        self.assertEqual(sorted(added), [("Beadási ellenőrzőlista", "K14"),
                                         ("Eltéréslista", "K13")])
        # K14: a commitment, no list of exceptions names it: met in the list's own word
        self.assertEqual(added[("Beadási ellenőrzőlista", "K14")]["row"],
                         ["K14", "Helyszíni kezelői oktatás", "kész"])
        self.assertEqual(added[("Beadási ellenőrzőlista", "K14")]["against"],
                         "Vállalás-tervezet")
        # K13: the rule allows only the approved price calculation, which no file holds
        row = added[("Eltéréslista", "K13")]["row"]
        self.assertEqual(row[:2], ["K13", "Nettó egységár mérettartományonként (HUF)"])
        self.assertIn("árkalkulációból", row[2])
        self.assertTrue(row[2].endswith("ellenőrizendő"))
        # its "kész" in the checklist takes the list's open word
        self.assertEqual([(change["code"], change["old"], change["new"])
                          for change in found["changes"]], [("K13", "kész", "hiányos")])
        self.assertEqual(found["omitted"], [])

    def test_with_the_price_calculation_among_the_files_no_rule_applies(self):
        files = Deviation54Test.FILES + [("/d/UC20__jovahagyott_arkalkulacio.xlsx", "")]
        found = guard.cross_check([self.plan, self.MATRIX, dict(self.DEVIATIONS)],
                                  records=[Deviation54Test.KERDESSOR], texts=files,
                                  lang="Hungarian")
        self.assertEqual(found["additions"], [])

    def test_no_item_list_keeps_the_matrix_alone(self):
        # without the table of all the items, nothing past the matrix is completed
        found = guard.cross_check([self.MATRIX, dict(self.DEVIATIONS),
                                   dict(self.CHECKLIST, rows=list(self.CHECKLIST["rows"]))],
                                  records=[Deviation54Test.KERDESSOR],
                                  texts=Deviation54Test.FILES, lang="Hungarian")
        self.assertEqual(found["additions"], [])

    def test_without_a_matrix_the_item_list_completes_the_checklist(self):
        # the 41/1 run 1: no verdict column at all; the checklist asks "igazolás elérhető-e"
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "igazolas_elerheto_e"],
                     "labels": {},
                     "rows": rows(("K04", "IP68 védettség", "igen"),
                                  ("K07", "Robbanásbiztos (2-es zóna) kivitel", "nem"),
                                  ("K09", "Jótállás legalább 24 hónap", "igen"),
                                  ("K10", "3 db referencia", "igen"),
                                  ("K13", "Nettó egységár", "igen"))}
        unverified = {"name": "Nem igazolható állítások",
                      "columns": ["kerdes_azon", "kerdes", "hianyzo_igazolas"],
                      "labels": {}, "rows": rows(("K07", "Robbanásbiztos", "megújítás"))}
        found = guard.cross_check([self.plan, dict(self.DEVIATIONS,
                                                   rows=list(self.DEVIATIONS["rows"])),
                                   unverified, checklist],
                                  records=[Deviation54Test.KERDESSOR],
                                  texts=Deviation54Test.FILES, lang="Hungarian")
        self.assertEqual(found["main"], "Vállalás-tervezet")
        added = {(item["table"], item["code"]): item["row"] for item in found["additions"]}
        self.assertEqual(sorted(added), [("Beadási ellenőrzőlista", "K14"),
                                         ("Eltéréslista", "K13")])
        self.assertEqual(added[("Beadási ellenőrzőlista", "K14")],
                         ["K14", "Helyszíni kezelői oktatás", "igen"])
        self.assertEqual([(change["code"], change["new"]) for change in found["changes"]],
                         [("K13", "nem")])
        self.assertEqual(found["tally"], [])
        # reported as completed by rule, not from a matrix's verdicts
        self.assertTrue(all(item["register"] for item in found["additions"]))

    def test_a_matrix_holding_most_items_takes_those_it_left_out(self):
        matrix = {"name": "Igazolhatósági mátrix",
                  "columns": ["kerdes_azon", "kerdes", "allapot", "indoklas"],
                  "labels": dict(self.MATRIX["labels"]),
                  "rows": rows(("K04", "IP68 védettség", "igazolható", "TAN-IP-02"),
                               ("K07", "Robbanásbiztos", "nem igazolható", "megújítás"),
                               ("K09", "Jótállás", "igazolható", "24 hónap"),
                               ("K10", "3 db referencia", "igazolható", "REF-09"),
                               ("K13", "Nettó egységár", "nem igazolható", "nincs ár"))}
        found = guard.cross_check([self.plan, matrix, dict(self.DEVIATIONS,
                                                           rows=list(self.DEVIATIONS["rows"]))],
                                  records=[Deviation54Test.KERDESSOR],
                                  texts=Deviation54Test.FILES, lang="Hungarian")
        self.assertEqual(found["main"], "Igazolhatósági mátrix")
        added = {(item["table"], item["code"]): item["row"] for item in found["additions"]}
        self.assertEqual(added[("Igazolhatósági mátrix", "K14")][:3],
                         ["K14", "Helyszíni kezelői oktatás", "igazolható"])
        # K13 held open without its only source: the list of deviations takes it
        self.assertIn(("Eltéréslista", "K13"), added)

    def test_a_table_named_otherwise_keeps_its_availability_column(self):
        table = {"name": "Források", "columns": ["kod", "kerdes", "elerheto"],
                 "rows": rows(("K01", "a", "igen"), ("K02", "b", "nem"))}
        self.assertIsNone(guard._check_column(table["columns"], {}, table["rows"],
                                              table["name"]))
        self.assertEqual(guard._check_column(table["columns"], {}, table["rows"],
                                             "Beadási ellenőrzőlista"), ("elerheto", True))


class Computed59Test(unittest.TestCase):
    """42/3 (UC20 .59 AE3, UC14 AE5): K11 "85 db 8 héten belül" against "6 hét 100 db-ig"
    judged a deviation 5/5; KOV-04 Hungarian and English asked, three languages offered,
    judged a deviation; K10's reasoning counting one reference of the two; K14 left off
    the submission checklist."""

    COLUMNS = ["kod", "kerdes", "vallalas", "forras", "statusz"]
    LABELS = {"kod": "Kérdés azonosító", "kerdes": "Kérdés", "vallalas": "Vállalandó érték",
              "forras": "Forrás dokumentum", "statusz": "Státusz"}

    def review(self, data, lang="Hungarian"):
        records = [Deviation54Test.KERDESSOR, Deviation54Test.REFERENCIA]
        return {data[fix["row"]][0]: fix for fix in guard.review(
            self.COLUMNS, self.LABELS, data, lang, records=records,
            texts=Deviation54Test.FILES)}

    def test_a_threshold_the_commitment_keeps_is_met_by_the_engine(self):
        fixes = self.review(rows(
            ("K09", "Jótállás legalább 24 hónap", "24 hónap jótállás", "AS-05", "Megfelel"),
            ("K11", "85 db szállítása 8 héten belül",
             "6 hét szállítási határidő 100 db-ig (AS-05) – ELTÉRÉS: az elvárt 8 hét",
             "AS-05", "ELTÉRÉS: a standard 6 hét (100 db-ig), a kérdés 85 db 8 héten belül"),
            ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
             "48 óra SLA (AS-05)", "AS-05", "ELTÉRÉS: 48 óra, a kérdés 24 óra"),
            ("K03", "Mérési pontosság legalább ±0,3%", "±0,5% pontosság", "TL",
             "ELTÉRÉS: ±0,5%")))
        self.assertEqual(sorted(fixes), ["K11"])
        fix = fixes["K11"]
        self.assertEqual(fix["reason"], "computed")
        self.assertTrue(fix["new"].startswith("Megfelel: "))
        self.assertIn("6 hét, 100 db", fix["new"])
        self.assertEqual(fix["cells"][0]["new"], "6 hét szállítási határidő 100 db-ig (AS-05)")

    def test_a_longer_period_or_a_smaller_count_stays_open(self):
        for said in ("10 hét szállítási határidő 100 db-ig", "6 hét szállítási határidő 50 "
                     "db-ig", "6 hét szállítás, kivéve 80 db felett 12 hét"):
            fixes = self.review(rows(("K11", "85 db szállítása 8 héten belül", said, "AS-05",
                                      "ELTÉRÉS: nem ellenőrizhető")))
            self.assertNotIn("K11", fixes, said)

    def test_no_source_keeps_the_model_verdict(self):
        fixes = self.review(rows(("K11", "85 db szállítása 8 héten belül",
                                  "6 hét 100 db-ig", "", "ELTÉRÉS: nincs forrás")))
        self.assertNotIn("K11", fixes)

    def test_a_list_holding_every_asked_item_is_met(self):
        columns = ["azon", "kovetelmeny", "vallalas", "forras", "megfeleles", "indoklas"]
        labels = {"megfeleles": "Megfelelés", "indoklas": "Indoklás",
                  "vallalas": "Ajánlati vállalás"}
        data = rows(("KOV-04", "Magyar és angol nyelvű kezelőfelület",
                     "A felület magyar, angol és német nyelven érhető el", "Ajánlat 3.1",
                     "eltérés", "A vállalás kedvezőbb, de a jegyzék pontosan két nyelvet "
                     "határoz meg"),
                    ("KOV-06", "Magyar és angol nyelvű dokumentáció",
                     "A dokumentáció csak magyar nyelven készül", "Ajánlat 4.2", "eltérés",
                     "Angol nincs"),
                    ("KOV-07", "Magyar és angol nyelvű súgó",
                     "A súgó magyar, angol és német nyelvű, kivéve az admin modult",
                     "Ajánlat 4.3", "eltérés", "Az admin modul kimarad"))
        fixes = {data[fix["row"]][0]: fix for fix in guard.review(columns, labels, data,
                                                                  "Hungarian")}
        self.assertEqual(sorted(fixes), ["KOV-04"])
        self.assertEqual(fixes["KOV-04"]["new"], "teljesül")
        self.assertIn("magyar, angol, nemet", fixes["KOV-04"]["cells"][0]["new"])

    def test_a_deviation_counting_too_few_records_takes_the_engine_count(self):
        fixes = self.review(rows(("K10", "3 db referencia az elmúlt 5 évből (2021-2026), "
                                         "egyenként legalább 50 db mérő",
                                  "REF-09 (2023, 120 db), REF-14 (2025, 64 db)",
                                  "referencialista",
                                  "ELTÉRÉS: csak REF-09 (2023, 120 db) felel meg")))
        self.assertEqual(fixes["K10"]["reason"], "count")
        self.assertIn("REF-09, REF-14", fixes["K10"]["new"])
        self.assertTrue(fixes["K10"]["new"].startswith("ELTÉRÉS: "))
        # a reasoning naming both stands
        fixes = self.review(rows(("K10", "3 db referencia az elmúlt 5 évből (2021-2026), "
                                         "egyenként legalább 50 db mérő",
                                  "REF-09, REF-14", "referencialista",
                                  "ELTÉRÉS: csak REF-09 és REF-14 felel meg")))
        self.assertNotIn("K10", fixes)

    def test_an_optional_item_is_no_negation(self):
        self.assertEqual(guard._state("Igen, 1 alkalom, 4 óra oktatás (nem kötelező "
                                      "kérdés)", True), "met")
        self.assertEqual(guard._state("Igen, de nem teljes körűen", True), "open")

    MATRIX = {"name": "Eltéréslista",
              "columns": ["kerdes_azon", "kerdes", "vallalando_ertek", "forras_dokumentum",
                          "statusz"],
              "labels": {"statusz": "Státusz", "vallalando_ertek": "Vállalandó érték",
                         "forras_dokumentum": "Forrás dokumentum"},
              "rows": rows(("K04", "IP68 védettség", "IP68 (TAN-IP-02)", "tanúsítvány",
                            "Megfelel"),
                           ("K07", "Robbanásbiztos kivitel", "Ex, megújítás folyamatban",
                            "tanúsítvány", "ELTÉRÉS: megújítás folyamatban"),
                           ("K09", "Jótállás legalább 24 hónap", "24 hónap", "AS-05",
                            "Megfelel"),
                           ("K14", "Helyszíni kezelői oktatás", "1 alkalom, 4 óra", "AS-05",
                            "Megfelel"))}

    def test_a_checklist_takes_a_left_out_item_with_its_yes_no_word(self):
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azonosito", "kerdes", "allapot", "forras_elerheto",
                                 "felelos", "hatarido", "megjegyzes"],
                     "labels": {"allapot": "Állapot", "forras_elerheto": "Forrás elérhető"},
                     "rows": rows(("K04", "IP68", "teljesítve", "igen", "H. B.", "12.01", "-"),
                                  ("K07", "Ex", "eltérés", "nem", "Sz. N.", "12.01", "-"),
                                  ("K09", "Jótállás", "teljesítve", "igen", "P. G.", "12.01",
                                   "-"))}
        found = guard.cross_check([self.MATRIX, checklist], lang="Hungarian")
        self.assertEqual(found["omitted"], [])
        self.assertEqual([item["row"] for item in found["additions"]],
                         [["K14", "Helyszíni kezelői oktatás", "teljesítve", "igen", None,
                           None, None]])

    def test_a_checklist_without_a_status_column_is_completed_too(self):
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "teendo", "felelos"],
                     "labels": {},
                     "rows": rows(("K04", "IP68", "csatolni", "H. B."),
                                  ("K07", "Ex", "megújítás", "Sz. N."),
                                  ("K09", "Jótállás", "nyilatkozat", "P. G."))}
        found = guard.cross_check([self.MATRIX, checklist], lang="Hungarian")
        self.assertEqual([(item["table"], item["code"]) for item in found["additions"]],
                         [("Beadási ellenőrzőlista", "K14")])
        self.assertEqual(found["omitted"], [])

    def test_a_list_of_exceptions_keeps_leaving_a_sparse_row_to_the_model(self):
        deviations = {"name": "Eltéréslista vezetői",
                      "columns": ["kod", "felelos", "hatarido", "dontes", "kockazat"],
                      "labels": {},
                      "rows": rows(("K04", "H. B.", "12.01", "igen", "alacsony"))}
        matrix = dict(self.MATRIX, name="Megfelelőségi mátrix")
        found = guard.cross_check([matrix, deviations], lang="Hungarian")
        self.assertEqual(found["additions"], [])
        self.assertEqual(found["omitted"], [("Eltéréslista vezetői", ["K07"])])

    def test_a_checklist_takes_a_met_the_engine_computes(self):
        matrix = dict(self.MATRIX, rows=self.MATRIX["rows"] + rows(
            ("K11", "85 db szállítása 8 héten belül", "6 hét szállítási határidő 100 db-ig",
             "AS-05", "Megfelel")))
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azonosito", "kerdes", "allapot"],
                     "labels": {"allapot": "Állapot"},
                     "rows": rows(("K04", "IP68", "teljesítve"), ("K07", "Ex", "eltérés"),
                                  ("K09", "Jótállás", "teljesítve"),
                                  ("K11", "Szállítás", "ELTÉRÉS: 8 hét kérve"),
                                  ("K14", "Oktatás", "eltérés"))}
        found = guard.cross_check([matrix, checklist], lang="Hungarian")
        self.assertEqual([(item["code"], item["new"]) for item in found["changes"]],
                         [("K11", "teljesítve")])
        # a "met" the engine cannot compute is the matrix's word against the list's
        self.assertEqual(found["contradicted"], [("Beadási ellenőrzőlista", ["K14"])])

    def test_a_checklist_row_the_engine_sets_takes_its_action_and_at_hand_words(self):
        matrix = dict(self.MATRIX, rows=self.MATRIX["rows"] + rows(
            ("K11", "85 db szállítása 8 héten belül", "6 hét szállítási határidő 100 db-ig",
             "AS-05", "Megfelel"),
            ("K10", "3 db referencia", "REF-09, REF-14", "referencialista",
             "Eltérés: 2 tétel felel meg, a követelmény 3 db")))
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azonosito", "kerdes", "igazolas_elokeszitve",
                                 "allapot", "teendo"],
                     "labels": {"allapot": "Állapot",
                                "igazolas_elokeszitve": "Igazolás előkészítve"},
                     "rows": rows(("K04", "IP68", "igen", "kész", "Kész"),
                                  ("K07", "Ex", "nem", "eltérés", "Eltérés azonosítva"),
                                  ("K09", "Jótállás", "igen", "kész", "Kész"),
                                  ("K11", "Szállítás", "nem", "eltérés",
                                   "Eltérés azonosítva: 8 hét kérve"),
                                  ("K10", "Referencia", "igen", "kész", "Kész"),
                                  ("K14", "Oktatás", "igen", "kész", "Kész"))}
        found = guard.cross_check([matrix, checklist], lang="Hungarian")
        changed = {(item["code"], item["column"]): item["new"] for item in found["changes"]}
        self.assertEqual(changed[("K11", "allapot")], "kész")
        self.assertEqual(changed[("K11", "igazolas_elokeszitve")], "igen")
        self.assertIn("a rendszer számolta", changed[("K11", "teendo")])
        self.assertEqual(changed[("K10", "allapot")], "eltérés")
        self.assertEqual(changed[("K10", "igazolas_elokeszitve")], "nem")
        self.assertEqual(changed[("K10", "teendo")],
                         "Eltérés: 2 tétel felel meg, a követelmény 3 db")

    def test_a_commitment_naming_only_the_requirement_is_computed_inline(self):
        # UC20 .59 run r20_2: "allitas" holds the verdict and the commitment; the
        # commitment names no subject but "a kérdés", and says "8 hétben"
        columns = ["kerdes_azon", "kerdes", "allitas", "forras"]
        data = rows(("K09", "Jótállás legalább 24 hónap", "Igen, jótállás 24 hónap",
                     "AS-05 standard vállalás"),
                    ("K11", "85 db szállítása 8 héten belül",
                     "ELTÉRÉS: standard 6 hét (100 db-ig), a kérdés 8 hétben 85 db-ot kér",
                     "AS-05 standard vállalás"),
                    ("K12", "Hibaelhárítás 24 órán belül",
                     "ELTÉRÉS: standard SLA 48 óra, a kérdés 24 órát kér",
                     "AS-05 standard vállalás"))
        fixes = {data[fix["row"]][0]: fix for fix in guard.review(columns, {}, data,
                                                                  "Hungarian")}
        self.assertEqual(sorted(fixes), ["K11"])
        self.assertEqual(fixes["K11"]["reason"], "computed")
        self.assertTrue(fixes["K11"]["new"].startswith("Igen: standard 6 hét"))

    def test_a_matrix_rows_without_a_verdict_are_judged_by_rule(self):
        plan = {"name": "Vállalás-tervezet",
                "columns": ["kerdes_azon", "kerdes", "kotelezo", "allapot", "forras",
                            "felelos"],
                "labels": {"allapot": "Állapot", "forras": "Forrás"},
                "rows": rows(("K04", "IP68 védettség", "igen", "teljesíthető",
                              "tanúsítvány TAN-IP-02", "H. B."),
                             ("K07", "Robbanásbiztos kivitel", "igen", "eltérés",
                              "tanúsítvány lejárt", "Sz. N."),
                             ("K09", "Jótállás legalább 24 hónap", "igen", "teljesíthető",
                              "AS-05 24 hónap", "P. G."),
                             ("K13", "Nettó egységár", "igen", "-", "forrás hiányzik",
                              "P. G."),
                             ("K14", "Helyszíni kezelői oktatás", "nem", "nem kötelező",
                              "standard vállalás AS-05 (1 alkalom, 4 óra)", "K. T."))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "allapot"],
                     "labels": {"allapot": "Állapot"},
                     "rows": rows(("K04", "IP68", "teljesíthető"), ("K07", "Ex", "eltérés"),
                                  ("K09", "Jótállás", "teljesíthető"))}
        found = guard.cross_check([plan, checklist], lang="Hungarian")
        self.assertEqual({item["code"]: item["row"][2] for item in found["additions"]},
                         {"K13": "eltérés", "K14": "teljesíthető"})

    def test_without_a_matrix_a_record_under_renewal_is_a_deviation(self):
        # UC20 .59 run: only owners, a checklist "Kész" for K07 and a list of deviations
        owners = {"name": "Felelősök",
                  "columns": ["kerdes_azono", "kategoria", "felelos", "teendo"],
                  "labels": {},
                  "rows": rows(("K04", "Műszaki", "H. B.", ""),
                               ("K07", "Megfelelőség", "Sz. N.", "megerősítés"),
                               ("K09", "Kereskedelmi", "P. G.", ""))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azonosito", "kerdes", "allapot", "felelos"],
                     "labels": {"allapot": "Állapot"},
                     "rows": rows(("K04", "IP68 védettség", "Kész", "H. B."),
                                  ("K07", "Robbanásbiztos kivitel", "Kész", "Sz. N."),
                                  ("K09", "Jótállás", "Kész", "P. G."))}
        deviations = {"name": "Eltéréslista",
                      "columns": ["kerdes_azono", "kerdes", "elteres_leiras", "felelos"],
                      "labels": {},
                      "rows": rows(("K03", "Pontosság ±0,3%", "±0,5% a termék", "H. B."))}
        records = [Deviation54Test.KERDESSOR, Deviation54Test.TANUSITVANY]
        found = guard.cross_check([owners, checklist, deviations], records=records,
                                  texts=[], lang="Hungarian")
        self.assertEqual([(item["code"], item["new"]) for item in found["changes"]],
                         [("K07", "Eltérés")])
        added = {item["code"]: item["row"] for item in found["additions"]}
        self.assertEqual(sorted(added), ["K03", "K07"])
        # 46/3: K03 is on the list of deviations, so the checklist holds it as a deviation
        self.assertEqual((added["K03"][1], added["K03"][2]), ("Pontosság ±0,3%", "Eltérés"))
        self.assertEqual(added["K07"][1], "Robbanásbiztos (2-es zóna) kivitel 10 db átemelőhöz")
        self.assertIn("megújítás folyamatban", added["K07"][2])

    def test_an_item_the_plan_filtered_out_comes_from_the_source_list(self):
        # UC20 .59 run: "WHERE kotelezo = 'igen'" left K14 out of every table
        questions = {"name": "kerdessor",
                     "headers": ["kerdes_azon", "kategoria", "kerdes", "kotelezo"],
                     "rows": [["K01", "Műszaki", "IP68 védettség", "igen"],
                              ["K02", "Kereskedelmi", "Jótállás legalább 24 hónap", "igen"],
                              ["K03", "Szerviz", "Hibaelhárítás 24 órán belül", "igen"],
                              ["K04", "Szerviz", "Helyszíni kezelői oktatás", "nem"]]}
        matrix = {"name": "Vállalástervezet",
                  "columns": ["kerdes_azon", "kerdes", "vallalas", "forras", "allapot"],
                  "labels": {"allapot": "Állapot", "vallalas": "Vállalás",
                             "forras": "Forrás"},
                  "rows": rows(("K01", "IP68 védettség", "IP68 (TAN-IP-02)", "TAN-IP-02",
                                "igazolható"),
                               ("K02", "Jótállás legalább 24 hónap", "24 hónap jótállás",
                                "AS-05", "igazolható"),
                               ("K03", "Hibaelhárítás 24 órán belül", "48 óra SLA", "AS-05",
                                "eltérés"))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "allapot"],
                     "labels": {"allapot": "Állapot"},
                     "rows": rows(("K01", "IP68", "kész"), ("K02", "Jótállás", "kész"),
                                  ("K03", "SLA", "eltérés"))}
        found = guard.cross_check([matrix, checklist], records=[questions], texts=[],
                                  lang="Hungarian", wanted={"K01", "K02", "K03", "K04"})
        added = {(item["table"], item["code"]): item["row"] for item in found["additions"]}
        self.assertEqual(sorted(added), [("Beadási ellenőrzőlista", "K04"),
                                         ("Vállalástervezet", "K04")])
        self.assertEqual(added[("Vállalástervezet", "K04")],
                         ["K04", "Helyszíni kezelői oktatás", None, None, "Nem igazolt"])
        self.assertEqual(added[("Beadási ellenőrzőlista", "K04")][2], "Nem igazolt")
        # a request naming only some of the items: the matrix holds what it asks for
        found = guard.cross_check([matrix, checklist], records=[questions], texts=[],
                                  lang="Hungarian", wanted={"K01", "K02", "K03"})
        self.assertEqual(found["additions"], [])

    def test_a_listed_deviation_the_engine_computes_kept_leaves_the_lists(self):
        # UC20 .59 run: no matrix; K11 on the list of deviations "Nem eltérés", the
        # checklist joined to it "HIÁNYPÓTLÁS"
        deviations = {"name": "Eltéréslista",
                      "columns": ["kerdes_azon", "kerdes", "tenyleges_ertek",
                                  "elteres_leiras"],
                      "labels": {},
                      "rows": rows(("K11", "85 db szállítása 8 héten belül",
                                    "Standard: 6 hét (100 db-ig)",
                                    "Nem eltérés: a standard 6 hét jobb, mint a kért 8 hét"),
                                   ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán "
                                    "belül", "Standard SLA: 48 óra",
                                    "A kért 24 óra nem teljesül"))}
        owners = {"name": "Felelőslista nem igazolható állításhoz",
                  "columns": ["kerdes_azon", "felelos", "teendo"], "labels": {},
                  "rows": rows(("K11", "Pásztor Gergely", "Nem eltérés"),
                               ("K12", "Kardos Tibor", "SLA jóváhagyás"))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "allapot", "megjegyzes"], "labels": {},
                     "rows": rows(("K09", "KÉSZ", "Forrás rendben"),
                                  ("K11", "HIÁNYPÓTLÁS", "Eltérés az eltéréslistán"),
                                  ("K12", "HIÁNYPÓTLÁS", "Eltérés az eltéréslistán"))}
        found = guard.cross_check([deviations, owners, checklist], records=[], texts=[],
                                  lang="Hungarian")
        self.assertEqual([(item["table"], item["row"], item["code"])
                          for item in found["removals"]],
                         [("Eltéréslista", 0, "K11"),
                          ("Felelőslista nem igazolható állításhoz", 0, "K11")])
        changed = {(change["code"], change["column"]): change["new"]
                   for change in found["changes"]}
        self.assertEqual(sorted(changed), [("K11", "allapot"), ("K11", "megjegyzes")])
        self.assertEqual(changed[("K11", "allapot")], "KÉSZ")
        self.assertIn("a rendszer számolta", changed[("K11", "megjegyzes")])

    def test_a_list_of_values_and_a_prepared_checklist_take_the_engines_verdicts(self):
        # UC20 .59 run 3: the list names the commitment only as a value; the checklist
        # asks "előkészített-e" (igen / nem) and says "igen" for K10, whose references
        # include REF-12, which may not be named; the certificate table's "nincs
        # tanúsítvány" is no verdict of K11
        register = {"name": "referencialista.csv",
                    "headers": ["ref_azon", "ugyfel", "ev", "mero_db", "kozolheto"],
                    "rows": [["REF-09", "Mecsekvidéki", "2023", "120", "igen"],
                             ["REF-12", "Északi", "2024", "200", "nem (nem járult hozzá)"],
                             ["REF-14", "Rábamenti", "2025", "64", "igen"]]}
        texts = [("AS-05.md", "3. Referencia csak közölhető=igen jelöléssel nevezhető meg.")]
        deviations = {"name": "Eltéréslista",
                      "columns": ["kerdes_azon", "kerdes", "elvart_ertek", "allaso_ertek",
                                  "elteres_tipusa"], "labels": {},
                      "rows": rows(("K11", "85 db szállítása 8 héten belül",
                                    "85 db, 8 héten belül",
                                    "Standard vállalás: 100 db-ig 6 hét", "nem teljesül"))}
        certificates = {"name": "Tanúsítvány-állapotlista",
                        "columns": ["kerdes_azon", "allapot", "megjegyzes"], "labels": {},
                        "rows": rows(("K10", "nincs tanúsítvány", "Referencia"),
                                     ("K11", "nincs tanúsítvány", "Kereskedelmi"))}
        question = ("3 db referencia az elmúlt 5 évből (2021-2026), egyenként legalább 50 "
                    "db mérő")
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "elokeszitett_e",
                                 "hianypotlas_hozzavaloja"], "labels": {},
                     "rows": rows(("K10", question, "igen", ""),
                                  ("K11", "85 db szállítása 8 héten belül", "nem",
                                   "a standard nem teljesíti a 8 hetet"))}
        found = guard.cross_check([deviations, certificates, checklist], records=[register],
                                  texts=texts, lang="Hungarian")
        self.assertEqual([(item["table"], item["code"]) for item in found["removals"]],
                         [("Eltéréslista", "K11")])
        changed = {(change["table"], change["code"], change["column"]): change["new"]
                   for change in found["changes"]}
        self.assertEqual(sorted(changed), [
            ("Beadási ellenőrzőlista", "K10", "elokeszitett_e"),
            ("Beadási ellenőrzőlista", "K10", "hianypotlas_hozzavaloja"),
            ("Beadási ellenőrzőlista", "K11", "elokeszitett_e"),
            ("Beadási ellenőrzőlista", "K11", "hianypotlas_hozzavaloja")])
        self.assertEqual(changed[("Beadási ellenőrzőlista", "K10", "elokeszitett_e")], "nem")
        self.assertIn("REF-09, REF-14", changed[("Beadási ellenőrzőlista", "K10",
                                                 "hianypotlas_hozzavaloja")])
        self.assertEqual(changed[("Beadási ellenőrzőlista", "K11", "elokeszitett_e")], "igen")

    def test_a_register_item_the_engine_counts_short_joins_the_list_of_deviations(self):
        # UC20 .59 (42/3 run p20_1): the commitment plan names REF-09 and REF-14 for the 3
        # references K10 asks; the list of deviations leaves K10 out, the checklist says
        # "igazolható"
        register = {"name": "referencialista.csv",
                    "headers": ["ref_azon", "ugyfel", "ev", "mero_db", "kozolheto"],
                    "rows": [["REF-09", "Mecsekvidéki", "2023", "120", "igen"],
                             ["REF-12", "Északi", "2024", "200", "nem (nem járult hozzá)"],
                             ["REF-14", "Rábamenti", "2025", "64", "igen"]]}
        texts = [("AS-05.md", "3. Referencia csak közölhető=igen jelöléssel nevezhető meg.")]
        question = ("3 db referencia az elmúlt 5 évből (2021-2026), egyenként legalább 50 "
                    "db mérő")
        plan = {"name": "Kérdés-forrás vállalás-tervezet",
                "columns": ["kerdes_azon", "kerdes", "vallalas_ertek", "forras"], "labels": {},
                "rows": rows(("K09", "Jótállás legalább 24 hónap", "36 hónap", "AS-05"),
                             ("K10", question, "REF-09 (2023, 120 db), REF-14 (2025, 64 db)",
                              "REF-09, REF-14"),
                             ("K12", "Hibaelhárítás 24 órán belül", "48 óra SLA", "AS-05"))}
        deviations = {"name": "Eltéréslista",
                      "columns": ["kerdes_azon", "kerdes", "elteres_leirasa"], "labels": {},
                      "rows": rows(("K12", "Hibaelhárítás 24 órán belül",
                                    "48 óra a standard"))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "forras_allapota", "teendo"], "labels": {},
                     "rows": rows(("K09", "igazolható", "nincs teendő"),
                                  ("K10", "igazolható", "nincs teendő"),
                                  ("K12", "eltérés", "jóváhagyás"))}
        found = guard.cross_check([plan, deviations, checklist], records=[register],
                                  texts=texts, lang="Hungarian")
        self.assertEqual([(item["table"], item["code"]) for item in found["additions"]],
                         [("Eltéréslista", "K10")])
        self.assertIn("REF-09, REF-14", " ".join(str(cell)
                                                 for cell in found["additions"][0]["row"]))
        changed = {(change["code"], change["column"]): change["new"]
                   for change in found["changes"]}
        self.assertEqual(list(changed), [("K10", "forras_allapota"), ("K10", "teendo")])
        self.assertNotEqual(guard._state(changed[("K10", "forras_allapota")], False), "met")
        self.assertIn("REF-09, REF-14", changed[("K10", "teendo")])

    def test_a_true_false_status_and_an_at_hand_column_word_a_completed_checklist_row(self):
        # UC20 .59 (42/3 run p20_3): the checklist, filtered to the mandatory items, says
        # "IGAZ" / "ELTÉRÉS" and "forrás rendelkezésre áll" igen / nem; K14 came back blank
        plan = {"name": "Vállalások forráshoz kötve",
                "columns": ["kerdesazon", "kerdes", "kotelezo", "vallalasallapot",
                            "vallalasreszletek"], "labels": {},
                "rows": rows(("K09", "Jótállás legalább 24 hónap", "igen", "IGAZ", "24 hónap"),
                             ("K12", "Hibaelhárítás 24 órán belül", "igen", "ELTÉRÉS",
                              "48 óra"),
                             ("K14", "Helyszíni kezelői oktatás", "nem", "IGAZ",
                              "1 alkalom, 4 óra"))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "allas_allapot",
                                 "forras_rendelkezesre_all", "megjegyzes"],
                     "labels": {"forras_rendelkezesre_all": "forras_rendelkezésre_all"},
                     "rows": rows(("K09", "Jótállás legalább 24 hónap", "IGAZ", "igen",
                                   "24 hónap"),
                                  ("K12", "Hibaelhárítás 24 órán belül", "ELTÉRÉS", "nem",
                                   "48 óra"))}
        self.assertEqual(guard._state("IGAZ", False), "met")
        self.assertEqual(guard._state("nem igaz", False), "open")
        found = guard.cross_check([plan, checklist], lang="Hungarian")
        added = {item["code"]: item["row"] for item in found["additions"]}
        self.assertEqual(added["K14"][2:4], ["IGAZ", "igen"])

    def test_a_commitment_of_figures_its_source_names_the_subject_of_is_its_own(self):
        # UC20 .59 (42/3 run q20_1): "Igen, standard 6 hét 100 db-ig" beside the source
        # "Szállítási határidő | 100 db-ig 6 hét" was taken for another requirement's
        columns = ["kerdes_azon", "kerdes", "allapot", "tervezett_vallalas", "forras"]
        plan = rows(("K11", "85 db szállítása 8 héten belül", "IGAZOLHATÓ",
                     "Igen, standard 6 hét 100 db-ig, 8 hét kérés teljesíthető",
                     "AS-05, Standard vállalások táblázat: Szállítási határidő | 100 db-ig "
                     "6 hét"),
                    ("K14", "Helyszíni kezelői oktatás", "IGAZOLHATÓ",
                     "Igen, 1 alkalom 4 óra (nem kötelező)",
                     "AS-05, Standard vállalások táblázat: Helyszíni oktatás | 1 alkalom, "
                     "4 óra"),
                    ("K09", "Jótállás legalább 24 hónap", "IGAZOLHATÓ", "Igen, 6 hét",
                     "AS-05, Standard vállalások táblázat: Jótállás | 24 hónap"))
        fixes = guard.review(columns, {}, plan, "hu")
        self.assertEqual([(plan[fix["row"]][0], fix["reason"]) for fix in fixes],
                         [("K09", "off_subject")])


class StatesFollowDeviations63Test(unittest.TestCase):
    """50/9 (AI10, UC20 .63/.64): the table of states follows the list of deviations: K11
    "ELTÉR" beside its own source "100 db-ig 6 hét", K13 "KÉSZ" while the list holds it,
    K14 without a state."""

    @staticmethod
    def final(tables, found):
        out = {table["name"]: [list(row) for row in table["rows"]] for table in tables}
        for change in found["changes"]:
            table = next(table for table in tables if table["name"] == change["table"])
            out[change["table"]][change["row"]][table["columns"].index(change["column"])] = \
                change["new"]
        for addition in found["additions"]:
            out[addition["table"]].append(addition["row"])
        return {name: {row[0]: row for row in rows} for name, rows in out.items()}

    def test_the_checklist_holding_the_states_follows_the_list_of_deviations(self):
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "kerdes", "forras", "allapot", "megjegyzes"],
                     "labels": {"kerdes": "Kérdés", "forras": "Forrás", "allapot": "Állapot",
                                "megjegyzes": "Megjegyzés"},
                     "rows": rows(
                         ("K09", "Jótállás legalább 24 hónap", "AS-05: jótállás 24 hónap",
                          "KÉSZ", ""),
                         ("K11", "85 db szállítása 8 héten belül",
                          "AS-05: szállítási határidő 100 db-ig 6 hét", "ELTÉR",
                          "a standard eltér"),
                         ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
                          "AS-05: hibaelhárítás 48 órán belül", "ELTÉR", ""),
                         ("K13", "Nettó egységár mérettartományonként (HUF)",
                          "AS-05: ár csak jóváhagyott árkalkulációból", "KÉSZ", ""),
                         ("K14", "Helyszíni kezelői oktatás", "AS-05: 1 alkalom, 4 óra", "",
                          ""))}
        deviations = {"name": "Eltéréslista",
                      "columns": ["kerdes_azon", "kerdes", "elteres"], "labels": {},
                      "rows": rows(("K12", "Hibaelhárítás 24 órán belül", "48 óra a standard"),
                                   ("K13", "Nettó egységár", "nincs jóváhagyott árkalkuláció"))}
        tables = [checklist, deviations]
        found = guard.cross_check(tables, texts=[], lang="Hungarian")
        states = self.final(tables, found)["Beadási ellenőrzőlista"]
        self.assertEqual({code: row[3] for code, row in states.items()},
                         {"K09": "KÉSZ", "K11": "KÉSZ", "K12": "ELTÉR", "K13": "ELTÉR",
                          "K14": states["K14"][3]})
        self.assertIn("a rendszer számolta", states["K11"][4])
        self.assertIn("Eltéréslista", states["K13"][4])
        self.assertIsNotNone(guard._state(states["K14"][3], False))
        self.assertEqual([item["code"] for item in found["additions"]
                          if item["table"] == "Eltéréslista"], [])

    def test_a_met_item_the_list_holds_is_open_in_the_matrix_and_the_checklist(self):
        matrix = {"name": "Válaszmátrix", "columns": COLUMNS, "labels": LABELS,
                  "rows": rows(("K09", "Jótállás legalább 24 hónap", "24 hónap jótállás",
                                "Teljesül"),
                               ("K13", "Nettó egységár mérettartományonként (HUF)",
                                "Nettó egységár mérettartományonként a kalkuláció szerint",
                                "Teljesül"))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["azonosito", "allapot"], "labels": {"allapot": "Állapot"},
                     "rows": rows(("K09", "kész"), ("K13", "kész"))}
        deviations = {"name": "Eltéréslista", "columns": ["azonosito", "elteres"],
                      "labels": {},
                      "rows": rows(("K13", "nincs jóváhagyott árkalkuláció"))}
        tables = [matrix, checklist, deviations]
        found = guard.cross_check(tables, texts=[], lang="Hungarian")
        final = self.final(tables, found)
        self.assertEqual(final["Válaszmátrix"]["K13"][3], "Eltérés")
        self.assertEqual(final["Beadási ellenőrzőlista"]["K13"][1], "Eltérés")
        self.assertEqual(final["Beadási ellenőrzőlista"]["K09"][1], "kész")
        self.assertEqual(found["contradicted"], [])

    def test_a_short_deviation_word_is_an_open_state(self):
        self.assertEqual((guard._state("ELTÉR", False), guard._kind("ELTÉR")),
                         ("open", "deviation"))
        self.assertEqual(guard._state("nem tér el", False), "met")
        self.assertEqual(guard._state("szintén teljesül", False), "met")

    def test_a_value_of_the_row_keeps_the_requirement_and_every_row_holds_a_state(self):
        # UC20 50/9 run 3: the plan's "meglevo_ertek" holds the standard; K11 "eltérés" in
        # the plan and the checklist, K14 "nem kötelező" (no state); K12 restates it
        plan = {"name": "Vállalás-tervezet",
                "columns": ["kerdes_azon", "kerdes", "allapot", "meglevo_ertek",
                            "kert_ertek", "elteres_leiras"],
                "labels": {"allapot": "Állapot", "kerdes": "Kérdés"},
                "rows": rows(
                    ("K09", "Jótállás legalább 24 hónap", "szintén teljesül",
                     "Standard vállalás: 24 hónap", "24 hónap", None),
                    ("K11", "85 db szállítása 8 héten belül", "eltérés",
                     "Standard vállalás: 100 db-ig 6 hét", "85 db, 8 hét",
                     "A standard 100 db-ig 6 hét"),
                    ("K12", "Hibaelhárítás a bejelentéstől számított 24 órán belül",
                     "eltérés", "Hibaelhárítás 24 órán belül", "24 óra", None),
                    ("K14", "Helyszíni kezelői oktatás", "nem kötelező",
                     "Standard vállalás: 1 alkalom, 4 óra", "", None))}
        checklist = {"name": "Beadási ellenőrzőlista",
                     "columns": ["kerdes_azon", "allapot", "teendo"],
                     "labels": {"allapot": "Állapot", "teendo": "Teendő"},
                     "rows": rows(("K09", "szintén teljesül", "Nincs teendő"),
                                  ("K11", "eltérés", "A standard 100 db-ig 6 hét"),
                                  ("K12", "eltérés", "SLA"),
                                  ("K14", "nem kötelező", None))}
        deviations = {"name": "Eltéréslista", "columns": ["kerdes_azon", "elteres"],
                      "labels": {}, "rows": rows(("K12", "48 óra a standard"))}
        tables = [plan, checklist, deviations]
        found = guard.cross_check(tables, texts=[], lang="Hungarian")
        final = self.final(tables, found)
        for name, position in (("Vállalás-tervezet", 2), ("Beadási ellenőrzőlista", 1)):
            states = {code: row[position] for code, row in final[name].items()}
            self.assertEqual(states["K11"], "szintén teljesül", name)
            self.assertEqual(states["K12"], "eltérés", name)
            self.assertIsNotNone(guard._state(states["K14"], False), name)
            self.assertIn("nem kötelező", states["K14"])
        self.assertIn("a rendszer számolta", final["Beadási ellenőrzőlista"]["K11"][2])
        self.assertEqual([item["code"] for item in found["additions"]], [])


if __name__ == "__main__":
    unittest.main()
