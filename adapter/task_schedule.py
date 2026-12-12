"""The runner of scheduled office tasks (F2, R-M12).

A schedule (schedstore.py) names when its task must be READY (recurrence.py).
The runner starts it earlier, by an estimate of its running time: the 75th
percentile of its own earlier runs times 1.25, or 1.5 times the first run's
time, never less than the minimum lead (ADAPTER_SCHEDULE_MIN_LEAD_MINUTES) nor
more than six hours. Runs due within the next 24 hours are lined up backwards
from their deadlines: one task runs at a time, so each starts before the start
of the one after it.

What the runner decides here, with the box's work behind `hooks`:

- a deadline passed while the box was off: the latest one runs once if it was
  at most ADAPTER_SCHEDULE_CATCHUP_HOURS ago, the older ones are skipped with
  one "missed" entry;
- the previous run of the same schedule still queued or running: the new one is
  skipped ("overlap");
- the file source or the queue was not available: tried again every ten minutes
  until the deadline, then skipped with that reason;
- the user lost a drive of the task, or is locked: the run is skipped and the
  schedule paused (`hooks.launch` says so);
- a run the adapter's restart interrupted runs once more while its deadline is
  within the catch-up window;
- a complete result the file channel could not take (kept for download) is sent
  to its drive again once the channel is back (`redeliver`), for at most 24 hours.

The decisions are written to the store before the next one is taken, so a
restarted adapter goes on from the records. Nothing here runs a task, reads a
file or calls a model.

Stdlib only.
"""
import os
import statistics
import sys
import threading
import time

import recurrence

STATE_ACTIVE = "active"
STATE_PAUSED = "paused"
# Asked with a proposal's start ("Run and schedule"): it switches on when the
# first result is approved; the runner leaves it alone until then.
STATE_AWAITING = "awaiting_approval"
LAUNCHED, RETRY, SKIP, PAUSE = "queued", "retry", "skip", "pause"
# Why a run did not happen (the skipped job's `reason`, the paused schedule's).
MISSED = "missed"
OVERLAP = "overlap"
OUT_OF_SCOPE = "out_of_scope"
USER_LOCKED = "user_locked"
SOURCE_UNAVAILABLE = "source_unavailable"
QUEUE_FULL = "queue_full"
SHUTTING_DOWN = "box_shutting_down"
INTERRUPTED = "interrupted"

LEAD_MAX = 6 * 3600.0
RETRY_SECONDS = 600.0
PLAN_WINDOW = 24 * 3600.0
HISTORY = 20
TICK_SECONDS = 30.0
# A scheduled result the file channel could not take (stored, downloadable) is sent
# to its drive again once the channel is back: for at most this long after the run,
# this many tries, one try per this many seconds.
REDELIVER_SECONDS = 24 * 3600.0
REDELIVER_ATTEMPTS = 12
REDELIVER_BACKOFF = 300.0
SAVED, GAVE_UP = "saved", "gave_up"
_ON = ("on", "true", "1", "yes")
_OFF = ("off", "false", "0", "no")


def _warn(message):
    sys.stderr.write("[adapter] schedule: %s\n" % message)


