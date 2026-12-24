#!/usr/bin/env python3
"""The models of the stick's release kit onto the stick (models/), so every box installs them from
the stick instead of downloading them again.

    python3 usb_models.py [--kit aibox-kit-<version>.tgz] [--out DIR] [--source registry|URL] [--check]

--kit   the release kit whose pinned models are needed (default: the one aibox-kit-*.tgz next to this script)
--out   the stick's shared model folder (default: models/ next to this script)
--source where they come from (MATRIX_MODEL_SOURCE; default: registry for the pinned model)
--check only tell whether the folder holds them all (exit 0) or not (exit 1)

aibox-usb.sh install runs it on the box when the stick lacks a model. It runs on Windows too: put the
stick's files on a PC, run `python usb_models.py`, then copy models/ to the other sticks.
Every blob is checked by its sha256 after the download, the manifest is written last, and an interrupted
run continues where it stopped. The installer checks every file against the signed kit again before
the model server sees it. The stick must be exFAT or ext4: a model file can be larger than FAT32's 4 GB limit.
Stdlib only; it uses the download code of the kit's own installer (spark_install.py).
"""
import argparse
import ctypes
import json
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
INSTALLER = ("src/scripts/spark/spark_install.py", "src/scripts/spark/firewall_lan.py",
             "src/scripts/spark/vllm_models.py")
FAT_LIMIT = (4 << 30) - 1
SAVED = {}


def say(message):
    print(message, flush=True)


def the_kit(kit):
    if kit:
        return Path(kit)
    kits = sorted(HERE.glob("aibox-kit-*.tgz"))
    if len(kits) != 1:
        raise SystemExit("ERROR: exactly one aibox-kit-<version>.tgz must be next to this script (or: --kit)")
    return kits[0]


def load_installer(kit, scratch):
    """KIT.json and the kit's spark_install module (its model pins and its download code)."""
    try:
        with tarfile.open(kit, "r:gz") as archive:
            info = json.load(archive.extractfile("KIT.json"))
            for name in INSTALLER:
                try:
                    member = archive.extractfile(name)
                except KeyError:
                    if name.endswith("vllm_models.py"):
                        continue  # Older kits have no vLLM code.
                    raise
                target = Path(scratch) / Path(name).name
                target.write_bytes(member.read())
    except (OSError, KeyError, ValueError, tarfile.TarError, AttributeError) as e:
        raise SystemExit("ERROR: %s is not a release kit: %s" % (kit, e))
    sys.path.insert(0, str(scratch))
    for name in ("spark_install", "firewall_lan", "vllm_models"):
        SAVED[name] = sys.modules.pop(name, None)
    import spark_install
    return info, spark_install


def file_system(path):
    """The file system type of the folder (lower case), "" when unknown."""
    path = os.path.abspath(path)
    if os.name == "nt":
        name = ctypes.create_unicode_buffer(64)
        root = os.path.splitdrive(path)[0] + "\\"
        ok = ctypes.windll.kernel32.GetVolumeInformationW(root, None, 0, None, None, None, name, len(name))
        return name.value.lower() if ok else ""
    best, kind = "", ""
    try:
        with open("/proc/mounts", encoding="utf-8") as mounts:
            for line in mounts:
                fields = line.split()
                if len(fields) > 2:
                    point = fields[1].replace("\\040", " ")
                    if (path == point or path.startswith(point.rstrip("/") + "/")) and len(point) > len(best):
                        best, kind = point, fields[2].lower()
    except OSError:
        return ""
    return kind


def missing_blobs(si, pin, out, data):
    """[(blob, size)] the folder lacks for a pin (a blob of the right size is held)."""
    def held(blob, size):
        path = out / "blobs" / blob
        return (not path.is_symlink() and path.is_file() and path.stat().st_size == size
                and (not pin["manifest"].startswith("huggingface.co/") or si.file_sha256(path) == blob[7:]))
    return [(blob, size) for blob, size in si.manifest_blobs(data) if not held(blob, size)]


