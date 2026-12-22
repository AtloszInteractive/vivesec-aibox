"""Internal relationship-analysis service (E26).

Stdlib HTTP layer over a graph store, like rag_service. It is never exposed
externally: the adapter is the only caller, decides the caller's scope per
request and sends it with every query (corpus_ids + access).

  ops      GET  /health
  profile  POST /profile/get  /profile/templates  /profile/template (one whole)
           POST /profile/validate  /profile/set (dry_run: what saving would do)
           (a refused profile names the field at fault: "field")
           POST /profile/suggest (what extraction found that the profile lacks, in the
           caller's scope)  /profile/suggest/apply (accepted items -> next version, unsaved)
  ingest   POST /graph/document/put  /graph/document/drop  /graph/document/acl
           POST /graph/document/drop_tree  /graph/acl/update (by path, as the RAG)
           POST /graph/document/list (path and content hash of every file document, for
           the adapter's own comparison with the files; never for a user's answer)
           POST /graph/entity/merge
           POST /import/records  /import/status  /import/sources (structured exports, E28)
           POST /import/rag/list  /import/rag/get (the RAG copy of open records, E29)
  extract  POST /ingest/document (bytes, extracted in the background)  /ingest/status
           POST /review/list  /review/decide (possible same-person pairs, one or many)
           POST /review/history  /review/undo (decisions, newest first; take one back)
  import   POST /import/sources  /import/records (a periodic CSV/XLSX export of a
           structured source, by the profile's mapping)  /import/status
           POST /import/inspect (which source a file fits)  /import/learn (a draft of a
           new source from a sample file, E28b)  /import/learn/apply  /import/aliases/apply
           (-> next profile version, unsaved)
  queries  POST /query/find  /query/mentioned  /query/entity  /query/path  /query/common
           POST /query/copresence  /query/shared  /query/timeline
           POST /query/neighborhood  /query/communities  /query/ranking
           POST /query/match  /query/aggregate  /query/sequence
           POST /query/investigate (level by level from a person or identifier)
           POST /query/records (the rows of the visible structured records, per source;
           `revision`: the data they were read at, null when a write ran meanwhile)

Env: GRAPH_HOST (127.0.0.1), GRAPH_PORT (8095), GRAPH_API_KEY (unset = open,
loopback only), GRAPH_PROFILE (template id or file, default "generic"),
GRAPH_PROFILE_PATH (where the administrator's profile is saved),
GRAPH_STORE ("memory" for tests and demos, "neo4j" for persistent use with
GRAPH_NEO4J_URI / _USER / _DATABASE and the password in GRAPH_NEO4J_PASSWORD_FILE).
Extraction: GRAPH_INGEST (on), GRAPH_INGEST_QUEUE_MB (512), GRAPH_REVIEW_PATH,
and the model / OCR settings GRAPH_LLM_* / GRAPH_OCR* (llm_client, text_source).
Structured imports: GRAPH_PERSON_KEY_SALT_FILE (the salt of the person key; unset:
no key, so no contact record is linked automatically).
"""
from __future__ import annotations

import base64
import binascii
import collections
import json
import os
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import domain_profile  # noqa: E402
import profile_suggest  # noqa: E402
from extraction import fold  # noqa: E402
import analytics  # noqa: E402
import namesakes  # noqa: E402
import queries  # noqa: E402
import review_cards  # noqa: E402
from graph_store import MemoryGraphStore, StoreError  # noqa: E402
from ingest import IngestError, parse_document_payload  # noqa: E402
from model import CORE_TYPES, RECORD_KIND  # noqa: E402
import structured_import  # noqa: E402
from structured_import import RECORDS_DIR  # noqa: E402
from visibility import Scope, ScopeError, parse_doc_acl  # noqa: E402

HOST = os.environ.get("GRAPH_HOST", "127.0.0.1")
PORT = int(os.environ.get("GRAPH_PORT", "8095"))
API_KEY = os.environ.get("GRAPH_API_KEY", "")
PROFILE_PATH = os.environ.get("GRAPH_PROFILE_PATH", "")
MAX_BODY = 64 * 1024 * 1024
# A revision names the data of this process only: a restart starts a new one.
BOOT = secrets.token_hex(6)
# The summaries (/query/records, rows: false) the adapter asks for with every
# chat question, kept per revision and request.
RECORD_SUMMARIES = 64


class HttpError(Exception):
    def __init__(self, status, error, field=None, extra=None):
        super().__init__(error)
        self.status, self.error, self.field = status, error, field
        self.extra = extra or {}


def _profile_error(e: Exception) -> HttpError:
    """A refused profile, with the path of the field at fault for the editor."""
    return HttpError(400, str(e), domain_profile.error_field(str(e)))


