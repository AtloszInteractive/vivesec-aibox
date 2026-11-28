"""Drive -> corpus_id derivation for the adapter.

The ViVeSec v2 front speaks in absolute ViVeSecBox paths
(`/storage/drives/<drive>/...`) and a `VVS-Drive` header
(`/storage/drives/<drive>/`). The RAG contract speaks in `corpus_id`. This
module is the single place that maps a drive root to a stable corpus_id.

Collision-free by design: the corpus_id carries a hash of the *full normalized
drive root*, so a drive literally named `beta-dev-2` and a drive named
`beta dev 2` (whose readable slug also becomes `beta-dev-2`) never collapse to
the same corpus. The readable slug is kept as a human-friendly prefix only.

A paired box (P3) may also hold its own rooms for local accounts, under
`ADAPTER_LOCAL_PREFIX` (e.g. `/storage/local/<room>`). The two namespaces are
disjoint: the ViVeSecBox sync never writes a local path, and a local room can
never be mistaken for a drive.
"""
import base64
import hashlib
import os
import re
import sys

# The virtual absolute root under which every drive lives on the ViVeSecBox.
DRIVE_PREFIX = os.environ.get("ADAPTER_DRIVE_PREFIX", "/storage/drives")


def norm(path):
    """Strip a single trailing slash (the VVS-Drive header ends in '/',
    stored paths do not), preserving a bare root."""
    if not path:
        return path
    if len(path) > 1 and path.endswith("/"):
        return path.rstrip("/")
    return path


def parse_local_prefix(raw, drive_prefix, warn=None):
    """The root of the box's own rooms, or "" (no local rooms). A prefix that is
    not absolute, or that equals or nests with the drive prefix, would let one
    namespace reach into the other: it turns the local rooms off."""
    value = norm((raw or "").strip())
    if not value:
        return ""
    drives = norm(drive_prefix or "")
    problem = None
    if not value.startswith("/") or value == "/" \
            or any(part in ("", ".", "..") for part in value[1:].split("/")):
        problem = "is not a canonical absolute path"
    elif value == drives or value.startswith(drives + "/") or drives.startswith(value + "/"):
        problem = "overlaps the drive prefix %s" % drives
    if problem:
        (warn or (lambda message: sys.stderr.write("[adapter] %s\n" % message)))(
            "ADAPTER_LOCAL_PREFIX=%r %s: local rooms off" % (raw, problem))
        return ""
    return value


# The root of the box's own rooms on a paired box; "" when there are none.
LOCAL_PREFIX = parse_local_prefix(os.environ.get("ADAPTER_LOCAL_PREFIX"), DRIVE_PREFIX)


def decode_vvs_drive(raw):
    """Decode a `VVS-Drive` header value to its UTF-8 path.

    Per ViVeSec v2 the ViVeSecBox sends the drive path as urlsafe base64 of the
    UTF-8 bytes, so spaces / '?' / unicode travel safely in an HTTP header
    (e.g. `L3N0b3JhZ2UvZHJpdmVzL8WRemlrw6lzIGJldHM_Lw==` -> `/storage/drives/őzikés bets?/`).
    Padding is tolerated. Raises ValueError on a malformed value.
    """
    if not raw:
        raise ValueError("empty VVS-Drive header")
    s = raw.strip()
    s += "=" * ((-len(s)) % 4)  # restore stripped base64 padding
    try:
        return base64.urlsafe_b64decode(s.encode("ascii")).decode("utf-8")
    except Exception as e:  # noqa: BLE001
        raise ValueError("invalid VVS-Drive encoding (expected urlsafe base64): %s" % e)


def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "drive"


def prefixes():
    """The roots rooms live under: the drives, then the local rooms if any."""
    out = [norm(DRIVE_PREFIX)]
    if LOCAL_PREFIX:
        out.append(norm(LOCAL_PREFIX))
    return out


def is_local(path):
    """True for a path in the box's own rooms (or their bare prefix)."""
    if not LOCAL_PREFIX or not path:
        return False
    p = norm(str(path))
    local = norm(LOCAL_PREFIX)
    return p == local or p.startswith(local + "/")


def drive_root_of_path(path):
    """Return the drive (or local room) root for an absolute path, or None if
    the path is under neither prefix or is a bare prefix itself."""
    p = norm(path)
    for prefix in prefixes():
        if p == prefix or not p.startswith(prefix + "/"):
            continue
        rest = p[len(prefix) + 1:]
        if not rest:
            return None
        drive_name = rest.split("/", 1)[0]
        return prefix + "/" + drive_name
    return None


def corpus_id_of_drive_root(drive_root):
    root = norm(drive_root)
    name = root.rsplit("/", 1)[-1]
    digest = hashlib.sha1(root.encode("utf-8")).hexdigest()[:8]
    return "%s-%s" % (_slug(name), digest)


def corpus_id_of_path(path):
    """corpus_id for a sync path (file/dir). Raises ValueError if the path is
    not under the drive prefix."""
    root = drive_root_of_path(path)
    if root is None:
        raise ValueError("path not under drive prefix %s: %s" % (DRIVE_PREFIX, path))
    return corpus_id_of_drive_root(root)


def corpus_id_of_box_path(path):
    """corpus_id for a path the ViVeSecBox names (index sync): a drive path
    only, never one of the box's own rooms."""
    if is_local(path):
        raise ValueError("path in the box's own rooms: %s" % path)
    return corpus_id_of_path(path)


def corpus_id_of_drive(vvs_drive):
    """corpus_id for a `VVS-Drive` header value (`/storage/drives/<name>/`) or
    a local room root."""
    root = norm(vvs_drive)
    if not root or not any(root.startswith(prefix + "/") for prefix in prefixes()):
        raise ValueError("invalid VVS-Drive: %s" % vvs_drive)
    return corpus_id_of_drive_root(root)


def doc_id_of(tenant_id, corpus_id, path):
    """The doc_id the RAG gives a file (rag_service/store.py `_doc_id`); the graph
    keeps the same id, so a file the adapter sends itself must carry it too."""
    raw = "%s\x00%s\x00%s" % (tenant_id, corpus_id, norm(path))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
