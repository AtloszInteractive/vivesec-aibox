# Video routes of the adapter (E71)

The contract between the adapter and the UI. Behind it the adapter talks to the internal video
service (`video_service/API.md`), which the UI never sees.

## Access

- A video is a file of the box's own store. It is reachable exactly when its **path** is inside the
  request scope **and** visible under the ACL, decided anew on every request, also for a picture
  and for every part of a playback. Nothing about it is cached.
- An id the caller may not see, an unknown id and a malformed id get the same answer:
  `404 {"ok": false, "error": "not-found"}`.
- `id` is 32 lower-case hex characters. No path or file name is ever part of a URL.
- Reading needs the scope and the ACL; `meta` and `retry` need a store writer as well, like the
  upload (`403 not_allowed`). An invisible id is `404` for a writer too.
- `ADAPTER_VIDEO=off` or no usable service address: the routes answer `404`, `store/info` says
  `"video": null`, and the upload follows the existing rules unchanged: `415 type_not_allowed` with the
  default list, an ordinary stored file where `ADAPTER_UPLOAD_EXTENSIONS` allows the type. Switched on,
  the three video extensions always take the video way, whatever that list says.

All answers are JSON with `ok`; errors are `{"ok": false, "error": "<code>"}`. When the video
service does not answer: `503 video_unavailable`.

- The original is reached only by the `stream` route; the document route `/api/v1/ui/file` answers `404` for
  a video. A download is the same URL with the `download` attribute.

## Store routes

- `GET /api/v1/ui/store/info` gains `"video": {"max_bytes", "max_seconds", "extensions":
  [".mov", ".mp4", ".webm"], "transcript": bool}`. The document fields stay as they are.
- `POST /api/v1/ui/store/upload` takes these extensions as a raw body with the video limit; the
  document limit stays what it was. A video in the JSON form (the ViVeSecBox tile) is
  `415 type_not_allowed`.
- The upload is scanned like any file. Then its record is final: `status: "stored"`,
  `reason: "video"`. **The content never goes to the RAG or the graph.**
- `POST /api/v1/ui/store/delete` of a video or of a folder above it: the video is gone from every
  route at once, also when the video service is down; its index, pictures and transcript are
  deleted there as soon as it answers. An overwritten video gets a new id, the old one is deleted
  the same way.

## Video routes

### `POST /api/v1/ui/video/list`

`{"path": "<folder>"}`, optional: only below this folder.

```json
{"ok": true, "videos": [{"id": "...", "path": "/storage/local/team/kapu.mp4", "name": "kapu.mp4",
  "size": 1234, "modified": 1797950000000, "state": "ready", "progress": 100, "stale": false, "reason": null,
  "seconds": 79.9, "transcript": "ready", "language": "hu", "camera": "", "recorded_at": null,
  "labels": [{"label": "person", "max_at_once": 4, "spans": [[1.0, 5.0]]}]}]}
```

`state`: `waiting` (not handed over yet), `queued`, `analyzing`, `ready`, `failed`. `reason`,
`transcript`, `labels` as in the service. `stale`: analysed by an older model version, it plays but is
not searched until `retry`. Newest first.

### `POST /api/v1/ui/video/get`

`{"id"}` → `{"ok": true, "video": {...}}`, the same fields.

### `POST /api/v1/ui/video/meta`

`{"id", "camera": "Kapu 1", "recorded_at": "2026-12-22T14:30:00"}` → the video. `camera` at most
100 characters without control characters, `recorded_at` a local ISO time or `null`; else
`400 invalid_request`.

### `POST /api/v1/ui/video/search`

`{"query", "path"?, "ids"?, "sources"?: ["image", "speech"], "top"?: 1-50}`

```json
{"ok": true, "image": [{"id": "...", "path": "...", "name": "...", "camera": "", "recorded_at": null,
   "start": 12.0, "end": 18.0, "at": 14.0, "score": 0.147, "thumb": 14}],
 "speech": [{"id": "...", "path": "...", "name": "...", "camera": "", "recorded_at": null,
   "start": 28.9, "end": 38.9, "text": "..."}],
 "searched": 3, "not_ready": 1}
```

- The adapter computes the visible videos and hands over only their ids. `path` and `ids` only
  narrow that set; ids that are not visible are dropped without a word. A `path` outside the request
  scope is refused as in the store routes; one without videos finds nothing. An empty `ids` list, like an
  empty visible set, finds nothing and does not call the service.
- A hit for an id that was not handed over is dropped, whatever the service answers.
- More than 5000 videos left after narrowing (the limit of the service): `409 too_many_videos`, the
  service is not called. The search is never cut silently; the user narrows by folder.
- `422 query_not_allowed`: a search for people by origin, religion, health, sexual orientation or
  political opinion (GDPR Article 9). The service is not called. The list of terms is in one
  module, with HU, EN, DA and DE terms; clothing and objects stay searchable ("fekete ruhás nő").
- A search is written to the query log the way a chat question is, a refused one too, as refused. Where the
  box asks for a case number or a legal basis, the request carries the same purpose fields as a chat
  question (`case_ref`, `case_mode`, `legal_basis`) and gets the same answers without them (`428`).

### `GET /api/v1/ui/video/<id>/stream`

The original file. One `Range: bytes=a-b`, `a-` or `-n` gives `206` with `Content-Range`; an
unsatisfiable one `416` with `Content-Range: bytes */<size>`; no range, several ranges or a
malformed one gives the whole file with `200`. Always `Accept-Ranges: bytes`, `Content-Type`
`video/mp4`, `video/quicktime` or `video/webm`, `X-Content-Type-Options: nosniff`,
`Cache-Control: private, no-store`. The file is streamed, never read into memory.

### `GET /api/v1/ui/video/<id>/thumb/<n>`

`200 image/jpeg` with `nosniff` and `Cache-Control: private, no-store`; `404` for a missing one.

### `POST /api/v1/ui/video/transcript`

`{"id"}` → `{"ok": true, "language": "hu", "segments": [{"start", "end", "text"}]}`;
`409 not_ready` while there is none.

### `POST /api/v1/ui/video/summary`

`{"id", "start": true}` begins a summary of the transcript, `{"id"}` reads it:
`{"ok": true, "state": "none" | "running" | "ready" | "failed", "text": "...", "points":
[{"at": 12.0, "text": "..."}], "language": "hu"}`. It runs in the adapter's heavy scheduler. Every
point names a time that exists in the transcript; a point with another time is dropped.
`409 not_ready` without a transcript with text.

### `POST /api/v1/ui/video/retry`

`{"id"}`: sends a failed or stale video again → the video. `409 not_failed` otherwise.
