import json
import unittest

import field_checks
import office_agent
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore

TERM = "A szerződés határozatlan időre jön létre, 60 napos felmondási idővel."
BREACH = "Az Adatfeldolgozó az adatvédelmi incidenst 24 órán belül bejelenti."
REGISTER = ("register", ["Adatfeldolgozó", "Adószám"],
            [["Sebespostás Kft.", "12345678-2-13"], ["FelhőBér Zrt.", "23456789-2-41"],
             ["Bakonyi Könyvelő Kft.", "45678901-2-19"], ["Hírlevélgyár Kft.", "89012345-2-42"]])


def agreement(name, tax):
    return ("ADATFELDOLGOZÓI SZERZŐDÉS\namely létrejött a Mintavállalat Kft. (adószám: "
            "11111111-2-41) mint Adatkezelő és %s (adószám: %s) mint Adatfeldolgozó között.\n"
            "1. Az adatkezelés célja: csomagok kézbesítése.\n2. %s\n3. %s" % (
                name, tax, TERM, BREACH))


TEXTS = [("Sebespostas.docx", agreement("Sebespostás Kft.", "12345678-2-13")),
         ("FelhoBer.docx", agreement("FelhőBér Zrt.", "23456789-2-41")),
         ("Bakonyi.pdf", agreement("Bakonyi Könyvelő és Tanácsadó Korlátolt Felelősségű "
                                   "Társaság", "45678901-2-19"))]
KNOWN = {field_checks.normalize(TERM), field_checks.normalize(BREACH)}


class SlippedTest(unittest.TestCase):
    """AL5 (.69, HU): the notice-period sentence as the tax number and the purpose."""

    def output(self, tax, purpose, note="Eltérés"):
        return {"name": "Összevetés", "columns": ["Adatfeldolgozó", "Adószám (szerződés)",
                                                  "Cél (szerződés)", "Megjegyzés"],
                "keys": ["nev", "adoszam", "cel", "megjegyzes"],
                "rows": [[row[0], tax, purpose, note] for row in REGISTER[2][:3]]}

    def test_a_sentence_in_a_field_column_is_found(self):
        found = field_checks.slipped([self.output(TERM, TERM)], KNOWN)
        self.assertEqual([(title, column, key, rows) for title, column, key, rows, _ in found],
                         [("Összevetés", "Adószám (szerződés)", "adoszam", [0, 1, 2]),
                          ("Összevetés", "Cél (szerződés)", "cel", [0, 1, 2])])

    def test_values_and_a_note_column_quoting_a_sentence_pass(self):
        self.assertEqual(field_checks.slipped(
            [self.output("12345678-2-13", "csomagok kézbesítése", note=TERM)], KNOWN), [])
        description = {"name": "Additional works", "columns": ["Designation", "Adószám"],
                       "rows": [[TERM, "12345678-2-13"]] * 3}
        self.assertEqual(field_checks.slipped([description], KNOWN), [])
        description["columns"][0] = "Megnevezés"
        self.assertEqual(field_checks.slipped([description], KNOWN), [])
        description["columns"][0] = "Bezeichnung"
        self.assertEqual(field_checks.slipped([description], KNOWN), [])
        for header in ("Jóváhagyott álláspont", "Approved position",
                       "Genehmigter Standpunkt", "Godkendt holdning", "Reserveposition",
                       "Naplóbejegyzés", "Log entry", "Logeintrag"):
            description["columns"][0] = header
            self.assertEqual(field_checks.slipped([description], KNOWN), [], header)

    def test_an_identifier_column_without_an_identifier_is_found(self):
        found = field_checks.slipped([self.output("határozatlan időre jön létre",
                                                  "csomagok kézbesítése")], KNOWN)
        self.assertEqual([column for _, column, _, _, _ in found], ["Adószám (szerződés)"])


