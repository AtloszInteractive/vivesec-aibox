import io
import json
import os
import re
import sys
import unittest
import zipfile
from unittest.mock import patch
from xml.dom import minidom

import deck_outline
import docgen
import docgen_test
import office_agent
import office_agent_test as agent_test
import office_task
import ooxml_guard
import pptx_master
import report_layout
import task_report as tr
import templates
from tablestore import TableStore

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
import template_set  # noqa: E402

COLUMNS = ["Machine", "Plant", "Line", "Shift", "Availability", "Performance", "Quality",
           "OEE", "Good units", "Planned min", "Excluded"]
FORMATS = ["code", "text", "text", "text", "percent:1", "percent:1", "percent:1", "percent:1",
           "integer", "amount", "flag"]
ROWS = [["over_limit", "P1", "L1", "A", 0.9, 0.95, 0.99, 0.84645, 12345, 480.5, 1],
        ["within_limit", "P1", "L2", "B", 0.8, 0.9, 0.98, 0.7056, 9000, 480, 0]]


def fake_result(**extra):
    result = {
        "status": "done", "lang": "Hungarian", "error": None,
        "request": "OEE gépenként 2025-ben, a cél 85%.", "params": {},
        "plan": {"summary": "", "assumptions": ["A műszak 480 perc."], "not_covered": []},
        "methods": [{"id": "oee", "version": 2, "title": "OEE by dimension"}],
        "recipes": [{"method": "oee", "version": 2, "status": "done", "binding": {},
                     "steps": [{"name": "by", "meaning": "per machine", "sql": "SELECT 1",
                                "table": "oee_by_machine", "rows": 2}],
                     "checks": [{"name": "range", "rule": "OEE is between 0 and 1",
                                 "status": "passed", "rows": 0}],
                     "outputs": []}],
        "parameters": [{"name": "target", "value": 0.85, "unit": "", "source": "request"}],
        "questions": [], "controls_skipped": [],
        "controls": [{"name": "total", "rule": "The lines add up to the total.",
                      "status": "failed", "rows": 2, "sql": "SELECT 2"}],
        "steps": [{"name": "extra", "title": "Lines", "status": "done", "sql": "SELECT 3",
                   "rows": 1}],
        "tables": [
            {"name": "OEE by machine", "table": "oee_by_machine", "origin": "recipe",
             "method": "oee", "version": 2, "step": "by", "columns": list(COLUMNS),
             "keys": ["k%d" % i for i in range(len(COLUMNS))], "formats": list(FORMATS),
             "rows": [list(row) for row in ROWS]},
            {"name": "Lines", "table": "extra", "origin": "plan", "step": "extra",
             "columns": ["line", "count"], "keys": ["line", "count"], "formats": None,
             "rows": [["L1", 3]]}],
        "sources": {"tables": [{"table": "shifts", "rows": 40, "path": "oee.xlsx",
                                "sheet": "Data"}], "documents": ["rules.docx"]},
    }
    result.update(extra)
    return result


def editor(title="OEE 2025", summary="Az L1 sor OEE-je 84,6%, a cél 85%.", sections=None,
           translations=None):
    reply = {"title": title, "summary": summary,
             "sections": sections if sections is not None else
             [{"heading": "Gépek", "text": "A tábla 2 gépet mutat.", "tables": ["t1"]}]}
    if translations is not None:
        reply["translations"] = translations
    return json.dumps(reply, ensure_ascii=False)


def docx_xml(data):
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        document = package.read("word/document.xml").decode("utf-8")
    minidom.parseString(document)
    return document


