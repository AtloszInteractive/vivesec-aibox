"""The look of a written spreadsheet taken from the organisation's Word frame (48/5, AH3):
the theme's first accent colour (shaded and lightened for the header row and its rule)
and the frame's body font, in the form xlsx.workbook(brand=...) takes. Without a frame, or
a frame without a theme colour, nothing is taken: the built-in look stays.

Pure stdlib.
"""
import re
import xml.etree.ElementTree as ET

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")
MAX_LUMINANCE = 0.75      # a lighter accent could not carry the title text


def _channels(color):
    return [int(color[i:i + 2], 16) for i in (0, 2, 4)]


def _mix(color, share):
    """`color` (RRGGBB) mixed with white: `share` of white (0 = itself, 1 = white)."""
    return "".join("%02X" % round(c + (255 - c) * share) for c in _channels(color))


def _luminance(color):
    red, green, blue = _channels(color)
    return (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255


def _accent(theme):
    """The first accent colour (RRGGBB) of a theme part, or None."""
    try:
        root = ET.fromstring(theme)
    except ET.ParseError:
        return None
    scheme = root.find(".//{%s}clrScheme/{%s}accent1" % (_A, _A))
    if scheme is None:
        return None
    for child in scheme:
        value = child.get("val") if child.tag == "{%s}srgbClr" % _A else child.get("lastClr")
        if value and _HEX.match(value):
            return value.upper()
    return None


def from_frame(frame):
    """{accent, fill, rule, font} of a templates.DocxFrame (a key only when it is known);
    {} for none."""
    if frame is None:
        return {}
    brand = {}
    font = ((getattr(frame, "summary", None) or {}).get("fonts") or {})
    name = font.get("body") or font.get("headings")
    if isinstance(name, str) and name.strip():
        brand["font"] = name.strip()
    for kind, part in getattr(frame, "doc_parts", ()):
        if kind != "theme" or part not in frame.parts:
            continue
        accent = _accent(frame.parts[part][0])
        if accent and _luminance(accent) <= MAX_LUMINANCE:
            brand.update(accent=accent, fill=_mix(accent, 0.8), rule=_mix(accent, 0.4))
        break
    return brand
