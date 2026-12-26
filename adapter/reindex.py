"""Reindexing one drive on an administrator's request (AG8).

The administrator sends a drive's files through the index again: new and
changed ones are read and indexed, ones the source no longer holds are dropped.
The work itself is the sync's own path (service._store_index for the box's
rooms, service._box_index for a ViVeSecBox drive over ws-fs); this module holds
only what is the same for both: one run per drive at a time, the progress the
admin page shows, and the loop that goes through the plan one file at a time
(a heavy slot of the scheduler, so a reindex never piles up in front of the
questions and the GPU gate keeps its order).

The state lives in memory only: a restart ends a run, and the page shows the
drive as idle again.
"""
import sys
import threading
import time

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"
ACTIVE = (QUEUED, RUNNING)

INDEX = "index"
DROP = "drop"
MAX_ERRORS = 5
SLOWEST_FILES = 3


class Busy(Exception):
    """A run of this drive is queued or running."""


def _relative(path, drive):
    """A reindex diagnostic name, never a path outside its drive."""
    prefix = drive.rstrip("/") + "/"
    return path[len(prefix):] if path.startswith(prefix) else path.rsplit("/", 1)[-1]


class Abort(Exception):
    """The run cannot go on (channel down, storage locked); `code` says why."""

    def __init__(self, code, metrics=None):
        super().__init__(code)
        self.code = code
        self.reindex_metrics = metrics or {}


class Runs:
    """The latest run of every drive."""

    def __init__(self, clock=time.time, timer=time.perf_counter):
        self.clock = clock
        self.timer = timer
        self._lock = threading.Lock()
        self._runs = {}

    def begin(self, drive, user):
        """Register a queued run; Busy when the drive has one in progress."""
        with self._lock:
            current = self._runs.get(drive)
            if current is not None and current["status"] in ACTIVE:
                raise Busy(drive)
            run = {"drive": drive, "status": QUEUED, "by": user, "queued_at": self.clock(),
                   "started_at": None, "finished_at": None, "total": 0, "processed": 0,
                   "indexed": 0, "skipped": 0, "removed": 0, "failed": 0,
                   "errors": [], "error": None,
                   "metrics": {"total_seconds": 0.0, "fetch_seconds": 0.0,
                               "fetch_max_seconds": 0.0, "rag_seconds": 0.0,
                               "rag_max_seconds": 0.0, "extraction_seconds": 0.0,
                               "embedding_seconds": 0.0, "chunks": 0,
                               "embed_calls": 0, "slow_fetches": []}}
            self._runs[drive] = run
            return dict(run)

    def get(self, drive):
        with self._lock:
            run = self._runs.get(drive)
            return _copy(run) if run else None

    def active(self):
        with self._lock:
            return [_copy(run) for run in self._runs.values() if run["status"] in ACTIVE]

    def update(self, drive, **fields):
        with self._lock:
            self._runs[drive].update(fields)

    def count(self, drive, key, error=None):
        with self._lock:
            run = self._runs[drive]
            run[key] += 1
            run["processed"] += 1
            if error is not None and len(run["errors"]) < MAX_ERRORS:
                run["errors"].append(error)

    def observe(self, drive, path, metrics):
        metrics = metrics or {}
        relative = _relative(path, drive)
        with self._lock:
            target = self._runs[drive]["metrics"]
            for key in ("fetch_seconds", "rag_seconds", "extraction_seconds",
                        "embedding_seconds"):
                target[key] += float(metrics.get(key) or 0.0)
            for key in ("chunks", "embed_calls"):
                target[key] += int(metrics.get(key) or 0)
            fetch = float(metrics.get("fetch_seconds") or 0.0)
            rag = float(metrics.get("rag_seconds") or 0.0)
            target["fetch_max_seconds"] = max(target["fetch_max_seconds"], fetch)
            target["rag_max_seconds"] = max(target["rag_max_seconds"], rag)
            if fetch > 0:
                slow = list(target["slow_fetches"]) + [
                    {"path": relative, "seconds": fetch}
                ]
                target["slow_fetches"] = sorted(
                    slow, key=lambda item: (-item["seconds"], item["path"])
                )[:SLOWEST_FILES]

    def finish(self, drive, status, error=None):
        with self._lock:
            run = self._runs[drive]
            if run.get("started_timer") is not None:
                run["metrics"]["total_seconds"] = self.timer() - run["started_timer"]
            run.update(status=status, error=error, finished_at=self.clock())
            run.pop("started_timer", None)


