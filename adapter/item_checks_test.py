import datetime
import json
import re
import unittest

import item_checks
import office_agent
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

D = datetime.date


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)


class ValidityTest(StoreCase):
    """X43 (UC20): a certificate expired before the submission; X44 (UC16): an entitlement
    that runs out while the project runs."""

    def test_an_expired_and_an_expiring_item_against_the_submission_and_the_project(self):
        self.store.load("tanusitvanyok", ["Azonosító", "Megnevezés", "Lejárat"],
                        [["TAN-0412", "PMP", "2029-01-31"],
                         ["TAN-0630", "Prince2", "2027-03"],
                         ["TAN-0577", "ITIL", "2026-10-31"],
                         ["TAN-0700", "CISSP", "határozatlan"]],
                        source={"file": "tanusitvanyok.xlsx"})
        texts = [("/d/kiiras.docx", "Ajánlattételi határidő: 2026-11-25\n"
                                    "Projekt időtartama: 2027-01-01 – 2027-06-30\n"
                                    "Referencia projekt kezdete: 2023-03-01")]
        found = item_checks.validity(self.store, texts, "Szerepkör-mátrix a projekthez.")
        self.assertEqual((found["start"], found["end"]), (D(2026, 11, 25), D(2027, 6, 30)))
        self.assertEqual(found["where"], "/d/kiiras.docx")
        self.assertEqual([(item["label"], item["until"], item["status"])
                          for item in found["items"]],
                         [("TAN-0577", D(2026, 10, 31), "expired"),
                          ("TAN-0630", D(2027, 3, 31), "expires")])
        lines = item_checks.prompt_lines(found)
        self.assertIn("- TAN-0577 (tanusitvanyok): valid until 2026-10-31: expired before the "
                      "reference date", lines)
        self.assertIn("reference date 2026-11-25 (/d/kiiras.docx), end of the period "
                      "2027-06-30", lines[1])
        # 34/6 (.52 UC16): no capitalised English label the model copies into its answer
        self.assertFalse(re.search(r"\b[A-Z]{4,}\b", "\n".join(lines)), lines)
        self.assertIn("never quoting this heading or its English words", lines[-1])

    def test_a_renewed_certificate_decides(self):
        # AJ8 (.64): the earlier of two validities of one item was taken as its expiry
        texts = [("/d/regi.pdf", "TAN-0630 tanúsítvány, érvényes 2026-10-31-ig"),
                 ("/d/uj.pdf", "TAN-0630 tanúsítvány, érvényes 2029-10-31-ig"),
                 ("/d/masik.pdf", "TAN-0577 tanúsítvány, érvényes 2026-10-31-ig")]
        found = item_checks.validity(self.store, texts, "Mátrix, beadás: 2026-11-25.")
        self.assertEqual([(item["label"], item["status"]) for item in found["items"]],
                         [("TAN-0577", "expired")])

    def test_a_standard_in_a_document_line_and_the_reference_date_of_the_request(self):
        texts = [("/d/tanusitvany.pdf",
                  "ISO 13485:2016 tanúsítvány, kiállítva 2023-11-01, hatály: 2026. 10. 31.\n"
                  "ISO 9001 tanúsítvány, érvényes 2028-05-31-ig")]
        found = item_checks.validity(self.store, texts,
                                     "Eltéréslista az ajánlatról, ref. 2026-11-25.")
        self.assertEqual(found["start"], D(2026, 11, 25))
        self.assertEqual([(item["label"], item["status"]) for item in found["items"]],
                         [("ISO 13485", "expired")])

    def test_a_compound_start_word_and_a_compound_validity_header(self):
        self.store.load("nyilvantartas", ["Azonosító", "Tanúsítvány", "Érvényességi idő"],
                        [["E040", "AZ-305", "2026-12"], ["E044", "AZ-104", "2028-01"]],
                        source={"file": "nyilvantartas.xlsx"})
        texts = [("/d/projekt.docx", "Projektindulás: 2027-01-08.")]
        found = item_checks.validity(self.store, texts, "Ötfős projektcsapat.")
        self.assertEqual(found["start"], D(2027, 1, 8))
        self.assertEqual([(item["label"], item["status"]) for item in found["items"]],
                         [("AZ-305", "expired")])

    def test_without_a_reference_date_nothing_is_judged(self):
        texts = [("/d/t.pdf", "ISO 13485 tanúsítvány, hatály: 2020-10-31")]
        self.assertIsNone(item_checks.validity(self.store, texts, "Eltéréslista."))

    def test_a_row_naming_the_item_without_its_expiry_is_found(self):
        found = {"start": D(2026, 11, 25), "end": None, "where": "request", "items": [
            {"label": "ISO 13485", "tokens": ["ISO 13485"], "until": D(2026, 10, 31),
             "status": "expired", "source": "t"}]}
        outputs = [{"name": "Eltéréslista", "rows": [
            ["K07", "ISO 13485 tanúsítvány", "eltérés", "marketinganyag"],
            ["K03", "Szállítási határidő", "eltérés", "8 hét helyett 10"]]},
            {"name": "Jó", "rows": [["K07", "ISO-13485", "eltérés", "a tanúsítvány lejárt"]]},
            {"name": "Dátummal", "rows": [["K07", "ISO 13485", "eltérés", "2026.10.31."]]}]
        self.assertEqual(item_checks.unmarked(found, outputs),
                         [("Eltéréslista", ["ISO 13485"])])

    def test_a_register_keyed_by_its_item_judges_the_item_not_its_holder(self):
        # UC16: a person (D-1055) holds two certificates; a row on the person's experience
        # is not about the expiring certificate
        self.store.load("tanusitvanyok", ["tanusitvany_azon", "dolgozo_azon", "megnevezes",
                                          "ervenyes_ig"],
                        [["TAN-0412", "D-1050", "PMP", "2026-10-31"],
                         ["TAN-0628", "D-1055", "ITIL", "2029-01-31"],
                         ["TAN-0630", "D-1055", "Prince2", "2027-03-31"]],
                        source={"file": "tanusitvanyok.xlsx"})
        texts = [("/d/projekt.docx", "Ajánlattételi határidő: 2026-11-25\n"
                                     "Projekt időtartama: 2027-01-01 – 2027-06-30")]
        found = item_checks.validity(self.store, texts, "Szerepkör-mátrix.")
        self.assertEqual([(item["tokens"], item["context"], item["status"])
                          for item in found["items"]],
                         [(["TAN-0412"], ["D-1050"], "expired"),
                          (["TAN-0630"], ["D-1055"], "expires")])
        outputs = [{"name": "Hiányok", "rows": [
            ["D-1050", "Elégtelen gyakorlat", "Gyakorlat 9 év, minimum 5 év"],
            ["D-1055", "TAN-0628", "Elégtelen gyakorlat"],
            ["D-1055", "TAN-0630", "Prince2 projekt közben lejár"]]},
            {"name": "Mátrix", "rows": [["R01", "D-1055", "TAN-0630", "Prince2"]]}]
        self.assertEqual(item_checks.unmarked(found, outputs), [("Mátrix", ["TAN-0630"])])
        # TAN-0412 is named nowhere, though its holder D-1050 is
        self.assertEqual(item_checks.unnamed(found, outputs), [("Hiányok", ["TAN-0412"])])


