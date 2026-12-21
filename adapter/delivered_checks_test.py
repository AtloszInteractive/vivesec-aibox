import unittest

import delivered_checks
import office_agent
from office_agent_test import ScriptedModel, plan, sql, step
from tablestore import TableStore


LOG = ("site-log.pdf", """Site log
Entry #27 | 2030-06-11
Replace the cracked skylight; 12 m2; priced under contract item 41.
Entry #41 | 2030-06-11
Prepare the railing; 9 m; priced under contract item 27.
""")
CONTRACT = ("price-list.pdf", "Entry #41 | 2030-06-11\nReplace the cracked skylight; 12 m2.")


def result(request, columns, rows, *, lang="English", summary="", title="Findings"):
    return {"status": "done", "request": request, "lang": lang,
            "plan": {"summary": summary}, "controls": [{"status": "passed"}],
            "tables": [{"name": title, "columns": columns, "rows": rows}]}


def names(controls):
    return {control["name"] for control in controls}


class DeliveredChecksTest(unittest.TestCase):
    def test_log_id_is_bound_to_the_actual_source_record_not_just_any_entry(self):
        def make(ref, unit):
            return result("Summarize priced work from the site log.",
                          ["Log entry", "Date", "Description", "Quantity", "Unit",
                           "Unit price"], [[ref, "2030-06-11", "Replace the cracked skylight",
                                            12, unit, 750]])

        wrong = make(41, "EUR")
        bad = delivered_checks.apply(wrong, [LOG, CONTRACT])
        self.assertEqual(names(bad), {"delivered_record_reference", "delivered_measure_unit"})
        self.assertEqual(wrong["status"], "partial")
        self.assertEqual(wrong["controls"][0]["status"], "passed")
        right = make("Entry #27", "m²")
        self.assertEqual(delivered_checks.apply(right, [LOG, CONTRACT]), [])
        self.assertEqual(right["status"], "done")
        self.assertEqual(names(delivered_checks.apply(make(None, "m²"), [LOG])),
                         {"delivered_record_reference"})

    def test_reference_uses_the_log_named_in_the_request(self):
        other = ("prior-site-log.pdf", "Site log\nEntry #41 | 2030-06-11\nReplace the cracked skylight; 12 m2.")
        cols = ["Contract reference", "Log entry", "Date", "Quantity", "Unit price"]
        question = "Summarize priced work from site-log.pdf."
        wrong = result(question, cols, [[27, 41, "2030-06-11", 12, 750]])
        self.assertIn("delivered_record_reference", names(delivered_checks.apply(wrong, [other, LOG])))
        right = result(question, cols, [[41, 27, "2030-06-11", 12, 750]])
        self.assertEqual(delivered_checks.apply(right, [other, LOG]), [])

    def test_internal_extraction_key_does_not_count_as_a_description(self):
        answer = result("Summarize the work", ["Description"], [["fixed_rate_roof"]])
        answer["extraction"] = {"items": [{"name": "fixed_rate_roof"}]}
        self.assertEqual(names(delivered_checks.apply(answer, [])), {"delivered_description"})
        self.assertEqual(answer["status"], "partial")

    def test_wrong_report_language_downgrades_but_source_quotes_stay_allowed(self):
        body = "A munkát a helyszínen elvégezték és az illetékes ellenőr elfogadta."
        source = [("original.pdf", body)]
        wrong = result("Bitte das Ergebnis auf Deutsch schreiben.", ["Ergebnis"], [[1]],
                       lang="German", summary=body,
                       title="Ellenőrzési jegyzék és javítási összefoglaló")
        self.assertIn("delivered_answer_language", names(delivered_checks.apply(wrong, source)))
        right = result("Bitte das Ergebnis auf Deutsch schreiben.", ["Originalzitat"], [[body]],
                       lang="German", summary="Die Arbeit ist abgeschlossen und wurde geprüft.",
                       title="Prüfergebnis")
        self.assertEqual(delivered_checks.apply(right, source), [])
        self.assertEqual(right["status"], "done")

    def test_latest_notes_require_concrete_coverage_for_the_right_subject(self):
        sources = [
            ("older.txt", "Employee: Dana Rios\nDate: 2030-07-12\nObservations\nOutdated modeling skills."),
            ("latest.txt", "# Weekly note\n| | |\n| --- | --- |\n"
                           "| **Employee** | Dana Rios |\n| **Date** | 2030-08-14 |\n"
                           "**Observations**\nExcellent SQL skills; reports delays after deadlines.\n"
                           "## Recommendation: Continue."),
            ("another.txt", "Employee: Sam Lee\nDate: 2030-08-15\nObservations\nThorough documentation.")]
        question = "Write an evaluation summary based on the mentors' notes."
        wrong = result(question, ["Employee", "Evaluation"], [
            ["Dana Rios", "Good work. Continue."], ["Sam Lee", "Thorough documentation and SQL skills."]])
        controls = delivered_checks.apply(wrong, sources)
        self.assertEqual(names(controls), {"delivered_observation_coverage"})
        self.assertEqual(controls[0]["rows"], 1)
        right = result(question, ["Employee", "Evaluation"], [
            ["Dana Rios", "Strong SQL skills; delays are reported after deadlines."],
            ["Sam Lee", "Thorough documentation."]])
        self.assertEqual(delivered_checks.apply(right, sources), [])
        self.assertEqual(right["status"], "done")

    def test_source_metadata_binds_notes_without_the_models_recommendation(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("metadata", ["Label", "Value"], [["Employee", "Dana Rios"], ["Date", "2030-08-14"]],
                   source={"path": "note.docx"})
        sources = [("note.docx", "Weekly notes\n[Table 1]\nObservations\nExcellent SQL skills.")]
        wrong = result("Write an evaluation based on the notes.", ["Employee", "Evaluation"],
                       [["Dana Rios", "Good work."]])
        self.assertEqual(names(delivered_checks.apply(wrong, sources, store)),
                         {"delivered_observation_coverage"})

    def test_completed_sql_task_stays_partial_when_its_log_references_fail(self):
        store = TableStore()
        self.addCleanup(store.close)
        store.load("work", ["ID", "Date", "Quantity", "Unit", "Unit price"],
                   [[41, "2030-06-11", 12, "m2", 750]])
        model = ScriptedModel(
            plan(step("priced", uses=["work"], output=True, title="Priced work"),
                 summary="The table shows the priced work.", assumptions=[]),
            sql('SELECT id AS "Log entry", date, quantity, unit, unit_price FROM work'))
        answer = office_agent.run("Summarize priced work from the site log.", store, "Work pack",
                                  [LOG], model=model, lang="English", methods=False, rules=False)
        self.assertEqual(answer["steps"][0]["status"], "done")
        self.assertEqual(answer["status"], "partial")
        self.assertIn("delivered_record_reference", names(answer["controls"]))
        self.assertEqual(answer["tables"][0]["rows"][0][0], 41)
        self.assertEqual(len(model.calls), 2)


if __name__ == "__main__":
    unittest.main()
