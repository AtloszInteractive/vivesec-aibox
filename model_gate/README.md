# model_gate: the machine's GPU gate (P5)

A small stdlib-only proxy in front of the Ollama. Every adapter of the box (the
Matrix AI and every further instance, e.g. the Office AI) sends its model calls
here, so the apps take turns on the one GPU instead of racing for it. It runs
on the host as `vivesec-matrix-gpu-gate.service` (DynamicUser, loopback only),
installed by the `gate` phase of [spark_install.py](../scripts/spark/README.md).

## Classes

The adapter names the class of each call in the `X-GPU-Class` header
(`adapter/gpu_gate.py`):

| Class | Who | Examples |
| --- | --- | --- |
| `chat` | a user waits for the answer | grounded/hybrid chat, conversation title |
| `task` | jobs of the adapter's heavy scheduler and its slot holders | whole-document analysis, person summaries, agent tasks |
| `background` | the adapter's GPU broker; any call without a known class | relationship analysis (graph extraction) |

Rules:

- `MATRIX_GPU_GATE_SLOTS` calls run at once (P9; the Ollama's
  `OLLAMA_NUM_PARALLEL` is the same number); a running call is never
  interrupted;
- with more than one slot, one is kept for chat: `task` and `background` calls
  together hold at most `slots - 1`, `task` at most `MATRIX_GPU_GATE_MAX_TASK`,
  `background` at most `MATRIX_GPU_GATE_MAX_BACKGROUND`;
- when a slot frees up, the waiting call of the highest class that its limit
  lets in goes next, then the oldest;
- after a call of a higher class ended, the lower classes may not take the last
  free slot for `MATRIX_GPU_GATE_GRACE` seconds (a chat turn makes several calls
  in a row); with one slot this is the old rule: they wait;
- a call that has waited `MATRIX_GPU_GATE_MAX_WAIT` seconds goes next whatever
  its class (no starvation), but still within the slots and its class limit;
- a caller that hangs up while waiting leaves the queue; one that hangs up while
  its call runs (even before the first token) ends the upstream call and frees
  the slot (35/5);
- a call may name itself with `X-GPU-Ticket: <8–64 of A-Z a-z 0-9 _ ->`; while
  it waits, `GET /ticket/<ticket>` tells its place (see Paths). The adapter does
  this for the chat questions the UI waits on, so the UI can show "the model is
  busy, position N" (35/5, M1-4);
- a call with `X-GPU-Exclusive: 1` (the Office AI task's steps and its file
  proposal, 34/1; the adapter's `ADAPTER_TASK_EXCLUSIVE`) runs alone: it starts
  only when no call runs (and after the grace), nothing starts while it runs,
  and once it is next in turn the calls behind it wait so the running ones
  drain. A chat ranks before a task, so it may still go first; after
  `MATRIX_GPU_GATE_MAX_WAIT` the exclusive call goes before everything. Why: the
  Ollama decodes parallel calls in one batch, and a batch gives slightly
  different logits than a call alone, so at temperature 0 and a fixed seed the
  same task could take another plan or ask other questions. The price: a chat
  may wait for one running task step (typically 10–60 s), and parallel tasks
  take turns step by step. With one slot the header changes nothing.

Inside one app the adapter still decides first (`ADAPTER_HEAVY_WORKERS` heavy
jobs at once, the GPU broker lets graph extraction wait for that adapter's
chat). The gate decides between the apps and bounds them all. Nothing goes around it: the adapters'
`OLLAMA_URL` is the gate, so while it is down their model calls fail (systemd
restarts it).

## Paths

| Path | Behaviour |
| --- | --- |
| `POST /api/chat`, `/api/generate`, `/api/embed`, `/api/embeddings`, `/v1/chat/completions`, `/v1/completions`, `/v1/embeddings` | queued by class, then streamed through |
| `GET /api/tags`, `/api/version`, `/api/ps`, `/v1/models`; `POST /api/show` | passed through, not queued |
| `GET /health` | the slots and class limits, the running calls per class, the waiting calls, the exclusive calls (running, waiting, total) and per class: calls, forced, abandoned, total and longest wait |
| `GET /ticket/<ticket>` | where the call with that `X-GPU-Ticket` is: `{"state": "waiting", "position": 1-based place in turn, "waiting", "running", "class", "waited": seconds}`, `{"state": "running"}` or `{"state": "unknown"}` (not arrived or done); 400 for an invalid ticket |
| anything else (`/api/pull`, `/api/delete`, `/api/create`, `/api/copy`, ...) | 404 |

The upstream unreachable: 502. Every queued call writes one line to stderr
(journal): class, path, wait, run time, status; never content.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `MATRIX_GPU_GATE_PORT` | required (installer: 8094) | loopback port it listens on |
| `MATRIX_GPU_GATE_UPSTREAM` | required (installer: `MATRIX_OLLAMA_URL`) | the Ollama, a loopback `http://` URL |
| `MATRIX_GPU_GATE_GRACE` | 2 | seconds the lower classes wait after a higher class's call (0–3600) |
| `MATRIX_GPU_GATE_MAX_WAIT` | 240 | seconds after which a waiting call goes next whatever its class (1–3600) |
| `MATRIX_GPU_GATE_SLOTS` | 1 (installer: 4, own Ollama only) | calls at once (1–16) |
| `MATRIX_GPU_GATE_MAX_TASK` | slots − 1 | most `task` calls at once (1 – slots − 1) |
| `MATRIX_GPU_GATE_MAX_BACKGROUND` | 1 | most `background` calls at once (1 – slots − 1) |

A missing or invalid value stops the gate (exit 2) and the installation; there
is no fallback that would let calls go around it. The defaults match the
adapter's `ADAPTER_GPU_GRACE_SECONDS` and `ADAPTER_GPU_MAX_WAIT_SECONDS`.

## Run and test

```bash
MATRIX_GPU_GATE_PORT=8094 MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:11435 python3 gate.py
```

```powershell
Push-Location model_gate; python -m unittest discover -p "*_test.py"; Pop-Location
```

The tests use a fake upstream; they show the ordering, not real-model latency.
`measure.py` measures it on a box (chat turns through the gate and straight to
the Ollama, with and without an agent-like task load, and embedding latency
during a generation); the dev Spark result is in
[scripts/spark/README.md](../scripts/spark/README.md#gpu-gate-matrix_gpu_gate_-p5).

```bash
python3 model_gate/measure.py --ollama http://127.0.0.1:11435 --out /var/tmp/gate-measure.json
```

It sends real model calls and slows whatever else runs on the box for about
15 minutes; run it on a dev box. `--users 1,2,4` (P9) only measures that many
users asking at once through the gate (`--task-load 2`: with two agent loops
running meanwhile), a few minutes.

`MATRIX_GPU_GATE_EMBED_UPSTREAM` optionally selects a separate loopback HTTP upstream for `/v1/embeddings` only. Unset, embeddings use `MATRIX_GPU_GATE_UPSTREAM`. The gate sets vLLM priority from its own GPU class decision, ignoring the caller.
