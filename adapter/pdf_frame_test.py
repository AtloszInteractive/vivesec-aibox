"""AH1: the PDF in the organisation's Word frame (pdf_frame.py, docgen.render_pdf):
the frame's page, headers and footers with their fields, colours, table style
and font stand-in; the built-in look for a frame that cannot be read."""
import io
import os
import re
import unittest
import zipfile
from unittest import mock

import company_logo
import docgen
import pdffont
import templates
import templates_test
from company_logo_test import png

W, R, A = templates.W, templates.R, templates.A


def _standard_fonts():
    return mock.patch.object(pdffont, "FONT_DIRS", [])


STYLES = (
    '<w:styles xmlns:w="%s"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial"/>'
    '<w:color w:val="1A1A1A"/><w:sz w:val="21"/></w:rPr></w:rPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '</w:style><w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
    '<w:basedOn w:val="Normal"/><w:rPr><w:b/><w:color w:val="8C49E9"/><w:sz w:val="26"/>'
    '</w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/>'
    '<w:basedOn w:val="Normal"/><w:pPr><w:tabs><w:tab w:val="right" w:pos="9638"/></w:tabs>'
    '</w:pPr><w:rPr><w:color w:val="526071"/><w:sz w:val="14"/></w:rPr></w:style>'
    '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name '
    'w:val="Normal Table"/></w:style>'
    '<w:style w:type="table" w:styleId="Grid"><w:name w:val="Table Grid"/><w:basedOn '
    'w:val="TableNormal"/><w:tblPr><w:tblBorders><w:bottom w:val="single" w:sz="8" '
    'w:color="8C49E9"/><w:insideH w:val="single" w:sz="4" w:color="D9D2E9"/></w:tblBorders>'
    '</w:tblPr><w:tblStylePr w:type="firstRow"><w:rPr><w:color w:val="FFFFFF"/></w:rPr>'
    '<w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="071625"/></w:tcPr></w:tblStylePr>'
    '</w:style><w:style w:type="table" w:styleId="Own"><w:name w:val="Own table"/>'
    '<w:basedOn w:val="Grid"/><w:qFormat/></w:style></w:styles>') % W
FOOTER = (
    '<w:ftr xmlns:w="%s"><w:p><w:pPr><w:pStyle w:val="Footer"/><w:pBdr><w:top w:val="single" '
    'w:sz="4" w:space="6" w:color="D9D2E9"/></w:pBdr></w:pPr><w:r><w:t>Example Kft. '
    '\u00b7 Ad\u00f3sz\u00e1m: 12345678-2-03</w:t></w:r><w:r><w:tab/></w:r><w:fldSimple '
    'w:instr=" PAGE "><w:r><w:rPr><w:b/><w:color w:val="8C49E9"/></w:rPr><w:t>1</w:t></w:r>'
    '</w:fldSimple><w:r><w:t xml:space="preserve"> / </w:t></w:r><w:fldSimple '
    'w:instr=" NUMPAGES "><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>') % W
HEADER = (
    '<w:hdr xmlns:w="%s" xmlns:r="%s" xmlns:wp="http://schemas.openxmlformats.org/'
    'drawingml/2006/wordprocessingDrawing" xmlns:a="%s"><w:p><w:r><w:drawing><wp:inline>'
    '<wp:extent cx="1270000" cy="381000"/><a:graphic><a:graphicData><a:blip r:embed="rIdLogo"/>'
    '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r><w:r><w:ptab '
    'w:relativeTo="margin" w:alignment="right" w:leader="none"/></w:r><w:r><w:t>Safe data. '
    'Working AI.</w:t></w:r></w:p></w:hdr>') % (W, R, A)
DOCUMENT = (
    '<w:document xmlns:w="%s" xmlns:r="%s"><w:body><w:p/><w:sectPr>%s'
    '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1701" w:right="1134" w:bottom="1417" '
    'w:left="1134" w:header="567" w:footer="510" w:gutter="0"/></w:sectPr></w:body>'
    '</w:document>')
REFS = ('<w:headerReference w:type="default" r:id="rId8"/>'
        '<w:footerReference w:type="default" r:id="rId9"/>')


def company_frame(refs=REFS, **over):
    parts = {"word/document.xml": DOCUMENT % (W, R, refs), "word/styles.xml": STYLES,
             "word/settings.xml": '<w:settings xmlns:w="%s"/>' % W,
             "word/_rels/settings.xml.rels": None, "word/header1.xml": HEADER,
             "word/_rels/header1.xml.rels": templates_test._rels(
                 ("rIdLogo", "image", "media/image1.png", False)),
             "word/footer1.xml": FOOTER, "word/media/image1.png": png(40, 12)}
    parts.update(over)
    return templates.read_docx_frame(templates_test.word_file(**parts))


TABLE = "## Points\n\n| Point | Old | New |\n|---|---|---|\n| 4.2 | 30 days | 60 days |\n"


