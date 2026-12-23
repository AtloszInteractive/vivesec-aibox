# Video analysis measurement (E71 V0)

Measures the candidate models of the video analysis before anything is integrated: RF-DETR
(objects), SigLIP 2 (search by description), Whisper (speech). Development only, never
shipped. Everything runs on the CPU of the Spark in one container without a network; only
`fetch` (the weights) goes out, and `translate` calls the box's own model through the GPU gate.

On the Spark, in `~/e71-video`:

```bash
docker build -t e71-video-eval:v0 src
bash src/run.sh fetch videos fetch
bash src/public_clips.sh ~/e71-video/public                     # dry run without own videos
bash src/run.sh visual videos visual /videos/kepi /out --embedder base --detector small
bash src/run.sh speech videos speech /videos/beszed /out --whisper turbo --language hu
python3 src/video_eval.py translate out/videos/queries.json http://127.0.0.1:8094
bash src/run.sh search videos search /out/small_base_fps1 /out/queries.json --embedder base
```

- Videos go to `videos/kepi` and `videos/beszed`; `<name>.txt` beside a speech video is its
  exact transcript, an empty file means that nothing is said.
- The query list format is in the head of `video_eval.py`. Queries marked `holdout` are
  scored only with `--holdout`, once, at the end.
- `search_report.json` compares Hungarian (`hu`), a human English text (`en`) and the box's
  translation (`hu_en`), each over whole frames, object crops and both. `separation` tells
  whether a score could ever say "not found" (0.5 = chance).
- `realtime` is processing time / video length on `--cpus 10` (`CPUS=` changes it).

Tests of the scoring: `python -m unittest video_score_test` in this folder.

The labelled sample set is `sample_queries.json` (public Wikimedia clips, labelled from the
contact sheets of `sheets.py` before any result was read). `run_all.sh` runs the whole
measurement, `run_extra.sh` adds speech with a fixed language and the chat latency
(`chat_latency.py`) during an analysis.

## V1 service acceptance client

`acceptance_client.py` is a separate Python 3 stdlib-only client; it does not start
models, use the GPU or write local results. It requires the existing 11 labelled
visual files, the selected Hungarian speech videos, and their same-stem `.txt`
reference transcripts. Inputs and this directory may be read-only. Point it only
at a service you control, ideally isolated and configured as in V1:

```bash
# Set VIDEO_KEY in the environment without putting the secret in the command line.
python3 harness/video_eval/acceptance_client.py \
  --url http://127.0.0.1:8087 --visual-dir /mounted/kepi \
  --speech /mounted/beszed/clean1.mp4 --speech /mounted/beszed/clean2.mp4
```

For environment-only configuration, set `ACCEPTANCE_URL`,
`ACCEPTANCE_VISUAL_DIR`, `ACCEPTANCE_SPEECH_JSON` (a JSON array of absolute
speech-video paths), and `VIDEO_KEY`. Command-line options override the
corresponding acceptance variables. For example, with the harness mounted at
`/acceptance`, samples mounted read-only, and these variables already set in
the invoking environment:

```bash
docker exec -e ACCEPTANCE_URL -e ACCEPTANCE_VISUAL_DIR -e ACCEPTANCE_SPEECH_JSON \
  -e VIDEO_KEY SERVICE_CONTAINER python3 -B /acceptance/video_eval/acceptance_client.py
```

`http://127.0.0.1:8087` addresses the service in the same container, including
when it runs with `--network none`. The service must already be listening there.
The image needs Python 3 and its standard library; no host Python, model weights,
network access beyond that loopback connection, or writable mount is needed by
the client. Set the environment securely; avoid putting secrets or confidential
paths in shell history or diagnostic logs. Docker administrators can inspect
container processes and environment.

Replace the example speech paths with the actual two clean V0 Hungarian clips for
the 3.9% comparison. Repeat `--speech` for further samples, but their aggregate
is then not directly comparable to that baseline. Silence references may be
empty; if the aggregate reference has zero words, WER is undefined. Accents
count. The output contains aggregate counts, errors and reference words (the
exact WER fraction), not queries, file names, IDs, transcripts or service
response bodies. It uses the service-ranked first five hits and `first_rank`
with the best moment and ±5 seconds; negative queries are counted separately,
not treated as missed positive queries. The parser filters heldout rows before
JSON-decoding query objects and fails closed if the checked-in one-object-per-line
format or expected 27/20/11 counts changes.

The fixed-language V0 baseline on the two clean Hungarian references is 10
errors / 256 words (3.9% when rounded); the comparison uses that exact
fraction rather than the rounded percentage.

The client uploads with new random IDs, one video at a time, and deletes its IDs
afterward, including on ordinary errors or Ctrl-C. Uploads and deletion modify
the selected service; abrupt termination, network failure or a failed DELETE can
leave content there. Cleanup failures are reported without IDs. The client never
deletes other known IDs. It does not retry failed operations or clear the service.
Use TLS or a trusted private connection for confidential content. A nonzero
exit means an incomplete evaluation or cleanup, not a threshold failure;
inspect the individual numerical results and threshold booleans.

Visual wall time includes upload, polling and active-search probes; it is not
pure model CPU time and is comparable to the 641 s V0 baseline only under
matching hardware, threads, load and conditions. Search latency includes network
and response parsing. A sample is recorded only when the analysis is observed
active both before and after the search, against previously ready visual videos.
If analysis is too fast or no such sample is observed, the latency result is
`null`, not a pass. Concurrent work on the service can invalidate comparisons.
The analysis timeout defaults to 7500 s per video; request timeout and polling
interval are configurable with `--help`.

Focused tests (no models, external service or network):

```bash
cd harness/video_eval
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest video_score_test acceptance_client_test
```
