import json
import unittest
from unittest import mock

import office_agent
import task_report
import uniform_checks
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

REGISTER = ("register", ["Tevékenység", "Adatfeldolgozó"],
            [["Bérszámfejtés", "Példa Bérszámfejtő Kft."], ["IT", "Rendszergazda Kft."],
             ["Támogatás", "Rendszergazda Plusz Kft."], ["Mentés", "Adatpark Kft."],
             ["Hírlevél", "Hírlevél Szolgáltató Kft."]])
PRICES = ("prices", ["Item code", "Description", "Net unit price (USD)"],
          [["PM-01", "Waterproofing", 19], ["PM-02", "Fence", 33], ["PM-03", "Plinth", 25],
           ["PM-04", "Sockets", 22], ["PM-06", "Rainwater", 25]])


class VerdictsTest(unittest.TestCase):
    """AK2 (.68): every processor of the register "no agreement"."""

    def output(self, verdicts, title="Adatfeldolgozók"):
        return {"name": title, "columns": ["Adatfeldolgozó", "Szerződés"],
                "rows": [[row[1], verdict] for row, verdict in zip(REGISTER[2], verdicts)]}

    def test_every_item_of_the_register_judged_alike(self):
        found = uniform_checks.verdicts([self.output(["nincs szerződés"] * 5)], [REGISTER])
        self.assertEqual(found, [("Adatfeldolgozók", "Szerződés", "nincs szerződés", 5,
                                  "register")])

    def test_mixed_verdicts_or_a_list_of_some_items_pass(self):
        mixed = ["van"] * 2 + ["nincs szerződés"] * 3
        self.assertEqual(uniform_checks.verdicts([self.output(mixed)], [REGISTER]), [])
        some = {"name": "Hiányzó szerződések", "columns": ["Adatfeldolgozó", "Szerződés"],
                "rows": [["Rendszergazda Plusz Kft.", "nincs"], ["Adatpark Kft.", "nincs"],
                         ["Iratőr Kft.", "nincs"], ["Futár Kft.", "nincs"]]}
        self.assertEqual(uniform_checks.verdicts([some], [REGISTER]), [])

    def test_the_same_positive_verdict_everywhere_passes(self):
        self.assertEqual(uniform_checks.verdicts([self.output(["egyezik"] * 5)], [REGISTER]),
                         [])
        self.assertEqual(uniform_checks.verdicts([self.output(["van szerződés"] * 5)],
                                                 [REGISTER]), [])

    def test_every_compared_item_differs_beside_the_unmatched_ones(self):
        """AL5 (.69, HU): "Nem" under "Adószám egyezik-e" in every row with an agreement,
        "Nincs szerződés" in the others."""
        output = {"name": "Adatfeldolgozók", "columns": ["Adatfeldolgozó", "Adószám egyezik-e"],
                  "rows": [[row[1], verdict] for row, verdict in zip(
                      REGISTER[2], ["Nem"] * 4 + ["Nincs szerződés"])]}
        self.assertEqual(uniform_checks.verdicts([output], [REGISTER]),
                         [("Adatfeldolgozók", "Adószám egyezik-e", "Nem", 4, "register")])
        output["rows"][0][1] = "Igen"
        self.assertEqual(uniform_checks.verdicts([output], [REGISTER]), [])


class LookupsTest(unittest.TestCase):
    """AK1 (.68, EN): USD 19, the first unit price, for every extra work item."""

    ROWS = [["PM-01", 45, 19, 855], ["PM-03", 30, 19, 570], ["PM-04", 12, 19, 228],
            ["PM-06", 10, 19, 190], ["TOTAL", None, None, 1843]]

    def output(self, rows):
        return {"name": "Settlement", "columns": ["Item code", "Quantity", "Unit price", "Net"],
                "rows": rows}

    def test_one_price_for_items_whose_prices_differ(self):
        [(title, column, value, key, wrong)] = uniform_checks.lookups(
            [self.output(self.ROWS)], [PRICES])
        self.assertEqual((title, column, value, key), ("Settlement", "Unit price", 19,
                                                       "Item code"))
        self.assertEqual(wrong, [("PM-03", 25), ("PM-04", 22), ("PM-06", 25)])

    def test_each_items_own_price_or_one_price_of_the_source_pass(self):
        rows = [["PM-01", 45, 19, 855], ["PM-03", 30, 25, 750], ["PM-04", 12, 22, 264]]
        self.assertEqual(uniform_checks.lookups([self.output(rows)], [PRICES]), [])
        rows = [["PM-03", 30, 25, 750], ["PM-06", 10, 25, 250], ["PM-03b", 1, 25, 25]]
        self.assertEqual(uniform_checks.lookups([self.output(rows)], [PRICES]), [])


