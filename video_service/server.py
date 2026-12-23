#!/usr/bin/env python3
"""Internal E71 video API. Run ``python server.py selftest`` for an offline check."""
import importlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import request_io
import search
import settings
import storage


_UPLOAD_TIMEOUT = 300
_JSON_TIMEOUT = 30
_CONNECTIONS = 32
_SEARCH_WAIT = 15
_INDEX_BYTES = 512 * 1024 * 1024
_ID_PATH = re.compile(r"/videos/([^/]+)\Z")
_THUMB_PATH = re.compile(r"/videos/([^/]+)/thumbs/([0-9]+)\Z")
_TRANSCRIPT_PATH = re.compile(r"/videos/([^/]+)/transcript\Z")


def offline_environment():
    # Set before importing analysis or any model packages.
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY",
                "DO_NOT_TRACK"):
        os.environ[key] = "1"
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"


class Application:
    def __init__(self, config, analysis_module=None, start_worker=True, popen=subprocess.Popen):
        offline_environment()
        self.config = config
        self.analysis = analysis_module
        try:
            if self.analysis is None:
                self.analysis = importlib.import_module("analysis")
            version = self.analysis.index_version(config["fps"])
            if not isinstance(version, str) or not version:
                version = None
        except Exception as exc:
            storage.log_failure(None, "models_missing", exc)
            version = None
        self.store = storage.Store(config, version, start_worker=start_worker, popen=popen)
        if self.analysis is not None and all(hasattr(self.analysis, name)
                                              for name in ("SIGLIP", "WHISPER", "DETECTOR")):
            self.store.models_missing = self.store.models_missing or not all(os.path.isfile(path) for path in (
                os.path.join(self.analysis.SIGLIP, "model.safetensors"),
                os.path.join(self.analysis.WHISPER, "model.bin"), self.analysis.DETECTOR))
        self.encoder = None
        self.encoder_lock = threading.Lock()
        self.search_slots = threading.BoundedSemaphore(2)
        if not self.store.models_missing:
            try:
                self.encoder = self.analysis.TextEncoder(self.config["threads"])
            except Exception as exc:
                storage.log_failure(None, "models_missing", exc)
                self.store.models_missing = True

    def text(self, query):
        with self.encoder_lock:
            if self.encoder is None:
                raise RuntimeError("text model unavailable")
            return self.encoder.text(query)

    def search(self, request):
        ids, _, sources, _ = search.validate_request(request)
        if not self.search_slots.acquire(timeout=_SEARCH_WAIT):
            raise storage.StoreError(503, "busy")
        leased = []
        try:
            snapshots, leased = self.store.acquire(ids)
            def lookup(video_id):
                record = snapshots.get(video_id)
                if record is None:
                    return None
                result = {"state": record["state"], "index_version": record.get("index_version")}
                if record["state"] != "ready" or record.get("index_version") != self.store.version:
                    return result
                if "speech" in sources:
                    result["segments"] = self.store.result_json(video_id)["segments"]
                if "image" in sources:
                    path = os.path.join(self.store._dir(video_id), "result", "vectors.npz")
                    result.update(_load_vectors(path))
                return result
            return search.search(request, lookup, self.store.version, self.text,
                                 fps=self.config["fps"])
        finally:
            self.store.release(leased)
            self.search_slots.release()


