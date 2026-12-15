"""pptx_master (E32 S5): a deck on the slide master of a company .potx/.pptx. The
sample presentations are generated here (harness/template_set.py), none is kept
in the repository."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import deck_outline
import docgen
import ooxml_guard
import pptx_master
import sample_fill
import task_report

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
import template_score  # noqa: E402
import template_set  # noqa: E402

P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def unzip(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {name: z.read(name) for name in z.namelist()}


def zipped(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def sample(template=True, slides=None):
    slides = slides if slides is not None else [
        {"layout": "title", "title": "Q3 2026 old results", "lines": ["old total 1245"]},
        {"layout": "content", "title": "Old summary", "lines": ["old secret line"]}]
    return template_set.pptx(slides, "Northern Light", template=template)


DECK = [
    {"cover": True, "title": "Q4 2026 sales", "body": ["Draft"]},
    {"title": "Summary", "bullets": ["Total 1 042", "Best: West"]},
    {"title": "Regions", "table": {"header": ["Region", "Total"],
                                   "rows": [["West", "300"], ["East", "250"]],
                                   "align": [None, "r"]}, "note": "Every row is in the workbook."},
    {"title": "Trend", "bullets": ["Up"],
     "chart": {"unit": "M", "points": [{"label": "Q3", "display": "10", "value": 10.0},
                                       {"label": "Q4", "display": "12", "value": 12.0}]}},
    {"title": "Sources", "bullets": ["sales.csv"], "final": True},
]


def build(deck=None, raw=None, **kwargs):
    raw = raw or sample()
    package = ooxml_guard.check(raw, "pptx", name="master.potx")
    return pptx_master.build(package, deck if deck is not None else DECK, "Q4", **kwargs)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.out = build()
        self.parts = unzip(self.out)

    def slide(self, number):
        return self.parts["ppt/slides/slide%d.xml" % number].decode("utf-8")

    def layout_of(self, number):
        rels = self.parts["ppt/slides/_rels/slide%d.xml.rels" % number].decode()
        return re.search(r'Target="\.\./slideLayouts/(slideLayout\d)\.xml"', rels).group(1)

    def test_the_result_passes_the_closed_check_as_a_presentation(self):
        package = ooxml_guard.check(self.out, "pptx", name="deck.pptx")
        self.assertFalse(package.template)
        self.assertEqual(len(package.slides()), 5)
        self.assertEqual(ooxml_guard.check(self.out, "pptx").notices, [])

    def test_a_potx_becomes_a_pptx_and_a_pptx_stays_one(self):
        self.assertIn(b"presentationml.presentation.main+xml", self.parts["[Content_Types].xml"])
        self.assertNotIn(b"template.main+xml", self.parts["[Content_Types].xml"])
        again = build(raw=sample(template=False))
        self.assertFalse(ooxml_guard.check(again, "pptx").template)

    def test_the_master_the_layouts_the_theme_and_the_logo_stay(self):
        original = unzip(sample())
        for name in ("ppt/slideMasters/slideMaster1.xml", "ppt/theme/theme1.xml"):
            self.assertEqual(self.parts[name], original[name])
        self.assertEqual(self.parts["ppt/media/logo.png"], template_set.LOGO)
        self.assertEqual(sum(1 for n in self.parts if n.startswith("ppt/slideLayouts/slide")), 3)

    def test_the_samples_slides_do_not_stay(self):
        text = b"".join(self.parts.values())
        for gone in (b"old secret", b"Old summary", b"Q3 2026", b"old total"):
            self.assertNotIn(gone, text)
        self.assertEqual(sorted(n for n in self.parts if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                         ["ppt/slides/slide%d.xml" % i for i in range(1, 6)])

    def test_the_slides_go_into_the_placeholders_of_their_layouts(self):
        self.assertEqual([self.layout_of(n) for n in range(1, 6)],
                         ["slideLayout1", "slideLayout2", "slideLayout3", "slideLayout2",
                          "slideLayout2"])
        cover = self.slide(1)
        self.assertIn('<p:ph type="ctrTitle"/>', cover)
        self.assertIn('<p:ph type="subTitle" idx="1"/>', cover)
        self.assertIn("Q4 2026 sales", cover)
        content = self.slide(2)
        self.assertIn('<p:ph type="title"/>', content)
        self.assertIn('<p:ph type="body" idx="1"/>', content)
        self.assertIn("Total 1 042", content)
        self.assertNotIn("<a:latin", content)       # the fonts are the master's
        self.assertNotIn("srgbClr", content)

    def test_a_table_is_a_native_table_under_the_title(self):
        slide = self.slide(3)
        self.assertEqual(slide.count("<a:tr "), 3)
        self.assertEqual(slide.count("<a:gridCol "), 2)
        self.assertIn("<a:t>West</a:t>", slide)
        self.assertIn('algn="r"', slide)
        self.assertIn("Every row is in the workbook.", slide)
        self.assertIn('<p:ph type="title"/>', slide)
        self.assertNotIn('type="body"', slide)

    def test_a_chart_is_a_native_chart_below_the_bullets(self):
        slide = self.slide(4)
        self.assertIn('r:id="rIdChart1"', slide)
        self.assertIn('descr="Trend: M: Q3 10, Q4 12"', slide)
        self.assertIn('type="body" idx="1"', slide)
        self.assertIn("<c:v>Q4</c:v>", self.parts["ppt/charts/chart1.xml"].decode("utf-8"))
        self.assertEqual([n for n in self.parts if n.startswith("ppt/charts/")],
                         ["ppt/charts/chart1.xml"])

    def test_the_slides_fit_the_look_of_the_sample(self):
        with tempfile.TemporaryDirectory() as folder:
            template_set.generate(folder)
            case = os.path.join(folder, "prezentacio")
            path = os.path.join(case, "out.pptx")
            with open(os.path.join(case, "minta", "Eszaki_Feny_arculat.potx"), "rb") as handle:
                package = ooxml_guard.check(handle.read(), "pptx", name="a.potx")
            with open(path, "wb") as handle:
                handle.write(pptx_master.build(package, DECK, "Q4"))
            score = template_score.score(case, path)
        self.assertEqual(score["structure"], 100.0, score)
        self.assertEqual(score["leaks"], [])

    def test_the_presentation_lists_only_the_new_slides(self):
        presentation = self.parts["ppt/presentation.xml"].decode()
        self.assertEqual(presentation.count("<p:sldId "), 5)
        self.assertLess(presentation.index("<p:sldMasterIdLst"),
                        presentation.index("<p:sldIdLst"))
        self.assertLess(presentation.index("<p:sldIdLst"), presentation.index("<p:sldSz"))
        self.assertEqual(self.parts["ppt/_rels/presentation.xml.rels"].count(b"/slide\""), 5)


class OtherPartsTest(unittest.TestCase):
    def test_sections_the_thumbnail_and_the_samples_pictures_are_dropped(self):
        parts = unzip(sample())
        parts["ppt/presentation.xml"] = parts["ppt/presentation.xml"].replace(
            b"</p:presentation>",
            b'<p:extLst><p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"><p14:sectionLst '
            b'xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
            b'<p14:section name="Old" id="{1}"><p14:sldIdLst><p14:sldId id="256"/>'
            b'</p14:sldIdLst></p14:section></p14:sectionLst></p:ext></p:extLst></p:presentation>')
        parts["ppt/media/old.png"] = template_set.LOGO[:-1] + b"\x82"
        parts["ppt/slides/_rels/slide2.xml.rels"] = parts[
            "ppt/slides/_rels/slide2.xml.rels"].replace(
            b"</Relationships>", b'<Relationship Id="rId9" Type="http://schemas.openxmlformats'
            b'.org/officeDocument/2006/relationships/image" Target="../media/old.png"/>'
            b"</Relationships>")
        parts["docProps/thumbnail.png"] = template_set.LOGO
        parts["_rels/.rels"] = parts["_rels/.rels"].replace(
            b"</Relationships>", b'<Relationship Id="rId9" Type="http://schemas.openxmlformats.'
            b'org/package/2006/relationships/metadata/thumbnail" Target="docProps/thumbnail.png"/>'
            b"</Relationships>")
        raw = zipped(parts)
        ooxml_guard.check(raw, "pptx", name="a.potx")
        out = unzip(build(raw=raw))
        self.assertNotIn("ppt/media/old.png", out)
        self.assertNotIn("docProps/thumbnail.png", out)
        self.assertIn("ppt/media/logo.png", out)
        self.assertNotIn(b"sectionLst", out["ppt/presentation.xml"])
        self.assertNotIn(b"thumbnail", out["_rels/.rels"])
        self.assertIn(b"<Slides>5</Slides>", out["docProps/app.xml"])
        self.assertIn(b"<dc:title>Q4</dc:title>", out["docProps/core.xml"])

    def test_a_master_without_a_layout_with_a_title_and_a_body_is_refused(self):
        raw = docgen.builtin_template(layouts=("titleOnly",))
        package = ooxml_guard.check(raw, "pptx", name="builtin.pptx")
        with self.assertRaises(pptx_master.FillError) as caught:
            pptx_master.build(package, DECK)
        self.assertEqual(caught.exception.reason, "no_layout")

    def test_a_layout_without_its_own_frame_takes_the_masters(self):
        template = pptx_master.Template(ooxml_guard.check(sample(), "pptx", name="a.potx"))
        self.assertEqual(template.content.body_frame, (609600, 1600200, 10972800, 4525963))
        self.assertEqual(template.names(), ["Címdia", "Csak cím", "Cím és tartalom"])
        self.assertEqual(template.head_text(), "lt1")


class NotesTest(unittest.TestCase):
    DECK = [{"cover": True, "title": "Q4"},
            {"title": "Summary", "bullets": ["b%d" % i for i in range(9)],
             "notes": "Assumed: the plan is the board's.\nOpen: <the East> & the rest"},
            {"title": "Sources", "bullets": ["sales.csv"], "final": True}]

    def builtin(self, raw=None):
        raw = raw or docgen.builtin_template()
        return pptx_master.build(ooxml_guard.check(raw, "pptx", name="m.pptx"), self.DECK, "Q4",
                                 lang="hu")

    def test_the_notes_are_the_presenters_on_a_notes_master_of_their_own(self):
        out = self.builtin()
        ooxml_guard.check(out, "pptx", name="deck.pptx")
        parts = unzip(out)
        notes = parts["ppt/notesSlides/notesSlide2.xml"].decode("utf-8")
        self.assertIn("<a:t>Assumed: the plan is the board's.</a:t>", notes)
        self.assertIn("<a:t>Open: &lt;the East&gt; &amp; the rest</a:t>", notes)
        self.assertIn('lang="hu-HU"', notes)
        self.assertIn(b"../slides/slide2.xml", parts["ppt/notesSlides/_rels/notesSlide2.xml.rels"])
        self.assertIn(b"notesSlide2.xml", parts["ppt/slides/_rels/slide2.xml.rels"])
        # the continuation slide "Summary (2/2)" and the slides without notes have none
        self.assertEqual([n for n in parts if n.startswith("ppt/notesSlides/notesSlide")],
                         ["ppt/notesSlides/notesSlide2.xml"])
        self.assertNotIn(b"notesSlide", parts["ppt/slides/_rels/slide3.xml.rels"])
        presentation = parts["ppt/presentation.xml"].decode()
        self.assertLess(presentation.index("<p:sldMasterIdLst"),
                        presentation.index("<p:notesMasterIdLst"))
        self.assertLess(presentation.index("<p:notesMasterIdLst"),
                        presentation.index("<p:sldIdLst"))
        self.assertIn("ppt/notesMasters/notesMaster1.xml", parts)
        self.assertIn(b"../theme/theme2.xml", parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"])

    def test_a_masters_own_notes_master_is_the_notes_one(self):
        parts = unzip(self.builtin(self.builtin()))
        self.assertEqual(parts["ppt/presentation.xml"].count(b"<p:notesMasterIdLst>"), 1)
        self.assertEqual(sorted(n for n in parts
                                if n.startswith(("ppt/notesMasters/n", "ppt/theme/"))),
                         ["ppt/notesMasters/notesMaster1.xml", "ppt/theme/theme1.xml",
                          "ppt/theme/theme2.xml"])

    def test_a_deck_without_notes_has_no_notes_parts(self):
        parts = unzip(build())
        self.assertFalse([n for n in parts if "notes" in n.casefold()])


class LimitsTest(unittest.TestCase):
    def test_the_slide_limit_cuts_the_middle_and_keeps_the_cover_and_the_sources(self):
        out = unzip(build(max_slides=3))
        self.assertEqual(sorted(n for n in out if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                         ["ppt/slides/slide%d.xml" % i for i in range(1, 4)])
        self.assertIn(b"Sources", out["ppt/slides/slide3.xml"])
        self.assertIn(b"Q4 2026 sales", out["ppt/slides/slide1.xml"])

    def test_the_limit_comes_from_the_environment_or_the_default(self):
        self.assertEqual(pptx_master.settings({})["max_slides"], 30)
        self.assertEqual(pptx_master.settings({"ADAPTER_PPTX_MAX_SLIDES": "12"})["max_slides"], 12)
        for bad in ("0", "x", "-3", "99999"):
            self.assertEqual(pptx_master.settings({"ADAPTER_PPTX_MAX_SLIDES": bad})["max_slides"],
                             30, bad)
        with patch.object(pptx_master, "SETTINGS", {"max_slides": 2}):
            names = [n for n in unzip(build()) if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        self.assertEqual(len(names), 2)

    def test_a_long_text_goes_on_over_more_slides(self):
        deck = [{"cover": True, "title": "T"},
                {"title": "Long", "bullets": ["line %d" % i for i in range(16)]}]
        slides = pptx_master.split_slides(deck)
        self.assertEqual([s.get("title") for s in slides], ["T", "Long (1/3)", "Long (2/3)",
                                                            "Long (3/3)"])
        self.assertEqual(sum(len(s.get("bullets") or []) for s in slides[1:]), 16)
        out = unzip(build(deck))
        self.assertIn(b"Long (3/3)", out["ppt/slides/slide4.xml"])

    def test_the_builtin_look_takes_the_limit_and_the_tables_too(self):
        with patch.object(pptx_master, "SETTINGS", {"max_slides": 2}):
            raw = docgen.render_pptx("", "T", slides=DECK)
        out = unzip(raw)
        self.assertEqual(len([n for n in out if re.match(r"ppt/slides/slide\d+\.xml$", n)]), 2)
        raw = docgen.render_pptx("", "T", slides=DECK)
        self.assertIn(b"<a:tbl>", unzip(raw)["ppt/slides/slide3.xml"])
        ooxml_guard.check(raw, "pptx", name="a.pptx")


DESIGNED = [
    {"cover": True, "title": "Q4", "body": ["Draft"]},
    {"kind": "section", "title": "Results"},
    {"kind": "kpi", "title": "Key figures", "bullets": ["Above target"],
     "kpis": [{"value": "84,6%", "label": "OEE"}, {"value": "1 042", "label": "Units"}]},
    {"kind": "comparison", "title": "Two lines", "bullets": ["Both run"],
     "columns": [{"heading": "L1", "bullets": ["stable"]},
                 {"heading": "L2", "bullets": ["slower"]}]},
]


def layout_type(parts, number):
    rels = parts["ppt/slides/_rels/slide%d.xml.rels" % number].decode()
    name = re.search(r"slideLayouts/(slideLayout\d+\.xml)", rels).group(1)
    return re.search(r' type="(\w+)"', parts["ppt/slideLayouts/" + name].decode()).group(1)


class LayoutLibraryTest(unittest.TestCase):
    """The built-in look's layouts: a section's divider, key figures, two columns."""

    def test_the_built_in_template_offers_every_layout(self):
        template = pptx_master.Template(ooxml_guard.check(docgen.builtin_template(), "pptx",
                                                          name="b.pptx"))
        self.assertEqual([layout.type for layout in (template.cover, template.content,
                                                     template.section, template.two,
                                                     template.title_only)],
                         ["title", "obj", "secHead", "twoObj", "titleOnly"])
        self.assertEqual(template.content.body_frame, docgen.PPTX_AREA)
        self.assertEqual(len(template.two.bodies), 2)

    def test_designed_slides_take_their_layouts_on_the_built_in_look(self):
        raw = docgen.render_pptx("", "Q4", slides=DESIGNED)
        ooxml_guard.check(raw, "pptx", name="a.pptx")
        out = unzip(raw)
        self.assertEqual([layout_type(out, n) for n in range(1, 5)],
                         ["title", "secHead", "obj", "twoObj"])
        kpi = out["ppt/slides/slide3.xml"].decode("utf-8")
        self.assertEqual(kpi.count('name="KPI '), 4)
        card_y, card_cy = offsets(kpi, 'name="KPI 2"')
        self.assertGreaterEqual(offsets(kpi, 'name="Content"')[0], card_y + card_cy)
        self.assertNotIn("OEE \u2013", kpi)
        two = out["ppt/slides/slide4.xml"].decode("utf-8")
        self.assertIn('<p:ph idx="2"/>', two)
        self.assertLess(two.index("L1"), two.index("stable"))
        self.assertLess(two.index("slower"), two.index("Both run"))

    def test_a_master_without_those_layouts_gets_the_columns_drawn(self):
        out = unzip(build(DESIGNED))
        xml = out["ppt/slides/slide4.xml"].decode("utf-8")
        self.assertIn('name="Column 1 heading"', xml)
        self.assertIn('name="Divider 1"', xml)
        self.assertLess(xml.index(">L1<"), xml.index(">stable<"))
        self.assertLess(xml.index("Both run"), xml.index(">L1<"))
        self.assertIn(b"Results", out["ppt/slides/slide2.xml"])
        self.assertEqual(out["ppt/slides/slide3.xml"].count(b'name="KPI '), 4)

    def test_three_columns_are_drawn_with_two_dividers_on_any_master(self):
        three = dict(DESIGNED[3], bullets=[], columns=[
            {"heading": "North", "bullets": ["Risk: late delivery"]},
            {"heading": "South", "bullets": ["stable"]},
            {"heading": "East", "bullets": ["new customers"]}])
        for raw in (docgen.render_pptx("", "Q4", slides=[three]), build([three])):
            ooxml_guard.check(raw, "pptx", name="c.pptx")
            out = unzip(raw)
            self.assertEqual(layout_type(out, 1), "titleOnly")
            xml = out["ppt/slides/slide1.xml"].decode("utf-8")
            self.assertEqual(xml.count('name="Divider '), 2)
            self.assertEqual(xml.count('<p:cxnSp>'), 5)      # 2 dividers, 3 heading rules
            tops = [offsets(xml, 'name="Column %d heading"' % n)[0] for n in (1, 2, 3)]
            self.assertEqual(len(set(tops)), 1)
            lefts = [re.search(r'name="Column %d heading".*?<a:off x="(\d+)"' % n, xml).group(1)
                     for n in (1, 2, 3)]
            self.assertEqual(lefts, sorted(lefts, key=int))
            self.assertIn('b="1" dirty="0"><a:latin typeface="+mn-lt"/></a:rPr><a:t>Risk</a:t>',
                          xml)

    def test_the_two_column_layout_gets_a_divider_between_its_columns(self):
        xml = unzip(docgen.render_pptx("", "Q4", slides=DESIGNED))["ppt/slides/slide4.xml"]
        self.assertIn(b'name="Divider 1"', xml)

    def test_key_figures_beside_a_chart_become_lines(self):
        slide = dict(DESIGNED[2], chart=DECK[3]["chart"])
        xml = unzip(build([slide]))["ppt/slides/slide1.xml"].decode("utf-8")
        self.assertNotIn('name="KPI ', xml)
        self.assertIn("84,6% \u2013 OEE", xml)

    def test_key_figures_alone_get_larger_cards_in_the_middle_of_the_slide(self):
        alone = dict(DESIGNED[2], bullets=[])
        with_text = unzip(docgen.render_pptx("", "Q4", slides=[DESIGNED[2]]))
        xml = unzip(docgen.render_pptx("", "Q4", slides=[alone]))["ppt/slides/slide1.xml"]
        xml, before = xml.decode("utf-8"), with_text["ppt/slides/slide1.xml"].decode("utf-8")
        (y, cy), (y0, cy0) = offsets(xml, 'name="KPI 1"'), offsets(before, 'name="KPI 1"')
        _, area_y, _, area_cy = docgen.PPTX_AREA
        self.assertGreater(cy, cy0)
        self.assertAlmostEqual(y + cy / 2, area_y + area_cy / 2, delta=12700)
        self.assertIn('sz="4400"', xml)
        self.assertNotIn('name="Content"', xml)

    def test_a_bullets_key_words_are_bold(self):
        self.assertEqual(pptx_master.split_head("Budapest: half of the revenue"),
                         ("Budapest", ": ", "half of the revenue"))
        self.assertEqual(pptx_master.split_head("Risk \u2013 the late delivery")[0], "Risk")
        for text in ("84,6% \u2013 OEE", "Meeting at 12:30 today",
                     "The line stopped because the order came late: we waited", "x: ab"):
            self.assertIsNone(pptx_master.split_head(text), text)
        xml = unzip(build([{"title": "Budapest: big", "bullets": [
            "Budapest: half of the revenue", "No head here"]}]))["ppt/slides/slide1.xml"]
        xml = xml.decode("utf-8")
        self.assertIn('b="1" dirty="0"/><a:t>Budapest</a:t></a:r><a:r><a:rPr lang="en-US" '
                      'dirty="0"/><a:t>: half of the revenue</a:t>', xml)
        self.assertIn("<a:t>Budapest: big</a:t>", xml)
        self.assertEqual(task_report._deck_lines("- **Risk** \u2013 late delivery\n**Plain**"),
                         ["Risk: late delivery", "Plain"])

    def test_a_comparison_layout_takes_the_column_headings(self):
        layouts = template_set.LAYOUTS + (
            ("slideLayout4.xml", "twoObj", "Two Content", (
                ("title", None, 609600, 274638, 10972800, 1143000),
                ("obj", 1, 609600, 1600200, 5334000, 4525963),
                ("obj", 2, 6248400, 1600200, 5334000, 4525963))),
            ("slideLayout5.xml", "twoTxTwoObj", "Comparison", (
                ("title", None, 609600, 274638, 10972800, 1143000),
                ("body", 1, 609600, 1600200, 5334000, 640000),
                ("obj", 2, 609600, 2300000, 5334000, 3800000),
                ("body", 3, 6248400, 1600200, 5334000, 640000),
                ("obj", 4, 6248400, 2300000, 5334000, 3800000))))
        raw = template_set.pptx([], "Northern Light", template=True, layouts=layouts)
        template = pptx_master.Template(ooxml_guard.check(raw, "pptx", name="c.potx"))
        self.assertEqual((template.two.name, template.compare.name),
                         ("Two Content", "Comparison"))
        out = unzip(build([DESIGNED[3], dict(DESIGNED[3], columns=[
            {"heading": "", "bullets": ["stable"]}, {"heading": "L2", "bullets": ["x"]}])],
            raw=raw))
        self.assertEqual([layout_type(out, n) for n in (1, 2)], ["twoTxTwoObj", "twoObj"])
        xml = out["ppt/slides/slide1.xml"].decode("utf-8")
        self.assertIn('name="Left heading"', xml)
        self.assertIn('<p:ph type="body" idx="3"/>', xml)
        self.assertLess(xml.index('idx="1"'), xml.index(">L1<"))
        self.assertLess(xml.index(">L1<"), xml.index('idx="2"'))
        self.assertLess(xml.index('idx="2"'), xml.index("stable"))
        self.assertIn("Both run", xml)
        ooxml_guard.check(build([DESIGNED[3]], raw=raw), "pptx", name="d.pptx")

    def test_custom_layouts_are_known_by_their_shape_and_name(self):
        layouts = template_set.LAYOUTS + (
            ("slideLayout4.xml", "cust", "Szakasz elv\u00e1laszt\u00f3", (
                ("title", None, 609600, 2500000, 10972800, 1143000),)),
            ("slideLayout5.xml", "cust", "Dupla", (
                ("title", None, 609600, 274638, 10972800, 1143000),
                ("body", 1, 609600, 1600200, 5334000, 4525963),
                ("body", 2, 6248400, 1600200, 5334000, 4525963))),
            ("slideLayout6.xml", "cust", "K\u00e9p \u00e9s sz\u00f6veg", (
                ("title", None, 609600, 274638, 10972800, 1143000),
                ("body", 1, 609600, 1600200, 2000000, 4525963),
                ("body", 2, 3000000, 1600200, 8500000, 4525963))))
        raw = template_set.pptx([], "Northern Light", template=True, layouts=layouts)
        template = pptx_master.Template(ooxml_guard.check(raw, "pptx", name="c.potx"))
        self.assertEqual(template.section.name, "Szakasz elv\u00e1laszt\u00f3")
        self.assertEqual(template.two.name, "Dupla")
        self.assertIsNone(template.compare)
        out = unzip(build(DESIGNED, raw=raw))
        self.assertIn(b"slideLayout4.xml", out["ppt/slides/_rels/slide2.xml.rels"])
        self.assertIn(b'<p:ph type="body" idx="2"/>', out["ppt/slides/slide4.xml"])
        plain = pptx_master.Template(ooxml_guard.check(sample(), "pptx", name="s.potx"))
        self.assertEqual((plain.section, plain.two, plain.compare), (None, None, None))

    @staticmethod
    def content_layouts(two=False):
        """AH2: a master like the customer's sample deck: besides the usual ones a layout of
        two text columns (numCol), a chart beside its highlights and three cards, all
        of the type "obj" (and, `two`, a "Two Content" one)."""
        title = ("title", None, 502920, 300000, 11186160, 900000)
        layouts = template_set.LAYOUTS + (
            ("slideLayout4.xml", "obj", "K\u00e9thas\u00e1bos sz\u00f6veg", (
                title, ("body", 1, 502920, 1500000, 11186160, 4500000))),
            ("slideLayout5.xml", "obj", "Diagram \u00e9s kiemel\u00e9sek", (
                title, ("chart", 1, 502920, 1500000, 6935419, 4500000),
                ("body", 2, 7818339, 1680000, 3690741, 4150000))),
            ("slideLayout6.xml", "obj", "H\u00e1rom k\u00e1rtya", (
                title, ("body", 1, 722920, 2500000, 3115387, 3250000),
                ("body", 2, 4538307, 2500000, 3115387, 3250000),
                ("body", 3, 8353694, 2500000, 3115387, 3250000)))) + ((
                    ("slideLayout7.xml", "twoObj", "K\u00e9t tartalom", (
                        title, ("obj", 1, 502920, 1500000, 5443080, 4500000),
                        ("obj", 2, 6246000, 1500000, 5443080, 4500000))),) if two else ())
        parts = unzip(template_set.pptx([], "Northern Light", template=True, layouts=layouts))
        name = "ppt/slideLayouts/slideLayout4.xml"
        parts[name] = re.sub(rb'(idx="1"/>.*?)<a:bodyPr/>', rb'\1<a:bodyPr numCol="2"/>',
                             parts[name], count=1, flags=re.S)
        return zipped(parts)

    def test_the_content_picks_the_masters_layout_of_its_kind(self):
        raw = self.content_layouts()
        template = pptx_master.Template(ooxml_guard.check(raw, "pptx", name="c.potx"))
        self.assertEqual(template.content.name, "C\u00edm \u00e9s tartalom")
        self.assertEqual(template.text_columns.name, "K\u00e9thas\u00e1bos sz\u00f6veg")
        self.assertEqual(template.chart_layout.name, "Diagram \u00e9s kiemel\u00e9sek")
        self.assertEqual(template.cards[0].name, "H\u00e1rom k\u00e1rtya")
        chart = DECK[3]["chart"]
        deck = [{"title": "Levels", "bullets": ["Red: partner only", "Yellow: lead lawyer",
                                                "Green: any lawyer"]},
                {"title": "Steps", "bullets": ["First", "Second", "Third", "Fourth", "Fifth"]},
                {"title": "Trend", "bullets": ["Q4 is the highest"], "chart": chart},
                {"title": "Prose", "bullets": ["One sentence.", "Another one.", "A third."]},
                {"title": "Regions", "table": DECK[2]["table"]}]
        out = unzip(build(deck, raw=raw))
        names = [re.search(rb"slideLayout\d+", out["ppt/slides/_rels/slide%d.xml.rels" % n])
                 .group(0) for n in range(1, 6)]
        self.assertEqual(names, [b"slideLayout6", b"slideLayout4", b"slideLayout5",
                                 b"slideLayout2", b"slideLayout3"])
        cards = out["ppt/slides/slide1.xml"].decode("utf-8")
        for idx in (1, 2, 3):
            self.assertIn('<p:ph type="body" idx="%d"/>' % idx, cards)
        self.assertIn('b="1" dirty="0"/><a:t>Red</a:t>', cards)
        self.assertIn("<a:t>Partner only</a:t>", cards)
        trend = out["ppt/slides/slide3.xml"].decode("utf-8")
        self.assertIn('<p:ph type="body" idx="2"/>', trend)
        self.assertIn('<a:off x="502920" y="1500000"/><a:ext cx="6935419" cy="4500000"/>', trend)
        # a slide that needs a chart layout stays out on a master without one
        needs = dict(deck[2], needs="chart_layout")
        self.assertEqual(len([n for n in unzip(build([needs, deck[0]], raw=raw))
                              if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]), 2)
        plain = unzip(build([needs, deck[0], deck[1]]))
        self.assertEqual(len([n for n in plain if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]),
                         2)
        self.assertTrue(all(b"slideLayout2" in plain["ppt/slides/_rels/slide%d.xml.rels" % n]
                            for n in (1, 2)))
        # with a "Two Content" layout a short list is its two halves side by side
        both = unzip(build([deck[1]], raw=self.content_layouts(two=True)))
        self.assertIn(b"slideLayout7", both["ppt/slides/_rels/slide1.xml.rels"])
        xml = both["ppt/slides/slide1.xml"].decode("utf-8")
        self.assertLess(xml.index('idx="1"'), xml.index(">Third<"))
        self.assertLess(xml.index('idx="2"'), xml.index(">Fourth<"))
        self.assertLess(xml.index(">Third<"), xml.index('idx="2"'))


def long_table(rows, columns=3, text="Summary"):
    return {"title": text, "bullets": ["Two lines of text", "above the table"],
            "table": {"header": ["Col %d" % c for c in range(columns)],
                      "rows": [["r%02d" % i] + ["v%d" % c for c in range(1, columns)]
                               for i in range(rows)], "align": None},
            "note": "Every row is in the workbook."}


def offsets(xml, marker):
    """(y, cy) of the first shape after `marker` in a slide's XML."""
    tail = xml[xml.index(marker):]
    return tuple(int(v) for v in re.search(r'<a:off x="\d+" y="(\d+)"/><a:ext cx="\d+" cy="(\d+)"',
                                           tail).groups())


