# The V0 measurement of the video analysis (E71): CPU only, never shipped.
FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir transformers sentencepiece protobuf pillow faster-whisper rfdetr
ENV HF_HOME=/models/hf HOME=/models PYTHONUNBUFFERED=1
WORKDIR /app
COPY video_score.py video_score_test.py video_eval.py /app/
ENTRYPOINT ["python", "/app/video_eval.py"]
