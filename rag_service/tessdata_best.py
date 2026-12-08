"""Tesseract's `tessdata_best` language models in place of the packaged ones (O1).

Debian's tesseract-ocr-* packages ship the integer ("fast") models; the best
(float LSTM) models read degraded scans more accurately, at some 15-20 % more
CPU time per page (docs: msg_ocr_javaslat.md, section 2). The image build runs

    python rag_service/tessdata_best.py

which downloads hun, eng, deu and dan from one pinned commit of
github.com/tesseract-ocr/tessdata_best (Apache-2.0), checks each file's size
and sha256, and only then replaces the model in Tesseract's tessdata folder.
`osd` (orientation) stays the packaged one. A file that already matches is
left alone, so a release that builds on an earlier image downloads nothing.
Any mismatch or download error stops the build: a model is never replaced by
an unverified file.
"""
import hashlib
import os
import re
import subprocess
import sys
import time
import urllib.request

COMMIT = "e12c65a915945e4c28e237a9b52bc4a8f39a0cec"
BASE_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/%s/" % COMMIT
# language: (sha256, size in bytes) at COMMIT
MODELS = {
    "hun": ("08786ad5fe25d502d1cfcdf606ba215f320409a1630109582fa1a38d93b3e32d", 12350405),
    "eng": ("8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba", 15400601),
    "deu": ("8407331d6aa0229dc927685c01a7938fc5a641d1a9524f74838cdac599f0d06e", 8628461),
    "dan": ("28901bf4b58a657b511fddafce4ce245a1f21c5ee075734b479d01ab8d4cb6a5", 9758142),
}
ATTEMPTS = 3
TIMEOUT = 120

_LIST_HEADER = re.compile(r'"([^"]+)"')


def tessdata_dir(tesseract="tesseract"):
    """Tesseract's model folder: TESSDATA_PREFIX, else the one `--list-langs` names."""
    prefix = os.environ.get("TESSDATA_PREFIX", "").strip()
    if prefix:
        return prefix
    out = subprocess.run([tesseract, "--list-langs"], capture_output=True, timeout=60)
    text = (out.stdout or b"").decode("utf-8", "replace") + (out.stderr or b"").decode(
        "utf-8", "replace")
    return parse_list_header(text)


def parse_list_header(text):
    """The folder of `List of available languages in "/usr/share/.../tessdata/" (3):`."""
    for line in (text or "").splitlines():
        if line.startswith("List of available languages"):
            match = _LIST_HEADER.search(line)
            if match:
                return match.group(1)
    raise RuntimeError("tesseract did not name its tessdata folder")


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _fetch(url):
    last = None
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
                return response.read()
        except OSError as error:
            last = error
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("download failed: %s: %s" % (url, last))


def install(directory, fetch=_fetch, models=None, log=print):
    """Puts every model of `models` (default MODELS) into `directory`; returns
    the languages replaced. Raises RuntimeError on a size or hash mismatch."""
    replaced = []
    for lang, (expected, size) in sorted((models or MODELS).items()):
        target = os.path.join(directory, lang + ".traineddata")
        if os.path.isfile(target) and sha256_of(target) == expected:
            log("tessdata_best: %s already in place" % lang)
            continue
        data = fetch(BASE_URL + lang + ".traineddata")
        actual = hashlib.sha256(data).hexdigest()
        if len(data) != size or actual != expected:
            raise RuntimeError("tessdata_best: %s does not match the pinned model "
                               "(%d bytes, sha256 %s)" % (lang, len(data), actual))
        partial = target + ".part"
        with open(partial, "wb") as handle:
            handle.write(data)
        os.replace(partial, target)
        replaced.append(lang)
        log("tessdata_best: %s installed (%d bytes)" % (lang, size))
    return replaced


def main():
    directory = tessdata_dir()
    if not os.path.isdir(directory):
        raise RuntimeError("no tessdata folder at %s" % directory)
    install(directory)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 -- the build must stop with the reason
        sys.stderr.write("%s\n" % error)
        sys.exit(1)
