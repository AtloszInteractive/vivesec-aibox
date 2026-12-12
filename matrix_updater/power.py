#!/usr/bin/env python3
"""Shutting the box down from the administration page (E70): the host's side.

Runs as root from systemd units the installer writes (spark_install.py, phase power):

  status   vivesec-matrix-power-status.timer, every minute: host.json into every
           instance's shared folder (uptime, load, memory, disks, GPU, the
           encrypted volume, our containers and units)
  request  vivesec-matrix-power-request.path, when an adapter wrote request.json:
           checks it, waits for the jobs of every instance (mode wait, at most
           MATRIX_POWER_DRAIN_MINUTES) or not (now), then systemctl poweroff|reboot
  boot     vivesec-matrix-power-boot.service, at every start: how long the last
           shutdown took to stop the services, the state back to idle
  button   vivesec-matrix-power-button.service, under systemd-inhibit
           --what=handle-power-key: a short press of the power button shuts the
           box down like the page's "wait for the tasks" (the request unit does
           it); a second press while it waits: now. The lock dies with this
           process, and logind handles the button again (MATRIX_POWER_BUTTON=off:
           the unit is not installed). A press the request unit does not take
           within BUTTON_HANDOFF_SECONDS (the volume is closed, the unit fails)
           powers off at once: the button never does nothing.
  stopping vivesec-matrix-power-watch.service, ExecStop: the machine goes down in
           any other way (systemctl poweroff on a shell, logind): the pages show
           it, and the next boot measures it like their own

The shared folders (<instance data>/adapter/power, an adapter's /data/power) are
written by the adapter containers as root and are hostile, like the updater's
(updater.SharedFolder): requests are taken without following links, checked
field by field, and only honoured from this boot and when fresh. The state lives
in ROOT/power and is copied to every folder; a folder's own copy is never read.

  MATRIX_POWER_CONTROL        on (default) | off: the page shows the status, refuses to shut down
  MATRIX_POWER_DRAIN_MINUTES  1-1440, default 60: the longest wait for the jobs; then the box goes down anyway
  MATRIX_POWER_BUTTON         on (default) | off: the power button waits for the jobs too (an update as well)
"""
import argparse
import json
import os
import re
import select
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import updater  # noqa: E402  (the shared folder, matrix.conf; tuf is imported only by its check)
from updater import REQUEST_USER, SharedFolder, UpdateError  # noqa: E402

FORMAT = 1
STATE_DIR = updater.ROOT / "power"
SHARE_NAME = "power"
ACTIONS = ("poweroff", "reboot")
CONTROLS = ("cancel", "now")
MODES = ("wait", "now")
DEFAULT_DRAIN_MINUTES = 60
# A request older than this (or of an earlier boot) is never acted on: it would take the box down again.
REQUEST_MAX_AGE = 600
POLL_SECONDS = 2
# An instance that has not reported its jobs for this long is taken as idle: its adapter is not running.
SILENT_SECONDS = 30
UPDATE_UNIT = "vivesec-matrix-updater-request.service"
UPDATE_BUSY = ("installing", "rolling_back")
REQUEST_UNIT = "vivesec-matrix-power-request.service"
SOURCES = ("page", "button", "system")
BUTTON_FILE = "button.json"
BUTTON_HANDOFF_SECONDS = 15
BUTTON_DEBOUNCE_SECONDS = 1.0
# struct input_event of a 64-bit kernel: timeval, type, code, value.
INPUT_EVENT = struct.Struct("llHHi")
EV_KEY = 1
KEY_POWER = 116
BOOT_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
CONTAINER = re.compile(r"^vivesec-[a-z0-9-]{1,60}$")
UNIT = re.compile(r"^(vivesec-matrix|aibox)-[A-Za-z0-9_.@-]{1,80}$")
VAULT_CONF = Path("/etc/aibox/standalone.conf")
VAULT_MOUNT = Path("/var/lib/vivesec-matrix-vault")


