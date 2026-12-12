import json
import os
import unittest
from unittest import mock

import letter_findings
import prose_task
import task_report
from office_agent_test import ScriptedModel
from task_report_test import fake_result

REQUEST = "Írj rövid kísérőlevelet a cégünk nevében a heti reklamációs listához."
SOURCES = [
    ("/d/reklamaciok.csv",
     "id;termek;sorozatszam\nRK-2027-0031;AX-100;AX27-5501\nRK-2027-0032;AX-200;AX27-7702\n"
     "RK-2027-0035;AX-200;AX27-7705\nRK-2027-0036;AX-100;AX27-5599"),
    ("/d/sorozatszamok.csv", "sorozatszam;termek\nAX27-5501;AX-100\nAX27-7702;AX-200\n"
                             "AX27-7705;AX-200"),
    ("/d/intezkedesek.md", "| Intézkedés | Hatókör | Határidő |\n|---|---|---|\n"
                           "| INT-2027-002 | AX-100 | 2027-03-31 |"),
]
SERIAL = {"kind": "wrong", "statement": "Az RK-2027-0036 reklamáció AX27-5599 sorozatszáma "
                                        "nem szerepel a sorozatszám-listában.",
          "ids": ["RK-2027-0036", "AX27-5599"]}
SCOPE = {"kind": "not_covered", "statement": "Az INT-2027-002 hatóköre csak AX-100, így az "
                                             "AX-200 reklamációkat (RK-2027-0032, RK-2027-0035) "
                                             "nem fedi le.",
         "ids": ["INT-2027-002", "AX-200", "RK-2027-0032", "RK-2027-0035"]}
INVENTED = {"kind": "missing", "statement": "Az RK-2027-0099 hiányzik.", "ids": ["RK-2027-0099"]}
# the sources without the wrong serial number the code finds itself (39/4)
CLEAN = [(SOURCES[0][0], SOURCES[0][1].replace("\nRK-2027-0036;AX-100;AX27-5599", ""))] + \
    SOURCES[1:]


def task_result(**extra):
    """A task with no tables nor controls of its own: only the letter's control."""
    values = {"request": REQUEST, "recipes": [], "controls": [], "tables": [], "steps": []}
    values.update(extra)
    return fake_result(**values)


def findings_reply(*items):
    return json.dumps({"findings": list(items)}, ensure_ascii=False)


def letter_reply(*paragraphs):
    return json.dumps({
        "title": "Heti reklamációs lista", "summary": "Kísérőlevél a listához.",
        "sections": [{"heading": "", "text": "Tisztelt Minőségügy!"}] +
                    [{"heading": "", "text": text} for text in paragraphs] +
                    [{"heading": "", "text": "Üdvözlettel:\nPélda Kft."}]}, ensure_ascii=False)


PLAIN = "Mellékelten küldjük a heti reklamációs listát."
WITH_SERIAL = "Az RK-2027-0036 reklamáció AX27-5599 sorozatszáma nem szerepel a listában."


