"""Estimated remaining time of a queued or running office task (R-A1).

Honest by design: a band in seconds, or no number at all when there is too little
to go on. The sources are the task's own finished plan steps and the running
times of the user's earlier finished tasks. Nothing here calls the model."""

import statistics

HISTORY = 20
MIN_HISTORY = 2
MIN_STEPS = 2
# A band around the per-step projection; the history bands use the quartiles.
STEP_LOW = 0.7
STEP_HIGH = 1.4
FLOOR_HIGH = 30.0

UNKNOWN_RUNNING = "after_second_step"
UNKNOWN_QUEUED = "no_history"
# AK16: every step is computed; the controls, their corrections and the report have no
# step count to project from, so a band of the steps would say "under 1 min" however long
# they take
UNKNOWN_FINISHING = "finishing"
# AK16: running longer than most earlier tasks, before the steps give a band
UNKNOWN_LONGER = "longer_than_usual"


def durations(jobs):
    """Running times (seconds) of the newest finished tasks among `jobs`, which
    come newest first (JobStore.list)."""
    out = []
    for job in jobs:
        request = job.get("request") or {}
        if request.get("kind") != "office_task" or job.get("status") != "done":
            continue
        started, finished = job.get("started"), job.get("finished")
        if not isinstance(started, (int, float)) or not isinstance(finished, (int, float)):
            continue
        if finished > started:
            out.append(float(finished - started))
        if len(out) >= HISTORY:
            break
    return out


def _quartiles(values):
    ordered = sorted(values)
    if len(ordered) < 4:
        return ordered[0], statistics.median(ordered), ordered[-1]
    low, mid, high = statistics.quantiles(ordered, n=4)
    return low, mid, high


def _band(low, high):
    low = max(0.0, low)
    return max(low, high)


def _history_left(past, elapsed):
    """The band of the time left by the earlier tasks' running times, or None when they
    are too few, or this one already ran longer than most of them (AK16: no "under 1
    min" for a task past every earlier one)."""
    if len(past) < MIN_HISTORY:
        return None
    q1, _, q3 = _quartiles(past)
    if q3 - elapsed <= 0:
        return None
    low, high = q1 - elapsed, q3 - elapsed
    return {"known": True, "basis": "history", "low": round(max(0.0, low)),
            "high": round(max(_band(low, high), FLOOR_HIGH))}


def estimate(job, queue_position, past, now):
    """The estimate of one job as {"known", "low", "high", "basis"|"reason"},
    or None when the job is not queued or running. `past` is durations()."""
    status = job.get("status")
    if status == "running":
        started = job.get("started")
        elapsed = max(0.0, now - started) if isinstance(started, (int, float)) else 0.0
        done = int(job.get("progress_done") or 0)
        total = int(job.get("progress_total") or 0)
        if total > 0 and done >= total:
            return _history_left(past, elapsed) or {"known": False,
                                                    "reason": UNKNOWN_FINISHING}
        if total > 0 and done >= MIN_STEPS:
            left = elapsed / done * max(0, total - done)
            return {"known": True, "basis": "steps", "low": round(left * STEP_LOW),
                    "high": round(max(left * STEP_HIGH, FLOOR_HIGH if left < FLOOR_HIGH else 0))}
        if len(past) >= MIN_HISTORY:
            return _history_left(past, elapsed) or {"known": False, "reason": UNKNOWN_LONGER}
        return {"known": False, "reason": UNKNOWN_RUNNING}
    if status == "queued":
        if len(past) >= MIN_HISTORY:
            ahead = max(1, int(queue_position or 1))
            q1, _, q3 = _quartiles(past)
            return {"known": True, "basis": "history", "low": round(q1 * ahead),
                    "high": round(q3 * (ahead + 1))}
        return {"known": False, "reason": UNKNOWN_QUEUED}
    return None
