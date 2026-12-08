"""The active drive a user picked when the ViVeSecBox named none (R-K5).

The Office AI tile sends a bare `VVS-Drive: /storage/drives/` even from a room,
so the active drive (the save target, the file panel, the default search scope)
is the adapter's pick among the drives the caller is granted. The user may pick
another one of them in the app's header. The choice travels to the box once
(POST /api/v1/ui/scope/active) and is kept here per user: the tile's frame
socket carries no custom header and drops the query string of a GET, so a
per-request hint could not reach every call.

The stored value is a preference, never a grant: on every request it is
honoured only when it is one of the drives the caller is granted right then
(`pick`), else the first granted drive is active, as without a choice. It is
only consulted when the box named no drive; a drive the box names always wins.
"""
import json
import os
import threading
import time

import corpus

# A choice per user; the oldest ones go first beyond this.
MAX_ENTRIES = 5000


def key_of(caller):
    """The store key of a caller: its channel and user, so a local web user
    and a ViVeSecBox user of the same name never share a choice."""
    channel = "local" if getattr(caller, "local", False) else "vvs"
    return "%s:%s" % (channel, getattr(caller, "user", "") or "")


def pick(granted, chosen):
    """The granted root the choice names, or None (then the caller falls back
    to the first granted drive). Compared normalized; the granted entry is
    returned, never the stored string."""
    wanted = corpus.norm(str(chosen or "").strip())
    if not wanted:
        return None
    for root in granted or ():
        if corpus.norm(root) == wanted:
            return root
    return None


class DriveChoices:
    def __init__(self, path=None, clock=time.time):
        self.path = path or None
        self._clock = clock
        self._lock = threading.Lock()
        self._map = None

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        sessions = (env.get("ADAPTER_SESSION_DIR") or "").strip()
        # Beside the conversation threads, in a folder of its own: the session
        # store reads (and purges) the .json files of its own folder.
        return cls(os.path.join(sessions, "drive-choice", "choices.json") if sessions else None)

    def _load(self):
        if self._map is not None:
            return self._map
        self._map = {}
        if self.path and os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                for key, entry in (data or {}).items():
                    if isinstance(entry, dict) and isinstance(entry.get("drive"), str):
                        self._map[str(key)] = {"drive": entry["drive"],
                                               "at": float(entry.get("at") or 0)}
            except (OSError, ValueError, TypeError):
                self._map = {}
        return self._map

    def _save(self):
        if not self.path:
            return
        try:
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self._map, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass  # a preference: the session keeps it in memory

    def get(self, key):
        with self._lock:
            entry = self._load().get(key)
            return entry["drive"] if entry else None

    def set(self, key, drive):
        """Remember `drive` for `key`; an empty one forgets the choice."""
        with self._lock:
            entries = self._load()
            if drive:
                entries[key] = {"drive": corpus.norm(drive), "at": self._clock()}
                while len(entries) > MAX_ENTRIES:
                    del entries[min(entries, key=lambda k: entries[k]["at"])]
            elif entries.pop(key, None) is None:
                return
            self._save()

    def purge(self):
        """Forget every choice (factory reset)."""
        with self._lock:
            self._map = {}
            if self.path:
                try:
                    os.remove(self.path)
                except OSError:
                    pass


# -- "Search in" (R-K5, R-A2) ----------------------------------------------------------
# Where the user last chose to search: the active drive alone ("active", the default),
# every granted drive ("all") or some of them ("pick"). Kept per user (key_of) on the
# box, so it follows the user to another browser. A preference, never a grant: the
# app sends the drives it names as a narrowing of the request scope, which the box
# checks on every request, and the stored drives are only ever offered back when the
# caller is granted them right then (ScopeChoices.visible).
SCOPE_MODES = ("active", "all", "pick")
MAX_SCOPE_DRIVES = 64


def clean_scope(raw):
    """{mode, drives} of a request body, or ValueError. A pick names drive roots
    (normalized, no duplicates); the other modes name none."""
    if not isinstance(raw, dict):
        raise ValueError("expected {mode, drives}")
    mode = raw.get("mode")
    if mode not in SCOPE_MODES:
        raise ValueError("unknown mode %r" % (mode,))
    drives = raw.get("drives")
    if drives is None:
        drives = []
    if not isinstance(drives, list) or len(drives) > MAX_SCOPE_DRIVES \
            or not all(isinstance(d, str) for d in drives):
        raise ValueError("drives must be a list of at most %d paths" % MAX_SCOPE_DRIVES)
    if mode != "pick":
        return {"mode": mode, "drives": []}
    out = []
    for drive in drives:
        root = corpus.norm(drive.strip())
        if ".." in root.split("/") or corpus.drive_root_of_path(root) != root:
            raise ValueError("not a drive: %s" % drive[:200])
        if root not in out:
            out.append(root)
    if not out:
        raise ValueError("a pick names at least one drive")
    return {"mode": "pick", "drives": out}


def visible(choice, granted):
    """The stored `choice` within the `granted` drive roots: the picked drives
    the caller is not granted now are dropped; a pick left with none is the
    default (None)."""
    if not choice:
        return None
    if choice["mode"] != "pick":
        return {"mode": choice["mode"], "drives": []}
    kept = [root for root in (pick(granted, d) for d in choice["drives"]) if root]
    return {"mode": "pick", "drives": kept} if kept else None


class ScopeChoices(DriveChoices):
    """The "Search in" choice per user: {key: {mode, drives, at}}."""

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        sessions = (env.get("ADAPTER_SESSION_DIR") or "").strip()
        return cls(os.path.join(sessions, "drive-choice", "scope.json") if sessions else None)

    def _load(self):
        if self._map is not None:
            return self._map
        self._map = {}
        if self.path and os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                for key, entry in (data or {}).items():
                    try:
                        choice = clean_scope(entry)
                    except (ValueError, TypeError, AttributeError):
                        continue
                    self._map[str(key)] = dict(choice, at=float(entry.get("at") or 0))
            except (OSError, ValueError, TypeError):
                self._map = {}
        return self._map

    def get(self, key):
        with self._lock:
            entry = self._load().get(key)
            return {"mode": entry["mode"], "drives": list(entry["drives"])} if entry else None

    def set(self, key, choice):
        """Remember a cleaned `choice` for `key`; None forgets it."""
        with self._lock:
            entries = self._load()
            if choice:
                entries[key] = {"mode": choice["mode"], "drives": list(choice["drives"]),
                                "at": self._clock()}
                while len(entries) > MAX_ENTRIES:
                    del entries[min(entries, key=lambda k: entries[k]["at"])]
            elif entries.pop(key, None) is None:
                return
            self._save()