class FindingsTest(unittest.TestCase):
    def finish(self, *replies, sources=SOURCES):
        writer = ScriptedModel(*replies)
        result = task_result()
        return result, prose_task.finish(result, writer, sources), writer

    def test_a_left_out_finding_is_asked_for_again_then_added_by_the_code(self):
        result, report, writer = self.finish(
            findings_reply(SERIAL, SCOPE, INVENTED), letter_reply(PLAIN),
            letter_reply(PLAIN, WITH_SERIAL))
        self.assertEqual(writer.calls[0]["sampling"], {"temperature": 0})
        self.assertIn("FINDINGS", writer.calls[1]["user"])
        self.assertIn("AX27-5599", writer.calls[1]["user"])
        # the invented finding names no identifier of the sources: dropped
        self.assertNotIn("RK-2027-0099", writer.calls[1]["user"])
        self.assertIn("leaves out these findings", writer.calls[2]["user"])
        self.assertIn("INT-2027-002", writer.calls[2]["user"])
        texts = [section["text"] for section in report["sections"]]
        self.assertEqual(texts[2], WITH_SERIAL)
        self.assertTrue(texts[3].startswith("Felhívjuk a figyelmét a következőkre is: Az "
                                            "INT-2027-002 hatóköre csak AX-100"))
        self.assertEqual(texts[-1], "Üdvözlettel:\nPélda Kft.")
        self.assertEqual((result["status"], report["status"]), ("done", "done"))
        self.assertEqual(report["findings"]["missing"], [])
        self.assertEqual([(c["status"], c["rows"]) for c in report["controls"]],
                         [("passed", None)])
        self.assertIn("2 ellenőrizve", report["controls"][0]["rule"])
        self.assertTrue(any("pótolta" in note and "INT-2027-002" in note
                            for note in report["assumptions"]))

    def test_a_letter_stating_every_finding_needs_no_correction(self):
        short = "Az INT-2027-002 csak az AX-100-at fedi, az AX-200 reklamációkat " \
                "(RK-2027-0032, 0035) nem."
        result, report, writer = self.finish(findings_reply(SERIAL, SCOPE),
                                             letter_reply(WITH_SERIAL, short))
        self.assertEqual(len(writer.calls), 2)
        self.assertEqual(result["status"], "done")
        self.assertEqual(report["controls"][0]["status"], "passed")
        self.assertFalse(any(section.get("findings_added") for section in report["sections"]))

    def test_mark_flags_the_letter_partial_without_adding_text(self):
        with mock.patch.dict(os.environ, {"ADAPTER_LETTER_FINDINGS": "mark"}):
            result, report, writer = self.finish(
                findings_reply(SERIAL, SCOPE), letter_reply(PLAIN),
                letter_reply(PLAIN, WITH_SERIAL))
        self.assertEqual(len(report["sections"]), 4)
        self.assertEqual((result["status"], report["status"]), ("partial", "partial"))
        self.assertEqual(report["status_line"], task_report.phrase("status_partial", "hu"))
        self.assertEqual((report["controls"][0]["status"], report["controls"][0]["rows"]),
                         ("failed", 1))
        self.assertTrue(any("nem tartalmazza" in note and "INT-2027-002" in note
                            for note in report["assumptions"]))

    def test_a_statement_with_a_number_the_sources_lack_is_not_added(self):
        wrong = dict(SCOPE, statement=SCOPE["statement"] + " Ez 4321 darabot érint.")
        bad = dict(SCOPE, statement="Az INT-2027-002 2027-05-31-ig nem fedi az AX-200 "
                                    "RK-2027-0032, RK-2027-0035 reklamációit, 4321 darabot.")
        for finding, added in ((wrong, True), (bad, False)):
            result, report, _ = self.finish(findings_reply(finding), letter_reply(PLAIN),
                                            letter_reply(PLAIN), sources=CLEAN)
            text = "\n".join(section["text"] for section in report["sections"])
            self.assertNotIn("4321", text)
            self.assertEqual(result["status"], "done" if added else "partial", finding)

    def test_off_makes_no_list_and_no_control(self):
        with mock.patch.dict(os.environ, {"ADAPTER_LETTER_FINDINGS": "off"}):
            result, report, writer = self.finish(letter_reply(PLAIN))
        self.assertEqual(len(writer.calls), 1)
        self.assertNotIn("FINDINGS", writer.calls[0]["user"])
        self.assertEqual((result["status"], report["controls"]), ("done", []))
        self.assertNotIn("findings", report)

    def test_a_failed_list_skips_the_control_and_the_letter_is_written(self):
        result, report, _ = self.finish(RuntimeError("timeout"), letter_reply(PLAIN),
                                        sources=CLEAN)
        self.assertEqual(result["status"], "done")
        self.assertEqual(report["controls"][0]["status"], "skipped")
        self.assertIn("timeout", report["findings"]["error"])

    def test_a_source_problem_the_model_missed_is_asked_for_then_flagged_to_check(self):
        # 39/4 (.56 CP-5: PN-2026-0418 left out, the control "passed (4 checked)")
        result, report, writer = self.finish(
            findings_reply(SCOPE), letter_reply(PLAIN, SCOPE["statement"]),
            letter_reply(PLAIN, SCOPE["statement"]))
        self.assertIn("FINDINGS", writer.calls[1]["user"])
        self.assertIn("RK-2027-0036", writer.calls[1]["user"])
        self.assertIn("AX27-5599", writer.calls[2]["user"])
        self.assertEqual([finding["origin"] for finding in report["findings"]["items"]],
                         ["model", "source"])
        # a statement the code worded is never pasted into the letter
        self.assertFalse(any(section.get("findings_added") for section in report["sections"]))
        self.assertEqual((result["status"], report["status"]), ("partial", "partial"))
        self.assertEqual((report["controls"][0]["status"], report["controls"][0]["rows"]),
                         ("failed", 1))
        self.assertIn("2 ellenőrizve", report["controls"][0]["rule"])
        self.assertTrue(any(note.startswith("Ellenőrizendő:") and "RK-2027-0036" in note
                            for note in report["assumptions"]))

    def test_a_source_problem_the_letter_states_passes(self):
        result, report, writer = self.finish(findings_reply(), letter_reply(WITH_SERIAL))
        self.assertEqual(len(writer.calls), 2)
        self.assertEqual((result["status"], report["controls"][0]["status"]),
                         ("done", "passed"))

    def test_the_template_letter_carries_the_findings(self):
        result, report, _ = self.finish(findings_reply(SERIAL), RuntimeError("t"))
        self.assertEqual(result["error"]["code"], "letter_template")
        self.assertIn("AX27-5599", report["sections"][2]["text"])
        self.assertEqual(report["controls"][0]["status"], "passed")

    def test_an_unknown_mode_is_mark(self):
        with mock.patch.dict(os.environ, {"ADAPTER_LETTER_FINDINGS": "maybe"}):
            self.assertEqual(letter_findings.mode(), "mark")


