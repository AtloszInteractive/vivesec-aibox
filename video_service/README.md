# video_service — CPU video analysis

The internal E71 service accepts opaque IDs and video bytes, and keeps its queue,
visual indexes, thumbnails and optional transcripts in its own data directory.
The adapter is responsible for users and authorization. The fixed API is in
[API.md](API.md).

Analysis runs in a separate CPU process, one video at a time. RF-DETR small,
SigLIP 2 base and faster-whisper large-v3-turbo are pinned in the image; their
weights are downloaded and verified during the image build. No model download
or telemetry is permitted at runtime. Frame and crop vectors are versioned;
changing models or sampling makes older indexes stale.

Speech audio is decoded with PyAV's FFmpeg libraries using the same allowed
protocol and demuxers as the video tools. Resampling follows the V0 Whisper
pipeline; decoding remains inside the time-limited analysis process.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `VIDEO_KEY` | unset | Required service key, at least 32 characters. |
| `VIDEO_HOST` | `127.0.0.1` | Listen address (`0.0.0.0` inside the image). |
| `VIDEO_PORT` | `8087` | Listen port. |
| `VIDEO_DATA_DIR` | `/data` | Writable private service data directory. |
| `VIDEO_MAX_BYTES` | `209715200` | Maximum uploaded video size. |
| `VIDEO_MAX_SECONDS` | `600` | Maximum video duration. |
| `VIDEO_MAX_PIXELS` | `8847360` | Maximum frame area. |
| `VIDEO_MAX_QUEUE` | `20` | Maximum number of waiting videos. |
| `VIDEO_THREADS` | `10` | CPU threads for analysis. |
| `VIDEO_FPS` | `1` | Sampled frames per second. |
| `VIDEO_TIMEOUT` | `7200` | Time limit in seconds per video. |

Invalid numeric values fall back to their defaults with a warning. Keep the key
out of logs and command lines; share it with the adapter through the deployment
environment. Bind any published port to the host loopback only. The runtime
network policy must prohibit outbound connections.

## Build and test

`constraints.txt` records the full installed pip package set from the Spark
`e71-v1:buildcheck` image, including pip's own packages. All pip install
steps use it to constrain dependency versions without adding requirements.
The build explicitly installs the pinned pip, setuptools and wheel versions,
including when the base image already has them. Torch and torchvision remain
pinned to their CPU builds and installed from the PyTorch CPU index; direct
service requirements are in `requirements.txt`. After model setup, the build
checks package dependencies and rejects missing, extra, duplicate or
version-mismatched installed distributions against the constraints. Refresh
the constraints together with dependency changes and verify them on the target
platform.

Build from the repository root, and mount `/data` with ownership allowing UID
65534 to write. The self-test uses real models; it needs the image, no network,
and writable `/tmp` and `/data`:

```sh
docker build -f video_service/Dockerfile -t vivesec-video .
docker run --rm --network none --read-only --tmpfs /tmp \
  --tmpfs /data:uid=65534,gid=65534 --cap-drop ALL \
  --cpus 10 --memory 32g vivesec-video python server.py selftest
```

For unit tests, run `python -m unittest discover -p "*_test.py"` from this
directory. They mock model and multimedia work and do not establish model
quality or real-world latency.
