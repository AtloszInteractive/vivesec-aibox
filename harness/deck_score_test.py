"""deck_score.py on decks built for the purpose: each check flags what it should and
nothing else. They say nothing about a real model's decks."""
import io
import os
import tempfile
import unittest
import zipfile

import deck_score as ds
import deck_set
import template_score
import template_set as ts

SET = tempfile.mkdtemp(prefix="deck_score_test_")
deck_set.generate(SET)

CHART = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="9" name="Chart"/><p:cNvGraphicFramePr/>'
         '<p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="0" y="0"/><a:ext cx="1" cy="1"/>'
         '</p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/'
         '2006/chart"/></a:graphic></p:graphicFrame>')


def card(lines):
    paras = "".join("<a:p><a:r><a:t>%s</a:t></a:r></a:p>" % t for t in lines)
    return ('<p:sp><p:nvSpPr><p:cNvPr id="20" name="Card"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:spPr/><p:txBody><a:bodyPr/>%s</p:txBody></p:sp>' % paras)


def deck(slides, chart_on=(), shapes=None):
    """A .pptx of template_set's slides; a native chart frame on the slides `chart_on`,
    the XML `shapes` {slide number: xml} added."""
    data = ts.pptx(slides, "Test")
    extra = {n: CHART for n in chart_on}
    for n, xml in (shapes or {}).items():
        extra[n] = extra.get(n, "") + xml
    if not extra:
        return data
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name in src.namelist():
            body = src.read(name)
            for n, xml in extra.items():
                if name == "ppt/slides/slide%d.xml" % n:
                    body = body.replace(b"</p:spTree>", xml.encode() + b"</p:spTree>")
            out.writestr(name, body)
    return buf.getvalue()


def chart_xml(kind, series, categories):
    def strs(values):
        return "".join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (i, v) for i, v in enumerate(values))
    sers = "".join('<c:ser><c:tx><c:strRef><c:strCache>%s</c:strCache></c:strRef></c:tx>'
                   '<c:cat><c:strRef><c:strCache>%s</c:strCache></c:strRef></c:cat></c:ser>'
                   % (strs([s]), strs(categories)) for s in series)
    return ('<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            '<c:chart><c:plotArea><c:%sChart>%s</c:%sChart></c:plotArea></c:chart>'
            '</c:chartSpace>' % (kind, sers, kind))