class Settings:
    def __init__(self, values, root=updater.ROOT, state_dir=None):
        self.root = Path(root)
        self.state_dir = Path(state_dir) if state_dir else self.root / "power"
        self.problem = None
        control = values.get("MATRIX_POWER_CONTROL", "on").strip().lower()
        # Anything but a clear "on" keeps the box from being shut down by a page.
        self.enabled = control == "on"
        if control not in ("on", "off"):
            self.problem = "unknown MATRIX_POWER_CONTROL %r" % control
        raw = values.get("MATRIX_POWER_DRAIN_MINUTES", "").strip()
        self.drain_minutes = DEFAULT_DRAIN_MINUTES
        if raw:
            if raw.isdigit() and 1 <= int(raw) <= 1440:
                self.drain_minutes = int(raw)
            else:
                self.problem = "MATRIX_POWER_DRAIN_MINUTES %r is not 1-1440" % raw
        # Anything but a clear "off" keeps the button waiting for the jobs, like the page.
        self.button = values.get("MATRIX_POWER_BUTTON", "on").strip().lower() != "off"
        self.instances_raw = values.get("MATRIX_INSTANCES", "")

    @classmethod
    def load(cls):
        conf = updater.CONF_FILE
        return cls(updater.parse_conf(conf.read_text(encoding="utf-8") if conf.is_file() else ""))

    def share_dirs(self):
        """(instance, folder): the Matrix's, then every further instance whose data folder is there."""
        dirs = [(updater.MAIN_INSTANCE, self.root / "adapter" / SHARE_NAME)]
        try:
            ids = updater.instance_names(self.instances_raw)
        except UpdateError:
            ids = []
        for name in ids:
            data = self.root / updater.INSTANCES / name / "adapter"
            if data.is_dir() and not data.is_symlink():
                dirs.append((name, data / SHARE_NAME))
        return dirs


