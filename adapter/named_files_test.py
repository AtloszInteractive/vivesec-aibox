"""Unit tests for named_files.resolve — the cases seen on aibox-02 (2026-09-20)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import named_files  # noqa: E402
from meta import MetaMirror  # noqa: E402
import llm  # noqa: E402

IMI = "/storage/drives/Imi"
NORBI = "/storage/drives/Norbi"
XXL = "/storage/drives/XXL AI Drive"
SUMMIT = IMI + "/Kiállítási excelek/AI SUMMIT nevek.xlsx"
SIOFOK = IMI + "/Kiállítási excelek/Kórházszöv_konf_2026_Siófok.xlsx"
TESZT = NORBI + "/XLSX/TESZT.xlsx"
PLAYBOOK = XXL + "/ViVeSec_AI_Summit_Stand_Sales_Playbook_HU.docx"
VIDEO = XXL + "/UpHome_videolinkek.xlsx"
VIDEO2 = "/storage/drives/UpHome/Videós bemutató anyagok/UpHome_videolinkek.xlsx"


def mirror():
    m = MetaMirror()
    for d in (IMI, NORBI, XXL, "/storage/drives/UpHome"):
        m.upsert(d, False, None, None)
    for f in (SUMMIT, SIOFOK, TESZT, PLAYBOOK, VIDEO, VIDEO2):
        m.upsert(f, True, 1, 10)
    return m


ROOTS = [IMI, NORBI, XXL, "/storage/drives/UpHome"]


def resolve(q, roots=ROOTS):
    return named_files.resolve(mirror(), roots, q, fallback=llm.source_files(q))


class NamedFilesTest(unittest.TestCase):
    def test_space_in_filename_resolves_to_full_path(self):
        # The regex alone yields "nevek.xlsx", which matches nothing.
        self.assertEqual(llm.source_files("mit tartalmaz az AI SUMMIT nevek.xlsx"),
                         ["nevek.xlsx"])
        self.assertEqual(resolve("mit tartalmaz az AI SUMMIT nevek.xlsx"), [SUMMIT])

    def test_case_insensitive_and_extension_as_word(self):
        self.assertEqual(resolve("milyen adatokat tartalmaz a teszt xlsx?"), [TESZT])
        self.assertEqual(resolve("Mit tartalmaz a Teszt.XLSX fájl?"), [TESZT])

    def test_accented_name_with_underscores(self):
        self.assertEqual(resolve("foglald össze: Kórházszöv_konf_2026_Siófok.xlsx"),
                         [SIOFOK])

    def test_word_boundaries_prevent_partial_matches(self):
        # "ateszt.xlsx" is not TESZT.xlsx; "teszt" alone (no extension) is not a file.
        self.assertEqual(resolve("mi van az ateszt.xlsx fájlban?"), ["ateszt.xlsx"])
        self.assertEqual(resolve("ez csak egy teszt kérdés"), [])

    def test_same_basename_in_two_drives_returns_both(self):
        self.assertEqual(sorted(resolve("nyisd meg az UpHome_videolinkek.xlsx-et")),
                         sorted([VIDEO, VIDEO2]))

    def test_scope_limits_the_lookup(self):
        self.assertEqual(resolve("mit tartalmaz a TESZT.xlsx", roots=[IMI]),
                         ["TESZT.xlsx"])  # unresolved -> regex fallback kept

    def test_no_filename_means_no_filter(self):
        self.assertEqual(resolve("kik szerepelnek az AI Summit névlistában?"), [])

    def test_unknown_regex_name_kept_as_fallback(self):
        self.assertEqual(resolve("mi áll a szerződés_v3.pdf-ben?"), ["szerződés_v3.pdf"])

    def test_longest_basename_first(self):
        m = mirror()
        m.upsert(IMI + "/report v2.xlsx", True, 1, 1)
        m.upsert(IMI + "/Q1 report v2.xlsx", True, 1, 1)
        out = named_files.resolve(m, [IMI], "nézd meg a Q1 report v2.xlsx fájlt",
                                  fallback=llm.source_files("Q1 report v2.xlsx"))
        self.assertEqual(out[0], IMI + "/Q1 report v2.xlsx")
        self.assertIn(IMI + "/report v2.xlsx", out)

    def test_cap(self):
        m = MetaMirror()
        m.upsert(IMI, False, None, None)
        names = ["file%02d.pdf" % i for i in range(30)]
        for n in names:
            m.upsert(IMI + "/" + n, True, 1, 1)
        q = " ".join(names)
        self.assertEqual(len(named_files.resolve(m, [IMI], q)), named_files.MAX_FILES)


class NamedFoldersTest(unittest.TestCase):
    ROOT = "/storage/drives/cases"
    FILES = [ROOT + "/01_Konyveles/UC02_hatas/valtozasok.xlsx",
             ROOT + "/09_Irodai_sablonok/jegyzokonyv.docx",
             ROOT + "/Sales/2026/riport.xlsx", ROOT + "/Szerződések/keret.docx"]

    def folders(self, question):
        return named_files.folders(question, [self.ROOT], self.FILES)

    def test_a_distinctive_name_is_named_as_written_or_with_spaces(self):
        self.assertEqual(self.folders("Foglald össze a 09_Irodai_sablonok-ban lévő fájlokat"),
                         [self.ROOT + "/09_Irodai_sablonok"])
        self.assertEqual(self.folders("tables from 09 irodai sablonok please"),
                         [self.ROOT + "/09_Irodai_sablonok"])

    def test_an_everyday_word_needs_a_folder_word_next_to_it(self):
        self.assertEqual(self.folders("Make a sales report for 2026"), [])
        self.assertEqual(self.folders("Make a report from the Sales folder"),
                         [self.ROOT + "/Sales"])
        self.assertEqual(self.folders("a szerzodesek mappában lévő keretek listája"),
                         [self.ROOT + "/Szerződések"])

    def test_the_innermost_named_folder_wins(self):
        self.assertEqual(self.folders("a Sales mappa 2026 almappája"),
                         [self.ROOT + "/Sales/2026"])

    def test_a_named_file_does_not_name_its_folder(self):
        self.assertEqual(self.folders("nézd meg a UC02_hatas_v2.xlsx fájlt"), [])
        self.assertEqual(self.folders("a UC02_hatas mappa változásai"),
                         [self.ROOT + "/01_Konyveles/UC02_hatas"])

    def test_the_drive_root_is_never_a_named_folder(self):
        self.assertEqual(self.folders("everything in cases folder"), [])


class TypoFoldersTest(unittest.TestCase):
    """42/6 (AE13): a folder name with one typo'd word narrows as the name does."""
    ROOT = "/storage/drives/albi"
    OFFERS = ROOT + "/Albi ADM/ADM 2021/Árak/Árajánlatok"
    FILES = [OFFERS + "/ajanlat_01.pdf", OFFERS + "/ajanlat_02.pdf",
        ROOT + "/Albi ADM/ADM 2021/Árak/arlista.xlsx",
        ROOT + "/Albi ADM/Szamlak/szamla.pdf", ROOT + "/Forgalmak/Villas/forgalom.xlsx"]

    def readings(self, question, files=None):
        return named_files.folder_readings(question, [self.ROOT], files or self.FILES)

    def test_a_typo_next_to_a_folder_word_names_the_folder(self):
        for question in ("Sorold fel az Árajánaltok mappában lévő ajánlatokat",
                         "sorold fel az arajanaltok mappaban levo ajanlatokat",
                         "list the offers in the Arajanlatk folder"):
            out = self.readings(question)
            self.assertEqual(out["folders"], [self.OFFERS], question)
            self.assertEqual([f for f, _ in out["typos"]], [self.OFFERS])
        self.assertEqual(self.readings("az Árajánaltok mappában")["typos"],
                         [(self.OFFERS, "Árajánaltok")])

    def test_a_step_of_a_written_path_names_the_folder(self):
        self.assertEqual(self.readings("mi van az Arak/Arajanaltok alatt?")["folders"],
                         [self.OFFERS])
        self.assertEqual(self.readings("mi van az Arak/Arajanlatok alatt?")["folders"],
                         [self.OFFERS])
        self.assertEqual(self.readings("mi van az Arak/Arajanlatok alatt?")["typos"], [])

    def test_a_typo_with_an_ending_and_in_a_name_of_several_words(self):
        self.assertEqual(self.readings("az Arajanlatk mappaban")["folders"], [self.OFFERS])
        files = self.FILES + [self.ROOT + "/Albi ADM/Bejovo szamlak/x.pdf"]
        self.assertEqual(self.readings("a bejovo szamlk mappa", files)["folders"],
                         [self.ROOT + "/Albi ADM/Bejovo szamlak"])
        self.assertEqual(self.readings("a Vilasnal mappa fájljai")["folders"],
                         [self.ROOT + "/Forgalmak/Villas"])

    def test_without_a_folder_word_a_typo_names_nothing(self):
        self.assertEqual(self.readings("Mennyi a Vilas forgalma?")["folders"], [])

    def test_a_name_written_as_it_is_wins_over_a_typo_reading(self):
        files = self.FILES + [self.ROOT + "/Vilas/x.pdf"]
        out = self.readings("a Vilas mappa", files)
        self.assertEqual(out, {"folders": [self.ROOT + "/Vilas"], "typos": []})

    def test_two_names_one_typo_away_name_neither(self):
        files = [self.ROOT + "/Villas/a.pdf", self.ROOT + "/Vilmas/b.pdf"]
        self.assertEqual(self.readings("a Vilas mappa", files),
                         {"folders": [], "typos": []})

    def test_another_ending_or_a_short_name_is_no_typo(self):
        files = [self.ROOT + "/Ajanlat/a.pdf", self.ROOT + "/Arak/b.pdf"]
        self.assertEqual(self.readings("az ajanlata mappa", files)["folders"], [])
        self.assertEqual(self.readings("az Arrak mappa", files)["folders"], [])


