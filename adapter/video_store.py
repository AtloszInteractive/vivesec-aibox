"""Durable video register and single-pass service reconciliation worker."""
import copy
import json
import logging
import os
import re
import tempfile
import threading
import uuid

import video_summary
from drivestore import StoreError
from video_client import VideoClient, VideoError, VideoUnavailable

LOG = logging.getLogger(__name__)
DEFAULT_MAX_BYTES = 209715200
DEFAULT_MAX_SECONDS = 600
EXTENSIONS = (".mov", ".mp4", ".webm")
_ID = re.compile(r"[0-9a-f]{32}\Z")


def file_version(record):
    return record["size"], record["mtime"]


def _private(path, directory=False):
    """Restrict the register to its owner, including on Windows."""
    if os.path.islink(path):
        raise OSError("video register symlink refused")
    if os.name != "nt":
        os.chmod(path, 0o700 if directory else 0o600)
        return
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                        ctypes.POINTER(wintypes.DWORD)]
    convert.restype = wintypes.BOOL
    set_security = advapi.SetFileSecurityW
    set_security.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    set_security.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    descriptor = ctypes.c_void_p()
    sddl = "D:P(A;OICI;FA;;;OW)" if directory else "D:P(A;;FA;;;OW)"
    if not convert(sddl, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not set_security(path, 0x80000004, descriptor):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)


