"""Outlook .msg (R-Kö1, M1): messages built here, read by container_read.

olefile only reads compound files, so `cfb` below writes them (MS-CFB version
3: 512-byte sectors, a mini stream for the streams under 4096 bytes), and
`message` lays out the MAPI properties of MS-OXMSG. The malicious samples are
the same files with their sector tables broken.

    python -m unittest outlook_msg_test
"""
import datetime
import os
import struct
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("VIVESEC_BACKEND", "fallback")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "poc"))
sys.path.insert(0, HERE)

import container_read  # noqa: E402
import document_extract as de  # noqa: E402
import extract  # noqa: E402

SEP = " \u203a "
FREE, END, FATSECT, NOSTREAM = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF
PT_LONG, PT_BOOLEAN, PT_SYSTIME = 0x0003, 0x000B, 0x0040


# -- a compound file writer ----------------------------------------------------------

class Cfb:
    """`tree`: {name: bytes (a stream) | dict (a storage)}. After `build`,
    `raw` is the file, `start[path]` the first sector of a stream or storage,
    `entry[path]` its directory index and `fat_at` the file offset of the FAT."""

    def __init__(self, tree):
        self.entries = []
        self.paths = {}
        self._add("Root Entry", tree, ())
        self.entries[0]["type"] = 5
        self.raw = self._build()

    def _add(self, name, node, path):
        index = len(self.entries)
        entry = {"name": name, "left": NOSTREAM, "right": NOSTREAM, "child": NOSTREAM,
                 "start": END, "size": 0}
        self.entries.append(entry)
        self.paths[path] = index
        if isinstance(node, dict):
            entry["type"] = 1
            kids = [self._add(key, value, path + (key,)) for key, value in node.items()]
            for this, after in zip(kids, kids[1:]):
                self.entries[this]["right"] = after
            if kids:
                entry["child"] = kids[0]
        else:
            entry["type"], entry["data"] = 2, bytes(node)
        return index

    def _build(self):
        sectors, fat = [], []

        def alloc(blob):
            count = (len(blob) + 511) // 512
            if not count:
                return END
            first = len(sectors)
            for i in range(count):
                sectors.append(blob[i * 512:(i + 1) * 512].ljust(512, b"\0"))
                fat.append(first + i + 1 if i < count - 1 else END)
            return first

        mini, minifat = bytearray(), []
        for entry in self.entries:
            if entry["type"] != 2:
                continue
            data = entry["data"]
            entry["size"] = len(data)
            if len(data) >= 4096:
                entry["start"] = alloc(data)
            elif data:
                count = (len(data) + 63) // 64
                first = len(mini) // 64
                minifat += [first + i + 1 for i in range(count - 1)] + [END]
                mini += data.ljust(count * 64, b"\0")
                entry["start"] = first
        root = self.entries[0]
        root["start"], root["size"] = alloc(bytes(mini)), len(mini)
        minifat_blob = struct.pack("<%dI" % len(minifat), *minifat)
        minifat_blob += b"\xff" * (-len(minifat_blob) % 512)
        minifat_start = alloc(minifat_blob)
        directory = b"".join(self._dir_entry(e) for e in self.entries)
        directory += self._dir_entry(None) * (-len(self.entries) % 4)
        self.dir_start = alloc(directory)
        nfat = 1
        while len(fat) + nfat > 128 * nfat:
            nfat += 1
        fat_first = len(sectors)
        fat += [FATSECT] * nfat
        fat += [FREE] * (128 * nfat - len(fat))
        for i in range(nfat):
            sectors.append(struct.pack("<128I", *fat[i * 128:(i + 1) * 128]))
        self.fat_at = (fat_first + 1) * 512
        difat = list(range(fat_first, fat_first + nfat)) + [FREE] * (109 - nfat)
        header = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16
                  + struct.pack("<HHHHH6x9I", 0x3E, 3, 0xFFFE, 9, 6, 0, nfat,
                                self.dir_start, 0, 4096, minifat_start,
                                len(minifat_blob) // 512, END, 0)
                  + struct.pack("<109I", *difat))
        return header + b"".join(sectors)

    @staticmethod
    def _dir_entry(entry):
        if entry is None:
            return b"\0" * 64 + struct.pack("<HBBIII", 0, 0, 1, NOSTREAM, NOSTREAM,
                                            NOSTREAM) + b"\0" * 36 + struct.pack("<IQ", 0, 0)
        name = entry["name"].encode("utf-16-le") + b"\0\0"
        return (name.ljust(64, b"\0")
                + struct.pack("<HBBIII", len(name), entry["type"], 1, entry["left"],
                              entry["right"], entry["child"])
                + b"\0" * 36 + struct.pack("<IQ", entry["start"], entry["size"]))

    def start(self, *path):
        return self.entries[self.paths[path]]["start"]

    def dir_offset(self, *path):
        """The file offset of a directory entry (the directory fits one chain
        of consecutive sectors here)."""
        return (self.dir_start + 1) * 512 + 128 * self.paths[path]


