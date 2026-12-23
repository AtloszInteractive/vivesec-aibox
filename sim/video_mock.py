"""Loopback-only, disposable E71 adapter mock (not an authentication/ACL test).

Run from the repository root, choosing an unused port explicitly:
    python sim/video_mock.py --port 18771
    python sim/video_mock.py --port 18771 --samples "C:\\DEVELOPMENT\\GIT\\ViVESEC\\vivesec_iabox_app\\docs\\hu\\eszkozok\\video_e71\\mintak"
Set ADAPTER_URL=http://127.0.0.1:18771 for the UI's server-side proxy, then
restart the UI. The default room matches the demo proxy's default drive;
use --room to match a different configured drive. The proxy itself answers
demo-config. Samples are opened read-only in place, never copied. Uploads and
metadata exist only in this process's memory and disappear on exit (Ctrl-C).

Options: --video-off, --read-only, --state waiting|queued|analyzing|ready|failed,
--stale, --require-purpose any|case_ref|legal_basis|both, --poster JPEG,
--reason REASON (including not_a_video, no_video_stream, too_long,
too_many_pixels, timeout, crashed, no_space, internal), --transcript
off|pending|none|ready|failed, --summary-state none|running|ready|failed,
--no-auto-progress, and repeatable --error ROUTE=CODE. ROUTE is a
store or video route, e.g. video/search=too_many_videos,
video/search=query_not_allowed, video/get=video_unavailable,
video/transcript=not_ready, video/retry=not_failed, store/upload=too_large.
Errors apply until restart. A failed video can otherwise be retried; queued and
analyzing videos become ready after polling; summaries transition on polling.
Use --help for limits and document extension options.

For --require-purpose any, POST /api/v1/ui/video/search without a purpose gives
428; add either "case_ref" or "legal_basis" to the JSON. For case_ref or
legal_basis require that field; for both provide both. case_mode "existing"
requires case_ref, and "new" is refused because the mock has no numbering.
Image URLs are /api/v1/ui/video/<id>/thumb/<thumb>; stream URLs end in /stream.

    python sim/video_mock.py --self-test
The self-test binds an ephemeral loopback port, sends isolated local HTTP
requests, and shuts down its server. The mock intentionally does not implement
real identity, ACLs, malware scanning, media analysis, or semantic search.
Do not expose it to untrusted clients or use it as a product security model.
"""

import argparse
import base64
import hashlib
import io
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import unicodedata
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PREFIX = "/api/v1/ui/"
VIDEO_EXTS = (".mov", ".mp4", ".webm")
DOC_EXTS = (".pdf", ".txt", ".md", ".docx", ".xlsx", ".pptx")
MAX_BYTES = 200 * 1024 * 1024
MAX_JSON = 1024 * 1024
ID_RE = re.compile(r"^[0-9a-f]{32}$")
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
TIME_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?$")
TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
SEGMENTS = [
    {"start": 1.0, "end": 5.0, "text": "Egy ember belép a kapun."},
    {"start": 8.0, "end": 12.0, "text": "Egy jármű elhalad az úton."},
]
LABELS = [
    {"label": name, "max_at_once": count, "spans": spans}
    for name, count, spans in [
        ("person", 3, [[0, 1], [2, 3], [4, 5], [6, 8], [9, 10], [11, 13], [14, 16], [17, 19]]),
        ("car", 2, [[1, 3], [4, 6], [8, 10], [11, 13], [15, 17], [18, 19]]),
        ("bicycle", 1, [[1, 2], [3, 5], [7, 9], [10, 12], [14, 17]]),
        ("truck", 1, [[0, 2], [4, 5], [7, 8], [11, 13], [15, 19]]),
        ("bus", 1, [[1, 2], [4, 7], [8, 9], [12, 14], [15, 16]]),
        ("dog", 2, [[1, 2], [3, 4], [6, 7], [9, 12]]),
        ("backpack", 2, [[2, 3], [4, 5], [8, 10], [11, 15]]),
        ("handbag", 1, [[3, 4], [5, 6], [9, 10], [13, 16]]),
        ("motorcycle", 1, [[0, 2], [5, 7], [10, 12]]),
        ("suitcase", 1, [[2, 4], [9, 11], [14, 16]]),
    ]
]


