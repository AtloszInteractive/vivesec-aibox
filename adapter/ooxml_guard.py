"""Closed check of an OOXML package: Word, Excel, PowerPoint (E32, S1).

Every file the box takes as a template or a sample (a .docx/.dotx,
.xlsx/.xltx, .pptx/.potx), and every file it writes by filling one, goes
through check(). The check reads the whole package with limits and refuses it
as a whole -- it never cleans quietly -- when it holds anything that could
act on its own or fetch from elsewhere:

    code              what refuses the package
    not_docx/not_xlsx/not_pptx/not_ooxml
                      not a package of that kind (also a .docx named .xlsx)
    too_large         size, part count or unpacked size over the limits
                      (zip bomb)
    broken            damaged: bad zip or XML, a part twice (names differ only
                      in case), a missing part, an encrypted or odd zip entry
    macros            VBA, macro-enabled types and names (.docm/.xlsm/.pptm),
                      Excel 4 macro sheets, ActiveX and form controls, ribbon
                      customisation, PowerPoint program/macro actions
    embedded_object   OLE objects, embedded packages, altChunk imports
    linked_content    a relationship to anything outside the package (except
                      http/https/mailto hyperlinks), linked pictures, file or
                      network paths, an attached template inside the package or
                      on any other part than Word's settings, a linked file action
    external_data     external workbook links, data connections, query tables,
                      volatile dependencies, a formula pointing at another
                      file, a mail merge data source
    unsafe_formula    DDE (cmd|'..'!A1), WEBSERVICE, IMAGE, RTD, CALL,
                      REGISTER, EXEC, add-in and VBA functions (_xludf., _xll.)
    unsafe_field      a Word field outside DOCUMENT_FIELDS (INCLUDETEXT,
                      INCLUDEPICTURE, LINK, DDE, DATABASE, MACROBUTTON ...)
    pivot             pivot caches and tables, slicers, timelines (first round)
    revisions         tracked changes (first round)
    comments          comments and notes (first round)
    unsupported_content
                      a part type outside the whitelist of the format, a DTD
    picture_type      a picture of an unknown type or not what it says
    unsupported_layout
                      a relationship target outside the package tree

The codes are stable: they go to the audit and the page. OoxmlInvalid.detail
says where, for the log (part name, at most 200 characters, no control
characters).

One thing passes but never stays: Word's external attached template (the
attachedTemplate relationship of word/settings.xml pointing at a file://, UNC
or http(s) target -- the template a document was made from). The box never
follows it; OoxmlPackage.notices names it ({"code":
"attached_template_removed", "detail": the target, loggable}) so the user can
be told, and rebuild() -- and stored_copy(), the copy to keep -- drops the
relationship and settings' w:attachedTemplate element.

The result, OoxmlPackage, is the package as read: its format, its parts with
their content types, the relationships of each part with resolved targets,
and helpers for the main part, the sheets and the slides. The fillers read
from it and write their result with rebuild(), which checks the output again.

The lower-level readers (Package, xml, rels, resolve, no_links, check_fields,
picture_ok) are shared with templates.py, whose Word frame takes only a few
parts of a package and checks those. Pure stdlib.
"""
import collections
import io
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
import zlib

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = R + "/"
OOXML = "application/vnd.openxmlformats-officedocument."
RELS_TYPE = "application/vnd.openxmlformats-package.relationships+xml"
CORE_TYPE = "application/vnd.openxmlformats-package.core-properties+xml"

CODES = ("not_docx", "not_xlsx", "not_pptx", "not_ooxml", "too_large", "broken", "macros",
         "embedded_object", "linked_content", "external_data", "unsafe_formula", "unsafe_field",
         "pivot", "revisions", "comments", "unsupported_content", "picture_type",
         "unsupported_layout")
# What check() lets through, tells (OoxmlPackage.notices) and rebuild() drops.
NOTICES = ("attached_template_removed",)
FORMATS = ("docx", "xlsx", "pptx")

Limits = collections.namedtuple("Limits", "max_bytes max_entries max_part max_total")
# A sample of a few thousand rows with pictures fits; a zip bomb does not.
LIMITS = Limits(max_bytes=20 * 1024 * 1024, max_entries=2000, max_part=32 * 1024 * 1024,
                max_total=128 * 1024 * 1024)

PICTURE_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "gif": "image/gif",
                 "bmp": "image/bmp", "tiff": "image/tiff", "emf": "image/x-emf",
                 "wmf": "image/x-wmf", "svg": "image/svg+xml"}
PICTURE_EXT = {"jpg": "jpeg", "tif": "tiff"}
_PICTURE_BY_TYPE = dict({ctype: ext for ext, ctype in PICTURE_TYPES.items()},
                        **{"image/jpg": "jpeg", "image/pjpeg": "jpeg", "image/emf": "emf",
                           "image/wmf": "wmf"})

# Fields a Word header or footer may hold: page numbers, dates, document
# properties. Any other (INCLUDEPICTURE, INCLUDETEXT, LINK, DDE, DATABASE ...)
# may fetch from elsewhere when the fields are updated.
SAFE_FIELDS = frozenset((
    "", "=", "PAGE", "NUMPAGES", "SECTIONPAGES", "SECTION", "DATE", "TIME", "CREATEDATE",
    "SAVEDATE", "PRINTDATE", "TITLE", "SUBJECT", "AUTHOR", "KEYWORDS", "COMMENTS",
    "LASTSAVEDBY", "FILENAME", "STYLEREF", "DOCPROPERTY", "REVNUM", "IF", "HYPERLINK"))
