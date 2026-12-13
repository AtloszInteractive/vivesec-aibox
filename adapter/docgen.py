"""Generated-document rendering for /api/v1/ui/save (aibox_more3 sec 1).

The UI hands us the answer as markdown-ish text; the user picks the format the
file should land on the drive in. Everything here is PURE STDLIB (the adapter
image has no pip packages): the PDF is written by hand and DOCX/PPTX are
OOXML packages built with zipfile.

Formats: 'md' (verbatim), 'txt' (markers stripped), 'pdf', 'docx', 'pptx'.

The PDF and the DOCX read the markdown into rich blocks (doc_blocks): three
heading levels, bullet and numbered lists, bold/italic/code runs, quotes, code,
pipe tables and the adapter's "Adatkontroll & Audit Info" footer, which closes
the document in small grey type (a saved chat answer leaves it out). A <br> the
model writes is a line break; a paragraph bold as a whole is a heading. The PDF sets the text in an embedded Unicode
TrueType font (pdffont.py; the standard-14 fonts have no Hungarian o/u with
double acute) and falls back to the standard-14 fonts without the font files.

A saved chat answer (render(..., answer=True)) also loses its opening courtesy
line ("Íme a kért összefoglaló:") under a careful rule (drop_preamble).
"""
import re
import sys
import zipfile
from xml.sax.saxutils import escape, quoteattr

import aggregate
import pdf_frame
import pdffont

FORMATS = ("md", "txt", "pdf", "docx", "pptx")
# Formats rendered elsewhere (investigation_export.py) and only stored here as
# pre-rendered bytes; text cannot be rendered to them.
STORED_FORMATS = ("xlsx",)

_EXT = {"md": ".md", "txt": ".txt", "pdf": ".pdf", "docx": ".docx",
    "pptx": ".pptx", "xlsx": ".xlsx"}

_CONTENT_TYPE = {
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "pdf": "application/pdf",
    "docx": ("application/vnd.openxmlformats-officedocument"
             ".wordprocessingml.document"),
    "pptx": ("application/vnd.openxmlformats-officedocument"
             ".presentationml.presentation"),
    "xlsx": ("application/vnd.openxmlformats-officedocument"
             ".spreadsheetml.sheet"),
}


def normalize_format(value):
    """Accepted format name, or None when unknown/absent (-> 'md')."""
    name = (value or "").strip().lower().lstrip(".")
    if name == "markdown":
        name = "md"
    if name == "text":
        name = "txt"
    return name if name in FORMATS else None


def stored_format(value):
    """A format a generated file may be stored in (rendered here or elsewhere)."""
    name = (value or "").strip().lower().lstrip(".")
    return name if name in STORED_FORMATS else normalize_format(name)


def content_type(fmt):
    return _CONTENT_TYPE.get(fmt, "application/octet-stream")


def with_extension(name, fmt):
    """Force the file name to carry the extension of the chosen format."""
    base = (name or "").strip() or "document"
    for ext in _EXT.values():
        if base.lower().endswith(ext):
            base = base[: -len(ext)]
            break
    return base + _EXT.get(fmt, ".md")


_NAME_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[ T_]\d{2}[-:.]\d{2}(?:[-:.]\d{2})?)?[ _-]+")


def name_title(name):
    """A saved file's name as the title of its document: no extension, no date stamp in
    front ("2026-12-13 04-01 Contract review.pptx" -> "Contract review")."""
    base = (name or "").strip()
    for ext in _EXT.values():
        if base.lower().endswith(ext):
            base = base[: -len(ext)]
            break
    return _NAME_STAMP.sub("", base).replace("_", " ").strip()


# ---------------------------------------------------------------------------
# markdown -> blocks
# ---------------------------------------------------------------------------

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)")
_CODE_RE = re.compile(r"`([^`]+)`")


def strip_markers(text):
    """Inline markdown markers removed; the layout stays line-based."""
    out = _BOLD_RE.sub(r"\1", text or "")
    out = _ITALIC_RE.sub(r"\1", out)
    return _CODE_RE.sub(r"\1", out)


_TABLE_RULE = re.compile(r"^\s*:?-{3,}:?\s*$")
# An HTML line break the model writes into markdown (a signature block, a table cell).
_BR = re.compile(r"<br\s*/?>", re.I)


def table_cells(line):
    """'| a | b |' -> ['a', 'b'] (markers stripped; a <br> is a line break in the cell)."""
    return [_BR.sub("\n", strip_markers(c.strip())).strip()
            for c in line.strip()[1:-1].split("|")]


def break_lines(text):
    """The <br> of every line that is not a pipe-table row as a new line; a row keeps
    its <br>, the cell breaks there (table_cells)."""
    out = []
    for line in (text or "").split("\n"):
        stripped = line.strip()
        out.append(line if stripped.startswith("|") and stripped.endswith("|")
                   else _BR.sub("\n", line))
    return "\n".join(out)


def _rule_align(cell):
    cell = cell.strip()
    if cell.startswith(":") and cell.endswith(":"):
        return "center"
    return "right" if cell.endswith(":") else None


def _table_block(lines):
    """Consecutive pipe lines -> ('table', {header, rows, align}); a line of
    dashes after the first row makes it the header row."""
    rows = [table_cells(line) for line in lines]
    header, align = None, None
    if len(rows) > 1 and any(rows[1]) and all(_TABLE_RULE.match(c) for c in rows[1] if c):
        header, align = rows[0], [_rule_align(c) for c in rows[1]]
        rows = rows[2:]
    return ("table", {"header": header, "rows": rows, "align": align})


def parse_blocks(text, tables=False):
    """(kind, text) blocks for the PDF writer; kind in 'h1'|'h2'|'mono'|''.
    With `tables`, consecutive pipe lines become one ('table', {...}) block."""
    blocks = []
    fenced = False
    pending = []
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        is_row = not fenced and line.startswith("|") and line.endswith("|") and len(line) > 1
        if pending and not (tables and is_row):
            blocks.append(_table_block(pending))
            pending = []
        if line.startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            blocks.append(("mono", raw.rstrip()))
            continue
        if line.startswith("### "):
            blocks.append(("h2", strip_markers(line[4:])))
        elif line.startswith("## "):
            blocks.append(("h2", strip_markers(line[3:])))
        elif line.startswith("# "):
            blocks.append(("h1", strip_markers(line[2:])))
        elif tables and is_row:
            pending.append(line)
        elif line.startswith("|") and line.endswith("|"):
            blocks.append(("mono", strip_markers(line)))
        else:
            blocks.append(("", strip_markers(line)))
    if pending:
        blocks.append(_table_block(pending))
    return blocks


# ---------------------------------------------------------------------------
# answer documents: markdown -> rich blocks for the PDF and the DOCX
# ---------------------------------------------------------------------------

LANGS = ("en", "hu", "da", "de")
# The page footer's words, as task_report.py has them.
PAGE_WORDS = {"en": "Page {page} of {pages}", "hu": "Oldal {page} / {pages}",
              "da": "Side {page} af {pages}", "de": "Seite {page} von {pages}"}
_LANG_TAGS = {"en": "en-GB", "hu": "hu-HU", "da": "da-DK", "de": "de-DE"}


def normalize_lang(value):
    """'HU' / 'hu-HU' -> 'hu'; unknown -> 'en'."""
    name = str(value or "").strip().lower()[:2]
    return name if name in LANGS else "en"


_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~])")
_HIDDEN = re.compile("[\ue000-\ue07f]")
_INLINE = re.compile(
    r"`([^`]+)`"
    r"|\*\*(?=\S)(.+?)(?<=\S)\*\*"
    r"|(?<![\w_])__(?=[^\s_])(.+?)(?<=[^\s_])__(?![\w_])"
    r"|(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])"
    r"|(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])"
    r"|\[([^\]\n]+)\]\(([^)\s]+)\)")


def _with(style, mark):
    if style == "code":
        return style
    return "".join(sorted(set(style) | {mark}))


def _inline(text, style, out):
    pos = 0
    for match in _INLINE.finditer(text):
        if match.start() > pos:
            out.append((text[pos:match.start()], style))
        code, bold, bold2, italic, italic2, label, url = match.groups()
        if code is not None:
            out.append((code, "code"))
        elif bold is not None or bold2 is not None:
            _inline(bold if bold is not None else bold2, _with(style, "b"), out)
        elif italic is not None or italic2 is not None:
            _inline(italic if italic is not None else italic2, _with(style, "i"), out)
        else:
            _inline(label, style, out)
            if url != label:
                out.append((" (%s)" % url, style))
        pos = match.end()
    if pos < len(text):
        out.append((text[pos:], style))


def inline_runs(text):
    """Inline markdown -> [(text, style)]; style is '', 'b', 'i', 'bi' or
    'code'. Links keep their address; backslash escapes are honoured."""
    pieces = []
    _inline(_ESCAPED.sub(lambda m: chr(0xE000 + ord(m.group(1))), text or ""), "", pieces)
    runs = []
    for piece, style in pieces:
        piece = _HIDDEN.sub(lambda m: chr(ord(m.group(0)) - 0xE000), piece)
        if not piece:
            continue
        if runs and runs[-1][1] == style:
            runs[-1] = (runs[-1][0] + piece, style)
        else:
            runs.append((piece, style))
    return runs


def _merge_runs(runs):
    out = []
    for text, style in runs:
        if out and out[-1][1] == style:
            out[-1] = (out[-1][0] + text, style)
        elif text:
            out.append((text, style))
    return out


_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING_LINE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
# "___" is a rule in markdown, but a line of underscores in an answer is a signature line.
_RULE_LINE = re.compile(r"^\s{0,3}([-*])(?:[ \t]*\1){2,}[ \t]*$")
_BULLET_LINE = re.compile(r"^([ \t]*)[-*+\u2022]\s+(.*)$")
_ORDERED_LINE = re.compile(r"^([ \t]*)(\d{1,3})([.)])\s+(.*)$")
_QUOTE_LINE = re.compile(r"^\s{0,3}>\s?(.*)$")
_AUDIT_TITLE = re.compile(r"^\W*adatkontroll\b", re.I)

# The answer's source markers ("[#2]", "[#1][#3]", "[#1, #2]", "[#1]-[#3]") point at
# the source cards of the chat screen; a saved document has no such cards (X12).
_CITE_MARK = r"\[#\d+(?:[ \t]*[,;\-\u2013][ \t]*#?\d+)*\]"
_CITE_RUN = re.compile(r"([ \t]*)%s(?:[ \t]*[-\u2013]?[ \t]*%s)*[ \t]*" % (_CITE_MARK, _CITE_MARK))
_INLINE_CODE = re.compile(r"`[^`]+`")
_CLOSING = ".,;:!?)]}\u00bb\u201d\u2019\u2026"
_CLOSING_EMPHASIS = re.compile(r"[*_]+(?=$|[\s|.,;:!?)])")


def _drop_line_citations(line):
    code = [m.span() for m in _INLINE_CODE.finditer(line)]

    def cut(m):
        start, end = m.span()
        if any(a < end and start < b for a, b in code):
            return m.group(0)
        before, after = line[:start], line[end:]
        if not before.strip():
            return m.group(1)  # at the line start: the indentation stays
        spaced = m.group(0)[:1] in " \t" or m.group(0)[-1:] in " \t"
        closing = not after or after[0] in _CLOSING or _CLOSING_EMPHASIS.match(after)
        return " " if spaced and not closing else ""

    return _CITE_RUN.sub(cut, line)


def drop_citations(text):
    """The "[#n]" source markers left out, with the spaces around them, so the
    text reads as if they were never written ("a [#1]." -> "a.", "a [#1] b" ->
    "a b"). Code (fenced or inline) keeps them as written."""
    out, fenced = [], False
    for line in (text or "").split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
        out.append(line if fenced or _FENCE.match(line) else _drop_line_citations(line))
    return "\n".join(out)


SOURCES_TITLE = {"en": "Sources", "hu": "Forr\u00e1sok", "da": "Kilder", "de": "Quellen"}
_PAGE = {"en": "p. %d", "hu": "%d. o.", "da": "s. %d", "de": "S. %d"}
_PAGES = {"en": "pp. %s", "hu": "%s. o.", "da": "s. %s", "de": "S. %s"}
_PAGE_SEP = {"hu": "., "}
_MD_SPECIAL = re.compile(r"([\\`*_\[\]()#|~])")
_SOURCES_MAX = 100


def _short(value, limit):
    text = " ".join(str(value).split()) if isinstance(value, str) else ""
    return text[:limit]