def _load_vectors(path):
    """Bound and validate NPY members before NumPy allocates their arrays."""
    import numpy as np
    names = {"frame_vectors": 2, "frame_times": 1, "crop_vectors": 2, "crop_times": 1}
    if os.path.getsize(path) > _INDEX_BYTES:
        raise ValueError("index exceeds memory limit")
    shapes = {}
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if (len(entries) != len(names) or
                {entry.filename for entry in entries} != {name + ".npy" for name in names} or
                sum(entry.file_size for entry in entries) > _INDEX_BYTES):
            raise ValueError("invalid index")
        for entry in entries:
            key = entry.filename[:-4]
            with archive.open(entry) as stream:
                version = np.lib.format.read_magic(stream)
                if version == (1, 0):
                    shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
                elif version in ((2, 0), (3, 0)):
                    shape, _, dtype = np.lib.format.read_array_header_2_0(stream)
                else:
                    raise ValueError("invalid array version")
                if (len(shape) != names[key] or dtype.kind != "f" or
                        dtype.itemsize not in (4, 8)):
                    raise ValueError("invalid vector type")
                size = dtype.itemsize
                for dimension in shape:
                    if type(dimension) is not int or dimension < 0 or dimension > _INDEX_BYTES:
                        raise ValueError("invalid vector dimensions")
                    size *= dimension
                    if size > _INDEX_BYTES:
                        raise ValueError("invalid vector dimensions")
                if stream.tell() + size != entry.file_size:
                    raise ValueError("invalid vector length")
                shapes[key] = shape
    if (shapes["frame_vectors"][0] != shapes["frame_times"][0] or
            shapes["crop_vectors"][0] != shapes["crop_times"][0] or
            shapes["frame_vectors"][1] != shapes["crop_vectors"][1]):
        raise ValueError("inconsistent vector shapes")
    with np.load(path, allow_pickle=False) as vectors:
        return {key: vectors[key] for key in names}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app):
        self.app = app
        self.slots = threading.BoundedSemaphore(_CONNECTIONS)
        self.rejection_slots = threading.BoundedSemaphore(8)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            if self.rejection_slots.acquire(blocking=False):
                threading.Thread(target=self._reject_overload, args=(request,), daemon=True).start()
            else:
                self._reject_overload(request, release_slot=False)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def _reject_overload(self, request, release_slot=True):
        try:
            try:
                request.settimeout(1)
                body = b'{"error":"overload"}'
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\n'
                                b'Content-Type: application/json\r\nContent-Length: ' +
                                str(len(body)).encode("ascii") +
                                b'\r\nConnection: close\r\n\r\n' + body)
                request_io.drain_socket(request)
            except OSError:
                pass
        finally:
            self.shutdown_request(request)
            if release_slot:
                self.rejection_slots.release()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # The default prints tracebacks containing request paths.
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    rbufsize = 0
    server_version = "video"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, format, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        # Do not let BaseHTTPRequestHandler echo a hostile request line.
        self._json(code, {"error": "invalid_request"})

    def _bytes(self, status, content, content_type):
        self.response_status = status
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Connection", "close")
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(content)

    def _json(self, status, value):
        self._bytes(status, json.dumps(value, ensure_ascii=True, separators=(",", ":"),
                                      allow_nan=False).encode("utf-8"),
                    "application/json")

    def _authorized(self):
        values = self.headers.get_all("X-Video-Key") or []
        if len(values) != 1:
            return False
        try:
            raw = values[0].encode("latin-1", "strict")
        except UnicodeEncodeError:
            return False
        return request_io.key_matches(self.server.app.config["key"], raw)

    def _dispatch(self, method):
        self.response_status = None
        self.body_remaining = 0
        lengths = self.headers.get_all("Content-Length") or []
        if (len(lengths) == 1 and len(lengths[0]) <= 20 and lengths[0].isascii()
                and lengths[0].isdecimal()):
            self.body_remaining = int(lengths[0])
        try:
            path = self.path.split("?", 1)[0]
            if method == "GET" and path == "/health":
                value = self.server.app.store.health()
                self._json(200 if value["ok"] else 503, value)
                return
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            self._route(method, path)
        except (request_io.RequestError, storage.StoreError) as exc:
            if exc.code in ("no_space", "storage", "internal"):
                storage.log_failure(self._video_id(path), exc.code, exc.__cause__ or exc)
            self._json(exc.status, {"error": exc.code})
        except search.InvalidRequest:
            self._json(400, {"error": "invalid_request"})
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True
        except OSError as exc:
            storage.log_failure(self._video_id(path), "no_space" if exc.errno in (
                28, getattr(__import__("errno"), "EDQUOT", -1)) else "storage", exc)
            if exc.errno in (28, getattr(__import__("errno"), "EDQUOT", -1)):
                self._json(507, {"error": "no_space"})
            else:
                self._json(503, {"error": "storage"})
        except Exception as exc:
            storage.log_failure(self._video_id(path), "internal", exc)
            self._json(503, {"error": "internal"})
        finally:
            if self.response_status is not None and self.response_status >= 400 and self.body_remaining:
                request_io.drain_socket(self.connection, self.body_remaining)

    @staticmethod
    def _video_id(path):
        match = _ID_PATH.fullmatch(path)
        return match.group(1) if match and storage.valid_id(match.group(1)) else None

    def _received(self, amount):
        self.body_remaining = max(0, self.body_remaining - amount)

    def _route(self, method, path):
        app = self.server.app
        store = app.store
        if method == "GET" and path == "/videos":
            self._json(200, {"videos": store.list()})
            return
        if method == "POST" and path == "/search":
            value = request_io.read_search_json(self.rfile, self.connection, self.headers,
                                                _JSON_TIMEOUT, received=self._received)
            self._json(200, app.search(value))
            return
        match = _THUMB_PATH.fullmatch(path)
        if method == "GET" and match:
            video_id, raw_number = match.groups()
            if not storage.valid_id(video_id) or len(raw_number) > 10:
                raise storage.StoreError(404, "not_found")
            self._bytes(200, store.thumbnail(video_id, int(raw_number)), "image/jpeg")
            return
        match = _TRANSCRIPT_PATH.fullmatch(path)
        if method == "GET" and match:
            self._json(200, store.transcript(match.group(1)))
            return
        match = _ID_PATH.fullmatch(path)
        if match:
            video_id = match.group(1)
            if not storage.valid_id(video_id):
                raise storage.StoreError(404, "not_found")
            if method == "GET":
                self._json(200, store.get(video_id))
                return
            if method == "DELETE":
                self._json(200, {"deleted": store.delete(video_id)})
                return
            if method == "PUT":
                self._upload(video_id)
                return
        raise storage.StoreError(404, "not_found")

    def _upload(self, video_id):
        app = self.server.app
        length = request_io.content_length(self.headers, app.config["max_bytes"])
        transcript = self.headers.get("X-Video-Transcript", "off")
        if transcript not in ("on", "off"):
            transcript = "off"
        language = self.headers.get("X-Video-Language", "auto")
        if language not in ("auto", "hu", "en", "da", "de"):
            language = "auto"
        token = app.store.reserve(video_id, self.connection)
        try:
            with open(os.path.join(token["dir"], "input"), "xb") as target:
                request_io.copy_body(self.rfile, self.connection, length, target, _UPLOAD_TIMEOUT,
                                     cancelled=lambda: token["cancel"], received=self._received)
                target.flush()
                os.fsync(target.fileno())
            app.store.finish_upload(video_id, token, transcript, language)
        finally:
            app.store.end_upload(video_id, token)
        self._json(202, {"id": video_id, "state": "queued"})

    def do_GET(self):
        self._dispatch("GET")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")