class ClearRowsTest(unittest.TestCase):
    """AL13 (.69, DE): "Fehlende Belege" listing all 38 items, the fine ones with "OK"."""

    COLUMNS = ["Belegnr.", "Betrag", "Status"]
    FINE = [["B-2611-%d" % number, 50.0, "OK"] for number in range(101, 106)]

    def test_a_list_of_the_missing_with_fine_rows_is_found(self):
        rows = self.FINE + [["B-2611-108", 47.0, "Beleg fehlt"]]
        for title in ("Fehlende Belege", "Hiányzó bizonylatok", "Missing receipts",
                      "Fehlerhafte Abrechnungen"):
            output = {"name": title, "columns": self.COLUMNS, "rows": rows}
            self.assertEqual(uniform_checks.clear_rows([output]),
                             [(title, "Status", [0, 1, 2, 3, 4], 6)])

    def test_a_list_of_the_missing_naming_every_item_of_a_source_is_found(self):
        # AL13 (.69 DE): the status of all 38 positions under "Fehlende Belege"
        source = ("abrechnung", ["Belegnr.", "Betrag"],
                  [["B-%d" % number, 50.0] for number in range(1, 7)])
        every = [["B-%d" % number, "Ja" if number > 2 else "Nein"] for number in range(1, 7)]
        output = {"name": "Fehlende Belege", "columns": ["Belegnr.", "Status"],
                  "rows": every}
        self.assertEqual(uniform_checks.full_lists([output], [source]),
                         [("Fehlende Belege", 6, "abrechnung")])
        some = dict(output, rows=every[:2])
        status = dict(output, name="Fehlende Belege – Prüfstatus jeder Position")
        self.assertEqual(uniform_checks.full_lists([some, status], [source]), [])

    def test_only_the_exceptions_or_a_full_check_pass(self):
        gaps = {"name": "Fehlende Belege", "columns": self.COLUMNS,
                "rows": [["B-2611-108", 47.0, "Beleg fehlt"],
                         ["B-2611-115", 133.0, "Betragsabweichung"]]}
        every = {"name": "Prüfung aller Belege", "columns": self.COLUMNS,
                 "rows": self.FINE + [["B-2611-108", 47.0, "Beleg fehlt"]]}
        self.assertEqual(uniform_checks.clear_rows([gaps, every]), [])

    def test_a_row_with_a_problem_in_another_cell_is_no_clear_row(self):
        output = {"name": "Fehlerhafte Abrechnungen",
                  "columns": ["Belegnr.", "Beleg", "Betrag"],
                  "rows": [["B-2611-115", "OK", "Betragsabweichung"]]}
        self.assertEqual(uniform_checks.clear_rows([output]), [])

    def test_receipt_categories_and_headers_are_whole_words(self):
        self.assertEqual(uniform_checks._category("madár"), "")
        self.assertEqual(uniform_checks._category("Abfahrt"), "")
        self.assertIsNone(uniform_checks._RECEIPT_TYPE.search("Typologie"))
        self.assertIsNone(uniform_checks._RECEIPT_TYPE.search("artificial"))

    def test_o4_false_rows_match_one_specific_register_row(self):
        people = ["Fodor Ágnes", "Takács Levente", "Simon Krisztina",
                  "Vida Henrietta", "Orbán Zsolt"]
        kinds = ["Bahnfahrkarte", "Hotel", "Mahlzeit", "Taxi"]
        register_rows = []
        false_rows = []
        for person_number, person in enumerate(people):
            for item_number, kind in enumerate(kinds):
                amount = 25 + person_number * 10 + item_number
                date = "2026-11-%02d" % (10 + person_number)
                receipt = "B-%d-%d" % (person_number, item_number)
                register_rows.append([receipt, kind, date, amount, person])
                false_rows.append([person, kind, None, amount, date,
                                   "nicht im Belegverzeichnis"])
        register = ("register", ["Belegnummer", "Typ", "Datum", "Betrag",
                                  "Mitarbeiter"], register_rows)
        output = {"name": "Fehlende Belege", "columns": [
            "Mitarbeiter", "Typ", "Belegnummer", "Betrag", "Datum", "Status"],
            "rows": false_rows + [
                ["Rácz Dániel", "Taxi", "B-2611-121", 6800,
                 "2026-11-17", "nicht im Belegverzeichnis"],
                ["Fodor Ágnes", "Hotel", "B-2611-133", 76000,
                 "2026-11-19", "Limit überschritten"],
                ["Pásztor Márk", "Kilometer", None, 14040,
                 "2026-11-23", "Fahrtenbuch fehlt"],
            ]}
        found = uniform_checks.false_receipt_rows([output], [register])
        self.assertEqual(found, [("Fehlende Belege", list(range(20)), 23)])

        # The one-register-row/one-output-row rule also keeps a second alleged missing trip.
        duplicate = dict(output, rows=[
            ["Fodor Ágnes", "Bahnfahrkarte", None, 25, "2026-11-10",
             "nicht im Belegverzeichnis"],
            ["Fodor Ágnes", "Bahnfahrkarte", None, 25, "2026-11-10",
             "nicht im Belegverzeichnis"],
        ])
        self.assertEqual(uniform_checks.false_receipt_rows([duplicate], [register]),
                         [("Fehlende Belege", [0], 2)])

    def test_english_o4_aliases_trim_and_keep_registered_rows_exactly(self):
        register = ("receipt register", ["Receipt no.", "Type", "Date", "Amount", "Employee"], [
            ["B-1", "Train ticket", "2026-11-10", 25, "Fodor Agnes"],
            ["B-2", "Accommodation", "2026-11-10", 190, "Fodor Agnes"],
            ["B-3", "Meal", "2026-11-10", 20, "Other Employee"],
        ])
        output = {"name": "Missing receipts", "columns": [
            "Employee", "Item", "Receipt no.", "Amount", "Trip date", "Status"], "rows": [
                ["Fodor Agnes", "train_ticket_amount_19", None, 25, "2026-11-10", "no receipt attached"],
                ["Fodor Agnes", "Train ticket", None, 25, "2026-11-11", "no receipt attached"],
                ["Racz Daniel", "Taxi", "B-9", 17, "2026-11-17", "missing receipt"],
            ]}
        self.assertEqual(uniform_checks.false_receipt_rows([output], [register]),
                         [("Missing receipts", [0], 3)])

    def test_limit_table_drops_rows_within_the_displayed_limit(self):
        output = {"name": "Grenzwertüberschreitungen", "columns": [
            "Employee", "Item", "Amount (Ft)", "Quantity", "Limit (Ft)"], "rows": [
                ["Fodor Ágnes", "Accommodation", 76000, "2 nights", 32000],
                ["Orban Zsolt", "Meal", 9000, "1 day", 9000],
                ["Pásztor Márk", "Taxi", 6800, "1 item", None],
            ]}
        self.assertEqual(uniform_checks.false_limit_rows([output], []),
                         [("Grenzwertüberschreitungen", [1], 3)])

    def test_o4_english_unrequested_and_wrong_limit_rows_are_disproved(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Quantity",
                             "Receipt no."], [
            ["Orban Zsolt", "Own-car mileage", "2026-11-26", 6300, "140 km", "UT-5"],
            ["Pasztor Mark", "Own-car mileage", "2026-11-23", 7020, "156 km", "not attached"],
        ])
        bad = {"name": "Exceeded limits", "columns": [
            "Employee", "Expense type", "Date", "Amount", "Rate", "Allowed", "Difference",
            "Status"], "rows": [
                ["Orban Zsolt", "Own-car mileage", "2026-11-26", 6300, 45, 6255, 1,
                 "limit exceeded"],
                ["Pasztor Mark", "Own-car mileage", "2026-11-23", 7020, 45, 6975, 1,
                 "limit exceeded"],
            ]}
        self.assertEqual(uniform_checks.false_limit_rows([bad], [claims]),
                         [("Exceeded limits", [0, 1], 2)])
        deadline = {"name": "Review checklist", "rows": [
            ["Fodor Agnes", "Overdue submission", "Settlement deadline was exceeded"]]}
        request = "Review: where is a receipt missing or a limit exceeded?"
        self.assertEqual(uniform_checks.unrequested_deadline_rows(request, [deadline]),
                         [("Review checklist", [0], 1)])

    def test_hu_missing_trip_log_row_in_limit_table_survives(self):
        output = {"name": "Limitet túllépő tételek", "columns": [
            "Employee", "Item", "Date", "Amount", "Rate", "Excess", "Reason"], "rows": [[
                "Pásztor Márk", "Saját gépkocsi km-térítés", "2026-11-23", 7020,
                45, 7020, "Hiányzó útnyilvántartás: nincs csatolva"]]}
        self.assertEqual(uniform_checks.false_limit_rows([output], []), [])

    def test_hu_false_complete_run_mends_fodor_pasztor_and_racz(self):
        outputs = [{"name": "Hi\u00e1nyz\u00f3 bizonylatok", "columns": [
            "Employee", "Item", "Date", "Amount", "Receipt no.", "Issue"], "rows": []},
                   {"name": "Sz\u00e1ll\u00e1skorl\u00e1t", "columns": [
            "Employee", "Item", "Date", "Amount", "Quantity", "Limit", "Excess"], "rows": []}]
        texts = [
            ("policy.pdf", "Sz\u00e1ll\u00e1s: legfeljebb 32 000 Ft/\u00e9j; saj\u00e1t g\u00e9pkocsi 45 Ft/km"),
            ("fodor.docx", "Munkav\u00e1llal\u00f3 Fodor \u00c1gnes Munkak\u00f6r projektvezet\u0151 "
                           "Sz\u00e1ll\u00e1s 2026. 11. 19. Mosoni Duna Hotel 2 \u00e9j 76 000"),
            ("pasztor.xlsx", "Munkav\u00e1llal\u00f3 P\u00e1sztor M\u00e1rk Munkak\u00f6r szervizm\u00e9rn\u00f6k "
                              "2026. 11. 23. 7 020 \u00fatnyilv\u00e1ntart\u00e1s: nincs csatolva "
                              "2026. 11. 24. 7 020 \u00fatnyilv\u00e1ntart\u00e1s: nincs csatolva"),
            ("racz.docx", "Munkav\u00e1llal\u00f3 R\u00e1cz D\u00e1niel Munkak\u00f6r szerviztechnikus "
                           "Taxi 2026. 11. 17. 6 800 B-2611-121"),
        ]
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-2611-133", "Hotel", "Fodor \u00c1gnes"], ["B-2611-143", "Hotel", "P\u00e1sztor M\u00e1rk"]])
        receipts = uniform_checks.required_receipt_gaps(outputs, [register], texts)
        limits = uniform_checks.required_limit_gaps(outputs, [register], texts)
        self.assertTrue(any(item[0] == "P\u00e1sztor M\u00e1rk" for item in receipts))
        self.assertTrue(any(item[0] == "R\u00e1cz D\u00e1niel" for item in receipts))
        self.assertTrue(any(item[0] == "Fodor \u00c1gnes" for item in limits))

    def test_required_gaps_survive_replacement_char_source_text(self):
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-1", "Hotel", "Other"], ["B-2", "Taxi", "Another"]])
        texts = [
            ("policy.pdf", "Sz\ufffdll\ufffds: legfeljebb 32 000 Ft/\ufffdj"),
            ("fodor.docx", "Munkav\ufffdllal\ufffd Fodor \u00c1gnes Munkak\ufffdr vezet\ufffd "
                            "Sz\ufffdll\ufffds 2026. 11. 19. Hotel 2 \ufffdj 76 000"),
            ("racz.docx", "Munkav\ufffdllal\ufffd R\u00e1cz D\u00e1niel Munkak\ufffdr technikus "
                          "Taxi 2026. 11. 17. 6 800 B-2611-121"),
        ]
        receipts = uniform_checks.required_receipt_gaps([], [register], texts)
        limits = uniform_checks.required_limit_gaps([], [register], texts)
        self.assertTrue(any(item[0] == "R\u00e1cz D\u00e1niel" for item in receipts))
        self.assertTrue(any(item[0] == "Fodor \u00c1gnes" for item in limits))

    def test_required_receipt_gap_infers_employee_from_source_name(self):
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-2611-143", "Hotel", "P\u00e1sztor M\u00e1rk"], ["B-2611-133", "Hotel", "Fodor \u00c1gnes"]])
        claim = ("kikuldetes_5_pasztor_elszamolas",
                 ["T\u00e9tel", "D\u00e1tum", "Mennyis\u00e9g", "\u00d6sszeg (Ft)",
                  "Bizonylatsz\u00e1m / \u00fatnyilv\u00e1ntart\u00e1s"], [[
                      "Saj\u00e1t g\u00e9pkocsi km-t\u00e9r\u00edt\u00e9s", "2026-11-23", "156 km",
                      7020, "\u00fatnyilv\u00e1ntart\u00e1s: nincs csatolva"]])
        gaps = uniform_checks.required_receipt_gaps([], [register, claim], [])
        self.assertTrue(any(item[0] == "P\u00e1sztor M\u00e1rk" and item[4] == "2026-11-23"
                            for item in gaps))

    def test_raw_receipt_gap_accepts_english_finding_without_receipt_id(self):
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-1", "Hotel", "Other"], ["B-2", "Taxi", "Another"]])
        output = {"name": "Review checklist", "columns": [
            "Employee", "Date", "Amount", "Item", "Issue"], "rows": [[
                "Racz Daniel", "2026-11-17", 6800, "Taxi", "Missing receipt"]]}
        texts = [("racz.docx", "Employee Racz Daniel Occupation Technician "
                               "Taxi 2026. 11. 17. 6 800 B-2611-121")]
        self.assertEqual(uniform_checks.required_receipt_gaps([output], [register], texts), [])

    def test_german_position_table_consolidates_pasztor_legs(self):
        gaps = [
            ("P\u00e1sztor M\u00e1rk", "Saj\u00e1t g\u00e9pkocsi km-t\u00e9r\u00edt\u00e9s",
             "not attached", 7020, "2026-11-23", "claims"),
            ("P\u00e1sztor M\u00e1rk", "Saj\u00e1t g\u00e9pkocsi km-t\u00e9r\u00edt\u00e9s",
             "not attached", 7020, "2026-11-24", "claims")]
        output = {"name": "Pr\u00fcfliste", "columns": [
            "Mitarbeiter", "Position", "Datum", "Betrag", "Belegnummer", "Gesamtbefund"],
            "rows": [["P\u00e1sztor M\u00e1rk", "Saj\u00e1t g\u00e9pkocsi km-t\u00e9r\u00edt\u00e9s",
                       "2026-11-23", 7020, "not attached", "Beleg fehlt"], [
                       "P\u00e1sztor M\u00e1rk", "Saj\u00e1t g\u00e9pkocsi km-t\u00e9r\u00edt\u00e9s",
                       "2026-11-24", 7020, "not attached", "Beleg fehlt"]]}
        second = dict(output, name="Beleg-Ausnahmen")
        repairs = uniform_checks.receipt_claim_repairs(
            [output, second], uniform_checks.receipt_claim_groups(gaps), "German")
        self.assertEqual(len(repairs), 2)
        self.assertTrue(all(repair["complete"] for repair in repairs))
        self.assertEqual((repairs[0]["row"][2], repairs[0]["row"][3]),
                         ("2026-11-23 - 2026-11-24", 14040))

    def test_required_limit_gap_reads_docx_markdown_employee_and_claim(self):
        texts = [
            ("policy.pdf", "Sz\u00e1ll\u00e1s\nlegfeljebb 32 000 Ft / \u00e9j"),
            ("fodor.docx", "| **Munkav\u00e1llal\u00f3** | Fodor \u00c1gnes |\n"
                           "| **Munkak\u00f6r** | projektvezet\u0151 |\n"
                           "| Sz\u00e1ll\u00e1s | 2026. 11. 19. | Hotel | 2 \u00e9j | 76 000 | B-2611-133 |"),
        ]
        gaps = uniform_checks.required_limit_gaps([], [], texts)
        self.assertTrue(any(item[0] == "Fodor \u00c1gnes" and item[-1] == 12000 for item in gaps))

    def test_required_gaps_read_hu_en_de_and_da_source_labels(self):
        register = ("register", ["Receipt no.", "Type", "Employee"], [["B-1", "Hotel", "Other"], ["B-2", "Taxi", "Another"]])
        cases = (
            ("en", "Employee Jane Doe Occupation Analyst Taxi 2026. 11. 17. 6 800 B-2611-777",
             "Policy: accommodation 32 000 per night", True),
            ("de", "Mitarbeiterin Jane Doe Beruf Analyst Taxi 2026. 11. 17. 6 800 B-2611-777",
             "Regel: Unterkunft 32 000 je Nacht", True),
            ("da", "Medarbejder Jane Doe Stilling Analyst Taxi 2026. 11. 17. 6 800 B-2611-777",
             "Regel: overnatning 32 000 per nat", True),
        )
        for label, claim, policy, expected in cases:
            with self.subTest(label=label):
                texts = [("policy", policy), ("claim", claim)]
                gaps = uniform_checks.required_receipt_gaps([], [register], texts)
                self.assertEqual(bool(gaps), expected)
        english_limit = [
            ("policy", "Accommodation: 32 000 per night"),
            ("claim", "Employee Fodor \u00c1gnes Occupation Lead "
                       "Accommodation 2026. 11. 19. 2 nights 76 000"),
        ]
        self.assertTrue(uniform_checks.required_limit_gaps([], [], english_limit))
        german_limit = [
            ("policy", "Unterkunft: 32.000 je Nacht"),
            ("claim", "Mitarbeiter Fodor \u00c1gnes Position Lead "
                       "Unterkunft 2026. 11. 19. 2 Nacht 76.000"),
        ]
        self.assertTrue(uniform_checks.required_limit_gaps([], [], german_limit))

    def test_item_level_findings_are_not_compared_with_settlement_totals(self):
        output = {"name": "Items with missing or unlisted receipts", "columns": [
            "Employee", "Item type", "Date", "Amount (Ft)", "Receipt ref", "Issue"],
            "rows": [
                ["Pásztor Márk", "Own-car mileage", "2026-11-23", 7020,
                 "not attached", "missing receipt"],
                ["Pásztor Márk", "Own-car mileage", "2026-11-24", 7020,
                 "not attached", "missing receipt"],
                ["Rácz Dániel", "Taxi", "2026-11-17", 6800,
                 "B-2611-121", "receipt not in register"],
            ]}
        texts = [("pasztor.xlsx", "Munkavállaló Pásztor Márk Összesen 60 340 Ft"),
                 ("racz.docx", "Munkavállaló Rácz Dániel Munkakör szerviztechnikus "
                               "Összesen igényelt: 63 740 Ft")]
        self.assertEqual(uniform_checks.wrong_claim_total_rows([output], texts), [])
        limit = {"name": "Items exceeding policy limits", "columns": [
            "Employee", "Item type", "Date", "Amount (Ft)", "Limit", "Excess", "Issue"],
            "rows": [["Fodor Ágnes", "Accommodation", "2026-11-19", 76000,
                      32000, 12000, "Accommodation exceeds 32,000 Ft/night limit"]]}
        self.assertEqual(uniform_checks.wrong_claim_total_rows([limit], texts), [])

    def test_aggregate_limit_finding_keeps_positive_excess(self):
        output = {"name": "Items exceeding policy limits", "columns": [
            "Employee", "Item", "Amount", "Allowed amount", "Excess", "Issue"], "rows": [[
                "Fodor Ágnes", "Accommodation", 76000, 64000, 12000,
                "Accommodation exceeds 32 000 Ft/éj limit"], [
                "Orbán Zsolt", "Meal", 9000, 9000, 0, "within limit"]]}
        self.assertEqual(uniform_checks.false_limit_rows([output], []),
                         [("Items exceeding policy limits", [1], 2)])

    def test_o4_existing_limit_finding_uses_numeric_equality(self):
        output = {"name": "Limits", "rows": [[
            "Fodor \u00c1gnes", "Sz\u00e1ll\u00e1s", "2026-11-19", 76000, "2 \u00e9j", 32000, 12000]]}
        sources = [("claims", ["Employee", "Item type", "Date", "Amount", "Quantity"], [[
            "Fodor \u00c1gnes", "Sz\u00e1ll\u00e1s", "2026-11-19", 76000, "2 \u00e9j"]])]
        texts = [("policy", "Sz\u00e1ll\u00e1s: legfeljebb 32 000 Ft/\u00e9j")]
        self.assertEqual(uniform_checks.required_limit_gaps([output], sources, texts), [])
        raw = [("policy", "Szállás: legfeljebb 32 000 Ft/éj"),
               ("fodor.docx", "| **Munkavállaló** | Fodor Ágnes | "
                              "| **Munkakör** | vezető | "
                              "| Szállás | 2026. 11. 19. | Hotel | 2 éj | 76 000 |")]
        self.assertEqual(uniform_checks.required_limit_gaps([output], [], raw), [])

    def test_o4_limit_excess_uses_all_units_not_only_one_night(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Quantity",
                             "Receipt no."], [
            ["Fodor Ágnes", "Accommodation", "2026-11-19", 76000, "2 nights", "B-133"],
        ])
        output = {"name": "Limit exceedances", "columns": [
            "Employee", "Expense type", "Date", "Amount", "Limit", "Excess"], "rows": [
                ["Fodor Ágnes", "Accommodation", "2026-11-19", 76000, 32000, 6000],
            ]}
        self.assertEqual(uniform_checks.wrong_limit_rows([output], [claims]),
                         [("Limit exceedances", [0], 1)])

    def test_raw_o4_text_mends_pasztor_and_fodor(self):
        receipt = uniform_checks.required_receipt_gaps([], [
            ("receipt register", ["Receipt no.", "Type", "Employee"], [
                ["B-1", "Hotel", "Pásztor Márk"], ["B-2", "Taxi", "Rácz Dániel"]])], [
            ("pasztor.xlsx", "Munkavállaló Pásztor Márk Munkakör szervizmérnök "
                              "2026. 11. 23. Eger 156 km 7 020 útnyilvántartás: nincs csatolva "
                              "2026. 11. 24. Eger 156 km 7 020 útnyilvántartás: nincs csatolva")])
        self.assertEqual([(row[0], row[3], row[4]) for row in receipt], [
            ("Pásztor Márk", 14040, "2026-11-23 - 2026-11-24")])
        policy = [("policy.pdf", "Sz\u00e1ll\u00e1s: 32 000 Ft/\u00e9j; "
                                  "saj\u00e1t g\u00e9pkocsi 45 Ft/km")]
        claim = [("fodor.docx", "Munkav\u00e1llal\u00f3 Fodor \u00c1gnes Munkak\u00f6r projektvezet\u0151 "
                               "Sz\u00e1ll\u00e1s 2026. 11. 19. Mosoni Duna Hotel 2 \u00e9j 76 000")]
        gaps = uniform_checks.required_limit_gaps([], [], policy + claim)
        self.assertEqual([(g[0], g[3], g[6], g[7], g[8]) for g in gaps], [
            ("Fodor \u00c1gnes", 76000.0, 2.0, 32000.0, 12000.0)])

    def test_o4_fodor_hotel_limit_is_detected_from_source_quantity_and_policy(self):
        claims = ("claims", ["Employee", "Item type", "Date", "Amount", "Quantity",
                             "Receipt no."], [
            ["Fodor \u00c1gnes", "Accommodation", "2026-11-19", 76000, "2 nights", "B-133"],
            ["Simon Krisztina", "Accommodation", "2026-11-10", 61000, "2 nights", "B-111"],
        ])
        texts = [("policy.pdf", "Sz\u00e1ll\u00e1s: legfeljebb 32 000 Ft/\u00e9j; "
                                "saj\u00e1t g\u00e9pkocsi 45 Ft/km")]
        self.assertEqual(uniform_checks.required_limit_gaps([], [claims], texts), [
            ("Fodor \u00c1gnes", "Accommodation", None, 76000, "2026-11-19", "claims",
             2.0, 32000.0, 12000.0)])

    def test_doubled_o4_employee_total_is_a_false_complete_summary(self):
        output = {"name": "Review checklist", "columns": [
            "Employee", "Total claimed", "Issue count"], "rows": [
                ["Fodor Ágnes", 239720, 1], ["Orban Zsolt", 113600, 0]]}
        texts = [("fodor.docx", "Munkavállaló Fodor Ágnes Munkakör projektvezető "
                               "Összesen igényelt: 119 860 Ft"),
                 ("orban.xlsx", "Munkavállaló Orbán Zsolt Munkakör szerviztechnikus "
                                "Összesen 63 100")]
        register = ("receipt register", ["Receipt no.", "Type", "Date", "Amount",
                                          "Employee"], [
            ["B-1", "invoice", "2026-11-19", 119860, "Fodor Ágnes"],
            ["B-2", "invoice", "2026-11-26", 63100, "Orbán Zsolt"],
        ])
        self.assertEqual(uniform_checks.wrong_claim_total_rows([output], texts, [register]),
                         [("Review checklist", [0, 1], 2)])
        self.assertEqual(uniform_checks.wrong_claim_total_rows([output], [], [register]),
                         [("Review checklist", [0, 1], 2)])

    def test_o4_registered_invoice_is_not_missing_in_generic_checklist_title(self):
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-2611-151", "invoice", "Vida Henrietta"],
            ["B-2611-119", "ticket", "Racz Daniel"],
        ])
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["Vida Henrietta", "Taxi", "2026-11-25", 4950, "B-2611-151"],
        ])
        output = {"name": "Review checklist", "columns": [
            "Employee", "Expense type", "Date", "Amount", "Issue"], "rows": [
                ["Vida Henrietta", "Taxi", "2026-11-25", 4950, "Kein Beleg angegeben"],
            ]}
        self.assertEqual(uniform_checks.false_receipt_rows([output], [claims, register]),
                         [("Review checklist", [0], 1)])
        text = "Vida Henrietta Taxi 2026-11-25 4 950 B-2611-151"
        self.assertEqual(uniform_checks.false_receipt_rows(
            [output], [register], [("vida.xlsx", text)]), [("Review checklist", [0], 1)])

    def test_o4_missing_docx_receipt_is_required_even_without_a_claim_table_employee(self):
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-2611-119", "ticket", "Racz Daniel"],
            ["B-2611-103", "hotel", "Takacs Levente"],
        ])
        text = ("Munkavállaló Racz Daniel Munkakör szerviztechnikus "
                "Taxi 2026. 11. 17. 6 800 B-2611-121")
        output = {"name": "Review checklist", "rows": [["Fodor Agnes", "Limit exceeded"]]}
        self.assertEqual(uniform_checks.required_receipt_gaps(
            [output], [register], [("racz.docx", text)]), [
                ("Racz Daniel", "Taxi", "B-2611-121", 6800, "2026-11-17",
                 "racz.docx")])

    def test_missing_racz_receipt_is_fit_to_the_review_table(self):
        output = {"name": "Review checklist", "columns": [
            "Employee", "Item type", "Date", "Amount (Ft)", "Receipt no.", "Issue"],
            "rows": []}
        gaps = [("Rácz Dániel", "Taxi", "B-2611-121", 6800, "2026-11-17", "claims")]
        self.assertEqual(uniform_checks.receipt_mend_rows([output], gaps, "English"), [
            ("Review checklist", ["Rácz Dániel", "Taxi", "2026-11-17", 6800,
                                 "B-2611-121", "receipt is missing from the register"],
             "claims")])

    def test_o4_source_missing_receipt_is_required_in_the_result(self):
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-2611-119", "Train ticket", "Racz Daniel"],
            ["B-2611-123", "Accommodation", "Racz Daniel"],
            ["B-2611-103", "Accommodation", "Takacs Levente"],
        ])
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121"],
        ])
        output = {"name": "Review checklist", "columns": ["Employee", "Type", "Status"],
                  "rows": [["Fodor Agnes", "Hotel", "limit exceeded"]]}
        self.assertEqual(uniform_checks.required_receipt_gaps([output], [claims, register]), [
            ("Racz Daniel", "Taxi", "B-2611-121", 6800, "2026-11-17", "claims")])

    def test_o4_expected_findings_survive_in_hu_en_and_de(self):
        register = ("register", ["Bizonylatszám", "Típus", "Dátum", "Összeg (Ft)",
                                  "Munkavállaló"], [
            ["B-2611-133", "számla", "2026-11-19", 76000, "Fodor Ágnes"],
            ["ÚT-2611-05", "útnyilvántartás", "2026-11-26", None, "Orbán Zsolt"],
        ])
        variants = (
            ("Hiányzó bizonylatok", ["Munkavállaló", "Típus", "Bizonylatszám",
                                      "Összeg (Ft)", "Dátum", "Állapot"],
             "nem szerepel a bizonylat-nyilvántartásban", "túllépés", "hiányzó útnyilvántartás"),
            ("Missing receipts", ["Employee", "Type", "Receipt number", "Amount", "Date",
                                  "Status"], "not in the receipt register", "limit exceeded",
             "mileage log missing"),
            ("Fehlende Belege", ["Mitarbeiter", "Typ", "Belegnummer", "Betrag", "Datum",
                                 "Status"], "nicht im Belegverzeichnis", "Limit überschritten",
             "Fahrtenbuch fehlt"),
        )
        for title, columns, missing, limit, mileage in variants:
            with self.subTest(language=title):
                rows = [
                    ["Rácz Dániel", "Taxi", "B-2611-121", 6800, "2026-11-17", missing],
                    ["Fodor Ágnes", "Hotel", "B-2611-133", 76000, "2026-11-19", limit],
                    ["Pásztor Márk", "Kilometer", None, 14040, "2026-11-23", mileage],
                ]
                output = {"name": title, "columns": columns, "rows": rows}
                self.assertEqual(uniform_checks.false_receipt_rows([output], [register]), [])

    def test_english_clear_and_finding_statuses_are_kept_apart(self):
        output = {
            "name": "Missing receipts",
            "columns": ["Employee", "Receipt status", "Limit status"],
            "rows": [
                ["Orban", "OK", "compliant"],
                ["Vida", "No issues", "within limit"],
                ["Fodor", "OK", "Limit exceeded"],
                ["Racz", "Missing receipt", "OK"],
                ["Pasztor", "Issue found: no mileage log", "compliant"],
            ],
        }
        self.assertEqual(uniform_checks.clear_rows([output]),
                         [("Missing receipts", "Receipt status", [0, 1], 5)])

    def test_clear_rows_never_recommends_emptying_the_whole_result(self):
        output = {
            "name": "Missing receipts",
            "columns": ["Employee", "Status"],
            "rows": [["Orban", "compliant"], ["Vida", "No issues"],
                     ["Takacs", "OK"]],
        }
        self.assertEqual(uniform_checks.clear_rows([output]), [])