def clean_sources(value):
    """A request's sources ([{rank, label, where?, page?}]) checked: a rank is
    1-999 and a label is required, one rank once; anything else is left out.
    Not a list (or nothing valid): None, the document without sources."""
    if not isinstance(value, list):
        return None
    out, seen = [], set()
    for item in value[:_SOURCES_MAX]:
        if not isinstance(item, dict):
            continue
        rank, page = item.get("rank"), item.get("page")
        label = _short(item.get("label"), 300)
        if (not isinstance(rank, int) or isinstance(rank, bool) or not 1 <= rank <= 999
                or rank in seen or not label):
            continue
        seen.add(rank)
        src = {"rank": rank, "label": label}
        where = _short(item.get("where"), 500)
        if where:
            src["where"] = where
        if isinstance(page, int) and not isinstance(page, bool) and 0 < page <= 100000:
            src["page"] = page
        out.append(src)
    return out or None


def sources_section(sources, lang="en", plain=False, escape=True):
    """The document's list of sources in the source cards' order, one
    "- label (where, p. N)" item per file, under a "Sources" heading in the
    document's language. The text keeps no source markers (X12), so neither
    does the list. A file the answer cites in several passages (one card each)
    is listed once, with its pages together ("pp. 1, 3"; test 10, Z6).
    `plain` (txt) leaves the markdown out; `escape` False (the PPTX, whose
    slides do not undo markdown escapes) keeps the names as is."""
    lang = normalize_lang(lang)
    esc = (lambda s: _MD_SPECIAL.sub(r"\\\1", s)) if escape and not plain else (lambda s: s)
    files = {}
    for src in sorted(sources, key=lambda s: s["rank"]):
        pages = files.setdefault((src["label"], src.get("where") or ""), [])
        if src.get("page") and src["page"] not in pages:
            pages.append(src["page"])
    lines = []
    for (label, where), pages in files.items():
        pages = sorted(pages)
        if len(pages) > 1:
            page = _PAGES[lang] % _PAGE_SEP.get(lang, ", ").join(str(p) for p in pages)
        else:
            page = _PAGE[lang] % pages[0] if pages else ""
        place = [p for p in (where, page) if p]
        line = "- " + esc(label)
        if place:
            line += " (%s)" % esc(", ".join(place))
        lines.append(line)
    if not lines:
        return ""
    head = SOURCES_TITLE[lang] if plain else "## " + SOURCES_TITLE[lang]
    return head + "\n\n" + "\n".join(lines) + "\n"


def split_audit(text):
    """(body, audit or None): the adapter's "Adatkontroll & Audit Info" footer
    (after the answer's last rule line) as {'title', 'lines'}."""
    lines = (text or "").split("\n")
    for index in range(len(lines) - 1, -1, -1):
        if not _RULE_LINE.match(lines[index]):
            continue
        rest = [line for line in lines[index + 1:] if line.strip()]
        if not rest or not _AUDIT_TITLE.match(strip_markers(rest[0]).strip()):
            break
        title = strip_markers(rest[0]).strip().rstrip(":").strip()
        items = [strip_markers(re.sub(r"^\s*[-*+\u2022]\s+", "", line)).strip() for line in rest[1:]]
        return "\n".join(lines[:index]).rstrip(), {"title": title, "lines": items}
    return text, None


# The title line of the footer, in any wording the box or the UI ever gave it
# ("**Adatkontroll & Audit Info:**", "Adatkontroll & audit infó").
_AUDIT_BLOCK_TITLE = re.compile(r"^\W*adatkontroll\b.*\baudit\b", re.I)


def has_audit(text):
    """Does the text carry the box's audit footer (an earlier saved answer)?"""
    return any(_AUDIT_BLOCK_TITLE.match(strip_markers(line).strip())
               for line in (text or "").split("\n"))


def drop_audit(text):
    """The text without any "Adatkontroll & Audit Info" block: the title line, the
    rule line above it and its list lines. The box adds its own footer after the
    answer; a block the model wrote into the answer (Q10: copied from an earlier
    saved answer) is never a part of it."""
    lines = (text or "").split("\n")
    if not any(_AUDIT_BLOCK_TITLE.match(strip_markers(line).strip()) for line in lines):
        return text
    out, index = [], 0
    while index < len(lines):
        if not _AUDIT_BLOCK_TITLE.match(strip_markers(lines[index]).strip()):
            out.append(lines[index])
            index += 1
            continue
        while out and not out[-1].strip():
            out.pop()
        if out and _RULE_LINE.match(out[-1]):
            out.pop()
        index += 1
        while index < len(lines):
            if _BULLET_LINE.match(lines[index]):
                index += 1
            elif not lines[index].strip() and index + 1 < len(lines) \
                    and _BULLET_LINE.match(lines[index + 1]):
                index += 1
            else:
                break
    return "\n".join(out).rstrip()


def doc_blocks(text):
    """Markdown -> [{'kind': ...}] for the answer PDF and DOCX. Kinds:
    heading (level 1-3, runs), para (runs), item (level 0-2, ordered, number,
    label, runs), quote (runs), code (lines), table (header, rows, align),
    rule, blank, and a closing audit (title, lines)."""
    body, audit = split_audit((text or "").replace("\r\n", "\n").replace("\r", "\n"))
    body = break_lines(body)
    blocks = []
    code = None
    table = []

    def add(block):
        if block["kind"] == "blank" and (not blocks or blocks[-1]["kind"] == "blank"):
            return
        blocks.append(block)

    for raw in body.split("\n"):
        line = raw.rstrip().expandtabs(4)
        if code is not None:
            if _FENCE.match(line):
                blocks.append({"kind": "code", "lines": code})
                code = None
            else:
                code.append(line)
            continue
        stripped = line.strip()
        is_row = stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1
        if table and not is_row:
            kind, value = _table_block(table)
            add(dict(value, kind=kind))
            table = []
        if _FENCE.match(line):
            code = []
            continue
        if is_row:
            table.append(stripped)
            continue
        if not stripped:
            add({"kind": "blank"})
            continue
        heading = _HEADING_LINE.match(line)
        bullet = _BULLET_LINE.match(line)
        ordered = _ORDERED_LINE.match(line)
        quote = _QUOTE_LINE.match(line)
        if heading:
            if heading.group(2).strip():
                add({"kind": "heading", "level": min(len(heading.group(1)), 3),
                     "runs": inline_runs(heading.group(2).strip())})
        elif _RULE_LINE.match(line):
            add({"kind": "rule"})
        elif bullet:
            add({"kind": "item", "level": min(len(bullet.group(1)) // 2, 2), "ordered": False,
                 "number": None, "label": "", "runs": inline_runs(bullet.group(2).strip())})
        elif ordered:
            add({"kind": "item", "level": min(len(ordered.group(1)) // 2, 2), "ordered": True,
                 "number": int(ordered.group(2)), "label": ordered.group(2) + ordered.group(3),
                 "runs": inline_runs(ordered.group(4).strip())})
        elif quote:
            add({"kind": "quote", "runs": inline_runs(quote.group(1).strip())})
        elif line.startswith("  ") and blocks and blocks[-1]["kind"] == "item":
            blocks[-1]["runs"] = _merge_runs(blocks[-1]["runs"] + [(" ", "")] +
                                             inline_runs(stripped))
        else:
            add({"kind": "para", "runs": inline_runs(stripped)})
    if code is not None:
        blocks.append({"kind": "code", "lines": code})
    if table:
        kind, value = _table_block(table)
        add(dict(value, kind=kind))
    while blocks and blocks[0]["kind"] == "blank":
        blocks.pop(0)
    while blocks and blocks[-1]["kind"] == "blank":
        blocks.pop()
    _bold_headings(blocks)
    if audit:
        blocks.append({"kind": "audit", "title": audit["title"], "lines": audit["lines"]})
    return blocks


MAX_BOLD_HEADING = 120


def _bold_headings(blocks):
    """A paragraph of one line that is bold as a whole ("**1. A szerződés tárgya**") is
    the model's way of writing a heading: it becomes one, so the DOCX has heading styles
    (navigation, table of contents). Level 1 when it opens the document, else 2."""
    seen = False
    for index, block in enumerate(blocks):
        if block["kind"] == "para":
            runs = [(text, style) for text, style in block["runs"] if text.strip()]
            text = "".join(text for text, _ in block["runs"]).strip()
            if runs and all("b" in style for _, style in runs) and \
                    len(text) <= MAX_BOLD_HEADING:
                blocks[index] = {"kind": "heading", "level": 2 if seen else 1,
                                 "runs": [(text, "")]}
        if block["kind"] != "blank":
            seen = True


_COURTESY = (r"(?:term\u00e9szetesen|rendben|persze|sz\u00edvesen|\u00f6r\u00f6mmel|sure|certainly|"
             r"of\s+course|absolutely|gerne|nat\u00fcrlich|selbstverst\u00e4ndlich|klar|sicher|"
             r"selvf\u00f8lgelig|naturligvis|helt\s+sikkert)")
_PREAMBLE = re.compile(
    r"^(?:%s\s*[,!.]\s*)?(?P<lead>\u00edme|itt\s+(?:van|vannak|olvashat\u00f3k?|tal\u00e1lhat\u00f3k?|"
    r"tal\u00e1lod|tal\u00e1lja|l\u00e1thatod|l\u00e1that\u00f3k?|k\u00f6vetkezik|k\u00f6vetkeznek)|"
    r"az\s+al\u00e1bbiakban|al\u00e1bb|here\s+is|here['\u2019]s|here\s+are|below\s+(?:is|are)|"
    r"the\s+following\s+(?:is|are)|hier\s+(?:ist|sind|finden\s+sie|die|der|das|eine?)|"
    r"nachfolgend|im\s+folgenden|her\s+er|nedenfor|herunder)\b" % _COURTESY, re.I)


def drop_preamble(text):
    """The answer without its opening courtesy line ("Íme a kért összefoglaló:",
    "Here is the summary:"). Careful on purpose: only a first line of one
    sentence that ends with a colon, opens with such a phrase and is followed
    by more text goes; anything else stays as it is."""
    lines = (text or "").split("\n")
    first = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first is None:
        return text
    line = lines[first].strip()
    if (_HEADING_LINE.match(line) or _BULLET_LINE.match(line) or _ORDERED_LINE.match(line)
            or _QUOTE_LINE.match(line) or line.startswith("|") or _FENCE.match(line)):
        return text
    plain = strip_markers(line).replace("**", "").strip()
    if not plain.endswith(":") or len(plain) > 200:
        return text
    match = _PREAMBLE.match(plain)
    if not match or re.search(r"[.!?]\s+\S", plain[match.start("lead"):]):
        return text
    if not any(rest.strip() for rest in lines[first + 1:]):
        return text
    return "\n".join(lines[first + 1:]).lstrip("\n")


# ---------------------------------------------------------------------------
# docx (minimal OOXML document)
# ---------------------------------------------------------------------------

_DOCX_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

_DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

_DOCX_DOCUMENT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

def _docx_core(title):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:title>%s</dc:title><dc:creator>ViVeSec AI</dc:creator>'
        '</cp:coreProperties>' % escape(title or "Document"))


_DEFAULT_STYLES = {"h1": "Heading1", "h2": "Heading2", "bullet": None}


def docx_paragraph(kind, text, styles=None):
    styles = styles or _DEFAULT_STYLES
    style = styles.get(kind) if kind in ("h1", "h2") else None
    clean = text or ""
    if kind == "" and clean.startswith(("- ", "* ")):
        if styles.get("bullet"):
            style, clean = styles["bullet"], clean[2:].strip()
        else:
            clean = "\u2022 " + clean[2:].strip()
    ppr = '<w:pPr><w:pStyle w:val=%s/></w:pPr>' % quoteattr(style) if style else ""
    run_props = '<w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/></w:rPr>' if kind == "mono" else ""
    if not clean:
        return "<w:p>%s</w:p>" % ppr
    return ('<w:p>%s<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
            % (ppr, run_props, escape(clean)))


_NUMERIC_CELL = re.compile(r"^[-+\u2212(]?[\d\s\u00a0\u202f.,]*\d[\d\s\u00a0\u202f.,]*\)?\s*%?$")
_BORDER = '<w:%s w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
_TEXT_WIDTH = 9638  # A4 portrait minus 2 x 2 cm, in twips; the table is 100% wide anyway


def numeric_column(values):
    """True when every non-empty cell looks like a number (right-aligned)."""
    cells = [v.strip() for v in values if v and v.strip()]
    return bool(cells) and all(_NUMERIC_CELL.match(v) for v in cells)


def _docx_cell(text, align, bold, size, shade):
    ppr = '<w:pPr><w:spacing w:before="0" w:after="0"/>%s</w:pPr>' % (
        '<w:jc w:val="%s"/>' % align if align else "")
    rpr = "%s%s" % ("<w:b/>" if bold else "",
                    '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (size, size) if size else "")
    run = ('<w:r>%s%s</w:r>' % (
        "<w:rPr>%s</w:rPr>" % rpr if rpr else "",
        "<w:br/>".join('<w:t xml:space="preserve">%s</w:t>' % escape(part)
                       for part in text.split("\n")))) if text else ""
    tcpr = '<w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="E7E6E6"/></w:tcPr>' if shade else ""
    return "<w:tc>%s<w:p>%s%s</w:p></w:tc>" % (tcpr, ppr, run)


def docx_table(header, rows, align=None, size=None, style=None):
    """A Word table (w:tbl XML) of display strings: bordered, 100% wide, the
    header row bold, shaded and repeated on every page, rows never split.
    `align` gives 'right'/'center'/None per column (default: numbers right);
    `size` the font size in half-points (None: the document's). `style` (the id
    of the organisation frame's table style, AH1) gives the borders, the header
    row's shade and the banding instead of the built-in grey grid."""
    header = [str(c if c is not None else "") for c in header] if header else None
    rows = [[str(c if c is not None else "") for c in row] for row in rows]
    ncols = max([len(header or [])] + [len(r) for r in rows]) or 1
    if header is not None:
        header += [""] * (ncols - len(header))
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    if not align:
        align = ["right" if numeric_column([r[c] for r in rows]) else None
                 for c in range(ncols)]
    align = list(align) + [None] * (ncols - len(align))
    width = _TEXT_WIDTH // ncols
    if style:
        parts = ['<w:tbl><w:tblPr><w:tblStyle w:val=%s/><w:tblW w:w="5000" w:type="pct"/>'
                 '<w:tblLayout w:type="autofit"/><w:tblLook w:val="0420" w:firstRow="1" '
                 'w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="0" '
                 'w:noVBand="1"/></w:tblPr><w:tblGrid>%s</w:tblGrid>'
                 % (quoteattr(style), '<w:gridCol w:w="%d"/>' % width * ncols)]
    else:
        parts = ['<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>%s'
                 '</w:tblBorders><w:tblLayout w:type="autofit"/><w:tblCellMar><w:left w:w="57" '
                 'w:type="dxa"/><w:right w:w="57" w:type="dxa"/></w:tblCellMar>'
                 '<w:tblLook w:val="0020" w:firstRow="1" w:lastRow="0" w:firstColumn="0" '
                 'w:lastColumn="0" w:noHBand="1" w:noVBand="1"/></w:tblPr><w:tblGrid>%s'
                 '</w:tblGrid>'
                 % ("".join(_BORDER % side for side in
                            ("top", "left", "bottom", "right", "insideH", "insideV")),
                    '<w:gridCol w:w="%d"/>' % width * ncols)]
    if header is not None:
        parts.append('<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>%s</w:tr>' % "".join(
            _docx_cell(text, align[c], True, size, not style) for c, text in enumerate(header)))
    for row in rows:
        parts.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>%s</w:tr>' % "".join(
            _docx_cell(text, align[c], False, size, False) for c, text in enumerate(row)))
    parts.append("</w:tbl>")
    return "".join(parts)