def _number(env, name, default, low, high, kind=int):
    raw = str(env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = kind(raw)
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        _warn("%s=%r is not %s..%s -> %s" % (name, raw, low, high, default))
        return default
    return value


def settings(env=None):
    """The schedule settings; an unknown switch value turns scheduling off."""
    env = os.environ if env is None else env
    raw = str(env.get("ADAPTER_TASK_SCHEDULE") or "").strip().lower()
    if raw and raw not in _ON + _OFF:
        _warn("ADAPTER_TASK_SCHEDULE=%r is not on/off -> off" % raw)
    return {
        "enabled": not raw or raw in _ON,
        # 0: no limit (D6); the setting stays so that it can be narrowed later.
        "max_per_user": _number(env, "ADAPTER_SCHEDULE_MAX_PER_USER", 0, 0, 1000),
        "catchup_hours": _number(env, "ADAPTER_SCHEDULE_CATCHUP_HOURS", 12.0, 0.0, 72.0, float),
        "min_lead_minutes": _number(env, "ADAPTER_SCHEDULE_MIN_LEAD_MINUTES", 15, 0, 360),
    }


def lead_seconds(record, conf):
    """How long before its deadline a schedule's run starts."""
    runs = [float(value) for value in record.get("durations") or []
            if isinstance(value, (int, float)) and value > 0][-HISTORY:]
    if len(runs) >= 2:
        estimate = statistics.quantiles(runs, n=4, method="inclusive")[2] * 1.25
    elif runs:
        estimate = runs[0] * 1.25
    else:
        estimate = float(record.get("template_seconds") or 0) * 1.5
    return min(LEAD_MAX, max(float(conf["min_lead_minutes"]) * 60, estimate))


def plan_starts(items, now):
    """{schedule id: start} of [(id, deadline, lead)]: runs due within PLAN_WINDOW are
    lined up backwards from their deadlines, so that each ends before the next one
    starts; the others start their lead before their deadline."""
    starts = {}
    soon = sorted((item for item in items if now <= item[1] <= now + PLAN_WINDOW),
                  key=lambda item: item[1], reverse=True)
    bound = None
    for sid, due, lead in soon:
        end = due if bound is None else min(due, bound)
        starts[sid] = end - lead
        bound = starts[sid]
    for sid, due, lead in items:
        starts.setdefault(sid, due - lead)
    return starts


class Runner:
    """`hooks` does the box's work:

    - `job_status(record)`: the status of the record's pending job, None when gone;
    - `launch(record, due, catchup, manual=False)`: (LAUNCHED, job_id), (RETRY, reason),
      (SKIP, reason) or (PAUSE, reason); `manual`: "Run now", `due` is now;
    - `skipped(record, due, reason, count)`: the list entry of runs that did not happen;
    - `channel_ready()`: whether the file channel to the ViVeSecBox is up (fs_ready);
    - `redeliver(record, item)`: send one stored result (`item` of the record's
      `redeliver` list) to its drive again, its rights checked now: (SAVED, path),
      (RETRY, reason) or (GAVE_UP, reason);
    - `redelivered(record, item, kind, value)`: write the outcome of a try (or of
      giving up) to the run's job.
    """

    def __init__(self, store, hooks, conf, tz, clock=time.time, lock=None):
        self.store = store
        self.hooks = hooks
        self.conf = conf
        self.tz = tz
        self.clock = clock
        # A round and a "Run now" never decide on the same schedule at once.
        self._lock = lock or threading.RLock()

    def _catchup(self):
        return float(self.conf["catchup_hours"]) * 3600

    def _next(self, record, after):
        return recurrence.next_due(record["recurrence"], after, self.tz)

    def _update(self, record, **changes):
        updated = self.store.update(record["user"], record["drive"], record["schedule_id"],
                                    **changes)
        if updated is not None:
            record.clear()
            record.update(updated)
        return updated

    def tick(self):
        """One round over every schedule; returns what it did, for the tests."""
        with self._lock:
            return self._round()

    def run_now(self, user, drive, schedule_id):
        """Run a schedule at once ("Run now") by the rules of a run on time: the
        box checks its scope again, a lost drive or a locked user pauses it, and
        only a complete result is saved. Its next deadline stays. (LAUNCHED,
        job_id), (OVERLAP, job_id) while its previous run is still going, what
        `hooks.launch` said otherwise, or None when there is no such schedule."""
        with self._lock:
            now = self.clock()
            record = self.store.get(user, drive, schedule_id)
            if record is None:
                return None
            if record.get("state") == STATE_AWAITING:
                return SKIP, STATE_AWAITING
            self._settle(record, now)
            if record.get("pending"):
                return OVERLAP, record["pending"].get("job_id")
            kind, value = self.hooks.launch(record, now, False, manual=True)
            if kind == LAUNCHED:
                # `again`: a run now that a restart interrupts is not run once more
                self._update(record, pending={"job_id": value, "due": now, "again": True,
                                              "manual": True}, launched=now)
            elif kind == PAUSE:
                self.hooks.skipped(record, now, value, 1)
                self._update(record, state=STATE_PAUSED, paused_reason=value,
                             retry_reason=None, retry_at=None,
                             last={"outcome": "skipped", "reason": value, "due": now,
                                   "at": now, "manual": True})
            return kind, value

    def _round(self):
        now = self.clock()
        done = []
        records = self.store.all()
        for record in records:
            self._settle(record, now)
        waiting = [record for record in records
                   if record.get("state") == STATE_ACTIVE and record.get("next_due")]
        starts = plan_starts([(r["schedule_id"], r["next_due"], lead_seconds(r, self.conf))
                              for r in waiting if not r.get("pending")], now)
        for record in waiting:
            if record.get("pending"):
                starts[record["schedule_id"]] = record["next_due"] - lead_seconds(record,
                                                                                  self.conf)
        for record in sorted(waiting, key=lambda r: starts[r["schedule_id"]]):
            try:
                action = self._step(record, now, starts[record["schedule_id"]])
            except Exception as e:  # noqa: BLE001 -- one schedule never stops the others
                _warn("%s failed: %s" % (record.get("schedule_id"), e))
                continue
            if action:
                done.append((record["schedule_id"], action))
        return done

    def _settle(self, record, now):
        """Forget a pending run that ended; one the adapter's restart interrupted
        runs once more while its deadline is within the catch-up window."""
        pending = record.get("pending")
        if not pending:
            return
        status = self.hooks.job_status(record)
        if status in ("queued", "running"):
            return
        if status in (None, INTERRUPTED):
            due = float(pending.get("due") or 0)
            if not pending.get("again") and (now <= due or now - due <= self._catchup()):
                self._update(record, pending=None, next_due=due, rerun=True)
                return
            self._update(record, pending=None, last={
                "outcome": INTERRUPTED, "job_id": pending.get("job_id"), "due": due, "at": now})
            return
        self._update(record, pending=None)

    def _step(self, record, now, start):
        if record.get("retry_at") and now < record["retry_at"]:
            return None
        due = float(record["next_due"])
        if record.get("pending") and (due < now or now >= start):
            # the previous run of this schedule is still queued or running
            return self._skip(record, due, OVERLAP, now)
        if due < now:
            if record.get("retry_reason"):
                return self._skip(record, due, record["retry_reason"], now)
            missed = recurrence.due_between(record["recurrence"], due, now, self.tz)
            latest = missed[-1]
            if self._catchup() > 0 and now - latest <= self._catchup():
                if len(missed) > 1:
                    self.hooks.skipped(record, missed[0], MISSED, len(missed) - 1)
                return self._launch(record, latest, now, catchup=True)
            self.hooks.skipped(record, missed[0], MISSED, len(missed))
            self._update(record, next_due=self._next(record, now), retry_reason=None,
                         retry_at=None, last={"outcome": "skipped", "reason": MISSED,
                                              "due": latest, "at": now, "count": len(missed)})
            return MISSED
        if now >= start:
            return self._launch(record, due, now, catchup=False)
        return None

    def _skip(self, record, due, reason, now):
        self.hooks.skipped(record, due, reason, 1)
        self._update(record, next_due=self._next(record, due), retry_reason=None, retry_at=None,
                     last={"outcome": "skipped", "reason": reason, "due": due, "at": now})
        return reason

    def _launch(self, record, due, now, catchup):
        fresh = self.store.get(record["user"], record["drive"], record["schedule_id"])
        if not fresh or fresh.get("state") != STATE_ACTIVE:
            return None
        kind, value = self.hooks.launch(fresh, due, catchup)
        if kind == LAUNCHED:
            self._update(record, pending={"job_id": value, "due": due,
                                          "again": bool(fresh.get("rerun"))},
                         rerun=False, next_due=self._next(record, due), retry_reason=None,
                         retry_at=None, launched=now)
            return LAUNCHED
        if kind == RETRY and not catchup and now < due:
            self._update(record, retry_reason=value, retry_at=now + RETRY_SECONDS)
            return RETRY
        if kind == PAUSE:
            self.hooks.skipped(record, due, value, 1)
            self._update(record, state=STATE_PAUSED, paused_reason=value,
                         next_due=self._next(record, due), retry_reason=None, retry_at=None,
                         pending=None, last={"outcome": "skipped", "reason": value,
                                             "due": due, "at": now})
            return PAUSE
        return self._skip(record, due, value, now)

    def redeliver(self):
        """One round of sending stored results to their drive again (the file channel
        was down when their run saved them). A result waits while the channel is
        down; once it is up, it is tried at most every REDELIVER_BACKOFF seconds,
        REDELIVER_ATTEMPTS times within REDELIVER_SECONDS of its run, then given up
        (it stays downloadable). The tries run outside the round's lock, so a slow
        channel never holds up "Run now". Returns [(schedule id, job id, kind)]."""
        now = self.clock()
        done, due = [], []
        with self._lock:
            for record in self.store.all():
                items = [item for item in record.get("redeliver") or []
                         if isinstance(item, dict) and item.get("job_id")]
                if not items:
                    continue
                keep = []
                for item in items:
                    expired = now - float(item.get("since") or 0) > REDELIVER_SECONDS
                    if expired or int(item.get("attempts") or 0) >= REDELIVER_ATTEMPTS:
                        self.hooks.redelivered(record, item, GAVE_UP,
                                               "expired" if expired else "attempts")
                        done.append((record["schedule_id"], item["job_id"], GAVE_UP))
                        continue
                    keep.append(item)
                    if now >= float(item.get("next_at") or 0):
                        due.append((record, item))
                if len(keep) != len(items):
                    self._update(record, redeliver=keep)
        if not due or not self.hooks.channel_ready():
            return done
        for record, item in due:
            tried = dict(item, attempts=int(item.get("attempts") or 0) + 1,
                         next_at=now + REDELIVER_BACKOFF, tried=now)
            try:
                kind, value = self.hooks.redeliver(record, tried)
            except Exception as e:  # noqa: BLE001 -- one result never stops the others
                _warn("redelivery of %s failed: %s" % (item["job_id"], e))
                kind, value = RETRY, "error"
            with self._lock:
                fresh = self.store.get(record["user"], record["drive"], record["schedule_id"])
                if fresh is None:
                    continue
                items = [other for other in fresh.get("redeliver") or []
                         if isinstance(other, dict) and other.get("job_id") != item["job_id"]]
                if kind == RETRY:
                    items.append(tried)
                self._update(fresh, redeliver=items)
                self.hooks.redelivered(fresh, tried, kind, value)
            done.append((record["schedule_id"], item["job_id"], kind))
        return done
