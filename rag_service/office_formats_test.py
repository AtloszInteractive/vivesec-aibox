"""RTF, OpenDocument, EML and ZIP (R-Kö1): generated files in, verbatim text out.

Every sample is built here (zipfile, email, hand-written RTF); the malicious
ones too: a zip bomb, path traversal, a DTD in an ODT, an oversized attachment.

    python -m unittest office_formats_test
"""
import datetime
import email.message
import io
import os
import sys
import unittest
import zipfile
from unittest.mock import patch

os.environ.setdefault("VIVESEC_BACKEND", "fallback")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "poc"))
sys.path.insert(0, HERE)

import container_read  # noqa: E402
import document_extract as de  # noqa: E402
import extract  # noqa: E402
import store  # noqa: E402

SEP = " \u203a "

# -- builders -------------------------------------------------------------------------

RTF = (rb"{\rtf1\ansi\ansicpg1250\deff0{\fonttbl{\f0\fcharset238 Arial;}{\f1\fcharset0 Times;}}"
       rb"{\colortbl;\red0\green0\blue0;}{\*\generator Riched20;}{\info{\title Hidden}}"
       rb"\f0 \'c1rv\'edzt\'fbr\'f5 t\'fck\'f6rf\'far\'f3g\'e9p\par"
       rb"\uc1\u337?r\u369?k  k\'e9t sz\'f3k\'f6z\par"
       rb"{\field{\*\fldinst HYPERLINK \"http://x\"}{\fldrslt Link sz\'f6veg}}\par"
       rb"\trowd\cellx1000\cellx2000 T\'e9tel\cell \'d6sszeg\cell\row"
       rb"\trowd\cellx1000\cellx2000 Alma\cell 1 200\cell\row"
       rb"{\pict\pngblip 89504e47}{\header Fejl\'e9c}Utols\'f3\line sor\tab v\'e9ge}")

ODF_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"')
MIMETYPES = {"text": "application/vnd.oasis.opendocument.text",
             "spreadsheet": "application/vnd.oasis.opendocument.spreadsheet",
             "presentation": "application/vnd.oasis.opendocument.presentation"}


def odf(kind, body, styles="", prolog="", manifest=None):
    content = ('<?xml version="1.0" encoding="UTF-8"?>%s<office:document-content %s>'
               '<office:automatic-styles>%s</office:automatic-styles>'
               '<office:body><office:%s>%s</office:%s></office:body>'
               '</office:document-content>' % (prolog, ODF_NS, styles, kind, body, kind))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPES[kind])
        z.writestr("content.xml", content.encode("utf-8"))
        z.writestr("META-INF/manifest.xml", manifest or (
            '<?xml version="1.0"?><manifest:manifest xmlns:manifest='
            '"urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>'))
    return buffer.getvalue()


def row(*cells):
    return "<table:table-row>%s</table:table-row>" % "".join(cells)


def tc(text, **attrs):
    extra = "".join(' %s="%s"' % (k.replace("_", ":", 1).replace("_", "-"), v)
                    for k, v in attrs.items())
    return '<table:table-cell%s><text:p>%s</text:p></table:table-cell>' % (extra, text)


def num(value, kind="float", shown=None):
    return ('<table:table-cell office:value-type="%s" office:value="%s">'
            '<text:p>%s</text:p></table:table-cell>' % (kind, value, shown or value))


ODT_BODY = (
    '<text:h>Éves jelentés</text:h>'
    '<text:p>Első<text:s text:c="2"/>bekezdés<text:tab/>tab<text:note><text:note-body>'
    '<text:p>lábjegyzet</text:p></text:note-body></text:note></text:p>'
    '<text:list><text:list-item><text:p>Listaelem</text:p></text:list-item></text:list>'
    '<text:p>Bevételek</text:p>'
    '<table:table table:name="T1"><table:table-header-rows>'
    + row(tc("Régió"), tc("Összeg")) + '</table:table-header-rows>'
    + row(tc("Észak"), tc("1200")) + row(tc("Dél"), tc("800"))
    + '</table:table><text:p>Utána</text:p>')

