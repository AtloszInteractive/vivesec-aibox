"""Work packs of the use case test set (A3): what the office agent starts from.

    python usecase_eval.py pack --set v2 [--uc UC07] [--out <folder>] [--describe]

The set's folder is mapped onto a drive (`/storage/drives/usecase-<set>`) and
each case's work pack is built the way the adapter builds it
(adapter/workpack.py): the case folder is named, its expected results folder
(`elvart_eredmeny`) is the result folder and must stay out, and the
extraction runs in process (rag_service/document_extract.py, the code behind
/rag/extract_document). The pack must hold exactly the case's source files.

No box and no model: this checks the inventory, the limits, the extraction and
the table load, and shows the description the planner would read. The
description quotes the confidential test documents: `--out` follows the rule
of `run`.
"""
from __future__ import annotations

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADAPTER = os.path.join(ROOT, "adapter")
for _path in ("adapter", "poc", "rag_service"):
    _path = os.path.join(ROOT, _path)
    if _path not in sys.path:
        sys.path.insert(0, _path)

# harness/corpus.py and adapter/corpus.py share a name; the work pack needs the adapter's.
_corpus = sys.modules.get("corpus")
if _corpus is not None and os.path.dirname(os.path.abspath(_corpus.__file__)) != ADAPTER:
    raise ImportError("harness/corpus.py is already loaded: build work packs in a process "
                      "of their own")

import corpus  # noqa: E402
import document_extract  # noqa: E402
import scope  # noqa: E402
import workpack  # noqa: E402
from tablestore import TableStore  # noqa: E402

RESULT_FOLDER = "elvart_eredmeny"


def local_extractor():
    """`extract(path, content, max_rows)` in process, failing the way
    /rag/extract_document answers."""
    def extract(path, content, max_rows):
        try:
            document = document_extract.extract_document(content, path.rsplit("/", 1)[-1],
                                                         max_rows=max_rows)
        except document_extract.TooLarge as e:
            raise workpack.ExtractFailed(413, str(e))
        except document_extract.UnsupportedFormat as e:
            raise workpack.ExtractFailed(415, str(e))
        except document_extract.ExtractionError as e:
            raise workpack.ExtractFailed(422, str(e))
        return document_extract.to_json(document)
    return extract


def drive(set_id: str) -> str:
    return "/storage/drives/usecase-" + set_id


def case_folder(case) -> str:
    return "%s/%s" % (drive(case.set_id), os.path.basename(case.folder))


def compare(case, pack) -> dict:
    """The pack against the case's source files: what is in the pack but not a
    source (`extra`), and what is a source but not in the pack (`missing`)."""
    expected = {corpus.norm("%s/forras/%s" % (case_folder(case), os.path.basename(path)))
                for path in case.sources}
    got = {pack_file.path for pack_file in pack.files}
    return {"extra": sorted(got - expected), "missing": sorted(expected - got)}


def build_pack(case, limits=None, extract=None):
    """(pack, store) of one case, the pack's tables loaded into the store; the
    caller closes the store. Raises workpack.WorkPackError."""
    if not case.folder:
        raise workpack.WorkPackError("missing", "the case has no folder")
    root = drive(case.set_id)
    store = TableStore()
    try:
        pack = workpack.build(workpack.LocalSource(os.path.dirname(case.folder), root),
                              [case_folder(case)], scope.resolve(root),
                              extract or local_extractor(), result_folder=RESULT_FOLDER,
                              limits=limits)
        pack.load(store)
    except BaseException:
        store.close()
        raise
    return pack, store


def pack_record(case, limits=None, extract=None):
    """(record, description) of one case; the description is None when the
    pack could not be built (the record then carries the error)."""
    record = {"case": case.case_id, "ok": False, "pack": None, "check": None, "error": None,
              "seconds": None}
    started = time.monotonic()
    try:
        pack, store = build_pack(case, limits, extract)
    except workpack.WorkPackError as e:
        record["error"] = e.as_dict()
        record["seconds"] = round(time.monotonic() - started, 3)
        return record, None
    try:
        description = pack.describe(store)
    finally:
        store.close()
        record["seconds"] = round(time.monotonic() - started, 3)
    record["pack"] = pack.as_dict()
    record["check"] = compare(case, pack)
    record["ok"] = not record["check"]["extra"] and not record["check"]["missing"]
    return record, description


def summary_markdown(records: list) -> str:
    lines = ["| Case | Files | Unreadable | Tables | Rows | KB | Left out | Seconds | Check |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for record in records:
        pack, check, error = record["pack"], record["check"], record["error"]
        seconds = "-" if record["seconds"] is None else "%.1f" % record["seconds"]
        if pack is None:
            lines.append("| %s | - | - | - | - | - | - | %s | %s: %s |" % (
                record["case"], seconds, error["error"], error["message"]))
            continue
        files = pack["files"]
        unreadable = [f for f in files if f["status"] == workpack.UNREADABLE]
        notes = []
        if check["extra"]:
            notes.append("not a source: %s" % ", ".join(check["extra"]))
        if check["missing"]:
            notes.append("source left out: %s" % ", ".join(check["missing"]))
        lines.append("| %s | %d | %s | %d | %d | %.0f | %d | %s | %s |" % (
            record["case"], len(files),
            ", ".join("%s (%s)" % (f["path"].rsplit("/", 1)[-1], f["reason"])
                      for f in unreadable) or "0",
            sum(len(f["engine_tables"]) for f in files), pack["rows"], pack["bytes"] / 1024.0,
            len(pack["skipped"]), seconds, "; ".join(notes) or "ok"))
    lines += ["", "Files: the pack of the case folder; it must equal the case's source files "
              "(forras/), the expected results (elvart_eredmeny/) are left out.",
              "Seconds: inventory, extraction and table load, without a model."]
    return "\n".join(lines) + "\n"