class System:
    """What this script asks of the machine; the tests replace it."""

    def now(self):
        return time.time()

    def sleep(self, seconds):
        time.sleep(seconds)

    def boot_id(self):
        try:
            value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        except OSError:
            return ""
        return value if BOOT_ID.match(value) else ""

    def uptime(self):
        try:
            return float(Path("/proc/uptime").read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            return None

    def output(self, args, timeout=20):
        """(exit code, stdout); 127 when the program is missing or hangs."""
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return 127, ""
        return result.returncode, result.stdout

    def read(self, path, limit=1 << 16):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                return handle.read(limit)
        except OSError:
            return None

    def statvfs(self, path):
        try:
            info = os.statvfs(path)
        except (OSError, AttributeError):
            return None
        return info.f_blocks * info.f_frsize, info.f_bavail * info.f_frsize

    def loadavg(self):
        try:
            return list(os.getloadavg())
        except (OSError, AttributeError):
            return None

    def thermal_temps(self):
        temps = []
        for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
            text = self.read(zone / "temp", 64)
            if text and text.strip().lstrip("-").isdigit():
                temps.append(int(text.strip()) / 1000.0)
        return temps

    def ismount(self, path):
        return os.path.ismount(path)

    def exists(self, path):
        return Path(path).exists()

    def power_buttons(self):
        """The input devices of the power button (/dev/input/eventN)."""
        found = []
        for entry in sorted(Path("/sys/class/input").glob("event*")):
            name = self.read(entry / "device" / "name", 256) or ""
            if "power button" in name.strip().lower():
                found.append(Path("/dev/input") / entry.name)
        return found

    def button_presses(self, paths):
        """Yields once for every press of the button (key down)."""
        handles = [os.open(str(path), os.O_RDONLY) for path in paths]
        try:
            while True:
                ready, _, _ = select.select(handles, [], [])
                for handle in ready:
                    data = os.read(handle, INPUT_EVENT.size * 32)
                    for offset in range(0, len(data) - INPUT_EVENT.size + 1, INPUT_EVENT.size):
                        _, _, kind, code, value = INPUT_EVENT.unpack_from(data, offset)
                        if kind == EV_KEY and code == KEY_POWER and value == 1:
                            yield
        finally:
            for handle in handles:
                os.close(handle)


# ---------------------------------------------------------------- state

def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_state(settings):
    state = read_json(settings.state_dir / "state.json")
    return state if isinstance(state, dict) else {"format": FORMAT, "phase": "idle"}


def publish(settings, name, data):
    """Write `data` into every instance's folder; a folder that fails only misses it on that page."""
    for instance, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                shared.write(name, data)
        except (OSError, UpdateError) as e:
            print("power: %s not written for %s: %s" % (name, instance, e), file=sys.stderr, flush=True)


def save_state(settings, state, system):
    state = dict(state, format=FORMAT, at=int(system.now()))
    updater.write_json(settings.state_dir / "state.json", state, 0o600)
    publish(settings, "state.json", state)
    return state


def idle_state(state, system, **fields):
    """The phase of a shutdown that is over; what the last one took is kept."""
    out = {"phase": "idle", "boot_id": system.boot_id()}
    if isinstance(state.get("last"), dict):
        out["last"] = state["last"]
    out.update(fields)
    return out


# ---------------------------------------------------------------- requests

def parse_request(raw, mtime, system):
    """The request reduced to checked values, or (None, why) when it must not be acted on."""
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        request = None
    if not isinstance(request, dict):
        return None, "unreadable"
    action = request.get("action")
    if action not in ACTIONS + CONTROLS:
        return None, "unknown action"
    mode = request.get("mode")
    if action in ACTIONS and mode not in MODES:
        return None, "unknown mode"
    by = request.get("by") if isinstance(request.get("by"), str) and REQUEST_USER.match(request["by"]) else None
    at = request.get("at")
    now = system.now()
    boot = system.boot_id()
    if not boot or request.get("boot_id") != boot:
        return None, "stale_request"
    if not isinstance(at, int) or isinstance(at, bool) or abs(now - at) > REQUEST_MAX_AGE \
            or abs(now - mtime) > REQUEST_MAX_AGE:
        return None, "stale_request"
    return {"action": action, "mode": mode if action in ACTIONS else None, "by": by}, None


def take_requests(settings, system):
    """Every folder's request, removed: [(request or None, why, instance)], the oldest first."""
    found = []
    for instance, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                taken = shared.take("request.json")
        except (OSError, UpdateError) as e:
            print("power: the request of %s was not read: %s" % (instance, e), file=sys.stderr, flush=True)
            continue
        if taken is not None:
            request, why = parse_request(taken[0], taken[1], system)
            found.append((taken[1], instance != updater.MAIN_INSTANCE, request, why, instance))
    found.sort(key=lambda item: item[:2])
    return [(request, why, instance) for _, _, request, why, instance in found]


def update_busy(settings, system):
    if system.output(["systemctl", "is-active", "--quiet", UPDATE_UNIT])[0] == 0:
        return True
    state = read_json(settings.root / "updater" / "state.json")
    return isinstance(state, dict) and state.get("status") in UPDATE_BUSY


def take_button(settings, system):
    """Whether the button was pressed (this boot, lately); the press is used up."""
    path = settings.state_dir / BUTTON_FILE
    press = read_json(path)
    try:
        path.unlink()
    except OSError:
        return False
    return isinstance(press, dict) and press.get("boot_id") == system.boot_id() and bool(system.boot_id()) \
        and isinstance(press.get("at"), int) and abs(system.now() - press["at"]) <= REQUEST_MAX_AGE


def read_jobs(folder, since, system):
    """(running, queued) the instance's adapter reported during this drain, or None."""
    try:
        with SharedFolder(folder) as shared:
            raw = shared.peek("jobs.json")
    except (OSError, UpdateError):
        return None
    try:
        jobs = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(jobs, dict) or jobs.get("boot_id") != system.boot_id():
        return None
    values = [jobs.get(key) for key in ("running", "queued", "at")]
    if not all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in values):
        return None
    if values[2] < since or system.now() - values[2] > SILENT_SECONDS:
        return None
    return values[0], values[1]


def instance_jobs(settings, since, system):
    """[{name, running, queued, reported}] and whether every instance is idle."""
    rows, idle = [], True
    silent = system.now() - since >= SILENT_SECONDS
    for instance, folder in settings.share_dirs():
        jobs = read_jobs(folder, since, system)
        if jobs is None:
            rows.append({"name": instance, "running": None, "queued": None, "reported": False})
            idle = idle and silent  # not heard from yet; after SILENT_SECONDS its adapter is taken as down
        else:
            rows.append({"name": instance, "running": jobs[0], "queued": jobs[1], "reported": True})
            idle = idle and jobs == (0, 0)
    return rows, idle