ODS_BODY = (
    '<table:table table:name="Bevétel">'
    + row(tc("Negyedéves kimutatás"))
    + '<table:table-row table:number-rows-repeated="3"><table:table-cell '
      'table:number-columns-repeated="1024"/></table:table-row>'
    + row(tc("Régió"), tc("Összeg"), tc("Arány"), tc("Dátum"))
    + row(tc("Észak"), num(1200), num(0.25, "percentage", "25%"),
          '<table:table-cell office:value-type="date" office:date-value="2026-03-31">'
          '<text:p>2026.03.31</text:p></table:table-cell>',
          '<table:table-cell table:number-columns-repeated="16380"/>')
    + row(tc("Dél"), num(800.5), num(0.5, "percentage", "50%"), tc("#DIV/0!"))
    + '<table:table-row table:number-rows-repeated="1048000"><table:table-cell/></table:table-row>'
    + '</table:table>'
    '<table:table table:name="Rejtett" table:style-name="ta2">'
    + row(tc("Név"), tc("Kor")) + row(tc("Anna"), num(30)) + '</table:table>')
ODS_STYLES = ('<style:style style:name="ta2" style:family="table"><style:table-properties '
              'table:display="false"/></style:style>')

ODP_BODY = (
    '<draw:page draw:name="1"><draw:frame presentation:class="title"><draw:text-box>'
    '<text:p>Negyedéves áttekintés</text:p></draw:text-box></draw:frame>'
    '<draw:frame><draw:text-box><text:p>Fő üzenet</text:p></draw:text-box></draw:frame>'
    '<draw:frame><table:table>' + row(tc("Termék"), tc("Db")) + row(tc("Alma"), tc("3"))
    + row(tc("Körte"), tc("5")) + '</table:table></draw:frame>'
    '<presentation:notes><draw:frame><draw:text-box><text:p>Előadói jegyzet</text:p>'
    '</draw:text-box></draw:frame></presentation:notes></draw:page>'
    '<draw:page draw:name="2"><draw:frame><draw:text-box><text:p>Második dia</text:p>'
    '</draw:text-box></draw:frame></draw:page>')

CSV = "Név;Összeg\nKiss Anna;1200\nNagy Béla;800\n".encode("utf-8")


def eml(attachments=(), html=False, body="Szia!\n\nCsatolom a kimutatást.\n"):
    message = email.message.EmailMessage()
    message["From"] = "Kiss Anna <anna@example.hu>"
    message["To"] = "Nagy Béla <bela@example.hu>, cfo@example.hu"
    message["Cc"] = "audit@example.hu"
    message["Subject"] = "Negyedéves kimutatás – Q1"
    message["Date"] = "Mon, 30 Nov 2026 09:15:00 +0100"
    if html:
        message.set_content("<html><head><style>p{}</style></head><body><p>Kedves Béla,</p>"
                            "<p>a <b>Q1</b> adatok &amp; a t&aacute;bla:</p><table><tr><td>A"
                            "</td><td>1</td></tr></table></body></html>", subtype="html")
    else:
        message.set_content(body)
    for name, data, maintype, subtype in attachments:
        if maintype == "message":
            message.add_attachment(data)
        else:
            message.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return message.as_bytes()