# The fields a whole document may hold besides: references, numbering and
# indexes inside the document, legacy form fields, mail merge placeholders.
DOCUMENT_FIELDS = SAFE_FIELDS | frozenset((
    "TOC", "TC", "REF", "PAGEREF", "NOTEREF", "SEQ", "XE", "INDEX", "TA", "TOA", "LISTNUM",
    "AUTONUM", "AUTONUMLGL", "AUTONUMOUT", "FORMTEXT", "FORMCHECKBOX", "FORMDROPDOWN",
    "MERGEFIELD", "MERGEREC", "MERGESEQ", "NEXT", "NEXTIF", "SKIPIF", "SYMBOL", "EQ", "ADVANCE",
    "QUOTE", "SET", "NUMWORDS", "NUMCHARS", "NUMPAGES", "EDITTIME", "FILESIZE", "TEMPLATE",
    "USERNAME", "USERINITIALS", "USERADDRESS", "DOCVARIABLE", "BIBLIOGRAPHY", "CITATION",
    "GREETINGLINE", "ADDRESSBLOCK", "COMPARE", "GOTOBUTTON", "SHAPE", "BIDIOUTLINE"))

_XML_TYPES = {
    "common": (CORE_TYPE, RELS_TYPE, OOXML + "extended-properties+xml",
               OOXML + "custom-properties+xml", OOXML + "customXmlProperties+xml",
               OOXML + "theme+xml", OOXML + "themeOverride+xml",
               OOXML + "drawingml.chart+xml", OOXML + "drawingml.chartshapes+xml",
               "application/vnd.ms-office.chartstyle+xml",
               "application/vnd.ms-office.chartcolorstyle+xml",
               OOXML + "drawingml.diagramData+xml", OOXML + "drawingml.diagramLayout+xml",
               OOXML + "drawingml.diagramStyle+xml", OOXML + "drawingml.diagramColors+xml",
               "application/vnd.ms-office.drawingml.diagramDrawing+xml",
               OOXML + "vmlDrawing"),
    "docx": tuple(OOXML + "wordprocessingml." + t for t in (
        "document.main+xml", "template.main+xml", "styles+xml", "settings+xml",
        "webSettings+xml", "fontTable+xml", "numbering+xml", "header+xml", "footer+xml",
        "footnotes+xml", "endnotes+xml", "document.glossary+xml", "people+xml")) + (
        "application/vnd.ms-word.stylesWithEffects+xml",),
    "xlsx": tuple(OOXML + "spreadsheetml." + t for t in (
        "sheet.main+xml", "template.main+xml", "worksheet+xml", "chartsheet+xml",
        "sharedStrings+xml", "styles+xml", "calcChain+xml", "table+xml",
        "tableSingleCells+xml", "sheetMetadata+xml")) + (
        OOXML + "drawing+xml", "application/vnd.ms-excel.person+xml"),
    "pptx": tuple(OOXML + "presentationml." + t for t in (
        "presentation.main+xml", "template.main+xml", "slide+xml", "slideLayout+xml",
        "slideMaster+xml", "notesSlide+xml", "notesMaster+xml", "handoutMaster+xml",
        "presProps+xml", "viewProps+xml", "tableStyles+xml", "tags+xml",
        "commentAuthors+xml")) + (
        "application/vnd.ms-powerpoint.authors+xml",
        "application/vnd.ms-powerpoint.revisioninfo+xml",
        "application/vnd.ms-powerpoint.changesinfo+xml"),
}
# Kept as they are, not read: printer settings (a DEVMODE blob) and fonts.
_BINARY_TYPES = {
    "common": (),
    "docx": (OOXML + "wordprocessingml.printerSettings", OOXML + "obfuscatedFont"),
    "xlsx": (OOXML + "spreadsheetml.printerSettings",),
    "pptx": (OOXML + "presentationml.printerSettings", "application/x-fontdata",
             "application/x-font-ttf", OOXML + "obfuscatedFont"),
}
MAIN_TYPES = {
    OOXML + "wordprocessingml.document.main+xml": ("docx", False),
    OOXML + "wordprocessingml.template.main+xml": ("docx", True),
    OOXML + "spreadsheetml.sheet.main+xml": ("xlsx", False),
    OOXML + "spreadsheetml.template.main+xml": ("xlsx", True),
    OOXML + "presentationml.presentation.main+xml": ("pptx", False),
    OOXML + "presentationml.template.main+xml": ("pptx", True),
}
DOCUMENT_MAIN = {"docx": OOXML + "wordprocessingml.document.main+xml",
                 "xlsx": OOXML + "spreadsheetml.sheet.main+xml",
                 "pptx": OOXML + "presentationml.presentation.main+xml"}
