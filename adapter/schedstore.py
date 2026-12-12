"""The schedules of office tasks (F2, R-M12): one JSON file per schedule.

A schedule belongs to the (user, drive) its task was run on: only that key
reads, changes or deletes it, like the task list (jobstore.py). The runner
(task_schedule.py) walks every schedule of the box. Each write goes to a
temporary file that is flushed to disk and then renamed over the old one, so a
crash leaves the old or the new record, never a half-written one; a file that
cannot be parsed is skipped, never repaired by guessing.

Stdlib only.
"""
import json
import os
import re
import threading
import uuid

import corpus
from session import session_key

_ID = re.compile(r"^[0-9a-f]{32}$")


class ScheduleStore:
    def __init__(self, root=None):
        self.root = root or None
        self._lock = threading.RLock()
        if self.root:
            try:
                os.makedirs(self.root, exist_ok=True)
            except OSError:
                # LUKS-backed /data may not be mounted until the box unlocks.
                pass

    @classmethod
    def from_env(cls, env=None):
        """ADAPTER_SCHEDULES_DIR; empty: "schedules" beside ADAPTER_JOBS_DIR (not
        inside it: the job store reads every file under its root); `off`, or no
        job store, keeps no schedules."""
        env = env if env is not None else os.environ
        root = (env.get("ADAPTER_SCHEDULES_DIR", "") or "").strip()
        if root.lower() == "off":
            return cls(None)
        if not root:
            jobs = (env.get("ADAPTER_JOBS_DIR", "") or "").strip().rstrip("/\\")
            root = os.path.join(os.path.dirname(jobs), "schedules") if jobs else ""
        return cls(root or None)

    def enabled(self):
        return bool(self.root)

    @staticmethod
    def _canon(drive):
        return corpus.norm(drive or "") or ""

    @staticmethod
    def new_id():
        return uuid.uuid4().hex

    def _path(self, user, drive, schedule_id):
        if not _ID.match(str(schedule_id or "")):
            raise ValueError("invalid schedule_id")
        return os.path.join(self.root, session_key(user, self._canon(drive)),
                            schedule_id + ".json")

    @staticmethod
    def _read(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) else None

    @staticmethod
    def _write(path, record):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%s.tmp" % (path, uuid.uuid4().hex[:8])
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(record, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def _owns(self, record, user, drive):
        return bool(record) and record.get("user") == (user or "") \
            and self._canon(record.get("drive")) == self._canon(drive)

    def create(self, user, drive, record):
        if not self.root:
            raise RuntimeError("schedules are off (no ADAPTER_SCHEDULES_DIR)")
        record = dict(record, user=user or "", drive=self._canon(drive))
        record.setdefault("schedule_id", self.new_id())
        with self._lock:
            self._write(self._path(user, drive, record["schedule_id"]), record)
        return dict(record)

    def get(self, user, drive, schedule_id):
        if not self.root:
            return None
        try:
            path = self._path(user, drive, schedule_id)
        except ValueError:
            return None
        with self._lock:
            record = self._read(path)
        return record if self._owns(record, user, drive) else None

    def update(self, user, drive, schedule_id, **changes):
        """The record with `changes` applied and written, or None when the key has
        no such schedule."""
        if not self.root:
            return None
        try:
            path = self._path(user, drive, schedule_id)
        except ValueError:
            return None
        with self._lock:
            record = self._read(path)
            if not self._owns(record, user, drive):
                return None
            record.update(changes)
            self._write(path, record)
            return dict(record)

    def delete(self, user, drive, schedule_id):
        if not self.root:
            return False
        try:
            path = self._path(user, drive, schedule_id)
        except ValueError:
            return False
        with self._lock:
            if not self._owns(self._read(path), user, drive):
                return False
            os.remove(path)
            return True

    def list(self, user, drive):
        if not self.root:
            return []
        folder = os.path.join(self.root, session_key(user, self._canon(drive)))
        return self._records(folder, lambda record: self._owns(record, user, drive))

    def all(self):
        """Every schedule of the box (the runner's view)."""
        if not self.root:
            return []
        out = []
        try:
            folders = [os.path.join(self.root, name) for name in os.listdir(self.root)]
        except OSError:
            return []
        for folder in folders:
            if os.path.isdir(folder):
                out += self._records(folder, lambda record: bool(record.get("schedule_id")))
        out.sort(key=lambda record: record.get("created") or 0)
        return out

    def count_for(self, user):
        return sum(1 for record in self.all() if record.get("user") == (user or ""))

    def find(self, schedule_id):
        """The schedule with this id, whoever owns it (the administrator's view)."""
        if not _ID.match(str(schedule_id or "")):
            return None
        return next((record for record in self.all()
                     if record.get("schedule_id") == schedule_id), None)

    def _records(self, folder, keep):
        try:
            names = sorted(name for name in os.listdir(folder) if name.endswith(".json"))
        except OSError:
            return []
        out = []
        with self._lock:
            for name in names:
                record = self._read(os.path.join(folder, name))
                if record and keep(record):
                    out.append(record)
        out.sort(key=lambda record: record.get("created") or 0)
        return out
