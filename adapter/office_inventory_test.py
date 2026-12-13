"""R-K3: the file inventory answers questions about the files themselves, over
the whole selection, without a model."""
import time
import unittest

import office_inventory as inv

ROOT = "/drives/sales"


def entries(count, folder=ROOT + "/2021", ext="pdf", size=1000):
    return [{"path": "%s/q_%03d.%s" % (folder, i, ext), "size": size, "mtime": 1700000000000}
            for i in range(count)]


class AskTest(unittest.TestCase):
    def test_questions_about_the_files_themselves(self):
        cases = [
            ("Hány PDF van a mappában?", inv.COUNT, [".pdf"], False),
            ("hány PDF-et találsz a 2021-es mappában?", inv.COUNT, [".pdf"], False),
            ("Melyik mappában mennyi fájl van?", inv.COUNT, [], True),
            ("Mappánként hány Excel van?", inv.COUNT, [".xlsx", ".xlsm", ".xls"], True),
            ("Listázd ki a 2021 mappa fájljait", inv.LIST, [], False),
            ("Milyen fájlok vannak a mappában?", inv.LIST, [], False),
            ("a PDF-ek száma?", inv.COUNT, [".pdf"], False),
            ("How many files are in the Sales folder?", inv.COUNT, [], False),
            ("Wie viele PDF-Dateien gibt es pro Ordner?", inv.COUNT, [".pdf"], True),
            ("Hvor mange filer er der?", inv.COUNT, [], False),
        ]
        for query, kind, types, by_folder in cases:
            with self.subTest(query=query):
                self.assertEqual(inv.ask(query),
                                 {"kind": kind, "types": types, "by_folder": by_folder})

    def test_questions_that_need_the_content_are_not_inventory(self):
        for query in ("Hány árajánlat van és mennyi a bruttó összeg?",
                      "Hány fájlban szerepel a Bramac?",
                      "Melyik dokumentumban van a határidő?",
                      "Which files mention the lease?",
                      "How many pages do the PDFs have?",
                      "Összesítsd a költséget csoportonként",
                      "Who signed the lease?"):
            with self.subTest(query=query):
                self.assertIsNone(inv.ask(query))

    def test_a_folder_named_like_sales_is_not_a_content_word(self):
        self.assertEqual(inv.ask("Hány fájl van az Értékesítés mappában?")["kind"], inv.COUNT)


class AnswerTest(unittest.TestCase):
    def test_every_file_is_counted_past_any_task_limit(self):
        files = entries(292) + entries(3, ROOT + "/2021/xls", "xlsx")
        text = inv.answer(inv.ask("Hány PDF van?"), files, [{"path": "x", "reason": "hidden"}],
                          [ROOT + "/2021"], [ROOT], "hu")
        self.assertIn("Összesen: **292** fájl", text)
        self.assertIn("Kérdezett fájltípus: PDF", text)
        self.assertIn("Hely: sales/2021", text)
        self.assertIn("(1 kihagyva)", text)
        self.assertNotIn("XLSX", text)

    def test_the_breakdown_and_the_list(self):
        files = entries(260, ROOT + "/a") + entries(60, ROOT + "/b", "csv")
        text = inv.answer(inv.ask("Listázd a fájlokat mappánként"), files, [], [ROOT],
                          [ROOT], "en")
        self.assertIn("- sales/a: **260** (PDF 260)", text)
        self.assertIn("- sales/b: **60** (CSV 60)", text)
        self.assertIn("- sales/b/q_039.csv", text)
        self.assertNotIn("q_040.csv", text)       # past the list limit of a chat answer
        self.assertIn("… and 20 more file(s)", text)

    def test_nothing_found_is_said(self):
        text = inv.answer(inv.ask("Wie viele PDF-Dateien gibt es?"), entries(3, ext="csv"), [],
                          [ROOT], [ROOT], "de")
        self.assertIn("Insgesamt: **0** Datei(en)", text)
        self.assertIn("Hier gibt es keine solche Datei.", text)


class ResultTest(unittest.TestCase):
    def test_the_task_result_has_every_file_in_its_tables(self):
        files = entries(250, ROOT + "/a") + entries(12, ROOT + "/b", "csv")
        result = inv.result("Hány PDF van?", files, [], [ROOT], "hu", types=[".pdf"])
        self.assertEqual((result["status"], result["model_calls"]), ("done", []))
        by_folder, listing = result["tables"]
        self.assertEqual(by_folder["rows"], [["sales/a", "PDF", 250, 0.238]])
        self.assertEqual(len(listing["rows"]), 250)
        self.assertEqual(listing["columns"], ["Mappa", "Fájl", "Típus", "Méret (MB)",
                                              "Módosítva"])
        # The modification date is the box's local date (TZ), not UTC's.
        self.assertEqual(listing["rows"][0][4], time.strftime("%Y-%m-%d", time.localtime(1700000000)))


if __name__ == "__main__":
    unittest.main()