class TableSlideTest(unittest.TestCase):
    """The text and the table of one slide are one slide; a long table goes on over more."""

    def test_the_text_and_a_short_table_share_a_slide_the_table_below_the_text(self):
        out = unzip(build([DECK[0], long_table(5)]))
        self.assertEqual(sorted(n for n in out if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                         ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"])
        xml = out["ppt/slides/slide2.xml"].decode("utf-8")
        self.assertIn('<p:ph type="body" idx="1"/>', xml)
        self.assertIn("Two lines of text", xml)
        self.assertEqual(xml.count("<a:tr "), 6)
        text_y, text_cy = offsets(xml, 'name="Content"')
        table_y, _ = offsets(xml, "<p:graphicFrame>")
        self.assertGreaterEqual(table_y, text_y + text_cy)

    def test_a_short_table_grows_to_fill_the_slide_a_long_one_does_not(self):
        short = pptx_master.split_slides([long_table(4)])[0]["table"]["size"]
        wide = pptx_master.split_slides([long_table(4, columns=6)])[0]["table"]["size"]
        self.assertEqual((short, wide), (1800, 1400))
        sizes = [s["table"]["size"] for s in pptx_master.split_slides([long_table(40)])]
        self.assertEqual(set(sizes), {1200})
        fixed = long_table(4)
        fixed["table"]["size"] = 1000
        self.assertEqual(pptx_master.split_slides([fixed])[0]["table"]["size"], 1000)
        # the built-in look splits the deck twice: a grown table stays grown
        grown = pptx_master.split_slides([long_table(4)])
        self.assertEqual(pptx_master.split_slides(grown)[0]["table"]["size"], 1800)
        deck = docgen.render_pptx("", "T", slides=grown)
        slide = zipfile.ZipFile(io.BytesIO(deck)).read("ppt/slides/slide1.xml").decode()
        self.assertIn('sz="1800"', slide)

    def test_a_twelve_row_table_with_a_line_of_text_is_one_slide(self):
        slide = long_table(12, columns=4)
        slide["bullets"] = ["One line of text"]
        template = pptx_master.Template(ooxml_guard.check(sample(), "pptx", name="a.potx"))
        for area in (docgen.PPTX_AREA, template.area(template.content)):
            self.assertEqual(len(pptx_master.split_slides([slide], area)), 1, area)

    def test_a_long_table_continues_with_the_title_the_counter_and_the_header(self):
        slides = pptx_master.split_slides([long_table(40)])
        self.assertGreater(len(slides), 2)
        count = len(slides)
        self.assertEqual([s["title"] for s in slides],
                         ["Summary (%d/%d)" % (n, count) for n in range(1, count + 1)])
        self.assertEqual(slides[0]["bullets"], ["Two lines of text", "above the table"])
        self.assertTrue(all(not s["bullets"] for s in slides[1:]))
        self.assertTrue(all(s["table"]["header"] == ["Col 0", "Col 1", "Col 2"] for s in slides))
        self.assertEqual([row for s in slides for row in s["table"]["rows"]],
                         long_table(40)["table"]["rows"])
        self.assertEqual([bool(s["note"]) for s in slides], [False] * (count - 1) + [True])
        self.assertEqual(pptx_master.split_slides(slides), slides)      # a second pass is a no-op
        area = docgen.PPTX_AREA
        for slide in slides:
            heights = docgen.table_row_heights(slide["table"]["header"], slide["table"]["rows"],
                                               area[2], slide["table"]["size"])
            self.assertLessEqual(sum(heights), area[3] - pptx_master.NOTE_RESERVE)

    def test_a_table_that_would_not_fit_under_the_text_goes_on_the_next_slide(self):
        slide = long_table(8)
        slide["bullets"] = ["a line of text that is quite long. " * 4 for _ in range(7)]
        slides = pptx_master.split_slides([slide])
        self.assertEqual([s["title"] for s in slides], ["Summary (1/2)", "Summary (2/2)"])
        self.assertNotIn("table", slides[0])
        self.assertEqual(len(slides[1]["table"]["rows"]), 8)
        # AL11: a slide of a deck of the asked number of slides stays one slide, its text the
        # notes; a long text without a table is not carried over either
        slide["fixed"] = True
        slides = pptx_master.split_slides([slide])
        self.assertEqual(len(slides), 1)
        self.assertEqual(len(slides[0]["table"]["rows"]), 8)
        self.assertEqual(slides[0]["bullets"], [])
        self.assertIn("a line of text that is quite long.", slides[0]["notes"])
        text = dict(slide, table=None)
        self.assertEqual(pptx_master.split_slides([text]), [text])

    def test_a_table_on_a_company_master_continues_too_and_passes_the_check(self):
        raw = build([DECK[0], long_table(40), DECK[-1]])
        package = ooxml_guard.check(raw, "pptx", name="deck.pptx")
        titles = [re.findall(r"<a:t>([^<]*)</a:t>", unzip(raw)["ppt/slides/slide%d.xml" % n]
                             .decode("utf-8"))[0] for n in range(2, len(package.slides()))]
        self.assertTrue(all(title.startswith("Summary (") for title in titles))
        self.assertGreater(len(titles), 1)
        self.assertEqual(unzip(raw)["ppt/slides/slide%d.xml" % len(package.slides())]
                         .decode("utf-8").count("Sources"), 1)

    def test_the_built_in_look_puts_the_text_and_the_table_on_one_slide_too(self):
        raw = docgen.render_pptx("", "T", slides=[long_table(5)])
        out = unzip(raw)
        self.assertEqual(len([n for n in out if re.match(r"ppt/slides/slide\d+\.xml$", n)]), 1)
        xml = out["ppt/slides/slide1.xml"].decode("utf-8")
        body_y, body_cy = offsets(xml, 'name="Content"')
        table_y, _ = offsets(xml, "<p:graphicFrame>")
        self.assertGreaterEqual(table_y, body_y + body_cy)
        ooxml_guard.check(raw, "pptx", name="a.pptx")

    def test_the_limit_takes_the_continuation_slides_first_and_says_what_is_missing(self):
        deck = [DECK[0], long_table(40), {"title": "Next", "bullets": ["x"]}, DECK[-1]]
        slides = pptx_master.split_slides(deck)
        shown = sum(len(s["table"]["rows"]) for s in slides if s.get("table"))
        capped, cut = pptx_master.cap(slides, max_slides=len(slides) - 1, lang="hu")
        self.assertEqual(cut, 1)
        self.assertEqual([s["title"] for s in capped if not s.get("part")],
                         ["Q4 2026 sales", "Next", "Sources"])
        lost = [s for s in capped if s.get("cut_rows")]
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0], capped[len(capped) - 3])
        kept = sum(len(s["table"]["rows"]) for s in capped if s.get("table"))
        self.assertEqual(lost[0]["cut_rows"], shown - kept)
        self.assertIn("További %d sor nem látható" % lost[0]["cut_rows"], lost[0]["note"])
        self.assertIn("Every row is in the workbook.", lost[0]["note"])
        # AL11: the counter says what is left; one slide left has none
        parts = [s["title"] for s in capped if s.get("chain") is not None]
        self.assertEqual(parts, ["Summary (%d/%d)" % (n, len(parts))
                                 for n in range(1, len(parts) + 1)])
        capped, _ = pptx_master.cap(slides, max_slides=4, lang="hu")
        self.assertEqual([s["title"] for s in capped],
                         ["Q4 2026 sales", "Summary", "Next", "Sources"])

    def test_the_task_deck_tells_the_cut_rows_in_a_notice(self):
        report = {"title": "T", "lang": "en"}
        deck = [DECK[0], long_table(40), DECK[-1]]
        report["deck"] = deck
        with patch.object(task_report, "deck_slides", lambda _: deck), \
                patch.object(pptx_master, "SETTINGS", {"max_slides": 3}):
            package = ooxml_guard.check(sample(), "pptx", name="a.potx")
            _, notices, _, _ = pptx_master.prepare(package, type("I", (), {"report": report}),
                                                   None, {"now": 0})
        codes = {n["code"]: n["count"] for n in notices}
        self.assertGreater(codes["slides_cut"], 0)
        self.assertGreater(codes["rows_cut"], 0)


