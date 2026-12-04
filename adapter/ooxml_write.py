"""Reading and writing one XML part of an OOXML package with its namespace
prefixes kept (E32, S4).

ElementTree renames prefixes (ns0:, ns1:) when it writes a document, and an
Office file names prefixes in attribute values (mc:Ignorable="x14ac xr"): a
renamed prefix breaks the file. parse() keeps the prefixes a part declares,
serialize() writes the tree back with them, every declaration on the root.
A part that binds one prefix to two namespaces is refused (XmlUnsupported):
the filler then falls back to its own output. Pure stdlib; the part has
already passed ooxml_guard.check (no DTD).
"""
import io
import xml.etree.ElementTree as ET

XML_NS = "http://www.w3.org/XML/1998/namespace"
HEAD = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


class XmlUnsupported(ValueError):
    """A part whose prefixes cannot be kept as written."""


class Part:
    """A parsed XML part: its root and its prefixes ({uri: prefix}, in
    declaration order)."""

    def __init__(self, root, prefixes):
        self.root = root
        self.prefixes = prefixes

    def prefix(self, uri):
        return self.prefixes.get(uri)


def parse(data):
    prefixes, bound = {}, {}
    root = None
    for event, item in ET.iterparse(io.BytesIO(data), events=("start-ns", "start")):
        if event == "start-ns":
            prefix, uri = item
            if bound.get(prefix, uri) != uri:
                raise XmlUnsupported("prefix %r is bound twice" % prefix)
            bound[prefix] = uri
            prefixes.setdefault(uri, prefix)
        elif root is None:
            root = item
    return Part(root, prefixes)


def _escape(text, attribute=False):
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if attribute:
        text = text.replace('"', "&quot;").replace("\n", "&#10;").replace("\r", "&#13;") \
            .replace("\t", "&#9;")
    return text


def _name(tag, prefixes, attribute=False):
    if not tag.startswith("{"):
        return tag
    uri, local = tag[1:].split("}", 1)
    if uri == XML_NS:
        return "xml:" + local
    prefix = prefixes.get(uri)
    if prefix is None or (attribute and prefix == ""):
        raise XmlUnsupported("no prefix for %s" % uri)
    return "%s:%s" % (prefix, local) if prefix else local


def serialize(part):
    """The part as UTF-8 bytes with its XML declaration."""
    prefixes = part.prefixes
    out = []

    def write(element, root=False):
        name = _name(element.tag, prefixes)
        attrs = []
        if root:
            for uri, prefix in prefixes.items():
                attrs.append(' xmlns%s="%s"' % (":" + prefix if prefix else "",
                                               _escape(uri, True)))
        for key, value in element.attrib.items():
            attrs.append(' %s="%s"' % (_name(key, prefixes, True), _escape(value, True)))
        out.append("<%s%s" % (name, "".join(attrs)))
        if len(element) or element.text:
            out.append(">")
            if element.text:
                out.append(_escape(element.text))
            for child in element:
                write(child)
                if child.tail:
                    out.append(_escape(child.tail))
            out.append("</%s>" % name)
        else:
            out.append("/>")

    write(part.root, True)
    return HEAD + "".join(out).encode("utf-8")