def handle_requests(settings, system):
    """Act on the requests waiting in the folders. Returns the state written last."""
    state = read_state(settings)
    if take_button(settings, system):
        if state.get("phase") == "stopping" and state.get("boot_id") == system.boot_id():
            print("power: the power button pressed, the box is going down already", flush=True)
            return state
        # MATRIX_POWER_CONTROL only concerns the pages; an update is waited for like the jobs.
        print("power: the power button was pressed", flush=True)
        return shut_down(settings, system, state, {"action": "poweroff", "mode": "wait", "by": None}, None,
                         source="button")
    for request, why, instance in take_requests(settings, system):
        if request is None:
            print("power: the request of %s was ignored (%s)" % (instance, why), flush=True)
            continue
        if request["action"] in CONTROLS:
            # Nothing to cancel or hurry: the drain they were meant for is over.
            print("power: %s of %s ignored, no shutdown is waiting" % (request["action"], instance), flush=True)
            continue
        refusal = None
        if not settings.enabled:
            refusal = "power_off"
        elif update_busy(settings, system):
            refusal = "update_running"
        if refusal:
            state = save_state(settings, idle_state(state, system, phase="refused", reason=refusal,
                                                    action=request["action"], mode=request["mode"],
                                                    by=request["by"], instance=instance), system)
            print("power: %s of %s refused (%s)" % (request["action"], instance, refusal), flush=True)
            continue
        return shut_down(settings, system, state, request, instance)
    return state


def shut_down(settings, system, state, request, instance, source="page"):
    start = int(system.now())
    base = idle_state(state, system, action=request["action"], mode=request["mode"], by=request["by"],
                      instance=instance, source=source, requested_at=start)
    reason = "now"
    if request["mode"] == "wait":
        base.update(phase="draining", deadline=start + settings.drain_minutes * 60)
        reason = None
        while reason is None:
            rows, idle = instance_jobs(settings, start, system)
            # The button cannot be refused like a page: it waits for an update to finish instead.
            updating = source == "button" and update_busy(settings, system)
            base["instances"] = rows
            base["update_busy"] = updating
            save_state(settings, base, system)
            if take_button(settings, system):
                print("power: the power button pressed again: now", flush=True)
                reason = "now"
                break
            for control, why, name in take_requests(settings, system):
                if control is None or control["action"] not in CONTROLS:
                    print("power: a request of %s ignored while draining (%s)"
                          % (name, why or "already shutting down"), flush=True)
                    continue
                if control["action"] == "cancel":
                    print("power: the %s was cancelled by %s (%s)" % (request["action"], control["by"], name),
                          flush=True)
                    base.pop("instances", None)
                    base.pop("update_busy", None)
                    return save_state(settings, dict(base, phase="cancelled", reason="cancelled"), system)
                reason = "now"
            if reason:
                break
            if updating:
                system.sleep(POLL_SECONDS)
            elif idle:
                reason = "jobs_done"
            elif system.now() >= base["deadline"]:
                reason = "timeout"
            else:
                system.sleep(POLL_SECONDS)
    base.pop("instances", None)
    base.pop("update_busy", None)
    issued = int(system.now())
    updater.write_json(settings.state_dir / "pending.json",
                       {"action": request["action"], "by": request["by"], "source": source, "issued_at": issued,
                        "boot_id": system.boot_id()}, 0o600)
    state = save_state(settings, dict(base, phase="stopping", reason=reason), system)
    print("power: %s by %s (%s, %s)" % (request["action"], request["by"] or source, instance or source, reason),
          flush=True)
    code, _ = system.output(["systemctl", request["action"]], timeout=60)
    if code:
        try:
            (settings.state_dir / "pending.json").unlink()
        except OSError:
            pass
        state = save_state(settings, dict(base, phase="failed", reason="failed",
                                          error="systemctl %s exited with %d" % (request["action"], code)), system)
    return state


# ---------------------------------------------------------------- boot

def last_journal_time(system, boot_id):
    """The time (seconds) of the last journal entry of that boot: about when the services had stopped."""
    code, out = system.output(["journalctl", "-b", boot_id.replace("-", ""), "-n", "1", "-o", "json",
                               "--output-fields=__REALTIME_TIMESTAMP"], timeout=60)
    if code:
        return None
    for line in out.splitlines()[::-1]:
        try:
            value = json.loads(line).get("__REALTIME_TIMESTAMP")
        except (ValueError, AttributeError):
            continue
        if isinstance(value, str) and value.isdigit():
            return int(value) / 1e6
    return None


