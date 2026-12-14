"""Scheduler for heavyweight adapter jobs: `workers` of them run at once.

A free worker takes the earliest queued job of a user who has none running;
when every queued job belongs to a user already served, the earliest one. So
one user's queue does not hold back another user's job. With one worker this
is a plain FIFO.

Its jobs, and the holder of a slot(), make their model calls as the machine
gate's "task" class (gpu_gate.work_class): a user's chat goes before them."""
import collections
import contextlib
import threading

import gpu_gate


class QueueFull(Exception):
    pass


class Draining(QueueFull):
    """The box is shutting down (box_power.py): no new job is taken."""

    def __init__(self):
        super().__init__("box_shutting_down")


class QueueCancelled(Exception):
    """A slot() wait ended by a cancel before the slot was granted."""


class HeavyScheduler:
    """Run up to `workers` heavy jobs at a time while keeping submission non-blocking."""

    def __init__(self, worker, max_queued_per_user=5, autostart=True, workers=1):
        self.worker = worker
        self.max_queued_per_user = max(1, int(max_queued_per_user))
        self.workers = max(1, int(workers))
        self._queue = collections.deque()
        self._condition = threading.Condition()
        self._running = []
        self._stopped = False
        self._draining = False
        self._threads = []
        if autostart:
            self.start()

    def start(self):
        with self._condition:
            if self._threads:
                return
            for number in range(self.workers):
                thread = threading.Thread(target=self._run, daemon=True,
                                          name="adapter-heavy-worker-%d" % number)
                self._threads.append(thread)
                thread.start()

    def submit(self, job_id, user, drive, args, worker=None):
        """Queue one job; `worker` runs it instead of the scheduler's own (a job
        of another kind sharing the same heavy workers)."""
        item = {"job_id": job_id, "user": user or "", "drive": drive or "",
                "args": tuple(args), "cancel_event": threading.Event(),
                "worker": worker or self.worker}
        with self._condition:
            if self._draining:
                raise Draining()
            queued = sum(1 for current in self._queue
                         if current["user"] == item["user"])
            if queued >= self.max_queued_per_user:
                raise QueueFull("too many queued background jobs for this user")
            self._queue.append(item)
            position = len(self._queue)
            self._condition.notify()
            return position

    @contextlib.contextmanager
    def slot(self, job_id, user, drive):
        """Hold a heavy worker from a thread of one's own (a chat turn that
        turned out to need a long analysis). Waits its FIFO turn and yields the
        cancel event, which cancel() and cancel_user() set; QueueCancelled when
        the job is cancelled while still waiting, or the thread's
        gpu_gate.abort_on() event is set; gpu_gate.OutOfTime when its
        gpu_gate.within() budget ends first (AK16: the wait counts in a task's time)."""
        granted, released = threading.Event(), threading.Event()
        item = {"job_id": job_id, "user": user or "", "drive": drive or "", "args": (),
                "cancel_event": threading.Event(), "granted": granted,
                "released": released}
        with self._condition:
            self._queue.append(item)
            self._condition.notify()
        try:
            while not granted.wait(0.5):
                left = gpu_gate.remaining()
                stop = None
                if item["cancel_event"].is_set() or gpu_gate.aborted():
                    stop = QueueCancelled("cancelled while queued")
                elif left is not None and left <= 0:
                    stop = gpu_gate.OutOfTime("no heavy slot within the budget")
                if stop is not None:
                    with self._condition:
                        if item in self._queue:
                            self._queue.remove(item)
                    if not granted.is_set():
                        raise stop
            with gpu_gate.work_class("task"):
                yield item["cancel_event"]
        finally:
            released.set()

    def cancel(self, job_id, user, drive):
        """Remove a queued job. Return queued, running, or missing."""
        user = user or ""
        drive = drive or ""
        with self._condition:
            for item in self._queue:
                if (item["job_id"] == job_id and item["user"] == user
                        and item["drive"] == drive):
                    self._queue.remove(item)
                    item["cancel_event"].set()  # a slot() waiter stops waiting
                    return "queued"
            for item in self._running:
                if (item["job_id"] == job_id and item["user"] == user
                        and item["drive"] == drive):
                    item["cancel_event"].set()
                    return "running"
            return "missing"

    def cancel_user(self, users):
        """Drop every queued job of the given user ids and interrupt the one
        running for them, if any. Returns how many items were affected."""
        users = {u for u in users if u}
        with self._condition:
            dropped = [item for item in self._queue if item["user"] in users]
            for item in dropped:
                self._queue.remove(item)
                item["cancel_event"].set()
            count = len(dropped)
            for item in self._running:
                if item["user"] in users:
                    item["cancel_event"].set()
                    count += 1
            return count

    def position(self, job_id, user, drive):
        user = user or ""
        drive = drive or ""
        with self._condition:
            for position, item in enumerate(self._queue, 1):
                if (item["job_id"] == job_id and item["user"] == user
                        and item["drive"] == drive):
                    return position
            if any(item["job_id"] == job_id for item in self._running):
                return 0
            return None

    def set_draining(self, draining):
        """While the box shuts down submit() refuses new jobs; the queued and running
        ones go on (a slot() of a chat turn under way is still granted)."""
        with self._condition:
            self._draining = bool(draining)

    def counts(self):
        """(running, queued): what a shutdown that waits for the jobs waits for."""
        with self._condition:
            return len(self._running), len(self._queue)

    def job_ids(self):
        """(running, queued) job ids. A task holds a place here for each model call
        while it runs in its own queue, so the same id may be on both sides."""
        with self._condition:
            return ([item["job_id"] for item in self._running],
                    [item["job_id"] for item in self._queue])

    def draining(self):
        with self._condition:
            return self._draining

    def stop(self):
        with self._condition:
            self._stopped = True
            self._condition.notify_all()

    def _run(self):
        while True:
            with self._condition:
                while not self._queue and not self._stopped:
                    self._condition.wait()
                if self._stopped:
                    return
                item = self._next()
                self._queue.remove(item)
                self._running.append(item)
            try:
                if "granted" in item:
                    # A slot(): the holder runs in its own thread; wait for it.
                    item["granted"].set()
                    item["released"].wait()
                else:
                    with gpu_gate.work_class("task"):
                        item["worker"](*item["args"], cancel_event=item["cancel_event"])
            finally:
                with self._condition:
                    self._running.remove(item)
                    self._condition.notify_all()

    def _next(self):
        """The earliest queued item of a user with nothing running, else the earliest."""
        busy = {item["user"] for item in self._running}
        for item in self._queue:
            if item["user"] not in busy:
                return item
        return self._queue[0]