class State:
    def __init__(self, store, profile):
        self.store = store
        self.profile = profile
        self.lock = threading.Lock()
        self.acl_lock = threading.Lock()  # held by the one running /graph/acl/update
        self.worker = None  # ingest_jobs.IngestWorker when extraction is enabled
        self.record_summaries = collections.OrderedDict()
        self.summaries_lock = threading.Lock()

    def revision(self) -> str | None:
        """The data a read sees: the store's write count and the profile (its
        sources say which records keep rows); None when the store counts no writes
        (Neo4j read directly), so nothing read is kept."""
        count = getattr(self.store, "revision", None)
        if not isinstance(count, int) or isinstance(count, bool):
            return None
        profile = self.profile
        return "%s.%d.%s.%s.%s" % (BOOT, count, profile.get("id"), profile.get("version"),
                                   profile.get("extraction_version"))

    def presence_types(self):
        return [r["id"] for r in self.profile["relation_types"] if r["presence"]]

    def holding_types(self):
        return [r["id"] for r in self.profile["relation_types"] if r["holding"]]


def initial_profile() -> dict:
    """The saved profile, else GRAPH_PROFILE. One without a `ui` block (saved
    before E33) takes its template's."""
    if PROFILE_PATH and os.path.exists(PROFILE_PATH):
        return domain_profile.with_template_ui(domain_profile.load(PROFILE_PATH))
    return domain_profile.with_template_ui(
        domain_profile.load(os.environ.get("GRAPH_PROFILE", "generic")))


def _int(body, name, default, low, high):
    value = body.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise HttpError(400, "%s must be an integer %d..%d" % (name, low, high))
    return value


def _id(body, name):
    value = body.get(name)
    if not isinstance(value, str) or not value:
        raise HttpError(400, "%s is required" % name)
    return value


def _types(body, name, default):
    value = body.get(name, default)
    if not isinstance(value, (list, tuple)) or any(t not in CORE_TYPES for t in value):
        raise HttpError(400, "%s must be a list of entity types" % name)
    return tuple(value)


def _doc_ids(value, out: set) -> set:
    if isinstance(value, dict):
        if isinstance(value.get("doc_id"), str):
            out.add(value["doc_id"])
        for key, v in value.items():
            if key == "documents" and isinstance(v, list):
                out.update(d for d in v if isinstance(d, str))
            else:
                _doc_ids(v, out)
    elif isinstance(value, list):
        for v in value:
            _doc_ids(v, out)
    return out


def documents_by_profile(state: State, body: dict) -> dict:
    """Which domain profile each visible document of the scope was extracted
    with. The stale ones -- any other version, or unknown (extracted before this
    was recorded) -- are listed for reprocessing (optionally below one folder)."""
    try:
        scope = Scope.parse(body, state.profile)
    except ScopeError as e:
        raise HttpError(400, str(e))
    current = domain_profile.profile_tag(state.profile)
    prefix = str(body.get("path_prefix") or "").rstrip("/")
    limit = max(1, min(int(body.get("limit") or 5000), 20000))
    store = getattr(state.store, "mirror", state.store)
    with store._lock:
        docs = list(store.documents.values())
    counts, stale, paths = {}, [], []
    for doc in docs:
        if doc.kind == RECORD_KIND:
            continue  # imported records are not extracted: never stale, nothing to fetch
        if not scope.allows(doc):
            continue
        if prefix and doc.source_path != prefix and not doc.source_path.startswith(prefix + "/"):
            continue
        tag = doc.profile or "unknown"
        counts[tag] = counts.get(tag, 0) + 1
        paths.append([doc.corpus_id, doc.source_path])
        if doc.profile != current:
            stale.append({"doc_id": doc.doc_id, "corpus_id": doc.corpus_id,
                          "source_path": doc.source_path, "profile": doc.profile or None})
    stale.sort(key=lambda d: (not (d["profile"] or "").endswith("/partial"), d["source_path"]))
    out = {"current": current, "counts": counts, "stale_total": len(stale),
           "partial_total": sum(n for tag, n in counts.items() if tag.endswith("/partial")),
           "stale": stale[:limit]}
    if body.get("with_paths"):
        # Every document of the scope the graph holds: the adapter compares them
        # with the synced files to find those that never reached the graph.
        out["paths"] = sorted(paths)
    return out


def run_query(state: State, name: str, body: dict) -> dict:
    try:
        scope = Scope.parse(body, state.profile)
    except ScopeError as e:
        raise HttpError(400, str(e))
    view = state.store.view(scope, include_weak=bool(body.get("include_weak", False)))
    out = _run_query(state, view, name, body)
    documents = {}
    for doc_id in sorted(_doc_ids(out, set())):
        doc = view.document(doc_id)
        if doc is not None:
            documents[doc_id] = {"corpus_id": doc.corpus_id, "source_path": doc.source_path,
                                 "title": doc.title, "kind": doc.kind}
            if (doc.profile or "").endswith("/partial"):
                # Read without the language model so far (rules, tables, forms).
                documents[doc_id]["partial"] = True
    out["documents"] = documents
    wanted = body.get("doc_refs")
    if isinstance(wanted, list) and documents:
        # The file or case numbers each document states (document metadata).
        subtypes = [s for s in wanted if isinstance(s, str) and s][:5]
        for doc_id, refs in view.document_refs(list(documents), subtypes).items():
            documents[doc_id]["refs"] = refs
    return out


