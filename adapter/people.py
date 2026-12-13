"""Who is who (AI13): the readable name of a user id, and the name a user's output folder bears.

The box keeps users by id (`local:anna`, `vvs-ca36bf52e9`), but a person reads names. Every
request that carries a display name (the identity assertion, the linked local account) tells it
here; a schedule's owner, who paused it, who asked for a restart and the event log show the name
for the id they stored (read-time, so a record written before this follows the person's name, and
a rename shows everywhere). A user never seen with a name stays the id.

The same file holds each user's output folder name for the standalone box
(`<room>/<result folder>/<folder>/`, own_outputs). The folder is the user's name, made safe for
a file name, and extended with the id when another user already holds that name (or when the name
spells another user's old id-named folder). A folder, once given, stays the user's for good: a
rename does not move the files, and the folder ACL (own_outputs.private_rule) keeps naming the
same owner. Without a writable file nothing is assigned and the id-named folder is used: a folder
name is only handed out when it can be remembered across a restart.

Stdlib only.
"""
import hashlib
import json
import os
import threading
import unicodedata
import uuid

import own_outputs

FILE = "people.json"
MAX_NAME = 120
MAX_FOLDER_BYTES = 120
_FORBIDDEN = '<>:"/\\|?*'
_RESERVED = frozenset(["con", "prn", "aux", "nul"]
                      + ["com%d" % n for n in range(1, 10)] + ["lpt%d" % n for n in range(1, 10)])


def _cf(user):
    return str(user or "").strip().casefold()


def clean_name(raw):
    """A display name: one trimmed line, or ''."""
    if not isinstance(raw, str):
        return ""
    text = unicodedata.normalize("NFC", " ".join(raw.split()))
    if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in text):
        return ""
    return text[:MAX_NAME].strip()


def folder_base(name):
    """`name` as a folder name every file system takes (drivestore.check_segment and the
    ViVeSecBox's drives alike), or None when nothing readable is left."""
    text = "".join("_" if ch in _FORBIDDEN or unicodedata.category(ch) in ("Cc", "Cf")
                   else ch for ch in clean_name(name))
    text = " ".join(text.split()).strip(" .")
    while len(text.encode("utf-8")) > MAX_FOLDER_BYTES:
        text = text[:-1]
    text = text.strip(" .")
    if not text or not text.strip("_ "):
        return None
    if text.split(".")[0].strip().casefold() in _RESERVED:
        text += "_"
    return text


class People:
    def __init__(self, path=None):
        self.path = path or None
        self._lock = threading.RLock()
        self._names = {}
        self._folders = {}
        self._owners = {}
        self._load()

    @classmethod
    def from_env(cls, env=None):
        """`people.json` beside ADAPTER_JOBS_DIR (the box's persistent data folder); none
        without a job store, and then no output folder is named after a user."""
        env = env if env is not None else os.environ
        jobs = (env.get("ADAPTER_JOBS_DIR", "") or "").strip().rstrip("/\\")
        return cls(os.path.join(os.path.dirname(jobs), FILE) if jobs else None)

    def _load(self):
        if not self.path:
            return
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for user, name in (data.get("names") or {}).items():
            if isinstance(user, str) and isinstance(name, str) and clean_name(name):
                self._names[_cf(user)] = clean_name(name)
        for user, folder in (data.get("folders") or {}).items():
            if isinstance(user, str) and isinstance(folder, str) and folder:
                self._folders[_cf(user)] = folder
                self._owners[folder.casefold()] = _cf(user)

    def _save(self):
        """True when the state is on the disk."""
        if not self.path:
            return False
        tmp = "%s.%s.tmp" % (self.path, uuid.uuid4().hex[:8])
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"names": self._names, "folders": self._folders}, handle,
                          ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # -- names ---------------------------------------------------------------------
    def remember(self, user, name):
        """Note the display name `user` was seen with (never the id itself)."""
        key, name = _cf(user), clean_name(name)
        if not key or not name or name.casefold() == key:
            return
        with self._lock:
            if self._names.get(key) != name:
                self._names[key] = name
                self._save()

    def name_of(self, user):
        with self._lock:
            return self._names.get(_cf(user), "")

    def display(self, user):
        """The name of `user`, else the stored id as it is (None stays None)."""
        if user is None:
            return None
        return self.name_of(user) or user

    # -- output folders --------------------------------------------------------------
    def owner_of_folder(self, folder):
        """The user a given (name) folder was assigned to, or None."""
        with self._lock:
            return self._owners.get(str(folder or "").casefold())

    def folder_for(self, user):
        """The folder name of `user`'s outputs: the one given earlier, else a new one from
        the user's name. None when the user has no name or the assignment cannot be kept;
        the caller then uses the id-named folder."""
        key = _cf(user)
        with self._lock:
            if key in self._folders:
                return self._folders[key]
            base = folder_base(self._names.get(key, ""))
            if base is None or not self.path:
                return None
            candidate = base
            tries = 0
            while self._taken(candidate, key):
                tries += 1
                tag = own_outputs.owner_key(user) or ""
                if not tag or len(tag) > 40:
                    tag = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
                candidate = "%s (%s%s)" % (base, tag, "" if tries == 1 else "-%d" % tries)
            self._folders[key] = candidate
            self._owners[candidate.casefold()] = key
            if not self._save():
                del self._folders[key]
                del self._owners[candidate.casefold()]
                return None
            return candidate

    def _taken(self, candidate, key):
        holder = self._owners.get(candidate.casefold())
        if holder is not None and holder != key:
            return True
        old = own_outputs.owner_of(candidate)
        return old is not None and old != key
