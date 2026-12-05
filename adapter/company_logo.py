"""The organisation's logo (R-A2): one PNG or JPEG the administrator uploads
with the company profile, shown in the box's built-in look of the files it
writes (the DOCX page header, the PDF page header, the PPTX slide master).
An organisation's own Word frame or slide master replaces the built-in look,
and its logo with it.

An upload is read with limits and kept only in a cleaned form: a PNG keeps its
critical chunks (and the palette transparency), a JPEG its image segments
(JFIF and Adobe markers); metadata (EXIF, XMP, ICC, comments, text chunks) is
dropped. Only 8-bit images (and 1/2/4-bit palettes), not interlaced, and no
CMYK JPEG: what Word, PowerPoint and a PDF reader all show the same way.

The PDF needs the pixels: the PNG is decoded here (pure Python, cached per
image), its alpha channel becoming a soft mask. Pure stdlib.
"""
import hashlib
import struct
import threading
import zlib

MAX_BYTES = 1024 * 1024
MAX_SIDE = 4000
MAX_PIXELS = 1000000
MIN_SIDE = 8
FORMATS = ("png", "jpeg")
CONTENT_TYPES = {"png": "image/png", "jpeg": "image/jpeg"}
EXTENSIONS = {"png": "png", "jpeg": "jpg"}

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_KEPT = (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND")
# Bits per pixel sample and channels of the PNG colour types read here.
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
# The JPEG start-of-frame markers a PDF reader and Office both decode:
# baseline, extended sequential and progressive Huffman.
_JPEG_SOF = (0xC0, 0xC1, 0xC2)
_JPEG_OTHER_SOF = (0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF)
# DQT, DHT, DRI, APP0 (JFIF), APP14 (Adobe colour transform) are kept.
_JPEG_KEPT = (0xDB, 0xC4, 0xDD, 0xE0, 0xEE)


class LogoInvalid(ValueError):
    """An upload that cannot be the logo; `code` names the reason for the page."""

    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code


class Logo:
    """A cleaned logo: its bytes, format ("png" | "jpeg") and size in pixels."""

    def __init__(self, data, fmt, width, height, updated_at=None):
        self.data = data
        self.format = fmt
        self.width = width
        self.height = height
        self.updated_at = updated_at
        self.sha256 = hashlib.sha256(data).hexdigest()

    @property
    def content_type(self):
        return CONTENT_TYPES[self.format]

    @property
    def extension(self):
        return EXTENSIONS[self.format]

    def fit(self, max_width, max_height):
        """(width, height) within the box, the aspect ratio kept (any unit)."""
        scale = min(max_width / float(self.width), max_height / float(self.height))
        return max(1, int(round(self.width * scale))), max(1, int(round(self.height * scale)))

    def meta(self):
        return {"format": self.format, "content_type": self.content_type, "width": self.width,
                "height": self.height, "size": len(self.data), "sha256": self.sha256,
                "updated_at": self.updated_at}


def _check_size(width, height):
    if width < MIN_SIDE or height < MIN_SIDE:
        raise LogoInvalid("too_small", "%dx%d pixels" % (width, height))
    if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
        raise LogoInvalid("too_many_pixels", "%dx%d pixels" % (width, height))


# -- PNG ------------------------------------------------------------------------------


def _png_chunks(raw):
    if not raw.startswith(_PNG_SIGNATURE):
        raise LogoInvalid("not_image")
    pos, chunks = len(_PNG_SIGNATURE), []
    while True:
        if pos + 12 > len(raw):
            raise LogoInvalid("broken", "truncated chunk")
        length, kind = struct.unpack(">I4s", raw[pos:pos + 8])
        end = pos + 8 + length
        if end + 4 > len(raw):
            raise LogoInvalid("broken", "truncated chunk")
        data = raw[pos + 8:end]
        crc = struct.unpack(">I", raw[end:end + 4])[0]
        if zlib.crc32(kind + data) & 0xFFFFFFFF != crc:
            raise LogoInvalid("broken", "chunk checksum")
        chunks.append((kind, data))
        pos = end + 4
        if kind == b"IEND":
            return chunks


def _png_header(data, check=True):
    if len(data) != 13:
        raise LogoInvalid("broken", "header")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(
        ">IIBBBBB", data)
    if compression or filtering:
        raise LogoInvalid("broken", "header")
    if interlace:
        raise LogoInvalid("unsupported_image", "interlaced PNG")
    if color not in _PNG_CHANNELS or depth != 8 and not (color == 3 and depth in (1, 2, 4)):
        raise LogoInvalid("unsupported_image", "PNG colour type %d, %d bits" % (color, depth))
    if check:
        _check_size(width, height)
    return width, height, depth, color


def _png_rows(width, height, depth, color):
    """(bytes per pixel for the filters, bytes per row)."""
    bits = depth * _PNG_CHANNELS[color]
    return max(1, bits // 8), (width * bits + 7) // 8


def _inflate(idat, expected):
    """The IDAT stream unpacked, refusing anything but exactly `expected` bytes."""
    inflater = zlib.decompressobj()
    try:
        out = inflater.decompress(idat, expected + 1)
    except zlib.error:
        raise LogoInvalid("broken", "image data")
    if len(out) != expected or inflater.unconsumed_tail or not inflater.eof:
        raise LogoInvalid("broken", "image data size")
    return out


def _clean_png(raw):
    chunks = _png_chunks(raw)
    if chunks[0][0] != b"IHDR":
        raise LogoInvalid("broken", "header")
    width, height, depth, color = _png_header(chunks[0][1])
    kept, idat = [], []
    for kind, data in chunks:
        if not kind[:1].isupper() and kind not in _PNG_KEPT:
            continue  # an ancillary chunk: metadata
        if kind not in _PNG_KEPT:
            raise LogoInvalid("unsupported_image", "PNG chunk %r" % kind.decode("latin-1"))
        if kind == b"IDAT":
            idat.append(data)
        kept.append((kind, data))
    if color == 3 and not any(kind == b"PLTE" for kind, _ in kept):
        raise LogoInvalid("broken", "palette missing")
    _, row = _png_rows(width, height, depth, color)
    _inflate(b"".join(idat), height * (row + 1))
    out = [_PNG_SIGNATURE]
    for kind, data in kept:
        out.append(struct.pack(">I", len(data)) + kind + data
                   + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return b"".join(out), width, height


def _unfilter(data, height, bpp, row):
    out = bytearray(height * row)
    prior = bytearray(row)
    pos = 0
    for y in range(height):
        kind = data[pos]
        line = bytearray(data[pos + 1:pos + 1 + row])
        pos += row + 1
        if kind == 1:
            for i in range(bpp, row):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif kind == 2:
            for i in range(row):
                line[i] = (line[i] + prior[i]) & 0xFF
        elif kind == 3:
            for i in range(row):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prior[i]) >> 1)) & 0xFF
        elif kind == 4:
            for i in range(row):
                a = line[i - bpp] if i >= bpp else 0
                b = prior[i]
                c = prior[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) \
                    & 0xFF
        elif kind != 0:
            raise LogoInvalid("broken", "row filter %d" % kind)
        out[y * row:(y + 1) * row] = line
        prior = line
    return out