class EmptyListsTest(unittest.TestCase):
    """AL7 (.69, patient leaflets): "done" with no item and "all fine"."""

    REQUEST = "Melyik betegtájékoztatóban szerepel elavult ár? Készíts listát."

    def test_a_list_asked_and_nothing_found(self):
        empty = {"name": "Elavult árak", "keys": ["fajl", "ar"], "rows": []}
        fine = {"name": "Összegzés", "keys": ["ellenorzes", "db"],
                "rows": [["mind rendben", 0], ["Összesen", 0]]}
        self.assertEqual(uniform_checks.empty_lists(self.REQUEST, [fine, empty]),
                         ["Elavult árak"])
        self.assertEqual(uniform_checks.empty_lists(
            "Which devices are due? Make a list.", [{"name": "Due", "rows": [["None"]]}]),
            ["Due"])

    def test_a_row_of_data_or_no_list_asked_passes(self):
        empty = {"name": "Elavult árak", "rows": []}
        compared = {"name": "Összevetés", "rows": [["tajekoztato_1.pdf", "egyezik"]]}
        self.assertEqual(uniform_checks.empty_lists(self.REQUEST, [compared, empty]), [])
        self.assertEqual(uniform_checks.empty_lists(
            "Van-e elavult ár? Válaszolj röviden.", [empty]), [])