def table_font_size(ncols):
    """Half-points: smaller type for wider tables."""
    return None if ncols <= 6 else 18 if ncols <= 9 else 16


def _xml_text(value):
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value or ""))


def _docx_rpr(style, color=None, size=None):
    parts = []
    if style == "code":
        parts.append('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>')
    else:
        if "b" in style:
            parts.append("<w:b/>")
        if "i" in style:
            parts.append("<w:i/>")
    if color:
        parts.append('<w:color w:val="%s"/>' % color)
    if size:
        parts.append('<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (size, size))
    return "<w:rPr>%s</w:rPr>" % "".join(parts) if parts else ""


def _docx_runs(runs, color=None, size=None):
    return "".join('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (
        _docx_rpr(style, color, size), _xml_text(text)) for text, style in runs if text)


def _docx_ppr(style=None, keep=False, num=None, border=None, shade=None, spacing=None,
              indent=None):
    """A w:pPr in the schema's element order."""
    parts = []
    if style:
        parts.append("<w:pStyle w:val=%s/>" % quoteattr(style))
    if keep:
        parts.append("<w:keepNext/>")
    if num:
        parts.append('<w:numPr><w:ilvl w:val="%d"/><w:numId w:val="%d"/></w:numPr>' % num)
    if border:
        parts.append('<w:pBdr><w:%s w:val="single" w:sz="6" w:space="%d" w:color="BFBFBF"/>'
                     '</w:pBdr>' % border)
    if shade:
        parts.append('<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % shade)
    if spacing:
        parts.append("<w:spacing%s%s/>" % (
            ' w:before="%d"' % spacing[0] if spacing[0] is not None else "",
            ' w:after="%d"' % spacing[1] if spacing[1] is not None else ""))
    if indent:
        parts.append('<w:ind w:left="%d" w:hanging="%d"/>' % indent)
    return "<w:pPr>%s</w:pPr>" % "".join(parts) if parts else ""


class _Numbering:
    """The answer document's list numbering: one bullet list (numId 1) and one
    numbered list instance per run of consecutive numbers, starting at the
    number the answer gave."""

    def __init__(self):
        self.lists = []
        self.state = {}

    def ordered(self, level, number):
        last = self.state.get(level)
        for deeper in [key for key in self.state if key > level]:
            del self.state[deeper]
        if last and number == last[1] + 1:
            self.state[level] = (last[0], number)
            return last[0]
        num_id = 2 + len(self.lists)
        self.lists.append((num_id, level, number))
        self.state[level] = (num_id, number)
        return num_id

    def xml(self):
        bullets = "".join(
            '<w:lvl w:ilvl="%d"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText '
            'w:val="%s"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="%d" w:hanging="360"/>'
            '</w:pPr></w:lvl>' % (level, char, 360 * (level + 1))
            for level, char in enumerate(("\u2022", "\u2013", "\u25aa")))
        numbers = "".join(
            '<w:lvl w:ilvl="%d"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText '
            'w:val="%%%d."/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="%d" w:hanging="360"/>'
            '</w:pPr></w:lvl>' % (level, level + 1, 360 * (level + 1)) for level in range(3))
        nums = "".join(
            '<w:num w:numId="%d"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="%d">'
            '<w:startOverride w:val="%d"/></w:lvlOverride></w:num>' % entry
            for entry in self.lists)
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:numbering xmlns:w="%s"><w:abstractNum w:abstractNumId="0"><w:multiLevelType '
                'w:val="hybridMultilevel"/>%s</w:abstractNum><w:abstractNum w:abstractNumId="1">'
                '<w:multiLevelType w:val="hybridMultilevel"/>%s</w:abstractNum><w:num w:numId="1">'
                '<w:abstractNumId w:val="0"/></w:num>%s</w:numbering>'
                % (_W_NS, bullets, numbers, nums))


_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_ANSWER_STYLES = {"h1": "Heading1", "h2": "Heading2", "h3": "Heading3", "bullet": "ListBullet",
                  "number": "ListNumber", "quote": "Quote"}
_GREY = "7F7F7F"


def _docx_item(block, styles, numbering):
    level = block["level"]
    if numbering is not None:
        if block["ordered"]:
            num = (level, numbering.ordered(level, block["number"]))
            return "<w:p>%s%s</w:p>" % (_docx_ppr(styles["number"], num=num),
                                        _docx_runs(block["runs"]))
        num = (level, 1) if level else None
        return "<w:p>%s%s</w:p>" % (_docx_ppr(styles["bullet"], num=num),
                                    _docx_runs(block["runs"]))
    if not block["ordered"] and styles.get("bullet"):
        return "<w:p>%s%s</w:p>" % (_docx_ppr(styles["bullet"]), _docx_runs(block["runs"]))
    label = block["label"] if block["ordered"] else ("\u2022", "\u2013", "\u2013")[level]
    runs = _merge_runs([(label + " ", "")] + block["runs"])
    return "<w:p>%s%s</w:p>" % (_docx_ppr(indent=(360 * (level + 1), 360)), _docx_runs(runs))


def _docx_body(blocks, styles, numbering=None):
    """The answer blocks as body XML. `numbering` is the document's own list
    numbering (the built-in look) or None in an organisation's frame, whose
    bullet style is used when it has one."""
    out = []
    for index, block in enumerate(blocks):
        kind = block["kind"]
        after = blocks[index + 1]["kind"] if index + 1 < len(blocks) else None
        if kind == "heading":
            style = styles.get("h%d" % block["level"]) or styles.get("h2")
            out.append("<w:p>%s%s</w:p>" % (_docx_ppr(style, keep=True),
                                            _docx_runs(block["runs"])))
        elif kind == "para":
            tight = (None, 0) if after == "para" else None
            out.append("<w:p>%s%s</w:p>" % (_docx_ppr(spacing=tight), _docx_runs(block["runs"])))
        elif kind == "item":
            out.append(_docx_item(block, styles, numbering))
        elif kind == "quote":
            if numbering is not None:
                out.append("<w:p>%s%s</w:p>" % (_docx_ppr(styles["quote"]),
                                                _docx_runs(block["runs"])))
            else:
                runs = [(text, _with(style, "i")) for text, style in block["runs"]]
                out.append("<w:p>%s%s</w:p>" % (_docx_ppr(indent=(567, 0)),
                                                _docx_runs(runs, color="595959")))
        elif kind == "code":
            for line in block["lines"] or [""]:
                out.append("<w:p>%s%s</w:p>" % (
                    _docx_ppr(shade="F2F2F2", spacing=(0, 0)),
                    _docx_runs([(line, "code")], size=18)))
            out.append('<w:p>%s</w:p>' % _docx_ppr(spacing=(0, 60)))
        elif kind == "table":
            ncols = max([len(block["header"] or [])] + [len(row) for row in block["rows"]])
            align = block["align"] if block["align"] and any(block["align"]) else None
            # An empty paragraph after it: two tables in a row would merge into one.
            out.append(docx_table(block["header"], block["rows"], align,
                                  table_font_size(ncols), styles.get("table")) + "<w:p/>")
        elif kind == "rule":
            out.append("<w:p>%s</w:p>" % _docx_ppr(border=("bottom", 1)))
        elif kind == "audit":
            out.append("<w:p>%s</w:p>" % _docx_ppr(keep=True, border=("bottom", 1),
                                                     spacing=(120, 60)))
            lines = block["lines"]
            out.append("<w:p>%s%s</w:p>" % (_docx_ppr(keep=bool(lines), spacing=(0, 0)),
                                            _docx_runs([(block["title"], "b")], _GREY, 16)))
            for number, line in enumerate(lines):
                out.append("<w:p>%s%s</w:p>" % (
                    _docx_ppr(keep=number + 1 < len(lines), spacing=(0, 0)),
                    _docx_runs([(line, "")], _GREY, 16)))
    return "".join(out)


def render_docx(text, title="", frame=None, lang="en", logo=None, slogan=""):
    """Markdown-ish text -> a portable .docx package (bytes). `frame` (a
    templates.DocxFrame) gives the organisation's styles, page setup, headers
    and footers; without one the built-in look applies: Calibri, three heading
    levels, real bullet and numbered lists, the text marked in `lang` for the
    spelling check, and the organisation's `logo` (company_logo.Logo) in the
    page header. Markdown pipe tables become Word tables; the answer's audit
    footer closes the document in small grey type."""
    blocks = doc_blocks(text)
    if title and not any(b["kind"] == "heading" and b["level"] == 1 for b in blocks):
        blocks.insert(0, {"kind": "heading", "level": 1, "runs": [(title, "")]})
    if frame is not None:
        return frame.package(_docx_body(blocks, frame.styles), _docx_core(title))
    numbering = _Numbering()
    body = _docx_body(blocks, _ANSWER_STYLES, numbering)
    return docx_package(body, title, numbering=numbering, lang=lang, logo=logo, slogan=slogan)


