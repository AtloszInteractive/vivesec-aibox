"""sqlite-vec backed doc/page/chunk store for the RAG service.

Drop-in replacement for `RagStore` (store.py): exposes the IDENTICAL public
interface, but persists metadata in regular SQLite tables and chunk vectors in a
`vec0` virtual table, with KNN retrieval done in SQL.

Why this design:

  * Durability/scale: no full-file JSON rewrite on every mutation; the SQLite
    file is the index, mutations are incremental.
  * Correct corpus isolation: the `vec0` table uses `corpus_id` as a PARTITION
    KEY, so KNN is PRE-FILTERED to one corpus (correct recall) -- never the
    global-top-k-then-post-filter pattern we rejected for ACL reasons.
  * On-box only: sqlite-vec is a single loadable extension (verified to install
    from an arm64 wheel inside the Jetson RAG container), no extra service.

Shared semantics (deterministic IDs, segment-aware drop_tree, one-embedding-
config-per-corpus guard, upload-token TTL, reason set) are reused verbatim from
store.py so the two backends behave identically behind the same contract.
"""
import os
import queue
import shutil
import sqlite3
import sys
import threading
import time
import uuid

import sqlite_vec

# Reuse the poc retrieval core (embeddings, chunking, params) + extract gate.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poc"))
import config  # noqa: E402
import embeddings  # noqa: E402

import access as access_filter  # noqa: E402
import extract  # noqa: E402
import ocr  # noqa: E402
import query_split  # noqa: E402
import reaccent  # noqa: E402
import retrieval
import source_kind  # noqa: E402

# Shared helpers / constants / exception, single source of truth in store.py.
from store import (  # noqa: E402
    EMPTY_EXTRACTION_WARNING,
    EmbeddingConflict,
    Reindexing,
    MAX_CONTENT_BYTES,
    MIN_SCORE,
    MIN_SCORE_ACTIVE,
    REACCENT_ACTIVE,
    REACCENT_MAX_CHUNKS,
    SECONDARY_ACTIVE,
    SECONDARY_MARGIN,
    SPREAD_MARGIN,
    TABLE_HEADER_LIMIT,
    TOKEN_TTL_SECONDS,
    _decode_head,
    _doc_id,
    _document_chunk_context,
    _document_debug,
    _estimate_tokens,
    chunk_page,
    index_result,
    is_table,
    norm_path,
    normalize_corpus_ids,
    table_header,
    under,
)


# Uploads waiting for OCR are held in memory only (the box keeps no raw file);
# beyond this many bytes an upload is marked ocr_deferred and needs a resync.
OCR_QUEUE_BYTES = max(1, int(os.environ.get("RAG_OCR_QUEUE_MB", "512") or 512)) << 20
# documents.ocr_state -> skip_reason of a document that has no text (yet).
_OCR_SKIP = {"pending": "ocr_pending", "deferred": "ocr_deferred", "failed": "ocr_failed",
             "interrupted": "ocr_interrupted", "done": "ocr_no_text"}
# The documents whose source_kind is remembered (by version) between searches.
SOURCE_KINDS_MAX = 4096


def _like_escape(value):
    """A filename is user data: '_' and '%' are LIKE wildcards, so they must be
    escaped or 'q1_report.pdf' would also match 'q1xreport.pdf'."""
    return (value.replace("\\", "\\\\")
                 .replace("%", "\\%")
                 .replace("_", "\\_"))


def _same_version(stored, given):
    """mtime/size as the index got them and as the caller has them now: numbers
    compare as numbers (1700000000 == 1700000000.0), anything else as text."""
    try:
        return float(stored) == float(given)
    except (TypeError, ValueError):
        return str(stored) == str(given)


def _join_chunks(chunks):
    """A page's text from its word-window chunks (chunk_text: each chunk repeats
    the last words of the one before): the longest overlap is dropped."""
    words = []
    for chunk in chunks:
        part = chunk.split()
        overlap = 0
        for size in range(min(len(words), len(part)), 0, -1):
            if words[-size:] == part[:size]:
                overlap = size
                break
        words.extend(part[overlap:])
    return " ".join(words)