def zipped(entries, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as z:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            info.compress_type = compression
            z.writestr(info, data)
    return buffer.getvalue()


def encrypt_flag(raw, name):
    """Sets the 'encrypted' bit of one entry in its local and central headers."""
    data = bytearray(raw)
    target = name.encode("utf-8")
    for signature, flag_at, name_at in ((b"PK\x03\x04", 6, 30), (b"PK\x01\x02", 8, 46)):
        start = 0
        while True:
            at = data.find(signature, start)
            if at < 0:
                break
            if bytes(data[at + name_at:at + name_at + len(target)]) == target:
                data[at + flag_at] |= 0x1
            start = at + 4
    return bytes(data)


def pages_text(pages):
    return "\n".join(text for _, _, text in pages)


# -- RTF ------------------------------------------------------------------------------

class RtfTest(unittest.TestCase):
    def test_the_text_comes_out_verbatim_with_the_code_page_and_unicode(self):
        [(number, section, text)] = extract.extract_pages(RTF, "levél.rtf")
        self.assertEqual((number, section), (1, "root"))
        self.assertEqual(text.split("\n"), [
            "Árvíztűrő tükörfúrógép", "őrűk  két szóköz", "Link szöveg",
            "Tétel | Összeg", "Alma | 1 200", "Utolsó", "sor\tvége"])
        for hidden in ("Arial", "Hidden", "Riched20", "HYPERLINK", "89504e47", "Fejléc", "\\"):
            self.assertNotIn(hidden, text)

    def test_the_work_pack_reads_the_same_text(self):
        document = de.extract_document(RTF, "levél.rtf")
        self.assertEqual(document["text"], extract.extract_pages(RTF, "a.rtf")[0][2])
        self.assertEqual(document["format"], "rtf")

    def test_a_file_that_is_not_rtf_is_refused(self):
        with self.assertRaises(extract.ExtractionError):
            extract.extract_pages(b"plain text", "a.rtf")
        with self.assertRaises(de.ExtractionError):
            de.extract_document(b"plain text", "a.rtf")

    def test_binary_data_is_skipped_unread(self):
        raw = rb"{\rtf1 A{\pict\bin4 }{}\}B}" + rb"\par C}"
        self.assertEqual(extract.extract_pages(raw, "a.rtf")[0][2], "AB\nC")


# -- OpenDocument ---------------------------------------------------------------------

class OdtTest(unittest.TestCase):
    def test_paragraphs_and_the_table_go_to_the_engine(self):
        document = de.extract_document(odf("text", ODT_BODY), "jelentés.odt")
        [table] = document["tables"]
        self.assertEqual(table["header"], ["Régió", "Összeg"])
        self.assertEqual(table["rows"], [["Észak", "1200"], ["Dél", "800"]])
        self.assertEqual(table["source"]["title"], "Bevételek")
        self.assertEqual(table["source"]["format"], "odt")
        text = document["text"]
        self.assertIn("Éves jelentés", text)
        self.assertIn("Listaelem", text)
        self.assertIn("[Table 1: Bevételek]", text)
        self.assertNotIn("lábjegyzet", text)

    def test_the_index_keeps_spaces_and_tabs_as_written(self):
        text = pages_text(extract.extract_pages(odf("text", ODT_BODY), "j.odt"))
        self.assertIn("Első  bekezdés\ttab", text)
        self.assertIn("Régió | Összeg\nÉszak | 1200", text)

    def test_a_dtd_is_refused(self):
        raw = odf("text", "<text:p>&x;</text:p>",
                  prolog='<!DOCTYPE office:document-content [<!ENTITY x "boom">]>')
        with self.assertRaises(extract.ExtractionError) as caught:
            extract.extract_pages(raw, "a.odt")
        self.assertIn("DTD", str(caught.exception))
        with self.assertRaises(de.ExtractionError):
            de.extract_document(raw, "a.odt")

    def test_an_external_entity_is_never_followed(self):
        raw = odf("text", "<text:p>&x;</text:p>",
                  prolog='<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>')
        with self.assertRaises(extract.ExtractionError):
            extract.extract_pages(raw, "a.odt")

    def test_a_password_protected_document_says_so(self):
        manifest = ('<?xml version="1.0"?><manifest:manifest xmlns:manifest='
                    '"urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry '
                    'manifest:full-path="content.xml"><manifest:encryption-data/>'
                    '</manifest:file-entry></manifest:manifest>')
        with self.assertRaises(de.ExtractionError) as caught:
            de.extract_document(odf("text", "<text:p>x</text:p>", manifest=manifest), "a.odt")
        self.assertIn("password", str(caught.exception))

    def test_a_content_part_over_the_limit_is_refused_before_it_is_read(self):
        raw = odf("text", "<text:p>%s</text:p>" % ("a" * 5000))
        with patch.object(de, "MAX_BYTES", 100), patch.object(de, "UNPACK_RATIO", 10):
            with self.assertRaises(de.TooLarge):
                de.extract_document(raw, "a.odt")


class OdsTest(unittest.TestCase):
    def test_a_sheet_goes_to_the_table_engine_like_xlsx(self):
        document = de.extract_document(odf("spreadsheet", ODS_BODY, ODS_STYLES), "bevétel.ods")
        first, hidden = document["tables"]
        self.assertEqual(first["name"], "bevétel Bevétel")
        self.assertEqual(first["header"], ["Régió", "Összeg", "Arány", "Dátum"])
        self.assertEqual(first["rows"], [["Észak", 1200, 0.25, datetime.datetime(2026, 3, 31)],
                                         ["Dél", 800.5, 0.5, None]])
        self.assertEqual(first["row_numbers"], [6, 7])
        self.assertEqual(first["source"]["header_row"], 5)
        self.assertEqual(first["source"]["notes"], ["Negyedéves kimutatás"])
        self.assertEqual(first["source"]["percent_columns"], ["C"])
        self.assertEqual(de.to_json(first["rows"][0][3]), "2026-03-31")
        self.assertTrue(hidden["source"]["hidden"])
        [errors] = [w for w in document["warnings"] if w["code"] == "error_values"]
        self.assertEqual(errors["cells"], ["D7"])

    def test_the_index_renders_each_sheet_as_a_page(self):
        pages = extract.extract_pages(odf("spreadsheet", ODS_BODY, ODS_STYLES), "b.ods")
        self.assertEqual([(n, s) for n, s, _ in pages], [(1, "Bevétel"), (2, "Rejtett")])
        self.assertIn("Columns: Régió | Összeg | Arány | Dátum", pages[0][2])
        self.assertIn("Régió: Észak; Összeg: 1200; Arány: 25%; Dátum: 2026-03-31", pages[0][2])
        self.assertTrue(extract.is_tabular("b.ods"))
        self.assertEqual(extract.header_lines("b.ods", pages[0][2]), 2)

    def test_repeated_rows_are_capped_by_the_row_budget(self):
        body = ('<table:table table:name="S">' + row(tc("A"), tc("B"))
                + '<table:table-row table:number-rows-repeated="2000000">'
                + tc("x") + num(1) + '</table:table-row></table:table>')
        document = de.extract_document(odf("spreadsheet", body), "s.ods", max_rows=50)
        [table] = document["tables"]
        self.assertEqual(len(table["rows"]), 50)
        self.assertEqual(table["rows_total"], 2000000)
        self.assertTrue(document["truncated"])


class OdpTest(unittest.TestCase):
    def test_slides_with_title_text_and_table(self):
        raw = odf("presentation", ODP_BODY)
        document = de.extract_document(raw, "deck.odp")
        [table] = document["tables"]
        self.assertEqual(table["header"], ["Termék", "Db"])
        self.assertEqual(table["source"]["slide"], 1)
        self.assertEqual(table["source"]["slide_title"], "Negyedéves áttekintés")
        self.assertIn("Slide 1: Negyedéves áttekintés\nFő üzenet", document["text"])
        self.assertIn("Slide 2\nMásodik dia", document["text"])
        self.assertNotIn("Előadói jegyzet", document["text"])
        pages = extract.extract_pages(raw, "deck.odp")
        self.assertEqual([n for n, _, _ in pages], [1, 2])
        self.assertIn("Alma | 3", pages[0][2])


# -- EML ------------------------------------------------------------------------------

class EmlTest(unittest.TestCase):
    def setUp(self):
        self.raw = eml([
            ("kimutatás.csv", CSV, "text", "csv"),
            ("jegyzet.rtf", RTF, "application", "rtf"),
            ("fotó.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, "image", "png"),
            ("csomag.zip", zipped([("a.txt", b"x")]), "application", "zip"),
            ("régi.msg", b"\xd0\xcf\x11\xe0" + b"0" * 64, "application", "vnd.ms-outlook"),
        ])

    def test_headers_body_and_the_attachment_list(self):
        [first, *_] = extract.extract_pages(self.raw, "/drv/levél.eml")
        text = first[2]
        for line in ("From: Kiss Anna <anna@example.hu>",
                     "To: Nagy Béla <bela@example.hu>, cfo@example.hu",
                     "Cc: audit@example.hu", "Date: Mon, 30 Nov 2026 09:15:00 +0100",
                     "Subject: Negyedéves kimutatás – Q1", "Attachments: 5",
                     "- kimutatás.csv (", "- fotó.png (",
                     "csomag.zip (", "not read, " + container_read.NESTED,
                     "not read, Outlook .msg messages are not read",
                     "Szia!\n\nCsatolom a kimutatást."):
            self.assertIn(line, text)

    def test_readable_attachments_are_sources_of_their_own(self):
        pages = extract.extract_pages(self.raw, "/drv/levél.eml")
        sections = [section for _, section, _ in pages]
        self.assertEqual(sections, ["root", "levél.eml" + SEP + "kimutatás.csv",
                                    "levél.eml" + SEP + "jegyzet.rtf"])
        self.assertTrue(pages[1][2].startswith("[levél.eml › kimutatás.csv]\nColumns: Név | Összeg"))
        self.assertIn("Árvíztűrő tükörfúrógép", pages[2][2])

    def test_the_work_pack_gets_the_attachment_table_with_its_source(self):
        document = de.extract_document(self.raw, "levél.eml")
        [table] = document["tables"]
        self.assertEqual(table["header"], ["Név", "Összeg"])
        self.assertEqual(table["rows"][0], ["Kiss Anna", "1200"])
        self.assertEqual(table["source"]["file"], "levél.eml" + SEP + "kimutatás.csv")
        self.assertEqual((table["source"]["container"], table["source"]["member"]),
                         ("levél.eml", "kimutatás.csv"))
        self.assertIn("[levél.eml › jegyzet.rtf]\nÁrvíztűrő", document["text"])
        not_read = {w["member"]: w["reason"] for w in document["warnings"]
                    if w["code"] == "member_not_read"}
        self.assertEqual(set(not_read), {"fotó.png", "csomag.zip", "régi.msg"})
        self.assertEqual([(p["name"], p["read"]) for p in document["parts"]], [
            ("kimutatás.csv", True), ("jegyzet.rtf", True), ("fotó.png", False),
            ("csomag.zip", False), ("régi.msg", False)])

    def test_an_html_only_body_is_read_as_its_text(self):
        text = extract.extract_pages(eml(html=True), "h.eml")[0][2]
        self.assertIn("Kedves Béla,\n\na Q1 adatok & a tábla:", text)
        self.assertIn("A | 1", text)
        self.assertNotIn("p{}", text)
        self.assertNotIn("<", text.split("\n\n", 1)[1])

    def test_an_attachment_over_the_limit_is_listed_not_read(self):
        raw = eml([("nagy.txt", b"x" * 5000, "text", "plain"), ("kicsi.txt", b"ok", "text",
                                                                  "plain")])
        with patch.object(container_read, "MAX_MEMBER_BYTES", 1000):
            document = de.extract_document(raw, "l.eml")
        [warning] = [w for w in document["warnings"] if w["code"] == "member_not_read"]
        self.assertEqual(warning["member"], "nagy.txt")
        self.assertIn("over the size limit", warning["reason"])
        self.assertNotIn("xxxx", document["text"])
        self.assertIn("[l.eml › kicsi.txt]\nok", document["text"])

    def test_a_nested_message_is_listed_not_opened(self):
        inner = email.message_from_bytes(eml([("titok.txt", b"secret", "text", "plain")]))
        document = de.extract_document(eml([("", inner, "message", "rfc822")]), "l.eml")
        self.assertNotIn("secret", document["text"])
        self.assertEqual(document["parts"][0]["reason"], container_read.NESTED)

    def test_an_attachment_name_is_never_a_path(self):
        raw = eml([("../../etc/x.txt", b"hello", "text", "plain")])
        document = de.extract_document(raw, "l.eml")
        self.assertEqual(document["parts"][0]["name"], "x.txt")

    def test_a_file_that_is_no_message_is_refused(self):
        with self.assertRaises(extract.ExtractionError):
            extract.extract_pages(b"just some text\n", "a.eml")


# -- ZIP ------------------------------------------------------------------------------

class ZipTest(unittest.TestCase):
    def test_readable_files_are_sources_and_the_rest_is_listed(self):
        raw = zipped([("mappa/kimutatás.csv", CSV), ("mappa/jelentés.odt", odf("text", ODT_BODY)),
                      ("leírás.rtf", RTF), ("kép.jpg", b"\xff\xd8" + b"0" * 32),
                      ("belső.zip", zipped([("a.txt", b"x")])), ("__MACOSX/._a", b"x"),
                      ("program.exe", b"MZ")])
        pages = extract.extract_pages(raw, "/drv/archív.zip")
        self.assertEqual([s for _, s, _ in pages], [
            "root", "archív.zip" + SEP + "leírás.rtf", "archív.zip" + SEP + "mappa/jelentés.odt",
            "archív.zip" + SEP + "mappa/kimutatás.csv"])
        listing = pages[0][2]
        self.assertTrue(listing.startswith("Archive: archív.zip, 7 file(s)"))
        self.assertIn("kép.jpg (34 B): not read, " + container_read.IMAGE, listing)
        self.assertIn("belső.zip", listing)
        self.assertIn("program.exe (2 B): not read, unsupported file type", listing)
        self.assertIn("__MACOSX/._a (1 B): not read, hidden or system file", listing)
        document = de.extract_document(raw, "archív.zip")
        self.assertEqual(sorted(t["source"]["file"] for t in document["tables"]), [
            "archív.zip" + SEP + "mappa/jelentés.odt", "archív.zip" + SEP + "mappa/kimutatás.csv"])

    def test_every_chunk_of_a_member_carries_its_source(self):
        text = " ".join("szó%d" % i for i in range(2000))
        pages = extract.extract_pages(zipped([("a/hosszú.txt", text.encode())]), "z.zip")
        chunks = store.chunk_page("/drv/z.zip", pages[1][2])
        self.assertGreater(len(chunks), 2)
        for chunk in chunks:
            self.assertTrue(chunk.startswith("[z.zip › a/hosszú.txt]\n"))
        self.assertEqual(store.chunk_page("/drv/z.zip", pages[0][2])[0].split("\n")[0],
                         "Archive: z.zip, 1 file(s) - a/hosszú.txt (%s)"
                         % container_read._size(len(text.encode())))

    def test_a_sheet_in_an_archive_is_chunked_on_rows_with_its_header(self):
        rows = "\n".join("Név%d;%d" % (i, i) for i in range(600))
        pages = extract.extract_pages(zipped([("t.csv", ("Név;Összeg\n" + rows).encode())]),
                                      "z.zip")
        chunks = store.chunk_page("z.zip", pages[1][2])
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertTrue(chunk.startswith("[z.zip › t.csv]\nColumns: Név | Összeg\n"))

    def test_path_traversal_and_absolute_entries_are_never_read(self):
        raw = zipped([("../../etc/passwd.txt", b"root:x"), ("/abs/titok.txt", b"secret"),
                      ("C:/win/t.txt", b"win"), ("ok.txt", b"fine")])
        document = de.extract_document(raw, "a.zip")
        for leaked in ("root:x", "secret", "win\n"):
            self.assertNotIn(leaked, document["text"])
        self.assertIn("[a.zip › ok.txt]\nfine", document["text"])
        reasons = {p["name"]: p["reason"] for p in document["parts"]}
        self.assertEqual(reasons["../../etc/passwd.txt"], container_read.UNSAFE_PATH)
        self.assertEqual(reasons["/abs/titok.txt"], container_read.UNSAFE_PATH)
        self.assertEqual(reasons["C:/win/t.txt"], container_read.UNSAFE_PATH)

    def test_a_zip_bomb_is_refused_whole(self):
        raw = zipped([("bomb.txt", b"\0" * (8 * 1024 * 1024)), ("ok.txt", b"fine")])
        self.assertLess(len(raw), 64 * 1024)
        with self.assertRaises(extract.ExtractionError) as caught:
            extract.extract_pages(raw, "a.zip")
        self.assertIn("zip bomb", str(caught.exception))
        with self.assertRaises(de.ExtractionError):
            de.extract_document(raw, "a.zip")

    def test_too_many_entries_refuse_the_archive(self):
        raw = zipped([("f%d.txt" % i, b"x") for i in range(12)])
        with patch.object(container_read, "MAX_FILES", 10):
            with self.assertRaises(extract.ExtractionError):
                extract.extract_pages(raw, "a.zip")

    def test_the_unpacked_budget_lists_the_rest(self):
        raw = zipped([("a.txt", b"a" * 600), ("b.txt", b"b" * 600)])
        with patch.object(container_read, "MAX_UNPACKED_BYTES", 1000):
            document = de.extract_document(raw, "a.zip")
        self.assertEqual([p["read"] for p in document["parts"]], [True, False])
        self.assertIn("unpacked size limit", document["parts"][1]["reason"])

    def test_an_entry_that_unpacks_past_its_stated_size_is_not_read(self):
        raw = bytearray(zipped([("a.txt", b"a" * 4000), ("ok.txt", b"fine")]))
        for signature, size_at in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
            at = raw.find(signature)
            raw[at + size_at:at + size_at + 4] = (100).to_bytes(4, "little")
        document = de.extract_document(bytes(raw), "a.zip")
        reasons = {p["name"]: p["reason"] for p in document["parts"]}
        self.assertEqual(reasons["a.txt"], container_read.DAMAGED)
        self.assertNotIn("aaaa", document["text"])
        self.assertIn("fine", document["text"])

    def test_an_encrypted_entry_is_listed_not_read(self):
        raw = encrypt_flag(zipped([("titok.txt", b"secret"), ("ok.txt", b"fine")]), "titok.txt")
        document = de.extract_document(raw, "a.zip")
        reasons = {p["name"]: p["reason"] for p in document["parts"]}
        self.assertEqual(reasons["titok.txt"], container_read.ENCRYPTED)
        self.assertNotIn("secret", document["text"])

    def test_a_damaged_member_is_listed_and_the_rest_is_read(self):
        raw = zipped([("rossz.odt", b"not a zip"), ("ok.txt", b"fine")])
        document = de.extract_document(raw, "a.zip")
        reasons = {p["name"]: p["reason"] for p in document["parts"]}
        self.assertIn("unreadable", reasons["rossz.odt"])
        self.assertIsNone(reasons["ok.txt"])


class SupportedTypesTest(unittest.TestCase):
    def test_both_extractors_read_the_same_types(self):
        self.assertEqual(de.SUPPORTED_EXTS, extract.SUPPORTED_EXTS)
        for ext in (".rtf", ".odt", ".ods", ".odp", ".eml", ".zip"):
            self.assertTrue(extract.is_supported("a" + ext))
            self.assertTrue(extract.extractor_available("a" + ext))
        self.assertFalse(extract.is_supported("a.msg"))
        self.assertNotIn(".rtf", extract.MARKITDOWN_EXTS)


if __name__ == "__main__":
    unittest.main()