_ANSWER_DOCX_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" \
w:eastAsia="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang \
w:val="%(lang)s" w:eastAsia="en-US" w:bidi="ar-SA"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>\
<w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>\
</w:style>
<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name \
w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>
<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>\
<w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar>\
<w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>\
<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn \
w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/>\
<w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/>\
<w:color w:val="1F3864"/><w:sz w:val="32"/><w:szCs w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn \
w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/>\
<w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/>\
<w:color w:val="2F5496"/><w:sz w:val="26"/><w:szCs w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn \
w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/>\
<w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/>\
<w:color w:val="2F5496"/><w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn \
w:val="Normal"/><w:qFormat/><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>\
<w:spacing w:after="60"/><w:contextualSpacing/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="ListNumber"><w:name w:val="List Number"/><w:basedOn \
w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="60"/><w:contextualSpacing/></w:pPr>\
</w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/>\
<w:qFormat/><w:pPr><w:pBdr><w:left w:val="single" w:sz="12" w:space="8" w:color="BFBFBF"/>\
</w:pBdr><w:ind w:left="284"/></w:pPr><w:rPr><w:i/><w:color w:val="595959"/></w:rPr></w:style>
</w:styles>"""


def docx_package(body, title="", frame=None, numbering=None, lang="en", logo=None, slogan=""):
    """A .docx of body XML (w:p and w:tbl elements), in `frame` when given;
    `numbering` (a _Numbering) adds the list numbering part, `logo` (a
    company_logo.Logo) and the `slogan` (the built-in look only) a page header
    with them."""
    import io

    if frame is not None:
        return frame.package(body, _docx_core(title))
    header_ref, margins = "", ""
    if logo is not None or slogan:
        header_ref = '<w:headerReference w:type="default" r:id="rId3"/>'
        margins = ' w:header="567" w:footer="567" w:gutter="0"'
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<w:body>%s<w:sectPr>%s<w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"%s/>'
        '</w:sectPr></w:body></w:document>' % (body, header_ref, margins))
    types, rels = _DOCX_CONTENT_TYPES, _DOCX_DOCUMENT_RELS
    if numbering is not None:
        types = types.replace("</Types>", _NUMBERING_TYPE + "</Types>")
        rels = rels.replace("</Relationships>", _NUMBERING_REL + "</Relationships>")
    if logo is not None or slogan:
        types = types.replace("</Types>", _HEADER_TYPE + "</Types>")
        rels = rels.replace("</Relationships>", _HEADER_REL + "</Relationships>")
    if logo is not None:
        media = "media/logo.%s" % logo.extension
        types = types.replace("</Types>", (
            '<Override PartName="/word/%s" ContentType="%s"/>\n' % (media, logo.content_type))
            + "</Types>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", _DOCX_RELS)
        z.writestr("docProps/core.xml", _docx_core(title))
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/styles.xml", _ANSWER_DOCX_STYLES % {
            "lang": _LANG_TAGS[normalize_lang(lang)]})
        if numbering is not None:
            z.writestr("word/numbering.xml", numbering.xml())
        if logo is not None or slogan:
            import company_logo
            left = _docx_runs([(slogan, "")], _GREY, 16) if slogan else ""
            right = company_logo.docx_run(logo, "rId1") if logo is not None else ""
            if left and right:
                right = ('<w:r><w:ptab w:relativeTo="margin" w:alignment="right" '
                         'w:leader="none"/></w:r>') + right
            z.writestr("word/header1.xml", (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:hdr xmlns:w="%s"><w:p><w:pPr><w:spacing w:after="0"/>%s'
                '</w:pPr>%s%s</w:p></w:hdr>') % (
                    _W_NS, "" if left else '<w:jc w:val="right"/>', left, right))
            if logo is not None:
                z.writestr("word/_rels/header1.xml.rels", _HEADER_RELS % media)
                z.writestr("word/" + media, logo.data)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


_NUMBERING_TYPE = ('<Override PartName="/word/numbering.xml" ContentType="application/'
                   'vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>\n')
_NUMBERING_REL = ('<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/'
                  'officeDocument/2006/relationships/numbering" Target="numbering.xml"/>\n')
_HEADER_TYPE = ('<Override PartName="/word/header1.xml" ContentType="application/'
                'vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>\n')
_HEADER_REL = ('<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/'
               'officeDocument/2006/relationships/header" Target="header1.xml"/>\n')
_HEADER_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/image" Target="%s"/></Relationships>')


_CHART_RE = re.compile(r"^chart\s*[:\-\u2013]\s*(.+)$", re.I)
# The model likes to announce the data line with an empty label line first.
_CHART_HEADER_RE = re.compile(r"^chart\s*[:\-\u2013]?\s*$", re.I)
_CHART_KIND_RE = re.compile(r"^(bar|column|bar chart|column chart|chart)$", re.I)
_CHART_NUM_RE = re.compile(r"-?\d[\d\s.,]*")


def _chart_value(text):
    """First number in a cell ('EUR 14.7 million' -> 14.7); EU and US decimals."""
    m = _CHART_NUM_RE.search(text or "")
    if not m:
        return None
    raw = re.sub(r"\s", "", m.group(0)).rstrip(".,")
    if re.search(r",\d{1,2}$", raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_chart(line):
    """'Chart: Q1 = 13.2 | Q2 = 14.7 | unit: EUR million' -> plottable points.

    The deck only writes this line when the answer carried comparable figures
    that were already checked against the sources (adapter/llm.py).
    """
    m = _CHART_RE.match(strip_markers(line or "").strip())
    if not m:
        return None
    unit = ""
    points = []
    for cell in [c.strip() for c in m.group(1).split("|")]:
        if not cell or _CHART_KIND_RE.match(cell):
            continue
        u = re.match(r"^unit\s*[:=]\s*(.+)$", cell, re.I)
        if u:
            unit = u.group(1).strip()
            continue
        kv = re.match(r"^(.+?)\s*[=:]\s*(.+)$", cell)
        if not kv:
            continue
        display = kv.group(2).strip()
        # "Q4 2025 = 99." — the generation cap cut the number in half; 99
        # would be a plausible but wrong bar.
        if re.search(r"\d[.,]\s*$", display):
            continue
        value = _chart_value(display)
        if value is None:
            continue
        points.append({"label": kv.group(1).strip(),
                       "display": display, "value": value})
    if len(points) < 2:
        return None
    return {"unit": unit, "points": points[:8]}


SLIDE_COLUMNS = 6       # pptx_master.TABLE_COLUMNS: the columns a slide's table shows
_COLUMNS_CUT = {
    "en": "{shown} of {total} columns are shown.",
    "hu": "A táblázat {total} oszlopából {shown} látható.",
    "da": "{shown} af {total} kolonner vises.",
    "de": "{shown} von {total} Spalten werden angezeigt.",
}


def _slide_table(block, lang):
    """A markdown table (_table_block) as a slide's table {"header", "rows", "align",
    "note"}: at most SLIDE_COLUMNS columns (the first and the last ones stay, the note
    says so), the rows as long as the header; None for a table without a data row."""
    header, rows = block.get("header"), [list(row) for row in block.get("rows") or []
                                         if any(cell.strip() for cell in row)]
    align = list(block.get("align") or [])
    if header is None:
        if len(rows) < 2:
            return None
        header, rows = rows[0], rows[1:]
    if not rows or not any(cell.strip() for cell in header):
        return None
    width = len(header)
    rows = [(row + [""] * width)[:width] for row in rows]
    align = [("r" if value == "right" else None) for value in (align + [None] * width)[:width]]
    keep = list(range(width))
    note = ""
    if width > SLIDE_COLUMNS:
        head = (SLIDE_COLUMNS + 1) // 2
        keep = keep[:head] + keep[width - (SLIDE_COLUMNS - head):]
        note = _COLUMNS_CUT.get(lang, _COLUMNS_CUT["en"]).format(shown=SLIDE_COLUMNS,
                                                                  total=width)
    return {"header": [header[i] for i in keep], "rows": [[row[i] for i in keep] for row in rows],
            "align": [align[i] for i in keep], "note": note}


_SLIDE_HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")
_RULE_LINE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")
_QUOTE_MARK = re.compile(r"^>\s?")
_NUMBERED = re.compile(r"^\d{1,2}[.)]\s+")


def parse_slides(text, lang="en"):
    """Markdown -> [{'title', 'bullets': [...], 'body': [...], 'chart': ..., 'table'?}].

    A '## ' heading starts a slide (the deck writes '## Slide N: Title'); the
    leading '# ' title becomes the cover slide. Text without any heading ends
    up as a single slide so nothing is lost. A pipe table (AH2) is the slide's native
    table ("table", with a "note" in `lang` when columns are left out), its text above
    it; a second table, or text after a table, goes on a slide of the same title.
    """
    title = ""
    slides = []
    current = None
    pending = []

    def follow(slide):
        nxt = {"title": slide["title"], "bullets": [], "body": [], "chart": None}
        slides.append(nxt)
        return nxt

    def flush():
        nonlocal current
        if not pending:
            return
        lines = list(pending)
        del pending[:]
        table = _slide_table(_table_block(lines)[1], lang)
        if current is None:
            current = {"title": title or "Slide 1", "bullets": [], "body": [], "chart": None}
            slides.append(current)
        if table is None:
            current["body"].extend(strip_markers(line) for line in lines)
            return
        if current.get("table") or current.get("chart"):
            current = follow(current)
        note = table.pop("note")
        current["table"] = table
        if note:
            current["note"] = note

    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.startswith("|") and line.endswith("|") and len(line) > 1:
            pending.append(line)
            continue
        flush()
        heading = _SLIDE_HEADING.match(line)
        if heading and heading.group(1) == "#" and current is None:
            title = strip_markers(heading.group(2)).strip()
            continue
        if heading:
            head = strip_markers(heading.group(2)).strip().rstrip("#").strip()
            head = re.sub(r"^Slide\s+\d+\s*[:.\-]\s*", "", head)
            current = {"title": head, "bullets": [], "body": [], "chart": None}
            slides.append(current)
            continue
        if not line or _RULE_LINE.match(line):
            continue
        line = _QUOTE_MARK.sub("", line)
        clean = strip_markers(line)
        if current is None:
            current = {"title": title or "Slide 1", "bullets": [], "body": [],
                       "chart": None}
            slides.append(current)
        bullet = clean.startswith(("- ", "* ")) or bool(_NUMBERED.match(clean))
        if bullet:
            clean = _NUMBERED.sub("", clean) if _NUMBERED.match(clean) else clean[2:].strip()
        if _CHART_HEADER_RE.match(clean):
            continue
        chart = parse_chart(clean)
        if current.get("table"):
            # the text after a table (or a chart beside it) goes on a slide of its own
            current = follow(current)
        if chart and not current["chart"]:
            current["chart"] = chart
        else:
            current["bullets" if bullet else "body"].append(clean)
    flush()
    if not slides:
        slides = [{"title": title or "Slide 1", "bullets": [], "body": [],
                   "chart": None}]
    return title, slides


# ---------------------------------------------------------------------------
# pdf
# ---------------------------------------------------------------------------

_FONT_RESOURCES = (("regular", b"F1"), ("bold", b"F2"), ("mono", b"F3"))
# The page, the body, the headings, lists, quotes and tables: pdf_frame.Look
# (pdf_frame.BUILTIN, or the organisation's Word frame).
_CODE, _CODE_LEAD = 8.5, 11
_SMALL, _SMALL_LEAD = 8, 10.5


def _face_key(style):
    if style == "code":
        return "mono"
    return "bold" if "b" in style else "regular"


def _wrap(runs, faces, size, width, bold=False):
    """Lines of [(text, style, width)], each at most `width` points wide."""
    lines, line, used = [], [], 0.0

    def close():
        while line and line[-1][0] == " ":
            line.pop()
        merged = []
        for text, style, w in line:
            if merged and merged[-1][1] == style:
                merged[-1] = (merged[-1][0] + text, style, merged[-1][2] + w)
            else:
                merged.append((text, style, w))
        lines.append(merged)

    for text, style in runs:
        if bold and style != "code":
            style = _with(style, "b")
        face = faces[_face_key(style)]
        for piece in re.findall(r"\s+|\S+", text):
            if piece.isspace():
                if "\n" in piece:
                    # a line break inside a table cell (<br>)
                    close()
                    line, used = [], 0.0
                    continue
                if line:
                    w = face.width(" ", size)
                    line.append((" ", style, w))
                    used += w
                continue
            w = face.width(piece, size)
            if line and used + w > width:
                close()
                line, used = [], 0.0
            if w > width:
                chunk = ""
                for char in piece:
                    if chunk and face.width(chunk + char, size) > width:
                        line.append((chunk, style, face.width(chunk, size)))
                        close()
                        line, chunk = [], ""
                    chunk += char
                piece, w = chunk, face.width(chunk, size)
            line.append((piece, style, w))
            used += w
    if line or not lines:
        close()
    return lines


def _chars(text, face, size, width):
    """A code line cut into pieces at most `width` wide, spaces kept."""
    parts, chunk = [], ""
    for char in text:
        if chunk and face.width(chunk + char, size) > width:
            parts.append(chunk)
            chunk = ""
        chunk += char
    parts.append(chunk)
    return parts


def _unit(height, ops=(), before=0.0, keep=False, blank=False, header=None):
    return {"h": height, "ops": list(ops), "before": before, "keep": keep, "blank": blank,
            "header": header}


def _text_ops(line, x, baseline, size, gray=0.0, italic=False):
    ops = []
    for text, style, width in line:
        ops.append(("text", x, baseline, _face_key(style), size, text,
                    italic or "i" in style, gray))
        x += width
    return ops


def _text_units(runs, faces, size, lead, x, width, before=0.0, bold=False, gray=0.0,
                italic=False, keep=False, label=None, label_x=None, bar=None, fill=None,
                label_look=None):
    """`gray` is the text colour (a grey level or an (r, g, b)); `bar` (x, colour)
    a quote's line on the left, `fill` (x0, x1, colour) a shade behind each line,
    `label_look` (size, colour, bold) the list label's own look."""
    units = []
    for number, line in enumerate(_wrap(runs, faces, size, width, bold)):
        baseline = lead * 0.76
        ops = []
        if fill:
            ops.append(("rect", fill[0], 0, fill[1] - fill[0], lead, fill[2], None))
        if number == 0 and label:
            l_size, l_color, l_bold = label_look or (size, gray, False)
            ops.append(("text", label_x, baseline, "bold" if l_bold else "regular", l_size,
                        label, False, gray if l_color is None else l_color))
        ops += _text_ops(line, x, baseline, size, gray, italic)
        if bar:
            ops.append(("line", bar[0] + 3, 0, bar[0] + 3, lead, 1.5, bar[1]))
        units.append(_unit(lead, ops, before if number == 0 else 0.0, keep))
    return units


