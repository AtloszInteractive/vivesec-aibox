"""Which stored conversation namespaces a request may show (R-K10).

Named threads are kept per (user, history namespace), and the namespace is the
entitled scope of the request: the raw active drive for a single drive, or a
digest of the ordered drive roots for several (scope.Scope.session_scope). That
scope changes with how the ViVeSecBox opens the tile -- from a drive or from its
root, with more or fewer drives granted, in another order -- so on its own it
would hide every earlier thread after such a change.

A thread of another namespace of the same user and profile is shown when every
drive that could have grounded it is still in the request's entitled scope: its
own drive selection, or else all roots of its namespace. It can then only be
continued narrowed to those drives (thread_view), so its history never reaches
a scope it was not built in, and it never gains answers from drives outside it.

The roots of a namespace are kept next to its threads (conversations.SCOPE_FILE).
For a namespace written by an earlier build they are recovered here: a drive
path is its own root, a digest is matched against the ordered subsets of the
request's drives. A namespace whose roots cannot be recovered stays hidden.
"""
import itertools
import threading

import chat_policy
import corpus
import scope

# Matching a digest tries every ordered subset of the request's drives:
# 8 drives are ~110 000 digests, more are not tried (the namespace stays hidden).
MAX_INFER_DRIVES = 8
_MISSES_MAX = 1024
_misses = set()
_misses_lock = threading.Lock()


def base_scope(namespace, profile):
    """The scope string inside a history namespace of `profile`, or None when
    the namespace belongs to another profile (chat_policy.history_scope)."""
    namespace = namespace or ""
    prefix = chat_policy.history_scope("", profile)
    if prefix:
        return namespace[len(prefix):] if namespace.startswith(prefix) else None
    # The grounded namespace is the bare scope; every other profile's starts
    # with a NUL, which no drive path or digest does.
    return None if namespace.startswith("\x00") else namespace


def _drive_root(value):
    root = corpus.norm(value or "")
    try:
        corpus.corpus_id_of_drive(root)
    except ValueError:
        return None
    return root


def matches(scope_string, roots):
    """Do `roots` (ordered) produce this scope string? Stored roots are checked
    with this before they are trusted."""
    roots = tuple(roots or ())
    if not roots:
        return False
    if scope_string.startswith(scope.HASHED_SCOPE_PREFIX):
        return len(roots) > 1 and scope.hashed_session_scope(roots) == scope_string
    return len(roots) == 1 and _drive_root(scope_string) == roots[0]


def infer_roots(scope_string, candidates):
    """The ordered roots of a namespace an earlier build wrote, recovered from
    the drives of the current request; None when they are not all among them."""
    if not scope_string.startswith(scope.HASHED_SCOPE_PREFIX):
        root = _drive_root(scope_string)
        return (root,) if root else None
    pool = tuple(dict.fromkeys(corpus.norm(c) for c in candidates or () if c))
    if len(pool) < 2 or len(pool) > MAX_INFER_DRIVES:
        return None
    miss = (scope_string, frozenset(pool))
    with _misses_lock:
        if miss in _misses:
            return None
    for size in range(2, len(pool) + 1):
        for arrangement in itertools.permutations(pool, size):
            if scope.hashed_session_scope(arrangement) == scope_string:
                return arrangement
    with _misses_lock:
        if len(_misses) >= _MISSES_MAX:
            _misses.clear()
        _misses.add(miss)
    return None


def thread_view(stored_drives, roots, allowed):
    """The drive selection a thread of a namespace with `roots` may be shown and
    continued with in a request entitled to `allowed`, or None when it must stay
    hidden there. [] = not narrowed (the namespace covers exactly `allowed`)."""
    allowed = set(allowed or ())
    stored = sorted(set(stored_drives or ()))
    grounding = set(stored) or set(roots or ())
    if not grounding or not grounding <= allowed:
        return None
    if stored:
        return stored
    return [] if set(roots) == allowed else sorted(set(roots))
