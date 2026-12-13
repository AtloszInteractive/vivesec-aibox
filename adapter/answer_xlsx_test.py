"""AJ6: a chat answer as a workbook (answer_xlsx.py)."""
import io
import re
import unittest
import zipfile

import answer_xlsx

ANSWER = """Íme az összesítés.

## Beszállítók

| Név | Összeg | Azonosító |
|---|---:|---|
| Alfa Kft. | 1250 | 007 |
| Béta Zrt. | 99,5 | 12 |

## Határidők

| Feladat | Határidő |
|---|---|
| Szerződés | 2026-12-31 |

Az adatok a mellékletből valók.
"""


def parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return {name: package.read(name).decode("utf-8") for name in package.namelist()
                if name.endswith(".xml")}


class AnswerXlsxTest(unittest.TestCase):
    def test_every_table_is_a_sheet_named_by_its_heading(self):
        data = answer_xlsx.render(ANSWER, title="Összesítés", lang="hu")
        self.assertEqual(data[:2], b"PK")
        book = parts(data)
        self.assertEqual(re.findall(r'<sheet name="([^"]+)"', book["xl/workbook.xml"]),
                         ["Beszállítók", "Határidők"])
        sheet = book["xl/worksheets/sheet1.xml"]
        self.assertIn("Alfa Kft.", sheet)
        self.assertIn("<v>1250</v>", sheet)       # a number is a number
        self.assertIn("007", sheet)               # an identifier stays text
        self.assertNotIn("Íme az összesítés", sheet)
        self.assertNotIn("<v>007</v>", sheet)

    def test_an_answer_without_a_table_is_one_plain_sheet(self):
        text = "A határidő péntek.\n\n- első pont\n- második pont"
        self.assertEqual(answer_xlsx.tables(text), 0)
        book = parts(answer_xlsx.render(text, lang="en"))
        self.assertIn('name="Answer"', book["xl/workbook.xml"])
        self.assertIn("második pont", book["xl/worksheets/sheet1.xml"])

    def test_tables_are_counted(self):
        self.assertEqual(answer_xlsx.tables(ANSWER), 2)


if __name__ == "__main__":
    unittest.main()
