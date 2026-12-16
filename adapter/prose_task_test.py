import io
import json
import unittest
import zipfile

import office_agent
import office_task
import prose_task
import task_report
from office_agent_test import ScriptedModel
from task_report_test import fake_result

REQUEST = "Írj kísérőlevelet a cégünk nevében az ajánlathoz."
SOURCES = [("/d/ajanlat.docx", "Ajánlat a Bérczi Kft. részére. Szállítás 2027-01-15.")]


def letter_result():
    """X47 (.49 CP-5): the planner put the letter's points in a table (no., kind, text)."""
    return fake_result(request=REQUEST, steps=[
        {"name": "pontok", "title": "Levél", "status": "done", "sql": "SELECT 1", "rows": 2}],
        tables=[{"name": "Levél", "table": "pontok", "origin": "plan",
                 "columns": ["Sorszám", "Típus", "Szöveg"],
                 "rows": [[1, "megszólítás", "Tisztelt Bérczi Kft.!"],
                          [2, "törzs", "Szállítás 2027-01-15."]]}])


class LetterTest(unittest.TestCase):
    def test_a_letter_is_a_text_document_unless_a_table_is_asked_for(self):
        for query in (REQUEST, "kísérőlevél a cégünk nevében", "Write a cover letter.",
                      "Verfasse ein Anschreiben.", "Skriv et følgebrev.",
                      # 32/4 (X47, .50 CP-5): the list the letter goes with is no table
                      "Készíts egy rövid kísérőlevél-vázlatot a cégünk nevében a 46. heti "
                      "hibacsoport-listához.", "Write a cover letter for the defect list.",
                      "Schreibe ein Begleitschreiben zur Liste.",
                      "Írj értesítőt az ügyfeleknek a késésről.",
                      # 34/3 (x52c LEV2): a letter draft whose kind is not a compound
                      "Írj egy rövid utánkövető levélvázlatot a cégünk nevében az OPP-1107 "
                      "ügyfélnek a 46-47. heti aktivitásjegyzetek és a 2026-11-20-i "
                      "ajánlatlista alapján.", "Készíts levéltervezetet a partnernek.",
                      "Írj emlékeztető levelet a határidőről.",
                      # AK22 (.68 DE 08): the German letter took the report's path
                      "Schreibe einen Brief an Susanne Koch.", "Briefentwurf an den Partner.",
                      "Verfasse einen kurzen Brief.", "Entwirf einen Antwortbrief."):
            self.assertTrue(prose_task.letter(query), query)
            self.assertEqual(prose_task.wants(query), "docx", query)
        for query in ("Táblázat a levélben szereplő határidőkről.",
                      "Készíts táblázatot a kísérőlevél pontjairól.",
                      "Write a letter with a table of the defects.",
                      "Kísérőlevél és táblázat a hibalistához.",
                      "Service level per partner.", "Give me a brief overview table.",
                      "Give a brief summary of the contract.", "Keep it brief.",
                      "Debrief the team on the audit.",
                      "Schreibe einen Brief mit einer Tabelle der Abweichungen."):
            self.assertFalse(prose_task.letter(query), query)

    def test_a_null_cell_is_never_shown_or_given_to_the_writer(self):
        # 32/4 (X47, .50 CP-5): the HK-CIMKE row read "null"
        result = fake_result(request=REQUEST, steps=[
            {"name": "pontok", "title": "Levél", "status": "done", "sql": "SELECT 1", "rows": 1}],
            tables=[{"name": "Csoportok", "table": "pontok", "origin": "plan",
                     "columns": ["Kód", "Leírás"], "rows": [["HK-CIMKE", "null"]]}])
        user = task_report.prose_prompt(result, SOURCES)
        self.assertIn("HK-CIMKE | \n", user)
        self.assertNotIn("null", user)
        self.assertEqual(task_report.display("NULL", "text", "hu"), "")
        self.assertEqual(task_report.display("nullás", "text", "hu"), "nullás")

    def test_a_letter_whose_points_the_steps_put_in_a_table_is_written_as_a_letter(self):
        result = letter_result()
        self.assertTrue(prose_task.applies(result))
        self.assertFalse(prose_task.applies(dict(result, request="Bevétel partnerenként.")))
        failed = dict(result, steps=[dict(result["steps"][0], status=office_agent.STEP_FAILED)])
        self.assertFalse(prose_task.applies(dict(failed, request="Foglald össze az ajánlatot.",
                                                 plan={"not_covered": ["a szöveg"]})))
        self.assertFalse(prose_task.applies(dict(failed, error={"code": "model_error"})))
        writer = ScriptedModel(NO_FINDINGS, json.dumps({
            "title": "Ajánlatunk", "summary": "Kísérőlevél az ajánlathoz.",
            "sections": [{"heading": "Megszólítás", "text": "Tisztelt Bérczi Kft.!"},
                         {"heading": "Törzs", "text": "- Ajánlatunkat mellékeljük.\n"
                                                      "1. A szállítás 2027-01-15."},
                         {"heading": "", "text": "Üdvözlettel:\nFenyőliget Fémtechnika Kft."}]},
            ensure_ascii=False))
        report = prose_task.finish(result, writer, SOURCES)
        self.assertIn("THE TEXT IS A LETTER", writer.calls[1]["system"])
        self.assertIn("1 | megszólítás | Tisztelt Bérczi Kft.!", writer.calls[1]["user"])
        self.assertTrue(report["letter"])
        self.assertEqual(report["tables"], [])
        self.assertEqual([(section["heading"], section["text"]) for section in report["sections"]],
                         [("", "Tisztelt Bérczi Kft.!"),
                          ("", "Ajánlatunkat mellékeljük.\nA szállítás 2027-01-15."),
                          ("", "Üdvözlettel:\nFenyőliget Fémtechnika Kft.")])
        with zipfile.ZipFile(io.BytesIO(task_report.render_docx(report))) as package:
            body = package.read("word/document.xml").decode("utf-8")
        self.assertIn("Ajánlatunkat mellékeljük.", body)
        self.assertNotIn("Kísérőlevél az ajánlathoz.", body)
        self.assertNotIn("Megszólítás", body)
        self.assertNotIn("<w:tbl>", body.split("Fenyőliget Fémtechnika Kft.")[0])

    def test_another_document_keeps_its_summary_and_headings(self):
        writer = ScriptedModel(json.dumps({
            "title": "Összefoglaló", "summary": "Az ajánlat lényege.",
            "sections": [{"heading": "Szállítás", "text": "- 2027-01-15"}]},
            ensure_ascii=False))
        report = task_report.describe_prose(fake_result(request="Foglald össze az ajánlatot."),
                                            writer, lang="hu", texts=SOURCES)
        self.assertNotIn("THE TEXT IS A LETTER", writer.calls[0]["system"])
        self.assertNotIn("letter", report)
        self.assertEqual(report["sections"][0]["heading"], "Szállítás")
        self.assertEqual(report["sections"][0]["text"], "- 2027-01-15")