class ConflictTest(unittest.TestCase):
    def test_one_role_met_and_missing_for_the_same_person_is_a_conflict(self):
        outputs = [{"name": "Szerepkör-mátrix",
                    "columns": ["Szerepkör", "Munkatárs", "Állapot", "Indoklás"],
                    "rows": [["R01", "Kiss Péter", "teljesül", "PMP"],
                             ["R04", "Nagy Anna", "teljesül", "D-1043"],
                             ["R04", "Nagy Anna", "hiányos", "nincs igazolás"],
                             ["R05", "Tóth Ede", "teljesül", "x"],
                             ["R05", "Szabó Éva", "hiányos", "y"],
                             ["R06", "Kovács Ida", "Teljesül", "a"],
                             ["R06", "Kovács Ida", "teljesül", "b"]]}]
        self.assertEqual(item_checks.conflicts(outputs),
                         [("Szerepkör-mátrix", "Állapot",
                           [("R04", ["teljesül", "hiányos"])])])

    def test_without_a_status_column_nothing_is_judged(self):
        outputs = [{"name": "Lista", "columns": ["Kód", "Szöveg"],
                    "rows": [["R04", "a"], ["R04", "b"]]}]
        self.assertEqual(item_checks.conflicts(outputs), [])


class MissingCodesTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.load("kovetelmenyek", ["Kód", "Követelmény"],
                        [["K%02d" % n, "követelmény %d" % n] for n in range(1, 15)],
                        source={"file": "kiiras.xlsx"})

    def output(self, *numbers, columns=("Kód", "Állapot")):
        return [{"name": "Mátrix", "columns": list(columns),
                 "rows": [["K%02d" % n, "megfelel"] for n in numbers]}]

    def test_a_matrix_naming_most_codes_must_name_all(self):
        shown = [n for n in range(1, 15) if n not in (10, 12)]
        self.assertEqual(item_checks.missing_codes(self.store, (), "Megfelelési mátrix.",
                                                   self.output(*shown)),
                         [("Mátrix", ["K10", "K12"])])

    def test_a_short_list_only_when_every_item_is_asked_for(self):
        some = self.output(3, 5, 7, 8, 13)
        self.assertEqual(item_checks.missing_codes(self.store, (), "Eltéréslista.", some), [])
        self.assertEqual(len(item_checks.missing_codes(
            self.store, (), "Minden követelményre adj állapotot.", some)[0][1]), 9)
        self.assertEqual(item_checks.missing_codes(
            self.store, (), "Minden követelményre.", self.output(3, 5, columns=("Kód", "Szöveg"))),
            [])

    def test_a_list_of_the_deviations_need_not_name_the_met_items(self):
        request = "Minden kérdésre adj állapotot, külön eltéréslistát és beadási listát."
        shown = [n for n in range(1, 15) if n != 14]
        outputs = [{"name": "Eltéréslista", "columns": ["Kód", "Állapot"],
                    "rows": [["K%02d" % n, "eltérés"] for n in (3, 9, 10, 11, 12, 13)]},
                   {"name": "Beadási ellenőrzőlista", "columns": ["Kód", "Állapot"],
                    "rows": [["K%02d" % n, "megfelel"] for n in shown]}]
        self.assertEqual(item_checks.missing_codes(self.store, (), request, outputs),
                         [("Beadási ellenőrzőlista", ["K14"])])

    def test_a_code_past_the_end_of_a_listed_kind(self):
        beyond = item_checks.beyond_lists
        self.assertEqual(beyond(self.store, "Van-e K15 a BESZ-2026-07 jegyzékben, és K15?"),
                         ["K15"])
        self.assertEqual(beyond(self.store, "Mi a K07 határideje?"), [])
        self.assertEqual(beyond(self.store, "Van-e K15 és K07?"), [])
        self.store.load("potlas", ["Kód", "Követelmény"], [["K15", "pótlólagos"]],
                        source={"file": "potlas.xlsx"})
        self.assertEqual(beyond(self.store, "Van-e K15?"), [])


class CodeRowsTest(StoreCase):
    """X44 (UC16 .52): the matrix asked "szerepkörönként (R01-R06)" held R01 only; .49:
    R04 came back in two rows."""

    REQUEST = "Készíts szerepkörönként (R01-R06) forrásolt követelmény-bizonyíték mátrixot."

    def output(self, *codes, name="Mátrix"):
        return {"name": name, "columns": ["Szerepkör", "Állapot"],
                "rows": [[code, "teljesül"] for code in codes]}

    def test_the_requested_range(self):
        self.assertEqual(item_checks.requested_codes("K01–K14, KOV-01…KOV-12, R01-tól R06-ig, "
                                                     "2021-2026, R01-K05"),
                         {("K", "", 2): set(range(1, 15)), ("KOV", "-", 2): set(range(1, 13)),
                          ("R", "", 2): set(range(1, 7))})

    def test_a_one_row_matrix_and_a_role_twice(self):
        self.assertEqual(item_checks.code_rows(self.store, (), self.REQUEST,
                                               [self.output("R01")]),
                         [("Mátrix", ["R02", "R03", "R04", "R05", "R06"], [])])
        twice = self.output("R01", "R02", "R03", "R04 Munkavédelmi koordinátor", "R04", "R05",
                            "R06")
        self.assertEqual(item_checks.code_rows(self.store, (), self.REQUEST, [twice]),
                         [("Mátrix", [], ["R04"])])

    def test_lists_of_exceptions_and_requests_without_a_range(self):
        gaps = self.output("R03", name="Hiányok és eltérések listája")
        unchecked = self.output("R05", name="Ellenőrizetlen kompetenciasorok")
        self.assertEqual(item_checks.code_rows(self.store, (), self.REQUEST, [gaps, unchecked]),
                         [])
        # a range without "per item": every item, but a code may have more rows
        self.assertEqual(item_checks.code_rows(self.store, (), "Választervezet (R01-R06).", [
            self.output("R01", "R01", "R02", "R03", "R04", "R05")]), [("Mátrix", ["R06"], [])])
        self.assertEqual(item_checks.code_rows(self.store, (), "Szerepkör-mátrix.",
                                               [self.output("R01")]), [])

    def test_per_item_without_a_range_reads_the_sources_list(self):
        self.store.load("szerepkorok", ["Kód", "Név"],
                        [["R%02d" % n, "szerepkör %d" % n] for n in range(1, 7)],
                        source={"file": "szerepkorok.csv"})
        self.assertEqual(item_checks.code_rows(self.store, (), "Mátrix szerepkörönként.",
                                               [self.output("R01", "R02")]),
                         [("Mátrix", ["R03", "R04", "R05", "R06"], [])])


