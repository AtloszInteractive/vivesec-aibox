#!/usr/bin/env python3
"""Import pinned Hugging Face model snapshots into the build Spark's vLLM store."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import spark_install as si
import vllm_models as vm


def excluded(path, model):
    return path == ".cache" or path.startswith(".cache/") or any(
        path == prefix.rstrip("/") or path.startswith(prefix) for prefix in model["exclude"])


def tree(model):
    """List the entire immutable revision, following Hugging Face pagination over HTTPS."""
    url = "https://huggingface.co/api/models/%s/tree/%s?recursive=true&expand=true&limit=50" % (
        model["repo"], model["revision"])
    opener = urllib.request.build_opener(si.HttpsOnlyRedirect())
    files = {}
    visited = set()
    while url:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != "huggingface.co" or url in visited:
            raise si.InstallError("invalid Hugging Face tree pagination URL")
        visited.add(url)
        with opener.open(url, timeout=si.MODEL_DOWNLOAD_TIMEOUT) as response:
            data = json.loads(response.read(16 * 1024 * 1024 + 1))
            link = response.headers.get("Link", "")
        if not isinstance(data, list):
            raise si.InstallError("invalid Hugging Face tree response")
        for item in data:
            if item.get("type") != "file" or excluded(item.get("path", ""), model):
                continue
            name = item.get("path")
            if not isinstance(name, str) or name in files:
                raise si.InstallError("invalid or duplicate Hugging Face tree path")
            files[name] = item
        match = re.search(r'<([^>]+)>\s*;\s*rel="?next"?', link)
        url = urllib.parse.urljoin(url, match.group(1)) if match else None
    return files


def local_files(folder, model):
    result = {}
    if folder.is_symlink() or not folder.is_dir():
        raise si.InstallError("model source must be a directory, not a symlink")
    for base, dirs, names in os.walk(folder, followlinks=False):
        parent = Path(base)
        for name in list(dirs):
            path = parent / name
            rel = path.relative_to(folder).as_posix()
            if excluded(rel, model):
                dirs.remove(name)
            elif path.is_symlink():
                raise si.InstallError("model source contains a symlink: %s" % rel)
        for name in names:
            path = parent / name
            rel = path.relative_to(folder).as_posix()
            if excluded(rel, model):
                continue
            if path.is_symlink() or not path.is_file():
                raise si.InstallError("model source is not a regular file: %s" % rel)
            result[rel] = path
    if "config.json" not in result:
        raise si.InstallError("model source has no config.json")
    return result


def file_hashes(path):
    size = path.stat().st_size
    sha256 = hashlib.sha256()
    git = hashlib.sha1(("blob %d\0" % size).encode("ascii"))
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            sha256.update(block)
            git.update(block)
    return size, sha256.hexdigest(), git.hexdigest()


def add(served, folder, offline=False, root=None):
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        raise si.InstallError("run as root so model blobs are owned by root")
    if served not in vm.MODELS:
        raise si.InstallError("unknown vLLM model %r" % served)
    model = vm.MODELS[served]
    folder = Path(folder)
    local = local_files(folder, model)
    if offline:
        print("WARNING: --offline trusts the local snapshot; its revision was NOT checked against Hugging Face", flush=True)
        remote = None
    else:
        remote = tree(model)
        if set(remote) != set(local):
            raise si.InstallError("model snapshot differs from Hugging Face: missing=%s extra=%s" % (
                sorted(set(remote) - set(local)), sorted(set(local) - set(remote))))
    root = Path(root or vm.VLLM_DIR)
    rows = []
    for name in sorted(local):
        path = local[name]
        size, digest, git_digest = file_hashes(path)
        if remote is not None:
            item = remote[name]
            lfs = item.get("lfs") or {}
            expected = str(lfs.get("oid") or "").removeprefix("sha256:")
            if item.get("size") != size or (expected != digest if lfs else item.get("oid") != git_digest):
                raise si.InstallError("model file differs from Hugging Face revision: %s" % name)
        rows.append({"path": name, "digest": "sha256:" + digest, "size": size})
    config = next(row for row in rows if row["path"] == "config.json")
    manifest = json.dumps({"schemaVersion": 2, "config": config,
                           "layers": [row for row in rows if row is not config]},
                          sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    try:
        vm.entries(manifest)
    except ValueError as exc:
        raise si.InstallError(str(exc)) from exc
    if root.is_symlink() or (root / "blobs").is_symlink() or (root / "manifests").is_symlink():
        raise si.InstallError("vLLM model store must not contain directory symlinks")
    (root / "blobs").mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    missing = {}
    for row in rows:
        dest = root / "blobs" / row["digest"].replace(":", "-")
        if dest.is_symlink():
            raise si.InstallError("model blob is a symlink: %s" % dest)
        if not dest.is_file() or dest.stat().st_size != row["size"] or si.file_sha256(dest) != row["digest"][7:]:
            missing[row["digest"]] = row
    need = sum(row["size"] for row in missing.values())
    if shutil.disk_usage(root).free < need:
        raise si.InstallError("not enough disk space for the vLLM model")
    for digest, row in missing.items():
        dest = root / "blobs" / digest.replace(":", "-")
        part = dest.with_name("." + dest.name + ".part")
        if part.is_symlink():
            raise si.InstallError("model staging file is a symlink: %s" % part)
        shutil.copyfile(local[row["path"]], part)
        if part.stat().st_size != row["size"] or si.file_sha256(part) != digest[7:]:
            part.unlink(missing_ok=True)
            raise si.InstallError("model source changed while copying: %s" % row["path"])
        os.chmod(part, 0o444)
        os.replace(part, dest)
    for row in rows:
        blob = root / "blobs" / row["digest"].replace(":", "-")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(blob, 0, 0)
        os.chmod(blob, 0o444)
    path = root / "manifests" / si.model_manifest(vm.pin_name(model))
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name("." + path.name + ".part")
    part.write_bytes(manifest)
    os.replace(part, path)
    print("MODEL_IMPORTED %s %s" % (served, vm.pin_name(model)), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add_cmd = sub.add_parser("add")
    add_cmd.add_argument("served", choices=sorted(vm.MODELS))
    add_cmd.add_argument("folder")
    add_cmd.add_argument("--offline", action="store_true")
    sub.add_parser("list")
    args = parser.parse_args(argv)
    try:
        if args.command == "add":
            add(args.served, args.folder, args.offline)
        else:
            for name, model in vm.MODELS.items():
                try:
                    si.model_pin(vm.VLLM_DIR, vm.pin_name(model))
                    state = "present"
                except si.InstallError:
                    state = "missing"
                print("%s %s %s" % (name, vm.pin_name(model), state))
    except (OSError, ValueError, si.InstallError) as exc:
        print("ERROR %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
