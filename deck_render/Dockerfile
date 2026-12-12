# ViVeSec deck renderer: a presentation (.pptx) in, a PNG picture of each slide out.
#
# LibreOffice Impress (headless) makes a PDF, poppler's pdftoppm the pictures; the
# service itself is pure stdlib Python (deck_render/server.py). The adapter calls it
# for the previews and the visual check of the decks it writes. Run it read-only,
# with /tmp as a tmpfs, no capabilities and the port published on 127.0.0.1 only
# (scripts/spark/spark_install.py, phase render).
#
# Build context = repository root:
#   docker build -f deck_render/Dockerfile -t vivesec-deck-render .
#   docker run --rm --network none vivesec-deck-render python3 server.py selftest
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 libreoffice-impress-nogui poppler-utils \
      fonts-crosextra-carlito fonts-crosextra-caladea fonts-liberation2 fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY deck_render/server.py deck_render/server_test.py ./

# nobody; LibreOffice keeps its profile and font cache under HOME (the tmpfs).
USER 65534:65534
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    RENDER_HOST=0.0.0.0 \
    RENDER_PORT=8086

EXPOSE 8086
CMD ["python3", "server.py"]
