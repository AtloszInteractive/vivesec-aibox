import unittest
from decimal import Decimal

import task_figures

# the shape of service._cost_margin's [(key, result)] for UC39 (unbilled_fees, cost_margin)
RESULTS = [
    ("unbilled_fees", {
        "contexts": [{"text": "UNBILLED SURPLUS PRE-CALCULATION ... = 302 500 Ft.",
                      "surpluses": ["302 500 Ft"]}],
        "info": {"clients": {"EF-02": {"surplus": 302500.0, "unpriced": 0, "items": {
            "T-100": 54000.0, "T-110": 22500.0, "T-200": 91000.0, "T-220": 135000.0}}}}}),
    ("cost_margin", {
        "contexts": [{"text": "COST AND MARGIN PRE-CALCULATION ... = \u2212116 200 Ft.",
                      "margins": ["\u2212116 200 Ft"]}],
        "info": {"clients": {"EF-02": {"hours": 30.5, "cost": 256200.0, "billed": 140000.0,
                                       "margin": -116200.0}}}}),
]


class TaskFiguresTest(unittest.TestCase):
    def test_the_headlines_are_each_clients_surplus_and_margin(self):
        self.assertEqual(
            [(h["client"], h["figure"], h["value"], h["currency"])
             for h in task_figures.headlines(RESULTS)],
            [("EF-02", "unbilled_surplus", Decimal("302500"), "Ft"),
             ("EF-02", "margin", Decimal("-116200"), "Ft")])

    def test_a_surplus_left_open_by_unpriced_rows_is_no_headline(self):
        info = {"clients": {"EF-02": {"surplus": 302500.0, "unpriced": 2, "items": {}}}}
        results = [("unbilled_fees", dict(RESULTS[0][1], info=info))]
        self.assertEqual(task_figures.headlines(results), [])
        self.assertEqual(task_figures.rows(results), [])

    def test_the_rows_hold_the_items_only_when_they_add_up_to_the_surplus(self):
        rows = task_figures.rows(RESULTS)
        item = "Unbilled surplus item"
        self.assertEqual([r[1:4] for r in rows if r[1] == item],
                         [[item, "T-100", 54000.0], [item, "T-110", 22500.0],
                          [item, "T-200", 91000.0], [item, "T-220", 135000.0]])
        self.assertIn(["EF-02", "Margin", None, -116200.0, "Ft"], rows)
        billed = {"EF-02": {"surplus": 200000.0, "unpriced": 0,
                            "items": {"T-100": 54000.0, "T-220": 175000.0}}}
        partly = [("unbilled_fees", dict(RESULTS[0][1], info={"clients": billed}))]
        self.assertEqual(task_figures.rows(partly),
                         [["EF-02", "Unbilled surplus", None, 200000.0, "Ft"]])

    def test_the_prompt_names_the_table_and_the_figures_the_result_must_state(self):
        text = "\n".join(task_figures.prompt_lines(RESULTS, "box_precalculation"))
        self.assertIn("task table box_precalculation", text)
        self.assertIn("unbilled surplus of EF-02: 302 500 Ft", text)
        self.assertIn("margin of EF-02: \u2212116 200 Ft", text)
        self.assertIn("UNBILLED SURPLUS PRE-CALCULATION", text)
        self.assertEqual(task_figures.prompt_lines([], "box_precalculation"), [])

    def test_a_figure_is_held_by_a_number_or_an_amount_text_of_any_result_table(self):
        heads = task_figures.headlines(RESULTS)
        held = [{"rows": [["Többlet", "302 500 Ft"]]},
                {"rows": [["EF-02", -116200.4, True, None]]}]
        self.assertEqual(task_figures.missing(heads, held), [])
        wrong = [{"rows": [["Többlet", 31500], ["Fedezet", "116 200"]]}]
        self.assertEqual([h["figure"] for h in task_figures.missing(heads, wrong)],
                         ["unbilled_surplus", "margin"])
        self.assertEqual(task_figures.value_text(heads[1]), "\u2212116 200 Ft")

    def test_the_figure_and_unit_cells_are_in_the_task_language(self):
        # 50/10 (UC39 "unbilled_surplus", "cost", "margin" in a Hungarian task's table)
        rows = task_figures.rows(RESULTS, "hu")
        self.assertIn(["EF-02", "Nem számlázott többlet", None, 302500.0, "Ft"], rows)
        self.assertIn(["EF-02", "Órák", None, 30.5, "óra"], rows)
        self.assertEqual({"Költség", "Számlázott bevétel", "Fedezet"},
                         {r[1] for r in rows if r[1] in ("Költség", "Számlázott bevétel", "Fedezet")})
        self.assertFalse({"cost", "margin", "unbilled_surplus", "hours"} & {r[1] for r in rows})
        text = "\n".join(task_figures.prompt_lines(RESULTS, "box_precalculation", "hu"))
        self.assertIn('"Fedezet"', text)
        self.assertNotIn('"margin"', text)
        self.assertEqual(task_figures.rows(RESULTS, "xx"), task_figures.rows(RESULTS))
        self.assertEqual(set(task_figures.LABELS["hu"]), set(task_figures.LABELS["en"]))


if __name__ == "__main__":
    unittest.main()