# Part types refused with their own code (the rest outside the whitelist is
# unsupported_content).
_REFUSED_TYPES = {
    "application/vnd.ms-office.vbaproject": "macros",
    "application/vnd.ms-word.vbadata+xml": "macros",
    "application/vnd.ms-word.keymapcustomizations+xml": "macros",
    "application/vnd.ms-word.attachedtoolbars": "macros",
    "application/vnd.ms-office.activex+xml": "macros",
    "application/vnd.ms-office.activex": "macros",
    "application/vnd.ms-excel.macrosheet+xml": "macros",
    "application/vnd.ms-excel.intlmacrosheet+xml": "macros",
    "application/vnd.ms-excel.controlproperties+xml": "macros",
    (OOXML + "spreadsheetml.dialogsheet+xml").casefold(): "macros",
    (OOXML + "oleObject").casefold(): "embedded_object",
    (OOXML + "package").casefold(): "embedded_object",
    (OOXML + "spreadsheetml.externalLink+xml").casefold(): "external_data",
    (OOXML + "spreadsheetml.connections+xml").casefold(): "external_data",
    (OOXML + "spreadsheetml.queryTable+xml").casefold(): "external_data",
    (OOXML + "spreadsheetml.volatileDependencies+xml").casefold(): "external_data",
    (OOXML + "spreadsheetml.pivotTable+xml").casefold(): "pivot",
    (OOXML + "spreadsheetml.pivotCacheDefinition+xml").casefold(): "pivot",
    (OOXML + "spreadsheetml.pivotCacheRecords+xml").casefold(): "pivot",
    "application/vnd.ms-excel.slicer+xml": "pivot",
    "application/vnd.ms-excel.slicercache+xml": "pivot",
    "application/vnd.ms-excel.timeline+xml": "pivot",
    "application/vnd.ms-excel.timelinecache+xml": "pivot",
    (OOXML + "spreadsheetml.revisionHeaders+xml").casefold(): "revisions",
    (OOXML + "spreadsheetml.revisionLog+xml").casefold(): "revisions",
    (OOXML + "spreadsheetml.userNames+xml").casefold(): "revisions",
    (OOXML + "wordprocessingml.comments+xml").casefold(): "comments",
    (OOXML + "wordprocessingml.commentsExtended+xml").casefold(): "comments",
    (OOXML + "wordprocessingml.commentsIds+xml").casefold(): "comments",
    "application/vnd.ms-word.commentsextensible+xml": "comments",
    (OOXML + "spreadsheetml.comments+xml").casefold(): "comments",
    "application/vnd.ms-excel.threadedcomments+xml": "comments",
    (OOXML + "presentationml.comments+xml").casefold(): "comments",
    "application/vnd.ms-powerpoint.comments+xml": "comments",
}
# Relationship types (last segment) refused whatever they point at.
_REFUSED_RELS = {
    "vbaProject": "macros", "wordVbaData": "macros", "keyMapCustomizations": "macros",
    "attachedToolbars": "macros", "control": "macros", "activeXControlBinary": "macros",
    "xlMacrosheet": "macros", "xlIntlMacrosheet": "macros", "dialogsheet": "macros",
    "extensibility": "macros", "ctrlProp": "macros",
    "oleObject": "embedded_object", "package": "embedded_object", "aFChunk": "embedded_object",
    "subDocument": "linked_content", "attachedTemplate": "linked_content",
    "frame": "linked_content",
    "externalLink": "external_data", "connections": "external_data", "queryTable": "external_data",
    "volatileDependencies": "external_data", "mailMergeSource": "external_data",
    "mailMergeHeaderSource": "external_data", "mailMergeRecipientData": "external_data",
    "pivotTable": "pivot", "pivotCacheDefinition": "pivot", "pivotCacheRecords": "pivot",
    "slicer": "pivot", "slicerCache": "pivot", "timeline": "pivot", "timelineCache": "pivot",
    "revisionHeaders": "revisions", "revisionLog": "revisions", "usernames": "revisions",
    "comments": "comments", "commentsExtended": "comments", "commentsIds": "comments",
    "commentsExtensible": "comments", "threadedComment": "comments",
}
_MACRO_EXT = frozenset(("docm", "dotm", "xlsm", "xltm", "xlam", "xlsb", "pptm", "potm", "ppsm",
                        "ppam"))
_KIND_EXT = {"docx": "docx", "dotx": "docx", "xlsx": "xlsx", "xltx": "xlsx", "pptx": "pptx",
             "potx": "pptx"}
_REVISION_TAGS = frozenset("{%s}%s" % (W, t) for t in (
    "ins", "del", "moveFrom", "moveTo", "moveFromRangeStart", "moveToRangeStart", "rPrChange",
    "pPrChange", "sectPrChange", "tblPrChange", "tblGridChange", "tcPrChange", "trPrChange",
    "tblPrExChange", "numberingChange", "cellIns", "cellDel", "cellMerge", "delText",
    "delInstrText"))
_COMMENT_TAGS = frozenset("{%s}%s" % (W, t) for t in (
    "commentRangeStart", "commentRangeEnd", "commentReference"))
