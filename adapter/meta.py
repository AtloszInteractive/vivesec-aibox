"""Metadata mirror for the adapter.

The ViVeSec v2 sync protocol needs `/index/get` and `/index/get/children` so the
ViVeSecBox can diff its filesystem against what the AIBox already has (by mtime +
size). The RAG contract intentionally has NO listing endpoint (it is a pure
index/retrieve service). So the adapter keeps its own lightweight mirror of the
document metadata it has pushed, and answers the diff-sync reads from here.

This is the right separation: the ViVeSec-v2-specific bookkeeping lives in the
adapter, the RAG service stays contract-pure and drop-in swappable.

Stores only {path, file, mtime, size} — never content. Segment-aware prefix
logic mirrors the AIBox index so a `beta` drive never matches `beta dev 2`.

E03: the node ACLs the ViVeSecBox sends with the sync are kept beside the
entries (`acl_of`), never inside them, so `/index/get` answers exactly what it
answered before. The listing reads accept a `visible` predicate, applied
BEFORE the limit, so a capped result never counts hidden entries.
"""
import json
import os
import sys
import threading

from corpus import norm


def under(path, prefix):
    prefix = norm(prefix)
    return path == prefix or path.startswith(prefix + "/")


class MetaMirror:
    def __init__(self, persist_path=None, save_delay=0.0):
        """`save_delay` > 0 coalesces writes: the first change arms a timer and
        everything changed within `save_delay` seconds goes out in one save
        (flush() forces it, e.g. at shutdown). 0 saves right after each change."""
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()  # one disk write at a time
        self._dirty = False
        self._timer = None
        self.save_delay = max(0.0, float(save_delay or 0.0))
        self._docs = {}  # path -> {path, file, mtime, size}
        self._acl = {}   # path -> canonical node ACL (acl.canonical)
        self.persist_path = persist_path
        if persist_path and os.path.exists(persist_path):
            self._load()

    def _mark_dirty(self):
        """Call under self._lock after a change; follow with _commit() once the lock is released."""
        self._dirty = True

    def _commit(self):
        if not self.persist_path:
            return
        if self.save_delay <= 0:
            self.flush()
            return
        with self._lock:
            if self._timer is not None:
                return
            self._timer = threading.Timer(self.save_delay, self._timed_flush)
            self._timer.daemon = True
            self._timer.start()

    def _timed_flush(self):
        with self._lock:
            self._timer = None
        try:
            self.flush()
        except Exception as exc:  # still dirty: the next change or flush retries
            print("meta mirror save failed: %s" % exc, file=sys.stderr)
            self._commit()

    def flush(self):
        """Write the mirror if it changed. The data lock is held only for a
        shallow snapshot (entries are replaced, never mutated in place); the
        serialisation and the disk write run outside it, via tmp + replace."""
        if not self.persist_path:
            return
        with self._save_lock:
            with self._lock:
                if not self._dirty:
                    return
                self._dirty = False
                docs, acl = dict(self._docs), dict(self._acl)
            tmp = self.persist_path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump({"docs": docs, "acl": acl}, fh)
                os.replace(tmp, self.persist_path)
            except BaseException:
                with self._lock:
                    self._dirty = True
                raise

    def _load(self):
        with open(self.persist_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self._docs = data.get("docs", {})
        self._acl = data.get("acl", {}) or {}

    # -- read side -----------------------------------------------------------
    def get(self, path):
        with self._lock:
            meta = self._docs.get(norm(path))
            return dict(meta) if meta else None

    def get_children(self, path, visible=None):
        base = norm(path)
        prefix = base + "/"
        out = []
        with self._lock:
            for p, meta in self._docs.items():
                if p == base or not p.startswith(prefix):
                    continue
                if "/" not in p[len(prefix):]:  # immediate child only
                    if visible is not None and not visible(p):
                        continue
                    out.append(dict(meta))
        return out

    def acl_of(self, path):
        with self._lock:
            return self._acl.get(norm(path or ""))

    def set_acl(self, path, node_acl):
        """Store (or with None clear) one node's sync ACL. True when it changed."""
        path = norm(path)
        with self._lock:
            if self._acl.get(path) == node_acl:
                return False
            if node_acl is None:
                self._acl.pop(path, None)
            else:
                self._acl[path] = node_acl
            self._mark_dirty()
        self._commit()
        return True

    def paths_under(self, path):
        """Every known path at or under `path` (ACL resync)."""
        base = norm(path)
        with self._lock:
            return [p for p in self._docs if under(p, base)]

    def count_files_under(self, roots):
        """{root: number of files at or under it} in one pass under one lock, so
        a listing of many drives does not queue for the lock once per file
        behind a sync (AK26)."""
        bases = {norm(r): 0 for r in roots}
        with self._lock:
            for p, meta in self._docs.items():
                if not meta.get("file"):
                    continue
                for base in bases:
                    if p == base or p.startswith(base + "/"):
                        bases[base] += 1
        return bases

    def files(self):
        """Every synced file's {path, file, mtime, size} (graph catch-up)."""
        with self._lock:
            return [dict(m) for m in self._docs.values() if m.get("file")]

    def find(self, prefix, pattern, files_only=True, limit=50, visible=None):
        """Filename lookup under `prefix` (the #search files quick action):
        case-insensitive substring match on the basename; empty pattern lists
        everything under the prefix. Sorted by path, capped at `limit`."""
        base = norm(prefix)
        pat = (pattern or "").strip().lower()
        out = []
        with self._lock:
            for p, meta in sorted(self._docs.items()):
                if not under(p, base) or p == base:
                    continue
                if files_only and not meta.get("file"):
                    continue
                name = p.rsplit("/", 1)[-1].lower()
                if pat and pat not in name:
                    continue
                if visible is not None and not visible(p):
                    continue
                out.append(dict(meta))
                if len(out) >= limit:
                    break
        return out

    def stats(self):
        with self._lock:
            files = sum(1 for m in self._docs.values() if m.get("file"))
            dirs = sum(1 for m in self._docs.values() if not m.get("file"))
            return {"documents": len(self._docs), "files": files, "directories": dirs}

    # -- write side ----------------------------------------------------------
    def upsert(self, path, file, mtime, size):
        path = norm(path)
        with self._lock:
            self._docs[path] = {"path": path, "file": bool(file),
                                "mtime": mtime, "size": size}
            self._mark_dirty()
        self._commit()

    def drop_tree(self, path, keep_exact=False):
        base = norm(path)
        removed = 0
        with self._lock:
            victims = []
            for p in self._docs:
                if not under(p, base):
                    continue
                if keep_exact and p == base:
                    continue
                victims.append(p)
            for p in victims:
                del self._docs[p]
                removed += 1
            for p in [p for p in self._acl if under(p, base) and not (keep_exact and p == base)]:
                del self._acl[p]
            self._mark_dirty()
        self._commit()
        return removed

    def clear(self):
        """Drop every mirrored document (factory reset). Returns the count."""
        with self._lock:
            removed = len(self._docs)
            self._docs = {}
            self._acl = {}
            self._mark_dirty()
        self._commit()
        return removed
