"""The box's own outputs (AH6): never a source, and private to whoever saved them.

What the box writes for a user -- a saved answer, a dossier, an investigation
export, an approved task result -- lies in the room's result folder
(`ADAPTER_TASK_RESULT_FOLDER`, `agent_outputs`) or in the ViVeSecBox's save
folder (workpack.is_ai_output). Read again as a source, it multiplied what it
was made from: every export added each person once more to the next export and
to the graph, with the requester's id and the audit id as "entities".

  * `is_own_output(path, ...)`: the server's one test. The graph never gets such
    a file (graph.Forwarder.exclude); on a standalone box the RAG does not index
    it either (service._index_content), and what got in earlier is dropped at
    start-up (service._own_outputs_sweep). Nothing is deleted from the disk.
  * On a standalone box (Matrix) each user saves into their own folder,
    `<room>/<result folder>/<folder>/` (the user's name, people.People.folder_for, AI13;
    the id-named `owner_key(user)` for a user without a name and for older folders).
    `private_rule` gives that folder
    an ACL of its own -- the owner and the administrators (`role:admin`), not
    inherited -- inside the one ACL policy (acl.Policy.private_rule), so the
    listing, the download, the search, the RAG and the graph all apply it.
    A file directly in the result folder (saved before AH6: whose it is cannot
    be told from its path) is the administrators' only.

Stdlib only.
"""
import re

import acl
import corpus
import workpack

ADMIN_PRINCIPAL = "role:admin"
SOURCE = "own_outputs"
# Folder names of a store segment are at most 255 bytes (drivestore).
MAX_KEY_BYTES = 200
_SAFE = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-@")
_KEY = re.compile(r"(?:[a-z0-9_@.\-]|~[0-9a-f]{2})+")


def owner_key(user):
    """The folder name of a user's outputs: the user id, case folded, with every
    character outside [a-z0-9_-@] (and a leading or trailing dot) written as
    `~xx` per UTF-8 byte -- readable for the usual ids (`vvs-ca36bf52e9`), one
    folder per user and reversible (owner_of). None for an empty or too long id."""
    text = str(user or "").strip().casefold()
    if not text:
        return None
    out = []
    for index, ch in enumerate(text):
        if ch in _SAFE or (ch == "." and 0 < index < len(text) - 1):
            out.append(ch)
        else:
            out.extend("~%02x" % byte for byte in ch.encode("utf-8"))
    key = "".join(out)
    return key if len(key) <= MAX_KEY_BYTES else None


def owner_of(key):
    """The user id a folder name stands for, or None when it is not one that
    owner_key writes (such a folder is the administrators' only)."""
    key = str(key or "").casefold()
    if not _KEY.fullmatch(key):
        return None
    raw = bytearray()
    index = 0
    while index < len(key):
        if key[index] == "~":
            raw.append(int(key[index + 1:index + 3], 16))
            index += 3
        else:
            raw.extend(key[index].encode("ascii"))
            index += 1
    try:
        user = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return user if owner_key(user) == key else None


def is_own_output(path, result_folder, drive_root=None):
    """Is `path` (drive-absolute) one of the box's own outputs?"""
    path = corpus.norm(path or "")
    root = drive_root or corpus.drive_root_of_path(path)
    return workpack.is_ai_output(path, result_folder, [root] if root else ())


def user_folder(result_folder, user):
    """`<result folder>/<owner_key>` below a room, or None without a usable key."""
    key = owner_key(user)
    name = str(result_folder or "").strip("/")
    if not key or not name or "/" in name:
        return None
    return "%s/%s" % (name, key)


def user_folder_named(result_folder, folder):
    """`<result folder>/<folder>` for a folder name given to a user (people.People), or
    None when it is not one plain name."""
    name = str(result_folder or "").strip("/")
    if not folder or not name or "/" in name or "/" in folder:
        return None
    return "%s/%s" % (name, folder)


def private_rule(result_folder, holds=lambda root: True, assigned=lambda folder: None):
    """`node_path -> acl.NodeAcl or None` for acl.Policy.private_rule: the
    nodes directly in the top-level result folder of a room `holds(root)`
    accepts. A user's folder admits its owner and the administrators; any other
    name there (a file saved before AH6, a folder no user owns) only the
    administrators. `assigned(folder)` names the owner of a folder given by name
    (people.People.owner_of_folder); it wins over the id-named folder reading.
    None when the result folder is not one plain name."""
    name = str(result_folder or "").strip("/").casefold()
    if not name or "/" in name:
        return None

    def rule(node_path):
        root = corpus.drive_root_of_path(node_path)
        if not root or node_path == root or not node_path.startswith(root + "/"):
            return None
        parts = node_path[len(root) + 1:].split("/")
        if len(parts) != 2 or parts[0].casefold() != name or not holds(root):
            return None
        allow = [ADMIN_PRINCIPAL]
        owner = assigned(parts[1]) or owner_of(parts[1])
        principal = acl.normalize_principal("user:%s" % owner) if owner else None
        if principal:
            allow.append(principal)
        return acl.NodeAcl(allow=allow, inherit=False, source=SOURCE)

    return rule
