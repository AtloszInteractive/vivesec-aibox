import json
import os
import unittest

import office_methods
from office_recipes import (BindingError, Corpus, RecipeError, Run, binding_feedback,
                            binding_gaps, checks_feedback, localized, parse, parse_binding,
                            review_prompt)
from tablestore import TableStore

LIBRARY = office_methods.load()


def binding(method_id, store, data, *texts):
    return parse_binding(json.dumps(data), LIBRARY.get(method_id).recipe, store, Corpus(texts))


def run(method_id, store, data, *texts):
    found = binding(method_id, store, data, *texts)
    if found.problems():
        raise AssertionError(binding_feedback(found))
    return Run(LIBRARY.get(method_id).recipe, found, store).execute()


def records(store, table):
    data = store.table(table)
    return [dict(zip(data["columns"], row)) for row in data["rows"]]


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)


class OeeTest(StoreCase):
    def load_minutes_and_seconds(self):
        self.store.load("shifts", ["Day", "Line", "Crew", "Part", "Planned min", "Stop min",
                                   "Good", "Scrap"],
                        [["2025-03-03", "L1", "A", "X", 480, 48, 900, 100],
                         ["2025-03-03", "L1", "B", "X", 480, 0, 1200, 0],
                         ["2025-03-03", "L1", "A", "X", 480, 48, 900, 100],
                         ["2025-03-04", "L2", "A", "X", 480, 500, 10, 0]])
        self.store.load("parts", ["Part", "Seconds per piece"], [["X", 20]])

    def binding_a(self, **parameters):
        return {"fits": True,
                "inputs": {"records": [{"table": "shifts", "columns": {
                    "date": "Day", "machine": "Line", "shift": "Crew", "product": "Part",
                    "planned": "Planned min", "downtime": "Stop min", "good": "Good",
                    "scrap": "Scrap"}}],
                    "cycles": [{"table": "parts", "columns": {
                        "product": "Part", "cycle_time": "Seconds per piece"}}]},
                "parameters": dict({"time_unit": "minutes", "cycle_time_unit": "seconds"},
                                   **parameters),
                "groupings": [["machine"]]}

    def test_good_and_scrap_with_a_cycle_time_table(self):
        self.load_minutes_and_seconds()
        done = run("oee", self.store, self.binding_a(), "OEE by line")
        line, = records(self.store, "oee_by_machine")
        self.assertEqual((line["machine"], line["planned"], line["good"], line["total"]),
                         ("L1", 960, 2100, 2200))
        # OEE = ideal time of the good pieces / planned time = 2100 * 20 s / 960 min
        self.assertAlmostEqual(line["oee"], 700 / 960)
        self.assertAlmostEqual(line["availability"], 912 / 960)
        excluded = {row["src_row"]: row["exclusion"]
                    for row in records(self.store, "oee_excluded")}
        self.assertEqual(excluded, {4: "duplicate", 5: "downtime_not_below_planned"})
        self.assertEqual(done.stopping(), [])
        self.assertEqual(done.result_tables(), ["oee_rows", "oee_by_machine", "oee_excluded"])

    def test_total_and_good_in_two_tables_with_the_cycle_time_in_the_rows(self):
        for name, day, lost, made, good in (("week a", "2025-03-03", 2, 100, 90),
                                            ("week b", "2025-03-10", 0, 120, 120)):
            self.store.load(name, ["Date", "Machine", "Hours planned", "Hours lost",
                                   "Produced", "OK pieces", "Cycle min"],
                            [[day, "M", 8, lost, made, good, 3]])
        sources = [{"table": table, "columns": {
            "date": "Date", "machine": "Machine", "planned": "Hours planned",
            "downtime": "Hours lost", "total": "Produced", "good": "OK pieces",
            "cycle_time": "Cycle min"}} for table in ("week_a", "week_b")]
        run("oee", self.store, {"inputs": {"records": sources},
                                "parameters": {"time_unit": "hours", "cycle_time_unit": "minutes"},
                                "groupings": [["machine", "week"]]}, "OEE per week")
        weeks = records(self.store, "oee_by_machine_week")
        self.assertEqual([row["week"] for row in weeks], ["W10", "W11"])
        self.assertAlmostEqual(weeks[0]["oee"], 5 / 8 * 0.9)
        self.assertAlmostEqual(weeks[1]["oee"], 6 / 8)

    def test_a_cycle_time_without_its_unit_stops_the_recipe(self):
        self.load_minutes_and_seconds()
        done = run("oee", self.store, self.binding_a(cycle_time_unit=None), "OEE")
        self.assertEqual([check["name"] for check in done.stopping()], ["units"])
        self.assertIn("1 rows break it", checks_feedback(done))

    def test_a_required_role_left_unbound_is_lacking(self):
        self.load_minutes_and_seconds()
        data = self.binding_a()
        data["inputs"]["records"][0]["columns"]["downtime"] = None
        found = binding("oee", self.store, data, "OEE")
        self.assertEqual(found.lacking, ["records.downtime (shifts)"])
        self.assertEqual(found.broken, [])

    def test_a_further_source_binding_none_of_the_inputs_rows_is_dropped(self):
        self.load_minutes_and_seconds()
        data = self.binding_a()
        data["inputs"]["records"].append({"table": "parts", "columns": {
            "date": None, "machine": None, "product": "Part", "cycle_time": "Seconds per piece"}})
        found = binding("oee", self.store, data, "OEE")
        self.assertFalse(found.problems())
        self.assertEqual([source["table"] for source in found.inputs["records"]], ["shifts"])
        self.assertEqual(found.record()["dropped"], ["records (parts)"])
        # the only source stays and is lacking
        data["inputs"]["records"] = data["inputs"]["records"][1:]
        found = binding("oee", self.store, data, "OEE")
        self.assertIn("records.downtime (parts)", found.lacking)
        self.assertEqual(found.dropped, [])

    def test_a_wrong_column_is_shown_back_with_the_table_columns(self):
        self.load_minutes_and_seconds()
        data = self.binding_a()
        data["inputs"]["records"][0]["columns"]["downtime"] = "Breaks"
        data["inputs"]["records"][0]["columns"]["good"] = "Line"
        found = binding("oee", self.store, data, "OEE")
        self.assertEqual(found.broken, ["records.downtime (shifts)"])
        feedback = binding_feedback(found)
        self.assertIn("has no column Breaks; its columns: day (date)", feedback)
        self.assertIn("column line holds text, not numbers", feedback)
        self.assertIn("at least 2 of good, scrap, total", feedback)

    def test_an_excluded_task_table_cannot_be_bound(self):
        self.load_minutes_and_seconds()
        found = parse_binding(json.dumps(self.binding_a()), LIBRARY.get("oee").recipe,
                              self.store, Corpus(["OEE"]), exclude=["parts"])
        self.assertIn("cycles: parts is a table this task made, not a source; bind a source "
                      "table or, when none holds the input, leave it out; the tables: shifts",
                      found.role_errors)
        self.assertEqual(found.inputs["cycles"], [])

    def test_inputs_and_parameters_put_one_level_off_are_moved_into_place(self):
        self.load_minutes_and_seconds()
        data = self.binding_a()
        data["cycles"] = data["inputs"].pop("cycles")
        data["inputs"]["time_unit"] = data["parameters"].pop("time_unit")
        data["cycle_time_unit"] = data["parameters"].pop("cycle_time_unit")
        del data["parameters"]
        found = binding("oee", self.store, data, "OEE")
        self.assertFalse(found.problems(), binding_feedback(found))
        self.assertEqual([source["table"] for source in found.inputs["cycles"]], ["parts"])
        self.assertEqual(found.parameters, {"time_unit": "minutes",
                                            "cycle_time_unit": "seconds"})
        self.assertEqual(found.record()["moved"], ["cycles", "time_unit", "cycle_time_unit"])

    def test_the_labels_and_the_unit_follow_the_request_language(self):
        # UC10 (K1): a Hungarian request showed "Total pieces" and "(minutes)"
        self.load_minutes_and_seconds()
        done = run("oee", self.store, self.binding_a(), "OEE by line")
        by_machine = done.outputs()[0]
        keys = [column["name"] for column in by_machine["columns"]]

        def shown(lang):
            title, labels = localized(by_machine, lang)
            return title, dict(zip(keys, labels))
        title, labels = shown("Hungarian")
        self.assertEqual(title, "OEE gép szerint")
        self.assertEqual((labels["total"], labels["planned"], labels["loss"]),
                         ("Összes darab", "Tervezett idő (perc)", "Veszteség (perc)"))
        self.assertEqual(shown("de")[1]["planned"], "Geplante Zeit (Minuten)")
        title, labels = shown("English")
        self.assertEqual((title, labels["total"], labels["planned"]),
                         ("OEE by machine", "Total pieces", "Planned time (minutes)"))
        # a language the method has no wording in reads as English
        self.assertEqual(shown("the language of the request")[1]["total"], "Total pieces")

    def test_choice_labels_must_word_known_choices(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "methods", "oee.json")
        with open(path, encoding="utf-8") as handle:
            method = json.load(handle)["recipe"]
        for wording in ({"days": {"hu": "nap"}}, {"minutes": {"fr": "minutes"}},
                        {"minutes": {"hu": ""}}, ["perc"]):
            with self.subTest(wording=wording):
                broken = json.loads(json.dumps(method))
                broken["parameters"][0]["choice_labels"] = wording
                with self.assertRaises(RecipeError):
                    parse(broken)


    def test_parameters_and_groupings_are_checked(self):
        self.load_minutes_and_seconds()
        data = self.binding_a(time_unit="days")
        data["groupings"] = [["machine", "colour"]]
        found = binding("oee", self.store, data, "OEE")
        self.assertTrue(any("time_unit: 'days' is not one of" in error for error in found.errors))
        self.assertTrue(any(error.startswith('grouping ["machine", "colour"]')
                            for error in found.errors))

    def test_a_request_the_method_does_not_fit_and_a_reply_that_is_not_json(self):
        self.load_minutes_and_seconds()
        self.assertFalse(binding("oee", self.store, {"fits": False}, "OEE").fits)
        with self.assertRaises(BindingError):
            parse_binding("I cannot bind this.", LIBRARY.get("oee").recipe, self.store,
                          Corpus(["OEE"]))


class InvoiceMatchTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.load("price list", ["Supplier", "Item", "Unit price"],
                        [["Alpha Ltd", "Widget", 100]])
        self.store.load("orders", ["PO", "Item", "Qty"], [["P1", "Widget", 10],
                                                          ["P2", "Widget", 5]])
        self.store.load("receipts", ["PO", "Item", "Qty"], [["P1", "Widget", 10],
                                                            ["P2", "Widget", 4]])

    def bind_other_inputs(self, invoices, contract_supplier="Supplier"):
        return {"inputs": {
            "invoices": [invoices],
            "contracts": [{"table": "price_list", "columns": {
                "supplier": contract_supplier, "item": "Item", "price": "Unit price"}}],
            "orders": [{"table": "orders", "columns": {
                "order_no": "PO", "item": "Item", "quantity": "Qty"}}],
            "receipts": [{"table": "receipts", "columns": {
                "order_no": "PO", "item": "Item", "quantity": "Qty"}}]},
            "parameters": {"vat_rate": None, "price_tolerance": None}}

    def exceptions(self):
        return sorted((row["invoice_no"], row["kind"], row["amount"])
                      for row in records(self.store, "im_exceptions"))

    def test_unit_prices_with_the_supplier_on_the_invoice(self):
        self.store.load("invoices", ["No", "Date", "Supplier", "PO", "Item", "Qty", "Price"],
                        [["I1", "2025-01-10", "Alpha Ltd", "P1", "Widget", 10, 100],
                         ["I2", "2025-01-12", "Alpha Ltd", "P2", "Widget", 4, 104],
                         ["I3", "2025-01-15", "Alpha Ltd", "P9", "Widget", 1, 100]])
        run("invoice_match", self.store, self.bind_other_inputs(
            {"table": "invoices", "columns": {
                "invoice_no": "No", "date": "Date", "supplier": "Supplier", "order_no": "PO",
                "item": "Item", "quantity": "Qty", "unit_price": "Price"}}), "Match invoices")
        self.assertEqual(self.exceptions(), [("I2", "price", 16), ("I3", "no_order", 100)])

    def test_a_favourable_deviation_is_negative_and_not_claimed(self):
        self.store.load("invoices", ["No", "Supplier", "PO", "Item", "Qty", "Price"],
                        [["I1", "Alpha Ltd", "P1", "Widget", 10, 97]])
        run("invoice_match", self.store, self.bind_other_inputs(
            {"table": "invoices", "columns": {
                "invoice_no": "No", "supplier": "Supplier", "order_no": "PO", "item": "Item",
                "quantity": "Qty", "unit_price": "Price"}}), "Match invoices")
        self.assertEqual([(row["kind"], row["amount"], row["claimed"])
                          for row in records(self.store, "im_exceptions")],
                         [("favourable", -30, 0)])
        self.assertEqual(records(self.store, "im_claims"), [])

    def test_net_amounts_with_the_supplier_stated_for_the_price_list(self):
        self.store.load("invoices", ["Invoice", "Order", "Article", "Pieces", "Net"],
                        [["I1", "P1", "Widget", 10, 1000],
                         ["I2", "P2", "Widget", 4, 416],
                         ["I3", "P9", "Widget", 1, 100]])
        run("invoice_match", self.store, self.bind_other_inputs(
            {"table": "invoices", "columns": {
                "invoice_no": "Invoice", "order_no": "Order", "item": "Article",
                "quantity": "Pieces", "amount": "Net"}},
            contract_supplier={"value": "Alpha Ltd"}),
            "Match invoices", "The price list of Alpha Ltd.")
        self.assertEqual(self.exceptions(), [("I2", "price", 16), ("I3", "no_order", 100)])

    def test_values_must_be_written_in_the_pack(self):
        self.store.load("invoices", ["Invoice", "Article", "Pieces", "Net"],
                        [["I1", "Widget", 10, 1000]])
        data = self.bind_other_inputs({"table": "invoices", "columns": {
            "invoice_no": "Invoice", "item": "Article", "quantity": "Pieces", "amount": "Net",
            "vat_rate": {"value": 18}, "date": {"value": "1 March 2025"}}},
            contract_supplier={"value": "Beta Ltd"})
        data["parameters"]["price_tolerance"] = 2
        found = binding("invoice_match", self.store, data, "Match invoices of Alpha Ltd")
        problems = "\n".join(found.role_errors + found.errors)
        self.assertIn("the value 18 is not written", problems)
        self.assertIn("give the date '1 March 2025' as YYYY-MM-DD", problems)
        self.assertIn("the value 'Beta Ltd' is not written", problems)
        self.assertIn("price_tolerance: 2 is not a number written", problems)

    def test_the_review_names_what_a_gap_means_and_the_sources_it_concerns(self):
        data = self.bind_other_inputs(None)
        data["inputs"]["invoices"] = []
        data["missing"] = ["contracts.index_rate"]
        found = binding("invoice_match", self.store, data, "Match invoices")
        recipe = LIBRARY.get("invoice_match").recipe
        prompt = review_prompt(binding_gaps(found, recipe), recipe, found)
        self.assertIn("- input invoices: no table (%s)\n" % recipe.input("invoices")["meaning"],
                      prompt)
        rate = next(role for role in recipe.input("contracts")["roles"]
                    if role["name"] == "index_rate")
        self.assertIn("- contracts.index_rate: listed as missing (%s); its sources: price_list"
                      % rate["meaning"], prompt)
        # an optional role left null in every source is shown, one listed as missing once
        self.assertIn("- contracts.index_from: left null (", prompt)
        self.assertNotIn("contracts.index_rate: left null", prompt)