# Element local names refused anywhere in a part, by format.
_REFUSED_ELEMENTS = {
    "docx": {"object": "embedded_object", "altChunk": "embedded_object",
             "control": "macros", "subDoc": "linked_content", "mailMerge": "external_data"},
    "xlsx": {"oleObjects": "embedded_object", "controls": "macros",
             "externalReferences": "external_data", "FmlaMacro": "macros"},
    "pptx": {"oleObj": "embedded_object", "control": "macros"},
}
_FORMULA_ELEMENTS = frozenset(("f", "formula", "formula1", "formula2", "definedName"))
# Spreadsheet cells, names, validation and conditional formats, their 2010
# extensions (xm:f), and chart series.
_FORMULA_NS = ("{%s}" % S, "{http://schemas.microsoft.com/office/excel/",
               "{http://schemas.openxmlformats.org/drawingml/2006/chart}")
_SAFE_ACTIONS = ("ppaction://hlinksldjump", "ppaction://hlinkshowjump", "ppaction://noaction",
                 "ppaction://customshow", "ppaction://media")
_MACRO_NAMES = frozenset(("auto_open", "auto_close", "auto_activate", "auto_deactivate",
                          "_xlnm.auto_open", "_xlnm.auto_close"))

_RID = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]{0,63}$")
LINK = re.compile(r"^(?:https?://|mailto:)[^\s\"<>]{1,2000}$", re.I)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_REL_ELEMENT = re.compile(
    r"""<(?:\w+:)?Relationship\b[^>]*?\bId\s*=\s*["'](?P<id>[^"']*)["'][^>]*?"""
    r"""(?:/>|>\s*</(?:\w+:)?Relationship\s*>)""")
_ATTACHED_ELEMENT = re.compile(
    r"""<(?:\w+:)?attachedTemplate\b[^>]*?\b\w+:id\s*=\s*["'](?P<id>[^"']*)["'][^>]*?"""
    r"""(?:/>|>\s*</(?:\w+:)?attachedTemplate\s*>)""")
_SVG_BAD = re.compile(r"<script|<foreignobject|@import|javascript:|\son[a-z]+\s*=")
_SVG_LINK = re.compile(r"""(?:href|src)\s*=\s*["']\s*(?!#|data:image/)""")
_SVG_URL = re.compile(r"""url\(\s*["']?\s*(?!#|data:image/)""")
_FORMULA_STRING = re.compile(r'"(?:[^"]|"")*"')
_FORMULA_QUOTED = re.compile(r"'(?:[^']|'')*'")
# [1]Sheet1!A1, [1]!Name, [Book.xlsx]Sheet1!A1 -- not Table1[Column] or [@Column].
_FORMULA_EXTERNAL = re.compile(r"(?<![\w\]\[@#.])\[[^\[\]]*\][^\s!()=,;+\-*/^&<>%:'\"\[\]]*!")
_FORMULA_FETCH = re.compile(
    r"(?<![\w.])(?:_xlfn\.|_xlws\.)?(?:WEBSERVICE|IMAGE|RTD|CALL|REGISTER(?:\.ID)?|EXEC|"
    r"DDE|DDEAUTO)\s*\(|(?<![\w.])_(?:xludf|xll)\.", re.I)


class OoxmlInvalid(ValueError):
    """A package that cannot be used; `code` (one of CODES) names the reason
    for the page and the audit, `detail` where for the log."""

    def __init__(self, code, detail=""):
        detail = loggable(detail, 200)
        super().__init__("%s (%s)" % (code, detail) if detail else code)
        self.code = code
        self.detail = detail


def loggable(text, limit):
    """`text` for a log line: no control characters, at most `limit` characters."""
    text = _CONTROL.sub(" ", str(text or ""))
    return text if len(text) <= limit else text[:limit - 3] + "..."


def q(ns, name):
    return "{%s}%s" % (ns, name)


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


# -- reading -----------------------------------------------------------------------------


class Package:
    """An OOXML zip read with limits. Part names match without case, as OPC
    wants, so two parts that differ only in case make the package unusable."""

    def __init__(self, raw, kind, limits=LIMITS):
        if not isinstance(raw, (bytes, bytearray)) or not raw:
            raise OoxmlInvalid("not_" + kind)
        if len(raw) > limits.max_bytes:
            raise OoxmlInvalid("too_large")
        self.limits = limits
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(bytes(raw)))
            infos = self.zip.infolist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError):
            raise OoxmlInvalid("not_" + kind)
        if len(infos) > limits.max_entries:
            raise OoxmlInvalid("too_large", "%d parts" % len(infos))
        self.parts = {}
        for info in infos:
            key = info.filename.casefold()
            if key in self.parts:
                raise OoxmlInvalid("broken", "part %s twice" % info.filename)
            self.parts[key] = info
        self.total = 0

    def names(self):
        return [info.filename for info in self.parts.values()]

    def read(self, name):
        info = self.parts.get(name.casefold())
        if info is None:
            return None
        limits = self.limits
        if info.file_size > limits.max_part or self.total + info.file_size > limits.max_total:
            raise OoxmlInvalid("too_large", name)
        try:
            with self.zip.open(info) as handle:
                data = handle.read(limits.max_part + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError,
                OSError, ValueError):
            raise OoxmlInvalid("broken", name)
        if len(data) > limits.max_part:
            raise OoxmlInvalid("too_large", name)
        self.total += len(data)
        return data

    def need(self, name):
        data = self.read(name)
        if data is None:
            raise OoxmlInvalid("broken", "%s is missing" % name)
        return data


