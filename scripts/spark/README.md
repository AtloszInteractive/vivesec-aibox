# Matrix AI on a DGX Spark (E07 M1)

Installs the AI Box stack on a DGX Spark: the Matrix AI (this repository's
standalone stack, reached through the ViVeSecBox proxy tunnel) and further app
instances such as the paired Office AI (below). The Spark is ours: the partner's
Dokumentum AI that used to run next to it has been retired. The installer still
supports a box that carries it (`MATRIX_PARTNER=present`, the default, and the
shared Ollama), described under "Next to the Dokumentum AI".
Plan and open questions: `docs/hu/ViVeSec_AIBox_Matrix_Telepito_Frissites_Terv_20261120.md`
(local only).

```text
ViVeSecBox ──mTLS──▶ :7476 tunnel front (nginx) ──▶ 127.0.0.1:18476 tunnel gateway ──VVS-Identity──▶ adapter :8088
                       client cert vs. ViVeSecBox CA      (matrix_tunnel/gateway.py)                    standalone
                                                               │
                                                               └──▶ auth :8097 /auth/tunnel/token (mapped users only)
                                                                         /auth/admin/* (mapped administrators only)
ViVeSecBox ──▶ :80 pairing, :443 mTLS ──▶ paired instance (Office AI) adapter
adapter ──▶ rag :8090 ──▶ own Ollama 127.0.0.1:11435 (vivesec-ollama; MATRIX_OLLAMA=own)
adapter ──▶ GPU gate :8094 (model_gate) ──▶ the same Ollama (generation)
adapter ──▶ clamav :3310          ui :8080 (loopback; the web front on :8443 serves every instance)
adapter ──▶ deck renderer :8086 (vivesec-deck-render, LibreOffice; MATRIX_DECK_RENDER=on)
```

## Preparing a vLLM release (model store and packer)

The signed `KIT.json` selects the model server: `"model_server":"vllm"` uses
vLLM; an absent field (including preparatory **R1**) uses Ollama. `matrix.conf`
cannot select it. vLLM requires `MATRIX_PARTNER=absent`, `MATRIX_OLLAMA=own` and
the own loopback `MATRIX_OLLAMA_URL` (e.g. `http://127.0.0.1:11435`) for going back.

On the build Spark, download each pinned revision into its own local folder
(`hf download <repo> --revision <revision> --local-dir <folder>`), then:

```bash
sudo python3 pack_vllm_models.py add qwen4:35b-a3b <qwen-folder>
sudo python3 pack_vllm_models.py add bge-m3 <bge-folder>
python3 pack_vllm_models.py list
```

The revisions are `00b1f612ea8c24739c2fc38d010d92ce54349e22` for
`nvidia/Qwen4-35B-A3B-NVFP4` and `5617a9f61b028005a4858fdac845db406aefb181`
for `BAAI/bge-m3`. Import checks the whole snapshot against the Hugging Face
revision, ignoring `.cache/` and bge's `onnx/` and `imgs/`. `--offline` is an
explicit trust of the local folder, without that check. The content-addressed
store is `/var/lib/vivesec-matrix-models`, outside the vault; each model mount
is an exact, pinned tree of read-only blob hard links. No model is deleted on a
server switch.

Set `MATRIX_GEN_MODEL=qwen4:35b-a3b`, `MATRIX_EMBED_MODEL=bge-m3` and the
build-only `MATRIX_VLLM_IMAGE=<name>@sha256:<digest>` in the build Spark's
`matrix.conf`, then run `pack_release.py --version <version> --min-from
<preparatory-version> --out <directory> --notes-en <notes>`. The release carries
`vivesec-vllm`, not `vivesec-ollama`, pins both manifests, and declares
`compat.reindex=true`. The preparatory version must be installed everywhere first:
it knows how to prefetch the models before an update.

For a vLLM release, the installer validates `MATRIX_EMBED_PORT` (8091),
`MATRIX_LLM_PORT` (8093), `MATRIX_EMBED_MEMORY` (0.1), `MATRIX_LLM_MEMORY` (0.5),
`MATRIX_LLM_MAX_SEQS` (12), `MATRIX_LLM_MAX_LEN` (131072) and
`MATRIX_VLLM_START_WAIT` (600). They do not select a model server. The sum of the
memory fractions must be at most 0.8. Unset gate limits become 12 slots, 6 task
slots and 2 background slots for vLLM (Ollama keeps its previous defaults).
`ADAPTER_TASK_EXCLUSIVE` defaults to off for vLLM; an explicit setting in the
app configuration still wins.

`pack_models.py --kit <kit> --out <stick>/models` copies the pinned model blobs.
The same stick can hold Ollama and vLLM models. Use exFAT or ext4, not FAT32:
the largest file is over 20 GB. `MATRIX_MODEL_SOURCE=registry` fetches the
pinned Hugging Face revision over HTTPS; an HTTP(S) mirror serves the usual
`blobs/sha256-<hash>` layout; `off` requires the stick. Downloads resume and
are checked before use.

### Install, switch and roll back

Install R1 (a build of this same code, packed without `MATRIX_VLLM_IMAGE`) first,
then offer the vLLM release with `--min-from <R1 version>` and approve it on the
Updates tab. R1 prefetches Hugging Face pins into
`/var/lib/vivesec-matrix-models.incoming`; Ollama pins still go into
`/var/lib/vivesec-matrix-ollama.incoming`. USB staging uses the same two stores.
Preflight checks CDI, the image, model disk space and the unused 8091/8093 ports.
For the measured ~28 GiB image and ~50 GiB models, budget **109 GiB free** on a
single filesystem for image download/staging or image load plus missing models,
in addition to old models, existing images and any data backup. Cached files
reduce that budget. The updater checks combined filesystem budgets and gives each
image load, installer run and rollback installer run **4 hours**; its request
unit allows 24 hours for the whole operation.

The phase stays named `ollama` for `--only` and `--resume`. For vLLM it checks the
pins, materializes their exact trees, resolves the release's `vivesec-vllm` image,
stops the supervisor before touching containers, parks the old pair if any, and
sets `vivesec-ollama` to `restart=no` and stops it (never removes it). After
freeing old model memory, available unified memory must cover both configured
fractions of total memory plus 2 GiB. It starts embeddings, waits for `/health`,
then starts generation and waits. Readiness aborts immediately on an exit or
restart, with the last 30 log lines. Both `/v1/models` names, a one-token chat,
a strict JSON-schema chat, a tool call (`--tool-call-parser qwen4`) and one finite
**1024-dimensional** embedding must pass. Only then is the supervisor enabled. Already running containers with the
same image, arguments and manifest pins are kept, not restarted.

Any startup/probe/unit failure, `KeyboardInterrupt` or `SystemExit` removes the
replacement containers, restores the previous unit/program and the preserved
containers, restart policies and running states. A former vLLM pair comes back
embedding-first; a former Ollama comes back with its original restart policy.
Old containers are only discarded after all checks passed. An interruption during
final deletion recreates any already deleted container from its saved Docker
configuration and immutable image ID before restoring the previous server.
If Docker/systemd itself prevents recovery, the error includes the failed recovery actions.

Rollback on the Updates tab restores the **previous kit** and runs **that kit's
installer**: an R1/Ollama kit stops and disables the vLLM supervisor first, stops
the pair, starts/checks Ollama, and removes the vLLM containers only after those
checks passed. If Ollama fails, the exact previous pair and supervisor return.
A later phase failure similarly invokes the updater's previous-kit rollback.
Neither direction deletes model files. Use the Updates tab for rollback; simply
changing `MATRIX_VLLM_IMAGE` on an installed box has no effect. For a deliberately
unpacked, approved kit, run the full installer; `--only ollama` alone does not
rewire the gate, graph or apps.

The embedding record (`state/embed-model.json`) keeps `model` for R1 readers and
adds `server`, `name`, the pin's manifest `sha256` as `digest`, and known Ollama
digests. Only a **server-only bge-m3** change is allowed without
`MATRIX_ACCEPT_EMBED_CHANGE`: the Ollama digest must come from the old record or
the kit, never a guessed constant. Another model or an unknown digest on the
same server still stops. RAG uses `RAG_REEMBED=auto`: it rebuilds incompatible
corpora from stored chunk text after either switch; their queries report
re-indexing meanwhile. `/health` reports progress/errors. Installer verification
logs this state as information, not a failed installation check. Do not delete
indexes to switch servers.

### Boot, crashes and logs

`vivesec-matrix-vllm.service` runs the standalone
`/opt/vivesec-matrix/vllm/start.py`: embedding-first readiness, generation
readiness, then continuous container supervision. Both containers use
`--restart no`. On a crash the supervisor stops the pair and exits; systemd
retries after 60 s, at most 3 starts per 30 minutes (no competing Docker restart
loop or timer). After fixing a repeated failure, use
`systemctl reset-failed vivesec-matrix-vllm` then `systemctl start`.

Stopping or restarting the unit leaves the two models running: Ubuntu's unattended
upgrades restart services whose libraries changed (needrestart), and that must not
cost a model reload. To stop vLLM by hand, **stop the unit first**, then
`docker stop vivesec-vllm-llm vivesec-vllm-embed`; the other way round the
supervisor takes it for a crash. The installer does both during switches and
updates. At a shutdown Docker stops the containers itself.
An Ollama kit disables/removes the unit, so a reboot cannot start vLLM again.

```bash
sudo journalctl -u vivesec-matrix-vllm.service -b --no-pager
sudo docker logs --tail 100 vivesec-vllm-embed
sudo docker logs --tail 100 vivesec-vllm-llm
sudo python3 spark_install.py --only verify
```

Verification checks the enabled/active unit, running restart=no containers,
127.0.0.1-only listeners, model/chat/schema/embedding probes both directly and
through the gate, the gate's live upstreams and app wiring, and stopped Ollama.
Adapters use OpenAI through the GPU gate; RAG uses the embed port with
`VIVESEC_BACKEND=ollama`, `VIVESEC_EMBED_API=openai`; graph uses OpenAI through
the adapter's GPU broker. All GPU scheduling boundaries remain in place.

### Reclaim old model space (only after accepting the new server)

Keep the old store and previous images while rollback must work offline. Once
that requirement ends, with vLLM accepted and Ollama stopped, an administrator
may delete `/var/lib/vivesec-matrix-ollama` (and its `.incoming` folder). With
Ollama accepted and the vLLM unit disabled and containers removed, the whole
`/var/lib/vivesec-matrix-models` store can be removed (including its hard-linked
trees/cache; removing only `blobs/` does not free all weights). A later switch or
rollback then needs the previous kit's models again, from its stick or approved
model source. Never remove the shared/partner Ollama's files or use a blanket
Docker prune: previous release images are part of rollback.


## Next to the Dokumentum AI

On a box where the Dokumentum AI still runs (`MATRIX_PARTNER=present`):

| The Dokumentum AI owns | The Matrix uses |
| --- | --- |
| :80, :443, UDP 1900 (its ViVeSecBox adapter), :8443, loopback 8098, 11000, 18083–18086, 18200 | loopback 8080, 8088, 8090, 8097, 8086, 3310, 18476; :7476 for the tunnel front |
| Ollama on 127.0.0.1:11434 with its models | that Ollama, read-only: no pull, no delete, the same `num_ctx` (65536); or its own (`MATRIX_OLLAMA=own`, below) |
| `table inet vivesec_prep_v2` (ViVeSec prep firewall, rewritten every 30 s) | nothing, unless `MATRIX_TUNNEL_FIREWALL=dropin-dev`; its own `table inet vivesec_matrix` only once the Dokumentum AI has left (`MATRIX_FIREWALL`, below) |

The installer refuses a setting that would use one of their ports (until they are
gone: `MATRIX_PARTNER=absent`, below). The
embedding model's digest is recorded at installation; when the Dokumentum AI
changes it, the installer stops until the index is rebuilt
(`MATRIX_ACCEPT_EMBED_CHANGE=yes` once afterwards), so vectors of two models
never mix in one index. A shared Ollama serves one request at a time
(`OLLAMA_NUM_PARALLEL=1` on the Dokumentum AI side): Matrix answers wait while
the other product generates, and the other way round; the GPU gate then lets one
call through at a time (`MATRIX_GPU_GATE_SLOTS` is 1 there).

The adapters run in the host's time zone (`TZ` from `/etc/timezone` or the
`/etc/localtime` link; none found: UTC), because the files they save carry the
local date and time in their names. A box whose zone changes needs
`--only core` (and `--instance <id>` for further instances) again.

### Own Ollama (`MATRIX_OLLAMA=own`)

