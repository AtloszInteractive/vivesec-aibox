"""E32 S6 and S7: filling a sample Word document. The documents are written by
the tests (zipfile, and the synthetic cases of harness/template_set.py); the
model is a fake: these tests say nothing about a real model's marking or
filling."""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from xml.sax.saxutils import escape

import company_profile
import docx_template as dt
import ooxml_guard
import sample_fill
from xlsx_template_test import Model

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
import template_score  # noqa: E402
import template_set  # noqa: E402

W = ooxml_guard.W
WP = "application/vnd.openxmlformats-officedocument.wordprocessingml."
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
CONF = {"enabled": True, "max_rows": 5000}
MARK = "[KITÖLTENDŐ]"
SET = template_set.build_set()
COMPANY = {(group, field): value for group, fields in template_set.COMPANY.items()
           for field, value in fields.items()}


def run(text, props=""):
    return '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (
        "<w:rPr>%s</w:rPr>" % props if props else "", escape(text))


def para(*runs, style=None):
    ppr = '<w:pPr><w:pStyle w:val="%s"/></w:pPr>' % style if style else ""
    return "<w:p>%s%s</w:p>" % (ppr, "".join(runs))


def table(rows):
    def cell(value):
        return "<w:tc><w:tcPr><w:tcW w:w=\"3000\" w:type=\"dxa\"/></w:tcPr>%s</w:tc>" % (
            value if value.startswith("<w:p") else para(run(value)) if value else "<w:p/>")
    return "<w:tbl><w:tblPr/>%s</w:tbl>" % "".join(
        "<w:tr>%s</w:tr>" % "".join(cell(value) for value in row) for row in rows)


def document(body, header=None, attached=None):
    """A minimal Word package around a body (and a header part, an external
    attached template in its settings)."""
    rels = [("rId1", REL + "styles", "styles.xml")]
    types = [("word/document.xml", WP + "document.main+xml"), ("word/styles.xml", WP + "styles+xml")]
    sect = ""
    files = []
    if attached is not None:
        rels.append(("rId3", REL + "settings", "settings.xml"))
        types.append(("word/settings.xml", WP + "settings+xml"))
        files.append(("word/settings.xml", HEAD + (
            '<w:settings xmlns:w="%s" xmlns:r="%s"><w:attachedTemplate r:id="rId1"/>'
            '</w:settings>') % (W, REL[:-1])))
        files.append(("word/_rels/settings.xml.rels", _rels(
            [("rId1", REL + "attachedTemplate", attached + '" TargetMode="External')])))
    if header is not None:
        rels.append(("rId2", REL + "header", "header1.xml"))
        types.append(("word/header1.xml", WP + "header+xml"))
        sect = '<w:sectPr><w:headerReference w:type="default" r:id="rId2"/></w:sectPr>'
        files.append(("word/header1.xml", HEAD + '<w:hdr xmlns:w="%s">%s</w:hdr>' % (W, header)))
    files += [
        ("[Content_Types].xml", HEAD + (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>%s'
            '</Types>') % "".join('<Override PartName="/%s" ContentType="%s"/>' % t
                                  for t in types)),
        ("_rels/.rels", _rels([("rId1", REL + "officeDocument", "word/document.xml")])),
        ("word/_rels/document.xml.rels", _rels(rels)),
        ("word/styles.xml", template_set.DOCX_STYLES),
        ("word/document.xml", HEAD + (
            '<w:document xmlns:w="%s" xmlns:r="%s" xmlns:mc="http://schemas.openxmlformats.org/'
            'markup-compatibility/2006" xmlns:w14="http://schemas.microsoft.com/office/word/'
            '2010/wordml" mc:Ignorable="w14"><w:body>%s%s</w:body></w:document>')
            % (W, REL[:-1], body, sect))]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


def _rels(items):
    return HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/' \
        'relationships">%s</Relationships>' % "".join(
            '<Relationship Id="%s" Type="%s" Target="%s"/>' % item for item in items)