class PdfFrameTest(unittest.TestCase):
    def test_the_pdf_takes_the_frames_header_footer_and_page(self):
        frame = company_frame()
        logo = company_logo.read(png(16, 16))
        with _standard_fonts():
            pdf, fmt = docgen.render("Body text.", "pdf", title="Report", frame=frame,
                                     lang="hu", logo=logo)
        self.assertEqual(fmt, "pdf")
        self.assertIn(b"(Safe data. Working AI.) Tj", pdf)
        self.assertIn(b"(Example Kft. \xb7 Ad\xf3sz\xe1m: 12345678-2-03) Tj", pdf)
        # the frame's PAGE / NUMPAGES fields, in the field run's own colour
        self.assertIn(b"0.55 0.29 0.91 rg 1 0 0 1", pdf)
        self.assertIn(b"(1) Tj", pdf)
        self.assertIn(b"( / ) Tj", pdf)
        # the frame's picture, not the company logo (the frame has a page header)
        self.assertIn(b"/XObject << /Im1 ", pdf)
        self.assertIn(b"/Width 40 /Height 12", pdf)
        self.assertNotIn(b"/Width 16 /Height 16", pdf)
        # no built-in footer line
        self.assertNotIn(b"Oldal 1 / 1", pdf)
        self.assertNotIn(b"(Report) Tj\nET", pdf)

    def test_colours_and_table_style_come_from_the_frame(self):
        with _standard_fonts():
            pdf = docgen.render_pdf(TABLE, frame=company_frame())
            plain = docgen.render_pdf(TABLE)
        self.assertIn(b"0.55 0.29 0.91 rg", pdf)          # the heading colour
        self.assertIn(b"0.1 0.1 0.1 rg", pdf)             # the body colour
        self.assertIn(b"q 0.03 0.09 0.15 rg", pdf)        # the header row's fill
        self.assertIn(b"1 1 1 rg 1 0 0 1", pdf)           # its white text
        self.assertIn(b"0.55 0.29 0.91 RG", pdf)          # the bottom rule
        self.assertNotIn(b"0.9 g", pdf)                   # not the built-in grey header
        self.assertIn(b"0.9 g", plain)

    def test_a_frame_without_header_or_footer_keeps_the_built_in_ones(self):
        frame = company_frame(refs="")
        logo = company_logo.read(png(16, 16))
        with _standard_fonts():
            pdf = docgen.render_pdf("x", title="T", lang="de", logo=logo, frame=frame)
        self.assertIn(b"(Seite 1 von 1) Tj", pdf)
        self.assertIn(b"/Width 16 /Height 16", pdf)

    def test_a_frame_that_cannot_be_read_gives_the_built_in_look(self):
        frame = company_frame()
        frame.parts["word/styles.xml"] = (b"<not xml", frame.parts["word/styles.xml"][1])
        with _standard_fonts():
            pdf = docgen.render_pdf("x", lang="en", frame=frame)
            plain = docgen.render_pdf("x", lang="en")
        self.assertEqual(pdf, plain)
        self.assertIn(b"(Page 1 of 1) Tj", pdf)

    def test_the_frames_page_size_and_margins(self):
        with _standard_fonts():
            landscape = docgen.render_pdf("x", frame=templates.read_docx_frame(
                templates_test.word_file()))
            long = docgen.render_pdf("\n\n".join("line %d" % i for i in range(80)),
                                     frame=company_frame())
        self.assertIn(b"/MediaBox [0 0 841.9 595.3]", landscape)
        spots = [(float(x), float(y)) for x, y in re.findall(
            rb"1 0 0 1 ([\d.]+) ([\d.]+) Tm \(line \d+\) Tj", long)]
        self.assertEqual({x for x, _ in spots}, {56.7})       # the 1134-twip left margin
        self.assertLess(max(y for _, y in spots), 841.9 - 85.05)  # below the 1701-twip top
        self.assertGreater(min(y for _, y in spots), 70.85)   # above the 1417-twip bottom

    def test_an_anchored_picture_floats_behind_the_text(self):
        anchored = HEADER.replace(
            '<wp:inline><wp:extent cx="1270000" cy="381000"/>',
            '<wp:anchor behindDoc="1"><wp:positionH relativeFrom="page"><wp:posOffset>0'
            '</wp:posOffset></wp:positionH><wp:positionV relativeFrom="page"><wp:posOffset>0'
            '</wp:posOffset></wp:positionV><wp:extent cx="7560310" cy="10692130"/>').replace(
            "</wp:inline>", "</wp:anchor>")
        with _standard_fonts():
            pdf = docgen.render_pdf("line 0", frame=company_frame(
                **{"word/header1.xml": anchored}))
        # the whole page, from its top left corner, drawn before the text
        self.assertIn(b"q 595.3 0 0 841.9 0 0 cm /Im1 Do Q", pdf)
        self.assertLess(pdf.index(b"/Im1 Do"), pdf.index(b"(line 0) Tj"))
        [y] = re.findall(rb"1 0 0 1 [\d.]+ ([\d.]+) Tm \(line 0\) Tj", pdf)
        self.assertLess(float(y), 841.9 - 85.05)
        self.assertGreater(float(y), 700)

    def test_the_docx_table_takes_the_frames_table_style(self):
        frame = company_frame()
        self.assertEqual(frame.styles["table"], "Own")
        with zipfile.ZipFile(io.BytesIO(docgen.render_docx(TABLE, frame=frame))) as z:
            document = z.read("word/document.xml").decode("utf-8")
        self.assertIn('<w:tblStyle w:val="Own"/>', document)
        self.assertNotIn("E7E6E6", document)
        self.assertNotIn("table", templates.read_docx_frame(templates_test.word_file()).styles)


@unittest.skipUnless(any(os.path.isfile(os.path.join(d, "LiberationSans-Regular.ttf"))
                         for d in ("/usr/share/fonts/truetype/liberation2",
                                   r"C:\Windows\Fonts")), "no Liberation Sans here")
class StandInFontTest(unittest.TestCase):
    def test_arial_is_set_in_liberation_sans(self):
        dirs = ["/usr/share/fonts/truetype/liberation2", r"C:\Windows\Fonts"] + \
            pdffont.FONT_DIRS
        with mock.patch.object(pdffont, "FONT_DIRS", dirs):
            pdf = docgen.render_pdf("\u0150r \u0171rlap", frame=company_frame())
        self.assertIn(b"+LiberationSans", pdf)
        self.assertIn(b"+LiberationSans-Bold", pdf)
        self.assertNotIn(b"+DejaVuSans ", pdf)


if __name__ == "__main__":
    unittest.main()
