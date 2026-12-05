"""R-A2: the organisation's logo -- the upload check and cleaning, the built-in
look of every written file (DOCX header, PDF header, PPTX master), the shared
store and the endpoints (the administrator's upload, every user's read-only
view of the company profile)."""
import base64
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from unittest.mock import patch

import company_logo
import company_profile as cp
import docgen
import drivestore
import ooxml_guard
import templates
from store_http_test import ROOM, StandaloneHttpCase

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness"))
import template_set  # noqa: E402


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(
        ">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(width, height, color=6, depth=8, rows=None, extra=(), interlace=0, palette=b"",
        trns=b""):
    """A PNG of `rows` (raw filtered scanlines, filter byte first)."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    if rows is None:
        line = b"\x00" + b"\x7f" * ((width * channels * depth + 7) // 8)
        rows = line * height
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
        ">IIBBBBB", width, height, depth, color, 0, 0, interlace))
    for kind, data in extra:
        out += chunk(kind, data)
    if palette:
        out += chunk(b"PLTE", palette)
    if trns:
        out += chunk(b"tRNS", trns)
    return out + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def segment(marker, payload):
    return bytes((0xFF, marker)) + struct.pack(">H", len(payload) + 2) + payload


def jpeg(width=40, height=20, components=3, extra=(), sof=0xC0):
    """A JPEG's structure (the scan data is not a real picture)."""
    frame = struct.pack(">BHHB", 8, height, width, components) + b"".join(
        bytes((i + 1, 0x11, 0)) for i in range(components))
    body = [segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")]
    body += [segment(marker, payload) for marker, payload in extra]
    body += [segment(0xDB, b"\x00" + b"\x01" * 64), segment(sof, frame),
             segment(0xC4, b"\x00" + b"\x00" * 16), segment(0xDA, b"\x01\x01\x00\x00\x3f\x00"),
             b"\x12\x34\xff\x00\x56"]
    return b"\xff\xd8" + b"".join(body) + b"\xff\xd9"


def parts(blob):
    return zipfile.ZipFile(io.BytesIO(blob)).namelist()


class ReadTest(unittest.TestCase):
    def test_a_png_keeps_its_picture_and_loses_its_metadata(self):
        raw = png(20, 10, extra=((b"tEXt", b"Author\x00someone"), (b"eXIf", b"MM\x00*")))
        logo = company_logo.read(raw)
        self.assertEqual((logo.format, logo.width, logo.height), ("png", 20, 10))
        self.assertNotIn(b"tEXt", logo.data)
        self.assertNotIn(b"someone", logo.data)
        self.assertEqual(company_logo.read(logo.data).data, logo.data)

    def test_a_jpeg_keeps_its_picture_and_loses_exif_and_comments(self):
        raw = jpeg(extra=((0xE1, b"Exif\x00\x00GPS here"), (0xFE, b"made by me")))
        logo = company_logo.read(raw)
        self.assertEqual((logo.format, logo.width, logo.height), ("jpeg", 40, 20))
        self.assertNotIn(b"GPS here", logo.data)
        self.assertNotIn(b"made by me", logo.data)
        self.assertTrue(logo.data.startswith(b"\xff\xd8\xff\xe0"))
        self.assertTrue(logo.data.endswith(b"\xff\xd9"))

    def test_what_cannot_be_the_logo(self):
        broken = bytearray(png(20, 10))
        broken[-20] ^= 0xFF
        cases = (
            (b"GIF89a....", "not_image"),
            (b"", "not_image"),
            (png(20, 10, interlace=1), "unsupported_image"),
            (png(20, 10, depth=16, rows=(b"\x00" + b"\x00" * 160) * 10), "unsupported_image"),
            (jpeg(components=4), "unsupported_image"),
            (jpeg(sof=0xC3), "unsupported_image"),
            (bytes(broken), "broken"),
            (png(20, 10, rows=b"\x00" * 5), "broken"),
            (png(4, 4), "too_small"),
            (png(1001, 1000, color=0), "too_many_pixels"),
            (png(4001, 8, color=0), "too_many_pixels"),
            (b"\x89PNG\r\n\x1a\n" + b"\x00" * (company_logo.MAX_BYTES), "too_large"),
            (png(20, 10, extra=((b"ABCD", b"x"),)), "unsupported_image"),
            (png(20, 10, color=3), "broken"),
        )
        for raw, code in cases:
            with self.assertRaises(company_logo.LogoInvalid, msg=code) as caught:
                company_logo.read(raw)
            self.assertEqual(caught.exception.code, code, raw[:40])

    def test_the_pdf_image_carries_the_pixels_and_the_transparency(self):
        # 2x2 RGBA, the second row Up-filtered: its pixels equal the first row's.
        first = b"\x00" + bytes((255, 0, 0, 255, 0, 255, 0, 0))
        rows = first + b"\x02" + b"\x00" * 8
        colors, kind, alpha = company_logo._png_pixels(png(2, 2, rows=rows))
        self.assertEqual((kind, colors, alpha), ("rgb", bytes((255, 0, 0, 0, 255, 0)) * 2,
                                                 bytes((255, 0)) * 2))
        image = company_logo.pdf_image(company_logo.Logo(png(2, 2, rows=rows), "png", 2, 2))
        self.assertEqual(zlib.decompress(image["mask"][1]), bytes((255, 0)) * 2)
        self.assertIsNone(company_logo.pdf_image(company_logo.read(png(8, 8, color=2)))["mask"])
        # Sub and Paeth rows.
        rows = b"\x01" + bytes((10, 20, 30, 5, 5, 5)) + b"\x04" + bytes((1, 1, 1, 1, 1, 1))
        colors, _, _ = company_logo._png_pixels(png(2, 2, color=2, rows=rows))
        self.assertEqual(colors, bytes((10, 20, 30, 15, 25, 35, 11, 21, 31, 16, 26, 36)))
        # A 2-bit palette with transparency for its second colour.
        rows = b"\x00" + bytes((0b00010000,)) + b"\x00" + bytes((0b01000000,))
        colors, kind, alpha = company_logo._png_pixels(png(
            2, 2, color=3, depth=2, rows=rows, palette=b"\x00\x00\xff\xff\xff\xff",
            trns=b"\xff\x00"))
        self.assertEqual(colors, b"\x00\x00\xff\xff\xff\xff\xff\xff\xff\x00\x00\xff")
        self.assertEqual(alpha, bytes((255, 0, 0, 255)))
        jpeg_image = company_logo.pdf_image(company_logo.read(jpeg(components=1)))
        self.assertIn(b"/DCTDecode", jpeg_image["image"][0])
        self.assertIn(b"/DeviceGray", jpeg_image["image"][0])

    def test_fit_keeps_the_aspect_ratio(self):
        logo = company_logo.read(png(400, 100))
        self.assertEqual(logo.fit(140, 28), (112, 28))
        self.assertEqual(logo.fit(50, 28), (50, 12))


LOGO = png(60, 20)


class LookTest(unittest.TestCase):
    def setUp(self):
        self.logo = company_logo.read(LOGO)

    def test_the_built_in_docx_has_the_logo_in_its_page_header(self):
        blob, _ = docgen.render("# T\n\nbody", "docx", logo=self.logo)
        z = zipfile.ZipFile(io.BytesIO(blob))
        self.assertEqual(z.read("word/media/logo.png"), self.logo.data)
        self.assertIn('r:embed="rId1"', z.read("word/header1.xml").decode())
        self.assertIn('<w:headerReference w:type="default" r:id="rId3"/>',
                      z.read("word/document.xml").decode())
        ooxml_guard.check(blob, "docx", name="a.docx")
        self.assertNotIn("word/header1.xml", parts(docgen.render("# T", "docx")[0]))

    def test_an_own_frame_or_master_replaces_the_logo(self):
        frame = templates.read_docx_frame(docgen.render_docx("x"))
        blob, _ = docgen.render("# T", "docx", frame=frame, logo=self.logo)
        self.assertNotIn("word/media/logo.png", parts(blob))
        master = ooxml_guard.check(template_set.pptx(
            [{"layout": "title", "title": "Q3 old", "lines": ["old"]}], "Master", template=True),
            "pptx", name="master.potx")
        blob, _ = docgen.render("## A\n- b", "pptx", master=master, logo=self.logo)
        self.assertNotEqual(zipfile.ZipFile(io.BytesIO(blob)).read("ppt/media/logo.png"),
                            self.logo.data)

    def test_the_pdf_shows_the_logo_on_every_page(self):
        text = "\n".join("line %d" % i for i in range(120))
        pdf, _ = docgen.render(text, "pdf", logo=self.logo)
        self.assertGreater(pdf.count(b"/Type /Page "), 1)
        self.assertEqual(pdf.count(b"/Im1 Do"), pdf.count(b"/Type /Page "))
        self.assertIn(b"/XObject << /Im1", pdf)
        self.assertIn(b"/SMask", pdf)
        self.assertNotIn(b"/Im1", docgen.render(text, "pdf")[0])
        jpeg_pdf, _ = docgen.render("x", "pdf", logo=company_logo.read(jpeg()))
        self.assertIn(b"/DCTDecode", jpeg_pdf)
        self.assertNotIn(b"/SMask", jpeg_pdf)

    def test_the_built_in_deck_has_the_logo_on_its_master(self):
        blob, _ = docgen.render("## A\n- b", "pptx", logo=self.logo)
        z = zipfile.ZipFile(io.BytesIO(blob))
        self.assertEqual(z.read("ppt/media/logo.png"), self.logo.data)
        self.assertIn('r:embed="rId3"', z.read("ppt/slideMasters/slideMaster1.xml").decode())
        ooxml_guard.check(blob, "pptx", name="a.pptx")


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = temp.name

    def test_the_logo_is_shared_and_replaced_whole(self):
        shared = os.path.join(self.dir, "company")
        main = cp.CompanyProfile(templates.TemplateStore(os.path.join(self.dir, "m")), shared)
        office = cp.CompanyProfile(templates.TemplateStore(os.path.join(self.dir, "o")), shared)
        self.assertIsNone(office.logo())
        main.set_logo(LOGO)
        self.assertEqual(office.logo().sha256, company_logo.read(LOGO).sha256)
        main.set_logo(jpeg())
        self.assertEqual(office.logo().format, "jpeg")
        self.assertEqual(sorted(n for n in os.listdir(shared) if n.startswith("logo")),
                         ["logo.jpg"])
        with self.assertRaises(company_logo.LogoInvalid):
            main.set_logo(b"nope")
        self.assertEqual(office.logo().format, "jpeg")
        self.assertTrue(office.delete_logo())
        self.assertIsNone(main.logo())
        self.assertFalse(main.delete_logo())

    def test_without_a_folder_there_is_no_logo(self):
        profile = cp.CompanyProfile(templates.TemplateStore(None))
        self.assertIsNone(profile.logo())
        with self.assertRaises(templates.TemplateInvalid):
            profile.set_logo(LOGO)


def fact(**kw):
    return dict({"group": "legal", "field": "name", "label": "", "value": "Kőhegyi Kft.",
                 "classification": "public"}, **kw)


class LogoHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.tpl = templates.TemplateStore(os.path.join(self.dir.name, "templates"))
        self.company = cp.CompanyProfile(self.tpl)
        for name, value in (("TEMPLATES", self.tpl), ("COMPANY", self.company),
                            ("UPLOAD_SCAN", drivestore.SCAN_OFF)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def send(self, path, body=None, **who):
        who.setdefault("drives", ())
        headers = self.headers(**who)
        headers.pop("VVS-Drive")
        headers["Content-Type"] = "application/json"
        status, raw, _ = self.request("POST", path, json.dumps(body or {}).encode("utf-8"),
                                      headers)
        return status, (json.loads(raw.decode("utf-8")) if raw else {})

    def upload(self, raw, **who):
        return self.send("/api/v1/ui/admin/company/logo",
                         {"content_b64": base64.b64encode(raw).decode("ascii")}, **who)

    def test_only_the_administrator_sets_the_logo(self):
        for path in ("/api/v1/ui/admin/company/logo", "/api/v1/ui/admin/company/logo/delete"):
            status, body = self.send(path, {"content_b64": base64.b64encode(LOGO).decode()},
                                     roles=("analyst",))
            self.assertEqual((status, body.get("error")), (403, "forbidden"), path)
        self.assertIsNone(self.company.logo())
        status, body = self.upload(b"GIF89a")
        self.assertEqual((status, body["error"]), (422, "not_image"))
        status, body = self.upload(LOGO)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["logo"]["format"], body["logo"]["width"]), ("png", 60))
        actions = [e["action"] for e in reversed(self.store.tail_events())]
        self.assertEqual(actions, ["company_logo_rejected", "company_logo"])
        status, body = self.send("/api/v1/ui/admin/company/logo/delete")
        self.assertEqual((status, body["logo"]), (200, None))

    def test_the_infected_logo_is_refused(self):
        with patch.object(self.service, "UPLOAD_SCAN", drivestore.SCAN_REQUIRED), \
                patch.object(self.service.Handler, "_template_scan",
                             return_value=(422, "infected")):
            status, body = self.upload(LOGO)
        self.assertEqual((status, body["error"]), (422, "infected"))
        self.assertIsNone(self.company.logo())

    def test_every_user_reads_the_effective_facts_up_to_their_clearance(self):
        for kw, approve in ((fact(), True), (fact(group="other", field="note", label="",
                                                  value="Belső", classification="internal"),
                                             True),
                            (fact(group="other", field="note", value="Titkos",
                                  classification="confidential"), True),
                            (fact(group="contact", field="email", value="draft@x.hu"), False)):
            fid = self.company.save_fact(kw, "admin", self.company.state()["revision"])[
                "facts"][-1]["id"]
            if approve:
                self.company.set_state(fid, "effective", "admin",
                                       self.company.state()["revision"])
        with patch.object(self.service, "_clearance_of", return_value=1):
            status, body = self.send("/api/v1/ui/company/view", user="bob", roles=("reader",))
        self.assertEqual(status, 200, body)
        self.assertEqual([f["value"] for f in body["facts"]], ["Kőhegyi Kft.", "Belső"])
        self.assertNotIn("classification", body["facts"][0])
        self.assertEqual((body["editable"], body["logo"]), (False, None))
        status, body = self.send("/api/v1/ui/company/view")
        self.assertTrue(body["editable"])
        self.assertEqual(self.send("/api/v1/ui/company/logo", user="bob",
                                   roles=("reader",))[0], 404)
        self.company.set_logo(LOGO)
        status, body = self.send("/api/v1/ui/company/logo", user="bob", roles=("reader",))
        self.assertEqual(base64.b64decode(body["content_b64"]), self.company.logo().data)
        self.assertEqual(body["content_type"], "image/png")
        self.assertEqual(self.request("GET", "/api/v1/ui/company/view")[0], 404)

    def test_a_saved_answer_carries_the_logo(self):
        self.company.set_logo(LOGO)
        with patch.object(self.service.Handler, "_deliver",
                          lambda handler, user, drive, name, content, fmt: {
                              "ok": True, "names": parts(content)}):
            status, body = self.call("POST", "/api/v1/ui/save",
                                     {"text": "# T\n\nbody", "format": "docx", "name": "a"})
        self.assertEqual(status, 200, body)
        self.assertIn("word/media/logo.png", body["names"])


if __name__ == "__main__":
    unittest.main()