class VideoLibrary:
    def __init__(self, root, client, max_bytes=DEFAULT_MAX_BYTES,
                 max_seconds=DEFAULT_MAX_SECONDS, transcript=False, language="auto",
                 interval=5):
        self.root = os.path.abspath(root) if root else None
        self.client = client
        self.max_bytes = max_bytes
        self.max_seconds = max_seconds
        self.transcript = transcript
        self.language = language
        self.interval = max(0.1, interval)
        self._lock = threading.RLock()
        self._step_lock = threading.Lock()
        self._provider = None
        self._locked = lambda: False
        self._stop = threading.Event()
        self._thread = None
        self._seen = False

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env

        def positive(name, default):
            try:
                value = int((env.get(name) or "").strip())
                return value if value > 0 else default
            except (ValueError, TypeError):
                return default

        language = (env.get("ADAPTER_VIDEO_LANGUAGE") or "auto").strip().lower()
        if language not in ("auto", "hu", "en", "da", "de"):
            language = "auto"
        return cls(env.get("ADAPTER_VIDEO_DIR") or "/data/videos", VideoClient.from_env(env),
                   max_bytes=positive("ADAPTER_VIDEO_MAX_BYTES", DEFAULT_MAX_BYTES),
                   max_seconds=positive("ADAPTER_VIDEO_MAX_SECONDS", DEFAULT_MAX_SECONDS),
                   transcript=(env.get("ADAPTER_VIDEO_TRANSCRIPT") or "").strip().lower() == "on",
                   language=language)

    @property
    def enabled(self):
        return bool(self.root and self.client is not None and
                    getattr(self.client, "enabled", True))

    def bind(self, store_provider, locked):
        with self._lock:
            self._provider = store_provider
            self._locked = locked
        return self

    def _read(self):
        """Read and validate the entire register; never interpret damage as empty."""
        if not self.root:
            raise OSError("video register disabled")
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        _private(self.root, directory=True)
        name = os.path.join(self.root, "register.json")
        marker = os.path.join(self.root, ".initialized")
        if not os.path.exists(name):
            if self._seen or os.path.exists(marker):
                raise OSError("video register missing")
            self._write([])
            os.makedirs(marker, mode=0o700, exist_ok=True)
        _private(name)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(name, flags)
        with os.fdopen(fd, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("records"), list):
            raise ValueError("invalid video register")
        records = data["records"]
        ids, paths = set(), set()
        for r in records:
            if (not isinstance(r, dict) or not isinstance(r.get("id"), str)
                    or not _ID.fullmatch(r["id"]) or not isinstance(r.get("path"), str)
                    or not r["path"].startswith("/") or not isinstance(r.get("size"), int)
                    or r["size"] < 0 or not isinstance(r.get("mtime"), int)
                    or not isinstance(r.get("camera"), str)
                    or not (r.get("recorded_at") is None or isinstance(r.get("recorded_at"), str))
                    or not isinstance(r.get("status"), dict)
                    or type(r.get("revision")) is not int
                    or not isinstance(r.get("_handed"), bool)
                    or not isinstance(r.get("_delete_first"), bool)
                    or not isinstance(r.get("_discard"), bool)
                    or r["id"] in ids or r["path"] in paths):
                raise ValueError("invalid video record")
            r.pop("identity", None)  # Legacy device/inode data is not part of the durable identity.
            ids.add(r["id"])
            paths.add(r["path"])
        self._seen = True
        return records

    def _write(self, records):
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".register-", dir=self.root)
        try:
            _private(tmp)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                fd = -1
                json.dump({"version": 1, "records": records}, f, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, os.path.join(self.root, "register.json"))
            if os.name != "nt":
                directory = os.open(self.root, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            if fd != -1:
                os.close(fd)
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass

    @staticmethod
    def _snapshot(record):
        return copy.deepcopy({k: v for k, v in record.items() if not k.startswith("_")})

    def records(self):
        if not self.enabled:
            return []
        with self._lock:
            try:
                return [self._snapshot(r) for r in self._read()]
            except (OSError, ValueError, UnicodeError):
                LOG.error("video register unreadable")
                return []

    def register(self, path, store):
        if not self.enabled:
            return None
        path = store.canonical(path)
        with self._lock:
            info = store.file_version(path)
            if info is None:
                raise OSError("video file unavailable")
            # Attaching is necessary for libraries substituted by tests or callers.
            if self._provider is None:
                self._provider = lambda: store
            return self._snapshot(self._register(self._read(), path, info[:2]))

    def _register(self, records, path, version):
        previous = next((r for r in records if r["path"] == path), None)
        if previous is not None and file_version(previous) == version:
            return previous
        size, mtime = version
        record = {"id": uuid.uuid4().hex, "path": path, "size": size, "mtime": mtime,
                  "camera": "", "recorded_at": None, "status": {"state": "waiting"}, "revision": 0,
                  "_handed": False, "_delete_first": False, "_discard": False}
        self._write([r for r in records if r is not previous] + [record])
        if previous is not None:
            video_summary.forget(self, previous["id"])
        return record

    def _reconcile_local(self, record, store, disk):
        path = record["path"]
        if disk is not None and disk[:2] == file_version(record):
            return record
        with self._lock:
            records = self._read()
            if record not in records:
                return None
            # The upload worker may have changed the path since the first stat.
            disk = store.reconcile_file_version(path)
            if disk is not None:
                return self._register(records, path, disk[:2])
            self._write([r for r in records if r != record])
            video_summary.forget(self, record["id"])
            return None

    def remove(self, path):
        if not self.enabled:
            return 0
        path = path.rstrip("/") or "/"
        with self._lock:
            records = self._read()
            remaining = [r for r in records if r["path"] != path and
                         not r["path"].startswith(path.rstrip("/") + "/")]
            if len(remaining) != len(records):
                self._write(remaining)
                kept = {r["id"] for r in remaining}
                for r in records:
                    if r["id"] not in kept:
                        video_summary.forget(self, r["id"])
            return len(records) - len(remaining)

    def update_meta(self, video_id, camera, recorded_at):
        if not self.enabled:
            return None
        with self._lock:
            records = self._read()
            for r in records:
                if r["id"] == video_id:
                    r["camera"], r["recorded_at"] = camera, recorded_at
                    self._write(records)
                    return self._snapshot(r)
        return None

    def retry(self, video_id):
        if not self.enabled:
            return None
        with self._lock:
            records = self._read()
            for r in records:
                if r["id"] == video_id:
                    status = r["status"]
                    if status.get("state") != "failed" and not status.get("stale"):
                        return None
                    r["_delete_first"] = True
                    r["_handed"] = False
                    r["_discard"] = False
                    r["revision"] += 1
                    r["status"] = {"state": "waiting"}
                    self._write(records)
                    video_summary.forget(self, video_id)
                    return self._snapshot(r)
        return None

    def _change(self, expected, **changes):
        """Apply only if this exact generation has not changed during service I/O."""
        if all(expected.get(key) == value for key, value in changes.items()):
            return True
        with self._lock:
            records = self._read()
            for r in records:
                if r == expected:
                    r.update(copy.deepcopy(changes))
                    self._write(records)
                    if "revision" in changes:
                        video_summary.forget(self, r["id"])
                    return True
        return False

    def _current(self, video_id):
        with self._lock:
            return next((r for r in self._read() if r["id"] == video_id), None)

    def step(self):
        if not self.enabled or not self._step_lock.acquire(blocking=False):
            return True
        try:
            try:
                if self._locked():
                    return True
                with self._lock:
                    try:
                        records = self._read()
                        provider = self._provider
                    except (OSError, ValueError):
                        LOG.error("video register unreadable; reconciliation deferred")
                        return False
                store = provider() if provider else None
                versions, unavailable = {}, set()
                if store is not None:
                    store.check_available()
                    for r in records:
                        try:
                            versions[r["id"]] = store.reconcile_file_version(r["path"])
                        except (OSError, StoreError):
                            # Kept as it is; a broken room must not stop the others.
                            unavailable.add(r["id"])
                    if unavailable:
                        LOG.warning("video reconciliation skipped %d records: room unreadable", len(unavailable))
                remote = self.client.list()
                if not isinstance(remote, list):
                    raise VideoUnavailable("invalid video service list")
                ids = {}
                for item in remote:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not _ID.fullmatch(item["id"]):
                        raise VideoUnavailable("invalid video service list")
                    ids[item["id"]] = item
                # Re-read immediately before each destructive operation.
                for video_id in ids:
                    if self._locked():
                        return True
                    if self._current(video_id) is None:
                        self.client.delete(video_id)
                queue_full = False
                for record in records:
                    if self._locked():
                        return True
                    video_id = record["id"]
                    if video_id in unavailable:
                        continue
                    if store is not None:
                        updated = self._reconcile_local(record, store, versions[video_id])
                        if updated is None or updated["id"] != video_id:
                            if video_id in ids and self._current(video_id) is None:
                                self.client.delete(video_id)
                            if updated is None:
                                continue
                            record, video_id = updated, updated["id"]
                    if record["_discard"]:
                        if video_id in ids:
                            self.client.delete(video_id)
                        continue
                    if record["_delete_first"]:
                        if self._current(video_id) != record:
                            continue
                        self.client.delete(video_id)
                        self._change(record, _delete_first=False)
                        continue
                    if video_id in ids:
                        previous = record["status"]
                        if (previous.get("state") in ("ready", "failed")
                                and all(ids[video_id].get(k) == previous.get(k)
                                        for k in ("state", "progress", "stale"))):
                            continue
                        status = self.client.status(video_id)
                        if status is not None:
                            if not isinstance(status, dict):
                                raise VideoUnavailable("invalid video status")
                            video = status.get("video")
                            seconds = video.get("seconds") if isinstance(video, dict) else None
                            if (isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
                                    and seconds > self.max_seconds):
                                failed = {"state": "failed", "reason": "too_long",
                                          "stale": False, "progress": 0}
                                if self._change(record, status=failed, _handed=False, _discard=True):
                                    self.client.delete(video_id)
                                continue
                            self._change(record, status=status, _handed=True)
                            continue
                    if record["_handed"]:
                        if self._change(record, status={"state": "waiting"}, _handed=False,
                                        revision=record["revision"] + 1):
                            record = self._current(video_id)
                        else:
                            continue
                    if store is None or record is None or queue_full:
                        continue
                    if record["size"] > self.max_bytes:
                        if not record["_discard"]:
                            self._change(record, status={"state": "failed", "reason": "too_large"},
                                         _discard=True)
                        continue
                    disk = store.file_version(record["path"])
                    if disk is None or disk[:2] != file_version(record):
                        continue
                    opened = store.open_file(record["path"])
                    if opened is None:
                        continue
                    stream, size = opened
                    with stream:
                        if size != record["size"] or store.file_version(record["path"]) != disk:
                            continue
                        try:
                            info = os.fstat(stream.fileno())
                        except (AttributeError, OSError):
                            info = None
                        if info is None or (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino) != disk:
                            continue
                        if self._current(video_id) != record:
                            continue
                        try:
                            self.client.put(video_id, stream, size, transcript=self.transcript,
                                            language=self.language)
                        except (VideoError, VideoUnavailable) as exc:
                            if (exc.status, exc.code) == (503, "queue_full"):
                                queue_full = True
                                continue
                            if (exc.status, exc.code) == (507, "no_space"):
                                LOG.warning("video handover deferred: service has no space")
                                continue
                            if isinstance(exc, VideoUnavailable):
                                raise
                            if exc.code in ("too_large", "incomplete", "invalid_request"):
                                self._change(record, status={"state": "failed", "reason": exc.code},
                                             _discard=True)
                                continue
                            if exc.code != "exists":
                                raise
                        self._change(record, _handed=True, status={"state": "queued"})
            except (OSError, ValueError, StoreError, VideoUnavailable, VideoError):
                LOG.warning("video reconciliation deferred")
                return False
            return True
        finally:
            self._step_lock.release()

    def start(self):
        if not self.enabled:
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="video-worker", daemon=True)
            self._thread.start()

    def _run(self):
        delay = self.interval
        while not self._stop.is_set():
            try:
                ok = self.step()
            except Exception:
                LOG.error("video worker failed")
                ok = False
            delay = self.interval if ok else min(max(delay * 2, self.interval), 60)
            self._stop.wait(delay)

    def stop(self):
        self._stop.set()
        with self._lock:
            thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=5)
