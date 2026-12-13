"""Unit tests for docgen -- the /ui/save renderers. No service needed:

    python adapter/docgen_test.py
"""
import io
import os
import posixpath
import re
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import docgen
import pdffont

_WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = {"w": _WNS}
W_T = "{%s}t" % _WNS
W_VAL = "{%s}val" % _WNS


def _standard_fonts():
    """The PDF without font files: the standard-14 fallback."""
    return mock.patch.object(pdffont, "FONT_DIRS", [])


def _has_font_files():
    return pdffont.embedded(pdffont.faces())


def _stream(body):
    head, _, rest = body.partition(b"stream\n")
    data = rest[:rest.rindex(b"\nendstream")]
    return zlib.decompress(data) if b"/FlateDecode" in head else data


def pdf_text(pdf):
    """The text of an embedded-font PDF, decoded through its ToUnicode maps
    the way a viewer does for search and copy."""
    objects = {int(number): body for number, body in
               re.findall(rb"(\d+) 0 obj\n(.*?)\nendobj", pdf, re.S)}
    maps = {}
    for name, number in re.findall(rb"/(F\d) (\d+) 0 R", pdf):
        unicode_ref = re.search(rb"/ToUnicode (\d+) 0 R", objects[int(number)])
        cmap = _stream(objects[int(unicode_ref.group(1))])
        maps[name] = {glyph: bytes.fromhex(code.decode()).decode("utf-16-be") for glyph, code
                      in re.findall(rb"<([0-9A-F]{4})> <([0-9A-F]+)>", cmap)}
    lines = []
    for body in objects.values():
        if b"stream\n" not in body or b"/Length1" in body or b"begincmap" in body:
            continue
        for font, operand in re.findall(rb"/(F\d) \S+ Tf [^\n]*?<([0-9A-F]*)> Tj", _stream(body)):
            lines.append("".join(maps[font][operand[i:i + 4]]
                                 for i in range(0, len(operand), 4)))
    return "\n".join(lines)


class FormatNameTest(unittest.TestCase):
    def test_aliases_and_unknown(self):
        self.assertEqual("md", docgen.normalize_format("Markdown"))
        self.assertEqual("txt", docgen.normalize_format(".TXT"))
        self.assertEqual("docx", docgen.normalize_format("DOCX"))
        self.assertEqual("pptx", docgen.normalize_format("pptx"))
        self.assertIsNone(docgen.normalize_format("xlsx"))
        self.assertIsNone(docgen.normalize_format(""))

    def test_extension_is_forced_and_not_doubled(self):
        self.assertEqual("memo.pdf", docgen.with_extension("memo.md", "pdf"))
        self.assertEqual("memo.pdf", docgen.with_extension("memo.pdf", "pdf"))
        self.assertEqual("memo.docx", docgen.with_extension("memo.pdf", "docx"))
        self.assertEqual("deck.pptx", docgen.with_extension("deck", "pptx"))
        self.assertEqual("document.md", docgen.with_extension("  ", "md"))

    def test_dotted_name_keeps_its_stem(self):
        self.assertEqual("q4.2026 report.pdf",
                         docgen.with_extension("q4.2026 report", "pdf"))


class MarkdownParsingTest(unittest.TestCase):
    def test_inline_markers_stripped(self):
        self.assertEqual("bold and code",
                         docgen.strip_markers("**bold** and `code`"))

    def test_headings_become_blocks(self):
        blocks = docgen.parse_blocks("# Title\n\n## Sub\nbody")
        self.assertEqual([("h1", "Title"), ("", ""), ("h2", "Sub"), ("", "body")],
                         blocks)

    def test_slides_split_on_second_level_headings(self):
        title, slides = docgen.parse_slides(
            "# Deck\n\n## Slide 1: Intro\n- one\n- two\n\n## Slide 2: Numbers\n42% growth")
        self.assertEqual("Deck", title)
        self.assertEqual(["Intro", "Numbers"], [s["title"] for s in slides])
        self.assertEqual(["one", "two"], slides[0]["bullets"])
        self.assertEqual(["42% growth"], slides[1]["body"])

    def test_text_without_headings_still_yields_one_slide(self):
        _, slides = docgen.parse_slides("just a paragraph")
        self.assertEqual(1, len(slides))
        self.assertEqual(["just a paragraph"], slides[0]["body"])