def _table_units(block, faces, look):
    header, rows = block["header"], block["rows"]
    ncols = max([len(header or [])] + [len(row) for row in rows]) or 1
    header = (list(header) + [""] * (ncols - len(header))) if header else None
    rows = [list(row) + [""] * (ncols - len(row)) for row in rows]
    align = list(block["align"] or [])
    if not any(align):
        align = ["right" if numeric_column([row[c] for row in rows]) else None
                 for c in range(ncols)]
    align += [None] * (ncols - len(align))
    size, lead = (9, 12) if ncols <= 4 else (8, 10.5) if ncols <= 7 else (7, 9)
    style = look.table
    pad_x, pad_y = 3.0, 2.5
    text_color, head_color = look.body[2], look.body[2]
    if style:
        if style["size"]:
            size = min(size, style["size"])
            lead = round(size * 1.3, 2)
        pad_x = max(1.5, min(8.0, style["pad"][0]))
        pad_y = max(1.0, min(6.0, style["pad"][1]))
        text_color = style["color"] if style["color"] is not None else text_color
        head_color = style["head_color"] if style["head_color"] is not None else text_color
    width_all, left = look.width, look.left
    regular, bold = faces["regular"], faces["bold"]

    def natural(text, face):
        return face.width(text, size) + 2 * pad_x

    def longest_word(text, face):
        return max([face.width(word, size) for word in text.split()] or [0]) + 2 * pad_x

    cells = ([(header, bold)] if header else []) + [(row, regular) for row in rows]
    nat = [max(natural(row[c], face) for row, face in cells) for c in range(ncols)]
    low = [min(max(longest_word(row[c], face) for row, face in cells), width_all / 3)
           for c in range(ncols)]
    if sum(nat) <= width_all:
        widths = [value * width_all / sum(nat) for value in nat]
    elif sum(low) >= width_all:
        widths = [value * width_all / sum(low) for value in low]
    else:
        flex = [n - m for n, m in zip(nat, low)]
        spare = width_all - sum(low)
        widths = [m + spare * f / (sum(flex) or 1) for m, f in zip(low, flex)]

    def edges(height, first, last):
        """The frame style's rules of one row (its top, inside and outer lines)."""
        borders, ops = style["borders"], []
        top = borders.get("top") if first else borders.get("insideH")
        if top:
            ops.append(("line", left, 0, left + width_all, 0, top[0], top[1]))
        if last and borders.get("bottom"):
            rule = borders["bottom"]
            ops.append(("line", left, height, left + width_all, height, rule[0], rule[1]))
        x = left
        for c in range(ncols):
            side = borders.get("left") if c == 0 else borders.get("insideV")
            if side:
                ops.append(("line", x, 0, x, height, side[0], side[1]))
            x += widths[c]
        if borders.get("right"):
            rule = borders["right"]
            ops.append(("line", x, 0, x, height, rule[0], rule[1]))
        return ops

    def row_unit(values, is_header, before=0.0, keep=False, repeat=None, band=False,
                 first=False, last=False):
        wrapped = [_wrap([(value, "b" if is_header else "")], faces, size,
                         widths[c] - 2 * pad_x) for c, value in enumerate(values)]
        height = max(len(lines) for lines in wrapped) * lead + 2 * pad_y
        ops = []
        if style:
            fill = style["head_fill"] if is_header else (style["band"] if band else None)
            if fill is not None:
                ops.append(("rect", left, 0, width_all, height, fill, None))
        x = left
        color = head_color if is_header else text_color
        for c, lines in enumerate(wrapped):
            if not style:
                ops.append(("rect", x, 0, widths[c], height, 0.9 if is_header else None, 0.6))
            for number, line in enumerate(lines):
                used = sum(part[2] for part in line)
                if align[c] == "right":
                    start = x + widths[c] - pad_x - used
                elif align[c] == "center":
                    start = x + (widths[c] - used) / 2
                else:
                    start = x + pad_x
                ops += _text_ops(line, start, pad_y + number * lead + lead * 0.76, size, color)
            x += widths[c]
        if style:
            ops += edges(height, first, last)
        return _unit(height, ops, before, keep, header=repeat)

    units = []
    head = row_unit(header, True, before=6, keep=True, first=True, last=not rows) \
        if header else None
    if head:
        units.append(head)
    for index, row in enumerate(rows):
        units.append(row_unit(row, False, before=0 if (head or index) else 6, repeat=head,
                              band=index % 2 == 1, first=not head and index == 0,
                              last=index == len(rows) - 1))
    units.append(_unit(look.gap, blank=True))
    return units


def _label_widths(blocks, face, look):
    """The widest label of each run of list items, per level, so the item texts
    of one list line up ("9." and "10." alike)."""
    widths, run = {}, []
    size = look.body[0]

    def close():
        widest = {}
        for index, block in run:
            label = block["label"] if block["ordered"] else _bullet(look, face, block["level"])
            widest[block["level"]] = max(widest.get(block["level"], 0.0),
                                         face.width(label, size))
        for index, block in run:
            widths[index] = widest[block["level"]]
        run.clear()

    for index, block in enumerate(blocks):
        if block["kind"] == "item":
            run.append((index, block))
        elif block["kind"] != "blank" or not run:
            close()
    close()
    return widths


def _bullet(look, face, level):
    """The bullet sign of a list level: the frame's when the font has it."""
    glyph = look.bullets["glyphs"][min(level, 2)]
    if look.bullets["glyphs"] is not pdf_frame.BUILTIN.bullets["glyphs"] and \
            not face.has(glyph):
        glyph = pdf_frame.BUILTIN.bullets["glyphs"][min(level, 2)]
    return glyph


def _pdf_units(blocks, faces, look):
    units = []
    label_widths = _label_widths(blocks, faces["regular"], look)
    body, body_lead, color = look.body
    left, right, width = look.left, look.right, look.width

    def drop_blank():
        while units and units[-1]["blank"]:
            units.pop()

    for index, block in enumerate(blocks):
        kind = block["kind"]
        if kind == "blank":
            if units and not units[-1]["blank"]:
                units.append(_unit(look.gap, blank=True))
        elif kind == "heading":
            drop_blank()
            size, lead, before, after, h_color, h_bold = look.headings[block["level"]]
            units += _text_units(block["runs"], faces, size, lead, left, width, before,
                                 bold=h_bold, keep=True, gray=h_color)
            units.append(_unit(after, keep=True, blank=True))
        elif kind == "para":
            units += _text_units(block["runs"], faces, body, body_lead, left, width, gray=color)
        elif kind == "item":
            label_x = left + 16 * block["level"]
            if block["ordered"]:
                label = block["label"]
                label_look = (body, look.numbers["color"], look.numbers["bold"])
            else:
                label = _bullet(look, faces["regular"], block["level"])
                label_look = (look.bullets["size"] or body, look.bullets["color"], False) \
                    if block["level"] == 0 else None
            hang = max(14, label_widths[index] + 5)
            units += _text_units(block["runs"], faces, body, body_lead, label_x + hang,
                                 right - label_x - hang, before=2, label=label,
                                 label_x=label_x, gray=color, label_look=label_look)
        elif kind == "quote":
            quote = look.quote
            units += _text_units(block["runs"], faces, body, body_lead, left + 14,
                                 width - 14, gray=quote["color"], italic=quote["italic"],
                                 bar=(left, quote["bar"]),
                                 fill=(left, right, quote["fill"]) if quote["fill"] else None)
        elif kind == "code":
            for number, line in enumerate(block["lines"] or [""]):
                for part in _chars(line, faces["mono"], _CODE, width - 12):
                    ops = [("rect", left, 0, width, _CODE_LEAD, 0.95, None),
                           ("text", left + 6, _CODE_LEAD * 0.76, "mono", _CODE, part, False,
                            0.0)]
                    units.append(_unit(_CODE_LEAD, ops, 4 if number == 0 else 0))
            units.append(_unit(4, blank=True))
        elif kind == "table":
            drop_blank()
            units += _table_units(block, faces, look)
        elif kind == "rule":
            drop_blank()
            units.append(_unit(14, [("line", left, 7, right, 7, 0.6, 0.7)]))
        elif kind == "audit":
            drop_blank()
            units.append(_unit(10, [("line", left, 5, right, 5, 0.6, 0.7)], before=8,
                               keep=True))
            units += _text_units([(block["title"], "b")], faces, _SMALL, _SMALL_LEAD, left,
                                 width, gray=0.45, keep=bool(block["lines"]))
            for line in block["lines"]:
                units += _text_units([(line, "")], faces, _SMALL, _SMALL_LEAD, left, width,
                                     gray=0.45)
    drop_blank()
    return units


def _shift(ops, top):
    out = []
    for op in ops:
        if op[0] == "text":
            out.append(op[:2] + (top - op[2],) + op[3:])
        elif op[0] == "line":
            out.append((op[0], op[1], top - op[2], op[3], top - op[4]) + op[5:])
        else:
            out.append((op[0], op[1], top - op[2]) + op[3:])
    return out


def _paginate(units, top, bottom):
    """Pages of absolute drawing operations between `top` and `bottom`. A unit
    marked `keep` moves to the next page with the unit after it; a table row's
    page repeats the header."""
    pages, ops, y, fresh = [], [], top, True
    index = 0
    while index < len(units):
        unit = units[index]
        if unit["blank"] and fresh:
            index += 1
            continue
        before = 0 if fresh else unit["before"]
        need = before + unit["h"]
        if unit["keep"] and index + 1 < len(units):
            need += units[index + 1]["before"] + units[index + 1]["h"]
        if y - need < bottom and not fresh:
            pages.append(ops)
            ops, y, fresh = [], top, True
            if unit["header"]:
                ops += _shift(unit["header"]["ops"], y)
                y -= unit["header"]["h"]
            continue
        y -= before
        ops += _shift(unit["ops"], y)
        y -= unit["h"]
        fresh = False
        index += 1
    pages.append(ops)
    return pages


def _num(value):
    return ("%.2f" % value).rstrip("0").rstrip(".").encode("ascii")


def _color(value, stroke=False):
    """A colour operator: a grey level (g/G) or an (r, g, b) triple (rg/RG)."""
    if isinstance(value, tuple):
        return b"%s %s %s %s" % (_num(value[0]), _num(value[1]), _num(value[2]),
                                 b"RG" if stroke else b"rg")
    return b"%s %s" % (_num(value), b"G" if stroke else b"g")


