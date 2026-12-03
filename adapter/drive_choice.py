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
