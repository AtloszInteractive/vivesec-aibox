import unittest

import company_names
import document_fields

# A data processing agreement as the PDF extraction gives it: a blank line after every
# line it broke, the spaces doubled.
PDF = (
    "ADATFELDOLGOZÓI SZERZŐDÉS\n\nSzerződésszám: AFSZ-2026/04\n\namely  létrejött  egyrészről  a  "
    "Mintavállalat  Kft.  (székhely:  1111  Budapest,  Minta  utca  1.,  adószám:\n\n"
    "11111111-2-41)  mint  Adatkezelő,  másrészről  Bakonyi  Könyvelő  és  Tanácsadó  Korlátolt  "
    "Felelősségű\n\nTársaság  (székhely:  8200  Veszprém,  Fő  utca  7.,  adószám:  45678901-2-19)  "
    "mint  Adatfeldolgozó  között  az\n\nalábbi feltételekkel.\n\n1.  A  szerződés  tárgya.  Az  "
    "Adatfeldolgozó  az  Adatkezelő  megbízásából  személyes  adatokat  kezel.  Az\n\nadatkezelés "
    "célja: könyvelés és adóbevallás.\n\n2.  A  kezelt  adatok  köre.  Az  Adatfeldolgozó  a  "
    "következő  személyes  adatokat  kezeli:  név,  számlázási  cím,\n\nadószám.\n\n3. Időtartam. "
    "A szerződés határozatlan időre jön létre, 60 napos felmondási idővel.\n\n4.  Adatvédelmi  "
    "incidens.  Az  Adatfeldolgozó  az  incidenst  legkésőbb  24  órán  belül  bejelenti.\n\n"
    "Kelt: Budapest, 2026. március 6.")
DOCX = (
    "DATA PROCESSING AGREEMENT\nAgreement no.: DPA-2026/03\nThis agreement is made between "
    "Sample Company Ltd. (registered office: 1 Sample Street, 1111 Budapest, tax number: "
    "11111111-2-41) as Controller, and Életerő Occupational Health Ltd. (registered office: 6 "
    "Main Street, 8200 Veszprém, tax number: 34567890-2-42) as Processor, on the following "
    "terms.\n1. Subject. The Processor processes personal data on behalf of the Controller. "
    "The purpose of the processing: occupational fitness examinations.\n2. Personal data. The "
    "Processor processes the following personal data: name, date of birth, health data (the "
    "result of the fitness examination).\n3. Term. The agreement is concluded for an "
    "indefinite term, with a notice period of 60 days.")


def fields(text, pdf=False):
    return {(party, label): value for party, label, value, _, _ in
            document_fields.fields(text, pdf)}