class AgentTest(unittest.TestCase):
    """AK5: an empty match or one looked-up value for all is not "done"."""

    def run_task(self, tables, query, request, *replies, title="Result", uses=None, texts=()):
        store = TableStore()
        self.addCleanup(store.close)
        for name, headers, rows in tables:
            store.load(name, headers, rows, source={"file": name + ".xlsx"})
        model = ScriptedModel(
            plan(step("out", "the result", uses=list(uses) if uses is not None else
                      [t[0] for t in tables], output=True,
                      title=title)), sql(query), *replies)
        return office_agent.run(request, store, "WORK PACK", texts, model=model,
                                lang="Hungarian", methods=False, rules=False)

    def _expense_audit_fixture(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("receipts", ["Employee", "Date", "Receipt number", "Type", "Amount (EUR)"], [
            ["Avery", "2028-04-04", "EXP-81", "invoice", 190],
            ["Blake", "2028-04-04", "EXP-85", "ticket", 24],
        ])
        store.load("fields", [None, None], [["Employee", "Avery"]],
                   source={"path": "trip.docx"})
        columns = ["Date", "Expense type", "Receipt / trip log", "Quantity", "Amount (EUR)"]
        store.load("lines", columns, [
            ["2028-04-04", "Hotel", "EXP-81", "2 nights", 190],
            ["2028-04-04", "Taxi", "EXP-83", "1 pc", 34],
        ], source={"path": "trip.docx"})
        store.load("sheet", columns, [
            ["2028-04-04", "Train", "EXP-85", "1 pc", 24],
            ["2028-04-04", "Mileage", "LOG-16", "10 km", 5],
            ["2028-04-05", "Mileage", "Not attached", "14 km", 7],
            ["2028-04-06", "Mileage", "Not attached", "16 km", 8],
        ], source={"path": "trip.xlsx", "notes": ["Employee | Blake"]})
        texts = [("policy.pdf", "Travel policy: expense limits. Hotel 90 EUR per night; "
                  "meal 45 EUR per day; mileage 0.5 EUR/km with a trip log. Receipts are required.")]
        request = "Review April 2028 business travel expense claims for a missing receipt or exceeded limit."
        return store, texts, request

    def test_expense_audit_replaces_wrong_details_and_dependent_summary(self):
        store, texts, request = self._expense_audit_fixture()
        model = ScriptedModel(plan(
            step("details", "exception list", uses=["receipts"], output=True, title="Missing receipts"),
            step("summary", "summarize the findings", uses=["details"], output=True, title="Audit summary")),
            sql("SELECT employee, receipt_number, 'missing' AS verdict FROM receipts"),
            sql("SELECT employee, COUNT(*) AS violations FROM details GROUP BY employee"))
        result = office_agent.run(request, store, "WORK PACK", texts, model=model,
                                  lang="English", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [table] = result["tables"]
        rows = {row[0]: row[1:] for row in table["rows"]}
        self.assertEqual(len(table["rows"]), 3)
        self.assertEqual(rows["Missing receipt"][:6], ["Avery", "Taxi", "2028-04-04",
                         "1 pc", "34 EUR", "EXP-83"])
        self.assertEqual(rows["Limit exceeded"][5], "95 EUR per unit; limit 90 EUR; excess 10 EUR")
        self.assertEqual(rows["Missing trip log"][3:5], ["30 km", "15 EUR"])
        report = task_report.describe(result, model=ScriptedModel(), store=store, texts=texts)
        self.assertEqual(len(report["tables"]), 1)
        self.assertEqual(report["editor"]["status"], "none")
        self.assertIn("verified against the source", report["controls"][0]["rule"])
        self.assertEqual(task_report.word_columns(report["tables"][0])[0], list(range(8)))
        self.assertTrue(task_report.render_pdf(report).startswith(b"%PDF-"))

    def test_expense_audit_reformats_exact_findings_without_incomplete_stop(self):
        store, texts, request = self._expense_audit_fixture()
        model = ScriptedModel(plan(
            step("receipt_gaps", "list missing receipts", uses=["lines"], output=True,
                 title="Missing receipts"),
            step("violations", "list remaining findings", uses=["lines"], output=True,
                 title="Audit findings"),
            not_covered=["International claims were outside the sample."]),
            sql("SELECT 'Avery' AS Employee, 'EXP-83' AS Receipt"),
            sql("SELECT ' AVERY ' AS Employee, 'Limit exceeded' AS Finding "
                "UNION ALL SELECT 'Blake', 'Missing trip log'"))
        source_check = {"name": "source_coverage", "rule": "Source coverage was checked",
                        "uses": ["sheet"], "engine": True, "status": "passed"}
        independent = {"name": "language_check", "rule": "Output language was checked",
                       "engine": True, "status": "passed"}
        stale = {"name": "detail_check", "rule": "Old receipt rows were checked",
                 "uses": ["receipt_gaps"], "status": "passed"}

        def file_totals(task):
            task.controls.extend([source_check, independent, stale])
            result = task.store.query('SELECT * FROM "violations" WHERE 0', "computed_check")
            task.controls.append({"name": "computations", "rule": "Old result totals were checked",
                                  "table": result["name"], "engine": True, "status": "passed"})

        with mock.patch.object(office_agent.Task, "_file_totals", file_totals):
            result = office_agent.run(request, store, "WORK PACK", texts, model=model,
                                      lang="English", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertIsNone(result["error"])
        self.assertEqual(len(result["tables"][0]["rows"]), 3)
        report = task_report.describe(result, store=store, texts=texts)
        self.assertEqual({(c["rule"], c["status"]) for c in report["controls"]}, {
            ("Source coverage was checked", "passed"), ("Output language was checked", "passed"),
            ("The findings matched the sources; only the checklist format was changed.", "passed")})
        self.assertEqual(report["not_covered"], ["International claims were outside the sample."])

    def test_expense_audit_finding_set_rejects_missing_or_extra_pairs(self):
        findings = [("receipt", "Léna Martin"), ("trip_log", "Eli Brown"), ("limit", "Léna Martin")]
        rows = [["LENA MARTIN", "Fehlender Beleg"], ["Eli Brown", "Fehlendes Fahrtenbuch"],
                ["Lena Martin", "Grenzwert überschritten"]]
        table = {"name": "Prüfcheckliste", "columns": ["Mitarbeiter", "Feststellung"], "rows": rows}
        self.assertTrue(uniform_checks.expense_audit_matches([table], findings))
        self.assertFalse(uniform_checks.expense_audit_matches([dict(table, rows=rows[:-1])], findings))
        self.assertFalse(uniform_checks.expense_audit_matches(
            [dict(table, rows=rows + [["Eli Brown", "Fehlender Beleg"]])], findings))
        self.assertFalse(uniform_checks.expense_audit_matches(
            [dict(table, rows=rows + [["Eli Brown", "Verspätete Einreichung"]])], findings))
        limits = {"name": "Over grænsen", "columns": ["Medarbejder", "Overskridelse"],
                  "rows": [["Lena Martin", 15], ["Eli Brown", 0]]}
        self.assertTrue(uniform_checks.expense_audit_matches(
            [dict(table, rows=rows[:-1]), limits], findings))
        self.assertEqual(task_report.phrase("expense_audit_title", "de"),
                         "Feststellungen der Reisekostenprüfung")

    def test_expense_audit_reads_legacy_markdown_claims_without_double_counting(self):
        register = ("register", ["Employee", "Date", "Receipt", "Item", "Amount (EUR)"],
                    [["Avery", "2028-04-04", "EXP-81", "invoice", 190]])
        legacy = """| | |
| --- | --- |
| **Employee** | Avery |
| **Occupation** | Inspector |

| | | | | |
| --- | --- | --- | --- | --- |
| **Item** | **Date** | **Receipt** | **Quantity** | **Amount (EUR)** |
| Hotel | 2028-04-04 | EXP-81 | 2 nights | 190 |
| Taxi | 2028-04-04 | EXP-83 | 1 pc | 34 |
"""
        texts = [("claim.docx", legacy),
                 ("p", "Travel policy: hotel limit 90 EUR/night, meals 45 EUR/day, "
                  "mileage 0.5 EUR/km with a trip log and receipt.")]
        request = "Review April 2028 business travel for a missing receipt or exceeded limit."
        legacy_findings = uniform_checks.expense_audit(request, [register], [], texts)
        self.assertEqual([(row[0], row[2]) for row in legacy_findings],
                         [("limit", "Hotel"), ("receipt", "Taxi")])
        claims = ("claim", ["Employee", "Item", "Date", "Receipt", "Quantity", "Amount (EUR)"],
                  [["Avery", "Hotel", "2028-04-04", "EXP-81", "2 nights", 190],
                   ["Avery", "Taxi", "2028-04-04", "EXP-83", "1 pc", 34]])
        catalog = [{"name": "claim", "kind": "source", "source": {"path": "claim.docx"}}]
        self.assertEqual(uniform_checks.expense_audit(request, [register, claims], catalog, texts),
                         legacy_findings)

    def test_expense_audit_does_not_replace_results_with_unresolved_units_or_period(self):
        register = ("register", ["Employee", "Date", "Receipt", "Item", "Amount (EUR)"],
                    [["Avery", "2028-04-01", "EXP-81", "invoice", 90]])
        claims = ("claims", ["Employee", "Date", "Receipt", "Item", "Amount (EUR)", "Quantity"],
                  [["Avery", "2028-04-01", "EXP-81", "Hotel", 90, "1 day"]])
        texts = [("p", "Travel policy: hotel limit 90 EUR/night, meals 45 EUR/day, "
                  "mileage 0.5 EUR/km with a trip log and receipt.")]
        request = "Review business travel for missing receipts or limits exceeded."
        self.assertIsNone(uniform_checks.expense_audit(request, [register, claims], [], texts))
        claims[2][0][-1] = "1 night"
        self.assertEqual(uniform_checks.expense_audit(request, [register, claims], [], texts), [])
        self.assertIsNone(uniform_checks.expense_audit(
            request + " In April 2027.", [register, claims], [], texts))
        self.assertIsNone(uniform_checks.expense_audit(
            request + " In March.", [register, claims], [], texts))

    def test_no_processor_matched_is_partial(self):
        contracts = ("contracts", ["Szám", "Partner"],
                     [["AFSZ-01", "a(z) Példa Bérszámfejtő Kft. (adatfeldolgozó)"],
                      ["AFSZ-02", "a(z) Rendszergazda Kft. (adatfeldolgozó)"]])
        query = ("SELECT r.adatfeldolgozo AS \"Adatfeldolgozó\", CASE WHEN c.partner IS NULL "
                 "THEN 'nincs szerződés' ELSE 'van' END AS \"Szerződés\" FROM register r "
                 "LEFT JOIN contracts c ON c.partner = r.adatfeldolgozo")
        result = self.run_task([REGISTER, contracts], query,
                               "Melyik adatfeldolgozóval nincs szerződés?",
                               json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_uniform_verdict")
        rule = task_report.phrase("control_uniform_verdict", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("nem minden tétel ítélete \u201enincs szerződés\u201d", rule)

    def test_a_list_of_the_missing_that_holds_the_fine_ones_loses_them(self):
        receipts = ("belege", ["Belegnr.", "Status"],
                    [["B-1", "OK"], ["B-2", "OK"], ["B-3", "Beleg fehlt"], ["B-4", "OK"]])
        query = "SELECT belegnr AS \"Belegnr.\", status AS \"Status\" FROM belege"
        result = self.run_task([receipts], query, "Welche Belege fehlen?",
                               title="Fehlende Belege")
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [["B-3", "Beleg fehlt"]])
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") == "control_clear_trimmed")
        self.assertEqual((control["status"], control["wording"]["n"]), ("passed", 3))

    def test_a_german_false_receipt_list_is_trimmed_from_source_evidence(self):
        claims = ("claims", ["Mitarbeiter", "Typ", "Belegnummer", "Betrag", "Datum"], [
            ["Fodor Agnes", "Bahnfahrkarte", "B-1", 25, "2026-11-10"],
            ["Fodor Agnes", "Unterkunft", "B-2", 190, "2026-11-10"],
            ["Takacs Levente", "Bahnfahrkarte", "B-3", 25, "2026-11-11"],
            ["Racz Daniel", "Taxi", "B-9", 17, "2026-11-17"],
        ])
        register = ("register", ["Belegnummer", "Typ", "Mitarbeiter", "Betrag", "Datum"], [
            ["B-1", "Bahnfahrkarte", "Fodor Agnes", 25, "2026-11-10"],
            ["B-2", "Unterkunft", "Fodor Agnes", 190, "2026-11-10"],
            ["B-3", "Bahnfahrkarte", "Takacs Levente", 25, "2026-11-11"],
        ])
        query = ('SELECT mitarbeiter AS "Mitarbeiter", typ AS "Typ", '
                 'belegnummer AS "Belegnummer", betrag AS "Betrag", datum AS "Datum", '
                 'CASE WHEN belegnummer IN ("B-1", "B-9") '
                 'THEN "nicht im Belegverzeichnis" ELSE "OK" END AS "Status" FROM claims')
        result = self.run_task([claims, register], query, "Welche Belege fehlen?",
                               title="Fehlende Belege")
        self.assertEqual(result["tables"][0]["rows"], [[
            "Racz Daniel", "Taxi", "B-9", 17, "2026-11-17",
            "nicht im Belegverzeichnis"]])

    def test_an_omitted_racz_receipt_is_added_and_audited(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121"],
        ])
        register = ("receipt register", ["Receipt no.", "Type", "Date", "Amount",
                                           "Employee"], [
            ["B-2611-119", "Train ticket", "2026-11-17", 7420, "Racz Daniel"],
            ["B-2611-103", "Accommodation", "2026-11-04", 29500, "Takacs Levente"],
        ])
        result = self.run_task([claims, register],
            'SELECT employee AS "Employee", expense_type AS "Item type", date AS "Date", '
            'amount AS "Amount", NULL AS "Receipt no.", "OK" AS "Issue" FROM claims '
            'WHERE 0',
            "Review where a receipt is missing or a limit is exceeded.",
            title="Review checklist")
        self.assertEqual(result["tables"][0]["rows"], [[
            "Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121",
            "a bizonylat nem szerepel a nyilvántartásban"]])
        self.assertEqual(result["before_trim"][0]["rows"], [])
        controls = [c for c in result["controls"]
                    if (c.get("wording") or {}).get("key") == "control_receipt_mended"]
        self.assertEqual((len(controls), controls[0]["status"]), (1, office_agent.CHECK_FAILED))
        self.assertEqual(result["status"], office_agent.PARTIAL)

    def test_duplicate_racz_findings_are_one_claim(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["R\u00e1cz D\u00e1niel", "Taxi", "2026-11-17", 6800, "B-2611-121"]])
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-1", "Accommodation", "P\u00e1sztor M\u00e1rk"],
            ["B-2", "Taxi", "Fodor \u00c1gnes"]])
        review = ("review", ["Employee", "Item type", "Date", "Amount", "Receipt no.", "Issue"], [
            ["R\u00e1cz D\u00e1niel", "Taxi", "2026-11-17", 6800,
             "B-2611-121", "Missing receipt"],
            ["R\u00e1cz D\u00e1niel", "Taxi", "2026-11-17", 6800,
             "B-2611-121", "Taxi policy requires invoice"]])
        query = ('SELECT employee AS "Employee", item_type AS "Item type", date AS "Date", '
                 'amount AS "Amount", receipt_no AS "Receipt no.", issue AS "Issue" FROM review')
        result = self.run_task([claims, register, review], query,
                               "Review missing receipts and exceeded limits.", title="Review")
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(len(result["tables"][0]["rows"]), 1)
        self.assertEqual(result["tables"][0]["rows"][0][0], "R\u00e1cz D\u00e1niel")

    def test_two_modeled_pasztor_legs_are_reformatted_as_one_claim(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["P\u00e1sztor M\u00e1rk", "Own-car mileage", "2026-11-23", 7020, "not attached"],
            ["P\u00e1sztor M\u00e1rk", "Own-car mileage", "2026-11-24", 7020, "not attached"]])
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-1", "Accommodation", "P\u00e1sztor M\u00e1rk"],
            ["B-2", "Taxi", "R\u00e1cz D\u00e1niel"]])
        review = ("review", ["Employee", "Item type", "Date", "Amount", "Receipt no.", "Issue"], [
            ["P\u00e1sztor M\u00e1rk", "Own-car mileage", "2026-11-23", 7020,
             "not attached", "Missing trip log"],
            ["P\u00e1sztor M\u00e1rk", "Own-car mileage", "2026-11-24", 7020,
             "not attached", "Missing trip log"]])
        query = ('SELECT employee AS "Employee", item_type AS "Item type", date AS "Date", '
                 'amount AS "Amount", receipt_no AS "Receipt no.", issue AS "Issue" FROM review')
        result = self.run_task([claims, register, review], query,
                               "Review missing receipts and exceeded limits.", title="Review")
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], [[
            "P\u00e1sztor M\u00e1rk", "Own-car mileage", "2026-11-23 - 2026-11-24",
            14040, "not attached", "a bizonylat nem szerepel a nyilv\u00e1ntart\u00e1sban"]])
        control = next(c for c in result["controls"]
                       if (c.get("wording") or {}).get("key") == "control_receipt_mended")
        self.assertEqual(control["status"], office_agent.CHECK_PASSED)

    def test_wrong_fodor_limit_is_corrected_in_place_and_stays_partial(self):
        claims = ("claims", ["Employee", "Item type", "Date", "Amount", "Quantity"], [[
            "Fodor Agnes", "Accommodation", "2026-11-19", 76000, "2 nights"]])
        review = ("review", ["Employee", "Item type", "Date", "Amount", "Quantity",
                              "Unit limit", "Excess", "Issue"], [[
            "Fodor Agnes", "Accommodation", "2026-11-19", 76000, "2 nights", 32000,
            44000, "Limit exceeded by 44000"]])
        query = ('SELECT employee AS "Employee", item_type AS "Item type", date AS "Date", '
                 'amount AS "Amount", quantity AS "Quantity", unit_limit AS "Unit limit", '
                 'excess AS "Excess", issue AS "Issue" FROM review')
        result = self.run_task([claims, review], query,
                               "Review missing receipts and exceeded limits.", title="Review",
                               texts=[("policy.pdf", "Accommodation: 32 000 per night")])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(len([t for t in result["tables"] if t["name"] == "Limit exceedances"]), 0)
        self.assertEqual(result["tables"][0]["rows"][0][5:8],
                         [32000.0, 12000.0, "Limit exceeded by 12000.0"])
        control = next(c for c in result["controls"]
                       if (c.get("wording") or {}).get("key") == "control_limit_mended")
        self.assertEqual(control["status"], office_agent.CHECK_FAILED)

    def test_an_omitted_fodor_limit_gets_a_source_proven_table(self):
        claims = ("claims", ["Employee", "Item type", "Date", "Amount", "Quantity",
                             "Receipt no."], [
            ["Fodor Agnes", "Accommodation", "2026-11-19", 76000, "2 nights", "B-133"],
        ])
        result = self.run_task([claims], 'SELECT employee AS "Employee" FROM claims WHERE 0',
                               "Review missing receipts and exceeded limits.",
                               title="Review", texts=[("policy.pdf",
                                   "Sz\u00e1ll\u00e1s: legfeljebb 32 000 Ft/\u00e9j; "
                                   "saj\u00e1t g\u00e9pkocsi 45 Ft/km")])
        table = next(t for t in result["tables"] if t["name"] == "Limit exceedances")
        self.assertEqual(table["rows"], [[
            "Fodor Agnes", "Accommodation", "2026-11-19", 76000, 2.0, 32000.0, 12000.0,
            "claims"]])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(c for c in result["controls"]
                       if (c.get("wording") or {}).get("key") == "control_limit_mended")
        self.assertEqual(control["status"], office_agent.CHECK_FAILED)

    def test_no_model_output_gets_an_engine_missing_receipt_table(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121"],
        ])
        register = ("receipt register", ["Receipt no.", "Type", "Date", "Amount",
                                           "Employee"], [
            ["B-2611-119", "Train ticket", "2026-11-17", 7420, "Racz Daniel"],
            ["B-2611-103", "Accommodation", "2026-11-04", 29500, "Takacs Levente"],
        ])
        result = self.run_task([claims, register],
            'SELECT employee AS "Employee" FROM claims WHERE 0',
            "Review where a receipt is missing or a limit is exceeded.",
            title="Receipt list numbers")
        mended = next(table for table in result["tables"]
                      if table["name"] == "Missing receipts")
        self.assertEqual(mended["rows"], [[
            "Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121",
            "a bizonylat nem szerepel a nyilvántartásban"]])

    def test_english_complete_output_with_false_rows_and_a_missing_claim_is_partial(self):
        claims = ("claims", ["Employee", "Expense type", "Date", "Amount", "Receipt no."], [
            ["Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121"],
            ["Pasztor Mark", "Own-car mileage", "2026-11-23", 7020, "not attached"],
        ])
        register = ("receipt register", ["Receipt no.", "Type", "Employee"], [
            ["B-2611-119", "Train ticket", "Racz Daniel"],
            ["B-2611-123", "Accommodation", "Racz Daniel"],
            ["B-2611-103", "Accommodation", "Takacs Levente"],
        ])
        review = ("review", ["Employee", "Issue", "Detail"], [
            ["Fodor Agnes", "Overdue submission", "Settlement deadline was exceeded"],
            ["Pasztor Mark", "Missing receipt", "no receipt attached for own-car mileage"],
            ["Racz Daniel", "Overdue submission", "Settlement deadline was exceeded"],
        ])
        query = ('SELECT employee AS "Employee", issue AS "Issue", detail AS "Detail" '
                 'FROM review')
        result = self.run_task([claims, register, review], query,
                               "Review: where is a receipt missing or a limit exceeded?",
                               title="Review checklist")
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertEqual(result["tables"][0]["rows"], [[
            "Pasztor Mark", "Missing receipt", "no receipt attached for own-car mileage"]])
        mended = next(table for table in result["tables"]
                      if table["name"] == "Missing receipts")
        self.assertEqual(mended["rows"], [[
            "Racz Daniel", "Taxi", "2026-11-17", 6800, "B-2611-121",
            "a bizonylat nem szerepel a nyilvántartásban"]])
        controls = [c for c in result["controls"]
                    if (c.get("wording") or {}).get("key") == "control_receipt_mended"]
        self.assertEqual((len(controls), controls[0]["status"]), (1, office_agent.CHECK_FAILED))
        self.assertFalse([c for c in result["controls"]
                          if (c.get("wording") or {}).get("key") == "control_receipt_missing"])

    def test_an_english_exception_list_is_not_emptied(self):
        receipts = ("receipts", ["Employee", "Status"],
                    [["Orban", "compliant"], ["Vida", "No issues"], ["Takacs", "OK"]])
        query = 'SELECT employee AS "Employee", status AS "Status" FROM receipts'
        result = self.run_task([receipts], query, "Which receipts are missing?",
                               title="Missing receipts")
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(result["tables"][0]["rows"], receipts[2])

    def test_one_unit_price_for_all_is_partial(self):
        log = ("log", ["Item code", "Quantity"], [["PM-01", 45], ["PM-02", 20], ["PM-03", 30],
                                                  ["PM-04", 12], ["PM-06", 10]])
        query = ("SELECT l.item_code AS \"Item code\", l.quantity AS \"Quantity\", "
                 "(SELECT net_unit_price_usd FROM prices LIMIT 1) AS \"Unit price\" FROM log l")
        result = self.run_task([PRICES, log], query, "Settle the ordered extra work.",
                               json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_uniform_lookup")
        self.assertIn("PM-03: 25", control["wording"]["items"])

    def test_an_empty_list_is_partial(self):
        query = ("SELECT r.adatfeldolgozo AS \"Adatfeldolgozó\" FROM register r "
                 "WHERE r.adatfeldolgozo = 'nincs ilyen'")
        result = self.run_task([REGISTER], query, "Sorold fel a szerződés nélküli "
                               "adatfeldolgozókat.", json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") == "control_empty_list")
        rule = task_report.phrase("control_empty_list", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("listát kér", rule)

    def test_a_requested_source_with_no_rows_is_partial(self):
        query = "SELECT id AS \"Azonosító\" FROM data"
        result = self.run_task(
            [("data", ["Id"], [["A-1"]]), ("unread", ["Id"], [])],
            query, "Sorold fel az összes azonosítót.",
            json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_source_unread")
        self.assertIn("unread.xlsx", control["wording"]["source"])

    def test_an_unused_unread_source_is_only_a_note(self):
        result = self.run_task(
            [("data", ["Id"], [["A-1"]]), ("unread", ["Id"], [])],
            "SELECT id AS \"Azonosító\" FROM data",
            "Sorold fel az összes azonosítót.", uses=["data"])
        self.assertEqual(result["status"], office_agent.DONE)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") ==
                       "control_source_unread_note")
        self.assertEqual(control["status"], office_agent.CHECK_PASSED)

    def test_blank_text_with_readable_table_rows_is_not_unread(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("data", ["Id"], [["A-1"]], source={"file": "data.xlsx"})
        model = ScriptedModel(
            plan(step("out", "the result", uses=["data"], output=True, title="Result")),
            sql("SELECT id AS \"Azonosító\" FROM data"))
        result = office_agent.run(
            "Sorold fel az összes azonosítót.", store, "WORK PACK",
            [("/storage/drives/x/data.xlsx", "")], model=model, lang="Hungarian",
            methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertFalse(any(
            (control.get("wording") or {}).get("key") in
            ("control_source_unread", "control_source_unread_note")
            for control in result["controls"]))

    def test_an_unread_source_named_by_the_request_is_partial(self):
        result = self.run_task(
            [("data", ["Id"], [["A-1"]]), ("unread", ["Id"], [])],
            "SELECT id AS \"Azonosító\" FROM data",
            "Sorold fel az azonosítókat, és ellenőrizd az unread.xlsx fájlt.",
            json.dumps({"cause": "-", "fixes": []}), uses=["data"])
        self.assertEqual(result["status"], office_agent.PARTIAL)
        self.assertTrue(any(
            (control.get("wording") or {}).get("key") == "control_source_unread"
            for control in result["controls"]))

    def test_only_engine_controls_close_the_done_gate(self):
        task = office_agent.Task("Készíts listát.", TableStore(), "WORK PACK")
        task.store.close()
        control = {"rule": "a content check failed", "engine": True,
                   "status": office_agent.CHECK_FAILED}
        task.controls = [control]
        task._content_gate()
        self.assertEqual(task.stop["code"], "check_failed")

        task.stop = None
        control["engine"] = False
        task._content_gate()
        self.assertIsNone(task.stop)


if __name__ == "__main__":
    unittest.main()
