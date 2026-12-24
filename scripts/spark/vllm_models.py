"""Pinned Hugging Face model identities and the vLLM model store."""
import hashlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path, PurePosixPath

VLLM_DIR = Path("/var/lib/vivesec-matrix-models")
VLLM_INCOMING = Path("/var/lib/vivesec-matrix-models.incoming")
MODELS = {
    "qwen4:35b-a3b": {"repo": "nvidia/Qwen4-35B-A3B-NVFP4",
                       "revision": "00b1f612ea8c24739c2fc38d010d92ce54349e22", "exclude": ()},
    "bge-m3": {"repo": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181",
               "exclude": ("onnx/", "imgs/")},
}


def pin_name(model):
    return "huggingface.co/%s:%s" % (model["repo"], model["revision"])


def entries(data):
    """Validate all paths before any download or filesystem operation."""
    try:
        obj = json.loads(data)
        if obj["schemaVersion"] != 2 or not isinstance(obj["layers"], list):
            raise ValueError("bad schema")
        rows = [obj["config"]] + obj["layers"]
        paths = set()
        for row in rows:
            path, digest, size = row["path"], row["digest"], row["size"]
            if (not isinstance(path, str) or not path or "\\" in path or "\x00" in path
                    or path.startswith("/") or ":" in path or any(ord(ch) < 32 for ch in path)
                    or any(p in ("", ".", "..") for p in path.split("/"))
                    or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                    or type(size) is not int or size < 0 or path in paths):
                raise ValueError("invalid manifest entry")
            paths.add(path)
        if rows[0]["path"] != "config.json":
            raise ValueError("missing config.json")
        if any("/".join(path.split("/")[:i]) in paths for path in paths
               for i in range(1, len(path.split("/")))):
            raise ValueError("file and directory paths overlap")
        return rows
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("invalid Hugging Face model manifest: %s" % exc) from exc


def model_dir(pin, root=None):
    parts = pin["manifest"].split("/")
    if len(parts) != 4 or parts[0] != "huggingface.co" or not re.fullmatch(r"[0-9a-f]{40}", parts[3]):
        raise ValueError("invalid Hugging Face model identity")
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", x) for x in parts[1:3]):
        raise ValueError("invalid Hugging Face model identity")
    return Path(root or VLLM_DIR) / "models" / (parts[2] + "-" + parts[3][:12])


class ModelStoreError(Exception):
    """The signed model could not be safely materialized."""


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_pin(pin):
    try:
        model_dir(pin)
        host, org, repo, revision = pin["manifest"].split("/")
        if pin["name"] != "%s/%s/%s:%s" % (host, org, repo, revision):
            raise ValueError("model name and manifest do not match")
        text = pin["manifest_json"]
        if (not isinstance(text, str) or not re.fullmatch(r"[0-9a-f]{64}", pin["sha256"])
                or hashlib.sha256(text.encode("utf-8")).hexdigest() != pin["sha256"]):
            raise ValueError("model manifest does not match the release pin")
        rows = entries(text)
        if type(pin["bytes"]) is not int or sum(row["size"] for row in rows) != pin["bytes"]:
            raise ValueError("model manifest size does not match the release pin")
    except (ValueError, TypeError, KeyError) as exc:
        raise ModelStoreError(str(exc)) from exc


def materialize(pin, root=None):
    try:
        return _materialize(pin, root)
    except ModelStoreError:
        raise
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ModelStoreError(str(exc)) from exc


def _materialize(pin, root=None):
    """Create the exact read-only model tree after checking every blob against the pin."""
    root = Path(root or VLLM_DIR)
    validate_pin(pin)
    manifest = root / "manifests" / pin["manifest"]
    if manifest.is_symlink() or not manifest.is_file():
        raise ModelStoreError("model manifest is missing or is a symlink")
    data = manifest.read_bytes()
    if file_sha256(manifest) != pin["sha256"]:
        raise ModelStoreError("model manifest does not match the release pin")
    try:
        rows = entries(data)
        dest = model_dir(pin, root)
    except ValueError as exc:
        raise ModelStoreError(str(exc)) from exc
    files = {r["path"]: r for r in rows}
    for row in rows:
        blob = root / "blobs" / row["digest"].replace(":", "-")
        if blob.is_symlink() or not blob.is_file() or blob.stat().st_size != row["size"] or file_sha256(blob) != row["digest"][7:]:
            raise ModelStoreError("missing or damaged model blob %s" % blob)
        os.chmod(blob, 0o444)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(blob, 0, 0)
        if hasattr(os, "geteuid") and blob.stat().st_uid != 0:
            raise ModelStoreError("model blob is not owned by root: %s" % blob)
    if dest.exists() or dest.is_symlink():
        if dest.is_symlink() or not dest.is_dir():
            raise ModelStoreError("invalid model directory %s" % dest)
        actual = set()
        directories = [dest]
        allowed_dirs = {"/".join(name.split("/")[:i]) for name in files
                        for i in range(1, len(name.split("/")))}
        for path in dest.rglob("*"):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ModelStoreError("invalid model path %s" % path)
            relative = path.relative_to(dest).as_posix()
            if path.is_dir():
                if relative not in allowed_dirs:
                    raise ModelStoreError("model directory contains an unpinned directory: %s" % path)
                directories.append(path)
            if path.is_file():
                actual.add(relative)
        if actual != set(files):
            raise ModelStoreError("model directory contains missing or unpinned files: %s" % dest)
        for directory in directories:
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                os.chown(directory, 0, 0)
            if hasattr(os, "geteuid") and directory.stat().st_uid != 0:
                raise ModelStoreError("model directory is not owned by root: %s" % directory)
            os.chmod(directory, 0o700)
        for name, row in files.items():
            path = dest.joinpath(*PurePosixPath(name).parts)
            blob = root / "blobs" / row["digest"].replace(":", "-")
            if path.stat().st_size != row["size"] or (not os.path.samefile(path, blob) and file_sha256(path) != row["digest"][7:]):
                raise ModelStoreError("model file differs from its pin: %s" % path)
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                os.chown(path, 0, 0)
            if hasattr(os, "geteuid") and path.stat().st_uid != 0:
                raise ModelStoreError("model file is not owned by root: %s" % path)
            os.chmod(path, 0o444)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.with_name("." + dest.name + "." + secrets.token_hex(8))
    staging.mkdir(mode=0o700)
    try:
        for name, row in files.items():
            path = staging.joinpath(*PurePosixPath(name).parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            os.link(root / "blobs" / row["digest"].replace(":", "-"), path)
        os.rename(staging, dest)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return dest
