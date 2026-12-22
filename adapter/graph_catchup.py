"""The graph brought in line with the box's own files, once after start-up (E26).

What waits for the graph (new and changed files, deletes) waits in memory
(graph.Forwarder), so a restart loses it, and nobody can tell afterwards what
was in it. The box holds the files of its own rooms, so it can look: this
compares them with the documents of the graph, sends the missing and the changed
ones, and drops the documents of deleted files. Imported records have no file and
are never touched; neither is a drive whose files the box does not hold.

A missing document is worked out again, a wrongly dropped one is lost for the
users until then, so dropping needs certainty: the file is gone from the disk AND
from the mirror, and neither of them is empty as a whole (a volume that is not
mounted looks like one where everything was deleted). In doubt it is kept.

One file goes at a time, when the forwarder and the graph queue are empty. The
same content is tried ATTEMPTS times over the restarts: a file the graph cannot
read must not cost an extraction at every start.
"""
import hashlib
import json
import os
import sys
import threading
import time

import drivestore
import graph
from corpus import norm
from reprocess import wait_idle

ATTEMPTS = 3


class CatchUp:
    def __init__(self, client, forward, store, mirror, holds, corpus_id_of, doc_id_of,
                 locked=lambda: False, state_path=None, idle_wait=2.0, retry_seconds=30.0):
        """holds(path): the store is where the path's files live; locked(): the
        storage cannot be trusted now; doc_id_of(corpus_id, path)."""
        self.client = client
        self.forward = forward
        self.store = store
        self.mirror = mirror
        self.holds = holds
        self.corpus_id_of = corpus_id_of
        self.doc_id_of = doc_id_of
        self.locked = locked
        self.state_path = state_path
        self.idle_wait = idle_wait
        self.retry_seconds = retry_seconds
        self.cancel = threading.Event()

    def run(self):
        """One pass, waiting for the storage and the graph; the counts, or None
        when cancelled or the graph cannot list its documents."""
        while not self.cancel.is_set():
            # What the start-up itself queued (ACLs, own outputs) goes first.
            if not self.locked() and wait_idle(self.client, self.forward, self.cancel,
                                               self.idle_wait):
                try:
                    listed = self.client.post("/graph/document/list", {})["documents"]
                    return self._align(listed)
                except graph.GraphError as e:
                    if e.status not in (429, 502, 503, 504):
                        sys.stderr.write("[adapter] graph catch-up: not possible (%s)\n" % e)
                        return None
            self.cancel.wait(self.retry_seconds)
        return None

    def _align(self, listed):
        counts = {"checked": 0, "missing": 0, "changed": 0, "deleted": 0, "given_up": 0}
        known = {(corpus_id, norm(path)): digest for corpus_id, path, digest in listed}
        attempts, kept = self._load(), {}
        for path in sorted(norm(item["path"]) for item in self.mirror.files()):
            if self.cancel.is_set() or self.locked():
                return counts
            found = self._read(path)
            if found is None:
                continue
            corpus_id, digest = found
            counts["checked"] += 1
            have = known.get((corpus_id, path))
            # No digest: extracted before it was recorded; reprocessing lists those.
            if have is not None and (not have or have == digest):
                continue
            doc_id = self.doc_id_of(corpus_id, path)
            tried = attempts.get(doc_id)
            tries = tried[1] if tried and tried[0] == digest else 0
            kept[doc_id] = [digest, tries]
            if tries >= ATTEMPTS:
                counts["given_up"] += 1
                continue
            if not wait_idle(self.client, self.forward, self.cancel, self.idle_wait):
                return counts
            if self.locked():
                return counts
            if self._send(path, corpus_id, doc_id):
                counts["missing" if have is None else "changed"] += 1
                kept[doc_id] = [digest, tries + 1]
                self._save(dict(attempts, **kept))
        if kept != attempts:
            self._save(kept)
        for corpus_id, path, _ in listed:
            if self.cancel.is_set():
                break
            if self._gone(path):
                self.forward.drop_tree(path, corpus_id, False)
                counts["deleted"] += 1
                if self.store.kind(path) == "file":  # uploaded again in this very moment
                    self._send(path, corpus_id, self.doc_id_of(corpus_id, path))
        return counts

    def _read(self, path):
        """(corpus id, sha256) of a file the graph should hold, else None."""
        if not self.holds(path) or os.path.splitext(path)[1].lower() not in graph.GRAPH_EXTS \
                or (self.forward.exclude is not None and self.forward.exclude(path)):
            return None
        try:
            info = self.store.stat_file(path)
            if info is None or not 0 < info[0] <= self.forward.max_file_bytes:
                return None
            raw = self.store.read_bytes(path)
            return (self.corpus_id_of(path), hashlib.sha256(raw).hexdigest()) if raw else None
        except (drivestore.StoreError, OSError, ValueError):
            return None

    def _send(self, path, corpus_id, doc_id):
        """Queue the file as it is on the disk now. One replaced or deleted
        meanwhile is looked at again: its own update may already be queued, and
        this older copy must not come after it."""
        sent = False
        while True:
            before = self.store.stat_file(path)
            raw = self.store.read_bytes(path) if before is not None else None
            if raw is None:
                if sent:
                    self.forward.drop_tree(path, corpus_id, False)
                return False
            if not self.forward.file(path, corpus_id, doc_id, raw):
                return False
            sent = True
            if self.store.stat_file(path) == before:
                return True

    def _gone(self, path):
        """Whether the file behind a document was certainly deleted."""
        try:
            return bool(self.holds(path) and not self.locked()
                        and self.store.kind(path) is None
                        and not self.mirror.paths_under(path)
                        and self.store.rooms() and self.mirror.stats()["files"]
                        and not self.locked())
        except (drivestore.StoreError, OSError):
            return False

    # -- what was tried (document ids and digests only, no names) --------------------
    def _load(self):
        try:
            with open(self.state_path, encoding="utf-8") as handle:
                data = json.load(handle)
            return {k: [str(v[0]), int(v[1])] for k, v in data.items()}
        except (TypeError, ValueError, IndexError, AttributeError, OSError):
            return {}

    def _save(self, attempts):
        if not self.state_path:
            return
        tmp = self.state_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(attempts, handle)
            os.replace(tmp, self.state_path)
        except OSError as e:
            sys.stderr.write("[adapter] graph catch-up: state not saved (%s)\n" % e.strerror)


def loop(catchup, delay=60.0):
    """The start-up thread: the services settle first."""
    time.sleep(delay)
    started = time.time()
    try:
        counts = catchup.run()
    except Exception as e:  # noqa: BLE001 -- never take the adapter down
        sys.stderr.write("[adapter] graph catch-up failed: %s\n" % type(e).__name__)
        return None
    if counts:
        sys.stderr.write("[adapter] graph catch-up: %(checked)d files checked, %(missing)d missing "
                         "and %(changed)d changed sent, %(deleted)d deleted dropped, %(given_up)d "
                         "given up" % counts + " (%.0f s)\n" % (time.time() - started))
    return counts