class OutlineCaseTest(unittest.TestCase):
    """E32b B3: the synthetic presentation case (harness/template_set.py) on its outline
    file; the model is scripted, so this says nothing about a real model's content."""

    def test_the_deck_follows_the_outline_file_on_the_company_master(self):
        with tempfile.TemporaryDirectory() as out:
            template_set.generate(out)
            case_dir = os.path.join(out, "prezentacio")
            case = template_score.load_case(case_dir)

            def read(name):
                with open(os.path.join(case_dir, *name.split("/")), "rb") as handle:
                    return handle.read()
            sample_raw = read(case["sample"])
            texts = [(name, read(name).decode("utf-8")) for name in case["data"]]
            rows = [line.split(";") for line in texts[0][1].strip().splitlines()[1:]]
            total = sum(int(v) for row in rows for v in row[1:])
            best = max(rows, key=lambda row: sum(int(v) for v in row[1:]))[0]
            result = {
                "status": "done", "lang": "Hungarian", "request": case["prompt"],
                "tables": [
                    {"name": "Régiók havi árbevétele (millió Ft)", "origin": "plan",
                     "columns": ["Régió", "Október", "November", "December"],
                     "keys": ["regio", "okt", "nov", "dec"], "formats": None,
                     "rows": [[row[0]] + [int(v) for v in row[1:]] for row in rows]},
                    {"name": "Összesen", "origin": "plan", "columns": ["Mutató", "Érték"],
                     "keys": ["m", "v"], "formats": None,
                     "rows": [["Q4 árbevétel összesen", total * 1000000],
                              ["Legerősebb régió", best]]}],
                "sources": {"tables": [], "documents": []}}
            report = task_report.describe(result)
            reply = {"title": "Q4 2026 értékesítési eredmények", "company": None, "slides": [
                {"n": 1, "title": "", "bullets": [], "table": None},
                {"n": 2, "title": "", "table": None, "bullets": [
                    "Q4 árbevétel összesen: %d millió Ft" % total,
                    "Legerősebb régió: %s" % best, "Csúcs: 99 999 millió Ft"]},
                {"n": 3, "title": "", "bullets": [], "table": "t1"},
                {"n": 4, "title": "", "bullets": ["ertekesites_2026Q4.csv"], "table": None}]}
            calls = []

            def model(system, user, history=None, num_predict=None, timeout=None):
                calls.append(user)
                return json.dumps(reply, ensure_ascii=False)
            deck = deck_outline.plan(report, result, case["prompt"], texts, model,
                                     company={("legal", "name"): template_set.NAME,
                                              ("legal", "short_name"): template_set.SHORT_NAME},
                                     sample=case["sample"])
            self.assertEqual(len(calls), 1)
            self.assertEqual(deck["source"], "adat/prezentacio_vazlat.txt")
            report["deck"] = deck
            conf = {"enabled": True, "max_rows": 5000}
            inputs = sample_fill.Inputs(result, None, texts, case["prompt"], "Hungarian",
                                        company={}, report=report)
            record = sample_fill.prepare("/r/" + case["sample"], sample_raw, inputs, None, conf)
            self.assertEqual(record["status"], sample_fill.FILLED, record["notices"])
            raw = sample_fill.write(record, sample_raw, conf)
            path = os.path.join(out, "result.pptx")
            with open(path, "wb") as handle:
                handle.write(raw)
            score = template_score.score(case_dir, path)
            self.assertEqual(score["structure"], 100.0)
            self.assertEqual(score["leaks"], [])
            self.assertEqual(score["new_values"]["missing"], [])
            self.assertEqual(score["company"]["missing"], [])
            self.assertEqual(score["slides"], 4)
            self.assertEqual(score["placeholders"], 1)      # the ungrounded figure of slide 2

            # a 14-row table on a slide with a line of text: still the outline's four slides,
            # the table going on over more slides under the same title
            report["tables"][0]["rows"] = [["Régió %02d" % i, 100 + i, 200 + i, 300 + i]
                                           for i in range(14)]
            report["deck"]["slides"][2]["bullets"] = ["A régiók havi bontása."]
            record = sample_fill.prepare("/r/" + case["sample"], sample_raw, inputs, None, conf)
            self.assertEqual(record["status"], sample_fill.FILLED, record["notices"])
            with open(path, "wb") as handle:
                handle.write(sample_fill.write(record, sample_raw, conf))
            titles = [s["title"] for s in report["deck"]["slides"]]
            case["slide_titles"] = [t or "Q4 2026 értékesítési eredmények" for t in titles]
            with open(os.path.join(case_dir, "case.json"), "w", encoding="utf-8") as handle:
                json.dump(case, handle, ensure_ascii=False)
            score = template_score.score(case_dir, path)
            self.assertEqual(score["slide_titles"]["total"], 4)
            self.assertTrue(score["slide_titles"]["exact"], score["slide_titles"])
            self.assertEqual(score["slide_titles"]["extra"], 0)
            self.assertGreaterEqual(score["slide_titles"]["continued"], 1)
            self.assertEqual(score["slides"], 4 + score["slide_titles"]["continued"])


if __name__ == "__main__":
    unittest.main()
