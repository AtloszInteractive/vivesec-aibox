"""Virus definitions on an administrator's request (Y1): the root side on the Spark host.

    python3 clamav_defs.py request    act on the request an administration page wrote
    python3 clamav_defs.py publish    write the state (and whether downloads are allowed) to every page
    python3 clamav_defs.py status     print the state

The adapter never touches the scanner's database. On its administration page an
administrator either asks for a download (freshclam in a throwaway container of
the clamav image; MATRIX_CLAMAV_ONLINE, default on, at most once an hour: every
download fetches the whole signed .cvd files) or uploads .cvd files brought from
elsewhere: the adapter writes them into /data/updates/clamav-upload/ and the
request into /data/updates/clamav-request.json, and a systemd path unit runs
`request` (independent of MATRIX_UPDATE: definitions age whether or not releases
come from a channel).

Everything in that folder comes from the adapter container and is treated as
hostile: only regular files of the three known names are copied, without
following links, at most FILE_MAX bytes each, into a root-only folder, and the
folder is emptied. clamav_deploy.py then installs them as `update-defs` does: the
ClamAV signature and that each file is the database its name says (sigtool and
tar in a throwaway container without network), never an older version, reload
of clamd, EICAR, the previous files back when anything fails. The result goes to
clamav-state.json in every instance's folder (no local paths). The updater's lock
is held: no definitions change while a release is installed.
"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import updater
from updater import HARDENED, MAIN_INSTANCE, REQUEST_USER, SharedFolder, UpdateError

REQUEST = "clamav-request.json"
STATE = "clamav-state.json"
UPLOAD = "clamav-upload"
NAMES = ("main.cvd", "daily.cvd", "bytecode.cvd")
# main.cvd is about 90 MB; the adapter's own limit is the same.
FILE_MAX = 256 * 1024 * 1024
DOWNLOAD_EVERY_SECONDS = 3600
ACTIONS = ("download", "upload")
IMAGE = "vivesec-clamav:latest"
DEPLOY = Path(__file__).resolve().parents[1] / "scripts" / "jetson" / "standalone" / "clamav_deploy.py"


def online_allowed(values):
    """MATRIX_CLAMAV_ONLINE: on (default) | off; anything else -> off."""
    return (values.get("MATRIX_CLAMAV_ONLINE") or "on").strip().lower() == "on"


def clamav_env(values, image_exists):
    """clamav_deploy.py's settings as spark_install.py phase_clamav sets them."""
    return {"AIBOX_CLAMAV_PORT": (values.get("MATRIX_CLAMAV_PORT") or "3310").strip(),
            "AIBOX_CLAMAV_DB_DIR": str(updater.ROOT / "clamav"),
            "AIBOX_CLAMAV_IMAGE": IMAGE if image_exists(IMAGE) else "clamav/clamav-debian:1.4"}


def docker_has(ref):
    return subprocess.run(["docker", "image", "inspect", ref], capture_output=True).returncode == 0