def _pdf_stream(ops, faces):
    parts = []
    in_text = False
    for op in ops:
        if op[0] == "text":
            _, x, y, key, size, text, italic, gray = op
            if not in_text:
                parts.append(b"BT")
                in_text = True
            resource = dict(_FONT_RESOURCES)[key]
            parts.append(b"/%s %s Tf %s 1 0 %s 1 %s %s Tm %s Tj" % (
                resource, _num(size), _color(gray), b"0.2" if italic else b"0", _num(x),
                _num(y), faces[key].encode(text)))
            continue
        if in_text:
            parts.append(b"ET")
            in_text = False
        if op[0] == "image":
            _, x, y, width, height, resource = op
            parts.append(b"q %s 0 0 %s %s %s cm /%s Do Q" % (
                _num(width), _num(height), _num(x), _num(y), resource))
        elif op[0] == "line":
            _, x1, y1, x2, y2, width, gray = op
            parts.append(b"q %s w %s %s %s m %s %s l S Q" % (
                _num(width), _color(gray, True), _num(x1), _num(y1), _num(x2), _num(y2)))
        else:
            _, x, top, width, height, fill, stroke = op
            box = b"%s %s %s %s re" % (_num(x), _num(top - height), _num(width), _num(height))
            if fill is not None:
                parts.append(b"q %s %s f Q" % (_color(fill), box))
            if stroke is not None:
                parts.append(b"q 0.5 w %s %s S Q" % (_color(stroke, True), box))
    if in_text:
        parts.append(b"ET")
    return b"\n".join(parts) + b"\n"


def _build_pdf(objects):
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref_at))
    return bytes(out)


# The logo in the PDF page header: right-aligned above the text, at most this big (points),
# its top this far below the page's top edge.
_PDF_LOGO_BOX = (140, 28)
_PDF_LOGO_GAP = 22


def _pdf_look(frame):
    """(look, faces, furniture) of a PDF: the Word frame's when it can be read
    and laid out, the built-in look otherwise."""
    if frame is not None:
        look = pdf_frame.look(frame)
        if look is not None:
            faces = pdffont.faces(look.family)
            try:
                return look, faces, pdf_frame.Furniture(look, faces)
            except Exception as e:  # noqa: BLE001 -- the built-in look instead
                sys.stderr.write("[adapter] pdf: the Word frame's header or footer is not "
                                 "used: %s: %s\n" % (type(e).__name__, str(e)[:200]))
    faces = pdffont.faces()
    return pdf_frame.BUILTIN, faces, pdf_frame.Furniture(pdf_frame.BUILTIN, faces)


def render_pdf(text, title="", footer="", lang="en", logo=None, frame=None, slogan=""):
    """Markdown-ish text -> a text-extractable PDF (bytes): headings, bullet and
    numbered lists, quotes, code, ruled tables (the header repeated on every
    page), the answer's audit footer in small grey type at the end. The text is
    set in an embedded Unicode font (pdffont.py) when the system has one.

    `frame` (a templates.DocxFrame, the organisation's Word frame) lends the PDF
    what the DOCX takes from it (pdf_frame.py, AH1): the page and margins, the
    font's stand-in, the colours, the table style, the headers and footers with
    their pictures and page numbers. Without a frame, with one that cannot be
    read, or where the frame has no footer, a footer line carries `footer` (or
    the title) and the page number in `lang`; where it has no page header,
    `logo` (a company_logo.Logo) goes in the top right corner of every page, and the
    `slogan` (in `lang`) top left."""
    look, faces, furniture = _pdf_look(frame)
    blocks = doc_blocks(text)
    if title and not any(b["kind"] == "heading" and b["level"] == 1 for b in blocks):
        blocks.insert(0, {"kind": "heading", "level": 1, "runs": [(title, "")]})
    top, bottom = furniture.top, furniture.bottom
    images = list(furniture.images)
    logo_op = None
    slogan_op = None
    if (logo is not None or slogan) and not look.header:
        if logo is not None:
            logo_w, logo_h = logo.fit(*_PDF_LOGO_BOX)
            name = b"Im%d" % (len(images) + 1)
            images.append((name, logo))
            logo_op = ("image", look.right - logo_w, look.page_h - _PDF_LOGO_GAP - logo_h,
                       logo_w, logo_h, name)
        if slogan:
            room = look.right - look.left - (logo_w + 12 if logo is not None else 0)
            while len(slogan) > 1 and faces["regular"].width(slogan, 8) > room:
                slogan = slogan[:-2].rstrip() + "\u2026"
            slogan_op = ("text", look.left, look.page_h - _PDF_LOGO_GAP - 8, "regular", 8,
                         slogan, False, 0.45)
        top = min(top, look.page_h - _PDF_LOGO_GAP - _PDF_LOGO_BOX[1] - 8)
    if not look.footer:
        bottom = max(bottom, 64)
    pages = _paginate(_pdf_units(blocks, faces, look), top, bottom)
    total = len(pages)
    footer = footer or title or "ViVeSec AI Box"
    words = PAGE_WORDS[normalize_lang(lang)]
    streams = []
    for number, ops in enumerate(pages, start=1):
        # the frame's header and footer first: an anchored picture stays behind the text
        ops = furniture.ops(number, total) + ops
        if not look.footer:
            label = words.format(page=number, pages=total)
            ops += [("line", look.left, 52, look.right, 52, 0.5, 0.8),
                    ("text", look.left, 40, "regular", 8, footer, False, 0.45),
                    ("text", look.right - faces["regular"].width(label, 8), 40, "regular", 8,
                     label, False, 0.45)]
        if logo_op is not None:
            ops.append(logo_op)
        if slogan_op is not None:
            ops.append(slogan_op)
        streams.append(_pdf_stream(ops, faces))

    import company_logo
    pictures = [(name, company_logo.pdf_image(picture)) for name, picture in images]
    page_ids = list(range(3, 3 + total))
    content_ids = list(range(3 + total, 3 + 2 * total))
    font_ids, next_id = {}, 3 + 2 * total
    for key, _ in _FONT_RESOURCES:
        font_ids[key] = next_id
        next_id += faces[key].object_count
    fonts = b" ".join(b"/%s %d 0 R" % (resource, font_ids[key])
                      for key, resource in _FONT_RESOURCES)
    image_ids = []
    for _, picture in pictures:
        image_ids.append(next_id)
        next_id += 2 if picture["mask"] is not None else 1
    xobjects = b""
    if pictures:
        xobjects = b" /XObject << %s >>" % b" ".join(
            b"/%s %d 0 R" % (name, image_id)
            for (name, _), image_id in zip(pictures, image_ids))

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = b" ".join(b"%d 0 R" % pid for pid in page_ids)
    objects.append(b"<< /Type /Pages /Count %d /Kids [%s] >>" % (total, kids))
    for idx in range(total):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %s %s] "
            b"/Resources << /Font << %s >>%s >> /Contents %d 0 R >>"
            % (_num(look.page_w), _num(look.page_h), fonts, xobjects, content_ids[idx]))
    for stream in streams:
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream")
    for key, _ in _FONT_RESOURCES:
        objects += faces[key].objects(font_ids[key])
    for (_, picture), image_id in zip(pictures, image_ids):
        entries, data = picture["image"]
        if picture["mask"] is not None:
            entries += b" /SMask %d 0 R" % (image_id + 1)
        objects.append(b"<< /Type /XObject /Subtype /Image %s /Length %d >>\nstream\n"
                       % (entries, len(data)) + data + b"\nendstream")
        if picture["mask"] is not None:
            entries, data = picture["mask"]
            objects.append(b"<< /Type /XObject /Subtype /Image %s /Length %d >>\nstream\n"
                           % (entries, len(data)) + data + b"\nendstream")
    return _build_pdf(objects)


# ---------------------------------------------------------------------------
# pptx (minimal OOXML presentation, 16:9)
# ---------------------------------------------------------------------------

_EMU_W, _EMU_H = 12192000, 6858000  # 13.333in x 7.5in = 16:9
_NOTES_W, _NOTES_H = 6858000, 9144000  # the portrait notes page PowerPoint writes

# How much room text and table rows take, estimated on the safe side so that a slide's text
# and table (pptx_master.split_slides) do not run into each other or off the slide.
_PT = 12700                 # EMU in a point
_GLYPH = 0.55               # average glyph width / font size (a little wide)
_LINE = 1.2                 # line height / font size
_PARA_GAP = 10              # points before a paragraph (the masters' usual)
_CELL_MARGIN = 91440        # the cell's top + bottom margin (2 x 45720)
_CELL_SIDES = 182880        # its left + right margin (2 x 91440)
_BULLET_INDENT = 285750


def wrapped_lines(text, width, size):
    """Lines `text` takes in a box `width` EMU wide at `size` (1/100 pt)."""
    per_line = max(1, int(width / _PT / (size / 100.0 * _GLYPH)))
    total = 0
    for part in str(text if text is not None else "").split("\n"):
        count, used = 1, 0
        for word in part.split():
            if used and used + 1 + len(word) > per_line:
                count, used = count + 1, len(word)
            else:
                used += len(word) + (1 if used else 0)
            while used > per_line:
                count, used = count + 1, used - per_line
        total += count
    return total


def text_height(paragraphs, width, size):
    """EMU a text box of `paragraphs` ((text, bulleted) pairs) takes at `size`."""
    total = 2 * 45720
    for text, bullet in paragraphs:
        lines = wrapped_lines(text, width - (_BULLET_INDENT if bullet else 0) - 2 * 91440, size)
        total += int((lines * size / 100.0 * _LINE + _PARA_GAP) * _PT)
    return total


def column_widths(width, columns, weights=None):
    """EMU of each of `columns` columns sharing `width`: by the relative `weights` (one a
    column), else alike."""
    columns = max(columns, 1)
    if not weights or len(weights) != columns or any(
            not isinstance(w, (int, float)) or w <= 0 for w in weights):
        return [width // columns] * columns
    total = float(sum(weights))
    return [int(width * w / total) for w in weights]


def table_row_heights(header, rows, width, size, weights=None):
    """EMU of the header and of each row of a table `width` EMU wide at `size`: a cell
    that wraps makes its row taller. `weights`: the columns' relative widths."""
    columns = max(len(header), 1)
    usable = [w - _CELL_SIDES for w in column_widths(width, columns, weights)]
    heights = []
    for index, row in enumerate([header] + list(rows)):
        lines = max((wrapped_lines(row[c] if c < len(row) else "", usable[c],
                                   size * (1.1 if index == 0 else 1.0))
                     for c in range(columns)), default=1)
        heights.append(int(lines * size / 100.0 * _LINE * _PT) + _CELL_MARGIN)
    return heights

_PPTX_CONTENT_TYPES_HEAD = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
    '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
    '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
)

_PPTX_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    "</Relationships>"
)

# The logo on the built-in slide master: in the margin above the title box, top right.
_PPTX_LOGO_BOX = (1828800, 320040)
_PPTX_LOGO_TOP = 91440
_PPTX_LOGO_MARGIN = 457200

_PPTX_NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
_PPTX_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_PPTX_GROUP = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
               '<p:grpSpPr/>')
_PPTX_SIDE = 685800
_PPTX_WIDE = _EMU_W - 2 * _PPTX_SIDE
_PPTX_TITLE = (_PPTX_SIDE, 457200, _PPTX_WIDE, 1143000)
_PPTX_BAR = 54864           # the accent bar under a title


def _pptx_color(scheme, mod=None):
    return '<a:solidFill><a:schemeClr val="%s">%s</a:schemeClr></a:solidFill>' % (
        scheme, '<a:lumMod val="%d"/>' % mod if mod else "")


def _pptx_ph(shape_id, name, ph, frame, style="", anchor=None):
    """A layout's or the master's placeholder; `style` the inside of its a:lstStyle."""
    return (
        '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/>'
        '</p:cNvSpPr><p:nvPr><p:ph %s/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="%d"'
        ' y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
        '</a:prstGeom></p:spPr><p:txBody><a:bodyPr%s><a:normAutofit/></a:bodyPr><a:lstStyle>%s'
        '</a:lstStyle><a:p><a:r><a:rPr lang="en-US" dirty="0"/><a:t>%s</a:t></a:r></a:p>'
        '</p:txBody></p:sp>'
        % ((shape_id, name, ph) + tuple(frame) + (' anchor="%s"' % anchor if anchor else "",
                                                  style, name)))


def _pptx_bar(shape_id, x, y, cx=914400):
    return (
        '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="Accent"/><p:cNvSpPr/><p:nvPr userDrawn="1"/>'
        '</p:nvSpPr><p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>%s<a:ln><a:noFill/></a:ln></p:spPr>'
        '</p:sp>' % (shape_id, x, y, cx, _PPTX_BAR, _pptx_color("accent1")))


def _pptx_level(size, bold=False, color="tx1", mod=None):
    return ('<a:lvl1pPr marL="0" indent="0"><a:buNone/><a:defRPr sz="%d"%s>%s</a:defRPr>'
            '</a:lvl1pPr>' % (size, ' b="1"' if bold else "", _pptx_color(color, mod)))


