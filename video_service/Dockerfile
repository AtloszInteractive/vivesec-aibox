FROM python:3.11-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

COPY video_service/constraints.txt /app/constraints.txt
RUN pip install --no-cache-dir -c /app/constraints.txt \
      pip==24.0 setuptools==79.0.1 wheel==0.46.3
RUN pip install --no-cache-dir -c /app/constraints.txt torch==2.16.0+cpu torchvision==0.29.2+cpu \
      --index-url https://download.pytorch.org/whl/cpu
COPY video_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -c /app/constraints.txt -r /app/requirements.txt

WORKDIR /app
COPY video_service/analysis.py video_service/fetch_models.py /app/
ENV HF_HUB_DISABLE_TELEMETRY=1 \
    DO_NOT_TRACK=1 \
    PYTHONUNBUFFERED=1
RUN mkdir -p /models && python fetch_models.py \
 && rm -rf /root/.cache /models/siglip2/.cache /models/whisper/.cache

COPY video_service/*.py /app/
RUN python -m pip check \
 && python -c 'import collections, importlib.metadata as metadata, re, sys; \
canonical = lambda name: re.sub(r"[-_.]+", "-", name).lower(); \
lines = [line.strip() for line in open("/app/constraints.txt", encoding="utf-8") if line.strip() and not line.lstrip().startswith("#")]; \
parsed = [re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9.+!_-]*)", line) for line in lines]; \
all(parsed) or sys.exit("Invalid constraint"); \
expected_pairs = [(canonical(match[1]), match[2]) for match in parsed]; \
len({name for name, version in expected_pairs}) == len(expected_pairs) or sys.exit("Duplicate constraint"); \
expected = collections.Counter(expected_pairs); \
installed = collections.Counter((canonical(dist.metadata["Name"]), dist.version) for dist in metadata.distributions()); \
missing, extra = expected - installed, installed - expected; \
print("Missing or mismatched:", dict(missing), "Extra or mismatched:", dict(extra)); \
sys.exit(bool(missing or extra))'
RUN mkdir -p /data && chown 65534:65534 /data
USER 65534:65534
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    DO_NOT_TRACK=1 \
    TOKENIZERS_PARALLELISM=false \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    MPLCONFIGDIR=/tmp \
    VIDEO_HOST=0.0.0.0 \
    VIDEO_PORT=8087
EXPOSE 8087
CMD ["python", "server.py"]