class FolderNoteTest(unittest.TestCase):
    """42/6 (AE13): the line under the answer about the folder the question names."""
    ROOT = TypoFoldersTest.ROOT

    def test_the_name_next_to_a_folder_word(self):
        for question, name in (("Sorold fel az Árajánlatk mappában lévő ajánlatokat",
                                "Árajánlatk"),
                               ("list the files in the 'offers' folder", "offers"),
                               ("mi van a Szerzodesek mappaban?", "Szerzodesek")):
            self.assertEqual(named_files.unnamed_folder(question), name, question)
        for question in ("mi van a mappában?", "Mappa: mi van benne?",
                         "Mennyi a Villas forgalma?", "az ADM 2021 mappa"):
            self.assertIsNone(named_files.unnamed_folder(question), question)

    def test_the_notes_name_the_typed_and_the_read_folder(self):
        typos = [(TypoFoldersTest.OFFERS, "Árajánaltok")]
        hu = named_files.typo_note("Hungarian", typos, [self.ROOT])
        self.assertIn("„Árajánaltok”", hu)
        self.assertIn("„Albi ADM/ADM 2021/Árak/Árajánlatok”", hu)
        self.assertEqual(named_files.typo_note("Hungarian", [], [self.ROOT]), "")
        self.assertIn("\"Arajanlatk\"", named_files.unknown_note("Klingon", "Arajanlatk"))


if __name__ == "__main__":
    unittest.main()