class SavedAnswerTest(unittest.TestCase):
    INTRO = "\u00cdme a k\u00e9rt \u00f6sszefoglal\u00f3:"

    def test_the_opening_courtesy_line_is_dropped(self):
        self.assertEqual("# C\u00edm\n- pont",
                         docgen.drop_preamble(self.INTRO + "\n\n# C\u00edm\n- pont"))
        self.assertEqual("Body", docgen.drop_preamble("Sure! Here is the summary:\n\nBody"))
        self.assertEqual("Text", docgen.drop_preamble(
            "\n**Hier ist die Zusammenfassung:**\nText"))
        self.assertEqual("x", docgen.drop_preamble("Her er oversigten:\nx"))

    def test_anything_that_may_be_content_stays(self):
        for text in (
                "A ViVeSecBox a k\u00f6vetkez\u0151 titkos\u00edt\u00e1si technol\u00f3gi\u00e1kat "
                "haszn\u00e1lja:\n- AES",
                self.INTRO,                                       # nothing after it
                self.INTRO + "\n\n",
                "\u00cdme az adatok. A r\u00e9szletek:\n- x",     # two sentences
                "\u00cdme a k\u00e9rt \u00f6sszefoglal\u00f3.\n\nBody",  # no colon
                "- \u00cdme a lista:\n- x",                       # a list item
                "## \u00cdme a lista:\n- x",                      # a heading
                "Body\n\n" + self.INTRO + "\n- x"):               # not the first line
            self.assertEqual(text, docgen.drop_preamble(text))

    def test_render_drops_it_only_for_a_saved_answer(self):
        text = self.INTRO + "\n\nBody"
        self.assertEqual(text, docgen.render(text, "md")[0].decode("utf-8"))
        self.assertEqual("Body", docgen.render(text, "md", answer=True)[0].decode("utf-8"))
        with _standard_fonts():
            pdf, _ = docgen.render(text, "pdf", answer=True, lang="hu")
        self.assertNotIn(b"(\xcdme", pdf)
        self.assertIn(b"(Oldal 1 / 1)", pdf)
        docx, _ = docgen.render(text, "docx", answer=True, lang="hu")
        body = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode("utf-8")
        self.assertNotIn("\u00cdme", body)
        self.assertIn('w:val="hu-HU"', zipfile.ZipFile(io.BytesIO(docx))
                      .read("word/styles.xml").decode("utf-8"))

    def test_drop_citations_keeps_the_text_around_the_markers(self):
        cases = {
            "a [#1] b": "a b",
            "Total: 5 [#1].": "Total: 5.",
            "x [#1][#2], y": "x, y",
            "x [#1, #2] y": "x y",
            "x [#1]-[#3]. y [#2] – [#4] z [#5-#6]": "x. y z",
            "a [#1] [#2] b": "a b",
            "[#1] Start": "Start",
            "  - item [#3]": "  - item",
            "| 12 Ft [#1] | **9 Ft [#2]** |": "| 12 Ft | **9 Ft** |",
            "a [#1] *b*": "a *b*",
            "line [#1]\nnext [#2] end": "line\nnext end",
            "a [#] b and [#x]": "a [#] b and [#x]",
            "inline `k [#2]` stays [#1]": "inline `k [#2]` stays",
            "```\ncode [#1]\n```\nafter [#1]": "```\ncode [#1]\n```\nafter",
        }
        for text, expected in cases.items():
            self.assertEqual(expected, docgen.drop_citations(text), text)

    def test_render_leaves_the_markers_out_of_every_format(self):
        text = "Bev\u00e9tel 12 Ft [#1], k\u00f6lts\u00e9g [#2][#3].\n\n| A | B |\n|---|---|\n| 1 [#1] | 2 |"
        for fmt in ("md", "txt"):
            for answer in (False, True):
                out = docgen.render(text, fmt, answer=answer)[0].decode("utf-8")
                self.assertNotIn("[#", out)
                self.assertIn("12 Ft, k\u00f6lts\u00e9g.", out)
        docx, _ = docgen.render(text, "docx", answer=True)
        body = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode("utf-8")
        self.assertNotIn("[#", body)
        with _standard_fonts():
            pdf, _ = docgen.render(text, "pdf", answer=True)
        self.assertNotIn(b"[#", pdf)
        pptx, _ = docgen.render("## A\n- b [#1]", "pptx", answer=True)
        slides = zipfile.ZipFile(io.BytesIO(pptx))
        self.assertFalse(any("[#" in slides.read(n).decode("utf-8", "replace")
                             for n in slides.namelist() if n.endswith(".xml")))

    def test_clean_sources_keeps_only_valid_entries(self):
        self.assertIsNone(docgen.clean_sources("x"))
        self.assertIsNone(docgen.clean_sources([{"rank": 0, "label": "a"}]))
        got = docgen.clean_sources([
            {"rank": 2, "label": "  b.pdf ", "where": "Szerz\u0151d\u00e9sek", "page": 3},
            {"rank": 2, "label": "dup"}, {"rank": True, "label": "bool"},
            {"rank": 1, "label": ""}, "x", {"rank": 5, "label": "c", "page": -1},
            {"rank": 1000, "label": "big"}, {"rank": 3, "label": "x" * 400}])
        self.assertEqual([{"rank": 2, "label": "b.pdf", "where": "Szerz\u0151d\u00e9sek", "page": 3},
                          {"rank": 5, "label": "c"}, {"rank": 3, "label": "x" * 300}], got)

    SOURCES = [{"rank": 2, "label": "Ajanlat_v2*.pdf", "where": "Ugyfelek/ACME", "page": 4},
               {"rank": 1, "label": "Szerz\u0151d\u00e9s.docx"}]
    TEXT = "Az \u00e1r 12 Ft [#1], a hat\u00e1rid\u0151 m\u00e1rc. [#2][#7]"

    def test_render_drops_the_markers_and_lists_the_sources(self):
        def no_marks(text, fmt):
            self.assertNotIn("[", text, fmt)
            self.assertNotIn("\\[", text, fmt)

        md = docgen.render(self.TEXT, "md", answer=True, lang="hu",
                           sources=self.SOURCES)[0].decode("utf-8")
        self.assertIn("12 Ft, a hat\u00e1rid\u0151 m\u00e1rc.", md)
        self.assertIn("## Forr\u00e1sok\n\n- Szerz\u0151d\u00e9s.docx\n"
                      "- Ajanlat\\_v2\\*.pdf (Ugyfelek/ACME, 4. o.)\n", md)
        no_marks(md, "md")
        txt = docgen.render(self.TEXT, "txt", answer=True, lang="en",
                            sources=self.SOURCES)[0].decode("utf-8")
        self.assertTrue(txt.endswith("Sources\n\n- Szerz\u0151d\u00e9s.docx\n"
                                     "- Ajanlat_v2*.pdf (Ugyfelek/ACME, p. 4)\n"), txt)
        no_marks(txt, "txt")
        docx, _ = docgen.render(self.TEXT, "docx", answer=True, lang="de", sources=self.SOURCES)
        body = re.sub(r"<[^>]+>", "", zipfile.ZipFile(io.BytesIO(docx))
                      .read("word/document.xml").decode("utf-8"))
        self.assertIn("12 Ft, a hat\u00e1rid\u0151", body)
        self.assertIn("Quellen", body)
        self.assertIn("Ajanlat_v2*.pdf (Ugyfelek/ACME, S. 4)", body)
        no_marks(body, "docx")
        with _standard_fonts():
            pdf, _ = docgen.render(self.TEXT, "pdf", answer=True, lang="en", sources=self.SOURCES)
        self.assertIn(b"Sources", pdf)
        self.assertIn(b"Ugyfelek/ACME, p. 4", pdf)
        self.assertFalse(re.search(rb"\((?:[^()\\]|\\.)*\[", pdf), "a [ in PDF text")
        pptx, _ = docgen.render("## A\n- b [#1]", "pptx", answer=True, sources=self.SOURCES)
        slides = zipfile.ZipFile(io.BytesIO(pptx))
        texts = "".join(re.findall(r"<a:t>([^<]*)</a:t>", "".join(
            slides.read(n).decode("utf-8", "replace")
            for n in slides.namelist() if n.endswith(".xml"))))
        self.assertIn("Sources", texts)
        self.assertIn("Ajanlat_v2*.pdf", texts)
        no_marks(texts, "pptx")

    def test_a_file_cited_in_several_passages_is_listed_once(self):
        # test 10 (Z6): "ViVeSec_02_Certifications_EN.md" four times, one per passage card
        sources = [{"rank": 1, "label": "Cert.md", "where": "Docs", "page": 1},
                   {"rank": 2, "label": "Args.md", "where": "Docs", "page": 1},
                   {"rank": 3, "label": "Cert.md", "where": "Docs", "page": 1},
                   {"rank": 4, "label": "Cert.md", "where": "Docs", "page": 3},
                   {"rank": 5, "label": "Cert.md", "where": "Other"},
                   {"rank": 6, "label": "Args.md", "where": "Docs"}]
        self.assertEqual(docgen.sources_section(sources, "hu", plain=True),
                         "Forr\u00e1sok\n\n- Cert.md (Docs, 1., 3. o.)\n- Args.md (Docs, 1. o.)\n"
                         "- Cert.md (Other)\n")
        self.assertIn("- Cert.md (Docs, pp. 1, 3)\n",
                      docgen.sources_section(sources, "en", plain=True))
        self.assertIn("- Cert.md (Docs, S. 1, 3)\n",
                      docgen.sources_section(sources, "de", plain=True))