When the Dokumentum AI's Ollama is not there (a locked or retired partner
stack), the `ollama` phase runs one for the Matrix: `vivesec-ollama`
(`MATRIX_OLLAMA_IMAGE`, in release kits as an image), the whole GPU as the CDI
device `nvidia.com/gpu=all`, listening on the loopback port of
`MATRIX_OLLAMA_URL` (not 11434, e.g. `http://127.0.0.1:11435`),
`MATRIX_GPU_GATE_SLOTS` requests at once (`OLLAMA_NUM_PARALLEL`),
`OLLAMA_CONTEXT_LENGTH=MATRIX_NUM_CTX`. Its models live in
`/var/lib/vivesec-matrix-ollama` (outside the encrypted volume: public weights).
A release kit pins its models (`"models"` in `KIT.json`: the manifest of each by
sha256, which names its blobs by sha256): they come on the release's USB stick
or, when neither the stick nor the box holds them, are downloaded
(`MATRIX_MODEL_SOURCE`, below), and every file is checked against the pin
before Ollama sees it. A build kit pulls the missing ones from the Ollama
registry once (22 GB for `qwen3.6:35b`). Either way the phase stops when the
embedding model's digest differs from the recorded one. A container that reports no CUDA device is removed: CPU inference
is not an option. `MATRIX_OLLAMA=shared` removes the container and keeps the
models. Both Ollamas at once each hold their own copy of the model in the
128 GB unified memory.

```bash
# /etc/vivesec-matrix/matrix.conf: MATRIX_OLLAMA=own, MATRIX_OLLAMA_URL=http://127.0.0.1:11435
sudo python3 spark_install.py --only ollama && sudo python3 spark_install.py --only core
sudo python3 spark_install.py --only verify
```

### GPU gate (`MATRIX_GPU_GATE_*`, P5)

The apps of the box (the Matrix and every instance, e.g. the Office AI) share one
GPU. The `gate` phase installs `vivesec-matrix-gpu-gate.service`
([model_gate](../../model_gate/README.md)): a loopback proxy on
`MATRIX_GPU_GATE_PORT` (8094) in front of `MATRIX_OLLAMA_URL`, and every adapter's
`OLLAMA_URL` points to it, so no adapter reaches the Ollama around it. It lets
`MATRIX_GPU_GATE_SLOTS` model calls through at a time and picks the next by the
class the adapter puts in `X-GPU-Class`:

| Class | Calls |
| --- | --- |
| `chat` | a user's answer (grounded/hybrid chat, title) |
| `task` | jobs of the adapter scheduler (analyses, summaries, agent tasks) and slot holders |
| `background` | relationship analysis through the adapter's GPU broker; a missing or unknown class |

A running call is never interrupted. A lower class waits
`MATRIX_GPU_GATE_GRACE` seconds (2) after a higher class's call ended, so a
chat's next turn goes first; a call waiting longer than
`MATRIX_GPU_GATE_MAX_WAIT` (240) goes next whatever its class, so background
work does not starve. Inside one app the adapter scheduler and its GPU broker
still order the work as before; the gate orders the apps among themselves. The
gate passes the model list (`/api/tags`, `/api/show`, ...) and refuses model
management (`/api/pull`, `/api/delete`, ...). The RAG's embedding calls go to
the Ollama directly (short, and Ollama runs them next to a generation). While the
gate is down, the adapters' model calls fail (502); `core` stops until it
answers. Upgrading an installed box: `--only gate` before `--only core`.

```bash
sudo python3 spark_install.py --only gate && sudo python3 spark_install.py --only core
journalctl -u vivesec-matrix-gpu-gate -f      # one line per call: class, wait, run time
curl -s http://127.0.0.1:8094/health          # slots, running and waiting calls, per-class waits
```

#### Several users at once (P9)

With its own Ollama (`MATRIX_OLLAMA=own`) the box runs `MATRIX_GPU_GATE_SLOTS`
(default 4) model calls at once: the gate lets that many through and the Ollama
gets `OLLAMA_NUM_PARALLEL` of the same number. One slot is always kept for chat;
`task` calls (agent tasks, heavy jobs) together take at most
`MATRIX_GPU_GATE_MAX_TASK` (empty: every other slot), `background` (graph) at
most `MATRIX_GPU_GATE_MAX_BACKGROUND` (1). The grace now only keeps a lower class
off the last free slot, and a forced call (`MAX_WAIT`) still keeps to the limits.
Each adapter runs `MATRIX_HEAVY_WORKERS` (2) heavy jobs and office tasks at once
(`ADAPTER_HEAVY_WORKERS`), a user with nothing running first; its graph broker
gets the slots (`ADAPTER_GPU_SLOTS`, `ADAPTER_GPU_MAX_BACKGROUND`). A shared
Ollama is not reconfigured: there the slots are 1 and nothing changes.

Each Ollama slot holds its own KV cache of `MATRIX_NUM_CTX` tokens, so the
memory grows with the slots: measure it (and the throughput per user) on a dev
box before raising them. `verify` checks that the gate and the Ollama run the
configured slots. Changing them on an installed box:

```bash
sudo python3 spark_install.py --only ollama && sudo python3 spark_install.py --only gate
sudo python3 spark_install.py --only core      # every instance's adapter
sudo python3 spark_install.py --only verify
```

Measured on the dev Spark (2026-12-07, `model_gate/measure.py --users`,
`qwen4:35b-a3b`, own Ollama, `num_ctx` 65536; every user asks at the same moment
with a context of its own of 3.6k tokens, answers of up to 300 tokens, 4 rounds;
the agent load is two loops of 600-token task calls; seconds, median, 1 slot /
4 slots):

| Load | Users | First token | Whole answer | Tokens/s per user | Tokens/s total |
| --- | --- | --- | --- | --- | --- |
| none | 1 | 1.6 / 1.7 | 4.2 / 4.4 | 68 / 65 | |
| none | 2 | 1.7 (p90 4.3) / 1.8 (p90 2.8) | 3.7 / 5.9 | 69 / 35 | 49 / 46 |
| none | 4 | 4.6 (p90 9.4) / 2.9 (p90 6.8) | 6.4 (p90 11.4) / 7.4 (p90 10.4) | 70 / 30 | 49 / 64 |
| 2 agents | 1 | 10.4 / 1.9 | 12.7 / 6.3 | 69 / 37 | |
| 2 agents | 2 | 10.8 (p90 13.8) / 1.7 (p90 2.4) | 13.2 / 6.4 | 69 / 34 | |

