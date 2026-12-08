"""Plain text of an RTF file, stdlib only.

A token scanner over the RTF group structure: control words, `\\'hh` bytes in
the code page of the document (`\\ansicpg`) or of the current font
(`\\fcharset`), `\\uN` Unicode escapes with their `\\ucN` fallback characters,
and `\\binN` data skipped unread. Destinations that are not body text (font,
colour and style tables, document info, pictures, embedded object data, field
instructions, headers, footers, footnotes, `\\*` destinations) are dropped;
a field's visible result and an object's `\\result` stay. Paragraphs and line
breaks become new lines, table cells are separated by " | ", rows end a line.

The text is what the reader sees, character by character: nothing is
reworded or normalised beyond the line structure.

`html_of` reads the same tokens the other way round for an RTF document that
encapsulates HTML (`\\fromhtml1`, MS-OXRTFEX, the body of an Outlook HTML
message): it returns the HTML, the `{\\*\\htmltag}` groups and the text outside
`\\htmlrtf ... \\htmlrtf0`, for the caller's HTML-to-text step.
"""
import codecs
import re


class RtfError(ValueError):
    """The bytes are not an RTF document."""


_TOKEN = re.compile(
    rb"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?"   # control word with optional parameter
    rb"|\\'([0-9a-fA-F]{2})"                 # \'hh byte
    rb"|\\(.)"                               # control symbol
    rb"|([{}])"
    rb"|([\r\n]+)"
    rb"|([^\\{}\r\n]+)", re.DOTALL)

# Destinations whose content is not body text.
_SKIP = frozenset((
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "objdata", "objclass", "objname",
    "fldinst", "header", "headerl", "headerr", "headerf", "footer", "footerl", "footerr",
    "footerf", "footnote", "listtable", "listoverridetable", "rsidtbl", "revtbl", "filetbl",
    "xmlnstbl", "themedata", "colorschememapping", "latentstyles", "datastore", "generator",
    "mmathPr", "pgdsctbl", "private", "userprops", "nonshppict", "shppict", "bkmkstart",
    "bkmkend", "xe", "tc", "txe", "atnid", "atnauthor", "annotation", "fchars", "lchars",
    "pnseclvl", "pntext", "pntxta", "pntxtb", "listtext", "wgrffmtfilter", "defchp", "defpap",
))
_NEWLINE = frozenset(("par", "line", "sect", "page", "softline"))
_SYMBOLS = {
    "tab": "\t", "emdash": "\u2014", "endash": "\u2013", "bullet": "\u2022",
    "lquote": "\u2018", "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d",
    "emspace": "\u2003", "enspace": "\u2002", "qmspace": "\u2005",
}
_CONTROL_SYMBOLS = {"~": "\u00a0", "_": "\u2011", "-": "", "\\": "\\", "{": "{", "}": "}"}
# \fcharsetN -> code page
_CHARSETS = {0: 1252, 77: 10000, 128: 932, 129: 949, 134: 936, 136: 950, 161: 1253,
             162: 1254, 163: 1258, 177: 1255, 178: 1256, 186: 1257, 204: 1251, 222: 874,
             238: 1250, 255: 437}
_CELL = " | "


def _codec(page):
    name = "cp%d" % page if page not in (10000,) else "mac_roman"
    try:
        codecs.lookup(name)
    except LookupError:
        return "cp1252"
    return name


class _State:
    __slots__ = ("skip", "uc", "font", "tag", "rtf_only")

    def __init__(self, skip=False, uc=1, font=None, tag=False, rtf_only=False):
        self.skip = skip
        self.uc = uc
        self.font = font
        self.tag = tag            # inside {\*\htmltag ...} (HTML encapsulation)
        self.rtf_only = rtf_only  # inside \htmlrtf ... \htmlrtf0 (HTML encapsulation)


def _start(raw):
    start = (raw or b"").lstrip(b"\xef\xbb\xbf \t\r\n")
    if not start.startswith(b"{\\rtf"):
        raise RtfError("not an RTF file")
    return start


def to_text(raw):
    """The text of an RTF document (bytes). RtfError when it is not RTF."""
    text = _scan(_start(raw), html=False)
    lines = [line.rstrip() for line in text.replace("\r", "").split("\n")]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def is_html(raw):
    """An RTF document that encapsulates HTML (\\fromhtml1, MS-OXRTFEX), as
    Outlook stores an HTML message body."""
    try:
        start = _start(raw)
    except RtfError:
        return False
    # \fromhtml belongs to the document header, before any body text
    return re.search(rb"\\fromhtml1?(?![a-zA-Z0-9])", start[:1024]) is not None


def html_of(raw):
    """The HTML an encapsulating RTF document carries (MS-OXRTFEX): the
    {\\*\\htmltag} groups and the text outside \\htmlrtf ... \\htmlrtf0, in
    order. RtfError when it is not RTF."""
    return _scan(_start(raw), html=True)