def xml(data, what):
    """One XML part. A DTD (entity expansion, external entities) or anything
    but UTF-8 refuses the package."""
    body = data[3:] if data[:3] == b"\xef\xbb\xbf" else data
    if body.lstrip()[:1] != b"<":
        raise OoxmlInvalid("broken", what)
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise OoxmlInvalid("unsupported_content", "%s: DTD" % what)
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        raise OoxmlInvalid("broken", what)


def content_types(pkg, kind):
    """({extension: type}, {part name: type}) of [Content_Types].xml, keys
    casefolded."""
    data = pkg.read("[Content_Types].xml")
    if data is None:
        raise OoxmlInvalid("not_" + kind)
    root = xml(data, "[Content_Types].xml")
    defaults = {(e.get("Extension") or "").casefold(): e.get("ContentType") or ""
                for e in root.iter(q(TYPES_NS, "Default"))}
    overrides = {(e.get("PartName") or "").lstrip("/").casefold(): e.get("ContentType") or ""
                 for e in root.iter(q(TYPES_NS, "Override"))}
    return defaults, overrides


def type_of(name, types):
    defaults, overrides = types
    base = posixpath.basename(name)
    ext = base.rsplit(".", 1)[1] if "." in base else ""
    return overrides.get(name.casefold()) or defaults.get(ext.casefold(), "")


def rels_name(part):
    folder, base = posixpath.split(part)
    return posixpath.join(folder, "_rels", base + ".rels")


def rels(pkg, part):
    """{Id: (Type, Target, external)} of one part ("" is the package itself)."""
    name = rels_name(part)
    data = pkg.read(name)
    return {} if data is None else parse_rels(data, name)


def parse_rels(data, name):
    """{Id: (Type, Target, external)} of the relationship part `name`."""
    out = {}
    for rel in xml(data, name).iter(q(PKG, "Relationship")):
        rid, kind, target = rel.get("Id"), rel.get("Type"), rel.get("Target")
        if not rid or not _RID.match(rid) or not kind or target is None or rid in out:
            raise OoxmlInvalid("broken", name)
        out[rid] = (kind, target, (rel.get("TargetMode") or "Internal") == "External")
    return out


def resolve(part, target):
    """The package part an internal relationship of `part` points at."""
    path = urllib.parse.unquote(target or "")
    if not path or any(c in path for c in "\\:?#\x00"):
        raise OoxmlInvalid("unsupported_layout", (target or "")[:80])
    path = path[1:] if path.startswith("/") else posixpath.join(posixpath.dirname(part), path)
    path = posixpath.normpath(path)
    if path in (".", "..") or path.startswith(("../", "/")):
        raise OoxmlInvalid("unsupported_layout", target[:80])
    return path


def single(relations, part, kind, required=False):
    """The one part `part` points at with a `kind` relationship (None)."""
    found = [(target, external) for rel_type, target, external in relations.values()
             if rel_type == REL + kind]
    if len(found) > 1:
        raise OoxmlInvalid("broken", "%s twice" % kind)
    if not found:
        if required:
            raise OoxmlInvalid("unsupported_layout", "no %s" % kind)
        return None
    target, external = found[0]
    if external:
        raise OoxmlInvalid("linked_content", kind)
    return resolve(part, target)


def no_links(root, what):
    """No picture or object pulled in by an attribute (VML src/href, a file or
    network path), which no relationship would show."""
    for element in root.iter():
        for key, value in element.attrib.items():
            local = key.rsplit("}", 1)[-1].casefold()
            text = (value or "").strip().casefold()
            if (local in ("href", "src") and text and not text.startswith("#")) \
                    or text.startswith(("file:", "\\\\")):
                raise OoxmlInvalid("linked_content", "%s: %s" % (what, local))


def check_fields(root, what, allowed=SAFE_FIELDS):
    """Every Word field must be an `allowed` one. A field's instruction may be
    spread over several runs, and fields nest."""
    open_fields = []

    def check(instruction):
        words = instruction.split()
        word = words[0].upper() if words else ""
        if word.startswith("="):
            word = "="
        if word not in allowed:
            raise OoxmlInvalid("unsafe_field", "%s: %s" % (what, word[:40]))

    for element in root.iter():
        if element.tag == q(W, "fldSimple"):
            check(element.get(q(W, "instr")) or "")
        elif element.tag == q(W, "fldChar"):
            kind = element.get(q(W, "fldCharType"))
            if kind == "begin":
                open_fields.append([])
            elif kind == "end" and open_fields:
                check("".join(open_fields.pop()))
        elif element.tag in (q(W, "instrText"), q(W, "delInstrText")):
            if open_fields:
                open_fields[-1].append(element.text or "")
            else:
                check(element.text or "")
    for parts in open_fields:
        check("".join(parts))


def check_formula(text, what):
    """A spreadsheet formula (cell, defined name, validation, conditional
    format, chart series) that stays inside the workbook and fetches
    nothing."""
    text = _FORMULA_STRING.sub('""', text or "")
    bare = _FORMULA_QUOTED.sub("Sheet", text)
    if "|" in bare:
        raise OoxmlInvalid("unsafe_formula", "%s: DDE" % what)
    for quoted in _FORMULA_QUOTED.findall(text):
        # A sheet name cannot hold any of these; a file path does.
        if any(c in quoted for c in "[]\\/:"):
            raise OoxmlInvalid("external_data", "%s: %s" % (what, quoted[:60]))
    text = bare
    if _FORMULA_EXTERNAL.search(text):
        raise OoxmlInvalid("external_data", "%s: %s" % (what, text[:60]))
    found = _FORMULA_FETCH.search(text)
    if found:
        raise OoxmlInvalid("unsafe_formula", "%s: %s" % (what, found.group(0)[:40]))


