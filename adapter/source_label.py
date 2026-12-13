"""A source path as a reader sees it: drive › folder › file name.

The RAG and the graph keep a document under its storage path
(/storage/drives/<drive>/<folder>/<file>, a room under the local prefix, a
structured record under <drive>/<folder>/~records/<source>/<name>). Outputs
(dossier, investigation export) show the readable form and never the storage
path or the internal records folder; a record named by its hash reads as its
source.
"""
import re

import corpus
import record_rag
SEP = " \u203a "
_RECORD_HASH = re.compile(r"[0-9a-f]{16}")


def _under(path, prefix):
    prefix = corpus.norm(prefix or "")
    if prefix and path.startswith(prefix + "/"):
        return path[len(prefix) + 1:]
    return None


def readable(path):
    """`drive › folder › file` of a storage path; any other text is returned as is
    (a bare name, a doc id), trimmed. The `~records` folder is dropped: a record
    reads `drive › folder › source › record`."""
    text = str(path or "").strip()
    if not text:
        return ""
    rest = None
    for prefix in corpus.prefixes():
        rest = _under(text, prefix)
        if rest is not None:
            break
    if rest is None:
        return text
    rest_parts = [p for p in rest.split("/") if p]
    if record_rag.RECORDS_DIR in rest_parts:
        # A structured record is named by its hash (structured_import.doc_path):
        # the reader sees the source it came from, not the internal id.
        parts = [p for p in rest_parts if p != record_rag.RECORDS_DIR]
        if len(parts) > 1 and _RECORD_HASH.fullmatch(parts[-1]):
            parts.pop()
    else:
        parts = rest_parts
    return SEP.join(parts) if parts else text