def _spec(body, name):
    """An entity filter {types, subtypes, ids}; None when absent."""
    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise HttpError(400, "%s must be an object" % name)
    out = {}
    for key, cap in (("types", 10), ("subtypes", 30), ("ids", 50)):
        items = value.get(key) or []
        if not isinstance(items, list) or len(items) > cap \
                or not all(isinstance(x, str) and x for x in items):
            raise HttpError(400, "%s.%s must be a list of at most %d strings" % (name, key, cap))
        if key == "types" and any(t not in CORE_TYPES for t in items):
            raise HttpError(400, "%s.types must be entity types" % name)
        if items:
            out[key] = list(items)
    return out


def _relations(value, name="relations"):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 20 \
            or not all(isinstance(x, str) and x for x in value):
        raise HttpError(400, "%s must be a list of at most 20 relation types" % name)
    return list(value) or None


def _date(body, name):
    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", value):
        raise HttpError(400, "%s must be YYYY, YYYY-MM or YYYY-MM-DD" % name)
    return value


def _clause(body, name, other_key):
    value = body.get(name)
    if not isinstance(value, dict):
        raise HttpError(400, "%s must be an object" % name)
    return {"relations": _relations(value.get("relations"), name + ".relations"),
            other_key: _spec(value, other_key)}


def _joined(state: State, view, body: dict):
    """The view, joined by name when the caller asks for it (and the join, or None)."""
    join = body.get("join_namesakes", False)
    if not isinstance(join, bool):
        raise HttpError(400, "join_namesakes must be true or false")
    if not join:
        return view, None
    worker = state.worker
    joined = namesakes.JoinedView(view, worker.decided if worker else frozenset())
    return joined, joined


def _analytic(state: State, view, name: str, body: dict) -> dict:
    view, joined = _joined(state, view, body)
    out = _analytic_query(view, name, body, joined.canon_spec if joined else (lambda s: s))
    if joined is not None:
        out["namesakes"] = {"ambiguous": len(joined.ambiguous)}
    return out


def _investigate(state: State, view, body: dict) -> dict:
    seeds = body.get("seeds")
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= queries.MAX_SEEDS \
            or not all(isinstance(s, str) and s for s in seeds):
        raise HttpError(400, "seeds must be a list of 1..%d entity ids" % queries.MAX_SEEDS)
    relations = _relations(body.get("relations")) or []
    via = _relations(body.get("via_relations"), "via_relations") or []
    levels = _int(body, "levels", 2, 1, queries.MAX_LEVELS)
    branch = _int(body, "branch", 10, 1, queries.MAX_BRANCH)
    limit = _int(body, "limit", 200, 1, queries.MAX_RESULTS)
    shared = body.get("shared_contact", False)
    if not isinstance(shared, bool):
        raise HttpError(400, "shared_contact must be true or false")
    view, joined = _joined(state, view, body)
    out = queries.investigate(view, seeds, relations, via, levels, branch, limit,
                              state.holding_types(), shared)
    if joined is not None:
        out["namesakes"] = {"ambiguous": len(joined.ambiguous)}
    return out


def _analytic_query(view, name: str, body: dict, canon) -> dict:
    period = (_date(body, "date_from"), _date(body, "date_to"))
    if name == "match":
        steps = body.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= analytics.MAX_STEPS:
            raise HttpError(400, "steps must be a list of 1..%d steps" % analytics.MAX_STEPS)
        parsed = [_clause({"s": s}, "s", "target") for s in steps]
        parsed = [dict(s, target=canon(s["target"])) for s in parsed]
        return {"paths": analytics.match(view, canon(_spec(body, "start")), parsed, *period,
                                         limit=_int(body, "limit", 50, 1, analytics.MAX_PATHS))}
    if name == "aggregate":
        within = body.get("within")
        if within is not None and (not isinstance(within, list) or len(within) > 50 or not all(
                isinstance(x, str) and x for x in within)):
            raise HttpError(400, "within must be a list of at most 50 entity ids")
        try:
            rows = analytics.aggregate(
                view, _relations(body.get("relations")), canon(_spec(body, "focus")),
                canon(_spec(body, "other")), body.get("group_by", "focus"), *period,
                limit=_int(body, "limit", 20, 1, analytics.MAX_ROWS), within=within)
        except ValueError as e:
            raise HttpError(400, str(e))
        return {"rows": rows}
    first, then = _clause(body, "first", "other"), _clause(body, "then", "other")
    return {"pairs": analytics.sequence(
        view, dict(first, other=canon(first["other"])), dict(then, other=canon(then["other"])),
        _int(body, "within_days", 30, 0, 3660), canon(_spec(body, "focus")), *period,
        limit=_int(body, "limit", 50, 1, analytics.MAX_PAIRS))}