def fill(si, pins, out, source):
    """Download what the folder lacks of the pins. Returns the bytes downloaded."""
    plans = []
    for pin in pins:
        if si.model_in_place(out, pin):
            say("MODEL_ON_STICK %s" % pin["name"])
            continue
        data = si.pinned_manifest(pin, source)
        plans.append((pin, data, missing_blobs(si, pin, out, data)))
    if not plans:
        return 0
    (out / "blobs").mkdir(parents=True, exist_ok=True)
    biggest = max((size for _, _, blobs in plans for _, size in blobs), default=0)
    if biggest > FAT_LIMIT and file_system(out) in ("vfat", "fat", "fat32", "msdos"):
        raise si.InstallError("%s is FAT32, which takes no file over 4 GB (this model has a %d GB one): "
                              "format the stick exFAT or ext4" % (out, biggest >> 30))
    blob_dir = out / "blobs"
    partial = sum((blob_dir / ("." + blob + ".download")).stat().st_size for _, _, blobs in plans
                  for blob, _ in blobs if (blob_dir / ("." + blob + ".download")).is_file())
    need = sum(size for _, _, blobs in plans for _, size in blobs) - partial
    free = shutil.disk_usage(out).free
    if need > free:
        raise si.InstallError("%s has %d GB free, the models need %d GB more" % (out, free >> 30, need >> 30))
    fetched = 0
    for pin, data, blobs in plans:
        for blob, size in blobs:
            digest = blob.split("-", 1)[1]
            part = blob_dir / ("." + blob + ".download")
            if pin["manifest"].startswith("huggingface.co/") and part.is_symlink():
                raise si.InstallError("model download staging file is a symlink: %s" % part)
            say("MODEL_DOWNLOAD %s %s (%d MB) to %s" % (pin["name"], blob[:19], size >> 20, out))
            if hasattr(si, "model_blob_url"):
                url = si.model_blob_url(pin, source, data, blob)
            else:
                url = si.model_urls(pin, source)[1] + digest
            if pin["manifest"].startswith("huggingface.co/") and source == "registry":
                si.download_blob(url, part, size, si.download_progress(pin["name"], size), https_only=True)
            else:
                si.download_blob(url, part, size, si.download_progress(pin["name"], size))
            if si.file_sha256(part) != digest:
                part.unlink()
                raise si.InstallError("%s: blob %s is damaged (sha256); run again to download it anew"
                                      % (pin["name"], blob))
            os.replace(part, blob_dir / blob)
            fetched += size
        # The manifest last: a folder with it holds the whole model.
        path = out / "manifests" / pin["manifest"]
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name("." + path.name + ".part")
        part.write_bytes(data)
        os.replace(part, path)
        if not si.model_in_place(out, pin):
            raise si.InstallError("%s is not complete in %s after the download" % (pin["name"], out))
        say("MODEL_ON_STICK %s (%d MB downloaded)" % (pin["name"], sum(size for _, size in blobs) >> 20))
    return fetched


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kit", default="")
    parser.add_argument("--out", default=str(HERE / "models"))
    parser.add_argument("--source", default="registry")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    kit = the_kit(args.kit)
    out = Path(args.out)
    with tempfile.TemporaryDirectory(prefix="usb-models-") as scratch:
        info, si = load_installer(kit, scratch)
        try:
            pins = si.kit_models(info)
            if not pins:
                say("MODELS_NONE: %s pins no models" % kit.name)
                return 0
            missing = [pin["name"] for pin in pins if not si.model_in_place(out, pin)]
            if args.check:
                say("MODELS_MISSING %s" % ", ".join(missing) if missing else "MODELS_COMPLETE %s" % out)
                return 1 if missing else 0
            if args.source == "off":
                if missing:
                    raise si.InstallError("MATRIX_MODEL_SOURCE=off: %s cannot be downloaded" % ", ".join(missing))
                say("MODELS_COMPLETE %s" % out)
                return 0
            out.mkdir(parents=True, exist_ok=True)
            with si.connections_in_turn():
                fetched = fill(si, pins, out, args.source)
        except si.InstallError as e:
            say("MODELS_STICK_FAILED %s" % e)
            return 1
        except OSError as e:
            say("MODELS_STICK_FAILED %s: %s" % (out, e))
            return 1
        finally:
            sys.path.remove(str(scratch))
            for name, module in SAVED.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
    say("MODELS_COMPLETE %s (%s; %d MB downloaded)" % (out, ", ".join(pin["name"] for pin in pins), fetched >> 20))
    return 0


if __name__ == "__main__":
    sys.exit(main())