class VarianceBridgeTest(StoreCase):
    PARAMETERS = {"period_1": "2025-01", "period_2": "2025-02", "home_currency": "EUR"}
    REQUEST = "Explain the change of the costs from 2025-01 to 2025-02 in EUR."

    def check(self):
        items = {row["item"]: row for row in records(self.store, "vb_items")}
        self.assertEqual((items["A"]["volume"], items["A"]["price"]), (10, 0))
        self.assertEqual((items["B"]["volume"], items["B"]["price"]), (0, 4))
        self.assertEqual((items["C"]["status"], items["C"]["mix"]), ("new", 7))
        groups = {row["item_group"]: row for row in records(self.store, "vb_groups")}
        self.assertEqual((groups["G1"]["change"], groups["G1"]["credit"]), (9, -5))
        self.assertEqual(groups["G2"]["change"], 7)

    def test_one_table_with_unit_prices_and_a_ledger(self):
        self.store.load("costs", ["Period", "Item", "Group", "Qty", "Unit price", "Currency"],
                        [["2025-01", "A", "G1", 10, 5, "EUR"], ["2025-01", "B", "G1", 4, 10, "EUR"],
                         ["2025-02", "A", "G1", 12, 5, "EUR"], ["2025-02", "B", "G1", 4, 11, "EUR"],
                         ["2025-02", "C", "G2", 1, 7, "EUR"], ["2025-02", "A", "G1", -1, 5, "EUR"]])
        self.store.load("ledger", ["Month", "Total"], [["2025-01", 90], ["2025-02", 110]])
        self.store.load("accruals", ["Month", "Amount", "Note"], [["2025-02", 4, "late invoice"]])
        lines = {"period": "Period", "item": "Item", "item_group": "Group", "quantity": "Qty",
                 "unit_price": "Unit price", "currency": "Currency"}
        run("variance_bridge", self.store, {
            "inputs": {"lines": [{"table": "costs", "columns": lines}],
                       "ledger": [{"table": "ledger", "columns": {"period": "Month",
                                                                  "amount": "Total"}}],
                       "adjustments": [{"table": "accruals", "columns": {
                           "period": "Month", "amount": "Amount", "label": "Note"}}]},
            "parameters": self.PARAMETERS}, self.REQUEST)
        self.check()
        control = records(self.store, "vb_control")
        self.assertEqual([(row["difference"], row["unexplained"]) for row in control],
                         [(0, 0), (4, 0)])

    def test_one_table_per_period_with_amounts_and_the_period_in_the_title(self):
        for title, rows in (("costs 2025-01", [["A", "G1", 10, 50], ["B", "G1", 4, 40]]),
                            ("costs 2025-02", [["A", "G1", 12, 60], ["B", "G1", 4, 44],
                                               ["C", "G2", 1, 7], ["A", "G1", 0, -5]])):
            self.store.load(title, ["Article", "Cost centre", "Pieces", "Value"], rows)
        sources = [{"table": table, "columns": {
            "period": {"value": period}, "item": "Article", "item_group": "Cost centre",
            "quantity": "Pieces", "amount": "Value"}}
            for table, period in (("costs_2025_01", "2025-01"), ("costs_2025_02", "2025-02"))]
        done = run("variance_bridge", self.store, {"inputs": {"lines": sources},
                                                   "parameters": self.PARAMETERS}, self.REQUEST)
        self.check()
        self.assertEqual(done.stopping(), [])

    def test_a_foreign_currency_without_a_rate_stops_the_recipe(self):
        self.store.load("costs", ["Period", "Item", "Amount", "Currency"],
                        [["2025-01", "A", 50, "USD"], ["2025-02", "A", 60, "USD"]])
        done = run("variance_bridge", self.store, {
            "inputs": {"lines": [{"table": "costs", "columns": {
                "period": "Period", "item": "Item", "amount": "Amount",
                "currency": "Currency"}}]},
            "parameters": self.PARAMETERS}, self.REQUEST)
        self.assertEqual([check["name"] for check in done.stopping()], ["rates"])

    def test_the_outputs_follow_their_spec_with_the_parameters_in_the_labels(self):
        self.store.load("costs", ["Period", "Item", "Amount"],
                        [["2025-01", "A", 50], ["2025-02", "A", 60]])
        done = run("variance_bridge", self.store, {
            "inputs": {"lines": [{"table": "costs", "columns": {
                "period": "Period", "item": "Item", "amount": "Amount"}}]},
            "parameters": self.PARAMETERS}, self.REQUEST)
        outputs = done.outputs()
        self.assertEqual([(o["step"], o["table"], o["title"]) for o in outputs],
                         [("items", "vb_items", "Item bridge"),
                          ("credits", "vb_credits", "Credit lines"),
                          ("groups", "vb_groups", "Group summary"),
                          ("control", "vb_control", "Control total")])
        columns = {column["name"]: column for column in outputs[0]["columns"]}
        self.assertEqual(columns["amount_1"]["label"], "Amount 2025-01 (EUR)")
        self.assertEqual(columns["status"]["format"], "code")
        # the method's own wording of the other languages, the parameters filled in
        self.assertEqual(columns["amount_1"]["labels"]["hu"], "Összeg 2025-01 (EUR)")
        self.assertEqual(outputs[0]["titles"]["de"], "Abweichungsbrücke je Artikel")
        # UC07 (K1): a Hungarian request shows the Hungarian wording, not "Amount 2025-01"
        title, labels = localized(outputs[0], "Hungarian")
        labels = dict(zip([column["name"] for column in outputs[0]["columns"]], labels))
        self.assertEqual((title, labels["amount_1"], labels["amount_2"]),
                         ("Eltéréshíd tételenként", "Összeg 2025-01 (EUR)",
                          "Összeg 2025-02 (EUR)"))
        self.assertEqual([(o["role"], bool(o["extract"])) for o in outputs],
                         [("detail", True), ("detail", False), ("main", False),
                          ("main", False)])
        self.assertEqual(outputs[2]["brief"][:2], ["item_group", "amount_1"])
        # the helper column pn of the credits is hidden
        self.assertNotIn("pn", [column["name"] for column in outputs[1]["columns"]])

    def test_an_output_spec_with_a_bad_role_brief_extract_or_wording_is_refused(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "methods",
                            "variance_bridge.json")
        with open(path, encoding="utf-8") as handle:
            method = json.load(handle)["recipe"]
        for change in ({"role": "appendix"}, {"brief": ["nothing"]},
                       {"extract": {"by": "period"}}, {"extract": {"by": "ledger",
                                                                   "order": "up"}},
                       {"titles": {"fr": "Total"}}, {"titles": {"hu": "{p:unknown}"}}):
            with self.subTest(change=change):
                broken = json.loads(json.dumps(method))
                broken["steps"][-1]["output"].update(change)
                with self.assertRaises(RecipeError):
                    parse(broken)
        self.assertEqual(parse(method).steps[-1]["output"]["role"], "main")

    def test_a_reply_closing_inputs_early_and_without_parameters_is_told_what_it_lacks(self):
        self.store.load("costs", ["Period", "Item", "Amount"],
                        [["2025-01", "A", 50], ["2025-02", "A", 60]])
        self.store.load("ledger", ["Month", "Total"], [["2025-01", 50], ["2025-02", 60]])
        found = binding("variance_bridge", self.store, {
            "inputs": {"lines": [{"table": "costs", "columns": {
                "period": "Period", "item": "Item", "amount": "Amount"}}]},
            "ledger": [{"table": "ledger", "columns": {"period": "Month", "amount": "Total"}}]},
            self.REQUEST)
        self.assertEqual([source["table"] for source in found.inputs["ledger"]], ["ledger"])
        self.assertEqual((found.moved, found.absent), (["ledger"], ["parameters"]))
        feedback = binding_feedback(found)
        self.assertIn('- your reply has no "parameters" object at the top level', feedback)
        self.assertIn('- these belong inside "inputs" or "parameters", not beside them: ledger',
                      feedback)
        # the two periods are read from the bound lines (W10); the currency is not bound
        self.assertEqual(found.derived, {"period_1": "2025-01", "period_2": "2025-02"})
        self.assertIn("- parameter home_currency: required, but no value was given; it is the "
                      "currency of the report", feedback)

    def test_parameters_the_binder_leaves_out_are_read_from_what_it_bound(self):
        # W10 (UC07): the binder dropped "parameters" twice, the planner's own SQL took over
        for title, rows in (("costs 2025-01", [["A", "G1", 10, 50, "EUR"],
                                               ["B", "G1", 4, 40, "EUR"]]),
                            ("costs 2025-02", [["A", "G1", 12, 60, "EUR"],
                                               ["B", "G1", 4, 44, "EUR"], ["C", "G2", 1, 7, "EUR"],
                                               ["A", "G1", 0, -5, "EUR"], ["D", "G2", 2, 4, "USD"]])):
            self.store.load(title, ["Article", "Cost centre", "Pieces", "Value", "Cur"], rows)
        self.store.load("rates", ["Month", "USD rate"], [["2025-01", 0.9], ["2025-02", 0.9]])
        sources = [{"table": table, "columns": {
            "period": {"value": period}, "item": "Article", "item_group": "Cost centre",
            "quantity": "Pieces", "amount": "Value", "currency": "Cur"}}
            for table, period in (("costs_2025_02", "2025-02"), ("costs_2025_01", "2025-01"))]
        rates = [{"table": "rates", "columns": {"period": "Month", "currency": {"value": "USD"},
                                                "rate": "USD rate"}}]
        found = binding("variance_bridge", self.store,
                        {"inputs": {"lines": sources, "rates": rates}}, self.REQUEST + " USD")
        self.assertFalse(found.problems(), binding_feedback(found))
        self.assertEqual(found.derived, self.PARAMETERS)
        self.assertEqual(found.record()["derived"], self.PARAMETERS)
        Run(LIBRARY.get("variance_bridge").recipe, found, self.store).execute()
        items = {row["item"]: row for row in records(self.store, "vb_items")}
        self.assertEqual((items["C"]["status"], items["C"]["mix"]), ("new", 7))
        self.assertEqual((items["D"]["status"], items["D"]["mix"]), ("new", 3.6))
        # a value the binder gives is kept
        given = binding("variance_bridge", self.store, {
            "inputs": {"lines": sources, "rates": rates},
            "parameters": dict(self.PARAMETERS, period_1="2025-02", period_2="2025-01")},
            self.REQUEST + " USD")
        self.assertEqual((given.parameters["period_1"], given.derived), ("2025-02", {}))

    def test_a_parameter_is_not_derived_when_the_data_leave_a_choice(self):
        self.store.load("costs", ["Period", "Item", "Amount", "Currency"],
                        [["2025-01", "A", 50, "EUR"], ["2025-02", "A", 60, "USD"],
                         ["2025-03", "A", 70, "EUR"]])
        found = binding("variance_bridge", self.store, {"inputs": {"lines": [{
            "table": "costs", "columns": {"period": "Period", "item": "Item",
                                          "amount": "Amount", "currency": "Currency"}}]}},
                        self.REQUEST)
        self.assertEqual(found.derived, {})
        self.assertEqual([error.split(":")[0] for error in found.errors],
                         ["parameter period_1", "parameter period_2",
                          "parameter home_currency"])
        self.store.load("months", ["Period", "Item", "Amount"],
                        [["January", "A", 50], ["February", "A", 60]])
        found = binding("variance_bridge", self.store, {"inputs": {"lines": [{
            "table": "months", "columns": {"period": "Period", "item": "Item",
                                           "amount": "Amount", "currency": {"value": "EUR"}}}]}},
                        self.REQUEST)
        self.assertEqual(found.derived, {"home_currency": "EUR"})

    def test_a_derive_naming_an_unknown_role_or_pick_is_refused(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "methods",
                            "variance_bridge.json")
        with open(path, encoding="utf-8") as handle:
            method = json.load(handle)["recipe"]
        for derive in ({"from": "lines.nothing", "pick": "only"},
                       {"from": "lines.period", "pick": "first"},
                       {"from": "lines.period", "except": "ledger", "pick": "only"}):
            with self.subTest(derive=derive):
                broken = json.loads(json.dumps(method))
                broken["parameters"][0]["derive"] = derive
                with self.assertRaises(RecipeError):
                    parse(broken)


