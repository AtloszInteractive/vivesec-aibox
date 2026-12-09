"""Folders and files the drive's owners leave out of the search (AC9).

A drive may hold files that must not become sources: a demo description with
the expected answers, a draft, a copy of an old version. Whoever keeps the
drive marks them by name: a folder or file whose name starts with one of the
markers (`ADAPTER_SOURCE_EXCLUDE`, by default `_kizart`, `_exclude`, `_udeluk`,
`_ausgeschlossen`) is left out, with everything below it. The rule lives on
the drive, next to the file, so every user, channel, chat, task and schedule
of the drive sees the same sources, and no client input is involved.

It can only take sources away, never add one: it is applied after the scope
and the ACL decided what the caller may read, and a file the user names or
selects is still read (as our own earlier outputs are, workpack.is_ai_output).
The comparison ignores case and accents (`_Kizárt` matches `_kizart`); the
drive's own name never counts.

Stdlib only.
"""
import os
import sys
import unicodedata

import corpus

ENV = "ADAPTER_SOURCE_EXCLUDE"
DEFAULT_MARKERS = ("_kizart", "_exclude", "_udeluk", "_ausgeschlossen")
OFF = frozenset(("off", "none", "0", "false", "no"))
MIN_LENGTH = 3
MAX_MARKERS = 20
MAX_LENGTH = 60


def fold(text):
    """Case and accent folded form of a name."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def parse(raw, warn=None):
    """The markers of a setting: unset or empty gives the defaults, `off` none.
    A marker that is shorter than MIN_LENGTH, holds a slash, a backslash or a
    `..`, or starts with a dot is dropped with a warning; when none is left the
    defaults apply."""
    warn = warn or (lambda message: sys.stderr.write("[adapter] %s\n" % message))
    value = (raw or "").strip()
    if not value:
        return DEFAULT_MARKERS
    if value.casefold() in OFF:
        return ()
    out = []
    for item in value.split(","):
        marker = item.strip()
        if not marker:
            continue
        if (len(marker) < MIN_LENGTH or len(marker) > MAX_LENGTH or "/" in marker
                or "\\" in marker or ".." in marker or marker.startswith(".")):
            warn("%s: marker %r ignored" % (ENV, marker))
            continue
        if fold(marker) not in out:
            out.append(fold(marker))
    if not out:
        warn("%s=%r has no valid marker: the defaults apply" % (ENV, raw))
        return DEFAULT_MARKERS
    return tuple(out[:MAX_MARKERS])


MARKERS = parse(os.environ.get(ENV))


def _below_root(path):
    """The segments of a drive-absolute path below its drive (or local room)
    root; every segment when the root is unknown."""
    clean = corpus.norm(str(path or ""))
    root = corpus.drive_root_of_path(clean)
    rest = clean[len(root) + 1:] if root and clean.startswith(root + "/") else clean
    return [part for part in rest.split("/") if part]


def is_excluded(path, markers=None):
    """Is `path` (a folder or file) marked, or inside a marked folder?"""
    markers = MARKERS if markers is None else tuple(fold(m) for m in markers)
    if not markers:
        return False
    return any(fold(part).startswith(markers) for part in _below_root(path))
