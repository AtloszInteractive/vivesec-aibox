"""The UI app the ViVeSecBox's bootloader loads over the paired channel (P8).

The Office AI bootloader on the ViVeSecBox tile asks the paired adapter for
`GET /api/v1/ui/app/manifest`, then for the bundle under the digest the
manifest names, `GET /api/v1/ui/app/bundle/<sha256>`. The two files come from
ADAPTER_UI_APP_DIR (written by the installer); nothing else in that folder is
ever served, and a bundle whose bytes do not match the manifest is refused
rather than cached for a year under the wrong name.

The caller (service.py) serves this in paired mode over mutual TLS only.
"""
import hashlib
import json
import os
import re

PREFIX = "/api/v1/ui/app/"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
JSON = "application/json; charset=utf-8"
IMMUTABLE = "public, max-age=31536000, immutable"

APP_DIR = (os.environ.get("ADAPTER_UI_APP_DIR", "") or "").strip()


def _read(app_dir, name):
    with open(os.path.join(app_dir, name), "rb") as handle:
        return handle.read()


def serve(app_dir, path):
    """(status, body, content type, cache control) of an app path. Errors carry
    no body: the bootloader tells only "not there" (404) from "not ready" (503)."""
    if not app_dir or not path.startswith(PREFIX):
        return 404, None, None, None
    rest = path.split("?", 1)[0][len(PREFIX):].rstrip("/")
    if rest != "manifest" and not rest.startswith("bundle/"):
        return 404, None, None, None
    try:
        manifest_bytes = _read(app_dir, "manifest.json")
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        expected = (manifest.get("bundle") or {}).get("sha256") if isinstance(manifest, dict) else None
    except (OSError, ValueError, AttributeError):
        return 503, None, None, None
    if not isinstance(expected, str) or not SHA256_RE.match(expected):
        return 503, None, None, None
    if rest == "manifest":
        return 200, manifest_bytes, JSON, "no-store"
    digest = rest[len("bundle/"):]
    if not SHA256_RE.match(digest) or digest != expected:
        return 404, None, None, None
    try:
        body = _read(app_dir, "bundle.json")
    except OSError:
        return 503, None, None, None
    if hashlib.sha256(body).hexdigest() != expected:
        # Half-installed (the manifest is written last) or tampered with.
        return 503, None, None, None
    return 200, body, JSON, IMMUTABLE