def _run_query(state: State, view, name: str, body: dict) -> dict:
    if name in ("match", "aggregate", "sequence"):
        return _analytic(state, view, name, body)
    if name == "investigate":
        return _investigate(state, view, body)
    if name == "records":
        source = body.get("source")
        if source is not None and (not isinstance(source, str) or len(source) > 200):
            raise HttpError(400, "source must be a source id")
        rows = body.get("rows", True)
        if not isinstance(rows, bool):
            raise HttpError(400, "rows must be true or false")
        limit = _int(body, "limit", 5000, 1, structured_import.MAX_RECORD_ROWS)
        before = state.revision()
        key = None
        if before is not None and not rows:
            key = (before, json.dumps(body, sort_keys=True, default=str))
            with state.summaries_lock:
                kept = state.record_summaries.get(key)
                if kept is not None:
                    state.record_summaries.move_to_end(key)
                    return dict(kept)
        out = structured_import.record_rows(view, state.profile, source or None, limit, rows)
        # Read whole only when no write ended meanwhile: the adapter keeps the rows
        # under this revision and reads them again once it changes.
        out["revision"] = before if before is not None and state.revision() == before \
            else None
        if key is not None and out["revision"] is not None:
            with state.summaries_lock:
                state.record_summaries[key] = dict(out)
                while len(state.record_summaries) > RECORD_SUMMARIES:
                    state.record_summaries.popitem(last=False)
        return out
    if name == "find":
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HttpError(400, "text is required")
        types = _types(body, "types", CORE_TYPES)
        return {"entities": queries.find_entities(view, text, set(types),
                                                  _int(body, "limit", 20, 1, 200))}
    if name == "mentioned":
        text = body.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise HttpError(400, "text is required (at most 4000 characters)")
        patterns = [(p["subtype"], re.compile(p["regex"]),
                     lambda v, n=p["normalize"]: domain_profile.normalize_value(v, n))
                    for p in state.profile["identifier_patterns"]]
        types = _types(body, "types", CORE_TYPES)
        return {"entities": queries.mentioned_entities(view, text, patterns, set(types),
                                                       _int(body, "limit", 10, 1, 50))}
    if name == "entity":
        node = view.node(_id(body, "id"))
        if node is None:
            raise HttpError(404, "not found")
        return {"entity": node, "edges": view.edges_of(node["id"])[:queries.MAX_RESULTS]}
    if name == "path":
        return {"path": queries.shortest_path(view, _id(body, "a"), _id(body, "b"),
                                              _int(body, "max_hops", 6, 1, queries.MAX_HOPS))}
    if name == "common":
        return {"common": queries.common_neighbors(view, _id(body, "a"), _id(body, "b"))}
    if name == "copresence":
        types = body.get("presence_types") or state.presence_types()
        return {"copresence": queries.copresence(view, _id(body, "id"), types,
                                                 body.get("date_from"), body.get("date_to"))}
    if name == "shared":
        return {"shared": queries.shared_identifiers(
            view, _types(body, "types", ("identifier",)),
            _types(body, "holder_types", ("person", "organization")),
            _int(body, "min_holders", 2, 2, 1000), _int(body, "limit", 100, 1, 500),
            body.get("subtypes"), state.holding_types() or None)}
    if name == "timeline":
        return {"timeline": queries.timeline(view, _id(body, "id"), body.get("date_from"),
                                             body.get("date_to"))}
    if name == "neighborhood":
        return queries.neighborhood(view, _id(body, "id"), _int(body, "hops", 1, 1, 3),
                                    _int(body, "limit", 200, 1, 2000))
    if name == "communities":
        return {"communities": queries.communities(view, _types(body, "types", ("person",)))}
    if name == "ranking":
        return {"ranking": queries.degree_ranking(view, _types(body, "types", ("person",)),
                                                  _int(body, "limit", 20, 1, 500))}
    raise HttpError(404, "not found")


def _worker(state: State):
    if state.worker is None:
        raise HttpError(503, "graph extraction is not enabled")
    return state.worker


_AS_OF = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def import_sources(state: State) -> dict:
    """The profile's structured sources, as an importer needs to know them: every
    column the mapping reads (the protected ones too: they are in the file), and
    whether the records' free text also goes into the search (`rag`, E29)."""
    import structured_import

    out = []
    for s in state.profile.get("structured_sources") or []:
        columns = structured_import.source_columns(s)
        out.append({"id": s["id"], "label": s["label"], "title": s["title"], "mode": s["mode"],
                    "record_id": s["record_id"], "columns": sorted(columns),
                    "aliases": s.get("column_aliases") or {},
                    "acl": bool(s.get("acl")), "rag": bool(s.get("rag"))})
    return {"sources": out, "formats": list(structured_import.table_formats.EXTENSIONS)}


def _sample_file(body: dict) -> tuple[bytes, str, str | None]:
    try:
        raw = base64.b64decode(_id(body, "content_b64"), validate=True)
    except (binascii.Error, ValueError):
        raise HttpError(400, "content_b64 is not valid base64")
    sheet = body.get("sheet")
    return raw, _id(body, "filename")[:300], sheet if isinstance(sheet, str) and sheet else None


