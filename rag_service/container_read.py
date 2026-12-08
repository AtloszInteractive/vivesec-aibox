"""E-mail messages (EML, Outlook MSG) and ZIP archives: their own text and the
files inside.

All are containers. `open_container` returns a Container: the message's
headers and body (an archive has none) and its Members, each either with its
bytes (to be read by the caller, rag_service/extract.py or
document_extract.py, like a file of its own) or with the reason it is not read.
A member's source label is "letter.eml \u203a attachment.pdf" or
"archive.zip \u203a folder/file.docx".

Limits (zip bombs, oversized attachments) are checked before anything is
unpacked and again while unpacking:

- RAG_ARCHIVE_MAX_FILES: entries of an archive or attachments of a message;
  over it the whole file is refused.
- RAG_ARCHIVE_MAX_RATIO: an entry over 1 MiB that unpacks to more than this
  many times its packed size refuses the whole archive (a zip bomb), and so
  does an entry that unpacks past the size its header states.
- RAG_ARCHIVE_MAX_MEMBER_BYTES: an entry or attachment larger than this is
  listed, not read; an Outlook message whose compressed RTF body unpacks to
  more is refused.
- RAG_ARCHIVE_MAX_UNPACKED_BYTES: what is unpacked of one file in total; the
  entries past it are listed, not read.

Only one level is opened: an archive or message inside one is listed, not
opened. Encrypted entries and entries whose path is absolute or climbs out
(`..`) are listed, never read; nothing is written to disk. The scope and the
access rights of the container apply to everything in it.

An Outlook .msg is a compound file (CFB, MS-CFB) of MAPI properties
(MS-OXMSG), read with olefile (BSD-2). Its sector chains are checked here
before olefile reads a stream (a loop or a stream larger than the file refuses
the message), the body is the plain text, else the HTML, else the compressed
RTF (MS-OXRTFCP, unpacked here; an HTML body encapsulated in it, MS-OXRTFEX,
is read as HTML). Embedded messages and OLE objects are listed, not opened.

Stdlib (zipfile, email), and olefile for .msg.
"""
import array
import codecs
import datetime
import email
import email.errors
import email.header
import email.parser
import email.policy
import importlib
import importlib.util
import io
import os
import posixpath
import re
import struct
import sys
import zipfile
import zlib
from email.utils import format_datetime, getaddresses
from html.parser import HTMLParser

SEP = " \u203a "
EXTS = frozenset((".eml", ".msg", ".zip"))
RATIO_FLOOR = 1024 * 1024        # the ratio check starts above this unpacked size


def _env_int(name, default):
    try:
        value = int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default
    return value if value > 0 else default


MAX_FILES = _env_int("RAG_ARCHIVE_MAX_FILES", 200)
MAX_RATIO = _env_int("RAG_ARCHIVE_MAX_RATIO", 100)
MAX_MEMBER_BYTES = _env_int("RAG_ARCHIVE_MAX_MEMBER_BYTES", 25 * 1024 * 1024)
MAX_UNPACKED_BYTES = _env_int("RAG_ARCHIVE_MAX_UNPACKED_BYTES", 100 * 1024 * 1024)

# Reasons a member is not read.
NESTED = "an archive or message inside another one is not opened"
ENCRYPTED = "encrypted"
UNSAFE_PATH = "unsafe path (absolute, or climbs out with ..)"
HIDDEN = "hidden or system file"
UNSUPPORTED = "unsupported file type"
IMAGE = "image: text is not recognised inside an archive or message"
DAMAGED = "damaged or packed with an unsupported method"
EMPTY = "empty"
OLE_OBJECT = "an embedded OLE object is not opened"
LINKED = "a linked file, not stored in the message"


class ContainerError(ValueError):
    """Not a readable message or archive."""


class ContainerTooLarge(ContainerError):
    """Refused by a limit (too many entries, a zip bomb)."""


class Member:
    def __init__(self, name, size, data=None, reason=None):
        self.name = name
        self.size = size
        self.data = data
        self.reason = reason          # None: to be read
        self.note = None              # what the reader found (set by the caller)

    @property
    def readable(self):
        return self.reason is None