class ShortfallTest(StoreCase):
    """34/6 (UC16 .52): R03's monthly availability (10%, written 10 or 0.1) shown as data
    beside the required 50% of the requirements document's markdown table, never marked."""

    DOC = [("/d/UC16__szerepkori_kovetelmenyek.md", "\n".join([
        "## 2. Követelmények", "",
        "| Szerepkör | Megnevezés | Gyakorlat | Min. rendelkezésre állás a projektre "
        "(havonta) |",
        "|---|---|---|---|",
        "| R01 | Projektvezető | legalább 5 év | 60% |",
        "| R03 | PLC-programozó | legalább 3 év | 50% |"]))]
    COLUMNS = ["Szerepkör", "Minimum_rendelkezésre_állás", "dolgozo_azon",
               "Minimum_havi_rendelkezésre_állás"]

    def matrix(self, r03=10):
        return {"name": "Szerepköri mátrix", "columns": self.COLUMNS,
                "rows": [["R01", 0.6, "D-1038", 70], ["R03", 0.5, "D-1043", r03]]}

    def test_a_figure_below_its_threshold_left_unmarked(self):
        self.assertEqual(item_checks.shortfalls(self.store, self.DOC, [self.matrix()]), [(
            "Szerepköri mátrix",
            ["R03: 10 / 50% (Min. rendelkezésre állás a projektre (havonta))"])])
        self.assertEqual(item_checks.shortfalls(self.store, self.DOC, [self.matrix(0.1)])[0][1],
                         ["R03: 10 / 50% (Min. rendelkezésre állás a projektre (havonta))"])

    def test_a_row_saying_it_is_not_met_marks_it(self):
        gaps = {"name": "Hiányok", "columns": ["Szerepkör", "Hiány típusa"],
                "rows": [["R03", "nem teljesülő rendelkezésre állás"]]}
        self.assertEqual(item_checks.shortfalls(self.store, self.DOC, [self.matrix(), gaps]),
                         [])
        other = {"name": "Hiányok", "columns": ["Szerepkör", "Hiány típusa"],
                 "rows": [["R03", "nem ellenőrzött kompetencia"]]}
        self.assertEqual(len(item_checks.shortfalls(self.store, self.DOC,
                                                    [self.matrix(), other])), 1)

    def test_figures_keeping_the_threshold_and_a_source_table(self):
        self.assertEqual(item_checks.shortfalls(self.store, self.DOC, [self.matrix(55)]), [])
        self.store.load("kovetelmenyek", ["Kód", "Legfeljebb késés (nap)"],
                        [["K01", "5"], ["K02", "10"]], source={"file": "k.xlsx"})
        output = {"name": "Lista", "columns": ["Kód", "Késés napokban"],
                  "rows": [["K01", 3], ["K02", 12]]}
        self.assertEqual(item_checks.shortfalls(self.store, (), [output]),
                         [("Lista", ["K02: 12 / 10 (Legfeljebb késés (nap))"])])


class Uc16FactsTest(StoreCase):
    """40/4 (UC16 .57): R06's TAN-0577 is not in the certificate export (the model matched
    the holder's other certificate, TAN-0560, and called the row complete); R03's holder
    is 90% booked elsewhere in 2027-02 and 2027-03 (10% available against the required
    50%), hidden by an average over the months; R02 "Lejárt igazolás" beside "Teljesül"."""

    REQUEST = "Szerepkör-mátrix a PRJ-2026-041 projekthez.\n" \
        "Beadás (fordulónap): 2026-11-20.\nA projekt időszaka: 2027-01-04 – 2027-06-30."

    def load(self):
        self.store.load("kompetencia", ["dolgozo_azon", "jelolt_szerepkor", "igazolas_azon"],
                        [["D-1038", "R01", "TAN-0390"], ["D-1043", "R03", "TAN-0455"],
                         ["D-1055", "R04", "TAN-0628"], ["D-1055", "R04", "TAN-0630"],
                         ["D-1047", "R06", "TAN-0577"]], source={"file": "k.csv"})
        self.store.load("tanusitvanyok", ["tanusitvany_azon", "dolgozo_azon", "ervenyes_ig"],
                        [["TAN-0390", "D-1038", "2028-03-31"],
                         ["TAN-0455", "D-1043", "2027-11-30"],
                         ["TAN-0560", "D-1047", "határozatlan"],
                         ["TAN-0628", "D-1055", "határozatlan"],
                         ["TAN-0630", "D-1055", "2027-02-28"]], source={"file": "t.csv"})
        months = ["2026-12", "2027-01", "2027-02", "2027-03", "2027-04"]
        self.store.load("kapacitas", ["dolgozo_azon", "honap",
                                      "mas_projekt_foglaltsag_szazalek"],
                        [["D-1043", month, booked] for month, booked in
                         zip(months, [95, 0, 90, 90, 10])] +
                        [["D-1038", month, 30] for month in months],
                        source={"file": "kapacitas.csv"})

    def test_a_reference_missing_from_its_register(self):
        self.load()
        found = item_checks.unregistered(self.store)
        self.assertEqual([(item["token"], item["register"], item["context"])
                          for item in found], [("TAN-0577", "tanusitvanyok", ["D-1047", "R06"])])
        self.assertIn("- TAN-0577 (kompetencia, column igazolas_azon, row of D-1047, R06): "
                      "not in the register tanusitvanyok (column tanusitvany_azon)",
                      item_checks.unregistered_lines(found))
        matrix = {"name": "Mátrix", "columns": ["Szerepkör", "Igazolás", "Hiányállapot"],
                  "rows": [["R06", "TAN-0560", "teljes"]]}
        self.assertEqual(item_checks.unregistered_unmarked(found, [matrix]),
                         [("Mátrix", ["TAN-0577"])])
        marked = {"name": "Hiányok", "columns": ["Szerepkör", "Igazolás", "Hiány"],
                  "rows": [["R06", "TAN-0577", "nem szerepel a nyilvántartásban"]]}
        self.assertEqual(item_checks.unregistered_unmarked(found, [matrix, marked]), [])

    def test_the_months_below_the_availability_threshold(self):
        self.load()
        found = item_checks.availability(self.store, ShortfallTest.DOC, self.REQUEST)
        # 2026-12 is before the period, R01 (70%) keeps its 60%
        self.assertEqual([(item["code"], item["holder"], item["months"], item["limit"])
                          for item in found["items"]],
                         [("R03", "D-1043", [("2027-02", 10.0), ("2027-03", 10.0)], 50.0)])
        self.assertIn("- R03 (D-1043): 2027-02: 10%; 2027-03: 10%; required at least 50% "
                      "(Min. rendelkezésre állás a projektre (havonta))",
                      item_checks.availability_lines(found))
        average = {"name": "Mátrix", "columns": ["Szerepkör", "Átlagos rendelkezésre állás",
                                                 "Hiányállapot"],
                   "rows": [["R03", 0.5667, "teljes"]]}
        self.assertEqual(item_checks.availability_unmarked(found, [average]),
                         [("Mátrix", ["R03: 2027-02 10%, 2027-03 10% / 50%"])])
        marked = {"name": "Hiányok", "columns": ["Szerepkör", "Hiány"],
                  "rows": [["R03", "nem teljesül: 2027-02 és 2027-03 csak 10%"]]}
        self.assertEqual(item_checks.availability_unmarked(found, [average, marked]), [])

    def test_no_capacity_plan_no_fact(self):
        self.store.load("kompetencia", ["dolgozo_azon", "jelolt_szerepkor"],
                        [["D-1043", "R03"], ["D-1038", "R01"]], source={"file": "k.csv"})
        self.assertIsNone(item_checks.availability(self.store, ShortfallTest.DOC,
                                                   self.REQUEST))
        self.assertEqual(item_checks.unregistered(self.store), [])

    def test_a_status_against_its_own_finding(self):
        matrix = {"name": "Mátrix", "columns": ["Szerepkör", "Hiány", "Teljesítési állapot"],
                  "rows": [["R01", "Nincs hiányosság", "Teljesül"],
                           ["R02", "Lejárt igazolás", "Teljesül"],
                           ["R03", "Nincs hiányosság", "Nem teljesül"],
                           ["R04", "Projekt közben lejáró igazolás", "Nem teljesül"],
                           ["R05", "Ellenőrizetlen kompetenciasor", "Nem teljesül"]]}
        self.assertEqual(item_checks.contradictions([matrix]), [("Mátrix", [
            "R02 (Lejárt igazolás / Teljesül)", "R03 (Nincs hiányosság / Nem teljesül)"])])
        notes = {"name": "Mátrix", "columns": ["Szerepkör", "Megjegyzés", "Állapot"],
                 "rows": [["R01", "nem kritikus", "Teljesül"],
                          ["R02", "-", "Nem teljesül"]]}
        self.assertEqual(item_checks.contradictions([notes]), [])
        # (fix run 2) verdicts by criteria, no row status: "Igazolás érvényes: nem" beside
        # "Állás teljesül: igen" is no contradiction
        criteria = {"name": "Mátrix", "columns": ["Szerepkör", "Gyakorlat teljesül",
                                                  "Állás teljesül", "Igazolás érvényes",
                                                  "Hiány"],
                    "rows": [["R01", "igen", "igen", "igen", ""],
                             ["R02", "igen", "igen", "nem", "Lejárt igazolás"],
                             ["R03", "igen", "nem", "igen", "Állás küszöb alatt"]]}
        self.assertEqual(item_checks.contradictions([criteria]), [])