def with_charts(data, charts):
    """`data` with a chart part {slide number: chart xml} related to the slides."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name in src.namelist():
            body = src.read(name)
            for n in charts:
                if name == "ppt/slides/_rels/slide%d.xml.rels" % n:
                    body = body.replace(
                        b"</Relationships>",
                        b'<Relationship Id="rIdC9" Type="http://schemas.openxmlformats.org/'
                        b'officeDocument/2006/relationships/chart" Target="../charts/chart%d.xml"/>'
                        b"</Relationships>" % n)
            out.writestr(name, body)
        for n, xml in charts.items():
            out.writestr("ppt/charts/chart%d.xml" % n, xml)
    return buf.getvalue()


def case(case_id):
    return template_score.load_case(os.path.join(SET, case_id))


def known(case_id):
    return ds.source_words(os.path.join(SET, case_id), case(case_id))


COVER = {"layout": "title", "title": "Q4 2026 értékesítés", "lines": ["Északi Fény Kft."]}


class ReadAndScoreTest(unittest.TestCase):
    def test_a_good_deck_has_no_problem(self):
        data = deck([COVER,
                     {"layout": "content", "title": "Észak-Alföld vezet",
                      "lines": ["Összesen 1939 millió Ft árbevétel", "Legerősebb régió az Észak-Alföld"]},
                     {"layout": "titleOnly", "title": "Havi bontás", "table": [["Régió", "Okt"],
                                                                                ["Budapest", "87"]]},
                     {"layout": "titleOnly", "title": "Régiók összesen"},
                     {"layout": "content", "title": "Következő lépések",
                      "lines": ["A decemberi csúcs okainak elemzése régiónként"]}], chart_on=[4])
        result = ds.score(case("hu_tabla_terv"), data, known=known("hu_tabla_terv"))
        self.assertEqual((result["slides"], result["charts"], result["tables"]), (5, 1, 1))
        self.assertEqual(ds.problems(result), [])
        self.assertEqual(ds.grade(result), 5)

    def test_each_problem_is_flagged_once(self):
        crowded = ["Ez a pont %d elég hosszú ahhoz hogy számítson" % n for n in range(8)]
        data = deck([COVER,
                     {"layout": "content", "title": "Összefoglaló", "lines": crowded},
                     {"layout": "titleOnly", "title": "Üres dia"},
                     {"layout": "content", "title": "Összefoglaló",
                      "lines": ["A regio oszlop constantly nő [KITÖLTENDŐ] értékkel"]}])
        result = ds.score(case("hu_tabla_terv"), data, known=known("hu_tabla_terv"))
        self.assertEqual(result["crowded"], [2])
        self.assertEqual(result["empty"], [3])
        self.assertEqual(result["duplicate_titles"], [[2, 4]])
        self.assertEqual(result["foreign"], ["constantly"])
        self.assertEqual(result["raw_columns"], ["regio"])
        self.assertEqual(result["placeholders"], 1)
        self.assertEqual(result["missing"], ["chart"])
        self.assertFalse(result["in_range"])
        self.assertEqual(ds.problems(result), ["slide_count", "empty", "crowded", "missing",
                                               "foreign", "duplicate", "unfinished"])
        self.assertEqual(ds.grade(result), 1)

    def test_source_words_acronyms_and_allowed_words_are_not_foreign(self):
        data = deck([COVER, {"layout": "content", "title": "Az IT és a HR költsége",
                             "lines": ["Logisztika: a legnagyobb túllépés novemberben"]}])
        result = ds.score(case("hu_xlsx_koltseg"), data, known=known("hu_xlsx_koltseg"))
        self.assertEqual(result["foreign"], [])

    def test_hungarian_words_on_an_english_deck_but_not_the_source_names(self):
        data = deck([{"layout": "title", "title": "November 2026 operations", "lines": ["x"]},
                     {"layout": "content", "title": "Site performance",
                      "lines": ["Győr and Debrecen missed the target", "Orders összesen 10560"]}])
        result = ds.score(case("en_mixed_request"), data, known=known("en_mixed_request"))
        self.assertEqual(result["foreign"], ["összesen"])

    def test_kpi_cards_are_one_point_each_but_a_long_text_box_is_not(self):
        cards = "".join(card(["%d millió Ft" % (100 * n), "Régió %d negyedéves árbevétele" % n])
                        for n in range(5))
        box = card(["A %d. megállapítás a negyedévről szól" % n for n in range(8)])
        data = deck([COVER, {"layout": "titleOnly", "title": "Mutatók"},
                     {"layout": "titleOnly", "title": "Megállapítások"}],
                    shapes={2: cards, 3: box})
        result = ds.score(case("hu_tabla_terv"), data)
        self.assertEqual([r["bullets"] for r in result["per_slide"]][1:], [5, 8])
        self.assertEqual(result["crowded"], [3])

    def test_the_plan_tells_the_kpis(self):
        data = deck([COVER, {"layout": "content", "title": "Mutatók", "lines": ["1939 millió Ft"]}])
        plan = {"slides": [{"kind": "cover"}, {"kind": "kpi", "kpis": 2}]}
        self.assertTrue(ds.score(case("hu_tabla_terv"), data, plan=plan)["kpi"])
        self.assertIsNone(ds.score(case("hu_tabla_terv"), data)["kpi"])

    def test_cut_tables_paths_and_raw_numbers(self):
        data = deck([COVER,
                     {"layout": "titleOnly", "title": "Havi bontás",
                      "table": [["Régió", "Okt"], ["Budapest", "87"]]},
                     {"layout": "titleOnly", "title": "Arány",
                      "table": [["Régió", "Arány"], ["Budapest", "0.9351"], ["Győr", "12.5"]]},
                     {"layout": "content", "title": "Források",
                      "lines": ["Vázlat: /storage/drives/x/vazlat.txt"]}],
                    shapes={2: card(["7 oszlopból 5 látható"])})
        result = ds.score(case("hu_tabla_terv"), data)
        self.assertEqual(result["cut_tables"], [2])
        self.assertEqual(result["raw_numbers"], ["0.9351"])
        self.assertEqual(result["paths"], ["/storage/drives/x/vazlat.txt"])
        self.assertIn("crowded", ds.problems(result))
        self.assertIn("unfinished", ds.problems(result))

    def test_a_trend_across_regions_and_a_category_twice_are_misleading(self):
        slides = [COVER, {"layout": "titleOnly", "title": "Havi trend"},
                  {"layout": "titleOnly", "title": "Régiók"},
                  {"layout": "titleOnly", "title": "Havi bontás"}]
        data = with_charts(deck(slides, chart_on=[2, 3, 4]), {
            2: chart_xml("line", ["Okt", "Nov", "Dec"], ["Budapest", "Győr"]),
            3: chart_xml("bar", ["Árbevétel"], ["Budapest", "Győr", "budapest"]),
            4: chart_xml("line", ["Budapest", "Győr"], ["Okt", "Nov", "Dec"])})
        result = ds.score(case("hu_tabla_terv"), data)
        self.assertEqual(result["chart_trend"], [2])
        self.assertEqual(result["chart_repeat"], [3])
        self.assertIn("chart", ds.problems(result))

    def test_facts_and_leaks_count_as_one_problem(self):
        data = deck([COVER, {"layout": "content", "title": "Összefoglaló",
                             "lines": ["Összesen 1939 millió Ft árbevétel"]}])
        result = ds.score(case("hu_tabla_vazlat"), data)
        self.assertEqual(ds.problems(result, facts=0.5), ["slide_count", "missing", "facts"])
        self.assertEqual(ds.problems(result, facts=1.0, leaks=["Q3 2026"])[-1], "facts")


class PdfTest(unittest.TestCase):
    def test_text_drawn_below_the_slide_is_an_overflow(self):
        try:
            import pymupdf as fitz
        except ImportError:
            try:
                import fitz
            except ImportError:
                self.skipTest("PyMuPDF is not installed")
        doc = fitz.open()
        page = doc.new_page(width=960, height=540)
        page.insert_text((50, 100), "Inside the slide")
        page = doc.new_page(width=960, height=540)
        page.insert_text((50, 600), "Below the slide")
        pages = ds.pdf_pages(doc.tobytes())
        self.assertEqual([p["overflow"] for p in pages], [[], ["Below the slide"]])
        data = deck([COVER, {"layout": "content", "title": "Összefoglaló",
                             "lines": ["Összesen 1939 millió Ft árbevétel"]}])
        result = ds.score(case("hu_tabla_terv"), data, pdf=doc.tobytes())
        self.assertEqual((result["overflow"], result["crowded"]), ([2], [2]))


if __name__ == "__main__":
    unittest.main()
