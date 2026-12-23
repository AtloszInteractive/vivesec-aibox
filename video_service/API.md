# video_service API (E71)

The contract between the adapter and the internal video service. The adapter side is built
against this file with a mock, so a change here needs the agreement of both sides.

## Trust boundary

- The service knows **no users, rooms, paths or file names**. It gets an opaque `video_id` and
  bytes. The adapter decides on every request which videos the caller may see.
- Every route except `GET /health` needs the header `X-Video-Key` (compared in constant time).
  Without a configured key of at least 32 characters the service does not start.
- `video_id` is 32 lower-case hex characters, chosen by the adapter. A replaced file gets a new id.
  Anything else in its place is `404 not_found`, before the disk is touched.
- The video is hostile input: only the MP4/MOV and Matroska/WebM demuxers and the `file` protocol
  are enabled in ffmpeg and ffprobe, every run has a time limit, and the analysis is a separate
  process that can be killed without stopping the API.
- No outgoing connection while running, no telemetry. Query texts, transcripts and file names are
  never logged.

Errors are JSON: `{"error": "<code>"}`. All other answers are JSON too, except the pictures. Every route may
answer `401 unauthorized`, `400 invalid_request`, `404 not_found`, `503 overload` (too many connections),
`503 storage` and `503 internal`. An answer given before the whole body was read (`401`, `409`, `413`, `503`)
still reaches a client that is sending: the service answers, then reads and drops the rest for a short
time before it closes.

## Routes

### `GET /health`

`200 {"ok": true, "busy": bool, "queued": n, "index_version": "..."}`. `503 {"ok": false, "error":
"models_missing" | "storage"}` when a video could not be analysed.

### `PUT /videos/<id>`

The raw video as the body, streamed to disk, never held in memory. `Content-Length` is required.

| Header | Values | Default |
| --- | --- | --- |
| `X-Video-Transcript` | `on`, `off` | `off`; an unknown value is `off` |
| `X-Video-Language` | `auto`, `hu`, `en`, `da`, `de` | `auto`; an unknown value is `auto` |

`202 {"id", "state": "queued"}`. `409 exists`, `411 length_required`, `413 too_large`, `400
incomplete` (the body ended early; nothing is kept), `503 queue_full`, `507 no_space`.

### `GET /videos/<id>`

```json
{"id": "...", "state": "analyzing", "progress": 40, "reason": null, "stale": false,
 "video": {"seconds": 79.9, "width": 854, "height": 480, "codec": "h264"},
 "transcript": "ready", "language": "hu", "thumbs": 80,
 "labels": [{"label": "person", "max_at_once": 4, "spans": [[1.0, 5.0]]}]}
```

- `state`: `queued`, `analyzing`, `ready`, `failed`. `ready` and `failed` are final.
- `progress`: 0-100, never goes back during one analysis and moves at least every 30 s of video.
- `reason` of a failed one: `not_a_video`, `no_video_stream`, `too_long`, `too_many_pixels`,
  `timeout`, `crashed`, `no_space`, `internal`.
- `transcript`: `off` (not asked for), `pending`, `none` (no audio or no speech), `ready`, `failed`.
  Text the recognizer itself is unsure of (typically invented for noise) is left out.
  A failed transcript does not fail the video.
- `stale`: analysed by other models than the current ones; it is not searched until it is sent again.
- `max_at_once` is the most seen in one sampled frame, not a number of different people.
- `video`, `labels`, `thumbs` are present once known.

### `GET /videos`

`200 {"videos": [{"id", "state", "progress", "stale"}]}`: all of them, for the adapter's reconciliation.

### `DELETE /videos/<id>`

`200 {"deleted": bool}`, also for an unknown id. When it answers, the video, its index, pictures
and transcript are gone, and an analysis that was running can no longer write anything back.

### `POST /search`

```json
{"video_ids": ["..."], "query": "fehér furgon", "sources": ["image", "speech"], "top": 20}
```

- `video_ids` is required. **An empty list finds nothing.** A missing or malformed list is
  `400 invalid_request`, never "all videos". At most 5000 ids.
- `query`: 1–300 characters. `sources`: one or both, default both. `top`: 1–50, default 20.

```json
{"image": [{"video_id": "...", "start": 12.0, "end": 18.0, "at": 14.0, "score": 0.147, "thumb": 14}],
 "speech": [{"video_id": "...", "start": 28.9, "end": 38.9, "text": "..."}],
 "searched": 3, "skipped": [{"id": "...", "why": "unknown"}]}
```

- The two lists are ranked separately; their scores are not comparable and are never merged.
  `score` ranks, it is not a probability.
- Image hits come from whole frames and object crops. The 10 best moments **of each video** compete
  (a moment counts once, with its best score), so a parked car in one video cannot push out the others;
  hits of one video at most 5 s apart are one result with its best moment in `at`.
- Speech: every query word has to occur as the beginning of a word of the segment or of the
  segment next to it, ignoring case and accents. More and closer matches first.
- `why`: `unknown`, `not_ready`, `stale`.
- A search does not wait for a running analysis to finish. Searches beyond the parallel limit wait up
  to 15 s for their turn, then `503 busy`.

### `GET /videos/<id>/thumbs/<n>`

`200` a JPEG, at most 640 px wide. `404` for a missing one.

### `GET /videos/<id>/transcript`

`200 {"language": "hu", "segments": [{"start": 0.3, "end": 10.9, "text": "..."}]}`. `409 not_ready`
unless `transcript` is `ready` or `none` (`none` has no segments).

## Restart and storage

- One analysis at a time, in the order of arrival. The queue is on disk: after a restart, waiting
  and interrupted videos are analysed again from the start. One that was interrupted twice by a
  crash fails with `crashed`. A stop by SIGTERM (an update, a restart of the box) is not a crash: the
  service ends within 5 s, the video waits again and nothing is counted.
- The result is written aside and becomes visible in one step. The copy of the video is deleted
  when the analysis ends, whatever its result.
- `index_version` names the models, their revisions and the sampling. Vectors of different versions
  are never compared.

## Settings

| Variable | Default | |
| --- | --- | --- |
| `VIDEO_KEY` | none | required, at least 32 characters |
| `VIDEO_HOST`, `VIDEO_PORT` | `127.0.0.1`, `8087` | |
| `VIDEO_DATA_DIR` | `/data` | index, pictures and the waiting videos |
| `VIDEO_MAX_BYTES` | `209715200` | 200 MB |
| `VIDEO_MAX_SECONDS` | `600` | 10 minutes; of the real content, whatever the header says |
| `VIDEO_MAX_PIXELS` | `8847360` | 4096x2160 |
| `VIDEO_MAX_QUEUE` | `20` | waiting videos |
| `VIDEO_THREADS` | `10` | CPU threads of the analysis |
| `VIDEO_FPS` | `1` | sampled frames per second |
| `VIDEO_TIMEOUT` | `7200` | seconds for one analysis |

A value that is not a number or out of range falls back to the default with a log line.