class TableCellsTest(unittest.TestCase):
    """36/2 (UC16 .53): the "Kötelező igazolás" cell held the requirements table's raw
    markdown row ("| R01 | Projektvezető | ... |")."""

    DOC = [("/d/UC16__szerepkori_kovetelmenyek.md", "\n".join([
        "| Szerepkör | Megnevezés | Kötelező igazolás | Gyakorlat |",
        "|---|---|---|---|",
        "| R01 | Projektvezető | C szintű projektvezetői tanúsítvány | legalább 5 év |",
        "| R02 | Vezető villamostervező | V-T jogosultság | legalább 8 év |"]))]
    COLUMNS = ["szerepkor", "kotelezo_igazolas", "jelolt"]
    LABELS = {"szerepkor": "Szerepkör", "kotelezo_igazolas": "Kötelező igazolás",
              "jelolt": "Jelölt"}

    def test_the_cell_takes_its_columns_value_of_the_row(self):
        rows = [["R01", "| R01 | Projektvezető | C szintű projektvezetői tanúsítvány | "
                 "legalább 5 év |", "Kiss Anna"],
                ["R02", "| R02 | \u2026 | V-T jogosultság | \u2026 |", "Nagy Béla"],
                ["R03", "B kategóriás jogosítvány", "Tóth Ede"]]
        self.assertEqual(item_checks.table_cells(self.COLUMNS, self.LABELS, rows, self.DOC),
                         ({(0, "kotelezo_igazolas"): "C szintű projektvezetői tanúsítvány",
                           (1, "kotelezo_igazolas"): "V-T jogosultság"}, []))

    def test_a_row_of_no_documents_table_is_left(self):
        rows = [["R09", "| R09 | Ismeretlen | X | Y |", "Kiss Anna"],
                ["R01", "Tanúsítvány | érvényes", "Nagy Béla"]]
        self.assertEqual(item_checks.table_cells(self.COLUMNS, self.LABELS, rows, self.DOC),
                         ({}, [(0, "kotelezo_igazolas")]))

    def test_a_reworded_row_is_found_by_its_code(self):
        # 38/2 (UC16 .54): the pasted row's other cells were shortened without "…", and
        # one cell held two rows; the code names the documents' row.
        rows = [["R01", "| R01 | Projektvezető (PM) | C szintű tanúsítvány | 5 év |",
                 "Kiss Anna"],
                ["R02", "| R01 | Projektvezető | X |\n| R02 | Villamos | Y |", "Nagy Béla"],
                ["", "| R02 | Vezető tervező | V-T |", "Tóth Ede"]]
        self.assertEqual(item_checks.table_cells(self.COLUMNS, self.LABELS, rows, self.DOC),
                         ({(0, "kotelezo_igazolas"): "C szintű projektvezetői tanúsítvány",
                           (1, "kotelezo_igazolas"): "V-T jogosultság",
                           (2, "kotelezo_igazolas"): "V-T jogosultság"}, []))

    def test_two_pasted_codes_and_no_own_code_are_left(self):
        rows = [["", "| R01 | a | b |\n| R02 | c | d |", "Kiss Anna"]]
        self.assertEqual(item_checks.table_cells(self.COLUMNS, self.LABELS, rows, self.DOC),
                         ({}, [(0, "kotelezo_igazolas")]))