class Container:
    def __init__(self, kind, file):
        self.kind = kind              # "eml" | "msg" | "zip"
        self.file = file
        self.headers = []             # [(label, value)]
        self.body = ""
        self.members = []

    def label(self, member):
        return self.file + SEP + member.name

    def listing(self):
        """The header text: the message's headers or the archive's name, and one
        line per member with its size and, when it was not read, why."""
        lines = ["%s: %s" % (name, value) for name, value in self.headers if value]
        if self.kind == "zip":
            lines.append("Archive: %s, %d file(s)" % (self.file, len(self.members)))
        elif self.members:
            lines.append("Attachments: %d" % len(self.members))
        for member in self.members:
            line = "- %s (%s)" % (member.name, _size(member.size))
            why = member.reason or member.note
            if why:
                line += ": not read, %s" % why
            lines.append(line)
        return "\n".join(lines)

    def text(self):
        head = self.listing()
        body = (self.body or "").strip()
        return head + ("\n\n" + body if body else "")


def _size(size):
    if size is None:
        return "size unknown"
    if size < 1024:
        return "%d B" % size
    if size < 1024 * 1024:
        return "%.1f KB" % (size / 1024.0)
    return "%.1f MB" % (size / 1048576.0)


def _ext(name):
    return os.path.splitext(name)[1].lower()


def _classify(name, readable, images):
    """The reason a member of this name is not read, or None."""
    ext = _ext(name)
    if ext in EXTS:
        return NESTED
    if ext in images:
        return IMAGE
    if not readable(name):
        return UNSUPPORTED
    return None


def open_container(raw, path, readable, images=()):
    """The container `path` names (by its extension). `readable(name)` tells
    which members the caller can read; `images` are the image extensions."""
    file = posixpath.basename(str(path or "").replace("\\", "/")) or "file"
    ext = _ext(file)
    if ext == ".zip":
        return _open_zip(raw, file, readable, images)
    if ext == ".eml":
        return _open_eml(raw, file, readable, images)
    if ext == ".msg":
        return _open_msg(raw, file, readable, images)
    raise ContainerError("not a message or archive: %s" % ext)


class _Budget:
    def __init__(self):
        self.left = MAX_UNPACKED_BYTES

    def fits(self, member):
        if member.size > MAX_MEMBER_BYTES:
            member.reason = "over the size limit (%s, the limit is %s)" % (
                _size(member.size), _size(MAX_MEMBER_BYTES))
            return False
        if member.size > self.left:
            member.reason = "over the unpacked size limit (%s in all)" % _size(MAX_UNPACKED_BYTES)
            return False
        return True

    def take(self, size):
        self.left -= size


# -- ZIP ---------------------------------------------------------------------------------