def boot(settings, system):
    state = read_state(settings)
    pending = read_json(settings.state_dir / "pending.json")
    uptime = system.uptime()
    booted = int(system.now() - uptime) if uptime is not None else None
    if isinstance(pending, dict) and pending.get("action") in ACTIONS and pending.get("boot_id") != system.boot_id():
        stopped = None
        issued = pending.get("issued_at")
        if isinstance(pending.get("boot_id"), str) and BOOT_ID.match(pending["boot_id"]) and isinstance(issued, int):
            end = last_journal_time(system, pending["boot_id"])
            if end is not None and 0 <= end - issued <= 86400:
                stopped = int(round(end - issued))
        state["last"] = {"action": pending["action"], "by": pending.get("by"),
                         "source": pending.get("source") if pending.get("source") in SOURCES else "page",
                         "issued_at": issued, "booted_at": booted, "services_stopped_seconds": stopped}
    for name in ("pending.json", BUTTON_FILE):
        try:
            (settings.state_dir / name).unlink()
        except OSError:
            pass
    # Whatever a folder holds from before the restart is history.
    for instance, folder in settings.share_dirs():
        try:
            with SharedFolder(folder) as shared:
                for name in ("request.json", "jobs.json"):
                    shared.take(name)
        except (OSError, UpdateError) as e:
            print("power: %s not cleared: %s" % (instance, e), file=sys.stderr, flush=True)
    state = save_state(settings, idle_state(state, system), system)
    write_status(settings, system)
    return state


# ---------------------------------------------------------------- shutdowns of any other kind

def shutdown_action(system):
    """reboot or poweroff: what the machine's shutdown jobs say (poweroff when unclear)."""
    code, out = system.output(["systemctl", "list-jobs", "--no-legend", "--plain"], timeout=10)
    units = set(out.split()) if code == 0 else set()
    return "reboot" if units & {"reboot.target", "kexec.target", "soft-reboot.target"} else "poweroff"


def stopping(settings, system):
    """The watch unit stops: when the machine goes down, the pages say so (unless it is our own)."""
    code, out = system.output(["systemctl", "is-system-running"], timeout=10)
    if out.strip() != "stopping":
        # Stopped by hand or by the installer: nothing goes down.
        return None
    state = read_state(settings)
    if state.get("phase") == "stopping" and state.get("boot_id") == system.boot_id():
        return state
    action = shutdown_action(system)
    now = int(system.now())
    updater.write_json(settings.state_dir / "pending.json",
                       {"action": action, "by": None, "source": "system", "issued_at": now,
                        "boot_id": system.boot_id()}, 0o600)
    print("power: the machine goes down (%s, not from a page)" % action, flush=True)
    return save_state(settings, idle_state(state, system, phase="stopping", action=action, mode="now", by=None,
                                           source="system", reason="system", requested_at=now), system)


def press(settings, system):
    """One press of the power button: hand it to the request unit, or power off when nothing takes it."""
    path = settings.state_dir / BUTTON_FILE
    try:
        updater.write_json(path, {"boot_id": system.boot_id(), "at": int(system.now())}, 0o600)
        handed = system.output(["systemctl", "start", "--no-block", REQUEST_UNIT], timeout=30)[0] == 0
    except OSError as e:
        print("power: the button press was not written: %s" % e, file=sys.stderr, flush=True)
        handed = False
    end = system.now() + BUTTON_HANDOFF_SECONDS
    while handed and system.exists(path) and system.now() < end:
        system.sleep(0.5)
    if handed and not system.exists(path):
        return True
    try:
        path.unlink()
    except OSError:
        pass
    print("power: nothing took the button press: poweroff now", file=sys.stderr, flush=True)
    system.output(["systemctl", "poweroff"], timeout=60)
    return False


def watch_button(settings, system):
    if not settings.button:
        print("power: MATRIX_POWER_BUTTON=off, logind handles the button", flush=True)
        return 0
    paths = system.power_buttons()
    if not paths:
        print("power: no power button found", flush=True)
        return 0
    print("power: watching %s" % " ".join(str(path) for path in paths), flush=True)
    last = None
    for _ in system.button_presses(paths):
        now = system.now()
        if last is not None and now - last < BUTTON_DEBOUNCE_SECONDS:
            continue
        last = now
        press(settings, system)
    return 0


# ---------------------------------------------------------------- status

def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def gpu_status(system):
    code, out = system.output(["nvidia-smi", "--query-gpu=name,utilization.gpu,temperature.gpu,power.draw",
                               "--format=csv,noheader,nounits"])
    if code or not out.strip():
        return None
    parts = [part.strip() for part in out.strip().splitlines()[0].split(",")]
    if len(parts) != 4:
        return None
    return {"name": parts[0][:64], "util": number(parts[1]), "temp_c": number(parts[2]), "power_w": number(parts[3])}