def _png_pixels(data):
    """(colour bytes, "rgb"|"gray", alpha bytes or None) of a cleaned PNG."""
    chunks = _png_chunks(data)
    width, height, depth, color = _png_header(chunks[0][1], check=False)
    palette = next((d for k, d in chunks if k == b"PLTE"), b"")
    trns = next((d for k, d in chunks if k == b"tRNS"), b"")
    bpp, row = _png_rows(width, height, depth, color)
    pixels = _unfilter(_inflate(b"".join(d for k, d in chunks if k == b"IDAT"),
                                height * (row + 1)), height, bpp, row)
    if color == 0:
        return bytes(pixels), "gray", None
    if color == 2:
        return bytes(pixels), "rgb", None
    if color == 4:
        return bytes(pixels[0::2]), "gray", bytes(pixels[1::2])
    if color == 6:
        rgb = bytearray(width * height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = pixels[0::4], pixels[1::4], pixels[2::4]
        return bytes(rgb), "rgb", bytes(pixels[3::4])
    # A palette: indices of `depth` bits, expanded to RGB (and the tRNS alpha).
    per_byte = 8 // depth
    mask = (1 << depth) - 1
    colors = len(palette) // 3
    rgb, alpha = bytearray(), bytearray()
    for y in range(height):
        line = pixels[y * row:(y + 1) * row]
        for x in range(width):
            if depth == 8:
                index = line[x]
            else:
                shift = 8 - depth * (x % per_byte + 1)
                index = (line[x // per_byte] >> shift) & mask
            if index >= colors:
                raise LogoInvalid("broken", "palette index")
            rgb += palette[index * 3:index * 3 + 3]
            alpha.append(trns[index] if index < len(trns) else 255)
    return bytes(rgb), "rgb", bytes(alpha) if trns else None


# -- JPEG -----------------------------------------------------------------------------


def _clean_jpeg(raw):
    if not raw.startswith(b"\xff\xd8"):
        raise LogoInvalid("not_image")
    pos, out, size = 2, [b"\xff\xd8"], None
    while True:
        while pos < len(raw) and raw[pos] == 0xFF and pos + 1 < len(raw) and \
                raw[pos + 1] == 0xFF:
            pos += 1  # fill bytes
        if pos + 4 > len(raw) or raw[pos] != 0xFF:
            raise LogoInvalid("broken", "segment")
        marker = raw[pos + 1]
        length = struct.unpack(">H", raw[pos + 2:pos + 4])[0]
        if length < 2 or pos + 2 + length > len(raw):
            raise LogoInvalid("broken", "segment length")
        segment = raw[pos:pos + 2 + length]
        if marker in _JPEG_OTHER_SOF:
            raise LogoInvalid("unsupported_image", "JPEG coding %02X" % marker)
        if marker in _JPEG_SOF:
            if length < 8:
                raise LogoInvalid("broken", "frame")
            precision, height, width, components = struct.unpack(">BHHB", segment[4:10])
            if precision != 8 or components not in (1, 3):
                raise LogoInvalid("unsupported_image",
                                  "JPEG %d bits, %d components" % (precision, components))
            _check_size(width, height)
            size = (width, height, components)
            out.append(segment)
        elif marker == 0xDA:
            if size is None:
                raise LogoInvalid("broken", "no frame")
            end = raw.rfind(b"\xff\xd9")
            if end < pos + 2 + length:
                raise LogoInvalid("broken", "no end marker")
            out.append(raw[pos:end + 2])
            return b"".join(out), size[0], size[1]
        elif marker in _JPEG_KEPT:
            out.append(segment)
        elif not (0xE0 <= marker <= 0xEF or marker == 0xFE):
            raise LogoInvalid("unsupported_image", "JPEG segment %02X" % marker)
        pos += 2 + length


def _jpeg_components(data):
    pos = 2
    while pos + 4 <= len(data):
        marker = data[pos + 1]
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker in _JPEG_SOF:
            return data[pos + 9]
        pos += 2 + length
    return 3


# -- reading an upload ------------------------------------------------------------------


def read(raw, updated_at=None):
    """The cleaned Logo of an uploaded PNG or JPEG. LogoInvalid: not_image,
    too_large, too_small, too_many_pixels, unsupported_image, broken."""
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        raise LogoInvalid("not_image")
    raw = bytes(raw)
    if len(raw) > MAX_BYTES:
        raise LogoInvalid("too_large", "%d bytes" % len(raw))
    if raw.startswith(_PNG_SIGNATURE):
        data, width, height = _clean_png(raw)
        return Logo(data, "png", width, height, updated_at)
    if raw.startswith(b"\xff\xd8"):
        data, width, height = _clean_jpeg(raw)
        return Logo(data, "jpeg", width, height, updated_at)
    raise LogoInvalid("not_image")


# -- the PDF image ----------------------------------------------------------------------

_PDF_CACHE = {}
_PDF_LOCK = threading.Lock()


def pdf_image(logo):
    """{"image": (dictionary entries, stream), "mask": same or None} of the logo
    as PDF image XObjects (cached per image)."""
    with _PDF_LOCK:
        found = _PDF_CACHE.get(logo.sha256)
    if found is not None:
        return found
    size = b"/Width %d /Height %d /BitsPerComponent 8" % (logo.width, logo.height)
    if logo.format == "jpeg":
        space = b"/DeviceGray" if _jpeg_components(logo.data) == 1 else b"/DeviceRGB"
        result = {"image": (size + b" /ColorSpace " + space + b" /Filter /DCTDecode",
                            logo.data), "mask": None}
    else:
        colors, kind, alpha = _png_pixels(logo.data)
        space = b"/DeviceRGB" if kind == "rgb" else b"/DeviceGray"
        result = {"image": (size + b" /ColorSpace " + space + b" /Filter /FlateDecode",
                            zlib.compress(colors, 6)), "mask": None}
        if alpha is not None and alpha.count(255) != len(alpha):
            result["mask"] = (size + b" /ColorSpace /DeviceGray /Filter /FlateDecode",
                              zlib.compress(alpha, 6))
    with _PDF_LOCK:
        if len(_PDF_CACHE) >= 4:
            _PDF_CACHE.clear()
        _PDF_CACHE[logo.sha256] = result
    return result


# -- OOXML pictures ---------------------------------------------------------------------

EMU_PER_CM = 360000
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
# The logo in a Word page header: at most 5 cm wide, 1.2 cm high.
DOCX_BOX = (5 * EMU_PER_CM, int(1.2 * EMU_PER_CM))


def docx_run(logo, rid, box=DOCX_BOX):
    """A w:r with the logo as an inline picture of relationship `rid`."""
    cx, cy = logo.fit(*box)
    return (
        '<w:r><w:drawing><wp:inline xmlns:wp="%(wp)s" distT="0" distB="0" distL="0" distR="0">'
        '<wp:extent cx="%(cx)d" cy="%(cy)d"/><wp:docPr id="1001" name="Logo"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="%(a)s" noChangeAspect="1"/>'
        '</wp:cNvGraphicFramePr><a:graphic xmlns:a="%(a)s"><a:graphicData uri="%(pic)s">'
        '<pic:pic xmlns:pic="%(pic)s"><pic:nvPicPr><pic:cNvPr id="0" name="logo.%(ext)s"/>'
        '<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip xmlns:r="%(r)s" r:embed="%(rid)s"/>'
        '<a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm>'
        '<a:off x="0" y="0"/><a:ext cx="%(cx)d" cy="%(cy)d"/></a:xfrm><a:prstGeom prst="rect">'
        '<a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline>'
        '</w:drawing></w:r>') % {"wp": _WP, "a": _A, "pic": _PIC, "r": _R, "cx": cx, "cy": cy,
                                 "rid": rid, "ext": logo.extension}


def pptx_picture(logo, rid, shape_id, x_right, y, box):
    """A p:pic of the logo, its right edge at `x_right`, its top at `y` (EMU)."""
    cx, cy = logo.fit(*box)
    return (
        '<p:pic><p:nvPicPr><p:cNvPr id="%d" name="Logo"/><p:cNvPicPr><a:picLocks '
        'noChangeAspect="1"/></p:cNvPicPr><p:nvPr userDrawn="1"/></p:nvPicPr><p:blipFill>'
        '<a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr>'
        '<a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom '
        'prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>') % (
        shape_id, rid, x_right - cx, y, cx, cy)