_PPTX_DARK_BG = '<p:bg><p:bgPr>%s<a:effectLst/></p:bgPr></p:bg>' % _pptx_color("tx1")
_PPTX_HALF = (_PPTX_WIDE - 457200) // 2


def _pptx_layouts():
    """(name, type, background, shapes) of the built-in layouts, in the master's order:
    the cover, the content, a section's divider, two columns and a title alone. The
    title of each content layout carries the accent bar below it."""
    W, top = _EMU_W, PPTX_AREA[1]
    bar_y = _PPTX_TITLE[1] + _PPTX_TITLE[3] + 109728
    light = _pptx_level(2000, color="bg1", mod=85000)
    content_title = _pptx_ph(2, "Title", 'type="title"', _PPTX_TITLE, anchor="b")
    return [
        ("Title Slide", "title", _PPTX_DARK_BG, [
            _pptx_ph(2, "Title", 'type="ctrTitle"', (_PPTX_SIDE, 1828800, _PPTX_WIDE, 1645920),
                     _pptx_level(4400, True, "bg1"), "b"),
            _pptx_bar(3, _PPTX_SIDE, 3611880, 1371600),
            _pptx_ph(4, "Subtitle", 'type="subTitle" idx="1"',
                     (_PPTX_SIDE, 3840480, _PPTX_WIDE, 1371600), light)]),
        ("Title and Content", "obj", "", [
            content_title, _pptx_bar(3, _PPTX_SIDE, bar_y),
            _pptx_ph(4, "Content", 'idx="1"', PPTX_AREA)]),
        ("Section Header", "secHead", _PPTX_DARK_BG, [
            _pptx_ph(2, "Title", 'type="title"', (_PPTX_SIDE, 2011680, _PPTX_WIDE, 1554480),
                     _pptx_level(4000, True, "bg1"), "b"),
            _pptx_bar(3, _PPTX_SIDE, 3657600, 1371600),
            _pptx_ph(4, "Text", 'type="body" idx="1"', (_PPTX_SIDE, 3840480, _PPTX_WIDE,
                                                         1371600), light)]),
        ("Two Content", "twoObj", "", [
            content_title, _pptx_bar(3, _PPTX_SIDE, bar_y),
            _pptx_ph(4, "Left", 'sz="half" idx="1"', (_PPTX_SIDE, top, _PPTX_HALF,
                                                       PPTX_AREA[3])),
            _pptx_ph(5, "Right", 'sz="half" idx="2"', (W - _PPTX_SIDE - _PPTX_HALF, top,
                                                        _PPTX_HALF, PPTX_AREA[3]))]),
        ("Title Only", "titleOnly", "", [content_title, _pptx_bar(3, _PPTX_SIDE, bar_y)]),
    ]


BUILTIN_LAYOUTS = ("title", "obj", "secHead", "twoObj", "titleOnly")


def builtin_template(logo=None, layouts=BUILTIN_LAYOUTS):
    """The built-in look as a slide-less .pptx package (bytes), the master
    pptx_master.build puts a deck on: a white master (the titles and the bulleted text
    of txStyles, the theme's colours and fonts, `logo` top right), and its `layouts`
    (types, BUILTIN_LAYOUTS)."""
    import io
    chosen = [item for item in _pptx_layouts() if item[1] in layouts]
    master_shapes = [
        _pptx_ph(2, "Title", 'type="title"', _PPTX_TITLE, anchor="b"),
        _pptx_ph(3, "Text", 'type="body" idx="1"', PPTX_AREA)]
    master_rels = ['<Relationship Id="rId%d" Type="%sslideLayout" Target="../slideLayouts/'
                   'slideLayout%d.xml"/>' % (10 + i, _PPTX_REL, i + 1)
                   for i in range(len(chosen))]
    master_rels.append('<Relationship Id="rId2" Type="%stheme" Target="../theme/theme1.xml"/>'
                       % _PPTX_REL)
    content_types = _PPTX_CONTENT_TYPES_HEAD + "".join(
        '<Override PartName="/ppt/slideLayouts/slideLayout%d.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>' % (i + 1)
        for i in range(len(chosen)))
    if logo is not None:
        import company_logo
        media = "media/logo.%s" % logo.extension
        content_types += '<Override PartName="/ppt/%s" ContentType="%s"/>' % (
            media, logo.content_type)
        master_shapes.append(company_logo.pptx_picture(
            logo, "rId3", 4, _EMU_W - _PPTX_LOGO_MARGIN, _PPTX_LOGO_TOP, _PPTX_LOGO_BOX))
        master_rels.append('<Relationship Id="rId3" Type="%simage" Target="../%s"/>'
                           % (_PPTX_REL, media))
    master = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sldMaster %s><p:cSld>'
        '<p:bg><p:bgPr>%s<a:effectLst/></p:bgPr></p:bg><p:spTree>%s%s</p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1"'
        ' accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5"'
        ' accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst>%s'
        '</p:sldLayoutIdLst><p:txStyles><p:titleStyle>%s</p:titleStyle><p:bodyStyle>%s%s'
        '</p:bodyStyle><p:otherStyle><a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr>'
        '</p:otherStyle></p:txStyles></p:sldMaster>'
        % (_PPTX_NS, _pptx_color("bg1"), _PPTX_GROUP, "".join(master_shapes), "".join(
            '<p:sldLayoutId id="%d" r:id="rId%d"/>' % (2147483649 + i, 10 + i)
            for i in range(len(chosen))),
           '<a:lvl1pPr algn="l"><a:defRPr sz="3200" b="1">%s<a:latin typeface="+mj-lt"/>'
           '</a:defRPr></a:lvl1pPr>' % _pptx_color("tx1"),
           '<a:lvl1pPr marL="285750" indent="-285750"><a:spcBef><a:spcPts val="900"/>'
           '</a:spcBef><a:buFont typeface="Arial"/><a:buChar char="\u2022"/>'
           '<a:defRPr sz="2000">%s<a:latin typeface="+mn-lt"/></a:defRPr></a:lvl1pPr>'
           % _pptx_color("tx1"),
           '<a:lvl2pPr marL="742950" indent="-285750"><a:spcBef><a:spcPts val="400"/>'
           '</a:spcBef><a:buFont typeface="Arial"/><a:buChar char="\u2013"/>'
           '<a:defRPr sz="1800">%s<a:latin typeface="+mn-lt"/></a:defRPr></a:lvl2pPr>'
           % _pptx_color("tx1", 75000)))
    presentation = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:presentation %s>'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        '<p:sldSz cx="%d" cy="%d"/><p:notesSz cx="%d" cy="%d"/></p:presentation>'
        % (_PPTX_NS, _EMU_W, _EMU_H, _NOTES_W, _NOTES_H))
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns='
            '"http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>')
    parts = [
        ("[Content_Types].xml", content_types + "</Types>"),
        ("_rels/.rels", _PPTX_ROOT_RELS),
        ("docProps/core.xml", _pptx_core("")),
        ("ppt/presentation.xml", presentation),
        ("ppt/_rels/presentation.xml.rels", rels % (
            '<Relationship Id="rId1" Type="%sslideMaster" Target="slideMasters/'
            'slideMaster1.xml"/><Relationship Id="rId2" Type="%stheme" Target="theme/'
            'theme1.xml"/>' % (_PPTX_REL, _PPTX_REL))),
        ("ppt/slideMasters/slideMaster1.xml", master),
        ("ppt/slideMasters/_rels/slideMaster1.xml.rels", rels % "".join(master_rels)),
        ("ppt/theme/theme1.xml", _PPTX_THEME),
    ]
    for number, (name, kind, background, shapes) in enumerate(chosen, 1):
        parts.append(("ppt/slideLayouts/slideLayout%d.xml" % number, (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sldLayout %s'
            ' type="%s" preserve="1"><p:cSld name="%s">%s<p:spTree>%s%s</p:spTree></p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
            % (_PPTX_NS, kind, name, background, _PPTX_GROUP, "".join(shapes)))))
        parts.append(("ppt/slideLayouts/_rels/slideLayout%d.xml.rels" % number, rels % (
            '<Relationship Id="rId1" Type="%sslideMaster" Target="../slideMasters/'
            'slideMaster1.xml"/>' % _PPTX_REL)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts:
            z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), data,
                       zipfile.ZIP_DEFLATED)
        if logo is not None:
            z.writestr(zipfile.ZipInfo("ppt/" + media, (1980, 1, 1, 0, 0, 0)), logo.data,
                       zipfile.ZIP_DEFLATED)
    return buf.getvalue()

_PPTX_THEME = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="ViVeSec">'
    "<a:themeElements>"
    '<a:clrScheme name="ViVeSec"><a:dk1><a:srgbClr val="15181B"/></a:dk1>'
    '<a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1B1F22"/></a:dk2>'
    '<a:lt2><a:srgbClr val="F2F2F2"/></a:lt2><a:accent1><a:srgbClr val="A6E22E"/></a:accent1>'
    '<a:accent2><a:srgbClr val="4FC3F7"/></a:accent2><a:accent3><a:srgbClr val="FFB74D"/></a:accent3>'
    '<a:accent4><a:srgbClr val="E57373"/></a:accent4><a:accent5><a:srgbClr val="9575CD"/></a:accent5>'
    '<a:accent6><a:srgbClr val="4DB6AC"/></a:accent6><a:hlink><a:srgbClr val="0563C1"/></a:hlink>'
    '<a:folHlink><a:srgbClr val="954F72"/></a:folHlink></a:clrScheme>'
    '<a:fontScheme name="ViVeSec"><a:majorFont><a:latin typeface="Calibri Light"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:majorFont><a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:minorFont></a:fontScheme>'
    '<a:fmtScheme name="ViVeSec"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/>'
    "</a:solidFill></a:fillStyleLst>"
    '<a:lnStyleLst><a:ln><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
    '<a:ln><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
    '<a:ln><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
    "<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>"
    "<a:effectStyle><a:effectLst/></a:effectStyle>"
    "<a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>"
    '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
    "</a:themeElements></a:theme>"
)


def _pptx_core(title):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title>%s</dc:title><dc:creator>ViVeSec AI Box</dc:creator>"
        "</cp:coreProperties>" % escape(title or "Presentation")
    )


def _pptx_textbox(shape_id, name, x, y, cx, cy, paragraphs, align=None, lang="en-US"):
    body = []
    for text, size, bold, bullet in paragraphs:
        props = ['<a:pPr marL="%d" indent="%d"%s>'
                 % (285750 if bullet else 0, -285750 if bullet else 0,
                    ' algn="%s"' % align if align else "")]
        props.append('<a:buChar char="\u2022"/>' if bullet else "<a:buNone/>")
        props.append("</a:pPr>")
        body.append(
            "<a:p>%s<a:r><a:rPr lang=\"%s\" sz=\"%d\"%s dirty=\"0\">"
            "<a:latin typeface=\"+mn-lt\"/></a:rPr>"
            "<a:t>%s</a:t></a:r></a:p>"
            % ("".join(props), lang, size, ' b="1"' if bold else "", escape(_xml_clean(text))))
    if not body:
        body.append("<a:p/>")
    return (
        "<p:sp><p:nvSpPr><p:cNvPr id=\"%d\" name=\"%s\"/>"
        "<p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr>"
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        '<p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr><a:lstStyle/>%s</p:txBody>'
        "</p:sp>" % (shape_id, escape(name), x, y, cx, cy, "".join(body))
    )


def _pptx_table(shape_id, name, x, y, cx, header, rows, align=None, size=1200,
                head_fill="accent1", head_text="tx1", weights=None, lang="en-US"):
    """A native table (a:tbl) of a header row and the rows -> (xml, its height).
    `align[i]` "r" right-aligns column i; the header takes the theme's accent; `weights`
    the columns' relative widths (column_widths)."""
    columns = len(header)
    widths = column_widths(cx, columns, weights)
    line = ('<a:lnB w="6350"><a:solidFill><a:schemeClr val="tx1"><a:lumMod val="25000"/>'
            '<a:lumOff val="75000"/></a:schemeClr></a:solidFill></a:lnB>')

    def cell(text, column, head):
        right = ' algn="r"' if align and column < len(align) and align[column] == "r" else ""
        color = ('<a:solidFill><a:schemeClr val="%s"/></a:solidFill>' % head_text) if head else ""
        fill = ('<a:solidFill><a:schemeClr val="%s"/></a:solidFill>' % head_fill) if head else ""
        return ('<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr%s/><a:r><a:rPr lang="%s" '
                'sz="%d"%s dirty="0">%s<a:latin typeface="+mn-lt"/></a:rPr><a:t>%s</a:t></a:r>'
                '</a:p></a:txBody>'
                '<a:tcPr>%s%s</a:tcPr></a:tc>'
                % (right, lang, size, ' b="1"' if head else "", color, escape(_xml_clean(text)),
                   "" if head else line, fill))

    heights = table_row_heights(header, rows, sum(widths), size, weights)
    body = ['<a:tr h="%d">%s</a:tr>' % (heights[0], "".join(
        cell(text, i, True) for i, text in enumerate(header)))]
    for row, row_h in zip(rows, heights[1:]):
        body.append('<a:tr h="%d">%s</a:tr>' % (row_h, "".join(
            cell(row[i] if i < len(row) else "", i, False) for i in range(columns))))
    height = sum(heights)
    xml = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="%s"/>'
           '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/>'
           '</p:nvGraphicFramePr><p:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></p:xfrm>'
           '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
           '<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>%s</a:tblGrid>%s</a:tbl>'
           '</a:graphicData></a:graphic></p:graphicFrame>'
           % (shape_id, escape(name), x, y, sum(widths), height,
              "".join('<a:gridCol w="%d"/>' % w for w in widths), "".join(body)))
    return xml, height


