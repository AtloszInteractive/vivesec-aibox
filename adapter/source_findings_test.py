import unittest

import source_findings

COMPLAINTS = (
    "panasz_id;beerkezes;termek;sorozatszam\n"
    "PN-2026-0401;2026-11-09;HV-IP200;HV24-14402\n"
    "PN-2026-0402;2026-11-09;HV-IP200;HV24-37768\n"
    "PN-2026-0404;2026-11-10;HV-IP300;HV25-24180\n"
    "PN-2026-0406;2026-11-10;HV-IP300;HV25-34978\n"
    "PN-2026-0409;2026-11-11;HV-SP50;HV24-25474\n"
    "PN-2026-0412;2026-11-12;HV-IP200;\n"
    "PN-2026-0415;2026-11-11;HV-SP50;HV24-25474\n"
    "PN-2026-0418;2026-11-13;HV-IP200;HV24-35847\n")
BATCHES = (
    "sorozatszam;termek;gyartasi_tetel\n"
    "HV24-14402;HV-IP200;L2405\nHV24-37768;HV-IP200;L2405\nHV25-24180;HV-IP300;L2502\n"
    "HV25-34978;HV-IP300;L2502\nHV25-18727;HV-IP300;L2502\nHV24-25474;HV-SP50;L2409\n"
    "HV24-35844;HV-IP200;L2411\n")
CAPA = (
    "# CAPA-nyilvántartás\n\n"
    "| CAPA | Hibakód | Hatókör (termék / tétel) | Határidő |\n"
    "| --- | --- | --- | --- |\n"
    "| CAPA-2026-004 | HK-KIJ | HV-IP200, tételek L2405, L2411 | 2026-10-31 |\n"
    "| CAPA-2026-007 | HK-OKK | HV-IP200, minden tétel | 2026-12-15 |\n"
    "| CAPA-2026-009 | HK-CIMKE | HV-SP50 L2409 | – |\n")
SERVICE = (
    "# Szervizlapok kivonata\n\nÖsszeállította: Szekeres Bálint | Dátum: 2026-11-16\n\n"
    "## SZL-26-0881\n\n- Kapcsolódó panasz: PN-2026-0401\n"
    "- Készülék: HV-IP200 | Sorozatszám: HV24-14402\n- Kiszállás dátuma: 2026-11-11\n"
    "- Hibakód: HK-OKK\n\n"
    "## SZL-26-0883\n\n- Kapcsolódó panasz: PN-2026-0404\n"
    "- Készülék: HV-IP300 | Sorozatszám: HV25-24180\n- Kiszállás dátuma: 2026-11-12\n"
    "- Hibakód: HK-OKK\n\n"
    "## SZL-26-0885\n\n- Kapcsolódó panasz: PN-2026-0406\n"
    "- Készülék: HV-IP300 | Sorozatszám: HV25-18727\n- Kiszállás dátuma: 2026-11-12\n"
    "- Hibakód: HK-KIJ\n- Megállapítás: A kijelző meghajtója cserélve.\n")
TEXTS = [("/d/panaszexport.csv", COMPLAINTS), ("/d/tetelazonosito_lista.csv", BATCHES),
         ("/d/CAPA_nyilvantartas.md", CAPA), ("/d/szervizlapok.md", SERVICE)]


def found(findings):
    return {(finding["kind"], tuple(finding["keys"])) for finding in findings}


class SourceFindingsTest(unittest.TestCase):
    def test_the_problems_of_a_complaint_week_are_found_from_the_sources(self):
        # 39/4 (.56 CP-5): what the model's list left out, and what it had
        findings = source_findings.collect(None, TEXTS, "hu")
        self.assertEqual(found(findings), {
            ("wrong", ("PN-2026-0418", "HV24-35847")),
            ("missing", ("PN-2026-0412",)),
            ("mismatch", ("PN-2026-0406", "SZL-26-0885")),
            ("duplicate", ("PN-2026-0409", "PN-2026-0415")),
            ("not_covered", ("CAPA-2026-007", "HV-IP300")),
            ("not_covered", ("CAPA-2026-004", "HV-IP300"))})
        self.assertEqual({finding["origin"] for finding in findings}, {"source"})
        scope = [finding for finding in findings if finding["keys"][0] == "CAPA-2026-007"][0]
        self.assertIn("HV-IP200, minden tétel", scope["statement"])
        self.assertIn("SZL-26-0883", scope["statement"])
        wrong = [finding for finding in findings if finding["kind"] == "wrong"][0]
        self.assertIn("tetelazonosito_lista.csv", wrong["statement"])

    def test_the_statements_follow_the_report_language(self):
        findings = source_findings.collect(None, TEXTS, "en")
        missing = [finding for finding in findings if finding["kind"] == "missing"][0]
        self.assertEqual(missing["statement"], "PN-2026-0412: the sorozatszam is missing.")

    def test_sources_in_order_give_nothing(self):
        clean = (
            "panasz_id;beerkezes;termek;sorozatszam\n"
            "PN-2026-0401;2026-11-09;HV-IP200;HV24-14402\n"
            "PN-2026-0402;2026-11-09;HV-IP200;HV24-37768\n"
            "PN-2026-0404;2026-11-10;HV-IP300;HV25-24180\n"
            "PN-2026-0406;2026-11-10;HV-IP300;HV25-18727\n"
            "PN-2026-0409;2026-11-11;HV-SP50;HV24-25474\n"
            "PN-2026-0415;2026-11-12;HV-IP200;HV24-35844\n")
        texts = [("/d/panaszexport.csv", clean), ("/d/tetelazonosito_lista.csv", BATCHES),
                 ("/d/szervizlapok.md", SERVICE)]
        self.assertEqual(source_findings.collect(None, texts, "hu"), [])

    def test_a_column_that_mostly_misses_another_list_refers_to_none(self):
        # unrelated lists of the same shape: no "not found" for every value
        other = "sorozatszam;termek\nHV24-14402;HV-IP200\nHV24-99999;HV-IP200\n" \
                "HV24-88888;HV-IP200\nHV24-77777;HV-IP200\nHV24-66666;HV-IP200\n" \
                "HV24-55555;HV-IP200\nHV24-44444;HV-IP200\nHV24-33333;HV-IP200\n"
        texts = [("/d/panaszexport.csv", COMPLAINTS), ("/d/mas_lista.csv", other)]
        self.assertFalse([finding for finding in source_findings.collect(None, texts, "hu")
                          if finding["kind"] == "wrong"])

    def test_the_store_source_tables_are_read(self):
        class Store:
            def catalog(self):
                return [{"kind": "source", "name": name, "columns": []}
                        for name in ("panaszexport", "tetelazonosito_lista")]

            def table(self, name):
                text = COMPLAINTS if name == "panaszexport" else BATCHES
                lines = [line.split(";") for line in text.strip().split("\n")]
                return {"columns": ["_row"] + lines[0],
                        "rows": [[i] + line for i, line in enumerate(lines[1:], 1)]}

        findings = source_findings.collect(Store(), [], "hu")
        self.assertIn(("wrong", ("PN-2026-0418", "HV24-35847")), found(findings))
        self.assertIn(("missing", ("PN-2026-0412",)), found(findings))
        # the same file's text is not read twice
        twice = source_findings.collect(Store(), TEXTS[:2], "hu")
        self.assertEqual(found(twice), found(findings))


if __name__ == "__main__":
    unittest.main()