def table_headers(document):
    """The header row texts of every w:tbl of a document."""
    headers = []
    for table in re.findall(r"<w:tbl>.*?</w:tbl>", document, re.S):
        row = re.search(r"<w:tr>.*?</w:tr>", table, re.S).group(0)
        headers.append(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", row))
    return headers


class ManagementSummaryTest(unittest.TestCase):
    def result(self, **extra):
        data = fake_result(lang="English", request="Compare turnover. Write a management summary.",
                           controls=[], steps=[], methods=[], recipes=[], parameters=[], tables=[
            {"name": "Turnover", "columns": ["Current HUF", "Prior HUF", "Change %"],
             "formats": [None, None, "percent:1"], "rows": [[516.27, 1000, -0.48373]]},
        ])
        data.update(extra)
        return data

    def test_missing_editor_summary_uses_displayed_figures_and_is_partial(self):
        result = self.result()
        report = tr.describe(result)
        self.assertIn("Current HUF: 516.27", report["summary"])
        self.assertIn("Prior HUF: 1,000", report["summary"])
        self.assertIn("Change %: -48.4%", report["summary"])
        self.assertEqual(report["tables"][0]["rows"][0][-1], -0.48373)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(report["stop_code"], "report_summary")

    def test_editor_summary_survives_and_resolves_obsolete_planning_note(self):
        result = self.result(plan={"not_covered": ["The management summary is not a SQL step.",
                                                    "The source lacks weekly data."]})
        summary = "Turnover fell from 1,000 HUF to 516.27 HUF (-48.4%)."
        calls = []

        def model(system, user, **kwargs):
            calls.append(user)
            return editor(title="Turnover", summary=summary, sections=[])

        report = tr.describe(result, model)
        self.assertIn("requested management summary in the JSON summary field", calls[0])
        self.assertEqual(report["summary"], summary)
        self.assertEqual(report["not_covered"], ["The source lacks weekly data."])
        self.assertEqual(result["status"], "done")

    def test_recovery_keeps_failed_control_and_does_not_summarize_working_rows(self):
        error = {"code": "check_failed", "message": "Control failed"}
        result = self.result(status="partial", error=error)
        self.assertEqual(tr.describe(result)["stop_code"], "check_failed")
        self.assertEqual(result["error"], error)
        result["tables"][0]["working"] = True
        self.assertEqual(tr.describe(result)["summary"], "")

    def test_explicit_summary_requests_are_recognized_in_each_language(self):
        for request in ("Write an executive summary.", "Írj vezetői összefoglalót.",
                        "Skriv et ledelsesresumé.",
                        "Eine Zusammenfassung für die Geschäftsleitung, bitte."):
            with self.subTest(request=request):
                self.assertTrue(tr.wants_management_summary(request))

    def test_requests_without_a_management_summary_keep_existing_behavior(self):
        result = self.result(request="Compare turnover.")
        self.assertEqual(tr.describe(result)["summary"], "")
        self.assertEqual(result["status"], "done")


class NumberTest(unittest.TestCase):
    def test_numbers_are_found_with_identifiers_dates_and_suffixes_left_out(self):
        found = [(written, body, scale) for _, _, written, body, scale in tr.numbers_in(
            "2025-ben 61,5%-os, 1 234,5 millió, INV-2025-001, 2025-03-01, 08:30, M1, W10, "
            "3rd, -3,2 és 12.5 ezer")]
        self.assertEqual(found, [("2025", "2025", 1.0), ("61,5%", "61,5", 1.0),
                                 ("1 234,5", "1 234,5", 1e6), ("-3,2", "3,2", 1.0),
                                 ("12.5", "12.5", 1e3)])

    def test_a_written_number_matches_the_values_in_every_language_format(self):
        grounding = tr.Grounding()
        for value in (1234.5, 0.84645, 12345, 1200000, 7):
            grounding.add(value)
        for written in ("1 234,5", "1\u00a0234,50", "1,234.50", "1.234,5", "84,6", "84.65",
                        "0,85", "12 345", "12,345", "12.345", "7"):
            with self.subTest(written=written):
                self.assertTrue(grounding.has(written), written)
        self.assertTrue(grounding.has("1,2", scale=1e6))
        for written in ("77,5", "1 236", "84,7", "21 345", "8"):
            with self.subTest(written=written):
                self.assertFalse(grounding.has(written), written)
        grounding = tr.Grounding()
        grounding.add_text("A hibás pontlista 6.1,6.2,6.3, a zárópontok 6.1.6.2.6.3.")
        self.assertEqual(grounding._values, set())

    def test_the_figures_of_the_sources_ground_the_text_only_with_the_store(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("shifts", ["Line", "Stop min"], [["L1", 48], ["L2", 0]])
        result = fake_result()
        self.assertEqual(tr.ungrounded("48 perc állás", tr.grounding_of(result))[0][2], "48")
        self.assertEqual(tr.ungrounded("48 perc állás", tr.grounding_of(result, store)), [])
        texts = [("rules.docx", "A határérték 17,5 perc.")]
        self.assertEqual(tr.ungrounded("17,5 perc", tr.grounding_of(result, texts=texts)), [])

    def test_thousands_grouped_by_spaces_in_a_source_text_ground_the_same_figure(self):
        # W9: the list price of the FL-Konzol sheet ("4 850 Ft/db") was not grounded
        sheet = ("Listaár: 4 850 Ft/db (nettó)\nMennyiségi ár 100 db felett: 4\u00a0450 Ft/db\n"
                 "Tömeg: 1\u202f234,5 g; kód 12 345 678")
        grounding = tr.grounding_of(fake_result(), texts=[("adatlap.docx", sheet)])
        for written in ("4 850", "4850", "4.850", "4 450", "1 234,5", "12 345 678", "345 678",
                        "12 345", "100"):
            with self.subTest(written=written):
                self.assertTrue(grounding.has(written), written)
        for written in ("4 851", "8 504", "1 237"):
            with self.subTest(written=written):
                self.assertFalse(grounding.has(written), written)

    def test_a_sentence_holding_a_number_is_removed(self):
        text = "Az OEE 84,6%. Az átlag 77,5%, ami alacsony.\n- Egy pont 3 géppel.\nVége."
        spans = tr.ungrounded(text, tr.grounding_of(fake_result()))
        cleaned, removed = tr.remove_sentences(text, spans)
        self.assertEqual(removed, ["Az átlag 77,5%, ami alacsony."])
        self.assertEqual(cleaned, "Az OEE 84,6%.\n- Egy pont 3 géppel.\nVége.")

    def test_a_figure_worked_out_of_the_sources_is_kept(self):
        """UC24 (test 8): the availability the report works out of the outage log
        ("193 perc" of a 31-day month, 44 640 minutes) was removed as a number no source
        holds; the chat's arithmetic check (arith_check, X13) proves it now. A wrong
        percentage is still removed."""
        texts = [("kiesesek.txt", "Kiesés 1: 120 perc\nKiesés 2: 73 perc\n"
                                  "Időszak: 2026-03-01 – 2026-03-31")]
        grounding = tr.grounding_of(fake_result(), texts=texts)
        for text in ("A kiesés összesen 193 perc; a hónap 44 640 perc, (44 640 − 193) / 44 640 "
                     "= 99,57%.",
                     "A 44 640 perces hónapban 193 perc kiesés volt, a rendelkezésre "
                     "állás 99,57%."):
            with self.subTest(text=text):
                self.assertEqual(tr.ungrounded(text, grounding), [])
        wrong = "A 44 640 perces hónapban 193 perc kiesés volt, a rendelkezésre állás 98,12%."
        self.assertEqual([span[2] for span in tr.ungrounded(wrong, grounding)], ["98,12%"])
        self.assertEqual([span[2] for span in tr.ungrounded(
            "193 perc; a hónap 44 640 perc, (44 640 − 193) / 44 640 = 97,57%", grounding)],
            ["97,57%"])
        # without the sources nothing is worked out
        self.assertTrue(tr.ungrounded(text, tr.grounding_of(fake_result())))

    def test_display_formats_follow_the_language(self):
        self.assertEqual(tr.display(1234.5, "number:2", "en"), "1,234.50")
        self.assertEqual(tr.display(1234.5, "number:2", "hu"), "1\u00a0234,50")
        self.assertEqual(tr.display(-1234.5, "number:0", "de"), "-1.235")
        self.assertEqual(tr.display(0.84645, "percent:1", "hu"), "84,6%")
        self.assertEqual(tr.display(0.84645, "percent:1", "da"), "84,6\u00a0%")
        self.assertEqual(tr.display(0.25, "auto", "hu"), "0,25")
        self.assertEqual(tr.display(1, "flag", "de"), "ja")
        self.assertEqual(tr.display(True, "auto", "en"), "yes")
        self.assertEqual(tr.display("over_limit", "code", "hu", {"over_limit": "határ felett"}),
                         "határ felett")
        self.assertEqual(tr.resolve_formats(["amount", "amount", "bogus", None],
                                            [[1.0, 1.5, 2, 3]]),
                         ["number:0", "number:2", "auto", "auto"])


class DescribeTest(unittest.TestCase):
    def test_a_consistent_claim_beside_a_failed_control_is_left_out(self):
        # 40/5 (UC14 .57): "az árrészlet konzisztens", though the price list's control failed
        model = agent_test.ScriptedModel(editor(
            summary="Az L1 sor OEE-je 84,6%. Az árrészlet konzisztens.",
            sections=[{"heading": "Ellenőrzés", "text": "A sorok nem konzisztensek a "
                       "végösszeggel. Minden ellenőrzés teljesült.", "tables": ["t1"]}]))
        report = tr.describe(fake_result(), model)
        self.assertEqual(report["summary"], "Az L1 sor OEE-je 84,6%.")
        self.assertEqual(report["sections"][0]["text"],
                         "A sorok nem konzisztensek a végösszeggel.")
        self.assertEqual(report["editor"]["contradicted"],
                         ["Az árrészlet konzisztens.", "Minden ellenőrzés teljesült."])
        passed = fake_result()
        passed["controls"][0]["status"] = "passed"
        report = tr.describe(passed, agent_test.ScriptedModel(editor(
            summary="Az L1 sor OEE-je 84,6%. Az árrészlet konzisztens.")))
        self.assertEqual(report["summary"], "Az L1 sor OEE-je 84,6%. Az árrészlet konzisztens.")

    def test_a_foreign_script_the_editor_wrote_is_marked_with_one_note(self):
        # 19/1: the report's texts (DOCX, XLSX, PPTX, the panel) hold no unsourced CJK
        engine_note = office_agent.answer_guard.foreign_note("Hungarian", 2)
        result = fake_result(foreign_marked=2, plan={
            "summary": "", "assumptions": ["A műszak 480 perc.", engine_note],
            "not_covered": []})
        items, _ = tr._translatables(tr._base(result, "hu"))
        self.assertNotIn(engine_note, items.items.values())
        rule = next(key for key, text in items.items.items()
                    if text == "The lines add up to the total.")
        model = agent_test.ScriptedModel(editor(
            summary="Az L1 sor OEE-je 84,6%,\u4ee5\u53ca a cél 85%.",
            sections=[{"heading": "Gépek", "text": "A \u5317\u4eac gép 2 sort ad.",
                       "tables": ["t1"]}],
            translations={rule: "A sorok\u540c\u7406 összeadódnak."}))
        report = tr.describe(result, model, texts=[("rules.docx", "Gép: \u5317\u4eac")])
        self.assertEqual(report["summary"], "Az L1 sor OEE-je 84,6%, […] a cél 85%.")
        self.assertEqual(report["sections"][0]["text"], "A \u5317\u4eac gép 2 sort ad.")
        self.assertEqual(report["controls"][1]["rule"], "A sorok […] összeadódnak.")
        notes = [item for item in report["assumptions"]
                 if office_agent.answer_guard.is_foreign_note(item)]
        self.assertEqual(notes, [office_agent.answer_guard.foreign_note("Hungarian", 4)])
        document = docx_xml(tr.render_docx(report, now=0))
        self.assertNotIn("\u540c", document)
        self.assertIn("4, nem a válasz nyelvén írt részt kihagytam", document)

    def test_the_box_figure_codes_are_labelled_in_the_task_language(self):
        # 47/2 (AG7, UC39): the box's table and a plan's table taken from it; another
        # "figure" column keeps its values
        box = {"name": "Box", "table": "box_precalculation", "origin": "box",
               "columns": ["client", "figure", "amount"],
               "rows": [["A Kft.", "unbilled_surplus", 302500], ["A Kft.", "cost", 9],
                        ["A Kft.", "margin", -116200]]}
        plan = {"name": "Fedezet", "table": "s1", "origin": "plan",
                "columns": ["figure", "amount"], "rows": [["margin", -116200]]}
        other = {"name": "Mixed", "table": "s2", "origin": "plan",
                 "columns": ["figure", "amount"], "rows": [["margin", 1], ["Bevétel", 2]]}
        tables = tr._base(fake_result(tables=[box, plan, other]), "hu")["tables"]
        self.assertEqual([row[1] for row in tables[0]["rows"]],
                         ["Nem számlázott többlet", "Költség", "Fedezet"])
        self.assertEqual(tables[1]["rows"][0][0], "Fedezet")
        self.assertEqual([row[0] for row in tables[2]["rows"]], ["margin", "Bevétel"])
        english = tr._base(fake_result(tables=[box]), "en")["tables"][0]["rows"]
        self.assertEqual(english[0][1], "Unbilled surplus")

    def test_the_tables_are_taken_whole_and_the_unplaced_ones_added_at_the_end(self):
        items, _ = tr._translatables(tr._base(fake_result(), "hu"))
        model = agent_test.ScriptedModel(editor(translations=dict(
            items.items, x1="OEE gépenként", x2="Gép")))
        report = tr.describe(fake_result(), model)
        self.assertEqual(report["editor"], {"status": "written", "attempts": 1, "error": None})
        self.assertEqual([table["rows"] for table in report["tables"]],
                         [ROWS, [["L1", 3]]])
        self.assertEqual([table["origin"] for table in report["tables"]], ["recipe", "plan"])
        self.assertEqual(report["tables"][0]["name"], "OEE gépenként")
        self.assertEqual(report["tables"][0]["columns"][:2], ["Gép", "Plant"])
        self.assertEqual(report["tables"][1]["formats"], ["auto", "auto"])
        self.assertEqual([(s["heading"], s["tables"]) for s in report["sections"]],
                         [("Gépek", ["t1"]), ("Eredménytáblák", ["t2"])])
        self.assertEqual(report["number_check"]["removed"], [])
        system, user = model.calls[0]["system"], model.calls[0]["user"]
        self.assertIn("Never write a table", system)
        self.assertIn("Hungarian", system)
        self.assertIn('t1 "OEE by machine" (tested method "OEE by dimension"; 2 rows; in the '
                      'document: whole)', user)
        self.assertIn("84,6%", user)
        self.assertIn("x1: OEE by machine", user)

    def test_a_ranking_of_a_recipes_figures_is_described_as_the_recipes(self):
        result = fake_result()
        result["tables"][1].update(origin="recipe_view", method="oee", version=2,
                                   view_of="OEE by machine")
        model = agent_test.ScriptedModel(editor())
        report = tr.describe(result, model)
        self.assertEqual(report["tables"][1]["view_of"], "OEE by machine")
        user = model.calls[0]["user"]
        self.assertIn('t2 "Lines" (figures of tested method "OEE by dimension", in an order '
                      'chosen for this task; 1 rows; in the document: whole)', user)
        self.assertIn('t1 "OEE by machine" (tested method "OEE by dimension"; 2 rows; in the '
                      'document: in the workbook only)', user)
        self.assertNotIn(" oee ", user)
        self.assertEqual(tr._origin_note(report["tables"][1], "hu", "1 sor", report),
                         "A(z) OEE by dimension módszer számai, a feladathoz "
                         "választott sorrendben; 1 sor.")

    def test_a_ranking_of_a_recipe_table_named_in_the_request_language_keeps_its_spec(self):
        # the Runner names a recipe's table and its views in the request's language
        result = fake_result(recipes=[dict(fake_result()["recipes"][0],
                                           outputs=oee_outputs())])
        result["tables"][0]["name"] = "OEE gépenként"
        result["tables"][1].update(origin="recipe_view", method="oee", version=2,
                                   view_of="OEE gépenként", keys=["k0", "count"])
        report = tr.describe(result, None)
        view = report["tables"][1]
        self.assertEqual(view["wording"]["labels"][0], {"hu": "Gép"})
        self.assertEqual(view["columns"][0], "Gép")
        self.assertEqual(tr.placements(report)[report["tables"][0]["id"]], tr.WORKBOOK)

    def test_a_number_not_in_the_result_is_asked_again_then_its_sentence_removed(self):
        first = editor(summary="Az L1 OEE-je 84,6%. Az átlag 77,5%. Összesen 21 345 darab.",
                       sections=[{"heading": "Gépek", "text": "Szerinte 999 hiba volt.",
                                  "tables": ["t1", "t1", "t9"]}])
        second = editor(summary="Az L1 OEE-je 84,6%. Az átlag 77,5%.")
        model = agent_test.ScriptedModel(first, second)
        report = tr.describe(fake_result(), model)
        retry = model.calls[1]
        self.assertIn("77,5%, 21 345, 999", retry["user"])
        self.assertEqual([turn["role"] for turn in retry["history"]], ["user", "assistant"])
        self.assertEqual(report["editor"]["attempts"], 2)
        self.assertEqual(report["number_check"]["first"], {"numbers": 5, "grounded": 2})
        self.assertEqual({key: report["number_check"][key] for key in
                          ("numbers", "grounded", "removed")},
                         {"numbers": 4, "grounded": 3, "removed": ["Az átlag 77,5%."]})
        self.assertEqual(report["summary"], "Az L1 OEE-je 84,6%.")

    def test_a_table_and_headings_in_the_editors_text_are_dropped(self):
        text = "Bevezető.\n| Gép | OEE |\n|---|---|\n| L1 | 84,6% |\n## Összegzés\nVége."
        model = agent_test.ScriptedModel(editor(sections=[{"heading": "A", "text": text,
                                                           "tables": []}]))
        report = tr.describe(fake_result(), model)
        self.assertEqual(report["sections"][0]["text"], "Bevezető.\nÖsszegzés\nVége.")

    def test_a_translation_changing_a_number_keeps_the_english_label(self):
        result = fake_result()
        result["controls"][0]["rule"] = "At most 2 lines differ by 0.5."
        result["steps"] = []
        result["tables"] = result["tables"][:1]
        model = agent_test.ScriptedModel(editor())
        items, _ = tr._translatables(tr._base(result, "hu"))
        key = items.ids["At most 2 lines differ by 0.5."]
        code = items.ids["over limit"]
        model.replies = [editor(translations={key: "Legfeljebb 3 sor tér el 0,5-tel.",
                                              code: "határ felett"})]
        report = tr.describe(result, model)
        self.assertEqual(report["controls"][1]["rule"], "At most 2 lines differ by 0.5.")
        self.assertEqual(report["codes"], {"over_limit": "határ felett",
                                           "within_limit": "within limit"})
        self.assertTrue(tr.translation_ok("At most 2 lines differ by 0.5.",
                                          "Legfeljebb 2 sor tér el 0,5-tel."))

    def test_a_task_query_alias_left_untranslated_reads_as_a_label(self):
        result = fake_result()
        items, _ = tr._translatables(tr._base(result, "hu"))
        model = agent_test.ScriptedModel(editor(translations={
            items.ids["line"]: "line", items.ids["count"]: "darab_szám"}))
        report = tr.describe(result, model)
        self.assertEqual(report["tables"][1]["columns"], ["Line", "Darab szám"])

    def _construction_result(self):
        result = fake_result(tables=[{
            "name": "Pótmunka", "origin": "plan", "step": "m",
            "columns": ["subject/name/value/unit", "waterproofing_quantity", "Tétel"],
            "keys": ["a", "b", "c"], "sourced": [False, False, True], "formats": None,
            "rows": [["A", 1, "x"]]}])
        result["controls"] = []
        return result

    def test_a_technical_column_name_gets_a_header_in_the_task_language(self):
        # 52/5 (AJ5): the editor gives the technical names back as they were, twice
        result = self._construction_result()
        items, _ = tr._translatables(tr._base(result, "hu"))
        same = editor(translations={items.ids["subject/name/value/unit"]: "subject/name/value/unit",
                                    items.ids["waterproofing_quantity"]: "waterproofing_quantity"})
        relabel = json.dumps({"labels": {"c1": "Tárgy, név, érték, egység",
                                         "c2": "Vízszigetelés mennyisége"}}, ensure_ascii=False)
        model = agent_test.ScriptedModel(same, same, relabel)
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "off"}):
            report = tr.describe(result, model)
        self.assertEqual(report["tables"][0]["columns"],
                         ["Tárgy, név, érték, egység", "Vízszigetelés mennyisége", "Tétel"])

    def test_a_technical_column_name_without_an_answer_reads_as_words(self):
        result = self._construction_result()
        items, _ = tr._translatables(tr._base(result, "hu"))
        same = editor(translations={items.ids["waterproofing_quantity"]: "waterproofing_quantity"})
        bad = json.dumps({"labels": {"c1": "tárgy_név", "c2": "unit_price"}})
        model = agent_test.ScriptedModel(same, same, bad)
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "off"}):
            report = tr.describe(result, model)
        columns = report["tables"][0]["columns"]
        self.assertEqual(columns[0], "Subject name value unit")
        self.assertFalse(any(tr.technical_label(label) for label in columns))
        report = tr.describe(self._construction_result(), None, lang="hu")
        self.assertEqual(report["tables"][0]["columns"][1], "Waterproofing quantity")
        self.assertEqual(tr.describe(self._construction_result(), None, lang="en")
                         ["tables"][0]["columns"][0], "Subject name value unit")

    def test_a_reply_without_translations_gets_them_asked_for_in_the_correction(self):
        items, _ = tr._translatables(tr._base(fake_result(), "hu"))
        code = items.ids["over limit"]
        model = agent_test.ScriptedModel(editor(), editor(translations={
            key: "határ felett" if key == code else value
            for key, value in items.items.items()}))
        report = tr.describe(fake_result(), model)
        self.assertEqual(report["editor"]["attempts"], 2)
        self.assertIn("lacks \"translations\" for x1, x2", model.calls[1]["user"])
        self.assertEqual(report["codes"]["over_limit"], "határ felett")

    def test_a_few_missing_translations_keep_their_english_without_a_second_call(self):
        items, _ = tr._translatables(tr._base(fake_result(), "hu"))
        model = agent_test.ScriptedModel(editor(translations={
            key: value for key, value in list(items.items.items())[2:]}))
        report = tr.describe(fake_result(), model)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(report["editor"]["attempts"], 1)

    def test_english_words_in_the_editors_hungarian_text_are_asked_again(self):
        # test 6 (V3): "volume-növekedés", "a váltás nem occurred"
        first = editor(summary="Az L1 OEE-je 84,6%, a volume-növekedés miatt.",
                       sections=[{"heading": "Gépek", "text": "A váltás nem occurred.",
                                  "tables": ["t1"]}])
        second = editor(summary="Az L1 OEE-je 84,6%, a mennyiség növekedése miatt.")
        model = agent_test.ScriptedModel(first, second)
        report = tr.describe(fake_result(), model)
        self.assertEqual(len(model.calls), 2)
        self.assertIn("Your Hungarian text carries English words (volume, occurred): write "
                      "them in Hungarian.", model.calls[1]["user"])
        self.assertEqual(report["editor"]["english"], ["volume", "occurred"])
        self.assertEqual(report["summary"], "Az L1 OEE-je 84,6%, a mennyiség növekedése miatt.")
        # an English report is not checked
        model = agent_test.ScriptedModel(editor(summary="The volume grew; it occurred in May."))
        tr.describe(fake_result(lang="English"), model)
        self.assertEqual(len(model.calls), 1)

    def test_a_connective_the_editor_writes_again_is_replaced(self):
        # test 9 (X40, UC14 Feladat mód): "however" stayed in the report after its editor
        text = editor(summary="Az L1 OEE-je 84,6%, a selejtarány however magas.")
        model = agent_test.ScriptedModel(text, text, text, text)
        report = tr.describe(fake_result(), model)
        self.assertEqual(report["editor"]["english"], ["however"])
        self.assertEqual(report["summary"], "Az L1 OEE-je 84,6%, a selejtarány azonban magas.")
        # the prose report asks again too, then replaces
        texts = [("/d/a.txt", "Az L1 OEE-je 84,6%.")]
        reply = json.dumps({"title": "OEE", "summary": "Az L1 OEE-je 84,6%, a sor however jó.",
                            "sections": [{"heading": "Gépek", "text": "A szabály however "
                                                                      "egyértelmű."}]},
                           ensure_ascii=False)
        writer = agent_test.ScriptedModel(reply, reply, reply)
        report = tr.describe_prose(fake_result(), writer, lang="hu", texts=texts)
        self.assertGreaterEqual(len(writer.calls), 2)
        self.assertIn("carries English words (however)", writer.calls[1]["user"])
        self.assertEqual(report["summary"], "Az L1 OEE-je 84,6%, a sor azonban jó.")
        self.assertEqual(report["sections"][0]["text"], "A szabály azonban egyértelmű.")

    def test_a_count_the_tables_do_not_give_is_asked_again_then_left_out(self):
        # AJ2 (.64): "hat munkavállaló" over a check of seven, whose 28 rows the editor saw
        # only the first 25 of
        result = fake_result(controls=[])
        names = ["Kovács Anna", "Nagy Péter", "Szabó Eszter", "Tóth Gábor", "Horváth Lilla",
                 "Varga Bence", "Kiss Dóra"]
        result["tables"].append({
            "name": "Ellenőrzés", "table": "ellenorzes", "origin": "plan",
            "step": "ellenorzes", "columns": ["Munkavállaló", "Tétel", "Eltérés"],
            "keys": ["munkavallalo", "tetel", "elteres"], "formats": None,
            "rows": [[name, item, 0 if name == "Kovács Anna" else 500]
                     for name in names for item in ("Napidíj", "Szállás", "Parkolás",
                                                    "Útdíj")]})
        wrong = editor(summary="Hat munkavállaló elszámolását ellenőriztük. Hat "
                               "munkavállalónál találtunk eltérést.",
                       sections=[{"heading": "Eltérések", "text": "Lásd a táblát.",
                                  "tables": ["t3"]}])
        model = agent_test.ScriptedModel(wrong, wrong)
        report = tr.describe(result, model)
        self.assertIn("different values in all rows (how many of each there are): "
                      "Munkavállaló: 7; Tétel: 4", model.calls[0]["user"])
        self.assertIn("(3 more rows, not shown", model.calls[0]["user"])
        self.assertIn("Your text gives counts the tables do not: \"Hat munkavállaló\" (the "
                      "table \"Ellenőrzés\" holds 7 different values of \"Munkavállaló\" in "
                      "28 rows)", model.calls[1]["user"])
        # the part ("hat munkavállalónál ... eltérés") is a count the table gives
        self.assertEqual(report["summary"], "Hat munkavállalónál találtunk eltérést.")
        self.assertEqual(report["editor"]["count_claims"],
                         ["Hat munkavállaló elszámolását ellenőriztük."])
        right = editor(summary="Hét munkavállaló elszámolását ellenőriztük.")
        model = agent_test.ScriptedModel(right, right)
        self.assertEqual(tr.describe(result, model)["summary"],
                         "Hét munkavállaló elszámolását ellenőriztük.")
        self.assertFalse(any("counts the tables do not" in call["user"]
                             for call in model.calls))

    def test_named_prose_count_mismatches_are_mended_and_make_the_result_partial(self):
        result = fake_result(controls=[])
        result["tables"] = [{
            "name": "Return reasons", "table": "return_reasons", "origin": "plan",
            "step": "return_reasons", "columns": ["Category", "Count"],
            "keys": ["category", "count"], "formats": None,
            "rows": [["Manufacturing defect", 5], ["Colour differs", 4]],
        }, {
            "name": "Returns by product", "table": "return_products", "origin": "plan",
            "step": "return_products", "columns": ["Product", "Count"],
            "keys": ["product", "count"], "formats": None,
            "rows": [["Gerecse coat", 9], ["M\u00e1tra fleece", 4], ["Pilis boot", 5]],
        }]
        wrong = editor(summary="Manufacturing defect 4; Colour differs 3.", sections=[{
            "heading": "Products", "text": "Gerecse coat, M\u00e1tra fleece and Pilis boot "
            "each account for 4-4 items.", "tables": ["t4"],
        }])
        model = agent_test.ScriptedModel(wrong, wrong)
        report = tr.describe(result, model)
        self.assertEqual(report["summary"], "Manufacturing defect 5; Colour differs 4.")
        self.assertEqual(report["sections"][0]["text"], "")
        self.assertEqual(report["status"], tr.PARTIAL)
        self.assertEqual(result["status"], tr.PARTIAL)
        self.assertTrue(any(control.get("wording", {}).get("key") == "control_prose_count"
                            and control["status"] == "failed"
                            for control in report["controls"]))

    def test_settled_category_counts_override_stale_numbers_in_summary_and_deck(self):
        request = "Make a two-slide presentation about allocated claims."
        result = fake_result(lang="English", request=request, controls=[], recipes=[],
                             steps=[{"status": "done", "table": "verified", "settled_amount_at": 2,
                                     "settled_categories": {
                                 "defect": ("Manufacturing defect", 3),
                                 "colour": ("Colour differs", 1),
                             }}])
        result["tables"] = [{"name": "Verified reasons", "table": "verified",
                             "columns": ["Category", "Count", "Refund (EUR)"],
                             "rows": [["Manufacturing defect", 3, 250], ["Colour differs", 1, 150]]},
                            {"name": "Independent figures", "columns": ["Records"],
                             "rows": [[7]]}]
        report = tr.describe(result, agent_test.ScriptedModel(editor(
            title="Claims report", summary="Seven defects; colour mismatch: 3 claims.",
            sections=[])))
        self.assertEqual(report["summary"], "3 defects; colour mismatch: 1 claims.")
        self.assertEqual((result["status"], report["status"]), (tr.PARTIAL, tr.PARTIAL))
        report["status"] = result["status"] = tr.DONE
        reply = json.dumps({"slides": [{"kind": "cover", "title": "Claims"},
            {"kind": "closing", "title": "Claims by reason", "bullets": [
                "Defect: 7 claims", "Total refunds: 400 EUR"],
             "kpis": [{"value": "7", "label": "Defect"}],
             "notes": "3 issues were due to colour mismatch."}]})
        with patch.dict(deck_outline.SETTINGS, {"design": True}):
            deck = deck_outline.plan(report, result, request, (),
                                     agent_test.ScriptedModel(reply, reply))
        slide = deck["slides"][1]
        self.assertEqual(slide["bullets"], ["Defect: 3 claims", "Total refunds: 400 EUR"])
        self.assertEqual(slide["kpis"][0]["value"], "3")
        self.assertEqual(slide["notes"], "1 issues were due to colour mismatch.")
        self.assertEqual((result["status"], report["status"]), (tr.PARTIAL, tr.PARTIAL))

    def test_settled_shares_are_prompted_repaired_and_marked_partial(self):
        request = "Make a two-slide presentation about claims."
        facts = {"defect": ("Manufacturing defect", 5), "colour": ("Colour differs", 4),
                 "late": ("Arrived late", 15)}
        result = fake_result(lang="English", request=request, controls=[], recipes=[],
                             steps=[{"status": "done", "settled_categories": facts}],
                             tables=[{"name": "Verified reasons", "columns": ["Category", "Count"],
                                      "rows": list(facts.values())}])
        claim = "Manufacturing defect and Colour differs account for half of returns."
        writer = agent_test.ScriptedModel(editor(
            title="Returns", summary=claim + " Arrived late accounts for 62.5%.", sections=[]))
        report = tr.describe(result, writer)
        self.assertIn("Manufacturing defect: 5 (20.8% of 24)", writer.calls[0]["user"])
        self.assertIn("37.5% (9 cases)", report["summary"])
        self.assertIn("62.5%", report["summary"])
        self.assertEqual((result["status"], report["status"]), (tr.PARTIAL, tr.PARTIAL))
        report["status"] = result["status"] = tr.DONE
        model = agent_test.ScriptedModel(*[json.dumps({"slides": [
            {"kind": "cover", "title": "Returns"},
            {"kind": "closing", "title": "Product problems drive half of returns", "bullets": [claim],
             "notes": "Product problems \u2014 manufacturing defect and colour differs combined \u2014 lead."},
        ]})] * 2)
        with patch.dict(deck_outline.SETTINGS, {"design": True}):
            deck = deck_outline.plan(report, result, request, (), model)
        self.assertIn("Manufacturing defect: 5 (20.8% of 24)", model.calls[0]["user"])
        self.assertIn("37.5% (9 cases)", deck["slides"][1]["bullets"][0])
        self.assertIn("37.5% (9 cases)", deck["slides"][1]["title"])
        self.assertEqual((result["status"], report["status"]), (tr.PARTIAL, tr.PARTIAL))

    def test_a_prose_total_or_currency_against_the_result_is_failed_not_rewritten(self):
        result = fake_result(controls=[])
        result["tables"] = [{
            "name": "Visszaküldési okok", "table": "returns", "origin": "plan",
            "step": "returns", "columns": [
                "Ok-kategoria", "Darabszám", "Összeg (Ft)", "Arány (%)"],
            "keys": ["reason", "count", "amount", "share"], "formats": None,
            "rows": [
                ["MÉRET", 8, 249920, 33.3],
                ["MINŐSÉG", 5, 146950, 20.8],
                ["SZÍN", 4, 98960, 16.7],
                ["Összesen", 24, 708760, 100.0],
            ],
        }]
        for summary, kind in (
                ("A 24 tételből 8 méretes, 5 sérült; a visszatérítés "
                 "összesen 691 760 Ft.", "amount"),
                ("A 24 tételből 8 méretes, 5 sérült; a visszatérítés "
                 "összesen 708 760 USD.", "currency")):
            with self.subTest(kind=kind):
                wrong = editor(summary=summary, sections=[{
                    "heading": "Összegzés",
                    "text": "A Gerecse kabát 24-ből 9 alkalommal került vissza; "
                            "a 7/9 méretprobléma közül 5 sérült.",
                    "tables": ["t1"],
                }])
                model = agent_test.ScriptedModel(wrong, wrong)
                report = tr.describe(result, model, texts=[
                    ("report-source.txt", "Hibás összeg: 691 760 Ft.")])
                self.assertIn("monetary totals or currencies", model.calls[1]["user"])
                self.assertEqual(report["summary"], summary)
                self.assertEqual(report["status"], "partial")
                self.assertEqual(result["status"], "partial")
                self.assertTrue(any(
                    control["status"] == "failed" and
                    control.get("wording", {}).get("key") == "control_prose_total"
                    for control in report["controls"]))
                self.assertTrue(any(
                    item["kind"] == kind for item in report["editor"]["total_claims"]))

    def test_prose_item_ids_must_agree_with_the_section_table(self):
        result = fake_result(controls=[])
        result["tables"].append({
            "name": "Turesen kivuli meresi pontok", "table": "oot", "origin": "plan",
            "step": "oot", "columns": ["Eszkoz", "Elteres", "Tures"],
            "keys": ["eszkoz", "elteres", "tures"], "formats": None,
            "rows": [["ME-06", "+0,09 bar", "\u00b10,06 bar"],
                     ["ME-10", "+23 V", "\u00b120 V"]],
        })
        wrong = editor(sections=[{
            "heading": "Turesen kivul", "text": "A ME-09 es a ME-10 van turesen kivul.",
            "tables": ["t3"]}])
        model = agent_test.ScriptedModel(wrong, wrong)
        report = tr.describe(result, model)
        self.assertIn("identifiers that are not rows", model.calls[1]["user"])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(result["status"], "partial")
        self.assertIn("ME-09", report["editor"]["item_claims"][0]["missing"])
        self.assertTrue(any(control.get("wording", {}).get("key") == "control_prose_item"
                            for control in report["controls"]))

    def test_a_ranking_other_than_the_tables_own_is_asked_again_then_left_out(self):
        # 44/3 (AF4): the second of the table left out of "the largest decreases"
        result = fake_result(controls=[])
        result["tables"].append({
            "name": "Régiók", "table": "regiok", "origin": "plan", "step": "regiok",
            "columns": ["Vevőkörzet", "Változás"], "keys": ["korzet", "valtozas"],
            "formats": None,
            "rows": [["BUDAPEST", -638.0], ["BÁCS-KISKUN ÉSZAK", -719.1],
                     ["BÁCS-KISKUN DÉL", -120.5], ["HEVES", -451.0], ["BÉKÉS", -282.8]]})
        wrong = editor(sections=[{"heading": "Régiók", "text": "Csökkent. A legnagyobb "
                                  "csökkenés: BÁCS-KISKUN ÉSZAK (-719,1), HEVES (-451,0), "
                                  "BÉKÉS (-282,8).", "tables": ["t3"]}])
        model = agent_test.ScriptedModel(wrong, wrong)
        report = tr.describe(result, model)
        self.assertIn("Your text names BÁCS-KISKUN ÉSZAK, HEVES, BÉKÉS as the smallest (most "
                      "negative) rows of the table \"Régiók\" by \"Változás\", but the "
                      "table's own order gives BÁCS-KISKUN ÉSZAK, BUDAPEST, HEVES",
                      model.calls[1]["user"])
        self.assertEqual(report["sections"][0]["text"], "Csökkent.")
        self.assertEqual(report["editor"]["misranked"], [
            "A legnagyobb csökkenés: BÁCS-KISKUN ÉSZAK (-719,1), HEVES (-451,0), BÉKÉS "
            "(-282,8)."])

    def test_a_sentence_against_the_full_year_is_asked_again_then_left_out(self):
        # 45/2 (AG2): .62 B1 executive summary, Bramac -49.8% against the full year 2022
        store = TableStore()
        self.addCleanup(store.close)
        for name, figures in (("Bramac", (11245465864, 10875529883, 5608497733)),
                              ("COM", (1920000000, 1777818298, 1023609668))):
            store.load(name.lower(), ["Megrendelő", "2022 Évérték", "2022 Azonos időszak",
                                      "2023 Évérték"],
                       [["M1"] + [value // 2 for value in figures],
                        ["M2"] + [value - value // 2 for value in figures],
                        ["Összeredmény"] + list(figures)], summaries=True,
                       source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": name})
        result = fake_result(controls=[])
        result["tables"].append({
            "name": "Lapok", "table": "lapok", "origin": "plan", "step": "lapok",
            "columns": ["Lap", "Változás %", "Változás a teljes évhez %"],
            "keys": ["lap", "v", "vt"], "formats": None,
            "rows": [["Bramac", -48.4, -50.1], ["COM", -42.4, -46.7]]})
        wrong = editor(summary="A Bramac forgalma 50,1%-kal csökkent. A COM 42,4%-kal.")
        model = agent_test.ScriptedModel(wrong, wrong)
        report = tr.describe(result, model, store=store)
        self.assertIn("Your text gives 50,1% for Bramac: that is the change against the full "
                      "year 2022", model.calls[1]["user"])
        self.assertIn("against the same period of 2022 it is -48.4%", model.calls[1]["user"])
        self.assertEqual(report["summary"], "A COM 42,4%-kal.")
        self.assertEqual(report["editor"]["period_claims"],
                         ["A Bramac forgalma 50,1%-kal csökkent."])

    def test_a_prose_percentage_disagreeing_with_the_result_table_is_partial(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("bramac", ["Megrendel\u0151", "2022 Azonos id\u0151szak",
                               "2023 \u00c9v\u00e9rt\u00e9k"],
                   [["M1", 10875529883.07, 5608497733.35],
                    ["\u00d6sszeredm\u00e9ny", 10875529883.07, 5608497733.35]], summaries=True,
                   source={"file": "f.xlsx", "path": "/d/f.xlsx", "sheet": "Bramac"})
        result = fake_result(controls=[])
        result["tables"].append({
            "name": "Lapok", "table": "lapok", "origin": "plan", "step": "lapok",
            "columns": ["Lap", "V\u00e1ltoz\u00e1s %"], "keys": ["lap", "valtozas"],
            "formats": None, "rows": [["Bramac", -48.1]],
        })
        right = editor(summary="A Bramac forgalma 48,4%-kal cs\u00f6kkent.")
        model = agent_test.ScriptedModel(right, right)
        report = tr.describe(result, model, store=store,
                             texts=[("note.txt", "Bramac: 48,4%")])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(report["summary"], "A Bramac forgalma 48,4%-kal cs\u00f6kkent.")
        self.assertTrue(any(control.get("wording", {}).get("key") == "control_prose_period"
                            for control in report["controls"]))
        self.assertEqual(report["editor"]["table_period_claims"][0]["said"], "48,4%")

    def test_a_query_alias_reads_as_words_unless_it_is_camel_case(self):
        self.assertEqual([tr.pretty_label(label) for label in
                          ("unit_price", "Új_érték", "Uj_atlag_ertek", "TotalAmount",
                           "Net amount")],
                         ["Unit price", "Új érték", "Uj atlag ertek", "TotalAmount",
                          "Net amount"])

    def test_an_english_report_asks_for_no_translation(self):
        model = agent_test.ScriptedModel(editor(summary="OEE of L1 is 84.6%."))
        report = tr.describe(fake_result(lang="English"), model)
        self.assertNotIn("TRANSLATE", model.calls[0]["user"])
        self.assertNotIn("translations", model.calls[0]["system"])
        self.assertEqual(report["tables"][0]["name"], "OEE by machine")
        self.assertEqual(report["sections"][-1]["heading"], "Result tables")

    def test_without_a_usable_editor_the_report_has_the_tables_and_a_fixed_title(self):
        for replies in ((RuntimeError("model down"),), ("no json", "still none")):
            with self.subTest(replies=replies):
                model = agent_test.ScriptedModel(*replies)
                report = tr.describe(fake_result(), model)
                self.assertEqual(report["editor"]["status"], "failed")
                self.assertTrue(report["editor"]["error"])
                self.assertEqual(report["title"], "A feladat eredménye")
                self.assertEqual(report["summary"], "")
                self.assertEqual(report["sections"], [{"heading": "Eredménytáblák", "text": "",
                                                       "tables": ["t1", "t2"]}])

    def test_a_task_waiting_for_answers_does_not_call_the_editor(self):
        model = agent_test.ScriptedModel()
        result = fake_result(status="question", tables=[], questions=[
            {"question": "Melyik év?", "status": "open", "default": "2025"}])
        report = tr.describe(result, model)
        self.assertEqual(model.calls, [])
        self.assertEqual(report["editor"]["status"], "none")
        self.assertEqual(report["open_questions"], [{"question": "Melyik év?", "status": "open",
                                                     "answer": "2025"}])
        self.assertEqual(report["status_line"],
                         "A feladat válaszokra vár; még semmi sem készült el.")


def oee_outputs(**changes):
    """The output spec of the fake oee table, as office_recipes gives it."""
    spec = {"step": "by", "table": "oee_by_machine", "title": "OEE by machine",
            "titles": {"hu": "OEE gépenként"}, "grouping": None, "role": "main",
            "brief": None, "extract": None,
            "columns": [{"name": "k%d" % i, "label": label,
                         "labels": {"hu": "Gép"} if i == 0 else {}}
                        for i, label in enumerate(COLUMNS)]}
    spec.update(changes)
    return [spec]


def package_parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return {name: package.read(name) for name in package.namelist()}


class RenderTest(unittest.TestCase):
    def report(self, result=None, **extra):
        return tr.describe(result or fake_result(**extra), agent_test.ScriptedModel(editor()))

    def test_the_docx_is_a_report_in_the_builtin_look(self):
        data = tr.render_docx(self.report(), now=0)
        document = docx_xml(data)
        parts = package_parts(data)
        headers = table_headers(document)
        self.assertEqual(headers, [COLUMNS, ["Line", "Count"],
                                   ["Név", "Érték", "Egység", "Forrás"],
                                   ["Kontroll", "Fajta", "Eredmény"]])
        self.assertEqual(document.count('w:orient="landscape"'), 1)
        self.assertNotIn("folytatás", document)
        for text in ("Összefoglaló", "84,6%", "12\u00a0345", "480,50", "over limit",
                     "nem teljesült: 2 sor sérti",
                     "oee.xlsx, Data: 40 sor", "Módszer és források"):
            self.assertIn(text, document)
        appendix = document.index("Módszer és források")
        for text in ("OEE by machine: A(z) OEE by dimension módszerrel számolva; "
                     "2 sor.", "Lines: A feladathoz összeállított számítás; 1 sor.",
                     "A táblák eredete"):
            self.assertGreater(document.index(text), appendix, text)
        self.assertNotIn("oee v2", document)
        self.assertNotIn("tesztelt", document)
        self.assertLess(document.index("Megjegyzések"), document.index("Módszer és források"))
        self.assertIn("<w:pageBreakBefore/>", document)
        self.assertIn(b"Calibri", parts["word/styles.xml"])
        self.assertIn(b"OEE 2025", parts["word/header1.xml"])
        footer = parts["word/footer1.xml"].decode("utf-8")
        self.assertIn(" PAGE ", footer)
        self.assertIn(" NUMPAGES ", footer)
        self.assertIn("1970-01-01", footer)

    def test_the_pdf_carries_the_report_in_the_frame(self):
        data = tr.render_pdf(self.report(), now=0)
        self.assertTrue(data.startswith(b"%PDF"))
        if b"/ToUnicode" in data:      # an embedded Unicode font (not on every machine)
            text = docgen_test.pdf_text(data)
            for word in ("Összefoglaló", "Módszer és források", "480,50", "1970-01-01"):
                self.assertIn(word, text)
        self.assertEqual(office_task.render(self.report(), "pdf")[:4], b"%PDF")

    def test_a_heading_without_text_turns_the_page_with_its_landscape_table(self):
        report = tr.describe(fake_result(), agent_test.ScriptedModel(editor(sections=[
            {"heading": "Gépek", "text": "", "tables": ["t1"]}])))
        document = docx_xml(tr.render_docx(report, now=0))
        portrait_end = document.index("<w:sectPr")
        self.assertLess(portrait_end, document.index(">Gépek<"))
        self.assertLess(document.index(">Gépek<"), document.index('w:orient="landscape"'))

    def test_a_long_table_is_an_extract_and_a_detail_table_is_in_the_workbook_only(self):
        rows = [["m%02d" % i, "P1", "L1", "A", 0.9, 0.9, 0.9, ((i * 7) % 25) / 25.0, i, 480, 0]
                for i in range(25)]
        rows[3][7] = None
        result = fake_result()
        result["recipes"][0]["outputs"] = oee_outputs(
            extract={"by": "k7", "order": "desc"}) + [
            {"step": "d", "table": "detail", "title": "Lines detail", "titles": {},
             "role": "detail", "brief": None, "extract": None, "columns": []}]
        result["tables"][0]["rows"] = rows
        result["tables"][1].update(name="Lines detail", table="detail", origin="recipe",
                                   method="oee", version=2)
        report = tr.describe(result, agent_test.ScriptedModel(editor(sections=[
            {"heading": "Gépek", "text": "A tábla a gépeket mutatja.", "tables": ["t1", "t2"]}])))
        self.assertEqual(tr.placements(report), {"t1": tr.EXTRACT, "t2": tr.WORKBOOK})
        indexes, spec = tr.extract_rows(report["tables"][0])
        ranked = sorted((i for i in range(25) if i != 3), key=lambda i: -rows[i][7])
        self.assertEqual(indexes, ranked[:tr.EXTRACT_ROWS])
        self.assertEqual(spec["column"], 7)
        document = docx_xml(tr.render_docx(report))
        tables = re.findall(r"<w:tbl>.*?</w:tbl>", document, re.S)
        self.assertEqual(len(tables), 3)
        self.assertEqual(tables[0].count("<w:tr>"), tr.EXTRACT_ROWS + 1)
        self.assertIn(">m%02d<" % ranked[0], tables[0])
        self.assertIn("Kivonat: a \u201eOEE\u201d szerinti legnagyobb 10 sor (25 sorból).",
                      document)
        self.assertIn("Minden sor a munkafüzet \u201eOEE gépenként\u201d lapján van.", document)
        self.assertIn("A teljes \u201eLines detail\u201d tábla (1 sor) a munkafüzet "
                      "\u201eLines detail\u201d lapján van.", document)
        self.assertIn("Részletek a munkafüzetben", document)
        self.assertEqual(table_headers(document)[1], ["Név", "Érték", "Egység", "Forrás"])

    def test_without_an_extract_order_the_first_rows_are_shown(self):
        rows = [["L%d" % i, i] for i in range(tr.WORD_ROWS + 5)]
        report = self.report(fake_result(tables=[
            {"name": "Long", "origin": "plan", "columns": ["a", "b"], "keys": ["a", "b"],
             "formats": None, "rows": rows}]))
        self.assertEqual(tr.extract_rows(report["tables"][0]),
                         (list(range(tr.EXTRACT_ROWS)), None))
        document = docx_xml(tr.render_docx(report))
        self.assertIn("Kivonat: az első 10 sor (25 sorból).", document)

    def test_an_absolute_ascending_extract_puts_rows_without_a_number_last(self):
        table = {"columns": ["a", "b"], "extract": {"column": 1, "order": "asc", "abs": True},
                 "rows": [["x", -5], ["y", "n/a"], ["z", 2], ["w", -2]]}
        self.assertEqual(tr.extract_rows(table)[0], [2, 3, 0, 1])

    def test_a_wide_table_shows_its_brief_columns_on_a_portrait_page(self):
        result = fake_result()
        result["recipes"][0]["outputs"] = oee_outputs(brief=["k0", "k2", "k7"])
        document = docx_xml(tr.render_docx(self.report(result)))
        self.assertEqual(table_headers(document)[0], ["Gép", "Line", "OEE"])
        self.assertNotIn('w:orient="landscape"', document)
        self.assertIn("11 oszlopból 3 látható", document)

    def test_a_table_whose_numbers_would_break_on_an_upright_page_turns_landscape(self):
        def document(value):
            report = self.report(fake_result(tables=[
                {"name": "Groups", "origin": "plan", "keys": ["g"] + ["v%d" % i for i in range(8)],
                 "columns": ["Group"] + ["Amount %d" % i for i in range(8)],
                 "formats": ["text"] + ["number:2"] * 8,
                 "rows": [["G%d" % i] + [value] * 8 for i in range(3)]}]))
            return docx_xml(tr.render_docx(report))
        self.assertNotIn('w:orient="landscape"', document(12.5))
        self.assertIn('w:orient="landscape"', document(136772831.61))

    def test_a_columns_width_keeps_its_numbers_and_words_whole(self):
        header = ["Invoice", "Item", "Amount"]
        rows = [["IR-10020B", "a rather long description of the invoiced item " * 2,
                 "136 772 831,61"]]
        size = report_layout.table_font_size(3)
        widths = report_layout._widths(header, rows, [None, None, "right"], 9000, size)
        least, _ = report_layout._needs(header, rows, [None, None, "right"], size)
        self.assertLessEqual(sum(widths), 9000)
        self.assertTrue(all(width >= need for width, need in zip(widths, least)))
        self.assertGreater(least[2], least[0])

    def test_the_methods_wording_names_its_table_not_the_editor(self):
        result = fake_result()
        result["recipes"][0]["outputs"] = oee_outputs()
        model = agent_test.ScriptedModel(editor(translations={"x1": "Rossz cím"}))
        report = tr.describe(result, model)
        self.assertNotIn(": OEE by machine\n", model.calls[0]["user"])
        self.assertNotIn(": Machine\n", model.calls[0]["user"])
        self.assertEqual(report["tables"][0]["name"], "OEE gépenként")
        self.assertEqual(report["tables"][0]["columns"][0], "Gép")

    def test_an_organisation_frame_keeps_its_header_and_gets_the_footer(self):
        frame = report_layout.builtin_frame("hu")
        frame.parts["word/header1.xml"] = (b"<w:hdr/>", templates.PART_TYPES["header"])
        frame.doc_parts.append(("header", "word/header1.xml"))
        frame.refs.append(("header", "default", "word/header1.xml"))
        before = (list(frame.refs), sorted(frame.parts))
        parts = package_parts(tr.render_docx(self.report(), frame=frame))
        self.assertEqual(parts["word/header1.xml"], b"<w:hdr/>")
        self.assertIn("word/footer1.xml", parts)
        self.assertNotIn("word/header2.xml", parts)
        self.assertEqual((frame.refs, sorted(frame.parts)), before)

    def test_the_organisations_logo_in_the_builtin_header_only(self):
        import company_logo
        logo = company_logo.read(template_set.LOGO)
        data = tr.render_docx(self.report(), now=0, logo=logo)
        parts = package_parts(data)
        self.assertEqual(parts["word/media/logo.png"], logo.data)
        header = parts["word/header1.xml"].decode("utf-8")
        self.assertIn('r:embed="rIdLogo1"', header)
        self.assertLess(header.index("<w:drawing>"), header.index("OEE 2025"))
        ooxml_guard.check(data, "docx", name="r.docx")
        frame = report_layout.builtin_frame("hu")
        self.assertNotIn("word/media/logo.png",
                         package_parts(tr.render_docx(self.report(), frame=frame, logo=logo)))
        deck = package_parts(tr.render_pptx(self.report(), now=0, logo=logo))
        self.assertEqual(deck["ppt/media/logo.png"], logo.data)

    def test_an_auto_number_column_gets_the_decimals_its_values_need(self):
        table = {"formats": ["auto", "auto", "auto", "text"],
                 "rows": [[1, 2.5, 0.123456, "a"], [3, 1.25, 2, "b"]]}
        self.assertEqual(tr.column_formats(table), ["number:0", "number:2", "number:4", "text"])

    def test_a_year_column_shows_no_thousands_grouping(self):
        # 40/5 (AC6, UC20 .57): a reference's year read "2 020"
        table = {"columns": ["Referencia azonosító", "ev", "Mérő db", "Év összeg"],
                 "formats": ["text", "auto", "auto", "number:0"],
                 "rows": [["REF-07", 2020, 3000, 2025.5], ["REF-09", 2023, 120, 1999]]}
        formats = tr.column_formats(table)
        self.assertEqual(formats, ["text", "year", "number:0", "number:0"])
        self.assertEqual(tr.display(2020, formats[1], "hu"), "2020")
        self.assertEqual(tr.display(3000, formats[2], "hu"), "3\u00a0000")

    def test_a_task_querys_column_of_method_codes_shows_them_as_codes(self):
        table = {"formats": ["auto", "text", "auto", "auto"],
                 "rows": [["over_limit", "over_limit", "L1", "other"],
                          [None, "within_limit", "L2", "within_limit"]]}
        codes = {"over_limit": "határ felett", "within_limit": "határon belül"}
        self.assertEqual(tr.column_formats(table, codes), ["code", "code", "auto", "code"])
        self.assertEqual(tr.column_formats(table), ["auto", "text", "auto", "auto"])
        recipe = {"origin": "recipe", "formats": ["code"], "rows": [["over_limit"],
                                                                    ["within_limit"]]}
        self.assertEqual(tr._code_values([recipe, dict(table, origin="plan")]),
                         ["over_limit", "within_limit", "other"])

    def test_the_xlsx_has_an_overview_and_every_row_unrounded_with_formats_and_a_trace(self):
        data = tr.render_xlsx(self.report())
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            names = package.namelist()
            sheets = {name: package.read(name).decode("utf-8") for name in names
                      if name.endswith(".xml")}
        for text in sheets.values():
            minidom.parseString(text)
        self.assertIn("xl/worksheets/sheet4.xml", names)
        self.assertIn('formatCode="0.0%"', sheets["xl/styles.xml"])
        self.assertIn('formatCode="#,##0.00"', sheets["xl/styles.xml"])
        self.assertIn("<v>0.84645</v>", sheets["xl/worksheets/sheet1.xml"])
        self.assertIn('state="frozen"', sheets["xl/worksheets/sheet1.xml"])
        self.assertIn("<autoFilter", sheets["xl/worksheets/sheet1.xml"])
        workbook = sheets["xl/workbook.xml"]
        self.assertLess(workbook.index('name="OEE by machine"'), workbook.index('name="Áttekintés"'))
        self.assertLess(workbook.index('name="Áttekintés"'), workbook.index('name="Nyomvonal"'))
        overview = sheets["xl/worksheets/sheet3.xml"]
        for text in ("OEE 2025", "Az L1 sor OEE-je 84,6%, a cél 85%.", "Munkalap", "teljes",
                     "nem teljesült: 2 sor sérti"):
            self.assertIn(text, overview)
        self.assertNotIn("nem tesztelt", overview)
        self.assertNotIn("Eredet", overview)
        try:
            import openpyxl
        except ImportError:
            return
        book = openpyxl.load_workbook(io.BytesIO(data))
        self.assertEqual(book.sheetnames[-2], "Áttekintés")
        first = book["OEE by machine"]
        # the title and an empty row sit above the first sheet's header
        self.assertEqual(first["A1"].value, "OEE 2025")
        self.assertEqual([cell.value for cell in first[3]], COLUMNS)
        self.assertEqual(first.max_row, 5)
        self.assertEqual(first.freeze_panes, "A4")
        self.assertEqual(first.auto_filter.ref, "A3:K5")
        self.assertEqual(first["A4"].value, "over limit")
        self.assertEqual(first["H4"].value, 0.84645)
        self.assertEqual(first["H4"].number_format, "0.0%")
        self.assertEqual(first["K4"].value, "igen")
        self.assertEqual([cell.value for cell in book["Lines"][1]], ["Line", "Count"])
        trace = [[cell.value for cell in row] for row in book["Nyomvonal"].iter_rows()]
        self.assertEqual(trace[0], ["Fajta", "Név", "Leírás", "Sorok", "Állapot", "Lekérdezés"])
        self.assertEqual([row[0] for row in trace[1:]],
                         ["eredménytábla", "eredménytábla", "módszerlépés",
                          "módszer-ellenőrzés", "feladatlépés", "feladatkontroll"])
        self.assertEqual(trace[1][1:3], ["OEE by machine", "módszer: OEE by dimension"])
        self.assertEqual(trace[2][2], "a feladathoz összeállított számítás")
        self.assertEqual(trace[3][5], "SELECT 1")


def stopped_result():
    """A partial task stopped by its time limit, a step without a title failed."""
    result = fake_result(status="partial",
                         error={"code": "time_limit",
                                "message": "the time limit of 600 s was reached"})
    result["steps"] = [
        {"name": "napi_osszesites", "title": "Napi összesítés", "status": "done",
         "sql": "SELECT koltseghely FROM src", "rows": 1},
        {"name": "calc_daily_totals", "title": "", "status": "failed",
         "error": "no such column: netto", "sql": "SELECT netto FROM src"},
        {"name": "heti", "title": "Heti összesítés", "status": "skipped",
         "error": "built on a step that failed: calc_daily_totals"}]
    result["tables"][1] = {
        "name": "Napi összesítés", "table": "napi_osszesites", "origin": "plan",
        "step": "napi_osszesites", "columns": ["Költséghely", "net_koltes_ft"],
        "sourced": [True, False], "keys": ["koltseghely", "net_koltes_ft"], "formats": None,
        "rows": [["Gyártás", 3]]}
    return result


class CustomerTextTest(unittest.TestCase):
    """R-M4: the report's main part is business text in the report's language; the
    origin of the tables, the stop and the steps not computed are in the appendix and
    on the trace sheet."""

    def report(self, result):
        items, _ = tr._translatables(tr._base(result, "hu"))
        model = agent_test.ScriptedModel(editor(
            summary="A `napi_osszesites` szerint a net_koltes_ft 3.",
            translations={items.ids["net_koltes_ft"]: "Nettó költés (Ft)"}))
        return tr.describe(result, model), model, items

    def test_names_and_labels_read_as_words_and_a_files_header_is_kept(self):
        report, model, items = self.report(stopped_result())
        self.assertNotIn("Költséghely", items.ids)
        self.assertEqual(report["tables"][1]["columns"], ["Költséghely", "Nettó költés (Ft)"])
        self.assertEqual(report["summary"], "A Napi összesítés szerint a Nettó költés (Ft) 3.")
        self.assertIn("never mention queries, SQL", model.calls[0]["system"])
        prompt = model.calls[0]["user"]
        self.assertIn("NOT COMPUTED:\n- Heti összesítés: skipped\n- 1 further working steps",
                      prompt)
        for text in ("Calc daily", "calc_daily_totals", "no such column", "600 s"):
            self.assertNotIn(text, prompt, text)
        self.assertIn("STOPPED: The task reached its time limit.", prompt)

    def test_the_stop_and_the_steps_not_computed_are_in_the_appendix_only(self):
        report, _, _ = self.report(stopped_result())
        document = docx_xml(tr.render_docx(report, now=0))
        appendix = document.index(">Módszer és források<")
        main = document[:appendix]
        self.assertIn("Az eredmény részleges", main)
        for text in ("time limit", "no such column", "calc_daily_totals", "Calc daily",
                     "nem tesztelt", "tesztelt számítás", "időkorlát", "Nem készült el"):
            self.assertNotIn(text, main, text)
        rest = document[appendix:]
        for text in ("A leállás oka", "A feladat elérte az időkorlátot.", "Nem készült el",
                     "Heti összesítés: kihagyva", "további 1 munkalépés", "A táblák eredete",
                     "Napi összesítés: A feladathoz összeállított számítás; 1 sor."):
            self.assertIn(text, rest, text)
        for text in ("time limit", "no such column", "calc_daily_totals"):
            self.assertNotIn(text, rest, text)
        with zipfile.ZipFile(io.BytesIO(tr.render_xlsx(report, now=0))) as package:
            overview = package.read("xl/worksheets/sheet3.xml").decode("utf-8")
            trace = package.read("xl/worksheets/sheet4.xml").decode("utf-8")
        self.assertNotIn("time limit", overview)
        self.assertNotIn("időkorlát", overview)
        for text in ("leállás", "time_limit", "A feladat elérte az időkorlátot.",
                     "the time limit of 600 s was reached", "no such column: netto",
                     "SELECT netto FROM src", "eredménytábla"):
            self.assertIn(text, trace, text)

    def test_an_empty_column_is_left_out_of_the_docx_but_kept_in_the_workbook(self):
        columns = ["Nap", "Darab"] + ["Üres %d" % i for i in range(10)] + ["Selejt"]
        rows = [["H", 1203] + [None] * 10 + [24], ["K", 1100] + [""] * 10 + [None]]
        result = fake_result(tables=[{"name": "Napi", "origin": "plan", "columns": columns,
                                      "keys": ["c%d" % i for i in range(len(columns))],
                                      "sourced": [True] * len(columns), "formats": None,
                                      "rows": rows}])
        report = tr.describe(result, agent_test.ScriptedModel(editor()))
        self.assertEqual(tr.word_columns(report["tables"][0]), ([0, 1, 12], False))
        document = docx_xml(tr.render_docx(report))
        self.assertEqual(table_headers(document)[0], ["Nap", "Darab", "Selejt"])
        self.assertNotIn("oszlopból", document)
        self.assertNotIn('w:orient="landscape"', document)
        with zipfile.ZipFile(io.BytesIO(tr.render_xlsx(report))) as package:
            self.assertIn("Üres 9", package.read("xl/worksheets/sheet1.xml").decode("utf-8"))


class ReportedRecoveryTest(unittest.TestCase):
    def test_report_total_failure_does_not_claim_the_task_was_stopped(self):
        for lang, forbidden in (("hu", "A feladat le\u00e1llt"), ("en", "stopped before"),
                                ("da", "stoppede, f\u00f8r"), ("de", "vor dem Abschluss")):
            report = {"stop_code": "prose_total", "lang": lang}
            text = tr._stop_reason(report)
            self.assertNotIn(forbidden, text, lang)
            self.assertTrue(text, lang)


class PhaseLimitTest(unittest.TestCase):
    """AK16 follow-up: a phase after the calculation that ran out of its time leaves the
    result partial, naming the missing output in the report's language."""

    WORDS = {"English": "The presentation was not finished",
             "Hungarian": "A prezentáció nem készült el",
             "Danish": "Præsentationen blev ikke færdig",
             "German": "Die Präsentation wurde nicht innerhalb"}

    def test_a_done_result_turns_partial_and_names_the_missing_deck_in_every_language(self):
        for lang, words in self.WORDS.items():
            result = fake_result(lang=lang)
            report = tr.describe(result, None)
            self.assertEqual(report["status"], "done")
            tr.phase_limited(report, result, "deck")
            self.assertEqual((report["status"], result["status"], report["stop_code"]),
                             ("partial", "partial", tr.PHASE_LIMIT), lang)
            self.assertIn(words, report["stop_line"], lang)
            self.assertEqual(result["error"]["code"], tr.PHASE_LIMIT)
            self.assertEqual(report["status_line"], tr.phrase("status_partial", report["lang"]))

    def test_every_phase_has_its_wording_in_all_four_languages(self):
        for phase in tr.PHASES:
            texts = {tr.phrase("stop_phase_" + phase, lang) for lang in ("en", "hu", "da", "de")}
            self.assertEqual(len(texts), 4, phase)

    def test_an_earlier_stop_keeps_its_reason_and_the_phase_is_a_note(self):
        result = stopped_result()
        report = tr.describe(result, None)
        tr.phase_limited(report, result, "template")
        self.assertEqual(report["stop_code"], "time_limit")
        self.assertEqual(report["stop_line"], tr.phrase("stop_time_limit", report["lang"]))
        self.assertIn(tr.phrase("stop_phase_template", report["lang"]), report["assumptions"])
        self.assertEqual(report["status"], "partial")

    def test_two_phases_are_both_named_in_the_stop_line(self):
        result = fake_result(lang="English")
        report = tr.describe(result, None)
        tr.phase_limited(report, result, "report")
        tr.phase_limited(report, result, "template")
        self.assertEqual(report["phase_limits"], ["report", "template"])
        self.assertIn("editor's wording", report["stop_line"])
        self.assertIn("Filling the sample", report["stop_line"])
        with self.assertRaises(ValueError):
            tr.phase_limited(report, result, "nothing")


class LetterWorkbookTest(unittest.TestCase):
    """48/5 (AH3): the workbook of a result that is a letter has its tables on the first
    sheet, never an empty "Result tables" part, and the trace last."""

    def letter(self, result=None):
        reply = json.dumps({"title": "Eltérések", "summary": "Az L1 OEE-je 84,6%.",
                            "sections": [{"heading": "", "text": "- Az L1 sor jó.\n"
                                                                 "- A cél 85%."}]},
                           ensure_ascii=False)
        writer = agent_test.ScriptedModel(reply, reply)
        report = tr.describe_prose(result or fake_result(), writer, lang="hu", letter=True,
                                   texts=[("/d/a.txt", "Az L1 OEE-je 84,6%, a cél 85%.")])
        self.assertEqual(report["tables"], [])
        return report

    def sheets(self, data):
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            return {name: package.read(name).decode("utf-8") for name in package.namelist()
                    if name.endswith(".xml")}

    def test_the_calculated_tables_are_the_first_sheets_and_the_trace_the_last(self):
        report = self.letter()
        files = self.sheets(tr.render_xlsx(report, now=0))
        book = files["xl/workbook.xml"]
        order = [book.index(name) for name in ('name="OEE by machine"', 'name="Lines"',
                                               'name="Áttekintés"', 'name="Nyomvonal"')]
        self.assertEqual(order, sorted(order))
        self.assertIn("<v>0.84645</v>", files["xl/worksheets/sheet1.xml"])
        # the title band above the header, which the filter and the frozen pane follow
        self.assertIn("Eltérések", files["xl/worksheets/sheet1.xml"])
        self.assertIn('ySplit="3"', files["xl/worksheets/sheet1.xml"])
        self.assertNotIn("A dokumentumban", files["xl/worksheets/sheet3.xml"])
        self.assertIn("SELECT 3", files["xl/worksheets/sheet4.xml"])

    def test_without_a_table_the_items_of_the_text_make_the_first_sheet(self):
        report = self.letter(fake_result(tables=[]))
        files = self.sheets(tr.render_xlsx(report, now=0))
        book = files["xl/workbook.xml"]
        self.assertLess(book.index('name="Megállapítások"'), book.index('name="Áttekintés"'))
        self.assertIn("Az L1 sor jó.", files["xl/worksheets/sheet1.xml"])
        self.assertIn("A cél 85%.", files["xl/worksheets/sheet1.xml"])
        self.assertNotIn("A dokumentumban", files["xl/worksheets/sheet2.xml"])

    def test_the_first_sheet_has_the_logo_and_the_frames_colour(self):
        import company_logo
        import investigation_export_test as kit
        report = self.letter()
        data = tr.render_xlsx(report, now=0, logo=company_logo.read(kit.small_png()),
                              frame=kit.FakeFrame("C00000", "Arial"))
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            names = package.namelist()
            sheet1 = package.read("xl/worksheets/sheet1.xml").decode("utf-8")
            styles = package.read("xl/styles.xml").decode("utf-8")
        self.assertIn("xl/media/logo.png", names)
        self.assertIn('<drawing r:id="rId1"/>', sheet1)
        self.assertIn('rgb="FFC00000"', styles)
        self.assertIn('<name val="Arial"/>', styles)

    def test_the_headers_get_the_sources_accents_and_long_titles_a_readable_sheet(self):
        # 50/3 (AI3, .64): "Regi szoveg", "Targyalasi kerdes"; the sheet "Piros szintű
        # eltérések (partner" cut at 31 characters
        matrix = {"name": "Piros szintű eltérések (partneri engedély szükséges)",
                  "table": "piros", "origin": "plan", "step": "piros",
                  "columns": ["Pont", "Regi_szoveg", "Targyalasi_kerdes"],
                  "keys": ["pont", "regi_szoveg", "targyalasi_kerdes"], "formats": None,
                  "rows": [["14.2", "A jogvitákra a rendes bíróság illetékes.", "Elfogadjuk?"]]}
        reply = json.dumps({"title": "Eltérések", "summary": "A 14.2 pont eltér.",
                            "sections": [{"heading": "", "text": "A 14.2 pont eltér."}]},
                           ensure_ascii=False)
        report = tr.describe_prose(
            fake_result(tables=[matrix]), agent_test.ScriptedModel(reply, reply), lang="hu",
            letter=True, texts=[("/d/szabalyzat.md", "Az eltérésmátrix tartalmazza: pont, "
                                 "régi szöveg, új szöveg, tárgyalási kérdés.")])
        self.assertEqual(report["data_tables"][0]["columns"],
                         ["Pont", "Régi szöveg", "Tárgyalási kérdés"])
        book = self.sheets(tr.render_xlsx(report, now=0))["xl/workbook.xml"]
        self.assertIn('name="Piros szintű eltérések"', book)


class SecondRetestTest(unittest.TestCase):
    """R-M4, 2nd part (retest 2026-12-03, E07, E23, E30, E34, E55, E57): no tested/untested
    wording, the engine's identifiers and English notes worded, percentages shown once,
    the last column of a wide table kept."""

    def test_percentage_points_are_never_multiplied_again(self):
        table = {"origin": "recipe", "formats": ["percent:1", "percent:1"],
                 "rows": [[8, 0.08], [5, 0.05], [12.5, 0.125]], "columns": ["a", "b"]}
        formats = tr.column_formats(table)
        self.assertEqual(formats, ["points:1", "percent:1"])
        self.assertEqual(tr.display(8, formats[0], "hu"), "8,0%")
        self.assertEqual(tr.display(0.08, formats[1], "hu"), "8,0%")
        self.assertEqual(tr.display(8, formats[0], "de"), "8,0\u00a0%")
        self.assertEqual(tr.excel_format(formats[0]), '0.0"%"')
        result = fake_result(tables=[{"name": "Kedvezmény", "origin": "plan", "step": "k",
                                      "columns": ["Tétel", "Kedvezmény"],
                                      "keys": ["tetel", "kedvezmeny"], "sourced": [True, True],
                                      "formats": [None, "percent:1"],
                                      "rows": [["A", 8], ["B", 5]]}])
        report = tr.describe(result, agent_test.ScriptedModel(editor(
            sections=[{"heading": "", "text": "", "tables": ["t1"]}])))
        document = docx_xml(tr.render_docx(report))
        self.assertIn(">8,0%<", document)
        self.assertNotIn("800", document)

    def test_a_percent_column_shows_the_source_percentage_or_none(self):
        """Q7: the 0.5% penalty read 0.0%, 10% read 0.1%, the 4% price rise 0.0%: a column
        mixing fractions with larger figures was taken for percentage points. Fractions and
        points each show the source percentage; a column mixing them keeps its numbers."""
        cases = (([0.005, 0.1, 0.04], ["0,5%", "10,0%", "4,0%"]),
                 ([0.5, 10, 4, 12], ["0,5", "10,0", "4,0", "12,0"]),
                 ([0.005, 0.1, 0.04, 30], ["0,005", "0,100", "0,040", "30,000"]),
                 ([10, 4, 2.5], ["10,0%", "4,0%", "2,5%"]),
                 ([1500000, 25], ["1 500 000", "25"]))
        for values, shown in cases:
            table = {"formats": ["percent:1"], "rows": [[v] for v in values], "columns": ["x"]}
            fmt = tr.column_formats(table)[0]
            self.assertEqual([tr.display(v, fmt, "hu") for v in values],
                             [text.replace(" ", "\u00a0") for text in shown], values)

    def test_engine_names_notes_and_values_read_as_business_text(self):
        result = fake_result(
            parameters=[{"name": "annual_quantity", "value": 12000.0, "value_text": None,
                         "unit": None, "source": "user"},
                        {"name": "min_warranty_months", "value": 12, "value_text": None,
                         "unit": "months", "source": "unverified"},
                        {"name": "discount_share", "value": 0.15, "value_text": None,
                         "unit": "fraction", "source": "document"},
                        {"name": "offer_date", "value": None, "value_text": "2026-11-30",
                         "unit": "date", "source": "request"}],
            questions=[{"name": "fuvar", "question": "Mekkora a fuvardíj?", "status": "assumed",
                        "default": 12000.0}],
            tables=[{"name": "Ajánlatok", "origin": "plan", "step": "a",
                     "columns": ["ajanlat_szam", "Tétel"], "keys": ["ajanlat_szam", "tetel"],
                     "sourced": [True, True], "formats": None,
                     "rows": [["AJ-01", "Szelep"]]}])
        result["plan"]["assumptions"] = [office_agent.UNVERIFIED_NOTE % "min_warranty_months"]
        items, _ = tr._translatables(tr._base(result, "hu"))
        self.assertIn("ajanlat_szam", items.ids)
        self.assertNotIn("Tétel", items.ids)
        model = agent_test.ScriptedModel(editor(
            summary="Az ajánlatokat (t1) összevetettük; a t1 tábla mutatja.",
            sections=[{"heading": "", "text": "", "tables": ["t1"]}],
            translations={items.ids["ajanlat_szam"]: "Ajánlatszám",
                          items.ids["annual_quantity"]: "Éves mennyiség",
                          items.ids["months"]: "hónap"}))
        report = tr.describe(result, model)
        self.assertEqual(report["tables"][0]["columns"], ["Ajánlatszám", "Tétel"])
        self.assertEqual(report["summary"],
                         "Az ajánlatokat összevetettük; a \u201eAjánlatok\u201d tábla mutatja.")
        prompt = model.calls[0]["user"]
        self.assertIn("- Annual quantity = 12\u00a0000 (user)", prompt)
        self.assertIn("(assumed: 12\u00a0000)", prompt)
        self.assertNotIn("12000.0", prompt)
        document = docx_xml(tr.render_docx(report))
        for text in ("Éves mennyiség", ">12\u00a0000<", ">hónap<", ">15%<",
                     "Min warranty months: ezt az értéket sem a kérés, sem a dokumentumok "
                     "nem tartalmazzák, feltételezett érték.",
                     "Mekkora a fuvardíj? Feltételezett válasz: 12\u00a0000"):
            self.assertIn(text, document, text)
        for text in ("annual_quantity", "could not be found", "fraction", ">date<", "12000.0",
                     "tesztelt", "None"):
            self.assertNotIn(text, document, text)

    def test_the_engine_note_on_an_unverified_parameter_is_the_one_recognised(self):
        self.assertTrue(tr._UNVERIFIED.match(office_agent.UNVERIFIED_NOTE % "kuszob"))

    def test_the_panel_gets_the_worded_texts_of_the_docx(self):
        result = stopped_result()
        result["parameters"].append({"name": "kedvezmeny", "value": 0.035, "unit": "fraction",
                                     "source": "document"})
        report = tr.describe(result)
        self.assertEqual(report["stop_line"], "A feladat elérte az időkorlátot.")
        self.assertEqual(report["not_computed_lines"],
                         ["Heti összesítés: kihagyva", "további 1 munkalépés"])
        self.assertEqual([table["origin_text"] for table in report["tables"]],
                         ["A(z) OEE by dimension módszerrel számolva; 2 sor.",
                          "A feladathoz összeállított számítás; 1 sor."])
        self.assertEqual(report["methods"][0]["note"],
                         "OEE by dimension: a számok e módszer szerint készültek")
        self.assertEqual([(row["label"], row["shown"], row["unit_label"])
                          for row in report["parameters"]],
                         [("Target", "0,85", ""), ("Kedvezmeny", "3,5%", "")])

    def test_a_partial_result_says_what_is_missing_and_marks_working_tables(self):
        """K1: data_missing with tables: what was computed is shown, the gaps are the open
        questions; a working step shown in place of the outputs says so; without tables
        the stop says that nothing could be computed."""
        result = stopped_result()
        result["error"] = {"code": "data_missing", "message": "lacks: mennyiseg"}
        result["tables"][1]["working"] = True
        result["questions"] = [{"name": "mennyiseg", "question": "Mennyiség", "status": "assumed",
                                "kind": "missing_input", "default": None}]
        report = tr.describe(result)
        self.assertEqual(report["stop_line"], tr.phrase("stop_data_missing_partial", "hu"))
        self.assertEqual(report["tables"][1]["origin_text"],
                         "A feladat egy munkalépése: a kért táblák nem készültek el, ez az, ami "
                         "kiszámolódott; 1 sor.")
        self.assertEqual(tr._origin_kind(report["tables"][1], "hu"), "a feladat munkalépése")
        self.assertEqual(tr.question_line(report["open_questions"][0], "hu"),
                         "Mennyiség Nincs forrás, nyitva maradt.")
        result.update(status="failed", tables=[])
        report = tr.describe(result)
        self.assertEqual(report["stop_line"], tr.phrase("stop_data_missing", "hu"))

    def test_a_too_wide_table_keeps_its_last_column(self):
        columns = ["Oszlop %d" % i for i in range(17)]
        rows = [[i * 10 + c for c in range(17)] for i in range(3)]
        table = {"columns": columns, "rows": rows, "brief": None}
        kept, landscape = tr.word_columns(table)
        self.assertTrue(landscape)
        self.assertEqual(len(kept), tr.LANDSCAPE_MAX_COLUMNS)
        self.assertEqual((kept[0], kept[-1]), (0, 16))
        rows = [row[:5] + ["HUF"] + row[6:] for row in rows]
        kept, _ = tr.word_columns({"columns": columns, "rows": rows, "brief": None})
        self.assertNotIn(5, kept)
        self.assertEqual(kept, [c for c in range(17) if c != 5])

    def test_the_engine_s_internal_notes_and_placeholders_read_in_the_report_language(self):
        # 42/7 (AE6, UC14 .59): "kov_13_kovetelmeny: the source list ends before KOV-13…",
        # the judged-deviation note and the "no commitment" cell of the matrix
        result = fake_result(tables=[{"name": "Mátrix", "origin": "plan", "step": "m",
                                      "columns": ["Követelmény", "Vállalás"],
                                      "keys": ["kov", "vallalas"], "sourced": [True, False],
                                      "formats": None,
                                      "rows": [["KOV-08", "no commitment"],
                                               ["KOV-09", "Missing"], ["KOV-10", "igen"]]}])
        result["plan"]["assumptions"] += [
            office_agent.JUDGED_NOTE % "kov_04_vallalas",
            office_agent.BEYOND_NOTE % ("kov_13_kovetelmeny", "KOV-13"),
            office_agent.JUDGED_NOTE % "kov_05_vallalas"]
        report = tr.describe(result)
        notes = report["assumptions"]
        self.assertEqual(notes.count(tr.phrase("judged_deviation", "hu")), 1)
        self.assertIn("A forráslistában nincs KOV-13 tétel; a lista úgy szerepel, ahogy a "
                      "kijelölt fájlok tartalmazzák.", notes)
        self.assertFalse([note for note in notes if "kov_" in note or "source list" in note])
        self.assertEqual([row[1] for row in report["tables"][0]["rows"]],
                         ["nincs vállalás", "Hiányzik", "igen"])
        # the result keeps the engine's word (compliance_guard, offer_lookup)
        self.assertEqual(result["tables"][0]["rows"][0][1], "no commitment")
        result["lang"] = "English"
        report = tr.describe(result)
        self.assertEqual(report["tables"][0]["rows"][0][1], "no commitment")

    def test_the_labels_the_planner_wrote_itself_are_spelling_checked(self):
        # 42/7 (AE8, UC04 .59 "Összoglaló" 5/5: a Hungarian table name the editor had
        # nothing to translate; UC20 "Elérés" for the request's "Eltérés")
        result = fake_result(
            request="Készíts eltérés listát: az Eltérés oszlop mutassa a különbséget, "
                    "a teljesítésnek dátuma is legyen benne.",
            tables=[{"name": "Összoglaló", "origin": "plan", "step": "m",
                     "columns": ["Tétel", "Elérés", "Elérési út", "Teljesítések"],
                     "keys": ["tetel", "eleres", "ut", "telj"],
                     "sourced": [True, False, False, False],
                     "formats": None, "rows": [["A", 1, "x", 2]]}])
        result["controls"] = []
        model = agent_test.ScriptedModel(editor(
            sections=[{"heading": "", "text": "", "tables": ["t1"]}]))
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "fix", "ADAPTER_SMOOTH": "off"}), \
                patch.object(tr.spelling, "_rag_spell", lambda code, words, **kw: (
                    ({}, {}) if kw.get("hyphen") else {})):
            report = tr.describe(result, model)
        table = report["tables"][0]
        self.assertEqual(table["name"], "Összefoglaló")
        # "Elérési" has its own word in no source: one letter off is no reason; an ending
        # one letter off ("teljesítésnek") is none either
        self.assertEqual(table["columns"], ["Tétel", "Eltérés", "Elérési út", "Teljesítések"])


class AgentReportTest(unittest.TestCase):
    """The report of a real office agent result: the recipe's tables, every row."""

    def test_the_report_of_a_recipe_run_has_its_tables_whole(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("shifts", ["Day", "Line", "Planned min", "Stop min", "Good", "Scrap",
                              "Seconds per piece"],
                   [["2025-03-03", "L1", 480, 48, 900, 100, 20],
                    ["2025-03-04", "L2", 480, 0, 1200, 0, 20]], source={"file": "shifts.xlsx"})
        model = agent_test.ScriptedModel(agent_test.oee_binding(), agent_test.oee_binding(),
                                         agent_test.plan())
        result = office_agent.run("OEE soronként.", store, "WORK PACK: shifts.xlsx", (),
                                  model=model, lang="Hungarian", rules=False,
                                  methods=agent_test.shipped("oee"))
        self.assertEqual(result["status"], office_agent.DONE)
        writer = agent_test.ScriptedModel(editor(
            summary="Az L2 sor 1200 jó darabot adott, az L1 48 perc állással.",
            sections=[{"heading": "Sorok", "text": "", "tables": ["t1"]}]))
        report = tr.describe(result, writer, store=store)
        self.assertEqual(report["number_check"]["removed"], [])
        self.assertEqual([table["rows"] for table in report["tables"]],
                         [table["rows"] for table in result["tables"]])
        self.assertEqual(report["tables"][0]["formats"][
            result["tables"][0]["keys"].index("oee")], "percent:1")
        headers = table_headers(docx_xml(tr.render_docx(report)))
        self.assertEqual(headers[0][0], "Gép")
        self.assertGreaterEqual(len(headers), 2)
        self.assertTrue(tr.render_xlsx(report).startswith(b"PK"))


    def test_engine_columns_and_aliases_read_as_the_headers_of_the_file(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("szerzodes", ["Szállító", "Érvényes ig", "Összeg"],
                   [["Alfa", "2027-01-31", 10], ["Béta", "2025-01-31", 20]],
                   source={"file": "szerzodes.xlsx"})
        result = fake_result(lang="Hungarian", tables=[{
            "name": "Lejárt szerződések", "columns": ["_row", "szallito", "ervenyes_ig"],
            "keys": ["_row", "szallito", "ervenyes_ig"], "origin": "plan",
            "rows": [[3, "Béta", "2025-01-31"]], "formats": ["auto", "auto", "auto"]}])
        report = tr.describe(result, None, store=store)
        self.assertEqual(report["tables"][0]["columns"],
                         ["Forrássor", "Szállító", "Érvényes ig"])
        self.assertEqual(tr.describe(result, None, store=None)["tables"][0]["columns"][0],
                         "Forrássor")

    def test_an_alias_naming_no_source_column_gets_the_accents_of_the_sources(self):
        """Q8 (T05, UC03): "Tanusitvany azonosito", "ervenyes_ig" stayed without accents: the
        alias names no source column exactly (the file says "Érvényes eddig", the
        certificate number comes from a PDF). A word the sources spell more ways, or the
        English report, stays as it is."""
        store = TableStore()
        self.addCleanup(store.close)
        store.load("kepzes", ["Dolgozó", "Érvényes eddig", "Kor"], [["Kovács Bence", "2026-11-20", 40]],
                   source={"file": "kepzesi_nyilvantartas.xlsx"})
        texts = [("beszallitoi_minositesek.pdf",
                  "Tanúsítvány azonosító: TAN-FM-19044. Beszállító: Fémker Kft. A kör zárva.")]
        result = fake_result(lang="Hungarian", request="Kik lejárt képzéssel? Létszám is.",
                             tables=[{
                                 "name": "Lejárt", "origin": "plan",
                                 "columns": ["tanusitvany_azonosito", "ervenyes_ig", "beszallito",
                                             "letszam", "kor", "Megjegyzes"],
                                 "keys": ["tanusitvany_azonosito", "ervenyes_ig", "beszallito",
                                          "letszam", "kor", "megjegyzes"],
                                 "rows": [["TAN-FM-19044", "2026-11-20", "Fémker", 3, 40, ""]],
                                 "formats": ["auto"] * 6}])
        report = tr.describe(result, None, store=store, texts=texts)
        self.assertEqual(report["tables"][0]["columns"],
                         ["Tanúsítvány azonosító", "Érvényes ig", "Beszállító", "Létszám", "Kor",
                          "Megjegyzes"])
        english = dict(result, lang="English")
        self.assertEqual(tr.describe(english, None, store=store, texts=texts)["tables"][0]
                         ["columns"][0], "Tanusitvany azonosito")

    def test_a_failed_tasks_parameter_label_gets_its_accents_from_the_documents(self):
        """UC04 (.51): a failed task's report (no editor) showed the parameter
        'elteresi_szintek' as "Elteresi szintek"; the documents write "Eltérési szintek"."""
        texts = [("targyalasi_szabalyzat.md", "## Eltérési szintek\nPiros, sárga, zöld.")]
        result = fake_result(lang="Hungarian", request="Készíts eltérésmátrixot.",
                             parameters=[{"name": "elteresi_szintek", "value": None,
                                          "value_text": "piros/sárga/zöld", "unit": "",
                                          "source": "document"}])
        report = tr.describe(result, None, texts=texts)
        self.assertEqual(report["parameters"][0]["label"], "Eltérési szintek")
        self.assertEqual(tr.describe(result, None)["parameters"][0]["label"],
                         "Elteresi szintek")


class DeckOutlineTest(unittest.TestCase):
    def setUp(self):
        # no rag_service here: the dictionary cannot tell (a test that needs it patches it again)
        patcher = patch.object(tr.spelling, "rejected", lambda words, lang: None)
        patcher.start()
        self.addCleanup(patcher.stop)
    """E32b B3: the deck follows the slides the request or an outline file lists. The
    model is scripted: these tests say nothing about a real model's content."""

    REQUEST = ("Készíts prezentációt a Q4 értékesítésről: 1. dia: Q4 2026 értékesítési "
               "áttekintés, 2. dia: Összefoglaló, 3. dia: Régiók havi táblája, 4. dia: Források.")
    COMPANY = {("legal", "name"): "Északi Fény Kft."}

    def report(self):
        return tr.describe(fake_result(), agent_test.ScriptedModel(editor()))

    @staticmethod
    def fill(*slides, **extra):
        data = {"title": "", "company": None, "slides": [
            dict({"n": index, "title": "", "bullets": [], "table": None}, **slide)
            for index, slide in enumerate(slides, 1)]}
        data.update(extra)
        return json.dumps(data, ensure_ascii=False)

    def plan(self, query, *replies, texts=(), company=None, sample=None):
        model = agent_test.ScriptedModel(*replies)
        report = self.report()
        deck = deck_outline.plan(report, fake_result(), query, list(texts), model,
                                 company=company, sample=sample)
        return report, deck, model

    def test_the_request_lists_the_slides_in_every_language(self):
        titles = lambda text: [s["title"] for s in deck_outline.from_request(text)]  # noqa: E731
        self.assertEqual(titles(self.REQUEST), ["Q4 2026 értékesítési áttekintés",
                                                "Összefoglaló", "Régiók havi táblája",
                                                "Források"])
        self.assertEqual(titles("Create a deck. Slide 1: Q4 2026 sales overview; "
                                "Slide 2: Regions; Slide 3: Sources"),
                         ["Q4 2026 sales overview", "Regions", "Sources"])
        self.assertEqual(titles("Erstelle eine Präsentation: Folie 1: Q4 Übersicht, "
                                "Folie 2: Regionen"), ["Q4 Übersicht", "Regionen"])
        self.assertEqual(titles("Lav en præsentation.\n1. dias: Overblik\n2. dias: Regioner"),
                         ["Overblik", "Regioner"])
        listed = deck_outline.from_request(
            "Készíts diákat a Q4-ről:\n1. Q4 2026 áttekintés\n2. Régiók: a havi tábla\n3. Források")
        self.assertEqual([s["title"] for s in listed],
                         ["Q4 2026 áttekintés", "Régiók", "Források"])
        self.assertEqual(listed[1]["hint"], "a havi tábla")
        self.assertTrue(listed[0]["cover"] and not listed[1]["cover"])

    def test_a_list_without_a_word_about_slides_and_a_single_slide_are_not_an_outline(self):
        self.assertIsNone(deck_outline.from_request(
            "Számold ki a Q4 értékesítést.\n1. régiónként\n2. havonta"))
        self.assertIsNone(deck_outline.from_request("Készíts prezentációt. 1. dia: Q4 áttekintés"))
        self.assertIsNone(deck_outline.from_request("Készíts prezentációt a Q4 értékesítésről."))

    def test_the_deck_follows_the_request_and_fills_the_slides_from_the_report(self):
        report, deck, model = self.plan(
            self.REQUEST,
            self.fill({}, {"bullets": ["Az L1 sor OEE-je 84,6%.", "Árbevétel 99 999 Ft"]},
                      {"table": "t1"}, {"bullets": ["oee.xlsx"]}),
            company=self.COMPANY)
        self.assertEqual(len(model.calls), 1)
        self.assertIn("1. Q4 2026 értékesítési áttekintés [cover]", model.calls[0]["user"])
        report["deck"] = deck
        slides = tr.deck_slides(report)
        self.assertEqual([s["title"] for s in slides],
                         ["Q4 2026 értékesítési áttekintés", "Összefoglaló",
                          "Régiók havi táblája", "Források"])
        self.assertTrue(slides[0]["cover"])
        self.assertEqual(slides[0]["body"], ["Északi Fény Kft."])
        self.assertEqual(slides[1]["bullets"], ["Az L1 sor OEE-je 84,6%.",
                                                "Árbevétel [KITÖLTENDŐ] Ft"])
        self.assertEqual(slides[2]["table"]["rows"][0][0], "over limit")
        self.assertEqual(slides[3]["bullets"], ["oee.xlsx"])

    def test_the_prices_of_a_product_sheet_reach_the_slides_and_the_prose(self):
        # W9 (P1): list and volume price, written with spaced thousands, were removed
        sheet = ("FL-Konzol termékadatlap\nListaár: 4 850 Ft/db (nettó)\n"
                 "Mennyiségi ár (100 db felett): 4\u00a0450 Ft/db\n")
        texts = [("/d/termek/FL-Konzol_termekadatlap.docx", sheet)]
        prices = {"bullets": ["Listaár: 4 850 Ft/db (nettó)", "Mennyiségi ár: 4 450 Ft/db"]}
        _, deck, _ = self.plan(self.REQUEST, self.fill({}, prices, {}, {}), texts=texts)
        self.assertEqual(deck["slides"][1]["bullets"], prices["bullets"])
        writer = agent_test.ScriptedModel(json.dumps({
            "title": "FL-Konzol", "summary": "A listaár 4 850 Ft/db, nettó.",
            "sections": [{"heading": "Árak", "text": "- Mennyiségi ár: 4 450 Ft/db"}]},
            ensure_ascii=False))
        report = tr.describe_prose(fake_result(), writer, lang="hu", texts=texts)
        self.assertEqual(len(writer.calls), 1)
        self.assertEqual(report["summary"], "A listaár 4 850 Ft/db, nettó.")
        self.assertEqual(report["sections"][0]["text"], "- Mennyiségi ár: 4 450 Ft/db")
        self.assertEqual(report["number_check"]["removed"], [])

    def test_a_figure_in_millions_is_grounded_when_the_request_says_millions(self):
        # E32b measurement: a sheet in million HUF, "2 117 millió Ft" read as 2.1 billion
        bullets = {"bullets": ["Az L1 sor OEE-je 84,6 millió Ft.", "Árbevétel 99 999 millió Ft"]}
        stated = self.REQUEST + " Az összegek millió Ft-ban értendők."
        _, deck, _ = self.plan(stated, self.fill({}, bullets, {}, {}))
        self.assertEqual(deck["slides"][1]["bullets"], ["Az L1 sor OEE-je 84,6 millió Ft.",
                                                        "Árbevétel [KITÖLTENDŐ] millió Ft"])
        _, deck, _ = self.plan(self.REQUEST, self.fill({}, bullets, {}, {}))
        self.assertEqual(deck["slides"][1]["bullets"], ["Az L1 sor OEE-je [KITÖLTENDŐ] millió Ft.",
                                                        "Árbevétel [KITÖLTENDŐ] millió Ft"])

    def test_a_slide_with_bullets_and_a_table_is_one_slide_and_an_empty_one_is_a_placeholder(self):
        report, deck, _ = self.plan(
            self.REQUEST,
            self.fill({}, {"bullets": ["Két gép."], "table": "t1"}, {"table": "t9"}))
        report["deck"] = deck
        slides = tr.deck_slides(report)
        self.assertEqual([s["title"] for s in slides],
                         ["Q4 2026 értékesítési áttekintés", "Összefoglaló",
                          "Régiók havi táblája", "Források"])
        self.assertEqual(slides[1]["bullets"], ["Két gép."])
        self.assertEqual(slides[1]["table"]["rows"][0][0], "over limit")
        self.assertEqual(slides[2]["bullets"], ["[KITÖLTENDŐ]"])
        self.assertEqual(slides[3]["bullets"], ["[KITÖLTENDŐ]"])

    def test_a_long_outline_table_is_whole_and_continues_over_slides_with_the_header(self):
        report, deck, _ = self.plan(
            self.REQUEST, self.fill({}, {"bullets": ["Két gép."], "table": "t1"}, {}, {}))
        report["deck"] = deck
        report["tables"][0]["rows"] = [
            ["m%02d" % i, "P1", "L1", "A", 0.9, 0.9, 0.9, 0.5, i, 480, 0] for i in range(25)]
        slides = tr.deck_slides(report)
        table = next(s for s in slides if s.get("table"))
        self.assertEqual(len(table["table"]["rows"]), 25)
        self.assertNotIn("sor (25 sorból)", table["note"])
        pages = pptx_master.split_slides(slides)
        titled = [s for s in pages if s["title"].startswith("Összefoglaló")]
        self.assertGreater(len(titled), 1)
        self.assertEqual(titled[0]["title"], "Összefoglaló (1/%d)" % len(titled))
        self.assertEqual(titled[-1]["title"], "Összefoglaló (%d/%d)" % (len(titled), len(titled)))
        self.assertEqual(titled[0]["bullets"], ["Két gép."])
        self.assertEqual(sum(len(s["table"]["rows"]) for s in titled if s.get("table")), 25)
        self.assertTrue(all(s["table"]["header"] == table["table"]["header"]
                            for s in titled if s.get("table")))
        # the rest of the deck is the outline's: the cover, the other slides and the sources
        self.assertEqual(len(pages) - len(titled), len(slides) - 1)

    def test_the_company_comes_from_the_profile_else_the_request_never_from_nowhere(self):
        named = "Készíts prezentációt az Északi Fény Kft.-nek. 1. dia: Áttekintés, 2. dia: Régiók"
        reply = self.fill({}, {"bullets": ["x"]}, company="Északi Fény Kft.")
        _, deck, _ = self.plan(named, reply)
        self.assertEqual(deck["company"], "Északi Fény Kft.")
        _, deck, _ = self.plan(self.REQUEST, self.fill({}, {"bullets": ["x"]},
                                                       company="Kitalált Zrt."))
        self.assertEqual(deck["company"], "")

    def test_an_english_request_and_an_unusable_reply(self):
        english = "Make slides. Slide 1: Q4 2026 sales overview, Slide 2: Regions"
        _, deck, model = self.plan(english, "not json", "still not json")
        self.assertIsNone(deck)
        self.assertEqual(len(model.calls), 2)
        report, deck, _ = self.plan(english, self.fill({}, {"bullets": ["Two machines."]}))
        report["deck"] = deck
        self.assertEqual([s["title"] for s in tr.deck_slides(report)],
                         ["Q4 2026 sales overview", "Regions"])

    def test_without_an_outline_and_with_the_design_off_the_deck_is_the_reports_own(self):
        with patch.object(deck_outline, "SETTINGS", {"design": False}):
            report, deck, model = self.plan("Készíts prezentációt a Q4 értékesítésről.")
        self.assertIsNone(deck)
        self.assertEqual(model.calls, [])
        self.assertEqual([s["title"] for s in tr.deck_slides(report)],
                         ["OEE 2025", "Összefoglaló", "Gépek", "OEE by machine",
                          "Eredménytáblák", "Források"])
        _, deck, model = self.plan("OEE gépenként 2025-ben.")                  # not a deck task
        self.assertIsNone(deck)
        self.assertEqual(model.calls, [])

    @staticmethod
    def design(*slides, **extra):
        data = {"title": "OEE 2025", "company": None, "slides": list(slides)}
        data.update(extra)
        return json.dumps(data, ensure_ascii=False)

    DESIGNED = (
        {"kind": "cover", "title": "Az L1 sor hozza a célt"},
        {"kind": "kpi", "title": "Az L1 sor OEE-je 84,6%",
         "kpis": [{"value": "84,6%", "label": "OEE, L1"}, {"value": "70,6%", "label": "OEE, L2"}],
         "notes": "A cél 85%. A műszak 480 perc, ez feltételezés."},
        {"kind": "chart", "title": "Az over limit gép a jobb",
         "chart": {"table": "t1", "label": "Machine", "values": ["OEE"], "type": "bar"},
         "bullets": ["A különbség jelentős."]},
        {"kind": "comparison", "title": "Két gép, két kép",
         "columns": [{"heading": "L1", "bullets": ["stabil"]},
                     {"heading": "L2", "bullets": ["lassabb"]}]},
        {"kind": "closing", "title": "Következő lépés: az L2 sor", "bullets": ["Mérjük újra."]})
    # AL11: figures no table, source or request holds
    INVENTED = DESIGNED[:1] + (
        dict(DESIGNED[1], kpis=DESIGNED[1]["kpis"] + [{"value": "99 999 db", "label": "Jó"}]),
        dict(DESIGNED[2], bullets=["A különbség 14 pont."])) + DESIGNED[3:]

    def test_without_an_outline_the_model_designs_the_deck_as_a_presentation(self):
        # AL11: a figure no source holds is asked again once, then its point left out
        report, deck, model = self.plan("Készíts prezentációt a Q4 értékesítésről.",
                                        self.design(*self.INVENTED), self.design(*self.INVENTED))
        self.assertEqual(len(model.calls), 2)
        self.assertIn("You design a presentation", model.calls[0]["system"])
        self.assertNotIn("[KITÖLTENDŐ]", model.calls[0]["system"])
        self.assertIn("numeric columns: Availability", model.calls[0]["user"])
        self.assertIn("A műszak 480 perc.", model.calls[0]["user"])
        self.assertIn("slide 3: \"A különbség [KITÖLTENDŐ] pont.\" needs a figure",
                      model.calls[1]["user"])
        self.assertEqual((deck["version"], deck["source"]), (2, "design"))
        self.assertEqual([s["kind"] for s in deck["slides"]],
                         ["cover", "kpi", "chart", "comparison", "closing"])
        self.assertEqual(deck["slides"][1]["kpis"], [{"value": "84,6%", "label": "OEE, L1"},
                                                     {"value": "70,6%", "label": "OEE, L2"}])
        self.assertEqual(deck["slides"][2]["bullets"], [])
        self.assertNotIn("[KITÖLTENDŐ]", json.dumps(deck, ensure_ascii=False))
        report["deck"] = deck
        slides = tr.deck_slides(report)
        self.assertEqual([s["title"] for s in slides],
                         ["Az L1 sor hozza a célt", "Az L1 sor OEE-je 84,6%",
                          "Az over limit gép a jobb", "Két gép, két kép",
                          "Következő lépés: az L2 sor", "Források"])
        self.assertTrue(slides[0]["cover"] and slides[-1]["final"])
        self.assertEqual(slides[1]["bullets"], [])
        self.assertEqual(slides[1]["kpis"], deck["slides"][1]["kpis"])
        self.assertEqual(slides[1]["notes"], "A cél 85%. A műszak 480 perc, ez feltételezés. "
                         "A diáról 1 pont kimaradt: a számuk egyik táblában és forrásban "
                         "sincs meg.")
        chart = slides[2]["chart"]
        self.assertEqual(chart["categories"], ["over limit", "within limit"])
        self.assertEqual(chart["series"][0]["values"], [0.84645, 0.7056])
        self.assertEqual([p["display"] for p in chart["points"]], ["84,6%", "70,6%"])
        self.assertEqual([c["heading"] for c in slides[3]["columns"]], ["L1", "L2"])
        data = tr.render_pptx(report, now=0)
        ooxml_guard.check(data, "pptx", name="deck.pptx")
        shown, _ = PptxReportTest.slides(data)
        self.assertEqual(len(shown), 6)
        self.assertIn("70,6%", package_parts(data)["ppt/charts/chart1.xml"].decode("utf-8"))
        parts = zipfile.ZipFile(io.BytesIO(data))
        kpi = parts.read("ppt/slides/slide2.xml").decode("utf-8")
        self.assertEqual(kpi.count('name="KPI '), 4)        # two cards and their accents
        self.assertIn("84,6%", kpi)
        self.assertIn("slideLayout4.xml", parts.read("ppt/slides/_rels/slide4.xml.rels")
                      .decode())                            # the two-content layout
        self.assertIn("stabil", parts.read("ppt/slides/slide4.xml").decode("utf-8"))

    def test_a_word_nobody_wrote_is_replaced_by_the_reports_own_sentence(self):
        # AJ13: "thassalasság", "vártpontelt" in a Hungarian deck
        invented = {"thassalasság", "vártpontelt"}
        asked = []

        def rejected(words, lang):
            asked.append((list(words), lang))
            return {word for word in words if word in invented}

        slides = (
            {"kind": "cover", "title": "Az L1 sor hozza a célt"},
            {"kind": "bullets", "title": "Gépek",
             "bullets": ["A tábla 2 gépet vártpontelt mutat.", "stabil működés",
                         "Teljesen thassalasság vártpontelt."],
             "notes": "A cél 85%."},
            {"kind": "closing", "title": "Következő lépés", "bullets": ["Mérjük újra."]})
        with patch.object(tr.spelling, "rejected", rejected):
            _, deck, _ = self.plan("Készíts prezentációt a Q4 értékesítésről.",
                                   self.design(*slides))
        shown = deck["slides"][1]
        self.assertEqual(shown["bullets"], ["A tábla 2 gépet mutat.", "stabil működés"])
        self.assertEqual(shown["title"], "Gépek")
        self.assertEqual(shown["notes"], "A cél 85%.")
        self.assertTrue(all(lang == "Hungarian" for _, lang in asked))
        self.assertNotIn("a", [word for words, _ in asked for word in words])
        text = json.dumps(deck, ensure_ascii=False)
        self.assertNotIn("thassalasság", text)
        self.assertNotIn("vártpontelt", text)

    def test_the_asked_number_of_slides_is_read_from_the_request(self):
        count = deck_outline.asked_count
        self.assertEqual(count("Készíts egy 4 diás prezentációt a visszárukról."), 4)
        self.assertEqual(count("Négy diából álló prezentáció kell."), 4)
        self.assertEqual(count("Make a 4-slide deck."), 4)
        self.assertEqual(count("Make a presentation of five slides."), 5)
        self.assertEqual(count("Erstelle eine Präsentation mit 6 Folien."), 6)
        self.assertEqual(count("Lav en præsentation på 3 slides."), 3)
        self.assertIsNone(count("1. dia: Áttekintés, 2. dia: Régiók"))     # an outline
        self.assertIsNone(count("Készíts prezentációt, az összefoglaló egy dián legyen."))
        self.assertIsNone(count("Készíts prezentációt a Q4 értékesítésről."))
        self.assertIsNone(count("4 diás vagy 6 diás prezentáció"))         # two counts

    def test_a_deck_of_an_asked_number_of_slides_has_that_many_and_no_extra(self):
        """AL11 (O3 .69): a "4 diás" deck came out of 5 slides (the sources slide), the
        cover showed the status line."""
        five = self.design(*self.DESIGNED, subtitle="OEE 2025, két gép")
        query = "Készíts egy 4 diás prezentációt a Q4 értékesítésről."
        report, deck, model = self.plan(query, five, five)
        self.assertEqual(len(model.calls), 2)
        self.assertIn("Exactly 4 slides, the cover and the closing included",
                      model.calls[0]["system"])
        self.assertIn("the request asks for exactly 4 slides", model.calls[1]["user"])
        self.assertEqual(deck["count"], 4)
        self.assertEqual([s["kind"] for s in deck["slides"]],      # the closing is kept
                         ["cover", "kpi", "chart", "closing"])
        report["deck"] = deck
        report["status"] = "partial"
        slides = tr.deck_slides(report)
        self.assertEqual(len(slides), 4)
        self.assertEqual(slides[0]["body"], ["OEE 2025, két gép"])
        self.assertEqual(slides[0]["notes"], report["status_line"])
        self.assertIn("Források:\noee.xlsx, Data: 40 sor", slides[-1]["notes"])
        shown, _ = PptxReportTest.slides(tr.render_pptx(report, now=0))
        self.assertEqual(len(shown), 4)
        self.assertNotIn(report["status_line"], shown[0])
        # the report's own deck (no usable design) keeps the count as well
        report, deck, _ = self.plan(query, "nem JSON", "nem JSON")
        self.assertIsNone(deck)
        self.assertEqual(report["deck_count"], 4)
        slides = tr.deck_slides(report)
        self.assertEqual(len(slides), 4)
        self.assertFalse(any(slide.get("final") for slide in slides))

    def test_a_dictionary_that_cannot_tell_leaves_the_text_and_cuts_stay_on_word_boundaries(self):
        with patch.object(tr.spelling, "rejected", lambda words, lang: None):
            _, deck, _ = self.plan("Készíts prezentációt a Q4 értékesítésről.",
                                   self.design(*self.DESIGNED))
        self.assertEqual(deck["slides"][3]["columns"][1]["bullets"], ["lassabb"])
        self.assertEqual(deck_outline._clip("alma körte szilva", 12), "alma körte")
        self.assertEqual(deck_outline._clip("alma körte", 10), "alma körte")
        self.assertEqual(deck_outline._clip("almakörteszilva", 6), "almakö")

    def test_three_columns_of_a_designed_slide_are_kept_and_drawn(self):
        three = list(self.DESIGNED)
        three[3] = {"kind": "columns", "title": "Három gép", "columns": [
            {"heading": "L1", "bullets": ["**Stabil** kevés állás"]},
            {"heading": "L2", "bullets": ["lassabb"]}, {"heading": "L3", "bullets": ["új"]},
            {"heading": "L4", "bullets": ["sok"]}]}
        report, deck, _ = self.plan("Készíts prezentációt.", self.design(*three))
        self.assertEqual(deck["slides"][3]["kind"], "columns")
        self.assertEqual([c["heading"] for c in deck["slides"][3]["columns"]],
                         ["L1", "L2", "L3"])
        self.assertEqual(deck["slides"][3]["columns"][0]["bullets"], ["Stabil: kevés állás"])
        report["deck"] = deck
        xml = zipfile.ZipFile(io.BytesIO(tr.render_pptx(report, now=0))).read(
            "ppt/slides/slide4.xml").decode("utf-8")
        self.assertEqual(xml.count('name="Divider '), 2)
        self.assertIn("<a:t>Stabil</a:t>", xml)

    def test_a_deck_without_a_chart_gets_one_only_from_a_table_it_can_draw_and_does_not_show(self):
        def table(id, columns, rows, formats, name="Bevétel régiónként"):
            return {"id": id, "name": name, "columns": columns, "rows": rows,
                    "formats": formats}
        regions = table("t1", ["Régió", "Ügyfelek", "Bevétel"],
                        [["Nyugat", 12, 300.0], ["Kelet", 9, 250.0], ["Észak", 7, 217.0]],
                        ["text", "auto", "auto"])
        self.assertEqual(deck_outline._auto_chart(regions, None),
                         {"table": "t1", "label": "Régió", "values": ["Bevétel"],
                          "type": "bar"})                     # the column the name names
        total = dict(regions, rows=regions["rows"] + [["Összesen", 28, 767.0]])
        years = table("t2", ["Év", "Bevétel"], [[2024, 700.0], [2025, 767.0]],
                      ["auto", "auto"], name="Bevétel évente")
        self.assertIsNone(deck_outline._auto_chart(total, None))
        self.assertIsNone(deck_outline._auto_chart(dict(regions, rows=regions["rows"][:1]),
                                                   None))
        self.assertEqual(deck_outline._auto_chart(years, None)["type"], "line")
        slides = [{"kind": "cover", "title": "Q4"}, {"kind": "bullets", "title": "Lényeg"},
                  {"kind": "table", "title": "Régiók", "table": "t1"},
                  {"kind": "closing", "title": "Tovább"}]
        report = {"tables": [regions, years], "codes": None}
        found = [dict(slide) for slide in slides]
        deck_outline._add_chart(report, found)
        self.assertEqual([s["kind"] for s in found],
                         ["cover", "bullets", "chart", "table", "closing"])
        self.assertEqual(found[2]["chart"]["table"], "t2")   # t1 is shown as a table
        self.assertEqual(found[2]["title"], "Bevétel évente")
        found = [dict(slide) for slide in slides]
        deck_outline._add_chart({"tables": [regions, total], "codes": None}, found)
        self.assertEqual(len(found), 4)                      # nothing left to draw
        drawn = [slides[0], dict(slides[1], chart={"table": "t2"}), slides[3]]
        deck_outline._add_chart(report, drawn)
        self.assertEqual(len(drawn), 3)                      # the model drew one

    def test_a_chart_or_table_the_design_names_wrongly_is_asked_again_then_left_out(self):
        wrong = list(self.DESIGNED)
        wrong[2] = dict(wrong[2], chart={"table": "t1", "label": "Machine", "values": ["Plant"]})
        wrong[3] = dict(wrong[3], table="t9")
        _, deck, model = self.plan("Készíts prezentációt.", self.design(*wrong),
                                   self.design(*wrong))
        self.assertEqual(len(model.calls), 2)
        self.assertIn("slide 3: chart values of t1 must be its numeric columns",
                      model.calls[1]["user"])
        self.assertIn("slide 4: table 't9'", model.calls[1]["user"])
        # the chart slide without its chart and with one bullet is no slide; its notes stay;
        # the deck without a chart gets one the code draws from a table it does not show
        self.assertEqual([s["kind"] for s in deck["slides"]],
                         ["cover", "kpi", "chart", "comparison", "closing"])
        self.assertEqual(deck["slides"][2]["title"], "OEE by machine")
        self.assertEqual(deck["slides"][2]["chart"], {"table": "t1", "label": "Machine",
                                                      "values": ["OEE"], "type": "bar"})
        self.assertNotIn("table", deck["slides"][3])
        wrong[2] = dict(wrong[2], bullets=["Két gép.", "Egy sor."], notes="Lásd a táblát.")
        _, deck, _ = self.plan("Készíts prezentációt.", self.design(*wrong), self.design(*wrong))
        self.assertEqual([s["kind"] for s in deck["slides"]],
                         ["cover", "kpi", "chart", "bullets", "comparison", "closing"])
        wrong[2] = dict(wrong[2], bullets=["Két gép."])
        _, deck, _ = self.plan("Készíts prezentációt.", self.design(*wrong), self.design(*wrong))
        self.assertTrue(deck["slides"][1]["notes"].endswith("Lásd a táblát."))
        twice = list(self.DESIGNED)
        twice[3] = dict(twice[3], table="t1")
        small = dict(twice[1], kind="chart", chart={"table": "t2", "label": "Line",
                                                    "values": ["Count"]})
        _, deck, model = self.plan("Készíts prezentációt.",
                                   self.design(twice[0], small, *twice[2:]))
        self.assertEqual(len(model.calls), 2)          # both unusable: asked again, then as is
        self.assertIn("table t2 has 1 rows", model.calls[1]["user"])

    def test_a_table_may_be_a_table_and_a_chart_of_other_columns_but_not_twice_the_same(self):
        """.161 deck run: a chart of the monthly columns, the table itself and a chart of
        its deviation column were refused as "t1 shown twice"; the table slide came out
        empty under its title."""
        shown = list(self.DESIGNED)
        shown.insert(3, {"kind": "table", "title": "A két gép számai",
                         "bullets": ["Minden mutató."], "table": "t1"})
        _, deck, model = self.plan("Készíts prezentációt.", self.design(*shown))
        self.assertEqual(len(model.calls), 1)
        self.assertEqual([s["kind"] for s in deck["slides"]],
                         ["cover", "kpi", "chart", "table", "comparison", "closing"])
        self.assertEqual(deck["slides"][3]["table"], "t1")
        again = shown + [dict(shown[2], title="Megint az OEE")]
        _, _, model = self.plan("Készíts prezentációt.", self.design(*again),
                                self.design(*shown))
        self.assertEqual(len(model.calls), 2)
        self.assertIn("slide 7: the same columns of table t1 are drawn twice",
                      model.calls[1]["user"])

    def test_the_design_setting_falls_back_to_on(self):
        self.assertEqual(deck_outline.settings({}), {"design": True})
        self.assertEqual(deck_outline.settings({"ADAPTER_DECK_DESIGN": "off"}),
                         {"design": False})
        with patch.object(sys, "stderr", io.StringIO()) as err:
            self.assertEqual(deck_outline.settings({"ADAPTER_DECK_DESIGN": "maybe"}),
                             {"design": True})
        self.assertIn("ADAPTER_DECK_DESIGN", err.getvalue())

    def test_an_outline_file_named_so_is_read_without_asking_which(self):
        texts = [("/r/adat.csv", "regio,okt\nBudapest,10"),
                 ("/r/prezentacio_vazlat.txt",
                  "Q4 értékesítési prezentáció.\n1. címdia\n2. összefoglaló: árbevétel\n"
                  "3. régiók táblája\n4. források\n")]
        report, deck, model = self.plan(
            "Készíts prezentációt a vázlat szerint.",
            self.fill({"title": "Q4 értékesítés"}, {"bullets": ["Két gép."]}, {"table": "t1"},
                      {"bullets": ["oee.xlsx"]}, company="Északi Fény Kft."), texts=texts)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(deck["source"], "/r/prezentacio_vazlat.txt")
        self.assertEqual([s["title"] for s in deck["slides"]],
                         ["Q4 értékesítés", "Összefoglaló", "Régiók táblája", "Források"])
        self.assertTrue(deck["slides"][0]["cover"])

    def test_the_model_marks_the_outline_among_several_files_or_none(self):
        texts = [("/r/vazlat_1.txt", "régi"), ("/r/vazlat_2.txt", "1. A\n2. B"),
                 ("/r/adat.txt", "x")]
        marked = json.dumps({"outline": "/r/vazlat_2.txt"})
        _, deck, model = self.plan("Prezentáció a vázlat szerint.", marked,
                                   self.fill({}, {"bullets": ["x"]}), texts=texts)
        self.assertEqual(deck["source"], "/r/vazlat_2.txt")
        self.assertIn("vazlat_1.txt", model.calls[0]["user"])
        self.assertNotIn("adat.txt", model.calls[0]["user"].split("FILES:")[1])
        plain = [("/r/jegyzet.txt", "1. A\n2. B"), ("/r/adat.txt", "x")]
        with patch.object(deck_outline, "SETTINGS", {"design": False}):
            _, deck, model = self.plan("Prezentáció a vázlat szerint.",
                                       json.dumps({"outline": None}), texts=plain)
            self.assertIsNone(deck)
            _, deck, _ = self.plan("Prezentáció a vázlat szerint.",
                                   json.dumps({"outline": "/r/nincs.txt"}),
                                   json.dumps({"outline": "/r/nincs.txt"}), texts=plain)
            self.assertIsNone(deck)
            _, deck, model = self.plan("Prezentáció az adatokból.", texts=plain)  # no word
            self.assertIsNone(deck)
            self.assertEqual(model.calls, [])
        _, deck, model = self.plan("Prezentáció a vázlat szerint.",
                                   json.dumps({"outline": None}), "not json", "not json",
                                   texts=plain)                   # no outline: designed
        self.assertIsNone(deck)
        self.assertIn("You design a presentation", model.calls[1]["system"])

    def test_an_outline_document_without_a_list_is_read_by_the_model(self):
        texts = [("/r/vazlat.txt", "Nyisd meg az áttekintéssel, majd a régiókat mutasd.")]
        report, deck, _ = self.plan(
            "Prezentáció a vázlatból.",
            self.fill({"title": "Áttekintés"}, {"title": "Régiók", "bullets": ["Két gép."]}),
            texts=texts)
        self.assertEqual([s["title"] for s in deck["slides"]], ["Áttekintés", "Régiók"])

    def test_the_slide_limit_and_the_lines_per_slide_stay(self):
        query = "Slides: " + ", ".join("Slide %d: T%d" % (n, n) for n in range(1, 7))
        many = [{"bullets": ["pont %d" % n for n in range(9)]}] * 6
        report, deck, _ = self.plan(query, self.fill(*many))
        report["deck"] = deck
        with patch.object(pptx_master, "SETTINGS", {"max_slides": 4}):
            slides, _ = PptxReportTest.slides(tr.render_pptx(report, now=0))
        self.assertEqual(len(slides), 4)
        long_slide, _ = pptx_master.cap(pptx_master.split_slides(tr.deck_slides(report)),
                                        max_slides=40)
        self.assertEqual([s["title"] for s in long_slide][1:3], ["T2 (1/2)", "T2 (2/2)"])
        self.assertTrue(all(len(s.get("bullets") or []) <= pptx_master.LINES_PER_SLIDE
                            for s in long_slide))

    def test_the_outline_is_the_deck_of_the_company_master_too(self):
        report, deck, _ = self.plan(self.REQUEST, self.fill(
            {}, {"bullets": ["Két gép."]}, {"table": "t1"}, {"bullets": ["oee.xlsx"]}),
            company=self.COMPANY)
        report["deck"] = deck
        master = PptxReportTest.master(self)
        slides, parts = PptxReportTest.slides(tr.render_pptx(report, master=master, now=0))
        self.assertEqual(len(slides), 4)
        self.assertIn("Q4 2026 értékesítési áttekintés", slides[0])
        self.assertIn("Északi Fény Kft.", slides[0])
        self.assertIn(b'<p:ph type="ctrTitle"/>', parts["ppt/slides/slide1.xml"])


class PptxReportTest(unittest.TestCase):
    """E32 S5: the report as a presentation, on the built-in look or on a company master."""

    def report(self, result=None, **extra):
        return tr.describe(result or fake_result(**extra), agent_test.ScriptedModel(editor()))

    @staticmethod
    def slides(data):
        parts = package_parts(data)
        names = sorted((n for n in parts if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                       key=lambda n: int(re.findall(r"\d+", n)[0]))
        return [re.sub(r"<[^>]+>", "|", parts[n].decode("utf-8")) for n in names], parts

    def master(self):
        import ooxml_guard
        raw = template_set.pptx([{"layout": "title", "title": "Q3 old", "lines": ["old"]}],
                                "Master", template=True)
        return ooxml_guard.check(raw, "pptx", name="master.potx")

    def test_the_deck_has_a_cover_a_summary_the_sections_and_the_sources_last(self):
        slides = tr.deck_slides(self.report())
        # AH2 (H3): the table's chart after it, for a master with a chart layout only
        self.assertEqual([s["title"] for s in slides],
                         ["OEE 2025", "Összefoglaló", "Gépek", "OEE by machine",
                          "Eredménytáblák", "Források"])
        self.assertEqual(slides[3]["needs"], "chart_layout")
        self.assertTrue(slides[0]["cover"])
        self.assertTrue(slides[-1]["final"])
        self.assertEqual(slides[1]["bullets"], ["Az L1 sor OEE-je 84,6%, a cél 85%."])
        # the assumptions and open questions are the presenter's notes, not a slide
        self.assertEqual(slides[1]["notes"], "\n".join(tr._bullet_notes(self.report())))
        # the section's text and its table are one slide
        self.assertEqual(slides[2]["bullets"], ["A tábla 2 gépet mutat."])
        table = slides[2]["table"]
        # AL11: the column of one value in every row ("Plant": P1) goes first
        self.assertEqual(table["header"], ["Machine", "Line", "Shift", "Good units",
                                           "Planned min", "Excluded"])
        self.assertEqual(table["rows"][0], ["over limit", "L1", "A", "12\u00a0345", "480,50",
                                            "igen"])
        self.assertEqual(table["align"], [None, None, None, "r", "r", None])
        self.assertIn("11 oszlopból 6 látható", slides[2]["note"])
        self.assertEqual(slides[-1]["bullets"], ["oee.xlsx, Data: 40 sor", "rules.docx (dokumentum)"])
        self.assertNotIn("notes", slides[-1])
        # .161 deck run: a stored path on the slide is the file name, the path in its notes
        report = self.report()
        report["sources"]["tables"][0]["path"] = "/storage/drives/d1/adat/oee.xlsx"
        last = tr.deck_slides(report)[-1]
        self.assertEqual(last["bullets"][0], "oee.xlsx, Data: 40 sor")
        self.assertIn("/storage/drives/d1/adat/oee.xlsx, Data: 40 sor", last["notes"])

    def test_a_wide_table_of_counts_keeps_the_column_that_carries_a_rows_value(self):
        """AL11 (O3 .69): "7 oszlopból 6 látható" left out the colour count, so the beanie's
        row showed zeros beside its total of 1."""
        columns = ["Termék", "Méret", "Minőség/hiba", "Szín", "Egyéb", "Visszáru db",
                   "Visszatérített összeg (Ft)"]
        rows = [["Gerecse softshell kabát", 7, 1, 0, 1, 9, 708760],
                ["Pilis túranadrág", 3, 3, 0, 2, 8, 263920],
                ["Kékes sapka", 0, 0, 1, 0, 1, 6990]]
        table = {"id": "t1", "name": "Visszáru okcsoportonként", "columns": columns,
                 "rows": rows, "formats": ["text"] + ["auto"] * 6}
        report = {"lang": "hu", "codes": None}
        grid, note = tr._deck_table(table, report, tr.FULL, "Visszáru")
        self.assertEqual(grid["header"][3], "Szín")
        self.assertEqual(grid["rows"][2][3], "1")
        self.assertEqual(note, "")
        # a column of one value in every row goes before a column with a value
        table["columns"] = columns[:1] + ["Pénznem"] + columns[1:]
        table["rows"] = [row[:1] + ["HUF"] + row[1:] for row in rows]
        table["formats"] = ["text"] * 2 + ["auto"] * 6
        grid, note = tr._deck_table(table, report, tr.FULL, "Visszáru")
        self.assertNotIn("Pénznem", grid["header"])
        self.assertIn("Szín", grid["header"])
        self.assertIn("8 oszlopból 7 látható", note)
        # long cells: the first and the last columns stay, as before
        table["columns"], table["formats"] = columns, ["text"] * 7
        table["rows"] = [[str(cell) * 6 for cell in row] for row in rows]
        grid, _ = tr._deck_table(table, report, tr.FULL, "Visszáru")
        self.assertEqual(len(grid["header"]), tr.DECK_COLUMNS)
        self.assertEqual(grid["header"][-1], "Visszatérített összeg (Ft)")

    def test_a_letters_paragraphs_are_slides_of_one_message_each(self):
        # AH2 (H4, .62 08_feladat.pptx): 9 "Eredmény" slides, each a ~900 character paragraph
        red = ("Az 1.4 pontban a \"Díj\" definíciójából kiesett a licencdíj, ami piros szintű "
               "eltérés, mert ellentétes a JK-01 álláspontjával (tartalékpozíció nincs; EGT-n "
               "kívül sem), és a kísérőlevél nem említi ezt a változást. A 7.1 pontban a "
               "felelősségkorlát 12 havi Díjról 3 havi Díjra csökkent, ami piros szintű "
               "eltérés, mert ellentétes a JK-07 álláspontjával, és a levél nem említi.")
        report = self.report(tables=[], steps=[], controls=[], recipes=[])
        report.update(letter=True, summary="Két piros eltérés.", sections=[
            {"heading": "", "tables": [], "text": text} for text in (
            "Tisztelt Kovács Asszony!",
            "Piros szintű eltérések. " + red,
            "Az alábbiakban összehasonlítjuk a két változatot. Az eltérési szintek a "
            "következő: piros – felelősségkorlát, csak partner engedhet; sárga – fizetési "
            "határidő, ügyvezető jogász engedhet; zöld – adminisztratív változás.",
            "Összefoglalva: a 3. változat két ponton tér el. A partner jóváhagyása kell.")])
        slides = tr.deck_slides(report)
        self.assertEqual([s["title"] for s in slides[2:-1]],
                         ["Piros szintű eltérések: 2 tétel", "Az eltérési szintek",
                          "Összefoglalva"])
        self.assertIn("Tisztelt Kovács Asszony!", slides[1]["notes"])
        table = slides[2]["table"]
        self.assertEqual(table["header"], ["Pont", "Részletek"])
        self.assertEqual([row[0] for row in table["rows"]], ["1.4", "7.1"])
        self.assertTrue(table["rows"][0][1].endswith("nem említi ezt a változást."))
        self.assertEqual(slides[3]["bullets"], [
            "Piros – felelősségkorlát, csak partner engedhet",
            "Sárga – fizetési határidő, ügyvezető jogász engedhet",
            "Zöld – adminisztratív változás"])
        self.assertTrue(slides[3]["list"])
        self.assertIn("összehasonlítjuk", slides[3]["notes"])
        self.assertEqual(slides[4]["bullets"], ["A 3. változat két ponton tér el.",
                                                "A partner jóváhagyása kell."])
        # a paragraph without a title of its own gets a talking one (not "Result"), its
        # sentences stay whole bullets
        report["sections"] = [{"heading": "", "tables": [], "text": "A gépek kihasználtsága "
                               "nőtt az előző évhez képest. A selejt csökkent."}]
        slide = tr.deck_slides(report)[2]
        self.assertEqual(slide["title"], "Háttér")
        self.assertEqual(slide["bullets"], ["A gépek kihasználtsága nőtt az előző évhez képest.",
                                            "A selejt csökkent."])
        report["sections"] = report["sections"] * 2
        self.assertEqual([s["title"] for s in tr.deck_slides(report)[2:4]],
                         ["Háttér", "Részletek"])

    def test_a_letters_address_block_and_the_calculated_tables_are_in_the_deck(self):
        # 50/5 (AI6, .64 feladat.pptx): the address on slide 3, a lead sentence with a relative
        # clause was no title, the five result tables were nowhere
        report = self.report(tables=[], steps=[], controls=[], recipes=[])
        report.update(letter=True, summary="Két piros eltérés. A levél nem említi őket.",
                      sections=[{"heading": "", "tables": [], "text": text} for text in (
                          "Kovács Zsuzsanna, Zöldmező Kft.", "Tisztelt Kovács Asszony!",
                          "Piros szintű eltérések, amelyekhez csak partneri engedély kell. "
                          "Az 1.4 pontban a 3. változat a díj fogalmát úgy szűkíti, hogy a licencdíj "
                          "kiesik belőle, ami ellentmond a jóváhagyott álláspontnak (JK-01). "
                          "A 7.1 pontban a felelősségkorlát 3 havi díjra csökken, ami "
                          "ellentmond a jóváhagyott álláspontnak (JK-07), és a levél sem említi.")])
        red = {"id": "t1", "name": "Piros eltérések", "columns": ["Pont", "Új szöveg"],
               "formats": ["text", "text"], "rows": [["1.4", "Szűkebb díj"],
                                                     ["7.1", "3 havi díj"]]}
        report["data_tables"] = [red, dict(red, id="t2"), dict(red, id="t3", name="Üres", rows=[])]
        slides = tr.deck_slides(report)
        self.assertEqual([s["title"] for s in slides],
                         ["OEE 2025", "Összefoglaló", "Piros szintű eltérések: 2 tétel",
                          "Piros eltérések", "Források"])
        self.assertEqual(slides[1]["bullets"], ["Két piros eltérés.", "A levél nem említi őket."])
        self.assertIn("Kovács Zsuzsanna, Zöldmező Kft.", slides[1]["notes"])
        self.assertEqual(slides[2]["bullets"],
                         ["Piros szintű eltérések, amelyekhez csak partneri engedély kell."])
        # the same table twice is one slide; the rows are the task's own
        self.assertEqual(slides[3]["table"]["header"], ["Pont", "Új szöveg"])
        self.assertEqual(slides[3]["table"]["rows"], [["1.4", "Szűkebb díj"], ["7.1", "3 havi díj"]])
        raw = tr.render_pptx(report, now=0)
        xml = zipfile.ZipFile(io.BytesIO(raw)).read("ppt/slides/slide4.xml").decode("utf-8")
        self.assertIn("<a:tbl>", xml)
        self.assertNotIn('lang="en-US"', xml)

    @staticmethod
    def machines(count):
        result = fake_result()
        result["tables"][0]["rows"] = [["m%02d" % i, "P1", "L1", "A", 0.9, 0.9, 0.9, 0.5, i, 480, 0]
                                       for i in range(count)]
        return result

    def test_a_table_the_docx_shows_whole_is_whole_and_goes_on_over_slides(self):
        # 17/3: a 12-row table lost two regions to a 6-row extract
        slides = tr.deck_slides(self.report(self.machines(tr.WORD_ROWS)))
        slide = next(s for s in slides if s.get("table"))
        self.assertEqual(slide["title"], "Gépek")
        self.assertEqual(slide["bullets"], ["A tábla 2 gépet mutat."])
        self.assertEqual(len(slide["table"]["rows"]), tr.WORD_ROWS)
        self.assertNotIn("sorból", slide["note"])
        pages = [s for s in pptx_master.split_slides(slides) if s["title"].startswith("Gépek")]
        self.assertGreater(len(pages), 1)
        self.assertEqual(pages[0]["bullets"], ["A tábla 2 gépet mutat."])
        self.assertEqual(sum(len(s["table"]["rows"]) for s in pages if s.get("table")),
                         tr.WORD_ROWS)
        self.assertEqual(pages[-1]["title"], "Gépek (%d/%d)" % (len(pages), len(pages)))

    def test_a_table_the_docx_extracts_is_the_same_extract(self):
        slides = tr.deck_slides(self.report(self.machines(tr.WORD_ROWS + 5)))
        slide = next(s for s in slides if s.get("table"))
        self.assertEqual(slide["bullets"], ["A tábla 2 gépet mutat."])
        self.assertEqual(len(slide["table"]["rows"]), tr.EXTRACT_ROWS)
        self.assertIn("10 sor (25 sorból)", slide["note"])
        self.assertIn("munkafüzet", slide["note"])

    def test_the_other_tables_of_a_section_are_on_slides_of_their_own(self):
        sections = [{"heading": "Gépek", "text": "A tábla 2 gépet mutat.",
                     "tables": ["t1", "t2"]}]
        report = tr.describe(fake_result(), agent_test.ScriptedModel(editor(sections=sections)))
        slides = [s for s in tr.deck_slides(report) if not s.get("needs")]
        self.assertEqual([s["title"] for s in slides],
                         ["OEE 2025", "Összefoglaló", "Gépek", "Lines",
                          "Források"])
        self.assertEqual(slides[2]["table"]["rows"][0][0], "over limit")
        self.assertNotIn("bullets", slides[3])
        self.assertEqual(slides[3]["table"]["rows"], [["L1", "3"]])
        untitled = [{"heading": "", "text": "", "tables": ["t1"]}]
        report = tr.describe(fake_result(), agent_test.ScriptedModel(editor(sections=untitled)))
        self.assertIn("OEE by machine", [s["title"] for s in tr.deck_slides(report)])

    def test_the_figures_are_the_engines_and_the_cover_is_dated_at_the_callers_offset(self):
        report = self.report()
        data = tr.render_pptx(report, now=0, offset=-60)
        slides, _ = self.slides(data)
        self.assertIn("1969-12-31", slides[0])
        self.assertIn("1970-01-01", self.slides(tr.render_pptx(report, now=0, offset=60))[0][0])
        self.assertIn("12\u00a0345", "".join(slides))
        self.assertIn("84,6%", "".join(slides))
        ooxml_guard.check(data, "pptx", name="r.pptx")

    def test_on_a_company_master_the_slides_use_its_layouts_and_not_the_samples_text(self):
        data = tr.render_pptx(self.report(), master=self.master(), now=0)
        slides, parts = self.slides(data)
        self.assertEqual(len(slides), 5)
        text = b"".join(parts.values())
        self.assertNotIn(b"Q3 old", text)
        self.assertIn(b'<p:ph type="ctrTitle"/>', parts["ppt/slides/slide1.xml"])
        self.assertIn(b"ppt/media/logo.png", b" ".join(n.encode() for n in parts))
        self.assertEqual(parts["ppt/slides/slide3.xml"].count(b"<a:tr "), 3)
        self.assertIn("A tábla 2 gépet mutat.", slides[2])
        notes = parts["ppt/notesSlides/notesSlide2.xml"].decode("utf-8")
        for line in tr._bullet_notes(self.report()):
            self.assertIn(docgen.escape(line), notes)
        package = ooxml_guard.check(data, "pptx", name="r.pptx")
        self.assertFalse(package.template)

    def test_a_master_without_a_usable_layout_leaves_the_builtin_look(self):
        builtin = ooxml_guard.check(docgen.render_pptx("## A\n- b"), "pptx", name="a.pptx")
        data = tr.render_pptx(self.report(), master=builtin, now=0)
        slides, parts = self.slides(data)
        self.assertEqual(len(slides), 5)
        self.assertIn(b"ViVeSec", parts["ppt/theme/theme1.xml"])

    def test_the_slide_limit_keeps_the_sources(self):
        with patch.object(pptx_master, "SETTINGS", {"max_slides": 4}):
            slides, _ = self.slides(tr.render_pptx(self.report(), now=0))
        self.assertEqual(len(slides), 4)
        self.assertIn("rules.docx", slides[-1])


class DeckFitTest(unittest.TestCase):
    LONG = ("Az L2 sor rendelkezésre állása a negyedév során végig elmaradt a tervtől. "
            "A leállások fele karbantartás volt, a többi anyaghiány és átállás, ezért a "
            "karbantartási terv a legfontosabb.")

    def test_a_slide_shows_five_short_bullets_and_the_rest_is_the_presenters(self):
        table = {"header": ["Régió", "Bevétel"], "rows": [["Nyugat", "1\u00a0042,5"],
                                                           ["Kelet", "250"]]}
        bullets = ["A Nyugat 1 042,5 M Ft, a Kelet 250 M Ft.", "A tábla 2 régiót mutat.",
                   self.LONG, "c", "d", "e", "f"]
        slide = tr._fit_slide({"title": "T", "bullets": bullets, "table": table,
                               "notes": "A modell jegyzete."})
        self.assertEqual(slide["bullets"], [
            "A tábla 2 régiót mutat.",
            "Az L2 sor rendelkezésre állása a negyedév során végig elmaradt a tervtől.",
            "A leállások fele karbantartás volt, a többi anyaghiány és átállás, ezért a "
            "karbantartási terv a legfontosabb.", "c", "d"])
        self.assertEqual(slide["notes"].split("\n"), [
            "A modell jegyzete.", "A Nyugat 1 042,5 M Ft, a Kelet 250 M Ft.", "e", "f"])
        self.assertEqual(tr._fit_slide({"title": "S", "bullets": bullets, "final": True})
                         ["bullets"], bullets)

    def test_a_paragraph_is_split_into_sentence_bullets_and_kept_whole_in_the_notes(self):
        para = ("A Kovács Kft. bevétele nőtt az előző negyedévhez képest, főleg Budapesten. "
                "A dr. Nagy vezette csapat új ügyfeleket hozott a nyugati régióban is. "
                "A költségek nem változtak érdemben, a beszerzési árak stabilak maradtak.")
        slide = tr._fit_slide({"title": "T", "bullets": [para]})
        self.assertEqual(len(slide["bullets"]), 3)
        self.assertTrue(slide["bullets"][0].startswith("A Kovács Kft. bevétele"))
        self.assertTrue(slide["bullets"][1].startswith("A dr. Nagy vezette"))
        self.assertNotIn("notes", slide)
        crowded = tr._fit_slide({"title": "T", "bullets": ["a", "b", "c", "d", para]})
        self.assertEqual(crowded["bullets"][4], slide["bullets"][0])
        self.assertEqual(crowded["notes"], para)

    def test_a_long_bullet_without_a_short_first_sentence_stays_whole(self):
        line = "x" * 130 + ", kb. 12 db"
        self.assertEqual(tr._fit_slide({"title": "T", "bullets": [line]})["bullets"], [line])

    def test_a_table_is_on_one_slide_under_readable_headers(self):
        sections = [{"heading": "Gépek", "text": "Első.", "tables": ["t1"]},
                    {"heading": "Újra", "text": "Második.", "tables": ["t1"]}]
        result = fake_result()
        result["tables"][0]["columns"][1] = "plant_code"
        result["tables"][0]["rows"][1][1] = "P2"    # AL11: a constant column would go first
        report = tr.describe(result, agent_test.ScriptedModel(editor(sections=sections)))
        slides = tr.deck_slides(report)
        machines = [s for s in slides if s.get("table") and s["table"]["header"][0] == "Machine"]
        self.assertEqual([s["title"] for s in machines], ["Gépek"])
        self.assertEqual(next(s for s in slides if s["title"] == "Újra")["bullets"],
                         ["Második."])
        self.assertIn("Plant code", machines[0]["table"]["header"])


class FileTotalFiguresTest(unittest.TestCase):
    """41/1 (UC14 .58): the price list's total row was 380 000 Ft off its rows; the failed
    control named only the file, the difference was missing from the answer 3 of 4."""

    def control(self, status, sample):
        return {"name": "file_total_arlap", "status": status, "rows": 1, "sample": sample,
                "engine": True, "rule": "x",
                "wording": {"key": "control_file_total", "where": "arlap.xlsx"}}

    def test_a_failed_file_total_names_its_figures(self):
        sample = {"columns": ["file_row", "measure", "engine_total", "file_total",
                              "difference"],
                  "rows": [[9, "ertek_ft_netto", 21360000.0, 20980000.0, 380000.0]]}
        result = fake_result(controls=[self.control("failed", sample)], recipes=[])
        rule = tr._controls(result, "hu")[0]["rule"]
        self.assertEqual(rule, "arlap.xlsx: az adatsorok összege megegyezik a fájl saját "
                         "végösszegsorával (a sorok összege 21\u00a0360\u00a0000, a "
                         "végösszegsor 20\u00a0980\u00a0000, eltérés 380\u00a0000)")
        for lang in ("en", "da", "de"):
            self.assertIn("380", tr._controls(result, lang)[0]["rule"], lang)
        # a passed one, or one without its figures, keeps the short wording
        for control in (self.control("passed", None), self.control("failed", None)):
            self.assertEqual(tr._controls(fake_result(controls=[control], recipes=[]), "hu")[0]["rule"],
                             "arlap.xlsx: az adatsorok összege megegyezik a fájl saját "
                             "végösszegsorával")


class LetterSummaryTest(unittest.TestCase):
    """48/7 (AH5): a letter's summary about the letter itself is replaced by its title."""

    def test_a_summary_about_the_letter_gives_way_to_the_title(self):
        title = "SZ-ZL-2025-04: a 2. és 3. változat összevetése"
        for lang, summary in (
                ("hu", "A levél a Zöldmező Kft. megrendelői oldaláról értékesítette, hogy..."),
                ("hu", "A kísérőlevél elhallgatja a változásokat."),
                ("en", "The letter tells the client about the changes."),
                ("de", "Der Brief teilt dem Kunden die Änderungen mit.")):
            self.assertEqual(tr.letter_summary(summary, title, lang), title, summary)
        # a summary about the matter is kept, even when it mentions the letter later
        kept = "A 3. változat nyolc ponton tér el, és a kísérőlevél ezt elhallgatja."
        self.assertEqual(tr.letter_summary(kept, title, "hu"), kept)
        self.assertEqual(tr.letter_summary("", title, "hu"), "")

    def test_the_editor_gets_the_counts_of_a_few_valued_column(self):
        table = {"columns": ["Pont", "Szint"], "rows": [[str(i), "Piros" if i < 4 else "Sárga"]
                                                        for i in range(8)]}
        self.assertEqual(tr.value_counts(table), [("Szint", [("Piros", 4), ("Sárga", 4)])])
        self.assertEqual(tr.value_counts({"columns": ["A"], "rows": [["x"], ["y"]]}), [])


class JoinedSumTest(unittest.TestCase):
    """50/13 (AI14): "24+hó+12 hó" in a text is two durations run together."""

    def test_two_durations_run_together_are_written_out(self):
        self.assertEqual(tr.joined_sums("változik 24+hó+12 hó határozott időre"),
                         "változik 24 hó + 12 hó határozott időre")
        self.assertEqual(tr.joined_sums("24+hó+12+hó"), "24 hó + 12 hó")
        for kept in ("24 hó + 12 hó", "C++ és 3+2", "2026-11-10", "a+b"):
            self.assertEqual(tr.joined_sums(kept), kept)


class ReadableValuesTest(unittest.TestCase):
    def test_a_category_the_query_made_up_is_shown_as_words(self):
        # AK15 (test 21): "minőségi_hiba" in the return reasons' table, written by the
        # query's CASE, not by the log; a code the log itself writes stays as written
        store = TableStore()
        store.load("naplo", ["Visszaküldés oka", "Cikkszám"],
                   [["Kicsi a méret", "SKU_12"], ["Sérülten érkezett", "SKU_14"]])
        table = {"origin": "query", "formats": ["auto", "auto", "number"],
                 "rows": [["minőségi_hiba", "SKU_12", 3], ["Kicsi a méret", "SKU_14", 5],
                          ["szállítás_késés", "rendelés_azonosító", 1]]}
        recipe = {"origin": "recipe", "formats": ["auto"], "rows": [["ok_kod"]]}
        report = {"tables": [table, recipe], "editor": {}}
        tr._readable_values(report, store, texts=[("leiras.docx", "rendelés_azonosító")])
        self.assertEqual(table["rows"], [["Minőségi hiba", "SKU_12", 3],
                                         ["Kicsi a méret", "SKU_14", 5],
                                         ["Szállítás késés", "rendelés_azonosító", 1]])
        self.assertEqual(recipe["rows"], [["ok_kod"]])
        self.assertEqual(report["editor"]["labelled_values"], 2)
        store.close()

    def test_a_reason_code_is_shown_in_the_reports_language(self):
        # 54/7 (AL10): "acoustic_partition_suggestion_only" in a Hungarian table of the
        # items not billed; the editor translates it like a code, else its words show
        reasons = ["email_request_not_written_order", "acoustic_partition_suggestion_only"]
        result = fake_result(tables=[
            {"name": "Nem elszámolható tételek", "table": "excluded", "origin": "plan",
             "step": "excluded", "columns": ["Tételkód", "Ok"], "keys": ["code", "reason"],
             "formats": None, "rows": [["T-105", reasons[0]], ["T-107", reasons[1]]]}])
        items, _ = tr._translatables(tr._base(result, "hu"), set(reasons))
        model = agent_test.ScriptedModel(editor(sections=[], translations={
            items.ids["email request not written order"]:
                "E-mailes kérés, nincs írásos elrendelés"}))
        report = tr.describe(result, model)
        self.assertEqual([row[1] for row in report["tables"][0]["rows"]],
                         ["E-mailes kérés, nincs írásos elrendelés",
                          "Acoustic partition suggestion only"])

    def test_a_name_of_the_extracted_rules_is_no_source_value(self):
        # 54/7 (AL10, .69 HU): the query took the reason from document_rules.name, the
        # extractor's own snake_case name, which the store keeps as a "source" table
        store = TableStore()
        self.addCleanup(store.close)
        store.load("document_rules", ["kind", "subject", "name"],
                   [["rule", None, "defect_repair_at_contractor_cost"]],
                   source={"file": "documents", "sheet": "extracted rules"})
        table = {"origin": "plan", "formats": ["auto", "auto"],
                 "rows": [["T-106", "defect_repair_at_contractor_cost"]]}
        report = {"tables": [table], "editor": {}}
        tr._readable_values(report, store)
        self.assertEqual(table["rows"], [["T-106", "Defect repair at contractor cost"]])


class SortHelperTest(unittest.TestCase):
    def test_a_column_only_ordering_the_rows_is_left_out(self):
        # 54/7 (AL10, DE O2): "Sortierung" 0,0,0,0,1,2,3 in the customer's table
        rows = [["T-101", 612, 0], ["T-102", 580, 0], ["T-105", 0, 1], ["T-107", 0, 2]]
        result = fake_result(request="Abrechnung der Nachträge als Tabelle.", tables=[
            {"name": "Nachträge", "table": "out", "origin": "plan", "step": "out",
             "columns": ["Position", "Netto", "Sortierung"],
             "keys": ["position", "netto", "sortierung"], "formats": None,
             "rows": [list(row) for row in rows]}])
        table = tr.describe(result)["tables"][0]
        self.assertEqual(table["columns"], ["Position", "Netto"])
        self.assertEqual(table["rows"][2], ["T-105", 0])

    def test_a_rank_or_an_asked_for_order_stays(self):
        rows = [["Bramac", 1], ["Villas", 2]]
        for label, shown, request in (("Sorrend", "Sorrend", "Rangsorold a gyártókat."),
                                      ("sort_order", "Sort order",
                                       "Give the sort order of each supplier.")):
            result = fake_result(request=request, tables=[
                {"name": "Top", "table": "out", "origin": "plan", "step": "out",
                 "columns": ["Name", label], "keys": ["name", "k"], "formats": None,
                 "rows": [list(row) for row in rows]}])
            self.assertEqual(tr.describe(result)["tables"][0]["columns"], ["Name", shown])


if __name__ == "__main__":
    unittest.main()