def _copy(run):
    out = dict(run)
    out["errors"] = [dict(e) for e in run["errors"]]
    out["metrics"] = dict(run["metrics"])
    out["metrics"]["slow_fetches"] = [
        dict(item) for item in run["metrics"].get("slow_fetches") or ()
    ]
    return out


def _log_summary(log, state):
    metrics = state.get("metrics") or {}
    log("drive=%s status=%s files=%d/%d indexed=%d removed=%d failed=%d "
        "wall=%.3fs fetch=%.3fs/max=%.3fs rag=%.3fs/max=%.3fs "
        "extract=%.3fs embed=%.3fs chunks=%d embed_calls=%d slow_fetches=%s"
        % ((state.get("drive") or "").rsplit("/", 1)[-1],
           state.get("status"), state.get("processed") or 0,
           state.get("total") or 0, state.get("indexed") or 0,
           state.get("removed") or 0, state.get("failed") or 0,
           metrics.get("total_seconds") or 0.0,
           metrics.get("fetch_seconds") or 0.0,
           metrics.get("fetch_max_seconds") or 0.0,
           metrics.get("rag_seconds") or 0.0,
           metrics.get("rag_max_seconds") or 0.0,
           metrics.get("extraction_seconds") or 0.0,
           metrics.get("embedding_seconds") or 0.0,
           metrics.get("chunks") or 0, metrics.get("embed_calls") or 0,
           ",".join(item["path"] for item in metrics.get("slow_fetches") or ())))


def run(runs, drive, plan, index, drop, cancel_event=None, log=None):
    """Go through `plan(drive)` -> [(INDEX|DROP, path)]. `index(path)` returns
    the sync's result ({"status": "indexed", ...}, "gone" for a file the source
    no longer has, or the reason it was not indexed) and raises for a file it
    could not read; `drop(path)` removes a path from the index. One bad file is counted and the run goes on; Abort ends it."""
    log = log or (lambda message: sys.stderr.write("[adapter] reindex: %s\n" % message))
    started_timer = runs.timer()
    runs.update(drive, status=RUNNING, started_at=runs.clock(), started_timer=started_timer)
    try:
        steps = plan(drive)
        runs.update(drive, total=len(steps))
        for action, path in steps:
            if cancel_event is not None and cancel_event.is_set():
                runs.finish(drive, CANCELLED)
                _log_summary(log, runs.get(drive) or {})
                return
            try:
                if action == DROP:
                    drop(path)
                    runs.count(drive, "removed")
                    continue
                result = index(path) or {}
                runs.observe(drive, path, result.get("reindex_metrics"))
                status = result.get("status")
                # "gone": the source no longer holds the file and index() dropped it.
                runs.count(drive, {"indexed": "indexed", "gone": "removed"}.get(status, "skipped"))
            except Abort as e:
                runs.observe(drive, path, e.reindex_metrics)
                raise
            except Exception as e:  # noqa: BLE001 - one file must not stop the drive
                runs.observe(drive, path, getattr(e, "reindex_metrics", None))
                runs.count(drive, "failed", {
                    "path": _relative(path, drive), "error": str(e)[:200]})
        runs.finish(drive, DONE)
    except Abort as e:
        runs.finish(drive, FAILED, e.code)
    except Exception:  # noqa: BLE001
        runs.finish(drive, FAILED, "error")
    _log_summary(log, runs.get(drive) or {})
