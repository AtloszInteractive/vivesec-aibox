#!/usr/bin/env python3
"""The deck renderer: a presentation (.pptx) in, a PNG picture of each slide out.

    python3 server.py              serve (RENDER_HOST:RENDER_PORT)
    python3 server.py selftest     render a built-in one-slide deck, exit 0 when it gives one picture

The adapter sends the decks it wrote; the pictures are the previews a user sees before
the download and what the model looks at in the visual check. LibreOffice (headless,
a fresh profile per request) turns the deck into a PDF, poppler's pdftoppm the PDF
into one PNG per slide. Pure stdlib; it runs in its own container (Dockerfile) with
nothing but LibreOffice, poppler and fonts, read-only, published on the host's
loopback only, one deck at a time.

    GET  /health    {"ok": true, "busy": bool}
    POST /render    the .pptx as the body; X-Render-Width: the pictures' width in px
                    (RENDER_WIDTH, at most MAX_WIDTH) -> 200 {"pages": [base64 PNG, ..],
                    "count": n, "truncated": bool, "ms": t}; 400 not a presentation or
                    one that links outside itself, 413 too large, 503 busy (another deck
                    took longer than RENDER_WAIT), 504 LibreOffice took longer than
                    RENDER_TIMEOUT, 500 the conversion failed

A deck whose parts link outside the package (TargetMode="External": a linked picture,
a web address) is refused before LibreOffice sees it, so the renderer never fetches
anything. At most RENDER_MAX_PAGES slides are drawn ("truncated" says when there were
more).

Settings: RENDER_HOST (127.0.0.1), RENDER_PORT (8086), RENDER_TIMEOUT (seconds, 120),
RENDER_WAIT (seconds, 180), RENDER_MAX_MB (40), RENDER_MAX_PAGES (60), RENDER_WIDTH
(px, 1280), RENDER_SOFFICE (soffice), RENDER_PDFTOPPM (pdftoppm).
"""
import base64
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_WIDTH = 1920
MIN_WIDTH = 160
_EXTERNAL = re.compile(rb'TargetMode\s*=\s*["\']External["\']', re.I)


def _number(env, name, default, low, high, cast=int):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = cast(raw)
    except ValueError:
        print("[deck_render] %s=%r is not a number -> %s" % (name, raw, default), flush=True)
        return default
    if not low <= value <= high:
        print("[deck_render] %s=%r is not %s..%s -> %s" % (name, raw, low, high, default), flush=True)
        return default
    return value


def settings(env=None):
    env = os.environ if env is None else env
    return {
        "host": (env.get("RENDER_HOST") or "127.0.0.1").strip(),
        "port": _number(env, "RENDER_PORT", 8086, 1, 65535),
        "timeout": _number(env, "RENDER_TIMEOUT", 120.0, 5, 1800, float),
        "wait": _number(env, "RENDER_WAIT", 180.0, 0, 3600, float),
        "max_bytes": _number(env, "RENDER_MAX_MB", 40, 1, 500) * 1024 * 1024,
        "max_pages": _number(env, "RENDER_MAX_PAGES", 60, 1, 500),
        "width": _number(env, "RENDER_WIDTH", 1280, MIN_WIDTH, MAX_WIDTH),
        "soffice": (env.get("RENDER_SOFFICE") or "soffice").strip(),
        "pdftoppm": (env.get("RENDER_PDFTOPPM") or "pdftoppm").strip(),
    }


class RenderError(Exception):
    def __init__(self, status, reason):
        Exception.__init__(self, reason)
        self.status = status
        self.reason = reason


def check_deck(data, max_bytes):
    """Refuse what is not a self-contained presentation (RenderError 400/413)."""
    if len(data) > max_bytes:
        raise RenderError(413, "too_large")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            names = package.namelist()
            if "ppt/presentation.xml" not in names:
                raise RenderError(400, "not_a_presentation")
            for name in names:
                if name.endswith(".rels") and _EXTERNAL.search(package.read(name)):
                    raise RenderError(400, "external_link")
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, EOFError):
        raise RenderError(400, "not_a_presentation")


def _kill(process):
    try:
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        pass


def run_command(args, timeout):
    """Run `args` in a session of its own; on the timeout the whole group is killed
    (soffice starts soffice.bin). -> (returncode, stderr text)."""
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, start_new_session=True)
    try:
        _, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(process)
        process.communicate()
        raise RenderError(504, "timeout")
    return process.returncode, (err or b"").decode("utf-8", "replace")[-600:]


def _page_number(name):
    match = re.search(r"-(\d+)\.png$", name)
    return int(match.group(1)) if match else 0