class WrittenTest(unittest.TestCase):
    """AL5 (.69, HU): Bakonyi "nincs szerződés", though its agreement writes its tax
    number under the company's full name."""

    def output(self, verdicts):
        return {"name": "Összevetés", "columns": ["Adatfeldolgozó", "Van-e aláírt szerződés",
                                                  "Különleges adat"],
                "rows": [[row[0], verdict, "Nincs"]
                         for row, verdict in zip(REGISTER[2], verdicts)]}

    def test_an_item_missing_whose_identifier_a_document_writes(self):
        found = field_checks.written([self.output(["Igen", "Igen", "Nem", "Nem"])],
                                     [REGISTER], TEXTS)
        self.assertEqual(found, [("Összevetés", [("Bakonyi Könyvelő Kft.", "45678901-2-19",
                                                  "Bakonyi.pdf")])])

    def test_a_really_missing_item_and_other_absences_pass(self):
        self.assertEqual(field_checks.written([self.output(["Igen", "Igen", "Igen", "Nem"])],
                                              [REGISTER], TEXTS), [])
        # EN z3, f1: a category missing from the register is no missing agreement
        for verdict in ("No – missing in register: bank account number",
                        "No: register missing: ; agreement missing: bank account number"):
            output = {"name": "Comparison", "columns": ["Processor", "Data categories match"],
                      "rows": [[REGISTER[2][1][0], verdict]]}
            self.assertEqual(field_checks.written([output], [REGISTER], TEXTS), [])
        self.assertTrue(field_checks.counterpart_absent("Nincs aláírt szerződés", "Megjegyzés"))
        self.assertTrue(field_checks.counterpart_absent("Szerződés: hiányzik", "Description"))
        self.assertTrue(field_checks.counterpart_absent("missing_agreement", "Discrepancy type"))
        self.assertTrue(field_checks.counterpart_absent("Hiányik", "Talált dokumentum"))
        self.assertTrue(field_checks.uniform_checks.absent("nyilvántartásból kimaradt", "Eltérés típusa"))
        self.assertTrue(field_checks.counterpart_absent("No agreement found", "Note"))
        self.assertTrue(field_checks.counterpart_absent("missing", "Agreement"))
        # "no special category in the agreement" is about a field of it (HU fix2)
        self.assertFalse(field_checks.counterpart_absent("nincs",
                                                         "Különleges kategória (szerződés)"))

    def test_a_list_writing_every_identifier_is_no_items_document(self):
        listing = ("partners.docx", "Partnerek: " + ", ".join(row[1] for row in REGISTER[2]))
        self.assertEqual(field_checks.written([self.output(["Igen", "Igen", "Igen", "Nem"])],
                                              [REGISTER], TEXTS + [listing]), [])

    def test_an_item_missing_whose_name_a_document_writes_with_another_identifier(self):
        """AL5 (EN fix run): Sebespostás "no agreement", its agreement writing another tax
        number (the difference to show) under the same name."""
        texts = [(path, text.replace("12345678-2-13", "12345687-2-13"))
                 for path, text in TEXTS]
        found = field_checks.written([self.output(["Nem", "Igen", "Igen", "Nem"])],
                                     [REGISTER], texts)
        self.assertEqual(found, [("Összevetés", [("Sebespostás Kft.", "Sebespostás Kft.",
                                                  "Sebespostas.docx")])])


class AgentTest(unittest.TestCase):
    """AL5: the slipped field is emptied and the missing pair named; neither is "done"."""

    def test_slipped_fields_and_a_missed_pair_are_partial(self):
        store = TableStore()
        self.addCleanup(store.close)
        name, headers, rows = REGISTER
        store.load(name, headers, rows, source={"file": "register.xlsx"})
        query = ("SELECT r.adatfeldolgozo AS \"Adatfeldolgozó\", CASE WHEN r.adatfeldolgozo "
                 "LIKE 'Bakonyi%%' THEN 'Nem' ELSE 'Igen' END AS \"Van-e aláírt szerződés\", "
                 "'%s' AS \"Adószám (szerződés)\" FROM register r WHERE r.adatfeldolgozo NOT "
                 "LIKE 'Hírlevél%%'" % TERM)
        model = ScriptedModel(
            plan(step("out", "the result", uses=["register"], output=True, title="Összevetés")),
            sql(query), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run("Vesd össze a nyilvántartást a szerződésekkel.", store,
                                  "WORK PACK", TEXTS, model=model, lang="Hungarian",
                                  methods=False, rules=False)
        self.assertEqual(result["status"], office_agent.PARTIAL)
        keys = {(control.get("wording") or {}).get("key") for control in result["controls"]}
        self.assertIn("control_field_slipped", keys)
        self.assertIn("control_absent_written", keys)
        table = next(table for table in result["tables"] if table["name"] == "Összevetés")
        self.assertEqual({row[2] for row in table["rows"]}, {None})
        control = next(control for control in result["controls"]
                       if control["wording"]["key"] == "control_absent_written")
        rule = task_report.phrase("control_absent_written", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("Bakonyi.pdf", rule)

    def test_false_missing_row_is_removed_without_making_result_partial(self):
        store = TableStore()
        self.addCleanup(store.close)
        headers = ["Adatfeldolgozó", "Adószám", "Adatkezelési cél",
                   "Érintett adatkategóriák", "Szerződés"]
        rows = [[name, tax, "csomagok kézbesítése", "name, address", "SZ-%d" % (i + 1)]
                for i, (name, tax) in enumerate(REGISTER[2])]
        store.load("register", headers, rows, source={"file": "register.xlsx"})
        query = ("SELECT adatfeldolgozo AS \"Processor\", "
                 "CASE WHEN adatfeldolgozo LIKE 'Bakonyi%%' OR adatfeldolgozo LIKE 'Hírlevél%%' "
                 "THEN 'No agreement found' ELSE 'Agreement exists' END AS \"Agreement status\" "
                 "FROM register")
        model = ScriptedModel(
            plan(step("out", "the result", uses=["register"], output=True,
                      title="Differences")),
            sql(query), json.dumps({"cause": "-", "fixes": []}))
        result = office_agent.run(
            "Compare the processing register and agreements and list discrepancies.",
            store, "WORK PACK", TEXTS, model=model, lang="English", methods=False,
            rules=False)
        self.assertEqual(result["status"], office_agent.DONE, json.dumps(result["controls"], ensure_ascii=False))
        table = next(table for table in result["tables"] if table["name"] == "Differences")
        self.assertFalse(any("Bakonyi" in str(row[0]) for row in table["rows"]))
        self.assertTrue(any("Hírlevél" in str(row[0]) for row in table["rows"]))
        controls = [control for control in result["controls"]
                    if (control.get("wording") or {}).get("key") == "control_record_mended"]
        self.assertEqual(len(controls), 1)
        self.assertEqual(controls[0]["status"], office_agent.CHECK_PASSED)

if __name__ == "__main__":
    unittest.main()