class ChartParsingTest(unittest.TestCase):
    def test_data_line_becomes_points_and_unit(self):
        chart = docgen.parse_chart(
            "Chart: Q1 2026 = 13.2 | Q2 2026 = EUR 14.7 million | unit: EUR million")
        self.assertEqual("EUR million", chart["unit"])
        self.assertEqual(["Q1 2026", "Q2 2026"], [p["label"] for p in chart["points"]])
        self.assertEqual([13.2, 14.7], [p["value"] for p in chart["points"]])

    def test_european_decimals_and_negative_values(self):
        chart = docgen.parse_chart("Chart: net debt = -2,9 | ebitda = 1.234,5")
        self.assertEqual([-2.9, 1234.5], [p["value"] for p in chart["points"]])

    def test_a_single_figure_is_not_a_chart(self):
        self.assertIsNone(docgen.parse_chart("Chart: Q2 = 14.7"))
        self.assertIsNone(docgen.parse_chart("- suggested visuals: a bar chart"))

    def test_a_value_cut_off_mid_number_is_dropped(self):
        # The generation length cap truncates the answer mid-line; "99." must
        # not become a plausible-looking 99 bar.
        chart = docgen.parse_chart(
            "Chart: Q1 = 99.8% | Q2 = 99.87% | Q3 = 99.")
        self.assertEqual(["Q1", "Q2"], [p["label"] for p in chart["points"]])

    def test_chart_line_leaves_the_bullet_list(self):
        _, slides = docgen.parse_slides(
            "## Slide 1: Revenue\n- grounded claim\n- Chart: Q1 = 13.2 | Q2 = 14.7")
        self.assertEqual(["grounded claim"], slides[0]["bullets"])
        self.assertEqual(2, len(slides[0]["chart"]["points"]))


class PdfTest(unittest.TestCase):
    def test_structure_and_trailer(self):
        pdf = docgen.render_pdf("# Report\n\nline one\nline two")
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Type /Catalog", pdf)
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))

    def test_xref_offsets_point_at_their_objects(self):
        pdf = docgen.render_pdf("hello")
        start = pdf.rindex(b"startxref\n")
        xref_at = int(pdf[start + 10:pdf.index(b"\n", start + 10)])
        self.assertEqual(b"xref", pdf[xref_at:xref_at + 4])
        first = pdf.index(b"1 0 obj")
        self.assertIn(b"%010d 00000 n " % first, pdf)

    def test_long_text_paginates(self):
        pdf = docgen.render_pdf("\n".join("line %d" % i for i in range(200)))
        self.assertIn(b"/Count 4", pdf)

    def test_without_font_files_double_acute_uses_the_differences_encoding(self):
        with _standard_fonts():
            pdf = docgen.render_pdf("k\u0151olaj \u0171rlap")
        self.assertIn(b"/Differences [", pdf)
        self.assertIn(b"ohungarumlaut", pdf)
        self.assertIn(bytes([0x8D]), pdf)  # not degraded to '?'
        self.assertNotIn(b"/FontFile2", pdf)

    def test_parentheses_are_escaped(self):
        with _standard_fonts():
            pdf = docgen.render_pdf("total (net) 5")
        self.assertIn(b"total \\(net\\) 5", pdf)

    @unittest.skipUnless(_has_font_files(), "no DejaVu fonts on this machine")
    def test_an_embedded_unicode_font_keeps_every_hungarian_letter(self):
        text = ("# Jegyz\u0151k\u00f6nyv\n\nFeny\u0151liget \u0170rlap \u0150r "
                "\u00e1\u00e9\u00ed\u00f3\u00f6\u00fa\u00fc\u0171 **f\u0151 pont**")
        pdf = docgen.render_pdf(text, lang="hu")
        self.assertIn(b"/FontFile2", pdf)
        self.assertIn(b"/Identity-H", pdf)
        self.assertNotIn(b"/Differences", pdf)
        extracted = pdf_text(pdf)
        for word in ("Jegyz\u0151k\u00f6nyv", "Feny\u0151liget", "\u0170rlap", "\u0150r",
                     "\u00e1\u00e9\u00ed\u00f3\u00f6\u00fa\u00fc\u0171", "f\u0151 pont",
                     "Oldal 1 / 1"):
            self.assertIn(word, extracted)

    def test_the_footer_follows_the_language(self):
        with _standard_fonts():
            self.assertIn(b"(Oldal 1 / 1)", docgen.render_pdf("x", lang="hu"))
            self.assertIn(b"(Seite 1 von 1)", docgen.render_pdf("x", lang="de-DE"))
            self.assertIn(b"(Side 1 af 1)", docgen.render_pdf("x", lang="da"))
            self.assertIn(b"(Page 1 of 1)", docgen.render_pdf("x", lang="xx"))

    def test_markdown_markers_do_not_reach_the_pdf(self):
        with _standard_fonts():
            pdf = docgen.render_pdf("## Pontok\n\n* **els\u0151** pont\n* m\u00e1sodik `k\u00f3d`\n"
                                    "1. egy")
        self.assertNotIn(b"*", pdf)
        self.assertNotIn(b"`", pdf)
        self.assertNotIn(b"#", pdf)
        self.assertIn(b"(\x95) Tj", pdf)  # the bullet sign, cp1252
        self.assertIn(b"(1.) Tj", pdf)

    def test_the_audit_block_closes_the_last_page(self):
        text = ("V\u00e1lasz.\n\n---\n**Adatkontroll & Audit Info**\n* Profile: grounded\n"
                "* Audit ID: abc123")
        with _standard_fonts():
            pdf = docgen.render_pdf(text, title="Chat")
        self.assertIn(b"/Count 1", pdf)
        self.assertIn(b"(Audit ID: abc123) Tj", pdf)
        self.assertLess(pdf.index(b"(V\xe1lasz.) Tj"), pdf.index(b"(Audit ID: abc123) Tj"))


