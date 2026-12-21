import unittest
from contextlib import closing

import office_agent
import publication_checks
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore


REQUEST = "List the outdated prices or opening hours using the new price list and opening hours."
PRICES = {"document": "fees.pdf", "headers": ["Service", "Price"],
          "rows": [["Fitting", "2 500 EUR"], ["Consultation", "35 EUR"], ["Training", "50 EUR"]]}
HOURS = {"document": "schedule.pdf", "headers": ["Day", "Opening hours"],
         "rows": [["Monday-Thursday", "07:30-19:00"], ["Friday", "07:30-15:00"],
                  ["Saturday", "08:00-12:00"], ["Sunday", "closed"]]}
TEXTS = [("fees.pdf", "Price list\nEffective next month"),
         ("schedule.pdf", "Opening hours effective next month\n"
          "The old opening hours (Monday-Friday 8:00-18:00) remain valid until the change."),
         ("fitting.docx", "Fitting\nFee: 2,100 EUR. Pay at reception."),
         ("consultation.docx", "Consultation\nFee: 35 EUR.\n"
          "Opening hours: Monday to Friday 08:00-18:00, Saturday closed."),
         ("training.docx", "Training\nFee: 50 EUR.\n"
          "Opening hours: Monday-Thursday 7:30-19:00, Friday 7:30-15:00, Saturday 8:00-12:00.")]


class PublicationChecksTest(unittest.TestCase):
    def test_source_comparison_keeps_distinct_corrections_without_duplicate_reference_rows(self):
        found = publication_checks.findings([PRICES, HOURS, PRICES, HOURS], TEXTS)
        self.assertEqual([(kind, service, old, new) for kind, service, old, new, *_ in found], [
            ("price", "Fitting", "2,100 EUR", "2 500 EUR"),
            ("hours", "Consultation", "Monday to Friday 08:00-18:00, Saturday closed",
             "Monday-Thursday 07:30-19:00, Friday 07:30-15:00, Saturday 08:00-12:00, Sunday closed"),
        ])

    def test_hungarian_labels_keep_complete_former_hours_and_normalize_prices(self):
        request = "Melyik tájékoztató ír régi árat vagy rendelési időt? Az új árlista alapján."
        prices = dict(PRICES, headers=["Szolgáltatás", "Díj"], rows=[["Tanácsadás", "7 500 Ft"]])
        hours = dict(HOURS, headers=["Nap", "Rendelési idő"], rows=[
            ["Hétfő-csütörtök", "10:00-17:00"], ["Péntek", "10:00-15:00"], ["Szombat", "zárva"],
        ])
        texts = [("fees.pdf", "Új díjak\nÁrlista"),
                 ("schedule.pdf", "Rendelési idő június 1-jétől\nA korábbi rendelési idő "
                  "(hétfőtől péntekig 9:00-17:00) még május végéig marad érvényben."),
                 ("notice.docx", "Tanácsadás\nA szolgáltatás díja: 6.500 Ft.\n"
                  "Rendelési idő: hétfőtől péntekig 9:00-17:00, szombaton zárva.")]
        self.assertTrue(publication_checks.asked(request))
        self.assertEqual([(kind, old, new) for kind, _, old, new, *_ in
                          publication_checks.findings([prices, hours], texts)], [
            ("price", "6.500 Ft", "7 500 Ft"),
            ("hours", "hétfőtől péntekig 9:00-17:00, szombaton zárva",
             "Hétfő-csütörtök 10:00-17:00, Péntek 10:00-15:00, Szombat zárva"),
        ])

    def test_mismatched_currencies_and_unconfirmed_old_hours_are_not_corrections(self):
        texts = TEXTS[:2] + [("branch.docx", "Fitting\nFee: 2100 USD.\n"
                              "Opening hours: Tuesday-Saturday 8:00-18:00.")]
        self.assertEqual(publication_checks.findings([PRICES, HOURS], texts), [])

    def test_independent_price_lists_are_not_guessed(self):
        other = dict(PRICES, document="other.pdf")
        self.assertEqual(publication_checks.findings([PRICES, HOURS, other],
                         TEXTS + [("other.pdf", "Price list")]), [])

    def test_replaces_empty_or_wrong_model_list_and_keeps_partial(self):
        for query in ("SELECT service FROM fees WHERE 0", "SELECT service FROM fees"):
            with self.subTest(sql=query):
                with closing(TableStore()) as store:
                    for name, table in (("fees", PRICES), ("schedule", HOURS)):
                        store.load(name, table["headers"], table["rows"],
                                   source={"path": table["document"]})
                    model = ScriptedModel(plan(step("corrections", "List corrections", uses=["fees"],
                                                    output=True, title="Corrections")), sql(query), sql(query))
                    result = office_agent.run(REQUEST, store, "WORK PACK", TEXTS, lang="English",
                                              model=model, methods=False, rules=False)
                    self.assertEqual(result["status"], office_agent.PARTIAL)
                    self.assertEqual(result["error"]["code"], "incomplete")
                    [control] = result["controls"]
                    self.assertEqual((control["name"], control["status"]),
                                     ("publication_corrections", office_agent.CHECK_PASSED))
                    self.assertEqual(result["steps"][0]["output"], False)
                    [table] = result["tables"]
                    self.assertEqual([row[0:2] for row in table["rows"]],
                                     [["Price", "Fitting"], ["Opening hours", "Consultation"]])
                    self.assertEqual(table["rows"][0][-2:], ["fitting.docx", "fees.pdf"])
                    report = task_report.describe(result, store=store, texts=TEXTS, model=ScriptedModel())
                    self.assertTrue(task_report.render_pdf(report).startswith(b"%PDF-"))
