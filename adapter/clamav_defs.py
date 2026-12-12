"""Virus definitions from the administration page (Y1): the adapter's side.

The scanner's database belongs to the host: matrix_updater/clamav_defs.py (root,
a systemd path unit) downloads definitions or installs uploaded .cvd files after
checking their ClamAV signature, and writes its state to
ADAPTER_UPDATES_DIR/clamav-state.json. Here an administrator only

  - uploads main.cvd / daily.cvd / bytecode.cvd in chunks (JSON, base64: the
    tile's frame socket and the relays carry bounded JSON bodies) into
    ADAPTER_UPDATES_DIR/clamav-upload/, and
  - asks for a download or the installation of the uploaded files
    (ADAPTER_UPDATES_DIR/clamav-request.json).

Nothing uploaded is trusted here: the header read for the page is only shown.
Without the host side (no ADAPTER_UPDATES_DIR, or no state file yet: a Jetson
or an older kit) the page keeps the command line instructions.
"""
import base64
import binascii
import datetime
import json
import os
import re
import threading
import time

NAMES = ("main.cvd", "daily.cvd", "bytecode.cvd")
UPLOAD = "clamav-upload"
REQUEST = "clamav-request.json"
STATE = "clamav-state.json"
# The host copies at most this much per file (matrix_updater/clamav_defs.py FILE_MAX); main.cvd is ~90 MB.
FILE_MAX = 256 * 1024 * 1024
# Raw bytes of one chunk: its JSON stays well inside the 64 MB relay and front limits.
CHUNK_MAX = 4 * 1024 * 1024
BODY_MAX = CHUNK_MAX * 4 // 3 + 4096
HEADER = 512
STUCK_SECONDS = 120
DOWNLOAD_EVERY_SECONDS = 3600
STATUSES = ("running", "updated", "up_to_date", "failed")
ACTIONS = ("download", "upload")
ERRORS = ("busy", "unknown_request", "unreadable_request", "online_off", "downloaded_recently", "download_failed",
          "upload_refused", "no_upload", "refused", "install_failed")


class DefsRefused(Exception):
    def __init__(self, code, status=409, **detail):
        super().__init__(code)
        self.code = code
        self.status = status
        self.detail = detail


def _text(value, limit=200):
    return value[:limit] if isinstance(value, str) else None


def _epoch(value):
    try:
        return datetime.datetime.fromisoformat(value).timestamp() if isinstance(value, str) else None
    except ValueError:
        return None


def clean_state(raw):
    """The host's state, reduced to what the page shows."""
    raw = raw if isinstance(raw, dict) else {}
    every = raw.get("download_every_seconds")
    files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
    return {
        "status": raw.get("status") if raw.get("status") in STATUSES else None,
        "action": raw.get("action") if raw.get("action") in ACTIONS else None,
        "by": _text(raw.get("by"), 64), "instance": _text(raw.get("instance"), 16),
        "at": _text(raw.get("at"), 40), "finished_at": _text(raw.get("finished_at"), 40),
        "error": raw.get("error") if raw.get("error") in ERRORS else (None if raw.get("error") is None else "failed"),
        "detail": _text(raw.get("detail"), 300),
        "files": {name: version for name, version in files.items()
                  if name in NAMES and isinstance(version, int) and not isinstance(version, bool)},
        "clamd": _text(raw.get("clamd"), 120),
        "online": raw.get("online") is True,
        "last_download_at": _text(raw.get("last_download_at"), 40),
        "download_every_seconds": every if isinstance(every, int) and 0 < every <= 86400 else DOWNLOAD_EVERY_SECONDS,
    }


