"""The fonts of the generated PDFs (docgen.render_pdf).

A PDF's standard-14 fonts (Helvetica, Courier) speak WinAnsi (cp1252), which
has no Hungarian o/u with double acute: a viewer draws "Jegyz könyv" for
"Jegyzőkönyv". So the PDF embeds a Unicode TrueType font instead: DejaVu Sans
(regular, bold) and DejaVu Sans Mono from the system's font folder (the adapter
image installs fonts-dejavu-core). A PDF in an organisation's Word frame
(pdf_frame.py) is set in the stand-in of the frame's font when the image has it
(FAMILIES: Liberation Sans for Arial, Liberation Serif for Times New Roman,
Carlito for Calibri -- the same widths, free licences). Each font goes in as a
subset (the glyphs the document uses, glyph ids kept) of a Type0 /
CIDFontType2 font with the Identity-H encoding and a ToUnicode map, so the text
stays selectable and searchable.

Without the font files (a development machine) the faces fall back to the
standard-14 fonts with the old WinAnsi + /Differences encoding, which maps the
four double-acute letters onto cp1252's undefined code points; most viewers do
not draw those, but the text is otherwise complete.

Pure stdlib.
"""
import hashlib
import os
import struct
import threading
import zlib

FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation2",
             "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/truetype/crosextra"]
FACE_FILES = {"regular": "DejaVuSans.ttf", "bold": "DejaVuSans-Bold.ttf",
              "mono": "DejaVuSansMono.ttf"}
# The embeddable stand-ins of a Word frame's font (AH1): the same glyph widths, so a
# line breaks where Word breaks it, under a free licence (Liberation 2: SIL OFL 1.1,
# fonts-liberation2; Carlito: SIL OFL 1.1, fonts-crosextra-carlito).
FAMILIES = {
    "liberation sans": ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
    "liberation serif": ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf"),
    "liberation mono": ("LiberationMono-Regular.ttf", "LiberationMono-Bold.ttf"),
    "carlito": ("Carlito-Regular.ttf", "Carlito-Bold.ttf"),
    "dejavu serif": ("DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf"),
}
FAMILY_OF = {"arial": "liberation sans", "helvetica": "liberation sans",
             "arimo": "liberation sans", "liberation sans": "liberation sans",
             "times new roman": "liberation serif", "times": "liberation serif",
             "tinos": "liberation serif", "liberation serif": "liberation serif",
             "courier new": "liberation mono", "courier": "liberation mono",
             "cousine": "liberation mono", "liberation mono": "liberation mono",
             "calibri": "carlito", "carlito": "carlito", "dejavu serif": "dejavu serif"}

_CACHE = {}
_LOCK = threading.Lock()


def _find(filename):
    for folder in FONT_DIRS:
        path = os.path.join(folder, filename)
        if os.path.isfile(path):
            return path
    return None


def _load(path):
    """A parsed font, read once per process; None when it cannot be read."""
    with _LOCK:
        if path not in _CACHE:
            try:
                with open(path, "rb") as handle:
                    _CACHE[path] = TrueTypeFont(handle.read())
            except (OSError, ValueError, struct.error, IndexError, KeyError):
                _CACHE[path] = None
        return _CACHE[path]


def family(name):
    """The stand-in family of a font name ("Arial" -> "liberation sans"), or
    None for one without a stand-in (DejaVu Sans then)."""
    return FAMILY_OF.get(" ".join(str(name or "").split()).casefold())


def faces(font=None):
    """{'regular', 'bold', 'mono'} -> a face for one document. The TrueType
    faces when the regular font is found (a missing bold or mono uses the
    regular one), the standard-14 fallback otherwise. `font` (a Word frame's
    font name) picks its stand-in family for the regular and bold faces when its
    files are there; DejaVu Sans otherwise."""
    files = dict(FACE_FILES)
    stand_in = FAMILIES.get(family(font))
    if stand_in is not None:
        path = _find(stand_in[0])
        if path and _load(path) is not None:
            files["regular"], files["bold"] = stand_in
    regular_path = _find(files["regular"])
    regular = _load(regular_path) if regular_path else None
    if regular is None:
        return {"regular": Type1Face("Helvetica", 1.0), "bold": Type1Face("Helvetica-Bold", 1.06),
                "mono": Type1Face("Courier", None)}
    out = {}
    for key, filename in files.items():
        path = _find(filename)
        font_file = (_load(path) if path else None) or regular
        out[key] = TrueTypeFace(font_file)
    return out