class AgentTest(StoreCase):
    """The checks in a task run: the result is partial with the engine's controls."""

    MATRIX = ("SELECT 'R04' AS \"Szerepkör\", 'Nagy Anna' AS \"Munkatárs\", 'TAN-0630' "
              "AS \"Tanúsítvány\", 'teljesül' AS \"Állapot\" UNION ALL SELECT 'R04', "
              "'Nagy Anna', 'D-1043', 'hiányos' UNION ALL SELECT 'R01', 'Kiss Péter', "
              "'TAN-0412', 'teljesül'")

    def test_an_expiry_left_out_and_a_contradiction_make_the_result_partial(self):
        self.store.load("tanusitvanyok", ["Azonosító", "Munkatárs", "Érvényes"],
                        [["TAN-0412", "Kiss Péter", "2029-01-31"],
                         ["TAN-0630", "Nagy Anna", "2027-03-31"]],
                        source={"file": "tanusitvanyok.xlsx"})
        texts = [("/d/projekt.docx", "Projekt kezdete: 2027-01-01, vége: 2027-06-30")]
        model = ScriptedModel(
            plan(step("matrix", "role matrix", uses=["tanusitvanyok"], output=True,
                      title="Szerepkör-mátrix")),
            sql(self.MATRIX), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Szerepkör-mátrix a projekthez.", self.store,
                                  "WORK PACK: tanusitvanyok.xlsx", texts, model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertIn("- TAN-0630 (tanusitvanyok): valid until 2027-03-31: expires during "
                      "the period, before its end", model.calls[0]["user"])
        self.assertIn("Dated validity of the items", model.calls[1]["user"])
        # X44b: the reviewer saw the findings once
        self.assertEqual(len(model.calls), 3)
        self.assertIn("- item_expiry_szerepkor_matrix: Szerepkör-mátrix: rows name TAN-0630 "
                      "without its expiry", model.calls[2]["user"])
        self.assertIn("The engine's check of the output rows", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["error"]["code"], "incomplete")
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertEqual(keys["control_item_expiry"]["wording"]["items"], "TAN-0630")
        self.assertEqual(keys["control_item_conflict"]["wording"]["items"],
                         "R04 (teljesül / hiányos)")
        rule = task_report.phrase("control_item_conflict", "hu", **{
            key: value for key, value in keys["control_item_conflict"]["wording"].items()
            if key != "key"})
        self.assertIn("egymásnak ellentmondó sorok: R04 (teljesül / hiányos)", rule)

    def test_the_reviewer_marks_the_expiry_and_the_result_is_done(self):
        self.store.load("tanusitvanyok", ["Azonosító", "Munkatárs", "Érvényes"],
                        [["TAN-0412", "Kiss Péter", "2029-01-31"],
                         ["TAN-0630", "Nagy Anna", "2027-03-31"]],
                        source={"file": "tanusitvanyok.xlsx"})
        texts = [("/d/projekt.docx", "Projekt kezdete: 2027-01-01, vége: 2027-06-30")]
        fixed = ("SELECT 'R04' AS \"Szerepkör\", 'Nagy Anna' AS \"Munkatárs\", 'TAN-0630' "
                 "AS \"Tanúsítvány\", 'lejár 2027-03-31' AS \"Állapot\" UNION ALL SELECT "
                 "'R01', 'Kiss Péter', 'TAN-0412', 'teljesül'")
        model = ScriptedModel(
            plan(step("matrix", "role matrix", uses=["tanusitvanyok"], output=True,
                      title="Szerepkör-mátrix")),
            sql(self.MATRIX),
            json.dumps({"cause": "TAN-0630 expires during the project",
                        "fixes": [{"kind": "step", "name": "matrix", "sql": fixed}]}))
        result = office_agent.run("Szerepkör-mátrix a projekthez.", self.store,
                                  "WORK PACK: tanusitvanyok.xlsx", texts, model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIsNone(result["error"])
        self.assertFalse([control for control in result["controls"] if control.get("engine")])
        self.assertIn(["R04", "Nagy Anna", "TAN-0630", "lejár 2027-03-31"],
                      result["tables"][0]["rows"])

    def test_a_figure_below_its_threshold_goes_to_the_reviewer(self):
        self.store.load("kapacitas", ["Szerepkör", "Havi rendelkezésre állás (%)"],
                        [["R01", 70], ["R03", 10]], source={"file": "kapacitas.csv"})
        model = ScriptedModel(
            plan(step("matrix", "matrix", uses=["kapacitas"], output=True, title="Mátrix")),
            sql("SELECT szerepkor AS \"Szerepkör\", havi_rendelkezesre_allas AS "
                "\"Havi rendelkezésre állás\" FROM kapacitas"),
            json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Szerepkör-mátrix.", self.store, "WORK PACK: kapacitas.csv",
                                  ShortfallTest.DOC, model=model, lang="Hungarian",
                                  methods=False, rules=False)
        self.assertIn("rows show a figure beyond the threshold", model.calls[2]["user"])
        self.assertIn("Mark each such item as not meeting the requirement",
                      model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertEqual(keys["control_item_shortfall"]["wording"]["items"],
                         "R03: 10 / 50% (Min. rendelkezésre állás a projektre (havonta))")
        self.assertIn("jelöletlen: R03: 10 / 50%", task_report.phrase(
            "control_item_shortfall", "hu", table="Mátrix",
            items=keys["control_item_shortfall"]["wording"]["items"]))

    def test_the_engines_facts_reach_the_prompts_and_the_reviewer(self):
        # 40/4 (UC16 .57): TAN-0577 not in the register, R03 10% in two months
        Uc16FactsTest.load(self)
        matrix = ("SELECT 'R03' AS \"Szerepkör\", 0.5667 AS \"Átlagos rendelkezésre állás\", "
                  "'TAN-0455' AS \"Igazolás\", 'teljes' AS \"Hiányállapot\" UNION ALL SELECT "
                  "'R06', 0.7, 'TAN-0560', 'teljes'")
        model = ScriptedModel(
            plan(step("matrix", "role matrix", uses=["kompetencia"], output=True,
                      title="Mátrix")),
            sql(matrix), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run(Uc16FactsTest.REQUEST, self.store, "WORK PACK: k.csv",
                                  ShortfallTest.DOC, model=model, lang="Hungarian",
                                  methods=False, rules=False)
        for call in model.calls[:2]:
            self.assertIn("- TAN-0577 (kompetencia, column igazolas_azon", call["user"])
            self.assertIn("- R03 (D-1043): 2027-02: 10%; 2027-03: 10%", call["user"])
        self.assertIn("no row says that TAN-0577 is missing from its register",
                      model.calls[2]["user"])
        self.assertIn("rows do not mark the months whose availability is below",
                      model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertEqual(keys["control_item_unregistered"]["wording"]["items"], "TAN-0577")
        self.assertIn("jelöletlen: R03: 2027-02 10%, 2027-03 10% / 50%", task_report.phrase(
            "control_item_availability", "hu", table="Mátrix",
            items=keys["control_item_availability"]["wording"]["items"]))

    def test_a_one_row_matrix_of_a_range_goes_to_the_reviewer(self):
        # X44 (UC16 .52): "szerepkörönként (R01-R06)", one row came back
        self.store.load("szerepkorok", ["Kód", "Név"],
                        [["R%02d" % n, "szerepkör %d" % n] for n in range(1, 7)],
                        source={"file": "szerepkorok.csv"})
        one = "SELECT kod AS \"Szerepkör\", nev AS \"Név\" FROM szerepkorok WHERE kod = 'R01'"
        model = ScriptedModel(
            plan(step("matrix", "matrix", uses=["szerepkorok"], output=True, title="Mátrix")),
            sql(one),
            json.dumps({"cause": "filtered", "fixes": [{"kind": "step", "name": "matrix",
                                                        "sql": one.split(" WHERE")[0]}]}))
        result = office_agent.run("Mátrix szerepkörönként (R01-R06).", self.store,
                                  "WORK PACK: szerepkorok.csv", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertIn("- item_codes_matrix: Mátrix: the request asks for a row of each of its "
                      "items, but missing: R02, R03, R04, R05, R06", model.calls[2]["user"])
        self.assertIn("LEFT JOIN the evidence", model.calls[2]["user"])
        self.assertNotIn("item_missing_", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(result["tables"][0]["rows"]), 6)

    def test_a_table_row_in_a_cell_is_set_or_goes_to_the_reviewer(self):
        # 36/2 (UC16 .53): the source table's row gives the cell's value; one it does not
        # hold goes to the reviewer, and is reported if it stays
        self.store.load("jeloltek", ["Szerepkör", "Jelölt"], [["R01", "Kiss Anna"]],
                        source={"file": "jeloltek.csv"})
        matrix = ("SELECT 'R01' AS \"Szerepkör\", '| R01 | Projektvezető | C szintű "
                  "projektvezetői tanúsítvány | legalább 5 év |' AS \"Kötelező igazolás\", "
                  "'Kiss Anna' AS \"Jelölt\"")
        model = ScriptedModel(
            plan(step("matrix", "matrix", uses=["jeloltek"], output=True, title="Mátrix")),
            sql(matrix))
        result = office_agent.run("Szerepkör-mátrix.", self.store, "WORK PACK: jeloltek.csv",
                                  TableCellsTest.DOC, model=model, lang="Hungarian",
                                  methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"],
                         [["R01", "C szintű projektvezetői tanúsítvány", "Kiss Anna"]])
        unknown = matrix.replace("R01", "R07")
        model = ScriptedModel(
            plan(step("matrix", "matrix", uses=["jeloltek"], output=True, title="Mátrix")),
            sql(unknown), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Szerepkör-mátrix.", self.store, "WORK PACK: jeloltek.csv",
                                  TableCellsTest.DOC, model=model, lang="Hungarian",
                                  methods=False, rules=False)
        self.assertIn("Put one value in each cell", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertEqual(keys["control_cell_table"]["wording"]["items"], "Kötelező igazolás")

    def test_a_reasoning_with_an_invented_threshold_is_reported_not_sent_to_the_reviewer(self):
        # 36/2 (UC14 .53): "legalább 24 hüvelykes" for the bare "6 db kioszk"; 39/2 (UC20
        # .56): the guard and the row asked again set it, the reviewer gets no matrix
        self.store.load("kovetelmenyek", ["Kód", "Leírás"],
                        [["KOV-01", "6 db érintőképernyős sorszámkiadó kioszk"],
                         ["KOV-02", "12 db váróterem-kijelző, legalább 43 hüvelyk"]],
                        source={"file": "kovetelmenyek.csv"})
        matrix = ("SELECT 'KOV-01' AS \"Kód\", '6 db érintőképernyős sorszámkiadó kioszk' AS "
                  "\"Leírás\", '6 db 21,5 hüvelykes érintőképernyős kioszk' AS \"Vállalás\", "
                  "'eltérés' AS \"Állapot\", 'A követelmény legalább 24 hüvelykes kioszkot ír "
                  "elő' AS \"Indoklás\" UNION ALL SELECT 'KOV-02', '12 db váróterem-kijelző, "
                  "legalább 43 hüvelyk', '10 db 43 hüvelykes kijelző', 'eltérés', '12 db "
                  "helyett 10 db'")
        model = ScriptedModel(
            plan(step("matrix", "matrix", uses=["kovetelmenyek"], output=True,
                      title="Megfelelési mátrix")),
            sql(matrix),
            # 37/1: the row asked again still invents the threshold: the mark stays
            json.dumps({"cells": {"Állapot": "eltérés", "Indoklás": "A követelmény legalább "
                                  "24 hüvelykes kioszkot kér"}}, ensure_ascii=False))
        result = office_agent.run("Megfelelési mátrix.", self.store,
                                  "WORK PACK: kovetelmenyek.csv", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertIn("REQUIREMENT (KOV-01): 6 db érintőképernyős sorszámkiadó kioszk",
                      model.calls[2]["user"])
        self.assertEqual(result["steps"][0]["regenerated"][0]["outcome"], "rejected")
        self.assertEqual(len(model.calls), 3)
        self.assertEqual(result["fixes"], [])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["tables"][0]["rows"][0][3], "nem igazolt")
        keys = {control["wording"]["key"]: control for control in result["controls"]
                if control.get("engine")}
        self.assertIn("KOV-01", keys["control_reasoning"]["wording"]["items"])
        self.assertNotIn("control_compliance", keys)
        self.assertIn("követelmény saját sorából", task_report.phrase(
            "control_reasoning", "hu", **{key: value for key, value in
                                          keys["control_reasoning"]["wording"].items()
                                          if key != "key"}))

    def test_a_reasoning_the_reviewer_wrote_again_and_the_guard_accepts_is_kept(self):
        # 37/1 (UC14 .53): one call for the rejected row; the guard checks the new row
        self.store.load("kovetelmenyek", ["Kód", "Leírás"],
                        [["KOV-01", "6 db érintőképernyős sorszámkiadó kioszk"]],
                        source={"file": "kovetelmenyek.csv"})
        matrix = ("SELECT 'KOV-01' AS \"Kód\", '6 db érintőképernyős sorszámkiadó kioszk' AS "
                  "\"Leírás\", '6 db 21,5 hüvelykes érintőképernyős kioszk' AS \"Vállalás\", "
                  "'eltérés' AS \"Állapot\", 'A követelmény legalább 24 hüvelykes kioszkot ír "
                  "elő' AS \"Indoklás\"")
        model = ScriptedModel(
            plan(step("matrix", "matrix", uses=["kovetelmenyek"], output=True,
                      title="Megfelelési mátrix")),
            sql(matrix),
            json.dumps({"cells": {"Állapot": "Teljesül", "Indoklás": "Teljesül: 6 db "
                                  "kioszkot vállal, a követelmény 6 db kioszkot kér."}},
                       ensure_ascii=False))
        result = office_agent.run("Megfelelési mátrix.", self.store,
                                  "WORK PACK: kovetelmenyek.csv", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"][0][3:],
                         ["Teljesül", "Teljesül: 6 db kioszkot vállal, a követelmény 6 db "
                          "kioszkot kér."])
        self.assertEqual(len(model.calls), 3)
        self.assertEqual([(call["role"], call["step"]) for call in result["model_calls"]][2],
                         ("regen", "matrix"))
        self.assertEqual(result["steps"][0]["guarded"], [])
        self.assertEqual(result["steps"][0]["regenerated"][0]["outcome"], "accepted")
        keys = {control["wording"]["key"] for control in result["controls"]
                if control.get("engine")}
        self.assertNotIn("control_reasoning", keys)

    def test_without_dates_the_prompts_and_the_result_are_as_before(self):
        self.store.load("t", ["Azonosító", "Név"], [["TAN-0412", "PMP"]],
                        source={"file": "t.xlsx"})
        model = ScriptedModel(
            plan(step("lista", "list", uses=["t"], output=True, title="Lista")),
            sql("SELECT azonosito AS \"Azonosító\", nev AS \"Név\" FROM t"))
        result = office_agent.run("Lista.", self.store, "WORK PACK: t.xlsx", (), model=model,
                                  lang="Hungarian", methods=False, rules=False)
        self.assertNotIn("Dated validity of the items", model.calls[0]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertFalse([control for control in result["controls"] if control.get("engine")])


class SourceQuestionTest(StoreCase):
    """X44b (UC16 .51): the plan asked whether R04's first-aid certificate is valid to the
    end, with two options neither true; the files answer it (TAN-0630 expires on
    2027-02-28)."""

    # the request's range of roles (R01-R06) is left out: the fixtures hold R04 only, and
    # code_rows() would ask for the other roles' rows
    REQUEST = ("Készíts szerepkörönként forrásolt követelmény-bizonyíték mátrixot. "
               "Jelöld a hiányzó, lejárt vagy ellenőrizetlen igazolást, és írj tisztázó "
               "kérdéseket.")
    R04 = {"name": "r04_elsosegely", "default": "Igen, minden R04-jelölt rendelkezik vele",
           "basis": "R04 elsősegély-igazolás érvényességi feltétele (document_rules sor 22)",
           "why": "",
           "question": "Az R04 szerepkörhöz tartozó elsősegély-igazolás érvényes-e a "
                       "projektzáró dátumig (2027-06-30), vagy hiányzik valakinél?",
           "options": ["Igen, minden R04-jelölt rendelkezik vele",
                       "Nem, hiányzik legalább egy jelöltől"]}
    MATRIX = ("SELECT 'R04' AS \"Szerepkör\", 'D-1055' AS \"Jelölt\", 'TAN-0630' AS "
              "\"Igazolás\", 'lejár 2027-02-28' AS \"Állapot\"")

    def setUp(self):
        super().setUp()
        self.store.load("kompetencia", ["dolgozo_azon", "nev", "jelolt_szerepkor",
                                        "igazolas_azon"],
                        [["D-1055", "Fekete Áron", "R04", "TAN-0628"],
                         ["D-1055", "Fekete Áron", "R04", "TAN-0630"]],
                        source={"file": "UC16__kompetencia_nyilvantartas.csv"})
        self.store.load("tanusitvanyok", ["tanusitvany_azon", "dolgozo_azon", "megnevezes",
                                          "ervenyes_ig"],
                        [["TAN-0628", "D-1055", "Munkavédelmi technikus", "határozatlan"],
                         ["TAN-0630", "D-1055", "Elsősegély-tanfolyam", "2027-02-28"]],
                        source={"file": "UC16__tanusitvanyok_export_2026-11-20.csv"})
        self.texts = [("/d/UC16__szerepkori_kovetelmenyek.md",
                       "Fordulónap: 2026-11-20\nProjektidőszak: 2027-01-04 – 2027-06-30\n"
                       "| R04 | Munkavédelmi koordinátor | elsősegély-igazolás |")]

    def run_task(self, model):
        return office_agent.run(self.REQUEST, self.store, "WORK PACK: UC16", self.texts,
                                model=model, lang="Hungarian", methods=False, rules=False)

    def test_a_question_the_files_answer_is_shown_back_and_not_asked(self):
        matrix = step("matrix", "role matrix", uses=["kompetencia", "tanusitvanyok"],
                      output=True, title="Mátrix")
        model = ScriptedModel(plan(matrix, questions=[self.R04]), plan(matrix),
                              sql(self.MATRIX))
        result = self.run_task(model)
        again = model.calls[1]["user"]
        self.assertIn("These questions of your plan name records the selected files hold: "
                      "Az R04 szerepkörhöz", again)
        self.assertIn("Do not ask them", again)
        self.assertNotEqual(result["status"], office_agent.QUESTION)
        self.assertEqual(result["questions"], [])
        self.assertEqual(result["tables"][0]["rows"], [["R04", "D-1055", "TAN-0630",
                                                        "lejár 2027-02-28"]])

    def test_kept_after_the_second_look_it_offers_none_of_these(self):
        matrix = step("matrix", "role matrix", uses=["kompetencia"], output=True,
                      title="Mátrix")
        model = ScriptedModel(plan(matrix, questions=[self.R04]),
                              plan(matrix, questions=[self.R04]))
        result = self.run_task(model)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual(result["questions"][0]["options"],
                         self.R04["options"] + ["Egyik sem"])

    def test_a_question_naming_an_item_by_its_description_is_shown_back(self):
        # 54/7 (AL10, O2 HU): "hangszigetelő előtétfal: elrendelték-e?" names an item of
        # the price list by its words, no code
        named = dict(self.R04, name="tanfolyam", basis="", default="Nem",
                     question="Elvégezte-e a jelölt az elsősegély-tanfolyamot?",
                     options=["Igen", "Nem"])
        matrix = step("matrix", "role matrix", uses=["kompetencia", "tanusitvanyok"],
                      output=True, title="Mátrix")
        model = ScriptedModel(plan(matrix, questions=[named]), plan(matrix),
                              sql(self.MATRIX))
        result = self.run_task(model)
        self.assertIn("Elvégezte-e a jelölt", model.calls[1]["user"])
        self.assertEqual(result["questions"], [])
        self.assertFalse(office_agent.names_source_item(
            "Melyik árfolyamot alkalmazzuk?", [("t", ["x"], [["Elsősegély-tanfolyam"]])]))
        self.assertFalse(office_agent.names_source_item(
            "Hiányzik az elsősegély-tanfolyam igazolása; melyik fájl tartalmazza?",
            [("t", ["x"], [["Elsősegély-tanfolyam"]])]))

    def test_a_question_naming_nothing_the_sources_hold_is_asked_at_once(self):
        rule = dict(self.R04, name="arfolyam", basis="",
                    question="Melyik árfolyamot alkalmazzuk az R09 szerepkörnél?",
                    options=["MNB", "ECB", "Egyik sem"])
        model = ScriptedModel(plan(step("matrix", uses=["kompetencia"], output=True),
                                   questions=[rule]))
        result = self.run_task(model)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(result["status"], office_agent.QUESTION)
        self.assertEqual(result["questions"][0]["options"], ["MNB", "ECB", "Egyik sem"])

    JOIN = ("SELECT k.jelolt_szerepkor AS \"Szerepkör\", k.dolgozo_azon AS \"Jelölt\", "
            "t.tanusitvany_azon AS \"Igazolás\", t.megnevezes AS \"Megnevezés\", CASE WHEN "
            "t.ervenyes_ig = '2027-02-28' THEN 'lejár 2027-02-28' ELSE 'érvényes' END AS "
            "\"Állapot\" FROM kompetencia k JOIN tanusitvanyok t ON %s")

    def test_rows_a_join_repeats_are_taken_out_by_the_engine(self):
        # .51: D-1055 has two R04 rows; joined on the person, each certificate came twice.
        # AJ2: the sources hold each certificate once: the engine takes the copies out
        # before any check reads the table, no reviewer call needed
        matrix = step("matrix", "role matrix", uses=["kompetencia", "tanusitvanyok"],
                      output=True, title="Mátrix")
        model = ScriptedModel(plan(matrix), sql(self.JOIN % "t.dolgozo_azon = k.dolgozo_azon"))
        result = self.run_task(model)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([row[2] for row in result["tables"][0]["rows"]],
                         ["TAN-0628", "TAN-0630"])
        control = result["controls"][-1]
        self.assertEqual((control["wording"]["key"], control["status"], control["wording"]["n"]),
                         ("control_repeats_removed", office_agent.CHECK_PASSED, 2))

    def test_an_expiring_item_called_expired_is_mended_in_a_second_round(self):
        # .51 retest: TAN-0630 (valid until 2027-02-28) listed as "lejárt igazolás"
        matrix = step("matrix", "role matrix", uses=["kompetencia", "tanusitvanyok"],
                      output=True, title="Mátrix")
        expired = ("SELECT 'R04' AS \"Szerepkör\", 'D-1055' AS \"Jelölt\", 'TAN-0630' AS "
                   "\"Igazolás\", '2027-02-28' AS \"Érvényes\", 'lejárt igazolás' AS \"Hiány\"")
        expiring = expired.replace("lejárt igazolás", "lejár a projekt alatt")
        model = ScriptedModel(
            plan(matrix), sql(expired),
            json.dumps({"cause": "-", "fixes": [{"name": "matrix", "sql": expired + " "}]}),
            json.dumps({"cause": "-", "fixes": [{"name": "matrix", "sql": expiring}]}))
        result = self.run_task(model)
        self.assertEqual(len(model.calls), 4)
        self.assertIn("- item_mislabel_matrix: Mátrix: rows call TAN-0630 expired, though it "
                      "is valid on the reference date (2026-11-20)", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"],
                         [["R04", "D-1055", "TAN-0630", "2027-02-28", "lejár a projekt alatt"]])

    # .51 retest: the overview joined "R04 Munkavédelmi koordinátor" on the bare "R04"
    OVERVIEW = ("SELECT r.kod AS \"Szerepkör\", k.dolgozo_azon AS \"Jelölt\" FROM "
                "(SELECT %s AS kod) r LEFT JOIN kompetencia k ON k.jelolt_szerepkor = r.kod")

    def test_a_column_no_row_fills_goes_to_the_reviewer(self):
        self.texts = []  # no reference date: no dated item judged
        overview = step("overview", "roles and candidates", uses=["kompetencia"],
                        output=True, title="Áttekintés")
        fixed = (self.OVERVIEW % "'R04'").replace("SELECT r.kod", "SELECT DISTINCT r.kod")
        model = ScriptedModel(
            plan(overview), sql(self.OVERVIEW % "'R04 Munkavédelmi koordinátor'"),
            json.dumps({"cause": "the key held the role's name",
                        "fixes": [{"kind": "step", "name": "overview", "sql": fixed}]}))
        result = self.run_task(model)
        self.assertIn("- content_empty_jelolt: Áttekintés: the column Jelölt is empty in every "
                      "row\n  The engine's check of the output rows; correct the output step "
                      "whose rows break it.\n  No row fills it: the join or lookup that fills "
                      "it matches nothing.", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["R04", "D-1055"]])

    def test_a_column_the_reviewer_leaves_empty_is_reported_once(self):
        overview = step("overview", "roles and candidates", uses=["kompetencia"],
                        output=True, title="Áttekintés")
        model = ScriptedModel(plan(overview),
                              sql(self.OVERVIEW % "'R04 Munkavédelmi koordinátor'"),
                              json.dumps({"cause": "-", "fixes": []}))
        result = self.run_task(model)
        self.assertEqual(len(model.calls), 3)
        self.assertNotEqual(result["status"], office_agent.DONE)
        self.assertEqual([control["name"] for control in result["controls"]
                          if control["status"] == office_agent.CHECK_FAILED],
                         ["content_empty_jelolt"])

    def test_a_control_a_correction_broke_is_written_again(self):
        # .51 retest, round 3: the correction renamed a column, the plan's control lost it
        matrix = step("matrix", "role matrix", uses=["kompetencia", "tanusitvanyok"],
                      output=True, title="Mátrix")
        rule = {"name": "jelolve", "rule": "Every row is marked.", "uses": ["matrix"]}
        expired = ("SELECT 'R04' AS \"Szerepkör\", 'TAN-0630' AS \"Igazolás\", "
                   "'lejárt igazolás' AS \"Hiány\"")
        expiring = ("SELECT 'R04' AS \"Szerepkör\", 'TAN-0630' AS \"Igazolás\", "
                    "'lejár 2027-02-28' AS \"Jelzés\"")
        model = ScriptedModel(
            plan(matrix, controls=[rule]), sql(expired),
            json.dumps({"controls": [{"name": "jelolve",
                                      "sql": "SELECT * FROM matrix WHERE hiany IS NULL"}]}),
            json.dumps({"cause": "-", "fixes": [{"name": "matrix", "sql": expiring}]}),
            json.dumps({"controls": [{"name": "jelolve",
                                      "sql": "SELECT * FROM matrix WHERE jelzes IS NULL"}]}))
        result = self.run_task(model)
        self.assertEqual(len(model.calls), 5)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual([(control["name"], control["status"]) for control in result["controls"]],
                         [("jelolve", office_agent.CHECK_PASSED)])

    def test_mislabeled(self):
        found = item_checks.validity(self.store, self.texts, self.REQUEST)
        self.assertEqual([(item["label"], item["status"]) for item in found["items"]],
                         [("TAN-0630", "expires")])
        outputs = [{"name": "Hiányok", "rows": [["D-1055", "2027-02-28", "lejárt igazolás"],
                                                 ["D-1055", "TAN-0630", "nem lejárt"]]},
                   {"name": "Mátrix", "rows": [["TAN-0630", "lejár 2027-02-28-án"],
                                               ["TAN-0628", "lejárt"]]}]
        self.assertEqual(item_checks.mislabeled(found, outputs), [("Hiányok", ["TAN-0630"])])
        # .51 retest: the row names only the holder and the certificate's title
        holder = [{"name": "Mátrix", "rows": [["R04", "D-1055", "Elsősegély-tanfolyam",
                                               "lejárt igazolás"]]}]
        self.assertEqual(item_checks.mislabeled(found, holder), [("Mátrix", ["TAN-0630"])])
        # a holder with an expired item of his own may be called expired
        self.store.load("tanusitvanyok_2", ["tanusitvany_azon", "dolgozo_azon", "ervenyes_ig"],
                        [["TAN-0412", "D-1055", "2026-10-31"]],
                        source={"file": "UC16__tanusitvanyok_2.csv"})
        found = item_checks.validity(self.store, self.texts, self.REQUEST)
        self.assertEqual(item_checks.mislabeled(found, holder), [])

    def test_repeats(self):
        outputs = [{"name": "Mátrix", "rows": [["R04", "D-1055", "TAN-0630"],
                                               ["R04", "D-1055", "TAN-0630"],
                                               ["R04", "D-1055", "TAN-0628"]]},
                   {"name": "Összeg", "rows": [["a", 10], ["a", 10]]}]
        self.assertEqual(item_checks.repeats(self.store, outputs),
                         [("Mátrix", 1, ["D-1055", "R04", "TAN-0630"],
                           ["R04", "D-1055", "TAN-0630"])])
        # a source with rows equal in every column: a copy may be the data
        self.store.load("szamlak", ["szam", "osszeg"], [["SZ-001", 10], ["SZ-001", 10]],
                        source={"file": "szamlak.csv"})
        self.assertEqual(item_checks.repeats(self.store, outputs), [])

    def test_ids_and_source_ids(self):
        self.assertEqual(item_checks.ids("Az R04 (D-1055, TAN-0630) és az ISO 9001?"),
                         {"R04", "D-1055", "TAN-0630", "ISO 9001"})
        held = item_checks.source_ids(self.store, self.texts)
        self.assertTrue({"R04", "D-1055", "TAN-0628", "TAN-0630"} <= held)
        self.assertNotIn("R09", held)


if __name__ == "__main__":
    unittest.main()