def read_header(path):
    """Version and build time a .cvd claims (unverified, for the page): (version, build) or (None, None)."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(HEADER)
    except OSError:
        return None, None
    parts = head.split(b"\0", 1)[0].decode("ascii", "replace").split(":")
    if len(parts) < 4 or parts[0] != "ClamAV-VDB":
        return None, None
    version = int(parts[2]) if parts[2].isdigit() and len(parts[2]) < 10 else None
    return version, re.sub(r"[^0-9A-Za-z +-]", "", parts[1])[:40] or None


class DefsChannel:
    def __init__(self, directory, clock=time.time):
        self.directory = directory
        self.clock = clock
        self.lock = threading.Lock()

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        return cls((env.get("ADAPTER_UPDATES_DIR") or "").strip() or None)

    def _path(self, *names):
        return os.path.join(self.directory, *names)

    def _host(self):
        if not self.directory:
            return None
        try:
            with open(self._path(STATE), "r", encoding="utf-8") as handle:
                raw = json.loads(handle.read(1 << 16))
        except (OSError, ValueError):
            return None
        return clean_state(raw)

    def _pending(self):
        try:
            with open(self._path(REQUEST), "r", encoding="utf-8") as handle:
                pending = json.loads(handle.read(4096))
            at = pending.get("at") if isinstance(pending, dict) and isinstance(pending.get("at"), int) else None
            if at is None:
                at = os.stat(self._path(REQUEST)).st_mtime
        except (OSError, ValueError):
            return None
        age = self.clock() - at
        return {"since_seconds": int(max(0, age)), "stuck": age > STUCK_SECONDS,
                "action": pending.get("action") if isinstance(pending, dict) else None}

    def uploads(self):
        out = []
        for name in NAMES:
            done, part = self._path(UPLOAD, name), self._path(UPLOAD, "." + name + ".part")
            if os.path.isfile(done):
                version, build = read_header(done)
                out.append({"name": name, "size": os.path.getsize(done), "complete": True,
                            "version": version, "build": build})
            elif os.path.isfile(part):
                out.append({"name": name, "size": os.path.getsize(part), "complete": False,
                            "version": None, "build": None})
        return out

    def state(self):
        host = self._host()
        if host is None:
            return {"available": False}
        return {"available": True, "host": host, "pending": self._pending(),
                "uploads": self.uploads(), "file_max": FILE_MAX, "chunk_max": CHUNK_MAX}

    def _ready(self):
        host = self._host()
        if host is None:
            raise DefsRefused("defs_unavailable", 404)
        if self._pending():
            raise DefsRefused("request_pending")
        if host["status"] == "running":
            raise DefsRefused("running")
        return host

    def upload(self, name, offset, total, data):
        """One chunk of an uploaded file; the whole file once `total` bytes arrived. Returns its entry."""
        if name not in NAMES:
            raise DefsRefused("unknown_file", 400)
        if not (isinstance(total, int) and isinstance(offset, int)) or isinstance(total, bool) \
                or isinstance(offset, bool) or offset < 0 or total <= HEADER:
            raise DefsRefused("invalid_chunk", 400)
        if total > FILE_MAX:
            raise DefsRefused("too_large", 413)
        if len(data) > CHUNK_MAX or offset + len(data) > total or (not data and offset < total):
            raise DefsRefused("invalid_chunk", 400)
        with self.lock:
            self._ready()
            folder = self._path(UPLOAD)
            os.makedirs(folder, exist_ok=True)
            part, done = os.path.join(folder, "." + name + ".part"), os.path.join(folder, name)
            if offset == 0:
                if os.path.lexists(done):
                    os.remove(done)
                mode = "wb"
            else:
                have = os.path.getsize(part) if os.path.isfile(part) else 0
                if have != offset:
                    raise DefsRefused("offset_mismatch", 409, have=have)
                mode = "ab"
            with open(part, mode) as handle:
                handle.write(data)
            size = offset + len(data)
            if size < total:
                return {"name": name, "size": size, "complete": False, "version": None, "build": None}
            version, build = read_header(part)
            if version is None:
                os.remove(part)
                raise DefsRefused("not_cvd", 400)
            os.replace(part, done)
            return {"name": name, "size": size, "complete": True, "version": version, "build": build}

    def discard(self):
        with self.lock:
            self._ready()
            folder = self._path(UPLOAD)
            for entry in os.listdir(folder) if os.path.isdir(folder) else []:
                path = os.path.join(folder, entry)
                if os.path.isfile(path) or os.path.islink(path):
                    os.remove(path)

    def request(self, action, by):
        """Hand a download or the installation of the uploaded files to the host."""
        if action not in ACTIONS:
            raise DefsRefused("unknown_action", 400)
        with self.lock:
            host = self._ready()
            if action == "download":
                if not host["online"]:
                    raise DefsRefused("online_off", 403)
                last = _epoch(host["last_download_at"])
                if last is not None and 0 <= self.clock() - last < host["download_every_seconds"]:
                    raise DefsRefused("downloaded_recently", 429,
                                      retry_after=int(host["download_every_seconds"] - (self.clock() - last)))
            elif not any(item["complete"] for item in self.uploads()):
                raise DefsRefused("no_upload")
            body = {"action": action, "by": by, "at": int(self.clock())}
            temp = self._path(".clamav-request.json.tmp")
            with open(temp, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(body))
            os.replace(temp, self._path(REQUEST))
            return body


def decode_chunk(value):
    """The base64 data of a chunk, or None."""
    if not isinstance(value, str) or len(value) > BODY_MAX:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None