def _svg_ok(data):
    try:
        text = data.decode("utf-8-sig").casefold()
    except UnicodeDecodeError:
        return False
    if _SVG_BAD.search(text) or _SVG_LINK.search(text) or _SVG_URL.search(text):
        raise OoxmlInvalid("linked_content", "svg picture")
    return xml(data, "svg picture").tag in ("svg", "{http://www.w3.org/2000/svg}svg")


def picture_ok(ext, data):
    """The picture is what its name says (magic bytes)."""
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if ext == "gif":
        return data[:6] in (b"GIF87a", b"GIF89a")
    if ext == "bmp":
        return data.startswith(b"BM")
    if ext == "tiff":
        return data[:4] in (b"II*\x00", b"MM\x00*")
    if ext == "emf":
        return data[40:44] == b" EMF"
    if ext == "wmf":
        return data[:4] in (b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00", b"\x02\x00\x09\x00")
    if ext == "svg":
        return _svg_ok(data)
    return False


# -- the whole package -------------------------------------------------------------------


Rel = collections.namedtuple("Rel", "id type kind target external")
Rel.__doc__ = ("One relationship: `type` the full URI, `kind` its last segment, `target` a "
               "part name (internal) or the URL (external).")


class OoxmlPackage:
    """A package that passed check(): read-only views of its parts.

    format    "docx" | "xlsx" | "pptx"
    template  True for .dotx/.xltx/.potx
    main      the main part (word/document.xml, xl/workbook.xml, ...)
    """

    def __init__(self, fmt, template, main, order, data, types, relations, notices=(),
                 dropped=()):
        self.format = fmt
        self.template = template
        self.main = main
        # What check() let through but the box drops, for the log and the user:
        # [{"code": one of NOTICES, "detail": loggable}].
        self.notices = [dict(n) for n in notices]
        self._dropped = list(dropped)  # [(source part, its .rels part, relationship id)]
        self._order = order          # every zip entry name, in zip order
        self._data = data            # entry name -> bytes
        self._types = types          # part name -> content type
        self._rels = relations       # source part ("" package) -> [Rel]
        self._names = {name.casefold(): name for name in order}

    def _name(self, name):
        found = self._names.get((name or "").casefold())
        if found is None:
            raise KeyError(name)
        return found

    def names(self):
        """The parts (not the relationship parts, not [Content_Types].xml)."""
        return [name for name in self._order if name in self._types]

    def has(self, name):
        return (name or "").casefold() in self._names

    def content_type(self, name):
        return self._types[self._name(name)]

    def data(self, name):
        return self._data[self._name(name)]

    def xml(self, name):
        """A fresh parse of an XML part: the caller may change it."""
        return xml(self.data(name), name)

    def rels(self, name=""):
        """The relationships of a part ("" for the package), in file order."""
        return list(self._rels.get(self._name(name) if name else "", ()))

    def rel(self, name, rid):
        return next((rel for rel in self.rels(name) if rel.id == rid), None)

    def related(self, name, kind):
        """The internal targets of `name`'s relationships of `kind`."""
        return [rel.target for rel in self.rels(name) if rel.kind == kind and not rel.external]

    def sheets(self):
        """[(sheet name, worksheet part)] of a workbook, in tab order."""
        if self.format != "xlsx":
            return []
        out = []
        for sheet in self.xml(self.main).iter(q(S, "sheet")):
            rel = self.rel(self.main, sheet.get(q(R, "id")) or "")
            if rel is not None and rel.kind == "worksheet" and not rel.external:
                out.append((sheet.get("name") or "", rel.target))
        return out

    def slides(self):
        """The slide parts of a presentation, in show order."""
        if self.format != "pptx":
            return []
        out = []
        for slide in self.xml(self.main).iter(q(P, "sldId")):
            rel = self.rel(self.main, slide.get(q(R, "id")) or "")
            if rel is not None and rel.kind == "slide" and not rel.external:
                out.append(rel.target)
        return out

    def masters(self):
        """The slide master parts of a presentation."""
        return self.related(self.main, "slideMaster") if self.format == "pptx" else []

    def rebuild(self, changes=None, document=False, limits=LIMITS):
        """A new package: this one with `changes` ({name: bytes | str | None};
        None drops a part, a new name is added at the end). `document` turns
        a template (.dotx/.xltx/.potx) into a document of its format. The
        result passes check() again, or OoxmlInvalid."""
        changes = {(name or "").casefold(): (name, value)
                   for name, value in (changes or {}).items()}
        if document and self.template:
            entry = self._name("[Content_Types].xml")
            types = changes.get(entry.casefold(), (None, None))[1]
            types = self._data[entry] if types is None else types
            if isinstance(types, bytes):
                types = types.decode("utf-8-sig")
            main = self.main.casefold()

            def turn(match):
                tag = match.group(0)
                part = re.search(r'PartName\s*=\s*"([^"]*)"', tag)
                if part is None or part.group(1).lstrip("/").casefold() != main:
                    return tag
                return re.sub(r'ContentType\s*=\s*"[^"]*"',
                              'ContentType="%s"' % DOCUMENT_MAIN[self.format], tag)

            changes[entry.casefold()] = (entry, re.sub(r"<(?:\w+:)?Override\b[^>]*>", turn,
                                                       types).encode("utf-8"))
        for source, rels_part, rid in self._dropped:
            for part, pattern in ((rels_part, _REL_ELEMENT), (source, _ATTACHED_ELEMENT)):
                key = part.casefold()
                value = changes[key][1] if key in changes else self._data[part]
                if value is None:
                    continue
                if isinstance(value, bytes):
                    value = value.decode("utf-8-sig")
                value = re.sub(pattern, lambda m: "" if m.group("id") == rid else m.group(0),
                               value)
                changes[key] = (part, value.encode("utf-8"))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name in self._order:
                if name.endswith("/"):
                    continue
                key = name.casefold()
                value = changes.pop(key)[1] if key in changes else self._data[name]
                if value is not None:
                    z.writestr(name, value)
            for name, value in changes.values():
                if value is not None:
                    z.writestr(name, value)
        out = buf.getvalue()
        again = check(out, self.format, limits=limits)
        if again.notices:
            raise OoxmlInvalid("broken", "could not drop %s" % again.notices[0]["code"])
        return out

    def summary(self):
        """Counts for the log and the page."""
        pictures = sum(1 for t in self._types.values() if t.casefold().startswith("image/"))
        return {"format": self.format, "template": self.template, "parts": len(self._types),
                "pictures": pictures, "sheets": len(self.sheets()), "slides": len(self.slides())}


def _bad_entry(info):
    name = info.filename
    return (not name or name.startswith("/") or "\\" in name or "\x00" in name
            or any(seg in ("..", ".") for seg in name.split("/")[:-1])
            or info.flag_bits & 0x1)


def _part_kind(name, ctype, fmt):
    """"xml", "picture:<ext>" or "binary" for an allowed part, else OoxmlInvalid."""
    low = ctype.casefold()
    if not ctype:
        raise OoxmlInvalid("unsupported_content", "%s: no content type" % name)
    if "macroenabled" in low:
        raise OoxmlInvalid("macros", name)
    if "/embeddings/" in "/" + name.casefold():
        raise OoxmlInvalid("embedded_object", name)
    if low in _REFUSED_TYPES:
        raise OoxmlInvalid(_REFUSED_TYPES[low], name)
    if low.startswith("image/"):
        ext = _PICTURE_BY_TYPE.get(low)
        if ext is None:
            raise OoxmlInvalid("picture_type", "%s: %s" % (name, ctype[:40]))
        return "picture:" + ext
    if ctype in _XML_TYPES["common"] or ctype in _XML_TYPES[fmt]:
        return "xml"
    if low == "application/xml" and name.casefold().startswith("customxml/"):
        return "xml"
    if ctype in _BINARY_TYPES[fmt]:
        return "binary"
    raise OoxmlInvalid("unsupported_content", "%s: %s" % (name, ctype[:60]))


def _check_xml(root, name, ctype, fmt):
    """The content checks of one XML part of a `fmt` package."""
    no_links(root, name)
    refused = _REFUSED_ELEMENTS[fmt]
    word = fmt == "docx" and ctype.startswith(OOXML + "wordprocessingml.")
    for element in root.iter():
        tag = element.tag
        local = _local(tag)
        if local == "OLEObject":
            raise OoxmlInvalid("embedded_object", name)
        if local in refused:
            raise OoxmlInvalid(refused[local], "%s: %s" % (name, local))
        if word:
            if tag in _REVISION_TAGS:
                raise OoxmlInvalid("revisions", "%s: %s" % (name, local))
            if tag in _COMMENT_TAGS:
                raise OoxmlInvalid("comments", "%s: %s" % (name, local))
        if local == "ClientData" and (element.get("ObjectType") or "").casefold() == "note":
            raise OoxmlInvalid("comments", name)
        if local in _FORMULA_ELEMENTS and tag.startswith(_FORMULA_NS):
            if local == "definedName" and (element.get("name") or "").casefold() in _MACRO_NAMES:
                raise OoxmlInvalid("macros", "%s: %s" % (name, element.get("name")))
            check_formula(element.text, name)
        action = element.get("action")
        if action is not None:
            low = action.strip().casefold()
            if low.startswith(("ppaction://program", "ppaction://macro", "ppaction://ole")):
                raise OoxmlInvalid("macros", "%s: %s" % (name, low[:40]))
            if low and not low.startswith(_SAFE_ACTIONS):
                raise OoxmlInvalid("linked_content", "%s: %s" % (name, low[:40]))
    if word:
        check_fields(root, name, DOCUMENT_FIELDS)


def check(raw, kind=None, name=None, limits=LIMITS):
    """The whole package (bytes) checked; an OoxmlPackage, or OoxmlInvalid.
    `kind` ("docx" | "xlsx" | "pptx") is what the caller expects (None: any);
    `name` the file name, whose extension must agree."""
    if kind is not None and kind not in FORMATS:
        raise ValueError("unknown kind %r" % kind)
    if name:
        ext = posixpath.splitext(re.split(r"[\\/]", str(name))[-1])[1][1:].casefold()
        if ext in _MACRO_EXT:
            raise OoxmlInvalid("macros", "." + ext)
        named = _KIND_EXT.get(ext)
        if named is None or (kind is not None and named != kind):
            raise OoxmlInvalid("not_" + (kind or "ooxml"), "." + ext)
        kind = named
    expected = kind or "ooxml"
    pkg = Package(raw, expected, limits)
    infos = list(pkg.parts.values())
    if sum(info.file_size for info in infos) > limits.max_total:
        raise OoxmlInvalid("too_large", "unpacked size")
    for info in infos:
        if _bad_entry(info):
            raise OoxmlInvalid("broken", "entry %r" % info.filename[:80])
        low = info.filename.casefold()
        if low.endswith(("vbaproject.bin", "vbadata.xml")) or "/activex/" in low:
            raise OoxmlInvalid("macros", info.filename)
    types = content_types(pkg, expected)
    if any("macroenabled" in t.casefold() for t in list(types[0].values())
           + list(types[1].values())):
        raise OoxmlInvalid("macros", "[Content_Types].xml")
    main = [resolve("", target) for rel_type, target, external in rels(pkg, "").values()
            if rel_type == REL + "officeDocument" and not external]
    if len(main) != 1 or type_of(main[0], types) not in MAIN_TYPES:
        raise OoxmlInvalid("not_" + expected)
    fmt, template = MAIN_TYPES[type_of(main[0], types)]
    if kind is not None and fmt != kind:
        raise OoxmlInvalid("not_" + kind)
    main = pkg.parts[main[0].casefold()].filename if main[0].casefold() in pkg.parts else None
    if main is None:
        raise OoxmlInvalid("broken", "main part is missing")

    order, data, part_names, rel_parts = [], {}, [], []
    for info in infos:
        entry = info.filename
        order.append(entry)
        if entry.endswith("/"):
            continue
        data[entry] = pkg.need(entry)
        if entry == "[Content_Types].xml":
            continue
        folder, base = posixpath.split(entry)
        if posixpath.basename(folder) == "_rels" and base.casefold().endswith(".rels"):
            if type_of(entry, types) != RELS_TYPE:
                raise OoxmlInvalid("broken", "%s: content type" % entry)
            rel_parts.append(entry)
        else:
            part_names.append(entry)

    # The relationships first: what a part is for names the refusal better
    # than its content type.
    known = {name.casefold(): name for name in part_names}
    relations, notices, dropped = {}, [], []
    for entry in rel_parts:
        folder, base = posixpath.split(entry)
        source = posixpath.join(posixpath.dirname(folder), base[:-len(".rels")])
        if source and source.casefold() not in known:
            raise OoxmlInvalid("broken", "%s without its part" % entry)
        source = known.get(source.casefold(), "")
        out = []
        settings = fmt == "docx" and type_of(source, types) \
            == OOXML + "wordprocessingml.settings+xml"
        for rid, (rel_type, target, external) in parse_rels(data[entry], entry).items():
            rel_kind = rel_type.rstrip("/").rsplit("/", 1)[-1]
            if rel_kind == "attachedTemplate" and external and settings:
                # Word's link to the template a document was made from: never
                # followed, never kept (rebuild drops it), the user told.
                notices.append({"code": "attached_template_removed",
                                "detail": loggable(target, 120)})
                dropped.append((source, entry, rid))
                continue
            if rel_kind in _REFUSED_RELS:
                raise OoxmlInvalid(_REFUSED_RELS[rel_kind], "%s: %s" % (entry, rel_kind))
            if external:
                if rel_kind != "hyperlink" or not LINK.match(target.strip()):
                    raise OoxmlInvalid("linked_content", "%s: %s" % (entry, rel_kind))
                out.append(Rel(rid, rel_type, rel_kind, target, True))
                continue
            path = resolve(source, target)
            if path.casefold() not in known:
                raise OoxmlInvalid("broken", "%s: %s is missing" % (entry, path[:80]))
            out.append(Rel(rid, rel_type, rel_kind, known[path.casefold()], False))
        relations[source] = out

    part_types = {}
    for entry in part_names:
        ctype = type_of(entry, types)
        part_kind = _part_kind(entry, ctype, fmt)
        part_types[entry] = ctype
        if part_kind == "xml":
            _check_xml(xml(data[entry], entry), entry, ctype, fmt)
        elif part_kind.startswith("picture:"):
            if not picture_ok(part_kind.split(":", 1)[1], data[entry]):
                raise OoxmlInvalid("picture_type", entry)
    return OoxmlPackage(fmt, template, main, order, data, part_types, relations, notices,
                        dropped)


def stored_copy(raw, kind=None, name=None, limits=LIMITS):
    """The copy of a checked package to keep (a library template, a sample):
    (bytes, OoxmlPackage of them, notices). With nothing to drop the bytes are
    `raw` itself; else what rebuild() writes, the notices telling what went."""
    pkg = check(raw, kind, name=name, limits=limits)
    if not pkg.notices:
        return raw, pkg, []
    out = pkg.rebuild(limits=limits)
    return out, check(out, pkg.format, limits=limits), list(pkg.notices)