class DocxTest(unittest.TestCase):
    def _open(self, blob):
        return zipfile.ZipFile(io.BytesIO(blob))

    def test_package_has_the_required_parts(self):
        z = self._open(docgen.render_docx("# Report\n\nbody"))
        names = set(z.namelist())
        for part in ("[Content_Types].xml", "_rels/.rels", "docProps/core.xml",
                     "word/document.xml", "word/styles.xml",
                     "word/_rels/document.xml.rels"):
            self.assertIn(part, names)
        self.assertIsNone(z.testzip())

    def test_headings_bullets_unicode_and_xml_are_preserved(self):
        z = self._open(docgen.render_docx(
            "# Vezet\u0151i jelent\u00e9s\n\n## Eredm\u00e9nyek\n- N\u00f6veked\u00e9s < 5% & stabil"))
        body = z.read("word/document.xml").decode("utf-8")
        self.assertIn('<w:pStyle w:val="Heading1"/>', body)
        self.assertIn('<w:pStyle w:val="Heading2"/>', body)
        self.assertIn('<w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t xml:space="preserve">'
                      "N\u00f6veked\u00e9s &lt; 5% &amp; stabil", body)
        self.assertNotIn("\u2022", body)
        self.assertIn("Vezet\u0151i jelent\u00e9s", body)

    def test_lists_use_word_numbering_and_markers_become_styles(self):
        text = ("### R\u00e9szletek\n\n1. egy\n2. **kett\u0151**\n\nk\u00f6zte\n\n3. h\u00e1rom\n\n"
                "- pont *d\u0151lt*\n  - al-pont\n\n1. \u00fajra\n\n7. h\u00e9t")
        z = self._open(docgen.render_docx(text))
        body = z.read("word/document.xml").decode("utf-8")
        numbering = z.read("word/numbering.xml").decode("utf-8")
        self.assertIn("word/numbering.xml", z.read("[Content_Types].xml").decode("utf-8"))
        self.assertIn("numbering.xml", z.read("word/_rels/document.xml.rels").decode("utf-8"))
        root = ET.fromstring(body)
        styles = [p.find("w:pPr/w:pStyle", W).get(W_VAL) if p.find("w:pPr/w:pStyle", W)
                  is not None else "" for p in root.iter("{%s}p" % _WNS)]
        self.assertEqual(["Heading3", "ListNumber", "ListNumber", "", "ListNumber",
                          "ListBullet", "ListBullet", "ListNumber", "ListNumber"], styles)
        num_ids = [p.find("w:pPr/w:numPr/w:numId", W).get(W_VAL)
                   for p in root.iter("{%s}p" % _WNS)
                   if p.find("w:pPr/w:pStyle", W) is not None
                   and p.find("w:pPr/w:pStyle", W).get(W_VAL) == "ListNumber"]
        # "3." after "közte" continues the list; "1." and "7." start new ones.
        self.assertEqual(1, len(set(num_ids[:3])))
        self.assertEqual(3, len(set(num_ids)))
        self.assertIn('<w:startOverride w:val="7"/>', numbering)
        self.assertIn('<w:ilvl w:val="1"/>', body)
        self.assertIn("<w:b/></w:rPr><w:t xml:space=\"preserve\">kett\u0151", body)
        self.assertIn("<w:i/></w:rPr><w:t xml:space=\"preserve\">d\u0151lt", body)
        self.assertNotIn("**", body)
        self.assertNotIn("1. egy", body)

    def test_the_audit_block_is_small_grey_text_at_the_end(self):
        z = self._open(docgen.render_docx(
            "V\u00e1lasz.\n\n---\n**Adatkontroll & Audit Info**\n* Audit ID: abc123"))
        body = z.read("word/document.xml").decode("utf-8")
        self.assertIn('<w:color w:val="7F7F7F"/><w:sz w:val="16"/><w:szCs w:val="16"/></w:rPr>'
                      '<w:t xml:space="preserve">Audit ID: abc123', body)
        self.assertNotIn("ListBullet", body)
        self.assertLess(body.index("V\u00e1lasz."), body.index("Audit ID"))

    def test_title_is_added_when_text_has_no_main_heading(self):
        z = self._open(docgen.render_docx("body", title="Decision memo"))
        body = z.read("word/document.xml").decode("utf-8")
        self.assertIn("Decision memo", body)
        self.assertIn("body", body)

    def test_a_saved_answer_keeps_its_line_breaks_headings_and_signature_lines(self):
        # E45: a contract draft written with bold lines, <br> and a signature table
        text = ("**KERETSZERZ\u0150D\u00c9S**\n\n**1. A szerz\u0151d\u00e9s t\u00e1rgya**\n"
                "A Sz\u00e1ll\u00edt\u00f3 ac\u00e9lt sz\u00e1ll\u00edt.<br>Hat\u00e1ly: 2027.\n\n"
                "| Megrendel\u0151 | Sz\u00e1ll\u00edt\u00f3 |\n| --- | --- |\n"
                "| ______________________<br>K\u00e9pvisel\u0151je | ____<br/>N\u00e9v |\n\n"
                "______________________\n\n---\n**Adatkontroll & Audit Info:**\n"
                "* **Confidence Score:** 84% (amber)\n* **Audit ID:** abc123")
        blob, _ = docgen.render(text, "docx", title="ai-answer", lang="hu", answer=True)
        body = self._open(blob).read("word/document.xml").decode("utf-8")
        root = ET.fromstring(body)
        styles = [p.find("w:pPr/w:pStyle", W).get(W_VAL) if p.find("w:pPr/w:pStyle", W)
                  is not None else "" for p in root.iter("{%s}p" % _WNS)]
        self.assertEqual(styles[:2], ["Heading1", "Heading2"])
        for gone in ("&lt;br", "<br", "Adatkontroll", "Audit ID", "Confidence", "ai-answer"):
            self.assertNotIn(gone, body, gone)
        self.assertIn(">A Sz\u00e1ll\u00edt\u00f3 ac\u00e9lt sz\u00e1ll\u00edt.<", body)
        self.assertIn(">Hat\u00e1ly: 2027.<", body)
        self.assertIn("______________________</w:t><w:br/><w:t xml:space=\"preserve\">"
                      "K\u00e9pvisel\u0151je", body)
        self.assertIn(">______________________<", body)
        self.assertNotIn("w:val=\"bottom\" w:sz", body.split("</w:tbl>")[-1])
        with _standard_fonts():
            pdf, _ = docgen.render(text, "pdf", lang="hu", answer=True)
        self.assertNotIn(b"Audit ID", pdf)
        self.assertNotIn(b"<br", pdf)
        txt, _ = docgen.render(text, "txt", answer=True)
        self.assertNotIn(b"<br", txt)
        self.assertNotIn(b"Audit ID", txt)

    def test_double_underscores_inside_a_name_stay_as_written(self):
        # R-A5: "UC04__partner" lost its underscores to a bold span that ran to the next "__"
        self.assertEqual(docgen.inline_runs("UC04__partner.docx and UC05__other.pdf"),
                         [("UC04__partner.docx and UC05__other.pdf", "")])
        self.assertEqual(docgen.inline_runs("a __bold__ word"),
                         [("a ", ""), ("bold", "b"), (" word", "")])

    def test_a_saved_answer_leaves_the_counting_note_out(self):
        text = ("Összesen 3 hívás.\n\n> Számolási megjegyzés: ez a válasz 2 visszakeresett "
                "részleten alapul (1 dokumentumból), nem az Ön számára látható dokumentumok "
                "minden rekordján.\n\n---\n**Adatkontroll & Audit Info**\n* Audit ID: abc123")
        for fmt in ("docx", "txt"):
            blob, _ = docgen.render(text, fmt, lang="hu", answer=True)
            raw = self._open(blob).read("word/document.xml") if fmt == "docx" else blob
            self.assertIn("Összesen".encode("utf-8"), raw)
            self.assertNotIn("Számolási".encode("utf-8"), raw)
        blob, _ = docgen.render(text, "txt")
        self.assertIn("Számolási".encode("utf-8"), blob)

    def test_the_audit_block_stays_in_a_document_that_is_not_a_saved_answer(self):
        blob, _ = docgen.render("V\u00e1lasz.\n\n---\n**Adatkontroll & Audit Info**\n"
                                "* Audit ID: abc123", "docx")
        self.assertIn("Audit ID: abc123",
                      self._open(blob).read("word/document.xml").decode("utf-8"))

    def test_an_audit_block_the_model_wrote_is_not_saved(self):
        # Q10: copied from an earlier saved answer, it stood above the box's own footer.
        text = ("| TAN-FM-19044 | 2027-01-12 |\n\n---\n**Adatkontroll & Audit Info:**\n"
                "* **Audit ID:** 0ldaudit01\n\n## Adatkontroll folyamat\n- Havi egyeztetés\n\n"
                "---\n**Adatkontroll & Audit Info:**\n* **Audit ID:** abc123")
        body = self._open(docgen.render(text, "docx", answer=True)[0]) \
            .read("word/document.xml").decode("utf-8")
        for gone in ("Audit ID", "0ldaudit01", "abc123"):
            self.assertNotIn(gone, body)
        # A heading of the user's own topic is not the box's block.
        self.assertIn("Adatkontroll folyamat", body)
        self.assertIn("Havi egyeztetés", body)
        self.assertTrue(docgen.has_audit(text))
        self.assertFalse(docgen.has_audit("## Adatkontroll folyamat\n- Havi egyeztetés"))

    def test_content_type_is_wordprocessingml(self):
        self.assertEqual(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            docgen.content_type("docx"))

    def test_pipe_tables_become_word_tables_with_a_repeated_header(self):
        text = ("# R\n\n| Gép | OEE |\n|---|---:|\n| M1 | 61,5% |\n| M2 & <x> | 70,2% |\n"
                "after\n\n| 1 | 2 |\n| 3 | 4 |")
        body = self._open(docgen.render_docx(text)).read("word/document.xml").decode("utf-8")
        root = ET.fromstring(body)
        tables = root.findall(".//w:tbl", W)
        self.assertEqual(2, len(tables))
        rows = tables[0].findall("w:tr", W)
        self.assertEqual(3, len(rows))
        self.assertIsNotNone(rows[0].find("w:trPr/w:tblHeader", W))
        self.assertEqual(["Gép", "OEE"], ["".join(t.text for t in tc.iter(W_T))
                                          for tc in rows[0].findall("w:tc", W)])
        self.assertEqual("M2 & <x>", "".join(t.text for t in rows[2].findall("w:tc", W)[0]
                                              .iter(W_T)))
        self.assertEqual("right", rows[1].findall("w:tc", W)[1].find("w:p/w:pPr/w:jc", W)
                         .get(W_VAL))
        # No separator line: no header row; numbers are right-aligned by themselves.
        second = tables[1].findall("w:tr", W)
        self.assertEqual(2, len(second))
        self.assertIsNone(second[0].find("w:trPr/w:tblHeader", W))
        self.assertEqual("right", second[0].findall("w:tc", W)[0].find("w:p/w:pPr/w:jc", W)
                         .get(W_VAL))
        self.assertNotIn("Consolas", body)
        self.assertIn("after", body)

    def test_the_pdf_keeps_pipe_tables_as_text_lines(self):
        blocks = docgen.parse_blocks("| a | b |\n|---|---|\n| 1 | 2 |")
        self.assertEqual(["mono"] * 3, [kind for kind, _ in blocks])

    def test_a_wide_table_gets_a_smaller_font(self):
        xml = docgen.docx_table(["c%d" % i for i in range(12)], [["1"] * 12])
        self.assertNotIn("<w:sz ", xml)
        xml = docgen.docx_table(["c%d" % i for i in range(12)], [["1"] * 12],
                                size=docgen.table_font_size(12))
        self.assertIn('<w:sz w:val="16"/>', xml)
        self.assertIsNone(docgen.table_font_size(5))


