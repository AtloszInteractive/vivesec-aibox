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


class Busy(Exception):
    """A run of this drive is queued or running."""


class Abort(Exception):
    """The run cannot go on (channel down, storage locked); `code` says why."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Runs:
    """The latest run of every drive."""

    def __init__(self, clock=time.time):
        self.clock = clock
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
                   "errors": [], "error": None}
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

    def finish(self, drive, status, error=None):
        with self._lock:
            self._runs[drive].update(status=status, error=error, finished_at=self.clock())


def _copy(run):
    out = dict(run)
    out["errors"] = [dict(e) for e in run["errors"]]
    return out


def run(runs, drive, plan, index, drop, cancel_event=None, log=None):
    """Go through `plan(drive)` -> [(INDEX|DROP, path)]. `index(path)` returns
    the sync's result ({"status": "indexed", ...}, "gone" for a file the source
    no longer has, or the reason it was not indexed) and raises for a file it
    could not read; `drop(path)` removes a path from the index. One bad file is counted and the run goes on; Abort ends it."""
    log = log or (lambda message: sys.stderr.write("[adapter] reindex: %s\n" % message))
    runs.update(drive, status=RUNNING, started_at=runs.clock())
    try:
        steps = plan(drive)
        runs.update(drive, total=len(steps))
        for action, path in steps:
            if cancel_event is not None and cancel_event.is_set():
                runs.finish(drive, CANCELLED)
                return
            try:
                if action == DROP:
                    drop(path)
                    runs.count(drive, "removed")
                    continue
                status = (index(path) or {}).get("status")
                # "gone": the source no longer holds the file and index() dropped it.
                runs.count(drive, {"indexed": "indexed", "gone": "removed"}.get(status, "skipped"))
            except Abort:
                raise
            except Exception as e:  # noqa: BLE001 - one file must not stop the drive
                log("%s failed: %s" % (path, e))
                runs.count(drive, "failed", {"path": path, "error": str(e)[:200]})
        runs.finish(drive, DONE)
    except Abort as e:
        log("%s stopped: %s" % (drive, e.code))
        runs.finish(drive, FAILED, e.code)
    except Exception as e:  # noqa: BLE001
        log("%s failed: %s" % (drive, e))
        runs.finish(drive, FAILED, "error")