def import_learning(state: State, path: str, body: dict) -> dict:
    """E28b (source_learning.py): which source a file fits, a draft of a new
    source from a sample file (the local model sees its first rows; the answer
    carries no cell value), and the next profile version with an accepted
    draft or with other names of a source's columns -- unsaved, the
    administrator saves it through /profile/set."""
    import source_learning
    from structured_import import StructuredImportError

    try:
        if path == "/import/inspect":
            return source_learning.inspect(state.profile, *_sample_file(body))
        if path == "/import/learn":
            llm = state.worker.llm if state.worker is not None and body.get("model", True) \
                else None
            return source_learning.learn(state.profile, *_sample_file(body), llm=llm)
        if path == "/import/learn/apply":
            profile, source = source_learning.apply_draft(state.profile, body.get("draft"),
                                                          body.get("name"))
            return {"profile": profile, "source": source}
        profile, changes = source_learning.apply_aliases(state.profile, _id(body, "source"),
                                                         body.get("aliases"))
        return {"profile": profile, "changes": changes}
    except source_learning.DraftError as e:
        # The code (and column) let the UI say what to fix in the user's language.
        raise HttpError(400, str(e), extra={"code": e.code, "column": e.column})
    except (StructuredImportError, domain_profile.ProfileError) as e:
        raise HttpError(400, str(e))


def import_rag(state: State, path: str, body: dict) -> dict:
    """The RAG copy of a folder's open records (E29): /import/rag/list gives
    {path, tag} paged by path, /import/rag/get the text and own rule of up to
    200 of those paths. Only for the adapter (the service key); it adds the
    folder's ACL and writes them to the RAG (adapter/record_rag.py)."""
    import structured_import

    folder = _id(body, "folder").rstrip("/")
    if not folder.startswith("/") or any(p in ("..", RECORDS_DIR) for p in folder.split("/")):
        raise HttpError(400, "folder must be an absolute path without '..' or %s" % RECORDS_DIR)
    store = getattr(state.store, "mirror", state.store)
    docs = structured_import.rag_documents(store, state.profile, _id(body, "corpus_id"), folder)
    if path == "/import/rag/list":
        after, limit = str(body.get("after") or ""), _int(body, "limit", 1000, 1, 5000)
        items = [structured_import.rag_item(d) for d in docs]
        items = [i for i in items if i["path"] > after][:limit]
        return {"documents": items,
                "next": items[-1]["path"] if len(items) == limit else None}
    paths = body.get("paths")
    if not isinstance(paths, list) or len(paths) > 200 or any(not isinstance(p, str)
                                                              for p in paths):
        raise HttpError(400, "paths must be a list of at most 200 record paths")
    wanted = set(paths)
    return {"documents": [structured_import.rag_item(d, with_text=True) for d in docs
                          if structured_import.rag_path(d) in wanted]}


def _import_records(state: State, worker, body: dict) -> dict:
    """A periodic export into the record documents of one structured source. The
    adapter decides where they go (corpus, folder) and the folder's access rule;
    the record's own rule comes from the profile."""
    import structured_import
    from ingest_jobs import QueueFull

    source = _id(body, "source")
    if source not in {s["id"] for s in state.profile.get("structured_sources") or []}:
        raise HttpError(400, "the profile has no structured source %r" % source)
    as_of = body.get("as_of")
    if not isinstance(as_of, str) or not _AS_OF.match(as_of):
        raise HttpError(400, "as_of must be the export's date (YYYY-MM-DD)")
    folder = _id(body, "folder").rstrip("/")
    if not folder.startswith("/") or any(p in ("..", structured_import.RECORDS_DIR)
                                         for p in folder.split("/")):
        raise HttpError(400, "folder must be an absolute path without '..' or %s"
                        % structured_import.RECORDS_DIR)
    mode = body.get("mode")
    if mode is not None and mode not in ("delta", "full"):
        raise HttpError(400, "mode must be delta or full")
    request = {"source": source, "as_of": as_of, "folder": folder,
               "corpus_id": _id(body, "corpus_id"), "filename": _id(body, "filename")[:300],
               "mode": mode, "force": bool(body.get("force", False))}
    if body.get("acl") is not None:
        try:
            parse_doc_acl(body["acl"])
        except ValueError as e:
            raise HttpError(400, str(e))
        request["acl"] = body["acl"]
    try:
        raw = base64.b64decode(_id(body, "content_b64"), validate=True)
    except (binascii.Error, ValueError):
        raise HttpError(400, "content_b64 is not valid base64")
    try:
        job = worker.submit_import(request, raw)
    except QueueFull as e:
        raise HttpError(429, str(e))
    return _import_answer(worker.import_result(job, _int(body, "wait", 60, 0, 300)))


def _import_answer(item: dict) -> dict:
    if item.get("status") == "refused":
        raise HttpError(409, item.get("error") or "refused")
    if item.get("status") == "failed":
        raise HttpError(422, item.get("error") or "import failed")
    return {"import": item}


