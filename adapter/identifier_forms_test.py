import json
import unittest

import identifier_forms
import office_agent
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

CLAIM = [["B-2611-%d" % n, 10.0 + n] for n in range(131, 137)]
REGISTER = [["B-2611-%d" % n, 10.0 + n] for n in range(131, 137)]


class LostPrefixTest(unittest.TestCase):
    def tables(self, claim=CLAIM, register=REGISTER):
        return [("claims", ["Voucher", "Amount"], claim),
                ("register", ["Voucher no.", "Amount"], register)]

    def test_a_cell_cut_at_its_prefix_is_found(self):
        output = {"name": "Missing", "rows": [["-2611-131", 1], ["2611-132", 2],
                                              ["B-2611-133", 3]]}
        [(title, cells)] = identifier_forms.lost_prefix(self.tables(), [output])
        self.assertEqual(title, "Missing")
        self.assertEqual(cells, [("-2611-131", "B-2611-131"), ("2611-132", "B-2611-132")])

    def test_whole_identifiers_and_other_text_are_not(self):
        output = {"name": "Missing", "rows": [["b-2611-131", "Hotel"], ["-5", "x"]]}
        self.assertEqual(identifier_forms.lost_prefix(self.tables(), [output]), [])

    def test_a_form_a_source_writes_is_not_cut(self):
        bare = [[row[0][2:], row[1]] for row in REGISTER]
        output = {"name": "Missing", "rows": [["2611-131", 1]]}
        self.assertEqual(identifier_forms.lost_prefix(self.tables(register=bare), [output]), [])


class FormsTest(unittest.TestCase):
    def test_a_prefix_on_one_side_only_is_found_when_an_output_lists_it(self):
        bare = [[row[0][2:], row[1]] for row in REGISTER]
        tables = [("claims", ["Voucher", "Amount"], CLAIM),
                  ("register", ["Voucher no.", "Amount"], bare)]
        output = {"name": "Not in the register", "rows": [["B-2611-131", 1]]}
        [(title, pairs)] = identifier_forms.forms(tables, [output])
        self.assertEqual(title, "Not in the register")
        self.assertEqual(pairs, [("claims.Voucher", "register.Voucher no.",
                                  "B-2611-131", "2611-131")])
        self.assertEqual(identifier_forms.forms(tables, [{"name": "x", "rows": [["Hotel"]]}]), [])

    def test_the_same_form_or_other_series_are_not(self):
        output = {"name": "Missing", "rows": [["B-2611-131", 1]]}
        self.assertEqual(identifier_forms.forms(
            [("claims", ["Voucher"], CLAIM), ("register", ["Voucher"], REGISTER)], [output]), [])
        other = [["T-2611-%d" % n] for n in range(131, 137)]
        self.assertEqual(identifier_forms.forms(
            [("claims", ["Voucher"], CLAIM[:3]), ("register", ["Voucher"], other[:3])],
            [output]), [])


class AgentTest(unittest.TestCase):
    """AK6 (67/68): the voucher numbers listed without their letter prefix."""

    def test_a_cut_identifier_fails_a_control(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("claims", ["Voucher", "Amount"], CLAIM, source={"file": "claims.xlsx"})
        store.load("register", ["Voucher no.", "Amount"], REGISTER[:3],
                   source={"file": "register.xlsx"})
        cut = ("SELECT substr(voucher, 2) AS \"Voucher\", amount AS \"Amount\" FROM claims "
               "WHERE substr(voucher, 2) NOT IN (SELECT substr(voucher_no, 2) FROM register)")
        model = ScriptedModel(
            plan(step("missing", "claims not in the register", uses=["claims", "register"],
                      output=True, title="Not in the register")),
            sql(cut), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Which claims are not in the register?", store,
                                  "WORK PACK: claims.xlsx, register.xlsx", [], model=model,
                                  lang="English", methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        [control] = [control for control in result["controls"] if control["wording"] and
                     control["wording"]["key"] == "control_identifier_cut"]
        self.assertIn("-2611-134 (B-2611-134)", control["wording"]["items"])
        rule = task_report.phrase("control_identifier_cut", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("azonos", rule)


if __name__ == "__main__":
    unittest.main()