class FieldsTest(unittest.TestCase):
    """AL5 (.69): the agreements' tax number, purpose and data categories."""

    def test_each_value_carries_the_heading_of_its_point(self):
        headings = {label: heading for _, label, _, heading, _ in
                    document_fields.fields(PDF, pdf=True)}
        self.assertEqual(
            headings["Az Adatfeldolgozó a következő személyes adatokat kezeli"],
            "A kezelt adatok köre")
        self.assertEqual(headings["Az adatkezelés célja"], "A szerződés tárgya")
        self.assertEqual(headings["Szerződésszám"], "ADATFELDOLGOZÓI SZERZŐDÉS")
        # a short sentence on a line of its own is no heading
        found = document_fields.fields("Ez itt egy rövid mondat.\nTárgy: x\nCél: y")
        self.assertEqual({heading for _, _, _, heading, _ in found}, {""})

    def test_a_pdf_agreement_gives_each_party_its_own_fields(self):
        found = fields(PDF, pdf=True)
        full = "Bakonyi Könyvelő és Tanácsadó Korlátolt Felelősségű Társaság"
        self.assertEqual(found[("Mintavállalat Kft.", "adószám")], "11111111-2-41")
        self.assertEqual(found[(full, "adószám")], "45678901-2-19")
        self.assertEqual(found[(full, "székhely")], "8200 Veszprém, Fő utca 7")
        self.assertEqual(found[("", "Az adatkezelés célja")], "könyvelés és adóbevallás")
        self.assertEqual(
            found[("", "Az Adatfeldolgozó a következő személyes adatokat kezeli")],
            "név, számlázási cím, adószám")
        self.assertEqual(found[("", "Szerződésszám")], "AFSZ-2026/04")

    def test_no_field_holds_another_sentence(self):
        values = set(fields(PDF, pdf=True).values()) | set(fields(DOCX).values())
        self.assertFalse(any("felmondási" in value or "notice period" in value or
                             "24" in value for value in values))

    def test_a_list_with_a_parenthesis_stays_whole_in_english(self):
        found = fields(DOCX)
        self.assertEqual(found[("Életerő Occupational Health Ltd.", "tax number")],
                         "34567890-2-42")
        self.assertEqual(found[("", "The purpose of the processing")],
                         "occupational fitness examinations")
        self.assertEqual(
            found[("", "The Processor processes the following personal data")],
            "name, date of birth, health data (the result of the fitness examination)")
        purpose = next(row for row in document_fields.fields(DOCX)
                       if row[1] == "The purpose of the processing")
        self.assertEqual(purpose[3], "Subject")
        self.assertEqual(purpose[2], "occupational fitness examinations")

    def test_times_links_and_documents_with_one_field_give_none(self):
        self.assertEqual(document_fields.fields("Ülés 10:30-kor, lásd https://example.com."),
                         [])
        self.assertEqual(document_fields.rows([("a.docx", "Tárgy: egyetlen mező.")]), [])
        rows = document_fields.rows([("b.pdf", PDF)])
        self.assertTrue(all(row[0] == "b.pdf" for row in rows))
        # one document alone: its own party cannot be told from the controller
        self.assertIsNone(next(row for row in rows if row[2] == "Az adatkezelés célja")[1])

    def test_a_field_naming_no_company_takes_the_documents_own_party(self):
        other = PDF.replace("Bakonyi  Könyvelő  és  Tanácsadó  Korlátolt  Felelősségű\n\n"
                            "Társaság", "Sebespostás  Kft.").replace("45678901-2-19",
                                                                      "12345678-2-13")
        rows = document_fields.rows([("a.pdf", PDF), ("b.pdf", other)])
        purposes = {row[0]: row[1] for row in rows if row[2] == "Az adatkezelés célja"}
        self.assertEqual(purposes, {
            "a.pdf": "Bakonyi Könyvelő és Tanácsadó Korlátolt Felelősségű Társaság",
            "b.pdf": "Sebespostás Kft."})
        taxes = {(row[0], row[1]) for row in rows if row[2] == "adószám"}
        self.assertIn(("b.pdf", "Mintavállalat Kft."), taxes)
        headers, records = document_fields.records(rows)
        self.assertIn("adószám", headers)
        self.assertIn("Az adatkezelés célja", headers)
        record = next(row for row in records if row[:2] == ["b.pdf", "Sebespostás Kft."])
        self.assertEqual([record[headers.index("adószám")],
                          record[headers.index("Az adatkezelés célja")]],
                         ["12345678-2-13", "könyvelés és adóbevallás"])
        controller = next(row for row in records if row[:2] == ["b.pdf", "Mintavállalat Kft."])
        self.assertEqual([controller[headers.index("adószám")],
                          controller[headers.index("Az adatkezelés célja")]],
                         ["11111111-2-41", None])
        self.assertEqual(record[2:7], [
            "sebespostas", "AFSZ-2026/04", "12345678213",
            "könyvelés és adóbevallás",
            "név, számlázási cím, adószám"])
        self.assertEqual(record[headers.index("is_own_party")], 1)
        self.assertEqual(controller[headers.index("is_own_party")], 0)

    def test_a_pdf_header_field_keeps_its_party_and_not_the_next_heading(self):
        text = ("Mintavállalat Kft.\n7400 Kaposvár, Füredi út 120. | Adószám: "
                "11111111-2-41\n\nAdatfeldolgozói szerződés\nAzonosító: DPA-1")
        found = document_fields.fields(text, pdf=True)
        tax = next(row for row in found if document_fields._fold(row[1]) == "adoszam")
        self.assertEqual(tax[1:3], ("Adószám", "11111111-2-41"))
        self.assertEqual(company_names.key(tax[0]), "mintavallalat")

    def test_tax_identifier_is_not_a_document_identifier(self):
        rows = [
            ["a.docx", "Mintavállalat Kft.", "Adóazonosító jel", "12345678-2-41", "", ""],
            ["a.docx", "Mintavállalat Kft.", "Azonosító", "DPA-1", "", ""],
        ]
        headers, records = document_fields.records(rows)
        record = records[0]
        self.assertEqual(record[headers.index("identifier")], "DPA-1")
        self.assertEqual(record[headers.index("tax_key")], "12345678241")
        self.assertEqual(record[headers.index("is_own_party")], 1)

    def test_records_prompt_describes_own_party_as_a_heuristic(self):
        prompt = "\n".join(document_fields.prompt_lines("document_fields",
                                                       "document_records"))
        self.assertIn("a heuristic", prompt)
        self.assertIn("not a verified processor role", prompt)
        self.assertNotIn("the document's processor, not the controller", prompt)


if __name__ == "__main__":
    unittest.main()