def _file_url(path):
    path = os.path.abspath(path).replace("\\", "/")
    return "file://" + (path if path.startswith("/") else "/" + path)


def render(data, config, width=None, run=run_command):
    """The PNG bytes of each slide of the .pptx `data` -> (pages, truncated)."""
    check_deck(data, config["max_bytes"])
    width = max(MIN_WIDTH, min(int(width or config["width"]), MAX_WIDTH))
    deadline = time.monotonic() + config["timeout"]
    with tempfile.TemporaryDirectory(prefix="deck-") as tmp:
        source = os.path.join(tmp, "deck.pptx")
        with open(source, "wb") as handle:
            handle.write(data)
        code, err = run([config["soffice"], "-env:UserInstallation=" + _file_url(os.path.join(tmp, "profile")),
                         "--headless", "--norestore", "--nolockcheck", "--nodefault", "--nologo",
                         "--convert-to", "pdf", "--outdir", tmp, source], config["timeout"])
        pdf = os.path.join(tmp, "deck.pdf")
        if code or not os.path.isfile(pdf):
            print("[deck_render] soffice failed (%s): %s" % (code, err.strip()), flush=True)
            raise RenderError(500, "convert_failed")
        left = deadline - time.monotonic()
        if left <= 0:
            raise RenderError(504, "timeout")
        prefix = os.path.join(tmp, "page")
        code, err = run([config["pdftoppm"], "-png", "-scale-to-x", str(width), "-scale-to-y", "-1",
                         "-f", "1", "-l", str(config["max_pages"] + 1), pdf, prefix], left)
        names = sorted((name for name in os.listdir(tmp)
                        if name.startswith("page-") and name.endswith(".png")), key=_page_number)
        if code or not names:
            print("[deck_render] pdftoppm failed (%s): %s" % (code, err.strip()), flush=True)
            raise RenderError(500, "convert_failed")
        truncated = len(names) > config["max_pages"]
        pages = []
        for name in names[:config["max_pages"]]:
            with open(os.path.join(tmp, name), "rb") as handle:
                pages.append(handle.read())
        return pages, truncated


class Renderer:
    """One deck at a time: LibreOffice is heavy and the machine shares its memory with the GPU."""

    def __init__(self, config, run=run_command):
        self.config = config
        self.run = run
        self.lock = threading.Lock()

    def busy(self):
        if self.lock.acquire(blocking=False):
            self.lock.release()
            return False
        return True

    def __call__(self, data, width=None):
        if not self.lock.acquire(timeout=self.config["wait"]):
            raise RenderError(503, "busy")
        try:
            return render(data, self.config, width, self.run)
        finally:
            self.lock.release()


def make_handler(renderer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "deck-render"

        def log_message(self, fmt, *args):
            pass

        def _send(self, status, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?", 1)[0] == "/health":
                return self._send(200, {"ok": True, "busy": renderer.busy()})
            self._send(404, {"error": "not_found"})

        def do_POST(self):
            if self.path.split("?", 1)[0] != "/render":
                self.close_connection = True
                return self._send(404, {"error": "not_found"})
            try:
                length = int(self.headers.get("Content-Length") or "-1")
            except ValueError:
                length = -1
            if length < 0:
                self.close_connection = True
                return self._send(411, {"error": "length_required"})
            if length > renderer.config["max_bytes"]:
                self.close_connection = True
                return self._send(413, {"error": "too_large"})
            data = self.rfile.read(length)
            try:
                width = int(self.headers.get("X-Render-Width") or 0) or None
            except ValueError:
                width = None
            started = time.monotonic()
            try:
                pages, truncated = renderer(data, width)
            except RenderError as error:
                return self._send(error.status, {"error": error.reason})
            except Exception as error:  # noqa: BLE001 - a broken deck must not stop the service
                print("[deck_render] render failed: %s" % type(error).__name__, flush=True)
                return self._send(500, {"error": "convert_failed"})
            self._send(200, {"pages": [base64.b64encode(page).decode("ascii") for page in pages],
                             "count": len(pages), "truncated": truncated,
                             "ms": int((time.monotonic() - started) * 1000)})

    return Handler


# -- the self-test deck ------------------------------------------------------------------

_NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_PML = "application/vnd.openxmlformats-officedocument.presentationml."
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_TREE = ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
         '</p:nvGrpSpPr><p:grpSpPr/>%s</p:spTree></p:cSld>')


def _rels(items):
    return _HEAD + ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                    'relationships">%s</Relationships>' % "".join(
                        '<Relationship Id="%s" Type="%s%s" Target="%s"/>' % (rid, _REL, kind, target)
                        for rid, kind, target in items))


