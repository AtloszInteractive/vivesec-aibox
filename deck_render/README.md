# deck_render — the slide pictures of a deck

A small internal service: a presentation (`.pptx`) in, a PNG picture of each slide out.
The adapter sends the decks the Office agent writes; the pictures are the previews a user
sees before the download and what the model looks at in the visual check.

LibreOffice Impress (headless, a fresh profile per request) turns the deck into a PDF,
poppler's `pdftoppm` the PDF into one PNG per slide. The service itself is pure stdlib
Python ([server.py](server.py)); its container ([Dockerfile](Dockerfile), Debian bookworm)
holds nothing but LibreOffice, poppler and the metric-compatible fonts (Carlito for
Calibri, Caladea for Cambria, Liberation for Arial/Times/Courier, DejaVu).

```text
adapter ──POST /render (pptx)──▶ 127.0.0.1:8086 vivesec-deck-render ──▶ soffice → PDF → pdftoppm → PNGs
```

## API

| Request | Answer |
| --- | --- |
| `GET /health` | `{"ok": true, "busy": bool}` |
| `POST /render`, body: the `.pptx`, optional `X-Render-Width: <px>` | `200 {"pages": [base64 PNG, …], "count": n, "truncated": bool, "ms": t}` |

Errors (JSON `{"error": …}`): `400 not_a_presentation` (not a zip, or no
`ppt/presentation.xml`), `400 external_link` (a part links outside the package:
`TargetMode="External"`, refused before LibreOffice sees it, so the renderer never
fetches anything), `411` no length, `413 too_large`, `503 busy` (another deck took
longer than `RENDER_WAIT`), `504 timeout`, `500 convert_failed`.

One deck at a time: LibreOffice is heavy and the Spark shares its memory with the GPU.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `RENDER_HOST` | `127.0.0.1` (`0.0.0.0` in the image) | listening address |
| `RENDER_PORT` | `8086` | listening port |
| `RENDER_TIMEOUT` | `120` | seconds for one deck (LibreOffice and pdftoppm together) |
| `RENDER_WAIT` | `180` | seconds a deck waits for the one being drawn |
| `RENDER_MAX_MB` | `40` | largest deck |
| `RENDER_MAX_PAGES` | `60` | slides drawn at most (`truncated` says when there were more) |
| `RENDER_WIDTH` | `1280` | picture width when the request names none (160–1920) |
| `RENDER_SOFFICE`, `RENDER_PDFTOPPM` | `soffice`, `pdftoppm` | the programs |

A value that is not a number or out of range falls back to its default with a warning.
These are the container's own settings; the installer sets none of them. The adapter's
side is `ADAPTER_DECK_RENDER_URL` and `ADAPTER_DECK_RENDER_TIMEOUT`
([adapter/deck_render_client.py](../adapter/deck_render_client.py), `CONFIGURATION.md`).

## Running it

On the Spark the installer's `render` phase runs it (`MATRIX_DECK_RENDER=on`, the default;
[scripts/spark/README.md](../scripts/spark/README.md)): its own network namespace, the port
published on `127.0.0.1` only, read-only root, `/tmp` as a tmpfs, no capabilities,
`no-new-privileges`, 2 GB of memory, 256 processes. The Jetson kit does not run it
(`ADAPTER_DECK_RENDER_URL` unset: no pictures).

```bash
docker build -f deck_render/Dockerfile -t vivesec-deck-render .          # from the repository root
docker run --rm --network none vivesec-deck-render python3 server.py selftest
docker run --rm --network none --entrypoint sh vivesec-deck-render -c "python3 -m unittest server_test"
```

`selftest` draws a built-in one-slide deck with Hungarian accents and prints
`SELFTEST_OK`. The unit tests mock LibreOffice and pdftoppm; run them on Windows from
this folder with `python -m unittest server_test`.