def load_deploy():
    spec = importlib.util.spec_from_file_location("clamav_deploy", DEPLOY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_request(raw):
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        request = None
    request = request if isinstance(request, dict) else {}
    by = request.get("by")
    return {"action": request.get("action") if request.get("action") in ACTIONS else None,
            "by": by if isinstance(by, str) and REQUEST_USER.match(by) else None}


def take_requests(settings):
    """Every page's request, removed: [(mtime, instance, raw)], the oldest first."""
    found, problems = [], []
    for name, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                taken = shared.take(REQUEST)
        except (OSError, UpdateError) as e:
            problems.append("%s: %s" % (name, e))
            continue
        if taken is not None:
            found.append((taken[1], name, taken[0]))
    found.sort(key=lambda item: (item[0], item[1] != MAIN_INSTANCE))
    return found, problems


def _copy_fd(fd, target, limit):
    out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    total = 0
    try:
        while True:
            block = os.read(fd, 1 << 20)
            if not block:
                return
            total += len(block)
            if total > limit:
                raise UpdateError("%s grew beyond %d bytes" % (target.name, limit))
            os.write(out, block)
    finally:
        os.close(out)


def copy_uploads(folder, target, limit=FILE_MAX):
    """The uploaded .cvd files of a page's folder, copied into `target` (root only): regular files
    of the known names, `limit` bytes each at most. Returns (copied, refused) names."""
    copied, refused = [], []
    with SharedFolder(folder) as shared:
        if not HARDENED:
            base = shared.path / UPLOAD
            if base.is_symlink() or not base.is_dir():
                return copied, refused
            for name in NAMES:
                path = base / name
                if not path.exists() and not path.is_symlink():
                    continue
                if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
                    refused.append(name)
                    continue
                with open(path, "rb") as handle:
                    _copy_fd(handle.fileno(), Path(target) / name, limit)
                copied.append(name)
            return copied, refused
        try:
            dfd = os.open(UPLOAD, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=shared.fd)
        except FileNotFoundError:
            return copied, refused
        except OSError as e:
            raise UpdateError("%s is not a plain folder: %s" % (UPLOAD, e))
        try:
            for name in NAMES:
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
                except FileNotFoundError:
                    continue
                except OSError:  # a link (ELOOP) or worse
                    refused.append(name)
                    continue
                try:
                    info = os.fstat(fd)
                    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                        refused.append(name)
                        continue
                    _copy_fd(fd, Path(target) / name, limit)
                    copied.append(name)
                finally:
                    os.close(fd)
        finally:
            os.close(dfd)
    return copied, refused


def clear_uploads(folder):
    """Empty a page's upload folder (what can be unlinked; nothing is followed)."""
    try:
        with SharedFolder(folder) as shared:
            if not HARDENED:
                base = shared.path / UPLOAD
                if base.is_dir() and not base.is_symlink():
                    for entry in base.iterdir():
                        if entry.is_symlink() or entry.is_file():
                            entry.unlink()
                return
            try:
                dfd = os.open(UPLOAD, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=shared.fd)
            except OSError:
                return
            try:
                for entry in os.listdir(dfd):
                    try:
                        os.unlink(entry, dir_fd=dfd)
                    except OSError:
                        pass
            finally:
                os.close(dfd)
    except (OSError, UpdateError) as e:
        print("clamav-defs: the upload folder was not emptied: %s" % e, file=sys.stderr)


def state_path(settings):
    return settings.state_dir / STATE


def read_state(settings):
    try:
        state = json.loads(state_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    return state if isinstance(state, dict) else {}


def save_state(settings, state, values):
    state = dict(state, format=1, online=online_allowed(values), download_every_seconds=DOWNLOAD_EVERY_SECONDS)
    updater.write_json(state_path(settings), state, 0o600)
    for name, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                shared.write(STATE, state)
        except (OSError, UpdateError) as e:
            print("clamav-defs: the state was not written for %s: %s" % (name, e), file=sys.stderr)
    return state


def _epoch(value):
    try:
        return dt.datetime.fromisoformat(value).timestamp() if isinstance(value, str) else None
    except ValueError:
        return None


def fresh_dir(path):
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, mode=0o700)
    os.chmod(path, 0o700)
    return path


def handle_request(settings, values, deploy=None, image_exists=docker_has, clock=time.time):
    with updater.locked(settings, wait=False) as acquired:
        return _handle_request(settings, values, acquired, deploy, image_exists, clock)


def _handle_request(settings, values, acquired, deploy, image_exists, clock):
    state = read_state(settings)
    requests, problems = take_requests(settings)
    if not requests:
        if problems:
            state.update({"status": "failed", "error": "unreadable_request", "detail": "; ".join(problems)[:300]})
            return save_state(settings, state, values)
        return state
    _, instance, raw = requests[0]
    for _, name, _ in requests[1:]:
        print("clamav-defs: the request of %s was dropped (the one of %s came first)" % (name, instance), flush=True)
    request = parse_request(raw)
    action = request["action"]
    state.update({"status": "running", "action": action, "by": request["by"], "instance": instance,
                  "at": updater.utcnow(), "finished_at": None, "error": None, "detail": None})

    def finish(status, error=None, detail=None, **extra):
        state.update(extra, status=status, error=error, detail=(detail or "")[:300] or None,
                     finished_at=updater.utcnow())
        print("clamav-defs: %s %s %s" % (action, status, error or ""), flush=True)
        return save_state(settings, state, values)

    if not acquired:
        # An installation runs (it redeploys the scanner): the uploaded files stay for another try.
        return finish("failed", "busy")
    if action is None:
        return finish("failed", "unknown_request")
    if action == "download" and not online_allowed(values):
        return finish("failed", "online_off")
    if action == "download":
        last = _epoch(state.get("last_download_at"))
        if last is not None and 0 <= clock() - last < DOWNLOAD_EVERY_SECONDS:
            return finish("failed", "downloaded_recently")
    save_state(settings, state, values)
    work = settings.state_dir / "clamav" / action
    try:
        fresh_dir(work)
        deploy = deploy or load_deploy()
        config = deploy.settings(clamav_env(values, image_exists))
        hide = lambda text: str(text).replace(str(work), "<%s>" % action)  # noqa: E731
        if action == "download":
            state["last_download_at"] = updater.utcnow()
            try:
                deploy.fetch_defs(str(work), config=config)
            except (SystemExit, RuntimeError, OSError) as e:
                return finish("failed", "download_failed", hide(e))
        else:
            folder = dict(settings.share_dirs()).get(instance)
            try:
                copied, refused = copy_uploads(folder, work) if folder else ([], [])
            finally:
                if folder:
                    clear_uploads(folder)
            if refused:
                return finish("failed", "upload_refused", ", ".join(refused))
            if not copied:
                return finish("failed", "no_upload")
        try:
            result = deploy.update_defs(str(work), config=config)
        except SystemExit as e:
            return finish("failed", "refused", hide(e))
        except (RuntimeError, OSError) as e:
            return finish("failed", "install_failed", hide(e))
        return finish(result["result"], files=result["files"], clamd=result.get("clamd"))
    except (UpdateError, OSError, SystemExit) as e:
        return finish("failed", "install_failed", str(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Virus definitions on an administrator's request")
    parser.add_argument("command", choices=("request", "publish", "status"))
    args = parser.parse_args(argv)
    text = updater.CONF_FILE.read_text(encoding="utf-8") if updater.CONF_FILE.is_file() else ""
    values = updater.parse_conf(text)
    settings = updater.Settings(values)
    if args.command != "status" and os.geteuid() != 0:
        print("run as root", file=sys.stderr)
        return 1
    if args.command == "request":
        state = handle_request(settings, values)
    elif args.command == "publish":
        state = save_state(settings, read_state(settings), values)
    else:
        state = read_state(settings)
    print(json.dumps(state, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