def _scan(start, html):
    out = []
    pending = bytearray()        # \'hh bytes waiting to be decoded together
    high = None                  # a high surrogate waiting for its pair
    default_page = 1252
    fonts = {}                   # font number -> code page
    state = _State()
    stack = []
    skip_chars = 0               # fallback characters to drop after \uN
    font_def = None              # the font number being defined in \fonttbl
    in_fonttbl = False
    fonttbl_depth = None
    star = False                 # the last token was \*

    def page():
        if state.font is not None and state.font in fonts:
            return fonts[state.font]
        return default_page

    def hidden():
        # HTML encapsulation: \htmlrtf marks RTF-only text, an htmltag is always HTML
        return state.skip or (html and state.rtf_only and not state.tag)

    def flush():
        if pending:
            out.append(bytes(pending).decode(_codec(page()), "replace"))
            pending.clear()

    def emit(text):
        nonlocal high
        if high is not None:
            out.append("\ufffd")
            high = None
        flush()
        out.append(text)

    pos, end = 0, len(start)
    while pos < end:
        match = _TOKEN.match(start, pos)
        if match is None:          # a lone backslash at the end
            break
        pos = match.end()
        word, param, hexbyte, symbol, brace, newline, text = match.groups()
        if newline is not None:
            continue
        if brace is not None:
            star = False
            if brace == b"{":
                stack.append(state)
                state = _State(state.skip, state.uc, state.font, state.tag, state.rtf_only)
            else:
                flush()
                if in_fonttbl and len(stack) == fonttbl_depth:
                    in_fonttbl = False
                if stack:
                    state = stack.pop()
            continue
        if skip_chars and (text is not None or hexbyte is not None or symbol is not None):
            # \uN fallback: each byte or symbol counts as one character
            if text is not None:
                drop = min(skip_chars, len(text))
                skip_chars -= drop
                text = text[drop:]
                if not text:
                    continue
            else:
                skip_chars -= 1
                continue
        if word is not None:
            name = word.decode("ascii")
            number = int(param) if param is not None else None
            if name == "bin":
                pos += max(0, number or 0)
                continue
            if name == "fonttbl":
                in_fonttbl, fonttbl_depth = True, len(stack)
            if in_fonttbl:
                if name == "f" and number is not None:
                    font_def = number
                elif name == "fcharset" and font_def is not None and number is not None:
                    fonts[font_def] = _CHARSETS.get(number, default_page)
                elif name == "cpg" and font_def is not None and number:
                    fonts[font_def] = number
                state.skip = True
                star = False
                continue
            if html and star and name == "htmltag":
                state.tag = True
                star = False
                continue
            if html and name == "htmlrtf":
                state.rtf_only = number != 0
                star = False
                continue
            if star or name in _SKIP:
                state.skip = True
                star = False
                continue
            star = False
            if name == "ansicpg" and number:
                default_page = number
            elif name in ("mac", "pc", "pca"):
                default_page = {"mac": 10000, "pc": 437, "pca": 850}[name]
            elif name == "f" and number is not None:
                flush()
                state.font = number
            elif name == "uc" and number is not None:
                state.uc = max(0, number)
            if hidden():
                continue
            if name == "u" and number is not None:
                flush()
                code = number + 65536 if number < 0 else number
                skip_chars = state.uc
                if 0xD800 <= code <= 0xDBFF:
                    if high is not None:
                        out.append("\ufffd")
                    high = code
                    continue
                if 0xDC00 <= code <= 0xDFFF and high is not None:
                    out.append(chr(0x10000 + ((high - 0xD800) << 10) + (code - 0xDC00)))
                    high = None
                    continue
                emit(chr(code) if not 0xD800 <= code <= 0xDFFF else "\ufffd")
            elif name in _NEWLINE:
                emit("\n")
            elif name in ("cell", "nestcell"):
                emit(_CELL)
            elif name in ("row", "nestrow"):
                flush()
                while out and out[-1] == _CELL:
                    out.pop()
                out.append("\n")
            elif name in _SYMBOLS:
                emit(_SYMBOLS[name])
            continue
        if symbol is not None:
            char = symbol.decode("latin-1")
            if char == "*":
                star = True
                continue
            star = False
            if hidden():
                continue
            if char in ("\r", "\n"):
                emit("\n")
            elif char in _CONTROL_SYMBOLS:
                emit(_CONTROL_SYMBOLS[char])
            continue
        star = False
        if hidden():
            continue
        if hexbyte is not None:
            if high is not None:
                out.append("\ufffd")
                high = None
            pending.append(int(hexbyte, 16))
            continue
        if text is not None:
            if high is not None:
                out.append("\ufffd")
                high = None
            if any(b > 127 for b in text):
                pending.extend(text)       # raw 8-bit text is in the document code page
            else:
                flush()
                out.append(text.decode("ascii"))
    flush()
    return "".join(out)