_XML_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml_clean(text):
    """Text without the characters XML cannot carry."""
    return _XML_BAD.sub("", str(text if text is not None else ""))


TABLE_TEXT_SIZE = 1600      # the text above a table on the same slide
TABLE_GAP = 120000
PPTX_AREA = (685800, 1828800, _EMU_W - 1371600, _EMU_H - 1828800 - 457200)   # the built-in body


def render_pptx(text, title="", slides=None, logo=None, lang="en"):
    """Markdown-ish deck text -> a 16:9 .pptx package (bytes). `slides` (the
    shape parse_slides returns, plus an optional "table" and "note") replaces
    the parse of `text`. At most ADAPTER_PPTX_MAX_SLIDES slides. The slides go on
    the built-in template (builtin_template) through pptx_master, the renderer of a
    company master too; `logo` (a company_logo.Logo) sits on its slide master, top
    right above the titles."""
    import ooxml_guard
    import pptx_master

    parsed_title, parsed = parse_slides(text) if slides is None else ("", slides)
    title = title or parsed_title or "Presentation"
    package = ooxml_guard.check(builtin_template(logo), "pptx", name="builtin.pptx")
    return pptx_master.build(package, parsed, title, lang=lang)


SUMMARY_TITLE = {"en": "Summary", "hu": "Összefoglaló", "da": "Resumé", "de": "Zusammenfassung"}
_TABLE_ROWS = {"en": "{n} rows in the table", "hu": "{n} sor a táblázatban",
               "da": "{n} rækker i tabellen", "de": "{n} Zeilen in der Tabelle"}
_ROWS_COUNT = {"en": "{n} rows", "hu": "{n} sor", "da": "{n} rækker", "de": "{n} Zeilen"}
SUMMARY_MIN = 3             # content slides a deck needs for its summary slide
SUMMARY_LINES = 6
SUMMARY_CHARS = 170
CARD_LINE = 220             # pptx_master.CARD_CHARS: a summary line longer than this fills no card
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰÆØÅÄ])")
_TABLE_GIST_ITEMS = 3
_TABLE_GIST_ITEM_CHARS = 40
_OVERVIEW = {"en": "Overview", "hu": "Áttekintés", "da": "Overblik", "de": "Überblick"}
_HIGHEST = {"en": "Highest: {label} ({value})", "hu": "Legnagyobb: {label} ({value})",
            "da": "Højest: {label} ({value})", "de": "Höchster Wert: {label} ({value})"}
_LOWEST = {"en": "Lowest: {label} ({value})", "hu": "Legkisebb: {label} ({value})",
           "da": "Lavest: {label} ({value})", "de": "Niedrigster Wert: {label} ({value})"}
# a cell that is only a figure with its unit ("4 850 000 Ft", "12,5%"), not a clause number
_FIGURE_CELL = re.compile(
    r"^[-+]?\d{1,3}(?:[ \u00a0\u202f.]\d{3})*(?:,\d+)?(?:\s*%|(?:\s*[^\W\d_]{1,6}\.?){0,2})$|"
    r"^[-+]?\d+(?:[.,]\d+)?(?:\s*%|(?:\s*[^\W\d_]{1,6}\.?){0,2})$")
_CLAUSE_NUMBER = re.compile(r"^\d{1,2}\.\d{1,2}$")
CHART_ROWS = (3, 8)         # rows a table needs (at most) for the chart of its figures


def gist(text, limit=SUMMARY_CHARS):
    """The first sentence of `text`; when longer than `limit`, the part after its colon when
    that is a sentence of its own, else cut at a word ("…")."""
    first = _SENTENCE_END.split(str(text or "").strip(), 1)[0].strip()
    if len(first) <= limit:
        return first
    tail = first.partition(": ")[2].strip()
    if 20 <= len(tail) <= limit:
        return tail[:1].upper() + tail[1:]
    return first[:limit].rsplit(" ", 1)[0].rstrip(",;:\u2013- ") + "\u2026"


def _table_gist(table, lang):
    """What a slide of a table alone says: its row count and the first items of its first
    column ("7 rows: 1.4 Fee, 6.2 Payment term, 6.3 Interest (+4)")."""
    rows = table.get("rows") or []
    items = [str(row[0]).strip() for row in rows[:_TABLE_GIST_ITEMS] if row and str(row[0]).strip()]
    count = _TABLE_ROWS[lang].format(n=len(rows))
    if not items or any(len(item) > _TABLE_GIST_ITEM_CHARS or _figure(item) for item in items):
        return count
    more = len(rows) - len(items)
    return "%s: %s%s" % (_ROWS_COUNT[lang].format(n=len(rows)), ", ".join(items),
                         " (+%d)" % more if more > 0 else "")


def _figure(cell):
    cell = str(cell).strip()
    return bool(_FIGURE_CELL.match(cell)) and not _CLAUSE_NUMBER.match(cell)


def _table_chart(slide, lang):
    """The chart slide of a table's first column of figures (the labels in its first
    column), or None: CHART_ROWS rows, every cell of the column a figure with its unit,
    only the ones the answer's own table shows. It follows the table's slide; a master
    without a chart layout leaves it out ("needs")."""
    table = slide.get("table") or {}
    header, rows = table.get("header") or [], table.get("rows") or []
    if len(header) < 2 or not CHART_ROWS[0] <= len(rows) <= CHART_ROWS[1] or \
            len({str(row[0]).strip() for row in rows if row}) != len(rows) or \
            any(not row or _figure(row[0]) for row in rows):
        return None
    for column in range(1, len(header)):
        cells = [row[column] if column < len(row) else "" for row in rows]
        # one unit down the column: "290 000 Ft", "15 nap" and "12 %" are no scale
        if not all(_figure(cell) for cell in cells) or len(
                {re.sub(r"[-+\d\s.,\u00a0\u202f]", "", str(cell)).lower() for cell in cells}) > 1:
            continue
        values = [_chart_value(str(cell)) for cell in cells]
        if any(value is None for value in values) or len(set(values)) < 2:
            continue
        points = [{"label": str(row[0]).strip(), "display": str(cell).strip(), "value": value}
                  for row, cell, value in zip(rows, cells, values)]
        high = max(points, key=lambda p: p["value"])
        low = min(points, key=lambda p: p["value"])
        return {"title": str(header[column]).strip() or str(slide.get("title") or ""),
                "chart": {"unit": str(header[column]).strip(), "points": points},
                "bullets": [_HIGHEST[lang].format(label=high["label"], value=high["display"]),
                            _LOWEST[lang].format(label=low["label"], value=low["display"])],
                "body": [], "needs": "chart_layout"}
    return None


def answer_deck(slides, title, lang="en"):
    """AH2: the deck of a saved answer: a cover with `title` first, a summary slide after
    it when there are SUMMARY_MIN content slides or more (each slide's title and the first
    sentence of its text, or what its table holds), the sources slide last ("final"). A
    table of figures gets a chart slide after it (the first one only); a first slide that
    carries the title of the cover is the "overview"."""
    lang = normalize_lang(lang)
    slides = [dict(slide) for slide in slides]
    if slides and slides[-1].get("title") == SOURCES_TITLE[lang] and len(slides) > 1:
        slides[-1]["final"] = True
    covered = bool(title) and not (slides and slides[0].get("cover"))
    if covered and slides and str(slides[0].get("title") or "").strip().lower() == \
            title.strip().lower():
        slides[0]["title"] = _OVERVIEW[lang]
    content, seen = [], set()
    for slide in slides:
        name = str(slide.get("title") or "")
        if slide.get("final") or slide.get("cover") or name in seen:
            continue
        seen.add(name)
        content.append(slide)
    out = []
    if covered:
        out.append({"cover": True, "title": title, "bullets": [], "body": []})
    lines = []
    for slide in content:
        name = str(slide.get("title") or "")
        text = next((line for line in list(slide.get("bullets") or []) +
                     list(slide.get("body") or []) if str(line).strip()), "")
        if text:
            line = gist(text, max(40, min(SUMMARY_CHARS, CARD_LINE - len(name) - 2)))
        elif slide.get("table"):
            line = _table_gist(slide["table"], lang)
        else:
            continue
        lines.append("%s: %s" % (name, line) if name else line)
    if len(content) >= SUMMARY_MIN and lines and not any(
            str(slide.get("title") or "").strip().lower() == SUMMARY_TITLE[lang].lower()
            for slide in content):
        out.append({"title": SUMMARY_TITLE[lang], "bullets": lines[:SUMMARY_LINES], "body": [],
                    "summary": True})
    drawn = any(slide.get("chart") for slide in slides)
    for slide in slides:
        out.append(slide)
        if not drawn and slide.get("table") and not slide.get("final"):
            chart = _table_chart(slide, lang)
            if chart:
                out.append(chart)
                drawn = True
    return out


def answer_body(text, answer=False):
    """The text a saved file carries: for a chat `answer` without its courtesy line,
    audit footer and aggregate note, and always without the "[#n]" source markers."""
    if answer:
        text = drop_audit(split_audit(aggregate.drop_note(
            drop_preamble(text).replace("\r\n", "\n")))[0])
    return drop_citations(text)


def render(text, fmt, title="", frame=None, lang="en", answer=False, master=None, logo=None,
           sources=None, slogan=""):
    """Text + format name -> (bytes, format). Unknown format falls back to md.
    `frame` (the organisation's Word frame) shapes the DOCX and the PDF (AH1:
    render_pdf); `lang` is the
    language of the PDF footer and the DOCX spelling check. `master` (an
    ooxml_guard.OoxmlPackage of a .pptx/.potx, E32 S5) is the slide master of a
    PPTX; one that cannot carry the slides leaves the built-in look. `logo` (a
    company_logo.Logo, R-A2) goes in the built-in look only: a PDF without the
    frame's page header, a DOCX without a frame, a PPTX without a master. `answer` marks a
    saved chat answer, whose opening courtesy line is dropped, and whose
    "Adatkontroll & Audit Info" footer stays on the screen only (R-Kö4: the saved
    document is the customer's; the audit id is in the query log). The "[#n]" source
    markers are always left out (X12); `sources` ([{rank, label, where?,
    page?}], the answer's source cards) are listed at the end (34/5)."""
    fmt = normalize_format(fmt) or "md"
    text = answer_body(text, answer)
    tail = sources_section(sources, lang, plain=fmt == "txt",
                           escape=fmt != "pptx") if sources else ""
    if tail and fmt != "txt":
        text = (text or "").rstrip("\n") + "\n\n" + tail
    if fmt == "pdf":
        return render_pdf(text, title=title, lang=lang, logo=logo, frame=frame,
                          slogan=slogan), fmt
    if fmt == "docx":
        return render_docx(text, title=title, frame=frame, lang=lang, logo=logo,
                           slogan=slogan), fmt
    if fmt == "pptx":
        text = break_lines(text)
        parsed_title, slides = parse_slides(text, lang)
        title = title or parsed_title
        slides = answer_deck(slides, title, lang)
        if master is not None:
            import pptx_master
            try:
                return pptx_master.build(master, slides, title, lang=lang), fmt
            except pptx_master.FillError as e:
                sys.stderr.write("[adapter] slide master not used: %s\n" % e)
        return render_pptx("", title=title, slides=slides, logo=logo, lang=lang), fmt
    if fmt == "txt":
        # a table row's <br> has no line to break in plain text
        body = strip_markers(_BR.sub(" ", break_lines(text or "")))
        if tail:
            body = body.rstrip("\n") + "\n\n" + tail
        return body.encode("utf-8"), fmt
    return (text or "").encode("utf-8"), fmt