def _zip_name(info):
    name = info.filename
    if not info.flag_bits & 0x800:
        # without the UTF-8 flag zipfile decodes cp437; Windows tools write the OEM
        # code page or, lately, UTF-8 without saying so
        try:
            raw = name.encode("cp437")
        except UnicodeEncodeError:
            return name
        for encoding in ("utf-8", "cp852"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                pass
    return name


def _unsafe(name):
    if any(ord(ch) < 32 for ch in name):
        return True
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return True
    return any(part in ("..",) for part in name.split("/"))


def _hidden(name):
    return any(part.startswith(".") or part.startswith("~$") or part == "__MACOSX"
               or part.lower() in ("thumbs.db", "desktop.ini")
               for part in name.split("/") if part)


def _open_zip(raw, file, readable, images):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        infos = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError):
        raise ContainerError("not a readable ZIP archive (damaged)")
    container = Container("zip", file)
    with archive:
        entries = [info for info in infos if not info.is_dir()]
        if len(entries) > MAX_FILES:
            raise ContainerTooLarge("the archive holds %d files, the limit is %d"
                                    % (len(entries), MAX_FILES))
        for info in entries:
            if info.file_size > RATIO_FLOOR and \
                    info.file_size > MAX_RATIO * max(1, info.compress_size):
                raise ContainerTooLarge(
                    "%s unpacks to %d times its packed size (the limit is %d): refused as "
                    "a possible zip bomb" % (_zip_name(info), info.file_size
                                              // max(1, info.compress_size), MAX_RATIO))
        budget = _Budget()
        for info in sorted(entries, key=lambda i: _zip_name(i).casefold()):
            name = _zip_name(info).replace("\\", "/")
            member = Member(name, info.file_size)
            container.members.append(member)
            if _unsafe(name):
                member.reason = UNSAFE_PATH
            elif info.flag_bits & 0x1:
                member.reason = ENCRYPTED
            elif _hidden(name):
                member.reason = HIDDEN
            else:
                member.reason = _classify(name, readable, images)
            if member.reason or not budget.fits(member):
                continue
            if not info.file_size:
                member.reason = EMPTY
                continue
            try:
                with archive.open(info) as handle:
                    data = handle.read(info.file_size + 1)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error,
                    EOFError, OSError, ValueError):
                member.reason = DAMAGED
                continue
            if len(data) > info.file_size:
                raise ContainerTooLarge("%s unpacks past its stated size: refused as a "
                                        "possible zip bomb" % name)
            budget.take(len(data))
            member.data = data
    return container


# -- EML ---------------------------------------------------------------------------------

class _HtmlText(HTMLParser):
    _BLOCK = frozenset(("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
                        "table", "ul", "ol", "blockquote", "pre", "hr"))
    _CELL = frozenset(("td", "th"))
    _DROP = frozenset(("script", "style", "head", "title"))

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.drop = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._DROP:
            self.drop += 1
        elif tag in self._BLOCK:
            self.out.append("\n")
        elif tag in self._CELL:
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag in self._DROP:
            self.drop = max(0, self.drop - 1)
        elif tag in self._BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.drop:
            self.out.append(data)


def html_text(markup):
    parser = _HtmlText()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:  # noqa: BLE001 -- malformed markup: keep what was read
        pass
    lines = []
    for line in "".join(parser.out).split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", line).strip()
        if line.startswith("| "):
            line = line[2:]
        lines.append(line)
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _part_text(part):
    try:
        text = part.get_content()
    except (LookupError, UnicodeError, ValueError, AssertionError):
        payload = part.get_payload(decode=True) or b""
        text = payload.decode("utf-8", "replace")
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return text if isinstance(text, str) else ""


def _header(message, name):
    try:
        value = message.get(name)
    except (ValueError, TypeError, IndexError):
        value = message.get_all(name, failobj=[None])[0] if hasattr(message, "get_all") else None
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _addresses(message, name):
    try:
        values = message.get_all(name) or []
        pairs = getaddresses([str(v) for v in values])
    except (ValueError, TypeError, IndexError):
        return _header(message, name)
    out = []
    for display, address in pairs:
        if display and address:
            out.append("%s <%s>" % (display, address))
        elif address or display:
            out.append(address or display)
    return ", ".join(out) or _header(message, name)


def _clean_name(name, fallback):
    """An attachment is a file, never a path."""
    name = re.sub(r"[\x00-\x1f]", "", (name or "").replace("\\", "/")).strip()
    return name.rsplit("/", 1)[-1].strip(". ") or fallback


def _attachment_name(part, index):
    try:
        name = part.get_filename()
    except (ValueError, TypeError, IndexError):
        name = None
    if not name and part.get_content_type() == "message/rfc822":
        name = "message-%d.eml" % index
    return _clean_name(name, "attachment-%d" % index)


def _open_eml(raw, file, readable, images):
    try:
        message = email.message_from_bytes(raw, policy=email.policy.default)
    except Exception:  # noqa: BLE001 -- the parser is lenient; this is a broken file
        raise ContainerError("not a readable e-mail message")
    if not any(message.get(name) for name in ("From", "To", "Subject", "Date")):
        raise ContainerError("not an e-mail message (no From, To, Subject or Date header)")
    container = Container("eml", file)
    container.headers = [
        ("From", _addresses(message, "From")),
        ("To", _addresses(message, "To")),
        ("Cc", _addresses(message, "Cc")),
        ("Date", _header(message, "Date")),
        ("Subject", _header(message, "Subject")),
    ]
    try:
        body = message.get_body(preferencelist=("plain", "html"))
    except (KeyError, ValueError, TypeError):
        body = None
    if body is not None:
        text = _part_text(body)
        container.body = html_text(text) if body.get_content_type() == "text/html" else text
    try:
        attachments = list(message.iter_attachments())
    except (KeyError, ValueError, TypeError, AttributeError):
        attachments = []
    if len(attachments) > MAX_FILES:
        raise ContainerTooLarge("the message has %d attachments, the limit is %d"
                                % (len(attachments), MAX_FILES))
    budget = _Budget()
    for index, part in enumerate(attachments, start=1):
        name = _attachment_name(part, index)
        if part.get_content_type() == "message/rfc822" or part.is_multipart():
            container.members.append(Member(name, None, reason=NESTED))
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except (ValueError, TypeError, AssertionError):
            container.members.append(Member(name, None, reason=DAMAGED))
            continue
        member = Member(name, len(data))
        container.members.append(member)
        member.reason = _classify(name, readable, images)
        if member.reason or not budget.fits(member):
            continue
        if not data:
            member.reason = EMPTY
            continue
        budget.take(len(data))
        member.data = data
    return container


# -- MSG (Outlook) -----------------------------------------------------------------------

MSG_DAMAGED = "not a readable Outlook message (damaged)"
_CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENDOFCHAIN = 0xFFFFFFFE
_MINI_CUTOFF = 4096
# Header bytes of a property stream (MS-OXMSG 2.4): the message, an attachment
# or a recipient. An embedded message (24) is listed, never read.
_ROOT_PROPS, _PART_PROPS = 32, 8
_PROPS = "__properties_version1.0"
_ATTACH = "__attach_version1.0_#"
_RECIP = "__recip_version1.0_#"
_ATTACH_DATA = "__substg1.0_37010102"
_ATTACH_OBJECT = "__substg1.0_3701000D"   # an embedded message or OLE object
PT_LONG, PT_BOOLEAN, PT_SYSTIME = 0x0003, 0x000B, 0x0040
_MAX_RECIPIENTS = 500
_CODEPAGES = {65001: "utf-8", 1200: "utf-16-le", 20127: "ascii", 50220: "iso2022_jp",
              50221: "iso2022_jp", 50222: "iso2022_jp", 51932: "euc_jp", 52936: "hz",
              20866: "koi8_r", 21866: "koi8_u", 10000: "mac_roman"}
# The ANSI code page of a message locale (PR_MESSAGE_LOCALE_ID), by primary
# language: the 8-bit strings of a message without PR_MESSAGE_CODEPAGE.
_LOCALE_PAGES = {0x11: 932, 0x12: 949, 0x04: 936, 0x19: 1251, 0x22: 1251, 0x02: 1251,
                 0x23: 1251, 0x2F: 1251, 0x15: 1250, 0x05: 1250, 0x1B: 1250, 0x0E: 1250,
                 0x18: 1250, 0x24: 1250, 0x1C: 1250, 0x1A: 1250, 0x08: 1253, 0x1F: 1254,
                 0x0D: 1255, 0x01: 1256, 0x29: 1256, 0x20: 1256, 0x25: 1257, 0x26: 1257,
                 0x27: 1257, 0x2A: 1258, 0x1E: 874}
_ANSI_PAGES = frozenset((874, 932, 936, 949, 950) + tuple(range(1250, 1259)))


def _olefile():
    try:
        return importlib.import_module("olefile")
    except ImportError:
        raise ContainerError("Outlook .msg messages need olefile, which is not installed")


def _rtf_text():
    """rtf_text.py next to this file; graph_service loads both by path."""
    try:
        return importlib.import_module("rtf_text")
    except ImportError:
        pass
    key = "rag_rtf_text"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            key, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rtf_text.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def _codepage(page, fallback="cp1252"):
    if not page:
        return fallback
    name = _CODEPAGES.get(page) or (
        "iso8859_%d" % (page - 28590) if 28591 <= page <= 28606 else "cp%d" % page)
    try:
        codecs.lookup(name)
    except LookupError:
        return fallback
    return name


def _locale_page(lcid):
    if not lcid:
        return None
    lcid &= 0xFFFF
    if lcid in (0x0404, 0x0C04, 0x1404):          # Chinese, traditional
        return 950
    if lcid in (0x0C1A, 0x1C1A, 0x201A):          # Serbian, Bosnian in Cyrillic
        return 1251
    return _LOCALE_PAGES.get(lcid & 0x3FF)


class _Cfb:
    """The sector structure of the compound file (MS-CFB), checked before
    olefile reads it: olefile follows a sector chain as far as the size it is
    given, so a loop in the FAT or a size beyond the file would read the same
    sectors again and again."""

    def __init__(self, raw):
        if len(raw) < 512 or raw[:8] != _CFB_MAGIC:
            raise ContainerError("not an Outlook message (not a compound file)")
        major, order, shift, mini_shift = struct.unpack_from("<HHHH", raw, 26)
        if (major, shift) not in ((3, 9), (4, 12)) or order != 0xFFFE or mini_shift != 6:
            raise ContainerError(MSG_DAMAGED)
        self.raw = raw
        self.size = 1 << shift
        self.count = (len(raw) - 1) // self.size     # after the header; the last may be short
        num_fat, first_dir = struct.unpack_from("<II", raw, 44)
        cutoff, first_mini, num_mini, first_difat, num_difat = struct.unpack_from("<IIIII", raw, 56)
        if cutoff != _MINI_CUTOFF or max(num_fat, num_mini, num_difat) > self.count:
            raise ContainerError(MSG_DAMAGED)
        sectors = list(struct.unpack_from("<109I", raw, 76))
        per = self.size // 4 - 1
        seen = set()
        difat = first_difat
        for _ in range(num_difat if num_fat > 109 else 0):
            if difat >= self.count or difat in seen:
                raise ContainerError(MSG_DAMAGED + ": a broken or circular sector chain")
            seen.add(difat)
            entries = struct.unpack_from("<%dI" % (per + 1), self.sector(difat))
            sectors.extend(entries[:per])
            difat = entries[per]
        sectors = sectors[:num_fat]
        if len(sectors) < num_fat or len(set(sectors)) < num_fat or \
                any(sector >= self.count for sector in sectors):
            raise ContainerError(MSG_DAMAGED)
        self.fat = array.array("I")
        for sector in sectors:
            self.fat.frombytes(self.sector(sector))
        if sys.byteorder == "big":
            self.fat.byteswap()
        self.chain(first_dir)
        if num_mini:
            self.chain(first_mini)

    def sector(self, index):
        at = (index + 1) * self.size
        return self.raw[at:at + self.size].ljust(self.size, b"\xff")

    def chain(self, start, size=None):
        """The sector count of a chain; refused when it loops, leaves the file
        or holds less than `size` bytes."""
        seen = set()
        sector = start
        while sector != _ENDOFCHAIN:
            if sector >= self.count or sector >= len(self.fat) or sector in seen:
                raise ContainerError(MSG_DAMAGED + ": a broken or circular sector chain")
            seen.add(sector)
            sector = self.fat[sector]
        if size is not None and len(seen) * self.size < size:
            raise ContainerError(MSG_DAMAGED + ": a stream longer than its sectors")
        return len(seen)


class _MsgFile:
    """The streams of a .msg, each read once its chain was checked; all reads
    together are bounded by the file size (crafted streams may overlap)."""

    def __init__(self, raw):
        olefile = _olefile()
        self.stream_type = olefile.STGTY_STREAM
        self.storage_type = olefile.STGTY_STORAGE
        self.cfb = _Cfb(raw)
        self.limit = len(raw)
        self.left = 2 * len(raw) + 1024 * 1024
        self.ole = olefile.OleFileIO(io.BytesIO(raw), raise_defects=olefile.DEFECT_INCORRECT)
        root = self.ole.root
        if root.size > self.limit:
            raise ContainerError(MSG_DAMAGED + ": a stream larger than the file")
        if root.size:
            self.cfb.chain(root.isectStart, root.size)     # the mini stream

    def close(self):
        self.ole.close()

    def entry(self, path):
        node = self.ole.root
        for name in path:
            node = (getattr(node, "kids_dict", None) or {}).get(name.lower())
            if node is None:
                return None
        return node

    def storages(self, path, prefix):
        node = self.entry(path)
        return sorted(kid.name for kid in (node.kids if node is not None else ())
                      if kid.entry_type == self.storage_type and kid.name.startswith(prefix))

    def stream(self, path):
        """The bytes of the stream at `path`, None when there is none."""
        node = self.entry(path)
        if node is None or node.entry_type != self.stream_type:
            return None
        if node.size > self.limit:
            raise ContainerError(MSG_DAMAGED + ": a stream larger than the file")
        self.left -= node.size
        if self.left < 0:
            raise ContainerError(MSG_DAMAGED + ": its streams overlap")
        if node.size >= _MINI_CUTOFF:
            self.cfb.chain(node.isectStart, node.size)
        return self.ole.openstream(path).read()


class _Props:
    """The MAPI properties of the message, an attachment or a recipient
    (MS-OXMSG 2.4): fixed-size values in the property stream, strings and
    binaries in __substg1.0_<id><type> streams."""

    def __init__(self, msg, path, header, codec=None):
        self.msg, self.path = msg, list(path)
        self.fixed = {}
        data = msg.stream(self.path + [_PROPS]) or b""
        for at in range(header, len(data) - 15, 16):
            self.fixed[struct.unpack_from("<I", data, at)[0]] = data[at + 8:at + 16]
        # 8-bit strings: the message code page, else the ANSI page of its locale
        # (the internet code page only when it is an ANSI one: 50220 is 7-bit)
        internet = self.long(0x3FDE)
        page = (self.long(0x3FFD) or _locale_page(self.long(0x3FF1))
                or (internet if internet in _ANSI_PAGES else None))
        self.codec = _codepage(page, codec or "cp1252")

    def long(self, pid):
        raw = self.fixed.get((pid << 16) | PT_LONG)
        return struct.unpack("<i", raw[:4])[0] if raw else None

    def time(self, pid):
        raw = self.fixed.get((pid << 16) | PT_SYSTIME)
        ticks = struct.unpack("<Q", raw)[0] if raw else 0
        if not ticks:
            return None
        try:
            return (datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
                    + datetime.timedelta(microseconds=ticks // 10))
        except OverflowError:
            return None

    def _sub(self, pid, kind):
        return self.msg.stream(self.path + ["__substg1.0_%04X%s" % (pid, kind)])

    def string(self, pid):
        raw = self._sub(pid, "001F")
        if raw is not None:
            return raw.decode("utf-16-le", "replace").rstrip("\x00")
        raw = self._sub(pid, "001E")
        if raw is not None:
            return raw.decode(self.codec, "replace").rstrip("\x00")
        return None

    def binary(self, pid):
        return self._sub(pid, "0102")


def _decoded(value):
    """A MAPI string, its RFC 2047 encoded words decoded."""
    value = re.sub(r"\s+", " ", value or "").strip()
    if "=?" in value:
        try:
            value = str(email.header.make_header(email.header.decode_header(value)))
        except (email.errors.HeaderParseError, LookupError, UnicodeError, ValueError):
            pass
    return value


def _person(name, address):
    name, address = _decoded(name), _decoded(address)
    if "@" not in address:
        address = ""                  # an Exchange address (/O=...), not an e-mail
    if name and address and name.casefold() != address.casefold():
        return "%s <%s>" % (name, address)
    return name or address


def _recipients(msg, codec):
    to, cc = [], []
    names = msg.storages([], _RECIP)
    for name in names[:_MAX_RECIPIENTS]:
        props = _Props(msg, [name], _PART_PROPS, codec)
        kind = (props.long(0x0C15) or 1) & 0x0FFFFFFF        # 1 To, 2 Cc, 3 Bcc
        person = _person(props.string(0x3001), props.string(0x39FE) or props.string(0x3003))
        if person and kind in (1, 2):
            (to if kind == 1 else cc).append(person)
    if len(names) > _MAX_RECIPIENTS:
        to.append("(+%d more)" % (len(names) - _MAX_RECIPIENTS))
    return ", ".join(to), ", ".join(cc)


def _msg_headers(msg, props):
    """From, To, Cc, Date and Subject: from the internet headers the message
    was received with, else from its MAPI properties (a draft or a sent one)."""
    head = {}
    transport = props.string(0x007D)
    if transport:
        try:
            parsed = email.parser.HeaderParser(policy=email.policy.default).parsestr(transport)
        except Exception:  # noqa: BLE001 -- broken headers: the MAPI properties remain
            parsed = None
        if parsed is not None:
            for name in ("From", "To", "Cc"):
                head[name] = _addresses(parsed, name)
            head["Date"] = _header(parsed, "Date")
            head["Subject"] = _header(parsed, "Subject")
    if not head.get("From"):
        head["From"] = (_person(props.string(0x0042), props.string(0x5D02) or props.string(0x0065))
                        or _person(props.string(0x0C1A),
                                   props.string(0x5D01) or props.string(0x0C1F)))
    if not head.get("To") and not head.get("Cc"):
        head["To"], head["Cc"] = _recipients(msg, props.codec)
        head["To"] = head["To"] or _decoded(props.string(0x0E04))
        head["Cc"] = head["Cc"] or _decoded(props.string(0x0E03))
    if not head.get("Date"):
        when = props.time(0x0039) or props.time(0x0E06)    # submitted, delivered
        head["Date"] = format_datetime(when) if when else ""
    subject = _decoded(props.string(0x0037))
    if subject:
        head["Subject"] = subject
    return [(name, head.get(name, "")) for name in ("From", "To", "Cc", "Date", "Subject")]


def _html_charset(markup):
    match = re.search(rb"charset\s*=\s*[\"']?([A-Za-z0-9_.:-]+)", markup[:4096])
    if match:
        name = match.group(1).decode("ascii")
        try:
            codecs.lookup(name)
            return name
        except LookupError:
            pass
    return None


# Compressed RTF (MS-OXRTFCP): the dictionary starts with this text.
_RTF_PREBUF = (b"{\\rtf1\\ansi\\mac\\deff0\\deftab720{\\fonttbl;}{\\f0\\fnil \\froman \\fswiss "
               b"\\fmodern \\fscript \\fdecor MS Sans SerifSymbolArialTimes New RomanCourier"
               b"{\\colortbl\\red0\\green0\\blue0\r\n\\par \\pard\\plain\\f0\\fs20\\b\\i\\u\\tab\\tx")


def decompress_rtf(data, limit):
    """The RTF of a PR_RTF_COMPRESSED value. ContainerTooLarge when it states a
    size over `limit`; the output never grows past the stated size."""
    if len(data) < 16:
        raise ContainerError(MSG_DAMAGED + ": compressed RTF too short")
    comp_size, raw_size, magic, _crc = struct.unpack_from("<IIII", data)
    if raw_size > limit:
        raise ContainerTooLarge("the RTF body unpacks to %s, the limit is %s"
                                % (_size(raw_size), _size(limit)))
    if magic == 0x414C454D:           # "MELA": stored
        return bytes(data[16:16 + raw_size])
    if magic != 0x75465A4C:           # "LZFu"
        raise ContainerError(MSG_DAMAGED + ": unknown RTF compression")
    window = bytearray(4096)
    window[:len(_RTF_PREBUF)] = _RTF_PREBUF
    wpos = len(_RTF_PREBUF)
    out = bytearray()
    pos, end = 16, min(len(data), comp_size + 4)
    while pos < end and len(out) < raw_size:
        control = data[pos]
        pos += 1
        for bit in range(8):
            if pos >= end:
                break
            if control & (1 << bit):
                if pos + 1 >= end:
                    return bytes(out[:raw_size])
                word = (data[pos] << 8) | data[pos + 1]
                pos += 2
                offset, length = word >> 4, (word & 0xF) + 2
                if offset == wpos:    # the end marker
                    return bytes(out[:raw_size])
                for i in range(length):
                    byte = window[(offset + i) & 0xFFF]
                    out.append(byte)
                    window[wpos] = byte
                    wpos = (wpos + 1) & 0xFFF
            else:
                byte = data[pos]
                pos += 1
                out.append(byte)
                window[wpos] = byte
                wpos = (wpos + 1) & 0xFFF
    return bytes(out[:raw_size])


def _msg_body(props):
    """The plain text body, else the HTML one as text, else the RTF one."""
    text = props.string(0x1000)
    if text and text.strip():
        return text.replace("\r\n", "\n").strip()
    markup = props.binary(0x1013)
    if markup:
        codec = _codepage(props.long(0x3FDE), _html_charset(markup) or props.codec)
        markup = markup.decode(codec, "replace")
    else:
        markup = props.string(0x1013)
    if markup and markup.strip():
        text = html_text(markup)
        if text:
            return text
    packed = props.binary(0x1009)
    if not packed:
        return ""
    rtf = decompress_rtf(packed, MAX_MEMBER_BYTES)
    module = _rtf_text()
    try:
        text = (html_text(module.html_of(rtf)) if module.is_html(rtf)
                else module.to_text(rtf))
    except module.RtfError:
        return ""
    return text.replace("\x00", "").strip()


def _msg_member(msg, path, index, codec, budget, readable, images):
    props = _Props(msg, path, _PART_PROPS, codec)
    method = props.long(0x3705)                  # PR_ATTACH_METHOD
    label = props.string(0x3707) or props.string(0x3704) or props.string(0x3001)
    if method in (5, 6) or msg.entry(path + [_ATTACH_OBJECT]) is not None:
        if method == 6:
            return Member(_clean_name(label, "object-%d" % index), None, reason=OLE_OBJECT)
        name = _clean_name(label, "message-%d.msg" % index)
        return Member(name if _ext(name) == ".msg" else name + ".msg", None, reason=NESTED)
    name = _clean_name(label, "attachment-%d" % index)
    if method in (2, 3, 4, 7):
        return Member(name, None, reason=LINKED)
    node = msg.entry(path + [_ATTACH_DATA])
    if node is None or node.entry_type != msg.stream_type:
        return Member(name, 0, reason=EMPTY)
    if node.size > msg.limit:
        raise ContainerError(MSG_DAMAGED + ": a stream larger than the file")
    member = Member(name, node.size)
    member.reason = _classify(name, readable, images)
    if member.reason or not budget.fits(member):
        return member
    if not node.size:
        member.reason = EMPTY
        return member
    data = msg.stream(path + [_ATTACH_DATA])
    budget.take(len(data))
    member.data = data
    return member


def _open_msg(raw, file, readable, images):
    try:
        return _read_msg(raw, file, readable, images)
    except ContainerError:
        raise
    except Exception:  # noqa: BLE001 -- olefile on a crafted file: any failure refuses it
        raise ContainerError(MSG_DAMAGED)


def _read_msg(raw, file, readable, images):
    msg = _MsgFile(raw)
    try:
        if msg.entry([_PROPS]) is None:
            raise ContainerError("not an Outlook message (no message properties)")
        props = _Props(msg, [], _ROOT_PROPS)
        container = Container("msg", file)
        container.headers = _msg_headers(msg, props)
        container.body = _msg_body(props)
        attachments = msg.storages([], _ATTACH)
        if len(attachments) > MAX_FILES:
            raise ContainerTooLarge("the message has %d attachments, the limit is %d"
                                    % (len(attachments), MAX_FILES))
        budget = _Budget()
        for index, storage in enumerate(attachments, start=1):
            container.members.append(_msg_member(msg, [storage], index, props.codec, budget,
                                                 readable, images))
        return container
    finally:
        msg.close()