def handle_extract(state: State, path: str, body: dict) -> dict:
    from ingest_jobs import QueueFull

    worker = _worker(state)
    if path == "/ingest/document":
        meta = {k: _id(body, k) for k in ("doc_id", "corpus_id", "source_path")}
        for k in ("title", "kind"):
            if isinstance(body.get(k), str):
                meta[k] = body[k]
        if body.get("acl") is not None:
            try:
                parse_doc_acl(body["acl"])
            except ValueError as e:
                raise HttpError(400, str(e))
            meta["acl"] = body["acl"]
        try:
            raw = base64.b64decode(_id(body, "content_b64"), validate=True)
        except (binascii.Error, ValueError):
            raise HttpError(400, "content_b64 is not valid base64")
        try:
            if worker.unchanged(meta, raw):
                return {"queued": 0, "unchanged": True}
            return {"queued": worker.submit(meta, raw)}
        except QueueFull as e:
            raise HttpError(429, str(e))
    if path == "/ingest/status":
        return worker.status()
    if path == "/import/records":
        return _import_records(state, worker, body)
    if path == "/import/status":
        item = worker.import_result(_id(body, "job"), _int(body, "wait", 0, 0, 300))
        if item is None:
            raise HttpError(404, "no such import")
        return _import_answer(item)
    try:
        scope = Scope.parse(body, state.profile)
    except ScopeError as e:
        raise HttpError(400, str(e))
    view = state.store.view(scope)
    by = str(body.get("by") or "")[:200]
    if path == "/review/list":
        items = worker.open_review(view)
        # Two roles linked by the name alone are two people (namesakes.py):
        # counted, and listed only when asked for.
        mismatched = [i for i in items if review_cards.role_mismatch(i)]
        if not body.get("include_role_mismatch"):
            items = [i for i in items if not review_cards.role_mismatch(i)]
        reasons = {}
        for item in items:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        open_total = len(items)
        q = fold(str(body.get("q") or "")).strip()
        if q:
            items = [i for i in items if q in fold(i["a_label"]) or q in fold(i["b_label"])]
        if body.get("reason"):
            items = [i for i in items if i["reason"] == body["reason"]]
        items = review_cards.order(items)
        offset = _int(body, "offset", 0, 0, 10 ** 7)
        page = items[offset:offset + _int(body, "limit", 100, 1, 1000)]
        return {"review": review_cards.enrich(view, page, state.holding_types()),
                "total": len(items), "open_total": open_total, "reasons": reasons,
                "role_mismatch": len(mismatched)}
    if path == "/review/decide":
        decision = body.get("decision")
        if decision not in ("merge", "separate"):
            raise HttpError(400, "decision must be merge or separate")
        open_pairs = {(i["a"], i["b"]) for i in worker.open_review(view)}
        if "pairs" in body:
            pairs = body["pairs"]
            if not isinstance(pairs, list) or not 1 <= len(pairs) <= 1000 \
                    or not all(isinstance(p, dict) for p in pairs):
                raise HttpError(400, "pairs must be a list of 1..1000 {a, b} objects")
            done, skipped = 0, []
            for p in pairs:
                a, b = str(p.get("a") or ""), str(p.get("b") or "")
                if (a, b) not in open_pairs:
                    skipped.append({"a": a, "b": b, "error": "no such open review pair in scope"})
                    continue
                try:
                    worker.decide(a, b, decision == "merge", by)
                    done += 1
                except StoreError as e:  # e.g. folded by an earlier pair of this batch
                    skipped.append({"a": a, "b": b, "error": str(e)})
            return {"decided": decision, "done": done, "skipped": skipped}
        a, b = _id(body, "a"), _id(body, "b")
        if (a, b) not in open_pairs:
            raise HttpError(404, "no such open review pair in scope")
        try:
            worker.decide(a, b, decision == "merge", by)
        except StoreError as e:
            raise HttpError(400, str(e))
        return {"decided": decision}
    if path == "/review/history":
        items = worker.history(view)
        offset = _int(body, "offset", 0, 0, 10 ** 7)
        return {"history": items[offset:offset + _int(body, "limit", 100, 1, 1000)],
                "total": len(items)}
    if path == "/review/undo":
        a, b = _id(body, "a"), _id(body, "b")
        entry = next((h for h in worker.history(view) if (h["a"], h["b"]) == (a, b)), None)
        if entry is None:
            raise HttpError(404, "no such decision in scope")
        if not entry["undoable"]:
            raise HttpError(409, "this decision cannot be undone (made before undo existed, "
                                 "or a later merge depends on it)")
        try:
            return worker.undo(a, b, by)
        except StoreError as e:
            raise HttpError(409, str(e))
    raise HttpError(404, "not found")


def _record_folders(state: State, corpus_id: str) -> dict[str, list[str]] | None:
    """{folder: [record doc ids]} of one corpus, from one pass over the memory
    store or the Neo4j mirror (an ACL push lists thousands of paths); None
    without a mirror (then each path asks the store)."""
    store = getattr(state.store, "mirror", state.store)
    if not hasattr(store, "_by_path"):
        return None
    marker = "/" + RECORDS_DIR + "/"
    out: dict[str, list[str]] = {}
    with store._lock:
        for (c, path), doc_id in store._by_path.items():
            if c == corpus_id and marker in path:
                out.setdefault(path.split(marker, 1)[0], []).append(doc_id)
    return out