def placeholder_jpeg():
    """A visible, block-letter NO PREVIEW grayscale JPEG, generated with stdlib."""
    glyphs = {
        "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
        "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
        "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
        "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
        "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
        "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
        "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
        "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
        " ": ("00000",) * 7,
    }
    rows = ["0" + "0".join(glyphs[c][y] for c in "NO PREVIEW") + "0000" for y in range(7)]
    bits = ""
    previous = 0
    for y in range(16):
        for x in range(64):
            lit = 4 <= y < 11 and x < len(rows[y - 4]) and rows[y - 4][x] == "1"
            dc = (220 if lit else 48) - 128
            diff = dc - previous
            previous = dc
            category = abs(diff).bit_length()
            bits += format(category, "04b")
            if category:
                bits += format(diff if diff > 0 else diff + (1 << category) - 1,
                               "0%db" % category)
            bits += "0"  # AC end-of-block
    bits += "1" * (-len(bits) % 8)
    encoded = bytearray()
    for i in range(0, len(bits), 8):
        byte = int(bits[i:i + 8], 2)
        encoded.append(byte)
        if byte == 255:
            encoded.append(0)
    return (bytes.fromhex("ffd8 ffdb 0043 00") + bytes([8] * 64)
            + bytes.fromhex("ffc0 000b 08 0080 0200 01 01 11 00")
            + bytes.fromhex("ffc4 001f 00") + bytes([0, 0, 0, 12] + [0] * 12) + bytes(range(12))
            + bytes.fromhex("ffc4 0014 10") + bytes([1] + [0] * 15) + b"\x00"
            + bytes.fromhex("ffda 0008 01 01 00 00 3f 00") + encoded
            + bytes.fromhex("ffd9"))


JPEG = placeholder_jpeg()
ERROR_STATUS = {
    "invalid_request": 400, "invalid_path": 400, "room_root": 400,
    "not_allowed": 403, "not-found": 404, "not_found": 404,
    "exists": 409, "pending": 409, "not_ready": 409, "not_failed": 409,
    "too_many_videos": 409, "too_large": 413, "type_not_allowed": 415,
    "query_not_allowed": 422, "purpose_required": 428, "video_unavailable": 503,
}
# This is illustrative, not the product's complete Article 9 policy.
BLOCKED = re.compile(
    r"\b(?:muslim|jewish|christian|religion|race|ethnicity|disabled|"
    r"political opinion|sexual orientation|zsidó|muszlim|vallás|etnikai|"
    r"fogyatékos|seksuel orientering|religion|behinderung|herkunft)\b", re.I
)


def canonical(path):
    if not isinstance(path, str) or not path.startswith("/") or "\\" in path:
        raise ValueError("invalid_path")
    parts = path.split("/")[1:]
    if not parts or any(not p or p in (".", "..") or p.startswith(".")
                        or any(ord(c) < 32 or ord(c) == 127 for c in p)
                        for p in parts):
        raise ValueError("invalid_path")
    return "/" + "/".join(parts)


def under(path, folder):
    return path == folder or path.startswith(folder + "/")


