"""Persistent, scope-isolated background job storage for the adapter."""
import json
import os
import threading
import time

import corpus
from session import session_key


_TERMINAL = ("done", "error", "cancelled", "interrupted")
_CACHE_MAX = 5000
# the error of a job the adapter's own restart cut (box_power names the box's)
ADAPTER_RESTART = "adapter_restart"


class JobStore:
    """Atomic JSON job store keyed by the (VVS-User, VVS-Drive) scope."""

    def __init__(self, root=None, retention_days=7, max_per_user=50,
                 task_retention_days=30, task_max_per_user=500, interrupt_cause=None):
        self.root = root or None
        # job -> a reason code for a job found unfinished at start, or None
        self.interrupt_cause = interrupt_cause
        # Chat questions and tasks have separate budgets: a flood of questions
        # must not push the task results out of the list (R-K8).
        self.retention_seconds = max(0, float(retention_days)) * 86400
        self.max_per_user = max(1, int(max_per_user))
        self.task_retention_seconds = max(0, float(task_retention_days)) * 86400
        self.task_max_per_user = max(1, int(task_max_per_user))
        self._lock = threading.RLock()
        self._events = {}
        # path -> (mtime_ns, size, job): list() re-parses a file only when it changed.
        self._cache = {}
        if self.root:
            try:
                os.makedirs(self.root, exist_ok=True)
                self.recover_interrupted()
            except OSError:
                # LUKS-backed /data may not be mounted until the box unlocks.
                pass

    @classmethod
    def from_env(cls, env=None, interrupt_cause=None):
        env = env if env is not None else os.environ
        return cls(
            interrupt_cause=interrupt_cause,
            root=(env.get("ADAPTER_JOBS_DIR", "") or "").strip() or None,
            retention_days=float(env.get("ADAPTER_JOB_RETENTION_DAYS", "7") or 7),
            max_per_user=int(env.get("ADAPTER_JOB_MAX_PER_USER", "50") or 50),
            task_retention_days=float(env.get("ADAPTER_TASK_RETENTION_DAYS", "30") or 30),
            task_max_per_user=int(env.get("ADAPTER_TASK_MAX_PER_USER", "500") or 500),
        )

    def enabled(self):
        return bool(self.root)

    @staticmethod
    def _canon(drive):
        """The drive as jobs are keyed by: without the trailing slash. The box
        names a drive as `/storage/drives/x/`, a drive the adapter picked from
        the granted list is `/storage/drives/x`; both are the same drive, so the
        task list must not depend on how the tile was opened (R-K10)."""
        return corpus.norm(drive or "") or ""

    def _scope_dir(self, user, drive):
        return os.path.join(self.root, session_key(user, self._canon(drive)))

    def _adopt(self, user, drive):
        """Move the jobs an earlier build stored under the other spelling of the
        drive (`/storage/drives/x/`) to the canonical key. Idempotent: once the
        old directory is empty it is gone and this is one stat call."""
        canon = self._canon(drive)
        if not self.root or not canon:
            return canon
        legacy = os.path.join(self.root, session_key(user, canon + "/"))
        if not os.path.isdir(legacy):
            return canon
        with self._lock:
            target = self._scope_dir(user, canon)
            try:
                names = os.listdir(legacy)
            except OSError:
                return canon
            for name in names:
                path = os.path.join(legacy, name)
                if not name.endswith(".json"):
                    continue
                job = self._read(path)
                if not job or job.get("user") != (user or "") \
                        or self._canon(job.get("drive")) != canon:
                    continue
                moved = os.path.join(target, name)
                try:
                    if not os.path.exists(moved):
                        job["drive"] = canon
                        self._write(moved, job)
                    os.remove(path)
                    self._cache.pop(path, None)
                except OSError:
                    continue
            try:
                os.rmdir(legacy)
            except OSError:
                pass
        return canon

    def _owns(self, job, user, drive):
        return bool(job) and job.get("user") == (user or "") \
            and self._canon(job.get("drive")) == self._canon(drive)

    @staticmethod
    def _safe_id(job_id):
        """The id arrives from the client, so it must stay one file name inside
        the scope directory -- never a path that escapes it."""
        name = str(job_id or "")
        if not name or name.startswith(".") or os.path.basename(name) != name \
                or "/" in name or "\\" in name:
            raise ValueError("invalid job_id")
        return name

    def _path(self, user, drive, job_id):
        self._adopt(user, drive)
        return os.path.join(self._scope_dir(user, drive), self._safe_id(job_id) + ".json")

    def _write(self, path, job):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(job, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
        self._remember(path, job)

    def _remember(self, path, job):
        if len(self._cache) >= _CACHE_MAX:
            self._cache.clear()
        try:
            stat = os.stat(path)
        except OSError:
            self._cache.pop(path, None)
            return
        self._cache[path] = (stat.st_mtime_ns, stat.st_size, job)

    def _read_cached(self, path):
        """The job in a file; read-only for the caller. Unchanged files (same
        mtime and size) come from memory, so a 3-second list poll does not parse
        every stored job again."""
        try:
            stat = os.stat(path)
        except OSError:
            self._cache.pop(path, None)
            return None
        entry = self._cache.get(path)
        if entry and entry[0] == stat.st_mtime_ns and entry[1] == stat.st_size:
            return entry[2]
        job = self._read(path)
        if job is None:
            self._cache.pop(path, None)
        else:
            self._remember(path, job)
        return job

    @staticmethod
    def _read(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    def create(self, job_id, user, drive, request):
        if not self.root:
            raise RuntimeError("job store disabled (ADAPTER_JOBS_DIR empty)")
        now = time.time()
        job = {
            "job_id": job_id, "user": user or "", "drive": self._canon(drive),
            "status": "queued", "created": now, "started": None,
            "finished": None, "seen_ts": None, "request": dict(request),
            "code": None, "result": None, "error": None,
        }
        with self._lock:
            self._write(self._path(user, drive, job_id), job)
            self._events[job_id] = threading.Event()
            self.sweep()
        return dict(job)

    def get(self, user, drive, job_id):
        if not self.root or not job_id:
            return None
        with self._lock:
            job = self._read(self._path(user, drive, job_id))
            if not self._owns(job, user, drive):
                return None
            return job

    def update(self, user, drive, job_id, **changes):
        with self._lock:
            path = self._path(user, drive, job_id)
            job = self._read(path)
            if not self._owns(job, user, drive):
                return None
            job.update(changes)
            self._write(path, job)
            if job.get("status") in _TERMINAL:
                self._events.setdefault(job_id, threading.Event()).set()
            return dict(job)

    def start(self, user, drive, job_id):
        with self._lock:
            job = self._read(self._path(user, drive, job_id))
            if self._owns(job, user, drive) and job.get("status") in _TERMINAL:
                return None
            return self.update(user, drive, job_id, status="running", started=time.time())

    def finish(self, user, drive, job_id, code, result, **extra):
        """End a job with its reply; `extra` fields are written with it in the same
        write (a scheduled run's save, F2), so the list never shows one without the
        other. A job the box already marked interrupted (a shutdown cut it) stays so."""
        with self._lock:
            job = self._read(self._path(user, drive, job_id))
            if self._owns(job, user, drive) and job.get("status") == "interrupted":
                return dict(job)
            return self.update(
                user, drive, job_id,
                status="cancelled" if code == 499 else ("error" if code >= 400 else "done"),
                code=code, result=result,
                error=(result or {}).get("error") if isinstance(result, dict) else None,
                finished=time.time(), **extra
            )

    def interrupt_active(self, error):
        """Mark every queued or running job interrupted, with `error` as the reason
        (the box is stopping its services). Returns how many."""
        if not self.root:
            return 0
        changed = 0
        with self._lock:
            for base, _dirs, files in os.walk(self.root):
                for name in files:
                    if not name.endswith(".json"):
                        continue
                    path = os.path.join(base, name)
                    job = self._read(path)
                    if job and job.get("status") in ("queued", "running"):
                        job.update(status="interrupted", finished=time.time(), error=error)
                        self._write(path, job)
                        self._events.setdefault(job.get("job_id"), threading.Event()).set()
                        changed += 1
        return changed

    def progress(self, user, drive, job_id, chars=None, tokens=None):
        changes = {"progress_chars": int(chars or 0)}
        if tokens is not None:
            changes["progress_tokens"] = int(tokens)
        return self.update(user, drive, job_id, **changes)

    def stage(self, user, drive, job_id, phase, done=0, total=0):
        """Where a multi-step job is: a phase name and done/total steps of it."""
        return self.update(user, drive, job_id, progress_phase=str(phase),
                           progress_done=int(done or 0), progress_total=int(total or 0))

    def wait(self, user, drive, job_id, timeout):
        job = self.get(user, drive, job_id)
        if not job or job.get("status") in _TERMINAL:
            return job
        event = self._events.setdefault(job_id, threading.Event())
        event.wait(timeout)
        return self.get(user, drive, job_id)

    def list(self, user, drive):
        if not self.root:
            return []
        self._adopt(user, drive)
        directory = self._scope_dir(user, drive)
        try:
            paths = [os.path.join(directory, name) for name in os.listdir(directory)
                     if name.endswith(".json")]
        except OSError:
            return []
        with self._lock:
            jobs = [self._read_cached(path) for path in paths]
            listed = set(paths)
            gone = [key for key in self._cache
                    if os.path.dirname(key) == directory and key not in listed]
            for key in gone:
                del self._cache[key]
        jobs = [job for job in jobs if self._owns(job, user, drive)]
        jobs.sort(key=lambda job: job.get("created", 0), reverse=True)
        return jobs

    def mark_seen(self, user, drive, job_id):
        return self.update(user, drive, job_id, seen_ts=time.time())

    def cancel_queued(self, user, drive, job_id):
        with self._lock:
            path = self._path(user, drive, job_id)
            job = self._read(path)
            if not self._owns(job, user, drive):
                return None
            if job.get("status") != "queued":
                return job
            job.update(status="cancelled", finished=time.time(),
                       error="cancelled by user")
            self._write(path, job)
            self._events.setdefault(job_id, threading.Event()).set()
            return dict(job)

    def request_cancel(self, user, drive, job_id):
        return self.update(user, drive, job_id, cancel_requested=True)

    def cancel_user(self, users, reason="user access locked"):
        """Stop every active job of the given user ids, across all drives (a
        lifecycle lock). Queued jobs are cancelled outright; running ones get
        cancel_requested, the scheduler interrupts the generation itself.
        Returns the number of jobs touched."""
        if not self.root:
            return 0
        users = {u for u in users if u}
        touched = 0
        with self._lock:
            for base, _dirs, files in os.walk(self.root):
                for name in files:
                    if not name.endswith(".json"):
                        continue
                    path = os.path.join(base, name)
                    job = self._read(path)
                    if not job or job.get("user") not in users:
                        continue
                    if job.get("status") == "queued":
                        job.update(status="cancelled", finished=time.time(), error=reason)
                        self._events.setdefault(job.get("job_id"), threading.Event()).set()
                    elif job.get("status") == "running":
                        job.update(cancel_requested=True)
                    else:
                        continue
                    self._write(path, job)
                    touched += 1
        return touched

    def delete(self, user, drive, job_id):
        """Drop one finished job from the scope. Returns "deleted", "active"
        when the job is still queued or running (removing the file would leave
        the worker writing into nothing), or None when the caller's scope has
        no such job -- unknown rather than forbidden, like the other handlers.
        """
        if not self.root or not job_id:
            return None
        with self._lock:
            path = self._path(user, drive, job_id)
            job = self._read(path)
            if not self._owns(job, user, drive):
                return None
            if job.get("status") not in _TERMINAL:
                return "active"
            os.remove(path)
            self._cache.pop(path, None)
            self._events.pop(job_id, None)
            return "deleted"

    def recover_interrupted(self):
        if not self.root:
            return 0
        changed = 0
        with self._lock:
            for base, _dirs, files in os.walk(self.root):
                for name in files:
                    if not name.endswith(".json"):
                        continue
                    path = os.path.join(base, name)
                    job = self._read(path)
                    if job and job.get("status") in ("queued", "running"):
                        job.update(status="interrupted", finished=time.time(),
                                   error=self._interrupt_error(job))
                        self._write(path, job)
                        changed += 1
        return changed

    def _interrupt_error(self, job):
        """Why a job found unfinished at start is over: the box's own restart or
        shutdown when the power channel says so, else the adapter's restart (an update, a
        new time zone, AK16: a code the UI words as "interrupted by a restart")."""
        try:
            cause = self.interrupt_cause(job) if self.interrupt_cause else None
        except Exception:  # noqa: BLE001 -- the reason is a nicety, never a blocker
            cause = None
        return cause or ADAPTER_RESTART

    @staticmethod
    def is_task(job):
        """A job started in the task list (origin background); chat questions and
        jobs stored before the origin existed count as chat, like the list does."""
        return ((job.get("request") or {}).get("origin") or "chat") == "background"

    def sweep(self):
        """Drop finished jobs past their retention or beyond the per-user cap,
        chat questions and tasks counted separately. A queued or running job is
        never dropped, and does not use up a place of the cap."""
        if not self.root:
            return 0
        now = time.time()
        removed = 0
        with self._lock:
            by_user = {}
            for base, _dirs, files in os.walk(self.root):
                for name in files:
                    if not name.endswith(".json"):
                        continue
                    path = os.path.join(base, name)
                    job = self._read_cached(path)
                    if not job:
                        continue
                    kind = "task" if self.is_task(job) else "chat"
                    by_user.setdefault((job.get("user", ""), kind), []).append((path, job))
            for (_user, kind), jobs in by_user.items():
                retention = self.task_retention_seconds if kind == "task" else self.retention_seconds
                cap = self.task_max_per_user if kind == "task" else self.max_per_user
                jobs.sort(key=lambda item: item[1].get("created", 0), reverse=True)
                kept = 0
                for path, job in jobs:
                    if job.get("status") not in _TERMINAL:
                        continue
                    expired = retention > 0 and now - job.get("created", now) > retention
                    if not expired and kept < cap:
                        kept += 1
                        continue
                    try:
                        os.remove(path)
                        self._cache.pop(path, None)
                        self._events.pop(job.get("job_id"), None)
                        removed += 1
                    except OSError:
                        pass
        return removed

    def purge(self):
        if not self.root:
            return 0
        removed = 0
        with self._lock:
            for base, dirs, files in os.walk(self.root, topdown=False):
                for name in files:
                    if name.endswith(".json") or name.endswith(".tmp"):
                        try:
                            os.remove(os.path.join(base, name))
                            removed += 1
                        except OSError:
                            pass
                for name in dirs:
                    try:
                        os.rmdir(os.path.join(base, name))
                    except OSError:
                        pass
            self._events.clear()
            self._cache.clear()
        return removed

    def stats(self):
        count = 0
        if self.root:
            for _base, _dirs, files in os.walk(self.root):
                count += len([name for name in files if name.endswith(".json")])
        return {"enabled": bool(self.root), "jobs": count,
                "retention_days": self.retention_seconds / 86400,
                "max_per_user": self.max_per_user,
                "task_retention_days": self.task_retention_seconds / 86400,
                "task_max_per_user": self.task_max_per_user}