def parts(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {name: z.read(name).decode("utf-8") for name in z.namelist()}


def texts(raw):
    """The paragraphs' texts of a document as the harness scorer reads them."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return template_score.read_docx({n: z.read(n) for n in z.namelist()})["texts"]


def inputs(request="Töltsd ki", tables=(), texts_=(), params=None, company=None,
           lang="Hungarian"):
    result = {"request": request, "params": dict(params or {}), "parameters": [],
              "tables": list(tables), "lang": lang}
    return sample_fill.Inputs(result, None, list(texts_), request, lang, company=company)


def kpi_table(rows, name="Napi mutatók"):
    return {"name": name, "columns": ["Összes", "Kiszállítva", "Arány", "Tömeg"],
            "keys": ["total", "delivered", "rate", "weight"],
            "formats": ["integer", "integer", "percent:1", "integer"], "rows": rows}


def fill(raw, model, inp, conf=CONF):
    package = ooxml_guard.check(raw, "docx")
    plan, notices, controls, summary = dt.prepare(package, inp, model, conf)
    plan = json.loads(json.dumps(plan))
    return dt.write(package, plan, conf), plan, notices, controls, summary


def notice(notices, code):
    return next((n for n in notices if n["code"] == code), None)


# -- explicit slots ------------------------------------------------------------------------

SLOTS_BODY = (
    para(run("Ajánlat", ""), style="Heading1")
    + para(run("Dátum: {{da"), run("tum}}", "<w:b/>"))
    + para(run("Ügyfél: "), run("[ÜGYFÉL NEVE]", '<w:b/><w:color w:val="FF0000"/>'))
    + para(run("Megjegyzés: "), '<w:sdt><w:sdtPr><w:alias w:val="Megjegyzés"/><w:tag '
           'w:val="megjegyzes"/><w:showingPlcHdr/></w:sdtPr><w:sdtContent><w:r><w:rPr>'
           '<w:rStyle w:val="PlaceholderText"/><w:i/></w:rPr><w:t>Kattintson ide</w:t></w:r>'
           '</w:sdtContent></w:sdt>')
    + para(run("Hivatkozás: "), '<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:name '
           'w:val="Text1"/><w:textInput/></w:ffData></w:fldChar></w:r><w:r><w:instrText '
           'xml:space="preserve"> FORMTEXT </w:instrText></w:r><w:r><w:fldChar '
           'w:fldCharType="separate"/></w:r><w:r><w:rPr><w:u w:val="single"/></w:rPr>'
           '<w:t>\u2002\u2002\u2002\u2002\u2002</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/>'
           '</w:r>')
    + table([["Tétel", "Darab"], ["Raklap", ""]])
    + para(run("Aláírás: ______________"))
    + para(run("Kiállító: [KITÖLTENDŐ]")))


class SlotTest(unittest.TestCase):
    def raw(self):
        return document(SLOTS_BODY, header=para(run("Iktatószám: {{iktato}}")))

    def test_the_explicit_slots_are_found_with_their_labels(self):
        doc = dt.analyze(ooxml_guard.check(self.raw(), "docx"))
        found = [(slot.kind, slot.label, slot.old) for slot in doc.slots]
        self.assertEqual(found, [
            ("named", "datum", ""), ("placeholder", "Ügyfél", ""),
            ("control", "Megjegyzés", ""), ("form", "Hivatkozás", ""),
            ("cell", "Darab \u2013 Raklap", ""), ("blank", "Aláírás", ""),
            ("placeholder", "Kiállító", ""), ("named", "iktato", "")])
        self.assertEqual(dt.analyze(ooxml_guard.check(self.raw(), "docx")).fingerprint(),
                         doc.fingerprint())

    def test_a_template_is_filled_without_marking_and_keeps_its_formatting(self):
        reply = {"slots": {"s1": "2026. december 3.", "s2": "Duna Raklap Kft.",
                           "s3": "Sürgős szállítás", "s4": "AJ-77", "s5": {"param": "darab"},
                           "s6": None, "s7": None, "s8": "IK-5"}}
        model = Model(reply)
        out, plan, notices, controls, summary = fill(
            self.raw(), model, inputs("Ajánlat a Duna Raklap Kft. részére 2026. december 3-án, "
                                      "AJ-77, IK-5", params={"darab": 40}))
        self.assertEqual(len(model.calls), 1)
        self.assertTrue(model.calls[0][0].startswith("You fill a Word document"))
        ooxml_guard.check(out, "docx")
        xml = parts(out)["word/document.xml"]
        found = texts(out)
        for line in ("Dátum: 2026. december 3.", "Ügyfél: Duna Raklap Kft.",
                     "Megjegyzés: Sürgős szállítás", "Hivatkozás: AJ-77", "40",
                     "Aláírás: ______________", "Kiállító: " + MARK, "Iktatószám: IK-5"):
            self.assertIn(line, found)
        # The new text has the formatting of the first run it replaces.
        self.assertRegex(xml, r'<w:r><w:rPr><w:b/><w:color w:val="FF0000"/></w:rPr><w:t '
                              r'xml:space="preserve">Duna Raklap Kft\.</w:t></w:r>')
        self.assertRegex(xml, r'<w:r><w:t xml:space="preserve">2026\. december 3\.</w:t></w:r>')
        # A content control no longer shows its placeholder, in its own style.
        self.assertNotIn("showingPlcHdr", xml)
        self.assertNotIn("PlaceholderText", xml)
        self.assertIn('<w:u w:val="single"/></w:rPr><w:t xml:space="preserve">AJ-77', xml)
        self.assertIn('<w:highlight w:val="yellow"/></w:rPr><w:t xml:space="preserve">'
                      + MARK, xml)
        self.assertEqual(notice(notices, "slot_unfilled")["slots"], ["Kiállító"])
        self.assertEqual((summary["filled"], summary["unfilled"], summary["blanks_kept"]),
                         (6, 1, 1))
        self.assertEqual(controls[0]["status"], "passed")
        self.assertEqual(plan["slots"]["s5"]["source"], {"param": "darab"})

    def test_a_figure_from_nowhere_is_not_written(self):
        reply = {"slots": {"s1": "2026. december 9.", "s4": "Rendelés 4711"}}
        model = Model(reply)
        _, plan, notices, _, _ = fill(self.raw(), model, inputs("Ajánlat 2026. december 3."))
        self.assertEqual(len(model.calls), 2)
        self.assertIn("2026. december 9 come from nowhere", model.calls[1][1])
        self.assertIn("4711", model.calls[1][1])
        self.assertEqual((plan["slots"]["s1"], plan["slots"]["s4"]),
                         ({"unfilled": True}, {"unfilled": True}))
        self.assertIn("datum", notice(notices, "slot_unfilled")["slots"])

    def test_an_attached_template_is_told_and_never_written(self):
        target = "file:///C:/Users/anna/Templates/Arculat.dotx"
        raw = document(SLOTS_BODY, attached=target)
        record = sample_fill.prepare("/d/a.docx", raw, inputs(),
                                     Model({"slots": {"s1": None}}), CONF)
        self.assertEqual(record["status"], "filled")
        self.assertEqual(record["notices"][0], {"code": "attached_template_removed",
                                                "detail": target})
        out = sample_fill.write(record, raw, CONF)
        self.assertEqual(ooxml_guard.check(out, "docx").notices, [])
        self.assertNotIn("attachedTemplate", parts(out)["word/settings.xml"])

    def test_the_sample_must_be_the_one_planned_on(self):
        raw = self.raw()
        package = ooxml_guard.check(raw, "docx")
        plan = dt.prepare(package, inputs(), Model({"slots": {}}), CONF)[0]
        other = ooxml_guard.check(document(SLOTS_BODY + para(run("Új {{x}}"))), "docx")
        with self.assertRaises(dt.FillError) as caught:
            dt.write(other, plan, CONF)
        self.assertEqual(caught.exception.reason, "sample_changed")

    def test_a_cancelled_model_call_goes_up(self):
        class Cancelled(Exception):
            code = "cancelled"

        def model(*args, **kwargs):
            raise Cancelled()

        with self.assertRaises(Cancelled):
            sample_fill.prepare("/d/a.docx", self.raw(), inputs(), model, CONF)
        failed = sample_fill.prepare("/d/a.docx", self.raw(), inputs(), Model("nem JSON"),
                                     CONF)
        self.assertEqual(failed["notices"], [{"code": "template_fallback",
                                              "reason": "fill_failed"}])


# -- a filled sample: marking, repeats, the old values -----------------------------------

FILLED_BODY = (
    para(run("Heti szállítások"), style="Heading1")
    + para(run("Időszak: "), run("2026. november 23–29.", "<w:b/>"))
    + table([["Tétel", "Mennyiség"], ["Raklap", "120"], ["Doboz", "75"], ["Összesen", "195"]])
    + para(run("Ügyfél: Gamma Pékség Bt."))
    + para(run("A héten a Gamma Pékség Bt. rendelt a legtöbbet."))
    + para(run("Kapja: Gamma Pékség Bt."), style="Heading2")
    + para(run("Készítette: logisztika")))
WEEK = {"name": "Heti tételek", "columns": ["Tétel", "Mennyiség"], "keys": ["tetel", "db"],
        "formats": ["text", "integer"], "rows": [["Raklap", 1340], ["Doboz", 80],
                                                 ["Fólia", 12]]}


class FilledSampleTest(unittest.TestCase):
    def mark(self, **extra):
        return dict({"variable": ["f2", "f9", "f10"], "repeat": ["t1"]}, **extra)

    def run_fill(self, marking, filling, request="A 2026. december 1–6. heti szállítások",
                 sources=()):
        model = Model(marking, filling)
        result = fill(document(FILLED_BODY), model, inputs(request, [WEEK], sources))
        return model, result

    def test_the_marked_places_and_a_repeating_table_are_filled(self):
        filling = {"slots": {"f2": "2026. december 1–6.", "f8": "Összes: 1 432",
                             "f9": "Delta Szerviz Kft.",
                             "f10": "A héten a Delta Szerviz Kft. rendelt a legtöbbet."},
                   "repeats": {"t1": {"table": "t1", "columns": {"1": "tetel", "2": "db"}}}}
        model, (out, plan, notices, controls, summary) = self.run_fill(
            self.mark(), filling, sources=[("/d/jegyzet.txt", "Legtöbbet: Delta Szerviz Kft.")])
        system, user, _ = model.calls[0]
        self.assertTrue(system.startswith("You read a Word document filled for an earlier"))
        self.assertIn("Időszak: [f2]\u00ab2026. november 23–29.\u00bb", user)
        self.assertIn("TABLE t1", user)
        self.assertIn("data rows may repeat", user)
        self.assertIn("t1 table; columns: 1 \"Tétel\"; 2 \"Mennyiség\"", model.calls[1][1])
        found = texts(out)
        self.assertEqual(found[:2], ["Heti szállítások", "Időszak: 2026. december 1–6."])
        self.assertEqual(found[2:10], ["Tétel", "Mennyiség", "Raklap", "1\u00a0340", "Doboz",
                                       "80", "Fólia", "12"])
        # The total row is not a record: it stays (its old sum was not marked).
        self.assertEqual(found[10:12], ["Összesen", "195"])
        # The other places with the marked party's name are filled too (or marked).
        self.assertEqual(found[12:], ["Ügyfél: Delta Szerviz Kft.",
                                      "A héten a Delta Szerviz Kft. rendelt a legtöbbet.",
                                      "Kapja: " + MARK, "Készítette: logisztika"])
        self.assertEqual(summary["repeats"], {"t1": 3})
        self.assertEqual(summary["marked"], 4)
        self.assertEqual(notice(notices, "slot_unfilled")["slots"], ["Kapja"])
        xml = parts(out)["word/document.xml"]
        self.assertEqual(xml.count("<w:tr>"), 5)
        self.assertIn('<w:b/></w:rPr><w:t xml:space="preserve">2026. december 1–6.', xml)
        self.assertEqual(controls[0]["status"], "passed")
        self.assertNotIn("f8", plan["slots"])

    def test_an_old_value_never_stays(self):
        filling = {"slots": {"f2": "2026. november 23–29.", "f9": "Gamma Pékség Bt.",
                             "f10": "A héten megint a Gamma Pékség Bt. rendelt a legtöbbet."},
                   "repeats": {"t1": {"rows": [["Raklap", "1340"], ["Gamma Pékség Bt.", "80"]]}}}
        model, (out, plan, notices, controls, _) = self.run_fill(self.mark(), filling)
        found = texts(out)
        self.assertFalse(any("Gamma" in text or "november" in text for text in found), found)
        self.assertIn("Időszak: " + MARK, found)
        self.assertEqual(set(notice(notices, "old_value_removed")["slots"]),
                         {"Ügyfél", "Heti szállítások", "Tétel | Mennyiség"})
        self.assertEqual(controls[0]["status"], "corrected")
        # The date of the old period failed the date check before: asked again.
        self.assertEqual(len(model.calls), 3)

    def test_unknown_ids_are_corrected_and_an_empty_repeat_is_marked(self):
        model = Model({"variable": ["f99"], "repeat": ["t7"]}, {"variable": ["f2"],
                                                              "repeat": ["t1"]},
                      {"slots": {}, "repeats": {"t1": {"rows": []}}})
        out, plan, notices, _, _ = fill(document(FILLED_BODY), model,
                                        inputs("Heti szállítások", [WEEK]))
        self.assertIn("'f99' is not a place", model.calls[1][1])
        self.assertEqual(notice(notices, "repeat_empty")["repeats"], ["Tétel | Mennyiség"])
        self.assertIn(MARK, texts(out))

    def test_nothing_to_fill_falls_back(self):
        record = sample_fill.prepare("/d/a.docx", document(para(run("Állandó szöveg."))),
                                     inputs(), Model({"variable": [], "repeat": []}), CONF)
        self.assertEqual(record["notices"], [{"code": "template_fallback",
                                              "reason": "nothing_to_fill"}])
        too_many = dict(CONF, max_rows=2)
        filling = {"slots": {}, "repeats": {"t1": {"table": "t1", "columns": {"1": "tetel"}}}}
        package = ooxml_guard.check(document(FILLED_BODY), "docx")
        with self.assertRaises(dt.FillError) as caught:
            dt.prepare(package, inputs("x", [WEEK]), Model(self.mark(), filling), too_many)
        self.assertEqual(caught.exception.reason, "too_many_rows")


# -- a label/value table (B1) --------------------------------------------------------------

class KeyValueTest(unittest.TestCase):
    def analyze(self, rows):
        return dt.analyze(ooxml_guard.check(document(table(rows)), "docx"))

    def test_a_label_value_table_keeps_its_labels_and_names_its_values(self):
        doc = self.analyze([["Mutató", "Érték"], ["Bevétel", "1 200 Ft"], ["Árrés", "21%"],
                            ["Megjegyzés", ""]])
        table_ = doc.tables["t1"]
        self.assertEqual((table_.keyvalue, table_.repeatable), (True, False))
        self.assertIsNone(doc.repeat("t1"))
        self.assertEqual([(c.label, c.old) for c in doc.candidates],
                         [("Bevétel", "1 200 Ft"), ("Árrés", "21%")])
        self.assertEqual([(s.kind, s.label) for s in doc.slots], [("cell", "Megjegyzés")])
        self.assertIn("label | value: the labels of the first column stay",
                      dt.outline(doc, doc.candidates))
        # with more value columns the header names the column too
        doc = self.analyze([["KPI", "Q3", "Q4"], ["Bevétel", "1 100", "1 200"],
                            ["Árrés", "20%", "21%"]])
        self.assertEqual([c.label for c in doc.candidates],
                         ["Bevétel \u2013 Q3", "Bevétel \u2013 Q4", "Árrés \u2013 Q3",
                          "Árrés \u2013 Q4"])

    def test_other_tables_still_repeat(self):
        for rows in ([["Tétel", "Mennyiség"], ["Raklap", "120"], ["Doboz", "75"]],
                     [["Mutató", "Érték"], ["Raklap", "120"], ["Raklap", "75"]],
                     [["Mutató", "Érték"], ["2026. november 2.", "120"], ["Doboz", "75"]],
                     [["Mutató", "Érték"], ["Raklap", "120"]]):
            doc = self.analyze(rows)
            self.assertFalse(doc.tables["t1"].keyvalue, rows)
            self.assertTrue(doc.tables["t1"].repeatable, rows)

    def test_a_short_result_table_is_shown_whole(self):
        # the measurement's KPI rows as a label | value result: its 6th row was cut
        rows = [["Mutató %d" % n, n] for n in range(1, 7)]
        shown = sample_fill.EngineTable("t1", "Fő mutatók", "result", ["m", "e"], ["m", "e"],
                                        None, rows).describe()
        self.assertIn("('Mutató 6', 6)", shown)
        self.assertNotIn("more rows", shown)
        source = sample_fill.EngineTable("napi", "napi", "source", ["m", "e"], ["m", "e"], None,
                                         rows * 5).describe()
        self.assertIn("... 25 more rows", source)

    def test_a_bare_figure_takes_the_old_unit(self):
        for text, old, expected in (
                ("23\u00a0017", "22 089 kg", "23\u00a0017 kg"), ("95,5", "93,7%", "95,5%"),
                ("0,955", "93,7%", "0,955"), ("1 340", "€ 1 200", "€ 1 340"),
                ("3 990", "3 980 Ft/db", "3 990 Ft/db"), ("156", "142", "156"),
                ("156 db", "142 kg", "156 db"), ("2026", "2026. december 2.", "2026"),
                ("Q4", "12 kg", "Q4")):
            self.assertEqual(dt.with_unit(text, old), expected, (text, old))

    def test_the_planner_is_told_the_labels_never_the_values(self):
        spec = case("napi_jelentes")
        asks = dt.asks(ooxml_guard.check(SET["napi_jelentes/" + spec["sample"]], "docx"))
        self.assertEqual(asks, ['table under "Fő mutatók", a value per label: Összes rendelés; '
                                'Kiszállítva; Késésben; Reklamáció; Kiszállítási arány (%); '
                                'Szállított tömeg (kg)'])
        contract = case("szallitoi_szerzodes")
        self.assertEqual(sample_fill.asks(
            "/r/a.docx", SET["szallitoi_szerzodes/" + contract["sample"]], CONF), ["Kelt"])
        self.assertEqual(sample_fill.asks("/r/a.docx", b"not a zip", CONF), [])
        self.assertEqual(sample_fill.asks("/r/a.docx", SET["napi_jelentes/" + spec["sample"]],
                                          dict(CONF, enabled=False)), [])


class ShiftReportTest(unittest.TestCase):
    """R-M18 (the .34 test's Word sample): a header row of the owner's data, a label table
    with more value columns ("db", "fő"); the company profile has no fact in effect."""

    BODY = (para(run("Napi üzemi jelentés"), style="Heading1")
            + table([["Cégnév", "Készítette", "Dátum"],
                     ["Északi Fény Kft.", "Kovács Anna", "2026.11.22."]])
            + para(run("Műszakok"), style="Heading2")
            + table([["Műszak", "Délelőtt", "Délután"], ["Létszám", "12 fő", "11 fő"],
                     ["Kiszállított rendelés", "80 db", "76 db"]]))
    SHIFTS = {"name": "Műszakok", "columns": ["Műszak", "Létszám", "Rendelés"],
              "keys": ["muszak", "letszam", "rendeles"], "formats": None,
              "rows": [["de", 13, 84], ["du", 10, 70]]}

    def test_the_owner_stays_and_the_shift_labels_keep_their_units(self):
        raw = document(self.BODY)
        doc = dt.analyze(ooxml_guard.check(raw, "docx"))
        shifts = [t for t in doc.tables.values() if t.header[0] == "Műszak"][0]
        self.assertTrue(shifts.keyvalue and not shifts.repeatable)
        places = {slot.label: slot.id for slot in doc.candidates if slot.label}
        self.assertEqual(sorted(places), ["Cégnév", "Dátum", "Kiszállított rendelés – Délelőtt",
                                          "Kiszállított rendelés – Délután", "Készítette",
                                          "Létszám – Délelőtt", "Létszám – Délután"])
        cell = lambda col, row: {"table": "t1", "column": col, "row": row}  # noqa: E731
        model = Model({"variable": list(places.values()), "repeat": []}, {"slots": {
            places["Dátum"]: "2026.11.29.",
            places["Létszám – Délelőtt"]: cell("letszam", 1),
            places["Létszám – Délután"]: cell("letszam", 2),
            places["Kiszállított rendelés – Délelőtt"]: cell("rendeles", 1),
            places["Kiszállított rendelés – Délután"]: cell("rendeles", 2)}})
        out, plan, notices, _, _ = fill(raw, model, inputs(
            "Töltsd ki a 2026.11.29-i jelentést", tables=[self.SHIFTS]))
        written = texts(out)
        for kept in ("Északi Fény Kft.", "Kovács Anna", "Létszám", "Kiszállított rendelés",
                     "13 fő", "10 fő", "84 db", "70 db", "2026.11.29."):
            self.assertIn(kept, written)
        self.assertNotIn(MARK, written)
        self.assertNotIn(places["Cégnév"], model.calls[1][1].split("PLACES:")[1])
        self.assertEqual(notice(notices, "kept_from_sample")["slots"], ["Cégnév", "Készítette"])
        self.assertIsNone(notice(notices, "slot_unfilled"))
        asks = dt.asks(ooxml_guard.check(raw, "docx"))
        self.assertIn('table under "Műszakok", a value per label and column (Délelőtt | '
                      'Délután): Létszám (fő, a count or total: never an average); '
                      'Kiszállított rendelés (db, a count or total: never an average)', asks)

    def test_an_item_table_still_repeats(self):
        raw = document(table([["Tétel", "Mennyiség", "Ár"], ["Alma", "5 db", "100 Ft"],
                              ["Körte", "3 db", "80 Ft"]]))
        [items] = dt.analyze(ooxml_guard.check(raw, "docx")).tables.values()
        self.assertTrue(items.repeatable and not items.keyvalue)

    def test_a_two_party_document_keeps_naming_its_parties_by_the_sources(self):
        raw = document(para(run("Megrendelő: Alfa Bolt Kft.")) +
                       para(run("Szállító: Északi Fény Kft.")))
        doc = dt.analyze(ooxml_guard.check(raw, "docx"))
        self.assertFalse(any(dt.owner_place(doc, slot) for slot in doc.candidates))


# -- company data (S7) ---------------------------------------------------------------------

def facts(**levels):
    out = []
    for number, ((group, field), value) in enumerate(sorted(COMPANY.items())):
        out.append({"id": "%016x" % (number + 1), "group": group, "field": field, "label": "",
                    "value": value, "state": "effective",
                    "classification": levels.get(field, "public")})
    return out


def contract_body(own_role="Megrendelő", own_name=template_set.NAME, tax="29876543-2-41"):
    return (para(run("Keretszerződés"), style="Heading1")
            + para(run("%s: %s" % (own_role, own_name)))
            + para(run("Adószám: %s" % tax))
            + para(run("E-mail: [KITÖLTENDŐ]"))
            + para(run("Telefon: {{telefon}}"))
            + para(run("mint %s, valamint" % own_role))
            + para(run("Szállító: Duna Raklap Kft."))
            + para(run("E-mail: [KITÖLTENDŐ]"))
            + para(run("mint Szállító.")))


class CompanyTest(unittest.TestCase):
    def run_contract(self, body, company, reply=None):
        model = Model(reply or {"slots": {}})
        out, plan, notices, _, summary = fill(document(body), model,
                                              inputs("Szerződés", company=company))
        return model, out, plan, notices, summary

    def test_the_label_names_a_company_field(self):
        field = company_profile.label_field
        self.assertEqual(field("Adószám:"), ("legal", "tax_number"))
        self.assertEqual(field("E-MAIL"), ("contact", "email"))
        self.assertEqual(field("Steuernummer"), ("legal", "tax_number"))
        self.assertEqual(field("CVR-nr."), ("legal", "registry_number"))
        self.assertEqual(field("Képviseli"), ("legal", "representation"))
        self.assertIsNone(field("Közösségi adószám"))
        self.assertIsNone(field("Név"))

    def test_only_effective_facts_up_to_the_clearance(self):
        all_facts = facts(phone="confidential") + [
            {"id": "f" * 16, "group": "contact", "field": "website", "label": "", "value": "x",
             "state": "draft", "classification": "public"}]
        public = company_profile.document_facts(all_facts, 0)
        self.assertNotIn(("contact", "phone"), public)
        self.assertEqual(public[("contact", "website")], "https://eszakifeny.example")
        self.assertIn(("contact", "phone"), company_profile.document_facts(all_facts, 2))

    def test_only_the_own_partys_empty_fields_are_filled_from_the_profile(self):
        company = company_profile.document_facts(facts(phone="confidential"), 0)
        model, out, plan, notices, summary = self.run_contract(contract_body(), company)
        found = texts(out)
        self.assertEqual(found[3:5], ["E-mail: info@eszakifeny.example", "Telefon: " + MARK])
        self.assertEqual(found[7], "E-mail: " + MARK)
        # A field the sample fills stays as it is, whatever the profile says.
        self.assertEqual(found[2], "Adószám: 29876543-2-41")
        self.assertEqual(notice(notices, "company_filled"), {"code": "company_filled",
                                                             "fields": ["E-mail"]})
        self.assertEqual(summary["company"], [{"field": "contact.email", "label": "E-mail"}])
        self.assertEqual(plan["slots"]["s1"], {"text": "info@eszakifeny.example",
                                               "company": "contact.email"})
        # The profile's fields never go to the model.
        self.assertNotIn("s1 ", model.calls[0][1].split("PLACES:")[1])
        self.assertNotIn("info@", model.calls[0][1])

    def test_the_own_party_may_be_either_side(self):
        body = (para(run("Megrendelő: Duna Raklap Kft."))
                + para(run("E-mail: [KITÖLTENDŐ]"))
                + para(run("mint Megrendelő, valamint"))
                + para(run("Szállító: Északi Fény Kft."))
                + para(run("E-mail: [KITÖLTENDŐ]")))
        _, out, _, _, _ = self.run_contract(body, COMPANY)
        self.assertEqual(texts(out), ["Megrendelő: Duna Raklap Kft.", "E-mail: " + MARK,
                                      "mint Megrendelő, valamint", "Szállító: Északi Fény Kft.",
                                      "E-mail: info@eszakifeny.example"])

    def test_an_uncertain_party_gets_nothing_from_the_profile(self):
        for body in (contract_body(own_name="Ismeretlen Kft.", tax="11111111-1-11"),
                     contract_body() + para(run("Szállító: %s" % template_set.NAME))):
            _, out, _, notices, _ = self.run_contract(body, COMPANY)
            self.assertNotIn("info@eszakifeny.example", " ".join(texts(out)))
            self.assertEqual(notice(notices, "company_party_uncertain")["fields"],
                             ["E-mail", "telefon"])

    def test_a_one_party_document_takes_its_fields_by_label(self):
        body = para(run("Cégnév: [KITÖLTENDŐ]")) + para(run("Honlap: ______"))
        _, out, _, _, _ = self.run_contract(body, COMPANY)
        self.assertEqual(texts(out), ["Cégnév: " + template_set.NAME,
                                      "Honlap: https://eszakifeny.example"])

    def test_a_marked_place_holding_a_company_fact_stays(self):
        body = para(run("Szolgáltató: %s" % template_set.NAME)) + para(
            run("Időszak: 2026. november"))
        model = Model({"variable": ["f1", "f2"], "repeat": []},
                      {"slots": {"f2": "2026. december"}})
        out, plan, _, _, _ = fill(document(body), model,
                                  inputs("A 2026. december havi kimutatás", company=COMPANY))
        self.assertEqual(texts(out), ["Szolgáltató: " + template_set.NAME,
                                      "Időszak: 2026. december"])
        self.assertEqual(list(plan["slots"]), ["f2"])

    def test_the_chat_source_holds_the_visible_fields_only(self):
        source = company_profile.source_context(facts(phone="confidential"), 0, "Hungarian")
        self.assertEqual(source["origin"], "company-profile")
        self.assertIsNone(source["source_path"])
        lines = source["text"].splitlines()
        self.assertEqual(lines[0], "Cégprofil – adminisztrátor által jóváhagyva")
        self.assertIn("- Adószám: 29876543-2-41", lines)
        self.assertNotIn("+36", source["text"])
        self.assertIsNone(company_profile.source_context([], 4, "hu"))
        self.assertTrue(company_profile.source_context(facts(), 0, "de")["text"].startswith(
            "Firmenprofil"))


# -- names (S10) ---------------------------------------------------------------------------

NAMES_BODY = (
    para(run("Szállítói keretszerződés"), style="Heading1")
    + para(run("Megrendelő: " + template_set.NAME))
    + para(run("Szállító: Példa Csomagolástechnika Zrt."))
    + para(run("Kapcsolattartó: Szalai Judit"))
    + para(run("Megjegyzés: a Példa Csomagolástechnika Zrt. ajánlata alapján."))
    + table([["Megrendelő", "Szállító"], [template_set.NAME, "Példa Csomagolástechnika Zrt."],
             ["Kovács Anna ügyvezető", "Szalai Judit vezérigazgató"]]))
OFFER = ("/d/ajanlat.txt", "Ajánlat – Duna Raklap Kft.\nKépviseli: Horváth Béla ügyvezető\n"
                           "Kapcsolattartó: Horváth Béla")


class NameTest(unittest.TestCase):
    def run_names(self, filling):
        model = Model({"variable": ["f3", "f4", "f5"], "repeat": ["t1"]}, filling)
        return fill(document(NAMES_BODY), model,
                    inputs("Keretszerződés a Duna Raklap Kft.-vel", texts_=[OFFER],
                           company=COMPANY))

    def test_a_name_from_nowhere_is_never_written(self):
        filling = {"slots": {"f3": "Dunaújvárosi Raklapipari Kft.", "f4": "Horváth Béla",
                             "f5": "a Duna Pack Kft. ajánlata alapján."},
                   "repeats": {"t1": {"rows": [["Dunaújvárosi Raklapipari Kft.",
                                                "duna raklap kft"],
                                               ["Kovács Anna ügyvezető", "Kiss Péter"]]}}}
        out, plan, notices, controls, _ = self.run_names(filling)
        found = texts(out)
        self.assertFalse(any("Dunaújvárosi" in text or "Kiss" in text or "Pack" in text
                             for text in found), found)
        self.assertEqual(found[1:5], ["Megrendelő: " + template_set.NAME, "Szállító: " + MARK,
                                      "Kapcsolattartó: Horváth Béla", "Megjegyzés: " + MARK])
        # A name the offer holds goes in, in any case; the profile's own name and
        # representative too, though no source document holds them.
        self.assertEqual(plan["repeats"]["t1"]["rows"],
                         [[None, "duna raklap kft"], ["Kovács Anna ügyvezető", None]])
        self.assertEqual(notice(notices, "name_not_found")["slots"],
                         ["Szállító", "Megjegyzés", "Megrendelő | Szállító"])
        self.assertEqual(controls[0]["status"], "passed")

    def test_the_names_of_the_sources_and_the_profile_are_written(self):
        filling = {"slots": {"f3": "Duna Raklap Kft.", "f4": "Horváth Béla",
                             "f5": "A Duna Raklap Kft. ajánlata alapján."},
                   "repeats": {"t1": {"rows": [[template_set.NAME, "Duna Raklap Kft."],
                                               ["Kovács Anna ügyvezető",
                                                "Horváth Béla ügyvezető"]]}}}
        out, _, notices, _, _ = self.run_names(filling)
        self.assertIsNone(notice(notices, "name_not_found"))
        self.assertIsNone(notice(notices, "slot_unfilled"))
        found = texts(out)
        self.assertIn("Szállító: Duna Raklap Kft.", found)
        self.assertIn("Megjegyzés: A Duna Raklap Kft. ajánlata alapján.", found)
        self.assertEqual(found[-4:], [template_set.NAME, "Duna Raklap Kft.",
                                      "Kovács Anna ügyvezető", "Horváth Béla ügyvezető"])

    def test_what_a_name_is(self):
        for text in ("Gamma Pékség Bt.", "Kovács Anna ügyvezető", "dr. Szalai Judit",
                     "Nordic Freight A/S"):
            self.assertTrue(dt.is_name(text), text)
        for text in ("Szállítói keretszerződés", "2026. november 23–29.",
                     "A héten a Gamma Pékség Bt. rendelt a legtöbbet."):
            self.assertFalse(dt.is_name(text), text)
        self.assertTrue(dt.name_place("Aláíró neve"))
        self.assertTrue(dt.name_place("{{ugyfel_neve}}".strip("{}")))
        self.assertFalse(dt.name_place("Szállítási határidő"))
        self.assertEqual([" ".join(words + [form]) for words, form, _ in dt.company_names(
            "Az ajánlatot a Kovács és Társa Kft.-vel kötjük, nem a kft. vezetőjével.")],
            ["Kovács és Társa Kft"])


# -- the synthetic cases (harness/template_set.py), end to end ----------------------------

def case(case_id):
    return json.loads(SET["%s/case.json" % case_id].decode("utf-8"))


def score(case_id, content):
    with tempfile.TemporaryDirectory() as folder:
        template_set.generate(folder)
        path = os.path.join(folder, "out.docx")
        with open(path, "wb") as handle:
            handle.write(content)
        return template_score.score(os.path.join(folder, case_id), path)


def end_to_end(case_id, marking, filling, tables=(), company=None):
    spec = case(case_id)
    raw = SET["%s/%s" % (case_id, spec["sample"])]
    notes = [(path, SET["%s/%s" % (case_id, path)].decode("utf-8")) for path in spec["data"]
             if path.endswith(".txt")]
    model = Model(marking, filling)
    record = sample_fill.prepare("/r/" + spec["sample"], raw,
                                 inputs(spec["prompt"], tables, notes, company=company),
                                 model, CONF)
    record = json.loads(json.dumps(record))
    return record, sample_fill.write(record, raw, CONF), model


class SyntheticCaseTest(unittest.TestCase):
    def check_clean(self, case_id, content, record):
        result = score(case_id, content)
        self.assertTrue(template_score.clean(result), template_score.summary_line(result))
        self.assertEqual(result["placeholders"], 0, texts(content))
        self.assertEqual(record["status"], "filled")
        self.assertEqual(record["controls"][0]["status"], "passed")
        return result

    def test_the_daily_report_keeps_the_sample_and_its_length(self):
        kpis = case("napi_jelentes")["kpis"]
        engine = {"name": "Napi mutatók",
                  "columns": ["Összes rendelés", "Kiszállítva", "Késésben", "Reklamáció",
                              "Kiszállítási arány", "Tömeg (kg)"],
                  "keys": ["total", "delivered", "late", "complaints", "rate", "weight"],
                  "formats": ["integer"] * 4 + ["percent:1", "integer"],
                  "rows": [[kpis["total"], kpis["delivered"], kpis["late"], kpis["complaints"],
                            kpis["delivered"] / kpis["total"], kpis["weight_kg"]]]}
        note = SET["napi_jelentes/adat/jegyzet_2026-12-03.txt"].decode("utf-8").strip()

        def cell(column):
            return {"table": "t1", "column": column, "row": 1}

        marking = {"variable": ["f2", "f6", "f8", "f10", "f12", "f14", "f16", "f18"],
                   "repeat": []}
        filling = {"slots": {"f2": "2026. december 3.", "f6": cell("total"),
                             "f8": cell("delivered"), "f10": cell("late"),
                             "f12": cell("complaints"), "f14": cell("rate"),
                             "f16": "%s kg" % template_set.hu_int(kpis["weight_kg"]),
                             "f18": note}}
        record, content, model = end_to_end("napi_jelentes", marking, filling, [engine])
        result = self.check_clean("napi_jelentes", content, record)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(record["summary"]["filled"], 8)
        # One page in, one page out: the same blocks, the same table.
        self.assertEqual(result["blocks"]["output"], result["blocks"]["sample"])
        self.assertEqual(parts(content)["word/document.xml"].count("<w:tr>"), 7)
        self.assertIn("%s kg" % template_set.hu_int(kpis["weight_kg"]), texts(content))

    def test_the_daily_reports_kpi_table_keeps_its_labels(self):
        """The measurement's run (B1): the model took the label/value table for a
        repeating one and gave labelled rows; the labels were old cells, so they went."""
        kpis = case("napi_jelentes")["kpis"]
        engine = {"name": "Napi összesítés",
                  "columns": ["total_orders", "delivered", "late", "complaints", "rate",
                              "total_weight_kg"],
                  "keys": ["total_orders", "delivered", "late", "complaints", "rate",
                           "total_weight_kg"],
                  "formats": ["integer"] * 4 + ["percent:1", "integer"],
                  "rows": [[kpis["total"], kpis["delivered"], kpis["late"], kpis["complaints"],
                            kpis["delivered"] / kpis["total"], kpis["weight_kg"]]]}
        note = SET["napi_jelentes/adat/jegyzet_2026-12-03.txt"].decode("utf-8").strip()
        places = ["f2", "f6", "f8", "f10", "f12", "f14", "f16", "f18"]
        as_repeat = {"variable": ["f2", "f18"], "repeat": ["t1"]}
        marking = {"variable": places, "repeat": []}
        filling = {"slots": dict({"f2": "2026. december 3.", "f18": note}, **{
            place: {"table": "t1", "column": column, "row": 1} for place, column in zip(
                places[1:-1], engine["keys"])})}
        spec = case("napi_jelentes")
        raw = SET["napi_jelentes/%s" % spec["sample"]]
        model = Model(as_repeat, marking, filling)
        record = sample_fill.prepare("/r/" + spec["sample"], raw, inputs(
            spec["prompt"], [engine], [("/r/jegyzet.txt", note)]), model, CONF)
        record = json.loads(json.dumps(record))
        content = sample_fill.write(record, raw, CONF)
        self.check_clean("napi_jelentes", content, record)
        self.assertNotIn("[f5]", model.calls[0][1])
        self.assertIn("'t1' is not a table or list that may repeat", model.calls[1][1])
        prompt = model.calls[2][1]
        self.assertIn('f12 "Reklamáció" in "Fő mutatók": old value \u00ab2\u00bb', prompt)
        self.assertIn('f16 "Szállított tömeg" in "Fő mutatók"', prompt)
        self.assertNotIn("REPEATING", prompt)
        found = texts(content)
        rows = found[found.index("Mutató"):found.index("Megjegyzés")]
        # a bare engine figure takes the unit of the place's old figure
        self.assertEqual(rows, ["Mutató", "Érték", "Összes rendelés", "156", "Kiszállítva",
                                "149", "Késésben", "4", "Reklamáció", "3",
                                "Kiszállítási arány", "95,5%", "Szállított tömeg",
                                "%s kg" % template_set.hu_int(kpis["weight_kg"]).replace(
                                    " ", "\u00a0")])

    def test_the_minutes_repeat_the_agenda_and_the_decisions(self):
        marking = {"variable": ["f3", "f5", "f18"], "repeat": ["L1", "t1"]}
        filling = {"slots": {"f3": "2026. december 3., 10:00",
                             "f5": "Kovács Anna ügyvezető, Tóth Gergely, Nagy Eszter, "
                                   "Fekete Márton",
                             "f18": "2026. december 17."},
                   "repeats": {
                       "L1": {"items": ["A decemberi csúcsidőszak beosztása",
                                        "A 2-es rámpa karbantartása",
                                        "Ügyfél-elégedettségi felmérés"]},
                       "t1": {"rows": [
                           ["1/2026", "Decemberben szombatonként is két műszak dolgozik.",
                            "Tóth Gergely", "2026. december 6."],
                           ["2/2026", "A 2-es rámpa karbantartását december 14-én végezzük el.",
                            "Nagy Eszter", "2026. december 14."],
                           ["3/2026", "Az elégedettségi felmérést januárban küldjük ki.",
                            "Kovács Anna", "2027. január 15."]]}}}
        record, content, _ = end_to_end("jegyzokonyv", marking, filling)
        self.check_clean("jegyzokonyv", content, record)
        found = texts(content)
        self.assertIn("1. A decemberi csúcsidőszak beosztása", found)
        self.assertIn("3. Ügyfél-elégedettségi felmérés", found)
        self.assertEqual(record["summary"]["repeats"], {"L1": 3, "t1": 3})

    def test_the_contract_keeps_its_own_party_and_takes_the_rest_from_the_profile(self):
        offer = "Duna Raklap Kft."
        marking = {"variable": ["f9", "f10", "f11", "f12", "f13", "f18", "f21", "f25"],
                   "repeat": []}
        filling = {"slots": {
            "f9": offer, "f10": "2400 Dunaújváros, Gyár utca 5.", "f11": "07-09-112233",
            "f12": "21234567-2-07", "f13": "Horváth Béla ügyvezető",
            "f18": "Az EUR-raklap egységára 3 980 Ft/db + ÁFA.",
            "f21": "A Szállító a megrendelést annak visszaigazolásától számított 3 "
                   "munkanapon belül teljesíti.",
            "f25": "A szerződés 2027. január 1. napján lép hatályba, és határozatlan időre "
                   "szól.",
            "f27": offer, "f29": "Horváth Béla ügyvezető"}}
        record, content, model = end_to_end("szallitoi_szerzodes", marking, filling,
                                            company=COMPANY)
        self.check_clean("szallitoi_szerzodes", content, record)
        # The supplier's old name in the signature table was marked by the code.
        self.assertIn("f27", model.calls[1][1].split("PLACES:")[1])
        self.assertEqual(sample_fill.view(record)["summary"]["company"],
                         [{"field": "contact.email", "label": "E-mail"},
                          {"field": "contact.phone", "label": "Telefon"}])
        self.assertIn({"code": "company_filled", "fields": ["E-mail", "Telefon"]},
                      record["notices"])
        self.assertIn("A késedelmi kötbér mértéke", " ".join(texts(content)))

    def test_the_contract_without_a_profile_leaves_its_own_fields_to_fill(self):
        record, content, _ = end_to_end("szallitoi_szerzodes", {"variable": [], "repeat": []},
                                        {"slots": {}})
        self.assertEqual(texts(content).count("E-mail: " + MARK), 1)
        self.assertEqual(notice(record["notices"], "slot_unfilled")["slots"],
                         ["E-mail", "Telefon"])


if __name__ == "__main__":
    unittest.main()