The gain is a chat that no longer waits for the call running before it: next to
agent tasks the first token comes in about 2 s instead of 10 s, and the task
calls finished faster too (18 s instead of 32 s median). Calls running together
share the GPU: each user gets about half the tokens per second; the total grows
by about 30% at four users and not at two. Memory: the hybrid model's KV cache
is small, about 10 GB more under load with 4 slots; loading the model takes
longer (about 80 s). Speculative decoding (the model's MTP draft) works in every
slot.

Measured on the dev Spark (2026-11-28, `model_gate/measure.py`, `qwen3.6:35b`,
own Ollama, a real `bv` graph extraction running through the broker the whole
time; the chat turns and the agent load are synthetic calls with the adapter's
call pattern, 10 turns per row; seconds, median / p90):

| Load | Path | Answer, first token | Title, first token | Whole turn |
| --- | --- | --- | --- | --- |
| graph | straight to Ollama | 4.0 / 19.1 | 4.2 / 10.1 | 11.9 / 24.0 |
| graph | gate | 2.2 / 21.5 | 0.04 / 0.05 | 3.4 / 22.7 |
| graph + agent tasks | straight to Ollama | 10.5 / 24.7 | 9.7 / 13.2 | 22.4 / 35.4 |
| graph + agent tasks | gate | 3.0 / 5.0 | 0.04 / 0.04 | 4.1 / 6.2 |

A chat still waits for the call already running (a long graph call: up to
~21 s, the p90 above), but never for the queue behind it, and its second call
follows at once. While agent tasks keep the GPU busy, the graph gets a call
only when one has waited `MATRIX_GPU_GATE_MAX_WAIT`. Embeddings while a
generation runs: straight 0.02 s median (3.0 max), through the gate 3.8 s
median (14.6 max), so the RAG stays direct.

### When the Dokumentum AI leaves (`MATRIX_PARTNER=absent`)

`MATRIX_PARTNER=present` (default) keeps every port of the Dokumentum AI reserved.
Once an administrator stopped and disabled its units, `MATRIX_PARTNER=absent` frees
them: the paired instance (below) may answer the ViVeSecBox on `MATRIX_ADAPTER_PORT=80`
and `MATRIX_TLS_PORT=443` (no other port below 1024, no other instance), the web front
may use 8443, and `MATRIX_DISCOVERY=on` answers SSDP. 22 and 11000 stay the system's.
It needs `MATRIX_OLLAMA=own` and refuses `MATRIX_TUNNEL_PKI=partner-dev`: both would
follow a product that is gone. An unknown value counts as `present`.

The installer never stops another product's units. The preflight and the verify phase
fail while one of these runs or is enabled: `vivetech-vivesec-adapter`,
`vivetech-vivesec-kulcsor`, `vivetech-app`, `vivetech-lifecycle-updater`,
`vivetech-box-broker`, `vivetech-box-agent`, `vivetech-box-gateway` and
`vivetech-spark-autostart.timer` (the timer asks the broker to unlock; an unlocked
broker starts the update watcher, the app and its ViVeSecBox adapter on 80/443/1900).
On the development Spark (2026-11-28) the way out was:

```bash
# the way back: their unit states, before anything changes
systemctl list-unit-files 'vivetech*' --no-legend | sudo tee /var/lib/vivesec-matrix/backup/vivetech-units.txt
sudo systemctl disable --now vivetech-spark-autostart.timer vivetech-lopasvedelem.timer \
    vivetech-platform-assurance.timer vivetech-tls-megujitas.timer
sudo systemctl disable --now vivetech-box-agent.service vivetech-box-gateway.service \
    vivetech-box-broker.service vivetech-spark-discovery.service vivetech-update-screen.service
sudo systemctl disable vivetech-vivesec-adapter.service
```

Stopped and disabled only, never deleted: their files, containers, images, data and
firewall tables stay as they are (no `autostart.disabled` either). The ViVeSec prep
firewall keeps running and already opens 80, 443, UDP 1900 and 8443 on the LAN. Their
adapter's own table (`inet vivetech_vivesec_adapter`) may stay loaded: it lets only the
paired ViVeSecBox (by MAC) reach :80 and UDP 1900, and on loopback only root (and two
other uids) reach :80; our containers run as root.

Then `MATRIX_PARTNER=absent`, `MATRIX_WEB_PORT=8443` in `matrix.conf`, and in the paired
instance's file `MATRIX_ADAPTER_PORT=80`, `MATRIX_TLS_PORT=443`, `MATRIX_DISCOVERY=on`:

```bash
sudo python3 spark_install.py --check
sudo python3 spark_install.py --instance office
sudo python3 spark_install.py --only web
sudo python3 spark_install.py --only verify
```

A pairing made earlier (e.g. with the simulator) stays until its folder goes (paired
instance, below). The way back: enable the units again as recorded, `MATRIX_PARTNER=present`,
the earlier ports, and the same installer steps.

## Tunnel trust

- The front accepts a connection only with a client certificate signed by the
  ViVeSecBox CA (`ssl_verify_client on`) and relays only `/api/v1/matrix/*`.
- The gateway accepts a request only with the front's forward key and
  `X-Matrix-Client-Verify: SUCCESS`; only then does it read `VVS-User`.
- The auth service maps that `VVS-User` to a local user an administrator set up
  (`manage.py tunnel-map`) and mints the same identity token as the web login.
  An unmapped or suspended identity gets nothing; `/api/v1/matrix/init`
  answers 400 for it.
- The adapter stays standalone with `ADAPTER_IDENTITY_MODE=require`: roles,
  groups and rooms come from the box's own user record, never from the tunnel.
- The ViVeSecBox `VVS-Drive` is ignored (it names a ViVeSecBox drive). The
  user's rooms come from the app adapter's room list (a paired app: its local
  rooms and the linked ViVeSecBox user's drives) or else from the token.
  Whether the ViVeSecBox passes a room choice through its tunnel is not
  confirmed yet, so `MATRIX_TUNNEL_ROOM_CHOICE` decides (the gateway answers
  `demo-config` with the rooms, the picker and the way the UI names the room):

  | Mode | Room |
  | --- | --- |
  | `off` (default, also for an unknown value) | the user's first room, no picker |
  | `header` | the UI's `X-Demo-Drive` header |
  | `query` | the `matrix_room` query parameter (for a tunnel that drops unknown headers; removed before the call is relayed) |

  A named room counts only when it is one of the user's rooms; else the first.

App switcher (P4). The tunnel belongs to the Matrix (main): its identity comes
first, and a ViVeSecBox user whose mapped account is not a member of main gets
nothing through it. Further instances (`MATRIX_INSTANCES`) are reachable under
`/api/v1/matrix/apps/<id>/...` with a token of that app; the gateway takes
their adapters from the instance configuration (`MATRIX_TUNNEL_APPS`, written by
the `tunnel` phase). Such a token is issued only when the mapped account is a
member of that app (granted per app, below): the tunnel never creates accounts
or administrators there, and it names the ViVeSecBox user in that token only
when the account's link names the same identity. `/api/v1/matrix/apps` lists the
apps the user may switch to; the UI shows a switcher from two apps on.
`MATRIX_APP_LABELS` (e.g. `office=Office AI`, comma separated) names them in the
switcher of the tunnel and of the web front; empty: the UI's own names (the tile
name is still to be agreed). The UI keeps its room, scope, conversations and
drafts per app. On a ViVeSecBox tile a switch lasts for that page only: it is
handed to the page's reload (session storage, per tile, two minutes), and every
new opening of a tile shows the tile's own app, so the app picked in the
ViVeSec always wins over an earlier switch.

On the Office AI tile (P8, below) the switcher reaches the same gateway through
the paired Office AI adapter: it relays `/api/v1/ui/matrix/<path>` (the only route
that tile's frame passes on) to the gateway as `/api/v1/matrix/<path>`, with the
ViVeSecBox user and session and a forward key of its own (`tunnel-relay.key` in
`secrets/`, `ADAPTER_MATRIX_RELAY_*` / `MATRIX_TUNNEL_RELAY_KEY_FILE`). The installer
turns it on only with `MATRIX_TUNNEL_PKI=paired`, where the front trusts the same
pairing the adapter's mutual TLS does; the gateway maps the user as for the Matrix
tile, so the switch asks for no sign-in and gives no more than the local account.
Office AI on that tile stays the paired adapter's own; it always offers its way
back, and a refused relay falls back to it.

Certificate of the front (`MATRIX_TUNNEL_PKI`):

| Mode | Use |
| --- | --- |
| `off` (default) | no front |
| `files` | `/etc/vivesec-matrix/tunnel-pki/{server.crt,server.key,ca.crt}`, e.g. a certificate the ViVeSecBox CA signed for the Matrix |
| `partner-dev` | **development Spark only**: copies the Dokumentum AI pairing certificate every 15 s and stops the front when it disappears (fail closed). It reads another product's private key, so it never goes to a customer box. |
| `paired` | the pairing certificate of our own paired instance (`MATRIX_INTEGRATION=vivesecbox`, below): the server certificate the ViVeSecBox signed for it and the ViVeSecBox CA, copied every 15 s from its `adapter/pki`. Until that instance is paired the front stays closed (verify warns, does not fail); a removed or broken pairing closes it again. |

The ViVeSec prep firewall opens only 22, 80, 443, 1900, 5353 and 8443.
`MATRIX_TUNNEL_FIREWALL=dropin-dev` re-adds an accept rule for the tunnel port
after each refresh (LAN only), on the development Spark. A customer box needs
the port in the prep firewall itself (`allow_matrix`, to be agreed).

### Host firewall (`MATRIX_FIREWALL`)

A Spark without the Dokumentum AI has no firewall of its own (`ufw` is
inactive). The `firewall` phase (right after the preflight) gives it one, on by
default: the nft table `inet vivesec_matrix`, written to
`/etc/vivesec-matrix/firewall.nft` and loaded at boot by
`vivesec-matrix-firewall.service` before the network comes up. Its input chain
drops everything but loopback, answers, the ICMP and IGMP a network needs, the DHCP
client and:

| Source list | May reach |
| --- | --- |
| `MATRIX_FIREWALL_ADMIN` | SSH (22) |
| `MATRIX_FIREWALL_BOX` | the paired instance's adapter and TLS ports (80/443 once `MATRIX_PARTNER=absent`), UDP 1900 when it announces itself (`MATRIX_DISCOVERY=on`), the tunnel front (`MATRIX_TUNNEL_PORT`, unless `MATRIX_TUNNEL_PKI=off`) |
| `MATRIX_FIREWALL_USERS` | the web front (`MATRIX_WEB_PORT`) |

Each list holds addresses and networks (comma or space separated) or `lan`, the
default: the IPv4 networks the physical interfaces (not Docker, bridges or VPNs)
are on now. IPv6 sources must be named. Everything else stays closed, mDNS (5353)
included; the forward and output chains are left to Docker and the system.

`lan` is the nft set `lan4` in the table, kept up to date by
`/opt/vivesec-matrix/firewall/firewall_lan.py` (stdlib only, copied by the phase):
the unit fills it when it loads the table, and `vivesec-matrix-firewall-lan.timer`
refills it 15 s after boot and every 30 s, like the Dokumentum AI's prep firewall.
A machine moved to another network (a pilot set up in the office, then taken to
the customer) follows its new address within half a minute instead of locking
itself out. Until an interface has an address the set is empty: what only `lan`
may reach stays closed for the first seconds after boot, named addresses work at
once. Name the sources where the users or the ViVeSecBox sit in another network
or VLAN than the Spark.

```bash
MATRIX_FIREWALL_ADMIN=192.168.0.83             # the administrator's workstation
MATRIX_FIREWALL_BOX=192.168.0.142              # the ViVeSecBox
MATRIX_FIREWALL_USERS='192.168.10.0/24'        # the users' subnet
```

- **Fails closed.** An unknown mode, a network with host bits, `0.0.0.0/0` or an
  empty list stops the installation, as does `lan` when no physical interface
  has an IPv4 network while the installer runs. A set nft refuses at boot still
  loads the table, with `lan` empty.
- **No lockout.** The preflight (and the phase) stops when a logged-in SSH
  session comes from outside `MATRIX_FIREWALL_ADMIN`; sessions already open
  survive the switch. The new rules are checked (`nft -c`) before they replace
  the file, and `systemctl reload` swaps the table in one transaction (a restart
  would leave the box open in between). Way out at the console:
  `sudo systemctl stop vivesec-matrix-firewall` (removes the table until the next
  boot or installer run; the timer does not bring it back).
- **Not next to the Dokumentum AI.** With `MATRIX_PARTNER=present` the
  installation stops until `MATRIX_FIREWALL=off`: there the prep firewall is the
  machine's. Every nft base chain must accept a packet, so where both tables
  exist (or `ufw` is active: preflight warning) a port is open only when both
  let it in.
- **Updates.** The updater runs the whole installer, so a changed address list
  in `matrix.conf` takes effect with the next update too, and a firewall that
  cannot go on rolls the update back. `verify` compares the live table with
  `matrix.conf` (a digest in the table's comment) and the `lan` set with the
  networks the machine is on: `--only firewall` after an edit.

`MATRIX_FIREWALL=off` disables the unit and the timer and removes the table, the
file and the tool.

## Bootloader (the UI inside the ViVeSecBox)

The ViVeSec hosts a small static app, `matrix_boot/` (`index.html` +
`matrix-boot.js`); their frame socket script defines `frameSocketFetcher` in it.
The frame socket carries only the page's own requests, so the bootloader fetches
the whole UI from the box in one piece and puts it into the page:

1. `GET /api/v1/matrix/app/manifest` (label, sha256 of the bundle);
2. the bundle from IndexedDB when the digest matches, otherwise
   `GET /api/v1/matrix/app/bundle/<sha256>`, checked against the manifest;
3. the prerendered shell goes into the page (inline scripts run, the module
   entry stays inert, every asset is a `data:` URL), then the client script runs
   as an inline module (a `blob:` URL if the page's CSP refuses inline scripts)
   and hydrates it;
4. `matrixApiPrefix = "/api/v1/matrix/"` makes the UI call
   `/api/v1/matrix/<x>` instead of `/api/v1/ui/<x>`.

The bundle therefore changes with every release of the box, the bootloader only
when its loading contract changes. The document store (uploads) is off inside
the ViVeSecBox embedding, as before: uploads go through the box's own UI.

```powershell
npm run build:matrix   # dist/matrix/app/{manifest,bundle}.json + dist/matrix/boot/ + matrix-ai-boot-<label>.zip
python scripts/spark/pack_kit.py matrix-kit.tgz --ui ui-output.tgz --app dist/matrix/app
```

The zip goes to the ViVeSec; the kit's `app/` is installed by the `tunnel`
phase to `/opt/vivesec-matrix/app` (bundle first, then the manifest), where the
gateway serves it (`MATRIX_TUNNEL_APP_DIR`).

Trying it without the ViVeSecBox (development): `sim/matrix_frame_sim.py` plays
the frame socket and the tunnel front on the box.

```bash
sudo python3 matrix_frame_sim.py --boot <dist/matrix/boot> --vvs-user <mapped VVS-User>
# from the workstation: ssh -L 8199:127.0.0.1:8199 vvsaibadmin@<spark>, open http://localhost:8199/
```

### AI selector (the ViVeSec "AI" tab)

`ai_select/` is the page that replaces the ViVeSec's two tiles on the AI tab
("Document AI", "Matrix AI") with one selector for the Office AI and the Matrix AI,
in dark and light mode. It is static like the bootloaders, but loads nothing and
needs no frame socket: "Kiválaszt" posts `{type: "vivesec-ai-select", app}` to the
parent page, which opens that app's bootloader as before. Language (`hu`, `en`),
theme and the apps shown come from the iframe URL or a `vivesec-ai-config` message,
else from the browser. The contract for the ViVeSec is `ai_select/README.md`, also
in the zip.

```powershell
npm run build:ai-select   # dist/ai-select/page/ + ai-select-<ai_select/VERSION>.zip, from committed files
```

The page is the same for every release channel: it has a version of its own
(`ai_select/VERSION`), not the box's release label; raise it with every change sent
to the ViVeSec.

## Install

On the build machine, from a commit of this branch:

```powershell
npm ci
python scripts/pack_ui_bundle.py ui-output.tgz --build
npm run build:matrix
npm run build:office
python scripts/spark/pack_kit.py matrix-kit.tgz --ui ui-output.tgz --app dist/matrix/app --office-app dist/office/app
scp matrix-kit.tgz vvsaibadmin@<spark>:/tmp/
```

On the Spark:

```bash
sudo mkdir -p /opt/vivesec-matrix-kit && sudo tar -xzf /tmp/matrix-kit.tgz -C /opt/vivesec-matrix-kit
sudo install -D -m 600 /opt/vivesec-matrix-kit/src/scripts/spark/matrix.conf.example /etc/vivesec-matrix/matrix.conf
sudo nano /etc/vivesec-matrix/matrix.conf
cd /opt/vivesec-matrix-kit/src/scripts/spark
sudo python3 spark_install.py --check
sudo python3 spark_install.py            # --resume after a failure, --only PHASE for one phase
sudo python3 spark_install.py status
```

Phases: `preflight firewall vault ollama gate dirs images clamav render video auth graph core tunnel web updater power verify` (`--list`). The
image phase builds on the Spark and needs Docker Hub and the package mirrors;
offline images come with the signed kit (M2). A failed container start brings
the previous container back.

### Deck renderer (`MATRIX_DECK_RENDER`)

The `render` phase runs the deck renderer ([deck_render](../../deck_render/README.md)):
LibreOffice draws each slide of the decks the adapters write, for the previews
before the download and the model's visual check. It is on by default
(`MATRIX_DECK_RENDER=on`, an unknown value is off) and every adapter gets
`ADAPTER_DECK_RENDER_URL=http://127.0.0.1:MATRIX_DECK_RENDER_PORT` (8086). The
container `vivesec-deck-render` runs in a network namespace of its own (not the
host's: the loopback services, the Ollama and the GPU gate among them, are out of
its reach), with its port published on `127.0.0.1` only, a read-only root, `/tmp`
as a tmpfs, no capabilities, 2 GB of memory and 256 processes at most. A release
kit brings the image (built and tested by `pack_release.py`); a source kit builds
it on the Spark (Debian packages) and runs its tests and a real render inside the
image first. `off` removes the container; the decks are then written as before,
without pictures.

### Video analysis (`MATRIX_VIDEO`)

`MATRIX_VIDEO=off` is the default. Set it to one configured instance ID, such as
`main` or `office`, to give that instance the video service; an unknown ID stops
the installation. `MATRIX_VIDEO_PORT` defaults to 8087 and must be a unique
loopback port. `MATRIX_VIDEO_THREADS` defaults to 10 and accepts 1–256; it limits
both the analysis threads and the container's CPUs. The instance may set
`ADAPTER_VIDEO_TRANSCRIPT`, `ADAPTER_VIDEO_LANGUAGE`, `ADAPTER_VIDEO_MAX_BYTES`
and `ADAPTER_VIDEO_MAX_SECONDS` as behaviour settings. The installer owns the
other video adapter settings and passes the same byte and duration limits to the
service. Transcript is off by default. `AIBOX_CLAMAV_MAX_MB` must cover the video
byte limit, or preflight stops.

The service runs as UID 65534 with a read-only root, a private `/tmp`, no
capabilities, no-new-privileges, a 10 GiB memory limit and a 512-process limit.
Docker's `network none` provides no host, LAN or internet route. A separate
root-owned host proxy listens only on `127.0.0.1:MATRIX_VIDEO_PORT`; for each
connection it enters the container's network namespace, drops its
rights and connects to the container's loopback. There is no Docker-published port or added firewall rule. The proxy
unit starts with Docker and, with the vault enabled, after the vault. `verify`
checks the live namespace, container restrictions, loopback listener and
outbound connection probes.

The index is at `/var/lib/vivesec-matrix/video` for `main`, or
`/var/lib/vivesec-matrix/instances/<id>/video` for another instance, inside
the vault when enabled. The directory is private to the container user and
root. The key is generated once in the instance's `secrets/`, root-only; it is
shared with the adapter as a read-only file and with Docker through a root-only
environment file. Turning video off removes the service and wiring but keeps
the data and key; the installer logs the retained path and its removal command.
The updater's data copy excludes the rebuildable video index. On rollback to an
older kit without video, the proxy detects the older installed kit and schedules
cleanup of the video service while retaining its data and key.

A source kit contains the video sources; building the image requires internet
and at least 16 GiB free in Docker's storage. A release kit contains no video
image unless explicitly packed with `--video-image`; enabling video with a
release kit without that image fails preflight. The updater's video image disk
check currently supports a local classic Docker `overlay2` store and fails
closed for other stores. Only `/api/v1/ui/store/upload` gets the video byte
limit plus 1 MiB; other routes retain 64 MiB. Uploads are streamed, and video
playback has a longer proxy timeout.

### ViveFlow (`MATRIX_SUPERAGENT`)

`MATRIX_SUPERAGENT=on` runs ViveFlow, AI1Q's SuperAgent, unchanged, in the container
`vivesec-superagent`. `off` (the default) removes it and keeps its data in
`/var/lib/vivesec-matrix/superagent`. It needs a vLLM release (its tool calls are only
tested there), the image `vivesec-superagent`, and in `/etc/vivesec-matrix/superagent/`:

| File | What |
| --- | --- |
| `license.json` | AI1Q's licence; it names the brand, so without the brand folder it is invalid |
| `brand/` | the `vivesec` brand: `brand.json` and its pictures |
| `brave-search.key` | only for the web search: the customer's own Brave Search key |

The container has `network none`, a read-only root, no capabilities, 8 GB of memory and
512 processes at most. `vivesec-matrix-superagent.service` (`viveflow_relay.py`) starts it
and is its only way in and out: `127.0.0.1:MATRIX_SUPERAGENT_PORT` (8089) reaches the
program, and the program reaches the chat, embedding and model-list routes of the GPU
gate, always as class `task`. It does not reach the adapters, the RAG or the network.
After a rollback to a release without ViveFlow the relay stops the container.

The installer writes its own part of the program's `config.json` at every run (model,
context size, web search) and leaves the rest; the first run starts from AI1Q's delivered
settings (`viveflow-defaults.json`, without its secrets and addresses). The delivered password, integration key
and Brave key are never used: the box makes its own (`secrets/superagent-*.key`), and the
emergency administrator is `viveflow-breakglass`, so an `admin` of the box does not
collide with it.

#### TLS port (`MATRIX_SUPERAGENT_TLS_PORT`)

ViveFlow's pages use absolute `/api` addresses, so it cannot share the web front's port. The
web front's nginx serves it on a port of its own, 8444 by default, with the same certificate
and names, WebSockets included, and the host firewall opens that port to
`MATRIX_FIREWALL_USERS`. Without a web front (`MATRIX_WEB_PORT` empty), or with this
setting empty, ViveFlow stays on loopback. What the port does not serve (404):

- `/api/integration/*`: only the box calls it, on loopback, with its key;
- the password sign-in: `/login` leads to the box's own sign-in. The emergency
  administrator signs in through an SSH tunnel to `127.0.0.1:MATRIX_SUPERAGENT_PORT`;
- the access for other programs (`/v1`, `/mcp`, `/a2a`, `/api/actions`, webhooks, the
  desktop and Word clients): their keys would keep working after a user signed out.

The browser sends the cookies of every port of a host, so only ViveFlow's own cookie is
passed on to it. ViveFlow accepts a WebSocket from any page; the front refuses a WebSocket or
a change (anything but GET and HEAD) whose `Origin` is another site.

After changing the setting on an installed box: `--only firewall`, then `--only web`.

#### Who may open it, and how

An administrator gives an account the role `viveflow`, or `viveflow-admin` for ViveFlow's own
administration, in any app (the user page, `manage.py`, or an AD group map). Nobody has either
by default. ViveFlow then shows in the app switcher:

- on the web page of the box it opens in a tab of its own, on its TLS port, signed in;
- on a ViVeSecBox tile (Office AI or Matrix AI) it opens inside the tile, for the account the
  ViVeSecBox user is mapped to. Nothing has to change on the ViVeSecBox, and the user's browser
  need not reach the box: the page's requests go through the tile's channel to the tunnel
  gateway (`matrix_tunnel/viveflow.py`, `src/lib/viveflow-frame.ts`). The Office AI tile needs
  `MATRIX_TUNNEL_PKI=paired` for it, as for the Matrix AI. ViveFlow's document editors and its
  "apps" do not work inside a tile (they load modules and pages of their own); they say so.
  ViveFlow's page runs there in a sandbox without an origin, so it reaches neither the app
  around it nor the ViVeSecBox.

The sign-in service keeps ViveFlow's accounts in step (`auth_service/viveflow.py`): an account
that lost the role, was suspended or deleted is disabled there within 30 seconds, and its
sessions end. Signing out of the last session on the box, a new password from an administrator
and a 2FA reset end them too. A ViveFlow session otherwise lasts 12 hours, also when the box's
own session ran out from inactivity.

ViveFlow keeps a deleted account's files and would show them to the next account of the same
name, so a name is never used twice there: a second `anna` is `anna-2` in ViveFlow.

Turning ViveFlow on or off on an installed box concerns `auth`, `superagent`, `tunnel`,
`firewall` and `web`; run them in this order with `--only`, or the whole installer.

#### Web search (`MATRIX_SUPERAGENT_WEB_SEARCH`)

Off by default: ViveFlow then has no internet at all. To turn it on for a customer, with
the customer's own key (never the one in AI1Q's package):

```bash
sudo install -m 600 /dev/null /etc/vivesec-matrix/superagent/brave-search.key
sudoedit /etc/vivesec-matrix/superagent/brave-search.key     # one line: the key
# matrix.conf: MATRIX_SUPERAGENT_WEB_SEARCH=on
sudo python3 spark_install.py --only superagent
```

A missing or malformed key stops the installation; an unknown value of the setting is off.
On opens one address, `api.search.brave.com:443`: the relay checks the name the TLS
connection asks for and refuses an address of the box or its network. The program's own
settings pages cannot open more, because the network decides. So ViveFlow sees Brave's
result list with its excerpts but **cannot open the pages found**. The search terms, which
the model writes from the user's request and may take from an attached document, leave the
box: tell the customer before turning it on. `verify` makes one real search; when Brave
does not answer or refuses the key it warns and the installation stands. Turning it off
takes the key out of the program's settings; delete the key file as well.

ViveFlow's own settings page shows the key in clear to a ViveFlow administrator: give that
role only to people who may know the customer's key.

### Time zone (`MATRIX_TIMEZONE`)

Everything that follows the clock runs in the box's own zone: the schedules and their
working-day rule, case-number resets, the dates in saved file names and the stamps of
dossiers and generated documents ("2026-12-13 04:33 (Europe/Budapest)"); the screens
write the zone next to each time and add the viewer's time when the browser's zone differs.
There is **no default zone**: boxes are sold in many countries, and they are installed in
one place and shipped elsewhere, so **the customer sets the zone on the administration
page**; what the installation sets is only where the box starts.

- On the administration page (any instance's, AI26): *Overview → Time* shows the box's zone
  and lets an administrator confirm it or choose another (the list of `timedatectl
  list-timezones`). Until an administrator has confirmed the zone, the pages warn (the
  dot of the account menu, the *Time* card) and, after an administrator signs in, offer
  the browser's zone; nothing is set without the administrator's click. Unset, the box
  keeps running in its zone (the schedules do not stop). One zone per machine: every
  instance shows and sets the same.
  The adapter only writes `timezone-request.json` into its updates folder;
  `vivesec-matrix-timezone.path` starts the root service (`matrix_updater/box_timezone.py
  request`, set up by the `updater` phase whatever `MATRIX_UPDATE`), which treats the
  request as hostile (taken without following links, at most 4 KiB; the zone must be in
  `timedatectl list-timezones` and a `TZif` file inside `/usr/share/zoneinfo`; the
  administrator's name is checked), writes `MATRIX_TIMEZONE=<zone>` into `matrix.conf`
  (the one source: a later installation or update keeps it) and runs the installed kit's
  `--only core`, which sets the host and recreates every instance's containers with the
  new `TZ` (about a minute; running tasks may be interrupted). When that fails, the
  previous `matrix.conf` comes back and `core` runs again. Asking for the zone the box
  already runs in only records the confirmation. It does not run while an update is
  being installed (`busy`). The state is `timezone-state.json` in every updates folder
  and `/var/lib/vivesec-matrix/updater/timezone-state.json` (with who confirmed it);
  `python3 box_timezone.py status` prints it, the log of the core run is
  `/var/lib/vivesec-matrix/updater/timezone-apply.log`. A confirmation holds while
  `matrix.conf` names that zone: an installation that brings another one undoes it.
- `MATRIX_TIMEZONE=Europe/Berlin` (an IANA name, checked against `/usr/share/zoneinfo`;
  an unknown name stops the installation, it never falls back to UTC) overrides it at
  installation: the `core` phase sets the host (`timedatectl set-timezone`) and every
  adapter's `TZ` to it.
- Empty (the default): nothing is set, the host's zone is used as before. A factory-fresh
  DGX OS runs in `Etc/UTC`.
- The `verify` phase warns (it does not fail) when the box runs in UTC without
  `MATRIX_TIMEZONE`, when the host's zone is not `MATRIX_TIMEZONE`, or when an adapter's
  `TZ` differs from the host's; `status` prints the zone.
- By hand on an installed box: `MATRIX_TIMEZONE=<zone>` in `matrix.conf`, then
  `sudo python3 /opt/vivesec-matrix-kit/src/scripts/spark/spark_install.py --only core`
  (and `--instance office` for each further instance). The first installation from a
  stick asks for it (see "What `install` does"). The country's working-day calendar is a
  later item.

### Relationship analysis and product behaviour

`MATRIX_GRAPH=on` adds the `graph` phase: Neo4j (`vivesec-neo4j`, bolt on
loopback) and the graph service (`vivesec-graph`, built from the kit, its tests
run inside the image first), and wires the adapter to it with the GPU broker.
Secrets are generated once under `/var/lib/vivesec-matrix/graph-secrets`; the
person-key salt stays with the Neo4j data. An existing `vivesec-neo4j` is kept
(it holds the graph), but only if it publishes bolt on `127.0.0.1:MATRIX_NEO4J_PORT`
and mounts `/var/lib/vivesec-matrix/neo4j/data`; otherwise the phase stops with
a message instead of replacing it. `MATRIX_GRAPH_PROFILE` picks the
domain profile (e.g. `bv`; `sme` for a small or medium-sized business: companies,
tax and company registration numbers, Hungarian bank accounts and IBANs, licence
plates and reference numbers such as `KÁR-2026-4117`), `MATRIX_GRAPH_ADMINS` the users who manage it. A user
with the admin role (for example the ViVeSecBox owner) manages it as well, whatever
its name, so the generated `vvs-<hash>` names need not be listed.

`ADAPTER_*` lines of `matrix.conf` (not of the environment) go to the adapter
as they are: the deployment's behaviour, such as `ADAPTER_APP_MODE=analyst`,
`ADAPTER_PURPOSE`, the languages. What the installer wires (listening address,
TLS, identity, integration, data paths, ClamAV, broker, models) is refused.
The kit carries no data; documents and records are loaded after the install.

### Further instances (`MATRIX_INSTANCES`)

The Matrix AI is the first instance: its containers, ports and
`/var/lib/vivesec-matrix` stay as they are. `MATRIX_INSTANCES=office` adds
another app next to it (e.g. the Office AI), configured in
`/etc/vivesec-matrix/instances/office.conf` (`instance.conf.example`):

- its own `vivesec-rag-office`, `vivesec-adapter-office` and `vivesec-ui-office` on
  loopback ports of its own (all three required, unique on the machine), its data in
  `/var/lib/vivesec-matrix/instances/office/` (inside the encrypted volume with
  `MATRIX_VAULT=on`), its own RAG key and index;
- `MATRIX_INTEGRATION=standalone` (default) or `vivesecbox` (at most one instance per
  machine, see *The paired instance* below), `MATRIX_GRAPH=off`
  (the relationship analysis is the first instance's), and its own `ADAPTER_*`
  behaviour lines: the ones in `matrix.conf` are the Matrix's and are not inherited;
- in workspace mode (the Office AI) the office agent is on (`ADAPTER_OFFICE_AGENT=on`,
  E30) without a line for it; `ADAPTER_OFFICE_AGENT=off` in the instance's file turns it
  off. The first instance (the Matrix) never gets it from the installer;
- shared with the Matrix: the Ollama and its models (same model, same context size),
  the sign-in service and its accounts, ClamAV, the tunnel and the updater.
- shared with the Matrix too: the **company profile** (R-K7). The core phase makes
  `/var/lib/vivesec-matrix/company` (root, 0700) and mounts it into every adapter at
  `/company` (`ADAPTER_COMPANY_DIR`); the administrator of either app edits it on their
  own administration page, a change on an outdated page answers `409` (the page reloads),
  and the history names the app. Before the adapters start, each instance's own profile
  (`<instance>/adapter/templates/company/`) is taken in by the kit's
  `adapter/company_migrate.py`, the Matrix's first: into an empty folder as it is, the
  others added (a fact in effect that differs from the Matrix's comes as a draft to
  decide on; facts already there are skipped). Every instance is taken, also on an
  `--instance` run; a profile already taken with the same content is skipped, so a rerun
  or `--resume` changes nothing. The own folders stay as they were (the previous release
  still finds them after a rollback); an unreadable one is left out with a
  `COMPANY_PROFILE_WARN` line. The other templates (Word frame, spreadsheet layout) stay
  per instance. The updater's data copy includes the folder. A document reading for the
  profile runs on the calling app's own documents.
- its own app at the sign-in service (`AUTH_APPS`, the instance name): members, roles
  and rooms are per app, and a token of one app is refused by another app's adapter.
  An account of the Matrix reaches the instance only once it is granted:

```bash
docker exec -it vivesec-auth python /app/auth_service/manage.py grant anna --app office --drive /storage/local/team/
docker exec -it vivesec-auth python /app/auth_service/manage.py list-users --app office
docker exec -it vivesec-auth python /app/auth_service/manage.py revoke anna --app office
```

A bad name, a missing file, a port collision or a key the instance may not set
stops the installation. A full run installs every instance; `--instance office`
runs only the preflight and the `dirs`, `core` and `verify` phases of that one,
without touching the machine's services or the Matrix containers. A new instance
needs the machine's `auth` phase first (the core phase refuses an instance the sign-in
service does not serve yet), and the `web` and `tunnel` phases afterwards to be
reachable on the web front and through the tunnel's app switcher:

```bash
sudo install -D -m 600 /opt/vivesec-matrix-kit/src/scripts/spark/instance.conf.example /etc/vivesec-matrix/instances/office.conf
sudo nano /etc/vivesec-matrix/matrix.conf      # MATRIX_INSTANCES=office
sudo python3 spark_install.py --check
sudo python3 spark_install.py --only auth
sudo python3 spark_install.py --instance office
sudo python3 spark_install.py --only web
sudo python3 spark_install.py --only tunnel
```

Its web UI is reached on the web front (below), through the tunnel's app switcher
(*Tunnel trust*) or over SSH:
`ssh -L 8180:127.0.0.1:8180 vvsaibadmin@<spark>`. The sign-in is one per account: signing
in to one app signs in to the other (if it is a member there), signing out of one signs
out of both; the UI's switcher shows the apps the account is a member of. Updates cover
every instance together (*Updates*: one release, approved on the administration page of
any instance, all go back when one fails).

#### The paired instance (`MATRIX_INTEGRATION=vivesecbox`)

One instance, typically the Office AI, pairs with the ViVeSecBox the way the Jetson
box did: the ViVeSecBox owns its users, drives and files.

- Its adapter listens on all interfaces: `MATRIX_ADAPTER_PORT` in plain HTTP serves a
  network peer only the pairing routes (`/api/v1/init/*`, status, version;
  `ADAPTER_HTTP_SCOPE=pairing`), everything else answers 403. `MATRIX_TLS_PORT`
  (required, unique) is the mutual-TLS listener: index sync, `/api/v1/ws/fs` (the
  file channel: reading a cited file, saving a generated one) and the UI calls, only
  with a client certificate signed by the CA the ViVeSecBox committed.
- Pairing: `GET /api/v1/init/prepare` returns the CSR, `POST /api/v1/init/commit`
  takes the signed certificate and the ViVeSecBox CA; the PKI lives in
  `instances/<name>/adapter/pki/`. A second prepare answers 400 (already paired);
  re-pairing means removing that folder with the adapter stopped.
- Two channels (P3). Over mutual TLS the ViVeSecBox vouches for its users in `VVS-*`
  headers (`ADAPTER_IDENTITY_MODE=off` there). Everywhere else, loopback included, a
  header names nobody: the instance's own web UI (`AUTH_GATE=on`) signs **local
  accounts** in with a token of its app (the adapter forces
  `ADAPTER_WEB_IDENTITY_MODE=require`), and the ViVeSecBox surfaces (index sync,
  `ws/fs`) answer 403 off the mutual-TLS listener.
- A local account reaches its own rooms under `/storage/local/` (granted per app, see
  above) and, once linked to a ViVeSecBox user, that user's drives. Linking: the user
  asks for a short code in the web UI, then enters it in the embedded UI inside the
  ViVeSecBox (mutual TLS), which shows the account and confirms. An administrator may
  remove a link, never make one. The drives of a linked user come from
  `/var/lib/vivesec-matrix/instances/<name>/entitlements/entitlements.json`, read on
  every request (`ADAPTER_ENTITLEMENTS`, root 0600, seeded with `{}`: nothing):

```json
{"<VVS-User>": ["/storage/drives/<drive>/"]}
```

- `MATRIX_DISCOVERY=off` (default) or `on`: SSDP on UDP 1900. Not while the
  Dokumentum AI adapter runs (it answers there; the preflight refuses `on` then).
- `MATRIX_TUNNEL_PKI=paired` makes the Matrix tunnel front use this pairing (above).
- Firewall: the ports are not opened here. On a Spark that still runs the ViVeSec
  prep firewall a ViVeSecBox on the LAN reaches only 80, 443 and UDP 1900 there:
  `MATRIX_PARTNER=absent` (above) lets this instance take them once the Dokumentum AI
  is stopped.
- Verify: a call with `VVS-*` headers but no token to the plain port must get 401, the
  index sync there 403; once paired, the TLS port must refuse a client without a
  certificate. `--status` shows `paired` / `not paired`.

##### Office AI on the ViVeSecBox tile (`MATRIX_UI_VERSION`, P8)

The ViVeSecBox loads on its tile the UI version the paired adapter names
(`GET /api/v1/ui-version`, `aiui.vivesec.com/<version>/`). The ViVeSec's own UI is
`latest`; the Office AI bootloader (`office_boot/`, the `matrix_boot/` variant) is
uploaded there under a version of its own, `office`. It loads the Office AI UI
through the paired `/api/v1/ui/` route, which the ViVeSecBox relays to this adapter
over mutual TLS:

1. `GET /api/v1/ui/app/manifest` (label, sha256 of the bundle);
2. the bundle from IndexedDB (`vivesec-office`) when the digest matches, otherwise
   `GET /api/v1/ui/app/bundle/<sha256>`, checked against the manifest;
3. the shell and the client script go into the page as with the Matrix bootloader,
   but **no** `matrixApiPrefix`: the UI keeps calling `/api/v1/ui/<x>`. The
   ViVeSecBox relays nothing else of the page, so the readiness probe is
   `/api/v1/ui/status` there (not `/api/v1/status`, which is the box's own poll).
   The app switcher reaches the Matrix AI under `/api/v1/ui/matrix/` (the relay
   in "App switcher (P4)" above); the switch is handed to the reload under
   `office_tile_app` in session storage and lasts for that page only.

The adapter serves those two files from `ADAPTER_UI_APP_DIR` only in paired mode and
only over mutual TLS (404 elsewhere, 503 when the folder is broken); the bundle is the
same for every user, so no user identity is asked for. The kit carries the bundle in
`office-app/` (`pack_kit.py --office-app dist/office/app`); the `core` phase installs it
to `/opt/vivesec-matrix/office-app` (bundle first, then the manifest) and mounts it
read-only at `/ui-app` of the paired adapter. A kit without one removes the old bundle.

```powershell
npm run build:office   # dist/office/app/{manifest,bundle}.json + dist/office/boot/ + office-ai-boot-<label>.zip
```

The zip goes to the ViVeSec, to be served under `office` (`latest` stays as it is).
Only then, in `instances/<name>.conf`:

```bash
MATRIX_UI_VERSION=office      # default latest; the installer sets ADAPTER_UI_VERSION
sudo python3 spark_install.py --instance office
```

A name other than `latest` with a kit without `office-app/` stops the installation (the
tile would stay empty); so would a version the ViVeSec does not serve, which the
installer cannot see: switch only after the upload. Verify checks that the adapter
names the configured version, that the bundle is not served off the mutual-TLS
listener, and that the installed bundle matches its manifest; `status` shows
`ui-version=` and `office-app=yes|no`.

To try the bootloader before the upload, run a paired adapter (`sim/box_pairing.py`
pairs it and keeps the box PKI) with `ADAPTER_UI_APP_DIR=dist/office/app`, then the
frame stand-in in its paired mode, and open http://localhost:8199/:

```powershell
python sim/matrix_frame_sim.py --boot dist/office/boot --vvs-user demo `
    --vvs-drive /storage/drives/demo/ --adapter https://127.0.0.1:<tls port> --pki <box pki>
```

`sim/box_pairing.py` plays the ViVeSecBox end to end (pair, mutual TLS, sync, ws-fs
read and save, the front with the same certificate); see `sim/README.md`. Run it on
the Spark against the LAN address:

```bash
python3 sim/box_pairing.py e2e --pki ~/boxsim-pki --aibox http://<lan-ip>:8188 \
    --tls https://<lan-ip>:8189 --matrix https://<lan-ip>:7476
```

### Web front (`MATRIX_WEB_PORT`)

The `web` phase puts the web UI of every instance on one HTTPS port of the network
(nginx, `vivesec-matrix-web.service`); empty (default): no web front, the UIs stay on
loopback. The app is chosen by a cookie: `https://<box>:<port>/_app/office` opens the
Office AI, `/_app/main` the Matrix; without the cookie it is the Matrix.

- `MATRIX_WEB_PORT`: 8443 in production once the Dokumentum AI has left
  (`MATRIX_PARTNER=absent`; refused while its port is reserved), e.g. 9443 meanwhile.
- `MATRIX_WEB_PKI=own` (default): a certificate from the box's own CA
  (`scripts/jetson/standalone/tls-pki.sh`, in `/var/lib/vivesec-matrix/web-tls`; name
  constraints limit it to the box's names and its /24). Users install the CA once from
  `https://<box>:<port>/matrix-ca.cer`; compare its SHA-256 with the one the web phase
  logs (`WEB_CA`). A changed name or address, or a certificate near its end, gets a new
  server certificate from the same CA on the next run. `files`: the customer's own
  `server.crt` and `server.key` in `/etc/vivesec-matrix/web-pki/`. Anything else leaves
  the front off with a warning.
- `MATRIX_WEB_DNS` (default: the short host name) and `MATRIX_WEB_IPS`: the names the
  front answers to and the certificate carries; any other `Host` is dropped.
- The front never passes `VVS-*` headers on and sets the forwarding headers itself.
  No HSTS: the host name is shared with the Dokumentum AI.
- `MATRIX_TUNNEL_FIREWALL=dropin-dev` opens this port on the LAN too (dev Spark only).
- With ViveFlow on, the same nginx serves its TLS port ("ViveFlow").
- Verify: the unit runs, presents its certificate, `/_app/<id>` sets the cookie for
  every instance, `/login` answers and an unknown host name is dropped.

## Disk encryption (LUKS2)

`MATRIX_VAULT=on` adds the `vault` phase: `/var/lib/vivesec-matrix` moves into a
LUKS2 volume (the file `/var/lib/vivesec-matrix-vault.img`, `MATRIX_VAULT_SIZE`,
mounted at `/var/lib/vivesec-matrix-vault`; the old path becomes a link). It uses
`scripts/jetson/standalone/vault.py` (`aibox-vault.service` opens it at boot).
The tunnel, front, pki-sync and updater **services** get a drop-in requiring the volume, so
nothing starts on a closed one. Their timers and path unit get none: ordering a timer or
path unit after `aibox-vault.service` is a systemd ordering cycle (timers and paths come
before `basic.target`), which systemd breaks by dropping `paths.target` at boot or docker's
stop at shutdown, so the Dokumentum AI's containers die uncleanly and it stays locked.
The phase removes such drop-ins an earlier kit wrote, and stops the units only while it
moves the data (never on an update). The default is `off`; a value that is neither
`on` nor `off` stops the installation.

- No TPM2 on the Spark: `MATRIX_VAULT_UNLOCK=keyfile` (default) keeps the key in
  `/etc/aibox/vault.key` on the system disk, so it protects a removed data disk only;
  `usb` keeps it on a stick (`LABEL=AIBOX-KEY`), which protects a removed machine too.
- A new volume has a recovery key. On a terminal it is shown and must be retyped; without one
  (the updater) `MATRIX_VAULT_RECOVERY_OUT` must name a file outside the volume. Move it off the box.
- On an existing box the data is copied in and the plaintext stays as
  `/var/lib/vivesec-matrix.pre-vault-<time>` until
  `sudo python3 <kit>/src/scripts/jetson/standalone/vault.py wipe-plaintext --confirm`.
  A fresh install deletes it, as it holds only the installer's state.
- `spark_install.py --only verify` checks the link, the mount and the unit.

## Users

A ViVeSecBox user's first visit through the tunnel creates its own user
(`vvs-<hash>`, role analyst, in the rooms of `MATRIX_TUNNEL_DEFAULT_DRIVES`,
default `/storage/drives/common/`; empty = no rooms, it then sees nothing until an
administrator gives it rooms; `MATRIX_TUNNEL_AUTOCREATE=off` turns this off). The Matrix
adapter creates these rooms on its first start (`ADAPTER_DEFAULT_ROOMS`), once: a room an
administrator deletes is not created again. Earlier kits defaulted to
`/storage/drives/kozos/` and the room had to be created by hand; a box that keeps that room
sets `MATRIX_TUNNEL_DEFAULT_DRIVES=/storage/drives/kozos/` in `matrix.conf`. The owner of the
ViVeSecBox (its requests carry `VVS-Permissions: write,owner`) becomes the
administrator on its own visit, and gets the role back on every visit
(`MATRIX_TUNNEL_OWNER_ADMIN=on`, the default). A former owner stays an
administrator until another administrator removes the role. With the switch off,
or for a further administrator, one ViVeSecBox user is promoted from the
command line:

```bash
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map promote <VVS-User>
```

A local administrator for the web page, and mapping an identity by hand:

```bash
docker exec -it vivesec-auth python /app/auth_service/manage.py create-user admin --role admin --temporary
docker exec -it vivesec-auth python /app/auth_service/manage.py create-user anna --drive /storage/drives/common/
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map set <VVS-User> anna
docker exec -it vivesec-auth python /app/auth_service/manage.py tunnel-map show
```

The ViVeSecBox user an administrator promoted (or mapped to a local user with
the admin role) finds **Administration** in the account menu of the Matrix app.
The page opens over the app, and its calls go through the tunnel like every
other call: `/api/v1/matrix/admin/*` to the adapter, and
`/api/v1/matrix/auth/admin/<action>` to the auth service as that user (users,
AD groups, clock, sign-in events). The client certificate card of the box's own
HTTPS front is not shown there. Password change and sign-out stay with the
ViVeSecBox.

The web UI listens on loopback only; the web front (`MATRIX_WEB_PORT`, above) puts it on
the network over HTTPS. Without it the local administrator reaches it over SSH:
`ssh -L 8080:127.0.0.1:8080 vvsaibadmin@<spark>`, then `http://localhost:8080`.
A ViVeSecBox user the tunnel refused shows up in the gateway's journal
(`journalctl -u vivesec-matrix-tunnel | grep 'identity not accepted'`), with the
`VVS-User` to map.

## Installing boxes: from a laptop, or from a USB stick

A fresh Spark (or one whose version is to be replaced) gets the Matrix from an
installer kit; an installed one gets later versions from the Updates tab (below).
Both are the same signed release: the installer kit carries its release kit, and
the box checks it against the channel's signatures either way.

| | online kit | offline kit |
|---|---|---|
| holds | the release kit (a few MB) | the release kit, its signed metadata and images, `.deb`s |
| the box needs | internet (the images from the channel) | nothing (the models on the kit, or a LAN mirror) |
| made with | `pack_usb.py --kit ...` | `pack_usb.py --offline --repo ...` |

Either kit is installed three ways, all ending with the same log and report:

1. **From a laptop, many boxes at once** (`deploy.py`, below): no login, no screen.
2. **Stick + screen**: plugged into the Spark's desktop, GNOME offers to start
   `autorun.sh`; a terminal asks for the user's password and installs.
3. **Stick + terminal**: `sudo bash /media/<user>/<stick>/aibox-usb.sh install`.

### Making the kit (`pack_usb.py`)

The stick is exFAT or ext4 (FAT32 holds no file over 4 GB, and the generation model is one
file of over 30 GB): 64 GB or more, as the models end up on it (below).
`pack_usb.py` checks what goes on it: a release kit, a `matrix.conf` (`aibox.conf` on the stick) that passes the
installer's checks (from `usb/matrix.conf.bv-pilot` or `matrix.conf.example`; online:
`MATRIX_UPDATE=on` and the channel URL), every model file against the kit's pins.
An `--out` ending in `.zip` writes one zip (unpacked to `aibox-usb-<version>/`, with a
Hungarian and English `README.txt`); anything else is a folder, e.g. the stick itself.

```bash
# online, the downloadable kit: the box downloads images and models
python3 pack_usb.py --kit /var/tmp/matrix-26.11.1.1/matrix-kit.tgz --conf my-box.conf \
  --out aibox-usb-26.11.1.1.zip
# online, models on the stick (build Spark, after pack_release.py)
sudo python3 pack_usb.py --kit /var/tmp/matrix-26.11.1.1/matrix-kit.tgz --conf my-box.conf \
  --models /var/lib/vivesec-matrix-ollama --out /media/<user>/<stick>
# offline: the release from a copy of the update repository (newest of the conf's channel,
# or --release), the models and the packages a bare DGX OS may lack
python3 pack_usb.py --offline --repo <repo> --conf my-box.conf \
  --models <ollama models folder> --debs <arm64 debs> --out aibox-usb-26.11.1.1-offline.zip
```

`--debs`: `nginx-core`, `nftables` and their dependencies for arm64 (on a Spark:
`apt-get download nginx-core nginx-common libnginx-mod-* nftables libnftables1 ...`);
only needed when a box lacks them. An offline kit's models must be on it, unless
`MATRIX_MODEL_SOURCE` names a mirror the boxes reach. `pack_models.py` still writes
only `models/` onto a stick.

A `matrix.conf` that names further instances (`MATRIX_INSTANCES`) takes their files
along: `--instance <name>.conf` (repeatable), checked with it and installed under
`/etc/vivesec-matrix/instances/` unless the box has one. `usb/standalone/` is the
template of a Spark of its own paired with the ViVeSecBox (no Dokumentum AI,
`MATRIX_PARTNER=absent`, own Ollama, the paired instance `office` on 80/443, the
firewall on, the web front on 8443). Its `ADAPTER_PURPOSE=optional` logs every query
without requiring a case reference (the BV pilot's template keeps `required`; on a box
already installed the administrator switches it in the company profile). Packed as:

```bash
python3 pack_usb.py --kit <release kit> --conf my-box.conf \
  --instance usb/standalone/instances/office.conf --out aibox-usb-26.11.1.1.zip
```

### From a laptop (`deploy.py`)

Every fresh box has the same factory user and password (set at first boot). Once:
`pip install paramiko`. The password comes from `--password-file` (its first line),
`MATRIX_DEPLOY_PASSWORD` or is asked once; never on the command line.

```powershell
python scripts/spark/deploy.py discover                    # what answers on this laptop's /24; changes nothing
python scripts/spark/deploy.py discover --user vvs         # signs in: DGX OS, installed version
python scripts/spark/deploy.py install --kit aibox-usb-26.11.1.1.zip --user vvs 192.168.0.223 192.168.0.224
python scripts/spark/deploy.py install --kit ... --user vvs --overwrite 192.168.0.161   # replace a version
```

For each box, `--parallel 4` at a time: sign in (a box's host key is remembered in
`deployments/known_hosts` the first time; another key later is refused), check that it
is a Spark (`aarch64`, `/etc/dgx-release`) and what is installed (an installed version
only with `--overwrite`), upload the kit to `/var/tmp/matrix-usb-<version>/` (a second
run sends only what is missing), and start `aibox-usb.sh install` as the systemd unit
`vivesec-matrix-usb-install`: a broken connection does not stop the installation, the
laptop reconnects and goes on reading the log where it stood. Its steps, the model
download progress and errors show on the console; the whole log goes to
`deployments/<host>-<time>/install.log`, then `RESULT.txt`, `result.json` and
`installer.log` follow. On success the upload is removed and the user's password is
replaced by a new random one, written first to that box's `RESULT.txt` and to
`deployments/passwords.csv` (`pending`), then set, then checked by signing in with it
(`set and checked`). `--keep-os-password` leaves it. `deployments/summary-<time>.csv`
lists every box. **The `deployments` folder holds passwords: keep it safe.**

### From the stick

```bash
sudo bash /media/<user>/<stick>/aibox-usb.sh install    # tools, settings, models, installation, admin,
                                                        # hardening, OS password, data sheet, power-off
sudo bash /media/<user>/<stick>/aibox-usb.sh admin      # first administrator, if install did not make it
sudo bash /media/<user>/<stick>/aibox-usb.sh ids        # ViVeSecBox users the tunnel refused
sudo bash /media/<user>/<stick>/aibox-usb.sh map <VVS-User> <user>
```

`autorun.sh` runs the first line in a terminal when GNOME offers it (the desktop's
"run software on media" setting decides whether it does).

What the stick holds after it installed boxes, so the sticks of several installers can be
merged into one folder:

```text
<MAC4>/             the last 4 hex digits of the box's MAC address (5BD3; no MAC: nomac-<host>):
                    RESULT.txt, result.json, install.log, installer.log, hardening.log,
                    hardening-state.diff, hardening-verify.txt, hardening-STATE.txt,
                    Installation_data_sheet_<host>_<date>.docx; a rerun on the box overwrites them
passwords.txt       one tab-separated line per box (CRLF): MAC, host, serial, user, new OS password, time
ai_passwords.txt    MAC, host, serial, admin, its temporary password, "Office AI + Matrix AI", temporary, time
models/             the kit's models (usb_models.py)
```

The MAC is the box's physical, wired interface (the default route's first, then not the
ConnectX-7, `usb_report.py mac`). Lines of a rerun that are already there are not written again.

The models come from the stick: with `MATRIX_OLLAMA=own`, `install` first downloads what
`models/` lacks onto the stick (`usb_models.py`: from `MATRIX_MODEL_SOURCE`, each blob
checked by its sha256, the manifest last, an interrupted download continues), then copies them
to the box; the next box with that stick copies only. A stick that cannot take them
(read-only, full, FAT32) leaves the box downloading the rest itself. The folder can be filled
beforehand on any PC with Python 3 and internet, at the root of the stick:
`python usb_models.py` (`--check` only tells whether it is complete).

### What `install` does

Each step is logged with its time (`== [10:00:05] models`):

1. **the stick**: one release kit, docker answers. An installed version is replaced only
   on purpose: on a terminal it asks (`yes`/`igen`), otherwise it needs `--yes`
   (`deploy.py --overwrite`); an older version than the installed one is named as such
   (it may not read the data the newer one wrote). There is no data copy or way back
   here: the Updates tab has both.
2. **tools**: nginx (binary only) and nftables when missing: from the Ubuntu mirror,
   offline from `offline/debs/`.
3. **settings**: `/etc/vivesec-matrix/matrix.conf` from the stick's `aibox.conf` unless the box has one. A
   new `matrix.conf` without `MATRIX_TIMEZONE` makes `install` ask for the box's time zone on
   a terminal (Enter keeps the host's); `install --timezone Europe/Berlin` names it without
   asking (`deploy.py` runs without a terminal: name it there or in the conf).
4. **models**: own model server (Ollama or vLLM): what the stick's `models/` lacks downloaded onto the stick
   (above), then copied to the appropriate `.incoming` store (blobs the box holds are
   skipped); what still lacks (the stick took nothing) downloaded there (`spark_install.py
   models`, `MATRIX_MODEL_SOURCE`), before anything on the box
   changes: a broken download stops here, and the next `install` continues it.
5. **installation**: `updater.py bootstrap` from a scratch copy of the kit trusts the
   root in the kit and checks that the stick's kit is byte for byte the signed release
   kit. Online it downloads the release's images from the channel (TUF); offline it
   checks `offline/targets.json` against the kit's root (its signatures; an
   expired one is only reported: an older stick), `release.json` against that metadata
   and every image file against `release.json` before `docker load`. A loaded image is tagged
   `<name>:id-<config digest>`: Docker's containerd image store (a fresh Docker 29 install) gives
   it another id than the config digest the release names, and the installer finds it by this tag.
   Only then is the
   kit unpacked and every installer phase run; the `ollama` phase moves the models into
   place after checking each file against the kit's pins (neither the stick nor a
   download is trusted). The installer's output is in `installer.log` and in `install.log`.
6. **administrator**: the local `admin` with a temporary password, unless one exists; it
   joins every further instance of `MATRIX_INSTANCES` as an administrator too (`manage.py
   grant admin --app office --role admin`: the Office AI; the password is the account's).
7. **hardening** (after a successful installation; `--no-hardening` skips it):
   `vivesec-hardening.sh --yes --apply` (the partner's OS hardening; it leaves the product's
   firewall alone and only checks it; its backup in `/var/backups/vivesec-hardening/<time>/`),
   then `--verify`. Exit 1 (warnings) still counts as OK; a stop or a missing script does not.
8. **new OS password** (only when the installation and the hardening went well): the user
   who ran `sudo` gets a new random password that passes the hardened box's rule
   (pam_pwquality), set only once the report holding it is on the stick
   (copied without owner and mode, which FAT/exFAT does not keep, and compared); a
   read-only stick leaves the password as it was (`--keep-os-password` too). Later, from
   a writable stick: `sudo bash aibox-usb.sh os-password` (the same rule; its
   `RESULT.txt` goes to `<MAC4>/`, the line to `passwords.txt`). Kits up to 26.10.1.23 copied with
   `cp -p`, which fails on exFAT, so they always kept the password.
9. **report**: `RESULT.txt` (Hungarian: success or the failed step with the log's last
   lines, box and MAC, version and the one before, online/offline, where the models came from,
   hardening, duration, the Office AI and Matrix AI addresses, the admin's temporary password,
   the user's new password) and `result.json`, both 0600, in `/var/log/vivesec-matrix-usb/install-<time>/`
   (or `--report-dir`) with `install.log` and `installer.log`; after a success also the English
   installation data sheet (`vivesec-adatlap.py` fills `adatlap-sablon.docx`, fixed texts in
   `adatlap.conf`; what it cannot read is listed to fill in by hand). All of it goes flat to
   `<MAC4>/` on the stick, the passwords to `passwords.txt` / `ai_passwords.txt`. The screen
   and the log show it without passwords.
10. **power-off**: when everything went well (installation, hardening, OS password) and all of
   it is on the stick, a box run from a USB stick powers off after 30 s (Ctrl+C keeps it on;
   `--no-poweroff`); the installer only collects the stick. The audit and module settings of the
   hardening take effect at the next power-on, at the customer's. Otherwise it stays on with the
   result on the screen: `MATRIX_INSTALLED`, `MATRIX_INSTALLED, NOT EVERYTHING OK: ...` or
   `MATRIX_INSTALL_FAILED at: <step>`. `deploy.py` (a copy in `/var/tmp`) never powers off.

Run again after a failure: what is done is not done again. Later versions come
through the Updates tab: the box downloads a release's models with its images, before
the release is offered (below).

`MATRIX_MODEL_SOURCE` (own Ollama only) says where missing release models come from:
`registry` (default) fetches the blobs the pinned manifest names, by hash, from the
registry the model is named after (`registry.ollama.ai`); an `http(s)://` URL fetches
from a copy of a stick's `models/` folder on a web server (a company mirror,
`<url>/manifests/...`, `<url>/blobs/sha256-<hex>`); `off` takes them only from a stick.
Every blob is checked by its sha256 and the manifest by the kit's pin, so plain HTTP
is acceptable for a mirror. Release kits from 26.12 carry the manifest text in their
pins; for an older kit the manifest comes from the source and is accepted only when it
is the pinned one (a registry tag that moved on since the release is refused: use the stick).

An installed box on the Dokumentum AI's Ollama switches to its own with the
release that brings the models: `aibox-usb.sh own-ollama` (keeps a copy of
`matrix.conf`, sets `MATRIX_OLLAMA=own` and `MATRIX_OLLAMA_URL=http://127.0.0.1:11435`;
refused while neither the stick nor the box has models and `MATRIX_MODEL_SOURCE=off`), then `install`.

## Updates (signed release channel)

Releases travel as static files (TUF metadata + targets) on any HTTPS host; the
Spark trusts only the root metadata its kit brought. An administrator approves
every installation on the administration page (Updates tab); nothing installs by
itself.

```text
workstation  pack_kit.py --wheels --trusted-root  ->  build kit
build Spark  pack_release.py                        ->  release dir (images, release kit, release.json)
key holder   matrix_repo.py publish / refresh       ->  repository (metadata/, targets/)
host         upload: targets/ and metadata/<n>.*.json first, timestamp.json last
box          timer: updater.py check (6 h)  ->  admin approves  ->  updater.py request
```

Wheels of the update client for the Spark (aarch64, Python 3.12), once per
`matrix_updater/requirements.txt` change:

```powershell
python -m pip download -r matrix_updater/requirements.txt --platform manylinux_2_28_aarch64 `
  --platform manylinux_2_17_aarch64 --platform manylinux2014_aarch64 --python-version 3.12 `
  --implementation cp --only-binary=:all: -d dist/wheels-aarch64
python scripts/spark/pack_kit.py matrix-kit.tgz --ui ui-output.tgz --app dist/matrix/app `
  --office-app dist/office/app --wheels dist/wheels-aarch64 --trusted-root <repo>/trusted_root.json
```

The repository and its keys (`scripts/release/matrix_repo.py`; needs
`pip install -r matrix_updater/requirements.txt`):

```powershell
python scripts/release/matrix_repo.py init --repo <repo> --keys <keys>        # development keys: labor only
python scripts/release/matrix_repo.py publish --repo <repo> --keys <keys> --channel labor <release dir>
python scripts/release/matrix_repo.py refresh --repo <repo> --keys <keys>     # at least every 14 days
python scripts/release/matrix_repo.py status --repo <repo>
```

Until the hardware keys come, the pilot and stable channels use software keys
encrypted with a passphrase (`init --encrypt`, `MATRIX_REPO_PASSPHRASE`, at
least 16 characters; development keys publish to labor only). On the
publishing workstation the passphrase is kept with Windows DPAPI, readable by
that Windows user only; a written copy goes to the safe:

```powershell
$h = "$env:USERPROFILE\.vivesec-matrix"
# once: a random passphrase, stored for this Windows user
$p = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 32 | % { [char]$_ })
ConvertTo-SecureString $p -AsPlainText -Force | ConvertFrom-SecureString | Set-Content "$h\passphrase-main.dpapi"
# every session that signs
$env:MATRIX_REPO_PASSPHRASE = [Net.NetworkCredential]::new('', (Get-Content "$h\passphrase-main.dpapi" | ConvertTo-SecureString)).Password
python scripts/release/matrix_repo.py init --encrypt --repo "$h\repo-main" --keys "$h\keys-main"
Remove-Item Env:MATRIX_REPO_PASSPHRASE
```

Uploading (any static host; for the Google Cloud Storage test channel): the
targets first, then the versioned metadata, `timestamp.json` last and uncached:

```powershell
gcloud storage rsync <repo>\targets gs://<bucket>/<prefix>/targets --recursive
gcloud storage cp <repo>\metadata\[0-9]*.json gs://<bucket>/<prefix>/metadata/ --cache-control=no-cache
gcloud storage cp <repo>\metadata\timestamp.json gs://<bucket>/<prefix>/metadata/ --cache-control="no-cache, max-age=0"
```

A channel points at one version, so every box on it is offered what is uploaded
there. To try a release on one box first, upload the signed repository to a
second prefix and point only that box's `MATRIX_UPDATE_URL` at it: same keys, so
the box trusts it. Copy the shared prefix's targets there first
(`gcloud storage cp -r gs://<bucket>/<prefix>/targets gs://<bucket>/<prefix>-dev/`,
inside the bucket), then upload the new targets and the metadata as above. Later
upload the same repository, unchanged, to the shared prefix. The box keeps the
newest metadata versions it has seen: pointed back at a prefix with older ones,
its checks fail until that prefix catches up.

On the build Spark, from the unpacked build kit (builds and runs the tests in the
images, retags `:latest` of adapter, rag and ui there):

```bash
sudo python3 pack_release.py --version 26.11.1.1 --out /var/tmp/matrix-26.11.1.1 \
  --notes-hu "..." --notes-en "..." [--min-from 26.10.1] [--security] [--data-copy] [--reindex] [--video-image] [--viveflow-image REF]
```

For a video-enabled release, build and test `vivesec-video:latest` first, then
pass `--video-image`. The large optional image is downloaded only by releases
that include it; a release without the switch does not include the image or its
build sources. Check the image download size and available disk before rollout.
The updater's existing check and installer time limits still apply.

`--viveflow-image` takes AI1Q's image as it was delivered (checksum compared, `docker load`)
under the name given, and ships it as `vivesec-superagent`; a vLLM release only. Before a
new version of it goes out, look through its files for keys: the update channel's address is
the only thing that protects them. AI1Q's licence, the brand folder and the customer's Brave
key never go into a release; they are put on the box ("ViveFlow"). A box with
`MATRIX_SUPERAGENT=on` needs every later release to carry the image: the preflight of one
without it stops, and the box stays on the release it has.

`YY.MM.N` is a release (stable channel) and needs a kit built at the release
tag; `YY.MM.N.B` is a pilot or labor build. The build Spark runs its own Ollama
(`MATRIX_OLLAMA=own`) with `MATRIX_GEN_MODEL` and `MATRIX_EMBED_MODEL`:
pack_release.py pins them in the release kit and stops without them, names
`MATRIX_GEN_MODEL` as the release's generation model and ships the build Spark's
`MATRIX_OLLAMA_IMAGE` (Model swap, below). A release never goes back to an
older version, and `--min-from` names the oldest version it may be installed
over. `--data-copy` makes the updater copy the data aside before installing
(services stopped meanwhile); a rollback may put it back.

On the box, `matrix.conf`: `MATRIX_UPDATE=on`, `MATRIX_UPDATE_URL=https://...`,
`MATRIX_UPDATE_CHANNEL=stable|pilot|labor`; the `updater` phase unpacks the
wheels into `/opt/vivesec-matrix/updater/lib` (nothing goes into the host's
Python) and enables `vivesec-matrix-updater-check.timer` and
`vivesec-matrix-updater-request.path`. State: `/var/lib/vivesec-matrix/updater/`
(`state.json`, logs of every request under `logs/`); `python3 updater.py status`.
The updater connects to the repository's addresses in turn, IPv6 and IPv4 alternating
and at most 5 s each but the last one, so a network that announces IPv6 without
reaching anything over it only slows a check down.

Installing: the updater hashes the downloaded files again, loads the images,
swaps the kit (the previous one stays as `/opt/vivesec-matrix-kit.prev`) and
runs its installer from the prebuilt images. When that fails, the previous kit
and image tags come back and the previous installer runs. Rolling back to a kit
that builds on the box (a development kit) builds again and needs internet.

A release's models (own Ollama or vLLM) come with its download, not with its installation:
after the kit, `check` reads the kit's pins and has the installed installer fetch the
models the box lacks into `/var/lib/vivesec-matrix-ollama.incoming` or, for
Hugging Face pins, `/var/lib/vivesec-matrix-models.incoming`
(`spark_install.py models --kit <new kit>`, `MATRIX_MODEL_SOURCE`, resumable; the
Updates tab counts them in the download size). The release is offered (`ready`) only
once they are there; a long download stops after 2.5 hours (the check's unit has 3)
and stays `downloading` until the next check continues it. An installed installer
from before this (no `models --kit`) leaves them to the new one, which downloads
them in its `ollama` phase.

One release updates the whole machine, all or nothing:

- the installer runs every phase: the shared services (GPU gate, sign-in, ClamAV,
  graph, tunnel, web front, updater) and every instance of `MATRIX_INSTANCES`
  (their rag, adapter and ui are recreated from the release's images);
- its `verify` phase checks each instance (`INSTANCE_CHECKS <id> n/m` in the log),
  including that its rag, adapter and ui run the release's images; one failed check
  fails the installation, and the previous kit and images come back for all of them;
- the data copy (`--data-copy`) holds `adapter`, `rag`, `auth`, `graph`, `neo4j`, `company`,
  `superagent` (ViveFlow's accounts, chats and files, its program stopped meanwhile) and
  each instance's `instances/<id>/adapter` and `instances/<id>/rag`, taken with every
  instance stopped. A rollback with the data copy replaces only these folders (what
  they held is kept beside the copy, `backups/replaced-*`): an instance's `secrets/`
  and `entitlements/` stay as they are;
- every instance has the Updates tab: each adapter has its own update folder in its
  data folder (`/data/updates`: `adapter/updates` of the Matrix,
  `instances/<id>/adapter/updates` of a further one), the updater writes the same state
  into each and its path unit watches each for a request. One request is acted on at a
  time; one written meanwhile on another instance's page (or while an installation or a
  rollback ran) is dropped, not queued, and that administrator asks again on the new
  state. The page says that the update installs both apps. After `--instance` adds an
  instance, its `dirs` phase makes the path unit watch the new folder too. The first
  update to a version with this behaviour is still run by the previous updater: a
  further instance's page shows the state from the updater's next run (its timer, or
  *Check for updates* on that page);
- a bad `MATRIX_INSTANCES` stops an installation before anything is changed.

The paired instance keeps its pairing over an update: the certificate is in
`instances/<id>/adapter/pki` and its port, address and discovery do not change. A
rollback with the data copy brings back the pairing of the moment the copy was
taken; if the ViVeSecBox paired again since, it pairs once more after the rollback.

The updater that runs an installation is the installed kit's
(`/opt/vivesec-matrix-kit/src/matrix_updater`), so a change of the updater acts
from the installation after the one that brought it. The kit in
`/opt/vivesec-matrix-kit` must be the one that installed what runs: a rollback
runs its installer. After installing a development kit by hand, put that kit
there (keep the release kit aside) before the next update.

### Virus definitions (`MATRIX_CLAMAV_ONLINE`, Y1)

Every installation (and so every release) brings the definitions of its ClamAV
image: `pack_release.py` pulls the image at build time, and the `clamav` phase
(`clamav_deploy.py deploy`) installs the image's `.cvd` files that are newer than
the ones in `/var/lib/aibox/clamav`, after the same signature and content check
as an update. The installed definitions are never replaced by older ones.

Between releases an administrator updates them on the administration page
(Overview, *Virus scanning*), whatever `MATRIX_UPDATE` is:

- *Download now* (only with `MATRIX_CLAMAV_ONLINE=on`, the default): the host runs
  freshclam in a throwaway container into an empty folder (`fetch-defs`), at most
  once an hour, failed tries included. Traffic goes to `database.clamav.net` only.
- *Upload .cvd files*: `main.cvd`, `daily.cvd`, `bytecode.cvd` (whole files, e.g.
  from another machine's `fetch-defs`), in 2 MiB chunks through the adapter into
  the instance's updates folder, then *Install the uploaded files*.

The adapter only writes the files and a `clamav-request.json`;
`vivesec-matrix-clamav-defs.path` starts the root service
(`matrix_updater/clamav_defs.py request`), which treats the folder as hostile: it
copies at most three plain files (no links, 256 MiB each) into its own folder,
removes the uploads, then `update-defs` checks each ClamAV signature with
`sigtool` in a container without network, refuses a file whose content is another
database than its name, installs only newer versions, reloads clamd and checks
EICAR; any failure puts the previous files back. It does not run while an update
is being installed (`busy`). The result is `clamav-state.json` in every updates
folder and `/var/lib/vivesec-matrix/updater/clamav-state.json`; the page shows
it with the version of each file. `python3 clamav_defs.py status` prints it.

## Shutting the box down (`MATRIX_POWER_*`, E70)

Shut the Spark down with `sudo systemctl poweroff` (or a short press of the power
button, or from the administration page below), never by holding the button or
pulling the cable, and never stop our containers by hand first: they run with
`--restart unless-stopped`, so a container stopped by hand stays stopped after the
next start. The box has no LED: it is off when the fan stops.

The `power` phase sets up `matrix_updater/power.py` (root, from the installed kit,
no updater libraries needed):

- `vivesec-matrix-power-status.timer`: every minute the box status into every
  instance's `adapter/power/host.json` (the administration page's *Box* tab);
- `vivesec-matrix-power-request.path`: an administrator's shutdown or restart from
  any instance's page. *Wait for the jobs* refuses new heavy jobs on every instance
  and goes down once none runs or waits (at most `MATRIX_POWER_DRAIN_MINUTES`,
  default 60; then anyway); *now* goes down at once. While waiting, any page may
  cancel it or go down at once. It is refused while an update installs;
- `vivesec-matrix-power-boot.service`: after a start, how long the last shutdown
  took to stop the services (the last journal entry of the previous boot), which
  the page uses for its estimate of when the fan stops;
- `vivesec-matrix-power-button.service` (`MATRIX_POWER_BUTTON=on`, the default):
  holds logind's `handle-power-key` lock and reads the power button itself
  (evdev), so a short press goes the page's way: *wait for the jobs*, shown on
  every page, and it also waits for an update that installs (no deadline then); a
  second press goes down at once, and any page may cancel it. Without it a fresh
  boot ignores the button: the graphical login (`gdm`, `gsd-power`
  `power-button-action=interactive`) takes it and, with no monitor, nothing
  happens. If the service dies, `systemd-inhibit` releases the lock and logind
  powers off on the button again; a press nobody takes within 15 s (the encrypted
  volume is closed, say) powers off at once. `off` leaves the button to logind;
- `vivesec-matrix-power-watch.service`: when the machine stops for any other
  reason (`sudo systemctl poweroff` in a shell, say), it tells the pages before
  the adapters stop, so they show that shutdown too.

`MATRIX_POWER_CONTROL=off` keeps the status and refuses shutting down from the
pages. `sudo python3 /opt/vivesec-matrix-kit/src/matrix_updater/power.py show`
prints the state; `journalctl -u vivesec-matrix-power-request` tells what happened.

## Model swap (`MATRIX_GEN_MODEL`)

The generation model is one setting, `MATRIX_GEN_MODEL` of the build Spark. The
installer knows what each model needs (`GEN_MODELS` in `spark_install.py`); a model
it does not know runs with qwen3.6's settings, so add a new one there first:

| `MATRIX_GEN_MODEL` | Ollama image (default of `MATRIX_OLLAMA_IMAGE`) | `MATRIX_NUM_CTX` default | thinking | prompt rules |
| --- | --- | --- | --- | --- |
| `qwen3.6:35b` (today) | `ollama/ollama:0.40.18` | 65536 | `ADAPTER_THINK=off` (`think: false`) | `ADAPTER_PROMPT_PROFILE=standard` |
| `qwen4:35b-a3b` (on trial) | `ollama/ollama:0.40.21` (the oldest that runs it) | 65536 | `ADAPTER_THINK=off` (`think: false`) | `ADAPTER_PROMPT_PROFILE=strict` |

Each profile also sets `ADAPTER_NUM_PREDICT` (`num_predict`, 2048 for both). qwen4 mixes
Chinese characters into Hungarian answers, copies the prompt's labels and writes long chat
answers (A/B, 2026-12-05): `strict` adds the prompt rules against these
(`adapter/README.md`, "Answer guards and the prompt profile"); the output guards run on
every model. qwen4's profile also sets `ADAPTER_CHAT_TOP_K=10` (`chat_top_k`): its Office
chat answers from 10 passages instead of the UI's 5 (measured 2026-12-05; qwen3.6 keeps 5),
and `ADAPTER_MAX_CONTEXT_TOKENS=8000` (`max_context_tokens`): text passages stay far below
4000, but a wide table's rows are never split and ten of them came to about 5800 on the dev
Spark. The budget counts words x 1.3; 8000 stays far below `num_ctx`. qwen4 misspells 5-7
Hungarian words per 1000 whatever the sampling (test 6, V4): its profile sets
`ADAPTER_SPELLCHECK=fix` (`spellcheck`, the spelling guard, `adapter/README.md`; measured
2026-12-06: 5.9 → 2.9 per 1000 words, 0.3 s an answer on average); the rag image brings
Hunspell for it.
An `ADAPTER_PROMPT_PROFILE`, `ADAPTER_NUM_PREDICT`, `ADAPTER_CHAT_TOP_K`,
`ADAPTER_MAX_CONTEXT_TOKENS` or `ADAPTER_SPELLCHECK` line wins: in matrix.conf for the first instance, in
`instances/<id>.conf` for that instance (the USB kit's matrix.conf sets 4000 for the Matrix AI).

qwen4 has named thinking levels: its `/api/show` lists `thinking.values`
`[false, low, medium, high, xhigh, max]`, default `high`. Measured on the dev Spark
(A/B, 2026-12-05): `think: false` turns its thinking off (empty `thinking`, the answer
in `content`), while the string `"off"` is no level of it and gets `high` (slow, and
the answer budget goes to reasoning). So qwen4 needs no `ADAPTER_THINK_LEVEL`. For a
model whose levels are names only, set `think_level` in `GEN_MODELS` to the exact
name: Ollama applies a level name exactly when the model lists it, any other name
gets the default level, and the installer's `verify` phase fails when the model does
not offer the configured level. `MATRIX_OLLAMA_IMAGE` and `MATRIX_NUM_CTX`
in matrix.conf, and `ADAPTER_THINK`/`ADAPTER_THINK_LEVEL` lines (an empty
`ADAPTER_THINK_LEVEL=` sends `think: false` again), override these defaults.

With the own Ollama the release decides: `KIT.json` names its generation model
(`generation_model`) and every box runs that one, whatever its matrix.conf says (the
installer logs a warning when they differ). An update switches the model, and a
rollback, whose installer is the previous kit's, brings back that kit's model and
Ollama image. The installer never deletes a model, so the previous model stays on
the box (qwen3.6 22 GB + qwen4 36 GB). A kit from before this change (its
`KIT.json` has no `generation_model`) has an installer that reads `MATRIX_GEN_MODEL`
from matrix.conf. With
`MATRIX_OLLAMA=shared` matrix.conf decides, and the Dokumentum AI's Ollama must
already hold the model at a version that runs it (we never pull there).

From the decision to the trial on the dev Spark (192.168.0.161, which is also the
build Spark; its `MATRIX_UPDATE_URL` points at the `-dev` prefix):

1. Before the release, run the checks at the end of this section on the dev Spark.
   If qwen4's `thinking.values` no longer contain `false`, set its
   `think_level` in `GEN_MODELS` to the lowest level and commit. Set `"generation"` in
   `scripts/release/compatibility.json` (E01) in the same commit.
2. Build Spark, `/etc/vivesec-matrix/matrix.conf`: `MATRIX_GEN_MODEL=qwen4:35b-a3b`.
   Leave `MATRIX_OLLAMA_IMAGE` unset (it follows the model), or set it to
   `ollama/ollama:0.40.21` or newer. An older `ollama/ollama:X.Y.Z` stops the `ollama`
   phase and pack_release.py.
3. From an unpacked build kit of that commit (`pack_kit.py`):
   `sudo python3 spark_install.py --only ollama`. It replaces `vivesec-ollama` with
   the new image and pulls qwen4 (36 GB) next to qwen3.6. The adapters keep asking
   for qwen3.6 until the release, so this step tests qwen3.6 and bge-m3 on the new
   Ollama.
4. `sudo python3 pack_release.py --version YY.MM.N.B --out ... --notes-file ...`: the
   log line `RELEASE_PACKED` names `generation model qwen4:35b-a3b` and
   `Ollama ollama/ollama:0.40.21`.
5. Publish it to the pilot channel and upload it to the `-dev` prefix only (Updates,
   above). The boxes on the shared prefix are not offered it.
6. On the dev Spark: the Updates tab offers it (the model is already in place),
   approve. The adapters run with `ADAPTER_GEN_MODEL=qwen4:35b-a3b` and
   `ADAPTER_THINK=off`. Try the Office AI and the Matrix.
7. Going back: roll back on the Updates tab. If the previous kit is from before this
   change (no `generation_model`), set `MATRIX_GEN_MODEL=qwen3.6:35b` in matrix.conf
   first: its installer reads the model from there.
8. Later, when no release that a box could roll back to pins qwen3.6 any more:
   `sudo docker exec vivesec-ollama ollama rm qwen3.6:35b` on own-Ollama boxes (22 GB).
   Never on the shared Ollama.

The USB stick needs nothing extra: `pack_usb.py --models` and `aibox-usb.sh` take the
models the release kit pins.

Check on the dev Spark before a release that brings Ollama 0.40.21+:

- `vivesec-ollama` on the new image finds the GPU (the `ollama` phase checks
  `library=cuda`) and loads with `OLLAMA_CONTEXT_LENGTH=65536`;
- qwen3.6 with `think: false` still answers in `content` with an empty `thinking`
  (otherwise the adapter reports `ThinkingBudgetExhausted`), at about the same speed
  (`model_gate/measure.py`);
- bge-m3 gives the same vectors as on 0.40.18 for a few fixed texts (cosine ≥ 0.9999):
  the index was built on 0.40.18, and the installer compares only the model digest.
  If the vectors differ, the release needs `--reindex`;
- `curl -s http://127.0.0.1:<port>/api/show -d '{"model":"qwen4:35b-a3b"}'` lists
  `false` under `thinking.values`, and a chat with `"think": false` returns no thinking;
- qwen4 with bge-m3 fits in the 128 GB (with the Dokumentum AI's model too, on a box
  that still carries it); with
  `MATRIX_GRAPH=on` the extraction's JSON format (`format: <schema>`) works.

## Tests

```powershell
Push-Location scripts/spark; python -m unittest discover -p "*_test.py"; Pop-Location
Push-Location matrix_tunnel; python -m unittest discover -p "*_test.py"; Pop-Location
Push-Location model_gate; python -m unittest discover -p "*_test.py"; Pop-Location
Push-Location matrix_updater; python -m unittest discover -p "*_test.py"; Pop-Location   # needs python-tuf
Push-Location auth_service; python -m unittest discover -p "*_test.py"; Pop-Location
```

### Product licence for standalone sales

`MATRIX_LICENSE=off` is the default. Do not enable `required` until the company
has created its signing key and the kit includes its trusted public key. When
required, a missing, invalid or expired licence prevents only new updates
(including security fixes); initial installation, rollback and the product
remain usable. Preflight and verification warn rather than fail. Administrators
upload a signed licence on the Updates page. See `matrix_updater/README.md` for
offline key generation, issuing, machine binding and renewal.