class RecipeOutputSpecTest(unittest.TestCase):
    def recipe(self, output, parameters=()):
        return {"prefix": "t", "inputs": [{"name": "rows", "meaning": "rows", "roles": [
            {"name": "amount", "type": "number", "meaning": "an amount"}]}],
            "parameters": [{"name": name, "meaning": name} for name in parameters],
            "steps": [{"name": "total", "meaning": "the total",
                       "sql": "SELECT sum(amount) AS total FROM {rows}", "output": output}]}

    def test_a_malformed_spec_is_refused(self):
        from office_recipes import RecipeError, parse
        good = {"name": "total", "label": "Total ({p:unit})", "format": "number:2"}
        self.assertEqual(parse(self.recipe({"title": "Total", "columns": [good]}, ["unit"]))
                         .steps[0]["output"]["columns"][0]["format"], "number:2")
        for output, message in (
                ({"title": "Total", "columns": [dict(good, format="money")]}, "format"),
                ({"title": "Total", "columns": [good]}, "{p:unit}, which is not a parameter"),
                ({"title": "", "columns": [good]}, "short title"),
                ({"title": "Total", "columns": []}, "columns with distinct names"),
                ({"title": "Total", "columns": [dict(good, label="")]}, "short label")):
            with self.subTest(message=message):
                with self.assertRaises(RecipeError) as caught:
                    parse(self.recipe(output, ["unit"] if "parameter" not in message else []))
                self.assertIn(message, str(caught.exception))

    def test_a_label_without_its_parameter_leaves_no_brackets(self):
        from office_recipes import _label
        self.assertEqual(_label("Planned time ({p:unit})", {"unit": None}), "Planned time")
        self.assertEqual(_label("OEE by {grouping}", {}, "machine × week"),
                         "OEE by machine × week")


if __name__ == "__main__":
    unittest.main()