def _update_acls(state: State, corpus_id: str, entries: list[tuple]) -> int:
    """Apply (path, acl) entries to the documents there and to the records imported
    into those folders (their own rule stays); returns how many documents they cover."""
    # Waiting and running documents first: one stored meanwhile is then found below.
    if state.worker is not None:
        for source_path, acl in entries:
            state.worker.update_acl(corpus_id, source_path, acl)
    records = _record_folders(state, corpus_id)
    target = {}  # doc id -> acl, the last entry wins
    for source_path, acl in entries:
        folder = source_path.rstrip("/")
        ids = records.get(folder, ()) if records is not None else \
            state.store.doc_ids_by_path(corpus_id, folder + "/" + RECORDS_DIR, True, True)
        for doc_id in (*state.store.doc_ids_by_path(corpus_id, source_path), *ids):
            target[doc_id] = acl
    groups = {}
    for doc_id, acl in target.items():
        groups.setdefault(json.dumps(acl, sort_keys=True), (acl, []))[1].append(doc_id)
    return sum(state.store.set_acls(ids, acl) for acl, ids in groups.values())


def handle_post(state: State, path: str, body: dict) -> dict:
    if path.startswith("/query/"):
        return run_query(state, path[len("/query/"):], body)
    if path.startswith(("/ingest/", "/review/", "/import/records", "/import/status")):
        return handle_extract(state, path, body)
    if path == "/import/sources":
        return import_sources(state)
    if path in ("/import/inspect", "/import/learn", "/import/learn/apply",
                "/import/aliases/apply"):
        return import_learning(state, path, body)
    if path in ("/import/rag/list", "/import/rag/get"):
        return import_rag(state, path, body)
    if path == "/documents/profile":
        return documents_by_profile(state, body)
    if path == "/profile/get":
        return {"profile": state.profile}
    if path == "/profile/templates":
        return {"templates": domain_profile.templates()}
    if path == "/profile/template":
        # A bundled template whole, for the editor to compare before switching.
        template_id = body.get("id")
        if not isinstance(template_id, str) \
                or template_id not in {t["id"] for t in domain_profile.templates()}:
            raise HttpError(404, "no such template")
        return {"profile": domain_profile.load(template_id)}
    if path == "/profile/suggest":
        try:
            scope = Scope.parse(body, state.profile)
        except ScopeError as e:
            raise HttpError(400, str(e))
        llm = state.worker.llm if state.worker is not None and body.get("model", True) else None
        return profile_suggest.suggest(state.store.view(scope), state.profile, llm)
    if path == "/profile/suggest/apply":
        try:
            profile, changes = profile_suggest.apply(state.profile, body.get("items"))
        except domain_profile.ProfileError as e:
            raise _profile_error(e)
        return {"profile": profile, "changes": changes}
    if path == "/profile/validate":
        try:
            return {"profile": domain_profile.validate(body.get("profile") or {})}
        except domain_profile.ProfileError as e:
            raise _profile_error(e)
    if path == "/profile/set":
        try:
            profile = domain_profile.with_template_ui(
                domain_profile.validate(body.get("profile") or {}))
        except domain_profile.ProfileError as e:
            raise _profile_error(e)
        dry_run = body.get("dry_run", False)
        if not isinstance(dry_run, bool):
            raise HttpError(400, "dry_run must be true or false")
        with state.lock:
            # Every save is a new version, also a switch to another template: the
            # version only ever grows, so an older profile cannot come back unnoticed.
            if profile["version"] <= state.profile["version"]:
                raise HttpError(409, "profile version must increase (current %d)"
                                % state.profile["version"], "version")
            before = domain_profile.profile_tag(state.profile)
            ev = domain_profile.extraction_version(state.profile, profile)
            profile.pop("extraction_version", None)
            profile.pop("extraction_rules", None)
            if ev != profile["version"]:
                profile["extraction_version"] = ev
                profile["extraction_rules"] = domain_profile.extraction_rules(profile)
            if dry_run:
                # What saving would do, nothing saved (the editor's summary).
                return {"profile": profile, "persisted": False, "dry_run": True,
                        "reprocess_required": domain_profile.profile_tag(profile) != before}
            if PROFILE_PATH:
                tmp = PROFILE_PATH + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(profile, f, ensure_ascii=False, indent=1)
                if os.path.exists(PROFILE_PATH):
                    os.replace(PROFILE_PATH, PROFILE_PATH + ".prev")
                os.replace(tmp, PROFILE_PATH)
            state.profile = profile
        # Existing graph content is not rewritten; changed rules apply on reprocessing,
        # needed only when the extraction rules changed (not for structured sources).
        return {"profile": profile, "persisted": bool(PROFILE_PATH),
                "reprocess_required": domain_profile.profile_tag(profile) != before}
    if path == "/graph/document/put":
        try:
            doc, entities, mentions, relations = parse_document_payload(body, state.profile)
            return {"stored": state.store.put_document(doc, entities, mentions, relations)}
        except (IngestError, StoreError) as e:
            raise HttpError(400, str(e))
    if path == "/graph/document/drop":
        return {"dropped": state.store.drop_document(_id(body, "doc_id"))}
    if path == "/graph/document/list":
        store = getattr(state.store, "mirror", state.store)
        if not hasattr(store, "documents"):
            raise HttpError(404, "needs the memory store or the read cache")
        with store._lock:
            return {"documents": [[d.corpus_id, d.source_path, d.content_sha256 or ""]
                                  for d in store.documents.values() if d.kind != RECORD_KIND]}
    if path == "/graph/document/drop_tree":
        if state.worker is not None:
            state.worker.forget(_id(body, "corpus_id"), _id(body, "path"))
        ids = state.store.doc_ids_by_path(_id(body, "corpus_id"), _id(body, "path"), True,
                                          bool(body.get("keep_exact", False)))
        return {"dropped": sum(1 for doc_id in ids if state.store.drop_document(doc_id))}
    if path == "/graph/acl/update":
        corpus_id, entries = _id(body, "corpus_id"), body.get("entries")
        if not isinstance(entries, list) or len(entries) > 5000:
            raise HttpError(400, "entries must be a list of at most 5000 items")
        parsed = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                raise HttpError(400, "every entry needs a path and an acl")
            try:
                parsed.append((entry["path"], parse_doc_acl(entry.get("acl"))))
            except ValueError as e:
                raise HttpError(400, str(e))
        # A caller that timed out sends the same update again while the first still
        # runs. Two at once would only slow each other down, and the older one could
        # overwrite a newer rule, so the second is told to come back.
        if not state.acl_lock.acquire(blocking=False):
            raise HttpError(429, "an ACL update is still running")
        try:
            return {"updated": _update_acls(state, corpus_id, parsed)}
        finally:
            state.acl_lock.release()
    if path == "/graph/document/acl":
        try:
            acl = parse_doc_acl(body.get("acl"))
        except ValueError as e:
            raise HttpError(400, str(e))
        if not state.store.set_acl(_id(body, "doc_id"), acl):
            raise HttpError(404, "not found")
        return {"updated": True}
    if path == "/graph/entity/merge":
        try:
            state.store.merge_entities(_id(body, "keep"), _id(body, "drop"))
        except StoreError as e:
            raise HttpError(400, str(e))
        return {"merged": True}
    raise HttpError(404, "not found")