# -- MAPI properties ---------------------------------------------------------------

def props(fixed=(), strings=None, binaries=None, ansi=None, header=32):
    """A storage's property streams: fixed values in __properties_version1.0,
    strings (Unicode or, from `ansi`, 8-bit) and binaries in their own."""
    tree = {}
    table = bytearray(header)
    for tag, value in fixed:
        table += struct.pack("<II", tag, 6) + value.ljust(8, b"\0")
    for pid, text in (strings or {}).items():
        tree["__substg1.0_%04X001F" % pid] = text.encode("utf-16-le")
        table += struct.pack("<IIII", (pid << 16) | 0x001F, 6, len(text) * 2 + 2, 0)
    for pid, data in (ansi or {}).items():
        tree["__substg1.0_%04X001E" % pid] = data
        table += struct.pack("<IIII", (pid << 16) | 0x001E, 6, len(data) + 1, 0)
    for pid, data in (binaries or {}).items():
        tree["__substg1.0_%04X0102" % pid] = data
        table += struct.pack("<IIII", (pid << 16) | 0x0102, 6, len(data), 0)
    tree["__properties_version1.0"] = bytes(table)
    return tree


def long(pid, value):
    return ((pid << 16) | PT_LONG, struct.pack("<i", value))


def filetime(pid, when):
    ticks = int((when - datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc))
                .total_seconds() * 10 ** 7)
    return ((pid << 16) | PT_SYSTIME, struct.pack("<Q", ticks))


def attachment(name, data=None, method=1, embedded=None):
    tree = props([long(0x3705, method)], {0x3707: name, 0x3001: name},
                 {0x3701: data} if data is not None else None, header=8)
    if embedded is not None:
        tree["__substg1.0_3701000D"] = embedded
    return tree


def recipient(kind, name, address):
    return props([long(0x0C15, kind)], {0x3001: name, 0x39FE: address}, header=8)


def message(fixed=(), strings=None, binaries=None, ansi=None, attachments=(),
            recipients=()):
    tree = props(fixed, strings, binaries, ansi)
    tree["__nameid_version1.0"] = {}
    for index, recip in enumerate(recipients):
        tree["__recip_version1.0_#%08X" % index] = recip
    for index, attach in enumerate(attachments):
        tree["__attach_version1.0_#%08X" % index] = attach
    return Cfb(tree)


def lzfu(rtf):
    """Compressed RTF of literal runs only (a valid MS-OXRTFCP stream)."""
    body = bytearray()
    for at in range(0, len(rtf), 8):
        body += b"\0" + rtf[at:at + 8]
    return struct.pack("<IIII", len(body) + 12, len(rtf), 0x75465A4C, 0) + bytes(body)


def read(cfb, name="levél.msg"):
    return container_read.open_container(cfb.raw if isinstance(cfb, Cfb) else cfb, name,
                                         extract.member_readable, extract.IMAGE_EXTS)


CSV = "Név;Összeg\nKiss Anna;1200\nNagy Béla;800\n".encode("utf-8")
TRANSPORT = ("Received: from mx.example.hu\r\n"
             "From: =?utf-8?q?Kiss_Anna?= <anna@example.hu>\r\n"
             "To: =?iso-8859-2?q?Nagy_B=E9la?= <bela@example.hu>, cfo@example.hu\r\n"
             "Cc: audit@example.hu\r\n"
             "Date: Mon, 30 Nov 2026 09:15:00 +0100\r\n"
             "Subject: =?utf-8?b?TmVneWVkw6l2ZXMga2ltdXRhdMOhcw==?=\r\n\r\n")