class TableFindingsTest(unittest.TestCase):
    def test_the_problem_rows_of_the_tables_are_findings_keyed_by_their_ids(self):
        result = task_result(tables=[{
            "name": "Adatminőség", "table": "dq", "origin": "plan",
            "columns": ["Reklamáció", "Sorozatszám", "Állapot"],
            "rows": [["RK-2027-0036", "AX27-5599", "Hibás sorozatszám"],
                     ["RK-2027-0031", "AX27-5501", "Nincs eltérés"],
                     ["RK-2027-0032", "AX27-7702", "rendben"],
                     ["", "", "hiányzó adat"]]}])
        found = letter_findings.table_findings(result)
        self.assertEqual([finding["keys"] for finding in found],
                         [["RK-2027-0036", "AX27-5599"]])
        self.assertIn("Állapot: Hibás sorozatszám", found[0]["statement"])
        # a table row the model's list already names is not listed twice
        model = ScriptedModel(findings_reply(SERIAL))
        both, error = letter_findings.collect(result, SOURCES, model, "Hungarian", "x")
        self.assertEqual(([finding["origin"] for finding in both], error), (["model"], None))

    def test_a_table_finding_left_out_is_flagged_not_pasted(self):
        result = task_result(tables=[{
            "name": "Adatminőség", "table": "dq", "origin": "plan",
            "columns": ["Reklamáció", "Állapot"], "rows": [["RK-2027-0036", "hiányzik"]]}])
        writer = ScriptedModel(findings_reply(), letter_reply(PLAIN), letter_reply(PLAIN))
        report = prose_task.finish(result, writer, SOURCES)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(any(section.get("findings_added") for section in report["sections"]))


class WrittenTest(unittest.TestCase):
    def test_an_identifier_may_be_shortened_or_listed_after_its_prefix(self):
        finding = {"keys": ["RK-2027-0032", "RK-2027-0035", "INT-2027-002"]}
        for text, expected in (
                ("RK-2027-0032, RK-2027-0035 és INT-2027-002", True),
                ("az RK-0032 és RK-0035 panaszokat az INT-002 nem fedi", True),
                ("az RK-2027-0032, 0035 panaszokat az INT–2027–002 nem fedi", True),
                ("RK-2027-00321, RK-2027-0035, INT-2027-002", False),
                ("RK-2027-0035 és INT-2027-002", False)):
            self.assertEqual(letter_findings.covered(finding, text), expected, text)
        # an identifier ending in a letter takes a Hungarian ending
        self.assertTrue(letter_findings.covered({"keys": ["AX-200"]}, "az AX-200-as sorozat"))
        self.assertFalse(letter_findings.covered({"keys": ["AX-200"]}, "az AX-2001 sorozat"))

    def test_a_finding_is_stated_in_one_sentence_or_the_next(self):
        # 39/4 (.56 CP-5): the CAPA in one paragraph, the product it leaves out in another
        finding = {"keys": ["CAPA-2026-007", "HV-IP300"]}
        far = [{"text": "A CAPA-2026-007 határideje 2026. 12. 15. Ezt követjük."},
               {"text": "Köszönjük."}, {"text": "A HV-IP300 panaszai külön listán vannak."}]
        near = [{"text": "A CAPA-2026-007 hatóköre csak a HV-IP200. A HV-IP300 panaszait "
                         "nem fedi le."}, {"text": "Köszönjük."}]
        self.assertEqual(letter_findings.missing([finding], far), [finding])
        self.assertEqual(letter_findings.missing([finding], near), [])
        # a date's full stops or a list of numbers end no sentence
        listed = [{"text": "A 2026. 11. 11. napon a PN-2026-0409, 0415 panasz azonos."}]
        self.assertEqual(letter_findings.missing(
            [{"keys": ["PN-2026-0409", "PN-2026-0415"]}], listed), [])

    def test_the_subject_of_the_letter_is_written_once_not_in_every_sentence(self):
        # 48/7 (AH5): the contract number is on every finding but stated in the subject line
        sections = [{"text": "Tárgy: SZ-ZL-2025-04 változatai.\nAz 1.4 pontban a Díj szűkült. "
                             "A 7.1 pontban a felelősség 3 havi Díjra csökkent. A 9.2 pontban "
                             "a felmondási idő 180 nap."}]
        findings = [{"keys": ["SZ-ZL-2025-04", point]} for point in ("1.4", "7.1", "9.2")]
        self.assertEqual(letter_findings.missing(findings, sections), [])
        # a real gap is still reported, and so is a letter that never writes the subject
        gap = findings + [{"keys": ["SZ-ZL-2025-04", "14.2"]}]
        self.assertEqual(letter_findings.missing(gap, sections), [gap[3]])
        self.assertEqual(len(letter_findings.missing(
            findings, [{"text": sections[0]["text"].replace("SZ-ZL-2025-04", "x")}])), 3)
        # two findings share nothing: every key is still held to its sentence
        two = [{"keys": ["SZ-ZL-2025-04", "7.1"]}, {"keys": ["SZ-ZL-2025-04", "9.2"]}]
        self.assertEqual(letter_findings.missing(two, sections), two)


if __name__ == "__main__":
    unittest.main()
