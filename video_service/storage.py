"""Persistent single-worker video queue and atomic result publication."""
import errno
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid


_ID = re.compile(r"[0-9a-f]{32}\Z")
_FAILURES = {"not_a_video", "no_video_stream", "too_long", "too_many_pixels",
             "timeout", "crashed", "no_space", "internal"}
_RESULT_LIMIT = 16 * 1024 * 1024
_DIAGNOSTIC = re.compile(r"[A-Za-z_][A-Za-z0-9_.:<>-]{0,200}\Z")
_CHILD_ENV = frozenset(("PATH", "HOME", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL",
                        "LD_LIBRARY_PATH", "HF_HOME", "HF_HUB_CACHE", "TRANSFORMERS_CACHE",
                        "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY",
                        "DO_NOT_TRACK", "ORT_DISABLE_TELEMETRY", "PYTHONUNBUFFERED",
                        "PYTHONDONTWRITEBYTECODE"))


class StoreError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


def valid_id(video_id):
    return isinstance(video_id, str) and _ID.fullmatch(video_id) is not None


def _read_json(path, limit=_RESULT_LIMIT):
    with open(path, "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("JSON too large")
    return json.loads(data)


def _sync_dir(path):
    # Windows does not permit opening a directory this way.
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _atomic_json(path, value):
    folder = os.path.dirname(path)
    temp = os.path.join(folder, ".json-" + uuid.uuid4().hex)
    try:
        with open(temp, "x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        _sync_dir(folder)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def _reason(error):
    return "no_space" if isinstance(error, OSError) and error.errno in (
        errno.ENOSPC, getattr(errno, "EDQUOT", -1)) else "internal"


def log_failure(video_id, reason, exc=None, diagnostic=None):
    kind, location = "ProcessError", "storage._run"
    if exc is not None:
        kind = type(exc).__name__
        trace = exc.__traceback__
        while trace is not None:
            module = trace.tb_frame.f_globals.get("__name__", "")
            function = trace.tb_frame.f_code.co_name
            location = "%s.%s:%d" % (module, function, trace.tb_lineno)
            trace = trace.tb_next
    elif isinstance(diagnostic, dict):
        kind, location = diagnostic.get("type"), diagnostic.get("location")
    if not isinstance(kind, str) or not _DIAGNOSTIC.fullmatch(kind):
        kind = "UnknownError"
    if not isinstance(location, str) or not _DIAGNOSTIC.fullmatch(location):
        location = "unknown"
    if not valid_id(video_id):
        video_id = "none"
    if not isinstance(reason, str) or not _DIAGNOSTIC.fullmatch(reason):
        reason = "internal"
    print("[video_service] id=%s reason=%s type=%s location=%s" %
          (video_id, reason, kind, location), file=sys.stderr, flush=True)


def _read_diagnostics(stream, result):
    """Drain child stderr without exposing its potentially sensitive contents."""
    try:
        while True:
            line = stream.readline(4097)
            if not line:
                break
            if len(line) > 4096 or not line.endswith(b"\n") or not line.startswith(b"VIDEO_FAILURE "):
                continue
            try:
                value = json.loads(line[len(b"VIDEO_FAILURE "):])
            except (ValueError, UnicodeDecodeError):
                continue
            if (isinstance(value, dict) and isinstance(value.get("reason"), str)
                    and value["reason"] in _FAILURES and isinstance(value.get("diagnostic"), dict)):
                result[:] = [value]
    except OSError as exc:
        log_failure(None, "internal", exc)
    finally:
        stream.close()


def _lock_data(root):
    """Prevent two API processes from managing the same persistent queue."""
    handle = open(os.path.join(root, ".service.lock"), "a+b")
    try:
        if os.name == "posix":
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            import msvcrt
            handle.seek(0)
            if not handle.read(1):
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return handle
    except Exception:
        handle.close()
        raise


def _boot_id():
    with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as stream:
        return stream.read().strip()


def _can_isolate():
    return sys.platform.startswith("linux")


def _enable_subreaper():
    # When the analysis dies, adopt and reap its orphaned ffmpeg descendants.
    # Otherwise zombies can keep the process group alive indefinitely.
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        code = ctypes.get_errno()
        raise OSError(code, "could not enable child subreaper")


def _process_start(pid):
    try:
        with open("/proc/%d/stat" % pid, encoding="ascii") as stream:
            stat = stream.read()
        # Fields following the final ')' begin with field 3 (state).
        return stat[stat.rfind(")") + 2:].split()[19]
    except FileNotFoundError:
        return None


def _wait_for_exit(process, timeout):
    """Observe exit without reaping: its PID remains reserved until cleanup."""
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        info = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if info is not None:
            return
        if deadline is not None and time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired("analysis", timeout)
        time.sleep(0.05)


def _group_members(pgid):
    """Return Linux process IDs in a group, including adopted zombies."""
    members = []
    with os.scandir("/proc") as entries:
        for entry in entries:
            if not entry.name.isascii() or not entry.name.isdecimal():
                continue
            try:
                with open(os.path.join(entry.path, "stat"), encoding="ascii") as stream:
                    stat = stream.read()
                fields = stat[stat.rfind(")") + 2:].split()
                if int(fields[2]) == pgid:
                    members.append(int(entry.name))
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
    return members


def _kill_interrupted_group(record):
    pid = record.get("child_pid")
    if pid is None:
        return
    if (os.name != "posix" or type(pid) is not int or pid <= 1 or
            not isinstance(record.get("child_boot"), str) or
            not isinstance(record.get("child_start"), str)):
        raise OSError("cannot verify interrupted process group")
    if _boot_id() != record["child_boot"]:
        return
    start = _process_start(pid)
    if start is None:
        # A group can outlive its leader. Without that leader's start time we
        # cannot distinguish it from a later reused group; fail closed rather
        # than signal an unrelated process or erase potentially live output.
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return
        raise OSError("orphaned group identity cannot be verified")
    if start is not None and start != record["child_start"]:
        return  # The old group is gone; this pid belongs to a different process.
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    while True:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)


def _regular_tree(root):
    if os.path.islink(root) or not os.path.isdir(root):
        return False
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                return False
            if name in files and not os.path.isfile(path):
                return False
    return True


def _result(path):
    """Validate the trusted child interface without exposing arbitrary files."""
    if not _regular_tree(path):
        raise ValueError("invalid result tree")
    data = _read_json(os.path.join(path, "result.json"))
    if not isinstance(data, dict):
        raise ValueError("invalid result")
    if "error" in data:
        if data["error"] not in _FAILURES:
            raise ValueError("invalid failure")
        return data
    video = data.get("video")
    if (not isinstance(video, dict) or
            not isinstance(video.get("codec"), str) or
            not all(type(video.get(k)) is int and video[k] > 0 for k in ("width", "height")) or
            type(video.get("seconds")) not in (int, float) or
            not math.isfinite(video["seconds"]) or video["seconds"] < 0):
        raise ValueError("invalid video")
    if (data.get("transcript") not in ("off", "none", "ready", "failed") or
            not (data.get("language") is None or isinstance(data.get("language"), str)) or
            not isinstance(data.get("labels"), list) or
            type(data.get("thumbs")) is not int or data["thumbs"] < 0 or
            not isinstance(data.get("segments"), list) or
            not isinstance(data.get("index_version"), str)):
        raise ValueError("invalid result fields")
    for segment in data["segments"]:
        if (not isinstance(segment, dict) or not isinstance(segment.get("text"), str) or
                any(type(segment.get(k)) not in (int, float) or
                    not math.isfinite(segment[k]) or segment[k] < 0
                    for k in ("start", "end")) or segment["end"] < segment["start"]):
            raise ValueError("invalid segment")
    if not os.path.isfile(os.path.join(path, "vectors.npz")):
        raise ValueError("missing vectors")
    return data


class Store:
    """All mutable state is protected by cv; long searches use read leases."""

    def __init__(self, config, version, start_worker=True, popen=subprocess.Popen):
        self.config = config
        self.version = version
        self.root = os.path.abspath(config["data_dir"])
        self.videos = os.path.join(self.root, "videos")
        self.incoming = os.path.join(self.root, "incoming")
        self.cv = threading.Condition(threading.RLock())
        self.records = {}
        self.pending = {}
        self.deleting = set()
        self.readers = {}
        self.active_id = None
        self.active_process = None
        self.active_work = None
        self.stopping = False
        self.storage_error = False
        self.models_missing = version is None
        self.popen = popen
        self.sequence = time.time_ns()
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        self.lockfile = _lock_data(self.root)
        os.makedirs(self.videos, mode=0o700, exist_ok=True)
        os.makedirs(self.incoming, mode=0o700, exist_ok=True)
        self._recover()
        self.worker = None
        if start_worker:
            self.worker = threading.Thread(target=self._run, name="video-worker", daemon=True)
            self.worker.start()

    def _dir(self, video_id):
        return os.path.join(self.videos, video_id)

    def _save(self, record):
        _atomic_json(os.path.join(self._dir(record["id"]), "meta.json"), record)

    def _recover(self):
        # Incomplete requests were never accepted. No worker survives a normal
        # container restart; a supervisor must kill the old container first.
        for name in os.listdir(self.incoming):
            _remove(os.path.join(self.incoming, name))
        for name in os.listdir(self.videos):
            if not valid_id(name):
                continue
            folder = self._dir(name)
            if os.path.islink(folder) or not os.path.isdir(folder):
                self.storage_error = True
                continue
            try:
                record = _read_json(os.path.join(folder, "meta.json"), 1024 * 1024)
                if (not isinstance(record, dict) or record.get("id") != name or
                        record.get("state") not in ("queued", "analyzing", "ready", "failed") or
                        type(record.get("seq")) is not int or
                        type(record.get("interruptions")) is not int):
                    raise ValueError("invalid metadata")
                self.sequence = max(self.sequence, record["seq"])
                if record["state"] == "analyzing":
                    _kill_interrupted_group(record)
                for item in os.listdir(folder):
                    if item.startswith("work-") or item.startswith(".json-"):
                        _remove(os.path.join(folder, item))
                if record["state"] == "analyzing":
                    for key in ("child_pid", "child_boot", "child_start"):
                        record.pop(key, None)
                    record["interruptions"] += 1
                    record["state"] = "failed" if record["interruptions"] >= 2 else "queued"
                    record["reason"] = "crashed" if record["state"] == "failed" else None
                    if record["state"] == "failed":
                        log_failure(name, "crashed", diagnostic={
                            "type": "ProcessInterrupted", "location": "storage._recover"})
                    if record["state"] == "failed" and record["transcript"] == "pending":
                        record["transcript"] = "failed"
                    record["progress"] = 0
                    _remove(os.path.join(folder, "result"))
                    self._save(record)
                elif record["state"] == "queued":
                    _remove(os.path.join(folder, "result"))
                if record["state"] in ("ready", "failed"):
                    _remove(os.path.join(folder, "input"))
                elif not os.path.isfile(os.path.join(folder, "input")):
                    log_failure(name, "crashed", diagnostic={
                        "type": "MissingInput", "location": "storage._recover"})
                    record.update(state="failed", reason="crashed", progress=0)
                    self._save(record)
                self.records[name] = record
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                log_failure(name, "storage", exc)
                self.storage_error = True

    def health(self):
        with self.cv:
            if self.stopping:
                return {"ok": False, "error": "storage"}
            if self.storage_error:
                return {"ok": False, "error": "storage"}
            if self.models_missing:
                return {"ok": False, "error": "models_missing"}
            return {"ok": True, "busy": self.active_id is not None,
                    "queued": sum(r["state"] == "queued" for r in self.records.values()),
                    "index_version": self.version}

    def reserve(self, video_id, connection):
        if not valid_id(video_id):
            raise StoreError(404, "not_found")
        with self.cv:
            if self.stopping or self.storage_error:
                raise StoreError(503, "storage")
            if video_id in self.records or video_id in self.pending or video_id in self.deleting:
                raise StoreError(409, "exists")
            queued = sum(r["state"] == "queued" for r in self.records.values())
            if queued + len(self.pending) >= self.config["max_queue"]:
                raise StoreError(503, "queue_full")
            self.sequence += 1
            token = {"seq": self.sequence, "cancel": False, "connection": connection,
                     "done": threading.Event(), "dir": os.path.join(self.incoming, uuid.uuid4().hex)}
            try:
                os.mkdir(token["dir"], 0o700)
            except OSError as exc:
                raise StoreError(507, "no_space") from exc
            self.pending[video_id] = token
            return token

    def finish_upload(self, video_id, token, transcript, language):
        """Publish a completely written upload as one queue entry."""
        with self.cv:
            if self.stopping or self.pending.get(video_id) is not token or token["cancel"]:
                raise StoreError(409, "exists")
            record = {"id": video_id, "seq": token["seq"], "interruptions": 0,
                      "state": "queued", "progress": 0, "reason": None,
                      "transcript": "pending" if transcript == "on" else "off",
                      "language": None, "transcript_request": transcript,
                      "language_request": language, "index_version": None}
            _atomic_json(os.path.join(token["dir"], "meta.json"), record)
            os.replace(token["dir"], self._dir(video_id))
            try:
                _sync_dir(self.videos)
            except OSError:
                # The rename may have committed; refuse more mutations until
                # recovery has reconciled the on-disk directory.
                self.storage_error = True
                raise
            self.records[video_id] = record
            self.cv.notify_all()

    def end_upload(self, video_id, token):
        try:
            _remove(token["dir"])
        except OSError:
            with self.cv:
                self.storage_error = True
            raise
        finally:
            with self.cv:
                if self.pending.get(video_id) is token:
                    del self.pending[video_id]
                token["done"].set()
                self.cv.notify_all()

    def _public(self, record):
        self._progress(record)
        stale = record["state"] == "ready" and record.get("index_version") != self.version
        result = {k: record[k] for k in ("id", "state", "progress", "reason", "transcript", "language")}
        result["stale"] = stale
        for key in ("video", "labels", "thumbs"):
            if key in record:
                result[key] = record[key]
        return result

    def _progress(self, record):
        if record["state"] != "analyzing" or record["id"] != self.active_id or not self.active_work:
            return
        try:
            data = _read_json(os.path.join(self.active_work, "progress.json"), 1024)
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError) as exc:
            log_failure(record["id"], "internal", exc)
            return
        value = data.get("progress") if isinstance(data, dict) else None
        if type(value) is int and 0 <= value <= 99:
            record["progress"] = max(record["progress"], value)

    def get(self, video_id):
        if not valid_id(video_id):
            raise StoreError(404, "not_found")
        with self.cv:
            record = self.records.get(video_id)
            if record is None or video_id in self.deleting:
                raise StoreError(404, "not_found")
            return self._public(record)

    def list(self):
        with self.cv:
            result = []
            for item in sorted(self.records.values(), key=lambda r: r["seq"]):
                if item["id"] not in self.deleting:
                    public = self._public(item)
                    result.append({key: public[key] for key in ("id", "state", "progress", "stale")})
            return result

    def acquire(self, video_ids):
        """Return snapshots; hold leases on ready files until release()."""
        snapshots, leased = {}, []
        with self.cv:
            if self.stopping:
                raise StoreError(503, "storage")
            for video_id in dict.fromkeys(video_ids):
                record = self.records.get(video_id)
                if record is None or video_id in self.deleting:
                    continue
                snapshot = dict(record)
                snapshots[video_id] = snapshot
                if snapshot["state"] == "ready":
                    self.readers[video_id] = self.readers.get(video_id, 0) + 1
                    leased.append(video_id)
        return snapshots, leased

    def release(self, leased):
        with self.cv:
            for video_id in leased:
                self.readers[video_id] -= 1
                if not self.readers[video_id]:
                    del self.readers[video_id]
            self.cv.notify_all()

    def result_json(self, video_id):
        return _read_json(os.path.join(self._dir(video_id), "result", "result.json"))

    def thumbnail(self, video_id, number):
        snapshots, leased = self.acquire([video_id])
        try:
            record = snapshots.get(video_id)
            if not record or record["state"] != "ready" or video_id not in leased:
                raise StoreError(404, "not_found")
            if number < 0 or number >= record.get("thumbs", 0):
                raise StoreError(404, "not_found")
            path = os.path.join(self._dir(video_id), "result", "thumbs", str(number) + ".jpg")
            try:
                with open(path, "rb") as stream:
                    data = stream.read(8 * 1024 * 1024 + 1)
                if len(data) > 8 * 1024 * 1024:
                    raise StoreError(404, "not_found")
                return data
            except FileNotFoundError:
                raise StoreError(404, "not_found") from None
        finally:
            self.release(leased)

    def transcript(self, video_id):
        snapshots, leased = self.acquire([video_id])
        try:
            record = snapshots.get(video_id)
            if record is None:
                raise StoreError(404, "not_found")
            if record["state"] != "ready" or record["transcript"] not in ("ready", "none"):
                raise StoreError(409, "not_ready")
            # Stale indexes are excluded from search, not from transcript retrieval.
            if video_id not in leased:
                with self.cv:
                    if video_id in self.deleting or video_id not in self.records:
                        raise StoreError(404, "not_found")
                    self.readers[video_id] = self.readers.get(video_id, 0) + 1
                    leased.append(video_id)
            data = self.result_json(video_id)
            return {"language": data["language"],
                    "segments": data["segments"] if record["transcript"] == "ready" else []}
        finally:
            self.release(leased)

    def delete(self, video_id):
        if not valid_id(video_id):
            raise StoreError(404, "not_found")
        with self.cv:
            if self.stopping or self.storage_error:
                raise StoreError(503, "storage")
            while video_id in self.deleting:
                self.cv.wait()
            if self.stopping or self.storage_error:
                raise StoreError(503, "storage")
            self.deleting.add(video_id)
            token = self.pending.get(video_id)
            existed = video_id in self.records or token is not None
        try:
            with self.cv:
                if token:
                    token["cancel"] = True
                    try:
                        token["connection"].shutdown(socket.SHUT_RDWR)
                    except (OSError, AttributeError):
                        pass
                if self.active_id == video_id and self.active_process is not None:
                    self._signal_group(self.active_process)
                self.cv.notify_all()
            if token:
                token["done"].wait()
            with self.cv:
                while self.active_id == video_id or self.readers.get(video_id, 0):
                    self.cv.wait()
                if video_id in self.records:
                    tombstone = os.path.join(self.incoming, "delete-" + uuid.uuid4().hex)
                    os.replace(self._dir(video_id), tombstone)
                    _sync_dir(self.videos)
                    del self.records[video_id]
                    try:
                        _remove(tombstone)
                        _sync_dir(self.incoming)
                    except OSError:
                        self.storage_error = True
                        raise
            return existed
        except OSError:
            with self.cv:
                self.storage_error = True
            raise StoreError(503, "storage") from None
        finally:
            with self.cv:
                self.deleting.discard(video_id)
                self.cv.notify_all()

    @staticmethod
    def _signal_group(process):
        if not _can_isolate():
            raise OSError("isolated process groups require POSIX")
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _reap_group(self, process):
        # Leave the leader unreaped until every descendant is dead. This reserves
        # its process-group ID, so repeated killpg cannot hit a reused PID.
        self._signal_group(process)
        _wait_for_exit(process, None)
        while True:
            others = [pid for pid in _group_members(process.pid) if pid != process.pid]
            if not others:
                return process.wait()
            for pid in others:
                try:
                    os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pass
            self._signal_group(process)
            time.sleep(0.05)

    def _run(self):
        while True:
            with self.cv:
                while True:
                    if self.stopping:
                        return
                    available = [r for r in self.records.values()
                                 if r["state"] == "queued" and r["id"] not in self.deleting]
                    if available and not self.storage_error:
                        record = min(available, key=lambda r: r["seq"])
                        break
                    self.cv.wait()
                video_id = record["id"]
                folder = self._dir(video_id)
                work = os.path.join(folder, "work-" + uuid.uuid4().hex)
                self.active_id = video_id
                self.active_work = work
                process = None
                diagnostics = []
                stderr_reader = None
                try:
                    os.mkdir(work, 0o700)
                    record.update(state="analyzing", progress=0, reason=None)
                    self._save(record)
                    if not _can_isolate():
                        raise OSError("isolated process groups require Linux")
                    _enable_subreaper()
                    child_config = {key: self.config[key] for key in
                                    ("threads", "fps", "timeout", "max_pixels", "max_seconds")}
                    child_config["transcript"] = record["transcript_request"]
                    child_config["language"] = record["language_request"]
                    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launch.py")
                    process = self.popen([sys.executable, script, os.path.join(folder, "input"),
                                          work, json.dumps(child_config)],
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, start_new_session=True,
                                         env={k: v for k, v in os.environ.items() if k in _CHILD_ENV})
                    self.active_process = process
                    stderr_reader = threading.Thread(target=_read_diagnostics,
                                                      args=(process.stderr, diagnostics), daemon=True)
                    stderr_reader.start()
                    # Remember an active group before releasing the queue lock.
                    # Startup refuses to touch a recorded group it cannot verify.
                    record["child_pid"] = process.pid
                    record["child_boot"] = _boot_id()
                    record["child_start"] = _process_start(process.pid)
                    if record["child_start"] is None:
                        raise OSError("analysis launcher exited early")
                    self._save(record)
                    # The launcher execs the specified analysis command only
                    # after this byte. Parent death before the durable save
                    # closes the pipe, so it cannot leave an unrecorded child.
                    process.stdin.write(b"1")
                    process.stdin.flush()
                    process.stdin.close()
                except Exception as exc:
                    if process is not None:
                        try:
                            self._reap_group(process)
                            if stderr_reader is not None:
                                stderr_reader.join()
                        except Exception:
                            self.storage_error = True
                            self.cv.notify_all()
                            return
                    self._finish(record, work, None, _reason(exc), exc=exc)
                    continue
            failure = None
            failure_exc = None
            output = None
            try:
                try:
                    _wait_for_exit(process, self.config["timeout"])
                except subprocess.TimeoutExpired as exc:
                    failure = "timeout"
                    failure_exc = exc
                code = self._reap_group(process)
                stderr_reader.join()
                if failure is None:
                    try:
                        output = _result(work)
                        if code:
                            failure = output.get("error", "crashed")
                        elif "error" in output:
                            failure = output["error"]
                    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                        if diagnostics:
                            failure = diagnostics[-1]["reason"]
                            output = {"diagnostic": diagnostics[-1]["diagnostic"]}
                        else:
                            failure = "crashed" if code else "internal"
                            failure_exc = exc
            except Exception as exc:
                # Never publish or allow deletion/re-upload if group death could
                # not be established. Mark storage unhealthy and keep the lease.
                with self.cv:
                    log_failure(video_id, "internal", exc)
                    self.storage_error = True
                    self.cv.notify_all()
                return
            with self.cv:
                if self.stopping or video_id in self.deleting:
                    if self.stopping and video_id not in self.deleting:
                        try:
                            _remove(work)
                            for key in ("child_pid", "child_boot", "child_start"):
                                record.pop(key, None)
                            record.update(state="queued", progress=0, reason=None)
                            self._save(record)
                        except OSError as exc:
                            log_failure(video_id, "internal", exc)
                            self.storage_error = True
                    self.active_id = self.active_process = self.active_work = None
                    self.cv.notify_all()
                    continue
                self._finish(record, work, output, failure, exc=failure_exc)

    def _finish(self, record, work, output, failure, exc=None):
        """Called under cv after the whole process group is gone."""
        folder = self._dir(record["id"])
        try:
            final = dict(record)
            for key in ("child_pid", "child_boot", "child_start"):
                final.pop(key, None)
            if failure is None:
                if output.get("transcript") == "failed":
                    log_failure(record["id"], "transcript", diagnostic=output.get("transcript_diagnostic"))
                os.replace(work, os.path.join(folder, "result"))
                _sync_dir(folder)
                final.update(state="ready", progress=100, reason=None,
                             **{k: output[k] for k in
                                ("video", "labels", "thumbs", "transcript", "language", "index_version")})
            else:
                _remove(work)
                log_failure(record["id"], failure, exc,
                            output.get("diagnostic") if isinstance(output, dict) else None)
                final.update(state="failed", progress=0, reason=failure)
                if final["transcript"] == "pending":
                    final["transcript"] = "failed"
            self._save(final)
            self.records[record["id"]] = final
            _remove(os.path.join(folder, "input"))
            _sync_dir(folder)
        except Exception as exc:
            log_failure(record["id"], "internal", exc)
            self.storage_error = True
        finally:
            self.active_id = self.active_process = self.active_work = None
            self.cv.notify_all()

    def close(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        with self.cv:
            self.stopping = True
            for token in self.pending.values():
                token["cancel"] = True
                try:
                    token["connection"].shutdown(socket.SHUT_RDWR)
                except (OSError, AttributeError):
                    pass
            if self.active_process is not None:
                self._signal_group(self.active_process)
            self.cv.notify_all()
        if self.worker:
            self.worker.join(None if deadline is None else max(0, deadline - time.monotonic()))
        with self.cv:
            while (self.pending or self.readers or self.deleting or
                   (self.worker and self.worker.is_alive())):
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    log_failure(self.active_id, "shutdown_timeout", diagnostic={
                        "type": "TimeoutError", "location": "storage.close"})
                    return False
                self.cv.wait(remaining)
        self.lockfile.close()
        return True