def full_message():
    inner = props([], {0x0037: "Belső levél", 0x1000: "titkos belső szöveg"}, header=24)
    return message(
        strings={0x007D: TRANSPORT, 0x0037: "Negyedéves kimutatás – Q1",
                 0x1000: "Szia!\r\n\r\nCsatolom a kimutatást."},
        attachments=[attachment("kimutatás.csv", CSV),
                     attachment("fotó.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64),
                     attachment("Belső levél", method=5, embedded=inner),
                     attachment("rajz.bin", method=6, embedded={"\x01Ole": b"x" * 20}),
                     attachment("hivatkozás.docx", method=2),
                     attachment("nagy.txt", b"x" * 5000)])


# -- reading ---------------------------------------------------------------------------

class MsgReadTest(unittest.TestCase):
    def test_headers_body_and_the_attachment_list(self):
        container = read(full_message())
        self.assertEqual(container.kind, "msg")
        self.assertEqual(container.headers, [
            ("From", "Kiss Anna <anna@example.hu>"),
            ("To", "Nagy Béla <bela@example.hu>, cfo@example.hu"),
            ("Cc", "audit@example.hu"), ("Date", "Mon, 30 Nov 2026 09:15:00 +0100"),
            ("Subject", "Negyedéves kimutatás – Q1")])
        self.assertEqual(container.body, "Szia!\n\nCsatolom a kimutatást.")
        reasons = {m.name: m.reason for m in container.members}
        self.assertEqual(reasons, {
            "kimutatás.csv": None, "fotó.png": container_read.IMAGE,
            "Belső levél.msg": container_read.NESTED, "rajz.bin": container_read.OLE_OBJECT,
            "hivatkozás.docx": container_read.LINKED, "nagy.txt": None})
        self.assertEqual(container.members[0].data, CSV)
        self.assertEqual(len(container.members[5].data), 5000)    # a regular-sector stream
        self.assertIsNone(container.members[2].data)

    def test_the_pages_of_the_index(self):
        pages = extract.extract_pages(full_message().raw, "/drv/levél.msg")
        self.assertEqual([s for _, s, _ in pages], [
            "root", "levél.msg" + SEP + "kimutatás.csv", "levél.msg" + SEP + "nagy.txt"])
        first = pages[0][2]
        for line in ("From: Kiss Anna <anna@example.hu>", "Attachments: 6",
                     "- Belső levél.msg (size unknown): not read, " + container_read.NESTED,
                     "Szia!\n\nCsatolom a kimutatást."):
            self.assertIn(line, first)
        self.assertNotIn("titkos belső", "\n".join(t for _, _, t in pages))
        self.assertTrue(pages[1][2].startswith("[levél.msg › kimutatás.csv]\nColumns: Név"))

    def test_the_work_pack_gets_the_attachment_table_with_its_source(self):
        document = de.extract_document(full_message().raw, "levél.msg")
        [table] = document["tables"]
        self.assertEqual(table["header"], ["Név", "Összeg"])
        self.assertEqual((table["source"]["container"], table["source"]["member"]),
                         ("levél.msg", "kimutatás.csv"))
        self.assertTrue(extract.is_supported("a.msg"))
        self.assertTrue(extract.extractor_available("a.msg"))

    def test_headers_from_the_mapi_properties(self):
        when = datetime.datetime(2026, 11, 30, 8, 15, tzinfo=datetime.timezone.utc)
        container = read(message(
            fixed=[filetime(0x0039, when)],
            strings={0x0037: "Piszkozat", 0x0C1A: "Kiss Anna", 0x5D01: "anna@example.hu",
                     0x0E04: "csak a megjelenített név"},
            recipients=[recipient(1, "Nagy Béla", "bela@example.hu"),
                        recipient(2, "Audit", "audit@example.hu"),
                        recipient(3, "Titkos", "rejtett@example.hu"),
                        recipient(1, "Exchange", "/O=EXCHANGE/OU=FIRST/CN=X")]))
        self.assertEqual(dict(container.headers), {
            "From": "Kiss Anna <anna@example.hu>",
            "To": "Nagy Béla <bela@example.hu>, Exchange", "Cc": "Audit <audit@example.hu>",
            "Date": "Mon, 30 Nov 2026 08:15:00 +0000", "Subject": "Piszkozat"})

    def test_8bit_strings_in_the_code_page_of_the_locale(self):
        container = read(message(fixed=[long(0x3FF1, 0x040E)],          # hu-HU: cp1250
                                 ansi={0x0037: "Árvíztűrő tükörfúrógép".encode("cp1250"),
                                       0x1000: "őrült ünnep".encode("cp1250")}))
        self.assertEqual(dict(container.headers)["Subject"], "Árvíztűrő tükörfúrógép")
        self.assertEqual(container.body, "őrült ünnep")

    def test_an_html_only_body(self):
        html = ("<html><head><style>p{}</style></head><body><p>Kedves Béla,</p>"
                "<p>a Q1 adatok &amp; a tábla:</p><table><tr><td>A</td><td>1</td></tr>"
                "</table></body></html>")
        container = read(message(fixed=[long(0x3FDE, 65001)],
                                 binaries={0x1013: html.encode("utf-8")}))
        self.assertIn("Kedves Béla,\n\na Q1 adatok & a tábla:", container.body)
        self.assertIn("A | 1", container.body)
        self.assertNotIn("p{}", container.body)

    def test_an_rtf_body_and_html_encapsulated_in_rtf(self):
        plain = rb"{\rtf1\ansi\ansicpg1250{\fonttbl{\f0 Arial;}}\f0 \'c1rv\'edz\par m\'e1sodik}"
        self.assertEqual(read(message(binaries={0x1009: lzfu(plain)})).body, "Árvíz\nmásodik")
        encapsulated = (
            rb"{\rtf1\ansi\ansicpg1250\fromhtml1 \deff0{\fonttbl{\f0\fswiss Arial;}}"
            rb"{\*\htmltag19 <html>}{\*\htmltag34 <head>}{\*\htmltag177 <style>p \{color:red\}"
            rb"</style>}{\*\htmltag41 </head>}{\*\htmltag50 <body>}{\*\htmltag64 <p>}"
            rb"\htmlrtf {\htmlrtf0 Kedves \'c1d\'e1m, "
            rb"{\*\htmltag244 &amp;}\htmlrtf &\htmlrtf0  t\'e1rsai\htmlrtf\par}\htmlrtf0"
            rb"{\*\htmltag72 </p>}{\*\htmltag64 <p>}\htmlrtf {\htmlrtf0 "
            rb"\u337?r\u369?s sor\htmlrtf\par}\htmlrtf0 {\*\htmltag72 </p>}"
            rb"{\*\mhtmltag84 <img src=cid:x>}{\*\htmltag58 </body></html>}}")
        container = read(message(binaries={0x1009: lzfu(encapsulated)}))
        self.assertEqual(container.body, "Kedves Ádám, & társai\n\nőrűs sor")

    def test_the_rtf_decompressor_on_the_specification_examples(self):
        # MS-OXRTFCP 3.1.1 and 3.1.2: literals, a dictionary reference, an overlapping run
        first = bytes.fromhex("2d0000002b0000004c5a4675f1c5c7a703000a00726370673132354232"
                              "0af32068656c0900206277 05b06c647d0a800fa0".replace(" ", ""))
        second = bytes.fromhex("1a0000001c0000004c5a4675e2d44b51410004205758595a0d6e7d01"
                               "0eb0")
        self.assertEqual(container_read.decompress_rtf(first, 1000),
                         b"{\\rtf1\\ansi\\ansicpg1252\\pard hello world}\r\n")
        self.assertEqual(container_read.decompress_rtf(second, 1000),
                         b"{\\rtf1 WXYZWXYZWXYZWXYZWXYZ}")
        stored = struct.pack("<IIII", 16, 5, 0x414C454D, 0) + b"{\\rtf"
        self.assertEqual(container_read.decompress_rtf(stored, 1000), b"{\\rtf")

    def test_a_message_inside_an_eml_or_zip_is_listed_not_opened(self):
        self.assertEqual(container_read._classify("a.msg", extract.member_readable,
                                                  extract.IMAGE_EXTS), container_read.NESTED)
        self.assertEqual(container_read.EXTS, frozenset(extract.CONTAINER_EXTS))

    def test_the_attachment_limits_of_the_archives_apply(self):
        with patch.object(container_read, "MAX_MEMBER_BYTES", 1000):
            reasons = {m.name: m.reason for m in read(full_message()).members}
        self.assertIn("over the size limit", reasons["nagy.txt"])
        with patch.object(container_read, "MAX_UNPACKED_BYTES", 10):
            container = read(full_message())
        self.assertIn("unpacked size limit", container.members[0].reason)
        with patch.object(container_read, "MAX_FILES", 3):
            with self.assertRaises(container_read.ContainerTooLarge):
                read(full_message())


# -- malicious and damaged files ----------------------------------------------------------

def patched(raw, at, fmt, *values):
    raw = bytearray(raw)
    struct.pack_into(fmt, raw, at, *values)
    return bytes(raw)


class MsgRefusedTest(unittest.TestCase):
    def assertRefused(self, raw, too_large=False):
        with self.assertRaises(container_read.ContainerTooLarge if too_large
                               else container_read.ContainerError):
            read(raw)
        with self.assertRaises(extract.ExtractionError):
            extract.extract_pages(raw, "levél.msg")

    def test_not_a_compound_file(self):
        self.assertRefused(b"From: a\r\n\r\nnot an Outlook message" * 30)
        self.assertRefused(full_message().raw[:1000])                    # truncated
        self.assertRefused(full_message().raw[:8] + os.urandom(4000))

    def test_a_compound_file_that_is_no_message(self):
        self.assertRefused(Cfb({"WordDocument": b"x" * 100}).raw)

    def test_a_circular_fat_in_a_stream(self):
        cfb = full_message()
        start = cfb.start("__attach_version1.0_#00000005", "__substg1.0_37010102")
        looped = patched(cfb.raw, cfb.fat_at + 4 * (start + 1), "<I", start)
        self.assertRefused(looped)

    def test_a_circular_directory_chain(self):
        cfb = full_message()
        last = cfb.dir_start + (len(cfb.entries) + 3) // 4 - 1
        self.assertRefused(patched(cfb.raw, cfb.fat_at + 4 * last, "<I", cfb.dir_start))

    def test_a_stream_larger_than_the_file(self):
        cfb = full_message()
        at = cfb.dir_offset("__attach_version1.0_#00000005", "__substg1.0_37010102")
        self.assertRefused(patched(cfb.raw, at + 120, "<I", 0x7FFFFFF0))

    def test_header_counts_beyond_the_file(self):
        raw = full_message().raw
        self.assertRefused(patched(raw, 44, "<I", 10 ** 6))             # FAT sectors
        self.assertRefused(patched(raw, 64, "<I", 10 ** 6))             # mini FAT sectors
        self.assertRefused(patched(raw, 30, "<H", 20))                  # sector size

    def test_an_rtf_body_over_the_limit(self):
        packed = lzfu(b"{\\rtf1 x}")
        huge = patched(packed, 4, "<I", 1 << 30)
        self.assertRefused(message(binaries={0x1009: huge}).raw, too_large=True)
        with self.assertRaises(container_read.ContainerError):
            container_read.decompress_rtf(patched(packed, 8, "<I", 0x12345678), 1000)

    def test_a_crafted_compressed_rtf_stops_at_its_stated_size(self):
        # every token a 17-byte back reference: the output stays at the stated size
        body = (b"\xff" + b"\x00\x0f" * 8) * 200
        packed = struct.pack("<IIII", len(body) + 12, 100, 0x75465A4C, 0) + body
        self.assertEqual(len(container_read.decompress_rtf(packed, 1000)), 100)


if __name__ == "__main__":
    unittest.main()
