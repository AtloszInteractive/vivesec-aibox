import json
import unittest

import company_names
import office_agent
import task_report
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore


class RelationTest(unittest.TestCase):
    """AJ9: the same company under its spellings; two companies stay two."""

    def test_spellings_of_one_company_are_the_same(self):
        for a, b in (("Példa Bérszámfejtő Korlátolt Felelősségű Társaság",
                      "Példa Bérszámfejtő Kft."),
                     ("FelhőTár Zrt.", "Felhotar Zrt"),
                     ("Hírlevél-Szolgáltató Kft", "Hírlevél Szolgáltató Kft."),
                     ("Minta Zártkörűen Működő Részvénytársaság", "Minta Zrt."),
                     ("Example Payroll Services Limited", "Example Payroll Services Ltd."),
                     ("CloudVault GmbH", "Cloud-Vault GmbH"),
                     ("Muster Gesellschaft mit beschränkter Haftung", "Muster GmbH"),
                     ("Nordisk A/S", "Nordisk Aktieselskab"),
                     ("Shredder ApS", "Shredder Anpartsselskab"),
                     ("Muster GmbH & Co. KG", "Muster GmbH & Co KG"),
                     ("Iratőr", "Iratőr Kft.")):
            self.assertEqual(company_names.relation(a, b), "same", (a, b))
            self.assertEqual(company_names.key(a), company_names.key(b), (a, b))

    def test_words_around_the_name_in_a_documents_text_are_left_out(self):
        # 53/1 (AK2): "másrészről a(z) Felhőtár Zrt. (adatfeldolgozó)" against the register
        for a, b in (("a(z) Felhőtár Zrt. (adatfeldolgozó)", "FelhőTár Zrt."),
                     ("Példa Bérszámfejtő Kft. mint adatfeldolgozó", "Példa Bérszámfejtő Kft."),
                     ("the SysAdmin Ltd. (processor)", "SysAdmin Limited"),
                     ("Cloud-Vault GmbH, Berlin", "CloudVault GmbH")):
            self.assertEqual(company_names.key(a), company_names.key(b), (a, b))
        self.assertEqual(company_names.key("A.B.C. Kft."), "abc")
        self.assertNotEqual(company_names.key("a Példa Plusz Kft. (adatfeldolgozó)"),
                            company_names.key("Példa Kft."))

    def test_a_short_name_beside_the_full_one_is_only_maybe(self):
        self.assertEqual(company_names.relation("Adatpark", "Adatpark Informatikai Kft."),
                         "maybe")
        self.assertEqual(company_names.relation("DataPark IT Services Ltd.", "Data Park"),
                         "maybe")

    def test_two_companies_stay_two(self):
        for a, b in (("Példa Kft.", "Példa Plusz Kft."),
                     ("Rendszergazda Kft.", "Rendszergazda Plusz Kft."),
                     ("SysAdmin Ltd.", "SysAdmin Plus Ltd."),
                     ("Shredder ApS", "Courier Express ApS"),
                     ("IT", "IT Services Ltd."),
                     ("Adat", "Adatpark Kft.")):
            self.assertIsNone(company_names.relation(a, b), (a, b))
            self.assertNotEqual(company_names.key(a), company_names.key(b), (a, b))

    def test_the_sql_function_matches_the_spellings(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("register", ["Adatfeldolgozó"], [["Példa Bérszámfejtő Korlátolt "
                                                     "Felelősségű Társaság"],
                                                    ["Példa Plusz Kft."]])
        store.load("contracts", ["Partner"], [["Példa Bérszámfejtő Kft."], ["Példa Kft."]])
        result = store.query(
            "SELECT r.adatfeldolgozo, c.partner FROM register r LEFT JOIN contracts c "
            "ON company_key(r.adatfeldolgozo) = company_key(c.partner) ORDER BY r._row")
        self.assertEqual(result["rows"], [
            ["Példa Bérszámfejtő Korlátolt Felelősségű Társaság", "Példa Bérszámfejtő Kft."],
            ["Példa Plusz Kft.", None]])


REGISTER = ("register", [[2, "Bérszámfejtés", "Példa Bérszámfejtő Korlátolt Felelősségű "
                                              "Társaság"],
                         [3, "IT", "Rendszergazda Kft."],
                         [4, "Támogatás", "Rendszergazda Plusz Kft."],
                         [5, "Mentés", "Adatpark"]])
CONTRACTS = ("contracts", [[2, "AFSZ-01", "Példa Bérszámfejtő Kft."],
                           [3, "AFSZ-04", "Rendszergazda Kft."],
                           [4, "AFSZ-05", "Adatpark Informatikai Kft."]])
BOTH = {"register", "contracts"}


class VariantsTest(unittest.TestCase):

    def test_one_company_split_in_two_by_a_comparison(self):
        output = {"name": "Eltérések", "reads": BOTH, "rows": [
            ["Példa Bérszámfejtő Korlátolt Felelősségű Társaság", "nincs szerződés"],
            ["Rendszergazda Plusz Kft.", "nincs szerződés"],
            ["Példa Bérszámfejtő Kft.", "nincs a nyilvántartásban"]]}
        found = company_names.variants([output], [REGISTER, CONTRACTS])
        self.assertEqual([(item["relation"], item["names"], item["tables"]) for item in found],
                         [("same", ("Példa Bérszámfejtő Kft.", "Példa Bérszámfejtő Korlátolt "
                                    "Felelősségű Társaság"), ["Eltérések"])])

    def test_two_lists_of_one_comparison_count_as_well(self):
        missing = {"name": "Nincs szerződés", "reads": BOTH, "rows": [
            ["Példa Bérszámfejtő Korlátolt Felelősségű Társaság"]]}
        unknown = {"name": "Nincs nyilvántartva", "reads": BOTH, "rows": [
            ["Példa Bérszámfejtő Kft."]]}
        found = company_names.variants([missing, unknown], [REGISTER, CONTRACTS])
        self.assertEqual([(item["relation"], item["tables"]) for item in found],
                         [("same", ["Nincs nyilvántartva", "Nincs szerződés"])])

    def test_a_row_that_matches_both_names_and_lists_of_one_table_each_are_right(self):
        matched = {"name": "Egyeztetés", "reads": BOTH, "rows": [
            ["Példa Bérszámfejtő Korlátolt Felelősségű Társaság", "Példa Bérszámfejtő Kft.",
             "AFSZ-01"]]}
        self.assertEqual(company_names.variants([matched], [REGISTER, CONTRACTS]), [])
        register = {"name": "Nyilvántartás", "reads": {"register"},
                    "rows": [["Példa Bérszámfejtő Korlátolt Felelősségű Társaság"]]}
        contracts = {"name": "Szerződések", "reads": {"contracts"},
                     "rows": [["Példa Bérszámfejtő Kft."]]}
        self.assertEqual(company_names.variants([register, contracts], [REGISTER, CONTRACTS]),
                         [])

    def test_a_short_name_is_noted_never_merged(self):
        output = {"name": "Nincs szerződés", "reads": BOTH,
                  "rows": [["Rendszergazda Plusz Kft."], ["Adatpark"]]}
        found = company_names.variants([output], [REGISTER, CONTRACTS])
        # "Rendszergazda Kft." has its own agreement: no pair with "... Plusz Kft."
        self.assertEqual([(item["relation"], item["names"]) for item in found],
                         [("maybe", ("Adatpark", "Adatpark Informatikai Kft."))])
        self.assertEqual(company_names.maybe_notes("Hungarian", found), [
            "A(z) \u201eAdatpark\u201d és a(z) \u201eAdatpark Informatikai Kft.\u201d lehet "
            "ugyanaz a cég (rövid és teljes név), de a forrásokból ez nem dönthető el, ezért "
            "az eredmény külön kezeli őket; kérjük, ellenőrizze."])


class AgentTest(unittest.TestCase):
    """A task comparing the register with the agreements by the names as written."""

    SPLIT = ("SELECT r.adatfeldolgozo AS \"Adatfeldolgozó\", 'nincs szerződés' AS "
             "\"Eltérés\" FROM register r WHERE r.adatfeldolgozo NOT IN (SELECT partner FROM "
             "contracts) UNION ALL SELECT c.partner, 'nincs a nyilvántartásban' FROM "
             "contracts c WHERE c.partner NOT IN (SELECT adatfeldolgozo FROM register)")
    KEYED = SPLIT.replace("r.adatfeldolgozo NOT IN (SELECT partner",
                          "company_key(r.adatfeldolgozo) NOT IN (SELECT company_key(partner)")\
        .replace("c.partner NOT IN (SELECT adatfeldolgozo",
                 "company_key(c.partner) NOT IN (SELECT company_key(adatfeldolgozo)")

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.store.load("register", ["Tevékenység", "Adatfeldolgozó"],
                        [["Bérszámfejtés", "Példa Bérszámfejtő Korlátolt Felelősségű Társaság"],
                         ["IT", "Rendszergazda Kft."],
                         ["Támogatás", "Rendszergazda Plusz Kft."],
                         ["Mentés", "Adatpark"]],
                        source={"file": "nyilvantartas.xlsx"})
        self.store.load("contracts", ["Szám", "Partner"],
                        [["AFSZ-01", "Példa Bérszámfejtő Kft."],
                         ["AFSZ-04", "Rendszergazda Kft."],
                         ["AFSZ-05", "Adatpark Informatikai Kft."]],
                        source={"file": "szerzodesek.xlsx"})

    def run_task(self, *replies):
        model = ScriptedModel(
            plan(step("diff", "register against the agreements", uses=["register", "contracts"],
                      output=True, title="Eltérések")), sql(self.SPLIT), *replies)
        result = office_agent.run("Melyik adatfeldolgozóval nincs szerződés?", self.store,
                                  "WORK PACK: nyilvantartas.xlsx, szerzodesek.xlsx", (),
                                  model=model, lang="Hungarian", methods=False, rules=False)
        return model, result

    def test_the_reviewer_matches_the_names_and_the_short_name_is_noted(self):
        model, result = self.run_task(json.dumps({"cause": "names spelt differently", "fixes": [
            {"kind": "step", "name": "diff", "sql": self.KEYED}]}))
        self.assertIn("company_key(name)", model.calls[1]["system"])
        self.assertIn("item_name_variant_elteresek", model.calls[2]["user"])
        self.assertIn("company_key(a.name) = company_key(b.name)", model.calls[2]["user"])
        self.assertEqual(result["status"], office_agent.DONE)
        self.assertEqual(sorted(row[0] for row in result["tables"][0]["rows"]),
                         ["Adatpark", "Adatpark Informatikai Kft.", "Rendszergazda Plusz Kft."])
        self.assertTrue(any("\u201eAdatpark\u201d és a(z) \u201eAdatpark Informatikai Kft.\u201d "
                            "lehet ugyanaz a cég" in note
                            for note in result["plan"]["assumptions"]))

    def test_a_split_left_makes_the_result_partial(self):
        _, result = self.run_task(json.dumps({"cause": "-", "fixes": []}))
        self.assertEqual(result["status"], office_agent.PARTIAL)
        control = next(control for control in result["controls"]
                       if (control.get("wording") or {}).get("key") == "control_name_variant")
        rule = task_report.phrase("control_name_variant", "hu", **{
            key: value for key, value in control["wording"].items() if key != "key"})
        self.assertIn("két cégként szerepel: \u201cPélda Bérszámfejtő Kft.\u201d / \u201cPélda "
                      "Bérszámfejtő Korlátolt Felelősségű Társaság\u201d", rule)


if __name__ == "__main__":
    unittest.main()
