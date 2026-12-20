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

    def test_register_comparison_finds_only_real_gaps_and_field_differences(self):
        headers = [
            "#", "Adatfeldolgozó", "Adószám", "Adatkezelési cél",
            "Érintett adatkategóriák", "Szerződés / megrendelés",
        ]
        register = [
            [1, "Bakonyi Informatika Kft.", "26481357-2-19", "IT operations",
             "name, email, username", "SZ-2023-011"],
            [2, "Életerő Foglalkozás-egészségügyi Bt.", "22468024-1-14", "occupational health",
             "name, telephone, email", "SZ-2024-019"],
            [3, "Sebespostás Futárszolgálat Kft.", "27531864-2-14", "delivery",
             "name, address", "SZ-2024-031"],
            [4, "Balatoni Biztonságtechnika Zrt.", "24680135 2 14", "video surveillance",
             "camera image", "SZ-2022-015"],
        ]
        fixed = document_fields.RECORD_FIXED_COLUMNS
        records = [
            ["bakonyi.docx", "Bakonyi Informatikai Szolgáltató Korlátolt Felelősségű "
             "Társaság", "bakonyiinformatikaiszolgaltato", "SZ-2023-011",
             "26481357219", "IT operations", "name, email, username", 1],
            ["eletero.docx", "Életerő Foglalkozás-egészségügyi Bt.",
             "eleterofoglalkozasegeszsegugyi", "SZ-2024-019", "22468024114",
             "occupational health", "name, date of birth, health data", 1],
            ["balatoni.pdf", "Balatoni Biztonságtechnika Zrt.",
             "balatonibiztonsagtechnika", "SZ-2022-015", "24680135214",
             "video surveillance", "camera image", 1],
            ["felhober.pdf", "FelhőBér Számfejtő Kft.", "felhoberszamfejto",
             "SZ-2025-014", "29753186241", "cloud payroll", "name, TAJ, bank account", 1],
        ]
        found, _ = document_fields.record_discrepancies(
            [("register.xlsx", headers, register)], fixed, records)
        self.assertEqual(
            [(item["kind"], item["party"]) for item in found],
            [("field_mismatch", "Életerő Foglalkozás-egészségügyi Bt."),
             ("missing_document", "Sebespostás Futárszolgálat Kft."),
             ("missing_register", "FelhőBér Számfejtő Kft.")])
        self.assertEqual(found[0]["fields"], ["data_categories"])

    def test_register_comparison_checks_missing_and_false_model_findings(self):
        headers = ["Adatfeldolgozó", "Adószám", "Adatkezelési cél",
                   "Érintett adatkategóriák", "Szerződés"]
        register = [
            ["Bakonyi Informatika Kft.", "26481357-2-19", "IT",
             "name, email", "SZ-2023-011"],
            ["Sebespostás Futárszolgálat Kft.", "27531864-2-14", "delivery",
             "name, address", "SZ-2024-031"],
        ]
        records = [
            ["bakonyi.docx", "Bakonyi Informatikai Szolgáltató Korlátolt Felelősségű "
             "Társaság", "bakonyiinformatikaiszolgaltato", "SZ-2023-011",
             "26481357219", "IT", "name, email", 1],
            ["felhober.pdf", "FelhőBér Számfejtő Kft.", "felhoberszamfejto",
             "SZ-2025-014", "29753186241", "payroll", "name, TAJ, bank account", 1],
        ]
        outputs = [{"name": "Differences", "rows": [[
            "Sebespostás Futárszolgálat Kft. (SZ-2024-031): no contract document"
        ], [
            "FelhőBér Számfejtő Kft. (SZ-2025-014): missing from the register"
        ]]}]
        args = (
            "Compare the processor register with the agreements and list discrepancies.",
            [("register.xlsx", headers, register)],
            document_fields.RECORD_FIXED_COLUMNS, records, outputs)
        self.assertEqual(document_fields.result_findings(*args), [])

        outputs[0]["rows"].append([
            "Bakonyi Informatika Kft. (SZ-2023-011): missing contract document"])
        findings = document_fields.result_findings(*args)
        self.assertEqual([item["kind"] for item in findings], ["false_discrepancy"])

        outputs[0]["rows"] = outputs[0]["rows"][:1]
        self.assertEqual(
            [item["kind"] for item in document_fields.result_findings(*args)],
            ["missing_discrepancy"])


    def test_english_labels_pair_real_o7_identifiers_before_name_variants(self):
        headers = ["Processor", "Tax number", "Processing purpose",
                   "Categories of personal data", "Agreement no."]
        register = [
            ["Bakonyi Informatika Kft.", "26481357-2-19", "IT operations",
             "employees' names, email, usernames", "SZ-2023-011"],
            ["Pannon Könyvelőiroda Bt.", "21357913-1-14", "accounting",
             "partners' names, addresses, tax IDs, bank accounts", "SZ-2022-004"],
            ["Életerő Foglalkozás-egészségügyi Bt.", "22468024-1-14", "health service",
             "employees' names, phone, email", "SZ-2024-019"],
            ["Kapos-Web Marketing Kft.", "28642975-2-14", "newsletter",
             "subscribers' names, email", "MR-2025-007"],
            ["Balatoni Biztonságtechnika Zrt.", "24680135-2-14", "video surveillance",
             "entry images", "SZ-2022-015"],
            ["Dráva Iratmegsemmisítő Kft.", "23579146-2-14", "document destruction",
             "personal data in destroyed files", "SZ-2023-027"],
        ]
        records = [
            ["bakonyi.docx", "Bakonyi Informatikai Szolgáltató Limited Liability Company",
             "bakonyiinformatikaiszolgaltato", "SZ-2023-011", "26481357219",
             "IT operations", "employees' names, email, usernames", 1],
            ["pannon.pdf", "Pannon Bookkeeping Bt.", "pannonbookkeeping",
             "SZ-2022-004", "21357913114", "accounting",
             "partners' names, addresses, tax IDs, bank accounts", 1],
            ["eletero.docx", "Életerő Occupational Health Bt.", "eleterooccupationalhealth",
             "SZ-2024-019", "22468024114", "health service",
             "name, date of birth, health examination data", 1],
            ["kaposweb.pdf", "Kapos-Web Marketing Kft.", "kaposwebmarketing",
             "MR-2025-007", "28642975214", "newsletter",
             "subscribers' names, email", 1],
            ["balatoni.pdf", "Balatoni Security Technology Zrt.", "balatonisecuritytechnology",
             "SZ-2022-015", "24680135214", "video surveillance", "entry images", 1],
            ["drava.docx", "Dráva Document Destruction Kft.", "dravadocumentdestruction",
             "SZ-2023-027", "23579146214", "document destruction",
             "personal data in destroyed files", 1],
        ]
        expected, pairs = document_fields.record_discrepancies(
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records)
        self.assertEqual(len(pairs), 6)
        self.assertEqual([(item["kind"], item["party"], item["fields"]) for item in expected],
                         [("field_mismatch", "Életerő Foglalkozás-egészségügyi Bt.",
                           ["data_categories"])])

        # One identifier column may be absent; tax pairs first, and no identifier at all
        # falls back to the normalized company key instead of manufacturing a gap.
        partial_headers = ["Processor", "Tax number", "Personal data categories"]
        partial_register = [["Bakonyi Informatika Kft.", "26481357-2-19", "name, email"],
                            ["Dráva Iratmegsemmisítő Kft.", None, "personal data"]]
        partial_records = [[*records[0][0:6], "name, email", records[0][7]], [records[5][0], "Dráva Iratmegsemmisítő Kft.", "dravairatmegsemmisito", None,
                                        None, None, "personal data", 1]]
        partial, partial_pairs = document_fields.record_discrepancies(
            [("partial.xlsx", partial_headers, partial_register)],
            document_fields.RECORD_FIXED_COLUMNS, partial_records)
        self.assertEqual(partial, [])
        self.assertEqual(len(partial_pairs), 2)

    def test_false_o7_missing_rows_are_mended_but_category_mismatch_is_kept(self):
        headers = ["Adatfeldolgozó", "Adószám", "Adatkezelési cél",
                   "Érintett adatkategóriák", "Szerződés"]
        register = [
            ["Bakonyi Informatika Kft.", "26481357-2-19", "IT", "name, email", "SZ-2023-011"],
            ["Pannon Könyvelőiroda Bt.", "21357913-1-14", "books", "bank account", "SZ-2022-004"],
            ["Életerő Foglalkozás-egészségügyi Bt.", "22468024-1-14", "health",
             "name, telephone, email", "SZ-2024-019"],
            ["Balatoni Biztonságtechnika Zrt.", "24680135-2-14", "video",
             "camera image", "SZ-2022-015"],
            ["Dráva Iratmegsemmisítő Kft.", "23579146-2-14", "documents",
             "personal data", "SZ-2023-027"],
            ["Sebespostás Futárszolgálat Kft.", "27531864-2-14", "delivery",
             "address", "SZ-2024-031"],
        ]
        records = [
            ["bakonyi.docx", "Bakonyi Informatikai Szolgáltató Korlátolt Felelősségű Társaság",
             "bakonyiinformatikaiszolgaltato", "SZ-2023-011", "26481357219", "IT",
             "name, email", 1],
            ["pannon.pdf", "Pannon Könyvelőiroda Bt.", "pannonkonyveloiroda", "SZ-2022-004",
             "21357913114", "books", "bank account", 1],
            ["eletero.docx", "Életerő Foglalkozás-egészségügyi Bt.", "eleterofoglalkozasegeszsegugyi",
             "SZ-2024-019", "22468024114", "health",
             "name, date of birth, health data", 1],
            ["balatoni.pdf", "Balatoni Biztonságtechnika Zrt.", "balatonibiztonsagtechnika",
             "SZ-2022-015", "24680135214", "video", "camera image", 1],
            ["drava.docx", "Dráva Iratmegsemmisítő Kft.", "dravairatmegsemmisito", "SZ-2023-027",
             "23579146214", "documents", "personal data", 1],
            ["felhober.pdf", "FelhőBér Számfejtő Kft.", "felhoberszamfejto", "SZ-2025-014",
             "29753186241", "payroll", "name, TAJ", 1],
        ]
        rows = [
            [register[0][0], "SZ-2023-011", "missing agreement"],
            [register[1][0], "SZ-2022-004", "register only - no agreement found"],
            [register[2][0], "SZ-2024-019", "missing agreement"],
            [register[3][0], "SZ-2022-015", "missing from register"],
            [register[4][0], "SZ-2023-027", "no agreement found"],
            [register[5][0], "SZ-2024-031", "no agreement document"],
            ["FelhőBér Számfejtő Kft.", "SZ-2025-014", "unregistered_processor"],
            [register[2][0], "SZ-2024-019", "agreement only"],
            ["(name not identified)", None, "missing register entry"],
        ]
        output = {"name": "Differences", "columns": ["Processor", "Reference", "Finding"],
                  "rows": rows}
        repairs = document_fields.record_repairs(
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records, [output], "Hungarian")
        self.assertEqual(repairs[0]["deleted"], [0, 1, 3, 4, 7, 8])
        self.assertEqual({row for row, _, _ in repairs[0]["replaced"]}, {2})
        self.assertTrue(any("Adatkategória-eltérés" in value for _, _, value in repairs[0]["replaced"]))
        output_rows = [list(row) for row in rows]
        for row, column, value in repairs[0]["replaced"]:
            output_rows[row][column] = value
        output_rows = [row for index, row in enumerate(output_rows)
                       if index not in repairs[0]["deleted"]]
        findings = document_fields.result_findings(
            "Compare the processor register with its agreements.",
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records, [{**output, "rows": output_rows}])
        self.assertEqual(findings, [])

        limited = [{"name": "Discrepancy memo",
                    "columns": ["Processor", "Reference", "Finding", "Action"],
                    "rows": [[register[2][0], "SZ-2024-019", "missing_agreement",
                              "Execute a data-processing agreement"]]}]
        completed = document_fields.record_repairs(
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records, limited, "English")
        self.assertIn((0, 0, register[2][0]), completed[0]["replaced"])
        self.assertEqual(len(completed[0]["added"]), 2)
        self.assertEqual({row[0] for row in completed[0]["added"]},
                         {"Sebespostás Futárszolgálat Kft.", "FelhőBér Számfejtő Kft."})
        two_only = [{"name": "Discrepancy memo",
                     "columns": ["Processor", "Reference", "Finding", "Action"],
                     "rows": [["Sebespostás Futárszolgálat Kft.", "SZ-2024-031",
                               "missing_agreement", "Execute an agreement"],
                              ["FelhőBér Számfejtő Kft.", "SZ-2025-014",
                               "unregistered_processor", "Add to register"]]}]
        completed = document_fields.record_repairs(
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records, two_only, "English")
        self.assertEqual([row[0] for row in completed[0]["added"]],
                         ["Életerő Foglalkozás-egészségügyi Bt."])
    def test_record_comparison_is_detected_in_hungarian_and_english(self):
        self.assertTrue(document_fields.compares_records(
            "Vesd össze az adatkezelési nyilvántartást a szerződésekkel."))
        self.assertTrue(document_fields.compares_records(
            "Compare the record of processing activities with the agreements."))
        self.assertFalse(document_fields.compares_records("List expiring certificates."))

    def test_final_result_is_canonically_rebuilt_to_the_three_o7_issues(self):
        headers = ["Adatfeldolgozó", "Adószám", "Adatkezelési cél",
                   "Érintett adatkategóriák", "Szerződés"]
        register = [
            ["Életerő Foglalkozás-egészségügyi Bt.", "22468024-1-14", "health",
             "name, telephone, email", "SZ-2024-019"],
            ["Sebespostás Futárszolgálat Kft.", "27531864-2-14", "delivery",
             "address", "SZ-2024-031"],
        ]
        records = [
            ["eletero.docx", "Életerő Foglalkozás-egészségügyi Bt.",
             "eleterofoglalkozasegeszsegugyi", "SZ-2024-019", "22468024114", "health",
             "name, date of birth, health data", 1],
            ["felhober.pdf", "FelhőBér Számfejtő Kft.", "felhoberszamfejto",
             "SZ-2025-014", "29753186241", "payroll", "name, TAJ", 1],
        ]
        output = {"name": "Memo", "columns": ["Processor", "Reference", "Finding"],
                  "rows": [["unidentified", "SZ-2024-019*", "missing register"]],
                  "canonical": True}
        repair = document_fields.record_repairs(
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records, [output], "English")[0]
        self.assertEqual(len(repair["added"]), 3)
        self.assertEqual(repair["deleted"], [0])
        self.assertEqual({row[0] for row in repair["added"]},
                         {"Életerő Foglalkozás-egészségügyi Bt.",
                          "Sebespostás Futárszolgálat Kft.",
                          "FelhőBér Számfejtő Kft."})
        output = {"name": "Odd memo", "columns": ["A%d" % i for i in range(24)],
                  "rows": [[None] * 24], "canonical": True}
        odd = document_fields.record_repairs(
            [("register.xlsx", headers, register)], document_fields.RECORD_FIXED_COLUMNS,
            records, [output], "Hungarian")[0]["added"]
        self.assertTrue(all(row[0] for row in odd))
        self.assertTrue(all(any(company in row[0] for row in odd)
                            for company in ("Életerő Foglalkozás-egészségügyi Bt.",
                                            "Sebespostás Futárszolgálat Kft.",
                                            "FelhőBér Számfejtő Kft.")))

if __name__ == "__main__":
    unittest.main()
