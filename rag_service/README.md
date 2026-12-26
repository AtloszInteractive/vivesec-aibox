# RAG service: embedding identity and SQLite re-embedding

The SQLite index records an embedding identity per corpus, such as
`ollama:bge-m3` or `openai:bge-m3`. At startup and on a later conflict,
`RAG_REEMBED=auto` (the default) starts one background worker to rebuild
corpora when the **same model** moves between Ollama and an OpenAI-compatible
embedding server. `RAG_REEMBED=off` disables this; unknown values also mean
off. The setting is read at startup. Different model names and the hashing
backend are never converted; incompatible identities still return HTTP 409.
The JSON store does not support automatic re-embedding and retains its 409.

The SQLite worker stores batches of up to 32 vectors separately with the target
identity and a persistent cursor. It pauses briefly between batches, checks disk
space, retries an unavailable model server with exponential backoff, and resumes
after a restart. Partial vectors for a different target are discarded on
startup. A dimension mismatch stops that corpus until restart and is reported
in health; it cannot change the active index. If automatic backend detection
cannot reach a server at startup but the database contains a server-backed
corpus, SQLite keeps the configured server identity instead of switching to
hashing. Run one RAG service process per SQLite index.

A rebuilding corpus rejects search, lexical matching and ingest with HTTP 503:
`{"ok":false,"error":"reindexing","code":"reindexing","done":N,"total":M}`
and `Retry-After: 30`. Clients must retry; this is not an empty search result.
Other completed corpora remain searchable. Deletes and ACL updates remain
available, including while a batch is being embedded. The worker swaps all of a
corpus's vectors and its identity in one transaction; chunk text and IDs, FTS,
metadata, and ACLs are retained. The final swap can briefly block requests and
requires additional database and journal space. Back up the database before
maintenance and allow free space for staging and the atomic swap.

`GET /health` includes `reembedding.mode` and a `corpora` list with tenant,
corpus ID, `done`, `total`, `state` (`reindexing`, `waiting`, or `error`) and
an optional error. `waiting` includes transient server and free-space errors;
`error` indicates a stopped dimension mismatch. Health does not wait for the
embedding server. The adapter keeps rejected uploads pending rather than
marking them indexed and returns a localized retry message for chat.