def _theme():
    solid = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    accents = "".join('<a:accent%d><a:srgbClr val="4472C4"/></a:accent%d>' % (n, n) for n in range(1, 7))
    font = '<a:latin typeface="Carlito"/><a:ea typeface=""/><a:cs typeface=""/>'
    return (_HEAD + '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="T">'
            '<a:themeElements><a:clrScheme name="T"><a:dk1><a:srgbClr val="000000"/></a:dk1>'
            '<a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1F1F1F"/></a:dk2>'
            '<a:lt2><a:srgbClr val="EEEEEE"/></a:lt2>' + accents +
            '<a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/>'
            '</a:folHlink></a:clrScheme><a:fontScheme name="T"><a:majorFont>' + font +
            '</a:majorFont><a:minorFont>' + font + '</a:minorFont></a:fontScheme>'
            '<a:fmtScheme name="T"><a:fillStyleLst>' + solid * 3 + '</a:fillStyleLst><a:lnStyleLst>' +
            '<a:ln><a:noFill/></a:ln>' * 3 + '</a:lnStyleLst><a:effectStyleLst>' +
            '<a:effectStyle><a:effectLst/></a:effectStyle>' * 3 + '</a:effectStyleLst>'
            '<a:bgFillStyleLst>' + solid * 3 + '</a:bgFillStyleLst></a:fmtScheme></a:themeElements>'
            '</a:theme>')


def probe_deck(text="\u00c1rv\u00edzt\u0171r\u0151 t\u00fck\u00f6rf\u00far\u00f3g\u00e9p 2026"):
    """A one-slide presentation of `text` (what selftest renders)."""
    box = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Text"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
           '<p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="7315200" cy="1371600"/></a:xfrm>'
           '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/>'
           '<a:lstStyle/><a:p><a:r><a:rPr lang="hu-HU" sz="3200"/><a:t>%s</a:t></a:r></a:p>'
           '</p:txBody></p:sp>' % text)
    color_map = ('<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
                 'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" '
                 'folHlink="folHlink"/>')
    parts = {
        "[Content_Types].xml": _HEAD + (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/ppt/presentation.xml" ContentType="%spresentation.main+xml"/>'
            '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="%sslideMaster+xml"/>'
            '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="%sslideLayout+xml"/>'
            '<Override PartName="/ppt/slides/slide1.xml" ContentType="%sslide+xml"/>'
            '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.theme+xml"/></Types>' % ((_PML,) * 4)),
        "_rels/.rels": _rels([("rId1", "officeDocument", "ppt/presentation.xml")]),
        "ppt/presentation.xml": _HEAD + (
            '<p:presentation %s><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/>'
            '</p:sldMasterIdLst><p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
            '<p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
            '</p:presentation>' % _NS),
        "ppt/_rels/presentation.xml.rels": _rels([
            ("rId1", "slideMaster", "slideMasters/slideMaster1.xml"),
            ("rId2", "slide", "slides/slide1.xml"), ("rId3", "theme", "theme/theme1.xml")]),
        "ppt/slideMasters/slideMaster1.xml": _HEAD + (
            '<p:sldMaster %s>%s%s<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/>'
            '</p:sldLayoutIdLst></p:sldMaster>' % (_NS, _TREE % "", color_map)),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels([
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("rId2", "theme", "../theme/theme1.xml")]),
        "ppt/slideLayouts/slideLayout1.xml": _HEAD + (
            '<p:sldLayout %s type="blank">%s<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            '</p:sldLayout>' % (_NS, _TREE % "")),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels([
            ("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]),
        "ppt/slides/slide1.xml": _HEAD + (
            '<p:sld %s>%s<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
            % (_NS, _TREE % box)),
        "ppt/slides/_rels/slide1.xml.rels": _rels([
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")]),
        "ppt/theme/theme1.xml": _theme(),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as package:
        for name, part in parts.items():
            package.writestr(name, part.encode("utf-8"))
    return buf.getvalue()


def selftest(config):
    try:
        pages, _ = render(probe_deck(), config, width=320)
    except RenderError as error:
        print("SELFTEST_FAILED %s" % error.reason, flush=True)
        return 1
    if len(pages) != 1 or not pages[0].startswith(b"\x89PNG"):
        print("SELFTEST_FAILED pages=%d" % len(pages), flush=True)
        return 1
    print("SELFTEST_OK %d bytes" % len(pages[0]), flush=True)
    return 0


def main(argv):
    config = settings()
    if argv[1:2] == ["selftest"]:
        return selftest(config)
    server = ThreadingHTTPServer((config["host"], config["port"]), make_handler(Renderer(config)))
    server.daemon_threads = True
    print("[deck_render] listening on %s:%d" % (config["host"], config["port"]), flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