NO_FINDINGS = json.dumps({"findings": []})
LETTER_REPLY = json.dumps({
    "title": "Heti hibacsoport-lista", "summary": "Kísérőlevél a listához.",
    "sections": [{"heading": "", "text": "Tisztelt Minőségügyi Vezető!"},
                 {"heading": "", "text": "Mellékelten küldjük a 46. heti hibacsoport-listát."},
                 {"heading": "", "text": "Üdvözlettel:\nHalvora Medikai Kft."}]},
    ensure_ascii=False)


def cp5_result(other_failed=True):
    """34/3 (.52 CP-5): the planner planned the letter itself as a step, whose query
    failed; the list's steps are done (but one, with `other_failed`)."""
    other = {"name": "duplikacio", "title": "Duplikált bejelentés gyanúja",
             "status": "failed", "sql": None, "rows": None, "error": "no such column"}
    return fake_result(
        request="Készíts egy rövid kísérőlevél-vázlatot a cégünk nevében a 46. heti "
                "hibacsoport-listához.", status="partial",
        steps=[{"name": "kategoriak", "title": "Hibakategória-statisztika", "status": "done",
                "sql": "SELECT 1", "rows": 2}] + ([other] if other_failed else []) +
              [{"name": "kiserolevel", "title": "Kísérőlevél-vázlat a minőségügyi vezető "
                "részére", "status": "failed", "sql": None, "rows": None,
                "error": "no table holds the letter"}],
        tables=[{"name": "Hibakategória-statisztika", "table": "kategoriak", "origin": "plan",
                 "columns": ["Hibakód", "Bejelentések"],
                 "rows": [["HK-KIJ", 5], ["HK-OKK", 4]]}])


