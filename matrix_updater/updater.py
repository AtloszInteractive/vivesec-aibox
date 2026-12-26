"""Matrix AI update client on the Spark host (E07 M4).

    python3 updater.py check      refresh the signed metadata, download a newer release
    python3 updater.py request    act on the administrator's request (install / roll back /
                                  check now: starts the check unit instead of waiting for the timer)
    python3 updater.py status     print the state
    python3 updater.py bootstrap [--offline DIR] [--log FILE] KIT
                                  first installation from a release kit (USB stick); --offline:
                                  the stick's signed metadata and images instead of the channel

`check` runs from a systemd timer. It trusts only the root metadata of the
installed kit (TUF): a release is offered when the channel names a newer
version than the installed one and the installed one is at least the release's
`min_from`. Images the box already has are not downloaded again; the models the
release kit pins (own Ollama) are downloaded with them, by the installed installer,
and the release is offered only once everything is on the box. Nothing is
installed until an administrator approves it in the web UI: the adapter writes
`/data/updates/request.json`, a systemd path unit runs `request`. Every instance's
adapter (the Matrix, and e.g. the Office AI) has its own such folder in its data
folder (instances/<id>/adapter/updates); one request is acted on at a time, and
requests written meanwhile (on another instance's page) are dropped, not queued.

Installing: the downloaded files are hashed again, the data is copied aside
when the release says its format changes (`compat.snapshot`), the images are
loaded, the new kit replaces the old one (kept as .prev) and its installer runs
every phase from the prebuilt images. When that fails, the previous kit and
images come back and the previous installer runs; the data copy is put back
only when the administrator asks for it (what was written since is lost).

One release updates the whole machine: the installer recreates every instance
(MATRIX_INSTANCES: the Matrix and e.g. the Office AI) and the shared services,
and when any of them fails, all go back together. The data copy holds the
shared services' folders and each instance's adapter and rag folders
(instances/<id>/{adapter,rag}); an instance's secrets and entitlements stay as
they are.

The state goes to STATE_DIR/state.json and, without local paths, to every
adapter's data directory (`/data/updates/state.json` inside the container) for
the administration pages; `instances` there names the further instances.

Settings come from /etc/vivesec-matrix/matrix.conf:
    MATRIX_UPDATE           on | off (default off; anything else -> off)
    MATRIX_UPDATE_URL       https:// base of the repository (metadata/ and targets/ under it)
    MATRIX_UPDATE_CHANNEL   stable | pilot | labor (default stable; anything else -> off)
    MATRIX_INSTANCES        the further instances, as the installer reads them (a bad
                            name stops an installation before anything is changed)
"""
import argparse
import base64
import binascii
import datetime as dt
import functools
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import product_license

CONF_FILE = Path("/etc/vivesec-matrix/matrix.conf")
ROOT = Path("/var/lib/vivesec-matrix")
STATE_DIR = ROOT / "updater"
SHARE_DIR = ROOT / "adapter" / "updates"
KIT_DIR = Path("/opt/vivesec-matrix-kit")
CHANNELS = ("stable", "pilot", "labor")
VERSION = re.compile(r"^(\d{2})\.(\d{2})\.(\d{1,3})(?:\.(\d{1,4}))?(-dev\b.*)?$")
AGENT_VERSION = "1"
# What a data copy holds (below ROOT), and the containers stopped while it is taken.
# company: the company profile the instances share (spark_install.py prepare_company).
# superagent: ViveFlow's accounts, chats and files; its account names are in auth, so both go together.
DATA_DIRS = ("adapter", "rag", "auth", "graph", "neo4j", "company", "superagent")
# The further instances' data: ROOT/instances/<id>/<dir>, copied to <copy>/instances/<id>/<dir>.
INSTANCES = "instances"
INSTANCE_DATA_DIRS = ("adapter", "rag")
VIDEO_CONTAINER = "vivesec-video"
# ViveFlow: its unit starts the container again whenever it stops, so the unit goes first.
VIVEFLOW_UNIT = "vivesec-matrix-superagent.service"
VIVEFLOW_CONTAINER = "vivesec-superagent"
# The first instance (the Matrix) in a request's record; never a further instance's name.
MAIN_INSTANCE = "main"
# As the installer names them (spark_install.py instance_names).
INSTANCE_ID = re.compile(r"^[a-z][a-z0-9]{1,15}$")
RESERVED_INSTANCE_IDS = ("main", "prev", "all")
INSTALL_TIMEOUT = 4 * 3600  # Each install and rollback gets time for image loads, repeated model hashes and cold starts.
# The own Ollama's models (spark_install.py OLLAMA_DIR) and where a release's models wait until it is installed.
OLLAMA_DIR = Path("/var/lib/vivesec-matrix-ollama")
OLLAMA_INCOMING = Path("/var/lib/vivesec-matrix-ollama.incoming")
VLLM_DIR = Path("/var/lib/vivesec-matrix-models")
VLLM_INCOMING = Path("/var/lib/vivesec-matrix-models.incoming")
VLLM_IMAGE = "vivesec-vllm"
VLLM_IMAGE_BYTES = 28 << 30
# One check downloads models this long (its unit has 3 h); the next check continues where it stopped.
MODELS_TIMEOUT = 150 * 60


class UpdateError(Exception):
    pass


class DownloadPending(UpdateError):
    """A long download stopped on time; the next check continues it (not an error)."""


def utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def version_key(text):
    """Ordering key of YY.MM.N[.B]; a development label of a version sorts before its release."""
    match = VERSION.match(text or "")
    if not match:
        return None
    parts = [int(part) if part is not None else -1 for part in match.groups()[:4]]
    if match.group(5):
        parts[3] = -2
    return tuple(parts)