def memory_status(system):
    values = {}
    for line in (system.read("/proc/meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        fields = rest.split()
        if fields and fields[0].isdigit():
            values[key] = int(fields[0]) * 1024
    return {"total": values.get("MemTotal"), "available": values.get("MemAvailable")}


def container_status(system):
    code, out = system.output(["docker", "ps", "-a", "--filter", "name=vivesec-",
                               "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"])
    rows = []
    for line in out.splitlines() if code == 0 else []:
        parts = line.split("\t")
        if len(parts) != 3 or not CONTAINER.match(parts[0]) or "-prev-" in parts[0] or parts[0].endswith("-prev"):
            continue
        health = None
        for word in ("unhealthy", "healthy", "starting"):
            if "(%s)" % word in parts[2] or "(health: %s)" % word in parts[2]:
                health = word
                break
        rows.append({"name": parts[0], "state": parts[1], "health": health})
    return sorted(rows, key=lambda row: row["name"])[:64]


def unit_status(system):
    code, out = system.output(["systemctl", "list-units", "vivesec-matrix-*", "aibox-*", "--all",
                               "--no-legend", "--plain", "--no-pager"])
    rows = []
    for line in out.splitlines() if code == 0 else []:
        parts = line.split()
        if len(parts) >= 4 and UNIT.match(parts[0]):
            rows.append({"name": parts[0], "active": parts[2], "sub": parts[3]})
    return rows[:64]


def disk_status(settings, system):
    disks = []
    for name, path in (("system", "/"), ("data", settings.root), ("models", updater.OLLAMA_DIR)):
        try:
            path = Path(path).resolve() if name != "system" else Path(path)
        except OSError:
            continue
        sizes = system.statvfs(str(path)) if system.exists(path) else None
        if sizes:
            disks.append({"name": name, "total": sizes[0], "free": sizes[1]})
    return disks


def collect_status(settings, system):
    uptime = system.uptime()
    temps = system.thermal_temps()
    now = int(system.now())
    vault_conf = system.read(VAULT_CONF) or ""
    return {
        "format": FORMAT, "at": now, "boot_id": system.boot_id(),
        "booted_at": int(now - uptime) if uptime is not None else None,
        "uptime_seconds": int(uptime) if uptime is not None else None,
        "load": system.loadavg(), "cpus": os.cpu_count(),
        "cpu_temp_c": round(max(temps), 1) if temps else None,
        "memory": memory_status(system), "disks": disk_status(settings, system), "gpu": gpu_status(system),
        "vault": {"configured": "AIBOX_VAULT_FILE=" in vault_conf, "open": system.ismount(str(VAULT_MOUNT))},
        "containers": container_status(system), "units": unit_status(system),
        "enabled": settings.enabled, "update_busy": update_busy(settings, system),
        "drain_minutes": settings.drain_minutes, "button": settings.button,
    }


def write_status(settings, system):
    status = collect_status(settings, system)
    publish(settings, "host.json", status)
    return status


# ---------------------------------------------------------------- main

class locked:
    """One request or boot run at a time (the path unit may fire while a drain runs)."""

    def __init__(self, settings):
        self.path = settings.state_dir / "lock"
        self.handle = None

    def __enter__(self):
        try:
            import fcntl
        except ImportError:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "w")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if self.handle:
            self.handle.close()
        return False


def main(argv=None, system=None):
    parser = argparse.ArgumentParser(description="Matrix AI box power control (E70)")
    parser.add_argument("command", choices=("status", "request", "boot", "show", "button", "stopping"))
    args = parser.parse_args(argv)
    settings = Settings.load()
    system = system or System()
    if settings.problem:
        print("power: %s (the page cannot shut the box down)" % settings.problem, file=sys.stderr, flush=True)
    if args.command == "show":
        print(json.dumps(read_state(settings), indent=2, ensure_ascii=False))
        return 0
    if os.geteuid() != 0:
        print("run as root", file=sys.stderr)
        return 1
    if args.command == "button":
        # Before the state folder: with the volume closed, a press powers off (press).
        return watch_button(settings, system)
    settings.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.command == "status":
        write_status(settings, system)
        return 0
    if args.command == "stopping":
        # No lock: a drain holds it, and the machine does not wait for it.
        stopping(settings, system)
        return 0
    with locked(settings):
        state = boot(settings, system) if args.command == "boot" else handle_requests(settings, system)
    print(json.dumps({key: state.get(key) for key in ("phase", "action", "reason")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