def selftest():
    """Generate an offline synthetic clip, analyse it and run real text search."""
    offline_environment()
    env = dict(os.environ)
    env["VIDEO_KEY"] = "selftest-only-key-not-used-for-network"
    config = settings.settings(env)
    data = config["data_dir"]
    os.makedirs(data, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="video-selftest-", dir=data) as tmp:
        config["data_dir"] = tmp
        app = Application(config)
        if app.store.health().get("error") == "models_missing":
            app.store.close()
            return 1
        video_id = uuid.uuid4().hex
        try:
            token = app.store.reserve(video_id, None)
            try:
                source = os.path.join(token["dir"], "input")
                # The only non-file input here is a fixed, built-in lavfi source,
                # never hostile bytes. Real media decoding is done by analysis.
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                                "-protocol_whitelist", "file", "-format_whitelist", "lavfi",
                                "-i", "color=c=red:s=320x240:r=1:d=2",
                                "-c:v", "mpeg4", "-f", "mp4", "-y", source],
                               check=True, timeout=30, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                app.store.finish_upload(video_id, token, "off", "auto")
            finally:
                app.store.end_upload(video_id, token)
            deadline = time.monotonic() + config["timeout"] + 30
            while time.monotonic() < deadline:
                state = app.store.get(video_id)["state"]
                if state in ("ready", "failed"):
                    break
                time.sleep(0.1)
            else:
                return 1
            if state != "ready":
                return 1
            result = app.search({"video_ids": [video_id], "query": "red image",
                                 "sources": ["image"], "top": 1})
            return 0 if result["searched"] == 1 and result["image"] else 1
        finally:
            app.store.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["selftest"]:
        try:
            return selftest()
        except Exception:
            print("video selftest failed", file=sys.stderr)
            return 1
    if argv:
        print("usage: python server.py [selftest]", file=sys.stderr)
        return 2
    try:
        config = settings.settings()
        app = Application(config)
        httpd = Server((config["host"], config["port"]), app)
    except Exception as exc:
        storage.log_failure(None, "internal", exc)
        return 1
    try:
        def terminate(_signal, _frame):
            raise KeyboardInterrupt
        previous_term = signal.signal(signal.SIGTERM, terminate)
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        stopped = app.store.close(timeout=4)
        signal.signal(signal.SIGTERM, previous_term)
    return 0 if stopped else 1


if __name__ == "__main__":
    sys.exit(main())
