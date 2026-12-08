"""Which drives a ViVeSecBox user reaches, asked from the box itself.

Fallback scope source for a request whose `VVS-Drive` is the bare prefix and
that carries no `VVS-Other-Drives` header (the Office AI tile until late 2026-11;
since then it sends the header, and the probe does not run). The
box's `get-file` call (docs/aibox_patch_0902.md) returns a file only when the
named user may reach a drive that contains it, so fetching one small synced
file per drive in the user's name tells which drives are theirs.

Only a reply without `error` grants a drive. Any error -- the real box answers
`request` for an unknown user and `internal` for a missing file, and the
vocabulary is not part of the contract -- grants nothing. A drive without a
synced file cannot be asked and is left out.

Each answer costs one file transfer per drive, so the result is remembered per
user for a short time (`ttl`). It is the ONE scope source that is cached: a
user removed from a drive on the box keeps it here until the entry expires. A
change in the set of synced drives probes again at once, and a lost channel is
never remembered.
"""
import threading
import time

DEFAULT_TTL = 900.0
MAX_TTL = 3600.0
# get-file returns the whole file; a drive whose small files are all larger is
# not worth a scope decision.
MAX_PROBE_BYTES = 16 * 1024 * 1024
FILES_PER_DRIVE = 3


class ChannelDown(Exception):
    """The box could not be asked; the caller must not remember the answer."""


def parse_ttl(raw):
    """Seconds from a config value: DEFAULT_TTL when unset or invalid, clamped
    to [0, MAX_TTL]. 0 asks the box on every request."""
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_TTL
    if value != value:  # NaN
        return DEFAULT_TTL
    return max(0.0, min(MAX_TTL, value))


def probe_files(files, roots):
    """{drive root: [up to FILES_PER_DRIVE smallest file paths]} for every
    root that has a synced file small enough to fetch."""
    out = {}
    for root in roots:
        prefix = root.rstrip("/") + "/"
        mine = [f for f in files
                if (f.get("path") or "").startswith(prefix)
                and 0 < int(f.get("size") or 0) <= MAX_PROBE_BYTES]
        mine.sort(key=lambda f: (int(f.get("size") or 0), f.get("path")))
        if mine:
            out[root] = [f["path"] for f in mine[:FILES_PER_DRIVE]]
    return out


class DriveProbe:
    """`fetch(user, path)` returns the box's get-file reply header and raises
    ChannelDown when the box cannot be asked; `candidates()` returns
    {drive root: [probe file paths]}."""

    def __init__(self, fetch, candidates, ttl=DEFAULT_TTL, clock=time.monotonic,
                 log=None):
        self._fetch = fetch
        self._candidates = candidates
        self.ttl = ttl
        self._clock = clock
        self._log = log or (lambda _message: None)
        self._cache = {}  # user -> (expires, candidate roots, granted roots)
        self._locks = {}
        self._guard = threading.Lock()

    def _user_lock(self, user):
        with self._guard:
            return self._locks.setdefault(user, threading.Lock())

    def drives_for(self, user, fresh=False, strict=False):
        """The drives the box confirms for `user`. `fresh` asks the box even when a
        remembered answer is still valid (a scheduled run, F2: never on a cached
        grant); `strict` raises ChannelDown instead of granting nothing, so that the
        caller can tell an unreachable box from a lost right."""
        if not user:
            return []
        candidates = self._candidates() or {}
        roots = tuple(sorted(candidates))
        if not roots:
            return []
        # One probe per user at a time: the UI opens with several parallel
        # requests, and they should share one round of file transfers.
        with self._user_lock(user):
            hit = self._cache.get(user)
            if not fresh and hit and hit[1] == roots and self._clock() < hit[0]:
                return list(hit[2])
            try:
                granted = [root for root in roots
                           if self._reaches(user, candidates[root])]
            except ChannelDown as e:
                self._cache.pop(user, None)
                self._log("box probe for %r failed: %s" % (user, e))
                if strict:
                    raise
                return []
            if self.ttl > 0:
                self._cache[user] = (self._clock() + self.ttl, roots, tuple(granted))
            self._log("box probe for %r: %d of %d drives" % (user, len(granted), len(roots)))
            return granted

    def _reaches(self, user, paths):
        for path in paths:
            header = self._fetch(user, path) or {}
            if not header.get("error"):
                return True
        return False
