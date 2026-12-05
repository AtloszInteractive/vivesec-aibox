"""E-mail messages (EML) and ZIP archives: their own text and the files inside.

Both are containers. `open_container` returns a Container: the message's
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
  listed, not read.
- RAG_ARCHIVE_MAX_UNPACKED_BYTES: what is unpacked of one file in total; the
  entries past it are listed, not read.

Only one level is opened: an archive or message inside one is listed, not
opened. Encrypted entries and entries whose path is absolute or climbs out
(`..`) are listed, never read; nothing is written to disk. The scope and the
access rights of the container apply to everything in it.

Stdlib only (zipfile, email).
"""
import email
import email.policy
import io
import os
import posixpath
import re
import zipfile
import zlib
from email.utils import getaddresses
from html.parser import HTMLParser

SEP = " \u203a "
EXTS = frozenset((".eml", ".zip"))
RECOGNISED_ONLY = {".msg": "Outlook .msg messages are not read; save the message as .eml"}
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
        self.kind = kind              # "eml" | "zip"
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
    if ext in EXTS or ext in RECOGNISED_ONLY:
        return NESTED if ext in EXTS else RECOGNISED_ONLY[ext]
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


def _attachment_name(part, index):
    try:
        name = part.get_filename()
    except (ValueError, TypeError, IndexError):
        name = None
    if not name and part.get_content_type() == "message/rfc822":
        name = "message-%d.eml" % index
    name = re.sub(r"[\x00-\x1f]", "", (name or "").replace("\\", "/")).strip()
    # an attachment is a file, never a path
    name = name.rsplit("/", 1)[-1].strip(". ") or "attachment-%d" % index
    return name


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
