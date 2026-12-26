"""HTTP service implementing the CoLearn drive-sync / RAG contract.

This is a drop-in stand-in for CoLearn's PageIndexes service: it speaks the
SAME HTTP contract (`drive_sync_api_spec.txt`) so it can be swapped behind the
adapter for the real implementation without the adapter noticing.

Stdlib-only HTTP layer (ThreadingHTTPServer) on top of `RagStore`; the heavy
lifting (extraction, embeddings) lives in extract.py / store.py.

Contract summary:
  ops       GET  /health  /ready  /stats
  sync      POST /index/upsert/directory
            POST /index/upsert/file/check
            POST /index/upsert/file/content/{token}
            POST /index/upsert/file/content        (single-step, content_b64)
            POST /ingest
            POST /index/rebuild
            POST /index/acl/update                 (E03: ACL only, no re-embedding)
            POST /index/records                    (E29: tagged records below a folder)
  delete    POST /index/drop/tree
  retrieval POST /rag/search_context
            ({"lexical_stems": true}: the keyword search by word stems, R-K11;
            the Office chat asks for it, otherwise exact words as before;
            {"alternates": [text]}: the question in another language, at most 2,
            searched too by vector and keywords, AJ16)
            POST /rag/document_context
            POST /rag/scope_stats                  (E03: per-caller counts)
            POST /rag/table_headers                (R-M6: sheet names and column labels
                                                    of the scope's tables, no data row)
            POST /tools/rag_search_context_tool
  extract   POST /rag/extract_document             (A2: stateless, see document_extract.py)
            {"path": name, "content_b64": file, "max_rows"?: n} -> {"document": {text, tables, ...}}
            Nothing is indexed or written to disk. 413 file over RAG_EXTRACT_MAX_BYTES,
            415 unsupported type, 422 unreadable file.
            POST /rag/document_ocr                 (O3: the index's OCR pages of one file)
            {"corpus_id", "source_path", "mtime", "size"?, "access"} -> {"state", "pages"?}
            "access" is required (null: no ACL filter); another version or a hidden file reads "none".
  spelling  POST /spell                            (tests 6-7 V4: see spell.py)
            {"lang": "hu"|"de"|"da"|"en", "words": [...], "accept"?: ["en"]}
            -> {"available": true, "unknown": {word: [suggestions]},
                "foreign": {word: accept language that takes it}}, or
            {"available": false, "reason"} without hunspell or the dictionary.

Access control (E03): sync calls may carry a flattened document `acl`, and
retrieval calls an `access` filter (see access.py). The filter is applied in
the store queries themselves; without `access` nothing is filtered.

Auth: optional X-API-Key (env RAG_API_KEY). When unset the service runs open
(it is only reachable through the adapter, never exposed externally).

Responses: {"ok": true, ...} / {"ok": false, "error": "..."}.
Errors: 400 bad input, 401 unauthorized, 409 embedding conflict, 503 runtime
unavailable or busy, 500 otherwise.
"""
import base64
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import access as access_filter  # noqa: E402
import build_info  # noqa: E402
import document_extract  # noqa: E402
import ocr  # noqa: E402
import retrieval  # noqa: E402
import spell  # noqa: E402
from store import (  # noqa: E402
    MIN_SCORE,
    REACCENT_ACTIVE,
    TABLE_HEADER_LIMIT,
    TABLE_HEADER_MAX,
    RagStore,
    EmbeddingConflict,
    Reindexing,
    norm_path,
    normalize_corpus_ids,
)