class FailedLetterStepTest(unittest.TestCase):
    def test_a_letter_written_though_the_letter_step_failed_is_done(self):
        result = cp5_result(other_failed=False)
        self.assertTrue(prose_task.applies(result))
        self.assertEqual(prose_task.letter_steps(result), ["kiserolevel"])
        writer = ScriptedModel(NO_FINDINGS, LETTER_REPLY)
        report = prose_task.finish(result, writer, SOURCES)
        self.assertEqual((result["status"], result["prose"], result["error"]),
                         ("done", True, None))
        self.assertEqual((report["status"], report["stop_line"], report["not_computed"]),
                         ("done", "", []))
        self.assertIn("HK-KIJ | 5", writer.calls[1]["user"])
        self.assertEqual(report["sections"][1]["text"],
                         "Mellékelten küldjük a 46. heti hibacsoport-listát.")
        self.assertEqual(office_task.outcome(result), "done")

    def test_a_letter_s_count_of_points_is_held_to_the_computed_table(self):
        # AK22 (.68 DE 08): "8 geänderte Ziffern" over nine went out unchecked in a letter
        points = ["1.4", "6.1", "6.2", "6.3", "7.1", "9.1", "9.2", "11.2", "14.2"]
        levels = ["Rot", "Gelb", "Gelb", "Gelb", "Rot", "Gelb", "Gelb", "Rot", "Rot"]
        result = fake_result(
            request="Vergleiche die Versionen; was erwähnt das Begleitschreiben nicht?",
            lang="German", steps=[{"name": "matrix", "title": "Abweichungsmatrix",
                                   "status": "done", "sql": "SELECT 1", "rows": 9}],
            tables=[{"name": "Abweichungsmatrix", "table": "matrix", "origin": "plan",
                     "columns": ["Ziffer", "Stufe"],
                     "rows": [list(row) for row in zip(points, levels)]}])

        def reply(text):
            return json.dumps({"title": "Vertrag", "summary": "",
                               "sections": [{"heading": "", "text": "Sehr geehrte Frau Koch,"},
                                            {"heading": "", "text": text},
                                            {"heading": "", "text": "Mit freundlichen Grüßen"}]},
                              ensure_ascii=False)
        wrong = "Insgesamt wurden acht Ziffern geändert. Davon vier auf Stufe Rot."
        writer = ScriptedModel(NO_FINDINGS, reply(wrong),
                               reply("Insgesamt wurden neun Ziffern geändert. Davon vier auf "
                                     "Stufe Rot."))
        report = prose_task.finish(result, writer, SOURCES)
        self.assertIn('"acht Ziffern"', writer.calls[2]["user"])
        self.assertIn("neun Ziffern", report["sections"][1]["text"])
        # still wrong after the correction: the sentence goes, the right one stays
        report = prose_task.finish(dict(result), ScriptedModel(
            NO_FINDINGS, reply(wrong), reply(wrong)), SOURCES)
        self.assertEqual(report["sections"][1]["text"], "Davon vier auf Stufe Rot.")
        self.assertEqual(report["editor"]["count_claims"],
                         ["Insgesamt wurden acht Ziffern geändert."])

    def test_a_count_of_the_red_points_is_written_by_the_code(self):
        # AL14 (.69 DE 08): "Fünf … Rot" over four red points, the model asked again leaves
        # the number out; the one count the table gives is written, no second call
        points = ["1.4", "6.2", "6.3", "7.1", "11.2", "14.2", "2.1", "9.3", "13.1"]
        levels = ["Rot", "Gelb", "Gelb", "Rot", "Rot", "Rot", "Grün", "Grün", "Grün"]
        result = fake_result(
            request="Vergleiche die Versionen; was erwähnt das Begleitschreiben nicht?",
            lang="German", steps=[{"name": "matrix", "title": "Abweichungsmatrix",
                                   "status": "done", "sql": "SELECT 1", "rows": 9}],
            tables=[{"name": "Abweichungsmatrix", "table": "matrix", "origin": "plan",
                     "columns": ["Ziffer", "Ampelstufe"],
                     "rows": [list(row) for row in zip(points, levels)]}])
        text = "Davon sind fünf der neun Ziffern Rot: 1.4, 7.1, 11.2 und 14.2."
        writer = ScriptedModel(NO_FINDINGS, json.dumps(
            {"title": "Vertrag", "summary": "", "sections": [
                {"heading": "", "text": "Sehr geehrte Frau Koch,"},
                {"heading": "", "text": text},
                {"heading": "", "text": "Mit freundlichen Grüßen"}]}, ensure_ascii=False))
        report = prose_task.finish(result, writer, SOURCES)
        self.assertEqual(report["sections"][1]["text"],
                         "Davon sind 4 der neun Ziffern Rot: 1.4, 7.1, 11.2 und 14.2.")
        self.assertEqual(len(writer.calls), 2)
        self.assertEqual(report["editor"]["counts_fixed"], 1)

    def test_a_letter_written_while_another_step_failed_is_partial(self):
        result = cp5_result()
        report = prose_task.finish(result, ScriptedModel(NO_FINDINGS, LETTER_REPLY), SOURCES)
        self.assertEqual((result["status"], result["prose"]), ("partial", True))
        self.assertEqual((report["status"], report["status_line"]),
                         ("partial", task_report.phrase("status_partial", "hu")))
        # the letter stands for its step; the other failed step is still said
        self.assertEqual(report["not_computed_lines"],
                         ["Duplikált bejelentés gyanúja: nem készült el"])

    def test_a_letter_the_model_did_not_write_is_asked_again_without_the_tables(self):
        result = cp5_result(other_failed=False)
        writer = ScriptedModel(NO_FINDINGS, RuntimeError("model timeout"), LETTER_REPLY)
        report = prose_task.finish(result, writer, SOURCES)
        self.assertEqual(len(writer.calls), 3)
        self.assertIn("TABLES", writer.calls[1]["user"])
        self.assertNotIn("TABLES", writer.calls[2]["user"])
        self.assertEqual((result["status"], report["letter"]), ("done", True))
        self.assertEqual(report["sections"][2]["text"], "Üdvözlettel:\nHalvora Medikai Kft.")

    def test_without_any_letter_text_a_template_letter_says_it_is_one(self):
        result = cp5_result()
        writer = ScriptedModel(NO_FINDINGS, RuntimeError("model timeout"),
                               RuntimeError("model timeout"))
        report = prose_task.finish(result, writer, SOURCES, sender={
            "name": "Kovács Anna", "role": "minőségügyi vezető",
            "company": "Halvora Medikai Kft."})
        self.assertEqual((result["status"], result["prose"], result["error"]["code"]),
                         ("partial", True, "letter_template"))
        self.assertEqual(report["title"], "Levél (sablon – kiegészítendő)")
        self.assertEqual(report["status_line"],
                         task_report.phrase("status_letter_template", "hu"))
        self.assertEqual(report["stop_line"], task_report.phrase("stop_letter_template", "hu"))
        self.assertEqual([section["text"] for section in report["sections"][:4]],
                         ["Tisztelt Címzett!",
                          "Mellékelten megküldjük: \u201eHibakategória-statisztika\u201d.",
                          "Kérdés esetén keressenek bennünket bizalommal.",
                          "Üdvözlettel:\nKovács Anna\nminőségügyi vezető\n"
                          "Halvora Medikai Kft."])
        self.assertEqual(report["sections"][4]["tables"], ["t1"])
        self.assertEqual(report["not_computed_lines"],
                         ["Duplikált bejelentés gyanúja: nem készült el"])
        with zipfile.ZipFile(io.BytesIO(task_report.render_docx(report))) as package:
            body = package.read("word/document.xml").decode("utf-8")
        self.assertIn("kiegészítés és ellenőrzés után küldhető el", body)
        self.assertIn("Kovács Anna", body)
        self.assertIn("HK-KIJ", body)

    def test_a_template_without_a_known_sender_keeps_the_placeholders(self):
        for sender, closing in (
                (None, "Üdvözlettel:\n[aláíró]\n[cég]"),
                ({"name": "", "role": "vezető", "company": "Halvora Medikai Kft."},
                 "Üdvözlettel:\n[aláíró]\nHalvora Medikai Kft."),
                ({"name": "Kovács Anna", "role": "", "company": ""},
                 "Üdvözlettel:\nKovács Anna\n[cég]")):
            writer = ScriptedModel(NO_FINDINGS, RuntimeError("timeout"), RuntimeError("timeout"))
            report = prose_task.finish(cp5_result(), writer, SOURCES, sender=sender)
            self.assertEqual(report["sections"][3]["text"], closing, sender)


if __name__ == "__main__":
    unittest.main()