class PptxTest(unittest.TestCase):
    def _open(self, blob):
        return zipfile.ZipFile(io.BytesIO(blob))

    def test_package_has_the_required_parts(self):
        z = self._open(docgen.render_pptx("# Deck\n\n## Slide 1: Intro\n- one"))
        names = set(z.namelist())
        for part in ("[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml",
                     "ppt/_rels/presentation.xml.rels",
                     "ppt/slideMasters/slideMaster1.xml",
                     "ppt/slideLayouts/slideLayout1.xml", "ppt/theme/theme1.xml",
                     "ppt/slides/slide1.xml", "ppt/slides/_rels/slide1.xml.rels"):
            self.assertIn(part, names)
        self.assertIsNone(z.testzip())

    def test_one_slide_per_heading_with_its_text(self):
        blob = docgen.render_pptx(
            "# Deck\n\n## Slide 1: Intro\n- first\n\n## Slide 2: Close\n- last")
        z = self._open(blob)
        self.assertIn("ppt/slides/slide2.xml", z.namelist())
        self.assertIn("<a:t>Intro</a:t>", z.read("ppt/slides/slide1.xml").decode())
        self.assertIn("<a:t>first</a:t>", z.read("ppt/slides/slide1.xml").decode())
        self.assertIn("<a:t>last</a:t>", z.read("ppt/slides/slide2.xml").decode())
        rels = z.read("ppt/_rels/presentation.xml.rels").decode()
        self.assertIn("slides/slide2.xml", rels)

    def test_xml_special_characters_are_escaped(self):
        z = self._open(docgen.render_pptx("## Q1\n- margin < 5% & rising"))
        body = z.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertIn("margin &lt; 5% &amp; rising", body)

    def test_16_9_slide_size(self):
        z = self._open(docgen.render_pptx("## One"))
        self.assertIn('cx="12192000" cy="6858000"',
                      z.read("ppt/presentation.xml").decode())

    def test_notes_size_is_in_the_presentationml_namespace(self):
        # Google Slides' importer reads notesSz and rejects the file when it is
        # not <p:notesSz> ("Nem sikerült megnyitni a fájlt", punchNotesSize).
        pres = self._open(docgen.render_pptx("## One")).read(
            "ppt/presentation.xml").decode()
        self.assertIn('<p:notesSz cx="6858000" cy="9144000"/>', pres)
        self.assertNotIn("a:notesSz", pres)

    def test_every_relationship_target_exists(self):
        z = self._open(docgen.render_pptx("## One\n- a\n\n## Two\n- b"))
        names = set(z.namelist())
        for part in names:
            if not part.endswith(".rels"):
                continue
            base = posixpath.dirname(posixpath.dirname(part))
            for target in re.findall(r'Target="([^"]+)"',
                                     z.read(part).decode()):
                resolved = posixpath.normpath(posixpath.join(base, target))
                self.assertIn(resolved, names, "%s -> %s" % (part, target))

    def test_a_chart_line_is_a_native_chart(self):
        z = self._open(docgen.render_pptx(
            "## Revenue\n- Chart: Q1 = 13.2 | Q2 = 14.7 | unit: EUR million"))
        slide = z.read("ppt/slides/slide1.xml").decode()
        rels = z.read("ppt/slides/_rels/slide1.xml.rels").decode()
        self.assertIn('uri="http://schemas.openxmlformats.org/drawingml/2006/chart"', slide)
        self.assertIn('Target="../charts/chart1.xml"', rels)
        self.assertIn('/ppt/charts/chart1.xml', z.read("[Content_Types].xml").decode())
        chart = z.read("ppt/charts/chart1.xml").decode()
        self.assertIn("<c:barChart>", chart)
        self.assertIn("<a:t>13.2</a:t>", chart)
        self.assertIn("<c:v>Q2</c:v>", chart)
        self.assertIn("<a:t>EUR million</a:t>", chart)
        self.assertNotIn("<a:t>Chart:", slide)

    def test_a_narrow_band_far_from_zero_crops_the_axis(self):
        z = self._open(docgen.render_pptx(
            "## Availability\n- Chart: Q1 = 99.8 | Q2 = 99.87 | Q3 = 99.79 | unit: %"))
        self.assertIn('<c:min val="99.74"/>', z.read("ppt/charts/chart1.xml").decode())

    def test_a_zero_based_range_keeps_the_zero_axis(self):
        z = self._open(docgen.render_pptx(
            "## Interventions\n- Chart: Q1 = 17 | Q2 = 20 | Q3 = 42"))
        self.assertNotIn("<c:min ", z.read("ppt/charts/chart1.xml").decode())