def embedded(face_map):
    """True when the faces embed a Unicode font."""
    return isinstance(face_map.get("regular"), TrueTypeFace)


# -- the TrueType file -------------------------------------------------------------

def _u16(data, at):
    return struct.unpack_from(">H", data, at)[0]


def _u32(data, at):
    return struct.unpack_from(">I", data, at)[0]


def _checksum(data):
    padded = bytes(data) + b"\0" * (-len(data) % 4)
    return sum(struct.unpack(">%dI" % (len(padded) // 4), padded)) & 0xFFFFFFFF


class TrueTypeFont:
    """The parts of a TrueType (glyf) font a PDF needs."""

    def __init__(self, data):
        self.data = data
        if data[:4] not in (b"\x00\x01\x00\x00", b"true"):
            raise ValueError("not a TrueType font")
        self.tables = {}
        for index in range(_u16(data, 4)):
            tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + 16 * index)
            self.tables[tag.decode("latin-1")] = (offset, length)
        for tag in ("head", "hhea", "maxp", "hmtx", "loca", "glyf", "cmap"):
            if tag not in self.tables:
                raise ValueError("missing table %s" % tag)
        head = self.table("head")
        self.units = _u16(head, 18) or 1000
        self.bbox = struct.unpack_from(">hhhh", head, 36)
        long_loca = struct.unpack_from(">h", head, 50)[0] == 1
        hhea = self.table("hhea")
        self.ascent, self.descent = struct.unpack_from(">hh", hhea, 4)
        metrics = _u16(hhea, 34)
        self.num_glyphs = _u16(self.table("maxp"), 4)
        hmtx = self.table("hmtx")
        advances = [_u16(hmtx, 4 * index) for index in range(metrics)]
        self.advances = advances + [advances[-1]] * (self.num_glyphs - metrics)
        loca = self.table("loca")
        count = self.num_glyphs + 1
        if long_loca:
            self.loca = list(struct.unpack_from(">%dI" % count, loca))
        else:
            self.loca = [2 * value for value in struct.unpack_from(">%dH" % count, loca)]
        self.cap_height = int(self.ascent * 0.7)
        if "OS/2" in self.tables:
            os2 = self.table("OS/2")
            if _u16(os2, 0) >= 2 and len(os2) >= 90:
                self.cap_height = struct.unpack_from(">h", os2, 88)[0]
        self.italic_angle = 0
        if "post" in self.tables:
            self.italic_angle = struct.unpack_from(">i", self.table("post"), 4)[0] / 65536.0
        self.fixed = "post" in self.tables and _u32(self.table("post"), 12) != 0
        self.cmap = self._read_cmap()
        self.name = self._read_name()

    def table(self, tag):
        offset, length = self.tables[tag]
        return self.data[offset:offset + length]

    def _read_cmap(self):
        data = self.table("cmap")
        subtables = {}
        for index in range(_u16(data, 2)):
            platform, encoding, offset = struct.unpack_from(">HHI", data, 4 + 8 * index)
            subtables[(platform, encoding)] = offset
        for key in ((3, 10), (0, 4), (0, 6), (3, 1), (0, 3), (0, 1), (0, 0)):
            offset = subtables.get(key)
            if offset is None:
                continue
            kind = _u16(data, offset)
            if kind == 12:
                return self._cmap12(data, offset)
            if kind == 4:
                return self._cmap4(data, offset)
        raise ValueError("no Unicode cmap")

    @staticmethod
    def _cmap4(data, offset):
        mapping = {}
        segments = _u16(data, offset + 6) // 2
        ends = offset + 14
        starts = ends + 2 * segments + 2
        deltas = starts + 2 * segments
        ranges = deltas + 2 * segments
        for index in range(segments):
            end, start = _u16(data, ends + 2 * index), _u16(data, starts + 2 * index)
            delta, shift = _u16(data, deltas + 2 * index), _u16(data, ranges + 2 * index)
            for code in range(start, end + 1):
                if code == 0xFFFF:
                    continue
                if shift == 0:
                    glyph = (code + delta) & 0xFFFF
                else:
                    at = ranges + 2 * index + shift + 2 * (code - start)
                    glyph = _u16(data, at) if at + 2 <= len(data) else 0
                    if glyph:
                        glyph = (glyph + delta) & 0xFFFF
                if glyph:
                    mapping[code] = glyph
        return mapping

    @staticmethod
    def _cmap12(data, offset):
        mapping = {}
        for index in range(_u32(data, offset + 12)):
            start, end, glyph = struct.unpack_from(">III", data, offset + 16 + 12 * index)
            for code in range(start, end + 1):
                mapping[code] = glyph + code - start
        return mapping

    def _read_name(self):
        name = ""
        if "name" in self.tables:
            data = self.table("name")
            count, strings = _u16(data, 2), _u16(data, 4)
            for index in range(count):
                platform, encoding, _, name_id, length, offset = struct.unpack_from(
                    ">HHHHHH", data, 6 + 12 * index)
                if name_id != 6:
                    continue
                raw = data[strings + offset:strings + offset + length]
                if platform in (0, 3):
                    name = raw.decode("utf-16-be", "replace")
                    break
                if platform == 1 and encoding == 0:
                    name = raw.decode("latin-1")
        clean = "".join(char for char in name if char.isascii() and (char.isalnum() or char == "-"))
        return clean or "Font"

    def components(self, glyph):
        """The glyphs a composite glyph is built of."""
        start, end = self.loca[glyph], self.loca[glyph + 1]
        if end - start < 10:
            return []
        offset = self.tables["glyf"][0] + start
        if struct.unpack_from(">h", self.data, offset)[0] >= 0:
            return []
        out = []
        at = offset + 10
        while True:
            flags, component = struct.unpack_from(">HH", self.data, at)
            out.append(component)
            at += 4 + (4 if flags & 0x0001 else 2)
            if flags & 0x0008:
                at += 2
            elif flags & 0x0040:
                at += 4
            elif flags & 0x0080:
                at += 8
            if not flags & 0x0020:
                return out

    def subset(self, glyphs):
        """A TrueType file with only `glyphs` (and what they are built of) drawn;
        the glyph ids stay, the other outlines are emptied."""
        keep = {0}
        todo = [glyph for glyph in glyphs if 0 <= glyph < self.num_glyphs]
        while todo:
            glyph = todo.pop()
            if glyph in keep and glyph != 0:
                continue
            keep.add(glyph)
            todo.extend(part for part in self.components(glyph)
                        if part not in keep and 0 <= part < self.num_glyphs)
        glyf = self.table("glyf")
        outlines = bytearray()
        offsets = []
        for glyph in range(self.num_glyphs):
            offsets.append(len(outlines))
            if glyph in keep:
                outlines += glyf[self.loca[glyph]:self.loca[glyph + 1]]
                outlines += b"\0" * (-len(outlines) % 4)
        offsets.append(len(outlines))
        head = bytearray(self.table("head"))
        head[8:12] = b"\0\0\0\0"
        struct.pack_into(">h", head, 50, 1)
        post = bytearray(self.table("post")[:32]) if "post" in self.tables else None
        tables = {"head": bytes(head), "hhea": self.table("hhea"), "maxp": self.table("maxp"),
                  "hmtx": self.table("hmtx"), "cmap": self.table("cmap"),
                  "loca": struct.pack(">%dI" % len(offsets), *offsets), "glyf": bytes(outlines)}
        if post is not None and len(post) == 32:
            struct.pack_into(">I", post, 0, 0x00030000)
            tables["post"] = bytes(post)
        for tag in ("cvt ", "fpgm", "prep", "OS/2"):
            if tag in self.tables:
                tables[tag] = self.table(tag)
        return _sfnt(tables)


def _sfnt(tables):
    tags = sorted(tables)
    count = len(tags)
    selector = max(count.bit_length() - 1, 0)
    search = (1 << selector) * 16
    header = struct.pack(">IHHHH", 0x00010000, count, search, selector, count * 16 - search)
    directory, body = bytearray(), bytearray()
    at = 12 + 16 * count
    head_at = None
    for tag in tags:
        data = tables[tag]
        if tag == "head":
            head_at = at + len(body)
        directory += struct.pack(">4sIII", tag.encode("latin-1"), _checksum(data),
                                 at + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    font = bytearray(header + directory + body)
    if head_at is not None:
        struct.pack_into(">I", font, head_at + 8, (0xB1B0AFBA - _checksum(font)) & 0xFFFFFFFF)
    return bytes(font)


# -- the faces of one document -----------------------------------------------------

# Characters a font may lack and their nearest stand-ins.
_STAND_INS = {"\u00a0": " ", "\u202f": " ", "\u2007": " ", "\u2009": " ", "\u2011": "-",
              "\u2212": "-", "\u2010": "-", "\u00ad": "", "\u200b": "", "\ufeff": ""}


class TrueTypeFace:
    """A TrueType font in one PDF: measures text, encodes it as glyph ids and
    remembers the glyphs used for the subset and the ToUnicode map."""

    object_count = 5

    def __init__(self, font):
        self.font = font
        self.used = {}
        self._question = font.cmap.get(ord("?"), 0)

    def _glyphs(self, text):
        for char in text:
            glyph = self.font.cmap.get(ord(char))
            if glyph is None and char in _STAND_INS:
                if not _STAND_INS[char]:
                    continue
                char = _STAND_INS[char]
                glyph = self.font.cmap.get(ord(char))
            if glyph is None:
                char, glyph = "?", self._question
            yield char, glyph

    def has(self, text):
        """True when the font draws every character of `text`."""
        return all(ord(char) in self.font.cmap for char in text)

    def width(self, text, size):
        advances = self.font.advances
        return sum(advances[glyph] for _, glyph in self._glyphs(text)) * size / self.font.units

    def encode(self, text):
        """The text as a PDF string operand: <glyph ids in hex>."""
        out = []
        for char, glyph in self._glyphs(text):
            self.used.setdefault(glyph, char)
            out.append("%04X" % glyph)
        return ("<%s>" % "".join(out)).encode("ascii")

    def objects(self, first):
        """The PDF objects of the font, numbered from `first` (the font dict)."""
        font = self.font
        scale = 1000.0 / font.units
        glyphs = sorted(self.used)
        tag = "".join(chr(65 + byte % 26) for byte in hashlib.sha1(
            (font.name + ",".join(map(str, glyphs))).encode("ascii")).digest()[:6])
        base = ("/%s+%s" % (tag, font.name)).encode("ascii")
        widths = []
        run = []
        for glyph in glyphs:
            if run and glyph != run[-1] + 1:
                widths.append(run)
                run = []
            run.append(glyph)
        if run:
            widths.append(run)
        w = " ".join("%d [%s]" % (group[0], " ".join(
            str(int(round(font.advances[glyph] * scale))) for glyph in group)) for group in widths)
        program = font.subset(glyphs)
        packed = zlib.compress(program, 9)
        bbox = " ".join(str(int(round(value * scale))) for value in font.bbox)
        flags = 32 | (1 if font.fixed else 0)
        cmap = _to_unicode(self.used)
        return [
            b"<< /Type /Font /Subtype /Type0 /BaseFont %s /Encoding /Identity-H "
            b"/DescendantFonts [%d 0 R] /ToUnicode %d 0 R >>" % (base, first + 1, first + 4),
            b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont %s /CIDSystemInfo << /Registry "
            b"(Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor %d 0 R /DW %d "
            b"/W [%s] /CIDToGIDMap /Identity >>"
            % (base, first + 2, int(round(font.advances[0] * scale)), w.encode("ascii")),
            b"<< /Type /FontDescriptor /FontName %s /Flags %d /FontBBox [%s] /ItalicAngle %d "
            b"/Ascent %d /Descent %d /CapHeight %d /StemV 80 /FontFile2 %d 0 R >>"
            % (base, flags, bbox.encode("ascii"), int(font.italic_angle),
               int(round(font.ascent * scale)), int(round(font.descent * scale)),
               int(round(font.cap_height * scale)), first + 3),
            b"<< /Length %d /Length1 %d /Filter /FlateDecode >>\nstream\n" % (
                len(packed), len(program)) + packed + b"\nendstream",
            b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream",
        ]


def _to_unicode(used):
    lines = [b"/CIDInit /ProcSet findresource begin", b"12 dict begin", b"begincmap",
             b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
             b"/CMapName /Adobe-Identity-UCS def", b"/CMapType 2 def",
             b"1 begincodespacerange", b"<0000> <FFFF>", b"endcodespacerange"]
    pairs = sorted(used.items())
    for start in range(0, len(pairs), 100):
        chunk = pairs[start:start + 100]
        lines.append(b"%d beginbfchar" % len(chunk))
        for glyph, char in chunk:
            lines.append(b"<%04X> <%s>" % (glyph, char.encode("utf-16-be").hex().upper()
                                          .encode("ascii")))
        lines.append(b"endbfchar")
    lines += [b"endcmap", b"CMapName currentdict /CMapResource defineresource pop", b"end",
              b"end"]
    return b"\n".join(lines)


# cp1252 leaves 0x81/0x8D/0x8F/0x90 undefined -> reuse them for the Hungarian
# double-acute letters and declare the mapping in the font encoding. The
# substitution happens at byte level: chr(0x8D).encode('cp1252') is '?'.
EXTRA_GLYPHS = {
    "\u0150": (0x81, "Ohungarumlaut"),
    "\u0151": (0x8D, "ohungarumlaut"),
    "\u0170": (0x8F, "Uhungarumlaut"),
    "\u0171": (0x90, "uhungarumlaut"),
}
_NARROW = set(" .,;:'|!ijlt()[]f1-\"/")
_WIDE = set("mwMW@%")


class Type1Face:
    """A standard-14 font: no embedding, approximate widths for the line
    breaks (Courier's are exact)."""

    object_count = 1

    def __init__(self, base, factor):
        self.base = base
        self.factor = factor  # None: fixed pitch
        self.used = {}

    def has(self, text):
        for char in text:
            try:
                char.encode("cp1252")
            except UnicodeEncodeError:
                if char not in EXTRA_GLYPHS:
                    return False
        return True

    def width(self, text, size):
        if self.factor is None:
            return 0.6 * size * len(text)
        total = 0.0
        for char in text:
            if char in _NARROW:
                total += 0.28
            elif char in _WIDE:
                total += 0.86
            elif char.isupper():
                total += 0.68
            elif char.isdigit():
                total += 0.556
            else:
                total += 0.53
        return total * size * self.factor

    def encode(self, text):
        out = bytearray(b"(")
        for char in text:
            char = _STAND_INS.get(char, char)
            if char in EXTRA_GLYPHS:
                raw = bytes([EXTRA_GLYPHS[char][0]])
            else:
                raw = char.encode("cp1252", "replace")
            for byte in raw:
                if byte in (0x28, 0x29, 0x5C):  # ( ) \
                    out.append(0x5C)
                out.append(byte)
        out.append(0x29)
        return bytes(out)

    def objects(self, first):
        differences = b" ".join(b"%d /%s" % (code, name.encode("ascii"))
                                for code, name in sorted(EXTRA_GLYPHS.values()))
        return [b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding << /Type /Encoding "
                b"/BaseEncoding /WinAnsiEncoding /Differences [%s] >> >>"
                % (self.base.encode("ascii"), differences)]