def make_handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ViVeSecGraph/0.1"

        def _send(self, status, payload):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            if self.path.split("?", 1)[0] == "/health":
                return self._send(200, {"ok": True, "status": "ok",
                                        "profile": {"id": state.profile["id"],
                                                    "version": state.profile["version"]},
                                        "counts": state.store.counts()})
            self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            try:
                if API_KEY and self.headers.get("X-API-Key") != API_KEY:
                    raise HttpError(401, "Unauthorized")
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    raise HttpError(413, "request too large")
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    raise HttpError(400, "invalid JSON body")
                if not isinstance(body, dict):
                    raise HttpError(400, "body must be an object")
                out = {"ok": True}
                out.update(handle_post(state, self.path.split("?", 1)[0], body))
                self._send(200, out)
            except HttpError as e:
                payload = {"ok": False, "error": e.error}
                if e.field:
                    payload["field"] = e.field
                payload.update({k: v for k, v in e.extra.items() if k not in payload})
                self._send(e.status, payload)
            except Exception as e:  # noqa: BLE001
                self._send(500, {"ok": False, "error": "internal error: %s" % type(e).__name__})

    return Handler


def make_store(kind: str):
    if kind == "memory":
        return MemoryGraphStore()
    if kind == "neo4j":
        from neo4j_store import CachedNeo4jStore, Neo4jGraphStore

        password_file = os.environ.get("GRAPH_NEO4J_PASSWORD_FILE", "")
        if not password_file:
            raise SystemExit("GRAPH_STORE=neo4j needs GRAPH_NEO4J_PASSWORD_FILE")
        with open(password_file, encoding="utf-8") as f:
            password = f.read().strip()
        db = Neo4jGraphStore(os.environ.get("GRAPH_NEO4J_URI", "bolt://127.0.0.1:7687"),
                             os.environ.get("GRAPH_NEO4J_USER", "neo4j"), password,
                             os.environ.get("GRAPH_NEO4J_DATABASE", "neo4j"))
        # Only an explicit off disables the mirror; queries then go to Neo4j directly.
        if os.environ.get("GRAPH_READ_CACHE", "on").strip().lower() == "off":
            return db
        return CachedNeo4jStore(db)
    raise SystemExit("GRAPH_STORE must be memory or neo4j, not %r" % kind)


def make_worker(state: State):
    """The extraction worker, unless GRAPH_INGEST=off (then /ingest and /review answer 503)."""
    if os.environ.get("GRAPH_INGEST", "on").strip().lower() == "off":
        return None
    from ingest_jobs import IngestWorker
    from llm_client import LLMClient

    queue_mb = int(os.environ.get("GRAPH_INGEST_QUEUE_MB", "512"))
    try:
        return IngestWorker(state, LLMClient(), max(1, queue_mb) * 1024 * 1024,
                            os.environ.get("GRAPH_REVIEW_PATH", ""))
    except ValueError as e:
        raise SystemExit("graph extraction: %s (or set GRAPH_INGEST=off)" % e)


def main():
    store_kind = os.environ.get("GRAPH_STORE", "memory")
    state = State(make_store(store_kind), initial_profile())
    state.worker = make_worker(state)
    httpd = ThreadingHTTPServer((HOST, PORT), make_handler(state))
    print("graph_service on %s:%d profile=%s v%d store=%s" % (
        HOST, PORT, state.profile["id"], state.profile["version"], store_kind), flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