def parse_conf(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw = line.partition("=")
        try:
            values[key.strip()] = " ".join(shlex.split(raw, comments=True))
        except ValueError:
            continue
    return values


def instance_names(raw):
    """MATRIX_INSTANCES as the installer reads it: names separated by commas or blanks."""
    names = [name for name in re.split(r"[\s,]+", (raw or "").strip()) if name]
    for name in names:
        if not INSTANCE_ID.match(name) or name in RESERVED_INSTANCE_IDS:
            raise UpdateError("MATRIX_INSTANCES: %r is not an instance name" % name)
    if len(set(names)) != len(names):
        raise UpdateError("MATRIX_INSTANCES names an instance twice")
    return names


def containers(instance_ids):
    """What a data copy stops, in this order (and starts in the reverse one): the apps before the services
    they use."""
    def each(service):
        return ["vivesec-%s" % service] + ["vivesec-%s-%s" % (service, name) for name in instance_ids]
    return each("ui") + each("adapter") + ["vivesec-graph"] + each("rag") + ["vivesec-neo4j", "vivesec-auth"]


def pause_viveflow(settings, host):
    """Stop ViveFlow while its data is copied or replaced; whether it was there."""
    if not (settings.root / "superagent").is_dir():
        return False
    host.run(["systemctl", "stop", VIVEFLOW_UNIT], timeout=120)
    host.run(["docker", "stop", "-t", "60", VIVEFLOW_CONTAINER], timeout=120)
    return True


class Settings:
    def __init__(self, values, state_dir=STATE_DIR, share_dir=SHARE_DIR, kit_dir=KIT_DIR, allow_http=False,
                 root=ROOT, ollama_dirs=(OLLAMA_DIR, OLLAMA_INCOMING), vllm_dirs=(VLLM_DIR, VLLM_INCOMING),
                 license_path=Path("/etc/vivesec-matrix/license.json"), keys_path=None):
        mode = values.get("MATRIX_LICENSE", "off").strip().lower()
        self.license_required = mode not in ("", "off")
        self.license_path = Path(license_path)
        self.keys_path = Path(keys_path) if keys_path else Path(kit_dir) / "src" / "matrix_updater" / "license_keys.json"
        self.enabled = values.get("MATRIX_UPDATE", "off").strip().lower() == "on"
        self.channel = values.get("MATRIX_UPDATE_CHANNEL", "stable").strip().lower()
        self.url = values.get("MATRIX_UPDATE_URL", "").strip().rstrip("/")
        self.instances_raw = values.get("MATRIX_INSTANCES", "")
        # Only the own Ollama takes a release's models (spark_install.py, MATRIX_OLLAMA).
        self.ollama_own = values.get("MATRIX_OLLAMA", "shared").strip().lower() == "own"
        self.ollama_dirs = tuple(Path(path) for path in ollama_dirs)
        self.vllm_dirs = tuple(Path(path) for path in vllm_dirs)
        self.problem = None
        scheme = "https?" if allow_http else "https"
        if self.channel not in CHANNELS:
            self.problem = "unknown MATRIX_UPDATE_CHANNEL %r" % self.channel
        elif self.enabled and not re.match(r"^%s://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$" % scheme, self.url):
            # http:// only in the tests: the metadata is signed, but a plain-text
            # channel would still show every box's checks to the network.
            self.problem = "MATRIX_UPDATE_URL must be an https:// URL"
        if self.problem:
            self.enabled = False
        self.state_dir = Path(state_dir)
        self.share_dir = Path(share_dir) if share_dir else None
        self.kit_dir = Path(kit_dir)
        self.root = Path(root)

    def instance_ids(self):
        """The further instances; UpdateError when matrix.conf names one badly (the installer would stop)."""
        return instance_names(self.instances_raw)

    def share_dirs(self):
        """(instance, folder) of every adapter's shared folder: the Matrix's, then each further instance's
        `updates` in its own adapter data folder (instances/<id>/adapter, its /data). An instance whose
        data folder is not there yet, or a bad MATRIX_INSTANCES, leaves only the Matrix's."""
        if self.share_dir is None:
            return []
        dirs = [(MAIN_INSTANCE, self.share_dir)]
        try:
            ids = self.instance_ids()
        except UpdateError:
            ids = []
        for name in ids:
            data = self.root / INSTANCES / name / "adapter"
            if data.is_dir() and not data.is_symlink():
                dirs.append((name, data / "updates"))
        return dirs

    @classmethod
    def load(cls):
        text = CONF_FILE.read_text(encoding="utf-8") if CONF_FILE.is_file() else ""
        return cls(parse_conf(text))


def installed_version(kit_dir):
    try:
        label = json.loads((Path(kit_dir) / "KIT.json").read_text(encoding="utf-8")).get("label", "")
    except (OSError, ValueError):
        return None
    return label or None


def box_id(state_dir):
    """A random identifier of this box for the update host's access log (no customer data)."""
    path = Path(state_dir) / "box-id"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("mx-" + secrets.token_hex(8) + "\n")
    return path.read_text().strip()


def docker_image_id(ref):
    result = subprocess.run(("docker", "image", "inspect", "-f", "{{.Id}}", ref), capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def release_tag(image):
    """The tag a loaded release image gets. A release names an image by its config digest, which
    is its id only in Docker's classic image store; the containerd image store (a fresh Docker
    29 install) names it by its manifest digest. spark_install.py finds the image by this tag too."""
    return "%s:id-%s" % (image["name"], image["id"].split(":", 1)[1])


def image_on_box(image_id, image):
    """Whether the release image is on the box; `image_id` resolves a docker reference."""
    return image_id(image["id"]) == image["id"] or image_id(release_tag(image)) is not None


def docker_has_image(image):
    return image_on_box(docker_image_id, image)


def loaded_ids(output, image_id):
    """The ids of the images a `docker load` output names."""
    ids = []
    for line in output.splitlines():
        if line.startswith("Loaded image ID: "):
            ids.append(line.split(": ", 1)[1].strip())
        elif line.startswith("Loaded image: "):
            ids.append(image_id(line.split(": ", 1)[1].strip()))
    return list(dict.fromkeys(i for i in ids if i))


def load_image(host, image, path):
    """docker load of a release image file (TUF checked it). In the classic image store the image
    must come back with the id the release names. The containerd store gives it another id, so
    there the one image the file brought is taken as the release's. Either way it gets release_tag()."""
    print("loading %s" % image["name"], flush=True)
    loaded = host.load(path)
    if loaded is None:
        raise UpdateError("docker load of %s failed" % image["name"])
    if image["id"] in loaded:
        local = image["id"]
    elif len(loaded) == 1 and host.containerd_store():
        local = loaded[0]
    else:
        raise UpdateError("image %s did not load (expected %s, loaded %s)"
                          % (image["name"], image["id"][:19], ", ".join(i[:19] for i in loaded) or "nothing"))
    if host.run(["docker", "tag", local, release_tag(image)], timeout=60):
        raise UpdateError("tagging image %s failed" % image["name"])


def write_json(path, data, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(temp, path)


def read_state(settings):
    try:
        return json.loads((settings.state_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"format": 1, "status": "never"}


# The shared folder lies in the adapter's data directory, which the adapter
# container writes as root: anything in it may be a symlink, a FIFO or huge.
# On the box every access goes through a descriptor of the folder itself,
# without following links; files are created under fresh random names.
HARDENED = os.name == "posix"
REQUEST_MAX = 4096
CHECK_UNIT = "vivesec-matrix-updater-check.service"


class SharedFolder:
    def __init__(self, path):
        self.path = Path(path)
        self.fd = None

    def __enter__(self):
        if not HARDENED:
            self.path.mkdir(parents=True, exist_ok=True)
            return self
        try:
            os.mkdir(self.path, 0o755)
        except FileExistsError:
            pass
        try:
            self.fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as e:
            raise UpdateError("%s is not a plain folder: %s" % (self.path, e))
        if not stat.S_ISDIR(os.fstat(self.fd).st_mode):
            os.close(self.fd)
            raise UpdateError("%s is not a folder" % self.path)
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
        return False

    def write(self, name, data):
        text = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        temp = ".%s.%s.tmp" % (name, secrets.token_hex(8))
        if not HARDENED:
            (self.path / temp).write_bytes(text)
            os.replace(self.path / temp, self.path / name)
            return
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=self.fd)
        try:
            os.fchmod(fd, 0o644)
            os.write(fd, text)
        finally:
            os.close(fd)
        os.replace(temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def take(self, name, limit=REQUEST_MAX):
        """Read and remove a small regular file: (its bytes, its modification time), None when there is none."""
        if not HARDENED:
            path = self.path / name
            try:
                if path.is_symlink() or not path.is_file():
                    path.unlink()
                    raise UpdateError("%s is not a plain file" % name)
                with path.open("rb") as handle:
                    data = handle.read(limit + 1)
                mtime = path.stat().st_mtime
            except FileNotFoundError:
                return None
            path.unlink()
        else:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
            except FileNotFoundError:
                return None
            except OSError as e:  # a symlink (ELOOP) or something worse: drop it
                try:
                    os.unlink(name, dir_fd=self.fd)
                except OSError:
                    pass
                raise UpdateError("%s is not a plain file: %s" % (name, e))
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    raise UpdateError("%s is not a plain file" % name)
                mtime = info.st_mtime
                data = os.read(fd, limit + 1)
            finally:
                os.close(fd)
                try:
                    os.unlink(name, dir_fd=self.fd)
                except OSError:
                    # A directory (or anything unlink refuses) is moved out of
                    # the way, so the path unit does not fire for it again.
                    try:
                        os.rename(name, ".refused-%s" % secrets.token_hex(8), src_dir_fd=self.fd,
                                  dst_dir_fd=self.fd)
                    except OSError:
                        pass
        if len(data) > limit:
            raise UpdateError("%s is too large" % name)
        return data, mtime

    def peek(self, name):
        """A small regular file's bytes, left in place; None when there is none (or it is not a plain file)."""
        if not HARDENED:
            try:
                data = (self.path / name).read_bytes()
            except (FileNotFoundError, IsADirectoryError, PermissionError):
                return None
        else:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
            except OSError:
                return None
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return None
                data = os.read(fd, REQUEST_MAX + 1)
            finally:
                os.close(fd)
        return data if len(data) <= REQUEST_MAX else None


def effective_license_date(state):
    today = dt.date.today()
    try:
        seen = dt.date.fromisoformat(state.get("license_seen_date", ""))
        today = max(today, seen)
    except (ValueError, TypeError):
        pass
    return today


def license_summary(settings, state, raw=None):
    today = effective_license_date(state)
    try:
        with settings.keys_path.open("r", encoding="utf-8") as handle:
            keys = json.load(handle).get("keys", {})
        if not isinstance(keys, dict):
            keys = {}
    except (OSError, ValueError, AttributeError):
        keys = {}
    ids = product_license.machine_ids()
    summary = (product_license.load(settings.license_path, keys, today=today, ids=ids) if raw is None else
               product_license.verify_bytes(raw, keys, today=today, ids=ids))
    summary["required"] = settings.license_required
    return summary


def write_license(settings, raw):
    path = settings.license_path
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + "." + secrets.token_hex(16))
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fchmod(handle.fileno(), 0o644) if hasattr(os, "fchmod") else None
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def save_state(settings, state):
    write_json(settings.state_dir / "state.json", state, 0o600)
    dirs = settings.share_dirs()
    if dirs:
        public = dict(state)
        if isinstance(public.get("available"), dict):
            public["available"] = {key: value for key, value in public["available"].items() if key != "files"}
        # Every adapter shows the same state: one release updates them all, the page says so.
        public["instances"] = [name for name, _ in dirs if name != MAIN_INSTANCE]
        for name, folder in dirs:
            try:
                with SharedFolder(folder) as shared:
                    shared.write("state.json", public)
            except (OSError, UpdateError) as e:
                # The private state is saved; only that administration page misses it.
                print("updater: the shared state was not written for %s: %s" % (name, e), file=sys.stderr)


# Every address but the last one gets this long to connect before the next one is tried.
FALLBACK_CONNECT_SECONDS = 5.0


def connect_in_turn(infos, timeout, connect):
    """Connects to the first address that answers. The families take turns (RFC 8305), so a
    network that announces IPv6 without reaching anything over it costs one short attempt;
    every address but the last waits at most FALLBACK_CONNECT_SECONDS."""
    by_family = {}
    for info in infos:
        by_family.setdefault(info[0], []).append(info)
    queues = list(by_family.values())
    ordered = []
    while any(queues):
        for queue in queues:
            if queue:
                ordered.append(queue.pop(0))
    error = None
    for index, info in enumerate(ordered):
        limit = timeout
        if index < len(ordered) - 1:
            limit = FALLBACK_CONNECT_SECONDS if limit is None else min(limit, FALLBACK_CONNECT_SECONDS)
        try:
            return connect(info, limit)
        except OSError as e:
            error = e
    raise error or OSError("getaddrinfo returns an empty list")


def use_connect_in_turn():
    """urllib3 (under the TUF client) tries the addresses one by one, each with the whole
    timeout: behind a dead IPv6 route the check runs out of time before it reaches IPv4.
    The updater runs as its own process, so its urllib3 connects through connect_in_turn."""
    from urllib3.util import connection

    if getattr(connection.create_connection, "matrix_in_turn", False):
        return

    def create_connection(address, timeout=None, source_address=None, socket_options=None):
        host, port = address
        seconds = timeout if isinstance(timeout, (int, float)) else socket.getdefaulttimeout()

        def connect(info, limit):
            family, kind, proto, _, target = info
            sock = socket.socket(family, kind, proto)
            try:
                for option in socket_options or ():
                    sock.setsockopt(*option)
                sock.settimeout(limit)
                if source_address:
                    sock.bind(source_address)
                sock.connect(target)
                sock.settimeout(seconds)
                return sock
            except BaseException:
                sock.close()
                raise

        infos = socket.getaddrinfo(host.strip("[]"), port, connection.allowed_gai_family(), socket.SOCK_STREAM)
        return connect_in_turn(infos, seconds, connect)

    create_connection.matrix_in_turn = True
    connection.create_connection = create_connection


def make_updater(settings, user_agent, trusted_root=None):
    """The TUF client. `trusted_root` (bytes) starts the trust anew from that root,
    as a first installation does; otherwise the stored metadata goes on."""
    from tuf.ngclient import Updater, UpdaterConfig

    use_connect_in_turn()
    metadata = settings.state_dir / "metadata"
    if trusted_root is not None:
        shutil.rmtree(metadata, ignore_errors=True)
    metadata.mkdir(parents=True, exist_ok=True)
    if trusted_root is not None:
        (metadata / "root.json").write_bytes(trusted_root)
    if not (metadata / "root.json").is_file():
        trusted = settings.kit_dir / "src" / "matrix_updater" / "trusted_root.json"
        if not trusted.is_file():
            raise UpdateError("no trusted root: %s missing" % trusted)
        (metadata / "root.json").write_bytes(trusted.read_bytes())
    targets = settings.state_dir / "targets"
    targets.mkdir(parents=True, exist_ok=True)
    return Updater(metadata_dir=str(metadata), metadata_base_url=settings.url + "/metadata/",
                   target_dir=str(targets), target_base_url=settings.url + "/targets/",
                   config=UpdaterConfig(app_user_agent=user_agent))


def fetch_json(updater, target_path):
    info = updater.get_targetinfo(target_path)
    if info is None:
        return None, None
    path = updater.find_cached_target(info) or updater.download_target(info)
    return json.loads(Path(path).read_text(encoding="utf-8")), path


def fetch_file(updater, target_path):
    info = updater.get_targetinfo(target_path)
    if info is None:
        raise UpdateError("the release names %s, which the repository does not list" % target_path)
    return updater.find_cached_target(info) or updater.download_target(info)


def check_video_download_space(updater, settings, images):
    """Reserve for TUF's temporary download and the cached copy."""
    for image in images:
        if image.get("name") != VIDEO_CONTAINER:
            continue
        info = updater.get_targetinfo(image["target"])
        if info is None:
            raise UpdateError("the release names %s, which the repository does not list" % image["target"])
        if updater.find_cached_target(info):
            continue
        targets = settings.state_dir / "targets"
        targets.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.gettempdir())
        same_disk = os.stat(targets).st_dev == os.stat(temp).st_dev
        for path, needed in ((targets, info.length * (2 if same_disk else 1) + (1 << 30)),
                             (temp, info.length + (1 << 30))):
            if shutil.disk_usage(path).free < needed:
                raise UpdateError("not enough disk for the video image download (%d MB needed in %s)"
                                  % ((needed + (1 << 20) - 1) >> 20, path))


def kit_model_pins(kit_path):
    """The models a (TUF-checked) release kit pins: its KIT.json models, for either store."""
    with tarfile.open(kit_path, "r:gz") as archive:
        info = json.load(archive.extractfile("KIT.json"))
    if info.get("model_server", "ollama") not in ("ollama", "vllm"):
        raise UpdateError("unknown release model_server")
    return [pin for pin in info.get("models") or [] if isinstance(pin, dict)]


def huggingface(pin):
    return str(pin.get("manifest", "")).startswith("huggingface.co/")


def model_present(settings, pin):
    """No scripts/spark import: R1's updater can prefetch the new server's pinned models."""
    hf = huggingface(pin)
    manifest = str(pin.get("manifest", ""))
    if hf and not re.fullmatch(r"huggingface\.co/[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*/[0-9a-f]{40}", manifest):
        raise UpdateError("invalid Hugging Face model pin")
    for folder in settings.vllm_dirs if hf else settings.ollama_dirs:
        try:
            path = folder / "manifests" / manifest
            if hf and path.is_symlink():
                continue
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != pin.get("sha256"):
                continue
            if hf:
                obj = json.loads(data)
                for entry in [obj["config"]] + obj["layers"]:
                    digest, size = entry["digest"], entry["size"]
                    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or type(size) is not int or size < 0:
                        raise UpdateError("invalid Hugging Face model blob")
                    blob = folder / "blobs" / digest.replace(":", "-")
                    if blob.is_symlink() or not blob.is_file() or blob.stat().st_size != size:
                        break
                else:
                    return True
            else:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def existing_parent(path):
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def check_space(budgets, label):
    devices = {}
    for path, needed in budgets:
        path = existing_parent(path)
        device = os.stat(path).st_dev
        old_path, old_need = devices.get(device, (path, 0))
        devices[device] = old_path, old_need + needed
    for path, needed in devices.values():
        if shutil.disk_usage(path).free < needed:
            raise UpdateError("not enough disk for %s (%d GiB needed at %s)" %
                              (label, (needed + (1 << 30) - 1) >> 30, path))


def check_vllm_download_space(updater, settings, images, models):
    vllm = [image for image in images if image.get("name") == VLLM_IMAGE]
    hf = [pin for pin in models if huggingface(pin)]
    if not vllm and not hf:
        return
    sizes = []
    for image in vllm:
        info = updater.get_targetinfo(image["target"])
        if info is None:
            raise UpdateError("the release names an unknown vLLM image")
        if not updater.find_cached_target(info):
            sizes.append(info.length)
    budgets = [(settings.state_dir / "targets", sum(sizes) + (1 << 30)),
               (settings.vllm_dirs[1], sum(int(pin["bytes"]) for pin in hf) + (2 << 30))]
    if sizes:
        budgets.append((Path(tempfile.gettempdir()), max(sizes)))
    check_space(budgets, "vLLM image download and model staging")


def check_vllm_load_space(host, settings, images, models):
    vllm = [image for image in images if image.get("name") == VLLM_IMAGE]
    hf = [pin for pin in models if huggingface(pin) and not model_present(settings, pin)]
    if not vllm and not hf:
        return
    paths = host.model_storage_paths() if vllm else []
    if vllm and not paths:
        raise UpdateError("cannot determine vLLM image storage paths")
    image_bytes = sum(max(VLLM_IMAGE_BYTES, int(image.get("length") or 0)) for image in vllm)
    devices = {}
    for path in paths:
        path = existing_parent(path)
        devices.setdefault(os.stat(path).st_dev, path)
    budgets = [(path, 2 * image_bytes + (1 << 30)) for path in devices.values()]
    budgets.append((settings.vllm_dirs[0], sum(int(pin["bytes"]) for pin in hf) + (2 << 30)))
    check_space(budgets, "vLLM image load and model store")


def fetch_release_models(settings, kit_path):
    """The installed installer downloads the new release's models into the incoming folder (MATRIX_MODEL_SOURCE),
    each file checked against the new kit's pins; resumable. False when the installed installer is too old
    to do it: the new one downloads them while it installs then."""
    installer = settings.kit_dir / "src" / "scripts" / "spark" / "spark_install.py"
    if not installer.is_file() or "def fetch_release_models" not in installer.read_text(encoding="utf-8"):
        return False
    if any(huggingface(pin) for pin in kit_model_pins(kit_path)) and "VLLM_INCOMING" not in installer.read_text(encoding="utf-8"):
        return False
    try:
        result = subprocess.run(["python3", str(installer), "models", "--kit", str(kit_path)],
                                capture_output=True, text=True, timeout=MODELS_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise DownloadPending("the models are still downloading; the next check continues")
    print(result.stdout[-4000:], end="", flush=True)
    if result.returncode:
        raise UpdateError("downloading the models failed: %s" % (result.stdout + result.stderr).strip()[-600:])
    return True


def check(settings, has_image=docker_has_image, fetch_models=fetch_release_models):
    """One check against the channel; returns the new state."""
    with locked(settings, wait=False) as acquired:
        if not acquired:
            return read_state(settings)
        return _check(settings, has_image, fetch_models)


class locked:
    """One updater at a time: the timer's check skips while an installation runs."""

    def __init__(self, settings, wait):
        self.path = settings.state_dir / "lock"
        self.wait = wait
        self.handle = None

    def __enter__(self):
        try:
            import fcntl
        except ImportError:  # not a Linux host (the tests on a workstation)
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "w")
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except BlockingIOError:
            return False
        return True

    def __exit__(self, *exc):
        if self.handle:
            self.handle.close()
        return False


def _check(settings, has_image, fetch_models):
    from tuf.api.exceptions import RepositoryError, DownloadError

    state = read_state(settings)
    state["license"] = license_summary(settings, state)
    state.pop("note", None)  # a pending download's note lives until the next check
    if state.get("status") in ("installing", "rolling_back"):
        # Nobody holds the lock, so the request that wrote this died (power,
        # timeout, OOM): the services may be half replaced. It stays visible
        # until an administrator installs again or goes back.
        last = state.get("last") or {}
        last["failed_at"] = utcnow()
        state.update({"status": "failed", "interrupted": True, "last": last or None, "step": None,
                      "error": "interrupted while %s (%s)" % (state["status"].replace("_", " "),
                                                               state.get("step") or "?")})
        save_state(settings, state)
        return state
    if state.get("interrupted"):
        # An administrator has to go back first; nothing new is offered.
        save_state(settings, state)
        return state
    # Neither the new nor the previous version passed its checks. The box is
    # only offered a fix: a release newer than the one that failed. Until one
    # comes (or while the channel cannot be read) the state stays as it is.
    broken = state.get("status") == "broken"
    installed = installed_version(settings.kit_dir)
    checked_at = utcnow()
    if not broken:
        state.update({"format": 1, "channel": settings.channel, "installed": installed})
    if not settings.enabled:
        state["checked_at"] = checked_at
        if not broken:
            state.update({"status": "off", "error": settings.problem, "available": None})
        save_state(settings, state)
        return state
    agent = "vivesec-matrix-updater/%s box=%s v=%s s=%s" % (
        AGENT_VERSION, box_id(settings.state_dir), installed or "unknown", state.get("status", "never"))
    kept = dict(state)
    try:
        updater = make_updater(settings, agent)
        updater.refresh()
        state["license_seen_date"] = effective_license_date(state).isoformat()
        state["license"] = license_summary(settings, state)
        kept.update({"license_seen_date": state["license_seen_date"], "license": state["license"]})
        save_state(settings, state)
        pointer, _ = fetch_json(updater, "channels/%s.json" % settings.channel)
        current = version_key(installed)
        floor = current
        if broken:
            keys = [key for key in (current, version_key((state.get("last") or {}).get("version")))
                    if key is not None]
            floor = max(keys) if keys else None
        if pointer is None or floor is not None and version_key(pointer.get("version")) <= floor:
            state["checked_at"] = checked_at
            if broken:
                save_state(settings, state)
                return state
            state.update({"status": "current", "available": None, "error": None})
            save_state(settings, state)
            return state
        release, _ = fetch_json(updater, pointer["release"])
        if release is None or release.get("version") != pointer.get("version"):
            raise UpdateError("the channel points to a release the repository does not hold")
        offered = {"version": release["version"], "label": release.get("label"), "notes": release.get("notes") or {},
                   "security": bool(release.get("security")), "compat": release.get("compat") or {},
                   "published": release.get("published"), "min_from": release.get("min_from")}
        if settings.license_required and state["license"]["state"] not in ("valid", "grace"):
            state.update({"available": offered, "blocked_reason": "license", "error": None,
                          "checked_at": checked_at})
            if not broken:
                state["status"] = "blocked"
            save_state(settings, state)
            return state
        state.pop("blocked_reason", None)
        if release.get("min_from") and (current is None or current < version_key(release["min_from"])):
            state["checked_at"] = checked_at
            if broken:
                save_state(settings, state)
                return state
            state.update({"status": "blocked", "available": offered, "error":
                          "%s needs %s or newer installed first" % (release["version"], release["min_from"])})
            save_state(settings, state)
            return state
        needed = [image for image in release.get("images") or [] if not has_image(image)]
        offered["download_bytes"] = release["kit"]["length"] + sum(image["length"] for image in needed)
        state.update({"status": "downloading", "available": offered, "error": None, "checked_at": checked_at})
        save_state(settings, state)
        files = {"release": str(fetch_json(updater, pointer["release"])[1]),
                 "kit": str(fetch_file(updater, release["kit"]["target"])), "images": {}}
        # The models (own Ollama) come with the download, not with the installation: a release is
        # ready only when everything it needs is on the box.
        models = [pin for pin in kit_model_pins(files["kit"]) if not model_present(settings, pin)] \
            if settings.ollama_own else []
        if models:
            offered["models"] = [pin.get("name") for pin in models]
            offered["download_bytes"] += sum(int(pin.get("bytes") or 0) for pin in models)
            save_state(settings, state)
        check_vllm_download_space(updater, settings, needed, models)
        for image in needed:
            if image["name"] == VIDEO_CONTAINER:
                check_video_download_space(updater, settings, [image])
            files["images"][image["name"]] = str(fetch_file(updater, image["target"]))
        if models and not fetch_models(settings, files["kit"]):
            offered["models_at_install"] = True
        offered["files"] = files
        offered["downloaded_at"] = utcnow()
        state.update({"status": "ready", "available": offered, "error": None})
        if broken:
            state.update({"format": 1, "channel": settings.channel, "installed": installed})
    except DownloadPending as e:
        # Still downloading: a broken box keeps showing that it is broken meanwhile.
        state = kept if broken else dict(state, status="downloading", error=None, note=str(e))
    except (RepositoryError, DownloadError, UpdateError, OSError, ValueError, KeyError, tarfile.TarError) as e:
        # A failed check never touches the running box; it is retried by the timer.
        if broken:
            state = kept
        else:
            state.update({"status": "error", "error": "%s: %s" % (type(e).__name__, e)})
    state["checked_at"] = checked_at
    save_state(settings, state)
    return state


class Host:
    """The commands an installation runs on the box; replaced in the tests."""

    def __init__(self, log_path=None):
        self.log_path = log_path

    def video_storage_paths(self):
        """Local classic overlay2 storage. Other stores cannot be sized from DockerRootDir alone."""
        try:
            endpoint = os.environ.get("DOCKER_HOST", "")
            if endpoint and os.environ.get("DOCKER_CONTEXT"):
                raise UpdateError("cannot determine Docker endpoint with both DOCKER_HOST and DOCKER_CONTEXT set")
            if not endpoint:
                context = subprocess.run(
                    ["docker", "context", "inspect", "-f", "{{.Endpoints.docker.Host}}"],
                    capture_output=True, text=True, timeout=60, check=True)
                endpoint = context.stdout.strip()
            if not endpoint.startswith("unix://"):
                raise UpdateError("cannot check video image storage on a non-local Docker endpoint")
            result = subprocess.run(["docker", "info", "-f", "{{json .}}"], capture_output=True, text=True,
                                    timeout=60, check=True)
            info = json.loads(result.stdout)
            root = Path(info["DockerRootDir"])
            if (not root.is_absolute() or not root.is_dir() or info.get("Driver") != "overlay2"
                    or "io.containerd.snapshotter" in json.dumps(info.get("DriverStatus"))):
                raise UpdateError("cannot determine video image storage for this Docker image store")
            paths = [root]
            paths.extend(p for p in (root / "overlay2", root / "image" / "overlay2") if p.is_dir())
            return paths
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
            raise UpdateError("cannot determine video image storage: %s" % e)

    def model_storage_paths(self):
        try:
            endpoint = subprocess.run(["docker", "context", "inspect", "-f", "{{.Endpoints.docker.Host}}"],
                                      capture_output=True, text=True, timeout=60, check=True).stdout.strip()
            endpoint = os.environ.get("DOCKER_HOST") or endpoint
            if not endpoint.startswith("unix://"):
                raise UpdateError("vLLM needs a local Docker endpoint")
            result = subprocess.run(["docker", "info", "-f", "{{json .}}"], capture_output=True, text=True,
                                    timeout=60, check=True)
            info = json.loads(result.stdout)
            root = Path(info["DockerRootDir"])
            if not root.is_absolute() or not root.is_dir():
                raise UpdateError("invalid Docker storage root")
            paths = [root]
            if "io.containerd.snapshotter" in json.dumps(info.get("DriverStatus")):
                paths.extend(path for path in (Path("/var/lib/containerd"), root / "containerd" / "daemon")
                             if path.is_dir())
                if len(paths) == 1:
                    raise UpdateError("cannot determine containerd image storage")
            return paths
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            raise UpdateError("cannot determine vLLM image storage: %s" % exc) from exc

    def run(self, args, timeout=INSTALL_TIMEOUT):
        log = open(self.log_path, "a", encoding="utf-8") if self.log_path else subprocess.DEVNULL
        try:
            if self.log_path:
                log.write("$ %s\n" % " ".join(str(arg) for arg in args))
                log.flush()
            return subprocess.run([str(arg) for arg in args], stdout=log, stderr=subprocess.STDOUT,
                                  timeout=timeout).returncode
        except (OSError, subprocess.TimeoutExpired) as e:
            if self.log_path:
                log.write("FAILED %s\n" % e)
            return 1
        finally:
            if self.log_path:
                log.close()

    def load(self, path):
        """docker load; the ids of the images it loaded, None when it failed."""
        args = ["docker", "load", "-i", str(path)]
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=INSTALL_TIMEOUT)
            code, output = result.returncode, result.stdout + result.stderr
        except (OSError, subprocess.TimeoutExpired) as e:
            code, output = 1, "FAILED %s\n" % e
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as log:
                log.write("$ %s\n%s" % (" ".join(args), output))
        return None if code else loaded_ids(output, self.image_id)

    def containerd_store(self):
        result = subprocess.run(("docker", "info", "-f", "{{json .DriverStatus}}"), capture_output=True, text=True)
        return result.returncode == 0 and "io.containerd.snapshotter" in result.stdout

    def image_id(self, ref):
        return docker_image_id(ref)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def set_step(settings, state, status, step):
    state.update({"status": status, "step": step, "step_at": utcnow()})
    save_state(settings, state)


def tree_bytes(path):
    total = 0
    for directory, _, names in os.walk(path):
        for name in names:
            try:
                total += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                pass
    return total


def data_sources(settings, instance_ids):
    """(folder, its place in the copy) of what a data copy holds, the folders that exist."""
    pairs = [(Path(name), settings.root / name) for name in DATA_DIRS]
    pairs += [(Path(INSTANCES, instance, name), settings.root / INSTANCES / instance / name)
              for instance in instance_ids for name in INSTANCE_DATA_DIRS]
    return [(relative, source) for relative, source in pairs if source.is_dir() and not source.is_symlink()]


def take_snapshot(settings, host, version, instance_ids):
    """Copy the data aside with the services stopped; they are started again after."""
    sources = data_sources(settings, instance_ids)
    needed = sum(tree_bytes(source) for _, source in sources)
    backups = settings.root / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    os.chmod(backups, 0o700)
    if shutil.disk_usage(backups).free < needed * 1.2 + (1 << 30):
        raise UpdateError("not enough disk for the data copy (%d MB needed)" % (needed >> 20))
    target = backups / ("pre-%s-%s-%s" % (version, time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(3)))
    target.mkdir()
    names = containers(instance_ids)
    viveflow = pause_viveflow(settings, host)
    for name in names:
        host.run(["docker", "stop", "-t", "60", name], timeout=120)
    try:
        for relative, source in sources:
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            if host.run(["cp", "-a", "--reflink=auto", source, target / relative]):
                raise UpdateError("copying %s failed" % source)
    finally:
        for name in reversed(names):
            host.run(["docker", "start", name], timeout=120)
        if viveflow:
            # Off (MATRIX_SUPERAGENT=off, data kept): there is no unit, and nothing starts.
            host.run(["systemctl", "start", VIVEFLOW_UNIT], timeout=120)
    return str(target)


def snapshot_entries(snapshot):
    """What a data copy holds, as paths relative to ROOT: a shared folder, or instances/<id>/<dir>."""
    snapshot = Path(snapshot)
    entries = []
    for source in sorted(snapshot.iterdir()):
        if source.name == "video":
            continue
        if source.name != INSTANCES:
            entries.append(Path(source.name))
            continue
        for instance in sorted(source.iterdir()):
            if not INSTANCE_ID.match(instance.name) or instance.name in RESERVED_INSTANCE_IDS:
                raise UpdateError("the data copy holds an unknown folder %s" % instance)
            entries += [Path(INSTANCES, instance.name, name.name) for name in sorted(instance.iterdir())
                        if name.name in INSTANCE_DATA_DIRS]
    return entries


def restore_snapshot(settings, host, snapshot, instance_ids):
    """Put a data copy back; the data it replaces is kept beside it, not deleted. Only the folders the copy
    holds are replaced: an instance's secrets and entitlements stay."""
    entries = snapshot_entries(snapshot)
    copied = sorted({entry.parts[1] for entry in entries if entry.parts[0] == INSTANCES})
    aside = settings.root / "backups" / ("replaced-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(3)))
    aside.mkdir(parents=True)
    pause_viveflow(settings, host)  # the installer starts it again
    for name in containers(list(instance_ids) + [name for name in copied if name not in instance_ids]):
        host.run(["docker", "stop", "-t", "60", name], timeout=120)
    for entry in entries:
        current = settings.root / entry
        if entry.parts[0] == INSTANCES and not current.parent.is_dir():
            # An instance removed since the copy was taken: its folder as the installer makes it.
            current.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(current.parent, 0o711)
        if current.exists() or current.is_symlink():
            (aside / entry).parent.mkdir(parents=True, exist_ok=True)
            os.replace(current, aside / entry)
        if host.run(["cp", "-a", "--reflink=auto", Path(snapshot) / entry, current]):
            raise UpdateError("restoring %s failed" % entry.as_posix())
    return str(aside)


def unpack_kit(settings, kit_tgz):
    """Swap the kit directory; the previous one stays as <kit>.prev for a rollback."""
    new = settings.kit_dir.with_name(settings.kit_dir.name + ".new")
    prev = settings.kit_dir.with_name(settings.kit_dir.name + ".prev")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    with tarfile.open(kit_tgz, "r:gz") as archive:
        archive.extractall(new, filter="data")
    if not (new / "KIT.json").is_file() or not (new / "src" / "scripts" / "spark" / "spark_install.py").is_file():
        shutil.rmtree(new, ignore_errors=True)
        raise UpdateError("the release kit has no KIT.json or installer")
    shutil.rmtree(prev, ignore_errors=True)
    if settings.kit_dir.exists():
        os.replace(settings.kit_dir, prev)
    os.replace(new, settings.kit_dir)


def restore_kit(settings):
    prev = settings.kit_dir.with_name(settings.kit_dir.name + ".prev")
    if not prev.is_dir():
        raise UpdateError("no previous kit to go back to")
    failed = settings.kit_dir.with_name(settings.kit_dir.name + ".failed")
    shutil.rmtree(failed, ignore_errors=True)
    if settings.kit_dir.exists():
        os.replace(settings.kit_dir, failed)
    os.replace(prev, settings.kit_dir)


def run_installer(settings, host):
    installer = settings.kit_dir / "src" / "scripts" / "spark" / "spark_install.py"
    return host.run(["python3", installer])


def check_video_load_space(host, kit, image):
    """Conservative space for the video image, on every known classic Docker store filesystem."""
    entries = kit.get("images") or []
    size = kit.get("video_image_bytes")
    if (kit.get("video_image") is not True or type(size) is not int or size <= 0
            or not any(isinstance(entry, dict) and entry.get("name") == VIDEO_CONTAINER
                       and entry.get("id") == image["id"] for entry in entries)):
        raise UpdateError("the release kit has no valid video image size and matching image id")
    # Allow for additional image/layer copies and filesystem overhead.
    needed = 2 * size + (1 << 30)
    paths = host.video_storage_paths()
    if not paths:
        raise UpdateError("cannot determine video image storage paths")
    for path in paths:
        if shutil.disk_usage(path).free < needed:
            raise UpdateError("not enough Docker storage for video (%d MB needed at %s)"
                              % ((needed + (1 << 20) - 1) >> 20, path))


def install(settings, version, host):
    state = read_state(settings)
    state["license"] = license_summary(settings, state)
    save_state(settings, state)
    if settings.license_required and state["license"]["state"] not in ("valid", "grace"):
        if state.get("status") in ("ready", "blocked"):
            state.update(status="blocked", blocked_reason="license")
            save_state(settings, state)
        raise UpdateError("license does not permit updates: %s" % state["license"]["reason"])
    offered = state.get("available") or {}
    if state.get("interrupted"):
        # The kit in place may be the half-installed new one: installing again
        # would make it the "previous" kit. Going back comes first.
        raise UpdateError("the last installation was interrupted; roll back first")
    if state.get("status") not in ("ready", "failed") or offered.get("version") != version:
        raise UpdateError("%s is not ready to install (state %s)" % (version, state.get("status")))
    instance_ids = settings.instance_ids()
    files = offered.get("files") or {}
    release = json.loads(Path(files["release"]).read_text(encoding="utf-8"))
    set_step(settings, state, "installing", "verify")
    # TUF checked the files when they were downloaded; they have lain on disk since.
    if sha256_file(files["kit"]) != release["kit"]["sha256"]:
        raise UpdateError("the downloaded kit changed on disk")
    by_name = {image["name"]: image for image in release["images"]}
    for name, path in files["images"].items():
        if sha256_file(path) != by_name[name]["sha256"]:
            raise UpdateError("the downloaded image %s changed on disk" % name)
    if VIDEO_CONTAINER in files["images"]:
        with tarfile.open(files["kit"], "r:gz") as archive:
            kit = json.load(archive.extractfile("KIT.json"))
        check_video_load_space(host, kit, by_name[VIDEO_CONTAINER])
    check_vllm_load_space(host, settings, [by_name[name] for name in files["images"]], kit_model_pins(files["kit"]))
    previous = {"label": installed_version(settings.kit_dir),
                "images": {name: host.image_id(name + ":latest") for name in by_name}}
    last = {"version": version, "previous": previous, "snapshot": None, "instances": instance_ids,
            "started_at": utcnow()}
    state["last"] = last
    if (release.get("compat") or {}).get("snapshot"):
        set_step(settings, state, "installing", "snapshot")
        last["snapshot"] = take_snapshot(settings, host, version, instance_ids)
    set_step(settings, state, "installing", "load")
    for name, path in sorted(files["images"].items()):
        if name == VLLM_IMAGE:
            check_vllm_load_space(host, settings, [by_name[name]], kit_model_pins(files["kit"]))
        if name == VIDEO_CONTAINER:
            # The snapshot and earlier images may share Docker's filesystem.
            check_video_load_space(host, kit, by_name[name])
        load_image(host, by_name[name], path)
    for image in release["images"]:
        if not image_on_box(host.image_id, image):
            raise UpdateError("image %s (%s) is not on the box after loading" % (image["name"], image["id"][:19]))
    set_step(settings, state, "installing", "kit")
    unpack_kit(settings, files["kit"])
    set_step(settings, state, "installing", "install")
    if run_installer(settings, host):
        last["failed_at"] = utcnow()
        set_step(settings, state, "rolling_back", "kit")
        # Whatever the new version did to the data, the previous one gets the copy back.
        restored = bool(last.get("snapshot"))
        rollback(settings, state, host, restore_data=restored)
        state.update({"status": "failed", "error": "the installer of %s failed; %s runs again%s" % (
            version, previous["label"], " with the data as before" if restored else ""), "step": None})
        save_state(settings, state)
        return state
    last["finished_at"] = utcnow()
    state.pop("interrupted", None)
    state.update({"status": "current", "installed": installed_version(settings.kit_dir), "available": None,
                  "error": None, "step": None})
    state.setdefault("history", []).insert(0, {"version": version, "at": utcnow(), "result": "installed"})
    del state["history"][20:]
    save_state(settings, state)
    for path in files["images"].values():
        Path(path).unlink(missing_ok=True)
    return state


def rollback(settings, state, host, restore_data):
    last = state.get("last") or {}
    previous = last.get("previous") or {}
    # After a failed installation the previous kit is in place already; a later
    # request (to put the data copy back, or after "broken") starts from there.
    if installed_version(settings.kit_dir) != previous.get("label"):
        restore_kit(settings)
        for name, image_id in sorted((previous.get("images") or {}).items()):
            if image_id:
                host.run(["docker", "tag", image_id, name + ":latest"], timeout=60)
    if restore_data:
        if not last.get("snapshot"):
            raise UpdateError("the last update took no data copy")
        try:
            instance_ids = settings.instance_ids()
        except UpdateError:
            # Going back must not hang on matrix.conf: the instances of the update, and those in the copy.
            instance_ids = [name for name in last.get("instances") or [] if INSTANCE_ID.match(str(name))]
        set_step(settings, state, "rolling_back", "data")
        last["replaced_data"] = restore_snapshot(settings, host, last["snapshot"], instance_ids)
    set_step(settings, state, "rolling_back", "install")
    if run_installer(settings, host):
        state.update({"status": "broken", "error": "the previous version did not start either; "
                      "see %s" % (host.log_path or "the updater log"), "step": None})
        save_state(settings, state)
        raise UpdateError(state["error"])
    state["installed"] = installed_version(settings.kit_dir)
    state.setdefault("history", []).insert(0, {"version": last.get("version"), "at": utcnow(),
                                              "result": "rolled_back", "data_restored": bool(restore_data)})
    del state["history"][20:]
    return state


def handle_request(settings, host=None):
    """Read the request under the lock; start a requested check after releasing it."""
    checks = []
    with locked(settings, wait=True):
        state = _handle_request(settings, host, checks)
    if not checks:
        return state
    check_host, request, upload_id = checks[0]
    try:
        if check_host.run(["systemctl", "start", "--no-block", CHECK_UNIT], timeout=60):
            raise UpdateError("could not start %s" % CHECK_UNIT)
    except (OSError, UpdateError) as error:
        with locked(settings, wait=True):
            current = read_state(settings)
            if current.get("request") == request:
                current["error"] = "UpdateError: %s" % error
                result = current.get("license_upload")
                if upload_id and isinstance(result, dict) and result.get("id") == upload_id:
                    result["reason"] = "check_start_failed"
                save_state(settings, current)
                state = current
    return state


RELEASE_VERSION = re.compile(r"^\d{2}\.\d{2}\.\d{1,3}(?:\.\d{1,4})?$")
# The adapter's caller: a ViVeSecBox user, or a local web account of an instance ("local:<name>").
REQUEST_USER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:-]{0,63}$")


def parse_request(raw):
    """The request, reduced to checked values: nothing the adapter wrote reaches the state as it is."""
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        request = None
    request = request if isinstance(request, dict) else {}
    action = request.get("action") if request.get("action") in ("install", "rollback", "check", "license") else None
    version = request.get("version")
    version = version if isinstance(version, str) and RELEASE_VERSION.match(version) else None
    by = request.get("by")
    by = by if isinstance(by, str) and REQUEST_USER.match(by) else None
    return {"action": action, "version": version, "by": by, "restore_data": request.get("restore_data") is True,
            "license": request.get("license") if action == "license" else None}


def take_requests(settings):
    """Every adapter's request, removed from its folder: [(mtime, instance, raw)], the oldest first.
    A folder that cannot be read is reported in `problems` and left for the next run."""
    found, problems = [], []
    for name, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                taken = shared.take("request.json", limit=product_license.MAX_BYTES * 2 + REQUEST_MAX)
        except (OSError, UpdateError) as e:
            problems.append("%s: %s" % (name, e))
            continue
        if taken is not None:
            found.append((taken[1], name, taken[0]))
    # The Matrix first on a tie: the order is the updater's, not what an adapter wrote.
    found.sort(key=lambda item: (item[0], item[1] != MAIN_INSTANCE))
    return found, problems


def drop_requests(settings, why):
    """Requests written while another one was being handled are not acted on: each administrator
    approved them against a state that is gone. The page shows the new state; they may ask again."""
    for _, name, _ in take_requests(settings)[0]:
        print("updater: the request of %s was dropped (%s)" % (name, why), flush=True)


def _handle_request(settings, host, checks):
    state = read_state(settings)
    requests, problems = take_requests(settings)
    if problems and not requests:
        state.update({"request": {"action": None, "at": utcnow()},
                      "error": "UpdateError: %s" % "; ".join(problems)})
        save_state(settings, state)
        return state
    if not requests:
        return state
    _, instance, raw = requests[0]
    for _, name, _ in requests[1:]:
        print("updater: the request of %s was dropped (the one of %s came first)" % (name, instance), flush=True)
    request = parse_request(raw)
    state["request"] = {"action": request["action"], "version": request["version"], "by": request["by"],
                        "instance": instance, "restore_data": request["restore_data"], "at": utcnow()}
    if host is None:
        logs = settings.state_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        host = Host(logs / ("request-%s.log" % time.strftime("%Y%m%d-%H%M%S")))
    try:
        if request["action"] == "license":
            try:
                encoded = request["license"]
                if not isinstance(encoded, str) or len(encoded) > ((product_license.MAX_BYTES + 2) // 3) * 4:
                    raise ValueError("too_large")
                raw_license = base64.b64decode(encoded, validate=True)
                candidate = license_summary(settings, state, raw_license)
                if candidate["state"] not in ("valid", "grace"):
                    state["license_upload"] = {"accepted": False, "reason": candidate["reason"]}
                else:
                    try:
                        write_license(settings, raw_license)
                    except OSError:
                        state["license_upload"] = {"accepted": False, "reason": "write_failed"}
                    else:
                        state["license"] = candidate
                        state["license_upload"] = {"accepted": True, "reason": "ok"}
            except (ValueError, binascii.Error):
                state["license_upload"] = {"accepted": False, "reason": "invalid_upload"}
            state["license_upload"]["id"] = secrets.token_hex(8)
            if not state["license_upload"]["accepted"]:
                state["license"] = license_summary(settings, state)
            save_state(settings, state)
            if state["license_upload"]["accepted"]:
                checks.append((host, state["request"], state["license_upload"]["id"]))
            return state
        if request["action"] == "check":
            save_state(settings, state)
            checks.append((host, state["request"], None))
            return state
        if request["action"] == "install" and request["version"]:
            # install() starts from the saved state: the request (who, from which instance) is kept in it.
            save_state(settings, state)
            state = install(settings, request["version"], host)
            drop_requests(settings, "written while %s was installed" % request["version"])
            return state
        if request["action"] == "rollback":
            if state.get("status") not in ("current", "failed", "broken", "blocked") or not state.get("last"):
                raise UpdateError("nothing to roll back in state %s" % state.get("status"))
            set_step(settings, state, "rolling_back", "kit")
            rollback(settings, state, host, restore_data=request["restore_data"])
            state.pop("interrupted", None)
            state.update({"status": "current", "error": None, "step": None})
            save_state(settings, state)
            drop_requests(settings, "written while going back")
            return state
        raise UpdateError("unknown request")
    except (UpdateError, OSError, ValueError, KeyError, AttributeError, TypeError) as e:
        state = dict(read_state(settings), request=state.get("request"))
        if state.get("status") in ("installing", "rolling_back"):
            state["status"] = "failed"
        state.update({"error": "%s: %s" % (type(e).__name__, e), "step": None})
        save_state(settings, state)
        if request["action"] in ("install", "rollback"):
            drop_requests(settings, "written while a %s was handled" % request["action"])
        return state


def offline_release(trusted_root, folder, version):
    """release.json of `version` from an offline stick (pack_usb.py --offline): offline/targets.json
    must be signed by the targets keys of the kit's root, and release.json must be the file it lists.
    Returns (release, expired): an offline stick may be older than the metadata's expiry; that is shown,
    not refused (there is no channel to get fresher metadata from)."""
    from tuf.api.exceptions import RepositoryError
    from tuf.api.metadata import Metadata, Root, Targets
    from tuf.api.serialization import DeserializationError

    folder = Path(folder)
    try:
        root = Metadata.from_bytes(trusted_root)
        root.verify_delegate(Root.type, root)
        targets = Metadata.from_bytes((folder / "targets.json").read_bytes())
        if not isinstance(targets.signed, Targets):
            raise UpdateError("offline/targets.json is not targets metadata")
        root.verify_delegate(Targets.type, targets)
    except (RepositoryError, DeserializationError, OSError, ValueError) as e:
        raise UpdateError("the stick's release metadata is not signed by this kit's root: %s" % e)
    info = targets.signed.targets.get("releases/%s/release.json" % version)
    if info is None:
        raise UpdateError("the stick's signed metadata does not list release %s" % version)
    try:
        data = (folder / "release.json").read_bytes()
        info.verify_length_and_hashes(data)
    except (RepositoryError, OSError) as e:
        raise UpdateError("offline/release.json is not the signed release %s: %s" % (version, e))
    return json.loads(data), root.signed.is_expired() or targets.signed.is_expired()


def offline_image(folder, image):
    """An image file of an offline stick, checked against the signed release before docker sees it."""
    path = Path(folder) / "images" / Path(image["target"]).name
    if not path.is_file() or path.stat().st_size != image["length"] or sha256_file(path) != image["sha256"]:
        raise UpdateError("image %s on the stick (%s) is missing or damaged" % (image["name"], path.name))
    return path


def bootstrap(settings, kit_tgz, host, offline=None):
    """First installation from a release kit brought on a USB stick.

    The kit names its release and carries the channel's root: the stick's kit
    must be byte for byte the signed release kit, the images come from the
    channel (TUF-checked), and only then is the kit unpacked and installed.
    `offline` (a stick's offline/) brings the release's signed metadata
    and images instead of the channel: the same checks, without a network."""
    from tuf.api.exceptions import RepositoryError, DownloadError

    if offline is None and not settings.enabled:
        raise UpdateError("MATRIX_UPDATE must be on with an https:// MATRIX_UPDATE_URL (%s)"
                          % (settings.problem or "off"))
    try:
        with tarfile.open(kit_tgz, "r:gz") as archive:
            kit = json.load(archive.extractfile("KIT.json"))
            trusted = archive.extractfile("src/matrix_updater/trusted_root.json").read()
    except (OSError, KeyError, ValueError, tarfile.TarError, AttributeError) as e:
        raise UpdateError("%s is not a release kit: %s" % (kit_tgz, e))
    version = kit.get("label")
    if not isinstance(version, str) or not RELEASE_VERSION.match(version):
        raise UpdateError("%s is a development kit (%s), not a release" % (kit_tgz, version))
    state = {"format": 1, "channel": settings.channel, "status": "installing", "step": "verify",
             "installed": installed_version(settings.kit_dir), "checked_at": utcnow(),
             "last": {"version": version, "previous": {"label": installed_version(settings.kit_dir), "images": {}},
                      "snapshot": None, "started_at": utcnow(), "bootstrap": True, "offline": offline is not None}}
    save_state(settings, state)
    try:
        if offline is not None:
            release, expired = offline_release(trusted, offline, version)
            if expired:
                print("WARNING the stick's signed metadata has expired: it is an older stick; the installed "
                      "version gets its updates from the channel once the box is online", flush=True)
            # The next online check starts its trust from the kit's root, as after an online bootstrap.
            metadata = settings.state_dir / "metadata"
            shutil.rmtree(metadata, ignore_errors=True)
            metadata.mkdir(parents=True)
            (metadata / "root.json").write_bytes(trusted)
            image_file = functools.partial(offline_image, offline)
        else:
            updater = make_updater(settings, "vivesec-matrix-updater/%s box=%s v=bootstrap s=installing" % (
                AGENT_VERSION, box_id(settings.state_dir)), trusted_root=trusted)
            updater.refresh()
            release, _ = fetch_json(updater, "releases/%s/release.json" % version)
            if release is None:
                raise UpdateError("the channel %s does not hold release %s" % (settings.url, version))
            image_file = lambda image: fetch_file(updater, image["target"])  # noqa: E731
        if sha256_file(kit_tgz) != release["kit"]["sha256"]:
            raise UpdateError("the kit on the stick is not the signed kit of %s" % version)
        pins = kit_model_pins(kit_tgz)
        needed = [image for image in release["images"] if not image_on_box(host.image_id, image)]
        check_vllm_load_space(host, settings, needed, pins)
        if offline is None:
            check_vllm_download_space(updater, settings, needed, [pin for pin in pins if not model_present(settings, pin)])
        set_step(settings, state, "installing", "load")
        for image in release["images"]:
            if image_on_box(host.image_id, image):
                continue
            if image["name"] == VIDEO_CONTAINER:
                check_video_load_space(host, kit, image)
                if offline is None:
                    check_video_download_space(updater, settings, [image])
            path = image_file(image)
            if image["name"] == VLLM_IMAGE:
                check_vllm_load_space(host, settings, [image], pins)
            if image["name"] == VIDEO_CONTAINER:
                # The download may share a filesystem with Docker's store.
                check_video_load_space(host, kit, image)
            load_image(host, image, path)
            if offline is None:
                Path(path).unlink(missing_ok=True)
    except (RepositoryError, DownloadError, OSError, KeyError, ValueError) as e:
        raise UpdateError("%s: %s" % (type(e).__name__, e))
    set_step(settings, state, "installing", "kit")
    unpack_kit(settings, kit_tgz)
    set_step(settings, state, "installing", "install")
    if run_installer(settings, host):
        state.update({"status": "failed", "step": None, "error": "the installer of %s failed; see %s" % (
            version, host.log_path or "the updater log")})
        save_state(settings, state)
        return state
    state["last"]["finished_at"] = utcnow()
    state.update({"status": "current", "step": None, "error": None, "available": None,
                  "installed": installed_version(settings.kit_dir)})
    state.setdefault("history", []).insert(0, {"version": version, "at": utcnow(), "result": "installed"})
    save_state(settings, state)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description="Matrix AI update client")
    parser.add_argument("command", choices=("check", "request", "status", "bootstrap"))
    parser.add_argument("kit", nargs="?", help="bootstrap: the release kit (matrix-kit-<version>.tgz)")
    parser.add_argument("--offline", metavar="DIR", help="bootstrap: the stick's offline/ (signed metadata "
                                                         "and images) instead of the channel")
    parser.add_argument("--log", metavar="FILE", help="bootstrap: the installer's log (else in the state folder)")
    # Intermixed: the kit may come before or after the options.
    args = parser.parse_intermixed_args(argv)
    settings = Settings.load()
    if args.command == "bootstrap":
        if os.geteuid() != 0 or not args.kit:
            print("usage: sudo updater.py bootstrap [--offline DIR] [--log FILE] <release kit .tgz>", file=sys.stderr)
            return 1
        logs = settings.state_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        host = Host(Path(args.log) if args.log else logs / ("bootstrap-%s.log" % time.strftime("%Y%m%d-%H%M%S")))
        print("log: %s" % host.log_path, flush=True)
        try:
            with locked(settings, wait=True):
                state = bootstrap(settings, Path(args.kit), host, Path(args.offline) if args.offline else None)
        except UpdateError as e:
            state = dict(read_state(settings), status="failed", step=None, error=str(e))
            save_state(settings, state)
        print(json.dumps({k: state.get(k) for k in ("status", "installed", "error")}, indent=2))
        return 0 if state.get("status") == "current" else 1
    if args.command in ("check", "request"):
        if os.geteuid() != 0:
            print("run as root", file=sys.stderr)
            return 1
        state = check(settings) if args.command == "check" else handle_request(settings)
    else:
        state = read_state(settings)
    shown = dict(state)
    if isinstance(shown.get("available"), dict):
        shown["available"] = {k: v for k, v in shown["available"].items() if k != "files"}
    print(json.dumps(shown, indent=2, ensure_ascii=False))
    return 0 if state.get("status") != "error" else 1


if __name__ == "__main__":
    sys.exit(main())