class Mock:
    def __init__(self, args):
        self.args = args
        self.room = canonical(args.room.rstrip("/"))
        self.lock = threading.RLock()
        self.files = {}  # path -> {bytes or sample path, video, ...}
        self.uploads = []
        self.dirs = {self.room}
        self.errors = dict(args.error)
        self.ffmpeg = shutil.which("ffmpeg")
        self.poster = None
        if args.poster:
            self.poster = Path(args.poster)
            if not self.poster.is_file():
                raise ValueError("poster must be an existing JPEG file")
            if not self.read_poster(self.poster):
                raise ValueError("poster must be a JPEG file of at most 5 MiB")
        if args.samples:
            root = Path(args.samples)
            if not root.is_dir():
                raise ValueError("samples must be an existing directory")
            for sample in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
                # Do not follow symlinks out of the selected sample directory.
                if sample.is_symlink() or not sample.is_file() or sample.suffix.lower() not in VIDEO_EXTS:
                    continue
                try:
                    path = canonical(self.room + "/" + sample.name)
                except ValueError:
                    continue
                stat = sample.stat()
                self.files[path] = self.make_file(path, stat.st_size, int(stat.st_mtime * 1000),
                                                  sample=sample)

    def make_file(self, path, size, modified, data=None, sample=None):
        video = None
        if path.lower().endswith(VIDEO_EXTS) and not self.args.video_off:
            state = self.args.state
            video = {
                "id": uuid.uuid4().hex, "path": path, "name": path.rsplit("/", 1)[-1],
                "size": size, "modified": modified, "state": state,
                "progress": {"waiting": 0, "queued": 0, "analyzing": 40,
                             "ready": 100, "failed": 40}[state],
                "reason": self.args.reason if state == "failed" else None,
                "stale": self.args.stale,
                "seconds": 20.0, "transcript": self.args.transcript,
                "language": "hu", "camera": "", "recorded_at": None,
                "labels": LABELS,
            }
        return {"data": data, "sample": sample, "size": size, "modified": modified,
                "video": video, "polls": 0, "summary": self.args.summary_state,
                "summary_polls": 0, "thumbs": {}}

    @staticmethod
    def read_poster(path):
        try:
            with path.open("rb") as source:
                data = source.read(5 * 1024 * 1024 + 1)
            return data if len(data) <= 5 * 1024 * 1024 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9") else None
        except OSError:
            return None

    def thumbnail(self, f, at):
        if at in f["thumbs"]:
            return f["thumbs"][at]
        data = None
        if self.ffmpeg:
            try:
                source = str(f["sample"]) if f["sample"] else "pipe:0"
                result = subprocess.run(
                    [self.ffmpeg, "-nostdin", "-v", "error", "-i", source,
                     "-ss", str(at), "-frames:v", "1", "-vf", "scale=320:-2",
                     "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                    input=None if f["sample"] else f["data"], stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, timeout=8, check=False)
                if result.returncode == 0 and result.stdout.startswith(b"\xff\xd8\xff"):
                    data = result.stdout
            except (OSError, subprocess.SubprocessError):
                pass
        if not data and self.poster:
            data = self.read_poster(self.poster)
        if not data and f["sample"]:
            for suffix in (".jpg", ".jpeg"):
                poster = f["sample"].with_suffix(suffix)
                if not poster.is_symlink():
                    data = self.read_poster(poster)
                if data:
                    break
        f["thumbs"][at] = data or JPEG
        return f["thumbs"][at]

    def video(self, ident):
        if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
            return None
        return next((f for f in self.files.values()
                     if f["video"] and f["video"]["id"] == ident), None)

    def tick(self, f):
        v = f["video"]
        if not self.args.no_auto_progress and v["state"] in ("waiting", "queued", "analyzing"):
            f["polls"] += 1
            if f["polls"] >= 3:
                v.update(state="ready", progress=100, reason=None)
            elif f["polls"] >= 2:
                v.update(state="analyzing", progress=60)
            elif v["state"] in ("waiting", "queued"):
                v.update(state="queued", progress=10)

    def folders_for(self, path):
        parent = path.rsplit("/", 1)[0]
        while under(parent, self.room):
            self.dirs.add(parent)
            if parent == self.room:
                break
            parent = parent.rsplit("/", 1)[0]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, port, mock):
        super().__init__(("127.0.0.1", port), Handler)
        self.mock = mock


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Do not log paths, names, queries or transcript text.
        pass

    def send_data(self, status, data, content_type="application/json; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if self.close_connection:
            self.send_header("Connection", "close")
        for key, value in (headers or {}).items():
            self.send_header(key, str(value))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def json(self, status, value):
        self.send_data(status, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def error(self, code, status=None):
        self.json(status or ERROR_STATUS.get(code, 400), {"ok": False, "error": code})

    def read_body(self, limit):
        transfer = self.headers.get("Transfer-Encoding", "").strip().lower()
        if transfer:
            if transfer != "chunked" or self.headers.get("Content-Length") is not None:
                self.close_connection = True
                raise ValueError("invalid_request")
            chunks, total = [], 0
            while True:
                line = self.rfile.readline(8193)
                if len(line) > 8192 or not line.endswith(b"\r\n"):
                    raise ValueError("invalid_request")
                size_text = line[:-2].split(b";", 1)[0]
                if not re.fullmatch(rb"[0-9a-fA-F]{1,16}", size_text):
                    raise ValueError("invalid_request")
                size = int(size_text, 16)
                if not size:
                    # Ignore bounded trailers, not an unbounded line or body.
                    trailer_size = 0
                    while True:
                        trailer = self.rfile.readline(8193)
                        trailer_size += len(trailer)
                        if not trailer.endswith(b"\r\n") or trailer_size > 8192:
                            raise ValueError("invalid_request")
                        if trailer == b"\r\n":
                            return b"".join(chunks)
                total += size
                if total > limit:
                    self.close_connection = True
                    raise ValueError("too_large")
                data = self.rfile.read(size)
                if len(data) != size or self.rfile.read(2) != b"\r\n":
                    raise ValueError("invalid_request")
                chunks.append(data)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid_request")
        if size < 0:
            raise ValueError("invalid_request")
        if size > limit:
            self.close_connection = True
            raise ValueError("too_large")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("invalid_request")
        return data

    def body_json(self):
        try:
            value = json.loads(self.read_body(MAX_JSON))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("invalid_request")
        if not isinstance(value, dict):
            raise ValueError("invalid_request")
        return value

    def route(self):
        return urllib.parse.urlsplit(self.path).path.removeprefix(PREFIX)

    def forced(self, route):
        code = self.server.mock.errors.get(route)
        if code:
            self.error(code)
            return True
        return False

    def checked_path(self, path):
        path = canonical(path.rstrip("/") if isinstance(path, str) else path)
        if not under(path, self.server.mock.room):
            raise PermissionError
        return path

    def do_GET(self):
        try:
            self.get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self.close_connection = True

    def get(self):
        m = self.server.mock
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/api/v1/status", "/api/v1/ui/status"):
            return self.json(200, self.status_payload())
        route = self.route()
        if not self.path.startswith(PREFIX):
            return self.error("not-found")
        if route.startswith("video/") and m.args.video_off:
            return self.error("not-found")
        if self.forced(route) or (route.startswith("video/") and
                                  re.fullmatch(r"video/[^/]+/(?:stream|thumb/\d+)", route)
                                  and self.forced("video/" + ("stream" if route.endswith("/stream") else "thumb"))):
            return
        with m.lock:
            if route == "demo-config":
                return self.json(200, {"drive": m.room + "/", "driveRoot": m.room.rsplit("/", 1)[0],
                                       "picker": False})
            if route == "store/info":
                return self.json(200, {
                    "ok": True, "writable": not m.args.read_only, "max_bytes": MAX_BYTES,
                    "extensions": list(DOC_EXTS) + m.args.extra_extension,
                    "scan": "off", "scanner": None, "rooms": [m.room],
                    "video": None if m.args.video_off else {
                        "max_bytes": m.args.max_bytes, "max_seconds": m.args.max_seconds,
                        "extensions": list(VIDEO_EXTS), "transcript": m.args.transcript != "off"},
                })
            if route == "store/uploads":
                return self.json(200, {"ok": True, "uploads": list(reversed(m.uploads))})
            match = re.fullmatch(r"video/([^/]+)/(stream|thumb/(\d+))", route)
            if not match:
                return self.error("not-found")
            f = m.video(match.group(1))
            if not f:
                return self.error("not-found")
            if match.group(2).startswith("thumb/"):
                if f["video"]["state"] != "ready" or int(match.group(3)) >= 20:
                    return self.error("not-found")
                return self.send_data(200, m.thumbnail(f, int(match.group(3))), "image/jpeg",
                                      {"X-Content-Type-Options": "nosniff",
                                       "Cache-Control": "private, no-store"})
        self.stream(f)

    def stream(self, f):
        # Open the sample before sending headers, and retain the handle for the
        # whole response. Uploads remain in memory; samples are never copied.
        try:
            source = open(f["sample"], "rb") if f["sample"] else io.BytesIO(f["data"])
            with source:
                source.seek(0, 2)
                size = source.tell()
                start, end, status = 0, size - 1, 200
                range_header = self.headers.get("Range", "")
                match = RANGE_RE.fullmatch(range_header) if len(range_header) <= 256 else None
                headers = {"Accept-Ranges": "bytes", "X-Content-Type-Options": "nosniff",
                           "Cache-Control": "private, no-store"}
                if match and (match.group(1) or match.group(2)):
                    a, b = match.groups()
                    if a:
                        start = int(a)
                        end = min(int(b), size - 1) if b else size - 1
                    else:
                        count = int(b)
                        start, end = max(0, size - count), size - 1
                    if not size or start >= size or end < start:
                        headers["Content-Range"] = "bytes */%d" % size
                        return self.send_data(416, b"", TYPES[Path(f["video"]["path"]).suffix.lower()], headers)
                    status = 206
                    headers["Content-Range"] = "bytes %d-%d/%d" % (start, end, size)
                length = max(0, end - start + 1)
                self.send_response(status)
                self.send_header("Content-Type", TYPES[Path(f["video"]["path"]).suffix.lower()])
                self.send_header("Content-Length", str(length))
                for key, value in headers.items():
                    self.send_header(key, str(value))
                self.end_headers()
                source.seek(start)
                while length:
                    chunk = source.read(min(length, 65536))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    length -= len(chunk)
        except FileNotFoundError:
            self.error("not-found")

    def do_POST(self):
        try:
            self.post()
        except ValueError as exc:
            self.close_connection = True
            self.error(str(exc) if str(exc) in ERROR_STATUS else "invalid_request")
        except PermissionError:
            self.close_connection = True
            self.error("path outside the request scope", 403)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def post(self):
        m = self.server.mock
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/api/v1/status", "/api/v1/ui/status"):
            self.body_json()
            return self.json(200, self.status_payload())
        route = self.route()
        if not self.path.startswith(PREFIX):
            self.close_connection = True
            return self.error("not-found")
        if route.startswith("video/") and m.args.video_off:
            self.close_connection = True
            return self.error("not-found")
        if route in m.errors:
            self.read_body(max(MAX_JSON, MAX_BYTES, m.args.max_bytes))
            return self.forced(route)
        if route == "store/upload":
            return self.upload()
        body = self.body_json()
        with m.lock:
            if route == "file":
                # The document endpoint never serves a video original.
                return self.error("not-found")
            if route == "store/list":
                path = self.checked_path(body.get("path"))
                if path not in m.dirs:
                    return self.error("not-found")
                entries = []
                for directory in sorted(m.dirs):
                    if directory != path and directory.rsplit("/", 1)[0] == path:
                        entries.append({"path": directory, "name": directory.rsplit("/", 1)[-1],
                                        "file": False, "size": None, "modified": None,
                                        "stored": True, "indexed": False})
                for name, f in sorted(m.files.items()):
                    if name.rsplit("/", 1)[0] == path:
                        entries.append({"path": name, "name": name.rsplit("/", 1)[-1],
                                        "file": True, "size": f["size"], "modified": f["modified"],
                                        "stored": True, "indexed": False})
                return self.json(200, {"ok": True, "path": path, "room": m.room,
                                       "writable": not m.args.read_only, "entries": entries})
            if route == "store/uploads/dismiss":
                before = len(m.uploads)
                m.uploads[:] = [u for u in m.uploads if u["id"] != body.get("id")]
                return self.json(200, {"ok": True}) if len(m.uploads) != before else self.error("not-found")
            if route in ("store/delete", "store/mkdir"):
                if m.args.read_only:
                    return self.error("not_allowed")
                path = self.checked_path(body.get("path"))
                if route == "store/mkdir":
                    if path in m.files:
                        return self.error("exists")
                    old = set(m.dirs)
                    m.folders_for(path + "/x")
                    return self.json(200, {"ok": True, "created": sorted(m.dirs - old)})
                if path == m.room:
                    return self.error("room_root")
                if path not in m.files and path not in m.dirs:
                    return self.error("not-found")
                m.files = {p: f for p, f in m.files.items() if not under(p, path)}
                m.dirs = {p for p in m.dirs if not under(p, path)}
                return self.json(200, {"ok": True})
            if route == "video/list":
                path = self.checked_path(body["path"]) if body.get("path") else m.room
                matching = [f for p, f in m.files.items() if f["video"] and under(p, path)]
                videos = [f["video"].copy() for f in matching]
                for f in matching:
                    m.tick(f)
                videos.sort(key=lambda v: (-v["modified"], v["path"]))
                return self.json(200, {"ok": True, "videos": videos})
            if route == "video/search":
                return self.search(body)
            if route in ("video/get", "video/meta", "video/retry", "video/transcript", "video/summary"):
                f = m.video(body.get("id"))
                if not f:
                    return self.error("not-found")
                return self.video_post(route, body, f)
            return self.error("not-found")

    def status_payload(self):
        rule = self.server.mock.args.require_purpose
        fields = [f for f in ("case_ref", "legal_basis") if rule in ("any", "both", f)]
        return {"ok": True, "ui_ready": True, "fs_ready": True, "storage_locked": False,
                "features": ["basic"], "voice": {"stt": False, "tts": False},
                "app": {"mode": "workspace", "graph": False,
                        "purpose": {"mode": "required" if rule else "off",
                                    "fields": fields or ["case_ref", "legal_basis"],
                                    "require": "any" if rule in (None, "any") else "all",
                                    "legal_bases": [], "case_ref_pattern": None,
                                    "case_ref_example": None, "case_numbering": False}}}

    def upload(self):
        m = self.server.mock
        if m.args.read_only:
            self.close_connection = True
            return self.error("not_allowed")
        json_form = self.headers.get("Content-Type", "").split(";")[0].strip().lower() == "application/json"
        if json_form:
            body = self.body_json()
            path = self.checked_path(body.get("path"))
            if path.lower().endswith(VIDEO_EXTS) and not m.args.video_off:
                return self.error("type_not_allowed")
            try:
                data = base64.b64decode(body["content_b64"], validate=True)
            except KeyError:
                raise ValueError("invalid_request")
            except (ValueError, TypeError):
                raise ValueError("invalid_request")
            overwrite = body.get("overwrite") is True
        else:
            path = self.checked_path(urllib.parse.unquote(self.headers.get("X-Store-Path", "")))
            limit = m.args.max_bytes if path.lower().endswith(VIDEO_EXTS) and not m.args.video_off else MAX_BYTES
            data = self.read_body(limit)
            overwrite = self.headers.get("X-Store-Overwrite") == "1"
        ext = Path(path).suffix.lower()
        is_video = ext in VIDEO_EXTS and not m.args.video_off
        if not is_video and ext not in DOC_EXTS + tuple(m.args.extra_extension):
            return self.error("type_not_allowed")
        if len(data) > (m.args.max_bytes if is_video else MAX_BYTES):
            return self.error("too_large")
        with m.lock:
            if path in m.dirs:
                return self.error("exists")
            if path in m.files and not overwrite:
                return self.error("exists")
            parent = path.rsplit("/", 1)[0]
            while under(parent, m.room):
                if parent in m.files:
                    return self.error("parent_is_file", 409)
                if parent == m.room:
                    break
                parent = parent.rsplit("/", 1)[0]
            now = int(time.time() * 1000)
            m.folders_for(path)
            m.files[path] = m.make_file(path, len(data), now, data=data)
            record = {"id": uuid.uuid4().hex, "path": path, "size": len(data),
                      "sha256": hashlib.sha256(data).hexdigest(), "status": "stored",
                      "scan": "off", "signature": None, "reason": "video" if is_video else "unsupported_type",
                      "chunks": None, "created": now, "updated": now}
            m.uploads.append(record)
            self.json(202, {"ok": True, "upload": record})

    def video_post(self, route, body, f):
        m = self.server.mock
        v = f["video"]
        if route == "video/get":
            m.tick(f)
            return self.json(200, {"ok": True, "video": v})
        if route in ("video/meta", "video/retry") and m.args.read_only:
            return self.error("not_allowed")
        if route == "video/meta":
            camera, recorded = body.get("camera"), body.get("recorded_at")
            if not isinstance(camera, str) or len(camera) > 100 or any(unicodedata.category(c) == "Cc" for c in camera):
                return self.error("invalid_request")
            if recorded is not None:
                if not isinstance(recorded, str) or not TIME_RE.fullmatch(recorded):
                    return self.error("invalid_request")
                try:
                    datetime.fromisoformat(recorded)
                except ValueError:
                    return self.error("invalid_request")
            v.update(camera=camera, recorded_at=recorded)
            return self.json(200, {"ok": True, "video": v})
        if route == "video/retry":
            if v["state"] != "failed" and not v["stale"]:
                return self.error("not_failed")
            v.update(state="queued", progress=0, reason=None, stale=False)
            f["polls"] = 0
            return self.json(200, {"ok": True, "video": v})
        if v["state"] != "ready" or v["transcript"] not in ("ready", "none"):
            return self.error("not_ready")
        segments = SEGMENTS if v["transcript"] == "ready" else []
        if route == "video/transcript":
            return self.json(200, {"ok": True, "language": "hu", "segments": segments})
        if not segments:
            return self.error("not_ready")
        if "start" in body and not isinstance(body["start"], bool):
            return self.error("invalid_request")
        if body.get("start") and f["summary"] in ("none", "failed"):
            f["summary"] = "running"
            f["summary_polls"] = 0
        elif f["summary"] == "running" and not m.args.no_auto_progress:
            f["summary_polls"] += 1
            if f["summary_polls"] >= 2:
                f["summary"] = "ready"
        ready = f["summary"] == "ready"
        return self.json(200, {"ok": True, "state": f["summary"],
                               "text": "Egy ember és egy jármű látható." if ready else "",
                               "points": [{"at": s["start"], "text": s["text"]} for s in segments] if ready else [],
                               "language": "hu"})

    def search(self, body):
        m = self.server.mock
        rule = m.args.require_purpose
        purpose = self.status_payload()["app"]["purpose"]
        mode = body.get("case_mode")
        if mode not in (None, "", "new", "existing"):
            return self.json(400, {"ok": False, "error": "case_mode_invalid"})
        if rule:
            offered = purpose["fields"]
            values = {key: " ".join(str(body.get(key) or "").split()) for key in offered}
            if "case_ref" in offered and mode == "new":
                return self.json(400, {"ok": False, "error": "case_numbering_off", "purpose": purpose})
            if "case_ref" in offered and mode == "existing" and not values["case_ref"]:
                return self.json(400, {"ok": False, "error": "purpose_invalid",
                                       "reason": "case_ref_empty", "field": "case_ref", "purpose": purpose})
            for key, limit in (("case_ref", 64), ("legal_basis", 200)):
                value = values.get(key, "")
                if len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
                    reason = key + ("_too_long" if len(value) > limit else "_control")
                    return self.json(400, {"ok": False, "error": "purpose_invalid",
                                           "reason": reason, "field": key, "purpose": purpose})
            complete = any(values.values()) if rule == "any" else all(values.values())
            if not complete:
                return self.json(428, {"ok": False, "error": "purpose_required",
                                       "purpose": purpose})
        query = body.get("query")
        sources = body.get("sources", ["image", "speech"])
        top = body.get("top", 20)
        ids = body.get("ids")
        if (not isinstance(query, str) or not 1 <= len(query.strip()) <= 300
                or not isinstance(sources, list) or not sources
                or any(not isinstance(s, str) or s not in ("image", "speech") for s in sources)
                or len(set(sources)) != len(sources)
                or type(top) is not int or not 1 <= top <= 50
                or (ids is not None and (not isinstance(ids, list) or
                                         any(not isinstance(i, str) for i in ids)))):
            return self.error("invalid_request")
        path = self.checked_path(body["path"]) if body.get("path") else m.room
        if BLOCKED.search(query):
            return self.error("query_not_allowed")
        selected = [f for p, f in m.files.items() if f["video"] and under(p, path)
                    and (ids is None or f["video"]["id"] in ids)]
        if len(selected) > 5000:
            return self.error("too_many_videos")
        selected.sort(key=lambda f: f["video"]["path"])
        ready = [f for f in selected if f["video"]["state"] == "ready" and not f["video"]["stale"]]
        images, speech = [], []
        for index, f in enumerate(ready):
            v = f["video"]
            common = {k: v[k] for k in ("id", "path", "name", "camera", "recorded_at")}
            if "image" in sources:
                for rank, (start, end, at) in enumerate(((1.0, 5.0, 2),
                                                          (7.0, 11.0, 9),
                                                          (14.0, 19.0, 16))):
                    score = 0.9 - index * 0.0001 - rank * 0.00001
                    images.append(dict(common, start=start, end=end, at=float(at), score=score, thumb=at))
            if "speech" in sources and v["transcript"] == "ready":
                speech.extend(dict(common, **segment) for segment in SEGMENTS)
        images.sort(key=lambda hit: -hit["score"])
        return self.json(200, {"ok": True, "image": images[:top], "speech": speech[:top],
                               "searched": len(ready), "not_ready": len(selected) - len(ready)})


def error_option(value):
    route, sep, code = value.partition("=")
    if not sep or not re.fullmatch(r"(?:video|store)/[a-z_/]+", route) or code not in ERROR_STATUS:
        raise argparse.ArgumentTypeError("expected ROUTE=CODE, e.g. video/search=too_many_videos")
    return route, code


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, help="required unused loopback port, 1-65535")
    p.add_argument("--room", default="/storage/drives/finance")
    p.add_argument("--samples", help="read-only directory of sample videos")
    p.add_argument("--poster", help="fallback JPEG; otherwise try a same-name .jpg/.jpeg next to a sample")
    p.add_argument("--video-off", action="store_true")
    p.add_argument("--read-only", action="store_true")
    p.add_argument("--state", choices=("waiting", "queued", "analyzing", "ready", "failed"), default="ready")
    p.add_argument("--stale", action="store_true", help="mark videos stale (playable but not searchable until retry)")
    p.add_argument("--require-purpose", choices=("any", "case_ref", "legal_basis", "both"),
                   help="require the chosen purpose field(s) on video searches; default off")
    p.add_argument("--reason", choices=("not_a_video", "no_video_stream", "too_long", "too_many_pixels",
                                        "timeout", "crashed", "no_space", "internal"), default="not_a_video")
    p.add_argument("--transcript", choices=("off", "pending", "none", "ready", "failed"), default="ready")
    p.add_argument("--summary-state", choices=("none", "running", "ready", "failed"), default="none")
    p.add_argument("--no-auto-progress", action="store_true", help="keep waiting/analysis and summary states fixed")
    p.add_argument("--max-bytes", type=positive, default=MAX_BYTES)
    p.add_argument("--max-seconds", type=positive, default=600)
    p.add_argument("--extra-extension", action="append", default=[], metavar=".EXT",
                   help="allow ordinary stored files with this extension, including when video is off")
    p.add_argument("--error", action="append", type=error_option, default=[])
    p.add_argument("--self-test", action="store_true")
    return p


def self_test():
    import http.client
    import tempfile

    args = parser().parse_args([])
    server = Server(0, Mock(args))
    server.mock.ffmpeg = None  # deterministic even on machines with ffmpeg
    stale_mock = Mock(parser().parse_args(["--stale"]))
    assert stale_mock.make_file(stale_mock.room + "/x.mp4", 1, 0, data=b"x")["video"]["stale"]
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)

    def request(method, route, body=None, headers=None):
        headers = dict(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, PREFIX + route, body, headers)
        response = conn.getresponse()
        data = response.read()
        return response.status, dict(response.getheaders()), data

    def post(route, body):
        status, _, data = request("POST", route, body)
        return status, json.loads(data)

    try:
        conn.request("POST", "/api/v1/status", "{}", {"Content-Type": "application/json"})
        response = conn.getresponse()
        assert response.status == 200 and json.loads(response.read())["ui_ready"]
        status, _, raw = request("GET", "demo-config")
        assert status == 200 and json.loads(raw)["drive"].rstrip("/") == args.room
        status, _, raw = request("GET", "store/info")
        assert status == 200 and json.loads(raw)["video"]
        conn.request("POST", PREFIX + "store/upload", iter([b"01234", b"56789"]),
                     {"X-Store-Path": args.room + "/test.mp4"}, encode_chunked=True)
        response = conn.getresponse()
        status, raw = response.status, response.read()
        assert status == 202 and json.loads(raw)["upload"]["reason"] == "video"
        status, result = post("video/list", {"path": args.room})
        assert status == 200 and len(result["videos"]) == 1
        assert result["videos"][0]["stale"] is False
        assert len(result["videos"][0]["labels"]) == 10
        assert all(len(label["spans"]) > 1 for label in result["videos"][0]["labels"])
        ident = result["videos"][0]["id"]
        assert post("file", {"path": args.room + "/test.mp4"}) == (404, {"ok": False, "error": "not-found"})
        assert request("GET", "file?path=" + urllib.parse.quote(args.room + "/test.mp4"))[0] == 404
        url = "video/" + ident + "/stream"
        status, headers, raw = request("GET", url)
        assert status == 200 and raw == b"0123456789"
        status, headers, raw = request("GET", url, headers={"Range": "bytes=2-4"})
        assert status == 206 and raw == b"234" and headers["Content-Range"] == "bytes 2-4/10"
        status, headers, raw = request("GET", url, headers={"Range": "bytes=20-"})
        assert status == 416 and headers["Content-Range"] == "bytes */10"
        status, headers, raw = request("GET", url, headers={"Range": "bytes=-3"})
        assert status == 206 and raw == b"789"
        status, _, raw = request("GET", url, headers={"Range": "bytes=0-1,4-5"})
        assert status == 200 and raw == b"0123456789"
        status, headers, raw = request("GET", "video/" + ident + "/thumb/1")
        assert status == 200 and headers["Content-Type"] == "image/jpeg" and raw == JPEG
        assert raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9") and len(raw) > 100
        with tempfile.TemporaryDirectory() as directory:
            poster = Path(directory) / "poster.jpg"
            poster_data = JPEG[:2] + bytes.fromhex("fffe00066d6f636b") + JPEG[2:]
            poster.write_bytes(poster_data)
            server.mock.poster = poster
            assert request("GET", "video/" + ident + "/thumb/2")[2] == poster_data
            server.mock.poster = None
        assert post("video/meta", {"id": ident, "camera": "Kapu 1",
                                   "recorded_at": "2026-12-22T14:30:00"})[1]["video"]["camera"] == "Kapu 1"
        assert post("video/meta", {"id": ident, "camera": "\n", "recorded_at": None})[0] == 400
        assert post("video/transcript", {"id": ident})[0] == 200
        result = post("video/search", {"query": "kapu"})[1]
        assert len({hit["at"] for hit in result["image"]}) == 3
        assert len({hit["start"] for hit in result["speech"]}) == 2
        assert all(hit["thumb"] == hit["at"] for hit in result["image"])
        assert not post("video/search", {"query": "kapu", "ids": []})[1]["image"]
        for rule, valid in (("any", {"legal_basis": "test"}),
                            ("case_ref", {"case_ref": "case-1"}),
                            ("legal_basis", {"legal_basis": "test"}),
                            ("both", {"case_ref": "case-1", "legal_basis": "test"})):
            args.require_purpose = rule
            status, result = post("video/search", {"query": "kapu"})
            assert status == 428 and result["error"] == "purpose_required"
            assert result["purpose"]["mode"] == "required"
            assert post("video/search", dict(query="kapu", **valid))[0] == 200
        assert post("video/search", {"query": "kapu", "case_mode": "new"})[1]["error"] == "case_numbering_off"
        assert post("video/search", {"query": "kapu", "case_mode": "existing"})[1]["reason"] == "case_ref_empty"
        args.require_purpose = None
        assert post("video/retry", {"id": ident})[0] == 409
        assert post("video/summary", {"id": ident, "start": True})[1]["state"] == "running"
        assert post("video/summary", {"id": ident})[1]["state"] == "running"
        assert post("video/summary", {"id": ident})[1]["state"] == "ready"
        server.mock.video(ident)["video"]["stale"] = True
        result = post("video/search", {"query": "kapu"})[1]
        assert result["searched"] == 0 and result["not_ready"] == 1 and not result["image"]
        assert request("GET", url)[0] == 200
        retried = post("video/retry", {"id": ident})[1]["video"]
        assert retried["state"] == "queued" and retried["stale"] is False
        for _ in range(3):
            post("video/get", {"id": ident})
        assert post("video/search", {"query": "kapu"})[1]["searched"] == 1
        assert post("store/delete", {"path": args.room + "/test.mp4"})[0] == 200
        assert post("video/get", {"id": ident})[0] == 404
        server.mock.errors["video/search"] = "too_many_videos"
        assert post("video/search", {"query": "kapu"})[0] == 409
        server.mock.args.video_off = True
        assert json.loads(request("GET", "store/info")[2])["video"] is None
        assert post("video/list", {})[0] == 404
        print("Self-test passed.")
    finally:
        conn.close()
        server.shutdown()
        server.server_close()
        thread.join()


def main():
    p = parser()
    args = p.parse_args()
    if args.self_test:
        self_test()
        return
    if args.port is None or not 1 <= args.port <= 65535:
        p.error("--port must specify an unused port between 1 and 65535")
    if any(not re.fullmatch(r"\.[a-z0-9]+", ext) for ext in args.extra_extension):
        p.error("--extra-extension must be lower-case, e.g. .mp4")
    try:
        server = Server(args.port, Mock(args))
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    print("Disposable video mock listening on http://127.0.0.1:%d" % args.port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