class SqliteVecStore:
    def __init__(self, persist_path=None):
        self._lock = threading.RLock()
        self.persist_path = persist_path
        self.token_ttl_seconds = TOKEN_TTL_SECONDS
        self._pending = {}  # token -> {corpus_id, tenant_id, source_path, ...} (ephemeral)
        self._use_ollama = embeddings.use_ollama_embed()
        self._backend = embeddings.backend_name(self._use_ollama)
        self._query_vectors = retrieval.QueryVectors()
        self._dim = None
        self._vec_ready = False
        self._vocabularies = {}  # corpus_id -> (chunk signature, Vocabulary)
        self._source_kinds = {}  # doc_id -> ((path, mtime, size), source_kind.kind)

        db_path = persist_path if persist_path else ":memory:"
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.enable_load_extension(True)
        sqlite_vec.load(self._conn)
        self._conn.enable_load_extension(False)
        self._init_schema()
        self._load_meta()
        # Auto detection must not silently switch an existing server-backed index
        # to hashing merely because the model server is still starting.
        if config.BACKEND == "auto" and not self._use_ollama:
            existing = self._conn.execute("SELECT embedding FROM corpora").fetchall()
            if any((row[0] or "").split(":", 1)[0] in ("ollama", "openai") for row in existing):
                self._use_ollama = True
                self._backend = embeddings.backend_name(True)
        self._reembed_enabled = os.environ.get("RAG_REEMBED", "auto").strip().lower() == "auto"
        self._reembed_thread = None
        self._reembed_stop = threading.Event()
        self._reembed_errors = {}
        self._reembed_retry = {}
        self._prepare_reembedding()
        self._ocr_queue = queue.Queue()
        self._ocr_tokens = {}  # doc_id -> token of the upload whose OCR may still land
        self._ocr_bytes = 0
        self._ocr_thread = None
        self._recover_ocr()
        self._start_reembedding()

    # ----- schema ------------------------------------------------------------
    def _init_schema(self):
        c = self._conn
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE TABLE IF NOT EXISTS corpora (
                corpus_id TEXT PRIMARY KEY,
                tenant_id TEXT,
                embedding TEXT
            );
            CREATE TABLE IF NOT EXISTS reembed_jobs (
                corpus_id TEXT PRIMARY KEY,
                target TEXT NOT NULL,
                last_rowid INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS reembed_vectors (
                corpus_id TEXT NOT NULL,
                chunk_id TEXT NOT NULL,
                target TEXT NOT NULL,
                vector BLOB NOT NULL,
                PRIMARY KEY(corpus_id, chunk_id)
            );
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                corpus_id TEXT,
                tenant_id TEXT,
                source_path TEXT,
                title TEXT,
                file INTEGER,
                mtime INTEGER,
                size INTEGER,
                pages INTEGER,
                chunks INTEGER,
                indexed INTEGER,
                skip_reason TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_documents_corpus ON documents(corpus_id);
            CREATE TABLE IF NOT EXISTS pages (
                page_id TEXT PRIMARY KEY,
                doc_id TEXT,
                page_number INTEGER,
                section_path TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_pages_doc ON pages(doc_id);
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT,
                corpus_id TEXT,
                page_id TEXT,
                page_number INTEGER,
                section_path TEXT,
                text TEXT,
                vec_rowid INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_corpus ON chunks(corpus_id);
            """
        )
        # Indexes created before skip_reason existed are upgraded in place; the
        # column is nullable so old rows simply read as "no reason recorded".
        columns = {row[1] for row in c.execute("PRAGMA table_info(documents)")}
        if "skip_reason" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN skip_reason TEXT")
        # E03: the flattened ACL. Rows indexed before it existed read as
        # unrestricted at the query's default classification.
        if "acl_restricted" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN acl_restricted INTEGER")
        if "classification" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN classification INTEGER")
        # E29: a record's own rule (acl.require: NULL = no gate, else its level;
        # the principals are doc_acl rows with effect 'require'), the folder whose
        # ACL it follows, and the caller's version tag (/index/records).
        if "acl_require" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN acl_require INTEGER")
        if "acl_follows" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN acl_follows TEXT")
        if "content_tag" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN content_tag TEXT")
        c.execute("CREATE INDEX IF NOT EXISTS idx_documents_follows "
                  "ON documents(corpus_id, acl_follows)")
        # E10b: where a document's text came from. pages.kind is NULL for a text
        # layer, 'ocr' for a recognised page (ocr_status 'ok', or 'low_quality'
        # under RAG_OCR_MIN_QUALITY: indexed and marked, O6), 'skipped' for one OCR
        # could not read.
        if "ocr_state" not in columns:
            c.execute("ALTER TABLE documents ADD COLUMN ocr_state TEXT")
        page_columns = {row[1] for row in c.execute("PRAGMA table_info(pages)")}
        for name, kind in (("kind", "TEXT"), ("ocr_status", "TEXT"), ("ocr_quality", "INTEGER"),
                           ("ocr_lang", "TEXT"), ("ocr_rotation", "INTEGER"), ("ocr_text", "TEXT")):
            if name not in page_columns:
                c.execute("ALTER TABLE pages ADD COLUMN %s %s" % (name, kind))
        c.executescript("""
            CREATE TABLE IF NOT EXISTS doc_acl (
                doc_id TEXT,
                effect TEXT,
                principal TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_doc_acl_doc ON doc_acl(doc_id, effect, principal);
        """)
        has_fts = c.execute("SELECT 1 FROM meta WHERE key='fts_ready' AND value='1'").fetchone()
        c.executescript("""
            CREATE VIRTUAL TABLE IF NOT EXISTS chunk_text_fts USING fts5(
                text, corpus_id, content='chunks', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2');
            CREATE TRIGGER IF NOT EXISTS chunks_fts_insert AFTER INSERT ON chunks BEGIN
                INSERT INTO chunk_text_fts(rowid, text, corpus_id) VALUES(new.rowid, new.text, new.corpus_id);
            END;
            CREATE TRIGGER IF NOT EXISTS chunks_fts_delete AFTER DELETE ON chunks BEGIN
                INSERT INTO chunk_text_fts(chunk_text_fts, rowid, text, corpus_id)
                VALUES('delete', old.rowid, old.text, old.corpus_id);
            END;
            CREATE TRIGGER IF NOT EXISTS chunks_fts_update AFTER UPDATE ON chunks BEGIN
                INSERT INTO chunk_text_fts(chunk_text_fts, rowid, text, corpus_id)
                VALUES('delete', old.rowid, old.text, old.corpus_id);
                INSERT INTO chunk_text_fts(rowid, text, corpus_id) VALUES(new.rowid, new.text, new.corpus_id);
            END;
        """)
        if not has_fts:
            c.execute("INSERT INTO chunk_text_fts(chunk_text_fts) VALUES('rebuild')")
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('fts_ready', '1')")
        c.commit()

    def _load_meta(self):
        row = self._conn.execute("SELECT value FROM meta WHERE key='dim'").fetchone()
        if row is not None:
            try:
                self._dim = int(row[0])
            except (TypeError, ValueError):
                self._dim = None
        exists = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_vectors'"
        ).fetchone()
        self._vec_ready = exists is not None

    def _ensure_vec_table(self):
        """Create the vec0 table lazily, once the embedding dimension is known."""
        if self._vec_ready or self._dim is None:
            return
        self._conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunk_vectors USING vec0("
            "corpus_id TEXT PARTITION KEY, "
            "embedding FLOAT[%d] distance_metric=cosine, "
            "+chunk_id TEXT)" % self._dim
        )
        self._conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('dim', ?)", (str(self._dim),)
        )
        self._conn.commit()
        self._vec_ready = True

    # ----- embedding helpers -------------------------------------------------
    def _embed(self, texts):
        """Embed texts. Safe to call without the store lock: this only talks to
        the model server and touches no shared state."""
        return embeddings.embed_many(texts, self._use_ollama)

    def _embed_queries(self, texts):
        """The questions' vectors, each computed once (retrieval.QueryVectors)."""
        return self._query_vectors.get(self._backend, texts, self._embed)

    def _note_dim(self, vectors):
        """Record the embedding width the first time we see it (lock held)."""
        if self._dim is None and vectors and vectors[0]:
            self._dim = len(vectors[0])

    def _ensure_dim(self):
        if self._dim is not None:
            return
        try:
            vec = embeddings.embed_one("dimension probe", self._use_ollama)
            if vec:
                self._dim = len(vec)
        except Exception:  # noqa: BLE001
            pass

    def embedding_info(self):
        if self._use_ollama:
            provider = self._backend.split(":", 1)[0]
            model = config.EMBED_MODEL
        else:
            provider = "fallback-hashing"
            model = "signed-feature-hash"
        # Health must remain responsive even while the model server is loading.
        return {
            "provider": provider,
            "model_name": model,
            "dimension": self._dim if self._dim is not None else config.FALLBACK_EMBED_DIM,
            "normalized": True,
        }

    def _corpus_embedding_guard(self, corpus_id, tenant_id):
        """Enforce one embedding config per corpus (the spec's 409 case)."""
        row = self._conn.execute(
            "SELECT embedding FROM corpora WHERE corpus_id=?", (corpus_id,)
        ).fetchone()
        if row is None:
            self._conn.execute(
                "INSERT OR IGNORE INTO corpora(corpus_id, tenant_id, embedding) VALUES(?,?,?)",
                (corpus_id, tenant_id, self._backend),
            )
            self._conn.commit()
            return
        if row[0] != self._backend:
            if self._reembed_enabled and self._convertible(row[0]):
                self._start_reembedding()
                done, total = self._reembed_progress(corpus_id)
                raise Reindexing(corpus_id, done, total, self._reembed_errors.get(corpus_id))
            raise EmbeddingConflict(
                "Corpus %s for tenant %s was indexed with incompatible embedding "
                "settings: model=%s runtime=%s"
                % (corpus_id, tenant_id, row[0], self._backend)
            )

    def _convertible(self, old):
        old_prefix, sep, old_model = (old or "").partition(":")
        prefix, new_sep, model = self._backend.partition(":")
        return (sep and new_sep and old_prefix in ("ollama", "openai")
                and prefix in ("ollama", "openai") and old_prefix != prefix
                and old_model == model)

    def _prepare_reembedding(self):
        # A partial run belongs only to its target server. Switching back or to
        # a different target must never install those vectors.
        self._conn.execute("DELETE FROM reembed_vectors WHERE target != ? OR corpus_id NOT IN "
                           "(SELECT corpus_id FROM corpora WHERE embedding != ?)",
                           (self._backend, self._backend))
        self._conn.execute("DELETE FROM reembed_jobs WHERE target != ? OR corpus_id NOT IN "
                           "(SELECT corpus_id FROM corpora WHERE embedding != ?)",
                           (self._backend, self._backend))
        self._conn.commit()

    def _reembed_progress(self, corpus_id):
        total = self._conn.execute("SELECT COUNT(*) FROM chunks WHERE corpus_id=?", (corpus_id,)).fetchone()[0]
        done = self._conn.execute(
            "SELECT COUNT(*) FROM reembed_vectors s JOIN chunks c ON c.chunk_id=s.chunk_id "
            "AND c.corpus_id=s.corpus_id WHERE s.corpus_id=? AND s.target=?",
            (corpus_id, self._backend)).fetchone()[0]
        return done, total

    def reembedding_status(self):
        with self._lock:
            jobs = []
            for cid, tenant, old in self._conn.execute(
                    "SELECT corpus_id, tenant_id, embedding FROM corpora ORDER BY corpus_id").fetchall():
                if self._reembed_enabled and self._convertible(old):
                    done, total = self._reembed_progress(cid)
                    error = self._reembed_errors.get(cid)
                    retry_at = self._reembed_retry.get(cid, (0, 0))[0]
                    state = "error" if retry_at == float("inf") else ("waiting" if error else "reindexing")
                    jobs.append({"corpus_id": cid, "tenant_id": tenant, "state": state,
                                 "done": done, "total": total, "error": error})
            return {"mode": "auto" if self._reembed_enabled else "off", "corpora": jobs}

    def _start_reembedding(self):
        if not self._reembed_enabled:
            return
        with self._lock:
            if not any(self._convertible(row[0]) for row in
                       self._conn.execute("SELECT embedding FROM corpora")):
                return
            if self._reembed_thread is None or not self._reembed_thread.is_alive():
                self._reembed_thread = threading.Thread(target=self._reembed_worker, daemon=True,
                                                        name="rag-reembed")
                self._reembed_thread.start()

    def _reembed_worker(self):
        while not self._reembed_stop.is_set():
            with self._lock:
                jobs = [(cid, old) for cid, old in self._conn.execute(
                    "SELECT corpus_id, embedding FROM corpora ORDER BY corpus_id").fetchall()
                        if self._convertible(old)]
                if not jobs:
                    self._reembed_thread = None
                    return
                now = time.monotonic()
                ready = [(cid, old) for cid, old in jobs
                         if self._reembed_retry.get(cid, (0, 0))[0] <= now]
            if not ready:
                self._reembed_stop.wait(1.0)
                continue
            cid, old = ready[0]
            try:
                self._reembed_batch(cid, old)
                with self._lock:
                    self._reembed_retry.pop(cid, None)
                self._reembed_stop.wait(0.05)
            except Exception as exc:  # server may take minutes to load
                with self._lock:
                    detail = str(exc) or type(exc).__name__
                    self._reembed_errors[cid] = detail
                    previous = self._reembed_retry.get(cid, (0, 0))[1]
                    delay = min(max(1.0, previous * 2), 30.0)
                    retry_at = float("inf") if "dimension mismatch" in detail else time.monotonic() + delay
                    self._reembed_retry[cid] = (retry_at, delay)

    def _reembed_batch(self, cid, old):
        with self._lock:
            if self.persist_path and self.persist_path != ":memory:":
                total = self._conn.execute("SELECT COUNT(*) FROM chunks WHERE corpus_id=?", (cid,)).fetchone()[0]
                needed = 16 * 1024 * 1024 + total * (self._dim or 1024) * 4 * 3
                parent = os.path.dirname(os.path.abspath(self.persist_path))
                if shutil.disk_usage(parent).free < needed:
                    raise RuntimeError("insufficient free disk space for re-embedding")
            cursor = self._conn.execute("SELECT last_rowid FROM reembed_jobs WHERE corpus_id=? AND target=?",
                                        (cid, self._backend)).fetchone()
            last_rowid = cursor[0] if cursor else 0
            rows = self._conn.execute(
                "SELECT c.rowid, c.chunk_id, c.text FROM chunks c LEFT JOIN reembed_vectors s "
                "ON s.corpus_id=c.corpus_id AND s.chunk_id=c.chunk_id AND s.target=? "
                "WHERE c.corpus_id=? AND c.rowid>? AND s.chunk_id IS NULL ORDER BY c.rowid LIMIT 32",
                (self._backend, cid, last_rowid)).fetchall()
            if not rows:
                self._swap_reembedded(cid, old)
                self._reembed_errors.pop(cid, None)
                return
        vectors = self._embed([text for _, _, text in rows])
        if len(vectors) != len(rows) or any(not v or len(v) != self._dim for v in vectors):
            raise RuntimeError("embedding dimension mismatch or invalid embedding response (expected %s)" % self._dim)
        with self._lock:
            current = self._conn.execute("SELECT embedding FROM corpora WHERE corpus_id=?", (cid,)).fetchone()
            if not current or current[0] != old:
                return
            try:
                for (_, chunk_id, text), vector in zip(rows, vectors):
                    # A delete (or replacement) during the HTTP call wins.
                    exists = self._conn.execute("SELECT 1 FROM chunks WHERE corpus_id=? AND chunk_id=? AND text=?",
                                                (cid, chunk_id, text)).fetchone()
                    if exists:
                        self._conn.execute("INSERT OR REPLACE INTO reembed_vectors VALUES(?,?,?,?)",
                                           (cid, chunk_id, self._backend, sqlite_vec.serialize_float32(vector)))
                self._conn.execute("INSERT OR REPLACE INTO reembed_jobs VALUES(?,?,?)",
                                   (cid, self._backend, rows[-1][0]))
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            self._reembed_errors.pop(cid, None)

    def _swap_reembedded(self, cid, old):
        # The store lock protects all writes. The old vectors and identity are
        # replaced together, without touching chunks, text, FTS or ACL rows.
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            current = self._conn.execute("SELECT embedding FROM corpora WHERE corpus_id=?", (cid,)).fetchone()
            if not current or current[0] != old:
                self._conn.rollback()
                return
            missing = self._conn.execute(
                "SELECT 1 FROM chunks c LEFT JOIN reembed_vectors s ON s.corpus_id=c.corpus_id "
                "AND s.chunk_id=c.chunk_id AND s.target=? WHERE c.corpus_id=? AND s.chunk_id IS NULL LIMIT 1",
                (self._backend, cid)).fetchone()
            if missing:
                self._conn.rollback()
                self._conn.execute("DELETE FROM reembed_jobs WHERE corpus_id=?", (cid,))
                self._conn.commit()
                return
            rows = self._conn.execute(
                "SELECT c.vec_rowid, c.chunk_id, s.vector FROM chunks c JOIN reembed_vectors s "
                "ON s.corpus_id=c.corpus_id AND s.chunk_id=c.chunk_id AND s.target=? WHERE c.corpus_id=?",
                (self._backend, cid))
            for rowid, chunk_id, vector in rows:
                if rowid is None:
                    raise RuntimeError("chunk has no existing vector; cannot safely re-embed")
                self._conn.execute("DELETE FROM chunk_vectors WHERE rowid=?", (rowid,))
                self._conn.execute("INSERT INTO chunk_vectors(rowid, corpus_id, embedding, chunk_id) VALUES(?,?,?,?)",
                                   (rowid, cid, vector, chunk_id))
            self._conn.execute("UPDATE corpora SET embedding=? WHERE corpus_id=?", (self._backend, cid))
            self._conn.execute("DELETE FROM reembed_vectors WHERE corpus_id=?", (cid,))
            self._conn.execute("DELETE FROM reembed_jobs WHERE corpus_id=?", (cid,))
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def _ensure_corpus(self, corpus_id, tenant_id):
        self._conn.execute(
            "INSERT OR IGNORE INTO corpora(corpus_id, tenant_id, embedding) VALUES(?,?,?)",
            (corpus_id, tenant_id, self._backend),
        )

    # ----- access control (E03) ----------------------------------------------
    def _acl_snapshot(self, doc_id):
        return self._conn.execute(
            "SELECT acl_restricted, classification, acl_require, acl_follows "
            "FROM documents WHERE doc_id=?", (doc_id,)).fetchone()

    def _stored_acl(self, doc_id, snapshot):
        """The ACL as stored (for the own rule an update keeps)."""
        if snapshot is None:
            return None
        rows = self._conn.execute("SELECT effect, principal FROM doc_acl WHERE doc_id=?",
                                  (doc_id,)).fetchall()
        out = {"restricted": bool(snapshot[0]), "classification": snapshot[1],
               "allow": [p for e, p in rows if e == "allow"],
               "deny": [p for e, p in rows if e == "deny"]}
        if snapshot[2] is not None:
            out["require"] = [p for e, p in rows if e == "require"]
            out["require_classification"] = snapshot[2]
        if snapshot[3] is not None:
            out["follows"] = snapshot[3]
        return out

    def _write_acl(self, doc_id, acl, previous=None):
        """Store a document's flattened ACL. Without a new one the row keeps
        what it had: a re-upload that does not repeat the ACL must not drop
        it (the INSERT OR REPLACE of the document row would otherwise)."""
        if acl is None:
            if previous is not None:
                self._conn.execute(
                    "UPDATE documents SET acl_restricted=?, classification=?, acl_require=?, "
                    "acl_follows=? WHERE doc_id=?", tuple(previous) + (doc_id,))
            return
        self._conn.execute("DELETE FROM doc_acl WHERE doc_id=?", (doc_id,))
        require = acl.get("require")
        rows = ([(doc_id, "allow", p) for p in acl["allow"]]
                + [(doc_id, "deny", p) for p in acl["deny"]]
                + [(doc_id, "require", p) for p in require or ()])
        if rows:
            self._conn.executemany(
                "INSERT INTO doc_acl(doc_id, effect, principal) VALUES(?,?,?)", rows)
        self._conn.execute(
            "UPDATE documents SET acl_restricted=?, classification=?, acl_require=?, "
            "acl_follows=? WHERE doc_id=?",
            (1 if acl["restricted"] else 0, acl["classification"],
             None if require is None else acl.get("require_classification", 0),
             acl.get("follows"), doc_id))

    def update_acl(self, corpus_id, tenant_id, entries):
        """Replace the ACL of already known documents (metadata only, nothing
        is re-embedded): the document at each path and the records that follow
        that folder's ACL (acl.follows), whose own rule (acl.require) stays.
        Unknown paths are counted, not created."""
        parsed = [(norm_path(entry["path"]), access_filter.parse_doc_acl(entry["acl"]))
                  for entry in entries]
        updated = missing = 0
        with self._lock:
            for path, acl in parsed:
                doc_id = _doc_id(tenant_id, corpus_id, path)
                snapshot = self._acl_snapshot(doc_id)
                if snapshot is None:
                    missing += 1
                else:
                    self._write_acl(doc_id, access_filter.updated_acl(
                        acl, self._stored_acl(doc_id, snapshot)))
                    updated += 1
                for (record,) in self._conn.execute(
                        "SELECT doc_id FROM documents WHERE corpus_id=? AND acl_follows=?",
                        (corpus_id, path)).fetchall():
                    old = self._stored_acl(record, self._acl_snapshot(record))
                    self._write_acl(record, access_filter.updated_acl(acl, old, True))
                    updated += 1
            self._conn.commit()
        return {"updated": updated, "missing": missing}

    def record_tags(self, corpus_id, prefix, after="", limit=1000):
        """[(path, tag)] of the documents below `prefix` that carry a tag (records
        written with /ingest metadata.tag), in path order after `after`."""
        base = norm_path(prefix).rstrip("/") + "/"
        with self._lock:
            rows = self._conn.execute(
                "SELECT source_path, content_tag FROM documents WHERE corpus_id=? "
                "AND content_tag IS NOT NULL AND substr(source_path, 1, ?)=? AND source_path>? "
                "ORDER BY source_path LIMIT ?",
                (corpus_id, len(base), base, after or "", limit)).fetchall()
        return [(p, t) for p, t in rows]

    def _excluded(self, corpus_id, acl_sql, acl_params):
        """Does the access filter hide any searchable chunk of this corpus?"""
        return self._conn.execute(
            "SELECT EXISTS(SELECT 1 FROM chunks c JOIN documents d ON d.doc_id=c.doc_id "
            "WHERE c.corpus_id=? AND c.vec_rowid IS NOT NULL AND NOT (" + acl_sql + "))",
            [corpus_id] + acl_params).fetchone()[0] == 1

    def scope_stats(self, corpus_ids, access=None):
        """Counts over what the caller may see -- the per-user system view."""
        scope = list(corpus_ids or [])
        if not scope:
            return {"documents": 0, "pages": 0, "chunks": 0, "skipped": 0}
        acl_sql, acl_params = access_filter.sql_clause(access)
        marks = ",".join("?" * len(scope))
        where = "d.corpus_id IN (%s) AND d.file=1 AND %s" % (marks, acl_sql)
        params = scope + acl_params
        with self._lock:
            documents, pages, skipped, ocr_pending = self._conn.execute(
                "SELECT COUNT(*), IFNULL(SUM(d.pages), 0), "
                "IFNULL(SUM(CASE WHEN d.skip_reason IS NOT NULL THEN 1 ELSE 0 END), 0), "
                "IFNULL(SUM(CASE WHEN d.ocr_state='pending' THEN 1 ELSE 0 END), 0) "
                "FROM documents d WHERE " + where, params).fetchone()
            chunks = self._conn.execute(
                "SELECT COUNT(*) FROM chunks c JOIN documents d ON d.doc_id=c.doc_id WHERE "
                + where, params).fetchone()[0]
        return {"documents": documents, "pages": pages, "chunks": chunks, "skipped": skipped,
                "ocr_pending": ocr_pending}

    def table_headers(self, corpus_ids, access=None, limit=TABLE_HEADER_LIMIT):
        """([{path, headers}], truncated): the header lines of the tables (CSV, TSV,
        workbooks) the caller may see in the scope, in path order, at most `limit`.
        An empty scope has none."""
        scope = list(corpus_ids or [])
        if not scope:
            return [], False
        acl_sql, acl_params = access_filter.sql_clause(access)
        marks = ",".join("?" * len(scope))
        with self._lock:
            docs = [(doc_id, path) for doc_id, path in self._conn.execute(
                "SELECT d.doc_id, d.source_path FROM documents d WHERE d.corpus_id IN (%s) "
                "AND d.file=1 AND %s ORDER BY d.source_path" % (marks, acl_sql),
                scope + acl_params) if is_table(path)]
            first = {}
            chosen = docs[:limit]
            for start in range(0, len(chosen), 500):
                ids = [doc_id for doc_id, _ in chosen[start:start + 500]]
                # The first chunk of each sheet (SQLite returns the row of the MIN).
                for doc_id, page, text, _ in self._conn.execute(
                        "SELECT doc_id, page_number, substr(text, 1, 2000), MIN(rowid) "
                        "FROM chunks WHERE doc_id IN (%s) GROUP BY doc_id, page_number"
                        % ",".join("?" * len(ids)), ids):
                    first.setdefault(doc_id, {})[page or 0] = text
        out = []
        for doc_id, path in chosen:
            pages = first.get(doc_id) or {}
            headers = table_header(pages[k] for k in sorted(pages))
            if headers:
                out.append({"path": path, "headers": headers})
        return out, len(docs) > limit

    # ----- directory ---------------------------------------------------------
    def upsert_directory(self, corpus_id, tenant_id, path, acl=None):
        path = norm_path(path)
        doc_id = _doc_id(tenant_id, corpus_id, path)
        with self._lock:
            self._ensure_corpus(corpus_id, tenant_id)
            self._delete_doc_rows(doc_id)
            previous = self._acl_snapshot(doc_id)
            self._conn.execute(
                "INSERT OR REPLACE INTO documents("
                "doc_id, corpus_id, tenant_id, source_path, title, file, mtime, size, "
                "pages, chunks, indexed) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (doc_id, corpus_id, tenant_id, path, os.path.basename(path) or path,
                 0, None, None, 0, 0, 1),
            )
            self._write_acl(doc_id, acl, previous)
            self._conn.commit()
        return {"doc_id": doc_id, "file": False, "source_path": path}

    # ----- two-step file sync ------------------------------------------------
    def check(self, corpus_id, tenant_id, path, size, mtime, head_b64, acl=None):
        path = norm_path(path)
        with self._lock:
            self._corpus_embedding_guard(corpus_id, tenant_id)
        if not extract.is_supported(path):
            self._store_meta_only(corpus_id, tenant_id, path, size, mtime, "unsupported_type", acl)
            return None, "unsupported_type"
        if size is not None and size <= 0:
            self._store_meta_only(corpus_id, tenant_id, path, size, mtime, "empty_content", acl)
            return None, "empty_content"
        if size is not None and size > MAX_CONTENT_BYTES:
            self._store_meta_only(corpus_id, tenant_id, path, size, mtime, "too_large", acl)
            return None, "too_large"
        head = _decode_head(head_b64)
        if extract.ext_of(path) in extract.TEXT_EXTS and b"\x00" in head:
            self._store_meta_only(corpus_id, tenant_id, path, size, mtime, "invalid_content", acl)
            return None, "invalid_content"
        if not extract.extractor_available(path):
            self._store_meta_only(corpus_id, tenant_id, path, size, mtime,
                                  "extractor_unavailable", acl)
            return None, "extractor_unavailable"
        import hashlib
        token = hashlib.sha1(
            ("%s|%s|%s|%s" % (corpus_id, path, size, mtime)).encode("utf-8")
        ).hexdigest()
        with self._lock:
            self._pending[token] = {
                "corpus_id": corpus_id,
                "tenant_id": tenant_id,
                "source_path": path,
                "title": os.path.basename(path) or path,
                "size": size,
                "mtime": mtime,
                "acl": acl,
                "expires_at": time.time() + self.token_ttl_seconds,
            }
        return token, None

    def _store_meta_only(self, corpus_id, tenant_id, path, size, mtime, reason=None, acl=None):
        doc_id = _doc_id(tenant_id, corpus_id, path)
        with self._lock:
            self._ocr_tokens.pop(doc_id, None)  # an OCR of an earlier version must not land
            self._ensure_corpus(corpus_id, tenant_id)
            previous = self._acl_snapshot(doc_id)
            self._conn.execute(
                "INSERT OR REPLACE INTO documents("
                "doc_id, corpus_id, tenant_id, source_path, title, file, mtime, size, "
                "pages, chunks, indexed, skip_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (doc_id, corpus_id, tenant_id, path, os.path.basename(path) or path,
                 1, mtime, size, 0, 0, 0, reason),
            )
            self._write_acl(doc_id, acl, previous)
            self._conn.commit()

    def commit_content(self, token, raw):
        with self._lock:
            meta = self._pending.get(token)
            if meta is None:
                return None
            expires_at = meta.get("expires_at")
            if expires_at is not None and time.time() > expires_at:
                self._pending.pop(token, None)
                return None
            self._pending.pop(token, None)
        return self._ingest_raw(meta["corpus_id"], meta["tenant_id"], meta["source_path"],
                                meta["title"], raw, meta["mtime"], meta["size"], meta.get("acl"))

    # ----- direct ingest -----------------------------------------------------
    def ingest_text(self, corpus_id, tenant_id, source_path, title, text, metadata):
        metadata = metadata or {}
        pages = [(1, "root", text.strip())] if text and text.strip() else []
        with self._lock:
            self._corpus_embedding_guard(corpus_id, tenant_id)
            self._ocr_tokens.pop(_doc_id(tenant_id, corpus_id, norm_path(source_path)), None)
        return self._index_document(
            corpus_id=corpus_id,
            tenant_id=tenant_id,
            source_path=norm_path(source_path),
            title=title or os.path.basename(source_path),
            pages=pages,
            mtime=metadata.get("mtime"),
            size=metadata.get("size"),
            acl=metadata.get("acl"),
            tag=metadata.get("tag"),
        )

    def ingest_content(self, corpus_id, tenant_id, path, title, raw, metadata):
        metadata = metadata or {}
        return self._ingest_raw(corpus_id, tenant_id, norm_path(path),
                                title or os.path.basename(path), raw, metadata.get("mtime"),
                                metadata.get("size"), metadata.get("acl"))

    # ----- OCR (E10b) --------------------------------------------------------
    def _ingest_raw(self, corpus_id, tenant_id, source_path, title, raw, mtime, size, acl):
        """Index an upload. Pages without a text layer (and image files) are
        queued for OCR: the text pages are searchable at once, the rest follows
        when the background reader is done (documents.ocr_state 'pending')."""
        ingest_started = time.perf_counter()
        with self._lock:
            self._corpus_embedding_guard(corpus_id, tenant_id)
        extraction_started = time.perf_counter()
        pages = extract.extract_pages(raw, source_path)
        extraction_seconds = time.perf_counter() - extraction_started
        doc_id = _doc_id(tenant_id, corpus_id, source_path)
        need = (ocr.pages_to_read(raw, source_path, pages, extract.pdf_page_breaks())
                if ocr.available() else [])
        if not need:
            with self._lock:
                self._ocr_tokens.pop(doc_id, None)
            return self._index_document(corpus_id=corpus_id, tenant_id=tenant_id,
                                        source_path=source_path, title=title, pages=pages,
                                        mtime=mtime, size=size, acl=acl,
                                       ingest_started=ingest_started,
                                       extraction_seconds=extraction_seconds)
        token = uuid.uuid4().hex
        with self._lock:
            queued = self._ocr_bytes + len(raw) <= OCR_QUEUE_BYTES
            if queued:
                self._ocr_tokens[doc_id] = token
                self._ocr_bytes += len(raw)
            else:
                self._ocr_tokens.pop(doc_id, None)
        state = "pending" if queued else "deferred"
        result = self._index_document(corpus_id=corpus_id, tenant_id=tenant_id,
                                      source_path=source_path, title=title, pages=pages,
                                      mtime=mtime, size=size, acl=acl, ocr_state=state,
                                      ingest_started=ingest_started,
                                      extraction_seconds=extraction_seconds)
        if queued:
            self._ocr_queue.put({"doc_id": doc_id, "token": token, "corpus_id": corpus_id,
                                 "tenant_id": tenant_id, "source_path": source_path,
                                 "title": title, "raw": raw, "pages": pages, "need": need,
                                 "mtime": mtime, "size": size})
            self._start_ocr_worker()
        result["ocr"] = {"state": state, "pages": len(need)}
        if "warning" in result:
            result["warning"] = _OCR_SKIP[state]
        return result

    def _recover_ocr(self):
        """Uploads waiting for OCR lived in memory only, so after a restart their
        documents are marked for a resync instead of waiting forever."""
        with self._lock:
            self._conn.execute(
                "UPDATE documents SET ocr_state='interrupted', skip_reason=CASE WHEN chunks=0 "
                "THEN 'ocr_interrupted' ELSE skip_reason END WHERE ocr_state='pending'")
            self._conn.commit()

    def _start_ocr_worker(self):
        with self._lock:
            if self._ocr_thread is None or not self._ocr_thread.is_alive():
                self._ocr_thread = threading.Thread(target=self._ocr_loop, name="ocr",
                                                    daemon=True)
                self._ocr_thread.start()

    def _ocr_current(self, job):
        with self._lock:
            return self._ocr_tokens.get(job["doc_id"]) == job["token"]

    def _ocr_loop(self):
        while True:
            job = self._ocr_queue.get()
            try:
                self._ocr_job(job)
            except Exception as error:  # noqa: BLE001 -- one bad file must not stop the queue
                sys.stderr.write("ocr: %s failed: %s\n" % (job["source_path"], error))
                with self._lock:
                    if self._ocr_tokens.get(job["doc_id"]) == job["token"]:
                        self._ocr_tokens.pop(job["doc_id"], None)
                        self._conn.execute(
                            "UPDATE documents SET ocr_state='failed', skip_reason=CASE WHEN "
                            "chunks=0 THEN 'ocr_failed' ELSE skip_reason END WHERE doc_id=?",
                            (job["doc_id"],))
                        self._conn.commit()
            finally:
                with self._lock:
                    self._ocr_bytes -= len(job["raw"])
                self._ocr_queue.task_done()

    def _ocr_job(self, job):
        if not self._ocr_current(job):
            return  # replaced or deleted while it waited
        results = ocr.read_pages(job["raw"], job["source_path"], job["need"],
                                 lambda: self._ocr_current(job))
        if not self._ocr_current(job):
            return
        pages = list(job["pages"])
        meta = {}
        for number, read in results.items():
            meta[number] = {"status": read["status"], "quality": read["quality"],
                            "lang": read["lang"], "rotation": read["rotation"]}
            # O6: a low-quality page is indexed too, marked by its ocr_status
            if read["status"] in ocr.INDEXED and read["text"]:
                pages.append((number, "root", read["text"]))
        pages.sort(key=lambda page: page[0])
        # acl=None keeps the ACL stored with the upload (or changed since).
        self._index_document(corpus_id=job["corpus_id"], tenant_id=job["tenant_id"],
                             source_path=job["source_path"], title=job["title"], pages=pages,
                             mtime=job["mtime"], size=job["size"], acl=None, ocr_state="done",
                             page_meta=meta, still_current=lambda: self._ocr_current(job))
        with self._lock:
            if self._ocr_tokens.get(job["doc_id"]) == job["token"]:
                self._ocr_tokens.pop(job["doc_id"], None)

    def ocr_idle(self, timeout=None):
        """Wait until the OCR queue is empty (tests, maintenance); True when it is."""
        deadline = None if timeout is None else time.time() + timeout
        while self._ocr_queue.unfinished_tasks:
            if deadline is not None and time.time() > deadline:
                return False
            time.sleep(0.05)
        return True

    def _page_ocr(self, page_id):
        """{"quality", "lang"} of a recognised page (with "low_quality": True under
        RAG_OCR_MIN_QUALITY), None for a text layer."""
        row = self._conn.execute(
            "SELECT kind, ocr_quality, ocr_lang, ocr_status FROM pages WHERE page_id=?",
            (page_id,)).fetchone()
        if row and row[0] == "ocr":
            recognised = {"quality": row[1], "lang": row[2]}
            if row[3] == "low_quality":
                recognised["low_quality"] = True
            return recognised
        return None

    # ----- core indexing -----------------------------------------------------
    def _delete_doc_rows(self, doc_id):
        """Remove a document's pages + chunks + their vectors (for re-ingest)."""
        rowids = [
            r[0] for r in self._conn.execute(
                "SELECT vec_rowid FROM chunks WHERE doc_id=? AND vec_rowid IS NOT NULL",
                (doc_id,),
            ).fetchall()
        ]
        if rowids and self._vec_ready:
            self._conn.executemany(
                "DELETE FROM chunk_vectors WHERE rowid=?", [(rid,) for rid in rowids]
            )
        self._conn.execute("DELETE FROM reembed_vectors WHERE chunk_id IN "
                           "(SELECT chunk_id FROM chunks WHERE doc_id=?)", (doc_id,))
        self._conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        self._conn.execute("DELETE FROM pages WHERE doc_id=?", (doc_id,))

    def _index_document(self, corpus_id, tenant_id, source_path, title, pages, mtime, size,
                        acl=None, ocr_state=None, page_meta=None, still_current=None, tag=None,
                        ingest_started=None, extraction_seconds=0.0):
        ingest_started = ingest_started or time.perf_counter()
        """(Re)index one document. `page_meta` {page: {status, quality, lang,
        rotation}} marks recognised pages ('ocr') and unreadable ones ('skipped',
        recorded without text); `still_current()` is checked under the write lock
        so an OCR result never overwrites a newer upload or a deletion."""
        doc_id = _doc_id(tenant_id, corpus_id, source_path)
        page_meta = page_meta or {}
        page_records = []
        chunk_records = []
        chunk_texts = []
        numbers = {number for number, _, _ in pages}
        for number in sorted(n for n in page_meta if n not in numbers):
            page_records.append(("%s-p%d" % (doc_id, number), number, "root"))
        for (page_number, section_path, page_text) in pages:
            page_id = "%s-p%d" % (doc_id, page_number)
            page_records.append((page_id, page_number, section_path))
            parts = chunk_page(source_path, page_text)
            for ci, part in enumerate(parts):
                chunk_records.append({
                    "chunk_id": "%s-p%d-c%d" % (doc_id, page_number, ci),
                    "page_id": page_id,
                    "page_number": page_number,
                    "section_path": section_path,
                    "text": part,
                })
                chunk_texts.append(part)

        with self._lock:
            self._corpus_embedding_guard(corpus_id, tenant_id)

        # Embedding a large document takes minutes, so it runs outside the lock:
        # holding it here made every search wait for the whole ingest.
        embedding_started = time.perf_counter()
        vectors = self._embed(chunk_texts) if chunk_texts else []
        embedding_seconds = time.perf_counter() - embedding_started

        with self._lock:
            if still_current is not None and not still_current():
                return {"doc_id": doc_id, "superseded": True}
            # The corpus may have been reconfigured while we were embedding.
            self._corpus_embedding_guard(corpus_id, tenant_id)
            self._note_dim(vectors)
            self._ensure_vec_table()
            self._delete_doc_rows(doc_id)

            page_texts = {number: text for number, _, text in pages}
            for page_id, page_number, section_path in page_records:
                read = page_meta.get(page_number)
                kind = None if read is None else ("ocr" if read["status"] in ocr.INDEXED
                                                  else "skipped")
                # O3: the recognised page as read, for the task mode's extraction
                text = page_texts.get(page_number) if kind == "ocr" else None
                self._conn.execute(
                    "INSERT OR REPLACE INTO pages(page_id, doc_id, page_number, section_path, "
                    "kind, ocr_status, ocr_quality, ocr_lang, ocr_rotation, ocr_text) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (page_id, doc_id, page_number, section_path, kind,
                     read and read["status"], read and read["quality"], read and read["lang"],
                     read and read["rotation"], text),
                )

            for idx, rec in enumerate(chunk_records):
                vec_rowid = None
                if idx < len(vectors) and vectors[idx] and self._vec_ready:
                    cur = self._conn.execute(
                        "INSERT INTO chunk_vectors(corpus_id, embedding, chunk_id) VALUES(?,?,?)",
                        (corpus_id, sqlite_vec.serialize_float32(vectors[idx]), rec["chunk_id"]),
                    )
                    vec_rowid = cur.lastrowid
                self._conn.execute(
                    "INSERT OR REPLACE INTO chunks("
                    "chunk_id, doc_id, corpus_id, page_id, page_number, section_path, text, vec_rowid) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (rec["chunk_id"], doc_id, corpus_id, rec["page_id"], rec["page_number"],
                     rec["section_path"], rec["text"], vec_rowid),
                )

            # A file that yielded no text (typically a scanned PDF) is kept so
            # the operator can see it exists, but not counted as indexed -- it
            # is not searchable, and the reason is what drives the OCR backlog.
            skip_reason = None if chunk_records else _OCR_SKIP.get(ocr_state,
                                                                   EMPTY_EXTRACTION_WARNING)
            previous = self._acl_snapshot(doc_id)
            self._conn.execute(
                "INSERT OR REPLACE INTO documents("
                "doc_id, corpus_id, tenant_id, source_path, title, file, mtime, size, "
                "pages, chunks, indexed, skip_reason, ocr_state, content_tag) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (doc_id, corpus_id, tenant_id, source_path, title, 1, mtime, size,
                 len(page_records), len(chunk_records), 1 if chunk_records else 0,
                 skip_reason, ocr_state, tag),
            )
            # Same transaction as the chunks: a search never sees the new
            # chunks without the ACL that guards them.
            self._write_acl(doc_id, acl, previous)
            self._conn.commit()
        timings = {
            "total_seconds": time.perf_counter() - ingest_started,
            "extraction_seconds": extraction_seconds,
            "embedding_seconds": embedding_seconds,
        }
        embed_calls = (len(chunk_texts) + 31) // 32 if self._use_ollama else 0
        return index_result(doc_id, page_records, chunk_records, source_path, size,
                            timings, embed_calls)

    # ----- delete ------------------------------------------------------------
    def drop_tree(self, corpus_id, path, keep_exact):
        path = norm_path(path)
        deleted_docs = 0
        deleted_pages = 0
        deleted_chunks = 0
        with self._lock:
            docs = self._conn.execute(
                "SELECT doc_id, source_path FROM documents WHERE corpus_id=?", (corpus_id,)
            ).fetchall()
            victims = []
            for doc_id, sp in docs:
                if not under(sp, path):
                    continue
                if keep_exact and norm_path(sp) == path:
                    continue
                victims.append(doc_id)
            for doc_id in victims:
                self._ocr_tokens.pop(doc_id, None)  # a queued OCR must not bring it back
                deleted_pages += self._conn.execute(
                    "SELECT COUNT(*) FROM pages WHERE doc_id=?", (doc_id,)
                ).fetchone()[0]
                deleted_chunks += self._conn.execute(
                    "SELECT COUNT(*) FROM chunks WHERE doc_id=?", (doc_id,)
                ).fetchone()[0]
                self._delete_doc_rows(doc_id)
                self._conn.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))
                self._conn.execute("DELETE FROM doc_acl WHERE doc_id=?", (doc_id,))
                deleted_docs += 1
            # Drop the corpus registration if it is now empty.
            remaining = self._conn.execute(
                "SELECT COUNT(*) FROM documents WHERE corpus_id=?", (corpus_id,)
            ).fetchone()[0]
            if remaining == 0:
                self._conn.execute("DELETE FROM corpora WHERE corpus_id=?", (corpus_id,))
            self._conn.commit()
        return {
            "corpus_id": corpus_id,
            "path": path,
            "keep_exact": keep_exact,
            "deleted_documents": deleted_docs,
            "deleted_pages": deleted_pages,
            "deleted_chunks": deleted_chunks,
        }

    # ----- retrieval ---------------------------------------------------------
    def _vocabulary(self, corpus_ids, acl_sql="1", acl_params=(), acl_key=None):
        """The scope's accented words, rebuilt when any of its corpora change.

        When the access filter hides part of the scope, the vocabulary is
        built from the visible chunks only: a word that exists only in a
        hidden document must not steer the query repair."""
        scope = tuple(corpus_ids)
        marks = ",".join("?" * len(scope))
        where = "c.corpus_id IN (%s) AND %s" % (marks, acl_sql)
        params = list(scope) + list(acl_params)
        source = "chunks c JOIN documents d ON d.doc_id=c.doc_id"
        signature = self._conn.execute(
            "SELECT COUNT(*), IFNULL(MAX(c.rowid), 0) FROM " + source + " WHERE " + where,
            params,
        ).fetchone()
        key = (scope, acl_key)
        cached = self._vocabularies.get(key)
        if cached is not None and cached[0] == signature:
            return cached[1]
        rows = self._conn.execute(
            "SELECT c.text FROM " + source + " WHERE " + where + " LIMIT ?",
            params + [REACCENT_MAX_CHUNKS],
        )
        vocabulary = reaccent.build(text for (text,) in rows)
        if acl_key is not None and len(self._vocabularies) >= 64:
            # Per-caller vocabularies are bounded; the unfiltered ones stay.
            for stale in [k for k in self._vocabularies if k[1] is not None][:16]:
                self._vocabularies.pop(stale, None)
        self._vocabularies[key] = (signature, vocabulary)
        return vocabulary

    def _source_kind(self, context):
        """source_kind.kind of a hit's document (40/7): its name, else the word counts
        of its pages, kept per document version. Called under the store lock."""
        doc_id = context.get("doc_id")
        meta = context.get("metadata") or {}
        version = (context.get("source_path"), meta.get("mtime"), meta.get("size"))
        cached = self._source_kinds.get(doc_id)
        if cached is not None and cached[0] == version:
            return cached[1]

        def page_words():
            return source_kind.page_word_counts(self._conn.execute(
                "SELECT page_number, text FROM chunks WHERE doc_id=? ORDER BY rowid",
                (doc_id,)).fetchall())
        found = source_kind.kind(context.get("source_path"), page_words)
        if len(self._source_kinds) >= SOURCE_KINDS_MAX:
            self._source_kinds.clear()
        self._source_kinds[doc_id] = (version, found)
        return found

    def search_context(self, corpus_id, question, top_k=3, max_context_tokens=4000,
                       corpus_ids=None, source_paths=None, evidence_chunk_ids=None,
                       access=None, lexical_stems=False, alternates=None):
        scope = normalize_corpus_ids(corpus_id, corpus_ids)
        if not scope:
            return [], {"chunk_hits_count": 0, "estimated_tokens": 0}
        # E03: the access filter is part of every query below (dense, lexical,
        # evidence, counts), never a post-filter over the results.
        acl_sql, acl_params = access_filter.sql_clause(access)
        with self._lock:
            totals = {}
            filtered = {}
            for cid in scope:
                tenant = "default"
                row = self._conn.execute(
                    "SELECT tenant_id FROM corpora WHERE corpus_id=?", (cid,)
                ).fetchone()
                if row is not None and row[0]:
                    tenant = row[0]
                self._corpus_embedding_guard(cid, tenant)
                totals[cid] = self._conn.execute(
                    "SELECT COUNT(*) FROM chunks c JOIN documents d ON d.doc_id=c.doc_id "
                    "WHERE c.corpus_id=? AND c.vec_rowid IS NOT NULL AND " + acl_sql,
                    [cid] + acl_params,
                ).fetchone()[0]
                # The partitioned KNN cannot take the filter, so a corpus with
                # hidden chunks is ranked with the filtered exact scan instead.
                filtered[cid] = access is not None and self._excluded(cid, acl_sql, acl_params)
            total = sum(totals.values())

            k = min(max(top_k, 0), 50)
            if not question or not self._vec_ready or k == 0 or total == 0:
                return [], {"chunk_hits_count": total, "estimated_tokens": 0}

            queries = query_split.split_question(question)
            alternates = retrieval.alternates_of(alternates)
            repair = None
            if REACCENT_ACTIVE:
                if any(filtered.values()):
                    vocabulary = self._vocabulary(
                        scope, acl_sql, acl_params,
                        tuple(sorted(access["principals"])) + (
                            access["clearance"], access["membership_known"],
                            access["default_classification"]))
                else:
                    vocabulary = self._vocabulary(scope)
                repair = vocabulary.repair
            # Embed each clause once per process, not once per corpus partition.
            qvecs = [v for v in self._embed_queries(
                query_split.retrieval_questions(question, alternates, repair=repair)) if v]
            if repair:
                queries = [repair(q) for q in queries]
                alternates = [repair(a) for a in alternates]
            if not qvecs:
                return [], {"chunk_hits_count": total, "estimated_tokens": 0}

            k = min(k, total)
            pool_size = retrieval.pool_size(k)
            # The dense search looks further only for spreading candidates
            # (retrieval.spread); the ranking fuses the first pool_size alone.
            spread_margin = 0.0 if source_paths else SPREAD_MARGIN
            wide_size = retrieval.spread_pool_size(k, spread_margin)
            marks = ",".join("?" * len(scope))
            clause = "c.corpus_id IN (%s)" % marks
            bindings = list(scope)
            if source_paths:
                source_clauses = []
                for source in source_paths[:20]:
                    source = norm_path(source.replace("\\", "/"))
                    if "/" in source:
                        source_clauses.append("lower(d.source_path)=lower(?)")
                        bindings.append(source)
                    else:
                        source_clauses.append("(d.source_path LIKE ? ESCAPE '\\' OR lower(d.source_path)=lower(?))")
                        bindings.extend(["%/" + _like_escape(source), source])
                clause += " AND (" + " OR ".join(source_clauses) + ")"
            if access is not None:
                clause += " AND " + acl_sql
                bindings.extend(acl_params)
            runs = []
            for qvec in qvecs:
                blob = sqlite_vec.serialize_float32(qvec)
                kept = []
                for cid in scope:
                    if not totals[cid]:
                        continue
                    if source_paths or filtered[cid]:
                        rows = self._conn.execute(
                            "SELECT c.chunk_id, vec_distance_cosine(v.embedding, ?) AS distance "
                            "FROM chunks c JOIN documents d ON d.doc_id=c.doc_id "
                            "JOIN chunk_vectors v ON v.rowid=c.vec_rowid WHERE " + clause +
                            " AND c.corpus_id=? ORDER BY distance, c.chunk_id LIMIT ?",
                            [blob] + bindings + [cid, wide_size]).fetchall()
                    else:
                        rows = self._conn.execute(
                            "SELECT chunk_id, distance FROM chunk_vectors "
                            "WHERE corpus_id=? AND embedding MATCH ? AND k=? ORDER BY distance",
                            (cid, blob, min(wide_size, totals[cid])),
                        ).fetchall()
                    for chunk_id, distance in rows:
                        score = 1.0 - float(distance)
                        # Rows arrive best-first, so the first one under the floor
                        # ends this corpus's list.
                        if MIN_SCORE_ACTIVE and score < MIN_SCORE:
                            break
                        kept.append((chunk_id, score))
                # Corpora compete on one cosine scale per sub-question; the
                # sub-questions themselves are interleaved afterwards, so a
                # strong corpus cannot take every slot from a sub-question.
                kept.sort(key=lambda hit: retrieval.rank_key(hit[1], hit[0]))
                runs.append(kept[:wide_size])
            dense = query_split.interleave([run[:pool_size] for run in runs], pool_size)
            ranked_ids = {chunk_id for chunk_id, _ in dense}
            further = [hit for hit in query_split.interleave(runs, wide_size)
                       if hit[0] not in ranked_ids]
            dense_scores = dict(dense + further)
            query_terms = retrieval.lexical_terms(question, queries, alternates=alternates)
            lexical = []
            if query_terms:
                scope_expression = " OR ".join('"' + cid.replace('"', '""') + '"' for cid in scope)
                if lexical_stems:
                    # R-K11: an inflected word finds its stem's other forms.
                    text_expression = " OR ".join(
                        '"%s"%s' % (text, "*" if prefix else "")
                        for text, prefix in retrieval.lexical_terms(question, queries, True,
                                                                    alternates))
                else:
                    text_expression = " OR ".join('"' + term + '"' for term in query_terms)
                expression = "corpus_id:(" + scope_expression + ") AND text:(" + text_expression + ")"
                lexical = [row[0] for row in self._conn.execute(
                    "SELECT c.chunk_id FROM chunk_text_fts "
                    "JOIN chunks c ON c.rowid=chunk_text_fts.rowid "
                    "JOIN documents d ON d.doc_id=c.doc_id WHERE chunk_text_fts MATCH ? AND " +
                    clause + " ORDER BY bm25(chunk_text_fts, 1.0, 0.0), c.chunk_id LIMIT ?",
                    [expression] + bindings + [pool_size]).fetchall()]
            evidence = []
            for chunk_id in (evidence_chunk_ids or [])[:8]:
                if self._conn.execute(
                    "SELECT 1 FROM chunks c JOIN documents d ON d.doc_id=c.doc_id WHERE " +
                    clause + " AND c.chunk_id=?", bindings + [chunk_id]).fetchone():
                    evidence.append(chunk_id)
            hits = retrieval.fuse([chunk_id for chunk_id, _ in dense], lexical, evidence)
            ranked = len(hits)
            known = set(hits)
            hits += [chunk_id for chunk_id, _ in further if chunk_id not in known]
            lexical_rank = {chunk_id: rank for rank, chunk_id in enumerate(lexical, 1)}

            pool = []
            spread_docs = set()
            seen_text = set()
            for position, chunk_id in enumerate(hits):
                row = self._conn.execute(
                    "SELECT c.doc_id, c.page_id, c.page_number, c.section_path, c.text, "
                    "c.corpus_id, d.title, d.source_path, d.file, d.mtime, d.size "
                    "FROM chunks c JOIN documents d ON c.doc_id=d.doc_id "
                    "WHERE c.chunk_id=?",
                    (chunk_id,),
                ).fetchone()
                if row is None:
                    continue
                (doc_id, page_id, page_number, section_path, text,
                 chunk_corpus, title, source_path, file_flag, mtime, size) = row
                text_key = (chunk_corpus, " ".join(text.casefold().split()))
                if text_key in seen_text:
                    continue
                seen_text.add(text_key)
                score = dense_scores.get(chunk_id)
                if score is None:
                    distances = [self._conn.execute(
                        "SELECT vec_distance_cosine(v.embedding, ?) FROM chunk_vectors v "
                        "JOIN chunks c ON c.vec_rowid=v.rowid WHERE c.chunk_id=?",
                        (sqlite_vec.serialize_float32(qvec), chunk_id)).fetchone()
                        for qvec in qvecs]
                    score = max((1.0 - distance[0] for distance in distances if distance), default=0.0)
                if MIN_SCORE_ACTIVE and score < MIN_SCORE:
                    continue
                if position >= ranked:
                    # A spreading candidate: one per document is all it can use.
                    if doc_id in spread_docs:
                        continue
                    spread_docs.add(doc_id)
                pool.append({
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "page_id": page_id,
                    "corpus_id": chunk_corpus,
                    "title": title,
                    "source_path": source_path,
                    "page_number": page_number,
                    "section_path": section_path or "root",
                    "text": text,
                    "score": round(score, 6),
                    "score_breakdown": {
                        "chunk": round(score, 6),
                        "page": 0.0,
                        "doc": 0.0,
                        "keyword": 1.0 if chunk_id in lexical else 0.0,
                    },
                    "metadata": {
                        "file": bool(file_flag),
                        "mtime": mtime,
                        "size": size,
                    },
                })
            pool = retrieval.spread(pool, k, spread_margin,
                                    lexical_rank=lambda c: lexical_rank.get(c["chunk_id"]))
            if SECONDARY_ACTIVE:
                source_kind.mark(pool, self._source_kind)
                source_kind.mark_guides(pool, question)
                source_kind.mark_descriptions(pool)
                pool = source_kind.primary_first(pool, k, SECONDARY_MARGIN)

            contexts = []
            used_tokens = 0
            for context in pool:
                est = _estimate_tokens(context["text"])
                if contexts and used_tokens + est > max_context_tokens:
                    continue
                used_tokens += est
                contexts.append(context)
                recognised = self._page_ocr(context["page_id"])
                if recognised:
                    context["ocr"] = recognised
                if len(contexts) >= k:
                    break
            return contexts, {"chunk_hits_count": total, "estimated_tokens": used_tokens,
                              "dense_candidates": len(dense), "lexical_candidates": len(lexical),
                              "evidence_revalidated": len(evidence), "retrieval": "dense+fts5",
                              "access_filter": access is not None,
                              "alternates": len(alternates)}

    # ----- whole-document retrieval ------------------------------------------
    def document_context(self, corpus_id, source_path, max_context_tokens=12000, access=None):
        """Every chunk of ONE document, in reading order.

        Deliberately NOT a search: when the user points at a file and asks for
        an analysis of it, similarity ranking would silently drop the sections
        that happen not to match the question. The caller names the document, so
        the whole document is the context — bounded only by the token budget,
        which the debug block reports.
        """
        target = norm_path(source_path or "")
        base = target.rsplit("/", 1)[-1]
        # A hidden document is answered exactly like a missing one.
        acl_sql, acl_params = access_filter.sql_clause(access)
        columns = ("SELECT d.doc_id, d.title, d.source_path, d.file, d.mtime, d.size "
                   "FROM documents d WHERE d.corpus_id=? AND d.file=1 AND " + acl_sql)
        with self._lock:
            row = self._conn.execute(
                columns + " AND d.source_path=?", [corpus_id] + acl_params + [target]).fetchone()
            if row is None and base:
                row = self._conn.execute(
                    columns + " AND d.source_path LIKE ? ESCAPE '\\' "
                    "ORDER BY LENGTH(d.source_path) LIMIT 1",
                    [corpus_id] + acl_params + ["%/" + _like_escape(base)]).fetchone()
            if row is None:
                return [], _document_debug(None, 0, 0, 0)
            doc_id, title, sp, file_flag, mtime, size = row
            rows = self._conn.execute(
                "SELECT chunk_id, page_id, page_number, section_path, text "
                "FROM chunks WHERE doc_id=? ORDER BY page_number, rowid",
                (doc_id,)).fetchall()
        meta = {"doc_id": doc_id, "title": title, "source_path": sp,
                "file": bool(file_flag), "mtime": mtime, "size": size}
        contexts = []
        used_tokens = 0
        for chunk_id, page_id, page_number, section_path, text in rows:
            est = _estimate_tokens(text)
            if contexts and used_tokens + est > max_context_tokens:
                break
            used_tokens += est
            contexts.append(_document_chunk_context(
                corpus_id, meta, chunk_id, page_id, page_number, section_path, text))
            with self._lock:
                recognised = self._page_ocr(page_id)
            if recognised:
                contexts[-1]["ocr"] = recognised
        return contexts, _document_debug(meta, len(rows), len(contexts), used_tokens)

    # ----- recognised pages for the task mode (O3) ---------------------------
    def document_ocr(self, corpus_id, source_path, mtime, size, access):
        """The OCR pages the index holds for ONE file, so the office agent's
        extraction does not read a scan again. Only for the exact path, only when
        the caller's `access` lets it see the file (None: the adapter enforces no
        ACL, as in every retrieval call; the HTTP route requires the field), and
        only for the same version (mtime, and the size when both are known).

        {"state": "done", "pages": [{"page", "text", "quality", "lang",
        "low_quality"}], "skipped_pages": [...]}; else the state alone: "none"
        (not indexed, hidden, or not this version: answered alike), "pending",
        "deferred", "interrupted", "failed" or "no_text"."""
        if mtime is None:
            return {"state": "none"}
        target = norm_path(source_path or "")
        acl_sql, acl_params = access_filter.sql_clause(access)
        with self._lock:
            row = self._conn.execute(
                "SELECT d.doc_id, d.mtime, d.size, d.ocr_state FROM documents d WHERE "
                "d.corpus_id=? AND d.file=1 AND d.source_path=? AND " + acl_sql,
                [corpus_id, target] + acl_params).fetchone()
            if row is None or not _same_version(row[1], mtime) \
                    or (row[2] is not None and size is not None and not _same_version(row[2], size)):
                return {"state": "none"}
            doc_id, _, _, state = row
            if state in ("pending", "deferred", "interrupted", "failed"):
                return {"state": state}
            pages = self._conn.execute(
                "SELECT page_number, page_id, kind, ocr_status, ocr_quality, ocr_lang, ocr_text "
                "FROM pages WHERE doc_id=? AND kind IN ('ocr', 'skipped') ORDER BY page_number",
                (doc_id,)).fetchall()
            out, skipped = [], []
            for number, page_id, kind, status, quality, lang, text in pages:
                if kind == "skipped":
                    skipped.append({"page": number, "reason": status, "quality": quality})
                    continue
                if text is None:  # indexed before O3: the page's chunks, overlap removed
                    text = _join_chunks([r[0] for r in self._conn.execute(
                        "SELECT text FROM chunks WHERE page_id=? ORDER BY rowid", (page_id,))])
                if text.strip():
                    out.append({"page": number, "text": text, "quality": quality, "lang": lang,
                                "low_quality": status == "low_quality"})
        if not out:
            return {"state": "no_text", "skipped_pages": skipped}
        return {"state": "done", "pages": out, "skipped_pages": skipped}

    # ----- full-coverage enumeration -----------------------------------------
    def match_chunks(self, corpus_ids, match_terms, mode="any", access=None,
                     path_prefixes=None, limit=200, offset=0):
        """EVERY visible chunk of the scope that matches the terms (not a top-k),
        in reading order (path, page, position), one page of it at a time.
        Scope, folder and access filters are part of the query."""
        scope = normalize_corpus_ids(None, corpus_ids)
        expression = retrieval.fts_query(match_terms, mode)
        if not scope or not expression:
            return [], {"total": 0, "documents": 0}
        acl_sql, acl_params = access_filter.sql_clause(access)
        clause = "c.corpus_id IN (%s) AND d.file=1 AND %s" % (",".join("?" * len(scope)), acl_sql)
        bindings = list(scope) + list(acl_params)
        if path_prefixes:
            paths = []
            for prefix in path_prefixes:
                prefix = norm_path(prefix.replace("\\", "/")).rstrip("/")
                paths.append("(d.source_path=? OR d.source_path LIKE ? ESCAPE '\\')")
                bindings.extend([prefix, _like_escape(prefix) + "/%"])
            clause += " AND (" + " OR ".join(paths) + ")"
        base = ("FROM chunk_text_fts JOIN chunks c ON c.rowid=chunk_text_fts.rowid "
                "JOIN documents d ON d.doc_id=c.doc_id WHERE chunk_text_fts MATCH ? AND " + clause)
        with self._lock:
            for cid in scope:
                row = self._conn.execute("SELECT tenant_id, embedding FROM corpora WHERE corpus_id=?", (cid,)).fetchone()
                if row and self._reembed_enabled and self._convertible(row[1]):
                    self._corpus_embedding_guard(cid, row[0])
            total, documents = self._conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT c.doc_id) " + base,
                [expression] + bindings).fetchone()
            rows = self._conn.execute(
                "SELECT c.chunk_id, c.doc_id, c.corpus_id, d.title, d.source_path, "
                "c.page_number, c.text, c.page_id " + base +
                " ORDER BY d.source_path, c.page_number, c.rowid LIMIT ? OFFSET ?",
                [expression] + bindings + [int(limit), int(offset)]).fetchall()
            keys = ("chunk_id", "doc_id", "corpus_id", "title", "source_path", "page_number",
                    "text")
            out = []
            for row in rows:
                chunk = dict(zip(keys, row[:-1]))
                recognised = self._page_ocr(row[-1])
                if recognised:
                    chunk["ocr"] = recognised
                out.append(chunk)
        return out, {"total": total, "documents": documents}

    # ----- stats -------------------------------------------------------------
    def stats(self):
        with self._lock:
            documents = self._conn.execute(
                "SELECT COUNT(*) FROM documents WHERE file=1"
            ).fetchone()[0]
            pages = self._conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
            chunks = self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            corpora = self._conn.execute("SELECT COUNT(*) FROM corpora").fetchone()[0]
            skipped = dict(self._conn.execute(
                "SELECT skip_reason, COUNT(*) FROM documents "
                "WHERE file=1 AND skip_reason IS NOT NULL GROUP BY skip_reason"
            ).fetchall())
        return {"documents": documents, "pages": pages, "chunks": chunks,
                "corpora": corpora, "skipped": skipped}

    def skipped_documents(self, corpus_id=None, corpus_ids=None, access=None):
        """Files we know about but cannot answer from, with the reason.

        This is what tells an operator which documents need OCR or a format fix,
        instead of them silently never appearing in any answer. With `corpus_ids`
        and `access` it is a user's view: only documents that user may see.
        """
        sql = ("SELECT d.doc_id, d.source_path, d.corpus_id, d.size, d.skip_reason, d.ocr_state "
               "FROM documents d WHERE d.file=1 AND (d.skip_reason IS NOT NULL OR d.ocr_state "
               "IN ('pending', 'deferred', 'interrupted', 'failed') OR EXISTS(SELECT 1 FROM pages p "
               "WHERE p.doc_id=d.doc_id AND p.kind='skipped'))")
        params = []
        scope = normalize_corpus_ids(corpus_id, corpus_ids)
        if scope:
            sql += " AND d.corpus_id IN (%s)" % ",".join("?" * len(scope))
            params += scope
        if access is not None:
            acl_sql, acl_params = access_filter.sql_clause(access)
            sql += " AND " + acl_sql
            params += acl_params
        out = []
        with self._lock:
            rows = self._conn.execute(sql + " ORDER BY d.source_path", params).fetchall()
            for doc_id, path, corpus, size, reason, state in rows:
                item = {"source_path": path, "corpus_id": corpus, "size": size,
                        "reason": reason or (_OCR_SKIP.get(state) if state != "done" else None)
                        or "ocr_pages_skipped"}
                if state:
                    item["ocr_state"] = state
                # E10b: the pages OCR could not read, listed even when the rest of
                # the document is searchable.
                pages = self._conn.execute(
                    "SELECT page_number, ocr_status, ocr_quality FROM pages "
                    "WHERE doc_id=? AND kind='skipped' ORDER BY page_number", (doc_id,)).fetchall()
                if pages:
                    item["skipped_pages"] = [{"page": n, "reason": s, "quality": q}
                                             for n, s, q in pages]
                out.append(item)
        return out