class PptxAnswerTest(unittest.TestCase):
    ANSWER = ("\u00cdme a k\u00e9rt prezent\u00e1ci\u00f3:\n\n## \u00dczleti helyzet\n"
              "- A bev\u00e9tel 12 M Ft\n\n## K\u00f6vetkez\u0151 l\u00e9p\u00e9sek\n"
              "- Szerz\u0151d\u00e9s\u00edr\u00e1s\n\n---\n**Adatkontroll & Audit Info:**\n"
              "* **Confidence Score:** 84% (amber)\n* **Audit ID:** abc123")

    def _slides(self, blob):
        z = zipfile.ZipFile(io.BytesIO(blob))
        self.assertIsNone(z.testzip())
        return z, sorted(n for n in z.namelist()
                         if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))

    def test_a_saved_office_answer_becomes_one_slide_per_heading(self):
        blob, fmt = docgen.render(self.ANSWER, "pptx", title="ai-answer", answer=True)
        self.assertEqual("pptx", fmt)
        z, slides = self._slides(blob)
        # AH2: the cover (the title) first
        self.assertEqual(3, len(slides))
        self.assertIn("<a:t>ai-answer</a:t>", z.read(slides[0]).decode("utf-8"))
        first = z.read(slides[1]).decode("utf-8")
        self.assertIn("<a:t>\u00dczleti helyzet</a:t>", first)
        self.assertIn("<a:t>A bev\u00e9tel 12 M Ft</a:t>", first)

    def test_the_courtesy_line_and_the_audit_block_stay_out_of_the_deck(self):
        blob, _ = docgen.render(self.ANSWER, "pptx", answer=True)
        z, slides = self._slides(blob)
        text = "".join(z.read(n).decode("utf-8") for n in slides)
        for gone in ("\u00cdme a k\u00e9rt", "Adatkontroll", "Audit ID", "Confidence"):
            self.assertNotIn(gone, text, gone)

    def test_without_the_answer_flag_the_audit_block_is_kept(self):
        blob, _ = docgen.render(self.ANSWER, "pptx")
        z, slides = self._slides(blob)
        self.assertIn("Audit ID", "".join(z.read(n).decode("utf-8") for n in slides))

    def test_a_markdown_table_is_a_native_table(self):
        # AH2 (H2): the table was the raw "| Pont | .. |---|" text on the slides
        text = ("## Pontok\n\n| Pont | V2 | V3 |\n|---|---|---:|\n| 1.4 | a | 10 |\n"
                "| 6.2 | b | 20 |\n\nA t\u00e1bla ut\u00e1n.\n\n## Wide\n\n| %s |\n|%s\n| %s |"
                % (" | ".join("H%d" % i for i in range(8)), "---|" * 8,
                   " | ".join("c%d" % i for i in range(8))))
        _, slides = docgen.parse_slides(text, "hu")
        self.assertEqual([s["title"] for s in slides], ["Pontok", "Pontok", "Wide"])
        self.assertEqual(slides[0]["table"], {"header": ["Pont", "V2", "V3"],
                                              "rows": [["1.4", "a", "10"], ["6.2", "b", "20"]],
                                              "align": [None, None, "r"]})
        self.assertEqual(slides[1]["body"], ["A t\u00e1bla ut\u00e1n."])
        self.assertEqual(slides[2]["table"]["header"], ["H0", "H1", "H2", "H5", "H6", "H7"])
        self.assertEqual(slides[2]["note"], "A t\u00e1bl\u00e1zat 8 oszlop\u00e1b\u00f3l 6 "
                                            "l\u00e1that\u00f3.")
        blob, _ = docgen.render(text, "pptx", title="T", answer=True, lang="hu")
        z, names = self._slides(blob)
        xml = "".join(z.read(n).decode("utf-8") for n in names)
        self.assertNotIn("|---", xml)
        self.assertNotIn("| Pont", xml)
        self.assertEqual(xml.count("<a:tbl>"), 2)
        self.assertNotIn('lang="en-US"', xml)

    def test_the_headings_of_every_level_and_the_numbered_points_are_no_markdown_on_a_slide(self):
        # 50/5 (AI6, .64 Matrix pptx): a raw "### " line and "1." numbers stayed in the text
        text = ("## Telefon\n\nA sz\u00e1mot h\u00e1rman haszn\u00e1lj\u00e1k.\n\n"
                "### \u00d6sszek\u00f6t\u0151 elemek\n1. K\u00f6z\u00f6s sz\u00e1m \u2013 mind.\n"
                "2. K\u00f6z\u00f6s tan\u00fa.\n\n---\n> Megjegyz\u00e9s")
        _, slides = docgen.parse_slides(text, "hu")
        self.assertEqual([s["title"] for s in slides], ["Telefon", "\u00d6sszek\u00f6t\u0151 elemek"])
        self.assertEqual(slides[1]["bullets"], ["K\u00f6z\u00f6s sz\u00e1m \u2013 mind.",
                                                "K\u00f6z\u00f6s tan\u00fa."])
        self.assertEqual(slides[1]["body"], ["Megjegyz\u00e9s"])

    def test_a_deck_without_a_title_is_named_by_its_file_and_a_table_of_figures_is_drawn(self):
        self.assertEqual(docgen.name_title("2026-12-13 04-01 Szerz\u0151d\u00e9s \u00f6sszevet\u00e9s.pptx"),
                         "Szerz\u0151d\u00e9s \u00f6sszevet\u00e9s")
        text = ("## Bev\u00e9tel\n\n| R\u00e9gi\u00f3 | \u00d6sszeg | Pont |\n|---|---:|---|\n"
                "| \u00c9szak | 12,5 M Ft | 1.4 |\n| D\u00e9l | 8 M Ft | 1.5 |\n"
                "| Kelet | 20 M Ft | 1.6 |\n\n## A\n- a\n\n## B\n- b")
        deck = docgen.answer_deck(docgen.parse_slides(text, "hu")[1], "T\u00e1bla", "hu")
        self.assertEqual([s["title"] for s in deck],
                         ["T\u00e1bla", "\u00d6sszefoglal\u00f3", "Bev\u00e9tel", "\u00d6sszeg", "A", "B"])
        self.assertEqual(deck[1]["bullets"][0], "Bev\u00e9tel: 3 sor: \u00c9szak, D\u00e9l, Kelet")
        chart = deck[3]
        self.assertEqual([p["label"] for p in chart["chart"]["points"]], ["\u00c9szak", "D\u00e9l", "Kelet"])
        self.assertEqual(chart["needs"], "chart_layout")
        self.assertEqual(chart["bullets"][0], "Legnagyobb: Kelet (20 M Ft)")
        # a column of clause numbers is no figure; a first slide with the cover's title is the overview
        plain = docgen.parse_slides("## Pontok\n\n| A | B |\n|---|---|\n| x | 1.4 |\n| y | 1.5 |\n"
                                    "| z | 1.6 |", "en")[1]
        self.assertFalse(any(s.get("chart") for s in docgen.answer_deck(plain, "Pontok", "en")))
        self.assertEqual(docgen.answer_deck([{"title": "Pontok", "bullets": ["a"], "body": []}],
                                            "Pontok", "hu")[1]["title"], "\u00c1ttekint\u00e9s")

    def test_a_long_first_sentence_is_not_cut_in_a_summary_line(self):
        sentence = ("A felelősségkorlát, az adatkezelés, a joghatóság és jogvita, "
                    "valamint ezeket érintő definíciók piros szintűek: csak partner "
                    "engedhet, írásban.")
        self.assertEqual(docgen.gist(sentence), sentence)
        self.assertEqual(docgen.gist(sentence, 90), "Csak partner engedhet, írásban.")

    def test_the_deck_has_a_cover_a_summary_and_the_sources_last(self):
        # AH2 (H3): the saved answer had no cover and no summary
        text = ("## Szintek\n\nA piros szint\u0171 elt\u00e9r\u00e9s partneri. M\u00e1sodik "
                "mondat.\n\n## Pontok\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## Kock\u00e1zat\n\n"
                "- Nincs j\u00f3v\u00e1hagy\u00e1s.")
        deck = docgen.answer_deck(docgen.parse_slides(text, "hu")[1] + [
            {"title": "Forr\u00e1sok", "bullets": ["a.pdf"], "body": []}], "Elt\u00e9r\u00e9sek",
            "hu")
        self.assertEqual([s["title"] for s in deck],
                         ["Elt\u00e9r\u00e9sek", "\u00d6sszefoglal\u00f3", "Szintek", "Pontok",
                          "Kock\u00e1zat", "Forr\u00e1sok"])
        self.assertTrue(deck[0]["cover"])
        self.assertTrue(deck[-1]["final"])
        self.assertEqual(deck[1]["bullets"], [
            "Szintek: A piros szint\u0171 elt\u00e9r\u00e9s partneri.",
            "Pontok: 1 sor a t\u00e1bl\u00e1zatban", "Kock\u00e1zat: Nincs j\u00f3v\u00e1hagy\u00e1s."])
        # two content slides: no summary; no title: no cover
        two = docgen.parse_slides("## A\n- a\n\n## B\n- b")[1]
        self.assertEqual([s["title"] for s in docgen.answer_deck(two, "", "en")], ["A", "B"])


