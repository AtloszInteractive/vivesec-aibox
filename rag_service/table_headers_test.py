"""The header lines of a scope's tables (R-M6): sheet names and column labels,
never a data row, only what the caller may see, nothing for an empty scope.

    VIVESEC_BACKEND=fallback python -m unittest table_headers_test
"""
import io
import os
import sys
import unittest

os.environ.setdefault("VIVESEC_BACKEND", "fallback")

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poc"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import store  # noqa: E402

CORPUS = "ops-1111"
OTHER = "hr-2222"
ROOT = "/storage/drives/ops"
HR_ONLY = {"restricted": True, "allow": ["group:hr"], "deny": [], "classification": 1}


def caller(*principals):
    return {"principals": ["everyone"] + list(principals), "clearance": 1,
            "membership_known": True, "default_classification": 1}


def workbook():
    import openpyxl
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Termelés"
    sheet.append(["Gép", "Műszak", "Selejt"])
    sheet.append(["GEP-1", 1, 4])
    second = book.create_sheet("Állásidő")
    second.append(["Gép", "Perc"])
    second.append(["GEP-1", 35])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class JsonTableHeadersTest(unittest.TestCase):
    def make_store(self):
        return store.RagStore()

    def setUp(self):
        self.store = self.make_store()
        self.ingest(CORPUS, ROOT + "/export.csv", "Szamla;Osszeg\nSZ-1;1200\nSZ-2;800\n")
        self.ingest(CORPUS, ROOT + "/termeles.xlsx", workbook())
        self.ingest(CORPUS, ROOT + "/hr/berek.csv", "Nev;Ber\nKiss Anna;900\n", HR_ONLY)
        self.ingest(CORPUS, ROOT + "/jegyzet.txt", "Columns: not a table\n")
        self.ingest(OTHER, "/storage/drives/hr/lista.csv", "Nev;Osztaly\nNagy Bela;IT\n")

    def ingest(self, corpus_id, path, content, acl=None):
        raw = content if isinstance(content, bytes) else content.encode("utf-8")
        self.store.ingest_content(corpus_id, "default", path, path.rsplit("/", 1)[-1], raw,
                                  {"size": len(raw), "acl": acl})

    def headers(self, scope, who=None, **kw):
        documents, truncated = self.store.table_headers(scope, who, **kw)
        return {d["path"]: d["headers"] for d in documents}, truncated

    def test_the_sheet_names_and_column_labels_of_the_visible_tables(self):
        found, truncated = self.headers([CORPUS], caller("user:lars"))
        self.assertFalse(truncated)
        self.assertEqual(sorted(found), [ROOT + "/export.csv", ROOT + "/termeles.xlsx"])
        self.assertEqual(found[ROOT + "/export.csv"], "Columns: Szamla | Osszeg")
        self.assertEqual(found[ROOT + "/termeles.xlsx"].split("\n"), [
            "Sheet: Termelés", "Columns: Gép | Műszak | Selejt", "Sheet: Állásidő",
            "Columns: Gép | Perc"])
        # No data row ever.
        self.assertTrue(all("GEP-1" not in text and "1200" not in text
                            for text in found.values()))
        found, _ = self.headers([CORPUS], caller("group:hr"))
        self.assertIn(ROOT + "/hr/berek.csv", found)

    def test_an_empty_scope_has_none_and_the_limit_is_said(self):
        self.assertEqual(self.headers([]), ({}, False))
        found, truncated = self.headers([CORPUS, OTHER], limit=2)
        self.assertEqual((len(found), truncated), (2, True))
        found, _ = self.headers([OTHER])
        self.assertEqual(list(found), ["/storage/drives/hr/lista.csv"])


class SqliteTableHeadersTest(JsonTableHeadersTest):
    def make_store(self):
        import sqlite_store
        result = sqlite_store.SqliteVecStore()
        self.addCleanup(result._conn.close)
        return result


if __name__ == "__main__":
    unittest.main()