HOST = os.environ.get("RAG_HOST", "127.0.0.1")
PORT = int(os.environ.get("RAG_PORT", "8090"))
API_KEY = os.environ.get("RAG_API_KEY", "")
# Backend: "json" (in-memory dicts + JSON file, PoC scale) or "sqlite"
# (SQLite metadata + sqlite-vec KNN). Both expose the same store interface.
STORE_BACKEND = os.environ.get("RAG_STORE_BACKEND", "json").lower()
_DEFAULT_INDEX = "rag_index.db" if STORE_BACKEND == "sqlite" else "rag_index.json"
INDEX_PATH = os.environ.get("RAG_INDEX_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), _DEFAULT_INDEX))
DEFAULT_TENANT = os.environ.get("RAG_DEFAULT_TENANT", "default")

if STORE_BACKEND == "sqlite":
    from sqlite_store import SqliteVecStore  # noqa: E402
    STORE = SqliteVecStore(persist_path=INDEX_PATH)
    VECTOR_BACKEND = "sqlite-vec"
else:
    STORE = RagStore(persist_path=INDEX_PATH)
    VECTOR_BACKEND = "in-memory-json"

# Extraction holds a whole file and its tables in memory: a few at a time.
EXTRACT_SLOTS = threading.BoundedSemaphore(document_extract.CONCURRENCY)
EXTRACT_WAIT_SECONDS = 120


class HttpError(Exception):
    def __init__(self, status, error):
        super().__init__(error)
        self.status = status
        self.error = error


class Handler(BaseHTTPRequestHandler):
    server_version = "ViVeSecRAG/1.0"

    # ----- low-level helpers -------------------------------------------------
    def _send(self, status, payload, retry_after=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, **kw):
        out = {"ok": True}
        out.update(kw)
        self._send(200, out)

    def _fail(self, status, error):
        if status == 401:
            self._send(401, {"detail": "Unauthorized"})
        else:
            self._send(status, {"ok": False, "error": error})

    def _check_auth(self):
        if not API_KEY:
            return
        if self.headers.get("X-API-Key") != API_KEY:
            raise HttpError(401, "Unauthorized")

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self):
        raw = self._read_body()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise HttpError(400, "invalid JSON body")

    def _tenant(self, body):
        return body.get("tenant_id") or DEFAULT_TENANT

    @staticmethod
    def _doc_acl(raw):
        try:
            return access_filter.parse_doc_acl(raw)
        except ValueError as e:
            raise HttpError(400, str(e))

    @staticmethod
    def _access(body):
        try:
            return access_filter.parse_access(body.get("access"))
        except ValueError as e:
            raise HttpError(400, str(e))

    def _metadata(self, body):
        metadata = body.get("metadata")
        metadata = dict(metadata) if isinstance(metadata, dict) else {}
        metadata["acl"] = self._doc_acl(metadata.get("acl", body.get("acl")))
        tag = metadata.get("tag")
        if tag is not None and (not isinstance(tag, str) or not 0 < len(tag) <= 128):
            raise HttpError(400, "metadata.tag must be a short text")
        return metadata

    def log_message(self, fmt, *args):  # silence default stderr spam
        return

    # ----- routing -----------------------------------------------------------
    def do_GET(self):
        try:
            path = self.path.split("?", 1)[0]
            if path == "/health":
                return self._ok(
                    status="ok",
                    version=build_info.BUILD,
                    embedding=STORE.embedding_info(),
                    reembedding=(STORE.reembedding_status() if hasattr(STORE, "reembedding_status")
                                 else {"mode": "unsupported", "corpora": []}),
                    vector_backend=VECTOR_BACKEND,
                    min_score=MIN_SCORE,
                    query_reaccent=REACCENT_ACTIVE,
                    ocr=ocr.status(),
                    spell=spell.status(),
                )
            if path == "/ready":
                return self._ok(ready=True)
            if path == "/stats":
                return self._ok(stats=STORE.stats(), version=build_info.BUILD)
            raise HttpError(404, "not found")
        except HttpError as e:
            self._fail(e.status, e.error)
        except Exception as e:  # noqa: BLE001
            self._fail(500, str(e))

    def do_POST(self):
        try:
            self._check_auth()
            path = self.path.split("?", 1)[0]
            handler = self._routes().get(path)
            if handler is None and path.startswith("/index/upsert/file/content/"):
                return self._content_with_token(path)
            if handler is None:
                raise HttpError(404, "not found")
            return handler()
        except HttpError as e:
            self._fail(e.status, e.error)
        except Reindexing as e:
            self._send(503, {"ok": False, "error": "reindexing", "code": "reindexing",
                             "done": e.done, "total": e.total, "detail": e.detail}, retry_after=30)
        except EmbeddingConflict as e:
            self._fail(409, str(e))
        except Exception as e:  # noqa: BLE001
            self._fail(500, str(e))

    def _routes(self):
        return {
            "/index/upsert/directory": self._upsert_directory,
            "/index/upsert/file/check": self._upsert_check,
            "/index/upsert/file/content": self._content_single_step,
            "/ingest": self._ingest,
            "/index/rebuild": self._rebuild,
            "/index/drop/tree": self._drop_tree,
            "/index/acl/update": self._acl_update,
            "/index/records": self._records,
            "/rag/scope_stats": self._scope_stats,
            "/rag/table_headers": self._table_headers,
            "/index/skipped": self._skipped,
            "/rag/search_context": self._search_context,
            "/rag/document_context": self._document_context,
            "/rag/document_ocr": self._document_ocr,
            "/rag/match_chunks": self._match_chunks,
            "/rag/extract_document": self._extract_document,
            "/tools/rag_search_context_tool": self._search_context,
            "/spell": self._spell,
        }

    def _spell(self):
        """The words of an answer the language's dictionary rejects, with suggestions;
        "available": false (never an error) when this box cannot check the language."""
        body = self._read_json()
        lang, words, accept = body.get("lang"), body.get("words"), body.get("accept") or []
        if lang not in spell.DICTIONARIES:
            raise HttpError(400, "lang must be one of %s" % ", ".join(sorted(spell.DICTIONARIES)))
        if not isinstance(words, list) or len(words) > spell.MAX_WORDS or \
                not all(spell.valid_word(word) for word in words):
            raise HttpError(400, "words must be at most %d single words of at most %d letters"
                            % (spell.MAX_WORDS, spell.MAX_WORD_CHARS))
        if not isinstance(accept, list) or not all(a in spell.DICTIONARIES for a in accept):
            raise HttpError(400, "accept must list dictionary languages")
        try:
            unknown, foreign = spell.classify(lang, words, accept)
        except spell.Unavailable as e:
            return self._ok(available=False, reason=str(e))
        extra = {}
        if body.get("hyphen") is True and unknown:
            # 35/4: the 6-3 rule's hyphenated spellings of the rejected words
            try:
                extra["hyphen"] = spell.hyphen_splits(lang, list(unknown))
            except spell.Unavailable as e:
                sys.stderr.write("[rag] spell: hyphen check skipped: %s\n" % e)
        self._ok(available=True, unknown=unknown, foreign=foreign, **extra)

    # ----- structured extraction (A2) ---------------------------------------
    def _extract_document(self):
        """A file's text and tables for the office agent. Stateless: the
        content is neither indexed nor written to disk."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise HttpError(400, "invalid Content-Length")
        if length > document_extract.max_request_bytes():
            self.close_connection = True  # the unread body must not be parsed as a request
            raise HttpError(413, "the file is over the limit of %d bytes"
                            % document_extract.MAX_BYTES)
        body = self._read_json()
        if not isinstance(body, dict):
            raise HttpError(400, "a JSON object is required")
        path, content = body.get("path"), body.get("content_b64")
        if not isinstance(path, str) or not path.strip() or not isinstance(content, str):
            raise HttpError(400, "path and content_b64 are required")
        max_rows = body.get("max_rows")
        if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int)
                                     or max_rows < 0):
            raise HttpError(400, "max_rows must be a non-negative integer")
        try:
            raw = base64.b64decode(content, validate=True)
        except (ValueError, TypeError):
            raise HttpError(400, "content_b64 is not valid base64")
        if not EXTRACT_SLOTS.acquire(timeout=EXTRACT_WAIT_SECONDS):
            raise HttpError(503, "extraction is busy, try again later")
        try:
            document = document_extract.extract_document(raw, path, max_rows=max_rows)
        except document_extract.TooLarge as e:
            raise HttpError(413, str(e))
        except document_extract.UnsupportedFormat as e:
            raise HttpError(415, str(e))
        except document_extract.ExtractionError as e:
            raise HttpError(422, str(e))
        finally:
            EXTRACT_SLOTS.release()
        self._ok(document=document_extract.to_json(document))

    # ----- sync endpoints ----------------------------------------------------
    def _skipped(self):
        """Files that are known but cannot be answered from, with the reason.

        Authenticated, unlike /stats, because it returns document paths. This is
        how an operator finds the scanned PDFs that need OCR instead of them
        silently never appearing in an answer.
        """
        body = self._read_json()
        docs = STORE.skipped_documents(body.get("corpus_id"), body.get("corpus_ids"),
                                       self._access(body) if "access" in body else None)
        self._ok(skipped=docs, count=len(docs))

    def _upsert_directory(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        path = body.get("path")
        if not corpus_id or not path:
            raise HttpError(400, "corpus_id and path are required")
        res = STORE.upsert_directory(corpus_id, self._tenant(body), path,
                                     acl=self._doc_acl(body.get("acl")))
        self._ok(**res)

    def _acl_update(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        entries = body.get("entries")
        if not corpus_id or not isinstance(entries, list) or len(entries) > 5000:
            raise HttpError(400, "corpus_id and a list of at most 5000 entries are required")
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("path") or entry.get("acl") is None:
                raise HttpError(400, "every entry needs a path and an acl")
            self._doc_acl(entry.get("acl"))
        self._ok(**STORE.update_acl(corpus_id, self._tenant(body), entries))

    def _records(self):
        """Tagged documents (structured records, E29) below a folder: {path, tag},
        paged by path, so the adapter can align them with the graph."""
        body = self._read_json()
        corpus_id, prefix = body.get("corpus_id"), body.get("prefix")
        if not corpus_id or not isinstance(prefix, str) or not prefix.startswith("/"):
            raise HttpError(400, "corpus_id and an absolute prefix are required")
        limit = body.get("limit", 1000)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5000:
            raise HttpError(400, "limit must be 1..5000")
        rows = STORE.record_tags(corpus_id, prefix, str(body.get("after") or ""), limit)
        self._ok(documents=[{"path": p, "tag": t} for p, t in rows],
                 next=rows[-1][0] if len(rows) == limit else None)

    def _scope_stats(self):
        body = self._read_json()
        scope = normalize_corpus_ids(body.get("corpus_id"), body.get("corpus_ids"))
        self._ok(stats=STORE.scope_stats(scope, self._access(body)))

    def _table_headers(self):
        """The sheet names and column labels of the scope's tables the caller may
        see (the task proposal's evidence, R-M6), never a data row. An empty
        scope has none."""
        body = self._read_json()
        scope = normalize_corpus_ids(body.get("corpus_id"), body.get("corpus_ids"))
        limit = body.get("limit", TABLE_HEADER_LIMIT)
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or not 1 <= limit <= TABLE_HEADER_MAX:
            raise HttpError(400, "limit must be 1..%d" % TABLE_HEADER_MAX)
        documents, truncated = STORE.table_headers(scope, self._access(body), limit)
        self._ok(documents=documents, truncated=truncated)

    def _upsert_check(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        path = body.get("path")
        if not corpus_id or not path:
            raise HttpError(400, "corpus_id and path are required")
        token, reason = STORE.check(
            corpus_id,
            self._tenant(body),
            path,
            body.get("size"),
            body.get("mtime"),
            body.get("head"),
            acl=self._doc_acl(body.get("acl")),
        )
        if token is None:
            self._ok(token=None, reason=reason)
        else:
            self._ok(token=token, token_ttl_seconds=STORE.token_ttl_seconds)

    def _content_with_token(self, path):
        token = path[len("/index/upsert/file/content/"):]
        if not token:
            raise HttpError(400, "missing token")
        raw = self._read_body()
        if not raw:
            raise HttpError(400, "empty body")
        res = STORE.commit_content(token, raw)
        if res is None:
            raise HttpError(400, "invalid_or_expired_upload_token")
        self._ok(**res)

    def _content_single_step(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        path = body.get("path")
        content_b64 = body.get("content_b64")
        if not corpus_id or not path or content_b64 is None:
            raise HttpError(400, "corpus_id, path and content_b64 are required")
        try:
            raw = base64.b64decode(content_b64)
        except Exception:  # noqa: BLE001
            raise HttpError(400, "content_b64 is not valid base64")
        res = STORE.ingest_content(
            corpus_id, self._tenant(body), path, body.get("title"), raw, self._metadata(body),
        )
        self._ok(**res)

    def _ingest(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        path = body.get("path") or body.get("source_path")
        text = body.get("text")
        if not corpus_id or not path or text is None:
            raise HttpError(400, "corpus_id, path and text are required")
        res = STORE.ingest_text(
            corpus_id, self._tenant(body), path, body.get("title"), text, self._metadata(body),
        )
        self._ok(**res)

    def _rebuild(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        if not corpus_id:
            raise HttpError(400, "corpus_id is required")
        if not body.get("clear"):
            raise HttpError(400, "rebuild requires clear=true")
        res = STORE.drop_tree(corpus_id, "/", keep_exact=False)
        self._ok(cleared=True, **res)

    # ----- delete ------------------------------------------------------------
    def _drop_tree(self):
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        path = body.get("path")
        if not corpus_id or not path:
            raise HttpError(400, "corpus_id and path are required")
        res = STORE.drop_tree(corpus_id, path, bool(body.get("keep_exact", False)))
        self._ok(**res)

    # ----- retrieval ---------------------------------------------------------
    def _search_context(self):
        body = self._read_json()
        # `corpus_ids` is the multi-drive form; `corpus_id` stays valid so the
        # harness and every recorded eval run keep working unchanged.
        scope = normalize_corpus_ids(body.get("corpus_id"), body.get("corpus_ids"))
        question = body.get("question")
        if not scope or not question:
            raise HttpError(400, "corpus_id and question are required")
        top_k = int(body.get("top_k") or 3)
        max_tokens = int(body.get("max_context_tokens") or 4000)
        options = {}
        for key, limit in (("source_paths", 20), ("evidence_chunk_ids", 8)):
            value = body.get(key)
            if value is not None:
                if (not isinstance(value, list) or len(value) > limit
                        or any(not isinstance(item, str) or not item.strip() for item in value)):
                    raise HttpError(400, key + " must be a bounded list of nonempty strings")
                options[key] = value
        options["access"] = self._access(body)
        if body.get("lexical_stems"):
            options["lexical_stems"] = True
        alternates = body.get("alternates")
        if alternates is not None:
            if (not isinstance(alternates, list) or len(alternates) > retrieval.ALTERNATES_MAX
                    or any(not isinstance(item, str) for item in alternates)):
                raise HttpError(400, "alternates must be a list of at most %d strings"
                                % retrieval.ALTERNATES_MAX)
            if any(item.strip() for item in alternates):
                options["alternates"] = alternates
        contexts, debug = STORE.search_context(scope, question, top_k, max_tokens, **options)
        out = {"contexts": contexts}
        if body.get("include_debug"):
            out["debug"] = debug
        self._ok(**out)

    def _document_context(self):
        """Whole-document context: every chunk of one named file, in reading
        order. Retrieval can only surface what matches the question, so an
        explicit 'analyse this file' request must not go through it.
        """
        body = self._read_json()
        corpus_id = body.get("corpus_id")
        source_path = body.get("source_path") or body.get("path")
        if not corpus_id or not source_path:
            raise HttpError(400, "corpus_id and source_path are required")
        max_tokens = int(body.get("max_context_tokens") or 12000)
        contexts, document = STORE.document_context(corpus_id, source_path, max_tokens,
                                                    access=self._access(body))
        self._ok(contexts=contexts, document=document)

    def _document_ocr(self):
        """O3: the recognised pages the index holds for one file, for the office
        agent's extraction (document_ocr). The caller must send its access filter
        (null only where the adapter enforces no ACL); without it nothing is read."""
        body = self._read_json()
        corpus_id, source_path = body.get("corpus_id"), body.get("source_path")
        if not corpus_id or not isinstance(source_path, str) or not source_path.startswith("/"):
            raise HttpError(400, "corpus_id and an absolute source_path are required")
        if "access" not in body:
            raise HttpError(400, "access is required")
        access = self._access(body)
        lookup = getattr(STORE, "document_ocr", None)
        if lookup is None:  # the JSON store holds no OCR pages
            self._ok(state="none")
            return
        self._ok(**lookup(corpus_id, source_path, body.get("mtime"), body.get("size"), access))

    def _match_chunks(self):
        """Full coverage: every visible chunk of the scope that matches the terms,
        in reading order and pages of at most 500 -- for analyses that must read
        all of them, not the best few. No terms is an error, never "everything";
        an empty scope matches nothing."""
        body = self._read_json()
        scope = normalize_corpus_ids(body.get("corpus_id"), body.get("corpus_ids"))
        terms = body.get("terms")
        if (not isinstance(terms, list) or not 1 <= len(terms) <= retrieval.MAX_MATCH_TERMS
                or any(not isinstance(t, str) or not t.strip() or len(t) > 200 for t in terms)
                or not retrieval.fts_query(terms)):
            raise HttpError(400, "terms must be 1..%d words or names" % retrieval.MAX_MATCH_TERMS)
        mode = body.get("mode", "any")
        if mode not in ("any", "all"):
            raise HttpError(400, "mode must be any or all")
        prefixes = body.get("path_prefixes")
        if prefixes is not None and (not isinstance(prefixes, list) or len(prefixes) > 20 or any(
                not isinstance(p, str) or not p.strip() for p in prefixes)):
            raise HttpError(400, "path_prefixes must be a list of at most 20 paths")
        limit, offset = body.get("limit", 200), body.get("offset", 0)
        if (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500
                or isinstance(offset, bool) or not isinstance(offset, int) or offset < 0):
            raise HttpError(400, "limit must be 1..500 and offset >= 0")
        chunks, counts = STORE.match_chunks(scope, terms, mode, access=self._access(body),
                                            path_prefixes=prefixes, limit=limit, offset=offset)
        end = offset + len(chunks)
        self._ok(chunks=chunks, total=counts["total"], documents=counts["documents"],
                 next_offset=end if end < counts["total"] else None)


def main():
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print("ViVeSec RAG service on http://%s:%d (auth=%s, index=%s)" % (
        HOST, PORT, "on" if API_KEY else "off", INDEX_PATH))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