class PptxMasterRenderTest(unittest.TestCase):
    """E32 S5: a saved answer on a company slide master; without one nothing changes."""
    ANSWER = PptxAnswerTest.ANSWER

    @staticmethod
    def master():
        sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
        import ooxml_guard
        import template_set
        raw = template_set.pptx([{"layout": "title", "title": "Q3 old", "lines": ["old"]}],
                                "Master", template=True)
        return ooxml_guard.check(raw, "pptx", name="master.potx"), template_set.LOGO

    def test_the_answer_goes_on_the_masters_layouts_with_its_logo(self):
        master, logo = self.master()
        blob, fmt = docgen.render(self.ANSWER, "pptx", answer=True, master=master)
        self.assertEqual("pptx", fmt)
        z = zipfile.ZipFile(io.BytesIO(blob))
        self.assertEqual(logo, z.read("ppt/media/logo.png"))
        slides = sorted(n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        self.assertEqual(2, len(slides))
        first = z.read(slides[0]).decode("utf-8")
        self.assertIn('<p:ph type="body" idx="1"/>', first)
        self.assertIn("A bev\u00e9tel 12 M Ft", first)
        everything = b"".join(z.read(n) for n in z.namelist())
        for gone in (b"Q3 old", b"Audit ID", "\u00cdme a k\u00e9rt".encode()):
            self.assertNotIn(gone, everything)

    def test_without_a_master_the_look_is_the_same_as_before(self):
        plain, _ = docgen.render(self.ANSWER, "pptx", answer=True)
        again, _ = docgen.render(self.ANSWER, "pptx", answer=True, master=None)
        self.assertEqual(plain, again)
        self.assertFalse(any(n.startswith("ppt/media")
                             for n in zipfile.ZipFile(io.BytesIO(plain)).namelist()))

    def test_a_master_that_cannot_carry_slides_leaves_the_builtin_look(self):
        import ooxml_guard
        builtin = ooxml_guard.check(docgen.builtin_template(layouts=("titleOnly",)), "pptx",
                                    name="a.pptx")
        plain, _ = docgen.render(self.ANSWER, "pptx", answer=True)
        blob, _ = docgen.render(self.ANSWER, "pptx", answer=True, master=builtin)
        self.assertEqual(plain, blob)

    def test_other_formats_ignore_a_master(self):
        master, _ = self.master()
        self.assertEqual(docgen.render("# T\n\nbody", "md", master=master)[0], b"# T\n\nbody")


class RenderTest(unittest.TestCase):
    def test_md_is_verbatim_and_txt_is_stripped(self):
        blob, fmt = docgen.render("**hi** there", "md")
        self.assertEqual(("**hi** there", "md"), (blob.decode("utf-8"), fmt))
        blob, fmt = docgen.render("**hi** there", "txt")
        self.assertEqual(("hi there", "txt"), (blob.decode("utf-8"), fmt))

    def test_unknown_format_falls_back_to_md(self):
        blob, fmt = docgen.render("x", "xlsx")
        self.assertEqual(("x", "md"), (blob.decode("utf-8"), fmt))

    def test_docx_dispatches_to_ooxml_renderer(self):
        blob, fmt = docgen.render("# Report\n\nbody", "docx")
        self.assertEqual("docx", fmt)
        self.assertEqual(b"PK", blob[:2])
        self.assertIn("word/document.xml", zipfile.ZipFile(io.BytesIO(blob)).namelist())

    def test_utf8_round_trip_for_md(self):
        blob, _ = docgen.render("\u0151rl\u0151 \u00e1rv\u00edzt\u0171r\u0151", "md")
        self.assertEqual("\u0151rl\u0151 \u00e1rv\u00edzt\u0171r\u0151",
                         blob.decode("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
